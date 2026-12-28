"""v26.6.5 (R6): the truth of an ARKit walk, for the calibration harness (``calib.py``) and the rule review (``r8_review.py``).

    python tools/ab/arkit_truth.py Chest-left-iphone-0024 Chest-right-iphone-0025 ...      (media at /media; check / Lab container)

One ``.npz`` per recording in ``/debug/lab/calib/truth/`` (``--out``), arrays on a ``--fps`` (6) time grid ``t`` of the video clock:

* ``yaw`` / ``pitch`` / ``x`` / ``z`` / ``ok``: the ARKit camera heading (deg, unwrapped, clockwise from -z; the engine's heading
  sense, + = right), pitch (+ = up), world position (m) and ``ok`` (the nearest pose has ``normal`` tracking; every other series is
  NaN where it is False);
* ``speed2`` / ``bearing2`` / ``psi_w``: the 2 s chord speed (m/s), the travel bearing (deg, same sense as ``yaw``, NaN under
  ``MIN_TRAVEL_MPS``) and the walking direction relative to the camera axis ``psi_w = bearing2 - yaw`` (+ = the walking axis is
  right of the camera axis: the FOE / ``imu.walking_yaw`` convention);
* ``floor_h``: the floor-plane camera height (m): the plane under the camera (its extent covers the camera +- 0.5 m in the plane's
  frame), at least 0.3 m below it, the LOWEST such plane, normal tracking only, a stale-plane guard (the plane's geometry changed
  within the last 5 s and its last anchor line is not older), else NaN;
* ``gps_t`` / ``gps_e`` / ``gps_n`` / ``gps_hacc`` / ``gps_speed`` / ``gps_ok`` (raw fixes, east / north m from the first fix, hAcc
  <= ``HACC_GATE_M``) and ``chord<W>_m`` / ``chord<W>_deg`` (W = 10 / 30 / 60: the distance and bearing of the hAcc-gated GPS
  positions at ``t`` and ``t + W``; NaN without a fix within 1.5 s of both ends) and ``doppler<W>_m`` (the GPS Doppler speed
  integrated over the same span);
* ``lidar_h_t`` / ``lidar_h`` (with a ``lidar.bin``: every ``LIDAR_H_EVERY``-th record, the camera height over the floor measured
  from the LiDAR points and the ARKit pose: ``lidar_floor_height``);
* ``lidar_rec`` / ``lidar_gap`` (with a ``lidar.bin``: the record index nearest to each grid time and its |video time - t|, -1 /
  NaN beyond 70 ms): the per-frame OBJECT truth. ``LidarTruth`` reads a record as a depth-grid LiDAR map (the engine's provider
  ``lab.stages.collision.lidar_provider``) and ``item_truth`` turns an item's box on that map into its truth distance, bearing and
  lateral offset from the walking axis (a rule judged against it: is it really in the lane, at that distance, at that clock).

Sign conventions: x right, z backward in the ARKit world (gravity aligned), so the camera looks along ``-R[:, 2]`` and the heading is
``atan2(-R[0, 2], R[2, 2])`` (+ = turning right), the same sense as ``engine.egosignals.imu`` headings.
"""

from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path
from typing import Any

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
import engine.core.paths  # noqa: E402,F401  (loads src/engine before tests/ shadows it)

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from engine.egosignals import iphone  # noqa: E402

Arr = np.ndarray[Any, Any]

HACC_GATE_M = 10.0  # GPS fixes with a worse horizontal accuracy are not truth
MIN_TRAVEL_MPS = 0.3  # below this the chord bearing is noise
CHORD_WINDOWS_S = (10, 30, 60)
FLOOR_MARGIN_M = 0.5  # the plane's extent must cover the camera +- this
FLOOR_MIN_BELOW_M = 0.3
FLOOR_MAX_BELOW_M = 3.0
PLANE_STALE_S = 5.0  # the plane's centre / extent / transform changed within this many seconds
LIDAR_GAP_S = 0.070
LIDAR_H_EVERY = 30  # records (about 2 s)
DEFAULT_OUT = "/debug/lab/calib/truth"


