# HKA26.3: the app side of Lab HKL26.6

Status: collecting (not implemented); workers: Sonnet in the Xcode session, Opus reviews.

Filled incrementally (one section per Lab version or user request) until it is implemented; consolidated at Lab v26.6.13.

Each section is a ready Claude Code prompt for the Xcode session (`Apple/`). Lab contract: `RnD/lab/CONTRACTS.md`; parity: `common/docs/device-parity.md`.

## From Lab v26.6.0 (2026-12-27)

```
Lab v26.6.0 now replays the phone's live workflow (causal setup on the phone's own frame list; RnD/lab/CONTRACTS.md §7.3p). Two small app changes so the Lab can compare exactly:
1. Timings + live sidecar headers: add "poseSource" ("legacy" | "arkit") = the pose source the live run actually used, and "labVersion" = the Lab version of the bundled config. Keep every existing field. Update common/docs/iphone-recording.md §4 and device-parity.md §4.1.
2. Finish.swift events export: when a noCut merge appends a phrase to an already-emitted event, keep "text" = the phrase as it was handed to the speech queue, put the appended part(s) in "unspoken" (joined with ", ") and set "merged": true — the same shape as the Lab's events.json (CONTRACTS §7.15). Nothing else changes in what is spoken.
Add unit tests for both, build with -O, run the parity golden tests, and commit on a HKA26.3 branch.
```

## From Lab v26.6.0, part 2 (user, 2026-12-27): per-frame stage record + resource usage

**Approach (user, 2026-12-27):** record everything first and accept the live-fps penalty; reduce the record later according to need and results (what the Lab actually uses, and the measured overhead).

Why: the v26.6.0 parity gate (speech 47 % same) can't tell model-stage differences (Core ML int8 + hardware front end vs PyTorch) from rule bugs, because the walks carry only the outputs. With these sidecars the Lab can compare every analysed frame stage by stage, and see the cost of each stage in RAM and battery.

```
Add two recording sidecars to live recording (on by default while recording; a DevDebug switch can turn the stage record off). Spec them in common/docs/device-parity.md §4.3 / §4.4 and list them in common/docs/iphone-recording.md. Keep everything existing unchanged; the work must not change what is spoken, and must not run on the analysis thread (hand frames to a background writer queue; drop + count lines when the writer falls behind, never block analysis).

1. <name>.stages.jsonl + <name>.stages.bin: one record per ANALYSED frame (spec "hackeye-stages/1").
   - jsonl line: {"type": "frame", "i", "src", "frameT", "t", "binOffset", "binLength", "stages": {<stage>: {<attr>: <canonical value>}}}
     with the SAME stage names, `writes` attributes and canonical values as the golden corpus (device-parity.md §2.1: dataclasses -> dicts, Items -> dicts, sets -> sorted lists, arrays < 4096 elements -> lists, larger -> digest {"shape","dtype","mean","min","max","sha256"}). This covers: surface region, items (class, box/cells, confidence, distance, depth source), tracks (id, class, world position/velocity, role, coasting), depthscale (anchor, scale, source), egostate (speed, cadence, step, heading, stationary, pose source), the walking frame, the world map step (the pose, the map digest, world tracks, corridor, blocked state), the collision calculation (lane / corridor, per-item time-to-collision / steps / zone / urgency, the blocked decision) and the speech / sounds policy decisions (candidates considered, why each was spoken, held, merged (with unspoken part) or dropped).
     A header line: spec, name, configSha256, labVersion, poseSource, the stage list, the skipped attrs (with reason), the grid shapes and dtypes.
   - .bin (raw, little-endian, appended per frame at binOffset): the seg class grid (uint8 135x240, exactly what setup() receives) and the metric depth grid (float16 68x120 as the Lab stores it), plus the model's raw seg output digest in the jsonl. This lets the Lab rerun its rule stages on the PHONE's grids and diff stage by stage.
   - "end" line: frames written, frames dropped by the writer, bytes.

2. <name>.resources.jsonl (spec "hackeye-resources/1"), one sample per second:
   {"type": "sample", "t", "memFootprintMB" (task_vm_info phys_footprint), "memAvailableMB" (os_proc_available_memory), "cpuPct" (process, all cores, from task thread times delta), "cpuPctByThread": {"analysis", "capture", "audio", "writer", "other"} (name the threads/queues), "thermal", "battery": {"level" (UIDevice.batteryLevel, 0-1), "state", "lowPowerMode"}, "gpuMs" if MTLCommandBuffer GPU times are available for the front end, "fps" (analysed, last 1 s), "droppedSource" (last 1 s)}
   - Per-stage cost already lives in timings.jsonl; add to each timings "frame" line "memFootprintMB" so a stage that leaks or spikes is visible.
   - header: device, os, battery level + state at start, screen brightness, whether ARKit / LiDAR / scene depth are on.
   - "end" line: duration, battery level drop (%/h), energy estimate if available, mem p50/p90/max, cpu p50/p90.
   - MetricKit: subscribe MXMetricManager; when a daily payload arrives (it lags up to 24 h), save it as Documents/metrickit/<date>.json and add it to the next recording's export (cumulative CPU / GPU / ANE-not-included / display / location energy per app). Note that ANE time is not reported by iOS; say so in the doc.

Unit tests: canonical encoding matches the golden corpus encoder on the parity cases (compare the stages.jsonl writes for the golden S1 case against common/fixtures/parity stage dumps, within the §3 tolerances); writer never blocks (drop counter); resources sampler fields present. Measure the overhead on the A14 (fps and thermal with the sidecars on vs off on a 3-minute walk) and report it in Apple/docs/DECISIONS.md. Build with -O; commit on the HKA26.3 branch.
```

