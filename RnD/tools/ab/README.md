# tools/ab: A/B harnesses (run in the Lab container)

Rule (user, 2026-12-18): the truth is the default collision run c1 (LiDAR + GPS + IMU); a variant runs without the helper / sensor under test
and is scored by its paired per-object deviation from it, with a bootstrap 95 % CI, plus the speech / beep guard.

- `gender_ab.py` (v26.5.14): gender "not set" vs "male", both without LiDAR. Results `/debug/lab/gender_ab.json`. Kept as the record of that A/B.
- `sensor_ab.py` (v26.5.15): the sensor-loss harness. Cases L, G, I, LG, LI, GI, LGI (`ego.simulate.drop`), `--overrides` = a correction candidate
  (collision dotted keys), `--baseline <label>.json` = the CI is of (variant - baseline variant), `--label` names the output:
  `/debug/lab/sensor_ab/<label>.json` + `.md` and the kept variants `/debug/lab/sensor_ab/<label>/<case>/<rec>/{hazards,events}.json` (`--reuse`).

      docker exec rnd-lab-1 sh -c "cd /rnd && python tools/ab/sensor_ab.py --label baseline"
      docker exec rnd-lab-1 sh -c "cd /rnd && python tools/ab/sensor_ab.py --label a1 --cases L,LG --overrides '{\"depth.mobile.objectFactorNoLidar\": 1.2}' --baseline /debug/lab/sensor_ab/baseline.json"

  Metrics: objects = same frame index + track id, truth <= 20 m; mean / median |dev|, bias per 0-3 / 3-6 / 6-10 / 10-20 m; clock-hour and bearing
  deviation of the matched hazards, mean heading-series deviation; camera height (median of the frame ego height, else the setting) and step length
  vs the truth; speech (same text) and beeps (same kind) matched within 0.7 s, per role; `lab.stages.audit` tallies.
  Importable: `evaluate`, `run_variant`, `score_variant`, `paired_diff`, `bootstrap_ci`, `pool`, `loro(fit, case, ...)` (fit on 3 recordings,
  score on the 4th), `baseline_slims_of`. Tests: `tests/test_sensor_ab.py`.
