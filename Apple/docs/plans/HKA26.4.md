# HKA26.4: processing capacity on the phone

**Status:** approved plan (user, 2026-12-29: "detail the HKA26.4 plan, do deep search to ground decisions, go deep on 26.3 acquired workflow knowledge ... present the suggestions to me before adding to plan"). Replaces the pre-plan (git history, main 31a1a0a). Grounded in three audits (runtime / threading, engine algorithms, web research on A14 / Core ML / Accelerate); the user chose each new suggestion.
**Branch:** `HKA26.4` (from main 31a1a0a, after the HKA26.3 squash).
**Workers:** Sonnet in the Xcode session; Opus plans and reviews each step.

## Rules (user, 2026-12-29)
- "Phone is priority, lab is just a playground" and "efficiency in phone takes full priority": phone speed-ups ship even when they change values in the shared rule stages. **No Lab gate**; the Lab adjusts later from the notes each step leaves.
- **Incremental update over full refresh** ("usually more cost effective and less prone to error"): every structure rebuilt per frame is maintained incrementally where possible.
- **Exact** steps (bit-identical output): the old implementation stays as a test reference; old-vs-new bitwise equality on random + recorded inputs, plus the golden / LiveRunner suites.
- **Value-changing** steps: replay of recordings 0024, 0026, 0032, 0039-0048 old vs new (events, speech, tones, every changed series), logged in DECISIONS, plus a Lab note in `Apple/memory/`.
- Every finished step is a minor `26.4.N` (MARKETING_VERSION + `AppMilestone.version`, commit title `v26.4.N: ...`). First commit: the 26.4.0 bump.
- New costs are timed as stages so `run_metrics.py` sees them (tones, side-thread CPU, motion split).
- **Device test protocol (user):** every timed checkpoint is a **pair: free-running and fixed 3 fps**, 240 s each, record off, each from a cool phone (thermal nominal, rested). Report with `Apple/tools/run_metrics.py`: CPU ms / frame (raw, unthrottled), throttle factor + onset, load cores, accelerator ms, fps, totalMs p50. Four pairs: after A, B, C+D, E. The pairs decide the **static analysis fps** used after these improvements. No other runs.

## Baseline (BruProMax, A14, 2026-12-29, HKA26.3 at 26.3.16, indoor, record off, 240 s)
- CPU per analysed frame at the full clock: 131.5 ms (156-169 before 26.3.13-16); 3.9-4.0 fps free-running, analysis queue 98 % busy; load 1.72-1.77 cores.
- The CPU clock drops ×1.9-2.3 within 60-90 s; then a frame costs ~290 ms of CPU.
- Fixed 3 fps (`SchedulerPace`, parked as `/tmp/hk_e5_tools/pace_cap.patch`): confounded by heat; at the full clock it cut analysis work by about a third (DECISIONS "HKA26.3 fixed 3 fps analysis").

### Per analysed frame, in processing order (median ms, run 0045; splits inside a step from the 26.3.12 Time Profiler run 0043)
| # | step | ms | main parts | depends on | rate now |
|---|---|---|---|---|---|
| 0 | motion step (own queue, already parallel) | 13.5 | Farneback optical flow (about 22 % of all app CPU) | camera frame | every source frame, 30 Hz |
| 1 | sensor parsing | ≈ 5 | IMU snapshot (~1 % of app CPU) | IMU 100 Hz, GPS 1 Hz | every analysed frame |
| 2 | seg model | 58 | 41 ms waiting on the Neural Engine | camera frame | every analysed frame |
| 3 | depth model | 13 | 8 ms waiting on the Neural Engine | camera frame, sensors | every analysed frame |
| 4 | LiDAR grid | ≈ 5 | upright record (vImage), grid | LiDAR frame | every analysed frame |
| 5 | history refresh | ≈ 82 | IMU cadence 57 %, camera-motion cadence 27 % (discarded) | motion + sensor samples only | every analysed frame, last 30 s rebuilt |
| 6 | surface region / horizon, ego lookup, crosswalk | 5.2 + < 1 | | seg, history | every analysed frame |
| 7 | detection | 45 | ground-plane fit (RANSAC; random draws in order) | 2, 3, 4, 6 | every analysed frame |
| 8 | tracking, depth scale, ego state | < 1 each | | detection | every analysed frame |
| 9 | world map | 67 | snapshot 33 %, per-item face-edge measure 29 %, fusion + observe 21 % | 7, 8 | every analysed frame |
| 10 | coast, roles, confirm, memory, world tracks | < 1 each (world tracks 0.4) | | world map | every analysed frame |
| 11 | speech, beeps, tones, audio | < 1 | tones re-read the whole run so far | all above | every analysed frame |


