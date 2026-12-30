# HKA26.3: the app side of Lab HKL26.6

**Status:** approved plan (user, 2026-12-28: "do a detailed, deep, grounded in research and correct logic evaluation plan for HKA26.3"). This replaces the draft that was collected one section at a time; that draft stays in git history (main 371f9a6).
**Branches:** `HKA26.3` (app, from main 371f9a6) and `HKL26.6` (Lab, phase L1).
**Workers:** Sonnet in the Xcode session for phases A0-A2, a Sonnet Lab worker for L1; Opus reviews each phase.
**How we work:**
- The first commit on HKA26.3 is the version bump (A0.1).
- Each numbered step is one commit, with a dated line in the Progress log at the end of this file (as in HKA26.2).
- Build Debug with `-O`: the rule stages are about 35x slower at `-Onone` (Apple DECISIONS, X0-X9).
- Results outside expectations are logged as known issues and do not block (user rule).

Lab contract: `RnD/lab/CONTRACTS.md`. Parity: `common/docs/device-parity.md`. Recording format: `common/docs/iphone-recording.md`.

## Why now, and the order
The user moved to Xcode before the Lab's v26.6.12, because the Lab is waiting on the phone:
1. **Chest-center crashes.** The crash is really any portrait feed (below). Until it is fixed there are no center or portrait walks.
2. **The phone's output depends on its frame rate.** The app still counts frames, so what it says changes with thermal state. Lab v26.6.11 made the rules time-based; until the app has the same rules, app-vs-Lab comparisons mix rule differences with frame-rate effects.
3. **The Lab can't split a difference into model stage vs rules** without the phone's per-stage record. Its cost work also needs the resources record.
4. **ARKit and live guidance are not always on.** Live-only sessions never run ARKit, so walks 0024 and 0026 ran the legacy pose, and 0029 has no live sidecars.

So the order is:
- **A0:** fixes that need nothing from the Lab: crash, ARKit and live always on, Settings, version, `poseSource`, resources.
- **L1:** the Lab's parity kit for v26.6.11, built in parallel with A0.
- **A1:** the port of v26.6.11.
- **A2:** the stage record.

The four ARKit ports the Lab ships as selectable-but-off wait for the freeze (user decision, 2026-12-28; appendix), so they are ported once, in their final form, after v26.6.12's re-tune decides.

## Verified facts this plan builds on (code read 2026-12-28, main 371f9a6)
| Fact | Where |
|---|---|
| **Portrait crash, most likely site:** the depth model's portrait input is 352x640 and its output 88 wide x 160 tall. `HkmDepth.stored` resizes it to the fixed grid 120x68. The float `Resize.area` has `precondition(sx >= 1 && sy >= 1, "INTER_AREA upscaling is not ported")`, so widening 88 to 120 traps. `try?` around the depth call can't catch a precondition. Landscape output (160x88) only shrinks, so it passes. | `LiveWorkflow.swift:286-289`, `HkmDepth.swift:18-20,59,101`, `Raster.swift:123-126` |
| The 8-bit `Resize.area` already ports OpenCV's upscale path (`areaUpTaps`, `areaUp`); only the float version is missing. The Lab calls `cv2.resize(m, (120, 68), INTER_AREA)`. | `Raster.swift:110-200`, `RnD/lab/stages/inference.py:140-144` |
| The mount side never sets the orientation: side only names the recording, fills the header and sets `latOff` (center = 0). The orientation comes from how the phone is held. A center chest mount is worn upright, so it gave the first portrait live run (0030 / 0031: 960x1280, rotation 90, crash 1.1 / 1.6 s, before the first full-frame `frame` timing line). | `RecordingNamer.swift:52`, `CaptureFeedWorkflow.swift:663`, `LiveWorkflow.swift:368`, `Settings.swift:86-96`, `Camera.iphone.swift:534-541` |
| Open question for the device log: HKA26.2's X9 smoke run "portrait, LiDAR" ran cleanly, and none of these files changed since. The symbolicated `.ips` decides. | `HKA26.2.md:387-391` |
| Every other step of a portrait frame was traced and is shape-safe: motion 160x90, K rotation, the seg canvas 736x1280 with the 240x320 grid, the LiDAR grid, and engine setup. `gridPortrait` [240, 427] in the config is never read; Swift computes 240 x round(240·H/W). | `LiveFrontEnd.swift:86-169`, `SegFrontEnd.swift:220-225`, `DepthMapRotation.swift:50-61` |
| ARKit runs only when Capture feed is on, the ARKit toggle is on, the camera is Wide and ARKit is supported. A live-only session never runs ARKit. | `Camera.iphone.swift:202-214`, `ARKitCapture.swift:22,48-73` |
| Live guidance is the setting `LiveSettings` "live.guidance" (default on). It is read at three places. | `LiveWorkflow.swift:25-31`, `Camera.view.model.swift:51`, `Camera.iphone.swift:211`, `Main.view.swift:85,108-116` |
| `poseSource` is in neither the timings nor the live header (`labVersion` is in both). `LiveSidecarInfo` is built before the first frame decides ARKit. | `SidecarRecords.swift:35-58,62-106,196-211`, `LiveWorkflow.swift:126,177` |
| The live path writes **no** events export: `Finish` runs only in `Pipeline.run` and `LiveRunner.finish()`, and `endRun` calls neither. What is spoken is already right (`text` at hand-off). | `Finish.swift:98-212`, `Pipeline.swift:46`, `LiveRunner.swift:190-193,230-232`, `LiveWorkflow.swift:356-360,395-402` |
| The noCut retro-merge appends to the emitted event's `text`, sets `merged`, and has no `unspoken`. | `Policy.swift:736-753` |
| The app bundles `hkm-v26.5.22.json`. Its name is hard-coded, and a test pins its `labVersion` and sha. Swift reads `collision` / `worldmap` / `sounds` as JSON trees with built-in defaults (`cfg["x"].int ?? 2`), so a key missing from a new export falls back **silently**. | `DeviceConfig.swift:14,20-22,51`, `S1FrontEndTests.swift:86-99` |
| The golden corpus is 6 windows (12 s) of `Chest-left-iphone-0014` at 6 fps from Lab v26.5.22. There is no walk-level golden. The Lab's device-parity test is xfail until it is re-captured. | `common/fixtures/parity/README.md`, `RnD/docs/plans/v26.6.11.md` §6 |
| Resource sampling in the app is only `thermalState`. The `phys_footprint` code exists only in the benchmark target. There is no battery, CPU or MetricKit code. | `LiveWorkflow.swift:482-483`, `HackEyeBenchmarks.swift:681-711` |
| Plane anchors are stamped `HostClock.now()` and reach only the telemetry; LiveWorkflow never sees them (this matters for the deferred floor-height port). | `ARKitCapture.swift:150-161,187-209`, `CaptureFeedWorkflow.swift:265` |
| App version: `MARKETING_VERSION = 26.1`, `CURRENT_PROJECT_VERSION = 1` on the app target. | `project.pbxproj:720,738,763,781` |
| Tests: targets HackEyeTests, HackEyeUITests and HackEyeBenchmarks; the scheme `HackEye`. The parity fixtures are rsynced into the bundle by a build phase. | `project.pbxproj:335-413,499-516` |

## Phase A0: unblock the device (app only; nothing needed from the Lab)

### A0.1 Version 26.3 (first commit)
```
Set the HackEye app target (Debug + Release) MARKETING_VERSION = 26.3 (project.pbxproj:738,781). CURRENT_PROJECT_VERSION = the build count within the milestone: 1 now, +1 per device build handed to the user (:720,763). Leave the test / benchmark targets at 1.0.
Add a unit test that reads Bundle.main CFBundleShortVersionString and compares it with a constant AppMilestone.version = "26.3" (update the constant with each milestone bump).
Add to Apple/docs/DECISIONS.md "How we work": every HKA<YY>.<major>[.<minor>] branch sets MARKETING_VERSION to <YY>.<major>[.<minor>] in its first commit.
Commit "HKA26.3: version 26.3".
```

