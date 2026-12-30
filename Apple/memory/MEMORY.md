# HackEye iOS Project Memory

## Xcode implementation rules (user, 2026-12-30: standing for every milestone)
1. **Full development, with light testing on the simulators.** Build, plus the unit and parity suites a step touches, on the simulator. No device runs during development.
2. **The whole plan in one go.** Run every step of the plan back to back, without stopping for approval between steps. Stop only for a real blocker that needs the user.
3. **Full test and deep corrections at the end, on the device.** When development is done, ask the user for the device session: the full suites on the A14, the device checks and the walks. Then make the deep corrections from the results.

Current plan: `docs/plans/HKA26.5.md` (branch `HKL26.7`).

## Project Overview
iOS camera-based computer vision app to help visually impaired users perceive their surroundings. The perception pipeline is being rebuilt under new specs (v26.4 perception student: seg + metric depth, see `memory/a14_student_benchmark.md`).
Version **HackEye 26.1** (`MARKETING_VERSION = 26.1`, branch `HK26.1`, since merged into main and deleted; new branches are `HKA<YY>.<major>`): bus detection (model, detector, tracker, flows, `BusApproachTracker`), the `DevDebug` frame saver (`SaveMov.swift` / `DebugFrameSaver`), the `HackEye-cli` target, and the Cityscapes safety segmentation (`SafetySegmentation.swift`, `YOLOModel.parseDetections`) were removed; the `yolo26s-semINT8512x896` model moved to `HackEyeBenchmarks/` as the timing baseline for the student. `CameraViewModel.processFrame` is an empty frame sink until the new pipeline lands. Offline debugging moves to Lab recordings (see In-progress work).
Working directory: `/Users/brunopinto/Repos/HackEye/Apple`

## Key Architecture

### Layers
- **Camera layer**: Protocol-driven actor-based abstraction (`Cameras/`)
  - `CameraManager` → `CameraController` → `Camera` (Actor protocol, `Cameras/Camera.swift`)
  - iPhone backend: `CameraIphone` (`Cameras/iPhone/`, AVCaptureSession, YUV420, CIImage output)
  - Meta backend: `CameraMeta` (`Cameras/Meta/`, MWDATCore/Wearables SDK) — implemented, including a `CameraMetaRegistration` pairing flow surfaced in the UI
- **WorkflowEngine** (`Models/WorkflowEngine/`): `Flow` protocol, `AnyFlow`, `WorkflowManager` (TaskGroup-based concurrent/serial runner), `WorkflowGraph`, `WorkflowOutput` — this engine is fully built but **currently unused**; nothing in the codebase calls `WorkflowManager` or `WorkflowGraph` yet. Treat it as scaffolding for a future multi-flow pipeline, not as active infrastructure.
- **Domain** (`Models/Domain/`): `YOLOModel` (CoreML load + single-output predict), `ImageLetterboxer` (also used by `HackEyeBenchmarks`)
- **Helpers**: `Speaker.swift` (TTS, currently unused since bus announcements were removed)
- **Views**: SwiftUI MVVM — `MainView`/`MainViewModel` (camera list) → `CameraView`/`CameraViewModel` (per-frame processing + state machine)

### Key Types
- `YOLOModel`: CoreML model wrapper (load from bundle/URL, predict on a pixel buffer, returns the first MLMultiArray output)

### Concurrency Model
- Swift actors throughout (`CameraManager`, `CameraController`, `Camera` conformers)
- `AsyncStream` for camera state updates, consumed in `CameraViewModel.startObservingState()`
- `TaskGroup` for parallel camera loading (`MainViewModel.snapshotCameras`) and inside `WorkflowManager.runConcurrent` (currently unused, see above)
- CIContext on `global(qos: .userInitiated)` for GPU rendering (`ImageLetterboxer`)

## Commit Conventions
- Title: 50 chars max, imperative mood, no period
- Description: what changed, why, what was deliberately left unchanged
- Never commit if project does not build

## Dependencies
- Apple: CoreML, Vision, AVFoundation, CoreImage, Metal, Photos, SwiftUI
- Third-party: Meta Wearables SDK (MWDATCore), currently on 0.6.0, used by `Cameras/Meta/`

## Important File Paths
- Unused engine scaffolding: `Models/WorkflowEngine/` (Flow, WorkflowGraph, WorkflowManager, WorkflowOutput)
- App entry: `HackEye/HackEyeApp.swift`
- Main view: `Views/Main/Main.view.swift` + `Main.view.model.swift`
- Camera view: `Views/Camera/Camera.view.swift` + `Camera.view.model.swift`
- iPhone camera: `Cameras/iPhone/Camera.iphone.swift`
- Meta camera: `Cameras/Meta/Camera.meta.swift`, `Camera.registration.meta.swift`
- Xcode project: `HackEye.xcodeproj/project.pbxproj`

