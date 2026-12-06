"""Speech and beep audit against objective truth (v26.5.4): labels every object phrase and every beep of a collision.

    python tools/speech_audit.py RUN [--collision cN | --config v26.5.1|v26.5.2|v26.5.3 | --set key=value ...] [--json out.json] [--rows]
    python tools/speech_audit.py RUN --compare a.json b.json        (event diff of two audits, by time and text)

Run it in the Lab container (``docker exec rnd-lab-1 sh -c "cd /rnd && python tools/speech_audit.py ..."``). ``--config`` / ``--set`` re-run the
collision pass offline on the run (a new collision dir, read, and deleted again: nothing is left in the store). The audit needs the recording's
LiDAR (``lab.stages.lidar``); without it only the track / lane tests run.

Truth per event (item at the frame nearest to the event, ``hazards.json``):

* **LiDAR depth of the item**: the LiDAR depth (``lidar.to_grid``, the depth grid) inside the item's outline: median ``zMed``, near edge (20th
  percentile) ``zNear``, share of covered cells. Used when the spoken item is within ``LIDAR_MAX_M`` (5.5 m), >= 8 cells and >= 30% of the outline
  are covered (a large outline whose far part is out of LiDAR range counts when >= 8 cells have returns).
* **confirmed track**: the item's image track sits in a world track that is trusted or has been seen >= 1 s (``age``), or the image track itself
  has been in the frames continuously for >= 1 s (a gap of > 0.5 s starts a new run).
* **LiDAR free space**: no LiDAR return in the base band (bottom 30% of the outline's rows, >= 40 cells) of an item said to be within 4.5 m
  while >= 30% of the cells of those rows have returns (the sensor works there).
* **real**: LiDAR within ``max(1 step, 20%)`` of the item's distance (``zMed`` or ``zNear``); without LiDAR coverage: confirmed track. In the lane
  (|lateral| <= laneHalf + 0.7 m, the lateral corrected to the LiDAR depth) or on a collision course (world track ``onCourse``), or a context item
  (role ``none`` / ``context``: beside by design).
* **wrong distance**: real item (LiDAR surface in its outline, confirmed track) but the distance is off by more than one step.
* **phantom**: no confirmed track and no LiDAR support, or LiDAR shows a surface far behind the item (> max(2 m, 50%) beyond its distance).
* **beside**: a danger / final event (a warning) for an item that is not in the lane and not on a collision course.
* **unknown**: no LiDAR coverage and the track is short (< 1 s) or absent.
* **surface**: phrases / beeps that are not about an object (crosswalk, curb, sidewalk blocked, crosswalk-in / out beeps).

A beep is one ``beeps`` episode; its label is the majority label of its tones (ties: the worst). ``real`` counts both bases; ``lidar`` of those is
the number backed by LiDAR depth (the rest by the track alone)."""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import engine.core.paths  # noqa: E402,F401  (loads src/engine before tests/ shadows it)

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import cv2  # noqa: E402
import numpy as np  # noqa: E402

LIDAR_MAX_M = 5.5
MIN_CELLS = 8
MIN_COVER = 0.3
FREE_CELLS, FREE_MAX_M = 40, 4.5
LOOKBACK_S = 1.0  # a beep goes on after its item left the frame: the item's last frame within this window
TRACK_AGE_S = 1.0
LANE_MARGIN_M = 0.7  # = roles.peopleBeside.besideMarginM
CLASSES = ("real", "wrong", "phantom", "beside", "unknown", "surface")
WORST = ("phantom", "beside", "wrong", "unknown", "real", "surface")  # tie-break order of an episode's tones

# Named configs: every v26.5.2 / v26.5.3 feature off as dotted collision overrides (v26.5.3 = the shipped default).
OFF_53 = {"roles.nearHold.enabled": "off", "roles.sideHold.enabled": "off", "roles.peopleBeside.enabled": "off", "cells.mode": "off"}
OFF_52 = {"depth.lidar.mode": "off", "depth.mobile.objectFactor": 1.0}
CONFIGS = {"v26.5.3": {}, "v26.5.2": dict(OFF_53), "v26.5.1": {**OFF_53, **OFF_52}}