### A0.2 Portrait crash (top priority)
```
Bug: the live analysis dies on the first analysed frame of a portrait feed (walks Chest-center-iphone-0030 / 0031: 960x1280, rotation 90). Most likely site, from a code read: HkmDepth.stored (HkmDepth.swift:59) -> Resize.area(ImageF32) (Raster.swift:123-126) with the portrait depth output 88x160 -> grid 120x68; the width is upscaled (sx = 88/120) and the precondition "INTER_AREA upscaling is not ported" traps (try? can't catch it).

1. Confirm first. Reproduce on the iPhone 12 Pro Max held upright (portrait), live guidance on. Take the crash log (Xcode > Devices and Simulators > View Device Logs, or Settings > Privacy & Security > Analytics Data > HackEye-*.ips), symbolicate it and read the faulting frame. If it is NOT Raster.swift:126, stop and report the frame before changing anything.
2. Fix: port OpenCV's INTER_AREA non-area branch for float to Resize.area(ImageF32). OpenCV (imgproc/src/resize.cpp, cv::resize) takes the area-average path only when BOTH scale factors are >= 1 (a downscale on both axes). Otherwise it runs resizeGeneric_ with linear taps computed in "area mode": for each destination index d, s = floor(d * scale), f = (d + 1) - (s + 1) / scale, f = f <= 0 ? 0 : f - floor(f), clamped at the edges. For float images the coefficients stay float (HResizeLinear<float,float,float> / VResizeLinear<float,float,float>: no INTER_RESIZE_COEF_SCALE fixed point, no rounding). This is the case here: the width goes up 88 -> 120, so BOTH axes take the linear area-mode taps, including the height going down 160 -> 68. That is not an area average, and it must match cv2 exactly. Reuse the index / f / edge logic of areaUpTaps (Raster.swift), but with Float weights (1 - f, f) and no 2048 scale. Keep the current float area path for both-axes downscale unchanged.
3. Tests (unit, simulator):
   a. Lab vectors: the Lab generates cv2.resize(m, (120, 68), interpolation=cv2.INTER_AREA) for a fixed float32 88x160 map (m[y, x] = sin(0.37 x) + 0.01 y^1.5 + a NaN at (5, 7) and a 0 at (40, 60)), and for 160x88 -> 120x68. Store both as .npy in HackEyeTests/Fixtures/resize/ (the Lab writes them with a tiny script under RnD/tools/ and commits that script with the vectors). Assert equal within 1 float ulp, and that NaN positions propagate as cv2 does.
   b. Front end per orientation: for each of portrait, portraitUpsideDown, landscapeLeft and landscapeRight, and for both backends (ARKit 1920x1440 capturedImage, AVCapture 1920x1080), run LiveFrontEnd + HkmDepth.stored + the LiDAR grid on synthetic buffers and assert the grid shapes: depth 120x68 in every orientation; seg grid 240 x round(240*H/W).
   c. Precondition audit: list every precondition / fatalError reachable from the first live frame (Raster.swift:20,53; MotionTrack.swift:47; LiveRunner.swift:171; Stages.swift:213-303; Observer.swift:106-472; Finish.swift:143). For each one, write in the commit message whether it depends only on the config, or on the frame geometry. Any geometry-dependent one gets a test in (b).
4. Device: a 2-minute Chest-center walk (portrait) and a 1-minute walk in each of the other three orientations, live guidance on: none crash, and each recording has its timings "frame" lines and a live "end" line.
5. Log the cause (with the .ips frame), the fix and the tests in Apple/docs/DECISIONS.md. Commit "HKA26.3: portrait depth grid (float INTER_AREA upscale)".
```
Lab notes, owed in L1:
- The portrait depth grid is 120x68, the landscape shape, squashed. That matches the Lab, so it is parity, not this bug; the pre-plan §6 decides whether portrait should get 68x120.
- Check that the Lab's seg grid for a portrait recording is 240x320, the same as Swift.

### A0.3 ARKit always on (live-only sessions included)
```
ARKit is the session on every supported device, whether or not Capture feed is on. Remove the opt-in.
1. Remove the "ARKit" toggle and its key: CaptureSettings.Key.arkit / var arkit / current() (CaptureSettings.swift:36,50,62), Main.view.swift:83,100-105. On first launch delete the stored "arkit" UserDefaults key (a one-time migration, idempotent).
2. Backend choice (Camera.iphone.swift:202-214): ARKit when the camera is .builtInWideAngleCamera AND ARWorldTrackingConfiguration.isSupported, for Capture feed, Live guidance or both. Otherwise AVCapture, as today. ARKitCapture keeps its configuration: gravity alignment, horizontal planes, .sceneDepth when supported, the 4:3 30 fps format (ARKitCapture.swift:48-73).
3. Fallback reasons go in the telemetry header and the timings / live headers: "arkitUnavailable": "unsupported" | "camera" (not the Wide camera) | "sessionFailed" (ARSession didFailWithError -> restart on AVCapture, mark the part).
4. Live-only sessions now get ARKit, so the live pose is ARPoseTrack (LiveWorkflow.swift:177) on every Wide-camera session.
5. Update common/docs/iphone-recording.md (§5 ARKit mode is the default; the fallback cases) and device-parity.md §5.
Tests: default backend ARKit with no setting stored; fallback for isSupported false and for a non-Wide camera; the migration removes the key; the header carries arkitUnavailable on fallback. Device: a 2-minute live-only walk -> telemetry has arpose lines, timings / live headers say poseSource "arkit" (A0.6).
Commit "HKA26.3: ARKit always on".
```
Effect to measure (E4): in a live-only session the depth source changes from the AVCapture LiDAR stream (320x180) to ARKit `sceneDepth` (256x192), and the video from the AVCapture format to ARKit's 1920x1440. That changes the input of the one-shot `plane-lidar` anchor and the seg canvas padding. Both are handled by the existing code (traced). Whether the output moves is measured on the comparison walks, not assumed.

### A0.4 Live guidance always on
```
Live guidance runs on every camera session; it is no longer a setting.
1. Remove LiveSettings (LiveWorkflow.swift:25-31) and the "Live guidance" toggle (Main.view.swift:85,108-114). Readers: Camera.view.model.swift:51 -> live = true; Camera.iphone.swift:211 -> useLidar = lidarDevice != nil (the AVCapture fallback still uses the LiDAR whenever the device has one); Main.view.swift:116 -> the condition no longer depends on it.
2. LocationRecorder.requestAuthorizationIfNeeded() moves to the first camera start (it ran when the toggle was switched on).
3. Migration: delete the stored "live.guidance" key on first launch.
4. Capture feed stays a separate choice (recording on / off). Every recording therefore has .live.jsonl and .timings.jsonl.
5. Update iphone-recording.md §1 / §10 (the live and timings sidecars are always written with a recording) and device-parity.md §4.
Tests: the live workflow starts with no key stored, and with the old key stored false (migration removes it, live still runs); a capture recording writes both sidecars. Device: a 1-minute recording -> both sidecars exist.
Commit "HKA26.3: live guidance always on".
```

### A0.5 Settings tab (mount form + app version)
```
MainView becomes a bottom TabView:
- "Cameras" (SF Symbol camera): the Capture feed toggle and the camera list. The ARKit and Live guidance toggles are gone after A0.3 / A0.4.
- "Settings" (SF Symbol gearshape), top to bottom: Location picker, Side picker, Height stepper with Clear, moved out of CaptureFeedSettingsView (Main.view.swift:77-178) unchanged: same @AppStorage keys (CaptureSettings.Key.location / .side / .userHeightM), defaults, ranges and labels, always shown. Below them, "Version <CFBundleShortVersionString> (<CFBundleVersion>)" from Bundle.main and, on its own line, "Lab <labVersion>" from the bundled DeviceConfig (the value the timings / live headers write).
Opening a camera reads CaptureSettings.current() as today, so nothing in the capture or live path changes.
Accessibility (VoiceOver is the main user): tab labels "Cameras" / "Settings"; each control keeps its label and hint; the version block is one element read as "App version 26.3, build N, Lab v26.x.y".
Tests: CaptureSettingsTests unchanged and passing; a UI test that the Settings tab shows Location, Side, Height and the version, and that changing Side there changes CaptureSettings.current().side.
Commit "HKA26.3: Settings tab".
```

### A0.6 `poseSource` and the backend in the sidecar headers
```
1. After A0.3 the backend is known when the session is configured, before any frame. Build LiveSidecarInfo (LiveWorkflow.swift:126) after the camera's connect returns the backend, and add "poseSource": "arkit" (ARKit backend) | "legacy" (AVCapture fallback) to TimingsHeader and LiveHeader (SidecarRecords.swift:62-106,196-211), next to the existing labVersion. Also add "arkitUnavailable" (A0.3) when set.
2. The runtime can still drop to legacy mid-run, when frames arrive without frame.arkit (session failure). Add to the timings "end" line "poseUsed": {"arkit": <analysed frames with the ARKit pose>, "legacy": <frames without>}.
3. Update device-parity.md §4.1 / §4.2.
Tests: header fields for both backends; the end counts on a synthetic run that loses ARKit halfway.
Commit "HKA26.3: poseSource in the sidecars".
```

