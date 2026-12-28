# engine/depthscale -- metric scale of the relative depth

Puts a depth map on a metric scale and turns it into item distances. `anchors.py` finds the per-frame (or one-shot)
scale of a relative / metric depth map from the ground under our feet; `scale.py` holds the gait-calibrated absolute
level of the anchored depth, the per-item depth and the ground+depth distance of an item. Imports only `engine.core`
(`types`, `groundgeom`, `distfuse`), numpy and the stdlib.

> **v26.6.4:** every run is a phone's, so the `"mobile"` mode strings of the config are plain `true` (the frozen device config keeps the strings; they read as on) and the non-phone branches are gone; the "mobile rigs only" wording below is the history of when each rule shipped.

Legacy facade (same objects): `collision._DepthAnchor`, `_InitialAnchor`, `_ground_anchor`, `_PlaneFit`, `_plane_fit`,
`_PlaneAnchor`, `_DepthScale`, `_item_depth_m`, `_ground_depth_distance`.

**Fields written** (`engine.core.types.FIELD_WRITERS`): owns `Item.depth_m`, `Item.depth_on`, `Item.depth_raw`, `Item.from_depth`, `Item.dist_source`, `Item.raw_depth_m`, `Item.ground_m`.

## anchors.py

| name | kind | purpose |
|---|---|---|
| `DepthAnchor` | class | per-frame scale, log-space EMA (`anchorEmaSeconds`), held `anchorHoldSeconds`; `update(t, dt, raw, cells)`, `value` |
| `InitialAnchor` | class | one-shot anchor: running median of valid ratios, frozen after `initialAnchorS` (1.65 s, v26.6.11); `reset()`, `update`, `value` |
| `ground_anchor` | function | `(median of flat-ground z-distance / relative depth, cell count)` over walking-region cells |
| `PlaneFit` | dataclass | `height_units, pitch_deg, inliers, fraction` (field order pinned; tests build it positionally) |
| `plane_fit` | function | ground plane through the walking-region cells (RANSAC + least squares); None = invalid frame |
| `PlaneAnchor` | class | one-shot plane anchor: scale = camera height / fitted height; `update(fit, dt=0)`, `value`, `pitch_deg`, `height_units`; `set_track(cfg)` (v26.5.4) keeps tracking the plane after the freeze |

## scale.py

| name | kind | purpose |
|---|---|---|
| `DepthScale` | class | level `c` of the anchored depth: witness samples (`sample`), windowed median, log-space blend, slew limit (`update`), `value`, `holding` |
| `item_depth_m` | function | median metric depth under the lowest rows of an item; None without a valid pixel |
| `ground_depth_distance` | function | item distance from its scaled depth and the ground ray of its base (`distfuse.resolve`); sets `raw_depth_m`, `ground_m`, `dist_source` |
| `GroundCheck` | class | v26.5.9 (`distance.groundCheck`, mobile rigs): ground-contact cross-check of a depth distance beyond the LiDAR's reach; `apply(it, grid, y, horizon, ground_m)` returns the replacement distance or None, sets `raw_depth_m` / `ground_m` / `dist_source` "ground" |

### Plane tracking (v26.5.4; `distance.planeTrack`; mobile rig + plane depth + NO LiDAR only)

The frozen plane scale (median of the first 6 valid fits, 0.52 on the iPhone walk) cannot follow the mono depth's level, which the LiDAR shows swinging 0.40-0.58 over the walk (ground-implied). With `set_track` the anchor keeps a log-EMA `h` (`emaSeconds` 8) of the valid fits' camera height in depth units (fits below `minFraction` inlier share skipped) and `value` becomes

`scale = gain * (H / h) * (hRefUnits / h) ** (gamma - 1)`   (`H` = the camera height setting; the start-up median still decides when a value exists)