def wrap_deg(a: Any) -> Any:
    return (np.asarray(a, dtype=float) + 180.0) % 360.0 - 180.0


def yaw_deg(poses: Arr) -> Arr:
    """Camera heading of (N, 4, 4) camera-to-world poses, degrees (not unwrapped), + = right."""
    return np.degrees(np.arctan2(-poses[:, 0, 2], poses[:, 2, 2]))


def pitch_deg(poses: Arr) -> Arr:
    """Camera pitch, degrees, + = looking up."""
    return np.degrees(np.arcsin(np.clip(-poses[:, 1, 2], -1.0, 1.0)))


def _nearest(ta: Arr, t: Arr) -> Arr:
    j = np.clip(np.searchsorted(ta, t), 1, len(ta) - 1)
    return np.where(np.abs(ta[j - 1] - t) <= np.abs(ta[j] - t), j - 1, j)


def pose_series(sens: dict[str, Any], tg: Arr) -> dict[str, Arr]:
    """yaw / pitch / x / z / ok on the grid ``tg``. Heading is unwrapped over the normal-tracking samples; every
    series is NaN where the nearest pose (within 0.1 s) is not ``normal``."""
    ta, A, trk = sens["arpose_t"], sens["arpose"], sens["arpose_tracking"]
    j = _nearest(ta, tg)
    ok = (trk[j] == 0) & (np.abs(ta[j] - tg) <= 0.1)
    good = trk == 0
    if not good.any():  # no normal-tracking pose at all
        nan = np.full(len(tg), np.nan)
        return {"yaw": nan, "pitch": nan.copy(), "x": nan.copy(), "z": nan.copy(), "ok": ok}
    yaw_u = np.full(len(ta), np.nan)
    yaw_u[good] = np.degrees(np.unwrap(np.radians(yaw_deg(A[good]))))
    out = {
        "yaw": np.interp(tg, ta[good], yaw_u[good]),
        "pitch": np.interp(tg, ta[good], pitch_deg(A[good])),
        "x": np.interp(tg, ta, A[:, 0, 3]),
        "z": np.interp(tg, ta, A[:, 2, 3]),
    }
    for k in out:
        out[k] = np.where(ok, out[k], np.nan)
    out["ok"] = ok
    return out


def chord_speed_bearing(tg: Arr, x: Arr, z: Arr, half_s: float = 1.0) -> tuple[Arr, Arr]:
    """(speed m/s, bearing deg) of the chord from ``t - half_s`` to ``t + half_s`` of the position on the grid (NaN
    where either end is NaN). Bearing is clockwise from -z (the heading sense); NaN under ``MIN_TRAVEL_MPS``."""
    dt = float(np.median(np.diff(tg)))
    k = max(1, round(half_s / dt))
    n = len(tg)
    a, b = np.arange(n) - k, np.arange(n) + k
    ok = (a >= 0) & (b < n)
    a, b = np.clip(a, 0, n - 1), np.clip(b, 0, n - 1)
    dx, dz = x[b] - x[a], z[b] - z[a]
    span = tg[b] - tg[a]
    with np.errstate(invalid="ignore", divide="ignore"):
        speed = np.where(ok & (span > 0), np.hypot(dx, dz) / span, np.nan)
    bearing = np.degrees(np.arctan2(dx, -dz))
    return speed, np.where(np.isfinite(speed) & (speed >= MIN_TRAVEL_MPS), bearing, np.nan)


def running_circ_median(tg: Arr, v: Arr, window_s: float) -> Arr:
    """Median of the finite values of ``v`` within +- window_s / 2 (degrees; the values are small, no wrap handling)."""
    out = np.full(len(v), np.nan)
    lo = np.searchsorted(tg, tg - window_s / 2.0)
    hi = np.searchsorted(tg, tg + window_s / 2.0, side="right")
    for i in range(len(v)):
        w = v[lo[i] : hi[i]]
        w = w[np.isfinite(w)]
        if len(w) >= 3:
            out[i] = float(np.median(w))
    return out


