"""LiDAR in the Lab (v26.5.0 W3): the per-run LiDAR depth score and the LiDAR overlay picture.

LiDAR is optional (v26.5.0 rule 2): every function here answers "not available" (None) when the recording has no
``.lidar.bin`` and nothing is ever required of it. The score compares the run's ``depth.npz`` with the LiDAR depth
of the frame nearest to each analysed frame (within 70 ms of video time), resampled onto the 120x68 depth grid by
scaling (the spec's alignment rule: the depth map is upright and spans the same field of view as the video).
``depth.npz`` ``kind`` = ``range`` (student ray range) is turned into planar z with
``engine.student.labels.range_to_z`` (the collision pass's conversion; LiDAR depth is planar z along the optical
axis). ``units`` = ``relative`` depth has no metres: each frame is scaled by the median of LiDAR / depth over its
0-8 m cells first (``aligned`` = ``per-frame-median``), so only the shape of the depth is scored. Windowed (portrait)
runs hold NaN outside the window: those cells count as "no run depth" (they lower the band's coverage; the error is
over the window only).

``runs/<id>/lidar_score.json``: ``{version, recording, runId, depthKind, units, aligned, frames, matched, lidarFrames,
bands: [{lo, hi, n, coverage, medAbsRel, biasRel, biasM}], near}`` where ``near`` is the 0-5 m pool (same fields) and
``n`` counts the cells with LiDAR in the band, ``coverage`` the fraction of them that also have run depth.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from engine.egosignals import lidar as lidar_reader
from lab import recordings
from lab.store import constants, runs, util

VERSION = 1
BANDS = ((0.0, 1.0), (1.0, 2.0), (2.0, 3.0), (3.0, 5.0), (5.0, 8.0))
NEAR = (0.0, 5.0)
MIN_COVER = 0.5  # a depth cell takes the LiDAR value when at least this fraction of its LiDAR pixels measured
MAX_PER_BAND_FRAME = 1500  # cap of cells one frame adds to a band's pool (stride sample)
VIS_MIN_M, VIS_MAX_M = 0.5, 30.0  # same colour scale as the depth layer
DEFAULT_HFOV = 70.0

_readers: dict[tuple[str, int], Any] = {}  # (lidar path, mtime_ns) -> LidarReader (the index scan of a 1.5 GB file)


def score_path(run_id: str) -> Path:
    return Path(runs.run_dir(run_id)) / "lidar_score.json"


def first_frame_host_t(telemetry: str | None) -> float:
    """``video.firstFrameHostT`` from the first line of the telemetry file (0.0 when unreadable: times are then taken
    as video times)."""
    if not telemetry:
        return 0.0
    try:
        with open(telemetry, encoding="utf-8", errors="replace") as f:
            head = json.loads(f.readline())
        t = float(((head or {}).get("video") or {}).get("firstFrameHostT") or 0.0)
    except (OSError, ValueError, TypeError):
        return 0.0
    return t if math.isfinite(t) else 0.0


def open_reader(rec: dict[str, Any] | None) -> Any | None:
    """The LiDAR reader of a recording dict (``lidar`` path, ``telemetry`` for the clock), or None without LiDAR."""
    path = (rec or {}).get("lidar")
    if not path:
        return None
    try:
        key = (str(path), Path(path).stat().st_mtime_ns)
    except OSError:
        return None
    r = _readers.get(key)
    if r is None:
        try:
            r = lidar_reader.open(path, first_frame_host_t((rec or {}).get("telemetry")))
        except (OSError, ValueError) as exc:
            util._log(f"lidar: cannot read {path}: {exc!r}")
            return None
        if not len(r):
            return None
        _readers.clear()  # one recording at a time is enough
        _readers[key] = r
    return r


def to_grid(
    depth: np.ndarray[Any, Any], w: int = constants.DEPTH_W, h: int = constants.DEPTH_H
) -> np.ndarray[Any, Any]:
    """LiDAR depth (m, NaN = none) resampled to ``(h, w)`` by area: the mean of the measured pixels of each cell,
    NaN where fewer than MIN_COVER of the cell's pixels measured."""
    d = np.asarray(depth, np.float32)
    ok = np.isfinite(d) & (d > 0)
    s = cv2.resize(np.where(ok, d, 0.0).astype(np.float32), (w, h), interpolation=cv2.INTER_AREA)
    c = cv2.resize(ok.astype(np.float32), (w, h), interpolation=cv2.INTER_AREA)
    with np.errstate(invalid="ignore", divide="ignore"):
        g = s / c
    g[c < MIN_COVER] = np.nan
    return g.astype(np.float32)


