# engine/egosignals -- IMU, heading and cadence signals of the wearer

Signals about the wearer's own motion. Imports only the stdlib and numpy; no other model.

**Fields written:** none (`Item` / `Track` fields, `engine.core.types.FIELD_WRITERS`).

## cadence.py (v26.3.0 p2-01, moved from `collision.py`)

| name | kind | purpose | legacy |
|---|---|---|---|
| `spectrum` | function | power spectrum of a detrended, Hann-windowed window, zero-padded `pad` times | `collision._spectrum` |
| `refine` | function | parabolic interpolation around bin k; rejected when it moves > 1 bin or leaves `[lo, hi]` | `collision._refine` |
| `peak` | function | `(bin, ratio)` of the strongest peak in `[lo, hi]`; ratio = peak amplitude over RMS of the rest | `collision._peak` |
| `CORROBORATED_RATIO_FRAC` | constant (0.7) | a weaker dy peak is accepted when dx peaks at the same rhythm | `collision.CORROBORATED_RATIO_FRAC` |
| `window_cadence` | function | step cadence of one uniform window, stride aware (second harmonic), nan without a clear peak | `collision._window_cadence` |
| `estimate_cadence` | function | per-sample step cadence (Hz, nan unknown) from the vertical camera bob; causal, held one window | `collision.estimate_cadence` |
| `hold_last` | function | forward-fill nan for up to `hold_s` after the last valid value | `collision._hold_last` |
| `estimate_stationary` | function | per-sample "standing still" flag from the residual image flow, with enter/leave hysteresis | `collision.estimate_stationary` |

Legacy names are re-exports of the same objects. The package `__init__` re-exports all of them.

### Inputs / outputs
- `estimate_cadence(t, dy, window_s, band_hz, min_peak_ratio, dx=None, min_step_hz=1.4, harmonic_ratio=0.25)`:
  time (s) and vertical bob series (optional horizontal sway `dx`) -> float array, nan while unknown.
- `estimate_stationary(t, resid, cfg)`: time and residual flow (px) -> bool array.

### Config keys read
Passed in by the caller (`ego.*` of `collision.json`): `cadenceWindowSeconds`, `cadenceBandHz`, `cadenceMinPeakRatio`
become the `window_s`, `band_hz`, `min_peak_ratio` arguments. `estimate_stationary` reads its `cfg` dict
(`ego.stationary`): `medianSeconds` (1.0), `enterPx` (0.8), `leavePx` (1.0), `enterSeconds` (1.5), `leaveSeconds` (1.0).

### Invariants
- Numerics are bit-identical to the pre-move code (FFT, polyfit); do not reorder operations.
- Causal: the estimate at time t uses only samples in (t - window_s, t]; needs 60 percent of the window.
- A false "stationary" silences warnings, so unknown flow never enters it and counts as walking evidence when leaving.

### Changelog (from the `collision.py` docstring)
- Ego motion: cadence is the step rate seen in the vertical camera bob (spectral peak in 0.8-3.5 Hz). A chest camera
  bobs asymmetrically, so the dominant peak is often the *stride* (~1 Hz) and the step rate is its second harmonic;
  `estimate_cadence` is stride aware (see `window_cadence`).
- Stationary user (`estimate_stationary`, from the residual image flow of `egoflow.py`): the ego speed is 0 and nothing
  static is announced; only a mover on a collision course is.
- v26.1.11 (review 4: one -16.3 Hz cadence at 336 s): the cadence refine cannot leave its band.

## imu.py (v26.3.0 p2-02, moved from `sensors.py` 262-511)

