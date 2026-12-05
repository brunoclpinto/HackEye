"""Bird's-eye refiner router (v26.4.5): the refined layer of a collision run as PNGs, its status and the rebuild."""

from __future__ import annotations

import threading
from collections import OrderedDict
from typing import Any

import cv2
import numpy as np
from fastapi import APIRouter, HTTPException
from fastapi.responses import Response

from lab import analysis, collisions
from lab.api.deps import _cid, _collision, _run

# collisions/<cid>/birdseye.npz: kind (N,200,200) uint8 (255 unknown / 1 surface / 2 object), pObject / pKnown uint8,
# t, weights.
# One frame per world-map frame (same index as worldmap/{i}.png). Read-only; POST rebuilds it (CPU torch, synchronous).

_CACHE_RUNS = 1
_bs_cache: OrderedDict[tuple[Any, ...], tuple[Any, ...]] = OrderedDict()
_lock = threading.Lock()

router = APIRouter()


def _layer(run_id: str, collision: str | None) -> dict[str, Any]:
    run = _run(run_id)
    if run["status"] != "done":
        raise HTTPException(409, f"Run is {run['status']}, not done")
    cid = _cid(run, collision)
    path = analysis.birdseye_path(run_id, cid)
    try:
        mtime = path.stat().st_mtime_ns
    except FileNotFoundError:
        raise HTTPException(404, "birdseye.npz not available (POST /api/runs/{id}/birdseye builds it)") from None
    key = (run_id, cid)
    with _lock:
        ent = _bs_cache.get(key)
        if ent is None or ent[0] != mtime:
            with np.load(path) as z:
                ent = (mtime, {k: z[k] for k in z.files})
            _bs_cache[key] = ent
        _bs_cache.move_to_end(key)
        while len(_bs_cache) > _CACHE_RUNS:
            _bs_cache.popitem(last=False)
        return ent[1]  # type: ignore[no-any-return]  # untyped cache entry


@router.get("/api/runs/{run_id}/birdseye")
def get_birdseye(run_id: str, collision: str | None = None) -> dict[str, Any]:
    run = _run(run_id)
    if not collisions.ids(run):
        return {"exists": False}
    cid = _cid(run, collision)
    path = analysis.birdseye_path(run_id, cid)
    if not path.exists():
        return {"exists": False, "collision": cid, "weightsAvailable": analysis.birdseye_weights_path().exists()}
    d = _layer(run_id, cid)
    return {
        "exists": True,
        "collision": cid,
        "frames": len(d["t"]),
        "weights": str(d["weights"]) if "weights" in d else None,
        "builtAt": str(path.stat().st_mtime_ns),
    }


@router.post("/api/runs/{run_id}/birdseye")
def build_birdseye(run_id: str, collision: str | None = None) -> dict[str, Any]:
    run = _run(run_id)
    if run["status"] != "done":
        raise HTTPException(409, f"Run is {run['status']}, not done")
    _collision()
    cid = _cid(run, collision)
    try:
        result = analysis.birdseye_pass(run_id, cid)
    except FileNotFoundError as exc:
        raise HTTPException(404, f"{exc} not available (the refiner needs its weights and a world map)") from None
    return {**result, "birdseye": f"/api/runs/{run_id}/birdseye?collision={cid}"}


@router.get("/api/runs/{run_id}/worldmap/birdseye/{index}.png")
def get_birdseye_png(run_id: str, index: int, collision: str | None = None) -> Response:
    """The refined layer of world-map frame ``index``: RGBA, R = G = B = kind (1 surface, 2 object), alpha 255 where the
    refiner knows the cell and 0 where it does not (the coding of ``worldmap/{i}.png``, read the red channel)."""
    d = _layer(run_id, collision)
    if index < 0 or index >= len(d["kind"]):
        raise HTTPException(404, "No such frame")
    kind = np.ascontiguousarray(d["kind"][index], dtype=np.uint8)
    cls = np.where(kind == 255, 0, kind).astype(np.uint8)
    alpha = np.where(kind != 255, 255, 0).astype(np.uint8)
    ok, buf = cv2.imencode(".png", cv2.merge([cls, cls, cls, alpha]))
    if not ok:
        raise HTTPException(500, "PNG encode failed")
    return Response(buf.tobytes(), media_type="image/png", headers={"Cache-Control": "max-age=86400"})
