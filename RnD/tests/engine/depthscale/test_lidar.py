"""v26.5.2: LiDAR as the near-range truth (``engine.depthscale.lidar``): the scale anchor (known scale, holes,
gaps), the near
fusion (continuity of the blend), the ground-plane height / pitch, and the mobile near-range correction."""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import numpy.typing as npt
import pytest

from engine.core.lens import Lens
from engine.depthscale import lidar

Arr = npt.NDArray[Any]
GH, GW, DH, DW = 135, 240, 68, 120
LENS = Lens.from_K(180.0, 180.0, 120.0, 67.5, GW, GH)
STATIC = np.zeros(256, dtype=bool)
STATIC[1] = True  # class 1 = static; class 2 = mover
CFG = {"minPixels": 100, "emaSeconds": 0.0, "holdSeconds": 2.0}


def _depth(scale_true: float = 0.4, level: float = 1.0) -> Arr:
    """Mono depth in raw units for a flat ground seen from 1.4 m: raw = true / scale_true."""
    ld = _ground(1.4, 0.0)
    return (ld / scale_true).astype(np.float32) * level


def _ground(h: float, pitch_deg: float) -> Arr:
    """Planar z of a flat ground (camera ``h`` above it, ``pitch_deg`` up) for the depth grid; NaN above the horizon."""
    col, row = np.meshgrid((np.arange(DW) + 0.5) / DW * GW, (np.arange(DH) + 0.5) / DH * GH)
    _xn, yn = LENS.ray(col, row)
    th = math.radians(pitch_deg)
    # camera axes in the world (y up, x right, z forward at pitch): ray d = (xn, yn, 1); down = (0, cos, -sin)...
    # solve z for y_world = -h
    # world up component of the ray: u = -yn * cos(th) + sin(th)  (+ pitch up)
    up = -yn * math.cos(th) + math.sin(th)
    with np.errstate(divide="ignore", invalid="ignore"):
        z = np.where(up < -1e-3, h / -up, np.nan)
    return np.where((z > 0.3) & (z < 60), z, np.nan).astype(np.float32)


def _grid() -> Arr:
    return np.ones((GH, GW), dtype=np.uint8)


def _new(cfg: dict[str, Any] | None = None) -> lidar.LidarDepth:
    return lidar.LidarDepth({**CFG, **(cfg or {})}, LENS, DH, DW, GH, GW, STATIC)


def test_the_scale_is_the_median_ratio_over_static_pixels_in_range() -> None:
    mono = _depth(0.4)
    lid = _ground(1.4, 0.0)
    L = _new()
    n = L.update_scale(0.0, 0.2, mono, lid, _grid())
    assert n >= 100
    assert L.scale is not None and abs(L.scale - 0.4) < 1e-3


