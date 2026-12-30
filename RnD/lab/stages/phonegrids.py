"""The phone's own inputs from its stage record (v26.7.1): the frame list, seg / depth / LiDAR grids and the sensor bounds.

Shared by ``tools/ab/phone_replay.py`` (the match proof) and the Lab run source "phone grids" (``run_job``: a run that takes its
frames, seg grids, depth grids and LiDAR grids from ``<name>.stages.jsonl`` / ``.bin`` instead of running the models, then the
usual collision pass on them). The record is ``common/docs/device-parity.md`` 4.4, the timings parity fields 4.5.

``load`` returns the arrays of every analysed frame in the timings list. A frame the writer dropped has no grid: the nearest
earlier recorded frame stands in (``dropped`` lists them). The timings ``sensorCut`` / ``runner`` fields, when present, give
``cuts`` (``engine.pipeline.live.SensorCuts``) and ``runner``; a recording without them has ``cuts`` None and the cutoffs of
``cutoff`` (the Lab's estimate, ``store_requests.frame_cutoff``)."""

# ruff: noqa: E501
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from lab.stages import phonerecord as pr
from lab.store import requests as store_requests

__all__ = [
    "PhoneFrames",
    "RunnerInfo",
    "can_run",
    "lidar_provider",
    "load",
    "run_job",
    "runner_switches",
    "stage_paths",
]

SWITCH_KEYS = {
    "arkitWalking": "arkit_walking",
    "arkitPanning": "arkit_panning",
    "planeFitWithLidar": "plane_fit_with_lidar",
}
RUN_FILE = "phone_run.npz"  # the run's phone-only arrays (cuts, LiDAR grids)
RUN_JSON = "phone_run.json"  # the run's runner line


@dataclass
class RunnerInfo:
    """The ``runner`` line of the timings, as the collision pass needs it (video clock)."""

    lens: dict[str, float] | None
    switches: dict[str, bool]  # the Lab's names (``RUNNER_KEYS``); ``anchored`` = the phone's ``incremental``
    lens_frames: list[float] = field(default_factory=list)
    imu_start: float | None = None
    gps_start: float | None = None
    pose_effective: str = ""


@dataclass
class PhoneFrames:
    name: str
    t0: float
    idx: list[int]  # phone frame index ``i`` of each replay frame
    times: np.ndarray[Any, Any]
    cutoff: np.ndarray[Any, Any]  # the one-array estimate (``frame_cutoff`` + shift)
    grids: np.ndarray[Any, Any]
    depth: np.ndarray[Any, Any]
    lidar: np.ndarray[Any, Any] | None  # (n, h, w) float32, NaN = none; None = the record has no LiDAR block at all
    lidar_has: np.ndarray[Any, Any] | None  # bool per frame: the record carries a grid for it
    dropped: list[int]
    max_dt: float
    n_timings: int
    motion_t: list[float]
    cuts: Any  # engine.pipeline.live.SensorCuts | None
    runner: RunnerInfo | None
    record: pr.PhoneRecord


def stage_paths(rec: dict[str, Any]) -> tuple[Path, Path] | None:
    """``(jsonl, bin)`` of the recording's stage record, None without one (single-video recordings only)."""
    chapters = rec.get("chapters") or []
    if len(chapters) != 1:
        return None
    vid = Path(chapters[0]["file"])
    jsonl, binp = pr.paths_for(vid.parent, vid.stem)
    return (jsonl, binp) if jsonl.is_file() and binp.is_file() else None


def can_run(rec: dict[str, Any]) -> bool:
    """Whether a "phone grids" run is possible: a stage record and a timings sidecar next to the video."""
    return bool(rec.get("timings")) and stage_paths(rec) is not None


def runner_switches(info: RunnerInfo | None) -> dict[str, bool]:
    return dict(info.switches) if info is not None else {}