### A0.7 Resources sidecar + memory and CPU per frame
The draft asked for per-queue CPU, which iOS can't give: GCD queues don't own threads. The corrected version:
```
1. <name>.resources.jsonl (spec "hackeye-resources/1"), written by a sampler on its own low-priority queue, once per second while a session runs:
   {"type":"sample","t", "memFootprintMB" (task_vm_info.phys_footprint: the figure jetsam uses), "memAvailableMB" (os_proc_available_memory()), "cpuPct" (whole process, all cores: the delta of user+system time over task_threads()/thread_info(THREAD_BASIC_INFO), plus the dead-thread totals from task_info(TASK_THREAD_TIMES_INFO)), "cpuPctNamed": {"<name>": pct} only for threads the app creates itself and names (Thread.name / pthread_setname_np; e.g. the analysis thread if it is a dedicated Thread); everything else in "other", "thermal" (ProcessInfo.thermalState), "battery": {"level","state","lowPowerMode"} (UIDevice.isBatteryMonitoringEnabled = true for the session), "brightness" (UIScreen.main.brightness), "fps" (analysed frames in the last 1 s), "droppedSource" (last 1 s)}.
   Header: device, os, appVersion, labVersion, backend (A0.6), lidar / sceneDepth on, battery level + state at start.
   End: duration, mem p50 / p90 / max, cpu p50 / p90, battery level start / end and the smallest level step seen (the level comes in coarse steps, so the drain rate is only reported for runs >= 30 min), the thermal time line (first t of fair / serious / critical).
2. Per frame, in timings.jsonl "frame": "memFootprintMB", and per stage "cpuMs" next to the existing wall ms: clock_gettime(CLOCK_THREAD_CPUTIME_ID) before and after each stage on the analysis thread (the stages run on that thread). The difference between wall ms and cpuMs is time spent waiting (Neural Engine / GPU / locks).
3. MetricKit: subscribe MXMetricManager.shared at app start; save each MXMetricPayload / MXDiagnosticPayload as Documents/metrickit/<date>-<kind>.json (jsonRepresentation()); the next recording's export includes the files written since the last export. Note in the doc: payloads are daily aggregates delivered up to 24 h later, and the Neural Engine has no separate time or energy figure.
4. Writer rule (as for every sidecar): never block the analysis or capture path. Lines go to a background serial queue with a bounded buffer; when it is full, drop and count; the count is in "end".
5. Spec it in common/docs/device-parity.md as a new §4.3 (resources) and list the file in iphone-recording.md §1 / §10. Move the phys_footprint code out of HackEyeBenchmarks.swift:681-711 into the app and let the benchmark call it.
Tests: sampler fields present and monotonic t; cpuPct of a busy loop on one thread ~ 100 / cores x cores-busy (tolerance 15 points); the writer drops instead of blocking (a stalled sink); CLOCK_THREAD_CPUTIME_ID cpuMs <= wall ms for a stage.
Commit "HKA26.3: resources sidecar".
```
Energy per walk is measured with Instruments (E6), not computed in the app. Instruments' Power Profiler records on-device power by subsystem (CPU, GPU, display, networking). The battery level and MetricKit are only cross-checks.

## Phase L1: Lab parity kit for v26.6.11 (branch HKL26.6; Sonnet Lab worker; runs alongside A0)
1. **Export the device config:** `common/config/device/hkm-v26.6.11.json`, via `docker compose run --rm --entrypoint python rnd tools/export_device_config.py --lab-version v26.6.11`. Check its `collision.version` is v26.6.11 and its sha.
   - **Provisional (2026-12-28):** the app committed `common/config/device/hkm-v26.6.11.json` (sha256 in the file `eaed4ca267d65e251deaaa5125effad3c37ae786fc8d7331964d3546f48fcc89`) from a reviewer export: `RnD/tools/export_device_config.py` at RnD/VERSION v26.6.11, except its `inference.depth` block was copied from `hkm-v26.5.22.json` (the HackEye-Models mount was missing; the depth model is unchanged HKM26.1.6). The Lab re-export (L1.1) must reproduce this sha.
2. **Config key audit (closes the silent-default risk):**
   - List every config key the Swift engine reads. Grep `Apple/Models/Workflows/Live` for the `cfg[...]` / `JSONValue` subscripts with their paths and defaults.
   - Diff that list against the export. Every key read in Swift but missing or renamed in the export gets a row with its Swift default and what the Lab does. Expected rows include: the `*Frames` keys (removed in v26.6.11); `noImu` (`Stages.swift:516-517`, removed in v26.6.4); the `ego.stationary.*` keys; `ego.onePose`; and `ego.setup`, where the frozen file has no key and live is causal anyway.
   - The table goes in this file (A1.1) and becomes the fixture of the A1.1 key test.
3. **Re-capture the golden corpus** at v26.6.11 with `tools/parity_golden.py capture`, then `verify` (byte-exact):
   - The 6 existing 0014 cases (3 windows × lidar / nolidar).
   - **New: `iphone0032-arkit`.** 0032 has ARKit poses and ran the ARKit pose live. Take a 12 s window with a mover, on the phone frame list.
   - **New: `iphone0032-arkit-10fps`.** The same window at 10 fps, the frame-rate check for the port (E3).
   - **New, after the A0.2 device walk: `iphone-portrait`.** A 12 s window of the new Chest-center walk, on its frame list.
   - Remove the xfail on `tests/test_device_parity.py` and on the three `labExact` tests once re-captured.
4. **Walk golden for LiveRunner:** the events (speech, beeps, tones) of 0024 0-180 s on the phone frame list from a v26.6.11 Lab run, stored as `common/fixtures/parity/walks/iphone0024-0-180.events.json` with the run's config sha. The window keeps the fixture to a few MB, so a full-walk replay isn't needed (Lab test clip rule).
5. **Resize vectors for A0.2(3a):** a small script `RnD/tools/resize_vectors.py` writes the two `.npy` cases.
6. **Portrait checks:** the Lab's seg grid shape for a portrait recording (A0.2 note), and a run of the new Chest-center walk once it exists.
7. **Doc fixes:**
   - Done with this plan (2026-12-28): the `iphone-recording.md` pose line, CONTRACTS 7.17 → 7.18 for the v26.6.11 rules, and the `HKL26.6.12+.md` table shift.

## Phase A1: port Lab v26.6.11 (needs L1.1-L1.4)

### A1.1 Config switch + key test
```
1. Bundle common/config/device/hkm-v26.6.11.json (replace hkm-v26.5.22.json). DeviceConfig.resourceName (DeviceConfig.swift:14) comes from one constant DeviceConfig.bundledName; S1FrontEndTests.swift:86-99 pins that constant's labVersion and the manifest sha.
2. Key test: a test target fixture lists (path, swiftDefault) for every key the engine reads (L1.2 table). The test fails when a listed key is absent from the bundled config, unless the row is marked "absent on purpose" with the reason. Every new lookup the port adds goes into the list.
3. Remove the Swift reads of keys the Lab deleted (L1.2 rows marked "deleted in the Lab") so the code follows the Lab, not a stale default.
Commit "HKA26.3: device config v26.6.11".
```

**L1.2 audit result (2026-12-28, condensed; the machine-readable list is `HackEyeTests/Fixtures/config_keys.json`, the test `DeviceConfigKeysTests`).** 814 paths read by Swift; 768 present in the v26.6.11 file, 46 absent (16 absent in both files: the Swift default equals the Lab code default).

