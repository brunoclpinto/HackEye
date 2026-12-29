# HackEye iOS — decision log

One entry per version: what prompted it, the decisions made with the user, the implementation choices and deviations workers made, known limitations, and the measured result. Same approach as the Lab's [`RnD/docs/DECISIONS.md`](../../RnD/docs/DECISIONS.md); this file covers `Apple/`.

**How we work** (user decisions, standing):
- **Versioning:** `v<YY>.<major>.<minor>`, minor dropped when 0, as in the Lab. `MARKETING_VERSION` of the app target carries the version. Rule (user, 2026-12-28): it matches the git milestone (`HKA26.3` → `26.3`), set in the milestone's first commit. Missed at HKA26.2: the app stayed 26.1 (fixed in HKA26.3). Rule (user, 2026-12-29): **every finished step is a minor, as in the Lab**: `<YY>.<major>.<step>` (HKA26.3 step 13 → `26.3.13`), set in that step's commit together with `AppMilestone.version`; the commit title starts with the version (`v26.3.13: …`).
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

## HKA26.3 plan (2026-12-28): verified and re-ordered before implementation
- **Prompt (user):** "do a detailed, deep, grounded in research and correct logic evaluation plan for HKA26.3 and replace current plan draft with it". The app goes before Lab v26.6.12 (user: move to Xcode now).
- **Code check findings:**
  - The Chest-center crash is a portrait crash. The float `Resize.area` (`Raster.swift:126`) traps on the portrait depth map's width upscale (88 → 120). The 8-bit version already ports OpenCV's upscale path.
  - Live-only sessions never ran ARKit.
  - `poseSource` can't be written in the current headers.
  - Live writes no events export (the merged-events item is golden parity only).
  - The plane anchors use the host clock.
  - Swift config lookups fall back silently when a key is missing.
- **Decisions:**
  - Order: A0 (crash, ARKit and live always on, Settings, version, `poseSource`, resources), alongside Lab L1 (device config v26.6.11, key audit, golden re-capture with ARKit / 10 fps / portrait cases); then A1 (the v26.6.11 port); then A2 (the stage record).
  - The four selectable ARKit ports are deferred to the freeze (user).
  - Per-thread CPU only for the app's own threads, per-stage CPU from thread CPU time.
  - Energy from Instruments Power Profiler (battery level too coarse for short walks).
  - Evaluation gates E1-E7 in the plan.

## HKA26.3 A0.2: portrait depth grid (float INTER_AREA upscale)
- **Cause (device logs `HackEye-2026-12-28-120010.ips` and `-120142.ips`, walks Chest-center-iphone-0030 / 0031):** both fault with `EXC_BREAKPOINT / SIGTRAP` in `static Resize.area(_:width:height:)` (HackEye +0x184b44) ← `specialized static HkmDepth.stored(_:metres:)` ← `HkmDepthModel.depth(input:srcW:srcH:camera:)` ← `LiveWorkflow.analyse(...)` ← closure #3 in `LiveWorkflow.offer`. The portrait depth output (88 x 160) is upscaled in width to the 120 x 68 grid, and the float `Resize.area` had `precondition(sx >= 1 && sy >= 1, "INTER_AREA upscaling is not ported")`. `try?` cannot catch it. Any portrait feed crashed on its first analysed frame.
- **Fix:** `Resize.area(ImageF32)` now ports OpenCV's INTER_AREA non-area branch when not both axes shrink: `resizeGeneric_` with linear area-mode taps on both axes (`HResizeLinear<float>` then `VResizeLinear<float>`, float weights, no fixed point). The index / weight / edge logic is shared with the 8-bit path (`areaUpGeometry`). The both-axes-downscale path is unchanged.
- **Tests:** `ResizeAndGridTests`. (a) cv2 vectors (`RnD/tools/resize_vectors.py`, `HackEyeTests/Fixtures/resize/*.npy`, opencv-python-headless 5.1.0): portrait 88x160 → 120x68 within 1 ulp with NaN cells equal. The landscape vector (existing area-average path) differs from cv2 by up to 12 ulp (1.9e-6 absolute): summation order, not changed here, pinned at 4e-6. (b) every orientation x backend (ARKit 1920x1440, AVCapture 1920x1080): seg / depth input buffers, seg grid 240 x round(240*H/W), depth grid 120x68, LiDAR grid, motion frame and tracker; the Core ML depth model is not run, `HkmDepth.stored` is fed the model-output-shaped map (88x160 portrait, 160x88 landscape).
- **Precondition audit:** the other preconditions reachable from the first live frame depend on the config (or on LiDAR presence), not on the frame geometry; the geometry-dependent ones (array sizes in `Raster`, `MotionTrack`, `Farneback`, `PhaseCorrelate`) are covered by the orientation tests. Table in the commit message.
- **Device walks (owed):** Chest-center 2 min portrait and 1 min in each other orientation, live guidance on.

