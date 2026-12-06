"""Android recording telemetry (``<name>.telemetry.jsonl``, spec v2, ``common/docs/android-recording.md``) as the Lab's
sensors dict (v26.5.5 W3).

``read_telemetry(path)`` parses the file (tolerant of a missing ``end``, unknown line types and a truncated last line)
and ``extract(path)`` returns the same keys as ``iphone.extract`` / ``gpmf.extract``: ``gyro`` ``gyro_t`` ``accl``
``accl_t`` ``gps`` (lat, lon, alt, speed2D, speed3D) ``gps_t`` ``gps_fix`` ``gps_dop`` ``gps_utc`` ``shut`` ``shut_t``
``isog`` ``isog_t``, all times in VIDEO seconds (host time of the sample minus the host time of video frame 0), plus
``source`` ("android"), ``imu`` ({"host": True, "camera": "host"}), ``grav`` / ``grav_t`` (unit-g reaction convention),
``heading`` / ``heading_t`` / ``q`` (ROTATION_VECTOR only, see below), ``frame_t`` / ``frame_K``, ``lens`` and
``clock`` ({"cameraSource", "offsetS", "syncPairs", "synced"}).

Units: accel m/s2 and gyro rad/s, as Android delivers them. ``TYPE_ACCELEROMETER`` (and ``TYPE_GRAVITY``) read +g on the
axis that points UP at rest, which is the GPMF "reaction" convention the Lab uses, so accel needs only the axis map (the
iPhone reader flips CoreMotion's gravity-down sign instead). Gyro: right-hand rule, positive = counter-clockwise seen
from the positive axis, same as CoreMotion.

Axis mapping. The SensorEvent frame is fixed to the device's NATURAL orientation and is NOT swapped when the screen
rotates: x right, y up (toward the top of the screen), z out of the screen, the back camera looks along -z. This is
CoreMotion's portrait frame, so the iPhone's map (``iphone.AXIS_MAP``) applies unchanged, keyed by the display rotation
(``Display.getRotation()``) the video was recorded in (``video.displayRotation`` in degrees, else
``video.orientation``). The camera's up / right in device axes and the channel triple (c0 up, c1 right, c2 back):

    displayRotation   video.orientation     up    right    c = (c0, c1, c2)
    0                 portrait              +y    +x       ( y,  x, z)
    90                landscapeLeft         +x    -y       ( x, -y, z)   device turned counter-clockwise: top of the
                                                                          phone to the left
    180               portraitUpsideDown    -y    -x       (-y, -x, z)
    270               landscapeRight        -x    +y       (-x,  y, z)   device turned clockwise: top to the right

(this holds for natural-landscape tablets too: the table is keyed by the rotation relative to the natural orientation).
Verified on synthetic turns of ``test_android.py`` (a right turn gives a positive ``yaw_rate`` in every rotation, a
level camera ~0 pitch, +g on the up channel). NOT verified on a real recording (open point).

Attitude. ``TYPE_ROTATION_VECTOR`` (magnetometer fused, world frame ENU: x east, y north, z up) is rotated to the
CoreMotion ``xMagneticNorthZVertical`` frame (x north, y west, z up) so ``imu.attitude_heading`` / the walking-frame
code read it unchanged. ``TYPE_GAME_ROTATION_VECTOR`` has an arbitrary yaw reference: it is NOT an absolute
heading, so it is kept as ``game_q`` / ``game_q_t`` and never written to ``q`` / ``heading`` (a constant offset to
the GPS course would be read as a walking-direction error).

Gyro bias. ``TYPE_GYROSCOPE`` is bias-compensated by the platform: ``gyro_bias_corrected`` True.
``TYPE_GYROSCOPE_UNCALIBRATED`` lines carry the platform's drift estimate (``bias``): when every line has it the bias is
subtracted and the flag is True; without it the flag is False and the Lab estimates the bias like for the GoPro.

Clock. Sensor and location lines are host time (``SystemClock.elapsedRealtimeNanos`` / 1e9). Frame / depth times are in
the CAMERA clock (``SENSOR_TIMESTAMP``): with ``camera.timestampSource`` "realtime" that is the host clock, with
"unknown" (CLOCK_MONOTONIC on most devices) the ``sync`` lines ({"t": host s, "cam": camera-clock s} taken at the same
instant) give the offset (median of host - cam). Without sync lines the offset is 0 and ``clock.synced`` is False.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import numpy.typing as npt

from engine.egosignals import imu as _imu
from engine.egosignals import iphone as _ip

Arr = npt.NDArray[Any]

G = 9.80665
AXIS_MAP = _ip.AXIS_MAP
ROTATION_TO_ORIENTATION = {0: "portrait", 90: "landscapeLeft", 180: "portraitUpsideDown", 270: "landscapeRight"}
_S = math.sqrt(0.5)
_ENU_TO_NWU = (0.0, 0.0, -_S, _S)  # x y z w: rotation about z by -90 deg, (x_nwu, y_nwu) = (y_enu, -x_enu)


def orientation_of(header: dict[str, Any]) -> str:
    """The ``iphone.AXIS_MAP`` key of a recording: ``video.displayRotation`` (0 / 90 / 180 / 270) wins, else
    ``video.orientation``, else portrait."""
    vid = header.get("video") or {}
    dr = _ip._num(vid.get("displayRotation"))
    if math.isfinite(dr) and int(dr) % 90 == 0 and int(dr) % 360 in ROTATION_TO_ORIENTATION:
        return ROTATION_TO_ORIENTATION[int(dr) % 360]
    o = vid.get("orientation")
    return str(o) if o in AXIS_MAP else "portrait"


def map_axes(v: Arr, orientation: str | None) -> Arr:
    """(N, 3) SensorEvent device-frame vectors -> (up, right, back) for ``orientation`` (the iPhone's table)."""
    return _ip.map_axes(v, orientation)


def quat_mul(a: Arr, b: Arr) -> Arr:
    """Hamilton product a * b of (N, 4) quaternions stored x y z w (``b`` applied first)."""
    ax, ay, az, aw = np.asarray(a, dtype=float).reshape(-1, 4).T
    bx, by, bz, bw = np.asarray(b, dtype=float).reshape(-1, 4).T
    return np.stack(
        [
            aw * bx + ax * bw + ay * bz - az * by,
            aw * by - ax * bz + ay * bw + az * bx,
            aw * bz + ax * by - ay * bx + az * bw,
            aw * bw - ax * bx - ay * by - az * bz,
        ],
        axis=1,
    )


def enu_to_nwu(q_enu: Arr) -> Arr:
    """ROTATION_VECTOR quaternion (x y z w, device -> ENU world) -> CoreMotion's x-north / y-west / z-up reference."""
    q = np.asarray(q_enu, dtype=float).reshape(-1, 4)
    return quat_mul(np.broadcast_to(np.array(_ENU_TO_NWU), q.shape), q)


def read_telemetry(path: str) -> dict[str, Any]:
    """Parse a telemetry file. Keys (times as written, see the module docstring): ``header`` (dict or {}), ``frames``
    ({"i","t","K" (N,4) NaN when absent,"exposureS","iso","lensPos"}), ``drops``, ``accl`` / ``grav`` ({"t","v"}),
    ``gyro`` ({"t","v","bias","sensor"}: ``sensor`` the line's sensor name, "gyroscope" when absent), ``rotvec``
    ({"t","q","game"}), ``gps`` (dict of arrays as the iPhone's), ``sync`` ({"t","cam"}), ``events``, ``end``,
    ``truncated``."""
    header: dict[str, Any] = {}
    end: dict[str, Any] | None = None
    drops: list[dict[str, Any]] = []
    events: list[dict[str, Any]] = []
    fr: list[list[float]] = []
    accl: list[list[float]] = []
    grav: list[list[float]] = []
    gyr: list[list[float]] = []
    gyr_u: list[list[float]] = []
    rot: list[list[float]] = []
    rot_g: list[list[float]] = []
    gps: list[list[float]] = []
    sync: list[list[float]] = []
    num, vec = _ip._num, _ip._vec
    for o in _ip._lines(path):
        typ = o["type"]
        if typ == "header":
            if not header:
                header = o
        elif typ == "frame":
            fr.append(
                [
                    num(o.get("i")),
                    num(o.get("t")),
                    *vec(o.get("K"), 4),
                    num(o.get("exposureS")),
                    num(o.get("iso")),
                    num(o.get("lensPos")),
                ]
            )
        elif typ == "accl":
            accl.append([num(o.get("t")), *vec(o.get("v"), 3)])
        elif typ == "grav":
            grav.append([num(o.get("t")), *vec(o.get("v"), 3)])
        elif typ == "gyro":
            row = [num(o.get("t")), *vec(o.get("v"), 3), *vec(o.get("bias"), 3)]
            (gyr_u if o.get("sensor") == "gyroscopeUncalibrated" else gyr).append(row)
        elif typ == "rotvec":
            row = [num(o.get("t")), *vec(o.get("q"), 4)]
            (rot_g if o.get("sensor") == "gameRotationVector" else rot).append(row)
        elif typ == "gps":
            gps.append(
                [
                    num(o.get(k))
                    for k in ("t", "lat", "lon", "alt", "hAcc", "vAcc", "speed", "speedAcc", "course", "courseAcc")
                ]
                + [_ip._utc_epoch(o.get("utc"))]
            )
        elif typ == "sync":
            sync.append([num(o.get("t")), num(o.get("cam"))])
        elif typ == "drop":
            drops.append(o)
        elif typ == "event":
            events.append(o)
        elif typ == "end":
            end = o
    a = np.array(fr, dtype=float).reshape(-1, 9)
    g = np.array(gps, dtype=float).reshape(-1, 11)
    sy = np.array(sync, dtype=float).reshape(-1, 2)
    sy = sy[np.isfinite(sy).all(axis=1)]

    def tv(rows: list[list[float]], n: int = 3) -> dict[str, Arr]:
        m = np.array(rows, dtype=float).reshape(-1, 1 + n)
        m = m[np.isfinite(m[:, 0])]
        return {"t": m[:, 0], "v": m[:, 1:]}

    def gy(rows: list[list[float]]) -> dict[str, Arr]:
        m = np.array(rows, dtype=float).reshape(-1, 7)
        m = m[np.isfinite(m[:, 0])]
        return {"t": m[:, 0], "v": m[:, 1:4], "bias": m[:, 4:7]}

    names = ["t", "lat", "lon", "alt", "hAcc", "vAcc", "speed", "speedAcc", "course", "courseAcc", "utc"]
    return {
        "header": header,
        "frames": {
            "i": a[:, 0],
            "t": a[:, 1],
            "K": a[:, 2:6],
            "exposureS": a[:, 6],
            "iso": a[:, 7],
            "lensPos": a[:, 8],
        },
        "drops": drops,
        "accl": tv(accl),
        "grav": tv(grav),
        "gyro": gy(gyr),
        "gyroUncal": gy(gyr_u),
        "rotvec": tv(rot, 4),
        "rotvecGame": tv(rot_g, 4),
        "gps": {k: g[:, j] for j, k in enumerate(names)},
        "sync": {"t": sy[:, 0], "cam": sy[:, 1]},
        "events": events,
        "end": end,
        "truncated": end is None,
    }


def clock_offset(header: dict[str, Any], sync: dict[str, Arr]) -> dict[str, Any]:
    """{"cameraSource", "offsetS" (host - camera clock), "syncPairs", "synced"}. A "realtime" camera clock is the host
    clock (offset 0, synced). An "unknown" one needs the ``sync`` pairs (median of host - cam); without them the offset
    is 0 and ``synced`` False."""
    cam = header.get("camera") or {}
    src = str(cam.get("timestampSource") or "").lower()
    if not src:
        src = "unknown" if (header.get("clocks") or {}).get("videoPts") == "camera" else "realtime"
    n = len(sync["t"])
    if src == "realtime":
        return {"cameraSource": src, "offsetS": 0.0, "syncPairs": n, "synced": True}
    if n:
        return {
            "cameraSource": src,
            "offsetS": float(np.median(sync["t"] - sync["cam"])),
            "syncPairs": n,
            "synced": True,
        }
    return {"cameraSource": src, "offsetS": 0.0, "syncPairs": 0, "synced": False}


def first_frame_cam_t(tel: dict[str, Any], offset_s: float) -> float:
    """Camera-clock time of video frame 0: ``video.firstFrameHostT`` (written in the camera clock, like the frames and
    the depth records), else the first frame line, else ``start.hostT`` (host time) minus the clock offset, else NaN."""
    hd = tel["header"]
    t0 = _ip._num((hd.get("video") or {}).get("firstFrameHostT"))
    if math.isfinite(t0):
        return t0
    ft = tel["frames"]["t"]
    if len(ft) and math.isfinite(ft[0]):
        return float(ft[0])
    h = _ip._num((hd.get("start") or {}).get("hostT"))
    return h - offset_s if math.isfinite(h) else math.nan


def _gyro(tel: dict[str, Any]) -> tuple[Arr, Arr, bool] | None:
    g, u = tel["gyro"], tel["gyroUncal"]
    if len(g["t"]) >= 2:
        t, v = _ip._sorted(g["t"], g["v"])
        return t, np.nan_to_num(v), True
    if len(u["t"]) >= 2:
        t, v, b = _ip._sorted(u["t"], u["v"], u["bias"])
        have = bool(np.isfinite(b).all())
        return t, np.nan_to_num(v - b) if have else np.nan_to_num(v), have
    return None


def extract(path: str) -> dict[str, Any] | None:
    """The sensors dict of one recording's telemetry (see the module docstring); None without accelerometer + gyro."""
    tel = read_telemetry(path)
    hd = tel["header"]
    orient = orientation_of(hd)
    ck = clock_offset(hd, tel["sync"])
    t0c = first_frame_cam_t(tel, ck["offsetS"])
    if not math.isfinite(t0c):
        t0c = -ck["offsetS"]
    t0 = t0c + ck["offsetS"]  # video frame 0 on the host clock
    ac = tel["accl"]
    gy = _gyro(tel)
    if len(ac["t"]) < 2 or gy is None:
        return None
    out: dict[str, Any] = {}
    at, av = _ip._sorted(ac["t"], ac["v"])
    out["accl"] = map_axes(np.nan_to_num(av), orient)  # +g up at rest already
    out["accl_t"] = at - t0
    out["gyro"] = map_axes(gy[1], orient)
    out["gyro_t"] = gy[0] - t0
    gv = tel["grav"]
    if len(gv["t"]) >= 2:
        t, v = _ip._sorted(gv["t"], gv["v"])
        out["grav"] = map_axes(np.nan_to_num(v) / G, orient)
        out["grav_t"] = t - t0
    rv = tel["rotvec"]
    if len(rv["t"]) >= 2:
        t, q = _ip._sorted(rv["t"], rv["v"])
        qn = enu_to_nwu(np.nan_to_num(q, nan=0.0))
        h = _imu.attitude_heading(qn)
        out["q"] = qn
        out["heading"] = np.where(np.isfinite(h), h % 360.0, -1.0)
        out["heading_t"] = t - t0
    rg = tel["rotvecGame"]
    if len(rg["t"]) >= 2:
        t, q = _ip._sorted(rg["t"], rg["v"])
        out["game_q"] = enu_to_nwu(np.nan_to_num(q, nan=0.0))
        out["game_q_t"] = t - t0
    g = tel["gps"]
    if len(g["t"]):
        gt_, lat, lon, alt, hacc, spd, utc = _ip._sorted(
            g["t"], g["lat"], g["lon"], g["alt"], g["hAcc"], g["speed"], g["utc"]
        )
        sp = np.where(spd >= 0, spd, np.nan)
        out["gps"] = np.stack([lat, lon, alt, sp, sp], axis=1)
        out["gps_t"] = gt_ - t0
        out["gps_fix"] = _ip._gps_fix(np.nan_to_num(hacc, nan=-1.0))
        out["gps_dop"] = np.where(hacc >= 0, hacc / 5.0, 9999.0)
        out["gps_utc"] = utc
    fr = tel["frames"]
    ok = np.isfinite(fr["t"])
    if ok.any():
        ft = fr["t"][ok] - t0c
        if np.isfinite(fr["exposureS"][ok]).any():
            out["shut"], out["shut_t"] = fr["exposureS"][ok], ft
        if np.isfinite(fr["iso"][ok]).any():
            out["isog"], out["isog_t"] = fr["iso"][ok], ft
        out["frame_t"] = ft
        out["frame_K"] = fr["K"][ok]
    out["source"] = "android"
    out["gyro_bias_corrected"] = np.array(gy[2])
    out["imu"] = {"host": True, "camera": "host"}
    lens = _ip.lens_from(hd, out.get("frame_K", np.zeros((0, 4))))
    dist = ((hd.get("camera") or {}).get("lensCalibration") or {}).get("distortion")
    if lens is not None and isinstance(dist, dict) and isinstance(dist.get("coeffs"), list):
        lens["distortion"] = {
            "model": "brownConrady5",
            "coeffs": dist["coeffs"],
            "corrected": bool(dist.get("corrected")),
        }
    out["lens"] = lens
    out["clock"] = ck
    return out


# --- depth -----------------------------------------------------------------------------------------------------


def depth16_to_metres(raw: Arr) -> tuple[Arr, Arr]:
    """Android ``ImageFormat.DEPTH16`` samples (uint16: bits 0-12 range in mm, bits 13-15 confidence code) ->
    (depth float32 metres, NaN = no measurement; confidence uint8 0 / 1 / 2 = low / medium / high). Confidence code c:
    0 = 100 %, 1 = 0 %, 2..7 = (c - 1) / 7 (Android docs); high >= 80 %, medium >= 40 %."""
    r = np.asarray(raw, dtype=np.uint16)
    mm = (r & 0x1FFF).astype(np.float32)
    code = (r >> 13).astype(np.int32)
    pct = np.where(code == 0, 1.0, (code - 1) / 7.0)
    depth = np.where(mm > 0, mm / 1000.0, np.nan).astype(np.float32)
    conf = np.where(pct >= 0.8, 2, np.where(pct >= 0.4, 1, 0)).astype(np.uint8)
    return depth, conf


def arcore_confidence(c8: Arr) -> Arr:
    """ARCore raw-depth confidence image (uint8 0..255) -> 0 / 1 / 2 (< 85 low, < 170 medium, else high)."""
    c = np.asarray(c8, dtype=np.uint8)
    return np.where(c < 85, 0, np.where(c < 170, 1, 2)).astype(np.uint8)
