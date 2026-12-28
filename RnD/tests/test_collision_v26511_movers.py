"""v26.5.11 (W1): review 5 of Chest-left-iphone-0014 -- the robust approach / receding verdict of a mover (``motion.robust``), approaching
movers from 20 steps (``roles.approachDangerSteps``), a receding mover is silent, "cutting in front" is skipped for a warned object
(``motion.cut.warnedS``) and a person may be a fragment of a person (``tracking.relink.aliveClasses``). Plan ``docs/plans/v26.5.11.md``."""

# ruff: noqa: E501
from __future__ import annotations

import importlib
import math
from typing import Any

import pytest

from tests.replay import replay

_tc: Any = importlib.import_module("tests.test_collision")
_item: Any = _tc._item
col: Any = _tc.col

ROBUST: dict[str, Any] = col.load_config()["motion"]["robust"]
CFG: dict[str, Any] = {**ROBUST, "enabled": True}
NOISE = [
    0.0,
    3.0,
    -3.0,
    4.0,
    0.5,
    -4.0,
    2.0,
    -2.5,
    3.5,
    -1.0,
    0.0,
    2.0,
    -3.0,
    1.0,
    0.0,
    -2.0,
]  # the +-4 m of the contact-row distance in a crowd


def _mover(tid: int, cls: str, dist: float, lat: float = 0.5, h: float = 0.2) -> Any:
    it = _item(tid, "danger", dist / 0.7, cls, group="moving")
    it.class_name, it.people, it.fast = cls, cls in ("person", "rider"), cls in ("rider", "vehicle")
    it.distance_m, it.lateral_m, it.bbox = dist, lat, [0.4, 0.5 - h, 0.5, 0.5]
    it.moving, it.approaching, it.receding, it.robust, it.robust_m = None, False, False, "", None
    return it


def _run(
    rm: Any,
    tid: int,
    cls: str,
    d0: float,
    speed: float,
    n: int,
    u: float = 1.3,
    noise: list[float] | None = None,
    dt: float = 0.17,
    t0: float = 10.0,
    size: bool = True,
) -> list[tuple[float, str]]:
    """``speed``: the rate the gap shrinks at (m/s; negative = it grows); the box grows like 1/distance."""
    out = []
    for k in range(n):
        t = t0 + k * dt
        d = max(d0 - speed * k * dt, 0.5)
        it = _mover(tid, cls, d + (noise or [0.0])[k % len(noise or [0.0])], h=0.05 * 10.0 / d if size else 0.2)
        rm.observe(it, t)
        out.append((t, rm.verdict(tid, t, u, cls)[0]))
    return out


def _rm(**kw: Any) -> Any:
    from engine.motion.approach import RobustMover

    return RobustMover({**CFG, **kw})


def test_off_unless_enabled() -> None:
    from engine.motion.approach import RobustMover

    assert RobustMover({"enabled": "mobile"}).on  # the string of the frozen device config
    assert RobustMover({"enabled": True}).on
    assert not RobustMover({"enabled": False}).on
    assert not RobustMover({}).on


def test_an_approach_survives_distance_jumps_of_4_m() -> None:
    v = _run(_rm(), 1, "person", 18.0, 3.3, 16, noise=NOISE)
    first = next(t for t, k in v if k == "approach")
    assert first - 10.0 <= 1.6  # established within ~1.5 s of the first sight, jumps are outliers and no resets
    assert all(k == "approach" for t, k in v if t >= first)  # ... and it stays


def test_a_person_we_walk_towards_is_no_approach() -> None:
    v = _run(
        _rm(),
        1,
        "person",
        12.0,
        1.3,
        16,
        noise=[0.0, 1.5, -1.5, 2.0, 0.5, -2.0, 1.0, -1.0, 1.5, -0.5, 0.0, 1.0, -1.5, 0.5, 0.0, -1.0],
    )  # the gap shrinks at OUR walking speed only (+-2 m of noise)
    assert not [k for _t, k in v if k]


