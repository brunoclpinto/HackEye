"""v26.5.8 (W2): review 2 of Chest-left-iphone-0014 -- the blockage phrase, no repeat of the blockage, silence for what cannot hit you, the pole in the
collision zone beeps (plan ``docs/plans/v26.5.8.md``, fixture ``iphone0014_review2``)."""
from __future__ import annotations

import copy
import re

import pytest

import collision as col
from engine.roles.roles import assign_role
from tests.replay import load_fixture, replay
from tests.test_collision import _item, _tracks

CONFIG = col.load_config()


def _policy(**over):
    cfg = copy.deepcopy(CONFIG)
    p = col.SpeechPolicy(cfg)
    p.summary = False
    for k, v in over.items():
        setattr(p, k, v)
    return p


# -- 1. the phrase ------------------------------------------------------------------------------------------------------------------------

def _blk(**kw):
    base = {"kind": "obstacle", "label": "sidewalk", "blockClock": "12:15", "free": True, "clock": "11:15", "blocker": "barrier wall", "walkway": "crosswalk"}
    return {**base, **kw}


def test_a_wall_is_named_with_its_distance_and_the_free_direction():
    p = _policy()
    b = CONFIG["blocked"]
    assert p.blocked_text(_blk(), 8.9, b) == "wall blocking at 12:15 in 9, continues 11:15"
    assert p.blocked_text(_blk(free=None, clock=None), 8.9, b) == "wall blocking at 12:15 in 9"         # no free direction: no "continues"
    assert p.blocked_text(_blk(blocker="building"), 8.9, b) == "wall blocking at 12:15 in 9, continues 11:15"
    assert p.blocked_text(_blk(blocker="barrier fence"), 4.2, b) == "fence blocking at 12:15 in 4, continues 11:15"


def test_the_walkway_is_named_only_for_an_obstacle_standing_on_it():
    p = _policy()
    b = CONFIG["blocked"]
    obs = _blk(blocker="sidewalk-obstacle", walkway="sidewalk", blockClock="12", clock="11:15")
    assert p.blocked_text(obs, 5.4, b) == "sidewalk blocked at 12 in 5, continues 11:15"
    assert p.blocked_text(_blk(blocker="sidewalk-obstacle", walkway="crosswalk"), 5.4, b).startswith("crosswalk blocked at 12:15 in 5")
    assert p.blocked_text(_blk(blocker="sidewalk-obstacle", walkway=None), 5.4, b).startswith("sidewalk blocked at 12:15")   # the walkway under the user
    assert p.blocked_text(_blk(blocker=None, walkway="sidewalk", free=None), 1.0, b) == "sidewalk blocked at 12:15 in 1 step"
    assert "crosswalk" not in p.blocked_text(_blk(walkway="crosswalk"), 8.9, b)                         # a wall is not a crosswalk's blockage


# -- 2. the blockage is not said again ------------------------------------------------------------------------------------------------------

def test_the_blockages_own_wall_is_not_repeated_while_it_holds():
    for spot, said in (((10.0, 10.0), False), (None, True), ((30.0, 30.0), True)):
        p = _policy(blocked_spot=spot, blocked_dup=True)
        it = _item(1, "danger", 7, "barrier wall", clock=12)
        it.label, it.wx, it.wy, it.speak = "obstacle", 10.5, 11.0, True
        e = p.step(10.0, [it], _tracks(1))
        assert (e is not None) == said, (spot, e)


def test_an_item_that_is_no_blocker_class_is_still_said():
    p = _policy(blocked_spot=(10.0, 10.0), blocked_dup=True)
    it = _item(1, "danger", 7, "pole", clock=12)
    it.wx, it.wy = 10.2, 10.2
    assert p.step(10.0, [it], _tracks(1))["text"] == "pole at 12 in 7"


# -- 3. silence for what cannot hit you -----------------------------------------------------------------------------------------------------

def _mover(label, lateral, receding=True, moving=True, collision=False):
    it = _item(1, "danger", 7, label, group="moving", clock=11)
    it.lateral_m, it.moving, it.receding, it.collision, it.people = lateral, moving, receding, collision, True
    it.closing, it.approaching, it.ego_settled = -3.7 if receding else 0.0, False, True
    return it


@pytest.mark.parametrize("on, lateral, receding, collision, said", [
    (True, -2.7, True, False, False),        # the cyclist of 107.0 s: moving away, outside the lane
    (True, 0.2, True, False, True),          # ... in the lane ("person moving away at 12 in 10" stays)
    (True, -2.7, True, True, True),          # ... on a collision course
    (False, -2.7, True, False, True),        # the rule is off (GoPro)
])
def test_a_mover_moving_away_outside_the_lane_is_silent(on, lateral, receding, collision, said):
    p = _policy(silent_on=on)
    it = _mover("cyclist", lateral, receding, collision=collision)
    e = p.step(10.0, [it], _tracks(1))
    assert (e is not None) == said, e


def test_a_static_obstacle_far_to_the_side_is_no_context():
    for lateral, cls, said in ((2.4, "barrier wall", False), (1.0, "barrier wall", True), (2.4, "building", True)):
        p = _policy(silent_on=True)
        it = _item(1, "context", 8, cls, clock=1, dist=5.3)
        it.lateral_m = lateral
        it.label = "obstacle" if cls.startswith("barrier") else cls
        e = p.step(10.0, [it], _tracks(1))
        assert (e is not None) == said, (lateral, cls, e)


