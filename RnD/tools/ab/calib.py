"""v26.6.5: the calibration harness. Scores the ego estimates of the recordings against the ARKit / GPS truth
(``tools/ab/arkit_truth.py``), per recording and per candidate config, and picks candidates leave-one-recording-out (LORO).

    python tools/ab/calib.py --label base                                   # ARKit walks, shipped config
    python tools/ab/calib.py --label r8 --candidates '{"old": {"ego.imu.timeOffsetS": -0.10, "ego.imu.mobileTimeOffsetS": -0.025,
        "ego.position.timeOffsetS": -0.10}, "new": {"ego.imu.timeOffsetS": 0.0, "ego.imu.mobileTimeOffsetS": 0.0}}'
    python tools/ab/calib.py --label hide --hide-arkit                      # estimates made without the ARKit lines
    python tools/ab/calib.py --label gps --set noarkit                      # 0014 / 0018 / 0019 / 0021 against the GPS truth

Output ``/debug/lab/calib/<label>.json`` + ``.md`` (``--out``). Run in the check / Lab container (media at ``/media``).

What is scored. The estimates are the engine's own offline ego series (no Lab run: no grids, no image): ``sensor_series`` +
``sensor_heading`` (gyro heading, device heading, pitch, cadence, stationary), the step length (GPS, else the body prior), the
speed ``cadence x step`` and the poses built from them: ``legacy`` (the speed along the gyro heading: the shipped pose) and
``fused`` (``engine.position.fuse``). The foe walking yaw needs the image: the offline walk yaw is the GPS one
(``imu.walking_yaw``). Per recording (frame times = the truth grid, 6 fps):

* ``heading`` (vs ARKit yaw, ARKit walks): ``drift_deg_min`` (slope of the difference), ``end_deg`` (difference at the end), ``max_deg``,
  ``short1s_p50`` (change of the difference over 1 s), for the gyro heading, the device heading and the fused heading;
* ``pos30_m`` / ``pos60_m`` (median over windows every 5 s): the displacement over the window in the body frame at the window start
  (forward, right) of the estimate vs ARKit (heading drift and speed error both count); ``speed_ratio30``: the estimate's path /
  ARKit's path over 30 s windows (median); for the GPS-only recordings the estimate's path / the hAcc-gated GPS chord and the chord
  length error;
* ``height``: signed error (m) of the camera height estimates against the ARKit floor plane: ``prior`` = ``heightRatioMobile`` x the
  user height (a run without LiDAR), ``lidar`` = the LiDAR points through the ARKit pose (``arkit_truth.lidar_floor_height``);
* ``height.arplane_*`` (v26.6.9): the causal ARKit floor-plane camera height (``engine.egosignals.arfloor``) vs the LiDAR floor height at each
  LiDAR record (median signed / abs / p90 abs error, cover = the share of records with a value), against ``prior_err_lidar_p50_m`` (the
  phone prior); the gate is p50 < 5 cm;
* ``walk_yaw``: ``imu.walking_yaw`` (GPS course - device heading) vs the ARKit travel bearing - camera yaw (20 s median): median
  signed / absolute error;
* ``walk_yaw_arkit`` (v26.6.10): the causal ARKit travel-direction estimator (``engine.egosignals.arwalk``) vs the same truth, plus its own IQR and cover;
* ``pitch``: |gravity pitch - ARKit pitch| after its median (the mount offset), p50 / p90, and the median offset.

``--hide-arkit``: the estimators get the sensors without the ARKit lines (``lab.stages.collision.mask_sensors``, the
``ego.simulate.drop: ["arkit"]`` group); the truth stays the unmasked one. ``loro``: per held-out recording the candidate with the
lowest mean ``objective`` on the others, scored on the held-out one, against the default candidate.
"""

from __future__ import annotations

import argparse
import copy
import json
import math
import sys
from pathlib import Path
from typing import Any

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
import engine.core.paths  # noqa: E402,F401  (loads src/engine before tests/ shadows it)

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import arkit_truth as truth_mod  # noqa: E402
from engine.egosignals import imu, iphone, series  # noqa: E402
from engine.egosignals.arwalk import ARTravelYaw  # noqa: E402
from engine.egosignals.cadence import hold_last  # noqa: E402
from engine.position import fuse as pos_fuse  # noqa: E402

Arr = np.ndarray[Any, Any]

