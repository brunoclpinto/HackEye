"""v26.5.21: the far-range curve of a LiDAR pass (``depth.mobile.lidar.farCurve``): ``far_factor`` (identity inside the
fusion blend, ramp to the first knot, interpolation, clamp), empty = off, and the config plumbing."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from engine.depthscale.nolidar import curve_factor, far_factor, parse_curve

REACH = 6.0  # nearM 5 + blendM 1


def test_empty_curve_is_off() -> None:
    assert parse_curve([]) is None
    assert parse_curve(None) is None


def test_identity_inside_the_blend() -> None:
    c = parse_curve([[6.0, 1.1], [10.0, 0.9], [20.0, 0.8]])
    assert c is not None
    for d in (0.0, 1.0, 4.0, 5.9, REACH):
        assert far_factor(c, d, REACH) == 1.0


def test_interpolation_and_clamp() -> None:
    c = parse_curve([[10.0, 0.9], [6.0, 1.1], [20.0, 0.8]])  # unsorted on purpose
    assert c == [(6.0, 1.1), (10.0, 0.9), (20.0, 0.8)]
    assert far_factor(c, 8.0, REACH) == pytest.approx(1.0)  # halfway 1.1 -> 0.9
    assert far_factor(c, 15.0, REACH) == pytest.approx(0.85)
    assert far_factor(c, 40.0, REACH) == 0.8  # clamped at the last knot
    assert far_factor(c, 10.0, REACH) == pytest.approx(curve_factor(c, 10.0))


def test_ramp_from_the_blend_end_to_a_far_first_knot() -> None:
    c = parse_curve([[10.0, 0.9], [20.0, 0.8]])
    assert c is not None
    assert far_factor(c, 8.0, REACH) == pytest.approx(0.95)  # halfway between reach (1.0) and the first knot (0.9)
    assert far_factor(c, 10.0, REACH) == pytest.approx(0.9)


def test_shipped_config_has_the_key_and_one_hkm_profile() -> None:
    cfg = json.loads((Path(__file__).resolve().parents[4] / "common" / "config" / "collision.json").read_text())
    assert isinstance(cfg["depth"]["mobile"]["lidar"]["farCurve"], list)  # base: empty = off (every other variant)
    assert set(cfg["depthProfiles"]) == {"hkm"}


def test_plane_lidar_anchor_resolution() -> None:
    from engine.depthscale.nolidar import resolve_anchor

    assert resolve_anchor("plane-lidar", True) == "plane"
    assert resolve_anchor("plane-lidar", False) == "none"  # no LiDAR read (dropped, off, GoPro): the plain metric map
    for m in ("plane", "none", "per-frame", "initial"):
        assert resolve_anchor(m, True) == resolve_anchor(m, False) == m


def test_hkm_profile_far_curve_is_valid() -> None:
    cfg = json.loads((Path(__file__).resolve().parents[4] / "common" / "config" / "collision.json").read_text())
    knots = cfg["depthProfiles"]["hkm"]["depth.mobile.lidar.farCurve"]
    c = parse_curve(knots)
    assert c is not None and [k[0] for k in c] == sorted(k[0] for k in c)
    assert all(k[0] >= cfg["depth"]["lidar"]["nearM"] + cfg["depth"]["lidar"]["blendM"] for k in c)  # beyond the blend
    assert all(0.8 < k[1] < 1.2 for k in c)
    assert far_factor(c, cfg["depth"]["lidar"]["nearM"], REACH) == 1.0
