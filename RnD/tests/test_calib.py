"""v26.6.5: ``tools/ab/calib.py``: the metrics, the LORO selection and the estimates on small synthetic inputs."""

from __future__ import annotations

import importlib.util
import math
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "ab"))  # arkit_truth, imported by calib
_spec = importlib.util.spec_from_file_location("calib", Path(__file__).resolve().parents[1] / "tools" / "ab" / "calib.py")
assert _spec is not None
assert _spec.loader is not None
cb = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cb)

from tests.phone_imu import phone_sensors  # noqa: E402


def test_overrides_create_and_set_keys_on_a_copy() -> None:
    base = {"ego": {"imu": {"timeOffsetS": -0.1}}}
    out = cb.apply_overrides(base, {"ego.imu.timeOffsetS": 0.0, "collision.ego.imu.new": 3, "a.b.c": 1})
    assert out["ego"]["imu"] == {"timeOffsetS": 0.0, "new": 3} and out["a"]["b"]["c"] == 1
    assert base["ego"]["imu"]["timeOffsetS"] == -0.1


def test_fuse_config_uses_the_one_imu_offset_unless_the_position_key_is_there() -> None:
    assert cb.fuse_config({"imu": {"timeOffsetS": 0.0}, "position": {"speed": {}}})["timeOffsetS"] == 0.0
    assert cb.fuse_config({"imu": {"timeOffsetS": 0.0}, "position": {"timeOffsetS": -0.1}})["timeOffsetS"] == -0.1


def test_heading_error_slope_and_short_term() -> None:
    t = np.arange(0.0, 120.0, 1 / 6.0)
    yaw = 5.0 * np.sin(t / 20.0) * 10
    m = cb.heading_error(yaw + 0.5 * t / 60.0 + 3.0, yaw, t)  # a constant offset and 0.5 deg/min of drift
    assert abs(m["drift_deg_min"] - 0.5) < 1e-6
    assert abs(m["end_deg"] - 0.5 * (t[-1]) / 60.0) < 1e-6  # the constant offset is referenced out
    assert m["short1s_p50"] < 0.02
    assert math.isnan(cb.heading_error(np.full(len(t), np.nan), yaw, t)["drift_deg_min"])


def test_body_displacement_conventions_agree_between_the_estimate_and_arkit() -> None:
    # facing east (90 deg) and walking east: forward 10, right 0, in both frames
    est = cb.body_displacement(np.array([0.0, 10.0]), np.array([0.0, 0.0]), np.array([90.0, 90.0]), 0, 1, False)
    ark = cb.body_displacement(np.array([0.0, 10.0]), np.array([0.0, 0.0]), np.array([90.0, 90.0]), 0, 1, True)
    assert est is not None and ark is not None
    assert est == pytest.approx((10.0, 0.0), abs=1e-9) and ark == pytest.approx((10.0, 0.0), abs=1e-9)
    # facing north and walking east = 10 m to the right (ARKit: east = +x, north = -z)
    est = cb.body_displacement(np.array([0.0, 10.0]), np.array([0.0, 0.0]), np.array([0.0, 0.0]), 0, 1, False)
    ark = cb.body_displacement(np.array([0.0, 10.0]), np.array([0.0, 0.0]), np.array([0.0, 0.0]), 0, 1, True)
    assert est == pytest.approx((0.0, 10.0), abs=1e-9) and ark == pytest.approx((0.0, 10.0), abs=1e-9)


def test_position_error_and_speed_ratio() -> None:
    n = 6 * 120
    t = np.arange(n) / 6.0
    tr = {"t": t, "x": np.zeros(n), "z": -1.5 * t, "yaw": np.zeros(n)}  # ARKit: north at 1.5 m/s
    good = {"x": np.zeros(n), "y": 1.5 * t, "heading": np.zeros(n)}
    assert cb.position_error(good, tr, 30.0) < 1e-6
    slow = {"x": np.zeros(n), "y": 1.35 * t, "heading": np.zeros(n)}
    assert cb.position_error(slow, tr, 30.0) == pytest.approx(0.15 * 30.0, abs=1e-6)
    assert cb.speed_ratio(slow["x"], slow["y"], tr["x"], tr["z"]) == pytest.approx(0.9, abs=1e-6)
    assert math.isnan(cb.speed_ratio(slow["x"], slow["y"], tr["x"], np.zeros(n)))  # ARKit did not move: no window


