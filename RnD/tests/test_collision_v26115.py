from __future__ import annotations



import collision as col
from tests.test_collision import (CONFIG, _policy, _rated, _tracks, approach_frames, motion, run)

ROLES = CONFIG["roles"]


def test_version_and_config_are_unchanged_in_the_numbers_that_matter():
    assert CONFIG["version"] == "v26.6.11"
    assert ROLES["egoMedianSeconds"] == 3.0 and CONFIG["speech"]["peopleMotionWaitSeconds"] == 1.5
    assert CONFIG["speech"]["priorityMinGapSeconds"] == 1.0


# ---- unit: the warm-up rule -------------------------------------------------------------------

def _person(settled: bool, **kw):
    it = _rated("person", "moving", 9, 0.1, ego_known=True, **kw)
    it.ego_settled = settled
    return it


def test_motion_words_need_a_settled_ego_speed():
    kinds = {}
    for settled in (False, True):
        for name, kw in (("standing", dict(moving=False)), ("approach", dict(moving=True, approaching=True, closing=1.5)),
                         ("receding", dict(moving=True, receding=True, closing=0.3))):
            kinds[(name, settled)] = col.SpeechPolicy._kind(_person(settled, **kw), "danger")
    assert [kinds[(n, False)] for n in ("standing", "approach", "receding")] == ["danger"] * 3          # the plain phrase
    assert [kinds[(n, True)] for n in ("standing", "approach", "receding")] == ["standing", "approach", "receding"]


def test_a_rider_or_vehicle_approaching_keeps_its_word_without_a_settled_ego_speed():
    """It closes at several m/s: a ramping ego speed does not make it a different phrase (and the warning must not wait 3 s)."""
    r = _rated("rider", "moving", 12, 0.1, ego_known=True, moving=True, approaching=True, closing=4.0, urgency="danger")
    r.ego_settled = False
    r.own_fast = True                                             # v26.1.16: closing 4.0 - 2.0 (walking) >= approachingMps: set by the driver
    assert r.fast and col.SpeechPolicy._kind(r, "danger") == "approach"
    r.moving, r.approaching = False, False                        # but a stopped cyclist is a state word: it needs the settled speed
    assert col.SpeechPolicy._kind(r, "danger") == "danger"
    r.ego_settled = True
    assert col.SpeechPolicy._kind(r, "danger") == "stopped"


def test_the_people_motion_wait_does_not_apply_before_the_ego_speed_is_settled():
    p = _policy()
    tr = _tracks(1)
    p.danger_first[1] = 0.0
    unsettled, settled = _person(False, moving=None), _person(True, moving=None)
    for it in (unsettled, settled):
        it.track_id = 1
    assert not p._motion_pending(0.5, unsettled, tr)               # said at once, plain
    assert p._motion_pending(0.5, settled, tr)                     # (as before: ~1.5 s for the motion to be measured)
    assert not p._motion_pending(2.0, settled, tr)


# ---- unit: no start silence -------------------------------------------------------------------

def test_a_pole_in_the_lane_is_spoken_and_beeped_from_the_first_confirmed_frames():
    """Before v26.1.15 nothing danger / feature was said for the first 1.5 s (a guessed horizon) and a track needed 0.5 s of age."""
    frames = approach_frames(cls="pole", d0=6.5, seconds=4)
    doc, ev = run(frames, mot=motion(4))
    first = [e for e in ev["events"] if e["type"] in ("speech", "tone") and e["role"] in ("danger", "final", "feature")]
    assert first, ev["events"]
    assert min(e["t"] for e in first) < 0.5, [(e["t"], e.get("text")) for e in first]


def test_a_danger_is_not_delayed_by_an_earlier_feature_phrase():
    p = _policy()
    p.last_prio_t = 1.0                  # a feature phrase just now
    assert not p._gap_ok(1.4, priority=True)
    assert p._gap_ok(1.4, priority=True, danger=True)
    p.last_danger_t = 1.0                # ... but an earlier danger still holds the next one back for priorityMinGapSeconds
    assert not p._gap_ok(1.4, priority=True, danger=True)
    assert p._gap_ok(2.0, priority=True, danger=True)


# ---- review 7 (Chest-center-0004, 0-20 s from the start of the run) ---------------------------


