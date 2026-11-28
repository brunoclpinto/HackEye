"""engine.reference.kabsch / chain_windows / track_2d."""

from __future__ import annotations

from typing import Any

import numpy as np
import numpy.typing as npt

F64 = npt.NDArray[Any]


def _rot(axis: tuple[float, float, float], angle: float) -> F64:
    a = np.asarray(axis, dtype=np.float64)
    a /= np.linalg.norm(a)
    k = np.array([[0, -a[2], a[1]], [a[2], 0, -a[0]], [-a[1], a[0], 0]])
    out: F64 = np.eye(3) + np.sin(angle) * k + (1 - np.cos(angle)) * (k @ k)
    return out


def _se3(r: F64, t: F64) -> F64:
    m = np.eye(4)
    m[:3, :3] = r
    m[:3, 3] = t
    return m


def test_kabsch_recovers_rigid_transform() -> None:
    from engine.reference import kabsch

    rng = np.random.default_rng(2)
    a = rng.normal(size=(20, 3))
    r_true = _rot((1, 2, 3), 0.7)
    t_true = np.array([1.0, -2.0, 3.0])
    r, t = kabsch(a, a @ r_true.T + t_true)
    np.testing.assert_allclose(r, r_true, atol=1e-9)
    np.testing.assert_allclose(t, t_true, atol=1e-9)
    assert abs(np.linalg.det(r) - 1.0) < 1e-9


def test_kabsch_coplanar_points_stay_a_proper_rotation() -> None:
    from engine.reference import kabsch

    a = np.array([[0, 0, 0], [1, 0, 0], [0, 2, 0], [1, 1, 0]], dtype=np.float64)
    r_true = _rot((0, 1, 0.3), -1.1)
    t_true = np.array([0.5, 0.5, -1.0])
    r, t = kabsch(a, a @ r_true.T + t_true)
    assert abs(np.linalg.det(r) - 1.0) < 1e-9
    np.testing.assert_allclose(a @ r.T + t, a @ r_true.T + t_true, atol=1e-9)


def test_kabsch_noise_is_small() -> None:
    from engine.reference import kabsch

    rng = np.random.default_rng(5)
    a = rng.normal(size=(50, 3))
    r_true = _rot((0, 0, 1), 0.4)
    b = a @ r_true.T + np.array([2.0, 0.0, 1.0]) + rng.normal(0, 1e-3, (50, 3))
    r, t = kabsch(a, b)
    assert np.abs(r - r_true).max() < 1e-2
    assert np.abs(t - np.array([2.0, 0.0, 1.0])).max() < 1e-2


def _global_pose(i: int) -> F64:
    r = _rot((0, 0, 1), 0.3 + 0.05 * i) @ _rot((1, 0, 0), 0.02 * i)
    return _se3(r, np.array([0.6 * i, 0.1 * np.sin(i), 0.02 * i + 1.0]))


def _windows() -> tuple[list[F64], list[npt.NDArray[np.int64]], list[F64]]:
    spans = [range(0, 10), range(6, 16), range(12, 22)]
    offsets = [
        np.eye(4),
        _se3(_rot((1, 1, 0), 0.9), np.array([5.0, -3.0, 2.0])),
        _se3(_rot((0, 1, 1), -0.5), np.array([-1.0, 4.0, 0.5])),
    ]
    # offsets[k]: window-k frame -> global frame, so a window pose is inv(offset) @ global pose
    wins = [np.stack([np.linalg.inv(offsets[k]) @ _global_pose(i) for i in span]) for k, span in enumerate(spans)]
    keys = [np.array(list(span), dtype=np.int64) for span in spans]
    return wins, keys, offsets


def test_chain_windows_matches_ground_truth() -> None:
    from engine.reference import chain_windows

    wins, keys, _ = _windows()
    out = chain_windows(wins, keys)
    assert set(out) == set(range(22))
    for i in range(22):
        assert out[i].shape == (4, 4)
        np.testing.assert_allclose(out[i], _global_pose(i), atol=1e-6)


def test_chain_windows_first_window_defines_the_frame() -> None:
    from engine.reference import chain_windows

    wins, keys, _ = _windows()
    out = chain_windows(wins, keys)
    for row, i in enumerate(keys[0]):
        np.testing.assert_allclose(out[int(i)], wins[0][row], atol=1e-12)


def test_chain_windows_overlap_takes_earlier_window() -> None:
    from engine.reference import chain_windows

    wins, keys, _ = _windows()
    wins[1] = wins[1].copy()
    wins[1][2, :3, 3] += 0.05  # keyframe 8 in window 1 disagrees with window 0
    out = chain_windows(wins, keys)
    assert set(out) == set(range(22))
    for i in range(6, 10):
        np.testing.assert_allclose(out[i], _global_pose(i), atol=1e-12)


