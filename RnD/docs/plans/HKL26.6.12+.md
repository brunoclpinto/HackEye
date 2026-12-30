# HKL26.6.12+: pre-plan for the Lab after v26.6.11

> **Renumber note (2026-12-30):** the Lab's parity with the app took the next version: **v26.7.0 = parity** (`plans/v26.7.0.md`, branch HKL26.7, milestone HKL26.7). The fusion and every pre-plan version below move to **v26.7.1+** (v26.6.12 -> v26.7.1, v26.6.13 -> v26.7.2, and so on; the HKL26.6 branch is closed at v26.6.11).

Status: **pre-plan** (user, 2026-12-28). **Numbering update 2026-12-28:** the fps fix (section 0) shipped first as v26.6.11 and the fusion moved to v26.6.12, so the versions below shift by one (v26.6.12 → v26.6.13 ... freeze v26.6.18). We start it once v26.6.11 (calibrated fusion + joint rule re-tune) has shipped, and it becomes per-version plans (`v26.6.x.md`) then. It replaces the version list after v26.6.11 in `v26.6.md`. The v26.6.12 and v26.6.13 contents from that list are kept here, and the freeze moves to the end.

Inputs: `v26.6.md` (R7 walks, "Cross-recording consistency", "Phone cost: sensor rates vs live fps"), the R7 batch 0027-0032 (2026-12-28) and `Apple/docs/plans/HKA26.3.md`.

## Proposed order

| Version | Theme | Changes speech? |
|---|---|---|
| v26.6.13 | Remaining multi-source metrics (speed / step, depth-scale anchor) + a consistency objective | yes, reviewed |
| v26.6.14 | Phone cost I: CPU stages faster at identical output | no (0 drift) |
| v26.6.15 | Phone cost II: motion step rate / ARKit-derived motion | yes, A/B + guard |
| v26.6.16 | Near-range depth bias + depth consistency across walks | yes, reviewed |
| v26.6.17 | Parity root cause: phone stage record import, model vs rules split | no |
| v26.6.18 | Freeze for the phone: device config, parity corpus, one consolidated Xcode prompt | n/a |

Everything that changes behaviour comes before the freeze, because the device config is frozen once at the end. The identical-output items (v26.6.14, v26.6.17) can move if a walk or a blocker requires it.

## 0. First: frame-rate independence (R7 batch 1, 2026-12-28)
The rules give different output at different analysis fps: on the same walk, 6 fps gives ×1.9 the beeps and ×1.35 the speech and tones of ~3 fps (v26.6.md "R7 batch 1 results"). The phone's fps varies with thermal state, device and later optimisations (sections 2-3), so this has to be fixed before any tuning.
- Find the per-frame counters (debounce, minFrames, confirm, coast, beep repeat, EMA in frames) and convert them to seconds, or normalise them by the frame interval.
- Gate: one walk at 2, 3, 6 and 10 fps gives speech / beeps / tones per minute within ±10 %, and the per-object first-warning time within 0.3 s.
- Lab default for a recording without a timings sidecar: the phone's typical rate (~3 fps), not 6 fps, until fps independence lands.
- Runs before v26.6.12's tuning. It may be its own version (v26.6.12, with the rest shifting by one).

## 1. Remaining multi-source metrics (was v26.6.12)
- **Speed / step:** cadence × step (scaled by GPS positions) vs ARKit vs fused speed.
- **Depth-scale anchor:** LiDAR vs gait vs ARKit plane (`resolve_anchor`, `_DepthScale`, `_PlaneAnchor`).
- Source selection or weighting by the harness, config defaults where possible. Gate: `tools/collision_score.py` / `reference_score.py` show no regression on iPhone recordings.
- **Consistency objective (user, 2026-12-28: major depth / speech / beep variation between recordings):** every tune and harness pick also scores the spread across walks, not only the mean. Per walk this covers the depth error per band, and speech / beeps / tones per 100 m of ARKit distance. A candidate that improves the mean but widens the spread is not picked.
- Make the R7 batch scoring a tool: `tools/ab/consistency.py`, which produces the per-walk table (depth raw / scaled per band, Lab and app rates per 100 m, app parity per pose source, camera-height source) and a DECISIONS-ready summary.
- Scene density: normalise rates by the scene (e.g. people / cyclists per minute from tracks), so a crowded walk (0028: 4× the beeps, mostly people and cyclists) is not read as drift.

## 2. Phone cost I: faster CPU stages, identical output (energy, fps, heat)
Measured on 0032 (live 2.8 fps, totalMs p50 392 ms). The CPU rule stages cost more than the models: **preprocess 107 ms, worldmap_step 80 ms, detection 75 ms** per frame, against seg 55 ms and depth 16 ms (Neural Engine).
- Profile these three on the Lab engine and on the A14 (Instruments), then optimise without changing the output: vectorised grids, per-run constants, fewer copies, `searchsorted` slicing. Parity and equivalence tests must stay at 0 drift.
- Target: totalMs p50 under 250 ms (≥ 4 fps live) on the A14, then toward the 10 fps goal (production goal 10 fps = 100 ms per frame).
- Xcode prompt: the same changes in Swift, held to byte parity by the golden tests.