def lidar_stats(item: dict[str, Any], lid: np.ndarray[Any, Any] | None, lens: dict[str, Any]) -> dict[str, Any] | None:
    """LiDAR depth inside the item's outline (``outlineFull`` or ``bboxFull``, fractions of the frame) on the LiDAR grid ``lid`` (h, w): {n,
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
        mask[int(y0 * h) : max(int(y0 * h) + 1, int(np.ceil(y1 * h))), int(x0 * w) : max(int(x0 * w) + 1, int(np.ceil(x1 * w)))] = 1
    else:
        return None
    cells = int(mask.sum())
    if cells == 0:
        return None
    v = lid[mask > 0]
    v = v[np.isfinite(v) & (v > 0)]
    ys, xs = np.nonzero(mask)
    # the base band (bottom 30% of the outline's rows): LiDAR sees the ground / foot of an object there; ``rowAlive`` = LiDAR returns across
    # the whole rows of that band (the sensor is working there), so an empty band is free space, not a dropout
    y0, y1 = ys.min(), ys.max()
    rows = slice(int(y1 - 0.3 * (y1 - y0)), y1 + 1)
    band = mask[rows] > 0
    bv = lid[rows][band]
    st: dict[str, Any] = {"n": int(len(v)), "cells": cells, "cover": round(len(v) / cells, 3), "xc": float(xs.mean() + 0.5) / w,
                          "baseCells": int(band.sum()), "baseN": int((np.isfinite(bv) & (bv > 0)).sum()),
                          "rowAlive": round(float((np.isfinite(lid[rows]) & (lid[rows] > 0)).mean()), 3)}
    if len(v):
        st["zMed"] = float(np.median(v))
        st["zNear"] = float(np.percentile(v, 20))
    return st


def classify(item: dict[str, Any] | None, wt: dict[str, Any] | None, ls: dict[str, Any] | None, lens: dict[str, Any], step_m: float,
             lane_half: float, warning: bool, age_s: float = 0.0) -> tuple[str, dict[str, Any]]:
    """(class, details) of one event's item. ``wt`` the world track of the item's image track (None), ``ls`` ``lidar_stats``."""
    if item is None:
        return "unknown", {"why": "no item"}
    d = float(item.get("distanceM") or 0.0)
    lat = float(item.get("lateralM") or 0.0)
    confirmed = bool(wt and (wt.get("trusted") or float(wt.get("age") or 0.0) >= TRACK_AGE_S)) or age_s >= TRACK_AGE_S
    on_course = bool(item.get("collision")) or bool(wt and wt.get("onCourse"))
    det: dict[str, Any] = {"d": round(d, 2), "lat": round(lat, 2), "track": confirmed, "held": item.get("held"), "source": item.get("source"), "depthM": item.get("depthM"),
                           "contactY": item.get("contactY"), "clipped": item.get("clipped"),
                           "lidarN": ls["n"] if ls else None, "lidarCover": ls["cover"] if ls else None}
    have = bool(ls and "zMed" in ls and d <= LIDAR_MAX_M and ls["n"] >= MIN_CELLS and (ls["cover"] >= MIN_COVER or ls["n"] >= 3 * MIN_CELLS))
    free = bool(ls and ls["baseN"] == 0 and ls["baseCells"] >= FREE_CELLS and ls["rowAlive"] >= 0.3 and d <= FREE_MAX_M
                and item.get("heldFromMemory") is None)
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


def audit(run_id: str, hazards: dict[str, Any], events: list[dict[str, Any]], reader: Any, grid_hw: tuple[int, int] = (68, 120)) -> dict[str, Any]:
    """Label every speech line and beeps episode. Returns {rows, speech, beeps} (rows: one dict per event)."""
    from lab.stages import lidar as stage_lidar

    frames = hazards["frames"]
    ft = np.array([f["t"] for f in frames])
    st = hazards["settings"]
    lens = st["lens"]
    lane_half = float(st.get("laneHalfWidthM", 0.6))
    step_m = float(st.get("stepLengthM") or 0.67)
    cache: dict[int, np.ndarray[Any, Any] | None] = {}
    runs: dict[Any, list[float]] = {}  # image track -> [start of the current run, last seen] and per frame the run's age, built once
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
            if tid is None:
                cls, det = "surface", {}
            else:
                cls, det = label(e["t"], tid, warning)
                if det.get("className") in ("crosswalk", "curb", "lane-line-dashed", "continuous solid") or e.get("urgency") == "none" and det.get("role") == "none" and det.get("className") in ("crosswalk", "curb"):
                    cls = "surface"
            rows.append({"type": "speech", "t": round(e["t"], 3), "text": e["text"], "role": e.get("role"), "cls": cls, **det})
        elif e["type"] == "beeps":
            kind = str(e.get("kind", ""))
            if not kind.startswith(("collision", "proximity")):
                rows.append({"type": "beeps", "t": round(e["t"], 3), "text": e.get("text", kind), "kind": kind, "cls": "surface"})
                continue
            tid = e.get("trackId")
            ts = [x["t"] for x in tones if x.get("trackId") == tid and e["t"] - 1e-6 <= x["t"] <= e.get("tEnd", e["t"]) + 1e-6] or [e["t"]]
            labs = [label(t, tid, True) for t in ts]
            cnt = Counter(c for c, _ in labs)
            cls = max(cnt, key=lambda c: (cnt[c], -WORST.index(c)))
            det = next(d for c, d in labs if c == cls)
            rows.append({"type": "beeps", "t": round(e["t"], 3), "tEnd": e.get("tEnd"), "text": e.get("text", kind), "kind": kind, "tones": len(ts),
                         "toneCls": dict(cnt), "cls": cls, **det})
    return {"rows": rows, **{k: tally(rows, k) for k in ("speech", "beeps")}}


def tally(rows: list[dict[str, Any]], typ: str) -> dict[str, Any]:
    sub = [r for r in rows if r["type"] == typ]
    out: dict[str, Any] = {c: sum(1 for r in sub if r["cls"] == c) for c in CLASSES}
    out["total"] = len(sub)
    out["lidarReal"] = sum(1 for r in sub if r["cls"] == "real" and r.get("basis") == "lidar")
    return out


def render(name: str, a: dict[str, Any]) -> str:
    cols = ("total", *CLASSES, "lidarReal")
    lines = [f"{name:10} {'':7}" + "".join(f"{c:>9}" for c in cols)]
    for k in ("speech", "beeps"):
        lines.append(f"{name:10} {k:7}" + "".join(f"{a[k][c]:>9}" for c in cols))
    return "\n".join(lines)


def run_config(run_id: str, overrides: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Re-run the collision pass of ``run_id`` offline under ``overrides`` (dotted collision keys): (hazards, events). The new collision dir is
    deleted again."""
    import shutil

    from lab import collisions
    from lab.stages import collision as stage_collision

    doc = stage_collision.collision_pass(run_id, {"collision": overrides}, label="speech_audit")
    assert doc is not None
    cdir = collisions.collision_dir(run_id, doc["id"])
    try:
        hz = json.load(open(cdir / "hazards.json"))
        ev = json.load(open(cdir / "events.json"))["events"]
    finally:
        shutil.rmtree(cdir, ignore_errors=True)
        _forget(collisions, run_id, doc["id"])
    return hz, ev


