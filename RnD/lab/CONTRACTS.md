# HackEye Lab — contracts (v26.3.0 layout, current rules)

History, user feedback and the reasons behind each rule: see `../docs/DECISIONS.md`.

This is the **Lab-level contract and the index of the model READMEs**: what crosses a package boundary (coordinates, storage layout, recordings and proxy, settings, analysis runs, the collision config, the `hazards.json` / `events.json` formats, the REST API, review storage, version-scoped content, testing). It describes how things work **now**; where the code and this text disagree, fix whichever is wrong in the same commit.

**What the Lab is:** a web UI on the headless R&D box (reached over Tailscale) that lets you pick footage from `~/media/hackeye/`,
analyse a time range with the segmentation model, then play it back with overlays plus collision-warning audio
(speech and parking-sensor beeps), and review every notification.

**Versions:** `v<YY>.<major>.<minor>`; v26.1 = collision detection. `RnD/VERSION` holds the current one (§11).

**How this document is organised (v26.3.0).** v26.3.0 split the monolith into independent packages: the engine models `src/engine/<model>/` (the Lab logic of the old `src/collision.py` and the flat modules), the Lab backend packages `lab/{store,jobs,stages,features,api}` (`lab/server.py` is the composition root; the flat `lab/*.py` modules are forwarding facades) and the front-end directories `lab/static/js/{util,app,features/*}` (`state.js`, `bus.js`). The section numbers below are unchanged, because tests and docs cite them ("CONTRACTS 12.2", "§13", "14.1.1", "§15"). What one model decides (most of §7, §8.1 and the per-panel parts of §9) now lives in **that model's README**, under the section "Contract rules moved from `lab/CONTRACTS.md`", with the old text kept verbatim; the heading stays here with a one-line summary and a link. A rule is documented in exactly one place.

**Boundaries are enforced.** `src/engine/BOUNDARIES.toml` lists, per engine model, which packages and third-party libraries it may import (only `engine.pipeline` imports other models), which engine models each Lab package may import, and the import rules of the front end (`[js]`); `tests/test_module_boundaries.py` fails the suite on a violation. Moving-code and facade rules: `src/engine/README.md`.

**Index**

| Model / package | README | Responsibility |
|---|---|---|
| `engine.core` | [`src/engine/core/README.md`](../src/engine/core/README.md) | Shared types, constants, geometry, config / settings loaders, clock / pose / distance-fusion helpers. |
| `engine.infer` | [`src/engine/infer/README.md`](../src/engine/infer/README.md) | GPU model wrappers: segmentation (letterbox, class grid), depth models, residual flow. |
| `engine.detection` | [`src/engine/detection/README.md`](../src/engine/detection/README.md) | Items (connected components with contact point, distance, bearing, clock) from a class grid. |
| `engine.surface` | [`src/engine/surface/README.md`](../src/engine/surface/README.md) | Walking region, horizon, surface-change and crosswalk trackers. |
| `engine.gait` | [`src/engine/gait/README.md`](../src/engine/gait/README.md) | Gait-calibrated metric scale `k`; GPS speed scale. |
| `engine.depthscale` | [`src/engine/depthscale/README.md`](../src/engine/depthscale/README.md) | Metric scale of the depth map: per-frame / plane / initial anchors, gait level, item depth. |
| `engine.groundfuse` | [`src/engine/groundfuse/README.md`](../src/engine/groundfuse/README.md) | Ground-fusion estimators: horizon jitter and range-correction curve. |
| `engine.egosignals` | [`src/engine/egosignals/README.md`](../src/engine/egosignals/README.md) | IMU / phone telemetry, heading, cadence and stationary signals. |
| `engine.egostate` | [`src/engine/egostate/README.md`](../src/engine/egostate/README.md) | Ego speed from witnesses; path-change (turn) detector. |
| `engine.tracking` | [`src/engine/tracking/README.md`](../src/engine/tracking/README.md) | Frame-to-frame matching, track velocities, coasting of movers. |
| `engine.motion` | [`src/engine/motion/README.md`](../src/engine/motion/README.md) | Movers' own motion: robust ego speed, approach / recede / still / side states, own velocity. |
| `engine.memory` | [`src/engine/memory/README.md`](../src/engine/memory/README.md) | Dead-reckoned pose and object permanence. |
| `engine.worldmap` | [`src/engine/worldmap/README.md`](../src/engine/worldmap/README.md) | Fused bird's-eye world map, face / edge test, static-map source, blocked-ahead. |
| `engine.worldtracks` | [`src/engine/worldtracks/README.md`](../src/engine/worldtracks/README.md) | Kalman world tracks (shadow mode). |
| `engine.reference` | [`src/engine/reference/README.md`](../src/engine/reference/README.md) | v26.4.0 offline reference (Lab only, no effect on speech): pinhole rectification, ground-plane scale, window chaining, hindsight map, pose / map / depth scores, top-down render. Job `lab/jobs/reference.py`, stage `lab/stages/reference.py`, API `/api/runs/{id}/reference`, files `runs/<id>/reference/`, config `common/config/reference.json`. v26.4.1: gait check (`gait.py`, `metrics.pose.gait`), reference library `HACKEYE_REFERENCE_DIR` (`/media/reference`, rw mount; a finished build is copied there, `review.json` kept) and `/api/references` (list with flags `gps`/`gait`/`anchor`, `{rec}/png`, `{rec}/review` GET/PUT); reviews export adds `referenceReviews` when any exist. |
| `engine.student` | [`src/engine/student/README.md`](../src/engine/student/README.md) | v26.4.2 perception student; v26.4.3: selectable in Lab runs (seg model `Student-*.pt`, depth `student` / `student-plane`, `engine.infer.student`; the Lab default is M-1280 + `hkm` since v26.5.21): one network, the app's seg backbone + head and a metric depth head; dataset / train / evaluate / Core ML export in HackEye-Models `learned/student/` (one-off `docker run`, data in `~/media/hackeye-models/learned/student/`); release `Student-HackEye26.4.2-48-736-int8.mlpackage` (tracked in the HackEye-Models repo, `models/`) + `.pt` (local), mounted at `/hackeye-models`. Boundary `[models.student]`. |
| `engine.position` | [`src/engine/position/README.md`](../src/engine/position/README.md) | v26.4.4: the causal fused pose filter (gyro, walking speed, standstill, GPS) and the learned walking speed; `ego.poseSource`. |
| `engine.roles` | [`src/engine/roles/README.md`](../src/engine/roles/README.md) | Role, urgency, collision and proximity flags of an item. |
| `engine.speech` | [`src/engine/speech/README.md`](../src/engine/speech/README.md) | Phrases and when they are said (policy, text, context, walls, movers). |
| `engine.sounds` | [`src/engine/sounds/README.md`](../src/engine/sounds/README.md) | Sound kinds / profile, collision beeps, proximity chirp, crosswalk tones. |
| `engine.output` | [`src/engine/output/README.md`](../src/engine/output/README.md) | The per-item `hazards.json` dict, outlines, lane polygon, region rows. |
| `engine.pipeline` | [`src/engine/pipeline/README.md`](../src/engine/pipeline/README.md) | The frame pipeline: `run_collision` as setup, 24 stages, finish; the only package that imports other models. |
| engine rules | [`src/engine/README.md`](../src/engine/README.md) | Moving-code rules, facade rules, typing, determinism checklist; import rules in `src/engine/BOUNDARIES.toml`. |
| `lab.store` | [`lab/store/README.md`](store/README.md) | Run docs, collision docs, request validation / run id, recordings scan and settings, model list, `JobContext`. |
| `lab.jobs` | [`lab/jobs/README.md`](jobs/README.md) | FIFO run queue, GPU worker, collision re-run job, proxy builder, version watcher. |
| `lab.stages` | [`lab/stages/README.md`](stages/README.md) | Model cache, frame reader, inference job, collision pass, world-map pass. |
| `lab.features` | [`lab/features/README.md`](features/README.md) | Reviews, notes, issues, sound profile, display mapping, A/B compare. |
| `lab.api` | [`lab/api/README.md`](api/README.md) | The REST routers; `lab/server.py` is the composition root. |
| front end (layout) | [`lab/static/js/README.md`](static/js/README.md) | Front-end layout, imports, bus event table, page layout (CONTRACTS §9). |
| js `library` | [`lab/static/js/features/library/README.md`](static/js/features/library/README.md) | Recordings list, proxy build, URL hash. |
| js `settings` | [`lab/static/js/features/settings/README.md`](static/js/features/settings/README.md) | Per-recording settings form, config overrides. |
| js `runs` | [`lab/static/js/features/runs/README.md`](static/js/features/runs/README.md) | Run list, analyse / follow / cancel, run badge. |
| js `collisions` | [`lab/static/js/features/collisions/README.md`](static/js/features/collisions/README.md) | Collision re-run job, rows, A/B compare. |
| js `transport` | [`lab/static/js/features/transport/README.md`](static/js/features/transport/README.md) | Playhead and player controls. |
| js `overlay` | [`lab/static/js/features/overlay/README.md`](static/js/features/overlay/README.md) | Video overlay layers and HUD. |
| js `hazards` | [`lab/static/js/features/hazards/README.md`](static/js/features/hazards/README.md) | Windowed hazards loader. |
| js `audio` | [`lab/static/js/features/audio/README.md`](static/js/features/audio/README.md) | Speech / tone playback. |
| js `sounds` | [`lab/static/js/features/sounds/README.md`](static/js/features/sounds/README.md) | Sound tuner. |
| js `worldmap` | [`lab/static/js/features/worldmap/README.md`](static/js/features/worldmap/README.md) | World-map panel. |
| js `timeline` | [`lab/static/js/features/timeline/README.md`](static/js/features/timeline/README.md) | Event timeline strip. |
| js `reviews` | [`lab/static/js/features/reviews/README.md`](static/js/features/reviews/README.md) | Review panel and add form / auto-fill (§9.1, §9.2). |
| js `classes` | [`lab/static/js/features/classes/README.md`](static/js/features/classes/README.md) | Classes & safety levels panel (§9.3). |
| js `issues` | [`lab/static/js/features/issues/README.md`](static/js/features/issues/README.md) | Open issues panel (§9.5). |
| js `notes` | [`lab/static/js/features/notes/README.md`](static/js/features/notes/README.md) | Notes panel (§9.4). |

**Contents:** 1 Coordinates · 2 Paths and storage · 3 Recordings and proxy · 4 Per-recording settings · 5 Analysis runs ·
6 Collision config · 7 Collision logic · 8 REST API · 9 Frontend · 10 Reviews · 11 Version-scoped Lab content · 12 Testing

---

## 1. Coordinates

Every position exchanged between backend, collision logic and frontend is **normalised to the original video frame**:
`x, y ∈ [0, 1]`, top-left origin, `x = col / W`, `y = row / H`.

The stored class grid has the letterbox padding **cropped off** and is resized (nearest-neighbour) so it maps 1:1 onto the
frame. There is no letterbox math outside `lab/stages/inference.py`.

**1a. Analysis window (v26.1.15 follow-up).** A run looks at the whole frame (landscape) or at a portrait window of it. Even then the stored grids, masks, depth maps, `hazards.json` and every position stay in **full-frame** coordinates at the same cell size (240 columns across the whole source): the window is a column range `[c0, c0+cols)` of the full grid and the cells outside it hold the class id **255 (`NO_DATA`)**, a transparent, never-surface, never-item cell (depth maps are NaN there). So bearings, clock, focal length, principal point, seed box and horizon are always those of the source lens ("real directions"), and the lane stays straight ahead. A full-frame run has no 255 cells and is byte-identical to before.

## 2. Paths and storage

`LAB_DIR` = env `HACKEYE_LAB_DIR`, default `/debug/lab` (host `HackEye/debug/lab`, gitignored).

```
LAB_DIR/
  .lab-version                   version marker (§11)
  proxies/<recId>.mp4            browser proxy (§3)
  proxies/<recId>.json           {"status","progress","error"} while building / after a failed build
  recordings/<recId>.json        per-recording settings (§4)
  sensors/<recId>.npz            v26.2.11: the recording's device telemetry (the phone's telemetry: gyro, accel, GPS, attitude; §7.17), built on the first collision pass that needs it (~1 s a clip); kept across version wipes like proxies/
  runs/<runId>/run.json          run metadata + status (§5)
  runs/<runId>/grids.npz         class grids (§5)
  runs/<runId>/motion.npz        ego-motion track at full source fps (§5)
  runs/<runId>/masks/<i>.png     overlay masks, i = 0..frameCount-1 (§5)
  runs/<runId>/depth.npz         metric depth maps 120×68, only for depth runs (§5)
  runs/<runId>/lidar_score.json  v26.5.0, only when the recording has LiDAR and the run has depth (§8 GET /api/runs/{id}/lidar); v26.5.4: the NEWEST collision run's score
  runs/<runId>/audit/<cid>.json  v26.5.6: cache of GET /api/runs/{id}/collisions/{cid}/audit ({sig, audit}; sig = [VERSION, hazards.json / events.json / LiDAR file as [mtime_ns, size]]); created on the first request, dropped when the collision run is deleted, never written into the collision directory
  runs/<runId>/collisions/<cid>/lidar_score.json  v26.5.4: that collision run's own score (refreshed by every collision re-run)
  runs/<runId>/collisions/<cid>/hazards.json | events.json | worldmap.npz | birdseye.npz (v26.4.5, optional) | collision.json
                                 one collision run `c<n>` of the analysis run (§5.1): collision output (§7.15), world map (§8.1), its settings / overrides / label
  reviews/<recId>.json           notification reviews / ground truth (§10)
  decision/Decision-<stamp>.pt | decision.json | job.json   v26.4.8: the decision head's Retrain output (§8 `/api/decision`); NOT wiped by a version change (the weights are not run data)
  display/<mapping file>.json    saved Lab view: class→level/show and level colour/opacity overrides (§9.3); survives version wipes
  notes.json                     the user's freeform notes: reviews, remarks, fix requests (§9.4); survives version wipes
  notes.prev.json                the notes before the last save (one backup generation)
  issues-state.json              the user's close / reopen / comment per issue id (§9.5); survives version wipes
  .ultralytics/                  YOLO_CONFIG_DIR
```

- Media is read from `/media` (env `HACKEYE_MEDIA_DIR`), read-only. On the host it is `~/media/hackeye/` (compose env `HACKEYE_MEDIA_HOST_DIR`), outside the repo. Video extensions: `.mp4 .mov .m4v .mkv .avi`.
- Models: `/models/*.pt` and `/hackeye-models/*HackEye*.pt` (v26.4.10: names starting `BirdsEye-`, `Tracks-`, `Decision-`, `Steps-` are the other learned models of HackEye-Models, not segmentation models, and are never listed; `Yolo*-sem-*` and `Student-*` are) (env `HACKEYE_MODELS_DIR`, `HACKEYE_RELEASES_DIR`). The default
  model is the `*HackEye*` release with the newest `HackEye<YYYYMMDD>` in its name (undated names rank last).
- Common config is under `find_common_dir()/config`.
- JSON files are written atomically (temp file + rename).

## 3. Recordings and proxy  (`lab/store/recordings.py`)

