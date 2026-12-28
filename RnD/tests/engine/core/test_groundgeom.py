"""Characterisation tests for engine.core.groundgeom (v26.3.0 p1-08).

Every expected literal was produced by running the legacy functions (groundfuse.py / collision.py) in the
hackeye-rnd image on the pre-move code, not computed by hand. After the move the legacy names are the engine
objects, so the expected values are pinned literals instead of a legacy-vs-engine comparison.

The engine module is imported inside each test function: it does not exist yet.
"""

from __future__ import annotations

import dataclasses
import importlib
import json
import types
from typing import Any

import numpy as np
import numpy.typing as npt
import pytest

import collision
import groundfuse
from common_paths import find_common_dir

NAN = float("nan")
HORIZON = 0.45
ROWS = [20.5, 60.0, 67.5, 100.0, 134.0]
COLS = [0.5, 60.5, 120.0, 200.5, 239.5]
FWD = [0.5, 2.0, 5.0, 10.0, 30.0]
RIGHT = [-3.0, -0.5, 0.0, 1.0, 4.0]
REP = {"ref": 1.45}
GH, GW = 135, 240

GEOS: dict[str, tuple[int, int, float, float, float]] = {
    "rect": (135, 240, 90.0, 1.3, 0.0),
    "rect_roll": (135, 240, 90.0, 1.3, 0.05),
}
EXP: dict[str, dict[str, Any]] = {
    "rect": {
        "f": (152.78874536821954, 120.00000000000001),
        "pitch": 0.056190786201237096,
        "ray_dir": [
            [-0.9958333333333332, -0.4958333333333333, 0.0, 0.6708333333333333, 0.9958333333333332],
            [-0.3916666666666666, -0.06249999999999999, 0.0, 0.2708333333333333, 0.5541666666666666],
        ],
        "ray_dir_s": [-0.4958333333333333, 0.2708333333333333],
        "ground_z": [NAN, NAN, 23.147644735266773, 3.9808051455554323, 2.1330594124648563],
        "ground_z_s": 3.9808051455554323,
        "ground_z_h": [NAN, NAN, 30.269996961502702, 5.205668267264795, 2.7893853855309656],
        "ground_point": [
            [NAN, NAN, 23.111111111111114, 3.913972929936306, 2.0633063139931744],
            [NAN, NAN, 0.0, 2.6704567851434358, 2.1241716649129194],
        ],
        "ground_point_s": [5.11827229299363, -2.581143849185461],
        "ground_pixel": [
            [333.80316248636865, 136.236810370817, 91.59757299494888, 76.28575417261277, 65.9537689382131],
            [-509.1281682934682, 91.01243441236508, 120.0, 131.93171868886083, 135.98632583979634],
        ],
        "ground_pixel_s": [126.8579648697759, 158.82566325628306],
        "lateral_at": [-0.4879535378966482, -0.9897546690409601, 0.0, 6.822880058056235, 30.884968225613825],
        "lateral_at_s": -2.521499151890348,
        "ground_m": [[NAN, NAN, 33.564084866136824, 5.772167461055377, 3.0929361480740414], None],
        "ground_m_sig": [
            [NAN, NAN, 33.564084866136824, 5.772167461055377, 3.0929361480740414],
            [NAN, NAN, 3.0072350800918715, 0.08825757892735075, 0.025336330494115045],
        ],
        "ground_m_none": [[NAN, NAN, NAN, NAN, NAN], [NAN, NAN, NAN, NAN, NAN]],
    },
    "rect_roll": {
        "f": (152.78874536821954, 120.00000000000001),
        "pitch": 0.056190786201237096,
        "ray_dir": [
            [-0.975013626345638, -0.49208997269975335, 0.0, 0.6564589413374811, 0.9668920113391529],
            [-0.4409481080534123, -0.08720322937139671, 0.0, 0.3040225549093834, 0.6032450253675943],
        ],
        "ray_dir_s": [-0.5087496957899794, 0.245713524093592],
        "ground_z": [NAN, NAN, 23.147644735266773, 3.6140832783841996, 1.9743212098271805],
        "ground_z_s": 4.311961255145475,
        "ground_z_h": [NAN, NAN, 30.269996961502702, 4.726108902502414, 2.5818046590047743],
        "ground_point": [
            [NAN, NAN, 23.111111111111114, 3.5466713555064966, 1.904317180891514],
            [NAN, NAN, 0.0, 2.3724972828335846, 1.9089554055993523],
        ],
        "ground_point_s": [5.552007148184318, -2.8686963542944963],
        "ground_pixel": [
            [364.91365609335475, 137.5996817038222, 91.5674573035919, 75.67843687962248, 65.15671803924616],
            [-495.03231106968633, 94.48407000178304, 121.20437667972708, 132.35591184242284, 135.88906775128675],
        ],
        "ground_pixel_s": [124.84330847427181, 161.7438030610095],
        "lateral_at": [-0.47645966818225166, -0.9809241082215275, 0.0, 6.689363194450168, 30.073069099324098],
        "lateral_at_s": -2.5834768199394795,
        "ground_m": [[NAN, NAN, 33.564084866136824, 5.240420753657089, 2.862765754249412], None],
        "ground_m_sig": [
            [NAN, NAN, 33.564084866136824, 5.240420753657089, 2.862765754249412],
            [NAN, NAN, 3.003417069881932, 0.07265162568349051, 0.021678343866159244],
        ],
        "ground_m_none": [[NAN, NAN, NAN, NAN, NAN], [NAN, NAN, NAN, NAN, NAN]],
    },
}