Lab side (owed, Lab version after the first walk with these sidecars arrives): import `stages` + `resources` (CONTRACTS §3), a "replay on the phone's grids" mode (the Lab's rule stages fed the phone's seg / depth grids → stage-by-stage diff, so model stage and rules separate), and a resources panel next to "Cost (app timings)".

## Later (user question, 2026-12-27): external cameras through the phone

Not a prompt yet (no external camera in use). Lab rule since v26.6.3: the field of view / lens comes only from the device; a recording without lens info is rejected. So the app must attach a lens to every feed:
- **Built-in cameras:** per-frame K from AVFoundation / ARKit (as today); the header lens is mandatory.
- **External cameras via the phone** (USB-C UVC, Wi-Fi action cameras, glasses): iOS gives no intrinsics. The app keeps a lens profile per camera model (one-time checkerboard calibration in the app, or a known-model table) and writes it into the header and per-frame K like a built-in camera.
- **Every non-pinhole lens type (user, 2026-12-27: calibration specific to the lens type):** one mechanism for all: a **lens profile** = lens model + parameters, per camera model: Brown-Conrady (radial + tangential) for ordinary / mildly distorted lenses, Kannala-Brandt (OpenCV fisheye) for fisheye and very wide lenses; other types get the model that fits them when the hardware exists. Made by a one-time in-app calibration (checkerboard) or a known-model table.
- **Undistortion on the phone:** every frame is undistorted to a pinhole image from its profile before the pipeline, and the recording stores that pinhole's K. The engine and the Lab stay pinhole-only (Lab v26.6.3) and never see a lens model.
- **Built when the hardware exists** (no test hardware today); until then the Lab rejects feeds without lens info.

## Fix: crash when recording with the mount set to Chest + center (user, 2026-12-28)

The user reports that the app crashes when recording with location Chest and side center. Every phone recording so far is Chest-left or Chest-right (0014-0026), so center has never been exercised on the device. A code read found no center-only path. `EngineSettings.sideSign["center"] = 0` only zeroes `latOff` (`Settings.swift:86-96`), and the naming and telemetry tests already use "Chest-center-iphone-0001". The cause therefore has to come from the device crash log.

**Evidence from 0030 / 0031 (Chest-center, 2026-12-28):** both are the only **portrait** recordings (video 960x1280, `orientation` "portrait", `rotationAppliedDeg` 90). Every left / right walk is landscape 1280x960 (rotation 0 / 180). Both stop after 1.1 s / 1.6 s, with no telemetry `end` line, a live sidecar holding only its header, and a timings sidecar holding only `motion` lines (src 0-60). The first full `frame` timing line on a landscape walk (0028) arrives at 1.53 s. So the crash is inside the **first full-frame analysis on a portrait feed**: model input (1280x736 seg / 640x352 depth) and preprocess with the camera rotated 90 deg, per-frame K, the LiDAR grid orientation, or a hardcoded landscape size. Start from there. Lab rule: any geometry, portrait included, must work; 736x1280 is a supported base.