Equivalent: `scale = gain * hRef^(gamma-1) * H / h^gamma`. The ground-implied LiDAR scale moves with the plane fit height to about the power `gamma` 3.5 (log-log fit on 0-450 s: 3.58; the gain 1.069 = the ground-implied scale over the plane scale at `hRefUnits` 2.46, `H` 1.28; v26.5.5: `H` is now the mobile height prior 1.406 m and the gain is 0.96, see below). `stages.py` calls `set_track` in `setup` only when the rig is mobile, the depth is plane-anchored and there is no LiDAR (`s.lidar is None`), so LiDAR-on iPhone runs are unchanged. `path change` + `recalibrateOnPathChange` still reset it. Instance attributes are untouched when tracking is off (`track`, `h_track` are class defaults).

### No-LiDAR distance curve (v26.5.16 A1; `nolidar.py`; `depth.mobile.noLidar.curve`)

`parse_curve(raw)` -> sorted knots `[(d, factor), ...]` (None = off, the shipped default `[]`); `curve_factor(curve, d)` = the piecewise-linear factor at the uncorrected distance `d`, clamped at the ends. `stages.setup` builds `s.nl_curve` only for a mobile rig WITHOUT LiDAR with depth maps; `stages.depthscale` multiplies the item's depth distance (after the ground check, before the lateral is rescaled; lane parts skip) by it. Fitted by `tools/ab/fit_nolidar_curve.py`; the verdict of the LORO fit is in `docs/plans/v26.5.16-W1-results.md` (A1 did not pass the ship rule, so the key ships empty).

### Ground-contact cross-check (v26.5.9; `distance.groundCheck`; mobile rig + depth distances only)

The LiDAR anchors the mono depth up to 5 m; beyond it the scaled mono reads up to 1.5-1.9 times long (a person at ~9 m read 16 m, 12.6 m after the object factor). For a person / rider / vehicle (`classes`) that stands on a surface (not clipped, the pixel below its lowest pixel is a worldmap surface class, `minRowsBelowHorizon` rows below the horizon, scaled by the cell conversion), whose depth distance is beyond `fromM` (5 m: what the LiDAR measured is never touched) and whose ground contact (the v26.5.7 tilted geometry: gravity horizon, LiDAR camera height; the track-smoothed contact row; `maxGroundM` 40) differs from it by more than `maxRatio` (1.25) in either direction, the distance is the ground contact (`mode` "replace"; "blend" = geometric mean). The item carries `distanceSource` "ground", `rawDepthM`, `groundM`. `stages.depthscale` calls it right after the depth distance is set (features skip, lane parts skip); `depthM` stays the raw depth. GoPro runs never build it (`s.gcheck` None).

## Inputs / outputs

- Anchors take the walking `Region`, the depth map `dmap` (z-depth, any float dtype), the horizon row, grid size and
  focal length; they output a scale (or `PlaneFit`) and a cell count.
- `DepthScale.sample` takes the ego speed and `[(bearing deg, closing rate of the anchored depth)]`.
- `ground_depth_distance` mutates the `Item` (`raw_depth_m`, `ground_m`, `dist_source`) and returns the distance.

## Config keys read

- `distance.*` (`dist_cfg`): `anchorMinCells`, `anchorEmaSeconds`, `anchorHoldSeconds`, `initialAnchorS`,
  `initialAnchorMinS`, `planeRansacTol`, `planeRansacTrials`, `planeMinInlierFraction`, `planeMaxNormalDeg`,
  `depthLevelMinSamples`, `depthLevelRange`, `depthWitnessMaxBearingDeg`, `depthWitnessMinEgoSpeed`.
- `ego.*` (`ego_cfg`): `calibrationWindowSeconds`, `calibrationMinSamples`, `calibrationEmaMinSeconds`,
  `calibrationEmaSeconds`, `scaleMaxChangePerSecond`.
- `distance.planeTrack` (v26.5.4): `enabled`, `emaSeconds`, `gamma`, `hRefUnits`, `gain`, `minFraction`.
- `distance.groundCheck` (v26.5.9, `GroundCheck`): `enabled`, `classes`, `fromM`, `minRowsBelowHorizon` (a cell-scaled length key), `maxRatio`, `maxGroundM`, `mode`.
- `distance.groundDepth` (`cfg` of `ground_depth_distance`): `minRowsBelowHorizon` (the rest is read by
  `engine.core.distfuse.resolve`).

