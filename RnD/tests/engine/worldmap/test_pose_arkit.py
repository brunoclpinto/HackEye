"""v26.6.8: the ARKit position in the world map's pose (``worldmap.poseFrom`` "arkit", ``alignWithArkit``)."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any

import numpy as np
import pytest

import collision
import worldmap
from engine.worldmap.pose import PoseTracker, integrate_pose
from tests.engine.worldmap.test_map import FPS, N_FRAMES, NAMES, _scene

if TYPE_CHECKING:
    from numpy.typing import NDArray

CC: dict[str, Any] = collision.load_config()


def _egos(
    n: int, heading: float, v: float = 1.0, ar_v: float = 1.5, skip: tuple[int, ...] = ()
) -> list[dict[str, Any]]:
    """Straight walk at ``heading``; the legacy speed ``v`` is wrong, the ARKit position moves at ``ar_v``."""
    out = []
    for i in range(n):
        e: dict[str, Any] = {"speedMps": v, "headingDeg": heading, "stationary": False}
        if i not in skip:
            e.update(poseX=0.0, poseY=ar_v * i / 5.0)
        out.append(e)
    return out


def _run(wm_cfg: dict[str, Any] | None, egos: list[dict[str, Any]]) -> NDArray[Any]:
    return integrate_pose(np.arange(len(egos)) / 5.0, egos, CC, wm_cfg)


def test_default_ignores_the_arkit_keys() -> None:
    egos = _egos(30, 20.0)
    plain = [{k: v for k, v in e.items() if not k.startswith("pose")} for e in egos]
    assert np.array_equal(_run(None, egos), _run(None, plain))
    assert np.array_equal(_run({"poseFrom": "speed"}, egos), _run(None, plain))


def test_arkit_places_the_pose_along_the_heading() -> None:
    p = _run({"poseFrom": "arkit"}, _egos(30, 90.0))
    # heading 90 = east; the start frame's forward is the run's heading there
    assert p[-1, 0] == pytest.approx(1.5 * 29 / 5.0, abs=1e-9)
    assert p[-1, 1] == pytest.approx(0.0, abs=1e-9)
    legacy = _run(None, _egos(30, 90.0))
    assert legacy[-1, 0] == pytest.approx(1.0 * 29 / 5.0, abs=1e-6)  # the legacy speed is slower


def test_arkit_anchor_is_the_current_pose_and_rotation_is_the_first_heading() -> None:
    egos = _egos(10, 0.0)
    for e in egos:
        e["headingDeg"] = 30.0  # the run's heading at the first ARKit pose is 30 deg
    p = _run({"poseFrom": "arkit"}, egos)
    d = 1.5 * 9 / 5.0
    assert p[-1, 0] == pytest.approx(d * math.sin(math.radians(30)), abs=1e-9)
    assert p[-1, 1] == pytest.approx(d * math.cos(math.radians(30)), abs=1e-9)


def test_pose_frame_deg_rotates_the_start_frame() -> None:
    egos = _egos(10, 30.0)  # the run's heading is 30 here, but the start frame's forward was 10 (the user turned)
    for e in egos:
        e["poseFrameDeg"] = 10.0
    p = _run({"poseFrom": "arkit"}, egos)
    d = 1.5 * 9 / 5.0
    assert p[-1, 0] == pytest.approx(d * math.sin(math.radians(10)), abs=1e-9)
    assert p[-1, 1] == pytest.approx(d * math.cos(math.radians(10)), abs=1e-9)


def test_late_first_pose_anchors_at_the_dead_reckoned_pose() -> None:
    egos = _egos(20, 0.0, skip=tuple(range(5)))
    for i in range(5, 20):
        egos[i]["poseY"] = 1.5 * (i - 5) / 5.0
    p = _run({"poseFrom": "arkit"}, egos)
    assert p[4, 1] == pytest.approx(4 * 1.0 / 5.0, abs=1e-9)  # dead-reckoned 4 steps of 0.2 s at 1 m/s
    assert p[5, 1] == pytest.approx(p[4, 1] + 0.2, abs=1e-9)  # anchor = the dead-reckoned pose at that frame
    assert p[19, 1] - p[5, 1] == pytest.approx(1.5 * 14 / 5.0, abs=1e-9)


def test_a_gap_dead_reckons_then_returns_to_the_arkit_track() -> None:
    p = _run({"poseFrom": "arkit"}, _egos(30, 0.0, skip=(10, 11, 12)))
    assert p[12, 1] == pytest.approx(1.5 * 9 / 5.0 + 3 * 0.2, abs=1e-9)  # three legacy steps
    assert p[13, 1] == pytest.approx(1.5 * 13 / 5.0, abs=1e-9)  # back on the ARKit path
    assert p[29, 1] == pytest.approx(1.5 * 29 / 5.0, abs=1e-9)


def test_tracker_ar_used_flag() -> None:
    t = PoseTracker(CC, {"poseFrom": "arkit"})
    t.advance(0.0, {"headingDeg": 0.0, "speedMps": 1.0})
    assert not t.ar_used
    t.advance(0.2, {"headingDeg": 0.0, "speedMps": 1.0, "poseX": 0.0, "poseY": 0.1})
    assert t.ar_used
    t2 = PoseTracker(CC)
    t2.advance(0.2, {"headingDeg": 0.0, "speedMps": 1.0, "poseX": 0.0, "poseY": 0.1})
    assert t2.ar_used  # the ARKit pose is there (alignWithArkit reads it) but poseFrom "speed" does not place with it
    assert (t2.wm.x, t2.wm.y) == (0.0, 0.0)


def _build(over: dict[str, Any], ar: bool, err_deg: float = 0.0) -> dict[str, Any]:
    grids, times, doc = _scene()
    for i, fr in enumerate(doc["frames"]):
        fr["ego"]["headingDeg"] = err_deg * i  # an injected heading error that grows
        if ar:
            fr["ego"].update(poseX=0.0, poseY=1.2 * float(times[i]))
    cfg = {**worldmap.load_config(), "poseAlign": True, "alignMinCells": 1, **over}
    out: dict[str, Any] = worldmap.build(grids, times, NAMES, doc, collision.load_config(), cfg, None)
    return out


def test_align_off_with_arkit_applies_no_correction_and_small_is_bounded() -> None:
    off = _build({"poseFrom": "arkit", "alignWithArkit": "off"}, True, err_deg=3.0)
    assert float(np.abs(off["alignDeg"]).max()) == 0.0 and float(np.abs(off["alignM"]).max()) == 0.0
    over = {"poseFrom": "arkit", "alignWithArkit": "small", "alignArkitDeg": 0.5, "alignArkitShiftM": 0.1}
    small = _build(over, True, 3.0)
    assert float(np.abs(small["alignDeg"]).max()) <= 0.5 * N_FRAMES + 1e-9  # one alignMoveDeg per frame at most
    assert float(small["alignM"].max()) <= 0.1 * N_FRAMES + 1e-9


def test_without_arkit_the_alignment_is_unchanged_by_the_keys() -> None:
    a = _build({"alignWithArkit": "off", "poseFrom": "arkit"}, False, 1.0)
    b = _build({}, False, 1.0)
    for k in ("alignDeg", "alignM"):
        assert np.array_equal(a[k], b[k])
    assert np.array_equal(a["classes"], b["classes"]) if "classes" in a else True
    assert FPS > 0
