"""engine.reference.rectify_map: pinhole source -> rectilinear remap tables (v26.6.3: no equidistant path)."""

from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np
import pytest

if TYPE_CHECKING:
    from engine.reference import RectGeom

SRC_W, SRC_H, HFOV = 960, 540, 90.0


def _f_src(src_w: int, hfov: float) -> float:
    return float((src_w / 2) / np.tan(np.radians(hfov / 2)))


def test_shapes_and_dtype() -> None:
    from engine.reference import rectify_map

    mx, my = rectify_map(SRC_W, SRC_H, HFOV, 60.0, 504, 284)
    assert mx.shape == my.shape == (284, 504)
    assert mx.dtype == my.dtype == np.float32


def test_centre_maps_to_centre_and_is_symmetric() -> None:
    from engine.reference import rectify_map

    mx, my = rectify_map(961, 541, HFOV, 60.0, 101, 57)
    cx, cy = 480.0, 270.0
    assert abs(mx[28, 50] - cx) < 1e-3
    assert abs(my[28, 50] - cy) < 1e-3
    np.testing.assert_allclose(mx + mx[:, ::-1], 2 * cx, atol=2e-3)
    np.testing.assert_allclose(my + my[::-1, :], 2 * cy, atol=2e-3)


def test_axis_pixels_map_to_the_pinhole_source_pixel() -> None:
    from engine.reference import rectify_map

    out_w, out_h, rect = 505, 285, 60.0
    mx, my = rectify_map(SRC_W, SRC_H, HFOV, rect, out_w, out_h)
    f_pin = (out_w / 2) / np.tan(np.radians(rect / 2))
    f_src = _f_src(SRC_W, HFOV)
    cx, cy = (SRC_W - 1) / 2, (SRC_H - 1) / 2
    for u in (252, 300, 400, 504, 0, 100):
        assert abs(mx[142, u] - (cx + f_src * (u - 252) / f_pin)) < 2e-3
        assert abs(my[142, u] - cy) < 2e-3
    for v in (142, 200, 284, 0):
        assert abs(my[v, 252] - (cy + f_src * (v - 142) / f_pin)) < 2e-3
        assert abs(mx[v, 252] - cx) < 2e-3


def test_diagonal_pixel_radius_and_direction() -> None:
    from engine.reference import rectify_map

    out_w, out_h, rect = 505, 285, 60.0
    mx, my = rectify_map(SRC_W, SRC_H, HFOV, rect, out_w, out_h)
    f_pin = (out_w / 2) / np.tan(np.radians(rect / 2))
    f_src = _f_src(SRC_W, HFOV)
    u, v = 400, 60
    x, y = (u - 252) / f_pin, (v - 142) / f_pin
    assert abs(mx[v, u] - ((SRC_W - 1) / 2 + f_src * x)) < 2e-3
    assert abs(my[v, u] - ((SRC_H - 1) / 2 + f_src * y)) < 2e-3


def test_all_points_inside_source() -> None:
    from engine.reference import rectify_map

    mx, my = rectify_map(SRC_W, SRC_H, HFOV, 60.0, 504, 284)
    assert mx.min() >= 0.0
    assert my.min() >= 0.0
    assert mx.max() <= SRC_W - 1
    assert my.max() <= SRC_H - 1


# ---- rect_geometry (C1): 736p-based views of any source / window ----------------------------------------------------

IN_L, IN_P = (1280, 736), (736, 1280)  # the run's inputSpec (landscape / portrait)
H65 = 65.0  # the phone's pinhole source (v26.6.3; was the 118 deg fisheye)
LF = 50.0  # the long-side view angle of these cases (was 100 deg on the fisheye)


def _geom(src_w: int, src_h: int, window: dict[str, int] | None, spec: tuple[int, int]) -> RectGeom:
    from engine.reference import rect_geometry

    return rect_geometry(src_w, src_h, H65, window, spec[0], spec[1], LF, 0.5)


def _src_of(g: RectGeom, src_w: int, src_h: int, u: float, v: float) -> tuple[float, float]:
    from engine.reference import RectGeom, rectify_map_geom

    one = RectGeom(1, 1, g.f, g.cx - u, g.cy - v, g.long_fov_deg)  # a 1x1 view whose only pixel is (u, v)
    mx, my = rectify_map_geom(src_w, src_h, H65, one, clamp=False)
    return float(mx[0, 0]), float(my[0, 0])


def test_geometry_27k_landscape_is_centred() -> None:
    g = _geom(2704, 1520, {"x0": 0, "y0": 0, "w": 2704, "h": 1520}, IN_L)
    assert (g.out_w, g.out_h) == (640, 368)
    assert g.cx == 319.5 and g.cy == 183.5
    assert g.f == np.float64(320 / np.tan(np.radians(LF / 2)))  # not capped
    assert abs(g.long_fov_deg - LF) < 1e-6


