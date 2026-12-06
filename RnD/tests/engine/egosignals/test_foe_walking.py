"""v26.5.3: psi_w from the focus of expansion (``engine.egosignals.foe``)."""

from __future__ import annotations

import numpy as np

from engine.core.lens import Lens
from engine.egosignals.foe import detect_shifts, segment_stats, walking_yaw_foe

LENS = Lens.from_K(176.96, 176.96, 120.35, 67.5, 240.0, 135.0)


def _foe_for(bearing_deg: float) -> float:
    return float(LENS.project(np.tan(np.radians(bearing_deg)), 0.0)[0]) / LENS.w


def test_psi_is_the_lens_bearing_of_the_foe_with_a_median_window() -> None:
    t = np.arange(0.0, 60.0, 1 / 30.0)
    rng = np.random.default_rng(0)
    foe = np.array([_foe_for(-8.0 + rng.normal(0, 6.0)) for _ in t])
    psi, valid, info = walking_yaw_foe(t, foe, LENS, np.zeros(len(t)), None, {"minObs": 30})
    assert not valid[:30].any()  # needs minObs samples first
    assert valid[-1]
    assert abs(psi[-1] - (-8.0)) < 1.5  # a camera looking 8 deg right of the walking axis: psi_w negative
    assert info["source"] == "foe" and info["estimates"] > 0
    assert abs(info["medianDeg"] + 8.0) < 1.5


def test_the_sign_follows_the_clock_convention() -> None:
    t = np.arange(0.0, 20.0, 1 / 30.0)
    psi, valid, _ = walking_yaw_foe(t, np.full(len(t), _foe_for(10.0)), LENS, np.zeros(len(t)), None, {})
    assert valid[-1] and abs(psi[-1] - 10.0) < 0.05  # the walking axis is 10 deg right of the camera axis


def test_turns_and_standing_still_are_not_used() -> None:
    t = np.arange(0.0, 40.0, 1 / 30.0)
    foe = np.full(len(t), _foe_for(5.0))
    turning = np.cumsum(np.full(len(t), 20.0 / 30.0))  # a 20 deg/s turn
    _, valid, info = walking_yaw_foe(t, foe, LENS, turning, None, {})
    assert not valid.any() and info["observations"] == 0
    _, valid, _ = walking_yaw_foe(t, foe, LENS, np.zeros(len(t)), np.ones(len(t), dtype=bool), {})
    assert not valid.any()


def test_clamp_hold_and_no_data() -> None:
    t = np.arange(0.0, 30.0, 1 / 30.0)
    psi, valid, _ = walking_yaw_foe(t, np.full(len(t), _foe_for(40.0)), LENS, np.zeros(len(t)), None, {})
    assert valid[-1] and psi[-1] == 25.0  # clamped
    t = np.arange(0.0, 45.0, 1 / 30.0)
    foe = np.full(len(t), _foe_for(3.0))
    foe[t > 15.0] = np.nan  # no verdict after 15 s: the 5 s window empties at 20 s, held holdS (10 s) more
    psi, valid, _ = walking_yaw_foe(t, foe, LENS, np.zeros(len(t)), None, {"windowS": 5.0})
    assert valid[14 * 30] and valid[24 * 30] and not valid[-1] and psi[-1] == 0.0
    psi, valid, info = walking_yaw_foe(t, None, LENS, np.zeros(len(t)), None, {})
    assert not valid.any() and info["observations"] == 0


def test_shift_detector_finds_a_step_and_not_noise() -> None:
    """v26.5.4: a 6 deg step of the walking axis at 300 s is one shift; the stable segments have a small IQR."""
    t = np.arange(0.0, 900.0, 0.2)
    rng = np.random.default_rng(1)
    psi = np.where(t < 300.0, -5.7, 0.2) + rng.normal(0.0, 1.5, len(t))
    cuts = detect_shifts(t, psi)
    assert len(cuts) == 1 and abs(cuts[0] - 300.0) < 6.0
    segs = segment_stats(t, psi, cuts)
    assert len(segs) == 2 and max(x["iqrDeg"] for x in segs) < 3.0
    assert detect_shifts(t, np.full(len(t), -2.0) + rng.normal(0.0, 1.5, len(t))) == []
    assert detect_shifts(t[:5], psi[:5]) == []


def test_info_carries_the_shifts() -> None:
    t = np.arange(0.0, 300.0, 1 / 30.0)
    foe = np.where(t < 150.0, _foe_for(-6.0), _foe_for(0.0))
    _, _, info = walking_yaw_foe(t, foe, LENS, np.zeros(len(t)), None, {})
    assert len(info["shiftsS"]) == 1 and 140.0 < info["shiftsS"][0] < 175.0
    assert info["segmentIqrDeg"] < 1.0