def test_gps_speed_ratio_uses_the_gated_chords() -> None:
    n = 6 * 120
    t = np.arange(n) / 6.0
    ch = np.where(t + 30 <= 119, 45.0, np.nan)
    tr = {"t": t, "chord30_m": ch}
    r, e = cb.gps_speed_ratio(np.zeros(n), 1.35 * t, tr, 30)
    assert r == pytest.approx(0.9, abs=1e-6) and e == pytest.approx(4.5, abs=1e-6)


def _m(drift: float, pos: float, ratio: float) -> dict:
    return {"heading_gyro": {"drift_deg_min": drift}, "pos30_legacy_m": pos, "speed_ratio30_legacy": ratio,
            "height": {"prior_err_m": 0.0}, "pitch": {"p50_deg": 0.0}}


def test_objective_and_loro_pick_the_better_candidate_on_the_other_recordings() -> None:
    assert cb.objective(_m(0.0, 0.0, 1.0)) == 0.0
    assert cb.objective(_m(1.0, 3.0, 1.0)) > cb.objective(_m(0.0, 0.0, 1.0))
    table = {
        "old": {r: _m(2.0, 6.0, 0.9) for r in ("a", "b", "c")},
        "new": {r: _m(1.0, 5.0, 0.95) for r in ("a", "b", "c")},
    }
    out = cb.loro(table, "old")
    assert all(out[r]["pick"] == "new" and out[r]["delta"] < 0 for r in "abc")
    assert out["mean_delta"] < 0
    flip = {"old": table["old"], "new": {**table["new"], "a": _m(9.0, 30.0, 0.5)}}  # worse on a: held-out b and c still pick on the rest
    out2 = cb.loro(flip, "old")
    assert out2["a"]["pick"] == "new" and out2["a"]["delta"] > 0  # picked on b, c (better), but bad on the held-out a
    assert out2["b"]["pick"] == "old"  # the rest (a, c) average worse for new


def test_mask_arkit_drops_only_the_arkit_lines() -> None:
    s = {"arpose_t": np.zeros(2), "arpose": np.zeros((2, 4, 4)), "arpose_tracking": np.zeros(2), "planes": [{}],
         "gyro": np.zeros((2, 3)), "gps": np.zeros((2, 5)), "lens": {"fx": 1}}
    out = cb.mask_arkit(s)
    assert set(out) == {"gyro", "gps", "lens"} and "arpose" in s


def test_estimate_on_a_synthetic_phone_walk() -> None:
    times = np.arange(0.0, 60.0, 1.0 / 6.0)
    sens = phone_sensors(times, yaw_rate_dps=(np.array([0.0, 60.0]), np.array([0.0, 0.0])))
    cfg = cb.load_config()
    e = cb.estimate(sens, times, cfg)
    for k in ("legacy", "fused"):
        assert len(e[k]["x"]) == len(times) and len(e[k]["heading"]) == len(times)
    assert e["speed"][-1] > 0.5  # walking at 1.8 steps/s
    d = float(np.hypot(e["legacy"]["x"][-1], e["legacy"]["y"][-1]))
    assert 0.5 * 60 < d < 2.0 * 60
    assert abs(e["legacy"]["heading"][-1]) < 2.0  # straight
    # the clock offset key moves the heading of a turning walk: scored candidates differ
    sens2 = phone_sensors(times, turn=(20.0, 30.0, 90.0))
    h0 = cb.estimate(sens2, times, cb.apply_overrides(cfg, {"ego.imu.timeOffsetS": 0.0}))["legacy"]["heading"]
    h1 = cb.estimate(sens2, times, cb.apply_overrides(cfg, {"ego.imu.timeOffsetS": -0.5}))["legacy"]["heading"]
    assert not np.allclose(h0, h1) and abs(h0[-1] - 90.0) < 3.0


def test_to_markdown_renders_a_table() -> None:
    table = {"default": {"r0001": {"n_frames": 3, "pitch": {"p50_deg": 0.1}}}}
    md = cb.to_markdown("x", {"hideArkit": False, "recs": ["r0001"], "table": table, "gateA": {}, "loro": None})
    assert "pitch.p50_deg" in md and "0.100" in md
