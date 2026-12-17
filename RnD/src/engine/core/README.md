# engine/core -- shared types and pure helpers

Shared types, constants and pure numeric helpers that every model may import. `engine.core` imports nothing from other
models (no `engine.<model>`, no legacy flat modules). Core modules import only the stdlib, numpy/scipy and each other,
as `engine.core.<mod>` (never `from engine.core import X`, so no cycle through the package).

Legacy names are re-exports of the **same objects** (`collision.Item is engine.core.types.Item`). The legacy column
below gives the facade name; a leading `_` is the legacy private alias.

## log.py

| name | kind | purpose | legacy |
|---|---|---|---|
| `WARNED` | set[str] | process-wide warn-once memory | `collision._WARNED` |
| `log` | function | stderr line with the `[collision] ` prefix | `collision._log` |
| `warn_once` | function | `log` a message once per process | `collision._warn_once` |

## lens.py  (v26.5.1)

| name | kind | purpose | legacy |
|---|---|---|---|
| `Lens` | frozen dataclass | `fx, fy, cx, cy, w, h, model` (`"pinhole"` / `"equidistant"`), optional radial `distortion` table (stored, unused); the one description of the camera lens | new |
| `Lens.from_hfov` | classmethod | the hfov-only lens of today, bit for bit: equidistant `f = w / hfov_rad`, pinhole `f = (w/2) / tan(hfov/2)`, principal point `(w/2, h/2)` | new |
| `Lens.from_K` / `from_dict` / `to_dict` | classmethods / method | a calibrated lens; `to_dict("K")` is `resolved.lens` | new |
| `Lens.scaled_to(grid_w, grid_h, window, pad)` | method | K through the window, resize (per axis) and letterbox pad | new |
| `Lens.ray(col, row, roll)` / `project(xn, yn, roll)` | methods | pixel position (centres at +0.5) <-> camera ray `(xn, yn, 1)`; exact inverses; nan for equidistant rays past 89 deg | new |
| `Lens.bearing_deg(x)` / `bearing_range_deg()` | methods | horizontal bearing of a column on the principal row (an off-centre principal point shifts it) / the image edges | new |
| `Lens.hfov_deg` / `vfov_deg` | properties | field of view through the principal row / column | new |
| `Lens.range_to_z(range_map)` | method | planar z of a ray-range map spanning the image | new |
| `lens_for(lens, hfov_deg, projection, w, h)` | function | `lens` scaled to the `w` x `h` grid, or the hfov-only lens when None | new |

`Lens.from_hfov` keeps its `hfov_hint` (not part of the identity) so `bearing_deg` / `hfov_deg` return the old closed forms and
the 0-drift gate holds; a lens from K has none. `engine.reference.rectify` and `engine.student.labels` still run on
hfov + equidistant (TODO v26.5.2: the references are rebuilt on iPhone lenses).

| `Lens.pan_fraction(from_deg, to_deg)` | method | (v26.5.3) the image shift (fraction of the width) of a bearing change: `delta / hfov` for an hfov-only lens (bit for bit), `fx (tan b1 - tan b0) / w` for a pinhole K | new |

## cells.py  (v26.5.3)

Grid-cell thresholds as angles. `collision.json` keeps every image-space constant as "cells of the GoPro lens" (`GOPRO_CELL_DEG` = 118 deg / 240 cells = 0.4917 deg at the principal point); `scale_for(lens, cells.mode, mobile)` gives the run's `CellScale` (`lin` = `GOPRO_CELL_DEG / cell_deg(lens)`, `area` = `lin^2`; identity when not on) and `converted_config(config, scale)` returns the config itself (identity) or a deep copy with the keys of `LENGTH_KEYS` (x `lin`) and `AREA_KEYS` (x `lin^2`) converted (integers stay integers). GoPro: never converted, 0 drift. Table of keys: `lab/CONTRACTS.md` 7.3g.

## foe.py  (v26.5.3)

