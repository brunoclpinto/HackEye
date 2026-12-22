"""Speech and beep audit labels (v26.5.4, moved to the Lab in v26.5.6): every object phrase and beep of a collision
labelled against
objective truth. Read-only: it reads ``hazards.json`` / ``events.json`` of an existing collision and the recording's
LiDAR, nothing is re-run.
Used by ``tools/speech_audit.py`` (CLI) and ``GET /api/runs/<id>/collisions/<cid>/audit`` (``lab.api.audit``).

Truth per event (item at the frame nearest to the event, ``hazards.json``):

* **LiDAR depth of the item**: the LiDAR depth (``lidar.to_grid``, the depth grid) inside the item's outline: median
  ``zMed``, near edge (20th
  percentile) ``zNear``, share of covered cells. Used when the spoken item is within ``LIDAR_MAX_M`` (5.5 m), >= 8
  cells and >= 30% of the outline
  are covered (a large outline whose far part is out of LiDAR range counts when >= 8 cells have returns).
* **confirmed track**: the item's image track sits in a world track that is trusted or has been seen >= 1 s (``age``),
  or the image track itself
  has been in the frames continuously for >= 1 s (a gap of > 0.5 s starts a new run).
* **LiDAR free space**: no LiDAR return in the base band (bottom 30% of the outline's rows, >= 40 cells) of an item
  said to be within 4.5 m
  while >= 30% of the cells of those rows have returns (the sensor works there).
* **real**: LiDAR within ``max(1 step, 20%)`` of the item's distance (``zMed`` or ``zNear``); without LiDAR coverage:
  confirmed track. In the lane
  (|lateral| <= laneHalf + 0.7 m, the lateral corrected to the LiDAR depth) or on a collision course (world track
  ``onCourse``), or a context item
  (role ``none`` / ``context``: beside by design).
* **wrong distance**: real item (LiDAR surface in its outline, confirmed track) but the distance is off by more than
  one step.
* **phantom**: no confirmed track and no LiDAR support, or LiDAR shows a surface far behind the item (> max(2 m, 50%)
  beyond its distance).
* **beside**: a danger / final event (a warning) for an item that is not in the lane and not on a collision course.
* **unknown**: no LiDAR coverage and the track is short (< 1 s) or absent.
* **surface**: phrases / beeps that are not about an object (crosswalk, curb, sidewalk blocked, crosswalk-in / out
  beeps).

A beep is one ``beeps`` episode; its label is the majority label of its tones (ties: the worst). ``real`` counts both
bases; ``lidar`` of those is
the number backed by LiDAR depth (the rest by the track alone).
The result is cached per collision under ``runs/<id>/audit/<cid>.json`` (``cached_audit``), keyed by the size / mtime
of the collision's
``hazards.json`` and ``events.json``, the LiDAR file and ``VERSION``; the collision directory is never written."""

from __future__ import annotations

import contextlib
import json
import threading
from collections import Counter
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from lab.stages import lidar as stage_lidar
from lab.store import runs

VERSION = 1

LIDAR_MAX_M = 5.5
MIN_CELLS = 8
MIN_COVER = 0.3
FREE_CELLS, FREE_MAX_M = 40, 4.5
LOOKBACK_S = 1.0  # a beep goes on after its item left the frame: the item's last frame within this window
TRACK_AGE_S = 1.0
LANE_MARGIN_M = 0.7  # = roles.peopleBeside.besideMarginM
CLASSES = ("real", "wrong", "phantom", "beside", "unknown", "surface")
WORST = ("phantom", "beside", "wrong", "unknown", "real", "surface")  # tie-break order of an episode's tones


