"""iPhone recording telemetry (``<name>.telemetry.jsonl``, spec ``common/docs/iphone-recording.md`` section 4) as the
Lab's sensors dict (v26.5.0 W1).

``read_telemetry(path)`` parses the file (tolerant of a missing ``end``, unknown line types and a truncated last line)
and ``extract(path)`` returns the keys the engine reads (``imu`` / ``series`` / ``cadence``):
``gyro`` ``gyro_t`` ``accl`` ``accl_t`` ``gps`` (lat, lon, alt, speed2D, speed3D) ``gps_t`` ``gps_fix`` ``gps_dop``
``gps_utc`` ``shut`` ``shut_t`` ``isog`` ``isog_t``, all times in VIDEO seconds (``t_host - video.firstFrameHostT``),
plus the extras ``source`` ("iphone"), ``imu`` ({"host": True, "camera": "host"}: host IMU always, and the phone is its
own camera), ``grav`` / ``grav_t`` (gravity, same mapping, unit g reaction convention), ``heading`` / ``heading_t``
(CoreMotion ``headingDeg``), ``q`` (CoreMotion quaternion x y z w, device frame, unmapped), ``frame_t`` / ``frame_K``
and ``lens`` ({"hfovDeg", "projection": "rectilinear", ...}).

HKA26.2 ARKit recordings (``arpose`` / ``plane`` lines, ``common/docs/device-parity.md`` section 5) add, only when the
lines exist: ``arpose_t`` (video s), ``arpose`` ((N, 4, 4) camera-to-world, row-major) and ``arpose_tracking``
(int8, index into ``ARPOSE_TRACKING``, -1 unknown), and ``planes`` (list of the plane lines with ``t`` in video
seconds). Nothing in the Lab's passes reads them yet (the app does not use the pose either).

Units: accel m/s2 in the reaction convention (at rest it reads +g on the "up" channel; CoreMotion's
``acc + grav`` is the opposite sign, so accel = -(acc + grav) * 9.80665); gyro rad/s.

Axis mapping (derived 2026-12-05). ``default_imu_cfg()`` reads the IMU channels as c0 = up, c1 = right, c2 = back
(README: "accel channel 2 reads + when the lens looks down", roll + = right side down; yaw rate = yawSign x gyro . unit
gravity, and a right turn is a clockwise rotation about up so gyro . up < 0, giving + with yawSign -1). CoreMotion's
device frame is x right, y up, z out of the screen (toward the user) with the phone in portrait; the back camera looks
along -z, so "back" is +z. For each ``video.orientation`` the camera's up / right in device axes:

    portrait             up = +y   right = +x   ->  c = ( y,  x, z)
    portraitUpsideDown   up = -y   right = -x   ->  c = (-y, -x, z)
    landscapeLeft        up = +x   right = -y   ->  c = ( x, -y, z)   (top of the phone to the left, the sensor's
                                                                         native orientation, rotationAppliedDeg 0)
    landscapeRight       up = -x   right = +y   ->  c = (-x,  y, z)

The same orthogonal map is applied to accel, gravity and gyro, so gyro . gravity (the yaw rate) keeps its sign
whatever the handedness of the channel triple. Verified on the synthetic turns of ``test_iphone.py`` (a right turn
gives a positive ``yaw_rate`` in every orientation, a level camera gives ~0 pitch) and on the real recording
(``tools/iphone_check.py``).
"""

from __future__ import annotations

import calendar
import json
import math
import time
from typing import TYPE_CHECKING, Any

import numpy as np
import numpy.typing as npt

if TYPE_CHECKING:
    from collections.abc import Iterable

Arr = npt.NDArray[Any]

G = 9.80665
# device (x, y, z) -> (c0 up, c1 right, c2 back) as a signed axis selection: rows give (axis index, sign)
AXIS_MAP: dict[str, tuple[tuple[int, float], tuple[int, float], tuple[int, float]]] = {
    "portrait": ((1, 1.0), (0, 1.0), (2, 1.0)),
    "portraitUpsideDown": ((1, -1.0), (0, -1.0), (2, 1.0)),
    "landscapeLeft": ((0, 1.0), (1, -1.0), (2, 1.0)),
    "landscapeRight": ((0, -1.0), (1, 1.0), (2, 1.0)),
}


