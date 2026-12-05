"""Frame conversions between the Lab's world map (ego snapshots, east / north poses) and the reference ground frame.

Lab map (``engine.worldmap``): the pose is ``(x east, y north, heading deg)`` with heading 0 = the initial direction
(+y) and + = a right turn. An ego snapshot cell ``(row, col)`` lies ``fwd = (origin_row - row) * cell`` m ahead and
``right = (col - origin_col) * cell`` m to the right of the pose (``Observer.fwd`` / ``Observer.right``); the world
position of the cell is ``x + sin(h) fwd + cos(h) right``, ``y + cos(h) fwd - sin(h) right`` (``Fusion.snapshot``).

Reference ground frame (``track_2d``): x = the first forward direction, y to its left, heading counter-clockwise
from +x. The Lab's initial direction is the reference's +x, so ``x_ref = y_lab``, ``y_ref = -x_lab``,
``heading_ref = -heading_lab``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import numpy as np
import numpy.typing as npt

if TYPE_CHECKING:
    from collections.abc import Mapping

__all__ = ["ego_grid", "ego_to_ground", "hindsight_in_snapshot", "lab_pose_to_reference", "sample_hindsight"]

F64 = npt.NDArray[np.float64]


def ego_grid(height: int, width: int, origin_col: int, origin_row: int, cell_m: float) -> tuple[F64, F64]:
    """``(fwd, right)`` metres of every cell of a ``height x width`` ego snapshot (the ``Observer`` formulas)."""
    rows, cols = np.mgrid[0:height, 0:width]
    return ((origin_row - rows) * cell_m).astype(np.float64), ((cols - origin_col) * cell_m).astype(np.float64)


def lab_pose_to_reference(pose: npt.ArrayLike) -> tuple[F64, F64]:
    """Lab poses ``(n, 3)`` (x east, y north, heading deg, + right) -> reference convention
    ``(xy (n, 2), heading_deg)``, in a frame whose origin is the Lab's origin."""
    p = np.asarray(pose, dtype=np.float64).reshape(-1, 3)
    return np.stack([p[:, 1], -p[:, 0]], axis=1), -p[:, 2]


def ego_to_ground(fwd: npt.ArrayLike, right: npt.ArrayLike, xy: npt.ArrayLike, heading_deg: float) -> tuple[F64, F64]:
    """Ground-frame ``(x, y)`` of ego cells ``fwd`` / ``right`` metres from a pose ``xy`` with heading ``heading_deg``
    (counter-clockwise from +x; the right-hand side of the heading is its clockwise perpendicular)."""
    a = np.radians(heading_deg)
    f, r = np.asarray(fwd, dtype=np.float64), np.asarray(right, dtype=np.float64)
    c0 = np.asarray(xy, dtype=np.float64)
    return c0[0] + np.cos(a) * f + np.sin(a) * r, c0[1] + np.sin(a) * f - np.cos(a) * r


def sample_hindsight(hindsight: Mapping[str, Any], x: npt.ArrayLike, y: npt.ArrayLike) -> npt.NDArray[np.uint8]:
    """The hindsight kind at ground points ``(x, y)`` (255 outside the grid)."""
    kind = np.asarray(hindsight["kind"])
    cell = float(hindsight["cellM"])
    j = np.floor((np.asarray(x, dtype=np.float64) - float(hindsight["x0"])) / cell).astype(np.int64)
    i = np.floor((np.asarray(y, dtype=np.float64) - float(hindsight["y0"])) / cell).astype(np.int64)
    inside = (i >= 0) & (i < kind.shape[0]) & (j >= 0) & (j < kind.shape[1])
    out: npt.NDArray[np.uint8] = np.where(
        inside, kind[np.clip(i, 0, kind.shape[0] - 1), np.clip(j, 0, kind.shape[1] - 1)], 255
    )
    return out.astype(np.uint8)


def hindsight_in_snapshot(
    hindsight: Mapping[str, Any], xy: npt.ArrayLike, heading_deg: float, fwd: npt.ArrayLike, right: npt.ArrayLike
) -> npt.NDArray[np.uint8]:
    """The hindsight map in the ego frame of the reference pose ``(xy, heading_deg)``: one kind per snapshot cell."""
    x, y = ego_to_ground(fwd, right, xy, heading_deg)
    return sample_hindsight(hindsight, x, y)
