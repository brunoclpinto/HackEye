"""v26.5.2: rectification / labels through a pinhole ``Lens`` (iPhone K): identity apart from the window;
``lens=None`` is the hfov-only pinhole (v26.6.3: the equidistant path of before is gone)."""

from __future__ import annotations

import numpy as np

from engine.core.lens import Lens
from engine.reference import grid_to_rect_geom, rect_geometry, rectify_map_geom
from engine.student import labels

W, H = 1920, 1080
HFOV = 70.0


def _lens(w: int = W, h: int = H, cx_off: float = 0.0) -> Lens:
    f = (w / 2) / np.tan(np.radians(35.0))
    return Lens.from_K(f, f, w / 2 + cx_off, h / 2, w, h)


def test_pinhole_view_of_the_whole_frame_is_the_frame_rescaled() -> None:
    lens = _lens()
    g = rect_geometry(W, H, HFOV, None, 1280, 736, 100.0, 0.5, lens)  # 100 deg asked, capped to the 70 deg frame
    assert abs(g.f - lens.fx * g.out_w / W) < 2e-3 * g.f  # the capped long side spans the frame width
    mx, my = rectify_map_geom(W, H, HFOV, g, clamp=False, lens=lens)
    s = W / g.out_w
    u = np.arange(g.out_w)
    # a pure affine map: source = (view + 0.5) * s - 0.5 (identity apart from scale)
    assert np.allclose(mx[g.out_h // 2], (u + 0.5) * s - 0.5, atol=2.0)
    assert np.allclose(np.diff(mx[0]), s, atol=0.01)
    assert np.allclose(np.diff(my[:, 0]), s, atol=0.01)  # isotropic: no distortion


def test_pinhole_identity_at_native_scale() -> None:
    lens = _lens(64, 48)
    g = rect_geometry(64, 48, HFOV, None, 64, 48, 100.0, 1.0, lens)
    mx, my = rectify_map_geom(64, 48, HFOV, g, clamp=False, lens=lens)
    ex, ey = np.meshgrid(np.arange(64, dtype=np.float32), np.arange(48, dtype=np.float32))
    assert np.allclose(mx, ex, atol=1e-3)
    assert np.allclose(my, ey, atol=1e-3)


def test_off_centre_principal_point_keeps_the_image_content_aligned() -> None:
    lens = _lens(cx_off=37.0)
    g = rect_geometry(W, H, HFOV, None, 1280, 736, 100.0, 0.5, lens)
    mx, _my = rectify_map_geom(W, H, HFOV, g, clamp=False, lens=lens)
    # the view centre shows the window centre (an off-axis crop), not the principal ray
    c = (g.out_w - 1) // 2
    assert abs(float(mx[0, c : c + 2].mean()) - (W - 1) / 2) < 1.0
    assert abs(g.cx - (g.out_w - 1) / 2) > 5.0  # the principal point is shifted by the 37 px offset
    # the view's principal point (g.cx) shows the source principal point
    assert abs(float(np.interp(g.cx, np.arange(g.out_w), mx[0])) - (lens.cx - 0.5)) < 1.0


def test_grid_to_rect_inverts_the_map_for_pinhole() -> None:
    lens = _lens()
    g = rect_geometry(W, H, HFOV, None, 1280, 736, 100.0, 0.5, lens)
    rows, cols, inside = grid_to_rect_geom(W, H, HFOV, g, 60, 34, lens)
    assert inside[10:25, 10:50].all()
    mx, _my = rectify_map_geom(W, H, HFOV, g, clamp=False, lens=lens)
    sx = (np.arange(60) + 0.5) * W / 60 - 0.5
    got_x = mx[rows, cols]
    assert np.abs(got_x - sx[None, :])[inside].max() < 2.0 * W / g.out_w


def test_labels_pinhole_rays_and_none_is_the_hfov_pinhole() -> None:
    lens = _lens()
    sx = np.array([[0.0, 959.5, 1919.0]])
    sy = np.array([[0.0, 539.5, 1079.0]])
    x, _y, front = labels.source_plane(sx, sy, W, H, HFOV, lens)
    assert front.all()
    assert abs(x[0, 1] - (959.5 + 0.5 - lens.cx) / lens.fx) < 1e-12 and abs(x[0, 1]) < 1e-12
    hfov_only = labels.source_plane(sx, sy, W, H, HFOV)
    assert all(
        np.array_equal(a, b)
        for a, b in zip(hfov_only, labels.source_plane(sx, sy, W, H, HFOV, Lens.from_hfov(HFOV, W, H)), strict=True)
    )
    z = labels.range_to_z(np.full((1, 4, 8), 5.0, np.float32), W, H, HFOV, lens)
    assert z.shape == (1, 4, 8) and np.nanmax(z) <= 5.0 and np.isfinite(z).all()
