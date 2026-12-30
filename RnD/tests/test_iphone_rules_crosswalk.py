"""v26.6.1: crosswalk crossings on iPhone windows (the GoPro twin: ``test_collision_crosswalk`` chest0002 / 4929_review6 blocks).

Windows (behaviour snapshots, plan ``docs/plans/v26.6.1.md``): ``iphone0026_crosswalk`` (0-50 s, one crossing, 39.3-45.2 s; the replay also equals the
Lab's stored events), ``iphone0024_movers`` (55-100 s, two crossings 66.8-75.3 s and 89.1-92.2 s, a two-lane phrase) and ``iphone0014_movers`` (450-495 s,
a short crossing at the window start). Rules: one ``in`` and one ``out`` per crossing, in order, 2-10 s apart (a crossing is held half a second to
enter and 0.7 s to leave), the deep 330 Hz tones (in 0.6 s, out 0.2 s), the tones inside their episode, the spoken landmark."""

from __future__ import annotations

import re

import pytest

from tests.iphone_rules import beeps, lab_events_match, phrases, run, snap, speech, stored_snapshot, tones

NAMES = ("iphone0026_crosswalk", "iphone0024_movers", "iphone0014_movers")


@pytest.mark.parametrize("name", NAMES)
def test_the_window_is_the_stored_snapshot(name):
    _, _, ev = run(name)
    assert snap(ev) == stored_snapshot(name)


@pytest.mark.xfail(reason="v26.6.11: the fixture's stored Lab events (systemEvents) are from v26.6.0; re-capture them from a Lab run on v26.6.11 after the Lab restart (tools/make_fixture.py)", strict=False)
def test_the_window_from_the_run_start_reproduces_the_labs_stored_events():
    replayed, stored = lab_events_match("iphone0026_crosswalk")
    assert replayed and replayed == stored


@pytest.mark.parametrize(
    ("name", "crossings"),
    [
        ("iphone0026_crosswalk", [(39.33, 45.17)]),
        ("iphone0024_movers", [(66.8, 75.3), (89.1, 92.2)]),
        ("iphone0014_movers", [(450.66, 453.16)]),
    ],
)
def test_every_crossing_has_one_in_and_one_out_in_order(name, crossings):
    _, _, ev = run(name)
    ins, outs = beeps(ev, "crosswalk-in"), beeps(ev, "crosswalk-out")
    assert [(round(i["t"], 2), round(o["t"], 2)) for i, o in zip(ins, outs, strict=True)] == crossings
    rows = sorted((e["t"], e["kind"]) for e in ins + outs)
    assert [k for _, k in rows] == ["crosswalk-in", "crosswalk-out"] * len(crossings)


@pytest.mark.parametrize("name", ["iphone0026_crosswalk", "iphone0024_movers"])
def test_a_crossing_lasts_between_2_and_10_seconds(name):
    _, _, ev = run(name)
    for i, o in zip(beeps(ev, "crosswalk-in"), beeps(ev, "crosswalk-out"), strict=True):
        assert 2.0 <= o["t"] - i["t"] <= 10.0


@pytest.mark.parametrize("name", NAMES)
def test_the_tones_are_deep_and_belong_to_their_episode(name):
    _, _, ev = run(name)
    for kind, dur in (("crosswalk-in", 0.6), ("crosswalk-out", 0.2)):
        eps, tn = beeps(ev, kind), tones(ev, kind)
        assert len(tn) == len(eps) >= 1
        for e, t in zip(eps, tn, strict=True):
            assert t["frequencyHz"] == 330.0 and t["pan"] == 0.0 and t["role"] == "feature"
            assert t["durationSeconds"] == pytest.approx(dur, abs=0.01)
            assert e["t"] - 1e-6 <= t["t"] <= e["tEnd"]
    assert {b["text"] for b in beeps(ev, "crosswalk-in")} == {"⇥ crosswalk in · one deep tone"}
    assert {b["text"] for b in beeps(ev, "crosswalk-out")} == {"⇤ crosswalk out · two deep tones"}


@pytest.mark.parametrize("name", NAMES)
def test_the_landmark_phrase_is_a_feature_with_a_clock_and_steps(name):
    _, _, ev = run(name)
    cw = phrases(ev, "crosswalk")
    assert cw
    for e in cw:
        assert e["role"] == "feature"
        assert re.fullmatch(r"crosswalk at [\d: ,a-z]+ in \d+", e["text"]), e["text"]


def test_the_crosswalk_is_announced_before_it_is_entered():
    _, _, ev = run("iphone0026_crosswalk")
    said = [round(e["t"], 2) for e in phrases(ev, "crosswalk at")]
    assert said == [29.07, 44.3]  # v26.7.0: 30.1 -> 29.07 (the run-anchored heading); v26.6.11: 30.1
    assert said[0] < beeps(ev, "crosswalk-in")[0]["t"]


def test_two_lanes_are_one_phrase_and_a_second_item_rides_along_unspoken():
    _, _, ev = run("iphone0024_movers")
    both = [e for e in speech(ev) if e["text"].startswith("crosswalk at 12 and 12:30 in")]
    assert [round(e["t"], 2) for e in both] == [60.93]
    assert both[0]["unspoken"] == "pole at 12:15 in 7" and both[0]["merged"] is True
