"""``engine.student.labels``: reference range -> model input labels, windowing, bands, class merge (v26.4.2)."""

from __future__ import annotations

import numpy as np
import numpy.typing as npt
import pytest

from engine.reference import RectGeom, rect_geometry, rectify_map_geom
from engine.student import labels
from tests.phone_lens import PHONE_HFOV_DEG

SRC_W, SRC_H, HFOV = 1920, 1080, PHONE_HFOV_DEG
VIEW_DEG = 40.0  # the rectified view's long side (was 100 deg on the fisheye)
IN_W, IN_H = 1280, 736


def _work_geom() -> RectGeom:
    return rect_geometry(SRC_W, SRC_H, HFOV, None, IN_W, IN_H, VIEW_DEG, 1.0).scaled(0.5)


def _field(g: RectGeom) -> npt.NDArray[np.float32]:
    """A range field whose value identifies the rectified pixel it sits on."""
    v, u = np.mgrid[0 : g.out_h, 0 : g.out_w]
    field: npt.NDArray[np.float32] = (1.0 + u * 0.01 + v * 0.0001).astype(np.float32)
    return field


def test_letterbox_geometry() -> None:
    sx, sy, pad_x, pad_y, content_h = labels.letterbox_geometry(3840, 2160, IN_W, IN_H)
    assert (sx, sy, pad_x, pad_y, content_h) == (1280 / 3840, 720 / 2160, 0.0, 8.0, 720.0)


def test_source_to_rect_inverts_rectify_map() -> None:
    g = _work_geom()
    mx, my = rectify_map_geom(SRC_W, SRC_H, HFOV, g, clamp=False)
    v, u = np.mgrid[0 : g.out_h : 7, 0 : g.out_w : 9]
    uu, vv, front = labels.source_to_rect(
        mx[v, u].astype(np.float64), my[v, u].astype(np.float64), g, SRC_W, SRC_H, HFOV
    )
    assert front.all()
    assert np.abs(uu - u).max() < 0.05
    assert np.abs(vv - v).max() < 0.05