`foe_x(u, v, mask)`: the horizontal focus of expansion of a dense flow field, the point nearest to the lines through each flow vector (weighted least squares, weight = flow magnitude capped at `MAG_CAP`); nan under `MIN_PIXELS` usable pixels or for parallel flow. Pure numpy; `engine.infer.egoflow` feeds it the Farneback flow of the motion pass.

## clock.py

| name | kind | purpose | legacy |
|---|---|---|---|
| `bearing_deg` | function | pixel column -> bearing deg (+ right); rectilinear or fisheye; `lens=` (v26.5.1) = `Lens.bearing_deg` | `collision.bearing_deg` |
| `clock_from_bearing` | function | bearing -> whole clock hour (9..12..3), clamped to +-90 deg | `collision.clock_from_bearing` |
| `clock_quarter` | function | bearing -> quarter-hour index (-12..12) | `collision.clock_quarter` |
| `clock_text` | function | quarter index -> spoken clock ("12", "12:15", "11:45") | `collision.clock_text` |
| `pan_from_bearing` | function | bearing -> stereo pan in [-1, 1] | `collision._pan_from_bearing` |
| `quarter_of_hour` | function | whole clock hour -> quarter index | `collision._quarter_of_hour` |

## geom.py

| name | kind | purpose | legacy |
|---|---|---|---|
| `Box` | dataclass | top-left origin box (`x1, y1, x2, y2`), `w`, `h`, `area` (matches Box.swift) | `collision.Box`, `geometry.Box` |
| `iou` | function | intersection over union of two `Box` (0 if degenerate) | `geometry.iou`, `collision.iou` |
| `focal_px` | function | focal length in grid pixels, `(W/2) / tan(hfov/2)`; a calibrated pinhole `lens=` gives its `fx` (v26.5.1) | `collision.focal_px` |
| `ground_distance_m` | function | pinhole ground distance from the bottom-edge row (None above horizon) | `collision.ground_distance_m` |
| `lateral_m` | function | pinhole sideways offset `((x - 0.5) * W - cx_off) * d / f` (`cx_off` = principal point minus the centre, 0 = centred; v26.5.1) | `collision.lateral_m` |
| `steps_to` | function | `distance / step length` | `collision.steps_to` |
| `round_opt` | function | `round(float(v), nd)`, None passes through | `collision._r` |

## paths.py

| name | kind | purpose | legacy |
|---|---|---|---|
| `find_common_dir` | function | locate `common/`: env `HACKEYE_COMMON_DIR`, else `/common` (container), else the repo's `common/` | `common_paths.find_common_dir` (re-export), `collision.find_common_dir` |

## classes.py

| name | kind | purpose | legacy |
|---|---|---|---|
| `FOUR_CONNECTIVITY` | constant (ndarray) | 4-neighbourhood structuring element | `collision._4_CONNECTIVITY` |
| `ITEM_GROUPS` | constant | `("static", "moving", "feature")` | `collision.ITEM_GROUPS` |
| `NO_DATA` | constant | 255: grid cell outside the analysed window (never a surface or item) | `collision.NO_DATA` |
| `ClassIds` | dataclass | config class names resolved to this model's ids: surface groups, `inside`, item groups, name list, people / fast / thin / landmark sets | `collision.ClassIds` |
| `resolve_class_ids` | function | config + class-name list -> `ClassIds`; unknown names warn once and are skipped | `collision.resolve_class_ids` |

## settings.py