def map_axes(v: Arr, orientation: str | None) -> Arr:
    """(N, 3) CoreMotion device-frame vectors -> the canonical channel order (up, right, back) for ``orientation``
    (unknown / missing: portrait, the CoreMotion frame's own orientation)."""
    m = AXIS_MAP.get(orientation or "portrait", AXIS_MAP["portrait"])
    v = np.asarray(v, dtype=float).reshape(-1, 3)
    return np.stack([sgn * v[:, ax] for ax, sgn in m], axis=1)


def _utc_epoch(s: Any) -> float:
    if not isinstance(s, str):
        return float("nan")
    try:
        base, _, frac = s.rstrip("Z").partition(".")
        t = calendar.timegm(time.strptime(base, "%Y-%m-%dT%H:%M:%S"))
        return float(t) + (float("0." + frac) if frac else 0.0)
    except ValueError:
        return float("nan")


def _vec(v: Any, n: int) -> list[float]:
    if isinstance(v, list | tuple) and len(v) == n:
        try:
            return [float(x) for x in v]
        except (TypeError, ValueError):
            pass
    return [math.nan] * n


def _num(v: Any) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return math.nan


def _lines(path: str) -> Iterable[dict[str, Any]]:
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                o = json.loads(line)
            except ValueError:
                continue  # truncated / corrupt line
            if isinstance(o, dict) and isinstance(o.get("type"), str):
                yield o


def _sorted(t: Arr, *cols: Arr) -> tuple[Arr, ...]:
    if len(t) > 1 and np.any(np.diff(t) < 0):
        o = np.argsort(t, kind="stable")
        return (t[o], *(c[o] for c in cols))
    return (t, *cols)