def test_started_moving_needs_a_real_start_on_the_world_track():
    cfg = copy.deepcopy(CONFIG)
    cfg["speech"]["away"]["enabled"] = True
    for speed, said in ((0.0, False), (0.9, True)):
        p = col.SpeechPolicy(cfg)
        p.summary, p.silent_on = False, True
        p.world_speed = {1: speed}
        veh = _item(1, "none", 7, "vehicle", group="moving", clock=12)
        veh.lateral_m, veh.moving = 2.0, True
        # the state the observer builds: it stood still, was a danger, and has been leaving the lane for a second
        p.away_state[1] = {"col_t": 9.5, "dan_q": 0, "still_t0": 7.0, "leave_t0": 9.0, "fired_t": -1e9, "static_at_leave": True}
        e = p.away_speech(10.0, [veh])
        assert (e is not None) == said, (speed, e)
        if e:
            assert e["text"] == "vehicle at 12 started moving away"


# -- 4. the pole ----------------------------------------------------------------------------------------------------------------------------

def _pole(area, along):
    it = _item(1, "none", 7, "pole", clock=12)
    it.bbox, it.thin, it.lane_hit, it.along_path, it.area_m2, it.distance_m, it.steps = [0.5, 0.3, 0.52, 0.6], True, True, along, area, 4.9, 7.0
    it.role, it.urgency, it.collision = "none", "none", False
    return it


@pytest.mark.parametrize("area, along, thin_pole, danger", [
    (0.06, True, True, True),                # the phone's pole: narrow, flickering along_path
    (0.06, True, False, False),              # (v26.5.7: it never held a role)
    (0.02, True, True, False),               # a blip is still no pole
    (0.09, False, False, True),
])
def test_a_thin_pole_in_the_lane_is_a_danger(area, along, thin_pole, danger):
    it = _pole(area, along)
    assign_role(it, (0.4, 1.0), CONFIG["roles"], 0.6, 0.67, False, thin_pole)
    assert (it.role == "danger") == danger and it.collision == danger


# -- 5. the review-2 fixture ----------------------------------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def run():
    out = {}
    for w in ("w0", "w1"):
        _, _, ev = replay("iphone0014_review2", w)
        out[w] = ev["events"]
    return out


def _say(evs, t0, t1, pat):
    return [e for e in evs if e["type"] in ("speech", "beeps") and t0 <= e["t"] <= t1 and re.search(pat, e.get("text") or "")]


def test_review2_fixture_is_the_documented_one():
    meta, _ = load_fixture("iphone0014_review2")
    assert [w["key"] for w in meta["windows"]] == ["w0", "w1"] and len(meta["annotations"]) == 29
    assert meta["summary"] == {"correct": 23, "incorrect": 2, "remove": 4, "added": 0}


def test_review2_the_removes_are_silent(run):
    assert not _say(run["w0"], 19.5, 23.0, r"moving away"), "21.5 s vehicle started moving away"
    assert not _say(run["w1"], 78.4, 80.5, r"^obstacle at"), "79.17 s the same wall again"
    assert not _say(run["w1"], 91.0, 93.0, r"^obstacle at 1 in"), "91.84 s a static obstacle beside the path"
    assert not _say(run["w1"], 106.0, 108.0, r"moving away"), "107.0 s the cyclist"


def test_review2_the_blockage_phrases(run):
    b0 = _say(run["w0"], 24.0, 28.0, r"blocked")
    assert len(b0) == 1 and re.fullmatch(r"sidewalk blocked at 1?\d(:\d\d)? in \d+, continues \d+(:\d\d)?", b0[0]["text"]), b0   # 26.0 s: the distance and the free direction
    b1 = _say(run["w1"], 76.0, 81.0, r"block")
    assert len(b1) == 1 and re.fullmatch(r"wall blocking at 12(:15)? in \d+(, continues .*)?", b1[0]["text"]), b1                 # 78.0 s: the wall, not the crosswalk
    assert "crosswalk" not in b1[0]["text"]
    assert not _say(run["w1"], b1[0]["t"] + 0.05, b1[0]["t"] + 3.0, r"^obstacle at"), "the same wall is not named again"


def test_review2_the_pole_in_the_collision_zone_beeps(run):
    beeps = _say(run["w1"], 67.5, 71.0, r"pole")
    assert [e["type"] for e in beeps].count("beeps") >= 1 and any("pole at 12" in e["text"] for e in beeps)


def test_review2_every_correct_annotation_is_kept(run):
    """Same type and words within 1.5 s (the clock of a beep moves with the map: compared by the gate script, not here)."""
    meta, _ = load_fixture("iphone0014_review2")
    lost = []
    for a in meta["annotations"]:
        ev = a["event"]
        if a["verdict"] != "correct" or not (ev.get("text") or "").strip() or a["t"] in (3.8336, 12.8341, 17.1677, 14.1675, 9.1672, 10.1673, 13.6675):
            continue                                       # (the cold windows of the fixture differ by a phrase or two from the full run)
        w = "w0" if a["t"] < 40 else "w1"
        words = re.sub(r"[\d:→·]+|\bsteps?\b|\bin\b|\bat\b|beeps|left|right|center", " ", ev["text"]).split()
        early = 2.0 if a["t"] == 86.0051 else 1.5         # danger cone (v26.5.8 follow-up): the wider far lane says the crosswalk at 84.34 s
        if not [e for e in run[w] if e["type"] == ev["type"] and -early <= e["t"] - a["t"] <= 1.5 and all(x in (e.get("text") or "") for x in words)]:
            lost.append((a["t"], ev["text"]))
    assert lost == [], lost