```
Bug: the app crashes when recording with Settings location = Chest, side = center (left and right work).
1. Reproduce on the iPhone 12 Pro Max with the current R7 settings (ARKit capture ON, work resolution ON), once with Live guidance on and once with plain capture. Note when it crashes: at Start, during the first seconds, mid-walk, or at Stop / Finish.
2. Get the crash: Xcode > Window > Devices and Simulators > View Device Logs (or Settings > Privacy & Security > Analytics Data > HackEye-*.ips), symbolicate it and read the faulting frame.
3. Check every path that takes the side or the recording name: CaptureSettings / MountSide (CaptureSettings.swift:21-60), RecordingNamer (folder "Chest-center-iphone-NNNN", collisions with an existing folder or a counter key per side), CaptureFeedWorkflow.swift:565 / 663 (header mount), LiveWorkflow.swift:368 (cameraSide), EngineSettings (Settings.swift:86-114: sideSign, latOff = 0, and anything that divides by or takes the sign of the lateral offset), Finish.swift:134, plus any per-side lookup table, force-unwrap or array index keyed on left/right.
4. Fix the root cause, not by mapping center to left/right. Add a unit test that runs the failing path with side .center (and keeps .left / .right covered). If the crash is in the engine, check whether the Lab's Python has the same path (RnD/src/engine/core/settings.py) and report it so the Lab gets a matching test.
5. Build with -O, run the unit + parity golden tests, record a 2-minute Chest-center walk on the device to confirm, and log the cause + fix in Apple/docs/DECISIONS.md. Commit on the HKA26.3 branch.
```

Priority: do this before the other HKA26.3 sections. A center mount is a normal configuration, and the R7 walks can't use it until this is fixed.

## ARKit always on, no opt-in (user, 2026-12-28)

Today ARKit is an opt-in: `CaptureSettings.Key.arkit` defaults to false (`CaptureSettings.swift:36,50,64`), and the "ARKit" toggle only appears while Capture feed is on (`Main.view.swift:83,100-105`). Without ARKit the app runs the plain AVCapture session and the legacy pose. The Lab already treats ARKit as the reference: since v26.6.7 `poseSource` "auto" uses the ARKit pose whenever the recording has one, and v26.6.8-10 add ARKit position, floor height and walk yaw. User rule: ARKit is the default for every session and no longer a setting.

```
Make ARKit the only session on devices that support it; remove the opt-in.
1. Remove the "ARKit" toggle and CaptureSettings.Key.arkit / CaptureSettings.arkit. Every session (Capture feed, Live guidance, or both) runs through ARKitCapture (world tracking, gravity alignment, horizontal planes, sceneDepth where the device has LiDAR, 30 fps format) on the Wide camera. Delete the stored UserDefaults key on first launch (migration).
2. Fallback only when the hardware can't: ARWorldTrackingConfiguration.isSupported false, or a camera ARKit can't drive (anything other than the Wide camera, external feeds) -> the AVCapture session as today, with the header arkit block absent and the live pose "legacy". A device without LiDAR still runs ARKit (world tracking + planes, no sceneDepth). Log the reason in the telemetry header ("arkit": null + "arkitUnavailable": "<reason>").
3. Live guidance without Capture feed also runs on ARKit, so the live pose is always ARPoseTrack when available (LiveWorkflow.swift:177,306). Keep writing poseSource in the live / timings headers (section "From Lab v26.6.0").
4. Update common/docs/iphone-recording.md (ARKit is the default session; the fallback cases) and device-parity.md. Remove the toggle from the UI tests / settings tests and add tests: default session is ARKit; the fallback when isSupported is false or the camera isn't Wide; the migration removes the old key.
Build with -O, run the unit + parity golden tests, record a 2-minute walk with Live guidance only (no capture toggle touched) and check the live header says poseSource "arkit". Commit on the HKA26.3 branch.
```

Lab side: none needed. Recordings without ARKit (fallback devices, older walks) stay accepted, with `poseSource` "auto" falling back to legacy.

## Live guidance always on, no option (user, 2026-12-28)

Today live guidance is a switch: `LiveSettings.key` "live.guidance" defaults to on (`LiveWorkflow.swift:25-31`), and the "Live guidance" toggle in the main menu turns it off (`Main.view.swift:85,108-114`). Its readers are `Camera.view.model.swift:51`, `Camera.iphone.swift:211` (LiDAR is used when capture or live is on) and `Main.view.swift:116`. With it off the app records plain capture with no live / timings sidecars (walk 0029), so the Lab has no parity data for that walk. User rule: live guidance runs on every session and is no longer a setting, the same as ARKit.

```
Make live guidance always on; remove the option.
1. Remove the "Live guidance" toggle (Main.view.swift:85,108-114) and LiveSettings (LiveWorkflow.swift:25-31). Every camera session runs the live workflow. Replace each LiveSettings.enabled() reader with the always-on path: Camera.view.model.swift:51 (live = true), Camera.iphone.swift:211 (useLidar = lidarDevice != nil), Main.view.swift:116 (the condition no longer depends on it). Keep the LocationRecorder.requestAuthorizationIfNeeded() call, moved to app start / the first camera start.
2. Migration: delete the stored UserDefaults key "live.guidance" on first launch.
3. Capture feed stays a separate choice (recording on / off). Every recording therefore carries the live and timings sidecars, and with ARKit always on (section "ARKit always on") the live pose is ARPoseTrack whenever ARKit runs.
4. Update common/docs/iphone-recording.md and device-parity.md (live guidance always runs; every recording has .live.jsonl + .timings.jsonl). Remove the toggle from the UI / settings tests; add tests: a session starts the live workflow with no setting stored, with the old key stored as false (the migration removes it, live still runs), and a capture recording writes the live + timings sidecars.
Build with -O, run the unit + parity golden tests, record a 1-minute walk with Capture feed on and check the .live.jsonl and .timings.jsonl sidecars exist. Commit on the HKA26.3 branch.
```