Note: rows 1, 4 and 5 are the timings' `preprocess`. The tones (row 11) are **not timed** today and grow with the run (see finding 4).

## What the audits found (corrections to the pre-plan)
1. **P1's Lab note was wrong:** the Lab's `series.py` has no motion cadence (`flow_pan` keeps only the pan; `stages.py:371`). Only Swift's `Egosignals.motionSeries` (`Series.swift:67-87`) computes it.
2. **The motion step is mostly not Farneback:** `PhaseCorrelator.shift` computes a 160×90 Double DFT by dense matrix products (`PhaseCorrelate.swift:102-127`, ~29 M MACs / frame); Farneback at 160×90 runs 2 effective pyramid levels (~10 M flops). Of the motion outputs only `dx` (tracking pan) needs 30 Hz: `dy` feeds only the dead motion cadence, `resid` has no consumer (flow stationary removed in v26.6.4), `foe` feeds a 20 s median (walking yaw).
3. **P2 is superseded by P4:** the refresh reads only motion / sensor samples and the stages read only the newest values (`Stages.swift:596-631`); once incremental (~2-3 ms) nothing is left to overlap.
4. **Tones run twice per frame over the whole run, untimed:** `LiveRunner.swift:223` and `LiveWorkflow.sendBeeps` (`:459`, feeds only `sink?.live`). Cost dominated by `pyRound` via `String(format:)` and a median over all frame intervals. Measured 1 → 18 ms between minute 1 and 12 (0027); ~45 ms projected at 30 min.
5. **Phone build:** the scheme launches Debug; the app target's Debug is `-O` without `SWIFT_COMPILATION_MODE = wholemodule`, testability on, exclusivity checks on. Cross-file generics (`OrderedMap`, `stableSorted`, NP helpers, `npInterp`, `JSONValue` accessors) are not specialised.
6. **World-map dead work:** `trafficRegion` is a stub (X6, `Stages.swift:429-434`); `lastTraffic` / `lastLayers` have no reader, so the snapshot's `Traffic.dominant()` over 409,600 cells, the packed table and the surface / object layer loop are unused. The snapshot gathers K = 38 vote layers per cell ×3 from a 62 MB layer-major `[[Float]]`, allocates an array literal per cell (`Fusion.swift:687`), and does JSON string→Double lookups and a sort per strip cell in `replaceable` (614-631).
7. **Detection:** `detectItems` runs twice (`featuresFixedLane`) with identical masks and labels (`geo.below` depends only on the horizon). `Anchors.planeFit` keeps running after `PlaneAnchor` froze (`Depthscale.swift:246-255`); its result is then unread and its RNG is reseeded per call, so skipping it is exact.
8. **Neural Engine:** the ANE is one shared resource, predictions serialise (seg + depth ~50 ms), but CPU pre / post can overlap it. int8 gives no compute speed-up on A14 (W8A8 only A17 Pro / M4+): seg's 42 ms drops only with a smaller model / input or a lower rate (deferred to an HKM step).
9. **Other per-frame rebuilds:** `LiveSensors.sensors()` sorts ~6,000 IMU structs and rebuilds `[[Double]]` over 60 s (~4-5 ms); `HkmCamera` builds `frameK` / `grav` arrays of arrays and `gravityAnglesDevice` over the whole window for one interpolation; `LiveRunner.ready` / `crop` scan whole arrays; the seg canvas (3.8 MB) is cleared every frame; dead `sensorSeries` work under the bundled config (`gpsCourseOffset`, `deviceHeadingSeries`, overwritten `gravityAngles`, duplicate `gravityUnit(τ=1)`); the cadence `WindowCache` (26.3.15) hits ~3 % but hashes a ~490-word key per window.
10. **ARKit session:** `planeDetection = [.horizontal]` always on (`ARKitCapture.swift:56`); planes are recorded for the Lab but unused live.