| name | kind | purpose | legacy |
|---|---|---|---|
| `smooth` | function | centred moving average over `win_s` seconds of an irregularly stamped (N, C) signal | `sensors._smooth` |
| `default_imu_cfg` | function | defaults of `ego.imu` (axis conventions, signs, time constants, bias, `timeOffsetS`) | `sensors.default_imu_cfg` |
| `gravity_unit` | function | low-passed accelerometer = gravity direction, unit length, per accel sample | `sensors.gravity_unit` |
| `yaw_rate` | function | `(gyro times, yaw rate rad/s about gravity; + = right)` | `sensors.yaw_rate` |
| `spans` | function | `(start, end)` spans of a flag lasting >= `min_s` | `sensors._spans` |
| `estimate_bias` | function | `(gyro bias rad/s, source)`: stationary-span median or the lowest-|rate| fraction | `sensors.estimate_bias` |
| `heading_series` | function | heading degrees at given times (0 at the first; + = right) and `{biasDegPerS, biasSource}` | `sensors.heading_series` |
| `gravity_angles` | function | `(accel times, pitch deg, roll deg)` from the gravity direction | `sensors.gravity_angles` |
| `vertical_signals` | function | uniform-rate bob (along gravity) and sway, inputs of the cadence estimator | `sensors.vertical_signals` |
| `motion_energy` | function | accel std + 2 x gyro std over a window (quiet when the camera is still) | `sensors.motion_energy` |
| `gps_good` | function | mask of GPS samples with fix >= `min_fix` and DOP <= `max_dop` | `sensors.gps_good` |
| `gps_xy` | function | local east / north metres of every GPS sample | `sensors.gps_xy` |
| `crop` | function | the sensors restricted to `[t0, t1]`, each stream by its own `*_t` | `sensors.crop` |
| `wrap_deg` | function | wrap degrees to [-180, 180) | `sensors._wrap` |
| `gps_course_offset` | function | slow causal GPS correction of a heading series: `(offset deg per time, info)` | `sensors.gps_course_offset` |
| `gps_step_length` | function | user's step length from GPS speed / cadence, or None | `sensors.gps_step_length` |

Legacy names are re-exports of the same objects. The package `__init__` re-exports all of them (public names).

### Inputs / outputs
Sensor dict `s` as returned by `sensors.extract` (`gyro`, `gyro_t`, `accl`, `accl_t`, `gps`, `gps_t`, `gps_fix`,
`gps_dop`, ...). Functions return numpy arrays or small dicts; all are pure and causal where stated.

### Config keys read
- `ego.imu`: `yawSign`, `gravityTauS`, `yawGravityTauS`, `accelUpAxis`, `accelRightAxis`, `accelForwardAxis`,
  `pitchSign`, `rollSign`, `biasMinStationaryS`, `biasLowFraction`, `timeOffsetS`.
- `ego.gps`: `minFix`, `maxDop`, `courseWindowS`, `courseMinTravelM`, `courseMinSpeedMps`, `courseMaxTurnDeg`,
  `courseRejectDeg`, `courseTauS`, `courseInitN`.
- `ego.stepLength`: `minFix`, `maxDop`, `minCadenceHz`, `minSpeedMps`, `minS`, `rangeM`.

### Invariants
- Code moved verbatim; numerics bit-identical to the pre-move `sensors.py` (now deleted).
- `gps_course_offset` is causal (holds the last update); `gps_step_length` is pinned by `test_collision_v26212`.

## arpose.py (v26.6.7)

| name | kind | purpose | legacy |
|---|---|---|---|
| `ARPoseTrack` | class | line-by-line port of the app's `ARPose.swift`: `add(t, M, normal)` (yaw unwrapped, segments on non-normal tracking, first-segment origin), `heading` / `speed` (2 s chord, >= 1 s span, 0.5 s max gap) / `position` at `t`; `feed` adds the recording's `arpose` arrays up to a cutoff (the phone adds each pose as its frame arrives) | `Apple/.../egosignals/ARPose.swift` |
| `yaw_deg` | function | `atan2(-M[0,2], M[2,2])` of a row-major (4, 4) camera-to-world pose = Swift `atan2(-T[8], T[10])` of the 16 column-major floats; `M[0,3]`, `M[2,3]` = Swift `T[12]`, `T[14]` | `ARPoseTrack.yawDeg` |