def _runner_info(r: pr.RunnerLine) -> RunnerInfo:
    sw = {SWITCH_KEYS[k]: v for k, v in r.switches.items() if k in SWITCH_KEYS}
    sw["anchored"] = bool(r.incremental)
    return RunnerInfo(r.lens, sw, r.lens_frames, r.imu_start, r.gps_start, r.pose_effective)


def _timings_lines(path: Path, t0: float) -> tuple[list[dict[str, Any]], list[float]]:
    """The ``frame`` lines sorted by ``i`` and the source-frame times of the ``motion`` lines (video clock)."""
    frames: list[dict[str, Any]] = []
    motion_t: list[float] = []
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            d = json.loads(line)
            if d.get("type") == "frame":
                frames.append(d)
            elif d.get("type") == "motion":
                motion_t.append(float(d["frameT"]) - t0)
    frames.sort(key=lambda d: int(d["i"]))
    motion_t.sort()
    return frames, motion_t


def build_cuts(
    idx: list[int], times: np.ndarray[Any, Any], estimate: np.ndarray[Any, Any], tp: pr.TimingsParity
) -> Any:
    """``SensorCuts`` of the frames from the timings ``sensorCut`` fields; None when no frame has one. A frame without
    a value takes the Lab's estimate (``estimate``) for the IMU cut and None (= the IMU's) for the others."""
    from engine.pipeline.live import SensorCuts

    if not any(i in tp.cuts for i in idx):
        return None
    n = len(idx)
    nan = float("nan")
    imu, gps, ar, snap = (np.full(n, nan) for _ in range(4))
    rebuild = np.zeros(n, bool)
    for k, i in enumerate(idx):
        c = tp.cuts.get(i)
        imu[k] = estimate[k]
        if c is None:
            continue
        if c.imu is not None:
            imu[k] = c.imu
        gps[k] = nan if c.gps is None else c.gps
        ar[k] = nan if c.ar is None else c.ar
        snap[k] = nan if c.snap is None else c.snap
        rebuild[k] = c.ego_mode == "rebuild"
    return SensorCuts(imu=imu, gps=gps, ar=ar, snap=snap, rebuild=rebuild)


