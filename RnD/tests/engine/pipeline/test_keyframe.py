# ruff: noqa: E501
"""Keyframe mode of the frame pipeline (v26.4.9): ``perception.keyframeEvery``.

Unit tests of the item propagation, of the world tracks' predict-only step and of the keyframe schedule, then short runs of the
fixture window: ``keyframeEvery`` 1 is the default pass, 2 / 3 are deterministic and count on keyframes.
"""

from __future__ import annotations

import copy
import math
from typing import Any

import numpy as np

from engine.core.types import Item
from engine.pipeline import keyframe
from engine.pipeline.stages import STAGES, finish, setup
from engine.pipeline.state import FrameState
from tests.engine.pipeline import test_run

N = 18  # frames of the fixture window (6 keyframes at keyframeEvery 3)


def _item(fwd: float = 10.0, right: float = 1.0, group: str = "static", **kw: Any) -> Item:
    bearing = math.degrees(math.atan2(right, fwd))
    return Item(
        group=group,
        class_name="pole",
        bbox=[0.45, 0.2, 0.55, 0.6],
        contact_y=0.6,
        distance_m=fwd,
        lateral_m=right,
        bearing=bearing,
        clock=12,
        pan=0.0,
        area_frac=0.01,
        clipped=False,
        touches=False,
        lane_hit=False,
        along_path=False,
        lane_cover=0.0,
        **kw,
    )


def _still(_it: Item) -> None:
    return None


def test_every_defaults_to_one_and_clamps() -> None:
    assert keyframe.every({}) == 1
    assert keyframe.every({"perception": {}}) == 1
    assert keyframe.every({"perception": {"keyframeEvery": 3}}) == 3
    assert keyframe.every({"perception": {"keyframeEvery": 0}}) == 1


def test_schedule_is_the_first_tick_and_every_nth() -> None:
    class S:
        kf_every = 3

    assert [i for i in range(10) if keyframe.is_keyframe(S(), i)] == [0, 3, 6, 9]  # type: ignore[arg-type]
    S.kf_every = 1
    assert all(keyframe.is_keyframe(S(), i) for i in range(5))  # type: ignore[arg-type]


def test_static_item_under_pure_ego_translation() -> None:
    out = keyframe.propagate_items([_item(10.0, 1.0)], (0.0, 0.0, 0.0), (0.0, 2.0, 0.0), 1.0, _still, 90.0)
    assert len(out) == 1
    assert math.isclose(out[0].distance_m, 8.0, abs_tol=1e-9)
    assert math.isclose(out[0].lateral_m, 1.0, abs_tol=1e-9)


def test_static_item_under_pure_ego_rotation() -> None:
    # turning right by 10 degrees: an item straight ahead moves to the left (negative right) by the same angle
    out = keyframe.propagate_items([_item(10.0, 0.0)], (0.0, 0.0, 0.0), (0.0, 0.0, 10.0), 1.0, _still, 90.0)
    it = out[0]
    assert math.isclose(it.distance_m, 10.0 * math.cos(math.radians(10.0)), abs_tol=1e-9)
    assert math.isclose(it.lateral_m, -10.0 * math.sin(math.radians(10.0)), abs_tol=1e-9)
    assert math.isclose(it.bearing, -10.0, abs_tol=1e-9)
    assert it.bbox[0] < 0.45  # the box follows the bearing (10 of 90 degrees of the view)
    assert math.isclose(it.bbox[0], 0.45 - 10.0 / 90.0, abs_tol=1e-9)


def test_mover_moves_by_its_own_velocity() -> None:
    mover = _item(10.0, 0.0, group="moving")
    out = keyframe.propagate_items([mover], (0.0, 0.0, 0.0), (0.0, 1.0, 0.0), 1.0, lambda _i: (0.0, -1.5), 90.0)
    assert math.isclose(out[0].distance_m, 10.0 - 1.0 - 1.5, abs_tol=1e-9)  # we walked 1 m, it walked 1.5 m towards us


def test_item_passed_or_out_of_view_is_dropped_and_the_source_is_kept() -> None:
    src = [_item(1.0, 0.0), _item(10.0, 0.0), _item(10.0, 9.0)]
    before = copy.deepcopy([(i.distance_m, i.lateral_m, i.bbox) for i in src])
    out = keyframe.propagate_items(src, (0.0, 0.0, 0.0), (0.0, 2.0, 0.0), 1.0, _still, 90.0)
    assert [round(i.distance_m, 6) for i in out] == [8.0, 8.0]  # the first is behind us
    assert [(i.distance_m, i.lateral_m, i.bbox) for i in src] == before  # copies: the keyframe's items are not touched
    out = keyframe.propagate_items(
        [_item(10.0, 9.0)], (0.0, 0.0, 0.0), (0.0, 0.0, 80.0), 1.0, _still, 90.0
    )  # turned away by 80 degrees: its box is out of the view
    assert out == []


def _tracks(**cfg: Any) -> Any:
    from engine.worldtracks import tracks as wt

    return wt.WorldTracks({"enabled": True, **cfg}, 0.6, 65.0)


def _meas(tid: int, fwd: float, right: float) -> dict[str, Any]:
    return {
        "tid": tid,
        "cls": "person",
        "family": "person",
        "group": "moving",
        "static": False,
        "fwd": fwd,
        "right": right,
        "depth": True,
    }


