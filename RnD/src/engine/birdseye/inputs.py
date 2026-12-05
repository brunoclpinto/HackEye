"""Bird's-eye refiner inputs (v26.4.5): per-frame channels of the online world map, earlier frames warped into the
current ego frame, coordinate channels, the uint8 quantisation of the dataset, and the hindsight labels.

World-map frames are ego snapshots: ``classes`` / ``conf`` / ``surface`` / ``object`` ``(200, 200)`` uint8 (255 = none),
a pose ``(x east, y north, heading deg + right)``, ``cellM`` and ``origin = (col, row)`` of the user. Everything is
causal (only frames <= i) and deterministic.

Channel layout of ``stack_inputs`` (``(20, H, W)`` float32, 3 frames x 6 + 2):
``0-5`` the frame i, ``6-11`` the frame nearest t - 1 s, ``12-17`` the frame nearest t - 2 s (both warped into frame i),
``18`` forward m / 20, ``19`` right m / 10. Per frame: kind one-hot (unknown, surface, object), conf / 255, surface
layer present, object layer present. A history frame further than ``max_gap_s`` from its target time, or outside the
snapshot after the warp, is unknown (channel 0 = 1, the rest 0).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import numpy as np
import numpy.typing as npt

from engine.reference import ego_grid, hindsight_in_snapshot
from engine.worldmap import class_kinds

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

__all__ = [
    "FRAME_CHANNELS",
    "HISTORY_S",
    "N_INPUT",
    "N_STORED",
    "add_coords",
    "coord_channels",
    "dequantize",
    "frame_channels",
    "kind_lut",
    "label_kinds",
    "quantize",
    "stack_frames",
    "stack_inputs",
    "warp_to",
]

F32 = npt.NDArray[np.float32]
U8 = npt.NDArray[np.uint8]
F64 = npt.NDArray[np.float64]

SURFACE, OBJECT = 1, 2
FRAME_CHANNELS = 6
HISTORY_S: tuple[float, ...] = (1.0, 2.0)
N_STORED = FRAME_CHANNELS * (1 + len(HISTORY_S))  # 18: what the dataset stores
N_INPUT = N_STORED + 2  # 20: plus the two coordinate channels
FWD_SCALE_M, RIGHT_SCALE_M = 20.0, 10.0
NONE = 255


def kind_lut(class_names: Sequence[str], wm_cfg: Mapping[str, Any]) -> U8:
    """Class id -> kind LUT of 256 entries (0 unknown / ignore, 1 surface, 2 object, 3 mover); 255 (no data) is 0.
    The rule of ``engine.worldmap.class_kinds`` with the run's world-map config."""
    lut = np.asarray(class_kinds(dict(wm_cfg), list(class_names)), dtype=np.uint8)
    lut = np.concatenate([lut, np.zeros(max(0, 256 - len(lut)), dtype=np.uint8)])
    lut[NONE] = 0
    return lut


def unknown_frame(shape: tuple[int, ...]) -> F32:
    out = np.zeros((FRAME_CHANNELS, *shape), dtype=np.float32)
    out[0] = 1.0
    return out


def frame_channels(
    classes: npt.NDArray[Any], conf: npt.NDArray[Any], surface: npt.NDArray[Any], object_: npt.NDArray[Any], lut: U8
) -> F32:
    """The 6 channels of one world-map frame: kind one-hot (unknown incl. movers / surface / object), conf / 255,
    surface layer present, object layer present."""
    kind = lut[np.asarray(classes, dtype=np.uint8)]
    out = np.empty((FRAME_CHANNELS, *kind.shape), dtype=np.float32)
    out[0] = (kind == 0) | (kind > OBJECT)
    out[1] = kind == SURFACE
    out[2] = kind == OBJECT
    out[3] = np.asarray(conf, dtype=np.float32) / 255.0
    out[4] = np.asarray(surface) != NONE
    out[5] = np.asarray(object_) != NONE
    return out


def _grid_geometry(fwd: npt.ArrayLike, right: npt.ArrayLike) -> tuple[float, int, int]:
    f, r = np.asarray(fwd), np.asarray(right)
    cell = float(f[0, 0] - f[1, 0])
    return cell, round(float(f[0, 0]) / cell), round(-float(r[0, 0]) / cell)