## HKA26.3 A1.2: poseSource "auto" / "arkit" (committed before A1.1)
- **Order:** A1.2 first, as its own commit, then A1.1. Until A1.1 switches the config (still `poseSource` "legacy" in v26.5.22) the live runner ignores ARKit: that interim commit is not for device use.
- **Rule:** `PoseSourceRule.useARKit` ports the Lab's `_arkit_pose` guard (`ego.arkit.minPoses` 150 / `minNormalFrac` 0.5, key defaults as the Lab). `Stages.setup` decides `poseEffective` from the `arpose` / `arpose_tracking` arrays of the setup sensors (batch / replay); `Pipeline.run` then feeds an `ARPoseTrack` from the arrays (Lab `feed`, up to `t + setupSensorLeadS`). Hazards `settings.ego` = `{poseSource, poseSourceEffective}` when ARKit runs, as the Lab.
- **Live (deviation, documented in device-parity §7):** the Lab's guard needs the poses of the setup window; the Lab's causal runner (which mirrors the phone) judges only the poses up to its first-ready cutoff, so the phone does the same with the poses its track has at the first analysed frame (`ARPoseTrack.poseCounts`). It cannot judge the whole walk live.
- **poseUsed:** the timings count `frame.arkit != nil && runner.poseEffective == "arkit"`.