Used by `engine.pipeline.stages` (`_arkit_pose`, `_arkit_heading`, the `egostate` speed branch, `memory`) under `ego.poseSource` "arkit" / "auto". `imu.crop` and `live.crop_sensors` keep `arpose*` (and `planes`).

## anchored.py, grid.py (v26.7.0 P1: the run-anchored ego series of the live path)

`CausalRunner` hands the stages the series the app's `EgoIncremental` (HKA26.4 26.4.4) gives: at every frame the values of the whole-run batch (`ego_series` + `walking_frame`, `gps_step=False`) over the motion samples and sensors so far, bit for bit, with the cadence step `dt` fixed at the first update, cut to the last `ego.setupWindowS` (30 s) of motion rows. No heading stitching. `AnchoredEgo.create` returns None where the app's engine is unsupported (non-corrected gyro bias, device / GPS heading, a walking frame other than FOE / ARKit, IMU streams on different axes, samples out of order, a rounding tie of the cadence window / stride / stationary median, no FOE track): the runner then keeps the 30 s rebuild with stitching.

- **Fast path:** a whole-recording batch with the fixed `dt` is computed once. Per frame only the tail is recomputed (the last `H` = `activityWindowS / 2` + the time offsets + 0.5 s FOE lookahead + 2 s slack, about 3.1 s of rows), with the batch's own functions on a short crop of the IMU. The crop starts on the whole run's lattices (`Grid`: the points of `np.arange`, independent of `stop`) and is seeded with the whole batch's running sums (`imu.IMUSeed`: `smooth` sums, the heading sum, `h[0]`), the stationary machine's state (`estimate_stationary(seed=, start=)`), the `hold_last` state and the FOE estimates before the tail. Cost about 2.5 ms per frame, flat in the run length (the 30 s rebuild: 22 ms).
- **Defaults unchanged:** every new parameter of `imu.py` / `cadence.py` / `series.py` / `foe.py` defaults to the old behaviour; `sensor_series(cad_dt=, tail=, trace=)`, `estimate_cadence_raw`, `foe_bearing` / `foe_gate` / `foe_estimates` / `foe_hold` are splits and additions.
- **Reference:** `AnchoredEgo.prefix_rows` is the definition by brute force (also the first seconds of a run, where a tail has no lattice start yet); `tests/test_anchored_ego.py` compares the fast path with the stage functions' own batch bit for bit at every frame (golden clips, a 776 s tiled run with standing spans, the real walk 0066 via `tests/anchored_walk_check.py`).

## npzcache.py (v26.6.2; `save` / `load` were part of `gpmf.py`)

| name | kind | purpose |
|---|---|---|
| `save` / `load` | function | npz cache of a sensor dict (`Lab/sensors/<recId>.npz`; atomic write; `load` gives None when missing or unreadable) |

`lab.store.recordings.sensors_for` is the only caller. The package `__init__` re-exports both.

**v26.6.2: `gpmf.py` (GoPro GPMF parser, HiLights, chapter concat) and the `src/sensors.py` facade are deleted.** GoPro recordings are no longer supported; every sensor dict comes from `iphone.extract` / `mobile.extract`.

## series.py (v26.3.0 p2-04, moved from `collision.py`)

| name | kind | purpose | legacy |
|---|---|---|---|
| `flow_pan` | function | v26.6.4 (was `motion_series`): `(t, cumulative image pan deg)` of the motion track (`dx` only: the track matching's pan shift and the sensor series' time base), or None; the image cadence / stationary / heading of the flow-only pass are gone | `collision._flow_pan` |
| `IMU_STATIONARY_DEFAULT` | constant | defaults of `ego.imu.stationary` (median 0.3 s, enter 0.5 px, leave 0.8 px, 1.5 s / 1.0 s) | `collision.IMU_STATIONARY_DEFAULT` |
| `nearest` | function | index of the sorted `tu` sample at or just before each `t` (clipped) | `collision._nearest` |
| `sensor_series` | function | device-sensor series on the motion time base: `mt`, `s`, `cad`, `stat_imu`, `pitch`, `roll`; None without usable sensors | `collision._sensor_series` |
| `gps_at` | function | GPS state `{lat, lon, speedMps, dop, fix, good}` at a time, or None | `collision._gps_at` |
| `NoImuError` | exception | v26.6.4: the sensors give no ego series (no gyro / accl, or too few samples); `pipeline.stages.ego_series` raises it, the Lab answers 422 before a run starts | `engine.egosignals.NoImuError` |
| `sensor_heading` | function | fills `sser` in place with `heading_imu`, `info`, `heading_gps` (bias from the stationary spans) | `collision._sensor_heading` |