## 3. Phone cost II: the motion step at camera rate (changes behaviour)
The user asked whether sensors matched to the live fps would save energy. IMU (100 Hz) and GPS (1 Hz) are cheap and need their rates, and ARKit needs its 30 Hz frames. The lever is the **motion step on every camera frame**: 30 Hz × 21 ms p50 ≈ 63 % of a CPU core, all the time (Lab: motionFrames 10866 vs 1163 analysed on 0024). It feeds FOE walk yaw, resid and keyframes.
- Lab A/B: motion at 15 / 10 Hz, and motion parts from the ARKit pose (rotation and translation per frame) where ARKit is normal. Keep flow only where ARKit is absent or limited.
- Guard: speech / beep match against the current default per walk, the walk-yaw error against ARKit truth, and keyframe quality. Pick the lowest rate that is neutral.
- **Production without recording:** a guidance-only mode with no HEVC encode, no LiDAR file (~1.5 GB per 10 min) and no full telemetry. The sidecars the Lab needs stay (live, timings, a slim telemetry). This is a decision for the user and an app change (HKA).
- Measure with the resources sidecar (HKA26.3 part 2) on a 3-minute walk before and after: fps, thermal state (0032: fair on 73 % of frames), battery drain per minute.

## 4. Depth: near-range bias and consistency
- **Open scenes (0028 seafront, 0-150 s):** raw HKM 8-11× too far against LiDAR, and the one-shot `plane-lidar` anchor (frozen after 6 frames) can't recover it. Options: a per-frame or tracking LiDAR scale while LiDAR is present, an anchor reset on a scene change, and teacher / student data with sea / beach / open-sky scenes.
- Raw model depth vs LiDAR on 0024: +45 % at 0-1 m, +10-13 % at 1-3 m, +7 % at 3-5 m; the scale correction brings 1-5 m to ~2-6 %, but 0-1 m stays +32 %. Compare this across all R7 walks (batch report) and fix the near band: a per-band correction in the scale stage (LORO-fit), or HKM teacher / student data for 0-1 m (HKM26.1.6 already failed its gate at 0-3 m).
- The LiDAR score's 5-8 m band reads ~+160 % to +174 % on every run: the LiDAR range ends there, so the score is wrong. Exclude or fix that band in `lab/stages/lidar.py`.
- No-LiDAR mode: the same per-band table with `ego.simulate.drop: ["lidar"]` on every walk. The spread across walks is the target, not only the mean.

## 5. Parity root cause (app vs Lab)
- 0024 on v26.6.10: speech share 43 % (gate 90 %), tones ratio 0.73. The causes are not split yet (model stage vs rules vs pose source).
- Import the phone stage record + resources sidecars (owed since v26.6.0 part 2, once a walk with them exists). Add a "replay on the phone's grids" mode for a stage-by-stage diff, and a resources panel.
- Pose source check: a legacy re-run (`ego.poseSource` "legacy") on every live walk. 0024 / 0026 ran legacy live, while 0027 / 0028 / 0032 ran the ARKit pose (app HKA26.2 21d8012). The re-run whose output matches the app better confirms it.

## 6. Geometry: portrait feeds
- The Chest-center walks 0030 / 0031 are portrait (960x1280) and crash the app in the first full-frame analysis (HKA26.3 fix). Once the fix lands, record a center walk and run the full Lab analysis on it. Add a portrait iPhone fixture (736x1280 base), so portrait stays covered on both sides.
- Orientation changes mid-walk: the app restarts the motion track and the run clock when the device orientation changes (`LiveWorkflow.swift:171`). Check the Lab's behaviour on such a walk and decide whether that should be one run.

## 7. Data still owed (the user records them when possible)
- Subway-station stairs (GPS loss, the floor-height stairs gate of v26.6.9).
- Dusk or a yawed mount (ARKit degradation, known walk-yaw offset), if not in the R7 batch.
- A Chest-center walk after the crash fix (section 6).
- Live guidance ON for every walk (0029 was plain capture: no live / timings sidecars, so no parity data). After HKA26.3 it is always on (no option).

## App side: HKA26.3 (2026-12-28)
The app goes before v26.6.12 (user: "move to xcode"). Plan: `Apple/docs/plans/HKA26.3.md`. Its phase **L1** is Lab work on HKL26.6: device config v26.6.11, a config key audit, a golden corpus re-capture (+ 0032 ARKit, 10 fps and portrait cases), the 0024 walk golden, and resize vectors. The stage record import (section 5) lands after the first walk with HKA26.3 A2.

## App defaults the Lab can rely on
- **ARKit always on** (user, 2026-12-28; HKA26.3): every phone session runs ARKit unless the hardware can't. So the ARKit-based defaults (pose, position, floor height, walk yaw, fused calibration) are the main path, and legacy / no-ARKit is a fallback that stays tested but is not the tuning target.
- **Live guidance always on** (user, 2026-12-28; HKA26.3): every session runs the live workflow, so every recording carries `.live.jsonl` + `.timings.jsonl` (app parity and the phone frame list on every walk). Recordings without them (0029, older) stay accepted at the 3 fps default.

## Parked (not in this plan)
- Head mount (no harness), multi-camera recording , external cameras / lens profiles (HKA26.3 "Later": built when the hardware exists).

## Per-version delivery
Same as `v26.6.md` "Per-version delivery". Each version gets its own `v26.6.x.md`, the DECISIONS entry, a VERSION bump + `docker restart rnd-lab-1`, a commit on HKL26.6, a push, a mail and the stray check.
