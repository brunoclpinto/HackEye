"""v26.5.15: the pure helpers of ``tools/ab/sensor_ab.py`` (matching, binning, bootstrap, pairing)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location("sensor_ab", Path(__file__).resolve().parents[1] / "tools" / "ab" / "sensor_ab.py")
assert _spec is not None
assert _spec.loader is not None
ab = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ab)


def _hz(objs: dict[int, dict[int, tuple[float, int, float]]]) -> dict:
    return {
        "frames": [
            {"index": i, "hazards": [{"trackId": t, "distanceM": d, "clock": c, "bearingDeg": b} for t, (d, c, b) in o.items()],
             "ego": {"headingDeg": float(i)}}
            for i, o in objs.items()
        ],
        "settings": {"cameraHeightM": 1.3, "stepLengthM": 0.7},
    }


def test_case_drop_and_overrides() -> None:
    assert ab.case_drop("LG") == ["lidar", "gps"]
    assert ab.case_drop("IL") == ["lidar", "imu"]
    assert ab.case_overrides("GI", {"a.b": 1}) == {"ego.simulate.drop": ["gps", "imu"], "a.b": 1}
    with pytest.raises(ValueError):
        ab.case_drop("X")


def test_bin_of() -> None:
    assert [ab.bin_of(d) for d in (0.0, 2.99, 3.0, 9.9, 10.0, 19.9, 20.0)] == ["0-3m", "0-3m", "3-6m", "6-10m", "10-20m", "10-20m", None]


def test_pairs_need_same_frame_and_track_and_truth_within_20m() -> None:
    t = ab.slim(_hz({0: {1: (2.0, 12, 0.0), 2: (25.0, 3, 90.0)}, 1: {1: (4.0, 12, 0.0)}}))
    v = ab.slim(_hz({0: {1: (3.0, 1, 5.0), 2: (24.0, 3, 90.0)}, 1: {9: (4.0, 12, 0.0)}}))
    prs = ab.pairs(t, v)
    assert [p[0] for p in prs] == [(0, 1)]  # track 2 is beyond 20 m of the truth, frame 1 has another track
    st = ab.dev_stats(prs)
    assert st["mean"] == 1.0 and st["bias"] == 1.0 and st["clockMean"] == 1 and st["bearingMean"] == 5.0
    assert st["bins"]["0-3m"] == {"n": 1, "mae": 1.0, "bias": 1.0}


def test_clock_dev_is_circular() -> None:
    assert ab.clock_dev(12, 1) == 1
    assert ab.clock_dev(11, 2) == 3
    assert ab.clock_dev(12, 6) == 6
    assert ab.clock_dev(None, 1) is None


def test_bootstrap_is_seeded_and_brackets_the_mean() -> None:
    vals = [1.0, 2.0, 3.0, 4.0, 5.0] * 10
    lo, hi = ab.bootstrap_ci(vals)
    assert (lo, hi) == ab.bootstrap_ci(vals)
    assert lo < 3.0 < hi
    assert ab.bootstrap_ci([0.5] * 20) == (0.5, 0.5)
    assert ab.bootstrap_ci([]) == (0.0, 0.0)


def test_paired_diff_is_variant_minus_baseline_deviation() -> None:
    t = ab.slim(_hz({0: {1: (5.0, 12, 0.0)}}))
    v = ab.slim(_hz({0: {1: (5.5, 12, 0.0)}}))
    b = ab.slim(_hz({0: {1: (7.0, 12, 0.0)}}))
    assert ab.paired_diff(t, v, b) == [pytest.approx(-1.5)]


def test_match_events_same_text_within_tolerance_one_to_one() -> None:
    tr = [{"type": "speech", "t": 1.0, "text": "pole", "role": "danger"}, {"type": "speech", "t": 1.2, "text": "pole", "role": "danger"},
          {"type": "speech", "t": 5.0, "text": "car", "role": "danger"}, {"type": "tone", "t": 1.0}]
    va = [{"type": "speech", "t": 1.5, "text": "pole", "role": "danger"}, {"type": "speech", "t": 5.9, "text": "car", "role": "danger"}]
    m = ab.match_events(tr, va, "speech")
    assert (m["truth"], m["variant"], m["matched"]) == (3, 2, 1)  # one pole only (one-to-one), the car is 0.9 s away
    assert m["roles"]["danger"] == {"truth": 3, "variant": 2, "matched": 1}
    b = ab.match_events([{"type": "beeps", "t": 1.0, "kind": "c"}], [{"type": "beeps", "t": 1.6, "kind": "c"}], "beeps")
    assert b["matched"] == 1


def test_heading_and_slim_fields() -> None:
    t = ab.slim(_hz({0: {}, 1: {}}))
    v = ab.slim(_hz({0: {}, 1: {}}))
    v["heading"] = {0: 359.0, 1: 3.0}
    t["heading"] = {0: 1.0, 1: 1.0}
    assert ab.heading_dev(t, v) == 2.0  # |-2| and |2| after wrapping
    assert t["camH"] == 1.3 and t["step"] == 0.7


def test_markdown_renders_a_result() -> None:
    p = {"n": 1, "mean": 1.0, "median": 1.0, "bins": {}, "ci95": [0.0, 2.0], "clockMean": 0.0,
         "speech": {"truth": 2, "matched": 1, "variant": 1}, "beeps": {"truth": 1, "matched": 1, "variant": 1}}
    r = {"dev": {"n": 1}, "camH": {"truth": 1.3, "variant": 1.2}, "step": {"truth": 0.7, "variant": 0.7},
         "speech": p["speech"], "beeps": p["beeps"], "audit": {"speech": {"real": 3, "total": 3}, "beeps": {"real": 1}}}
    md = ab.markdown({"label": "x", "cases": {"L": {"pooled": p, "recs": {"0014": r}}}})
    assert "| L | 1 |" in md and "3/0/0 (3)" in md


def test_latest_collision_skips_failed_slots(tmp_path, monkeypatch):

    monkeypatch.setattr(ab, "RUNS_DIR", tmp_path)
    c = tmp_path / "rid" / "collisions"
    for name, ok in (("c1", False), ("c2", True), ("c3", False)):
        (c / name).mkdir(parents=True)
        if ok:
            (c / name / "hazards.json").write_text("{}")
            (c / name / "events.json").write_text("[]")
    assert ab.latest_collision("rid") == "c2"
