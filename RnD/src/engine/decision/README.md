# engine/decision -- the learned beep / speak decision (v26.4.8)

Rows and labels for the decision head. This section is the **row format** (W1, `learned/decision/extract_rows.py` of HackEye-Models); the model, the
pass and the Lab route are W2's and are described below it once they exist.

## Row format: `rows-v1`

Written to `~/media/hackeye/decision/rows-v1/` (in the one-off containers `/decision/rows-v1`):

```
manifest.json            features, targets, string columns, per-recording and per-split counts, review folds and match kinds
lab/<recording>.npz      one row per (frame, item) of the recording's Lab run (collision c1, rule, 736p, 6 fps)
reviews.npz              the labelled rows of the reviewed fixtures (all 11 folds), replayed under rule
```

Both kinds have the **same columns**. A target that does not apply to a row is **-1**. Every npz carries `meta` (a JSON string:
`rowsVersion`, `features`, and for lab files the run id, split, collision version, row counts).

### Columns (N rows)

| column | dtype | meaning |
|---|---|---|
| `X` | float32 (N, 36) | the features, in the order of `manifest.features` / `extract_rows.FEATURES`; **NaN = unknown** |
| `frame` | int32 | frame index of the collision doc (lab: the same index as `obs`/`labels` use) |
| `t` | float64 | frame time in video seconds |
| `track` | int32 | image track id (-1 none) |
| `fold` | U64 | lab: the recording name; reviews: the fixture name (`4929_review1`, `chest0004_review7` ...) |
| `split` | U64 | lab: `train` / `val` / `test` / `excluded` (`extract_obs.split_of`); reviews: `review` |
| `className`, `label`, `group`, `source` | U64 | the hazard's class (`person`, `vehicle`, `pole` ...), spoken label, group (`static` / `moving` / `feature`), distance source (`image` / `map` / `track` / `""`) |
| `role`, `urgency` | U64 | the rules' role (`danger` / `context` / `feature` / `none`) and urgency |
| `yCollision` | int8 | rule target: the beep (`collision`) |
| `yDanger` | int8 | rule target: `role == "danger"` |
| `ySpeak` | int8 | rule target: `Item.speak`, **derived** (see below) |
| `ySpoken` | int8 | the item's track had a speech event inside this frame's interval `[t, t_next)` (-1 when the run has no `events.json`) |
| `cCourse` | int8 | course label: the item's object really comes within 0.9 m of the user's real path within 8 s (`engine.tracking.course`) |
| `cStraight` | int8 | same against the user walking straight on at the current speed |
| `rBeep`, `rSpeak` | int8 | review labels: +1 positive, 0 negative, -1 no review (reviews only) |
| `rMatch`, `rVerdict`, `rText` | U64 | review rows: how the item was found (`event` / `track` / `class`), the verdict (`correct` / `remove` / `incorrect` / `added`), the annotation's text (60 chars) |

`cCourse` / `cStraight` are **-1** where the item maps to no label object (labels-v2), the object is static, or the answer is
censored (its 8 s future is not covered and no course was found). Static items and every review row are -1.

### Features (`X` columns)

All from the frame's hazard dict unless noted. `ageFrames` and the world fields are the only ones that look at other frames.

