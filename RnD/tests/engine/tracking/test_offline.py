"""engine.tracking.offline on synthetic scenes (v26.4.6, S1): the labels recover known objects."""

from __future__ import annotations

from typing import Any

import numpy as np

from engine.tracking import offline as off

FPS = 6.0
RNG = np.random.default_rng(3)


def ref_track(duration_s: float = 40.0, v: float = 1.2) -> tuple[Any, Any, Any]:
    """The user walks along +x of the reference frame (heading 0) at ``v`` m/s; keyframes every 0.5 s."""
    t = np.arange(0.0, duration_s + 1e-9, 0.5)
    xy = np.stack([v * t, np.zeros_like(t)], axis=1)
    return t, xy, np.zeros_like(t)


def make_obs(
    objects: list[dict[str, Any]], duration_s: float = 40.0, noise: float = 0.05, v: float = 1.2
) -> dict[str, Any]:
    """obs-v1 arrays: one entry per visible (object, frame). An object dict: ``track`` (id or list of (id, t0, t1)),
    ``cls``, ``group``, ``pos(t)`` -> world (x, y)."""
    frame_t = np.arange(0.0, duration_s, 1.0 / FPS)
    rows: dict[str, list[Any]] = {k: [] for k in ("f", "tr", "cls", "lab", "grp", "mov", "fwd", "lat")}
    for ob in objects:
        for tid, t0, t1 in ob["tracks"]:
            for f, t in enumerate(frame_t):
                if not (t0 <= t < t1):
                    continue
                x, y = ob["pos"](t)
                fwd = x - v * t + RNG.normal(0, noise)
                right = -y + RNG.normal(0, noise)  # heading 0: right = -dy
                if np.hypot(fwd, right) > 25 or fwd < 0.5:
                    continue
                rows["f"].append(f)
                rows["tr"].append(tid)
                rows["cls"].append(ob["cls"])
                rows["lab"].append(ob.get("label", ob["cls"]))
                rows["grp"].append(ob["group"])
                rows["mov"].append(ob.get("moving", -1))
                rows["fwd"].append(fwd)
                rows["lat"].append(right)
    order = np.argsort(rows["f"], kind="stable")
    n = len(order)

    def a(k: str, dt: Any) -> Any:
        return np.array(rows[k], dtype=dt)[order] if n else np.zeros(0, dtype=dt)

    return {
        "t": frame_t,
        "hFrame": a("f", np.int32),
        "hTrack": a("tr", np.int32),
        "hClass": a("cls", "U40"),
        "hLabel": a("lab", "U40"),
        "hGroup": a("grp", "U40"),
        "hMoving": a("mov", np.int8),
        "hSource": np.array(["image"] * n, dtype="U40"),
        "hDistance": a("fwd", np.float32),
        "hLateral": a("lat", np.float32),
        "hFlags": np.zeros(n, dtype=np.uint8),
    }


def build(objects: list[dict[str, Any]], **kw: Any) -> dict[str, Any]:
    obs = make_obs(objects, **kw)
    t, xy, h = ref_track(kw.get("duration_s", 40.0), kw.get("v", 1.2))
    return off.build_tracks_ref(obs, t, xy, h)


def pole(tracks: list[tuple[int, float, float]], x: float = 20.0, y: float = 2.0) -> dict[str, Any]:
    return {"tracks": tracks, "cls": "pole", "group": "static", "moving": 0, "pos": lambda t: (x, y)}


def walker(tracks: list[tuple[int, float, float]], x0: float = 8.0, y0: float = -3.0, v: float = 0.8) -> dict[str, Any]:
    return {"tracks": tracks, "cls": "person", "group": "moving", "pos": lambda t: (x0 + 1.0 * t, y0 + v * t)}


def test_geometry_roundtrip() -> None:
    xy = np.array([[1.0, 2.0], [3.0, -1.0]])
    h = np.array([30.0, -120.0])
    fwd, right = np.array([4.0, 2.5]), np.array([-1.0, 3.0])
    w = off.place(fwd, right, xy, h)
    f2, r2 = off.ego_of(w, xy, h)
    assert np.allclose(f2, fwd) and np.allclose(r2, right)
    # heading 0: forward = +x, right = -y
    assert np.allclose(off.place(np.array([2.0]), np.array([1.0]), np.zeros((1, 2)), np.zeros(1)), [[2.0, -1.0]])


def test_interp_pose_unwraps_heading() -> None:
    t = np.array([0.0, 1.0])
    xy = np.array([[0.0, 0.0], [2.0, 0.0]])
    _, h = off.interp_pose(t, xy, np.array([179.0, -179.0]), np.array([0.5]))
    assert abs(abs(h[0]) - 180.0) < 1e-6


def test_synthetic_scene_is_recovered() -> None:
    objs = [
        pole([(1, 0.0, 10.0)], x=20.0, y=2.0),
        pole([(2, 0.0, 10.0)], x=14.0, y=-3.0),  # second pole, same family, 6 m away: stays apart
        walker([(10, 2.0, 12.0)]),
    ]
    lab = build(objs)
    assert len(lab["objClass"]) == 3
    by_cls = {str(c): i for i, c in enumerate(lab["objClass"])}
    person = by_cls["person"]
    assert not lab["objStatic"][person]
    sel = lab["sObj"] == person
    t = lab["frameT"][lab["sFrame"][sel]]
    truth_x = 8.0 + 1.0 * t
    truth_y = -3.0 + 0.8 * t
    err = np.hypot(lab["sX"][sel] - truth_x, lab["sY"][sel] - truth_y)
    assert np.median(err) < 0.1
    assert abs(float(np.median(lab["sVy"][sel])) - 0.8) < 0.15
    assert abs(float(np.median(lab["sVx"][sel])) - 1.0) < 0.15
    for k in (0, 1):
        i = [j for j in range(3) if lab["objClass"][j] == "pole"][k]
        s = lab["sObj"] == i
        assert lab["objStatic"][i]
        assert np.allclose(np.median(lab["sVx"][s]), 0.0) and np.allclose(np.median(lab["sVy"][s]), 0.0)
        assert np.hypot(np.median(lab["sX"][s]) - np.array([20.0, 14.0]), 0).min() < 0.1
    # segments map to objects
    assert sorted(lab["segTrack"].tolist()) == [1, 2, 10]
    assert len(set(lab["segObj"].tolist())) == 3


