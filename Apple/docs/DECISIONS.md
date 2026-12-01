# HackEye iOS — decision log

One entry per version: what prompted it, the decisions made with the user, the implementation choices and deviations workers made, known limitations, and the measured result. Same approach as the Lab's [`RnD/docs/DECISIONS.md`](../../RnD/docs/DECISIONS.md); this file covers `Apple/`.

**How we work** (user decisions, standing):
- **Versioning:** `v<YY>.<major>.<minor>`, minor dropped when 0, as in the Lab. `MARKETING_VERSION` of the app target carries the version.
- **Roles:** the main session (Opus) plans, writes contracts, reviews and verifies. Implementation is done by Sonnet and Haiku subagent workers; every plan names them.
- **Planning first:** features are planned and approved before being built. Plans are kept in [`plans/`](plans/).
- **Usage limits** (user rule, 2026-11-30): when workers or the session hit the usage limit, wait for the reset and continue as planned; don't change the approach or ask.
- **Lab hand-over:** questions and findings for the Lab side go into [`../memory/`](../memory/); the user relays them.

---

## v26.1 — cleanup for the rebuild (commit `c5dbf44`)
**Prompt.** "This will be HackEye 26.1": remove bus detection completely, including the model, and the current debug approach; then remove segmentation and `YOLOModel.parseDetections` / `BoxOrigin`, "to be rebuilt under new specs".

**Decisions with the user:**
- **Bus detection removed:** `yolo26sINT8512x896`, `BusDetector`, `BusTracker`, both Flows, `BusApproachTracker`, the spoken bus announcements.
- **Debug approach removed:** `DebugFrameSaver` (`SaveMov.swift`), every `DevDebug` block and the build flag, and the `HackEye-cli` target. Offline debugging moves to Lab recordings.
- **Segmentation removed** (Cityscapes `SafetySegmentation`), but the `yolo26s-semINT8512x896` model stays in `HackEyeBenchmarks/` as the timing baseline for the v26.4.2 student ("if it was related to the benchmarks then my mistake, keep it").
- **Version:** `MARKETING_VERSION = 26.1`.

**Result.** The app ships no models; `CameraViewModel.processFrame` is an empty frame sink. Kept: `WorkflowEngine` (unused), `ImageLetterboxer` (used by the benchmarks), `Speaker` (unused).

**Known / possible issues.**
- `README.md` still lists the Bus feature.
- The Lab spec (section 8) says to keep `DebugFrameSaver`; it is gone. To tell the Lab with v26.1.1.

## v26.1.1 — capture feed for Lab recordings (not committed yet; device-tested indoors 2026-11-30)
**Prompt.** "On the main menu add an on/off switch on top with title 'capture feed'": a new workflow that runs in parallel with other workflows (for now the only working one), recording the feed the way the Lab needs it ([`common/docs/iphone-recording.md`](../../common/docs/iphone-recording.md) v1). iPhone cameras detect and handle orientation from the device orientation. Plan: [`plans/v26.1.1.md`](plans/v26.1.1.md).

**Decisions with the user:**
- **All listed iPhone lenses record** (Wide, Ultra Wide, Telephoto); the header names the device type.
- **LiDAR always, when present:** "always included when lidar is present". The Wide camera on a LiDAR iPhone runs as `builtInLiDARDepthCamera` while Capture feed is on. No LiDAR toggle.
- **Meta glasses record too:** `.mov` + phone telemetry, an extension of the spec.
- **Mount settings under the switch** (Location, Side, Height), saved between launches.
- **Recordings go where the old debug saver wrote** (`Documents/HackEye/<name>/`), "easier to use".
- **Usage limits:** wait for the reset and continue as planned (standing rule, above).