FG: dict[str, dict[str, Any]] = {
    "rect_plain": {
        "lat": 0.0,
        "scalars": [135, 240, 120.00000000000001, 0.45, 1.3, 90.0, 0.0],
        "lens": None,
        "below": [75, [60, 134]],
        "lane": [2576, [92, 147], [111, 128]],
        "lane_region": [0, None, None],
        "region_dilated": [0, None, None],
        "floor_below": [0, None, None],
        "shapes": [[135], [135, 240], [135, 240]],
        "dtypes": ["bool", "bool"],
        "ground_dist": [
            3.974522292993632,
            3.974522292993632,
            3.974522292993632,
            3.974522292993632,
            2.632911392405064,
            2.632911392405064,
            2.632911392405064,
            2.632911392405064,
            None,
            None,
            None,
            None,
            None,
            None,
            None,
            None,
        ],
        "lateral_of": [
            -4.979166666666666,
            -2.4791666666666665,
            0.020833333333333256,
            4.979166666666666,
            -4.979166666666666,
            -2.4791666666666665,
            0.020833333333333256,
            4.979166666666666,
        ],
    },
}

BP = (9, 119)
BP2 = (9, 119)
BP3 = (5, 100)
BP4 = (7, 120)
BP5 = (7, 119)
EF = [
    (-2.8301270189221936, 5.098076211353316),
    (2.0, 1.0),
    (-4.801359313118294, -0.09720466209100342),
    (1.0, 6.123233995736766e-17),
]

FIELDS = ["gh", "gw", "f", "horizon", "camera_height_m", "hfov_deg", "below", "lane", "lane_region",
          "region_dilated", "floor_below", "lateral_offset_m", "lens", "cam", "walk_yaw_deg", "tilt"]  # fmt: skip
GEO_NAMES = list(GEOS)


def _gg() -> Any:
    return importlib.import_module("engine.core.groundgeom")


def _geo(name: str) -> Any:
    gh, gw, hfov, cam_h, roll = GEOS[name]
    geo = _gg().Geometry(gh, gw, hfov, cam_h)
    geo.roll = roll
    return geo


def _same(actual: Any, expected: Any) -> None:
    """Exact (bit for bit, nan == nan) comparison of a value / nested tuple against a pinned literal."""
    if expected is None:
        assert actual is None
    elif isinstance(actual, tuple):
        assert len(actual) == len(expected)
        for a, e in zip(actual, expected, strict=True):
            _same(a, e)
    else:
        np.testing.assert_array_equal(np.asarray(actual, dtype=np.float64), np.asarray(expected, dtype=np.float64))


def _config() -> dict[str, Any]:
    with open(find_common_dir() / "config" / "collision.json") as fh:
        cfg: dict[str, Any] = json.load(fh)
    return cfg


def _region() -> Any:
    mask: npt.NDArray[np.bool_] = np.zeros((GH, GW), dtype=bool)
    mask[70:135, 60:180] = True
    mask[100:135, 20:60] = True
    left = np.full(GH, np.nan)
    right = np.full(GH, np.nan)
    for r in range(GH):
        c = np.flatnonzero(mask[r])
        if len(c):
            left[r] = c[0] / GW
            right[r] = (c[-1] + 1) / GW
    return collision.Region("walk", "sidewalk", mask, left, right)


FG_CASES: dict[str, dict[str, Any]] = {
    "rect_plain": {
        "kw": {"mount": "chest", "hfov_deg": 90.0},
        "region": False, "k": 1.0,
    },
}  # fmt: skip


