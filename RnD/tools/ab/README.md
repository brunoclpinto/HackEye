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