def frame_stats(
    run_z: np.ndarray[Any, Any], lid: np.ndarray[Any, Any], aligned: bool
) -> list[tuple[np.ndarray[Any, Any], np.ndarray[Any, Any], int, int]]:
    """Per band: (run depth, LiDAR depth) of the LiDAR cells in the band that have run depth (subsampled), the number
    of LiDAR cells in the band and the number of those with run depth. ``aligned``: scale the run depth by the median
    of LiDAR / depth first."""
    d = np.asarray(run_z, np.float32)
    good = np.isfinite(d) & (d > 0)
    if aligned:
        both = good & np.isfinite(lid) & (lid > 0) & (lid <= BANDS[-1][1])
        if not both.any():
            empty = np.empty(0, np.float32)
            return [(empty, empty, int(np.sum(np.isfinite(lid) & (lid >= lo) & (lid < hi))), 0) for lo, hi in BANDS]
        d = d * float(np.median(lid[both] / d[both]))
    out = []
    for lo, hi in BANDS:
        inb = np.isfinite(lid) & (lid >= lo) & (lid < hi)
        n = int(inb.sum())
        sel = inb & good
        a, b = d[sel], lid[sel]
        n_both = len(a)
        if len(a) > MAX_PER_BAND_FRAME:
            step = math.ceil(len(a) / MAX_PER_BAND_FRAME)
            a, b = a[::step], b[::step]
        out.append((a, b, n, n_both))
    return out


def _band_doc(
    lo: float, hi: float, a: np.ndarray[Any, Any], b: np.ndarray[Any, Any], n_lidar: int, n_both: int
) -> dict[str, Any]:
    doc: dict[str, Any] = {
        "lo": lo,
        "hi": hi,
        "n": int(n_lidar),
        "coverage": None,
        "medAbsRel": None,
        "biasRel": None,
        "biasM": None,
    }
    if n_lidar:
        doc["coverage"] = round(n_both / n_lidar, 4)
    if len(a):
        rel = (a - b) / b
        doc["medAbsRel"] = round(float(np.median(np.abs(rel))), 4)
        doc["biasRel"] = round(float(np.median(rel)), 4)
        doc["biasM"] = round(float(np.median(a - b)), 3)
    return doc


def score(
    depth: np.ndarray[Any, Any],
    times: np.ndarray[Any, Any],
    reader: Any,
    aligned: bool = False,
    scales: np.ndarray[Any, Any] | None = None,
) -> dict[str, Any]:
    """The score document body (bands, near, frames, matched) of ``depth`` (N, 68, 120) planar z at video ``times``."""
    pa: list[list[np.ndarray[Any, Any]]] = [[] for _ in BANDS]
    pb: list[list[np.ndarray[Any, Any]]] = [[] for _ in BANDS]
    nl = [0] * len(BANDS)
    nb = [0] * len(BANDS)
    matched = 0
    for i, t in enumerate(times):
        if scales is not None and not (np.isfinite(scales[i]) and scales[i] > 0):
            continue  # no depth scale for this frame: not part of the "as used" score
        k = reader.at_video_t(float(t))
        if k is None:
            continue
        lid_raw = reader.read(k)[0]
        lid = to_grid(lid_raw, depth.shape[-1], depth.shape[-2])
        matched += 1
        for j, (a, b, n, n_both) in enumerate(
            frame_stats(depth[i] if scales is None else depth[i] * float(scales[i]), lid, aligned)
        ):
            pa[j].append(a)
            pb[j].append(b)
            nl[j] += n
            nb[j] += n_both
    cat = [
        (
            np.concatenate(pa[j]) if pa[j] else np.empty(0, np.float32),
            np.concatenate(pb[j]) if pb[j] else np.empty(0, np.float32),
        )
        for j in range(len(BANDS))
    ]
    bands = [_band_doc(lo, hi, *cat[j], nl[j], nb[j]) for j, (lo, hi) in enumerate(BANDS)]
    near = [j for j, (lo, hi) in enumerate(BANDS) if hi <= NEAR[1]]
    near_doc = _band_doc(
        NEAR[0],
        NEAR[1],
        np.concatenate([cat[j][0] for j in near]),
        np.concatenate([cat[j][1] for j in near]),
        sum(nl[j] for j in near),
        sum(nb[j] for j in near),
    )
    return {"frames": len(times), "matched": matched, "bands": bands, "near": near_doc}


def _hfov(run_id: str, rec: dict[str, Any]) -> float:
    cdir = runs.run_dir(run_id) / "collisions"
    for p in sorted(cdir.glob("*/collision.json")) if cdir.is_dir() else []:
        try:
            v = json.loads(p.read_text()).get("resolved", {}).get("hfovDeg")
        except (OSError, ValueError):
            continue
        if isinstance(v, (int, float)) and 10 < v < 180:
            return float(v)
    v = (rec.get("headerDefaults") or {}).get("hfovDeg")
    return float(v) if isinstance(v, (int, float)) and 10 < v < 180 else DEFAULT_HFOV


