"""engine.reference plane fitting and window scale."""

from __future__ import annotations

import numpy as np
import numpy.typing as npt


def _plane_cloud() -> tuple[npt.NDArray[np.float64], npt.NDArray[np.float64], float]:
    rng = np.random.default_rng(1)
    n = np.array([0.1, 0.2, 0.97])
    n /= np.linalg.norm(n)
    d = -1.3
    e1 = np.cross(n, [1.0, 0.0, 0.0])
    e1 /= np.linalg.norm(e1)
    e2 = np.cross(n, e1)
    ab = rng.uniform(-5, 5, (700, 2))
    inl = -d * n + ab[:, :1] * e1 + ab[:, 1:] * e2 + rng.normal(0, 0.003, (700, 1)) * n
    out = rng.uniform(-5, 5, (300, 3))
    return np.vstack([inl, out]), n, d


def test_ransac_recovers_plane_with_30pct_outliers() -> None:
    from engine.reference import fit_plane_ransac

    pts, n_true, d_true = _plane_cloud()
    normal, d, mask = fit_plane_ransac(pts, iterations=200, inlier_tol=0.02, seed=0)
    assert normal.shape == (3,)
    assert abs(np.linalg.norm(normal) - 1.0) < 1e-9
    sign = 1.0 if normal @ n_true > 0 else -1.0
    assert abs(normal @ n_true) > 0.9995
    assert abs(d - sign * d_true) < 0.01
    assert mask.shape == (1000,)
    assert mask.dtype == np.bool_
    assert mask[:700].mean() > 0.97
    assert mask[700:].mean() < 0.05


def test_ransac_is_deterministic_for_a_seed() -> None:
    from engine.reference import fit_plane_ransac

    pts, _, _ = _plane_cloud()
    a = fit_plane_ransac(pts, iterations=50, inlier_tol=0.02, seed=3)
    b = fit_plane_ransac(pts, iterations=50, inlier_tol=0.02, seed=3)
    np.testing.assert_array_equal(a[0], b[0])
    assert a[1] == b[1]
    np.testing.assert_array_equal(a[2], b[2])


def test_window_scale_gives_back_camera_height() -> None:
    from engine.reference import window_scale

    cams = np.array([[0, 0, 0.30], [1, 0, 0.34], [2, 0, 0.35], [3, 1, 0.36], [4, 1, 0.50]], dtype=np.float64)
    s = window_scale(cams, np.array([0.0, 0.0, 1.0]), 0.0, 1.4)
    assert abs(s - 1.4 / 0.35) < 1e-9


def test_window_scale_tilted_plane_flipped_normal_and_median() -> None:
    from engine.reference import window_scale

    n = np.array([0.0, 0.6, 0.8])
    d = -2.0
    anchor = -d * n  # a point on the plane
    dists = np.array([0.5, 0.5, 0.5, 0.5, 5.0])
    cams = anchor + dists[:, None] * n + np.arange(5)[:, None] * np.array([1.0, 0.8, -0.6])
    assert abs(window_scale(cams, n, d, 1.5) - 3.0) < 1e-9
    assert abs(window_scale(cams, -n, -d, 1.5) - 3.0) < 1e-9
