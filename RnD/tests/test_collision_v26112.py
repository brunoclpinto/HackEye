"""v26.1.12 (review 5): movers within 10 steps, beeps from 5 steps, "approaching" re-announced once, motion states that say nothing when unsure, motion available earlier for people, unknown motion near the user beeps. (v26.6.2: the tests on GoPro fixtures were removed.)"""
from __future__ import annotations

import math

import numpy as np
import pytest

import collision as col
from tests.test_collision import CONFIG, _policy, _rated, _tracks
from tests.test_collision_v26111 import _mover

ROLES = CONFIG["roles"]


# --------------------------------------------------------------------------
# Config
# --------------------------------------------------------------------------

def test_the_v26112_numbers():
    assert CONFIG["version"] == "v26.6.11"            # (the file keeps the v26.1.12 rules; the version is the current one)
    assert ROLES["movingDangerSteps"] == ROLES["dangerSteps"] == 10
    assert CONFIG["tones"]["maxSteps"] == 5 and CONFIG["tones"]["bySteps"][0][0] == 5
    assert ROLES["approachingMps"] == 0.4 and ROLES["standingMps"] == 0.3 and ROLES["standingHoldSeconds"] == 1.0
    assert "unknownMotionBeepSteps" not in ROLES        # v26.1.13: unknown motion no longer beeps (``beepLateralM``)
    assert CONFIG["tracking"]["peopleMotionMinSeconds"] < CONFIG["tracking"]["motionMinSeconds"]


# --------------------------------------------------------------------------
# 1. Reach: movers are spoken within 10 steps
# --------------------------------------------------------------------------

def test_movers_are_spoken_within_10_steps_not_15():
    assert _rated("person", "moving", 10, 0.3, moving=None).role == "danger"
    assert _rated("person", "moving", 11, 0.3, moving=None).role == "none"
    assert _rated("person", "moving", 12, 0.3, moving=True, receding=True, closing=0.3).role == "none"      # 54.7 / 63.5 s
    assert _rated("person", "moving", 9, 0.3, moving=True, receding=True, closing=0.3).role == "danger"
    assert _rated("person", "moving", 11, 0.3, moving=True, approaching=True, closing=2.0).role == "none"


# --------------------------------------------------------------------------
# 2. Beeps: a collision course within 5 steps only
# --------------------------------------------------------------------------

def test_beeps_start_at_5_steps_and_carry_a_table_that_ends_there():
    from tests.test_collision import approach_frames, hz, motion, run, tones
    doc, ev = run(approach_frames(seconds=15), mot=motion(15))
    tn = tones(ev)
    assert tn
    pole = dict(hz(doc, "pole"))
    steps = [min((h["stepsTo"] for t, h in hz(doc, "pole") if abs(t - e["t"]) < 0.2), default=None) for e in tn]
    assert max(s for s in steps if s is not None) <= 5.5, steps       # (the frame the tone belongs to is up to 0.17 s older)
    gaps = np.diff([e["t"] for e in tn])
    assert gaps.max() <= 0.55                                           # no interval longer than the 5-step one (0.5 s)
    by = CONFIG["tones"]["bySteps"]
    assert col._tone_interval(5, by) == 0.5 and col._tone_interval(9, by) == 0.5


# --------------------------------------------------------------------------
# 3. "approaching" is announced again, once
# --------------------------------------------------------------------------

def test_a_mover_announced_before_is_announced_again_once_when_it_turns_to_approaching():
    p = _policy()
    tr = _tracks(1)
    far = _mover(1, "person", 9, 12, "receding")
    far.clock_q, far.clock_text = 1, "12:15"
    assert p.step(0.0, [far], tr)["text"] == "person moving away at 12:15 in 9"          # (v26.1.13: with the distance)
    assert p.step(1.0, [far], tr) is None
    it = _mover(1, "person", 8, 12, "approach")
    it.clock_q, it.clock_text = 1, "12:15"
    assert p.step(2.0, [it], tr) is None                             # (the label gap: same label, 5 s)
    e = p.step(6.0, [it], tr)
    assert e["text"] == "person approaching at 12:15 in 8" and e["trackId"] == 1
    assert tr[1].approach_done
    assert p.step(12.0, [it], tr) is None and p.step(20.0, [it], tr) is None            # once per track and state
    back = _mover(1, "person", 7, 12, "receding")
    assert p.step(30.0, [back], tr) is None                           # no other re-announcement


def test_a_plain_phrase_is_followed_by_approaching_and_a_first_approaching_counts_as_done():
    p = _policy()
    tr = _tracks(1, 2)
    plain = _mover(1, "person", 9, 12, "unknown")
    assert p.step(0.0, [plain], tr)["text"] == "person at 12 in 9"
    plain2 = _mover(1, "person", 8, 12, "approach")
    assert p.step(6.0, [plain2], tr)["text"] == "person approaching at 12 in 8"
    fresh = _mover(2, "person", 8, 12, "approach")
    assert p.step(12.0, [fresh], tr)["text"] == "person approaching at 12 in 8"
    assert tr[2].approach_done and not tr[2].final_done
    assert p.step(18.0, [fresh], tr) is None


# --------------------------------------------------------------------------
# 4. Motion states
# --------------------------------------------------------------------------

def _state(track, t, along, side=0.0, cross=None):
    track.mstate = col._motion_state(track, t, along, side, cross, ROLES)
    return track.mstate


def _fresh_track():
    return _tracks(1)[1]


