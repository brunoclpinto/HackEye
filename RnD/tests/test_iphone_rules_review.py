"""v26.6.1: the reviewed ``iphone0014_review1-5`` under the CURRENT defaults (causal setup, every v26.5 / v26.6.0 rule on).

The five fixtures are the user's own reviews of Chest-left-iphone-0014 (Lab v26.5.6 - v26.5.10, 16 windows, DA2-era depth stored, LiDAR, K lens). The older
modules (``test_collision_v26507`` ... ``v26511_movers``) replay them with the whole-run setup and the then-current rules pinned; this module replays them
with what ships now, so the iPhone side of the reviews stays guarded after the GoPro fixtures are gone (v26.6.2).

What is asserted: the replay equals its **behaviour snapshot** (``tests/fixtures/iphone_rules_snapshots.json``, re-written by ``tools/iphone_snapshot.py`` after an
intended change), and how many of the user's ``correct`` verdicts (speech / beeps within a window, same text within 1 s) the current code still produces -- recorded
(not a goal): the reviewed events are the v26.5 behaviour, 38 of the 100 are the same words today. The reviews' ``incorrect`` / ``remove`` events are not
produced any more, except one remove of review 3 (the floor below)."""

from __future__ import annotations

import json

import pytest

from tests.iphone_rules import run, snap, stored_snapshot
from tests.replay import FIXTURES

REVIEWS = tuple(f"iphone0014_review{i}" for i in range(1, 6))
# per review: (correct verdicts in the windows, still produced today, remove verdicts in the windows, still produced today)
# v26.6.11: review1 3 -> 2, review3 10 -> 6 (and its one removed event is gone), review5 11 -> 8 kept: these windows were analysed at ~6 fps, and the exact
# text / step number of a phrase matches within 1 s only when the same frame is the first to confirm (confirmS, the dt-scaled contact smoothing)
# v26.7.0: the run-anchored ego series (heading / cadence over the whole run so far, as the phone) re-captured: review2 9 -> 10, review3 6 -> 7 (and two
# removed events are produced again), review4 5 -> 7, review5 8 -> 12 kept; review1 is unchanged
KEPT = {
    "iphone0014_review1": (8, 2, 0, 0),
    "iphone0014_review2": (23, 10, 4, 0),
    "iphone0014_review3": (22, 7, 8, 2),
    "iphone0014_review4": (17, 7, 6, 0),
    "iphone0014_review5": (30, 12, 1, 0),
}


@pytest.mark.parametrize(
    ("name", "key"), [(n, w["key"]) for n in REVIEWS for w in json.load(open(FIXTURES / f"{n}.json"))["windows"]]
)
def test_the_review_window_is_the_stored_snapshot(name, key):
    _, doc, ev = run(name, key)
    assert snap(ev) == stored_snapshot(name, key)
    assert doc["settings"]["egoSetup"]["mode"] == "causal"


@pytest.mark.parametrize("name", REVIEWS)
def test_how_much_of_the_reviewed_behaviour_is_still_produced(name):
    meta = json.load(open(FIXTURES / f"{name}.json"))
    rows = []
    for w in meta["windows"]:
        rows += [(r[0], r[3]) for r in stored_snapshot(name, w["key"])["events"]]

    def hits(verdict):
        sel = [
            a
            for a in meta["annotations"]
            if a.get("kind") == "verdict"
            and a["verdict"] == verdict
            and a["event"].get("type") in ("speech", "beeps")
            and any(w["start"] <= a["t"] < w["end"] for w in meta["windows"])
        ]
        return len(sel), sum(any(abs(t - a["event"]["t"]) <= 1.0 and txt == a["event"]["text"] for t, txt in rows) for a in sel)

    assert (*hits("correct"), *hits("remove")) == KEPT[name]
