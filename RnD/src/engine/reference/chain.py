"""Window chaining (rigid alignment of overlapping windows) and the gravity-aligned ground track."""

from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np
import numpy.typing as npt

if TYPE_CHECKING:
    from collections.abc import Sequence

__all__ = ["chain_windows", "chain_windows_anchored", "ground_frame", "kabsch", "to_ground", "track_2d"]

F64 = npt.NDArray[np.float64]


def kabsch(a: npt.ArrayLike, b: npt.ArrayLike) -> tuple[F64, F64]:
    """The rotation ``R`` (det +1) and translation ``t`` with ``B ~ A @ R.T + t`` (least squares)."""
    pa = np.asarray(a, dtype=np.float64)
    pb = np.asarray(b, dtype=np.float64)
    ca, cb = pa.mean(axis=0), pb.mean(axis=0)
    u, _, vt = np.linalg.svd((pa - ca).T @ (pb - cb))
    s = np.diag([1.0, 1.0, float(np.sign(np.linalg.det(vt.T @ u.T)) or 1.0)])
    r: F64 = vt.T @ s @ u.T
    return r, cb - r @ ca


def _rotation_mean(rots: F64) -> F64:
    """Chordal mean of rotation matrices ``(m, 3, 3)``."""
    u, _, vt = np.linalg.svd(rots.sum(axis=0))
    s = np.diag([1.0, 1.0, float(np.sign(np.linalg.det(u @ vt)) or 1.0)])
    out: F64 = u @ s @ vt
    return out


def _min_rotation(a: F64, b: F64) -> F64:
    """The minimal rotation taking unit vector ``a`` onto unit vector ``b`` (Rodrigues)."""
    v = np.cross(a, b)
    c = float(a @ b)
    if c < -1.0 + 1e-12:  # opposite: any half turn about an axis perpendicular to a
        ax = np.cross(a, [1.0, 0.0, 0.0] if abs(a[0]) < 0.9 else [0.0, 1.0, 0.0])
        ax = ax / np.linalg.norm(ax)
        out_h: F64 = 2.0 * np.outer(ax, ax) - np.eye(3)
        return out_h
    k = np.array([[0.0, -v[2], v[1]], [v[2], 0.0, -v[0]], [-v[1], v[0], 0.0]])
    out: F64 = np.eye(3) + k + (k @ k) / (1.0 + c)
    return out


def _gravity_correction(
    align: F64, centres: F64, plane: tuple[npt.ArrayLike, float], up: F64, plane_d: float
) -> tuple[F64, float, float]:
    """``(C, tilt_deg, shift_m)``: ``C`` rotates the aligned window by the minimal rotation taking its ground
    normal onto ``up`` about the mean aligned camera centre, then translates along ``up`` so its plane lands on
    ``up . x + plane_d = 0``.
    ``centres`` are the window's cameras in its own frame."""
    n = np.asarray(plane[0], dtype=np.float64)
    n = n / np.linalg.norm(n)
    d = float(plane[1])
    if float(np.median(centres @ n + d)) < 0.0:
        n, d = -n, -d  # the cameras are above the ground
    rot, trans = align[:3, :3], align[:3, 3]
    n_g = rot @ n
    d_g = d - float(n_g @ trans)
    tilt = float(np.degrees(np.arccos(np.clip(n_g @ up, -1.0, 1.0))))
    pivot = (centres @ rot.T + trans).mean(axis=0)
    q = _min_rotation(n_g, up)
    e = d_g + float(n_g @ pivot) - float(up @ pivot)  # the plane's offset along up after the rotation
    shift = e - plane_d
    c = np.eye(4)
    c[:3, :3] = q
    c[:3, 3] = pivot - q @ pivot + shift * up
    return c, tilt, shift


