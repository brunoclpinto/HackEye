"""Decision-head router (v26.4.8): the active weights with their fold scores, and the Retrain job."""

# ruff: noqa: E501

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException

from lab import reviews
from lab.jobs import decision as jobs_decision
from lab.stages import decision as stage
from lab.store import errors

router = APIRouter()


@router.get("/api/decision")
def get_decision() -> dict[str, Any]:
    """``{active, base, foldScores, last, job}``: the weights the pass reads (path, date, size, thresholds), whether the retrain base
    exists, the leave-one-review-out scores of the training report, the last retrain and the job's state."""
    return {**stage.status(), "job": jobs_decision.status()}


@router.post("/api/decision/retrain", status_code=202)
def post_retrain() -> dict[str, Any]:
    """Rebuild the review rows (fixtures + the Lab's current reviews) and fine-tune from the distilled weights in a background
    thread (CPU); 202 with the ``running`` document. 409 while a retrain runs, 404 without the distilled base weights, 503 without the HackEye-Models repo mount."""
    if not stage.base_path().is_file() or not stage.replay_path().is_file():
        raise HTTPException(
            404,
            f"The retrain base {stage.base_path()} is missing (learned/decision/train.py of HackEye-Models writes it)",
        )
    try:
        stage.repo_tool_dirs()
    except stage.ModelsRepoMissing as exc:
        raise HTTPException(503, str(exc)) from None
    annotations = {rec: reviews.list_annotations(rec)["annotations"] for rec in reviews.recordings_with_reviews()}
    try:
        started: dict[str, Any] = jobs_decision.start_retrain(annotations)
        return started
    except errors.RunConflict as exc:
        raise HTTPException(409, str(exc)) from None
