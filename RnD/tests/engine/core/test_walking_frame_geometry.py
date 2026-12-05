"""v26.5.1 (W2): the walking axis in the geometry: the lane, the visible ground, the spoken clock, the map corridor."""

from __future__ import annotations

import dataclasses
import math
import types
from typing import Any

import numpy as np
import pytest

from engine.core import groundgeom
from engine.core.lens import Lens

GH, GW = 135, 240
HFOV = 68.3
F = (GW / 2.0) / math.tan(math.radians(HFOV) / 2.0)


def _geo(yaw: float = 0.0, offset: float = 0.0, cam: Lens | None = None) -> groundgeom.FrameGeo:
    return groundgeom.frame_geometry(GH, GW, 0.4, 1.28, F, HFOV, 0.6, None, 0, "rectilinear", offset, True, cam, yaw)


def _lane_centre(geo: groundgeom.FrameGeo, row: int) -> float:
    cols = np.flatnonzero(geo.lane[row])
    return float(cols.mean() + 0.5)


def test_yaw_zero_is_the_old_lane_bit_for_bit() -> None:
    old = groundgeom.frame_geometry(GH, GW, 0.4, 1.28, F, HFOV, 0.6, None, 0, "rectilinear", -0.15, True, None)
    new = _geo(0.0, -0.15)
    assert np.array_equal(old.lane, new.lane)
    assert new.walk_yaw_deg == 0.0


@pytest.mark.parametrize("yaw", [-20.0, -8.0, 6.0, 15.0])
def test_lane_centre_line_is_rotated_about_the_body(yaw: float) -> None:
    # the lane centre is a constant f tan(yaw) px right of the unrotated one (the body centre line leaves the camera
    # axis at the angle yaw), on every row below the horizon
    base, rot = _geo(0.0), _geo(yaw)
    shift = F * math.tan(math.radians(yaw))
    for row in (GH - 1, GH - 20, GH - 40):
        assert _lane_centre(rot, row) - _lane_centre(base, row) == pytest.approx(shift, abs=1.0)


def test_lane_width_across_the_walking_axis_is_kept() -> None:
    base, rot = _geo(0.0), _geo(20.0)
    row = GH - 10
    assert rot.lane[row].sum() == pytest.approx(base.lane[row].sum() / math.cos(math.radians(20.0)), rel=0.05)


def test_lane_with_an_offset_and_a_yaw_composes() -> None:
    a, b = _geo(0.0, -0.15), _geo(10.0, -0.15)
    row = GH - 10
    assert _lane_centre(b, row) - _lane_centre(a, row) == pytest.approx(F * math.tan(math.radians(10.0)), abs=1.0)


def test_lane_uses_the_principal_point_and_the_lens_focal_length() -> None:
    cam = Lens.from_K(F, F, GW / 2.0 + 3.0, GH / 2.0, GW, GH)
    a, b = _geo(0.0, cam=cam), _geo(10.0, cam=cam)
    row = GH - 10
    assert _lane_centre(b, row) - _lane_centre(a, row) == pytest.approx(F * math.tan(math.radians(10.0)), abs=1.0)


def test_walking_axis_is_the_one_place() -> None:
    settings: Any = types.SimpleNamespace(lateral_offset_m=-0.15)
    assert groundgeom.walking_axis(settings) == (-0.15, 0.0)
    assert groundgeom.walking_axis(settings, 7.5) == (-0.15, 7.5)
    assert groundgeom.walking_axis(settings, None) == (-0.15, 0.0)
    assert groundgeom.walking_axis_offset_m(settings, 7.5) == -0.15  # the offset is a mount property, not the yaw


def test_lane_polygon_follows_the_yaw() -> None:
    from engine.output.hazards import lane_polygon

    base = lane_polygon(_geo(0.0), 0.6, 4.0)
    rot = lane_polygon(_geo(10.0), 0.6, 4.0)
    shift = F * math.tan(math.radians(10.0)) / GW

    def mid(p: list[list[float]]) -> float:
        return (p[0][0] + p[1][0]) / 2.0

    assert mid(rot) - mid(base) == pytest.approx(shift, abs=1e-3)
    assert lane_polygon(_geo(0.0), 0.6, 4.0) == base


# ---- visible ground -------------------------------------------------------------------------------------------------


def test_ground_visible_chest_landscape_is_about_2_4_m() -> None:
    lens = Lens.from_hfov(68.28, "rectilinear", GW, GH)
    d = groundgeom.ground_visible_from_m(lens, -7.0, 1.28)
    alpha = math.degrees(math.atan((GH / 2.0) / lens.fy))
    assert d is not None
    assert d == pytest.approx(1.28 / math.tan(math.radians(alpha + 7.0)), rel=1e-9)
    assert 2.2 < d < 2.7  # the plan's "ground visible from about 2.4 m" (chest landscape iPhone, pitch -7 deg)


def test_ground_visible_follows_the_tilt_and_the_height() -> None:
    lens = Lens.from_hfov(68.28, "rectilinear", GW, GH)
    level = groundgeom.ground_visible_from_m(lens, 0.0, 1.28)
    down = groundgeom.ground_visible_from_m(lens, -15.0, 1.28)
    assert level is not None
    assert down is not None
    assert down < level  # looking down shows nearer ground
    assert groundgeom.ground_visible_from_m(lens, 0.0, 1.8) == pytest.approx(level * 1.8 / 1.28)
    # portrait: the long side is vertical, the near ground comes much closer (the plan: about 1.4 m)
    portrait = Lens.from_hfov(42.0, "rectilinear", GH, GW)
    p = groundgeom.ground_visible_from_m(portrait, -7.0, 1.28)
    assert p is not None
    assert p < 1.6


