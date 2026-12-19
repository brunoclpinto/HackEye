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
