"""The collision pass and the world-map step of a run (v26.3.0 p5-04).

`collision` and `worldmap` (src/) are imported lazily by their flat names so the Lab still runs inference while they are
absent; their entry points are read as attributes at call time (tests patch them). `lab.collisions` is imported
lazily (it imports `analysis`).
"""

# ruff: noqa: E501

from __future__ import annotations

import dataclasses
import inspect
import time
from typing import TYPE_CHECKING, Any

import numpy as np

from engine.egosignals import iphone
from lab import recordings
from lab.stages import worldmap as stage_worldmap
from lab.store import constants, runs, util

if TYPE_CHECKING:
    from pathlib import Path

ANCHORS = ("per-frame", "initial", "plane", "plane-lidar", "none")  # v26.5.21: plane-lidar = ``hkm``


def ego_sources(sens: dict[str, Any] | None) -> dict[str, Any] | None:
    """Rule 1 (v26.5.0): which device each ego signal comes from. The phone's IMU gives the body signals (cadence,
    stationary,
    heading / yaw, walking speed) and, when the phone is the camera (``imu.camera == "host"``), pitch / roll / horizon;
    else the tilt is from the image (a separate camera IMU stream of an external camera is a later version). None
    only for
    a missing sensors dict (nothing is added to the output); v26.6.4: every phone dict is the host's."""
    if sens is None:
        return None
    imu = sens.get("imu")
    tilt = "host" if isinstance(imu, dict) and imu.get("camera") == "host" else "image"
    return {"source": sens.get("source"), "body": "host", "tilt": tilt}


LIDAR_EXACT_S = 0.001  # a LiDAR record this close (video time) to the frame time is the frame's own sample


def lidar_provider(rec: dict[str, Any] | None, depth_hw: tuple[int, int], hold_out: int = 0) -> Any:
    """v26.5.2: the engine's LiDAR input: ``t -> (h, w) float32 LiDAR depth (m, NaN = none) on the depth grid`` at
    video time ``t`` (``stages.lidar.to_grid``: the spec's alignment rule), or None. v26.7.0: the phone uses
    the depth of the analysed frame itself, but ``lidar.bin`` keeps every 2nd depth frame
    (``CaptureFeedWorkflow.depthStride``) and the analysed frames (every 6th, even) are never among them, so
    no record sits at the frame time. The frame's sample is estimated as the time-weighted mean of the two
    records around ``t`` (a cell is NaN when either has no measurement; on 0066 / 0063 the median error of the
    LiDAR scale against the phone's is 0.0027 / 0.0029, nearest record 0.0057 / 0.0062, equal weights fit
    best); a record within ``LIDAR_EXACT_S`` of ``t`` is used as it is, and a single record within 70 ms stays
    the answer when there is none on the other side. ``hold_out`` n > 0: the frames whose nearest record
    (index % n == 0) is withheld give None, for the held-out score. None without LiDAR (the engine never reads
    files)."""
    from engine.egosignals.lidar import MAX_VIDEO_GAP_S as gap
    from lab.stages import lidar as stage_lidar

    reader = stage_lidar.open_reader(rec)
    if reader is None:
        return None
    cache: dict[int, np.ndarray[Any, Any]] = {}
    vt = np.asarray(reader.video_t, dtype=float)
    order = np.argsort(vt, kind="stable")
    sv = vt[order]

    def grid(k: int) -> np.ndarray[Any, Any]:
        if k not in cache:
            if len(cache) >= 4:
                cache.pop(next(iter(cache)))
            cache[k] = stage_lidar.to_grid(reader.read(k)[0], depth_hw[1], depth_hw[0])
        return cache[k]

    def at(t: float) -> np.ndarray[Any, Any] | None:
        k = reader.at_video_t(float(t))
        if k is None or (hold_out > 0 and k % hold_out == 0):
            return None
        tt = float(t)
        if abs(vt[k] - tt) <= LIDAR_EXACT_S:
            return grid(k)
        j = int(np.searchsorted(sv, tt))  # the records either side of t, in time order
        if not 0 < j < len(sv):
            return grid(k)
        lo, hi = int(order[j - 1]), int(order[j])
        if tt - sv[j - 1] > gap or sv[j] - tt > gap or sv[j] <= sv[j - 1]:
            return grid(k)
        w = (tt - sv[j - 1]) / (sv[j] - sv[j - 1])
        a, b = grid(lo), grid(hi)
        with np.errstate(invalid="ignore"):
            g = np.where(np.isfinite(a) & np.isfinite(b), (1.0 - w) * a + w * b, np.nan)
        return g.astype(np.float32)

    return at


