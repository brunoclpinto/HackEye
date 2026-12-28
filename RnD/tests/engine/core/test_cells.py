"""v26.5.3 (2.3c): grid-cell thresholds as angles. The reference cell is the definition (identity, config untouched);
a phone
lens converts lengths x lin and areas x lin^2 with the same physical size. (v26.6.4: ``GOPRO_*`` -> ``REFERENCE_*``;
no rig is
"non-mobile" any more.)"""

from __future__ import annotations

import math

import numpy as np
import pytest

from engine.core import cells
from engine.core.config import load_config
from engine.core.lens import Lens
from engine.egosignals.series import flow_pan

PHONE = Lens.from_K(176.96, 176.96, 120.35, 67.5, 240.0, 135.0)  # the grid lens of Chest-left-iphone-0014


def test_the_reference_lens_is_the_identity() -> None:
    cfg = load_config()
    fx = 1.0 / math.radians(cells.REFERENCE_CELL_DEG)  # a lens whose cell is the reference cell
    lens = Lens.from_K(fx, fx, 120.0, 67.5, 240.0, 135.0)
    sc = cells.scale_for(lens, True)
    assert not sc.on
    assert sc.lin == 1.0 and sc.area == 1.0
    out, done = cells.converted_config(cfg, sc)
    assert out is cfg and done == {}


def test_phone_lengths_and_areas() -> None:
    sc = cells.scale_for(PHONE, True)
    assert sc.on
    assert sc.cell_deg == pytest.approx(math.degrees(1 / 176.96))
    assert sc.lin == pytest.approx(cells.REFERENCE_CELL_DEG / sc.cell_deg)
    assert sc.area == pytest.approx(sc.lin**2)
    cfg = load_config()
    assert cfg["cells"]["skip"] == ["minComponentFraction", "distance.anchorMinCells"]  # shipped
    cfg["cells"]["skip"] = []
    out, done = cells.converted_config(cfg, sc)
    assert out is not cfg
    # the same angle: reference cells x reference cell angle == phone cells x phone cell angle
    for k in ("personSplit.minPiecePx", "distance.groundDepth.minRowsBelowHorizon"):
        d0, n0 = cells._get(cfg, k)  # type: ignore[misc]
        d1, n1 = cells._get(out, k)  # type: ignore[misc]
        assert d1[n1] * sc.cell_deg == pytest.approx(d0[n0] * cells.REFERENCE_CELL_DEG)
    d0, n0 = cells._get(cfg, "minComponentFraction")  # type: ignore[misc]
    d1, n1 = cells._get(out, "minComponentFraction")  # type: ignore[misc]
    assert d1[n1] * sc.cell_deg**2 == pytest.approx(d0[n0] * cells.REFERENCE_CELL_DEG**2)
    # counts stay integers (rows, margins, cells) and the source config is not changed
    for k in ("geometry.minRegionRows", "surfaces.passUnderRows", "roles.boundaryMarginPx", "tree.gapRows"):
        d1, n1 = cells._get(out, k)  # type: ignore[misc]
        assert isinstance(d1[n1], int)
    assert cfg["geometry"]["minRegionRows"] == 12
    # the shipped config no longer has ``ego.stationary`` (v26.6.4); the frozen device config does, so the keys stay
    # in LENGTH_KEYS
    assert set(done) == (set(cells.LENGTH_KEYS) | set(cells.AREA_KEYS)) - set(cells.FROZEN_ONLY_KEYS)


def test_mode_switch() -> None:
    assert not cells.scale_for(PHONE, False).on
    assert cells.scale_for(PHONE, True).on
    assert cells.scale_for(PHONE, "mobile").on  # the string of the frozen device config
    assert cells.scale_for(PHONE, "all").on
    assert not cells.scale_for(PHONE, "off").on  # the Lab sends strings (override types are kept)
    assert not cells.scale_for(None, True).on


def test_every_cell_key_exists_in_the_shipped_config() -> None:
    cfg = load_config()
    for k in cells.LENGTH_KEYS + cells.AREA_KEYS:
        if k not in cells.FROZEN_ONLY_KEYS:
            assert cells._get(cfg, k) is not None, k


def test_image_pan_is_the_lens_bearing() -> None:
    t = np.arange(0, 20, 1 / 30.0)
    m = {"t": t, "dx": np.full(len(t), 0.002), "dy": np.zeros(len(t))}
    a = flow_pan(m, 69.0)
    b = flow_pan(m, 69.0, None)
    assert a is not None and b is not None
    assert np.array_equal(a[1], b[1])  # no lens: dx * hfov, as before
    assert np.array_equal(a[1], np.cumsum(-m["dx"] * 69.0))
    c = flow_pan(m, 69.0, PHONE)
    assert c is not None
    step = -math.degrees(math.atan(0.002 * 240.0 / 176.96))
    assert c[1][-1] == pytest.approx(step * len(t))


def test_pan_fraction() -> None:
    hf = Lens.from_hfov(100.0, 240, 135)
    assert hf.pan_fraction(10.0, 20.0) == (20.0 - 10.0) / 100.0  # bit equal to the old ``delta / hfov``
    x = PHONE.project(math.tan(math.radians(12.0)), 0.0)[0] / PHONE.w
    x0 = PHONE.project(math.tan(math.radians(-3.0)), 0.0)[0] / PHONE.w
    assert PHONE.pan_fraction(-3.0, 12.0) == pytest.approx(float(x - x0))


def test_skip_keeps_the_cells_of_a_key() -> None:
    cfg = load_config()
    cfg["cells"]["skip"] = ["minComponentFraction"]
    out, done = cells.converted_config(cfg, cells.scale_for(PHONE, True))
    assert out["minComponentFraction"] == cfg["minComponentFraction"]
    assert "minComponentFraction" not in done and "geometry.minRegionRows" in done