Lab side: none needed. Recordings without the sidecars (0029, older walks) stay accepted; the Lab default fps for them is 3 (v26.6.11).

## Settings tab with the mount form and the app version (user, 2026-12-28)

Today `MainView` is a single screen (`Main.view.swift:10-73`) with no tab bar. `CaptureFeedSettingsView` (`Main.view.swift:76-170`) holds the Capture feed / ARKit / Live guidance toggles. Only while Capture feed or Live guidance is on, it also shows the mount form: the Location picker (Chest / Head / Hand), the Side picker (Left / Center / Right) and the Height stepper with Clear. The app version only appears in the telemetry header (`device.app`, e.g. "HackEye 26.1 (1)"; `MARKETING_VERSION` 26.1 in project.pbxproj).

```
Add a bottom tab bar with a new "Settings" tab and move the mount form into it.
1. MainView becomes a TabView with two tabs at the bottom: the current screen (label "Cameras", SF Symbol "camera"; the Capture feed and Live guidance toggles and the camera list, unchanged) and "Settings" (SF Symbol "gearshape").
2. Settings tab, top to bottom: the Location picker, the Side picker ("position") and the Height stepper with Clear, moved out of CaptureFeedSettingsView unchanged (same @AppStorage keys CaptureSettings.Key.location / .side / .userHeightM, same defaults and ranges, same labels). Always shown there, no longer only when Capture feed or Live guidance is on. Below them, the app version: "Version <CFBundleShortVersionString> (<CFBundleVersion>)" read from Bundle.main, plus the Lab version of the bundled engine config (labVersion, the value the live / timings headers write) on its own line.
3. The Cameras tab keeps only the toggles and the camera list. If the ARKit section of this plan has landed, there is no ARKit toggle. Opening a camera from the Cameras tab reads the settings as today (CaptureSettings.current()), so nothing in the capture / live path changes.
4. Accessibility (VoiceOver is the main user): tab labels "Cameras" / "Settings"; each picker keeps its label; the version reads as one element ("App version 26.1, build 1, Lab v26.x.y"); the height hint stays.
5. Tests: the settings still save to and read from the same keys (CaptureSettingsTests unchanged and passing); a UI test that the Settings tab shows Location, Side, Height and the version, and that changing Side there changes CaptureSettings.current().side. Build with -O, run the unit + UI tests and commit on the HKA26.3 branch.
```

## App version matches the git milestone (user, 2026-12-28)

The app target still says `MARKETING_VERSION = 26.1` / `CURRENT_PROJECT_VERSION = 1` (`project.pbxproj:720,738,763,781`), so recordings from the HKA26.2 app write "HackEye 26.1 (1)" in `device.app` (e.g. 0027-0032). The git milestones are HKA26.1 → HKA26.2 (main 21d8012) → HKA26.3. The versioning rule (Apple/docs/DECISIONS.md "How we work": `v<YY>.<major>.<minor>`, `MARKETING_VERSION` carries it) was not applied at HKA26.2. User rule: the app version follows the git app version reference.

```
Bump the app version to the milestone: HackEye target (Debug + Release) MARKETING_VERSION = 26.3 (HKA26.3); a minor milestone release would be 26.3.1, etc. CURRENT_PROJECT_VERSION = the build count within the milestone, starting at 1 and +1 per device build handed to the user. Leave the test / benchmark targets alone. Add the rule to DECISIONS "How we work": every HKA<YY>.<major>[.<minor>] branch sets MARKETING_VERSION to <YY>.<major>[.<minor>] in its first commit. The release commit checks it matches the branch name (a unit test reading Bundle.main against a constant updated with the bump is enough). The Settings tab (section above) shows this version. Commit on the HKA26.3 branch as its first commit.
```

Lab note: `device.app` "HackEye 26.1 (1)" on walks up to 0032 = app HKA26.2 code (21d8012). From HKA26.3 on, the header tells the milestone directly.

## Note: depth / speech / beep variation between recordings (user, 2026-12-28)

The user sees major differences in depth, speech and beeps from one recording to the next, on the app as well as in the Lab. The Lab measures this on the R7 walks and splits the cause between the model stage and the rules (RnD/docs/plans/v26.6.md, "Cross-recording consistency"). App-side changes go into the consolidated v26.6.13 prompt. Until then the app should keep writing the live + timings sidecars on every walk, so the Lab can compare.

