# HKA26.5: app parity records + golden gate on Lab v26.7.0 (Xcode, branch HKL26.7)

**Status:** development done on `HKL26.7` (2026-12-30, v26.5.0-v26.5.5, simulator); device phase owed (see Progress).

## Context
Lab v26.7.0 (HKL26.7 29c4681) ports the app's HKA26.4 behaviour. Replaying the phone's own stage record (`RnD/tools/ab/phone_replay.py`) on walks 0062, 0063, 0065 and 0066 still can't be exact, because the recordings miss four inputs the phone used:
1. **LiDAR.** `lidar.bin` keeps every 2nd depth frame (`CaptureFeedWorkflow.swift:133,377`, `depthStride = 2`). The paced analysis always lands on the frames that aren't saved, so `detection.lid_scale` / `dmap` differ on every frame, and everything after them.
2. **Sensor history at setup.** On a cold start the live IMU ring starts with `MotionRecorder.start()` (`LiveWorkflow.swift:140`), 8 s after the telemetry IMU (0062: a constant 0.46° heading offset). Warm runs also differ slightly (0065: cadence 3.082 vs 3.078).
3. **Which sensor samples each frame saw.** `LiveRunner.step` → `e.ingest(src)` (`LiveRunner.swift:199`) reads what has arrived by then. The Lab estimates it as "finish − rule-stage ms", and `walk_yaw` and `cadence` are beyond tolerance on many frames.
4. **Lens.** `makeRunner` (`LiveWorkflow.swift:542-558`) builds it from the frame K's in `LiveSensors` at the first full frame. The Lab re-derives which frames those were by replaying the scheduler.

The app also still runs its golden suites on the old v26.5.22 corpus, with 29 known issues, and replays it through the batch `Pipeline` (`GoldenReplay.swift:180`). The new corpus (v26.7.0, 9 cases) was captured through the Lab's `CausalRunner` with the phone's switches.

**Goal:**
- The app records exactly what it used, so the Lab replay can be exact.
- The app passes the new corpus strictly, through its live path (`LiveRunner`).

After this, calibration, correction and rule research in the Lab match the phone, from the grids onward (models excluded).

- **Branch:** `HKL26.7` (shared with the Lab). The Xcode session touches `Apple/` and `common/docs/device-parity.md` §4.4 / §4.5 only; the Lab touches `RnD/`. Pull before each step.
- **Version:** app milestone HKA26.5. Every finished step is a minor `26.5.N` (MARKETING_VERSION + `AppMilestone.version`, commit `v26.5.N: ...`). The first commit is the 26.5.0 bump plus this plan as `Apple/docs/plans/HKA26.5.md`.
- **Workers:** Sonnet workers execute in the Xcode session; Opus plans and reviews each step.
- **Rules:**
  - No value change in what the phone says or computes: these steps only record and test.
  - Each recording step is checked by a unit test plus one device check.
  - The Lab reader follows (see the end of this plan).

## Xcode implementation rules (user, 2026-12-30; standing for every Xcode milestone)
1. **Full development, with light testing on the simulators.** Build, plus the unit and parity suites a step touches, on the simulator. No device runs during development.
2. **The whole plan in one go.** Run every step 26.5.0 → 26.5.5 back to back, without stopping for approval between steps. Stop only for a real blocker that needs the user.
3. **Full test and deep corrections at the end, on the device.** When development is done, ask the user to run the device session: the A14 suites, the device check and the walks. Then run every suite on the device and make the deep corrections from the results.

**Where they are recorded (Opus, after approval, before handing over):**
- `Apple/memory/MEMORY.md`: a "Xcode implementation rules" section at the top. The Xcode session loads it.
- `Apple/docs/plans/HKA26.5.md` "Rules" section. Same for the plan template in `Apple/docs/plans/README.md`.
- Opus memory: a new feedback memory `feedback_xcode_impl_rules.md` plus a MEMORY.md pointer, so future Xcode plans and prompts carry the rules.

So in this plan, the device items of 26.5.1 (A14 suites) and 26.5.5 (device check, walks) move to one final **device phase**. It is requested from the user once 26.5.0-26.5.5 development is done.

## Steps

