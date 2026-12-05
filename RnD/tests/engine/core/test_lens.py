"""v26.5.1: ``engine.core.lens.Lens``: the hfov-only constructor equals the old maths bit for bit, K scaling through
windows, the principal point's effect on bearings, and the geometry routed through a lens."""

from __future__ import annotations

import math

import numpy as np
import pytest

from engine.core import clock, geom, groundgeom
from engine.core.lens import Lens, lens_for

HFOVS = [60.0, 69.0, 90.0, 118.0, 127.3]
GRIDS = [(240, 135), (135, 240), (240, 180)]


@pytest.mark.parametrize("hfov", HFOVS)
@pytest.mark.parametrize(("gw", "gh"), GRIDS)
def test_from_hfov_equals_the_old_focal_lengths(hfov: float, gw: int, gh: int) -> None:
    eq = Lens.from_hfov(hfov, "fisheye", gw, gh)
    pin = Lens.from_hfov(hfov, "rectilinear", gw, gh)
    assert eq.fx == eq.fy == gw / math.radians(hfov)
    assert pin.fx == pin.fy == geom.focal_px(gw, hfov)
    assert (eq.cx, eq.cy) == (gw / 2.0, gh / 2.0) == (pin.cx, pin.cy)
    assert eq.model == "equidistant"
    assert pin.model == "pinhole"
    assert eq.hfov_deg == hfov
    assert pin.hfov_deg == hfov


@pytest.mark.parametrize("projection", ["fisheye", "rectilinear"])
@pytest.mark.parametrize("hfov", HFOVS)
def test_from_hfov_bearing_is_bit_equal_to_clock_bearing(projection: str, hfov: float) -> None:
    lens = Lens.from_hfov(hfov, projection, 240, 135)
    for x in np.linspace(0.0, 1.0, 41):
        assert lens.bearing_deg(float(x)) == clock.bearing_deg(float(x), hfov, projection)
        assert clock.bearing_deg(float(x), hfov, projection, lens) == clock.bearing_deg(float(x), hfov, projection)


@pytest.mark.parametrize("projection", ["fisheye", "rectilinear"])
def test_ray_project_round_trip_and_old_ray_values(projection: str) -> None:
    gw, gh = 240, 135
    lens = Lens.from_hfov(110.0, projection, gw, gh)
    col, row = np.meshgrid(np.arange(gw) + 0.5, np.arange(gh) + 0.5)
    xn, yn = lens.ray(col, row)
    c2, r2 = lens.project(xn, yn)
    ok = np.isfinite(xn)
    assert np.allclose(c2[ok], col[ok], atol=1e-9)
    assert np.allclose(r2[ok], row[ok], atol=1e-9)
    f = lens.fx
    px, py = col - gw / 2.0, row - gh / 2.0
    if projection == "rectilinear":
        assert np.array_equal(xn, px / f)
        assert np.array_equal(yn, py / f)
    else:
        r = np.hypot(px, py)
        theta = r / f
        k = np.where(r > 0, np.tan(theta) / np.maximum(r, 1e-12), 1.0 / f)
        assert np.array_equal(xn[ok], (k * px)[ok])


def test_roll_is_undone_about_the_principal_point() -> None:
    lens = Lens.from_K(300.0, 300.0, 130.0, 70.0, 240, 135)
    xn, yn = lens.ray(130.0 + 40.0, 70.0, roll=0.1)
    c, r = lens.project(xn, yn, roll=0.1)
    assert (float(c), float(r)) == pytest.approx((170.0, 70.0))


def test_principal_point_offset_moves_the_bearing() -> None:
    w, h, f = 1920.0, 1080.0, 1500.0
    centred = Lens.from_K(f, f, w / 2, h / 2, w, h)
    off = Lens.from_K(f, f, w / 2 + 15.0, h / 2, w, h)
    # the image centre column is 15 px left of the optical axis: the ray points left of the axis by atan(15 / f)
    assert centred.bearing_deg(0.5) == pytest.approx(0.0, abs=1e-12)
    assert off.bearing_deg(0.5) == pytest.approx(-math.degrees(math.atan(15.0 / f)), abs=1e-9)
    assert abs(off.bearing_deg(0.5)) == pytest.approx(0.57, abs=0.01)
    # the field of view is the same width, shifted
    assert off.hfov_deg == pytest.approx(centred.hfov_deg, rel=1e-3)
    lo, hi = off.bearing_range_deg()
    assert lo == pytest.approx(-math.degrees(math.atan(off.cx / f)))
    assert hi == pytest.approx(math.degrees(math.atan((w - off.cx) / f)))
    assert off.vfov_deg == pytest.approx(centred.vfov_deg)


def test_hfov_vfov_of_a_pinhole() -> None:
    lens = Lens.from_K(1000.0, 1000.0, 960.0, 540.0, 1920, 1080)
    assert lens.hfov_deg == pytest.approx(2 * math.degrees(math.atan(0.96)))
    assert lens.vfov_deg == pytest.approx(2 * math.degrees(math.atan(0.54)))


@pytest.mark.parametrize(
    ("win", "grid", "exp"),
    [
        # full frame 1920x1080 -> 240x135
        (None, (240, 135), (187.5, 187.5, 120.0, 67.5)),
        # centred portrait window 608x1080 -> 135x240 grid (scale 0.2222 / 0.2222)
        (
            {"x0": 656, "y0": 0, "w": 608, "h": 1080},
            (135, 240),
            (1500 * 135 / 608, 1500 * 240 / 1080, (960 - 656) * 135 / 608, 540 * 240 / 1080),
        ),
        # a letterbox pad of 4 rows on top
        (None, (240, 135), (187.5, 187.5, 120.0, 71.5)),
    ],
)
def test_scaled_to_maps_through_window_resize_pad(
    win: dict[str, int] | None, grid: tuple[int, int], exp: tuple[float, ...]
) -> None:
    lens = Lens.from_K(1500.0, 1500.0, 960.0, 540.0, 1920, 1080)
    pad = (0.0, 4.0) if exp[3] == 71.5 else (0.0, 0.0)
    got = lens.scaled_to(grid[0], grid[1], win, pad)
    assert (got.fx, got.fy, got.cx, got.cy) == pytest.approx(exp)
    assert (got.w, got.h) == grid


