# engine/tracking -- items to tracks

Per-frame items are followed across frames: track velocities (closing speed, sideways speed, bearing rate), the greedy
frame-to-frame matcher, and the coasting of movers that left the image. Imports only `engine.core.*`, numpy and its own modules.

> **v26.6.4:** every run is a phone's, so the `"mobile"` mode strings of the config are plain `true` (the frozen device config keeps the strings; they read as on) and the non-phone branches are gone; the "mobile rigs only" wording below is the history of when each rule shipped.

**Fields written** (`engine.core.types.FIELD_WRITERS`): owns `Item.track_id`, `Item.closing`, `Item.settled`, `Item.role_run`, `Item.closing_raw`, `Item.prox_run`, `Item.present_run`, `Item.coasting`, `Item.unstable`, `Item.jumped`, `Track.id`, `Track.group`, `Track.class_name`, `Track.box`, `Track.last_t`, `Track.first_t`, `Track.last_distance`, `Track.last_lateral`, `Track.history`, `Track.closing`, `Track.contact_s`, `Track.present_run`, `Track.role`, `Track.role_run`, `Track.dhist`, `Track.lane_part`, `Track.prox_run`, `Track.context_seen`, `Track.d_prev`, `Track.d_prev_t`, `Track.df_prev`, `Track.df_prev_t`, `Track.jump_t`, `Track.under_last`, `Track.under_fired`; also writes `Item.distance_m`, `Item.lateral_m`, `Item.bearing`, `Item.clock`, `Item.pan`, `Item.clipped`, `Item.speak`, `Item.shape`, `Item.clock_q`, `Item.clock_text`, `Item.map_cells`, `Item.map_world`, `Item.image_dl`, `Item.srcsel`, `Item.full_ref`.

## API

| module | name | purpose | legacy |
|---|---|---|---|
| `velocity.py` | `closing_mps` | -slope of distance over time, history rows re-projected through the current horizon; None if too few points / too short / latest point near the horizon | `collision._closing_mps` |
| `velocity.py` | `depth_closing` | -slope of the metric depth history; latest point must be "now" | `collision._depth_closing` |
| `velocity.py` | `lateral_velocity` | sideways ground velocity (m/s, + right), own turn removed; needs a heading in every sample | `collision._lateral_velocity` |
| `velocity.py` | `cross_velocity` | velocity across the line of sight from the bearing rate; only used as a veto for "standing" | `collision._cross_velocity` |
| `match.py` | `match` | greedy matching `{item index: track id}`, same group + class + lane_part; IoU or the ground gate | `collision._match` |
| `coast.py` | `Coast` | movers that disappeared keep their last world velocity for a bounded time; `observe()`, `items()`; v26.5.3: `Coast(cfg, hold)` holds a mover that left a side / the bottom edge longer (`held` `side` / `near`) | `collision._Coast` |
| `relink.py` | `relink` | v26.5.9 (mobile): `{item index: (parent track id, takeover)}` for every unmatched mover item that continues a mover track seen within `relinkS` (same class, within `relinkM` m, or the same bearing when the distance is unreliable): a lost parent is taken over (same id), a still-alive rider / vehicle parent is a fragment (the caller copies its age and "said" state) | -- |
| `hold.py` | `NearHold`, `mode_on` | v26.5.3 (mobile rigs): a static lane danger that left the bottom edge stays a `ghost` item (`held` `near`) from its world track / last place, propagated by the pose, until passed / gone; `observe()`, `advance()`, `items()` | -- |

`engine/tracking/__init__.py` re-exports `Coast` and the four velocity functions. `match` is **not** re-exported (it
would shadow the submodule `engine.tracking.match`), nor are `coast` / `velocity` (no such functions exist). Import
`match` from `engine.tracking.match`.

## Inputs / outputs

- `closing_mps(history[(t, contact_y)], horizon, camera_height_m, gh, f, min_rows, min_span_s, min_points=3)`,
  `depth_closing(history[(t, depth)], t_now, min_span_s, min_points=3)`,
  `lateral_velocity(hist[(t, lat, dist, heading)], min_span_s, min_points=3)`,
  `cross_velocity(hist[(t, lat, dist, heading, bearing)], speed, window_s)`: all return `float | None`.
