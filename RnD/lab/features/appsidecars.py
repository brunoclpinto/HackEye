"""The HackEye app's live-workflow sidecars in the Lab (HKA26.2 L2, v26.5.22): ``<name>.live.jsonl`` and
``<name>.timings.jsonl`` (``common/docs/device-parity.md`` section 4).

* ``read_live`` / ``live_doc``: the app's speech, tones and beeps on the VIDEO clock (``frameT - firstFrameHostT``),
  with the audio latency (``spokenT`` / ``playedT`` minus ``frameT``).
* ``compare_app``: the app's notifications against a Lab collision run, through ``compare.match_events``
  (A = the app, B = the Lab).
* ``cost_doc``: per-stage cost (p50 / p90 / mean), fps reached over time, dropped share, thermal timeline, top stages.

Both files are JSON Lines, append-only and crash safe: an unreadable line (a truncated last line) is skipped, a
missing ``end`` line is ``truncated: true``. Pure apart from reading the files and, for the compare, the collision
run's ``events.json``.
"""

from __future__ import annotations

import json
import math
import statistics
from pathlib import Path
from typing import Any

import numpy as np

from lab.features import compare
from lab.store import requests

TOP_STAGES = 5
FPS_BIN_S = 1.0
APP_TYPES = ("speech", "beeps")  # the types the compare matches (tones are left out, as the Lab-vs-Lab compare does)


class SidecarError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def _lines(path: Path) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    try:
        with path.open("r", encoding="utf-8", errors="replace") as f:
            for raw in f:
                raw = raw.strip()
                if not raw:
                    continue
                try:
                    o = json.loads(raw)
                except ValueError:
                    continue  # a truncated last line
                if isinstance(o, dict) and isinstance(o.get("type"), str):
                    out.append(o)
    except OSError as exc:
        raise SidecarError(404, f"cannot read {path.name}: {exc.strerror}") from None
    return out


def _num(v: Any) -> float | None:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    f = float(v)
    return f if math.isfinite(f) else None


def sidecar_path(rec: dict[str, Any], key: str) -> Path:
    """The ``timings`` / ``live`` file of a recording dict (404 when it has none)."""
    ref = rec.get(key)
    if not ref:
        raise SidecarError(404, f"recording {rec.get('id')} has no {key} sidecar")
    return Path(str(ref))


def _percentile(vals: list[float], q: float) -> float:
    return float(np.percentile(np.asarray(vals, dtype=float), q))


# --------------------------------------------------------------------------
# live.jsonl
# --------------------------------------------------------------------------


def read_live(path: Path, t0: float) -> dict[str, Any]:
    """The live sidecar as ``{"header", "end", "truncated", "events"}`` with every event on the video clock.

    ``t`` = ``frameT - t0`` (the analysed frame's camera time, like the Lab's ``events.json`` ``t``; ``t - t0`` when a
    line has no ``frameT``). A ``beeps`` episode is shifted by the same amount (``tEnd`` follows ``t``). ``spokenT`` /
    ``playedT`` stay host times; ``latencyS`` = ``spokenT`` (``playedT`` for a tone) minus the line's frame time, None
    while it is missing or the line is ``skipped``."""
    header: dict[str, Any] = {}
    end: dict[str, Any] | None = None
    events: list[dict[str, Any]] = []
    for o in _lines(path):
        typ = o["type"]
        if typ == "header":
            header = header or o
        elif typ == "end":
            end = o
        elif typ in ("speech", "tone", "beeps"):
            host_t = _num(o.get("t"))
            frame_t = _num(o.get("frameT"))
            base = frame_t if frame_t is not None else host_t
            if base is None:
                continue
            e = {k: v for k, v in o.items() if k != "type"}
            e["type"] = typ
            e["t"] = round(base - t0, 6)
            e["hostT"] = host_t
            if typ == "beeps":
                t_end = _num(o.get("tEnd"))
                if t_end is not None and host_t is not None:
                    e["tEnd"] = round(t_end - host_t + e["t"], 6)
            at = _num(o.get("spokenT" if typ == "speech" else "playedT"))
            e["latencyS"] = round(at - base, 6) if at is not None and not o.get("skipped") else None
            events.append(e)
    events.sort(key=lambda e: e["t"])
    return {"header": header, "end": end, "truncated": end is None, "events": events}


