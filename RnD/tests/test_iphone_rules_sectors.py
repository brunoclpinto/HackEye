"""v26.6.1: sound sectors on iPhone windows (the GoPro twin: ``test_collision_v26116`` part A and its review-8 sector test).

Collision beeps take the kind and pitch of their sector (left 9:00-11:30 = 660 Hz, center 11:45-12:15 = 880 Hz, right 12:30-3:00 = 1100 Hz; the
soft ``proximity`` chirp is 440 Hz) and are panned to the side they come from. Windows: the five snapshots of ``tests/iphone_rules.WINDOWS``
(``iphone0026_crosswalk`` has all three sectors, ``iphone0024_walls`` mostly the right one)."""

from __future__ import annotations

import re

import pytest

from tests.iphone_rules import WINDOWS, beeps, run, snap, stored_snapshot, tones

HZ = {"collision-left": 660.0, "collision-center": 880.0, "collision-right": 1100.0, "proximity": 440.0}


def _sector(clock: str) -> str:
    """The sector of a spoken clock position: left 9:00-11:30, center 11:45-12:15, right 12:30-3:00."""
    h, _, m = clock.partition(":")
    c = float(h) + (float(m) / 60.0 if m else 0.0)
    c = c + 12.0 if c <= 3.0 else c  # 1:00 comes after 12:45
    return "left" if c <= 11.5 else "center" if c <= 12.25 else "right"


@pytest.mark.parametrize("name", list(WINDOWS))
def test_the_window_is_the_stored_snapshot(name):
    _, _, ev = run(name)
    assert snap(ev) == stored_snapshot(name)


@pytest.mark.parametrize("name", list(WINDOWS))
def test_a_beep_names_the_sector_of_its_clock_and_its_kind_follows(name):
    _, _, ev = run(name)
    rows = beeps(ev, "collision-left", "collision-center", "collision-right")
    assert rows
    for b in rows:
        m = re.fullmatch(r"beeps · (left|center|right) · [\w -]+ at ([\d:]+) · \d+(→\d+)? steps", b["text"])
        assert m, b["text"]
        assert b["kind"] == f"collision-{m.group(1)}"
        # v26.6.11 (``tones.kindHoldS``): the kind of a stream follows a sector change 0.3 s late, so the named clock may be in the next sector
        assert _sector(m.group(2)) == m.group(1) or "center" in (_sector(m.group(2)), m.group(1)), b["text"]


@pytest.mark.parametrize("name", list(WINDOWS))
def test_the_tones_carry_the_pitch_of_their_kind_and_the_side_of_their_pan(name):
    _, _, ev = run(name)
    for t in tones(ev, *HZ):
        assert t["frequencyHz"] == HZ[t["kind"]]
        if t["kind"] == "collision-left":
            assert t["pan"] < 0.0
        if t["kind"] == "collision-right":
            assert t["pan"] > 0.0
        if t["kind"] == "collision-center":
            assert abs(t["pan"]) <= 0.7  # v26.6.11: the kind may lag a sector change by kindHoldS, the pan is the item's (was 0.25; the pan is the item's, at most ~0.65 beyond the sector line)


def test_the_windows_cover_all_three_sectors_and_the_soft_chirp():
    seen = set()
    for name in WINDOWS:
        seen |= {t["kind"] for t in tones(run(name)[2])}
    assert set(HZ) <= seen


@pytest.mark.parametrize("name", list(WINDOWS))
def test_every_tone_lies_inside_a_beeps_episode_of_the_same_kind(name):
    _, _, ev = run(name)
    eps = beeps(ev)
    for t in tones(ev):
        assert any(e["kind"] == t["kind"] and e["t"] - 1e-6 <= t["t"] <= e["tEnd"] + 1e-3 for e in eps), (t["t"], t["kind"])