def _ground_to_world_poses(q: F64, n: int, pitch_deg: float, turn_deg: float) -> tuple[F64, F64, F64]:
    poses = np.zeros((n, 4, 4))
    pos_g = np.zeros((n, 3))
    heads = np.zeros(n)
    up = np.array([0.0, 0.0, 1.0])
    p = np.radians(pitch_deg)
    for i in range(n):
        h = np.radians(turn_deg * i)
        fwd = np.array([np.cos(p) * np.cos(h), np.cos(p) * np.sin(h), -np.sin(p)])
        right = np.cross(fwd, up)
        right /= np.linalg.norm(right)
        down = np.cross(fwd, right)
        r_g = np.stack([right, down, fwd], axis=1)
        pos_g[i] = [0.3 * i, 0.2 * np.sin(i), 1.4 + 0.01 * i]
        poses[i] = _se3(q @ r_g, q @ pos_g[i])
        heads[i] = turn_deg * i
    return poses, pos_g, heads


def test_track_2d_heading_xy_height() -> None:
    from engine.reference import track_2d

    q = _rot((1, 2, -1), 1.1)
    poses, pos_g, heads = _ground_to_world_poses(q, 40, pitch_deg=15.0, turn_deg=10.0)
    xy, heading, height = track_2d(poses, q[:, 2], plane_d=0.2)
    assert xy.shape == (40, 2)
    assert heading.shape == (40,)
    assert height.shape == (40,)
    np.testing.assert_allclose(xy, pos_g[:, :2] - pos_g[0, :2], atol=1e-9)
    np.testing.assert_allclose(height, pos_g[:, 2] + 0.2, atol=1e-9)
    assert abs(heading[0]) < 1e-9
    diff = (heading - heads + 180.0) % 360.0 - 180.0
    assert np.abs(diff).max() < 1e-6
    assert heading.max() <= 180.0
    assert heading.min() > -180.0


def test_track_2d_left_turn_is_counter_clockwise_positive() -> None:
    from engine.reference import track_2d

    q = _rot((0, 1, 0), 0.5)
    poses, _, _ = _ground_to_world_poses(q, 5, pitch_deg=0.0, turn_deg=20.0)
    _, heading, _ = track_2d(poses, q[:, 2])
    np.testing.assert_allclose(heading, [0, 20, 40, 60, 80], atol=1e-6)


def test_track_2d_custom_forward_axis() -> None:
    from engine.reference import track_2d

    poses = np.stack([np.eye(4), _se3(_rot((0, 0, 1), np.radians(30.0)), np.zeros(3))])
    _, heading, _ = track_2d(poses, np.array([0.0, 0.0, 1.0]), forward_axis=(1.0, 0.0, 0.0))
    np.testing.assert_allclose(heading, [0.0, 30.0], atol=1e-6)


# ---- gravity anchoring ---------------------------------------------------------------------------------------------

_H = 1.5
_UP = np.array([0.0, 0.0, 1.0])
_CAM_R = np.array([[0.0, 0.0, 1.0], [-1.0, 0.0, 0.0], [0.0, -1.0, 0.0]])  # camera x right, y down, z forward = world +x


def _true_pose(i: int) -> F64:
    return _se3(_CAM_R, np.array([float(i), 0.0, _H]))


def _plane_through(m: F64, n: F64, d: float) -> tuple[F64, float]:
    """The plane ``n . x + d = 0`` seen after the rigid map ``m`` (x' = R x + t)."""
    n2 = m[:3, :3] @ n
    return n2, d - float(n2 @ m[:3, 3])


def _drifting_windows(
    n_windows: int, tilt_per_window_deg: float, plane_tilt_deg: float = 0.0
) -> tuple[list[F64], list[F64], list[tuple[F64, float] | None]]:
    """Windows of 6 cameras sharing ONE keyframe, each in its own frame, consistent with the true flat
    ground z = 0, except that the shared (first) camera's orientation carries a pitch error: the overlap alignment
    then tilts the window by ``tilt_per_window_deg`` about that camera, and the tilt accumulates along the chain."""
    win_c2w: list[F64] = []
    win_keys: list[F64] = []
    planes: list[tuple[F64, float] | None] = []
    for k in range(n_windows):
        keys = np.arange(5 * k, 5 * k + 6)
        w_k = _se3(_rot((1, 2, 3), 0.3 * k), np.array([10.0 * k, -3.0, 2.0]))  # the window's arbitrary own frame
        poses = np.stack([w_k @ _true_pose(int(i)) for i in keys])
        if k > 0:
            poses[0, :3, :3] = poses[0, :3, :3] @ _rot((1, 0, 0), np.radians(tilt_per_window_deg))
        n, d = _plane_through(w_k, _UP, 0.0)
        if plane_tilt_deg:
            n = _rot((1, 1, 0), np.radians(plane_tilt_deg)) @ n
        planes.append((n, d))
        win_c2w.append(poses)
        win_keys.append(keys)
    return win_c2w, win_keys, planes


