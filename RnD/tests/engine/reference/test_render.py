"""engine.reference.render_png: shape, dtype and the colour code."""

from __future__ import annotations

from typing import Any

import numpy as np
import numpy.typing as npt


def _hindsight() -> dict[str, Any]:
    kind = np.full((60, 120), 255, dtype=np.uint8)
    kind[40:50, 20:30] = 2  # object, x 2..3 m, y 1..2 m
    kind[40:50, 60:70] = 1  # surface, x 6..7 m, y 1..2 m
    return {
        "kind": kind,
        "rangeM": np.zeros(kind.shape, dtype=np.float16),
        "x0": 0.0,
        "y0": -3.0,
        "cellM": 0.1,
    }


def _px(img: npt.NDArray[Any], x: float, y: float) -> npt.NDArray[Any]:
    # crop = x -5..15, y -5..5 at 10 px/m
    out: npt.NDArray[Any] = img[int((5.0 - y) * 10), int((x + 5.0) * 10)].astype(np.int64)
    return out


def _render(lab: bool) -> npt.NDArray[Any]:
    from engine.reference import render_png

    ref_xy = np.stack([np.linspace(0, 10, 21), np.zeros(21)], axis=1)
    lab_xy = ref_xy + np.array([0.0, -2.0]) if lab else None
    return render_png(_hindsight(), ref_xy, lab_xy)


def test_shape_and_dtype() -> None:
    img = _render(True)
    assert img.dtype == np.uint8
    assert img.ndim == 3
    assert img.shape[2] == 3
    assert abs(img.shape[0] - 100) <= 2  # bbox 10 x 0 m + 5 m margin each side, 10 px/m
    assert abs(img.shape[1] - 200) <= 2


def test_hindsight_colours() -> None:
    img = _render(False)
    obj = _px(img, 2.5, 1.5)
    assert obj[0] > obj[1] + 40
    assert obj[0] > obj[2] + 40
    assert obj[0] < 200  # dark red
    surf = _px(img, 6.5, 1.5)
    assert surf[0] == surf[1] == surf[2]
    assert 40 < surf[0] < 230


def test_paths_are_drawn_green_and_orange() -> None:
    img = _render(True).astype(np.int64)
    ref = img[48:53, 98:103].reshape(-1, 3)  # around (5, 0)
    assert any(g > r + 50 and g > b + 50 for r, g, b in ref)
    lab = img[68:73, 98:103].reshape(-1, 3)  # around (5, -2)
    assert any(r > 200 and 100 < g < 200 and b < 80 for r, g, b in lab)


def test_without_lab_path_has_no_orange() -> None:
    img = _render(False).astype(np.int64)
    r, g, b = img[..., 0], img[..., 1], img[..., 2]
    assert not np.any((r > 200) & (g > 100) & (g < 200) & (b < 80))
