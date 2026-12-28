"""Characterisation tests for engine.worldmap.fusion.Fusion (v26.3.0 p3-03).

The expected literals were printed by running the legacy ``worldmap.Fusion`` on today's code (hackeye-rnd image) through
the same scenario functions (``_scenario_none``, ``_scenario_time_align``, ``_gap_digest``, ``_recentre_digest``). The
scenario cfg sets every fusion key the conftest overrides explicitly, so the literals do not depend on it. The engine
module is imported inside each test.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pytest

import collision
import worldmap
from tests.phone_lens import PHONE_HFOV_DEG

NAMES = ["flat sidewalk", "building", "pole", "person", "nature sky", "flat road"]
SW, BLD, POLE, PERSON, SKY, ROAD = range(6)
GH, GW, HFOV, CAM_H, HORIZON = 135, 240, PHONE_HFOV_DEG, 1.3, 0.45
FPS = 6.0
N_FRAMES = 10
_Pose = tuple[float, float, float]
SETTINGS: dict[str, Any] = {
    "hfovDeg": HFOV,
    "cameraHeightM": CAM_H,
    "lateralOffsetM": 0.0,
    "distanceSource": "ground",
}

ATTRS_AFTER_INIT = sorted(
    [
        "tr",  # v26.5.13: the traffic layer (None = off)
        "last_traffic",  # v26.5.13
        "cfg",
        "cell",
        "n",
        "decay_mode",
        "lam",
        "conflict",
        "vote_cap",
        "confront",
        "floor",
        "full",
        "classes",
        "is_surface",
        "lut",
        "surf_layers",
        "obj_layers",
        "layer_pos",
        "votes",
        "count",
        "x0",
        "y0",
        "t_base",
    ]
)

FUSION_NONE = [
    [{0: 6213, 1: 178, 255: 33609}, 33609, 253698, 6213, 178, 11750, 4032.298583984375],
    [{0: 11482, 1: 216, 255: 28302}, 28302, 673353, 11499, 216, 23425, 8063.4189453125],
    [{0: 11673, 1: 250, 255: 28077}, 28077, 1011253, 11690, 250, 35023, 12040.7705078125],
    [{0: 11887, 1: 254, 255: 27859}, 27859, 1330633, 11904, 254, 46589, 16009.5849609375],
    [{0: 12063, 1: 240, 255: 27697}, 27697, 1600972, 12064, 256, 58056, 19959.787109375],
    [{0: 12320, 1: 243, 255: 27437}, 27437, 1834027, 12322, 260, 69480, 23881.056640625],
    [{0: 12419, 1: 249, 255: 27332}, 27332, 2029853, 12421, 266, 80881, 27803.109375],
    [{0: 12602, 1: 248, 255: 27150}, 27150, 2206690, 12604, 265, 92228, 31701.88671875],
    [{0: 12755, 1: 253, 255: 26992}, 26992, 2351357, 12757, 270, 103444, 35478.41015625],
    [{0: 12902, 1: 255, 255: 26843}, 26843, 2489360, 12904, 272, 114642, 39312.58984375],
]
FUSION_TIME = [
    [
        [{0: 6213, 1: 177, 5: 679, 255: 32931}, 32931, 289884, 6892, 177, 12477, 4495.2958984375],
        [{0: 11432, 1: 341, 5: 670, 255: 27557}, 27557, 728061, 12210, 341, 24892, 9055.4384765625],
        [{0: 11865, 1: 431, 5: 675, 255: 27029}, 27029, 1074620, 12737, 433, 37308, 13702.0791015625],
        [{0: 12301, 1: 443, 5: 673, 255: 26583}, 26583, 1403938, 13183, 458, 49631, 18383.943359375],
        [{0: 12597, 1: 411, 5: 673, 255: 26319}, 26319, 1678581, 13447, 472, 61770, 23080.951171875],
        [{0: 12851, 1: 411, 5: 669, 255: 26069}, 26069, 1900638, 13692, 490, 73917, 27862.078125],
        [{0: 13140, 1: 429, 5: 669, 255: 25762}, 25762, 2084381, 14004, 487, 85972, 32686.111328125],
        [{0: 13412, 1: 442, 5: 672, 255: 25474}, 25474, 2244468, 14288, 488, 97963, 37567.9921875],
        [{0: 13670, 1: 421, 5: 678, 255: 25231}, 25231, 2387065, 14537, 485, 109802, 42469.87890625],
        [{0: 13895, 1: 438, 5: 670, 255: 24997}, 24997, 2516492, 14767, 497, 121551, 47406.359375],
    ],
    [
        [0.0, 0.0, 0.0, 0.0, 0.0],
        [0.0, 0.0, 0.0017453070996747868, 0.19999238461283425, 1.0],
        [0.0, 0.0, 0.0069806967612494174, 0.3999238496079457, 2.0],
        [-0.5, 0.0, 0.015704574234316617, 0.5997334939243173, 2.5],
        [-1.0, 0.0017453237138986243, 0.026171765482905382, 0.799459400875232, 3.0],
        [-1.5, 0.005235838228537777, 0.03838147338987676, 0.9990863605596055, 3.5],
        [-2.0, 0.01047127772772308, 0.052332768138701816, 1.1985991706115704, 4.0],
        [-2.5, 0.017451243512466838, 0.06802458728427081, 1.397982637358196, 4.5],
        [-3.0, 0.026175204031350523, 0.08545573583380242, 1.597221576976545, 5.0],
        [-3.5, 0.03664249492100441, 0.10462488633784725, 1.7963008166499808, 5.5],
    ],
]
GAP = [[158, 3128121, [1], 31600.0], [1, 33122, [1], 134.0]]
RECENTRE = [114642, 39312.58984375, [-32.0, -32.0, 114642], -2.0, -52.0, 20558, 13651.703125]
SURFACE_NONE = [{0: 170, 255: 255}, "|u1", 425]
SURFACE_TIME = [{0: 178, 5: 24, 255: 223}, "|u1", 425]


def _scene(wx: np.ndarray[Any, Any], wy: np.ndarray[Any, Any]) -> np.ndarray[Any, Any]:
    out = np.full(wx.shape, SW, dtype=np.uint8)
    out[(wx > 0.4) & (wx < 1.6)] = ROAD
    out[(np.abs(wx - 2.5) <= 0.15) & (wy >= 0)] = BLD
    out[(np.abs(wy - 9.0) <= 0.15) & (wx >= -0.5) & (wx <= 2.5)] = BLD
    return out


def _render(x: float, y: float, heading_deg: float) -> np.ndarray[Any, Any]:
    f = collision.focal_px(GW, HFOV)
    th = math.radians(heading_deg)
    grid = np.full((GH, GW), SKY, dtype=np.uint8)
    rows, cols = np.mgrid[0:GH, 0:GW]
    yb = (rows + 1.0) / GH
    below = yb > HORIZON + 1e-9
    d = np.where(below, CAM_H * f / (np.maximum(yb - HORIZON, 1e-9) * GH), 1.0)
    lat = (((cols + 0.5) / GW) - 0.5) * GW * d / f
    wx = x + math.sin(th) * d + math.cos(th) * lat
    wy = y + math.cos(th) * d - math.sin(th) * lat
    cls = _scene(wx, wy)
    grid[below] = cls[below]
    for c in range(GW):
        col = grid[:, c]
        objs = np.flatnonzero(np.isin(col, (BLD, POLE)))
        if objs.size:
            lowest = objs.max()
            col[:lowest] = col[lowest]
    return grid


def _grids() -> tuple[np.ndarray[Any, Any], np.ndarray[Any, Any]]:
    times = np.arange(N_FRAMES) / FPS
    return np.stack([_render(0.0, 1.2 * float(t), 0.0) for t in times]), times


def _frame(i: int = 0, drift: float = 0.0) -> dict[str, Any]:
    ego = {"speedMps": 1.2, "headingDeg": drift * i, "stationary": False}
    return {"horizon": HORIZON, "scale": 1.0, "depthScale": None, "ego": ego}


def _cfg(**over: Any) -> dict[str, Any]:
    base = {
        **worldmap.load_config(),
        "decay": "time",
        "conflictFactor": 1.0,
        "voteCap": 0.0,
        "poseAlign": False,
        "gapCloseM": 0.5,
        "faceThicknessM": 0.3,
    }
    return {**base, **over}


def _digest(fu: Any, ob: Any, t: float, pose: _Pose) -> list[Any]:
    classes, conf, surf, objs = fu.snapshot(t, pose, ob, True)
    u, c = np.unique(classes, return_counts=True)
    return [
        {int(k): int(v) for k, v in zip(u, c, strict=True)},
        int((classes == worldmap.UNKNOWN).sum()),
        int(conf.astype(np.int64).sum()),
        int((surf != worldmap.UNKNOWN).sum()),
        int((objs != worldmap.UNKNOWN).sum()),
        int(fu.count.astype(np.int64).sum()),
        float(fu.votes.sum()),
    ]


def _scenario_none(cls: Any) -> tuple[list[list[Any]], Any, Any, _Pose, float]:
    cfg = _cfg(decay="none")
    kind = worldmap.class_kinds(cfg, NAMES)
    ob = worldmap.Observer(cfg, SETTINGS, kind, GH, GW, None, NAMES)
    grids, times = _grids()
    fu = cls(cfg, kind, np.array([SW, BLD]), (0.0, 0.0))
    out: list[list[Any]] = []
    pose = (0.0, 0.0, 0.0)
    t = 0.0
    for i in range(N_FRAMES):
        t = float(times[i])
        pose = (0.0, 1.2 * t, 0.0)
        obs, w = ob.observe(grids[i], _frame(), None)
        fu.update(t, pose, obs, w, ob)
        out.append(_digest(fu, ob, t, pose))
    return out, fu, ob, pose, t


def _scenario_time_align(cls: Any) -> tuple[list[list[Any]], list[list[float]], Any, Any, _Pose, float]:
    cfg = _cfg(decay="time", poseAlign=True)
    grids, times = _grids()
    frames = [_frame(i, 1.0) for i in range(N_FRAMES)]
    wm = worldmap.WorldMap(grids, times, NAMES, frames, SETTINGS, collision.load_config(), cfg)
    present = np.flatnonzero(np.bincount(np.asarray(wm.grids).ravel(), minlength=256))
    wm.fusion = cls(wm.cfg, wm.kind, present, (0.0, 0.0))
    out: list[list[Any]] = []
    offs: list[list[float]] = []
    for i in range(N_FRAMES):
        wm.step(i)
        pose = (float(wm.pose[i][0]), float(wm.pose[i][1]), float(wm.pose[i][2]))
        out.append(_digest(wm.fusion, wm.observer, float(wm.times[i]), pose))
        offs.append([float(wm.align_deg[i]), float(wm.align_m[i]), pose[0], pose[1], pose[2]])
    return out, offs, wm.fusion, wm.observer, pose, float(wm.times[-1])


def _surface_digest(fu: Any, pose: _Pose, t: float) -> list[Any]:
    fwd, right = np.meshgrid(np.linspace(0.0, 12.0, 25), np.linspace(-4.0, 4.0, 17))
    cls = fu.surface_at(pose, fwd.ravel(), right.ravel(), t, 1.0)
    u, c = np.unique(cls, return_counts=True)
    return [{int(k): int(v) for k, v in zip(u, c, strict=True)}, cls.dtype.str, cls.shape[0]]


def _gap_digest(cls: Any, fu: Any, ob: Any) -> list[Any]:
    classes = np.full((ob.size, ob.size), worldmap.UNKNOWN, np.uint8)
    conf = np.zeros((ob.size, ob.size), np.float64)
    classes[100:180, 60:140] = SW
    classes[90:98, 60:140] = BLD
    conf[100:180, 60:140] = 100.0
    conf[90:98, 60:140] = 200.0
    return [_gap_summary(cls.close_gaps(classes, conf, ob)), _gap_summary(_snap_gap(cls, fu, ob))]


def _snap_gap(cls: Any, fu: Any, ob: Any) -> Any:
    snap, snap_conf = fu.snapshot(0.0, (0.0, 0.0, 0.0), ob)
    return cls.close_gaps(snap, snap_conf, ob)


def _gap_summary(res: Any) -> list[Any]:
    if res is None:
        return [None]
    return [
        int(res[0].size),
        int(res[0].astype(np.int64).sum()),
        [int(x) for x in np.unique(res[1])],
        float(np.asarray(res[2]).sum()),
    ]


def _recentre_digest(fu: Any) -> list[Any]:
    cnt0 = int(fu.count.astype(np.int64).sum())
    v0 = float(fu.votes.sum())
    fu._recentre(0.0, 0.0)
    same = [fu.x0, fu.y0, int(fu.count.astype(np.int64).sum())]
    fu._recentre(30.0, -20.0)
    return [cnt0, v0, same, fu.x0, fu.y0, int(fu.count.astype(np.int64).sum()), float(fu.votes.sum())]


def _eq(actual: Any, expected: Any) -> None:
    if isinstance(expected, dict):
        assert actual == expected
    elif isinstance(expected, (list, tuple)):
        assert isinstance(actual, (list, tuple)) and len(actual) == len(expected)
        for a, e in zip(actual, expected, strict=True):
            _eq(a, e)
    elif isinstance(expected, float):
        assert actual == pytest.approx(expected, rel=1e-12, abs=1e-12)
    else:
        assert actual == expected


def test_fusion_is_the_facade_object() -> None:
    from engine.worldmap import fusion as fusion_mod

    assert worldmap.Fusion is fusion_mod.Fusion


def test_fusion_attribute_list() -> None:
    from engine.worldmap.fusion import Fusion

    cfg = _cfg()
    kind = worldmap.class_kinds(cfg, NAMES)
    fu = Fusion(cfg, kind, np.array([SW, BLD]), (0.0, 0.0))
    assert sorted(vars(fu)) == ATTRS_AFTER_INIT
    assert fu.votes.shape == (2, fu.n, fu.n) and fu.votes.dtype == np.float32 and fu.count.dtype == np.uint16


def test_ten_frame_sequence_decay_none() -> None:
    from engine.worldmap.fusion import Fusion

    out, _fu, _ob, _pose, _t = _scenario_none(Fusion)
    _eq(out, FUSION_NONE)


def test_ten_frame_sequence_decay_time_pose_align() -> None:
    from engine.worldmap.fusion import Fusion

    out, offs, _fu, _ob, _pose, _t = _scenario_time_align(Fusion)
    _eq(out, FUSION_TIME[0])
    _eq(offs, FUSION_TIME[1])


def test_close_gaps_and_surface_at_on_the_final_state() -> None:
    from engine.worldmap.fusion import Fusion

    _out, fu, ob, pose, t = _scenario_none(Fusion)
    _eq(_gap_digest(Fusion, fu, ob), GAP)
    _eq(_surface_digest(fu, pose, t), SURFACE_NONE)
    _out2, _offs, fu2, _ob2, pose2, t2 = _scenario_time_align(Fusion)
    _eq(_surface_digest(fu2, pose2, t2), SURFACE_TIME)


def test_recentre_moves_the_window() -> None:
    from engine.worldmap.fusion import Fusion

    _out, fu, _ob, _pose, _t = _scenario_none(Fusion)
    _eq(_recentre_digest(fu), RECENTRE)