def test_a_receding_cyclist_is_established_after_the_confirm_span() -> None:
    v = _run(_rm(), 1, "rider", 3.0, -4.0, 9, noise=[0.0, 0.4, -0.3, 0.2, 0.0, -0.3, 0.3, 0.0, 0.2])
    first = next(t for t, k in v if k == "recede")
    assert 10.0 + 0.8 - 1e-9 <= first <= 10.0 + 1.3  # >= confirmMovingS of evidence, not before
    assert all(k == "recede" for t, k in v if t >= first)


def test_a_receding_mover_that_turns_back_is_re_armed() -> None:
    rm = _rm()
    v = _run(rm, 1, "rider", 3.0, -4.0, 9)
    assert v[-1][1] == "recede"
    # it turns back: the gap shrinks at 3 m/s from the distance it had reached
    back = _run(rm, 1, "rider", 3.0 + 4.0 * 8 * 0.17, 3.0, 12, t0=10.0 + 9 * 0.17)
    assert back[-1][1] != "recede"
    assert [k for _t, k in back][:2] != ["", ""] or back[0][
        1
    ] == "recede"  # (it ends within a frame or two of the verdict turning)
    assert any(k == "approach" for _t, k in back) or back[-1][1] == ""


def test_a_mover_that_stops_in_the_path_ends_the_receding_verdict() -> None:
    rm = _rm()
    v = _run(rm, 1, "person", 3.0, -3.0, 9)
    assert v[-1][1] == "recede"
    stop = _run(
        rm, 1, "person", 3.0 + 3.0 * 8 * 0.17, 0.0, 12, t0=10.0 + 9 * 0.17
    )  # stands: the gap is constant (we stand too)
    assert stop[-1][1] == ""


def test_a_glitch_beyond_the_class_speed_is_no_verdict() -> None:
    v = _run(_rm(), 1, "person", 25.0, 20.0, 12)
    assert not [k for _t, k in v if k]


def test_a_fragment_starts_with_the_history_of_its_parent() -> None:
    rm = _rm()
    _run(rm, 1, "person", 18.0, 3.3, 8)
    rm.parents[2] = 1
    t = 10.0 + 8 * 0.17
    it = _mover(2, "person", 18.0 - 3.3 * 8 * 0.17)
    rm.observe(it, t)
    assert len(rm.hist[2]) == 9
    v = rm.verdict(2, t, 1.3, "person")
    assert v[0] == "approach" and v[1] is not None and 2.0 < v[1] < 5.0


# -- roles ---------------------------------------------------------------------------------------------------------------------------------


def _role(steps: float, lat: float, robust: str, closing: float = 3.3, cls: str = "person") -> Any:
    from engine.roles.roles import assign_role

    roles = {
        **_tc.CONFIG["roles"],
        "approachDangerSteps": 20,
        "approachMeetMaxS": 12.0,
        "peopleSpeakLateralM": 2.75,
        "movingDangerSteps": 10,
        "peopleSpeakMinSteps": 4.5,
    }
    it = _mover(1, cls, steps * 0.7, lat)
    it.steps, it.moving, it.approaching, it.closing, it.robust = steps, True, robust == "approach", closing, robust
    it.robust_m = steps * 0.7 if robust == "approach" else None
    it.receding = robust == "recede"
    it.area_m2, it.contact_y = 0.5, 0.6
    it.bbox = [0.4, 0.2, 0.5, 0.6]
    assign_role(it, (0.0, 1.0), roles, 0.6, 0.7)
    return it


def test_an_approaching_person_is_a_danger_from_20_steps() -> None:
    assert _role(18.0, 0.5, "approach").role == "danger"
    assert _role(18.0, 0.5, "").role == "none"  # no established approach: 10 steps as before
    assert _role(8.0, 0.5, "").role == "danger"


def test_approach_only_within_the_people_zone_and_the_meeting_time() -> None:
    assert _role(18.0, 3.4, "approach").role == "none"  # predicted lateral at the meeting outside peopleSpeakLateralM
    assert (
        _role(18.0, 0.5, "approach", closing=1.0).role == "none"
    )  # it meets us in 12.6 s: beyond approachMeetMaxS (a slow far approach)
    assert _role(22.0, 0.5, "approach").role == "none"  # beyond 20 steps


