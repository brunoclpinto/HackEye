"""``engine.student.labels.range_to_z``: ray range -> planar z-depth through the pinhole lens (v26.4.3)."""

from __future__ import annotations

import math

import numpy as np
import pytest

from engine.student import labels
from tests.phone_lens import PHONE_HFOV_DEG

SRC_W, SRC_H, HFOV = 1920, 1080, PHONE_HFOV_DEG


def test_centre_cell_keeps_its_value() -> None:
    rng = np.full((1, 1), 7.0, np.float32)  # one cell, its centre is the optical centre
    z = labels.range_to_z(rng, SRC_W, SRC_H, HFOV)
    assert z.shape == (1, 1) and z.dtype == np.float32
    assert float(z[0, 0]) == pytest.approx(7.0, rel=1e-6)
    odd = np.full((3, 5), 4.0)  # the middle cell of an odd grid sits on the axis within a fraction of a pixel
    zo = labels.range_to_z(odd, SRC_W, SRC_H, HFOV)
    assert float(zo[1, 2]) == pytest.approx(4.0, rel=1e-3)


def test_edge_cell_is_divided_by_the_secant_of_its_ray() -> None:
    # the edge cell of a 1 x 120 map: centre at sx = 0.5 * 16 - 0.5 = 7.5, pinhole ray x = (sx + 0.5 - cx) / f
    rng = np.full((1, 120), 10.0, np.float64)
    z = labels.range_to_z(rng, SRC_W, SRC_H, HFOV)
    f = (SRC_W / 2.0) / math.tan(math.radians(HFOV / 2.0))
    x = (7.5 + 0.5 - SRC_W / 2.0) / f  # a 1-row map reads the middle row (y = 0)
    assert math.atan(abs(x)) == pytest.approx(math.radians(HFOV / 2.0), abs=0.01)
    assert float(z[0, 0]) == pytest.approx(10.0 / math.sqrt(1.0 + x * x), rel=1e-9)
    assert float(z[0, 0]) == pytest.approx(float(z[0, -1]))  # symmetric
    assert float(z[0, 0]) < 10.0 * 0.9


def test_nan_stays_nan_and_leading_axes_are_kept() -> None:
    rng = np.full((2, 4, 6), 5.0, np.float16)
    rng[1, 2, 3] = np.nan
    z = labels.range_to_z(rng, SRC_W, SRC_H, HFOV)
    assert z.shape == (2, 4, 6) and z.dtype == np.float16
    assert np.isnan(z[1, 2, 3]) and int(np.isnan(z).sum()) == 1
    assert bool((z[np.isfinite(z)] <= 5.0).all())
