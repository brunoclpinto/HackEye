"""v26.5.9: ``engine.motion.trust.MoverTrust`` and ``OwnMotion.vet`` / ``quiet`` (closing speed you can trust)."""

from __future__ import annotations

import importlib
from typing import Any

import pytest

_tc: Any = importlib.import_module("tests.test_collision")
_item: Any = _tc._item

CFG: dict[str, Any] = {
    "enabled": True,
    "strict": True,
    "minAgeS": 1.0,
    "windowS": 1.0,
    "minPoints": 4,
    "holdFastS": 1.0,
    "holdMinSteps": 3.0,
    "passedMps": 0.3,
}


def _mover(tid: int, cls: str, dist: float, h: float, group: str = "moving") -> Any:
    it = _item(tid, "danger", dist / 0.7, cls, group=group)
    it.class_name, it.people, it.fast = cls, cls in ("person", "rider"), cls in ("rider", "vehicle")
    it.distance_m, it.bbox = dist, [0.4, 0.5 - h, 0.5, 0.5]
    it.moving, it.approaching, it.receding = None, False, False
    return it


def _feed(tr: Any, tid: int, cls: str, samples: list[tuple[float, float, float]]) -> Any:
    it = None
    for t, d, h in samples:
        it = _mover(tid, cls, d, h)
        tr.observe(it, t)
    return it


def _trust(**kw: Any) -> Any:
    from engine.motion.trust import MoverTrust

    return MoverTrust({**CFG, **kw}, mobile=True)


def test_off_unless_enabled_for_a_mobile_rig() -> None:
    from engine.motion.trust import MoverTrust

    assert not MoverTrust({"enabled": "mobile"}, mobile=False).on
    assert MoverTrust({"enabled": "mobile"}, mobile=True).on
    assert not MoverTrust({}, mobile=True).on


def test_too_little_history_is_no_contradiction_unless_strict() -> None:
    tr = _trust(strict=False)
    it = _feed(tr, 1, "person", [(10.0 + 0.17 * k, 8.0 - 0.3 * k, 0.2 + 0.01 * k) for k in range(5)])
    it.approaching = True
    assert tr.trusted(it, 10.68, first_t=10.0, u=1.25) == (True, "young")
    assert _trust(strict=True).trusted(it, 10.68, first_t=10.0, u=1.25) == (False, "age")


def test_young_track_is_not_trusted() -> None:
    tr = _trust()
    it = _feed(tr, 1, "person", [(10.0 + 0.17 * k, 8.0 - 0.3 * k, 0.2 + 0.01 * k) for k in range(5)])
    it.approaching = True
    ok, why = tr.trusted(it, 10.68, first_t=10.0, u=1.25)
    assert (ok, why) == (False, "age")


def test_robust_slope_agreeing_keeps_the_word() -> None:
    tr = _trust()
    # a person coming at us at 3 m/s while we walk at 1.25: gap shrinks by 3, box height grows with 1/d
    samples = [(10.0 + 0.17 * k, 12.0 - 3.0 * 0.17 * k, 0.1 * 12.0 / (12.0 - 3.0 * 0.17 * k)) for k in range(9)]
    it = _feed(tr, 1, "person", samples)
    it.approaching = True
    ok, why = tr.trusted(it, samples[-1][0], first_t=10.0 - 2.0, u=1.25)
    assert ok, why


def test_slope_contradicting_the_word_withdraws_it() -> None:
    tr = _trust()
    # the distance grows (7 -> 8.4 m in 1.4 s) but the word says "approaching"
    samples = [(10.0 + 0.17 * k, 7.0 + 1.0 * 0.17 * k, 0.15) for k in range(9)]
    it = _feed(tr, 1, "person", samples)
    it.approaching = True
    assert tr.trusted(it, samples[-1][0], first_t=5.0, u=1.25) == (False, "slope")


def test_looming_contradicting_the_word_withdraws_it() -> None:
    tr = _trust()
    # the distance says "receding" (grows 1.5 m/s: gap rate -1.5, along -2.75) while the box grows 30 percent per second
    samples = [(10.0 + 0.17 * k, 8.0 + 1.5 * 0.17 * k, 0.1 * (1.0 + 0.3 * 0.17 * k)) for k in range(9)]
    it = _feed(tr, 1, "person", samples)
    it.receding = True
    assert tr.trusted(it, samples[-1][0], first_t=5.0, u=1.25) == (False, "loom")