- `match(tracks, items, t, trk, pan_shift=0.0, people=frozenset())` -> `{item index: track id}`.
- `Coast(cfg)`; `observe(item, t, world)`, `items(t, seen, world, tracks, step_len, blocked=None, ext=None)` -> coasting
  `Item`s. `world` is read as `engine.core.pose.PoseLike` (`x, y, theta, speed, speed_t, hold_s`).

## Config keys read

- `tracking.relink.{enabled ("mobile"), relinkS, relinkM, relinkBearingDeg, farM, aliveClasses, aliveM}` -- `relink` (passed in as `cfg`). v26.5.11: `person` is in `aliveClasses` (a person split into fragments inherits history); `aliveM` {person: 0.6 m}: another person of a crowd is no fragment, a still-alive person parent counts only within 0.6 m and never by bearing.
- `tracking.iouMatch`, `tracking.groundGateLateralM`, `tracking.groundGateDistanceFrac` (required), `tracking.panMatchMinShift`
  (optional, 0.0) -- `match` (passed in as `trk`).
- `coast.enabled`, `seconds`, `vehicleSeconds`, `histSeconds`, `minPoints`, `minSpanSeconds`, `maxSpeedMps`, `maxRangeM`,
  `rematchRadiusM` (all optional with defaults) -- `Coast`.

- **v26.5.3** (`roles.nearHold`, `roles.sideHold`, `roles.peopleBeside`; `"mobile"` = mobile rigs only): `Coast(cfg, hold)` with `hold` = `{side, near, edgeDeg, edgeFrac, nearM, minSpeedMps, maxPersonMps, maxMps, minAgeS}` (side / near seconds, None = off) and `observe(item, t, world, view=(groundVisibleFromM, leftEdgeDeg, rightEdgeDeg))`; `NearHold(cfg, mobile)`. `Item.held` (`""` | `"near"` | `"side"`). `lab/CONTRACTS.md` 7.3f.

## Invariants

- `match` builds pairs by iterating `tracks` in insertion order x items, then a stable sort by -score: ties depend on order.
- `Coast.hist` and `Coast._end` are touched from `run_collision` (`coast.hist.pop(...)`, `coast._end(...)`): keep both names.
  The attribute list (`on, seconds, vehicle_seconds, hist_s, min_points, min_span, max_speed, max_range, rematch, hist,
  last, active, episodes, side_s, near_s, edge_deg, near_m, flag`) is pinned by tests.
- `Coast.items` mutates the matched `Track` (`last_t`, `last_distance`, `last_lateral`, `present_run`) in place.
- Legacy facade: `collision._closing_mps`, `_depth_closing`, `_lateral_velocity`, `_cross_velocity`, `_match`, `_Coast` are the
  same objects.

## Changelog lines (from the `collision.py` module docstring, unchanged there)

- "A track keeps contact *rows*; closing speed re-projects them through the current smoothed horizon, so horizon wobble
  cannot fake motion. Unknown movers count as static and never "approach"."
- v26.1.11: "**Only a collision course is a danger for a measured mover** (``_on_collision_course``): where it will be when we
  get there (closing speed, sideways velocity), not where it is now; vehicles are never context (``contextSpeak``)."
- v26.1.12: "**Motion states say nothing when unsure** (``_motion_state``): ... The bearing rate across the view
  (``_cross_velocity``) is too weak to name a direction; it only vetoes "standing"."
- Function docstrings carry the rest: v26.1.11 own sideways velocity (`lateral_velocity`), v26.1.12 review 5
  (`cross_velocity`), v26.1.16 review 8 pan-shifted matching and lane parts (`match`), v26.2.2 coasting (`Coast`).

## Contract rules moved from `lab/CONTRACTS.md` (v26.3.0 Phase 7)

