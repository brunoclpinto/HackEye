"""Gait check of the reference path (v26.4.1): the step length implied by the metric path and the accelerometer cadence,
against the step a walker of the user's height takes. A wrong camera height scales every metre of the reference; this
check needs no GPS.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import numpy.typing as npt

__all__ = ["cadence", "gait_check"]

Arr = npt.NDArray[np.float64]
_MIN_SEGMENT_S = 8.0
_REF_BAND_HZ = (0.5, 5.0)


def _uniform(accl: Arr, t: Arr) -> tuple[Arr, float] | None:
    """|accel| minus its 1 s moving mean on a uniform grid; ``(signal, rate)``."""
    t = np.asarray(t, dtype=np.float64)
    if accl.ndim != 2 or len(t) < 16 or len(t) != len(accl):
        return None
    dt = float(np.median(np.diff(t)))
    if not np.isfinite(dt) or dt <= 0:
        return None
    rate = 1.0 / dt
    grid = np.arange(t[0], t[-1], dt)
    mag = np.sqrt((np.asarray(accl, dtype=np.float64) ** 2).sum(axis=1))
    sig = np.interp(grid, t, mag)
    k = max(round(rate), 1)
    mean = np.convolve(sig, np.ones(k) / k, mode="same")
    return sig - mean, rate


def cadence(
    accl: Arr, t: Arr, segment_s: float, band_hz: tuple[float, float] | list[float], peak_ratio: float
) -> tuple[float | None, float]:
    """``(cadence_hz | None, walking_share)``. Per ``segment_s`` window (Hann) of the detrended |accel|, the peak
    frequency inside ``band_hz``; the window counts as walking when that peak exceeds ``peak_ratio`` x the median
    spectrum in 0.5-5 Hz. The cadence is the median peak over the walking windows; the share their fraction."""
    prep = _uniform(accl, t)
    if prep is None:
        return None, 0.0
    sig, rate = prep
    seg = min(float(segment_s), len(sig) / rate)
    if seg < _MIN_SEGMENT_S:
        return None, 0.0
    n = int(seg * rate)
    freqs = np.fft.rfftfreq(n, 1.0 / rate)
    win = np.hanning(n)
    band = (freqs >= band_hz[0]) & (freqs <= band_hz[1])
    ref = (freqs >= _REF_BAND_HZ[0]) & (freqs <= _REF_BAND_HZ[1])
    peaks: list[float] = []
    total = len(sig) // n
    for i in range(total):
        spec = np.abs(np.fft.rfft(sig[i * n : (i + 1) * n] * win))
        med = float(np.median(spec[ref]))
        j = int(np.argmax(np.where(band, spec, -1.0)))
        if med > 0 and spec[j] > peak_ratio * med:
            peaks.append(float(freqs[j]))
    if not peaks:
        return None, 0.0
    return float(np.median(peaks)), len(peaks) / total


def gait_check(
    path_m: float,
    duration_s: float,
    cadence_hz: float | None,
    walking_share: float,
    user_height_m: float,
    step_per_height: float,
    ok_ratio: tuple[float, float] | list[float],
    camera_height_m: float,
) -> dict[str, Any]:
    """The step the reference path implies (speed over the walking time / cadence) against ``step_per_height`` x the
    user's height. ``impliedCameraHeightM`` is the camera height that would make the step the expected one."""
    if cadence_hz is None or cadence_hz <= 0 or walking_share <= 0 or duration_s <= 0:
        return {"ok": None, "reason": "no walking cadence in the accelerometer"}
    speed = path_m / (duration_s * walking_share)
    step = speed / cadence_hz
    expected = step_per_height * user_height_m
    ratio = step / expected
    return {
        "cadenceHz": round(float(cadence_hz), 3),
        "walkingShare": round(float(walking_share), 3),
        "stepM": round(step, 3),
        "expectedStepM": round(expected, 3),
        "ratio": round(ratio, 3),
        "ok": bool(ok_ratio[0] <= ratio <= ok_ratio[1]),
        "impliedCameraHeightM": round(camera_height_m / ratio, 3) if ratio > 0 else None,
    }