ARKIT_WALKS = ["Chest-left-iphone-0024", "Chest-right-iphone-0025", "Chest-right-iphone-0026"]
GPS_WALKS = ["Chest-left-iphone-0014", "Chest-right-iphone-0018", "Chest-right-iphone-0019", "Chest-right-iphone-0021"]
DEFAULT_OUT = "/debug/lab/calib"
FPS = 6.0
WINDOW_STEP_S = 5.0

# the LORO objective: the mean of these normalised errors (each 1.0 = "as bad as the scale")
OBJECTIVE_SCALES = {
    "head_drift_deg_min": 1.0,
    "pos30_m": 3.0,
    "speed_ratio_err": 0.05,
    "height_err_m": 0.05,
    "pitch_p50_deg": 0.5,
    "walk_yaw_abs_deg": 3.0,
}


# ----------------------------------------------------------------------------- config


def load_config() -> dict[str, Any]:
    import collision as col

    return copy.deepcopy(col.load_config())


def set_path(cfg: dict[str, Any], dotted: str, value: Any) -> None:
    """``cfg["a"]["b"]["c"] = value`` for ``"a.b.c"``; a missing key (an override of a key the shipped config no longer has) is
    created, so the old variant of a deleted key can be scored."""
    d = cfg
    parts = dotted.split(".")
    for p in parts[:-1]:
        d = d.setdefault(p, {})
    d[parts[-1]] = value


def apply_overrides(cfg: dict[str, Any], overrides: dict[str, Any] | None) -> dict[str, Any]:
    out = copy.deepcopy(cfg)
    for k, v in (overrides or {}).items():
        set_path(out, k.removeprefix("collision."), v)
    return out


def mask_arkit(sens: dict[str, Any]) -> dict[str, Any]:
    """The sensors without the ARKit lines: the group ``arkit`` of ``ego.simulate.drop`` (``lab.stages.collision.SIM_GROUPS``)."""
    from lab.stages import collision as stage_collision

    return stage_collision.mask_sensors(sens, ["arkit"]) or sens


# ----------------------------------------------------------------------------- estimates


def fuse_config(ego: dict[str, Any]) -> dict[str, Any]:
    """The position filter's config as the pipeline passes it: ``ego.position`` with the one clock offset ``ego.imu.timeOffsetS``
    (an ``ego.position.timeOffsetS`` of an older config wins, so the old variant can be scored)."""
    pos = dict(ego.get("position") or {})
    pos.setdefault("timeOffsetS", float((ego.get("imu") or {}).get("timeOffsetS", 0.0)))
    return pos


def body_height_prior(cfg: dict[str, Any], user_h: float | None = None, location: str = "chest") -> tuple[float, float]:
    """(user height m, the phone's camera height prior m = ``heightRatioMobile`` x height)."""
    body = cfg.get("body") or {}
    h = float(user_h if user_h is not None else body.get("defaultUserHeightM", 1.78))
    loc = (body.get("cameraLocations") or {}).get(location) or {}
    return h, h * float(loc.get("heightRatioMobile", 0.79))


def arkit_pose(sens: dict[str, Any], times: Arr, h_gyro: Arr, speed_in: Arr, ego: dict[str, Any]) -> dict[str, Arr] | None:
    """v26.6.7 (``ego.poseSource`` "arkit"): the phone's ARKit pose as the pipeline runs it, frame by frame: ``stages._arkit_heading``
    (offset at the segment start, the gyro bridge across a gap) on ``ARPoseTrack`` fed up to ``t + ego.setupSensorLeadS``; the speed =
    the ARKit chord where it exists (cadence speed otherwise, 0 while stationary), integrated along that heading like the legacy pose.
    None without ``arpose``."""
    from types import SimpleNamespace

    from engine.egosignals.arpose import ARPoseTrack
    from engine.pipeline import stages

    if "arpose" not in sens or not len(sens["arpose"]):
        return None
    track = ARPoseTrack()
    s = SimpleNamespace(
        ar_track=track, ar_src=(sens["arpose_t"], sens["arpose"], sens["arpose_tracking"]), ar_cut=None, ar_off=None, ar_seg=None,
        ar_last=None, ar_last_leg=None, ego_cfg=ego,
    )
    n = len(times)
    heading, speed = np.empty(n), np.empty(n)
    nan = np.isnan(speed_in)
    for i, t in enumerate(times):
        f = SimpleNamespace(t=float(t), heading=float(h_gyro[i]), ego_pose={})
        stages._arkit_heading(s, f)  # type: ignore[arg-type]
        heading[i] = f.heading
        v = track.speed(float(t))
        speed[i] = v if v is not None and speed_in[i] != 0.0 else (0.0 if nan[i] else speed_in[i])
    dt = np.diff(times, prepend=times[0])
    hr = np.radians(heading)
    return {"x": np.cumsum(speed * dt * np.sin(hr)), "y": np.cumsum(speed * dt * np.cos(hr)), "heading": heading}


