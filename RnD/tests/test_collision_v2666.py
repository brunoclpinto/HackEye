"""v26.6.6: the GPS speed from the position chords (``ego.gps.speedFrom`` "position"), not the biased Doppler."""

from __future__ import annotations

import numpy as np

import collision as col
from engine.egosignals import imu, series

LAT0, LON0 = 38.7, -9.1
M_LAT = 110540.0


def _sens(n: int = 60, v: float = 1.4, doppler: float = 1.26, hacc: float = 5.0) -> dict:
    """A walk north at ``v`` m/s sampled at 1 Hz; the receiver's Doppler says ``doppler``."""
    t = np.arange(n, dtype=float)
    lat = LAT0 + v * t / M_LAT
    gps = np.stack([lat, np.full(n, LON0), np.zeros(n), np.full(n, doppler), np.full(n, doppler)], axis=1)
    return {
        "gps": gps,
        "gps_t": t,
        "gps_fix": np.full(n, 3),
        "gps_dop": np.full(n, hacc / 5.0),
        "gps_utc": np.zeros(n),
    }


CFG = {"minFix": 3, "maxDop": 2.5, "speedFrom": "position", "positionWindowS": 8.0, "positionMinSpanS": 3.0, "minChordM": 6.0, "maxHaccM": 10.0}


def test_config_defaults() -> None:
    g = col.load_config()["ego"]["gps"]
    assert g["speedFrom"] == "doppler"  # the rule review failed (docs/plans/v26.6.6.md): the key ships selectable, the default stays
    assert g["positionWindowS"] == CFG["positionWindowS"] and g["minChordM"] == CFG["minChordM"]
    assert g["positionWindowS"] > 0 and g["minChordM"] > 0 and g["maxHaccM"] > 0


def test_position_speed_ignores_doppler_bias() -> None:
    v = imu.gps_position_speed(_sens(), CFG)
    assert np.isnan(v[:3]).all()  # no chord yet: minSpanS
    assert abs(float(np.nanmedian(v[10:])) - 1.4) < 0.02
    d = imu.gps_speed_series(_sens(), {**CFG, "speedFrom": "doppler"})
    assert np.allclose(d, 1.26)
    assert abs(float(np.nanmedian(imu.gps_speed_series(_sens(), CFG))) - 1.4) < 0.02


def test_causal_prefix_equals_full_series() -> None:
    s = _sens()
    full = imu.gps_position_speed(s, CFG)
    for cut in (12, 30, 45):
        pre = imu.gps_position_speed(imu.crop(s, 0.0, float(cut - 1)), CFG)
        assert np.allclose(pre, full[:cut], equal_nan=True)


def test_hacc_gate_drops_bad_fixes() -> None:
    s = _sens()
    s["gps_dop"][20:] = 15.0 / 5.0  # hAcc 15 m: gated out
    v = imu.gps_position_speed(s, {**CFG, "maxDop": 99.0})
    assert np.isnan(v[20:]).all()
    assert not np.isnan(v[10:20]).any()


def test_min_chord_drops_standing_noise() -> None:
    s = _sens(v=0.0, doppler=0.0)
    s["gps"][:, 0] += np.sin(np.arange(60) * 1.7) * 2.0 / M_LAT  # 2 m jitter
    assert np.isnan(imu.gps_position_speed(s, CFG)).all()


def test_gps_at_speed_source() -> None:
    s = _sens()
    assert abs(series.gps_at(s, 30.0, CFG)["speedMps"] - 1.4) < 0.02
    assert series.gps_at(s, 30.0, {**CFG, "speedFrom": "doppler"})["speedMps"] == 1.26
    assert series.gps_at(s, 1.0, CFG)["speedMps"] is None  # unknown stays unknown


def test_gps_step_length_uses_position_speed() -> None:
    s = _sens(n=120)
    mt = np.arange(0.0, 119.0, 1.0 / 6.0)
    cad = np.full(len(mt), 2.0)
    cfg = {**CFG, "minS": 10.0}
    r = imu.gps_step_length(s, mt, cad, np.zeros(len(mt), bool), cfg)
    assert r is not None and abs(r["stepM"] - 0.7) < 0.02
    r = imu.gps_step_length(s, mt, cad, np.zeros(len(mt), bool), {**cfg, "speedFrom": "doppler"})
    assert r is not None and abs(r["stepM"] - 0.63) < 0.02