## Steps (each a minor; in this order)

**26.4.0** Version bump (MARKETING_VERSION, `AppMilestone.version` → 26.4).

### A. Free wins (exact)
**26.4.1 Pace switch + build settings**
- Restore `SchedulerPace` / `-debug.analysisFps` in the tree as a launch argument (parked as `/tmp/hk_e5_tools/pace_cap.patch` on the Xcode Mac; if gone, re-create from DECISIONS "HKA26.3 fixed 3 fps analysis"). Needed by every device pair.
- App target Debug: `SWIFT_COMPILATION_MODE = wholemodule`; `-enforce-exclusivity=unchecked` (`OTHER_SWIFT_FLAGS`, app target only). Keep `-O`; **no `-Ounchecked`** (it turns the "not ported" preconditions into assumptions; those traps found the A0.2 crash). `@testable` tests keep working.
- Guard: full HackEyeTests; bit-identical (no fast-math, no FMA contraction).

**26.4.2 Dead-work removal (includes P1)**
- Motion cadence only when there is no sensor series (lazily, also when `sensorSeries` returns nil); `mt`, `hcum` (→ `flowHcum`) stay. ~22 ms.
- `gravityAngles` skipped when device gravity is used (`Series.swift:123-126`); `gravityUnit(τ=1)` once for `yawRate` and `verticalSignals`; `gpsCourseOffset` only when `useGps`; `deviceHeadingSeries` only when the device heading or the GPS walking frame needs it.
- `Cadence.WindowCache` off in the live runner (`LiveRunner.swift:185`).
- Snapshot: drop `dominant`, the packed traffic table and the surface / object layers until X6 reads them (the Lab reads only bit 6 `rep`, `stages.py:914`).
- Second tones computation skipped without a sink.
- `HkmCamera`: binary-search the two gravity samples around the frame and the nearest K instead of building `[[Double]]` over the window (`LiveWorkflow.swift:297-304`, `HkmCamera.swift:58-62`).
- Seg canvas: fill only the pad (`LiveFrontEnd.swift:121`).
- `Anchors.planeFit` only while `!anchor.frozen` (`Stages.swift:723-726`). First add a split timer inside detection to confirm the fit is the bulk of the 45 ms.
- `LiveRunner.ready`: binary searches instead of filters.
- Expected ~35-45 ms / frame.

**26.4.3 Incremental tones**
- One computation per frame, shared by speech output and `sendBeeps`.
- Checkpoint the tone state machine after frame N−1 (nextDue, lastBeep, held, kind state); replay only the newest frame (its `t1` is provisional); running median of frame intervals; episodes closed incrementally (once `tEnd` is older than the gap).
- Exact fast path for `pyRound` (no `String(format:)`).
- `tones` timed as a stage. Guard: old-vs-new on long replays (incl. a 12+ min run).

**Device pair #1** (free + 3 fps).

### B. Incremental history (P4, run-anchored; user choice)
**26.4.4** Exact against the Lab's whole-run batch; changes values only against today's 30 s rebuild.
- `LiveSensors` → flat columnar ring buffers; axes mapped once per run (orientation fixed per run); GPS UTC parsed on arrival; `keepS` 60 → 40.
- Every grid anchored once at setup, as the batch does, filled `start + i·δ` (numpy fill semantics, `NumPy.swift:69-76`; length-independent, so appends are exact): 60 Hz vertical grid at the first accel sample ≥ mt0−6; cadence dt fixed at setup; 10 Hz stationary and 0.2 s FOE grids at mt0.
- Running state from run start: cumsums for `smooth` (gravity unit, motion energy; two pointers instead of two binary searches per sample); IMU heading = running sum of `rate·dt` (no stitch); flow pan = running sum; stationary hysteresis + 3-sample median carried.
- Ring of per-window cadence results: each frame computes only new windows plus the "provisional" ones touching the last 0.5 s (centred ±0.5 s filters, FOE `ahead` +0.5 s): ≈ 8 windows instead of ~614. Per-window maths unchanged (Double); hanning / idx / freqs / polyfit x-mean cached per (n, nfft, dt); sideways spectrum only when the branch needs it.
- FOE walking yaw: one median per new estimate point (≤ 600 values); `walkInfo` once in `Finish`.
- Device pitch / roll interpolated only at f.t and f.t ± 0.05.
- Ring views of the last 30 s for the stage record (`SceneCanon`) and `Finish`.
- Expected: refresh 82 → ~2-3 ms. Validation: replays old vs new per sample (cadence, stationary, heading, walking yaw) and per event; Lab note: the phone now equals the "whole" batch, not the causal 30 s runner.