def arfloor_series(sens: dict[str, Any], times: Arr, ch_cfg: dict[str, Any] | None, lead_s: float = 0.10) -> Arr:
    """v26.6.9: the causal ARKit floor-plane camera height (``engine.egosignals.arfloor``) per grid time (NaN until it has a value; the
    sensors are read up to ``t + lead_s``, the pipeline's non-causal setup lead)."""
    from engine.egosignals.arfloor import ARFloorHeight

    out = np.full(len(times), np.nan)
    af = ARFloorHeight((ch_cfg or {}).get("arkitPlane"))
    af.set_source(sens)
    if not af.available:
        return out
    for i, t in enumerate(times):
        v = af.update(float(t), float(t) + lead_s)
        if v is not None:
            out[i] = v
    return out


def estimate(sens: dict[str, Any], times: Arr, cfg: dict[str, Any], user_h: float | None = None) -> dict[str, Any]:
    """The offline ego estimates at ``times`` (see the module docstring)."""
    ego = cfg["ego"]
    hfov = float((sens.get("lens") or {}).get("hfovDeg", 65.0))
    sser = series.sensor_series(sens, None, times, ego, hfov)
    if sser is None:
        raise series.NoImuError("no usable IMU")
    series.sensor_heading(sser, sser["stat_imu"], ego)
    cad, stat = sser["cad"], sser["stat_imu"]
    h_user, h_prior = body_height_prior(cfg, user_h)
    step = h_user * float(cfg["body"].get("stepRatio", 0.415))
    step_src = "prior"
    sl = {**(ego.get("gps") or {}), **(ego.get("stepLength") or {})}
    if sl.get("source", "auto") == "auto":
        g = imu.gps_step_length(sser["s"], sser["mt"], cad, stat, sl)
        if g is not None:
            step, step_src = float(g["stepM"]), "gps"
    # the pipeline's speed input: cadence x step, held over the cadence window (nan = unknown; the legacy pose counts it as 0)
    speed_in = hold_last(times, np.where(stat, 0.0, cad * step), float(ego["cadenceWindowSeconds"]))
    speed = np.nan_to_num(speed_in)
    dt = np.diff(times, prepend=times[0])
    h_gyro = sser["heading_imu"]
    hr = np.radians(h_gyro)
    legacy = {"x": np.cumsum(speed * dt * np.sin(hr)), "y": np.cumsum(speed * dt * np.cos(hr)), "heading": h_gyro}
    fused = pos_fuse.run(times, sser["s"], cad, stat, speed_in, fuse_config(ego))
    ark = arkit_pose(sens, times, h_gyro, speed_in, ego)
    arfloor = arfloor_series(sens, times, (cfg.get("depth") or {}).get("cameraHeight"), float(ego.get("setupSensorLeadS", 0.10)))
    out: dict[str, Any] = {
        "times": times,
        "sser": sser,
        "step_m": step,
        "step_source": step_src,
        "speed": speed,
        "height_prior_m": h_prior,
        "legacy": legacy,
        "fused": {"x": fused["x"], "y": fused["y"], "heading": fused["headingDeg"]},
        "pitch": sser["pitch"],
        "arfloor": arfloor,
    }
    if ark is not None:
        out["arkit"] = ark
    if "heading_dev" in sser:
        out["heading_dev"] = sser["heading_dev"]
    if "heading_dev_abs" in sser:
        psi, valid, info = imu.walking_yaw(
            sser["s"], times, sser["heading_dev_abs"], {**(ego.get("gps") or {}), **(ego.get("walkYaw") or {})}
        )
        out["walk_yaw"], out["walk_yaw_valid"], out["walk_yaw_info"] = psi, valid, info
    if "arpose" in sens:  # v26.6.10: the causal ARKit travel-direction walking yaw (``ego.walkingFrame`` "arkit")
        ar = ARTravelYaw((ego.get("arkitWalk") or None))
        ar.set_source(sens)
        lead = float(ego.get("setupSensorLeadS", 0.10))
        vals = [ar.update(float(t), float(t) + lead) for t in times]
        out["walk_yaw_arkit"] = np.array([0.0 if v is None else v for v in vals])
        out["walk_yaw_arkit_valid"] = np.array([v is not None for v in vals])
    return out


