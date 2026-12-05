"""Ground-plane fitting (RANSAC) and the metric scale of a window."""

from __future__ import annotations

import numpy as np
import numpy.typing as npt

__all__ = ["fit_plane_ransac", "window_scale"]

F64 = npt.NDArray[np.float64]


def _lsq_plane(points: F64) -> tuple[F64, float]:
    centroid = points.mean(axis=0)
    _, _, vt = np.linalg.svd(points - centroid, full_matrices=False)
    normal = vt[-1] / np.linalg.norm(vt[-1])
    return normal, float(-normal @ centroid)


def fit_plane_ransac(
    points: npt.ArrayLike, iterations: int, inlier_tol: float, seed: int
) -> tuple[F64, float, npt.NDArray[np.bool_]]:
    """Plane ``n . x + d = 0`` (unit ``n``, arbitrary sign) through the largest set of points within ``inlier_tol``,
    from ``iterations`` random 3-point samples (``numpy`` generator ``seed``), refitted by least squares on the
    inliers. Returns ``(n, d, inlier mask)``; with fewer than 3 points the mask is all False."""
    pts = np.asarray(points, dtype=np.float64).reshape(-1, 3)
    n_pts = len(pts)
    if n_pts < 3:
        return np.array([0.0, 0.0, 1.0]), 0.0, np.zeros(n_pts, dtype=bool)
    rng = np.random.default_rng(seed)
    best_count = -1
    best: tuple[F64, float] = (np.array([0.0, 0.0, 1.0]), 0.0)
    for _ in range(max(1, int(iterations))):
        idx = rng.choice(n_pts, size=3, replace=False)
        a, b, c = pts[idx]
        nrm = np.cross(b - a, c - a)
        norm = float(np.linalg.norm(nrm))
        if norm < 1e-12:
            continue
        nrm = nrm / norm
        d = float(-nrm @ a)
        count = int(np.count_nonzero(np.abs(pts @ nrm + d) <= inlier_tol))
        if count > best_count:
            best_count, best = count, (nrm, d)
    normal, d = best
    mask: npt.NDArray[np.bool_] = np.abs(pts @ normal + d) <= inlier_tol
    if int(mask.sum()) >= 3:
        normal, d = _lsq_plane(pts[mask])
        mask = np.abs(pts @ normal + d) <= inlier_tol
    return normal, d, mask


def window_scale(cam_centres: npt.ArrayLike, normal: npt.ArrayLike, d: float, camera_height_m: float) -> float:
    """Metres per window unit: the known camera height over the median camera-to-plane distance of the window."""
    c = np.asarray(cam_centres, dtype=np.float64).reshape(-1, 3)
    n = np.asarray(normal, dtype=np.float64)
    norm = float(np.linalg.norm(n))
    dist = np.abs(c @ (n / norm) + d / norm)
    return float(camera_height_m / np.median(dist))