Legacy names are re-exports of the same objects. These
functions call `cadence` and `imu` through `engine.egosignals.*`.

### Config keys read
`ego`: `cadenceWindowSeconds`, `cadenceBandHz`, `cadenceMinPeakRatio`, `minStepHz`, `harmonicMinRatio`, `stationary`,
`gravityTauS`; plus the sensor sections `imu` (`activityWindowS`, `cadenceRateHz`, `stationary`), `gps` (`enabled`,
`minFix`, `maxDop`).

### Invariants
- `sensor_heading` mutates its `sser` argument in place (keep it).
- Code moved verbatim; numerics bit-identical.


v26.5.7 (always since v26.6.4): `sensor_series` takes `pitch` / `roll` from the phone's gravity vector (`imu.gravity_angles_device`, `ego.imu.mobilePitchSource` "grav"; "accl" = the low-passed accelerometer) at `mt + ego.imu.mobileTimeOffsetS` (-0.025 s) by linear interpolation; `"accl"` with offset 0 is exactly the sample before the frame (v26.5.6). `imu.crop` keeps `grav` / `grav_t`.

## iphone.py, lidar.py (v26.5.0), android.py, mobile.py (v26.5.5)

Phone recordings (spec `common/docs/iphone-recording.md` v1 + section 9 v2, `common/docs/android-recording.md`) as one sensors dict
(`gyro` `accl` `gps` ...) that `imu` / `series` / `cadence` read.

| name | kind | purpose |
|---|---|---|
| `iphone.extract` / `read_telemetry` / `lens_from` / `map_axes` | functions | iOS telemetry (CoreMotion `imu` lines), v26.5.0; **unchanged in v26.5.5**; v26.5.22 (HKA26.2 L2): `read_telemetry` also returns the raw `arpose` / `planes` lines and `extract` adds `arpose_t`, `arpose` ((N, 4, 4) row-major camera-to-world), `arpose_tracking` (index into `iphone.ARPOSE_TRACKING`) and `planes` **only when the file has ARKit lines** (other output unchanged; `common/docs/device-parity.md` section 5) |
| `lidar.open` -> `LidarReader` | function / class | the `HELIDAR1` depth container (iOS LiDAR `.lidar.bin`, Android `.depth.bin`; header `sensor` = `lidar` / `tof` / `arcore`) |
| `android.extract` / `read_telemetry` | functions | Android telemetry: per-sensor `accl` / `gyro` / `grav` / `rotvec` lines, camera-clock `sync`, `K`, fused `gps` |
| `android.orientation_of`, `map_axes`, `enu_to_nwu`, `quat_mul` | functions | display rotation -> axis map key; ROTATION_VECTOR (ENU) -> the CoreMotion x-north / y-west / z-up frame |
| `android.clock_offset`, `first_frame_cam_t` | functions | camera clock -> host clock offset from the `sync` pairs; camera-clock time of video frame 0 |
| `android.depth16_to_metres`, `arcore_confidence` | functions | reference decode of Camera2 `DEPTH16` / ARCore confidence into metres + 0/1/2 |
| `mobile.platform_of`, `read_header`, `extract`, `depth_sensor`, `first_frame_t`, `open_depth` | functions | the platform facade: `extract` dispatches on the header's `platform` (absent = iOS) |

