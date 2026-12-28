"""v26.6.11: the rules do not depend on the analysis frame rate (plan ``docs/plans/v26.6.11.md``).

Every converted rule gives the same timing at 3 and 10 fps on synthetic tracks: the confirmations count seconds (``*S`` keys), the per-frame
EMAs are scaled by the frame interval, the one-shot anchors freeze after the same time, the sector of a beep stream does not flicker."""

from __future__ import annotations

import math
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from engine.core.clock import ema_weight
from engine.core.config import load_config
from engine.core.types import Item
from engine.depthscale.anchors import InitialAnchor, PlaneAnchor, PlaneFit
from engine.motion.approach import RobustMover
from engine.sounds.tones import tone_events
from engine.tracking.hold import NearHold
from engine.worldmap.blocked import _wide_span

REF_S = 0.33


def _times(fps: float, seconds: float) -> list[float]:
    n = int(round(seconds * fps))
    return [k / fps for k in range(n + 1)]


def test_the_config_has_the_seconds_keys_and_no_frame_counts_left() -> None:
    cfg = load_config()
    assert cfg["roles"]["confirmS"] > 0 and "confirmFrames" not in cfg["roles"]
    assert cfg["blocked"]["confirmS"] > 0 and "confirmFrames" not in cfg["blocked"]
    assert cfg["blocked"]["obstacle"]["minWidthS"] > 0 and "minWidthFrames" not in cfg["blocked"]["obstacle"]
    assert cfg["motion"]["cut"]["confirmS"] > 0 and "confirmFrames" not in cfg["motion"]["cut"]
    assert cfg["motion"]["robust"]["confirmS"] > 0 and "confirmFrames" not in cfg["motion"]["robust"]
    assert cfg["roles"]["nearHold"]["goneS"] > 0 and "goneFrames" not in cfg["roles"]["nearHold"]
    assert cfg["source"]["imageNetS"] > 0 and "imageNetFrames" not in cfg["source"]
    assert "missDropFrames" not in cfg["worldTracks"] and cfg["worldTracks"]["missDropS"] > 0
    d = cfg["distance"]
    assert d["initialAnchorS"] > d["initialAnchorMinS"] > 0
    assert "initialAnchorFrames" not in d and "initialAnchorMinFrames" not in d
    assert cfg["perception"]["refFrameS"] == pytest.approx(REF_S)
    assert cfg["tones"]["streakS"] > 0 and cfg["tones"]["kindHoldS"] > 0


def test_the_reference_interval_confirms_like_the_two_frames_it_replaced() -> None:
    cfg = load_config()
    # two frames at the reference interval (or any slower one) confirm; the first frame never does
    assert 0.0 < cfg["roles"]["confirmS"] <= REF_S
    assert 0.0 < cfg["blocked"]["confirmS"] <= REF_S
    assert 0.0 < cfg["motion"]["cut"]["confirmS"] <= REF_S


# --- per-frame EMAs ---------------------------------------------------------------------------------------------


def test_ema_weight_is_the_tuned_weight_at_the_reference_interval_and_composes_in_time() -> None:
    assert ema_weight(0.5, REF_S, REF_S) == pytest.approx(0.5)
    assert ema_weight(0.3, 0.0, REF_S) == 0.3  # no time information: the tuned weight
    assert ema_weight(0.3, 0.1, 0.0) == 0.3
    assert ema_weight(0.3, 0.5, REF_S) == 0.3  # a frame slower than the reference keeps the tuned weight (no extrapolation upwards)
    # two steps of dt/2 smooth like one step of dt
    for a in (0.05, 0.3, 0.5):
        w1 = ema_weight(a, REF_S, REF_S)
        w2 = ema_weight(a, REF_S / 2, REF_S)
        assert (1 - w2) ** 2 == pytest.approx(1 - w1)


