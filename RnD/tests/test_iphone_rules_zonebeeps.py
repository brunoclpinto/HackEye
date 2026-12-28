"""v26.6.1: collision-zone beeps on iPhone windows (the GoPro twins: ``test_collision_v26112`` beeps block, ``test_collision_v26113`` / ``v26213`` beep tests, review blocks of ``test_collision_regression``).

Parking-sensor beeps (``beeps`` episodes + their ``tone`` events): they start within 5 steps and count down ("5->4 steps"), only for a real danger item with a track,
and the soft ``proximity`` chirp is the person passing close. Windows: the five snapshots of ``tests/iphone_rules.WINDOWS``."""

from __future__ import annotations

import re

import pytest

from tests.iphone_rules import WINDOWS, beeps, run, snap, stored_snapshot, tones

COLLISION = ("collision-left", "collision-center", "collision-right")
TEXT = re.compile(r"beeps · (left|center|right) · ([\w -]+) at ([\d:]+) · (\d+)(?:→(\d+))? steps")
SOFT = re.compile(r"soft · ([\w -]+) at ([\d:]+) · (\d+)(?:→(\d+))? steps")


@pytest.mark.parametrize("name", list(WINDOWS))
def test_the_window_is_the_stored_snapshot(name):
    _, _, ev = run(name)
    assert snap(ev) == stored_snapshot(name)


@pytest.mark.xfail(reason="v26.6.11: the fixture's stored Lab events (systemEvents) are from v26.6.0; re-capture them from a Lab run on v26.6.11 after the Lab restart (tools/make_fixture.py)", strict=False)
def test_the_window_from_the_run_start_reproduces_the_labs_beeps_and_tones():
    from tests.iphone_rules import lab_events_match

    replayed, stored = lab_events_match("iphone0026_crosswalk")
    assert [r for r in replayed if r[1] == "beeps"] == [r for r in stored if r[1] == "beeps"]
    assert len([r for r in replayed if r[1] == "beeps"]) == 27


@pytest.mark.parametrize("name", list(WINDOWS))
def test_a_zone_episode_starts_within_5_steps_and_counts_down(name):
    _, _, ev = run(name)
    rows = beeps(ev, *COLLISION)
    assert rows
    for b in rows:
        m = TEXT.fullmatch(b["text"])
        assert m, b["text"]
        first, last = int(m.group(4)), int(m.group(5) or m.group(4))
        assert 1 <= last <= first <= 5, b["text"]
        assert b["role"] == "danger" and b["tEnd"] > b["t"]


@pytest.mark.parametrize("name", list(WINDOWS))
def test_the_soft_chirp_is_for_a_person_or_thing_passing_close_within_6_steps(name):
    _, _, ev = run(name)
    for b in beeps(ev, "proximity"):
        m = SOFT.fullmatch(b["text"])
        assert m, b["text"]
        assert int(m.group(3)) <= 6


@pytest.mark.parametrize("name", list(WINDOWS))
def test_the_tones_of_an_episode_run_from_its_start_to_its_end_in_time_order(name):
    _, _, ev = run(name)
    eps = beeps(ev)
    tn = tones(ev)
    assert [t["t"] for t in tn] == sorted(t["t"] for t in tn)
    for e in eps:
        mine = [t for t in tn if t["kind"] == e["kind"] and e["t"] - 1e-6 <= t["t"] <= e["tEnd"] + 1e-3]
        assert mine, e["text"]
        if e["kind"] in COLLISION or e["kind"] == "proximity":
            assert abs(mine[0]["t"] - e["t"]) < 1e-3


@pytest.mark.parametrize("name", list(WINDOWS))
def test_a_collision_tone_is_a_short_beep(name):
    _, _, ev = run(name)
    for t in tones(ev, *COLLISION, "proximity"):
        assert 0.0 < t["durationSeconds"] <= 0.75, t
        assert t["role"] == "danger" and t["urgency"] in ("danger", "final", "none"), t