The rules below used to be sections of the Lab contract. Section references (`§n`) point to `lab/CONTRACTS.md`; `§7.x`, `§8.1` and `§9.x` live in the README that the index of `lab/CONTRACTS.md` names. Text is verbatim apart from file paths; legacy names (`collision._X`, `src/x.py`) are facades of the engine names.

### 7.5 Tracking

- Greedy matching within the same group **and** class. A pair matches if `iou(bbox) ≥ iouMatch` **or** the ground gate holds: `|Δlateral| ≤ groundGateLateralM` and `|Δdistance − expected| ≤ groundGateDistanceFrac × distance`, where `expected = −closing·dt` (0 if unknown). Score = IoU, plus 0.5 if the gate holds; highest first.
- **Pan-compensated person match (v26.1.16, review 8, 27.3 s).** `_match` gets the scene shift since the previous frame from the heading change (`−Δheading / hfov`, normalised x, capped ±0.25). For **people** (`classes.people`) and a shift of at least `tracking.panMatchMinShift` (0.04, a turn of ~5° per frame) the IoU is also taken against the track's box moved by that shift. At 27.2 s the head turned 9° in one frame: a person 5.7 m away jumped a full box width, lost its track three times in 0.5 s (age 0, no motion, confirmation restarting) and was announced 1.2 s late. The same hard pan makes the ego speed **unsettled** for `roles.panSettleSeconds` (1 s): a head turn throws the cadence off (2.09 against 1.2 m/s around 27 s), so the person read "standing" while crossing; now they get the plain phrase ("person at 11:45 in 8") at once. Poles, buildings and vehicles are not compensated (they are re-found by the ground gate; compensating them reshuffled the speech of reviews 3–7).
- A track survives `maxMissedSeconds` without a match. It keeps its contact **rows** (not distances) over `historySeconds`; a clipped detection clears the history.
- **Closing speed:** the (negative) slope of the distances obtained by re-projecting *all* history rows through the **current** smoothed horizon (so horizon wobble cannot fake motion). Points less than `motionMinRowsBelowHorizon` rows below the horizon are left out; it needs ≥ 3 points, ≥ `motionMinSeconds` of history and the latest point included; otherwise `None`. `closingMps` = raw closing × `k`.
- Per track: `present_run` (consecutive frames matched) and `role_run` (consecutive frames holding the same role); v26.6.11: the confirmation counts seconds (`role_s` / `prox_s` / `present_s` from `role_t0` / `prox_t0` / `present_t0`, `roles.confirmS`). A track is `settled` after `MIN_TRACK_AGE_S` (v26.1.15: always during the first `WARMUP_S` of a run; `confirmS` = 2 still applies).


### 7.4 Items — coasting movers

- **Coasting movers** (v26.2.2, `coast.*`): a mover (`group "moving"`) measured for ≥ `minPoints` frames over ≥ `minSpanSeconds` (least-squares world velocity from the dead-reckoned pose) that disappears (out of frame, occluded, a segmentation dropout) is emitted as a predicted item (`coasting: true`, `clipped`, no outline) on its last world velocity for ≤ `seconds` (`vehicleSeconds` for vehicles). It keeps its track and motion state, is judged by the normal roles (collision course, beeps, proximity) but is never spoken (`speak` false); it ends on a rematch (the same track, or a new item of its class within `rematchRadiusM` + 10 % of range of the prediction), when passed (ahead ≤ 0), beyond `maxRangeM`, when the time is up, or inside solid. `hazards.json` top level `coast: {episodes: [{track, class, t0, t1, steps0, speedMps, moving, end}]}`.

### 7.11d v26.2.12 collision rules — distance jumps

- **Distance jumps** (`distance.jump`: `enabled`, `frac` 0.4, `minM` 1.0, `nearM` 15, `maxGapS` 0.4, `resetClasses` [vehicle, rider]): a track whose measured distance changes by more than max(`minM`, `frac` x the previous distance) between consecutive frames (nearer one <= `nearM`) is a measurement glitch. Its `jump_t` makes thin items / trees `unstable` (`thinStableS`), and for the `resetClasses` its closing history, along speed and motion state are cut (no "approaching" from a history across the glitch; a vehicle with unknown motion is judged with the static lane) and its coasting history is dropped. A second check on the FINAL distance (after the map / solid snap) feeds `thinStableS` only.