def test_ground_visible_is_along_the_walking_axis() -> None:
    lens = Lens.from_hfov(68.28, "rectilinear", GW, GH)
    a = groundgeom.ground_visible_from_m(lens, -7.0, 1.28)
    b = groundgeom.ground_visible_from_m(lens, -7.0, 1.28, 20.0)
    assert a is not None
    assert b == pytest.approx(a / math.cos(math.radians(20.0)))


def test_ground_visible_is_none_when_the_bottom_row_misses_the_ground() -> None:
    lens = Lens.from_hfov(68.28, "rectilinear", GW, GH)
    assert groundgeom.ground_visible_from_m(lens, 40.0, 1.28) is None  # looking up
    assert groundgeom.ground_visible_from_m(lens, None, 1.28) is None
    assert groundgeom.ground_visible_from_m(lens, float("nan"), 1.28) is None
    assert groundgeom.ground_visible_from_m(lens, -7.0, 0.0) is None


# ---- the map corridor and the blocked-ahead test ---------------------------------------------------------------------


def _static_map(size: int = 120, cell: float = 0.1) -> Any:
    from engine.worldmap.staticmap import StaticMap

    m = object.__new__(StaticMap)
    rows, cols = np.mgrid[0:size, 0:size]
    m.ob = types.SimpleNamespace(
        fwd=((size - 10) - rows) * cell,
        right=(cols - size // 2) * cell,
        size=size,
        orow=size - 10,
        oc=size // 2,
        cell=cell,
    )
    m.lane_half, m.corr_margin = 0.6, 0.0
    m.corr_full = (m.ob.fwd > 0.0) & (np.abs(m.ob.right) <= m.lane_half)
    return m


def test_corridor_rotates_with_the_walking_axis() -> None:
    m = _static_map()
    straight = m.corr_full.copy()
    m.set_walk_yaw(30.0)
    # a cell 4 m ahead along a ray 30 deg right of the pose axis is inside; the cell straight ahead is not
    a = math.radians(30.0)
    r, c = int(m.ob.orow - 4.0 * math.cos(a) / m.ob.cell), int(m.ob.oc + 4.0 * math.sin(a) / m.ob.cell)
    assert m.corr_full[r, c]
    assert not m.corr_full[int(m.ob.orow - 40), int(m.ob.oc)]
    assert straight[int(m.ob.orow - 40), int(m.ob.oc)]
    m.set_walk_yaw(0.0)
    assert np.array_equal(m.corr_full, straight)
    assert m.wfwd is m.ob.fwd  # the pose arrays again, nothing copied


def test_rotate_to_walk_is_the_identity_at_zero() -> None:
    m = _static_map()
    f, r = np.array([3.0]), np.array([1.0])
    assert m.rotate_to_walk(f, r) == (f, r) or all(a is b for a, b in zip(m.rotate_to_walk(f, r), (f, r), strict=True))
    m.set_walk_yaw(90.0)
    fw, rw = m.rotate_to_walk(np.array([3.0]), np.array([1.0]))
    assert fw[0] == pytest.approx(1.0)  # with the walking axis 90 deg right, a point 1 m right of the pose is 1 m ahead
    assert rw[0] == pytest.approx(-3.0)


def test_blocked_ahead_reports_the_clock_in_the_walking_frame() -> None:
    from engine.worldmap import blocked  # noqa: F401  (the mixin of StaticMap)

    m = _static_map()
    names = ["building", "flat sidewalk", "flat road", "barrier"]
    m.classes = np.full((120, 120), 2, dtype=np.int64)
    m.classes[m.ob.fwd > -1] = 1
    m.conf = np.full((120, 120), 255, dtype=np.int64)
    m._names, m.min_conf = names, 178
    # a wall 2 m ahead of the WALKER (30 deg right of the pose axis)
    ang = math.radians(30.0)
    wf = m.ob.fwd * math.cos(ang) + m.ob.right * math.sin(ang)
    wr = m.ob.right * math.cos(ang) - m.ob.fwd * math.sin(ang)
    m.classes[(wf > 1.5) & (wf < 2.5) & (np.abs(wr) < 2.5)] = 0
    bcfg = {
        "solidClasses": ["building"],
        "walkableClasses": ["flat sidewalk"],
        "wallClasses": ["building"],
        "aheadM": 3.0,
        "widthFrac": 0.7,
        "obstacle": {"classes": [], "aheadM": 6.5, "widthFrac": 0.5},
        "minAheadM": 0.4,
    }
    m.obs_hist, m.obs_widths, m.obs_min_w, m.obs_min_w_frames, m.obs_recent_s = [], [], 0.0, 0, 3.0
    m.recent_obstacle_points = lambda: (np.zeros(0), np.zeros(0))
    pose_frame = m.blocked_ahead(bcfg)
    assert pose_frame is None or pose_frame["blockClock"] != "12"  # in the pose frame the wall is off to the right
    m.set_walk_yaw(30.0)
    walk = m.blocked_ahead(bcfg)
    assert walk is not None
    assert walk["kind"] == "wall"
    assert walk["blockClock"] == "12"  # relative to the walking axis it is dead ahead


def test_frame_geo_keeps_a_copy_of_the_yaw() -> None:
    geo = _geo(12.5)
    assert geo.walk_yaw_deg == 12.5
    assert dataclasses.replace(geo).walk_yaw_deg == 12.5
