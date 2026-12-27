"""Notification reviews: the user's ground truth about what the Lab should say or beep (§10, §14).

Reviews belong to the *recording*, not to a run: what should be spoken at a
given recording time stays true across re-analysis and new collision
versions. Each verdict snapshots the notification (speech phrase or beeps episode) it judged plus the run,
collision run (`collisionId`, v26.2.8: verdicts are per collision run) and collision version it came from; `added`
annotations are phrases the system
missed. One JSON file per recording (`LAB_DIR/reviews/<recId>.json`), written
atomically. A process-wide lock serialises read-modify-write (the endpoints
run in a threadpool); files are small, so one lock is enough.

Validation raises ReviewError(status, message); server.py maps it to HTTP.
The export joins each annotation with the hazards/events of the run it was
made against (nearest analysed frame, non-"none" items, ego, surface, nearby
speech) so the file can be analysed offline without the run directories.
"""

from __future__ import annotations

import bisect
import json
import secrets
import sys
import threading
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

from lab.store import collision_docs, constants, recordings, runs
from lab.store.util import _atomic_write_json

if TYPE_CHECKING:
    from pathlib import Path

# its own global, independent of `recordings.LAB_DIR` and `runs.LAB_DIR` (p5-00 decision 1)
LAB_DIR = recordings.LAB_DIR

VERDICTS = ("correct", "incorrect", "remove")
ROLES = ("context", "surface", "feature", "danger", "final", "other")
KINDS = ("verdict", "added")
MAX_NOTE = 2000
MAX_TEXT = 300
NEARBY_SECONDS = 3.0
TYPES = ("speech", "beeps")
# HKA26.2 L2: who made the notification a verdict judges (the Lab's pass, or the app's live workflow)
SOURCES = ("lab", "app")
_EVENT_KEYS = (
    "t",
    "text",
    "role",
    "trackId",
    "urgency",
    "clock",
    "type",
    "tEnd",
    "label",
    "minSteps",
    "clockText",
    "predicted",
)

_lock = threading.Lock()


class ReviewError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def _log(msg: str) -> None:
    print(f"[reviews] {msg}", file=sys.stderr, flush=True)


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")  # noqa: UP017


def _path(rec_id: str) -> Path:
    path: Path = LAB_DIR / "reviews" / f"{rec_id}.json"  # LAB_DIR comes from the untyped-or-typed recordings store
    return path


def _load(rec_id: str) -> dict[str, Any]:
    try:
        doc = json.loads(_path(rec_id).read_text())
        if isinstance(doc, dict) and isinstance(doc.get("annotations"), list):
            return doc
    except FileNotFoundError:
        pass
    except (OSError, ValueError) as exc:
        _log(f"{rec_id}: unreadable review file ({exc}); treating as empty")
    return {"recording": rec_id, "annotations": []}


def _save(rec_id: str, doc: dict[str, Any]) -> None:
    if doc["annotations"]:
        _atomic_write_json(_path(rec_id), doc)
    else:
        _path(rec_id).unlink(missing_ok=True)