@pytest.mark.parametrize("alpha", [0.05, 0.3, 0.5])
def test_an_ema_step_response_is_the_same_in_time_at_3_and_10_fps(alpha: float) -> None:
    def settle(fps: float) -> float:
        x, t = 0.0, 0.0
        while t < 1.0 - 1e-9:
            x += ema_weight(alpha, 1.0 / fps, 1.0 / 3.0) * (1.0 - x)
            t += 1.0 / fps
        return x

    assert settle(3.0) == pytest.approx(settle(10.0), abs=1e-6)  # 1 s at 1/3 s steps vs 1/10 s steps (REF_S ~ 1/3)


# --- one-shot anchors -----------------------------------------------------------------------------------------


def _freeze_time_initial(fps: float) -> float:
    a = InitialAnchor({"anchorMinCells": 10, "initialAnchorS": 1.65, "initialAnchorMinS": 0.65})
    for t in _times(fps, 6.0):
        a.update(t, 1.0 / fps, 2.0, 50)
        if a.frozen is not None:
            return t
    return math.inf


def _freeze_time_plane(fps: float) -> float:
    a = PlaneAnchor({"initialAnchorS": 1.65, "initialAnchorMinS": 0.65}, 1.28)
    for t in _times(fps, 6.0):
        a.update(PlaneFit(2.0, 5.0, 500, 0.9), 1.0 / fps)
        if a.frozen:
            return t
    return math.inf


@pytest.mark.parametrize("freeze", [_freeze_time_initial, _freeze_time_plane])
def test_the_one_shot_anchors_freeze_after_the_same_seconds_at_any_rate(freeze: Any) -> None:
    t3, t10 = freeze(3.0), freeze(10.0)
    assert 1.65 <= t3 <= 1.65 + 1 / 3 + 1e-9
    assert 1.65 <= t10 <= 1.65 + 0.1 + 1e-9
    assert abs(t3 - t10) <= 1 / 3 + 1e-9


def test_the_anchor_is_usable_after_the_minimum_seconds_not_after_a_count() -> None:
    for fps in (3.0, 10.0):
        a = InitialAnchor({"anchorMinCells": 10})
        usable = None
        for t in _times(fps, 3.0):
            a.update(t, 1.0 / fps, 2.0, 50)
            if a.value is not None:
                usable = t
                break
        assert usable is not None and 0.65 <= usable <= 0.65 + 1 / fps + 1e-9


# --- blocked.obstacle.minWidthS ---------------------------------------------------------------------------------


@pytest.mark.parametrize("fps", [3.0, 10.0])
def test_a_wide_obstacle_is_said_after_the_same_span_at_any_rate(fps: float) -> None:
    widths: list[tuple[float, float]] = []
    seen_at = None
    for t in _times(fps, 2.0):
        widths.append((t, 1.0))
        if seen_at is None and _wide_span(widths, 0.8) >= 0.3 - 1e-9:
            seen_at = t
    assert seen_at is not None and 0.3 <= seen_at <= 0.3 + 1 / fps + 1e-9
    assert _wide_span([(0.0, 1.0)], 0.8) == 0.0  # one wide frame never counts
    assert _wide_span([(0.0, 1.0), (0.1, 0.1), (0.4, 1.0)], 0.8) == pytest.approx(0.4)


# --- motion.robust (approach / recede) ------------------------------------------------------------------------


def _mover_item(t: float, dist: float) -> Item:
    return Item(
        group="moving", class_name="person", bbox=[0.4, 0.3, 0.5, 0.9], contact_y=0.9, distance_m=dist, lateral_m=0.2,
        bearing=0.0, clock=12, pan=0.0, area_frac=0.01, clipped=False, touches=True, lane_hit=True,
        along_path=False, lane_cover=0.3, track_id=7,
    )  # fmt: skip


