"""LiDAR router (v26.5.0 W3): the run's LiDAR depth score and the LiDAR overlay picture. Both are extras (rule 2): a run
without LiDAR answers ``null`` / 404 and nothing else changes."""

from __future__ import annotations

import json
import re
from typing import Any

import numpy as np
from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse, Response

from lab import recordings
from lab.api.deps import _run
from lab.stages import lidar as stage
from lab.store import runs

router = APIRouter()


@router.get("/api/runs/{run_id}/lidar", response_model=None)
def get_lidar(run_id: str, collision: str | None = None) -> Any:
    """``lidar_score.json`` of the run (the newest collision run's score), or with ``?collision=<cid>`` that collision
    run's own (v26.5.4); ``null`` (no LiDAR on the recording / no depth / not scored)."""
    _run(run_id)
    if collision is not None and not re.fullmatch(r"c\d+", collision):
        raise HTTPException(404, "No such collision run")
    try:
        doc = json.loads(stage.score_path(run_id, collision).read_text())
    except (OSError, ValueError):
        return JSONResponse(None)
    return doc


@router.get("/api/runs/{run_id}/lidar/{index}.png")
def get_lidar_png(run_id: str, index: int) -> Response:
    """LiDAR depth nearest to analysed frame ``index`` (RGBA, unmeasured transparent); 404 without LiDAR."""
    run = _run(run_id)
    try:
        with np.load(runs.run_dir(run_id) / "grids.npz") as z:
            times = z["t"]
    except OSError:
        raise HTTPException(404, "Run has no frames") from None
    if index < 0 or index >= len(times):
        raise HTTPException(404, "No such frame")
    png = stage.lidar_png(recordings.get_recording(run["request"]["recording"]), float(times[index]))
    if png is None:
        raise HTTPException(404, "No LiDAR at this frame")
    return Response(png, media_type="image/png", headers={"Cache-Control": "max-age=86400"})
