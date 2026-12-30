"""IMU and GPS derived signals: heading (yaw about gravity), pitch / roll, bob / sway, motion energy, GPS course and
step length."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, cast

import numpy as np
import numpy.typing as npt

if TYPE_CHECKING:
    from engine.egosignals.grid import Grid

Arr = npt.NDArray[Any]


@dataclass(frozen=True)
class IMUSeed:
    """v26.7.0 (run-anchored series): what the whole run holds before the first sample of a tail crop of the IMU
    stream. The running sums are the whole run's ``smooth`` / heading sums at that sample (numpy adds in order, so a
    tail seeded with them gives the whole run's values bit for bit); the first rows of the tail (one smoothing
    window) are not final."""

    cs_accl: Arr  # (3,) running sum of the accelerometer rows
    cs_an: Arr  # (1,) of |accl|, |accl|^2, |gyro|, |gyro|^2 (``motion_energy``)
    cs_an2: Arr
    cs_gn: Arr
    cs_gn2: Arr
    cum: float  # running sum of rate * dt (rad) up to the sample before row ``skip`` of the tail
    skip: int  # the tail's first rows have a truncated smoothing window: the heading sum starts at row ``skip``
    origin: float  # the heading (deg) at the first motion time of the whole run (``h[0]``)


def smooth(t: Arr, x: Arr, win_s: float, seed: Arr | None = None) -> Arr:
    """Centred moving average over ``win_s`` seconds of an irregularly stamped (N, C) signal, edges averaged over what
    exists. ``seed``: the (C,) running sum of the rows before ``x[0]`` (a tail of a longer signal)."""
    x = np.asarray(x, dtype=float)
    if len(t) < 2 or win_s <= 0:
        return x.copy()
    lo = np.searchsorted(t, t - win_s / 2.0, side="left")
    hi = np.searchsorted(t, t + win_s / 2.0, side="right")
    cs = (
        np.vstack([np.zeros((1, x.shape[1])), np.cumsum(x, axis=0)])
        if seed is None
        else np.cumsum(np.vstack([seed[None, :], x]), axis=0)
    )
    return cast("Arr", (cs[hi] - cs[lo]) / np.maximum(hi - lo, 1)[:, None])


def default_imu_cfg() -> dict[str, Any]:
    return {
        "yawSign": -1.0,
        "gravityTauS": 0.5,
        "yawGravityTauS": 1.0,
        "accelUpAxis": 0,
        "accelRightAxis": 1,
        "accelForwardAxis": 2,
        "pitchSign": -1.0,
        "rollSign": -1.0,
        "biasMinStationaryS": 2.0,
        "biasLowFraction": 0.2,
        "timeOffsetS": -0.10,
    }


def gravity_unit(s: dict[str, Any], tau_s: float, seed: IMUSeed | None = None) -> Arr:
    """Low-passed accelerometer (the gravity direction, reaction convention) per accel sample, unit length."""
    g = smooth(s["accl_t"], s["accl"], tau_s, None if seed is None else seed.cs_accl)
    n = np.linalg.norm(g, axis=1, keepdims=True)
    return cast("Arr", g / np.maximum(n, 1e-9))


def yaw_rate(s: dict[str, Any], cfg: dict[str, Any] | None = None, seed: IMUSeed | None = None) -> tuple[Arr, Arr]:
    """(gyro times, yaw rate rad/s about gravity; + = turning right). Rate = sign x (gyro . gravity unit), the gyro
    channel order equals the accelerometer channel order as stored."""
    c = {**default_imu_cfg(), **(cfg or {})}
    gu = gravity_unit(s, c["yawGravityTauS"], seed)
    gx = np.stack([np.interp(s["gyro_t"], s["accl_t"], gu[:, j]) for j in range(3)], axis=1)
    return s["gyro_t"], float(c["yawSign"]) * (s["gyro"] * gx).sum(axis=1)


def spans(t: Arr, flag: Arr, min_s: float) -> list[tuple[float, float]]:
    out, start = [], None
    for k in range(len(t)):
        if flag[k] and start is None:
            start = t[k]
        if (not flag[k] or k == len(t) - 1) and start is not None:
            end = t[k]
            if end - start >= min_s:
                out.append((float(start), float(end)))
            start = None
    return out


def estimate_bias(
    gt: Arr, rate: Arr, stat_t: Any = None, stat: Any = None, cfg: dict[str, Any] | None = None
) -> tuple[Arr, str]:
    """(bias rad/s per gyro sample, source). Bias = median rate over the stationary spans >= ``biasMinStationaryS``
    (interpolated between the spans, constant outside); without such spans the median rate of the clip's lowest-|rate|
    ``biasLowFraction`` of samples."""
    c = {**default_imu_cfg(), **(cfg or {})}
    if stat_t is not None and stat is not None and len(stat_t) > 1:
        flag = np.asarray(stat, dtype=bool)
        centers, vals = [], []
        for a, b in spans(np.asarray(stat_t, dtype=float), flag, c["biasMinStationaryS"]):
            m = (gt >= a) & (gt <= b)
            if m.sum() > 50:
                centers.append(0.5 * (a + b))
                vals.append(float(np.median(rate[m])))
        if centers:
            return np.interp(gt, centers, vals), "stationary"
    if len(rate) < 100:
        return np.zeros_like(rate), "none"
    order = np.argsort(np.abs(rate))[: max(50, int(len(rate) * c["biasLowFraction"]))]
    return np.full_like(rate, float(np.median(rate[order]))), "lowest"


def heading_series(
    s: dict[str, Any],
    times: Any,
    stat_t: Any = None,
    stat: Any = None,
    cfg: dict[str, Any] | None = None,
    seed: IMUSeed | None = None,
    trace: dict[str, Any] | None = None,
) -> tuple[Arr, dict[str, Any]]:
    """Heading in degrees at ``times`` (0 at the first time; + = right turn, same sign as the flow heading) and an info
    dict {"biasDegPerS", "biasSource"}.

    v26.7.0 (run-anchored series): with a ``seed`` ``s`` is a tail of the IMU stream (device-corrected gyro only) and
    the heading is the whole run's, origin included; ``trace`` receives the running sum ``cum`` (rad), the gyro times
    ``gt`` and the heading at ``times[0]`` before the origin is removed (``h0``)."""
    gt, rate = yaw_rate(s, cfg, seed)
    if "gyro_bias_corrected" in s and bool(np.asarray(s["gyro_bias_corrected"])):
        bias, src = np.zeros_like(rate), "device"  # the device already removed the gyro bias (CoreMotion, v26.5.0)
    else:
        bias, src = estimate_bias(gt, rate, stat_t, stat, cfg)
    dt = np.diff(gt, prepend=gt[0])
    dt[0] = 0.0
    terms = (rate - bias) * dt
    if seed is None:
        run = np.cumsum(terms)
    else:  # the whole run's sum from row ``skip`` on (the rows before it are not final: nan)
        run = np.full(len(terms), np.nan)
        run[seed.skip :] = np.cumsum(np.concatenate([[seed.cum], terms[seed.skip :]]))[1:]
    cum = np.degrees(run)
    times = np.asarray(times, dtype=float)
    off = float(
        (cfg or {}).get("timeOffsetS", 0.0)
    )  # the video frame at t shows what the gyro felt at t + off (video lags: off < 0)
    h = np.interp(times + off, gt, cum)
    if trace is not None:
        trace.update(cum=run, gt=gt, h0=float(h[0]) if len(h) else 0.0)
    if seed is not None:
        return h - seed.origin, {"biasDegPerS": round(float(np.degrees(np.median(bias))), 4), "biasSource": src}
    return h - h[0] if len(h) else h, {"biasDegPerS": round(float(np.degrees(np.median(bias))), 4), "biasSource": src}


def attitude_heading(q: Any) -> Arr:
    """Heading of the camera axis (deg, + = clockwise seen from above = a right turn, same sign as ``heading_series``),
    one value per attitude sample ``q`` ((N, 4) x y z w, CoreMotion ``attitude.quaternion``), NaN where unusable.

    CoreMotion's quaternion rotates a device vector into the reference frame (checked on the recording:
    ``R^T (0, 0, -1)`` equals the device-frame gravity). The reference frame is right handed with z up, so the
    heading is clockwise from its x axis (magnetic north for ``xMagneticNorthZVertical``). The back camera looks along
    the device's -z, so the camera axis in the reference frame is ``-R[:, 2]``: ``f_x = -2 (xz + yw)``,
    ``f_y = -2 (yz - xw)`` and the heading is ``-atan2(f_y, f_x)``. Unusable: a non-finite or non-unit quaternion, or
    a camera axis within ~15 deg of the vertical (the horizontal part of the axis below 0.25)."""
    q = np.asarray(q, dtype=float).reshape(-1, 4)
    x, y, z, w = q.T
    with np.errstate(invalid="ignore"):
        ok = np.isfinite(q).all(axis=1) & (np.abs(np.linalg.norm(q, axis=1) - 1.0) < 0.1)
        fx = -2.0 * (x * z + y * w)
        fy = -2.0 * (y * z - x * w)
        ok &= np.hypot(fx, fy) >= 0.25
        h = -np.degrees(np.arctan2(fy, fx))
    return np.where(ok, h, np.nan)


def device_heading_series(
    s: dict[str, Any], times: Any, cfg: dict[str, Any] | None = None
) -> tuple[Arr, Arr, dict[str, Any]] | None:
    """v26.5.1 (``ego.headingSource`` "device"): the heading from the phone's own fused attitude, at ``times``.

    Returns (relative heading: deg, 0 at the first time, + = right turn, unwrapped, "only changes are used"; absolute
    heading: the same series with the first sample's value kept, clockwise from the attitude reference frame's x axis,
    NOT wrapped; info {"source": "q" | "headingDeg", "usable": fraction}) or None when the sensors carry neither the
    quaternion ``q`` nor CoreMotion's ``headingDeg``. The quaternion is preferred; ``headingDeg`` (-1 / NaN =
    invalid) is the fallback. The same video-lag ``timeOffsetS`` as the gyro heading is applied."""
    t = s.get("heading_t")
    if t is None or len(t) < 2:
        return None
    t = np.asarray(t, dtype=float)
    src, h = "q", None
    if "q" in s and len(s["q"]) == len(t):
        h = attitude_heading(s["q"])
    if h is None or np.isfinite(h).mean() < 0.5:
        raw = np.asarray(s.get("heading", np.full(len(t), np.nan)), dtype=float)
        if len(raw) != len(t):
            return None
        raw = np.where(raw >= 0.0, raw, np.nan)
        src, h = "headingDeg", raw
    ok = np.isfinite(h)
    if ok.mean() < 0.5:
        return None
    t, h = t[ok], np.degrees(np.unwrap(np.radians(h[ok])))
    off = float((cfg or {}).get("timeOffsetS", 0.0))
    times = np.asarray(times, dtype=float)
    ha = np.interp(times + off, t, h)
    if not len(ha):
        return None
    return ha - ha[0], ha, {"source": src, "usable": round(float(ok.mean()), 3)}


def walking_yaw(
    s: dict[str, Any], times: Any, heading_abs: Any, cfg: dict[str, Any] | None = None
) -> tuple[Arr, Arr, dict[str, Any]]:
    """v26.5.1 (``ego.walkingFrame``, user Q1: the lane, "ahead" and the spoken clock follow the WALKING direction).
    psi_w(t) = the walking direction relative to the camera axis, degrees, + = the walking direction is to the right of
    where the camera looks (an item at camera bearing b is at b - psi_w from the walking axis).

    Sign test: a camera yawed 10 deg LEFT of the walking direction looks along heading H - 10 while the user walks along
    course H, so course - heading = +10 = psi_w; the item dead ahead in the walking direction (camera bearing +10) is
    at 10 - 10 = 0 deg, clock 12.

    ``heading_abs`` = the camera heading in the same sense as the GPS course (clockwise from north), on ``times``: only
    ABSOLUTE headings give a psi_w (the device attitude; a gyro heading starts at 0 so its constant offset to the
    course is not separable from psi_w). The course is the chord of the good fixes (fix >= ``minFix``, DOP <=
    ``maxDop``; DOP = hAcc / 5) over ``courseWindowS``, taken when the user covered >= ``courseMinTravelM`` at >=
    ``courseMinSpeedMps`` and the heading turned < ``courseMaxTurnDeg`` meanwhile (as ``gps_course_offset``). Its
    residual to the camera heading at the chord's middle is an observation made available at the chord's end ``T``
    (causal); the estimate at ``T`` is the circular median of the observations of the last ``windowS`` seconds when
    there are at least ``minObs``, clamped to +-``clampDeg``, and is held for ``holdS`` seconds. Before the first
    estimate and after the hold it is 0 with ``valid`` False.

    Returns (psi_w per ``times``, valid per ``times`` (bool), info {"observations", "estimates", "medianDeg",
    "iqrDeg"})."""
    c = cfg or {}
    times = np.asarray(times, dtype=float)
    heading_abs = np.asarray(heading_abs, dtype=float)
    zero, no = np.zeros(len(times)), np.zeros(len(times), dtype=bool)
    info: dict[str, Any] = {"observations": 0, "estimates": 0, "medianDeg": 0.0, "iqrDeg": 0.0}
    if "gps" not in s or len(s.get("gps_t", ())) < 10 or len(times) < 2:
        return zero, no, info
    good = gps_good(s, int(c.get("minFix", 3)), float(c.get("maxDop", 2.0)))
    if good.sum() < 20:
        return zero, no, info
    gt = s["gps_t"]
    x, y = gps_xy(s)
    w = float(c.get("courseWindowS", 8.0))
    min_tr, min_sp = float(c.get("courseMinTravelM", 6.0)), float(c.get("courseMinSpeedMps", 0.6))
    max_turn = float(c.get("courseMaxTurnDeg", 25.0))
    win_s, min_obs = float(c.get("windowS", 30.0)), int(c.get("minObs", 8))
    clamp, hold = float(c.get("clampDeg", 25.0)), float(c.get("holdS", 120.0))
    min_fixes = _min_course_fixes(gt, w)
    obs_t: list[float] = []
    obs_r: list[float] = []
    for T in np.arange(max(gt[0], times[0]) + w, min(gt[-1], times[-1]), 1.0):
        m = good & (gt > T - w) & (gt <= T)
        if m.sum() < min_fixes:
            continue
        idx = np.flatnonzero(m)
        dx, dy = x[idx[-1]] - x[idx[0]], y[idx[-1]] - y[idx[0]]
        dist, span = math.hypot(dx, dy), gt[idx[-1]] - gt[idx[0]]
        if dist < min_tr or span <= 0 or dist / span < min_sp:
            continue
        hw = np.interp([T - w, T - w / 2.0, T], times, heading_abs)
        if not np.isfinite(hw).all() or abs(float(wrap_deg(hw[2] - hw[0]))) > max_turn:
            continue
        obs_t.append(float(T))
        obs_r.append(float(wrap_deg(math.degrees(math.atan2(dx, dy)) - hw[1])))
    info["observations"] = len(obs_t)
    if not obs_t:
        return zero, no, info
    ot, orr = np.asarray(obs_t), np.asarray(obs_r)
    est_t: list[float] = []
    est_v: list[float] = []
    for k in range(len(ot)):
        lo = np.searchsorted(ot, ot[k] - win_s, side="right")
        r = orr[lo : k + 1]
        if len(r) < min_obs:
            continue
        m0 = math.degrees(math.atan2(np.sin(np.radians(r)).mean(), np.cos(np.radians(r)).mean()))
        est_t.append(float(ot[k]))
        est_v.append(float(max(-clamp, min(clamp, m0 + float(np.median(wrap_deg(r - m0)))))))
    info["estimates"] = len(est_t)
    if not est_t:
        return zero, no, info
    et, ev = np.asarray(est_t), np.asarray(est_v)
    k = np.searchsorted(et, times, side="right") - 1
    valid = (k >= 0) & (times - et[np.maximum(k, 0)] <= hold)
    psi = np.where(valid, ev[np.maximum(k, 0)], 0.0)
    if valid.any():
        info["medianDeg"] = round(float(np.median(psi[valid])), 2)
        info["iqrDeg"] = round(float(np.percentile(psi[valid], 75) - np.percentile(psi[valid], 25)), 2)
    return psi, valid, info


def gravity_angles(s: dict[str, Any], cfg: dict[str, Any] | None = None) -> tuple[Arr, Arr, Arr]:
    """(accel times, pitch deg, roll deg) from the low-passed accelerometer. pitch + = looking up, roll + = right side
    down; the mount offset is in the values (the pass calibrates against the image horizon at the start)."""
    c = {**default_imu_cfg(), **(cfg or {})}
    g = gravity_unit(s, c["gravityTauS"])
    up, right, fwd = g[:, c["accelUpAxis"]], g[:, c["accelRightAxis"]], g[:, c["accelForwardAxis"]]
    pitch = np.degrees(np.arctan2(fwd, np.hypot(up, right))) * float(c["pitchSign"])
    roll = np.degrees(np.arctan2(right, up)) * float(c["rollSign"])
    return s["accl_t"], pitch, roll


def gravity_angles_device(s: dict[str, Any], cfg: dict[str, Any] | None = None) -> tuple[Arr, Arr, Arr] | None:
    """v26.5.7 (``ego.imu.mobilePitchSource`` "grav"): (times, pitch deg, roll deg) from the phone's own gravity
    vector (CoreMotion ``gravity``, the fused attitude's down direction; no low-pass: the video wobble is in it), same
    axes and signs as ``gravity_angles``; None when the sensors have no ``grav`` (an old cache). Against the
    LiDAR ground plane's pitch on Chest-left-iphone-0014 its MAD is 0.8 deg (the 0.5 s low-passed accelerometer: 1.4
    deg)."""
    if "grav" not in s or "grav_t" not in s or len(s["grav_t"]) < 2 or len(s["grav"]) != len(s["grav_t"]):
        return None
    c = {**default_imu_cfg(), **(cfg or {})}
    g = np.asarray(s["grav"], dtype=float)
    n = np.linalg.norm(g, axis=1, keepdims=True)
    g = g / np.maximum(n, 1e-9)
    up, right, fwd = g[:, c["accelUpAxis"]], g[:, c["accelRightAxis"]], g[:, c["accelForwardAxis"]]
    pitch = np.degrees(np.arctan2(fwd, np.hypot(up, right))) * float(c["pitchSign"])
    roll = np.degrees(np.arctan2(right, up)) * float(c["rollSign"])
    return np.asarray(s["grav_t"], dtype=float), pitch, roll


def vertical_signals(
    s: dict[str, Any], rate_hz: float = 60.0, grid: Grid | None = None, seed: IMUSeed | None = None
) -> tuple[Arr, Arr, Arr]:
    """(uniform times, acceleration along gravity, sideways acceleration) resampled at ``rate_hz``: the bob and the sway
    of the gait, the inputs of the same cadence estimator the image flow uses (``collision.estimate_cadence``).
    v26.7.0: ``grid`` = the whole run's resampling lattice and ``seed`` the sums before a tail ``s`` (see
    ``IMUSeed``)."""
    t, a = s["accl_t"], s["accl"]
    gu = gravity_unit(s, 1.0, seed)
    vert = (a * gu).sum(axis=1)
    side = a[:, 1] - gu[:, 1] * vert
    tu = np.arange(t[0], t[-1], 1.0 / rate_hz) if grid is None else grid.points(t[-1])
    return tu, np.interp(tu, t, vert), np.interp(tu, t, side)


def motion_energy(s: dict[str, Any], win_s: float = 1.0, seed: IMUSeed | None = None) -> tuple[Arr, Arr]:
    """(times of accel samples, accel + gyro activity): the std over ``win_s`` of the accelerometer norm (m/s2) and of
    the gyro norm (rad/s) combined as accel_std + 2 x gyro_std (a stationary camera is quiet in both)."""
    t = s["accl_t"]
    an = np.linalg.norm(s["accl"], axis=1)[:, None]
    m1 = smooth(t, an, win_s, None if seed is None else seed.cs_an)[:, 0]
    m2 = smooth(t, an * an, win_s, None if seed is None else seed.cs_an2)[:, 0]
    a_std = np.sqrt(np.maximum(m2 - m1 * m1, 0.0))
    gn = np.linalg.norm(s["gyro"], axis=1)[:, None]
    g_t = s["gyro_t"]
    g1 = smooth(g_t, gn, win_s, None if seed is None else seed.cs_gn)[:, 0]
    g2 = smooth(g_t, gn * gn, win_s, None if seed is None else seed.cs_gn2)[:, 0]
    g_std = np.sqrt(np.maximum(g2 - g1 * g1, 0.0))
    return t, a_std + 2.0 * np.interp(t, g_t, g_std)


# -------------------------------------------------------------------------------------------------------------------
# GPS
# -------------------------------------------------------------------------------------------------------------------


def gps_good(s: dict[str, Any], min_fix: int, max_dop: float) -> Arr:
    return cast("Arr", (s["gps_fix"] >= min_fix) & (s["gps_dop"] <= max_dop))


def gps_xy(s: dict[str, Any]) -> tuple[Arr, Arr]:
    """Local east / north metres of every GPS sample (origin = the first fixed sample)."""
    lat, lon = s["gps"][:, 0], s["gps"][:, 1]
    ok = s["gps_fix"] >= 2
    i0 = int(np.flatnonzero(ok)[0]) if ok.any() else 0
    return ((lon - lon[i0]) * 111320.0 * math.cos(math.radians(lat[i0])), (lat - lat[i0]) * 110540.0)


def _gated_xy(s: dict[str, Any], cfg: dict[str, Any]) -> tuple[Arr, Arr, Arr, Arr]:
    """(t, east, north, gated) of every GPS sample: gated = fix >= ``minFix``, DOP <= ``maxDop`` and (v26.6.6) the
    horizontal accuracy ``gps_dop * 5`` <= ``maxHaccM`` (iPhone / Android: ``gps_dop`` = hAcc / 5)."""
    e, n = gps_xy(s)
    ok = gps_good(s, int(cfg.get("minFix", 3)), float(cfg.get("maxDop", 2.5)))
    ok = ok & (np.asarray(s["gps_dop"], dtype=float) * 5.0 <= float(cfg.get("maxHaccM", 10.0)))
    return np.asarray(s["gps_t"], dtype=float), e, n, cast("Arr", ok)


def _chord_speed_at(t: Arr, e: Arr, n: Arr, ok: Arr, k: int, cfg: dict[str, Any]) -> float:
    """v26.6.6: the trailing position speed at sample ``k``: the median over the gated fixes j with ``minSpanS`` <=
    t[k] - t[j] <= ``positionWindowS`` of the chord speed hypot(p[k] - p[j]) / (t[k] - t[j]), the chords shorter than
    ``minChordM`` dropped. NaN when ``k`` is not gated or no chord is left. Uses samples up to ``k`` only (causal)."""
    if not ok[k]:
        return float("nan")
    win = float(cfg.get("positionWindowS", 10.0))
    span = float(cfg.get("positionMinSpanS", 3.0))
    min_chord = float(cfg.get("minChordM", 5.0))
    j0 = int(np.searchsorted(t, t[k] - win - 1e-9, side="left"))
    idx = np.arange(j0, k)
    idx = idx[ok[idx] & (t[k] - t[idx] >= span - 1e-9)]
    if len(idx) == 0:
        return float("nan")
    d = np.hypot(e[k] - e[idx], n[k] - n[idx])
    keep = d >= min_chord
    if not keep.any():
        return float("nan")
    return float(np.median(d[keep] / (t[k] - t[idx][keep])))


def gps_position_speed(s: dict[str, Any], cfg: dict[str, Any]) -> Arr:
    """v26.6.6 (``ego.gps.speedFrom`` "position"): the GPS speed of every sample from the positions instead of the
    Doppler (which reads ~10 % low on a phone): the median of the trailing chords over ``positionWindowS`` (see
    ``_chord_speed_at``). NaN where unknown. Trailing only, so it is the same series on a growing recording."""
    if not s or "gps" not in s or len(s.get("gps_t", ())) == 0:
        return np.zeros(0)
    t, e, n, ok = _gated_xy(s, cfg)
    return np.array([_chord_speed_at(t, e, n, ok, k, cfg) for k in range(len(t))])


def gps_speed_series(s: dict[str, Any], cfg: dict[str, Any]) -> Arr:
    """The GPS 2D speed of every sample as ``ego.gps.speedFrom`` says: "position" the trailing chord speed, "doppler"
    (the config default) the receiver's."""
    if str(cfg.get("speedFrom", "doppler")) == "position":
        return gps_position_speed(s, cfg)
    return np.asarray(s["gps"][:, 3], dtype=float)