def lidar_stats(item: dict[str, Any], lid: np.ndarray[Any, Any] | None, lens: dict[str, Any]) -> dict[str, Any] | None:
    """LiDAR depth inside the item's outline (``outlineFull`` or ``bboxFull``, fractions of the frame) on the LiDAR
    grid ``lid`` (h, w): {n,
    cover, zMed, zNear, xc} or None without LiDAR / outline."""
    if lid is None:
        return None
    h, w = lid.shape
    poly = item.get("outlineFull")
    mask = np.zeros((h, w), np.uint8)
    if poly and len(poly) >= 3:
        pts = np.array([[p[0] * w, p[1] * h] for p in poly], np.float32).round().astype(np.int32)
        cv2.fillPoly(mask, [pts], 1)
    elif item.get("bboxFull"):
        x0, y0, x1, y1 = item["bboxFull"]
        mask[
            int(y0 * h) : max(int(y0 * h) + 1, int(np.ceil(y1 * h))),
            int(x0 * w) : max(int(x0 * w) + 1, int(np.ceil(x1 * w))),
        ] = 1
    else:
        return None
    cells = int(mask.sum())
    if cells == 0:
        return None
    v = lid[mask > 0]
    v = v[np.isfinite(v) & (v > 0)]
    ys, xs = np.nonzero(mask)
    # the base band (bottom 30% of the outline's rows): LiDAR sees the ground / foot of an object there; ``rowAlive``
    # = LiDAR returns across
    # the whole rows of that band (the sensor is working there), so an empty band is free space, not a dropout
    y0, y1 = ys.min(), ys.max()
    rows = slice(int(y1 - 0.3 * (y1 - y0)), y1 + 1)
    band = mask[rows] > 0
    bv = lid[rows][band]
    st: dict[str, Any] = {
        "n": len(v),
        "cells": cells,
        "cover": round(len(v) / cells, 3),
        "xc": float(xs.mean() + 0.5) / w,
        "baseCells": int(band.sum()),
        "baseN": int((np.isfinite(bv) & (bv > 0)).sum()),
        "rowAlive": round(float((np.isfinite(lid[rows]) & (lid[rows] > 0)).mean()), 3),
    }
    if len(v):
        st["zMed"] = float(np.median(v))
        st["zNear"] = float(np.percentile(v, 20))
    return st


def classify(
    item: dict[str, Any] | None,
    wt: dict[str, Any] | None,
    ls: dict[str, Any] | None,
    lens: dict[str, Any],
    step_m: float,
    lane_half: float,
    warning: bool,
    age_s: float = 0.0,
) -> tuple[str, dict[str, Any]]:
    """(class, details) of one event's item. ``wt`` the world track of the item's image track (None), ``ls``
    ``lidar_stats``."""
    if item is None:
        return "unknown", {"why": "no item"}
    d = float(item.get("distanceM") or 0.0)
    lat = float(item.get("lateralM") or 0.0)
    confirmed = bool(wt and (wt.get("trusted") or float(wt.get("age") or 0.0) >= TRACK_AGE_S)) or age_s >= TRACK_AGE_S
    on_course = bool(item.get("collision")) or bool(wt and wt.get("onCourse"))
    det: dict[str, Any] = {
        "d": round(d, 2),
        "lat": round(lat, 2),
        "track": confirmed,
        "held": item.get("held"),
        "source": item.get("source"),
        "depthM": item.get("depthM"),
        "contactY": item.get("contactY"),
        "clipped": item.get("clipped"),
        "lidarN": ls["n"] if ls else None,
        "lidarCover": ls["cover"] if ls else None,
    }
    have = bool(
        ls
        and "zMed" in ls
        and d <= LIDAR_MAX_M
        and ls["n"] >= MIN_CELLS
        and (ls["cover"] >= MIN_COVER or ls["n"] >= 3 * MIN_CELLS)
    )
    free = bool(
        ls
        and ls["baseN"] == 0
        and ls["baseCells"] >= FREE_CELLS
        and ls["rowAlive"] >= 0.3
        and d <= FREE_MAX_M
        and item.get("heldFromMemory") is None
    )
    if have:
        assert ls is not None
        z, zn = ls["zMed"], ls["zNear"]
        det.update(zMed=round(z, 2), zNear=round(zn, 2), cover=ls["cover"])
        # lateral at the LiDAR depth: the engine's lateral moved along the item's own ray from d to z
        fx, cx, w = float(lens["fx"]), float(lens["cx"]), float(lens["w"])
        lat = lat + ((ls["xc"] * w - cx) / fx) * (z - d)
        det["latLidar"] = round(lat, 2)
    in_lane = abs(lat) <= lane_half + LANE_MARGIN_M or on_course
    ctx = item.get("role") in ("none", "context")
    det["inLane"] = in_lane
    if have:
        tol = max(step_m, 0.2 * z)
        err = min(abs(d - z), abs(d - zn))
        det["err"] = round(d - z, 2)
        if err <= tol:
            cls = "real"
        elif min(z, zn) - d > max(2.0, 0.5 * d) and not confirmed:
            cls = "phantom"  # LiDAR sees open space / far surface where the item is said to be
        elif confirmed:
            cls = "wrong"
        else:
            cls = "phantom"
        if cls in ("real", "wrong") and warning and not ctx and not in_lane:
            cls = "beside"
        det["basis"] = "lidar"
        return cls, det
    det["basis"] = "track"
    if free and not confirmed:
        det["basis"] = "lidar-free"
        return "phantom", det
    if not confirmed:
        return "unknown", det
    if warning and not ctx and not in_lane:
        return "beside", det
    return "real", det