### 26.5.1 Bundle Lab v26.7.0 config + corpus; golden harness on the live path
- **Config:**
  - Copy `common/config/device/hkm-v26.7.0.json` into `Models/Workflows/Live/Resources/`, and remove `hkm-v26.6.11.json`.
  - `DeviceConfig.bundledName = "hkm-v26.7.0"` (`DeviceConfig.swift:15`); pin sha `66a5599b5cf1d2885b319b9a04347d370085a232cfe23935e3044f033a3fb485`.
  - It differs from v26.6.11 only in `labVersion` and `sha256`, so behaviour doesn't change. Update the `S1FrontEndTests.swift:90` expectation and `HackEyeTests/Fixtures/config_keys.json` if it pins the name.
- **Corpus:** the parity build phase already rsyncs `common/fixtures/parity` (pbxproj line 516). Add the new cases to `S2SceneTests.cases`: `i0066-5fps-t0344-0356__lidar`, `i0066-10fps-t0344-0356__lidar` and `i0062-t0166-0178__lidar` (portrait, 240x320 grid).
- **New corpus format, for the reader:**
  - The manifest has `runner` {arkit_walking, arkit_panning, plane_fit_with_lidar, anchored} and `deviceConfigFile`.
  - `stageStride` is 8 on the 10 fps twin, so compare only the frames that have a dump line.
  - LiDAR is one virtual record per analysed frame, so `StoredLidar` gives exact grids.
  - `planes` aren't stored.
  - `sensors.json` carries `arpose*` and `lens` (the phone-frames lens).