| feature | meaning |
|---|---|
| `distanceM`, `steps`, `lateralM`, `absLateralM`, `bearingDeg` | position (`stepsTo`; `lateralM` + = right) |
| `closingMps`, `latVelMps`, `crossMps` | motion (NaN = not measured) |
| `areaFrac`, `bboxW`, `bboxH`, `contactY`, `clipped` | size and place in the image (`clipped`: the bbox touches the bottom edge) |
| `depthM` | depth under the item (NaN: no depth map) |
| `isStatic`, `isMoving`, `isFeature` | the group, one-hot |
| `movingState` | -1 unknown, 0 not moving, 1 moving (`moving`) |
| `sourceMap`, `coasting`, `ghost`, `lanePart`, `nearPass` | flags (1 / 0) |
| `icTtcS`, `icLateralM` | the **image course** (`roles.image_course`): `distance / closing` and `lateral + sideways velocity * that time`; NaN when closing < 0.2 m/s |
| `wHave` | the item's image track belongs to a world track in the **previous frame** (1 / 0) |
| `wTrusted` | ... and that world track is trusted |
| `wCourseOk` | ... and `pipeline.glue.world_courses` would use it (trusted, `cpaM` and `cpaS` present): what `roles.courseSource world` reads |
| `wTtcS`, `wCpaM` | its time to the meeting (`ttcS`, else `cpaS`) and signed lateral miss distance (`cpaM`, negative on the left) |
| `wOnCourse` | its `onCourse` (1 / 0) |
| `wSigmaM`, `wSpeedMps` | its position uncertainty and speed |
| `egoSpeedMps`, `egoStationary` | the user's speed and standing flag of the frame |
| `ageFrames` | frames the image track appeared in before this one |

World fields are NaN (`wHave` 0) in frame 0 and for items without a world track. The previous frame is the previous *analysed* frame
(0.17 s at 6 fps), the same one-frame lag as `courseSource world`.

### Derived `ySpeak`

`Item.speak` is not in `hazards.json`. Its only False case in `roles.assign_role` is the **silent danger**: a person / animal closer
than `peopleSpeakMinSteps` (4.5) on a collision course that does not pass by its own motion. `ySpeak` is 0 for exactly that
(`role == danger`, `collision`, class in person / animal, `steps < 4.5`, no `nearPass`), else 1. A **rider** is taken as speaking
(its fast-warning branch has no silent form and the two cannot be told apart from the output). `ySpeak` is therefore "may be
announced"; whether and when it is said is the speech policy's. `ySpoken` is the real event.

### Review rows

The reviewed fixtures (`tests/fixtures/*.json` with annotations) are replayed under `rule` (`tools/collision_score.replay_window`), the
verdicts of `collision_score.verdict_events` (correct ticks, including the implicit ones before `implicitCorrectBefore`, and
remove / incorrect) plus the `added` events become item labels. Only the matched (frame, item) rows are written.

- Decision type: a `speech` event labels `rSpeak`, a `beeps` event labels `rBeep`. correct / added -> 1, remove / incorrect -> 0.
- Finding the item (the reviewed events come from older runs, so track ids may differ):
  1. `event`: a replayed event of the same type within 0.7 s with the same words (exact text, else the text without numbers); its
     `trackId` in the frame nearest to that event;
  2. `track`: the annotation's own `trackId` among the items of the nearest frame (+- 0.5 s);
  3. `class` (positives only, incl. `added`): the item whose label / class is named in the text, nearest in steps to the number after
     "in" / "at". An unmatched negative is dropped (the rule does not say it, nothing to unlearn).
- A row hit by both a speech and a beeps annotation carries both labels; two opposite labels of the same slot: the later one wins
  (counted as `conflicts` in the manifest).
- Fold id = the fixture name; every row of a fixture has the same `fold`, so leave-one-review-out holds out one fixture.
  Windows of the same fixture stay together.

### Usage

```
learned/decision/extract_rows.sh prep      # obs-v2 + labels-v2 from the S0 runs (decision/runs.tsv)
learned/decision/extract_rows.sh lab       # rows-v1/lab/<rec>.npz
learned/decision/extract_rows.sh reviews   # rows-v1/reviews.npz
```

Row extraction reads `hazards.json` / `events.json` of `runs/<id>/collisions/c1/`; the labels of `labels-v2` are built from the same
runs, so frame indices agree.

---

# The model, the pass, the training and the Lab route (W2)

**Fields written:** none (`Item` fields are written by `engine.pipeline`, which sets `collision` / `speak` from the head's answer;
`engine.decision` returns booleans). Imports only numpy and the stdlib (`engine/BOUNDARIES.toml` `[models.decision]`).

## API