def load(
    rec: dict[str, Any],
    end_t: float | None = None,
    cutoff_shift: float = 0.0,
    finish_lead: float | None = None,
    with_fields: bool = True,
) -> PhoneFrames:
    """The phone's inputs of recording ``rec`` (a ``recordings.get_recording`` dict) up to video second ``end_t`` (None: the
    whole record). ``with_fields`` False ignores the HKA26.5 fields (``cuts`` / ``runner`` None, no LiDAR): the estimates."""
    paths = stage_paths(rec)
    if paths is None or not rec.get("timings"):
        raise pr.PhoneRecordError("the recording has no stage record or no timings sidecar")
    name = paths[0].name.removesuffix(".stages.jsonl")
    t0 = store_requests.first_frame_host_t(rec.get("telemetry"))
    tpath = Path(str(rec["timings"]))
    tframes, motion_t = _timings_lines(tpath, t0)
    if not tframes:
        raise pr.PhoneRecordError(f"{tpath}: no frame lines")
    record = pr.PhoneRecord(*paths)
    kept: dict[int, pr.RecordFrame] = {}
    cap = None if end_t is None else end_t + 1.0
    for kf in record.frames(until_video_t=cap, validate=True, with_stages=False):
        kept[kf.i] = kf
    if not kept:
        raise pr.PhoneRecordError("the record has no frame in range")
    first = next(iter(kept.values()))
    rows, cols = first.seg_shape
    dh, dw = first.depth_shape or (68, 120)
    lh, lw = next((f.lidar_shape for f in kept.values() if f.lidar_shape), (dh, dw))
    any_lidar = with_fields and any(f.lidar_shape for f in kept.values())

    sel = [d for d in tframes if cap is None or int(d["i"]) <= max(kept)]
    idx = [int(d["i"]) for d in sel]
    n = len(sel)
    times = np.empty(n, np.float64)
    cutoff = np.empty(n, np.float64)
    grids = np.zeros((n, rows, cols), np.uint8)
    depth = np.full((n, dh, dw), np.nan, np.float16)
    lidar = np.full((n, lh, lw), np.nan, np.float32) if any_lidar else None
    lidar_has = np.zeros(n, bool) if any_lidar else None
    have = np.zeros(n, bool)
    dropped: list[int] = []
    max_dt = 0.0
    last_k = -1
    for k, d in enumerate(sel):
        i = int(d["i"])
        t_host = float(d["frameT"]) - t0
        fr: pr.RecordFrame | None = kept.get(i)
        times[k] = fr.video_t if fr is not None else t_host
        if fr is not None:
            max_dt = max(max_dt, abs(fr.video_t - t_host))
        tt = d.get("t")
        cutoff[k] = store_requests.frame_cutoff(d) - t0 if tt is not None else times[k] + 0.1
        if finish_lead is not None and tt is not None:
            cutoff[k] = float(tt) - finish_lead - t0
        cutoff[k] += cutoff_shift
        if fr is not None:
            if fr.seg_shape != (rows, cols):
                raise pr.PhoneRecordError(f"frame {i}: seg {fr.seg_shape} differs from {(rows, cols)}")
            seg, dep, lid = record.read_arrays(fr)
            grids[k] = seg
            if dep is not None:
                depth[k] = dep
            if lidar is not None and lidar_has is not None and lid is not None:
                lidar[k] = lid.astype(np.float32)
                lidar_has[k] = True
            have[k] = True
            last_k = k
        else:
            dropped.append(i)
            if last_k >= 0:  # the nearest earlier recorded frame stands in (state after a gap is approximate)
                grids[k], depth[k] = grids[last_k], depth[last_k]
                if lidar is not None and lidar_has is not None:
                    lidar[k], lidar_has[k] = lidar[last_k], lidar_has[last_k]
    if not have.any():
        raise pr.PhoneRecordError("no recorded frame among the timings frames")
    first_k = int(np.argmax(have))
    for k in range(first_k):  # dropped before the first recorded frame: the first recorded stands in
        grids[k], depth[k] = grids[first_k], depth[first_k]
        if lidar is not None and lidar_has is not None:
            lidar[k], lidar_has[k] = lidar[first_k], lidar_has[first_k]
    record.close()

    cuts = runner = None
    if with_fields:
        tp = pr.read_timings(tpath, t0)
        cuts = build_cuts(idx, times, cutoff, tp)
        runner = _runner_info(tp.runner) if tp.runner is not None else None
    return PhoneFrames(
        name=name,
        t0=t0,
        idx=idx,
        times=times,
        cutoff=cutoff,
        grids=grids,
        depth=depth,
        lidar=lidar,
        lidar_has=lidar_has,
        dropped=dropped,
        max_dt=max_dt,
        n_timings=len(tframes),
        motion_t=motion_t,
        cuts=cuts,
        runner=runner,
        record=record,
    )


def lidar_provider(times: np.ndarray[Any, Any], lidar: np.ndarray[Any, Any], has: np.ndarray[Any, Any]) -> Any:
    """The engine's LiDAR input from the record: ``t -> (h, w) float32 grid (metres, NaN = none)`` of the analysed frame at video
    time ``t`` (the frame's own grid, not the nearest saved ``lidar.bin`` record); None for a frame the phone had no grid for or a
    time that is no frame's."""
    order = np.argsort(times, kind="stable")
    st = np.asarray(times, np.float64)[order]

    def at(t: float) -> np.ndarray[Any, Any] | None:
        j = int(np.searchsorted(st, float(t)))
        cand = [c for c in (j - 1, j) if 0 <= c < len(st)]
        if not cand:
            return None
        best = min(cand, key=lambda c: abs(float(st[c]) - float(t)))
        if abs(float(st[best]) - float(t)) > 1e-4:
            return None
        k = int(order[best])
        return lidar[k] if bool(has[k]) else None

    return at