| Swift-read key (Swift default) | v26.5.22 -> v26.6.11 | Lab now | Verdict |
|---|---|---|---|
| `roles.confirmFrames` (1), `blocked.confirmFrames` (2), `blocked.obstacle.minWidthFrames` (2), `motion.cut.confirmFrames` (2), `motion.robust.confirmFrames` (2), `roles.nearHold.goneFrames` (2), `source.imageNetFrames` (2), `worldTracks.missDropFrames` (3), `distance.initialAnchorFrames` / `initialAnchorMinFrames` (6 / 3) | removed; `*S` seconds keys added (Part 3) | seconds rules | **A1.3** (the reads stay as they are in A1.1; rows marked "A1.3" in the key test) |
| `motion.minPoints` (4), `minSpanS` (0.6), `trust.minPoints` (4), `robust.minPoints` (5), `tracking.peopleMotionMinSeconds`, `coast.minSpanSeconds` (0.5) | 4->3, 0.6->0.8, 4->3, 5->3, 0.45->0.66, 0.5->0.66 | same | **A1.3** (values). Where a Lab code default differs from the config value (`imageNetS`, `minWidthS`, `blocked.confirmS`, `cut.confirmS`, `goneS` 0.3 vs 0.15; `roles.confirmS` 0.0 vs 0.15) the Swift default must follow the config |
| `defaultMount`, `mountPresets.*`, `defaultHfovDeg` | -> `defaultCamera {mount, horizon, cameraHeightM}` | `default_camera`; `mount` ignored, label "chest" | **done in A1.1** (reads `defaultCamera`; `settings.mount` follows the Lab's label) |
| `distance.depthRayModel`, `distance.itemLens`, `worldmap.lateralModel` | deleted (v26.6.3) | pinhole only, `geometry = tilt` | **done in A1.1** (reads removed; the fisheye item geometry is gone) |
| `horizon.source` / `gravityWeight` / `levelTauS` | deleted (v26.6.4) | only the absolute horizon | **done in A1.1** (`HorizonGravity` removed) |
| `ego.sensors`, `ego.onePose`, `ego.cadenceSource`, `ego.stationarySource`, `ego.stationary.*`, `calibration.noImu.*` | deleted (v26.6.4) | IMU always; one pose always; cadence / stationary = IMU; no flow-only pass | **done in A1.1** (reads and the `noImu` branch removed; the flow stationary estimate removed) |
| `ego.poseSource` | "legacy" -> "auto" | v26.6.7 | **A1.2** (done before A1.1) |
| `worldmap.traffic.mode` | "mobile" -> "on" | "on" / "all" / "mobile" enable | **done in A1.1** (`Traffic.enabled` accepts "on") |
| 16 keys absent in both files (`motion.trust.holdS/keepS/maxLookS`, `ego.gps.speed*Scale`, `distance.plane*`, `depthWitnessMinEgoSpeed`, `roles.mapCorridorMarginM`, `depthLevelMode`) | never in a file | Lab code default = Swift default | absent on purpose (rows with the reason) |
| `inference.seg.resampleGoPro` | dropped (v26.6.2) | not read | nothing to remove |

Every `"mobile"` flag became `true` (`motion.trust/robust.enabled`, `cells.mode`, `roles.nearHold/sideHold/peopleBeside/thinPole.enabled`, `tracking.relink.enabled`, `speech.*`): same behaviour (`modeOn` reads a bool by truthiness; `s.mobile` is true on the phone), except `traffic.mode` (a string compare, fixed).

New keys Swift does not read: the A1.3 `*S` keys (above); the deferred ARKit-port defaults (`ego.gps.speedFrom` "doppler", `worldmap.poseFrom` "speed", `worldmap.alignWithArkit` "full", `depth.cameraHeight.source` "lidar", `ego.arkitWalk.auto` false: all equal what the app does, appendix); `ego.setup*` (hard-coded in `LiveRunner.swift:102/120/147`: causal, 30 s window, 6 s margin; the lead is the samples received so far); `ego.arkit.minPoses` / `minNormalFrac` (A1.2 reads them); `speech.noCut.unspoken` (A1.4). Part 4 (default-on Lab changes without a key): `Fusion.enabled` "on" (fixed), `Imu.minCourseFixes` fallback form (no phone effect, not touched), merged phrase export (A1.4), the frame-rate rules (A1.3).

### A1.2 Accept `poseSource` "auto" / "arkit"
```
Stages.swift:302-303 and Finish.swift:143 precondition poseSource == "legacy". Accept "legacy" | "arkit" | "auto": "auto" and "arkit" both mean ARPoseTrack when the runner has one, else legacy (what the app already does live, LiveWorkflow.swift:177,306); "legacy" ignores ARKit. The resolved value goes into the A0.6 counts.
Tests: the three values on a golden case with and without arpose.
Commit "HKA26.3: poseSource auto".
```

### A1.3 The frame-rate independent rules (Lab v26.6.11, byte-for-byte)
Spec: `RnD/lab/CONTRACTS.md` 7.18 and `RnD/docs/plans/v26.6.11.md` §1 / §4. Lab test vectors: `RnD/tests/test_collision_v26611.py`.
```
Config (now in the bundled v26.6.11 file): removed roles.confirmFrames, blocked.confirmFrames, blocked.obstacle.minWidthFrames, motion.cut.confirmFrames, motion.robust.confirmFrames, roles.nearHold.goneFrames, worldTracks.missDropFrames, source.imageNetFrames, distance.initialAnchorFrames, distance.initialAnchorMinFrames. Added perception.refFrameS 0.33, roles.confirmS 0.15, blocked.confirmS 0.15, blocked.obstacle.minWidthS 0.15, motion.cut.confirmS 0.15, motion.robust.confirmS 0.6 / missResetS 0.3 / fitSpanS 1.2, roles.nearHold.goneS 0.15, source.imageNetS 0.15, distance.initialAnchorS 1.65 / initialAnchorMinS 0.65, tones.streakS 0.15 / kindHoldS 0.3. Changed motion.minPoints 3, motion.minSpanS 0.8, motion.trust.minPoints 3, motion.robust.minPoints 3, tracking.peopleMotionMinSeconds 0.66, coast.minSpanSeconds 0.66.

Swift sites (verified 2026-12-28) and the change, mirroring the Lab:
0. Engine/core: emaWeight(a, dt, refFrameS) = 1 - (1 - a)^(dt / refFrameS) when 0 < dt < refFrameS, else a (dt >= refFrameS, dt <= 0, or refFrameS <= 0 give a).
1. Confirmations (Types.swift Item roleRun:140 / proxRun:153 / presentRun:155, Track presentRun:271 / roleRun:273 / featureFrames:285 / proxRun:288 -> roleT0 / proxT0 / presentT0: Double?, featureS, featureLastT; Item roleS / proxS / presentS). tracking_confirm Stages.swift:1385-1418 (non-keyframe copy 1393-1394, unseen reset 1439): roleT0 = t when the role changes or is nil; roleS = t - roleT0 (0 on the first frame); proxT0 nil when not a proximity item else set once, proxS = t - proxT0 or -1; presentT0 set on the first tracked frame, presentS = t - presentT0; unseen resets all three. present increments elsewhere become presentS = t - presentT0: Stages.swift:847,870,1102-1103, Coast.swift:177-178, Hold.swift:166-167. Confirmed = seconds >= roles.confirmS - 1e-9 at Policy.swift:146 (confirm) and its uses 520, 606, 782; worldmap_keeps Stages.swift:1425; near_soft 1696; NearHold.observe Hold.swift:50,54. featureS (Stages.swift:1341-1344): += min(t - featureLastT, 1.0) on each lane-feature keyframe after the first; "under" needs featureS >= roles.confirmS.
2. blocked (Stages.swift:1620-1638, state State.swift:202,206, resets 383,1662,1664): confirmed when t - blkStartT >= blocked.confirmS. Obstacle width (StaticMap.swift:354,421,889): the span from the first to the last frame with width >= minWidthM inside recentS must be >= minWidthS, with at least two such frames.
3. cut (PolicyMovers.swift:142-174, state Policy.swift:131): cutT0 set on the first "into" frame, reset on a frame that is not; fires when t - cutT0 >= confirmS.
4. RobustMover (Motion.swift:148-271): runT0 set when the verdict kind changes; established when t - runT0 >= robust.confirmS; missT0 set on the first frame without a verdict, cleared on a verdict; t - missT0 >= missResetS restarts the run (replaces `st.miss >= 2` at :270). fit (:171-173, :217) needs the window span >= max(min(minSpanS, confirmMovingS), fitSpanS) and >= 3 points.
5. OwnMotion (Motion.swift:301-302,366) and MoverTrust (:53,97-105): minPoints is a floor of 3; the time rules carry the rest (minSpanS 0.8; the trust window rule 0.8 x windowS). peopleMotionMinSeconds 0.66 (Stages.swift:843,927; Tracking.swift:116-137). coast.minSpanSeconds 0.66 (Coast.swift:47-48,84).
6. NearHold gone (Hold.swift:28,42,150-155): goneT0 set on the first clear-and-inside frame, cleared otherwise; gone when t - goneT0 >= goneS. WorldTracks (WorldTracks.swift:131,156,423): drop on missDropS only; also remove missDropFrames from the defaults string at Finish.swift:93.
7. source.imageNetS (StaticMap.swift:1037,1047): presentS < imageNetS instead of presentRun < netFrames.
8. PlaneAnchor (Depthscale.swift:221-258; update gets dt from Stages.swift:771, unused today): spanS accumulates dt on every frame once the first fit is valid; usable from initialAnchorMinS with >= 3 samples; frozen from initialAnchorS with >= 3 samples. (InitialAnchor is not ported on the phone, Depthscale.swift:8; nothing to do.)
9. Smoothing with emaWeight: contactEma Stages.swift:852-854; speedEma Motion.swift:534 (called Stages.swift:982); horizonEma and horizonMaxStep x dt / refFrameS Stages.swift:490-493; region bounds alpha 0.5 Surface.swift:113-117 (called Stages.swift:470,472). dt = this frame's t - the previous analysed frame's t.
10. Tones (Stages.swift:1692-1693, State.swift:216; Tones.swift:95,185-189): beepT0 = first frame of the current beeping streak, nil when none; lastBeepT = t when t - beepT0 >= tones.streakS. Sector kind: for the same driving track keep the current kind; a different raw kind becomes current only after it has been the raw kind for kindHoldS (the candidate time restarts when the raw kind changes); a new track or a gap restarts from the raw kind.
Leave perception.keyframeEvery as is (class B; Stages.swift:1028 preconditions it is 1).

Tests: port every test of RnD/tests/test_collision_v26611.py with its numbers (EMA step response equal in time at 3 and 10 fps for a = 0.05 / 0.3 / 0.5; anchors usable / frozen at the same second at 3 and 10 fps; wide obstacle span; approach established within 0.4 s of each other at 3 and 10 fps; held item gone at the same time; a flipping sector line splits no episode; beep streak in seconds; the config has no *Frames keys).
Commit "HKA26.3: frame-rate independent rules (Lab v26.6.11)".
```

### A1.4 Merged events in the export (golden parity only)
```
Policy.swift:736-747 (retro merge into an emitted event): keep ev0["text"] as it was handed to the speech queue; put the appended phrase(s) in "unspoken" (joined with ", "); "merged": true. The merge into a queued event (749-753) is unchanged: that text hasn't been spoken yet. Same shape as CONTRACTS §7.3p / §7.15. Nothing changes in what is spoken; only the events export (Finish) differs, which the golden S6 test compares exactly.
Commit "HKA26.3: merged events shape".
```

### A1.5 Parity gate
```
Point the parity build phase at the re-captured corpus (L1.3). Green, on simulator and A14:
- every case's stage writes within device-parity §3, events / hazards exact (S6EventsTests);
- the 0032 ARKit case and its 10 fps twin (the frame-rate check: the Lab's numbers for the same inputs);
- LiveRunnerTests batch equivalence + causal on the new corpus, and the 0024 0-180 s walk golden (events exact);
- the A1.3 unit tests and the A1.1 key test.
Commit "HKA26.3: parity v26.6.11 green".
```
**HKA26.5 26.5.1 (2026-12-30):** A1.5 is carried out by HKA26.5 26.5.1 on the v26.7.0 corpus (live-path harness, no known issues). The 0024 walk-golden item is retired: `walks/iphone0024-0-180.events.json` holds events only, no inputs (the 0024 grids are Lab-made and 0024 predates the stage record); the cold / warm stage-record walks of HKA26.5 26.5.5 replace it.

## Phase A2: per-frame stage record (`hackeye-stages/1`)
Why: the app and the Lab agree on only 42-59 % of speech (R7). Without the phone's grids the Lab can't tell whether a difference comes from the model stage (Core ML int8 + hardware front end vs PyTorch) or from the rules. The user's approach (2026-12-27) is to record everything first, accept the fps cost, and trim later based on E5.
```
1. Move the canonical encoders Canon (GoldenReplay.swift:19), SceneCanon (:250) and ObjectCanon (ObjectCanon.swift) from HackEyeTests/Parity into the app target (Live/Sidecars/Canonical/), so the record and the golden tests share one encoder; the tests import it.
2. <name>.stages.jsonl, one line per ANALYSED frame: {"type":"frame","i","src","frameT","t","binOffset","binLength","stages":{<stage>:{<attr>: canonical}}} with the same stage names, `writes` attributes and canonical values as the corpus (device-parity §2.1: dataclasses -> dicts, sets -> sorted lists, arrays < 4096 elements -> lists, larger -> digest {shape, dtype, mean, min, max, sha256}). Header: spec, name, configSha256, labVersion, poseSource, the stage list, skipped attrs with reason, grid shapes and dtypes. End: frames written, frames dropped, bytes.
3. <name>.stages.bin (little-endian, appended at binOffset): the seg class grid exactly as setup() receives it (uint8, 240 x gh) and the stored depth grid (float16 120x68), plus the model's raw seg output digest in the jsonl.
   Size: 240x135 u8 (32.4 KB, landscape) + 120x68 f16 (16.3 KB) = ~49 KB / frame -> ~0.5 GB / h at 3 fps (the LiDAR file is ~9 GB / h).
4. Writer: the same never-block rule (bounded queue, drop + count). A DevDebug switch turns the record off (default on while recording).
5. Spec it as device-parity.md §4.4 and list it in iphone-recording.md.
Tests: for a golden case, the record's stage writes equal the corpus stages/*.jsonl (the same encoder, so byte-equal); the bin round-trips to the grids the runner used; the writer drops under a stalled sink.
Commit "HKA26.3: stage record".
```
Lab side (owed after the first walk with the record): import `stages` + `resources`, add a "replay on the phone's grids" mode for a stage-by-stage diff, and a resources panel next to "Cost (app timings)". This belongs to the pre-plan, v26.6.17 after the shift.

## Evaluation
Each gate states what it proves, how it is measured, and the pass rule.

| # | What it proves | How | Pass |
|---|---|---|---|
| **E1** Unit + parity | the port is the Lab's code on the Lab's inputs | Every phase: unit, parity golden (device-parity §3), LiveRunner, UI tests, on the simulator and the A14. The S1 model checks stay: seg ≥ 99.5 % identical cells, depth median ≤ 2 %, p95 ≤ 5 %. | all green |
| **E2** Crash closed | any orientation runs | A0.2 step 4: portrait 2 min, the other three orientations 1 min each, live guidance on; the `.ips` cause in DECISIONS | no crash; every recording has timings `frame` lines and a live `end` |
| **E3** Frame-rate independence | the app's output moves with fps only as much as the Lab's does | The 0032 case on the phone list and at 10 fps (A1.5) equals the Lab's output for the same inputs. Identical rules on identical inputs give identical events, so the Lab's `fps_sweep` result (v26.6.11.md §5) carries over to the app and no field sweep is needed. | exact per §3 |
| **E4** Field comparison | the app on real walks after A0 + A1, against HKA26.2 | iPhone 12 Pro Max, Chest-left, 10 min each on the 0024 and 0026 routes, plus one Chest-center walk. Start cool (thermal nominal), same time of day, brightness fixed, all sidecars on. Report with `Apple/tools/run_metrics.py` (DECISIONS "HKA26.3 run metrics"): CPU ms per frame (raw and unthrottled), throttle factor and onset, accelerator ms per frame, background cores, load cores and the heat at each thermal transition; per-stage ms and cpuMs p50/p90; mem max; speech / beeps / tones per 100 m (ARKit distance), `poseSource` and `poseUsed`. Baseline 0026: preprocess 114, worldmap_step 83, detection 78, seg 56, motion 20, depth 16 ms (p50); serious from minute 2-4. The Lab runs `app_parity` (speech share, tones ratio) and the consistency table on these walks. | measured and logged; no pass rule. `app_parity` is the Lab's 0.90 target, reported, not gated here |
| **E5** Record overhead | the price of A0.7 + A2 | Same route, 5 min, cool start, ABAB: record on, off, on, off (alternating cancels drift in temperature and battery). Report, with `Apple/tools/run_metrics.py`: Δ CPU ms per frame (unthrottled), Δ background cores, Δ load cores (= Δ heat input), the throttle onset of each run (fps and time to serious follow from these; DECISIONS "HKA26.3 run metrics"). Indoor version done 2026-12-29. | logged in Apple DECISIONS; any penalty accepted (user rule), the trim decision later |
| **E6** Energy | the real energy cost per walk | One 30-min walk with an Instruments Power Profiler trace (CPU / GPU / display / networking power on the device), plus the battery drop and its step. MetricKit payloads the next day as a cross-check. | logged; feeds the pre-plan phone-cost work (target totalMs p50 < 250 ms, 10 fps goal) |
| **E7** Accessibility | the Settings tab works with VoiceOver | Accessibility Inspector audit on both tabs, then a VoiceOver walkthrough on the device: change Side and Height, read the version | no audit issues; every control reachable and labelled |

**HKA26.3 is done when** E1, E2, E3 and E7 pass and E4-E6 are measured and logged (results outside expectations are logged as known issues, without blocking the release), and these docs are updated: DECISIONS, device-parity §4.1-4.4, iphone-recording, and this plan's Progress log.

**Then:** squash-merge HKA26.3 into main. The Lab continues on HKL26.6 with v26.6.12, using the E4 walks, which are the first with the always-on ARKit / live, the resources record and the stage record.

## Data the user records
- **After A0:** the Chest-center walk (E2, L1.3 portrait case).
- **After A1 + A2:** the 0024 and 0026 route repeats (E4), the ABAB overhead walks (E5), and one 30-min energy walk (E6).
- **Still owed from the pre-plan §7:** subway-station stairs, and dusk or a yawed mount.

## Appendix: deferred to the freeze (user decision 2026-12-28)
These four Lab changes ship **selectable, default off** (v26.6.6, v26.6.8-10), so porting them now changes nothing the phone says. v26.6.12's joint re-tune decides whether each one flips, and may change it. They go into the consolidated freeze prompt (pre-plan, v26.6.18), ported once in their final form. The prompts below are kept, corrected after the 2026-12-28 code check: the `alignWithArkit` default, `poseFrameDeg`, the plane clock, and line numbers. Re-verify them against the Lab at the freeze.

### Port the position speed (Lab v26.6.6; do it when the Lab flips `ego.gps.speedFrom` to `"position"`)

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

### Port the ARKit position into the world map (Lab v26.6.8; do it when the Lab flips `worldmap.poseFrom` to `"arkit"`, or to keep the key selectable)

Today the app does NOT feed the ARKit position to its map: `Stages.arkitHeading` (`Stages.swift:970`) stores `f.egoPose = ["poseX", "poseY"]` only as a sidecar value (`Finish.swift:52`), and `PoseTracker.advance` (`WorldMap.swift:51-60`) integrates `ego.speedMps` (the ARKit chord speed) along `ego.headingDeg` (the ARKit yaw + offset). `WorldTracks.step` takes `s.world` (`Stages.swift:1503`), the same dead-reckoned pose. The Lab ships `worldmap.poseFrom` selectable (default in `RnD/docs/plans/v26.6.8.md`). Port it behind the key, byte-for-byte with `RnD/src/engine/worldmap/pose.py` and `map.py`.

```
Add worldmap.poseFrom ("speed" | "arkit"), worldmap.alignWithArkit ("full" | "small" | "off", default "full" = the same alignment as without ARKit), alignArkitDeg (0.5), alignArkitShiftM (0.1) to the Swift worldmap config (read from the frozen device config).

1. Stages.worldmapStep: the frame's ego dictionary (frame_in) gets "poseX" / "poseY" (the rounded f.egoPose values) only when s.arPose != nil AND worldmap.poseFrom == "arkit". Nothing else changes in the ego block.
2. PoseTracker (WorldMap.swift): init takes the worldmap config; add var arUsed = false, arAnchor: (x, y, sinH, cosH, poseX0)?, arPy0. advance(): run the dead reckoning exactly as today (wm.advance), then arUsed = false; if poseFrom == "arkit" and ego has poseX and poseY (non-null): on the first such frame set arAnchor = (wm.x, wm.y, sin(r), cos(r), poseX) with r = radians(ego.poseFrameDeg ?? h) (pose.py:50-52: the start frame's forward is the run's heading poseFrameDeg when given) and arPy0 = poseY; then dx = poseX - poseX0, dy = poseY - arPy0; wm.x = ax + dx*cos + dy*sin; wm.y = ay - dx*sin + dy*cos (sin / cos of the anchor frame's heading); arUsed = true. Return (wm.x, wm.y, h). A frame without poseX (a later ARKit segment, a gap) is plain dead reckoning from the last placed pose.
3. WorldMap.align: let ar = poseTracker.arUsed; mode = ar ? cfg alignWithArkit (default "full") : "". After the base score: if !alignOn || mode == "off" return (pose, base). Mode "full" (or no ARKit) = today's alignment unchanged. With mode "small": deg = min(alignDeg, alignArkitDeg) and sh = min(alignShiftM, alignArkitShiftM) before the candidate loops (everything else as today).
4. s.world (DeadReckoner) already takes the map's corrected pose ("one pose"), so memory and WorldTracks share it.

Unit tests: the Lab vectors of RnD/tests/engine/worldmap/test_pose_arkit.py (incl. test_pose_frame_deg_rotates_the_start_frame and test_align_off_with_arkit_applies_no_correction_and_small_is_bounded; heading 90 -> x along the ARKit forward; anchor at the dead-reckoned pose of the first ARKit frame; a 3-frame gap dead-reckons and returns to the ARKit track; the default ignores poseX) plus a Lab golden of the map pose on the walk 0024 (first 120 s) within 0.05 m. Commit on the HKA26.3 branch.
```

### Port `depth.cameraHeight.source` and the ARKit floor-plane camera height (Lab v26.6.9; to keep the key selectable, or when the Lab flips the default)

Today the app's camera height is the LiDAR ground plane's median when measured, else the setting / phone prior: `Stages.cameraHeightM` (`Stages.swift:498-500`, `s.lidar?.heightM() ?? s.settings.cameraHeightM`) and `Finish.lidarEgo` (`Finish.swift:14-20`, source "lidar" | "setting", only with a LiDAR). The prior is `HkmCamera.swift:34-38`. The app records the plane anchors, **stamped on the host clock** (`HostClock.now()`, `ARKitCapture.swift:187-209`; the port must convert to the video clock the Lab uses) and **only into the telemetry** (`CaptureFeedWorkflow.swift:265`; LiveWorkflow must be given the plane events) (`ARKitCapture.swift:150-161`, `CameraEvent.plane`, `TelemetryPlane` in `ARKitRecords.swift:163`) but nothing reads them. The Lab ships `depth.cameraHeight.source` selectable; the default stays "lidar" (= what the app does). Port it behind the key, byte-for-byte with `RnD/src/engine/egosignals/arfloor.py` and `RnD/src/engine/pipeline/stages.py` (`_camera_height_setup`, `_arfloor_update`, `_camera_height`, `_camera_height_m`, `_lidar_ego`).

```
Add depth.cameraHeight.source ("lidar" | "arkit-plane" | "auto" | "setting", default "lidar") and depth.cameraHeight.arkitPlane {windowSeconds 10, minSamples 5, marginM 0.5, minBelowM 0.3, maxBelowM 3.0, staleS 5, maxPoseAgeS 0.5, jumpM 0.5, jumpTolM 0.15, jumpHoldS 3} to the Swift config (frozen device config).

1. New Engine/egosignals/ARFloorHeight.swift (port of arfloor.py). Input: the plane anchors the session delivered so far (TelemetryPlane: id, t on the video clock, event, center, extent [x, z], T) and the ARPose track's poses (the full arrays on the Lab; live: what has arrived). Per plane id keep the lines in time order with changed[k] = the time of the last line whose center / extent / T differs from the previous one by more than 1e-4 (changed[0] = t[0]); centreY[k] = (T[k] * [c, 1])[1]; inv[k] = inverse(T[k]) (the 4x4 is the 16 column-major floats, the transpose of the row-major Python array).
2. sample(cut): pose j = the last pose with t <= cut, none if cut - t_j > maxPoseAgeS or its tracking is not normal. cam = the pose translation. For every plane: k = the last line with t <= cut (skip if none, removed[k], or cut - changed[k] > staleS); loc = inv[k] * [cam, 1]; h = cam.y - centreY[k]; the plane counts when |loc.x - c.x| <= extent.x / 2 + marginM and |loc.z - c.z| <= extent.z / 2 + marginM and minBelowM <= h <= maxBelowM; the sample is the largest h (the lowest plane).
3. update(t, cut): sample(max(cut, t)); if it differs from the current median by more than jumpM it is held back (guarded += 1; the pending list keeps samples within jumpTolM of their median, any other sample restarts it; when the pending span >= jumpHoldS and >= minSamples they replace the window), else it is appended and pending cleared; drop samples older than windowSeconds; value = the median of the window, nil under minSamples.
4. RunState: hSource, arFloor (built in setup only for "arkit-plane" / "auto" when the session recorded planes). Stages.egosignalsLookup calls arFloor.update(f.t, arCut) before the visible-ground line. cameraHeight(s) -> (Double?, String): lidar = nil if source is "arkit-plane" / "setting" else s.lidar?.heightM(); when set -> (lidar, "lidar"); else ar = nil if source is "lidar" / "setting" else arFloor.value; -> (ar, "arkit-plane") or (nil, "setting"). cameraHeightM(s) = cameraHeight(s).0 ?? settings.cameraHeightM. lidarEgo emits when lidar != nil OR arFloor != nil, with cameraHeightM / cameraHeightSource from cameraHeight. worldmap Observer takes the ego height when the source is "lidar" or "arkit-plane" on a tilted run.

Unit tests: the Lab vectors of RnD/tests/test_arfloor.py (the truth selection; a plane that appears later is not seen; limited tracking gives no sample; a lone 0.9 m outlier is held, a sustained 2.5 m level is accepted after 3 s; the source precedence table) plus a Lab golden of cameraHeightM with source "arkit-plane" on the walk 0024 (first 120 s, LiDAR off) within 0.01 m. Commit on the HKA26.3 branch.
```

### Port the ARKit travel-direction walking yaw (Lab v26.6.10; to keep `ego.walkingFrame` "arkit" selectable, or when the Lab flips the default)

Today the app's walking frame is `Stages.walkingFrame` (`Stages.swift:601-630`): `ego.walkingFrame` "auto" = "foe" when `ego.foe.auto` (the frozen config has it true, `hkm-v26.5.22.json:850`), else "gps"; psi_w is read per frame in `egosignalsLookup` (`Stages.swift:668-671`). Nothing uses the ARKit pose for it (`arkitHeading`, `Stages.swift:962`, only replaces the heading). The Lab ships "arkit" selectable and `ego.walkingFrame` "auto" opts in with `ego.arkitWalk.auto` (default false = what the app does). Port byte-for-byte with `RnD/src/engine/egosignals/arwalk.py` and `stages.py` (`walking_frame`, `egosignals_lookup`).

```
Add ego.walkingFrame "arkit" and ego.arkitWalk {auto false, chordS 2.0, minTravelM 1.0, maxTurnDeg 25.0, windowS 20.0, minObs 10, clampDeg 25.0, holdS 10.0} to the Swift config.

1. New Engine/egosignals/ARTravelYaw.swift (port of arwalk.py): own ARPoseTrack (keepS = chordS + 3), update(t, cut) once per frame, time ascending: feed the poses up to max(cut, t); observation = with now = sample(t), a = sample(t - chordS), mid = sample(t - chordS / 2): all non-nil, same segment, now.t - a.t >= 0.75 chordS, hypot(dx, dz) >= minTravelM, |now.yaw - a.yaw| <= maxTurnDeg -> wrap(atan2(dx, -dz) in degrees - mid.yaw) with dx = now.x - a.x, dz = now.z - a.z (+ = the walking axis right of the camera). Keep observations of the last windowS; ONLY a frame with a new observation and >= minObs in the window refreshes the estimate = circular mean m0 + median(wrap(r - m0)), clamped +-clampDeg; the value holds holdS after the last refresh, else nil.
2. Stages.walkingFrame: wf "arkit" (or "auto" with ego.arkitWalk.auto and the session has ARKit poses) creates the estimator once (not on the live runner's re-calls); "arkit" has no fallback series (walkOn true, psi 0, valid false); "auto" keeps the FOE / GPS series as the fallback.
3. egosignalsLookup: after the series value, if the estimator has a value for the frame, walkYaw = it and walkSrc = "arkit"; else the series value / "none". Finish: settings.walkingFrame.estimator "arkit" with the estimator's {observations, estimates, medianDeg, iqrDeg} and, with a fallback, "fallback" + "fallbackInfo".

Unit tests: the Lab vectors of RnD/tests/test_arwalk.py (sign: camera 10 deg left of the travel -> +10; a gap holds 10 s then nil; a chord never crosses a segment; a later pose is not read; clamp) plus a Lab golden of walkYawDeg on the walk 0024 (first 120 s) within 0.1 deg. Commit on the HKA26.3 branch.
```

## Later (user question, 2026-12-27): external cameras through the phone
Not a prompt yet: there is no external camera in use. Lab rule since v26.6.3: the lens comes only from the device, and a recording without lens info is rejected. So the app must attach a lens to every feed:
- **Built-in cameras:** per-frame K from AVFoundation / ARKit, as today.
- **External cameras** (USB-C UVC, Wi-Fi action cameras, glasses): iOS gives no intrinsics. The app keeps a lens profile per camera model, made by a one-time in-app checkerboard calibration or taken from a known-model table: Brown-Conrady for ordinary lenses, Kannala-Brandt for fisheye.
- **Undistortion:** every frame is undistorted to a pinhole image on the phone, and the recording stores that pinhole's K. The engine and the Lab stay pinhole-only.
- **When:** built when the hardware exists.

## Progress log
- 2026-12-28: plan approved (replaces the collected draft). A0 and L1 can start.

- 2026-12-28: A0.1 app target MARKETING_VERSION 26.1 -> 26.3 (Debug+Release), CURRENT_PROJECT_VERSION stays 1; `AppMilestone.version = "26.3"` + `AppVersionTests` (Bundle.main is the host app; passes on BruProMax). DECISIONS "How we work" already carries the rule, unchanged.
- 2026-12-28: A0.2 float Resize.area ports the INTER_AREA linear area-mode path (crash cause confirmed from the two .ips: Resize.area <- HkmDepth.stored). New `ResizeAndGridTests` (11) pass on BruProMax; cv2 portrait vector within 1 ulp; S1FrontEndTests, LiveRuntimeTests, S2SceneTests, LiveRunnerTests pass (53 passed, 1 skipped full replay). Device walks (step 4) owed to the user.
- 2026-12-28: A0.3 ARKit always on: toggle and `CaptureSettings.arkit` removed; backend ARKit on the Wide camera when supported (`ARKitUnavailable.backend`), else AVCapture with `arkitUnavailable` in the telemetry / timings / live headers; `sessionFailed` restarts on AVCapture (`CameraIphone.arkitSessionDidFail`, the view model restarts the workflows); `LegacySettingsMigration` at app start. HackEyeTests all pass on BruProMax (181 passed, 7 skipped incl. benchmarks); the 3 UI tests report "No result" (not run by the plan on the phone). Device walk owed.
- 2026-12-28: A0.4 Live guidance always on: `LiveSettings` and the toggle removed, `CameraViewModel.workflows(capture:)` (live always; the recorder only with Capture feed; the live workflow gets it as sink), location authorization at the first camera start, "live.guidance" added to `LegacySettingsMigration`, LiDAR whenever the device has one. HackEyeTests all pass on BruProMax (183 passed, 7 skipped); UI tests "No result". Device walk owed.
- 2026-12-28: A0.5 Settings tab: `TabView` with `Tab` (Cameras, Settings); mount form moved unchanged into `SettingsView`; version block from `AppVersionInfo` (Bundle.main + bundled DeviceConfig labVersion), one VoiceOver element. Unit tests (AppVersionInfoTests, CaptureSettingsTests, Live*/Sidecar/ARKit suites) pass on BruProMax (66 passed, 1 skipped full replay). New UI test `SettingsTabUITests` passes on the iPhone 17 Pro simulator only: on BruProMax the UI test runner fails with "Timed out while enabling automation mode" (enable Settings > Developer > Enable UI Automation and unlock the phone). Simulators shut down afterwards.
- 2026-12-28: A0.6 poseSource in the sidecars: `poseSource` "arkit" | "legacy" (and `arkitUnavailable` when set) in the timings and live headers, built from the camera's `CameraCaptureInfo` in `LiveWorkflow.start` (the backend is known before any frame); timings `end` carries `poseUsed {arkit, legacy}` counted from `frame.arkit` per analysed frame (an unwritten `usedARKitPose` flag on `TimingsFrame`, so the frame lines keep their keys). SidecarTests (+3), ARKitRecordTests, CaptureSettingsTests, LiveRuntimeTests, LiveRunnerTests, AppVersionInfoTests pass on BruProMax (69 passed, 1 skipped full replay).
- 2026-12-28: A0.7 resources sidecar: `<name>.resources.jsonl` (`hackeye-resources/1`: sampler once a second on its own utility queue, bounded writer that drops and counts, header / sample / end), `cpuMs` per stage + `memFootprintMB` in the timings `frame` lines (keys only added), MetricKit archive (`Documents/metrickit`, no export step exists so the new payloads are copied to `<last part>/metrickit/` at recording end), `ProcessResources` (phys_footprint moved from the benchmark target, which now calls it). Deviation: the dead-thread totals come from `TASK_BASIC_INFO`, not `TASK_THREAD_TIMES_INFO` (that one is the total of the live threads and doubled cpuPct); the analysis runs on a GCD queue, so `cpuPctNamed` has only `other` today. `ResourcesTests` (8) + SidecarTests, LiveRuntimeTests, LiveRunnerTests pass on BruProMax (49 passed, 1 skipped full replay); benchmark target builds. Spec in device-parity §4.3, iphone-recording §1/§10. Device walk owed (a real recording's resources file).
- 2026-12-28: A2 stage record: `<name>.stages.jsonl` + `.stages.bin` (`hackeye-stages/1`; every analysed frame's stage writes in the corpus' canonical form, the seg class grid + stored depth grid in the bin, the raw seg output digest; bounded never-block writer that does the JSON / `$same` / sha256 on its own queue; hidden `debug.stageRecord` UserDefaults switch, default on). `Canon` / `SceneCanon` / `ObjectCanon` moved into the app (`Live/Sidecars/Canonical/`), golden suites unchanged (59 passed, 1 skipped before and after). `StageRecordTests` (10) + SidecarTests, ResourcesTests, LiveRuntimeTests, LiveRunnerTests, golden suites pass on BruProMax. Spec in device-parity §4.4, iphone-recording §1/§10. Device walk owed (a real recording's stages files, E5 overhead).
- 2026-12-28: A1.2 poseSource auto: `PoseSourceRule` (legacy | arkit | auto; the Lab's `minPoses` / `minNormalFrac` judged guard), batch `Pipeline.run` feeds `ARPoseTrack` from the `arpose` arrays, live runner judges the poses it has at setup (documented difference), hazards `settings.ego`, `poseUsed` counts the resolved value. Committed before A1.1 (interim: live ignores ARKit under the old config's "legacy"). `PoseSourceTests` (4) pass on BruProMax; full HackEyeTests: 214 passed, 7 skipped, 0 failed.
- 2026-12-28: A1.1 device config v26.6.11: bundled `hkm-v26.6.11.json` (provisional, Lab re-export L1.1 must reproduce sha eaed4ca2...; also in `common/config/device/`), `DeviceConfig.bundledName`, S1 pin of labVersion + sha, key test (`DeviceConfigKeysTests` + `Fixtures/config_keys.json`), `defaultCamera` settings, `Traffic.enabled` "on", reads of the keys the Lab deleted removed (behaviour checked unchanged: the old config + the new code passes every golden suite strictly except the deleted `flow_stat` series). Golden rule-stage comparisons are known issues until the corpus is re-captured (L1.3), keyed on corpus labVersion != bundled labVersion (`GoldenCorpus.known`); LiveRunner batch equivalence is now also checked strictly against the Swift batch pipeline. HackEyeTests on BruProMax: 192 passed, 28 known issues, 7 skipped, 0 failed (one cpuPct test flaked under full-suite load at 15.9 vs 15 points and passed alone).
- 2026-12-28: A1.4 merged events shape: `speech.noCut.unspoken` read like the Lab (`SpeechPolicy.unspokenOn`); both merge sites (the retro merge into an emitted phrase and the merge into a queued one, as the Lab's `_mark_unspoken`) keep the emitted text in `spokenText`, append to the text in place (timing state unchanged), set `unspoken` (joined with ", ") and `merged`; `finish` writes `text` = `spokenText` (`exportSpoken`). `MergedEventsTests` (9) pass on BruProMax; full HackEyeTests: 200 passed, 28 known issues (golden corpus v26.5.22), 7 skipped, 0 failed.
- 2026-12-28: A1.3 frame-rate independent rules (Lab v26.6.11): `Clock.emaWeight` + the four dt EMAs (contact row, ego speed, horizon + `horizonMaxStep`, region bounds), `roleT0` / `proxT0` / `presentT0` / `featureS` confirmations (`roles.confirmS`; the run counters stay as in the Lab), blocked / cut / nearHold `goneT0` / RobustMover `runT0` `missT0` `fitSpanS` / `imageNetS` / PlaneAnchor `spanS` / beep streak `beepT0` / sector `kindHoldS` / `missDropS` only; Swift defaults of the new keys = the bundled config; stage registry mirrors the Lab's v26.6.11 `STAGES` (reads / writes, incl. `a_b`, `max_step`, `beep_t0`); canonical Item / Track / state fields added. Key test updated (the *Frames rows are "removed", the *S rows are read). `FrameRateRulesTests` (22 incl. the parameterized cases) ports every Lab vector (InitialAnchor cases run on PlaneAnchor: not ported on the phone) plus stage-level counter checks. HackEyeTests on BruProMax: 220 passed, 29 known issues (golden corpus v26.5.22: +1 the registry reads / writes), 7 skipped, 0 failed (S2 scene stages stay strict on the stale corpus with `refFrameS` 0; `cpuPercentOfBusyThreads` flaked once at 19.7 vs 15 under load, passed alone).
- 2026-12-28: status. Done on the branch: A0.1-A0.7, A1.1-A1.4, A2. Owed by the Lab (no docker / models repo on the Xcode Mac): L1.1 re-export (must reproduce the provisional sha), L1.3 golden re-capture, L1.4 walk golden, L1.5 container re-run of the resize vectors, L1.6 portrait checks; hand-over in `Apple/memory/hka26_3_lab_handover.md`. Then A1.5 (parity gate). Owed by the user: E2 orientation walks (A0.2 step 4), the A0.3-A0.7 / A2 device checks, E4-E6 walks, E7 VoiceOver pass; enable UI Automation on the phone for the UI tests.
- 2026-12-29: E5 indoor (ABAB, 4 x 5 min, unattended on the phone): stage record costs −0.50 fps (2.81 vs 3.31, −15 %), +58 ms totalMs p50, `record` stage ~50 ms p50 on the analysis thread, ~265 KB / frame (5x the plan's estimate); thermal inconclusive (order drift). Details in DECISIONS. The settings-tab UI test now passes on the phone. The walk version of E5 is still owed.
- 2026-12-29: run metrics: fps, heat, accelerator time and background cost are derived from the timings / resources (DECISIONS "HKA26.3 run metrics"); E4 / E5 now report the non-derivable measures with `Apple/tools/run_metrics.py`. Finding: the CPU clock drops ×1.9 ~90 s into every run, independent of the thermal state; the accelerator barely throttles.
- 2026-12-29: 26.3.13 numpyMedian by selection (CPU, output bit-identical): `OrderStatistics.medianNoNaN` (quickselect on a scratch copy; same `(lo + hi) / 2` expression for even counts) behind `numpyMedian`, `NP.median`, `NP16.median`; NaN input keeps the sort in `numpyMedian` (no NaN check there), a selected zero falls back to the sort (-0.0 / 0.0 order). `MedianSelectionTests` compares bit patterns against the old sort on random, tie, signed-zero, inf and NaN inputs. Profile motive: numpyMedian 5.7 s of 123.7 s samples. Full HackEyeTests on BruProMax: 225 passed, 29 known issues, 7 skipped, 0 failed.
- 2026-12-29: 26.3.14 LiDAR record rotation with vImage (CPU, bytes identical): `DepthMapRotation.rotateU16` (vImageRotate90_Planar16U, a pure 16-bit word copy, reads the pixel buffer rows directly so the per-row copy into an array is gone) behind `uprightRecord` and a `[UInt16]` overload of `rotate`; the generic per-pixel code stays as `rotateGeneric`. The confidence plane is nil on the record path, so depth is the only plane rotated. `DepthRotationVImageTests` compares to the old code on all angles, odd sizes, short / long sources, zero sizes and padded rows. 256x192 rotation: ~1.35 ms (generic, unspecialised across modules) vs ~6 us. Full HackEyeTests on BruProMax: 229 passed, 29 known issues, 7 skipped, 0 failed.
- 2026-12-29: 26.3.15 cadence windows memoised per run (CPU, output identical): `Cadence.WindowCache` (two-generation bounded memo, 768 per generation, owned by the live runner's RunState, nil in the batch pipeline; key = bit patterns of the window samples (and the side channel), dt, band and every parameter, hash then full key equality) behind `windowCadence` / `estimateCadence`. `CadenceCacheTests`: cached == uncached bitwise (random series, rolling generations, parameter changes) and the causal replay's events / hazards equal with and without the cache. Hit rate: 93-94 % on the 12 s corpus replays (series start fixed), but only 2.6 % once the 30 s crop slides (the resampling grid shifts, so the window bits change): the memo does not remove the steady-state cost; see the final report of the optimisation round. Full HackEyeTests on BruProMax: 239 passed, 29 known issues, 7 skipped, 0 failed.
- 2026-12-29: 26.3.16 faster legacy RNG (CPU, same stream): `LegacyRandomState` draws on raw pointers with a local position (no per-draw uniqueness checks), the mask by leadingZeroBitCount, and `choiceNoReplace(n, k<=4)` draws the whole shuffle (the stream is unchanged) but keeps only the `k` final positions by undoing the swaps backwards instead of shuffling an array. `RngEquivalenceTests` (the old implementation kept as the reference): 10^6 raw draws x 6 seeds, 10^6 intervals over 70 sizes incl. > 2^32 x 3 seeds, permutations / choices (all n 0...12 x k 0...6) / randint, and the stream after. planeFit-sized 60 x choice(n, 3) on BruProMax, test alone: n=1500 1.77 -> 1.02 ms, n=6000 7.26 -> 4.10 ms. Full HackEyeTests on BruProMax: 245 passed, 29 known issues, 7 skipped, 0 failed.
- 2026-12-29: fixed 3 fps analysis measured on BruProMax (0045-0048): 2.9 fps, load 1.76-1.81 cores vs free 4.0 fps, 1.72 cores: confounded: the paced runs started hotter; at full clock speed the cap cut analysis work ~1/3. Open until a fair cool-start A/B (DECISIONS "HKA26.3 fixed 3 fps analysis"). Optimised build vs before (record off): CPU per frame unthrottled 131.5 vs 156-169 ms (-19 %), fps 3.9-4.0 vs 3.3.
- 2026-12-29: closed by the user: squash-merged into main; the device walks (E2, E4-E7), the Lab steps and the speed-up work continue in HKA26.4 ([pre-plan](HKA26.4.md)).

## Versions (user rule 2026-12-29: every finished step is a minor, as in the Lab)
| Version | Step | Commit |
|---|---|---|
| 26.3 (26.3.0) | A0.1 version | 0321fa3 |
| 26.3.1 | A0.2 portrait depth grid | ce2ddc0 |
| 26.3.2 | A0.3 ARKit always on | 3f28d81 |
| 26.3.3 | A0.4 live guidance always on | 23ce1f0 |
| 26.3.4 | A0.5 Settings tab | 4a1a307 |
| 26.3.5 | A0.6 poseSource in the sidecars | a24c2c2 |
| 26.3.6 | A0.7 resources sidecar | 8e29bf5 |
| 26.3.7 | A2 stage record | 66c070e |
| 26.3.8 | A1.2 poseSource auto | c38714b |
| 26.3.9 | A1.1 device config v26.6.11 | e82ffd9 |
| 26.3.10 | A1.4 merged events shape | 6439836 |
| 26.3.11 | A1.3 frame-rate independent rules | 235fc94 |
| 26.3.12 | E5 indoor, stage-record switch fix, run metrics | 3b50999, b08057d, 487cec4 |
| 26.3.13 | CPU: numpyMedian by selection | f9e1181 |
| 26.3.14 | CPU: LiDAR record rotation with vImage | da5a9b7 |
| 26.3.15 | CPU: cadence windows memoised per run | 12f8004 |
| 26.3.16 | CPU: faster legacy RNG | (git log: v26.3.16) |

Versions 26.3.1-26.3.11 were numbered after the fact (the builds said 26.3); from 26.3.12 the build carries its version.