def read_telemetry(path: str) -> dict[str, Any]:
    """Parse a telemetry file. Keys (times are HOST seconds, as written; ``extract`` converts):

    ``header`` (dict or {}), ``frames`` ({"i","t","K" (N,4) NaN when absent,"exposureS","iso","lensPos"}), ``drops``
    (list of dicts), ``imu`` ({"t","acc","grav","gyro","q","mag","heading"}: CoreMotion device frame, g / rad/s),
    ``accl`` / ``gyro`` ({"t","v"}: the fallback ``accl`` (g, with gravity) / ``gyro`` lines), ``gps`` (dict of arrays
    t, utc, lat, lon, alt, hAcc, vAcc, speed, speedAcc, course, courseAcc), ``events`` (list), ``end`` (dict or None),
    ``arpose`` / ``planes`` (HKA26.2 ARKit mode: the raw ``arpose`` / ``plane`` lines, [] without ARKit),
    ``truncated`` (True when there is no ``end`` line)."""
    header: dict[str, Any] = {}
    end: dict[str, Any] | None = None
    drops: list[dict[str, Any]] = []
    events: list[dict[str, Any]] = []
    arpose: list[dict[str, Any]] = []
    planes: list[dict[str, Any]] = []
    fr: list[list[float]] = []
    imu: list[list[float]] = []  # t, acc3, grav3, gyro3, q4, mag3, heading
    accl: list[list[float]] = []
    gyr: list[list[float]] = []
    gps: list[list[float]] = []
    for o in _lines(path):
        typ = o["type"]
        if typ == "header":
            if not header:
                header = o
        elif typ == "frame":
            fr.append([_num(o.get("i")), _num(o.get("t")), *_vec(o.get("K"), 4)])
            fr[-1] += [_num(o.get("exposureS")), _num(o.get("iso")), _num(o.get("lensPos"))]
        elif typ == "imu":
            imu.append(
                [
                    _num(o.get("t")),
                    *_vec(o.get("acc"), 3),
                    *_vec(o.get("grav"), 3),
                    *_vec(o.get("gyro"), 3),
                    *_vec(o.get("q"), 4),
                    *_vec(o.get("mag"), 3),
                    _num(o.get("headingDeg")),
                ]
            )
        elif typ == "accl":
            accl.append([_num(o.get("t")), *_vec(o.get("v"), 3)])
        elif typ == "gyro":
            gyr.append([_num(o.get("t")), *_vec(o.get("v"), 3)])
        elif typ == "gps":
            gps.append(
                [
                    _num(o.get(k))
                    for k in ("t", "lat", "lon", "alt", "hAcc", "vAcc", "speed", "speedAcc", "course", "courseAcc")
                ]
                + [_utc_epoch(o.get("utc"))]
            )
        elif typ == "drop":
            drops.append(o)
        elif typ == "event":
            events.append(o)
        elif typ == "arpose":
            arpose.append(o)
        elif typ == "plane":
            planes.append(o)
        elif typ == "end":
            end = o
    a = np.array(fr, dtype=float).reshape(-1, 9)
    frames = {
        "i": a[:, 0],
        "t": a[:, 1],
        "K": a[:, 2:6],
        "exposureS": a[:, 6],
        "iso": a[:, 7],
        "lensPos": a[:, 8],
    }
    m = np.array(imu, dtype=float).reshape(-1, 1 + 3 + 3 + 3 + 4 + 3 + 1)
    m = m[np.isfinite(m[:, 0])]
    imu_d = {
        "t": m[:, 0],
        "acc": m[:, 1:4],
        "grav": m[:, 4:7],
        "gyro": m[:, 7:10],
        "q": m[:, 10:14],
        "mag": m[:, 14:17],
        "heading": m[:, 17],
    }
    ac = np.array(accl, dtype=float).reshape(-1, 4)
    gy = np.array(gyr, dtype=float).reshape(-1, 4)
    g = np.array(gps, dtype=float).reshape(-1, 11)
    names = ["t", "lat", "lon", "alt", "hAcc", "vAcc", "speed", "speedAcc", "course", "courseAcc", "utc"]
    return {
        "header": header,
        "frames": frames,
        "drops": drops,
        "imu": imu_d,
        "accl": {"t": ac[:, 0], "v": ac[:, 1:4]},
        "gyro": {"t": gy[:, 0], "v": gy[:, 1:4]},
        "gps": {k: g[:, j] for j, k in enumerate(names)},
        "events": events,
        "arpose": arpose,
        "planes": planes,
        "end": end,
        "truncated": end is None,
    }


def _gps_fix(h_acc: Arr) -> Arr:
    fix = np.zeros(len(h_acc))
    fix[(h_acc >= 0) & (h_acc <= 20)] = 3
    fix[(h_acc > 20) & (h_acc <= 50)] = 2
    return fix


ARPOSE_TRACKING = ("normal", "limited", "notAvailable")  # the codes of ``arpose_tracking`` (-1 = unknown / missing)


def _arpose_arrays(lines: list[dict[str, Any]], t0: float) -> dict[str, Arr]:
    """``arpose_t`` (video seconds), ``arpose`` ((N, 4, 4) camera-to-world, row-major: the file's 16 column-major floats
    transposed) and ``arpose_tracking`` (index into ``ARPOSE_TRACKING``), sorted by time; lines without 16 finite floats
    for ``T`` or a finite ``t`` are dropped. {} when there is none (a non-ARKit recording)."""
    rows: list[tuple[float, Arr, int]] = []
    for o in lines:
        t = _num(o.get("t"))
        v = _vec(o.get("T"), 16)
        if not math.isfinite(t) or not all(math.isfinite(x) for x in v):
            continue
        trk = o.get("tracking")
        rows.append(
            (
                t - t0,
                # v26.7.1: the phone's transform is a ``simd_float4x4``, each float32 recorded as its shortest
                # decimal: the pose it used is the float32 of that decimal (widened here), not the float64 parse
                np.array(v, dtype=np.float32).astype(np.float64).reshape(4, 4).T,
                ARPOSE_TRACKING.index(trk) if trk in ARPOSE_TRACKING else -1,
            )
        )
    if not rows:
        return {}
    rows.sort(key=lambda r: r[0])
    return {
        "arpose_t": np.array([r[0] for r in rows]),
        "arpose": np.stack([r[1] for r in rows]),
        "arpose_tracking": np.array([r[2] for r in rows], dtype=np.int8),
    }