def _robust_established_at(fps: float) -> float:
    cfg = {"enabled": True, "windowS": 1.5, "minPoints": 3, "minSpanS": 1.0, "fitSpanS": 1.2, "confirmMovingS": 0.8,
           "confirmS": 0.6, "missResetS": 0.3, "holdS": 1.5, "agree": 0.5, "loomTol": 10.0}  # fmt: skip
    m = RobustMover(cfg)
    for t in _times(fps, 6.0):
        m.observe(_mover_item(t, 20.0 - 2.5 * t), t)  # closes at 2.5 m/s; we stand still-ish (u = 0.5)
        kind, *_ = m.verdict(7, t, 0.5)
        if kind == "approach":
            return t
    return math.inf


def test_an_approach_is_established_after_the_same_seconds_at_3_and_10_fps() -> None:
    t3, t10 = _robust_established_at(3.0), _robust_established_at(10.0)
    assert math.isfinite(t3) and math.isfinite(t10)
    assert abs(t3 - t10) <= 0.4  # the fit window (1.3 s) plus the confirmation (0.6 s) are seconds at both rates
    assert t10 >= 1.2 + 0.6 - 0.2  # and not earlier than those seconds


# --- roles.nearHold.goneS ---------------------------------------------------------------------------------------


def _held_item() -> Item:
    return Item(
        group="static", class_name="pole", bbox=[0.4, 0.4, 0.5, 0.9], contact_y=0.9, distance_m=2.3, lateral_m=0.0,
        bearing=0.0, clock=12, pan=0.0, area_frac=0.01, clipped=True, touches=True, lane_hit=True,
        along_path=False, lane_cover=0.3, track_id=1, role="danger", collision=True, settled=True, role_s=1.0,
    )  # fmt: skip


def _gone_after(fps: float) -> float:
    h = NearHold({"enabled": True, "goneS": 0.3})
    h.observe(_held_item(), 0.0, (0.0, 0.0, 0.0), 2.4, 0.3)
    tr = {1: SimpleNamespace(present_run=0, present_t0=None, last_t=0.0, last_distance=0.0, last_lateral=0.0)}
    clear = lambda fwd, right: (True, True)  # noqa: E731
    for t in _times(fps, 3.0)[1:]:
        out = h.items(t, {}, (0.0, -0.7, 0.0), tr, 0.6, 0.7, True, None, 2.4, clear)
        if not out:
            return t
    return math.inf


def test_a_held_item_is_gone_after_the_same_seconds_at_3_and_10_fps() -> None:
    t3, t10 = _gone_after(3.0), _gone_after(10.0)
    assert 0.3 <= t10 - 0.1 <= 0.3 + 0.2 and 0.3 <= t3 - 1 / 3 <= 0.3 + 0.34
    assert abs(t3 - t10) <= 0.4


# --- tones.kindHoldS --------------------------------------------------------------------------------------------


def _beep_item(quarter: int, tid: int = 3) -> Item:
    it = _held_item()
    it.track_id, it.clock_q, it.steps, it.pan, it.clipped = tid, quarter, 3.0, 0.0, False
    return it


def _episodes(fps: float, hold: float) -> int:
    ts = _times(fps, 6.0)
    # the nearest collision item sits on the line between the center and the right sector and flips every frame
    frames = [(_beep_item(1 if k % 2 else 2), {3}) for k in range(len(ts))]
    cfg = load_config()["tones"] | {"kindHoldS": hold}
    _, eps = tone_events(frames, np.array(ts), cfg)
    return sum(1 for e in eps if e["kind"].startswith("collision"))


def test_a_sector_line_does_not_split_the_beep_episodes_at_any_rate() -> None:
    assert min(_episodes(10.0, 0.0), _episodes(3.0, 0.0)) > 5  # without the hold: every flip splits an episode
    assert _episodes(3.0, 0.3) <= 2 and _episodes(10.0, 0.3) <= 2


def test_the_beep_streak_marks_danger_activity_after_seconds_not_frames() -> None:
    cfg = load_config()
    assert cfg["tones"]["streakS"] == pytest.approx(0.15)


def test_the_collision_config_version_names_this_change() -> None:
    assert load_config()["version"] == "v26.6.11"