**Implementation.**
- **Contracts (Opus):** `Models/Workflows/FeedWorkflow.swift`: `CameraEvent` (frame / drop / interruption / orientationChanged), `CameraFrame` (sample buffer, host time, synced depth, lens position), `CameraCaptureInfo`, `VideoOrientation` (UIDeviceOrientation names), `HostClock`, the `FeedWorkflow` protocol and `FeedWorkflowHub`. `Camera.connect(events:)` replaces the CIImage callback; `captureInfo()` and `setOrientationLocked(_:)` are new. `Models/Workflows/` is a file-system-synchronised folder.
- **W1 (Sonnet), iPhone camera:** largest 16:9 format at 30 fps (LiDAR: largest with Float16 depth), fps locked, stabilisation off, zoom 1.0, HDR off, sRGB, continuous AF with far restriction, intrinsic matrix delivery. `RotationCoordinator` drives the rotation live; locked for a recording. Depth through `AVCaptureDataOutputSynchronizer`, unfiltered, depth connection kept at 0°. Interruptions and drops reported. Deviation: `sessionPreset = .inputPriority`, needed to keep the chosen format.
- **W2 (Sonnet), writers:** `VideoFileWriter` (HEVC, retimed to host time, 2 s fragments, passthrough for compressed glasses frames), `TelemetryWriter` (lines held until the header, flushed every 0.5 s), `LidarFileWriter` (spec section 5 layout), `DepthMapRotation`, `SampleBufferMetadata` (exposure, ISO, `K`, `LensCalibration`).
- **W3 (Haiku), sensors:** `MotionRecorder` (device motion 100 Hz, raw fallback), `LocationRecorder`, `DeviceEventMonitor` (thermal), `DeviceInfo`.
- **W4 (Haiku):** `RecordingNamer` (per-source counter, never overwrites), the main menu switch and settings with VoiceOver hints, location and motion usage strings.
- **W5 (Sonnet):** `CaptureFeedWorkflow` (one serial queue; header once a frame is written and the LiDAR calibration is known, at the latest after 30 frames; every 2nd depth frame; a LiDAR failure keeps the video), Meta `captureInfo` and every frame delivered (frame gate removed), `CameraViewModel` start / stop / lost-camera / background wiring.
- **W6 (Haiku):** 48 Swift Testing tests (telemetry lines, LiDAR bytes, rotation, orientation, naming, settings, hub).
- **Opus review fixes:** a failed video writer no longer deletes the partial `.mov` (its fragments stay readable); the camera state observer no longer ends a recording on `.starting`; `lensPosition` added to the frame contract for the spec's `lensPos`.

**Device test 1 (indoor, 4 Wide/LiDAR recordings, one per orientation).** Spec checks passed (frame lines = `.mov` frames, 30 fps, imu 99.5 Hz, gps indoors, LiDAR 15 Hz parsing to the last byte, `K` in upright pixels and matching the LiDAR calibration, host clocks). One bug: a recording started in landscapeRight was saved portrait (the rotation coordinator reported 0.58 s after Start). W1 fixed it by also tracking `UIDevice` orientation.

**Change 1 (user): a new file at every orientation change.** "Stop video every time it changes rotation position ... stop and start", so no information is lost or saved wrong even if more videos are created. The lock went away; every frame carries its orientation; the workflow writes one linked part per orientation (`segment` in the header). Overrides spec section 1 ("never split").

**Device test 2.** Splitting worked (5 linked parts, all upright), but frames were lost: each runtime change of `videoRotationAngle` stalled capture about 0.57 s, and creating the 4K encoder on the first frame dropped 1.8 s.

**Change 2 (Opus): software rotation, parts prepared ahead.** The camera stays at its native orientation for the whole session; the writer rotates each frame (`VTPixelRotationSession`) into the part's orientation; the first part's encoder starts at Start and the next part is prepared on a separate queue while frames keep going into the current one. `K` is rotated exactly (no heuristic). Opus fixed one compile error (VideoToolbox call labels).

**Device test 3 (40 s, 0° / 90° / 180° / 270°).** 4 linked parts, 1488 frames, **0 drops**, every part boundary exactly one frame interval (33 ms), longest gap anywhere 33 ms, each switch within a frame of the turn. All parts upright, depth aligned, video `K` equals the scaled LiDAR calibration. Ending by going to the background finished the files cleanly.

**Verified.** Build clean (no new warnings), 52 / 52 unit + UI tests on the simulator (4 benchmarks skip off-device), device tests above.

**Known / possible issues (need the device test, spec section 7).**
- Not yet tested: Ultra Wide / Telephoto, Meta glasses, outdoors (GPS quality), a long walk (heat, file size about 300 MB/min at 4K).
- No synthetic-frame test of the workflow (device tests cover it).
- Meta: compressed buffers written with DTS = PTS (assumes no B-frames); `uniqueID` from the SDK's device selector.
- No per-pixel LiDAR confidence from AVFoundation (`hasConfidence = 0`).
- The app going to the background ends the recording (iPhone cameras can't run there; no background location).