def test_range_map_centre_keeps_value() -> None:
    g = _work_geom()
    rmap = labels.build_range_map(g, SRC_W, SRC_H, HFOV, IN_W, IN_H, 2)
    rng = labels.apply_range_map(_field(g), rmap)
    gh, gw = rmap.ok.shape
    assert (gh, gw) == (IN_H // 2, IN_W // 2)
    cy, cx = gh // 2, gw // 2  # the cell touching the optical centre
    assert rmap.ok[cy, cx]
    assert abs(rmap.cols[cy, cx] - g.cx) <= 2.0
    assert abs(rmap.rows[cy, cx] - g.cy) <= 2.0
    expect = _field(g)[rmap.rows[cy, cx], rmap.cols[cy, cx]]
    assert rng[cy, cx] == pytest.approx(expect)
    assert rmap.secant[cy, cx] == pytest.approx(1.0, abs=0.01)


def test_range_map_invalid_outside_crop_and_padding() -> None:
    g = _work_geom()
    rmap = labels.build_range_map(g, SRC_W, SRC_H, HFOV, IN_W, IN_H, 2)
    assert not rmap.ok[:3].any()  # the 8 padding rows (cells 0..3)
    assert not rmap.ok[-3:].any()
    assert not rmap.ok[4, 0]  # a corner ray is outside the 40 degree rectified crop
    assert rmap.ok[IN_H // 4, IN_W // 4]
    rng = labels.apply_range_map(_field(g), rmap)
    assert (rng[~rmap.ok] == 0).all()


def test_apply_range_map_drops_nan_and_far() -> None:
    g = _work_geom()
    rmap = labels.build_range_map(g, SRC_W, SRC_H, HFOV, IN_W, IN_H, 2)
    f = _field(g)
    f[:] = 30.0
    assert (labels.apply_range_map(f, rmap) == 0).all()  # beyond 25 m
    f[:] = np.nan
    assert (labels.apply_range_map(f, rmap) == 0).all()
    f[:] = 7.0
    out = labels.apply_range_map(f.astype(np.float16), rmap)
    assert (out[rmap.ok] == 7.0).all()


def test_portrait_view_keeps_the_ray() -> None:
    land = labels.landscape_view(IN_W, IN_H, 0.0, 8.0)
    xs = labels.portrait_x0s(land.x_lo, land.x_hi - land.x_lo, land.y_hi - land.y_lo)
    assert xs == pytest.approx([0.0, (1280 - 405) / 2, 1280 - 405])
    for x0 in xs:
        view = labels.portrait_view(land, x0, IN_H, IN_W)
        assert (view.width, view.height) == (736, 1280)
        # content corners
        lx, ly = view.to_landscape(np.array([8.0, 728.0]), np.array([0.0, 1280.0]))
        assert lx == pytest.approx([x0, x0 + 405.0])
        assert ly == pytest.approx([8.0, 728.0])
        # a label grid whose value names its landscape cell: portrait samples are the same cells (same ray)
        grid = (np.arange(IN_H // 2)[:, None] * 10000 + np.arange(IN_W // 2)[None, :]).astype(np.int64)
        got, inside = labels.sample_grid(grid, 2, view, 184, 320, 4, -1)
        cx = (np.arange(184) + 0.5) * 4
        cy = (np.arange(320) + 0.5) * 4
        lcx, lcy = view.to_landscape(cx.astype(np.float64), cy.astype(np.float64))
        want = np.floor(lcy / 2).astype(np.int64)[:, None] * 10000 + np.floor(lcx / 2).astype(np.int64)[None, :]
        assert (got[inside] == want[inside]).all()
        assert not inside[:, :1].any()  # the 8 px side padding (2 cells)
        assert inside[:, 5:-5].all()
        assert (got[~inside] == -1).all()


def test_sample_grid_landscape_identity() -> None:
    land = labels.landscape_view(IN_W, IN_H, 0.0, 8.0)
    grid = np.arange(368 * 640, dtype=np.int64).reshape(368, 640)
    got, inside = labels.sample_grid(grid, 2, land, 320, 184, 4, 0)
    assert (
        got[inside] == grid[1::2, 1::2][inside]
    ).all()  # cell centre of a 4 px cell = a 2 px cell's [1::2]... centre
    assert not inside[0].any()  # padding rows


def test_render_view_portrait() -> None:
    land = labels.landscape_view(IN_W, IN_H, 0.0, 8.0)
    img = np.zeros((IN_H, IN_W, 3), np.uint8)
    img[..., 0] = (np.arange(IN_W) * 255 // (IN_W - 1)).astype(np.uint8)[None, :]
    img[:8] = 0
    img[-8:] = 0
    view = labels.portrait_view(land, labels.portrait_x0s(0.0, 1280.0, 720.0)[1], IN_H, IN_W)
    out = labels.render_view(img, view)
    assert out.shape == (1280, 736, 3)
    assert (out[:, :8] == 0).all()
    assert (out[:, 728:] == 0).all()
    mid = int(out[640, 368, 0])
    assert abs(mid - 127) <= 3  # centre of the window = centre of the frame
    assert out[640, 20, 0] < mid < out[640, 700, 0]
    assert labels.render_view(img, land) is img


def test_cm_roundtrip_and_bands() -> None:
    r = np.array([0.0, 0.004, 4.99, 5.0, 12.345, 24.99, 25.0, 30.0], np.float32)
    back = labels.cm_to_range(labels.range_to_cm(r))
    assert back[0] == 0.0
    assert back[2] == pytest.approx(4.99, abs=0.006)
    assert labels.band_index(r).tolist() == [-1, 0, 0, 1, 2, 4, -1, -1]


def test_band_weights_inverse_frequency() -> None:
    counts = np.array([400.0, 200.0, 100.0, 0.0, 50.0])
    w = labels.band_weights(counts)
    assert w[3] == 0.0
    assert (counts * w).sum() == pytest.approx(counts.sum())  # mean weight 1 over the valid pixels
    assert w[1] / w[0] == pytest.approx(2.0)  # half the pixels, twice the weight
    assert w[4] / w[2] == pytest.approx(2.0)
    capped = labels.band_weights([1_000_000.0, 1.0], max_ratio=10.0)
    assert capped[1] / capped[0] == pytest.approx(10.0)
    assert (labels.band_weights([0, 0, 0]) == 0).all()


def test_merge_lut_semantics() -> None:
    raw = {0: "flat--road", 1: "flat--sidewalk", 2: "object--car", 3: "void--unlabeled", 4: "human--person"}
    disp = {0: "flat road", 1: "flat sidewalk", 2: "object car", 3: "void unlabeled", 4: "person"}
    groups = {"pavement": ["flat--*"], "vehicle": ["object--car"]}
    lut, names = labels.merge_lut(raw, disp, groups, {3})
    assert names == {0: "pavement", 1: "vehicle", 2: "void unlabeled", 3: "person"}
    assert lut[0] == lut[1] == 0
    assert lut[2] == 1
    assert lut[3] == labels.IGNORE  # unclaimed void stays ignored
    assert lut[4] == 3
    assert lut[200] == labels.IGNORE
    with pytest.raises(ValueError, match="matches no class"):
        labels.merge_lut(raw, disp, {"x": ["nothing--*"]}, set())
    with pytest.raises(ValueError, match="claimed by both"):
        labels.merge_lut(raw, disp, {"a": ["flat--*"], "b": ["flat--road"]}, set())
