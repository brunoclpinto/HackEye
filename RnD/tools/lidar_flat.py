"""LiDAR-flat ground truth for the phone footage (v26.5.8 W3): which pixels does LiDAR say are flat ground, independent of any model.

    from lidar_flat import flat_ground

``flat_ground(depth, fx, fy, cx, cy)`` back-projects one LiDAR depth map (m, NaN / 0 = none), fits the floor plane
(RANSAC on the lower part of the map, normal within 30 deg of the camera's up), and returns ``(flat, fwd, lat, hgt)``:
``flat`` the pixels within ``tol`` m of the plane, ``fwd`` / ``lat`` the ground-plane forward distance and lateral offset (m, right
positive) of every measured pixel, ``hgt`` the height above the plane (m). Used by ``tools/domain_gap.py`` and ``tools/input_ab.py``."""
from __future__ import annotations

import numpy as np

TOL_M = 0.05
RANGE_M = (0.8, 8.0)


def _backproject(depth, fx, fy, cx, cy):
    h, w = depth.shape
    v, u = np.mgrid[0:h, 0:w].astype(np.float32)
    z = depth.astype(np.float32)
    return np.stack([(u + 0.5 - cx) / fx * z, (v + 0.5 - cy) / fy * z, z], -1)  # x right, y down, z forward


def flat_ground(depth, fx, fy, cx, cy, tol=TOL_M, seed=0):
    d = np.asarray(depth, np.float32).copy()
    d[~np.isfinite(d) | (d <= 0)] = np.nan
    h, w = d.shape
    P = _backproject(d, fx, fy, cx, cy)
    ok = np.isfinite(d)
    sel = ok.copy()
    sel[: int(h * 0.40)] = False  # the floor is in the lower part
    sel &= (d > RANGE_M[0]) & (d < 6.0)
    pts = P[sel]
    nan = np.full((h, w), np.nan, np.float32)
    if len(pts) < 200:
        return np.zeros((h, w), bool), nan, nan, nan
    rng = np.random.default_rng(seed)
    best, best_n = None, 0
    for _ in range(80):
        a, b, c = pts[rng.integers(0, len(pts), 3)]
        n = np.cross(b - a, c - a)
        nn = np.linalg.norm(n)
        if nn < 1e-6:
            continue
        n = n / nn
        if n[1] > 0:
            n = -n  # up = -y
        if n[1] > -np.cos(np.radians(30)):
            continue
        dist = np.abs((pts - a) @ n)
        k = int((dist < tol).sum())
        if k > best_n:
            best, best_n = (n, a), k
    if best is None or best_n < 100:
        return np.zeros((h, w), bool), nan, nan, nan
    n, a = best
    for _ in range(2):  # refit on the inliers
        inl = pts[np.abs((pts - a) @ n) < tol * 1.5]
        a = inl.mean(0)
        _, _, vt = np.linalg.svd(inl - a, full_matrices=False)
        n = vt[2]
        if n[1] > 0:
            n = -n
    hgt = ((P - a) @ n).astype(np.float32)  # + above the plane
    z_ax = np.array([0, 0, 1], np.float32)
    f_ax = z_ax - (z_ax @ n) * n
    f_ax /= np.linalg.norm(f_ax)
    r_ax = np.cross(n, f_ax)  # n up, f forward -> right = f x n ... sign fixed below
    if r_ax[0] < 0:
        r_ax = -r_ax
    fwd = (P @ f_ax).astype(np.float32)
    lat = (P @ r_ax).astype(np.float32)
    flat = ok & (np.abs(hgt) < tol) & (fwd > RANGE_M[0]) & (fwd < RANGE_M[1])
    return flat, fwd, lat, hgt