def _frame_geo(name: str) -> tuple[Any, Any]:
    """The FrameGeo of one case, built exactly like run_collision builds it (config + resolve_settings + grid size)."""
    gg = _gg()
    case = FG_CASES[name]
    cfg = _config()
    s = collision.resolve_settings(cfg, **case["kw"])
    f = collision.focal_px(GW, s.hfov_deg)
    lat = gg.walking_axis_offset_m(s)
    geo = gg.frame_geometry(
        GH, GW, s.horizon_default, s.camera_height_m * case["k"], f, s.hfov_deg, cfg["geometry"]["laneHalfWidthM"],
        _region() if case["region"] else None, cfg["roles"]["boundaryMarginPx"], lat,
    )  # fmt: skip
    return geo, s


def test_facade_identity() -> None:
    gg = _gg()

    for name in ("Geometry", "ray_dir", "ground_z", "ground_point", "ground_pixel", "lateral_at", "ground_m"):
        assert getattr(groundfuse, name) is getattr(gg, name)
    assert groundfuse._pitch is gg.pitch
    assert collision._FrameGeo is gg.FrameGeo
    assert collision._walking_axis_offset_m is gg.walking_axis_offset_m
    assert collision._frame_geometry is gg.frame_geometry
    assert collision._ground_dist is gg.ground_dist
    assert collision._lateral_of is gg.lateral_of
    assert collision._bottom_point is gg.bottom_point
    assert collision._ego_frame is gg.ego_frame


@pytest.mark.parametrize("name", GEO_NAMES)
def test_geometry_fields(name: str) -> None:
    geo = _geo(name)
    gh, gw, hfov, cam_h, roll = GEOS[name]

    got = (geo.gh, geo.gw, geo.hfov, geo.cam_h, geo.roll)
    assert got == (gh, gw, hfov, cam_h, roll)
    assert geo.f_pin == tuple(EXP[name]["f"])[1]
    assert _gg().Geometry(gh, gw, hfov, cam_h).roll == 0.0


@pytest.mark.parametrize("name", GEO_NAMES)
def test_pitch(name: str) -> None:
    assert _gg().pitch(_geo(name), HORIZON) == EXP[name]["pitch"]


@pytest.mark.parametrize("name", GEO_NAMES)
def test_ray_dir(name: str) -> None:
    gg = _gg()
    geo = _geo(name)

    _same(gg.ray_dir(geo, ROWS, COLS), EXP[name]["ray_dir"])
    _same(gg.ray_dir(geo, 100.0, 60.5), EXP[name]["ray_dir_s"])


@pytest.mark.parametrize("name", GEO_NAMES)
def test_ground_z(name: str) -> None:
    gg = _gg()
    geo = _geo(name)

    _same(gg.ground_z(geo, ROWS, COLS, HORIZON), EXP[name]["ground_z"])
    _same(gg.ground_z(geo, 100.0, 60.5, HORIZON), EXP[name]["ground_z_s"])
    _same(gg.ground_z(geo, ROWS, COLS, HORIZON, 1.7), EXP[name]["ground_z_h"])


@pytest.mark.parametrize("name", GEO_NAMES)
def test_ground_point(name: str) -> None:
    gg = _gg()
    geo = _geo(name)

    _same(gg.ground_point(geo, ROWS, COLS, HORIZON), EXP[name]["ground_point"])
    _same(gg.ground_point(geo, 100.0, 60.5, HORIZON, 1.7), EXP[name]["ground_point_s"])


@pytest.mark.parametrize("name", GEO_NAMES)
def test_ground_pixel(name: str) -> None:
    gg = _gg()
    geo = _geo(name)

    _same(gg.ground_pixel(geo, FWD, RIGHT, HORIZON), EXP[name]["ground_pixel"])
    _same(gg.ground_pixel(geo, 3.0, 1.0, HORIZON, 1.7), EXP[name]["ground_pixel_s"])


@pytest.mark.parametrize("name", GEO_NAMES)
def test_lateral_at(name: str) -> None:
    gg = _gg()
    geo = _geo(name)

    _same(gg.lateral_at(geo, ROWS, COLS, FWD, HORIZON), EXP[name]["lateral_at"])
    _same(gg.lateral_at(geo, 100.0, 60.5, 5.0, HORIZON), EXP[name]["lateral_at_s"])


@pytest.mark.parametrize("name", GEO_NAMES)
def test_ground_m(name: str) -> None:
    gg = _gg()
    geo = _geo(name)

    _same(gg.ground_m(geo, ROWS, COLS, HORIZON, REP), EXP[name]["ground_m"])
    _same(gg.ground_m(geo, ROWS, COLS, HORIZON, REP, 0.6), EXP[name]["ground_m_sig"])
    _same(gg.ground_m(geo, ROWS, COLS, HORIZON, None), EXP[name]["ground_m_none"])


