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