## HKA26.3 A1.1: device config v26.6.11 (provisional)
- **Config:** `common/config/device/hkm-v26.6.11.json` (also bundled, replacing `hkm-v26.5.22.json` in `Live/Resources`; the v26.5.22 file stays in `common/config/device` for the corpus and its Python tools). **Provisional:** a reviewer export with `RnD/tools/export_device_config.py` at v26.6.11 whose `inference.depth` block was copied from v26.5.22 (the HackEye-Models mount was missing; the depth model is unchanged). The Lab re-export (L1.1) must reproduce the file's `sha256` `eaed4ca267d65e251deaaa5125effad3c37ae786fc8d7331964d3546f48fcc89`; the S1 test pins it.
- **Audit decisions (reviewer):** `Traffic.enabled` accepts "on" / "all" / "mobile" like the Lab (traffic.py:34-38); `resolveSettings` reads `collision.defaultCamera` (the mount argument is ignored, `settings.mount` = its label "chest" as the Lab; the real location stays in `cameraLocation`); the reads and branches of the keys the Lab deleted are removed (`horizon.source` and `HorizonGravity`, `distance.depthRayModel` / `itemLens`, `ego.sensors` / `onePose` / `cadenceSource` / `stationarySource` / `stationary.*` and the flow stationary estimate, `calibration.noImu.*` and `flowHeadingFilter`, `worldmap.lateralModel`); the `*Frames` reads stay for A1.3 (until then they fall back to their Swift defaults: `roles.confirmFrames` 1, `robust.confirmFrames` 2, not the old config's 2 / 3, so the rule stages differ from the Lab for this one commit).
- **Check:** each removal was verified against the Lab code (stages.py `ego_series`, `setup`; observer.py `geometry = tilt`; horizon). Behaviour-preserving test: with the v26.5.22 values plus `defaultCamera` in the bundled file, the golden suites S2 / S3 / S6 / StageRecord pass strictly except the deleted `flow_stat` series.
- **Stage metadata untouched:** the `reads` / `writes` lists in `Stages.swift` still match the v26.5.22 corpus manifest (the Lab's v26.6.11 lists differ: `dt` / `ref_s`, `ar_track`, `beep_t0`, `walk_base`, `max_step` ...). They move with A1.3 and the re-capture; the registry test stays strict until then.
- **Golden corpus:** captured at Lab v26.5.22, re-capture owed (L1.3). Rule-stage comparisons are known issues keyed on corpus `labVersion` != bundled `labVersion` (`GoldenCorpus.known`, reason "golden corpus is Lab v26.5.22; re-capture at v26.6.11 owed (L1.3)"): S3 objectStages, S6 documents, LiveRunner batchEquivalence (vs the golden docs), StageRecord recordEqualsCorpus, S2 setupSeries `flow_stat`, S1 manifest sha. Model-stage and scene-stage checks stay strict. LiveRunner batch equivalence also runs strictly against the Swift batch pipeline, so a rule change cannot hide a live / batch drift.

## HKA26.3 A1.4: merged events shape
- `speech.noCut.unspoken` (new in the v26.6.11 config) is read like the Lab (policy.py:157, default false). The text handed to the speech queue is unchanged; only the events export differs: `text` = the phrase as emitted, `unspoken` = the merged continuation(s) joined with ", ", `merged` true.
- **Deviation from the plan text:** the plan said the merge into a queued event (Policy.swift 749-753) stays as it is. The Lab marks that merge `unspoken` too (policy.py:927) and the phone speaks a queued event's text as it was at hand-off, so both sites follow the Lab. Checked by `MergedEventsTests` (merge shape, off switch, replayed cases).
- Following the Lab, the text is still extended in place (so `speakingUntil` and `predicted.phraseS` use the full text) and `finish` writes it back (`SpeechPolicy.exportSpoken`, py `export_spoken`).


## HKA26.3 E5 (indoor, 2026-12-29): stage record overhead
- **Setup:** iPhone 12 Pro Max, propped upright indoors (portrait, still), ARKit + LiDAR + live guidance + Capture feed, 5 min per run, ABAB = record on / off / on / off (recordings Chest-center-iphone-0039..0042), 4 min idle between runs. Runs were unattended through a temporary launch-argument auto-run (removed after the test, not committed). Not a walk: the full E5 on the route is still owed.
- **Result (mean of the two runs per condition):**

| | Record on | Record off | Δ |
|---|---|---|---|
| Analysed fps (frames / 299 s) | 2.81 | 3.31 | −0.50 (−15 %) |
| totalMs p50 | 403 | 345 | +58 |
| `record` stage p50 / p90 (ms, on the analysis thread; cpuMs ≈ wall) | 52 / 76 | — | |
| Process CPU p50 | 37 % | 32 % | +5 points |
| Memory p50 / max (MB) | 353 / 478 | 350 / 365 | max +113 |
| Stage record size | 265 KB / frame (≈ 215-230 MB per 5 min) | — | |

- **Thermal:** inconclusive. Every run started "nominal" but the 4 min rest didn't cool the phone fully, so the run order dominates: serious at — (fair at 276 s) / 229 s / 108 s / 100 s for on1 / off1 / on2 / off2.
- **Findings:**
  - The record costs about 50 ms per analysed frame on the analysis thread, not the 6-14 ms the golden tests measured: building the canonical values of every stage's writes (`StageFrameCapture.after`) is CPU work on that thread. That is the whole fps loss.
  - The record is 5x the planned size (plan: ~49 KB / frame; measured ~265 KB): the JSON lines dominate, the bin is the seg grid (portrait 240x320 u8) + depth f16. ≈ 3 GB / h at 3 fps.
  - No drops in any sidecar; `poseSource` "arkit" and `poseUsed` 100 % ARKit on every run; every run has its live and timings `end` (and, in portrait, no crash: the A0.2 fix holds on the device).
  - Bug found and fixed: the `debug.stageRecord` launch argument was ignored (`3b50999`).
- **Decision:** per the user rule, the penalty is accepted and logged; the trim decision comes later (candidates: move the canonical encoding off the analysis thread by snapshotting the stage writes, or record every n-th frame).

## HKA26.3 run metrics: report what can't be derived (user, 2026-12-29)
- **Prompt (user):** "can heat be inferred from current load? ... it would be less a parameter", then "what else can be inferred and is not of major importance for helping improve and understand run metrics for making smart efficient decisions". Checked on the four E5 runs (0039-0042); tool `Apple/tools/run_metrics.py`.
- **Derived, no longer reported as results** (kept in the sidecars as checks):
  - **fps** = 1000 / mean totalMs: the analysis queue is 98-99 % busy (2.81 vs 2.84, 3.37 vs 3.42); **dropped source frames** = source fps − fps.
  - **Heat / thermal state** = accumulated load with a leak, τ ≈ 600 s, carried across the gaps: "serious" at 572-598 core-s in all three runs that reached it (±2 %), while the time to serious ranged 100-229 s with the start state. A 4 min rest leaves ~2/3 of the heat.
  - **Neural Engine time** = wall − CPU ms of the model stages: 50 ms per frame (seg 42, depth 8), the same in every run.
  - **Background cost** = process CPU − stage CPU − motion CPU: 0.5 cores without the stage record, 0.8 with it.
  - **Battery level** in runs under 30 min (coarse steps), memory p50 (flat ~350 MB), brightness, thermal steps beyond the first.
- **Throttling is a clock step, read from the timings:** the CPU ms of the fixed-work steps (seg and depth pre/post-processing: same model and input every frame) jump ×1.9 at ~90 s in every run, **even when the thermal state stays "nominal"** (on1: nominal until 276 s). Later thermal steps add nothing measurable. The accelerator part barely moves (seg wall − CPU 32 → 43 ms, ×1.3). Consequences: `thermalState` is not the throttle signal; CPU work costs ~1.9x after 90 s while accelerator work doesn't, so moving CPU work onto the Neural Engine / GPU pays twice.
- **Reported per run from now on** (`run_metrics.py`): CPU ms per frame, raw and rescaled to the unthrottled clock; the throttle factor and its onset; accelerator ms per frame; background cores; load cores and the heat at each thermal transition. The first 30 s (live series window filling) are left out of per-frame figures.
- **E5 in these terms** (mean of 2 runs): CPU per frame unthrottled 199 vs 163 ms (record on / off: +37 ms), background 0.81 vs 0.52 cores (+0.3), load 2.19 vs 1.89 cores (+16 % heat input); throttle ×1.9 from 90 s in both; accelerator 50.8 vs 50.2 ms.

## HKA26.3 fixed 3 fps analysis: not decided yet (2026-12-29)
- **Prompt (user):** "is there any improvement you can do right away like locking to fixed 3fps ...".
- **Measured** on BruProMax with 26.3.13-16, 240 s indoor, record off, `-debug.analysisFps` A/B (runs 0045-0048):
  free 4.04 fps, load 1.72 cores; paced 2.88 / 2.93 fps, load 1.76 / 1.81 cores, analysis queue 88-90 % busy.
- **Confounded by heat:** the paced runs started at "serious" (throttle ×2.3), the free run warmer than nominal but
  not serious (×1.9). Load in cores is CPU time, which grows with the throttle for the same work. In work at the
  full clock (fps × unthrottled CPU ms per frame) the cap cut analysis work by about a third: 4.04 × 131.6 = 532
  vs 2.9 × 124 = 360 ms/s.
- **Open:** whether that lowers heat and throttling needs paced and free runs that each start from a cool phone.
  Code parked out of the tree (`SchedulerPace`, `-debug.analysisFps`).