# ----------------------------------------------------------------------------- scoring


def _pct(v: Arr, q: float) -> float:
    v = v[np.isfinite(v)]
    return float(np.percentile(v, q)) if len(v) else float("nan")


def _med(v: Arr) -> float:
    v = np.asarray(v, dtype=float)
    v = v[np.isfinite(v)]
    return float(np.median(v)) if len(v) else float("nan")


def heading_error(est_deg: Arr, truth_yaw: Arr, t: Arr) -> dict[str, float]:
    """Drift of an estimated heading (0 at the start) from the ARKit yaw: the difference's slope (deg/min), its end value
    (referenced to its first valid sample), its largest magnitude and the p50 of its change over 1 s."""
    d = np.asarray(est_deg, dtype=float) - truth_yaw
    m = np.isfinite(d)
    if m.sum() < 10:
        return {k: float("nan") for k in ("drift_deg_min", "end_deg", "max_deg", "short1s_p50")}
    tt, dd = t[m], d[m]
    dd = dd - dd[0]
    slope = float(np.polyfit(tt, dd, 1)[0] * 60.0)
    k = max(1, round(1.0 / float(np.median(np.diff(t)))))
    short = np.abs(dd[k:] - dd[:-k])
    return {
        "drift_deg_min": slope,
        "end_deg": float(dd[-1]),
        "max_deg": float(np.abs(dd).max()),
        "short1s_p50": float(np.median(short)) if len(short) else float("nan"),
    }


def body_displacement(x: Arr, y: Arr, h_deg: Arr, i0: int, i1: int, arkit: bool) -> tuple[float, float] | None:
    """(forward, right) displacement from sample i0 to i1 in the body frame at i0. ``arkit``: (x, z) of the ARKit world."""
    dx, dy = x[i1] - x[i0], y[i1] - y[i0]
    h = math.radians(h_deg[i0])
    if not all(math.isfinite(v) for v in (dx, dy, h)):
        return None
    if arkit:  # forward (sin h, -cos h), right (cos h, sin h)
        return dx * math.sin(h) - dy * math.cos(h), dx * math.cos(h) + dy * math.sin(h)
    return dx * math.sin(h) + dy * math.cos(h), dx * math.cos(h) - dy * math.sin(h)


def position_error(est: dict[str, Arr], tr: dict[str, Arr], window_s: float) -> float:
    """Median over windows (every 5 s) of |displacement_est - displacement_arkit| in the body frame at the window start."""
    t = tr["t"]
    k = round(window_s * FPS)
    errs = []
    for i0 in range(0, len(t) - k, round(WINDOW_STEP_S * FPS)):
        a = body_displacement(est["x"], est["y"], est["heading"], i0, i0 + k, False)
        b = body_displacement(tr["x"], tr["z"], tr["yaw"], i0, i0 + k, True)
        if a is not None and b is not None:
            errs.append(math.hypot(a[0] - b[0], a[1] - b[1]))
    return float(np.median(errs)) if errs else float("nan")


def path_length(x: Arr, y: Arr, i0: int, i1: int) -> float:
    dx, dy = np.diff(x[i0 : i1 + 1]), np.diff(y[i0 : i1 + 1])
    d = np.hypot(dx, dy)
    return float(d.sum()) if np.isfinite(d).all() else float("nan")


def speed_ratio(est_x: Arr, est_y: Arr, tr_x: Arr, tr_y: Arr, window_s: float = 30.0, min_m: float = 10.0) -> float:
    """Median over 30 s windows of the estimate's path length / ARKit's path length (windows with >= ``min_m`` of ARKit path)."""
    k = round(window_s * FPS)
    r = []
    for i0 in range(0, len(est_x) - k, round(WINDOW_STEP_S * FPS)):
        b = path_length(tr_x, tr_y, i0, i0 + k)
        if math.isfinite(b) and b >= min_m:
            r.append(path_length(est_x, est_y, i0, i0 + k) / b)
    return float(np.median(r)) if r else float("nan")


