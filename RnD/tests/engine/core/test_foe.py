"""v26.5.3: the focus of expansion of a dense flow field (``engine.core.foe``)."""

from __future__ import annotations

from typing import Any

import numpy as np
import numpy.typing as npt
import pytest

from engine.core import foe

H, W = 90, 160


def _expansion(x0: float, y0: float, seed: int = 0, noise: float = 0.0) -> tuple[npt.NDArray[Any], npt.NDArray[Any]]:
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:H, 0:W]
    k = rng.uniform(0.004, 0.03, size=(H, W))  # a different depth (expansion rate) for every pixel
    u = k * (xx + 0.5 - x0) + rng.normal(0, noise, size=(H, W))
    v = k * (yy + 0.5 - y0) + rng.normal(0, noise, size=(H, W))
    return u.astype(np.float32), v.astype(np.float32)


@pytest.mark.parametrize("x0", [40.0, 80.0, 95.5, 130.0])
def test_a_known_foe_is_found_whatever_the_depths(x0: float) -> None:
    u, v = _expansion(x0, 38.0)
    got = foe.foe_x(u, v, np.ones((H, W), dtype=bool))
    assert got == pytest.approx(x0, abs=0.05)


def test_noise_moves_it_by_less_than_a_pixel() -> None:
    u, v = _expansion(70.0, 40.0, seed=3, noise=0.15)
    assert foe.foe_x(u, v, np.ones((H, W), dtype=bool)) == pytest.approx(70.0, abs=1.0)


def test_only_the_masked_pixels_count() -> None:
    u, v = _expansion(60.0, 40.0)
    mask = np.zeros((H, W), dtype=bool)
    mask[50:, :] = True
    assert foe.foe_x(u, v, mask) == pytest.approx(60.0, abs=0.05)
    mask[:] = False
    mask[0, :5] = True
    assert np.isnan(foe.foe_x(u, v, mask))  # fewer than MIN_PIXELS


def test_a_pure_shift_has_no_focus() -> None:
    u = np.full((H, W), 1.0, dtype=np.float32)  # a pan: every line is parallel
    v = np.zeros((H, W), dtype=np.float32)
    assert np.isnan(foe.foe_x(u, v, np.ones((H, W), dtype=bool)))
    assert np.isnan(foe.foe_x(u * 0.01, v, np.ones((H, W), dtype=bool)))  # below MIN_FLOW


def test_the_flow_track_returns_the_foe_of_its_own_flow() -> None:
    cv2 = pytest.importorskip("cv2")
    from engine.infer.egoflow import ResidualFlowTrack, residual_and_foe, residual_flow

    rng = np.random.default_rng(1)
    base = cv2.GaussianBlur((rng.random((H, W)) * 255).astype(np.uint8), (5, 5), 0)
    # expand the picture about (50, 45): the second frame is the first scaled up by 3 %
    m = np.array([[1.03, 0, 50 - 1.03 * 50], [0, 1.03, 45 - 1.03 * 45]], dtype=np.float32)
    cur = cv2.warpAffine(base, m, (W, H), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
    resid, fx = residual_and_foe(base, cur)
    assert resid == residual_flow(base, cur)  # the residual is the same number as before
    assert fx * W == pytest.approx(50.0, abs=4.0)
    tr = ResidualFlowTrack(lag=1)
    assert np.isnan(tr.push(base)) and np.isnan(tr.foe)
    assert tr.push(cur) == resid
    assert tr.foe == fx