| name | kind | purpose | legacy |
|---|---|---|---|
| `HORIZON_HOLD_S` | constant (3.0) | keep the last good horizon this long when the estimate fails (not in the contract) | `collision.HORIZON_HOLD_S` |
| `WARMUP_S` | constant (1.5) | horizon is the mean of raw estimates until settled | `collision.WARMUP_S` |
| `MIN_TRACK_AGE_S` | constant (0.5) | a track must live this long before it may speak or beep | `collision.MIN_TRACK_AGE_S` |
| `AUTO_FISHEYE_HFOV_DEG` | constant (100.0) | `projection: auto` picks fisheye from this HFOV up | `collision.AUTO_FISHEYE_HFOV_DEG` |
| `DISTANCE_SOURCES` | constant | `("ground", "depth")` | `collision.DISTANCE_SOURCES` |
| `OBJECT_DISTANCES` | constant | `("depth", "ground-contact", "ground+depth")` | `collision.OBJECT_DISTANCES` |
| `SIDE_SIGN` | constant | `left -> -1`, `center -> 0`, `right -> +1` | `collision.SIDE_SIGN` |
| `CollisionSettings` | dataclass | resolved camera, body and distance settings (field order pinned); `lens` (v26.5.1) = a calibrated `Lens` or None (= the hfov-only lens) | `collision.CollisionSettings` |
| `resolve_projection` | function | `rectilinear` / `fisheye` pass through; None or auto -> fisheye from HFOV 100 deg | `collision.resolve_projection` |
| `resolve_settings` | function | config + explicit values -> `CollisionSettings` (mount preset, or body mode when `camera_location` / `user_height_m` is given) | `collision.resolve_settings` |

## config.py

| name | kind | purpose | legacy |
|---|---|---|---|
| `load_config` | function | read `common/config/collision.json` (or the given path) | `collision.load_config` (plain attribute, see Invariants) |
| `OverrideError` | exception | malformed override or unknown key; the message is shown to the user | none (lab/ uses it through `engine.core.config`) |
| `value_kind` | function | JSON type name of a value: bool, number, string, list, object, null | none |
| `validate_overrides` | function | shape check of `{"collision": {...}, "worldmap": {...}}`; drops empty groups | none |
| `PENDING_KEYS` | constant (dict) | keys the Lab may send before the backend creates them, with their allowed values (v26.2.11) | none |
| `is_pending` | function | value is one of the allowed values of a pending key (type-exact) | none |
| `apply_overrides` | function | deep copy of a config with dotted-key overrides applied; each key must exist and keep its JSON type | none |
| `check_overrides` | function | apply to both configs to reject bad overrides before any work starts | none |

## pose.py

| name | kind | purpose | legacy |
|---|---|---|---|
| `PoseLike` | Protocol | read-only view of a dead-reckoned pose (`x, y, theta, speed, speed_t, hold_s`) | none |
| `DeadReckoner` | class | pose `(x, y, heading)` with a latched walking speed (held `hold_s`); `advance()` integrates, or takes a corrected pose | none |

`DeadReckoner` is composed by `engine.memory.world.WorldMemory` (v26.3.0 p2-12); `tests/engine/core/test_pose.py` pins it. Wiring is planned with
the p2 memory / Phase 3 worldmap work.

## distfuse.py

| name | kind | purpose | legacy |
|---|---|---|---|
| `MODES` | constant | `("depth", "ground-contact", "ground+depth")` | `groundfuse.MODES` |
| `SRC_DEPTH`, `SRC_GROUND`, `SRC_FUSED` | constants (0, 1, 2) | source codes of a distance | `groundfuse.SRC_*` |
| `SRC_NAMES` | constant | `("depth", "ground", "fused")` | `groundfuse.SRC_NAMES` |
| `settings` | function | the `distance.groundDepth` block with defaults (not re-exported at package level, see Invariants) | `groundfuse.settings` |
| `resolved_mode` | function | effective object-distance mode (use_horizon off -> `depth`) | `groundfuse.resolved_mode` |
| `prior_interp` | function | interpolate the prior range-correction curve | `groundfuse._prior_interp` |
| `rho_at` | function | range-correction factor at depth d (nearest fitted point; prior-extrapolated or held beyond) | `groundfuse.rho_at` |
| `correct_depth` | function | `depth / rho(depth)`, capped at `maxCorrectedM`; returns (depth, rho) | `groundfuse.correct_depth` |
| `resolve` | function | per-base distance and source code: depth, ground-contact, or ground+depth fusion with the sanity gate | `groundfuse.resolve` |