def crop(s: dict[str, Any], t0: float, t1: float) -> dict[str, Any]:
    """The sensors restricted to [t0, t1] (each stream by its own ``*_t``)."""
    groups = {
        "attitude": ("heading", "heading_t", "q"),  # v26.5.1: the phone's fused attitude (absent in an old cache)
        "gyro": ("gyro", "gyro_t"),
        "accl": ("accl", "accl_t"),
        "grav": (
            "grav",
            "grav_t",
        ),  # v26.5.7: CoreMotion's gravity vector (the phone's pitch / roll source)
        "gps": ("gps", "gps_t", "gps_fix", "gps_dop", "gps_utc"),
        "shut": ("shut", "shut_t"),
        "isog": ("isog", "isog_t"),
        "arpose": ("arpose", "arpose_t", "arpose_tracking"),  # v26.6.7: the ARKit camera pose (absent without ARKit)
    }
    out: dict[str, Any] = {}
    for _g, keys in groups.items():
        if keys[1] not in s:
            continue
        m = (s[keys[1]] >= t0) & (s[keys[1]] <= t1)
        for k in keys:
            if k in s:
                out[k] = s[k][m]
    if "gyro_bias_corrected" in s:
        out["gyro_bias_corrected"] = s["gyro_bias_corrected"]
    if "planes" in s:  # v26.6.7: the ARKit plane lines (video clock ``t``) of the window
        out["planes"] = [p for p in s["planes"] if t0 <= float(p["t"]) <= t1]
    return out


