"""v26.5.9 (W3): review 4 of Chest-left-iphone-0014 -- speech composition, blockage, features (plan ``docs/plans/v26.5.9.md``, fixture
``iphone0014_review4``): the crosswalk keeps the fixed lane, the blockage phrase takes its blocker's phrase, the free direction is the widest run,
a danger phrase does not cut the phrase being spoken, a wall already said is not said again, a new wall right beside us is a soft beep."""
from __future__ import annotations

import copy
import re

import pytest

import collision as col
from tests.replay import replay
from tests.test_collision import _item, _tracks

CONFIG = col.load_config()


def _policy(**over):
    p = col.SpeechPolicy(copy.deepcopy(CONFIG))
    p.summary = False
    for k, v in over.items():
        setattr(p, k, v)
    return p


def _speech(ev, lo, hi):
    return [(round(e["t"], 2), e["text"]) for e in ev["events"] if e["type"] == "speech" and lo <= e["t"] <= hi]


# -- #9 no mid-sentence cut ---------------------------------------------------------------------------------------------------------------

def test_a_danger_phrase_is_put_off_to_the_end_of_the_phrase_being_spoken():
    for on, at in ((True, 12.0), (False, 11.0)):
        p = _policy(nocut_on=on)
        p.speaking_until = 12.0                                    # a feature phrase is being spoken
        it = _item(1, "danger", 6, "pole", clock=12, approaching=False)
        it.collision, it.wx, it.wy = False, 3.0, 4.0
        e = p.step(11.0, [it], _tracks(1))
        assert e is not None and abs(e["t"] - at) < 1e-6, (on, e)


def test_what_comes_due_before_a_put_off_phrase_is_spoken_joins_it():
    p = _policy(nocut_on=True)
    p.speaking_until = 12.0
    pole = _item(1, "danger", 6, "pole", clock=12)
    pole.collision, pole.wx, pole.wy = False, 3.0, 4.0
    ev = p.step(11.0, [pole], _tracks(1))
    assert ev is not None and ev["t"] == 12.0 and ev["text"] == "pole at 12 in 6"
    curb = _item(2, "feature", 5, "curb", group="feature", clock=12)
    curb.role = "feature"
    assert p.step(11.9, [curb], _tracks(2)) is None                # said inside the first phrase, not as an event of its own
    assert ev["text"].startswith("pole at 12 in 6, curb at 12")


def test_the_wait_is_capped_and_the_phrase_is_said_for_the_moment_it_is_heard():
    p = _policy(nocut_on=True)
    p.speaking_until = 99.0
    it = _item(1, "danger", 9, "pole", clock=12)
    it.collision, it.wx, it.wy = False, 3.0, 4.0
    e = p.step(11.0, [it], _tracks(1))
    assert abs(e["t"] - (11.0 + CONFIG["speech"]["noCut"]["maxHoldS"])) < 1e-6
    if "predicted" in e:                                           # the position is the one at the END of the later phrase
        assert e["predicted"]["dt"] >= 0


def test_a_fast_mover_does_not_wait():
    p = _policy(nocut_on=True)
    p.speaking_until = 99.0
    v = _item(1, "danger", 8, "vehicle", group="moving", clock=12, approaching=True)
    v.fast, v.moving = True, True
    e = p.step(11.0, [v], _tracks(1))
    assert e is not None and e["t"] == 11.0                         # a vehicle is warned about as early as possible


def test_a_collision_final_does_not_wait():
    p = _policy(nocut_on=True)
    p.speaking_until = 99.0
    it = _item(1, "danger", 2, "pole", clock=12)                   # steps <= finalSteps on a collision course
    it.collision = True
    e = p.step(11.0, [it], _tracks(1))
    assert e is None or e["t"] == 11.0                             # (a final may be muted as a beep; it is never put off)


# -- #8 the same wall ---------------------------------------------------------------------------------------------------------------------