def audit(
    run_id: str,
    hazards: dict[str, Any],
    events: list[dict[str, Any]],
    reader: Any,
    grid_hw: tuple[int, int] = (68, 120),
) -> dict[str, Any]:
    """Label every speech line and beeps episode. Returns {lidar, rows, speech, beeps} (rows: one dict per event;
    ``lidar`` False = no
    LiDAR reader: only the track and lane tests ran)."""
    frames = hazards["frames"]
    ft = np.array([f["t"] for f in frames])
    st = hazards["settings"]
    lens = st["lens"]
    lane_half = float(st.get("laneHalfWidthM", 0.6))
    step_m = float(st.get("stepLengthM") or 0.67)
    cache: dict[int, np.ndarray[Any, Any] | None] = {}
    runs: dict[
        Any, list[float]
    ] = {}  # image track -> [start of the current run, last seen] and per frame the run's age, built once
    age: list[dict[Any, float]] = []
    for fr in frames:
        cur: dict[Any, float] = {}
        for x in fr["hazards"]:
            r = runs.get(x["trackId"])
            if r is None or fr["t"] - r[1] > 0.5:
                r = runs[x["trackId"]] = [fr["t"], fr["t"]]
            r[1] = fr["t"]
            cur[x["trackId"]] = fr["t"] - r[0]
        age.append(cur)

    def lidar_at(t: float) -> np.ndarray[Any, Any] | None:
        if reader is None:
            return None
        k = reader.at_video_t(float(t))
        if k is None:
            return None
        if k not in cache:
            cache.clear()
            cache[k] = stage_lidar.to_grid(reader.read(k)[0], grid_hw[1], grid_hw[0])
        return cache[k]

    def label(t: float, tid: Any, warning: bool) -> tuple[str, dict[str, Any]]:
        i = int(np.clip(np.searchsorted(ft, t), 0, len(ft) - 1))
        if i > 0 and abs(ft[i - 1] - t) < abs(ft[i] - t):
            i -= 1
        fr = frames[i]
        item = next((x for x in fr["hazards"] if x["trackId"] == tid), None)
        j = i
        while item is None and j > 0 and t - ft[j] < LOOKBACK_S:
            j -= 1
            fr = frames[j]
            item = next((x for x in fr["hazards"] if x["trackId"] == tid), None)
        if item is None:
            return "unknown", {"why": "item not in frame"}
        i = j
        wt = next((w for w in fr.get("worldTracks", []) if tid in (w.get("imageTracks") or [])), None)
        ls = lidar_stats(item, lidar_at(fr["t"]), lens)
        cls, det = classify(item, wt, ls, lens, step_m, lane_half, warning, age[i].get(tid, 0.0))
        det.update(className=item.get("className"), role=item.get("role"))
        return cls, det

    rows = []
    tones = [e for e in events if e["type"] == "tone" and str(e.get("kind", "")).startswith(("collision", "proximity"))]
    for e in events:
        if e["type"] == "speech" and e.get("text"):
            tid = e.get("trackId")
            warning = e.get("role") in ("danger", "final")
            det: dict[str, Any]
            if tid is None:
                cls, det = "surface", {}
            else:
                cls, det = label(e["t"], tid, warning)
                if det.get("className") in ("crosswalk", "curb", "lane-line-dashed", "continuous solid") or (
                    e.get("urgency") == "none"
                    and det.get("role") == "none"
                    and det.get("className") in ("crosswalk", "curb")
                ):
                    cls = "surface"
            rows.append(
                {"type": "speech", "t": round(e["t"], 3), "text": e["text"], "role": e.get("role"), "cls": cls, **det}
            )
        elif e["type"] == "beeps":
            kind = str(e.get("kind", ""))
            if not kind.startswith(("collision", "proximity")):
                rows.append(
                    {
                        "type": "beeps",
                        "t": round(e["t"], 3),
                        "text": e.get("text", kind),
                        "kind": kind,
                        "cls": "surface",
                    }
                )
                continue
            tid = e.get("trackId")
            ts = [
                x["t"]
                for x in tones
                if x.get("trackId") == tid and e["t"] - 1e-6 <= x["t"] <= e.get("tEnd", e["t"]) + 1e-6
            ] or [e["t"]]
            labs = [label(t, tid, True) for t in ts]
            cnt = Counter(c for c, _ in labs)
            cls = max(cnt, key=lambda c: (cnt[c], -WORST.index(c)))
            det = next(d for c, d in labs if c == cls)
            rows.append(
                {
                    "type": "beeps",
                    "t": round(e["t"], 3),
                    "tEnd": e.get("tEnd"),
                    "text": e.get("text", kind),
                    "kind": kind,
                    "tones": len(ts),
                    "toneCls": dict(cnt),
                    "cls": cls,
                    **det,
                }
            )
    return {"lidar": reader is not None, "rows": rows, **{k: tally(rows, k) for k in ("speech", "beeps")}}