def test_holes_and_movers_do_not_move_the_scale() -> None:
    mono = _depth(0.4)
    lid = _ground(1.4, 0.0)
    rng = np.random.RandomState(1)
    lid = np.where(rng.rand(DH, DW) < 0.4, np.nan, lid)  # 40 % holes
    mono2 = mono.copy()
    grid = _grid()
    grid[:, :120] = 2  # the left half is a mover: its (wrong) ratio is ignored
    mono2[:, : DW // 2] *= 3.0
    L = _new()
    L.update_scale(0.0, 0.2, mono2, lid, grid)
    assert L.scale is not None and abs(L.scale - 0.4) < 1e-3


def test_too_few_pixels_hold_then_drop_the_scale() -> None:
    mono, lid = _depth(0.4), _ground(1.4, 0.0)
    L = _new()
    L.update_scale(0.0, 0.2, mono, lid, _grid())
    sparse = np.full_like(lid, np.nan)
    sparse[60:62, :10] = 2.0  # 20 pixels < minPixels
    assert L.update_scale(1.0, 1.0, mono, sparse, _grid()) == 20
    assert L.scale is not None  # held
    L.update_scale(2.5, 1.5, mono, None, _grid())  # a gap (no LiDAR frame) past holdSeconds
    assert L.scale is None
    L.update_scale(3.0, 0.5, mono, lid, _grid())
    assert L.scale is not None


def test_scale_is_smoothed_in_log_space() -> None:
    mono = _depth(0.4)
    lid = _ground(1.4, 0.0)
    L = _new({"emaSeconds": 1.0})
    L.update_scale(0.0, 0.0, mono, lid, _grid())
    L.update_scale(0.5, 0.5, mono, lid * 1.3, _grid())  # the LiDAR says 1.3x the scale
    a = 1.0 - math.exp(-0.5)
    assert abs(float(L.scale or 0) - 0.4 * math.exp(a * math.log(1.3))) < 2e-3


def test_fusion_is_lidar_near_scaled_mono_far_and_continuous() -> None:
    d = np.linspace(0.5, 9.0, 400)
    mono_m = d * 1.1  # the scaled mono reads 10 % too far everywhere
    f = lidar.fuse_metres(mono_m, d, 5.0, 1.0)
    assert np.allclose(f[d <= 4.0], d[d <= 4.0])
    assert np.allclose(f[d >= 5.0], mono_m[d >= 5.0])
    assert np.max(np.abs(np.diff(f))) < 0.05  # no step over the 4-5 m hand-over (the grid step is 0.02 m)
    mid = np.argmin(np.abs(d - 4.5))
    w = 5.0 - d[mid]
    assert abs(f[mid] - (w * d[mid] + (1 - w) * mono_m[mid])) < 1e-9
    assert np.all(np.isnan(lidar.fuse_metres(np.array([np.nan]), np.array([np.nan]), 5.0, 1.0)))
    assert lidar.fuse_metres(np.array([np.nan]), np.array([2.0]), 5.0, 1.0)[0] == 2.0  # a mono hole under a LiDAR pixel


def test_fuse_raw_times_the_scale_is_the_fused_metres() -> None:
    mono = _depth(0.4)
    lid = _ground(1.4, 0.0)
    L = _new()
    L.update_scale(0.0, 0.2, mono, lid, _grid())
    raw = L.fuse_raw(mono, lid * 1.02)  # the mono is "right"; the LiDAR 2 % further: the near pixels follow the LiDAR
    fused = lidar.fuse_metres(mono * L.scale, lid * 1.02, 5.0, 1.0)
    ok = np.isfinite(fused)
    assert np.allclose(raw[ok] * L.scale, fused[ok], rtol=1e-5)
    assert L.fuse_raw(mono, None) is mono  # no LiDAR frame: the mono map as it is


def test_ground_plane_gives_height_and_pitch() -> None:
    for h, pitch in ((1.35, 0.0), (1.1, -12.0), (1.6, 8.0)):
        lid = _ground(h, pitch)
        L = _new()
        reg = np.zeros((GH, GW), dtype=bool)
        reg[60:, :] = True
        fit = L.fit_plane(lid, reg)
        assert fit is not None, (h, pitch)
        assert abs(fit[0] - h) < 0.03, (h, pitch, fit)
        assert abs(fit[1] - pitch) < 1.0, (h, pitch, fit)


def test_ground_plane_ignores_objects_and_needs_points() -> None:
    lid = _ground(1.35, 0.0)
    lid[30:50, 40:60] = 2.0  # a wall segment through the region
    L = _new()
    reg = np.ones((GH, GW), dtype=bool)
    fit = L.fit_plane(lid, reg)
    assert fit is not None and abs(fit[0] - 1.35) < 0.05
    assert L.fit_plane(np.full_like(lid, np.nan), reg) is None
    assert L.fit_plane(lid, None) is None


def test_height_is_the_median_of_the_window() -> None:
    L = _new({"height": {"minFits": 3, "windowSeconds": 4.0}})
    assert L.height_m() is None
    for i, h in enumerate((1.3, 1.5, 1.4, 5.0)):  # an outlier fit
        L.add_fit(float(i), (h, 0.0, 0.9))
    assert abs(float(L.height_m() or 0) - 1.45) < 1e-9
    L.add_fit(10.0, (1.2, 0.0, 0.9))  # the old fits fall out of the window
    assert L.height_m() is None


def test_object_correct_scales_only_the_object_pixels() -> None:
    mono = np.full((DH, DW), 4.0, dtype=np.float32)
    grid = np.ones((GH, GW), dtype=np.uint8)
    grid[:, :120] = 2
    lut = np.zeros(256, dtype=bool)
    lut[2] = True
    out = lidar.object_correct(mono, grid, lut, 0.75)
    assert np.allclose(out[:, : DW // 2], 3.0) and np.allclose(out[:, DW // 2 :], 4.0)
    assert out.dtype == mono.dtype and np.all(mono == 4.0)  # the input is not touched


def test_prefer_raw_is_the_lidar_in_raw_units_within_the_item_range_v26_5_5() -> None:
    L = _new()
    mono = _depth(0.4)
    L.update_scale(0.0, 0.2, mono, _ground(1.4, 0.0), _grid())
    lid = np.full((DH, DW), np.nan, dtype=np.float32)
    lid[10, 10], lid[11, 11], lid[12, 12] = 2.0, 5.4, 5.6
    out = L.prefer_raw(lid)
    assert out is not None
    assert out[10, 10] == pytest.approx(2.0 / 0.4, rel=1e-3) and out[11, 11] == pytest.approx(5.4 / 0.4, rel=1e-3)
    assert np.isnan(out[12, 12]) and np.isnan(out[0, 0])  # beyond itemMaxM / no measurement
    assert L.prefer_raw(None) is None
    assert _new({"itemMaxM": 0}).prefer_raw(lid) is None  # off
    assert _new().prefer_raw(lid) is None  # no scale yet


def test_item_depth_reads_the_lidar_pixels_of_a_thin_item_v26_5_5() -> None:
    """A pole 6 columns wide: LiDAR measured 2 of them (1.5 m), the fused map holds the background (3 m) elsewhere.
    The median over the LiDAR pixels wins when there are enough of them; else the fused median stays."""
    import dataclasses

    from engine.depthscale.scale import item_depth_m

    dmap = np.full((DH, DW), 3.0, dtype=np.float32)
    prefer = np.full((DH, DW), np.nan, dtype=np.float32)
    rr, cc = np.meshgrid(np.arange(30, 40), np.arange(40, 46), indexing="ij")
    prefer[30:40, 44:46] = 1.5
    dmap[30:40, 44:46] = 1.5
    it = _bare_item()
    it = dataclasses.replace(it, depth_cells=(rr.ravel() * GH // DH, cc.ravel() * GW // DW))
    plain = item_depth_m(it, dmap, GH, GW, 1.0)
    assert plain == pytest.approx(3.0)  # the legacy median reads the background
    assert item_depth_m(it, dmap, GH, GW, 1.0, prefer) == pytest.approx(1.5)
    assert item_depth_m(it, dmap, GH, GW, 1.0, prefer, (3, 0.9, 8, 20.0)) == pytest.approx(3.0)  # too small a share
    assert item_depth_m(it, dmap, GH, GW, 1.0, None) == pytest.approx(3.0)
    # a thin mask (6 columns) reads the near edge of its LiDAR pixels, a wide one (> itemThinCols) their median
    prefer[30:40, 40:44] = 3.0
    assert item_depth_m(it, dmap, GH, GW, 1.0, prefer) == pytest.approx(1.5)  # the near edge: the pole
    assert item_depth_m(it, dmap, GH, GW, 1.0, prefer, (3, 0.25, 4, 20.0)) == pytest.approx(3.0)  # "wide": the median


def _bare_item() -> Any:
    from engine.core.types import Item

    return Item(
        group="static",
        class_name="pole",
        bbox=[0.3, 0.4, 0.4, 0.6],
        contact_y=0.6,
        distance_m=3.0,
        lateral_m=0.0,
        bearing=0.0,
        clock=12,
        pan=0.0,
        area_frac=0.01,
        clipped=False,
        touches=True,
        lane_hit=True,
        along_path=False,
        lane_cover=1.0,
    )
