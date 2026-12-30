"""Per-run ego signal series: motion-track cadence / heading, device-sensor series, GPS state, stationary source."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import numpy as np
import numpy.typing as npt

from engine.egosignals import imu
from engine.egosignals.cadence import estimate_cadence_raw, estimate_stationary, hold_last

if TYPE_CHECKING:
    from engine.core.lens import Lens
    from engine.egosignals.grid import Grid

Arr = npt.NDArray[Any]


class NoImuError(ValueError):
    """v26.6.4: the recording's sensors have no usable IMU (no gyroscope / accelerometer, or too few samples). A
    phone always
    has one; the flow-only pass of a recording without it is gone, so the run (and the Lab's request) is refused."""


def flow_pan(motion: dict[str, Any] | None, hfov_deg: float, lens: Lens | None = None) -> tuple[Arr, Arr] | None:
    """(t, cumulative image pan in degrees per sample) of the motion track, or None.

    v26.6.4: the image shift (``dx``, a fraction of the width) is kept for the track matching (``pan_shift``) and as the
    time base of the sensor series; the image cadence / stationary / heading of the flow-only pass are gone (a phone
    always
    has an IMU). The step is ``-dx * hfov``; with a calibrated ``lens`` (a pinhole K, grid-sized) it is the lens
    bearing of that
    shift, ``-atan(dx * w / fx)``."""
    if motion is None:
        return None
    mt = np.asarray(motion["t"], dtype=float)
    if len(mt) < 2:
        return None
    dx = np.nan_to_num(np.asarray(motion["dx"], dtype=float))
    if lens is not None:
        return mt, np.cumsum(-np.degrees(np.arctan(dx * lens.w / lens.fx)))
    return mt, np.cumsum(-dx * hfov_deg)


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


@dataclass(frozen=True)
class Tail:
    """v26.7.0 (run-anchored series, ``egosignals.anchored``): where a tail crop of the run sits on the whole run's
    lattices, and the state of each running machine just before it. ``sensor_series`` then returns the whole run's
    cadence / stationary values of the tail's motion rows (a bounded cost instead of the run's length), bit for bit."""

    imu: imu.IMUSeed  # running sums before the first IMU sample of the tail
    vt: Grid  # the 60 Hz vertical lattice, from its first tail point
    cad: Grid  # the cadence resampling lattice, from its first tail point
    hold_from: int  # first row of the tail's vertical lattice that has a window estimate
    hold: tuple[float, float]  # (last, last_t) of ``hold_last`` before that row
    stat: Grid  # the 10 Hz stationary lattice, from its first tail point
    stat_start: int  # rows of it that only give the median their values (the machine runs from the next)
    stat_seed: tuple[bool, float | None]  # (state, since) after the row before ``stat_start``


def sensor_series(
    sens: dict[str, Any] | None,
    pan_t: Arr | None,
    times: Arr,
    ego_cfg: dict[str, Any],
    hfov_deg: float,
    cad_dt: float | None = None,
    tail: Tail | None = None,
    trace: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """v26.2.11: everything the device sensors (the phone's telemetry) give the pass, on the motion track's time
    base ``mt`` (the motion track's own times ``pan_t``; the analysed frame times when the run has none). None
    without usable
    sensors (no gyro / accelerometer, or too few samples).

    Keys: mt; cad (accelerometer step cadence, Hz or nan); stat_imu (accel + gyro quiet); heading_imu (gyro heading,
    deg, 0 at the start);
    heading_gps (the same pulled toward the GPS course); info {biasDegPerS, biasSource, gps updates}.
    ``stationary`` for the bias is the final stationary series (computed by the caller through
    ``select_stationary``).

    v26.7.0 (run-anchored series): ``cad_dt`` fixes the cadence resampling step (default: the median step of the
    vertical lattice); ``tail`` = ``sens`` is a tail crop of the run's IMU and ``pan_t`` the tail's motion rows: only
    ``mt``, ``cad`` and ``stat_imu`` of them are returned; ``trace`` (the whole run) receives the intermediate arrays
    the tails resume from."""
    if not sens or "gyro" not in sens or "accl" not in sens:
        return None
    mt = np.asarray(pan_t if pan_t is not None else times, dtype=float)
    if len(mt) < 2:
        return None
    s = sens if tail is not None else imu.crop(sens, float(mt[0]) - 6.0, float(mt[-1]) + 6.0)
    if len(s.get("gyro_t", ())) < 200 or len(s.get("accl_t", ())) < 100:
        return None
    icfg = ego_cfg.get("imu") or {}
    out: dict[str, Any] = {"mt": mt, "s": s}
    # stationary: accelerometer + gyro activity, on a 10 Hz grid
    et, en = imu.motion_energy(s, float(icfg.get("activityWindowS", 1.0)), None if tail is None else tail.imu)
    tu = np.arange(mt[0], mt[-1] + 0.05, 0.1) if tail is None else tail.stat.points(mt[-1] + 0.05)
    st_cfg = {**IMU_STATIONARY_DEFAULT, **(icfg.get("stationary") or {})}
    since: list[float] = []
    flags = estimate_stationary(
        tu,
        np.interp(tu, et, en),
        st_cfg,
        None if tail is None else tail.stat_seed,
        0 if tail is None else tail.stat_start,
        since if trace is not None else None,
    )
    out["stat_imu"] = flags[nearest(tu, mt)]
    # cadence from the vertical acceleration (same estimator, band and window as the image cadence)
    vt, vert, side = imu.vertical_signals(
        s, float(icfg.get("cadenceRateHz", 60.0)), None if tail is None else tail.vt, None if tail is None else tail.imu
    )
    raw = estimate_cadence_raw(
        vt,
        vert,
        ego_cfg["cadenceWindowSeconds"],
        ego_cfg["cadenceBandHz"],
        ego_cfg["cadenceMinPeakRatio"],
        dx=side,
        min_step_hz=ego_cfg.get("minStepHz", 1.4),
        harmonic_ratio=ego_cfg.get("harmonicMinRatio", 0.25),
        dt=cad_dt,
        grid=None if tail is None else tail.cad,
    )
    if trace is not None:
        trace.update(vt=vt, cad_raw=raw, stat_tu=tu, stat_flags=flags, stat_since=np.asarray(since, dtype=float))
    if tail is None:
        cad = hold_last(vt, raw, ego_cfg["cadenceWindowSeconds"])
    else:  # the held series resumes at the first row with a window estimate
        vt = vt[tail.hold_from :]
        cad = hold_last(vt, raw[tail.hold_from :], ego_cfg["cadenceWindowSeconds"], *tail.hold)
    out["cad"] = cad[nearest(vt, mt)]
    if tail is not None:
        return out
    pt, pitch, roll = imu.gravity_angles(s, {**icfg, "gravityTauS": ego_cfg.get("gravityTauS", 0.5)})
    # v26.5.7 (the phone's wobble: 1.6 deg per frame median): the pitch / roll at the frame's own instant, from
    # the device gravity vector when it has one (``mobilePitchSource`` "grav"; "accl" = the low-passed
    # accelerometer), shifted by the constant IMU / video clock offset ``mobileTimeOffsetS`` (the video frame at t
    # shows what the IMU felt at t + off); linear in time, not the sample before
    dev = imu.gravity_angles_device(s, icfg) if str(icfg.get("mobilePitchSource", "grav")) == "grav" else None
    if dev is not None:
        pt, pitch, roll = dev
    off = float(icfg.get("mobileTimeOffsetS", 0.0))
    out["pitchSource"] = "grav" if dev is not None else "accl"
    if dev is None and off == 0.0:  # both switches off: the sample at or before the frame's time
        out["pitch"], out["roll"] = pitch[nearest(pt, mt)], roll[nearest(pt, mt)]
        return out
    out["pitch"], out["roll"] = np.interp(mt + off, pt, pitch), np.interp(mt + off, pt, roll)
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
    if str(cfg.get("speedFrom", "doppler")) == "position":
        # v26.6.6: the trailing chord speed of the positions (causal: samples up to k only)
        tt, e, n, ok = imu._gated_xy(s, cfg)
        spd = imu._chord_speed_at(tt, e, n, ok, k, cfg)
    else:
        spd = float(s["gps"][k, 3])
    return {
        "lat": round(float(s["gps"][k, 0]), 7) if has else None,
        "lon": round(float(s["gps"][k, 1]), 7) if has else None,
        # v26.5.0: an iPhone fix without a valid speed is NaN in the sensors: None here (NaN is not JSON)
        "speedMps": None if np.isnan(spd) else round(spd, 2),
        "dop": round(dop, 2),
        "fix": fix,
        "good": good,
    }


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