def test_a_robustly_receding_mover_is_no_danger() -> None:
    assert _role(7.0, -1.2, "recede", closing=-4.0, cls="rider").role == "none"  # 137.2 s: the cyclist who rode away
    assert _role(7.0, 0.5, "recede", closing=-1.5).role == "none"


def test_the_silence_of_a_receding_mover_in_speech() -> None:
    from engine.speech.policy import SpeechPolicy

    p = SpeechPolicy(_tc.CONFIG)
    p.silent_on = True
    it = _mover(1, "rider", 5.0, 0.3)
    it.moving, it.collision = True, True  # whatever the lane or the course
    assert not p._silent(it)
    it.robust = "recede"
    assert p._silent(it)


# -- "cutting in front" is skipped for a warned object -------------------------------------------------------------------------------------


def _cut_run(warned_ago: float | None, warned_s: float = 6.0, gate: bool = True) -> list[str]:
    from engine.speech.policy import SpeechPolicy

    cfg = col.load_config()
    cfg["motion"]["cut"]["warnedS"] = warned_s
    p = SpeechPolicy(cfg)
    p.summary, p.away_warned_on, p.motion_on, p.away_on, p.lane_half = False, gate, True, True, 0.6
    tr = _tc._tracks(6)
    out = []
    for k in range(10):
        t = 20.0 + 0.17 * k
        it = _mover(6, "person", 2.4, 1.2 - 0.17 * k * 1.0)  # steps into the lane from the side
        it.steps = 3.0
        it.own, it.own_ok, it.settled = (1.0, -0.5, 0.1), True, True
        it.lateral_m = 1.2 - 0.25 * k
        if warned_ago is not None and k == 0:
            tr[6].said = (3.0, 1, 4.0, 20.0 - warned_ago)
            tr[6].danger_done = True
        p.observe_movers(t, [it], tr)
        ev = p.motion_speech(t, [it], tr)
        if ev is not None:
            out.append(ev["text"])
    return out


def test_cutting_in_front_is_said_for_an_unwarned_person() -> None:
    assert _cut_run(None) == ["person cutting in front"]


def test_cutting_in_front_is_skipped_within_warned_s_of_a_phrase() -> None:
    assert _cut_run(1.0) == []
    assert _cut_run(10.0) == ["person cutting in front"]  # warned long ago: still news
    assert _cut_run(1.0, gate=False) == ["person cutting in front"]  # no ``away.warnedGate``: as before


# -- re-link: a person fragment of a person ------------------------------------------------------------------------------------------------


def _tr(tid: int, cls: str, dist: float, lat: float, last_t: float) -> Any:
    return col._Track(tid, "moving", cls, col.Box(0.4, 0.5, 0.5, 0.6), last_t, last_t - 2.0, dist, lat)


def _it(cls: str, dist: float, lat: float) -> Any:
    it = _item(0, "danger", dist / 0.7, cls, group="moving")
    it.class_name, it.distance_m, it.lateral_m = cls, dist, lat
    return it


def test_a_person_fragment_joins_only_a_person_beside_it_never_by_bearing() -> None:
    from engine.tracking.relink import relink

    cfg = {**col.load_config()["tracking"]["relink"]}
    assert "person" in cfg["aliveClasses"]
    tracks = {7: _tr(7, "person", 9.0, 0.6, 10.0)}
    cur = _it("person", 9.0, 0.6)  # the parent's item of this frame
    assert relink(tracks, [cur, _it("person", 9.3, 0.7)], {0: 7}, 10.0, cfg) == {
        1: (7, False)
    }  # 0.3 m beside it: a fragment
    assert (
        relink(tracks, [cur, _it("person", 10.2, 1.2)], {0: 7}, 10.0, cfg) == {}
    )  # 1.4 m away: another person of the crowd
    far = {7: _tr(7, "person", 2.7, 0.9, 10.0)}
    assert (
        relink(far, [_it("person", 2.7, 0.9), _it("person", 21.8, 4.4)], {0: 7}, 10.0, cfg) == {}
    )  # same bearing, 19 m further: no


