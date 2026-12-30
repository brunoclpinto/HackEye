"""The inference job (v26.3.0 p5-04): segmentation (and depth) over the window, then the collision pass and map.

`_run_job(run_id, cache, ctx)` takes the `JobContext` the worker built (`ctx.check_cancel()`, `ctx.finish(**fields)`).
The two passes are read as attributes of `lab.stages.collision` at call time, so a test patch is seen. The flat model
modules and `profiles` are imported lazily inside the job.
"""

# ruff: noqa: E501

from __future__ import annotations

import shutil
import time
from typing import TYPE_CHECKING, Any

import cv2
import numpy as np

from lab import recordings
from lab.stages import collision as stage_collision
from lab.stages import lidar as stage_lidar
from lab.stages.frames import _FrameReader
from lab.store import constants, runs, util
from lab.store import requests as store_requests
from lab.store.jobctx import JobContext

if TYPE_CHECKING:
    from numpy.typing import NDArray

    from lab.stages.models import _ModelCache


def _default_context(run_id: str) -> JobContext:
    """The context of a caller that has none: the worker's cancel flag and finish, read from the `analysis` facade."""
    from lab import analysis

    def is_cancelled() -> bool:
        flag = analysis._cancel_flags.get(run_id)
        return flag is not None and flag.is_set()

    return JobContext(run_id, is_cancelled=is_cancelled, finish=analysis._finish)


def _arkit_live(
    run_id: str,
    doc: dict[str, Any],
    reader: _FrameReader,
    sens: dict[str, Any] | None,
    ticks: list[float],
    tick_cutoffs: list[float] | None,
    req: dict[str, Any],
) -> bool:
    """v26.7.0: whether the run's own collision pass (default config, no overrides) is ARKit-live, from the container's frame times and
    the telemetry before any frame is decoded (the analysed frames are predicted from the ticks as the loop takes them). A wrong
    guess only costs time: a re-run whose config reads the image motion computes it on demand."""
    if sens is None or "arpose" not in sens or not len(sens["arpose"]) or not ticks:
        return False
    cfg = stage_collision.default_config(doc)
    if cfg is None:
        return False
    from engine.pipeline.live import arkit_live_plan

    dedupe = reader.frame_t is not None or bool(req.get("frameTimes"))
    times: list[float] = []
    cuts: list[float] = []
    for k, tick in enumerate(ticks):
        i, f = reader._locate(tick)
        if i >= len(reader.chapters):
            break
        t = reader._time(i, f)
        if dedupe and times and t <= times[-1] + 1e-9:
            if tick_cutoffs is not None:
                cuts[-1] = max(cuts[-1], tick_cutoffs[k])
            continue
        times.append(t)
        if tick_cutoffs is not None:
            cuts.append(tick_cutoffs[k])
    if not times:
        return False
    try:
        return arkit_live_plan(
            cfg, sens, times, cuts if tick_cutoffs is not None else None, reader.source_times(ticks[0])
        )
    except Exception as exc:  # a plan that cannot be made is a plan that needs the image motion
        util._log(f"run {run_id}: ARKit-live plan failed ({exc!r}): image motion on")
        return False