### Android axis map (v26.5.5)
SensorEvent frame = the natural-orientation device frame (x right, y up, z out of the screen), not rotated with the screen: CoreMotion's
portrait frame, so `iphone.AXIS_MAP` is reused, keyed by `video.displayRotation` (else `video.orientation`):
`0` portrait (y, x, z); `90` landscapeLeft (x, -y, z); `180` portraitUpsideDown (-y, -x, z); `270` landscapeRight (-x, y, z), as (up, right, back).
Accelerometer / gravity read +g up at rest (the reaction convention): no sign flip (iOS flips CoreMotion's gravity-down). Gyro rad/s,
right-hand rule: a right turn gives gyro . up < 0 -> positive `yaw_rate`.

### Android outputs / invariants
- Same keys as the iPhone dict, `source` "android", `imu {"host": True, "camera": "host"}`, extra `clock` {cameraSource, offsetS, syncPairs, synced}.
- Sensor / gps times are host time, frame times camera time; with `camera.timestampSource` "unknown" the median of `sync` host - cam
  shifts the camera clock; no `sync` -> offset 0, `clock.synced` False.
- `gyro_bias_corrected`: True for `TYPE_GYROSCOPE`, True for the uncalibrated type when every line has `bias` (subtracted), else False.
- `q` / `heading` only from `TYPE_ROTATION_VECTOR` (absolute, ENU rotated to x north / y west); a GAME_ROTATION_VECTOR becomes `game_q` /
  `game_q_t` and never feeds the walking frame.
- None without accelerometer + gyro; tolerant of a missing `end`, unknown line types and a truncated last line.
- The iPhone path is untouched: `mobile.extract` of an iOS file returns exactly `iphone.extract`.

## Contract rules moved from `lab/CONTRACTS.md` (v26.3.0 Phase 7)

The rules below used to be sections of the Lab contract. Section references (`§n`) point to `lab/CONTRACTS.md`; `§7.x`, `§8.1` and `§9.x` live in the README that the index of `lab/CONTRACTS.md` names. Text is verbatim apart from file paths; legacy names (`collision._X`, `src/x.py`) are facades of the engine names.

### 7.6 Ego motion — cadence, stationary user, heading

- **Cadence** (step rate, Hz), from the vertical bob `dy` of `motion` (nearest motion sample to `t`): causal power-spectrum peak in `cadenceBandHz` over `cadenceWindowSeconds` (needs 60 % of a window), accepted at `cadenceMinPeakRatio` (a weaker peak is accepted when the horizontal sway `dx` peaks at the same rhythm). **Stride-aware:** a chest camera bobs asymmetrically, so a dominant peak `f0` is often the stride; the step rate is the peak near `2·f0` if `f0 < minStepHz`, or that peak has ≥ `harmonicMinRatio` of the power, or `dx` peaks within 0.15 Hz of `f0`; otherwise `f0`. A value is held for one window when a later window has no clear peak.
- **Cadence refine** (v26.1.11): the parabolic refine of the peak bin is rejected (the bin centre is kept) when it moves by more than one bin or leaves the search band (the peak search is band-limited, so a bigger neighbour outside it made one reading −16.3 Hz at 336 s of review 4).
- **Stationary user** (v26.1.11, `estimate_stationary`, config `ego.stationary`): from `motion.resid` (§5): `m` = causal median of the residual flow over `medianSeconds`, valid with half of the window's samples known. **Entered** after `m < enterPx` (0.8 px) for `enterSeconds` (1.5 s); **left** after `m ≥ leavePx` (1.0 px) for `leaveSeconds` (1 s); an unknown `m` never enters and counts as walking when leaving (a false "stationary" silences warnings, a false "walking" only says too much). On 4929: the 1 s median is 0.07–0.58 px standing (308–346 s) and ≥ 1.34 px at every moment of 0–296 s and 360–470 s, so the thresholds sit in the middle of a 2.3× gap. A turn in place is not recognised (the picture rotates). Without `resid` (old runs, fixtures 1–3) the user is never stationary. Reported as `ego.stationary`. **While stationary** the walking cadence is ignored (a standing chest camera bobs at 1–2 Hz: review 4 read 1.3–2.2 Hz and 1.1 m/s), the ego speed is 0, nothing static is announced (every item except a measured mover on a collision course gets role `none`: no context, feature, thin notice, danger, final or beep) and the world memory does not advance.
- **Heading:** the gyro heading (`ego.headingSource`, §7.17), the cadence and the stationary flag from the accelerometer / gyro (§7.17). v26.6.4: the image-flow heading / cadence / stationary of a recording without sensors are gone (`NoImuError`); the cumulative image pan `-dx × hfovDeg` (`flow_pan`, + = turned right) is kept only for the track matching.

### 7.17 Device sensors  (v26.2.11)

The phone's CoreMotion / GPS telemetry is the device sensor (not a camera prior; since v26.6.2 the only one: the GoPro GPMF reader was deleted). `iphone.extract(telemetry)` (Android: `mobile.extract`) returns `gyro` (rad/s), `accl` (m/s2; up, right, back, reaction convention), `gps` (lat, lon, alt, 2D speed, 3D speed) with `gps_fix` (0/2/3), `gps_dop` (DOP, 9999 = none), `gps_utc`, plus the phone's `grav`, attitude `q` / `heading` and `lens` K, each with `*_t` (s). `recordings.sensors_for(recId)` caches `sensors/<recId>.npz` (+ the telemetry file size / mtime and the extractor's mtime; an empty marker for a recording without telemetry). `collision_pass` hands the sensors to `run_collision(sensors=...)`; **without them (no telemetry) the run is refused** (v26.6.4: `NoImuError`; the Lab answers 422; the `ego.sensors` switch and the flow-only pass are deleted).
- **Heading** (`ego.headingSource` `auto` = imu, `imu`, `gyro`, `device`; `flow` deleted in v26.6.4): yaw rate = `yawSign` (-1: + = right turn, the sign of the image pan) x (gyro . g), g = the accelerometer low-passed over `yawGravityTauS` (1 s) and normalised, integrated; bias = median yaw rate over the stationary spans >= `biasMinStationaryS` (the pass's own stationary series, interpolated between spans) else the median of the clip's lowest-|rate| `biasLowFraction` (20 %). Computed on the pass's range only. 0 at the first motion sample, as the flow heading. It feeds `ego.headingDeg` (so `_WorldMemory`, the online map, `worldmap.build`, the turn detector `pathChange`, the lateral history); the pan-compensated track match (`pan_shift`) keeps the flow heading (it is an image shift). `settings.headingSource` in hazards says `flow`, `imu` or `imu+gps`.
- **Walking frame from the focus of expansion (v26.5.3):** `foe.walking_yaw_foe(t, foe, lens, heading, stationary, cfg)` (`ego.foe`): the Lens bearing of `motion["foe"]` (a fraction of the width per motion frame, from `engine.core.foe`) on frames where the gyro heading turns < `maxYawRateDegS` (6) per second and the user is not standing; causal median over `windowS` (20 s, >= `minObs` 30), clamped to +-`clampDeg` (25), re-evaluated every `stepS`, held `holdS` (10 s). `series.motion_series(..., lens=)` (v26.5.3): with a K lens (mobile rigs) the flow heading step is `-atan(dx w / fx)` instead of `-dx hfov`. `tools/foe_check.py` adds `foe` to a stored run and reports the accept test. **v26.5.4:** `foe.detect_shifts(t, psi, min_step_deg, min_segment_s)` (the harness-shift detector: binary segmentation on 1 s samples) and `foe.segment_stats`; `walking_yaw_foe`'s `info` gains `shiftsS`, `segments`, `segmentIqrDeg` (the IQR per stable segment is the accept test); `ego.foe.shiftMinDeg` 3, `shiftMinSegmentS` 60. `lab/CONTRACTS.md` 7.3g.
- **Device heading and walking frame (v26.5.1):** `ego.headingSource` `device` = the phone's fused attitude (`imu.attitude_heading`, `device_heading_series`; CoreMotion `q`, fallback `headingDeg`); `auto` follows `ego.autoHeading` (`imu` until the A/B favours the attitude). `imu.walking_yaw` = psi_w, the walking axis against the camera axis from the GPS chord course and the ABSOLUTE attitude heading (`ego.walkYaw`); `series.is_mobile(sensors)` = the host-IMU marker; `crop` keeps `heading` / `heading_t` / `q`. Details, sign test and outputs: `lab/CONTRACTS.md` 7.3d.
- **GPS** (`ego.gps`: `enabled`, `maxDop` 2.5, `minFix` 3): per frame `ego.gps` = {lat, lon, speedMps, dop, fix, good} (nearest sample, null beyond 1.5 s); no decision reads a sample that is not `good`. **Course correction** (`gps.course`): the chord over the last `courseWindowS` (8 s) of good fixes, when >= `courseMinTravelM` (6) at >= `courseMinSpeedMps` (0.6) and the heading turned < `courseMaxTurnDeg` (25), gives a residual course - heading; an exponential average of it (`courseTauS` 30 s, residuals > `courseRejectDeg` from it ignored; first value = the median of `courseInitN` residuals; causal, held between updates) is applied as its CHANGE since the first value (the heading stays "0 = the initial direction"): removes the gyro's residual trend. **Speed scale** (`gps.speedScale`, default off): the step length is pulled toward GPS speed / (cadence x prior step) (median over `speedWindowS`, needs `speedMinS` 20 s of good moving frames, time constant `speedTauS`, clipped [0.5, 1.6]); `stepLengthM` of the frame shows it, `settings.priorStepLengthM` stays the prior.
- **Cadence / stationary** (always the IMU since v26.6.4; the `ego.cadenceSource` / `ego.stationarySource` keys and their `image` / `both` / `either` values are deleted): the same estimator (`estimate_cadence`) on the acceleration along gravity at 60 Hz, the sideways acceleration as the sway cross-check; stationary = `estimate_stationary` on a 1 s accel-std + 2 x gyro-std activity (`ego.imu.stationary`: enter 0.5 / leave 0.8, 1.5 s / 1 s). Without a motion track the analysed frame times are the time base.
- **Gravity** (`ego.gravityTauS` 0.5 s low-pass of the accelerometer): `ego.pitchDeg` (+ = looking up; `imu.pitchSign` -1: accel channel 2 reads + when the lens looks down) and `ego.rollDeg` (+ = right side down); the mount offset is in the values. `horizon.source` `image` (default) | `gravity` | `fused`: the horizon row = (image horizon - gravity horizon) averaged over `levelTauS` (30 s) + `f_eq` rows per radian x pitch; `gravity` uses it, `fused` pulls the image horizon toward it by `gravityWeight`; the image estimate keeps its own state (no feedback); the frame then carries `ego.horizonImageY`. `ego.rollCorrect` (default false): the frame's `ego.rollCorrectDeg` = the roll, and `groundfuse.Geometry.roll` undoes it in `ray_dir` / `ground_pixel` (the world map's ground surfaces, depth surfaces, object bases).
- Hazards `settings`: `headingSource`, `cadenceSource` / `stationarySource` (fixed labels `"imu"` since v26.6.4: the keys stay for the parity corpus), `horizonSource` (v26.5.7: `absolute` on a phone), `groundGeometry` (`tilt`, phone only), `gyroBiasDegPerS`, `gyroBiasSource` (`stationary` | `lowest`), `gpsUpdates`, `onePose`.

## v26.6.4: the flow-only pass is deleted
`series.flow_heading_filter` (`calibration.noImu.*`), the image cadence / stationary estimates, `ego.sensors`, `ego.simulate.drop` `imu` and `s.no_imu` are gone: a phone always has an IMU, a recording without one is refused (`NoImuError`). The `ego.imu` axis keys (`yawSign`, `accel{Up,Right,Forward}Axis`, `pitchSign`, `rollSign`) stay: they are the canonical channel order that `iphone.map_axes` (and `android`) map CoreMotion / Android onto (c0 up, c1 right, c2 back-forward, reaction convention).
