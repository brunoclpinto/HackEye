# HKA26.3: notes for the Lab (iOS side, 2026-12-28)

Plan `Apple/docs/plans/HKA26.3.md` (Progress log has every step). A0, A1.1-A1.4 and A2 are committed on `HKA26.3`.
The Lab's docker and the HackEye-Models mount are not on the Xcode Mac, so phase L1 is owed by the Lab:

## Owed by the Lab (L1)
1. **L1.1 re-export.** `common/config/device/hkm-v26.6.11.json` is a **provisional** export: the Lab's
   `tools/export_device_config.py` at RnD/VERSION v26.6.11, run in a local venv, with `inference.depth` copied from
   `hkm-v26.5.22.json` (no models repo here; depth model unchanged, HKM26.1.6). sha256
   `eaed4ca267d65e251deaaa5125effad3c37ae786fc8d7331964d3546f48fcc89`. The container export must reproduce it; if not,
   send the diff (the app pins the sha in `S1FrontEndTests`).
2. **L1.2 key audit: done on the iOS side.** The table is in the plan under A1.1; the fixture is
   `Apple/HackEyeTests/Fixtures/config_keys.json`. Swift now accepts `worldmap.traffic.mode` "on", reads
   `collision.defaultCamera`, and no longer reads the keys the Lab deleted.
3. **L1.3 re-capture the golden corpus at v26.6.11** (6 cases of 0014, `iphone0032-arkit`, its 10 fps twin,
   `iphone-portrait` once the Chest-center walk exists). 29 app golden comparisons are `withKnownIssue` keyed on
   corpus labVersion != bundled labVersion, so they turn strict automatically after the re-capture. That is the A1.5
   gate. The canonical Item / Track now carries `role_s`, `prox_s`, `present_s`, `present_t0`, `role_t0`,
   `feature_s`, `feature_last_t`, `prox_t0` in the Lab's field order (unverified against a v26.6.11 corpus).
4. **L1.4 walk golden** `common/fixtures/parity/walks/iphone0024-0-180.events.json`.
5. **L1.5 resize vectors:** `RnD/tools/resize_vectors.py` exists and its `.npy` are in
   `Apple/HackEyeTests/Fixtures/resize/` (opencv-python-headless 5.1.0, numpy 2.6.0 here). Please re-run it in the
   container and confirm the bytes. Finding: the float **both-axes-down** `Resize.area` (unchanged code) differs
   from cv2 by up to 12 ulp (1.9e-6) on 160x88 -> 120x68; the new upscale path is within 1 ulp.
6. **L1.6 portrait checks:** the Lab's seg grid for a portrait recording (Swift: 240x320); the portrait depth grid
   stays 120x68 squashed, as in the Lab.

## Decisions / differences the Lab should know
- Portrait crash cause confirmed from the device `.ips`: float `Resize.area` precondition (no INTER_AREA upscale)
  via `HkmDepth.stored`. Fixed by porting OpenCV's linear area-mode path for float.
