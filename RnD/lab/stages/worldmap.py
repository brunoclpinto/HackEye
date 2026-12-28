"""The world-map pass (v26.3.0 p5-04): rebuilds worldmap.npz of a collision run (pure numpy, never the GPU queue)."""

from __future__ import annotations

import json
import os
import time
from typing import Any

import numpy as np

from lab.store import runs, util


def mobile_depth_fn(doc: dict[str, Any], hazards: dict[str, Any], times: Any, depth_hw: tuple[int, int]) -> Any:
    """v26.5.4: the depth the live map read, for the offline pass of a mobile rig (iPhone): ``None`` when the run did
    not use LiDAR (``settings.depthMobile.lidar``: a run without LiDAR: the pass is unchanged). On the frames whose
    ``ego.depthScaleSource`` is ``lidar`` and whose LiDAR record was not withheld: the near fusion
    (``engine.depthscale.lidar.blend_weight``: LiDAR up to ``nearM - blendM``, a linear blend to the scaled mono at
    ``nearM``); in raw units, so that the frame's stored ``depthScale`` x the map = metres. The static-object factor
    (``depthMobile.objectFactor``) is not applied: on the 0-907 s run it lowered the map's self-agreement (0.8576 ->
    0.8483) where the fusion raised it (-> 0.8577)."""
    from engine.pipeline import fuse_metres
    from lab import recordings
    from lab.stages import collision as stage_collision

    lcfg = ((hazards.get("settings") or {}).get("depthMobile") or {}).get("lidar") or {}
    if not lcfg:
        return None
    provider = stage_collision.lidar_provider(
        recordings.get_recording(doc["request"]["recording"]), depth_hw, int(lcfg.get("holdOut", 0))
    )
    if provider is None:
        return None
    near, blend = float(lcfg.get("nearM", 5.0)), float(lcfg.get("blendM", 1.0))
    frames = hazards["frames"]

    def fn(i: int, dmap: Any) -> Any:
        if dmap is None:
            return None
        d = np.asarray(dmap)
        ego = frames[i].get("ego") or {}
        ds = ego.get("depthScale")
        if ego.get("depthScaleSource") != "lidar" or not ds:
            return d
        lid = provider(float(times[i]))
        if lid is None:
            return d
        ds = float(ds)
        fused = fuse_metres(d.astype(np.float32) * ds, lid, near, blend) / ds  # metres, then back to raw units
        return fused.astype(d.dtype)

    return fn


def worldmap_pass(run_id: str, cid: str | None = None, job: Any = None) -> dict[str, Any]:
    """(Re)build worldmap.npz of collision run `cid` (default: the latest) from grids.npz, that collision run's
    hazards.json (the horizon, ego block and calibration the pass stored) and depth.npz, with the config overrides
    stored in its collision.json. Pure numpy; never touches the GPU queue or hazards.json / events.json. Raises
    FileNotFoundError when grids.npz or hazards.json is missing."""
    import collision
    import worldmap
    from lab import collisions

    out = runs.run_dir(run_id)
    doc = runs.get_run(run_id)
    cid = collisions.resolve(doc, cid)
    cdir = collisions.collision_dir(run_id, cid)
    for name, base in (("grids.npz", out), ("hazards.json", cdir)):
        if not (base / name).exists():
            raise FileNotFoundError(name)
    cdoc = collisions.read_doc(run_id, cid) or {}
    overrides = collisions.validate_overrides(cdoc.get("overrides"))
    with np.load(out / "grids.npz") as z:
        grids, times = z["grids"], z["t"]
    hazards = json.loads((cdir / "hazards.json").read_text())
    depth = None
    if (out / "depth.npz").exists():
        with np.load(out / "depth.npz") as z:
            depth_arr = z["depth"]
            if "kind" in z.files and str(z["kind"]) == "range":  # v26.4.3 student: ray range -> planar z, as the pass
                hfov = float(hazards["settings"]["hfovDeg"])  # the collision run's resolved field of view
                depth_arr = collisions.range_to_z(
                    depth_arr, doc["srcW"], doc["srcH"], hfov, collisions.lens_of(hazards["settings"])
                ).astype(depth_arr.dtype)
            depth = {"t": z["t"], "depth": depth_arr}
    cfg = collisions.apply_overrides(worldmap.load_config(), overrides, "worldmap")
    ccfg = collisions.apply_overrides(collision.load_config(), overrides, "collision")
    t0 = time.perf_counter()
    hook = None
    if job is not None:  # v26.2.10: 0.4-1.0 of the job's progress; raises when cancelled
        total = len(grids)
        hook = lambda i, wm, obs, cls: job.report(0.4 + 0.6 * (i + 1) / max(total, 1))  # noqa: E731
    keyframes = None  # v26.4.9: a run inferred on keyframes only holds copies between them: the map skips those frames
    if int(doc["request"].get("keyframeEvery", 1)) > 1:
        keyframes = [bool(fr.get("keyframe", True)) for fr in hazards["frames"]]
    extra: dict[str, Any] = {} if keyframes is None else {"keyframes": keyframes}
    if depth is not None:  # v26.5.4: a mobile rig's LiDAR near fusion + object factor, as the live map had them
        fn = mobile_depth_fn(doc, hazards, times, depth["depth"].shape[-2:])
        if fn is not None:
            extra["dmap_fn"] = fn
    arrays = worldmap.build(grids, times, doc["classNames"], hazards, ccfg, cfg, depth, hook=hook, **extra)
    elapsed = round(time.perf_counter() - t0, 3)
    tmp = cdir / "worldmap.tmp.npz"
    np.savez_compressed(tmp, **arrays)
    os.replace(tmp, cdir / "worldmap.npz")
    if cdoc:
        cdoc["worldmapVersion"] = cfg["version"]
        collisions.write_doc(run_id, cid, cdoc)
    util._log(f"run {run_id}: worldmap pass {cid} {elapsed:.2f}s")
    ms = arrays["ms"]
    return {
        "version": cfg["version"],
        "elapsedSeconds": elapsed,
        "frames": int(len(ms)),  # noqa: RUF046
        "msMean": round(float(ms.mean()), 2),
        "msP95": round(float(np.percentile(ms, 95)), 2),
    }
