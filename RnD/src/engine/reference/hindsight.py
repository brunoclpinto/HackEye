"""The hindsight map: a global top-down grid of what the whole run saw, nearest observation wins."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import numpy as np
import numpy.typing as npt

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

__all__ = ["KIND_MOVER", "KIND_OBJECT", "KIND_SURFACE", "KIND_UNKNOWN", "hindsight_map"]

KIND_SURFACE, KIND_OBJECT, KIND_MOVER, KIND_UNKNOWN = 1, 2, 3, 255
_FLUSH_EVERY = 16  # frames collected before the running best-per-cell table is merged
_COORD_OFFSET = 1 << 30  # makes cell indices positive for the packed key
_Table = tuple[npt.NDArray[Any], npt.NDArray[Any], npt.NDArray[Any], npt.NDArray[Any]]


def _pack(ix: npt.NDArray[np.int64], iy: npt.NDArray[np.int64]) -> npt.NDArray[np.int64]:
    return (iy + _COORD_OFFSET) * (1 << 31) + (ix + _COORD_OFFSET)


def _reduce(
    key: npt.NDArray[np.int64],
    rng: npt.NDArray[np.float64],
    conf: npt.NDArray[np.float64],
    kind: npt.NDArray[np.uint8],
) -> _Table:
    """Best observation per cell: the smallest range, ties to the higher confidence."""
    order = np.lexsort((-conf, rng, key))
    key, rng, conf, kind = key[order], rng[order], conf[order], kind[order]
    first = np.ones(len(key), dtype=bool)
    first[1:] = key[1:] != key[:-1]
    return key[first], rng[first], conf[first], kind[first]


def hindsight_map(
    frames: Iterable[Mapping[str, Any]],
    cell_m: float = 0.10,
    max_range_m: float = 6.0,
    obj_min_h: float = 0.3,
    obj_max_h: float = 2.0,
    surf_tol_m: float = 0.15,
) -> dict[str, Any]:
    """Fuse the per-frame world points into one grid. Each frame: ``points`` ``(N, 3)`` (x, y in the ground frame, z up
    with the ground plane at z = 0), ``kinds`` ``(N,)`` uint8, ``conf`` ``(N,)``, ``camera_xy`` ``(2,)``.

    Per point: the range is the horizontal distance to the frame's camera; movers and points beyond ``max_range_m`` are
    skipped; it is an object when its kind is object or ``obj_min_h <= z <= obj_max_h``, a surface when its kind is
    surface and ``|z| <= surf_tol_m``, else skipped. A cell takes the observation with the smallest range of the whole
    run (past and future), ties to the higher confidence.

    Result: ``kind`` ``(H, W)`` uint8 (255 unknown, 1 surface, 2 object), ``rangeM`` ``(H, W)`` float32 (NaN where
    unknown), ``x0`` / ``y0`` (the min corner of cell ``[0, 0]``; row = y, column = x) and ``cellM``."""
    keys: npt.NDArray[Any] = np.empty(0, dtype=np.int64)
    ranges: npt.NDArray[Any] = np.empty(0, dtype=np.float64)
    confs: npt.NDArray[Any] = np.empty(0, dtype=np.float64)
    kinds: npt.NDArray[Any] = np.empty(0, dtype=np.uint8)
    pend: list[_Table] = []

    def flush() -> None:
        nonlocal keys, ranges, confs, kinds, pend
        if not pend:
            return
        parts: list[_Table] = [(keys, ranges, confs, kinds), *pend]
        keys, ranges, confs, kinds = _reduce(
            np.concatenate([p[0] for p in parts]),
            np.concatenate([p[1] for p in parts]),
            np.concatenate([p[2] for p in parts]),
            np.concatenate([p[3] for p in parts]),
        )
        pend = []

    for n, frame in enumerate(frames, start=1):
        pts = np.asarray(frame["points"], dtype=np.float64).reshape(-1, 3)
        if len(pts):
            kind_in = np.asarray(frame["kinds"], dtype=np.uint8)
            conf_in = np.asarray(frame["conf"], dtype=np.float64)
            cam = np.asarray(frame["camera_xy"], dtype=np.float64)
            rng = np.hypot(pts[:, 0] - cam[0], pts[:, 1] - cam[1])
            z = pts[:, 2]
            obj = (kind_in == KIND_OBJECT) | ((z >= obj_min_h) & (z <= obj_max_h))
            surf = (kind_in == KIND_SURFACE) & (np.abs(z) <= surf_tol_m)
            keep = (kind_in != KIND_MOVER) & (rng <= max_range_m) & (obj | surf) & np.isfinite(rng)
            if keep.any():
                ix = np.floor(pts[keep, 0] / cell_m).astype(np.int64)
                iy = np.floor(pts[keep, 1] / cell_m).astype(np.int64)
                k_out = np.where(obj[keep], KIND_OBJECT, KIND_SURFACE).astype(np.uint8)
                pend.append(_reduce(_pack(ix, iy), rng[keep], conf_in[keep], k_out))
        if n % _FLUSH_EVERY == 0:
            flush()
    flush()
    if not len(keys):
        return {
            "kind": np.full((1, 1), KIND_UNKNOWN, dtype=np.uint8),
            "rangeM": np.full((1, 1), np.nan, dtype=np.float32),
            "x0": 0.0,
            "y0": 0.0,
            "cellM": float(cell_m),
        }
    iy = keys // (1 << 31) - _COORD_OFFSET
    ix = keys % (1 << 31) - _COORD_OFFSET
    i0, j0 = int(iy.min()), int(ix.min())
    kind_grid = np.full((int(iy.max()) - i0 + 1, int(ix.max()) - j0 + 1), KIND_UNKNOWN, dtype=np.uint8)
    range_grid = np.full(kind_grid.shape, np.nan, dtype=np.float32)
    kind_grid[iy - i0, ix - j0] = kinds
    range_grid[iy - i0, ix - j0] = ranges
    return {"kind": kind_grid, "rangeM": range_grid, "x0": j0 * cell_m, "y0": i0 * cell_m, "cellM": float(cell_m)}
