"""v26.5.17 (W1, ``calibration.noGps``): the step length of a run WITHOUT a GPS (real or simulated).

With a GPS the step is measured (median GPS speed / step cadence). Without it the prior ``stepRatio x height`` stands
(0.415 x 1.78 = 0.739 m; the measured steps of the four phone walks are 0.67-0.73). Two optional corrections, both off
by default (``null``):

- ``stepRatio``: replaces the prior ratio (step = ratio x height).
- ``cadenceSlope`` (m per Hz) with ``cadenceRefHz``: step = ratio x height + slope x (median walking cadence - refHz); the
  cadence is the run's own (IMU or image), so a fast walker gets the longer step it really takes.

Pure numpy / stdlib; the result is clamped to ``rangeM`` (the GPS step's range)."""

from __future__ import annotations

from typing import Any

import numpy as np

__all__ = ["median_cadence", "no_gps_step"]


def median_cadence(cadence: Any, stationary: Any, min_hz: float = 1.0) -> float | None:
    """Median step cadence (Hz) over the moving samples with a finite cadence >= ``min_hz``; None when there is none."""
    if cadence is None:
        return None
    cad = np.asarray(cadence, dtype=float)
    ok = np.isfinite(cad) & (cad >= min_hz)
    if stationary is not None:
        st = np.asarray(stationary, dtype=bool)
        if st.shape == cad.shape:
            ok &= ~st
    return float(np.median(cad[ok])) if ok.any() else None


def no_gps_step(
    cfg: dict[str, Any] | None,
    height_m: float | None,
    ratio0: float | None,
    cadence_hz: float | None = None,
    range_m: tuple[float, float] = (0.5, 1.1),
) -> float | None:
    """The corrected no-GPS step length in metres, or None (no correction configured / no body height: the prior stands).
    ``ratio0`` = the settings' step ratio (the prior), ``cadence_hz`` = the run's median walking cadence."""
    cfg = cfg or {}
    ratio, slope = cfg.get("stepRatio"), cfg.get("cadenceSlope")
    if (ratio is None and slope is None) or not height_m:
        return None
    r = float(ratio if ratio is not None else (ratio0 or 0.0))
    if r <= 0.0:
        return None
    step = r * float(height_m)
    if slope is not None and cadence_hz is not None:
        step += float(slope) * (float(cadence_hz) - float(cfg.get("cadenceRefHz", 1.8)))
    lo, hi = range_m
    return float(min(hi, max(lo, step)))
