# HackEye iOS — decision log

One entry per version: what prompted it, the decisions made with the user, the implementation choices and deviations workers made, known limitations, and the measured result. Same approach as the Lab's [`RnD/docs/DECISIONS.md`](../../RnD/docs/DECISIONS.md); this file covers `Apple/`.

**How we work** (user decisions, standing):
- **Versioning:** `v<YY>.<major>.<minor>`, minor dropped when 0, as in the Lab. `MARKETING_VERSION` of the app target carries the version. Rule (user, 2026-12-28): it matches the git milestone (`HKA26.3` → `26.3`), set in the milestone's first commit. Missed at HKA26.2: the app stayed 26.1 (fixed in HKA26.3).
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

## HKA26.2 A1 — ARKit recording mode and recording sidecars (written on Linux, not built yet)
**Prompt.** The user wants the Lab default workflow on the phone (audio only), an ARKit on/off switch shown only while recording is on, a JSON with the workflow's per-step timings, and a JSON with the live speech and beeps (plan `plans/HKA26.2.md`, contract `common/docs/device-parity.md` sections 4 and 5). Phase A1 is the recording side only. The user approved writing Swift on the Linux machine for this milestone (no Xcode here: nothing was compiled, the first build is the Xcode prompt at the end of the plan).

**What.**
- **Switch:** `captureFeed.arkit` (`CaptureSettings.arkit`, default off) with a VoiceOver-labelled toggle in `Main.view.swift`, visible only while Capture feed is on.
- **Backend:** `Models/Workflows/ARKit/ARKitCapture` (an `ARSession` with world tracking, `.gravity`, horizontal planes, `sceneDepth` when supported). `CameraIphone.connect` takes this path instead of building the AVCapture session when Capture feed and ARKit are on, for the Wide camera only; its `start` / `stop` / `disconnect` / `captureInfo` branch on it. Off = the old code path, untouched.
- **Frames:** `ARFrame.capturedImage` is wrapped in a `CMSampleBuffer` (`ARKitSampleBuffer`: host-time PTS, the camera-intrinsic attachment, the EXIF exposure time), so `CameraFrame.sampleBuffer`, `VideoFileWriter`, the rotation and the part logic work unchanged. `CameraFrame` only gained an optional `arkit` (pose, tracking); `DepthFrame` now holds either `AVDepthData` or an `ARKitDepthMap`; `CameraEvent` gained `.plane`; `CameraCaptureInfo` gained `arkit`.
- **Depth:** `DepthMapRotation.uprightRecord(arkit:)` makes the `HELIDAR1` record: Float32 to Float16, depth and the new per-pixel confidence rotated upright, the colour intrinsics scaled to the depth size. The file header gets `sensor: "arkit"` and the colour intrinsics as calibration.
- **Telemetry:** `arpose` after every frame line, `plane` lines (adds, updates throttled to 2 Hz per anchor, removes), header `depth: {enabled, sensor: "arkit", file}` instead of `lidar`, and the `arkit` block.
- **Sidecars (infrastructure):** `Models/Workflows/Live/Sidecars/`: `TimingsWriter`, `LiveEventsWriter`, their Codable records, `JSONLineFile` (one write per line) and the `LiveRecordingSink` protocol (`beginLive(info:)`, `timings(frame:)`, `timings(motion:)`, `live(event:)`) that `CaptureFeedWorkflow` implements. Nothing calls the sink yet; the live workflow is phase A2.

**Decisions and conversions.**
- **Host clock:** `ARFrame.timestamp` is `systemUptime`-based (`mach_absolute_time`, no sleep), which is the base of `CMClockGetHostTimeClock()`, so the conversion is the identity. `ARKitClock` measures `HostClock.now() - systemUptime` once; under 50 ms is the two reads not being simultaneous and is ignored, otherwise it is kept and written as `arkit.clockOffsetS`. The existing `clocks.videoPts` check against the host clock still runs. To confirm on the device.
- **Video format:** ARKit's default. If the default is 60 fps it is replaced by its 30 fps variant of the same size (the Lab spec fixes 30 fps and the `arpose` rate follows the frames); the default is written as `arkit.defaultFormat`. This is a small deviation from "default format" in the contract.
- **Parts:** the existing design stays (one linked part per orientation, files per part). The ARKit stream is not split: frames go to the current part like AVCapture frames, `arpose` goes with them, and a new part starts with an `update` line for every plane still known. Sidecars are one pair per part, in the part's folder, with `segment` in both headers; a line goes to the part current when it arrives, and `src` is rewritten to the part's telemetry `frame.i` by `frameT` (the live workflow cannot know the per-part index). The timings `end` line uses the part's frame count as `sourceFrames`.
- **Sidecars exist only after `beginLive`:** a plain recording writes neither file, so the existing recordings stay as they are.
- **`reason` and `chirp` are written as `null`** like in the contract; other optional fields are left out when nil, like the rest of the telemetry.
- **`urgency` in `live.jsonl` is the Lab's string** (`none`, `danger`, `final`): the contract's example shows integers, but it says the fields are exactly the Lab's `events.json` items, which carry strings.
- **CoreMotion, GPS, thermal** run as before. The phone's orientation is tracked by the same `UIDevice` notifications (plus the rotation coordinator on the wide device); frames are sensor-landscape in both modes.
- **Plane classification** is read with `ARPlaneAnchor.classification` (floor, wall, ceiling, table, seat, door, window, else `none`).