def chain_windows_anchored(
    window_c2w: Sequence[npt.ArrayLike],
    window_keyframes: Sequence[npt.ArrayLike],
    planes: Sequence[tuple[npt.ArrayLike, float] | None] | None = None,
    up: npt.ArrayLike | None = None,
    plane_d: float = 0.0,
    max_tilt_deg: float = 10.0,
) -> tuple[dict[int, F64], list[dict[str, float | int | bool]]]:
    """``chain_windows`` plus gravity anchoring: ``planes[k]`` is window ``k``'s ground plane ``(n, d)``
    (``n . x + d = 0``) in the window's own metrically scaled frame, or ``None``. After the overlap alignment of window
    ``k >= 1``, its plane
    is moved into the global frame; when it leans at most ``max_tilt_deg`` from ``up``, the window is rotated about its
    mean camera centre onto ``up`` and shifted along ``up`` so the plane is ``up . x + plane_d = 0`` (this stops the
    pitch drift of chained windows from lifting the track off the ground). A steeper plane is a bad fit and is skipped.
    Returns ``(poses, corrections)``, one ``dict(window, tiltDeg, shiftM, applied)`` per window with a plane."""
    out: dict[int, F64] = {}
    corrections: list[dict[str, float | int | bool]] = []
    up_v = None if up is None else np.asarray(up, dtype=np.float64) / np.linalg.norm(np.asarray(up, dtype=np.float64))
    for k, (poses_k, keys_k) in enumerate(zip(window_c2w, window_keyframes, strict=True)):
        poses = np.asarray(poses_k, dtype=np.float64)
        keys = [int(i) for i in np.asarray(keys_k)]
        if k == 0:
            for row, i in enumerate(keys):
                out[i] = poses[row].copy()
            continue
        shared = [(row, i) for row, i in enumerate(keys) if i in out]
        if not shared:
            raise ValueError(f"window {k} shares no keyframe with the earlier windows")
        rel = np.stack([out[i][:3, :3] @ poses[row][:3, :3].T for row, i in shared])
        rot = _rotation_mean(rel)
        trans = np.mean([out[i][:3, 3] - rot @ poses[row][:3, 3] for row, i in shared], axis=0)
        align = np.eye(4)
        align[:3, :3], align[:3, 3] = rot, trans
        plane = planes[k] if planes is not None and up_v is not None else None
        if plane is not None and up_v is not None:
            c, tilt, shift = _gravity_correction(align, poses[:, :3, 3], plane, up_v, plane_d)
            applied = tilt <= max_tilt_deg
            corrections.append({"window": k, "tiltDeg": tilt, "shiftM": abs(shift), "applied": bool(applied)})
            if applied:
                align = c @ align
        for row, i in enumerate(keys):
            if i not in out:
                out[i] = align @ poses[row]
    return out, corrections


def chain_windows(
    window_c2w: Sequence[npt.ArrayLike],
    window_keyframes: Sequence[npt.ArrayLike],
    planes: Sequence[tuple[npt.ArrayLike, float] | None] | None = None,
    up: npt.ArrayLike | None = None,
    plane_d: float = 0.0,
    max_tilt_deg: float = 10.0,
) -> dict[int, F64]:
    """Global camera-to-world pose (4x4) of every keyframe. Window 0 defines the global frame; window ``k`` is aligned
    to the keyframes it shares with the windows chained before it: the rotation is the mean of the overlap cameras'
    relative rotations (stable for a nearly straight path), the translation the mean offset of the overlap camera
    centres. A keyframe in several windows keeps the pose of the EARLIEST one. With ``planes`` (and ``up``) each window
    is also gravity-anchored, see ``chain_windows_anchored``."""
    return chain_windows_anchored(window_c2w, window_keyframes, planes, up, plane_d, max_tilt_deg)[0]


def ground_frame(c2w0: npt.ArrayLike, up: npt.ArrayLike, forward_axis: Sequence[float] = (0.0, 0.0, 1.0)) -> F64:
    """Rows ``(x, y, z)`` of the ground frame: z = ``up``, x = the first camera's forward axis projected on the ground,
    y = ``up x x`` (to the left of x)."""
    z = np.asarray(up, dtype=np.float64)
    z = z / np.linalg.norm(z)
    fwd = np.asarray(c2w0, dtype=np.float64)[:3, :3] @ np.asarray(forward_axis, dtype=np.float64)
    x = fwd - (fwd @ z) * z
    x = x / np.linalg.norm(x)
    return np.stack([x, np.cross(z, x), z])


def to_ground(points: npt.ArrayLike, basis: npt.ArrayLike, origin: npt.ArrayLike, plane_d: float = 0.0) -> F64:
    """World points ``(n, 3)`` -> ground coordinates: x, y relative to ``origin`` (the first camera), z = height above
    the plane (``p . up + plane_d``)."""
    p = np.asarray(points, dtype=np.float64)
    b = np.asarray(basis, dtype=np.float64)
    out: F64 = (p - np.asarray(origin, dtype=np.float64)) @ b.T
    out[..., 2] = p @ b[2] + plane_d
    return out


def track_2d(
    c2w: npt.ArrayLike,
    up: npt.ArrayLike,
    forward_axis: Sequence[float] = (0.0, 0.0, 1.0),
    plane_d: float = 0.0,
) -> tuple[F64, F64, F64]:
    """``(xy, heading_deg, height)`` of the cameras ``c2w`` ``(n, 4, 4)`` in the ground frame (see ``ground_frame``).
    ``xy`` is relative to the first camera, the heading counter-clockwise from +x in (-180, 180], the height the
    distance above the plane ``p . up + plane_d``."""
    poses = np.asarray(c2w, dtype=np.float64)
    basis = ground_frame(poses[0], up, forward_axis)
    centres = poses[:, :3, 3]
    ground = to_ground(centres, basis, centres[0], plane_d)
    fwd = poses[:, :3, :3] @ np.asarray(forward_axis, dtype=np.float64)
    heading = np.degrees(np.arctan2(fwd @ basis[1], fwd @ basis[0]))
    heading = np.where(heading <= -180.0, heading + 360.0, heading)
    return ground[:, :2], heading, ground[:, 2]