def _forget(collisions: Any, run_id: str, cid: str) -> None:
    """Drop the in-process registration of a throw-away collision (best effort)."""
    for name in ("unregister", "forget"):
        fn = getattr(collisions, name, None)
        if fn:
            try:
                fn(run_id, cid)
            except Exception:
                pass


def parse_set(items: list[str]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for it in items:
        k, v = it.split("=", 1)
        try:
            out[k] = json.loads(v)
        except ValueError:
            out[k] = v
    return out


def compare(a: dict[str, Any], b: dict[str, Any]) -> list[str]:
    """Events only in ``a`` / only in ``b`` (same type, text within 0.7 s), one line each with the class."""
    out = []
    for x, y, tag in ((a, b, "-"), (b, a, "+")):
        for r in x["rows"]:
            if not any(s["type"] == r["type"] and abs(s["t"] - r["t"]) <= 0.7 and (r["type"] == "beeps" or s["text"] == r["text"]) for s in y["rows"]):
                out.append(f"{tag} {r['t']:8.1f} {r['type']:6} {r['cls']:8} {r['text']}")
    return sorted(out, key=lambda s: float(s[2:11]))


def main() -> None:
    argv = sys.argv[1:]
    if not argv:
        print(__doc__)
        return
    if "--compare" in argv:
        k = argv.index("--compare")
        a, b = (json.load(open(p)) for p in argv[k + 1 : k + 3])
        print("\n".join(compare(a, b)))
        return
    run_id = argv[0]
    opt = {a: i for i, a in enumerate(argv) if a.startswith("--")}

    def val(flag: str) -> str | None:
        return argv[opt[flag] + 1] if flag in opt else None

    from lab import recordings
    from lab.stages import lidar as stage_lidar
    from lab.store import runs

    doc = runs.get_run(run_id)
    rec = recordings.get_recording(doc["request"]["recording"]) or {}
    reader = stage_lidar.open_reader(rec)
    if "--config" in opt:
        name = val("--config") or "v26.5.3"
        overrides = {**CONFIGS[name], **parse_set([a for a in argv[opt["--set"] + 1 :] if "=" in a and not a.startswith("--")] if "--set" in opt else [])}
    elif "--set" in opt:
        name, overrides = "custom", parse_set([a for a in argv[opt["--set"] + 1 :] if "=" in a and not a.startswith("--")])
    else:
        name, overrides = val("--collision") or "c1", None
    if overrides is None:
        from lab import collisions

        cdir = collisions.collision_dir(run_id, name)
        hz, ev = json.load(open(cdir / "hazards.json")), json.load(open(cdir / "events.json"))["events"]
    else:
        hz, ev = run_config(run_id, overrides)
    res = audit(run_id, hz, ev, reader)
    res["config"] = {"name": name, "overrides": overrides}
    print(render(name, res))
    if "--rows" in opt:
        for r in res["rows"]:
            if r["cls"] not in ("real", "surface"):
                print(f"  {r['t']:8.1f} {r['type']:6} {r['cls']:8} {r['text'][:46]:46} d={r.get('d')} lat={r.get('lat')} z={r.get('zMed')} trk={r.get('track')}")
    if "--keep" in opt:  # the hazards / events of the pass, for a closer look
        json.dump({"hazards": hz, "events": ev}, open(val("--keep") or "keep.json", "w"))
    if "--json" in opt:
        json.dump(res, open(val("--json") or "audit.json", "w"), indent=1)


if __name__ == "__main__":
    main()
