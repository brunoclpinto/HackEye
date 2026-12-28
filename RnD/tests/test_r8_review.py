"""v26.6.5: the pure parts of ``tools/ab/r8_review.py`` (pairing of the changed rows, the verdict of a change, the badness of an event)."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "ab"))
_spec = importlib.util.spec_from_file_location("r8_review", Path(__file__).resolve().parents[1] / "tools" / "ab" / "r8_review.py")
assert _spec is not None
assert _spec.loader is not None
rv = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rv)


def _row(t: float, text: str, tid: int | None = 1, typ: str = "speech", role: str = "danger") -> dict:
    return {"t": t, "type": typ, "text": text, "trackId": tid, "role": role}


def test_unchanged_rows_are_dropped_shifted_and_text_changes_are_paired() -> None:
    old = [_row(1.0, "pole at 12 in 4", 1), _row(5.0, "person at 1 in 6", 2), _row(9.0, "stairs", 3), _row(20.0, "bench", 4)]
    new = [_row(1.0, "pole at 12 in 4", 1), _row(5.6, "person at 1 in 6", 2), _row(9.2, "obstacle at 12 in 3", 3), _row(30.0, "tree", 5)]
    out = {k: (o, n) for k, o, n in rv.pair_rows(old, new)}
    kinds = [k for k, _o, _n in rv.pair_rows(old, new)]
    assert kinds.count("shifted") == 1 and kinds.count("text") == 1 and kinds.count("removed") == 1 and kinds.count("added") == 1
    assert out["shifted"][0]["t"] == 5.0 and out["shifted"][1]["t"] == 5.6
    assert out["text"][1]["text"] == "obstacle at 12 in 3"
    assert out["removed"][0]["text"] == "bench" and out["added"][1]["text"] == "tree"


def test_a_beep_and_a_phrase_are_never_paired() -> None:
    out = rv.pair_rows([_row(1.0, "x", 1, "speech")], [_row(1.2, "x", 1, "beeps")])
    assert sorted(k for k, _o, _n in out) == ["added", "removed"]


def _j(cls: str, b: float | None) -> dict:
    return {"cls": cls, "b": b}


def test_verdicts() -> None:
    assert rv.compare(_j("BAD", 3.0), _j("GOOD", 0.4)) == "BETTER"
    assert rv.compare(_j("GOOD", 0.4), _j("BAD", 3.0)) == "WORSE"
    assert rv.compare(_j("GOOD", 0.2), _j("GOOD", 0.9)) == "SAME-QUALITY"
    assert rv.compare(_j("MARGINAL", 1.2), _j("MARGINAL", 1.4)) == "SAME-QUALITY"
    assert rv.compare(_j("MARGINAL", 1.2), _j("MARGINAL", 1.9)) == "WORSE"
    assert rv.compare(_j("UNKNOWN", None), _j("GOOD", 0.1)) == "UNKNOWN"
    assert rv.compare(_j("BAD", 3.0), None) == "BETTER"  # a wrong warning removed
    assert rv.compare(_j("GOOD", 0.5), None) == "WORSE"  # a right one lost
    assert rv.compare(_j("MARGINAL", 1.5), None) == "UNKNOWN"
    assert rv.compare(None, _j("GOOD", 0.5)) == "BETTER" and rv.compare(None, _j("BAD", 2.5)) == "WORSE"
    assert rv.compare(None, None) == "UNKNOWN"


def test_badness_of_a_danger_and_a_context_event() -> None:
    tr = {"distance": 4.0, "lateral": 0.1, "claim_m": 4.5}
    assert rv.badness("danger", tr, 0.75) < 1.0
    far = {**tr, "claim_m": 8.0}
    assert rv.badness("danger", far, 0.75) > 2.0
    out = {**tr, "lateral": 3.0}  # 3 m to the side: not in the lane
    assert rv.badness("danger", out, 0.75) > 2.0
    assert rv.badness("context", out, 0.75) < 1.0  # a context phrase is not "in your way"
    assert np.isnan(rv.badness("danger", {**tr, "claim_m": None}, 0.75))


def test_tally_counts_by_window_and_kind() -> None:
    rows = [{"window": "a/w0", "kind": "text", "verdict": "BETTER"}, {"window": "a/w0", "kind": "added", "verdict": "UNKNOWN"},
            {"window": "b/w0", "kind": "text", "verdict": "WORSE"}]
    c = rv.tally(rows)
    assert c["total"]["BETTER"] == 1 and c["windows"]["a/w0"]["UNKNOWN"] == 1 and c["kinds"]["text"]["WORSE"] == 1