def test_distance_jump_breaks_the_window_the_vehicle_of_184_s() -> None:
    tr = _trust()
    # 37.3 m -> 8.7 m in 0.67 s (an id switch): the history restarts, there is no robust slope for a second
    it = _feed(
        tr,
        1,
        "vehicle",
        [(183.01, 30.3, 0.08), (183.51, 37.3, 0.08), (184.18, 8.73, 0.2), (184.34, 9.73, 0.2), (184.51, 10.99, 0.2)],
    )
    it.approaching = True
    assert tr.measure(1, 184.51) is None
    assert tr.trusted(it, 184.51, first_t=183.0, u=1.25) == (False, "jump")
    tr.strict = False
    assert tr.trusted(it, 184.51, first_t=183.0, u=1.25) == (False, "jump")  # a jump is withdrawn in either mode


def test_a_jump_of_a_rider_within_its_speed_does_not_break() -> None:
    tr = _trust()
    it = _feed(tr, 1, "rider", [(10.0 + 0.17 * k, 4.0 + 5.0 * 0.17 * k, 0.3 - 0.02 * k) for k in range(8)])
    assert tr.measure(1, it and 10.0 + 0.17 * 7) is not None


def test_a_gap_in_the_samples_is_looked_through_and_trust_is_held() -> None:
    tr = _trust()
    tt = [10.0, 10.17, 10.5, 10.84, 11.0, 11.34]
    it = _feed(tr, 1, "person", [(t, 9.0 - 2.5 * (t - 10.0), 0.1 * 9.0 / (9.0 - 2.5 * (t - 10.0))) for t in tt])
    it.approaching = True
    assert tr.trusted(it, 11.34, first_t=8.0, u=1.25)[0]
    # the track is seen again 0.56 s later (the window lacks points): the trust is kept
    it2 = _mover(1, "person", 4.25, 0.21)
    it2.approaching = True
    tr.observe(it2, 11.9)
    assert tr.trusted(it2, 11.9, first_t=8.0, u=1.25)[0]


def test_vet_withdraws_every_motion_claim_and_the_closing() -> None:
    from engine.motion.own import OwnMotion

    om = OwnMotion({"enabled": True, "trust": CFG})
    om.set_rig(True)
    it = _mover(1, "person", 5.0, 0.2)
    it.moving, it.approaching, it.closing, it.near_pass, it.from_side = True, True, 3.0, True, "left"
    om.observe(it, 10.0)
    assert om.vet(it, 10.0, 9.9, 1.25) == "age"
    # a person stays a mover (no course from an unmeasured closing speed), a rider / vehicle is unmeasured again
    assert (it.moving, it.approaching, it.closing, it.near_pass, it.from_side) == (True, False, None, False, "")
    rd = _mover(3, "rider", 5.0, 0.2)
    rd.moving, rd.approaching, rd.closing = True, True, 3.0
    om.observe(rd, 10.0)
    assert om.vet(rd, 10.0, 9.9, 1.25) == "age" and rd.moving is None and rd.closing is None
    # nothing claimed: nothing to judge
    it2 = _mover(2, "person", 5.0, 0.2)
    it2.moving = False
    assert om.vet(it2, 10.0, 9.9, 1.25) == "" and it2.moving is False


def test_quiet_holds_a_new_unmeasured_rider_but_not_a_near_one() -> None:
    from engine.motion.own import OwnMotion

    om = OwnMotion({"enabled": True, "trust": CFG})
    om.set_rig(True)
    r = _mover(1, "rider", 5.0, 0.3)
    r.steps = 6.0
    assert om.quiet(r, 10.5, first_t=10.0) == "young" and r.speak is False
    near = _mover(2, "rider", 2.0, 0.6)
    near.steps = 2.5
    assert om.quiet(near, 10.5, first_t=10.0) == "" and near.speak is True
    old = _mover(3, "rider", 5.0, 0.3)
    old.steps = 6.0
    assert om.quiet(old, 12.0, first_t=10.0) == ""


def test_quiet_silences_a_rider_that_has_passed() -> None:
    from engine.motion.own import OwnMotion

    om = OwnMotion({"enabled": True, "trust": CFG})
    om.set_rig(True)
    it = None
    for k in range(9):
        it = _mover(1, "rider", 4.0 + 4.0 * 0.17 * k, 0.3)
        om.observe(it, 10.0 + 0.17 * k)
    assert it is not None
    it.moving, it.receding, it.steps = True, True, 8.0
    assert om.quiet(it, 10.0 + 0.17 * 8, first_t=9.0) == "passed" and it.speak is False


@pytest.mark.parametrize("cls", ["person", "vehicle"])
def test_quiet_only_for_riders_and_vehicles_that_are_fast(cls: str) -> None:
    from engine.motion.own import OwnMotion

    om = OwnMotion({"enabled": True, "trust": CFG})
    om.set_rig(True)
    it = _mover(1, cls, 5.0, 0.3)
    it.steps = 6.0
    r = om.quiet(it, 10.5, first_t=10.0)
    assert (r == "young") == (cls == "vehicle")
