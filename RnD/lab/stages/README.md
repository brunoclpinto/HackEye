# lab/stages -- model cache, frame reader, inference job, collision pass, world-map pass

The work one analysis run does: the GPU model cache, the sequential frame reader with the ego-motion track, the inference job
(segmentation, optional depth, grids / masks / motion written to the run folder), and the two passes that follow it, the collision
pass and the world-map pass. May import `lab.store` only (`BOUNDARIES.toml`: `may_import = ["lab.store"]`,
`engine = ["engine.pipeline", "engine.infer", "engine.reference"]`; only `reference.py` uses the engine so far). Flat modules (`models`, `depth`, `segmentation`, `egoflow`,
`letterbox`, `profiles`, `gpu_guard`, `collision`, `worldmap`, `lab.collisions`, `lab.recordings`, `lab.sounds`) stay as they are
(audit 7.8); the model wrappers and `egoflow` are imported lazily by their flat names, as before.

## API

| module | names | legacy |
|---|---|---|
| `models.py` | `_ModelCache` (`get`, `get_depth`, `release`, static `_torch_device`) | `analysis._ModelCache` |
| `frames.py` | `MOTION_W`, `MOTION_H`, `_FrameReader` | `analysis.*` |
| `inference.py` | `_run_job(run_id, cache, ctx)` | `analysis._run_job` |
| `depthcond.py` | `HkmCamera` (`.at(t)` -> fx, fy, height_m, pitch_deg; v26.5.19: the camera inputs of the `hkm` variant in the analysis loop) | none |
| `collision.py` | `_build_worldmap`, `collision_pass` | `analysis.*` |
| `worldmap.py` | `worldmap_pass`, `mobile_depth_fn` (v26.5.4: the LiDAR near fusion of a mobile rig's offline map) | `analysis.worldmap_pass` |
| `birdseye.py` | `birdseye_pass`, `birdseye_phase`, `birdseye_path`, `birdseye_weights_path` | `analysis.birdseye_*` (v26.4.5) |
| `decision.py` | `status`, `retrain`, `weights_path`, `base_path`, `decision_dir` | the decision head's Retrain (v26.4.8, CPU; CONTRACTS 8 `/api/decision`); imports `engine.decision.tuning` and, from the HackEye-Models repo mounted read-only at `HACKEYE_MODELS_REPO` (default `/hackeye-models-repo`), `learned/decision/extract_rows.py` + `learned/tracking/` (without the mount `/api/decision/retrain` answers 503, `status` still works) |
| `reference.py` | `build_reference(run_id, report, model_factory, reader_factory)`, `window_starts`, `reference_dir`, `doc_path`, `ModelLike` (v26.4.0, new) | none |
| `lidar.py` | `lidar_pass(run_id, cid=None, reuse_raw=False)`, `lidar_refresh(run_id, cid)` (v26.5.4: a collision re-run's own score, `collisions/<cid>/lidar_score.json`), `score`, `to_grid`, `lidar_png`, `open_reader` (v26.5.0 W3: run depth vs the recording's `.lidar.bin` -> `lidar_score.json`, run doc `lidar`; no LiDAR = nothing runs; read by `inference._run_job` after the world map, failures only logged) | none |
| `audit.py` | `audit`, `cached_audit`, `classify`, `lidar_stats`, `tally`, `forget`, `cache_path`, `CLASSES` (v26.5.6: the speech / beep labels of `tools/speech_audit.py`, read-only; cache `runs/<id>/audit/<cid>.json`; CONTRACTS 8 `/audit`) | `tools/speech_audit.py` re-exports it |

`analysis` deletes these names and forwards each to its home through `lab/_forward.py`, so
`monkeypatch.setattr(analysis, "collision_pass", spy)` rebinds `lab.stages.collision.collision_pass`.

## Inputs / outputs

- `_run_job(run_id, cache, ctx)` reads `runs/<id>/run.json`, loads the model(s) from `cache`, writes `masks/*.png`, `grids.npz`,
  `depth.npz` (when asked), `motion.npz` and the progress fields of the run doc, then runs the collision pass and the map and
  calls `ctx.finish(status="done", progress=1.0)`. `ctx.check_cancel()` raises `errors._Cancelled` when the run was cancelled. A caller
  that passes no `ctx` (`ctx=None`) gets one built from the `analysis` facade (`_cancel_flags`, `_finish`).
- `collision_pass(run_id, overrides, label, job)` -> the `collision.json` document, or None when `collision` / `worldmap` do not
- v26.5.15 `ego.simulate.drop` (`[]`, any of `lidar` / `gps` / `imu`): `simulate_drop_groups(config)` + `mask_sensors(sens, drop)` (a shallow copy of the `recordings.sensors_for` dict without the gps keys / the gyro, accl, grav, heading, q keys; `lens`, the `imu` host marker, `source`, `frame_K`, `frame_t`, shutter and ISO stay; the cache is never mutated) right after `sensors_for`; `lidar` = `depth.lidar.mode` `off` (no provider). The resolved settings, `hazards.json settings.simulate` and `collision.json resolved.simulate` carry `{"drop": [...]}` (written only when non-empty). A/B harness: `tools/ab/sensor_ab.py`.
  import; writes `hazards.json`, `events.json`, `collision.json` under `collisions/<cid>/`. A `job` reports 0-0.4 of its progress.
- `birdseye_pass(run_id, cid, job)` (v26.4.5) -> `{frames, elapsedSeconds, msMean, weights}`; the refiner of `engine.birdseye.net` (CPU torch) on every
  world-map frame (`engine.birdseye.stack_frames`, causal) -> `collisions/<cid>/birdseye.npz` (CONTRACTS 5.1). `birdseye_phase` is the job phase after the
  world-map pass: a no-op without the weights file, a failure is logged and never raised (a cancel passes).
- `worldmap_pass(run_id, cid, job)` -> `{version, elapsedSeconds, frames, msMean, msP95}`; writes `worldmap.npz` atomically and the
  `worldmapVersion` of the collision doc; a `job` reports 0.4-1.0.
- `_FrameReader(rec, motion_end, frame_times)`: `frame_times` (v26.5.1, the telemetry `frame_t` of a one-file phone recording) maps a time to the frame with the nearest OWN time; `read(t)` -> `(frame time, BGR)` or None, `finish_motion()`, `motion_track()`, `close()`.

- `build_reference(run_id, ...)` (v26.4.0) reads the run's `grids.npz`, c1 `collision.json` / `hazards.json` / `worldmap.npz`, `depth.npz` and the
  recording's frames; writes `reference/{reference.json, track.npz, depth.npz, hindsight.npz, reference.png}` (see `docs/plans/v26.4.0.md`).
  The model (`engine.infer.reference_da3.ReferenceModel`, DA3-BASE, loaded per call and released before the CPU steps) is injectable
  (`model_factory`; the default gets `reference.modelProcessRes`); the rectified view comes from `engine.reference.rect_geometry` (run `inputSpec` x `outScale`, the run's `window`, `rectLongFovDeg`) and `depth.npz` stores its work-grid `f, cx, cy, outW, outH`; the frame reader is injectable too; `report(fraction)` is called per keyframe read / window / hindsight step and may raise `_Cancelled`.

## Config keys / environment read

`YOLO_CONFIG_DIR` is set (when unset) to `<LAB_DIR>/.ultralytics` before the first segmentation model load. The collision and
world-map configs come from `collision.load_config()` / `worldmap.load_config()` plus the run's overrides.

## Invariants

- The passes call `collision.run_collision`, `collision.resolve_settings`, `collision.load_config`, `worldmap.load_config` and
  `worldmap.build` as attributes of the flat modules at call time (tests patch them); `_run_job` reads `collision_pass` and
  `_build_worldmap` as attributes of `lab.stages.collision`, and `_build_worldmap` reads `worldmap_pass` of `lab.stages.worldmap`,
  so a patch through the `analysis` facade is seen.
- `_torch_device` stays a static method looked up on the class (tests patch it).
- The worker (`lab.jobs.worker`) calls `lab.stages.inference._run_job` and builds `lab.stages.models._ModelCache` as module
  attributes at call time.