def tally(rows: list[dict[str, Any]], typ: str) -> dict[str, Any]:
    sub = [r for r in rows if r["type"] == typ]
    out: dict[str, Any] = {c: sum(1 for r in sub if r["cls"] == c) for c in CLASSES}
    out["total"] = len(sub)
    out["lidarReal"] = sum(1 for r in sub if r["cls"] == "real" and r.get("basis") == "lidar")
    return out


_lock = threading.Lock()


def cache_path(run_id: str, cid: str) -> Path:
    """``runs/<id>/audit/<cid>.json``: the cached audit of one collision (outside the collision directory)."""
    return Path(runs.run_dir(run_id)) / "audit" / f"{cid}.json"


def _sig(cdir: Path, rec: dict[str, Any] | None) -> list[Any]:
    out: list[Any] = [VERSION]
    for p in (cdir / "hazards.json", cdir / "events.json", Path((rec or {}).get("lidar") or "")):
        try:
            st = p.stat() if str(p) not in ("", ".") else None
        except OSError:
            st = None
        out.append(None if st is None else [st.st_mtime_ns, st.st_size])
    return out


def cached_audit(run_id: str, cid: str, cdir: Path, rec: dict[str, Any] | None, load: Any) -> dict[str, Any]:
    """The audit of collision ``cid`` (directory ``cdir``) of a run, from the cache when its signature still matches,
    else computed and
    stored. ``load()`` returns ``(hazards, events)``; it is called only on a miss. One computation at a time."""
    path, sig = cache_path(run_id, cid), None
    with _lock:
        sig = _sig(cdir, rec)
        try:
            doc = json.loads(path.read_text())
            if doc.get("sig") == sig:
                return doc["audit"]  # type: ignore[no-any-return]
        except (OSError, ValueError, KeyError):
            pass
        hz, ev = load()
        res = audit(run_id, hz, ev, stage_lidar.open_reader(rec))
        res["collision"] = cid
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"sig": sig, "audit": res}, separators=(",", ":")))
            tmp.replace(path)
        except OSError:
            pass
        return res


def forget(run_id: str, cid: str) -> None:
    """Drop the cached audit of a deleted collision (best effort)."""
    with contextlib.suppress(OSError):
        cache_path(run_id, cid).unlink()