**Device pair #2.**

### C. World map and detection (exact)
**26.4.5 World map, single-thread fixes**
- Votes cell-major (`votes[q*K+k]`, same arithmetic) for snapshot, `surfaceAt`, `addConfronted`.
- Hoist the per-cell array literal and config reads (`replaceable`: precomputed layer indices / thresholds, no `JSONValue` parsing per cell); hot class `var` arrays copied to locals / pointers.
- `objectBases` once (observe + `StaticMap.update` share it); `groundSurfaces` trig per row / column; `addConfronted` precomputed positions.
- `famFull` once per family; `cand` as a footprint index list; `localOrientation` bounded to the non-empty rows / columns (zeros add nothing to running sums).
- `recentre` toroidal (origin offset, wrapped strips cleared) instead of the 62 MB copy every ~10 m.
- Expected: snapshot ~22 → 3-5 ms, measure ~19 → 4-6 ms, observe −3-5 ms.

**26.4.6 World map across cores (P3)** — **dropped (user, 2026-12-29):** after 26.4.5 the world-map update is ~7 ms; a few ms of gain does not justify parallel exact code. Back if pair #3 shows it large in the app.
- Snapshot cell ranges across cores with per-worker scratch (`v`); per-item measure with `feRes` / `feLines` merged in item order (`fitWallLines` seeds per call); `align` rotation candidates in parallel, reduced in order. `DispatchQueue.concurrentPerform` with ≥ 3× cores iterations.

**26.4.7 Detection**
- One pass buckets grid cells by class; labelling inside each class's bounding box (raster numbering kept); labels shared by both `detectItems` calls.
- LiDAR plane fit (`Lidar.swift:141-197`, RNG persists across frames): draws in order first, inliers counted with SIMD / in parallel, strict `>` keeps the first maximum.
- Expected ~15-20 → ~3 ms.

### D. Neural Engine and the record path
**26.4.8 Overlap the ANE wait (exact)**
- During the seg prediction, a second queue builds the sensors snapshot, the depth input and the LiDAR grid (none depends on seg).
- Depth post: collapse f16 → Float → `Resize.area` → f16 → Float into one pass where the values are identical.
- `MLModelConfiguration.optimizationHints`: `reshapeFrequency = .infrequent`, `specializationStrategy = .fastPrediction` (check availability).
- IOSurface-backed `outputBackings` pool (OneComponent16Half) for seg logits and depth.
- `MLComputePlan` once on both models: confirm no op falls back to the CPU; log the device per op in DECISIONS.
- CPU of the side queue reported in the timings so `run_metrics` stays complete. Expected −15-40 ms latency.

**26.4.9 Stage record off the analysis thread (record path only)**
- Snapshot the stage writes per stage; the canonical encoding (`StageFrameCapture.after`, ~50 ms / frame in E5) moves to the writer queue. Output bytes unchanged.

**Device pair #3.**

### E. Motion and ARKit (energy; value-changing)
**26.4.10 ARKit walking frame**
- Port the Lab's `ARTravelYaw` (`RnD/src/engine/egosignals/arwalk.py`, `ego.walkingFrame` "arkit", rejected today at `Stages.swift:557`). On ARKit runs the FOE, and so Farneback, is no longer needed; AVCapture keeps the FOE path.