def wrap_deg(d: Any) -> Arr:
    return (np.asarray(d) + 180.0) % 360.0 - 180.0


def _min_course_fixes(gt: Arr, w: float) -> float:
    """Good fixes a ``w``-second course chord needs: a quarter of the window at the fix rate, at least 4 (the phone's
    GPS is 1 Hz; v26.6.2: the 18 Hz literal of the old standalone camera is gone)."""
    rate = 1.0 / float(np.median(np.diff(gt))) if len(gt) > 1 and float(np.median(np.diff(gt))) > 0 else 1.0
    return max(4.0, 0.5 * w * rate * 0.5)


def gps_course_offset(s: dict[str, Any], ht: Any, heading: Any, cfg: dict[str, Any]) -> tuple[Arr, dict[str, Any]]:
    """Slow GPS correction of a heading series (v26.2.11, ``ego.gps``). Course = the direction of the chord over the
    last ``courseWindowS`` of good fixes (fix >= ``minFix``, DOP <= ``maxDop``) when the user covered >=
    ``courseMinTravelM`` at >= ``courseMinSpeedMps`` and the heading turned < ``courseMaxTurnDeg`` meanwhile; the
    residual course - heading goes through an exponential average (time constant ``courseTauS``, residuals more than
    ``courseRejectDeg`` off the average are ignored). The heading is "0 = the initial direction", so only the CHANGE of
    the average since its first value (the median of the first ``courseInitN`` residuals) is applied. Causal. Returns
    (offset degrees per ``ht``, info {"updates", "applied"})."""
    ht = np.asarray(ht, dtype=float)
    heading = np.asarray(heading, dtype=float)
    info = {"updates": 0, "meanOffsetDeg": 0.0}
    zero = np.zeros(len(ht))
    if "gps" not in s or len(s["gps_t"]) < 10 or not len(ht):
        return zero, info
    good = gps_good(s, int(cfg.get("minFix", 3)), float(cfg.get("maxDop", 2.5)))
    if good.sum() < 20:
        return zero, info
    gt = s["gps_t"]
    x, y = gps_xy(s)
    w = float(cfg.get("courseWindowS", 8.0))
    min_tr, min_sp = float(cfg.get("courseMinTravelM", 6.0)), float(cfg.get("courseMinSpeedMps", 0.6))
    max_turn, reject = float(cfg.get("courseMaxTurnDeg", 25.0)), float(cfg.get("courseRejectDeg", 60.0))
    tau, init_n = float(cfg.get("courseTauS", 30.0)), int(cfg.get("courseInitN", 5))
    min_fixes = _min_course_fixes(gt, w)
    _ups_t: list[float] = []
    ups_r: list[float] = []
    e: Any = None
    e0: Any = None
    last_t: Any = None
    ev_t, ev_v = [], []
    for T in np.arange(max(gt[0], ht[0]) + w, min(gt[-1], ht[-1]), 1.0):
        m = good & (gt > T - w) & (gt <= T)
        if m.sum() < min_fixes:
            continue
        idx = np.flatnonzero(m)
        dx, dy = x[idx[-1]] - x[idx[0]], y[idx[-1]] - y[idx[0]]
        dist = math.hypot(dx, dy)
        span = gt[idx[-1]] - gt[idx[0]]
        if dist < min_tr or span <= 0 or dist / span < min_sp:
            continue
        hw = np.interp([T - w, T - w / 2.0, T], ht, heading)
        if abs(wrap_deg(hw[2] - hw[0])) > max_turn:
            continue
        r = float(wrap_deg(math.degrees(math.atan2(dx, dy)) - hw[1]))
        if e0 is None:
            ups_r.append(r)
            if len(ups_r) >= init_n:
                spread = np.abs(wrap_deg(np.array(ups_r) - np.median(ups_r)))
                if np.median(spread) < 30.0:
                    e = e0 = float(np.median(ups_r))
                    last_t = T
                else:
                    ups_r.pop(0)
            continue
        if abs(wrap_deg(r - e)) > reject:
            continue
        a = 1.0 - math.exp(-(T - last_t) / tau)
        e += a * float(wrap_deg(r - e))
        last_t = T
        ev_t.append(T)
        ev_v.append(float(wrap_deg(e - e0)))
        info["updates"] += 1
    if not ev_t:
        return zero, info
    # hold the last update (causal), no look-ahead
    k = np.searchsorted(ev_t, ht, side="right") - 1
    out = np.where(k >= 0, np.asarray(ev_v)[np.maximum(k, 0)], 0.0)
    info["meanOffsetDeg"] = round(float(np.mean(out)), 2)
    return out, info