def gps_speed_ratio(est_x: Arr, est_y: Arr, tr: dict[str, Arr], window: int = 30, min_m: float = 10.0) -> tuple[float, float]:
    """(median path / gated GPS chord, median |path - chord| m) over ``window`` s windows: the GPS-only truth of a recording
    without ARKit (the path is longer than the chord on a bend: a ratio a few % above the truth ratio is expected)."""
    k = round(window * FPS)
    ch = tr[f"chord{window}_m"]
    r, e = [], []
    for i0 in range(0, len(est_x) - k, round(WINDOW_STEP_S * FPS)):
        c = ch[i0]
        if not (math.isfinite(c) and c >= min_m):
            continue
        p = path_length(est_x, est_y, i0, i0 + k)
        if math.isfinite(p):
            r.append(p / c)
            e.append(abs(math.hypot(est_x[i0 + k] - est_x[i0], est_y[i0 + k] - est_y[i0]) - c))
    return (float(np.median(r)), float(np.median(e))) if r else (float("nan"), float("nan"))


def score_arkit(est: dict[str, Any], tr: dict[str, Arr]) -> dict[str, Any]:
    """The metrics of one ARKit walk (see the module docstring); ``est`` = ``estimate`` output on ``tr["t"]``."""
    t = tr["t"]
    m: dict[str, Any] = {"n_frames": int(len(t)), "normal_frac": float(tr["ok"].mean())}
    m["heading_gyro"] = heading_error(est["legacy"]["heading"], tr["yaw"], t)
    if "heading_dev" in est:
        m["heading_device"] = heading_error(est["heading_dev"], tr["yaw"], t)
    m["heading_fused"] = heading_error(est["fused"]["heading"], tr["yaw"], t)
    if "arkit" in est:  # v26.6.7
        m["heading_arkit"] = heading_error(est["arkit"]["heading"], tr["yaw"], t)
    for name in ("legacy", "fused", "arkit"):
        if name == "arkit" and "arkit" not in est:
            continue
        e = est[name]
        m[f"pos30_{name}_m"] = position_error(e, tr, 30.0)
        m[f"pos60_{name}_m"] = position_error(e, tr, 60.0)
        m[f"speed_ratio30_{name}"] = speed_ratio(e["x"], e["y"], tr["x"], tr["z"])
    fh = _med(tr["floor_h"])
    m["height"] = {
        "floor_plane_m": fh,
        "prior_m": est["height_prior_m"],
        "prior_err_m": est["height_prior_m"] - fh,
    }
    if "lidar_h" in tr:
        lh = _med(tr["lidar_h"])
        m["height"].update({"lidar_m": lh, "lidar_err_m": lh - fh})
    if "lidar_h" in tr and np.isfinite(est["arfloor"]).any():  # v26.6.9: the causal ARKit floor height vs the LiDAR floor height
        j = np.clip(np.searchsorted(tr["t"], tr["lidar_h_t"]), 0, len(tr["t"]) - 1)
        a, lh = est["arfloor"][j], tr["lidar_h"]
        v = np.isfinite(a) & np.isfinite(lh)
        if v.any():
            e = a[v] - lh[v]
            m["height"].update(
                {
                    "arplane_cover": float(v.sum() / max(1, np.isfinite(lh).sum())),
                    "arplane_err_med_m": float(np.median(e)),
                    "arplane_err_p50_m": float(np.median(np.abs(e))),
                    "arplane_err_p90_m": float(np.percentile(np.abs(e), 90)),
                    "prior_err_lidar_p50_m": float(np.median(np.abs(est["height_prior_m"] - lh[np.isfinite(lh)]))),
                }
            )
    pe = est["pitch"] - tr["pitch"]
    off = _med(pe)
    ae = np.abs(pe - off)
    m["pitch"] = {"offset_deg": off, "p50_deg": _pct(ae, 50), "p90_deg": _pct(ae, 90)}
    if "walk_yaw" in est:
        v = est["walk_yaw_valid"] & np.isfinite(tr["psi_w20"])
        err = est["walk_yaw"][v] - tr["psi_w20"][v]
        m["walk_yaw"] = {
            "n_valid": int(v.sum()),
            "truth_median_deg": _med(tr["psi_w20"]),
            "median_err_deg": _med(err),
            "abs_p50_deg": _pct(np.abs(err), 50),
            "iqr_deg": _pct(est["walk_yaw"][v], 75) - _pct(est["walk_yaw"][v], 25),
            "cover": float(est["walk_yaw_valid"].mean()),
        }
    if "walk_yaw_arkit" in est:  # v26.6.10: vs the centred 20 s median of the truth, and the trailing 20 s (what a causal estimator can know)
        v = est["walk_yaw_arkit_valid"] & np.isfinite(tr["psi_w20"])
        e = est["walk_yaw_arkit"][v]
        trail = np.full(len(tr["t"]), np.nan)
        for i in range(len(trail)):
            w = tr["psi_w"][max(0, i - int(20 * FPS)) : i + 1]
            w = w[np.isfinite(w)]
            if len(w) >= 10:
                trail[i] = float(np.median(w))
        vt = est["walk_yaw_arkit_valid"] & np.isfinite(trail)
        m["walk_yaw_arkit"] = {
            "n_valid": int(v.sum()),
            "cover": float(est["walk_yaw_arkit_valid"].mean()),
            "median_deg": _med(e),
            "iqr_deg": _pct(e, 75) - _pct(e, 25),
            "median_err_deg": _med(e - tr["psi_w20"][v]),
            "abs_p50_deg": _pct(np.abs(e - tr["psi_w20"][v]), 50),
            "abs_p90_deg": _pct(np.abs(e - tr["psi_w20"][v]), 90),
            "trail_abs_p50_deg": _pct(np.abs(est["walk_yaw_arkit"][vt] - trail[vt]), 50),
        }
    return m


