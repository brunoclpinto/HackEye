"""v26.5.4: the plane anchor's tracking mode (a mobile rig without LiDAR)."""

from __future__ import annotations

import math

from engine.depthscale.anchors import PlaneAnchor, PlaneFit

CFG = {"initialAnchorS": 0.4, "initialAnchorMinS": 0.2}  # v26.6.11: seconds; the tests step 0.2 s per fit


def _fit(h: float) -> PlaneFit:
    return PlaneFit(h, 5.0, 400, 0.9)


def test_default_is_the_frozen_median() -> None:
    a = PlaneAnchor(CFG, 1.28)
    for h in (2.4, 2.5, 2.6, 3.5, 3.5):
        a.update(_fit(h), 0.2)
    assert a.value == 1.28 / 2.5  # frozen at 0.4 s (3 fits), later fits ignored
    assert a.track is None
    assert "h_track" not in vars(a)


def test_tracking_follows_the_height_and_amplifies() -> None:
    a = PlaneAnchor(CFG, 1.28)
    a.set_track({"emaSeconds": 1.0, "gamma": 3.0, "hRefUnits": 2.46, "gain": 1.0})
    for _ in range(3):
        a.update(_fit(2.46), 0.2)
    assert math.isclose(a.value or 0.0, 1.28 / 2.46, rel_tol=1e-9)  # at the reference height gamma does not matter
    for _ in range(200):
        a.update(_fit(2.7), 0.2)
    exp = (1.28 / 2.7) * (2.46 / 2.7) ** 2.0  # converged: H / h * (hRef / h) ** (gamma - 1)
    assert math.isclose(a.value or 0.0, exp, rel_tol=1e-3)
    assert (a.value or 0.0) < 1.28 / 2.7  # plane median scale would be higher: the tracked one swings more


def test_tracking_needs_the_first_usable_value_and_a_valid_fit() -> None:
    a = PlaneAnchor(CFG, 1.28)
    a.set_track({"minFraction": 0.8})
    a.update(_fit(2.4), 0.2)
    assert a.value is None  # one fit < initialAnchorMinS
    a.update(PlaneFit(9.0, 5.0, 400, 0.5), 0.2)  # below minFraction: not tracked (still a frozen-median sample)
    assert a.h_track == 2.4
    a.reset()
    assert a.h_track is None
