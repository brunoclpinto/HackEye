"""v26.5.9: ``speech.away.warnedGate``: "moved away" is for an object that was warned about, and not within ``minGapS`` of the warning."""
# ruff: noqa: E501

from __future__ import annotations

import importlib
from typing import Any

import pytest

import collision as col

_t6: Any = importlib.import_module("tests.engine.speech.test_policy")
_tc: Any = importlib.import_module("tests.test_collision")


def _run(
    gate: bool, min_gap: float, never: bool, collision_ticks: bool = True, passed: bool = False
) -> list[tuple[int, str]]:
    from engine.speech.policy import SpeechPolicy

    cfg = _t6._config()
    cfg["speech"]["away"].update({"minGapS": min_gap, "neverWarned": never})
    world = col._WorldMemory(cfg["memory"])
    policy = SpeechPolicy(cfg)
    policy.world, policy.summary, policy.ego_u = world, False, None
    policy.away_warned_on = gate
    tr = _tc._tracks(6)
    out = []
    for k in range(_t6.N_TICKS):
        t = _t6.T0 + k * _t6.DT
        world.advance(t, _t6.DT, 1.26, 0.0)
        it = _t6._leaver(k, t)
        if (
            not collision_ticks
        ):  # a danger by its own motion (walking away in the lane) that was never a collision course and never said
            it.collision, it.own_ok, it.receding = False, True, True
        if passed:  # a rider that rides away from us faster than we walk
            it.fast, it.receding, it.closing = True, True, -4.0
        tr[6].lhist.append((t, it.lateral_m, it.distance_m, 0.0, 0.0))
        policy.observe_movers(t, [it], tr)
        speech = policy.away_speech(t, [it])
        if speech is not None:
            out.append((k, speech["text"]))
    return out


def test_gate_off_keeps_the_old_behaviour() -> None:
    assert _run(False, 3.0, True) == [(20, "person at 12:15 moved away")]


def test_warned_long_enough_ago_is_said() -> None:
    assert _run(True, 0.5, True) == [(20, "person at 12:15 moved away")]


def test_warned_just_now_is_dropped() -> None:
    assert _run(True, 3.0, True) == []


@pytest.mark.parametrize(("never", "expect"), [(True, []), (False, [(20, "person at 12:15 moved away")])])
def test_never_warned_is_dropped_unless_allowed(never: bool, expect: list[tuple[int, str]]) -> None:
    # the mover was never a collision item and never said: nothing warned about it
    assert _run(True, 3.0, never, collision_ticks=False) == expect


def test_a_rider_that_has_passed_does_not_move_away() -> None:
    assert _run(True, 0.5, False, passed=True) == []
    assert _run(True, 0.5, False, passed=False) == [(20, "person at 12:15 moved away")]
