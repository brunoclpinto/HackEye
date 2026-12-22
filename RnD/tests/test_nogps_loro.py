"""v26.5.17 W1: the LORO parameter fit of tools/ab/nogps_loro.py (pure part) and the scaled-step probe of gps_attr."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "ab"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from nogps_loro import fit_params  # noqa: E402

F = {
    "a": {"step": 0.67, "height": 1.78, "cad": 1.9},
    "b": {"step": 0.726, "height": 1.78, "cad": 2.0},
    "c": {"step": 0.728, "height": 1.78, "cad": 2.1},
    "d": {"step": 0.725, "height": 1.78, "cad": 2.2},
}


def test_ratio_is_the_median_of_the_training_recordings():
    p = fit_params(F, ["a", "b", "c"], "ratio")
    assert p == {"calibration.noGps.stepRatio": pytest.approx(0.726 / 1.78, abs=1e-5)}


def test_ratiomean_is_the_mean():
    p = fit_params(F, ["a", "b", "c"], "ratiomean")
    assert p["calibration.noGps.stepRatio"] == pytest.approx((0.67 + 0.726 + 0.728) / 3 / 1.78, abs=1e-5)


def test_cadence_mode_adds_slope_and_reference():
    p = fit_params(F, ["a", "b", "c"], "cadence")
    assert p["calibration.noGps.cadenceRefHz"] == pytest.approx(2.0)
    assert p["calibration.noGps.cadenceSlope"] > 0


def test_fixed_ratio():
    assert fit_params(F, ["a", "b"], "fixed:0.4") == {"calibration.noGps.stepRatio": 0.4}
