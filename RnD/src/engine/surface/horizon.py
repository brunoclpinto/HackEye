"""Horizon: line-fit estimate from the region bounds, and the absolute gravity-pitch horizon of a phone."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any

import numpy as np
import numpy.typing as npt

if TYPE_CHECKING:
    from engine.core.lens import Lens


def estimate_horizon(
    left: npt.NDArray[np.float64],
    right: npt.NDArray[np.float64],
    config: dict[str, Any],
    bounds: tuple[float, float] = (0.0, 1.0),
) -> float | None:
    """Intersection of lines fitted to the left/right bounds, or None when not credible.

    Each line uses the lowest 70 percent of that side's rows where the bound is
    a real path edge. Rows where a bound is clamped to the image border are
    dropped first: a clamped bound is a crop (the path is wider than the
    picture), not an edge, and would flatten the line. ``bounds`` are the left and right edge of the analysed
    window (a portrait window of the frame: its edges are crops too).
    """
    geo = config["geometry"]
    gh = len(left)
    fits = []
    for bound, clamped in ((left, left <= bounds[0] + 1e-6), (right, right >= bounds[1] - 1e-6)):
        rows = np.flatnonzero(~np.isnan(bound) & ~clamped)
        if rows.size < geo["minRegionRows"]:
            return None
        rows = rows[rows.size - int(math.ceil(0.7 * rows.size)) :]  # noqa: RUF046
        if rows.size < geo["minRegionRows"]:
            return None
        fits.append(np.polyfit((rows + 0.5) / gh, bound[rows], 1))
    (a_l, b_l), (a_r, b_r) = fits
    if not (a_l < -0.02 and a_r > 0.02):  # must converge upward
        return None
    hy = (b_r - b_l) / (a_l - a_r)
    lo, hi = geo["horizonValidRange"]
    return float(hy) if lo <= hy <= hi else None


class HorizonAbsolute:
    """v26.5.7 (``horizon.mobileSource`` "absolute", the default; "image" = the image horizon estimate): the horizon
    row of a
    pinhole camera from its absolute tilt alone. The IMU pitch (+ = looking up) at the frame's own instant puts the
    horizon ``fy tan(pitch)`` rows below the principal point: ``(cy + fy tan(pitch + offset)) / gh`` (fraction of the
    grid height). No image level, no EMA, no max step and NO clamp: a phone that looks 22 deg down has its horizon
    above the top edge (negative), one that looks up has it below the bottom (> 1). The check is the LiDAR ground
    plane's pitch (``ego.lidarPitchDeg``); ``offsetDeg`` (``horizon.mobilePitchOffsetDeg``) is the constant mount
    offset to fit when the median of (IMU - LiDAR) is not ~0 (0.3 deg on Chest-left-iphone-0014: not applied).
    (v26.6.4: the fused ``HorizonGravity`` of a camera without absolute attitude is gone.)"""

    def __init__(self, cfg: dict[str, Any], lens: Lens):
        self.cy, self.fy, self.gh = float(lens.cy), float(lens.fy), float(lens.h)
        self.offset = float(cfg.get("mobilePitchOffsetDeg", 0.0))

    def row_of(self, pitch_deg: float) -> float:
        return (self.cy + self.fy * math.tan(math.radians(pitch_deg + self.offset))) / self.gh

    def update(self, t: float, pitch_deg: float) -> float:
        return self.row_of(pitch_deg)