def _sorted(annotations: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(annotations, key=lambda a: (a.get("t", 0.0), a.get("createdAt", "")))


def match_key(ann: dict[str, Any]) -> tuple[Any, ...]:
    ev = ann["event"]
    key = (
        ann.get("runId"),
        ann.get("collisionId") or "c1",
        ann.get("collisionVersion"),
        round(float(ev["t"]), 3),
        ev["text"],
    )
    # an app verdict never matches a Lab one at the same time and text; Lab keys stay as they were
    return (*key, "app") if ann.get("source") == "app" else key


# --------------------------------------------------------------------------
# Validation helpers
# --------------------------------------------------------------------------


def _bad(msg: str) -> ReviewError:
    return ReviewError(422, msg)


def _check_note(v: Any) -> str:
    if v is None:
        return ""
    if not isinstance(v, str):
        raise _bad("note must be a string")
    if len(v) > MAX_NOTE:
        raise _bad(f"note must be at most {MAX_NOTE} characters")
    return v


def _check_verdict(v: Any) -> str:
    if v not in VERDICTS:
        raise _bad(f"verdict must be one of {list(VERDICTS)}")
    return v  # type: ignore[no-any-return]  # v is in VERDICTS


def _check_role(v: Any) -> str:
    if v not in ROLES:
        raise _bad(f"role must be one of {list(ROLES)}")
    return v  # type: ignore[no-any-return]  # v is in ROLES


def _check_t(v: Any, duration: float) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v:  # noqa: PLR0124
        raise _bad("t must be a number")
    if not 0 <= v <= duration:
        raise _bad(f"t must be within 0..{duration:g} (recording duration)")
    return float(v)


def _check_type(v: Any) -> str:
    if v not in TYPES:
        raise _bad(f"type must be one of {list(TYPES)}")
    return v  # type: ignore[no-any-return]  # v is in TYPES


def _check_t_end(v: Any, t: float, duration: float) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v:  # noqa: PLR0124
        raise _bad("tEnd must be a number")
    if not t < v <= duration:
        raise _bad(f"tEnd must be greater than t and at most {duration:g} (recording duration)")
    return float(v)


def _check_text(v: Any) -> str:
    if not isinstance(v, str) or not v.strip():
        raise _bad("text is required")
    if len(v) > MAX_TEXT:
        raise _bad(f"text must be at most {MAX_TEXT} characters")
    return v.strip()


def _check_source(v: Any) -> str:
    if v is None:
        return "lab"
    if v not in SOURCES:
        raise _bad(f"source must be one of {list(SOURCES)}")
    return v  # type: ignore[no-any-return]  # v is in SOURCES


def _check_run(body: dict[str, Any]) -> dict[str, Any] | None:
    """The run named by body['runId'] (404 if unknown), or None if not given."""
    run_id = body.get("runId")
    if run_id is None:
        return None
    run = runs.get_run(run_id) if isinstance(run_id, str) and constants.RUN_ID_RE.match(run_id) else None
    if run is None:
        raise ReviewError(404, f"Unknown run: {run_id}")
    return run  # type: ignore[no-any-return]  # lab.store.runs is untyped


# --------------------------------------------------------------------------
# CRUD
# --------------------------------------------------------------------------


def list_annotations(rec_id: str) -> dict[str, Any]:
    with _lock:
        doc = _load(rec_id)
    return {"recording": rec_id, "annotations": _sorted(doc["annotations"])}


def create(rec_id: str, duration: float, body: dict[str, Any]) -> dict[str, Any]:
    kind = body.get("kind")
    if kind not in KINDS:
        raise _bad(f"kind must be one of {list(KINDS)}")
    run = _check_run(body)
    source = _check_source(body.get("source"))
    ann: dict[str, Any] = {"id": secrets.token_hex(4), "kind": kind}
    if source == "app":  # stored only for app events; a missing `source` means "lab" (older files stay as they are)
        if kind != "verdict":
            raise _bad("source app only applies to verdicts")
        ann["source"] = "app"

    if kind == "verdict":
        ann["verdict"] = _check_verdict(body.get("verdict"))
        ann["note"] = _check_note(body.get("note"))
        ev = body.get("event")
        if not isinstance(ev, dict):
            raise _bad("event is required for a verdict")
        if run is None:
            raise _bad("runId is required for a verdict")
        ev_t = _check_t(ev.get("t"), duration)
        ev_text = ev.get("text")
        if not isinstance(ev_text, str) or not ev_text:
            raise _bad("event.text is required")
        ann["t"] = ev_t
        ann["event"] = {k: ev[k] for k in _EVENT_KEYS if k in ev}
        ann["event"]["t"] = ev_t
        if "predicted" in ann["event"] and not isinstance(ann["event"]["predicted"], dict):
            del ann["event"]["predicted"]  # v26.2.12: only the predictive-speech block (a dict) is kept
        if "type" in ev:
            _check_type(ev["type"])
        if "tEnd" in ev:
            ann["event"]["tEnd"] = _check_t_end(ev["tEnd"], ev_t, duration)
    else:
        ann["t"] = _check_t(body.get("t"), duration)
        ann["text"] = _check_text(body.get("text"))
        ann["role"] = _check_role(body.get("role", "danger"))
        ann["note"] = _check_note(body.get("note"))
        ann["type"] = _check_type(body.get("type", "speech"))
        if ann["type"] == "beeps":
            ann["tEnd"] = _check_t_end(body.get("tEnd"), ann["t"], duration)
        elif body.get("tEnd") is not None:
            raise _bad("tEnd only applies to type beeps")

    if run is not None:
        ann["runId"] = run["id"]
        cid = body.get("collisionId")
        if cid is None:
            cid = (run.get("collisions") or [None])[-1]
        if cid is not None and cid not in (run.get("collisions") or []):
            raise ReviewError(404, f"Unknown collision run: {cid}")
        if cid is not None:
            ann["collisionId"] = cid
        cdoc = collision_docs.read_doc(run["id"], cid) if cid else None
        ann["collisionVersion"] = (
            body.get("collisionVersion") or (cdoc or {}).get("collisionVersion") or run.get("collisionVersion")
        )
        if kind == "verdict":
            ann["analysisVersion"] = run.get("analysisVersion")
            ann["modelName"] = run.get("modelName")
    now = _now()
    ann["createdAt"] = ann["updatedAt"] = now

    auto_events = (
        # an app verdict never counts the Lab's earlier events correct
        _run_notifications(run["id"], ann["collisionId"])
        if run is not None and ann.get("collisionId") and source == "lab"
        else []
    )
    with _lock:
        doc = _load(rec_id)
        if kind == "verdict":
            key = match_key(ann)
            for other in doc["annotations"]:
                if other.get("kind") == "verdict" and match_key(other) == key:
                    raise ReviewError(409, f"This event already has a verdict ({other['id']}); update it instead")
        autos = _auto_correct(doc, run, ann, auto_events) if auto_events else []  # type: ignore[arg-type]  # run is set here
        doc["annotations"].append(ann)
        doc["annotations"].extend(autos)
        doc["annotations"] = _sorted(doc["annotations"])
        _save(rec_id, doc)
    _log(f"{rec_id}: + {kind} {ann['id']} at t={ann['t']}" + (f" (+{len(autos)} auto correct)" if autos else ""))
    if autos:
        return {**ann, "autoCreated": autos}  # response only; the stored annotation does not carry it
    return ann


def _run_notifications(run_id: str, cid: str) -> list[dict[str, Any]]:
    """Every notification (speech phrase, beeps / soft / crosswalk episode) of one collision run, from its
    events.json."""
    try:
        events = json.loads((collision_docs.collision_dir(run_id, cid) / "events.json").read_text()).get("events", [])
    except (OSError, ValueError):
        return []
    return [
        e
        for e in events
        if e.get("type") in TYPES
        and isinstance(e.get("t"), (int, float))
        and isinstance(e.get("text"), str)
        and e["text"]
    ]


def _auto_correct(
    doc: dict[str, Any], run: dict[str, Any], new: dict[str, Any], events: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """v26.2.14: reviewing something at time t counts every earlier notification of the same collision run that has no
    verdict as correct
    (`auto: true`; the user can change or remove it like any verdict, which drops the flag). Deleting the later
    verdict keeps them."""
    taken = {match_key(a) for a in doc["annotations"] if a.get("kind") == "verdict" and a.get("runId")}
    out = []
    now = _now()
    for ev in sorted(events, key=lambda e: e["t"]):
        if ev["t"] >= new["t"]:
            break
        a: dict[str, Any] = {
            "id": secrets.token_hex(4),
            "kind": "verdict",
            "verdict": "correct",
            "auto": True,
            "note": "",
            "t": float(ev["t"]),
            "event": {k: ev[k] for k in _EVENT_KEYS if k in ev},
            "runId": run["id"],
            "collisionId": new["collisionId"],
            "collisionVersion": new.get("collisionVersion"),
            "analysisVersion": run.get("analysisVersion"),
            "modelName": run.get("modelName"),
            "createdAt": now,
            "updatedAt": now,
        }
        if "predicted" in a["event"] and not isinstance(a["event"]["predicted"], dict):
            del a["event"]["predicted"]
        key = match_key(a)
        if key in taken:
            continue
        taken.add(key)
        out.append(a)
    return out


def update(rec_id: str, duration: float, ann_id: str, body: dict[str, Any]) -> dict[str, Any]:
    with _lock:
        doc = _load(rec_id)
        ann = next((a for a in doc["annotations"] if a["id"] == ann_id), None)
        if ann is None:
            raise ReviewError(404, f"Unknown annotation: {ann_id}")
        kind = ann["kind"]
        new = dict(ann)
        if "auto" in new and ("verdict" in body or "note" in body):
            del new["auto"]  # v26.2.14: the user took over an auto-counted verdict
        if "note" in body:
            new["note"] = _check_note(body["note"])
        if "verdict" in body:
            if kind != "verdict":
                raise _bad("verdict only applies to verdict annotations")
            new["verdict"] = _check_verdict(body["verdict"])
        for field in ("t", "text", "role", "tEnd"):
            if field in body:
                if kind != "added":
                    raise _bad(f"{field} can only be changed on added annotations")
                if field == "tEnd":
                    continue
                new[field] = {"t": lambda v: _check_t(v, duration), "text": _check_text, "role": _check_role}[field](
                    body[field]
                )
        if kind == "added":
            if "tEnd" in body and new.get("type", "speech") != "beeps":
                raise _bad("tEnd only applies to type beeps")
            if new.get("type") == "beeps":
                new["tEnd"] = _check_t_end(body.get("tEnd", new.get("tEnd")), new["t"], duration)
        new["updatedAt"] = _now()
        doc["annotations"] = _sorted([new if a["id"] == ann_id else a for a in doc["annotations"]])
        _save(rec_id, doc)
    _log(f"{rec_id}: ~ {ann_id}")
    return new


def delete(rec_id: str, ann_id: str) -> None:
    with _lock:
        doc = _load(rec_id)
        kept = [a for a in doc["annotations"] if a["id"] != ann_id]
        if len(kept) == len(doc["annotations"]):
            raise ReviewError(404, f"Unknown annotation: {ann_id}")
        doc["annotations"] = kept
        _save(rec_id, doc)
    _log(f"{rec_id}: - {ann_id}")


def count_for_collision(rec_id: str, run_id: str, cid: str) -> int:
    """Reviews (verdicts and added notes) made against collision run `cid` of `run_id`; one without a collisionId
    counts for c1."""
    with _lock:
        anns = _load(rec_id)["annotations"]
    return sum(1 for a in anns if a.get("runId") == run_id and (a.get("collisionId") or "c1") == cid)


def delete_for_collision(rec_id: str, run_id: str, cid: str) -> int:
    """v26.5.8 follow-up: drop every review of collision run `cid` (same match as `count_for_collision`).

    Returns how many."""
    with _lock:
        doc = _load(rec_id)
        anns = doc["annotations"]
        kept = [a for a in anns if not (a.get("runId") == run_id and (a.get("collisionId") or "c1") == cid)]
        n = len(doc["annotations"]) - len(kept)
        if n:
            doc["annotations"] = kept
            _save(rec_id, doc)
    if n:
        _log(f"{rec_id}: - {n} reviews of {run_id}/{cid}")
    return n


def recordings_with_reviews() -> list[str]:
    d = LAB_DIR / "reviews"
    return sorted(p.stem for p in d.glob("*.json")) if d.is_dir() else []


# --------------------------------------------------------------------------
# Export
# --------------------------------------------------------------------------


class _RunData:
    """hazards.json / events.json of one run, loaded once per export."""

    def __init__(self, run_id: str, cid: str | None):
        self.settings: dict[str, Any] | None = None
        self.frames: list[dict[str, Any]] = []
        self.frame_ts: list[float] = []
        self.speech: list[dict[str, Any]] = []
        self.beeps: list[dict[str, Any]] = []
        base = collision_docs.collision_dir(run_id, cid) if cid else runs.run_dir(run_id)
        doc = collision_docs.read_doc(run_id, cid) if cid else None
        if doc:
            self.settings = {
                "collisionId": cid,
                "settings": doc.get("settings"),
                "resolved": doc.get("resolved"),
                "overrides": doc.get("overrides") or {},
            }
        try:
            self.frames = json.loads((base / "hazards.json").read_text()).get("frames", [])
            self.frame_ts = [f["t"] for f in self.frames]
            events = json.loads((base / "events.json").read_text()).get("events", [])
            self.speech = [e for e in events if e.get("type") == "speech"]
            self.beeps = [e for e in events if e.get("type") == "beeps"]
        except (OSError, ValueError, KeyError) as exc:
            _log(f"export: run {run_id} data unavailable ({exc})")

    def context(self, t: float) -> dict[str, Any] | None:
        if not self.frames:
            return None
        i = bisect.bisect_left(self.frame_ts, t)
        cands = [j for j in (i - 1, i) if 0 <= j < len(self.frames)]
        f = self.frames[min(cands, key=lambda j: abs(self.frame_ts[j] - t))]
        region = f.get("region")
        return {
            "frameT": f["t"],
            "items": [h for h in f.get("hazards", []) if h.get("role") != "none"],
            "ego": f.get("ego"),
            "surface": (region or {}).get("surface"),
            "surfaceLabel": (region or {}).get("label"),
            "horizonY": f.get("horizonY"),
            "nearbySpeech": [e for e in self.speech if abs(e["t"] - t) <= NEARBY_SECONDS],
            "nearbyBeeps": [
                e for e in self.beeps if e["t"] - NEARBY_SECONDS <= t <= e.get("tEnd", e["t"]) + NEARBY_SECONDS
            ],
        }


def export(rec_ids: list[str]) -> dict[str, Any]:
    cache: dict[tuple[Any, ...], _RunData] = {}
    out = []
    for rec_id in rec_ids:
        with _lock:
            anns = _sorted(_load(rec_id)["annotations"])
        summary = {"correct": 0, "incorrect": 0, "remove": 0, "added": 0}
        enriched = []
        for a in anns:
            summary["added" if a["kind"] == "added" else a["verdict"]] += 1
            run_id = a.get("runId")
            ctx = None
            if run_id:
                cid = a.get("collisionId") or "c1"
                key = (run_id, cid)
                data = cache.get(key) or cache.setdefault(key, _RunData(run_id, cid))
                ctx = data.context(a["t"])
                extra = {"collisionId": cid, **(data.settings or {})}
            else:
                extra = {}
            # `source` only for app verdicts (HKA26.2): a Lab verdict (no `source`) exports as it always did
            enriched.append({**a, **extra, "context": ctx})
        out.append({"recording": rec_id, "summary": summary, "annotations": enriched})
    return {"exportedAt": _now(), "recordings": out}
