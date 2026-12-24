# HKA26.2: on-device Lab-parity workflow, ARKit recording, timing + live-output sidecars

Status: approved 2026-12-22, branch HKA26.2, workers Sonnet (Opus plans/reviews). Contract: common/docs/device-parity.md.

**Claude Code in Xcode: your instructions are the section "Xcode instructions" at the end of this file. Do the steps in order and keep its Progress log current.**

## Context
The iOS app runs nothing live today: recording writes `.mov` + `telemetry.jsonl` + `lidar.bin`, and all collision logic lives in the Lab (Python, v26.5.21 default = Yolo26m-sem 1280x736 seg + `hkm` depth + ~26 rule stages + speech/beeps). The user wants the Lab default on the phone, with audio only (speech + beeps, no visuals). Recordings should also carry what the live run did, so the Lab can measure its cost and compare its output.

User requirements (2026-12-22):
1. An Xcode workflow with direct parity to the Lab default settings. Audio output only.
2. An ARKit **on/off toggle**, shown only when video recording is on.
3. While recording: a JSON with per-step workflow timings (operational cost).
4. While recording: a JSON with the live run's speech and beeps, for review and Lab comparison.

User decisions:
- **Swift is written here** by Sonnet workers. The Mac only builds and runs device tests and the field test, from Xcode prompts. This is a one-milestone exception to "never touch Apple/ from here".
- **Frame rate: run free.** Process the latest frame as soon as the previous one is done, and drop frames while busy. The timings show how far it gets.

## Approach

### Branch / versions
- Branch `HKA26.2` from `main` covers the Apple work and the Lab support. The Lab support is v26.5.22 (`RnD/VERSION` bump = Lab wipe: export reviews first and check none are pending).
- Apple plan: `Apple/docs/plans/HKA26.2.md`. Lab plan: `RnD/docs/plans/v26.5.22.md`. Add DECISIONS entries in both.

### Phase L1: Lab parity kit (here)
- **Frozen device config:**
  - New tool `RnD/tools/export_device_config.py`.
  - Merge `collision.load_config()` with `lab.collisions.apply_depth_profile(..., "hkm", {})` (`RnD/lab/stages/collision.py:147-155`), plus `common/config/worldmap.json` and the Lab sound overrides (`RnD/lab/features/sounds.py`).
  - Write the result to `common/config/device/hkm-v26.5.22.json`. The app bundles it, and every live run records its hash.
- **Golden corpus for the `hkm` default:** extend `RnD/tools/equivalence.py` (tolerances from `RnD/tests/fixtures/equivalence/README`: text exact, t ±1 frame, numbers 1e-3). Stage-boundary dumps on `Chest-left-iphone-0014` 0–450 s, with LiDAR and with LiDAR off:
  - seg grid 240x135, depth 120x68, and motion (dx, dy, resid, foe);
  - per stage: detections, tracks, depthscale, egostate, a world-map digest, hazards, and events (speech / tone / beeps).
  - These go to `common/fixtures/parity/`, which is empty today. Existing fixtures carry DA2, so new ones are required.
