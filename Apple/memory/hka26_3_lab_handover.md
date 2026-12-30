# HKA26.3: notes for the Lab (iOS side, 2026-12-28)

Plan `Apple/docs/plans/HKA26.3.md` (Progress log has every step). A0, A1.1-A1.4 and A2 are committed on `HKA26.3`.
The Lab's docker and the HackEye-Models mount are not on the Xcode Mac, so phase L1 is owed by the Lab:

## Owed by the Lab (L1)
1. **L1.1 re-export.** `common/config/device/hkm-v26.6.11.json` is a **provisional** export: the Lab's
   `tools/export_device_config.py` at RnD/VERSION v26.6.11, run in a local venv, with `inference.depth` copied from
   `hkm-v26.5.22.json` (no models repo here; depth model unchanged, HKM26.1.6). sha256
   `eaed4ca267d65e251deaaa5125effad3c37ae786fc8d7331964d3546f48fcc89`. The container export must reproduce it; if not,
   send the diff (the app pins the sha in `S1FrontEndTests`).
2. **L1.2 key audit: done on the iOS side.** The table is in the plan under A1.1; the fixture is
   `Apple/HackEyeTests/Fixtures/config_keys.json`. Swift now accepts `worldmap.traffic.mode` "on", reads
   `collision.defaultCamera`, and no longer reads the keys the Lab deleted.
3. **L1.3 re-capture the golden corpus at v26.6.11** (6 cases of 0014, `iphone0032-arkit`, its 10 fps twin,
   `iphone-portrait` once the Chest-center walk exists). 29 app golden comparisons are `withKnownIssue` keyed on
   corpus labVersion != bundled labVersion, so they turn strict automatically after the re-capture. That is the A1.5
   gate. The canonical Item / Track now carries `role_s`, `prox_s`, `present_s`, `present_t0`, `role_t0`,
   `feature_s`, `feature_last_t`, `prox_t0` in the Lab's field order (unverified against a v26.6.11 corpus).
4. **L1.4 walk golden** `common/fixtures/parity/walks/iphone0024-0-180.events.json`.
5. **L1.5 resize vectors:** `RnD/tools/resize_vectors.py` exists and its `.npy` are in
   `Apple/HackEyeTests/Fixtures/resize/` (opencv-python-headless 5.1.0, numpy 2.6.0 here). Please re-run it in the
   container and confirm the bytes. Finding: the float **both-axes-down** `Resize.area` (unchanged code) differs
   from cv2 by up to 12 ulp (1.9e-6) on 160x88 -> 120x68; the new upscale path is within 1 ulp.
6. **L1.6 portrait checks:** the Lab's seg grid for a portrait recording (Swift: 240x320); the portrait depth grid
   stays 120x68 squashed, as in the Lab.

## Decisions / differences the Lab should know
- Portrait crash cause confirmed from the device `.ips`: float `Resize.area` precondition (no INTER_AREA upscale)
  via `HkmDepth.stored`. Fixed by porting OpenCV's linear area-mode path for float.