## groundgeom.py

| name | kind | purpose | legacy |
|---|---|---|---|
| `Geometry` | class | lens and camera: grid size, `lens` (`Lens`; the old `(gh, gw, hfov, projection, cam_h)` signature builds the hfov-only one, `Geometry.from_lens` takes one), camera height, roll | `groundfuse.Geometry` |
| `pitch` | function | camera pitch (rad) implied by the horizon row | `groundfuse._pitch` |
| `ray_dir` | function | normalised camera ray (x right, y down, z forward) of a grid position; nan for fisheye rays behind | `groundfuse.ray_dir` |
| `ground_z` | function | z-depth of the floor point seen at a grid position for a flat floor | `groundfuse.ground_z` |
| `ground_point` | function | floor point (forward, right) m in the camera's level frame | `groundfuse.ground_point` |
| `ground_pixel` | function | exact inverse of `ground_point`: floor point -> grid position | `groundfuse.ground_pixel` |
| `lateral_at` | function | right offset (m) of a pixel's ray at a forward distance | `groundfuse.lateral_at` |
| `ground_m` | function | ground ray in depth metres (`ref * ground_z`), optional 1-sigma | `groundfuse.ground_m` |
| `FrameGeo` | dataclass | everything derived from the horizon, shared by one frame's items (field order pinned; `cam` = the grid's `Lens`, v26.5.1) | `collision._FrameGeo` |
| `frame_geometry` | function | build `FrameGeo`: danger lane, dilated walking region, floor mask, lens geometry for fisheye | `collision._frame_geometry` |
| `walking_axis_offset_m` | function | lateral offset (m) of the walking axis from settings; the one place the lane direction is decided | `collision._walking_axis_offset_m` |
| `ground_dist` | function | forward distance (m) of a bottom-edge pixel; None at or above the horizon | `collision._ground_dist` |
| `lateral_of` | function | camera-axis lateral (m) of a pixel at a forward distance | `collision._lateral_of` |
| `bottom_point` | function | lowest selected pixel; on that row the column nearest the centre | `collision._bottom_point` |
| `ego_frame` | function | world (x, y) -> (forward, right) m of a pose `(x, y, heading deg)` | `collision._ego_frame` |

## types.py

| name | kind | purpose | legacy |
|---|---|---|---|
| `LANE_PART_ID_BASE` | constant (1_000_000) | first track id of lane parts of walls and buildings | `collision.LANE_PART_ID_BASE` |
| `POINT_ASPECT` | constant (3.0) | bbox height / width of a pole-like item | `collision.POINT_ASPECT` |
| `FIELD_WRITERS` | dict[str, tuple[str, ...]] | `"Item.<field>"` / `"Track.<field>"` -> models allowed to write it, owner first (checked by `tests/test_field_ownership_v2.py`) | none |
| `Region` | dataclass | walking region: `group`, `label`, `mask`, per-row `left` / `right` edges | `collision.Region` |
| `Item` | dataclass | one connected component of an item class in one frame (field order pinned; `__post_init__` fills clock fields) | `collision._Item` |
| `Track` | dataclass | an item followed across frames (field order pinned) | `collision._Track` |
| `ObjectMemory` | Protocol | what speech needs of the world memory: `active`, `entries`, `add`, `mark_said`, `said_at` (implemented by `engine.memory.world.WorldMemory`) | none |
| `trusted_track` | function | world-track lookup, returns the entry only if trusted | `collision._trusted_track` |

## Config keys read

Only the functions below read config. Paths are relative to the config dict passed in.

- `classes.py` (`resolve_class_ids`): `surfaces.groups.<g>.classes`, `surfaces.inside` (required);
  `classes.<static|moving|feature>`, `classes.people|fast|thin|landmark` (optional).