def _latency(events: list[dict[str, Any]]) -> dict[str, Any]:
    lat = [e["latencyS"] for e in events if isinstance(e.get("latencyS"), float)]
    if not lat:
        return {"count": 0, "medianS": None, "p90S": None, "maxS": None}
    return {
        "count": len(lat),
        "medianS": round(statistics.median(lat), 4),
        "p90S": round(_percentile(lat, 90), 4),
        "maxS": round(max(lat), 4),
    }


def live_doc(rec: dict[str, Any]) -> dict[str, Any]:
    """``GET /api/recordings/{id}/live``."""
    t0 = requests.first_frame_host_t(rec.get("telemetry"))
    got = read_live(sidecar_path(rec, "live"), t0)
    ev = got["events"]
    counts = {k: sum(1 for e in ev if e["type"] == k) for k in ("speech", "tone", "beeps")}
    counts["skipped"] = sum(1 for e in ev if e.get("skipped"))
    h = got["header"]
    return {
        "recording": rec["id"],
        "firstFrameHostT": t0,
        "header": {k: h.get(k) for k in ("spec", "name", "configSha256", "labVersion") if k in h},
        "end": got["end"],
        "truncated": got["truncated"],
        "counts": counts,
        "latency": _latency(ev),
        "events": ev,
    }


# --------------------------------------------------------------------------
# app vs Lab
# --------------------------------------------------------------------------


def _app_event(e: dict[str, Any]) -> dict[str, Any]:
    """The compare shape of a live event (the Lab's ``compare._events`` shape, plus the app's latency)."""
    item: dict[str, Any] = {"t": e["t"], "type": e["type"], "text": e.get("text") or "", "latencyS": e.get("latencyS")}
    # the review snapshot's fields
    for k in ("role", "urgency", "trackId", "clock", "clockText", "label", "minSteps", "tEnd"):
        if e.get(k) is not None:
            item[k] = e[k]
    if e["type"] == "beeps":
        item["kind"], item["clock"] = e.get("kind"), e.get("clock")
    if e.get("unspoken"):  # v26.6.0 (the app's export may carry it): shown greyed, never matched
        item["unspoken"] = str(e["unspoken"])
    if e.get("skipped"):
        item["skipped"] = True
    return item


def compare_app(rec: dict[str, Any], run: dict[str, Any], cid: str) -> dict[str, Any]:
    """The app's notifications (live sidecar) against collision run ``cid`` of ``run``.

    The app events are limited to the span the run analysed (``request.start`` .. ``request.end`` + 1 s, the window
    the Lab's events can come from); the others are counted as ``outsideRun``. A = the app (``onlyA``), B = the Lab
    (``onlyB``)."""
    t0 = requests.first_frame_host_t(rec.get("telemetry"))
    live = read_live(sidecar_path(rec, "live"), t0)
    req = run.get("request") or {}
    lo, hi = float(req.get("start", 0.0)), float(req.get("end", rec.get("duration", 0.0))) + 1.0
    app_all = [_app_event(e) for e in live["events"] if e["type"] in APP_TYPES]
    app = [e for e in app_all if lo <= e["t"] <= hi]
    lab = compare.lab_events(run["id"], cid)
    m = compare.match_events(app, lab)
    lat_pool = [e for e in live["events"] if lo <= e["t"] <= hi]
    return {
        "recording": rec["id"],
        "run": run["id"],
        "collision": cid,
        "a": "app",
        "b": cid,
        "window": [lo, hi],
        "events": m,
        "summary": {
            "app": len(app),
            "lab": len(lab),
            "same": m["same"],
            "changed": len(m["changed"]),
            "onlyApp": len(m["onlyA"]),
            "onlyLab": len(m["onlyB"]),
            "outsideRun": len(app_all) - len(app),
            "medianLatencyS": _latency(lat_pool)["medianS"],
        },
        "latency": _latency(lat_pool),
    }


# --------------------------------------------------------------------------
# timings.jsonl
# --------------------------------------------------------------------------


def _stat(vals: list[float]) -> dict[str, Any]:
    return {
        "count": len(vals),
        "p50": round(_percentile(vals, 50), 3),
        "p90": round(_percentile(vals, 90), 3),
        "mean": round(float(np.mean(vals)), 3),
        "max": round(max(vals), 3),
    }