def test_geometry_4k_landscape_is_the_same_view() -> None:
    a = _geom(2704, 1520, None, IN_L)
    b = _geom(3840, 2160, {"x0": 0, "y0": 0, "w": 3840, "h": 2160}, IN_L)
    assert (b.out_w, b.out_h) == (640, 368)
    assert (b.cx, b.cy) == (319.5, 183.5)
    assert b.f == a.f  # the lens angles do not depend on the pixel count


@pytest.mark.parametrize(("x0", "sign"), [(0, 1), (924, 0), (1849, -1)])
def test_geometry_portrait_window_of_27k(x0: int, sign: int) -> None:
    win = {"x0": x0, "y0": 0, "w": 855, "h": 1520}
    g = _geom(2704, 1520, win, IN_P)
    assert (g.out_w, g.out_h) == (368, 640)
    assert g.long_fov_deg < LF  # capped: the view angle leaves a 1520 px window
    if sign == 0:
        assert abs(g.cx - 183.5) < 0.5
    elif sign > 0:  # window left of the lens axis: the axis lies right of the crop centre
        assert g.cx > 183.5 + 100
    else:
        assert g.cx < 183.5 - 100
    assert abs(g.cy - 319.5) < 1e-6  # the window is centred vertically
    # long-side edge midpoints inside the window, the crop centre on the window centre
    for v in (0, 639):
        sx, sy = _src_of(g, 2704, 1520, 183.5, v)
        assert win["x0"] - 0.01 <= sx <= win["x0"] + 854.01 and -0.01 <= sy <= 1519.01
    sx, sy = _src_of(g, 2704, 1520, 183.5, 319.5)
    assert abs(sx - (x0 + 427)) < 0.01 and abs(sy - 759.5) < 0.01


def test_geometry_native_portrait_1080x1920() -> None:
    g = _geom(1080, 1920, {"x0": 0, "y0": 0, "w": 1080, "h": 1920}, IN_P)
    assert (g.out_w, g.out_h) == (368, 640)
    assert (g.cx, g.cy) == (183.5, 319.5)
    for v in (0, 639):  # hfov 65 over the 1080 px width: the 1920 px height is about 97 deg, so the view angle fits
        sx, sy = _src_of(g, 1080, 1920, 183.5, v)
        assert 0 <= sx <= 1079 and 0 <= sy <= 1919
    assert abs(g.long_fov_deg - LF) < 1e-6


def test_off_axis_round_trip() -> None:
    from engine.reference import grid_to_rect_geom, rect_geometry, rectify_map_geom

    win = {"x0": 0, "y0": 0, "w": 855, "h": 1520}
    g = rect_geometry(2704, 1520, H65, win, 736, 1280, LF, 0.5)
    mx, my = rectify_map_geom(2704, 1520, H65, g, clamp=False)
    # a grid over the whole frame, fine enough that the nearest cell centre is within a pixel or two of the sample
    gw, gh = 2704 // 2, 1520 // 2
    rows, cols, inside = grid_to_rect_geom(2704, 1520, H65, g, gw, gh)
    for v, u in ((100, 90), (320, 184), (500, 300), (40, 20)):
        cx_, cy_ = mx[v, u], my[v, u]
        i, j = int(cy_ * gh / 1520), int(cx_ * gw / 2704)
        assert inside[i, j]
        assert abs(cols[i, j] - u) <= 3 and abs(rows[i, j] - v) <= 3


def test_legacy_wrappers_are_centred_geometry() -> None:
    from engine.reference import RectGeom, grid_to_rect, grid_to_rect_geom, rect_focal, rectify_map, rectify_map_geom

    g = RectGeom(504, 284, rect_focal(504, LF), 251.5, 141.5, LF)
    a = rectify_map(SRC_W, SRC_H, HFOV, LF, 504, 284)
    b = rectify_map_geom(SRC_W, SRC_H, HFOV, g)
    np.testing.assert_array_equal(a[0], b[0])
    np.testing.assert_array_equal(a[1], b[1])
    old = grid_to_rect(SRC_W, SRC_H, HFOV, LF, 504, 284, 60, 34)
    new = grid_to_rect_geom(SRC_W, SRC_H, HFOV, g, 60, 34)
    for x, y in zip(old, new, strict=True):
        np.testing.assert_array_equal(x, y)


def test_scaled_view_keeps_the_same_rays() -> None:
    g = _geom(2704, 1520, {"x0": 0, "y0": 0, "w": 855, "h": 1520}, IN_P)
    h = g.scaled(0.5)
    assert (h.out_w, h.out_h) == (184, 320)
    # work pixel (i, j) covers rect pixels 2i..2i+1: its centre is rect (2i + 0.5)
    assert abs((h.cx + 0.5) * 2 - 0.5 - g.cx) < 1e-9
    assert abs(h.f * 2 - g.f) < 1e-9
