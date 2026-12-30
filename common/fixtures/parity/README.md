# Device parity golden corpus (Lab v26.7.0)

What the Lab's default workflow (`hkm` depth, 736p, 6 fps) computes for short windows of `Chest-left-iphone-0014`, stored so that the iOS app can be checked against it stage by stage. Contract: `common/docs/device-parity.md` section 2 and 3. Writer and checker: `RnD/tools/parity_golden.py` (see `RnD/lab/CONTRACTS.md` section 5.2). The frozen config the cases were run with is `common/config/device/hkm-v26.6.11.json`, the one the app bundles (`deviceConfigFile` and `deviceConfigSha256` in every manifest; its sha256 is `eaed4ca2...fcc89`). The corpus was re-captured at **Lab v26.7.0** (`labVersion` in every manifest) through `CausalRunner` (`ego.setup` "causal") with the phone's runner switches (`runner` in every manifest: `arkit_walking`, `arkit_panning` true, `plane_fit_with_lidar` false, `anchored` true). The pass takes the sensor cutoff `t + ego.setupSensorLeadS` (0.10 s) of every analysed frame.

## Cases

`[<prefix>]<window>__<mode>`, window `tSSSS-EEEE` = video seconds. Each window is a cold start (the pass starts at the window's first frame). Modes: `lidar` (LiDAR provider on) and `nolidar` (`depth.lidar.mode = "off"`, the no-LiDAR curve).

**0014, 6 cases** (no prefix; walk of the GoPro-era phone footage, no ARKit). Source: default `hkm` Lab run `657a75ff3253` (0-907 s), windows chosen by the tool as the densest (speech + beeps events of the Lab's `c1`) non-overlapping 12 s windows inside 0-450 s. Re-captured at v26.7.0 from the stored seg / depth / motion / sensor inputs (`tools/parity_golden.py recapture --lidar`; the source run is gone), with the LiDAR inputs rebuilt:

| window | speech + beeps in the Lab run |
|---|---|
| t0003-0015 | 8 |
| t0068-0080 | 6 |
| t0269-0281 | 7 |

**New at v26.7.0** (lidar mode only; windows from a default `hkm` Lab run of the walk on the phone's frame list, the densest 12 s window inside 0-450 s; no `frames/`):

| case | recording | what | window | speech + beeps in the Lab run | stage dumps | size |
|---|---|---|---|---|---|---|
| `i0066-5fps-t0344-0356__lidar` | `Chest-left-iphone-0066` | ARKit pose + LiDAR, app 26.4.15, 5 fps paced frame list (run `bb77e163fbed`) | 344-356 s | 7 | every 4th frame | 12.8 MB |
| `i0066-10fps-t0344-0356__lidar` | `Chest-left-iphone-0066` | the same window at 10 fps (run `f707b988efd6`, 334-358 s, `fps` 10), the frame-rate twin | 344-356 s | 6 | every 8th frame | 21.1 MB |
| `i0062-t0166-0178__lidar` | `Chest-center-iphone-0062` | portrait (960x1280; seg grid 240x320, depth grid 120x68), ARKit + LiDAR, 5 fps frame list (run `bbee8d22237c`); the densest window after 30 s | 166-178 s | 16 | every 4th frame | 14.2 MB |

Their `hazards.settings.ego.poseSourceEffective` is "arkit" and `walkingFrame.estimator` "arkit" (the runner's ARKit walking frame); LiDAR is in effect, so no plane fit runs (`depthPitchDeg` and `depthCameraHeightUnits` are null). The sensors of the new cases hold the ARKit pose (`arpose`, `arpose_t`, `arpose_tracking`) and the phone's lens (`lens`: the median K of the frames the phone's analysis was offered up to its first analysed frame); the ARKit plane anchors (`planes`, 2.6 MB) are left out (nothing in the frozen config reads them). The image motion of an ARKit-live run is times only: `inputs/motion.npy` is NaN in every column, `inputs/motion.json` `t` holds the source frame times.

**Walk golden** (`walks/iphone0024-0-180.events.json`, HKA26.3 L1.4): the `collisions/c1/events.json` (97 events, `canon`) of the default `hkm` Lab run `c0e224b4c080` of `Chest-left-iphone-0024` on the phone's frame list (`Chest-left-iphone-0024.timings.jsonl`, frames up to 180 s, 724 frames, 2.0-179.9 s), with `labVersion`, `deviceConfigSha256`, `collisionConfigSha256`, the runner switches and the source run id. Written by `parity_golden.py walk`.

## Layout of a case

```
manifest.json      case, recording, sourceRun, labVersion, mode, window, frames, deviceConfigSha256, deviceConfigFile, collisionConfigSha256, runner,
                   inputs {units, anchor, classNames, srcW/srcH, headerHfovDeg, side, settings (resolve_settings arguments), sounds},
                   inputsFrom (nolidar only), stageStride, canonical {listMax, sameMinChars}, stages [{name, reads, writes}], skipped, files
inputs/times.npy        float64 [n]            analysed frame times (video clock, s)
inputs/grids.npy        uint8   [n,135,240]    seg class grid
inputs/depth.npy        float16 [n,68,120]     metric depth (m)
inputs/motion.npy       float32 [m,4]          columns dx, dy, resid, foe (resid / foe NaN where no verdict)
inputs/motion.json      {columns, t}           t = video time of each source frame (float64 list)
inputs/sensors.json     the sensors dict of the pass (arrays as lists), cut to [t0-10 s, t1+2 s]; `arpose` holds the shortest float32 decimals (the phone's `simd_float4x4`), read back as float32 (v26.7.1)
inputs/lidar/index.json, grids.npy   (lidar mode) provider data, see below
inputs/lidar/depth.npy, K.json       raw LiDAR frames (first 4 used records) for checking the resampling; conf.npy when present
frames/seg/<i>.png      letterboxed 1280x736 model input (first window, lidar case only)
frames/seg/expected.npz classIds uint8 [n,736,1280] (raw model argmax), grid uint8 [n,135,240], times
frames/depth/<i>.png    640x352 model input
frames/depth/expected.npz  cond f32 [n,4], camera f64 [n,4] (fx, fy, heightM, pitchDeg; NaN = none), net f32 [n,88,160], metres f32 [n,88,160], stored f16 [n,68,120], times
stages/<stage>.jsonl    one line per dumped frame: {"i", "t", "writes": {attr: value}}
events.json, hazards.json   the run's output, canonical
```

`.npy` files are plain NPY v1 (little-endian, C order, no pickles). The `nolidar` case has no `inputs/`: its manifest says `inputsFrom` = the `lidar` case of the same window (the inputs are identical; only the config differs).

**LiDAR provider (v26.7.0).** `lidar.bin` keeps every 2nd depth frame and the analysed frames always fall on the dropped ones, so no record sits at an analysed frame. The Lab's provider (`lab.stages.collision.lidar_provider`) answers a frame time with the time-weighted mean of the two records around it (a cell is NaN when either record has no measurement; a record within 1 ms is used as it is; a single record within 70 ms stays the answer when there is none on the other side). The corpus stores that answer as **one virtual record per analysed frame**: `index.json` lists them with `record` = the frame's index in `times.npy`, `videoT` = the frame time, `row` = its row in `grids.npy` (the provider's float32 answer on the 68x120 depth grid, NaN = no measurement), `maxGapS` 0.07, and `nearestRecord` = the real record nearest to the frame (information only). A frame the provider answers with none has no entry. The provider that reads it is unchanged: the record nearest to `t` in `videoT` (stable sort) when within `maxGapS`, else none; with the frame times 0.1 s apart or more, a frame always finds its own entry. `inputs/lidar/depth.npy`, `conf.npy` and `K.json` keep the raw frames of the first 4 real records the frames used, for checking `lab.stages.lidar.to_grid` (area resample, a cell needs >= 50 % measured pixels). Until v26.6.11 the provider answered the nearest real record and the index listed the real records.

## Canonical values (stage dumps, events, hazards)

Dataclasses become dicts of their fields; dict keys become strings; lists / tuples become lists; sets become sorted lists; a `slice` becomes `{"slice": [start, stop, step]}`; floats keep full float64 precision (float32 values are widened); NaN / infinities are the strings `"NaN"`, `"Infinity"`, `"-Infinity"` (Swift: `nonConformingFloatDecodingStrategy.convertFromString`); a numpy array with fewer than 64 elements is a nested list, a bigger one the digest `{"shape", "dtype", "mean", "min", "max", "sha256"}` (sha256 of the C-order bytes; mean / min / max over finite values). A value of at least 256 characters that equals one dumped earlier in the same frame is `{"$same": "<stage>.<attr>"}` (the first dump holds it).

`stages/<stage>.jsonl` holds the stage's declared `writes` (`engine.pipeline.stages.Stage.writes`) after the stage ran; an attribute that lives on the frame state (`FrameState`) is read from it, the others from the run state. Stages with no `writes` have no file.

**Skipped attributes** (listed with the reason in every manifest under `skipped`): `detection.geo` (engine object `Geometry`: lens + camera, rebuilt from the config), `egostate_pathchange.dscale` and `egostate_pathchange.gait_check` (engine objects `DepthScale`, lidar cases only: the gait scale is observable through `depthscale` / `egostate` values), `worldtracks._t_wt` (a `perf_counter` timer).

## Deviations from the contract (and why)

1. **Windows are 12 s, not 40 s**, and **stage dumps cover every 4th analysed frame** (`stageStride` 4; `hazards.json` / `events.json` hold every frame): with 40 s windows, full dumps, both modes and model frames the corpus is 150+ MB; the contract caps it at ~60 MB. The pass itself runs every frame, so every dumped line carries the state accumulated over all earlier frames. The full 0-450 s replay (events + hazards, all frames) is outside git.
2. **Arrays of 64 or more elements are digests** (contract: 4096). Item shape masks and per-frame series made the stage files 5x bigger.
3. **`$same` references** (not in the contract): lossless de-duplication of the item / track lists that several stages write.
4. **`inputs/lidar/`** holds the provider's answers (`grids.npy`) instead of the raw frames of the whole window (a raw 256x192 frame is 3x the size of its grid), plus the raw frames of the first 4 used records to check the resampling.
5. **`frames/` only in the first window's `lidar` case and only 4 frames** (contract: 12 of each window): a 1280x736 PNG is 1.5 MB.
6. **`nolidar` cases share the `lidar` case's inputs** (`inputsFrom`).
7. **The v26.7.0 cases are `lidar` mode only**, and the 10 fps twin dumps every 8th frame (`stageStride` in its manifest).

## Regenerate and check

From `RnD/`, in the rnd image with the Lab's `LAB_DIR` (the source runs live there; the GPU is only used by `capture --frames`):

```
# new case from a Lab run (here: 0066 5 fps; --window-start 344 --stage-stride 8 for the 10 fps twin; --min-start 30 for 0062)
python tools/parity_golden.py capture --run <run id> --prefix i0066-5fps- --modes lidar --windows 1 --frames 0 \
    --lab-version v26.7.0 --device-config hkm-v26.6.11.json
# every stored case again at the current code, from its stored inputs (--lidar: rebuild the LiDAR inputs from the recording)
python tools/parity_golden.py recapture --lidar --lab-version v26.7.0 --device-config hkm-v26.6.11.json
python tools/parity_golden.py walk --run <run id> --lab-version v26.7.0 --device-config hkm-v26.6.11.json --frames-from "<note>"
python tools/parity_golden.py verify                 # this corpus
```

`verify` re-runs every case in a fresh spawned CPU worker and requires `events.json`, `hazards.json` and every stage file to match byte for byte, and the code to still build the same device config (`export_device_config.build` at the config file's own `labVersion`). `capture --check-lab` replays the whole Lab run from stored inputs and compares with the Lab's own `collisions/c1` (not for the phone-frame-list runs: the Lab pass uses the sidecar's sensor cutoffs, the corpus pass `t + 0.10 s`). After the VERSION bump, `export_device_config.py` writes `hkm-v26.7.0.json` (only `labVersion` and `sha256` differ from `hkm-v26.6.11.json`); then `recapture --lab-version v26.7.0 --device-config hkm-v26.7.0.json` re-runs every case against it (the inputs are stored, so no source run is needed) and the app bundles the new file.

The full 0-450 s replay outside git was dropped (device-parity section 2, user 2026-12-27).

**Size (v26.7.0):** 104 MB on disk (the 6 cases of 0014: 56 MB, the 3 new cases: 48 MB; gzip -6: 32 MB), above the old ~60 MB cap: the cap is raised to ~110 MB at v26.7.0 (Opus decision, 2026-12-30: the ARKit, 10 fps and portrait cases are the coverage the app was missing). The three new cases are 12-21 MB each (seg grids, depth, LiDAR grids and the 24 s sensor slice with the ARKit pose are 8-13 MB of inputs, `hazards.json` 1.6-3.2 MB). The 10 fps twin has twice the frames; its stage dumps are every 8th frame, the same density per second as the 5 fps cases. 

**v26.7.1:** the cases are re-captured at labVersion v26.7.1 (device config still `hkm-v26.7.0.json`): `arpose` is read as float32 (the 3 phone cases' stage dumps change), and `hazards.json` `settings.walkingFrame` of an anchored FOE run holds the run totals (t0003: 267 / 55 / -2.9 / 1.78). The format is unchanged.