**26.4.11 Pan from the ARKit yaw**
- On ARKit runs the tracking pan (`flowHcum` → `panShift` / `prevHeading`, `Stages.swift:748-751`) comes from the 60 Hz ARKit yaw instead of image phase correlation (ignores parallax). The motion step then does no image work on ARKit runs. Replaces P5 (Farneback on the GPU) for the ARKit path.

**26.4.12 Motion caches (AVCapture fallback; exact)**
- Reuse the previous frame's forward DFT in `PhaseCorrelator.shift`; ring of 7 per-frame Farneback pyramids + `polyExp` (each frame is used as `cur`, then `lag` frames later as `prev`); `prepareGaussian` once; vDSP adds instead of `zip.map`.
- Motion queue backpressure: drop a source frame while a step is pending (p99 already at the 33 ms budget when throttled).

**26.4.13 ARKit session trims**
- `planeDetection` off when Capture feed is off.
- Live-only runs: the lowest supported 30 fps video format (keep 1920x1440 when recording). Validate the seg / depth input change on a replay or a device A/B.

**Device pair #4** → the user decides the static analysis fps.

## Not in this plan (decided 2026-12-29)
- P2 history refresh in parallel: superseded by P4.
- P5 Farneback on the GPU: replaced by 26.4.10-11 on ARKit runs.
- Two-frame pipeline (models of N+1 during stages of N), direct re-offer: user declined.
- Fewer vote layers, world map every 2nd frame, faster plane fit before the freeze: user declined.
- Throttle-aware rate governor, depth every 2nd frame: user declined; the static fps comes from the device pairs.
- Smaller seg input / lower seg rate: needs HackEye-Models work (later HKM step).
- vDSP FFT / Float cadence, sliding DFT: moot after P4. CMPedometer cadence: ~3 s updates, too coarse.

## Critical files
Under `Apple/Models/Workflows/`: `Live/Pipeline/{LiveRunner,Stages,State}.swift`, `Live/Runtime/LiveWorkflow.swift`, `LiveSensors.swift`, `Live/Engine/egosignals/{Cadence,Imu,Series}.swift`, `Live/Engine/worldmap/{Fusion,StaticMap,Observer,WorldMap}.swift`, `Live/Engine/detection/Items.swift`, `Live/Engine/depthscale/{Depthscale,Lidar}.swift`, `Live/Inference/{Farneback,PhaseCorrelate,MotionTrack,SegFrontEnd,HkmDepth,LiveFrontEnd}.swift`, Tones, `ARKit/ARKitCapture.swift`; `Apple/HackEye.xcodeproj/project.pbxproj`; `Apple/tools/run_metrics.py` (tones stage, side-thread CPU, motion split).
Reuse: `CadenceCacheTests` / `RngEquivalenceTests` / `MedianSelectionTests` (old implementation as reference), `OrderStatistics`, `DepthMapRotation.rotateU16`, `LegacyRandomState`.

## Evaluation
- Exact steps: old-vs-new bitwise tests + full HackEyeTests on BruProMax (0 failed; known issues unchanged).
- Value-changing steps (26.4.4, 26.4.10, 26.4.11, 26.4.13): replay comparison, DECISIONS entry, Lab note.
- Device pairs #1-#4 (free + 3 fps). Target from HKA26.3 E6: totalMs p50 < 250 ms hot; 10 fps goal at the full clock.

## Carried over from HKA26.3 (not blocking this plan)
- Device: E2 orientation walks, E4 route walks (0024 / 0026, Chest-center), E5 walk version, E6 30-min energy walk, E7 VoiceOver pass.
- Lab (playground, when useful): L1.1 re-export check, L1.3 corpus re-capture at v26.6.11 (turns the 29 golden known issues strict), L1.4 walk golden, L1.5 resize vectors, L1.6 portrait checks; importers for `resources` / `stages` sidecars. See `Apple/memory/hka26_3_lab_handover.md`.
- Owed walks from the earlier pre-plan: subway-station stairs, dusk or a yawed mount.

## Progress log
- 2026-12-29: pre-plan written (main 31a1a0a).
- 2026-12-29: approved plan: audits + user choices (DECISIONS "HKA26.4 plan").
- 2026-12-29: 26.4.1 done: `SchedulerPace` / `-debug.analysisFps` restored (default free, header `scheduler` "free"); app target Debug now `SWIFT_COMPILATION_MODE = wholemodule` + `-enforce-exclusivity=unchecked`, `-O` kept. HackEyeTests on BruProMax: 249 passed, 29 known issues, 7 skipped, 0 failed (+4 SchedulerPace tests).

