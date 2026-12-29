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
