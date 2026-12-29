# HKA26.4: processing capacity on the phone

**Status:** pre-plan (user, 2026-12-29: "your answers to my questions should be implemented, they will improve greatly the processing capacity on the phone. same for your suggestions. put this information into a HKA26.4 pre-plan"). To be detailed into an approved plan before implementation.
**Branch:** `HKA26.4` (from main after the HKA26.3 squash).
**Workers:** Sonnet in the Xcode session; Opus plans and reviews each step.

## Priority (user, 2026-12-29)
"Phone is priority, lab is just a playground to understand the inputs and try to improve on the calibration and workflow without overusing the phone."
- Phone speed-ups are implemented on the phone even when they change values in the shared rule stages; they don't wait for the Lab.
- **Exact** steps (bit-identical output) keep the golden / LiveRunner tests as their guard, plus an old-vs-new equality test.
- **Value-changing** steps are validated on the phone: replay of recordings, old vs new (events, speech, tones, the series they change), plus timing. Each leaves the Lab a note so its replays mirror the phone.
- Every finished step is a minor `26.4.N` (MARKETING_VERSION + `AppMilestone.version`, commit title `v26.4.N: ...`). The first commit is the 26.4.0 bump.
- No extra runs: a phone run is done only when its result can change a decision. Timing comes from the sidecars, read with `Apple/tools/run_metrics.py`; a profile only when a step's stage timing doesn't explain the change.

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

Rows 1, 4 and 5 are the timings' `preprocess` (92 ms together). Stages 6-11 must run in order (each reads what the one before wrote), so the gains come from removing work, overlapping the independent pieces and splitting loops across cores.

## Steps (in order of gain; each one a minor)

### P1 Camera-motion cadence only without IMU (exact)
`Stages.egoSeries` (`Stages.swift:503-537`) computes `Egosignals.motionSeries` with its cadence, then, when `sensorSeries` exists, replaces `mser` with the IMU cadence (v26.6.4: cadence and stationary are the IMU's). `sensorSeries` reads only `mser.mt`. Compute the motion cadence only when there is no sensor series (the time base and `hcum` stay). Saves ~25 ms CPU per frame (~9 % of frame work). Lab note: same dead work in `series.py`.

### P2 History refresh in parallel with the models (exact)
The refresh reads only the motion and sensor samples; the analysis thread waits ~50 ms per frame on the Neural Engine. Run the refresh (row 5) on a second queue between the sensor snapshot (row 1) and the stages, while rows 2-4 run; join before row 6. The refresh mutates `RunState` (series, headings stitched to the previous frame), the models don't, and the previous frame's stages have finished, so the output is identical. ~70 ms less per frame (~25 % latency).

### P3 World map loops across cores (exact)
- `Fusion.snapshot`: each map cell is computed on its own (votes → class, confidence, layers); split the cell range across cores with per-worker scratch (`v`), same per-cell arithmetic.
- `StaticMap.measure` per item (face edge): per-item results, caches merged in item order.
~25 ms less per frame. Guard: old-vs-new equality on recorded frames + golden.

### P4 Incremental history (value-changing; the biggest single gain)
Why it rebuilds today: the Lab's functions take a whole recording; live, the same functions run over the last 30 s each frame (simplest way to keep Lab parity). Cadence is 4 s windows every 0.1 s, so ~300 windows are recomputed per frame for ~3 new ones. The resampling grid starts at the crop's first sample with the crop's median dt, so no window repeats (the 26.3.15 cache hits ~3 % in steady state).
- Anchor the resampling grid to the run clock with a fixed dt (from the sensor rate), keep ring buffers of samples and of per-window results, compute only the new windows, drop the oldest.
- Same for the other parts of the refresh: motion energy, stationary, vertical signals, gravity angles, heading cumsum (append + continue instead of stitch).
- A run-anchored grid is also what the Lab's batch run uses, so live should move closer to the batch reference.
- Expected: refresh ~82 ms → a few ms. Validate: replay recordings (0024, 0026, 0032, 0039-0048) old vs new: per-sample cadence / stationary / heading differences, events and speech agreement; then one timed phone run.

### P5 Optical flow on the GPU (value-changing; the biggest energy gain)
Farneback (pyramid, separable Gaussian blurs, polynomial expansion, per-pixel flow update) on Metal compute, at 30 Hz on the motion queue. Not bit-exact (float order, FMA). Validate: per-frame dx / dy / resid / FOE vs the CPU flow on recorded frames (tolerance to be set from their effect on the series and events), then one timed run with the energy view (E6-style). Frees ~0.3 core.

### P6 Smaller exact items (only if still worth it after P1-P5)
- Seg CPU post-processing while the depth model runs on the Neural Engine (5-10 ms).
- Plane-fit hypotheses evaluated in parallel after drawing them in order (the stream stays sequential).
- Cadence windows across cores (only if P2/P4 leave the refresh on the critical path).
- Tones: incremental instead of re-reading the whole run (grows with run length; negligible at 4 min).
- Sensor parsing incremental (~1 % of CPU: lowest).

### P7 Rates (after P1-P5 change the costs)
- Re-test the fixed 3 fps analysis (`SchedulerPace`) once a hot frame is well under 333 ms: one free + one paced run, each from a cool phone.
- World map snapshot only when read (or at a lower rate), if still significant.
- Motion every 2nd source frame only if P5 is not enough.

### Not worth doing
- Cadence on the GPU: double precision (no FP64 on the GPU), and P4 removes ~99 % of it.
- Plane fit on the GPU: its random draws are sequential.
- Motion queue on the efficiency cores: 13.5 ms on a performance core, likely over the 33 ms budget on an efficiency core.

## Evaluation
- Each exact step: old-vs-new equality tests + full HackEyeTests on BruProMax (0 failed; known issues unchanged).
- Each value-changing step: the replay comparison above, logged in DECISIONS, plus a Lab note.
- One timed 240 s run after P1-P3 together and one after each of P4 and P5 (`run_metrics.py`: CPU per frame unthrottled, load cores, throttle onset, fps). No other runs unless a result is unclear.
- Target from HKA26.3 E6: totalMs p50 < 250 ms hot; 10 fps goal at the full clock.

## Carried over from HKA26.3 (not blocking this plan)
- Device: E2 orientation walks, E4 route walks (0024 / 0026, Chest-center), E5 walk version, E6 30-min energy walk, E7 VoiceOver pass.
- Lab (playground, when useful): L1.1 re-export check, L1.3 corpus re-capture at v26.6.11 (turns the 29 golden known issues strict), L1.4 walk golden, L1.5 resize vectors, L1.6 portrait checks; importers for `resources` / `stages` sidecars. See `Apple/memory/hka26_3_lab_handover.md`.
- Owed walks from the earlier pre-plan: subway-station stairs, dusk or a yawed mount.
- Open from HKA26.3: the cadence-cache (26.3.15) becomes useful only with P4.
