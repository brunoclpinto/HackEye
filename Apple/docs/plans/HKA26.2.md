# HKA26.2: on-device Lab-parity workflow, ARKit recording, timing + live-output sidecars

Status: approved 2026-12-22, branch HKA26.2, workers Sonnet (Opus plans/reviews). Contract: common/docs/device-parity.md.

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
