"""v26.4.9: the fixture replay can sub-sample frames (``--stride``) and run the keyframe arms of ``course_fixtures``."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
import engine.core.paths  # noqa: E402,F401

sys.path.insert(0, str(ROOT / "tools"))
import collision_score as cs  # noqa: E402

NAME = "chest0004_review9"


def _window() -> tuple[dict, object]:
    meta = json.loads((cs.FIXTURES / f"{NAME}.json").read_text())
    return meta, np.load(cs.FIXTURES / f"{NAME}.npz")


def test_stride_keeps_every_nth_frame_at_its_own_time() -> None:
    meta, npz = _window()
    t = npz["w0_t"]
    doc, _ev, _ms = cs.replay_window(meta, npz, 0, {}, stride=3)
    assert [fr["t"] for fr in doc["frames"]] == [round(float(x), 4) for x in t[::3]]


def test_stride_one_is_the_whole_window() -> None:
    meta, npz = _window()
    doc, _ev, _ms = cs.replay_window(meta, npz, 0, {})
    assert len(doc["frames"]) == len(npz["w0_t"])


def test_keyframe_arm_runs_on_the_fixture() -> None:
    meta, npz = _window()
    doc, _ev, _ms = cs.replay_window(meta, npz, 0, {"perception.keyframeEvery": 3})
    assert [fr["keyframe"] for fr in doc["frames"]][:6] == [True, False, False, True, False, False]
    assert len(doc["frames"]) == len(npz["w0_t"])