**Known / possible issues (device test).**
- Written without a compiler: expect a few compile fixes at the first build (Xcode prompt in the plan). Spots most likely to need one: `ARPlaneAnchor.classification` case names, the `CMSetAttachment` mode constants, `.init` implicit members in the optional `lidar` / `depth` header arguments.
- Not yet checked on the device: the actual default ARKit format and fps, that `ARFrame.timestamp` is on the host clock, the arpose rate (~30 Hz), whether `sceneDepth` arrives with every frame, heat and dropped frames with ARKit (it also runs tracking and plane detection), the rotation coordinator reading when the wide device is not in a running session.
- ARKit recording is for the Wide camera of a phone that supports world tracking; elsewhere the switch is ignored.

## HKA26.2 X0-X9: the Lab workflow live on the phone (branch HKA26.2, 2026-12-22 to 2026-12-27)
**Prompt.** Carry out X0-X9 of [`plans/HKA26.2.md`](plans/HKA26.2.md): a Swift port of the Lab default (v26.5.22), golden-tested against `common/fixtures/parity/`, then live on the iPhone with audio, sidecars and a field test. The full step-by-step record is that plan's Progress log.

**Decisions with the user:**
- **Never stop between steps;** take the recommendation, and log steps that need the user as owed.
- **Device first:** everything runs on the connected iPhone, tests included. The parity fixtures are copied into the test bundle (a "Copy parity fixtures" build phase), so the parity suites run on the phone.
- **The phone takes precedence over the Lab for live behaviour** (2026-12-27). The Lab stays the oracle for the replay of the shared rule stages. Live-only code is built for the phone:
  - the front end scales the camera buffer in hardware (`VTPixelTransferSession` + vImage rotation) straight into each model's input;
  - the seg argmax is taken only at the grid points (identical result);
  - motion gray is the luma.
- **Full 0-450 s replay dropped** (not needed).
- **Video at work resolution** (long side 1280, `K` scaled; default on).
- **ARKit pose in the live run** (no Lab reference): heading from the ARKit yaw, speed from a 2 s chord, gyro bridge across tracking gaps. Only when the frames come from ARKit; replays are unchanged.

**Implementation choices / deviations:**
- **Debug builds of the app are `-O`.** At `-Onone` the rule stages are about 35x slower.
- **The live runner is causal:** setup on the first frame, then series rebuilt from the last 30 s, cumulative headings stitched. Fed the whole run it is the batch exactly.
- **INTER_AREA upscale ported** (OpenCV's linear path with area taps): the portrait depth input needs 626 -> 640 rows. It crashed the first device run.

**Result.** 172 tests pass on the phone (4 skipped). The six parity cases give `events.json` / `hazards.json` exactly. Three outdoor ARKit walks (21 min):
- 3.2 / 2.8 analysed fps on average: about 6 in the first minute, then 2.2-2.7 as the series window fills and the phone heats up (thermal "serious" from minute 2-4);
- speech latency about 0.45 s.

**Known / open.**
- **Cost:** preprocess (the series refresh, about 114 ms), worldmap_step (83 ms) and detection (78 ms) are the next to cut; they also drive the heat.
- **ARKit pose:** not yet heard on a walk.
- **Lab contract:** `common/docs/device-parity.md` is stale on the ARKit pose and the front end. The hand-over is [`../memory/hka26_2_lab_handover.md`](../memory/hka26_2_lab_handover.md).
- **Background audio:** none with the screen locked (no `UIBackgroundModes`).