**Folder recordings (v26.5.0, rule 4):** a recording may be a folder `<media>/<name>/` (or `<media>/iphone/<name>/`; a folder named `iphone`
without a video of its own is a container) holding `<name>.<video>` + `<name>.telemetry.jsonl` [+ `<name>.lidar.bin`]; id = the folder name,
one chapter. The telemetry header (first line; `K` of the first frame line) gives device, mount, lens, `segment`. A folder with several
videos and none named like it is skipped; a telemetry file whose first line is no header counts as no telemetry (`source: "video"`).
A loose video file at the top level is its own recording, id = file stem (a `<stem>.telemetry.jsonl` beside it makes it an app recording). `source` is `android` for a v2 Android recording (v26.5.5, below), `meta` for
`camera.deviceType == "metaGlasses"` / `-meta-<n>` names (VFR ~7 fps, analysed as CFR for now: known issue).
**Parts (rule 5):** parts of one Start..Stop share `segment.session`; each part is its own recording; `prevId` / `nextId` are the library
ids of the neighbours (null when absent), `total` = the larger of the parts found and the highest part number, `partial` when the
referenced previous part is not in the library.
**Settings from the header (rule 3, `get_settings`):** `cameraLocation` / `cameraSide` / `userHeightM` from `mount`; `hfovDeg` = 2 atan(w / 2 fx) of
the first frame's `K` (else the scaled `lensCalibration`, else `camera.fieldOfViewDeg` of a landscape file) and `projection` rectilinear
(iPhone); `orientation` portrait for a native portrait file. A stored null (user height, location) or projection `auto` means "not
chosen" and the header value shows; any other stored value wins. `GET .../settings` adds `fromRecording: [keys]` (only when non-empty) =
keys whose value equals the header's; the form labels them "from recording". `profiles.camera_window`: a source with w < h is always the
full frame (no 9:16 crop in portrait orientation).
**Sensors:** `sensors_for` dispatches on `source`: `iphone` / `meta` -> `engine.egosignals.iphone.extract(telemetry)` (cache key = telemetry
path, size, mtime and the extractor's mtime); any other source has no sensors (None). Non-array extras (`source`, `imu`, `lens`, ...) are cached as one JSON string.
**Android (v26.5.5, spec v2):** `source: "android"` = header `platform == "android"`, an `android` spec string, or a `-android-<n>` name (checked
after `meta`; a v1 file has no platform = `iphone`). Folders `<media>/android/<name>/` work like `iphone/`. The depth file is
`<stem>.lidar.bin` (iOS) else `<stem>.depth.bin` (Android; same `HELIDAR1` container, header `sensor` = `tof` / `arcore`); the record key stays
`lidar`. `header.depth.enabled` (v2) or `header.lidar.enabled` (v1) switches it off. `sensors_for` for `android` -> `engine.egosignals.mobile.extract`
(Android reader; cache key prefix `android|` + `android.py` mtime); header defaults give `projection: rectilinear` as for the iPhone. No Lab UI
change beyond the source value.
The collision stage records rule 1 in `collision.json` `resolved.egoSources` ({source, body: "host", tilt: "host" | "image"}) for a
sensors dict with `imu.host`.

**Chapters and GoPro (v26.6.2):** a recording is one video file (`chapters` keeps one entry; the array shape is kept for the readers).
**Only phone recordings are supported:** no `GOPR` / `GP` chapter grouping, no GPMF telemetry, no `source: "gopro"`; production always runs a
camera feed through the phone (phone IMU, phone telemetry, pinhole `K`). A loose video without telemetry is just a plain video
(`source: "video"`, no sensors). Unreadable files are skipped (logged). Recordings are sorted by id.

```jsonc
// GET /api/recordings returns a list of these
{
  "id": "Chest-left-iphone-0014",
  "name": "Chest-left-iphone-0014",  // the header's name, else the id
  "chapters": [{"file": "/media/Chest-left-iphone-0014/Chest-left-iphone-0014.mov", "start": 0.0, "duration": 532.1, "frames": 12760}],
  "duration": 532.1,                 // seconds
  "width": 3840, "height": 2160, "fps": 23.976,
  "inputSizes": {"544p": [960, 544], "576p": [1024, 576], ...},   // model input [w, h] per offered resolution (§ run request); options that would upscale are omitted
  "inputSizesPortrait": {"544p": [544, 960], ...},                // the same for the portrait window (§5 Orientation)
  "nameHints": {"cameraLocation": "chest", "cameraSide": "center"},  // from a name <Location>-<side>-<nnnn> (or -iphone- / -meta-<nnnn>), else {}
  // v26.5.0 (every recording has these keys; null / {} when not applicable):
  "source": "iphone",                // "iphone" | "meta" | "android" (v26.5.5) (a HackEye app recording: telemetry header) | "video" (no telemetry)
  "device": null,                    // header device.marketing (or model), e.g. "iPhone 12 Pro Max"
  "telemetry": null, "lidar": null,  // paths of <name>.telemetry.jsonl / <name>.lidar.bin; lidar null when absent or header lidar.enabled false
  "platform": null, "depthSensor": null,  // v26.5.6, phone recordings only: "ios" | "android"; header depth.sensor (tof / arcore / ...) or null
  "startUtc": null,                  // header start.utc
  "timings": null, "live": null,     // v26.5.22 (HKA26.2 L2): paths of <name>.timings.jsonl / <name>.live.jsonl next to the video (a single-video recording), null when absent; a file check only, never parsed in the listing
  "orientationNative": "landscape",  // "portrait" when height > width (the file is upright as the phone was held)
  "segment": null,                   // header segment + links: {"session","part","previous","count","total","prevId","nextId","partial"}
  "headerDefaults": {},              // the settings the header fixes: cameraLocation, cameraSide, userHeightM, hfovDeg, projection, orientation
  "proxy": {"status": "missing|building|ready|error", "progress": 0.0, "error": null}
}
```

- **App sidecars (v26.5.22, HKA26.2 L2; `common/docs/device-parity.md` §4):** the live workflow's `<name>.timings.jsonl` and `<name>.live.jsonl` sit next to the part's video (one pair per part; the parts are the recordings linked through the telemetry header's `segment`, so each part has its own refs and its own `firstFrameHostT`). `timings` / `live` are the file paths or null. An ARKit recording (header `depth.sensor = "arkit"`, `common/docs/device-parity.md` §5) shows `depthSensor: "arkit"`; it needs no other field (header only). The library line adds `ARKit` and `app live + timings` for them. `engine.egosignals.iphone.extract` adds, **only when the telemetry has `arpose` / `plane` lines**, `arpose_t` (video seconds, = host `t` - `firstFrameHostT`), `arpose` ((N, 4, 4) camera-to-world, row-major: the file's 16 column-major floats transposed), `arpose_tracking` (int8 index into `("normal", "limited", "notAvailable")`, -1 unknown) and `planes` (the plane lines, `t` in video seconds, a JSON extra of the sensors cache); the output of a non-ARKit recording is unchanged, and no pass reads these keys yet (the app records the pose but does not use it).
- Width, height, fps and frame count come from `cv2.VideoCapture` properties (header only, no decode), cached per
  (path, mtime, size). **Chapter duration = `frames / fps`** (not the container duration), so the analysis reader can
  address a frame by index and land on the same `t` the proxy plays at.
- **Proxy:**
  - ffmpeg concat demuxer over the chapters, `-map 0:v:0 -map 0:a:0?`, `-vf scale=960:-2 -c:v libx264 -preset veryfast -crf 23 -g <round(fps)> -c:a aac -b:a 96k -movflags +faststart`.
  - Built in a background thread; progress is parsed from ffmpeg `-progress pipe:1` (`out_time_ms`, microseconds) over the total duration (capped at 0.999 until done).
  - Written to `<recId>.mp4.part` and renamed when done; a failed build removes the `.part` and reports `status: "error"` with the message.
  - A service restart during a build leaves no live build: status falls back to `missing`.
  - **Recording time `t` equals proxy time `t`.**
- `recording_frame_at(rec, t)` maps a recording time to (chapter file, time within that chapter); times past the end clamp to the last chapter's end.

## 4. Per-recording settings  (`LAB_DIR/recordings/<recId>.json`)

```jsonc
{
  "mount": "chest",            // a label (collision.json defaultCamera.mount); v26.6.2: the presets are gone, a sent value is ignored
  "hfovDeg": null,             // v26.6.3: read-only. The device's lens only (header hfov from K); a sent value is checked and ignored
  "cameraHeightM": null,       // null = the mount preset's cameraHeightM
  "stepLengthM": null,         // null = the prior step length (collision.json ego.priorStepLengthM, 0.70 m)
  "projection": "auto",        // a fixed label since v26.6.3: auto | rectilinear (the lens is always a pinhole; "fisheye" is a 422)
  "distanceSource": "depth",   // ground | depth (§7.3a); without depth.npz depth behaves as ground
  "userHeightM": null,         // the user's full height; null = collision.json body.defaultUserHeightM (1.78)
  "cameraLocation": null,      // waist | chest | eye | head | hand (body.cameraLocations); null = the legacy `mount` preset
  "cameraSide": "center",      // left | center | right
  "orientation": "landscape",  // landscape | portrait (§5 Orientation)
  "objectDistance": "depth",    // v26.2.3: depth | ground-contact | ground+depth (§7.3b); default = collision.json distance.objectDistance
  "useHorizon": true           // v26.2.3: false = no ground ray in any distance / map projection (§7.3b); default = distance.useHorizon
}
```

- Missing file = the defaults (`mount` = `defaultCamera.mount`, the rest null; **v26.1.15 follow-up:** `cameraLocation` and `cameraSide` default from a recording name `<Location>-<side>-<nnnn>` (`Chest-center-0004` → chest, center) when that location is in `body.cameraLocations`; `orientation` = `landscape`; a saved file wins, and `PUT {}` still resets to center / null). Unknown keys in a stored file (e.g. an old `corridor`) are ignored on read and dropped on write.
- `PUT` validates (422 otherwise) and stores:
  - `mount` is ignored (v26.6.2: always `defaultCamera.mount`, a label); the mount of a phone recording is its header's `mount` (location / side / user height), applied through `cameraLocation` / `cameraSide` / `userHeightM`
  - `hfovDeg` null or a number in [10, 180), then **ignored** (v26.6.3: the field of view comes only from the device's lens: header hfov / frame K; there is no manual override and no default). A recording without lens info (`headerDefaults` has no `hfovDeg`) answers `resolved.lensMissing: true` and is **rejected with 422** by `POST /api/runs` and `POST /api/runs/{id}/collision` ("This recording carries no lens information ..."). **v26.6.4: the same for a recording without an IMU** (`sensors_for` gives no gyroscope / accelerometer with >= 200 / 100 samples): `resolved.imuMissing: true`, 422 "This recording carries no IMU ..." (a phone always has one; the flow-only pass is gone)
  - `cameraHeightM` null or a number in [0.5, 2.5]
  - `stepLengthM` null or a number in [0.3, 2.0]
  - `userHeightM` null or a number in [1.0, 2.3]; `cameraLocation` null or a key of `body.cameraLocations`; `sex` and `stepSize` keys are ignored (v26.5.14: gender dropped by the A/B, step size dropped by the user; never 422, never stored, dropped on write; header `mount.sex` / `mount.stepSize` ignored); `cameraSide` one of `left | center | right` (missing = `center`); `orientation` one of `landscape | portrait` (missing = `landscape`)
  - `projection` one of `auto | rectilinear` (missing = `auto`; **v26.6.3: `"fisheye"` is a 422**, the lens is always a pinhole and the key is a fixed label that answers and the parity corpus still carry); `distanceSource` one of `ground | depth` (missing = `depth`); `objectDistance` one of `depth | ground-contact | ground+depth` (missing = the config default `depth`); `useHorizon` a JSON boolean (missing = the config default `true`; 422 otherwise)
- **Body settings** (production asks the user once; camera, mounting height and angle are unknown): with a `cameraLocation`, camera height = `heightRatio × userHeightM + heightOffsetM` (waist 0.58, chest 0.72, eye 0.94, head 1.0 + 0.05 m), step length = `stepLengthRatio` (0.415) `× userHeightM`, horizon default from the location, and the side gives a lateral offset (`sideOffsetM`: 0.15 m waist/chest, 0.07 m eye/head; left −, right +). `cameraHeightM` / `stepLengthM` stay as explicit overrides. **v26.5.5 mobile prior:** `cameraLocations.chest.heightRatioMobile` 0.79 (LiDAR 1.41 m / 1.78 m) replaces `heightRatio` for a mobile rig (host IMU) WITHOUT LiDAR (`mobile_height_prior`; a LiDAR run keeps its measured height, and a typed `cameraHeightM` keeps its value; the default camera is a prior only). Without a location the legacy `mount` preset applies (offset 0). The Lab saves these on change.
- **v26.5.14 calibration = height only:** the user answers only height (+ camera location / side). Gender (asked in v26.5.12) was dropped by the A/B vs the default LiDAR collision run (no improvement, statistically zero, [`plans/v26.5.14.md`](../docs/plans/v26.5.14.md)); step size (Short / Medium / Long, v26.5.12) was dropped by the user ("simple, calculated from height"). **v26.5.15 (Note 1):** the Collision settings form asks only what the user alone can give: height, camera side, camera location; HFOV, lens and mount left the form (header / lens K, else defaults; the API still takes them, and the form sends the stored values back); `#bodyHint` shows the resolved lens + HFOV with the derived camera height, step, horizon and side offset read-only. The method switches stay. The form has no camera-height or step-length fields (`cameraHeightM` / `stepLengthM` stay hidden API overrides, cleared with `PUT null`). Camera height = `body.cameraLocations[loc].heightRatio × userHeightM + heightOffsetM` (waist 0.58, chest 0.72 (mobile prior `heightRatioMobile` 0.79), eye 0.94, head 1.0 + 0.05 m, `hand` 0.65 = a phone held out to walk with, just above elbow height ≈ 0.63·H); step prior = `body.stepRatio` (0.415) `× userHeightM` (= the v26.5.11 values, 0 drift); a GPS-measured step still replaces it. `resolved` gains `stepRatio`. **Default height (v26.5.14):** the phone defaults `userHeightM` to `common/config/stature.json` `countries[<device region, ISO alpha-2>].heightM` (NCD-RisC eLife 2016, 1996 cohort, mean of men and women; `world` 1.654 m without a region); the Lab default stays 1.78 m (the one user).
- Step length: a step measured from GPS (>= 60 s of good moving GPS, `ego.stepLength`) replaces the prior; a typed `stepLengthM` still wins. Steps are `distance / stepLength` (§7.7).
- **GPS speed source (v26.6.6, `ego.gps.speedFrom`):** `"doppler"` (default) = the receiver's speed (a phone's reads ~10 % below the ARKit truth: speed / ARKit 0.88-0.95); `"position"` = the trailing chord speed of the gated positions (`imu.gps_position_speed`): at fix k, the median over the gated fixes j with `positionMinSpanS` (3 s) <= t_k - t_j <= `positionWindowS` (8 s) of `hypot(p_k - p_j) / (t_k - t_j)`, chords shorter than `minChordM` (6 m) dropped (NaN when none); a fix is gated by `minFix` / `maxDop` and `hAcc` (`gps_dop * 5`) <= `maxHaccM` (10 m). Trailing only (causal; the same series on a growing recording). It feeds `gps_step_length` (the GPS step) and `series.gps_at` -> `ego.sensors.gps.speedMps` -> `GpsSpeedScale`. The key ships selectable and the default stays `"doppler"`: the rule review of the change failed the Opus decision rule (WORSE 14 of 117 changed rows = 12 % > 10 %), [`plans/v26.6.6.md`](../docs/plans/v26.6.6.md).
- The Lab saves the settings before starting an analysis and before every collision re-run, so the post-inference collision pass always uses the stored settings.

## 5. Analysis runs  (`lab/stages/`, `lab/jobs/`; flat `lab/analysis.py` is a forwarding facade)

**Request:** `{"recording": "4927", "start": 60.0, "end": 120.0, "model": "/hackeye-models/Yolo26m-sem-HackEye26.1-48-1280.pt", "profile": "default", "fps": 6.0}`, plus the optional execution option `"device": "gpu" | "cpu"`, and `"orientation": "landscape" | "portrait"` with `"side": "left" | "center" | "right"`

- **Orientation and window** (v26.1.15 follow-up; `profiles.camera_window`): `landscape` (default) analyses the **full frame** exactly as before, whatever the side (the largest 16:9 window of a 16:9 source is the frame; the side then only moves the lane through the collision settings; alternative the user may revisit: a shifted full-size window with black padding). `portrait` analyses the **largest 9:16 window, full height**, `w = h·9/16` (4K 1215×2160, 2.7K 855×1520), placed by `side`: `left` x0 = 0, `center` x0 = (W−w)/2, `right` x0 = W−w. The window is scaled **evenly** (never stretched, never upscaled) with `short_side_spec` on the window (736p: 4K / 2.7K landscape 1280×736, portrait 736×1280); the only padding is the stride alignment, which the existing letterbox crop removes, so no vertical or extra padding exists. `side` is missing = the recording's saved Camera side. **Identity:** `orientation` and `side` enter the normalised request (hence the run id) **only for `portrait`**, so every landscape request and id is unchanged. Resolution that would need upscaling the window → 422. A portrait run's collision pass uses the run's own `side` (lane offset, window) instead of the recording's current one.

- `profile` ∈ `544p | 576p | 608p | 640p | 672p | 704p | 736p` (the inference **resolution** the UI offers) or the legacy `default | production | half | quarter` (accepted, not offered; missing = `default`). Stored as given (it is part of the run id). Passed to `profiles.resolve_input_spec(src_w, src_h, profile_or_None, None, None)`, `default` → `None`. The collision grid stays `GRID_W` = 240 wide regardless.
- **`Np` geometry** (`profiles.short_side_spec`): N is the padded **short side** of the model input; the aspect is the recording's native one and both input dimensions are multiples of 32. Landscape: content width `w` = the largest multiple of 32, `32 ≤ w ≤ src_w`, with `align32(round(src_h·w/src_w)) ≤ N`; content height `h = round(src_h·w/src_w)`; input `(w, align32(h))`. Portrait: the same with the axes swapped. Never upscaled: if N cannot be reached from the source's pixels, the request is a 422 (`RunError` with the reason) and the option is absent from the recording's `inputSizes`. For 1920×1080 (identical for 3840×2160):

  | profile | content | model input |
  |---|---|---|
  | 544p | 960×540 | 960×544 |
  | 576p | 1024×576 | 1024×576 |
  | 608p | 1056×594 | 1056×608 |
  | 640p | 1120×630 | 1120×640 |
  | 672p | 1184×666 | 1184×672 |
  | 704p | 1248×702 | 1248×704 |
  | 736p | 1280×720 | 1280×736 |

  A 1080×1920 portrait source gives the transposed sizes (544p → 544×960).
- `depth` ∈ `none | da3-small | da3-base | unidepth-v2-s | student | student-plane | hkm` (missing = `none`, 422 otherwise, including the removed `da3-metric-large`, and since v26.5.21 the removed `da2-metric-outdoor-small`, `hkm-depth`, `hkm-depth-plane`: the message names the successor; the request is not aliased). The UI default (and `tools/auto_analyse.sh`) is `hkm`. A STORED run that names `hkm-depth` / `hkm-depth-plane` is read as `hkm` by the collision pass (profile and anchor: `lab.store.constants.canonical_depth`); a stored DA2 run keeps its stored anchor and runs with the base config values (no profile). Stored in the normalised request (and so in the run id) **only when not `none`**, so ids of depth-less requests are unchanged.
- **Frame list** (v26.5.22; `lab.store.requests._frame_times`, `lab.stages.inference`): instead of a fixed rate, the request may name the exact frames to analyse, as `"frameTimes": [seconds, ...]` (video clock, the same clock as the stored `t`) **or** `"frameTimesFrom": "<file name>"` (not both: 422). The file is read from the recording's folder: `<name>.timings.jsonl` (the app's workflow-timings sidecar, `common/docs/device-parity.md` §4.1: the `frame` lines' `frameT` host times minus `video.firstFrameHostT` of the telemetry header) or a `*.json` list of seconds; a name with a path, an unreadable or malformed file is 422. The list is sorted, de-duplicated, rounded to 1 µs and must lie inside `0 .. duration` (1 to 200 000 values, finite; else 422). With a list, `start` / `end` / `fps` of the body are ignored and stored as derived values: `start` = first time, `end` = last time + one source frame (clamped to the duration), `fps` = the observed mean rate (6.0 for one time). The normalised request carries `frameTimes` (and `frameTimesFrom` when a sidecar gave them), so the run id depends on the list; **requests without a list are unchanged (same request, same id)**. **Default schedule (v26.6.0, phone precedence):** a request with none of `frameTimes` / `frameTimesFrom` / `fps` resolves to the recording's phone timings sidecar (`frameTimesFrom = <name>.timings.jsonl`, single-video recordings with a `timings` file, §3) and otherwise to `fps` 5.0 (`constants.FALLBACK_FPS`; v26.7.0, the phone's static pace of HKA26.4 26.4.15; 3.0 at v26.6.11, 6.0 before); an unusable sidecar falls back to 5 fps. The `scheduler` of the sidecar's header ("free", "paced-5fps", ...) is stored in the run doc as `timingsScheduler` (v26.7.0). The auto request normalises to exactly the request of an explicit `frameTimesFrom` (same id, reused); explicit `fps` requests keep their v26.5 form and id. The UI's fps box is empty by default (placeholder "auto (phone frames / 5)"), and `tools/auto_analyse.sh` posts no fps. A sidecar run also stores `runs/<id>/sensor_cutoff.npz` (`t`, `cutoff`): per analysed frame the video time the phone's analysis of that frame started, `t_finish − totalMs/1000 − firstFrameHostT` (the max when two listed times collapse onto one source frame), which the collision pass hands to the engine as `sensor_cutoff_t` (§7.3p); it is not hashed. Per listed time the pass takes the **nearest source frame** (as the fixed-rate pass does); the stored `t` is that frame's exact time; two listed times that land on the same source frame give one analysed frame. `keyframeEvery`, depth and the collision pass work as for a fixed-rate run.
- `device` (missing/null = `gpu`; anything else → 422 `device must be one of ['gpu', 'cpu']`) says where the run executes. It is **not** part of the normalised request or the run id, so an identical finished run is reused whatever device is asked and existing ids are unchanged. A new run records it as the top-level run-doc field `"device"`; a reused run keeps the device it was recorded with; run docs without the field mean `gpu`.
- **Default model** offered by `GET /api/models`: `Yolo26m-sem-HackEye26.1-48-1280.pt` (`lab.store.constants.DEFAULT_MODEL`, env `HACKEYE_LAB_DEFAULT_MODEL`); if missing, the newest app release: versioned names (`…HackEye<ver>-…`) by version, then legacy dated names (`…HackEye<YYYYMMDD>…`). Dataset-creation models (`…-Vistas124-HackEye-…`) are listed but are never the fallback while an app release exists. The UI's default resolution is `736p`.
- `end` is clamped to the recording duration (the clamped value is stored and hashed). Must satisfy `0 ≤ start < end` and `0 < fps ≤ 60`. `model` must be one of `GET /api/models`. Violations → 422.
- **`runId`** = first 12 hex chars of sha1 over the canonical JSON (sorted keys, compact) of the normalised request **plus `"analysisVersion": 3`**, followed by `|<model file mtime>`. A finished run with the same id is reused.
- **`analysisVersion`** is 3: the run has an ego-motion track (`motion.npz`) that also carries `resid`, the residual image flow (§5, ego-motion track). 2 had no `resid`. `run.json` and the review annotations record it.

**One run per recording.** While any run of the **same recording** is `queued` or `running`, `POST /api/runs` returns
**409** `{"detail": "Analysis already running for <rec> (run <id>, <pct>%)"}`. An identical request returns that in-flight run
instead; an identical request for a done run returns the cached run with the response-only marker `"reused": true` (not stored in `run.json`). `"force": true` in the body re-runs a done / cancelled / failed run from scratch under the same id (partial outputs removed as on cancel, the recording's reviews untouched, the requested `device` used); a queued/running run is returned as is (no double run). Other recordings queue as usual (FIFO, one GPU job at a
time). A run.json left `queued/running` by a crashed process (no live entry) is redone. While a version cleanup is in progress
(§11) every submission is refused with 409.

**Reference job (v26.4.0).** One GPU reference job at a time (`POST /api/runs/{id}/reference`, run `done` with `c1`). While it runs, `POST /api/runs` and `POST /api/runs/{id}/collision` return **409**; it is itself refused with 409 while an analysis run or a collision job is active. Details: `src/engine/reference/README.md`.

**Reference library (v26.4.1).** On `done` the stage copies `reference/`, `run.json` and the c1 `collision.json` into `<HACKEYE_REFERENCE_DIR>/<recording>/` (default `/media/reference`, host `~/media/hackeye/reference`; it survives VERSION wipes), replacing the earlier copy but keeping `review.json`; a copy failure is logged and never fails the build. `GET /api/references` lists every copy with `flags` (`gps`: `gpsRatio` outside 0.9–1.1; `gait`: `gait.ok` false; `anchor`: anchored < windows − 1). `PUT /api/references/{rec}/review` `{verdict: good|usable|bad|null, badRanges: [[s, e]], note}` → 422 on an unknown verdict, start ≥ end or a range outside the reference. Front end: the References section (`js/features/references/`). **Score against the library (v26.4.3).** `GET /api/runs/{id}/reference/score?cid=` (CPU, no model; `cid` defaults to the latest usable collision run) scores the run against `<library>/<recording>/reference/` with the build's own score code (`lab.stages.reference.score_against_library`) and returns `{recording, runId, cid, referenceRunId, depthKind, metrics: {pose: {labVsRef}, map, depth, depthRange}}`, also written to `runs/<id>/reference-score.json`; **404** without a library reference or for an unknown `cid`, **422** when the run has no usable collision run. Only keyframes inside the run's `[start, end]` count; kinds / movers come from the run's own class grids; the run's `depth.npz` is compared to the reference ray range as stored (`kind` absent = z-depth as the build does, `range` = exact); `depthKind` reports it. `depthRange` is the same score with a z-depth map multiplied by the secant of each depth cell's source ray (equidistant lens of the reference: its `srcW/srcH/hfovDeg`, the grid spanning the full source frame) so it is compared as ray range; for a range map it equals `depth`. Both blocks carry `biasMedian` per band (signed median of (est - ref) / ref); the build's `metrics.depth` does not. Tool: `docker exec rnd-lab-1 python /rnd/tools/reference_score.py <run-id> ... [--cid c2]`.

**Per sampled frame** (times `start + k/fps`, `k = 0 … ceil((end − start)·fps) − 1`, i.e. `< end`; decoded sequentially,
crossing chapter boundaries; the stored `t` is the exact time of the source frame used):
1. BGR→RGB, then `letterbox_with_meta(rgb, spec.dst_w, spec.dst_h)`.
2. `SegmentationModel.predict_class_grid(...)` (it hands the RGB array to Ultralytics as BGR via `models.to_ultralytics`, because `predict()` assumes numpy input is BGR), then `grid_from_semantic_mask(class_ids, meta)`.
3. **Crop the padding:** keep rows `[round(pad_y), round(pad_y + src_h·scale))` and the matching columns. Resize nearest-neighbour to `GRID_W = 240` × `GRID_H = round(240·src_h/src_w)`, `uint8`.
4. Write `masks/<i>.png`: an RGBA image at grid size; pixel colour = `SAFETY_LEVELS[level]["color"]` with alpha 255; safety level 0 (ignored) is fully transparent.

**Depth pass** (only when the request has `depth`):
- Models (`src/engine/infer/depth/`, `DepthModel(device, variant).predict(rgb) -> (map, units)`; only mobile-viable sizes; licences in `THIRD_PARTY_LICENSES.md`):

  | Variant | Model | Units | Call |
  |---|---|---|---|
  | `da3-small`, `da3-base` | Depth Anything 3 Small / Base (Apache-2.0) | `relative` z-depth (larger = farther, one unknown scale); anchor `per-frame` | `model.inference([rgb], process_res=504)` (280×504 for 16:9) |
  | `unidepth-v2-s` | UniDepth v2 ViT-S (CC BY-NC 4.0) | `metric` m; anchor `none` | `UniDepthV2.infer(rgb)` **without intrinsics**: it estimates the camera itself (production cameras are unknown); the estimate is logged once per run |
  | `student`, `student-plane` | the perception student (`engine.infer.student`, `/hackeye-models/Student-HackEye26.4.2-48-736.pt`, weights `HACKEYE_STUDENT_WEIGHTS`; base architecture `HACKEYE_STUDENT_BASE`, default the M-1280 checkpoint) | `metric` m **ray range** (`kind` `range`, below); anchor `none` (`student`) or `plane` (`student-plane`) | the depth head of the same forward as the seg logits, on the **letterboxed** run input (not the un-letterboxed frame), cropped to the letterbox content |

  | `hkm` (**default**, v26.5.21; v26.5.19 `hkm-depth` / `hkm-depth-plane`) | HKM26.1 phone depth student (`engine.infer.depth.hkm`; weights `HACKEYE_HKM_DEPTH_WEIGHTS`, default `/hackeye-models/Depth-HKM26.1.6-fastvit-640x352.pt`; code `learned/depth/student.py` of the repo mount `HACKEYE_MODELS_REPO`) | `metric` m, **planar z** (no `kind` field); anchor `plane-lidar` (7.3o) | on the **un-letterboxed RGB frame** (the portrait window crop for a portrait run), with `fx` / `fy` of the frame, the camera height and the pitch: metres = `exp(net) * f / 300`, `f` = mean focal length of the 640x352 (352x640) network input (`predict(rgb, fx=, fy=, height_m=, pitch_deg=)`; the kwargs are optional and ignored by every other variant). Per frame (`lab.stages.depthcond.HkmCamera`): `fx, fy` = the telemetry's per-frame `K` nearest in time (else the median `lens`, else a pinhole from the hfov), `height_m` = the recording's camera height (phone: `heightRatioMobile` x user height), `pitch_deg` = minus the engine's gravity pitch at `t + mobileTimeOffsetS` (down = +). Request field `depthCond` ∈ `imu` (default, omitted from the stored request and the run id) `| zeros` (`hkm` only, stored when `zeros`): pitch 0 deg, the model's no-IMU input (the engine has no no-IMU pitch estimate before depth exists). The Lab default since v26.5.21 (7.3o). **Known limit (v26.5.19, history):** the old `hkm-depth-plane` on a rig WITHOUT LiDAR ran through the DA2-tuned `distance.planeTrack` and scaled the metric map by ~4; `hkm` has no plane step without a LiDAR. |

  Weights in host `~/models/{depth-anything,unidepth}/…`, mounted at `/base-models` (root overridable with `HACKEYE_DEPTH_MODEL_ROOT`); one variant cached, loaded on first use, released with the segmentation model. Metric Large is no longer offered.
- Per sampled frame, on the **un-letterboxed RGB frame** (true RGB).
- Resized to **120×68** (`INTER_AREA`), float16 → `depth.npz` (`depth` (N, 68, 120), `t` (N,), `units`), aligned 1:1 with `grids.npz`. Relative maps: non-finite / ≤ 0 → nan (floor 1e-3). Metric maps: clipped to [0.1, 200] m. `run.json` gets `"depth"` (variant or `"none"`), `"depthUnits"` and `"depthMsPerFrame"`. Older runs' `depth.npz` without `units` are metric metres. Optional field `kind` (string): `"range"` = metres along the camera ray (the student variants), absent = planar z-depth (every other variant and every older run). The collision pass converts a `range` file on load with `engine.student.labels.range_to_z`: `z = range / sqrt(1 + x² + y²)`, `(x, y)` the equidistant-lens ray of each cell's source-pixel centre for the source size and the **resolved** `hfovDeg` of that collision run (NaN stays NaN; cells beyond 89° off axis become NaN); `depth.npz` itself keeps the range. A student seg model (a `Student-*.pt` file with `state` and `depthWidth`, listed like any model) behind the same interface as the YOLO models gives seg and depth from **one forward** per frame (`depthMsPerFrame` 0); with a YOLO seg model the student runs once more on the same letterboxed frame, for depth only.

**Ego-motion track:**
- For **every source frame** from the first sampled frame up to (not including) `end` — all ~24 fps, not only the sampled ones — convert to grayscale at 160×90 (`cv2.resize`, `INTER_AREA`, float32).
- `(sx, sy), _ = cv2.phaseCorrelate(prev, cur, hanning)`; store `dx = sx/160`, `dy = sy/90`: the image-content shift between consecutive frames, normalised to frame size. The first frame gets `dx = dy = 0`. The track continues across chapter boundaries.
- **Sign:** `dx > 0` = content moved right = the camera turned left. `dy > 0` = content moved down = the camera moved up.
- Skipped frames are decoded with `grab()` and `retrieve()`d only for this track; full-resolution conversion and inference happen only for sampled frames.
- **`resid`** (v26.1.11, `src/engine/infer/egoflow/`, the "is the user standing still" signal): per source frame, the Farneback dense flow (`cv2.calcOpticalFlowFarneback(prev, cur, None, 0.5, 3, 15, 3, 5, 1.2, 0)`) between the 160×90 uint8 gray frame and the one **6 source frames (0.25 s) earlier**; over the textured pixels of the earlier frame (Sobel magnitude > 40; fewer than 300 of them = no verdict) the median magnitude of the flow **after subtracting its median** (the global shift: pan, tilt, bob), in px of the 160×90 frame. NaN for the first 6 frames and for bland frames (sky, plain wall, glare). Walking expands the picture and adds parallax (4929: median 2.7 px, 5–95 % 0.9–4.7); standing leaves the scene rigid, whatever the body does (308–346 s: median 0.12 px, 5–95 % 0.05–0.47).
- Output `motion.npz`: `t` float64 (M,) recording seconds, `dx` float32 (M,), `dy` float32 (M,), `resid` float32 (M,) (v26.1.11; absent in older runs: the collision logic then never sees a stationary user), `foe` float32 (M,) (v26.5.3: the horizontal focus of expansion of each frame pair as a fraction of the width, nan = no verdict; absent in runs made before v26.5.3 (`tools/foe_check.py augment` adds it); `analysisVersion` stays 3: an old run just has no FOE walking frame).

**`grids.npz`:** `grids` uint8 (N, GRID_H, GRID_W), `t` float64 (N,) recording seconds, `index` int32 (N,).

**`run.json`:**
```jsonc
{
  "id": "a1b2c3d4e5f6", "request": {...as above, normalised...}, "analysisVersion": 3,
  "status": "queued|running|done|error|cancelled", "progress": 0.0, "error": null,
  "createdAt": "2026-10-16T12:00:00Z", "finishedAt": null,
  "frameCount": 360, "motionFrames": 1439, "gridW": 240, "gridH": 135,
  "srcW": 1920, "srcH": 1080,
  "orientation": "landscape", "side": "center",   // side of a landscape run = the last one its lane offset was computed for
  "window": {"x0": 0, "y0": 0, "w": 1920, "h": 1080},   // analysed window, source pixels (the full frame for landscape)
  "gridWindow": null,                               // portrait: {"c0": 82, "cols": 76} on the 240-column grid
  "inputSpec": {"w": 960, "h": 544, "description": "..."},
  "modelName": "Yolo26m-sem-HackEye26.1-48-1280.pt",
  "classNames": ["animal", "barrier", ...],     // from the model, in id order
  "msPerFrame": 123.4, "seekSeconds": 0.3,
  "collisionVersion": "v26.1.13",                 // version of the last collision pass (the latest collision run's)
  "collisions": ["c1", "c2"], "collisionSeq": 2   // v26.2.8: the collision runs in creation order; the last id ever handed out (§5.1)
}
```

- After inference the runner immediately does a collision pass (§7) with the recording's current settings, then sets `done`. If the collision pass fails, it is logged and the run is still `done` (without hazards/events).
- `motion` is loaded from `motion.npz` when present (`t`, `dx`, `dy`, and `resid` / `foe` if the file has them), else `None` (then ego estimates and the world memory are unavailable).
- `depth` is loaded from `depth.npz` when present, else `None`.
- `POST /api/runs/{id}/collision` makes a **new collision run** (§5.1) from `grids.npz` + `motion.npz` (+ `depth.npz`) with the recording's **current** settings (and optional config overrides); the analysis outputs are not touched. Since v26.2.10 it is a background job (§5.1 Job).

**5.1 Collision runs (v26.2.8).** A collision run is one collision result of an analysis run, shown as `<runId> · c<n>`; the user compares behaviours and results of several configurations of one analysis.
- **Ids:** `c1`, `c2`, ... sequential per analysis run, **never reused** (`collisionSeq` in `run.json`; a deleted or failed id stays burnt). Every re-run makes a new id, even with identical settings. The analysis job makes `c1` (collision pass, then its world map). The latest (last of `collisions`) is the default wherever no id is named. A forced re-analysis of a run starts clean (its `collisions/` folder is removed with the other outputs). A run without `collisions` has no collision run (the Lab says so).
- **Storage:** `runs/<runId>/collisions/<cid>/` = `hazards.json`, `events.json`, `worldmap.npz` and `collision.json`: `{"id", "runId", "createdAt", "collisionVersion", "worldmapVersion", "settings" (the stored recording settings used, as `GET .../settings` stores them), "resolved" (`hazards.json.settings` plus `distanceSource`, `projection`), "overrides" ({} when none), "label" (user text, <= 60 chars, default ""), "elapsedSeconds", "counts": {"speech", "beeps"}}`. Nothing collision-related is written at the run's top level.
- **`birdseye.npz` (v26.4.5, optional):** the bird's-eye refiner's layer of that collision run, written by `lab.stages.birdseye.birdseye_pass` after the world-map pass when the weights exist (`HACKEYE_BIRDSEYE_WEIGHTS`, default `/hackeye-models/BirdsEye-HackEye26.4.5-736.pt`; none = no file, no error). One entry per world-map frame, same index and order as `worldmap.npz`: `kind` `(N, 200, 200)` uint8 (255 unknown / 1 surface / 2 object, the coding of the reference score), `pObject` and `pKnown` `(N, 200, 200)` uint8 (255 x probability), `t` `(N,)`, `weights` (file name). Causal (frame i reads world-map frames <= i only, `engine.birdseye.stack_frames`). The layer is shown and scored (`metrics.mapRefined` of `score_against_library`: the same band rows as `metrics.map`, present only when the file exists and has one frame per world-map frame); **no collision, speech or beep rule reads it**.
- **Learned world tracks (v26.4.6, `worldTracks.model`):** `rule` (default) is the constant-velocity filter of v26.2.9 / v26.2.11 and writes exactly what it wrote before (no new key in `hazards.json`, `worldTracksSettings` without the keys below). `learned` replaces the re-identification (a learned pair probability instead of the chi-square gate + class cost) and the path (a predicted path instead of constant velocity) and needs the weights file; without it the run falls back to `rule` and says why (`worldTracksSettings.fallback`, log line, `modelActive: "rule"`). Keys of the `worldTracks` group, all optional: `model` `"rule"` | `"learned"` (default `"rule"`; any other value raises an error when the run starts), `learnedWeights` (default `/hackeye-models/Tracks-HackEye26.4.6.pt`, the Lab mounts HackEye-Models `models/` read-only at `/hackeye-models`; the environment variable `HACKEYE_TRACKS_WEIGHTS` overrides it, the tests point it at nothing), `assocMinP` (0 = the threshold stored in the weights, chosen on the validation recordings), `assocPreGateChi2` (0 = the value stored in the weights; the loose Mahalanobis^2 gate of the candidate pairs). In `learned` mode `worldTracksSettings` also carries `modelActive` (`learned` | `rule`) and `fallback` (null | the reason), and every `worldTracks` row gains **`predPath`**: `null` (a dropped track) or three points `{"s": 1.0 | 2.0 | 3.0, "fwd", "right", "sigmaM"}` = where the item itself will be after `s` seconds in the ego frame of this frame (m; the user's own motion is not in it) with the 1-sigma radius of that guess. `cpaM`, `cpaS`, `ttcS` and `onCourse` of a row with a `predPath` are computed on the piecewise-linear path through those points (continued with its last segment to `horizonS`) against the user walking straight ahead at the pose speed; the rest of the row (id, position, velocity, state, `innovM`, ...) is the filter's. No speech or beep rule reads `predPath`. **Events are not byte-identical between the modes** (v26.4.6 S3): predictive speech (`speech.predictive`, on by default) reads the world tracks' velocities (`_predict_velocities`), and the learned association changes which track an item belongs to, so a few phrases and beeps shift (Chest-center-0004 0-454 s: 3 of 661 events; Head-center-0001 0-532 s: 1 phrase of 186). `rule` is 0 drift. Weights: `Tracks-HackEye26.4.6.pt` (HackEye-Models `models/`), a numpy archive (pickle-free) written by `learned/tracking/train.py` of HackEye-Models, read by `engine.worldtracks.learned`; cost on the CPU in `src/engine/worldtracks/README.md`.

- **Learned decision (v26.4.8, `decision.model`):** `rule` (default) is the rules' beep / speech decision of `roles.assign_role` and writes exactly what it wrote before (no new key in `hazards.json`). `learned` lets a small network (`engine.decision`, numpy) decide **`collision` (the beep) and `speak` (the item may be announced) of every item whose rule role is `danger`**, after `assign_role` and its mutes (end of the roles stage); the role, the urgency, the phrase text, the timing and the policy stay the rules'. Items of any other role are never touched, so the learned head can drop or add a beep / announcement among the rules' dangers but cannot create a new danger. Keys of the `decision` group: `model` `"rule"` | `"learned"` (default `"rule"`; any other value raises an error when the run starts), `weights` (default `/hackeye-models/Decision-HackEye26.4.8.pt`; the environment variable `HACKEYE_DECISION_WEIGHTS` overrides it, the tests point it at nothing, HackEye-Models `learned/decision/fold_eval.py` points it at a fold's weights), `thresholds` `{"beep", "speak"}` (0 = the thresholds stored in the weights, chosen on the validation recordings and the review rows the weights trained on). Without a readable weights file the run falls back to `rule` and says why. In `learned` mode `hazards.json` gains `decisionSettings` (`model`, `weights`, `thresholds`, `modelActive` `learned` | `rule`, `fallback` null | the reason, `weightsFile`). The head reads the item's hazards entry, the ego speed / stationary flag, the item's world track of the previous frame and the number of frames its track was seen (`src/engine/decision/README.md`). Retrain (`POST /api/decision/retrain`, §8) never activates a file: set `decision.weights` to the new path.
- **Config overrides:** `POST /api/runs/{id}/collision` takes an optional body `{"overrides": {"collision": {"distance.itemLens": "off", ...}, "worldmap": {"gapCloseM": 0, ...}}, "label"?}`: dotted keys into `collision.json` / `worldmap.json`. Each key must exist in the loaded config, be a leaf (not a section) and keep its JSON type (number, bool, string, list); otherwise **422** naming the key, and no id is made. They are applied to in-memory copies for this pass only, and reach both the collision pass's online map (`run_collision(worldmap_config=...)`) and `worldmap_pass`; a later map rebuild of that collision run re-applies its stored `overrides`. The shipped configs are never mutated. v26.2.11: `collisions.PENDING_KEYS` lists the keys the Lab's controls send (`source.mode`, `speech.predictive.enabled`, `ego.headingSource`, `horizon.source`, `ego.cadenceSource`): while the config lacks one it is accepted (and created in the in-memory copy) when its value is an allowed one; once the config has it the normal type checks apply and the value must still be one of the allowed ones (422 otherwise). `collision.json` and `hazards.json` `settings` carry `objectDistanceEffective` (`groundfuse.resolved_mode`; also in `GET .../settings` `resolved`).
- **Reading:** every endpoint that reads a collision output (`events.json`, `hazards.json`, `hazards`, `frame`, every `/worldmap` endpoint, `POST /worldmap`) takes an optional query `collision=<cid>`; missing = the latest; unknown id, or a run with none, **404**. Server caches (hazards LRU, world-map cache) are keyed by `(runId, cid)`.
- **Runner switches (v26.7.0, Lab-only A/B):** the overrides body takes a third group `"runner": {"arkit_walking", "arkit_panning", "plane_fit_with_lidar", "anchored"}` (bool values; any other key or type is **422**). They are the switches of `CausalRunner` (the app's `LiveRunner` has `arkitWalking` / `arkitPanning` / `planeFitWithLidar`; defaults true / true / false / true = the phone's) and are passed to `run_collision(runner=...)`; they are **not** config keys and not part of the device config, so the app needs no new keys. The whole-run path ignores them. **Image motion on demand:** an ARKit-live run (`engine.pipeline.live.arkit_live_plan`: causal setup, ARKit pose in effect, walking frame and pan from it) never reads `dx` / `dy` / `resid` / `foe`, so its inference pass stores `motion.npz` with the source frame times only (those four NaN, `imageMotion` false; source frames are only `grab()`bed). A re-run whose config / switches read the image motion first runs a motion-only pass (`lab.stages.collision.image_motion_pass`, no models, progress 0-0.1 of the job) and caches the full track (`imageMotion` true). `motion.npz` without `imageMotion` is a full track. `run.json` gains `timingsScheduler` (the `scheduler` of the phone's timings header, e.g. "paced-5fps") when the run took a sidecar.
- **Compare:** `GET /api/runs/{id}/collisions/compare?a=<cid>&b=<cid>` -> `{"a", "b", "settings": [{"key", "a", "b"}], "counts": {"a", "b"}, "events": {"same": n, "changed": [{"t", "type", "a", "b"}], "onlyA": [...], "onlyB": [...]}}`. `settings` lists every differing dotted key of `settings.*`, `resolved.*` and `overrides.*`. Events are speech and beeps (tones left out). Greedy, nearest first, each event used once: same type and same text (beeps: same `kind` and `clock`) within **1.0 s** = same; else same type within 1.0 s with a different text = changed; the rest are only-A / only-B. Each listed event has `t`, `type`, `text` (beeps also `kind`, `clock`).
- **Job (v26.2.10):** `POST /api/runs/{id}/collision` returns at once with the new collision doc in `"status": "running"` and runs the collision pass, then the world map, in a background thread (pure numpy; never the GPU queue). `collision.json` gains `status` (`running` | `done` | `cancelled` | `error`), `progress` (0-1: the collision pass's frame loop is 0-0.4, the map pass 0.4-1.0) and `error` (null, or the message). The id is allocated and registered at the start, so the row exists while it runs; `GET .../collisions` reports the live `progress`. A `running` doc with no live job (the service died) reads as `error` (`interrupted`). Overrides are validated before the job starts (422, no id burnt). **One collision job at a time per Lab, and never together with an analysis:** a second job, or a re-run while an analysis is queued / running, is **409**; an analysis submitted during a job is refused (`RunConflict`, 409). `POST /api/runs/{id}/collisions/{cid}/cancel` sets the job's flag (checked between frames in both passes), waits up to 10 s and returns `{"cancelled": cid, "collisions": [...]}`: the cancelled directory is removed, the id leaves `collisions` and stays burnt (`collisionSeq`); 409 if that collision is not running; 404 unknown. A version wipe / `cancel_all` also cancels the job. The default (no `collision=`) never resolves to a collision that is not `done`; deleting a running one is 409 (cancel it); an `error` row can always be deleted. The analysis job's own collision pass stays synchronous (its `collision.json` is written `done`).
- **Delete:** `DELETE /api/runs/{id}/collisions/{cid}` removes the folder and the id from `collisions`; **409** for a running one (cancel first) and for one that reviews (verdicts or notes) reference (the message says how many), unless `?withReviews=true`: then those reviews are deleted with it (v26.5.8 follow-up; the UI asks a second time, naming the count). The only collision run of a run can be deleted (v26.5.8 follow-up): the run keeps its analysis with `collisions: []`, collision endpoints answer 404 "This run has no collision run" (the world map / bird's-eye GETs `{"exists": false}`), and a re-run takes the next id (ids are never reused).

**Cancellation:** `POST /api/runs/{id}/cancel`.
- A queued run is removed from the queue; a running one has a per-run cancel flag that the worker checks between frames. The run ends as `status: "cancelled"` and its partial outputs (`masks/`, `grids.npz`, `motion.npz`, `depth.npz`, `collisions/`) are removed; `run.json` stays.
- The reply waits up to 3 s for the end state and returns the run doc; 409 if the run is not queued/running; 404 if unknown.
- Cancelled and error runs are listed but cannot be played. Re-POSTing the same request starts it fresh.

**GPU:** one worker thread, FIFO queue. A `gpu` run (the default) calls `gpu_guard.assert_torch_cuda()` at job start; with no CUDA it fails as ever. A `cpu` run happens only when the request asks for it (never as a fallback): the models load on `torch.device("cpu")` and `torch.set_num_threads(HACKEYE_LAB_CPU_THREADS)` is applied (default `max(1, cpu_count - 2)`). One segmentation model (keyed by path + device) and one depth model (variant + device) are cached; asking for another device reloads. Models are released after `HACKEYE_LAB_IDLE_SECONDS` (default 300) without work, so the service holds no VRAM while idle.

### 5.2 Device parity kit  (`tools/export_device_config.py`, `tools/parity_golden.py`; v26.5.22)

The iOS app runs the Lab's default workflow live; `common/docs/device-parity.md` is the contract and these two tools write what it promises. Both run inside the rnd image from `RnD/` and are strict-checked (ruff, mypy --strict).

- **Frozen device config:** `docker compose run --rm --entrypoint python rnd tools/export_device_config.py [--lab-version v26.5.22]` writes `common/config/device/hkm-v<version>.json` (default version: `RnD/VERSION`): `spec`, `labVersion`, `depthProfile` `hkm`, `collision` (= `collision.load_config()` merged with `apply_depth_profile(cfg, "hkm", {})`, i.e. exactly the config `collision_pass` hands the engine for a default `hkm` run with no overrides), `worldmap` (`worldmap.load_config()`), `sounds` (the resolved tone table incl. the Lab display overrides in `LAB_DIR/display/sounds.json`, plus the overrides and the ranges), `inference` (`seg`: model, 736p inputs, grid, resample, the 48 class names in model order; `depth`: model, inputs, grid, `exp(net)*f/300`, storage, the cond vector with its constants from `HkmCamera`; `motion`: the 160x90 phase-correlation and Farneback parameters) and `sha256` = sha256 of the canonical JSON (`sort_keys`, compact separators, `ensure_ascii=False`) of every other key. The file is written in the natural key order of the loaders (a Python replay keeps it); the hash does not depend on the order. The same input gives byte-identical output. A new Lab version that the app adopts gets its own file; a changed config without a new file name changes the hash (`parity_golden.py verify` reports the drift).
- **Golden corpus:** `tools/parity_golden.py capture` cuts the densest speech + beep windows out of the first 450 s of a default `hkm` run of `Chest-left-iphone-0014` (default run `657a75ff3253`), stores every input of the collision pass per window and mode (`lidar`, `nolidar` = `depth.lidar.mode` `off`), runs the pass in a spawned CPU worker with the determinism setup of `tools/equivalence.py`, and dumps what every stage wrote (`Stage.writes`, wrapped around `Stage.fn`), `events.json` and `hazards.json` in the canonical form of the contract (`common/fixtures/parity/README.md` lists the layout, the canonical encoding and the deviations). `capture --full-out DIR` also writes the full 0-450 s replay (inputs, events, hazards; no stage dumps) outside git; `capture --check-lab` replays the whole Lab run from the stored inputs and requires `events.json` / `hazards.json` to equal the Lab's own `collisions/c1`. `verify [--case NAME] [--dir DIR]` re-runs the stored inputs in a fresh worker and requires every dumped file to match byte for byte (and the device config hash to match the code): the determinism proof, in `tests/test_device_parity.py` for the shortest case.

## 6. Collision config  (`common/config/collision.json`, version `v26.2.3`)

Class names are the 48-class HackEye mapping's (`safety_mapping_hackeye48.json`). Names missing from a model's `class_names` are skipped (logged once). All distances are metres, times seconds, "steps" are walking steps (§7.7).

**Top level**

| Key | Default | Meaning |
|---|---|---|
| `version` | `"v26.1.16"` | Written into `hazards.json`, `events.json` and `run.json.collisionVersion`. |
| `defaultCamera` | `{mount: "chest", horizon: 0.45, cameraHeightM: 1.30}` | v26.6.2: the one default camera (replaces `defaultMount` / `mountPresets`): used only when no `cameraLocation` / `userHeightM` is known (a plain video, synthetic tests); `mount` is a label in the output. A phone recording carries its mount in the telemetry header. |
| `minComponentFraction` | `0.0004` | Minimum size of an item component, as a fraction of the grid area (about 13 px at 240×135). |
| `personSplit` | `{"enabled": true, "classes": ["person", "rider"], "personWidthM": 0.55, "splitWidthFactor": 1.4, "splitDepthJumpM": 0.6, "minPieceM": 0.25, "valleyRows": 2, "valleyFrac": 0.08}` | v26.2.10 (§7.4): people that touch are separate items. `enabled: false` = one item per connected component as before. |
| `spokenLabels` | see below | Class name → spoken word. Unlisted classes are spoken as the class name with `-` replaced by a space. |
| `contextSpeak` | `["obstacle","building"]` | Spoken labels (after `spokenLabels`/`parkedLabels`) that may be announced as context. Other context items keep the role `context` (overlay) but stay silent. **Vehicles and parked cars are not in it** (v26.1.11): a vehicle is only ever spoken as a danger. |
| `parkedLabels` | `{"vehicle": "parked car"}` | Label for a moving-group item measured stationary. |

Mount presets: `chest` (horizon 0.45, camera height 1.30 m), `head` ("Head / helmet", 0.40, 1.65 m), `handheld` (0.50, 1.10 m).

Spoken labels: pole→pole, sign→sign, traffic-light→traffic light, traffic-light pedestrians→pedestrian light, traffic-sign→traffic sign, sidewalk-obstacle / barrier / barrier fence / barrier guard-rail / barrier wall→**obstacle**, divider→divider, nature vegetation→vegetation, building→building, person→person, rider→cyclist, vehicle→vehicle, animal→animal, curb→curb, crosswalk→crosswalk, object pothole→pothole, utility-cover→manhole. (Only labels in `contextSpeak` are ever spoken as context, so "wall", "fence" and "vegetation" are never announced.)

**`geometry`**

| Key | Default | Meaning |
|---|---|---|
| `defaultStepLengthM` | `0.70` | Fallback step length only if `ego.priorStepLengthM` is missing; also the Lab's placeholder text. |
| `laneHalfWidthM` | `0.60` | Danger lane: `abs(lateral) ≤` this. |
| `dangerConeFromM` | `4.0` | v26.5.8 follow-up (no bump): the danger lane's half width at distance `d` ahead is `laneHalfWidthM × max(1, d / dangerConeFromM)`: ±0.6 m up to 4 m, then a constant angle (±8.5°, spoken 11:45-12:15; ±1.0 m at 6.7 m). Applies to the image lane mask, the drawn `lane` polygon (6 vertices once it widens) and the map corridor of the face/edge judgment only; `beepLateralM`, `movingLaneHalfWidthM`, world tracks, `blocked_ahead` and the hold keep their own widths. `null` / `0` = the old fixed lane. |
| `maxRangeM` | `30.0` | Items whose contact point is farther (or at/above the horizon) are dropped. |
| `horizonEma` | `0.05` | Smoothing weight of the horizon per reference interval (`perception.refFrameS` 0.33 s); a frame `dt` seconds after the last one weighs `1 - (1 - a) ** (dt / refFrameS)` (v26.6.11). |
| `horizonMaxStep` | `0.004` | The horizon moves at most this much (normalised y) per reference interval (scaled by `dt / refFrameS`, v26.6.11). |
| `horizonValidRange` | `[0.25, 0.75]` | Raw horizon estimates outside this are rejected (preset used). The phone's absolute horizon (§7.3h) is not clamped. |
| `minRegionRows` | `12` | Minimum valid region rows per side to fit a boundary line. |

**`surfaces`**

| Key | Default | Meaning |
|---|---|---|
| `groups` | `pedestrian` ("sidewalk": flat sidewalk, flat pedestrian-area, flat traffic-island), `bikeLane` ("bike lane": flat bike-lane), `road` ("road": flat road, flat road-shoulder, flat service-lane, flat driveway, parking), `rail` ("rail track": flat rail-track) | Surface groups: label + classes. |
| `inside` | crosswalk, curb, lane-line-dashed, continuous solid, marking-other, discrete stop-line, symbol bicycle, utility-cover, object pothole, void ground | Classes allowed inside the walking region besides the seed group's classes. |
| `seedBox` | `[0.40, 0.90, 0.60, 1.00]` | x0, y0, x1, y1: the majority surface class here picks the group. |
| `debounceSeconds` | `3.0` | Context and the start summary wait this long for a first adopted surface, no longer. |
| `minPersistSeconds` | `8.0` | A new surface must run uninterrupted this long, and the window must span at least this long. |
| `windowSeconds` | `10.0` | Sliding window for the surface majority. |
| `majority` | `0.7` | Share of the window's frames the new surface must hold. |
| `announceFirstSurface` | `false` | The first surface of a run is adopted silently. |
| `requireCrossingEvidence` | `true` | A change needs a curb/crosswalk that passed under the user. |
| `passUnderRows` | `6` | Bottom grid rows that count as "under the feet". |
| `passUnderGoneSeconds` | `1.5` | The curb/crosswalk track must be gone this soon after being under the feet. |
| `passUnderMinWidth` | `0.15` | Minimum bbox width (normalised) of that curb/crosswalk. |
| `evidenceLookbackSeconds` / `evidenceLeadSeconds` | `3.0` / `2.0` | Evidence counts if it happened no earlier than 3 s before the new surface's stretch began (flickers of up to 1.5 s bridged) and no later than 2 s after: a crossing causes the change, it does not merely coincide with a model that has read the other surface for seconds. |
| `announceGroups` | `["road","rail"]` | A change into or out of one of these is spoken; all other changes are silent. |

**`classes`**

| Key | Default | Meaning |
|---|---|---|
| `static` | pole, sign, traffic-light, traffic-light pedestrians, traffic-sign, sidewalk-obstacle, barrier, barrier fence, barrier guard-rail, divider, barrier wall, nature vegetation, building | Static obstacles. |
| `moving` | person, rider, vehicle, animal | Potential movers. |
| `feature` | curb, crosswalk, object pothole | Ground features. |
| `people` | person, rider, animal | Movers that are never treated as stationary (§7.8). |
| `thin` | pole, traffic-light, traffic-light pedestrians, traffic-sign, sign | Easy-to-miss objects, announced as a "poles" notice (§7.10). |
| `landmark` | crosswalk | Features announced once as a location marker. |

**`roles`**

| Key | Default | Meaning |
|---|---|---|
| `dangerSteps` | `10` | Static/vehicle danger needs `steps ≤` this. Also the far end of the drawn danger lane. |
| `finalSteps` | `3` | A collision-course danger at or within this many steps has urgency `final`. |
| `featureSteps` | `10` | Lane-crossing features (curb, pothole) need `steps ≤` this. |
| `contextMaxDistanceM` | `25.0` | Context only within this distance. |
| `contextMinAreaFraction` | `0.003` | Context needs a component at least this fraction of the grid. |
| `contextMaxSteps` | `8` | Context only within this many steps. |
| `contextMaxLateralM` / `contextNearSteps` / `contextNearLateralM` | `2.5` / `3.0` / `3.0` | Context only within this sideways distance (v26.1.13: 3.0 → 2.5, review 6), except right under us: within `contextNearSteps` the older `contextNearLateralM` still counts. The very first start summary admits any lateral. |
| `featureMinLaneCover` | `0.2` | A feature must cover this share of the lane's width at its contact row. |
| `alongPathRatio` | `0.5` | Near/far distance ratio of an item's base below which it "runs along the path". |
| `courseSource` | `"image"` | v26.4.7: `"image"` = the beep course of a mover from its image track (today); `"world"` = from its trusted world track (`ttcS` or `cpaS`, `cpaM` signed by side, `onCourse`; the previous frame's track, because roles run before the world-track step), the image course without one. In `"world"` mode a mover hazard carries `courseSource` (`"world"` \| `"image"`); nothing is added under `"image"`. `fast_warning` is unchanged. |
| `staticSource` | `"map"` | `"map"`: the online world map (§8.1) judges the wall-like classes of `mapJudgedClasses` (v26.2.2, face / edge test, §7.4) and keeps a static danger that left the bottom of the image (ghost); `"image"` = v26.2.0 exactly (A/B, the tests that pin the old behaviour). |
| `laneBaseClasses` | `["building"]` | Only for `staticSource: "image"`: the classes that get the v26.1.16 lane part. Under `"map"` the lane part is not emitted (v26.2.2: the map judges all wall-like classes, `mapJudgedClasses`). |
| `mapJudgedClasses` / `mapImageFallback` | `[building, barrier, barrier wall, barrier fence, barrier guard-rail, nature vegetation]` / `true` | The static classes the map judges alone (the image rule's lane hit is ignored). A judged item with no cell of its family in the corridor on its footprint falls back to the image rule. |
| `faceEdge.*` | see file | The face / edge test (§7.4): `enabled`, `maxAheadM` 12, wall line (`lineAheadM` 8, `lineMaxSideM` 4, `lineMinCells` 15, `lineMinSpanM` 2, `lineTrials` 80, `maxLineAngleDeg` 25, `seed`), `edgeBandM` 0.25 + `edgeBlurPerM` 0.02 x range, `faceProtrusionM` 0.3, cross orientation (`crossRadiusM` 0.5, `crossAngleDeg` 45, `crossElongation` 2, `crossMinCells` 6), `crossSideEdge`, `minFaceCells` 3. |
| `insideSolid.*` | `mode "snap"`, `solidDepthM` 0.8, `minRayCells` 3 | An item whose map position lies inside / behind solid wall-like cells is moved to the near border of the solid area (§7.4). `"suppress"` mutes it instead (A/B), `"off"` disables. |
| `coast.*` | `enabled`, 2 s (vehicles 3 s) | Movers that leave the image are predicted on their last world velocity (§7.4): `seconds`, `vehicleSeconds`, `histSeconds` 1, `minPoints` 3, `minSpanSeconds` 0.5, `maxSpeedMps` 15, `maxRangeM` 30, `rematchRadiusM` 2. |
| `mapMinConf` / `mapFootprintRadiusM` | `0.7` / `0.3` | A map cell counts when its fused confidence is ≥ 0.7 (about two frames); an item's cells are looked up within 0.3 m of its ground-base points. |
| `mapGhostMinConf` / `mapGhostSeconds` / `mapGhostNearM` | `0.3` / `2.0` / `2.0` | A confirmed static danger that is clipped, or within 2 m, when the image loses it is followed on the map for ≤ 2 s (cells of its family, fused confidence ≥ 0.3, anywhere in the corridor) until passed. |
| `laneBaseMinColumns` / `laneBaseMinRowColumns` / `laneBaseMinConcentration` / `laneBaseHoldSeconds` / `laneBaseMinClosingMps` / `laneBaseMinAgeSeconds` | `2` / `4` / `0.42` / `3.0` / `0.3` / `1.0` | Only for `staticSource: "image"` (the v26.1.16 lane part: base cells in ≥ 2 columns, a flat base, held 3 s, closing ≥ 0.3 m/s, track ≥ 1 s). |
| `minObstacleAreaM2` | `0.08` | A danger needs a component at least this large (real area at its distance). |
| `boundaryMarginPx` | `2` | Dilation of the walking region used for "touches the region". |
| `stationaryMps` | `0.5` | (Unused since v26.1.12: replaced by `standingMps` / `approachingMps` / `motionLeaveMps`, §7.8.) |
| `standingMps` / `standingHoldSeconds` | `0.3` / `1.0` | A mover is "standing" only with a ground speed along the line of sight below this, held this long without a break, and without sideways motion (§7.8). |
| `approachingMps` / `motionLeaveMps` | `0.4` / `0.3` | A mover whose ground speed toward the user reaches `approachingMps` is approaching (away: receding); it stays so down to `motionLeaveMps` (hysteresis). In between: unknown. |
| `standingMaxCrossMps` / `crossWindowSeconds` | `0.6` / `1.0` | A speed across the line of sight (bearing rate, §7.8) at or above this vetoes "standing"; window of the bearing-rate fit. |
| `motionSmoothSeconds` | `1.0` | Time constant of the EMA that smooths a track's speed along the line of sight before it is judged (a far person's depth closing swings 1.0 ↔ 4.0 m/s between frames). |
| `courseMinClosingMps` / `courseMaxSeconds` | `0.2` / `8.0` | A mover is on a collision course only if the gap closes at least this fast and we would meet within this time (§7.9). |
| `lateralVelDeadbandMps` / `lateralVelMaxMps` | `2.0` / `8.0` | A sideways velocity below the deadband is taken as 0 (it is noise: a standing pole reads 0.5 median, 1.4–2.4 m/s at the 90th percentile), above the cap it is clamped. |
| `confirmS` | `0.15` | v26.6.11 (was `confirmFrames` 2): a role must hold this many seconds (`Item.role_s`, 0 on its first frame) before it is spoken or beeps; also the soft proximity beep (`prox_s`), the thin notice (`present_s`) and the feature evidence (`Track.feature_s`). The same at any analysis frame rate. |
| `movingLaneHalfWidthM` | `3.0` | A rider or vehicle approaching is a danger when its predicted `\|lateral\|` at the meeting is within this (riders also now; vehicles only within `laneHalfWidthM + 1.0` now). |
| `proximitySteps` / `proximityLateralM` | `5` / `2.6` | The soft proximity sound (§7.13): a person / animal measured **approaching** (not unknown / standing / receding), within this many steps and this \|lateral\|, on no collision course. Riders and vehicles never (v26.1.13 follow-up). |
| `beepLateralM` | `0.9` | A collision course (the only thing that beeps): `\|lateral\|` (people standing / unknown) or the predicted `\|lateral\|` when we meet (measured movers) within this: the lane half-width 0.6 plus the body (v26.1.13, replaces `movingCollisionHalfWidthM` 1.5). |
| `peopleSpeakMinSteps` / `peopleSpeakLateralM` | `4.5` / `2.75` | People (person, animal) are spoken from 4.5 steps (the phrase says 5) up to `movingDangerSteps`, inside this sideways distance, whatever their direction; closer they only beep (§7.9, v26.1.13). |
| `fastWarnSeconds` / `fastWarnMaxM` | `6.0` / `30.0` | A rider / vehicle (`classes.fast`) approaching is announced when it would reach us within this many seconds (distance / closing) and is within `fastWarnMaxM`, whatever the steps (v26.1.13). |
| `egoMedianSeconds` | `3.0` | The motion states are judged against the median of the last 3 s of the cadence-based ego speed (v26.1.13). |
| `movingDangerSteps` | `10` | People are spoken up to this many steps (v26.1.12: 15 → 10, the same as static dangers). (`unknownMotionBeepSteps` is gone: unknown motion no longer beeps, v26.1.13.) |
| `landmarkSteps` | `15` | A crosswalk landmark is announced within this many steps. |
| `thinNoticeSteps` | `15` | Thin objects are noticed within this many steps … |
| `thinNoticeLateralM` | `2.5` | … and this sideways distance. |
| `fastApproachingMps` | `1.0` | v26.1.16 (§7.8): a rider / vehicle is `approach` / `recede` only from this own speed along the line of sight (people keep `approachingMps` 0.4); the leave level is 0.7× this. |
| `maxWalkingMps` | `2.0` | v26.1.16: a rider / vehicle may be called "approaching" on an unsettled ego speed only if `closing − maxWalkingMps ≥ approachingMps`. |
| `panSettleSeconds` | `1.0` | v26.1.16 (§7.5): after a hard camera pan (`tracking.panMatchMinShift`) the ego speed counts as unsettled for this long, so no motion words (the plain phrase, no people motion wait). |
| `contextAfterDangerSeconds` | `2.5` | v26.1.16 (§7.10): no context phrase within this time of a danger / final phrase or of a collision-beep stream (≥ 2 frames in a row). |

**`tracking`:** `iouMatch 0.2`, `maxMissedSeconds 1.0`, `historySeconds 2.0`, `groundGateLateralM 0.6`, `groundGateDistanceFrac 0.2` (match gate, §7.5); `motionMinRowsBelowHorizon 8`, `motionMinSeconds 0.75`, `peopleMotionMinSeconds 0.66` (closing speed needs a contact at least 8 grid rows below the horizon and ≥ 0.75 s of history; for people, riders and animals ≥ 0.66 s (v26.6.11: 3 samples at the reference interval, was 0.45 s), so a person who steps into view close by has a motion state when their phrase is due); `contactEma 0.5` (smoothing weight of a track's contact row per reference interval, scaled by the frame interval, v26.6.11). **v26.1.16:** `panMatchMinShift 0.04` (§7.5: the pan-compensated person match applies from this scene shift per frame, normalised x).

**`ego`**

| Key | Default | Meaning |
|---|---|---|
| `cadenceWindowSeconds` | `4.0` | Window of the cadence spectrum. |
| `cadenceBandHz` | `[0.8, 3.5]` | Search band for the step rate. |
| `cadenceMinPeakRatio` | `3.0` | Peak-to-rest amplitude ratio required. |
| `minStepHz` | `1.4` | A dominant peak below this is the stride; the step rate is its second harmonic. |
| `harmonicMinRatio` | `0.25` | A harmonic peak with this share of the fundamental's power counts as the step rate. |
| `speedMinTracks` | `1` | Minimum speed witnesses. |
| `speedMaxMps` | `6.0` | Witness closing speeds above this are ignored. |
| `speedEma` | `0.3` | Smoothing weight of the witness speed per reference interval (scaled by the frame interval, v26.6.11). |
| `stepLengthRangeM` | `[0.3, 1.8]` | Present in the file but not read by the code. |
| `calibrationWindowSeconds` | `20.0` | Window of the gait calibration. |
| `calibrationMinSamples` | `12` | Frames with cadence and raw speed needed for the first scale. |
| `calibrationEmaMinSeconds` / `calibrationEmaSeconds` | `3.0` / `40.0` | Time constant of the scale smoothing, growing with the evidence from the first to the second. |
| `priorStepLengthM` | `0.70` | Step length used for the calibration and for steps when the recording has none. |
| `scalePrior` / `scalePriorSeconds` | `null` / `30.0` | Optional warm-start scale (tests only); `null` = scale 1 until measured. |
| `scaleMaxChangePerSecond` | `0.25` | The applied scale moves toward the measured one by at most 25 % per second (log scale). |
| `scaleRange` | `[0.5, 4.0]` | Clamp of the scale. |
| `calibrationMinRawSpeed` | `0.2` | No scale from a raw speed below this (m/s). |
| `stationary` | `{medianSeconds 1.0, enterPx 0.8, leavePx 1.0, enterSeconds 1.5, leaveSeconds 1.0}` | The stationary-user state machine on `motion.resid` (§7.6). |
| `poseSource` | `"auto"` | v26.4.4: `legacy` = the gyro heading with the slow GPS course pull and the cadence x step length speed; `fused` = the causal EKF of `engine.position.fuse` (gyro, walking speed, standstill, GPS) run once over the clip's frame times; its heading and speed replace the legacy ones in the ego block, the world memory, the online map and the world tracks. Without sensors `fused` falls back to `legacy`. **v26.6.7:** `arkit` = the phone's ARKit pose (`engine.egosignals.arpose.ARPoseTrack`, a port of the app's `ARPose.swift`): the heading is ARKit's camera yaw (+ = right) continued from the run's own heading (a new ARKit segment, after a stretch without `normal` tracking, starts at the heading the run had; with no pose within 0.5 s the heading follows the gyro's change from the last ARKit one), the speed (not stationary, scale known or metric depth) is the ARKit horizontal chord over 2 s (>= 1 s of the segment; else cadence x step), the world memory uses that speed, and `ego.poseX` / `poseY` (m, start frame of the first segment) are reported; the poses are read up to the frame's sensor cutoff (causal). `auto` (**the default since v26.6.7**) = `arkit` when the recording has `arpose` with at least `ego.arkit.minNormalFrac` (0.5) of normal poses, else `legacy` (the app uses the ARKit pose for every ARKit run; it has no other switch). A recording without `arpose` is byte-identical under every value except `fused`. `arkit` / `auto` keep `ego.setup` "causal". |
| `arkit` | `{"minNormalFrac": 0.5, "minPoses": 150}` | v26.6.7: `ego.poseSource` "auto": the share of `arpose` poses with `normal` tracking needed to use the ARKit pose (the causal setup judges the poses so far). **v26.6.8:** `minPoses`: fewer poses than this are not judged (the ARKit pose is used): ARKit starts with ~1.4 s of "limited" tracking (walk 0025), which made the causal setup (the first 8 frames) choose legacy for the whole run. |
| `speedModel` | `"rule"` | v26.4.4: the walking-speed input of the filter: `rule` = cadence x step length, `learned` = `Steps-HackEye26.4.4.json` of HackEye-Models (`HACKEYE_STEPS_MODEL`, default `/hackeye-models/Steps-HackEye26.4.4.json`; `engine.position.steps`); falls back to `rule` when the file is missing or unreadable. Only read when `poseSource` is `fused`. |
| `onePoseAlign` | `true` | v26.4.4: `false` skips the online map's `poseAlign` (alignment against its own map), in the pass and in the offline map rebuild; `worldmap.json` `poseAlign` stays as is. |
| `position` | the filter's config | v26.4.4: `engine.position.config.default_cfg()` (process noise, `speed`, `stationary`, `walk`, `gps`, `align` blocks); see `src/engine/position/README.md`. |

**`contextMemory`:** `forgetAfterSeconds 30.0` — a spoken context label is forgotten after this long unseen.

**`memory`** (world memory, §7.11)

| Key | Default | Meaning |
|---|---|---|
| `enabled` | `true` | Master switch (it is also off whenever there is no motion data). |
| `matchRadiusM` / `matchRangeFraction` | `2.5` / `0.10` | Same object if within `radius + fraction × its distance`. |
| `radiusOverrides` | `{}` | Per label family override of `matchRadiusM`. |
| `maxRangeM` | `30.0` | Entries farther than this from the user are forgotten. |
| `behindM` | `-1.0` | Entries with "ahead" below this (behind the user) are forgotten. |
| `speedHoldSeconds` | `5.0` | The last speed is held this long when none is known. |
| `seenHoldSeconds` | `1.0` | An entry seen this recently is never forgotten. |
| `moverTakeoverSeconds` | `1.0` | A mover entry matches again only within this time of its last refresh. |
| `ownerAdoptSeconds` | `3.0` | A track that has shown an entry this long becomes its owner. |

**`pathChange`:** `headingDeg 20.0`, `sustainSeconds 2.0`, `referenceTauSeconds 30.0`, `onSurfaceChange false`.

**`speech`**

| Key | Default | Meaning |
|---|---|---|
| `globalMinGapSeconds` | `2.5` | Minimum gap between phrases (context and surface). |
| `priorityMinGapSeconds` | `1.0` | Minimum gap after the previous danger/feature phrase for the next danger/feature phrase. |
| `contextMaxDelaySeconds` | `3.0` | A context label that waited longer than this for the gap is dropped (treated as known). |
| `contextMaxItems` | `3` | Entries in one grouped context phrase. |
| `maxEntries` | `3` | Entries in one danger/feature/thin phrase. |
| `summaryHoldSeconds` | `0.5` | The start summary waits this long so the first view becomes one phrase. |
| `peopleMotionWaitSeconds` / `peopleMotionWaitSteps` | `1.5` / `6` | A person with unknown motion, farther than 6 steps, waits up to 1.5 s after becoming a danger so the phrase can say "approaching". |
| `thinRearmSeconds` | `8.0` | The thin notice re-arms after this long with no thin object noticed. |
| `featureLabelGapSeconds` | `6.0` | The same feature label is not repeated within this time … |
| `featureNewCrossingSteps` | `5` | … unless its position along the walk differs by at least this many steps. |
| `featureLabelOverrides` | `{"crosswalk": {"gapSeconds": 20, "newCrossingSteps": 20}, "curb": {"gapSeconds": 20, "newCrossingSteps": 24}}` | Per class override of the two above: a crosswalk / curb is said once per crossing (the far-side curb of a ~15-step crossing is the same crossing). |
| `templates` | see §7.10 | Phrase templates. |

**`tones`** (§7.13, §7.16): `bySteps [[5,0.5],[3,0.25],[2,0.12]]` ([steps, interval s]; v26.1.12: beeps start at 5 steps, speech carries the warning beyond), `continuousSteps 1.5`, `continuousChunkSeconds 0.25`, `maxSteps 5`, `holdSeconds 0.5`, `episodeGapSeconds 1.5`, `centerQuarters 1` (v26.1.16: the center sector is \|clock quarter\| ≤ 1, i.e. 11:45–12:15); `proximity` (the soft sound): `gain 0.25` (half the collision peak 0.5), `chirp {count 2, gapSeconds 0.1, attackSeconds 0.04}`; `crosswalk` (v26.1.14): `maxOffsetSeconds 0.3`, `in {gain 0.5, count 1, attackSeconds 0.03}`, `out {gain 0.5, count 2, attackSeconds 0.02}` (was `enter` / `exit`). **v26.1.16 — `sounds`** (the defaults of the Lab-wide sound profile, §7.16; pitch / duration / repeat interval per kind, replaces the old `frequencyHz` / `durationSeconds` / `proximity.{frequencyHz,intervalSeconds,durationSeconds}` / crosswalk frequency, duration and gap keys): `collision-left {pitchHz 660, durationMs 80, intervalS 0.5}`, `collision-center {880, 80, 0.5}`, `collision-right {1100, 80, 0.5}`, `crosswalk-in {330, 600, intervalS null}`, `crosswalk-out {330, 200, intervalS 0.12}` (the gap of its two tones), `proximity {440, 120, intervalS 1.2}` (the repeat period); each also has a `label` for the tuner. `speechRate 1.0`, `soundRanges {pitchHz [150, 2000], durationMs [20, 1500], intervalS [0.05, 5], speechRate [0.5, 2]}`.

**`crosswalk`** (v26.1.14, `_CrosswalkTracker`, §7.13): `class "crosswalk"`, `enterFraction 0.3`, `enterSeconds 0.5`, `exitFraction 0.15`, `exitSeconds 0.7`. The share is measured in `surfaces.seedBox`.

**Module constants** (in `src/engine/core/settings.py` and `src/engine/core/types.py`, `LABEL_COOLDOWN_S` in `src/engine/speech/policy.py`; not config): `WARMUP_S 1.5` (the horizon is the mean of the raw estimates until then; since v26.1.15 it silences nothing); `MIN_TRACK_AGE_S 0.5` (a track must be this old to speak or beep; **not during the first `WARMUP_S` of a run** since v26.1.15, where the 2-frame confirmation is the only gate); `HORIZON_HOLD_S 3.0` (the last good horizon is held this long when an estimate fails); `LABEL_COOLDOWN_S 5.0` (a danger label is not repeated within 5 s); `POINT_ASPECT 3.0` (speed witnesses are at least 3× taller than wide).

**Which model reads which key** (the config is one cross-model contract; the rules behind each key are in the owner's README, see the index at the top)

| Config section / keys | Owner (README) |
|---|---|
| `version`, `defaultCamera`, `body`, `geometry.defaultStepLengthM` | `engine.core` (settings), `engine.pipeline` (the pass) |
| `minComponentFraction`, `personSplit`, `tree`, `classes` | `engine.detection` |
| `geometry` (lane, range, horizon), `horizon`, `surfaces`, `crosswalk` | `engine.surface` |
| `distance.*` (anchors, depth level, `objectDistance`, `useHorizon`, `itemLens`) | `engine.depthscale`, `engine.groundfuse` |
| `tracking`, `coast`, `distance.jump` | `engine.tracking` |
| `ego.*` (cadence, stationary, sensors, GPS) | `engine.egosignals`, `engine.gait`, `engine.egostate` |
| `ego.poseSource`, `ego.speedModel`, `ego.onePoseAlign`, `ego.position` | `engine.position` (v26.4.4); `onePoseAlign` is read by `engine.worldmap` |
| `pathChange` | `engine.egostate` |
| `motion`, `roles.standing*` / `approaching*` / `fast*` | `engine.motion` |
| `roles.*` | `engine.roles`; the map-related keys (`staticSource`, `mapJudgedClasses`, `faceEdge`, `insideSolid`, `map*`) `engine.worldmap` |
| `memory`, `contextMemory` | `engine.memory`, `engine.speech` |
| `worldTracks` | `engine.worldtracks` (v26.4.6: `model`, `learnedWeights`, `assocMinP`, `assocPreGateChi2`, see 5.1) |
| `decision` | `engine.decision` (v26.4.8: `model`, `weights`, `thresholds`, see 5.1) |
| `source`, `blocked` | `engine.worldmap` |
| `speech`, `spokenLabels`, `contextSpeak`, `parkedLabels` | `engine.speech` |
| `tones`, `beeps` | `engine.sounds` (`beeps.follow`: `engine.speech`; `beeps.passing`: `engine.roles`) |
| `output` | `engine.output` |

## 7. Collision logic  (`src/engine/`, one README per model; frame loop `src/engine/pipeline/`)

The rules of the collision pass are owned by the engine models; this section keeps the numbering and the `hazards.json` / `events.json` format (§7.15). The pass contract (pure logic, `run_collision` signature, frame order) is in [`src/engine/pipeline/README.md`](../src/engine/pipeline/README.md).

### 7.1 Walking region

The walking region: the surface group under the user's feet. Moved to [`src/engine/surface/README.md`](../src/engine/surface/README.md).

### 7.2 Horizon

The horizon estimated from the region bounds. Moved to [`src/engine/surface/README.md`](../src/engine/surface/README.md).

### 7.3 Geometry and the gait-calibrated scale

Pinhole geometry and the gait-calibrated scale `k`. Moved to [`src/engine/gait/README.md`](../src/engine/gait/README.md).

### 7.3c Lens  (`src/engine/core/lens.py`; v26.5.1)

Every ray and bearing of the engine goes through an `engine.core.lens.Lens` (`fx, fy, cx, cy, w, h`, model `pinhole`; v26.6.3 deleted the equidistant fisheye model) instead of `hfovDeg` + `projection`. **No K (a recording without telemetry K): `Lens.from_hfov` = the hfov-only pinhole, `resolved` has no `lens`.** Pixel centres at +0.5; a ray is `(xn, yn, 1)`; the bearing of a column is `atan((col - cx) / fx)`, so an off-centre principal point (the iPhone's, about 15 px at 4K) shifts clocks by about 0.1-0.4 deg. Sites on the lens: `Geometry` (`pitch`, `ray_dir`, `ground_pixel`), `bearing_deg(..., lens)`, `focal_px` / `lateral_m` (principal point), `frame_geometry` (`FrameGeo.cam`; lane centre at `cx`), the map `Observer`, `plane_fit`, `WorldTracks` (view edges), `HorizonGravity`. Not on the lens yet (v26.5.3: on a mobile rig it is, §7.3g): the optical-flow heading (`dx * hfovDeg`, small angles). v26.5.2: `engine.reference.rectify` and `engine.student.labels` take an optional `lens` (None = the hfov-only pinhole of `hfovDeg`); `lab.stages.reference` passes the run's calibrated lens (stored in `reference.json settings.lens`) and the telemetry frame times.

**Settings.** `CollisionSettings.lens` (`Lens` | None, any size; the engine scales it to the grid). The Lab (`lab.collisions.source_lens`, stage `collision`) builds it from the recording's telemetry: the median per-frame `K` of the written frames (`sensors["lens"]`, `egosignals.iphone.lens_from`) scaled to the run's grid. The stored grids span the whole source frame at one cell size (a portrait window only masks columns, `profiles.grid_columns`), so the full-frame K scales straight to `gridW x gridH`; `Lens.scaled_to(grid_w, grid_h, window, pad)` maps K through any window / resize / letterbox pad. K is used only for a rectilinear run whose settings hfov is the header's own (not a user value; without a header hfov: within 0.15 deg of K's) and whose image aspect matches the grid (2 %); otherwise the hfov-only lens stays. `hazards.json` `settings.lens` and `collision.json` `resolved.lens` = `{fx, fy, cx, cy, w, h, model, source: "K"}` (grid pixels), written only when the source is K; `resolved.hfovDeg` stays the header's. A `range` depth (student) is converted with `Lens.range_to_z` for a K run, else with `engine.student.labels.range_to_z` (collision, world map and LiDAR stages: `lab.collisions.range_to_z`).

### 7.3d Walking frame, device heading, visible ground  (v26.5.1; `engine.egosignals.imu`, `engine.pipeline.stages`)

User answers Q1 / Q2: the lane, "ahead" and the spoken clock follow the WALKING direction, not where the camera looks, and the ground the camera sees depends on the harness tilt and position.

- **Heading source `device`** (`ego.headingSource` `"device"`): the phone's fused attitude (CoreMotion `q`, else `headingDeg`; `imu.attitude_heading` / `device_heading_series`). Camera-axis heading = `-atan2(f_y, f_x)` of `f = -R[:, 2]` (the back camera looks along the device's -z; `R` rotates a device vector into the reference frame, checked on 0014 against the device gravity), clockwise = a right turn, the sign of `heading_series`; only its changes are used (0 at the start, unwrapped), the video-lag `ego.imu.timeOffsetS` applies as for the gyro. `"auto"` picks `device` only when `ego.autoHeading` is `"device"`; it ships `"imu"` (the A/B below: the attitude heading is not better than the gyro against the GPS course). A source without `q` / `headingDeg` falls back to the gyro. Label `settings.headingSource` `"device"`. `gps_course_offset` / `walking_yaw` need only 4 good fixes per 8 s course window on a slow GPS (the old 18 Hz literal of 36 never ran on a 1 Hz phone; v26.6.2: the literal is gone). On a phone that GPS pull bent the whole-walk turn of 0014 to -143 deg against -119.5 deg (gyro) and -117.5 deg (device), so it is off on a mobile rig by default: `ego.gps.mobileCourse` false (`headingSource` stays `imu`); true turns it on.
- **Walking frame** (`ego.walkingFrame` `"auto"` | `"camera"` | `"foe"` | `"gps"` (v26.5.3: `foe` = the focus-of-expansion estimator, §7.3g; `gps` = the estimator below; `auto` = `gps`, or `foe` when `ego.foe.auto`); the GPS estimator, ships `"camera"` for every rig: psi_w has an IQR of 17 deg on 0014 and follows heading drift and GPS noise, so it would add clock noise; `auto` stays selectable by override): `auto` is on for a mobile rig (the sensors carry `imu.host`, i.e. `resolved.egoSources`), never without a host IMU and never on a fisheye run. `psi_w(t)` = the walking axis relative to the camera axis, degrees, + = to the right of where the camera looks (`imu.walking_yaw`, config `ego.walkYaw`): the residual `GPS chord course - device heading` (chord of the good fixes over `courseWindowS` 8 s, `maxDop` 2.0 = hAcc <= 10 m, >= 6 m at >= 0.6 m/s, heading turn < 25 deg), taken at the chord's end (causal); `psi_w` = the circular median of the residuals of the last `windowS` (30 s) when there are >= `minObs` (8), clamped to +-`clampDeg` (25), held `holdS` (120 s), else 0. Only an ABSOLUTE heading gives a psi_w (the device attitude; a gyro heading starts at 0). **Sign test:** a camera yawed 10 deg LEFT of the walking direction looks along heading H - 10 while the user walks along course H, so `course - heading = +10 = psi_w`; the item dead ahead of the walker (camera bearing +10) is at `10 - 10 = 0` deg: clock 12.
- **Where it acts:** `groundgeom.frame_geometry(walk_yaw_deg)` / `walking_axis()`: the lane centre line (`FrameGeo.lane`, `lane_region`, the `lane` polygon of the frame) is a constant `f tan(psi_w)` px right of the unrotated lane and `half / cos(psi_w)` wide across the columns; `StaticMap.set_walk_yaw`: the map corridor (`corr_full`, so `map_cells`), `corridor` and the blocked-ahead tests (the blockage clock, the free direction rays) are measured from the walking axis; every item of the frame gets `clock`, `clock_q`, `clock_text`, `pan` from `bearing - psi_w` (stage `tracking_coast`, after every stage that makes items; the predictive phrases of `SpeechPolicy._view` too, `walk_yaw`). **`bearing`, `distance_m`, `lateral_m` stay in the camera frame** (tracking, the world map, own motion and the metric lateral tests of roles / movers work in the pose frame; they move to the walking frame with the rule retune of v26.5.3).
- **Output:** `ego.groundVisibleFromM` for every mobile rig (psi_w 0 unless `walkingFrame` is `auto`); only with `walkingFrame` `auto`: `ego.walkYawDeg` (psi_w of the frame), `ego.walkYawSource` (`"gps"` | `"none"`); hazards `settings.walkingFrame` = {mode: "walking", observations, estimates, medianDeg, iqrDeg}.
- **ARKit travel direction (`ego.walkingFrame` `"arkit"`, v26.6.10; `engine.egosignals.arwalk.ARTravelYaw`, config `ego.arkitWalk`):** psi_w = the travel bearing of the horizontal ARKit chord of the last `chordS` 2 s minus the camera yaw at the chord's middle (both clockwise; + = the walking axis right of the camera axis, the sign test above: a camera 10 deg left of the travel gives +10; `tools/ab/arkit_truth` `psi_w = bearing2 - yaw`). Normal tracking only (`ARPoseTrack`; a chord never crosses a segment), >= `minTravelM` 1 m of travel, yaw change < `maxTurnDeg` 25; the estimate is the circular median of the observations of the last `windowS` 20 s when >= `minObs` 10, clamped +-`clampDeg` 25, refreshed only by a new observation, held `holdS` 10 s, else none. Causal per frame (poses up to the sensor cutoff, also under `CausalRunner`; the estimator persists across its refreshes). `"arkit"` has no fallback (psi_w 0, source `none`); `"auto"` uses it only with `ego.arkitWalk.auto` (shipped **false**: the app has no such source, its `auto` is the FOE), and then falls back per frame to the FOE / GPS series where ARKit has no value. `walkYawSource` `arkit`; `settings.walkingFrame.estimator` `arkit` (+ `fallback`, `fallbackInfo` under `auto`).
- **Simulated sensor loss** (v26.5.15, `ego.simulate.drop`, `[]` by default; any of `lidar` / `gps` / `arkit` (v26.6.4: the `imu` group is gone, a run needs the IMU; `"imu"` is a 422 / ValueError; v26.6.5: `arkit`); a test / calibration key, see `tools/ab/sensor_ab.py` and `tools/ab/calib.py --hide-arkit`): `lidar` = `depth.lidar.mode` `off`; `gps` removes `gps`, `gps_t`, `gps_fix`, `gps_dop`, `gps_utc`; `arkit` removes `arpose_t`, `arpose`, `arpose_tracking`, `planes` (the estimates of a phone without ARKit; nothing reads them before v26.6.7, so the output is identical until then); on a copy of the recording's sensors (`lens`, the `imu` host marker, `source`, `frame_K`, `frame_t` stay). Written to `hazards.json settings.simulate` and `collision.json resolved.simulate` `{drop: [...]}` only when non-empty. A recording without gyro / accelerometer arrays is refused: **no IMU = 422** (`POST /api/runs`, `POST /api/runs/{id}/collision`, message `NO_IMU_MESSAGE`; `GET .../settings` answers `resolved.imuMissing: true`), like a recording without lens information; the engine raises `engine.egosignals.NoImuError` (`ValueError`) from `setup` when the sensors give no ego series (no gyro / accl, fewer than 200 / 100 samples around the motion track +- 6 s).
- **Sensor-loss calibration keys** (v26.5.16-17, `collision.json calibration.{noLidar, noGps}`, `depth.mobile.noLidar.curve`, `distance.groundCheck.noLidar.*`): all ship OFF (null / 1.0 / 0.0 / false) and act only when the sensor is really absent on a phone (no-GPS = step source `prior`). `noGps.{stepRatio, cadenceSlope, cadenceRefHz}` replace the prior step ratio 0.415 / add a cadence term (`stepLengthSource` `noGps`). None passed the LORO ship rule (DECISIONS v26.5.16, v26.5.17). **v26.6.4:** `calibration.noImu` (`gpsStep`, `horizonEma`, `horizonMaxStep`, `stationary.*`, `flowHeadingGain` / `flowHeadingTauS`) and `series.flow_heading_filter` are deleted with the flow-only pass; the frozen device config `hkm-v26.5.22.json` still lists `noImu` (nothing reads it).
- **Phone sensor loss: current behaviour and expected error floor** (v26.5.18, measured by `tools/ab/sensor_ab.py` against the full-sensor run, 4 phone recordings; no correction ships, all `calibration.noLidar / noGps` keys stay off). L = LiDAR, G = GPS (I = IMU: since v26.6.4 a run without the IMU is refused, the I cases below are historical). The engine degrades per sensor: without LiDAR the monocular depth + ground geometry give distances (camera height from the user's height prior 0.79 x H on a phone); without GPS the step length is the prior 0.415 x H (`stepLengthSource` `prior`) and the speed scale stays 1; without the IMU arrays the phone stays a phone but uses the image horizon, the flow heading and the image cadence / stationary signals; the GPS is unused without the IMU (GI = I, LGI = LI). Expected floor (paired object distance within 20 m, mean / median m, geometric pairing; share of the full run's speech lines and beeps recurring with the same text / kind within 0.7 s; danger tracks warned at a different time or never):

  | lost | distance mean / median | speech / beeps recur | warnings re-timed or lost |
  |---|---|---|---|
  | L | 0.70 / 0.40 | 23 % / 58 % | 29 % (mean 0.3 s late) |
  | G | 0.07 / 0.00 | 36 % / 75 % | 14 % |
  | I (GI) | 1.72 / 0.18 | 1 % / 42 % | 54 % (0.46 s late) |
  | LG | 0.70 / 0.40 | 20 % / 59 % | 28 % |
  | LI (LGI) | 2.00 / 0.68 | 1 % / 39 % | 55 % (0.50 s late) |

  Errors are variance, not bias; the step length is the dominant lever for G and I (prior vs measured 0.67-0.73 m, up to 8 %). Audit against the LiDAR reader: wrong beeps 16 % without LiDAR (63 / 391), 1-2 % without GPS, IMU only. Full-sensor runs are unaffected (0 drift). Next lead: a metric step source without GPS / IMU.
- **Visible ground** (`groundgeom.ground_visible_from_m`): the distance along the walking axis where the lowest image row meets the ground. The bottom-edge centre ray is `alpha = atan(yn)` below the optical axis (`lens.ray(cx, h)`), the axis is `pitch` above the horizon (live gravity pitch, + = up), so the ray is `alpha - pitch` below the horizon and meets the ground `H / tan(alpha - pitch)` ahead along the camera heading, `/ cos(psi_w)` along the walking axis; `H` = `resolved.cameraHeightM` (prior or recording setting). None when the ray stays above the ground.
- **Frame times** (`lab.stages.frames._FrameReader(frame_times=)`; `inference._run_job`): a one-file recording whose telemetry gives one `frame_t` per decoded frame maps a requested time to the frame whose OWN time is nearest, and stores that frame's time in `grids.npz t` / `motion.npz t` (drops and a variable frame rate keep every later frame at its real time; two ticks on the same frame take it once). The times are ignored (index / fps, as before) without telemetry, with more than one file, with a count different from the video's or times that do not increase.
- **Header hfov** = the hfov of the MEDIAN `K` of every frame line (`read_header` `_K`), the same K the run's Lens is built from. v26.6.3: it is the only source of the field of view (no `defaultHfovDeg`, no stored override).

### 7.3e LiDAR depth anchor, near fusion, camera height, mobile object factor  (v26.5.2; `engine.depthscale.lidar`, `lab.stages.collision.lidar_provider`)

Rule 2 stands: LiDAR is optional, nothing requires it. Details and formulas: [`src/engine/depthscale/README.md`](../src/engine/depthscale/README.md).

- **Engine input:** `run_collision(..., lidar=callable)`; `t -> (Dh, Dw) float32 metres (NaN none) | None`, on the depth grid. The Lab builds it (`lidar_provider`: nearest LiDAR record within 70 ms, `lidar.to_grid`, spec alignment rule). Used only on a mobile rig with anchored depth and `depth.lidar.mode` `auto` / `on` (`off` ignores LiDAR).
- **Config (`collision.json depth`)**: `depth.lidar.{mode, nearM 5, blendM 1, minM 0.5, maxM 5, minPixels 300, emaSeconds 0.5, holdSeconds 3, holdOut 0, height.{...}}`, `depth.mobile.objectFactor` 0.75 (1 = off; mobile rigs with `plane` depth only). **v26.5.6:** `depth.mobile.objectFactorNoLidar` (optional, NOT in the shipped config: absent = `objectFactor` 0.75) = the factor of a mobile rig WITHOUT LiDAR (no LiDAR provider, or `depth.lidar.mode off`; an absent key falls back to `objectFactor`); a LiDAR run never reads it (output identical). `hazards settings.depthMobile.objectFactor` is the factor the pass applied. Left unset (= `objectFactor`): 0.70 / 0.65 improve the no-LiDAR 1-2 m band but fail the speech audit (see DECISIONS v26.5.6).
- **Output:** `ego.depthScaleSource` gains `"lidar"` (`ego.depthScale` = the LiDAR / mono median ratio); LiDAR runs only: `ego.lidarPixels`, `ego.lidarHeightM`, `ego.lidarPitchDeg` (+ = up), `ego.cameraHeightM` + `ego.cameraHeightSource` (`lidar` = 10 s median of the ground-plane fits, else `setting`); `groundVisibleFromM` uses the LiDAR height. `hazards settings.depthMobile` = `{objectFactor?, lidar: {nearM, blendM, holdOut}?}`; `collision.json resolved.lidar` = `{mode, holdOut}` when the pass had LiDAR.
- **Camera height source (v26.6.9, `depth.cameraHeight.source`):** `"lidar"` (**default** = the app, `Stages.swift:498`: the LiDAR ground-plane 10 s median when measured, else the setting / phone prior) | `"arkit-plane"` (the causal ARKit floor plane, else the setting; ignores the LiDAR) | `"auto"` (LiDAR when measured, else the ARKit floor plane, else the setting) | `"setting"`. `engine.egosignals.arfloor.ARFloorHeight` (`depth.cameraHeight.arkitPlane`: `windowSeconds` 10, `minSamples` 5, `marginM` 0.5, `minBelowM` 0.3, `maxBelowM` 3.0, `staleS` 5, `maxPoseAgeS` 0.5, `jumpM` 0.5, `jumpTolM` 0.15, `jumpHoldS` 3): at each frame the plane lines and the pose up to the sensor cutoff (`ar_cut`; CausalRunner = what the phone has) give one sample by the R6 selection of `tools/ab/arkit_truth.floor_height` (the plane under the camera +- `marginM`, `minBelowM`..`maxBelowM` below it, the lowest, normal tracking only, a removed plane or one whose centre / extent / transform has not changed for `staleS` is skipped); the value = the median of the last `windowSeconds`, None under `minSamples`. Jump guard: a sample more than `jumpM` from the median is held back; samples agreeing within `jumpTolM` for `jumpHoldS` replace the window (stairs, ramps), a lone outlier never does. The chosen height feeds `_camera_height_m` (the tilted ground geometry, `ground_visible_from_m`, the hold view, `worldmap.Observer` via `ego.cameraHeightM`); `ego.cameraHeightSource` gains `"arkit-plane"`, and the ego block now carries `cameraHeightM` / `cameraHeightSource` also on a LiDAR-less run with an ARKit floor source (never with the default). It does not touch `settings.camera_height_m` (the prior: the plane anchor, the non-tilt paths and `k`-scaled geometry keep it). A recording without `planes` / `arpose` (or `ego.simulate.drop` `arkit`) has no ARKit floor: the source falls back to the setting. Default run output unchanged. Tools: `tools/ab/calib.py` `height.arplane_*` (p50 abs error vs the LiDAR floor height), `tools/ab/sensor_ab.py --extra-runs`, `tools/ab/r8_review.py --with-arpose` (adds `planes`). Plan: [`plans/v26.6.9.md`](../docs/plans/v26.6.9.md).
- **`lidar_score.json` v2:** `scaled` (mono x `ego.depthScale`, with the object factor, `objectFactor` noted), `used` (the fused depth: LiDAR near, blended 4-5 m, on frames where the scale source was lidar and the record was not withheld; `holdOut`) and, with `holdOut` n > 0, `used.heldOut` (frames whose LiDAR record, index % n == 0, was withheld from the pass: the anchor never saw them). Same `bands` / `near` shape; `run.json lidar.score.basis` = `held-out` > `used` > `scaled` > `raw`. **v26.5.4:** `lidar_score.json` v3 adds `collision` (the collision run scored). Every collision run has its own `collisions/<cid>/lidar_score.json`: the analysis job writes the first one, and every collision re-run (`lab.jobs.collision._run_job`, after the world map) calls `lab.stages.lidar.lidar_refresh(run, cid)` (never raises; the raw score of the stored depth is reused from the run's file, only `scaled` / `used` are scored again). The run's own `lidar_score.json` and `run.json lidar.score` follow the newest collision run only (a re-run is always the newest id).
- **Offline world map (v26.5.4):** `lab.stages.worldmap.worldmap_pass` of a collision run that used LiDAR (`hazards settings.depthMobile.lidar`) reads, on the frames whose `ego.depthScaleSource` is `lidar` and whose record was not withheld (`holdOut`), the depth the live map read: the LiDAR near fusion (`blend_weight`: LiDAR up to `nearM - blendM`, a blend to the scaled mono at `nearM`; raw units, stored `ego.depthScale` x map = metres), through `engine.worldmap.build(dmap_fn=)`. Other frames and runs without a LiDAR file: the stored depth as before (0 drift). The static-object factor (`depthMobile.objectFactor`) is NOT applied offline (it lowered the map's self-agreement on 0014, see DECISIONS v26.5.4).
- **Plane tracking without LiDAR (v26.5.4, `distance.planeTrack`):** a mobile rig with plane-anchored depth and no LiDAR (no provider, or `depth.lidar.mode` `off`) keeps tracking the plane after the freeze: `ego.depthScale` = `gain * (H / h) * (hRefUnits / h)^(gamma-1)` with `h` the 8 s log-EMA of the plane-fit height (depth units). Keys `enabled` true, `emaSeconds` 8, `gamma` 3.5, `hRefUnits` 2.46, `gain` 0.96 (v26.5.5: re-fitted with the mobile camera height prior, was 1.069 at H 1.28 m), `minFraction` 0. `ego.depthScaleSource` stays `plane`. LiDAR runs and non-plane depth never read it (0 drift). Details: [`src/engine/depthscale/README.md`](../src/engine/depthscale/README.md).

### 7.3f Memory rules for a phone camera: near hold, side hold, people beside the path  (v26.5.3; `engine.tracking.hold`, `engine.tracking.coast`, `engine.pipeline.stages`)

The 69 deg chest camera sees the ground only from `groundVisibleFromM` ahead (about 2.4 m) and only clock 11 to 1. Everything below is on for every run (v26.6.4: every run is a phone's, the `"mobile"` mode strings of the frozen device config read as `true`; `collision.json` ships `true`, `false` = off). The three switches live in `collision.json roles`.

- **Near-zone hold** (`roles.nearHold`; `tracking.hold.NearHold`; stage `tracking_coast`): a static item that was a settled `danger` with `collision` (in the lane) and was at the bottom edge on its last sight (`clipped`, or `distance_m <= groundVisibleFromM + marginM` 0.5) and then is no longer detected stays an item: a `ghost` with `held` = `"near"`, output `heldFromMemory: true, held: "near"`. Its place is its trusted static world track (`WorldTracks.lookup`), else its last measured world position; `distance_m` / `lateral_m` / bearing / clock come from the CURRENT pose (the online map's corrected pose with one pose, else the world memory's: speed x time, or the steps x step length the pose is built from), `lane_hit` / `map_cells` from `|lateral| <= laneHalf + laneMarginM` 0.15 (a turn takes it out of the lane). The ordinary rules read it as if visible (same role, same 0-2 step ladder: beeps, "stop"), it is never fed back to the world tracks (a ghost is no measurement), and a track the online map already keeps as a ghost needs no hold. **Ends:** `passed` (along-track distance <= 0), `gone` (the place is beyond `groundVisibleFromM + goneMarginM` 0.4, inside the picture, and the label grid shows >= `surfaceShare` 0.8 walkable-ground cells in a 3 x 3 window above its base, for `goneFrames` 2 keyframes), `rematch` (the same track is seen again, or an item of its class within `rematchRadiusM` 1 m + 10 % of the range), `expired` (`maxS` 10 s), `lost` (the track is gone), `end` (the run ended). **Movers** keep `coast` (a mover with a trusted world track): when they left at the bottom (last distance <= visible ground + `marginM`) the coast lasts `moverSeconds` 4 (instead of `coast.seconds` 2) and the item is `held` `"near"`.
- **Side hold** (`roles.sideHold`; `Coast`): a person, or a rider / vehicle measured moving (`moving` true; a vehicle of unknown motion is no mover to hold), that was last seen leaving a side of the picture (its bearing within `edgeMarginDeg` 5 of a view edge from `Lens.bearing_range_deg`, or its box touching a side edge within `edgeFrac` 0.02 of the width), whose track is older than `minAgeS` 1 (the confirmation) and whose velocity (the trusted world track's, else the coast's own line fit) is between `minSpeedMps` 0.3 (a parked vehicle is no mover) and `maxPersonMps` 2.5 (a person; faster is a line-fit artefact) / `maxMps` 8, is coasted `seconds` 4 (instead of 2, vehicles 3) and is `held` `"side"`; "passing close" (`beeps.passing`), "moved away" (`speech.away`) and the "from left / right" phrase (`speak` stays true only when it had a `from_side`) read it like a seen mover. Its clock is the track position in the walking frame, so it can be 10 / 2 although the camera sees 11-1. It ends at `fwd <= 0` (`passed`): the engine's distance is the forward one, so the plan's "bearing > 100 deg" is the same moment to 10 deg. The same longer hold (`nearHold.moverSeconds` 4, `held` `"near"`) applies to a mover that left at the bottom.
- **People beside the path** (`roles.peopleBeside`; `stages._people_beside`, after `assign_role`): a `danger` person (not a rider, not on a collision course) whose lateral offset from the WALKING axis is more than `laneHalf + besideMarginM` 0.7 and who is not moving towards the axis (`lat_vel` / own lateral speed >= `minLatMps` 0.2) becomes role `none` (no phrase, no beep; the soft proximity chirp of an approaching person is unchanged). A person who is measured receding but whose gap closes (`closing >= catchUpMinClosingMps` 0.2) inside `beepLateralM` within `movingDangerSteps` becomes a silent danger (`collision` true, `speak` false): the beeps at <= 5 steps, no phrase. `hazards.json` gains `people` {counts, log} on a run with the rule on.
- **Output:** `hazards.json hold` = {episodes: [{track, class, t0, t1, end, heldS, tExit, exitM, exitClipped, groundVisibleM, place `track` | `measured`, steps0, lastM, poseXY0, gaitM (the distance the cadence says was walked), walkedM (pose distance from the last measurement to the pass, `passed` only), measuredM / propagatedM (`rematch`)}]}; `coast.episodes` items gain `held` / `bearing0`; items `heldFromMemory`, `held`.

### 7.3g Grid cells as angles, the focus-of-expansion walking frame  (v26.5.3; `engine.core.cells`, `engine.core.foe`, `engine.egosignals.foe`)

**Cells as angles (`cells.mode`, shipped `true`; the frozen device config has `"mobile"`).** Every image-space threshold of the rules was tuned in cells of the 240-wide label grid of the first rig (a 118 deg lens; one cell = 118 deg / 240 = `REFERENCE_CELL_DEG` 0.4917 deg at the principal point) and px of the 160-wide motion frame. `collision.json` keeps those numbers as "cells of the reference lens" (`core/cells.py` `REFERENCE_*`: the 118 deg x 240 cell; named `GOPRO_*` until v26.6.3), and every run converts them with its own lens once, in `setup`, on a deep copy of the config: a length x `lin`, an area or a cell count x `lin^2`, `lin = REFERENCE_CELL_DEG / degrees(1 / fx)` of the grid lens (0014: fx 176.96 -> 0.3238 deg per cell, `lin` 1.519, `area` 2.306); integers stay integers. `cells.mode` `"mobile"` (a mobile rig), `"all"` (any rig; the reference lens is the identity), `"off"` (never; the Lab sends strings). A non-mobile run is never converted: its config object is untouched, 0 drift. `hazards.json settings.cells` = {on, cellDeg, goproCellDeg, linear, area, keys: {key: [GoPro cells, run cells]}} only when on. The hazards output key `settings.cells.goproCellDeg` (the reference cell, 0.49167) keeps its name: it is in the parity corpus (`common/fixtures/parity/*/hazards.json`) and `Finish.swift`; it is renamed with the Swift change (v26.6.13).

| constant (dotted key) | reference cells | unit | rule | 0014 (mobile) |
|---|---|---|---|---|
| `ego.stationary.enterPx` / `leavePx` | 0.8 / 1.0 | px of the 160 x 90 motion frame | residual flow, standing still: **deleted in v26.6.4** (`collision.json` has no `ego.stationary`; `cells.FROZEN_ONLY_KEYS`: the converter still handles them for the frozen device config, so the parity corpus's `settings.cells.keys` keeps them) | 1.21 / 1.52 |
| `geometry.minRegionRows` | 12 | rows | smallest walkable region | 18 |
| `surfaces.passUnderRows` | 6 | rows | "passing under" at the bottom edge | 9 |
| `roles.boundaryMarginPx` | 2 | px | dilation of the walking region | 3 |
| `personSplit.valleyRows` | 2 | rows | head valley prominence | 3 |
| `personSplit.minPiecePx` (new key; was the literal 3.0) | 3.0 | px | narrowest person piece | 4.56 |
| `tree.gapRows` | 2 | rows | canopy gap above a pole | 3 |
| `tracking.motionMinRowsBelowHorizon` | 8 | rows | ground samples for the motion speed | 12 |
| `distance.groundDepth.minRowsBelowHorizon` | 4.0 | rows | far ground limit (ground rays, map observer) | 6.07 |
| `minComponentFraction` | 0.0004 | fraction of the grid (area) | smallest item component | 0.000922 |
| `distance.anchorMinCells` | 150 | cells (area) | ground cells for the depth anchor | 346 |

Also on the lens (`cells.mode` on): the image-pan step (**flow heading**, only the track matching reads it since v26.6.4) is `-atan(dx w / fx)` (the bearing of the image shift; hfov-only lenses keep `-dx hfov`), `pan_shift` = the flow heading change / `degrees(w / fx)`, and `keyframe.propagate_items` shifts a box by `Lens.pan_fraction(old bearing, new bearing)` (an hfov-only lens: `delta / hfov`, bit for bit). **Not converted (listed so nobody searches again):** `ego.imu.stationary.enterPx` / `leavePx` (accelerometer energy, not px); the world-map and face-edge cells (`source.regionMinCells`, `roles.insideSolid.minRayCells`, `roles.faceEdge.*Cells`: metric 0.25 m cells); `roles.laneBaseMin*` (image columns, unused with `staticSource` `map`); `roles.sideHold.edgeFrac` (a width fraction, mobile-only since v26.5.3; its angle is `edgeMarginDeg`); the sample counts `distance.depthLevelMinSamples`, `groundDepth.minBinSamples` / `refMinSamples` and the LiDAR `minPixels` (not tied to a cell size); `egoflow` `GRAD_MIN` / `MIN_TEXTURED` (inside the motion frame, before any lens). There are no thin-item width constants in cells: a thin item is a class flag (`classes.thin`), `thinStableS` is a time, person / obstacle widths are metres.

**v26.5.4 default (current rule):** `ego.walkingFrame: "auto"` + `ego.foe.auto: true`, so mobile rigs use the FOE walking frame (lane, "ahead", clock). The FOE passes the rule (IQR < 6° per stable segment between harness shifts: 3.17° / 1.50° on 0014, shift at 309 s). `ego.walkingFrame: "camera"` restores the camera frame. See DECISIONS v26.5.4.

**Focus of expansion (FOE).** The motion pass (`lab.stages.frames`, `egoflow.residual_and_foe`) computes, from the Farneback flow it already makes for `resid`, the horizontal FOE of every frame pair (`engine.core.foe.foe_x`: the point nearest to the lines through every textured pixel along its flow, weight = flow magnitude capped at 3 px) and stores it as `motion.npz foe` (fraction of the width, nan = none; `resid` is bit-identical to before; older runs have none: `tools/foe_check.py augment` adds it). `engine.egosignals.foe.walking_yaw_foe`: bearing = `Lens.bearing_deg(foe)`; a frame counts while the gyro heading turns < `ego.foe.maxYawRateDegS` 6 deg per second (+-0.5 s) and the user is not standing (`stat_imu`); `psi_w` = the median of the valid bearings of the last `windowS` 20 s (>= `minObs` 30 frames), clamped to +-25 deg, re-evaluated every `stepS` 0.2 s, held `holdS` 10 s, else 0 (`walkYawSource` `none`). Sign as the GPS estimator (+ = the walking axis right of the camera axis). `ego.walkingFrame`: `foe` | `gps` (v26.5.1's estimator) | `auto` (mobile only: `foe` when `ego.foe.auto` is true, else `gps`; shipped `ego.foe.auto` false, default frame `camera`) | `camera`; `walkYawSource` is `foe` | `gps` | `none`; `settings.walkingFrame.estimator`. GoPro / fisheye: never.

**Measured on 0014 (0-907 s, run `e7680c2e2761`):** FOE per frame: a verdict on 27,203 of 27,209 frames. `psi_w` (20 s median, gated): whole walk median -0.44 deg, **IQR 5.18 deg** (p10 -6.9, p90 +1.7); 0-450 s median -4.45 deg, **IQR 6.04 deg**; 450-907 s median +0.28 deg, **IQR 1.46 deg** (v26.5.1's GPS minus heading: IQR 17.1 deg; halves 9.5 / 13.6, medians -6.5 / +9.0). Variants on the same data: `windowS` 30 gives IQR 4.59 / 5.44 / 1.23; a gyro derotation of the flow did not help (not used). **Decision: `ego.foe.auto` stays false (`auto` = `gps`, default frame `camera`).** The whole-walk spread passes (< 6 deg), the stability test does not: the first half is 6.04 deg (> 6) and the two half medians differ by 4.7 deg (a step near 300 s: per-minute medians -6.2 .. -3.0 deg before it, about 0 after, +3 at the end). The GPS estimator moves the same way (-6.5 -> +9.0 deg) but is too noisy to say whether the harness really shifted. `ego.walkingFrame` `foe` is selectable. **Clocks** (collision `c14` `foe` vs `c10` camera frame, same items: same class and box): the quarter-hour clock of 50 % of the hazard-frames changes in 0-450 s and of 14.5 % in 450-907 s; speech 120 -> 114 lines, beeps 196 -> 208. Examples (speech at the same second): 135.2 s "cyclist at 11:15 in 4" -> "cyclist at 11:30 in 4"; 145.3 s "person at 1:30 in 3" -> "person at 1:45 in 3"; 209.5 s "person at 11:30 in 6" -> "person at 11:45 in 6"; 268.2 s "crosswalk at 10:45 in 12" -> "crosswalk at 11 in 12"; 454.7 s "cyclist approaching at 12:15 in 4" -> "... at 12:30 in 4"; 533.8 s "sidewalk blocked at 12:45, continues 11:45" -> "sidewalk blocked at 12:30, continues 11:45". Cells as angles on 0014, shipped defaults (`c16` vs W1's `c6`, same pass): speech 119 -> 120, beeps 173 -> 194 (v26.5.2 `c1`: 123 / 169); item-frames 78,052 -> 73,276 (c1: 78,044); 66 of 119 speech lines identical to `c6` (64 to `c1`). With `minComponentFraction` converted too (not shipped) it was 120 / 196, 56,322 item-frames, 55 identical. Attribution (extra passes, deleted): converting everything but `minComponentFraction`: 120 / 194; everything but `minComponentFraction`, the two `RowsBelowHorizon` keys and `anchorMinCells`: 121 / 181; the area keys alone: 110 / 178. `cells.skip` lists keys that keep their reference cells; **shipped: `["minComponentFraction", "distance.anchorMinCells"]`** (Opus review): the smallest-component filter removes segmentation noise and the anchor minimum is a sample count, both cell-scale by nature, not angular; converting `minComponentFraction` lost 28 % of the item-frames. Those two rows of the table are therefore NOT converted by default (their 0014 values stay 0.0004 / 150). `cells.mode` `off` reproduces `c6` bit for bit (0 of 5,442 frames differ, same events).

**v26.5.4: the step near 300 s, the shift detector, the decision.** `engine.egosignals.foe.detect_shifts` (binary segmentation of the `psi_w` series on 1 s samples: a split >= `ego.foe.shiftMinSegmentS` 60 s from each end, medians differing by >= `ego.foe.shiftMinDeg` 3 deg, gaining >= 0.5 deg per sample of absolute deviation; offline, diagnostic) and `segment_stats`; `walking_yaw_foe`'s `info` (hazards `settings.walkingFrame`) gains `shiftsS`, `segments` (`fromS`, `toS`, `medianDeg`, `iqrDeg`, `n`) and `segmentIqrDeg` (the largest). On 0014 (0-907 s): **one shift, at 309 s** (step 5.9 deg): segment 1-309 s median -5.71 deg, IQR 3.17 deg; 309-907 s median +0.22 deg, IQR 1.50 deg; whole walk IQR 4.99 deg. Evidence on the cause (per 20 s bins, hazards `ego` + the LiDAR plane + the gravity attitude): LiDAR plane camera height 1.34-1.48 m (1.41 before / 1.42 after 300 s), LiDAR plane pitch minus gravity pitch within +-1.3 deg all along (median +0.2 deg at 280-320 s), gravity roll 1.4-4.6 deg (2.9 before / 2.6 after), horizon y 0.366-0.426 around the step with no jump, no standing pause (`stat_imu` 0 from 270 to 330 s) and no heading jump (96.6-100.2 deg). So pitch, roll and height did not move: a harness shift here is a pure yaw of the phone against the body, which a ground plane cannot see (its normal carries no yaw). Frames at 285 s and 315 s: the street's vanishing point moves from 0.46 to 0.54 of the width (about +5 deg), the same direction and size as the FOE step. The GPS course minus heading (per 40 s) stays too noisy to confirm (-18 to +24 deg). **Decision: accepted.** By the v26.5.3 rule (IQR < 6 deg per stable segment between harness shifts, with a detector) both segments pass (3.17 / 1.50) and the whole walk passes (4.99); the earlier 6.04 deg first half was the step. The step is persistent (10 min on each side), so it is not scene bias; it is not a verified harness shift either (no sensor shows it): the caveat stays in the open points. The change is two config values (`ego.walkingFrame` `"auto"`, `ego.foe.auto` `true`; mobile rigs only: a fisheye run stays `camera`; a run without `motion.npz foe` gets psi_w 0 = the camera frame). Clocks, offline pass of 0014 (0-907 s, `foe` vs `camera`, same items matched by frame / class / box): the clock changes on 49.1 % of the hazard-frames in 0-450 s and 17.0 % in 450-907 s; speech 119 -> 104 lines, beeps 174 -> 182; 24 of 119 speech lines identical. Examples: 14.7 s "crosswalk at 11:30 in 12" -> "crosswalk at 11:45 in 12"; 25.5 s "obstacle at 11:15 in 7" -> "obstacle at 11:30 in 7"; 135.2 s "cyclist at 11:15 in 4" -> "cyclist at 11:30 in 4"; 136.3 s "cyclist at 11:45 moved away" -> "cyclist at 12 moved away"; 168.7 s "cyclist moving away at 11 in 4" -> "cyclist moving away at 11:15 in 4"; 178.3 s "crosswalk at 12 in 13" -> "crosswalk at 11:45 in 13"; 209.5 s "person at 11:30 in 5" -> "person at 11:45 in 6".

### 7.3h LiDAR range keeps the image distance; the speech / beep audit  (v26.5.4; `engine.worldmap.source`, `StaticMap.snap_solid`, `tools/speech_audit.py`)

**Audit** (v26.5.6: the labelling lives in `lab/stages/audit.py`, the tool is its CLI and keeps its re-exports; the Lab shows the labels, §8 `/audit`, §9.1) (`tools/speech_audit.py RUN [--collision cN | --config v26.5.1|v26.5.2|v26.5.3 [--set key=value ...]] [--json f] [--rows] [--keep f]`, `--compare a.json b.json`; run in the Lab container). It labels every object phrase and every `beeps` episode of a collision (a tone-majority label) with truth from the recording's LiDAR (`lab.stages.lidar.to_grid`: the item's outline on the depth grid, median `zMed` and near edge `zNear`, used with >= 8 returns and an item within 5.5 m), the world track (trusted, or seen >= 1 s) or the image track (>= 1 s continuous) and the lane (|lateral at the LiDAR depth| <= `laneHalf` + 0.7 m = `peopleBeside.besideMarginM`, or on a collision course): **real** (LiDAR within `max(1 step, 20%)` of the item's distance, or a confirmed track beyond LiDAR range), **wrong** (a confirmed item whose distance is off by more than that), **phantom** (no confirmed track and no LiDAR support, or no return in the item's base band while the sensor works at those rows), **beside** (a warning, role danger / final, for an item outside the lane and not on a collision course; context items are beside by design), **unknown** (no LiDAR coverage and a short track), **surface** (crosswalk / curb / sidewalk blocked, crosswalk-in / out beeps: not audited). `--config` re-runs the collision pass offline on the run (a throw-away collision dir, deleted again); `v26.5.2` and `v26.5.1` switch the later features off by overrides (`roles.{nearHold,sideHold,peopleBeside}.enabled "off"`, `cells.mode off`; v26.5.1 also `depth.lidar.mode off`, `depth.mobile.objectFactor 1`).

**`source.lidarNearM`** (5.0; 0 = off) and **`source.lidarShortM`** (0.3). On a mobile rig and a frame whose depth scale is the LiDAR's (`f.lid_scale`), an item whose image distance (`image_dl`, else its distance before the map) is within `lidarNearM` is never placed nearer than that image distance by more than `lidarShortM` by `map_source` (the map's nearest cell, the trusted world track) or by `StaticMap.snap_solid` (a solid snap that would move it nearer is skipped): the position is stretched back to the image distance along its own ray (bearing, clock, role, `map_cells` unchanged). Judged wall classes (`roles.mapJudgedClasses`) are untouched (clamping them lost 14 real wall beeps). a mobile run without LiDAR, `lidarNearM` 0: unchanged. Reason: against LiDAR the map / track distance of near items was short (static `map` p10 -0.92 m, mover `track` median -0.48 m, vs -0.21 / -0.02 m for the image depth).

### 7.3i Item depth reads the LiDAR; a judged wall is not farther than its image  (v26.5.5 W1; `engine.depthscale.scale.item_depth_m`, `LidarDepth.prefer_raw`, `engine.worldmap.source`)

Both mobile-only (a mobile rig AND a frame with a LiDAR scale `f.lid_scale`); a mobile run without LiDAR and the off switches below: unchanged (0 drift).

- **Item depth prefers the LiDAR pixels** (`depth.lidar.itemMaxM` 5.5, 0 = off; `itemMinCells` 3, `itemMinShare` 0.25, `itemThinCols` 8, `itemThinPercentile` 5). A STATIC item's depth was the median of the fused map under the lowest 25% of its mask rows. Two cases read the mono background or the object-factor-shrunk mono instead of the LiDAR that saw the item: (1) a thin item (pole, sign): its mask sits 2-3 depth columns off the LiDAR (camera / LiDAR parallax) and most mask pixels are the background (628.7 s: pole at 1.56 m read 2.89 m); (2) an item at 4-5 m: the fusion blends the LiDAR out over `nearM - blendM` .. `nearM` (4-5 m), so the mono x 0.75 object factor decides (596.8 / 622.5 s: obstacles at 4.8 / 5.0 m read 3.3 / 3.2 m; 4-5 m band over all static items: image / LiDAR median 0.91, |error| > 1 m on 16%). `LidarDepth.prefer_raw(lid)` = LiDAR / scale (raw units) where measured within `itemMaxM`, else NaN, set each frame as `LidarDepth.pref`; `item_depth_m(..., prefer, prefer_min)` takes, when >= `itemMinCells` of the selected pixels and >= `itemMinShare` of them carry it, the median of those (a mask <= `itemThinCols` depth columns wide: its `itemThinPercentile`-th percentile, the near edge), else the fused median as before. Movers are not touched (people / riders: their LiDAR pixels are dominated by the background and the change reordered track roles without a gain).
- **`source.lidarFarM`** (0.3; 0 = off), `engine.worldmap.source._keep_image_far`. A JUDGED wall (`roles.mapJudgedClasses`, face / edge test) is spoken at its nearest protruding FACE cell; the wall's edge cells alongside the path (nearer, not counted as a face) are not. With an image distance within `lidarNearM`, the face distance is pulled in to `image + lidarFarM` along its own ray (bearing, clock, role, `map_cells` unchanged). Against LiDAR the face read 0.8-2.9 m farther than the wall (10.2, 523.3, 613.0, 901.2 s of 0014); the image depth of a wall is its nearest part and agrees with LiDAR (median err 0.0 m). It only moves a face nearer, so it cannot silence a warning.
- **Not changed** (documented): phantom cyclists (168.7, 323.2 s) are real cyclists, see DECISIONS v26.5.5; 619.3 s (no LiDAR return on a "building" base band: a dark / glassy wall), 698.2 s (the mono image depth of the wall is 1.2 m too far, LiDAR sees it at 1.84 m: no LiDAR pixel preference for a wall that is mostly beyond range).

### 7.3a Distance source  (`distanceSource`; experiment)

Ground / depth distance sources, anchor modes, depth to metres. Moved to [`src/engine/depthscale/README.md`](../src/engine/depthscale/README.md).

### 7.3b Object distance and the horizon switch  (`distance.objectDistance`, `distance.useHorizon`; v26.2.3, `src/engine/groundfuse/`)

Object distance modes, the horizon switch and the lens ground. Moved to [`src/engine/groundfuse/README.md`](../src/engine/groundfuse/README.md).

### 7.4 Items

Items from the class grid; walls judged on the map, inside-solid, ghosts and coasting are in the worldmap and tracking READMEs. Moved to [`src/engine/detection/README.md`](../src/engine/detection/README.md); Moved to [`src/engine/worldmap/README.md`](../src/engine/worldmap/README.md); Moved to [`src/engine/tracking/README.md`](../src/engine/tracking/README.md).

### 7.5 Tracking

Greedy matching, pan-compensated person match, closing speed, track runs. Moved to [`src/engine/tracking/README.md`](../src/engine/tracking/README.md).

### 7.6 Ego motion

Cadence, stationary user and heading; speed witnesses and the ego speed. Moved to [`src/engine/egosignals/README.md`](../src/engine/egosignals/README.md); Moved to [`src/engine/egostate/README.md`](../src/engine/egostate/README.md).

### 7.7 Steps

`stepsTo` and how steps are spoken. Moved to [`src/engine/roles/README.md`](../src/engine/roles/README.md).

### 7.8 Moving vs. standing

Ground velocity, motion states, vehicles and people. Moved to [`src/engine/motion/README.md`](../src/engine/motion/README.md).

### 7.9 Roles  (one per item per frame)

Danger / feature / context / none, confirmation, no start silence. Moved to [`src/engine/roles/README.md`](../src/engine/roles/README.md).

### 7.10 Speech policy  (class `SpeechPolicy`)

One phrase per frame, priorities, gaps, templates, motion words, re-announcement. Moved to [`src/engine/speech/README.md`](../src/engine/speech/README.md).

### 7.11 World memory — object permanence  (class `_WorldMemory`)

Dead-reckoned pose and remembered objects. Moved to [`src/engine/memory/README.md`](../src/engine/memory/README.md).

### 7.11b World tracks — shadow mode  (`src/engine/worldtracks/`, `collision.json` `worldTracks`; v26.2.9)

Kalman world tracks; nothing feeds a decision. Moved to [`src/engine/worldtracks/README.md`](../src/engine/worldtracks/README.md).

### 7.11c Collision source and predictive speech  (`collision.json` `source`, `speech.predictive`; v26.2.11; `_map_source`, `_StaticMap.region`, `SpeechPolicy._compose`)

`source.mode` (image | map | track) in the worldmap README; predictive speech in the speech README. Moved to [`src/engine/worldmap/README.md`](../src/engine/worldmap/README.md); Moved to [`src/engine/speech/README.md`](../src/engine/speech/README.md).

### 7.11d v26.2.12 collision rules  (`collision.json`; all behind config keys, so every one can be A/B-ed through the re-run overrides and the v26.2.11 behaviour restored by switching them off)

Config-switchable v26.2.12-14 rules, each in the README of the model that owns it (defaults: pipeline; GPS step length: gait; trees: detection; distance jumps: tracking; voice, predictive, followed / known walls, moved away: speech; passing close: roles; own motion: motion; blocked: worldmap; whole component: output). Moved to [`src/engine/pipeline/README.md`](../src/engine/pipeline/README.md); Moved to [`src/engine/gait/README.md`](../src/engine/gait/README.md); Moved to [`src/engine/detection/README.md`](../src/engine/detection/README.md); Moved to [`src/engine/tracking/README.md`](../src/engine/tracking/README.md); Moved to [`src/engine/speech/README.md`](../src/engine/speech/README.md); Moved to [`src/engine/roles/README.md`](../src/engine/roles/README.md); Moved to [`src/engine/motion/README.md`](../src/engine/motion/README.md); Moved to [`src/engine/worldmap/README.md`](../src/engine/worldmap/README.md); Moved to [`src/engine/output/README.md`](../src/engine/output/README.md).

### 7.3h The phone's ground geometry: the tilted, wobbly camera  (v26.5.7; `engine.surface.horizon`, `engine.core.groundgeom`, `engine.egosignals`, `engine.worldmap.observer`, `tools/ground_lidar_check.py`)

On a **phone run** (always, since v26.6.4; a pinhole lens) the ground is placed by the camera's absolute tilt, not by an image horizon. (`horizon.mobileSource`, `mobilePitchOffsetDeg`, `mobileTilt` keep their names: they are the tunables of the one rig.)
- **Horizon** (`horizon.mobileSource` `"absolute"` (default) | `"image"` = the image estimate; v26.6.4: `horizon.source`, `HorizonGravity` (`"gravity"` / `"fused"`), `gravityWeight`, `levelTauS` are deleted): `HorizonAbsolute`, the row `(cy + fy tan(pitch + horizon.mobilePitchOffsetDeg)) / gh` of the K lens at the frame's own IMU pitch (+ = looking up). No image level, no EMA, no max step, **no clamp**: it is < 0 when the camera looks more than ~21 deg down and > 1 when it looks up; every reader treats a horizon outside the image as "all rows ground" (`FrameGeo.below`, the lane, the min-rows tests) and the `lane` polygon's far end is clipped to the image. `hazards.json`: `horizonY` (the absolute one), `horizonEstimated` true, `settings.horizonSource` `"absolute"`, `ego.horizonImageY` (the old image estimate, for reference). `horizon.mobilePitchOffsetDeg` (0): the constant mount offset to fit when the median of (IMU pitch - `ego.lidarPitchDeg`) is above 0.5 deg (0.25 deg on 0014).
- **Pitch / roll** (`ego.imu.mobilePitchSource` `"grav"` (default: the phone's CoreMotion gravity vector, `sensors.grav`) | `"accl"` (the 0.5 s low-passed accelerometer); `ego.imu.mobileTimeOffsetS` -0.025: the video frame at t shows what the IMU felt at t + off): evaluated by linear interpolation at the motion track's times (`series.sensor_series`); with `"accl"` and 0.0 exactly the v26.5.6 sample-before-the-frame. `ego.pitchRateDegS` (mobile only): `|d pitch / dt|` over +-50 ms, the wobble of the frame.
- **Tilted pinhole** (`horizon.mobileTilt` true; needs depth distances): `frame_geometry(..., tilt=True)` builds the lens `Geometry` of the K lens (`FrameGeo.lens`, `FrameGeo.tilt`); `ground_dist` / `lateral_of` then go through `ground_point` / `lateral_at` with the pitch the horizon implies; the camera height of the frame geometry is the LiDAR plane's (`_camera_height_m`) and is NOT multiplied by the gait scale k; the lane's pixel half width is `cos(phi)` x the level formula's (`phi = atan((cy - horizon gh) / fy)`). `hazards.json settings.groundGeometry` `"tilt"`: `engine.worldmap.observer.Observer` (`settings_from_hazards` forwards it) projects the map's surfaces with `ground_pixel`, takes the depth of an object base as z and turns it into the forward distance `z (cos phi - yn sin phi)`, places wall faces at the ground contact of their base row (`faceGroundContact`) and uses the frame's LiDAR camera height (`ego.cameraHeightM` with source `"lidar"`, else the setting). `Observer.ground_xy(row, col, horizon, cam_h)` = (forward m, camera-axis lateral m) of a grid position by the run's own geometry.
- **Roll** (`ego.mobileRollCorrect` true; `ego.rollCorrect` stays false for every rig): `ego.rollCorrectDeg` (the gravity roll) is undone by the K lens ground geometry (items `FrameGeo.lens.roll`, the map `Observer.geo.roll`).
- **Ground features** (`distance.mobileFeatureGround` true; tilt on): items of the group `feature` (crosswalk, curb, pothole) keep the tilted ground distance of their contact row instead of the scaled mono depth (`depthM` still reports it).
- **Closing speed:** with the absolute horizon a track's history rows are stored relative to their own frame's horizon (`contact_y_raw - horizon`) and `closing_mps` is called with horizon 0.
- **Map wobble weight** (`worldmap.wobbleDegPerS` 0 = off, `wobbleFreeDegPerS` 0): the surface votes of a frame x `1 / (1 + (max(0, rate - free) / wobbleDegPerS)^2)`, `rate` = `ego.pitchRateDegS`. Shipped off (it lowers the surfaces behind walls but the map's self-agreement falls from 0.86 to 0.66-0.73).
- **Tool:** `tools/ground_lidar_check.py RUN [--collision cN | --set k=v ... [--wm k=v ...]] [--t a,b] [--keep DIR | --reuse DIR] [--no-map | --no-pixels]`: per range band (1-2, 2-3, 3-5, 5-8, 8-12, 12-20 m) the median signed relative error and the p90 of the magnitude of the forward distance the geometry puts a surface-class pixel at against the LiDAR-scaled depth (the map's near fusion x `depthScale`, rotated by the frame's LiDAR plane pitch), overall, by image third and by wobble half (|d pitch / dt| below / above its median); the lateral error by third; the IMU - LiDAR pitch; the through-face ray share and the map self-agreement. `tools/offline_pass.py` runs a collision (+ map) pass in memory and a scratch directory: no collision id, `run.json` untouched. Numbers of 0014: DECISIONS v26.5.7.
- **Fixture** `iphone0014_review1` (`tests/fixtures/`; `tests/replay.py` rebuilds the K lens, the sensors' extras and the LiDAR provider from `w<i>_lidar`): the first iPhone review, two cold windows 0-30 s and 55-85 s.

### 7.3j Phone rules of review 2  (v26.5.8; `collision.json` `blocked`, `blocked.mobile`, `speech.{blockedDup,silent,thinDefer,away.startMinMps}`, `roles.thinPole`; `worldmap.json` `hiddenBandM`, `tilt`; `lab/store/constants.MOBILE_RESAMPLE`)
- **Blockage phrase (all rigs):** "<blocker> blocking at <clock> in <steps>[, continues <clock>]" for a wall-type blocker (`blocked.blockerLabels`), "<walkway> blocked at <clock> in <steps>[, continues <clock>]" for an obstacle standing on the walkway; the walkway is named only when the blockage stands on it. Steps = the blockage's near evidence at speaking time (not predicted). Event `blocked` adds `blocker`, `walkway`, `nearM`.
- **Always on** (the former `"mobile"` switches, `true` in `collision.json` since v26.6.4): free ray to the near edge + `passDepthM`, `freeWaitS`; `blockedDup`; `silent` (receding / not-closing movers outside lane + 0.7 m with no collision; static obstacle-class context items beyond 1.5 m lateral); `away.startMinMps`; `roles.thinPole`; `thinDefer`.
- **Map (phone):** a run with `groundGeometry` "tilt" reads `worldmap.json` `tilt` over the shared keys: occluders building + barrier wall, `surfaceHiddenFactor` 0, `hiddenThicknessM` 0, `hiddenBandM` 20 (behind a face the frame sees, its ground labels yield and stored surface votes are cut; bearings the face does not span are untouched).
- **Input (phone):** a recording with telemetry is letterboxed with `INTER_AREA` (`inputSpec.resample` "area"); others bilinear ("linear").

### 7.3k Phone rules of reviews 3 + 4  (v26.5.9; `collision.json` `distance.groundCheck`, `personSplit.depthRatio`, `motion.trust`, `tracking.relink`, `speech.{away.warnedGate,away.minGapS,away.neverWarned,away.passedMps,noCut,sameWall,sideBeep,blockedTake}`, `roles.{featuresFixedLane,featuresFixedLaneClasses,peopleBeside.intoWithinS}`, `blocked.freeChoice`)
- **Far distance (phone):** person / rider / vehicle beyond `distance.groundCheck.fromM` 5 m (the LiDAR anchor's reach) whose depth distance and ground-contact distance (tilted geometry, contact ≥ `minRowsBelowHorizon` rows below the horizon, ≤ `maxGroundM` 40) differ by more than `maxRatio` 1.25 take the ground distance (`mode` "replace"; `distanceSource` "ground"). No item with raw depth ≤ 5 m is ever replaced.
- **Depth split (phone):** a people / rider component is cut between column groups whose raw-depth medians differ by > `personSplit.depthRatio` 1.5 (the near part keeps the contact).
- **Mover trust (phone, `motion.trust`):** approaching / moving away / near pass / side / closing are withdrawn when a robust (Theil-Sen, `windowS` 1 s) distance slope or the bbox-height loom contradicts them, or the distance jumped (`jumpMps` per class); too little history is no contradiction unless `strict` (off).
- **Re-link (phone, `tracking.relink`):** a new mover track of the same class within `relinkS` 1 s and `relinkM` 1.5 m (or `relinkBearingDeg` 10° when clipped / beyond `farM` 15 m) continues the lost one (same id) or inherits a live rider / vehicle's history and said state.
- **One notification per object (phone):** "moved away" only for an object warned about, ≥ `away.minGapS` 3 s after the warning, not for a rider / vehicle that has passed (`away.passedMps`); `neverWarned` true drops never-warned ones. A new rider with unknown motion waits 1 s (`motion.trust.holdFastS`, unless ≤ `holdMinSteps`); one moving away is silent. A person beside the lane is spoken only if inside lane + margin within `roles.peopleBeside.intoWithinS` 2 s.
- **Composition (phone):** `blockedTake`: the obstacle that is the blocker is said as the blockage phrase at its first moment; `blocked.mobile.freeChoice` "group": free direction = middle of the widest run of free rays; `noCut`: a danger phrase waits for the phrase being spoken (≤ `maxHoldS` 1.5 s; collision-final and beeps don't wait) or merges into it; `sameWall`: an item within `worldM` 2.5 m of a wall already said (`holdS` 30 s) is not said again under another label; `sideBeep`: a building / barrier beside the path within `steps` 2 and `lateralM` 2.5 is a soft beep, not speech.
- **Features keep the fixed lane (all rigs):** `roles.featuresFixedLane` with `featuresFixedLaneClasses` ["crosswalk"]: those features are judged on `laneHalfWidthM`, not the danger cone (= `dangerConeFromM` 0 for them).

### 7.3l The user's answers A-L  (v26.5.10; `blocked.mobile`, `speech.noCut`, `speech.away.neverWarned` false)
- **Blockage number (phone):** the near edge of the blockage evidence, advanced by `speech.predictive` to the moment the number is spoken (as every other phrase).
- **Blockage at first sight (phone):** when its phrase takes the blocker, it is said 1.0 s after first sight with that moment's free direction ("…, continues <clock>"), else without.
- **Merged phrase (phone):** a danger due while a feature phrase is spoken is appended to that phrase ("crosswalk at … in N, pole at 12 in 6"); the Lab event keeps the feature's time. The device must append to the utterance being spoken (the danger part is never spoken before it was due).

### 7.3m Review 5: movers  (v26.5.11; `motion.robust`, `roles.approach*`, `motion.cut.warnedS`, `tracking.relink` person; phone only)
- **Robust approach (phone):** a person's closing is a Theil-Sen fit over 1.5 s of its track's samples (re-linked fragments inherit them; distance jumps are outliers, not resets) with a looming cross-check; `Item.robust` "approach" / "recede", `robust_m` (fitted distance), `robust_lat`.
- **Approaching people from 20 steps (phone):** danger up to `roles.approachDangerSteps` 20 when the predicted lateral at the meeting is within `roles.approachLateralM` 1.8 m; others keep `movingDangerSteps` 10. The step test and the spoken number use `robust_m`, predicted to the moment the number is spoken. Beeps unchanged.
- **Receding movers are silent (phone):** a person / rider measured receding gets no phrase and no beeps until its closing turns positive (turned back / stopped in the path).
- **Warned cuts (phone):** no "cutting in front" for an object (incl. re-linked fragments) that had a danger phrase or collision beeps within `motion.cut.warnedS` 6 s.

### 7.3n Surfaces from observed traffic  (`src/engine/worldmap/traffic.py`, `fusion.py`; `worldmap.json traffic`, `collision.json body.surfaces.mapSurface`; v26.5.13)

- On for every run (`traffic.mode` `"on"`; `"mobile"` / `"all"` of the frozen config read as on; `"off"` = off). Seen, moving (>= 0.3 m/s) person / cyclist / vehicle world tracks with sigma <= 2 m are deposited at the map pose + their (fwd, right) metres, weight 1 if trusted else (0.5 / sigma)^2 (crowded-street tracks are rarely trusted).
- Strips (>= 4 m long, continuous, >= 3 aligned travellers, >= 6 s) imply: sidewalk (people / cyclists, no vehicles majority), bike lane (>= 60 % cyclists), road (>= 60 % vehicles).
- **Authority (user answer 2026-12-17):** the inferred surface replaces a cell's surface only where segmentation is unsure: top-class share < `maxShare` 0.6 (`strongMaxShare` 0.8 in a strip with >= 8 tracks), below the vote floor, `void ground`, or a split between walkable groups. Never an object / wall. **Safety (`keepGroup` "road"):** a road-group cell (road, crosswalk, rail, parking ...) is never turned walkable; only an inferred road may replace it. The pose alignment never reads inferred surfaces.
- Output: `worldmap.npz` `traffic` (uint8: dominant family bits 0-1, strip << 2, replaced << 6) + `trafficTable` (15 x 5: people, bikes, vehicles, class id, seconds); `surface_at(..., inferred=True)` for walkway labels. Spoken region: the map surface under the lane replaces the image seed vote only when that vote is < 0.6 and >= 40 inferred cells ahead (0.5-3 m) agree (`mapSurface`).
- Lab: world-map "Traffic" toggle (in the `wm-toggles` bar), `GET /api/runs/{id}/worldmap/traffic/{index}.png`, cell line "inferred: sidewalk (people 14, bikes 2)".

### 7.3p Causal setup: the Lab runs the phone's workflow  (v26.6.0; `engine.pipeline.live.CausalRunner`, `engine.pipeline.stages.ego_series` / `walking_frame`, `collision.json` `ego.setup*`, `speech.noCut.unspoken`)

- **`ego.setup`** `"causal"` (the default, all recordings) | `"whole"` (the v26.5 whole-run setup, an A/B override; a config without the key, e.g. the frozen device config `hkm-v26.5.22.json`, means `"whole"`). Causal mirrors the phone's `LiveRunner` (`Apple/.../Live/Pipeline/LiveRunner.swift`):
  - **ready:** frames are analysed from the first frame with ≥ 2 motion samples and, when the sensors have gyro / accelerometer arrays, ≥ 200 gyro and ≥ 100 accelerometer samples within the motion span ± 6 s. Frames before it are **warm-up** frames: `hazards.json` keeps a placeholder frame (`"skipped": true`, no hazards; the world map, LiDAR audit and player index frames against `grids`) and they give no speech, beeps or tones; a placeholder has the keys of a real frame (`worldTracks: []`, `corridor: null`); the player finds the frame of a media time with a 2 ms tolerance (`util.frameAt`: phone frame times sit just after the proxy's presentation times); `hazards.settings.egoSetup = {"mode": "causal", "warmupFrames": n}` (causal only).
  - **first ready frame:** the full `setup()` on the data so far (the whole-run GPS step may be tried; it needs ≥ 60 s of good GPS, so it practically never applies).
  - **every later frame:** motion cropped to `[t − setupWindowS, t]` (30 s), sensors to `[t − setupWindowS − setupSensorMarginS, cutoff]` (6 s margin, keeping `frame_t` / `frame_K` and flags), then `ego_series(s, gps_step=False)` + `walking_frame(s)` rebuilt; the cumulative headings (`hcum`, `flow_hcum`) are stitched at the previous frame so they continue. The step length stays the prior × the online `GpsSpeedScale`.
  - **sensor cutoff:** `sensor_cutoff_t` (per frame, from the sidecar, §5) or `t + ego.setupSensorLeadS` (0.10 s; the phone starts analysing a frame 0.09-0.11 s after its capture, measured on 0024 / 0026).
  - **tones** are streamed per frame like the phone (each stream keeps a mark; the newest frame's span is the median frame interval so far); `events.json` holds the streamed list.
  - **fallbacks to `"whole"`:** no motion track, `ego.poseSource` `"fused"` (the fused EKF is a whole-run pass until v26.6.11; `legacy` / `arkit` / `auto` stay causal), or a run that never gets ready.
  - **cost:** about 37 ms p50 / 55 ms p90 per frame for the rebuild (0024, CPU), after hoisting the cadence spectrum constants (`egosignals.cadence`, bit-identical).
- **`speech.noCut.unspoken`** (default true; missing = false): when a later phrase is merged into an earlier one (`noCut` retro merge into a feature phrase, or a merge into a queued danger phrase), the policy still merges the text in place for its timing (`speaking_until`), but the phone speaks the phrase as emitted, so the export writes `text` = the phrase as emitted, `unspoken` = the merged part(s) (joined with ", "), `merged: true` (§7.15). The Lab player speaks `text` only; review, compare and App-vs-Lab rows show `unspoken` greyed out ("not spoken (noCut)"); `compare-app` matches on `text`.

### 7.3o Depth profiles: each depth model has its own calibration and correction rules  (v26.5.20; `common/config/collision.json` `depthProfiles`, `depth.profile`, `depth.anchor`; `engine.core.config.apply_depth_profile`, `lab.stages.collision`)

- **Rule (user, 2026-12-21):** every depth configuration (variant) has its own calibration and correction rule set; a constant fitted on DA2 is never applied to another model. A new depth model gets its own profile, calibrated before any A/B.
- **`depthProfiles`** (top level of `collision.json`): `{<profile name>: {<dotted collision key>: value}}`, one entry per depth variant that has its own rules. Since v26.5.21 there is ONE profile, **`hkm`** (DA2, `hkm-depth` and `hkm-depth-plane` and their profiles are gone). A variant without an entry (`da3-*`, `unidepth-v2-s`, `student*`) keeps the base values. **The base values of `collision.json` (planeTrack gain 0.96 / gamma 3.5 / hRefUnits 2.46, `depth.mobile.objectFactor(NoLidar)` 0.75, empty curves, `groundDepth` range-error prior curve) were tuned on DA2.** They stay as the base because `student-plane` (anchor `plane`) and the other variants read them and the no-depth passes must not move; `hkm` overrides all of them in its profile. **Key list** (the profile restates all of it, so it is readable on its own): `distance.planeTrack.{enabled, gain, gamma, hRefUnits}`, `depth.mobile.{objectFactor, objectFactorNoLidar}`, `depth.mobile.noLidar.curve`, `depth.mobile.lidar.farCurve`, `calibration.noLidar.{heightScale, heightOffsetM, stepMargin}`, `distance.groundCheck.noLidar.{enabled, fromM, toM, maxRatio, weight}`. Not in the list (fitted for DA2 or the base, left as they are, see DECISIONS v26.5.20): `distance.groundDepth.*` (the DA2 range-error prior curve), `distance.planeTrack.{emaSeconds, minFraction}`.
- **Which profile:** the collision override `depth.profile` (a name in `depthProfiles`; 422 for an unknown one), else the config's `depth.profile` (default `""`), else the run's depth variant (`request.depth`; a stored `hkm-depth` / `hkm-depth-plane` reads as `hkm`, `lab.store.constants.canonical_depth`). `collision.json` `resolved.depthProfile` records the profile applied (absent when none).
- **Precedence: base config < profile < run overrides.** `lab.stages.collision.collision_pass` merges the profile over the base config (`lab.collisions.apply_depth_profile`), validates the run overrides against that, and applies them over it. A run override of a profile key wins; a profile key is never a run override (the collision `overrides` stored in `collision.json` stay what the user sent).
- **`depth.anchor`** (default `""` = the stored map's own anchor): `per-frame | initial | plane | plane-lidar | none` forces the anchor mode of the stored depth map in the collision pass.
- **`hkm` = anchor `plane-lidar` (v26.5.21).** The engine resolves it at setup (`engine.depthscale.nolidar.resolve_anchor`): on a mobile rig that READS a LiDAR (`lidar` given to `run_collision` and `depth.lidar.mode` not `off`) it is the `plane` anchor with the LiDAR scale / fusion exactly as `hkm-depth-plane` ran (`depthAnchorMode` in the ego block says `plane`); otherwise (no LiDAR file, LiDAR dropped or off) it is `none`: the model's metric metres as they are, **no plane fit, no plane tracking (also `distance.planeTrack.enabled` false in the profile), no gravity needed**, plus `depth.mobile.noLidar.curve`. A stored `hkm` map's `depth.npz` `anchor` field reads `plane-lidar`.
- **`depth.mobile.lidar.farCurve`** (v26.5.21; `[[d, factor], ...]`, default `[]` = off): on a LiDAR pass, a depth item whose scaled distance is beyond the fusion blend (`depth.lidar.nearM + blendM` = 6 m) is multiplied by `far_factor`: 1.0 up to 6 m, a linear ramp to the first knot when it lies beyond 6 m, linear between knots, flat beyond the last. Applied after the ground check, before the lateral is rescaled; lane parts skip; ground features keep the tilted ground ray; only frames whose scale is the LiDAR's (`lid_scale`). No-LiDAR passes read `noLidar.curve` instead (the two never act together).
- **hkm profile values (v26.5.21; fitted on 0014 / 0018 / 0019 against the LiDAR hindsight truth, leave-one-recording-out, 0021 held out; DECISIONS v26.5.21):** planeTrack `enabled` false (gain 1.0, gamma 1.0, hRefUnits 1.37, unused), objectFactor(NoLidar) 1.0 (the LORO check rejected the fitted factors), `noLidar.curve` [[1, 1.0145], [3, 1.0], [6, 0.978], [10, 0.9449]] (flat beyond 10 m; the same fit as `hkm-depth` of v26.5.20, re-fitted from scratch on the new code path with an identical result), `lidar.farCurve` [[6, 0.9983], [8, 0.9735], [10, 0.9621]] (flat beyond 10 m; kept by the 0.5 % / 2-of-3 rule: 3 of 3 held-out recordings improve, pooled score 1.850 -> 1.784). Every other profile key is neutral (1.0 / 0.0 / off).

### 7.17 Device sensors  (`src/engine/egosignals/`, `lab/store/recordings.py` `sensors_for`, `collision.json` `ego.*` / `horizon`; v26.2.11)

Phone gyro / accel / GPS, heading, cadence, gravity (egosignals); the one-pose rule (memory). Moved to [`src/engine/egosignals/README.md`](../src/engine/egosignals/README.md); Moved to [`src/engine/memory/README.md`](../src/engine/memory/README.md).

### 7.12 Path change

A turn: sustained heading change against a slow reference. Moved to [`src/engine/egostate/README.md`](../src/engine/egostate/README.md).

### 7.13 Beeps (parking-sensor)

Parking-sensor beeps, sound kinds, proximity chirp, crosswalk tones. Moved to [`src/engine/sounds/README.md`](../src/engine/sounds/README.md).

### 7.14 Surface  (class `_SurfaceTracker`)

Adopted-surface rules (majority, persistence, crossing evidence). Moved to [`src/engine/surface/README.md`](../src/engine/surface/README.md).

### 7.15 Output  (`hazards.json`, `events.json`)

**`hazards.json`**
```jsonc
{"version": "v26.1.13",
 "settings": {"mount": "chest", "hfovDeg": 65.0, "cameraHeightM": 1.3, "stepLengthM": null,
              "laneHalfWidthM": 0.6, "priorStepLengthM": 0.7,   // priorStepLengthM = the step length actually used
              "objectDistance": "depth", "useHorizon": true,   // v26.2.3 (§7.3b); the world map reads both
              "ego": {"poseSource": "fused", "poseSourceEffective": "fused", "speedModel": "rule", "speedModelEffective": "rule",
                      "fuse": {"counts": {"gps": {"used": 150, "rejected": 2}, "...": {}}, "gpsOriginDeg": -178.0}}},   // v26.4.4: only when ego.poseSource != "legacy"; poseSourceEffective "legacy" + "fallback" when there are no sensors
 "gridW": 240, "gridH": 135, "egoAvailable": true,                // egoAvailable = a motion track was used
 // portrait runs only: "window": {"c0": 82, "cols": 76, "x0": 1312, "y0": 0, "w": 1215, "h": 2160, "srcW": 3840, "srcH": 2160}
 "frames": [{
   "index": 0, "t": 60.0,
   "horizonY": 0.452, "horizonEstimated": true,
   "region": {"surface": "bikeLane", "label": "bike lane",
              "rows": [[0.70, 0.21, 0.83], [0.73, 0.18, 0.86], ...]},   // [y, left, right], every 4th grid row, bottom→top; this is the model's region of this frame
   "lane": [[0.41, 1.0], [0.59, 1.0], [0.53, 0.58], [0.47, 0.58]],    // danger-lane polygon, near→far at dangerSteps × step length
   "ego": {"speedMps": 1.32, "cadenceHz": 1.85, "stepLengthM": 0.7, "headingDeg": -3.2, "stationary": false,    // stationary: v26.1.11, speedMps is 0 while true
           "scale": 1.62, "scaleSource": "gait",                       // gait | prior | none
           "depthAnchor": 6.1, "depthScale": 7.3, "depthScaleSource": "gait",   // depthScale = c × anchor, metres per relative unit (null = unusable); gait | ground | metric | none
           "estimated": {"speed": true, "cadence": true, "stepLength": false},
           "poseX": 12.31, "poseY": 40.07, "poseSigmaM": 1.9, "poseSource": "fused"},   // v26.4.4: only with ego.poseSource "fused" (m in the start frame, heading 0 = +y; sigma = the filter's position uncertainty); absent for "legacy"
           // v26.6.7: with the ARKit pose (`ego.poseSource` "arkit" / "auto" on an ARKit recording) `ego` carries only "poseX" / "poseY" (m in the start frame of the first ARKit segment, x right, y forward; absent in a later segment and before the first pose), and `settings.ego` = {"poseSource", "poseSourceEffective": "arkit"}
           // v26.6.8: only with `worldmap.poseFrom` "arkit" `ego` also carries "poseFrameDeg" (deg, the run's heading of the start frame's forward; with it the world map places the ARKit position, `src/engine/worldmap/README.md`)
   "pathChange": false,
   "depthCorrection": {"ref": 1.45, "sigmaRows": 0.62, "curve": [[4.1, 1.0], [9.8, 0.98], [14.2, 0.7]]},   // v26.2.3 (§7.3b, objectDistance != depth): ref q, horizon jitter in rows, rho(depth m); the map reads it
   "faceEdgeLines": {"left": null, "right": {"a": 1.45, "b": -0.1, "angleDeg": -5.7, "n": 114}},   // v26.2.2: the fitted wall lines of the frame (right = a + b x ahead)
   "corridor": {"nearestM": 5.6, "nearestSteps": 8.0, "className": "pole"},   // v26.2.1 (staticSource "map"): the nearest object cell of the world map in the walking corridor, or null
   "hazards": [                                                        // all items, nearest first (by steps)
     {"trackId": 3, "className": "pole", "group": "static", "label": "pole", "role": "danger", "moving": false,
      "bbox": [0.48, 0.52, 0.55, 0.81], "contactY": 0.81, "bearingDeg": 4.1, "clock": 12, "clockText": "12:15", "pan": 0.07,
      "distanceM": 5.6, "depthM": 5.9, "lateralM": 0.21, "stepsTo": 8.0, "closingMps": 1.3, "urgency": "danger",
      "areaFrac": 0.012, "collision": true, "latVelMps": null,   // own sideways velocity (m/s, + = right, raw, before the deadband), null = unknown
      "crossMps": null,                 // speed across the line of sight from the bearing rate (m/s, + = right), null = unknown (v26.1.12)
      "distanceSource": "fused", "rawDepthM": 11.8, "groundM": 14.9,   // v26.2.3 (objectDistance != depth, depth runs): depth | ground | fused; the scaled depth before the correction; the ground ray in depth metres (null outside contact / band)
      "lanePart": true,                 // only present (and true) on the extra item of a wall/building whose base crosses the lane (§7.4; staticSource "image" only); track ids ≥ 1000000
      "source": "map", "mapCells": 12,  // v26.2.1 (staticSource "map", static items): "map" = judged on the world map (mapCells = cells in the corridor core), "image" = its contact point
      "imageDistanceM": 1.9, "imageLateralM": 1.9,   // only when the map measurement replaced the image's
      "faceEdge": {"verdict": "face", "face": 5, "edge": 1, "none": 0, "cells": 6, "nearestFaceM": 7.1, "lines": {"left": null, "right": {"a": 1.45, "b": -0.1}}, "faceCells": [[7.1, 0.3]], "edgeCells": []},   // v26.2.2: the face / edge test (§7.4) of a static item with corridor cells
      "insideSolid": true, "solidCorrected": true, "rawDistanceM": 9.1,   // v26.2.2: snapped to the near border of a solid area (§7.4)
      "coasting": true,                 // v26.2.2: a mover that left the image, predicted on its last world velocity (§7.4)
      "ghost": true,                    // only on a ghost (§7.4): the image lost the item, the map still holds it
      "outline": [[0.48, 0.52], [0.55, 0.52], [0.55, 0.81], [0.48, 0.81]]}
   ]}]}
```
- Top level also has `"projection"` (the fixed label `"rectilinear"`), `"distanceSource"` and (v26.2.2) `"coast"`. `depthM` is present only when the run has depth (null for an item without valid depth pixels).
- `region` is null when there is no surface. `moving` is `true/false/null` for moving-group items (null = unknown), `false` otherwise. `closingMps` is null when unknown. `urgency` ∈ `none | danger | final`.
- `ego` fields are null when unknown. `estimated.stepLength` is always false.
- `outline` (items with `role != "none"` only): the outer contour of the item's own connected component, traced on the grid in pixel-corner coordinates (so its extent equals `bbox`), simplified with Douglas–Peucker (epsilon 0.75 grid px, growing ×1.25 until ≤ 32 points), concavities kept, normalised and rounded to 4 decimals. Pure numpy/scipy. Role `none` items carry no outline to keep `hazards.json` small.

**`events.json`** — sorted by `t` (speech before beeps before tones at equal `t`):
```jsonc
{"version": "v26.1.16", "events": [
  {"t": 61.2, "type": "speech", "role": "context", "text": "building at 2 in 6", "trackId": 5, "urgency": "none", "clock": 2, "pan": 0.48},
  {"t": 64.0, "type": "speech", "role": "danger", "text": "pole at 12 in 8", "trackId": 3, "urgency": "danger", "clock": 12, "pan": 0.07},
  {"t": 66.1, "type": "speech", "role": "feature", "text": "crosswalk at 12 in 6", "unspoken": "pole at 12 in 5", "merged": true, "...": "..."},   // v26.6.0 §7.3p: unspoken = merged later, never spoken
  {"t": 64.0, "type": "tone", "kind": "collision-center", "role": "danger", "trackId": 3, "urgency": "danger", "pan": 0.07, "frequencyHz": 880.0, "durationSeconds": 0.08},
  {"t": 64.0, "tEnd": 67.4, "type": "beeps", "kind": "collision-center", "role": "danger", "trackId": 3, "label": "pole", "clock": 12, "minSteps": 2.0,
   "urgency": "final", "text": "beeps · center · pole at 12 · 8→2 steps"},
  {"t": 78.2, "type": "tone", "kind": "proximity", "role": "danger", "trackId": 7, "urgency": "danger", "pan": 0.4, "frequencyHz": 440.0, "durationSeconds": 0.12,
   "gain": 0.25, "chirp": {"count": 2, "gapSeconds": 0.1, "attackSeconds": 0.04}},
  {"t": 78.2, "tEnd": 78.5, "type": "beeps", "kind": "proximity", "role": "danger", "trackId": 7, "label": "person", "clock": 1, "minSteps": 4.0,
   "urgency": "danger", "text": "soft · person at 1 · 4 steps"},
  {"t": 41.33, "type": "tone", "kind": "crosswalk-in", "role": "feature", "urgency": "none", "pan": 0.0, "frequencyHz": 330.0, "durationSeconds": 0.6,
   "gain": 0.5, "chirp": {"count": 1, "gapSeconds": 0.0, "attackSeconds": 0.03}},
  {"t": 41.33, "tEnd": 41.93, "type": "beeps", "kind": "crosswalk-in", "role": "feature", "urgency": "none", "text": "⇥ crosswalk in · one deep tone"}
]}
```
- Speech and beeps events carry `clockText` next to `clock` (the whole hour, kept for back-compat).
- Speech `role` ∈ `context | surface | feature | danger | final`; surface events have `trackId: null`, `clock: null`, `pan: 0`.
- `tone` events drive the audio; `beeps` events (one per episode) are what the review panel and the timeline use. The `beeps` `text` is `beeps · <left|center|right> · <label> at <clockText> · <first>→<min> steps` (`<n> steps` when equal; v26.1.16: the side is the sector of the kind), with the label/clock of the nearest moment; a `kind: "proximity"` episode starts `soft ·` instead of `beeps · <side> ·`. `kind` is `collision-left`, `collision-center`, `collision-right`, `proximity`, `crosswalk-in` or `crosswalk-out` on both event types (§7.13; runs made before v26.1.16 have `collision`, `crosswalk-enter`, `crosswalk-exit`, which the player and the review panel still understand); the crosswalk episodes have no track, label or clock.

### 7.16 Sound profile  (`lab/features/sounds.py`, `collision.resolve_sounds`; v26.1.16)

The Lab-wide sound profile and its REST endpoints. Moved to [`lab/features/README.md`](features/README.md).



## 8. REST API  (`lab/server.py` composition root, routers in `lab/api/`, FastAPI)

Endpoints are plain `def` (threadpool). JSON responses are gzip-compressed (`minimum_size=1024`) except `/media/*` and `*.png`. Errors are `{"detail": "..."}`.

| Method + path | Body / query | Returns |
|---|---|---|
| `GET /` | | `lab/static/index.html` (static files under `/static/*`); both send `Cache-Control: no-cache` (revalidated on every load, ETag keeps it cheap: browsers must not heuristically cache `app.js` / `js/*.js`) |
| `GET /api/version` | | `{"version", "since", "lastWipe"}` (§11) |
| `GET /api/recordings` | | `[Recording]` (§3) |
| `POST /api/recordings/{id}/proxy` | | proxy status; starts a build if missing/error |
| `GET` / `HEAD /media/{id}.mp4` | | the proxy file (Range requests); 404 if not ready |
| `GET /api/recordings/{id}/settings` | | Settings (§4) + `"resolved": {"hfovDeg", "projection" (the fixed label `"rectilinear"` since v26.6.3), "lens" (v26.5.1, only with a telemetry K, §7.3c), "cameraHeightM", "stepLengthM" (null = prior), "horizon", "userHeightM", "stepRatio" (v26.5.12), "cameraLocation", "cameraSide", "lateralOffsetM", "objectDistance", "useHorizon"}` (from `collision.resolve_settings`) |
| `PUT /api/recordings/{id}/settings` | Settings | same as GET; 422 on invalid |
| `GET /api/config/collision` | | the contents of collision.json |
| `GET /api/models` | | `{"models": [{"path","name","default"}], "profiles": ["544p", ..., "736p"], "depthModels": ["none", "da3-small", "da3-base", "unidepth-v2-s", "student", "student-plane", "hkm"]}` (the resolutions the UI offers; legacy names are accepted by `POST /api/runs` but not listed) |
| `POST /api/runs` | run request (§5; optional `"device": "gpu"\|"cpu"`, default `gpu`; optional `"force": true`; optional `"frameTimes": [s, ...]` or `"frameTimesFrom": "<sidecar>"` instead of a rate, §5) | `run.json`; queued, or the existing in-flight run, or the done run with `"reused": true` (response only); `force` re-runs a finished run under the same id; 409 / 422 as in §5 |
| `GET /api/recordings/{id}/live` | | v26.5.22 (HKA26.2 L2, §9.6): the app's `.live.jsonl` on the video clock: `{recording, firstFrameHostT, header, end, truncated, counts: {speech, tone, beeps, skipped}, latency: {count, medianS, p90S, maxS}, events}`. Event `t` = `frameT - firstFrameHostT` (the Lab's `events.json` `t`; the line's `t` when it has no `frameT`), `hostT` = the line's host `t`, `tEnd` of a beeps episode shifted with it, `latencyS` = `spokenT` (speech) / `playedT` (tone) - `frameT` (null for beeps, skipped lines, missing times); the other fields of the line are kept. A truncated last line is skipped, a missing `end` line is `truncated: true`. 404 for an unknown recording or one without a live sidecar |
| `GET /api/recordings/{id}/timings` | | v26.5.22 (§9.6): the cost of the app's workflow from `.timings.jsonl`: `{recording, firstFrameHostT, header {spec, device, os, labVersion, configSha256, models, scheduler}, end, truncated, frames, spanS, stages [{stage, count, p50, p90, mean, max}] (ms, header order), total, queue, motion (the per-source-frame motion lines; null when none), top (the 5 stages with the largest mean), fps {overall = (frames - 1) / span, binS 1, bins [{t, fps}] (processed frames per 1 s bin of video time, zero bins included)}, dropped {count = sum of droppedSince, share = dropped / (frames + dropped)}, thermal {timeline [{t, state}] (the changes), counts}}`. Percentiles are linear interpolation. 404 as for `live` |
| `GET /api/runs?recording=<id>` | | `[run.json]`, newest first (all runs without the query) |
| `GET /api/runs/{runId}` | | `run.json` |
| `POST /api/runs/{runId}/cancel` | | run doc (§5) |
| `POST /api/runs/{runId}/collision` | optional `{"overrides"?, "label"?}` (§5.1) | v26.2.8: makes a **new collision run** with the recording's current settings; v26.2.10: returns at once with its `collision.json` (`status: "running"`, `progress`) plus `"version"`, `"hazards"` and `"events"` links (`?collision=<cid>`) while a background job works; 409 if the run is not done, another collision job runs or an analysis is queued / running; 422 bad overrides / label; 503 if the collision module is missing |
| `POST /api/runs/{runId}/collisions/{cid}/cancel` | | v26.2.10: stops the running collision job; `{"cancelled", "collisions"}`; 409 not running, 404 unknown (§5.1 Job) |
| `GET /api/runs/{runId}/collisions` | | `[collision.json...]` in creation order (§5.1; v26.2.10: each with `status`, live `progress`, `error`) |
| `PATCH /api/runs/{runId}/collisions/{cid}` | `{"label": str <= 60}` | the updated `collision.json`; 404 unknown id, 422 bad label |
| `DELETE /api/runs/{runId}/collisions/{cid}` | | `{"deleted", "collisions"}`; 409 running / has reviews (§5.1); `?withReviews=true` deletes its reviews too |
| `GET /api/runs/{runId}/collisions/compare` | `a`, `b` | the A / B comparison (§5.1) |
| `GET /api/runs/{runId}/collisions/{cid}/compare-app` | | v26.5.22 (§9.6): the app's speech + beeps (live sidecar of the run's recording, tones left out) against collision run `cid`, through `compare.match_events` with A = the app, B = the Lab: `{recording, run, collision, a: "app", b: cid, window [start, end + 1], events {same (count), changed [{t, type, a, b}], onlyA (app only), onlyB (Lab only)}, summary {app, lab, same, changed, onlyApp, onlyLab, outsideRun, medianLatencyS}, latency}`. Only app events inside the run's analysed span `request.start .. request.end + 1` s are matched (the others are `outsideRun`); the app items carry `latencyS`, `skipped` and the review snapshot fields (role, urgency, trackId, clock, clockText, label, minSteps, tEnd). 404 unknown run / collision run / recording or no live sidecar |
| `GET /api/runs/{runId}/hazards.json` · `events.json` | `collision=<cid>` optional | the files of that collision run (default the latest; §5.1) (`Cache-Control: no-cache`). The UI uses only `events.json`. |
| `GET /api/runs/{runId}/hazards?from=<s>&to=<s>` | both required; `collision` optional | `{version, settings, gridW, gridH, egoAvailable, from, to, frames}`, the frames with `from ≤ t ≤ to`. 422 if `to < from` or the window is over 600 s |
| `GET /api/runs/{runId}/frame?t=<s>` | `collision` optional | `{"frame": ...}`, the analysed frame with the largest `t ≤ s`; 404 before the first frame or more than 1 s after the last |
| `GET /api/runs/{runId}/frames/{i}/mask.png` | | the mask PNG (`Cache-Control: max-age=86400`); fallback only |
| `GET /api/runs/{runId}/frames/{i}/classes.png` | | 8-bit grayscale PNG of `grids[i]` (positional, frame-aligned class ids), `Cache-Control: max-age=86400`; 404 unknown frame, 409 run not done. `grids.npz` cached for 2 runs, keyed by mtime |
| `GET /api/runs/{runId}/depth/{i}.png` | | 8-bit RGB PNG of `depth.npz[i]` (120×68): turbo colormap on log depth, **near = warm (red)** — relative depth normalised per frame between its 2nd and 98th percentile, metric depth over 0.5–30 m; `Cache-Control: max-age=86400`; 404 when the run has no depth or `i` is out of range |
| `GET /api/runs/{runId}/collisions/{cid}/audit` | | v26.5.6, **read-only** (nothing is re-run, the collision directory is not written; 409 while the run is not done, 404 for an unknown run / collision run or one without `hazards.json` / `events.json`). The labels of `tools/speech_audit.py` (§7.3h; code `lab/stages/audit.py`) for every speech phrase and `beeps` episode of the collision run: `{version, collision, lidar (false = the recording has no LiDAR: only the track and lane tests ran), speech: {total, real, wrong, phantom, beside, unknown, surface, lidarReal}, beeps: {...}, rows: [{type: speech\|beeps, t, tEnd? (beeps), text, kind? (beeps), role? (speech), cls: real\|wrong\|phantom\|beside\|unknown\|surface, basis (`lidar`, `lidar-free`, `track`; absent for surface), d, lat, zMed, zNear, err (said - LiDAR), cover, track (confirmed), inLane, className, ...}]}`. A row is matched to an event by `type` + `t` (rounded to 1 ms) + `text` (speech). Computed from the collision's `hazards.json` (the parsed copy of the hazards cache is reused), `events.json` and the recording's LiDAR on the first request (seconds to a minute on a 15 min run), then served from `runs/<id>/audit/<cid>.json` while `hazards.json`, `events.json` and the LiDAR file keep their mtime / size. |
| `GET /api/runs/{runId}/lidar` | `collision` optional (v26.5.4: `c<n>` = that collision run's own score file; `null` when it has none; 404 for a malformed id) | v26.5.0 (LiDAR is optional, rule 2): `runs/<id>/lidar_score.json` or JSON `null` (recording without LiDAR, run without depth, not scored). `{version, recording, runId, depthKind, units, aligned (`per-frame-median` for relative depth, else null), frames, matched (frames with a LiDAR frame within 70 ms of video time), lidarFrames, bands: [{lo, hi, n, coverage, medAbsRel, biasRel, biasM}] for 0-1, 1-2, 2-3, 3-5, 5-8 m, near (the 0-5 m pool), basis (`raw`: bands / near are the stored `depth.npz`), scaled: {bands, near, frames, collision} or null}`. `scaled` is the same score with each frame's depth multiplied by that frame's `ego.depthScale` of the run's newest collision run (`hazards.json`; frames with a null scale are skipped; null for relative depth or without a collision run) = the depth the logic uses. The run's depth (`range` kind converted to z with the collision's resolved `hfovDeg`) is compared with the LiDAR depth resampled to the 120×68 grid by area (scaling alone, spec section 5) of the nearest LiDAR frame; `n` = LiDAR cells in the band, `coverage` = share of them with run depth (NaN outside a portrait window lowers it), `medAbsRel` = median abs((run - lidar) / lidar), `biasRel` / `biasM` = signed medians. Written after the world map by `lab.stages.lidar.lidar_pass`; `run.json` `lidar`: null without LiDAR, `{overlay: true, score: {relErr, bias, coverage, matched, basis} or null}` with (the numbers are the `scaled` ones when present, `basis` `scaled`, else `raw`); the run-panel line says "(as used)" for scaled. |
| `GET /api/runs/{runId}/lidar/{i}.png` | | RGBA PNG of the LiDAR frame nearest to analysed frame `i` (native size, upright; turbo log scale 0.5-30 m like the depth layer, no measurement transparent); 404 without LiDAR or when no LiDAR frame is within 70 ms |
| `GET /api/runs/{runId}/classes` | | `{mapping, classes: [{id, name, level}], levels: [{level, label, color, opacity}]}` from the safety mapping matching the run's `classNames` (`segmentation.find_mapping`, no GPU); default opacity 0 for level 0, else 1; 404 if no `classNames` or no mapping matches |
| `POST /api/runs/{runId}/worldmap` | `collision` optional | v26.2 step 1 spike (§8.1): builds `worldmap.npz` of that collision run (its stored overrides re-applied) from the stored files (since v26.2.6 the analysis job already builds it after the collision pass; the endpoint stays for re-builds), synchronously, pure numpy (never the GPU queue); `{"version", "elapsedSeconds", "frames", "msMean", "msP95", "worldmap": "/api/runs/<id>/worldmap?collision=<cid>"}`; 404 without `grids.npz` / `hazards.json`; 409 run not done |
| `GET /api/runs/{runId}/worldmap` | `collision` optional | `{"exists": false}` or `{"exists": true, "collision": "<cid>", "frames", "cellM", "origin": [col, row], "width", "height", "msMean", "msP95", "builtAt"}` (v26.2.7: `builtAt` = `worldmap.npz` mtime in ns, as a string) |
| `GET /api/runs/{runId}/worldmap/{i}.png` | `alpha=binary` (default) \| `conf` \| `gray` | the ego-centric snapshot of frame `i` (§8.1); 404 no map yet or unknown frame. Like `worldmap/cell` and `pose.json`, it takes an optional `collision` (§5.1) and an optional `v` (the map's `builtAt`; ignored by the server, it only defeats the browser cache) |
| `GET /api/runs/{runId}/birdseye` | `collision` optional | v26.4.5: `{"exists": false, "collision", "weightsAvailable"}` or `{"exists": true, "collision", "frames", "weights", "builtAt"}` (`birdseye.npz` mtime in ns, as a string) |
| `POST /api/runs/{runId}/birdseye` | `collision` optional | v26.4.5: rebuilds `birdseye.npz` of that collision run from its `worldmap.npz`, synchronously on the CPU (never the GPU queue); `{"frames", "elapsedSeconds", "msMean", "weights", "birdseye": "/api/runs/<id>/birdseye?collision=<cid>"}`; 404 without the weights or the world map; 409 run not done |
| `GET /api/runs/{runId}/worldmap/birdseye/{i}.png` | `collision` optional, `v` (cache-buster) | v26.4.5: the refined layer of world-map frame `i`: RGBA, R = G = B = kind (1 surface, 2 object), alpha 255 where the refiner knows the cell, 0 where it does not; 404 no layer yet or unknown frame |
| `GET /api/decision` | | v26.4.8: `{"active", "base", "foldScores", "last", "job"}`. `active` = the weights the pass reads (`HACKEYE_DECISION_WEIGHTS`, else `decision.weights`): `{path, exists, modifiedAt, bytes, sha256 (16 hex), parameters, thresholds, kind ("final" \| "retrain"), version, stamp, reviewRows}` (only `path` / `exists` when the file is missing; `error` when it does not load). `base` = `{path, exists, replay}`: the distilled weights and the rehearsal sample the Retrain starts from (`Decision-HackEye26.4.8-distilled.pt`, `-replay.npz` next to the release). `foldScores` = `{pooledHeldOut, folds, version}` of the training report (`Decision-HackEye26.4.8-report.json`, leave-one-review-out row tallies per fixture) or null. `last` = the last retrain's `decision.json` or null. `job` = `{status: idle \| running \| done \| error, progress, error, startedAt, result}` |
| `POST /api/decision/retrain` | | v26.4.8: rebuilds the review rows (the reviewed fixtures replayed under `rule` + the Lab's current reviews mapped on the hazards / events of the collision run each verdict was made against; a wiped run is skipped and counted) and fine-tunes from the distilled weights in a background thread (CPU, never the GPU queue); writes `LAB_DIR/decision/Decision-<YYYYmmdd-HHMMSS>.pt` + `decision.json`; 202 with the `running` job document; 404 without the distilled base weights; 503 when the HackEye-Models repo is not mounted (`HACKEYE_MODELS_REPO`, default `/hackeye-models-repo`, read-only: the Retrain imports `extract_rows` and the tracking modules from its `learned/decision` + `learned/tracking`; the tuning is `engine.decision.tuning`); 409 while a retrain runs. A `running` document without a live thread (the Lab restarted) reads as `error`. The release and the config are not changed |
| `GET /api/runs/{runId}/worldmap/cell` | `i`, `col`, `row` | v26.2.4 (§8.1): one cell of snapshot `i`: surface and object layers, combined class, confidence, metres ahead / right |
| `GET /api/runs/{runId}/worldmap/pose.json` | `collision` optional | `{"t": [...], "pose": [[x, y, headingDeg], ...], "alignDeg": [...], "alignM": [...], "agree": [...]}` (v26.2.10: the map's own pose, the accumulated alignment correction in deg / m and the per-frame agreement, §8.1; the three arrays are absent for maps built before v26.2.10) |
| `GET /api/sounds` | | v26.1.16 (§7.16): `{kinds: [{kind, label, pitchHz, durationMs, intervalS, default: {…}}], speechRate, defaultSpeechRate, ranges, updatedAt}`: the defaults of `collision.json` `tones` merged with the saved overrides |
| `PUT /api/sounds` | `{"kinds": {kind: {pitchHz, durationMs, intervalS}}, "speechRate": 1.25}` | replaces the saved overrides (values clamped to `ranges`, values equal to the defaults dropped, an unused field such as `crosswalk-in.intervalS` ignored; no file when nothing is left); returns the view above. 422 for an unknown kind or a non-number |
| `DELETE /api/sounds` | | back to the defaults |
| `GET /api/display/{mapping}` | | `{mapping, classes, levels, saved}`: defaults merged with saved overrides, plus the raw saved file |
| `PUT /api/display/{mapping}/classes` · `/levels` | `{"classes": {...}}` or `{"levels": {...}}` | replaces that section's overrides (values equal to defaults are dropped; the file is deleted when both sections are empty); 404 bad mapping, 422 bad values |
| `DELETE /api/display/{mapping}/classes` · `/levels` | | resets that section to defaults |
| `GET /api/recordings/{id}/reviews` | | `{"recording", "annotations"}` sorted by `t` (§10) |
| `POST /api/recordings/{id}/reviews` | annotation | the stored annotation, 201 |
| `PUT /api/recordings/{id}/reviews/{annId}` | fields | the updated annotation |
| `DELETE /api/recordings/{id}/reviews/{annId}` | | 204 |
| `GET /api/reviews/export?recording=<id>` | omit the query for all recordings | the export (§10), always with the top-level `notes` and `issues` |
| `GET /api/issues` | | `{"updatedAt", "groups": [{id, title, openCount, items: [catalogue item + status, closedAt, note, noteUpdatedAt, userChanged]}]}` (§9.5) |
| `PUT /api/issues/{id}` | `{"status"?: "open"\|"closed", "note"?}` (note ≤ 4000 chars) | the item; 404 unknown id, 422 bad values |
| `GET /api/notes` | | `{"text", "updatedAt"}` (§9.4); `{"text": "", "updatedAt": null}` when there is no file |
| `PUT /api/notes` | `{"text", "baseUpdatedAt", "force"?}` | the saved doc; **409** `detail = {"message", "current": {text, updatedAt}}` when `baseUpdatedAt` is not the stored `updatedAt` (unless `force`); 422 for non-string text or over 100 000 characters |

- The windowed `hazards`/`frame` endpoints (a full-length run's `hazards.json` is ~120 MB) parse a collision run's `hazards.json` once, keep an LRU of 2 `(runId, cid)` entries and invalidate when the file's mtime/size changes. They return 409 if the run is not done and 404 if the collision run (§5.1) or its `hazards.json` does not exist.
- The collision pass calls `collision.resolve_settings(config, mount, hfovDeg, cameraHeightM, stepLengthM)` and `collision.run_collision(grids, times, class_names, config, settings, motion)`.
- Unknown recording or run → 404.

### 8.1 World map  (`src/engine/worldmap/`, `common/config/worldmap.json`, `lab/stages/worldmap.py` `worldmap_pass`; v26.2.0 spike, read by the collision pass since v26.2.1)

The fused bird's-eye map: geometry, layers, projection, fusion, facts-only, metrics. Moved to [`src/engine/worldmap/README.md`](../src/engine/worldmap/README.md).

## 9. Frontend  (`lab/static/`: `index.html`, `style.css`, `app.js`, `js/`; vanilla JS, no build step)

`app.js` only imports `js/app/bootstrap.js`. The layout of `lab/static/js/` (directories, wiring order, import rules, the bus event table) and the page layout rules are in [`static/js/README.md`](static/js/README.md). The behaviour of each panel is in its feature README:

| Panel / topic | README |
|---|---|
| Page layout, URL hash | [`lab/static/js/README.md`](static/js/README.md) |
| Library and proxy | [`lab/static/js/features/library/README.md`](static/js/features/library/README.md) |
| Analyse panel, runs list, run badge | [`lab/static/js/features/runs/README.md`](static/js/features/runs/README.md) |
| Collision settings | [`lab/static/js/features/settings/README.md`](static/js/features/settings/README.md) |
| Collision runs and compare | [`lab/static/js/features/collisions/README.md`](static/js/features/collisions/README.md) |
| Windowed hazards | [`lab/static/js/features/hazards/README.md`](static/js/features/hazards/README.md) |
| Overlay and HUD | [`lab/static/js/features/overlay/README.md`](static/js/features/overlay/README.md) |
| Transport | [`lab/static/js/features/transport/README.md`](static/js/features/transport/README.md) |
| World map panel | [`lab/static/js/features/worldmap/README.md`](static/js/features/worldmap/README.md) |
| Sound tuner | [`lab/static/js/features/sounds/README.md`](static/js/features/sounds/README.md) |
| Audio (speech, tones, client log) | [`lab/static/js/features/audio/README.md`](static/js/features/audio/README.md) |
| Timeline | [`lab/static/js/features/timeline/README.md`](static/js/features/timeline/README.md) |
| App vs Lab and Cost (v26.5.22) | [`lab/static/js/features/appsidecars/README.md`](static/js/features/appsidecars/README.md) |

### 9.6 App sidecars: "App vs Lab (live)" and "Cost (app timings)"  (`js/features/appsidecars/appsidecars.js`, `lab/features/appsidecars.py`, `lab/api/appsidecars.py`; v26.5.22, HKA26.2 L2)

Two collapsed `<details>` in `#main` under "Compare collision runs", hidden unless the open recording has `live` / `timings` (§3).
- **`#secApp`** (`live` or `timings`): for the loaded run and collision run it reads `compare-app` (§8): `#appSummary` (counts and median audio latency), lists `#appChanged`, `#appOnlyApp`, `#appOnlyLab` and `#appSame`; a row click seeks like the Compare panel. Rows of app events carry ✓ ✗ ⊘ (`.app-v`, `aria-pressed`), the existing verdict flow (§10) with `source: "app"`; Lab-only rows have none. `#appAnalyse` ("Analyse app frames", only with `timings`) posts a run with `frameTimesFrom` = the sidecar's file name (§5) and the Analyse panel's model / resolution / depth / device / orientation / side (the defaults of a fresh page); it follows and loads the run like "Analyse".
- **`#secCost`** (`timings`): `GET .../timings`: `#costSummary` (device, OS, scheduler, frames, fps reached, dropped share, "sidecar not closed" without an `end` line), `#costTable` (rows `data-stage` in header order, then `total`, `queue`, `motion (per source frame)`; p50 / p90 / mean / max in ms), `#costTop`, the inline-SVG sparkline `#costFps` (fps per 1 s bin; a click seeks) and `#costThermal` (the state changes).
- The Reviews panel does not list app verdicts (`source: "app"` is filtered out of its annotation list).
- **Expected differences (since 2026-12-27, phone precedence; `common/docs/device-parity.md` §7):** the app makes its model inputs from the camera buffer (hardware scaler, luma motion), rebuilds its series from the last 30 s, has no GPS step length, and on ARKit recordings takes heading / speed from the ARKit pose, which the Lab now does too (`ego.poseSource` "auto", v26.6.7; "legacy" ignores it). App-only / Lab-only rows on ARKit walks are not parity bugs by themselves. The 2026-12-27 walks (0024 / 0026) ran with the hardware front end but before the ARKit pose went live (gyro / cadence heading): a Lab replay of those walks with the ARKit pose is NOT what the phone said then. The live-walk parity gate of the ARKit pose stays open until a walk recorded with the ARKit pose live exists.

### 9.1 Notification review panel  (`js/features/reviews/reviews.js`)

The notification review panel. Moved to [`lab/static/js/features/reviews/README.md`](static/js/features/reviews/README.md).

### 9.2 Add form and auto-fill  ("+ Add notification at playhead")

The add form and auto-fill. Moved to [`lab/static/js/features/reviews/README.md`](static/js/features/reviews/README.md).

### 9.3 Classes & safety levels panel  (`js/features/classes/classes.js`; view-only)

The classes and safety levels panel. Moved to [`lab/static/js/features/classes/README.md`](static/js/features/classes/README.md).

### 9.5 Open issues panel  (`js/features/issues/issues.js`, `lab/features/issues.py`, catalogue `lab/issues.json`; v26.2.4 follow-up)

The open issues panel. Moved to [`lab/static/js/features/issues/README.md`](static/js/features/issues/README.md).

### 9.4 Notes panel  (`js/features/notes/notes.js`, `lab/features/notes.py`; v26.2.4 follow-up)

The notes panel. Moved to [`lab/static/js/features/notes/README.md`](static/js/features/notes/README.md).

## 10. Reviews: storage, matching, export  (`lab/features/reviews.py`)

**Purpose:** ground truth for analysing and planning later collision versions. The user judges each notification while watching and adds notifications the system missed. **Reviews belong to the recording, not the run**: what should be notified at a recording time is stable across re-analysis. Each verdict snapshots the event it judged plus the `runId` and `collisionVersion` it came from.

**Storage** — `LAB_DIR/reviews/<recId>.json` (atomic writes; the file is deleted when its last annotation is removed; a process-wide lock serialises read-modify-write):
```jsonc
{"recording": "4929", "annotations": [
  {"id": "a1b2c3d4", "kind": "verdict",
   "verdict": "correct|incorrect|remove",          // remove = "should not be said" (kept, struck through, undoable)
   "note": "free text (<= 2000 chars, may be empty)",
   "t": 1089.84,                                    // = event.t
   "event": {"t": 1089.84, "text": "vehicle at 12 in 9", "role": "danger", "trackId": 1416, "urgency": "danger",
             "clock": 12, "type": "speech"},        // snapshot; a beeps event also has tEnd, label, minSteps; type "speech"|"beeps" (missing = speech); v26.2.12: also clockText and, for a predictive phrase, the whole `predicted` object ({dt, phraseS, dts, steps, clock, fwd, right, stepsNow, textNow}), so the export carries it
   "runId": "8ab9a0e06ae3", "collisionId": "c2", "collisionVersion": "v26.1.13", "analysisVersion": 3,
   "modelName": "Yolo26m-sem-HackEye26.1-48-1280.pt",
   "createdAt": "2026-10-16T13:00:00Z", "updatedAt": "2026-10-16T13:00:00Z"},
  {"id": "e5f6a7b8", "kind": "added",               // a notification the system should have made
   "type": "speech|beeps", "t": 1052.3, "tEnd": 1055.3,   // tEnd only for beeps, tEnd > t
   "text": "bench at 1 in 4", "role": "context|surface|feature|danger|final|other", "note": "",
   "runId": "8ab9a0e06ae3", "collisionVersion": "v26.1.7",     // what was loaded when it was made (optional)
   "createdAt": "...", "updatedAt": "..."}
]}
```
- **`source` (v26.5.22, HKA26.2 L2):** a verdict may judge a notification of the **app's live workflow** instead of the Lab's pass: `POST` with `"source": "app"` (verdicts only; `lab` is the default; anything else, or `app` on an `added` annotation, is 422). The stored annotation carries `"source": "app"` only then; a stored annotation without `source` is a Lab one, so every older review file stays valid and unchanged. The event snapshot is the app's item from `compare-app` (its `t` is on the video clock); `runId` / `collisionId` name the Lab run it was compared with. The matching key of an app verdict gets `"app"` appended, so an app and a Lab verdict at the same time and text coexist; an app verdict does **not** create the earlier-items auto-correct verdicts. The Reviews panel shows Lab verdicts only; app verdicts are shown by the App-vs-Lab panel (§9.6).
- `id`: 8 random hex characters, assigned by the server. `analysisVersion` and `modelName` are filled from the run's `run.json` for verdicts. An `added` annotation without `type` means speech.
- **Matching key** (verdict ↔ event of the loaded collision run): `(runId, collisionId, collisionVersion, round(event.t, 3), event.text)`; a review without `collisionId` (stored before v26.2.8) matches `c1`. Re-running collision with the same version reproduces identical events, so verdicts stay attached. At most one verdict per key: POSTing a second returns **409**; the client PUTs instead.
- **Earlier items count as correct (v26.2.14, user request):** `POST` of a verdict or an added item at time t on a collision run also creates `verdict: "correct"`, `auto: true` for every notification (speech / beeps / soft / crosswalk) of that collision run with t' < t that has no verdict (same request, same lock; the response carries `autoCreated`, the stored annotation does not). A `PUT` with `verdict` or `note` drops `auto`; deleting the later verdict keeps the auto ones; an auto ✓ the user removed comes back when a later item is reviewed again. The export carries `auto: true` (counted under `correct`). The panel shows auto rows lighter (`.rv-row.auto`, title "counted correct (reviewed later items)").
- `added` annotations are shown with every run of the recording, whatever their `runId`/`collisionId`/`collisionVersion`. **Verdicts are per collision run (v26.2.8):** the panel shows the verdicts of the selected collision run; the others sit under "Other versions" with their `collisionId`.
- ⊘ on a beeps episode silences that episode in "Hear review edits".

**Validation (422 unless noted):**
- `kind` ∈ `verdict | added`. `runId`, if given, must exist (404). `collisionId` (v26.2.8; default the run's latest) must be one of the run's collision runs (404); it is stored with the annotation.
- *verdict:* `verdict` ∈ `correct | incorrect | remove`; `runId` required; `event` required with `event.t` in `0..duration` and non-empty `event.text`; `event.type` ∈ `speech | beeps` if present; `event.tEnd` (if present) in `(t, duration]`. The annotation's `t` is `event.t`.
- *added:* `t` in `0..duration`; `text` required, non-empty, ≤ 300 chars; `role` ∈ `context | surface | feature | danger | final | other` (default danger); `type` ∈ `speech | beeps` (default speech); beeps need `tEnd` in `(t, duration]`; `tEnd` with speech is rejected.
- `note` ≤ 2000 characters.
- `PUT` accepts `note` and `verdict` (verdict annotations only) and `t`, `text`, `role`, `tEnd` (added annotations only). Unknown recording or annotation → 404.

**Export** (`GET /api/reviews/export`):
```jsonc
{"exportedAt": "...", "notes": {"text": "...", "updatedAt": "..."},   // the Notes panel (§9.4), also with ?recording=
 "issues": [ ...issues the user closed, reopened or commented (§9.5)... ],
 "recordings": [
  {"recording": "4929", "summary": {"correct": 3, "incorrect": 1, "remove": 1, "added": 2},
   "annotations": [ { ...annotation...,
      "source": "app",                               // v26.5.22: only on app verdicts (absent = "lab", so the export of a Lab review is byte-identical to before)
      "collisionId": "c2", "settings": {...}, "resolved": {...}, "overrides": {...},   // v26.2.8: that collision run's collision.json (so a fixture keeps its config); collisionId is c1 for a review stored without one
      "context": {                                   // from the annotation's collision run; null if it has no runId or the run's data is gone
        "frameT": 1089.84,                           // nearest analysed frame
        "items": [ ...hazards items with role != "none"... ],
        "ego": {...}, "surface": "road", "surfaceLabel": "road", "horizonY": 0.43,
        "nearbySpeech": [ ...the run's speech events within ±3 s... ],
        "nearbyBeeps": [ ...beeps episodes overlapping t ± 3 s... ]
      } } ] } ]}
```

## 11. Version-scoped Lab content  (`RnD/VERSION`, `lab/jobs/versioning.py`)

The rule: **each new version cleans up the previous version's Lab content, so it starts fresh.**
- **Version source:** `RnD/VERSION` holds one line, the current HackEye version (e.g. `v26.1.7`). It is bumped in every version commit, together with `collision.json`'s `version`.
- **Marker:** `LAB_DIR/.lab-version` = `{"version": "...", "since": "<UTC ISO>"}`.
- **At Lab startup** (before serving) `apply_version_policy(lab_dir, version_file)` runs:
  - `VERSION` missing, unreadable or empty → log an error, do **nothing**. Never wipe on doubt. A corrupt marker also means do nothing.
  - Marker missing → write it with the current version, wipe nothing (first adoption).
  - Marker version == current → nothing.
  - Marker version != current → **wipe the contents** of `LAB_DIR/runs/` and `LAB_DIR/reviews/` (only entries directly inside them; symlinks are unlinked, never followed; a `runs/` or `reviews/` that is itself a symlink is refused), then rewrite the marker and log `[lab] version A -> B: removed N runs, M review files`. If the wipe fails part-way, the marker is kept so the next start retries.
- **Also removed** (v26.5.8 follow-up): `notes.json` and `notes.prev.json` (regular files only; a symlink is unlinked, never followed). The notes belong to the version; Opus copies them into the next plan's Input before the bump.
- **Kept:** `proxies/`, `recordings/` (settings), `display/`, `issues-state.json`, `client-log.jsonl`, `.ultralytics/`.
- **Result** dict: `{"previous", "current", "wiped": bool, "runsRemoved", "reviewFilesRemoved", "notesRemoved": bool}`.
- **`GET /api/version`** → `{"version", "since", "lastWipe": <result of the last check>}`. The UI shows the version in the page header.
- **Live check:** a background thread re-reads `RnD/VERSION` every 30 s. If it differs from the marker it (1) refuses new submissions and cancels every queued and running job, (2) waits up to 30 s for the worker to go idle, (3) releases the GPU model, (4) runs the wipe. If the worker doesn't go idle in time it logs an error, skips the wipe and retries on the next check. Submissions are accepted again afterwards.

## 12. Testing

**Unit tests** (no GPU, no model): `docker compose run --rm --entrypoint python rnd -m pytest tests -q --ignore=tests/e2e` (from `RnD/`).
- `tests/test_collision.py` — synthetic-grid scenes with real perspective geometry (camera height, horizon, objects placed at chosen ground distances) for every rule of §7.
- `tests/test_collision_v26111.py` — one synthetic test per v26.1.11 rule (cadence refine, stationary state machine and its effect, held ego speed, sideways velocity, collision course, unmeasured vehicles, motion-word phrases, one curb per crossing, surface evidence).
- `tests/test_collision_v26112.py` — one synthetic test per v26.1.12 rule (reach, beeps from 5 steps, the "approaching" re-announcement, motion states and the cross-view veto, unknown-motion beeps, earlier people motion, the pronunciation map) and the review-5 block on `4929_review5.{json,npz}` (one window 0–110 s).
- `tests/test_collision_v26113.py` — one synthetic test per v26.1.13 rule (people window and silent dangers, rider / vehicle early warning, beeps on a real collision course only, context lateral, robust ego speed, rider position) and the review-6 block on `4929_review6.{json,npz}` (one window 0–452 s with depth maps: every review-6 entry — ✓, ⊘, added, noted — has its assertion).
- `tests/test_collision_proximity.py` — the soft proximity sound (v26.1.13 follow-up): the rule (approaching person, 5 steps, 2.6 m, no riders / vehicles, none on a collision course), the sound events (440 Hz, gain, double chirp, fixed 1.2 s rhythm), the switch-over (collision beeps win, a track turning into a collision continues as beeps, hold time) and one assertion per review-6 beep entry (✓ and ⊘). In `test_collision_regression.py` the run helpers split the episodes by `kind` (`beeps` / `tones` = collision, `soft` / `softTones` = proximity) and `_produced` accepts a soft episode for a ticked beeps entry.
- `tests/test_collision_crosswalk.py` — the crosswalk sounds (v26.1.14): the `_CrosswalkTracker` state machine (enter hold, flicker, hysteresis, stripe gaps, standing still), the seed-box share, the tone / episode events and the overlap rule, then the real footage: `chest0002_crosswalk` (six windows, 11 enter / exit pairs, the 354.2 s single-frame flicker gives none) and `4929_review6` (8 pairs in 0–452 s).
- `tests/test_collision_v26116.py` — sound kinds by sector (boundaries 11:45 / 12:15 belong to the center), the profile in the tone events (pitch, duration, interval scaling, proximity period, crosswalk-out gap), rule 6 (danger beats notify-once), the pan-compensated person match, the vehicle state level, rule 9 (no context among dangers), the review-8 regression (`tests/fixtures/chest0004_review8.{json,npz}`, 0–155 s from the start of the run: 87 system events, 46 annotations) and the lane-vs-center-band numbers. `tests/test_lab_sounds.py` — the `/api/sounds` store.
- `tests/test_collision_v26115.py` — review 7 (v26.1.15): the settled-ego-speed rule (motion words, the people motion wait; riders / vehicles keep `approach`), no start silence, a danger not delayed by a feature phrase, and the `chest0004_review7` block (the person said once at 2.0 s, plain; nothing at 3.2 s; ✓ entries after the start kept).
- `tests/test_orientation.py` — the window rule for 4K / 2.7K in all six combinations, even scaling, the grid column range, true bearings of a window run equal the full-frame ones, NO_DATA exclusion, the window edges as horizon crops, the matched path byte-identical (golden hash of `chest0004_review7`), request / id / `run.json`, name hints and the orientation setting.
- `tests/test_collision_regression.py` — see below.
- `tests/test_versioning.py` (§11) and `tests/test_analysis_cancel.py` (§5 cancellation, one run per recording).
- `tests/test_collision_job_v26210.py` — the collision re-run job (v26.2.10): returns `running` at once, progress grows and it ends `done`; a second job and an analysis are refused (409 / `RunConflict`) while it runs, a running collision cannot be deleted; a re-run is refused while an analysis runs; Cancel removes the directory and the id is not reused; a failing pass leaves an `error` row (deletable); a `running` doc without a live job reads `error` / `interrupted`. Other tests that POST a re-run wait for `done`.
- v26.2.12 UI: `tests/test_lab_reviews_v26212.py` (a verdict's `event` keeps `predicted` and `clockText`, a non-object `predicted` is dropped; both reach the export), `tests/test_lab_sounds.py` (default rate 1.25, a stored default is no override); E2E `tests/e2e/test_v26212_ui.py` (repeat count and interval, predicted marker / two times / seek / request carries `predicted`, an item above the horizon is hit and selected through `bboxFull` / `outlineFull`, speech speed "(default)" follows the config; the sounds PUT is intercepted so the Lab-wide profile is untouched). The re-run form test picks, per control, a value that is not the config default.
- E2E (v26.2.10): `test_collision_runs.py` — a re-run shows the progress bar + Cancel in its row, Cancel leaves nothing and burns the id; a finished re-run is a row of its run's group with label (saved) and Delete (the group folds); the older collision-run tests drive the rows. `test_worldmap.py` — hover on a video item shows the tooltip, click selects it on the video and marks the same track on the map (readout led by `Selected:`), Esc / empty click clears; a click on a map item selects it on the video; a click on a wall cell with no item outlines the whole region (`data-sel-region`, hover tooltip). Helper `conftest.collision_job(run)` POSTs a re-run and waits.
- `tests/test_collision_runs.py` (§5.1: ids, storage, `collision=` reads, overrides validated / applied / reaching both map builders, compare, delete, reviews per collision run and the export) and `tests/e2e/test_collision_runs.py`.
- `tests/test_lab_frame_times.py` (§5 frame list: normalisation, errors, sidecar clock, the nearest source frame per time, one analysed frame per source frame) and `tests/test_device_parity.py` (§5.2: the device config is deterministic, its hash is the canonical form, its `collision` / `worldmap` equal what a real default `hkm` pass hands the engine; the canonical value encoding; the stored LiDAR provider rule; the shortest corpus case replays bit-exactly in a fresh worker).
- `tests/test_lab_device.py` (§5 `device`: parsing, run doc, id independence, model cache per device).

**Engine and Lab package tests (v26.3.0).** `tests/engine/<model>/test_*.py` test one engine model alone (see `src/engine/README.md`); `tests/test_module_boundaries.py` enforces `src/engine/BOUNDARIES.toml` (engine, Lab and `[js]` import rules); `tools/equivalence.py` compares the engine with the legacy implementation; `tests/js/**/*.test.mjs` test the pure front-end functions (`node --test`). The gate is `tools/check.sh` (ruff, mypy --strict, pytest, and for `.js` eslint + node tests).

**Regression fixtures** (`tests/fixtures/4929_review{1,2,3,4,5,6}.{json,npz}`, read-only): real-footage windows from recording 4929 (renamed `Chest-center-0002` in 2026-10; the fixtures keep the old name) plus the user's annotations. **`chest0002_crosswalk.{json,npz}`** (v26.1.14, no annotations): six windows of run `341fd5511f4d` (36–66, 136–160, 350–358, 384–410, 580–590, 1034–1056 s) with grids, times, 24 Hz motion and DA2 depth (float16, two mantissa bits cleared), run by the same `_run_windows` helper. **`chest0004_review7.{json,npz}`** (v26.1.15, review 7 on Chest-center-0004, run `180acf11eedb`, 1.2 MB): one window 0–20 s from the start of the run (so the cold start reproduces the run exactly) with grids, 24 Hz motion incl. `resid`, DA2 depth (float16, two mantissa bits cleared), the settings, the v26.1.14 system events (`systemEventsV26_1_14`) and the 6 annotations (4 ✓, 1 ⊘ at 3.17 s, 1 added at 2.0 s with the user's note).
- **Later fixtures:** `chest0004_review7`–`11` (v26.1.15–v26.2.14, Chest-center-0004, with depth), `iphone0014_review1` (v26.5.7) and `iphone0014_review2` (v26.5.8) (Chest-left-iphone-0014, with the phone's sensors and per-frame LiDAR; replayed by `tests/replay.py`, not equivalence cases).
- `.json`: `settings`, `classNames`, `windows` (`start`, `end`, `key`), `annotations` (the user's verdicts and added notifications, with the earlier version's events). `.npz`: per window `w<i>_grids`, `w<i>_t`, `w<i>_mt`, `w<i>_mdx`, `w<i>_mdy`.
- Windows — review 1: 0–10, 14–21, 27–31 s; review 2: 0–10, 28–42, 45–62, 70–80, 114–126 s; review 3: 0–12, 36–62, 100–122, 192–218 s (from run `7b9d5ac14e14`, 0–247 s); **review 4** (run `ffc2e6f0bd66`, 4929 full length, model `Yolo26m-sem-HackEye20261011.pt`, 736p, depth `da2-metric-outdoor-small`, plane anchor, v26.1.10): 20–50, 66–105, 150–205, 236–270, 284–345, 352–410, 436–470 s; **review 5** (run `2ced2e0f2909`, 4929 0–120 s, `Yolo26m-sem-HackEye20261011-1280.pt`, default 960w profile, **no depth maps**, v26.1.11): one window 0–110 s with grids and 24 Hz motion incl. `resid` (`systemEventsV26_1_11` holds what the user heard); **review 6** (run `36d9d120d801`, 4929 0–900 s, `Yolo26m-sem-HackEye20261011-1280.pt`, 736p, depth `da2-metric-outdoor-small`, v26.1.12, reviewed up to 449 s: 36 ✓, 10 ⊘, 2 added): **one window 0–452 s from the run's start** (the depth scale and ego state need the whole history: cold windows do not reproduce the run), grids, 24 Hz motion incl. `resid` and `w0_depth` with the two lowest mantissa bits cleared (21 → 27 MB; the 0–452 s events are reproduced unchanged); `systemEventsV26_1_12` holds what the user heard, `annotations` also holds the two `added` kinds. Review 4's `.npz` also holds `w<i>_depth` (68×120 float16, metric) and `w<i>_mresid` (the residual flow, computed from the video with `egoflow.py` because the run predates it); its `.json` has the 63 annotations (52 ✓, 2 ✗, 9 ⊘, with the user's notes) and `systemEventsV26_1_10` (every v26.1.10 event inside the windows).
- **Every window is run as its own cold sequence** (no earlier state: cadence needs ~2.4 s, the scale needs witnesses plus cadence; no memory of earlier phrases), so assertions are the ones that hold for any plausible scale and tie each phrase to the item that triggered it. Review 3 additionally runs a **warm** variant (`ego.scalePrior = 1.25`) and a variant with `memory.enabled = false`.
- The tests assert, among others:
  - the start summary names building/obstacle within the first seconds as one grouped phrase; no repeats after a turn (7.84, 40.50, 59.85, 118.66 s of review 3); no final at 41.17 s but the beeps are present; no surface event near 199.16 s (nor 120.83 s);
  - crosswalk landmark with direction and steps near 33.9 s; curb ahead and a poles notice near 38.8 s; a person phrase near 48.5–49.5 s and "person approaching at 12 …" near 75.5 s; no far context at 52.34, 55.51, 58.02 s;
  - no phrase contains "o'clock"; every object phrase has "at <clock>" and "in <n>" (surface excepted); step counts of a spoken track don't jump by more than 30 % between consecutive frames while walking;
  - beeps are collision tracks only and every tone belongs to exactly one episode; no danger/feature starts before confirmation; the ego scale is reported;
  - with the world memory the speech is a subset of the speech without it (surface aside); beeps and tones are identical with and without it;
  - every annotation the user confirmed (✓) is still produced (same text pattern, ±1.5 s) and none of the "should not be said" ones — except the listed deliberate moves (v26.1.12: movers beyond 10 steps and beeps beyond 5 steps left on purpose: `R4_BEYOND_REACH`, `MOVED_TICKS`, and the review 5 block of `test_collision_v26112.py`; v26.1.13: people under 5 steps and beeps outside 0.9 m: `R4_KEPT`, `MOVED_TICKS`, the lost-ticks list of `test_collision_v26113.py`).
- **Fixture grids are frozen model output.** The review 1–3 fixtures were extracted before the v26.1.9 channel-order fix, so they test the collision logic on that older segmentation, not current model behaviour.
- **Channel order** (`tests/test_channel_order.py`): `models.to_ultralytics` reverses RGB→BGR contiguously. Opt-in with `HACKEYE_GPU_TESTS=1` in the lab container, `SegmentationModel.predict_class_grid(rgb)` must equal Ultralytics' own file-loader prediction of the same image.
- Fixtures are extracted from a real run **before** a version bump, as for reviews 1–3; existing reviews' expectations are updated only for deliberate wording changes.

**Browser E2E harness** (`tests/e2e/`, `RnD/tests/e2e/run.sh`)
- Playwright (Python) in `mcr.microsoft.com/playwright/python:v1.63.0-noble` (`PW_TAG`), with the **Google Chrome channel** (`playwright install chrome`; plays H.264), against the live Lab (`--network host`, `LAB_URL`, default `http://127.0.0.1:8765`). Extra arguments go to pytest (`run.sh -k audio -x`).
- Needs the `lab` compose service running. **Test recordings (v26.1.14, one place: `conftest.py`):** `HACKEYE_E2E_RECORDING` and `HACKEYE_E2E_SHORT_RECORDING` (both default `Chest-left-iphone-0014`, 15 min, since v26.5.0; v26.6.2: GoPro recordings are no longer supported); a session fixture stops with a clear message if one is missing and builds missing proxies first; durations come from the API (`durations`, `clock`), nothing is hard-coded. **No user run is needed:** an autouse session fixture analyses the long recording 0–120 s at 6 fps once (about 30 s), shares it across tests, and deletes it at session end if the session created it (`run.sh` mounts `debug/lab` as `LAB_DIR_MOUNT`; needs bash ≥ 4.4).
- **Player queue tests (v26.1.15, `test_lab.py` `test_player_queue_*`):** a stubbed `speechSynthesis` (`QUEUE_STUB`: one active utterance, `onstart` after `startDelay`, `onend` after `dur`, `cancel()` reports `interrupted`) and a fresh `AudioEngine` in the page. Covered: a danger preempts a speaking context phrase at once while an equal one waits (no extra cancel), the priority order of the waiting phrases, a stale queued phrase is dropped (`speech-dropped-late`, audio log and client log; staleness is produced with the user audio offset because the video is paused), three preemptions in a row (also of utterances that never started) trigger neither the watchdog, nor `speech-stuck`, nor the notice, and a lost end event (`utt-lost`) does not block the queue. The default `HOOKS` stub now reports `onstart`/`onend` (10 / 150 ms) because the queue waits for the end of each phrase.
- Launch flag `--autoplay-policy=no-user-gesture-required`; page hooks `window.__spoken` (every `speechSynthesis.speak`), `window.__acs` (every AudioContext), `window.__osc` (every oscillator start: frequency and audio time) and the Lab's `window.__labAudioLog`.
- Covers: default full-length range, audio armed by the first gesture, add form time following (two adds at two paused times, with a long run loaded and a slow run load), auto-fill (also on a long run and a slow link), added phrases spoken after a rewind, ⊘ phrases not spoken, windowed hazards + gzip and the windowed endpoints, renamed labels and counts line, beeps rows (verdict save, ⊘ silences the episode's tones), the two sounds (a collision and a soft episode: two distinct frequencies scheduled with their gains, the panel shows the kind, the Beeps checkbox covers both), the crosswalk sounds (an enter and an exit episode: one 330 Hz oscillator, then two 0.32 s apart; rows `⇥ crosswalk in` / `⇤ crosswalk out`; ⊘ silences; the run's own enter / exit tones alternate and one plays while the video runs), adding a beeps entry and hearing it in the preview, timeline beep bars, beeps annotation validation, the Classes & safety levels panel (48 rows, unchecking a class removes its pixels, level colour/opacity repaint, persistence across reload, `mask.png` fallback, server save → fresh browser shows it → reset restores defaults).
- Tests create their own short runs/reviews (on the short recording or a short range of the long one) and delete them afterwards. They must **never trigger a version change**.
- `test_run_controls.py` (no session run needed): a short CPU-device run of the long recording shows Cancel and the progress bar, survives a reload mid-run, and Cancel ends it as `cancelled` and hides both.
- `test_eta.py`: `formatEta` / `EtaTracker` evaluated in the page (formats, estimating, stalled, mid-run fallback, no creeping up) and the progress label of a real run (follows a run already in flight read-only instead of queuing behind it).
- **Sound tuner tests (v26.1.16, `test_lab.py` `test_sound_tuner_*`, `test_the_test_button_*`, `test_pitch_and_duration_*`, `test_speech_speed_*`, `test_the_review_panel_shows_the_collision_sectors_*`, `test_apply_timing_*`):** the tuner is in `#main` with a row per kind; changes persist through `/api/sounds` and a reload; ▶ test starts an oscillator at the chosen frequency (`window.__osc`), crosswalk-out two tones `interval` apart; injected events are played at the profile's pitch by kind; the speech speed multiplies the utterance rate (the stub records `u.rate`); the review panel shows the sector rows and each sector plays its pitch; "Apply timing" re-runs the session's own run and leaves only the new kinds. `open_lab(..., profile=True)` keeps the page's profile; the default clears it (`window.__labAudio.setSounds({}, 1)`) so that older tests' injected frequencies are heard as written. Tests that change the profile reset it (`DELETE /api/sounds`) before and after.

### 7.18 Frame-rate independent rules  (v26.6.11; `perception.refFrameS`, plan `docs/plans/v26.6.11.md`)
The output must not depend on the analysis frame rate (the phone's own rate is ~2.5-7 fps and varies with heat). Every frame count of the rules is a number of seconds; the reference interval is `perception.refFrameS` **0.33** s (the phone's typical frame interval). The confirmations are 0.15 s, not one interval: the phone's list has many 0.13-0.27 s intervals, and 0.3 s made every one of them wait for a third frame (ablation on 0032: tones 33 -> 23 per min); 0.15 s keeps the phone list at today's output (tones 32) and still makes a 10 fps stream wait for its third frame (0.2 s). **Port byte-for-byte** (keys, conversions, tests with the Lab vectors of `tests/test_collision_v26611.py`):

| old (frames) | new (seconds) | rule |
|---|---|---|
| `roles.confirmFrames` 2 | `roles.confirmS` 0.15 | `Item.role_s` / `prox_s` / `present_s` = `t - Track.role_t0 / prox_t0 / present_t0` (0 on the first frame of the run; the run restarts when the role changes, the track is not seen, or the item is not a proximity item); confirmed = `>= confirmS - 1e-9`. `Track.feature_s` = sum of the gaps between the lane-feature frames (a gap capped at 1 s) |
| `blocked.confirmFrames` 2 | `blocked.confirmS` 0.15 | `t - blk_start_t >= confirmS` (start of the run of the same kind) |
| `blocked.obstacle.minWidthFrames` 2 | `blocked.obstacle.minWidthS` 0.15 | seconds from the first to the last wide frame inside `recentS` |
| `motion.cut.confirmFrames` 2 | `motion.cut.confirmS` 0.15 | `cut_t0` |
| `motion.robust.confirmFrames` 3 + "2 frames without a verdict reset" | `confirmS` 0.6, `missResetS` 0.3 | the verdict must hold from `run_t0`; no verdict for `missResetS` restarts it |
| `motion.robust.minPoints` 5, `motion.minPoints` 4, `trust.minPoints` 4 | `minPoints` 3 + `motion.minSpanS` 0.8, `robust.fitSpanS` 1.2 (new), `tracking.peopleMotionMinSeconds` 0.66, `coast.minSpanSeconds` 0.66 | a fit needs 3 points and the window must span that long |
| `roles.nearHold.goneFrames` 2 | `goneS` 0.15 | `gone_t0` |
| `worldTracks.missDropFrames` 3 | (removed) | `missDropS` 1.0 alone |
| `source.imageNetFrames` 2 | `source.imageNetS` 0.15 | `t - Track.present_t0 < imageNetS` |
| `distance.initialAnchorFrames` 6 / `initialAnchorMinFrames` 3 | `initialAnchorS` 1.65 / `initialAnchorMinS` 0.65 | seconds since the first valid frame (`InitialAnchor.t0`; `PlaneAnchor.span_s` accumulates `dt` once the first fit is valid) |
| hard-coded `beep_run >= 2` | `tones.streakS` 0.15 | `beep_t0` |
| per-frame EMAs `tracking.contactEma`, `ego.speedEma`, `geometry.horizonEma`, `smooth_bounds` 0.5 | the same keys, now the weight per reference interval | `w = 1 - (1 - a) ** (dt / refFrameS)` for `dt < refFrameS` (`core.clock.ema_weight`; `dt >= refFrameS`, `dt <= 0` or `refFrameS <= 0` gives `a`: a frame as slow as the reference keeps the tuned weight, which kept the reviewed 0026 movers phrases); `horizonMaxStep` x `dt / refFrameS` |
| sector of a beep stream changes with every frame | `tones.kindHoldS` 0.3 | the kind (pitch) of the same driving track changes after the new sector held `kindHoldS` |