def _plane_list(lines: list[dict[str, Any]], t0: float) -> list[dict[str, Any]]:
    """The ``plane`` lines with ``t`` on the video clock (JSON-able; ``T`` kept as the file's 16 floats)."""
    out = []
    for o in lines:
        t = _num(o.get("t"))
        if math.isfinite(t):
            out.append({**{k: v for k, v in o.items() if k != "type"}, "t": t - t0})
    out.sort(key=lambda p: p["t"])
    return out


def lens_from(header: dict[str, Any], frame_k: Arr) -> dict[str, Any] | None:
    """{"hfovDeg", "projection": "rectilinear", fx, fy, cx, cy, w, h} of the written frames, from the median per-frame
    ``K`` (else ``camera.lensCalibration.intrinsicMatrix`` scaled to the written size), else None."""
    vid = header.get("video") or {}
    w, h = _num(vid.get("w")), _num(vid.get("h"))
    k = None
    if len(frame_k):
        ok = np.isfinite(frame_k).all(axis=1)
        if ok.any():
            k = np.median(frame_k[ok], axis=0)
    if k is None:
        lc = (header.get("camera") or {}).get("lensCalibration") or {}
        try:
            m = lc["intrinsicMatrix"]
            ref = lc["intrinsicMatrixReferenceDimensions"]
            s = w / float(ref["w"])
            k = np.array([m[0][0], m[1][1], m[0][2], m[1][2]], dtype=float) * s
        except (KeyError, TypeError, ValueError, ZeroDivisionError, IndexError):
            return None
    if not (np.isfinite(w) and w > 0 and k[0] > 0):
        return None
    return {
        "hfovDeg": float(math.degrees(2.0 * math.atan(w / (2.0 * k[0])))),
        "projection": "rectilinear",
        "fx": float(k[0]),
        "fy": float(k[1]),
        "cx": float(k[2]),
        "cy": float(k[3]),
        "w": int(w),
        "h": int(h) if np.isfinite(h) else 0,
    }


def lens_of_frames(sens: dict[str, Any], frame_times: Any, tol_s: float = 1e-3) -> dict[str, Any] | None:
    """v26.7.0: ``sens["lens"]`` rebuilt from the per-frame K of the given frames only.

    ``frame_times`` are video-clock times; each takes the telemetry frame nearest to it within ``tol_s`` (a time
    with no such frame is left out). The phone builds its lens once, when its runner is created, from the K of
    the frames offered to its analysis so far (``LiveSensors`` median), not of the whole recording. Returns a
    copy of the sensors with the new ``lens`` (the cached original is never touched), or None when no frame is
    usable (the caller keeps the whole-recording lens)."""
    lens = sens.get("lens")
    ft, fk = sens.get("frame_t"), sens.get("frame_K")
    if not lens or ft is None or fk is None or not len(ft):
        return None
    ft, fk = np.asarray(ft, dtype=float), np.asarray(fk, dtype=float)
    order = np.argsort(ft, kind="stable")
    ft, fk = ft[order], fk[order]
    pick = []
    for t in np.asarray(frame_times, dtype=float):
        j = int(np.clip(np.searchsorted(ft, t), 1, len(ft) - 1)) if len(ft) > 1 else 0
        c = j if len(ft) == 1 or abs(ft[j] - t) < abs(ft[j - 1] - t) else j - 1
        if abs(ft[c] - t) <= tol_s and np.isfinite(fk[c]).all():
            pick.append(c)
    if not pick:
        return None
    k = np.median(fk[pick], axis=0)
    if not k[0] > 0:
        return None
    new = dict(lens)
    new.update(fx=float(k[0]), fy=float(k[1]), cx=float(k[2]), cy=float(k[3]))
    new["hfovDeg"] = float(math.degrees(2.0 * math.atan(float(lens["w"]) / (2.0 * k[0]))))
    return {**sens, "lens": new}