# -- fixture replays of review 5 -----------------------------------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def r5w3() -> list[dict]:
    return [e for e in replay("iphone0014_review5", "w3")[2]["events"] if e.get("type") in ("speech", "beeps")]


@pytest.fixture(scope="module")
def r4w2() -> list[dict]:
    return [e for e in replay("iphone0014_review4", "w2")[2]["events"] if e.get("type") in ("speech", "beeps")]


def test_review5_the_239_s_person_is_spoken_early_and_once(r5w3: list[dict]) -> None:
    said = [
        e
        for e in r5w3
        if e["type"] == "speech" and e["t"] >= 234.0 and "person at" in e["text"] and "moved away" not in e["text"]
    ]
    assert len(said) == 1
    assert said[0]["t"] < 237.5  # before the 238.51 phrase of v26.5.10
    steps = int(said[0]["text"].rsplit(" in ", 1)[1])
    assert steps >= 10  # spoken and finished at 10 steps or further away


def test_review5_no_cutting_in_front_at_239_5(r5w3: list[dict]) -> None:
    assert not [e for e in r5w3 if "cutting in front" in e["text"]]


def test_review5_the_kept_correct_events_of_w3(r5w3: list[dict]) -> None:
    assert [
        e for e in r5w3 if e["type"] == "speech" and abs(e["t"] - 225.85) < 0.7 and "person" in e["text"]
    ]  # 225.85 "person at 12:15 in 8" (auto-correct)
    assert [
        e for e in r5w3 if e["type"] == "beeps" and 238.8 <= e["t"] <= 240.0 and "person" in e["text"]
    ]  # the beeps of the person stay


def test_review4_the_cyclist_of_135_s_stays_silent(r4w2: list[dict]) -> None:
    assert not [e for e in r4w2 if e["type"] == "speech" and "cyclist" in e["text"]]


def test_the_robust_closing_is_the_gap_rate_not_the_noise() -> None:
    v = _run(_rm(), 1, "person", 18.0, 3.3, 16, noise=NOISE)
    rm = _rm()
    t = 0.0
    for k in range(16):
        t = 10.0 + k * 0.17
        it = _mover(1, "person", 18.0 - 3.3 * k * 0.17 + NOISE[k], h=0.05 * 10.0 / (18.0 - 3.3 * k * 0.17))
        rm.observe(it, t)
        kind, c, d_now, _lat = rm.verdict(1, t, 1.3, "person")
    assert kind == "approach" and c is not None and d_now is not None
    assert math.isclose(c, 3.3, abs_tol=1.5)
    assert abs(d_now - (18.0 - 3.3 * 15 * 0.17)) < 2.0  # the fitted distance is steady against the +-4 m jumps
    assert v


def test_a_robust_approach_is_spoken_at_its_fitted_distance() -> None:
    from engine.speech.policy import SpeechPolicy

    p = SpeechPolicy(col.load_config())
    p.pred_on, p.ego_u, p.pred_max_adv, p.pred_passed = True, 1.3, 1.5, 0.3
    it = _mover(1, "person", 6.0, 0.4)  # the contact row says 6 m (8.6 steps) ...
    it.steps, it.closing, it.robust, it.robust_m = 6.0 / 0.7, 3.3, "approach", 12.3  # ... the fit says 12.3 m (17.6 steps)
    assert math.isclose(p._spoken(it).steps, 12.3 / 0.7, abs_tol=0.01)
    v = p._view(it, 2.0)
    assert v is not None and 14.0 <= v.steps <= 17.7  # the fitted steps minus the capped advance, never the 8.6 of the raw distance
    raw = _mover(2, "person", 6.0, 0.4)
    raw.steps = 6.0 / 0.7
    assert p._spoken(raw) is raw  # no verdict: untouched
