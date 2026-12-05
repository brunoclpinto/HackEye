"""References router (v26.4.1): the reference library (``HACKEYE_REFERENCE_DIR``, one folder per recording), its listing
with the self-check flags, the picture and the user's review of each reference (``<lib>/<rec>/review.json``)."""

from __future__ import annotations

import json
import math
import re
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from lab.stages import reference as stage
from lab.store import util

if TYPE_CHECKING:
    from pathlib import Path

router = APIRouter()

VERDICTS = ("good", "usable", "bad")
_REC_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
GPS_BAND = (0.9, 1.1)


def _read(path: Path) -> dict[str, Any] | None:
    try:
        doc = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    return doc if isinstance(doc, dict) else None


def _rec_dir(rec: str) -> Path:
    """The library folder of ``rec`` (404 for an unsafe name, a missing folder or a folder without a reference)."""
    d = stage.library_dir() / rec
    if not _REC_RE.match(rec) or not (d / "reference" / "reference.json").is_file():
        raise HTTPException(404, f"Unknown reference: {rec}")
    return d


def _flags(pose: dict[str, Any], gait: dict[str, Any], chain: dict[str, Any]) -> list[str]:
    flags = []
    gps = pose.get("gpsRatio")
    if gps is not None and not GPS_BAND[0] <= gps <= GPS_BAND[1]:
        flags.append("gps")
    if gait.get("ok") is False:
        flags.append("gait")
    if chain.get("anchored") is not None and chain["anchored"] < chain.get("windows", 0) - 1:
        flags.append("anchor")
    return flags


def _row(rec: str, d: Path) -> dict[str, Any] | None:
    doc = _read(d / "reference" / "reference.json")
    if doc is None or doc.get("status") != "done":
        return None
    run = _read(d / "run.json") or {}
    req = run.get("request") or {}
    metrics = doc.get("metrics") or {}
    pose = metrics.get("pose") or {}
    chain = metrics.get("chain") or {}
    settings = doc.get("settings") or {}
    gait = pose.get("gait") or {"ok": None, "reason": "not computed"}
    return {
        "recording": rec,
        "runId": doc.get("runId"),
        "builtAt": doc.get("builtAt"),
        "version": doc.get("version"),
        "range": [req.get("start"), req.get("end")],
        "source": {"w": settings.get("srcW"), "h": settings.get("srcH")},
        "pose": {
            "pathM": pose.get("pathM"),
            "durationS": pose.get("durationS"),
            "gpsRatio": pose.get("gpsRatio"),
            "refVsGyroDeg": (pose.get("refVsGyro") or {}).get("headingErrDeg"),
            "labSpeedRatio": (pose.get("labVsRef") or {}).get("speedRatio"),
        },
        "gait": gait,
        "chain": {"anchored": chain.get("anchored"), "windows": chain.get("windows")},
        "flags": _flags(pose, gait, chain),
        "review": _read(d / "review.json"),
    }


def library_reviews() -> dict[str, dict[str, Any]]:
    """``{recording: review}`` of every library folder that has one (the reviews export)."""
    out: dict[str, dict[str, Any]] = {}
    lib = stage.library_dir()
    if not lib.is_dir():
        return out
    for d in sorted(lib.iterdir()):
        rv = _read(d / "review.json") if d.is_dir() else None
        if rv is not None:
            out[d.name] = rv
    return out


@router.get("/api/references")
def list_references() -> list[dict[str, Any]]:
    lib = stage.library_dir()
    if not lib.is_dir():
        return []
    rows = [_row(d.name, d) for d in sorted(lib.iterdir()) if d.is_dir()]
    return [r for r in rows if r is not None]


@router.get("/api/references/{rec}/png")
def reference_png(rec: str) -> FileResponse:
    png = _rec_dir(rec) / "reference" / "reference.png"
    if not png.is_file():
        raise HTTPException(404, "No picture")
    return FileResponse(png, media_type="image/png")


@router.get("/api/references/{rec}/review")
def get_review(rec: str) -> dict[str, Any]:
    review = _read(_rec_dir(rec) / "review.json")
    if review is None:
        raise HTTPException(404, "No review yet")
    return review


def _num(v: Any) -> float:
    if isinstance(v, bool) or not isinstance(v, int | float) or not math.isfinite(v):
        raise HTTPException(422, "badRanges must be pairs of numbers")
    return float(v)


@router.put("/api/references/{rec}/review")
def put_review(rec: str, body: dict[str, Any]) -> dict[str, Any]:
    d = _rec_dir(rec)
    verdict = body.get("verdict")
    if verdict is not None and verdict not in VERDICTS:
        raise HTTPException(422, f"verdict must be one of {', '.join(VERDICTS)} or null")
    note = body.get("note", "")
    if not isinstance(note, str):
        raise HTTPException(422, "note must be a string")
    raw = body.get("badRanges", [])
    if not isinstance(raw, list):
        raise HTTPException(422, "badRanges must be a list")
    row = _row(rec, d) or {}
    lo, hi = row.get("range") or [None, None]
    lo = 0.0 if lo is None else float(lo)
    ranges: list[list[float]] = []
    for item in raw:
        if not isinstance(item, list | tuple) or len(item) != 2:
            raise HTTPException(422, "badRanges must be [start, end] pairs")
        s, e = _num(item[0]), _num(item[1])
        if s >= e:
            raise HTTPException(422, f"range {s}-{e}: start must be before end")
        if s < lo or (hi is not None and e > float(hi)):
            raise HTTPException(422, f"range {s}-{e} is outside the reference ({lo}-{hi} s)")
        ranges.append([s, e])
    review = {"verdict": verdict, "badRanges": ranges, "note": note, "updatedAt": util._now()}
    util._write_json(d / "review.json", review)
    return review