- **Harness (`GoldenReplay.swift`):** replay each case the way the Lab captured it.
  - Use `LiveRunner(base:, incremental: true)` with the manifest's switches (`arkitWalking`, `arkitPanning`, `planeFitWithLidar`; `anchored` → incremental).
  - The ego source is the existing `ReplayEgoSource` (`IncrementalEgoTests.swift:23`), with `limit` = frame t + `ego.setupSensorLeadS`. The Lab's `pipeline_args` passes no cutoffs, so `CausalRunner` uses `tms + lead_s` (`live.py:232`).
  - The stage observer is `afterStage`.
  - Keep a batch-`Pipeline` path only for the cases whose manifest has no `runner` (none after this step).
  - S6 events / hazards come from the same live replay. `hazards.json` needs `output_frame` run once per frame after the step (it isn't run live; see `StageRecordSpec.skipped`). Add it to the harness only if the live runner doesn't already produce hazards.
- **Make the known issues strict:**
  - Remove the `GoldenCorpus.isStale` / `withKnownIssue` path (`GoldenReplay.swift:23-33`, `S1FrontEndTests.swift:95`, `S2SceneTests.swift:63`).
  - All 9 cases must be within device-parity §3, with events and hazards exact.
  - Any failure is a real Swift-vs-Lab difference: fix it or report it (cause and frames) to the Lab via `Apple/memory/hka26_3_lab_handover.md`. Don't loosen tolerances.
- **Retire A1.5's walk-golden item:** `walks/iphone0024-0-180.events.json` holds events only, with no inputs (the 0024 grids are Lab-made, and 0024 predates the stage record). The new stage record walks of 26.5.5 replace it. Note this in HKA26.3.md.
- **Gate (development):** every Parity suite green on the simulator, with no known issues. The A14 run belongs to the device phase.

### 26.5.2 Stage record carries the analysed frame's LiDAR grid
- In `LiveWorkflow.analyse`, `side.lidar` (`:418-423`, from `LiveFrontEnd.lidarGrid`, depth grid `g.h x g.w` = 68x120) is the exact grid passed to `runner.step`.
  - Add `lidar: [Float]?` and `lidarT: Double?` (the depth frame's `d.hostTime`) to `StageSnapshot` (`StageRecord.swift:123-147`).
  - Pass them at `:518`.
- **`StageLineEncoder.encode` (`:194`):** after the depth block, append the LiDAR grid as float16 little-endian, with NaN as bit pattern 0x7E00 (`Float16(.nan).bitPattern` is 0x7E00; assert it in a test).
  - Frame line: `"lidar":[68,120]` or `null`, and `"lidarT":<host s>` or `null`. `binLength` already covers the whole append.
- **Header:**
  - `StagesHeader.bin["lidar"] = BinGrid(dtype: "float16", shape: depthShape, layout: "row-major little-endian, metres, NaN = none; after depth")`.
  - Keep the spec `hackeye-stages/1`: readers that don't know the key skip it, because the offsets are explicit.
- **Cost:** +16 KB per frame (82 KB/s at 5 fps). The Float16 conversion happens on the writer queue, as for depth.
- **Tests (`StageRecordTests`):** round trip (encode, then decode bin slices: depth then LiDAR, NaN kept); a frame without LiDAR writes `null` and no bytes; header JSON.

### 26.5.3 Timings: the runner line (setup inputs) and per-frame sensor bounds
- **New timings line `{"type":"runner", ...}`**, written once per runner creation (`makeRunner`, `LiveWorkflow.swift:456-460`; also after a generation change such as an orientation change). Fields:
  - `t`, `frameT`, `src`, `gen`;
  - `lens` {hfovDeg, fx, fy, cx, cy, w, h}: `settings.lens` as set at `:549-553`, or null;
  - `lensFrames`: the host frame times whose K entered that median (`LiveSensors.lens(frames:)`, `:276`; expose the frame times of the K rows used);
  - `imuStartT` / `gpsStartT`: host time of the oldest IMU / GPS sample `LiveSensors` holds at creation (the ego source's cursor starts at `st.imu.base` at its first drain, `LiveSensors.swift:145-148`, in the same frame), or null;
  - `incremental`: whether `EgoIncremental` is valid at setup;
  - `switches` {arkitWalking, arkitPanning, planeFitWithLidar};
  - `poseEffective`.

  Add a `TimingsRunner` Codable in `SidecarRecords.swift`, plus a `LiveRecordingSink` method (`timings(runner:)`) that writes it through `TimingsWriter`.
- **Per frame, a new optional `sensorCut` on `TimingsFrame`** (`SidecarRecords.swift:131`): `{imu, gps, ar, snap}`, host seconds.
  - `imu` / `gps`: time of the last IMU / GPS sample `e.ingest(src)` consumed this frame (`LiveEgoSource.drainIMU` / `drainGPS`, `LiveSensors.swift:353-357`: keep the last drained `t`).
  - `ar`: time of the last ARKit pose the runner's `arPose` track held at the step.
  - `snap`: the newest IMU sample in the `Sensors` snapshot the side queue built (`snapshot(...)`, `:389`), used on the first frame and by the 30 s rebuild fallback.
  - `egoMode`: `"incremental"`, `"rebuild"` or `"none"` (which path `LiveRunner.step` took, `:196-210`).
  - Everything is read on the analysis thread after `runner.step`; no locks are added on the hot path beyond the existing ones.
- **Tests (`SidecarTests`):** encode / decode, and the keys are left out when nil. A `LiveRunner` + `ReplayEgoSource` test: `sensorCut.imu` equals the last sample ≤ limit; `egoMode` is "rebuild" when `EgoIncremental` is invalid.

### 26.5.4 Stage record writer: no drops on a normal walk
- `StageRecordWriter(capacity: 4)` (`StageRecord.swift`, ~`:322`) drops frames when it falls behind: 0063 dropped frames 36-38, 0066 dropped frame 118.
- Measure first: log the queue depth high-water mark in the `end` line (`maxPending`).
- Raise the default capacity to 16. A snapshot is about 0.2 MB, so the worst case is about 3 MB.
- Keep drop-and-count as the safety valve.
- **Pass:** 0 drops on a 7-min ARKit + LiDAR walk at 5 fps.

### 26.5.5 Docs, device checks, walks
- **`common/docs/device-parity.md`:**
  - §4.4: the `lidar` bin block and `lidarT`.
  - §4.5 (new) "timings parity fields": the `runner` line and `sensorCut`, with the exact meaning of each time (host clock; the Lab converts with the telemetry's `firstFrameHostT`).
- **`Apple/docs/DECISIONS.md`:** an HKA26.5 entry. **`Apple/memory/hka26_3_lab_handover.md`:** what the Lab should read.
- **Device check (A14, one 240 s ARKit + LiDAR walk at the 5 fps recording pace, `Apple/tools/run_metrics.py`):**
  - `totalMs` p50 within ±2 ms of HKA26.4;
  - stages `end` with `dropped` 0;
  - `.stages.bin` growth matches +16 KB per frame;
  - every frame line has `lidar` when LiDAR runs;
  - one `runner` line per run;
  - `sensorCut` on every frame.
- **User walks (after 26.5.4):** two ARKit + LiDAR walks with the stage record on.
  - One cold start: kill the app, launch, record about 3 min.
  - One warm start: a second recording in the same session, about 3 min.
- **Device phase (the end, rule 3):** when development is done, ask the user for the device session. Run the full suites on the A14, the device check above and the two walks. Make the deep corrections from the results, and commit each as `v26.5.N`.
- **Final commit** `v26.5.N: HKA26.5 done`, then hand over to the Lab.

## Lab follow-up (Opus, v26.7.1, on the same branch, RnD/ only)
- **`lab/stages/phonerecord.py`:** read the `lidar` block, `lidarT`, the `runner` line and `sensorCut`.
- **`tools/ab/phone_replay.py`:** when present, use them instead of the estimates:
  - LiDAR from the record, not the two-record mean;
  - lens from `lens`;
  - the IMU / GPS cropped to `imuStartT`… (cold start);
  - per-frame cutoffs from `sensorCut` (and `snap` for the first frame / rebuilds).
- **New Lab run source "phone grids":** a run analysed from the stage record (the phone's seg, depth and LiDAR), so reviews, corrections and calibration in the Lab UI run on exactly the phone's inputs.
- **Gate:** the replay of the two new walks gives 0 stage writes beyond device-parity §3, and speech, beeps and tones equal `live.jsonl`.

## Verification
- **26.5.1:** every Parity suite strict and green on simulator + A14, including the 3 new cases (portrait, 10 fps).
- **26.5.2-26.5.4:** unit tests as listed; app build clean; the existing StageRecord / Sidecar / LiveRunner suites green.
- **Device:** the 26.5.5 check above.
- **End to end:** the Lab replays the new cold and warm walks exactly (Lab gate above). This is the proof that the records are complete. If any difference remains, the replay report names the first stage, attribute and frame; the fix goes to whichever side owns it.

## Critical files
- `Apple/Models/Workflows/Live/Runtime/LiveWorkflow.swift`: `analyse`, `makeRunner`, `start`
- `Apple/Models/Workflows/Live/Sidecars/StageRecord.swift`, `SidecarRecords.swift`, `TimingsWriter.swift`, `LiveRecordingSink.swift`
- `Apple/Models/Workflows/Live/Runtime/LiveSensors.swift`: `LiveEgoSource`, `lens(frames:)`
- `Apple/Models/Workflows/Live/Pipeline/LiveRunner.swift`: `egoMode` exposure
- `Apple/Models/Workflows/Live/Config/DeviceConfig.swift`, `Resources/hkm-v26.7.0.json`
- `Apple/HackEyeTests/Parity/GoldenReplay.swift`, `S1FrontEndTests.swift`, `S2SceneTests.swift`, `S6EventsTests.swift`; `HackEyeTests/StageRecordTests.swift`, `SidecarTests.swift`, `IncrementalEgoTests.swift`

## Progress
- 2026-12-30: 26.5.0-26.5.5 developed and committed (simulator builds and the suites each step touches). 26.5.1: all 9 cases replay through `LiveReplay`; green except two Lab-owned differences (ARKit poses float32 vs float64 on the 3 phone cases; `walkingFrame` totals of anchored FOE runs in S6 on the 0014 cases), reported in `memory/hka26_3_lab_handover.md`. Next: the device phase (A14 suites, 240 s device check, cold / warm walks).
- 2026-12-30: device smoke on the A14 (iPhone 12 Pro Max, v26.5.5, static ARKit + LiDAR, `Chest-left-iphone-0067`, 513 frames / ~103 s): 1 timings `runner` line (incremental, poseEffective arkit), `sensorCut` on 513/513 frames (egoMode incremental), stage `lidar` [68,120] + `lidarT` on 513/513 frames, header `bin.lidar`, end `dropped` 0 / `maxPending` 5 of 16. No app-side correction needed so far; the deep corrections wait for the device phase (A14 suites, 240 s device check, cold / warm walks).
