"""v26.5.8 follow-up: the danger lane keeps its 4 m angle (``geometry.dangerConeFromM``)."""

from __future__ import annotations

import math

import numpy as np
import pytest

from engine.core import groundgeom
from engine.core.groundgeom import danger_half_m
from engine.output.hazards import lane_polygon

GH, GW, HFOV = 135, 240, 68.3
F = (GW / 2.0) / math.tan(math.radians(HFOV) / 2.0)


def test_half_unchanged_up_to_the_cone_and_widens_after() -> None:
    assert danger_half_m(1.0, 0.6, 4.0) == pytest.approx(0.6)
    assert danger_half_m(4.0, 0.6, 4.0) == pytest.approx(0.6)
    assert danger_half_m(6.7, 0.6, 4.0) == pytest.approx(1.005)
    arr = danger_half_m(np.array([2.0, 8.0]), 0.6, 4.0)
    assert arr == pytest.approx([0.6, 1.2])


def test_null_or_zero_is_the_fixed_lane() -> None:
    for cone in (None, 0, 0.0):
        assert danger_half_m(9.0, 0.6, cone) == pytest.approx(0.6)
        assert danger_half_m(np.array([2.0, 9.0]), 0.6, cone) == pytest.approx([0.6, 0.6])


def test_mask_matches_the_old_lane_near_and_is_wider_far() -> None:
    old = groundgeom.frame_geometry(GH, GW, 0.4, 1.28, F, HFOV, 0.6, None, 0)
    new = groundgeom.frame_geometry(GH, GW, 0.4, 1.28, F, HFOV, 0.6, None, 0, cone_from_m=4.0)
    near_row = int(GH * (0.4 + 1.28 * F / (3.0 * GH)))  # 3 m ahead
    far_row = int(GH * (0.4 + 1.28 * F / (8.0 * GH)))  # 8 m ahead
    assert np.array_equal(old.lane[near_row:], new.lane[near_row:])
    assert new.lane[far_row].sum() > 1.8 * old.lane[far_row].sum()


def test_polygon_widens_past_the_cone() -> None:
    geo = groundgeom.frame_geometry(GH, GW, 0.4, 1.28, F, HFOV, 0.6, None, 0, cone_from_m=4.0)
    fixed = lane_polygon(geo, 0.6, 7.0)
    cone = lane_polygon(geo, 0.6, 7.0, 4.0)
    assert len(fixed) == 4
    assert len(cone) == 6
    assert cone[:2] == fixed[:2]
    assert (cone[3][0] - cone[4][0]) > (fixed[2][0] - fixed[3][0])