def score_gps(est: dict[str, Any], tr: dict[str, Arr]) -> dict[str, Any]:
    """The metrics of a recording without ARKit: the speed against the gated GPS chords (``tr`` from ``build_gps``)."""
    m: dict[str, Any] = {"n_frames": int(len(tr["t"]))}
    for name in ("legacy", "fused"):
        e = est[name]
        for w in (30, 60):
            ratio, err = gps_speed_ratio(e["x"], e["y"], tr, w)
            m[f"gps_ratio{w}_{name}"] = ratio
            m[f"gps_chord{w}_err_{name}_m"] = err
    m["gps_fix_gated_frac"] = float(np.isfinite(tr["chord30_m"]).mean())
    return m


def build_gps(sens: dict[str, Any], fps: float = FPS) -> dict[str, Arr]:
    """The GPS-only truth grid of a recording without ARKit."""
    ft = sens["frame_t"]
    tg = np.arange(float(ft[0]), float(ft[-1]), 1.0 / fps)
    g = truth_mod.gps_series(sens)
    out = {"t": tg, **g, **truth_mod.gps_chords(g, tg)}
    return out


def objective_terms(m: dict[str, Any]) -> dict[str, float]:
    """The scalar errors the LORO objective is made of (NaN terms are skipped by ``objective``)."""
    if "heading_gyro" in m:
        return {
            "head_drift_deg_min": abs(m["heading_gyro"]["drift_deg_min"]),
            "pos30_m": m["pos30_legacy_m"],
            "speed_ratio_err": abs(m["speed_ratio30_legacy"] - 1.0),
            "height_err_m": abs(m["height"].get("lidar_err_m", m["height"]["prior_err_m"])),
            "pitch_p50_deg": m["pitch"]["p50_deg"],
            "walk_yaw_abs_deg": m.get("walk_yaw", {}).get("abs_p50_deg", float("nan")),
        }
    return {"speed_ratio_err": abs(m["gps_ratio30_legacy"] - 1.0), "pos30_m": m["gps_chord30_err_legacy_m"]}


def objective(m: dict[str, Any]) -> float:
    terms = [v / OBJECTIVE_SCALES[k] for k, v in objective_terms(m).items() if math.isfinite(v)]
    return float(np.mean(terms)) if terms else float("nan")