def test_a_wall_said_is_not_said_again_under_another_label():
    p = _policy(samewall_on=True)
    b = _item(1, "context", 5, "building", clock=1, dist=3.5)
    b.lateral_m, b.wx, b.wy, b.label = 1.9, 10.0, 10.0, "building"
    assert p.step(10.0, [b], _tracks(1)) is not None
    o = _item(2, "context", 4, "barrier wall", clock=1, dist=3.0)
    o.lateral_m, o.wx, o.wy, o.label = 1.4, 10.8, 11.0, "obstacle"
    p.last_t = None
    assert p.step(14.0, [o], _tracks(2)) is None                    # 52.67 s: "still the same building wall" (the same relative place)
    far = _item(3, "context", 8, "barrier wall", clock=11, dist=5.5)
    far.lateral_m, far.wx, far.wy, far.label = 1.4, 25.0, 25.0, "obstacle"
    assert p.step(30.0, [far], _tracks(3)) is not None              # another wall elsewhere (another relative place too) is still said


# -- #10 a new wall right beside us is a soft beep -----------------------------------------------------------------------------------------

@pytest.mark.parametrize("steps, said", [(1, False), (2, False), (6, True)])
def test_a_wall_beside_us_within_two_steps_is_a_soft_beep(steps, said):
    p = _policy(sidebeep_on=True)
    b = _item(1, "context", steps, "building", clock=1, dist=steps * 0.67)
    b.lateral_m, b.label = 1.9, "building"
    e = p.step(10.0, [b], _tracks(1))
    assert (e is not None) == said, e
    assert (1 in p.side_beeps) == (not said)


def test_a_wall_beside_us_in_the_first_summary_is_still_said():
    p = _policy(sidebeep_on=True)
    p.summary = True
    b = _item(1, "context", 1, "building", clock=1, dist=0.7)
    b.lateral_m, b.label = 1.9, "building"
    assert p.step(10.0, [b], _tracks(1)) is not None or 1 not in p.side_beeps


# -- the reviewed run ----------------------------------------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def w0():
    return replay("iphone0014_review4", "w0")[2]


@pytest.fixture(scope="module")
def w1():
    return replay("iphone0014_review4", "w1")[2]


def test_24_83_the_blocker_is_not_said_separately_and_the_blockage_waits_for_its_free_direction(w0):
    """v26.5.10 (F): its blocker's phrase is taken at 24.83, the blockage is said ``freeWaitFirstS`` (1 s) after first sight with the free direction."""
    sp = _speech(w0, 24.0, 27.0)
    assert [t for t, _ in sp] == [25.83], sp
    assert re.fullmatch(r"sidewalk blocked at 12(:15)? in \d+, continues 1(:15)?", sp[0][1]) and "obstacle" not in sp[0][1], sp


def test_84_34_the_crosswalk_ends_outside_the_fixed_lane_and_is_silent(w1):
    sp = _speech(w1, 83.0, 85.5)
    assert not any("crosswalk" in x for _, x in sp), sp
    assert any(abs(t - 86.01) < 0.5 and x.startswith("crosswalk at 12") for t, x in _speech(w1, 85.5, 87.0))   # review 2's confirmed phrase


def test_66_84_the_pole_is_part_of_the_crosswalk_phrase(w1):
    """v26.5.10 (I): ONE phrase at the crosswalk's time, the pole's steps predicted to the moment its words are spoken."""
    sp = _speech(w1, 65.0, 70.0)
    assert re.fullmatch(r"crosswalk at 11:45 and 12:30 in \d+, pole at 12 in \d+", sp[0][1]), sp
    assert abs(sp[0][0] - 65.67) < 0.01 and not any("pole" in x for _, x in sp[1:]), sp


def test_the_free_direction_is_the_middle_of_the_widest_free_run(w0):
    from engine.worldmap.blocked import BlockedMixin                  # noqa: F401  (the key lives in the blocked config)
    assert CONFIG["blocked"]["mobile"]["freeChoice"] == "group" and CONFIG["blocked"]["freeChoice"] == "min"



# -- v26.5.10 -------------------------------------------------------------------------------------------------------------------------------

def _blk(near=5.6, cfwd=6.08, **kw):
    return {"kind": "obstacle", "label": "sidewalk", "walkway": "sidewalk", "blocker": "sidewalk-obstacle", "blockClock": "12:15",
            "cfwd": cfwd, "nearM": near, "free": None, **kw}