def _lens(run_id: str) -> Any:
    """v26.5.1: the calibrated ``Lens`` (``resolved.lens``, source K) of the run's first collision run that has one,
    else None (the hfov-only conversion)."""
    from lab import collisions

    cdir = runs.run_dir(run_id) / "collisions"
    for p in sorted(cdir.glob("*/collision.json")) if cdir.is_dir() else []:
        try:
            resolved = json.loads(p.read_text()).get("resolved", {})
        except (OSError, ValueError):
            continue
        lens = collisions.lens_of(resolved)
        if lens is not None:
            return lens
    return None


def collision_scales(run_id: str, n: int) -> tuple[str, np.ndarray[Any, Any]] | None:
    """(collision id, per-frame ``ego.depthScale`` (NaN = null / missing) by frame index) of the run's newest collision
    run that has a ``hazards.json``, or None."""
    cdir = runs.run_dir(run_id) / "collisions"
    cands = sorted(
        (p for p in cdir.glob("c*/hazards.json")) if cdir.is_dir() else [],
        key=lambda p: int(p.parent.name[1:]) if p.parent.name[1:].isdigit() else -1,
    )
    if not cands:
        return None
    try:
        frames = json.loads(cands[-1].read_text()).get("frames", [])
    except (OSError, ValueError):
        return None
    out = np.full(n, np.nan)
    for f in frames:
        i, v = f.get("index"), (f.get("ego") or {}).get("depthScale")
        if isinstance(i, int) and 0 <= i < n and isinstance(v, (int, float)):
            out[i] = v
    return cands[-1].parent.name, out


def lidar_pass(run_id: str) -> dict[str, Any] | None:
    """Score the run's depth against the recording's LiDAR; writes ``lidar_score.json`` and sets the run doc's
    ``lidar``. None (and ``lidar: null`` on the run) without LiDAR; with LiDAR but no depth the run's ``lidar`` is
    ``{"overlay": true, "score": null}``."""
    doc = runs.get_run(run_id)
    if doc is None:
        return None
    rec = recordings.get_recording(doc["request"]["recording"])
    reader = open_reader(rec)
    if reader is None or rec is None:
        runs._update_run(run_id, lidar=None)
        return None
    dpath = runs.run_dir(run_id) / "depth.npz"
    if not dpath.exists():
        runs._update_run(run_id, lidar={"overlay": True, "score": None})
        return None
    with np.load(dpath) as z:
        depth = z["depth"].astype(np.float32)
        times = z["t"]
        units = str(z["units"]) if "units" in z.files else "metric"
        kind = str(z["kind"]) if "kind" in z.files else "z"
    if kind == "range":
        from lab import collisions

        depth = collisions.range_to_z(depth, doc["srcW"], doc["srcH"], _hfov(run_id, rec), _lens(run_id)).astype(
            np.float32
        )
    aligned = units == "relative"
    body = score(depth, times, reader, aligned)
    sc = None if aligned else collision_scales(run_id, len(times))
    scaled = None
    if sc is not None and np.isfinite(sc[1]).any():
        sb = score(depth, times, reader, False, sc[1])
        scaled = {"bands": sb["bands"], "near": sb["near"], "frames": sb["matched"], "collision": sc[0]}
    out = {
        "version": VERSION,
        "recording": doc["request"]["recording"],
        "runId": run_id,
        "depthKind": kind,
        "units": units,
        "aligned": "per-frame-median" if aligned else None,
        "lidarFrames": len(reader),
        "basis": "raw",
        **body,
        "scaled": scaled,
    }
    util._write_json(score_path(run_id), out)
    runs._update_run(run_id, lidar={"overlay": True, "score": summary(out)})
    return out


def summary(doc: dict[str, Any]) -> dict[str, Any]:
    """The few numbers the run doc keeps."""
    sc = doc.get("scaled")
    n = sc["near"] if sc else doc["near"]
    return {
        "relErr": n["medAbsRel"],
        "bias": n["biasRel"],
        "coverage": n["coverage"],
        "matched": doc["matched"],
        "basis": "scaled" if sc else "raw",
    }


def lidar_png(rec: dict[str, Any] | None, t: float) -> bytes | None:
    """RGBA turbo PNG (log scale 0.5-30 m like the depth layer; near = warm; no measurement = transparent) of the LiDAR
    frame nearest to video time ``t`` (within 70 ms), or None."""
    reader = open_reader(rec)
    if reader is None:
        return None
    k = reader.at_video_t(float(t))
    if k is None:
        return None
    d = reader.read(k)[0]
    ok = np.isfinite(d) & (d > 0)
    lo, hi = math.log(VIS_MIN_M), math.log(VIS_MAX_M)
    norm = (np.log(np.clip(np.where(ok, d, VIS_MAX_M), VIS_MIN_M, VIS_MAX_M)) - lo) / (hi - lo)
    idx = np.round((1.0 - norm) * 255).astype(np.uint8)
    bgr = cv2.applyColorMap(idx, cv2.COLORMAP_TURBO)
    bgra = np.dstack([bgr, np.where(ok, 255, 0).astype(np.uint8)])
    good, buf = cv2.imencode(".png", bgra)
    return buf.tobytes() if good else None