- `poseSource` "auto": the live runner judges `ego.arkit.minPoses` / `minNormalFrac` on the poses it has at setup
  (as the Lab's causal runner); batch replay judges the full arrays. See device-parity §7.
- A1.4: the merge into a *queued* event is also marked `unspoken` (following `policy.py` `_mark_unspoken`, not the
  plan's text).
- New sidecars on every recording: `.resources.jsonl` (device-parity §4.3), `.stages.jsonl` + `.stages.bin`
  (§4.4). The Lab importers are owed (pre-plan v26.6.17).

## Run metrics (2026-12-29, for the Lab's cost panel)
- fps, thermal state, Neural Engine time and background cost are derivable from `timings` + `resources`; the app
  reports CPU ms per frame (raw / unthrottled), throttle factor + onset, accelerator ms, background cores, load cores
  and a heat model (τ ≈ 600 s). Reference implementation: `Apple/tools/run_metrics.py`; rationale in Apple
  DECISIONS "HKA26.3 run metrics".
- On the A14 the CPU clock drops ×1.9 ~90 s into a run regardless of `thermalState`; the accelerator ~×1.3. For
  cost decisions, CPU work is the expensive kind.

## HKA26.4 (2026-12-29)
Phone efficiency takes full priority; the Lab follows later. Value-changing phone steps (26.4.4 run-anchored incremental history = the Lab's "whole" batch, not the causal 30 s runner; 26.4.10 `ARTravelYaw` walking frame; 26.4.11 pan from the ARKit yaw; 26.4.13 live video format) each leave a note here. The Lab's `series.py` already has no motion cadence (the pre-plan's P1 Lab note was wrong). Plan: `Apple/docs/plans/HKA26.4.md`.

### 26.4.4 run-anchored incremental history (value-changing)
- The phone's ego series now equal the Lab's whole-run batch (`Pipeline.run` / `Stages.setup` / `egoSeries`) over the samples so far, not the causal 30 s runner. Cadence, stationary, heading, walking yaw, pitch/roll and flow pan are anchored at run start; the old 30 s rebuild only remains as the fallback (non-mobile, raw IMU, gps / device heading, bias not corrected, out-of-order sample, lost block, window-length ties).
- Lab adoption question: the phone fixes the cadence step `dt` (median diff of the 60 Hz vertical grid) at setup, because the batch's median varies in the last bits with the array length. The tests inject the same `dt` into the batch (`cadenceDtOverride`) and are bitwise equal. On a long run the natural batch `dt` differs from the fixed one in the last bits (11 of 18 compares in the tiled 776 s run), so against a Lab run over the whole file the phone's cadence can differ at the 1e-15 level. Decide whether the Lab also fixes `dt` after the first window (phone priority: the phone keeps it).


### 26.4.10 ARKit walking frame (value-changing, ARKit runs)
- The phone forces `ego.walkingFrame` "arkit" (`ARTravelYaw`, ported from `arwalk.py`) on ARKit runs when the ARKit pose is in effect, and skips Farneback / FOE there (no FOE fallback: psi 0, source "none" until the first estimate and after the 10 s hold). The bundled config still ships "auto" with `arkitWalk.auto` false, so AVCapture runs keep the FOE. Lab adoption question: whether the Lab's default should become "arkit" for recordings with `arpose` (the Lab's `auto` + `arkitWalk.auto` true keeps the series fallback). Old-vs-new on a real walk is owed (no ARKit walk with video on the Xcode Mac).

### 26.4.11 pan from the ARKit yaw (value-changing, ARKit runs)
- On ARKit runs (pose in effect, walking frame "arkit") the phone takes the tracking pan (`flow_heading` -> `pan_shift`) from the ARKit camera yaw instead of image phase correlation, and its motion step does no image work (`flow_heading` is the cumulative ARKit yaw step, held over tracking gaps). The Lab's `flow_pan` stays the image shift.

### 26.4.13 ARKit live-only video format (value-changing, phone)
- Live-only ARKit runs take the smallest 30 fps wide-camera format of the default's 4:3 aspect that the seg (1280x736) and depth (640x352) inputs still read without upscaling (e.g. 1024x768 instead of 1920x1440); recording keeps 1920x1440. The seg / depth inputs of those runs come from a lower-resolution source (other resampling); Lab replays are unaffected. Device check owed (supported list, chosen format, LiDAR, tracking, A/B walk); plane detection is off unless Capture feed is on.
- **v26.4.14 (2026-12-30):** the phone no longer runs the plane fit when LiDAR is in effect (live runner `planeFitWithLidar` false): LiDAR's scale replaces the anchor; frames without a LiDAR scale have no plane fallback and `depthPitchDeg` is null. The Lab batch path is unchanged.
- **v26.4.15 (2026-12-30):** the phone's analysis pace is static: 5 fps while recording, 8 fps live-only (was free-running); `-debug.analysisFps` overrides it. Recordings from now on carry "paced-5fps" in the timings header.
