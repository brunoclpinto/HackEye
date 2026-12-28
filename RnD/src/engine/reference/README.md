# engine/reference -- offline reference of a run (v26.4.0)

Pure numpy / scipy geometry behind the Lab's "Reference" button: undistort, window chaining, metric scale, the gravity-aligned
ground track, the hindsight map and the scores of the Lab's online pose / map / depth against it. Imports only the stdlib, numpy
and `engine.core` (`paths`, for the config). The GPU model is `engine.infer.reference_da3`; the orchestration is
`lab.stages.reference`. Plan: `docs/plans/v26.4.0.md`.

**Fields written:** none.

**Lens (v26.5.2):** `rect_geometry`, `rectify_map_geom` and `grid_to_rect_geom` take an optional `lens` (an `engine.core.lens.Lens` of the SOURCE frame, pixel centres at +0.5; `engine.student.labels.source_plane` / `source_to_rect` / `range_to_z` / `build_range_map` likewise). `lens=None` (the default) is the hfov-only pinhole of `hfov` centred on the source (v26.6.3: the equidistant fisheye path was deleted). A pinhole lens (iPhone `K` of the written frames; the stage scales `resolved.lens` of the run's c1 to `srcW x srcH` and stores it in `settings.lens`) makes the rectification the identity apart from the window: source pixel = `x * fx + cx - 0.5`, the same focal cap keeps the view inside the window, the principal point follows the window centre's ray. A phone's reader gets the telemetry `frame_t` (per-frame times); the gait uses `sensors_for` (host IMU).

## Conventions
Pixel centres on integer coordinates (`cv2.remap`); camera frame x right, y down, z forward; poses are 4x4 camera-to-world;
planes `n . x + d = 0` (unit `n`); kinds 1 surface, 2 object, 3 mover, 255 unknown; ground frame z = up, x = the first forward
direction, y to its left, heading counter-clockwise from +x.

| module | names | purpose |
|---|---|---|
| `rectify.py` | `RectGeom`, `rect_geometry`, `rectify_map_geom`, `grid_to_rect_geom` (+ centred wrappers `rectify_map`, `grid_to_rect`, `rect_focal`) | the rectified view of a run and its pinhole remap tables (`clamp=False` keeps coordinates outside the source for masking); where a coarse grid over the source frame lands in the view. `rect_geometry(src_w, src_h, hfov, window, input_w, input_h, long_fov_deg, out_scale)`: size = input x `outScale` (even; 1280x736 -> 640x368, 736x1280 -> 368x640), focal from `rectLongFovDeg` on the long side capped so the long-side edge midpoints stay inside the analysed window, principal point where the window centre's ray lands (off-axis crop for portrait windows). No constant depends on the source size |
| `plane.py` | `fit_plane_ransac`, `window_scale` | ground plane by RANSAC + least squares; metres per window unit = camera height / median camera-plane distance |
| `chain.py` | `kabsch`, `chain_windows`, `chain_windows_anchored`, `ground_frame`, `to_ground`, `track_2d` | window chaining (rotation = mean of the overlap cameras' relative rotations, translation = mean overlap-centre offset; earliest window wins); gravity anchoring (optional `planes`, `up`, `plane_d`, `max_tilt_deg`): each window's own ground plane is rotated onto `up` about the window's mean camera centre (skipped above `max_tilt_deg`) and shifted so it lies on the global ground, which stops pitch drift lifting the track; gravity-aligned `xy` / heading / height |
| `hindsight.py` | `hindsight_map` | global top-down grid, nearest-range observation of the whole run wins, ties to the higher confidence, movers ignored; streams frames |
| `metrics.py` | `BANDS_M`, `map_band_scores`, `relative_pose_errors`, `depth_band_abs_rel`, `wrap_deg` | the scores; half-open distance bands 0-5 / 5-10 / 10-15 / 15-20 m |
| `snapshot.py` | `ego_grid`, `lab_pose_to_reference`, `ego_to_ground`, `sample_hindsight`, `hindsight_in_snapshot` | the Lab map's ego snapshot geometry (`Observer.fwd` / `.right`, `Fusion.snapshot`) and the pose conversion x_ref = y_lab, y_ref = -x_lab, heading_ref = -heading_lab; proven against the real `Fusion` in `tests/engine/reference/test_snapshot.py` |
| `render.py` | `render_png` | RGB top-down image: surface grey, objects dark red, reference path green, Lab path orange |
| `config.py` | `load_config` | `common/config/reference.json` |
| `gait.py` | `cadence`, `gait_check` | v26.4.1: accelerometer cadence (FFT of detrended \|accel\| per `gait.segmentS`, peak in `bandHz` above `peakRatio` × median) and the step the reference path implies against `stepPerHeight` × user height; `impliedCameraHeightM` = the camera height that makes the step expected. Needs no GPS |

### Notes
- `track_2d` / `to_ground` share `ground_frame`: hindsight points are expressed in the same frame as the track (`xy` relative to
  the first camera, z above the first window's plane).
- `hindsight_map` treats a point as an object when its kind is object or `obj_min_h <= z <= obj_max_h`, as a surface when its
  kind is surface and `|z| <= surf_tol_m`, and skips the rest; it flushes the running best-per-cell table every 16 frames.
- `render_png` crops to the reference path's bounding box plus the margin and widens it only to contain the Lab path.

- **Scoring against the library (v26.4.3):** `lab.stages.reference.score_against_library(run_id, cid=None)` scores any run of a
  recording against that recording's stored reference (`<library>/<rec>/reference/{reference.json, track.npz, depth.npz,
  hindsight.npz}`), CPU only. It shares `_lab_vs_ref`, `_map_scores`, `_depth_scores`, `_class_kinds` with the build, so a run
  scored against its own reference gives the build's numbers. Geometry (`srcW/srcH/hfovDeg`, the work `RectGeom`) comes from the
  stored files, `bands` / `segmentS` / `stepS` from the stored `settings`; the kinds (movers masked out of the depth score) from
  the scored run's own class grids; keyframes outside the run's `[start, end]` are skipped. The depth score compares the run's
  stored map times its `depthScale` to the reference ray range as it is: a z-depth map exactly as the build does, a `kind`
  `range` map (student depth variants) exactly, with no secant applied. `depthRange` (z-depth runs only: the map times the secant of each depth cell's source ray, `engine.student.labels.source_plane`, then compared; a range-kind run repeats `depth`) and `biasMedian` per band (signed median of (est - ref) / ref) are score-only: the build's `reference.json` keeps its keys. Output `reference-score.json` in the run folder; tool
  `tools/reference_score.py`; endpoint `GET /api/runs/{id}/reference/score?cid=`.

- **Checking a reference against the sensors (v26.5.2):** `tools/reference_check.py <recording>` scores a library reference against the recording's LiDAR (planar z of the reference range vs the LiDAR frame at the keyframe time, bands 0-1 / 1-2 / 2-3 / 3-5 / 5-8 m: `medAbsRel`, `biasRel`, `biasM`) and its GPS (good fixes, dop <= 2: path-length ratio, rigid-fit rms, per 60 s segments). `build_reference(..., end_s=)` builds the first part of a longer run (tools only). The library directory must be writable by the Lab user (uid 1000); a root-owned mount directory makes the library copy fail (logged).

### Config keys read
`gravityAnchor` / `maxTiltCorrDeg` switch and limit the chain's gravity anchoring (C2 in the plan).

Passed in by the caller from `reference.json` (see the file; `pointStride` is the one key beyond the plan: the pixel stride of the
points used for the plane fit and the hindsight map, on the half-resolution working grid).

`gait` (v26.4.1): `segmentS` 20, `bandHz` [1.2, 2.6], `peakRatio` 3.0, no `stepPerHeight` since v26.5.12 (the expected step per metre is the body model's `stepRatio` of the run, `resolved.stepRatio`; 0.415 without it; the good-GPS corpus of the one user was 0.44–0.47), `okRatio` [0.75, 1.25] (0.8–1.2 flagged the slow walks Chest-0004/0005).