def loro(table: dict[str, dict[str, dict[str, Any]]], default: str) -> dict[str, Any]:
    """Leave-one-recording-out over the candidates. ``table[candidate][rec]`` = a ``score_*`` dict. Per held-out recording the
    candidate with the lowest mean ``objective`` on the OTHER recordings is picked and scored on the held-out one; compared with
    the ``default`` candidate on the same recording. Returns {rec: {pick, held, default, delta}, mean_delta}."""
    recs = sorted(next(iter(table.values())))
    obj = {c: {r: objective(m) for r, m in rr.items()} for c, rr in table.items()}
    rows: dict[str, Any] = {}
    for r in recs:
        rest = [x for x in recs if x != r]
        train = {c: float(np.nanmean([obj[c][x] for x in rest])) if rest else float("nan") for c in obj}
        pick = min(train, key=lambda c: (math.inf if math.isnan(train[c]) else train[c]))
        rows[r] = {
            "pick": pick,
            "held": obj[pick][r],
            "default": obj[default][r],
            "delta": obj[pick][r] - obj[default][r],
            "train": train,
        }
    rows["mean_delta"] = float(np.nanmean([rows[r]["delta"] for r in recs])) if recs else float("nan")
    return rows


# ----------------------------------------------------------------------------- run


def load_truth(rec: str, truth_dir: str, media: str, sens: dict[str, Any], arkit: bool) -> dict[str, Arr]:
    f = Path(truth_dir) / f"{rec}.npz"
    if f.exists():
        return truth_mod.load(f)
    return truth_mod.build(sens, FPS) if arkit else build_gps(sens)


def evaluate(
    recs: list[str],
    candidates: dict[str, dict[str, Any]],
    hide_arkit: bool = False,
    truth_dir: str = f"{DEFAULT_OUT}/truth",
    media: str = "/media",
) -> dict[str, dict[str, dict[str, Any]]]:
    """``table[candidate][rec]`` = the metrics. The truth comes from the unmasked sensors."""
    base = load_config()
    out: dict[str, dict[str, dict[str, Any]]] = {c: {} for c in candidates}
    for rec in recs:
        sens = iphone.extract(f"{media}/{rec}/{rec}.telemetry.jsonl")
        if sens is None:
            continue
        has_ark = "arpose" in sens
        tr = load_truth(rec, truth_dir, media, sens, has_ark)
        s_est = mask_arkit(sens) if hide_arkit else sens
        for cname, ov in candidates.items():
            est = estimate(s_est, tr["t"], apply_overrides(base, ov))
            out[cname][rec] = score_arkit(est, tr) if has_ark else score_gps(est, tr)
    return out


def gate_a(table: dict[str, dict[str, dict[str, Any]]], truth_dir: str) -> dict[str, dict[str, Any]]:
    """The numbers of the planning table, per ARKit walk, from the truth files and the first candidate."""
    first = next(iter(table.values()))
    rows: dict[str, dict[str, Any]] = {}
    for rec, m in first.items():
        f = Path(truth_dir) / f"{rec}.npz"
        if "heading_gyro" not in m or not f.exists():
            continue
        z = truth_mod.load(f)
        k = round(30 * FPS)
        ax = np.hypot(z["x"][k:] - z["x"][:-k], z["z"][k:] - z["z"][:-k])
        g, d = z["chord30_m"][:-k], z["doppler30_m"][:-k]
        s = np.isfinite(ax) & np.isfinite(g) & (g > 10)
        rows[rec] = {
            "heading_end_deg": m["heading_gyro"]["end_deg"],
            "heading_max_deg": m["heading_gyro"]["max_deg"],
            "heading_device_end_deg": m.get("heading_device", {}).get("end_deg"),
            "arkit_over_gps": float(np.median(ax[s] / g[s])) if s.any() else float("nan"),
            "doppler_over_gps": float(np.median(d[s] / g[s])) if s.any() else float("nan"),
            "floor_plane_m": m["height"]["floor_plane_m"],
            "lidar_m": m["height"].get("lidar_m"),
            "psi_w_median_deg": m.get("walk_yaw", {}).get("truth_median_deg"),
            "pitch_p50_deg": m["pitch"]["p50_deg"],
            "normal_frac": m["normal_frac"],
        }
    return rows