## Port the position speed (Lab v26.6.6; do it when the Lab flips `ego.gps.speedFrom` to `"position"`)

Not enabled by default: the Lab shipped `ego.gps.speedFrom` selectable with the default `"doppler"` (the rule review failed). Port it behind the config key so the device config can flip it, byte-for-byte with the Lab (`RnD/src/engine/egosignals/imu.py` `_chord_speed_at`, `gps_position_speed`, `series.gps_at`).

```
Add ego.gps.speedFrom ("doppler" | "position", default "doppler") and the keys positionWindowS (8.0), positionMinSpanS (3.0), minChordM (6.0), maxHaccM (10.0) to the Swift ego config (read from the frozen device config; the Lab re-exports it with the new keys).

Algorithm (Swift mirror of imu._chord_speed_at; causal, only fixes up to k):
- Gated fix = fix >= minFix (3) AND gpsDop <= maxDop (2.5) AND gpsDop * 5 <= maxHaccM (gpsDop = hAcc / 5 m, 9999 without a fix).
- Positions: east = (lon - lon0) * 111320 * cos(lat0 in rad); north = (lat - lat0) * 110540; origin = the first fix with fix >= 2 (any origin gives the same chords).
- speed(k), for the newest fix k, NaN/nil unless k is gated: take every gated fix j < k with positionMinSpanS <= t_k - t_j <= positionWindowS (inclusive, 1e-9 tolerance); d = hypot(e_k - e_j, n_k - n_j); drop the chords with d < minChordM; the speed is the MEDIAN (even count: mean of the two middle values) of d / (t_k - t_j) over the rest; nil if none is left.
- Where it is used (replaces the Doppler speed, `gps[:,3]`): (1) the GPS step length (gps_step_length: median of speed / cadence over moving good fixes; nil speed = fix not used); (2) `Gps.at(t)` -> speedMps (nil -> JSON null) -> GpsSpeedScale.update (speed None = no sample). speedFrom "doppler" keeps the receiver speed unchanged.

Unit tests: the Lab vectors of tests/test_collision_v2666.py (1.4 m/s walk, Doppler 1.26: position speed 1.40 +- 0.02 and nil for the first 3 s; hAcc 15 m fixes give nil; a 2 m jitter standing user gives nil; prefix == full series) plus a Lab golden of speedMps on a recorded walk (0024) within 0.01 m/s. Commit on the HKA26.3 branch.
```

