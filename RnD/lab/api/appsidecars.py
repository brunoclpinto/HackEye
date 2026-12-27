"""App sidecars router (HKA26.2 L2): the live workflow's events, the app-vs-Lab compare and the cost view."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException

from lab.api.deps import _cid, _recording, _run
from lab.features import appsidecars

router = APIRouter()


def _call(fn: Any, *args: Any) -> dict[str, Any]:
    try:
        out: dict[str, Any] = fn(*args)
    except appsidecars.SidecarError as exc:
        raise HTTPException(exc.status, exc.message) from None
    return out


@router.get("/api/recordings/{rec_id}/live")
def get_live(rec_id: str) -> dict[str, Any]:
    """The app's speech / tones / beeps on the video clock, with the audio latency; 404 without a ``.live.jsonl``."""
    return _call(appsidecars.live_doc, _recording(rec_id))


@router.get("/api/recordings/{rec_id}/timings")
def get_timings(rec_id: str) -> dict[str, Any]:
    """Per-stage cost, fps over time, dropped share and thermal timeline; 404 without a ``.timings.jsonl``."""
    return _call(appsidecars.cost_doc, _recording(rec_id))


@router.get("/api/runs/{run_id}/collisions/{cid}/compare-app")
def compare_app(run_id: str, cid: str) -> dict[str, Any]:
    """The app's notifications (A) against this collision run (B): same / changed / onlyA (app) / onlyB (Lab)."""
    run = _run(run_id)
    cid = _cid(run, cid)
    return _call(appsidecars.compare_app, _recording(run["request"]["recording"]), run, cid)
