"""v26.5.3 (2.3c): grid-cell thresholds as angles. GoPro cells are the definition (identity, config untouched); a mobile
lens converts lengths x lin and areas x lin^2 with the same physical size."""

from __future__ import annotations

import math

import numpy as np
import pytest

from engine.core import cells
from engine.core.config import load_config
from engine.core.lens import Lens
from engine.egosignals.series import motion_series

PHONE = Lens.from_K(176.96, 176.96, 120.35, 67.5, 240.0, 135.0)  # the grid lens of Chest-left-iphone-0014


def test_gopro_lens_is_the_identity() -> None:
    cfg = load_config()
    for proj in ("fisheye", "rectilinear"):
        lens = Lens.from_hfov(118.0, proj, 240, 135)
        sc = cells.scale_for(lens, "mobile", False)  # a GoPro rig is never mobile
        assert not sc.on
        assert sc.lin == 1.0 and sc.area == 1.0
        out, done = cells.converted_config(cfg, sc)
        assert out is cfg and done == {}
    # even "on for every rig" leaves the 118 deg equidistant GoPro lens alone
    assert not cells.scale_for(Lens.from_hfov(118.0, "fisheye", 240, 135), True, True).on


def test_phone_lengths_and_areas() -> None:
    sc = cells.scale_for(PHONE, "mobile", True)
    assert sc.on
    assert sc.cell_deg == pytest.approx(math.degrees(1 / 176.96))
    assert sc.lin == pytest.approx(cells.GOPRO_CELL_DEG / sc.cell_deg)
    assert sc.area == pytest.approx(sc.lin**2)
    cfg = load_config()
    assert cfg["cells"]["skip"] == ["minComponentFraction", "distance.anchorMinCells"]  # shipped
    cfg["cells"]["skip"] = []
    out, done = cells.converted_config(cfg, sc)
    assert out is not cfg
    # the same angle: GoPro enterPx cells x GoPro cell angle == phone cells x phone cell angle
    for k in ("ego.stationary.enterPx", "ego.stationary.leavePx"):
        d0, n0 = cells._get(cfg, k)  # type: ignore[misc]
        d1, n1 = cells._get(out, k)  # type: ignore[misc]
        assert d1[n1] * sc.cell_deg == pytest.approx(d0[n0] * cells.GOPRO_CELL_DEG)
    d0, n0 = cells._get(cfg, "minComponentFraction")  # type: ignore[misc]
    d1, n1 = cells._get(out, "minComponentFraction")  # type: ignore[misc]
    assert d1[n1] * sc.cell_deg**2 == pytest.approx(d0[n0] * cells.GOPRO_CELL_DEG**2)
    # counts stay integers (rows, margins, cells) and the source config is not changed
    for k in ("geometry.minRegionRows", "surfaces.passUnderRows", "roles.boundaryMarginPx", "tree.gapRows"):
        d1, n1 = cells._get(out, k)  # type: ignore[misc]
        assert isinstance(d1[n1], int)
    assert cfg["geometry"]["minRegionRows"] == 12
    assert set(done) == set(cells.LENGTH_KEYS) | set(cells.AREA_KEYS)


def test_mode_switch() -> None:
    assert not cells.scale_for(PHONE, False, True).on
    assert not cells.scale_for(PHONE, "mobile", False).on
    assert cells.scale_for(PHONE, True, False).on
    assert cells.scale_for(PHONE, "all", False).on
    assert not cells.scale_for(PHONE, "off", True).on  # the Lab sends strings (override types are kept)
    assert not cells.scale_for(None, "mobile", True).on


def test_every_cell_key_exists_in_the_shipped_config() -> None:
    cfg = load_config()
    for k in cells.LENGTH_KEYS + cells.AREA_KEYS:
        assert cells._get(cfg, k) is not None, k


def test_flow_heading_is_the_lens_bearing() -> None:
    ego = load_config()["ego"]
    t = np.arange(0, 20, 1 / 30.0)
    m = {"t": t, "dx": np.full(len(t), 0.002), "dy": np.zeros(len(t))}
    a = motion_series(m, 69.0, ego)
    b = motion_series(m, 69.0, ego, None)
    assert a is not None and b is not None
    assert np.array_equal(a[2], b[2])  # no lens: dx * hfov, as before
    assert np.array_equal(a[2], np.cumsum(-m["dx"] * 69.0))
    c = motion_series(m, 69.0, ego, PHONE)
    assert c is not None
    step = -math.degrees(math.atan(0.002 * 240.0 / 176.96))
    assert c[2][-1] == pytest.approx(step * len(t))
    # a hfov-only equidistant lens keeps today's formula
    assert np.array_equal(motion_series(m, 69.0, ego, Lens.from_hfov(69.0, "fisheye", 240, 135))[2], a[2])  # type: ignore[index]


def test_pan_fraction() -> None:
    hf = Lens.from_hfov(100.0, "rectilinear", 240, 135)
    assert hf.pan_fraction(10.0, 20.0) == (20.0 - 10.0) / 100.0  # bit equal to the old ``delta / hfov``
    x = PHONE.project(math.tan(math.radians(12.0)), 0.0)[0] / PHONE.w
    x0 = PHONE.project(math.tan(math.radians(-3.0)), 0.0)[0] / PHONE.w
    assert PHONE.pan_fraction(-3.0, 12.0) == pytest.approx(float(x - x0))


def test_skip_keeps_the_cells_of_a_key() -> None:
    cfg = load_config()
    cfg["cells"]["skip"] = ["minComponentFraction"]
    out, done = cells.converted_config(cfg, cells.scale_for(PHONE, "mobile", True))
    assert out["minComponentFraction"] == cfg["minComponentFraction"]
    assert "minComponentFraction" not in done and "geometry.minRegionRows" in done