def _plane_states(planes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Per plane id: its lines on the video clock, the world transforms, local centres / extents, the removal flags and the
    time of the last change of centre / extent / transform (the stale-plane guard)."""
    by: dict[str, list[dict[str, Any]]] = {}
    for p in planes:
        by.setdefault(str(p.get("id")), []).append(p)
    out = []
    for lines in by.values():
        lines.sort(key=lambda p: p["t"])
        t = np.array([p["t"] for p in lines], dtype=float)
        T = np.array([np.array(p["T"], dtype=float).reshape(4, 4).T for p in lines])
        c = np.array([p["center"] for p in lines], dtype=float)
        e = np.array([p["extent"] for p in lines], dtype=float)
        rem = np.array([p.get("event") == "remove" for p in lines])
        changed = np.zeros(len(t))
        last = t[0]
        for k in range(1, len(t)):
            if (
                np.abs(c[k] - c[k - 1]).max() > 1e-4
                or np.abs(e[k] - e[k - 1]).max() > 1e-4
                or np.abs(T[k] - T[k - 1]).max() > 1e-4
            ):
                last = t[k]
            changed[k] = last
        changed[0] = t[0]
        out.append({"t": t, "T": T, "c": c, "e": e, "rem": rem, "changed": changed})
    return out


def floor_height(
    sens: dict[str, Any],
    tg: Arr,
    margin_m: float = FLOOR_MARGIN_M,
    min_below_m: float = FLOOR_MIN_BELOW_M,
    max_below_m: float = FLOOR_MAX_BELOW_M,
    stale_s: float = PLANE_STALE_S,
) -> Arr:
    """The floor-plane camera height at the grid times: the vertical distance from the camera to the LOWEST horizontal
    plane anchor that lies under it (the camera, in the plane's own frame, is inside the extent + ``margin_m``; the plane is
    ``min_below_m`` .. ``max_below_m`` below the camera), with normal tracking only and planes that are not stale (removed,
    or whose geometry has not changed for ``stale_s``, are skipped). NaN where there is none. A plane's world height is the
    y of its anchor transform applied to its local centre."""
    out = np.full(len(tg), np.nan)
    planes = sens.get("planes") or []
    if not planes or "arpose" not in sens:
        return out
    ta, A, trk = sens["arpose_t"], sens["arpose"], sens["arpose_tracking"]
    j = _nearest(ta, tg)
    cam = A[j][:, :3, 3]
    valid = (trk[j] == 0) & (np.abs(ta[j] - tg) <= 0.1)
    for pl in _plane_states(planes):
        k = np.searchsorted(pl["t"], tg, side="right") - 1
        kc = np.maximum(k, 0)
        live = (k >= 0) & ~pl["rem"][kc] & (tg - pl["changed"][kc] <= stale_s) & valid
        if not live.any():
            continue
        W = pl["T"][kc]  # (N, 4, 4) plane anchor -> world
        c = pl["c"][kc]
        e = pl["e"][kc]
        loc = np.einsum("nij,nj->ni", np.linalg.inv(W), np.concatenate([cam, np.ones((len(tg), 1))], axis=1))
        centre_y = np.einsum("nij,nj->ni", W, np.concatenate([c, np.ones((len(tg), 1))], axis=1))[:, 1]
        h = cam[:, 1] - centre_y
        under = (
            live
            & (np.abs(loc[:, 0] - c[:, 0]) <= e[:, 0] / 2.0 + margin_m)
            & (np.abs(loc[:, 2] - c[:, 2]) <= e[:, 1] / 2.0 + margin_m)
            & (h >= min_below_m)
            & (h <= max_below_m)
        )
        out = np.where(under & ~(h <= out), h, out)  # the lowest plane = the largest height
    return out


def gps_series(sens: dict[str, Any], gate_m: float = HACC_GATE_M) -> dict[str, Arr]:
    """Raw GPS fixes on the video clock (east / north m from the first fix, hAcc, Doppler speed, the hAcc gate)."""
    if "gps" not in sens or len(sens.get("gps_t", ())) == 0:
        z = np.zeros(0)
        return {"gps_t": z, "gps_e": z, "gps_n": z, "gps_hacc": z, "gps_speed": z, "gps_ok": z.astype(bool)}
    from engine.egosignals import imu

    e, n = imu.gps_xy(sens)
    dop = np.asarray(sens["gps_dop"], dtype=float)
    hacc = np.where(dop < 9000.0, dop * 5.0, np.nan)  # iphone.extract: dop = hAcc / 5, 9999 = no fix
    return {
        "gps_t": np.asarray(sens["gps_t"], dtype=float),
        "gps_e": e,
        "gps_n": n,
        "gps_hacc": hacc,
        "gps_speed": np.asarray(sens["gps"][:, 3], dtype=float),
        "gps_ok": np.isfinite(hacc) & (hacc <= gate_m) & (np.asarray(sens["gps_fix"]) >= 2),
    }


def gps_chords(g: dict[str, Arr], tg: Arr, windows: tuple[int, ...] = CHORD_WINDOWS_S, near_s: float = 1.5) -> dict[str, Arr]:
    """Per grid time ``t``: the distance / bearing of the gated GPS positions at ``t`` and ``t + W`` (positions linearly
    interpolated between the two gated fixes around each end, NaN without a gated fix within ``near_s`` of the end), and the
    Doppler distance (speed integrated, valid speeds only) over the same span."""
    out: dict[str, Arr] = {}
    ok = g["gps_ok"]
    t, e, n = g["gps_t"][ok], g["gps_e"][ok], g["gps_n"][ok]
    sp_all, t_all = g["gps_speed"], g["gps_t"]
    for w in windows:
        m, d, dop = np.full(len(tg), np.nan), np.full(len(tg), np.nan), np.full(len(tg), np.nan)
        if len(t) >= 2:

            def at(q: Arr) -> tuple[Arr, Arr, Arr]:
                i = np.clip(np.searchsorted(t, q), 1, len(t) - 1)
                near = np.minimum(np.abs(t[i - 1] - q), np.abs(t[i] - q)) <= near_s
                return np.interp(q, t, e), np.interp(q, t, n), near

            e0, n0, k0 = at(tg)
            e1, n1, k1 = at(tg + w)
            good = k0 & k1 & (tg + w <= t[-1]) & (tg >= t[0])
            m = np.where(good, np.hypot(e1 - e0, n1 - n0), np.nan)
            d = np.where(good, np.degrees(np.arctan2(e1 - e0, n1 - n0)), np.nan)
            fin = np.isfinite(sp_all) & (sp_all >= 0)
            if fin.sum() >= 2:
                cum = np.concatenate([[0.0], np.cumsum(np.where(fin[1:], sp_all[1:], 0.0) * np.diff(t_all))])
                dop = np.where(good, np.interp(tg + w, t_all, cum) - np.interp(tg, t_all, cum), np.nan)
        out[f"chord{w}_m"], out[f"chord{w}_deg"], out[f"doppler{w}_m"] = m, d, dop
    return out


def lidar_floor_height(
    reader: Any, sens: dict[str, Any], flip: bool, every: int = LIDAR_H_EVERY
) -> tuple[Arr, Arr]:
    """(video times, heights m) of the camera over the floor from the LiDAR: for every ``every``-th record with a normal
    ARKit pose, the points 1 - 5 m away (confidence >= 2) are put in the gravity-aligned world through the pose and the
    height is the mode (4 cm bins) of the points between 0.8 and 2.2 m below the camera. ``flip``: the depth map is the
    video file's rotated-by-180 sensor image (``video.rotationAppliedDeg`` 180: the landscape-right recordings), so the
    image axes are mirrored. NaN where fewer than 200 points qualify."""
    ta, A, trk = sens["arpose_t"], sens["arpose"], sens["arpose_tracking"]
    vt = reader.video_t
    ts, hs = [], []
    sg = -1.0 if flip else 1.0
    edges = np.arange(0.8, 2.2 + 1e-9, 0.04)
    for k in range(0, len(reader), every):
        j = int(_nearest(ta, np.array([vt[k]]))[0])
        if trk[j] != 0 or abs(ta[j] - vt[k]) > 0.1:
            continue
        d, conf, fx, fy, cx, cy = reader.read(k)
        v, u = np.mgrid[0 : d.shape[0] : 4, 0 : d.shape[1] : 4]
        dd = d[::4, ::4]
        m = np.isfinite(dd) & (dd > 1.0) & (dd < 5.0)
        if conf is not None:
            m &= conf[::4, ::4] >= 2
        p = np.stack([sg * (u - cx) / fx * dd, -sg * (v - cy) / fy * dd, -dd], axis=-1)[m]
        below = -(p @ A[j][1, :3])
        below = below[(below > edges[0]) & (below < edges[-1])]
        ts.append(float(vt[k]))
        if len(below) < 200:
            hs.append(float("nan"))
            continue
        hist, e = np.histogram(below, bins=edges)
        hs.append(float(e[int(np.argmax(hist))] + 0.02))
    return np.array(ts), np.array(hs)


def build(sens: dict[str, Any], fps: float = 6.0, lidar_reader: Any = None, lidar_flip: bool = False) -> dict[str, Arr]:
    """The truth arrays of one ARKit recording's sensors dict (``iphone.extract``), see the module docstring."""
    if "arpose" not in sens:
        raise ValueError("the recording has no ARKit pose (arpose lines)")
    ta = sens["arpose_t"]
    tg = np.arange(ta[0], ta[-1], 1.0 / fps)
    out: dict[str, Arr] = {"t": tg}
    out.update(pose_series(sens, tg))
    out["speed2"], out["bearing2"] = chord_speed_bearing(tg, out["x"], out["z"])
    out["psi_w"] = wrap_deg(out["bearing2"] - out["yaw"])
    out["psi_w20"] = running_circ_median(tg, out["psi_w"], 20.0)
    out["floor_h"] = floor_height(sens, tg)
    g = gps_series(sens)
    out.update(g)
    out.update(gps_chords(g, tg))
    if lidar_reader is not None:
        rec = np.full(len(tg), -1, dtype=np.int64)
        gap = np.full(len(tg), np.nan)
        for i, q in enumerate(tg):
            r = lidar_reader.nearest(float(q))
            if r is not None:
                gap[i] = r[1]
                if r[1] <= LIDAR_GAP_S:
                    rec[i] = r[0]
        out["lidar_rec"], out["lidar_gap"] = rec, gap
        out["lidar_h_t"], out["lidar_h"] = lidar_floor_height(lidar_reader, sens, lidar_flip)
    return out


# ----------------------------------------------------------------------------- object truth (LiDAR)


class LidarTruth:
    """The recording's LiDAR as the depth-grid truth map of a frame: ``grid(t)`` = ``(h, w)`` float32 metres (NaN = none) of the
    record nearest to video time ``t`` within 70 ms (``stage_lidar.to_grid``, the engine's provider), else None."""

    def __init__(self, rec: str, media: str = "/media", depth_hw: tuple[int, int] = (68, 120)) -> None:
        from lab.stages import lidar as stage_lidar

        self._to_grid = stage_lidar.to_grid
        self.hw = depth_hw
        tel = f"{media}/{rec}/{rec}.telemetry.jsonl"
        self.reader = stage_lidar.lidar_reader.open(f"{media}/{rec}/{rec}.lidar.bin", stage_lidar.first_frame_host_t(tel))
        self._cache: dict[int, Arr] = {}

    def grid(self, t: float) -> Arr | None:
        k = self.reader.at_video_t(float(t))
        if k is None:
            return None
        if k not in self._cache:
            self._cache.clear()
            self._cache[k] = self._to_grid(self.reader.read(k)[0], self.hw[1], self.hw[0])
        return self._cache[k]


def item_truth(
    grid: Arr | None,
    bbox: Any,
    hfov_deg: float,
    psi_w_deg: float = 0.0,
    low_frac: float = 0.25,
) -> dict[str, float] | None:
    """The LiDAR truth of one item. ``grid`` = the depth-grid LiDAR map, ``bbox`` = [x0, y0, x1, y1] as fractions of the
    image (the hazards' ``bbox``), ``hfov_deg`` the lens. Distance = the median of the measured cells of the item's lowest
    ``low_frac`` of rows (its contact with the ground; the hindsight rule), bearing = the box's centre column through the
    pinhole (+ = right of the camera axis), ``lateral`` = distance * sin(bearing - psi_w) from the walking axis (``psi_w`` =
    the walking axis relative to the camera, + = right: the item at camera bearing b is at b - psi_w from the walking axis),
    ``cover`` = the measured share of the cells. None without a map or without measured cells."""
    if grid is None:
        return None
    h, w = grid.shape
    x0, y0, x1, y1 = (float(v) for v in bbox)
    r1 = min(h, max(1, math.ceil(y1 * h)))
    r0 = min(r1 - 1, max(0, math.floor(y1 * h - max(1.0, low_frac * (y1 - y0) * h))))
    c0, c1 = max(0, math.floor(x0 * w)), min(w, max(math.floor(x0 * w) + 1, math.ceil(x1 * w)))
    cells = grid[r0:r1, c0:c1]
    ok = np.isfinite(cells) & (cells > 0)
    if not ok.any():
        return None
    d = float(np.median(cells[ok]))
    xc = 0.5 * (x0 + x1)
    bearing = math.degrees(math.atan((xc - 0.5) * 2.0 * math.tan(math.radians(hfov_deg) / 2.0)))
    return {
        "distance": d,
        "bearing": bearing,
        "lateral": d * math.sin(math.radians(bearing - psi_w_deg)),
        "cover": float(ok.mean()),
    }


def load(path: str | Path) -> dict[str, Arr]:
    with np.load(path) as z:
        return {k: z[k] for k in z.files}


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("recs", nargs="+")
    ap.add_argument("--out", default=DEFAULT_OUT)
    ap.add_argument("--fps", type=float, default=6.0)
    ap.add_argument("--media", default="/media")
    a = ap.parse_args(argv)
    Path(a.out).mkdir(parents=True, exist_ok=True)
    for rec in a.recs:
        sens = iphone.extract(f"{a.media}/{rec}/{rec}.telemetry.jsonl")
        if sens is None:
            print(f"{rec}: no telemetry")
            continue
        reader = None
        flip = False
        lb = Path(a.media) / rec / f"{rec}.lidar.bin"
        if lb.exists():
            from lab.stages import lidar as stage_lidar

            tel = f"{a.media}/{rec}/{rec}.telemetry.jsonl"
            reader = stage_lidar.lidar_reader.open(str(lb), stage_lidar.first_frame_host_t(tel))
            flip = int(((iphone.read_telemetry(tel)["header"].get("video") or {}).get("rotationAppliedDeg")) or 0) == 180
        tr = build(sens, a.fps, reader, flip)
        np.savez_compressed(Path(a.out) / f"{rec}.npz", **tr)
        fh = tr["floor_h"][np.isfinite(tr["floor_h"])]
        lh = tr["lidar_h"][np.isfinite(tr["lidar_h"])] if "lidar_h" in tr else np.zeros(0)
        print(f"{rec}: {len(tr['t'])} frames, normal {tr['ok'].mean():.3f}, floor-plane height "
              f"{np.median(fh) if len(fh) else float('nan'):.3f} m (n {len(fh)}), LiDAR height "
              f"{np.median(lh) if len(lh) else float('nan'):.3f} m (n {len(lh)})")


if __name__ == "__main__":
    main()