## Offline tracks (`offline.py`, v26.4.6)

Pure numpy (+ scipy `linkage` / `fcluster`), non-causal, nothing here feeds a decision; no new field written. Tools (HackEye-Models `learned/tracking/`, not in this repo): `extract.sh` (Lab runs -> `~/media/hackeye-models/learned/tracking/obs-v1/<rec>.npz`, format in the docstring of `extract_obs.py`), `labels.sh` (obs + reference library -> `labels-v1/<rec>.npz` + `manifest.json`), `track_eval.py` (scores a causal run against the labels). `tools/course/` here keeps a self-contained copy of `track_eval.py` / `extract_obs.py` for the course scorer.

| name | purpose |
|---|---|
| `OfflineConfig` | `link_static_m` 1.0, `link_gap_s` 3.0, `link_mover_m` 1.5, `split_gap_s` 3.0, `min_obs` 3, `max_range_m` 30, `range_scale` 1.0, `sigma_frac` 0.12 / `sigma_min_m` 0.15, `accel_mover` 1.0, `walk_static` 0.02, `still_spread_m` 0.5, `sources` ("image",) |
| `interp_pose`, `place`, `ego_of` | reference pose at frame times (unwrapped heading); ego `(fwd, right)` <-> reference world |
| `select_observations` | obs-v1 hazard rows -> placed observations: `source` image, `trackId` >= 0, no coasting / ghost / lane-part flag, class not in worldtracks `skipClasses` / `extendedClasses` (copied lists), finite range <= `max_range_m` |
| `build_segments`, `link_statics`, `link_movers` | image track -> segment (split at gaps > `split_gap_s`); statics: same family, average-linkage <= `link_static_m` on the precision-weighted mean position of the segment; movers: greedy one-to-one chains, same family, start within `link_gap_s` after the end, constant-velocity bridge (forward from the end or backward from the start) within `link_mover_m` |
| `rts_smooth` | RTS smoother: mover constant velocity (white acceleration), static constant position (velocity 0) |
| `build_tracks_ref` | the label arrays below |

Segment static = at least half of its rows have `group == static` or `moving == False`; an object is static when most of its rows are, or (mover) when its smoothed positions spread < `still_spread_m` over >= 2 s (`objStill`, merged into `objStatic`). The measurement sigma is `max(0.12 range, 0.15)` m, isotropic. Range is the Lab's metric range as is (`range_scale` 1.0): the reference scale is not applied to it (the Lab depth and the reference are both anchored on the camera height).

### `labels-v1/<rec>.npz` (`tracks-ref-v1`)

F = analysed frames of the Lab run (same index and `t` as `obs-v1`, 6 fps), O objects, S state rows, G segments. World = the reference ground frame of `<library>/<rec>/reference/track.npz` (x first forward direction, y left, heading counter-clockwise from +x, deg, m). Ego `(fwd, right)` of a pose `(xy, a)`: world = xy + (cos a fwd + sin a right, sin a fwd - cos a right).

