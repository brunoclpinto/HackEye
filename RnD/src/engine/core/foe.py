"""The focus of expansion of a dense flow field (v26.5.3, ``ego.walkingFrame`` "foe").

A camera that translates forward sees every static point move along the line from the focus of expansion (FOE) through
the point: the FOE is where the walking direction pierces the image, whatever the depths. Each textured pixel with a
flow ``(u, v)`` therefore gives a LINE through its position along the flow; the FOE is the point nearest to all of those
lines (weighted least squares; weight = flow magnitude, capped, so a pixel that barely moves, or whose direction is
noise, counts little). Pure numpy: the dense flow comes from ``engine.infer.egoflow``.

Rotation (a yaw, a bob) adds a nearly uniform shift to the flow and moves the apparent FOE, so the caller uses it only
while the user does not turn (gyro yaw rate below a threshold) and takes a median over seconds."""

from __future__ import annotations

from typing import Any

import numpy as np
import numpy.typing as npt

__all__ = ["MAG_CAP", "MIN_FLOW", "MIN_PIXELS", "foe_x"]

MIN_FLOW = 0.15  # px of the 160 x 90 motion frame: a smaller flow has no usable direction
MAG_CAP = 3.0  # px: the weight of a line is its flow magnitude up to this
MIN_PIXELS = 200  # textured pixels with a usable flow needed for a verdict


def foe_x(u: npt.NDArray[Any], v: npt.NDArray[Any], mask: npt.NDArray[Any], min_pixels: int = MIN_PIXELS) -> float:
    """Horizontal position (px, same units as the pixel grid, pixel centres at +0.5) of the FOE of the flow ``(u, v)``
    (arrays ``(H, W)``) over the pixels of ``mask``; nan when fewer than ``min_pixels`` pixels qualify or the lines
    are (nearly) parallel."""
    n = np.hypot(u, v)
    ok = mask & (n > MIN_FLOW)
    if int(ok.sum()) < min_pixels:
        return float("nan")
    yy, xx = np.nonzero(ok)
    x, y = xx + 0.5, yy + 0.5
    uu, vv, nn = u[ok].astype(np.float64), v[ok].astype(np.float64), n[ok].astype(np.float64)
    nx, ny = -vv / nn, uu / nn  # the unit normal of each line
    wt = np.minimum(nn, MAG_CAP)
    a11, a12, a22 = float((wt * wt * nx * nx).sum()), float((wt * wt * nx * ny).sum()), float((wt * wt * ny * ny).sum())
    c = wt * wt * (nx * x + ny * y)
    b1, b2 = float((c * nx).sum()), float((c * ny).sum())
    det = a11 * a22 - a12 * a12
    if det <= 1e-9 * max(a11 * a22, 1e-12):
        return float("nan")
    return (a22 * b1 - a12 * b2) / det
