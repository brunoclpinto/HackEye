"""v26.5.16 A1: the no-LiDAR distance curve (``depth.mobile.noLidar.curve``).

A piecewise-linear multiplicative correction of an object's depth distance by that (uncorrected) distance: knots ``[[d, factor], ...]``
sorted by ``d``; below the first knot the first factor, beyond the last the last factor; empty = off. Only a mobile rig WITHOUT LiDAR
reads it (``stages.setup`` builds ``s.nl_curve`` only then), so LiDAR and GoPro runs are untouched."""

from __future__ import annotations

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
    for (d0, f0), (d1, f1) in zip(curve, curve[1:]):
        if d <= d1:
            return f0 + (f1 - f0) * (d - d0) / (d1 - d0) if d1 > d0 else f1
    return curve[-1][1]