def to_markdown(label: str, result: dict[str, Any]) -> str:
    L = [f"# calib `{label}`", "", f"hide ARKit: {result['hideArkit']}, recordings: {', '.join(result['recs'])}", ""]
    if result.get("gateA"):
        L += ["## Gate A (per ARKit walk)", "", "| walk | gyro heading end / max (deg) | device heading end (deg) | ARKit / GPS (30 s) | Doppler / GPS | floor plane (m) | LiDAR (m) | psi_w ARKit (deg) | pitch p50 (deg) | normal |",
              "|---|---|---|---|---|---|---|---|---|---|"]
        for r, g in result["gateA"].items():
            f = lambda v, n=2: "-" if v is None or (isinstance(v, float) and math.isnan(v)) else f"{v:.{n}f}"  # noqa: E731
            L.append(f"| {r[-4:]} | {f(g['heading_end_deg'], 1)} / {f(g['heading_max_deg'], 1)} | {f(g['heading_device_end_deg'], 1)} | {f(g['arkit_over_gps'])} | {f(g['doppler_over_gps'])} | {f(g['floor_plane_m'])} | {f(g['lidar_m'])} | {f(g['psi_w_median_deg'], 1)} | {f(g['pitch_p50_deg'], 2)} | {f(g['normal_frac'], 3)} |")
        L.append("")
    for cname, per in result["table"].items():
        L += [f"## candidate `{cname}`", ""]
        flat = {r: _flatten(m) for r, m in per.items()}
        keys = sorted({k for m in flat.values() for k in m})
        L += ["| metric | " + " | ".join(r[-4:] for r in flat) + " |", "|---|" + "---|" * len(flat)]
        for k in keys:
            L.append(f"| {k} | " + " | ".join(_fmt(flat[r].get(k)) for r in flat) + " |")
        L.append("")
    if result.get("loro"):
        L += ["## LORO", "", "| held-out | pick | held objective | default objective | delta |", "|---|---|---|---|---|"]
        for r, v in result["loro"].items():
            if r == "mean_delta":
                continue
            L.append(f"| {r[-4:]} | {v['pick']} | {v['held']:.3f} | {v['default']:.3f} | {v['delta']:+.3f} |")
        L.append(f"\nmean delta {result['loro']['mean_delta']:+.3f} (negative = the LORO pick beats the default)")
    return "\n".join(L) + "\n"


def _flatten(m: dict[str, Any], prefix: str = "") -> dict[str, float]:
    out: dict[str, float] = {}
    for k, v in m.items():
        if isinstance(v, dict):
            out.update(_flatten(v, f"{prefix}{k}."))
        elif isinstance(v, (int, float)):
            out[f"{prefix}{k}"] = float(v)
    return out


def _fmt(v: Any) -> str:
    return "-" if v is None or (isinstance(v, float) and math.isnan(v)) else f"{v:.3f}"


def resolve_recs(spec: str, media: str) -> list[str]:
    if spec == "arkit":
        return ARKIT_WALKS
    if spec == "noarkit":
        return GPS_WALKS
    if spec == "all":
        return ARKIT_WALKS + GPS_WALKS
    return [r for r in spec.split(",") if r]


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--label", required=True)
    ap.add_argument("--set", default="arkit", help="arkit | noarkit | all | comma list of recordings")
    ap.add_argument("--candidates", default="{}", help="JSON {name: {dotted collision key: value}}; default {'default': {}}")
    ap.add_argument("--default", default=None, help="the candidate LORO compares with (default: the first)")
    ap.add_argument("--hide-arkit", action="store_true")
    ap.add_argument("--out", default=DEFAULT_OUT)
    ap.add_argument("--media", default="/media")
    a = ap.parse_args(argv)
    cands = json.loads(a.candidates) or {"default": {}}
    recs = resolve_recs(a.set, a.media)
    truth_dir = f"{a.out}/truth"
    table = evaluate(recs, cands, a.hide_arkit, truth_dir, a.media)
    result: dict[str, Any] = {
        "label": a.label,
        "recs": recs,
        "hideArkit": a.hide_arkit,
        "candidates": cands,
        "table": table,
        "gateA": gate_a(table, truth_dir),
    }
    if len(cands) > 1 and len(recs) > 1:
        result["loro"] = loro(table, a.default or next(iter(cands)))
    Path(a.out).mkdir(parents=True, exist_ok=True)
    (Path(a.out) / f"{a.label}.json").write_text(json.dumps(result, indent=1, default=float))
    (Path(a.out) / f"{a.label}.md").write_text(to_markdown(a.label, result))
    print(to_markdown(a.label, result))


if __name__ == "__main__":
    main()