def _heights(chained: dict[int, F64]) -> F64:
    return np.array([chained[i][2, 3] for i in sorted(chained)])


def test_unanchored_chain_drifts_off_the_ground() -> None:
    from engine.reference import chain_windows

    wc, wk, _ = _drifting_windows(8, 1.0)
    # the global frame is window 0's own frame: compare the height above window 0's true plane
    chained = chain_windows(wc, wk)
    n0, d0 = _plane_through(_se3(_rot((1, 2, 3), 0.0), np.array([0.0, -3.0, 2.0])), _UP, 0.0)
    h = np.array([chained[i][:3, 3] @ n0 + d0 for i in sorted(chained)])
    assert np.max(np.abs(h - _H)) > 0.5


def test_anchored_chain_keeps_the_true_height_and_the_straight_track() -> None:
    from engine.reference import chain_windows_anchored

    wc, wk, planes = _drifting_windows(8, 1.0)
    w0 = _se3(_rot((1, 2, 3), 0.0), np.array([0.0, -3.0, 2.0]))
    up, d0 = _plane_through(w0, _UP, 0.0)
    chained, corr = chain_windows_anchored(wc, wk, planes, up, d0, max_tilt_deg=10.0)
    assert len(corr) == 7
    assert all(c["applied"] for c in corr)
    tilts = [float(c["tiltDeg"]) for c in corr]
    assert min(tilts) > 0.5
    assert max(tilts) < 5.0
    pts = np.stack([chained[i][:3, 3] for i in sorted(chained)])
    heights = pts @ up + d0
    np.testing.assert_allclose(heights, _H, atol=1e-6)
    # straight track: the along-track step is 1 m and the lateral offset stays constant
    steps = np.linalg.norm(np.diff(pts, axis=0), axis=1)
    np.testing.assert_allclose(steps, 1.0, atol=1e-2)
    lateral = pts - np.outer(pts @ up + d0, up)
    direction = (lateral[-1] - lateral[0]) / np.linalg.norm(lateral[-1] - lateral[0])
    off = (lateral - lateral[0]) - np.outer((lateral - lateral[0]) @ direction, direction)
    assert np.max(np.linalg.norm(off, axis=1)) < 1e-2


def test_anchored_chain_skips_a_plane_tilted_beyond_the_limit() -> None:
    from engine.reference import chain_windows, chain_windows_anchored

    wc, wk, planes = _drifting_windows(3, 0.0, plane_tilt_deg=20.0)
    w0 = _se3(np.eye(3), np.array([0.0, -3.0, 2.0]))
    up, d0 = _plane_through(w0, _UP, 0.0)
    chained, corr = chain_windows_anchored(wc, wk, planes, up, d0, max_tilt_deg=10.0)
    assert [c["applied"] for c in corr] == [False, False]
    assert all(abs(float(c["tiltDeg"]) - 20.0) < 1.5 for c in corr)
    plain = chain_windows(wc, wk)
    for i, m in plain.items():
        np.testing.assert_array_equal(chained[i], m)


def test_planes_none_and_missing_planes_leave_the_chain_unchanged() -> None:
    from engine.reference import chain_windows

    wc, wk, _ = _drifting_windows(4, 1.0)
    old = chain_windows(wc, wk)
    none = chain_windows(wc, wk, planes=None, up=_UP, plane_d=0.0)
    all_missing = chain_windows(wc, wk, planes=[None] * 4, up=_UP, plane_d=0.0)
    for i, m in old.items():
        np.testing.assert_array_equal(none[i], m)
        np.testing.assert_array_equal(all_missing[i], m)


def test_flipped_plane_normal_is_oriented_towards_the_cameras() -> None:
    from engine.reference import chain_windows_anchored

    wc, wk, planes = _drifting_windows(4, 1.0)
    w0 = _se3(np.eye(3), np.array([0.0, -3.0, 2.0]))
    up, d0 = _plane_through(w0, _UP, 0.0)
    flipped = [None if p is None else (-p[0], -p[1]) for p in planes]
    a, _ = chain_windows_anchored(wc, wk, planes, up, d0)
    b, _ = chain_windows_anchored(wc, wk, flipped, up, d0)
    for i, m in a.items():
        np.testing.assert_allclose(b[i], m, atol=1e-9)
