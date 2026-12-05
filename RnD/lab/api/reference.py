"""Reference router (v26.4.0): build, read, cancel and picture of the offline reference of a run."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse, Response

from lab.api.deps import _run
from lab.jobs import reference as jobs_reference
from lab.stages import reference as stage
from lab.store import errors

router = APIRouter()


@router.post("/api/runs/{run_id}/reference", status_code=202)
def start_reference(run_id: str) -> dict[str, Any]:
    """Start the offline-reference job (a background thread); 202 with the ``running`` document. 409 while an analysis,
    a collision re-run or another reference build runs, or when the run is not done / has no collision run."""
    run = _run(run_id)
    if run["status"] != "done":
        raise HTTPException(409, f"Run is {run['status']}, not done")
    try:
        started: dict[str, Any] = jobs_reference.start_job(run_id)
        return started
    except errors.RunConflict as exc:
        raise HTTPException(409, str(exc)) from None
    except errors.RunError as exc:
        raise HTTPException(422, str(exc)) from None


@router.get("/api/runs/{run_id}/reference", response_model=None)
def get_reference(run_id: str) -> Any:
    """``reference.json`` of the run, or 404 ``{"status": "missing"}``. A ``running`` document without a live job (the
    Lab restarted mid-build) reads as an error."""
    _run(run_id)
    path = stage.doc_path(run_id)
    try:
        doc = json.loads(path.read_text())
    except (OSError, ValueError):
        return JSONResponse({"status": "missing"}, status_code=404)
    if doc.get("status") == "running" and jobs_reference.active_run() != run_id:
        doc = {**doc, "status": "error", "error": "The build was interrupted (the Lab restarted)"}
    return doc


@router.get("/api/runs/{run_id}/reference/score")
def get_reference_score(run_id: str, cid: str | None = None) -> dict[str, Any]:
    """The run scored against the library reference of its recording (v26.4.3; CPU, seconds, read-only apart from
    ``runs/<id>/reference-score.json``): ``{recording, runId, cid, referenceRunId, depthKind, metrics}``. ``cid``
    defaults to the latest collision run. 404 without a library reference or for an unknown ``cid``; 422 when the
    run has no usable collision run."""
    run = _run(run_id)
    if cid is not None and cid not in (run.get("collisions") or []):
        raise HTTPException(404, f"Unknown collision run: {cid}")
    try:
        return stage.score_against_library(run_id, cid)
    except stage.NoLibraryReference as exc:
        raise HTTPException(404, str(exc)) from None
    except (RuntimeError, errors.RunError) as exc:
        raise HTTPException(422, str(exc)) from None


@router.delete("/api/runs/{run_id}/reference/job")
def cancel_reference(run_id: str) -> dict[str, Any]:
    _run(run_id)
    if not jobs_reference.cancel_job(run_id):
        raise HTTPException(409, "No reference build is running for this run; nothing to cancel")
    return {"cancelled": run_id}


@router.get("/api/runs/{run_id}/reference/png")
def get_reference_png(run_id: str) -> Response:
    """The top-down image (hindsight map, reference path, Lab path); the Lab adds ``?v=<builtAt>`` to bust the cache."""
    _run(run_id)
    try:
        data = (stage.reference_dir(run_id) / "reference.png").read_bytes()
    except OSError:
        raise HTTPException(404, "reference.png not available (POST /api/runs/{id}/reference builds it)") from None
    return Response(data, media_type="image/png", headers={"Cache-Control": "max-age=86400"})