def _build_worldmap(run_id: str, cid: str) -> None:
    """v26.2.6: the world map is built with the run, after the collision pass. A failure is logged; the run is done."""
    try:
        stage_worldmap.worldmap_pass(run_id, cid)
    except Exception as exc:
        util._log(f"run {run_id}: worldmap pass failed: {exc!r}")
        return
    from lab.stages import birdseye  # v26.4.5: the refiner layer, when its weights exist (never raises)

    birdseye.birdseye_phase(run_id, cid)


# v26.6.4: no "imu" group (a run needs the IMU). "lidar" has no sensors key: it is the lidar mode "off"
# (see ``collision_pass``).
# v26.6.5: "arkit" removes the ARKit lines (pose + planes): the estimates of a phone without ARKit, scored against
# the ARKit truth (``tools/ab/calib.py --hide-arkit``). Nothing reads them before v26.6.7: the output is the same.
SIM_GROUPS: dict[str, tuple[str, ...]] = {
    "gps": ("gps", "gps_t", "gps_fix", "gps_dop", "gps_utc"),
    "arkit": ("arpose_t", "arpose", "arpose_tracking", "planes"),
}


def simulate_drop_groups(config: dict[str, Any]) -> list[str]:
    """v26.5.15 (``ego.simulate.drop``): the validated, ordered list of simulated sensor losses (lidar, gps, arkit).
    v26.6.4: the IMU group is gone. v26.6.5: ``arkit``."""
    drop = ((config.get("ego") or {}).get("simulate") or {}).get("drop") or []
    bad = [d for d in drop if d not in ("lidar", "gps", "arkit")]
    if bad:
        raise ValueError(f"ego.simulate.drop: unknown sensor {bad!r} (lidar, gps, arkit)")
    return [d for d in ("lidar", "gps", "arkit") if d in drop]


def mask_sensors(sens: dict[str, Any] | None, drop: list[str]) -> dict[str, Any] | None:
    """The sensors without the dropped groups: a shallow COPY (the ``recordings.sensors_for`` cache is shared and never
    mutated). Keeps lens, the ``imu`` host marker, source, frame_K / frame_t, shutter, ISO. ``None`` stays ``None``."""
    if sens is None or not any(d in SIM_GROUPS for d in drop):
        return sens
    out = dict(sens)
    for g in drop:
        for k in SIM_GROUPS.get(g, ()):
            out.pop(k, None)
    return out


def sensor_cutoff_for(run_dir: Path, times: np.ndarray[Any, Any]) -> np.ndarray[Any, Any] | None:
    """v26.6.0: the run's per-frame sensor cutoffs (``sensor_cutoff.npz``, written by the analysis from the phone's
    timings sidecar), aligned with the analysed frame times; None when the run has none or they do not line up."""
    f = run_dir / "sensor_cutoff.npz"
    if not f.exists():
        return None
    with np.load(f) as z:
        t, c = z["t"], z["cutoff"]
    if len(t) != len(times) or not np.allclose(t, times):
        return None
    return np.asarray(c, dtype=np.float64)


def lens_times_for(run_dir: Path) -> np.ndarray[Any, Any] | None:
    """v26.7.0: the video times of the frames the phone built its lens from (``sensor_cutoff.npz`` ``lens_t``), or None
    (a run made before v26.7.0, or without the phone's frame list): the lens is then the whole recording's median K."""
    f = run_dir / "sensor_cutoff.npz"
    if not f.exists():
        return None
    with np.load(f) as z:
        lt = z["lens_t"] if "lens_t" in z.files else None
    return None if lt is None or not len(lt) else np.asarray(lt, dtype=np.float64)


