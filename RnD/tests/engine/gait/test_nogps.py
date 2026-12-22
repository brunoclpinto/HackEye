"""v26.5.17 W1: the no-GPS step length (calibration.noGps)."""

import numpy as np
import pytest

from engine.gait.nogps import median_cadence, no_gps_step


def test_off_by_default():
    assert no_gps_step({}, 1.78, 0.415, 1.8) is None
    assert no_gps_step({"stepRatio": None, "cadenceSlope": None}, 1.78, 0.415, 1.8) is None
    assert no_gps_step(None, 1.78, 0.415) is None


def test_no_height_no_correction():
    assert no_gps_step({"stepRatio": 0.4}, None, 0.415) is None


def test_ratio_replaces_prior():
    assert no_gps_step({"stepRatio": 0.4}, 1.78, 0.415) == pytest.approx(0.712)


def test_cadence_term_uses_prior_ratio_when_none():
    got = no_gps_step({"cadenceSlope": 0.2, "cadenceRefHz": 1.8}, 1.78, 0.415, 2.0)
    assert got == pytest.approx(0.415 * 1.78 + 0.2 * 0.2)
    # without a cadence the term drops out
    assert no_gps_step({"cadenceSlope": 0.2}, 1.78, 0.415, None) == pytest.approx(0.415 * 1.78)


def test_clamped_to_range():
    assert no_gps_step({"stepRatio": 0.9}, 1.78, 0.415) == 1.1
    assert no_gps_step({"stepRatio": 0.1}, 1.78, 0.415) == 0.5


def test_median_cadence_skips_stationary_and_slow():
    cad = np.array([1.8, 2.0, np.nan, 0.5, 5.0, 1.8])
    st = np.array([False, False, False, False, True, False])
    assert median_cadence(cad, st) == pytest.approx(1.8)
    assert median_cadence(cad, None) == pytest.approx(1.9)
    assert median_cadence(np.array([0.1, 0.2]), None) is None
    assert median_cadence(None, None) is None
