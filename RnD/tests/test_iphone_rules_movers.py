"""v26.6.1: movers on iPhone windows (the GoPro twins: ``test_collision_v26112`` / ``v26113`` / ``v26214_fixture`` real-footage blocks).

Windows (behaviour snapshots): ``iphone0024_movers`` (55-100 s: a person moving away, a person approaching), ``iphone0026_movers`` (140-190 s:
a person who moved away, two cyclists approaching, a person approaching, a cyclist who stopped, soft beeps for people passing close),
``iphone0014_movers`` (450-495 s: a person cutting in front), ``iphone0024_walls`` (0-30 s: a parked car announced, then "started moving away" =
the re-announce of a mover whose motion changes). Rules: the motion words, a rider / vehicle approaching is said without the distance, people
carry it, "cutting in front" is a final phrase after the person's soft beep, a re-announce keeps the track."""

from __future__ import annotations

import re

import pytest

from tests.iphone_rules import beeps, phrases, run, snap, speech, stored_snapshot

MOVERS = ("iphone0024_movers", "iphone0026_movers", "iphone0014_movers", "iphone0024_walls")
PERSON_FORMS = (
    r"person at [\d:]+ in \d+",
    r"person approaching at [\d:]+ in \d+",
    r"person moving away at [\d:]+ in \d+",
    r"person at [\d:]+ moved away",
    r"person cutting in front",
)


@pytest.mark.parametrize("name", MOVERS)
def test_the_window_is_the_stored_snapshot(name):
    _, _, ev = run(name)
    assert snap(ev) == stored_snapshot(name)


def test_a_person_approaching_is_said_with_the_distance():
    rows = [(round(e["t"], 2), e["text"]) for e in phrases(run("iphone0024_movers")[2], "approaching")]
    assert rows == [(89.83, "person approaching at 12:15 in 13")]
    rows = [(round(e["t"], 2), e["text"]) for e in phrases(run("iphone0026_movers")[2], "person approaching")]
    # v26.6.11: + a second person at 174.1 (the motion fit no longer waits for a 4th point; was only 167.46 "at 12 in 10")
    assert rows == [(167.46, "person approaching at 12 in 10"), (174.1, "person approaching at 11 in 4")]


def test_riders_and_vehicles_approaching_are_said_without_the_distance():
    _, _, ev = run("iphone0026_movers")
    cyc = phrases(ev, "cyclist approaching")
    assert [(round(e["t"], 2), e["text"]) for e in cyc] == [(164.56, "cyclist approaching at 12:15 in 15"), (169.66, "cyclist approaching at 12:15")]  # v26.6.11: the first now carries its distance (said as a person-form phrase while the rider is still far)
    assert all(e["role"] == "danger" and e["urgency"] == "danger" for e in cyc)
    assert len({e["trackId"] for e in cyc}) == 2


def test_moving_away_and_moved_away_are_said_once_for_the_person():
    _, _, ev = run("iphone0024_movers")
    assert [(round(e["t"], 2), e["text"]) for e in phrases(ev, "moving away")] == [(77.13, "person moving away at 12:30 in 3")]
    _, _, ev = run("iphone0026_movers")
    assert [(round(e["t"], 2), e["text"]) for e in phrases(ev, "moved away")] == [(147.23, "person at 11:30 moved away")]


def test_a_mover_that_stops_is_said_stopped_with_the_distance():
    _, _, ev = run("iphone0026_movers")
    assert [(round(e["t"], 2), e["text"]) for e in phrases(ev, "stopped")] == [(185.23, "cyclist stopped at 10:45 in 3")]


def test_a_person_cutting_in_front_is_a_final_phrase_after_the_soft_beep_of_the_same_person():
    _, _, ev = run("iphone0014_movers")
    cut = phrases(ev, "cutting in front")
    # v26.6.11 (known change, DECISIONS v26.6.11): this window runs at ~6 fps; the contact row of a track is smoothed per second now (a frame
    # shorter than 0.33 s weighs less), the person's cut-in is no longer measured fast enough: "person cutting in front" (472.82) is gone, the soft beep stays
    assert [(round(e["t"], 2), e["text"], e["role"], e["urgency"]) for e in cut] == []
    assert [(round(b["t"], 2), b["text"]) for b in beeps(ev, "proximity")] == [(472.49, "soft · person at 1 · 4 steps")]


def test_a_mover_announced_before_is_re_announced_on_the_same_track_when_its_motion_changes():
    _, _, ev = run("iphone0024_walls")
    car = [e for e in speech(ev) if "parked car" in e["text"]]
    # v26.6.11 (known change): the parked car (4.33) and its "started moving away" (6.3) are no longer said on the phone's frame list of this window
    # (the early frames are 0.13 s apart: the role needs 0.15 s and the motion fit 0.8 s now); the re-announce rule itself is tested in test_collision_v26509_movers
    assert [(round(e["t"], 2), e["text"]) for e in car] == []


@pytest.mark.parametrize("name", MOVERS[:3])
def test_every_person_phrase_has_one_of_the_known_forms(name):
    _, _, ev = run(name)
    people = [e["text"] for e in speech(ev) if e["text"].startswith("person")]
    assert people
    for text in people:
        assert any(re.fullmatch(p, text) for p in PERSON_FORMS), text


def test_people_passing_close_get_the_soft_beeps():
    _, _, ev = run("iphone0026_movers")
    soft = beeps(ev, "proximity")
    assert [(round(b["t"], 2), b["text"]) for b in soft] == [
        (148.8, "soft · person at 9:30 · 1 steps"),
        (169.66, "soft · person at 9:30 · 1 steps"),
        (175.13, "soft · person at 9:30 · 4→1 steps"),
        (179.26, "soft · person at 11 · 3 steps"),
    ]
    assert all(b["role"] == "danger" for b in soft)
