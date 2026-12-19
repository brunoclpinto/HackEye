import importlib.util
from pathlib import Path

_spec = importlib.util.spec_from_file_location("warn_timing", Path(__file__).resolve().parents[1] / "tools" / "ab" / "warn_timing.py")
w = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(w)  # type: ignore[union-attr]


def _e(t, k, role="danger", typ="speech"):
    return {"t": t, "type": typ, "role": role, "trackId": k, "label": "pole"}


def test_timing_late_miss_extra():
    tr = [_e(5.0, 1), _e(9.0, 2), _e(7.0, 3, "feature"), _e(3.0, 4, typ="beeps")]
    va = [_e(6.0, 1), _e(8.0, 2), {**_e(2.0, 9), "label": "car"}, _e(4.0, 3, "feature")]
    r = w.timing(tr, va)
    assert (r["truth"], r["matched"], r["miss"], r["extra"], r["lateN"]) == (3, 2, 1, 1, 1)
    assert r["cost"] == {1: 1.0, 2: 0.0, 4: w.MISS_PENALTY_S}
    assert w.cost_diff(r, w.timing(tr, tr)) == [1.0, 0.0, w.MISS_PENALTY_S]


def test_renumbered_tracks_pair_by_label_and_time():
    tr = [_e(5.0, 1)]
    r = w.timing(tr, [_e(6.5, 77)])
    assert (r["matched"], r["miss"], r["extra"], r["lateN"]) == (1, 0, 0, 1)
    assert w.timing(tr, [_e(15.0, 77)])["miss"] == 1
