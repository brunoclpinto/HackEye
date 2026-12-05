"""engine.position.steps (v26.4.4, S2): the walking-step features, the ridge step-length model, the standing gate."""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import numpy.typing as npt
import pytest

from engine.position import steps

F64 = npt.NDArray[np.float64]


def synth_sensors(
    seconds: float = 30.0, bob_hz: float = 1.8, bob: float = 2.0, sway: float = 0.8, gyro_amp: float = 0.0
) -> dict[str, Any]:
    """200 Hz accelerometer (channels: up, right, forward) with gravity on channel 0, a bob at ``bob_hz`` (amplitude
    ``bob``) and a sway at half that rate; 400 Hz gyro."""
    ta = np.arange(0.0, seconds, 1 / 200)
    accl = np.zeros((len(ta), 3))
    accl[:, 0] = 9.81 + bob * np.sin(2 * np.pi * bob_hz * ta)
    accl[:, 1] = sway * np.sin(2 * np.pi * 1.0 * ta)  # two whole cycles per 2 s window
    tg = np.arange(0.0, seconds, 1 / 400)
    gyro = np.zeros((len(tg), 3))
    gyro[:, 1] = gyro_amp * np.sin(2 * np.pi * 1.0 * tg)
    return {"accl": accl, "accl_t": ta, "gyro": gyro, "gyro_t": tg}


def test_features_on_a_synthetic_bob() -> None:
    s = synth_sensors()
    t = np.array([10.0, 20.0, 29.0])
    cad = np.full(3, 1.8)
    x = steps.window_features(s, t, cad, 1.78, head=False)
    assert x.shape == (3, len(steps.FEATURES))
    col = {n: i for i, n in enumerate(steps.FEATURES)}
    assert np.allclose(x[:, col["cadenceHz"]], 1.8)
    assert np.allclose(x[:, col["bobRms"]], 2.0 / math.sqrt(2), rtol=0.06)
    assert np.allclose(x[:, col["swayRms"]], 0.8 / math.sqrt(2), rtol=0.1)
    assert np.allclose(x[:, col["accelStd"]], 2.0 / math.sqrt(2), rtol=0.06)
    assert np.allclose(x[:, col["gyroRms"]], 0.0, atol=1e-9)
    assert np.allclose(x[:, col["userHeightM"]], 1.78)
    assert np.allclose(x[:, col["mountHead"]], 0.0)


def test_gyro_energy_and_head_mount() -> None:
    s = synth_sensors(gyro_amp=1.0)
    x = steps.window_features(s, np.array([15.0]), np.array([1.8]), 1.9, head=True)
    col = {n: i for i, n in enumerate(steps.FEATURES)}
    assert x[0, col["gyroRms"]] == pytest.approx(1 / math.sqrt(2), rel=0.1)
    assert x[0, col["mountHead"]] == 1.0
    assert x[0, col["userHeightM"]] == 1.9


def test_window_without_samples_is_nan() -> None:
    s = synth_sensors(seconds=10.0)
    x = steps.window_features(s, np.array([0.3, 50.0]), np.array([1.8, 1.8]), 1.78, head=False)
    assert np.isnan(x[:, 1:5]).all()


def test_ridge_recovers_known_coefficients() -> None:
    rng = np.random.default_rng(1)
    x = rng.normal(size=(400, 4)) * np.array([1.0, 5.0, 0.2, 3.0]) + np.array([2.0, -1.0, 0.5, 10.0])
    w, b = np.array([0.3, -0.05, 1.2, 0.02]), 0.7
    y = x @ w + b
    fit = steps.ridge_fit(x, y, lam=1e-9)
    w_raw, b_raw = steps.raw_coefficients(fit)
    assert np.allclose(w_raw, w, atol=1e-5)
    assert b_raw == pytest.approx(b, abs=1e-5)
    assert np.allclose(steps.ridge_predict(fit, x), y, atol=1e-5)


def test_ridge_shrinks_and_handles_a_constant_column() -> None:
    rng = np.random.default_rng(2)
    x = np.column_stack([rng.normal(size=200), np.full(200, 1.78)])
    y = 0.5 * x[:, 0] + 3.0
    loose = steps.ridge_fit(x, y, lam=1e-6)
    tight = steps.ridge_fit(x, y, lam=1e4)
    assert abs(tight["coef"][0]) < abs(loose["coef"][0])
    assert loose["coef"][1] == 0.0  # no variance: no weight
    assert np.isfinite(steps.ridge_predict(loose, x)).all()


def _model(step_m: float = 0.75) -> dict[str, Any]:
    n = len(steps.FEATURES)
    return {
        "features": list(steps.FEATURES),
        "mean": [0.0] * n,
        "scale": [1.0] * n,
        "coef": [0.0] * n,
        "intercept": step_m,
        "stepRangeM": [0.3, 1.4],
    }


def test_walking_speed_is_cadence_times_step() -> None:
    x = np.zeros((3, len(steps.FEATURES)))
    x[:, 0] = [1.8, 2.0, 1.0]
    v = steps.walking_speed(_model(0.75), x, np.zeros(3, dtype=bool))
    assert np.allclose(v, [1.35, 1.5, 0.75])


def test_standing_and_unknown_cadence_give_zero_speed() -> None:
    x = np.zeros((4, len(steps.FEATURES)))
    x[:, 0] = [1.8, 1.8, math.nan, 1.8]
    stat = np.array([False, True, False, False])
    x[3, 1] = math.nan  # a window without samples
    v = steps.walking_speed(_model(), x, stat)
    assert v[0] > 0
    assert v[1] == 0.0
    assert math.isnan(v[2]) and math.isnan(v[3])  # unknown, not standing: the caller holds or zeroes it


def test_step_length_is_clamped() -> None:
    x = np.zeros((2, len(steps.FEATURES)))
    x[:, 0] = 1.8
    assert steps.predict_step(_model(5.0), x)[0] == 1.4
    assert steps.predict_step(_model(-1.0), x)[0] == 0.3


def test_loro_split_never_trains_on_the_held_out() -> None:
    recs = ["a", "b", "c", "d"]
    sp = steps.loro_splits(recs)
    assert [h for h, _ in sp] == recs
    for held, train in sp:
        assert held not in train
        assert sorted([*train, held]) == recs


def test_fill_speed_holds_then_zeroes() -> None:
    t = np.arange(0.0, 12.0, 1.0)
    v = np.full(12, math.nan)
    v[2] = 1.4
    v[8] = 0.0
    out = steps.fill_speed(t, v, hold_s=5.0)
    assert out[0] == 0.0 and out[1] == 0.0  # nothing to hold yet
    assert np.allclose(out[2:8], 1.4)  # held 5 s from t=2 (inclusive)
    assert out[8] == 0.0 and out[11] == 0.0


def test_segment_speed_ratios_follow_the_relative_pose_rule() -> None:
    t = np.arange(0.0, 31.0, 0.5)
    ref = np.column_stack([1.4 * t, np.zeros_like(t)])
    r = steps.segment_speed_ratios(t, np.full(len(t), 1.12), ref, 10.0, 5.0)
    assert len(r) == 5  # starts at 0, 5, 10, 15, 20 s
    assert np.allclose(r, 0.8)
    still = np.zeros_like(ref)
    assert steps.segment_speed_ratios(t, np.full(len(t), 1.0), still, 10.0, 5.0) == []