def test_standing_needs_a_second_below_03_mps():
    tr = _fresh_track()
    states = [_state(tr, 0.17 * i, 0.1) for i in range(8)]
    assert states[:6] == [None] * 6 and states[6] == "still" and states[7] == "still"      # 1 s later
    # once standing it stays so up to 0.4, leaves above
    assert _state(tr, 1.5, 0.35) == "still"
    assert _state(tr, 1.7, 0.45) == "approach"


def test_the_band_between_03_and_04_is_unknown_not_standing_and_a_break_restarts_the_hold():
    tr = _fresh_track()
    assert [_state(tr, 0.17 * i, 0.35) for i in range(10)] == [None] * 10               # in between: never "standing"
    tr = _fresh_track()
    for i in range(5):
        _state(tr, 0.17 * i, 0.05)
    assert _state(tr, 0.9, 0.36) is None and tr.still_t0 is None                          # a break
    assert [_state(tr, 1.0 + 0.17 * i, 0.05) for i in range(7)][-1] == "still"


def test_a_person_walking_away_at_06_is_not_standing():
    """Review 5, 105.1 s: "person standing ... person is moving away" (own speed -0.6 m/s)."""
    tr = _fresh_track()
    states = [_state(tr, 0.17 * i, -0.6) for i in range(10)]
    assert set(states) == {"recede"}
    # the hysteresis: once receding it stays down to 0.3
    assert _state(tr, 2.0, -0.32) == "recede" and _state(tr, 2.2, -0.2) is None


def test_possible_sideways_motion_vetoes_standing():
    """Review 5, 41.8 s: "not standing, it's moving towards left"."""
    tr = _fresh_track()
    states = [_state(tr, 0.17 * i, -0.1, cross=-0.7) for i in range(10)]
    assert set(states) == {None}
    tr = _fresh_track()
    assert [_state(tr, 0.17 * i, -0.1, cross=-0.3) for i in range(8)][-1] == "still"
    assert _state(tr, 3.0, 0.0, side=-3.0) == "side"


def test_cross_velocity_of_a_static_item_is_zero_while_we_walk_and_turn_and_of_a_mover_is_its_own():
    speed, window = 1.4, 1.0
    for lat0, d0 in ((1.0, 8.0), (-3.0, 5.0), (1.0, 9.0)):
        hist = []
        for i in range(12):
            t = i / 6
            heading = 8.0 * t                                      # we turn right at 8 deg/s
            d = d0 - speed * t
            bearing = math.degrees(math.atan2(lat0, d)) - heading  # a turn to the right moves the scene left
            hist.append((t, lat0, d, heading, bearing))
        assert col._cross_velocity(hist, speed, window) == pytest.approx(0.0, abs=0.4)       # (the parallax term uses the observed bearing)
        straight = [(t, la, d, 0.0, math.degrees(math.atan2(la, d))) for t, la, d, _, _ in hist]
        assert col._cross_velocity(straight, speed, window) == pytest.approx(0.0, abs=0.1)
        moving = []
        for t, lat, d, h, _ in hist:                               # (walking straight: the camera axis is the walking direction)
            lat_m = lat + 1.0 * t                                  # walks right at 1 m/s
            moving.append((t, lat_m, d, 0.0, math.degrees(math.atan2(lat_m, d))))
        assert col._cross_velocity(moving, speed, window) == pytest.approx(1.0, abs=0.3)      # (cos of the bearing: 0.6-1.0)
    assert col._cross_velocity(hist[:3], speed, window) is None                             # too short
    assert col._cross_velocity(hist, None, window) is None                                  # our speed unknown
    assert col._cross_velocity([(t, la, d, None, b) for t, la, d, _, b in hist], speed, window) is None


# --------------------------------------------------------------------------
# 5. Unknown motion near the user
# --------------------------------------------------------------------------

def test_unknown_motion_and_arms_length_approach_no_longer_beep_v26113():
    """v26.1.12 beeped for these (review 5, 90.8 s); review 6 (four beep entries at 1.2-3.0 m) took it back: beeps need a
    real collision course (``beepLateralM``, see ``test_collision_v26113.py``); the person is spoken at 5-10 steps instead."""
    assert not _rated("person", "moving", 4.8, 2.15, moving=None).collision
    assert _rated("person", "moving", 4.8, 0.5, moving=None).collision
    assert not _rated("person", "moving", 4.5, 2.2, moving=True, approaching=True, closing=2.0).collision


def test_a_person_gets_a_closing_speed_after_half_a_second_and_a_pole_still_after_three_quarters():
    horizon, ch, gh, f = 0.45, 1.3, 135, 150.0
    hist = [(0.1667 * i, 0.60 + 0.004 * i) for i in range(4)]                 # 4 samples over 0.5 s
    trk = CONFIG["tracking"]
    assert col._closing_mps(hist, horizon, ch, gh, f, trk["motionMinRowsBelowHorizon"], trk["peopleMotionMinSeconds"]) is not None
    assert col._closing_mps(hist, horizon, ch, gh, f, trk["motionMinRowsBelowHorizon"], trk["motionMinSeconds"]) is None


# --------------------------------------------------------------------------
# 6. Pronunciation lives in the Lab's audio feature (features/audio/speech.js; Lab only); the text of the events is untouched
# --------------------------------------------------------------------------


# --------------------------------------------------------------------------
# Review 5 (v26.1.11, 4929 0-110 s; fixtures 4929_review5)
# --------------------------------------------------------------------------


def _ann(meta, t, kind=None):
    return [a for a in meta["annotations"] if abs(a["t"] - t) < 0.01 and (kind is None or a["event"]["type"] == kind)]