def gps_step_length(
    s: dict[str, Any], mt: Any, cadence: Any, stationary: Any, cfg: dict[str, Any]
) -> dict[str, Any] | None:
    """v26.2.12 (O18, ``ego.stepLength``): the user's step length from the GPS: the median of (GPS 2D speed / step
    cadence) over the samples with a good fix (fix >= ``minFix``, DOP <= ``maxDop``), a known cadence >=
    ``minCadenceHz`` (``mt`` / ``cadence`` / ``stationary``: the pass's time base, step cadence and stationary flags)
    and a speed >= ``minSpeedMps`` (a moving user), clamped to ``rangeM``. Needs ``minS`` seconds of such samples (GPS
    sample time summed). Returns {"stepM", "windowsS", "samples", "p10", "p90", "raw"} or None (no GPS / not enough)."""
    if not s or "gps" not in s or len(s.get("gps_t", ())) < 10:
        return None
    mt = np.asarray(mt, dtype=float)
    cadence = np.asarray(cadence, dtype=float)
    gt = np.asarray(s["gps_t"], dtype=float)
    good = gps_good(s, int(cfg.get("minFix", 3)), float(cfg.get("maxDop", 2.5)))
    if not good.any() or len(mt) < 2:
        return None
    k = np.clip(np.searchsorted(mt, gt), 1, len(mt) - 1)
    k = np.where(np.abs(mt[k - 1] - gt) <= np.abs(mt[k] - gt), k - 1, k)
    ok = good & (np.abs(mt[k] - gt) <= 0.25) & (gt >= mt[0]) & (gt <= mt[-1])
    cad = cadence[k]
    spd = gps_speed_series(s, cfg)
    stat = np.zeros(len(gt), dtype=bool) if stationary is None else np.asarray(stationary, dtype=bool)[k]
    ok &= (
        np.isfinite(cad)
        & (cad >= float(cfg.get("minCadenceHz", 1.0)))
        & ~stat
        & (spd >= float(cfg.get("minSpeedMps", 0.5)))
    )
    if not ok.any():
        return None
    dt = float(np.median(np.diff(gt))) if len(gt) > 1 else 0.055
    windows_s = float(ok.sum()) * dt
    if windows_s < float(cfg.get("minS", 10.0)):
        return None
    ratio = spd[ok] / cad[ok]
    lo, hi = (float(v) for v in cfg.get("rangeM", [0.5, 1.1]))
    raw = float(np.median(ratio))
    return {
        "stepM": min(hi, max(lo, raw)),
        "raw": raw,
        "windowsS": windows_s,
        "samples": int(ok.sum()),
        "p10": float(np.percentile(ratio, 10)),
        "p90": float(np.percentile(ratio, 90)),
    }
