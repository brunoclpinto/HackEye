"""Top-down render of the hindsight map with the reference path (green) and the Lab path (orange)."""

from __future__ import annotations

import math
from itertools import pairwise
from typing import TYPE_CHECKING, Any

import numpy as np
import numpy.typing as npt

if TYPE_CHECKING:
    from collections.abc import Mapping

__all__ = ["render_png"]

SURFACE_RGB = (128, 128, 128)
OBJECT_RGB = (150, 30, 30)
BACKGROUND_RGB = (24, 24, 28)
REF_RGB = (0, 220, 60)
LAB_RGB = (255, 140, 0)


def _draw_path(
    img: npt.NDArray[np.uint8],
    xy: npt.NDArray[np.float64],
    x_min: float,
    y_max: float,
    ppm: float,
    rgb: tuple[int, int, int],
) -> None:
    """Draw the polyline ``xy`` as a 2 px wide line (dense point sampling; clipped to the image)."""
    if not len(xy):
        return
    pts = [xy[:1]]
    for a, b in pairwise(xy):
        n = max(2, math.ceil(float(np.hypot(*(b - a))) * ppm * 2))
        s = np.linspace(0.0, 1.0, n)[1:, None]
        pts.append(a + (b - a) * s)
    p = np.concatenate(pts)
    col = np.floor((p[:, 0] - x_min) * ppm).astype(np.int64)
    row = np.floor((y_max - p[:, 1]) * ppm).astype(np.int64)
    h, w = img.shape[:2]
    for dr in (0, 1):
        for dc in (0, 1):
            r, c = row + dr, col + dc
            ok = (r >= 0) & (r < h) & (c >= 0) & (c < w)
            img[r[ok], c[ok]] = rgb


def render_png(
    hindsight: Mapping[str, Any],
    ref_xy: npt.ArrayLike,
    lab_xy: npt.ArrayLike | None = None,
    px_per_m: float = 10.0,
    margin_m: float = 5.0,
) -> npt.NDArray[np.uint8]:
    """``(H, W, 3)`` uint8 RGB top-down image (x right, y up). Crop = the bounding box of ``ref_xy`` plus ``margin_m``,
    widened to hold every point of ``lab_xy``. The hindsight surface is grey, objects dark red, the reference path green
    and the Lab path orange (``lab_xy`` is already aligned by the caller)."""
    ref = np.asarray(ref_xy, dtype=np.float64).reshape(-1, 2)
    lab = None if lab_xy is None else np.asarray(lab_xy, dtype=np.float64).reshape(-1, 2)
    x_min, y_min = ref.min(axis=0) - margin_m
    x_max, y_max = ref.max(axis=0) + margin_m
    if lab is not None and len(lab):
        lo, hi = lab.min(axis=0), lab.max(axis=0)
        x_min, y_min = min(x_min, lo[0]), min(y_min, lo[1])
        x_max, y_max = max(x_max, hi[0]), max(y_max, hi[1])
    ppm = float(px_per_m)
    width = max(1, math.ceil((x_max - x_min) * ppm - 1e-9))
    height = max(1, math.ceil((y_max - y_min) * ppm - 1e-9))
    img = np.empty((height, width, 3), dtype=np.uint8)
    img[:] = BACKGROUND_RGB
    kind = np.asarray(hindsight["kind"])
    cell = float(hindsight["cellM"])
    xs = x_min + (np.arange(width) + 0.5) / ppm
    ys = y_max - (np.arange(height) + 0.5) / ppm
    j = np.floor((xs - float(hindsight["x0"])) / cell).astype(np.int64)
    i = np.floor((ys - float(hindsight["y0"])) / cell).astype(np.int64)
    in_x = (j >= 0) & (j < kind.shape[1])
    in_y = (i >= 0) & (i < kind.shape[0])
    sub = kind[np.ix_(np.clip(i, 0, kind.shape[0] - 1), np.clip(j, 0, kind.shape[1] - 1))]
    known = in_y[:, None] & in_x[None, :]
    img[known & (sub == 1)] = SURFACE_RGB
    img[known & (sub == 2)] = OBJECT_RGB
    if lab is not None:
        _draw_path(img, lab, float(x_min), float(y_max), ppm, LAB_RGB)
    _draw_path(img, ref, float(x_min), float(y_max), ppm, REF_RGB)
    return img
