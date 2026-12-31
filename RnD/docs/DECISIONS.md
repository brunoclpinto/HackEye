# HackEye RnD — decision log

One entry per version: what prompted it (usually the user's review in the Lab), the decisions made with the user, the implementation choices and deviations workers made, known limitations, and the measured result. The current rules live in [`../lab/CONTRACTS.md`](../lab/CONTRACTS.md); this file explains **why** they are what they are.

**Ground truth.** The user's Lab reviews are kept as regression fixtures in [`../tests/fixtures/`](../tests/fixtures/) (`4929_review1`–`6`, `chest0002_crosswalk`, `chest0004_review7`, `chest0004_review8`, `chest0004_review9`, `iphone0014_review1` (v26.5.7: the first iPhone review, with the phone's sensors and LiDAR), `iphone0014_review2` (v26.5.8: the second iPhone review, 29 annotations; `chest0004_review10` / `11` are in the folder too); `.npz` + `.json` each) and replayed by `tests/test_collision_regression.py` and the per-version tests. A version bump wipes the Lab, so the fixtures are the permanent record.

**How we work** (user decisions, standing):
- **Versioning:** `v<YY>.<major>.<minor>`, with the minor dropped when 0. v26.1 is collision detection, and v26.1.x are improvements within it. `RnD/VERSION` holds the current version.
- **Fresh Lab per version:** a version change wipes Lab runs, reviews and the notes (no archive; notes since 2026-12-08). Video proxies and per-recording settings are kept. Reviews are therefore saved as fixtures, and the notes copied into the next plan's Input, *before* bumping.
- **Roles:** the main session (Opus) plans, writes contracts, reviews and verifies. Implementation is done by Sonnet subagent workers; every plan states a worker recommendation. When the user asks for a version ("bump version, commit, push, mail"), the delivery is: tests (unit + E2E) → DECISIONS + CONTRACTS → bump → Lab restart (never while an analysis runs) → commit on the milestone branch → push → cleanup (`tools/leftovers.sh` exits 0) → a summary mail to the user. The E2E step runs on the staging Lab (`tools/staging.sh`, :8775) before the bump; after the commit, update the milestone's *Status and next steps* and the fixture list above.
- **Don't block on results** (user rule, 2026-10-25): when a measurement misses expectations (a ✓ lost, a ✗ back, a target missed), ship the best measured variant anyway and list every miss in the entry's **Known / possible issues** section; offer alternatives in the mail. Only destructive or irreversible steps wait for the user.
- **Questions by mail:** when the user is away, blocking questions go by email; the done-mail states how a terse answer was interpreted.
- **Branches:** one branch per milestone; after it is squash-merged into `main`, the branch is deleted locally and remotely.
- **Project prefixes** (user rule, 2026-12-08): branches and new model files carry the project's prefix: **HKA** HackEye Apple (iOS app, `Apple/`), **HKD** HackEye Android, **HKL** HackEye Lab (`RnD/`), **HKM** HackEye-Models (training), **HKML** the Models Lab (HackEye-Models `lab/`). Branch = `<prefix><YY>.<major>` (current milestone: `HKL26.6`, from `main` 7dd3358 on 2026-12-27; before it `HKL26.5`, renamed from `v26.5`). Model file = `<Model>-<prefix><version>[-<classes>][-<train res>]`, the prefix and version of the project that trained it (`Student-HKM26.1.0-48-736.pt`). Earlier branches (`v26.x`, `HK26.1`, `lab26.1`) and released files (`*-HackEye26.x*`) keep their names; version strings (`RnD/VERSION`) are unchanged.
- **Closed on merge** (user rule, 2026-12-08): once a milestone is merged into `main`, its versions are **closed**. Nothing is changed on them any more: no commits on that branch, no edits to their plans or DECISIONS entries except a pointer forward. Follow-ups, fixes and reopened issues go into a new version on the current milestone branch.
- **GPU alongside gaming** (user rule, 2026-12-17: "the gpu should have enough space and power to handle both at the same time"): Lab analysis / collision runs, E2E and GPU tests run on the GPU even while steam-headless is up or the user is gaming; check `nvidia-smi` VRAM first; ask before training-scale jobs. Replaces the 2026-11-30 hold-while-gaming practice.
- **A/B against the default run** (user rule, 2026-12-18: "our default collision settings are the truth (which is best behaviour)"): to judge a feature, run the variants WITHOUT the helper under test (e.g. LiDAR off) and score each by its deviation from the default collision run (LiDAR on), paired per object (same frame + track) with a bootstrap 95 % CI, plus the phrases that match the default run; no improvement or a CI containing 0 = statistically zero → drop the feature (first use: v26.5.14 gender, `tools/ab/gender_ab.py`).
- **Clean up when done** (user rule, 2026-12-08): before a task or a worker is reported done, everything it started is stopped and removed: background shells and wait loops, one-off containers, the staging Lab (`tools/staging.sh down`), the Playwright image, scratch processes. **`tools/leftovers.sh` must exit 0** (`--kill` stops leftover shells and one-off containers; the Lab, the Models Lab and the auto-analysis cron are expected). Workers run it before their report, and Opus runs it on each worker's return and at the end of a delivery. Never wait with `until ! pgrep -f "<cmd>"`: the loop matches its own command line and never ends (three such loops ran for 15 h on 2026-12-08); wait for the background task's own notification instead.
- **Work with what you need only** (user rule, 2026-12-27): analyse, run and test only what the current step needs (e.g. a gate's recordings); unneeded queued Lab runs are cancelled, the Lab is not rebuilt for completeness. The `tools/auto_analyse.sh` cron entry was removed (the script is manual only).
- **Lenses** (user rule, 2026-12-27): the field of view / lens comes only from the device. Lens types the engine doesn't handle (fisheye and others, no test hardware yet) get a per-camera-model calibration profile (Brown-Conrady, Kannala-Brandt for fisheye) and are undistorted to pinhole on the phone; the engine and the Lab stay pinhole-only (`Apple/docs/plans/HKA26.3.md`).
- **Less is more:** context first, then only potential dangers. Every addition to speech must earn its place.
- **Planning first:** features and changes are planned and approved before being built. Plans are kept in [`plans/`](plans/) (from v26.1.7 on).

**Where we are:** the current milestone's status, open issues and next steps are kept in [`plans/v26.5.md`](plans/v26.5.md) (section *Status and next steps*); earlier milestones keep theirs ([`plans/v26.2.md`](plans/v26.2.md) for v26.2). Each version's own known issues are at the end of its entry below.

---

## v26.1 — HackEye Lab + collision detection (commit `cc9143e`)
**Prompt.** Research how HackEye should behave in production, on a headless GPU box: pick footage, run the logic, watch overlays and hear audio.

**Decisions with the user:**
- **Analyse then play:** analysis can't keep up live. The pipeline does ~6 fps (later ~20 ms/frame segmentation-only) against 24 fps footage.
- **Access over Tailscale** (`tailscale serve`, tailnet-only HTTPS), with an SSH tunnel as fallback.
- **Bus detection dropped;** v26.1 is collision warnings only.
- **Collision risks:** static obstacles and moving obstacles. Trip hazards came later.
- **Audio:** a short phrase in **clock notation** (12 ahead, 9 left, 3 right, whole hours), then panned beeps that speed up as the obstacle nears.
- **Camera:** chest mount by default, overridable per recording (head, handheld).

**Implementation.**
- **Backend:** FastAPI with recordings (GoPro chapters grouped into one timeline), 960p H.264 proxies, a GPU job queue, frame-aligned 240-px class grids and mask PNGs.
- **Frontend:** vanilla JS with a canvas overlay synced through `requestVideoFrameCallback`, a WebAudio scheduler and `speechSynthesis`.
- **Collision logic:** fixed corridor trapezoid, flat-ground proximity, pinhole bearing to clock position, IoU tracking.

**Verified.** The proxy matches the original footage frame-exactly across chapter boundaries, and overlays line up on rendered frames.

**Found in testing.** 32 phrases in 60 s. A wall *alongside* the path and parked cars clipped the corridor's edge, and segmentation fragmented them into many tracks.

## v26.1.1 — path-aware, step-based, "less is more" (commit `55271ca`)
**User feedback:**
- Use a real boundary of the walking region.
- Say context once, and don't repeat it unless the path changes.
- Warn about dangers within 10 steps.
- Estimate speed and steps to features.
- Less is more.
- After the danger phrase, beeps plus **one final call at ≤ 3 steps**.
- Walking or running only.
- Estimate body parameters where possible.

**Decisions:**
- **Path change** = a turn of more than 20° held for 2 s, a surface change, or the item unseen for 30 s. The user skipped the question, so this was Claude's call.
- **Defaults:** step 0.7 m and chest camera height 1.3 m, estimated where possible.

**Implementation.**
- **Walking region:** grown from a seed surface; a horizon estimate from the region's vanishing point.
- **Distance:** ground-plane distance, with steps = distance × cadence / speed, so camera height cancels out.
- **Ego-motion:** a track from phase correlation at full fps (analysis version 2).
- **Roles:** context, feature and danger.

**Found during review and fixed before commit:**
- **Cadence:** the chest camera's dominant bob is the **stride** (~1.07 Hz); the step is its 2nd harmonic (~2.15 Hz). Cadence detection was made stride-aware.
- **False "approaching" calls:** horizon jitter near the vanishing point faked approach speeds (a parked car "approaching at 5–7 m/s"). Fixed with a common-horizon history.
- **Along-path items:** a median or curb running along the path is never a feature or danger.
- **Less context:** manholes and vegetation were dropped from speech.

**Result.** 32 → 6 phrases on the same clip.

**Known limitation.** Absolute metres read about 2× low, because the default HFOV (118°, Wide) probably doesn't match the footage. Steps are unaffected.

## v26.1.2 — speech review panel (commit `f984e9a`)
**Prompt.** The user wants to judge each phrase while watching (correct / incorrect / remove, with a note) and add missed ones, as input for planning.

**Decisions:**
- "Remove" means "should not be said": kept in the data, struck through.
- The extra info is a free-text note.

**Implementation.**
- **Storage:** reviews are stored **per recording** (they survive re-analysis). Each verdict snapshots its event plus `runId` and `collisionVersion`.
- **Matching:** a verdict is tied to its event by `(runId, version, t, text)`.
- **Export:** enriched with what the system saw at that moment, for analysis.

## v26.1.3 — add form follows the paused playhead, auto-fill (commit `2286926`)
**Prompt.** When paused, use the playhead time automatically. Pre-fill the phrase from what's detected.

**Implementation.** Auto-fill cycles through the frame's detected items, including ones the system ignored, because missed warnings are usually things it saw but discarded.

## v26.1.4 — version-scoped Lab, one analysis per video, cancel (commit `617149e`)
**Decisions:**
- Each new version starts the Lab fresh: wipe runs and reviews, **no archive**, keep proxies and settings.
- The wipe is automatic, through `RnD/VERSION` plus a marker file, checked at startup and by a 30 s watcher.
- It never wipes on doubt.
- One analysis per recording at a time (409). Progress is shown when a video is selected. Cancel is supported. A version change kills running analyses first.

## v26.1.5 — first user review (commit `6616b0a`, fixtures `4929_review1`)
**Review 1:**
- **Expected:** a grouped context summary at the start ("Obstacle at 12, Building at 2"), and "Vehicle at 11, building at 1" after a turn.
- **Wrong:** a static vehicle not on a collision course announced as danger; a parked car re-announced; a one-frame false "person, 3 steps" without a location.

**Lab bugs reported:** range should default to the full length, audio on by default, auto-fill broken, the 2nd added phrase got the 1st one's time, added speech not played back.

**Root causes found.**
- **Large runs:** a full-length run's `hazards.json` is **118 MB**, and the page downloaded it whole. Windowed endpoints, gzip and a ±90 s client window replaced it.
- **The add-form time bug:** proven in a real browser. The slow run load re-applied the stale URL time (`#t=0.2`) after the user had moved, and dragged the add form with it.

**Collision decisions:**
- confirmation over ≥ 2 frames;
- final calls include the clock;
- non-moving items are danger only with their contact point in the lane;
- context memory keyed by label family (vehicle = parked car);
- grouped context phrases;
- walls, fences and guard rails spoken as "obstacle".

**Also added.** A Playwright + Chrome E2E harness. It reproduced 9 of the 12 Lab bugs on the old code before they were fixed.

**Result.** Full run 500 → 295 phrases. All three reviewed false calls are gone.

## v26.1.6 — second review: beeps in the review, parking-style beeps (commit `40729a1`, fixtures `4929_review2`)
**Review 2:**
- **Expected:** crosswalks announced as landmarks with direction and steps; "curb at 12 in 10, beware poles"; people tracked as movers and warned sooner.
- **Wrong:** context items too far away; a parked car that wasn't parked; a "road" surface flicker.
- **Phrasing:** "person approaching at 12", with no "o'clock".

**Lab request:** beeps reviewable, renamed **Notification review**. Beeps like a car parking sensor, collisions only.

**Diagnosis.** Metres were 2–4× too small (ego 0.3–0.7 m/s at 2.1 Hz), and steps jumped (25.9 → 12.7 in 0.2 s).

**Decisions and implementation.**
- **Gait calibration:** the scale k = cadence × 0.70 m prior / measured speed, over a long window. Walking speed now reads 1.4–1.5 m/s, and step jumps of more than 30% fell from 21% to 1.4%.
- **Context:** only when near (≤ 8 steps, ≤ 3 m lateral).
- **People:** treated as moving, never "stationary" (worker decision: their motion often can't be measured). A wider zone, with `movingLaneHalfWidthM` 3.0 and `movingCollisionHalfWidthM` 1.5.
- **Crosswalks:** landmarks, announced once per crossing, with a stricter repeat override (20 s, 14 steps).
- **Poles:** "beware poles" once per cluster, re-armed after 8 s without poles or a turn.
- **Features:** repeat suppression.
- **Surface:** a change needs 8 s persistence plus a crossed curb or crosswalk.
- **Phrasing:** "X at 12 in 6", with same-label grouping.
- **Beeps:** constant 880 Hz, the interval shrinking with steps, continuous at ≤ 1.5 steps. Collision tracks only. `beeps` episode events, **one track per episode**, so ⊘ in the review can silence exactly that episode.

**Result.** Speech 295 → 276. 40 beep episodes, all on collision tracks.

**Known weaknesses.** Calls arrive 1.5–3 s late (2-frame confirmation and fragmented detections). More person calls. The first ~17 s are uncalibrated.

## v26.1.7 — third review: object permanence (commit `5ff8e98`, fixtures `4929_review3`, plan [`plans/v26.1.7.md`](plans/v26.1.7.md))
**Review 3:** 33 judgements, **27 ✓, 0 ✗, 0 missing, 6 ⊘**.
- **Five of the ⊘ were repeats** of the same real object: a re-detection after fragmentation or a turn, the same crosswalk from a new angle, the same person.
- **The sixth** was a "road" flicker at 199 s while still on the sidewalk.
- **Note:** "always add position and distance to any announced object".

**Decisions with the user:**
- Final calls only for objects **never named** (otherwise beeps carry proximity).
- Surface: **stricter logic now**; the model-level fix comes later.
- Objects stay known **until passed**.

**Implementation:**
- **World memory by dead reckoning:** cadence × step length along the motion heading. Each announced object is remembered by label family and ground position, matched within 2.5 m + 10% of its distance, and forgotten when behind or beyond 30 m.
- **Phrases:** position and distance on every object phrase ("poles at 11 and 1 in 8").
- **Surface:** a change only when an edge **at least 0.15 of the frame wide** passes under the user, with 70% of a 10 s window plus 8 s persistence. The first surface is adopted silently.

**Worker deviations (accepted):**
- **The memory doesn't change pacing:** it filters at emit time, and the speech state machine runs unchanged. Otherwise suppressed phrases shifted later confirmed ones by more than 1.5 s.
- **Per-label context memory kept** as a second gate. Without it, new unreviewed announcements appeared.
- **Static objects keep their first announced position.** Refreshing let a long curb or wall drag its memory entry along forever.
- **People** match only on a hand-off within 1 s. A person first named without "approaching" is news once when later measured approaching.
- **Surface rules are stricter than planned.** The width test and 8 s persistence are kept on top of the 70% window. The literal spec gave 28 surface events instead of 7.
- **Approach phrases** also get "in N".

**Result.** On the full run all **27 ✓ kept, 6 ⊘ gone**. Speech 276 → 236. Beeps unchanged (40 episodes, 93 tones). The full-run regression runs behind `HACKEYE_FULL_RUN=1`.

**Known limitations:**
- **Dead-reckoning drift:** speed is assumed from cadence × 0.70 m, so it is wrong for running or a non-default stride, and heading drifts. Dense rows of poles or people merge into one memory entry.
- **Surface calls:** silent more often, and real changes come about 8 s late.

**Open / candidates:**
- A model-level fix for sidewalk-vs-road confusion: fine-tune in HackEye-Models on the user's footage.
- ~~HFOV / lens mode of the footage~~: the user confirmed it is **Wide** (2026-10-17), so the 118° default is correct. The low absolute metres come from elsewhere; the gait scale corrects them.
- Earlier detection (lower confirmation latency) without bringing back one-frame false alarms.

## Spec consolidation (docs only, after v26.1.7)
`lab/CONTRACTS.md` was rewritten as one current-rules spec, verified against the code. History moved here. Where the old, layered text and the code disagreed, the **code won**. Notable points:
- **Surface:** a change needs a 70% majority over 10 s, **and** 8 s of uninterrupted persistence, **and** pass-under evidence (`passUnderMinWidth` 0.15, within a 10 s lookback). `debounceSeconds` now only gates how long context waits for the first surface. The first surface is adopted silently.
- **People:** never stationary. A person beside the path (≤ 3.0 m) is a danger without collision: speech, but no beeps and no final call. Beeps need ≤ 1.5 m or an approach.
- **Final call:** muted by *any* matching world-memory entry. The muted slot still consumes pacing.
- **World memory:** only active with a motion track.
  - Static entries keep their position.
  - Movers match only within a 1 s takeover; owner adoption takes 3 s.
  - Entries seen within the last 1 s are never forgotten.
  - "poles" notices store unnamed entries.
  - "Named but not approaching" doesn't silence an approach phrase.
- **Step length:** never estimated from footage. It is the 0.70 m prior or the per-recording value, and `ego.stepLengthRangeM` is unused. The gait calibration corrects the *distance scale*, not the step length.
- **Roles:** `featureMinLaneCover` is 0.2.
- **Thresholds in force but missing from the old spec:**
  - `contextMinAreaFraction` 0.003, `minObstacleAreaM2` 0.08;
  - a 1.5 s warm-up and a 0.5 s minimum track age;
  - a 5 s danger-label cooldown and a 1.0 s priority gap;
  - the thin-notice re-arm and the feature label gap (with the crosswalk override);
  - the people-motion wait.
- **Spoken context labels:** obstacle, building, vehicle, parked car. All barrier-type classes are "obstacle", so wall, fence and vegetation are never spoken.
- **Horizon:** rows clamped to the image border are excluded from the fit. The first 1.5 s uses the mean of the raw estimates, and a failed estimate is held for 3 s.

**Small open items found:**
- The HUD doesn't show the gait scale (`ego.scale` / `scaleSource` are in hazards.json).
- `static/js/autofill.js` still has stale fallback templates with "o'clock". Harmless, since the real templates are fetched from the config.

## v26.1.8 — contours, classes & safety-levels panel, self-contained E2E (plan [`plans/v26.1.8.md`](plans/v26.1.8.md))
**Requests:**
- Draw items as **contours that follow the mask edges** instead of bounding boxes.
- A **checkbox list of model classes**, each with a dropdown of its safety level.
- A **list of safety levels** with editable colour and opacity.
- **Two Save buttons**: one for class levels, one for level colours.

**Decisions with the user:**
- The panel is **Lab view only**. It changes how the mask is painted and never touches the shared safety mapping or collision behaviour.
- A class checkbox = **show/hide in the mask overlay**.
- The Save buttons store the view **on the Lab server** (`debug/lab/display/`), shared by laptop and phone. It survives version wipes, like recording settings.

**Implementation:**
- **Outlines:** each item with a role carries an `outline`. It is traced on the item's own component (pixel corners, so its extent equals the bbox), with Douglas–Peucker simplification to ≤ 32 points; concavities are kept. Role `none` items get none, to keep hazards.json small: +10% on the role-heavy fixtures.
- **Outlines vs. events:** speech, beeps and roles are byte-identical to v26.1.7 (tested).
- **Overlay:** a Shapes select (Outlines / Boxes, default Outlines).
- **Mask colouring moved into the browser:**
  - The server sends each frame's class-id grid (`classes.png`) and the matching mapping's classes and levels (`segmentation.find_mapping`, pure, no GPU).
  - The page paints through a lookup table that repaints instantly on any edit.
  - The pre-rendered `mask.png` stays as a fallback.
- **Panel controls:** unsaved edits are kept as a local draft with an "unsaved changes" marker and Discard. The Save buttons are enabled only when needed. Reset to defaults is confirmed first.

**Test hygiene fix:** 12 older E2E tests were hard-wired to the user's full-length run `7b9d5ac14e14`, which the v26.1.7 bump wiped. They now create and delete their own run, so version wipes can't break them.

## v26.1.9 — the models now see true RGB (plan [`plans/v26.1.9.md`](plans/v26.1.9.md))
**Finding:**
- **The bug:** found while checking the iPhone export. The pipeline converts each frame BGR→RGB for the letterbox, then hands that numpy array to Ultralytics' `predict()`, which assumes numpy input is OpenCV BGR and flips it again. The segmentation model and the bus detector therefore saw **red and blue swapped**, in every Lab run and every review so far (v26.1 – v26.1.8).
- **Confirmed** against Ultralytics' own file loader on 6 frames of 4929: 14–34% of pixels took a different class, and the fixed path matched the file loader exactly (0 px).

**Fix:**
- `models.to_ultralytics(rgb)` hands the array over as contiguous BGR. It is used by `SegmentationModel.predict_class_grid` and `BusDetector.detect`.
- Callers keep passing RGB.
- New `tests/test_channel_order.py`: a unit test, plus an opt-in GPU parity test against the file loader (`HACKEYE_GPU_TESTS=1`).

**Before / after:**

The class shares (6 frames of 4929) are the main effect:

| Class | Before | After |
|---|---|---|
| flat road | 19.5% | 12.9% |
| flat sidewalk | 1.9% | 13.3% |
| curb | 0.5% | 1.7% |

Most of the "promenade is road" and sidewalk-vs-road confusion was this bug, not the model.

Full 52-minute run of 4929:

| Output | Before | After |
|---|---|---|
| speech | 236 (context 66, feature 74, danger 91, surface 5) | 268 (63 / 100 / 103 / 2) |
| beeps episodes | 40 | 51 |
| beep tones | 93 | 113 |

Against review 3:
- All 6 removals are still gone.
- 9 of the 27 confirmed calls match as before. Most of the others are still said, just 1–4 s earlier or later or with a different clock or step count. Three "person approaching" calls (76, 107, 201 s) and two beep episodes are gone.

**Decisions with the user:**
- **The full-run regression test is removed.** It takes too long; the user will ask when a full-run check is needed. Its baseline was the swapped segmentation anyway.
- The review 1–3 fixtures stay: they freeze grids, so they keep testing the collision logic. They no longer represent current model output.
- **The next review (on the fixed model) is the new behavioural baseline.** The thresholds tuned in v26.1.5 – v26.1.7 were tuned on swapped colours and may need revisiting from that review.

**Inference-resolution selector (same version):**
- **Request:** pick the inference resolution per run, for a speed/accuracy race between 544p and 720p at 32 px steps.
- **Options:** the Lab's Resolution select offers `544p`–`736p`. N is the padded short side of the model input. The aspect stays native, both input dimensions are multiples of 32, and nothing is upscaled (`profiles.short_side_spec`; table in CONTRACTS).
- **Display:** options show their size (e.g. `576p · 1024×576`), and the run badge and runs list show the input size.
- **Grid:** the collision grid stays 240 wide, so the race compares segmentation only.
- **Legacy profiles:** still accepted by the API, not offered.
- **Measured:** 736p runs at ~29 ms/frame on the 5060 Ti.
- **Caveat:** the `20261012-544` release was fine-tuned at 544, so higher resolutions run it off its training scale. The 1280-trained `20261011` release is the fairer contender above 544p.
- **Implementation:** done by a Sonnet worker and reviewed. Deviations: Lab tests went in a new `tests/test_lab_resolution.py`, and a size that can't reach N exactly is also refused (otherwise a 540-high source at 576p would silently give 544).

**Also noted:**
- The app's `yolo26s-semINT8512x896.mlpackage` is FP16, not INT8 (its metadata says `int8: False`).
- The iPhone feeds CoreML true RGB, so after this fix the Lab and the app see the same input.

## v26.1.10 — review auto-scroll, quarter clocks, metric depth (plan [`plans/v26.1.10.md`](plans/v26.1.10.md))
**Requests:**
- The speech review panel should follow the playhead.
- Clock positions in quarters ("person at 12:15 in 10"), because positioning matters for navigation.
- Would an ML model give better distance and collision results than the rules, using the mask boundaries? Something like V-JEPA, open-source and local.
- Mid-planning: make `Yolo26m-sem-HackEye20261011.pt` and 736p the Lab defaults.

**Review 4 (wiped by this bump, not saved as a fixture):** one ⊘ at 150.65 s, "crosswalk at 12 in 12": "Already referenced before. need to improve object tracking". The user said it is in line with this work and will review the next version in depth.

**ML recommendation (agreed):**
- **No end-to-end learned collision model yet.** There is no labelled data (the reviews are its start), and the rules stay explainable and reviewable.
- **Depth model:** fuse a learned *metric depth* model with the mask boundaries. Distance was the weakest link: ground contact, horizon jitter, camera height.
- **V-JEPA 2 / 2.1** (Meta, open, 1.2B): not viable on an iPhone 12. It is a later Lab-only candidate, as the feature extractor of a hazard model trained on review labels.
- **Depth Anything 3 Metric Large** (ByteDance, **Apache-2.0**, 0.35B) is used in the Lab. DA3-Small and DA3-Base (also Apache-2.0, with CoreML ports) are the production path. The Large any-view and Giant models are CC-BY-NC, so they are avoided.

**Implementation** (three Sonnet workers on disjoint files, reviewed):
- **Auto-scroll:** at ≥ 1200 px the list isn't the scroll container (`#reviewPanel` is), so the old `list.scrollTop` did nothing. Rows are now revealed in the nearest ancestor that actually scrolls, never the window.
- **Quarter clocks:** `clock_quarter` (7.5° steps) and `clock_text` ("12", "12:15", "11:45", "1:30"). `clockText` is added to hazards and to speech and beeps events, and the integer `clock` is kept.
- **Lens projection** (`projection` setting, auto = fisheye at HFOV ≥ 100°): it matters at quarter precision (pinhole and equidistant differ by ~10° at x = 0.75 for 118°). It applies only to bearings and the depth focal; lane, lateral and ground math are unchanged.
- **Depth pass** (`depth: "da3-metric-large"` run option):
  - DA3 runs on the un-letterboxed RGB frame at process_res 504, with metric = focal·net/300 (README).
  - Output goes to `depth.npz` at 120×68.
  - DA3 is installed from a pinned commit with `--no-deps` plus its import-time deps. Its metadata asks for numpy < 2, but it works on numpy 2.2.
- **Distance source** (`distanceSource`: ground / depth / fused): re-scored with "Re-run collision", without new inference. Tracking still matches on ground distances, and the gait calibration stays ground-based.
- **Lab UI:** a Depth select, a Depth overlay (turbo, near = red), Lens and Distance settings, and labels showing `ground X m · depth Y m`.
- **Fused mode dropped** (user decision after the A/B): "its either one or the other". `distanceSource` is `ground | depth`; a stored or requested `fused` is refused (422) or resolves to ground in the library.
- **Defaults:** model `Yolo26m-sem-HackEye20261011.pt` (`HACKEYE_LAB_DEFAULT_MODEL`), resolution 736p. Depth with Metric Large was briefly the default distance source; it was revised in the follow-up below (Small/Base, opt-in, ground default). The API defaults for a missing `depth`/`profile` stay `none`/`default`.

**Results** (4929 full, 20261011 @ 736p + depth, 72 ms/frame of which depth 45.5):

| Source | Speech | Beeps | Step jumps > 30 % | Closing |Δ| median / p90 |
|---|---|---|---|---|
| ground | 234 | 63 | 0.4 % | 0.22 / 0.83 m/s |
| **depth** | **159** | **24** | 0.9 % | **0.11 / 0.46** |
| fused | 209 | 39 | 6.3 % | 0.17 / 0.89 |

- 61 % of phrases land on a quarter.
- Depth reads a median **1.44×** farther than the gait-calibrated ground distance (p10 0.97, p90 2.54), so fewer items fall within 10 steps.
- **Scale check (no ground truth):** the closing speed of static poles divided by the walking speed should be a bit under 1 (lateral offset). It is 0.87 with depth (IQR 0.42–1.21) and 0.75 with ground (0.39–1.34), so depth's scale looks right and the ground distances still read short.

**Known limitations:**
- **fused** switched source frame to frame, so step counts jumped (6.3 %).
- **Lens model:** DA3 assumes a pinhole camera, but the footage is fisheye (equidistant focal used).
- **Portrait recordings:** their depth maps are stretched to 120×68.
- **Validation:** fewer calls is not yet validated: the next review is the baseline.
- **Fixture matching:** the regression fixtures match clocks with a ±2-quarter tolerance (fisheye bearings shift).

### v26.1.10 follow-up — mobile-sized depth: DA3 Small / Base (same version, no wipe)
**Request:** run DA3 Small and Base, the mobile-viable sizes; there is "no gain in testing large if it won't be a good match for mobile". Decisions: remove Metric Large from the Lab (weights kept in `~/models`), make Small the default depth model, and use a gait-calibrated scale.

**Finding: relative depth.** Small and Base are DA3 "any-view" models (Apache-2.0) and output **relative z-depth**. Against Metric Large on the same 4929 frames:
- **Within a frame:** they match up to one scale with ~4% error, so the shape is good.
- **Across frames:** that scale drifts (median 7%, p90 ~20% per 1.7 s, range ~7.5–12 for Small).

**Iterations** (scaled `depthM` against Large; frame-level error around the run's median level):

| Scaling | Level vs Large | Drift median / p90 | Frames within ±25% |
|---|---|---|---|
| Run-level gait scale only (Small) | 0.55 | — (items: p10 0.13, p90 2.4) | 15% |
| Per-frame ground anchor (estimated horizon) + gait level, Small | 0.77 | 12% / 33% | 38% |
| … Base | 0.67 | 12% / 34% | 19% |
| **Anchor on the fixed mount horizon** (user's idea), 0.4 s smoothing, Small | 0.74 | **9% / 26%** | 28% |
| … Base | 0.68 | 11% / 29% | 17% |

- **User's suggestion, adopted:** hold the horizon at its mid/mount row for the anchor. A fixed point is easy to stabilise in 2–3 frames, and it only loses consistency while turning, which is accepted. It cut the drift, so `distance.anchorHorizon: "fixed"` is the default.
- **The remaining gap is the absolute level:** ~0.74× Large, about the same level as the plain ground geometry (≈0.69× Large). Either the gait level undershoots or Large overshoots; the pole check put Large's closing at 0.87× walking speed. Only a **ground-truth measurement** (a clip walking up to a tape-measured landmark) can settle it.
- **Timing (5060 Ti):** depth takes Small 23 ms/frame and Base 32 ms/frame in the full runs (Large took 45.5). Base is no better than Small here.

**Decision (user):** ship Small and Base as **opt-in** experiments. The distance default goes **back to ground**, and depth runs still default to Small, so the overlay and the A/B are one click away.

**Next:** a small **metric** model for mobile. Depth Anything V2 Metric Outdoor Small (24.8M parameters) needs its license verified. UniDepth v2 is CC-BY-NC, so it is ruled out.

**Lab state:** the Small run `95d1beea0684`, the Base run `33b0702b8c81` and the Large reference `5b1d10dd5b3d` are kept for comparison.

### v26.1.10 follow-up 2 — metric mobile depth models, licence documentation (same version, no wipe)
**User input:**
- The apps are open-source, free and **non-commercial**, so CC BY-NC models are acceptable. This reverses the earlier "UniDepth is CC-BY-NC, ruled out".
- Ground truth isn't viable: production cameras can't be known. So models that estimate the camera themselves are preferred.

**Added as Lab depth options** (a Sonnet worker built them and the lead reviewed):
- `da2-metric-outdoor-small`: Depth Anything V2 Metric Outdoor Small, 24.8M params, Apache-2.0, fine-tuned on Virtual KITTI 2 (CC BY-NC-SA 3.0). Loaded with transformers.
- `unidepth-v2-s`: UniDepth v2 ViT-S, CC BY-NC 4.0. It runs **without intrinsics** and estimates the camera itself. On 4929 it estimated fx ≈ 1282 px, i.e. a pinhole view of ~74° HFOV, while the GoPro Wide covers ~118°.
- **Install:** both from pinned commits with `--no-deps`. The new deps are `transformers`, `timm` and `wandb`; wandb is imported by UniDepth only and is disabled with `WANDB_MODE=disabled`.

**4929 full runs** (20261011 @ 736p, depth mode re-scored; reference = the DA3 Metric Large run `5b1d10dd5b3d`):

| Model | ms/frame | Level vs Large | Drift median / p90 | Frames within ±25% | Speech / beeps | Step jumps | Closing \|Δ\| median / p90 |
|---|---|---|---|---|---|---|---|
| DA3 Small, anchored | 23 | 0.74 | 9% / 26% | 28% | 231 / 47 | 1.9% | 0.13 / 0.52 |
| DA3 Base, anchored | 32 | 0.68 | 11% / 29% | 17% | 270 / 62 | 2.7% | 0.13 / 0.58 |
| **DA2 Metric Outdoor S** | 56 | **2.23** | **4% / 10%** | 0% | 65 / 5 | **0.0%** | 0.25 / 0.86 |
| UniDepth v2 S | 39 | 1.33 | 19% / 37% | 42% | 126 / 13 | 7.8% | 0.32 / 1.44 |

**Reading the results:**
- **DA2 Metric Outdoor S** is by far the most temporally stable: per-frame scale drift 4%, no step jumps. Its absolute level, though, is ~2.2× Large. That is a near-constant bias, most likely because it was trained on pinhole driving footage and is now shown fisheye pedestrian frames.
- **UniDepth** lands closest in level, but it is noisy frame to frame.
- **Desktop timings** include post-processing at the full frame size. DA2's 56 ms is mostly its upsampling to 1920×1080, which the phone would not need.

**Candidate next step:**
- Treat a metric model as *metric up to a constant* and apply only the gait-calibrated level `c`, without the per-frame anchor, to DA2's very stable maps.
- That pairs the best stability with a self-calibrated level, needing no camera knowledge.

**Licence documentation:**
- `THIRD_PARTY_LICENSES.md` was added to HackEye and to HackEye-Models.
  - **Section 1, "requires legal handling":**
    - Ultralytics AGPL-3.0, which covers the YOLO26 bases, the fine-tunes and the exports;
    - Mapillary Vistas CC BY-NC-SA 4.0, ADE20K and Cityscapes terms;
    - UniDepth CC BY-NC 4.0, and Virtual KITTI 2 behind DA2 Metric;
    - the Meta Wearables Developer Terms;
    - the GPL-3.0 tools in the RnD image only (evo, plyfile, ffmpeg);
    - the Apple SDK terms.
  - It ends with a shipping checklist.
  - **Section 2, "Thanks":** the permissive projects, with their licences read from package metadata.
- **READMEs:** the HackEye, RnD and HackEye-Models READMEs gained licence sections. The RnD "Depth model" section lists each option's licence and download.

**User's idea: a quick "delta" calibration for DA2, within 6 frames** (`tools/depth_delta_calibration.py`):
- **Method:** over N frames, c₀ = median(flat-ground z / DA2 z) on the walking region. The flat-ground z uses the fixed mount horizon and the preset camera height, the only absolute reference available within 6 frames; gait needs ~2.4 s for a cadence. Then depth = c₀ × DA2 is held.
- **Test:** a fresh calibration every minute of 4929 (50 calibrations), each held for the following minute.
- **c₀ is very consistent:** 0.174 (p10 0.162, p90 0.191, spread 4%). **3 frames are as good as 6.**
- **Held for a minute, the error around the level is a median 6% (p90 14%)**, the most stable result so far. Anchored DA3 Small, re-anchored every frame, gave 9% / 26%.
- **The absolute level is whatever the reference says:** 0.39× Large with the uncalibrated camera height and lens. It moves to roughly ground level once multiplied by the gait scale k (≈ 1.8 on 4929), and that refinement can take over later.
- **Result:** DA2 plus a 3–6-frame flat-ground calibration (then gait refinement) is the best mobile candidate so far, a candidate for the next version's collision logic.

### v26.1.10 follow-up 3 — DA2 with initial-frame calibration is the default depth mode
**Request:** make DA2 with the frame calibration the default depth mode. Also: verification runs use a **5-minute window** (4929 0–300 s), because full runs take too long for the gain.

**Implementation** (a Sonnet worker, reviewed):
- **Anchor modes:** each depth variant declares one: DA3 → `per-frame`, DA2 → `initial`, UniDepth → `none`.
- **`initial`:** collects the flat-ground / DA2 ratio on the walking region (fixed mount horizon), uses its running median from the 3rd valid frame, and freezes it at the 6th. The gait level `c` refines it as before.
- **Defaults:** depth model `da2-metric-outdoor-small` in the UI, and `distanceSource: depth`.

**4929 0–300 s** (re-scored from the existing runs; no new inference):

| Distance | Speech | Beeps | Step jumps | Closing \|Δ\| median / p90 | Level vs Large (after 60 s) | Drift median / p90 (after 60 s) |
|---|---|---|---|---|---|---|
| ground | 33 | 14 | 0.2% | 0.19 / 0.67 | — | — |
| **DA2 + initial calibration** | **24** | **3** | 0.4% | 0.11 / 0.43 | **0.83** | 10% / 30% |
| DA3 Small, per-frame anchor | 35 | 11 | 2.1% | 0.11 / 0.42 | 0.65 | 5% / 16% |
| Metric Large (reference) | 26 | 3 | 0.4% | 0.10 / 0.38 | 1.00 | — |

- **Usable from 0.3 s:** DA2 is usable almost at once (frozen anchor 0.208).
- **Closest to the reference:** of the mobile options, DA2 is the closest to the Metric Large reference in level and in what it actually announces (24 / 3 against 26 / 3), with the same step stability.
- **Drift:** over the first minute it is higher (p90 52%) while `c` settles from the ground scale to its gait estimate. DA3 Small drifts less in this window but reads further off and jumps more.

### v26.1.10 follow-up 4 — the DA2 first-minute drift: body-based plane calibration
**The problem:** the DA2 first-minute drift came from the gait level `c`, not the anchor. `c` borrowed the uncalibrated ground scale (1.0 → 0.8), got its first estimate at ~35 s, then kept climbing (1.2 → 2.4 by 145 s), so the level went 0.44 → 1.09× Large.

**Step 1, freeze the level:** `c` is frozen at its first estimate (`levelModeByAnchor.initial = freeze`), with `depthLevelPrior` default `"ground"`. That stopped the wander, holding 0.51–0.68× after 40 s, but the first 40 s stayed uncalibrated and the frozen level was only as good as that first estimate.

**Step 2, no camera priors.** The user's requirement: production cameras, mounting heights and angles are unknown. Production will instead ask once for the user's **height** and the camera **location** (waist / chest / eye / head) and **side** (left / center / right).
- **New body settings** (editable in the Lab): camera height = ratio × height (chest 0.72), step length = 0.415 × height, a lane offset from the side, and a per-location horizon default.
- **DA2 anchor `plane`:** a per-frame ground-plane fit in back-projected DA2 depth gives the camera height in depth units and the pitch. Scale = body-derived camera height / fitted height, frozen after 6 valid frames. The gait estimator is only a cross-check (`depthGaitCheck`).
- **Head mounts:** the user will record head-mounted footage when a GoPro head mount or Meta / Samsung glasses arrive. The lane heading is isolated (`_walking_axis_offset_m`) for a later IMU body heading.
- **The user's footage:** 1.78 m, GoPro chest, center → camera 1.28 m, step 0.74 m. Set on 4929.

**4929 0–300 s:**

| Distance | Speech | Beeps | Step jumps | Closing \|Δ\| median / p90 | Level vs Large | Drift median / p90 (whole window) | Usable from |
|---|---|---|---|---|---|---|---|
| ground (body settings) | 34 | 10 | 0.4% | 0.24 / 0.80 | — | — | — |
| **DA2 + plane** | 34 | **4** | 0.6% | **0.11 / 0.47** | 0.63 | **3% / 9%** | 3.7 s |
| DA2 + initial + frozen gait | 34 | 4 | 0.7% | 0.12 / 0.47 | 0.65 | 4% / 27% | 0.3 s |
| Metric Large (reference) | 26 | 3 | 0.6% | 0.10 / 0.42 | 1.00 | — | 0 s |

- **The first-minute drift is gone:** 3% / 9% over the whole window, including the first minute.
- **Estimated pitch:** 2.9° down.
- **Absolute level is still unresolved:** the plane level is 0.63× Large, while the walking cross-check is **1.40** (walking says distances read ~40% short).
  - If the walking check is right, the true level is ≈ 0.88× Large, and the body-derived camera height or the fisheye back-projection near the bottom edge is off.
  - If the camera height is right, the step length (0.74 m) is too long.
  - The two absolute references disagree. The bottom-edge fisheye geometry is the first suspect, and a non-fisheye camera (iPhone, glasses) should settle it.

### v26.1.10 follow-up 5 — fisheye level investigation: pinhole rays for depth
**Investigation** (4929 0–300 s, flat walking-region ground, no ground truth). The geometric z (camera 1.28 m, pitch, lens model) was compared with both models' z, by distance and by column.
- **The models read the fisheye as pinhole.** With the equidistant fisheye rays, DA2's ratio (geometric / model) fell from 0.22 at 1–2 m to 0.13 at 8–12 m, and Large showed the same. A search over the lens family `r = (f/k)·tan(kθ)` and pitch made both models agree with the geometry across 1–12 m (std of the log ratio 0.6–0.8%) at **k ≈ 0.95–1.0 (pinhole)** and pitch ≈ −4° (slightly up). DA2 and DA3 are trained on pinhole images and read any frame as pinhole.
- **The near-ground scale barely changes** (0.98×), so the fisheye is *not* the cause of the 1.40 gait-check gap.
- **The Metric Large reference was inflated.** Its metric conversion used the equidistant focal, which under the pinhole reading inflates it ×1.62. Corrected, the DA2 plane level is ≈ 1.02× Large: the camera-height calibration and Large agree.
- **The walking-speed estimate is the outlier:** cadence × step reads 1.4–1.8× fast, and the stride-vs-step harmonic choice is the suspect.

**Decisions (user):**
- **Fix 1:** pinhole rays for depth-model back-projection, implemented as `distance.depthRayModel` (`"lens"` | `"pinhole"`).
  - **Measured on 4929 0–300 s:** pinhole rays made the full plane fit *worse*:

    | Rays | Pitch | Level vs Large (corrected) | Gait check | Speech / beeps |
    |---|---|---|---|---|
    | lens | 2.9° | 0.63 (1.02) | 1.40 | 34 / 4 |
    | pinhole | 3.4° | 0.47 (0.76) | 1.87 | 43 / 10 |

    Drift was 3% / 9% either way, and pinhole made depth usable from 0.3 s instead of 3.7 s.
  - **Why the offline test misled:** it fixed the camera height and only scored near-to-far flatness. The real fit also solves height and pitch, and does not reproduce the −4° solution.
  - **Default:** `"lens"`, so behaviour is unchanged. `"pinhole"` stays available for normal-lens cameras: in production iOS delivers distortion-corrected frames and per-frame intrinsics, so there pinhole is the true model.
- **Fix 2 is parked:** correcting the Metric Large reference conversion.
- **Fix 3 won't happen:** cadence verification. The gait estimate stays a check only (`depthGaitCheck`), known to read high on this footage; it never changes distances.

### v26.1.10 follow-up 6 — CPU device for Lab analyses (same version, no wipe)
**Prompt:** the user will train a yolo26x teacher at 1280 in HackEye-Models (2026-10-18). The X-1280 timing probe peaked at 14.8 GB of the 16 GB GPU at batch 1, about 7 h per epoch. The user wants to keep working in the Lab while it trains, and asked for analyses to run on CPU on request. They also reported that the Cancel button and the progress bar had disappeared.

**Decisions:**
- **New option:** `POST /api/runs` takes `device: "gpu" | "cpu"`. GPU is the default; any other value gives 422.
- **CPU only when asked:** CPU runs only on request, never as a fallback. A GPU run without CUDA still fails through `gpu_guard`.
- **Not part of the run id:** `device` is an execution option and isn't hashed into the run id, so an identical finished run is reused whatever device is asked for. The run doc records it as a top-level field; a missing field means gpu.
- **Model cache:** keyed by path + device (segmentation) and variant + device (depth). CPU uses `HACKEYE_LAB_CPU_THREADS` threads (default cpu_count − 2), which leaves cores for training's data loaders.
- **UI:** a Device select, remembered in localStorage, and a "· CPU" tag on the run badge and the past-runs list.

**Verified:**
- **Unit tests:** 335 passed, 6 skipped. The new `tests/test_lab_device.py` adds 7 tests.
- **CPU run:** 4929 31–61 s at 6 fps and 736p, with DA2, finished in 150 s wall. Segmentation took 812 ms/frame and depth 527 ms/frame, about 5× real time.
- **No CUDA-only code:** none in `models.py` or `depth.py`. One caveat: DA3's autocast queries `torch.cuda.is_bf16_supported()`, so it's untested in a container with no CUDA at all.

**Cancel/progress report:** not reproduced. The new E2E test `tests/e2e/test_run_controls.py` runs a CPU analysis and checks:
- the Cancel button and progress bar show, and progress advances;
- both survive a reload mid-run;
- Cancel ends the run and hides both.

It passes. Short GPU ranges finish in 3–6 s, so the controls show only briefly; a stale browser cache of `app.js` (served without Cache-Control) is the other suspect. The JS and CSS logic was not changed.

## v26.1.11 — review 4: motion words, collision course, stationary user (plan [`plans/v26.1.11.md`](plans/v26.1.11.md), fixtures `4929_review4`)
**Review 4** (first on the fixed model: run `ffc2e6f0bd66`, 4929 full length, 736p, DA2 plane depth, collision v26.1.10): 63 judgements, **52 ✓, 2 ✗, 9 ⊘**, 12 notes on ✓ entries. The user wants: person/rider state (static, approaching, moving away); no distance for fast things; nothing for movers that are not on a collision course; no vehicle context; one curb per crossing; nothing static announced while they stand still; "tarmac" fixed. The fixtures (`tests/fixtures/4929_review4.{json,npz}`, 25 MB) were saved **before** the version bump: seven windows (20–50, 66–105, 150–205, 236–270, 284–345, 352–410, 436–470 s) with grids, 24 Hz motion, the DA2 depth maps and the 63 annotations; the residual flow (§ below) was computed from the video afterwards because the run predates it.

**Decisions** (the plan's nine, as built; deviations marked **Δ**):
1. **Motion words** for people and riders (`SpeechPolicy._kind`): `person standing at 12 in 7` (cyclist: `stopped`), `person approaching at 12` (any measured mover on a collision course, vehicles too), `person moving away at 12`; unmeasured motion keeps `person at 12 in 7`. Approaching and moving away have **no distance**.
2. **Only a collision course is a danger for a measured mover** (`_on_collision_course`): `T = distance / closing`, lateral at the meeting `lateral + lat_vel × T` within 1.5 m, meeting within 8 s. Beeps follow (collision tracks only). **Δ** the velocity model is weaker than the plan assumed, measured on 4929: a STANDING pole/building has a lateral-position slope of 0.5 m/s median and 1.4–2.4 m/s at p90 (also after the turn correction), a standing person 0.3 / 1.0. So the sideways velocity is used only above a 2 m/s deadband (a vehicle crossing the crosswalk reads 5–8 m/s; a person walking across at 1–1.5 does not register and keeps the lane rule on the current lateral, as before), `moving` is decided on the speed *along* the line of sight (+ a sideways speed above the deadband), and a mover must also be within the old reach of the lane now (3.0 m people, 1.6 m vehicles). A person walking away inside the lane is a danger without beeps ("moving away").
   **Δ (depth closing scale)** depth closing rates read low against the gait (`depthGaitCheck` 1.2–1.6): a standing person's closing was 0.85 m/s against our 1.4, so the plan's `closing − ego speed` made standing people "move away" and approaching ones "stand". `along = (closing − v/c)·c` with the gait level `c` of the plane-anchored depth (clamped [0.8, 2.5]; 1 before it is measured), smoothed with a 1 s EMA (a far person's closing swings 1.0 ↔ 4.0 m/s).
3. **Vehicles are never context** (`contextSpeak` = obstacle, building). **Δ extra:** a vehicle of unknown motion is no static danger while ego speed is known (a moving car re-detected in fragments has no closing speed for ~0.75 s and was one at 39.0 s); a parked car measured standing in the lane is still a static danger.
4. **Curbs once per crossing:** `featureLabelOverrides.curb` = 20 s / **24** steps (the far-side curb of a ~15-step crossing is the same crossing), crosswalk 20 s / **20** steps (was 14: the review 3 ✗ at 59.85 s came back with the new timing). **Δ** the plan's second clause (no curb when a crosswalk was announced < 20 s ago) contradicts its own expected result for 39.0 s ("curb + poles", the near-side curb is wanted before the crossing), so only the once-per-crossing override is implemented: 37.3 crosswalk, 39.5 curb, nothing at 40.5 / 46.2.
5. **Surface change needs a curb/crosswalk that crossed the lane:** `feature_frames ≥ confirmFrames` before a track counts as evidence. **Δ the plan's diagnosis was wrong for 159.8 s:** the evidence there was a *crosswalk* (not a curb along the path) at the left edge of the lane, 7 s before and 5 s after the road run began (v26.1.10 and 11 both log it). Lane cover, bbox and seed-box coverage of the ten evidence tracks of 0–300 s did not separate it, so the rule is now causal: evidence counts only within [−3 s, +2 s] of the start of the new surface's stretch (`evidenceLookbackSeconds` 10 → 3, new `evidenceLeadSeconds` 2; flickers of ≤ 1.5 s bridged). Removes "road" at 159.8 and with it "sidewalk" at 244.0 (the genuine crosswalk at 236.0 sat exactly at that run's start).
6. **Stationary user** (investigation; `egoflow.py`, `estimate_stationary`, `ego.stationary`): see the numbers below. While stationary: ego speed 0, cadence ignored, world memory stands still, every item except a measured mover on a collision course gets role `none` (no context, feature, thin notice, danger, final, beeps).
7. **Ego speed when the cadence drops:** the last cadence-based speed is held `cadenceWindowSeconds`, then unknown (people get no motion word); the witness speed stays only as the cold-start guess before any gait scale exists. With depth distances cadence × step length is used from the first cadence (they are metres from the start).
8. **Cadence refine:** a parabola that moves more than one bin or leaves the search band is rejected (the −16.3 Hz came from the band edge with a bigger neighbour outside it).
9. **TTS:** `audio.js` utterances get `lang = "en-US"` and an English voice from `speechSynthesis.getVoices()` (cached, refreshed on `voiceschanged`). The user verifies by ear.

**Stationary detector — what was measured** (4929; ground truth by looking at the frames: the user walks until ~296 s, stops and turns in the outdoor gym ~296–305 s, stands still from ~308 s to ≥ 346 s):
- **(b) static-witness closing speeds: rejected.** Depth closing of pole-like items is 0.0–1.2 m/s while walking at 1.4–1.6 (median ~0.5), so it cannot be told from standing.
- **(c) cadence quality: rejected before building.** Standing 286–345 s reads 1.3–2.2 Hz with a 1.1 m/s speed and a bob RMS (0.0019–0.0030 of the frame height at 290–304 s) in the walking range (0.0029 at 36 s).
- **(a) image motion: works.** Radial divergence of the Farneback flow was right in the mean (standing ≈ 0) but fell to 0 on sky-facing and featureless frames while walking (40–44 s, 222–224 s). What separates is the **residual flow**: after subtracting the median flow (pan, tilt, bob) the median flow magnitude over the textured pixels, frame vs. 6 frames earlier, 160×90 (≈ 1.5 ms per frame; stored as `motion.npz` `resid`). **Causal 1 s median of it: standing (308–350 s) 0.07–0.58 px; walking (0–296 s and 360–470 s) ≥ 1.34 px at every moment** (p1 1.82, median 2.8). Thresholds enter < 0.8 px for 1.5 s, leave ≥ 1.0 px for 1 s: a 2.3× gap on both sides. Result on 0–500 s: stationary 307.3 → 351.4 s only, plus one 1.4 s pause at 300.8 s; **never while walking**. The state starts at 307.3 s, about when the picture goes still (the 1 s median is < 0.8 px from ~306 s; the user stops and turns first). A turn in place (301–304 s) reads as walking (the picture rotates), so "obstacle at 12:15 in 7" at 302.8 s is still said.
- No texture (frames of plain sky or wall) never enters the state and counts as walking evidence when leaving: a wrong "stationary" would silence warnings, a wrong "walking" only talks too much.
- `ANALYSIS_VERSION` 2 → 3 (`resid`). Runs without it (and fixtures 1–3) are never stationary.

**Result** (4929 0–450 s, the last reviewed time; v26.1.10 logic re-scored on the same new run's data, which reproduces the old run's counts exactly (34 / 4 for 0–300 s)):

| | v26.1.10 | v26.1.11 |
|---|---|---|
| speech 0–450 s | 52 (15 context, 16 feature, 18 danger, 1 final, 2 surface) | **38** (10 context, 14 feature, 13 danger, 1 final) |
| beep episodes / tones 0–450 s | 7 / 15 | **5 / 9** |
| speech 0–300 s | 34 | **25** |
| beep episodes 0–300 s | 4 | **3** |
| speech 284–345 s | 7 | 4 (6 on the separate 284–345 s clip run, cold start) |

Of the 11 ✗/⊘ entries up to 450 s, 9 were still produced by v26.1.10 and 2 are by v26.1.11 (see below); of the 44 checked ✓ entries v26.1.11 reproduces 32 (a ±2.5 s label match; 44 before): lost by decision are the two vehicle phrases (5.7, 215.0 s), people who are not on a collision course (86.8, 98.8, 263.7, 294.2 s: "no need to notify if the person is in a non-collision direction"), 178.7 s (the person is static), and context/curb phrases that moved by more than 2.5 s because the slot before them changed (42.3, 51.8, 189.0, 356.6, 362.8 s).

**What each ✗/⊘ of review 4 now produces:** 39.0 vehicle + beeps → gone (a curb at 39.5 s: "curb at 12 in 5", the near-side curb); 40.5 curb → merged into that one curb; 46.2 curb → nothing; 159.8 "road" → nothing; 178.7 "approaching" → `person standing at 12:15 in 13` at 173.8 s; 244.0 "sidewalk" → nothing; 302.8 obstacle → **still said** (the user is not yet "stationary", see above); 321.7 person, 334.2 obstacle → nothing (stationary); 380.7, 399.1 vehicle → nothing (vehicles are not context). The ✓ notes: the person at 28.0 s is now `person standing at 11:45 in 8` (30.0 s), the one at 200.3 s `person approaching at 12:15` (200.8 s), the one at 98.8 s is silent (not on a collision course); cyclists at 190.5 and 445.3 s: `cyclist approaching at 11:45` / `12`, no distance.

**Known limitations:**
- **Depth closing is the weak link:** the along-speed of a far person (10 m+) is ±0.7 m/s noisy, so "standing" vs "approaching" is a judgement of the smoothed speed, not a certainty; in the 192–218 s cold window (no gait level yet) 201.3 s "approaching" is not recognised, the warm run says it at 200.8 s.
- **Vehicles** that the model re-detects as fragments are silent until their motion is measured (~0.75 s).
- A person walking across the path at 1–1.5 m/s is not told from standing by their sideways speed (noise); the lane rule decides.
- `common/config/collision.json` is shared with the app: `contextSpeak` and the new keys change what the iOS port reads when it adopts v26.1.11 (Apple/ untouched).

**Tests:** 373 passed, 6 skipped (335 before); browser E2E (`tests/e2e/run.sh`, after the `audio.js` change): 31 passed; `tests/test_collision_v26111.py` (27 synthetic tests, one or more per rule), a review-4 block in `test_collision_regression.py` (11 tests), review 1–3 expectations updated where the decisions change them: vehicles are never context (review 1 "vehicle and building after the turn", review 2 start phrases, review 3 5.34 s tick), one curb per crossing (review 2 38.8 s curb; review 3 49.67 s tick), moving-away/approaching phrases carry no distance (review 3 phrase regex, the matcher ignores motion words), the 201.33 s cold-window tick (above), and one trailing frame of a beeping track may be role `none`.

### v26.1.11 follow-up: Chrome mobile audio (same version, no wipe)
The user reported no audio (beeps or speech) on Chrome for Android. Diagnosis, all of it confirmed in the code:
- **Unlock on the wrong event.** `armOnFirstGesture` fired once on the first of `pointerdown`/`keydown`/`touchend` and removed its listeners. A touch `pointerdown` is not a user activation in Chrome Android, so `resume()` left the context suspended, the silent speech prime was rejected (`not-allowed`) and nothing retried; `enabled` only checked that a context existed, so tones were scheduled into a suspended context. Now: listeners on `pointerup`/`touchend`/`click`/`keydown` stay for the page's life and retry until the context is `running` and the prime was accepted; later gestures and `visibilitychange` resume a suspended/`interrupted` context; no tone is scheduled unless `ctx.state === "running"`.
- **Speech cancelled by buffering.** `waiting`/`playing` called `reset()` -> `speechSynthesis.cancel()`, killing phrases on every stall, and Chrome Android drops a `speak()` that follows a `cancel()`. Now those two only reset the tone schedule; speech is cancelled on real discontinuities, and only when something is speaking or pending.
- Stuck-paused synthesis: `resume()` before `speak()` when `speechSynthesis.paused`.
- Voice (v26.1.11 decision 9): on Android a `localService` English voice is preferred; a voice whose utterance errors is dropped and the phrase retried once with lang `en-US` only.
- Utterance errors are logged (`console.warn` and `__labAudioLog` `{type: "speech-error", error}`) so the next report says what the phone does.
- Not verifiable without a real phone: the actual audible output, Android voice behaviour, background/foreground resume. Tests use an emulated touch context.
- **Second report: beeps but no speech (real Android Chrome).** The WebAudio unlock works, `speechSynthesis` produces nothing. Likely cause: the silent `" "` prime at volume 0 never fires end/error on the Android TTS engine, so `speaking`/`pending` stay true and every later phrase queues behind it. Fixes: (1) **prime skipped on Android** (chosen over speaking a real word at volume 0 and cancelling it: that would still be an utterance the engine may never finish, plus a cancel() glued to later speak() calls, which Chrome Android drops; Chrome needs only sticky activation, which any tap gives; desktop unchanged); (2) watchdog: no `onstart` in 1.5 s while the synthesis is busy -> cancel, drop the voice, speak once more; a busy queue holding nothing of ours is cancelled before a new phrase; (3) live utterances kept in a Set (Chrome GCs them and loses their events); (4) a voice that never starts counts as failed (reuses `voiceFailed`).
- **Remote diagnostics** since the cause cannot be proven without the phone: `POST /api/client-log` -> `debug/lab/client-log.jsonl` (5 MB, one rotated generation, outside the wipe set) carrying voices, every speak/utterance event, cancels and the AudioContext state; plus a "Test speech" button in the Audio panel that reports the outcome in a toast. Read the file after the user taps the button on the phone.
- **Third report: Chrome macOS (154) lost speech.** Client log: (1) watchdog false positive: a phrase spoken while the previous one is still speaking is only queued, never started within 1.5 s, so the watchdog cancelled the phrase being heard (`utt-error interrupted`) and set `voiceFailed`, silencing the voice for every later phrase. Now the timer only runs while none of our utterances has started-and-not-ended (armed when the one ahead ends/errors), the pre-phrase clear and the watchdog never cancel a started utterance, and the voice is dropped only if the retry without it starts while the voiced attempt never did. (2) Voice choice picked "Albert" (first en-US alphabetically, a macOS novelty voice): novelty/Eloquence voices are excluded by name prefix, then ranked default English voice > known natural voices > en-US > any en (Android keeps localService first; iOS still picks Samantha); the chosen voice is logged in the `voices` client-log entry.
- **Fourth report: system voice + stale cache.** The user asked to go back to the pre-v26.1.11 system voice: when the platform default voice is English, utterances set neither `lang` nor `voice` (`mode: "system"`); only a non-English default (iPhone: Joana pt-PT first) keeps `en-US` + the ranked English voice (CONTRACTS §12.2). The user also ran a stale `audio.js` (heuristic browser caching): `/static/*` and `/` now send `Cache-Control: no-cache`.

## v26.1.12 — review 5: motion-state accuracy, 10-step reach, beeps at 5 steps (plan [`plans/v26.1.12.md`](plans/v26.1.12.md), fixtures `4929_review5`)
**Review 5** (run `2ced2e0f2909`, 4929 0–120 s, default 960w, no depth maps, collision v26.1.11, done on the Mac with the system voice): reviewed up to 105 s, 17 judgements, **12 ✓, 3 ✗, 2 ⊘**, notes on 6. The user wants: speech that matches the text ("curb", not "tarmac"); a person who walks left not called "standing"; a person walking away not called "standing"; movers announced within 10 steps only; beeps only at 5 steps or less (speech before that); "approaching" announced when a person turns towards us; and a beep for a person near us whose motion is unknown. The fixtures (`tests/fixtures/4929_review5.{json,npz}`, 0.9 MB: one window 0–110 s with grids, 24 Hz motion incl. `resid`, the 17 annotations with their notes, and the 25 v26.1.11 events of the window) were saved from the run and `GET /api/reviews/export` **before** the version bump; the window run of the fixture reproduces the run's events exactly (19 speech + beeps).

**Decisions** (the plan's six, as built; deviations marked **Δ**):
1. **Reach:** `movingDangerSteps` 15 → 10.
2. **Beeps:** `tones.maxSteps` 10 → 5, `bySteps` `[[5,0.5],[3,0.25],[2,0.12]]` (still collision tracks only).
3. **Re-announcement:** `_Track.approach_done`; a track announced before is announced again once when its kind becomes `approach` ("person approaching at 12:15"). The label gap (5 s) and the world memory (`mem_approach`) still apply.
4. **Motion states** (`_motion_state`): standing = |own speed along the line of sight| < 0.3 m/s held 1 s and no sideways motion; approaching / moving away ≥ 0.4 m/s (kept down to 0.3); anything else is unknown and gets the plain phrase. `stationaryMps` is no longer used. See the lateral-rate investigation below: **no `crossing` state** (the rate does not separate), the rate is a veto for "standing" only.
5. **Unknown motion near the user:** diagnosis and the rules below.
6. **"Curb" → "kerb"** in `audio.js` (`PRONUNCIATIONS`, `pronounce()`), text of events and reviews unchanged, `spoken` in the client-log `speak` entry. The user verifies by ear.

**Lateral rate — what was measured** (4929 0–110 s, ground truth by the user's note: person 743 walks left at 40–42 s). The v26.1.11 lateral-offset slope is noise-dominated (poles p90 1.4–2.4 m/s). New: `_cross_velocity`: bearing of the bbox centre plus the camera heading (so our turn cancels), linear fit over ~1 s, speed across the view = `R · rate − v · sin(bearing)` (a static point drifts outwards at `v sin θ / R`; `R = hypot(distance, lateral)`, values at the window's middle). Results (`crossMps`, |value|):
- static **poles**: 357 samples median 0.29, p90 1.26 m/s; by range: < 6 m median 0.20 / p90 1.25 (16 % of frames above 0.6), 6–12 m 0.28 / 0.62 (12 %), > 12 m 0.54 / 1.87 (42 %). All static classes within 12 m: 40 % of frames above 0.6, p90 1.5. On review 4 (depth distances): poles median 0.41, p90 1.5.
- **track 743** at 40.7–42.3 s (moving left): 0.31 → 0.46 → 0.57 → 0.61–0.80 m/s (sign: left).
- A longer window (1.5 / 2 s) does not help (poles p90 1.0–1.3); bbox centre vs. contact point: 10 % better for the centre. The old formula without the parallax term and with `R = distance` was worse (poles p90 0.9–1.25 within 12 m, 35–90° bearings worst).
- **Verdict: does not separate** (a walking-left person 0.6–0.8 against poles at p90 0.6–1.25), so no "moving left/right" phrase and no `crossing` state. The rate is used as the veto for "standing" (≥ 0.6 m/s means "maybe moving sideways"): costs a "standing" in ~12–16 % of the frames of a really standing person, which then gets the plain phrase.
- 743 on the new logic: smoothed own speed −0.6 m/s from 41.0 s (closing 0.5–0.96 against our 1.32) → "moving away" at 3 m to the side: outside the lane, silent. Before that (40.2–40.8 s) the speed is 0 ± 0.2 with cross −0.4 … −0.5 → unknown (a single 5-step beep at 40.8, see below). The "standing" at 41.8 is gone.

**Unknown motion at 90.8 s — why, and what changed.** Track 2147 steps into view close by (first frame 90.34 s, 6.3 steps); at 90.84 s it was 0.5 s old, a closing speed needed ≥ 0.75 s (and 3 points) of history, and from 91.3 s its bbox touches the bottom edge, which clears the history (a clipped contact row is only a lower bound), so it never had one while it was announced. Now: **people get a closing speed after 0.45 s / 3 points** (`tracking.peopleMotionMinSeconds`; poles and the gait witnesses keep 0.75 s); at 90.84 s it reads +1.4 m/s towards us. And where motion is still unknown, a person within 5 steps (`roles.unknownMotionBeepSteps`) and inside `movingLaneHalfWidthM` (3 m) is `collision` (beeps only; not while the user stands). **Δ extra:** with the motion known the person was *not* a danger (lateral 2.15 m > the 1.5 m collision half-width), i.e. the phrase the user had ticked disappeared; so a person measured approaching, within 5 steps, closing ≥ 0.2 m/s and inside the 3 m zone is on a collision course regardless of the predicted lateral position ("passing at arm's length, coming towards us" beeps). Result: "person approaching at 12:45" + beeps from 90.84 s at 5 → 3 steps.

**Result on 4929 0–110 s** (Lab run `fe79e205dd48`; v26.1.11 = run `2ced2e0f2909`, identical to the logic re-run on the fixture):

| | v26.1.11 | v26.1.12 |
|---|---|---|
| speech | 15 | **13** |
| beep episodes | 4 | **5** |

Phrases before: 0.7 obstacle at 11:15 in 5; 3.2 building at 12:45 in 4; 15.5 pole at 12:15 in 11; 18.4 obstacle at 12:45 in 4; 28.8 pole at 12 in 8; 30.3 person moving away at 11:45; 38.0 crosswalk at 12 in 4; 39.3 curb at 12 in 3; 41.8 person standing at 1 in 4; 49.8 obstacle at 11 in 3; 52.3 crosswalk at 10:15 in 4; 54.7 and 63.5 person moving away at 12; 90.8 person at 12:45 in 5; 105.1 person standing at 12:15 in 14. Beeps before: 28.8 pole 8 steps; 39.5 obstacle 5 steps; 43.2 person 6→5; 76.5 person 9 steps.
Phrases after: the same up to 39.3 (incl. 30.3); 41.8 gone; 43.2 **person moving away at 12**; 52.3 crosswalk; 56.0 **obstacle at 1:45 in 3** (49.8's obstacle, see below); 76.5 **person approaching at 12:15**; 90.8 **person approaching at 12:45**; 54.7, 63.5, 105.1 gone. Beeps after: 39.5 obstacle 5 steps (kept); 40.8 person at 1, 5 steps (unknown motion, one beep); 46.7–52.9 person at 12:45, 4→2 steps (approaching, then unknown at 2 steps, 6 s); 90.8 person at 1:30, 5→3 steps; 92.0 person at 1:15, 3 steps.

**What each review-5 entry with a note or ✗/⊘ now produces:**
- 39.3 "speech should match text" → text unchanged `curb at 12 in 3`; the Lab speaks "kerb".
- 41.8 ✗ "standing at 1 in 4" → nothing (track 743: unknown, then "moving away" at 3 m to the side = silent).
- 54.7, 63.5 ⊘ "moving away at 12" (12.4 / 12.2 steps) → nothing (beyond 10 steps).
- 76.5 ✗ beeps at 9 steps → **speech** `person approaching at 12:15` at the same instant (track 1504, re-announced after "moving away" at 63.5), no beeps.
- 90.8 ✓ "should also beep" → `person approaching at 12:45` and beeps from the same instant (5 → 3 steps).
- 105.1 ✗ "standing at 12:15 in 14" → nothing (14 steps; and the track reads −0.6 m/s = moving away, never standing).
- ✓ entries: 10 of 12 are still produced; moved: **28.8 beeps pole 8 steps** (beeps start at 5), **43.2 beeps person 6→5** (the person walks away at −0.55 … −0.58 m/s: now "person moving away at 12", no beeps), **49.8 obstacle at 11 in 3** (spoken at 56.0 as "obstacle at 1:45 in 3": the person 889 at 46.5–49 s is now an approaching-at-arm's-length danger, remembered from the "moving away" of 43.2 s and so silent, and a danger holds the context phrase back until it goes stale after 3 s).

**Δ / open items:**
- **Δ (tests):** review 1–4 expectations changed where a decision moves them: version strings; review 2 (35.3 beeps 7 steps leave, the 49.5 phrase is "person approaching at 1", beeps may flicker between two tones); review 3 (the 48.5 obstacle beeps are taken over by a person 2 steps away who beeps from 47.8 s as an unknown-motion person; 106.98 and 196.32 are movers beyond 10 steps; 118.66 has "person approaching at 12:45" in the cold window, which has not named the person before); review 4 (`R4_BEYOND_REACH`: 28.0, 74.5, 190.5, 200.3, 371.5, 462.2, 467.2 are movers named at 11–15 steps; 48.7 beeps at 5.5 steps). Pinned by `test_review4_the_entries_that_left_are_beyond_the_new_reach`.
- **More beeps near people:** unknown motion within 5 steps beeps, and so does an approaching person at arm's length: on 0–110 s 5 beep episodes against 4, in review 2/3 windows several people 2–3 steps beside the path now beep (they beeped only when in the lane before). The user should judge whether that is the wanted behaviour; the knob is `unknownMotionBeepSteps` and `movingLaneHalfWidthM`.
- **43.2 s:** a person measured walking away at 0.55 m/s while we gain on them (closing 0.7–1.0) no longer beeps ("moving away" carries no beeps, v26.1.11); the user had ticked those beeps. If they want it back: beep a receding person we are catching up on within 5 steps.
- **Context behind a muted danger** (49.8 s) is a v26.1.7 mechanism, left alone.
- **Lateral rate** could separate with the depth model (distance noise is the main error source); re-try when review footage has depth.
- The pronunciation is Lab-only (`audio.js`); the iOS app speaks the text.

**Tests:** 398 passed, 6 skipped (373 before); `tests/test_collision_v26112.py` (24 tests: one or more per rule and the review-5 block), browser E2E (`tests/e2e/run.sh`, `audio.js` changed): 40 passed (39 before + `test_pronunciation_map_changes_the_spoken_text_only`).

## v26.1.13 — review 6: phrase window for people, early warning for fast movers, strict beeps (plan [`plans/v26.1.13.md`](plans/v26.1.13.md), fixtures `4929_review6`)
**Review 6** (run `36d9d120d801`, 4929 0–900 s, 736p, DA2 depth, model `…-1280`, collision v26.1.12, reviewed up to 449 s): **36 ✓, 0 ✗, 10 ⊘, 2 added**, notes on 9. The user wants: people announced once at 5–10 steps, with the distance, even when they will not collide ("good to know someone is there"); **under 5 steps only beeps**; riders and vehicles on or near a collision course announced as early as possible, without a distance; beeps only when really on a collision course; no context phrase for things beside the path that are not in the way; and a person who walks towards us must not be called "standing". The fixtures (`tests/fixtures/4929_review6.{json,npz}`) were saved from the run and `GET /api/reviews/export` **before** the version bump; `debug/lab/reviews/4929.json`, `run.json`, `events.json` and the export are also backed up outside the repo.

**Fixture format (Δ to the plan).** One window **0–452 s** (2713 frames, 27 MB), not the four windows of the plan: cold windows do not reproduce the run (a window starting at 100 s or even 60 s moves the 180.7 s person from "approaching at 1:15" to "standing", the depth scale and ego state need the whole history; only a start at 0 reproduces the run exactly). To stay under 30 MB the depth maps (`w0_depth`, 68×120 float16) have their two lowest mantissa bits cleared (≤ 0.3 % error); the run's 0–452 s events are reproduced unchanged. Annotations (48, with the 2 `added`), settings and the 98 v26.1.12 system events are in the `.json`.

**Decisions** (the plan's five, as built; deviations marked **Δ**):
1. **People (person, animal):** spoken **once at 4.5–10 steps** (`peopleSpeakMinSteps` 4.5 so that "in 5" is allowed, `movingDangerSteps` 10) inside `peopleSpeakLateralM` = **2.75 m**, whatever their motion state, always with the distance: `person approaching at 12:15 in 9`, `person moving away at 12:30 in 8`, `person standing at … in N`, `person at … in N` (templates `approach` / `receding` got ` in {steps}`). **Under 5 steps** no speech and no final: such a person is a *silent danger* (`_Item.speak = false`) only when on a collision course, and only beeps. Zone: 2.4 m (the + at 111.6) must be in, the static person at 2.9–3.4 m (178–181 s) out; the lateral is noisy (±0.3 m), 2.5 m cut the 111.6 s person at 2.55 m, 3.0 m let the 2.9 m one in (+3 phrases on 0–452 s, +1 ✓), so 2.75.
2. **Fast movers (rider, vehicle: `classes.fast`):** a measured mover that is not receding is a danger (spoken, **no step limit**) when it closes (`courseMinClosingMps`), would reach us within `fastWarnSeconds` = **6 s** (distance / closing), is within `fastWarnMaxM` = 30 m, its predicted lateral at the meeting is within `movingLaneHalfWidthM` (3.0 m) **and** its present lateral is within the old reach (riders 3.0 m, vehicles `laneHalfWidthM + 1.0`; without that a car crossing 7 m away at 4 m/s sideways was announced). New template `approachFast` (`cyclist approaching at 11`, no distance, also as a final); `collision` (beeps) only on the real collision course of item 3. **Investigation, 445.3 s (track 13381):** it is the right-hand one of **two cyclists riding side by side** (frame 445.32: the pair at x 0.45 and 0.35). The same rider was tracked as 13358 from 442.98 s (17.8 m) with a measured approach (closing 4.4 m/s) from 443.49 s (15.4 m, 21 steps), lost at 443.99 s (10.9 m) and re-detected as 13381 at 444.49 s (9.2 m, 12 steps, no history); 13381 itself was first confirmed approaching at 445.15 s (6.1 m, 8 steps) and spoken at 445.32 s (6.5 steps): v26.1.12 only knew the new track. v26.1.13 speaks 13358 at **443.65 s** (13.6 m, 18 steps), 1.7 s / 7 m earlier. The left cyclist (13351 → 13390 → …, lateral −1.9 … −2.2 m, 11:45–11:30) was never a danger in v26.1.12 (1.5 m gate), and is the "position is wrong" half of it. **Clock:** `_bottom_point` takes the column of the lowest row nearest the image centre; for a bicycle + rider (bbox 0.42–0.48) that is the wheel's inner edge (x 0.477, "12") against the body at 0.45 ("11:45"). **Δ extra:** a rider's column is the **middle of its lowest row** (`detect_items`); 13381 at 445.32 s now reads 11:45 (−0.57 m). **191.5 s (track 4798):** first seen 189.65 s at 14.3 m (19 steps), closing known from 190.15 s (10.1 m, 8 m/s), danger from 190.32 s: spoken **1.2 s earlier** ("cyclist approaching at 11:45", 9.5 m), lateral −1.9 m: no beeps. The remaining gap is the detection: the rider is first seen ≤ 14 m out, with a closing speed after 0.45 s (`peopleMotionMinSeconds`); a second cyclist of a group is held back by the 5 s label gap (`LABEL_COOLDOWN_S`) unless both are danger in the same frame ("cyclist approaching at 11:45 and 12", review 4's window).
3. **Beeps only on a real collision course:** `beepLateralM` = **0.9 m** (lane half 0.6 + body): `|lateral|` for a person who stands or whose motion is unknown, the predicted `|lateral + lat_vel·T|` at the meeting for a measured mover (`_on_collision_course`, `T ≤ courseMaxSeconds`), and `stepsTo ≤ tones.maxSteps` (5, unchanged). Removed: v26.1.12's "unknown motion within 5 steps / 3 m" and "approaching within 5 steps / 3 m"; `movingCollisionHalfWidthM` (1.5) and `unknownMotionBeepSteps` are gone. **No lateral threshold separates the beep verdicts** (see open items): ✓ beeps at 2.4 / 2.4 / 2.0 / 1.9 / 2.6 m and ⊘ beeps at 3.0 / 2.1 / 1.2–1.4 / 1.9 m. **Review 5's 90.8 case** (lateral 2.1 m, 5 steps) is now spoken at 5 steps ("person approaching at 12:45 in 5") and no longer beeps.
4. **Context beside the path:** `contextMaxLateralM` 3.0 → **2.5 m**, plus `contextNearSteps` 3 / `contextNearLateralM` 3.0 (Δ, the plan's "combined rule"). The laterals of the context entries of reviews 4–6: ✓ at 1.2, 1.6, 1.9, 1.9, 2.2, 2.3, 2.4, 2.9 (59.2 s, 2.6 steps) and 2.9 (448.99 s, 3.8 steps); ⊘ at 2.9 (132.3 s, 7.8 steps) and 2.86 (179.5 s, 3.7 steps). Lateral alone cannot separate them; 179.5 s (3.7 steps) and 448.99 s (3.8 steps) cannot be separated by lateral and steps either. The rule keeps 59.2 s, removes both ⊘ entries and **loses 448.99 s** (a ✓).
5. **Ego speed for the motion states:** `_robust_speed`: the median of the last `egoMedianSeconds` = 3 s of the cadence-based speed (also for `_cross_velocity`). **374.0 s (track 11195):** the "spike" is not momentary: the cadence estimate flips between 1.45–1.5 Hz (1.1 m/s) and 2.3–2.8 Hz (1.7–2.07 m/s, a harmonic) in runs of 2–6 s (360–378 s: 1.1 / 2.0 / 1.1 / 2.0 / 1.1 / 1.8–2.07 / 1.1 / 2.4 / 1.3 m/s), 368.5–374.0 s all in the high mode; the median of 3 s therefore sits at ~1.95 m/s until about 375.5 s. State of 11195 with the change: closing 1.4–1.7 m/s, **never "standing"** (v26.1.12: standing at 374.0 s), unknown (plain phrase "person at 12:30 in 6" at 375.17 s) until the median has left the high mode, **approaching from 375.67 s**; in the review 4 window run (cold, no ego history) "person approaching at 12:15 in 10" at 374.0 s. The cause is the cadence harmonic (open item), not the speed noise.

**Result on 4929 0–450 s** (Lab run `70e334e9a444`, GPU; v26.1.12 = run `36d9d120d801` on the CPU, depth values differ slightly, `0–450 s` events of the run compared):

| | v26.1.12 | v26.1.13 |
|---|---|---|
| speech | 35 | **33** |
| beep episodes / tones | 11 / 52 | **1 / 2** |

Speech before → after: the review-6 ⊘ phrases (78.2, 90.5 "person approaching at 1"; 132.3, 179.5 obstacles; 180.7 "person approaching at 1:15"; 203.8 "person approaching at 12:45") are gone or replaced; the people phrases now carry the distance and come at 5–10 steps: 30.5 **person moving away at 11:45 in 7**; 76.5 **person approaching at 12:15 in 9** (the added entry); 90.7 **person approaching at 12:45 in 5**; 108.5 **person moving away at 12:15 in 10**; 202.7 **person approaching at 12:30 in 9** (203.8: 1.2 s earlier, with the distance); 291.0 **person moving away at 11:45 in 10** (292.7's "standing"); 356.7 **person at 11:30 in 5**; 375.2 **person at 12:30 in 6** (374.0's person, no longer "standing"); riders: 190.3 **cyclist approaching at 11:45** (191.5), 443.65 **cyclist approaching at 12** (445.3); new context: 150.3 **obstacle at 1:45 in 3** and 188.98 **obstacle at 1:45 in 2** (the people dangers beside the path that held the context back are gone), 357.8 **pole at 1:30 in 2**. Gone for a decision: 352.7 / 366.5 phrases under 5 steps, 374.0 standing, 448.99 obstacle at 2.9 m, 48.5 "person at 12:45 in 5" (lateral 2.6–2.8 m flickering around the zone limit). Beeps before: 48.8, 78.2, 90.5, 91.1, 92.1, 180.7, 191.5, 203.8, 366.5, 376.0, 445.65; after: **445.65 beeps · cyclist at 11:45 · 4 steps** only (the cyclist, lateral −0.6 m).

**What each review-6 entry now produces** (fixture window run, `tests/test_collision_v26113.py`):
- ⊘ (10): all gone. 78.2 and 90.5 "person approaching at 1" → nothing at 78 s; the person of 90.5 s is announced at 9 steps in the fixture run (88.8 s, "person approaching at 12:30 in 9"), at 5 steps in the Lab run (90.7 s, track 2026 appears at 7 steps and is inside the window for 0.5 s); 132.3 / 179.5 obstacles → nothing; 180.7 person (phrase + beeps) → nothing; 191.5 beeps → none (the phrase is 190.3 s); 203.8 phrase → **202.66 s "person approaching at 12:30 in 8"**, no beeps; 203.8 and 376.0 beeps → none.
- Added: 76.6 "person approaching at 12:15 in 9" → produced at 76.49 s. 111.6 "person moving away at 12:30 in 8" (track 2481, lateral 2.4–2.7 m, motion unknown, reaching 3.0 m after two frames) → **not produced**: "person moving away at 12:15 in 9" is spoken at 108.5 s (another person at the same place, track 2137) and the 5 s label gap holds the second one back; the first confirmation of 2481 needs two frames inside the zone.
- Noted ✓: 191.5 cyclist → 1.2 s earlier, no distance (190.3 s); 374.0 → see item 5; 445.3 → 1.7 s earlier (443.65 s), clock fixed (item 2).
- **✓ entries (36):** **22 still produced** (same text pattern ±1.5 s); the 14 that are not are listed in the first open item below.

**Δ / open items:**
- **The ✓ person beeps are lost (6 of the 7 ✓ beeps).** The user ticked beeps at lateral 2.4 (48.8, 78.2, 90.5 s), 2.0 (91.1), 1.9 (92.1) and 2.6 m (366.5 s) and marked beeps at 3.0 (180.7), 2.1 (376.0), 1.2–1.4 (203.8, unknown motion, short tracks) and 1.9 m (cyclist 191.5, passing). Nothing separates them by lateral (376.0 s at 2.1 m diverging, lateral velocity +0.2, against 78.2 s at 2.4 m converging at 0.3 m/s, and 48.8 s at 2.4 m converging at 0.7 m/s). A candidate if the user wants some of them back: a person measured approaching within 5 steps whose lateral is ≤ 2.6 m **and decreasing**; not built (it is a rule nobody has reviewed). Of the 36 ✓: the 6 beeps, 366.5 phrase (3 steps), 352.7 (1.4 steps), the 2 cyclists (replaced by earlier phrases), 292.7 (replaced by 291.0), 48.5, 357.0 (thin notice, crowd), 448.99 are not produced.
- **Cadence harmonic.** The cadence flips between ~1.5 and ~2.5–2.8 Hz (item 5); fixing it (the step rate at 2.7 Hz is not walking) would help every motion state; a median cannot.
- **More context phrases** (150.3, 188.98 s): fewer dangers hold the context back, nothing was judged on them.
- **Track hand-off of fast movers** (13358 → 13381): a new track has no motion for 0.45 s; matching a fast mover by its extrapolated position would announce even earlier.
- **GPU vs CPU:** the Lab run on the GPU differs slightly from the CPU-derived fixture run in 2 phrases (88.8 s / 405.3 s "person approaching …" are in the fixture run only).
- The v26.1.12 test expectations changed where a decision moves them: `test_collision.py` (people zone, group / re-announcement phrases now with the distance), `test_collision_v26111.py` (collision course at 0.9 m, receding person beside the path is spoken, phrase strings), `test_collision_v26112.py` (unknown-motion / arm's-length beeps replaced by the v26.1.13 behaviour, 76.5 and 90.8 s of review 5: speech with the distance, no beeps), regression: review 2 (start summary leads with the nearest obstacle "10:45", the person at 46–49 s is tracked but not spoken: 4.7 steps when it reaches the zone, context lateral invariant), review 3 (118.66 s memory-less person, 47.5 "person at 1 in 4" under 5 steps), review 4 (`R4_BEYOND_REACH` without 190.5 / 371.5 / 462.2, `R4_KEPT` without 48.5 / 366.5 / 445.3, the cyclist and 374 s tests, people with distance / riders without).

**Beep rule (b), evaluated and not adopted (coordinator request after the first review).** Candidate: a person/animal measured `approaching` (3 s median ego speed), within 5 steps, |lateral| ≤ `beepApproachLateralM`, and converging on the path axis (heading-corrected linear fit of the lateral position over the last 1 s, ≥ `beepConvergeMps`), in addition to the 0.9 m rule; riders and vehicles unchanged. Built, run on the review 6 fixture window over a grid, then removed (no config keys, no code left). The convergence rate is noisy frame to frame (the same track swings −0.6 … +1.1 m/s) and close people are clipped at the image bottom, which clears their history (convergence unknown below ~3 steps). Per entry (lateral m / convergence m/s / state at the beep, approaching = measured toward us):
| entry | verdict | lateral | convergence | state |
|---|---|---|---|---|
| 48.8 person 12:30 | ✓ | 1.0–1.4 | 1.1 → −0.04 | standing / unknown (not approaching) |
| 78.2 person 1:30 | ✓ | 2.4 → 1.7 | 0.7 (5.5 steps) → −0.2 (≤ 4 steps) | approaching |
| 90.5 person 1:15 (1890) | ✓ | 2.4–2.5 | 0.4, 1.1, 1.5 | approaching |
| 91.1 person 1:30 (2026) | ✓ | 2.0–2.3 | 0.3, 0.06, unknown | approaching |
| 92.1 person 1:15 | ✓ | 1.9–2.1 | unknown (clipped) | approaching |
| 366.5 person 1:45 | ✓ | 2.5–2.9 | 1.4 → −0.1 | moving away |
| 445.65 cyclist | ✓ | 0.6–0.8 | 0.04, 0.8 | (a) keeps it |
| 180.7 person 1:30 | ⊘ | 3.0–3.6 | −0.5 … unknown | approaching |
| 191.5 cyclist | ⊘ | 1.9 | 0.8 | rider: only (a) |
| 203.8 person (4984) | ⊘ | 1.6–1.9 | 0.27, 0.37, 0.66, 0.95, 0.76 | approaching |
| 376.0 person (11195) | ⊘ | 2.0–2.4 | 0.09, **1.06**, 0.97 | approaching |
Review 4 / 5 ✓ person beeps are at 6–8 steps or 1–2 steps (nothing within 5 steps to test). Grid on the review 6 window (beep episodes in 0–452 s; rule (a) alone = 1): lateral 2.0: 2 episodes for convergence 0.15–0.5 (brings back ⊘ 203.8), 1 for ≥ 0.8; lateral 2.6: **4 episodes** for 0.15–0.5 (✓ 90.5 and 92.1 back, but also ⊘ 203.8 and ⊘ 376.0), 3 for 0.8 (90.8 ✓, ⊘ 376.0), **1** for ≥ 1.1 (only the cyclist). The ⊘ 203.8 person converges at 0.3–0.95 m/s at 1.8 m, the ✓ 90.5 person at 0.4–1.5 m/s at 2.4 m, the ⊘ 376.0 person reaches 1.06: every setting that returns a ✓ beep returns a ⊘ one, and a lower lateral limit does not help because the ⊘ is the *closer* one. **Decision: keep the 0.9 m rule** (1 beep episode on 0–450 s, the ticked cyclist). The ✓ person beeps stay lost; if the user wants them back at the price of the 203.8 / 376.0 beeps, the knob is `beepLateralM`-style widening (not built).

**Tests:** **438 passed, 6 skipped** (398 passed, 6 skipped before); `tests/test_collision_v26113.py` (26 test functions, 39 cases: one or more per rule and one per review-6 entry on `4929_review6`), browser E2E (`tests/e2e/run.sh`): **40 passed** (no JS changed).

### v26.1.13 follow-up — a soft proximity sound for approaching people (plan [`plans/v26.1.13-followup-proximity.md`](plans/v26.1.13-followup-proximity.md))
The user answered the beep question above with option (c): **two sounds**, the parking beeps keep meaning "collision course", a softer, different one means "a person is close by and coming towards you". Done on the current version: **no bump** (`RnD/VERSION` and `collision.json` stay `v26.1.13`, no Lab wipe); the run `70e334e9a444` (never reviewed) was re-scored in place and stays reviewable. The plan was written as `v26.1.14` and renamed.

1. **Rule** (`_assign_role`, `_Item.proximity`; no role, so speech, context and the beeps are untouched): a person or animal (not riders / vehicles) that is measured **approaching** (`approaching`, i.e. not unknown, standing, receding or sideways), in the walking zone, within `proximitySteps` **5** and |lateral| ≤ `proximityLateralM` **2.6** m, and **not** on a collision course; confirmed for `confirmFrames` frames (track counter `prox_run`), cleared while we stand still and during warm-up. Spoken and soft at once (4.5–5 steps) is allowed: a phrase and a sound are different channels.
2. **Sound** (`tones.proximity`): **440 Hz** sine (collision: 880), **gain 0.25** (collision peak 0.5, so 50 %), attack 40 ms (collision 5 ms), a **double chirp** (2 × 0.12 s, 0.1 s apart) every **1.2 s**, a fixed rhythm that does not encode distance. Pan from the item as for the beeps.
3. **Switching:** a separate soft stream (nearest such person, 0.5 s hold for a lost track) runs next to the collision stream; while the collision stream is active (held tracks included) soft tones are dropped, so the two never play at once; a track turning into a collision course simply stops being `proximity`. Episodes per kind and track: `type: "beeps"`, `kind: "proximity"`, text `soft · person at 1:30 · 4→2 steps`. Every `tone` / `beeps` event carries `kind` (`collision` | `proximity`); `_tone_events` keeps its old call shape (the proximity stream is an optional fourth argument).
4. **Lab:** `audio.js` plays the sound from the event (`frequencyHz`, `gain` default 0.5, `chirp`); the speech code is untouched. The review panel labels a proximity episode `🔉 soft` (row `data-kind="proximity"`), verdicts work as for beeps (⊘ silences its tones in the preview); the Beeps checkbox covers both kinds; the audio log entry has `kind` and `gain`.

**Result on 4929 0–450 s** (Lab run `70e334e9a444`, re-scored in place; speech unchanged, 33): **1 collision episode** (445.7 s, cyclist at 11:45, 2 tones, as in v26.1.13) and **5 proximity episodes** (5 soft tones): 78.2 s (track 1742, "person at 1"), 90.7 s (1:15), 92.0 s (1:15), 204.0 s (12:45), 376.0 s (1).

**Review-6 beep entries now** (fixture run; `tests/test_collision_proximity.py`):
| entry | verdict | produces |
|---|---|---|
| 48.8 person 12:30 | ✓ | nothing (standing / unknown motion, not measured approaching) |
| 78.2 person 1:30 | ✓ | soft at 78.2 s, clock 1 (a different clock) |
| 90.5 person 1:15 | ✓ | soft at 90.7 s, 1:15 |
| 91.1 person 1:30 | ✓ | soft at 90.7 s (1:15) and 92.0 s |
| 92.1 person 1:15 | ✓ | soft at 92.0 s, 1:15 |
| 366.5 person 1:45 | ✓ | nothing (moving away, short track) |
| 445.65 cyclist | ✓ | collision beeps (unchanged) |
| 180.7 person 1:30 | ⊘ | nothing (3.0–3.6 m, outside the zone) |
| 191.5 cyclist | ⊘ | nothing (riders never get it) |
| 203.8 person | ⊘ | soft at 203.8 s (12:45, track 4984): the accepted trade-off of choosing (c) |
| 376.0 person | ⊘ | soft at 376.0 s (clock 1, track 11195): same |

**Δ / open items:** the two ⊘ person sounds (203.8, 376.0) are the price of (c) and will show up in the next review as soft episodes to judge; the soft sound is not played when we stand still (only collisions are); the sound parameters (440 Hz, 0.25, 1.2 s) are a first guess to be judged by ear; the 78.2 / 91.1 s ticks are matched by time and person only (clock differs by a quarter or two); soft episodes last one or two chirps (0.3–1.5 s) because the person is inside the 5 steps for a second or two.

**Tests:** **455 passed, 6 skipped** (438 before); new `tests/test_collision_proximity.py`, `tests/test_collision.py` (event keys) and the run helpers of `test_collision_regression.py` / the lost-ticks list of `test_collision_v26113.py` adapted; browser E2E (`tests/e2e/run.sh`): **41 passed** (the new `test_two_distinct_sounds_are_scheduled_and_the_review_panel_shows_the_kind` included).

### v26.1.13 follow-up — re-analysing a range that was already analysed (same version, no wipe)
The user pressed Analyse and saw no progress: run ids come from the request, the POST matched a finished run, and the UI silently loaded it. `POST /api/runs` now marks a reused finished run `"reused": true` (response only) and accepts `"force": true` to re-run it from scratch under the same id (reviews untouched); the UI says "already analysed ... Loaded it" with a Re-analyse button, and the Analyse button is re-enabled on every path.

### v26.1.13 follow-up — stuck speech engine notice (same version, no wipe)
On the user's Mac, Chrome's speech engine stayed stuck for the whole browser session (every utterance `speaking` but no `onstart`, reload useless, only Cmd+Q fixed it). The Lab now counts consecutive utterances that never started (watchdog firings) and, at 2, logs `speech-stuck` and shows a dismissable notice in the Audio panel with a per-platform "quit and reopen the browser" hint; any `onstart` clears it. Speech logic unchanged (CONTRACTS §12.2).

## v26.1.14 — crosswalk enter / exit tones; E2E on the renamed footage (plan [`plans/v26.1.14.md`](plans/v26.1.14.md), fixture `chest0002_crosswalk`)
The user asked for a warning when stepping into and out of a crosswalk ("a deeper, longer tone when stepping into it, a double deeper tone when stepping out") and for the E2E tests to be updated: the footage was renamed (`Chest-center-0001…0008`, `Head-center-0001…0011`; 4928 / 4929 are gone, 4929 is `Chest-center-0002`, same frames), so the suite failed with 422 "Unknown recording". No review existed, so no review fixtures were saved; before the bump the Chest runs were mined instead (below). **Note:** the Lab watches `RnD/VERSION` and wipes runs the moment it changes (it wiped the four runs while the unit tests were still running), so the fixture had to be, and was, saved first.

**Decisions** (the plan's three, as built):
1. **Crosswalk state** (`_CrosswalkTracker`, `config.crosswalk`): the share of crosswalk-class cells in `surfaces.seedBox` (bottom centre, under the feet). **In:** share ≥ **0.3** for **0.5 s** without a break, never while the user stands still. **Out:** share ≤ **0.15** for **0.7 s** without a break. The optional `under_last` support was **not** used (the box under the feet already excludes a crosswalk merely seen ahead, and the surface-evidence logic stays untouched).
2. **Sounds** (`tones.crosswalk`, kinds `crosswalk-enter` / `crosswalk-exit`, a `tone` event plus a `beeps` episode each, role `feature`): **330 Hz** (collision 880, proximity 440), gain **0.5** (the collision peak). In: **one tone of 0.6 s**. Out: **two tones of 0.2 s, 0.12 s apart** ("double deeper tone" read as the deep tone twice). Overlap with a collision / proximity tone: never dropped, shifted later by at most **0.3 s**. The speech phrase "crosswalk at 12 in N" is unchanged.
3. **Lab:** `audio.js` already plays a tone from the event fields (`frequencyHz`, `durationSeconds`, `gain`, `chirp`), so only its doc comment changed; the speech code is untouched. The review panel shows `🔊 tone` rows with `⇥ crosswalk in · one deep tone` / `⇤ crosswalk out · two deep tones` (row `data-kind` = the event kind) with ✓ ✗ ⊘; the Beeps checkbox covers them.
4. **E2E:** one source of truth in `tests/e2e/conftest.py`: `HACKEYE_E2E_RECORDING` (default `Chest-center-0002`, ≥ 125 s: the session run analyses its 0–120 s, which hold two crossings) and `HACKEYE_E2E_SHORT_RECORDING` (default `Chest-center-0005`, 88 s); a missing recording stops the session with a clear message, missing proxies are built first, `run.sh` passes the variables on. Durations come from the API (`clock()` mirrors the Lab's time format), so the range and add-form assertions that hard-coded 3.3 s / 51:33 follow the recording. **Δ to the plan:** the long one is not a short Chest recording: the windowing and review tests need > 90 s of analysed range, and `Chest-center-0002` has a ready proxy and is the 4929 footage the tests were written for. The short recording is longer than the old 3 s clip, so the resolution test analyses only 0–6 s (a full 88 s run at 576p timed out next to the training job). New E2E tests: crosswalk sounds scheduled (one 330 Hz oscillator, then two 0.32 s apart, deeper than 440 Hz, panel rows and kinds, Beeps checkbox), ⊘ silences, the run's own tones alternate in / out and one plays during playback. A new page hook `window.__osc` records oscillator starts.

**Thresholds from the data** (crosswalk share of the seed box per analysed frame; runs `341fd5511f4d` = Chest-center-0002 0–1062 s and `9a270e9a4328` = Chest-center-0001 0–532 s, 6 fps, before the wipe):
- Share segments (any share > 0.02, gaps < 1 s merged): **22** in Chest-0002 (the first nine are the review-6 footage 0–452 s) and **11** in Chest-0001. Of these **30 are real crossings** and **3 are flickers** (0.3 s or two frames: 354.2 s, 86.3 s, 321.3 s).
- Most crossings are short: **2.0–3.5 s** of share (narrow crosswalks over side streets and slip lanes, 3–5 m at walking pace); only 40.7–49.3 s (Chest-0002) and 61.0–69.7 s (Chest-0001) are 8–9 s. The plan expected 4–20 s; the data says 2–9 s, so `enterSeconds` / `exitSeconds` stay short.
- Parameter scan (enter share × hold, exit share × hold) over both runs, pairs found / expected 21 + 9: **enter 0.3, 0.5 s → 21 + 9 pairs, 0 false triggers**, durations 2.0–9.0 s. Enter 0.4 with a 0.67 s hold loses 3 crossings (19 + 8); **enter 0.5 / 0.5 s loses 9 of 30** (7 + 2: crossings whose share peaks at only 0.48–0.57 never hold 0.5), so 0.5 is too strict; enter 0.3 with a 0.33 s hold finds the same 21 + 9 but the flickers (< 0.33 s) are then only just rejected, so 0.5 s was kept. The exit level hardly matters (0.05 / 0.15, 0.5 / 0.7 s give the same pairs within 0.2 s); 0.15 / 0.7 s was chosen so a gap between stripes (≤ 0.5 s at 0 share) does not end a crossing.
- The real pipeline (stationary state included) gives the same pairs: **`4929_review6` 0–452 s: 8 pairs** (41.3–50.3, 62.0–64.8, 142.7–145.5, 155.3–157.8, 219.7–222.2, 234.7–236.7, 392.2–394.9, 404.7–407.3; the 354.2 s flicker none), the saved **`chest0002_crosswalk`** windows **11 pairs** (2.5–9.0 s), the verification run **6 pairs**.

**Fixture `tests/fixtures/chest0002_crosswalk.{json,npz}`** (6.9 MB, from run `341fd5511f4d`): six windows 36–66, 136–160, 350–358 (the flicker), 384–410, 580–590, 1034–1056 s with grids, times, 24 Hz motion and DA2 depth (float16, two mantissa bits cleared), run cold by `_run_windows`; the crosswalk rule needs only the grids and the stationary flag.

**Verification** (Lab run `1b12ee4e9cf8`, `Chest-center-0001` **150–450 s**, 736p, DA2, 6 fps, model `…-1280`, GPU, no review to anchor on): **6 enter / exit pairs**, 176.0 → 178.8, 189.6 → 192.3, 261.2 → 263.7, 277.7 → 279.3, 358.0 → 360.7, 371.5 → 374.2 s: exactly the six crosswalk-share segments of that window (175.3, 189.0, 260.3, 276.0, 357.3, 370.7 s; the enter tone comes 0.65–1.65 s after the first crosswalk pixels under the feet, the exit tone 0.8–1.0 s after the last); the spoken "crosswalk at … in N" phrase comes 7.7–9.0 s before each enter (168.3, 181.5, 252.7, 268.7, 350.0, 363.3 s) and is unchanged. No tone overlaps a collision tone in this window (0 collision, 4 proximity tones).

**Δ / open items:** crossing durations are 2–3 s for most crossings, so the "in" and "out" tones come within ~2.5 s of each other; the user may want to judge by ear whether the 0.6 s "in" tone is too long there. The tone is emitted 0.5 s (in) / 0.7 s (out) after the first / last crosswalk pixels under the feet; it cannot be earlier without a prediction. A crosswalk drawn across a wide road with a median or faded stripes can split into two crossings (the share must stay ≤ 0.15 for 0.7 s). The Head recordings were not mined (the head mount's seed box sees farther ahead). Sound parameters (330 Hz, 0.6 s, 2 × 0.2 s) are a first choice to be judged by ear.

**Tests:** unit **472 passed, 6 skipped** (455 before; new `tests/test_collision_crosswalk.py`, 17 tests, and the `tones()` helper of `test_collision.py` ignores crosswalk kinds); browser E2E (`tests/e2e/run.sh`): **48 passed** (4 new crosswalk tests, the recording-length-dependent assertions adapted; the first run on the renamed footage had 2 failures that were fixed: an overly broad "no tone" assertion in a new test and the 88 s resolution run).

**v26.1.14 follow-up — ETA on the analyse progress bar** (user: "ETA on the analyse progress bar"). Client only (`lab/static/js/eta.js`, used by `watchRun`; no server change, no bump, no Lab wipe): a 60 s sliding-window rate (average since `createdAt` when the page is opened mid-run), EMA-smoothed and re-based at most every 5 s so the text does not jitter, `estimating…` early, `stalled?` after 60 s without progress; the Runs list tag and the Analyse tooltip show it too. Tests: `tests/e2e/test_eta.py` (formatter, tracker states, a real run).

## v26.1.15 — review 7: speech on time (player queue), people warm-up, no start silence (plan [`plans/v26.1.15.md`](plans/v26.1.15.md), fixture `chest0004_review7`)
**Review 7** (run `180acf11eedb`, Chest-center-0004, 0–454 s, 736p, DA2, CPU, collision v26.1.14, reviewed up to 7.8 s): 4 ✓, 1 ⊘, 1 added. At 2.0 s the user added "Person static at 12 in 9" ("Danger overlaps other notifications … it waits for previous speech to finish talking. This is a no-go: if speech is to start out of time, don't.") and removed the 3.2 s "person approaching at 12:15 in 8" ("same person/persons at 2.0"). Then, via the coordinator: notifications must be able to start at t = 0 of the analysed range, not after a first-second warm-up. **Version:** the user chose the **bump** (v26.1.15), so the Lab wiped the runs and the review; the fixture was saved first and runs `180acf11eedb`, `341fd5511f4d`, `1b12ee4e9cf8` were mined offline before `RnD/VERSION` was written (no in-place re-scores).

**Diagnosis.** Tracks 28 / 44 (two persons) are first detected at **0.17 / 0.33 s** at 13 steps, become dangers (≤ 10 steps) at **1.84 s** and were held by `_motion_pending` (1.5 s) and said at 3.2 s; the ego speed was 0.59 m/s at 2.0 s and 1.28 at 3.2 s (the 3 s median still ramping), so a standing person read "approaching". In the browser every phrase went to `speechSynthesis`, which queues it behind whatever is still talking: the phrases before it took ~3 s to say.

**Decisions** (the plan's four, plus the three added during the work; deviations marked **Δ**):
1. **Player queue** (`audio.js`, `AudioEngine`): one utterance at a time is handed to `speechSynthesis`. Priority `final 5 > danger 4 > feature / thin 3 > surface 2 > context 1`; a phrase of higher priority than the one speaking cancels it and speaks at once (`cancelNow("preempt")`, after 60 ms on Android only), equal or lower waits (best first, then oldest). A waiting phrase that cannot start within `SPEECH_LATE_S` = **1.0 s of media time** of its event time is dropped. Logged: audio log `speech-preempted` {text, by, started} and `speech-dropped-late` {text, lateS}, the same two in the client log. "Hear review edits" phrases use the same speech list and so the same queue. **Hard-won behaviour kept:** the system voice rule, the pronunciation map, the prime, `unstick()` before each handed phrase (not after our own preempt cancel), the watchdog (1.5 s, one retry, voice drop) and the stuck notice (2 consecutive) are unchanged; a preempted utterance is *retired* before the cancel (its events end nothing, the watchdog is settled, `noteNoStart` is never called), and an utterance cut off before its `onstart` goes back to the queue. The "Test speech" button still speaks directly in the click. **Δ** (not in the plan, needed for safety of the queue): (a) every phrase of one tick window is queued (before, only one of them was kept); (b) an utterance the engine silently lost (`speechSynthesis` idle for 500 ms after `speak()`, no end event: `utt-lost`) or one that never ends (4 s + 150 ms per character: `utt-hung`, cancelled) is let go, otherwise one missing `onend` (WebKit has done this) would block every later phrase; (c) the E2E `HOOKS` stub now reports `onstart` / `onend` (it never did), because the queue waits for the end of each phrase.
2. **No motion wait while the ego speed is not settled** (`_Item.ego_settled`, `SpeechPolicy._motion_pending`). *Settled* = the history of the robust ego speed is unbroken for the full `egoMedianSeconds` (3 s); a measured standing user is settled at once; a gap in the ego speed restarts it. A person gets the plain phrase immediately.
3. **Motion words need a settled ego speed** (`SpeechPolicy._kind`): standing / stopped, moving away, approaching (person) only when settled; otherwise the plain phrase. **Δ:** a rider / vehicle `approach` keeps its word without it (it closes at several m/s; review 4 / 6 asked for it as early as possible, and after every stop-and-go the 3 s would delay the warning; the first version without this exception broke 3 cyclist tests). Mid-run, a cadence dropout restarts the history: three phrases changed for that reason in the mined runs (below).
4. **Review 7 as built:** one person phrase at **2.002 s**, "person at 12:15 in 10" (plain), nothing for them at 3.2 s, no "approaching" in 0–8 s.
5. **No start silence** (added). Every gate on the first seconds of a run, what it guards, how long it delays (config in `common/config/collision.json`, constants in `collision.py`):

| gate | guards | delay | now |
|---|---|---|---|
| `warm` (`WARMUP_S` 1.5 s): danger / feature roles forced to `none`, proximity off | "no distances on a guessed horizon" | 1.5 s | **removed** (horizon = mean of the raw estimates so far, else the mount / body preset) |
| `MIN_TRACK_AGE_S` 0.5 s (`settled`) | single-frame flicker | 0.5 s | **not in the first `WARMUP_S`**; later unchanged |
| `confirmFrames` 2 | flicker | 0.33 s (0.17 s to the 2nd frame at 6 fps) | **kept** (the minimum) |
| depth anchor `initialAnchorMinFrames` 3 plane fits | depth scale | 0.33–0.5 s | kept (the ground-geometry distance with the body / mount camera height is used until then, as before); not changed to 1: `test_collision_body` / `_depth_initial` define 3 and a one-fit median is noisy |
| cadence (step rate) 2.4 s, then the 3 s median | ego speed, motion states | 2.4 s + 3 s | kept; until settled only plain phrases (decision 3), no motion wait (decision 2) |
| start summary `summaryHoldSeconds` 0.5 s | one grouped phrase for the first view | 0.5 s, context only | kept (the user ticked that grouped phrase; context is not a danger) |
| `globalMinGapSeconds` 2.5 s | context / surface chatter | up to 2.5 s | kept |
| `priorityMinGapSeconds` 1.0 s | danger / feature chatter | up to 1.0 s | **a phrase with a danger in it is no longer delayed by an earlier feature / context phrase** (only by an earlier danger / final); review 7: the person was held 0.17 s behind "pole at 11:30 in 8" (1.17 s) and then lost to a role flicker until 2.67 s |
| `dangerSteps` / `movingDangerSteps` 10, `peopleSpeakMinSteps` 4.5 | reach | geometry | kept: the two persons are 13 steps away until 1.8 s, so they cannot be said "within ~0.35 s of the first detection"; they are said at the first confirmed frame inside 10 steps |

**Review 7, 0–8 s, before → after** (events at run start reproduce exactly from the fixture and from a fresh Lab run of 0–10 s, verified below): before (v26.1.14): 0.67 "building at 1:15 in 2, obstacle at 12:45 in 2", 0.83 "pole at 11:45 in 9", 3.17 "person approaching at 12:15 in 8", 6.01 beeps person at 12 · 5 steps, 7.84 "vegetation at 12 in 9". After: **0.17 "obstacle at 12:30 in 2" (role final) + beeps (2 steps)**, **1.17 "pole at 11:30 in 8"**, **2.00 "person at 12:15 in 10"**, 6.01 beeps person at 12 · 5 steps (kept), **6.17 "building at 1:30 in 2"**, 7.84 "vegetation at 12 in 9" (kept). The two ✓ context entries of the opening changed: the obstacle 2–3 steps ahead in the lane is a danger (final, beeps) as soon as it is confirmed, and the building, which the 2.5 s global gap pushed behind it, comes at 6.17 s (it was in the first summary before). Judge by ear.

**Mined before the wipe** (new code on the stored grids / motion / depth vs the stored v26.1.14 events; the full-length runs):
- `180acf11eedb` (Chest-0004, 0–454 s): speech **79 → 82**, beeps episodes 41 → 42. Besides the opening above: "building at 1:15 in 2, obstacle at 1 in 2" 54.50 → "building at 1:30 in 2, obstacle at 1 in 2" 54.67; "person moving away at 12 in 10" 98.16 → 97.16; new "vehicle approaching at 11:45" 52.17 and "vehicle approaching at 12:15" 234.0 (not investigated; most likely phrases the old feature gap held back).
- `341fd5511f4d` (Chest-0002, 0–1062 s): speech **74 → 75**, beeps 55 → 55, first 10 s unchanged (0.67 "obstacle at 11:15 in 5", 3.17 "building at 12:45 in 4"). Mid-run: "cyclist approaching at 11:45" 490.16 / 906.49 → "cyclist approaching at 12" 488.99 / 905.16 (earlier, a different clock quarter); "person approaching at 12:45 in 7" 785.66 and "person moving away at 11:45 in 5" 915.83 became plain "person at …" (the ego speed was not settled there: a cadence dropout); new "person approaching at 12:45 in 5" at 960.34.
- `1b12ee4e9cf8` (Chest-0001, 0–532 s): speech **23 → 23**, beeps 15 → 15, identical.

**Regression fixtures** (cold windows, so each window start now speaks at once; `4929_review6`, the full 0–452 s run from its start, is **identical** to v26.1.14: 56 / 56 events): review 1 w1 (14 s) "building at 1 in 2", "pole at 12:15 in 9", "obstacle at 12:30 in 6" → "pole at 12 in 8", "obstacle at 12:45 in 5"; w2 "pole at 12 in 9" 0.65 → 0.32 s plus "obstacle at 12 in 9"; review 2 w1 "pole at 12 in 15", "building at 1:45 in 2" → "person at 11:45 in 8, pole at 12 in 13" at 0.32 s, building 0.34 s earlier; w2 "obstacle at 2 in 2" 2.5 s earlier plus "person approaching at 12:15 in 10"; w4 "person at 12:30 in 5" 1.5 s earlier, "obstacle at 12:30 in 4" → "obstacle at 2 in 3"; review 3 w1 "poles at 11:30 and 12 in 5" + "crosswalk at 12 in 13" → one group at 0.33 s "obstacle at 12 in 6, crosswalk at 12 in 5, pole at 11:30 in 5"; w3 starts with "pole at 12 in 8, poles at 11:30 and 11:45 in 8" (0.32 s) and says "person at 12 in 9" instead of "person approaching at 12 in 8" (unsettled start); review 4 w0 (20 s): "pole at 12 in 5, pole at 11:45 in 7" at 0.35 s, "building at 1:15 in 3" 23.15, "obstacle at 1:15 in 2" 25.65, and "person standing at 11:45 in 10" at 28.99 (the user's ✓ 28.0 s "person at 11:45 in 11" is outside the 10 steps and stays out; the person walks into reach one second later); w5 the person beeps at 352.35 instead of 354.31 (cold window; the person is in view at the window start); review 5 w0 (0–110 s) three additions that the feature gap had held back: 39.5 "obstacle at 12 in 5" (the user's ✓ beeps at 39.5), 53.0 "person moving away at 11:45 in 9" (within the user's 10 steps; the ⊘ at 54.7 / 63.5 "too far away, warn at 10 steps max" are about the 12+ step ones and stay silent), 54.0 "pole at 12 in 13"; `chest0002_crosswalk` windows speak 0.3–0.6 s after their start. **Tests adapted (5):** review-4 `R4_KEPT` 354.3 s (tolerance 2.5 s, cold window), `R4_WALKS_INTO_REACH` 28.0 s, review-2 pole regex (a phrase may also carry a person), the crosswalk phrase assertion (the crosswalk may be a later entry of a group), review-5 far movers (said ones must be within 10 steps); version asserts v26.1.14 → v26.1.15; the `_item` / `_rated` helpers set `ego_settled`.

**Fixture `tests/fixtures/chest0004_review7.{json,npz}`** (1.2 MB, from run `180acf11eedb`, saved first): window 0–20 s from the run start (cold start = the run, reproduces its events exactly), grids, 24 Hz motion incl. `resid`, DA2 depth (float16, two mantissa bits cleared), settings, the v26.1.14 system events and the 6 annotations (the added one with the user's note).

**Verification in the Lab** (Lab run `9d8092942c38`, Chest-center-0004 **0–10 s**, 736p, DA2, 6 fps, `…-1280`, **CPU** — a `train_semantic.py` job held 10.4 of 16 GB of the GPU): `v26.1.15`, events exactly the "after" list above (0.17 final + beeps, 1.17, 2.00, 6.01 beeps, 6.17, 7.84).

**Tests:** unit **483 passed, 6 skipped** (472 before; new `tests/test_collision_v26115.py`, 11 tests); browser E2E (`tests/e2e/run.sh`): **56 passed** (51 before; the first run had one failure, in a new test that did not wait for the first phrase to be heard). Five new `test_player_queue_*` tests (a danger preempts a speaking context phrase at once, an equal one waits and nothing is cancelled twice; priority order; a stale queued phrase is dropped with `speech-dropped-late`; three preemptions, also of utterances that never started, trigger no watchdog, no `speech-stuck`, no notice and no unstick cancel; a lost end event does not block the queue).

**Δ / open items:** (1) the persons are 13 steps away for the first 1.8 s: nothing can say them earlier without widening the 10-step reach; (2) the start now has an obstacle "final" with beeps at 0.17 s on a very close object and the building later: by ear; (3) a cadence dropout mid-run restarts the 3 s settle, during which a person gets the plain phrase (mined: 2 phrases in 1062 s); riders / vehicles are exempt; (4) the global 2.5 s gap still lets a context phrase pass a danger only by queueing (the player now cuts it off when a danger comes); (5) `initialAnchorMinFrames` stays 3; (6) the lost / hung guards are timing heuristics (500 ms idle, 4 s + 150 ms/char) tuned on reasoning, not on a device: check the client log for `utt-lost` / `utt-hung` on the iPhone and the Mac.

## v26.1.15 follow-up — camera orientation (landscape / portrait) with camera-side windows (plan [`plans/v26.1.15-followup-orientation.md`](plans/v26.1.15-followup-orientation.md))
A Lab feature on the current version (no bump, no wipe). The user wanted to check detection and behaviour for portrait as well as landscape footage: an **Orientation** select above Resolution, working with the existing Camera side (left / center / right): the full image when it matches the recording name, otherwise a window cut from it, black padding rather than stretching. User answers: the **largest window** that fits, scaled evenly to the resolution; **real directions** (the lens geometry of the original frame is kept).

**Decisions** (deviations from the plan marked **Δ**):
1. **Window rule** (`profiles.camera_window`): landscape = the full frame (the largest 16:9 window of a 16:9 source is the frame, so landscape left / right equal it and the side only moves the lane; *a choice the user may revisit — the alternative is a shifted full-size window with black padding*). Portrait = the largest 9:16 window, full height: 4K 1215×2160, 2.7K 855×1520; left x0 = 0, center centred, right ends at W. Scaled evenly with `short_side_spec` on the window: at 736p 4K and 2.7K give landscape 1280×736 and portrait 736×1280 (content 720×1280). No upscaling; the only padding is the stride alignment, which the existing letterbox crop removes, so no extra black padding exists with the largest-window rule.
2. **Δ Full-frame storage instead of window coordinates.** The plan stored window-normalised grids and mapped back in `collision.py`. Built instead: the stored grids / masks / depth maps / hazards always span the **full frame** at the same cell size; the window is a column range (portrait: 76 of 240 columns) and the other cells hold class **255 (`NO_DATA`)** (depth NaN). Collision then sees exactly the source lens: bearings, clock, pan, focal, principal point, seed box, horizon prior, lane and ground distances are those of the source with no mapping code, and nothing outside the window can be a surface, item or depth anchor. The only collision change is that the horizon fit treats the window edges as crops (`estimate_horizon(..., bounds)`) and `hazards.json` records `window`. The Lab overlay needs only a dim + frame for the area outside the window (mask, lane, outlines and boxes are already in full-frame coordinates and so fall inside it).
3. **Run identity.** `orientation` and `side` enter the request (and the run id) **only for portrait**; landscape requests and ids are unchanged, so the matched path is untouched. `run.json` gains `orientation`, `side`, `window` (source pixels) and `gridWindow` for every new run. A portrait run's collision pass (re-runs too) uses the run's own side (lane offset), not the recording's current one.
4. **Settings and names.** `orientation` is a per-recording setting next to `cameraSide`. A recording name `<Location>-<side>-<nnnn>` provides defaults for location and side when nothing is saved (Chest-center → chest, center; the body calibration has that location). Δ: this also changes the defaults of unsaved Chest / Head recordings from the legacy mount to the body mode.
5. **Lab view.** Orientation select above Resolution; its resolution labels use the window (`736p · 736×1280`); changing Orientation or side loads the done run of the same range / fps / resolution / model / depth with that window, else the next Analyse makes a new one. The runs list and run badge show `portrait · left`. The area outside the window is dimmed (55%) and framed.
6. Production note: the production resolution 960×540 has a portrait twin, 540×960. Apple/ is untouched.

**Consequence worth knowing (real directions).** The walking lane and the seed box stay straight ahead. A left or right window does not contain them: portrait-left of Chest-center-0004 (0–60 s) has no walking region in any frame, hence no surface, no horizon fit (the preset horizon is used) and few phrases (3 speech, 0 beeps against 11 / 6 for landscape); portrait-center, which contains the seed box, keeps the region (360 / 360 frames).

**Verification** (Chest-center-0004, 0–60 s, 736p, 6 fps, DA2, GPU, `…-1280`, recording settings unchanged: legacy chest mount):
| run | window | tracked objects per class | speech | beeps |
|---|---|---|---|---|
| `4ae66a9dd538` landscape-center (matched) | full 2704×1520 | person 68, pole 246, vehicle 168, building 313, curb 84, crosswalk 7, … | 11 | 6 |
| `d1aa57f5e571` portrait-center | x0 924, 855×1520, cols 82–157 | person 65, pole 117, vehicle 60, building 91, curb 39, crosswalk 0, … | 14 | 9 |
| `8a934dba272c` portrait-left | x0 0, 855×1520, cols 0–75 | person 19, pole 70, vehicle 89, building 138, curb 104, rider 14, crosswalk 12 | 3 | 0 |
Overlay: in both portrait runs every item bbox lies inside the window (center x 0.342–0.658, left x 0.000–0.317); the danger lane (x 0.36–0.64) is straight ahead, so in portrait-left it falls in the dimmed area outside the window.

**Matched path identity.** `collision_pass` on a copy of run `9d8092942c38` (landscape, matched) gives `hazards.json` `9893fbe0ceb5da44…` and `events.json` `9873646292cf5977…`, the same bytes as the stored files; the fixture `chest0004_review7` (collision output hash `dbf69f1a…`) is the golden value of a unit test; a landscape request and run id are unchanged (tests).

**Open items:** (1) items cut by the window edge are not flagged as clipped; (2) left / right portrait windows without the seed box give no surface information (see above), a different seed rule is the user's call; (3) depth runs on the window crop, so DA2 sees a narrower view than the lens has.

## v26.1.16 — sound tuner, directional collision beeps, speech speed; review 8 fixes (plan [`plans/v26.1.16.md`](plans/v26.1.16.md), fixture `chest0004_review8`)
The user asked for a tone tuner in the middle section (pitch low ↔ high, repeat interval, duration), beep types **crosswalk in**, **crosswalk out**, **collision left 9:00–11:45**, **collision center 11:45–12:15**, **collision right 12:15–3:00**, and a **speech speed bar**. Review 8 (run `180acf11eedb`, Chest-center-0004, 0–454 s, collision v26.1.15, reviewed 1–150 s: 41 ✓, 1 ✗, 2 ⊘, 2 added) was made on v26.1.15 and is not part of the request; Opus decided to fix its notes in the same version (flagged in the done-mail). The review file, the export and the data are saved as `tests/fixtures/chest0004_review8.{json,npz}` (9.7 MB, window 0–155 s from the start of the run, grids + 24 Hz motion incl. `resid` + DA2 depth + settings + the 87 v26.1.15 system events + the 46 annotations) **before** the `RnD/VERSION` bump wiped the Lab; the fixture reproduces the stored v26.1.15 speech exactly (32 / 32 phrases).

### A. Sounds
1. **Kinds.** `collision` is split by the item's clock quarter at each tone: **center** 11:45–12:15 (quarters −1…+1), **left** 9:00–11:30 (≤ −2), **right** 12:30–3:00 (≥ +2). The user's list gives the boundaries 11:45 and 12:15 twice; they belong to the center. An episode whose item changes sector switches kind per tone and is split there. **Δ** the crosswalk kinds were `crosswalk-enter` / `-exit` (the plan called them `-in` / `-out` as "existing"): renamed to `crosswalk-in` / `crosswalk-out`; the player and review panel still understand the old names (old runs). `proximity` stays and is tunable like the rest (the user decided to keep it).
2. **Defaults** (all different): center 880 Hz / 80 ms, left 660 Hz, right 1100 Hz, crosswalk-in 330 Hz 600 ms, crosswalk-out 330 Hz 2 × 200 ms with a 120 ms gap, proximity 440 Hz soft double chirp (120 ms, period 1.2 s). In `collision.json` `tones.sounds`; the old `frequencyHz` / `durationSeconds` / `proximity.{frequencyHz,intervalSeconds,durationSeconds}` / crosswalk keys are gone (one place for the numbers).
3. **Profile and API.** One Lab-wide profile in `debug/lab/display/sounds.json` (overrides only, survives version wipes, `lab/sounds.py`, the pattern of `lab/display.py`); `GET` / `PUT` / `DELETE /api/sounds`. Per kind `pitchHz` (150–2000), `durationMs` (20–1500), `intervalS` (0.05–5); global `speechRate` (0.5–2). `intervalS` is the repeat interval at 5 steps for collision kinds (the whole `bySteps` table is scaled by `intervalS / 0.5`, the continuous chunk is not), the gap of crosswalk-out, the period of proximity, unused for crosswalk-in. The collision pass reads the profile.
4. **Tuner (middle section, `#secSounds` in `#main`).** A row per kind (log pitch slider with Hz, duration, interval, ▶ test) and a Speech speed bar with ▶ test. **Live:** pitch, duration, speech speed (the player overrides the event's values by kind; a continuous chunk keeps its length; the speed multiplies the playback rate, clamped 0.5–2). **Re-score:** interval changes show "Apply timing to this run" (re-runs the collision pass). Saved with a 400 ms debounce. All speech guards are untouched (system voice rule, watchdog, stuck notice, priority queue, lateness drop, client-log diagnostics).
5. **Review panel:** "beeps · left · person at 11:30 · 4→2 steps", "⇥ crosswalk in", bell title "Collision beeps (left)".

### B. Review 8
| t (s) | entry | now |
|---|---|---|
| 10.9 | added "Building at 12" | **not produced** (see 6: nothing on this footage is a lane danger at 10.9 s); the memory rule is in (a context-named building would no longer be muted) |
| 27.3 / 28.5 | added "Person at 11:45 in 8" / ⊘ "person at 12:15 in 6" | **27.33 "person at 11:45 in 8"** (the added phrase, word for word); nothing at 28.5 |
| 52.2 | ✗ "vehicle approaching at 11:45" | **silent** (a vehicle needs 2.0 m/s of its own speed, see 8) |
| 107.0 | ⊘ "vegetation at 12 in 2" | **silent** (its beeps stay: 107.0–107.2 center) |

6. **Danger beats notify-once** (world memory entries get `danger`): context, feature and thin phrases are muted by any entry as before; a danger or final is muted only by an earlier danger / final for the object. Consequences on the footage: "pole at 11:45 in 2" (108.7 s, 143.2 s) are now spoken after the feature call; the 35.3 s obstacle of review 2 and the 40.8 s pole of review 3 are called a danger after their context / feature phrase (the tests of v26.1.7 that muted them are changed; this is the opposite of the review-3 "no repeat" complaints, decided by the plan).
   - **The lane and the 11:45–12:15 band (the user asked to verify).** The walking lane is ±0.6 m. Its half-angle is **16.7° at 2 m, 8.5° at 4 m, 4.6° at 7.4 m** (10 steps at 0.7 m), so at 10 steps the lane lies **inside** the center band (±7.5° between the labels 11:45 and 12:15; ±11.25° to the edge of quarter ±1); it equals ±7.5° at **4.56 m (6.5 steps)** (±11.25° at 3.0 m) and is **wider** than the band closer than that. The band is wider than the lane only beyond 4.56 m: at 10 steps (7.0 m) it reaches 0.92 m sideways against 0.6 m. **Decision: the lane test stays.** Counting everything touching the walking region inside 11:45–12:15 within 10 steps as a collision course was run on the 155 s: danger phrases **18 → 32**, collision beep episodes **11 → 16** (new: poles, signs, vegetation, a building at 2 steps), none of them the 10.9 s building; a second experiment (a static thing whose pixels cover lane cells higher up counts as in the lane, 15–100 cells) gave **11 → 23–29** beep episodes (every wall along the sidewalk) and the 10.8 s "building at 12 in 3" only together with them. Both reverted.
   - **The 10.9 s building.** The track the user saw is a wall on the right (2.4–3.3 m sideways, 2.6 steps, role context, along the path) whose contact point jumps to the center for three frames (10.7–11.2 s); the only building in the 12:15–12 band is a second one (11.3 s, 9.6 steps, lateral 0.8 m, one frame), which fails the 2-frame confirmation. Nothing on this footage is a lane danger at 10.9 s, with or without the memory rule. **Not fixed**; open item.
7. **27.3 s person.** Cause: the head turned 9° in one frame (heading 16.3° → 7.2°), the person 5.7 m away moved a full box width in the image, lost its track and was re-born as tracks 978 and 982 (age 0, no motion, confirmation restarting, `settled` after 0.5 s, then the 1.5 s people motion wait): said at 28.5 s. Fix: for **people** the match also tries the previous box moved by the scene's pan (`−Δheading / hfov`) when the pan is ≥ 0.06 of the image per frame (`tracking.panMatchMinShift`; 0.04 and compensating every mover reshuffled the speech of reviews 3–7: track ids, phrases, 4 of 41 ticks). Result: the person is **one track** and said at **27.33 s**. The same hard pan makes the ego speed unsettled for `roles.panSettleSeconds` (1 s; the cadence read 2.09 against 1.2 m/s around 27 s, so the first run of the fix said "person standing at 11:45 in 8"): the phrase is the plain **"person at 11:45 in 8"**, the user's added entry.
8. **52.2 s static vehicle.** The plan's rule is built (`ego_settled` or `own_fast`: `closing − 2.0 ≥ 0.4` for a rider / vehicle), but at 52.2 s the ego speed *is* settled, so it does not touch this case. The vehicle's own speed along the line of sight reads 1.0–3.0 m/s for parked cars in a row (`closing` 1.7–4.1 against a walking speed of 1.27: the depth closing of a big, fragmenting component). **Δ** a vehicle needs `vehicleApproachingMps` **2.0** to be `approach` (leave level 1.4); cyclists keep the person levels (their early warnings of reviews 4 and 6 stay). On the full 454 s run this removes 7 "vehicle approaching" phrases at 160–384 s that were never reviewed (and adds one at 288 s): a car that really approaches closes at 4+ m/s (49.2 s: 6.6–7.3).
9. **107.0 s "vegetation at 12 in 2".** It is a *final* (not a context phrase) for something that was only ever a context item. Rule 9: no context phrase for 2.5 s (`contextAfterDangerSeconds`; the plan said ≈ 3 s: at 3.0 s the ticked 6.17 s "building at 1:30 in 2" was 3 ms inside the window) after a danger / final phrase or a collision-beep **stream** (≥ 2 frames; a single pass-by beep does not count: the same 6.17 s phrase follows the first beep of a passing person at 6.0 s and is ticked); and **Δ** rule 9b: a final for a never-named non-thin static thing that has been a context item, inside that window, is consumed silently (the beeps carry it). Result: 107.0 s is silent; its beeps stay.

**Tests:** unit **557 passed, 6 skipped** (483 before; new `tests/test_collision_v26116.py`, `tests/test_lab_sounds.py`; reviews 1–7 and the crosswalk fixture stay green, with these changes to what they pin: the version, the `collision` / `crosswalk-enter` kinds and `beeps ·` texts, the pitch of the center sector, hard-coded track ids that shift when the 27.3 s person keeps its track (4984 → …, 4798, 11195, 1504, 2147: now looked up), rule 6 (review 2's 35.3 s obstacle and review 3's 40.8 s pole are called a danger after their context / feature phrase; the v26.1.7 "named once" tests say so), the lost-tick list of review 6 (357.0 s pole is produced again), the review 7 golden hash re-pinned (`83568a1d…`)); `/api/sounds`: defaults, overrides only, clamping, 422s, unused interval, survives the version wipe. Browser E2E (`tests/e2e/run.sh`): **64 passed** (7 new: tuner in `#main` with a row per kind, persistence through the API and a reload, ▶ test frequency / crosswalk-out gap / crosswalk-in single tone, live pitch & duration of injected events, speech speed × playback rate, review panel sectors and pitches, "Apply timing" re-scoring the session run; `open_lab(profile=...)`, `window.__labAudio`).

**Verification in the Lab** (run `116731b3e5c2`, Chest-center-0004 **0–155 s**, 736p, DA2, 6 fps, `…-1280`, **CPU** — the GPU is held by a training job, as for `180acf11eedb`; 932 ms/frame, `v26.1.16`; the collision pass was re-run after the Lab restart with the final code): its speech and beeps equal the fixture run's (52 / 52 events up to 154.5 s). Speech **32 → 32** phrases (v26.1.15 → v26.1.16): 27.33 "person at 11:45 in 8" replaces 28.50 "person at 12:15 in 6"; 52.17 "vehicle approaching at 11:45" and 107.01 "vegetation at 12 in 2" are gone; 54.67 → 54.50 "building at 1:15 in 2, obstacle at 1 in 2" (another clock quarter of the same two objects); new 108.66 and 143.16 "pole at 11:45 in 2" (finals for a pole named as a feature before: rule 6). Collision beep episodes **11 → 13** (the 79.0–79.3 s episode is split where the obstacle crosses from 12:15 to 12:30): center 11, right 2 (the obstacle at 12:30, 0.2 s and 79.2 s), left 0; proximity 5, crosswalk in 1 / out 1. **Ticks:** 40 of the 41 ✓ are still produced (all 17 beeps ✓ and 23 of the 24 phrases); the lost one is 54.67 "building at 1:30 in 2, obstacle at 1 in 2", said at the same moment at 1:15. Full 454 s run, mined from the stored grids / motion / depth before the wipe (code before the `panSettleSeconds` rule; not reviewed past 150 s): speech 82 → 78, beep episodes 42 → 47 (center 25, right 3, left 2, proximity 9, crosswalk 4 / 4); 7 "vehicle approaching" phrases at 160–384 s are gone and one is new at 288 s; 6 pole phrases shift (268, 289, 293, 384 s new; 289, 385 s gone).

**Δ / open items:** (1) the 10.9 s building is **not** produced; the evidence is in 6 — needs the user's look at the overlay (which building, which frame) or a different rule; (2) the vehicle level of 2.0 m/s drops 7 unreviewed "vehicle approaching" phrases on the full run; (3) two rules (6, 9b) pull in opposite directions in the user's eyes: finals for named things come back (rule 6), finals for never-named context things inside a danger run go silent (9b); (4) the crosswalk kinds were renamed; (5) Apple/ is untouched.


## v26.1.16 follow-up — lane part of a building (review 8, 10.9 s "Building at 12"; plan [`plans/v26.1.16-followup-building-lane.md`](plans/v26.1.16-followup-building-lane.md); no version bump, no Lab wipe)
**User feedback.** The 10.9 s "Building at 12" of review 8 was not produced by v26.1.16 (item 6 above: open item 1). The user approved the planner's rule: treat the part of a wall / building that stands in the lane as a full lane danger (spoken, collision beeps ≤ 5 steps, final only if never named).

**Cause.** A static item is measured at its lowest pixel. The wall on the right and the scaffolded section that juts out in front of the user are ONE `building` component (track 239); its lowest pixel is the side wall's base (lateral 2.4–3.3 m, 2.6 steps, along the path, context), so the base of the jutting section — in the lane — was never measured.

**Rule** (`_lane_part_item`, `roles.laneBase*`, CONTRACTS §6 / §7.4 / §7.15). For static items of `laneBaseClasses` whose main item is not a lane hit (or is `along_path`), an extra `_Item` (`lane_part`, hazards JSON `lanePart: true`) measured at the **ground base**: component pixels with walking region directly below (`geo.floor_below`) that lie in `geo.lane_region`. **Variant used: `floor_below`** (the plan's primary variant). The fallback ("lowest cell per column, walking region within N rows below") was NOT needed for the target: with `floor_below` the 10.9 s face has 4–15 base cells in 2–7 columns per frame; I also tried a "walking region within 2–3 rows below" tolerance and it did not bring back the frames after 15.2 s (the base inside the lane simply shrinks there), so it was dropped. Further decisions:
1. **Own track and id range.** `_match` never matches a lane part with the side wall's track (`it.lane_part == tr.lane_part`); lane-part ids start at `1_000_000`, so the ids of ordinary tracks do not shift (the first attempt shifted them and broke the review-5 tests that look up track 743).
2. **Depth under the base.** With `distanceSource: depth` the first version read the depth under the component's lowest rows = the side wall (1.9 m, "2.7 steps"). The item now carries `depth_cells` (its base cells).
3. **Flat base.** The plan's "≥ 2 columns" alone made every wall along a sidewalk a lane part (review 8 with the barrier classes and no flatness test: lane-part dangers and beeps on the walls along the sidewalk at 1.3–3.7 s, 24–27 s, 43–98 s, 11–23 beep episodes more: the old failure). A wall seen edge-on has a *diagonal* base (1–2 cells per row over many rows, contact at the lane edge |lateral| ≈ 0.55–0.6, cover 0.03–0.07); a face across the lane has a flat one. Flat = the widest row has ≥ `laneBaseMinRowColumns` (4) cells and holds ≥ `laneBaseMinConcentration` (0.42) of all base cells (the first try, "widest ≥ 0.5 × rows", let a 7-cell fringe row of a diagonal wall through at 26.3 s). A non-flat base may only *continue* a flat one for `laneBaseHoldSeconds` (3 s): without the hold the lane part vanished at 15.2 s and the final 5→4 step beeps (15.8–16.2 s) were lost.
4. **Measured closing.** A lane part is a danger only with a known ego speed and raw closing ≥ `laneBaseMinClosingMps` (0.3): a wall that bends across the camera axis keeps or gains its distance (4929 / Chest-center-0002 51–52 s: the sea wall along the right of the sidewalk, 4 frames of "danger" at 2.9 m). And its track must be ≥ `laneBaseMinAgeSeconds` (1 s) old. A lane part that is not a danger is role `none` (context stays the side wall's job). It is not a speed witness.
5. **Classes: `building` only** (deviation from the plan's initial list). With `barrier wall` / `barrier fence` / `barrier` / `barrier guard-rail` included the fixtures changed in 4929 reviews 2, 4, 5 and Chest-center-0002: new "obstacle at 12 in 6" at 40.3 s (review 2, ~ the wall behind the crosswalk the user ticked at 35.3 s: plausible), beeps at 49.2 s (review 4), and above all review 5, 39.2 s: the lane part of the barrier wall the user ticked as "obstacle at 12 in 5" (39.5 s) reached danger 0.3 s earlier ("obstacle at 11:45 in 5", beeps from 39.16 s), the priority gap of 1.0 s then pushed the ticked "curb at 12 in 3" (39.33 s) out to a later curb at 42.2 s — a lost ✓ — and 51.0–51.3 s still had a 3-frame "obstacle at 12:15 in 3" with beeps beside the sea wall (wall 2 m ahead, 0.3–0.5 m right of the lane centre, closing 0.4–0.8 m/s). Not justified without the user's look, so walls and fences are off by default (the config key lists them).

**Verification.**
- **Run `116731b3e5c2`** (Chest-center-0004, 0–155 s, 736p, DA2, 6 fps, `v26.1.16`; Lab restarted, collision pass re-run: `POST /api/runs/116731b3e5c2/collision`, 9.8 s). Events 88 → 93 (36 tones both; +3 tones). Changed events — **new**: 11.83 speech "building at 12 in 10" (lane-part danger from 11.66 s at 9.9 steps, lateral 0.2–0.5 m, track 1000002; the 2-frame confirmation puts the phrase at 11.83 s; the building's base reads 12–13 steps until 11.5 s on the depth distances, so the 10-step danger line is first crossed at 11.66 s, not at 10 s as in the planner's ground-geometry prototype), and **15.83 beeps · center · building at 12 · 5→4 steps** with tones at 15.83 / 16.25 / 16.67 s (the lane part is a danger through 16.2 s at 4.3–4.6 steps). **Lost:** none. Speech 32 → 33, collision beep episodes 13 → 14, every other event identical. The lane part is a danger on 11.66–15.17 s (10 → 6 steps) with a gap 15.17–15.67 s (base not flat; held by `laneBaseHoldSeconds`) and 15.67–16.17 s (4.3–4.6 steps). No collision beeps between 11.8 and 15.7 s: they start at ≤ 5 steps, and the depth distance of the building stays at 6+ steps until 15.5 s (expected "14.5–16.2 s" in the plan: the beeps are 15.83–16.7 s).
- **Fixtures** (every window of `tests/fixtures/*`, event lists before / after, tones excluded). Only `chest0004_review7` (same footage, 0–20 s) and `chest0004_review8` change, by exactly the two events above; every 4929 review, the Chest-center-0002 crosswalk windows and all other windows are **identical** (user ✓ entries all kept). Wall-along-sidewalk false positives: found with the barrier classes and the first (loose) versions (item 3, 4, 5); with `building` only, 0 new events outside the target.
- **Tests.** Unit **566 passed, 6 skipped** (557 + 9; new `tests/test_collision_v26116_lanepart.py`: config + hazard field, plain side wall → no lane part, L-shaped building → side-wall context + lane-part danger + beeps (synthetic, with a pole as speed witness), the base-cell extra item and its absence for a plain wall / a face that is a lane hit by itself / config off, review 8: "building at 12" at 9.9–12.0 s, center beeps 10–17 s, lane-part track ids ≥ 1000000, at most 3 lane-part danger tracks). The golden hash of `chest0004_review7` in `test_orientation.py` is re-pinned (the 10.9 s building: `83568a1d…` → `85e11f9c…`). No Lab UI / JS change, no browser E2E.

**Δ / open items.** (1) The phrase comes at 11.83 s, not 10–11 s: on the depth distances the building is farther than 10 steps until 11.6 s. (2) Beeps are 15.83–16.7 s (5→4 steps), not 14.5–16.2 s. (3) Walls / fences are not covered (item 5); a lane part of a wall that is also a main lane danger arrives 0.3 s earlier and can displace a feature phrase by the 1.0 s priority gap — decide with the user's look at the review-5 39 s and 51 s overlay (the `lanePart` field is in the hazards for the overlay). (4) The 0.3 m/s closing and 1 s age gates make a lane part silent for its first second and while the ego speed is unknown (start of a run). (5) Apple/ untouched.


## v26.2.0 — world map spike + Lab layout (plan [`plans/v26.2.0.md`](plans/v26.2.0.md); roadmap step 1 of v26.2; Lab only, collision rules untouched, version bumped so the Lab wiped its runs)

**Layout and overflow (user request, same version).** The world view sits next to the video (video left, map right, same height; speech/review panel stays in the right column; the left options and the other panels start below the video+map row). The map is always visible (no longer a collapsed panel). The Sounds table overflowed the phone (scrollWidth 650 at 390 px); it now scrolls inside its own wrapper. Details: plan v26.2.0 "Layout", CONTRACTS §9. The version bump wiped run 116731b3e5c2 (no reviews existed); it was re-created afterwards from its saved request.

**Follow-up: clock markers (user request, same version).** To judge positions on the world map, the canvas now draws clock spokes from the user marker (hours 9..3 faint to the canvas edge, quarter hours at 7.5 degrees fainter to 10 steps, same clock rules as `clock_quarter` / `clock_text`), faint rings at every step to 10 steps (5-step rings and their "N st" labels kept), tick marks where the quarter spokes cross each ring, hour labels once at the outer end of the hour spokes (the "N st" labels are offset and hidden near the top edge so they never collide), and a hover/tap readout ("12:30 · 7.5 st · 5.3 m") next to the status line. Static Lab files only; no version bump, no collision rules touched.

**Question.** Is a local, ego-centric bird's-eye map fused over time from what a run already stores cheap enough, consistent enough, and is our pose (cadence x step length along the optical-flow heading) good enough for it, or is visual odometry needed first?

**What was built** (`src/worldmap.py`, `common/config/worldmap.json`, `POST/GET /api/runs/{id}/worldmap`, `worldmap/{i}.png`, `worldmap/pose.json`; CONTRACTS §8.1; `tools/worldmap_metrics.py`, `tools/worldmap_render.py`; `tests/test_worldmap.py`). Inputs only `grids.npz`, `depth.npz` and the horizon / ego block / calibration stored in `hazards.json` (so the map uses exactly the calibration the hazards used; `collision.resolve_settings` is not re-run). Reused from `collision.py` without change: `focal_px`, the `ground_distance_m` / `lateral_m` formulas (inverted), `_WorldMemory.advance` for the pose, `load_config`.
- **Surfaces** by inverse ground-plane sampling (each map cell looks up the pixel that sees it: no holes, vectorised); camera height x 1.0 when the distance source is depth (the plane anchor already makes depth and ground agree), the gait scale otherwise.
- **Objects** only at their base (lowest pixel of each vertical run), at depth x `depthScale` (what `distanceM` uses) or the row's ground distance without depth; upper pixels are not projected. Movers are never mapped.
- **Fusion:** 64 m world window of 0.10 m cells, range-weighted votes with a 6 s half-life (lazy decay: no per-frame cost), floor 0.25, object votes x 2 (a wall base is one thin line among many surface cells; at x 1 a 0.3 m wall across the path was out-voted by the sidewalk around it in the synthetic test).
- **Snapshot** 200 x 200 heading-up, user at (col 100, row 180); `classes` + `conf` + `pose` + `ms` in `worldmap.npz`.

**Metrics, run `116731b3e5c2`** (Chest-center-0004, 0-155 s, 930 frames, DA2 depth, fisheye 118 deg, depth distances; `hazards.json` / `events.json` sha256 identical before and after the pass):

| Metric | Value |
|---|---|
| Cost per frame (observation + fusion + snapshot, single-threaded numpy, Ryzen, CPU) | mean **4.9 ms**, p95 5.7 ms, max 13.8 ms (whole run 4.7 s) |
| Wall along the right, 10-16 s, one frame (robust line fit, RMS perpendicular) | 0.16 m (all points 0.30 m mean, p90 0.38) |
| same, the base points of the last 1 s / 2 s / 3 s / 6 s pooled in the world frame by the pose | 0.23 / 0.26 / 0.32 / 0.39 m |
| same, the fused map at 16 s (all points / worst 10 % dropped) | 0.53 / 0.39 m |
| Wall base source: depth vs ground ray of the contact row (per-frame RMS) | 0.30 m vs 0.49 m: depth is better; the lens-model lateral (`lateralModel: lens`) is slightly worse than the collision pass's rectilinear lateral (0.34 vs 0.30), so the default stays `collision` |
| Poles / lights / signs seen >= 3 s (40 tracks): std of world position over the life | median 0.80 m, p90 2.5 m |
| ...of which inside 1 s windows (= measurement noise) | median 0.34 m |
| ...spread by track life 3-5 s / 5-8 s / > 8 s | 0.64 / 0.63 / 1.56 m (the > 8 s ones are first seen farther: 12 m vs 8 m) |
| Drift proxy: same pole first vs last fifth of its life | median 1.0 m, p90 3.1 m (first seen at 7.9 m median) |
| All static tracks (168) | spread median 2.2 m, first-vs-last 2.8 m (walls / vegetation: a track is a whole component, its contact point slides) |
| Fused vs current-frame class on surface cells | 24 % disagree (rows are 0.3-2.5 m deep at 6-18 m; class flips at the far edge) |
| Pose | path 171 m (155 s, 20 s standing), max step 0.41 m / 2.5 m/s (the known noisy cadence speed), end (86.6, 98.3) m |
| 10.9 s extrusion: building cells in the +-0.6 m corridor ahead (0-8 m) | 11 s 67 cells, nearest 5.3 m; 12 s 123 / 4.7 m; 13 s 241 / 4.5 m; 14 s 256 / 3.4 m; 15 s 246 / 2.7 m; 16 s 211 / 1.9 m: **yes**, the section that juts into the path is a solid cluster in the corridor from 11 s on, approaching at walking pace |

**Verdict (decision gate).** Cost is not an issue (about 5 ms/frame vs 932 ms/frame for the analysis). Pose is **good enough for step 2 as a short-memory map (about 6-10 s, about 10 m)**: a wall pooled over 6 s of walking (7-8 m) blurs by about 0.2-0.25 m beyond a single frame, and the pole spread does not grow with life (0.64 m for 3-5 s tracks, 0.63 m for 5-8 s), i.e. the error is dominated by the depth range error at 8+ m (0.34 m noise inside 1 s, 1 m first-vs-last at 8 m), not by the pose. Visual odometry is not needed first. What this spike does **not** show: drift over minutes (no loop or surveyed reference on this footage), so the map must keep decaying (half-life 6 s) and must not become a persistent global map without a loop check; and the 24 % far-edge class disagreement means step 2 should read the map near the user (within about 10 m) and use `conf`.

**Deviations / open items.** (1) Settings are read from the run's `hazards.json` instead of re-running `collision.resolve_settings` (same numbers, one source of truth; a run needs its collision pass first). (2) `objectVoteGain` 2.0 is an addition to the plan's fusion (reason above). (3) The wall metric fits the building/barrier-wall base points in the ego region 0-8 m ahead, 1-8 m right: it includes the scaffolded section and door recesses, so 0.16 m per frame is an upper bound on pure measurement noise. (4) No Chest-0002 run: analyses occupy the Lab worker on CPU while the GPU trains; one needs the user's OK. (5) The PNG default is RGBA with binary alpha (a canvas premultiplies, so class ids under partial alpha would be corrupted); confidence is `?alpha=conf` (display only) or `worldmap.npz`. (6) The browser panel is W2.

**W2 - Lab "World map" panel** (`lab/static/js/worldmap.js`, `#secWorldmap` above the Sounds panel; CONTRACTS §9). The snapshot of the playhead frame, coloured with the mask's class LUT (follows the Classes panel), user marker, +-0.6 m corridor to 10 steps, rings every 5 steps (frame `stepLengthM`), current hazards as dots (movers = diamonds, danger = ring); "Build map" when the run has none. Fetch on seek, at most 6/s while playing, 24-entry cache, nothing while collapsed. Found by `pose.json` times, so it needs no frame-index mapping. Tested by `tests/e2e/test_worldmap.py` (full E2E 65 passed). Note: the pre-existing Sounds table overflows a 390 px phone viewport (page scrollWidth 650); the map panel itself fits.

**Tests:** unit **573 passed, 6 skipped** (566 + 7 new in `tests/test_worldmap.py`: straight wall + corridor face, a pole stays in one place, a mover is not mapped, stationary pose does not drift, pose = `_WorldMemory`, vote decay / floor, endpoints). Collision goldens untouched.

## v26.2.1 — the collision rules read the world map (plan [`plans/v26.2.1.md`](plans/v26.2.1.md); roadmap step 2 of v26.2; collision version bumped, Lab wiped, run `116731b3e5c2` re-created)

**What the plan said and what was built.** The plan made the online world map (v26.2.0 spike) decide every static danger ("are there obstacle cells inside my corridor within 10 steps"). It was built and measured on the 9 fixtures (4929 reviews 1-6, chest0002_crosswalk, chest0004 reviews 7-8), `staticSource` image (= v26.2.0, reproduced byte for byte on events) against map. **The pass rule failed and tuning could not fix it**, so the options went to the user, who chose "1+3": option 1 now, option 3 as the separate version v26.2.2.

**Measured options (evidence for v26.2.2)** — fixtures, ✓ = tick of a user review lost / ✗⊘ brought back / events gained / lost against v26.2.0:
- pure map (the plan): margin 0 / 1 cell **11** ✓ lost, 1 ⊘ back, +120 / −28 events; margin −0.15 / 3 cells 14, 0, +79 / −28; margin −0.30 / 3 cells 17, 0, +59 / −34; margin −0.40 / 3 cells 13, 0, +49 / −30 (also drops real obstacles at 0.2-0.4 m lateral).
- union (the image rule kept, the map adds dangers for every static class): core ±0.30 / 6 cells **5** ✓ lost, 0 back, +37 / −9; core ±0.30 / 3 cells 9, 0, +52 / −14. The ✓ losses are cascades: every added event shifts the speech gaps (97.00 pole, 97.16 person, 108.49 person, 107.01 vegetation beep ...).
- why: the map's lateral blur (about 0.16 m per frame, depth noise) equals the corridor margin and a wall beside the sidewalk sits 0.5-0.9 m from the body line, so cells of the wall's own family leak into the corridor. Walls-along-sidewalk among the new dangers (rendered): 96.5 s building at 12 in 9, 103.5 s vegetation at 12 (planter), the building beside the user at 0.17 s, 26.3 s an electricity cabinet in a wall. **Walls-along-sidewalk count of the chosen rule: 0** (no new danger on any fixture except the building section below).

**The rule as built (option 1).**
1. **Online map in the collision pass** (`collision._StaticMap` over `worldmap.WorldMap`, causal, fed with the frame's rounded ego values so that `worldmap.build` over hazards.json equals what the pass saw; `worldmap.PoseTracker` shared; `Observer.object_bases` split out).
2. **Static dangers keep v26.2.0's image rule** (`lane_hit` and not `along_path`), for every class, vehicles included.
3. **Building section on the map replaces the v26.1.16 lane part** (not emitted any more under `map`): for a `laneBaseClasses` item (building) whose contact point is not a lane hit, ≥ 10 map cells of the item's family (footprint = its own ground-base points + 0.3 m, fused confidence ≥ 0.7) in the corridor core (|lateral| ≤ 0.6 − 0.3 m), on the map ≥ 0.5 s (gaps ≤ 0.7 s bridged), the nearest corridor cell closing at ≥ 0.6 m/s over ≥ 0.5 s. The item itself then is the lane danger with the nearest cell as measurement (distance = ahead, lateral = right, bearing = atan2(right, ahead), clock, steps); the image values stay as `imageDistanceM` / `imageLateralM`.
4. **Ghost:** a confirmed static danger (`role_run ≥ confirmFrames`, settled) that is clipped or within 2 m is kept alive from the map after the image loses it (world position dead-reckoned, fused object cells of its family, confidence ≥ 0.3, whole corridor, ≤ 2 s) until passed (`ahead ≤ 0`): danger, beeps and final call continue (`ghost: true`, no outline). Synthetic test: a pole whose base leaves the frame beeps to 0.1 steps; the image rule stops at its last frame. **Fires 0 times on the fixtures and on run 116731b3e5c2** (the real poles are lost earlier or stay in the image), so it changes no event there.
5. Hazards JSON: static items `source` ("map" | "image"), `mapCells`, `imageDistanceM` / `imageLateralM`, `ghost`; per frame `corridor: {nearestM, nearestSteps, className}`. `staticSource: "image"` = v26.2.0 (A/B, the tests that pin it). Config keys: `staticSource`, `mapMinConf`, `mapFootprintRadiusM`, `mapCorridorMarginM`, `mapMinCells`, `mapMinAgeSeconds`, `mapGapSeconds`, `mapMinClosingMps`, `mapClosingSpanSeconds`, `mapGhostMinConf`, `mapGhostSeconds`, `mapGhostNearM` (`mapUnion` was tried and dropped).

**Pass rule on the 9 fixtures (image → map): no ✓ lost, no ✗/⊘ brought back.** The only event changes (in chest0004_review7 and review8, the same footage): speech **11.83 "building at 12 in 10" → 13.50 "building at 12 in 8"** (the map's 10-cell core test is reached later than the lane part's flat base: 1.7 s later, 8 steps), and the collision beep episode **15.83 → 15.33 "center · building at 12 · 5→4 steps"** (tones 15.83 / 16.25 / 16.67 s → 15.33 / 16.00 s). The user ✓ on that building is kept (same speech, same beeps). Every other fixture event is identical (4929 reviews 1-6 and chest0002: 0 changes).

**Run `116731b3e5c2`** (Chest-center-0004 0-155 s, CPU, v26.2.1, Lab restarted after the bump; the run id is the same because the request is): events 93 → 92 (speech 33 → 33, collision beep episodes 14 → 14, tones 39 → 38): exactly the building changes above, nothing else. 13 hazard frames are judged on the map (the building, 13.3-16.2 s at 8.3 → 3.9 steps, plus 26.3-26.8 s at 4.3 / 3.4 steps where the speech policy says nothing, the building is already named); 0 ghost frames.

**Cost.** Collision pass ms/frame: fixtures 7.6 → 13.4 (map update included, about 5.8 ms: observe + fuse + snapshot + per-item lookup), run 116731b3e5c2 offline 10.4 → 15.7. Offline `worldmap.build`: 5.5 ms/frame (unchanged).

**Tests.** Unit **581 passed, 6 skipped** (573 → 581: the new `tests/test_collision_v2621.py`, 8 tests: config, plain wall beside the sidewalk = no danger, pole leaving the bottom of the frame keeps beeping, a pole beside the lane is never a ghost danger, a mover is unaffected, `image` source = v26.2.0 (lane part back, no new keys), review 7 (11.83 under `image`, 13.50 + beeps on the map), online map = offline build); browser E2E **68 passed**. Changed pins, and why: version asserts v26.2.0 → v26.2.1 (version string); `tests/test_collision_v26116_lanepart.py` now runs on `staticSource: image` (it pins the v26.1.16 lane part, which the map replaces by default); `test_beep_episodes...`: `minSteps ≥ 1` → `≥ 0` (a ghost beeps down to 0.1 steps, intended); `test_output_documents_are_serializable_and_complete`: new keys `corridor` (frame), `source` / `mapCells` (static hazards); `test_collision_depth.strip`: ignores `corridor` (the map places objects with the depth when there is one, a reporting key); golden hash `GOLDEN_CHEST0004_REVIEW7` re-pinned (version string, the new keys, the building 11.83 → 13.50 and its beeps).

**Deviations from the plan.** (1) The map judges only the building section and the ghost, not every static item (user decision); (2) the context measurement stays image-based, parked vehicles stay on the image rule (movers are not in the map); (3) the 10.9 s building is spoken later (13.50 s, "in 8"), see above; (4) the ghost never fired on real footage, it is covered by a synthetic test only.

**Open items.** (1) v26.2.2 (option 3): a face-versus-edge test so that the map can judge every static item and walls beside the sidewalk stay silent (tables above are the baseline; ideas: cells persisting over metres of travel at a consistent lateral, protrusion past the neighbouring wall line, a pose-error-aware corridor). (2) Map conf near objects is fragile in synthetic scenes with piecewise-constant depth (1.5 m per image row at 12 m): the L-shaped-wall case is therefore tested on the real review 7 fixture, not synthetically. (3) The Lab UI does not show `corridor` / `source` yet. (4) Ghost needs a real-footage case before its thresholds (2 m, 2 s, conf 0.3) can be called tuned.

## v26.2.2 — the map judges the walls (face or edge), items inside solid areas are snapped to their wall, vanished movers coast (plan [`plans/v26.2.2.md`](plans/v26.2.2.md); user decision "2+3" 2026-10-24, snap correction 2026-10-25; collision + worldmap version bumped, Lab wiped, run `116731b3e5c2` re-created)

**Why.** v26.2.1 showed that the map cannot judge walls by "cells in my corridor" (a wall beside the pavement blurs ~0.16 m per frame into the ±0.6 m corridor). v26.2.2 gives the map a **shape test** (face vs edge) and lets it judge all wall-like classes. The user then added two observations: notifications for things "inside solid areas" are impossible, and movers that disappear should continue on their trajectory.

**Ground truth before tuning.** Phase A emitted every corridor candidate of the pure-map rule (margin 0, 1 cell, fused confidence ≥ 0.7) on the 9 fixtures and run `116731b3e5c2`: 491 episodes → **184 deduped candidates** (fixtures 4929 101, Chest-0004 65, Chest-0002 18; the run's 61 are shared with the fixtures), each rendered (`debug/v26.2.2/cand_NNN.png`, index.json / index.md). Opus labelled the 144 wall-like ones: 49 face, 62 edge, 33 unsure; poles, signs and sidewalk-obstacles stay on the image rule.

**The test** (`src/faceedge.py`, `_StaticMap.faceedge`): per side a RANSAC wall line (|angle| ≤ 25°, ≥ 15 cells over ≥ 2 m, cells 0-8 m ahead); a corridor cell is an **edge** within 0.25 m (+0.02 m per metre of range) of its side's line (a cell on a side without a line is judged against the other side's line: this fix removed the wall-beside-the-path false faces, FPs 10 → 6) and a **face** when not an edge and it protrudes past the line toward the axis by ≥ 0.3 m, or its local cluster runs across the path (≥ 45°), or there is no wall line at all. ≥ 3 face cells (`minFaceCells`) and the user not standing still → lane danger, measured at the nearest face cell. No ghost rule changes.

**Labelled set, per episode (a face in any frame at ≤ 10 steps), unsure excluded:**

| step | TP / FP / FN | precision / recall |
|---|---|---|
| phase A code (per cell side only) | 28 / 10 / 9 | 0.74 / 0.76 |
| + cross-side edge fix (**shipped**) | 27 / 6 / 10 | 0.82 / 0.73 |
| + persistence ≥ 2 frames (dead-reckoned world position) | 19 / 5 / 18 | 0.79 / 0.51 |
| + persistence ≥ 3 frames | 14 / 3 / 23 | 0.82 / 0.38 |
| `minFaceCells` 1 | 30 / 13 / 7 | 0.70 / 0.81 |
| + depth gate on the base ratio (band 0.6-1.6) | 14 / 8 / 23 | 0.64 / 0.38 |

The target (0.9 / 0.8) was **not reached**; the user accepted residual false and missed wall dangers. Protrusion 0.45 / 0.6 / 0.8, edge band 0.35 / 0.4 and cross angle 60° changed nothing. Persistence did not help (many true faces last 1-2 frames; the depth-error FPs persist too). Rep-frame scoring (the coordinator's first numbers) was 0.64 / 0.71 all ranges, 0.68 / 0.68 at ≤ 10 steps.

**Depth errors (option 3, how it was measured).**
- Candidate cause list: 4 FPs are depth errors (46, 70, 118, 168), 2 are narrow sidewalks / V-shaped walls (138, 184). Tried and **left out** (no gain on the labelled set): a depth-consistency gate (depth distance / ground-ray distance of the base row: true near walls read 1.4-3.5, the depth-error FPs 1.0-2.3, no band separates them); free-space carving (cells free on all four sides at 0.5 m / 1 m, the walked trail ±0.3 m: the depth-error FPs are not deep inside free space; the true faces have as much free space around them); requiring ground under an object base (recall 0.73 → 0.59).
- **DA2 range compression** (run `116731b3e5c2`, scaled depth ÷ ground-ray distance of surface pixels; the 1.45 near-field offset is the fisheye error of the ground-ray formula): ground distance 0-3 m **1.45**, 3-5 **1.48**, 5-8 **1.48**, 8-12 **1.27**, 12-16 **1.03**, 16-20 **0.84**, 20-30 **0.64**, 30-60 **0.39**. Relative to the near field, depth shrinks by about 30 % at 12-16 m, 45 % at 16-20 m, 56 % at 20-30 m and 73 % beyond 30 m; **sky reads 12 m** (p10 8, p90 14). So a building 30 m away lands at 6-12 m on the map, which is where the "distant wall mapped at 4-9 m" false faces come from. Two of the FPs are different: #118 (chest0002 136.18 s) has no depth scale and a bad horizon (ground fallback), #168 is a building base occluded by a car (the visible base is the roof line). No map-side fix; a distance cap or a range correction of the depth would be the next step.

**Inside solid areas → snap (user decision 2026-10-25).** The user's first wording was "notifications of collisions inside solid areas" are impossible; the first build suppressed them (3 notifications removed on the fixtures, none a ✓; 52 notifying items were inside solid). The user then decided they must not be discarded: "adjust their position to the solid area collision border, its a depth issue therefore correction". **Built:** `insideSolid.mode "snap"` (`"suppress"` / `"off"` for A/B): solid = fused wall-like cells (confidence ≥ 0.7); an item (static of another class, mover, coasting mover; wall-like items never count against their own face) whose own bearing ray meets ≥ `minRayCells` (3) consecutive solid cells more than `solidDepthM` (0.8 m; the 0.5 m / 2 cells start value moved a ✓ pole call and lost 287.66 pole in review 6, 1.0 m / 4 cells was no better than 0.8 / 3) before the item is **moved along its ray to the first solid cell** (distance, lateral, bearing, clock, steps recomputed; every later rule sees the corrected values). Hazards JSON `insideSolid`, `solidCorrected`, `rawDistanceM`; the Lab panel draws a dashed line from the raw to the snapped position. **Measured** (fixtures + run, snap vs off): **795 snapped item episodes (2003 item-frames)**, mostly far poles / signs / persons with no notification; **changed events: 107.51 "person at 12:15 in 5" removed → 108.49 "person at 11:45 in 5" added** (chest0004 review 8 and the run; 108.49 is the user's ✓ that v26.2.1 had and the first full-suite design had shifted), nothing else changes. 295.50 "obstacle at 12 in 7" (4929 r4), which the suppress mode removed, is kept as before. Synthetic test: an item behind a wall face is snapped to the wall's near border on its bearing.

**Movers that vanish coast (`_Coast`).** A person / rider / animal / vehicle measured for ≥ 3 frames over ≥ 0.5 s is followed on its least-squares world velocity (dead-reckoned pose) for ≤ 2 s (vehicles 3 s) when it vanishes; it stays a collision item (course, beeps, proximity) but is never spoken; it stops on a rematch, passed, > 30 m, time up, or inside solid. **Real cases (fixtures, 8028 frames):** 927 episodes (706 vehicles, 213 persons, 8 riders), **173 start within 10 steps**; ended by rematch 722 (mostly 1-3 frame segmentation dropouts), expired 91, passed 50, out of range 48, window end 16; 20 episodes held a danger frame and 8 a collision beep. Event changes it causes (against the same run without coasting): 6 added beeps (person 3 steps 42.50 r3; 190.98, 243.66, 243.99 r4; 190.98, 282.49 r6), 2 soft beeps lost (47.01 r5, 93.19 moved), 1 vehicle phrase "approaching at 12" at 93.84 (r5) said earlier because the track stayed alive; no ✓ touched.

**Ghost beeps (real-case check).** One real ghost in all fixtures and the run: chest0002_crosswalk 350.68-351.18 s, a barrier fence leaving the bottom of the frame (4 frames, down to 1.9 steps, 1 beep event in the span). Too thin to tune the thresholds; unchanged.

**Pass rule on the 9 fixtures (v26.2.1 → v26.2.2), 80 ✓ that v26.2.1 produced:** 74 identical (≤ 0.6 s), 5 moved by 0.8-1.7 s (an earlier call on a wall judged on the map: 97.00 pole → 97.66, 97.16 person → 98.16, 139.84 building 8 → 138.34 in 9, 141.01 obstacle 6 → 140.01 in 7, 39.50 beeps → 41.17), **1 lost (150.50), 1 ✗ back (28.50)**. The user decided not to block on this: shipped, listed below. Events: 4929 review 1 unchanged, r2 one clock moved, r3 +2, r4 +10 / −1, r5 +4 / −3, r6 +9 / −1, chest0002 +6 / −1, chest0004 r7 +2, r8 +21 / −6 (Σ +54 / −12 against v26.2.1). **Every new wall event with its label** (candidate ids of `debug/v26.2.2/index.json`; unique events, repeats across overlapping fixtures dropped): 26 face (e.g. 5, 11, 13, 27, 111, 135, 156, 175, 179), **6 edge** (70 distant fence 304.85 r6, 137 building 26.33, 138 building 35.67, 153 building 96.50, and the same events in the run), **11 unsure** (71 fence 305 r4/r6, 91 351.52, 119 350 chest0002 ...), and 11 events that are not a wall (movers / a sidewalk-obstacle / beep repeats).

**Run `116731b3e5c2`** (Chest-center-0004 0-155 s, CPU, v26.2.2, Lab restarted after the bump, same request and id as before; worldmap built in 4.6 s, 4.9 ms/frame): events 92 → **127** (speech 33 → 37, collision beep episodes 14 → 31, tones 39 → 59); 64 coasting episodes, 366 coasting item-frames, 611 snapped item-frames, 591 hazard frames with a face / edge result. Building speech: 6.17 "in 2", **13.50 "building at 12 in 8"**, 26.33 "at 12:15 in 4" (#137 edge false call), 35.00 (#138), 54.50, 89.84, 96.50 "at 12:15 in 6" (#153 edge false call), 138.51 "at 12 in 10", 144.33 "at 12:30 in 3".

**Tests (final).** Unit **587 passed, 6 skipped** (581 → 587: the 6 tests of `test_collision_v2622.py`); browser E2E (`tests/e2e/run.sh`, run only after the analysis had finished) **68 passed**.

**Cost.** Collision pass ms/frame on the fixtures (8028 frames, same machine): v26.2.1 13.9 → v26.2.2 **14.8** (face / edge test, solid rays, coasting included); with the Phase A diagnostics only 17-18.

**Tests.** Unit suite green after re-pinning: version asserts → v26.2.2; the review fixtures that pin v26.1.x numbers (`test_collision_regression.CONFIG`, used by all `_run_windows` tests) now run on the v26.2.0 rules (`staticSource: image`, `coast.enabled: false`) because the default config moves a few events in time (known issues); `test_collision` output-key sets (+ `faceEdgeLines`, `faceEdge`, `insideSolid`, `solidCorrected`, `rawDistanceM`, `coasting`, top-level `coast`); `test_collision_depth.strip` ignores the map diagnostics; `test_collision_v2621` config keys (the building-section gates are gone) and review 7 (13.50 "building at 11:45 in 8", face from 12.33 s); golden hash `GOLDEN_CHEST0004_REVIEW7` re-pinned. New `tests/test_collision_v2622.py` (config, an item behind a wall is snapped to its face, nothing snapped in front / within the margin / for wall-like items, suppress mode, face vs edge cells, a vanished mover coasts and is not spoken).

### Known / possible issues (shipped on purpose; the user decided not to block on the pass rule)
1. **150.50 ✓ moved to 144.33.** "building at 12:45 in 3" (chest0004 review 8) is no longer said at 150.50; the same building is now called earlier as a face danger at 144.33 "in 3" (+ beeps, candidate 179, labelled face) and the speech memory suppresses the context repeat.
2. **28.50 ✗ back, caused by the #137 edge false call at 26.33.** The user's "should not be said" "person at 12:15 in 6" returns because the new false "building at 12:15 in 4" at 26.33 (a facade recess read as a face, protrusion 0.69 m) shifts the speech gap: the person ✓ at 27.33 becomes 27.99 and a person call lands at 28.50 again. The same mechanism moves 97.00 / 97.16 / 108.49-type calls by 0.6-1.0 s (the 96.50 building at 12:15 in 6, #153, is another edge false face).
3. **The 10.9 s Chest-0004 building is still spoken at 13.50 s ("in 8"),** not 10.9-11.9 s: the first face frame on the map is 12.33 s at 10 steps in the collision pass (10.99 s in the phase A episode run) and the speech policy needs a confirmed, settled danger; v26.2.0 said it at 11.83. Beeps at 15.33 "5→4 steps".
4. **6 new edge events and 11 unsure events** (see the labels above): residual false wall dangers (facade recesses 137 / 138 / 153, a distant fence 70) and ambiguous ones; precision 0.82 / recall 0.73 on the labelled set, the low sea wall across the path (5, 7, 9, 10, 12, 24, 25) is missed by the map (1-2 cells, no wall line).
5. **DA2 depth compresses distances beyond ~12 m** (ratio table above): distant buildings / fences map at 6-12 m and can become faces (46, 70, 118, 168); sky reads 12 m. Not corrected; the snap only fixes objects behind a wall face the map already knows.
6. **Snap side effects:** 795 item episodes were moved (mostly silent far items). Poles / signs standing in front of a facade can be moved to a nearer wall corner on their ray (the 0.5 m / 2 cells setting moved the 287.66 pole ✓ and made a pole call at 96.33 "in 3"; 0.8 m / 3 cells does not on the fixtures, but a pole next to a nearer facade corner is the case to watch). A snapped item's `imageDistanceM` is not kept (`rawDistanceM` is).
7. **Coasting side effects:** a vanished vehicle / person is predicted on a velocity of a few frames (dropouts mostly bridge 1-3 frames; 91 episodes ran the full 2-3 s); a person who stops behind an occluder is still predicted to walk on. The track staying alive can make a returning vehicle be announced one frame earlier (93.84 "vehicle approaching at 12"). Coasting is also active while the user stands still only for a mover on a collision course.
8. The review fixtures of v26.1.x are pinned on the v26.2.0 rules in the unit tests (see Tests); the default rules differ from them by the events above.

## v26.2.3 — ground + depth distance, a horizon on/off switch, user height 1.78 m (plan [`plans/v26.2.3.md`](plans/v26.2.3.md); user requests 2026-10-25; collision + worldmap version bumped, Lab wiped, run `116731b3e5c2` re-created)

**What was built.**
- `distance.objectDistance` = `depth | ground-contact | ground+depth` (`src/groundfuse.py`; CONTRACTS §7.3b), **one setting for the collision pass (item and mover distances) and the world map (object bases)**: the pass stores the setting and, per frame, the correction curve (`depthCorrection`) in hazards.json, and the offline map build reads them from there, so the map uses exactly what the pass used. Per item `distanceSource` (`depth | ground | fused`), `rawDepthM`, `groundM`.
- `ground+depth`: per frame a range-correction curve rho(depth) fitted on the walking-region cells (depth ÷ ground ray, binned by depth, log-EMA 1 s, held 2 s, non-increasing, the DA2 squash table as the prior beyond the farthest bin); `corrected = depth / rho`; a base in contact (not clipped, a surface class below it) inside the band (>= 4 rows below the horizon) is fused with the ground ray by inverse variance (ground sigma from the horizon jitter of the stored track + 0.5 row of quantisation, depth sigma 12 % / rho); sanity gate: a base in contact is never nearer than 0.7 x its ground ray. Closing speeds keep using the raw depth history.
- **Ground ray = the lens geometry, not the pinhole formula (deviation from the plan, on purpose).** The plan's `H f / ((y - horizon) gh)` is 1.45 times off in the near field under the 118 deg fisheye, and wrong towards the image sides (the first build moved a building at the image edge from 1.6 m to 4.4 m; its first measurement lost 18 ticks, most of it from that). `groundfuse.ground_z` intersects the pixel's ray (equidistant fisheye / pinhole) with the floor for the pitch the horizon implies and returns the z-depth, the quantity DA2 holds; `ref` (q) is then the residual factor (~1; 0.8 for the legacy-mount settings of Chest-center-0004). The plan's "correction = depth / r(depth)" with r = 1.45 near would have moved the whole near field by 31 %; the curve is therefore normalised by `ref` so that the near field is unchanged.
- `useHorizon` (per run, Lab **Horizon On / Off** next to Object distance, below Lens / Distance; both saved with the recording's settings and passed by the collision pass; **Re-run collision also rebuilds an existing `worldmap.npz`**). Default **true**.
- **What `useHorizon=false` removes:** the ground ray in every object / mover distance (distance = depthScale x DA2 only: no correction, no fusion, no gate; hazards identical to `objectDistance: depth` for the items that are not map-judged); in the world map the object bases (depth only; no depth = no bases) and the **surface projection (surfaces are back-projected through the depth map with the lens ray model, forward = z cos(pitch) - y sin(pitch) with the plane-fit pitch, each pixel splatted over its footprint)**. **What it keeps (needs the horizon):** the horizon estimate itself and the pixel danger lane (the image rule's corridor), the below-horizon / 30 m pre-filter of item detection, ground-based track matching and the ground closing of items without depth, items and bases without a depth value (items fall back to their ground distance; map bases are dropped), and the **depth scale calibration** (the plane fit uses the horizon only for its row cut and the fixed anchor horizon; the gait level does not). `distanceSource: ground` runs are untouched.
- **User height 1.78 m** (`body.defaultUserHeightM`, user correction 2026-10-25: "my height is not 1.7m its 1.78"; recordings.py / the Lab UI placeholder / tests read the config value; the recording settings of Chest-center-0004 now carry 1.78 m + chest location, so the body calibration applies: camera 1.282 m, step 0.739 m instead of the legacy mount 1.30 m / 0.70 m).

**Measurement.** Fixtures (9, 8028 frames) and run `116731b3e5c2` (Chest-center-0004 0-155 s), all in body mode (chest location; user height as stated) at **1.78 m** unless said; ✓ = the user's ticks, against `depth` at 1.78 m (= v26.2.2 rules) unless said. Machine shared with the training container; ms = collision pass only.

*Height alone (v26.2.2 rules, 1.70 m → 1.78 m):* 67 ticks produced by both: 65 identical (≤ 0.6 s), **1 moved** (49.67 "curb at 12 in 3" → 48.17 "in 2", 4929 r3), **1 lost** (114.33 "pole at 1 in 2", chest0004 r8; steps 2 → 1.x at the closest range), 0 ✗ back. Events 5/24/23/61/27/67/52/11/72 → 6/25/22/61/26/65/49/11/70 per fixture (Σ gained 31 / lost 38; mostly "in N" step numbers). Wall set: precision/recall 0.73/0.73 (27/10/10) at 1.70 → **0.82/0.73 (27/6/10)** at 1.78; run: 72 → 68 events, buildings spoken 10.33 / 12.16 / 26.33 / 35.00 / 54.50 / 89.84 / 96.33 / 138.17 / 144.33 at 1.70, 10.83 / 12.33 / 26.33 / 35.00 / 54.50 / 89.84 / 139.84 at 1.78. The 1.78 m numbers are the reference below (the wall set is better at 1.78 m).

*Variants (horizon on except D):*

| variant | ✓ same / moved / lost | ✗ back | events gained / lost | wall set TP/FP/FN, prec/rec | 46 / 70 / 118 / 168 fire (FP) | new wall events: face / edge / unsure | collision ms/frame |
|---|---|---|---|---|---|---|---|
| depth (v26.2.2 rules, reference) | 68 produced: 68 / 0 / 0 | 0 | – | 27/6/10, **0.82/0.73** | 46, 70, 118 / – (168 not) | – | **14.4** |
| ground-contact | 50 / 6 / **12** | 1 | 84 / 65 | 29/9/8, 0.76/0.78 | 46, 70, 118 | 16 / 4 / 2 | 15.8 |
| ground+depth (corr + fusion + gate) | 49 / 7 / **12** | 1 | 79 / 64 | 26/13/11, 0.67/0.70 | 46, 70, 118 | 10 / 6 / 2 | 16.1 |
| E: correction only | 61 / 6 / 1 | 2 | 40 / 31 | 25/5/12, 0.83/0.68 | 70, 118 (**46 fixed**) | 9 / 2 / 3 | 15.8 |
| F: correction + gate | 61 / 6 / 1 | 2 | 40 / 31 | 23/5/14, 0.82/0.62 | 70, 118 (**46 fixed**) | 9 / 2 / 3 | 15.9 |
| depth, horizon off (D) | 67 / 0 / 1 | 0 | 20 / 35 | 8/4/29, 0.67/**0.22** | 168 only (the map misses most walls) | 14 / 4 / 0 | 15.3 |

("new wall events" = labelled candidates behind the events a variant adds against depth; the unlabelled and the non-wall events (movers, beeps) are not counted: ground+depth adds 57 non-wall events, E 25.) Lost ticks of ground+depth: 15.68 "obstacle at 12:15 in 7", 23.65 "pole at 12:15 in 14", 37.33 "crosswalk at 11:45 in 9", 48.67 beeps "obstacle at 12 · 5 steps", 59.18, 132.84 / 145.81 / 210.84 / 380.67 / 394.19 "crosswalk at 12 in 14-15" (the landmark threshold at 15 steps), 188.98, 287.66 "pole at 12:30 in 8", 367.99 "curb at 12 in 8", 383.34, 0.83 "pole at 11:45 in 9", 1.17, 2.00; ✗ back: 90.51 "person approaching at 1". Ground+depth moves distances by a few percent, and the calls sit on step thresholds tuned on raw depth (landmarkSteps 15, 8-10 steps), so every tick near a threshold moves. Correction only (E / F) lost 1 tick (102.84 "obstacle at 12:15" beep 5→2 steps; plus 15.68, 23.65, 132.84, 210.84, 380.67, 383.34 moved by 1-2 steps) and brought 2 ✗ back (90.51, 132.34 "obstacle at 12:30 in 8").

*Depth ÷ ground ray table (run, surface pixels per ground-ray bin, ÷ `ref`, raw → after the correction):* 0-3 m 1.06 → 1.03; 3-5 0.99 → 1.01; 5-8 0.99 → 1.04; 8-12 0.98 → 1.08; 12-16 **0.87 → 1.09**; 16-20 **0.77 → 1.03**; 20-30 **0.66 → 1.00**; 30-60 **0.44 → 0.73**. The correction does what it is for (the squash is gone to 30 m; beyond that it is only half undone because DA2 hardly changes there). At 1.78 m with the legacy settings of the old table (pinhole formula, 1.45): 1.00 / 0.93 / 0.92 / 0.90 / 0.80 / 0.69 / 0.59 / 0.40.

*The 10.9 s Chest-0004 building:* depth 12.33 "building at 12 in 9" (the building-section call), ground-contact 12.50, **ground+depth 10.83 "building at 12 in 10"** (the target), correction only 12.33, horizon off 13.83. Run events (1.78 m): depth 68, ground-contact 73, ground+depth 75, E/F 74, horizon off 71; sources used (item-frames): ground+depth depth 10073 / ground 213 / fused 12279.

**Chosen defaults.** `objectDistance: "depth"`, `useHorizon: true`. The plan said: keep ground+depth as the default only if the user's ticks are no worse; they are clearly worse (12 lost + 7 moved + 1 ✗ back against 0 / 0 / 0), and the wall set got worse too (0.82/0.73 → 0.67/0.70), so the default is the v26.2.2 behaviour and the option is shipped (Lab settings, per run). Correction only would be the candidate to look at next (it fixes candidate 46 and the squash table; 1 tick lost, 6 moved by 1-2 steps, 2 ✗ back, wall set 0.83/0.68). Horizon off is much worse for the walls (recall 0.22): the map through the depth map has holes and the squash puts distant walls in the wrong cells, and it is shipped as a switch only.

**Tests.** Unit **606 passed, 6 skipped** (587 → 606: `tests/test_collision_v2623.py`, 19 tests: lens ground ray, curve fit / smoothing / hold / prior, fusion weights, no-contact / band, sanity gate, modes, `depth` byte-identical to v26.2.2 (stripped hash), horizon off keeps the depth distances, the map reads the curve and settings, map object bases per mode, map surfaces through depth, Lab settings round trip and pass-through). Re-pinned: version asserts → v26.2.3; `tests/test_collision.CONFIG` and the regression CONFIG pin `distance.objectDistance` = `depth` with a comment; `test_collision` settings keys (+ `objectDistance`, `useHorizon`); golden hash of `chest0004_review7` (only the version string and the two settings keys changed: `test_collision_v2623` proves the stripped hash is the v26.2.2 one); `test_collision_body` reads the default height from the config (user height 1.78 m, user correction 2026-10-25). Browser E2E (`tests/e2e/run.sh`, run with no analysis running): **68 passed**.

**Run `116731b3e5c2`** (CPU, v26.2.3, 1.78 m body calibration with the chest location, `objectDistance: depth`, Lab restarted after the bump, same request and id; worldmap built in 4.9 s, 5.2 ms/frame): 68 events (the `depth` row above), buildings spoken 10.83 / 12.33 / 26.33 / 35.00 / 54.50 / 89.84 / 139.84.

### Known / possible issues (shipped on purpose; user rule 2026-10-25: don't block)
1. **ground+depth and ground-contact are worse than depth on the user's ticks** (12 lost, 7 moved, 1 ✗ back; wall set 0.67-0.76 precision), so they are not the default. Candidates 46, 70 and 118 still fire as faces with both (the far trees / fence / building are mostly not "in contact" with a surface the walking region sees, or sit above the band); 168 is not a false face at 1.78 m even with depth. The correction alone fixes 46 only.
2. **The 10.9 s building is spoken at 10.83 s only with ground+depth**; with the default depth it is 12.33 s ("in 9"), as in v26.2.2 (known issue 3 there).
3. **The ground ray assumes a flat floor under a known camera height and a horizon that implies the pitch**; `ref` absorbs a constant error (0.8 on the legacy settings of Chest-center-0004, which is why that recording now has the body calibration), not a slope or a curb edge. The first build with the pinhole formula was biased 1.45 near and wrong at the image sides.
4. **The correction curve is binned by depth and fitted on the walking region only**: past the farthest road pixel it continues with the measured prior (DA2 saturates at 16-18 m, so one metre of depth there is 3-10 m of distance; corrected depths are capped at 45 m), and the DA2 reading of sky is 12 m. Between 30 and 60 m the table is only half corrected (0.73).
5. **Closing speeds (movers) still use the raw depth history**, so with the correction on a far mover's distance and its closing speed are in different units beyond 12 m.
6. **Horizon off:** the map through the depth map has holes at range (splat footprints are capped at 0.6 m), uses the plane-fit pitch only when the run has one, and the image rule's lane / pre-filter / tracking stay on the horizon (listed above); walls get far fewer faces (recall 0.22). It is a switch for A/B, not a recommendation.
7. **Height:** 1.78 m moved 2 ticks (49.67 curb, 114.33 pole) by one step threshold; the other fixtures were already measured at 1.78 m (4929 r4-6, chest0002) or on the legacy mount (r1-3, chest0004 r7/r8 in the unit tests), so only the run and those fixtures change with the config default.
8. Timing: the collision pass costs 14.4 → 15.8-16.1 ms/frame with the correction (+10 %); the map rebuild after a re-run adds 5 s.

## v26.2.4 — review tools: a click readout on the world map, a forward-only map and an Auto-fill that works (plan [`plans/v26.2.4.md`](plans/v26.2.4.md); user request 2026-10-25; collision + worldmap version bumped, Lab cleaned; no run re-created: the user reviews this version with fresh runs)

**Why.** The user will test the v26.2.3 depth options extensively next, so the review tools come first: "for improved review i'll need coordinates, type of region and type of item when i click anywhere on the map … unmapped areas should only return unmapped … speech auto-fill does not work, its rules are simple".

**What was built.**
- **Forward-only map:** the 200 × 200 snapshot of 0.1 m cells keeps its size, but the user now stands on the bottom edge (col 100 / row 200): 20 m ahead, ±10 m to the sides, nothing behind (was row 180 with 2 m behind). The 64 m fusion grid is unchanged. No collision rule reads snapshot rows behind the user (`corr_full` needs `ahead > 0`, the ghost's "passed" test uses the dead-reckoned world position, solid rays start ahead). The Lab's clock spokes, rings and ticks are re-centred on the new origin.
- **Separate layers:** `worldmap.npz` also stores `surface` and `object` (N × 200 × 200, 255 = none). They are the winning surface class and the winning object class of each cell, so an object no longer hides the surface under it. The combined `classes` layer that the collision rules read is unchanged. Maps built before v26.2.4 have no layers.
- **Click readout:** a click on the world map selects a cell (the marker stays across frames until the next click). A box below the map, not overlaid, shows the clock and steps, metres ahead and to the side, the grid cell, the region (surface) class with its safety level, and the object class plus nearby hazards items. A never-observed cell shows only `unmapped`. The data comes from the new endpoint `GET /api/runs/{id}/worldmap/cell?i=&col=&row=` (CONTRACTS §8.1). It replaces the hover readout.
- **Auto-fill:** (1) the form time becomes the playhead (the paused frame), always; (2) it picks the highest-priority object of that analysed frame: role final > danger > feature > context > none, then the higher safety level, then the fewest steps; (3) it fills the phrase, role and type, and never saves. Repeated clicks at the same time cycle to the next candidate. An empty frame says "nothing detected at this time" and still sets the time. With no run loaded it loads the newest finished run that covers the time.
- **Why Auto-fill didn't work (cause read from the code change; the build session's reproduction notes were not recorded):** it read the form's typed time instead of the playhead, and it stopped with "Load a run to auto-fill." whenever no run was loaded in the review panel. Safety level was also not part of the ranking.

**Collision output.** The same events on every fixture. The regression golden of `chest0004_review7` was re-pinned (`3d5d983c…`, was `e356b6ec…`): 2 of 120 frames differ in item values at the 20 m snapshot edge, now that the forward edge is 20 m instead of 18 m.

**Tests.** Unit **607 passed, 6 skipped** (new `test_forward_only_snapshot_and_separate_layers`; version asserts → v26.2.4; tests that pinned originRow 180 moved to 200). New browser E2E: `test_click_readout_mapped_and_unmapped_cell`, `test_autofill_populates_time_phrase_role_and_type_without_saving`. Browser E2E (`tests/e2e/run.sh`, after the Lab restart): **70 passed**.

**Lab.** The marker was already v26.2.4 (the version wipe ran on 2026-10-25), so the remaining test run `116731b3e5c2` was deleted by hand before the restart: the Lab starts clean for the user's fresh runs. Its default model is now `Yolo26m-sem-HackEye26.1-48-1280.pt` (commit 5477682, the HackEye-Models rename).

### Known / possible issues (shipped on purpose; user rule 2026-10-25: don't block)
1. **Old maps:** a `worldmap.npz` built before v26.2.4 has no separate layers; its readout shows only the combined class. The Lab was cleaned, so this only matters for maps copied in from elsewhere.
2. **Nothing behind the user is shown any more.** Rules that need it read the fusion grid, but a reviewer can no longer see what the map remembers behind.
3. **The DECISIONS entry was written at commit time from the plan and the code change.** The build session left no notes on worker deviations or measurements beyond the tests.

## v26.2.4 follow-up — Open issues panel and a Notes box in the Lab (plan [`plans/v26.2.4-followup-notes.md`](plans/v26.2.4-followup-notes.md); user requests 2026-10-27; no version bump, no Lab wipe)

**Why.** The user asked for "a freeform text box where i'll write reviewes, remarks and fix requests". While that was being built, they added: "above freeform review add open issues group with subgroups as presented before in here where i can click the issues and close and comment on them to be used here, similar to reviews."

**What was built.** Both panels sit at the top of the review panel. Open issues comes first and Notes below it.
- **Open issues (N open):** the same list and groups as `plans/v26.2.md`:
  - Open issues O1–O6
  - Needs your decision 5–9
  - Untested or technical debt 10–14
  - Long-term, on hold 15–17
  - Closed (items 1–4)
  
  Each row has Close / Reopen. A click expands its details and a comment box that autosaves like the review notes. The catalogue is `lab/issues.json` in the repo, kept by Claude together with the plan. The user's close, reopen and comment state is `LAB_DIR/issues-state.json`, which survives version wipes. CONTRACTS §9.5.
- **Notes:** one Lab-wide freeform document, `LAB_DIR/notes.json`, which also survives wipes. Each save keeps the previous text in `notes.prev.json`. It autosaves and retries when offline. **⏱ Insert time** adds `[<recording> @ m:ss.s · run <id>]` at the cursor. A save from a stale tab or device gets a 409 and a Load theirs / Keep mine choice, so nothing is overwritten silently. CONTRACTS §9.4.
- **Export:** `GET /api/reviews/export` now carries `notes` and `issues` (only the issues the user touched). Claude already reads that export at the start of every Lab task, so notes and issue actions are picked up exactly like reviews. Claude never edits the user's notes. A closed issue is moved to "Closed" in the plan and in the catalogue, with the user's comment as the reason.
- **No version bump:** this is Lab tooling with no change to analysis output, following the precedent of the v26.1.14 ETA and the v26.1.15 orientation follow-ups. The user's run `5fda5626e808` (0–454 s, 42 min on CPU) was kept.

**Worker notes.**
- A Sonnet worker built both panels. Opus wrote the plan, the issue catalogue and the docs.
- Opus added `DELETE /api/issues/{id}/state`. It resets one issue to the catalogue state, so the E2E cleanup leaves no "touched" marks in the export.
- Opus fixed two E2E test mistakes: a Playwright `arg=` keyword, and opening the collapsed Closed group before clicking Reopen.

**Tests.**
- Unit: **619 passed, 6 skipped**. New: `test_lab_notes.py` (6) and `test_lab_issues.py` (6).
- Browser E2E after the Lab restart: **75 passed**, with the new `test_notes.py` (3) and `test_issues.py` (2). The E2E tests back up the user's notes and issue state and restore them.
- Screenshots were checked at 1500 px and 390 px, with no horizontal scroll.

### Known / possible issues
1. With every group open, the issue list is long and pushes the notification list down the review panel. The section and each subgroup collapse, and the choice is remembered per browser.
2. The E2E notes restore writes the notes back, so `notes.json` gets a new `updatedAt` even when the text is unchanged. An open Lab tab may then show the conflict notice once if it had unsaved edits during a test run.
3. The issue badges use the id as written, so `O1` can look like `01` in the badge font.

## v26.2.5 — walls on the world map as solid faces, stale walls cleared (plan [`plans/v26.2.5.md`](plans/v26.2.5.md); user note in the Lab Notes box 2026-10-29; collision + worldmap version bumped, Lab wiped: run `5fda5626e808` removed)

**Why.** The user's note on run `5fda5626e808` (Chest-center-0004, ground+depth): "at time 0, building is detect on the right with representation of boundary on video image but only a few pixels on the world map … world map at around 1:45 and 2:00 should items when its definitly a wall like the bounding lines show, correct this issues." No speech reviews were exported, so there were no fixtures to save.

**Diagnosis (Opus).** (1) Frames 0–1 had no `depthScale` (the plane anchor needs 3 fits), so at 0 s the facade gave only horizon-placed contact bases: 72 cells. (2) Each object base was one edge pixel read alone; edge depth mixes the wall with what is below or behind it, and most bases sat on a sign, pole, tree, car or sky rather than the ground, so walls landed as dashes from 3 to 20 m. (3) The combined map's argmax let surface votes hide the thin wall line (115 s: 8,570 object cells → 1,492 shown). (4) Fusion only ever added object votes, so jittered faces accumulated into a cloud over the 6 s half-life.

**What was built (Sonnet worker, Opus review).**
- **Frame 0–1 depth scale:** the collision pass reports the frame's own plane-fit scale as `depthScale` on frames 0–1 (the anchor `a_now` itself is unchanged, so ego speed and items are not affected); the world map falls back to the nearest known scale of the run when a frame has none.
- **Wall faces (`faceClasses`):** per image column, the distance is the median depth of the bottom `faceDepthRows` 6 rows of the run (all object bases use this median now); ground+depth fusion only for bases standing on a surface; bases on sky dropped; running median over ±`faceSmoothCols` 3 columns with an outlier drop (`faceOutlierFrac` 0.25); adjacent columns within `faceJoinFrac` 0.2 (gap ≤ `faceJoinCols` 2) are joined by a rasterised line `faceThicknessM` 0.3 m thick.
- **Objects win their cells:** an object class wins a combined cell when the object votes are ≥ `objectWinShare` 0.35 of the total. Its `conf` is from the object weight (otherwise it would sit under `mapMinConf`).
- **Negative evidence:** cells the current frame sees as ground multiply object votes by `objectClearFactor` 0.3, and so do the cells along each face column's ray up to the face minus `objectClearMarginM` 0.3 (`objectClearRays`). Cells within the margin of the frame's own objects, and cells nearer than the last image row's ground + `objectClearBottomM` 0.5 (objects whose base just left the image, e.g. a pole being passed), are not cleared.

**Before → after on run `5fda5626e808`** (map built in memory; scatter = building + wall cells > 0.5 m from up to 3 RANSAC lines):

| t (s) | combined building | combined wall | fused object cells | fused scatter |
|---|---|---|---|---|
| 0 | 72 → 420 | 0 → 12 | 72 → 432 | 0 → 19 |
| 1 | 957 → 1313 | 6 → 9 | 1073 → 1328 | 461 → 314 |
| 3 | 1941 → 2048 | 15 → 19 | 2415 → 2119 | 1235 → 754 |
| 105 | 2248 → 2138 | 512 → 194 | 4468 → 2304 | 3045 → 1101 |
| 115 | 1492 → 1296 | 15 → 41 | 8647 → 1860 | 6141 → 898 |
| 120 | 3376 → 4247 | 463 → 538 | 9056 → 5798 | 6258 → 3187 |

At 0 s the right facade is a continuous line; at 105 s the walls are thin lines at 15–16 m instead of a cloud. World map 6.8–7.3 → 10.8 ms/frame mean (p95 7.5–9.1 → 12.5).

**Collision output.** `chest0004_review7` window 0: 13.50 "building at 11:45 in 8" → "building at 12 in 8" (same time and steps); beep 15.33 "5→4 steps at 12:15" → 15.67 "5→4 steps at 12". The first map face of the 10.9 s building is at ~11.5 s (was 12.33). Goldens re-pinned (`GOLDEN_V2622` `7cac303f…`, `GOLDEN_CHEST0004_REVIEW7` `d301fe13…`; both also carry `depthScale` on frames 0–1). The 4929 reviews and every other pinned test are unchanged. Worker deviations: frames 0–1 (not only 0) lacked a scale; the object-win `conf` rule above; a synthetic pole fixture got vertical object depth (`_vertical_objects`) because the bottom-rows median misreads a depth map that gives every row the ground distance; the ray clearing and the bottom band were needed (with ground clearing only, scatter stayed 3408 / 6216 at 105 / 120 s).

**Tests.** Unit **629 passed, 6 skipped** (8 new: noisy facade → one line, outlier column dropped, base on sky dropped, thin wall wins against surface, depth-scale fallback, frame-0 scale seeding, stale wall cleared by seen ground, current wall protected by the margin, face ray clears free space). Browser E2E **75 passed**.

### Known / possible issues (shipped on purpose; user rule: don't block)
1. **Stale votes where nothing is seen:** cells the current frame neither sees as ground nor covers with a face ray keep old wall votes until they decay (120 s: a wedge behind the hand holding the cane).
2. **Fewer wall cells at 105 s:** barrier-wall cells in the combined map are 194 (512 before). Most of the old ones were the stale cloud, but some real wall may be cleared too; not checked cell by cell.
3. **Far false faces are more visible:** faces are now lines, so the DA2 far-range squash (O1) draws clearer false walls at 6–12 m.
4. **Map cost +50%:** 10.8 ms/frame mean (was ~7).
5. **Horizon off:** the `objectClearBottomM` band uses the horizon formula, an approximation when the run has the horizon switched off.

## v26.2.6 — world map built with the run, wall lines always on, cleaner readout, selectable items (plan [`plans/v26.2.6.md`](plans/v26.2.6.md); user note in the Lab Notes box 2026-10-30; Lab version bumped and wiped: run `5fda5626e808` removed; collision + worldmap output unchanged)

**Why.** The user's note on run `5fda5626e808` (Chest-center-0004, v26.2.5): build the map when collision detection finishes and drop the Build button; wall lines always on; the "Beyond 20 m (low trust, …)" line in the click readout showed for almost any cell, even right in front of the user, and said more than was asked; the object at 12:30 / 1.5 m ahead / 0.5 m right should be selectable, but a click read the sidewalk under it; no white circle for buildings (cells and wall lines are enough). No speech reviews were exported, so there were no fixtures to save.

**Diagnosis (Opus).** The job ran only the collision pass; the map came from `POST /worldmap` (the button). The "Beyond 20 m" line listed every hazard of the frame past 20 m / ±10 m, whatever the cell. At 0 s the obstacle is a danger item at 1.58 m / 0.58 m right, drawn as a dot, but the map's object layer is empty there (cells 105,183–185 = none, 104,185 = sidewalk), so the readout led with "Region: flat sidewalk · Object: none".

**What was built (Sonnet worker, Opus review).**
- `_run_job` runs `worldmap_pass` after `collision_pass`, before the run is done (a failure is logged; the run still finishes). `POST /collision` always rebuilds the map. `POST /worldmap` stays as an API; `#wmBuild` is gone.
- `#wmRules` and its localStorage key are gone: the wall lines, face and edge cells are always drawn.
- The readout's "Beyond 20 m" line is removed.
- A click within an item marker's drawn radius (at least 8 CSS px, danger ring included; nearest wins) selects the item and snaps the selection to its cell. `Object:` names the item (class · role · track · distance source), plus `map: <class>` when the cell has one; it follows the item by track id while it stays on the cell. Without a hit: the map's object class, else the nearest marker covering the cell, else "none".
- Items of class building, structure bridge and structure tunnel get no marker (dot, ring, snap line, cross). Their cells still read them on a click.

**Tests.** Unit **632 passed, 6 skipped** (3 new in `tests/test_worldmap_job.py`: re-run builds a missing map, re-run survives a failing map pass, the job helper builds / swallows failures). Browser E2E **76 passed** (map present without a click, no Build / wall-lines controls, no "Beyond 20 m", a click on an item marker names it).

### Known / possible issues (shipped on purpose; user rule: don't block)
1. **Small objects missing from the object layer (O9):** the 0 s sidewalk-obstacle has no object cells on the map. Its marker is now clickable, but the map cells and the rules that read the map still miss it.
2. **Longer jobs:** a run finishes after its map is built (~11 ms/frame, about 30 s for a 454 s run at 6 fps).
3. **Buildings with role danger** show no marker any more; the danger is visible only through the wall cells and lines (and speech).

## v26.2.7 — the map through the lens, walls calibrate depth, buildings block the view, wall line on the building edge (plan [`plans/v26.2.7.md`](plans/v26.2.7.md); user note in the Lab Notes box 2026-10-31 + headsup "the wall correction can be used to correct depth calculation and help infer distance correction"; scope "map + spoken" chosen by the user; collision + worldmap version bumped, Lab wiped: run `5fda5626e808` removed)

**Why.** The user's note on run `5fda5626e808` (Chest-center-0004, v26.2.6): an unmapped gap between sidewalk and building "cannot exist", so the building edge should meet the sidewalk; the wall line should follow the building's edges; selected unmapped cells show no coordinates; at cells 95:109 and 66:89 sidewalk runs through a building, which a building would hide. No speech reviews were exported, so there were no fixtures to save.

**Diagnosis (Opus).** The gap was a lens error, not a depth error. At building bases that stand on a surface, depth / *pinhole* ground distance was 1.24–1.80, while depth / the *lens* ground ray (`groundfuse.ground_z`) was 0.86–1.14. Depth placed the building right; the map projected the sidewalk with the collision pass's pinhole formulas on a 118° fisheye, 20–80 % too near. The items' `lateralM` was pinhole too: about 45 % too wide a quarter of the image off centre. The spoken clock was already lens-correct (`bearing_deg`). Nothing stopped surface votes behind a building face. The depth correction curve was fitted on the walking region only and rarely reached past ~12.5 m. The yellow line was the face / edge test's fitted RANSAC line, not the building edge.

**What was built (Sonnet worker, Opus review).**
- **One lens ground geometry** (`groundfuse.ray_dir`, `ground_point`, `ground_pixel` (exact inverse), `lateral_at`). Rectilinear runs are unchanged, pinned bit for bit.
- **The map through the lens** (`lateralModel: "geometry"`): surfaces via `ground_pixel`; object bases' laterals via `lateral_at`; the `objectClearBottomM` band through the lens.
- **Items' lateral through the lens** (`distance.itemLens: "depth"`): an item with a depth distance takes the lateral of its base pixel's lens ray. Ground-distance items keep the pinhole formulas (their gait scale k, fitted on pinhole closings, absorbs the lens factor; `"all"` is an experiment, `"off"` the old behaviour for A/B).
- **Walls calibrate the depth** (the user's headsup): face-class bases standing on a surface give (depth, lens ground z) pairs (`worldmap.face_contact_samples`). They join the `Corrector`'s range bins only (not `ref`), each weighing `wallSampleWeight` 5. The report carries `wallSamples`. On run 5fda the curve's farthest bin went from a median of 11.45 m to 16.6 m (p90 15.5 → 21.4 m), with wall samples in 2328 of 2418 frames (median 77). It changes the ground-contact / ground+depth distances, not the default `depth` mode.
- **Building edge at the sidewalk limit** (`faceGroundContact`): a face base standing on a surface takes the lens ground-contact distance. `faceScaleOccluded`: the class's other bases take depth × the frame's median ground / depth ratio (≥ 10 bases, clamped to [0.6, 1.5]).
- **Buildings block the view** (`occluderClasses: ["building"]`, `surfaceHiddenFactor` 0.3): cells behind a building face, out to 20 m, lose surface votes, except cells the frame itself sees as ground. They are computed in 0.5° bearing bins (`hiddenBinDeg`), not per point ray, so there are no holes at range.
- **Gap closing** (`gapCloseM` 0.5, in `Fusion.snapshot`): an unknown cell between a surface and a face within 0.5 m takes the face class.
- **Lab:** `GET /worldmap` adds `faceClassIds` / `surfaceClassIds`. The yellow wall line is drawn on the borders between face cells and surface cells. The fitted `faceEdgeLines` are no longer drawn (they stay in hazards.json; the rule uses them). An unmapped cell keeps its coordinate line, then `unmapped`.

**Before → after on run `5fda5626e808`** (ray scan from the user every 0.5°, ±80°; after = the collision pass re-run in memory with the run's setting, then the map):

| t (s) | 0 | 1 | 3 | 10 | 30 | 60 | 90 | 105 | 120 | 150 | 200 | 250 | 300 | 350 | 400 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| gap rays | 91→3 | 61→2 | 118→3 | 13→0 | 15→20 | 9→4 | 34→0 | 38→3 | 4→17 | 0→0 | 12→10 | 0→0 | 8→1 | 0→0 | 0→0 |
| through rays | 17→57 | 64→70 | 84→93 | 108→73 | 92→83 | 87→43 | 154→91 | 124→119 | 245→123 | 176→163 | 66→39 | 98→46 | 39→66 | 44→33 | 321→0 |

The remaining gap rays at 30 / 120 / 200 s are runs of 17–129 unknown cells: areas never seen, not seams. The through rays at 0–3 s are one- or two-cell building slivers inside open sidewalk; at 150 s most are real sidewalk under a bridge. World map 10.8 → 14.4–15.2 ms/frame mean (p95 12.5 → 15.6–16.3).

**Collision output.** Goldens re-pinned: `GOLDEN_V2622` `7cac303f…` → `9e901793…`, `GOLDEN_CHEST0004_REVIEW7` `d301fe13…` → `9d7fdc9c…`; horizon-off agreement relaxed 0.97 → 0.95 (96.6 %). Across every fixture window (4929 reviews 1–6, chest0002 crosswalk, chest0004 reviews 7–8), speech + beeps with a 1 s tolerance: default `depth` 83 removed / 141 added of 349; `ground+depth` 92 / 121 of 320. User ticks reproduced (same text within 0.7 s; a rough score): `depth` **47 → 39** of 134, `ground+depth` 19 → 18. Split by cause (`depth`): item lens off → 45; building ground snap off → 40; both off → 43. Scaling the five lateral role caps (context, context-near, proximity, people, thin notice) uniformly by 0.85 / 0.7 / 0.6 gives 41 / 41 / 36, so a uniform rescale does not recover the ticks. Review 7: 13.50 "building at 12 in 8" → 13.0 "building at 12:15 in 5"; new 2.84 "building at 12:15 in 7"; 2.0 "person at 12:15 in 10" → 1.33 "person at 12 in 10". The full per-event list was produced at build time and is summarised here.

**Tests.** Unit **651 passed, 6 skipped** (19 new in `tests/test_worldmap_v2627.py`: geometry round trip, rectilinear pinned to the pinhole formulas, sidewalk and building meet on a fisheye scene, occluded facade scaled, wall samples extend the curve and leave `ref` alone, hidden surfaces cut, gap closing). Browser E2E **77 passed** (unmapped cell keeps its coordinates, meta names the face / surface classes, the wall line sits on the building edge).

### Known / possible issues (shipped on purpose; user rule: don't block)
1. **(O10) Speech regressions from the lens laterals:** the role caps in metres (`contextMaxLateralM` 2.5, `contextNearLateralM` 3.0, `proximityLateralM` 2.6, `peopleSpeakLateralM` 2.75, `thinNoticeLateralM` 2.5, `beepLateralM` 0.9) were tuned on the too-wide pinhole lateral. Ticks reproduced 47 → 39. Review 6: the two "should not be said" context obstacles at 132.34 / 179.5 are said again, and a soft proximity sound appears at 180.3. Review 8: 27.3 s reads "person standing at 11:30 in 8" (was "at 11:45 in 8"), a collision-left beep appears, 4 ticks are lost. Review 4: the 384.0 tick "obstacle at 1 in 4" is dropped. A per-rule retune is needed; `distance.itemLens: "off"` restores the pinhole laterals for A/B.
2. **(O11) Buildings said nearer:** facades now sit at their ground contact, about 1 m nearer than depth read them (review 7, 13.0 s "in 5" instead of "in 8"). Wall-base depth / ground reaches 1.7 at 105 s and 1.3 at 120 s, so which one is right is not verified.
3. **(O12) Through rays left:** thin building slivers inside open sidewalk early in a run, and real sidewalk under bridges. Unseen areas between a surface and a building more than 0.5 m deep stay unknown on purpose.
4. **Map cost +35 %:** 14.4–15.2 ms/frame mean (was 10.8).
5. **Still pinhole:** ground-distance items (`itemLens: "depth"`), the image lane geometry and `_closing_mps`.

### v26.2.7 follow-up — world map cache busting (no version bump)
**Why.** The user re-ran collision on the new `5fda5626e808` and saw the old map. The run id is deterministic, so the snapshot URLs were the same as the wiped pre-v26.2.7 run's, and the PNGs are served with `max-age=86400`: the browser kept the old tiles. The stored map was the new one (gap rays at 0 / 1 / 3 s: 3 / 5 / 4).
**Fix (Sonnet worker, Opus review).** `GET /worldmap` adds `builtAt` (the npz mtime in ns). The panel appends `?v=<builtAt>` to the snapshot PNGs, `pose.json` and `/worldmap/cell` (the server ignores it). `mask.png` / `classes.png` / `depth/{i}.png` are left as they are: a re-run never rewrites them, and new content means a new run id. Remaining risk: a wipe that re-creates the same id after a pipeline change without an `ANALYSIS_VERSION` bump. Unit 652 passed / 6 skipped; world map E2E 8 passed.

## v26.2.8 — collision re-runs with their own ids, kept side by side, compared A / B (plan [`plans/v26.2.8.md`](plans/v26.2.8.md); user request 2026-10-31; choices by the user: switch + A/B diff, always a new id, reviews per re-run, bump with wipe; Lab version bumped and wiped: run `5fda5626e808` removed; collision + worldmap output unchanged)

**Why.** The user: "i also need run id for collision re-runs, cause i will be comparing behaviours and results between multiple configurations". A re-run overwrote the run's only collision result. No reviews were pending, so there were no fixtures to save.

**What was built (Sonnet worker, Opus review).**
- **Collision runs** `c1`, `c2`, …: sequential per analysis run, never reused (`collisionSeq`; a deleted or failed id stays burnt; a forced re-analysis starts again at `c1`). Every re-run makes a new id, even with identical settings. Each lives in `runs/<runId>/collisions/<cid>/` (`hazards.json`, `events.json`, `worldmap.npz`, `collision.json` with the stored settings, the resolved settings, the overrides, a label and counts). The analysis job makes `c1`.
- **Config overrides:** `POST /collision` takes `{"overrides": {"collision": {...}, "worldmap": {...}}}`, dotted keys that must exist and keep their JSON type (422 otherwise). They are applied to in-memory copies for that pass only; the worldmap overrides reach the collision pass's online map (`run_collision(..., worldmap_config=)`) and `worldmap_pass`.
- **API:** every collision-reading endpoint takes `collision=<cid>` (missing = the latest); caches are keyed by (run, cid). New: `GET /collisions`, `PATCH` / `DELETE /collisions/{cid}` (409 for the only one or a reviewed one), `GET /collisions/compare?a=&b=` (differing settings / resolved / overrides keys, counts, and speech + beeps as same / changed / only A / only B, matched within 1.0 s, nearest first).
- **Reviews:** verdicts store `collisionId` and show under their collision run; the export carries `collisionId` with that run's settings, resolved settings and overrides. Added notes (`added` annotations) stay per recording (worker deviation: keeps the audio preview and counts stable).
- **Lab:** `#collBar` after the run badge (`#collSel` `c<n> · label or the settings that differ from c1 · HH:MM`, `#collLabel`, `#collDel`), kept per run in localStorage; **Config overrides** `#collOverrides` in the Collision settings box (Re-run selects the new id); a collapsed **Compare** section `#secCompare` above the timeline (A / B selects, settings table, counts, changed / only A / only B lists that seek on click).
- **Opus fix in review:** the compare panel rendered once per pending request (re-run, select and label save each asked), tripling its rows; only the latest request renders now.

**Tests.** Unit **664 passed, 6 skipped** (12 new in `tests/test_collision_runs.py`). Browser E2E **81 passed** (4 new in `tests/e2e/test_collision_runs.py`; the compare test passed after the fix above, together with the world map tests; the other 69 passed in the full run before it).

### Known / possible issues (shipped on purpose; user rule: don't block)
1. **Disk:** each collision run stores its own hazards.json (~28 MB) and worldmap.npz (~53 MB) for a 454 s run, so ~80 MB per re-run; delete the ones you no longer need.
2. **Added notes are shared** by every collision run of a recording (only verdicts are per collision run).
3. **Overrides are free text JSON:** only existence and type are checked, not the value range.


## v26.2.9 — world tracks in shadow mode: position, velocity and uncertainty per item, speech unchanged (plan [`plans/v26.2.9.md`](plans/v26.2.9.md); user question 2026-10-31 "mapping the image into the world map, maintaining its vector direction and speed for calculation (even when expected to be in image but missing) wouldn't it be a better less faulty and faster approach?"; approved "go for it"; Lab version bumped and wiped: run `5fda5626e808` removed; `collision.json` v26.2.9, `worldmap.json` unchanged)

**Why.** Opus's answer to the question: yes for consistency and persistence (not for speed: segmentation ~158 ms and depth ~60 ms dominate), provided the pose and metric positions are good enough. Step 1 builds the tracks next to the current pass, measures them and changes no speech. Steps 2 (movers decided by the tracks) and 3 (statics; ghosts, coasting, snapping folded in; decisions by time to collision) follow once the numbers hold.

**What was built (Sonnet worker, Opus review).**
- `src/worldtracks.py`: a constant-velocity Kalman filter per item in the `_WorldMemory` frame (`[x, y, vx, vy]`, 4 x 4 covariance, white-acceleration noise 0.05 static-like / 1.5 movers), measurements located with the current pose (range sigma 12 % of distance, x2 off depth; bearing sigma 1 deg), Mahalanobis gate 9.21, re-identification of a new image track against unseen world tracks of the same family, states `seen` / `out-of-view` / `missing` / `dropped` (out-of-view from the field of view, behind the user, below the bottom row, or hidden by the online map; coasts 4 s; missing dropped after 3 frames), and a path test per track (closest approach, `onCourse`, `ttcS`).
- `run_collision` hooks (`collision.py`): the step runs after the world-memory link, only reads items; `hazards.json` gains per-frame `worldTracks` and top-level `worldTracksSettings`. Events are byte-identical (hashes of v26.2.8 pinned in `tests/fixtures/worldtracks_baseline_v2628.json`; hazards goldens re-pinned with the new keys, one comment per pin).
- `collision.json` `worldTracks` block (all parameters, `enabled`). Lab world map panel draws the tracks under the item markers (ring, velocity arrow, state style, closest-approach line when on course) and a click adds the `World track W12 · ...` line (CONTRACTS 7.11b and the world map panel).
- `tools/worldtracks_metrics.py <runId> [--collision cid] | --dir | --fixtures`.

**Metrics (fixtures, ground and depth modes, 8290 frames, 303,538 track-frames).**
1. Pose drift proxy (static-like tracks seen >= 2 s, ideal ~0): point-like (poles, signs, obstacles, vehicles) 1231 tracks, world speed median 0.475 m/s, p90 1.155 m/s, position spread median 0.38 m, p90 1.31 m; all static-like 2058 tracks: 0.448 / 1.08 m/s, spread 0.37 / 1.30 m. This is not near 0: pose and distance noise still leak into the velocity.
2. Continuity: 2.4 image tracks per world track on average, 26,913 re-identifications, gap median 0.17 s (p90 0.83 s), prediction error at re-acquisition median 1.25 m (p90 3.92 m).
3. Agreement with today's `danger` role vs `onCourse`: movers 88.7 % of item-frames agree (463 danger and on course, 1247 danger not on course, 3623 on course without danger); statics 91.1 % (536 / 245 / 6145); 27 % of mover danger frames and 69 % of static danger frames are on course; 717 danger frames had no track.
4. Missing: 15.1 % of track-frames `missing` (45,962; top classes curb, vehicle, barrier wall, pole, fence, vegetation), 120,292 out-of-view; 13,708 tracks dropped after missing, 8,577 dropped otherwise.
5. Cost: 1.35 ms per frame (p95 2.2 ms).
The Chest-0004 run was wiped by the version bump before a collision re-run with world tracks existed, so there are no run-mode numbers.

**Tests.** Unit **674 passed, 6 skipped** (new: `tests/test_worldtracks.py`; the Chest-0004 review7 golden in `tests/test_orientation.py` re-pinned to 2dab88b7... for version v26.2.9 plus the additive `worldTracks` / `worldTracksSettings` keys; `tests/test_collision_v2623.py` proves the stripped hash unchanged). Browser E2E **82 passed** (new `test_world_tracks_are_in_the_hazards_drawn_and_read_on_click` in `tests/e2e/test_worldmap.py`).

### Known / possible issues (shipped on purpose; user rule: don't block)
1. **World tracks fragment.** On Chest-0004 c2, frames 0 to 0.33 s, many tracks went `missing` and were replaced by new ids (W4 -> W29 for the same sidewalk-obstacle; W10, a person, was `missing` while being re-detected). Re-identification and gating need tuning before step 2. The fixtures agree: 2.4 image tracks per world track and 15 % `missing`.
2. **Static velocity is not ~0** (median 0.45 m/s for static-like items, spread 0.37 m): the user's pose uncertainty and the distance noise are not modelled, so statics get spurious speeds; the `onCourse` call of statics is therefore noisy.
3. **Re-acquisition error** is 1.25 m median (p90 3.9 m), larger than the gate's expectation for movers; `missing` is dropped after 3 frames, so many true re-appearances open a new track.
4. **Movers: 27 % of danger frames are on course** by the tracks; the pass's danger role and the tracks disagree most for movers, which step 2 must resolve.
5. The tracks are skipped for lane parts, ghost and coasting items and for building / bridge / tunnel, and need a motion track (pose); without it `worldTracks` is empty.


## v26.2.10 — the map keeps facts only, close people are separate items, collision re-runs are jobs, runs group their collisions, items are selectable as a whole (plan [`plans/v26.2.10.md`](plans/v26.2.10.md); user notes in the Lab Notes box 2026-11-03, approved "check notes and go for it"; Lab version bumped and wiped: run `5fda5626e808` removed; `collision.json` + `worldmap.json` v26.2.10)

**The user's Notes (verbatim, 2026-11-03).**
1. "When collision is re-running, its missing a cancel button and progression bar just like analyse does."
2. "Make runs into a subgroup presented as is, move collisions inside the run maintaining capacity to label and delete."
3. "objects/items in both video output and world map should be clickable and selected as a whole with hover information on mouse hover."
4. "world map is a matrix representation of the world as seen now, it shows assumed terrain when that information is not available in its history. at 0 there are 3 people detected, only 1 appears on the map, please do correct me if i'm wrong."
5. "areas on the map that are obfuscated by objects and not yet seen should not be infered, map must only show facts. this facts can obviously be wrong and correct along the way, but like any map new information must be confronted with previous information for validation and truth resulting from it should be maintained and presented. so if a sidewalk is visible in one frame up to 40m but obfuscated on the next because a person or a car is hiding it it should still be there because we haven't travelled the 40 m it takes and its obviously bound to appear in a later frame. if needed ask me for specific times of correct and incorrect situations."
(Follow-up from the user: "don't store sidewalk or anything over 20m, since its the world map limit, the 40m reference was a way to explain not a request": the range stays 20 m.)

**Diagnosis (Opus, run `5fda5626e808` c2, Chest-0004).**
- **3 people at 0 s, 1 on the map: the user is right.** Three people stand close together (two side by side, one against the wall); the segmentation gives one connected `person` region (249 cells of the 240 x 135 grid, cols 101-119, rows 39-60), so the pass makes one item (track 14, 6.0 m, -1.04 m) and the map one marker. A semantic model has no instances; the pass must split the region.
- **"Assumed terrain" = history that is no longer true, drawn where the camera sees something else.** At 10 s and 20 s the map shows road straight ahead while the frame sees sidewalk with the road to the left: the dead-reckoned heading drifts, the old road votes are rotated under the user, and the fusion *adds* the new sidewalk votes to them (6 s half-life), so the old class can still win a cell the camera sees right now. Nothing confronted the new observation with the stored one.
- **Forgetting what was seen:** every vote decayed (half-life 6 s) whether the cell was visible or not, so a sidewalk hidden by a car for a few seconds faded.
- **Inference that is not a fact:** gap closing (`gapCloseM` 0.5: an unknown seam between a sidewalk and a wall became wall) and the wall thickness written away from the user (`faceThicknessM` 0.3: the back of a wall is never seen).
- **Re-run collision** was a blocking request (~70 s with the map): no job, no progress, no cancel.

**What was built (Sonnet workers, Opus planning and review).**
- **A. The map keeps facts only (`src/worldmap.py`, `worldmap.json`).** The Observer returns a `seen` mask beside `obs`: a cell is seen when a surface pixel or an object base of this frame lands on it; a cell behind a mover, an object or a building, outside the field of view, nearer than the bottom row or beyond 20 m is not seen. `decay: "none"` (the old path stays behind `decay: "time"`): a cell that is not seen keeps its votes. **Confrontation:** in seen cells the votes of every other class of the same layer are multiplied by `conflictFactor` 0.4 before the new vote is added, and the cell's total is capped (`voteCap` 6.0, with a per-layer cap), so a long history cannot outvote the present for more than a frame or two. No inferred cells: `gapCloseM` 0, `faceThicknessM` 0.1 (one cell, writes 2 cells), the occlusion behind a building keeps its own `hiddenThicknessM` 0.3. **Pose alignment** (`poseAlign`): before fusing, heading offsets within +-2 deg and shifts within +-0.3 m of the dead-reckoned pose are scored on seen surface cells against the stored map; the applied correction is the median of the last 6 proposals (`alignWindow`), at most 0.5 deg / 0.1 m per frame, only when it beats the unshifted pose by `alignMinGain` 0.01 over at least 500 cells; `worldmap.npz` and `pose.json` gain `alignDeg`, `alignM`, `agree`, `agreePrior`. The collision pass's own `_WorldMemory` is not corrected. Tool: `tools/worldmap_agreement.py`.
- **B. People that touch are separate items (`src/collision.py`, `collision.json` `personSplit`).** A `person` / `rider` component wider than 1.4 x the image width of a 0.55 m person at its distance is cut at local minima of its column-height profile (heads are peaks) and at depth jumps over 0.6 m between columns; no cut under 8 columns, pieces of at least 3 columns (0.25 m), narrower pieces merge into a neighbour. Each piece has its own bbox, outline, distance, lateral and track.
- **C. Lab.**
  - *Collision re-run as a job* (`lab/collisions.py` `Job`, `analysis.collision_pass` / `worldmap_pass` with `job=`, `run_collision(progress=)`): `POST /collision` returns at once with the new doc in `status: running`; `progress` 0-0.4 is the frame loop and 0.4-1.0 the map pass; `POST /collisions/{cid}/cancel` stops it between frames (directory removed, id burnt); `status` running / done / cancelled / error; one job at a time (409), never with an analysis (an analysis submit during a job is refused, and `cancel_all` / the version wipe cancel the job); a `running` doc without a live job reads `error` (`interrupted`); an `error` row can always be deleted. Existing callers (tests, the sound tuner's Apply timing) wait for `done`.
  - *Runs as groups:* each run in Past runs is a collapsible `<details>` group (header = the run as before); its collisions are rows with label (editable), version, counts, status tag, progress + Cancel while running, A / B buttons for Compare, select, Delete. The header bar `#collBar` (`#collSel`, `#collLabel`, `#collDel`) is gone; the Compare selects list the done rows.
  - *Items selectable as a whole* (`js/selection.js`, `overlay.js`, `worldmap.js`): hover tooltip (class, role, track, distance m + steps, clock, distance source, world track id + speed matched by `trackId`), click selects with the whole outline highlighted and followed by track id, Esc / empty click clears; on the map every item is drawn as a footprint segment across its width (bbox edges through the lens), movers keep their diamond; a click on an object-layer cell with no item selects the 8-connected same-class region of the snapshot shown (outlined, hover: class, cells, nearest m, clock range); the selection is linked between video and map and leads the readout under the map.

**Numbers (Chest-0004 0-454 s, run `5fda5626e808`, wiped by the bump).**
- **Agreement** (share of seen cells, to 20 m, where the map equals the frame's own current observation), mean / p10: old v26.2.9 **0.787 / 0.647**; new **0.877 / 0.794**; new with time decay 0.884 / 0.803; new without confrontation 0.792 / 0.658; seams + thickness back 0.877 / 0.792; no alignment 0.873 / 0.785. Prior (predictive) agreement: old 0.766 / 0.588, new 0.835 / 0.687. **Confrontation is the gain;** the metric cannot reward persistence or alignment (it compares with the current frame), so those two are judged by construction and by the unit tests. Cost ~18.3 ms/frame old vs ~19.5 new (busy machine).
- **Tuning against the plan:** `alignMinGain` 0.01 (0.03 lagged); applied correction = median of the last 6 proposals, at most 0.5 deg / 0.1 m per frame. Chest-0004's dead-reckoned heading drifts ~0.8 deg/s (+80 deg at 100 s while walking straight); the corrected heading is 0.2 deg off at 60 s and 2.4 deg at 90 s; the accumulated correction is -178 deg by 450 s.
- **People split:** Chest-0004 0 s -> 3 people (target 3), 5 s -> 3; person items on the run 3384 -> 3646 (277 of 2724 frames changed); fixtures 10,906 -> 12,144 person-item frames. Over-splits seen: hand + cane at 127 s, a speck beside a woman at 234 s, some far pairs at 65 s.
- **Speech / beeps over 42 fixture windows** (speech / beeps): old 283 / 254; map only 275 / 255; split only 284 / 261; both 273 / 265. Windows changed: map 18, split 21, both 28. Examples: gone "building at 12:15 in 6" 25.3 s and "sign at 12:30 in 7" 379.8 s; reworded "obstacle at 12 in 7, crosswalk at 12 in 6" 35.3 s, "poles at 11:15 and 12:15 in 3" 351 s; split grouping "person at 12:30 and 12:45 in 5" 114.3 s. Chest-0004 fixtures review7 / review8: speech identical, beeps differ. Full Chest-0004: old 89 speech / 192 beeps, new 90 / 190. The goldens were re-pinned (older tests run on v26.2.9 settings via conftest, the `*_v26210` tests on the shipped ones).

**Tests.** Unit **691 passed, 6 skipped** (new: `tests/test_collision_job_v26210.py`, 6 tests; `test_collision_runs.py` and `test_worldmap_job.py` wait for the job). Browser E2E **86 passed** (4 new: re-run progress + Cancel in its row, row / label / delete inside the run's group, hover tooltip on a video item with click selecting it on the video and marking the same track on the map, click on a wall region outlining it; the collision-run tests drive the rows).

### Known / possible issues (shipped on purpose; user rule: don't block)
1. **The road still shows ahead at 10 s and 20 s** (O13). The single-frame observation itself already puts it there, so it is the ground projection geometry (horizon, pitch, lens lateral), not history. Needs your timestamps of correct and incorrect places.
2. **Alignment corrects only drift the map can see** (O14); unverified after real turns. The accumulated -178 deg over 450 s means the dead-reckoned heading is far off, and the collision pass's own `_WorldMemory` is not corrected.
3. **The depth-jump cut of the people split is skipped for relative depth** (O15).
4. **Over-splits** (O16): hand + cane at 127 s, a speck beside a woman at 234 s, some far pairs at 65 s.
5. **Only the `*_v26210` tests see the shipped behaviour** (O17); older tests run on v26.2.9 settings pinned in `tests/conftest.py`.
6. **Collision job:** it runs in a thread of the Lab process; a restart during a job leaves a row that reads `error` (`interrupted`) until deleted. Progress weights (0.4 frame loop, 0.6 map) are a guess, so the bar is not linear in time.
7. **Region selection** needs the cell endpoint to report an object on the clicked cell, and re-grows from the seed cell per snapshot: when the seed no longer has that class the region disappears (the readout says "not in this snapshot"). Hover info is shown only for the selected region, not for unselected ones. Item footprints are clamped to 6 m per side.

## v26.2.11 — the camera's own sensors (gyro heading, gravity horizon, GPS checks), one pose, world tracks you can predict from, collisions from the map (selectable), speech still true when it ends, emoji markers (plan [`plans/v26.2.11.md`](plans/v26.2.11.md); user notes in the Lab Notes box 2026-11-03, approved "notes are done. go for it all", then "please check the entire clip metadata, i already thought you were doing so, to get as much relevant information for this project as possible and correctly handle navigation"; Lab version bumped and wiped: run `5fda5626e808` removed; `collision.json` + `worldmap.json` v26.2.11)

**The user's Notes (2026-11-03, summarised; verbatim in the plan).** 1: factor in how long the phrase takes so the information is still true when it ends (the user's speed and the item's speed), using the world map; fix tracking first. 3: ground-contact / ground+depth do nothing with Use horizon off: grey out / warn, show the effective mode. 4: plain emoji for people, bikes, vehicles and objects. 5: collisions from the world map, staged (a: foundations; b: map path selectable and scored; c-e later).

**Clip metadata (Opus survey, then W1).** All 19 clips are a GoPro HERO5 Black (FIRM HD5.02.02.60.00) with GPMF telemetry: gyro ~394 Hz, accelerometer ~197 Hz, GPS 18 Hz (fix, DOP, UTC), shutter / ISO, temperature. No GPS at all on the 4K clips (Chest-0001, Chest-0007, Head-0002); DOP median 1.3-2.4 on Chest-0002/0003/0006/0008 and Head-0001/0003..0011; Chest-0004 3.3 and Chest-0005 3.35 (weak). No HiLight tags. The camera clock is wrong (2015); GPS UTC is right.

**What was built (Sonnet workers W1, W3, W4, W2; Opus planning, metadata survey, review).**
- **W1 sensors and pose.** `src/sensors.py` (GPMF parser, sample times, cache `LAB_DIR/sensors/<rec>.npz`, kept across wipes, 80 MB for 19 clips); heading = integrated yaw rate about gravity (`ego.headingSource` auto = imu when present), gyro bias from stationary spans, gyro-to-video offset -0.10 s (cross-correlation peak -0.08 s; map-agreement plateau -0.08..-0.12); GPS slow corrections (`ego.gps`: course pull, tau 30 s, and step-length scale, only with fix 3 and DOP <= 2.5); accelerometer cadence and stationary (`cadenceSource`, `stationarySource` auto = imu); gravity pitch / roll per frame (`pitchDeg`, `rollDeg` in the ego block); `horizon.source` image | gravity | fused; roll correction built, off (`ego.rollCorrect`). `ego.onePose` auto: the collision pass's world memory and world tracks use the online map's corrected pose. `tools/sensors_report.py`. Without sensors the pass is byte-identical to v26.2.10.
- **W4 world tracks and O13.** Extended classes (curb, crosswalk, walls, fences, guard-rail, divider, vegetation, terrain) get no point track (the map holds them); pose noise in the gate after a gap; static-like velocity damping (0.5 per s unless the innovations are directional for 1 s) with promotion to mover; missing tracks dropped after 3 frames AND 1 s, revivable for 1 s, one-to-one re-identification with a class-mismatch cost; `trusted` per track (seen >= 0.5 s, sigma <= 0.5 m, speed sigma <= 0.3 m/s). Every switch can be turned back off (`--legacy` in `tools/worldtracks_metrics.py`). `tools/ground_diag.py`.
- **Opus default:** `horizon.source` = gravity (W4: the depth-implied horizon correlates 0.73 with the gravity pitch, 0.31 with the image horizon; residual 4.0 vs 5.6 rows; at Chest-0004 20 s the image horizon sat below the distant cars' ground contact, so ranges with Use horizon on were ~1.45x too far). Falls back to the image horizon without sensors.
- **W2 collisions from the map and predictive speech.** `source.mode` image (default) | map: statics not judged by the face / edge test take the nearest cell of their 8-connected map region; movers with a trusted world track take its position and velocity; safety net: items within 3 steps, tracks younger than 2 frames, untrusted tracks and tracks more than max(3 m, 0.35 x distance) from the image position stay on the image; hazards items carry `source` map | track | image in map mode. `speech.predictive` (on by default): each item is said at its position predicted for the end of ITS OWN mention in the phrase (0.2 s latency + words up to it / (2.8 words/s x speech rate)), the user walking straight at the ego speed, statics still, movers with a trusted world track moving; an item that would be passed (< 0.3 m ahead) is dropped; events keep `predicted: {dt, phraseS, dts, steps, clock, fwd, right, stepsNow, textNow}`. Beeps unchanged. `tools/collision_score.py`.
- **W3 Lab.** Ground-contact / ground+depth greyed while Use horizon is off (hint "needs Use horizon: falls back to depth"; switching the horizon off moves the select to depth); `objectDistanceEffective` in the collision doc and hazards settings, the row says e.g. `ground-contact -> depth (horizon off)`. Plain emoji on the world map (person 🚶, rider 🚴, animal 🐕, vehicle 🚗, bus 🚌, truck 🚚, traffic lights 🚦, signs 🪧; others keep their marker; world tracks the same emoji, faded when unseen). Re-run selects: Collision source, Predictive speech, Heading, Horizon, Cadence (default "(config default)" = no override), shown as tags in the row.

**Numbers.**
- **Heading vs GPS course** (8 s windows, >= 6 m travelled, fix 3, DOP <= 2.5), MAD / p90 / trend per 100 s: Chest-0004 flow 71 / 76 / +35, gyro 14.3 / 20.8 / +5.6, gyro+GPS 9.5 / 35.9 / -2.8; Chest-0002 0-180 s flow 5.9 / 22 / -54, gyro 2.1 / 5.6 / -22, gyro+GPS 1.6 / 3.6 / -10. The map's heading correction over Chest-0004 fell from -112 deg (flow) to +9 deg (imu); map agreement is about the same (agree 0.889 flow vs 0.887 imu; agreePrior 0.870 vs 0.861).
- **Speed:** cadence is right (accelerometer and image agree); the step length is not: over good-GPS 10 s windows on Chest-0002/0006/0008, Head-0001/0003 the user's step is 0.81-0.85 m (p10-p90 0.76-0.88; cadence-GPS speed correlation 0.83-0.96) vs the prior 0.415 x 1.78 = 0.739 m, so without good GPS the Lab's speed is ~12 % low and spoken steps ~12 % high. `ego.gps.speedScale` corrects runs with good GPS; `body.stepLengthRatio` is unchanged (your decision, O18).
- **World tracks, Chest-0004 0-454 s** (legacy -> new): static-like speed median 0.38 -> **0.06 m/s** (target < 0.15 met; the damping does it); re-acquisition error median 0.65 -> 0.68 m (target < 0.6 not met: bounded by the 12 % range noise); image tracks per world track 2.44 -> 2.79 and missing share 8.9 -> 16 % (more linking across gaps and the 1 s hold; tracks dropped after missing 2265 -> 653); trusted 27 -> 36 %. Fixtures (no IMU): static speed 0.46 -> 0.09 m/s; cost 1.47 -> 1.05 ms/frame. Speech unchanged by the tracks in image mode (events byte-identical).
- **O13 (road ahead at 10 s / 20 s):** not a geometry bug. With depth surfaces the observation is within ~0.3-0.5 m of the image; at 20 s the road edge is 0.5-0.7 m left of the centre line (the sidewalk narrows at a tree), touching the corridor. The image horizon was wrong there (see the gravity default).
- **Speech, fixtures (27 windows, 104 ticks)**, speech / beeps / exact ticks / label ticks: image + predictive off 155 / 98 / 18 / 25; image + on 131 / 98 / 2 / 19; map + off 165 / 124 / 16 / 24; map + on 141 / 124 / 2 / 18 (~24 ms/frame for all). Exact tick matches fall because your ticks pin the old numbers.
- **Chest-0004 re-runs:** image + off 90 speech / 215 beeps, image + on 64 / 215, map + off 98 / 263, map + on 72 / 263. Examples (off -> on): 1.17 s "sign at 12:15 in 5, pole at 11:30 in 8" -> "sign at 12:30 in 4, pole at 11:15 in 4"; 11.66 s "building at 12:15 in 6" -> "building at 12:30 in 2"; 25.83 s "building at 12:15 in 4" -> "building at 1 in 1 step"; 45.50 s "person approaching at 12 in 9" -> "... in 4"; 59.33 s "person approaching at 11:30 and 11:45 in 8" -> "... at 10:45 and 11 in 2". Dropped as passed: 9.49 s "building at 1:30 in 2", 108.66 s "pole at 11:45 in 3", 112.33 s "crosswalk at 12 in 4".

**Tests.** Unit **731 passed, 6 skipped** (new: `test_sensors_v26211.py` 12, `test_worldtracks_v26211.py` 7, `test_collision_v26211.py` 15, `test_lab_v26211_ui.py` 6; older modules keep predictive off via conftest; the Chest-0004 review7 golden in `test_orientation.py` re-pinned for the version and world-track keys only). Browser E2E **89 passed** (3 new: greyed modes + hint + effective-mode row, emoji on the map, re-run form overrides with a map re-run and its tags; `test_removed_system_phrase_is_not_spoken` now compares the spoken form, "curb" -> "kerb", which predictive speech exposed).

### Known / possible issues (shipped on purpose; user rule: don't block)
1. (O18) **Step length prior too short** (0.739 vs ~0.84 m measured by GPS): spoken steps ~12 % high on runs without good GPS. Raising `body.stepLengthRatio` to ~0.47 is your call.
2. (O19) **Predictive speech** drops 26 of 90 phrases on Chest-0004 (items passed before their mention ends) and changes most numbers; `wordsPerSecond` 2.8 is uncalibrated (no client log carries speak start / end); it ignores turns during the phrase.
3. (O20) **Map source** (not default) adds beeps for poles / signs beside the path whose map region touches the corridor (+26 on the fixtures, 263 vs 215 on Chest-0004); map-only statics and track-only movers reach speech only through the ghost / coast paths; "nearer distance wins" is not implemented.
4. (O21) **World tracks:** re-acquisition error 0.68 m median (target 0.6); missing share and image tracks per world track rose (by design of the hold and the re-id); the depth-scale uncertainty per distance source is not modelled.
5. (O22) **Gravity horizon** is the default on sensor runs: speech differs from the image horizon (Chest-0004 98 vs 92 speech in W1's A/B); roll correction is off, its sign unverified.
6. (O23) **Heading where nothing can check it:** Chest-0004 400-454 s, gyro -330 deg vs flow -175 deg with no usable GPS; one gyro-to-video offset (-0.10 s) for all clips.
7. (O24) **Heading switch changed the speech:** Chest-0004 90 / 167 (flow) -> 94 / 217 (imu) speech / beeps, mostly ~30 more building beeps; unreviewed.

**Follow-up (2026-11-04):** note 4 (emoji markers) reverted at the user's request (not working for them); the map draws the dot / diamond markers again.

## v26.2.12 — c2 as the default, GPS step length, speech and beeps only inside the lane, walls being followed stay quiet, "blocked ahead", Lab notes (plan [`plans/v26.2.12.md`](plans/v26.2.12.md); user Notes 2026-11-07 + review 9; approved "O18: always go with sensors when they are available, so gps. go for it"; Lab version bumped and wiped: run `5fda5626e808` removed; `collision.json` v26.2.12, `worldmap.json` unchanged)

**Why.** The user's Notes (verbatim in the plan): 1 beep repeats not shown; 2 make c2 the default; 3 objects above the horizon not selectable; 4 1.25x default speech speed; 5 mark predicted phrases with when they start and when they apply (clickable), and take into account that not knowing which phrases were predicted likely affected the review. O18 decided: GPS step length whenever available. Review 9 (run `5fda5626e808` c2, Chest-center-0004, reviewed 0-26 s: 16 ✓, 1 ✗, 5 ⊘, 2 added) saved as fixture `chest0004_review9` (window 0-30 s; motion to 150 s and the GPMF sensors to 156 s because the gyro bias and GPS course need the long span; depth unquantised for exact replay; annotations carry `predicted`). Replay with v26.2.11 rules reproduces the stored c2 events exactly (8 speech / 17 beeps / 39 tones).

**Diagnosis (Opus, frames + hazards).** 18.34 "pole" = a tree trunk at the curb labelled pole, distance jumping 0.70 → 4.8 m; 23.51 "pole at 1:15 in 1 step" = predictive over-advance of ~2 m (cadence speed 1.29 m/s vs measured 0.75 m/s); 25.10 "vehicle" = the top of a parked skip, depth jumps 7.3/5.6/6.1 m gave a fake 3-7 m/s closing speed; 21.00 = the wall the user was following re-beeped as a new track (265 → 800); 13.00 = the scaffold ahead was the same track already announced as the wall beside the user.

**What was built (Sonnet workers W0 fixture, W1 collision, W2 Lab; Opus planning and review).** Every rule has a config key (CONTRACTS 7.11d).
- **Defaults = c2:** `source.mode` map, `ego.headingSource` imu (gyro + slow GPS course pull, labelled `imu+gps` once a GPS update applies: that is why c2 said `imu+gps`; new `gyro` = gyro only), `horizon.source` fused, `ego.cadenceSource` imu; `tones.speechRate` 1.25.
- **O18:** `ego.stepLength.source` auto: median(GPS speed / cadence) over good-fix moving samples, clamped 0.5-1.1 m, needs ≥ 60 s (plan said 10 s; 10 s gave 0.5 m on Chest-0004/0005); replaces `ego.gps.speedScale` for that run; typed value wins. Resolved `stepLengthSource` gps|prior|user. Per clip: Chest-0002 0.84, 0003 0.82, 0006 0.83, 0008 0.85, Head-0001 0.81, 0003-0009 0.83-0.85, Head-0010/0011 0.70 (noisy); Chest-0004/0005 keep the prior.
- **Speech:** `speech.minVoiceSteps` 2 (beeped items ≤ 2 steps are not spoken); `speech.zoneOnly` (thin statics spoken only when `collision` on the current position); `speech.colocatedM` 1.5 + `speech.reannounce` (co-located collision items said once with the closest one's numbers; a static re-announced when it moves ≥ 4 quarter-hours while in the lane or grows ≥ 3 steps); `tree` (pole under a canopy = tree); `speech.thinStableS` 0.5 after a distance jump; `distance.jump` (> max(1 m, 40 %) between frames resets vehicle/rider closing history; unknown-motion vehicles use the static lane); predictive `maxAdvanceM` 1.5, `clockHoldQuarters` 2, `measuredFloor` 0.5.
- **Beeps:** `beeps.follow`: no new episode for a building / wall / fence face on the same side within ±0.4 m lateral and 6 s of the last episode; centre or ≤ 1 step still beeps.
- **Blocked ahead:** `blocked` (map): lane within 3 m ≥ 70 % solid and walkable ground free within ±60° → "blocked ahead, sidewalk continues at 11".
- **Hazards:** items carry `bboxFull` / `outlineFull` (whole component, rows above the horizon); events unchanged by it.
- **Lab (W2):** beep rows "× N · interval"; predicted phrases ⏩ "said t · for t+dt" (both seek), tooltip = the unpredicted text, `predicted` kept in reviews and the export; outlines and hit tests use the full geometry; 1.25 marked "(default)" in the tuner, a stored speed equal to the default dropped.

**Review 9 after (replay, rate 1.25):** 0.17 ⊘ gone (beep stays); 1.17 ⊘ gone; 18.34 ✗ gone; 21.00 ⊘ gone; 23.51 ⊘ gone ("pole at 12:15 in 3" now at 22.84); 25.10 ⊘ gone; 13.00 added → "building at 12 in 7"; 21.17 added **not met**; ✓ kept 13 identical, 1.84 "in 6" → "in 7", 11.66 "12:45 in 2" → "12:30 in 3", 22.84 beep 5→3 → 11:45 5→2, 25.29 ✓ beep merged into the 22.84 episode.

**Other fixtures (27 windows + review 9, 168 ticks)** speech / beeps / blocked / exact / label / ✗-⊘ still said: v26.2.11 image 198 / 137 / 0 / 17 / 50 / 3; map only 211 / 176 / 0 / 21 / 53 / 6; **new defaults 199 / 167 / 7 / 15 / 48 / 0**. Leave-one-out: without zoneOnly 222 speech, 55 label ticks; without follow 174 beeps. ~30 ms/frame. Tests: 764 unit pass; older modules run on v26.2.11 settings via conftest; v26.2.11 goldens re-pinned for the speech rate.

**Known / possible issues.**
1. (O25) Thin notices beside the path are gone: 7 older fixture ticks (pre-v26.2) lost; consistent with the user's "not within collision zone".
2. (O26) "Blocked ahead" did not fire at 21.17 (the fence covers only the right half of the lane: 13 / 286 cells); its 7 firings elsewhere are unreviewed.
3. (O27) The lane follows the camera axis, not the walking direction; the tree trunk is silenced only by the distance-jump rule.
4. (O28) The measured advance rests on a depth closing rate that reads low, so prediction can under-advance.
5. (O29) Review 9: two numbers moved by more than a step; one ✓ beep merged.
6. (O30) GPS step 0.70 m on Head-0010/0011 unverified; `minS` 60 is a deviation from the plan.
7. Distance-jump resets on vehicles ≤ 15 m can delay an early "approaching" warning.

## v26.2.12 follow-up — "blocked" fires for an obstacle on the walkway (O26), no version bump (plan [`plans/v26.2.12-followup-blocked.md`](plans/v26.2.12-followup-blocked.md); user 2026-11-09: "\"blocked ahead\" not present at all, correct it on current version since its part of previous request. the review at given timestamp is a required validation blocker ... do not bump version, delete current run and do a run when you finish"; VERSION, `collision.json` and `worldmap.json` versions unchanged; the user's run `5fda5626e808` (0-454 s, c1) deleted and re-run with the same request (0-454 s, same id `5fda5626e808`, c1))

**Feedback.** Review 9, 21.17 s (added): "Sidewalk blocked at 11:45 continues 12:15", "Inform of blocking area ahead and towards which direction sidewalk continues." The user's 0-454 s run on v26.2.12 had no "blocked" phrase before 252 s.

**Diagnosis (Opus).** At 21.17 s a skip stands on the sidewalk ~6 m ahead (labelled `barrier wall`, sometimes `sidewalk-obstacle`), the free sidewalk continues right of it. (1) `aheadM` 3 m was too short (the skip sat at 6.0-7.6 m from 20.0 to 21.3 s). (2) The fused map kept only 1-16 cells of it, at right -1.6..-1.2 m: 8-25 % of the lane; the frame's own bases saw it in the lane but flickered (0-58 %), their union over 0.7 s covered 83-92 %. (3) `minAngleDeg` 15 forbade 12:15 and the longest run, not the smallest turn, was chosen. (4) The phrase did not say where the blockage is. Reaching 8 m with every solid class would also fill the lane with the buildings the user walks along (17.8-18.5 s, 25.3-27.3 s), so walls keep the 3 m rule.

**Decisions.**
- Two kinds: **wall** (`wallClasses` building / fence / guard-rail, map cells, 3 m, 70 %: as before) and **obstacle on the walkway** (`obstacle.classes` barrier / barrier wall / sidewalk-obstacle / divider: map cells plus the object bases of the last 0.7 s dead-reckoned to the pose, 6.5 m, 50 %).
- Free direction: rays every 7.5° (not 0°), the smallest turn whose walkable run reaches 0.5 m past the blockage with nothing solid within 0.1 m.
- The user's wording: "sidewalk blocked at 11:45, continues 12:15" (blockage clock = evidence centroid; label = the walkable class under the user).
- Opus addition after the worker: **one phrase per blockage** (`clearS` 2 s: a new phrase only after the blockage was gone for 2 s). The worker's version said the low sea wall at Chest-0002's crossings three times in 10 s ("crosswalk blocked at 12" at 38/44/49 s).

**Worker deviations.** `freeHalfWidthM` 0.1, not 0.25 (at 0.25 the scaffold fence 0.4 m right blocked the 12:15 ray); the confirm run counts frames of the same kind (an obstacle frame bridged a wall run and fired a wall phrase at 16.83 s); goldens `GOLDEN_IMAGE` / `GOLDEN_MAP` updated (only the 15.83 s phrase text differs on review 7).

**Numbers.** Review 9 (replay with sensors, 1.25x): one "blocked" phrase in 0-30 s, 20.67 s "sidewalk blocked at 11:45, continues 12:15" (target 21.17 s, the window is ±0.7 s). `collision_score` all fixtures: ticks 168 / exact 15 / label 48 unchanged; "blocked" firings 7 -> 39 (worker) -> fewer with `clearS` (Chest-0002 fixtures 4929_review4/6 + crosswalk: 19 -> 12). Of the old 7, six keep their time with the new text, chest0002_crosswalk 51.18 s is gone.

### Known / possible issues (shipped on purpose; user rule: don't block)
1. (O31) Obstacle firings on low walls and posts are unreviewed: mostly `barrier wall` (the sea wall at the end of crossings and along the promenade, the posts near the fitness bars at 286-297 s on Chest-0002), often without a free direction ("sidewalk blocked at 12").
2. The review-9 phrase comes 0.5 s early (20.67 vs 21.17 s, ~7 m / 9 steps ahead); tighter settings (widthFrac 0.6-0.7, aheadM 5.5-6, recentS 0.5) push it to 22.5 s, outside the window.
3. Run length changes the result: a 0-30 s Lab run said "sidewalk blocked at 11:45" at 22.51 s (no free direction) plus a wall phrase at 16.67 s "sidewalk blocked at 1:15, continues 11:30"; the 0-454 s run reproduces the fixture (20.67 s with "continues 12:15"). The motion / sensor history past the window matters.
4. On the 0-454 s Lab run "blocked" is said 17 times (v26.2.12: 9): 76.16, 87.67, 101.84, 138.34, 252.34, 257.34, 293.16, 376.49, 381.83, 392.99, 406.84, 421.84, 436.67, 442.49 s, unreviewed.
5. The scoring tool runs without sensors, so its review-9 numbers differ from the Lab's (it shows 17.50 / 23.84 s instead of 20.67 s); the replay with sensors is the reference.

## v26.2.13 — walls being followed stay quiet, known walls are not re-said, "moved away", soft beeps for people passing close, Horizon line off by default (plan [`plans/v26.2.13.md`](plans/v26.2.13.md); review 10 + Lab Notes "1. horizon line off by default." 2026-11-10, approved "reviewed. go for it"; review saved as fixture `chest0004_review10` before the bump; Lab version bumped and wiped: run `5fda5626e808` removed and re-run 0-454 s (speech 79, beeps 169; 0-69 s identical to the fixture replay); `collision.json` v26.2.13, `worldmap.json` unchanged)

**Feedback (review 10, Chest-0004 c1, 0-69 s: 49 items, 34 correct, 13 remove, 2 added).**
- Walls: 11.66 "building at 12:30 in 3" ("the wall being followed from the getgo ... it is known to be there"), 44.66 "building at 12:15 in 4" ("still a building at same position as before"), 10 building beeps 50.50-69.08 at 12:15 / 12:30, 3-5 steps, and 65.50 "building at 12 in 5" ("Still following same wall, no need to re-notify").
- Added 30.16 "Person at 12:15 started walking away" ("important to know that obstacle ... changed its movement from static to moving away; same applies to any object within collision range or previously marked for tracking due to collision risk") and 40.34 "Person at 12:30 moved away" ("suddenly moved away, close to collision limits, safer to notify").
- 59.16 ✓ "person approaching at 11:30 in 6": "Don't forget the beeps for this person when passing close to me."
- Note: the horizon line off by default.

**Findings (Opus).** The removed wall beeps repeat 3-4 steps for seconds: the nearest lane point of a wall along the path slides forward, so its distance does not close; a wall really ahead closes at walking speed (15.5-18.1 s, 5 -> 1). v26.2.12's `beeps.follow` covered side clocks only. Track 1016 (30.16) stood in the lane and stepped right (lateral 0.5 -> 1.9 m); 1281 (40.34) moved right out of the lane; 1575 (59-61 s) passed at lateral -0.9..-1.3 m closing 2-2.7 m/s and got nothing since v26.2.12's lane-only beeps.

**Decisions.**
- Followed walls by closing ratio (distance closed < 0.4 × walked over 1.5 s), any clock, quiet for speech and beeps unless at <= 1 step.
- Known walls: no re-said wall phrase at the same world point (2 m, 30 s) or the same relative place (±1.5 steps, ±1 quarter, 12 s).
- "moved away" / "started walking away" for a danger that leaves the lane by its own motion.
- `beeps.passing`: soft beeps for an approaching person / rider / vehicle within 1.5 m laterally and 4 steps.
- Horizon layer off by default in the Lab (`#horizonChk`).

**Worker deviations (Sonnet W1).**
- The ratio rule uses the nearest value of the window's older half, restarts on gaps / 3 m jumps, and needs the track seen for 5 s or a wall beep due within 4.5 s (else the ✓ new walls at 25.99 and 34.83 went quiet).
- Known walls also match on the relative place: 44.66 and 34.83 are 11.5 m apart in the world.
- A suppressed wall phrase still takes the speech slot once per track, silently (else 45.66's person phrase moved and "sidewalk blocked" appeared at 11.66).
- The "moved away" clock is where the item was last a danger; it must not be closing faster than 1 m/s (a person passing at 48.3 s got a false one).
- Older tests run with the four new rules off (conftest); no golden changed.

**Numbers.**
- Fixture `chest0004_review10` (w0 0-72 s, motion to 150 s, sensors to 156 s) replays c1 exactly with the new rules off.
- Review 10 with v26.2.13: 11 of 13 removes gone, all 34 ✓ kept with the same words. "person at 12:30 started walking away" 30.83 (target 30.16), "person at 12:30 moved away" 39.84 (40.34), "soft · person at 11:15 · 4 steps" 60.16. No other change in 0-69 s.
- `collision_score` all fixtures: speech 231 -> 237, beeps 208 -> 190, ticks 202 -> 202, exact 49 -> 49, label 82 -> 81 (review 9's 11.66 "building at 12:45 in 2", the same phrase review 10 removed), still-said removes 13 -> 2.
- Unit 788 passed, 7 skipped, 1 xfailed (O32); 15 version asserts moved to v26.2.13 and `GOLDEN_CHEST0004_REVIEW7` re-pinned (version string only: with collision.json at v26.2.12 the old hash passes). E2E 93 passed (new `test_v26213_ui.py`).

### Known / possible issues (shipped on purpose; user rule: don't block)
1. (O32) 68.17 / 69.08 s wall beeps remain: a newly seen wall whose first distances flicker looks like it closes.
2. (O33) "moved away" fires 8 times on older fixtures, unreviewed; its clock is where the item was last a danger.
3. (O34) Passing-close soft beeps also for riders / vehicles (4929 38.50), unreviewed; "started walking away" comes 0.67 s after 30.16.
4. Four obstacle beeps on 4929_review6 51.2-52.2 s shifted by a few tenths; review 8 lost 16 wall / obstacle beeps (no ✓ among them).

## v26.2.14 — movers by their own motion (near-pass, approaching from a side, cutting in front, moving away), parked vehicles, "blocked" needs a wide obstacle, every item clickable above the horizon, earlier items reviewed as correct (plan [`plans/v26.2.14.md`](plans/v26.2.14.md); review 11 + Lab Notes 2026-11-10, approved "new review. go for it"; review saved as fixture `chest0004_review11` before the bump; Lab version bumped and wiped: run `5fda5626e808` removed and re-run 0-454 s; `collision.json` v26.2.14, `worldmap.json` unchanged)

**Feedback (review 11, Chest-0004 c1, 59-234 s, 7 items).**
- 59.16 ✗ "person approaching at 11:30 in 6": "Stops speaking when person is already on top of me ... direction vector would put her within collision or near collision area. Adjust so warnings and collision take into consideration detection movements, their direction vectors and potential speed." And: "when an item is reviewed at a later stage ... mark all other unreviewed previous items as correct". 69.34 ✗ same.
- 70.84 ✗ "vehicle approaching at 11": "Vehicle exists but not moving at all".
- 87.67 ⊘ "sidewalk blocked at 12:15, continues 11:45": "a small obstacle".
- Added 141.0 "Person cutting in front" (final) and 149.37 "Person moving away at 12 in 4" (danger).
- 233.5 ✗ "vehicle approaching at 12:30": should be "vehicle approaching from right at 12:30 in 5".
- Note: "still not able to click on objects above horizon line ... make sure bounding lines are clickable above that line."

**Findings (Opus).** World-track velocities are too noisy for these rules (speed 0.6-2.8 m/s frame to frame, heading flips, id swaps); the 233.5 car reads 0.0-0.12 m/s. `bboxFull` / `outlineFull` were written only for role items, so a no-role building was cut at the horizon (the client already used them).

**Decisions.**
- A per-mover own-motion estimate (line fit of its relative positions over 1.2 s + ego speed, with sigma) drives "approaching" (people need own motion toward the user; for vehicles it can only confirm or veto), the near-pass collision course (predicted passing lateral <= 1.3 m within 4 s: collision beeps + said again as it closes), "from left / right" (own lateral >= 0.5 m/s), "person cutting in front", "person moving away at 12 in 4".
- "blocked" for obstacles needs one obstacle >= 0.8 m wide in 2 recent frames.
- Every hazards item gets `bboxFull` / `outlineFull` (`output.fullAllItems`); the client lets the full box decide when there is no full outline.
- Lab: a verdict / added item at t counts the earlier unreviewed notifications of that collision run ✓ (`auto: true`), shown lighter, editable.

**Worker deviations.** W1: `nearPassM` 1.3 (plan 1.1: the review person passed 0.9-1.3 m), `againSteps` 1.5 / `againGapS` 1.0 (plan 2 / 1.5: the re-say was dropped by `minVoiceSteps`); `cut` / `ahead` under `motion`; vehicles: own motion only confirms / vetoes (parked cars read 2-4 m/s toward us at 36, 44, 51, 67 s); motion words wait for a settled ego speed; the width check applies when the phrase is said (at detection it delayed 20.67); `output.fullAllItems` switch because v26.2.12 tests assert no-role items have no `bboxFull`; `tools/make_fixture.py` added. W2: auto ✓ also on added items; an auto ✓ the user removed returns when a later item is reviewed.

**Numbers.**
- Fixture `chest0004_review11`: one window 0-240 s (1440 frames, 24 MB npz), motion and sensors over the whole run; the replay with the new rules off reproduces c1 (312 / 312 events).
- Review 11: 59.16 -> "person approaching at 11:45 in 7" 58.66, again "in 4" 59.66, collision beeps 59.99 / 60.35; 69.34 -> "in 5" 68.84 + beeps 69.84 / 70.34; 70.84 no "approaching"; 87.67 no "blocked" (widths 0.1-0.2 m; the 20.67 skip still fires); 141.34 "person cutting in front"; 149.0 "person moving away at 12 in 4"; 233.5 missed (O35).
- Implicit ✓ before 233.5: 100 of 111 kept (O37).
- `collision_score` all fixtures: speech 277 -> 312, beeps 269 -> 303, ticks matched label 187 -> 170 / exact 155 -> 136 (the added motion words count as text changes; review 10 -5, review 11 -10, review 8 -2, 4929_review6 -1), still-said removes 7 -> 3.
- hazards.json +20 % (0-240 s: 46.9 -> 56.2 MB; the full 0-454 s run: 86 MB).
- Lab run 0-454 s: speech 83, beeps 174; the review-11 targets as in the replay (58.66 / 59.66 + beeps 59.99 / 60.35, 68.84 + beeps, 141.34, 149.0; nothing at 70.84 / 87.67).
- Unit 820 passed, 7 skipped, 2 xfailed (O32, O35); version asserts moved to v26.2.14 and `GOLDEN_CHEST0004_REVIEW7` re-pinned (version string only). E2E 96 passed. E2E fix by Opus: the auto ✓ that a test's verdict creates on the E2E recordings are removed after every test (autouse `_clean_auto_reviews`, by creation time); before, they stayed on the live Lab and broke later tests.

### Known / possible issues (shipped on purpose; user rule: don't block)
1. (O35) 233.5 "from right" not said: the car's motion is not measurable.
2. (O36) "person cutting in front" at 34.67 (a man drifting into the path ahead: debatable) and 111.66 (a standing woman: false).
3. (O37) 11 implicitly correct review-11 events change, incl. the review-10 remove 44.66 "building at 12:15 in 4" returning.
4. The strict same-words tick match falls 17 on the older fixtures, partly from the added motion words.

## v26.3.0 — modular: the whole Lab as independent models (plan [`plans/v26.3.0.md`](plans/v26.3.0.md), specs in [`plans/v26.3.0/`](plans/v26.3.0/); user 2026-11-12 "go for it"; no behaviour change; no reviews or notes in the Lab to save before the bump; `collision.json` stays v26.2.14 and `worldmap.json` v26.2.11, because their rules did not change)

**Goal.** Break up the monolith so that each model can be understood, tested and changed on its own:
- `src/collision.py` was about 6,000 lines;
- `lab/*.py` was a flat set of modules sharing globals;
- `lab/static/app.js` was 1,284 lines.

The output had to stay identical.

**Architecture.**
- **Engine:** `src/engine/<model>`, 19 packages: `core`, `infer`, perception, map, decision and output models, plus `pipeline`.
  - Models import only `engine.core`; only `engine.pipeline` imports every model. The rules are in `src/engine/BOUNDARIES.toml`, enforced by `tests/test_module_boundaries.py` (no model-to-model imports, no cycles).
  - `run_collision` is now `engine.pipeline.run`: `setup` → 24 registered stages per frame (each declares what it reads and writes) → `finish`. A static scan (`FIELD_WRITERS`, `tests/test_field_ownership.py`) guards field ownership.
  - `collision.py` (455 lines) and the other flat `src/*.py` are pure re-export facades.
- **Lab backend:** `lab/{store,jobs,stages,features,api}`, with `server.py` (121 lines) as the composition root. The old flat modules forward their globals (`lab/_forward.py`), so patched names keep working.
- **Front end:**
  - `js/util/`, `js/features/<name>/`, `js/app/bootstrap.js`, `state.js` and `bus.js`;
  - `app.js` is a 2-line entry;
  - features talk over the bus.
  - A pinned eslint + `node --test` gate runs in `tools/check.sh`, at 0 errors / 0 warnings.
- **Docs:** `lab/CONTRACTS.md` is the Lab-level contract plus an index of the model READMEs. The per-model rules moved verbatim into those READMEs, and the section numbers are kept.

**Method.**
- Tests came first. A tests worker wrote locked tests whose literals were printed by the legacy code; a separate implementation worker moved the code verbatim.
- Opus wrote the specs and reviewed every move by AST comparison against the legacy code. The stage cuts were checked by inlining them back, and the `app.js` split function by function.
- Equivalence oracle (`tools/equivalence.py`, corpus `tests/fixtures/equivalence` recorded at v26.2.14):
  - the quick tier ran on every task;
  - the full tier ran at every checkpoint: 0 drift at all 6.

**Workers.**
- Sonnet built all 57 implementation tasks (p1 … p6) and most of the test suites. Haiku wrote the tests for the small leaf modules and ran the checkpoints. Opus wrote the specs, the reviews, small fixes and the commits.
- A LocalWorker / Qwen attempt was dropped on 2026-11-12 as "not worth it".
- **Test bugs found by the implementation workers and fixed by Opus:** a nested `approx`, a config-patch identity check, a `RunState` vs `setup()` conflict between locked tests, a missing `MEDIA_DIR` patch, and a stale `audio.js` path in `test_collision_v26112`.

**Done criterion** (user, 2026-11-13: every result as expected, zero skips):
- Unit tests: 1806 passed. The 5 GPU tests are opt-in (`HACKEYE_GPU_TESTS`) and pass 6/6 through `tools/check.gpu.compose.yaml`.
- xfails: 2, both still the documented O32 / O35.
- Node tests 67/67; staging E2E 96/96; full equivalence 0 drift.
- **Skips removed:**
  - the field-ownership guard is now active;
  - the `depth_*` tools got `main()` guards;
  - the v26.1.7 history test is pinned to stored v26.1.8 / v26.1.7 sources;
  - the v26.2.10 test uses a stored fixture;
  - the GPU tests read `Chest-center-0004` (recording 4929 has been gone since the footage rename).

**Repo.**
- `v26.2` was squashed into `main` (dcdc527, the same tree as `v26.2`, user 2026-11-17).
- `HKL26.5` (v26.5.0 – v26.5.21 + HKA26.1) was squashed into `main` on 2026-12-22 (same tree as `HKL26.5`; user) and deleted locally and on GitHub. The squash keeps the branch's tree: everything `main` held that the branch lacks was removed on purpose there (old v26.5 plan files, the retired `depth_*` lens tools); the iOS commits from `main` were already cherry-picked.
- `modular` becomes `v26.3`.

### Known / possible issues (unchanged by v26.3.0)
1. O32, O35, O36 and O37 are as in v26.2.14 (the behaviour is identical).
2. Lab globals that moved keep their legacy names through forwarding facades. Removing the facades is future work, once nothing patches the old names.

## v26.4.0 — offline reference: metric camera path, reference depth, hindsight map and scores of the online pipeline (milestone [`plans/v26.4.md`](plans/v26.4.md) stage 0; plan [`plans/v26.4.0.md`](plans/v26.4.0.md); user 2026-11-28 "go for it", GPU released "gpu is all yours. go for it"; no reviews or notes in the Lab to save before the bump; Lab wiped, runs `5fda5626e808` Chest-center-0004 0-454 s and `46a91612d7a4` Head-center-0001 0-532 s re-created; `collision.json` stays v26.2.14 and `worldmap.json` v26.2.11: speech, beeps and the map do not change)

**Goal.** A Lab-only offline pipeline that gives each finished run a **reference**: a metric camera path, reference depth and a "hindsight" map (each cell judged from its nearest observation, past or future). It scores today's online pipeline against it: pose, map per distance band, and DA2 depth per band. The reference is the yardstick and the label source for every later v26.4 stage.

**Pipeline** (`engine.reference` pure numpy, GPU only in `engine.infer.reference_da3`; Lab `lab/{stages,jobs,api}/reference.py`, front end `js/features/reference/`, CLI `tools/reference_report.py`):
- Keyframes at 2 fps, undistorted from the equidistant fisheye to a rectilinear view **on the production geometry**: the run's input 1280x736 / 736x1280 (`outScale` 1.0), centred on the analysed window (C1).
- DA3-BASE multi-view, windows of 24 keyframes, stride 16, `process_res` 1288 (DA3's size nearest 1280; ~7 s and 12.7 GiB per window; fallback 1008 / 728 / 504 on out-of-memory).
- Metric scale per window from the camera height (the run's c1 `cameraHeightM`) over a RANSAC ground plane on surface-class pixels, back-projected with the **known lens** (C3).
- Windows chained on their overlap, each **re-anchored to its own ground plane** (tilt + height, guard 10°) (C2), gravity-aligned.
- Hindsight map 0.10 m cells within 6 m; scores; `reference.png`.
- Job: one at a time, 409 against analysis / collision jobs both ways, Cancel, DA3 loaded per job and released.

**Changes during execution** (details in the plan):
- **C1, user rule (2026-11-28):** "footage will keep on coming with different resolutions, including portrait ... 1280x736 and 736x1280 ... should also be the base for dev and test". The first build hardcoded a 504x284 landscape view; the geometry now comes from the run (`rect_geometry`: source size, window, inputSpec), tested on 2.7K, 4K, portrait windows left/center/right and a native 1080x1920 source.
- **C2, gravity anchoring:** the first Chest-0004 build climbed from 1.28 m to 47.9 m camera height (pitch drift through 57 windows) and mapped surface only near the start. Each window is now rotated/shifted onto its own plane before the next is chained: height p1-p99 1.14-1.57 m (camera 1.28 m) on Chest-0004, 1.63-2.08 m (1.83 m) on Head-0001.
- **C3, known intrinsics:** Head-0001 first gave `gpsRatio` 1.27 (1.86 m/s walking). DA3 guesses the focal 1.19-1.51x too long on these views (p10-p90) and cannot be told the lens without poses; back-projecting with the known pinhole fixed it: **0.997**.

**Results** (all windows at 1288; Chest 476 s, Head 595 s per build):

| | Chest-center-0004 (GPS weak, DOP 3.4) | Head-center-0001 (GPS good) |
|---|---|---|
| reference path | 470.6 m in 453.5 s (1.04 m/s) | 780.3 m in 531.5 s (1.47 m/s) |
| gpsRatio (accept 0.85-1.15 on Head) | 1.327 (not a criterion: weak GPS) | **0.997** ✓ |
| refVsGyro (accept < 5°/10 s) | **3.85°** ✓ | **1.98°** ✓ |
| Lab pose vs ref (10 s segments) | 2.70 m, 4.0°, speed ×0.81 | 1.31 m, 5.4°, speed ×1.05 |
| windows anchored / tilt median, max | 50 of 57 / 0.8°, 89.3° (skipped) | 65 of 66 / 0.9°, 3.9° |
| map 0-5 m: obj precision / recall / IoU, surface agree | 0.63 / 0.59 / 0.44, 0.94 | 0.79 / 0.38 / 0.34, 0.99 |
| map 5-10 m | 0.31 / 0.50 / 0.23, 0.87 | 0.62 / 0.19 / 0.17, 0.99 |
| map 10-15 m | 0.14 / 0.47 / 0.12, 0.79 | 0.41 / 0.10 / 0.08, 0.98 |
| map 15-20 m | 0.09 / 0.65 / 0.09, 0.62 | 0.19 / 0.05 / 0.04, 0.98 |
| DA2 depth abs-rel median (p90) 0-5 / 5-10 / 10-15 / 15-20 m | 0.21 (0.48) / 0.20 (0.36) / 0.26 (0.42) / 0.30 (0.49) | 0.22 (0.32) / 0.22 (0.36) / 0.23 (0.43) / 0.21 (0.46) |

PNG review (Opus): both hindsight maps show a continuous walkway with straight wall lines along it (the Chest-0004 sea wall, the Head-0001 building line and its right-angle corner). **Accepted** on all three criteria.

**What it says about today's pipeline:** the online map's object layer is right close up and weak beyond 5 m (object IoU 0.44/0.34 at 0-5 m, ≤ 0.23 beyond), and on Head-0001 it misses most objects the reference sees (recall 0.38 → 0.05). DA2's depth is ~20-30% off at every band. The Lab's own pose drifts in heading (4-5.4° per 10 s against the reference's 2-4° to the gyro): on the PNGs its path bends away within a minute. These are the stage-1/2/3 headrooms.

**Tests.** Unit suite + `check.sh` (ruff, mypy --strict, JS) green; reference tests 80; GPU test `tests/test_reference_gpu.py` passes through `tools/check.gpu.compose.yaml`; E2E 103/103 (one new test fixed: it read a collapsed `<details>`). Unit suite 1889 passed, 6 skipped, 2 xfailed (O32 / O35).

**Batch.** `tools/reference_batch.sh` builds the run + reference of every recording through the Lab and copies each reference to `~/media/hackeye/reference/<recording>/` (a VERSION bump wipes the Lab runs). The user (2026-11-28): "you can use the all the footage ... i'll review and correct them all".

**Batch result** (2026-11-28 13:35-18:58 UTC, ~5.4 h, 19/19 done, 4.8 GB): every recording built at 1288 with all windows but the first anchored to the ground (Chest-0004 50/57, see issue 2). GPS ratio = reference path / GPS path; heading = reference vs gyro per 10 s; Lab speed = Lab / reference.

| Recording | Source | Path m | GPS ratio | Heading ° | Lab speed |
|---|---|---|---|---|---|
| Chest-0001 | 3840x2160 | 908 | no GPS | 2.14 | 0.90 |
| Chest-0002 | 1920x1080 | 1568 | 0.903 | 2.27 | 1.13 |
| Chest-0003 | 2704x1520 | 452 | 1.054 | 2.26 | 1.01 |
| Chest-0004 | 2704x1520 | 471 | 1.327 | 3.85 | 0.81 |
| Chest-0005 | 2704x1520 | 90 | 1.283 | 4.15 | 1.11 |
| Chest-0006 | 1920x1080 | 1552 | 0.880 | 3.01 | 1.09 |
| Chest-0007 | 3840x2160 | 917 | no GPS | 1.48 | 0.90 |
| Chest-0008 | 1920x1080 | 1516 | 0.895 | 3.10 | 1.07 |
| Head-0001 | 2704x1520 | 780 | 0.997 | 1.98 | 1.05 |
| Head-0002 | 3840x2160 | 1277 | no GPS | 1.33 | 0.66 |
| Head-0003 | 2704x1520 | 853 | 1.005 | 1.31 | 1.02 |
| Head-0004 | 2704x1520 | 811 | 0.956 | 1.30 | 1.05 |
| Head-0005 | 2704x1520 | 860 | 0.991 | 1.57 | 1.00 |
| Head-0006 | 2704x1520 | 902 | 1.024 | 1.40 | 0.99 |
| Head-0007 | 2704x1520 | 930 | 1.024 | 1.12 | 0.99 |
| Head-0008 | 2704x1520 | 680 | 1.058 | 1.87 | 0.96 |
| Head-0009 | 2704x1520 | 638 | 1.030 | 1.74 | 1.01 |
| Head-0010 | 2704x1520 | 296 | 1.103 | 5.09 | 0.98 |
| Head-0011 | 2704x1520 | 400 | 1.103 | 4.14 | 0.95 |

### Known / possible issues
1. **Chest-0004 GPS ratio 1.33:** its GPS is the weakest (DOP 3.4) and the Lab's own GPS speed on it was already questioned (v26.2.11); unverified which is right. Head-0001 (good GPS) agrees within 0.3%.
2. **Flat-ground assumption:** each window is anchored to its own plane, so real slopes and ramps are flattened, and a window whose plane is wrong but within 10° pulls its neighbours. 7 of 57 Chest windows had no usable plane (scale carried or tilt > 10°).
3. **DA3's own intrinsics are wrong** (1.19-1.51x); its poses were estimated with them. Back-projection uses the known lens, but rotations/translations still carry DA3's error (the gyro agreement 2-4°/10 s bounds it). A pose-conditioned second pass is possible future work.
4. **Map scores depend on the hindsight rules** (nearest observation within 6 m, object 0.3-2.0 m above the plane, surface within 0.15 m). Far-band object precision (0.09-0.19 at 15-20 m) mostly reflects the reference's own 6 m reach, not only Lab errors.
5. **PNG orange path:** the Lab pose is aligned only at the start, so its heading drift shows as a large divergence (Head-0001 loops); read the 10 s segment numbers for the real error.
6. **Memory:** the stage keeps every rectified keyframe until its window ran (~2.8 MB each at 1280x736; ~3 GB for a 9 min clip) and ~0.5 MB range+conf per keyframe; fine at 30 GiB, to be streamed if clips grow.
7. **Portrait and 4K footage untested on real runs** (only synthetic tests); the batch covers 4K (Chest-0001/0007, Head-0002); no portrait footage exists yet. The batch ran 4K (Chest-0001/0007 agree with each other within 1%), 2.7K and 1080p fine; portrait remains untested on real footage.
8. **1080p reads ~10% short:** the three 1920x1080 walks give GPS ratio 0.88-0.90 while 2.7K is 0.96-1.06. Possibly a different lens crop at 1080p (hfov 118° assumed for every mode); unverified.
9. **Head-0002 (4K, no GPS) is suspect:** 1277 m in 532 s (2.4 m/s), Lab speed only 0.66 of it, while its twin-length head clips read 780-930 m. The map is coherent (straight out-and-back), so the scale is the doubt; to check in the review.
10. **Short clips** (Chest-0005 87 s, Head-0010/0011 < 5 min) have noisier GPS ratios (1.10-1.28) and higher heading error (4-5°/10 s).

## v26.4.1 — reference library, gait self-check and reference review (milestone [`plans/v26.4.md`](plans/v26.4.md); plan [`plans/v26.4.1.md`](plans/v26.4.1.md); user 2026-11-28 "keep advancing through the phases while you don't need me, stop only if you do. mail me per phase completed or when you need me. go go for it"; no Lab reviews or notes to save before the bump; collision v26.2.14 / worldmap v26.2.11 unchanged, so 0 drift for speech, beeps and the map)

**Why.** The all-footage batch (v26.4.0) left three gaps:
- no check where there is no GPS (Head-center-0002 walked 1277 m in 532 s);
- references that only live in a Lab run, which a VERSION bump wipes;
- no way for the user to review them. The user's review must not block progress.

**What changed:**
- **Gait check** `metrics.pose.gait` (`engine.reference.gait`): the accelerometer cadence and the step the reference path implies, against 0.46 × user height. It returns `ok` and `impliedCameraHeightM`.
- **Reference library:** `~/media/hackeye/reference/<rec>/`, written by the Lab on every finished build and surviving wipes. The `/api/references` list carries flags (`gps`, `gait`, `anchor`), and the per-recording review (`good`/`usable`/`bad`, bad time ranges, note) is saved as `review.json`.
- **References section in the Lab**, plus `tools/reference_library.py --gait` to recompute the check without a rebuild.

**Findings:**
- **HERO5 1080p is about 104°, not 118°.** Chest-0002 GPS ratio was 0.903 at 118°, 0.961 at 110° and 0.989 at 104°, and the gait check agrees. Set per recording.
- **Head-center-0002 was filmed at chest height.** Gait ratio 1.47 and implied height 1.25 m; set to `cameraLocation: chest`.
- Two probes that read the field of view straight from the footage (gyro vs image shift, plumb lines) failed and were not kept (plan D1).

**Results** (rebuilt references; the other 15 are unchanged from v26.4.0):

| Recording | Change | Path m | GPS ratio | Gait step m (ratio) | Heading °/10 s |
|---|---|---|---|---|---|
| Head-0002 | chest height | 1277 → 894 | no GPS | 1.20 (1.47) → 0.84 (1.03) | 1.33 |
| Chest-0002 | 104° | 1568 → 1728 | 0.903 → 0.989 | 0.74 → 0.81 (0.99) | 2.56 |
| Chest-0006 | 104° | 1552 → 1637 | 0.880 → 0.929 | 0.71 → 0.75 (0.92) | 3.29 |
| Chest-0008 | 104° | 1516 → 1685 | 0.895 → 0.995 | 0.75 → 0.83 (1.01) | 3.20 |

All 19 references now pass the gait check. Flags left: `gps` on Chest-0004 (weak GPS, 1.33), Chest-0005, Head-0010 and Head-0011 (short clips, 1.10–1.28), and `anchor` on Chest-0004.

**Tests.** Unit suite 1906 passed, 6 skipped, 2 xfailed (the two tool-table failures fixed by listing `reference_library.py`; tool tests 119/119). E2E 109/109. `check.sh` passes on the v26.4.1 files (ruff, mypy --strict, eslint, node 79/79).

### Known / possible issues
1. **Field of view per mode is per recording, not automatic.** A new 1080p HERO5 recording still defaults to 118° until its settings say 104°. Making it automatic means changing the collision mount presets (a collision version bump).
2. **104° is fitted on one clip against GPS.** The gait check agrees, and the other two 1080p clips land at 0.93 / 1.00; the GPS ratio of Chest-0006 (0.93) is the weakest.
3. **The gait check is coarse.** Step length varies with speed (slow walks read 0.78–0.80), so it catches a wrong camera height (about 1.5×) but not a 10% error.
4. **v26.4.0 issues 2–6 still apply** (flat-ground anchoring, DA3 pose error, hindsight rules, PNG orange path, keyframe memory). Portrait footage is still untested on real runs.

## v26.4.2 — perception student: one network for seg + metric depth (milestone [`plans/v26.4.md`](plans/v26.4.md) stage 1; plan [`plans/v26.4.2.md`](plans/v26.4.2.md); user 2026-11-28 "keep advancing through the phases while you don't need me ... go go for it", 2026-11-29 "go with INT8, one package for both orientations"; no Lab change, no reviews or notes to save before the bump; collision v26.2.14 / worldmap v26.2.11 unchanged, so 0 drift)

**Goal.** Replace the phone's seg model + DA2-small with one network: the app's `Yolo26m-sem-HackEye26.1-48-1280` backbone and seg head, plus a light FPN depth head that outputs metric ray range. The depth teacher is the v26.4 reference (stage 0), not DA2.

**What was built:**
- `engine.student` (model, losses, label mapping, dataset) and `tools/student/` (`build_dataset.py`, `train.py`, `evaluate.py`, `export_coreml.py`, `run.sh`: a one-off `docker run` of the `hackeye-rnd` image).
- **Dataset `ds-v1`** (`~/media/hackeye/student/ds-v1`, 12 GB): 36,418 items. 29,805 train from 16 recordings; 6,613 test from Chest-0002, Chest-0004 and Head-0001, which are never trained on. Reference keyframes, with the range mapped from the rectified view onto the fisheye input, plus the curated HackEye26.1-124 masks merged to 48 classes.
- **Training run `s1`:**
  - 8 epochs, 29,800 steps at batch 8 (2.9 h at 0.35 s/step, peak 8.5 GiB), 30% portrait windows.
  - Seg loss = distillation from the frozen teacher + curated GT, at LR 1e-5. Depth loss = SILog + L1 on log range with 5 m band weights, at LR 1e-3.
  - Checkpoints in `~/media/hackeye/student/runs/s1/`.
- **Core ML:** `HackEye/models/Student-HackEye26.4-48-736-int8.mlpackage`, 13 MB, committed (plan E1).
  - One mlprogram with an enumerated input: 1280x736 (default) and 736x1280.
  - INT8 weights (linear symmetric, per channel), fp16 activations, iOS 16.
  - Input `image` RGB 0..255. Outputs `seg` (1, 48, H/8, W/8) logits and `depth` (1, 1, H/4, W/4) metres.
  - The `.pt` (`models/Student-HackEye26.4-48-736.pt`, 58 MB, sha256 `51b010fb…`) stays local.

**Results** (held-out recordings, landscape 1280x736; "INT8" = the checkpoint whose 79 conv weights went through the same per-channel INT8 round trip as the package):

| Gate | Student fp | Student INT8 | Baseline |
|---|---|---|---|
| 1. seg mIoU, 48 classes (2,517 curated val frames: Chest-0002 1,817 + Chest-0004 700) | **0.460** | **0.459** | teacher M-1280 0.422 (pixel agreement with teacher 0.94) |
| 2. depth abs-rel median 10–15 / 15–20 m (4,096 reference keyframes) | **0.150 / 0.116** | **0.152 / 0.116** | Lab DA2 (production: DA2 × the collision pass's per-frame ground-plane `depthScale`, from the v26.4.0/v26.4.1 references) Chest-0002 0.218 / 0.360, Chest-0004 0.260 / 0.300, Head-0001 0.234 / 0.212 |
| 3. proxy, 1280x736 on the 5060 Ti (AMP, batch 1) | 14.5 M params, 147 GFLOPs, 9.0 ms | same | teacher 14.3 M / 137 GFLOPs / 8.1 ms; teacher + DA2-small 39.1 M / 380 GFLOPs / 20.4 ms |

Depth per band, all bands (student fp; INT8 within 0.002):

| Band m | Student median (p90) | Student mean | Lab DA2 median (p90), three recordings | DA2 aligned to the reference per frame (oracle) median (p90) |
|---|---|---|---|---|
| 0–5 | 0.174 (0.648) | 0.305 | 0.18–0.22 (0.28–0.48) | 0.082 (0.398) |
| 5–10 | 0.140 (0.424) | 0.196 | 0.20–0.22 (0.33–0.36) | 0.074 (0.232) |
| 10–15 | 0.150 (0.434) | 0.197 | 0.22–0.26 (0.39–0.43) | 0.108 (0.322) |
| 15–20 | 0.116 (0.298) | 0.144 | 0.21–0.36 (0.46–0.50) | 0.146 (0.392) |

- **Portrait** (centre 9:16 window of the same frames, 736x1280; student only): median 0.168 / 0.274 / 0.294 / 0.276 per band, p90 0.32–0.45. There is no portrait DA2 baseline (no portrait footage exists), so it is reported, not gated. See issue 2.
- **Gates 1 and 2 pass; gate 3 passes on the proxy** (147 vs 380 GFLOPs, 9.0 vs 20.4 ms). A14 timing is with the user, so the package was mailed with a Claude Code prompt for Xcode. So `Student-HackEye26.4-48-736` is the release.

**Decisions:**
- **Gate 2 is judged against the Lab's DA2, not raw DA2.** `evaluate.py` runs DA2-small on the same frames, but without the collision pass's ground-plane scale it reads 2.6–3.4× too far (mean abs-rel 1.7–2.4). Production never uses it unscaled. So the baseline is the Lab's own DA2 score in each test recording's reference (same reference, same statistic). `evaluate.py` now reports the median and p90 per band (histogram, 0.002 resolution) next to the mean (plan E2).
- **"DA2 aligned" is an oracle** (per-frame median scale taken from the reference itself). It shows that DA2's shape is better close up than the student's, and that the student wins only beyond 15 m. The student's advantage is its metric scale without a ground-plane fit.
- **The INT8 package is committed** (13 MB, `git add -f`; `models/` stays ignored for `.pt` files). `models/README.md`, `manifest.json` and `export.py` were never actually tracked; they are now.

**Tests.** Unit suite 1965 passed, 6 skipped, 2 xfailed (student tests 32). `check.sh --full` passes on the v26.4.2 files (ruff, mypy --strict). E2E 109/109.

### Known / possible issues
1. **Near band tail:** at 0–5 m the student's median beats the Lab's DA2, but its p90 (0.65) and mean (0.31) are worse. That suggests a few large misses close up: ground at the frame bottom, or near objects the reference keeps but whose range is noisy. It matters, because 0–5 m is where collision warnings live, so stage 2 / v26.4.3 checks it in the collision A/B before the student's depth drives anything.
2. **Portrait depth is weaker** (median 0.27–0.29 at 5–20 m vs 0.12–0.15 in landscape), and the training portrait is a 9:16 crop of a landscape frame, upscaled. Real portrait footage (rotated camera, full sensor) is different and does not exist yet. Possible fixes: a higher portrait share, conditioning on the window's field of view, or real portrait clips.
3. **The depth labels are the reference itself.** Its known errors (v26.4.0 issues 2–4: flat-ground anchoring, DA3 pose, hindsight rules) are learned and also used to score. Chest-0004, one of the three test recordings, carries the `gps` and `anchor` flags. No user review has come in yet. A review that marks recordings or ranges bad goes into the next dataset build.
4. **Gate 3 is a proxy.** GFLOPs and 5060 Ti ms are not A14 ms. The enumerated-shape package might run slower on the Neural Engine than a fixed-shape one. If it does, export one package per orientation (`--shapes 1280x736`).
5. **One user and two mounts.** All training footage is the same 1.78 m user, with the camera at chest or head, HERO5. Metric depth learned from the image alone may not transfer to another height or lens without the body calibration.
6. **The seg val frames come only from Chest-0002 and Chest-0004** (no curated masks for Head-0001); the +0.038 mIoU over the teacher is on those two walks.

### Gate 3 on the A14 (user 2026-11-29, branch `26.4.mltest` → `e3e5fc9`, merged into `v26.4`)
- **Setup:** iPhone 12 Pro Max (A14), iOS 27.2.1, `computeUnits = .all`, 10 warm-up + 50 timed predictions. This is the benchmark-only XCTest target `Apple/HackEyeBenchmarks`. The full report and how to resume are in `Apple/memory/a14_student_benchmark.md`.

| Model | Shape | Median ms (p90) | Compute plan |
|---|---|---|---|
| Student INT8 (seg + depth) | 1280x736 | **33.6** (34.0) | ANE 96% / GPU 4% |
| Student INT8 (seg + depth) | 736x1280 | **35.7** (36.1) | ANE 96% / GPU 4% |
| App seg `yolo26s-sem` INT8 | 512x896 | 4.7 (5.0) | ANE 88% / CPU 12% |
| DA2 Small F16 (Apple's Core ML) | 518x392 | 29.6 (29.8) | ANE 98% |

- **Gate 3 passes, narrowly:** 33.6 ms against 4.7 + 29.6 = 34.2 ms for what it replaces. The student also gives the seg at 1280x736, where the app's seg runs at 512x896 with the small `s` model and 19 classes. So the like-for-like saving is larger than the 0.6 ms shown.
- The 5060 Ti proxy (9.0 vs 20.4 ms) over-stated the gain. On the ANE, DA2-small at 518x392 is cheap and the student's cost is its 1280x736 input.
- **No load or compile errors.** The first load takes 2.5 s (on-device ANE compile). The first prediction after a shape switch takes 64–170 ms.
- **Fps:** 33.6 ms per frame leaves room for the 6 fps the Lab logic is tuned at, and is far above the 2 fps floor.
- **Still pending:** the real-frame sanity check. The first live capture was black (camera covered). It will be rerun on recorded street footage (portrait + landscape), on the user's go.
- **Issue 4 is now answered:** the enumerated-shape package runs fine on the ANE, so one package per orientation is not needed.

## v26.4.3 — the perception student inside Lab runs, A/B against seg + DA2 (milestone [`plans/v26.4.md`](plans/v26.4.md); plan [`plans/v26.4.3.md`](plans/v26.4.3.md); user 2026-11-29 "go ahead with v26.4.3 in parallel" (a first attempt was stopped and dropped by the user); runs in parallel with the user's iOS work, `RnD/` only; no Lab reviews or notes to save before the bump; collision v26.2.14 / worldmap v26.2.11 unchanged, 0 drift)

**What changed:**
- **The student is selectable in Lab runs.**
  - As the seg model: `/models/Student-HackEye26.4-48-736.pt`, behind the `SegmentationModel` interface (`engine.infer.student.StudentRunner`).
  - As depth: `student` (its metres as they are, anchor `none`) or `student-plane` (rescaled on the ground plane like DA2, anchor `plane`).
  - One forward per frame gives both.
  - `depth.npz` stores its ray range with `kind: "range"`. The collision pass and the worldmap stage convert it to planar z with the run's resolved field of view. Older runs and the other depth models are unchanged.
- **A run can be scored against the library reference without a DA3 rebuild.**
  - Entry points: `reference.score_against_library`, `GET /api/runs/{id}/reference/score`, `tools/reference_score.py`.
  - The build's own scores are unchanged. The scorer adds `depthRange`: z-depth × the lens secant, so DA2 is compared as a ray range like the reference and the student. It also adds a signed `biasMedian` per band.

**Drift:** a collision re-run of each A run under the new code gives byte-identical `events.json` / `hazards.json`, and worldmap arrays equal except the timing. **0 drift.**

**A/B** (736p, 6 fps; Chest-center-0004 0–454 s, Head-center-0001 0–532 s; scored against the library references of the same recordings).
- A = M-1280 + DA2 (production), B = student + `student`, C = student + `student-plane`.
- Depth = median abs-rel (`depthRange`) and bias; map = hindsight object IoU.

| Clip | Arm | Depth 0–5 / 5–10 / 10–15 / 15–20 m (bias 5–10) | Map object IoU 0–5 / 5–10 / 10–15 / 15–20 | Events (speech) | Lab ms/frame |
|---|---|---|---|---|---|
| Head-0001 | A | 0.100 / 0.130 / 0.167 / 0.187 (−0.10) | 0.342 / 0.171 / 0.085 / 0.044 | 186 (67) | 177 |
| Head-0001 | B | **0.078 / 0.072 / 0.075 / 0.115** (+0.04) | 0.324 / 0.163 / 0.079 / 0.053 | 168 (58) | 97 |
| Head-0001 | C | **0.072 / 0.068 / 0.084 / 0.132** (−0.03) | 0.329 / 0.165 / 0.084 / 0.056 | 173 (66) | 93 |
| Chest-0004 | A | 0.180 / 0.139 / 0.175 / 0.210 (−0.08) | 0.435 / 0.233 / 0.121 / 0.085 | 661 (83) | 183 |
| Chest-0004 | B | 0.366 / 0.384 / 0.344 / 0.172 (+0.38) | 0.325 / 0.199 / 0.150 / 0.132 | 485 (69) | 113 |
| Chest-0004 | C | **0.166 / 0.133 / 0.125 / 0.155** (+0.05) | 0.417 / 0.269 / 0.180 / 0.071 | 588 (76) | 93 |
| Head-0001 portrait | A | 0.094 / 0.175 / 0.233 / 0.245 (−0.17) | 0.118 / 0.109 / 0.074 / 0.037 | 239 (71) | 178 |
| Head-0001 portrait | B | 0.197 / 0.313 / 0.358 / 0.415 (−0.31) | 0.109 / 0.096 / 0.068 / 0.037 | 207 (73) | 92 |

- The build's own DA2 score (z against range, as stored in the references) for comparison: Head-0001 0.220 / 0.223 / 0.234 / 0.212, Chest-0004 0.205 / 0.199 / 0.260 / 0.300. These are about 0.03–0.1 worse than `depthRange`, because of the secant.
- Heading error against the reference: 3.6–5.6°/10 s in every arm; speed ratio 0.81 (A) → 0.92–0.96 (B, C) on Chest-0004, and 1.04–1.05 everywhere on Head-0001.

**Decision (the plan's rule, set before the A/B): the Lab default stays M-1280 + DA2.**
- The rule was: the student becomes the default only if B or C is no worse than A on map object IoU at 0–5 / 5–10 m and on depth at every band.
- C beats A on depth at every band on both clips, and B does so on Head-0001. But map object IoU at 0–5 m is lower in every student arm: C −0.018 (Chest-0004) and −0.013 (Head-0001); B −0.018 and −0.110.
- The student stays selectable: model `Student-HackEye26.4-48-736.pt` with depth `student-plane` is the best student setup. The user's reviews of student runs can overrule the rule.

**Findings:**
- **On a clip with good GPS (Head-0001) the student's metric depth is the best depth in the Lab:**
  - median 0.07–0.13 with bias under ±0.04 out to 15 m;
  - DA2 reads 10–21% short here, even after the lens correction.
  - It needs no ground-plane fit (B), and the plane fit adds little (C).
- **The map does not follow the better depth at 0–5 m yet.** A similar or lower object IoU with better depth points at the seg side (the student's seg differs from M-1280's on objects close up) or at the map rules tuned on DA2. To be looked at with the user's reviews.
- **Chest-0004's scale is in doubt, not only the student's.**
  - B reads 1.33× the reference there (+0.38 bias), while it agrees on Head-0001 and reads the Lab frames exactly as the dataset does (Lab vs dataset input: depth ratio 1.003).
  - The reference's own gait check on Chest-0004 gives step ratio 0.80 and an implied camera height of 1.61 m, against 1.28 m for the chest preset: the reference about 1.25× short, which agrees with the student.
  - Its GPS ratio (1.33, reference longer than GPS) says the opposite, but GPS is weakest there (DOP 3.4).
  - C (plane-scaled) lands on the reference's scale by construction.
  - The mount height of Chest-0004 is the open question, for the user.
- **Portrait is the student's weak spot on real Lab windows:** it reads 20–41% short, worse than DA2 (whose plane fit absorbs the scale). This is the v26.4.2 issue 2, now measured on the Lab's own portrait window.
- **Cost in the Lab:** 92–113 ms/frame for the whole loop vs 177–183 ms (5060 Ti).

**Tests.** Unit suite 1990 passed, 6 skipped, 2 xfailed. New: `test_student_runs.py` 9 (one forward per frame, YOLO + student depth, `kind` field, range → z at the collision and worldmap load), `test_range_to_z.py` 4, `test_reference_score.py` 9. `check.sh --full` passes on the v26.4.3 files (ruff, mypy --strict, eslint + node). E2E 109/109.

### Known / possible issues
1. **The rule kept the default on a 0.013–0.018 object-IoU gap at 0–5 m**, two clips, one run each. That may be within run-to-run noise; it was not measured. More clips (the iPhone recordings) would settle it.
2. **Portrait depth** (issue 2 of v26.4.2) blocks the student as a default for portrait users. Fix candidates: real portrait footage (the iPhone recordings), a higher portrait share in training, conditioning on the window's field of view.
3. **Chest-0004's mount height is uncertain** (above). The references, DA2-plane and C all inherit the chest preset's 1.28 m. If the real height was about 1.6 m, every metre of that clip is about 25% short.
4. **The depth score compares at the reference keyframes only** (2 fps), on the Lab's 120x68 depth grid, without movers. The map score inherits the hindsight rules (v26.4.0 issue 4).
5. **`depthMsPerFrame` is 0 for a shared forward;** the student's cost is in `msPerFrame`.

## v26.4.4 — position: a fused pose filter, a learned walking speed, and the map's self-alignment as today's largest pose error (milestone [`plans/v26.4.md`](plans/v26.4.md) stage 2; plan [`plans/v26.4.4.md`](plans/v26.4.4.md); user 2026-11-29 "go ahead with stage 2"; runs in parallel with the user's iOS work, `RnD/` + `common/config/` only; no Lab reviews or notes to save before the bump; collision v26.2.14 / worldmap v26.2.11 unchanged, 0 drift)

**Why.** Stage 2's gate is a pose error against the stage 0 reference below today's pose, with the head mount in the test set. Today's pose has three parts:
- the gyro heading with a slow GPS course pull;
- cadence × step length for the speed;
- the online map's own correction (`poseAlign`, v26.2.10), which with `ego.onePose` also drives the collision pass's world memory and tracks.

**Probe (Opus, before the plan).** A collision re-run with only `worldmap.poseAlign = false` dropped Head-0001's heading error from 5.44° to 1.98° per 10 s, which is the gyro's own agreement with the reference (`refVsGyro`). The map's accumulated correction reached −209° over that 531 s clip: it fights the gyro instead of fixing drift.

**What was built:**
- **`engine.position.fuse`** (W1): a causal EKF over `[x, y, heading, speed, gyro bias]`.
  - It steps at frame times, with the gyro integrated in between, using its own causal yaw rate.
  - Measurements: walking speed, standstill (zero velocity plus a bias look), GPS position and course, and an offline-only map-alignment input.
  - Config `ego.position` in `collision.json`.
- **`engine.position.steps`** (W2): a ridge model of the step length from 2 s IMU windows (cadence, bob, sway, accel std, gyro RMS, height, mount).
  - It has 7 coefficients plus an intercept, in `common/config/steps.json`, trained on the stage 0 reference speed of 14 library recordings.
- **In the pass:**
  - `ego.poseSource` `legacy` (default) or `fused`; `ego.speedModel` `rule` (default) or `learned`;
  - `ego.onePoseAlign` (default true; false skips the map's self-alignment);
  - in `fused` mode the frame's ego block gains `poseX`, `poseY`, `poseSigmaM` and `poseSource`, and `hazards.json` `settings.ego` reports what was effective.
  - All of these are switchable per collision re-run through the overrides.
- **Tools** (Lab container, CPU, about 15 s): `tools/position/{build_steps_dataset,train_steps,pose_eval}.py`.

**The learned walking speed** (leave-one-recording-out over the 14 training recordings):
- **Mean |log speed ratio|:** 0.029, against 0.059 for today's rule. Today's rule is GPS step length over the whole clip, else the 0.70 m prior.
- **Without GPS** it wins clearly: Chest-0001 0.92 vs 0.80, Chest-0007 1.01 vs 0.79, Head-0002 1.01 vs 0.82.
- **With GPS** it is about equal: medians 0.026 vs 0.022. The rule's GPS step is a non-causal, per-clip calibration.
- It reads up to 0.06 long on the 1080p clips, which were not in training.

**Sensor-only pose over all 19 library recordings** (pooled median per 10 s segment; translation m / heading ° / speed ratio):

| Variant | All 19 | Chest-0004 | Head-0001 |
|---|---|---|---|
| base (today's heading × today's speed) | 2.06 / 2.35 / 0.98 | 1.20 / 3.96 / 1.00 | 1.06 / 2.00 / 0.99 |
| today's heading × learned speed | 1.73 / 2.35 / 1.02 | 1.35 / 3.96 / 1.04 | 0.96 / 2.00 / 0.97 |
| fused (GPS on) × learned speed | 1.71 / 2.12 / 1.01 | 1.69 / 4.54 / 1.11 | 1.10 / 1.82 / 0.98 |
| **fused (GPS off) × learned speed** | **1.66 / 2.03 / 1.02** | **1.12 / 2.89 / 1.06** | **0.93 / 1.71 / 0.97** |

**GPS off by default in the filter (E3).** A sweep of the GPS settings (sigma 3 / 8 / 15 m, position off, course off, course sigma 30°, the walk-bias option) never beat GPS off:
- The course updates raise the 10 s heading error, Chest-0004 2.9° → 4.5°.
- The position updates work only through the course origin.
- So `ego.position.gps.enabled` is false; it stays switchable. GPS still feeds the legacy pose as before.

**The Lab A/B** (collision re-runs of fresh v26.4.4 runs, M-1280 + DA2, Chest-center-0004 0-454 s and Head-center-0001 0-532 s, 736p, 6 fps). Columns: `labVsRef` translation m / heading ° / speed ratio; map object IoU 0-5 / 5-10 m; speech, beeps and other events; events that differ from A.

| Clip | Arm | Pose | Map object IoU | Speech / other | Events ≠ A |
|---|---|---|---|---|---|
| Chest-0004 | A today | 2.70 / 4.01 / 0.81 | 0.435 / 0.233 | 83 / 578 | — |
| Chest-0004 | A0 `poseAlign` off | 2.18 / 3.85 / 0.86 | 0.435 / 0.232 | 95 / 617 | 909 |
| Chest-0004 | F fused, rule speed | 1.35 / 4.07 / 0.98 | 0.439 / 0.222 | 87 / 544 | 848 |
| Chest-0004 | FL fused, learned | 1.37 / 4.09 / 0.96 | 0.449 / 0.215 | 84 / 643 | 1000 |
| Chest-0004 | **FL0** FL + `onePoseAlign` off | **1.10 / 3.66** / 1.04 | 0.440 / **0.209** | 91 / 587 | 973 |
| Head-0001 | A today | 1.31 / 5.44 / 1.05 | 0.342 / 0.171 | 67 / 119 | — |
| Head-0001 | A0 | 1.05 / 1.98 / 0.99 | 0.345 / 0.164 | 71 / 122 | 81 |
| Head-0001 | F | 1.27 / 5.38 / 1.04 | 0.342 / 0.171 | 68 / 118 | 80 |
| Head-0001 | FL | 1.19 / 5.60 / 1.03 | 0.344 / 0.172 | 70 / 123 | 73 |
| Head-0001 | **FL0** | **0.93 / 1.62** / 0.97 | 0.348 / 0.165 | 72 / 132 | 114 |

("Events ≠ A" is the symmetric difference of (time, type, text) against A; "other" counts beeps and the other non-speech events.)

**What it says:**
- **The stage 2 gate passes with FL0** (filter + learned speed + no map self-alignment). Its pose error is below today's on both clips, the head mount included: translation −59% / −29%, heading −9% / −70%.
- **The filter alone (F, FL) does not fix the heading** while the map's self-alignment stays on: the map then re-bends the pose (Head-0001 5.4-5.6°). The self-alignment is the part to remove.

**Decision.** The default stays A, following the rule set before the A/B (pose below A on both clips; map object IoU at 0-5 / 5-10 m no more than 0.01 below A; sensor-only median translation below base over all 19):
- **FL0** passes everything except Chest-0004's map object IoU at 5-10 m: 0.209 against 0.233, −0.024.
- **A0** passes both clips, but its sensor-only pose is today's (the map is not part of it), so it is not below base.

Both are a collision override away:
- FL0 = `ego.poseSource fused`, `ego.speedModel learned`, `ego.onePoseAlign false`;
- A0 = `worldmap.poseAlign false`.

A default change would rewrite the speech and beeps of every new run (73-1000 events differ per clip), so it waits for the user's reviews of these arms, or for a map stage (stage 3) that is scored on the corrected pose.

**Drift.** The A arm (c2, v26.4.4 code) gives `events.json` and `hazards.json` byte-identical to c1, which was made by the v26.4.3 code before the restart.

**Tests:**
- New: `tests/engine/position/test_fuse.py` (11), `test_steps.py` (11), `tests/tools/test_pose_eval.py` (7), `tests/lab/test_position_pass.py` (7, including legacy output byte-identical to the pre-v26.4.4 config).
- Full gate (`check.sh --full`, after E3): 2026 passed, 6 skipped, 2 xfailed; ruff and mypy --strict clean. E2E 109/109.

### Known / possible issues
1. **Map object IoU at 5-10 m falls when the pose gets better** (Chest-0004 −0.024 for FL0; Head-0001 −0.006). One reading: the self-alignment made the map consistent with itself, which the hindsight map partly rewards. It was not checked whether the reference or the online map is right at those cells.
2. **The 10 s segment score cannot see slow drift.** GPS may still help over minutes (absolute position), and that is not measured. A minutes-scale score (absolute error after a 60 s window) is future work.
3. **Gyro bias without a standing span:** with GPS off and the walk-bias option off, a clip that never stands still keeps bias 0. Chest-center-0001 drifts −74° in `fused` against +73.5° in legacy (whose fallback uses the clip's quietest samples, non-causal). The walk-bias option (`ego.position.walk`) was neutral on heading but doubled the translation error without GPS, so it stays off.
4. **Chest-0004's scale doubt** (v26.4.3 issue 3) makes its speed ratios unreliable: A reads 0.81, the learned speed 0.96-1.04.
5. **The user-height weight is 0** because all 19 recordings use the 1.78 m default. A second user's recordings are needed before it is meaningful.
6. **The equivalence snapshot** `tests/fixtures/equivalence/labapi.json.xz` was patched in place (the new `ego` keys in the config body, then `ego.position.gps.enabled` false) rather than re-captured. The 9 case comparisons show 0 drift.
7. **The map-alignment input** of the filter (`ego.position.align`) is offline only: the pass runs the filter before the map exists.

## v26.4.5 — the bird's-eye refiner: a small top-down network over the online map, trained on the hindsight map; selectable, gate fails on Chest-0004 (milestone [`plans/v26.4.md`](plans/v26.4.md) stage 3; plan [`plans/v26.4.5.md`](plans/v26.4.5.md); user 2026-11-29 "go ahead with stage 3"; `RnD/` only; collision v26.2.14 / worldmap v26.2.11 unchanged, 0 drift)

**Why.** Stage 3 asks whether a learned top-down head can fill the online world map's gaps: far objects it has not voted on yet and cells it never saw. The online map has no learned part. The stage 0 hindsight map is a free label for every cell the user later walked past.

**What was built:**
- **Data (Opus, S0):** a v26.4.5 Lab run per library recording (19/19 done, M-1280 + DA2, 736p, 6 fps, `tools/birdseye/runs_batch.sh`).
- **`engine.birdseye`** (W1): the 20-channel input of a world-map frame: 3 frames (t, t − 1 s, t − 2 s, warped into frame t by the Lab pose) × 6 channels (kind one-hot, conf, surface / object layer present) + forward / right coordinates. Labels: the hindsight map at the reference pose (255 unknown / 1 surface / 2 object). The kind LUT moved here from `lab.stages.reference` (same output).
- **Dataset ds-v1** (`~/media/hackeye/birdseye/ds-v1/`, 1.5 GB, `tools/birdseye/dataset.sh`): train 15,326 keyframes (14 recordings), val 1,626 (Chest-0003, Head-0005), test 1,972 (Chest-0004, Head-0001); Head-0002 excluded (suspect scale).
- **Model** (W2, `tools/birdseye/{model,train,evaluate}.py`): a 4-level U-Net (24-48-96-192), 1.02 M parameters, 6.6 GFLOPs per map; two heads, kind (surface vs object) and known. 20 epochs, about 23 min on the RTX 5060 Ti, best val loss at epoch 10. Weights `models/BirdsEye-HackEye26.4-736.pt` (local, sha256 `9b7b4154…2a76`). Cost: 1 ms per map on the GPU, 8.6 ms on 6 CPU threads; the A14 timing is with the user.
- **Lab layer:** `lab/stages/birdseye.py` runs after the world-map pass when the weights exist (CPU, about 21 ms per frame, 1 min per test clip) and writes `collisions/<cid>/birdseye.npz`. Routes `GET /api/runs/{id}/birdseye`, `GET /api/runs/{id}/worldmap/birdseye/{i}.png`, `POST /api/runs/{id}/birdseye?cid=`. The World map panel has a **"Refined"** toggle (off by default). `score_against_library` adds `metrics.mapRefined`. The collision pass does not read the layer.
- **Thresholds** `tau_known` / `tau_obj` per band, chosen on val only (E2: per val recording, the online map's surface agreement and reference-known object IoU are floors): 0.75/0.75, 0.70/0.80, 0.65/0.80, 0.65/0.75 for 0-5 / 5-10 / 10-15 / 15-20 m.

**The A/B** (online map → refined layer, test clips, `evaluate.py`; object IoU / surface agreement / reference-known object IoU):

| Clip | Band | Object IoU | Surface agreement | Ref-known IoU |
|---|---|---|---|---|
| Head-0001 | 0-5 m | 0.342 → **0.431** | 0.987 → 0.994 | 0.33 → 0.34 |
| Head-0001 | 5-10 m | 0.171 → **0.345** | 0.987 → 0.995 | 0.16 → 0.26 |
| Head-0001 | 10-15 m | 0.085 → **0.284** | 0.985 → 0.992 | 0.07 → 0.20 |
| Head-0001 | 15-20 m | 0.044 → **0.243** | 0.980 → 0.986 | 0.03 → 0.16 |
| Chest-0004 | 0-5 m | 0.435 → 0.093 | 0.935 → 0.998 | 0.31 → 0.06 |
| Chest-0004 | 5-10 m | 0.233 → 0.074 | 0.872 → 0.995 | 0.16 → 0.05 |
| Chest-0004 | 10-15 m | 0.121 → 0.070 | 0.787 → 0.987 | 0.06 → 0.05 |
| Chest-0004 | 15-20 m | 0.085 → 0.054 | 0.622 → 0.975 | 0.03 → 0.03 |

Val (Chest-0003 + Head-0005) improves in every band: object IoU 0.315 → 0.503, 0.205 → 0.447, 0.128 → 0.367, 0.084 → 0.292, with surface agreement within 0.003.

**Gate (set before training): fails.** Head-0001 passes every rule (+0.20 object IoU at 10-15 and 15-20 m). Chest-0004 fails the object IoU and the reference-known rules at every band: the refiner's object recall collapses to 0.06-0.09 (online 0.47-0.65). By the pre-set rule the layer ships **selectable** (toggle off by default, still built and scored); collision use waits.

**0 drift.** A no-override collision re-run (c2) under the new code equals c1 on both test runs: events byte-identical, hazards identical (Head-0001 67 speech / 44 beeps, Chest-0004 83 / 174).

**Known issues:**
1. **Chest-0004 collapse.** The clip carries the "scale doubt" flag (its mount height is still open with the user). Its online map has low object precision (0.09-0.63) and high far-unknown share (0.78 at 15-20 m); the refiner treats it as surface. Likely a distribution shift from a wrong depth scale; the mount-height answer is the first thing to check.
2. **Overfitting.** Train loss 0.53 → 0.35, val loss noisy 0.51-0.57 (best epoch 10): 14 recordings are few. More recordings (the iPhone footage) and stronger augmentation are the levers.
3. **Unknown share rises near the user** (Head-0001 0-5 m 0.01 → 0.10): the known head is conservative at the chosen `tau_known`. At looser thresholds (0.5 / 0.5) object IoU is higher on both clips (Head-0001 0.572 / 0.510 / 0.449 / 0.378) but Head-0001's surface agreement falls 0.015-0.06 below online, so the surface rule would fail instead.
4. The layer runs on every collision pass when the weights exist (about 1 min of CPU per test clip), even with the toggle off.
5. **E2E flake:** `test_queued_phrase_does_not_trigger_watchdog_or_cancel` (speech stub timing) failed once in the full E2E run while the machine was loaded (check suite + training); it passes alone (110/110). The speech code is untouched by this version.

**Verification.** `tools/check.sh --full` on the commit (clean worktree): 2060 passed, 6 skipped, 2 xfailed. E2E 110/110 (one rerun, item 5).

## v26.4.6 — tracking + prediction head: world tracks scored against smoothed offline tracks, a learned association and path predictor; selectable, gate fails (milestone [`plans/v26.4.md`](plans/v26.4.md) stage 4; plan [`plans/v26.4.6.md`](plans/v26.4.6.md); started 2026-11-30 under the user's standing rule "continue automatically"; `RnD/` + `common/config/` only; collision v26.2.14 unchanged, `rule` 0 drift)

**Why.** Stage 4's gate is identity and path error of the world tracks against smoothed offline tracks. Until now they had only self-consistency scores (`innovM`, static speed). Stage 0's non-causal pose lets every observation of a clip be placed in one frame and linked with hindsight.

**What was built:**
- **Observations** (W1, `tools/tracking/extract_obs.py`): the hazards and world tracks of the 19 v26.4.5 Lab runs, saved before the bump (`~/media/hackeye/tracking/obs-v1/`, 59 k frames, 52 MB). The VERSION bump was done last for this reason.
- **Offline labels** (W1, `engine.tracking.offline`): image observations placed with the reference pose; static segments linked by average-linkage clustering (1.0 m), movers by constant-velocity bridges over gaps of up to 3 s (1.5 m); an RTS smoother per object. `labels-v1/` (11 MB): train 13,493 objects (14 recordings), val 1,318, test 2,130.
- **Evaluation** (W1, `tools/tracking/track_eval.py`): re-id error at re-acquisition, `correctShare`, fragmentation, merges, ID switches, static speed, prediction ADE / FDE at 1 / 2 / 3 s (movers and statics), per distance band. S3 added reading a learned run's `predPath` (`wPred`; rows without one keep constant velocity).
- **Learned head** (W2, `engine.worldtracks.learned`, `worldTracks.model` `rule` | `learned`): an association MLP (4,353 parameters) scoring re-identification pairs instead of the χ² gate + class cost, and a predictor MLP (29,577 parameters) adding a residual to constant velocity at 1 / 2 / 3 s from 2 s of history, ego motion and a map-kind patch; `predPath` per world track; `cpaM` / `ttcS` / `onCourse` on the predicted path. Weights `models/Tracks-HackEye26.4.pt` (143 KB numpy archive, local). Trained in 16 s on the GPU from a replay of the rule tracker over `obs-v1`; operating point (`assocMinP` 0.5, pre-gate χ² 16) on val only. Cost 1.93 ms per frame against 0.84 (CPU, 34 tracks).

**The A/B** (fresh v26.4.6 runs, M-1280 + DA2, 736p, 6 fps, Chest-center-0004 0-454 s and Head-center-0001 0-532 s; c1 `rule` vs c2 `learned`; `track_eval.py` against `labels-v1`; medians unless marked):

| Metric | Chest-0004 rule → learned | Head-0001 rule → learned |
|---|---|---|
| re-id error (m) | 0.90 → **0.75** | 1.46 → 2.15 |
| correct re-id share | 0.60 → 0.68 | 0.63 → 0.81 |
| world tracks per object (mean) | 1.90 → **1.58** | 1.58 → **1.44** |
| merged share | 0.29 → 0.16 | 0.36 → 0.07 |
| ID switches per min | 137 → 23 | 144 → 7 |
| static speed (m/s) | 0.06 → 0.06 | 0.06 → 0.07 |
| mover FDE 2 s (m) | 1.82 → **1.49** | 2.31 → **1.40** |
| static FDE 2 s (m) | 0.13 → 0.18 | 0.19 → **0.08** |
| speech / beeps | 83 / 174 → 82 / 173 | 67 / 44 → 67 / 44 |

**Gate (set before training): fails.** Met on both clips: mover FDE at 2 s at least 10 % lower, fragmentation not worse. Missed: re-id error on Head-0001 (+47 %), static speed on Head-0001 (0.06 → 0.07), static FDE on Chest-0004 (0.13 → 0.18), and events byte-identical (see the correction below). By the pre-set rule `learned` ships **selectable**; the default stays `rule`.

**Correction to the plan.** The world tracks are not shadow mode for speech: predictive speech (`speech.predictive`, on by default, `glue.predict_velocities`, v26.2.x) reads the velocity of trusted moving world tracks. The learned association and velocity resets therefore shift a few events: Chest-0004 3 of 661 events (e.g. "parked car at 11:45 in 7" → "in 6"), Head-0001 one phrase of 186, plus image-track id shifts. `CONTRACTS` and the worldtracks README now say so. `rule` stays byte-identical.

**0 drift.** `rule` writes exactly what it wrote before (the new keys are left out of `worldTracksSettings`); the equivalence snapshot gained only the four config keys.

**Known issues:**
1. **Re-id error on Head-0001.** The learned head accepts more re-acquisitions (correct share 0.63 → 0.81, ID switches 144 → 7) but the median error of the accepted ones rises: it links further, harder gaps. The error and the correct share pull apart; the metric pair, not one number, should drive the next operating point.
2. **Label noise.** Only 21 % of the world tracks match a label object (most are short flickers); constant velocity already has 2.7 m mean mover error at 2 s, so part of the mover gain is over a weak baseline. Use the numbers as relative between arms.
3. **Static FDE on Chest-0004** gets worse (0.13 → 0.18): the predictor's residual for statics is not zero. A static-gated residual (or zero for `staticLike` without promotion) is the obvious next try.
4. The weights were trained on v26.4.5 runs (M-1280 + DA2, 736p); retrain (`tools/tracking/{kinds,dataset,train}.py`) after any detector or depth change.

**Verification.** `tools/check.sh --full`: 2095 passed, 6 skipped, 2 xfailed. E2E 110/110.

## v26.4.7 — collision on predicted paths: course labels from the offline tracks, a selectable world-track course source; gate fails, `image` stays (milestone [`plans/v26.4.md`](plans/v26.4.md) stage 5; plan [`plans/v26.4.7.md`](plans/v26.4.7.md); started 2026-11-30 under the user's standing rule "continue automatically"; `RnD/` + `common/config/` only; collision v26.2.14, `image` 0 drift)

**Why.** A mover beep today comes from the image course (`roles.on_collision_course`: distance / closing speed, lateral + sideways speed × that time). The world tracks compute the same test in the world frame (`cpaM`, `ttcS`, `onCourse`) and nothing read it. The offline tracks of v26.4.6 give each mover's real future path, so whether a mover truly comes within 0.9 m of the user within 8 s can now be labelled.

**What was built:**
- **Course labels** (W1, `engine.tracking.course`): per mover object and frame, the closest approach of its smoothed path to the user's real path (reference pose) over 8 s; `course` = ≤ `beepLateralM` (0.9 m); `straightCourse` against the user walking straight on (what the rule assumes). Frames whose 8 s horizon is not covered are censored. Episodes = runs of true frames.
- **`tools/tracking/course_eval.py`** (W1): per-frame P / R / F1, episode hit, latency and warning time, false decision runs per minute, per band; for the pass's `collision` flag and the world tracks' `onCourse`. `extract_obs.py` gained additive keys (`hCollision`, `wOnCourse`, ...).
- **`roles.courseSource`** `image` (default) | `world` (W2): for a mover with a **trusted** world track, `course()` reads the previous frame's world track (time = `ttcS` or `cpaS`, signed `cpaM`, `onCourse`; the world-track step runs after roles, so one frame late, 0.17 s at 6 fps); otherwise the image course. `fast_warning` unchanged. In `world` mode each mover hazard carries `courseSource`.
- **`tools/tracking/course_fixtures.py`** (Opus): the review fixtures under the arms. `tools/collision_score.py` was broken since the v26.3.0 split (`tests/engine` shadowed `src/engine`); fixed by importing `engine` first.

**The A/B** (fresh v26.4.7 runs, M-1280 + DA2, 736p, 6 fps; I = c1 `image`, W = c2 `world` under `rule` tracks, WL = c3 `world` under `learned` tracks; the pass's beep decision against the real course labels; Chest-center-0004 0-454 s, 21 true episodes):

| Arm | P / R / F1 per frame | Episodes hit | False beep runs per min | Speech / beeps |
|---|---|---|---|---|
| I | 0.53 / 0.07 / 0.13 | 6 / 21 | 0.53 | 83 / 174 |
| W | 0.53 / 0.07 / 0.13 | 6 / 21 | 0.53 | 83 / 174 (events byte-identical to I) |
| WL | 0.33 / 0.03 / 0.06 | 4 / 21 | 0.40 | 82 / 173 |
| (world `onCourse` itself, rule tracks) | 0.50 / 0.28 / 0.36 | 11 / 21 | 5.2 | — |

Head-center-0001 has no true real-course episode (0 frames): I and W 0.34 false runs per min, WL 0. On the review fixtures (11 reviewed windows) all three arms give the same output: 290 collision beeps, 170 of 308 correct ticks kept, 3 of 67 wrong ones still said.

**Gate (set before the A/B): fails for W and WL.** W equals I (F1 +0.00, not +0.05): in the pass the world course is used for 30 % of mover hazards (3,443 of 11,390 on Chest-0004) but sets `collision` only 8 times, and those beeps coincide with the image ones. Mover beeps are decided mostly by the distance rules (`dangerSteps`, `movingDangerSteps`), not the course test. WL loses two episodes. `roles.courseSource` ships selectable, the default stays `image`.

**What it says.** The world tracks' own `onCourse` finds almost twice the true episodes of today's beeps (11 vs 6 of 21) but with ten times the false runs (5.2 vs 0.53 per min); trusted-only cuts the false runs to 0.12 per min and the hits to 7. The course question is decided where the beep is made, in `assign_role`, and swapping only the course test does not reach it. Stage 6 (the decision head) is where these signals (image course, world `onCourse` / `cpaM` / `ttcS`, trusted, distance, steps) become features of one learned decision, scored against these labels and the reviews.

**Known issues:**
1. **Few true episodes.** 21 on Chest-0004, none on Head-0001 and none on val (real truth); the straight truth has 43 / 2. The gate's per-clip recall and F1 are not evaluable on Head-0001; there only false beeps and fixtures applied.
2. **Fixtures do not discriminate.** The 11 reviewed windows produce no trusted moving world track that changes a decision (identical output in all arms); the course source cannot be judged on them.
3. **Short flickers.** About 79 % of world tracks match no label object and are not scored either way, so world false-beep rates are understated.
4. One frame of latency in `world` mode (stage order roles → world tracks), documented, not reordered.

**User answer, 2026-11-30: Chest-center-0004's mount height is about 1.20 m.**
- **The body model assumed 1.28 m** (chest `heightRatio` 0.72 × 1.78 m). The real mount is about 6 % lower, so that clip's metres were about 7 % long, not 25 % short.
- **The "scale doubt" of v26.4.3 is settled the other way.** The gait check's implied 1.61 m (v26.4.3 issue 3) is wrong for this clip. The 1.33× disagreement of the student and the GPS ratio is not a mount-height error, and the v26.4.5 Chest-0004 collapse cannot be explained by scale.
- **Actions:**
  - the recording's Lab settings now carry `cameraHeightM: 1.20`; they survive wipes, so every new run of the clip uses it;
  - its reference is rebuilt at 1.20 m; the 1.28 m build is kept in `~/media/hackeye/reference-old/Chest-center-0004-h1.28/`;
  - v26.4.8 S0 rebuilds the Chest-0004 track labels from the new reference.
- **Global ratio unchanged.** The chest `heightRatio` stays 0.72 until more mounts are measured; one clip is not enough to move the body model.
- **The rebuild at 1.20 m** (fresh run, same clip 0-454 s):

  | Build | Path | GPS ratio | Lab pose error per 10 s | Lab speed ratio |
  |---|---|---|---|---|
  | 1.28 m | 470.6 m | 1.33 | 2.70 m | 0.81 |
  | 1.20 m | 441.3 m | 1.23 | 1.96 m | 0.87 |

  The GPS and the Lab's own pose both move closer. The reference's gait self-check now flags the clip: step 0.61 m against 0.82 m expected, ratio 0.75 (`ok` false). The gait model, not the mount, is what misreads this walk.
- **Gotcha:** `tools/reference_batch.sh` reuses an existing Lab run with the same request, and the reference reads that run's c1. A changed recording setting only reaches the reference through a fresh run, so the run directory has to go first. The Lab has no run-delete route; the folder was removed by hand.
- **Not redone at 1.20 m:** the v26.4.7 numbers above (and those of v26.4.5 / v26.4.6) use 1.28 m. v26.4.8 is the first version measured at 1.20 m.

**Verification.** `tools/check.sh --full`: passes (2 pinned `Item` field tests updated for `wcourse` / `course_src`). E2E 110/110.

## v26.4.8 — decision head: a learned beep / speak decision distilled from the rules and fine-tuned on the reviews, plus a Lab Retrain step; selectable, gate fails (milestone [`plans/v26.4.md`](plans/v26.4.md) stage 6; plan [`plans/v26.4.8.md`](plans/v26.4.8.md); started 2026-11-30 under the user's standing rule "continue automatically"; `RnD/` + `common/config/` + `models/`; collision v26.2.14, `rule` 0 drift)

**Why.** v26.4.7 showed that the beep is decided in `roles.assign_role` (distance, steps, group and course together), so swapping one signal does not reach it. A learned head can weigh all of them, the world-track course included, and learn from the reviews.

**What was built:**
- **Rows** (W1, `tools/decision/extract_rows.py`): per danger item and frame, 72 features (image course, world `onCourse` / `cpaM` / `ttcS` / trusted from the previous frame, distance, steps, class group, motion, age) plus the rules' beep / speak and the course label (`labels-v2`); the 19-recording S0 batch gives 12,234 train / 1,620 val danger rows. Review rows come from the 11 fixtures replayed under `rule`, with the user's verdicts mapped onto items (337 rows, 92 % positive).
- **`engine.decision`** (W2, numpy only): an MLP of 72 → 64 → 32 → 3 (beep, speak, course as auxiliary output). Under `learned` it overrides `Item.collision` / `Item.speak` of the rules' dangers after `assign_role`. Role and urgency are unchanged, so it can silence a danger but never create one. `rule` is byte-identical; missing weights → fallback to `rule`, logged in the hazards' `decisionSettings`.
- **Training** (`tools/decision/{train,tuning,fold_eval}.py`, `run.sh`): distillation (torch, GPU), then leave-one-fixture-out numpy fine-tunes with a rehearsal sample + L2-SP; thresholds from val + the training folds only. Release `models/Decision-HackEye26.4.pt`, its distilled base beside it.
- **Lab:** `GET /api/decision` and `POST /api/decision/retrain` (CPU job: rebuild the review rows from the fixtures + the Lab's current verdicts, fine-tune, write `LAB_DIR/decision/Decision-<stamp>.pt`; nothing is activated). **Retrain** button in the review panel.
- **Config:** `collision.json` `decision` group: `model` `rule` (default) | `learned`, `weights`, `thresholds` (0 = the weights' own). `HACKEYE_DECISION_WEIGHTS` overrides the path.

**The A/B.** Distillation on val: beep F1 against the rules 0.915, speak 0.998. Final thresholds: beep 0.35, speak 0.40.

| Where | Arm | Correct ticks kept | Wrong still said | Episodes hit | False beep runs per min |
|---|---|---|---|---|---|
| 11 review fixtures (held-out folds, pooled) | rule | 170 / 308 | 3 / 67 | — | — |
| 11 review fixtures (held-out folds, pooled) | learned | 159 / 308 | 3 / 67 | — | — |
| Chest-center-0004 0-454 s (1.20 m) | rule | — | — | 6 / 24 | 0.79 |
| Chest-center-0004 0-454 s (1.20 m) | learned | — | — | 6 / 24 | 1.45 |
| Head-center-0001 0-532 s | rule | — | — | 0 / 0 | 0.34 |
| Head-center-0001 0-532 s | learned | — | — | 0 / 0 | 0.56 |

**Gate (set before training): fails on all three parts.** Fixtures: 159 < 170 kept (mostly chest0004_review11, 96 → 88), wrong said equal. Chest-0004: false runs +0.66/min against the +0.2 allowed. Head-0001: +0.22/min against +0.2. `decision.model` stays `rule`; `learned` ships selectable; no rule is retired.

**Known / possible issues:**
1. **The reviews are too one-sided to teach a silence.** 92 % of the review rows are "correct". The 3 wrong-said items (chest0004_review10) do not move, and the fine-tune mainly costs ✓. More ✗ reviews, or reviews of the learned arm, are what Retrain needs.
2. **Distillation is close but not exact** (beep rate 0.312 vs the rules' 0.285): the difference shows up as short extra beep runs off the true course.
3. **Only danger items are decided.** The head cannot add a beep for an item the rules gave a context role, so it cannot raise the episode recall (6 / 24); the world `onCourse` signal of v26.4.7 (11 / 21) is only usable to silence.
4. **Two fixtures (4929_review1 / _review2) have no review rows** and are scored with the final model (never trained on them).
5. **Lab gotcha:** the engine is imported once when the Lab starts. Re-runs made after an engine change and before a Lab restart silently use the old pipeline: the first c2 A/B was identical to c1 and was redone as c3 after a restart.

**Verification.** `tools/check.sh --files <v26.4.8 files> --full`: passes. E2E 110/110. `rule` 0 drift (quick equivalence test).

## v26.4.9 — cost pass: keyframe perception (`perception.keyframeEvery`) and cheaper student candidates; selectable, gate fails (milestone [`plans/v26.4.md`](plans/v26.4.md) stage 7; plan [`plans/v26.4.9.md`](plans/v26.4.9.md); started 2026-11-30 under the user's standing rule "continue automatically"; `RnD/` + `common/config/`; collision v26.2.14, 0 drift at `keyframeEvery` 1)

**Why.** The student costs 33.6 ms per frame on the A14 (v26.4.2 gate 3), and the user accepts down to 2 fps. The pose already runs at frame rate from the IMU, and the world tracks already predict.

**What was built:**
- **`perception.keyframeEvery`** (W1, `engine.pipeline.keyframe`):
  - perception runs on keyframes only;
  - in between, items move by ego motion plus the velocity of trusted world tracks, the map dead-reckons (`advance`), and the world tracks predict without counting a miss (`predict_only`);
  - the confirm / miss / closing-speed counters advance on keyframes only;
  - Lab: the run request carries `keyframeEvery` (inference skipped, the grid / depth / mask held between keyframes), and a collision re-run can override it.
- **Fixture stride** (W1): `--stride` and arms `K2` / `K3` in `tools/collision_score.py` and `tools/tracking/course_fixtures.py`.
- **Cheaper students** (W2): candidates c1 (1024x576), c2 (width 0.75) and c3 (width 0.625 at 1024x576), INT8 weights, Core ML exports in `~/media/hackeye/student/export-s2/`, plus an A14 prompt in `plans/v26.4.9-a14-prompt.md` (information only).

**Results** (full tables in the plan, E0 / E2 / E3):

| Arm | Fixture ✓ kept / 308 | Wrong said / 67 | Chest-0004 episodes / 24 | Chest-0004 FB / min | Head-0001 FB / min | Chest-0004 Lab wall |
|---|---|---|---|---|---|---|
| A6 (today) | 170 | 3 | 6 | 0.79 | 0.34 | 811 s |
| plain 3 fps | 61 | 0 | 0 | 0.26 | 0.00 | 570 s |
| plain 2 fps | 61 | 0 | 0 | 0.13 | 0.00 | 451 s |
| K2 | 72 | 0 | 0 | 0.13 | 0.00 | 631 s |
| K3 | 56 | 0 | 0 | 0.13 | 0.00 | 510 s |

| Student | Seg mIoU (≥ 0.449) | Depth per band | GFLOPs |
|---|---|---|---|
| release | 0.459 | reference | 146.9 |
| c1 | 0.425 | fail | 91.8 |
| c2 | 0.333 | pass | 86.8 |
| c3 | 0.293 | fail | 37.0 |

**Gate: fails.** Both keyframe arms lose most of the reviewed ✓ (72 / 56 against the 162 needed) and every true course episode on Chest-0004. None of the student candidates passes seg. `keyframeEvery` stays 1, and the student release is unchanged.

**Known / possible issues:**
1. **The danger rules are rate-bound.** Closing speed and confirmation need fresh frames, and a 0.33-0.5 s gap misses short true-course episodes. A lower rate needs rules retuned per rate or a decision head trained on keyframe rows; propagation alone is not enough.
2. **Map / pose scores and the per-frame perception cost were not measured** for the keyframe arms. The gate had already failed, and the Lab wall time (0.78× / 0.63×) is the proxy.
3. **Short student retraining.** The candidates got 2 epochs from a channel slice, against the release's 4, and lose the curated-mask gain in seg. A fair width test needs importance pruning or the full schedule (about 1-1.5 h each).
4. **INT8 activations were not tried.** Core ML calibration runs on macOS only, so it is an optional step in the A14 prompt.
5. **The Lab timeline does not mark keyframes.** The hazards frames carry `keyframe`.
6. **Items move by their own heading / speed dead reckoning**, not by the map's aligned pose.

**Verification.** `tools/check.sh --files <v26.4.9 files> --full`: 2183 passed, with 2 failures in `test_tools_imports` (`tools/student/evaluate.py` imported `parse_size` from a bare `train`, which resolves to `tools/decision/train.py`). Fixed by keeping the helper local; those tests then passed (145). E2E 110/110. 0 drift at `keyframeEvery` 1 (quick equivalence test).

## v26.4.10 — the v26.4 learned models move to HackEye-Models (plan [`plans/v26.4.10.md`](plans/v26.4.10.md); 2026-12-01, user "go for it"; `RnD/` + `common/` + `models/`; collision v26.2.14, 0 drift)

**Why.** The user: "the current custom models created in hackeye lab 26.4 belong in hackeye-models repo. please move them there including documentation, steps taken, how to train ... since they are new models each model must respect the 26.x.x used for versioning. adjust hackeye lab paths to use hackeye-models as it should."

**Decisions:**
- **The split.** HackEye keeps what the Lab and the app *run*: the engine (model architectures and inference included), the Lab, the offline reference (stage 0, nothing trained), fixtures, the rule logic and its scorers. HackEye-Models (branch `v26.4`, `learned/<model>/`) owns what *trains* a model: dataset builders, training / evaluation / export tools and their tests, the training data, the released weights and the model docs (what it is, steps taken, how to train, results).
- **Dependency direction.** HackEye-Models' training tools import the HackEye engine (HackEye `RnD/` mounted read-only at `/rnd` in the `hackeye-rnd` image). HackEye reads HackEye-Models only through read-only mounts: `/hackeye-models` (weights) and `/hackeye-models-repo` (code, for the decision Retrain button, `HACKEYE_MODELS_REPO`).
- **Versions (user rule).** Each model is named with the full HackEye version it shipped in: `<Model>-HackEye<26.x.x>[-classes][-res]` (minor dropped only when 0, so `Yolo26m-sem-HackEye26.1-48-1280` keeps its name). A retrained release takes the version it ships in. Interpretation recorded in the mail: "26.x.x" = the shipping app version, not a per-model counter.

| Model | Shipped in | Now (HackEye-Models `models/`, tracked) | Was |
|---|---|---|---|
| Perception student | v26.4.2 | `Student-HackEye26.4.2-48-736.pt` + `-int8.mlpackage` | `models/Student-HackEye26.4-48-736*` |
| Walking speed (steps) | v26.4.4 | `Steps-HackEye26.4.4.json` | `common/config/steps.json` |
| Bird's-eye refiner | v26.4.5 | `BirdsEye-HackEye26.4.5-736.pt` | `models/BirdsEye-HackEye26.4-736.pt` |
| Tracking head | v26.4.6 | `Tracks-HackEye26.4.6.pt` | `models/Tracks-HackEye26.4.pt` |
| Decision head | v26.4.8 | `Decision-HackEye26.4.8.pt` (+ `-distilled`, `-replay`, `-report`) | `models/Decision-HackEye26.4*` |

**What changed (HackEye):**
- `tools/{student,birdseye,decision,position}` and the model tools of `tools/tracking` left the repo (now HackEye-Models `learned/`), with their tests.
- Run-time code the Lab imports moved into the engine: `tools/birdseye/model.py` → `engine/birdseye/net.py` (BOUNDARIES: birdseye may import torch), `tools/decision/tuning.py` → `engine/decision/tuning.py`; new tests `tests/engine/birdseye/test_net.py`, `tests/engine/decision/test_tuning.py`, shared rows helper `tests/decision_rows.py`.
- The v26.4.7 course evaluation scores rule logic, so it stays: `tools/course/` (`course_eval.py`, `course_eval.sh`, `course_fixtures.py`, plus helper copies of `track_eval.py` / `extract_obs.py`; keep in step with HackEye-Models `learned/tracking`).
- Defaults `/models/...` → `/hackeye-models/<versioned name>` (`collision.json` `worldTracks.learnedWeights`, `decision.weights`; Lab student weights). Steps model: `HACKEYE_STEPS_MODEL`, default `/hackeye-models/Steps-HackEye26.4.4.json`, missing → rule.
- Seg-model picker hides non-seg releases (`BirdsEye-`, `Tracks-`, `Decision-`, `Steps-`).
- Decision Retrain imports `extract_rows` + tracking modules from `$HACKEYE_MODELS_REPO/learned/{decision,tracking}`; mount missing → 503 with a message. Output stays Lab-local.
- Compose: `/hackeye-models-repo` mount + env for `lab` and `rnd` (and staging / check composes).
- Data: `~/media/hackeye/{student,birdseye,tracking,decision}` → `~/media/hackeye-models/learned/<model>`. `reference/` (the Lab's library) and `cost/` (keyframe runs of the rule logic) stay.

**HackEye-Models side** (branch `v26.4` from `lab26.1`): `learned/` with per-model `run.sh` (shared `common.sh`), tests (`learned/test.sh`), READMEs per model, copies of the plans (v26.4, .2, .4, .5, .6, .8, .9) and DECISIONS entries in `learned/docs/`. Training never overwrites a release: plain runs write into their run dir, `--release <path>` writes a release and refuses an existing file.

**Verification.** 0 drift: a learned-arm re-run of Chest-0004 0-454 (`worldTracks.model` + `decision.model` learned) before (c2, old paths) and after (c3) gives identical `events.json` and `birdseye.npz`; `hazards.json` differs only in the weight path strings, `worldmap.npz` only in `ms` timings and NaN entries of `agreePrior`. HackEye unit suite in the Lab container and `tools/check.sh --full` pass; HackEye-Models `learned/test.sh` 64 passed (student 8, birdseye 16, decision 22, position 7, tracking 11); E2E 110/110 after the bump.

**Known / possible issues:**
1. **`Apple/` not touched.** `Apple/HackEyeBenchmarks` names `Student-HackEye26.4-48-736-int8` from HackEye `models/`; the package is now `HackEye-Models/models/Student-HackEye26.4.2-48-736-int8.mlpackage` (Xcode prompt in the mail).
2. **Cross-repo coupling.** HackEye-Models tools depend on the HackEye engine API at a given commit; a breaking engine change needs `learned/test.sh` re-run. The course helper copies in `tools/course/` can drift from `learned/tracking`.
3. **Student `.pt` (58 MB) is now tracked** in HackEye-Models, per that repo's rule (releases tracked); GitHub warns above 50 MB.
4. **Student epochs:** the v26.4.9 plan says the release had 4 epochs; DECISIONS v26.4.2 and the run log say 8. The model README uses 8.

## v26.5.0 — the Lab on iPhone footage: host IMU, lens from K, optional LiDAR (plan [`plans/v26.5.0.md`](plans/v26.5.0.md); 2026-12-05; branch `v26.5`; collision v26.2.14, worldmap unchanged, 0 drift on GoPro)
**Prompt.** User, 2026-12-05: production runs on mobile devices (iOS and Android), with the iPhone 12 Pro Max as the device for now. "from this point onward mobile device IMU is a given, even if an external device is being used and supplies its own IMU, the IMU from the mobile device hosting the app will always be present and taken into consideration." "take into account that lidar may not be present". "first order of business is adapting hackeye lab to the new footage + sensors." The GoPro library was removed from `~/media/hackeye` by the user; the first real recording is `Chest-left-iphone-0014`:
- 15 min, 3840x2160 HEVC at 30 fps, landscapeLeft, chest, left side;
- 27,219 frames, 0 drops;
- IMU at 100 Hz, 906 GPS fixes;
- 12,767 LiDAR frames at 320x180.

The recordings come from the iOS app's Capture feed (`Apple/` v26.1.1, now in `main`).

**Decisions (current rules, in `lab/CONTRACTS.md`):**
1. **The host IMU is always there.** Body signals (cadence, stationary, heading, walking speed) come from the phone hosting the app. Camera tilt comes from the camera's own IMU when it has one, from the host when the phone is the camera, and otherwise from the image. `collision.json` `resolved.egoSources` records which; GoPro runs add nothing.
2. **LiDAR is optional.** It is an extra (score, overlay); a run without LiDAR has `lidar: null`.
3. **The lens comes from the recording.** `hfovDeg` comes from the first frame's `K` (68.9° on the iPhone 12 Pro Max wide), with fallbacks to `lensCalibration` and then `fieldOfViewDeg`; the projection is rectilinear. Manual settings still override.
4. **Folder recordings:** `<media>/<name>/` or `<media>/iphone/<name>/`. Loose files keep the old layout.
5. **Parts:** a recording split at an orientation change is a chain of Lab recordings (`segment`), shown as "part k of n" with prev / next links. No stitching yet.

**Implementation:**
- **`engine.egosignals.iphone`** (W1): telemetry reader. `extract` returns the GPMF keys in video time.
  - Raw accel is `-(acc + grav)·g`, mapped per orientation into the GoPro channel order (up, right, back): portrait (y, x, z), portraitUpsideDown (-y, -x, z), landscapeLeft (x, -y, z), landscapeRight (-x, y, z).
  - `gyro_bias_corrected`: CoreMotion has already removed the gyro bias, so `heading_series` skips `estimate_bias` (source "device"). Before this, the Lab's own bias removal injected 17° per 60 s.
- **`engine.egosignals.lidar`:** `HELIDAR1` reader with lazy offset reads and nearest-frame lookup by video time (within 70 ms).
- **Lab** (W2):
  - folder discovery, recording extras (`source`, `device`, `telemetry`, `lidar`, `segment`, `headerDefaults`), settings defaults from the header with a "from recording" tag;
  - `sensors_for` dispatch and cache (extras kept as JSON);
  - a native portrait file is always the full frame (`profiles.camera_window`);
  - `gps_at` gives NaN speed as `null` (it broke `hazards.json`);
  - E2E runs on `Chest-left-iphone-0014`.
- **LiDAR stage** (W3): `runs/<id>/lidar_score.json` scores the raw `depth.npz` (`basis: raw`) and the depth as the collision pass uses it (`scaled`: × per-frame `ego.depthScale` of the newest collision run). Also `GET /api/runs/<id>/lidar`, a run-panel line, and a "LiDAR" overlay layer (off by default).
- **`tools/iphone_check.py`:** the importer gates on a real recording.

**Verification** (`Chest-left-iphone-0014`):
- **Importer gates:**

  | gate | result |
  |---|---|
  | (a) accel vs CoreMotion gravity | 2.94° median |
  | (b) 60 s heading change vs CoreMotion | 5.74° median, target 5, **missed**; whole walk −119.5 vs −119.5° |
  | (b2) heading vs GPS course | 10.5° median (information) |
  | (c) cadence in band | 95.4% of moving time, 1.86 Hz median |
  | (d) chest pitch within ±25° | 99.2% (−7.4° median) |
  | (e) LiDAR | 4.96 m median centre depth; every frame within 70 ms |

- **Gate Lab run `2502efafebe6`** (0–450 s, 6 fps, 736p, M-1280 + DA2 metric):
  - 2,700 frames in 10.4 min;
  - hfov 68.9° rectilinear; egoSources host / host; heading and cadence from the IMU;
  - cadence 1.89 Hz, speed 1.31 m/s vs GPS 1.23;
  - 70 speech lines and beeps in 450 s;
  - LiDAR matched on all 2,700 frames.
- **First measured depth check.** Raw DA2 metric reads 1.86× the LiDAR (0–5 m bias +2.9 m). The gait / ground-plane depth scale (0.518) brings it to 9% median error at 0–5 m (bias −3%; 7–9% from 2 to 8 m). So the body-based calibration holds on a new camera. Below 2 m the scaled depth still reads 0.7–1.0 m too far (DA2 compresses the near range).
- 0 drift on the GoPro corpus (`test_equivalence_quick`, review fixtures). Unit suite, `tools/check.sh` and E2E: see the commit.

**Known / possible issues:**
1. **Heading over 60 s:** gyro heading vs CoreMotion is 5.74° median (p90 16°), against GPS course 10.5°. The phone's fused attitude (CoreMotion, Android rotation vector) could be the heading source on mobile (v26.5 analysis).
2. **External cameras:** the tilt label says "image", but the engine still takes pitch / roll from the host IMU's gravity (one sensor stream). That's wrong for Meta glasses or a head camera with the phone on the body. No such footage yet.
3. **Rules tuned on a 118° fisheye:** side limits, reach and the step thresholds were tuned on GoPro HERO5 footage; on a 69° rectilinear lens the field is narrower and the items are larger. Unreviewed on iPhone.
4. **Near range below 2 m:** the scaled DA2 depth is +0.7 to +1.0 m too far. LiDAR could anchor it where present (v26.5.x).
5. **Student depth:** `kind=range` assumes an equidistant lens; on a rectilinear iPhone, the student's `range_to_z` is approximate.
6. **Meta glasses:** VFR (about 7 fps) is analysed as CFR; no K and no LiDAR. Portrait recordings without `K` get no hfov default.
7. **E2E:** the iPhone recording has few danger phrases in its first 120 s, so the E2E speech tests fall back to any speech event. The GoPro crosswalk assertions are guarded (`GOPRO_CROSSWALK_REC`).
8. **GoPro media is gone:** the GoPro media tests skip, and the GoPro review fixtures still run (they are self-contained).

**Process note (after the ship, 2026-12-05):**
- Merging `main` into `v26.5` failed with add/add conflicts: `main` holds squash commits, so it shares no history with the milestone branch. The iOS commits were cherry-picked instead.
- While the conflict was open, `RnD/VERSION` held conflict markers. The Lab's VersionWatcher took that as a version change and wiped the Lab (one fresh run lost, then re-created).
- Rule from now on: cherry-pick between `main` and a milestone branch, never merge; and never leave `RnD/VERSION` mid-edit while the Lab is up.

## v26.5.1 — rig, lens, time and the walking frame (plan [`plans/v26.5.1.md`](plans/v26.5.1.md); 2026-12-05; user "go for 26.5.1, 26.5.2 and 26.5.3 ... in order"; collision v26.2.14, 0 drift on GoPro)
**Prompt.** Milestone [`v26.5.md`](plans/v26.5.md) §2.1/2.2/2.5/2.6 and the user's answers Q1 ("walking direction") and Q2 (the harness tilt and position vary per use).

**Built** (W1, then W2, both Sonnet):
- **`engine.core.lens.Lens`** (fx, fy, cx, cy, w, h, pinhole / equidistant) is used everywhere a ray or a bearing is made.
  - The call sites: ground geometry, clock, lateral, map observer, plane anchor, items, world-track view edges, the gravity horizon, and `range_to_z` in the Lab stages.
  - `from_hfov` reproduces the old math bit for bit (GoPro).
  - The Lab builds the Lens from the median telemetry `K`, scaled to the grid. `resolved.lens` is written only when its source is `K`.
  - The header hfov default now comes from the same median K (68.3° on 0014, was 68.9 from the first frame).
- **Per-frame timestamps** from the telemetry (`frame_t`), with a fallback to index / fps.
- **`ego.headingSource: "device"`**: the yaw about gravity from CoreMotion's fused attitude. `auto` stays on the gyro (`ego.autoHeading: "imu"`).
- **Walking frame:** ψw is estimated from the GPS course minus the device heading (a causal 30 s circular median, ±25° clamp). It drives the lane centre and width, the map corridor, blocked-ahead, and the clock and pan of every item. Selectable with `ego.walkingFrame: auto`; **default `camera`** (see below).
- **`ego.groundVisibleFromM`** per frame for mobile rigs: `H / tan(atan(yn_bottom) − pitch)`, from the live gravity pitch, the Lens and the camera height. v26.5.3 consumes it.
- **Phone GPS course pull** `ego.gps.mobileCourse` (default false). The GoPro 36-fix rule assumed an 18 Hz GPS, so it never ran on 1 Hz phone GPS. A 4-fix rule exists when the key is turned on.

**Measured** (`Chest-left-iphone-0014`):
- **Heading over 60 s, scored against the GPS course (n = 640):** device 10.7° median (p90 29.9), gyro 10.5 (27.9), imu+gps 7.7 (30.5, but partly circular). The whole-walk turn is device −117.5°, gyro −119.5°, imu+gps −143.3°. The GPS pull injects about 24° → off on phones; device is no better than gyro → `auto` stays gyro.
- **ψw** median +0.1°, IQR 17°, p10/p90 −15/+19°. It tracks heading drift and GPS course noise (courseAcc median 53°), not a harness yaw. With it on, 17 of 46 clocks changed (0–450 s), unverified → **default `camera`**. The walking frame stays the user's rule (Q1); a reliable estimator is v26.5.3 work (focus of expansion from optical flow, no heading needed).
- **Defaults vs v26.5.0 with the Lens excluded:** 0 of 77,804 hazard clocks and 0 of 40 phrases differ.
- **Gate run `2502efafebe6`** (0–450 s, 736p, 6 fps):
  - lens source K: fx 176.96, cx 120.35 (grid 240x135);
  - groundVisibleFromM median 2.45 m (p10 1.79, p90 2.86);
  - 78 speech lines and beeps (v26.5.0: 70; the K lens moves bearings up to 0.4° at the edges, and the hfov changed from 68.9 to 68.3);
  - LiDAR as used: 8.5% median at 0–5 m, bias −1.8% (v26.5.0: 9.0%, −3.4%).
- **0 drift:** equivalence quick (the `labapi` corpus case updated by hand for the issue catalogue and the new config keys), the review fixtures, orientation, `tests/engine`, `tests/lab`.

**Known / possible issues:**
1. **Walking frame not reliable from heading + GPS** (ψw IQR 17°): default `camera`. O27 stays open; the FOE estimator goes in v26.5.3.
2. **Heading:** device vs gyro is equal within noise. Every score is dominated by phone GPS course noise. O38 stays open.
3. **Not yet in the walking frame:** `bearing`, `distance_m` and `lateral_m` and the metric lateral tests (roles, movers, tracking, map) are still in the camera frame (v26.5.3).
4. **Square-pixel shortcuts:** `focal_px` and `ground_distance_m` use `fx`, and after the grid rounding `fy` differs by a hair.
5. **Still on the scalar hfov:** the flow heading, keyframe propagation and `pan_shift`. The reference and student labels stay on the hfov path (v26.5.2).
6. **Distortion:** the iPhone distortion table is stored, not applied (wide lens; the video's distortion correction state is not in the header).
7. **Lab UI:** the heading select doesn't offer `device`; it works through a JSON override.
8. **`tools/equivalence.py capture --only X`** rewrites `manifest.json` with only X. Patch the corpus by hand, or capture everything.

## v26.5.2 — depth on the new base (plan [`plans/v26.5.2.md`](plans/v26.5.2.md); 2026-12-06; collision v26.2.14, 0 drift on GoPro)
**Built** (W1 depth and W2 reference, Sonnet, in parallel on separate files):
- **LiDAR scale anchor** (`engine.depthscale.lidar`, config `depth.lidar`). Per keyframe, `median(LiDAR / mono)` over the static pixels with LiDAR in 0.5–5 m (≥ 300 pixels; hold 3 s, then the plane scale), smoothed by a log-space EMA of 0.5 s. `ego.depthScaleSource` is `lidar | plane`.
- **Near fusion:** `used = w·L + (1−w)·scale·mono`, with `w = clip((5 − L)/1, 0, 1)` (no step at the hand-over). It feeds items, the ground corrector and the live map. The engine receives LiDAR as an optional per-frame input (`lidar=`) and never reads files.
- **Camera height and pitch from the LiDAR ground plane** (RANSAC + SVD on the walkable points): `ego.lidarHeightM`, `lidarPitchDeg`, `cameraHeightM` (10 s median) and its source. `groundVisibleFromM` uses the LiDAR height.
- **Non-LiDAR tuning** (mobile and plane only): `depth.mobile.objectFactor` 0.75 on the plane-scaled mono depth of static-object pixels. Against LiDAR, ground pixels read 1.0–1.05 but objects 0.6–0.8 in both halves of the walk. A near correction based on depth alone can't fix 0–1 m, because the ground is first seen at about 2.4 m.
- **Score v2:** `lidar_score.json` gains `used` and `used.heldOut`. `depth.lidar.holdOut` withholds every n-th LiDAR record (scoring only; default off).
- **Reference library on iPhone:** `engine.reference.rectify` and `engine.student.labels` go through the `Lens` (pinhole K: rectify is the identity apart from the window; the GoPro path is bit-identical). The stage uses telemetry times and the host-IMU gait (`sensors_for`), and `tools/reference_check.py` is new. A reference of `Chest-left-iphone-0014` 0–450 s is in `/media/reference`.

**Measured** (`Chest-left-iphone-0014`, collisions on run `e7680c2e2761`):

| Measure | v26.5.1 | v26.5.2 |
|---|---|---|
| LiDAR on, held-out 0–450 s, 0–5 m | 8.5% / −1.8% | 5.8% / −0.3% |
| LiDAR on, held-out 0–450 s, 0–1 m | +1.05 m | +0.58 m |
| LiDAR on, held-out 0–450 s, 1–2 m | +0.78 m | +0.18 m |
| LiDAR on, held-out 0–450 s, 3–5 m | 8.6% | 5.4% |
| LiDAR on, held-out 450–907 s, 0–5 m | 26.6% / +26.3% | 9.4% / +0.7% |
| Scale source | — | LiDAR on 99.5% of frames |
| LiDAR off, tuned 0–450 s (fit), 0–5 m | 8.5% | 8.3% |
| LiDAR off, tuned 0–450 s (fit), 1–2 m | +0.78 m | +0.43 m |
| LiDAR off, tuned 450–907 s (check), 0–5 m | 26.6% / +26.3% | 17.2% / +13.1% |
| LiDAR off, tuned 450–907 s (check), 1–2 m | +0.96 m | +0.46 m |

- **Camera height** from LiDAR: 1.41 m median (p10–p90 1.33–1.53), against the 1.28 m body setting (1.78 m × the chest ratio, about 9% low; the setting is unchanged). LiDAR pitch vs gravity pitch: +0.16° median difference, MAD 1.3°, correlation 0.93. Visible ground: 2.69 m.
- **Reference vs LiDAR:** 5.6–7.1% median relative error at 0–8 m. Path vs GPS ratio 0.935, with minutes 1–7 at 0.94–1.12 and an rms of 1–2.5 m. The first minute is GPS warm-up.
- **Speech, full walk vs v26.5.1** (c1: 114 speech lines, 116 beeps): LiDAR on gives 123 / 169, LiDAR off tuned gives 114 / 176. There are more beeps because object distances shrink. Unreviewed.

**Known / possible issues:**
1. **The no-LiDAR scale level is still scene-driven:** the plane scale stays near 0.52 while the LiDAR-implied scale swings 0.38–0.57. That leaves +13% on 450–907 s; the gait does not track it.
2. **0–1 m is still +0.4 to +0.6 m too far on held-out frames.** LiDAR fusion makes it exact where a record exists. O41 is partly addressed.
3. **Unreviewed speech:** more beeps, from the shorter object distances.
4. **Offline world map:** `lab/stages/worldmap.py` gets the LiDAR scale but not the near fusion. The live map does.
5. **Collision re-runs don't refresh `lidar_score.json`.**
6. **Library permissions:** `/media/reference` was root-owned and needed `chown 1000` (a fresh mount may repeat it). The library `run.json` says end 907 s for a 0–450 s reference.
7. **The camera height setting (chest ratio) is about 9% low** vs LiDAR. When LiDAR is present the LiDAR height is used.

## v26.5.3 — rules for a 69° camera (plan [`plans/v26.5.3.md`](plans/v26.5.3.md); 2026-12-06; every change gated to mobile rigs, 0 drift on GoPro)
**Prompt.** Milestone §2.3 (a)–(c), the user's Q1 / Q2 answers and backlog 5–8 ("go with your picks"). No iPhone reviews exist yet, so the gates are objective (tracks, pose, fixtures) and every new phrase is listed for review.

**Built** (W1, then W2, Sonnet):
- **Near-zone hold** (`roles.nearHold`, `engine.tracking.hold`). A static in-lane danger that leaves the bottom edge (clipped, or nearer than `groundVisibleFromM` + 0.5 m) is held as a ghost at its world-track or last measured position, so it keeps the 0–2 step ladder.
  - It ends as `passed`, `gone` (≥ 80% ground cells where it should be, for 2 keyframes), `rematch`, `expired` or `lost`.
  - A mover with a track coasts `moverSeconds` (4 s).
  - Output: `heldFromMemory` / `held`, `hazards.hold`.
- **Side hold** (`roles.sideHold`). A tracked mover (age ≥ 1 s, believable speed) whose box touches a side edge, or is within 5° of it, coasts 4 s. Passing-close, "moved away" and "from left / right" read it, with the clock taken from the world position.
- **Backlog 5** (`roles.peopleBeside`):
  - a person more than half a lane + 0.7 m off the walking axis, who isn't closing laterally, on a collision course, or a rider, stays silent;
  - catching up on a person ahead gives a beep, not a phrase.
- **Backlog 6–8 kept** (checked on iPhone):
  - rule 9b fired 6 times (buildings in danger runs; beeps carry them);
  - the 2.0 m/s vehicle level (0.4 would add 3 vehicle phrases and churn);
  - the 10-step reach (no person at 10–13 steps in the first 2 s).
- **Grid cells → angles** (`engine.core.cells`). The config values are cells of the GoPro lens (0.4917°/cell). A mobile run scales lengths by `lin` = 0.4917 / its degrees per cell (1.519 on 0014) and areas by `lin²`. Ten keys are converted:
  - `stationary.enterPx` / `leavePx`;
  - `minRegionRows`, `passUnderRows`, `boundaryMarginPx`;
  - `personSplit.valleyRows` / `minPiecePx`, `tree.gapRows`;
  - `motionMinRowsBelowHorizon`, `groundDepth.minRowsBelowHorizon`.
  - The flow heading, `pan_shift` and the keyframe box shift use the Lens. **`cells.skip` defaults to `minComponentFraction` and `distance.anchorMinCells`:** a noise filter and a sample count are cell-scale by nature (converting the filter lost 28% of item-frames).
- **FOE walking frame** (`engine.core.foe`, `ego.walkingFrame: foe`). The focus of expansion is the least-squares point of the Farneback flow lines (weight = magnitude capped at 3 px), taken while the gyro turn rate is < 6°/s and the user is walking; then a causal 20 s median, ±25° clamp. `tools/foe_check.py`.

**Measured** (`Chest-left-iphone-0014`, collisions on `e7680c2e2761`: c1 v26.5.2, c6 W1, c16 final):
- **Speech / beeps / item-frames:** c1 123 / 169 / 78,044; c6 119 / 173 / 78,052; **c16 120 / 194 / 73,276**. 66 speech lines are identical between c6 and c16.
- **Near hold:** 10 episodes (1 passed, 9 rematch). Propagated vs re-detected distance: median error 0.25 m. Pass-through pole at 694.5–695.7 s: the pose walked 1.63 m against a 1.60 m exit distance (the gait gave 1.19 m, 73%). It beeps at 695.2 s.
- **Side hold:** 16 coasts. 5 of them, all people, matter, including a new beep at 147.7 s for a person passing at arm's length.
- **People beside:** 11 person phrases removed (141.2, 160.0, 228.3, 238.3, 309.8, 453.3, 513.0, 606.0, 616.0, 681.3, 754.2 s), and catch-up beeps at 635.7 / 635.9 / 818.0 s.
- **FOE ψw:** IQR 5.18° over the whole walk (GPS minus heading: 17.1°). The halves give 6.04° / 1.46°, with medians −4.45° / +0.28° (a step near 300 s). The stability test fails narrowly, so `ego.foe.auto` is false and the default stays `camera`. With `foe`, the clock changes on 50% / 14.5% of hazard-frames, e.g. 145.3 s 1:30 → 1:45.
- **0 drift:** `cells.mode off` reproduces c6 on all 5,442 frames. The GoPro equivalence corpus, the fixtures and orientation pass (the labapi snapshot was re-captured for the new config keys).

**Phrases for the user's review** (new or shifted against v26.5.2, all existing templates):
- 145.2 "person at 1:15 in 3"
- 230.8 "person moving away at 1:15 in 5"
- 232.7 "person at 12:45 moved away"
- 238.5 "person at 12:30 in 6"
- 453.5 "person at 12:45 in 6"
- 455.0 "cyclist at 12:45 in 4"
- 456.0 "parked car at 12:30 started moving away" (suspect: a side effect of the people rule)
- 606.0 "person at 11:30 in 6"
- 616.7 "person at 11:15 in 4"
- beeps at 147.7, 455.3, 635.7, 635.9, 695.2, 818.0 s

The cell conversion adds about 21 beeps (c6 → c16), unreviewed.

**Known / possible issues:**
1. **Near hold has little field evidence:** 1 real pass-through. `gone` / clear-ground has unit tests only.
2. **The gait distance is 73% of the pose distance** on that pass-through (one sample).
3. **456.0 s "parked car … started moving away"** is suspect.
4. **The cell conversion adds about 21 beeps** (+12%) and removes about 6% of item-frames. Unreviewed.
5. **The FOE walking frame isn't the default** (a step in the first half; possibly a real harness shift). Turning it on is a one-flag change (`ego.foe.auto`).
6. **Side-held vehicles are noisy line fits** with no effect yet.
8. **E2E `test_level_colour_opacity_and_class_level`** failed once in the full run (an overlay pixel wait) and passed alone: a timing flake, watch it.

## v26.5.4 — standard conditions hardening (plan [`plans/v26.5.4.md`](plans/v26.5.4.md); 2026-12-06; user "lets first tackle making it as close to perfect on standard conditions"; parts stitching deferred)
**Built** (W1 audit, W2 no-LiDAR depth, W3 walking frame / Lab gaps; Sonnet, in parallel):
- **`tools/speech_audit.py`:** every phrase and beep of a collision is labelled against LiDAR (depth inside the item's outline), confirmed tracks and the lane.
  - Labels: real / wrong distance / phantom / beside / unknown / surface.
  - `--config v26.5.1|2|3`, `--set`, `--compare`.
- **Image range kept near** (`source.lidarNearM` 5, `lidarShortM` 0.3; mobile, LiDAR-scaled frames). An item within 5 m by image depth isn't placed more than 0.3 m nearer by the map, a world track or a solid snap. It's stretched back along its own ray, so the clock and role stay. Judged walls are excluded: clamping them lost real building beeps.
  - Against LiDAR, map-placed statics had a p10 error of −0.92 m and track-placed movers a median of −0.48 m.
- **No-LiDAR plane scale tracking** (`distance.planeTrack`; mobile, plane depth, no LiDAR): `scale = gain · (H/h) · (hRef/h)^(γ−1)`, where `h` is the 8 s log-EMA of the plane-fit height. Defaults γ 3.5, hRef 2.46, gain 1.069. The plane scale used to be frozen after the first 6 fits. The per-frame `H/h` predicts the ground-implied LiDAR scale at r = 0.78 (log-log slope about 3.6).
- **The FOE walking frame is the default for mobile rigs** (`ego.walkingFrame: auto`, `ego.foe.auto: true`). A shift detector splits the walk at harness shifts (`shiftsS`, per-segment IQR).
- **Offline world map:** LiDAR near fusion, like the live map.
- **Per-collision LiDAR score:** `collisions/<cid>/lidar_score.json` (v3), refreshed by re-runs. `GET /api/runs/<id>/lidar?collision=cN`; the run panel shows the shown collision's score.
- **E2E flake fixed:** the overlay test waited for any alpha, then read a neighbouring frame's mask colour. It now waits for the probe level's exact colour.

**Measured** (`Chest-left-iphone-0014`, run `e7680c2e2761`):
- **Audit, beeps** (real / wrong / phantom / beside / unknown):
  - v26.5.3: 141 / 15 / 2 / 1 / 5;
  - with the near-range fix: 144 / 6 / 2 / 1 / 5;
  - 0 real events lost (each has a same-class event within 3 s).
- **Audit, speech:** 64 → 66 real, 3 wrong, 2 phantom.
- **No-LiDAR, 0–5 m vs LiDAR** (fit on 0–450 s, check on 450–907 s): 8.3% / −2.6% → **5.9% / +0.8%** on the first half, 17.3% / +13.2% → **10.5% / +4.9%** on the second. Stable across γ 2–4 and EMA 4–8 s. LiDAR-on output is identical (path not reached).
- **0–1 m "bias" is regression to the mean,** not a depth error. Binned by the mono distance instead of the LiDAR distance, LiDAR/mono is 0.9–1.07 in every near bin. No change was made.
- **FOE:** one shift detected at 309 s (5.9°). Segments 1–309 s (median −5.71°, IQR 3.17°) and 309–907 s (+0.22°, IQR 1.50°).
  - LiDAR height (1.41 / 1.42 m), the pitch and the gravity roll don't move, and a plane can't see yaw. The street vanishing point in frames at 285 s and 315 s moves by about +5°, so it's most likely a phone yaw slip on the harness.
  - Rule passed (IQR < 6° per segment).
- **Audit with FOE vs the camera frame** (current defaults):
  - speech 117 (59 real) vs 122 (66 real); beeps 203 (159 real, 7 wrong) vs 188 (144 real, 6 wrong);
  - FOE adds 14 real beeps (mostly right-side buildings and poles at 1–3 m, which the walking-axis lane now includes) and drops 4 real beeps (buildings at 719–734 s, a pole at 765.7 s);
  - 5 early phrases at 4–6 m drop (25.5, 452.2, 532.3, 578.3, 770.5 s), some replaced by beeps;
  - no real obstacle is left without a warning.
- **Offline map self-agreement** with fusion: 0.8577 vs 0.8576 (neutral).

**Known / possible issues:**
1. **The FOE default changes clocks** on 49% / 17% of hazard-frames (halves); the user's review should judge it. `ego.walkingFrame: camera` restores the old frame.
2. **The harness shift at 309 s is not sensor-verified** (yaw is invisible to the plane).
3. **No-LiDAR γ / hRef / gain are fitted on one recording and one mount.** The gain absorbs the camera-height setting being about 9% low.
4. **Object factor 0.75 differs by half** (about 0.8 / 0.65).
5. **Remaining wrong beeps:**
   - judged-building map distances 0.8–1.0 m off (10.2, 573.5, 611.8 s);
   - mono 1–1.5 m off (596.8, 621.8, 628.7, 730.7, 746.2 s).
6. **Phantom cyclists** with tracks under 1 s at 168.7 and 323.2 s (2 samples).
7. **c1's `worldmap.npz` / `birdseye.npz`** need a rebuild after the offline fusion (the recreated review run has them).

## v26.5.5 — remaining false warnings, body calibration, recording spec v2 (plan [`plans/v26.5.5.md`](plans/v26.5.5.md); 2026-12-06; user "lets make the project advance as much as possible before i start devoting my time into reviews"; 0 drift on GoPro)
**Built** (W1, W2 and W3, Sonnet, in parallel):
- **Wall faces pulled to the image depth** (`source.lidarFarM` 0.3; mobile, LiDAR-scaled frames, image within 5 m). The face / edge test spoke the nearest protruding face cell, 0.8–2.9 m farther than the wall, while image depth and LiDAR agree on the wall (median 0.0 m). It can only move a face nearer.
- **LiDAR under static items** (`depth.lidar.item*`; mobile, LiDAR-scaled frames): the LiDAR pixels under the mask's lowest rows (≤ 5.5 m, ≥ 3 pixels, ≥ 25% of the selection). Thin masks (≤ 8 depth columns) read the 5th percentile, their near edge.
  - Two causes:
    - between 4 and 5 m the fusion fades out the LiDAR, and the object-factor mono read 0.91 of LiDAR, with 16% more than 1 m off;
    - a pole's LiDAR pixels are a minority of its mask, and parallax shifts the mask 2–3 columns.
  - Movers are excluded: it reordered track roles and lost real events.
- **Mobile camera-height prior** (`heightRatioMobile` chest 0.79, from the LiDAR height 1.408 m over the walk / 1.78 m). It applies to mobile rigs without LiDAR and without a typed height; LiDAR runs use their measured height and GoPro keeps 0.72. The no-LiDAR `planeTrack.gain` moves from 1.069 to 0.96 (the height change predicts 0.974): the old gain was absorbing the wrong height.
- **Recording spec v2** (`common/docs/iphone-recording.md` §9, new `common/docs/android-recording.md` with an Android Studio prompt and a 30 s device test):
  - header `platform: ios | android`, Camera2 intrinsics / distortion, `SENSOR_TIMESTAMP` source plus `sync` lines, Android sensor lines, depth container `sensor: lidar | tof | arcore`;
  - v1 iPhone files stay valid;
  - `engine.egosignals.mobile` (dispatch) and `engine.egosignals.android` (axis map per `displayRotation`, reusing the iPhone map; `rotationVector` → heading, `gameRotationVector` never used as heading; the uncalibrated gyro's bias is applied only when present);
  - Lab source detection for Android folders.

**Measured** (`Chest-left-iphone-0014`, offline passes on `e7680c2e2761`; the review collision c1 is untouched):
- **Audit, beeps:** 203 (real 159 / wrong 7 / phantom 2) → **199 (160 / 2 / 2)**; LiDAR-backed real 127 → 131.
- **Audit, speech:** 117 (59 / 2 / 2) → **117 (60 / 1 / 2)**.
- **Recall:** two beeps for one pole at 721.0 / 721.5 s are gone. The first rested on a wrong 2.5 m (LiDAR 4.0 m), and the pole is still announced "in 5" at 727.5 s, so the user didn't reach it there. A third real beep (730.5 s) is still present but now audited as wrong.
- **Phantom cyclists at 168.7 / 323.2 s are real:** they overtake from the left edge with tracks of about 0.5 s, and LiDAR confirms an object there. The audit's 1 s confirmation is the limit. No change.
- **No-LiDAR bands, 0–5 m** (half 1 / half 2): 5.9% / 10.5% → 6.0% / 10.4%; 3–5 m bias −0.2% on the check half. Object factor kept at 0.75: no no-LiDAR predictor was found; the band score prefers 0.65, but the factor also feeds LiDAR runs.
- **LiDAR-on output** with and without the height prior is identical.
- **Android reader:** 35 synthetic tests; the iPhone path is bit-identical (`mobile.extract == iphone.extract`).

**Known / possible issues:**
1. **Still wrong:**
   - 534.4 s (no LiDAR return on the pole itself);
   - 619.3 s (a dark or glass wall with no return);
   - 698.2 s (mono wall depth 1.2 m too far, with no LiDAR fallback);
   - 238.5 s (a person at 5.5 m, beyond fusion).
2. **The 0.79 chest ratio comes from one recording and one mount.**
3. **No-LiDAR 1–2 m still reads 14–18% too far** (objects).
4. **Android is untested on a device:** axis signs, camera clock, the K transform, gyro bias, upright video, ToF / ARCore depth and `rotationVector` heading accuracy.
5. **An optional no-LiDAR-only object factor (0.65)** is open.

## v26.5.6 — the Lab ready for iPhone reviews, plus no-LiDAR objects (plan [`plans/v26.5.6.md`](plans/v26.5.6.md); 2026-12-06; 0 drift on GoPro; the iPhone engine output is unchanged)
**Built** (W1 Lab UI, W2 no-LiDAR objects, Sonnet, in parallel):
- **Audit in the Lab:** `GET /api/runs/<id>/collisions/<cid>/audit`. It is read-only (the collision directory is never written, as a test checks). The cache is `runs/<id>/audit/<cid>.json`, keyed on the hazards / events / LiDAR / VERSION signature, and is removed with its collision. The labelling moved to `lab.stages.audit`, and `tools/speech_audit.py` re-exports it.
  - The review panel has a "Label events" button that puts a badge on every event: real / wrong / phantom / beside / unknown / surface, or "no LiDAR".
  - The tooltip gives the reason: said distance, LiDAR distance and error, track, lane.
  - A filter offers All / Suspect / one class, and a summary line gives the counts.
  - On the 15-minute review run the endpoint takes 2.5 s.
- **HUD on phones:** ψw and its source, the FOE shifts, `groundVisibleFromM`, camera height and its source, and `depthScaleSource`; GoPro is unchanged.
- **Settings:** the heading select gains `device`, and a walking-frame select is added (auto / camera / foe / gps).
- **Recording line:** the platform, the depth sensor and LiDAR yes / no for every mobile source (`platform` and `depthSensor` added to the recording dict).
- **`depth.mobile.objectFactorNoLidar`:** an optional key, absent by default.
- **`tools/speech_audit.py`:** a repeated `--set` used to drop every group but the last. That is fixed and tested.

**Measured** (`Chest-left-iphone-0014`):
- **No-LiDAR object factor** (band score = the mean of 1–2, 2–3 and 3–5 m; half 1 / half 2):
  - 0.75: 0.0943 / 0.1259;
  - 0.70: 0.0887 / 0.1126;
  - **0.65: 0.0859 / 0.1070**, with the 1–2 m bias at +7.7% / +6.1% against +14.2% / +18.0%.
- **But the audit with LiDAR off rejects it:**
  - beeps 159 (real 101, wrong 23) at 0.75;
  - 186 (117, 32) at 0.70, with 13 real events lost;
  - 192 (102, 47) at 0.65, with 21 lost.
  - **The factor stays at 0.75.** The depth score alone is not a valid tuning target for speech.
- **Why objects read too far at 1–2 m without LiDAR:** binned by mono distance, the object LiDAR/mono ratio is flat at 0.65–0.83 from 1.25 to 8 m. The 1–2 m excess is regression to the mean, as at 0–1 m (v26.5.4); there is no clipping or class effect.
  - The ground under the base is 29–41% too far at 1–2 m, because the ground isn't visible below about 2.4 m.
  - Ground contact is better at 2–5 m (median 11–15% vs 14%) but wasn't shipped.

**Known / possible issues:**
1. **No-LiDAR objects read about 0.7 of their true distance at every range**, so they come out too near, while the 0.75 object factor shrinks them further. The audit prefers today's balance; review will tell.
2. **Untested levers:** ground contact for objects from 2 m out, a near-range per-class correction, and an object factor of 0.78–0.80.
3. **The audit's first request on a run computes it** (seconds); after that it is cached.
4. **Timeline badges:** only the review list carries them, not the timeline strip.


## v26.5.7 — the phone's ground geometry: the tilted, wobbly camera (plan [`plans/v26.5.7.md`](plans/v26.5.7.md); 2026-12-07; 0 drift on GoPro; first iPhone review fixture `iphone0014_review1`)
**Why.** The user's first iPhone review (`Chest-left-iphone-0014`, run `e7680c2e2761`, c1): "the map and the semantic detection overshoot the known space" (a sidewalk behind a building wall) and step counts +3 to +5 (14.67 s "crosswalk at 12 in 14", the user's truth 8; 68.0 s about +3). Cause (Opus, confirmed here): a rectilinear run takes the level-camera pinhole `H f / (y - horizon)`, and the phone's horizon came from the slow image estimate (clamped to [0.25, 0.75], at most 0.004 per frame) although the phone looks 3-22 deg down (median 7.4 deg) and wobbles 1.6 deg per frame.

**Built** (W1, Sonnet; all of it gated on the mobile rig, `s.mobile` = a host IMU on a pinhole lens; a GoPro run never reaches it):
- **The absolute gravity horizon** (`horizon.mobileSource` "absolute", default; `engine.surface.horizon.HorizonAbsolute`): the row is `(cy + fy tan(pitch + horizon.mobilePitchOffsetDeg)) / gh` of the K lens and the IMU pitch at the frame's own instant: no image level, no EMA, no max step, **no clamp**. It is negative when the phone looks more than ~21 deg down and > 1 when it looks up. `horizonSource` "absolute" in `hazards.json settings`; `horizonEstimated` is true on every frame.
  - **Readers audited for a horizon < 0:** `frame_geometry.below` (every row is ground), the lane (`half_px`, `lane_polygon`, whose far end is clipped to the image), `minRowsBelowHorizon` (`anchors`, `scale`, `distfuse`, `observer`: rows below the horizon, fine for < 0), the plane anchor (fixed `anchorHorizon`, unaffected), `velocity.closing_mps`, `HorizonSigma` / the ground fusion (off with `objectDistance` depth), `observer` surfaces / faces / bases, `fusion._clear_stale_objects`, the Lab overlay (the line is off the canvas; nothing clips at it). `estimate_horizon` and `HorizonGravity` are untouched (the GoPro path).
  - **Closing speed:** a track's contact rows were re-projected through the CURRENT horizon (right for a slow horizon). With a horizon that moves with the wobble each row is stored relative to its own frame's horizon (`contact_y_raw - horizon`), so the pitch cancels.
- **Wobble, first class** (`ego.imu`):
  - **Pitch / roll from the phone's own gravity vector** (`mobilePitchSource` "grav": CoreMotion `gravity`, `imu.gravity_angles_device`; "accl" = the 0.5 s low-passed accelerometer of v26.5.6), at the frame's instant by linear interpolation (the old code took the sample before). `ego.pitchRateDegS` (central difference over +-50 ms) is in every mobile ego block.
  - **IMU / video clock offset** `mobileTimeOffsetS` -0.025 s (the video frame at t shows what the IMU felt at t - 25 ms).
  - **Roll** `ego.mobileRollCorrect` true: the ground geometry (items, map surfaces, bases) undoes the camera roll; `ego.rollCorrect` (all rigs) stays false.
  - **Map wobble weight** (`worldmap.wobbleDegPerS`, `wobbleFreeDegPerS`; `Observer.wobble_confidence`): built, measured, **off** (0 = off).
- **The tilted pinhole ground geometry** (`horizon.mobileTilt` true; a rectilinear K run with depth distances): `frame_geometry(tilt=True)` builds the lens `Geometry` of the K lens for it, so `ground_dist` / `lateral_of` / `ground_point` / `ground_pixel` / `lateral_at` use the pitch the horizon implies; `FrameGeo.tilt`. It uses the LiDAR plane's camera height (`_camera_height_m`), **not times the gait scale k** (k was 0.5-0.7 here: it had been fitted to make the 1.3-5 x too far distances close at the walking speed). The lane is exact (`cos(phi)` times the level formula's half width: before, with `H k`, it was about 1.7 x too wide on the phone), `lane_polygon` follows. The world map reads `settings.groundGeometry` "tilt" (written by the collision pass; forwarded by `settings_from_hazards`): surfaces by `ground_pixel`, object bases' depth turned into the forward distance `z (cos phi - yn sin phi)`, wall faces at the ground contact of their base row (`faceGroundContact`, now on for the phone too), the frame's LiDAR camera height. Round trip `ground_pixel(ground_point(.))` < 0.01 px, also with the horizon above the image (tests).
- **Ground features on the ground** (`distance.mobileFeatureGround` true): a crosswalk / curb / pothole keeps its tilted ground distance; the mono depth (`depthM`) still reads far ground 10-20 % too far beyond the LiDAR's 5 m.
- **Tools:** `tools/ground_lidar_check.py` (new; the table below), `tools/offline_pass.py` (new; the collision + map pass in memory and a scratch directory: no id is allocated, `run.json` is not touched; `speech_audit.py --set` uses it now), `speech_audit.py --dir DIR` / `--lost a.json b.json` (the real events one audit does not repeat), `make_fixture.py --lidar`, `worldmap_metrics.ray_scan` returns the number of face rays.
- **Fixture `iphone0014_review1`** (saved BEFORE the version bump): the 12 annotations (8 correct, 4 incorrect), two cold-start windows 0-30 s and 55-85 s with depth, the recording's LiDAR per frame, the phone's sensors (gravity, attitude, K), the motion FOE; `tests/replay.py` rebuilds the K lens and the LiDAR provider. 7.4 MB.

**Measured** (`Chest-left-iphone-0014`, 0-907 s, run `e7680c2e2761`; before = the stored v26.5.6 c1, after = the shipped config; `ground_lidar_check`: the forward distance the geometry puts a surface-class pixel at, vs the LiDAR-scaled depth (the map's near fusion x `depthScale`) rotated by the frame's LiDAR plane pitch; 0.99 M pixels; median error, p90 of the magnitude in brackets):

| band | overall before | after | left third before / after | right third before / after | low wobble before / after | high wobble before / after |
|---|---|---|---|---|---|---|
| 1-2 m | +93% (142) | **+0% (18)** | +83 / +0 | +102 / +0 | +90 / -0 | +96 / +0 |
| 2-3 m | +33% (152) | **+1% (14)** | +33 / +1 | +32 / +1 | +34 / +0 | +32 / +1 |
| 3-5 m | +2% (75) | **+2% (14)** | -2 / +3 | +7 / +2 | +3 / +2 | +2 / +2 |
| 5-8 m | +4% (76) | **+2% (20)** | -2 / +7 | +8 / -3 | +4 / +2 | +2 / +2 |
| 8-12 m | +4% (99) | +2% (29) | -5 / +7 | +17 / -5 | +6 / +2 | +3 / +1 |
| 12-20 m | +6% (188) | -1% (44) | -8 / +4 | +30 / -4 | +9 / +0 | +4 / -2 |

- The whole run's medians were already near 0 at 3-20 m, because the bias comes in bursts (the image horizon lags the pitch): the p90 of the error falls from 75-190 % to 14-44 %, and the 1-3 m bands from +93 / +33 % to 0 / +1 %. **At the three review moments** (14.67, 68.2, 76 s, +-1 s, 9568 pixels) it is: 1-2 m +58 (p90 73) -> +1 (6), 2-3 m +40 (78) -> -0 (7), 3-5 m +57 (134) -> -2 (8), 5-8 m +136 (486) -> -11 (20), 8-12 m +317 (1965) -> -13 (27), 12-20 m +544 -> -13 (42). The -11 to -13 % beyond the LiDAR's 5 m is the mono depth reading far ground too far, not the geometry (the next bullet).
- **Gate "within +-10 % median at 2-8 m on both wobble halves": met** (+1 % low half, +2 % high half; before +7 / +7 over the run, +64 / +44 % at the review moments). **Gate "high-wobble half not worse than 1.5 x the low half": met** (p90 19 / 14 / 14 / 20 % at 1-2 / 2-3 / 3-5 / 5-8 m high vs 16 / 14 / 15 / 20 low).
- **Lateral |error|** (median m at 2-3 / 3-5 / 5-8 m): left 0.24 / 0.19 / 0.38 -> 0.06 / 0.11 / 0.24, centre 0.05 / 0.04 / 0.07 -> 0.04 / 0.06 / 0.06, right 0.27 / 0.14 / 0.30 -> 0.06 / 0.08 / 0.18.
- **Pitch against the LiDAR ground plane** (IMU - LiDAR, 4985 frames): accelerometer (v26.5.6) median -0.16 deg, p95 4.34; gravity vector median +0.30 deg, p95 3.29; with the clock offset median +0.25 deg, p95 2.88. **Mount offset:** the median is < 0.5 deg: `horizon.mobilePitchOffsetDeg` stays 0.
- **Clock offset:** cross-correlating the gravity pitch with the LiDAR plane pitch, the MAD of the difference over the lag (s): -0.30 1.92 deg, -0.15 1.45, -0.10 1.11, -0.05 0.82, **-0.025 0.79**, 0 0.93, +0.05 1.36, +0.15 1.84. The minimum is at -0.025 s (same for the low- and high-wobble halves: 0.79 / 0.78), 25 ms = 2.5 IMU samples, under one video frame (33 ms): applied (`mobileTimeOffsetS` -0.025). The accelerometer pitch (0.5 s low-pass) has its minimum at +0.05 s with MAD 1.35.
- **Roll A/B** (the same run, roll off -> on; forward error by third, 1-5 m): left -3 / -3 / -3 % -> +0 / +1 / +3, right +7 / +8 / +7 -> +0 / +1 / +2; p90 23 / 19 / 17 % -> 18 / 14 / 14 %. **Kept on for the phone** (`ego.mobileRollCorrect`). At 5-12 m the thirds are +7 / -3 % (the mono truth carries the picture's own tilt there), and the roll swings 7 deg within 0.3 s, which moves far ground near the horizon (a crosswalk 8 m away: 7.5 m without, 8.1 m with it at 14.67 s, 9.2 m at 14.17 s).
- **Map wobble weight** (surfaces of a frame x `1 / (1 + (max(0, rate - free) / s)^2)`, pooled through-rays share / map self-agreement, tilt map of the shipped config): off 0.59 / 0.860; s 4, free 6 deg/s 0.51 / 0.66; s 8, free 6 0.54 / 0.72; s 4, free 10 0.54 / 0.72; s 6, free 5 0.53 / 0.68. The through share falls a little, but the map's agreement with its own frames falls from 0.86 to 0.66-0.73 (the weights shrink the vote mass the alignment and the confidence work on): **not kept** (`worldmap.wobbleDegPerS` 0). The cheap per-frame weight does not help; a fix would normalise the vote mass.
- **World map: surfaces behind wall faces** (share of the rays from the user that meet a wall-face cell and then continue to surface cells within 3 m; 2 deg rays; the run's snapshots every 30th frame; at 14.67 / 25 / 68 / 76 s the counts are through / face rays):

| | before | after | GoPro Chest-0004 0-240 s (`chest0004_review11`, same code) |
|---|---|---|---|
| 14.67 s | 105 / 162 | 65 / 155 | |
| 25 s | 195 / 201 | 57 / 190 | |
| 68 s | 34 / 34 | 97 / 109 | |
| 76 s | 24 / 25 | 155 / 165 | |
| pooled over the run | 4750 / 6641 = **0.715** | 4572 / 7730 = **0.59** | 890 / 2414 = **0.37** |
| map self-agreement | 0.8577 | 0.8604 | |

  **The gate "near zero, below the GoPro figure" is NOT met.** At 14.67 and 25 s it improves (65 vs 105, 57 vs 195), at 68 and 76 s the faces are seen more often now (109 vs 34 and 165 vs 25 face rays) and the surface cells beyond them stay (the crosswalk and the road beyond the wall at 76 s, see Known issues). `faceGroundContact` off changes the share by 0.003 (0.628 vs 0.631): it is not the cause.
- **Speech audit** (`tools/speech_audit.py`, LiDAR labels; before = c1, after = the shipped config; the offline pass of 6 min):

| | before | after |
|---|---|---|
| speech total / real / wrong / phantom / beside / unknown / surface | 117 / 60 / 1 / 2 / 3 / 12 / 39 | 138 / 73 / 2 / 3 / 10 / 9 / 41 |
| beeps total / real / wrong / phantom / beside / unknown / surface | 199 / 160 / 2 / 2 / 1 / 4 / 30 | 211 / 170 / 4 / 3 / 1 / 3 / 30 |

  **The gate "no real event lost" is NOT met as stated, and cannot be measured that way on this run:** 26 of the 60 real phrases and 32 of the 160 real beeps of c1 have no event about the same thing within 1 s in the new run (new wrong / phantom / beside: 7 phrases, 4 beeps), but the pass is chaotic: **switching every phone change off except the pitch sampling (the sample before the frame -> linear interpolation: at most 0.9 deg) already loses 14 phrases and 36 beeps** (and adds 1 and 1). With every switch off and the old sampling the new code reproduces c1 exactly (316 / 316 events and every frame's horizon, pitch and scale identical). The real count does not fall: phrases 60 -> 73, beeps 160 -> 170. What changes on purpose: the danger lane is now really +-0.6 m (it was about +-1.0 m on the phone, because `H k` shrank the camera height of the lane formula), so walls and poles 1-1.7 m to the side that beeped as "in the lane" at 1-2 steps no longer do (the audit's own lane tolerance is +0.7 m: it still calls most of them "real"); the beeps lost are mostly those: `building at 12:45 . 2 steps` and similar at 520-900 s. Per variant (all switches off except the named one; speech real / wrong / phantom / beside, beeps real / wrong / phantom): tilt off, absolute horizon only 84 / 1 / 2 / 7, 159 / 3 / 4; + tilt 85 / 2 / 2 / 7, 152 / 7 / 0; + tilt + roll 74 / 2 / 2 / 10, 170 / 4 / 3; + tilt + feature ground 86 / 2 / 2 / 7, 152 / 7 / 0; shipped (tilt + roll + feature ground) 73 / 2 / 3 / 10, 170 / 4 / 3.
- **Review fixture, the user's annotations** (full-run offline pass, then the fixture replay; both cold windows differ by a phrase or two from the full run):
  - 3.83 s pole beep, 9.17 s building beep, 10.17 s building beep, 28.67 s obstacle beep (all "correct" in the review) are all still there (clock / steps move by one quarter-hour or step); the 70.67 s crosswalk-in tone is identical, the 79.67 s crosswalk-out tone moves to 79.97 s.
  - **14.67 s crosswalk:** v26.5.6 "at 11:45 in 11", stepsNow 14. Now the phrase is spoken at 14.17 s, "at 11:45 in 11", stepsNow 14; at 14.67 s the crosswalk's near edge is 8.1 m (12 steps of 0.67 m) instead of 9.1 m (13.6); without the roll correction 7.45 m (11 steps). **The user's 8 steps (8 +-1) is NOT reached.**
  - **68.0 s crosswalk:** v26.5.6 "at 11:45 and 12:15 in 6", stepsNow 8. Now the nearest crosswalk reads 5.26 m (7.8 steps) vs 5.14 m (7.7): about 0 steps nearer. **The expected "3 steps nearer" is NOT reached.** The phrase now comes at 65.17 s ("at 12:15 in 11").
  - **69.0 s pole at 3 steps:** the phrase moved to 67.5 s ("pole at 12 in 5"); still no beep (not in this version's scope).
  - 76.67 s "crosswalk blocked at 12, continues 1" -> 78.0 s "crosswalk blocked at 12" (not in scope).
- **Both reviewed numbers fit a counted step of 0.9 m.** The geometry puts the 14.67 s crosswalk at 7.2-8.1 m (8.1 / 0.9 = 9.0) and the 68.0 s one at 4.5-5.3 m (5.3 / 0.9 = 5.9); the run's step length is 0.67 m (GPS, 818 s of fixes; p10 0.44, p90 0.80; cadence 1.79 Hz, 1.2 m/s). The video (frames 14.67-22.5 s) shows the user passing the crosswalk's near edge 5-6 s later at 1.2 m/s, i.e. 6-7 m or 9-10 steps of 0.67 m. So the remaining gap to "8" and "5" is probably what a counted step is (0.9 m) rather than a distance error; to be asked.
- **Tests:** unit suite **2527 passed, 7 skipped, 3 xfailed** (2484 before; new `tests/test_collision_v26507.py`, 18 tests: the absolute horizon incl. above the image, the pinhole `ground_pixel` round trip < 0.01 px at five horizons, the closed form, the gating, the lane, `Observer.ground_xy`, the wobble weight, the fixture); `tools/check.sh` (ruff, mypy --strict, eslint, `node --test`) green; E2E is Opus's. GoPro: `tests/test_collision_regression.py`, every fixture and the quick and full equivalence corpus (200 cases) all 0 drift; only the Lab API snapshot changed (`labapi.json.xz` re-captured: the new config keys, the three new open issues); the phone fixture is not an equivalence case (`tools/equivalence.py` skips fixtures with `sensorsExtras`: they need `tests/replay.py`). With every phone switch off (and the old pitch sampling) the iPhone run reproduces c1 exactly, 316 / 316 events.

**Known / possible issues:**
0. **Step counts decided (user, 2026-12-07):** "my count is an estimate, so lets keep yours". The measured step length (GPS, 0.67 m) stays and O46 is closed; the reviewed step numbers (8, 5) are not a target. The distances are the target, and they match the LiDAR.
1. **The review's targets are missed** (14.67 s 8 +-1 steps: now 11-14; 68.0 s 3 steps nearer: now about 0; surfaces behind walls near zero: 0.59 against 0.37 on the GoPro; no real event lost: not decidable on this chaotic pass). The distances are right against the LiDAR to 2 % at 1-5 m; what is left is probably the step length (0.9 m counted vs 0.67 m measured) and, for the walls, the map's memory (below). Opus decides on the user's answer.
2. **Surfaces behind wall faces (0.59):** the faces now meet the ground, so the remaining through-rays are cells the map kept from other frames or poses (the persistent map, `surfaceHiddenFactor` 0.3 cuts only 70 % of what a face hides), roads seen past the end of a wall, and at 76 s the crosswalk / road cells beyond the wall ("the wall's distance is missing", next version). The wobble weight lowers it to 0.51 but breaks the map's self-agreement.
3. **Roll correction moves far ground near the horizon** (the 8 m crosswalk +-0.7 m with the roll's 7 deg swings); it is right at 1-5 m against the LiDAR (+-3 % each side) and unproven beyond it.
4. **Far ground by geometry vs the mono depth:** features use the geometry (-11 to -13 % against the LiDAR-scaled mono at 5-20 m, where the mono depth reads far ground too far on this run); poles, people, cars and walls keep the depth.
5. **The danger lane is narrower** (+-0.6 m really): walls 1-1.7 m beside the path no longer beep as "ahead"; if the user wants the old reach, `roles` / `geometry.laneHalfWidthM` is the lever, not the camera height.
6. **A speech pass is chaotic at the near range:** a 5 ms change of the pitch sampling alone reshuffles 14 phrases and 36 beeps of 316 events (hysteresis, the gait scale k, the keyframe memory); compare passes by counts and by the audit, not by event identity. The gait scale k (0.5-1.0 on the phone) still scales the row-based closing speeds.
7. **Not in this version** (user's review, next): the 69 s pole beep at 3 steps, 76.7 s "continues 1" and the wall's distance, "notify earlier" at 68 s.

## v26.5.8 — review 2 on the phone: blockage phrases, silence for what can't hit you, pole beeps, map behind walls, phone input (plan [`plans/v26.5.8.md`](plans/v26.5.8.md); 2026-12-07; fixture `iphone0014_review2`; GoPro changes = the blockage wording only)
Full worker write-ups: [W1](plans/v26.5.8-W1-results.md) (map), [W2](plans/v26.5.8-W2-results.md) (speech), [W3](plans/v26.5.8-W3-results.md) (detection). Workers W1-W3 Sonnet in parallel, no commits; Opus merged, gated and committed.

**Input.** Review 2 of `Chest-left-iphone-0014` (Lab v26.5.7, run `e7680c2e2761` c1): 29 annotations (22 ✓, 2 ✗, 4 remove; the plan said five removes, the fixture has four) and a note on detection; saved as `iphone0014_review2` (windows 0-32 s and 55-110 s, LiDAR, sensors) before the bump. Step counts: the user's counts are estimates, the measured 0.67 m step stays (O46 closed, v26.5.7 docs).

**Built**
- **Blockage phrase** (W2, `worldmap/blocked.py`, `SpeechPolicy.blocked_text`, `blocked.templates` / `blockerLabels` / `walkwayBlockers`): the phrase names the blocker and its distance (steps at speaking time, not predicted) and the free direction: "wall blocking at 12 in 8, continues 11:15"; an obstacle standing on the walkway: "sidewalk blocked at 11:45 in 7, continues 12:45". The walkway is named only when the blockage stands on it (a crosswalk that ends before the wall is not "blocked"). **All rigs** (the user asked for the distance; GoPro too). Phone only (`blocked.mobile`): the free ray needs the near edge + `passDepthM` 1.5 m (was the far edge + 0.5 m; the phone's evidence is 4.5-6.5 m deep and the map's walkable run beyond 5 m is patchy, which is why the free direction vanished at 26.0 s) and waits up to `freeWaitS` 1 s for a free direction.
- **Phone-only speech rules** (`"mobile"` gated): `speech.blockedDup` (an item within `sameSpotM` of a said blockage is not said again while it holds), `speech.silent` (a mover receding / not closing, no collision, outside lane + 0.7 m; a static obstacle-class context item beyond 1.5 m lateral), `speech.away.startMinMps` 0.5 ("started moving away" needs a trusted world-track speed), `roles.thinPole` (a tall thin static item ignores `along_path` and uses `minAreaM2` 0.03: the pole's area was 0.06-0.09 m² against the 0.08 blip limit and `along_path` flickered, so the role never held 2 frames), `speech.thinDefer` (no thin notice one frame before the same pole's danger phrase). Forced on for GoPro they would change 7 implicit ✓ of `chest0004_review11`, so they stay phone-only.
- **Map behind walls** (W1, O47; `worldmap/observer.py` `hiddenBandM`, `map.py`): a phone reads the `worldmap.json` `tilt` block: occluders building + barrier wall, `surfaceHiddenFactor` 0, `hiddenThicknessM` 0, `hiddenBandM` 20 m: behind a face the frame sees, its own ground labels yield and the stored surface votes are cut; bearings the face does not span keep their ground (a road past a wall's end stays). `tools/worldmap_through.py` classifies the through-rays.
- **Phone input** (W3): a recording with telemetry is downscaled with `INTER_AREA` (`lab/store/constants.MOBILE_RESAMPLE`, `inputSpec.resample`); GoPro keeps bilinear (bit-identical, `tests/test_mobile_resample.py`). Needs a new analysis run (~+0.5 min on 0014). Tools: `lidar_flat.py`, `domain_gap.py`, `spot_candidates.py`, `input_ab.py`.

**Measured** (0014)
- Review 2 gate (fixture replay): the four removes silent (21.5, 79.17, 91.84 + its 93.34 s repeat, 107.0 s); 26.0 s -> "sidewalk blocked at 11:45 in 7, continues 12:45"; 78.0 s -> "wall blocking at 12 in 8"; the pole said at 66.84 s and **beeping at 69.17 s** (review 1's 69 s too). Every matched ✓ of reviews 1-2 kept (26, 0 lost); step drift: pole 5 -> 6, 27.67 s building 5 -> 4.
- `speech_audit` (offline pass): speech 152 -> 143 (real 87 -> 78; 6 of the 14 lost real phrases are the intended silences, the poles are now beeps or said at another time, the rest chaotic, O48; 0 new bad); beeps 221 -> 231 (real 177 -> 188, wrong 9 -> 8).
- Map: through-ray share 0.59 -> **0.435** (gate 0.37 missed); 76 s 0.94 -> 0.26, 68 s 0.89 -> 0.39; self-agreement 0.860 -> 0.851; `ground_lidar_check` unchanged. Of the old through-rays 82 % were stored votes the frame did not hide ("barrier wall" was no occluder), 16 % ground seen past the face, 2 % what the 0.3 factor left.
- Detection: LiDAR-flat ground with a ground class 92.9 % over the run (void 4.1 %): the gap is a few stretches, not general. The user's spot is almost certainly 60-66 s (a rubberised plaza labelled void ground). Input A/B, coverage / void on sample A (0-110 s) and B (330-480 s): bilinear .912/.048, .927/.065; **INTER_AREA .935/.030, .951/.041** (flicker -6 % / -2 %, curb unchanged); GoPro px/deg fails B (.876/.112); 1920x1088 .952/.018, .975/.017 (2x model time, curb +40 % fragments). Plaza void 0.54 -> 0.33 (1920: 0.12). The decode (full-range bt709) is already right.
- Speech timing (O19): 24 utterances of the user's session (rate 1.25): browser start latency 0.024 s; 0.2 s / 2.8 w/s is 0.32 s fast (RMSE 0.58), best 0.05 / 2.1 (RMSE 0.45). Not applied (little spread of word counts; `maxAdvanceM` caps the effect).
- GoPro: equivalence corpus (200 cases) differs only in the blockage phrases (123 event texts: " in N", wall / fence / crosswalk labels; same times) and the new config keys / issues in the Lab API snapshot; re-captured. Unit suite 2587 passed before the re-capture (4 failures: the corpus, and two frozen key lists that lacked W1's new key, fixed). After: unit 2591 passed; `check.sh` OK on the version's 31 files (the default file set, everything changed since v26.2, stops at old pyflakes leftovers in untouched tests); E2E 109/113 in the full run, the 4 failures (`test_classes_settings_persist_across_reload`, `test_body_settings_controls_persist_and_hint`, both `test_v2656_audit` badge tests) pass on a re-run alone: timing flakes under load, watch them. Lab run `e7680c2e2761` re-analysed with `resample: area`; c1: speech 125, beeps 241; at the reviewed moments: 21.5 / 91.8 / 107 s silent, 26.0 s "sidewalk blocked at 11:45 in 7, continues 1", 78.67 s "wall blocking at 12 in 9" (no obstacle phrase before it), pole said 66.84 s and beeping 69.17 s.

**Known / possible issues**
1. O47 left at 0.435: ~0.10 ground seen past a wall's end (kept), ~0.33 map memory from earlier poses outside the view; removing it needs map-side occlusion by persisted faces, an inference the facts-only rule forbids: user decision.
2. O49: an obstacle phrase can come before the wall blockage it belongs to (78.0 s replay).
3. The free direction flips side between frames on a patchy map (12:45 / 11:15 within a second).
4. `speech.silent.movers` also silences a far-off mover outside the lane that is not closing (not only receding).
5. O50: the plaza is still 0.33 void; fine-tuning on phone frames is the real fix. "Red area read as sidewalk" is not measured by LiDAR coverage: check on the new run.
6. Wording questions for the user: one word "wall" for every solid blocker (today fence / guard rail / divider / barrier say their own); the blockage clock from the evidence centre ("12" where the user wrote "12:15"); predicted vs current steps for the blockage distance.

## v26.5.8 follow-up — notes wiped on a version bump, the only collision run can be deleted (no version bump; plan [`plans/v26.5.8-followup-notes-delete.md`](plans/v26.5.8-followup-notes-delete.md), results [`…-results.md`](plans/v26.5.8-followup-notes-delete-results.md))
- **User (2026-12-08):** "on this hkl, without bumping, 2 bugs: 1. notes are not deleted after version bump 2. i'm unable to delete collision".
- **Causes:** the version wipe covered only `runs/` and `reviews/` (CONTRACTS listed the notes as kept); the only collision run of a run was protected (409, Delete disabled with the reason in a tooltip only), and every run has just `c1`.
- **Built (W1 Sonnet):** the wipe removes `notes.json` / `notes.prev.json` (`notesRemoved` in the result and the log line); any finished collision run can be deleted, reviews still block it with a toast; a run with zero collisions answers 404 / `{"exists": false}` and the player fetches nothing (`hazards.js` no longer retries without a collision); a re-run after it takes the next id. Process: the notes are copied into the next plan's Input before a bump.
- **Tests:** full unit suite; `check.sh` on the changed files 0 / 0; E2E on staging `-k collision_runs` 9 passed (new: delete the only collision run from the UI, the run stays playable, Re-run gives `c2`). Also registered `tools/model_ab.py` in `tests/test_tools_imports.py` (missing since it was added).

## v26.5.8 follow-up (no bump): danger lane keeps its 4 m angle (plan [`plans/v26.5.8-followup-danger-cone.md`](plans/v26.5.8-followup-danger-cone.md), results [`…-results.md`](plans/v26.5.8-followup-danger-cone-results.md))
- **User (2026-12-09):** "increase danger area to 11:30-12:30", refined to "only adjustment needed, without version bump, from 4 m same danger angle 11:45-12:15".
- **Rule:** danger-lane half width at distance `d` = `laneHalfWidthM * max(1, d / dangerConeFromM)`, `geometry.dangerConeFromM` 4.0 (null / 0 = the old fixed lane). +-0.6 m up to 4 m, then +-8.5 deg (1.0 m at 6.7 m).
- **Scope:** image lane mask, static map corridor of the face/edge judgment, drawn lane polygon. Unchanged: `beepLateralM`, `movingLaneHalfWidthM`, world tracks, `blocked_ahead`, movers, hold. One helper: `core.groundgeom.danger_half_m`.
- **No bump:** `RnD/VERSION` and the config `version` fields untouched; old-version goldens are pinned to the fixed lane in `tests/conftest.py`; the equivalence corpus was re-captured.
- **Known / possible issues:** (1) on iphone0014 the user-confirmed `crosswalk at 12 in 12` at 86.0 s is now said 1.7 s earlier (84.34 s, the wider far lane sees it sooner; Opus review: not lost, `test_collision_v26508` runs on the cone with a 2 s early window for it). Opus review fix: `lane_cover` is a share of the FIXED lane width (cover × half(d) / laneHalfWidthM), so `featureMinLaneCover` keeps its metres meaning and features are not diluted by the cone; (2) the user-marked "out of collision range" cases are only partly cleared: the 28.7 building phrase, the 81.7 beep and vegetation phrase and the 88.8 crosswalk phrase are gone, but the 28.7 / 88.8 beeps and `obstacle at 1:30 in 3` at 52.7 remain (they are not caused by the lane width); 135.2 / 180.2 are movers, out of scope; (3) the lane mask is exact for a level camera; on the tilted pinhole the distance of a row is approximated by the level formula (small error past 4 m); (4) the full effect on the speech / beep counts (speech 125 -> 140, beeps 241 -> 222) has not been reviewed by the user.

## v26.5.8 follow-up (no bump): delete a reviewed collision run with its reviews

**What.** The user tried to delete the obsolete c1 of run `e7680c2e2761` (after c3 "danger cone 4 m") and it stayed: the API refuses a collision run that reviews reference (409, 45 reviews) and the UI only showed a short toast. Now the refusal opens a second confirm naming the count ("c1 has 45 reviews ... delete them together with c1?"); yes calls `DELETE .../collisions/{cid}?withReviews=true`, which deletes those reviews (`reviews.delete_for_collision`) and then the run. Without the flag the 409 stays (nothing is lost by a single click).
**Before:** review 3 (45 annotations on c1, unaddressed) saved as fixture `tests/fixtures/iphone0014_review3.{json,npz}` (windows 0-32, 50-92, 132-140, 177-188, 226-235; LiDAR), so v26.5.9 keeps its ground truth after the delete.
**Tests:** `test_collision_runs.py::test_delete_with_reviews_when_asked`; `tools/check.sh` on the changed files OK.
- **Known / possible issues:** deleting a reviewed run is irreversible in the Lab (the export no longer carries those reviews); the fixture is the record.

## v26.5.9 — reviews 3 + 4 on the phone: far distances, merged people, mover direction, speech composition (plan [`plans/v26.5.9.md`](plans/v26.5.9.md); results W1 / W2 / W3 [`…-W1-results.md`](plans/v26.5.9-W1-results.md), [`…-W2-results.md`](plans/v26.5.9-W2-results.md), [`…-W3-results.md`](plans/v26.5.9-W3-results.md); 2026-12-10; fixtures `iphone0014_review3`, `iphone0014_review4`; GoPro: only the crosswalk fixed lane)

**Why.** Review 3 (c1, 45 annotations) and review 4 (c3 after the danger cone, 26 annotations to 136 s), plus the user's check at 142.0 s: a jogger merged with two far walkers into one box said at 12.6 m (truth ~8.7-9 m). The user asked for a new version with an in-depth plan instead of another no-bump fix.

**What** (rules in CONTRACTS §7.3k; everything phone-only except the crosswalk lane):
- W1: ground-contact cross-check beyond 5 m (DA2 × LiDAR anchor reads ~1.37× long past the anchor's reach; median of 6085 replaced item-frames) and a raw-depth split of people / riders. 142.0 s: jogger alone, 12.64 → 8.47 m; walker 13.0 → 9.31 m.
- W2: mover trust (robust slope + loom + jump), track re-link, one notification per object. 135.17 / 136.34 / 184.34 / 180.18 silent, 230.01 no "approaching".
- W3: crosswalks on the fixed lane (84.34 silent), blockage taken over at 24.83 ("sidewalk blocked at 12:15 in 9"), same-wall dedupe (52.67 silent), no mid-sentence cut / merge (the pole after the crosswalk phrase), side-building beep (33.67).

**Gate (Opus).** Review 4 fixture: 17 / 17 ✓ kept; review 3: 20 kept, 2 lost (below). Unit suite 2670 passed; equivalence corpus re-captured; GoPro: crosswalk-lane differences only (no ✓ lost, W3 results), every other rule gated `mobile`. Full-run audits per worker in the results files.

**Known / possible issues**
1. Review 3 ✓ 26.0 "sidewalk blocked …, continues 1" is now said at 24.83 without "continues": the map has no free ray yet at first sight (O52). "Continues 1" is right from 25.67 s.
2. Review 3 ✓ 136.34 / 170.18 "cyclist moved away" are dropped (`away.neverWarned`, review 4 removes the same case; false brings 136.3 back).
3. 88.84 "vehicle at 12:30" beep is STILL there on the Lab run (e7e456d28792 c2; W1 measured it silent on its full-run pass): a new track inheriting a closing then coasting on merged far cars (O55). Also new on the Lab run: 137.2 "cyclist at 11:45 in 7", probably the same passing cyclist (O54).
4. 180.5 "person at 1:30 in 2" + beep remain for the review-3 person (the user accepts a beep; the phrase is an open question).
5. Ground cross-check: 9 real phrases / 6 real beeps lost in the full-run A/B through track cascades, not attributable; truth beyond 9 m is thin (one track + the user's 142 s) (O51).
6. `noCut` delays (≤ 1.5 s) or merges phrases in dense stretches; new beeps 70.3-71.2 s for the crosswalk cyclist / walker (re-link history), unreviewed (O53).
7. E2E on CPU (steam-headless up): 112 passed, 2 failed then fixed and re-passed: the reviewed-delete test now expects the second confirm (21109cf behaviour), and the world-map marker test skips the first second (its pick moved to t 0.0, where a seek draws no frame).
8. After the bump `tools/auto_analyse.sh` (cron, every 10 min) re-analysed all four recordings on the GPU at 00:50 although steam-headless was up, and 0014's camera side came back as `center` (was `left`): its collision was re-run as c2 with `left` and c1 deleted. Lab: 0014 `e7e456d28792` c2, 0018 / 0019 / 0021 c1.
9. Lab run 0014 c2 against reviews 3 + 4: 24.8 blockage ✓, 33.0 soft building beep, 52.7 / 84.3 / 135.2 / 184.3 / 230.0 silent, the pole at 67.6 after the crosswalk phrase (65.7; not merged), 142.0 no phrase.

## v26.5.10 — the user's answers A-L (plan [`plans/v26.5.10.md`](plans/v26.5.10.md); results [`…-W1-results.md`](plans/v26.5.10-W1-results.md); 2026-12-10)

**Answers (user, 2026-12-10).** A: map memory behind walls looks cleaner, O47 closed. B: keep the specific blocker names (fence / guard rail / divider / barrier / obstacle blocking). C: blockage clock from the centre is OK. D: "when I type a hard value distance it might be wrong due to typo, my perception or similar… re-check your math and go with what you calculate". E: no retraining on iPhone frames yet. F: wait for the free direction. G: drop "moved away only after a warning" ("I will review and if needed it will pop up again"). H: dropped (comes back in a review if needed). I: one merged phrase. J: the no-cut wait is OK. K: thin items beside the path stay silent (O25 closed). L: GoPro-era O31 / O33 / O34 / O36 closed.

**What** (phone only, `blocked.mobile`, `speech.noCut`):
- D: the blockage number = the near edge of its evidence, advanced to the moment the number is spoken with the same predictive arithmetic as every other phrase (0014 78.7 s wall: "in 8" → "in 5"; LiDAR at that moment ~4 steps; the shared 1.5 m advance cap costs about one step).
- F: a blockage whose phrase takes its blocker is said 1.0 s after first sight with that moment's free direction (0014: one phrase at 25.83 "sidewalk blocked at 12 in 4, continues 1:15"; the first free ray at 25.5 s was the lone wrong-side one).
- G: `speech.away.neverWarned` false.
- I: a danger due while a feature phrase is spoken joins that phrase (0014 65.67 "crosswalk at 11:45 and 12:30 in 10, pole at 12 in 6"). **Device port:** the pole's words come after the moment it was due, so the app must append to the utterance being spoken (the Lab writes the merged text at the feature's time).

**Gate.** Review 4: 17 / 17 ✓; review 3: 26.0 back; GoPro fixtures 0 changed events; `speech_audit` 0014: no new wrong / phantom / beside, 4 speech "lost" = merged.

**Known / possible issues**
1. G has no audible effect on 0014: the v26.5.9 trust / re-link rules silence the passing cyclist before the away gate (136.34 / 170.18 stay silent) — left for the next review as the user asked.
2. The 28.5 s "building at 1 in 4" ✓ (reviews 2 / 3) is lost: F's 1 s wait shifts the 2.5 s global gap onto a danger beep.
3. F says "continues 1:15" where the user said 1 (one quarter).
4. Walls first seen at 1-2 m now say "in 1 step" in places (predicted advance).
5. Review 2's 67.5 pole phrase is now inside the crosswalk phrase (the user's answer I).

## v26.5.11 — review 5: approaching movers from 20 steps, receding silence, warned cuts; Refined checkbox moved (plan [`plans/v26.5.11.md`](plans/v26.5.11.md); results [`…-W1-results.md`](plans/v26.5.11-W1-results.md); 2026-12-17)

**Input.** Review 5 on 0014 (Lab v26.5.10, run e7e456d28792 c1; 44 annotations to 239.5 s: 41 ✓ incl. auto, 2 ✗, 1 remove; fixture `iphone0014_review5`, windows 0-32 / 50-97 / 130-146 / 225-241 s) + the Notes of 2026-12-17 (items 1-4). Items 3 (calibration) and 4 (surfaces from traffic) are v26.5.12 / v26.5.13.

**Answers (user, 2026-12-17).** 20 steps for approaching movers only (standing / crossing far / receding keep 10); silence any mover moving away, wherever it came from; gender Male / Female / Not set (v26.5.12); traffic-inferred surfaces override unsure segmentation only (v26.5.13). GPU work runs alongside gaming ("How we work").

**Analysis.** 137.2 cyclist: receding from first sight at 3 m, spoken through the people branch ("whatever their direction"). 239 person: the same person seen from ~234.5 s at ~18 m through image tracks that churn every 0.5-1 s in a crowd, contact-row distance jumping ±4 m, closing unmeasured until 238.35 s; first phrase 238.51 "in 6", beeps 4→2, then "cutting in front" with no check of the earlier warning.

**What** (phone only: `motion.robust`, `tracking.relink`, `speech.away.warnedGate` "mobile"):
- Robust approach (`motion/approach.py` `RobustMover`): Theil-Sen closing over 1.5 s of a track's samples (fragments inherit them; jumps are outliers, not resets), looming cross-check, 3 keyframes. `person` re-links (`aliveM` 0.6 m).
- Approaching persons are a danger up to `roles.approachDangerSteps` 20 when the predicted lateral at the meeting is within `roles.approachLateralM` 1.8 m (2.75 brought back review 3's 180.18 ✗); the step test and the spoken number use the fitted distance (`robust_m`), predicted to the moment it is spoken. 239 person: one phrase at 235.68 "person at 12:30 in 16" (was 238.51 "in 6").
- Receding (person / rider, closing ≤ −max(0.3, σ) for 0.8 s): no phrase, no beeps; re-armed when the closing turns positive (turned back / stopped in the path). 137.2 silent; O54 closed.
- `motion.cut.warnedS` 6: no "cutting in front" for an object (incl. re-linked fragments) warned within 6 s. 239.51 gone.
- Lab: the "Refined" checkbox sits in its own bar below the world-map info / status lines, out of text selection (Notes item 1).
- `tools/check.sh` diffs against the upstream branch (the v26.2 base is gone and main is a squash).

**Gate.** Equivalence corpus: 0 drift in 199 pipeline cases (GoPro unchanged), re-captured for the new keys. Review 5: 30 / 31 replayable ✓ (238.51 replaced by the earlier phrase); review 4 17 / 17; reviews 1-3 unchanged. `speech_audit` 0014: speech 113 → 124 (real 63 → 70, beside 2 → 7, wrong 2 → 2 with one new), beeps 259 → 261; mover phrases in 222-239 s: 1 → 1.

**Known / possible issues**
1. 142 s: the person the user pointed at (2853, 13.9 m) is never measured approaching (distance 14 ↔ 27 m); 142.01 "person approaching at 12:15 in 10" is for the persons just behind him (O59).
2. Early approach phrases the audit calls "beside" (5) and one wrong (161.2) (O56).
3. A false "recede" on a noisy far person silences it while it lasts (140.01 s, O57).
4. The 144.0 soft obstacle beep (review 5 ✓) is lost inside the 142.01 phrase (O58).

**Process lesson (bump).** The VERSION wipe does not reload the engine (imported once at Lab start, see the v26.4.8 "Lab gotcha"): the cron re-analysis right after this bump produced c1 with the v26.5.10 pipeline. Fixed by a Lab restart, collision re-runs (c2, label "v26.5.11") and deleting the stale c1. From now on the gate restarts `rnd-lab-1` right after the bump, before the cron re-analyses.

## v26.5.12 — simple calibration: height, gender, step size (plan [`plans/v26.5.12.md`](plans/v26.5.12.md); results [`…-W1-results.md`](plans/v26.5.12-W1-results.md); research [`research/body-ratios.md`](research/body-ratios.md); 2026-12-18)

**Input.** Notes item 3 (2026-12-17): only easy calibration inputs (height, step length short / medium / long, gender), ratios from averaged anthropometry. Answer: gender Male / Female / Not set.

**What.**
- The user answers height, gender and step size; camera height and the step prior derive from ratios per `body.sex` (ANSUR II): chest male 0.728 / female 0.712 / unset 0.72 (mobile prior 0.79 / 0.799 / 0.781); step ratio 0.415 / 0.413 / 0.415 (Hoeger 2008; sex not significant once height is known, so the step answer does the work). `body.stepSize` ×0.90 / 1.00 / 1.11 (this user's GPS steps were 0.91× (0014, phone) and 1.11-1.16× (GoPro) the prior; O18).
- Not set + medium = the v26.5.11 constants: 0 drift (0014 offline pass = Lab c2: 913 events, same phrases, GPS step 0.67 m).
- A GPS-measured step still replaces the prior; typed camera height / step length leave the form (hidden API overrides).
- `hand` is a camera location (0.65·H: a phone held out to walk with sits just above elbow height, ≈ 0.63·H). Judgement, no measurement.
- `reference.json gait.stepPerHeight` removed: the gait check uses the run's own step prior.
- Recording header `mount.sex` / `mount.stepSize` (iOS + Android spec); Lab default height 1.78 m (iOS still 1.70: the Xcode prompt asks the user).

**Gate.** Equivalence re-captured for the new keys (worker: 0 value drift, 416 key-only violations). Unit suite + E2E after the bump.

**Known / possible issues**
1. `hand` 0.65 is not measured; first hand-held recording should check it against LiDAR.
2. A stored typed `cameraHeightM` / `stepLengthM` can only be cleared through the API (`PUT null`).
3. The Android spec describes the fields; Android code is not in this repo.

**Process lesson (E2E settings).** A full E2E run left 0014's stored side on `center` (a test restored a value read after another test changed it): an offline pass then differed from the Lab's c2. The E2E session now snapshots both test recordings' settings and puts them back at the end (`tests/e2e/conftest.py`).

## v26.5.13 — surfaces from observed traffic (plan [`plans/v26.5.13.md`](plans/v26.5.13.md); results [`…-W1-results.md`](plans/v26.5.13-W1-results.md); 2026-12-18)

**Input.** Notes item 4 (2026-12-17): a continuous lane used only by people (+ bikes) is a sidewalk, even if detection is unsure; mostly bikes = bike lane; mostly cars = road; "be smart". Answer: the inferred surface overrides unsure segmentation only.

**What.** A traffic layer in the world map (phone only) deposits moving world tracks; continuous, well-observed strips imply sidewalk / bike lane / road and replace unsure surface cells (rules in CONTRACTS §7.3n). Track places come from the map pose (the world-memory frame drifts tens of metres offline); no `trusted` requirement (crowded-street tracks rarely are). Lab "Traffic" layer + cell readout.

**Safety guard (Opus gate).** W1 turned ~22k road-led cells on 0014 into sidewalk (people crossing). For a blind user calling a road a sidewalk is the dangerous error, so a road-group cell is never turned walkable (`keepGroup` "road"); an inferred road may still settle it.

**Gate.** Equivalence 0 drift in 199 pipeline cases (re-captured for the new config key). W1: traffic off vs on gave identical event lists on 0019 (67) and 0014 (913): the change is on the map (0014: 467 / 5444 frames, mostly void / unknown → sidewalk), not in speech yet.

**Known / possible issues**
1. O50 (0014 60-66 s plaza = void) is not fixed: almost no traffic is observed in the first minute.
2. The road strips on 0014 (433-714 s) are unverified against the video.
3. The spoken-surface path never fired on these runs (no unit test).
4. Offline map pass of 0014 135 s → ~195 s; online inference ~75 ms per second of video.

**Process lesson (E2E vs the cron, 2026-12-18).** E2E started right after the bump ran against the cron's re-analysis: 11 tests timed out waiting behind the queue (all pass on an idle Lab: 114 / 114), and one timed-out test left its 576p 0014 run, so the cron skipped 0014. Run E2E after the cron re-analysis finishes; the resolution test now removes every new run in its `finally`.

## v26.5.14 — calibration = height only: gender dropped by A/B, step size dropped; phone default height from the user's country (plan [`plans/v26.5.14.md`](plans/v26.5.14.md); results [`…-W1-results.md`](plans/v26.5.14-W1-results.md); 2026-12-18)

**Input (user).** A/B: A = gender "not set", B = "male", both WITHOUT LiDAR, scored by deviation from the truth = our default collision run (LiDAR on: anchor + near fusion + LiDAR camera height); drop the selector if B doesn't improve or the difference is statistically zero. The iPhone defaults the height to the average of the user's location.

**A/B** (`tools/ab/gender_ab.py`, 4 phone recordings, 3465 paired objects): mean deviation B − A +0.12 / +0.13 / +0.17 / −0.02 m (0014 / 0018 / 0019 / 0021), every bootstrap 95 % CI contains 0; camera-height prior further from LiDAR on all 4 (B 1.422 vs A 1.406 vs LiDAR 1.31-1.41 m); phrases matching the truth never more with B (0018: 9 vs 5). **Verdict: no improvement → gender dropped** (config, engine, Lab form, header field). Ratios = the former "not set" values: 0 drift.

**Step size dropped (user, 2026-12-18).** "Drop the step size 3 options, simple calculated from height": step prior = 0.415 x height (the former Medium, 0 drift); a GPS-measured step still replaces it.

**Default height.** `common/config/stature.json`: NCD-RisC (eLife 2016) mean height at 18 of the 1996 cohort, 200 countries, one value per country = mean of men and women (gender is not asked); `world` 1.654 m (unweighted country mean) when the device has no region. The Lab default stays 1.78 m (the one user).

**Gate.** Unit 2725 passed; equivalence re-captured (key changes only; 0014 offline = Lab c1: 913 events, identical); E2E 111 / 114 in the full run, the 3 failures pass alone (O63, an order dependency seen in v26.5.11 too).

**Side finding.** Without LiDAR the phone's object distances deviate 2.9-5.5 m mean (median 0.7-3.6 m) from the LiDAR run: the no-LiDAR path, not the calibration, dominates the error (O62).

## v26.5.15 — sensor-loss harness + Note 1 form (master plan [`plans/v26.5-sensor-loss.md`](plans/v26.5-sensor-loss.md); results [`plans/v26.5.15-results.md`](plans/v26.5.15-results.md); 2026-12-19)

**Input (user, 2026-12-18).** "Calibrate ratios and rules for collisions without LiDAR, GPS and/or IMU by adjusting correction deltas or formulas on the current default … multiple approaches, drop the ones that fail, multi-version." Answers: all 7 combinations; score = paired per-object distance deviation from the truth (default c1 run, LiDAR + GPS + IMU) with a bootstrap CI + speech/beep guard; phones only (0014 / 0018 / 0019 / 0021), GoPro 0 drift. Note 1: "every element calculated through ratio or retrieved from recording should be removed from collision form" → only height, camera side and camera location are user inputs.

**What.**
1. `ego.simulate.drop` (`lidar` / `gps` / `imu`): `lab.stages.collision.mask_sensors` drops the key groups from a copy of the recording's sensors (never the `sensors_for` cache); `lidar` = `depth.lidar.mode: off`. Recorded as `simulate` in the hazards settings / collision doc.
2. Engine: a phone without IMU arrays stays a phone (`s.mobile` no longer needs the IMU series); the absolute horizon, roll and the foe / GPS walking frame need the series and fall back to the image / flow paths. Full-sensor and GoPro runs: 0 drift (equivalence 199 cases).
3. `tools/ab/sensor_ab.py`: the case runner + scorer (paired deviation, bias bins, CI, clock, camera height, step, speech / beep match within 0.7 s, audit; LORO helper for fits).
4. Lab form (Note 1): HFOV, Lens and Mount left Collision settings (header / lens K, else defaults; API unchanged; the form sends the stored values); the resolved lens / HFOV join the read-only derived line. Method switches stay.

**Baseline (uncorrected; pooled mean deviation m, truth speech 203 / beeps 404 matched):** L 4.39 (47 / 233), G 3.54 (74 / 301), I 5.70 (3 / 168), LG 4.10 (41 / 240), LI 6.59 (3 / 157); GI = I and LGI = LI exactly (without the IMU nothing reads the GPS). Without LiDAR the bias is a compression: +2…+3.4 m at 0-10 m, −2.1 m at 10-20 m; camera-height prior 1.41 m vs LiDAR 1.31-1.41. Without GPS the step prior is 0.74 m vs GPS 0.67-0.73.

**Known / possible issues**
1. Pairing by (frame, track id) breaks without the IMU (5-199 pairs per recording): the I / LI numbers come from a small subset; v26.5.17 pairs by class + bearing / overlap before judging IMU corrections.
2. Without the IMU the flow heading deviates 30-90° from the gyro heading: heading deviation is not a usable metric for those cases.
3. Dropping GPS alone moves distances 3.5 m mean (median 1.1): the GPS reaches distances through the speed scale / step / map source; v26.5.17 explains it.
4. Without the IMU the GPS is unused (step-from-GPS needs the IMU cadence; the image cadence could feed it — candidate for v26.5.17).

**Gate.** Unit 2741 passed; equivalence 0 value drift (199 cases; labapi re-captured for the new key); E2E 114 / 114.

**Process lesson (workers vs the live Lab, 2026-12-19).** v26.5.16 workers edited the engine while the cron re-analysed after the bump: the Lab half-loaded working-tree code (`mobile_height_prior` signature) and all 4 c1 passes failed. Opus restarted the Lab and recreated the truth as **c2** (identical: 0014 L variant 4.41 m on 3824 objects as before). Engine workers start after the cron re-analysis, and every save keeps the engine importable.

## v26.5.16 — −LiDAR calibration: five approaches, all dropped (plan [`plans/v26.5.16.md`](plans/v26.5.16.md); results [`…-W1-results.md`](plans/v26.5.16-W1-results.md), [`…-W2-results.md`](plans/v26.5.16-W2-results.md); 2026-12-19)

**Input.** Master plan [`plans/v26.5-sensor-loss.md`](plans/v26.5-sensor-loss.md), case L (phone without LiDAR). Bar = the v26.5.15 uncorrected L variant (pooled 4.39 m; speech match 47 / 203, beeps 233 / 404, audit wrong speech 5, wrong beeps 63). Truth = c2 (= the old c1, identical).

**Ship rule.** Leave-one-recording-out (fit on 3, score the 4th, 4 folds), pooled bootstrap 95 % CI of (corrected − uncorrected) entirely < 0, and the guard: speech / beep match vs the truth not lower, audit wrong not higher.

| approach | keys (dormant, default off) | LORO Δ mean dev [95 % CI] | guard | verdict |
|---|---|---|---|---|
| A1 distance curve (by mono distance) | `depth.mobile.noLidar.curve` | −0.09 [−0.18, +0.00] (4 knots) | speech 37, wrong beeps 89 | dropped (CI, guard) |
| A2 planeTrack / objectFactorNoLidar refit | (existing keys) | +0.04 [−0.06, +0.14] | — | dropped (no gain; surface flat, default within noise) |
| A3 camera-height scale (LiDAR-fitted) | `calibration.noLidar.{heightScale, heightOffsetM}` | −0.12 [−0.33, +0.08] | — | dropped (CI; non-monotonic) |
| A4 near ground blend (`w50r`: 2.5-8 m, ratio 1.10, weight 0.5) | `distance.groundCheck.noLidar.*` | **−0.12 [−0.19, −0.04]** | wrong speech 5 → 8 | dropped (guard) |
| A5 warning margin 0.15 (`widen_roles`) | `calibration.noLidar.stepMargin` | timing cost −0.21 [−0.36, −0.05] (fewer missed warnings) | speech 47 → 40, wrong beeps 64, extra warnings +20 % | dropped (guard) |

**Finding.** The v26.5.15 "compression" (near too far, far too near, binned by the truth distance) is mostly regression to the mean of a noisy estimate, not a bias: conditioned on the variant's own distance, near objects read too NEAR, so any distance-conditioned correction trades bands against each other. The no-LiDAR error is variance (scatter), which a calibration of ratios / formulas cannot remove; A4 and A5 are the only real gains and both cost speech.

**Open with the user.** A4 `w50r` (−0.12 m, +3 wrong phrases of ~197) and A5 margin 0.15 (fewer missed warnings, −7 matching phrases) can be switched on if the guard is relaxed for them.

**Decided by the user (2026-12-21).** A4 `w50r` is **closed**: no re-check, not even with the new depth model. A5 margin 0.15 is **deferred to HKM26.1 D5**: it stays off and is re-scored once on 0021, with the new no-LiDAR depth model, under the same ship rule and guard. If it passes it goes back to the user with numbers; otherwise it is closed. Reason: A5 patches the symptom (bad no-LiDAR distances) that the new depth model targets at its cause.

**Tools.** `tools/ab/fit_nolidar_curve.py`, `grid_nolidar.py`, `grid_loro.py`, `warn_loro.py`, `warn_timing.py`, `guard.py`; `sensor_ab.py --truth <cid>` (default: the latest done collision). Warning pairing is by label + first-warning time within 4 s (event track ids drift between passes: 9 / 187 shared on 0014).

**Gate.** Unit 2751 passed; E2E 114 / 114; equivalence 0 drift (200 cases; labapi re-captured for the new keys); `test_lidar_run` helper drops the now-explicit `objectFactorNoLidar` when a test sets `objectFactor` (shipped value unchanged 0.75).

## v26.5.17 — −GPS and −IMU calibration: six approaches, all dropped (plan [`plans/v26.5.17.md`](plans/v26.5.17.md); results [`…-W1-results.md`](plans/v26.5.17-W1-results.md), [`…-W2-results.md`](plans/v26.5.17-W2-results.md); 2026-12-19)

**Input.** Master plan [`plans/v26.5-sensor-loss.md`](plans/v26.5-sensor-loss.md), cases G (phone without GPS), I (without IMU), LG / LI. Truth = c1 of 0014 / 0018 / 0019 / 0021 (re-created after the v26.5.16 bump). Same ship rule as v26.5.16 (LORO 4 folds, pooled CI < 0, guard not worse).

**Harness.** `sensor_ab.py --pair geom`: without the IMU the track ids diverge, so objects are paired per frame by class + bearing (8°) + box overlap, greedy one-to-one, distance not in the cost. I goes from 290 pairs (5.70 m, v26.5.15, unreliable) to 65,002 pairs: **I = 1.72 m mean** (median 0.18), LI 2.00 m. Case `N` (nothing dropped) = determinism floor: exactly 0.00 m on 130,649 pairs, 203 / 203 speech, 404 / 404 beeps. `tools/ab/compare.py` (one table: paired dev + CI, clock, warning timing, guard), `gps_attr.py`, `nogps_loro.py`.

**Attribution (G).** The whole no-GPS drift is the step length: typing the GPS-measured step back in reproduces c1 bit-exactly on all 4 recordings; speed scale, walking frame, map pose and GPS course contribute zero. The response to the step is chaotic: a 0.5 % step error already costs 1.7-3.4 m of paired deviation (track re-pairing), so a generic ratio wins only where it lands within ~0.2 % of a walker's own step.

| approach | keys (dormant) | LORO Δ mean dev [95 % CI] | guard | verdict |
|---|---|---|---|---|
| G-a no-GPS step ratio (0.408 vs prior 0.415) | `calibration.noGps.stepRatio` | −0.64 [−0.70, −0.56] (G); LG −0.01 [−0.07, +0.05] | G wrong speech 0 → 2, wrong beeps 7 → 10; LG speech 41 → 30 | dropped (guard; gain is landing luck, 0019 worse) |
| G-b cadence-dependent step | `noGps.{cadenceSlope, cadenceRefHz}` | +0.15 [+0.08, +0.22] | — | dropped (worse) |
| I-a GPS step from the image cadence | `noImu.gpsStep` | +0.002 [−0.003, +0.007] | speech 3 → 2 | dropped (image cadence ≠ stride cadence: 0014 step 0.54 vs GPS 0.67) |
| I-b image-horizon smoothing | `noImu.{horizonEma, horizonMaxStep}` | +0.07 [+0.05, +0.08] | — | dropped (worse) |
| I-c flow-heading gain / low-pass | `noImu.{flowHeadingGain, flowHeadingTauS}` | +0.006 [+0.001, +0.011] | warnings 0.2-0.4 s later | dropped |
| I-d image stationary thresholds | `noImu.stationary.*` | +0.0002 [−0.0002, +0.0009] | — | dropped (no effect) |

**Finding.** On a phone the step length is the dominant lever for both G and I (prior 0.415 × height = 0.74 m vs measured 0.67-0.73 m, 8 % across walkers); no prior ratio, cadence model or image-side filter recovers it. A real −GPS / −IMU gain needs a metric step from another source (e.g. an audio / motion cadence plus a speed source), not a calibration ratio. The flow heading (30-90° off the gyro) hardly reaches distances.

**Process lessons.** A parallel E2E changed 0014's stored settings during a W1 pass (pass discarded; `gps_attr.run_checked` / `nogps_loro` now compare the variant's settings with the truth's and re-run on a mismatch). `grid_loro` overrides must name leaf values (a section name gives 422). A power outage (2026-12-19 06:50) killed W2 mid-grid; resumed from the kept summaries.

**Gate.** Unit 2766 passed; equivalence 0 value drift (200 cases; labapi re-captured for the new `calibration.noGps` / `noImu` keys). Note: `equivalence.py capture --only` rewrites `manifest.json` with only the selected cases; the labapi entry was merged back by hand (README updated). After the bump + cron re-analysis (4 × c1 done): E2E 111 / 114 in the full run; the 3 failures (`test_body_settings_controls_persist_and_hint`, `test_audit_badges_and_the_suspect_filter`, `test_audit_badge_says_when_there_is_no_lidar`) pass alone (O63); the body-settings test also failed once in 3 alone runs (`#bodyHint` wait timing), so O63 now covers a plain flake too. 0014 settings intact (side left).

**Effect on v26.5.18.** Nothing shipped in v26.5.16-17, so there is nothing to stack: v26.5.18 becomes the final 7-case table plus the open A4 / A5 decision ([`plans/v26.5.18.md`](plans/v26.5.18.md)).

## v26.5.18 — final sensor-loss table; no correction shipped (plan [`plans/v26.5.18.md`](plans/v26.5.18.md); results [`plans/v26.5.18-W1-results.md`](plans/v26.5.18-W1-results.md); 2026-12-19)

**Input.** Master plan `plans/v26.5-sensor-loss.md`; v26.5.16-17 shipped nothing, so there was nothing to stack. Final table of all 7 cases (+ the determinism floor N) on the v26.5.17 code, truth = c1, `sensor_ab.py --pair geom`.

| case | n | mean / median dev m | clock hrs | speech | beeps | audit wrong sp / bp | warnings missed or re-timed (of 297) |
|---|---|---|---|---|---|---|---|
| N | 130649 | 0.00 / 0.00 | 0 | 203/203 | 404/404 | 3 / 8 | 0 |
| L | 125772 | 0.70 / 0.40 | 0.01 | 47/203 | 233/404 | 5 / 63 | 85 |
| G | 128765 | 0.07 / 0.00 | 0.00 | 74/203 | 301/404 | 0 / 7 | 41 |
| I | 65002 | 1.72 / 0.18 | 0.05 | 3/203 | 168/404 | 4 / 3 | 161 |
| LG | 125677 | 0.70 / 0.40 | 0.01 | 41/203 | 240/404 | 4 / 63 | 82 |
| LI | 64812 | 2.00 / 0.68 | 0.05 | 3/203 | 157/404 | 7 / 34 | 163 |
| GI | = I | | | | | | |
| LGI | = LI | | | | | | |

Old v26.5.15 track-id pairing, same passes: L 4.39 / 2.13 (n 7553), G 3.54 / 1.07 (28163), I 5.70 / 3.26 (290), LG 4.10 / 1.92 (7558), LI 6.59 / 5.14 (254). **Finding.** The track-id numbers measured the surviving tracks only; with geometric pairing the distance error is small (0.07-2.0 m) and the sensor loss shows in the events (speech recurrence 1-36 %, 29-55 % of warnings re-timed or lost for L / I). The step length is the one metric lever (G, I). **Open:** A4 `w50r` and A5 margin 0.15 stay off (guard; user decision pending). Their v26.5.16 numbers (A4 −0.12 m, +3 wrong phrases) were measured with track-id pairing; re-score with `--pair geom` before switching either on. The 3 new A4 wrong phrases (0014 429.5 s vehicle "in 2" vs LiDAR 4.8 m; 0014 664.3 s person "in 7" vs 2.1 m; 0021 217.5 s building "in 5" vs 6.7 m) were listed for the user on 2026-12-19; next research lead = a metric step source without GPS / IMU.

**Correction to v26.5.15-17.** The headline distance numbers of those entries (L 4.39 m, G 3.54 m, I 5.70 m) came from track-id pairing and measure the surviving tracks, not the distances; with geometric pairing L is 0.70 m, G 0.07 m, I 1.72 m. Their verdicts stand (every approach also failed the guard or gained nothing on the event columns); the v26.5.17 G attribution (the step length is the only driver) stands, its 3.5 m magnitude does not. CONTRACTS now holds the current table (sensor loss: expected error floor).

**Gate.** Docs only (no code since v26.5.17: unit / equivalence unchanged). After the bump + cron re-analysis (4 × c1): E2E 111 / 114, the same 3 O63 tests, all 3 pass alone; 0014 settings intact (side left). **The sensor-loss series v26.5.15-18 is closed.**

**A4 / A5 re-score with geometric pairing (v26.5.18 follow-up, 2026-12-19, user request; [`plans/v26.5.18-A4A5-rescore.md`](plans/v26.5.18-A4A5-rescore.md)).** A4 `w50r`: L distance diff **+0.011 [+0.009, +0.013]** (was −0.12 m under track pairing: a pairing artefact), LG +0.010, LI −0.008 [−0.013, −0.004] (0021 +0.144); wrong speech L 5 → 8, LG 4 → 6; warning timing not significant. Fails the primary metric and the guard. A5 margin 0.15: L warning-timing cost −0.207 [−0.359, −0.048] (misses 85 → 74, extras 85 → 101), LI −0.026 (CI contains 0); speech match 47 → 40, wrong beeps 63 → 64; identical to v26.5.16. Fails the guard. **Both stay off.** A5 remains the only real gain (fewer missed warnings for more chatter); it is a user preference switch (`calibration.noLidar.stepMargin` 0.15), not a calibration win. Observation: at 0014 664 s the full-sensor run itself says "person … in 7" for a person LiDAR puts at 2.1 m (stale phrase timing, also in the truth).

## v26.5.19 — HKM26.1 phone depth in the Lab, no-LiDAR A/B on 0021: no hkm variant ships, the default stays DA2 (plan [`plans/v26.5.19.md`](plans/v26.5.19.md); results [`plans/v26.5.19-results.md`](plans/v26.5.19-results.md); HKM26.1 D5; 2026-12-21)

**Input.** User pick "phone" (HKM26.1.6 depth student). W1 added `hkm-depth` (anchor none) and `hkm-depth-plane` (anchor plane) to the engine and the Lab (6e352c3, bump fbe427c). W2: all 4 recordings analysed a second and third time (same settings, `depth` changed), `sensor_ab.py --runs` + `compare.py --recs` / missed-late counts, truth = c1 of the default DA2 runs, geometric pairing, paired bootstrap CIs, same guard as v26.5.16-18.

**Finding 1 (map quality).** Raw hkm depth vs the iPhone LiDAR on 0021: median relative error 0.04-0.06 at 1-8 m with no scaling (DA2 raw 1.5; DA2 after the LiDAR scale 0.07), 10 ms per frame vs 70 ms.

**Finding 2 (a bug-like limit, documented, not changed).** `hkm-depth-plane` without LiDAR goes through the v26.5.4 `planeTrack` mode, tuned for DA2 (gamma 3.5, gain 0.96, hRefUnits 2.46). On the metric hkm map the fitted height is 1.37 instead of ~2.85, so the scale is 4.1 instead of ~1.0 and L distances are 11 m off. With `distance.planeTrack.gamma = 1`, `gain = 1` (collision overrides, "hkp1") the scale is ~1.03. No default changed; with LiDAR (N) there is no difference.

| 0021 case | variant | mean / median dev m | diff vs DA2 [CI] | warning-cost diff [CI] | missed / 49 | speech / beeps match (of 32 / 67) | audit wrong sp / bp |
|---|---|---|---|---|---|---|---|
| L | DA2 | 0.70 / 0.42 | | | 18 | 3 / 32 | 0 / 4 |
| L | hkm-depth | 2.10 / 0.65 | +1.41 [+1.36, +1.47] | +0.03 [-0.71, +0.78] | 17 | 1 / 41 | 0 / 2 |
| L | hkm-depth-plane | 11.07 / 1.30 | +10.47 [+10.18, +10.74] | +0.97 [+0.13, +1.76] | 27 | 5 / 31 | 1 / 3 |
| L | hkm-depth-plane + planeTrack 1 / 1 | 1.50 / 0.64 | +0.80 [+0.76, +0.83] | -0.35 [-1.07, +0.33] | 14 | 3 / 40 | 0 / 0 |
| LGI (= LI) | DA2 | 2.92 / 1.23 | | | 28 | 0 / 26 | 1 / 5 |
| LGI | hkm-depth | 2.80 / 1.18 | -0.11 [-0.16, -0.06] | +0.38 [+0.06, +0.76] | 32 | 0 / 21 | 0 / 2 |
| LGI | hkm-depth-plane | 5.56 / 4.37 | +2.65 [+2.55, +2.74] | +1.22 [+0.68, +1.75] | 42 | 0 / 10 | 4 / 3 |
| LGI | hkm-depth-plane + planeTrack 1 / 1 | 2.78 / 1.16 | -0.13 [-0.18, -0.08] | +0.17 [-0.17, +0.55] | 30 | 0 / 22 | 1 / 5 |
| N (all 4, vs DA2 c1) | hkm-depth | 1.85 / 0.77 | +1.85 [+1.84, +1.87] | +2.19 [+1.93, +2.44] | 113 / 297 | 18 / 236 (of 203 / 404) | 4 / 29 |
| N (all 4) | hkm-depth-plane | 1.12 / 0.25 | +1.12 [+1.11, +1.13] | +1.64 [+1.39, +1.90] | 87 / 297 | 54 / 266 | 0 / 10 |

**Ship-rule verdicts.** hkm-depth: L distance diff > 0, LGI misses 28 -> 32 and cost CI > 0, L speech match lower: **fail**. hkm-depth-plane as is: **fail** (mis-scaled). hkm-depth-plane + planeTrack 1 / 1: L distance +0.80 (CI > 0), LGI misses up, cost CIs include 0: **fail**, but it is the best hkm result (L misses 18 -> 14, wrong beeps 4 -> 0, beep match 32 -> 40). **The Lab default stays DA2; no setting changed.** Caveat: the truth is the DA2 c1, so a different depth model beyond the LiDAR reach (8 m) is scored as "different"; the LiDAR audit says hkm is not worse (N hkm-depth-plane wrong beeps 10 vs DA2 8, wrong speech 0 vs 3). A fair judge of the beyond-8 m objects needs a truth that does not inherit DA2. **Near-field check (truth <= 6 m, LiDAR-fused; results section 5b):** L diff vs DA2 shrinks to +0.18 [+0.16, +0.20] m (hkp1) and +0.30 [+0.27, +0.33] (hkm), 0-3 m medians equal DA2's, the extra error is at 3-6 m; warnings at <= 6 m (39 tracks) misses 13 -> 10 / 9, cost CIs include 0; the verdicts do not change.

**A5 (stepMargin 0.15, on hkp1, 0021).** L cost diff -0.06 [-0.47, +0.32] (vs hkp1), misses 14 -> 13, beep match 40 -> 38; LI identical. Fails the rule, stays off. **A4 closed** (not run). **End to end for the user:** Lab run `e296419d86f0` (0021, hkm-depth-plane) collision `c2` "hkm phone depth, LiDAR dropped (v26.5.19 A/B)" = hkp1 L; the 3:37 phrase under it is "building at 11:30 in 6" at 217.3 s (the truth text, DA2 L says it at 215.5 s); the three 0014 A4 lines do not recur.

**Gate.** Unit `tests/test_sensor_ab.py` 14 passed. E2E on an idle Lab (13 runs present): 111 / 114, the 3 O63 tests (`test_body_settings_controls_persist_and_hint`, `test_audit_badges_and_the_suspect_filter`, `test_audit_badge_says_when_there_is_no_lidar`) pass alone (3 / 3). The hkm Lab runs and the kept `p19-*` variants stay for v26.5.20.

## v26.5.20 — per-depth-model calibration profiles; hkm depth calibrated against the LiDAR hindsight truth; the full sensor matrix: both hkm variants are closer to the LiDAR than DA2 without LiDAR, no variant passes the ship rule on warnings, the default stays DA2 (plan [`plans/v26.5.20.md`](plans/v26.5.20.md); results [`plans/v26.5.20-results.md`](plans/v26.5.20-results.md); steps 1-4 by W3, 2026-12-21)

**Input (user, 2026-12-21).** "Each configuration should have its own set of calibration and correction rules"; "each video contains lidar for its entire length, use this in your favour ... nearfield of current frame and future frames to enforce and calculate correct distances"; all 8 sensor combinations on all 4 recordings, every calibrated profile, DA2 refitted the same way.

**Profiles.** `common/config/collision.json` `depthProfiles` (per depth variant: `da2-metric-outdoor-small`, `hkm-depth`, `hkm-depth-plane`; key list in CONTRACTS 7.3o: planeTrack gain / gamma / hRefUnits, `depth.mobile.objectFactor(NoLidar)`, `noLidar.curve`, `calibration.noLidar.*`, `groundCheck.noLidar.*`), `depth.profile` (override naming a profile), `depth.anchor` (forces the anchor of a stored map, so one hkm analysis map serves both hkm variants). Precedence base < profile < run overrides, merged in `collision_pass`. **The DA2 profile restates today's values: the default pass of all four recordings is byte-identical to its stored c1** (`tools/ab/equiv_profile.py`); the equivalence corpus `labapi.json.xz` was re-recorded for the new config keys and `resolved.depthProfile` (`capture --only labapi`, manifest merged; the pipeline cases did not move).

**Truth.** HKM26.1 D0 labels, per c1 hazard (`tools/ab/hindsight.py`): static = median of the lowest 25 % rows, tier 1 + tier 2 (valid frames); ground feature = horizontal ground distance; mover = tier 1 plus the same track's future tier-1 position back-propagated <= 3 s (constant-velocity fit, stable tracks only: 329 / 85 / 4 / 88 values). Time mapping verified (median |c1 - T| 0.02 m on tier-1 statics <= 5 m, 0.22+ m one label frame off). Coverage (share of c1 hazards with a value): to 6 m static 61-81 %, features 83-97 %, movers 48-61 %; 10-20 m static 16 %, features 26 %, movers 2 %. The decision stays where the truth is (bands to 20 m; 20-30 m reported only).

**Calibration (LORO on 0014 / 0018 / 0019, 0021 held out; a stage is kept if the pooled held-out score drops >= 0.5 % and >= 2 of 3 held-out recordings improve).** da2-refit: **nothing kept** (planeTrack, objectFactor(NoLidar), curve all lost), so `da2-refit` = today's DA2. hkm-depth: `noLidar.curve` [[1, 1.0145], [3, 1.0], [6, 0.978], [10, 0.9449]] (3/3 held-out, -5.0 %). hkm-depth-plane: planeTrack gain 0.9449, gamma 0.021 (3/3, -2.6 %) + curve [[1, 1.0416], [3, 1.0302], [6, 1.0024], [10, 0.9692]] (3/3, -1.6 %); object factors stay 1.0 (rejected). Disclosed method changes after the first round: the 20-30 m band left the decision score (coverage 0-25 %, n 13-465) and the curve stops at 10 m (the first 5-knot curve fitted to 18 m was biased by the truth's coverage that decays with distance); all stages re-judged; a 0.5 % minimum gain.

**Matrix (8 cases x current / da2-refit / hkm-depth / hkm-depth-plane x 4 recordings).** IMU-dropped cases of the hkm rows use `depthCond zeros` maps (runs `fd3a8193b7dd` 0014, `90e55554805c` 0018, `f093eb40fd57` 0019, `247412069615` 0021; the hkm-depth map serves both variants, anchor via `depth.anchor`). Verdict (vs da2-refit, hindsight distance + near field, warnings vs c1, guard):

| distance / warnings | N | L | G | I | LG | LI | GI | LGI |
|---|---|---|---|---|---|---|---|---|
| hkm-depth, LORO pool | WORSE / WORSE | BETTER / WORSE | WORSE / WORSE | BETTER / WORSE | BETTER / WORSE | BETTER / WORSE | BETTER / WORSE | BETTER / WORSE |
| hkm-depth-plane, LORO pool | BETTER / WORSE | BETTER / WORSE | BETTER / WORSE | BETTER / WORSE | BETTER / WORSE | BETTER / WORSE | BETTER / WORSE | BETTER / WORSE |
| hkm-depth, 0021 | WORSE / WORSE | BETTER / WORSE | WORSE / WORSE | BETTER / WORSE | BETTER / WORSE | BETTER / WORSE | BETTER / WORSE | BETTER / WORSE |
| hkm-depth-plane, 0021 | WORSE / WORSE | BETTER / tie | WORSE / WORSE | tie / tie | BETTER / WORSE | BETTER / WORSE | tie / tie | BETTER / WORSE |

Key numbers: L, hindsight mean |dev| DA2 1.85 m, hkm-depth 1.58 (-0.27 [-0.28, -0.25]), hkm-depth-plane 1.60 (-0.25 [-0.26, -0.23]); 0021 L 1.84 / 1.56 / 1.57 (-0.27 [-0.30, -0.23] / -0.26); near field -0.21 / -0.06; LI / LGI -0.27 / -0.17. Warnings vs c1: L missed 67 -> 89 / 82 (of 248; 0021 18 -> 16 / 17 of 49), cost diff +0.50 [+0.19, +0.83] / +0.30 [-0.01, +0.61] (LORO).

**Decisions.** (1) **No hkm variant passes the ship rule; the Lab default stays DA2** (switching is the user's decision). The distance leg is passed where the LiDAR or IMU is dropped; the leg that fails is the warning timing, whose truth is DA2's own c1 (a list that differs from DA2's cannot beat it): flagged DA2-dependent; a hindsight warning truth would be the fair judge (not built). (2) DA2's constants are kept; the refit finds nothing that survives a held-out recording. (3) **`hkm-depth` (anchor none) never uses the LiDAR** (the engine reads LiDAR only with an anchored map): its N / G / I / GI cases are its no-LiDAR path, its near field is not LiDAR-fused (N near field +0.08 m worse than DA2); on a phone with LiDAR the plane variant is the one to use. (4) The hkm profiles are config, with the fitted values above; the plane tracking carries no signal on a metric map (gamma ~ 0). (5) Not fitted, neutral: `calibration.noLidar.*` (A3 / A5 closed), `groundCheck.noLidar.*` (A4 closed), `distance.groundDepth.*` (DA2's range-error prior curve).

**Known issues.** Truth thin beyond 10 m (static 16 %) and for movers beyond 6 m (2-13 %); the L-case ground-feature error at 0-3 m (+0.7 m) is the camera-height prior, not the depth model; warnings have no LiDAR truth; the 0021 10-20 m band is 8-10 m off for both models.

**Gate.** `tests/test_depth_profiles.py` 10 passed. `tools/check.sh --full`: 2781 passed, 5 failed: three tests of the v26.5.19 hkm variants (Lab store `DEPTH_MODELS` / `DEPTH_ANCHOR` lists, `test_config_router`) and the equivalence `labapi` snapshot (new config keys); all fixed (lists updated, `labapi` re-recorded with `capture --only labapi`, manifest merged), `tools/check.sh` green on the changed files + those tests (172 passed). E2E is Opus's step 7.

## v26.5.20 addendum: decision framework for sensor / depth decisions (user, 2026-12-22; plan [`plans/v26.5.20-nearwarn.md`](plans/v26.5.20-nearwarn.md); results [`plans/v26.5.20-results.md`](plans/v26.5.20-results.md) section 8)

**Rule (user).** The target is the best combination: the default all-sensor run c1 (DA2 + LiDAR + GPS + IMU). For each degraded sensor case report the gap to the target. The decision is among peers: within one sensor case the depth configurations (DA2, hkm-depth, hkm-depth-plane) are compared with each other and the smallest gap wins. This replaces "the variant must beat DA2 with CI < 0". Tie (no significant difference): **proposed** to go to the cheaper model (hkm 5 ms vs DA2 31 ms on the A14); the user has not confirmed this.

**Near-range warnings.** Warnings follow from distance / step length; within c1's LiDAR reach (nearM 5 + blendM 1 = 6 m, read from c1's own settings; `hazards.json` has no per-object LiDAR flag) c1's distance is the phone's LiDAR, so near warnings are effectively LiDAR truth; beyond it c1 is DA2 and "missed vs c1" partly measures "differs from DA2". Scores are therefore reported near and far (`tools/ab/nearwarn.py`).

**Result.** Distance: an hkm variant wins every case (hkm-plane with the LiDAR present, hkm-depth without). Warnings: DA2 wins outright in N and G, the peers tie in most degraded cases; hkm never wins on warnings. The L-case missed warnings (67 DA2 vs 82-89 hkm, LORO) are 55 / 70 / 64 near and 12 / 19 / 18 far: mostly re-timed or re-labelled warnings of the same tracks at 0-6 m (31 of 38 hkm-only misses warned elsewhere in time), not a distance threshold effect. The user's own review of 0014 (36 correct verdicts, ~160 s, one walk: indicative only) ties all peers; c1 reproduces 28 / 36 (the engine changed since v26.5.10). **No default change; the tie rule is a proposal awaiting the user.**

## v26.5.21 — one `hkm` depth setup is the default, DA2 is removed (user, 2026-12-22; plan [`plans/v26.5.21.md`](plans/v26.5.21.md); results [`plans/v26.5.21-results.md`](plans/v26.5.21-results.md); steps 1-6 by W5)

**User decision (2026-12-22).** "DA2 is out, you can actually delete it … HKM is statistically better overall", then "go for it" on one merged `hkm`: the LiDAR path of `hkm-depth-plane`, the no-plane path of `hkm-depth` without a LiDAR, one profile, one variant; the default depth model of the Lab and `tools/auto_analyse.sh`, and the target of the `tools/ab` harnesses (truth c1 = the default all-sensor `hkm` run). Later the same day the user added step 1b: a far-range curve on the LiDAR path.

**Built.** (1) **Variant `hkm`**, anchor `plane-lidar`, resolved by the engine at setup (`engine.depthscale.nolidar.resolve_anchor`): the `plane` anchor + LiDAR fusion when a mobile rig reads a LiDAR, else `none` (the model's metres, `noLidar.curve`, no plane fit, no plane tracking, no gravity). One profile `depthProfiles.hkm` replaces DA2 / `hkm-depth` / `hkm-depth-plane`. (2) **No-LiDAR curve re-fitted from scratch** with the v26.5.20 LORO procedure on the new path (hindsight truth, 0021 held out): identical to the `hkm-depth` curve [[1, 1.0145], [3, 1.0], [6, 0.978], [10, 0.9449]]; the four no-LiDAR cases equal `hkm-depth` to the last digit. (3) **`depth.mobile.lidar.farCurve`** [[6, 0.9983], [8, 0.9735], [10, 0.9621]]: beyond the fusion blend (6 m) the LiDAR-scaled mono distance is multiplied by a fitted factor; kept (3 of 3 held-out recordings improve, pooled -3.6 %); N / G distance -0.05 m (LORO) / -0.03 m (0021) with CI < 0, warnings unchanged. (4) **Old names:** a new request naming `da2-metric-outdoor-small`, `hkm-depth` or `hkm-depth-plane` gets a 422 naming the successor (no alias); a stored run that names `hkm-depth` / `hkm-depth-plane` is read as `hkm` (`canonical_depth`); a stored DA2 run keeps its anchor and the base values.

**Validation (8 cases x 4 recordings, `hkm` vs `hkm-depth` vs `hkm-depth-plane`).** `hkm` is the closest to the LiDAR truth with the LiDAR present (N, G), equals `hkm-depth` without it (L, LG, LI, LGI), and ties or beats both on warnings and on the 0014 review everywhere. **One case a peer is better:** IMU dropped with the LiDAR present (I, GI): `hkm-depth` is 0.04 m (LORO) / 0.05 m (0021) closer (CI < 0, ~2 %); the plan's Why named it (-0.07 vs -0.02 m on 0021) and accepted it for the LiDAR path's gains elsewhere.

**Removed.** DA2: engine variant + loader, Lab constants / UI, profile, `transformers` pin, the three DA2-only one-off tools (`depth_lens_fit`, `depth_lens_diagnostic`, `depth_delta_calibration`), the DA2 tests, `THIRD_PARTY_LICENSES.md` rows (DA2, Virtual KITTI 2, `transformers`). **Kept:** the base values of `collision.json` (planeTrack 0.96 / 3.5 / 2.46, objectFactor 0.75, `groundDepth.priorCurve`) were tuned on DA2; `student-plane` (anchor `plane`) and every other variant read them, the GoPro / no-depth passes must not move, `hkm` overrides all of them; documented in CONTRACTS 7.3o. DA3 / UniDepth / student variants untouched. Re-recorded: only the equivalence `labapi` snapshot (profiles + config key); fixtures that embed DA2 depth maps are kept (they test the collision pass on stored depth).

**Rules / process.** The Lab default and the `tools/ab` target are `hkm`; `sensor_ab.RUNS` picks the latest default `hkm` runs, falling back to the v26.5.20 DA2-era runs while the cron has not re-created them. The hindsight truth stays keyed to the old c1 hazards. Opus does the bump, the restart (the cron re-creates the four default runs with `hkm`), the E2E, the `~/models` cleanup, the Xcode prompt (`testDA2Timings`) and the mail.

**Known issues.** I / GI trade-off above; the far curve is a 3-4 % correction on thin 6-10 m truth (flat beyond 10 m); warnings are scored against the DA2-era c1 until the new default runs exist; the gate files `stages.py`, `sensor_ab.py`, `nearwarn.py`, `reviewscore.py` carried baseline lint / mypy findings (fixed, behaviour unchanged).

## v26.5.22 L1 (2026-12-22): device parity kit for HKA26.2 (no VERSION bump yet)

- **User:** the Lab default goes onto the iPhone with audio only; the Swift port is done by Claude Code in Xcode; the app is Swift only (no OpenCV); the live workflow runs free (latest frame wins).
- **Built:**
  - `tools/export_device_config.py` → `common/config/device/hkm-v26.5.22.json` (sha256 959c20a6…);
  - `tools/parity_golden.py` → `common/fixtures/parity/` (six 12 s cases, 55 MB) + full 0–450 s replay in `~/media/hackeye/parity/` (347 MB);
  - the `frameTimes` / `frameTimesFrom` run option.
- **Verified:** replaying 0–907 s from the stored inputs gives `events.json` / `hazards.json` identical to the Lab's `c1`; `verify` is bit-exact on every case; `check.sh` green.
- **Deviations from device-parity.md §2.1, forced by the 60 MB cap:** 12 s windows, stage dumps every 4th frame, digests from 64 elements, `$same` references, LiDAR stored as provider answers (see `common/fixtures/parity/README.md`).
- **VERSION:** the bump to v26.5.22 (Lab wipe + E2E) happens with L2, the import / compare work. L1 changes no run output.

## v26.5.22 (2026-12-22): app sidecar import, app-vs-Lab compare, cost view (HKA26.2 L2)

- **Recordings:** each recording dict now carries `timings` / `live`; ARKit recordings show `depthSensor: "arkit"`. `iphone.extract` adds `arpose_t` / `arpose` / `arpose_tracking` / `planes` only when the telemetry has ARKit lines, so the output for older recordings is unchanged.
- **API:** `GET /api/recordings/{id}/live`, `GET /api/recordings/{id}/timings`, `GET /api/runs/{id}/collisions/{cid}/compare-app`. The compare reuses `match_events` (A = app, B = Lab). App events outside the run's analysed span are reported as `outsideRun`.
- **UI:**
  - "App vs Lab (live)": the diff lists, median audio latency, and verdicts on app rows;
  - "Analyse app frames": a run with `frameTimesFrom` = the timings sidecar, using the Analyse panel's current settings;
  - "Cost (app timings)": per-stage p50 / p90, top 5, an fps sparkline and thermal.
- **Reviews:** app verdicts carry `source: "app"`; no `source` means lab, so the stored files and the export are unchanged for Lab verdicts. App verdicts don't auto-correct Lab events.
- **Fix:** `tests/test_tools_imports.py` lists the L1 tools; its resolver now imports `from pkg import submodule` names.
- **Verification:** `check.sh` green (the full suite had 3 failures before the fix, all in the tool table). E2E after the re-analysis: 114 / 114 old tests passed. The new tests passed 5 / 5 three times in a row after three test-side fixes: expand the collapsed panel, scroll before clicking the sparkline, wait for the toggle-event message. Total 119 / 119.

## HKA26.2 shipped (2026-12-27): the Lab default runs live on the iPhone; no Lab VERSION change

- **Merged:** branch HKA26.2 squashed into `main` as 21d8012 by the Xcode session (L1 / L2 of v26.5.22 included); branch deleted. Lab code unchanged (v26.5.22).
- **Parity:** the Swift port reproduces `events.json` / `hazards.json` exactly on all 6 golden cases, in the simulator and on the A14 (164 tests on the phone).
- **User decisions:**
  - **Phone precedence for live behaviour.** The Lab stays the oracle for replay parity of the rule stages; live-only code is built for the phone (hardware front end, luma motion gray). Contract updated: `common/docs/device-parity.md` §1, §2, §5, §7.
  - **ARKit pose used live** as heading / speed / position (was "recorded, not used"). Live-only, not a Lab `poseSource`: a Lab run of an ARKit recording can differ from what the phone said.
  - **Full 0-450 s replay dropped** from the app's owed tests; the corpus stays in `~/media/hackeye/parity/`.
  - **Work-resolution video** (`captureFeed.workResolution`, default on): the `.mov` long side is 1280; LiDAR and per-frame `K` follow the written size (`common/docs/iphone-recording.md` §2).
- **Walks (ARKit 1920x1440, chest):** `Chest-left-iphone-0024` (live), `Chest-right-iphone-0025` (no live), `Chest-right-iphone-0026` (live), in `~/media/hackeye/` and imported to the Lab.
- **A14 (0024 / 0026, hardware front end, ARKit pose not yet live):** about 6 fps in the first minute, then 2.2-2.7 fps, thermal "serious" from minute 2-4; p50 preprocess 114 ms, worldmap_step 83, detection 78, seg 56; speech latency 0.42-0.48 s, nothing skipped.
- **Known / possible issues:** live fps far below the 10 fps target (series refresh, world map, detection, heat); the ARKit pose was added after the walks, so it has not been heard on a walk yet; the Lab run of 0026 (9d892550a4af) has side `center` while the recording name says right (to check).

## v26.6.0 (2026-12-27): the Lab runs the phone's workflow (HKL26.6; plan [`plans/v26.6.0.md`](plans/v26.6.0.md), milestone [`plans/v26.6.md`](plans/v26.6.md))
**Prompt.** User, 2026-12-27: the phone takes precedence; remove the workflow differences between a Lab run and the live app, (1) defaulting to the phone's behaviour, (5) marking `noCut` continuations unspoken. Answers: no sidecar → 6 fps; causal setup for all recordings; GPS Doppler fix and all of ARKit in this milestone. Later the same day: drop GoPro comparisons, delete GoPro, fisheye and flow-only code (phone feeds only, phones always have an IMU) → milestone re-split into v26.6.0-v26.6.13.

**Decisions / implementation:**
- **Phone frames by default:** a run request without a schedule uses the recording's timings sidecar (same id as an explicit `frameTimesFrom`), else 6 fps; per-frame sensor cutoffs from the sidecar (`sensor_cutoff.npz`). CONTRACTS §5.
- **Causal setup** (`ego.setup: "causal"`, default): `CausalRunner` ports `LiveRunner.swift` (ready rule, 30 s window rebuild per frame, heading stitching, no whole-run GPS step, streamed tones). `"whole"` stays as an A/B override; the frozen device config still means whole. CONTRACTS §7.3p.
- **noCut unspoken:** the merged continuation is exported as `unspoken` and never played. CONTRACTS §7.3p, §7.15.
- **Parity gate tool** `tools/ab/app_parity.py`: app speech same / changed only by step count or ≤ 1 clock quarter ≥ 90 %, tones ±10 %. The clock tolerance was added after checking that the app also says quarter clocks (a 15° difference = model-stage input difference, not rounding).
- R1 cost: per-frame rebuild 37 ms p50 / 55 p90 on 0024 (cadence constants hoisted, bit-identical). R2: phone analysis starts 0.09-0.11 s after capture → `setupSensorLeadS` 0.10.
- Worker deviations (accepted): warm-up placeholder frames kept in `hazards.json` (`skipped: true`); causal falls back to whole for non-legacy pose sources; equivalence workers pin whole; UI frame lookup with 2 ms tolerance.

**Tests:** unit 2900 passed; E2E 118 + 4 fixed (placeholder keys, frame lookup, two test selectors).

**Gate (FAILS, shipped per "don't block on results"):** `tools/ab/app_parity.py` on the Lab's v26.6.0 runs (phone frame list, causal, c1). Report: `debug/lab/app_parity/app_parity.md`.

| recording | run | speech same / steps / ≤1 quarter | tones Lab/app |
|---|---|---|---|
| 0024 | 569dbdb413d0 | 46.7 % (old workflow 26.7 %) | 90/112 = 0.80 FAIL |
| 0026 | 467f13aa366e | 47.9 % | 183/174 = 1.05 ok |

Classification of what remains:
- **Model stage (most, probable):** app-only and Lab-only phrases rarely have a same-label counterpart within 5 s (0024: 2 of 9; 0026: 4 of 17), and text changes are mostly a different object. The phone ran Core ML int8 models on the hardware front end; the Lab runs PyTorch on decoded frames. The Lab can't close this. A per-frame detection comparison needs detections in the app's live sidecar (not recorded today).
- **App exporter:** 7 app phrases still carry the merged noCut continuation (", "). Fixed by the HKA26.3 prompt (`unspoken` export).
- **Scheduler / timing:** a few pairs a little over 1 s apart.
- 0024 tones at 0.80: follows the beeps that differ by object, the same model-stage cause.

**Known / possible issues:** the earlier note that run 9d892550a4af had side `center` was a false alarm (its collision settings say right). Auto mode ignores the UI's start / end range (a sidecar run covers the recording); `unspoken` is not part of the review snapshot keys.

## v26.6.1 (2026-12-27): iPhone regression coverage before GoPro is deleted (no behaviour change; plan [`plans/v26.6.1.md`](plans/v26.6.1.md))
**Prompt.** Milestone plan step: the rule stages must stay guarded when the GoPro fixtures go (v26.6.2).

**Done (W1, Sonnet):**
- Fixtures from the v26.6.0 Lab runs (31 MB): `iphone0026_crosswalk` (0-50 s), `iphone0024_walls` (0-30 s), `iphone0024_movers` (55-100 s), `iphone0026_movers` (140-190 s), `iphone0014_movers` (450-495 s), plus the reviewed `iphone0014_review1-5` replayed under the current default. Unreviewed windows are behaviour snapshots (drift detection, not truth); `tools/iphone_snapshot.py` rewrites them after an intended change.
- 137 tests in `tests/test_iphone_rules_{crosswalk,sectors,lanepart,movers,walls,predictive,zonebeeps,review}.py` (snapshot + rule asserts mirroring the GoPro modules).
- Equivalence corpus: 7 iPhone cases + `labapi-iphone` added next to the GoPro ones (+2.7 MB); `iphone0024_walls` in the quick tier.
- `tools/make_fixture.py` stores per-window sensor cutoffs (`--no-arkit`, `--depth-profile`); `tests/replay.py` uses them.
- "Need only": one extra recording analysed (0019, run f2f4f207709b) to look for lane parts.

**Known / possible issues:**
- **Lane parts not covered:** no analysed iPhone walk has one (0014, 0019, 0024, 0026). The module pins that the rule is on; waits for a walk with a lane part.
- Approaching re-announce from mid-run windows doesn't reproduce 0026's 530-533 s case; the 0024 moving-away re-announce stands in.
- Mid-run windows lose history (tracker, world map, speech state), so only `iphone0026_crosswalk` reproduces the Lab's stored events exactly; the others snapshot the replay's own result.
- **Review drift:** replayed under the current default (causal setup, v26.6.0), 38 of the user's 100 ✓ phrases in the 0014 review windows come out with the same text, and 1 of 19 "remove" phrases still appears. The reviews describe v26.5 behaviour; the older modules keep replaying them with the settings of their time pinned and pass.
- Commits made during the work (c321c6d, f9d04da, both "-a"/"-A" doc commits) included the worker's unfinished make_fixture / replay changes, fixtures and three scratch tools; they are removed in this version (the 8.6 MB `iphone0026_reannounce` stays in the branch history only).

## v26.6.2 (2026-12-27): GoPro deleted (user: "production will always run any camera feed through the phone"; plan [`plans/v26.6.2.md`](plans/v26.6.2.md))
**Done (W1, Sonnet):** GPMF parsing and the GoPro sensors path (`egosignals/gpmf.py`, `src/sensors.py`; npz cache moved to `egosignals/npzcache.py`), GoPro recognition / chapter grouping / linear resample in the Lab, GoPro UI labels ("Legacy mount" → "Default camera"), GoPro-only tools and modes, 32 GoPro fixtures (≈111 MB) and their tests (≈6,200 lines), GoPro equivalence cases (corpus 43.9 → 2.7 MB; iPhone cases byte-identical). CONTRACTS: only phone recordings are supported. No GoPro media existed in `~/media/hackeye`.
- **Config:** `defaultMount` / `mountPresets` → one `defaultCamera` (the old chest preset; used only for plain videos and synthetic tests; phone recordings take the mount from the header). `mount` stays as a fixed "chest" output label so outputs and the parity corpus stay byte-identical. `resolve_settings` still reads the old keys of the frozen `hkm-v26.5.22.json` until it is re-exported (v26.6.13).
- **Tests:** `check.sh --full` 2743 passed. iPhone rule snapshots unchanged. E2E subset (recordings, settings, ego, crosswalk): 9 tests pass.

**Known / possible issues:** `test_body_settings_controls_persist_and_hint` (E2E) failed once on a save race and passed on rerun (flaky). `extract_obs.py`'s course split (test 0014/0026, val 0024) is a worker assumption. Remaining `GOPRO_*` cell names and the non-phone branches of `equivalence.py` go in v26.6.4; the one-entry `chapters` array stays (many readers).

## v26.6.3 (2026-12-27): fisheye deleted; the lens comes only from the device (user: "delete fisheye too, phone feeds only", "why defaulting fov ... should be given by the lens information of the device"; plan [`plans/v26.6.3.md`](plans/v26.6.3.md))
**Done (W1, Sonnet; reviewed by Opus):**
- Equidistant lens model, `projection` resolution, fisheye geometry branches, `itemLens` / `depthRayModel` / `lateralModel`, fisheye rectify / student-label parts and the Lab's fisheye option deleted. `"projection": "fisheye"` → 422. `projection` stays as a fixed `"rectilinear"` output label (parity corpus byte-identical, like `mount` in v26.6.2).
- **No default field of view:** `defaultHfovDeg` removed; `resolve_settings` raises without a lens, and run / collision requests for a recording without header hfov → 422. The per-recording manual hfov override is ignored (form no longer sends it). The frozen device config keeps its key. Standing lens rule in "How we work".
- **Synthetic tests on the phone lens:** the lens comes from `tests/phone_lens.py` (0024 first-frame K: fx 1505.82 at 1920x1440 → 65.0°). About 45 changed-expectation rows, each reviewed as a lens consequence (table in the plan). A level 65° chest camera sees the ground only from 3.3 m, so final-call scenes use a shared pitched-camera helper (`PHONE_SETTINGS`: horizon at the top edge, 19.7° pitch, the top of the walks' range; ground from 1.8 m). The worker first deleted the final-call tests and asserts; Opus sent them back, and all were restored except one assert that only measured the fisheye's own error.
- **E2E flake fixed at the root:** `test_body_settings_controls_persist_and_hint` failed at v26.6.2 too (2 of 3 on a d92eb82 worktree): parallel settings PUTs landed out of order and stale responses rewrote the form. `settings.js` now serialises saves; the test waits on `window.__labSettings.idle()`; 3 / 3 pass.
- Phone outputs unchanged: iPhone rule snapshots, equivalence pipeline cases and device parity pass with no re-capture; `labapi-iphone.json.xz` re-encoded only for the removed config keys.

**Tests:** `check.sh --full` 2684 passed. E2E: `test_worldmap.py`, `test_collision_runs.py`, the body-settings test.

**Known / possible issues:** the final-call synthetic scenes use a fixed-horizon pitched camera, not the tilted-phone geometry path (that needs IMU + depth maps the synthetic scenes lack). `PUT` still accepts an `hfovDeg` and ignores it.

## v26.6.4 (2026-12-27): flow-only fallbacks deleted, phone rules always on (user: "phones always have imu"; plan [`plans/v26.6.4.md`](plans/v26.6.4.md))
**Done (W1, Sonnet; reviewed by Opus):** the flow-only (no IMU) ego pass and its keys (`flow_heading_filter`, `noImu`, `headingSource "flow"`, `cadenceSource`, `stationarySource`, `ego.sensors`, `ego.onePose`, `ego.stationary`), the IMU group of `simulate.drop`, the `nosensors` / `onepose` equivalence modes; every `mobile` gate is always on and the non-mobile branches are gone; `HorizonGravity` / `horizon.source` gone. A recording without IMU → 422 (`NoImuError`, like a missing lens). `GOPRO_*` constants → `REFERENCE_*` (values unchanged); output labels in the parity corpus / `Finish.swift` (`goproCellDeg`, `cadenceSource`, `stationarySource`, `onePose`) and config keys of the frozen device config keep their names until v26.6.13. Synthetic scenes get a shared synthetic IMU (`tests/phone_imu.py`).
- **Phone output unchanged** except `settings.cells.keys` losing the deleted `ego.stationary.*` entries (accepted; equivalence / labapi re-captured for that and the config snapshot only).
- **R8 (measured, NOT applied):** `tools/time_offset_check.py`: gyro vs ARKit yaw lag +2.9 / +5.0 / +2.4 ms (r 0.99 / 0.97 / 0.98) on 0024 / 0025 / 0026, so the GoPro `timeOffsetS` −0.10 is ~0.1 s off for phones; `mobileTimeOffsetS` −0.025 compensates nothing (`tools/offset_effect.py`: the 0 / −0.025 variant keeps the old pitch error exactly). With 0 / 0 the error vs ARKit drops (pitch p50 0.68-0.85 → 0.08-0.16°, horizon 2.1-2.6 → 0.3-0.5 rows, heading 1 s p50 1.1-1.5 → 0.2-0.4°; drift unchanged) but speech changes (64 / 137 iPhone rule tests fail, 19 of them asserts on reviewed behaviour). Opus decision: apply in v26.6.5 with the calibration harness, judging each changed rule against ARKit / LiDAR truth.

**Tests:** `check.sh --full` 2687 passed; E2E `test_collision_runs.py` + body settings 10 / 10.

## v26.6.5 (2026-12-28): truth + calibration harness; R8 offset not applied (plan [`plans/v26.6.5.md`](plans/v26.6.5.md))
**Done (W1, Sonnet; reviewed by Opus):** `tools/ab/arkit_truth.py` (R6 truth npz), `tools/ab/calib.py` (LORO harness, `--hide-arkit`, `--set noarkit`), `tools/ab/r8_review.py` (truth-judged rule review), `ego.simulate.drop: ["arkit"]`. No behaviour change.
- **Gate A passes:** the harness reproduces the planning numbers (gyro heading drift 10 / 27 / 37°, ARKit / GPS 1.00 / 1.03 / 1.03, Doppler / GPS 0.90 / 0.93 / 0.94, floor plane 1.36 / 1.31 / 1.31 m vs LiDAR 1.38 / 1.30 / 1.34 m). `psi_w` is reported as travel − camera (CONTRACTS sign).
- **R8 not applied (Opus):** offset 0.0 fixes the pitch, but of 324 changed rule rows truth judges 79 BETTER, 105 WORSE, 9 SAME, 131 UNKNOWN (88 of the WORSE are LiDAR-confirmed close beeps that disappear). The pre-set rule (WORSE ≤ 10 % and BETTER ≥ WORSE) fails, so `ego.imu.timeOffsetS` −0.10 / `mobileTimeOffsetS` −0.025 stay. The rules are co-tuned with the biased pitch; the offset is re-tuned with them in the calibrated fusion (v26.6.11).
- **Found:** the fused EKF heading diverges on 0026 (−567° at the end); owed to v26.6.11.

**Tests:** `check.sh` on the changed files 68 passed. No E2E (no UI / output change).

## v26.6.6 (2026-12-28): GPS speed from positions, selectable; default stays Doppler (plan [`plans/v26.6.6.md`](plans/v26.6.6.md))
**Done (W1, Sonnet; reviewed by Opus):** `imu.gps_position_speed` (causal: median of the chords from each gated fix back to fixes 3-8 s earlier, chords < 6 m dropped, hAcc <= 10 m / maxDop 2.5), `ego.gps.speedFrom` `"doppler"` | `"position"` feeding `gps_at` (`GpsSpeedScale`, `CausalRunner`) and `gps_step_length`; `r8_review.py --old/--new/--label` compares any two variants.
- **Speed gate met by `position`:** speed / ARKit p50 0.884 / 0.951 / 0.882 (Doppler) -> 1.000 / 1.028 / 0.971 on 0024 / 0025 / 0026; no-ARKit walks vs GPS chords 0.89-0.94 -> 1.01-1.05. `minChordM` 6 is a near gate-fit (10 s / 5 m misses 0026 by 0.3 points).
- **Default NOT flipped (Opus):** rule review of 117 changed rows: 28 BETTER, 14 WORSE, 36 SAME, 39 UNKNOWN. WORSE 12 % (17.9 % of classified) fails the <= 10 % rule; the WORSE rows are LiDAR-confirmed close beeps that the longer step removes, the same pattern as R8 (v26.6.5): the rules are co-tuned with the biased inputs. Both corrections are re-reviewed together with a rule re-tune in v26.6.11.
- Phone output unchanged; `labapi-iphone.json.xz` re-captured for the 5 new config keys only.

**Tests:** `check.sh --full` 2723 passed + the 2 equivalence tests fixed by the re-capture; targeted re-run after the re-capture 108 passed. No E2E (no UI / output change).

## v26.6.7 (2026-12-28): ARKit pose in the Lab, default "auto" (plan [`plans/v26.6.7.md`](plans/v26.6.7.md))
**Done (W1, Sonnet; reviewed by Opus):** `engine/egosignals/arpose.py` `ARPoseTrack` (port of `ARPose.swift`; matrix mapping `M[r,c] = T[c*4+r]`, yaw `atan2(-M[0,2], M[2,2])`, tested on an index matrix and the Swift cases), `imu.crop` keeps `arpose*` / `planes`, `ego.poseSource` "legacy" | "arkit" | "auto" wired into heading (segment offsets + gyro bridge), `egostate` speed, memory speed, `ego_pose` and `CausalRunner`; `ego.arkit.minNormalFrac` 0.5.
- **Truth:** with ARKit, speed / ARKit 0.88-0.95 -> 0.998, 30 s position error 5.9 / 7.2 / 6.7 -> 1.3 / 2.6 / 3.7 m, no heading drift (vs gyro 1.0-5.5 deg/min).
- **Default "auto" (Opus, phone precedence):** the app has no pose switch; it uses `ARPoseTrack` whenever ARKit frames are captured (`LiveWorkflow.swift:177`, `:306-307`). The Lab follows the phone even though the rule review (legacy -> arkit, 79 changed rows: 23 BETTER, 25 WORSE, 10 SAME, 21 UNKNOWN) is WORSE-heavy: the removed rows are LiDAR-good warnings lost to the ~12 % longer travel per second, the same co-tuning effect as R8 (v26.6.5) and the GPS speed (v26.6.6). The rule re-tune in v26.6.11 is now owed for the ARKit path too.
- The shipped fixtures carry no `arpose` (cut `--no-arkit`), so snapshots / equivalence are unchanged; `labapi-iphone` re-captured for the config dump only.
- **Known issues:** walks 0024 / 0026 ran live with legacy, so their "App vs Lab" panel now differs by the pose (no `poseSource` header yet); the live-walk parity gate stays open until a walk recorded with the ARKit pose live exists. "auto" decides once at the first ready frame (the app checks per frame). The app's `poseSource == "legacy"` preconditions must be relaxed before the v26.6.13 export (HKA26.3).

**Tests:** `check.sh --full` 2747 passed, ruff / mypy clean. No E2E (no UI change).

## v26.6.8 (2026-12-28): ARKit position for the world map, selectable; default stays the app's dead reckoning (plan [`plans/v26.6.8.md`](plans/v26.6.8.md))
**Done (W1, Sonnet; reviewed by Opus):** `worldmap.poseFrom` "speed" (default) | "arkit" (anchor + ARKit displacement, dead-reckoned through gaps; ego `poseFrameDeg`), `worldmap.alignWithArkit` "full" (default, unchanged) | "small" | "off"; memory and world tracks share the pose. Tools `worldmap_arpose.py`, `worldmap_agreement.py` variants.
- **Phone precedence:** the app does not feed the ARKit position into its map (`WorldMap.swift:51-60` integrates speed along heading; `Stages.swift:970` only exports `poseX/Y`), so the default stays "speed"; the Swift port is an HKA26.3 item.
- **Truth:** 60 s position error (truth yaw) speed 18.1 / 6.7 / 60.3 m -> arkit + off 0.03 / 0.02 / 0.05 m (own heading: 1.06 / 0.04 / 1.78 m); map `agreePrior` no regression; world tracks steadier. The map's own alignment piles up 17-173 deg / 21-833 m of correction; "off" removes it.
- **Rule review** (v26.6.7 -> arkit + off): 48 changed rows, 6 BETTER, 10 WORSE, 19 SAME, 13 UNKNOWN: WORSE 21 % fails the <= 10 % rule. Candidate for the v26.6.11 re-tune: `poseFrom` "arkit" + `alignWithArkit` "off".
- **v26.6.7 fix:** `ego.arkit.minPoses` 150: ARKit's ~1.4 s of initial "limited" tracking made the causal "auto" pick legacy for all of 0025; fewer poses are not judged (matches the app, which uses the pose whenever present).
- No-ARKit output byte-identical (equivalence 0 drift, rule snapshots unchanged); `labapi-iphone` re-captured for the config keys.

**Tests:** `check.sh --full` 2761 passed, ruff / mypy clean. No E2E (default map output unchanged).

## v26.6.9 (2026-12-28): ARKit floor-plane camera height, selectable; default stays LiDAR / prior (plan [`plans/v26.6.9.md`](plans/v26.6.9.md))
**Done (W1, Sonnet; reviewed by Opus):** `engine/egosignals/arfloor.py` `ARFloorHeight` (causal R6 selection, 10 s trailing median, stale-plane and jump guards), `depth.cameraHeight.source` "lidar" (default) | "arkit-plane" | "auto" | "setting", feeding `_camera_height_m` (tilted ground geometry, `ground_visible_from_m`, the hold view, the Observer height); `CausalRunner` reads planes up to each frame's cutoff.
- **Phone precedence:** the app records the ARKit planes but never reads them (camera height = LiDAR ground median, else setting / prior: `Stages.swift:498-500`), so the default stays; Swift port in HKA26.3.
- **Gate met:** error vs LiDAR p50 3.6 / 3.8 / 3.3 cm (p90 7.6 / 7.4 / 10.1, cover 43-62 %) on 0024 / 0025 / 0026; the phone prior is 2.6 / 10.6 / 6.6 cm. No weighted fusion (nothing independent to score it on). Distance score with LiDAR dropped: paired diff +0.04 m (CI -0.13..+0.21), no significant regression; speech matches 6 -> 13 of 58.
- **Rule review** (no LiDAR, default -> auto): 35 rows, 9 BETTER, 11 WORSE, 1 SAME, 14 UNKNOWN: fails the flip rule, same co-tuning pattern. "auto" is a v26.6.11 candidate. With LiDAR: 0 changed rows.
- Stairs gate (R7) open: no stairs walk yet. Default output and no-ARKit recordings unchanged; `labapi-iphone` re-captured for the config key.

**Tests:** `check.sh --full` passed, ruff / mypy clean. No E2E (no UI / default-output change).

## v26.6.10 (2026-12-28): ARKit walking direction, selectable; default stays the FOE (plan [`plans/v26.6.10.md`](plans/v26.6.10.md))
**Done (W1, Sonnet; reviewed by Opus):** `engine/egosignals/arwalk.py`: psi_w = 2 s ARKit travel bearing − camera yaw (≥ 1 m, yaw change < 25°, normal tracking, never across segments), circular median of 20 s (≥ 10 obs), ±25° clamp, 10 s hold; `ego.walkingFrame "arkit"` and `ego.arkitWalk.auto` (false) to let `"auto"` prefer ARKit per frame; causal in `CausalRunner`. No FOE sign fix (R3: no flip).
- **Phone precedence:** the app's `"auto"` runs the FOE (`Stages.swift:601-632`, frozen config `foe.auto` true); no ARKit walking frame. Swift port in HKA26.3.
- **Truth:** ARKit estimate IQR 0.9-1.2° (GPS estimator 8.6-12.6°), error p50 0.3-0.5° vs the 20 s truth (same source, so this checks the causal estimator, not independent accuracy); cover 90-99 %.
- **Rule review** (`arkitWalk.auto` true): 68 rows, 16 BETTER, 24 WORSE (35 %), 11 SAME, 17 UNKNOWN: fails the flip rule; the rules are tuned on the FOE axis. Candidate for v26.6.11.
- FOE tuning for no-ARKit recordings: not done (needs a Lab run; R3 shows a per-walk bias −4.6 / −0.7 / +3.3°, no single offset).
- Default output unchanged; `labapi-iphone` re-captured for the config key.

**Tests:** `check.sh --full` passed. No E2E (no UI / default-output change).

**Milestone status:** v26.6.11 (calibrated fusion + the joint rule re-tune of every correction shipped selectable in v26.6.5-v26.6.10), v26.6.12 (source selection, built on the fused pose) and v26.6.13 (freeze) wait for the R7 walks (≥ 6 more ARKit walks, plus one with the ARKit pose live).

## 2026-12-28: R7 walks (user) and app version for them
- User can record now: narrow pathway between 4-5 storey buildings, repeat routes of 0024-0026 (long videos). Not possible: standing looking sideways (no working head harness). Later: indoor subway stairs; no ramps.
- Agreed set (~6): 2 narrow-path, 2 repeat routes (one loop), 1 stop-and-go with full-body turns, 1 yawed mount or dusk. No LiDAR-off walks (simulated).
- Recorded with the current app (no Xcode update first): ARKit capture on (also covers the v26.6.7 live ARKit-pose gate), work resolution on (already default, HKA26.2). HKA26.3 is implemented once, after v26.6.13, so the phone changes in step with the re-tuned rules. Details: `plans/v26.6.md` R7.

## v26.6.11 (2026-12-28): rules independent of the analysis frame rate (plan [`plans/v26.6.11.md`](plans/v26.6.11.md))
**Done (W1, Sonnet; reviewed by Opus):** every frame count of the rules is seconds, with the phone's typical interval (`perception.refFrameS` 0.33 s) as the reference; the phone frame list stays the target (phone precedence). Table in the plan (15 class-A rows, 1 class-C, 4 class-B): `roles.confirmFrames` -> `confirmS` 0.15 (`Item.role_s` / `prox_s` / `present_s`, `Track.*_t0`, `feature_s`), `blocked.confirmS`, `blocked.obstacle.minWidthS`, `motion.cut.confirmS`, `motion.robust.confirmS` 0.6 + `missResetS` + `fitSpanS`, `nearHold.goneS`, `source.imageNetS`, `distance.initialAnchorS` / `initialAnchorMinS` (+ a 3-sample floor), `tones.streakS`; `missDropFrames` removed (`missDropS` carries it); the motion fits keep a 3-point floor and need the span in seconds (`motion.minSpanS` 0.8, `peopleMotionMinSeconds` 0.66, `coast.minSpanSeconds` 0.66); the per-frame EMAs (`contactEma`, `speedEma`, `horizonEma`, `horizonMaxStep`, region smoothing) are weights per reference interval scaled by `dt` (`core.clock.ema_weight`; a frame as slow as the reference or slower keeps the tuned weight); the sector (pitch) of a beep stream changes after `tones.kindHoldS` 0.3 s (class C: a per-frame chance). `collision.json` v26.6.11. New harness `tools/ab/fps_sweep.py`. Lab default fps for a recording without a timings sidecar: **3** (was 6; the gate did not pass at 5-10 fps).
- **Why 0.15 s, not one interval (0.33 s):** the phone's list has many 0.13-0.27 s intervals; a 0.3 s confirmation made each wait for a third frame and cost 30 % of the tones on the phone's own list (0032: 33 -> 23 per min); 0.15 s keeps them (32) and still makes a 10 fps stream wait for its third frame.
- **Result (phone list = 100 %, pooled over 0024 / 0027 / 0032 / 0028):** 10 fps speech +24 % -> -1 %, beeps +124 % -> +56 %, tones +62 % -> +36 %; 5 fps beeps +64 % -> +43 %, tones +27 % -> +23 %; 3.3 fps -9 / +1 / -4 % -> -7 / -4 / -3 %; 2.5 fps -24 / -25 / -36 % -> -21 / -24 / -33 %. **The +-10 % gate is not met** at 5-10 fps (beeps, tones) and at 2.5 fps; first-warning p50 0.4-0.7 s (gate 0.3). The remainder is information, not counting: the phone's frames in a hot stretch are 0.3-0.6 s apart and give a person too few points; faster rates warn earlier and about more people (0028 street part +125 % beeps at 10 fps). Not hidden by degrading the fast rates.
- **App parity** (phone list, full walks, c1 before -> after): speech share 0.433 -> 0.400 / 0.417 -> 0.417 / 0.593 -> 0.611 / 0.154 -> 0.154 / 0.463 -> 0.463 (0024 / 0026 / 0027 / 0028 / 0032), tones ratio 0.73 -> 0.71 / 1.07 -> 1.04 / 0.95 -> 0.97 / 0.66 -> 0.66 / 1.15 -> 1.11. Limit 0.03: 0024 speech -0.033 and 0032 tones -0.039 overshoot slightly. The app counts frames until the HKA26.3 port.
- **Changed phone-list events (reasons in the plan, section 6):** the 0024 start (0-12 s) has fewer wall beeps; two reviewed phrases are lost ("parked car ... started moving away" 0024 4.3 / 6.3 s, "person cutting in front" 0014 472.8 s); the review windows keep 2 / 6 / 8 of their correct events (was 3 / 10 / 11). Equivalence corpus (iPhone cases + `labapi-iphone`) and `iphone_rules_snapshots.json` re-captured; three `labExact` tests and the device-parity replay (`common/fixtures/parity`, shared with the Xcode tests) are xfail until re-captured from a v26.6.11 Lab run / with the HKA26.3 port.
- Swift port: `Apple/docs/plans/HKA26.3.md` (section "Port the frame-rate independent rules"). Rule table: `lab/CONTRACTS.md` 7.18.

**Tests:** `tests/test_collision_v26611.py` (16: same timing at 3 and 10 fps for the EMA, both anchors, the width span, the robust verdict, the near hold, the sector hold), pins in `conftest` (`V26611_PINS`), `check.sh --full` green (2796 passed, 5 xfailed).

## v26.7.0 (2026-12-30): Lab parity with the app (plan [`plans/v26.7.0.md`](plans/v26.7.0.md))
The app (HKA26.3 + HKA26.4, main 9832243) moved ahead under "phone first, the Lab adjusts later"; the Lab's live path (`CausalRunner`) now computes what the phone's `LiveRunner` computes, proven stage by stage on the phone's own stage record. Branch HKL26.7 (milestone: the fusion and the pre-plan versions move to v26.7.1+). Config values do not change: the v26.7.0 device config equals v26.6.11's except `labVersion` and `sha256`; the Lab-only `runner` override group is not in it.

**Done, per step (Sonnet workers; reviewed and merged by Opus):**
- **P1 run-anchored ego series (W1, 26.4.4):** `CausalRunner._refresh` hands the stages the last 30 s of the whole-run batch over the samples so far, with the cadence step `dt` fixed at the first update (adopted: the Lab fixes `dt` like the phone). New `egosignals/anchored.py` (`AnchoredEgo`): a whole-recording batch computed once, per frame a bounded tail recomputed from seeds (cumsums, stationary and `hold_last` state, cadence grid slice, `h[0]`). The 30 s rebuild with heading stitching stays as the fallback under the app's support predicate.
- **P2 / P3 ARKit walking frame and pan (W2, 26.4.10 / 26.4.11):** with the ARKit pose in effect the walking frame is forced to "arkit" after `setup`; the tracking pan comes from the ARKit yaw (`_arkit_pan_heading`, a port of `Stages.arkitPanHeading`).
- **P4 image motion (W2):** an ARKit-live run (`live.arkit_live_plan`) stores the source frame times only (`imageMotion` false; frames `grab()`bed, not converted); a re-run that reads image motion computes it once on demand (`collision.image_motion_pass`) and caches it.
- **P5 plane fit (W2, 26.4.14 / 26.4.2):** no fit with LiDAR in effect; none once the anchor is frozen (exact).
- **P6 pace (W2, 26.4.15):** fallback rate for a recording without a timings sidecar 3 -> 5 fps; the header `scheduler` is stored in the run doc (`timingsScheduler`).
- **P7 runner switches (W2):** `CausalRunner(arkit_walking, arkit_panning, plane_fit_with_lidar, anchored)` with the app's names and defaults; the Lab-only `runner` override group (`engine.core.config.RUNNER_KEYS`).
- **P9 replay tool (W3):** `lab/stages/phonerecord.py` (stage record reader) and `tools/ab/phone_replay.py` (replay on the phone's grids, diff per stage and frame, speech / tones against `live.jsonl`).
- **W5:** the Lab's LiDAR provider answers a frame with the time-weighted mean of the two records around it; the lens is the median K of the phone's pre-setup frames; the sensor cutoff follows the phone's rule (finish - rule-stage ms).
- **P8 (W4, W6):** L1.1 device config export reproduces the provisional v26.6.11 file; L1.5 and L1.6 below; **L1.3 golden corpus and L1.4 walk golden re-captured by W6** (9 cases + `walks/iphone0024-0-180.events.json`, `verify` bit-exact; see Results).
- **Not ported (known differences):** 26.4.13 (live video format, a no-op on the A14), 26.4.12 motion backpressure and the `EgoIncremental` runtime fallbacks (runtime-only; the replay diff shows them if they occur), the exact-only steps 26.4.1-3, 5, 7-9 (no value change).

**Measured facts:**
- **P1 (W1):** the anchored fast path equals the brute-force reference **bitwise** on the golden clips, on a 776 s run tiled from a clip, and on every 25th frame of 0066 (with a stand-in motion track); `refresh_ms` 2.5 ms p50, flat across the run, against 22 ms for the 30 s rebuild. The natural batch `dt` of a long run differs from the fixed one in the last bits (the phone's finding, 11 of 18 compares in the tiled run), which is why `dt` is fixed.
- **P4 (W2):** the motion pass on 0066, 0-60 s: reader time 6.98 s -> 2.72 s; times-only motion leaves nothing stale (output identical to full image motion on ARKit-live runs); the freeze skip is exact on the golden clips.
- **Fixtures (W6):** the equivalence and `iphone_rules` fixtures change only through P1 (headings / cadence) and P5 (`depthPitchDeg` / `depthCameraHeightUnits` null on LiDAR runs). Proof: with `anchored=False`, `plane_fit_with_lidar=True`, ARKit walking / pan off, the new code passes the OLD fixtures (equivalence quick + full, all `iphone_rules`); `anchored=False` alone fixes every `iphone_rules` test and leaves only the P5 null fields in the equivalence tier. Re-captured: 7 equivalence pipeline cases + `labapi-iphone` (`tools/equivalence.py capture`), `iphone_rules_snapshots.json` (16 of 21 windows changed), the constants of three rules tests; a note per fixture in `plans/v26.7.0.md` "Fixture re-captures".
- **L1.1:** the container export at labVersion v26.6.11 reproduces `common/config/device/hkm-v26.6.11.json` byte for byte, sha256 `eaed4ca267d65e251deaaa5125effad3c37ae786fc8d7331964d3546f48fcc89` (the app pins it). The v26.7.0 export differs from it in `labVersion` and `sha256` only (no other value; no `runner` key). Procedure: `docker compose -f tools/check.compose.yaml run --rm --no-deps --entrypoint python check tools/export_device_config.py` from `RnD/` after the VERSION bump (writes `common/config/device/hkm-v26.7.0.json`).
- **L1.5:** `tools/resize_vectors.py` re-run in the container (opencv 5.0.0, numpy 2.2.5; the committed vectors were made with opencv 5.1.0 / numpy 2.6.0): the inputs are byte-identical, the outputs are not (same NaN cells; portrait 825 of 8160 cells differ by at most 1 ulp, landscape 524 cells by at most 12 ulp, max abs 1.9e-6). The committed fixtures were not overwritten (the cv2 build moves the last bits; the Swift tests pin portrait to 1 ulp and landscape to 4e-6 absolute against the committed files, which stay the reference).
- **L1.6:** the Lab's seg grid for the portrait recording 0062 (960x1280) is 240x320 = Swift's `240 x round(240 * H / W)`, and the depth grid 120x68 (squashed): the phone's stage record of 0062 has seg `[320, 240]` and depth `[68, 120]` on all 2147 frames.

**Results (details and the gate table: `plans/v26.7.0.md` "Results"):**
- **Replay gate (full walks 0062, 0063, 0065, 0066):** the heading, the flow / ARKit pan, the IMU cadence series (`cad`), the lens and the horizon match the phone within the section 3 tolerance on 0063 and 0066 (warm starts); `walk_yaw`, `cadence` / `walk_cadence` and the `hcum` digest are beyond tolerance on many frames (0066: `walk_yaw` 1945 of 2192, `cadence` 153), which fits the estimated sensor cutoff (which ARKit poses and IMU samples a frame sees), and `ground_visible` follows the LiDAR ground fit. The LiDAR chain cannot match: `lidar.bin` keeps every 2nd depth frame (`CaptureFeedWorkflow.swift` `depthStride` 2) and the paced analysis always falls on the unsaved ones, so `detection.lid_scale` / `dmap` differ on every frame (the Lab now uses the mean of the two neighbouring records: median |delta `lid_scale`| 0.0057 -> 0.0027 on 0066, 0.0062 -> 0.0029 on 0063) and every downstream stage differs through it. Downstream rule-stage parity is proven by the golden corpus the app replays (L1.3).
- **Known differences:** (a) cold start (user, 2026-12-30: 0062 was the first run after the app was launched; the app was not restarted between runs): the live motion recorder starts with the live analysis, about 0.13 s after the first video frame, while the recording's telemetry IMU started 8 s earlier; the phone's heading origin and first cadence differ and a constant 0.46 deg heading offset follows. (b) 0065: cadence 3.082 against 3.078 at frame 0 and a 0.007 deg heading offset: the phone's live IMU history at setup differs from what the telemetry holds (warm run). (c) The sensor cutoff is estimated from the timings (finish - rule-stage ms). (d) Writer-dropped frames run on the previous grid (0063 frames 36-38, 0066 frame 118).
- **App-side proposal (Xcode prompt):** the stage record carries the analysed frame's LiDAR grid (float16 68x120 after the depth block, `lidar` shape + `lidarT` in the frame line) or the capture feed never skips the LiDAR record of an analysed frame; the timings header gets `imuStartT` (first IMU sample the live feed holds) and `lens {fx, fy, cx, cy, w, h}` + `lensFrames`; the timings frame line gets `ingestT`, `lastImuT`, `lastGyroT`, `lastGpsT`.
- **Golden corpus (L1.3) and walk golden (L1.4), W6:** re-captured at Lab code v26.7.0 (labVersion "v26.7.0" in every manifest; VERSION is still v26.6.11 until the bump) with the bundled `hkm-v26.6.11.json`, through `CausalRunner` with the phone's switches: the 6 cases of 0014 (re-run from their stored inputs, LiDAR inputs rebuilt with the Lab provider), `i0066-5fps-t0344-0356__lidar` (ARKit + LiDAR), `i0066-10fps-t0344-0356__lidar` (its 10 fps twin), `i0062-t0166-0178__lidar` (portrait), and `walks/iphone0024-0-180.events.json` (97 events). `parity_golden.py verify`: all 9 cases bit-exact. New in `parity_golden.py`: `--device-config`, `--prefix`, `--modes`, `--min-start`, `--window-start`, `--stage-stride`, subcommands `recapture` and `walk`; the corpus LiDAR input is the provider's answer per analysed frame (virtual records); `planes` are left out of the stored sensors. **Size 104 MB on disk (32 MB gzip), over the ~60 MB cap: needs a decision.** After the bump: export `hkm-v26.7.0.json`, then `recapture --device-config hkm-v26.7.0.json`.
- **Review impact:** `KEPT` of the review windows (the user's correct phrases still produced): review1 2 (unchanged), review2 9 -> 10, review3 6 -> 7, review4 5 -> 7, review5 8 -> 12: more survive; two phrases removed in review 3 are produced again (known issue).
- **L1.1 / L1.5 / L1.6:** above.

**Tests:** `tests/test_anchored_ego.py`, `tests/test_arkit_live_parity.py`, `tests/test_phone_replay.py`, `tests/anchored_walk_check.py` (the real-walk check); `tests/test_device_parity.py` (new config / runner manifest test, the stored-case xfail removed), the re-captured fixtures; `check.sh --full` result: 2853 passed, 5 skipped, 4 xfailed in 11 min; ruff, pyflakes, mypy --strict ok.

**Lab runs at v26.7.0 (2026-12-30, the phone's frame lists, default c1; `tools/ab/app_parity.py`):**

| walk | run | speech same or steps-only | tones Lab/app |
|---|---|---|---|
| 0062 (portrait, cold start) | bbee8d22237c | 54.4 % | 315/299 = 1.05 |
| 0063 | d9743df493ff | 60.6 % | 106/111 = 0.95 |
| 0065 | fa86c3e4f7c9 | 55.2 % | 98/84 = 1.17 |
| 0066 | bb77e163fbed | 38.5 % | 79/93 = 0.85 |

The v26.6.0 app-parity gate (speech >= 90 %, tones +-10 %) fails on every walk. Known issue, not a blocker (phone priority): the Lab run uses its own seg / depth inference and the recorded LiDAR, which never holds the phone's analysed samples (`depthStride` 2), so detection and every later stage diverge. The stage-level match is proven on the golden corpus instead. Exact walk parity needs the app-side records proposed above.

## v26.7.1 (2026-12-30): Lab follow-up of HKA26.5, phone-record fields and the "phone grids" run source (plan [`plans/v26.7.1.md`](plans/v26.7.1.md))

**Prompt:** the app's golden gate (HKA26.5 26.5.1) left two Lab-owned differences, and its recording now carries what the phone used (stage `lidar` block, timings `runner` line and `sensorCut`). Opus's plan: fix both, read the fields, add a run source that starts from the phone's grids.
- **ARKit poses are float32** (`simd_float4x4` recorded as shortest decimals): read as `np.float32`, widen. **`walkingFrame` totals** of anchored FOE runs come from the batch over the samples the run has seen at its end (`AnchoredEgo.walk_info`, the app's `EgoIncremental.walkInfo()`); t0003 267 / 55 / -2.9 / 1.78 = the app's. The whole-run batch over the whole motion track (266 / 58 / 2.92) was the first try and is not what the app reports.
- **Per-sensor cutoffs:** `SensorCuts` (imu / gps / ar / snap / rebuild) instead of one cutoff when the timings carry `sensorCut`; an old recording keeps the one-array estimate.
- **Phone grids:** the run's frames, seg, depth and LiDAR come from the stage record; the models never run (no GPU); the rest of the pipeline is the normal one, with the runner line's lens and switches. Chosen over a separate tool so that reviews, re-runs and `app_parity` work unchanged.
- **Recording list (user):** newest first by telemetry start, else mtime; recordings without the full app 26.5+ parity records (timings `runner` line + `lidar` key in the stage record) are greyed and not selectable; UI-level only, the API still accepts a run of them.
- **Decision (Opus to confirm):** `phone_replay` and the phone-grids run use the record's LiDAR grid by default although it is float16 (the phone's is float32): it is the phone's own frame, and the precision loss is the app's to fix (float32 in the record). `--lidar bin` gives the old estimate.
- **Known / possible issues:** the float16 LiDAR makes `lid_scale` differ by ~1e-4 on every frame, so a replay stays beyond tolerance from `detection` on (0067); `ego_sens.gps` differs from frame 34 on 0067 (GPS staleness on a lagging indoor fix); the phone-grids run keeps the stand-in grid of the nearest earlier frame for frames the writer dropped; the corpus `labVersion` is v26.7.1 while `VERSION` is v26.7.0 until the bump.


## 2026-12-31: walks 0068-0071 replayed (results in [`plans/v26.7.1.md`](plans/v26.7.1.md) "Results")
- **Finding:** on four real walks the Lab's ego chain equals the phone's to the last float bits; the exact replay is still blocked only by the float16 LiDAR grid in the stage record (app 26.5.5 has no float32 change yet) plus the phone's GPS staleness rule. No Lab code change; the float32 record stays owed by the app.
- **Known / possible issues:** Lab `egostate_pathchange` declaration lacks `dscale` / `gait_check` (phone declares them); 0069 portrait throttles x1.58 from 360 s (detection about 2x landscape).