# --- the Lab run source "phone grids" -----------------------------------------------------------------------------------


def _lut(segmentation: Any) -> np.ndarray[Any, Any]:
    lut = np.zeros((max(max(segmentation.CLASSES) + 1, 256), 4), np.uint8)
    for cid, info in segmentation.CLASSES.items():
        level = info["safetyLevel"]
        if level:
            lut[cid] = (*segmentation.SAFETY_LEVELS[level]["color"], 255)
    return lut


def run_job(run_id: str, ctx: Any) -> None:
    """The inference job of a run with ``request.source == "phone"``: the frames, seg / depth / LiDAR grids and sensor bounds come from
    the phone's stage record, no model runs (no GPU). Stores what the normal inference stores (``grids.npz``, ``depth.npz``,
    ``motion.npz`` with the source frame times only, ``sensor_cutoff.npz``, the masks), plus ``phone_run.npz`` / ``phone_run.json``
    (the per-sensor cuts, the LiDAR grids and the runner line) that the collision pass reads; then the collision pass, the world map and
    the LiDAR score as after a model run."""
    import cv2

    import segmentation
    from lab import recordings
    from lab.stages import collision as stage_collision
    from lab.stages import lidar as stage_lidar
    from lab.store import constants, runs, util

    doc = runs.get_run(run_id)
    req = doc["request"]
    rec = recordings.get_recording(req["recording"])
    if rec is None:
        raise RuntimeError("Recording disappeared")
    ctx.check_cancel()
    runs._update_run(run_id, status="running", progress=0.0)
    t_start = time.perf_counter()
    pf = load(rec)
    n = len(pf.times)
    out = runs.run_dir(run_id)
    masks_dir = out / "masks"
    if masks_dir.exists():
        for old in masks_dir.glob("*.png"):
            old.unlink()
    masks_dir.mkdir(parents=True, exist_ok=True)
    lut = _lut(segmentation)
    rows, cols = pf.grids.shape[1:]
    for i in range(n):
        ctx.check_cancel()
        cv2.imwrite(str(masks_dir / f"{i}.png"), cv2.cvtColor(lut[pf.grids[i]], cv2.COLOR_RGBA2BGRA))
        if i % 50 == 0:
            runs._update_run(run_id, persist=False, progress=0.5 * i / n)
    class_names = [segmentation.CLASSES[i]["name"] for i in sorted(segmentation.CLASSES)]
    runs._update_run(
        run_id,
        gridW=int(cols),
        gridH=int(rows),
        srcW=rec["width"],
        srcH=rec["height"],
        inputSpec={
            "w": int(cols),
            "h": int(rows),
            "description": "the phone's stage record (seg grid as the phone's rule stages received it)",
            "resample": "phone",
        },
        classNames=class_names,
        window=store_requests.run_window(rec, req),
        gridWindow=None,
    )
    t = pf.times.astype(np.float64)
    np.savez_compressed(out / "grids.npz", grids=pf.grids, t=t, index=np.arange(n, dtype=np.int32))
    np.savez_compressed(
        out / "depth.npz",
        depth=pf.depth,
        t=t,
        units=np.array("metric"),
        anchor=np.array(constants.DEPTH_ANCHOR.get("hkm", "")),
    )
    mt = np.asarray(pf.motion_t, np.float64)
    nan = np.full(len(mt), np.nan)
    np.savez_compressed(
        out / "motion.npz",
        t=mt,
        dx=nan.copy(),
        dy=nan.copy(),
        resid=nan.copy(),
        foe=nan.copy(),
        imageMotion=np.array(False),
    )
    imu_cut = pf.cuts.imu if pf.cuts is not None else pf.cutoff
    np.savez_compressed(
        out / "sensor_cutoff.npz",
        t=t,
        cutoff=np.asarray(imu_cut, np.float64),
        lens_t=np.array(pf.runner.lens_frames if pf.runner else [], np.float64),
    )
    arrays: dict[str, Any] = {"t": t}
    if pf.cuts is not None:
        c = pf.cuts
        arrays.update(imu=c.imu, gps=c.gps, ar=c.ar, snap=c.snap, rebuild=c.rebuild)
    if pf.lidar is not None and pf.lidar_has is not None:
        arrays.update(lidar=pf.lidar.astype(np.float16), lidar_has=pf.lidar_has)
    np.savez_compressed(out / RUN_FILE, **arrays)
    info = {
        "name": pf.name,
        "frames": n,
        "dropped": pf.dropped,
        "runner": None
        if pf.runner is None
        else {
            "lens": pf.runner.lens,
            "switches": pf.runner.switches,
            "poseEffective": pf.runner.pose_effective,
            "imuStartT": pf.runner.imu_start,
            "gpsStartT": pf.runner.gps_start,
        },
        "sensorCut": pf.cuts is not None,
        "lidar": pf.lidar is not None,
    }
    (out / RUN_JSON).write_text(json.dumps(info, indent=1) + "\n", encoding="utf-8")
    runs._update_run(
        run_id,
        analysisVersion=constants.ANALYSIS_VERSION,
        motionFrames=len(mt),
        frameCount=n,
        msPerFrame=round((time.perf_counter() - t_start) * 1000 / n, 1),
        seekSeconds=0.0,
        depth="hkm",
        depthUnits="metric",
        depthMsPerFrame=0.0,
        phoneGrids={
            "dropped": pf.dropped,
            "sensorCut": pf.cuts is not None,
            "lidar": pf.lidar is not None,
            "runner": pf.runner is not None,
        },
        progress=0.5,
    )
    util._log(f"run {run_id}: phone grids, {n} frames ({len(pf.dropped)} dropped by the writer)")
    ctx.check_cancel()
    cdoc = None
    try:
        cdoc = stage_collision.collision_pass(run_id)
    except Exception as exc:
        util._log(f"run {run_id}: collision pass failed: {exc!r}")
    if cdoc is not None:
        stage_collision._build_worldmap(run_id, cdoc["id"])
    try:
        stage_lidar.lidar_pass(run_id)
    except Exception as exc:
        util._log(f"run {run_id}: lidar score failed: {exc!r}")
    ctx.finish(status="done", progress=1.0)


