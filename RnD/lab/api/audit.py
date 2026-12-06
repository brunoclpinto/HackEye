"""Audit router (v26.5.6): the speech / beep labels of an existing collision run, read-only (``lab.stages.audit``)."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, HTTPException

from lab import collisions, recordings
from lab.api import rundata
from lab.api.deps import _cid, _run
from lab.stages import audit as stage

router = APIRouter()


@router.get("/api/runs/{run_id}/collisions/{cid}/audit")
def get_audit(run_id: str, cid: str) -> dict[str, Any]:
    """Every speech line and beeps episode of collision ``cid`` labelled real / wrong / phantom / beside / unknown /
    surface (CONTRACTS 8.4).
    Nothing is re-run and the collision directory is not written: the labels come from its ``hazards.json`` /
    ``events.json`` and the
    recording's LiDAR; the result is cached in ``runs/<id>/audit/<cid>.json``. ``lidar`` false = only the track and
    lane tests ran."""
    run = _run(run_id)
    if run["status"] != "done":
        raise HTTPException(409, f"Run is {run['status']}, not done")
    cid = _cid(run, cid)
    cdir = collisions.collision_dir(run_id, cid)

    def load() -> tuple[dict[str, Any], list[dict[str, Any]]]:
        ent = rundata._hazards_doc(run_id, cid)
        try:
            events = json.loads((cdir / "events.json").read_text())["events"]
        except (OSError, ValueError, KeyError):
            raise HTTPException(404, "events.json not available (collision pass has not run)") from None
        return {"frames": ent["frames"], "settings": ent["head"]["settings"]}, events

    if not (cdir / "hazards.json").exists():
        raise HTTPException(404, "hazards.json not available (collision pass has not run)")
    rec = recordings.get_recording(run["request"]["recording"])
    return stage.cached_audit(run_id, cid, cdir, rec, load)