- `settings.py` (`resolve_settings`): `defaultMount`, `mountPresets.<m>.{cameraHeightM, horizon, depthLevelPrior?}`,
  `defaultHfovDeg`, `body.{defaultCameraLocation?, defaultUserHeightM, defaultSex?, defaultStepSize?,
  sex.<male|female|unset>.{stepRatio, heightRatio.<loc>, heightRatioMobile.<loc>? (v26.5.5)}, stepSize.<short|medium|long>.factor,
  cameraLocations.<loc>.{heightOffsetM?, horizon, sideOffsetM?}}` (v26.5.12: camera height = `sex[s].heightRatio[loc]` x height + offset,
  step prior = `sex[s].stepRatio` x `stepSize[z].factor` x height, `step_ratio(config, sex, step_size)`; sources in `docs/research/body-ratios.md`), `distance.objectDistance`,
  `distance.useHorizon`.
- `distfuse.py`: `settings(dist_cfg)` reads `groundDepth` (defaults in the function); `prior_interp`, `rho_at`,
  `correct_depth`, `resolve` read `priorCurve`, `extrapolate`, `rhoMin`, `maxCorrectedM`, `minRowsBelowHorizon`,
  `fuseMaxM`, `depthRelErr`, `sanityFactor` (`fuse`, `gate` optional, default true).
- `config.py`: `load_config` reads `common/config/collision.json` unless given a path; the override functions take the
  groups `collision` and `worldmap`.
- `paths.py`: env `HACKEYE_COMMON_DIR`. The other modules read no config.

## Invariants

- **Same objects.** Legacy facades re-export the core objects; they never copy them. Tests monkeypatch `collision.X`, so
  code that stays in `collision` calls these names unqualified.
- **Field order pinned.** The field order of `Item`, `Track` and `Region` (`tests/engine/core/test_types.py`),
  `FrameGeo` (`test_groundgeom.py`) and `CollisionSettings` (`test_settings.py`) is asserted via `dataclasses.fields()`.
  Legacy tests also build `collision._Item` / `_Track` positionally and with `__new__` (`src/engine/README.md`). Do not
  reorder, rename or insert fields.
- **`collision.load_config` stays a plain module attribute** (`src/collision.py`, re-exported from `engine.core.config`).
  `tests/conftest.py` replaces it in `pytest_configure` and reads the caller's module name. A call through another name
  bypasses the patch and changes pinned outputs. `worldmap.load_config` is a separate loader (`src/worldmap.py`), also
  patched by conftest.
- **Package re-export.** `engine/core/__init__.py` re-exports every public name from the modules' `__all__`, except
  `log` and `settings`. Both would shadow the submodules `engine.core.log` / `engine.core.settings` as package attributes
  (`mod.log` would become the function). Import them from the submodule. No name is exported by two core modules.
- **Import side effect.** Importing any `engine.core.*` module runs the package `__init__`, which imports `classes`
  (numpy) and `groundgeom` (scipy). Core therefore always loads numpy and scipy.
- **No cycles.** Internal edges: `classes -> log`, `settings -> log`, `config -> paths`, `groundgeom -> geom, lens` (and
  `settings` under TYPE_CHECKING), `settings -> lens` (TYPE_CHECKING), `types -> clock` (and `geom` under TYPE_CHECKING).
  `log`, `clock` (`lens` under TYPE_CHECKING), `geom` (same), `lens`, `paths`, `pose`, `distfuse` import no core module at run time.


**v26.5.5:** `CollisionSettings.camera_height_mobile_m` (last field) = `heightRatioMobile x userHeight + heightOffsetM` of the body location (None without the key, without body mode, or when `cameraHeightM` was typed). `mobile_height_prior(settings, mobile, lidar_active)` (called once in `engine.pipeline.stages.setup`) returns the settings with `camera_height_m` replaced by it for a mobile rig WITHOUT LiDAR; GoPro, LiDAR runs (the LiDAR measures the height) and typed heights get the same object back. Only `chest` has the key (0.79 = the LiDAR height 1.41 m / 1.78 m on Chest-left-iphone-0014).
