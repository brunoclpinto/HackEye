"""v26.1.13 (review 6): a phrase window for people, an early warning for riders and vehicles, beeps only on a real collision course, a stricter lateral limit for context, a robust ego speed for the motion states. (v26.6.2: the tests on GoPro fixtures were removed.)"""
from __future__ import annotations


import pytest

import collision as col
from tests.test_collision import CONFIG, _item, _policy, _rated, _tracks, base_grid, hz, place, run
from tests.test_collision_v26111 import _mover

ROLES = CONFIG["roles"]


# --------------------------------------------------------------------------
# Config
# --------------------------------------------------------------------------

def test_the_v26113_numbers():
    assert CONFIG["version"] == "v26.6.11"
    assert ROLES["peopleSpeakMinSteps"] == 4.5 and ROLES["movingDangerSteps"] == 10 and ROLES["peopleSpeakLateralM"] == 2.75
    assert ROLES["beepLateralM"] == 0.9 and CONFIG["tones"]["maxSteps"] == 5
    assert ROLES["fastWarnSeconds"] == 6.0 and ROLES["fastWarnMaxM"] == 30.0
    assert ROLES["contextMaxLateralM"] == 2.5 and ROLES["contextNearSteps"] == 3.0 and ROLES["contextNearLateralM"] == 3.0
    assert ROLES["egoMedianSeconds"] == 3.0
    assert set(CONFIG["classes"]["fast"]) == {"rider", "vehicle"}
    tpl = CONFIG["speech"]["templates"]
    assert tpl["approach"] == "{label} approaching at {clock} in {steps}" and tpl["approachFast"] == "{label} approaching at {clock}"
    assert tpl["receding"] == "{label} moving away at {clock} in {steps}"


# --------------------------------------------------------------------------
# 1. People: spoken once at 5-10 steps inside the zone, whatever the direction; under 5 steps beeps only
# --------------------------------------------------------------------------

STATES = [dict(moving=None), dict(moving=False), dict(moving=True, approaching=True, closing=1.5),
          dict(moving=True, receding=True, closing=0.5), dict(moving=True, closing=0.0)]


@pytest.mark.parametrize("kw", STATES)
@pytest.mark.parametrize("cls", ["person", "animal"])
def test_people_are_spoken_at_5_to_10_steps_inside_the_zone_whatever_their_direction(cls, kw):
    p = _rated(cls, "moving", 8, 2.4, **kw)                          # review 6, 111.6 s: "good to know someone is there" (lateral 2.4)
    assert p.role == "danger" and p.speak and not p.collision
    assert _rated(cls, "moving", 8, 3.0, **kw).role == "none"          # review 6, 178-181 s: a static person 3.0 m to the side
    assert _rated(cls, "moving", ROLES["movingDangerSteps"] + 0.6, 1.0, **kw).role == "none"
    assert _rated(cls, "moving", ROLES["movingDangerSteps"], 1.0, **kw).role == "danger"
    assert _rated(cls, "moving", ROLES["peopleSpeakMinSteps"], 1.0, **kw).speak


@pytest.mark.parametrize("kw", [dict(moving=None), dict(moving=False)])
def test_under_5_steps_a_person_only_beeps_and_only_on_a_collision_course(kw):
    near = _rated("person", "moving", 4.0, 0.5, **kw)
    assert near.role == "danger" and near.collision and not near.speak
    assert _rated("person", "moving", 4.0, 1.5, **kw).role == "none"          # review 6: 1.2-3.0 m, "not on a collision course"
    assert _rated("person", "moving", 4.0, 2.2, **kw).role == "none"
    assert _rated("person", "moving", 4.4, 0.5, **kw).speak is False and _rated("person", "moving", 4.6, 0.5, **kw).speak


def test_a_measured_approach_beeps_only_when_the_predicted_lateral_is_inside_the_body_width():
    kw = dict(moving=True, approaching=True, closing=2.0, lat_vel=None)
    assert _rated("person", "moving", 4.0, 0.8, **kw).collision
    assert not _rated("person", "moving", 4.0, 1.0, **kw).collision
    ap = _rated("person", "moving", 4.0, 2.2, **kw)                            # review 6, 78.2 / 90.5 s (lateral 2.4)
    assert ap.role == "none" and not ap.collision
    assert not _rated("person", "moving", 4.0, 0.3, moving=True, receding=True, closing=0.5).collision