## Accept `poseSource` "auto" / "arkit" (Lab v26.6.7; needed before the v26.6.13 device-config export)
- The Lab default is now `ego.poseSource` "auto" (the ARKit pose whenever ARKit frames are captured, else legacy), which is what the app already does (`LiveWorkflow.swift:177`, `:306-307`).
- `Stages.swift:303` and `Finish.swift:143` precondition `poseSource == "legacy"`: relax them to accept "legacy" / "arkit" / "auto" ("arkit" = use `ARPoseTrack` when present, else legacy, same as today's behaviour). Write the resolved source in the timings / live header `poseSource` (v26.6.0 item).

## Port the ARKit position into the world map (Lab v26.6.8; do it when the Lab flips `worldmap.poseFrom` to `"arkit"`, or to keep the key selectable)

Today the app does NOT feed the ARKit position to its map: `Stages.arkitHeading` (`Stages.swift:970`) stores `f.egoPose = ["poseX", "poseY"]` only as a sidecar value (`Finish.swift:52`), and `PoseTracker.advance` (`WorldMap.swift:51-60`) integrates `ego.speedMps` (the ARKit chord speed) along `ego.headingDeg` (the ARKit yaw + offset). `WorldTracks.step` takes `s.world` (`Stages.swift:1503`), the same dead-reckoned pose. The Lab ships `worldmap.poseFrom` selectable (default in `RnD/docs/plans/v26.6.8.md`). Port it behind the key, byte-for-byte with `RnD/src/engine/worldmap/pose.py` and `map.py`.

```
Add worldmap.poseFrom ("speed" | "arkit"), worldmap.alignWithArkit ("small" | "off"), alignArkitDeg (0.5), alignArkitShiftM (0.1) to the Swift worldmap config (read from the frozen device config).

1. Stages.worldmapStep: the frame's ego dictionary (frame_in) gets "poseX" / "poseY" (the rounded f.egoPose values) only when s.arPose != nil AND worldmap.poseFrom == "arkit". Nothing else changes in the ego block.
2. PoseTracker (WorldMap.swift): init takes the worldmap config; add var arUsed = false, arAnchor: (x, y, sinH, cosH, poseX0)?, arPy0. advance(): run the dead reckoning exactly as today (wm.advance), then arUsed = false; if poseFrom == "arkit" and ego has poseX and poseY (non-null): on the first such frame set arAnchor = (wm.x, wm.y, sin(h rad), cos(h rad), poseX) and arPy0 = poseY; then dx = poseX - poseX0, dy = poseY - arPy0; wm.x = ax + dx*cos + dy*sin; wm.y = ay - dx*sin + dy*cos (sin / cos of the anchor frame's heading); arUsed = true. Return (wm.x, wm.y, h). A frame without poseX (a later ARKit segment, a gap) is plain dead reckoning from the last placed pose.
3. WorldMap.align: let ar = poseTracker.arUsed; mode = ar ? cfg alignWithArkit (default "small") : "". After the base score: if !alignOn || mode == "off" return (pose, base). With mode "small": deg = min(alignDeg, alignArkitDeg) and sh = min(alignShiftM, alignArkitShiftM) before the candidate loops (everything else as today).
4. s.world (DeadReckoner) already takes the map's corrected pose ("one pose"), so memory and WorldTracks share it.

Unit tests: the Lab vectors of RnD/tests/engine/worldmap/test_pose_arkit.py (heading 90 -> x along the ARKit forward; anchor at the dead-reckoned pose of the first ARKit frame; a 3-frame gap dead-reckons and returns to the ARKit track; the default ignores poseX) plus a Lab golden of the map pose on the walk 0024 (first 120 s) within 0.05 m. Commit on the HKA26.3 branch.
```

## Port `depth.cameraHeight.source` and the ARKit floor-plane camera height (Lab v26.6.9; to keep the key selectable, or when the Lab flips the default)

Today the app's camera height is the LiDAR ground plane's median when measured, else the setting / phone prior: `Stages.cameraHeightM` (`Stages.swift:498-500`, `s.lidar?.heightM() ?? s.settings.cameraHeightM`) and `Finish.lidarEgo` (`Finish.swift:14-20`, source "lidar" | "setting", only with a LiDAR). The prior is `HkmCamera.swift:32`. The app records the plane anchors (`ARKitCapture.swift:150-161`, `CameraEvent.plane`, `TelemetryPlane` in `ARKitRecords.swift:163`) but nothing reads them. The Lab ships `depth.cameraHeight.source` selectable; the default stays "lidar" (= what the app does). Port it behind the key, byte-for-byte with `RnD/src/engine/egosignals/arfloor.py` and `RnD/src/engine/pipeline/stages.py` (`_camera_height_setup`, `_arfloor_update`, `_camera_height`, `_camera_height_m`, `_lidar_ego`).

```
Add depth.cameraHeight.source ("lidar" | "arkit-plane" | "auto" | "setting", default "lidar") and depth.cameraHeight.arkitPlane {windowSeconds 10, minSamples 5, marginM 0.5, minBelowM 0.3, maxBelowM 3.0, staleS 5, maxPoseAgeS 0.5, jumpM 0.5, jumpTolM 0.15, jumpHoldS 3} to the Swift config (frozen device config).

1. New Engine/egosignals/ARFloorHeight.swift (port of arfloor.py). Input: the plane anchors the session delivered so far (TelemetryPlane: id, t on the video clock, event, center, extent [x, z], T) and the ARPose track's poses (the full arrays on the Lab; live: what has arrived). Per plane id keep the lines in time order with changed[k] = the time of the last line whose center / extent / T differs from the previous one by more than 1e-4 (changed[0] = t[0]); centreY[k] = (T[k] * [c, 1])[1]; inv[k] = inverse(T[k]) (the 4x4 is the 16 column-major floats, the transpose of the row-major Python array).
2. sample(cut): pose j = the last pose with t <= cut, none if cut - t_j > maxPoseAgeS or its tracking is not normal. cam = the pose translation. For every plane: k = the last line with t <= cut (skip if none, removed[k], or cut - changed[k] > staleS); loc = inv[k] * [cam, 1]; h = cam.y - centreY[k]; the plane counts when |loc.x - c.x| <= extent.x / 2 + marginM and |loc.z - c.z| <= extent.z / 2 + marginM and minBelowM <= h <= maxBelowM; the sample is the largest h (the lowest plane).
3. update(t, cut): sample(max(cut, t)); if it differs from the current median by more than jumpM it is held back (guarded += 1; the pending list keeps samples within jumpTolM of their median, any other sample restarts it; when the pending span >= jumpHoldS and >= minSamples they replace the window), else it is appended and pending cleared; drop samples older than windowSeconds; value = the median of the window, nil under minSamples.
4. RunState: hSource, arFloor (built in setup only for "arkit-plane" / "auto" when the session recorded planes). Stages.egosignalsLookup calls arFloor.update(f.t, arCut) before the visible-ground line. cameraHeight(s) -> (Double?, String): lidar = nil if source is "arkit-plane" / "setting" else s.lidar?.heightM(); when set -> (lidar, "lidar"); else ar = nil if source is "lidar" / "setting" else arFloor.value; -> (ar, "arkit-plane") or (nil, "setting"). cameraHeightM(s) = cameraHeight(s).0 ?? settings.cameraHeightM. lidarEgo emits when lidar != nil OR arFloor != nil, with cameraHeightM / cameraHeightSource from cameraHeight. worldmap Observer takes the ego height when the source is "lidar" or "arkit-plane" on a tilted run.

Unit tests: the Lab vectors of RnD/tests/test_arfloor.py (the truth selection; a plane that appears later is not seen; limited tracking gives no sample; a lone 0.9 m outlier is held, a sustained 2.5 m level is accepted after 3 s; the source precedence table) plus a Lab golden of cameraHeightM with source "arkit-plane" on the walk 0024 (first 120 s, LiDAR off) within 0.01 m. Commit on the HKA26.3 branch.
```

## Port the ARKit travel-direction walking yaw (Lab v26.6.10; to keep `ego.walkingFrame` "arkit" selectable, or when the Lab flips the default)

Today the app's walking frame is `Stages.walkingFrame` (`Stages.swift:601-632`): `ego.walkingFrame` "auto" = "foe" when `ego.foe.auto` (the frozen config has it true, `hkm-v26.5.22.json:849`), else "gps"; psi_w is read per frame in `egosignalsLookup` (`Stages.swift:668-671`). Nothing uses the ARKit pose for it (`arkitHeading`, `Stages.swift:962`, only replaces the heading). The Lab ships "arkit" selectable and `ego.walkingFrame` "auto" opts in with `ego.arkitWalk.auto` (default false = what the app does). Port byte-for-byte with `RnD/src/engine/egosignals/arwalk.py` and `stages.py` (`walking_frame`, `egosignals_lookup`).

```
Add ego.walkingFrame "arkit" and ego.arkitWalk {auto false, chordS 2.0, minTravelM 1.0, maxTurnDeg 25.0, windowS 20.0, minObs 10, clampDeg 25.0, holdS 10.0} to the Swift config.

1. New Engine/egosignals/ARTravelYaw.swift (port of arwalk.py): own ARPoseTrack (keepS = chordS + 3), update(t, cut) once per frame, time ascending: feed the poses up to max(cut, t); observation = with now = sample(t), a = sample(t - chordS), mid = sample(t - chordS / 2): all non-nil, same segment, now.t - a.t >= 0.75 chordS, hypot(dx, dz) >= minTravelM, |now.yaw - a.yaw| <= maxTurnDeg -> wrap(atan2(dx, -dz) in degrees - mid.yaw) with dx = now.x - a.x, dz = now.z - a.z (+ = the walking axis right of the camera). Keep observations of the last windowS; ONLY a frame with a new observation and >= minObs in the window refreshes the estimate = circular mean m0 + median(wrap(r - m0)), clamped +-clampDeg; the value holds holdS after the last refresh, else nil.
2. Stages.walkingFrame: wf "arkit" (or "auto" with ego.arkitWalk.auto and the session has ARKit poses) creates the estimator once (not on the live runner's re-calls); "arkit" has no fallback series (walkOn true, psi 0, valid false); "auto" keeps the FOE / GPS series as the fallback.
3. egosignalsLookup: after the series value, if the estimator has a value for the frame, walkYaw = it and walkSrc = "arkit"; else the series value / "none". Finish: settings.walkingFrame.estimator "arkit" with the estimator's {observations, estimates, medianDeg, iqrDeg} and, with a fallback, "fallback" + "fallbackInfo".

Unit tests: the Lab vectors of RnD/tests/test_arwalk.py (sign: camera 10 deg left of the travel -> +10; a gap holds 10 s then nil; a chord never crosses a segment; a later pose is not read; clamp) plus a Lab golden of walkYawDeg on the walk 0024 (first 120 s) within 0.1 deg. Commit on the HKA26.3 branch.
```

## Port the frame-rate independent rules (Lab v26.6.11; part of the consolidated v26.6.13 prompt, the app's output must not move with its frame rate)

The Lab found that the same walk gives different speech, beeps and tones depending on the analysis rate: 0024 0-180 s gave 18 beeps on the phone's frame list (~3.2 fps) and 35 at 6 fps; speech and tones rise with the rate too. The cause: confirmations, motion fits, the depth anchor and the per-frame smoothing were counted in frames. v26.6.11 turns every frame count into seconds, with the phone's typical interval `perception.refFrameS` 0.33 s as the reference, so the phone's own behaviour stays close to what it was. Port byte-for-byte (keys, conversions; the Lab vectors are in `RnD/tests/test_collision_v26611.py`; the rule table is `RnD/lab/CONTRACTS.md` 7.17):

```
Frozen config (hkm-v26.5.22.json -> new frozen file): remove roles.confirmFrames, blocked.confirmFrames, blocked.obstacle.minWidthFrames, motion.cut.confirmFrames, motion.robust.confirmFrames, roles.nearHold.goneFrames, worldTracks.missDropFrames, source.imageNetFrames, distance.initialAnchorFrames, distance.initialAnchorMinFrames. Add perception.refFrameS 0.33, roles.confirmS 0.15, blocked.confirmS 0.15, blocked.obstacle.minWidthS 0.15, motion.cut.confirmS 0.15, motion.robust.confirmS 0.6, motion.robust.missResetS 0.3, motion.robust.fitSpanS 1.2, roles.nearHold.goneS 0.15, source.imageNetS 0.15, distance.initialAnchorS 1.65, distance.initialAnchorMinS 0.65, tones.streakS 0.15, tones.kindHoldS 0.3. Change motion.minPoints 4->3, motion.minSpanS 0.6->0.8, motion.trust.minPoints 4->3, motion.robust.minPoints 5->3, tracking.peopleMotionMinSeconds 0.45->0.66, coast.minSpanSeconds 0.5->0.66.

1. Confirmations by time. Track gets roleT0, proxT0, presentT0 (Double?), featureS, featureLastT. In tracking.confirm: if the role changed (or roleT0 is nil) roleT0 = t; item.roleS = t - roleT0 (0 on the first frame); proxT0 = nil when the item is not a proximity item, else set once; item.proxS = t - proxT0 or -1; presentT0 set on the first tracked frame, item.presentS = t - presentT0; the unseen tracks reset all three T0 to nil. A role / present / proximity run is confirmed when its seconds >= roles.confirmS - 1e-9 (SpeechPolicy.confirm, the keeps / ghost gate, sounds_beeps near_soft, NearHold.observe). featureS += min(t - featureLastT, 1.0) on each lane-feature keyframe after the first; the "under" evidence needs featureS >= roles.confirmS. Ghost / coast / hold items carry presentS = t - presentT0.
2. blocked: confirmed when t - blkStartT >= blocked.confirmS; obstacle width: the seconds from the first to the last frame whose obstacle width >= minWidthM inside recentS must be >= minWidthS (and at least two such frames).
3. cut: cutT0 set on the first frame of "into", reset on a frame that is not; fires when t - cutT0 >= confirmS.
4. RobustMover: runT0 set when the verdict kind changes; the verdict is established when t - runT0 >= confirmS; missT0 set on the first frame without a verdict, cleared on a verdict; when t - missT0 >= missResetS the run restarts. fit() needs the window span >= max(min(minSpanS, confirmMovingS), fitSpanS).
5. OwnMotion / MoverTrust: minPoints is only a floor of 3; the time rules are minSpanS (0.8), the trust window rule (0.8 x windowS) and peopleMotionMinSeconds 0.66 for the closing fit.
6. NearHold "gone": goneT0 set on the first clear-and-inside frame, cleared otherwise; gone when t - goneT0 >= goneS. WorldTracks: missing -> gone after missDropS only.
7. InitialAnchor / PlaneAnchor: t0 / spanS = seconds since the first valid frame (PlaneAnchor accumulates dt on every frame once the first fit is valid); value usable from initialAnchorMinS and at least 2 samples, frozen from initialAnchorS and at least 2 samples.
8. Per-frame smoothing: w = 1 - (1 - a)^(dt / refFrameS) when 0 < dt < refFrameS, else a (dt >= refFrameS, dt <= 0 or refFrameS <= 0 give a) for tracking.contactEma, ego.speedEma, geometry.horizonEma and the region bound smoothing (a = 0.5); horizonMaxStep x dt / refFrameS.
9. Tones: beepT0 (first frame of the current beeping streak, nil when none); policy.lastBeepT = t when t - beepT0 >= tones.streakS. The kind (sector) of a beep stream: for the same driving track keep the current kind; a different raw kind becomes current only after it was the raw kind for kindHoldS (the candidate time restarts when the raw kind changes); a new track or a gap restarts from the raw kind.

Unit tests: the Lab vectors of RnD/tests/test_collision_v26611.py (EMA step response equal at 3 and 10 fps; anchors freeze at the same second at 3 and 10 fps; an approach is established within 0.4 s of each other at 3 and 10 fps; a held item is gone at the same time; a flipping sector line splits the episodes at neither rate) plus a Lab golden: events of the walk 0024 (0-180 s, the phone's frame list) from the Lab run after v26.6.11. Commit on the HKA26.3 branch.
```