def cost_doc(rec: dict[str, Any]) -> dict[str, Any]:
    """``GET /api/recordings/{id}/timings``: what the live workflow cost on the phone.

    * ``stages``: per stage over the ``frame`` lines (ms: count, p50, p90, mean, max), in the header's stage order
      (unknown names after), plus ``total`` (``totalMs``) and ``queue`` (``queueMs``); ``top`` = the 5 stages with the
      largest mean;
    * ``motion``: the per-source-frame ``motion`` lines' ``ms``;
    * ``fps``: ``overall`` = (frames - 1) over the span of the processed frames, and ``bins`` = processed frames per
      1 s bin of video time (``t`` = bin start, ``fps`` = frames in it, bins without a frame inside the span are 0);
    * ``dropped``: ``count`` = the sum of ``droppedSince``, ``share`` = dropped / (processed + dropped);
    * ``thermal``: ``timeline`` = the state changes ``[{"t", "state"}]`` and ``counts`` per state."""
    t0 = requests.first_frame_host_t(rec.get("telemetry"))
    header: dict[str, Any] = {}
    end: dict[str, Any] | None = None
    frames: list[dict[str, Any]] = []
    motion: list[float] = []
    for o in _lines(sidecar_path(rec, "timings")):
        typ = o["type"]
        if typ == "header":
            header = header or o
        elif typ == "end":
            end = o
        elif typ == "frame" and _num(o.get("frameT")) is not None:
            frames.append(o)
        elif typ == "motion" and (ms := _num(o.get("ms"))) is not None:
            motion.append(ms)
    frames.sort(key=lambda o: o["frameT"])
    order = [str(s) for s in (header.get("stages") or [])]
    per_stage: dict[str, list[float]] = {}
    totals: list[float] = []
    queue: list[float] = []
    for o in frames:
        for name, v in (o.get("stages") or {}).items():
            ms = _num(v)
            if ms is not None:
                per_stage.setdefault(str(name), []).append(ms)
        for src, dst in (("totalMs", totals), ("queueMs", queue)):
            ms = _num(o.get(src))
            if ms is not None:
                dst.append(ms)
    names = [n for n in order if n in per_stage] + sorted(n for n in per_stage if n not in order)
    stages = [{"stage": n, **_stat(per_stage[n])} for n in names]
    top = sorted(stages, key=lambda s: -s["mean"])[:TOP_STAGES]
    ft = [float(o["frameT"]) - t0 for o in frames]
    span = ft[-1] - ft[0] if len(ft) > 1 else 0.0
    bins: list[dict[str, float]] = []
    if ft:
        first = math.floor(ft[0])
        counts = [0] * (math.floor(ft[-1]) - first + 1)
        for t in ft:
            counts[math.floor(t) - first] += 1
        bins = [{"t": float(first + i), "fps": float(c) / FPS_BIN_S} for i, c in enumerate(counts)]
    dropped = sum(int(d) for o in frames if (d := _num(o.get("droppedSince"))) is not None)
    timeline: list[dict[str, Any]] = []
    states: dict[str, int] = {}
    for o, t in zip(frames, ft, strict=True):
        s = o.get("thermal")
        if not isinstance(s, str):
            continue
        states[s] = states.get(s, 0) + 1
        if not timeline or timeline[-1]["state"] != s:
            timeline.append({"t": round(t, 3), "state": s})
    return {
        "recording": rec["id"],
        "firstFrameHostT": t0,
        "header": {
            k: header[k]
            for k in ("spec", "device", "os", "labVersion", "configSha256", "models", "scheduler")
            if k in header
        },
        "end": end,
        "truncated": end is None,
        "frames": len(frames),
        "spanS": round(span, 3),
        "stages": stages,
        "total": _stat(totals) if totals else None,
        "queue": _stat(queue) if queue else None,
        "top": top,
        "motion": _stat(motion) if motion else None,
        "fps": {"overall": round((len(frames) - 1) / span, 3) if span > 0 else None, "binS": FPS_BIN_S, "bins": bins},
        "dropped": {
            "count": dropped,
            "share": round(dropped / (len(frames) + dropped), 4) if frames or dropped else None,
        },
        "thermal": {"timeline": timeline, "counts": states},
    }
