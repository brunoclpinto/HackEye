"""v26.6.10: ``engine.egosignals.arwalk.ARTravelYaw`` (the causal ARKit travel direction, ``ego.walkingFrame`` "arkit")."""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pytest

from engine.egosignals.arwalk import ARTravelYaw
from tests.test_arkit_truth import HZ, SPEED, _pose, _walk


def _run(a: ARTravelYaw, ts: Any, lead: float = 0.1) -> list[float | None]:
    return [a.update(float(t), float(t) + lead) for t in ts]


def _sens(seconds: float = 40.0, cam_yaw: float = 0.0, tracking: int = 0) -> dict[str, Any]:
    return _walk(seconds, cam_yaw=cam_yaw, tracking=tracking)  # walks along -z (bearing 0)


def test_sign_plus_when_the_walking_axis_is_right_of_the_camera_axis() -> None:
    for cam_yaw, want in ((-10.0, 10.0), (10.0, -10.0), (0.0, 0.0)):
        a = ARTravelYaw()
        a.set_source(_sens(cam_yaw=cam_yaw))
        v = _run(a, np.arange(0.0, 30.0, 0.2))
        assert v[-1] == pytest.approx(want, abs=0.05)


def test_matches_the_truth_tool_on_a_straight_walk() -> None:
    from tests.test_arkit_truth import tr

    s = _sens(cam_yaw=-7.0)
    out = tr.build(s, fps=6.0)
    a = ARTravelYaw()
    a.set_source(s)
    v = _run(a, np.arange(0.0, 40.0, 1.0 / 6.0))
    assert v[-1] == pytest.approx(float(np.nanmedian(out["psi_w"])), abs=0.05)


def test_needs_min_obs_and_min_travel() -> None:
    a = ARTravelYaw()
    a.set_source(_sens())
    v = _run(a, np.arange(0.0, 30.0, 0.2))
    first = next(i for i, x in enumerate(v) if x is not None)
    assert 0.2 * first >= 1.5 + 9 * 0.2 - 0.01  # a >= 1.5 s chord first, then minObs observations
    s = _sens()
    s["arpose"][:, 2, 3] = 0.0  # standing: no travel, never an estimate
    a = ARTravelYaw()
    a.set_source(s)
    assert all(x is None for x in _run(a, np.arange(0.0, 30.0, 0.2)))
    assert a.n_obs == 0


def test_limited_tracking_gives_nothing_and_a_gap_is_held_then_dropped() -> None:
    a = ARTravelYaw()
    a.set_source(_sens(tracking=1))
    assert all(x is None for x in _run(a, np.arange(0.0, 30.0, 0.2)))
    s = _sens(40.0, cam_yaw=-10.0)
    s["arpose_tracking"][(s["arpose_t"] > 20.0) & (s["arpose_t"] < 40.0)] = 1  # lost from 20 s
    a = ARTravelYaw()
    a.set_source(s)
    v = _run(a, np.arange(0.0, 39.9, 0.2))
    t = np.arange(0.0, 39.9, 0.2)
    assert v[int(25.0 / 0.2)] == pytest.approx(10.0, abs=0.05)  # held (holdS 10) over the loss
    assert v[int(35.0 / 0.2)] is None


def test_a_chord_never_crosses_a_segment_and_a_turn_is_rejected() -> None:
    s = _sens(30.0)
    k = s["arpose_t"] > 15.0
    s["arpose"][k, 2, 3] += 100.0  # a relocalisation jump: the origin moves; the lost frames start a new segment
    s["arpose_tracking"][(s["arpose_t"] > 15.0) & (s["arpose_t"] < 15.5)] = 2
    a = ARTravelYaw()
    a.set_source(s)
    v = [x for x in _run(a, np.arange(0.0, 30.0, 0.2)) if x is not None]
    assert max(abs(x) for x in v) < 0.05  # the 100 m jump never became a bearing
    # a sharp turn: the yaw changes 40 deg within the chord -> no observation
    s = _sens(30.0)
    n = len(s["arpose"])
    for i in range(n):
        yaw = 0.0 if s["arpose_t"][i] < 15.0 else 20.0 * (s["arpose_t"][i] - 15.0)
        s["arpose"][i] = _pose(min(yaw, 90.0), 0.0, 1.3, -SPEED * s["arpose_t"][i])
    a = ARTravelYaw({"minObs": 1})
    a.set_source(s)
    _run(a, np.arange(14.0, 18.0, 0.2))
    assert a.n_obs > 0 and a.n_obs < 20  # the turning stretch contributes none


def test_causal_a_later_pose_is_not_read() -> None:
    s = _sens(60.0, cam_yaw=-10.0)
    s2 = {k: v.copy() for k, v in s.items()}
    k = s2["arpose_t"] > 30.0
    s2["arpose"][k] = np.stack(
        [_pose(10.0, 0.0, 1.3, -SPEED * t) for t in s2["arpose_t"][k]]
    )  # the camera swings after 30 s
    ts = np.arange(0.0, 30.0, 0.2)
    a, b = ARTravelYaw(), ARTravelYaw()
    a.set_source(s)
    b.set_source(s2)
    assert _run(a, ts) == _run(b, ts)


def test_clamp_and_no_source() -> None:
    a = ARTravelYaw()
    a.set_source(_sens(cam_yaw=-40.0))
    assert _run(a, np.arange(0.0, 30.0, 0.2))[-1] == pytest.approx(25.0)  # clamped
    b = ARTravelYaw()
    b.set_source(None)
    assert not b.available and b.update(1.0, 1.1) is None
    assert math.isfinite(HZ)