- `poseSource` "auto": the live runner judges `ego.arkit.minPoses` / `minNormalFrac` on the poses it has at setup
  (as the Lab's causal runner); batch replay judges the full arrays. See device-parity §7.
- A1.4: the merge into a *queued* event is also marked `unspoken` (following `policy.py` `_mark_unspoken`, not the
  plan's text).
- New sidecars on every recording: `.resources.jsonl` (device-parity §4.3), `.stages.jsonl` + `.stages.bin`
  (§4.4). The Lab importers are owed (pre-plan v26.6.17).

## Run metrics (2026-12-29, for the Lab's cost panel)
- fps, thermal state, Neural Engine time and background cost are derivable from `timings` + `resources`; the app
  reports CPU ms per frame (raw / unthrottled), throttle factor + onset, accelerator ms, background cores, load cores
  and a heat model (τ ≈ 600 s). Reference implementation: `Apple/tools/run_metrics.py`; rationale in Apple
  DECISIONS "HKA26.3 run metrics".
- On the A14 the CPU clock drops ×1.9 ~90 s into a run regardless of `thermalState`; the accelerator ~×1.3. For
  cost decisions, CPU work is the expensive kind.

## HKA26.4 (2026-12-29)
Phone efficiency takes full priority; the Lab follows later. Value-changing phone steps (26.4.4 run-anchored incremental history = the Lab's "whole" batch, not the causal 30 s runner; 26.4.10 `ARTravelYaw` walking frame; 26.4.11 pan from the ARKit yaw; 26.4.13 live video format) each leave a note here. The Lab's `series.py` already has no motion cadence (the pre-plan's P1 Lab note was wrong). Plan: `Apple/docs/plans/HKA26.4.md`.

### 26.4.4 run-anchored incremental history (value-changing)
- The phone's ego series now equal the Lab's whole-run batch (`Pipeline.run` / `Stages.setup` / `egoSeries`) over the samples so far, not the causal 30 s runner. Cadence, stationary, heading, walking yaw, pitch/roll and flow pan are anchored at run start; the old 30 s rebuild only remains as the fallback (non-mobile, raw IMU, gps / device heading, bias not corrected, out-of-order sample, lost block, window-length ties).
- Lab adoption question: the phone fixes the cadence step `dt` (median diff of the 60 Hz vertical grid) at setup, because the batch's median varies in the last bits with the array length. The tests inject the same `dt` into the batch (`cadenceDtOverride`) and are bitwise equal. On a long run the natural batch `dt` differs from the fixed one in the last bits (11 of 18 compares in the tiled 776 s run), so against a Lab run over the whole file the phone's cadence can differ at the 1e-15 level. Decide whether the Lab also fixes `dt` after the first window (phone priority: the phone keeps it).


### 26.4.10 ARKit walking frame (value-changing, ARKit runs)
- The phone forces `ego.walkingFrame` "arkit" (`ARTravelYaw`, ported from `arwalk.py`) on ARKit runs when the ARKit pose is in effect, and skips Farneback / FOE there (no FOE fallback: psi 0, source "none" until the first estimate and after the 10 s hold). The bundled config still ships "auto" with `arkitWalk.auto` false, so AVCapture runs keep the FOE. Lab adoption question: whether the Lab's default should become "arkit" for recordings with `arpose` (the Lab's `auto` + `arkitWalk.auto` true keeps the series fallback). Old-vs-new on a real walk is owed (no ARKit walk with video on the Xcode Mac).

### 26.4.11 pan from the ARKit yaw (value-changing, ARKit runs)
- On ARKit runs (pose in effect, walking frame "arkit") the phone takes the tracking pan (`flow_heading` -> `pan_shift`) from the ARKit camera yaw instead of image phase correlation, and its motion step does no image work (`flow_heading` is the cumulative ARKit yaw step, held over tracking gaps). The Lab's `flow_pan` stays the image shift.

### 26.4.13 ARKit live-only video format (value-changing, phone)
- Live-only ARKit runs take the smallest 30 fps wide-camera format of the default's 4:3 aspect that the seg (1280x736) and depth (640x352) inputs still read without upscaling (e.g. 1024x768 instead of 1920x1440); recording keeps 1920x1440. The seg / depth inputs of those runs come from a lower-resolution source (other resampling); Lab replays are unaffected. Device check owed (supported list, chosen format, LiDAR, tracking, A/B walk); plane detection is off unless Capture feed is on.
- **v26.4.14 (2026-12-30):** the phone no longer runs the plane fit when LiDAR is in effect (live runner `planeFitWithLidar` false): LiDAR's scale replaces the anchor; frames without a LiDAR scale have no plane fallback and `depthPitchDeg` is null. The Lab batch path is unchanged.
- **v26.4.15 (2026-12-30):** the phone's analysis pace is static: 5 fps while recording, 8 fps live-only (was free-running); `-debug.analysisFps` overrides it. Recordings from now on carry "paced-5fps" in the timings header.

## Lab v26.7.0 (2026-12-30)
**DRAFT (W4), finalised after the replay gate.** Lab branch HKL26.7: the Lab's `CausalRunner` now follows the phone (run-anchored series, ARKit walking frame + pan, image motion skipped on ARKit-live runs, no plane fit with LiDAR / after the freeze, 5 fps fallback, the app's runner switches). Details: `common/docs/device-parity.md` section 7, `RnD/lab/CONTRACTS.md` 7.3p, RnD DECISIONS "v26.7.0".

**Answers to the two adoption questions of HKA26.4:**
- *Does the Lab fix the cadence `dt` like the phone (26.4.4)?* **Yes, adopted.** The Lab fixes `dt` at the first ready frame (median diff of the vertical grid + the window / stride tie check) and holds it for the run; the anchored series equal the brute-force whole-run batch with that `dt`, bitwise.
- *Is the Lab's default walking frame "arkit" for recordings with `arpose` (26.4.10)?* The Lab's **live path follows the phone's runner override** (ARKit pose in effect -> walking frame "arkit", pan from the ARKit yaw); the **config is unchanged** (walkingFrame "auto", `arkitWalk.auto` false), so the whole-run setup and the golden replay stay as they are. The override is the Lab-only `runner` group (`arkit_walking`, `arkit_panning`, `plane_fit_with_lidar`, `anchored`), not a config key: the app needs no new key, and `hkm-v26.7.0.json` has no `runner` group.

**L1 status (final, 2026-12-30; L1.1-L1.6 done, the corpus size cap is the one open point):**
1. **L1.1 re-export:** done. The container export at labVersion v26.6.11 reproduces `hkm-v26.6.11.json` byte for byte (sha256 `eaed4ca2...fcc89`, so the provisional file stands). The v26.7.0 file is written at the VERSION bump; its values equal v26.6.11's (only `labVersion` and `sha256` differ). Bundle it with the new corpus.
2. **L1.2:** done on the iOS side.
3. **L1.3 golden corpus at v26.7.0: done** (2026-12-30). `common/fixtures/parity/`: the 6 cases of 0014 (re-run from their stored inputs), `i0066-5fps-t0344-0356__lidar` (ARKit + LiDAR, 5 fps frame list, 344-356 s), `i0066-10fps-t0344-0356__lidar` (its 10 fps twin), `i0062-t0166-0178__lidar` (portrait, 166-178 s). Run through `CausalRunner` with the phone's switches and `hkm-v26.6.11.json` (the manifests say `labVersion` "v26.7.0", `deviceConfigFile` "hkm-v26.6.11.json", `deviceConfigSha256` `eaed4ca2...fcc89`, `runner`); `verify` bit-exact on all 9. **Format changes for the Swift reader:** (a) the LiDAR provider input is one *virtual record* per analysed frame (`inputs/lidar/index.json`: `record` = frame index, `videoT` = frame time, `row`, `nearestRecord`; same nearest-within-`maxGapS` rule, so `StoredLidar` needs no change); (b) manifests have `deviceConfigFile` and `runner`; (c) the new cases are `lidar` mode only, the 10 fps twin dumps every 8th frame, the sensors hold `arpose`, `arpose_t`, `arpose_tracking` and the phone's `lens`, the image motion of the ARKit cases is NaN (times only); (d) the ARKit cases run with the ARKit walking frame and pan (`poseSourceEffective` "arkit"), no plane fit. The corpus is 104 MB on disk (32 MB gzip), above the ~60 MB cap: decision pending. The labVersion of the manifests (v26.7.0) differs from the bundled config's (v26.6.11) until the bump; the 29 known issues (keyed on corpus labVersion != bundled labVersion) turn strict only when the bundled file is `hkm-v26.7.0.json` (after the bump the Lab re-runs the corpus against it: `recapture --device-config hkm-v26.7.0.json`).
4. **L1.4 walk golden: done.** `common/fixtures/parity/walks/iphone0024-0-180.events.json`: `{format, name, recording, sourceRun, labVersion, window, frames, frameTimesFrom, deviceConfigSha256, deviceConfigFile, collisionConfigSha256, runner, events}`; `events` = the canonical `events.json` of the default `hkm` Lab run on 0024's frame list up to 180 s (724 frames, 97 events). Same config sha as the corpus.
5. **L1.5 resize vectors:** re-run in the Lab container (opencv 5.0.0, numpy 2.2.5). Inputs byte-identical; outputs differ from your opencv 5.1.0 files: portrait 825 cells within 1 ulp, landscape 524 cells within 12 ulp (max 1.9e-6, same NaN cells). The committed vectors were left as they are; the container's cv2 and yours differ by the same order as the Swift tests' own limits (portrait 1 ulp, landscape 4e-6 absolute), so the Swift tests cannot tell which cv2 is right; your files are the pinned reference.
6. **L1.6 portrait:** confirmed. The Lab's seg grid for 0062 (960x1280) is 240x320 = Swift `240 x round(240 * H / W)`; the depth grid stays 120x68 squashed. Your stage record of 0062 agrees on all 2147 frames (seg `[320, 240]`, depth `[68, 120]`).


**Replay gate and what the app can do about the gaps (Lab v26.7.0):** the Lab replays your stage record (`tools/ab/phone_replay.py`). heading, flow / ARKit pan, the IMU cadence series, lens and horizon match within tolerance on the warm walks (0063, 0066); walk yaw and cadence differ on many frames through the estimated sensor cutoff (the `lastImuT` / `ingestT` fields below fix that); the LiDAR chain cannot match because `lidar.bin` keeps every 2nd depth frame (`depthStride` 2) and the analysis always falls on the unsaved ones, so everything downstream of `lid_scale` differs; rule-stage parity is proven by the golden corpus. Known differences: cold start on the first run after launch (0062: a constant 0.46 deg heading offset), the live IMU history at setup (0065: cadence 3.082 vs 3.078, 0.007 deg), the sensor cutoff (estimated), writer-dropped frames. **Proposal for the next app prompt:** the stage record carries the analysed frame's LiDAR grid (float16 68x120 after the depth block, `lidar` shape + `lidarT` in the frame line) or the capture feed never skips the LiDAR record of an analysed frame; the timings header gets `imuStartT` and `lens {fx, fy, cx, cy, w, h}` + `lensFrames`; the timings frame line gets `ingestT`, `lastImuT`, `lastGyroT`, `lastGpsT`. Details: `RnD/docs/plans/v26.7.0.md` "Results".

## HKA26.5 (2026-12-30, app on HKL26.7)

### 26.5.1 golden gate on the v26.7.0 corpus: what is left is Lab-owned
The app bundles `hkm-v26.7.0.json` and replays all 9 cases through its live path (`LiveReplay` in `GoldenReplay.swift`: `LiveRunner(incremental:)` with the manifest's `runner` switches, the motion up to t, IMU / GPS / ARKit up to t + `setupSensorLeadS`, tones streamed per frame, `settings.egoSetup` added). No known-issue path any more. Green on the simulator: S1, S2 scene stages (all 9), registry, setup series, LiveRunner, merged events, config keys; S3 / stage record / S6 on the 6 cases of 0014 except the item below. Two differences remain; both are on the Lab side, so the app tests stay strict and red on them until the Lab fixes and re-captures:
1. **ARKit poses as float32 (the 3 phone cases `i0066-5fps`, `i0066-10fps`, `i0062`).** The phone's ARKit transform is `simd_float4x4`; the recording writes each float32 as its shortest decimal (`119.822914`). The Lab parses those as float64, which is not the float32 the phone used (9270 of 11520 `arpose` values of i0062 differ). The app's replay feeds them as `Float` (what the phone does), so walk yaw differs by up to 1.7e-4 deg from frame 12 on, the ARKit speed (`egostate.ego_speed` / `ego_motion` / `held_speed`) by ~3e-6 relative from frame 0, and that carries into `tracking*.pan`, `lhist`, hazards `pan` / `lane` (1e-4 after rounding). Check: with the poses kept in float64 on the Swift side, S2 and S6 of all 3 cases pass exactly. **Fix (Lab):** read `arpose` as `np.float32` then widen (`np.asarray(a, np.float32).astype(np.float64)`), in the recording reader and `sensors.json`, then re-capture the 3 cases. The same applies to `phone_replay.py`.
2. **`hazards.settings.walkingFrame` totals on anchored FOE runs (the 6 cases of 0014).** The Lab's `CausalRunner` with `AnchoredEgo` never updates `s.walk_info`, so the hazards report the first frame's setup totals (observations 16, estimates 0, median 0, IQR 0). The app's `LiveRunner.finish` takes the run totals from the incremental engine (`EgoIncremental.walkInfo()`, 26.4.4: the whole-run batch's values; t0003: 267 / 55 / -2.9 / 1.78). Document field only (the phone does not run `output_frame`). **Fix (Lab):** at `finish`, set `s.walk_info` from the anchored engine's FOE estimates as the batch does, then re-capture.

App-side fixes made in 26.5.1 (no change to what the phone says or computes):
- Hazards `bbox` rounds as numpy (`npRound`): the Lab's `bbox` is numpy float64 (`cc.min() / gw`), and `round()` on a numpy value is `rint(x * 1e4) / 1e4`, not Python's correctly rounded decimal. Seen on the 240x320 portrait grid (`298 / 320` -> 0.9312, not 0.9313). Output document only.
- Stage registry reads: `egosignals_lookup` reads `arkit_pan`, `detection` reads `plane_fit_off` (as the Lab's STAGES).
- `detection.j` is not compared on the live path: the live runner holds one depth map (j = 0); `CausalRunner` keeps the series (j = i).
- `flow_stat` is no longer compared in the S2 setup series (gone from both sides since v26.6.4; `s2_refs.npz` still has it).
- A1.5's walk golden (`walks/iphone0024-0-180.events.json`, events only, no inputs) is retired: the cold / warm stage-record walks of 26.5.5 replace it.

### 26.5.2-26.5.4 what the Lab should read (Lab v26.7.1, `phonerecord.py` / `phone_replay.py`)
Spec in `common/docs/device-parity.md` §4.4 and §4.5. In short:
- **Stage record:** `header.bin.lidar` and, per frame line, `lidar` ([68, 120] or null) and `lidarT` (host s of the depth frame). The bin block follows `depth` (float16 LE, metres, NaN = 0x7E00); `binLength` covers it. Use it instead of the two-record mean of `lidar.bin`.
- **Timings `runner` line** (one per run, after its first step): `lens` (settings.lens, hfov) or null, `lensFrames` (host times of the K rows in the median), `imuStartT` / `gpsStartT` (oldest samples held at setup: crop the telemetry IMU / GPS there on a cold start), `incremental`, `switches`, `poseEffective`, `gen`.
- **Timings `sensorCut`** per frame: `imu` / `gps` (newest sample the incremental series took in: the per-frame cutoff), `ar` (newest ARKit pose held when the step began), `snap` (newest IMU sample of the snapshot: the first frame and the 30 s rebuild), `egoMode` (incremental | rebuild | none: which cutoff applies). Host seconds; convert with `firstFrameHostT`.
- **Stage `end`:** `maxPending` (writer high-water mark); capacity is 16 now.

### Device smoke (2026-12-30): a reader test recording
`Chest-left-iphone-0067` (A14, v26.5.5, phone static on a table, ARKit + LiDAR, Live on; 513 frames, ~103 s) carries every new field: the `runner` line, `sensorCut` on each frame (`snap` only on the first frame / rebuilds; `gps` lags indoors), the stage `lidar` block on every frame, end `dropped` 0 / `maxPending` 5. Use it to test the v26.7.1 readers before the cold / warm walks arrive.
