"""v26.5.9 (W2): reviews 3 + 4 of Chest-left-iphone-0014 -- mover direction you can trust and one notification per object (plan
``docs/plans/v26.5.9.md`` W2, fixtures ``iphone0014_review3`` / ``iphone0014_review4``)."""

# ruff: noqa: E501
from __future__ import annotations

import pytest

from tests.replay import replay


def _events(name: str, window: str) -> list[dict]:
    return [e for e in replay(name, window)[2]["events"] if e.get("type") in ("speech", "beeps")]


def _near(events: list[dict], t: float, words: tuple[str, ...], w: float = 0.7) -> list[dict]:
    return [e for e in events if abs(e["t"] - t) <= w and all(x in e["text"] for x in words)]


@pytest.fixture(scope="module")
def r4w2():
    return _events("iphone0014_review4", "w2")


@pytest.fixture(scope="module")
def r3w3():
    return _events("iphone0014_review3", "w3")


@pytest.fixture(scope="module")
def r3w4():
    return _events("iphone0014_review3", "w4")


def test_the_cyclist_at_135_s_is_not_spoken_and_does_not_move_away_twice(r4w2):
    assert not [
        e for e in r4w2 if e["type"] == "speech" and "cyclist" in e["text"]
    ]  # review 4: 135.17 + 136.34 removed


def test_the_vehicle_of_184_s_is_not_approaching(r3w3):
    assert not [
        e for e in r3w3 if "vehicle" in e["text"]
    ]  # review 3: 184.34 removed (distance 37.3 -> 8.7 m: an id switch)


def test_the_person_beside_the_path_at_180_s_is_not_spoken(r3w3):
    assert not _near(r3w3, 180.18, ("person at 1:30",), 0.3)  # review 3: 180.18 removed: "could be a beep though"
    assert _near(
        r3w3, 180.7, ("beeps", "person"), 0.3
    )  # ... and the beep comes (a person walking into the lane within 2 s is still said, in 2 steps, at 180.5)


def test_no_person_is_approaching_at_230_s(r3w4):
    assert not [
        e for e in r3w4 if "approaching" in e["text"]
    ]  # review 3: 230.01 incorrect (the 230.18 beep, correct, depends on W1's far distances)