def default_config(doc: dict[str, Any]) -> dict[str, Any] | None:
    """v26.7.0: the collision config a run's own pass (no overrides) uses: the loaded config with the run's depth profile and the
    keyframe override; None when src/collision.py is missing. What ``arkit_live_plan`` is asked about at inference time."""
    try:
        import collision
    except ImportError:
        return None
    from lab import collisions

    overrides: dict[str, Any] = {}
    kf_every = int(doc["request"].get("keyframeEvery", 1))
    if kf_every > 1:
        overrides = {"collision": {"perception.keyframeEvery": kf_every}}
    cfg, _ = collisions.apply_depth_profile(
        collision.load_config(),
        constants.canonical_depth(str(doc["request"].get("depth") or doc.get("depth") or "")),
        overrides,
    )
    cfg = collisions.apply_overrides(cfg, overrides, "collision")
    assert isinstance(cfg, dict)
    return cfg


def image_motion_pass(
    run_id: str, doc: dict[str, Any], rec: dict[str, Any], times: np.ndarray[Any, Any], progress: Any = None
) -> dict[str, Any]:
    """v26.7.0: the image motion of a run whose ``motion.npz`` holds the source frame times only (``imageMotion`` False): the
    motion-only pass over the recording (``_FrameReader`` with ``motion_end``, no models), from the run's first analysed frame to the
    request's end, exactly as the inference pass builds it. Saves ``motion.npz`` with ``imageMotion`` True and returns the motion dict
    (``t``, ``dx``, ``dy``, ``resid``, ``foe``). ``progress(frac)`` reports 0..1."""
    from lab.stages.frames import _FrameReader

    out = runs.run_dir(run_id)
    sens = recordings.sensors_for(rec["id"]) if rec.get("telemetry") else None
    end = float(doc["request"]["end"])
    reader = _FrameReader(rec, motion_end=end, frame_times=(sens or {}).get("frame_t"))
    total = max(1, len(reader.source_times(float(times[0]))))
    reader.progress = (lambda n: progress(min(1.0, n / total))) if progress is not None else None
    t0 = time.perf_counter()
    try:
        if reader.read(float(times[0])) is None:
            raise RuntimeError("image motion: the recording has no frame at the run's first time")
        reader.finish_motion()
    finally:
        reader.close()
    motion: dict[str, Any] = reader.motion_track()
    arrays: dict[str, Any] = {**motion, "imageMotion": np.array(True)}
    np.savez_compressed(out / "motion.npz", **arrays)
    util._log(f"run {run_id}: image motion pass {len(motion['t'])} source frames in {time.perf_counter() - t0:.1f}s")
    return motion


