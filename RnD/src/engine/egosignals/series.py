"""Per-run ego signal series: motion-track cadence / heading, device-sensor series, GPS state, stationary source."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import numpy as np
import numpy.typing as npt

from engine.egosignals import imu
from engine.egosignals.cadence import estimate_cadence, estimate_stationary

if TYPE_CHECKING:
    from engine.core.lens import Lens

Arr = npt.NDArray[Any]


def motion_series(
    motion: dict[str, Any] | None, hfov_deg: float, ego_cfg: dict[str, Any], lens: Lens | None = None
) -> tuple[Arr, Arr, Arr, Arr | None] | None:
    """(t, cadence per sample, cumulative heading degrees per sample, stationary flag per sample or None) or None.

    The heading step is ``-dx * hfov`` (``dx`` = the image shift as a fraction of the width); v26.5.3: with a calibrated
    ``lens`` (a pinhole K, grid-sized) it is the lens bearing of that shift, ``-atan(dx * w / fx)``."""
    if motion is None:
        return None
    mt = np.asarray(motion["t"], dtype=float)
    if len(mt) < 2:
        return None
    dx = np.nan_to_num(np.asarray(motion["dx"], dtype=float))
    dy = np.nan_to_num(np.asarray(motion["dy"], dtype=float))
    cad = estimate_cadence(
        mt,
        dy,
        ego_cfg["cadenceWindowSeconds"],
        ego_cfg["cadenceBandHz"],
        ego_cfg["cadenceMinPeakRatio"],
        dx=dx,
        min_step_hz=ego_cfg.get("minStepHz", 1.4),
        harmonic_ratio=ego_cfg.get("harmonicMinRatio", 0.25),
    )
    stat = None
    if motion.get("resid") is not None and len(motion["resid"]) == len(mt):
        # v26.1.11; old runs: never stationary
        stat = estimate_stationary(mt, motion["resid"], ego_cfg.get("stationary", {}))
    if lens is not None and lens.model == "pinhole":
        return mt, cad, np.cumsum(-np.degrees(np.arctan(dx * lens.w / lens.fx))), stat
    return mt, cad, np.cumsum(-dx * hfov_deg), stat


def flow_heading_filter(mt: Arr, hcum: Arr, cfg: dict[str, Any]) -> Arr:
    """v26.5.17 (``calibration.noImu.flowHeadingGain`` / ``flowHeadingTauS``): the image-shift heading of a phone without IMU, scaled by
    ``gain`` and smoothed causally (first-order low-pass, time constant ``tau`` seconds; 0 = off)."""
    h = np.asarray(hcum, dtype=float) * float(cfg.get("flowHeadingGain", 1.0))
    tau = float(cfg.get("flowHeadingTauS", 0.0))
    if tau <= 0.0 or len(h) < 2:
        return h
    t = np.asarray(mt, dtype=float)
    out = h.copy()
    for i in range(1, len(h)):
        a = 1.0 - float(np.exp(-max(t[i] - t[i - 1], 0.0) / tau))
        out[i] = out[i - 1] + a * (h[i] - out[i - 1])
    return out


IMU_STATIONARY_DEFAULT = {
    "medianSeconds": 0.3,
    "enterPx": 0.5,
    "leavePx": 0.8,
    "enterSeconds": 1.5,
    "leaveSeconds": 1.0,
}


def nearest(tu: Arr, t: Arr) -> Arr:
    """Index in the sorted ``tu`` of the sample at or just before each ``t`` (clipped)."""
    return np.clip(np.searchsorted(tu, t + 1e-9, side="right") - 1, 0, len(tu) - 1)


def sensor_series(
    sens: dict[str, Any] | None,
    mser: tuple[Arr, ...] | None,
    times: Arr,
    ego_cfg: dict[str, Any],
    hfov_deg: float,
) -> dict[str, Any] | None:
    """v26.2.11: everything the device sensors (GoPro GPMF, ``sensors.py``) give the pass, on the motion track's time
    base ``mt`` (the motion track's own times; the analysed frame times when the run has none). None without usable
    sensors.

    Keys: mt; cad (accelerometer step cadence, Hz or nan); stat_imu (accel + gyro quiet); heading_imu (gyro heading,
    deg, 0 at the start);
    heading_gps (the same pulled toward the GPS course); info {biasDegPerS, biasSource, gps updates}.
    ``stationary`` for the bias is the final stationary series (computed by the caller through
    ``select_stationary``)."""
    if not sens or "gyro" not in sens or "accl" not in sens:
        return None
    mt = np.asarray(mser[0] if mser is not None else times, dtype=float)
    if len(mt) < 2:
        return None
    s = imu.crop(sens, float(mt[0]) - 6.0, float(mt[-1]) + 6.0)
    if len(s.get("gyro_t", ())) < 200 or len(s.get("accl_t", ())) < 100:
        return None
    icfg = ego_cfg.get("imu") or {}
    out: dict[str, Any] = {"mt": mt, "s": s}
    # stationary: accelerometer + gyro activity, on a 10 Hz grid
    et, en = imu.motion_energy(s, float(icfg.get("activityWindowS", 1.0)))
    tu = np.arange(mt[0], mt[-1] + 0.05, 0.1)
    st_cfg = {**IMU_STATIONARY_DEFAULT, **(icfg.get("stationary") or {})}
    out["stat_imu"] = estimate_stationary(tu, np.interp(tu, et, en), st_cfg)[nearest(tu, mt)]
    # cadence from the vertical acceleration (same estimator, band and window as the image cadence)
    vt, vert, side = imu.vertical_signals(s, float(icfg.get("cadenceRateHz", 60.0)))
    cad = estimate_cadence(
        vt,
        vert,
        ego_cfg["cadenceWindowSeconds"],
        ego_cfg["cadenceBandHz"],
        ego_cfg["cadenceMinPeakRatio"],
        dx=side,
        min_step_hz=ego_cfg.get("minStepHz", 1.4),
        harmonic_ratio=ego_cfg.get("harmonicMinRatio", 0.25),
    )
    out["cad"] = cad[nearest(vt, mt)]
    pt, pitch, roll = imu.gravity_angles(s, {**icfg, "gravityTauS": ego_cfg.get("gravityTauS", 0.5)})
    if is_mobile(sens):
        # v26.5.7 (the phone's wobble: 1.6 deg per frame median): the pitch / roll at the frame's own instant, from
        # the device gravity vector when it has one (``mobilePitchSource`` "grav"; "accl" = the low-passed
        # accelerometer), shifted by the constant IMU / video clock offset ``mobileTimeOffsetS`` (the video frame at t
        # shows what the IMU felt at t + off); linear in time, not the sample before
        dev = imu.gravity_angles_device(s, icfg) if str(icfg.get("mobilePitchSource", "grav")) == "grav" else None
        if dev is not None:
            pt, pitch, roll = dev
        off = float(icfg.get("mobileTimeOffsetS", 0.0))
        out["pitchSource"] = "grav" if dev is not None else "accl"
        if (
            dev is None and off == 0.0
        ):  # both switches off: exactly what v26.5.6 did (the sample at or before the frame's time)
            out["pitch"], out["roll"] = pitch[nearest(pt, mt)], roll[nearest(pt, mt)]
            return out
        out["pitch"], out["roll"] = np.interp(mt + off, pt, pitch), np.interp(mt + off, pt, roll)
        return out
    out["pitch"], out["roll"] = pitch[nearest(pt, mt)], roll[nearest(pt, mt)]
    return out


def gps_at(s: dict[str, Any], t: float, cfg: dict[str, Any]) -> dict[str, Any] | None:
    """The GPS state at time ``t`` for the ego block: {lat, lon, speedMps, dop, fix, good} (the sample at or just
    before ``t``) or None."""
    if "gps_t" not in s or len(s["gps_t"]) == 0:
        return None
    k = int(np.clip(np.searchsorted(s["gps_t"], t + 1e-9, side="right") - 1, 0, len(s["gps_t"]) - 1))
    if abs(s["gps_t"][k] - t) > 1.5:
        return None
    fix, dop = int(s["gps_fix"][k]), float(s["gps_dop"][k])
    good = fix >= int(cfg.get("minFix", 3)) and dop <= float(cfg.get("maxDop", 2.5)) and bool(cfg.get("enabled", True))
    has = fix >= 2
    return {
        "lat": round(float(s["gps"][k, 0]), 7) if has else None,
        "lon": round(float(s["gps"][k, 1]), 7) if has else None,
        # v26.5.0: an iPhone fix without a valid speed is NaN in the sensors: None here (NaN is not JSON)
        "speedMps": None if np.isnan(s["gps"][k, 3]) else round(float(s["gps"][k, 3]), 2),
        "dop": round(dop, 2),
        "fix": fix,
        "good": good,
    }


def auto_stationary(flow_stat: Arr, imu_stat: Arr) -> tuple[Arr, str]:
    """``ego.stationarySource`` "auto": see the DECISIONS entry of v26.2.11 for the measurement behind the choice."""
    return imu_stat, "imu"


def is_mobile(sens: dict[str, Any] | None) -> bool:
    """A mobile rig: the sensors come with the phone's host IMU (``imu.host``, an iPhone telemetry file). GoPro GPMF has
    no such marker (``ego.walkingFrame`` "auto" stays off there)."""
    imu_d = (sens or {}).get("imu")
    return isinstance(imu_d, dict) and bool(imu_d.get("host"))


def heading_device(source: str, sser: dict[str, Any], ego_cfg: dict[str, Any]) -> bool:
    """v26.5.1: does ``ego.headingSource`` pick the phone's fused attitude (``sser["heading_dev"]`` exists)? "device"
    always; "auto" per the measurement behind the choice (``ego.autoHeading``: "device" or "imu"); "imu" / "gyro"
    never."""
    if source == "device":
        return True
    return source == "auto" and str(ego_cfg.get("autoHeading", "imu")) == "device"


def sensor_heading(sser: dict[str, Any], stat: Arr | None, ego_cfg: dict[str, Any]) -> None:
    """Fill ``sser`` with the gyro heading (bias from the stationary spans of ``stat``) and its GPS-corrected twin."""
    icfg = ego_cfg.get("imu") or {}
    mt = sser["mt"]
    h, info = imu.heading_series(sser["s"], mt, mt if stat is not None else None, stat, icfg)
    sser["heading_imu"], sser["info"] = h, info
    g = ego_cfg.get("gps") or {}
    sser["heading_gps"] = h
    if g.get("enabled", True) and "gps" in sser["s"]:
        off, ginfo = imu.gps_course_offset(sser["s"], mt, h, g)
        sser["heading_gps"] = h + off
        info["gpsUpdates"] = ginfo["updates"]
    # v26.5.1: the phone's fused attitude (CoreMotion q / headingDeg): "device" heading, plus its absolute twin (the
    # walking frame)
    dev = imu.device_heading_series(sser["s"], mt, icfg)
    if dev is not None:
        sser["heading_dev"], sser["heading_dev_abs"] = dev[0], dev[1]
        info["deviceHeading"] = dev[2]
