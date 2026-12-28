"""v26.6.1: shared helpers of the iPhone rule windows (``tests/test_iphone_rules_*.py``, plan ``docs/plans/v26.6.1.md``).

Each fixture is a window of a phone walk cut from a Lab run (``tools/make_fixture.py ... --lidar --no-arkit --depth-profile``): the grids,
depth, LiDAR and cutoffs of the window frames and the motion / sensors of the recording from its start. ``replay`` runs it through the
CURRENT default code (causal setup, the phone's workflow) the way the Lab's collision pass does.

A **snapshot** (``tests/fixtures/iphone_rules_snapshots.json``, written by ``tools/iphone_snapshot.py``) is what that replay produced when the
fixture was made: the spoken phrases / beeps and the tones. An unreviewed window is a behaviour snapshot (drift detection, not truth): the
tests compare the replay with it exactly and add the rule asserts of each area on top. A window that starts at the run start MAY also
reproduce the Lab's stored events (``systemEvents``; ``WINDOWS[..]["labExact"]``); a mid-run window does not (the tracker, the world map and
the speech state of the earlier part of the walk are missing), so that comparison is only made where it holds."""

from __future__ import annotations

import json
from functools import lru_cache
from typing import Any

from tests.replay import FIXTURES, replay

SNAPSHOTS = FIXTURES / "iphone_rules_snapshots.json"

# the windows: fixture -> source recording / Lab run / window; ``labExact``: the replay reproduces the Lab's stored events of the window exactly
# (true for 0026_crosswalk only; the others start mid-run, or build their world map from a window the Lab's pass saw continue). Documentation of
# ``tools/make_fixture.py`` calls in docs/plans/v26.6.1.md; tools/iphone_snapshot.py and the tests read it.
WINDOWS: dict[str, dict[str, Any]] = {
    "iphone0026_crosswalk": {"rec": "Chest-right-iphone-0026", "run": "467f13aa366e", "start": 0.0, "end": 50.0, "labExact": True},
    "iphone0024_walls": {"rec": "Chest-left-iphone-0024", "run": "569dbdb413d0", "start": 0.0, "end": 30.0, "labExact": False},
    "iphone0024_movers": {"rec": "Chest-left-iphone-0024", "run": "569dbdb413d0", "start": 55.0, "end": 100.0, "labExact": False},
    "iphone0026_movers": {"rec": "Chest-right-iphone-0026", "run": "467f13aa366e", "start": 140.0, "end": 190.0, "labExact": False},
    "iphone0014_movers": {"rec": "Chest-left-iphone-0014", "run": "657a75ff3253", "start": 450.0, "end": 495.0, "labExact": False},
}


@lru_cache(maxsize=None)
def run(name: str, window: str = "w0") -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """(meta, hazards doc, events doc) of one fixture window under the current defaults; cached for the whole test session."""
    return replay(name, window=window)


def snap(ev: dict[str, Any]) -> dict[str, Any]:
    """The compact, comparable form of an events doc: speech / beeps rows ``[t, type, role, text, unspoken]`` and tone rows ``[t, kind]``."""
    rows = [
        [round(e["t"], 2), e["type"], e.get("role", ""), e["text"], e.get("unspoken", "")]
        for e in ev["events"]
        if e["type"] != "tone"
    ]
    tones = [[round(e["t"], 2), e["kind"]] for e in ev["events"] if e["type"] == "tone"]
    return {"events": rows, "tones": tones}


@lru_cache(maxsize=None)
def stored_snapshot(name: str, window: str = "w0") -> dict[str, Any]:
    with open(SNAPSHOTS) as f:
        doc: dict[str, Any] = json.load(f)
    return doc[f"{name}/{window}"]  # type: ignore[no-any-return]


def speech(ev: dict[str, Any]) -> list[dict[str, Any]]:
    return [e for e in ev["events"] if e["type"] == "speech"]


def beeps(ev: dict[str, Any], *kinds: str) -> list[dict[str, Any]]:
    return [e for e in ev["events"] if e["type"] == "beeps" and (not kinds or e["kind"] in kinds)]


def tones(ev: dict[str, Any], *kinds: str) -> list[dict[str, Any]]:
    return [e for e in ev["events"] if e["type"] == "tone" and (not kinds or e["kind"] in kinds)]


def phrases(ev: dict[str, Any], word: str) -> list[dict[str, Any]]:
    """Spoken rows (``text`` = what the phone says) that contain ``word``."""
    return [e for e in speech(ev) if word in e["text"]]


def lab_events_match(name: str) -> tuple[list[Any], list[Any]]:
    """(replayed, stored) speech / beeps rows ``(t, type, text)`` inside the window: equal for a window that starts at the run start."""
    meta, _doc, ev = run(name)
    w = meta["windows"][0]
    lo, hi = w["start"], w["end"]

    def rows(events: list[dict[str, Any]]) -> list[Any]:
        return sorted((round(e["t"], 2), e["type"], e["text"]) for e in events if e["type"] != "tone" and lo <= e["t"] < hi)

    return rows(ev["events"]), rows(meta["systemEvents"])