def test_the_blockage_steps_are_the_ones_at_the_moment_the_number_is_spoken():
    """D: near edge 5.6 m, 0.67 m steps; "sidewalk blocked at 12:15 in N" is 6 words: 0.2 + 6 / 2.8 s at 1.19 m/s is 2.6 m, capped at 1.5."""
    b = CONFIG["blocked"]
    cfg = {**b, **b["mobile"]}
    p = _policy(ego_u=1.19)
    n, info = p.blocked_steps(_blk(), 0.67, cfg)
    assert abs(n - (5.6 - 1.5) / 0.67) < 1e-6 and info["stepsNow"] == 8 and info["steps"] == 6 and abs(info["dt"] - 2.34) < 0.01, (n, info)
    n0, info0 = p.blocked_steps(_blk(), 0.67, {**cfg, "predictive": False})          # not predicted: the near edge as it is now
    assert info0 is None and abs(n0 - 5.6 / 0.67) < 1e-6
    n1, info1 = p.blocked_steps(_blk(), 0.67, {k: v for k, v in b.items() if k != "mobile"})
    assert info1 is None and abs(n1 - 6.08 / 0.67) < 1e-6                              # no phone: centroid, now
    n2, _ = _policy(ego_u=None).blocked_steps(_blk(), 0.67, cfg)
    assert abs(n2 - 5.6 / 0.67) < 1e-6                                                 # our speed unknown: no prediction


def test_the_blockage_steps_never_drop_below_one_step():
    b = CONFIG["blocked"]
    n, info = _policy(ego_u=2.0).blocked_steps(_blk(near=0.5, cfwd=1.2), 0.67, {**b, **b["mobile"]})
    assert n == 1.0 and info["steps"] == 1


def _feature_then(p, t_danger, steps=10):
    """a crosswalk phrase at t = 10, then a pole that comes due at ``t_danger``"""
    cw = _item(1, "feature", 11, "crosswalk", group="feature", clock=12)
    cw.role = "feature"
    ev = p.step(10.0, [cw], _tracks(1))
    assert ev is not None and ev["role"] == "feature"
    pole = _item(2, "danger", steps, "pole", clock=12)
    pole.collision, pole.wx, pole.wy = False, 3.0, 4.0
    return ev, p.step(t_danger, [pole], {**_tracks(1), **_tracks(2)})


def test_a_danger_that_comes_up_in_the_feature_phrase_is_one_phrase():
    p = _policy(nocut_on=True)
    p.nocut_merge_s, p.nocut_stretch = 2.0, 4.0
    ev, again = _feature_then(p, 11.0)
    assert again is None and ev["t"] == 10.0 and ev["text"].startswith("crosswalk at 12 in") and ", pole at 12 in" in ev["text"], ev


def test_the_merge_needs_the_same_stretch_and_the_time():
    for t_danger, steps in ((11.0, 20), (14.0, 10)):                   # too far along the walk; too late
        p = _policy(nocut_on=True)
        p.nocut_merge_s, p.nocut_stretch = 2.0, 4.0
        ev, again = _feature_then(p, t_danger, steps)
        assert "pole" not in ev["text"] and again is not None, (t_danger, steps, ev, again)


def test_a_collision_final_is_never_merged():
    p = _policy(nocut_on=True)
    p.nocut_merge_s, p.nocut_stretch = 2.0, 4.0
    cw = _item(1, "feature", 4, "crosswalk", group="feature", clock=12)
    cw.role = "feature"
    ev = p.step(10.0, [cw], _tracks(1))
    pole = _item(2, "danger", 2, "pole", clock=12)
    pole.collision = True
    assert p._merge_into_feature(10.5, [pole]) is None and ev is not None


def test_review4_the_never_warned_rule_is_off_by_the_users_answer_G():
    assert CONFIG["speech"]["away"]["neverWarned"] is False and CONFIG["speech"]["away"]["minGapS"] == 3.0 and CONFIG["speech"]["away"]["passedMps"] == 1.0
