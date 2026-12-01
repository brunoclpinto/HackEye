# engine/position -- a causal fused pose filter (v26.4.4)

Pure numpy (it imports `engine.egosignals` for the GPS helpers and `engine.core`; `BOUNDARIES.toml` `[models.position]`).
Fields written: none.

## fuse.py (S1)

| name | kind | purpose |
|---|---|---|
| `run(t_frames, sensors, cadence, stationary, speed_mps, cfg=None, align_deg=None)` | function | the filter over a clip's frame times; returns per-frame arrays and `info` |

- **State** `[x, y, psi, v, b]`: east / north metres in the *start frame* (heading 0 = +y, as `PoseTracker`), heading (rad,
  + = right), forward speed (m/s), gyro yaw bias (rad/s). 5 x 5 covariance.
- **Design choice: an EKF stepped at the frame times, the gyro integrated in between.** The yaw rate is linear in the state, so
  `dtheta` (the held-sample integral of the yaw rate between two frames, bias taken off once per step) is exact for the
  heading; the position is exact to `v dt dpsi` (< 0.1 m at 6 fps). A gyro-rate EKF would run ~200 predicts per second of
  video for the same output.
- **Causal.** The yaw rate is the gyro about the *trailing* mean gravity (`yawGravityTauS`), a held sample at each gyro time,
  and the gyro-to-video offset is clamped to <= 0. (`imu.yaw_rate` smooths the gravity with a centred window, half a second of
  look-ahead; the difference to it is below the noise.) Truncating the inputs at t never changes the outputs before t.
- **Outputs** per frame: `x`, `y`, `headingDeg` (0 at the first frame), `speedMps` (0 when stationary), `sigmaXY` (m),
  `sigmaHeadingDeg`, `biasDegPerS`; `info.counts` = `{used, rejected}` per measurement, `info.gpsOriginDeg` (the GPS course of the
  start direction, once found), `info.cadenceKnown`.
- **Measurements**, each gated by its own Mahalanobis threshold and switchable (`enabled`):

| measurement | when | model |
|---|---|---|
| `speed` | not stationary, `speed_mps` known | `v = speed`, sigma = max(`relSigma` x v, `minSigma`); not heard for `holdS` -> `v` pulled to 0 (`speedHold`) |
| `zupt` | stationary | `v = 0`, tight (`zuptSigma`), applied before the predict so a stop holds the position |
| `bias` | stationary >= `minS`, rate <= `maxRateDegS` | the gyro rate over the step is the bias (`rateSigmaDegS`) |
| `walkBias` | moving straight (rate <= `maxRateDegS`); **off by default** | a small yaw rate while walking is a weak bias look (`rateSigmaDegS` 10) |
| `gps` | good fix (`minFix`, `maxDop`), at most one per `everyS` | position vs the first good fix, rotated by the GPS origin angle; sigma = max(`sigmaM` x DOP, `minSigmaM`) plus the origin angle's error x distance |
| `course` | chord of the last `courseWindowS` of good fixes, >= `courseMinTravelM` at >= `courseMinSpeedMps`, heading turned < `courseMaxTurnDeg` | the origin angle is the median of the first `courseInitN` (course - heading); then `psi = course - origin` with `courseSigmaDeg`; the lagged heading is re-based on the corrections made since (so a correction is not counted twice) |
| `align` | `align_deg` given and `enabled` (**off by default**) | the change of the online map's accumulated heading proposal as a weak heading measurement; offline only (the pass runs the filter before its map exists) |

- No sensors without a gyro / accelerometer: `run` raises `ValueError` (the pass falls back to `legacy` first).

## config.py

`default_cfg()`, `merged(cfg)`: the defaults and a one-level-deep merge. The shipped numbers are `common/config/collision.json`
`ego.position` (a test pins it equal to `default_cfg()`).

## In the collision pass (S3)

`ego.poseSource` `legacy` (default, byte-identical output) | `fused`. In `fused` the pass runs `fuse.run` once at setup
(frame times of the clip, speed input = cadence x step length held `cadenceWindowSeconds`, or the learned model of
`steps.py` with `ego.speedModel` `learned`), then per frame `headingDeg` = the fused heading and `speedMps` = the fused speed
(unknown stays unknown, stationary stays 0). The world memory, the online map and the world tracks integrate the fused
heading and speed as they do today. The ego block gains `poseX`, `poseY`, `poseSigmaM`, `poseSource`; `hazards.json`
`settings.ego` = `{poseSource, poseSourceEffective, speedModel, speedModelEffective, fuse: {counts, gpsOriginDeg}}` (only
when `poseSource` is not `legacy`). Without sensors `fused` falls back to `legacy` (`poseSourceEffective`, `fallback`).
`ego.onePoseAlign` (default true) false skips the online map's `poseAlign` (`WorldMap.align_on`).

## steps.py (S2)

The learned walking speed (`ego.speedModel` `learned`). Pure numpy, causal, about ten numbers, so the phone can run it.

| name | kind | purpose |
|---|---|---|
| `WINDOW_S` | constant (2.0) | the causal feature window (s) |
| `window_features` | function | per frame: cadence, bob RMS along gravity, sway RMS, accel-norm std, gyro RMS, user height, mount head (0/1), from the IMU only |
| `ridge_fit` / `ridge_predict` | functions | standardised ridge regression (mean / scale stored) |
| `make_model` / `load_model` | functions | the steps model document (`Steps-*.json`) (features, mean, scale, coef, intercept, `stepRangeM`, training list, LORO score) |
| `predict_step` | function | step length (m), clamped to `stepRangeM` |
| `walking_speed` | function | cadence x step; 0 when stationary; nan when the cadence is unknown |
| `fill_speed` | function | holds the last known speed for 5 s |
| `loro_splits` / `segment_speed_ratios` | functions | leave-one-recording-out splits and the 10 s speed-ratio score |

**Model file:** `Steps-HackEye26.4.4.json` in HackEye-Models `models/` (read from `HACKEYE_STEPS_MODEL`, default `/hackeye-models/Steps-HackEye26.4.4.json`; missing = `rule`), fitted by `learned/position/train_steps.py` on the stage 0 reference speed of 14 library recordings. Excluded from training: Chest-center-0004, Head-center-0002 and the 1080p recordings (v26.4.0 issues). The target is the step length (reference speed / cadence).

**Tools** (HackEye-Models `learned/position/`): `build_steps_dataset.py` (the dataset), `train_steps.py` (LORO + fit), `pose_eval.py` (sensor-only pose of the variants against every library reference). All run in the Lab container.

**Invariant:** the user-height weight is 0 today, because every recording uses the 1.78 m default. It becomes meaningful once recordings from other users come in.