- `fit_nolidar_curve.py` (v26.5.16, A1): LORO fit of `depth.mobile.noLidar.curve` (per-knot median or `--wmed` weighted median of truth / variant, fit on the 3 training recordings' uncorrected variant, `--maxvar` 12 m against the truth <= 20 m censoring, `--mono` pool-adjacent-violators) scored with `sensor_ab.loro`. Output `<label>.json` / `.md`.
- `grid_nolidar.py` (v26.5.16, A2): `run` scores a grid of formula candidates (`grid_a2_coarse.json`: dotted keys of `distance.planeTrack.*`, `depth.mobile.objectFactorNoLidar`) on all four recordings (shardable), `pick` does the LORO selection (lowest mean |dev| on the other three) and scores the pick with the audit and the CI vs the baseline.
- `sensor_ab.py --truth <cid>` (W2, v26.5.16): the truth collision id (default: the latest finished one of each run; after the v26.5.16 Lab wipe the truth is c2).


v26.5.16 additions (W2):
- `sensor_ab.py --truth <cid>`: the truth collision id; default = the latest finished collision of each run (`latest_collision`; ids are never reused, a failed slot has no files).
- `grid_loro.py`: run a named grid of override candidates for one case, then LORO selection (per held-out recording: the candidate / "off" with the lowest pooled mean deviation on the other 3) and the pooled (corrected - uncorrected) CI. Output `/debug/lab/sensor_ab/<label>-loro.json`, kept variants `<label>-<name>/`.
- `warn_loro.py` + `warn_timing.py`: the A5 score, first danger warning per truth-warned object (tracks paired by label + first-warning time within 4 s, since event track ids drift), late seconds + 5 s per miss, `extra` = unpaired variant warnings.
- `guard.py <case> <label-dir>...`: speech / beep match vs the truth and audit real / wrong per kept variant.

v26.5.17 additions (W1, -GPS):
- `gps_attr.py`: named variants of case G (or `"full": true` = the default pass, the determinism floor) with one GPS consumer restored in isolation (`"step": "gps"` = the typed step is the truth's GPS-measured step, in-process via `recordings.get_settings`), scored by paired distance deviation, warning timing and speech / beep match. Kept variants `<label>-<name>/G/<rec>/`.
- `nogps_loro.py`: LORO fit of `calibration.noGps.{stepRatio, cadenceSlope, cadenceRefHz}` (mode `ratio`, `cadence`, `fixed:<r>`) from the truth c1's GPS-measured step, height and median cadence; pooled held-out CI of (corrected - uncorrected G), warning-timing cost diff CI, guard tallies.

v26.5.17 additions (W2, no-IMU):
- `sensor_ab.py --pair geom` (default `track`): objects are paired per frame WITHOUT track ids: same `className`, bearing within `GEOM_BEARING_DEG` (8 deg) and image-box overlap (IoU > 0), greedy one-to-one, cheapest first (cost = |bearing diff| / tol + (1 - IoU); the distance is not used, so the deviation is not biased to zero). The pair key stays (frame, TRUTH track id), so `paired_diff` works across variants. Needed for I / LI: with the IMU gone the track ids diverge (v26.5.15: 290 pairs); geom gives ~65,000. `sensor_ab.set_pair`, `geom_match`; `grid_loro.py --pair geom`.
- case `N` = nothing dropped (the full-sensor default re-run: the determinism floor).
- `rescore` of kept variants: copy `baseline/<case>` into a new label dir and run `sensor_ab.py --label <new> --cases <c> --reuse --pair geom --truth c1`.
- `compare.py <case> <baseline-label-dir> <label-dir>...`: one row per kept variant dir: paired distance deviation (geom pairing), (candidate - baseline) diff + seed-0 bootstrap CI, clock-hour deviation, warning-timing cost diff CI (`warn_timing`; track ids drift without IMU, paired by label + time) and the guard (speech / beep match, audit wrong).
- `grid_loro.py` overrides must name leaf values (`calibration.noImu.stationary.enterPx`, never the section `...stationary`): the collision override check rejects a section with 422. `--pair geom` and `--reuse` for kept variants.

v26.5.19 additions (W2):
- `sensor_ab.py --runs <json | file>`: recording -> run id; the variant cases run on those runs' stored depth (e.g. an `hkm-depth` analysis run) while the truth stays the default runs' c1 (`RUNS`). `set_runs`, `load_runs`, `VRUNS`. `--overrides` takes collision dotted keys such as `distance.planeTrack.gamma`.
- `compare.py ... --recs 0021`: only these recordings; each row now has `warn` = {truth, miss, extra, lateN} (pooled warning-timing counts).

v26.5.20 additions (W3, per-depth-model calibration against the LiDAR hindsight truth):
- Truth: `hindsight.py build` (run in a container that mounts the labels, `/depth` = `~/media/hackeye-models/learned/depth`, and `/debug`) gives every c1 hazard of the four default runs a distance `T` from the HKM26.1 D0 labels: static = median label depth of the lowest 25 % mask rows (tier 1 + tier 2 on valid frames), ground feature = horizontal ground distance, mover = tier 1 only plus the same track's future tier-1 position back-propagated <= 3 s (constant-velocity fit, stable tracks only). `hindsight.py check` verifies the time mapping (label frame nearest to the hazard time; one frame off doubles the error). Output `/debug/lab/hindsight/<rec>.npz` + `summary.json` (coverage per band).
- `hindscore.py`: pairs a variant's hazards with c1's (geometric pairing, not limited to c1 <= 20 m) and scores them against `T`; per band (0-3 / 3-6 / 6-10 / 10-20 / 20-30 m of T), static (incl. ground features) vs mover, near field (T < 6 m), paired differences.
- `matrix.py`: the case x row x recording runner (`offline_pass.scratch`, spawned workers, resumable, results reduced to a slim gz-pickle under `/debug/lab/sensor_ab/m20/<row>/<case>/<rec>.pkl.gz` so 128 passes do not keep 30 GB of hazards). `rows.json` = per row the runs (`zerosRuns` for the IMU-dropped cases), the collision overrides and per-recording overrides (the leave-one-out fold).
- `fit_profile.py`: closed-form stage fits (plane gain / gamma, object factors, noLidar curve) from a start pass against the hindsight truth, verified by real passes and kept per stage only if the held-out score improves (leave-one-recording-out over 0014 / 0018 / 0019; 0021 gets the final fit): `plan`, `matrix.py`, `judge`, then `rows` / `profile`.
- `report.py`: the decision tables (one per case and recording group) and the verdict matrix (case x profile), reference row `da2-refit`; seed-0 numpy bootstrap CIs.
- `equiv_profile.py`: the default pass of a run under the profile merge vs its stored c1, byte for byte.
- Collision config: `depthProfiles` (per depth variant), `depth.profile` (the run override naming another profile), `depth.anchor` (force the anchor mode of the stored map). See CONTRACTS §7.3o.

v26.5.20 addendum (W4, peer decision):
- `nearwarn.py`: the user's framework (target = c1, decision among the depth peers of one case). Splits the c1-warned tracks into near (c1 distance at the first warning <= the LiDAR reach `nearM + blendM` of c1's `hazards.json settings.depthMobile.lidar`, 6 m; `--reach` overrides) and far, then per case x group x row: missed / late / mean cost (CI) vs c1, hindsight distance, the peer ranking per axis (distance, near warning, far warning; tie = the CI of the paired difference to the best includes 0) and the summary matrix. `nearwarn.py explain --case L` = near / far misses per row and example tracks. Output `/debug/lab/sensor_ab/m20/nearwarn.{md,json}`. Tests `tests/test_nearwarn_reviewscore.py`.
- `reviewscore.py`: the matrix on 0014 scored against the user's reviews (`tests/fixtures/iphone0014_review{5,4,3}.json`, windows of review 5): recall of the correct events (type, class, clock +-1 h, +-1 s / +-2 s), false alarms (incorrect / remove still fired), unreviewed events, step-count error; c1 = the ceiling; winner per case by an exact sign test. Output `/debug/lab/sensor_ab/m20/reviewscore.{md,json}`.

v26.5.21 additions (W5, merged `hkm`, DA2 removed):
- `sensor_ab.RUNS` = `default_runs()`: the truth runs (their default pass c1 is the target) are the latest finished default `hkm` runs of 0014 / 0018 / 0019 / 0021 in the Lab store; while a recording has none, it falls back to the v26.5.20 DA2-era run (`V26520_RUNS`). `hindsight.py` and `fit_profile.py` keep naming the v26.5.20 runs explicitly: the hindsight truth `T` is keyed to the c1 hazards of those runs, and the stored matrix `m20` is the record of that study.
- `hkm_maps.py`: an `hkm` depth map for a stored run as a SCRATCH run (symlinked grids / motion, own `depth.npz`, `--cond imu|zeros`), for a scratch Lab dir (`HACKEYE_LAB_DIR=/debug/scratch-w5/lab`, symlinks to the live store's recordings / sensors / runs). It never goes through the live Lab. The 0021 map equals the stored `hkm-depth` run's (max difference 0).
- `fit_profile.py`: profile `hkf` (the merged `hkm` on the scratch maps, curves fitted from scratch) and stage `F` (case N = a LiDAR pass): `depth.mobile.lidar.farCurve` (knots 6, 8, 10 m, beyond the fusion blend `nearM + blendM`); the N chain (`ON`, `F`) and the L chain (`P`, `OL`, `C`) are independent.
- `nearwarn.py` / `reviewscore.py`: `--peers row,row,...` ranks / decides among any matrix rows (default: the v26.5.20 rows).

v26.6.0 additions (W2):
- `app_parity.py`: the app-parity gate. For each recording (default `Chest-left-iphone-0024`, `Chest-right-iphone-0026`) it takes the latest finished frame-list run with collision `c1` (or `--run` / `--cid`), calls `lab.features.appsidecars.compare_app` and writes `<out>/app_parity.json` + `.md` (default `/debug/lab/app_parity`; the Lab store is only read). Report: counts same / changed / only app / only Lab, the share of the app's speech that is same or changed only by the step count (`in 7` / `in 1 step` / `5 steps` replaced), the Lab / app tone ratio in the compare window, and every difference (t, app text, Lab text, class `steps` / `text` / `onlyApp` / `onlyLab` / `beeps`). Exit 1 when the gate (speech share >= 90 %, tones within 10 %) fails.

      docker exec rnd-lab-1 sh -c "cd /rnd && python tools/ab/app_parity.py"
- `sensor_ab.default_runs` accepts frame-list runs (start up to 1 s); `hkm_maps.py` takes the frame times of a frame-list run (`ticks_of`, no `fps` needed) and links `sensor_cutoff.npz`.

v26.6.5 additions (truth + calibration harness, R6 / R8; plan `docs/plans/v26.6.5.md`):
- `arkit_truth.py` (R6): the truth of an ARKit walk as `/debug/lab/calib/truth/<rec>.npz` on a 6 fps grid: ARKit heading / pitch / x / z (normal tracking only), 2 s chord speed and travel bearing, `psi_w` (travel bearing - camera yaw: the walking axis relative to the camera, + = right), the floor-plane camera height (plane under the camera +- 0.5 m, >= 0.3 m below, lowest, stale-plane guard), the LiDAR floor height through the ARKit pose, hAcc-gated GPS chords (10 / 30 / 60 s) and Doppler distances, and the per-frame LiDAR record index. `LidarTruth` / `item_truth`: the depth-grid LiDAR map of a frame and an item's truth distance / bearing / lateral offset from the walking axis.

      docker compose -f tools/check.compose.yaml run --rm --no-deps check -c "python tools/ab/arkit_truth.py Chest-left-iphone-0024 Chest-right-iphone-0025 Chest-right-iphone-0026"

- `calib.py`: scores the offline ego estimates (`sensor_series`, the gyro / device heading, the cadence x step speed, the `legacy` and `fused` poses, the walk yaw, the pitch, the camera height priors) against that truth per recording; `--candidates '{"name": {dotted collision keys}}'` scores config candidates, `loro` picks one per held-out recording on the others, `--hide-arkit` (`ego.simulate.drop: ["arkit"]`) estimates without the ARKit lines, `--set noarkit` scores 0014 / 0018 / 0019 / 0021 against the GPS chords. Output `/debug/lab/calib/<label>.{json,md}`. Needs no Lab run (no grids): the walk yaw is the GPS one (the FOE needs the image).
- `r8_review.py`: every phrase / beep that changes between two config variants (the R8 offset change) classified BETTER / WORSE / SAME-QUALITY / UNKNOWN against the LiDAR distance / lateral offset of its item (direct, or by hindsight through the ARKit pose). Output `/debug/lab/calib/r8_rule_review.{json,md}`.

v26.6.11 additions (W1, frame-rate independent rules; plan `docs/plans/v26.6.11.md`):
- `fps_sweep.py`: does the output depend on the analysis frame rate? For each window (0024 0-180 s, 0027 0-180 s, 0032 0-180 s, 0028 150-228 s) it creates Lab runs at fps 2.5 / 3.3 / 5 / 10 and on the phone's own frame list (`frameTimes` cut from the walk's run, the reference), one Lab job at a time through the API (it waits for each run, never submits while another is queued / running), then scores every run from `events.json`: speech / beeps (per kind) / tones per minute (events from 2 s to the window end), the first danger warning per object (track id; paired with the reference by label + clock (+-1 h) + first warning within 4 s: paired / refOnly / testOnly, |dt| p50 / p90) and the `lab.stages.audit` tallies (Lab API). Output `/debug/lab/fps_sweep/<label>.{json,md}`. `--reuse FILE` re-scores the runs of an earlier sweep after a code change with a NEW collision re-run per run (no model stage), through the Lab API (needs the Lab restarted after engine changes) or `--inproc` (the collision job runs in this process: use a one-off `check` container so the edited engine is the one that runs; the Lab keeps reading the same /debug store); `--overrides '{"collision": {"dotted.key": value}}'`; `--score-only FILE` re-scores the existing `--cid`; `--windows`, `--fps`, `--no-audit` narrow it.

      docker exec rnd-lab-1 sh -c "cd /rnd && python tools/ab/fps_sweep.py --label baseline"
      docker compose -f tools/check.compose.yaml run --rm --no-deps -T --entrypoint python check tools/ab/fps_sweep.py --reuse /debug/lab/fps_sweep/baseline.json --inproc --label fixed --no-audit

v26.7.0 additions (P9, the match proof):
- `phone_replay.py`: replays `CausalRunner` (through `Pipeline.run`, as `collision_pass` calls it) on the phone's own stage record (`<name>.stages.jsonl` + `.bin`, read by `lab/stages/phonerecord.py`): the phone's seg and depth grids, frame list and sensor cutoffs (`timings.jsonl`), the recording's telemetry + LiDAR and the bundled `common/config/device/hkm-v26.6.11.json` (its sha256 must equal the record's `configSha256`). After each stage the declared writes are canonicalised with `parity_golden.canon` and diffed against the record, frame by frame, streaming (exact, and "within device-parity section 3 tolerance" separately; digests; `$same`). Report `<out>/<name>.<start>-<end>.phone_replay.json` + `.md`: per stage the frames with a differing write and the attributes, the first differing and first beyond-tolerance write with both values, the first appearance of every attribute, speech / beeps / tones against `live.jsonl`. Frames the phone's writer dropped (a gap in `i`, e.g. 0066 frame 118) have a timings line but no grid: they run on the nearest earlier recorded grid, are not compared, and every compared frame after the first gap is also counted in the "all" bucket only; the "clean" bucket is the frames before it. Not a Lab-store tool: set `HACKEYE_LAB_DIR` to a scratch directory so the sensors cache is not written to the Lab's. In a worktree use the absolute-path compose file:

      docker compose -f tools/check.compose.yaml run --rm --no-deps -e HACKEYE_LAB_DIR=/tmp/lab -v /tmp/out:/out --entrypoint python check tools/ab/phone_replay.py --recording Chest-left-iphone-0066 --end 60 --out /out

  Tests: `tests/test_phone_replay.py`. Known unavoidable input differences are listed in the script docstring (`--finish-lead`, `--lens first`).
