"""v26.5.17 (W2): the no-IMU calibration helpers (``calibration.noImu.*``)."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from engine.egosignals.imu import gps_step_length
from engine.egosignals.series import flow_heading_filter


def test_flow_heading_gain_and_causal_smoothing() -> None:
    t = np.arange(0.0, 10.0, 0.1)
    h = np.where(t < 5.0, 0.0, 10.0)
    assert np.allclose(flow_heading_filter(t, h, {}), h)  # defaults: untouched
    assert np.allclose(flow_heading_filter(t, h, {"flowHeadingGain": 0.5}), 0.5 * h)
    out = flow_heading_filter(t, h, {"flowHeadingTauS": 1.0})
    assert out[49] == 0.0 and 0.0 < out[52] < 10.0 and out[-1] > 9.9  # lags the step, never leads it (causal)
    assert np.all(out <= h + 1e-9)


def test_gps_step_length_takes_an_image_cadence() -> None:
    n = 400
    mt = np.arange(n) * 0.1
    gt = np.arange(0.0, 40.0, 1.0)
    s = {"gps": np.column_stack([np.zeros(40), np.zeros(40), np.zeros(40), np.full(40, 1.2)]), "gps_t": gt,
         "gps_fix": np.full(40, 3), "gps_dop": np.full(40, 1.0)}
    cad = np.full(n, 1.8)  # an image cadence (Hz): the step is speed / cadence
    out = gps_step_length(s, mt, cad, np.zeros(n, dtype=bool), {"minS": 10.0, "minSpeedMps": 0.5})
    assert out is not None and abs(out["stepM"] - 1.2 / 1.8) < 1e-9


def test_no_imu_keys_ship_off() -> None:
    cfg = json.loads((Path(__file__).resolve().parents[2] / "common/config/collision.json").read_text())
    ni = cfg["calibration"]["noImu"]
    assert ni["gpsStep"] is False and ni["horizonEma"] is None and ni["horizonMaxStep"] is None
    assert set(ni["stationary"].values()) == {None} and ni["flowHeadingGain"] == 1.0 and ni["flowHeadingTauS"] == 0.0