def test_scaled_to_keeps_the_angles_of_the_full_frame() -> None:
    lens = Lens.from_K(1500.0, 1500.0, 975.0, 540.0, 1920, 1080)
    small = lens.scaled_to(240, 135)
    for x in (0.0, 0.25, 0.5, 1.0):
        assert small.bearing_deg(x) == pytest.approx(lens.bearing_deg(x), abs=1e-9)
    assert small.hfov_deg == pytest.approx(lens.hfov_deg)
    # identity scaling changes nothing
    assert lens.scaled_to(1920, 1080) == lens


def test_portrait_window_rays_agree_with_the_full_frame_rays() -> None:
    lens = Lens.from_K(1500.0, 1500.0, 960.0, 540.0, 1920, 1080)
    win = {"x0": 656, "y0": 0, "w": 608, "h": 1080}
    sub = lens.scaled_to(608, 1080, win)
    full_x, full_y = lens.ray(700.0, 300.0)
    sub_x, sub_y = sub.ray(700.0 - 656, 300.0)
    assert (float(sub_x), float(sub_y)) == pytest.approx((float(full_x), float(full_y)))


def test_lens_for_scales_a_calibrated_lens_and_falls_back_to_hfov() -> None:
    k = Lens.from_K(1500.0, 1500.0, 960.0, 540.0, 1920, 1080)
    assert lens_for(k, 69.0, "rectilinear", 240, 135).w == 240
    assert lens_for(None, 118.0, "fisheye", 240, 135) == Lens.from_hfov(118.0, "fisheye", 240, 135)
    same = Lens.from_K(300.0, 300.0, 120.0, 67.5, 240, 135)
    assert lens_for(same, 69.0, "rectilinear", 240, 135) is same


def test_to_dict_round_trip_and_unknown_inputs() -> None:
    k = Lens.from_K(1500.0, 1499.0, 961.0, 540.5, 1920, 1080)
    d = k.to_dict()
    assert d["source"] == "K"
    assert Lens.from_dict(d) == k
    with pytest.raises(ValueError):
        Lens.from_hfov(90.0, "orthographic", 240, 135)
    with pytest.raises(ValueError):
        Lens(1, 1, 0, 0, 1, 1, "weird")


def test_range_to_z_centre_keeps_value_and_edges_shrink() -> None:
    lens = Lens.from_K(300.0, 300.0, 120.0, 67.5, 240, 135)
    rng = np.full((135, 240), 10.0, dtype=np.float32)
    z = lens.range_to_z(rng)
    assert z.dtype == np.float32
    assert z[67, 119] == pytest.approx(10.0, rel=1e-3)
    assert z[0, 0] < z[67, 119]
    xn, yn = lens.ray(0.5, 0.5)
    assert z[0, 0] == pytest.approx(10.0 / math.sqrt(1.0 + float(xn) ** 2 + float(yn) ** 2), rel=1e-5)


@pytest.mark.parametrize("projection", ["fisheye", "rectilinear"])
def test_geometry_from_lens_equals_the_old_constructor(projection: str) -> None:
    old = groundgeom.Geometry(135, 240, 118.0, projection, 1.3)
    new = groundgeom.Geometry.from_lens(Lens.from_hfov(118.0, projection, 240, 135), 1.3)
    assert (new.gh, new.gw, new.hfov, new.fisheye, new.f_eq, new.f_pin) == (
        old.gh,
        old.gw,
        old.hfov,
        old.fisheye,
        old.f_eq,
        old.f_pin,
    )
    rows, cols = np.meshgrid(np.arange(135) + 0.5, np.arange(240) + 0.5, indexing="ij")
    gp_old = groundgeom.ground_point(old, rows, cols, 0.45)
    gp_new = groundgeom.ground_point(new, rows, cols, 0.45)
    for a, b in zip(gp_old, gp_new, strict=True):
        assert np.array_equal(a, b, equal_nan=True)


def test_geometry_with_a_principal_point_offset_shifts_the_ground_point() -> None:
    centred = groundgeom.Geometry.from_lens(Lens.from_K(180.0, 180.0, 120.0, 67.5, 240, 135), 1.3)
    shifted = groundgeom.Geometry.from_lens(Lens.from_K(180.0, 180.0, 123.0, 67.5, 240, 135), 1.3)
    _f0, r0 = groundgeom.ground_point(centred, 100.0, 120.0, 0.5)
    _f1, r1 = groundgeom.ground_point(shifted, 100.0, 120.0, 0.5)
    assert float(r1) < float(r0)  # the pixel is 3 px left of the optical axis
    # the inverse still holds
    row, col = groundgeom.ground_pixel(shifted, _f1, r1, 0.5)
    assert (float(row), float(col)) == pytest.approx((100.0, 120.0))


def test_lateral_m_principal_point_offset() -> None:
    assert geom.lateral_m(0.5, 10.0, 240, 180.0) == 0.0
    # 3 px right of the optical axis column at 10 m with f = 180 px: 3 * 10 / 180
    assert geom.lateral_m(0.5, 10.0, 240, 180.0, -3.0) == pytest.approx(3.0 * 10.0 / 180.0)