def extract(path: str) -> dict[str, Any] | None:
    """The sensors dict of one recording's telemetry (see the module docstring), or None without any IMU."""
    tel = read_telemetry(path)
    hd = tel["header"]
    vid = hd.get("video") or {}
    orient = vid.get("orientation")
    fr = tel["frames"]
    t0 = _num(vid.get("firstFrameHostT"))
    if not math.isfinite(t0):
        t0 = (
            float(fr["t"][0])
            if len(fr["t"]) and math.isfinite(fr["t"][0])
            else _num((hd.get("start") or {}).get("hostT"))
        )
    if not math.isfinite(t0):
        t0 = 0.0
    imu = tel["imu"]
    out: dict[str, Any] = {}
    if len(imu["t"]) >= 2:
        t, acc, grav, gyro, q, heading = _sorted(
            imu["t"], imu["acc"], imu["grav"], imu["gyro"], imu["q"], imu["heading"]
        )
        raw = -(np.nan_to_num(acc) + np.nan_to_num(grav)) * G  # reaction convention: +g up at rest
        out["accl"] = map_axes(raw, orient)
        out["accl_t"] = t - t0
        out["gyro"] = map_axes(np.nan_to_num(gyro), orient)
        out["gyro_t"] = t - t0
        out["grav"] = map_axes(-np.nan_to_num(grav), orient)  # unit-g reaction convention (+1 up at rest)
        out["grav_t"] = t - t0
        out["heading"] = heading
        out["heading_t"] = t - t0
        out["q"] = q
    elif len(tel["accl"]["t"]) >= 2 and len(tel["gyro"]["t"]) >= 2:
        at, av = _sorted(tel["accl"]["t"], tel["accl"]["v"])
        gt, gv = _sorted(tel["gyro"]["t"], tel["gyro"]["v"])
        out["accl"] = map_axes(-np.nan_to_num(av) * G, orient)  # CMAccelerometerData: g, with gravity, + = down
        out["accl_t"] = at - t0
        out["gyro"] = map_axes(np.nan_to_num(gv), orient)
        out["gyro_t"] = gt - t0
    else:
        return None
    g = tel["gps"]
    if len(g["t"]):
        gt_, lat, lon, alt, hacc, spd, utc = _sorted(
            g["t"], g["lat"], g["lon"], g["alt"], g["hAcc"], g["speed"], g["utc"]
        )
        sp = np.where(spd >= 0, spd, np.nan)
        out["gps"] = np.stack([lat, lon, alt, sp, sp], axis=1)
        out["gps_t"] = gt_ - t0
        out["gps_fix"] = _gps_fix(np.nan_to_num(hacc, nan=-1.0))
        out["gps_dop"] = np.where(hacc >= 0, hacc / 5.0, 9999.0)  # pseudo-DOP: horizontal accuracy / 5 m
        out["gps_utc"] = utc
    ok = np.isfinite(fr["t"])
    if ok.any():
        ft = fr["t"][ok] - t0
        if np.isfinite(fr["exposureS"][ok]).any():
            out["shut"], out["shut_t"] = fr["exposureS"][ok], ft
        if np.isfinite(fr["iso"][ok]).any():
            out["isog"], out["isog_t"] = fr["iso"][ok], ft
        out["frame_t"] = ft
        out["frame_K"] = fr["K"][ok]
    out.update(_arpose_arrays(tel["arpose"], t0))  # HKA26.2: only with ARKit lines, so other output is unchanged
    if tel["planes"]:
        out["planes"] = _plane_list(tel["planes"], t0)
    out["source"] = "iphone"
    out["gyro_bias_corrected"] = np.array(True)  # CoreMotion rotationRate is bias-corrected: no bias removal
    out["imu"] = {"host": True, "camera": "host"}
    out["lens"] = lens_from(hd, out.get("frame_K", np.zeros((0, 4))))
    return out