def test_world_tracks_predict_only_counts_no_miss() -> None:
    pose = (0.0, 0.0, 0.0)
    plain, kf = _tracks(), _tracks()
    for wt in (plain, kf):
        for k in range(6):
            wt.step(k * 0.1, pose, [_meas(1, 5.0, 0.0)])
    for k in range(6, 12):
        out = kf.step(k * 0.1, pose, [], predict_only=True)  # a tick without an image
        plain.step(k * 0.1, pose, [])  # the same tick counted as an unseen track
    (tr,) = kf.tracks.values()
    assert tr.state == "seen" and tr.miss == 0 and tr.miss_t0 is None
    assert out and out[0]["state"] == "seen"
    assert all(t.miss > 0 and t.state == "missing" for t in plain.tracks.values()) and plain.tracks


def _call(k: int | None, n: int = N) -> Any:
    saved = test_run.N_FRAMES
    test_run.N_FRAMES = n
    try:
        a = list(test_run._call_args(None))
    finally:
        test_run.N_FRAMES = saved
    if k is not None:
        a[3] = {**a[3], "perception": {**a[3].get("perception", {}), "keyframeEvery": k}}
    return a


def _state(k: int) -> Any:
    grids, times, names, config, settings, motion, depth, sounds, wcfg, sensors = _call(k)
    s = setup(grids, times, names, config, settings, motion, depth, None, sounds, wcfg, None, sensors)
    for i in range(s.n):
        f = FrameState()
        f.i = i
        f.t = float(s.times[i])
        f.dt = max(0.0, f.t - s.prev_t)
        s.prev_t = f.t
        f.grid = s.grids[i]
        f.keyframe = keyframe.is_keyframe(s, i)
        for st in STAGES:
            st.fn(s, f)
    return s, finish(s)


def test_keyframe_every_one_is_the_default_pass() -> None:
    from engine.pipeline import run

    base = _call(None)
    one = _call(1)
    assert "perception" not in base[3] or {k: v for k, v in base[3]["perception"].items() if k != "refFrameS"} == {
        "keyframeEvery": 1
    }
    docs = []
    for a in (base, one):
        grids, times, names, config, settings, motion, depth, sounds, wcfg, sensors = a
        docs.append(
            run.run_collision(
                grids,
                times,
                names,
                config,
                settings,
                motion,
                depth=depth,
                sounds=sounds,
                worldmap_config=wcfg,
                sensors=sensors,
            )
        )
    assert test_run._canon(docs[0][0]) == test_run._canon(docs[1][0])
    assert docs[0][1] == docs[1][1]
    assert all("keyframe" not in fr for fr in docs[0][0]["frames"])
    assert "keyframeEvery" not in docs[0][0]["settings"]


def test_keyframes_are_marked_and_the_values_are_held() -> None:
    _s, (doc, _ev) = _state(3)
    marks = [fr["keyframe"] for fr in doc["frames"]]
    assert marks == [i % 3 == 0 for i in range(N)]
    assert doc["settings"]["keyframeEvery"] == 3
    for fr in doc["frames"]:
        if not fr["keyframe"]:
            last = doc["frames"][fr["index"] - fr["index"] % 3]
            assert fr["region"] == last["region"]  # the walking region is held
            assert fr["lane"] == last["lane"]


def test_counters_count_keyframes_only() -> None:
    s, _out = _state(3)
    kf_times = {round(float(s.times[i]), 6) for i in range(N) if i % 3 == 0}
    seen = [round(h[0], 6) for tr in s.tracks.values() for h in tr.history]
    assert seen and set(seen) <= kf_times  # the closing-speed history holds keyframe times only
    for tr in s.tracks.values():
        assert tr.present_run <= N // 3  # 6 keyframes
        assert tr.role_run <= N // 3
    s1, _ = _state(1)
    assert max(tr.present_run for tr in s1.tracks.values()) > N // 3  # at the default it counts every tick


def test_keyframe_run_is_deterministic_and_keeps_the_frames() -> None:
    (_s1, (d1, e1)), (_s2, (d2, e2)) = _state(2), _state(2)
    assert test_run._canon(d1) == test_run._canon(d2)
    assert e1 == e2
    assert len(d1["frames"]) == N
    assert all(np.isfinite(h["distanceM"]) for fr in d1["frames"] for h in fr["hazards"])


def test_offline_map_skips_the_frames_without_an_image() -> None:
    import worldmap

    a = _call(3)
    grids, times, names, config, _settings, _motion, depth, _sounds, _wcfg, _sensors = a
    _s, (doc, _ev) = _state(3)
    wcfg = worldmap.load_config()
    dd = {"t": depth["t"], "depth": depth["depth"]}
    full = worldmap.build(grids, times, names, doc, config, wcfg, dd)
    kf = [bool(fr["keyframe"]) for fr in doc["frames"]]
    held = worldmap.build(grids, times, names, doc, config, wcfg, dd, keyframes=kf)
    assert held["classes"].shape == full["classes"].shape
    assert np.array_equal(held["pose"][0], full["pose"][0])  # the first keyframe is the same
    assert (held["ms"][[i for i, k in enumerate(kf) if not k]] == 0).all()  # nothing was observed there
    assert not np.array_equal(held["classes"], full["classes"])