def warp_to(
    channels: F32,
    pose_from: Sequence[float],
    pose_to: Sequence[float],
    fwd: npt.ArrayLike,
    right: npt.ArrayLike,
) -> F32:
    """The snapshot ``channels`` ``(C, H, W)`` taken at ``pose_from`` resampled (nearest cell) into the ego frame of
    ``pose_to``; ``fwd`` / ``right`` are the ego grids in metres (``engine.reference.ego_grid``). Cells that land
    outside the snapshot are unknown (channel 0 = 1, the others 0). Poses are
    ``(x east, y north, heading deg + right)``.
    """
    cell, orow, ocol = _grid_geometry(fwd, right)
    f, r = np.asarray(fwd, dtype=np.float64), np.asarray(right, dtype=np.float64)
    st, ct = np.sin(np.radians(pose_to[2])), np.cos(np.radians(pose_to[2]))
    sf, cf = np.sin(np.radians(pose_from[2])), np.cos(np.radians(pose_from[2]))
    dx = pose_to[0] - pose_from[0] + st * f + ct * r
    dy = pose_to[1] - pose_from[1] + ct * f - st * r
    rows = np.rint(orow - (sf * dx + cf * dy) / cell).astype(np.int64)
    cols = np.rint(ocol + (cf * dx - sf * dy) / cell).astype(np.int64)
    h, w = channels.shape[1:]
    inside = (rows >= 0) & (rows < h) & (cols >= 0) & (cols < w)
    out = channels[:, np.clip(rows, 0, h - 1), np.clip(cols, 0, w - 1)]
    fill = np.zeros((channels.shape[0], 1), dtype=np.float32)
    fill[0] = 1.0
    out = np.where(inside[None], out, fill[:, :, None]).astype(np.float32)
    return out


def coord_channels(fwd: npt.ArrayLike, right: npt.ArrayLike) -> F32:
    """``(2, H, W)``: forward m / 20 and right m / 10 of every cell."""
    return np.stack(
        [np.asarray(fwd, dtype=np.float32) / FWD_SCALE_M, np.asarray(right, dtype=np.float32) / RIGHT_SCALE_M]
    )


def _ego(wm: Mapping[str, Any]) -> tuple[F64, F64]:
    h, w = np.asarray(wm["classes"]).shape[1:]
    oc, orow = (int(v) for v in wm["origin"])
    return ego_grid(h, w, oc, orow, float(wm["cellM"]))


def _frame(wm: Mapping[str, Any], k: int, lut: U8) -> F32:
    return frame_channels(wm["classes"][k], wm["conf"][k], wm["surface"][k], wm["object"][k], lut)


def stack_frames(
    wm: Mapping[str, Any], i: int, history_s: Sequence[float] = HISTORY_S, lut: U8 | None = None, max_gap_s: float = 0.5
) -> F32:
    """The ``N_STORED`` (18) channels of frame ``i`` and its warped history (no coordinate channels). The history frame
    of ``h`` seconds is the frame <= i nearest to ``t_i - h`` (unknown when none lies within ``max_gap_s``)."""
    if lut is None:
        raise ValueError("lut is required")
    t = np.asarray(wm["t"], dtype=np.float64)
    pose = np.asarray(wm["pose"], dtype=np.float64)
    fwd, right = _ego(wm)
    cur = _frame(wm, i, lut)
    parts = [cur]
    for h in history_s:
        want = t[i] - h
        k = int(np.argmin(np.abs(t[: i + 1] - want)))
        if abs(t[k] - want) > max_gap_s:
            parts.append(unknown_frame(cur.shape[1:]))
        elif k == i:
            parts.append(cur)
        else:
            parts.append(warp_to(_frame(wm, k, lut), pose[k], pose[i], fwd, right))
    return np.concatenate(parts).astype(np.float32)


def add_coords(stored: F32, fwd: npt.ArrayLike, right: npt.ArrayLike) -> F32:
    """``(N_STORED, H, W)`` (or a batch ``(B, N_STORED, H, W)``) plus the two coordinate channels at the end."""
    c = coord_channels(fwd, right)
    if stored.ndim == 4:
        c = np.broadcast_to(c, (stored.shape[0], *c.shape))
    return np.concatenate([stored, c], axis=-3).astype(np.float32)


def stack_inputs(
    wm: Mapping[str, Any], i: int, history_s: Sequence[float] = HISTORY_S, lut: U8 | None = None, max_gap_s: float = 0.5
) -> F32:
    """The ``(20, H, W)`` float32 input of frame ``i`` (see the module docstring). Causal: only frames <= i are read."""
    fwd, right = _ego(wm)
    return add_coords(stack_frames(wm, i, history_s, lut, max_gap_s), fwd, right)


def quantize(x: F32) -> U8:
    """Stored channels in [0, 1] -> uint8 (x 255, rounded)."""
    q: U8 = np.rint(np.clip(x, 0.0, 1.0) * 255.0).astype(np.uint8)
    return q


def dequantize(q: U8) -> F32:
    return (q.astype(np.float32) / 255.0).astype(np.float32)


def label_kinds(
    hindsight: Mapping[str, Any], xy: npt.ArrayLike, heading_deg: float, fwd: npt.ArrayLike, right: npt.ArrayLike
) -> U8:
    """Training labels of one keyframe: the hindsight map in the ego frame of the REFERENCE pose, 255 unknown /
    1 surface / 2 object (movers are unknown)."""
    k = hindsight_in_snapshot(hindsight, xy, heading_deg, fwd, right)
    return np.where((k == SURFACE) | (k == OBJECT), k, NONE).astype(np.uint8)