| key | shape / dtype | meaning |
|---|---|---|
| `format` | () U | `tracks-ref-v1` |
| `meta` | () U (JSON) | recording, runId, split, version, config, counts |
| `frameT` | (F,) f8 | frame time s (video time) |
| `refPose` | (F, 3) f8 | reference pose at each frame: x, y, heading deg (interpolated from the 2 fps keyframes) |
| `objClass`, `objFamily` | (O,) U40 | majority class / family (`label`) of the object's observations |
| `objStatic` | (O,) bool | static (group static, or standing still); `objGroupStatic` (O,) bool: group static only |
| `objT0`, `objT1` | (O,) f8 | first / last time of the object |
| `objNSeg`, `objNObs` | (O,) i4 | image segments / observations merged |
| `objSpeedMedian` | (O,) f4 | median smoothed speed m/s |
| `sObj` | (S,) i4 | object index (0..O-1, objects ordered by first time; rows grouped by object, consecutive frames) |
| `sFrame` | (S,) i4 | frame index; the object has one row for every frame from its first to its last observation (gaps are smoothed through) |
| `sX`, `sY`, `sVx`, `sVy` | (S,) f4 | smoothed position (m) and velocity (m/s) in the reference world frame (static: velocity 0) |
| `sSigma` | (S,) f4 | smoothed position std (m) |
| `sObserved` | (S,) bool | the object had an observation in that frame |
| `sFwd`, `sRight` | (S,) f4 | position in the ego frame of the reference pose at that frame |
| `sVFwd`, `sVRight` | (S,) f4 | world velocity rotated into that ego frame (the user's own motion is not removed) |
| `segTrack` | (G,) i4 | image track id (`trackId` of hazards / `wTrack` of obs) |
| `segObj` | (G,) i4 | object index of the segment |
| `segFrame0`, `segFrame1` | (G,) i4 | first / last frame of the segment (an image track id appears in several segments only when it was unseen for > 3 s) |
| `segStatic`, `segClass`, `segFamily`, `segN` | (G,) | static flag, majority class / family, observation count |

Lookup of the object of a hazard row `(frame, trackId)`: the segment with `segTrack == trackId` and `segFrame0 <= frame <= segFrame1`; none when the track was filtered out (extended / skipped class, non-image source, < 3 observations).

## Course labels (`course.py`, v26.4.7)

Pure numpy, non-causal, nothing here feeds a decision. Tools: `tools/course/course_eval.sh` (`course_eval.py`, in this repo: it scores the world-course rule, not a trained model) scores a run's collision decisions against these labels; `~/media/hackeye-models/learned/tracking/baseline-course-v1.json` holds the v26.4.6 baseline.

**Definition.** For a labelled *mover* object (not `objStatic`) and a frame at time `t0`: take the object's smoothed path (`sX`, `sY` of `labels-v1`, interpolated) and the user's real path (the reference pose `track.npz`, `xy`, interpolated) over `s` in `[0, horizon_s]`, sampled every `step_s` (0.1 s). The true closest approach is `min_s |object(t0+s) - user(t0+s)|` (centre to centre, m) and `closest_s` its `s`.

| name | meaning |
|---|---|
| `CourseConfig` | `horizon_s` 8.0 (= `roles.courseMaxSeconds`), `beep_lateral_m` 0.9 (= `roles.beepLateralM`), `step_s` 0.1, `speed_window_s` 1.0, `still_speed_mps` 0.1, `min_cover_s` None (= the whole horizon) |
| `course_along` | one object, many query times -> `CourseResult` |
| `build_course` | all state rows of a `labels-v1` file -> `cClosestM`, `cClosestS`, `cCourse`, `cValid`, `cStraightM`, `cStraightS`, `cStraightCourse`, `cStraightValid`, `cCoveredS` (S,), `isMover` (S,) |
| `episodes` | runs of True (gaps up to `max_gap` frames merge) |
| `user_velocity` | the user's world velocity: central difference of the reference over `speed_window_s` |

- **`trueCourse` (`course`)** = closest approach <= `beep_lateral_m` within the horizon, against the user's real future path.
- **`straightCourse`** = the same against the user walking straight on at the current velocity (the reference's velocity at `t0`, over 1 s; still when below 0.1 m/s). This is what the image rule and the constant-velocity world tracks assume. The object path stays the real one.
- **Validity (`valid`, `straight_valid`).** A "no course" answer is certain only when the future paths cover the horizon (`min_cover_s`): the object path for the straight variant, the object and the reference for the real one. A frame with a course is always valid. A frame that is not valid is censored: the object left the track before 8 s and the answer is unknown. It is not scored (most mover frames are censored: test 2 643 of 14 471 observed mover frames are valid at the full horizon, 5 241 at 4 s).
- The object's path ends where the offline track ends (the object was last seen); nothing is extrapolated.
- **Episode** (`course_eval.py`): a run of valid true frames of one object, gaps of 1 frame merged, at least 3 frames. Hit = a decision inside it; latency = first decision minus the episode start; `warnS` = the closest-approach time left at the first decision.