- **Irregular frame times:** a Lab option to run on an explicit list of frame timestamps (taken from the app's timings sidecar), so the Lab analyses exactly the frames the free-running app processed. It touches the inference stage (`RnD/lab/stages/inference.py`).
- **Seg Core ML export:** export Yolo26m-sem-HackEye26.1-48-1280 at 1280x736 and 736x1280, int8 and fp16, ANE-clean. Reuse the HKM26.1.5 export approach in HackEye-Models (fold normalisation, ANE-only ops). Include a reference `.npz` for numeric parity.

### Phase A1: recording additions (Swift here; Xcode builds and tests)
- **ARKit toggle:**
  - `captureFeed.arkit` in `CaptureSettings.swift`, shown in `Views/Main/Main.view.swift` only while Capture feed is on. Default off.
  - **On:** an `ARSession` (world tracking, `sceneDepth` if the phone has LiDAR, horizontal plane detection) replaces the AVCapture session. Frames come from `ARFrame.capturedImage` and go into the existing `CameraEvent.frame` path. Depth uses `sceneDepth` in the same `HELIDAR1` container. CoreMotion keeps running.
  - New telemetry lines `arpose {t, T(4x4), tracking, reason}` and `plane {t, id, event, center, extent, normal}`, plus header `depth.sensor: "arkit"` and `arkit {format, worldAlignment}`.
- **Timings sidecar:** `<name>.timings.jsonl`. Append-only, written like the telemetry for crash safety.
  - One line per processed frame: `{t, frameT, i, stages: {seg, depth, motion, <each rule stage>…, audio}, totalMs, queueMs, droppedSince, thermal}`.
  - Plus a header (device, config hash, model files, compute units) and an end summary (fps reached, p50/p90 per stage).
- **Live output sidecar:** `<name>.live.jsonl`. Lines match the Lab's `events.json` items (CONTRACTS §7.15: `speech {t,type,role,text,trackId,urgency,clock,clockText,pan}`, `tone {t,kind,frequencyHz,durationSeconds,gain,chirp,pan}`, `beeps {t,tEnd,kind,label,clock,minSteps,urgency,text}`), on the host clock, plus `spokenT` / `playedT` (when the audio actually started).
- **Spec:** `common/docs/iphone-recording.md` gets §10 "Sidecars", an ARKit section that replaces "Not ARKit", and an exception in §8 ("no Core ML during recording" becomes "the live workflow may run").

### Phase A2: Swift port of the Lab default (here, sliced, golden-tested)
The port follows the Python stage order (`RnD/src/engine/pipeline/stages.py` `STAGES`, :2583). Each slice has XCTest/Swift Testing cases that replay the golden inputs and must match the golden outputs within the equivalence tolerances (simulator-safe).

| Slice | Scope (Python source) |
|---|---|
| S1 front end | letterbox + INTER_AREA resize, seg model and grid crop, `hkm` depth with `cond` (height, pitch from gravity + `mobileTimeOffsetS`, `RnD/lab/stages/depthcond.py`), `exp(net)·f/300`, motion (phaseCorrelate 160x90 every source frame, Farneback resid/foe) |
| S2 scene | surface_region, surface_horizon (absolute/gravity), egosignals_lookup, surface_crosswalk |
| S3 objects | detection, tracking (+ jump / coast / confirm / unseen), motion_roles |
| S4 metric | depthscale (plane anchor + LiDAR fusion + farCurve; no-LiDAR curve, `RnD/src/engine/depthscale/`), egostate, keyframe_propagate / hold |
| S5 map | worldmap_step, worldmap_keeps, memory, worldtracks, egostate_pathchange |
| S6 output | speech (`RnD/src/engine/speech/policy.py` + templates), speech_passing, sounds_beeps / tones (`RnD/src/engine/sounds/tones.py`) |
| S7 runtime | a free-running scheduler (latest frame wins, motion on every frame), the WorkflowEngine wired into `FeedWorkflowHub` as a new `LiveWorkflow`, audio (AVSpeechSynthesizer via `Speaker.swift` + AVAudioEngine tone generator with pan / chirp), and both sidecars |

- **cv2 parity:** link OpenCV (xcframework via SPM) for resize INTER_AREA, phaseCorrelate and Farneback, so the numbers match exactly. Everything else is plain Swift + Accelerate.
- **Live mode outside recording:** the same LiveWorkflow runs with no files written (an app toggle "Live guidance").

### Phase L2: Lab import + compare (here)
- **Recording discovery** (`RnD/lab/store/recordings.py` `_phone_extras`): pick up `.timings.jsonl`, `.live.jsonl`, `arpose` / `plane` lines and `depth.sensor = arkit`. The iphone reader (`RnD/src/engine/egosignals/iphone.py`) also returns `arpose`.
- **App vs Lab:** a new endpoint and UI panel that diffs the live events with the matching Lab collision run. Reuse `compare.match_events` (`RnD/lab/features/compare.py:58`): same / changed / only-app / only-Lab. A one-click "analyse app frames" run uses the timestamp list from L1.
- **Cost view:** per-stage p50/p90, fps reached and thermal over time from the timings sidecar.
- **Reviews:** live events can be reviewed with the existing verdict flow (marked `source: app`).

### Phase A3: device checks (Xcode prompts in `Apple/docs/plans/HKA26.2.md`)
1. A14 timing for the seg exports (`HackEyeBenchmarks`, `.cpuAndNeuralEngine` vs `.all`). This is the gate for which seg package ships.
2. Build, run all tests on the simulator, and run the parity tests on the device.
3. Field test: three 5-minute walks (ARKit off, ARKit on, live guidance without recording). Send back the recordings by SFTP.

## Worker recommendation
- **Sonnet:** L1 tools, L2 Lab work, and slices S1–S7 (disjoint files, one worker per slice; S1 and S2 can run in parallel, then S3–S6, then S7), plus the A1 recording additions.
- **Haiku:** spec and doc updates, fixture regeneration runs.
- **Opus:** contracts (sidecar schemas, frozen-config format, golden dump format), reviews of every slice against the Python, integration, git and mails.
- Workers kill their waiters, and Opus verifies with `ps`.

## Verification
- **Lab:** `RnD/tools/check.sh` (ruff, mypy --strict, pytest); new tests for the config export, the golden dump, the frame-list run, the sidecar importer and the app-vs-Lab diff. Lab E2E 114/114 + new E2E cases for the compare panel, run after the cron re-analysis.
- **Swift:** per-slice golden tests pass on the simulator (`xcodebuild test`, run in Xcode from a prompt). An end-to-end replay of the 0014 0–450 s golden inputs through the Swift pipeline must reproduce the Lab `events.json` within tolerance.
- **Device:** seg timing gate, the field-test walks import into the Lab, the app-vs-Lab diff is produced, and the timings view shows the fps reached.
- **Known risks** (logged, not blocking): A14 speed of Yolo26m 1280x736 (if it is too slow, choosing a lighter seg model is the user's call), heat with ARKit + live run, and AVSpeech latency vs the Lab's instant speech (measured through `spokenT`).

## Delivery
Commit per phase on `HKA26.2`, push, and send one mail per finished phase (paths, not attachments; device steps as Xcode prompts). Each phase starts as soon as the previous one ends (autonomous phases).

## A1: prompt for Claude Code in Xcode

Status: prompt ready 2026-12-22. The A1 Swift (ARKit recording mode, timings / live sidecars, tests) was written on Linux without a compiler; this is its first build. Design notes and the spots most likely to need a fix: `Apple/docs/DECISIONS.md`, entry "HKA26.2 A1".

```
In HackEye, pull branch HKA26.2 (git pull). Phase A1 of Apple/docs/plans/HKA26.2.md was written without a compiler. Read the entry "HKA26.2 A1" in Apple/docs/DECISIONS.md and the sections 4 and 5 of common/docs/device-parity.md first.

1. Build the HackEye app for the iPhone 12 Pro Max with no new warnings. Fix every compile error you meet, keeping the design (do not redesign), and write down each one (file, error, fix) for the reply. Likely spots: ARPlaneAnchor.classification case names (ARKitCapture.classificationName), the CMSetAttachment mode constants (ARKitSampleBuffer), implicit `.init` members for the optional `lidar` / `depth` arguments of TelemetryHeader, default-actor isolation (everything new must be `nonisolated` like its neighbours).
2. Run the HackEyeTests on a simulator (iPhone 17, iOS 26): the existing 52 tests plus the new ones in ARKitRecordTests.swift and SidecarTests.swift (JSON keys of arpose / plane / header arkit and depth blocks / timings / live lines, p50 / p90 summary, ARKit depth record, sample buffer wrapper, arkit setting default). All must pass; fix the code, not the expectations, unless the expectation contradicts common/docs/device-parity.md.
3. On the iPhone 12 Pro Max, two recordings of 30 s each with Capture feed on, chest-height, walking or turning slowly:
   a. ARKit switch off. Portrait for 15 s, then landscape for 15 s.
   b. ARKit switch on. Portrait for 15 s, then landscape for 15 s.
   The ARKit switch is under the Capture feed switch on the main menu, Wide camera only.
4. Copy the recording folders off the device (devicectl) and check, per part (a recording turns into one linked part per orientation):
   - List the files of each part and the line count per type of the .telemetry.jsonl (header, frame, imu, gps, event, drop, arpose, plane, end).
   - ARKit off: the files and the header must be as before (lidar block, no depth / arkit block, no arpose / plane lines); a quick diff of the key sets against a v26.1.1 recording is enough.
   - ARKit on: header has depth {enabled, sensor "arkit", file} and the arkit block (format, worldAlignment, sceneDepth, planeDetection; report the format and whether defaultFormat / clockOffsetS are present); clocks.videoPts is "host"; frame lines = .mov frames; arpose lines = frame lines (about 30 Hz: report the mean rate from the t values); plane lines are present (adds, updates at most 2 Hz per id, report the count and the classifications); the first lines of the second part are `update` plane lines.
   - The lidar.bin parses (HELIDAR1 header JSON with sensor "arkit", then DFRM records: report depthW x depthH, record count, hasConfidence, the share of confidence 2 / 1 / 0 in one frame); spot-check one depth frame against the video frame at the same t.
   - Report the real ARKit default video format and fps, and the difference between the first arpose t and HostClock-based frame t (the ARKit time must be on the host clock).
   - No timings / live files are written yet (nothing calls the sink).
5. If you changed code: commit "HKA26.2 A1: device build fixes" and push to HKA26.2. Do not commit recordings.
6. Reply with: the compile errors and fixes, the test result (n / n), the file list and line counts per part, the arpose rate, the ARKit format, the depth file facts, any frame drops (drop lines, longest gap between frame t values), thermal state at the end, and anything that behaves unexpectedly (for example heat, dropped frames, planes never arriving, a wrong orientation).
```

Reviewer note (Opus, A1): during the ARKit-on test, watch the console for "ARSession is retaining N ARFrames" or capture stalls. The writers hold `capturedImage` buffers from ARKit's pool; if the pool starves, copy the buffer (or drop when the writer queue is busy) and report it.

## Change 1 (user, 2026-12-22): the Swift port moves to Xcode
"just prep it all in xcode and let me know when i can instruct xcode to continue the work". The Swift port (A2 slices S1–S7) is written by Claude Code in Xcode, not by workers here. This machine prepares everything the Xcode session needs: the frozen config, the golden corpus, the Core ML models placed in the app's resource folder, and one ready prompt per slice (section "Xcode prompts" below). A1 stays as written here (already pushed). L2 (Lab import + compare) stays here.

## Change 2 (user, 2026-12-22): Swift only in the app
"only swift in the app, correct?" Yes: the app is Swift + Core ML models + the frozen JSON config. No OpenCV or other C/C++ library. The cv2 operations the Lab uses (INTER_AREA resize, phaseCorrelate, Farneback flow) are ported to Swift with Accelerate / vImage, following OpenCV's algorithms. Motion parity is checked against the golden values with the tolerance in device-parity.md §3 (not bit-exact).

---

# Xcode instructions

For Claude Code in Xcode. Everything you need is in the repo. Work through the steps **in order**, one step per session if you like. After each step, update the **Progress log** at the end of this file, commit with the message given, and push to `HKA26.2`. The user relays the log to the planner.

## Rules (all steps)
1. **Start every session with** `git switch HKA26.2 && git pull`, then read: this section, `common/docs/device-parity.md` (the contract), `Apple/docs/DECISIONS.md` (latest entries) and `Apple/memory/MEMORY.md`.
2. **Swift only** in the app. Use Apple frameworks only (Core ML, Accelerate, vImage, AVFoundation, ARKit, CoreMotion). No OpenCV, no C/C++ libraries, no Python on the device.
3. **The Lab's Python is the reference** (`RnD/src/engine/`, `RnD/lab/stages/`), and the golden data in `common/fixtures/parity/` is the oracle. Port behaviour; do not redesign it. If the Python and the golden data disagree, the golden data wins; note it in the log.
4. **Mirror the Python names:**
   - one Swift folder per Python package under `Apple/Models/Workflows/Live/Engine/<package>/`;
   - Swift types and functions named like the Python ones (`RunState`, `FrameState`, `Item`, `SpeechPolicy`, …);
   - a `// py: <module path>:<function>` comment above every ported function.
5. **Rule stages use `Double`** (float64), so replaying the golden inputs gives the same numbers. Use `Float` only for tensors that come from or go to Core ML.
6. **Config comes only from** `common/config/device/hkm-v26.5.22.json`. It is already copied to `Apple/Models/Workflows/Live/Resources/hkm-v26.5.22.json` and bundled (sha256 in the file). Never hardcode a constant that is in it.
7. **File placement:** all app code goes under `Apple/Models/Workflows/` (a synced folder: no pbxproj edits needed) and tests under `Apple/HackEyeTests/Parity/` (synced). If a build phase or resource rule needs a pbxproj change, make it and say so in the log.
8. **Tests:** every step adds Swift Testing tests that replay the golden data with the tolerances of device-parity.md §3. Simulator tests must pass before you commit. Device-only tests are marked and skipped on the simulator.
9. **Do not edit** `RnD/`, `common/docs/device-parity.md` or `common/fixtures/`. If something there looks wrong, stop the step and write it in the log for the planner.
10. **Concurrency:** the existing code uses default-actor isolation; new engine code is `nonisolated` value types. Keep the pipeline off the main thread.
11. **If a step runs out of context or time:** commit what passes, write exactly where you stopped in the log, and continue in the next session.

## Golden data (built by the Lab, read-only)
- **In git:** `common/fixtures/parity/<case>/`, layout in device-parity.md §2.1. Each case has `manifest.json` (window, mode `lidar` / `nolidar`, stage list, skipped attributes), `inputs/*.npy`, `stages/<stage>.jsonl`, `events.json`, `hazards.json`, plus `frames/seg/` and `frames/depth/` for the model front end. See `common/fixtures/parity/README.md`.
- **Full replay (outside git):** the same layout for 0–450 s. On the Mac it is in `~/HackEyeExtras/parity/` (the user copies it there); tests read its path from the `HACKEYE_PARITY_FULL` environment variable (set it to `~/HackEyeExtras/parity` in the test plan; skip when unset).
- **Read `common/fixtures/parity/README.md` first; it is authoritative where it differs from device-parity.md §2.1.** What the 60 MB git cap forced:
  - six cases: windows `t0003-0015`, `t0068-0080` and `t0269-0281` (12 s each), modes `lidar` and `nolidar`;
  - `nolidar` cases reuse the inputs of the `lidar` case of the same window (`inputsFrom` in the manifest);
  - `stages/*.jsonl` cover every 4th analysed frame, while `events.json` / `hazards.json` cover every frame;
  - arrays with 64 or more elements are digests;
  - repeated large values are `{"$same": "<stage>.<attr>"}`;
  - NaN / ±Inf are the strings `"NaN"`, `"Infinity"` and `"-Infinity"`;
  - LiDAR inputs are the provider's answers (`inputs/lidar/grids.npy` + `index.json`), with raw frames only for the first 4 records;
  - `frames/seg` and `frames/depth` (4 frames) exist only in `t0003-0015__lidar`;
  - skipped attributes are listed in each manifest.
- **Finding the fixtures in tests:** simulator / macOS tests read them from the repo through `#filePath` (walk up to the repo root, then `common/fixtures/parity/`). Tests that must run on the device bundle only the files they need as test resources.
- **Arrays are NPY v1:** write a small Swift NPY reader in step X2 (`HackEyeTests/Parity/NPY.swift`: header parse, `<f8 <f4 <f2 |u1 <i4 <i8`, C order).
- **Seg reference for the device check:** `~/HackEyeExtras/ref-seg/*.npz` on the Mac, used in X1.
- **Mac extras folder `~/HackEyeExtras/`** (outside the repo, copied by the user): `seg-fp16/` (fp16 seg packages, X1 only), `ref-seg/` (X1), `parity/` (full replay, X8).

## Steps

### X0: build A1 (recording additions)
Run the prompt in the section "A1: prompt for Claude Code in Xcode" above. Commit: `HKA26.2 A1: device build fixes`.

### X1: model timing on the A14 (the seg gate)
- **Models:** `Apple/Models/Workflows/Live/Resources/`: `Seg-Yolo26m-sem-HackEye26.1-48-1280x736-int8`, `…-736x1280-int8`, `Depth-HKM26.1.6-fastvit-640x352-int8`. The fp16 seg packages are in `~/HackEyeExtras/seg-fp16/` on the Mac, copied to the app's Documents for the benchmark only, like the existing `DepthCandidates` flow in `HackEyeBenchmarks.swift`.
- **Benchmark:** add `testLiveModelTimings` to `HackEyeBenchmarks`. For each package and orientation, use `.cpuAndNeuralEngine` and `.all`: 10 warm-up runs then 50 timed runs (median, p90), compile time, first-prediction time, and the compute plan (`MLComputePlan`: ops off the ANE). Also time seg + depth back to back in one frame, which is the real per-frame model cost.
- **HKM portrait:** check that the HKM package accepts 352x640 (enumerated shapes). If it doesn't, write it in the log.
- **Numeric check:** run the seg packages on the reference npz canvases (`ref-seg`). Upsample the logits 8x bilinear (`align_corners=False`), take the argmax, blank the padding, and report agreement with the npz `grid` on valid pixels.
- **Results:** write them to `Apple/memory/a14_live_models.md`.
- **Gate:** if seg int8 1280x736 has a median above 60 ms under `.cpuAndNeuralEngine`, say so prominently in the log; the planner and user decide before X2 goes on.
- **Commit:** `HKA26.2 X1: A14 timing of the live models`.

### X2: S1 front end (config, preprocessing, seg, depth, motion)
- **Python:**
  - `RnD/lab/stages/inference.py` (frame sampling, resize, the motion track);
  - `RnD/src/engine/infer/segmentation/` (`letterbox.py`, `grid.py`, `mapping.py`, `model.py`);
  - `RnD/src/engine/infer/depth/hkm.py`;
  - `RnD/lab/stages/depthcond.py` (`HkmCamera`: cond = height, pitch);
  - `RnD/src/engine/motion/` and `RnD/src/engine/egosignals/foe.py` (what the motion track feeds).
- **Build:**
  1. `Live/Config/DeviceConfig.swift`: Codable for the frozen config, plus sha256 of the canonical JSON (must equal the file's `sha256`).
  2. `Live/Inference/`:
     - letterbox and INTER_AREA area-average downscale (vImage; match OpenCV INTER_AREA, integer-ratio and fractional cases);
     - the seg model call with the upsample, argmax, padding blank and crop to the 240x135 grid;
     - the HKM depth call with the cond vector and `exp(net)·f/300`, stored at 120x68;
     - the motion track at 160x90 grey on **every** source frame: a phase correlation (vDSP FFT, Hann window, sub-pixel peak like `cv2.phaseCorrelate`) and Farneback flow for `resid` / `foe` (port OpenCV's Farneback: polynomial expansion + iterative displacement, with the parameters from the config).
  3. **Tests:**
     - config decode + sha256;
     - INTER_AREA vs `frames/seg` inputs;
     - motion vs `inputs/motion.npy` (§3 tolerance);
     - grid / depth from `frames/seg/expected.npz` and `frames/depth/` raw outputs: feed the stored raw model output through the post-processing (exact), and run the real model on the device only (seg ≥ 99.5 % cells, depth median ≤ 2 %).
- **Commit:** `HKA26.2 X2: S1 front end`.

### X3: pipeline skeleton + S2 scene
- **Python:**
  - `RnD/src/engine/pipeline/{pipeline.py,state.py,stages.py (setup, STAGES order, Stage reads/writes),glue.py,keyframe.py}`;
  - `RnD/src/engine/core/` (types, geom, groundgeom, cells, classes, clock, lens, pose, settings, distfuse, foe);
  - `RnD/src/engine/surface/`;
  - stages `surface_region`, `surface_horizon`, `egosignals_lookup`, `surface_crosswalk`.
- **Sensors:** `RnD/src/engine/egosignals/{iphone.py,imu.py,cadence.py,series.py}` turn telemetry into the sensors dict. On the device, build the same series live from CoreMotion and GPS, the same quantities and units as `iphone.extract`.
- **Build:**
  - `Live/Pipeline/` with `RunState`, `FrameState`, `Stage` (name, reads, writes, fn) and the full stage list in Python order. Stages not yet ported are no-ops for now.
  - A `GoldenReplay` test harness: it loads a case, runs frames through the pipeline, and after each stage compares the stage's `writes` with `stages/<stage>.jsonl` (canonical form as in device-parity.md §2.1: digests for big arrays, full float64).
- **Tests:** S2 stages match on every case and frame.
- **Commit:** `HKA26.2 X3: pipeline skeleton + S2 scene`.

### X4: S3 objects
- **Python:** `RnD/src/engine/detection/items.py`, `RnD/src/engine/tracking/` (match, velocity, coast, hold, relink, course), `RnD/src/engine/roles/roles.py`, `RnD/src/engine/motion/` (own, state, approach, trust).
- **Stages:** `detection`, `tracking`, `tracking_jump`, `tracking_coast`, `motion_roles`, `tracking_jump_final`, `tracking_confirm`, `tracking_unseen`.
- **Tests:** these stages match the golden data.
- **Commit:** `HKA26.2 X4: S3 objects`.

### X5: S4 metric depth + ego state
- **Python:** `RnD/src/engine/depthscale/` (anchors, scale, lidar = LiDAR fusion, nolidar = no-LiDAR curve + farCurve), `RnD/src/engine/egostate/ego.py`, `RnD/src/engine/gait/`, `RnD/src/engine/groundfuse/`, `RnD/src/engine/position/` (only what the default `legacy` pose path uses), `RnD/lab/stages/collision.py` (`lidar_provider`: how LiDAR frames are matched to analysed frames).
- **LiDAR on the device:** the depth from the synced `AVDepthData` (or `sceneDepth` in ARKit mode), with the same conversion as the provider.
- **Stages:** `depthscale`, `egostate`, `keyframe_propagate`, `depthscale_report`, `keyframe_hold`.
- **Tests:** these stages match on both modes (`lidar` and `nolidar`).
- **Commit:** `HKA26.2 X5: S4 metric depth + ego state`.

### X6: S5 world map + world tracks
- **Python:** `RnD/src/engine/worldmap/` (map, fusion, observer, pose, source, staticmap, blocked, faceedge, traffic, helpers, config), `RnD/src/engine/memory/world.py`, `RnD/src/engine/worldtracks/tracks.py` (rule model only).
- **Stages:** `worldmap_step`, `worldmap_keeps`, `memory`, `worldtracks`, `egostate_pathchange`.
- **Tests:** these stages match, with world-map arrays compared by digest.
- **Performance:** also time `worldmap_step` on the device, because it is the heaviest rule stage in the Lab.
- **Commit:** `HKA26.2 X6: S5 world map`.

### X7: S6 speech + beeps, and audio
- **Python:** `RnD/src/engine/speech/` (policy, text, context, walls, movers), `RnD/src/engine/sounds/tones.py`, `RnD/src/engine/output/hazards.py` (what the speech reads), stages `speech_passing`, `speech`, `sounds_beeps`, `output_frame`, `finish`.
- **Event parity:** replaying a case must produce `events.json` exactly (text, order, role, label, kind, counts, `t`) and `hazards.json` within §3.
- **Audio** (`Live/Audio/`):
  - speech through `Speaker.swift` (AVSpeechSynthesizer, assistive settings), with the queueing and interruption rules the Lab's speech policy implies;
  - tones from an AVAudioEngine source node: sine at `frequencyHz`, `durationSeconds`, `gain`, stereo `pan`, the `chirp` sweep, and the repeat intervals of the tone table. The audio session category is playback, mixing with others, and ducking others while speaking.
  - Record `spokenT` / `playedT`.
- **Tests:** events parity on every case, and tone buffer generation (frequency, length, pan).
- **Commit:** `HKA26.2 X7: S6 speech + beeps + audio`.

### X8: S7 live runtime, sidecars, full replay
1. **`LiveWorkflow`** (a `FeedWorkflow` in `FeedWorkflowHub`):
   - free-running scheduler: the latest frame wins and frames are dropped while busy;
   - motion on every source frame;
   - analysed frames run the front end and then the stages;
   - audio out.
   - Settings toggle **"Live guidance"** on the main menu, on by default once this step passes. It runs with or without Capture feed.
2. **When recording**, feed the A1 sink (`LiveRecordingSink`):
   - a timings `header` (config sha256, models, compute units, stage list);
   - one timings `frame` line per analysed frame, with per-stage ms (`seg`, `depth`, `motion`, `preprocess`, every stage name, `audio`), `queueMs`, `droppedSince` and `thermal`;
   - `motion` lines;
   - live `speech` / `tone` / `beeps` lines;
   - `end` lines.
   This must work in ARKit mode too (frames from `capturedImage`, LiDAR from `sceneDepth`).
3. **Full replay test** (`HACKEYE_PARITY_FULL`): 0–450 s through the whole Swift pipeline from the golden inputs must reproduce `events.json` exactly (both modes). This runs on the Mac (macOS test destination or simulator); report the run time.
4. **Commit:** `HKA26.2 X8: live runtime + sidecars`.

### X9: field test
On the iPhone 12 Pro Max, chest mount, outdoors, three walks of about 5 minutes each:
1. Capture feed on, ARKit off, Live guidance on.
2. Capture feed on, ARKit on, Live guidance on.
3. Live guidance only, no recording. Listen, and note in the log anything that sounds wrong.

Copy walks 1 and 2 off the device. The user moves them by SFTP to `~/media/hackeye/iphone/`.

From the timings `end` lines, report:
- fps reached;
- per-stage p50 / p90;
- the top 5 stages by cost;
- thermal at the end;
- battery drop.

**Commit:** `HKA26.2 X9: field test notes`, updating the log and `Apple/memory/`.

## Progress log
(Xcode: add one dated entry per step: step, result, commit, numbers, open problems, questions for the planner.)

- 2026-12-22 (planner): instructions written. Prepared on Linux: frozen config (sha256 959c20a6…), golden corpus (6 cases, 55 MB; full replay 347 MB in ~/media/hackeye/parity, both bit-exact against the Lab run), seg + depth int8 models in Live/Resources, A1 recording code (not yet built). Start at X0.
- 2026-12-22 (Xcode, X0): A1 built for the iPhone 12 Pro Max on the first try: **no compile errors, no fixes**, no new warnings (the 21 warnings are all in files HKA26.2 did not touch: `Cameras/Meta/Camera.meta.swift` isolated conformances, `Views/Camera/Camera.view.swift` `UIScreen.main`). HackEyeTests on the iPhone 17 simulator (iOS 26.3.1): **82 / 82 passed** (all ARKitRecordTests and SidecarTests included). No commit for X0 (no code changed). **Open:** A1 prompt steps 3-4 (two 30 s device recordings, ARKit off / on, and their file checks) wait for the user to walk with the phone.
- 2026-12-22 (Xcode, X1): `HackEyeBenchmarks/LiveModelBenchmarks.swift` (`testLiveModelTimings`, `testLiveSegAgreement`). **Gate passed:** seg int8 1280x736 median 26.56 ms (p90 27.22) on `.cpuAndNeuralEngine`, 736x1280 27.81 ms; both 100 % ANE (185 ops). Depth HKM26.1.6 int8 5.46 ms (`.cpuAndNeuralEngine`; `.all` is slower, 7.61 ms, p90 11.18: the 4 `cond` ops go to the GPU). Seg + depth back to back 32.4 ms landscape / 34.1 ms portrait. HKM accepts 352x640 (enumerated). Seg numeric check against the Lab's raw argmax on the parity frames (`t0003-0015__lidar/frames/seg`): 99.917 % of valid pixels. Details: `Apple/memory/a14_live_models.md`. **Open:** `~/HackEyeExtras/` is not on the Mac yet, so there are no fp16 seg timings and no `ref-seg` npz check; the tests pick them up from the app's Documents once staged (commands in the memory file). Recommendation for the planner: ship the int8 seg packages on `.cpuAndNeuralEngine` for both models.
- 2026-12-22 (planner, review of X0 + X1): accepted.
  - **Decision:** ship seg int8 (both orientations) and HKM int8, both on `.cpuAndNeuralEngine`; fp16 is not needed (int8 is fully on the ANE at 26.6 ms, and 99.92 % agreement with the Lab).
  - **Model budget:** about 32–34 ms per analysed frame, leaving room for the rule stages under the 100 ms (10 fps) target.
  - **Next:** continue with X2. The X0 device recordings (A1 steps 3–4) wait for a walk; X1's fp16 / ref-seg extras are optional now.
  - **Lab side:** v26.5.22 shipped (app sidecar import, app-vs-Lab compare, cost view; E2E 119 / 119).
- 2026-12-23 (Xcode, X2): S1 front end. App code: `Live/Config/` (`JSONValue`: number tokens kept as written, Python canonical form + sha256; `DeviceConfig`: typed `inference`, `collision` / `worldmap` / `sounds` as JSON trees), `Live/Inference/` (`Raster`: INTER_AREA fast + general, INTER_NEAREST, INTER_LINEAR float, RGB2GRAY, GaussianBlur, Sobel; `SegFrontEnd`: letterbox, upsample + argmax, padding -> `nature sky`, crop, nearest grid, `SegModel`; `HkmDepth` + `HkmDepthModel`; `HkmCamera` (depthcond); `PhaseCorrelate`; `Farneback`; `MotionTrack` + `ResidualFlowTrack`), `Live/Engine/core/Foe.swift`, `Live/Engine/egosignals/Imu.swift` (`gravity_angles_device`, `np.interp`). Tests: `HackEyeTests/Parity/` (`NPY.swift`: NPY + deflated NPZ reader; `S1FrontEndTests`, 19 tests) and `LiveModelBenchmarks.testLiveFrontEndOnDevice`. **Results:** simulator 101 / 101 (82 old + 19 new). Exact vs the corpus: config sha256, seg grid from the Lab's argmax (4 frames), cond vectors (float32, as torch), stored float16 depth, `HkmCamera` fx / fy / height / pitch; metres within 1e-6. Device: seg grid 99.84-99.94 % cells, depth median 0.64-0.76 % / p95 2.2-3.2 % (`Apple/memory/a14_live_models.md`). **For the planner:**
  1. **The corpus has no motion source frames** (`inputs/motion.npy` holds only dx, dy, resid, foe) and no 4K source frames, so the motion port and the 4K INTER_AREA could not be checked against the Lab directly. Instead `Parity/Tools/make_s1_refs.py` (Mac venv, OpenCV 4.14 + the Lab's own `engine.infer.egoflow.flow`) writes `Parity/Fixtures/s1_refs.npz` (3 MB) from the corpus frames and a synthetic pattern: gray exact, INTER_AREA integer ratios exact, phase correlation within 0.05 px, Farneback flow within 0.01 px, resid / foe within 2 %, a 12-frame motion track within the contract. If the Lab can add ~10 consecutive 160x90 gray source frames + their motion rows to a case (`frames/motion/`), the check becomes a real Lab one. Which OpenCV version does the rnd image run (requirements say `>= 4.10`)?
  2. OpenCV details the port follows (taken from the 4.x source, not memory): RGB2GRAY is 15-bit fixed point `(9798 R + 19235 G + 3735 B + 16384) >> 15`; Farneback's border table is `{0.14, 0.14, 0.4472, 0.4472, 0.4472}` and the matrices are updated once per iteration (no stripes).
  3. Fractional INTER_AREA (e.g. the depth input 360 -> 352 rows) differs from the Mac's arm64 cv2 wheel by 1 grey level on 0.015 % of values; a plain float emulation of OpenCV's `ResizeArea_Invoker` matches the port exactly, so it is the wheel's arm64 path. Within the contract (1 grey level).
  4. Not ported in S1: the accelerometer pitch fallback (`HkmCamera` without `grav`; the phone always records `grav`) and the GoPro bilinear letterbox. No performance work yet: the CPU front end (4K -> 1280x720 area, motion every source frame) needs optimising in X8.
- 2026-12-23 (Xcode, X3): pipeline skeleton + S2 scene. App code: `Live/Pipeline/` (`State.swift`: `RunState` / `FrameState`, the fields through S2; `Stages.swift`: `Stage`, the 26-stage registry **generated from the Python `STAGES`** (names, reads, writes, config sections; a test keeps them equal to the manifest), `setup` (all of it that S2 reads: settings, mobile height prior, cells conversion, lens, anchor mode, gd / item lens, no-IMU keys, motion + sensor series, heading / cadence / stationary sources, GPS step length, walking frame incl. FOE and GPS yaw, horizon source), the 4 S2 stages, the others no-ops marked with their step; `Pipeline.swift`; `RunInputs.swift`: `source_lens`, the nolidar override), `Live/Engine/core/` (`NumPy` helpers with numpy semantics: pairwise mean, percentile, unwrap, interp, arange; `Lens`, `Cells`, `Classes`, `Settings` (`resolve_settings`, `mobile_height_prior`), `Geom` (focal, ground_visible_from_m, Geometry, Region)), `Live/Engine/surface/Surface.swift` (walking region with 4-connected labelling, smooth bounds, seed share, map surface group, estimate_horizon, HorizonGravity / HorizonAbsolute, Crosswalk / Surface trackers), `Live/Engine/egosignals/` (`Cadence` (rfft as a cached DFT), `Imu` (whole module), `Series` (motion / sensor series, sensor heading, gps_at, walking_yaw_foe), `Sensors`), `Live/Engine/gait/Scale.swift` (`GpsSpeedScale`), `Live/Engine/speech/Policy.swift` (skeleton: records `surface_adopted` for X7). `JSONValue` objects now keep key order (Python dict order decides ties, e.g. surface groups). Tests (`HackEyeTests/Parity/`): `GoldenReplay.swift` (case loader as `pipeline_args`, canonical values, digest / `$same` comparison, §3 tolerances; sha256 required for bool / int digests), `S2SceneTests` (registry, setup, the 4 stages on **all 6 cases**, a negative control that must fail, and the full series behind the digests element by element against `Parity/Fixtures/s2_refs.npz` from `Parity/Tools/make_s2_refs.py`). **Results:** simulator 116 / 116 (+9 device-only skipped); every S2 write matches on every dumped frame of every case. **For the planner:**
  1. The Lab's Python runs on the Mac (temp venv, numpy 2.5 / scipy 1.18): `parity_golden.verify` differs from the corpus only in the last bits of floats (libm), so the Mac replay is usable as a full-precision oracle; X4+ use it the same way for values the corpus keeps as digests.
  2. `egosignals_lookup.ground_visible` is checked on the nolidar cases only: on a lidar run it uses the LiDAR ground-plane height (`LidarDepth`, S4) once measured; X5 adds it back.
  3. `_traffic_region` passes the region through until the world map exists (X6); in the corpus it never changes a region (0 of 432 calls, measured).
  4. Not ported, unreachable with the frozen config (each guarded by a precondition or a comment): `ego.poseSource` fused, `keyframeEvery` > 1, `calibration.noGps` keys, fisheye paths. Diagnostics left out of `walking_yaw_foe` info: harness shifts / segments (offline). The live sensors builder (`iphone.extract` from CoreMotion / GPS) moves to X8 with the live runtime: the replay takes the corpus's sensors dict, and the builder has nothing to be checked against before the live loop exists.
- 2026-12-23 (Xcode, X4/X5 part 1): **ported in pipeline order, not step order.** The Lab's frame loop interleaves S3, S4 and S5: `detection` -> `tracking` -> `depthscale` (S4) -> `tracking_jump` -> `egostate` (S4) -> `keyframe_propagate` -> `depthscale_report` -> `worldmap_step` (S5) -> `keyframe_hold` -> `tracking_coast` -> `motion_roles` -> ... Each stage reads what the earlier ones wrote, so X4 / X5 / X6 are committed in parts that follow the loop. This part covers everything before `worldmap_step`. App code (`Live/Engine/`):
  - `core/`: `Types` (`Item`, `Track`, `ItemBox`, `Clock`), `Rng` (legacy numpy `RandomState` / MT19937: `choice`, `randint`), `NDImage` (scipy `label` / `find_objects` / cross dilation, `find_peaks`, `OrderedMap` = Python dict order, numpy float16 pairwise sums / median), `Geom` (+ `GroundGeom`, `FrameGeo`);
  - `detection/Items` (`detect_items`, `split_people`, `tree_trunk`), `tracking/Tracking` (match, relink, closing), `depthscale/Depthscale` (plane anchor RANSAC, `NoLidar` curves, item depth, ground check, `DepthScale`), `depthscale/Lidar` (`LidarDepth`: float32 ratio median, `prefer_raw`, float16 fusion, the ground-plane fit with `randint(seed 7)`; NEP 50 float32 arithmetic kept), `motion/Motion` (`OwnMotion` advance, `Ego`, gait `Scale`, role predicates; `MoverTrust` / `RobustMover` are stubs until `motion_roles`).
  - `Pipeline/`: the stages `detection`, `tracking`, `depthscale`, `tracking_jump`, `egostate`, `keyframe_propagate`, `keyframe_hold`, `depthscale_report`, plus the S4 setup (LiDAR, anchor, curves, ego, gait, mover, jump config, track ids). `PipelineInputs.lidar` feeds the LiDAR grid per frame.
  - Tests: `ObjectCanon` (items / tracks as their dataclass dicts), `StoredLidar` (the case's `index.json` + `grids.npy`), `S3ObjectsTests` (legacy RNG, `find_peaks`, the six stages on **all 6 cases**). S2 now also checks `ground_visible` on the lidar cases (it uses the LiDAR height).
  - **Results:** simulator 124 / 124 (+9 device-only skipped). Items, distances, the depth map, depth / scale / ego values match on every dumped frame.
  - **Temporary exclusions** (`S3ObjectsTests.laterTrackState`): the track table and what follows from it (`tracking.tracks` / `tr` / `matches` / `next_id` / `tid`, `depthscale.tr` / `raw_c` / `d_use`, `tracking_jump.tr`). The later stages (`tracking_coast`, `motion_roles`, `tracking_confirm`, `tracking_unseen`) write roles, flags, memory ids and drop tracks. Without them Swift keeps tracks the Lab dropped, and on t0068 a few items match them (`d_use` drifts by up to 2 m on one lidar frame). These exclusions are removed when those stages land.
  - Not ported, unreachable with the frozen config (each a precondition): `gd_on` / `_ground_depth_distance`, `objectFactor` != 1 (`object_correct`), `planeTrack`, non-plane anchors, `keyframeEvery` > 1, `lane_part_item` (`laneBaseClasses` is emptied by `staticSource: map`).
- 2026-12-24 (Xcode, X6 part 1: `worldmap_step`): the online world map, ported in full. App code (`Live/Engine/worldmap/`):
  - `Observer` (inverse ground projection through the lens ground geometry, object bases with the run-depth median, face ground contact + occluded-face ratio, face smoothing, joined thick faces, free rays, hidden cells behind occluders with the `hiddenBandM` band);
  - `Fusion` (float32 votes as numpy: confronted add with `conflictFactor` / `voteCap`, stale-object clearing, hidden-surface cuts, recentring, snapshot with `objectWinShare`) + `Traffic` (deposits, strip inference with 8-connected scipy dilation / label, replaceable cells, packed layer);
  - `WorldMap` (`DeadReckoner`, `PoseTracker`, pose alignment against the map, dead reckoning with the accumulated correction);
  - `StaticMap` (footprints, regions, ghosts, corridor readout, inside-solid snap, `blocked_ahead`), `FaceEdge` (RANSAC wall lines with numpy `default_rng` = PCG64 + SeedSequence, Lemire bounded ints, Floyd `choice`; local orientation with scipy's exact `uniform_filter` running sum), `map_source`.
  - `core/Rng`: `PCG64Generator` (checked against numpy: state, `integers`, `choice`). `NP.arange` now fills like numpy (`start + i * delta` with fma, `delta = (start + step) - start`).
  - **Results:** `worldmap_step` writes `frame_in`, `corridor_out` and `g` match on every dumped frame of **all 6 cases** (the map, pose alignment and snapshot agree with the Lab). Simulator: all parity suites pass.
  - **Temporary exclusion:** `worldmap_step.seen_now` (track ids; they follow `next_id`, which drifts until `tracking_unseen` lands). `map_source` reads the world tracks through `RunState.wtOn` / `wtTrusted`, set when `worldtracks` is ported.
  - Not ported, unreachable with the frozen config (preconditions): `lateralModel` lens / the pinhole level path, `useHorizon` false (depth surfaces), the per-base distance fusion (`objectDistance` != depth), `gapCloseM` > 0, `decay` time. The live map uses every surface / object class as a vote layer (equal to the run's present classes: empty layers never win).