def collision_pass(
    run_id: str, overrides: dict[str, Any] | None = None, label: str = "", job: Any = None
) -> dict[str, Any] | None:
    """Compute a NEW collision run (v26.2.8: next id c<n>, never reused) from grids.npz using the recording's
    current settings, plus optional config `overrides` ({"collision": {dotted key: value}, "worldmap": {...}},
    validated, applied to in-memory copies).
    Writes runs/<id>/collisions/<cid>/{hazards.json, events.json, collision.json}; the world map is built by
    `worldmap_pass`. Returns the collision.json document, or None when src/collision.py is missing (the run stays
    valid without hazards). Raises lab.collisions.CollisionError (422) for bad overrides.
    v26.2.10: `job` (a lab.collisions.Job) = the id is already allocated and registered, its collision.json is in
    status `running`; the frame loop reports to `job.progress` (0-0.4) and stops when the job is cancelled; the job
    finishes the document after the map."""
    try:
        import collision
        import worldmap
    except ImportError as exc:
        util._log(f"collision module unavailable ({exc}); skipping collision pass")
        return None
    from lab import collisions

    doc = runs.get_run(run_id)
    overrides = collisions.validate_overrides(overrides)
    kf_every = int(doc["request"].get("keyframeEvery", 1))
    if kf_every > 1:  # v26.4.9: a run inferred on keyframes only is judged on them (an explicit override still wins)
        overrides = {
            **overrides,
            "collision": {"perception.keyframeEvery": kf_every, **(overrides.get("collision") or {})},
        }
    base_config = collision.load_config()
    base_wcfg = worldmap.load_config()
    # v26.5.20: each depth model has its own calibration rules: the run's depth profile (config ``depthProfiles``) over
    # the base config, then the run overrides over both (base < profile < run overrides)
    base_config, depth_profile = collisions.apply_depth_profile(
        base_config, constants.canonical_depth(str(doc["request"].get("depth") or doc.get("depth") or "")), overrides
    )
    collisions.check_overrides(overrides, base_config, base_wcfg)
    config = collisions.apply_overrides(base_config, overrides, "collision")
    wcfg = collisions.apply_overrides(base_wcfg, overrides, "worldmap")
    stored = recordings.get_settings(doc["request"]["recording"], config["defaultCamera"]["mount"])
    phone: Any = None  # v26.7.1: a "phone grids" run keeps the phone's runner line, sensor bounds and LiDAR grids
    if doc["request"].get("source") == "phone":
        from lab.stages import phonegrids

        with np.load(runs.run_dir(run_id) / "grids.npz") as z0:
            phone = phonegrids.load_run(runs.run_dir(run_id), z0["t"])
        if phone is not None and phone.lens:  # the phone's hfov (its lens) instead of the recording header's
            stored = {**stored, "hfovDeg": float(phone.lens["hfovDeg"])}
    # A windowed (portrait) run was cut for the side it was requested with: its collision pass uses that side.
    side = doc["request"].get("side") or stored["cameraSide"]
    settings = collision.resolve_settings(
        config,
        stored["mount"],
        stored["hfovDeg"],
        stored["cameraHeightM"],
        stored["stepLengthM"],
        distance_source=stored["distanceSource"],
        user_height_m=stored["userHeightM"],
        camera_location=stored["cameraLocation"],
        camera_side=side,
        object_distance=stored["objectDistance"],
        use_horizon=stored["useHorizon"],
    )
    window = None
    gwin = doc.get("gridWindow")
    if gwin:
        window = {**gwin, **doc["window"], "srcW": doc["srcW"], "srcH": doc["srcH"]}
    out = runs.run_dir(run_id)
    with np.load(out / "grids.npz") as z:
        grids, times = z["grids"], z["t"]
    motion = None  # v26.1.0 runs have no motion track
    image_motion = True
    if (out / "motion.npz").exists():
        with np.load(out / "motion.npz") as z:
            motion = {"t": z["t"], "dx": z["dx"], "dy": z["dy"]}
            image_motion = bool(z["imageMotion"]) if "imageMotion" in z.files else True  # v26.7.0: False = times only
            if "resid" in z.files:  # analysisVersion 3: residual flow, the stationary-user signal (v26.1.11)
                motion["resid"] = z["resid"]
            if "foe" in z.files:  # v26.5.3: the focus of expansion per frame (fraction of width); older runs: none
                motion["foe"] = z["foe"]
    sens = recordings.sensors_for(
        doc["request"]["recording"]
    )  # v26.2.11: the recording's telemetry (None: no telemetry: the engine refuses the run, ``NoImuError``)
    sim_drop = simulate_drop_groups(config)
    sens = mask_sensors(sens, sim_drop)  # v26.5.15: a copy; the sensors_for cache is never touched
    cutoff: Any = phone.cuts if phone is not None and phone.cuts is not None else sensor_cutoff_for(out, times)
    motion_pass_ran = False
    runner_sw = {
        **(phone.switches if phone is not None else {}),
        **(overrides.get("runner") or {}),
    }  # v26.7.1: the phone's switches first
    # v26.7.0: Lab-only A/B switches of the CausalRunner (not in the device config)
    if motion is not None and not image_motion:
        # v26.7.0: the run stored the source frame times only (an ARKit-live run). This re-run reads the image motion unless it is
        # ARKit-live too: compute it once (motion-only pass, cached in motion.npz), then go on.
        from engine.pipeline.live import arkit_live_plan

        rec0 = recordings.get_recording(doc["request"]["recording"]) or {}
        plan = arkit_live_plan(
            config,
            sens,
            times,
            cutoff,
            motion["t"],
            arkit_walking=bool(runner_sw.get("arkit_walking", True)),
            arkit_panning=bool(runner_sw.get("arkit_panning", True)),
        )
        if not plan:
            util._log(f"run {run_id}: this config reads the image motion: motion-only pass")
            motion_pass_ran = True
            motion = image_motion_pass(
                run_id, doc, rec0, times, (lambda p: job.report(0.1 * p)) if job is not None else None
            )
    # v26.5.1: the recording's calibrated lens (telemetry K scaled to the run's grid); no K: the hfov-only lens
    rec = recordings.get_recording(doc["request"]["recording"]) or {}
    lens_t = lens_times_for(out)
    if (
        phone is not None and phone.lens
    ):  # v26.7.1: the runner line's lens (settings.lens of the phone's run, on the grid)
        settings = dataclasses.replace(settings, lens=collisions.lens_of({**phone.lens, "source": "K"}))
        lens_t = None
        k_phone = True
    else:
        k_phone = False
    if lens_t is not None and sens is not None:  # v26.7.0: the phone's lens = the K of its frames up to the first
        sens = iphone.lens_of_frames(sens, lens_t) or sens
    k_lens = collisions.source_lens(
        sens,
        settings.hfov_deg,
        grids.shape[2],
        grids.shape[1],
        header_hfov=(rec.get("headerDefaults") or {}).get("hfovDeg"),
    )
    if k_lens is not None and not k_phone:
        settings = dataclasses.replace(settings, lens=k_lens)
    depth = None  # runs without a depth model have no depth.npz
    if (out / "depth.npz").exists():
        with np.load(out / "depth.npz") as z:
            units = str(z["units"]) if "units" in z.files else "metric"  # pre-v26.2.x runs are metric
            anchor: str | None = str(z["anchor"]) if "anchor" in z.files else ""
            raw_variant = str(doc["request"].get("depth") or doc.get("depth") or "")
            variant = constants.canonical_depth(raw_variant)
            if raw_variant in constants.LEGACY_DEPTH:  # v26.5.21: hkm-depth / hkm-depth-plane maps run as ``hkm``
                anchor = ""
            if anchor not in ANCHORS:  # npz field > variant table > default rule
                anchor = constants.DEPTH_ANCHOR.get(variant)
            if anchor is None:
                anchor = "per-frame" if units == "relative" else "none"
            # v26.5.20: ``depth.anchor`` forces the anchor mode of the stored map (one map, either anchor, in an A/B)
            forced = str((config.get("depth") or {}).get("anchor") or "")
            if forced:
                if forced not in ANCHORS:
                    msg = f"depth.anchor {forced!r}: per-frame | initial | plane | plane-lidar | none | ''"
                    raise collisions.CollisionError(422, msg)
                anchor = forced
            depth_arr = z["depth"]
            if "kind" in z.files and str(z["kind"]) == "range":  # v26.4.3 student: ray range -> planar z
                depth_arr = collisions.range_to_z(
                    depth_arr, doc["srcW"], doc["srcH"], settings.hfov_deg, settings.lens
                ).astype(depth_arr.dtype)
            depth = {"t": z["t"], "depth": depth_arr, "units": units, "anchor": anchor}
    cid = job.cid if job is not None else collisions.allocate(run_id)
    cdir = collisions.collision_dir(run_id, cid)
    try:
        t0 = time.perf_counter()
        extra: dict[str, Any] = (
            {"window": window} if window is not None else {}
        )  # full-frame runs call exactly as before
        if sens is not None:
            extra["sensors"] = sens
        lid_cfg = dict((config.get("depth") or {}).get("lidar") or {})
        if "lidar" in sim_drop:  # v26.5.15: simulated loss = the lidar mode "off" (no provider)
            lid_cfg["mode"] = "off"
        if depth is not None and window is None and sens is not None and str(lid_cfg.get("mode", "auto")) != "off":
            # v26.5.2: the recording's LiDAR (iPhone Pro), optional: the engine uses it with
            # anchored depth only
            provider = lidar_provider(rec, depth["depth"].shape[-2:], int(lid_cfg.get("holdOut", 0)))
            if phone is not None and phone.lidar is not None:  # v26.7.1: the phone's own LiDAR grid of each frame
                provider = phone.lidar
            if provider is not None:
                extra["lidar"] = provider
        if cutoff is not None and "sensor_cutoff_t" in inspect.signature(collision.run_collision).parameters:
            extra["sensor_cutoff_t"] = cutoff  # v26.6.0: the engine's optional per-frame sensor cutoff (W1's input)
        routes = ego_sources(sens)  # rule 1: the host IMU gives the body signals
        if runner_sw:  # v26.7.0: only a run that sets a switch passes them
            extra["runner"] = runner_sw
        if job is not None:  # only a job reports (a synchronous pass calls exactly as before)
            base_p = 0.1 if motion_pass_ran else 0.0
            extra["progress"] = lambda i, n: job.report(base_p + (0.4 - base_p) * i / max(n, 1))
        from lab import sounds as lab_sounds  # the Lab-wide sound profile (v26.1.16): the tone intervals

        hazards, events = collision.run_collision(
            grids,
            times,
            doc["classNames"],
            config,
            settings,
            motion,
            depth=depth,
            sounds=lab_sounds.profile(),
            worldmap_config=wcfg,
            **extra,
        )
        elapsed = round(time.perf_counter() - t0, 3)
        hazards.setdefault("settings", {})["mount"] = stored["mount"]
        if sim_drop:
            hazards["settings"]["simulate"] = {"drop": sim_drop}
        cdir.mkdir(parents=True, exist_ok=True)
        util._write_json(cdir / "hazards.json", hazards)
        util._write_json(cdir / "events.json", events)
        evs = events.get("events", [])
        cdoc = {
            "id": cid,
            "runId": run_id,
            "createdAt": util._now(),
            "collisionVersion": config["version"],
            "worldmapVersion": None,
            "settings": stored,
            "resolved": {
                **hazards.get("settings", {}),
                "distanceSource": hazards.get("distanceSource"),
                "projection": hazards.get("projection"),
                **({"depthProfile": depth_profile} if depth_profile else {}),
                **({"egoSources": routes} if routes else {}),
                **({"simulate": {"drop": sim_drop}} if sim_drop else {}),
                **(
                    {"lidar": {"mode": str(lid_cfg.get("mode", "auto")), "holdOut": int(lid_cfg.get("holdOut", 0))}}
                    if "lidar" in extra
                    else {}
                ),
            },
            "overrides": overrides,
            "label": "",
            "elapsedSeconds": elapsed,
            "status": "done",
            "progress": 1.0,
            "error": None,
            "counts": {
                "speech": sum(1 for e in evs if e.get("type") == "speech"),
                "beeps": sum(1 for e in evs if e.get("type") == "beeps"),
            },
        }
        if label:
            cdoc["label"] = str(label)[:60]
        if job is not None:  # still running: the map follows; keep the label the row may have got meanwhile
            cdoc.update(status="running", progress=0.4, label=(collisions.read_doc(run_id, cid) or {}).get("label", ""))
        collisions.write_doc(run_id, cid, cdoc)
    except BaseException:
        if job is None:
            import shutil

            shutil.rmtree(cdir, ignore_errors=True)
        raise
    if job is None:
        collisions.register(run_id, cid)
    fields = {"collisionVersion": config["version"]}
    if window is None and doc.get("side") is not None:
        fields["side"] = side  # a full-frame run shows the side its lane offset was last computed for
    runs._update_run(run_id, **fields)
    util._log(f"run {run_id}: collision pass {cid} {elapsed:.2f}s")
    return cdoc