def test_a_silent_person_is_not_spoken_not_even_as_a_final_but_still_holds_the_context_back():
    p = _policy()
    tr = _tracks(1)
    near = _mover(1, "person", 2.5, 12, "unknown")
    near.role, near.collision, near.speak, near.urgency = "danger", True, False, "final"
    assert p.step(0.0, [near], tr) is None and p.step(5.0, [near], tr) is None and not tr[1].final_done
    ctx = _item(2, "context", 4, "obstacle", clock=1)
    assert p.step(6.0, [near, ctx], _tracks(1, 2)) is None                    # a danger is active: context waits
    assert p.step(7.0, [ctx], _tracks(2))["text"] == "obstacle at 1 in 4"


@pytest.mark.parametrize("state,expected", [
    ("approach", "person approaching at 12:15 in 9"),
    ("receding", "person moving away at 12:15 in 9"),
    ("standing", "person standing at 12:15 in 9"),
    ("unknown", "person at 12:15 in 9"),
])
def test_every_person_phrase_carries_the_distance(state, expected):
    it = _mover(1, "person", 9, 12, state)
    it.clock_q, it.clock_text = 1, "12:15"
    p = _policy()
    assert p.step(0.0, [it], _tracks(1))["text"] == expected


# --------------------------------------------------------------------------
# 2. Riders and vehicles approaching on or near the path: as early as possible, no distance
# --------------------------------------------------------------------------

def test_a_cyclist_approaching_near_the_path_is_a_danger_far_out_without_a_step_limit():
    kw = dict(moving=True, approaching=True, lat_vel=None)
    far = _rated("rider", "moving", 40, 0.5, closing=6.0, **kw)               # 28 m, 4.7 s away: step 40
    assert far.role == "danger" and far.collision
    passing = _rated("rider", "moving", 14, 1.9, closing=6.0, **kw)           # review 6, 191.5 s: at 1.9 m, "warn as soon as possible"
    assert passing.role == "danger" and not passing.collision                 # ... and "no need for a beep"
    assert _rated("rider", "moving", 14, 0.5, closing=6.0, **kw).collision
    assert _rated("rider", "moving", 60, 0.5, closing=6.0, **kw).role == "none"       # beyond fastWarnMaxM (30 m)
    assert _rated("rider", "moving", 20, 0.5, closing=1.5, **kw).role == "none"       # 9 s away: not yet
    assert _rated("rider", "moving", 14, 3.5, closing=6.0, **kw).role == "none"       # not near the path
    assert _rated("rider", "moving", 14, 0.5, closing=0.1, **kw).role == "none"


def test_the_predicted_lateral_position_decides_for_a_vehicle_not_the_present_one():
    kw = dict(moving=True, approaching=True)
    crossing = _rated("vehicle", "moving", 30, 7.0, closing=3.0, lat_vel=-6.0, **kw)      # far to the side now: cleared by then
    assert crossing.role == "none"
    coming = _rated("vehicle", "moving", 20, 1.2, closing=5.0, lat_vel=None, **kw)
    assert coming.role == "danger" and not coming.collision
    assert _rated("vehicle", "moving", 20, 0.4, closing=5.0, lat_vel=None, **kw).collision


def test_riders_and_vehicles_approaching_are_said_without_the_distance_also_as_a_final():
    p = _policy()
    it = _mover(1, "cyclist", 20, 11, "approach")
    assert p.step(0.0, [it], _tracks(1))["text"] == "cyclist approaching at 11"
    fin = _mover(2, "vehicle", 2.5, 10, "approach")
    fin.urgency = "final"
    assert _policy().step(0.0, [fin], _tracks(2))["text"] == "vehicle approaching at 10"
    both = [_mover(1, "cyclist", 20, 11, "approach"), _mover(2, "cyclist", 19, 12, "approach")]
    assert _policy().step(0.0, both, _tracks(1, 2))["text"] == "cyclist approaching at 11 and 12"