- 2026-12-29: 26.4.2 done (all nine items, none skipped): lean ego series (motion cadence only without sensors, no unread gravity angles / duplicate gravity unit / GPS course / device heading in the live refresh), no cadence cache in the runner, world-map snapshot without traffic / layer outputs, no second tones pass without a sink, HkmCamera binary search, seg canvas pad fill, plane fit only before the freeze, `ready` / `crop` binary searches. Deviations: `gpsCourseOffset` / `deviceHeadingSeries` gating applies in the live refresh only (setup keeps them for the S2 parity test). Plane fit measured 16-42 ms per frame, the bulk of detection. HackEyeTests on BruProMax: 266 passed (+17 `DeadWorkTests`), 29 known issues, 7 skipped, 0 failed.
- 2026-12-29: 26.4.3 done: `ToneTracker` (checkpoint after the final frames, only the newest frame's provisional end replayed; sorted interval array for the median; soft events and crosswalk marks finalised once out of reach; episodes closed incrementally; falls back to `Tones.toneEvents` on non-rising times), one tones computation per frame shared by the audio and `sendBeeps`, `tones` timed as a stage, exact `pyRound` fast path (`pyRoundSlow` kept as fallback / oracle). Per frame at minute 12 of a synthetic run: 32.2 -> 0.16 ms (old ran twice with a sink). HackEyeTests on BruProMax: 276 passed (+14 `IncrementalTonesTests`), 29 known issues, 7 skipped, 0 failed.
- 2026-12-29: 26.4.4 done: `EgoIncremental` (run-anchored incremental ego series, equal bit for bit to the batch `egoSeries` over the samples so far, with the cadence step fixed at setup), `Rows` ring buffers, columnar `LiveSensors` (keepS 60 -> 40, axes mapped once, GPS UTC parsed on arrival), `Cadence.Plan` (cached per-window work, lazy sideways spectrum), lazy pitch/roll, no per-frame dict build while the engine runs; the 30 s rebuild stays as the fallback. Value-changing: the phone now equals the whole-run batch, not the causal 30 s runner. HackEyeTests on BruProMax: 289 passed (+13 `IncrementalEgoTests`), 29 known issues, 7 skipped, 0 failed.
- 2026-12-29: device pair #1 at 26.4.3 (runs 0052 free / 0053 3 fps, 240 s, record off, indoor, propped): see DECISIONS "HKA26.4 device pair #1".
- 2026-12-29: device pair #2 at 26.4.4 (runs 0054 free / 0055 3 fps, same propped view as #1): free 5.67 fps, CPU 92.6 ms / frame unthrottled; 3 fps no throttling in 240 s, 1.04 cores (DECISIONS "HKA26.4 device pair #2").
- 2026-12-29: 26.4.5 done: world map cell-major votes, toroidal recentre (offset + wrapped strips cleared), hoisted trig / config / `replaceable` (second-largest pass, no per-cell sort or JSON), `objectBases` once per frame, per-row `groundSurfaces`, `famFull` per family, `cand` index list, `localOrientation` bounded to the occupied box. Exact: `WorldMapExactTests` (legacy copy in `HackEyeTests/Legacy`) + an end-to-end old-vs-new dump of every face / edge result on t0003 lidar (identical). HackEyeTests on BruProMax: 304 passed (+15), 29 known issues, 7 skipped, 0 failed.
- 2026-12-29: 26.4.6 dropped (user): world map ~7 ms after 26.4.5; detection is now the largest stage.
- 2026-12-29: 26.4.7 done: one bucketing pass and one labelling per class inside its bounding box (`DetectionLabels`), shared by both `detectItems` calls; SIMD inlier counts in `LidarDepth.fitPlane` (draws already first) and `Anchors.planeFit`. Measured first: detection is ~4 ms p50 on the golden lidar clips (labels ~3 ms, `LidarDepth.fitPlane` <= 0.5 ms); the plan's 15-20 ms was the pre-freeze `Anchors.planeFit` (8-17 ms on 10 frames per run, mostly the 60 RANSAC permutations that must stay for the stream). Detection p50 4.0 -> 2.5 ms. Exact: `DetectionExactTests` (+13) against `Legacy/LegacyDetection.swift`. HackEyeTests on BruProMax: 317 passed, 29 known issues, 7 skipped, 0 failed.
- 2026-12-29: verification protocol changed (user): per step the output fingerprints (`OutputFingerprintTests`, six golden clips, every stage write / speech / tones / final documents vs the previous version, simulator reference) + the step's own tests; the heavy old-vs-new suites and the full suite run once at the end (`DeepTests.on`), then on the phone.
- 2026-12-29: 26.4.8 done: detection sub-timings (`sub`, `anchorFrozen` in the timings), seg prediction overlapped with the depth input / LiDAR grid / sensors on a side queue, one-pass depth post-processing, Core ML `optimizationHints` (infrequent reshape, fast prediction) and IOSurface output backings, compute plan logged. Fingerprints identical to 26.4.7 (simulator); `CoreMLTuningTests` (26) pass; hints / backings bit-identical on the phone.
- 2026-12-29: 26.4.9 done: the stage record's `Canon` values are built on the writer queue from a snapshot taken on the analysis thread (`StageValue`, `CanonSnapshot.swift`; `Track.copy()`); lines and bin byte-identical to the legacy capture on the six golden clips (`StageRecordOffThreadTests`, `Legacy/LegacyStageCapture.swift`), fingerprints unchanged, `StageRecordTests` as before. Analysis-thread `record` 13.85 -> 0.13 ms / frame (simulator).
- 2026-12-29: 26.4.10 done (value-changing, ARKit runs only): `ARTravelYaw` ported (`Engine/egosignals/ARTravelYaw.swift`, `walkingFrame` arkit branch, per-frame use in the lookup stage); the live runner forces `ego.walkingFrame` "arkit" when the ARKit pose is in effect (bundled config untouched); ARKit runs skip Farneback / FOE in the motion step (`MotionTrack.push(flow: false)`); the incremental ego engine runs without the FOE series. Golden clips (no `arpose`) fingerprints identical to 26.4.9; `ARTravelYawTests` 12 passed (Lab cases + wiring). No ARKit walk with video on the Xcode Mac (owed, DECISIONS).
- 2026-12-29: 26.4.11 done (value-changing, ARKit runs only): the tracking pan (`flowHeading` -> `panShift` / `prevHeading`) is the ARKit yaw (cumulative, same sign and unit as `flowHcum`, per-frame yaw step within one ARKit segment; on a gap / segment change the image step if image motion is present, else the pan holds); the motion step then does no image work on ARKit runs (`MotionTrack.skipImage`: time stamp only, dx / dy / resid / foe NaN), gated by `LiveRunner.arkitPanActive` / `arkitPanGeneration`. Motion step 1920x1440 on the simulator: 4.06 ms (gray + phase correlation, 26.4.10) -> 0.00004 ms. Golden clips (no `arpose`) fingerprints identical; `ARKitPanTests` (+5), `ARTravelYawTests`, `IncrementalEgoTests` pass.
- 2026-12-29: 26.4.12 done (exact, AVCapture fallback): previous frame's forward DFT cached in `MotionTrack` (one DFT per frame instead of two), per-frame Farneback expansions (ring of the `lag` = 6 frames, 7 alive during a push, computed lazily once per frame), kernel set-up once (`Farneback.gauss`), vDSP adds / negate / scale; motion backpressure in `LiveWorkflow` (a frame arriving while a step is pending only stamps a NaN sample). `MotionCacheTests` (+3) bit-equal to `Legacy/LegacyMotion.swift` on 36 frames with a `skipImage` in the middle; fingerprints unchanged; `ARKitPanTests`, `ARTravelYawTests`, `S1FrontEndTests` pass. Details in DECISIONS "HKA26.4 26.4.12".
- 2026-12-29: 26.4.13 done (value-changing, live-only ARKit runs): `planeDetection` only while Capture feed is on (planes are read only by `CaptureFeedWorkflow`, never by the live pipeline); live-only runs take the smallest 30 fps wide-camera format of the default's aspect that the models read without upscaling (`ARKitVideoFormat.choose`, pure; recording keeps the default / its 30 fps variant; no candidate keeps the default). Every size-dependent mapping reads the actual frame size (audit in DECISIONS). Golden fingerprints unchanged; `ARKitTrimTests` (+8). Device check of the live input resolution owed; on an A14 the list may offer no smaller 4:3 format, then the step is a no-op.
- 2026-12-29: final deep run on the simulator (iPhone 17 Pro, `DeepTests.forceOn` flipped for the run only): 414 tests, 370 passed, 29 expected failures, 12 skipped (device-only / benchmarks / recordings), 3 failed, all in `ResourcesTests` and environmental: `cpuPercentOfBusyThreads` and `stageCpuMsIsNotAboveWallMs` pass when run alone (CPU timing under the parallel run's load); `samplerEmitsAllFieldsWithMonotonicTime` needs `memAvailableMB > 0`, which the simulator reports as 0 (device-only; `ProcessResources` is untouched by HKA26.4). Every 26.4 exactness suite (WorldMapExact, DetectionExact, IncrementalTones, IncrementalEgo, MotionCache, fingerprints) passed. Owed on the phone: device pairs #3 / #4, the deep run and its fingerprint reference, a real ARKit walk (26.4.10 / 26.4.11), the 26.4.13 format check.
- 2026-12-30: phone: pair at v26.4.13 (0056 / 0057): free 8.04 fps (was 5.67) at 59.7 CPU ms / frame (was 92.6), 3 fps 73.4 ms (was 97.3), load 0.83 cores; `detection.planeFit` 45 ms p50 with the anchor never frozen = the next target. A14 offers no smaller 4:3 format (26.4.13 format trim a no-op there). Phone deep run: all unit tests pass; device fingerprint reference captured and verified. Owed: a real ARKit walk; the user picks the static fps.
- 2026-12-30: static fps ramp (0058-0061, same run each): 4, 5, 6 fps no throttling in 240 s (load 0.83-0.86 cores); 7 fps throttles at 120 s (x1.81, 1.12 cores). 6 fps = highest fixed rate without throttling within 3 min; the 6 fps run had a lighter plane fit (14 vs 25-32 ms). Static fps: user's call.
- 2026-12-30: 26.4.14 done (value-changing, LiDAR runs): no plane fit when the run has LiDAR (LiDAR's scale replaces the anchor); without LiDAR the config (`plane-lidar` -> none) never had one. Golden LiDAR clips: only the unread `depthPitchDeg` report field changes. Estimated 6 fps load ~0.77 cores with LiDAR (was ~0.93).
- 2026-12-30: live-only runs (recording off, v26.4.14): 5 fps 0.62 cores no throttling; free 12.7 fps throttles at 90 s; recording costs ~0.18 cores. 26.4.15 done: static pace 5 fps recording / 8 fps live-only (user). Next: the user's walk.

## Versions
| Version | Step | Commit |
|---|---|---|
| 26.4.1 | pace switch + build settings | 1b40c25 |
| 26.4.2 | dead-work removal | e04b8a7 |
| 26.4.3 | incremental tones | 680fc1b |
| 26.4.4 | run-anchored incremental history | 7bae094 |
| 26.4.5 | world map single-thread fixes | 48c2341 |
| 26.4.7 | detection labels and plane fit | c23bced |
| 26.4.8 | overlap the Neural Engine wait, detection sub-timings | 7ebec02 |
| 26.4.9 | stage record encoded off the analysis thread | 3f82428 |
| 26.4.10 | ARKit walking frame | 3ef3dc5 (+ review fix 867d338) |
| 26.4.11 | tracking pan from the ARKit yaw | 38816e9 |
| 26.4.12 | motion caches for the AVCapture fallback | 3b275d3 |
| 26.4.13 | ARKit session trims | d7c53db |
| 26.4.14 | no plane fit with LiDAR | cc03715 |
| 26.4.15 | static analysis fps (5 recording / 8 live) | this commit |