@dataclass
class PhoneRun:
    """What the collision pass reads of a phone-grids run (``load_run``)."""

    cuts: Any
    lens: dict[str, float] | None
    switches: dict[str, bool]
    lidar: Any  # provider or None


def load_run(run_dir: Path, times: np.ndarray[Any, Any]) -> PhoneRun | None:
    """The phone-only inputs of a phone-grids run (``phone_run.npz`` / ``.json``), None for any other run or when they do not line up
    with ``times``."""
    f, j = run_dir / RUN_FILE, run_dir / RUN_JSON
    if not f.exists() or not j.exists():
        return None
    from engine.pipeline.live import SensorCuts

    with np.load(f) as z:
        t = z["t"]
        if len(t) != len(times) or not np.allclose(t, times):
            return None
        cuts = (
            SensorCuts(imu=z["imu"], gps=z["gps"], ar=z["ar"], snap=z["snap"], rebuild=z["rebuild"])
            if "imu" in z.files
            else None
        )
        provider = lidar_provider(t, z["lidar"].astype(np.float32), z["lidar_has"]) if "lidar" in z.files else None
    info = json.loads(j.read_text(encoding="utf-8"))
    runner = info.get("runner") or {}
    return PhoneRun(cuts, runner.get("lens"), dict(runner.get("switches") or {}), provider)