## Invariants

- `plane_fit` creates `np.random.RandomState(12345)` on every call: deterministic, never shared or reseeded.
- `PlaneFit` field order is pinned (`height_units, pitch_deg, inliers, fraction`).
- Instance attribute order of the four classes is pinned by `tests/engine/depthscale/test_depthscale.py`.
- The package re-exports every public name; no name equals a submodule name (`anchors`, `scale`).
- `collision.py` keeps calling the old private names unqualified (tests monkeypatch them).

## Changelog (quoted from the `collision.py` module docstring)

Only these docstring lines touch this model (the docstring itself is unchanged):

- v26.1.6: "**Gait-calibrated scale k.** The pinhole metres assume a camera height and field of view that are only
  roughly right (real footage: 2-4x too small). Walking gives a ruler: the median cadence times a prior step length
  (0.70 m) is the ego speed in real metres, the median of the witness-based raw ego speed is the same speed in model
  metres, and their ratio is k. All distances/laterals/areas are multiplied by k [...]; the raw closing speeds used for
  it stay uncalibrated, so there is no feedback loop. k is held while the user stands still and is 1 until the first
  estimate."
- "**Ego speed** is held when the cadence drops out (no witness guess), the cadence refine cannot leave its band,
  depth closing rates are put on the gait's scale [...]"

## Contract rules moved from `lab/CONTRACTS.md` (v26.3.0 Phase 7)

The rules below used to be sections of the Lab contract. Section references (`§n`) point to `lab/CONTRACTS.md`; `§7.x`, `§8.1` and `§9.x` live in the README that the index of `lab/CONTRACTS.md` names. Text is verbatim apart from file paths; legacy names (`collision._X`, `src/x.py`) are facades of the engine names.

### 7.3a Distance source  (`distanceSource`; experiment)