def test_a_cyclist_walking_away_or_standing_is_a_person_like_phrase_with_distance():
    p = _rated("rider", "moving", 8, 1.0, moving=True, receding=True, closing=0.5)
    assert p.role == "danger" and not p.collision
    it = _mover(1, "cyclist", 8, 12, "receding")
    assert _policy().step(0.0, [it], _tracks(1))["text"] == "cyclist moving away at 12 in 8"


def test_a_rider_is_placed_at_the_middle_of_its_lowest_row_not_at_the_wheel_nearest_the_image_centre():
    """Review 6, 445.3 s ("position is wrong"): the column nearest the image centre on the lowest row of a bicycle + rider is its inner
    edge, up to one clock quarter off the body."""
    frames = []
    for cls in ("rider", "person"):
        fr = []
        for _ in range(6):
            g = base_grid(half_w_m=3.0)
            place(g, cls, 8.0, -1.5, 1.4, 1.7)                                   # a wide mask: 1.4 m
            fr.append(g)
        doc, _ = run(fr)
        got = hz(doc, cls)
        assert got, cls
        frames.append(got[-1][1]["lateralM"])
    assert frames[0] < frames[1] - 0.3, frames                                     # rider: the middle (more to the left)


# --------------------------------------------------------------------------
# 3. Context beside the path
# --------------------------------------------------------------------------

def test_context_beside_the_path_uses_2_5_m_and_3_m_only_right_under_us():
    assert _rated("building", "static", 5, 2.4).role == "context"                  # review 6, 0.7 s / 383.3 s ticks (2.4 / 2.3 m)
    assert _rated("building", "static", 7.8, 2.9).role != "context"                # review 6, 132.3 s ⊘ (2.9 m, 7.8 steps)
    assert _rated("building", "static", 3.7, 2.86).role != "context"               # review 6, 179.5 s ⊘ (2.86 m, 3.7 steps)
    assert _rated("building", "static", 2.6, 2.93).role == "context"               # review 6, 59.2 s ✓ (2.93 m, 2.6 steps)
    assert _rated("building", "static", 2.6, 3.2).role != "context"


# --------------------------------------------------------------------------
# 4. Robust ego speed for the motion states
# --------------------------------------------------------------------------

def test_the_motion_speed_is_the_median_of_the_last_three_seconds():
    hist: list = []
    speeds = [1.1] * 12 + [2.07] + [1.1] * 2                  # a one-frame spike (review 6, 374.0 s: 2.07 against 1.1)
    out = [col._robust_speed(hist, 0.17 * i, s, 3.0) for i, s in enumerate(speeds)]
    assert max(out) == pytest.approx(1.1)
    assert col._robust_speed([], 0.0, 2.0, 0.0) == 2.0           # window 0: the speed itself
    hist = []
    for i in range(40):                                           # old values leave the window
        v = col._robust_speed(hist, 0.17 * i, 1.0 if i < 20 else 2.0, 3.0)
    assert v == pytest.approx(2.0)


def test_a_spike_of_the_ego_speed_does_not_make_a_closing_person_stand():
    """closing 1.69 against the spike 2.07: along = -0.38 (not "approaching"); against the median 1.1: +0.59."""
    tr = _tracks(1)[1]
    hist: list = []
    for i in range(18):
        med = col._robust_speed(hist, 0.17 * i, 2.07 if i == 17 else 1.1, 3.0)
    assert med == pytest.approx(1.1)
    states = [col._motion_state(tr, 0.17 * i, 1.69 - med, 0.0, None, ROLES) for i in range(3)]
    assert states[-1] == "approach"


# --------------------------------------------------------------------------
# Review 6 (v26.1.12, 4929 0-452 s; fixtures 4929_review6)
# --------------------------------------------------------------------------


def _ann6(meta, t, kind=None, verdict=None):
    return [a for a in meta["annotations"] if abs(a["t"] - t) < 0.02 and (kind is None or a["kind"] == kind)
            and (verdict is None or a.get("verdict") == verdict)]


    # (v26.1.16: the pole of 357 s - named as a feature, then called a danger - is produced again)
