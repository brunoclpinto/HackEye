"""v26.5.20 addendum: pure helpers of ``tools/ab/nearwarn.py`` (peer ranking, near / far counts) and ``tools/ab/reviewscore.py`` (event matching)."""

from __future__ import annotations

import sys
from pathlib import Path

_root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(_root / "tools"), str(_root / "tools" / "ab")]

import nearwarn as nw  # noqa: E402
import reviewscore as rs  # noqa: E402


def test_count_splits_missed_late_and_mean() -> None:
    cost = {("a", 1): 0.0, ("a", 2): 1.5, ("a", 3): nw.MISS, ("a", 4): 0.0}
    c = nw.count(cost, {("a", 1), ("a", 2), ("a", 3)})
    assert (c["n"], c["missed"], c["late"]) == (3, 1, 1)
    assert abs(c["mean"] - (0 + 1.5 + nw.MISS) / 3) < 1e-3


def test_rank_tie_and_winner() -> None:
    means = {"current": 1.0, "hkm-depth": 1.2, "hkm-depth-plane": 3.0}
    diffs = {("hkm-depth", "current"): {"ci": [-0.1, 0.5]}, ("hkm-depth-plane", "current"): {"ci": [1.0, 3.0]}}
    rk = nw.rank(means, diffs)
    assert rk["best"] == "current" and rk["within"] == ["current", "hkm-depth"]
    assert nw.label_of(rk) == "tie DA2=hkm"
    diffs[("hkm-depth", "current")] = {"ci": [0.1, 0.5]}
    assert nw.label_of(nw.rank(means, diffs)) == "DA2"


def test_review_phrases_and_matching() -> None:
    beep = {"t": 10.0, "type": "beeps", "label": "pole", "clockText": "12:15", "text": "beeps · center · pole at 12:15 · 3 steps"}
    other = {"t": 10.8, "type": "beeps", "label": "pole", "clockText": "1", "text": "soft · pole at 1 · 5 steps"}
    ok, d = rs.same(beep, other, 1.0)
    assert ok and d == 2
    assert not rs.same(beep, {**other, "t": 12.5}, 2.0)[0]
    assert not rs.same(beep, {**other, "label": "wall"}, 1.0)[0]
    sp = {"t": 5.0, "type": "speech", "text": "crosswalk at 12:30 in 12, pole at 12 in 6"}
    assert rs.same({"t": 5.2, "type": "speech", "text": "pole at 12:15 in 7"}, sp, 1.0) == (True, -1)
    assert rs.clock_close(11.75, 0.5) and not rs.clock_close(3.0, 6.0)


def test_sign_test() -> None:
    assert rs.sign_p([True] * 10, [False] * 10) < 0.01
    assert rs.sign_p([True, False], [False, True]) == 1.0