## In-progress work
- **Plans and decisions:** `docs/DECISIONS.md` (one entry per version) and `docs/plans/` (one plan per version), as in the Lab. Next: `docs/plans/v26.1.1.md` capture feed (status in the file).
- **Capture feed (v26.1.1, built 2026-11-30, device test pending):** implements the Lab recording format below. Notes for the Lab (deviations, file location, pending checks): `memory/capture_feed_lab_notes.md`. Code: `Models/Workflows/` (`FeedWorkflow.swift` contracts, `CaptureFeed/`).
- **Lab recording format (user request 2026-11-29):** `common/docs/iphone-recording.md` — what the HackEye Lab needs from a walk recorded with this app: upright HEVC `.mov` (physical wide camera, stabilisation off, fixed 30 fps), `<name>.telemetry.jsonl` (header, per-frame intrinsics/exposure, CoreMotion 100 Hz, every CLLocation, events, all on host time) and an optional `<name>.lidar.bin` (builtInLiDARDepthCamera, unfiltered Float16 metres + confidence, app toggle). Read it in full before touching the camera/recording code; start with its section 7 (30 s test recordings) and report device format findings back into this folder.
- **HKA26.2 A1 (written 2026-12-22 on Linux):** ARKit recording mode (`captureFeed.arkit`, `Models/Workflows/ARKit/`) and timings / live sidecars (`Models/Workflows/Live/Sidecars/`, `LiveRecordingSink`). Built in Xcode 2026-12-22 with no fixes and no new warnings; 82/82 unit tests pass on the simulator; the device recordings (A1 prompt steps 3-4) are still owed. See `docs/DECISIONS.md` (HKA26.2 A1) and `docs/plans/HKA26.2.md` (Xcode instructions + Progress log).
- **HKA26.2 X1 (2026-12-22):** A14 timing of the live models: seg int8 1280x736 26.6 ms median on `.cpuAndNeuralEngine` (gate 60 ms passed), seg + depth 32.4 ms, HKM takes 352x640, seg agrees 99.92 % with the Lab. fp16 seg rows pending `~/HackEyeExtras/`. `memory/a14_live_models.md`.
- **HKA26.2 X2 (2026-12-23):** S1 front end in `Models/Workflows/Live/{Config,Inference,Engine}` (Swift ports of the Lab's letterbox / seg grid / HKM depth / motion track incl. OpenCV INTER_AREA, phaseCorrelate, Farneback); parity tests in `HackEyeTests/Parity/`, OpenCV references made on the Mac by `Parity/Tools/make_s1_refs.py` (temp venv `/tmp/hkcv`).
- **HKA26.2 X3-X9 (to 2026-12-27):** the Lab v26.5.22 pipeline runs live on the phone (`Models/Workflows/Live/`, `LiveWorkflow`, the main-menu switch "Live guidance"). The parity suites run on the phone too: the fixtures are bundled into the test bundle. The phone takes precedence over the Lab for live-only code: hardware front end, ARKit pose. Work-resolution recording is on by default. Notes for the Lab, measurements and the stale contract lines: `memory/hka26_2_lab_handover.md`.
- A14 benchmark of the v26.4.2 perception student (`HackEyeBenchmarks` target, uncommitted, not wired into the app): timings done, real-frame sanity check pending on recorded street footage. Results, decisions, next steps and how to resume: `memory/a14_student_benchmark.md`.
- A14 timing of the HKM26.1 D4 depth candidates (branch `HKA26.1-d4-timing`, 2026-12-21): `testDepthCandidateTimings` / `testDepthCandidateTimingsCPUAndANE` read the packages from the app's `Documents/DepthCandidates/` (the repo copy is git-ignored and excluded from the target file by file in the pbxproj). Run 2 (trained HKM26.1.5 FastViT) passes the budget at 1280x736 only just (.all median 23.6-24.6 ms, limit 25), and the GPU round trip remains (image `add`, cond `cast` / `reshape` / one `conv`). Results, ANE fallbacks, Core ML parity and the user's resolution concerns: `memory/a14_depth_candidates.md`.
- **HKA26.5 (2026-12-30, branch HKL26.7):** 26.5.0-26.5.5 developed (v26.7.0 config + live-path golden harness `LiveReplay`, stage-record LiDAR block, timings `runner` line + `sensorCut`, stage writer capacity 16). Two golden differences are Lab-owned (hand-over note). Device phase owed.
- **HKA26.3 (2026-12-28):** A0.1-A0.7, A1.1-A1.4 and A2 committed on `HKA26.3`; the v26.6.11 config is a provisional local export, and the Lab owes the re-export, the golden re-capture and the walk golden (then A1.5). Notes: `memory/hka26_3_lab_handover.md`.