def test_rays_above_the_horizon_are_nan() -> None:
    gg = _gg()
    z = gg.ground_z(_geo("rect"), ROWS, COLS, HORIZON)

    assert bool(np.isnan(z[0])) and not bool(np.isnan(z[-1]))


def test_frame_geo_field_order() -> None:
    assert [f.name for f in dataclasses.fields(_gg().FrameGeo)] == FIELDS


@pytest.mark.parametrize("name", list(FG_CASES))
def test_frame_geometry(name: str) -> None:
    gg = _gg()
    geo, s = _frame_geo(name)
    exp = FG[name]

    assert isinstance(geo, gg.FrameGeo)
    assert gg.walking_axis_offset_m(s) == exp["lat"]
    assert [geo.gh, geo.gw, geo.f, geo.horizon, geo.camera_height_m, geo.hfov_deg,
            geo.lateral_offset_m] == exp["scalars"]  # fmt: skip
    if exp["lens"] is None:
        assert geo.lens is None
    else:
        lens = geo.lens
        assert isinstance(lens, groundfuse.Geometry)
        assert [lens.gh, lens.gw, lens.hfov, lens.cam_h, lens.roll] == exp["lens"]

    def span(a: npt.NDArray[np.bool_]) -> list[int] | None:
        idx = np.flatnonzero(a)
        return None if not len(idx) else [int(idx[0]), int(idx[-1])]

    assert [int(geo.below.sum()), span(geo.below)] == exp["below"]
    for field in ("lane", "lane_region", "region_dilated", "floor_below"):
        arr = getattr(geo, field)
        assert [int(arr.sum()), span(arr[120]), span(arr[80])] == exp[field]
    assert [list(geo.below.shape), list(geo.lane.shape), list(geo.floor_below.shape)] == exp["shapes"]
    assert [str(geo.below.dtype), str(geo.lane.dtype)] == exp["dtypes"]


@pytest.mark.parametrize("name", list(FG_CASES))
def test_ground_dist_and_lateral_of(name: str) -> None:
    gg = _gg()
    geo, s = _frame_geo(name)
    exp = FG[name]
    ys = [100.0 / GH, 120.0 / GH, s.horizon_default, 0.3]
    cols = [0, 60, 120, 239]

    assert [gg.ground_dist(geo, y, c) for y in ys for c in cols] == exp["ground_dist"]
    assert [gg.lateral_of(geo, y * GH, c, 5.0) for y in ys[:2] for c in cols] == exp["lateral_of"]


def test_walking_axis_offset_m() -> None:
    gg = _gg()

    assert gg.walking_axis_offset_m(types.SimpleNamespace(lateral_offset_m=0.3)) == 0.3
    assert gg.walking_axis_offset_m(types.SimpleNamespace()) == 0.0
    assert gg.walking_axis_offset_m(types.SimpleNamespace(lateral_offset_m=-0.15), 12.0) == -0.15


def test_bottom_point() -> None:
    gg = _gg()
    rows = np.array([5, 9, 9, 9, 9, 3, 9])
    cols = np.array([100, 10, 119, 121, 200, 120, 80])

    assert gg.bottom_point(rows, cols, np.array([1, 1, 1, 1, 1, 1, 0], dtype=bool), 240) == BP
    assert gg.bottom_point(rows, cols, np.array([1, 1, 1, 0, 0, 1, 1], dtype=bool), 240) == BP2
    assert gg.bottom_point(rows, cols, np.array([1, 0, 0, 0, 0, 0, 0], dtype=bool), 240) == BP3
    # tie: columns 119 and 120 are both 0.5 from the centre; the first of them in array order wins
    sel = np.array([1, 1, 1], dtype=bool)
    assert gg.bottom_point(np.array([7, 7, 7]), np.array([120, 119, 50]), sel, 240) == BP4
    assert gg.bottom_point(np.array([7, 7, 7]), np.array([119, 120, 50]), sel, 240) == BP5


def test_ego_frame() -> None:
    gg = _gg()
    got = [
        gg.ego_frame((1.0, 2.0, 30.0), 4.0, -3.0),
        gg.ego_frame((0.0, 0.0, 0.0), 1.0, 2.0),
        gg.ego_frame((-2.5, 7.25, 217.5), 0.5, 11.0),
        gg.ego_frame((0.0, 0.0, 90.0), 1.0, 0.0),
    ]

    assert got == EF