def _run_job(run_id: str, cache: _ModelCache, ctx: JobContext | None = None) -> None:
    import profiles
    import segmentation
    from letterbox import letterbox_with_meta
    from profiles import resolve_input_spec
    from segmentation import grid_from_semantic_mask

    doc = runs.get_run(run_id)
    req = doc["request"]
    if req.get("source") == "phone":  # v26.7.1: the phone's own grids from its stage record, no model
        from lab.stages import phonegrids

        phonegrids.run_job(run_id, ctx if ctx is not None else _default_context(run_id))
        return
    device = doc.get("device") or "gpu"  # older run docs predate the field
    rec = recordings.get_recording(req["recording"])
    if rec is None:
        raise RuntimeError("Recording disappeared")
    if ctx is None:  # direct callers (tests) pass no context: cancel flags and finish come through the facade
        ctx = _default_context(run_id)
    ctx.check_cancel()
    runs._update_run(run_id, status="running", progress=0.0)

    model = cache.get(req["model"], device)
    src_w, src_h = rec["width"], rec["height"]
    profile = None if req["profile"] == "default" else req["profile"]
    # The analysed window of the frame (CONTRACTS section 1a): the full frame, or a portrait window of it. The stored
    # grids, masks and depth maps always span the whole source frame at the same cell size; cells outside the window
    # hold NO_DATA.
    win = store_requests.run_window(rec, req)
    windowed = not profiles.is_full_window(win, src_w, src_h)
    spec = resolve_input_spec(win["w"], win["h"], profile, None, None)
    # v26.5.8 (W3): a phone recording is a 4K frame at 18.7 px/deg: the bilinear 3x downscale aliases the fine
    # texture the model reads as 'void'. INTER_AREA (antialiased) is the input setting
    # (v26.6.2: always; the bilinear one is gone).
    mobile_resample = constants.MOBILE_RESAMPLE
    interp = cv2.INTER_AREA if mobile_resample == "area" else cv2.INTER_LINEAR
    grid_h = round(constants.GRID_W * src_h / src_w)
    g0, gcols = profiles.grid_columns(win, src_w, constants.GRID_W) if windowed else (0, constants.GRID_W)
    d0, d1 = (
        round(g0 * constants.DEPTH_W / constants.GRID_W),
        round((g0 + gcols) * constants.DEPTH_W / constants.GRID_W),
    )

    # class id -> RGBA; safety level 0 (ignored) stays fully transparent. Row 255 (no data) too.
    lut = np.zeros((max(max(segmentation.CLASSES) + 1, 256 if windowed else 0), 4), np.uint8)
    for cid, info in segmentation.CLASSES.items():
        level = info["safetyLevel"]
        if level:
            lut[cid] = (*segmentation.SAFETY_LEVELS[level]["color"], 255)

    start, end, fps = req["start"], req["end"], req["fps"]
    kf_every = int(req.get("keyframeEvery", 1))  # v26.4.9: the networks run on every kf_every-th frame only
    # v26.5.22: an explicit frame list (``frameTimes``) replaces the fixed rate; the nearest source frame of each time
    ticks: list[float] = (
        [float(t) for t in req["frameTimes"]]
        if req.get("frameTimes")
        else [start + k / fps for k in range(int(np.ceil((end - start) * fps - 1e-9)))]
    )
    n_target = len(ticks)
    # v26.6.0: per-tick sensor cutoff from the phone's timings sidecar (None: no sidecar list, or no cutoff on a line)
    tick_cutoffs: list[float] | None = None
    if req.get("frameTimesFrom"):
        tick_cutoffs = store_requests.sensor_cutoffs(rec, str(req["frameTimesFrom"]), ticks)
    seen: list[tuple[float, float]] = []  # (source frame time, cutoff) of every tick that got a frame
    out = runs.run_dir(run_id)
    masks_dir = out / "masks"
    if masks_dir.exists():
        for old in masks_dir.glob("*.png"):
            old.unlink()
    masks_dir.mkdir(parents=True, exist_ok=True)
    runs._update_run(
        run_id,
        gridW=constants.GRID_W,
        gridH=grid_h,
        srcW=src_w,
        srcH=src_h,
        inputSpec={"w": spec.dst_w, "h": spec.dst_h, "description": spec.description, "resample": mobile_resample},
        classNames=cache.class_names,
        window=win,
        gridWindow={"c0": g0, "cols": gcols} if windowed else None,
    )

    depth_model = None
    if req.get("depth", "none") != "none":
        depth_model = cache.get_depth(req["depth"], device)
        util._log(f"run {run_id}: depth {req['depth']}")
    student_depth = depth_model is not None and req["depth"] in constants.STUDENT_DEPTH
    hkm_cam = None
    if depth_model is not None and req["depth"] in constants.HKM_DEPTH:  # v26.5.19: focal length, camera height, pitch
        from lab.stages.depthcond import HkmCamera

        hkm_cam = HkmCamera(rec, str(req.get("depthCond") or "imu"))
        util._log(
            f"run {run_id}: hkm depth: K from {hkm_cam.k_source}, camera height {hkm_cam.height_m:.2f} m, "
            f"pitch from {hkm_cam.pitch_source}"
        )
    depth_units = "metric" if student_depth else None  # the student's range is metres along the ray (kind "range")
    depth_maps: list[NDArray[Any]] = []
    depth_seconds = 0.0

    def _depth_map(raw: NDArray[Any], units: str | None) -> NDArray[Any]:
        """One stored depth map (120x68, float16, full-frame, NaN outside the window) of a raw model depth map."""
        small_d = cv2.resize(
            raw,
            (d1 - d0, constants.DEPTH_H) if windowed else (constants.DEPTH_W, constants.DEPTH_H),
            interpolation=cv2.INTER_AREA,
        )
        small_d[~np.isfinite(small_d) | (small_d <= 0)] = np.nan
        if windowed:  # full-frame depth map: NaN outside the window
            full_d = np.full((constants.DEPTH_H, constants.DEPTH_W), np.nan, small_d.dtype)
            full_d[:, d0:d1] = small_d
            small_d = full_d
        if units == "metric":
            return np.clip(small_d, constants.DEPTH_MIN_M, constants.DEPTH_MAX_M).astype(np.float16)
        rel: NDArray[Any] = np.maximum(small_d, constants.DEPTH_MIN_REL).astype(np.float16)
        return rel

    # v26.5.1: a phone recording times every frame by the telemetry (``frame_t``: drops and a variable frame rate keep
    # their real times); no sensors / no per-frame times: index / fps
    sens = recordings.sensors_for(rec["id"]) if rec.get("telemetry") else None
    # v26.7.0: an ARKit-live run (the walking frame and the pan from the ARKit pose, ``live.arkit_live_plan``) never reads the image
    # motion: the motion track holds the source frame times only and the frames are not converted or correlated. A collision re-run
    # whose config needs it computes it on demand (``collision.image_motion_pass``).
    reader = _FrameReader(rec, motion_end=end, frame_times=(sens or {}).get("frame_t"))
    image_motion = not _arkit_live(run_id, doc, reader, sens, ticks, tick_cutoffs, req)
    if not image_motion:
        reader = _FrameReader(rec, motion_end=end, frame_times=(sens or {}).get("frame_t"), image_motion=False)
        util._log(f"run {run_id}: ARKit-live run: the motion track holds the source frame times only")
    sched = (
        store_requests.read_timings_scheduler(rec, str(req["frameTimesFrom"])) if req.get("frameTimesFrom") else None
    )
    if sched is not None:
        runs._update_run(run_id, timingsScheduler=sched)
    grids: list[NDArray[Any]] = []
    times: list[float] = []
    t_start = time.perf_counter()
    try:
        for k in range(n_target):
            ctx.check_cancel()
            got = reader.read(ticks[k])
            if got is None:
                break
            frame_t, bgr = got
            if (reader.frame_t is not None or req.get("frameTimes")) and times and frame_t <= times[-1] + 1e-9:
                if tick_cutoffs is not None:
                    seen.append((frame_t, tick_cutoffs[k]))  # collapsed onto the frame the last tick took
                continue  # a gap in the video (or two listed times on one frame): the frame the last tick already took
            if k % kf_every:  # not a keyframe: the keyframe's grid and depth stand in (the collision pass ignores them)
                i = len(grids)
                grids.append(grids[-1])
                if depth_model is not None:
                    depth_maps.append(depth_maps[-1])
                shutil.copyfile(masks_dir / f"{i - 1}.png", masks_dir / f"{i}.png")
                times.append(frame_t)
                if tick_cutoffs is not None:
                    seen.append((frame_t, tick_cutoffs[k]))
                runs._update_run(run_id, persist=False, progress=(k + 1) / n_target)
                continue
            if windowed:
                bgr = np.ascontiguousarray(bgr[win["y0"] : win["y0"] + win["h"], win["x0"] : win["x0"] + win["w"]])
            rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
            if depth_model is not None and not student_depth:
                td = time.perf_counter()
                raw, depth_units = depth_model.predict(rgb, **(hkm_cam.at(frame_t) if hkm_cam else {}))
                depth_maps.append(_depth_map(raw, depth_units))
                depth_seconds += time.perf_counter() - td
            letterboxed, meta = letterbox_with_meta(rgb, spec.dst_w, spec.dst_h, interp)
            class_ids = model.predict_class_grid(letterboxed, spec.dst_w, spec.dst_h)
            grid = grid_from_semantic_mask(class_ids, meta).class_ids
            if student_depth:  # ray range of the same letterboxed frame (one forward when seg is the student too)
                td = time.perf_counter()
                assert depth_model is not None
                full_range = depth_model.predict_range(letterboxed)
                content = full_range[
                    round(round(meta.pad_y) / 4) : round(round(meta.pad_y + meta.src_h * meta.scale) / 4),
                    round(round(meta.pad_x) / 4) : round(round(meta.pad_x + meta.src_w * meta.scale) / 4),
                ]
                depth_maps.append(_depth_map(np.ascontiguousarray(content), depth_units))
                if depth_model is not model:  # a shared forward is already in the seg time
                    depth_seconds += time.perf_counter() - td

            # Crop the letterbox padding, then map 1:1 onto the frame.
            y0 = round(meta.pad_y)
            y1 = round(meta.pad_y + meta.src_h * meta.scale)
            x0 = round(meta.pad_x)
            x1 = round(meta.pad_x + meta.src_w * meta.scale)
            crop = grid[y0:y1, x0:x1].astype(np.uint8)
            if windowed:
                small = np.full((grid_h, constants.GRID_W), constants.NO_DATA, np.uint8)
                small[:, g0 : g0 + gcols] = cv2.resize(crop, (gcols, grid_h), interpolation=cv2.INTER_NEAREST)
            else:
                small = cv2.resize(crop, (constants.GRID_W, grid_h), interpolation=cv2.INTER_NEAREST)

            i = len(grids)
            rgba = lut[small]
            cv2.imwrite(str(masks_dir / f"{i}.png"), cv2.cvtColor(rgba, cv2.COLOR_RGBA2BGRA))
            grids.append(small)
            times.append(frame_t)
            if tick_cutoffs is not None:
                seen.append((frame_t, tick_cutoffs[k]))
            if i == 0:
                util._log(f"run {run_id}: first frame ready, seek {reader.seek_seconds:.2f}s")
            runs._update_run(run_id, persist=False, progress=(k + 1) / n_target)
        ctx.check_cancel()
        reader.finish_motion()
    finally:
        reader.close()

    if not grids:
        raise RuntimeError("No frames could be read from the requested range")
    elapsed = time.perf_counter() - t_start
    np.savez_compressed(
        out / "grids.npz",
        grids=np.stack(grids),
        t=np.array(times, np.float64),
        index=np.arange(len(grids), dtype=np.int32),
    )
    if tick_cutoffs is not None:  # v26.6.0: read by the collision pass, aligned with the de-duplicated frames
        cutoffs = store_requests.collapse_cutoffs(seen)
        if len(cutoffs) == len(times):
            # v26.7.0: ``lens_t`` = the frames the phone's lens is the median K of (``store_requests.lens_frame_times``)
            lens_t = store_requests.lens_frame_times(rec, str(req["frameTimesFrom"])) or []
            np.savez_compressed(
                out / "sensor_cutoff.npz",
                t=np.array(times, np.float64),
                cutoff=np.array(cutoffs, np.float64),
                lens_t=np.array(lens_t, np.float64),
            )
    if depth_model is not None:
        depth_fields: dict[str, Any] = {
            "depth": np.stack(depth_maps),
            "t": np.array(times, np.float64),
            "units": np.array(depth_units),
            "anchor": np.array(constants.DEPTH_ANCHOR.get(req["depth"], "")),
        }
        if student_depth:
            depth_fields["kind"] = np.array("range")  # absent = planar z (every other variant, every older run)
        np.savez_compressed(out / "depth.npz", **depth_fields)
        runs._update_run(
            run_id,
            depth=req["depth"],
            depthUnits=depth_units,
            depthMsPerFrame=round(depth_seconds * 1000 / len(depth_maps), 1),
        )
    motion = reader.motion_track()
    motion_arrays: dict[str, Any] = {**motion, "imageMotion": np.array(image_motion)}
    np.savez_compressed(out / "motion.npz", **motion_arrays)
    n_motion = len(motion["t"])
    util._log(
        f"run {run_id}: motion {n_motion} source frames, {reader.motion_seconds * 1000 / max(n_motion, 1):.2f} ms/frame"
    )
    runs._update_run(
        run_id,
        analysisVersion=constants.ANALYSIS_VERSION,
        motionFrames=n_motion,
        frameCount=len(grids),
        msPerFrame=round(elapsed * 1000 / len(grids), 1),
        seekSeconds=round(reader.seek_seconds, 3),
        progress=1.0,
    )
    util._log(f"run {run_id}: {len(grids)} frames in {elapsed:.1f}s")

    ctx.check_cancel()
    cdoc = None
    try:
        cdoc = stage_collision.collision_pass(run_id)
    except Exception as exc:
        util._log(f"run {run_id}: collision pass failed: {exc!r}")
    if cdoc is not None:
        stage_collision._build_worldmap(run_id, cdoc["id"])
    try:  # v26.5.0 W3: LiDAR depth score (an extra; nothing runs without a .lidar.bin)
        stage_lidar.lidar_pass(run_id)
    except Exception as exc:
        util._log(f"run {run_id}: lidar score failed: {exc!r}")
    ctx.finish(status="done", progress=1.0)