def test_static_segments_link_across_a_gap_and_far_ones_do_not() -> None:
    # the same pole seen as two image tracks (it leaves the view in between), a different pole 4 m away
    lab = build([pole([(1, 0.0, 4.0), (2, 8.0, 14.0)], x=20.0), pole([(3, 0.0, 14.0)], x=14.0, y=-2.0)])
    assert len(lab["objClass"]) == 2
    seg_obj = dict(zip(lab["segTrack"].tolist(), lab["segObj"].tolist(), strict=True))
    assert seg_obj[1] == seg_obj[2] != seg_obj[3]


def test_mover_segments_link_over_a_gap_within_limit() -> None:
    lab = build([walker([(1, 1.0, 6.0), (2, 8.0, 14.0)])])  # 2 s gap, bridge lands on the path
    assert len(lab["objClass"]) == 1 and lab["segObj"].tolist() == [0, 0]
    # a gap longer than link_gap_s is not bridged
    lab = build([walker([(1, 1.0, 5.0), (2, 9.5, 14.0)])])
    assert len(lab["objClass"]) == 2
    # a segment that starts elsewhere is a different object
    objs = [walker([(1, 1.0, 6.0)]), walker([(2, 8.0, 14.0)], x0=9.0, y0=-14.0)]
    assert len(build(objs)["objClass"]) == 2


def test_class_family_must_match_to_link() -> None:
    a = walker([(1, 1.0, 6.0)])
    b = walker([(2, 7.0, 13.0)])
    b["cls"] = b["label"] = "vehicle"
    assert len(build([a, b])["objClass"]) == 2


def test_extended_and_skipped_classes_are_excluded() -> None:
    curb = {"tracks": [(1, 0.0, 10.0)], "cls": "curb", "group": "feature", "moving": 0, "pos": lambda t: (10.0, 1.0)}
    bld = {"tracks": [(2, 0.0, 10.0)], "cls": "building", "group": "static", "moving": 0, "pos": lambda t: (12.0, 5.0)}
    lab = build([curb, bld, pole([(3, 0.0, 10.0)])])
    assert lab["objClass"].tolist() == ["pole"]


def test_rts_recovers_a_straight_line_and_fills_gaps() -> None:
    t = np.arange(0.0, 20.0, 1.0 / 6.0).astype(np.float64)
    truth = np.stack([1.5 * t + 3.0, -0.5 * t], axis=1)
    z = truth + RNG.normal(0, 0.3, truth.shape)
    z[60:90] = np.nan  # a 5 s gap
    var = np.full(len(t), 0.09)
    pos, vel, sig = off.rts_smooth(t, z, var, static=False, accel=0.3)
    ok = ~np.isnan(z[:, 0])
    assert np.hypot(*(pos - truth).T)[ok].mean() < np.hypot(*(z - truth).T)[ok].mean()
    assert np.hypot(*(pos - truth).T)[60:90].max() < 0.8  # the gap is bridged by the line
    assert np.allclose(vel[10:50].mean(axis=0), [1.5, -0.5], atol=0.15)
    assert sig[75] > sig[30]  # more uncertain inside the gap


def test_rts_static_averages_and_has_zero_velocity() -> None:
    t = np.arange(0.0, 10.0, 0.2).astype(np.float64)
    z = np.array([[5.0, 1.0]]) + RNG.normal(0, 0.3, (len(t), 2))
    pos, vel, _ = off.rts_smooth(t, z, np.full(len(t), 0.09), static=True, walk=0.01)
    assert np.allclose(vel, 0.0)
    assert np.hypot(*(pos.mean(axis=0) - [5.0, 1.0])) < 0.15
    assert np.ptp(pos[:, 0]) < 0.3


def test_label_arrays_are_consistent() -> None:
    lab = build([walker([(1, 1.0, 12.0)]), pole([(2, 0.0, 12.0)])])
    n = len(lab["sObj"])
    for k in ("sFrame", "sX", "sY", "sVx", "sVy", "sSigma", "sObserved", "sFwd", "sRight", "sVFwd", "sVRight"):
        assert len(lab[k]) == n
    assert str(lab["format"]) == off.LABEL_FORMAT
    # ego position agrees with world position and the reference pose
    fwd, right = off.ego_of(
        np.stack([lab["sX"], lab["sY"]], axis=1).astype(float),
        lab["refPose"][lab["sFrame"], :2],
        lab["refPose"][lab["sFrame"], 2],
    )
    assert np.allclose(fwd, lab["sFwd"], atol=1e-3) and np.allclose(right, lab["sRight"], atol=1e-3)
    # states of one object are consecutive frames
    for i in range(len(lab["objClass"])):
        fr = lab["sFrame"][lab["sObj"] == i]
        assert np.all(np.diff(fr) == 1)


def test_empty_input_gives_empty_labels() -> None:
    lab = build([], duration_s=5.0)
    assert len(lab["objClass"]) == 0 and len(lab["sObj"]) == 0 and len(lab["segTrack"]) == 0
