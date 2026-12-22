"""Distance curves of the depth model's scaled distance: ``depth.mobile.noLidar.curve`` (v26.5.16 A1) and
``depth.mobile.lidar.farCurve`` (v26.5.21).

A piecewise-linear multiplicative correction of an object's depth distance by that (uncorrected) distance: knots
``[[d, factor], ...]`` sorted by ``d``; below the first knot the first factor, beyond the last the last factor; empty =
off. The no-LiDAR curve is read only by a mobile rig WITHOUT LiDAR (``stages.setup`` builds ``s.nl_curve`` only then);
the far curve only by a LiDAR pass, beyond the fusion blend (``s.far_curve``). GoPro runs are untouched."""

from __future__ import annotations

from itertools import pairwise
from typing import Any


def parse_curve(raw: Any) -> list[tuple[float, float]] | None:
    """``[[d, factor], ...]`` -> sorted knots, or None when empty / absent (off)."""
    if not raw:
        return None
    pts = sorted((float(d), float(f)) for d, f in raw)
    return pts or None


def curve_factor(curve: list[tuple[float, float]], d: float) -> float:
    """The factor at distance ``d`` (linear between knots, clamped at the ends)."""
    if d <= curve[0][0]:
        return curve[0][1]
    for (d0, f0), (d1, f1) in pairwise(curve):
        if d <= d1:
            return f0 + (f1 - f0) * (d - d0) / (d1 - d0) if d1 > d0 else f1
    return curve[-1][1]


def far_factor(curve: list[tuple[float, float]], d: float, reach_m: float) -> float:
    """v26.5.21: the far-range factor of a LiDAR pass at the scaled distance ``d``: 1.0 up to ``reach_m`` (the fusion
    blend's end, ``nearM + blendM``), a linear ramp from 1.0 to the first knot's factor between ``reach_m`` and that
    knot (when it lies beyond ``reach_m``), then ``curve_factor`` (linear between knots, clamped at the last)."""
    if d <= reach_m:
        return 1.0
    if d < curve[0][0]:
        return 1.0 + (curve[0][1] - 1.0) * (d - reach_m) / (curve[0][0] - reach_m)
    return curve_factor(curve, d)


def resolve_anchor(mode: str, lidar_read: bool) -> str:
    """v26.5.21 (``hkm``): the anchor mode ``plane-lidar`` is the plane anchor on a mobile rig that reads a LiDAR
    (``lidar_read``), else ``none`` (the model's metric metres as they are: no plane fit, no plane tracking, no gravity
    needed). Any other mode is unchanged."""
    if mode != "plane-lidar":
        return mode
    return "plane" if lidar_read else "none"