- **Bearings** (clock, pan) use the resolved `projection`; lane, lateral and ground distance stay the pinhole model.
- **Side offset:** an item's lateral relative to the body = camera lateral + `lateralOffsetM` (right-mounted +). The body lateral drives the lane mask, the drawn lane, lane hits, world memory and `lateralM`; bearings, clock and pan stay camera-based (the effect is under a quarter beyond ~1.3 m). The lane's offset is decided in one place (`_walking_axis_offset_m`), so that eye and head mounts — whose camera turns with the head — can later switch to a body (IMU) heading.
- **Anchor mode** (`lab.store.constants.DEPTH_ANCHOR` per variant, stored as `anchor` in `depth.npz`; precedence npz > variant > units default — `per-frame` for relative, `none` for metric):
  - `per-frame`: the ground anchor below, re-measured every frame.
  - v26.5.1: `plane_fit(..., lens=None)` takes the grid's calibrated `Lens` (principal point, `fx` / `fy`) when the run has one (iPhone K); without it the old hfov maths, bit for bit.
  - `plane` (`_PlaneAnchor`; `plane-lidar` = this with a LiDAR read, else none: the `hkm` default since v26.5.21; the former DA2 default): per frame, the walking-region cells (below the anchor horizon + `motionMinRowsBelowHorizon`) are back-projected with the depth z and the pixel ray. Rays are the pinhole's (`distance.depthRayModel` was deleted in v26.6.3 with the fisheye). The real lens still drives bearings, clock and pan., and a plane `Y/Z = c/Z + a·X/Z + b` is fitted (deterministic RANSAC start, then least squares with 2.5× MAD rejection; valid: ≥ `anchorMinCells` inliers, inlier fraction ≥ 0.6, normal within 35° of down, plane below the camera). Camera height in depth units `h_d = c/√(1+a²+b²)`, pitch `asin(−b/√(1+a²+b²))` (+ = looking down). Scale `s = cameraHeightM / h_d`: running median from 3 valid frames, frozen at 6 (`recalibrateOnPathChange` resets). **No gait level** (`levelModeByAnchor.plane = none`); the gait estimator runs as a check only (`depthGaitCheck`: ≈ 1 when camera height and walking agree).
  - `initial` (`_InitialAnchor`, older DA2 runs' stored mode): the same per-frame ground ratio is collected over the first valid frames; usable as the running median from `distance.initialAnchorMinFrames` (3) valid frames, **frozen** at `distance.initialAnchorFrames` (6). Before 3 valid frames depth is unusable (ground fallback). `distance.recalibrateOnPathChange` (default false) restarts the collection after a path change.
  - `none`: metric metres as given (UniDepth, old Metric Large runs): `c × a = 1`.
- **Depth → metres** = `c × a × z` (single-image relative depth is right *within* a frame up to one scale — ~4 % vs Metric Large on 4929 — but that scale drifts frame to frame, median 7 %, p90 ~20 % per 1.7 s, so it is re-anchored every frame):
  - **Per-frame ground anchor `a_t`** (class `_DepthAnchor`): over walking-region cells ≥ `motionMinRowsBelowHorizon` rows below the anchor horizon, `a_t = median(g / rel)`, with `g = H·f / (row − horizon·gh)` the flat-ground z-distance at the **uncalibrated** camera height; needs ≥ `distance.anchorMinCells` (150) cells; log-EMA `distance.anchorEmaSeconds` (0.4 s ≈ 2–3 frames); held `anchorHoldSeconds` (2 s) when a frame has none, then depth is unusable (`depthM` null, depth mode falls back to ground). **Anchor horizon** `distance.anchorHorizon`: `"fixed"` (default: the mount preset's horizon row, no estimation jitter; it is only wrong while turning/pitching, which is accepted), `"estimated"` (the frame's smoothed horizon) or a row fraction.
  - **Level `c`** (class `_DepthScale`, dimensionless, gait-calibrated): depth witnesses are the pole-like static items of the ground speed witnesses (bbox height ≥ 3× width, not clipped, not along the path) within ±`distance.depthWitnessMaxBearingDeg` (40°). A static object's **z-depth** falls at exactly our speed `v = cadence × step length` (v ≥ 0.5 m/s) whatever its bearing, so each frame's sample is the median of `v / r`, `r` = the negative slope of the witness's *anchored* depth history (same ≥ 3 points / ≥ `motionMinSeconds` / latest-point rule). Estimator as `_Scale` (median over `calibrationWindowSeconds`, ≥ `distance.depthLevelMinSamples` (30), first estimate at once, log-EMA, slew ≤ `scaleMaxChangePerSecond`), clamped to `distance.depthLevelRange` [0.3, 5]. Before its first estimate `c` = the applied ground scale `k`, so depth is usable from the start.
  - Track depth histories hold anchored depth; `c` is applied at use (no feedback through `c`). Metric depth (older runs) uses `c × a_t = 1`. The ground scale and its witnesses never see depth.
  - ego: `depthAnchor` (`a`, the frozen one in `initial`/`plane` mode, or null), `depthAnchorMode`, `depthPitchDeg`, `depthCameraHeightUnits`, `depthGaitCheck` (plane mode; null otherwise), `depthLevel` / `depthLevelSource` (`prior | ground | gait | frozen`; the `initial` anchor freezes `c` at its first estimate, `distance.depthLevelPrior` default `ground`, no camera prior), `depthScale` (`c × a`, metres per depth unit, or null), `depthScaleSource` ∈ `gait | ground | prior | plane | metric | none`.
- With depth, each item gets `depthM` = `s ×` median depth over its component pixels in the lowest `distance.depthLowestRowsFrac` (0.25) of its rows, mapped onto the 120×68 grid (null if none). It is reported in every mode.
- `ground`: §7.3 unchanged; output equals no-depth output apart from `depthM`.
- `depth` (**Lab default**): distance = `depthM` (metres via `s`: the ground scale `k` is **not** applied); lateral = the ground lateral × depth/ground; steps = depth / step length. Items without `depthM` fall back to ground.
- Tracking and the ground gate still match on ground distances; depth is substituted after matching. There is no mixing: every item takes its distance from the selected source (ground, or depth with a ground fallback when it has no depth pixels). When an item's distance came from depth, its closing speed is the negative slope of the track's own depth history (same ≥ 3 points / ≥ `motionMinSeconds` / latest-point rule). The raw closing speeds that feed the gait calibration stay ground-based.

## LiDAR near truth and the mobile near correction (v26.5.2; `engine/depthscale/lidar.py`)

LiDAR is optional (v26.5.0 rule 2): the Lab hands `run_collision(..., lidar=provider)` a callable `t -> (Dh, Dw) float32 | None` (metres, planar z, resampled onto the depth grid by the spec's alignment rule, NaN = no measurement, None = no LiDAR frame within 70 ms). The engine never reads files. It is used only on a mobile rig (`s.mobile`, host IMU) with anchored depth (`plane` / `initial` / `per-frame`), never without a host IMU (0 drift), and `depth.lidar.mode` `off` ignores it. `auto` and `on` are the same today.

- **Scale anchor.** Per keyframe: `scale = median(LiDAR / mono)` over the pixels with LiDAR in `[minM, maxM]` (0.5-5 m), finite positive mono, and a class the world map calls surface or object (static ground and static objects; movers, sky and void are out). Needs `minPixels` (300) such pixels, else the last scale is held for `holdSeconds` (3 s) and then dropped (the plane / gait scale takes over again). Smoothed in log space with `emaSeconds` (0.5 s). With a scale, `ego.depthScale` = scale (`depthLevel` 1, `depthLevelSource` / `depthScaleSource` `"lidar"`); without, the existing source (`plane` / `gait` / ...). Items, ground range correction and the live map all multiply the mono map by it.
- **Near fusion.** The depth map the items, the ground corrector and the live world map read is the mono map with LiDAR blended in, in raw units (`scale x map` = metres): weight `w = clip((nearM - LiDAR) / blendM, 0, 1)` per pixel (1 up to 4 m, linear to 0 at 5 m, `nearM` 5, `blendM` 1), `used = w * LiDAR + (1 - w) * scale * mono`, mono where there is no LiDAR. No step at the hand-over (`fuse_metres`).
- **Camera height and tilt.** Per keyframe the LiDAR points of the walking region (0.3-8 m) get a ground plane (100 deterministic 3-point RANSAC hypotheses, inliers within 4 cm, 3 SVD refinements; valid at >= 50 % inliers and a normal within 35 deg of the camera's down axis). Height = distance of the camera from the plane; pitch = `atan2(n_z, -n_y)` of the up normal (+ = looking up, the gravity pitch's sign). `ego.lidarHeightM`, `ego.lidarPitchDeg` (this frame's fit or null), `ego.cameraHeightM` = the median over `height.windowSeconds` (10 s, at least `minFits` 5 fits) with `ego.cameraHeightSource` `"lidar"`, else the setting (`"setting"`). `groundVisibleFromM` uses it for a LiDAR run.
- **Hold-out.** `depth.lidar.holdOut` n > 0 (Lab provider): every n-th LiDAR record (index % n == 0) is withheld from the pass (no anchor, no fusion). The LiDAR score reports those frames separately (`used.heldOut`).
- **No-LiDAR object factor (v26.5.6).** `depth.mobile.objectFactorNoLidar` (0.75 in the shipped config since v26.5.16, the same value as `objectFactor`; before, absent and falling back to it) replaces `objectFactor` when the mobile rig has no LiDAR in the pass (`stages.setup`: `s.lidar is None`); LiDAR runs never read it. The LiDAR-off band score prefers 0.65 (1-2 m bias +14/+18% at 0.75 -> +8/+6%), but the speech audit with LiDAR off gets worse as the factor drops (beeps wrong 23 / 32 / 47 at 0.75 / 0.70 / 0.65 and real events lost), so it is not lowered. Binned by the mono distance (not the LiDAR distance) the object LiDAR/mono ratio is flat 0.65-0.83 over 1.25-8 m: the 1-2 m excess is regression to the mean of the LiDAR-conditioned band plus a near-flat object ratio; a ground-contact depth (the scaled mono of the ground just under the object) is 30-40% too far at 1-2 m because the ground is not visible below ~2.4 m, and only helps from 2 m (not shipped).
- **Static-object factor (mobile rig, any LiDAR state).** `depth.mobile.objectFactor` (0.75; 1 = off) multiplies the mono map (raw units) of the pixels whose class the world map calls an object (static objects: walls, poles, parked cars; surfaces and movers are untouched) before the LiDAR scale is measured and before the fusion, for a mobile rig with `plane` anchored depth (`object_correct`). Why: DA2 metric, scaled on the ground plane, reads the ground right (LiDAR / scaled-mono ratio 1.0-1.05) but static objects 1.3-1.5 times too far (ratio 0.6-0.8 on 0014, both halves of the walk), which is most of O41's +0.8 m at 1-2 m. Fitted on 0-450 s, verified on 450-907 s (plan `v26.5.2.md`). `hazards.json settings.depthMobile` = `{objectFactor, lidar: {nearM, blendM, holdOut}}` (only when active).
- **Item depth prefers LiDAR pixels (v26.5.5).** `depth.lidar.itemMaxM` 5.5 (0 = off), `itemMinCells` 3, `itemMinShare` 0.25, `itemThinCols` 8, `itemThinPercentile` 5. `LidarDepth.prefer_raw(lid)` = `lid / scale` (raw units) where the LiDAR measured within `itemMaxM`, else NaN (stored as `LidarDepth.pref` each frame by `_lidar_depth`). `item_depth_m(it, dmap, gh, gw, lowest_frac, prefer, prefer_min)` takes, for a STATIC item of a frame with a LiDAR scale, the median of the LiDAR pixels under the lowest rows of its mask when there are >= `itemMinCells` of them and they are >= `itemMinShare` of those pixels (a mask <= `itemThinCols` depth columns wide: the `itemThinPercentile`-th percentile = its near edge, camera / LiDAR parallax puts 2-3 background columns into a pole's mask); otherwise the fused median as before. Why: the fusion blends the LiDAR out between 4 and 5 m (the mono x object factor decides there: image / LiDAR median 0.91, |err| > 1 m on 16% of the items) and a thin item's LiDAR pixels are a minority of its mask. Movers and GoPro: unchanged (`prefer` None). Contract: CONTRACTS 7.3i.
- Ego keys only exist on a LiDAR run (`lidarPixels`, `lidarHeightM`, `lidarPitchDeg`, `cameraHeightM`, `cameraHeightSource`); a run without the provider has exactly the v26.5.1 output.


### Camera height prior and the re-fit gain (v26.5.5)

The body model's 1.28 m chest height (0.72 x 1.78 m) was 9 % below the LiDAR's 1.41 m on the iPhone chest harness (median 1.408 m over 0-907 s of Chest-left-iphone-0014; 1.43 m on 0-450 s, 1.39 m on 450-907 s; p10-p90 1.33-1.53). `body.cameraLocations.chest.heightRatioMobile` = **0.79** (1.41 / 1.78) is the prior of a MOBILE rig WITHOUT LiDAR (`engine.core.settings.mobile_height_prior`, called in `stages.setup`; a typed `cameraHeightM` wins). `PlaneAnchor` scale is proportional to `H`, so the plane scale rose by 9.7 %: `planeTrack.gain` was re-fitted 1.069 -> **0.96** (x0.90: a 3-5 m bias of about 0 on both halves; the predicted ratio was 1.069 / 1.097 = 0.974). A LiDAR run is unchanged (it keeps the measured height, its output is identical with and without the prior; proof in DECISIONS v26.5.5). `depth.mobile.objectFactor` stays 0.75: per-pixel LiDAR / ground-scaled mono of object pixels is 0.70-0.80 (0.78 on 0-450 s, 0.72 on 450-907 s), with no predictor in the object's scaled mono distance, class mix or plane height (`tools/mobile_prior_check.py` grid; LiDAR-off band score prefers 0.65, but the factor also feeds LiDAR runs, so it stays).

`tools/mobile_prior_check.py <runId> --lidar off|on [--cfg dotted.key=<json>] [--grid gains:factors] [--dump f]`: an in-memory collision pass (no collision id is written) scored against the LiDAR per band on both halves; `--same A B` compares dumps.