| module | name | purpose |
|---|---|---|
| `features.py` | `FEATURES`, `N_FEATURES`, `N_INPUT`, `item_features`, `world_fields`, `world_index`, `image_course`, `model_input`, `column_stats` | the 36 raw columns of a row (one definition for the row files and the pass; `tests/engine/decision/test_head.py` pins it to `learned/decision/extract_rows.py` of HackEye-Models (skipped when the repo is not mounted)) and the net's input |
| `head.py` | `DecisionHead`, `load_head`, `write_weights`, `head_from_params`, `OUTPUTS` | the MLP, numpy inference, weights archive |
| `fit.py` | `init_params`, `adam_fit`, `forward`, `weighted_bce`, `HIDDEN` | masked, weighted BCE fit with Adam and an L2 pull to the start (L2-SP), numpy (the fine-tune and the Lab's Retrain) |
| `runtime.py` | `DecisionPass`, `settings`, `DEFAULTS`, `WEIGHTS_ENV` | the `decision` config group: model, weights, thresholds, fallback, the per-track age counter |
| `tuning.py` | `danger`, `lab_targets`, `review_targets`, `make_replay`, `finetune`, `choose_thresholds`, `balanced`, `review_counts`, `FT`, ... | v26.4.10 (moved here from the old tools folder): the numpy fine-tune, rehearsal sample and thresholds shared by the HackEye-Models training tool (`learned/decision/train.py`) and the Lab's Retrain (`lab/stages/decision.py`) |

## The network

- **Input (`N_INPUT` = 72):** each of the 36 columns standardised with the training mean / std (NaN reads as the mean) and clipped to +-6, then 36 "missing" flags (1 where the column was NaN). `mu` / `sd` are stored in the weights.
- **MLP:** 72 -> 64 -> 32 -> 3 with ReLU, **6,851 parameters** (27 KB as float32). Outputs (logits): **beep** (`Item.collision`), **speak** (`Item.speak`), **course** (auxiliary: the offline course label, used by the training only; the pass ignores it).
- **Thresholds** on the probability of beep and speak, stored in the weights' `meta.thresholds`; `decision.thresholds` overrides an entry that is not 0.
- **Cost:** one small matrix product per frame over the danger items (about 20 us on the CPU for a handful of items); the features cost one `hazard_dict` per danger item. Nothing in the pass touches the GPU. Numbers measured on the A14 are the user's.
- **Weights file** `Decision-HackEye26.4.8.pt` (HackEye-Models `models/`): a numpy `.npz` (pickle-free) under the plan's `.pt` name: `n`, `w<i>`, `b<i>`, `mu`, `sd`, `meta` (JSON: `features`, `nFeatures`, `outputs`, `thresholds`, `kind` distilled | fold | final | retrain, `version`, `stamp`, `heldOutFold`, `reviewRows`, `ft`). A feature-layout mismatch fails the load (the pass then falls back to `rule`). Next to it: `Decision-HackEye26.4.8-distilled.pt` (the start of every fine-tune), `-replay.npz` (the rehearsal sample) and `-report.json` (the training report with the fold scores).

## The pass (`decision.model`)

- `rule` (default): the rules decide, no new key in `hazards.json`, 0 drift (equivalence and goldens).
- `learned`: at the **end of the roles stage** (`motion_roles`, after `assign_role`, the solid / lane-part mutes and the standing mute) the head decides `collision` and `speak` of **every item whose role is `danger`**. The role and the urgency stay the rules' (an item the head silences keeps `urgency: final`; the speech policy reads `collision`, so it does not get the final call). Other roles are never touched. Missing or unreadable weights: `rule`, with the reason in `hazards.json` `decisionSettings.fallback` and in the log (`hackeye.decision`). `HACKEYE_DECISION_WEIGHTS` overrides `decision.weights`.
- **Same features as the rows:** the item's `hazard_dict` (the exact entry `hazards.json` gets, rounded as written), the frame's `ego` dict (`speedMps` rounded to 2 decimals, `stationary`), the item's world track of the **previous** frame (`wt_rows`, set by the world-tracks stage and read one frame later, as `roles.courseSource world` does) and `ageFrames` (`DecisionPass.seen`, frames the image track was in the output before; counted for every item every frame). One difference remains by construction: the roles stage runs before the later `tracking_jump_final` / confirmation stages, so a field those stages change in the same frame (rare) is the earlier value.

## Training (HackEye-Models `learned/decision/train.py`, GPU one-off container; the tuning functions are `engine.decision.tuning`)

```
learned/decision/run.sh --gpu train.py [--rows /decision/rows-v1] [--out /decision/runs/d1] [--release /hackeye-models/Decision-HackEye26.4.8.pt]
learned/decision/run.sh fold_eval.py [--weights-dir /decision/runs/d1] [--final]        (CPU: replays every reviewed fixture)
```

1. **Distillation** (torch, GPU): the danger rows (`yDanger == 1`) of the train recordings. Targets: the rules' `yCollision` (beep) and `ySpeak` (speak); `cCourse` (the course label, where known) is the auxiliary output at half weight. Adam 2e-3, batch 2048, the epoch with the lowest validation loss on the val recordings. Standardisation from the train rows.
2. **Review fine-tune, leave one fixture out** (numpy, `engine.decision.fit`): the review rows' labels become targets (`rBeep` -> beep, `rSpeak` -> speak, mask 0 where there is no review of that kind); the negative review rows of each output are **weighted up to the weight of its positives** (reviews are mostly "correct": 122 beep positives against 9 negatives on the danger rows; unbalanced, the fine-tune never learns the verdicts that remove something; no free parameter, `tuning.balanced`); a **rehearsal sample** of 4,000 stratified train rows with the rules' decisions (weight 0.3) and an **L2-SP pull** (3e-3) to the distilled weights keep the head from forgetting the rules where the reviews say nothing. 150 epochs of full-batch Adam (2e-3). One model per fixture (trained on the other fixtures) -> `fold-<fixture>.pt`, then `final.pt` on all of them (the release). The hyperparameters are fixed in `tuning.FT` and were **not** tuned on the held-out folds.
3. **Thresholds:** per output the grid value (0.20 .. 0.80 by 0.05) with the best F1 on the validation recordings (against the rules' decisions) averaged with the F1 on the review rows the model trained on; never the held-out fixture.
4. `report.json`: the distillation's agreement with the rules on val, per fold the held-out review rows' tally (verdict correct and kept / remove or incorrect and still said, head vs rule) and the pooled tally. These are **row-level** (one row = the matched item at the reviewed moment); the gate is the replay below.
5. `fold_eval.py` is the gate's measure: each reviewed fixture replayed under `rule` and under `learned` with its fold's weights (`HACKEYE_DECISION_WEIGHTS`), counting like `tools/course/course_fixtures.py` (correct ticks kept = same words within 0.7 s, beeps apart; wrong ones still said), pooled, with the three gate conditions printed.

## Retrain in the Lab

`POST /api/decision/retrain` (CPU thread, `lab/jobs/decision.py` + `lab/stages/decision.py`): the review rows are rebuilt (fixtures replayed under `rule` through `extract_rows.run_reviews`, plus the Lab's current verdicts mapped on the hazards / events of the run each was made against), then **the same numpy fine-tune from the distilled weights** with the rehearsal sample; thresholds on the rehearsal sample (the Lab has no validation recordings) and the review rows. It writes `LAB_DIR/decision/Decision-<stamp>.pt` and `decision.json` and changes nothing else: point `decision.weights` at the file (Lab config override) to use it. `GET /api/decision` returns the active weights (date, size, thresholds), whether the base exists, the fold scores of the report and the job. The Lab review panel has a small **Retrain** button that starts the job and toasts the result.

## Tests

`tests/engine/decision/` (feature shapes and determinism, the pin to the row tool, the MLP and the weights round trip, the fit, `rule` equals today, `learned` on a fixture window, fallback with the reason logged, the thresholds override), `tests/tools/test_decision_train.py` (targets, rehearsal, fine-tune, thresholds, the training end to end on synthetic rows), `tests/tools/test_decision_fold_eval.py`, `tests/lab/test_decision_retrain.py` (status, the mapping of the Lab's reviews, a retrain on a synthetic review, the routes, 404 / 409).
