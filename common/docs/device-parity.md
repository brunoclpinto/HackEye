# Device parity contract (HKA26.4 / Lab v26.7.0)

The iOS app runs the Lab's default collision workflow live, with **audio output only** (speech + beeps, no visuals). This document is the contract between the Lab (Python, `RnD/`) and the app (Swift, `Apple/`). Plan: `Apple/docs/plans/HKA26.2.md`.

The Lab default is the source of truth for the **rule stages** (S2–S6). Parity means the same config, the same stage order and the same outputs within the tolerances in §3, given the same inputs.

**Status (2026-12-27):** HKA26.2 shipped (squashed into `main` as 21d8012). The Swift port reproduces `events.json` / `hazards.json` exactly on all 6 golden cases, in the simulator and on the iPhone 12 Pro Max (A14). **User decision 2026-12-27: the phone takes precedence over the Lab for live-only behaviour.** The Lab stays the oracle for the replay parity of the shared rule stages; live-only code (the camera front end, the ARKit pose) is built for the phone and listed in §7.

## 1. Frozen device config

- **Writer:** `RnD/tools/export_device_config.py` (run inside the rnd image).
- **File:** `common/config/device/hkm-v<lab version>.json`, for example `hkm-v26.5.22.json`. One file is committed per Lab version that the app adopts.
- **HKA26.3 (A1.1):** the app bundles `hkm-v26.6.11.json` (provisional until the Lab re-export reproduces its sha; `inference.depth` copied from v26.5.22). The golden corpus is still v26.5.22 until re-captured (L1.3), so the app's rule-stage golden tests are known issues meanwhile (`GoldenCorpus.known`).
- **Content:** one JSON object:

```json
{
  "spec": "hackeye-device-config/1",
  "labVersion": "v26.5.22",
  "depthProfile": "hkm",
  "collision": { "...": "collision.load_config() merged with apply_depth_profile(cfg, 'hkm', {}), no run overrides" },
  "worldmap": { "...": "common/config/worldmap.json as loaded by the Lab" },
  "sounds": { "...": "the resolved tone table the Lab plays (tones.resolve_sounds with the Lab display overrides)" },
  "inference": {
    "seg": {"model": "Yolo26m-sem-HackEye26.1-48-1280", "inputLandscape": [1280, 736], "inputPortrait": [736, 1280],
             "grid": [240, 135], "resample": "INTER_AREA", "classes": ["...48 names in model order..."]},
    "depth": {"model": "Depth-HKM26.1.6-fastvit-640x352", "inputLandscape": [640, 352], "inputPortrait": [352, 640],
              "grid": [120, 68], "metres": "exp(net)*f/300", "cond": "...exact formula and constants from depthcond.HkmCamera..."},
    "motion": {"size": [160, 90], "every": "source frame", "...": "phaseCorrelate + Farneback parameters"}
  },
  "sha256": "hex of the canonical JSON of every key above (sorted keys, no whitespace)"
}
```

- **Canonical form:** `json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)`. The app logs `sha256` in every live run.
- **The app reads only this file.** It never hardcodes a constant that is in it.
- **`inference`** describes the Lab's front end (decoded frame, INTER_AREA, RGB2GRAY). The app's Lab-port of it is used by the S1 parity tests only; the live front end works from the camera buffer (§7).

## 2. Golden corpus

- **Writer:** `RnD/tools/parity_golden.py capture`, which reuses the determinism setup of `RnD/tools/equivalence.py` (spawned workers, CPU, single-threaded, fixed seeds).
- **Source:** recording `Chest-left-iphone-0014`, a default `hkm` analysis (736p, 6 fps, the Lab default inference). Since v26.7.0 also three cases of the ARKit + LiDAR walks 0066 (5 fps frame list and a 10 fps twin) and 0062 (portrait), and the walk golden `walks/iphone0024-0-180.events.json` (events of the Lab run of 0024, 0-180 s); the corpus runs through `CausalRunner` with the phone's runner switches and the config file the app bundles (`deviceConfigFile` in the manifest).
- **Cases** (`<case>` = `<window>__<mode>`):
  - windows: three 40 s windows inside 0–450 s, picked by the tool for event density (most speech + beeps), listed in the manifest;
  - modes: `lidar` (the LiDAR provider on, the default) and `nolidar` (`depth.lidar.mode = "off"`, i.e. the no-LiDAR curve).
- **In git:** `common/fixtures/parity/<case>/` must stay under ~110 MB in total (raised from ~60 MB at v26.7.0 for the ARKit, 10 fps and portrait cases). The **full 0–450 s replay** (inputs + expected `events.json` / `hazards.json`) goes to `~/media/hackeye/parity/<case>/`, outside git, in the same layout.

**Full replay dropped (user, 2026-12-27):** the 0–450 s replay is not needed for the app. It stays on the Linux box; `LiveRunnerTests.fullReplay` stays in the code and is skipped unless the corpus is present.

**As built (v26.5.22, re-captured at v26.7.0):** six 12 s cases of 0014 plus the three v26.7.0 cases (104 MB on disk, 32 MB gzip: within the ~110 MB cap). Size limits forced deviations from §2.1 (every 4th frame in stage dumps, digests from 64 elements, `$same` references, LiDAR stored as provider answers, frames in one case). `common/fixtures/parity/README.md` is authoritative.

### 2.1 Layout of one case

```
manifest.json            case, recording, window [t0, t1], mode, labVersion, config sha256, frame count, stage list
inputs/times.npy         float64 [n]  analysed frame times (s, video clock)
inputs/grids.npy         uint8  [n, 135, 240]  seg class grid (what setup() receives)
inputs/depth.npy         float16 [n, 68, 120]  metric depth (m) as stored by the inference pass
inputs/motion.npy        float32 [m, k] + inputs/motion.json (column names, source-frame times)
inputs/sensors.json      the sensors dict the pipeline receives (arrays as lists)
inputs/lidar/            the LiDAR frames the provider returns for these times (depth.npy f16, conf.npy u8, K.json), lidar mode only
frames/seg/<i>.png       S1 only: the source frames (resized to the model input) for the first 12 frames, plus
frames/seg/expected.npz  … the model's raw output and the grid, so the Swift front end can be checked end to end
stages/<stage>.jsonl     one line per frame: {"i", "t", "writes": {<attr>: <canonical value>}}
events.json              the run's events.json (speech, tone, beeps), canonical
hazards.json             the run's hazards.json, canonical
```

- **Arrays** are plain `.npy` (NPY v1, little-endian, C order, no pickles) so the Swift side can read them with a small NPY reader. There are no `.npz` files, except `frames/seg/expected.npz`.
- **`stages/<stage>.jsonl`** holds, after each stage runs, the stage's declared `writes` attributes (`engine.pipeline.stages.Stage.writes`).
  - **Canonical values:** dataclasses become dicts of their fields; numpy arrays smaller than 4096 elements become nested lists; larger arrays become a digest `{"shape", "dtype", "mean", "min", "max", "sha256"}`; floats are kept at full float64 precision (no rounding); sets become sorted lists; `Item` objects become dicts.
  - Attributes that hold engine objects with no stable value (callables, caches) are listed in the manifest under `skipped` with the reason.

## 3. Parity tolerances (Swift vs golden)

| What | Rule |
|---|---|
| seg grid (S1, from frames) | ≥ 99.5 % identical cells (Core ML vs PyTorch, int8) |
| depth (S1, from frames) | median relative error ≤ 2 %, p95 ≤ 5 % (Core ML int8 vs PyTorch) |
| motion (S1) | Swift port of cv2 phaseCorrelate / Farneback (Accelerate, no OpenCV): dx, dy within 0.05 px; resid, foe within 2 % relative; INTER_AREA resize within 1 grey level (Lab-port front end; the live front end is checked by events only, §7) |
| rule stages (S2–S6, from golden inputs) | numbers within max(1e-6, 1e-6·\|v\|) (float64 in Swift); integers, labels, ids and roles exact |
| speech / beeps / tones | text, order, role, label, kind and counts exact; `t` / `tEnd` exact (same input times) |

- **Rule stages use float64** in Swift, so that replaying the golden inputs gives the same numbers.
- **Where the model stages differ** (seg / depth from Core ML), the end-to-end check compares the events only, with the equivalence rules (`RnD/tests/fixtures/equivalence/README.md`: `t` within ±1 analysed frame).

## 4. Recording sidecars (written while recording)

The sidecars (4.1, 4.2 and, since HKA26.3, 4.3 and 4.4) are JSON Lines, append-only and flushed per line, like the telemetry (crash safe). They live next to the `.mov`. **Since HKA26.3 every recording has both** (Live guidance always runs; with Capture feed off the app runs live and writes no recording at all); older recordings have none. All `t` values are **host time in seconds**, the same clock as `telemetry.jsonl`.

### 4.1 `<name>.timings.jsonl`: workflow step costs

```json
{"type": "header", "spec": "hackeye-timings/1", "name": "...", "device": "iPhone13,4", "os": "27.2.1",
 "configSha256": "...", "labVersion": "v26.5.22", "poseSource": "arkit",
 "models": {"seg": {"file": "...", "computeUnits": "cpuAndNeuralEngine"}, "depth": {"file": "...", "computeUnits": "cpuAndNeuralEngine"}},
 "scheduler": "free", "stages": ["seg", "depth", "motion", "surface_region", "...", "audio"]}
{"type": "frame", "t": 123456.80, "frameT": 123456.77, "i": 17, "src": 412, "droppedSince": 3,
 "queueMs": 1.2, "stages": {"seg": 31.4, "depth": 5.6, "surface_region": 0.4, "...": 0.0}, "totalMs": 48.9,
 "thermal": "nominal"}
{"type": "motion", "t": 123456.81, "frameT": 123456.80, "src": 413, "ms": 0.9}
{"type": "end", "t": 124050.3, "frames": 3600, "sourceFrames": 17820, "dropped": 14220, "fps": 6.06,
 "stagesP50": {"seg": 31.0}, "stagesP90": {"seg": 34.2}, "totalP50": 47.1, "totalP90": 55.0,
 "poseUsed": {"arkit": 3600, "legacy": 0}}
```

- **`poseSource` (HKA26.3, header of both sidecars):** `"arkit"` when the session runs on the ARKit backend, `"legacy"` on the AVCapture fallback (gyro / cadence pose). When it is `"legacy"` because ARKit was not used, `arkitUnavailable` (`unsupported` | `camera` | `sessionFailed`, §5) is written next to it; the key is absent when ARKit runs. Both are known when the session is configured, before the first frame.
- **`poseUsed` (HKA26.3, `end` line):** the processed frames that came with the ARKit pose and those that did not (the session dropped to the legacy pose mid-run); `arkit + legacy = frames`.

- `frame` covers one processed (analysed) frame: `frameT` is the camera timestamp of the frame, `t` is when processing finished, `src` is the source frame index (the telemetry `frame.i`), and `droppedSince` counts the source frames skipped since the previous processed frame.
- `motion` lines cover the per-source-frame motion step, which runs on every frame. They may be sampled (every line, or every Nth with `"every": N` in the header).
- `stages` keys are the stage names of `STAGES` plus `seg`, `depth`, `motion`, `preprocess` and `audio`, in milliseconds.
  - `preprocess` (as built) = the model-input conversion, the LiDAR grid and the refresh of the motion / sensor series (§7, rebuilt before every analysed frame from the last 30 s); `motion` = that source frame's motion step.

### 4.2 `<name>.live.jsonl`: live speech and beeps

```json
{"type": "header", "spec": "hackeye-live/1", "name": "...", "configSha256": "...", "labVersion": "v26.5.22", "poseSource": "arkit"}
{"type": "speech", "t": 123460.10, "frameT": 123460.03, "role": "...", "text": "...", "trackId": 12, "urgency": "danger",
 "clock": 12, "clockText": "...", "pan": 0.0, "spokenT": 123460.31}
{"type": "tone", "t": 123461.00, "frameT": 123460.97, "kind": "collision-center", "frequencyHz": 880, "durationSeconds": 0.08,
 "gain": 1.0, "chirp": null, "pan": 0.0, "playedT": 123461.01}
{"type": "beeps", "t": 123461.00, "tEnd": 123463.5, "kind": "...", "label": "...", "clock": 12, "minSteps": 2.1,
 "urgency": "danger", "text": "..."}
{"type": "end", "t": 124050.3, "speech": 41, "tones": 380, "beeps": 22}
```

- **Fields** are exactly the Lab's `events.json` items (`RnD/lab/CONTRACTS.md` §7.15), with these additions:
  - `frameT` is the analysed frame's camera time; it maps to the Lab's `t` (video time = `frameT − video.firstFrameHostT`);
  - `spokenT` / `playedT` are when the audio actually started;
  - `skipped: true` marks an utterance dropped by the audio layer (still busy), with the reason.

### 4.3 `<name>.resources.jsonl`: memory, CPU and device state (HKA26.3)

Written with every recording, next to the other two sidecars, by a sampler that runs while the live session runs (one `sample` a second on its own utility queue). Lines reach the file through a bounded buffer on a background serial queue: when the buffer is full the sample is dropped and counted, so the analysis and capture path never wait for the disk.

```json
{"type": "header", "spec": "hackeye-resources/1", "name": "...", "device": "iPhone17,2", "os": "27.2.1",
 "appVersion": "26.3 (1)", "labVersion": "v26.5.22", "backend": "arkit", "lidar": true, "sceneDepth": true,
 "battery": {"level": 0.82, "state": "unplugged", "lowPowerMode": false}}
{"type": "sample", "t": 123457.0, "memFootprintMB": 612.4, "memAvailableMB": 2310.0, "cpuPct": 41.5,
 "cpuPctNamed": {"other": 41.5}, "thermal": "nominal",
 "battery": {"level": 0.82, "state": "unplugged", "lowPowerMode": false}, "brightness": 0.6, "fps": 6.0, "droppedSource": 14}
{"type": "end", "t": 124050.3, "duration": 593.0, "samples": 593, "dropped": 0,
 "mem": {"p50": 640.0, "p90": 702.0, "max": 731.0}, "cpu": {"p50": 40.1, "p90": 55.3, "max": 71.0},
 "battery": {"levelStart": 0.82, "levelEnd": 0.80, "smallestStep": 0.01}, "thermalFirstT": {"fair": 123900.0}}
```

- `memFootprintMB` is `task_vm_info.phys_footprint`, the figure jetsam uses; `memAvailableMB` is `os_proc_available_memory()`.
- `cpuPct` is the whole process, **100 = every core busy**: the delta of user + system time over `task_threads()` / `thread_info(THREAD_BASIC_INFO)` plus the totals of ended threads (`task_info(TASK_BASIC_INFO)`), divided by the wall time and the core count. `cpuPctNamed` has an entry per thread the app named itself (`hackeye.*`) and `other` for the rest. iOS has no CPU per GCD queue: the analysis and motion steps run on GCD queues, so today everything is in `other`.
- `battery` (`UIDevice`, monitoring on for the session) and `brightness` are read on the main actor and may be one tick old; the keys are absent when unknown. The battery level moves in coarse steps, so a drain rate is only meaningful for runs of 30 min or more; `end.battery.smallestStep` is the smallest level change seen.
- `fps` = analysed frames in the last second; `droppedSource` = source frames dropped in the last second.
- `end`: `mem` and `cpu` are p50 / p90 / max (percentiles as in 4.1) over all samples offered, dropped ones included; `dropped` counts samples the buffer dropped; `thermalFirstT` has the first `t` of `fair` / `serious` / `critical` (key absent when never reached).
- **Per frame (timings, 4.1):** each `frame` line also has `memFootprintMB` and `cpuMs`, per stage like `stages`: the CPU milliseconds of the thread that ran the stage (`CLOCK_THREAD_CPUTIME_ID`); `stages[x] - cpuMs[x]` is time spent waiting (Neural Engine, GPU, locks). `motion` is measured on the motion queue's thread. The existing keys are unchanged.
- **MetricKit:** the app subscribes `MXMetricManager` at launch and saves each payload as `Documents/metrickit/<date>-<kind>.json` (`metrics` or `diagnostics`). Payloads are daily aggregates, delivered up to 24 h after the day they cover, and the Neural Engine has no separate time or energy figure in them. The app has no export step, so when a recording ends the files written since the last export are copied into `<last part folder>/metrickit/`.
- Energy per walk is measured with Instruments' Power Profiler (E6); the battery level and MetricKit are cross-checks only.

### 4.4 `<name>.stages.jsonl` + `<name>.stages.bin`: the per-frame stage record (HKA26.3)

Written with every recording, next to the other sidecars, so the Lab can tell a difference that comes from the model stage (Core ML int8 + the hardware front end) from one that comes from the rules: it replays the rule stages on the phone's own grids and diffs stage by stage. The values are encoded by the same code as the golden replay (`Apple/Models/Workflows/Live/Sidecars/Canonical/`: `Canon`, `SceneCanon`, `ObjectCanon`, `CanonJSON`), in the canonical form of §2.1 / `common/fixtures/parity/README.md` (digests from 64 elements, `$same` references for a value of 256+ characters that equals one dumped earlier in the frame, non-finite numbers as the strings `"NaN"` / `"Infinity"` / `"-Infinity"`).

```json
{"type": "header", "spec": "hackeye-stages/1", "name": "...", "configSha256": "...", "labVersion": "v26.5.22", "poseSource": "arkit",
 "stages": [{"name": "surface_region", "writes": ["adopted", "group", "..."]}],
 "skipped": {"detection.geo": "engine object ...", "output_frame": "not run live ..."},
 "bin": {"seg": {"dtype": "uint8", "layout": "..."}, "depth": {"dtype": "float16", "shape": [68, 120], "layout": "..."},
         "lidar": {"dtype": "float16", "shape": [68, 120], "layout": "row-major little-endian, metres, NaN = none; after depth"}},
 "canonical": {"listMax": 63, "sameMinChars": 256}, "segRaw": "...", "segment": {"session": "...", "part": 1}}
{"type": "frame", "i": 17, "src": 412, "frameT": 123456.77, "t": 123456.80, "videoT": 41.2, "binOffset": 833000, "binLength": 48720,
 "seg": [135, 240], "depth": [68, 120], "lidar": [68, 120], "lidarT": 123456.75,
 "segRaw": {"shape": [1, 48, 184, 320], "dtype": "float16", "mean": -3.1, "min": -21.0, "max": 14.5, "sha256": "..."},
 "stages": {"surface_region": {"group": "road", "region": {"...": "..."}}, "detection": {"items": [], "dmap": {"shape": [68, 120], "dtype": "float16", "...": "..."}}}}
{"type": "end", "t": 124050.3, "frames": 3600, "dropped": 0, "bytes": 233472000, "maxPending": 3}
```

- One `frame` line per **analysed** frame (`i`, `src`, `frameT` and `t` as in the timings `frame` line, so the two files join on `i`); `videoT` is the pipeline's `t` (seconds on the run's video clock, the corpus' `t`). `stages` holds each stage's declared `writes` after the stage ran, in pipeline order, the stages that write nothing left out. Unlike the corpus (every 4th frame) every analysed frame is written.
- **Skipped attributes** (`header.skipped`): `worldtracks._t_wt` (a timer), `detection.geo` (an engine object) and the whole `output_frame` stage (not run live); `egostate_pathchange.dscale` / `gait_check` are `null` while there is no depth scale (no LiDAR) and left out once the engine object exists, as in the corpus.
- **Live differences from the corpus:** the live runner keeps one depth map and one grid, so `detection.j` (the index into the depth series) is always 0, and the series attributes (`mt`, `cad`, `hcum`, `stat`, `j` of `egosignals_lookup`) are those of the last 30 s window the frame was rebuilt from (§7), not of the whole run.
- **`<name>.stages.bin`:** little-endian, one block per written frame appended at `binOffset`, `binLength` bytes: the seg class grid exactly as `setup()` receives it (uint8, row-major, `seg` = [rows, columns] from the frame line; 240 columns, rows follow the video aspect: 135 for 16:9 landscape), then, when `depth` is not `null`, the stored depth grid (float16, 68 x 120, metres, NaN = none), then (HKA26.5), when `lidar` is not `null`, the LiDAR grid (below). About 49 KB per landscape frame, 65 KB with LiDAR. A dropped frame writes neither a line nor bin bytes, so the offsets stay contiguous.
- **`lidar` / `lidarT` (HKA26.5 26.5.2):** the LiDAR grid exactly as the live runner received it for this frame (`LiveRunner.Frame.lidar`, from `LiveFrontEnd.lidarGrid` on the depth grid: float16 little-endian, 68 x 120 row-major, metres; a cell without a value is the quiet NaN `0x7E00`), appended after the depth block. The frame line has `"lidar": [68, 120]` and `"lidarT"`, the host time (s) of the depth frame the grid came from, or both `null` when the frame had no LiDAR (then no bytes). `binLength` covers the whole block, so readers that do not know `lidar` skip it; the spec stays `hackeye-stages/1`. With it the Lab replays the phone's own LiDAR per analysed frame instead of the nearest saved `lidar.bin` record (`lidar.bin` keeps every 2nd depth frame). +16 KB per frame (82 KB/s at 5 fps).
- **`segRaw`:** the digest of the seg model's raw output (the logits, shape `[1, classes, h, w]`, in C order whatever the strides of the Core ML array), computed on the writer's queue. The raw output itself is not stored.
- `end`: `frames` written, `dropped` (frames the writer was too far behind for), `bytes` of the `.bin`, and (HKA26.5 26.5.4) `maxPending`, the most frames that waited in the writer's buffer at once.
- **Writer:** the same never-block rule as 4.1 / 4.3. The analysis thread builds the canonical values of each stage's writes right after the stage (`Canon` values, so later stages cannot change them; timed as the `record` stage in the timings `frame` line, with its `cpuMs`) and hands the frame over; the JSON text, the `$same` detection, every sha256 and digest and the file writes run on a background serial queue with a bounded buffer (16 frames since HKA26.5 26.5.4, was 4; a queued frame is about 0.2 MB). When the buffer is full the frame is dropped before anything is built and counted. A frame the writer drops leaves a gap in `i`.
- **Debug switch:** the stage record is on by default while recording. The `UserDefaults` key `debug.stageRecord` (`defaults write <bundle id> debug.stageRecord -bool NO`, or the launch argument `-debug.stageRecord NO`) turns it off; there is no UI toggle. It is the app's only debug switch (DevDebug was removed in v26.1).

### 4.5 Timings parity fields (HKA26.5)

Two additions to `<name>.timings.jsonl` (§4.1) that record what the phone's runner used, so the Lab's replay of a recording can be exact. Every time is **host seconds** (the telemetry's clock, as `frameT`); the Lab converts to the video clock with the telemetry's `firstFrameHostT`.

```json
{"type": "runner", "t": 123400.12, "frameT": 123400.05, "src": 12, "gen": 1,
 "lens": {"hfovDeg": 65.0, "fx": 176.9, "fy": 176.9, "cx": 120.0, "cy": 67.5, "w": 240.0, "h": 135.0},
 "lensFrames": [123399.62, 123399.85, 123400.05], "imuStartT": 123391.9, "gpsStartT": 123392.4,
 "incremental": true, "switches": {"arkitWalking": true, "arkitPanning": true, "planeFitWithLidar": false}, "poseEffective": "arkit"}
{"type": "frame", "...": "...", "sensorCut": {"imu": 123401.31, "gps": 123400.9, "ar": 123401.28, "egoMode": "incremental"}}
```

- **`runner` line:** one per runner, i.e. per run: the first analysed frame of a session and the first after every new run (an orientation change starts a new generation). Written after that frame's step, so `incremental` and `poseEffective` are the values the run was set up with.
  - `t`: when the line was made; `frameT` / `src`: the run's first analysed frame (as in the `frame` line; `src` is the part's telemetry index); `gen`: the run's generation.
  - `lens`: `settings.lens` of the run (`RunInputs.sourceLens` on the grid: the median per-frame K scaled to the grid, `hfovDeg` = the run's hfov), or `null` when the K did not give one.
  - `lensFrames`: the host times of the analysed frames whose K entered that median (`LiveSensors.lens(frames:)` over the frames held, up to 40 s, at setup).
  - `imuStartT` / `gpsStartT`: the host time of the oldest device-motion IMU / GPS sample the live sensors held at setup, or `null`. The run's ego source starts reading there (its cursor starts at the oldest row at its first drain, in the same frame), so on a cold start this is where the run's IMU history begins.
  - `incremental`: the run-anchored series (`EgoIncremental`) were valid after setup; `switches`: the runner switches (`LiveRunner.arkitWalking`, `arkitPanning`, `planeFitWithLidar`; the Lab's `arkit_walking`, `arkit_panning`, `plane_fit_with_lidar`); `poseEffective`: "arkit" | "legacy".
- **`sensorCut` (frame line, optional):** which sensor samples the frame's step saw; a key is left out when it has no value.
  - `imu` / `gps`: the time of the newest IMU / GPS sample the incremental series had taken in after the step (`EgoIncremental.ingest`, which drains `LiveEgoSource` both on the side queue and in `runner.step`). Every sample up to it was available to the frame; none after it. Absent when the incremental series do not run.
  - `ar`: the time of the newest ARKit pose the run's pose track held when the step began (the track is fed by the motion queue as frames arrive).
  - `snap`: the newest IMU sample of the sensors snapshot handed to the step: the first frame's setup and the 30 s rebuild read the samples up to it. Absent when the frame used the incremental series (no snapshot is built).
  - `egoMode`: "incremental" (the run-anchored series: cut at `imu` / `gps`), "rebuild" (the series built from the snapshot: the first frame without the incremental series, or the 30 s fallback: cut at `snap`) or "none" (no refresh).
- The fields only record: nothing the phone computes or says depends on them.

## 5. ARKit recording mode

- **Always on (HKA26.3):** there is no toggle. ARKit is the session on the Wide camera wherever `ARWorldTrackingConfiguration.isSupported`, for Capture feed, Live guidance or both (live-only sessions included). The old `captureFeed.arkit` setting is deleted at launch (`LegacySettingsMigration`).
- **Fallback to AVCapture:** `arkitUnavailable` is written in the telemetry, timings and live headers (absent when ARKit runs): `unsupported` (no world tracking), `camera` (not the Wide camera), `sessionFailed` (`ARSession didFailWithError`: the camera stops, which finishes the recording files, restarts on AVCapture and the workflows start again, so the new file is the AVCapture part).
- **The session:** an `ARSession` with `ARWorldTrackingConfiguration`, `frameSemantics = .sceneDepth` when supported, `planeDetection = .horizontal`, `worldAlignment = .gravity`, and the default video format (record which one). The AVCapture session is not used. CoreMotion keeps running.
- **Header:** `depth: {"enabled": true, "sensor": "arkit", "file": "<name>.lidar.bin"}` and `arkit: {"format": [w, h, fps], "worldAlignment": "gravity", "sceneDepth": true, "planeDetection": "horizontal"}`. The LiDAR file keeps the `HELIDAR1` container (`sceneDepth.depthMap` + `confidenceMap`, with intrinsics scaled to the depth size).
- **Frame lines** keep `K` from `ARFrame.camera.intrinsics`.
- **New line types:**

```json
{"type": "arpose", "t": 123456.80, "T": [16 floats, column-major camera-to-world], "tracking": "normal|limited|notAvailable", "reason": "initializing|excessiveMotion|insufficientFeatures|relocalizing|null"}
{"type": "plane", "t": 123456.80, "id": "uuid", "event": "add|update|remove", "center": [x, y, z], "extent": [x, z], "T": [16 floats], "alignment": "horizontal", "classification": "floor|none|..."}
```

- One `arpose` line per video frame; `plane` lines on anchor add, update (throttled to 2 Hz per anchor) and remove.
- **The live workflow in ARKit mode** gets its frames from `ARFrame.capturedImage` and its LiDAR from `sceneDepth`. It uses the same config and stages.
- **ARKit pose is used live (user, 2026-12-27; was "recorded, not used" until then):** in ARKit mode the live run takes its **heading** (ARKit camera yaw, + = right) and its **speed** (horizontal chord over 2 s) from the pose, and `ego_pose` gets `poseX` / `poseY`. Only `normal` tracking is used; other states start a new segment, and the gap is bridged by the gyro heading (`Live/Engine/egosignals/ARPose.swift`, `Stages.arkitHeading`, `egostate`). **Not live-only any more (Lab v26.6.7):** the Lab has the same algorithm as `ego.poseSource` `"arkit"` / `"auto"` (`engine/egosignals/arpose.py`, a port of `ARPose.swift`; `stages._arkit_heading`, the `egostate` speed branch, the memory speed, `ego_pose`; `"auto"`, the default, uses the pose when the recording has `arpose` with mostly normal tracking). A Lab replay of an ARKit recording with the ARKit pose reproduces what the phone says in ARKit mode; a replay with `"legacy"` ignores the pose. The 2026-12-27 walks (0024-0026) were recorded before the pose went live, so the phone ran the gyro / cadence pose on them: the **live-walk parity gate stays open until a walk recorded with the ARKit pose live exists** (compare the live sidecar / `ego_pose` of the app with the Lab replay, the v26.6.0 parity rule). Checked on the 2026-12-27 walks: tracking normal on 99.8 % of frames, turns vs compass 1.5–2.6 deg per 2 s (p50), start-to-end distance within 4–8 % of GPS, speed p50 1.45 vs GPS 1.41 m/s.

## 6. App layout (Swift)

- All new app code is in `Apple/Models/Workflows/` (a synced group of the app target, so files are picked up without pbxproj edits):
  - `Live/Config/`: the frozen config decoder and the sha256;
  - `Live/Inference/`: seg, depth, motion, preprocessing;
  - `Live/Engine/<package>/`: one folder per Python engine package (`surface`, `tracking`, `depthscale`, `worldmap`, `speech`, `sounds`, …), mirroring `RnD/src/engine/`;
  - `Live/Pipeline/`: `RunState`, `FrameState`, the stage list, `LiveRunner` (the stages run causally, one analysed frame at a time), `Finish` (`output_frame`, `finish`);
  - `Live/Runtime/`: `LiveWorkflow` (the free-running scheduler, a `FeedWorkflow`), `LiveFrontEnd` (camera buffer → model inputs), `LiveSensors` (`iphone.extract` for live samples);
  - `Live/Audio/`: speech + tone generator;
  - `Live/Sidecars/`: timings, live, resources and stage-record writers; `Live/Sidecars/Canonical/`: the canonical encoder shared with the golden tests;
  - `ARKit/`: the ARKit capture backend.
- **UI (HKA26.3):** a bottom `TabView`: Cameras (the Capture feed switch and the camera list) and Settings (Location, Side, Height, and the version block "Version <v> (<build>)" / "Lab <labVersion>", read by VoiceOver as one element "App version 26.3, build N, Lab v26.x.y"). The Settings keys are the `captureFeed.*` ones; opening a camera reads them as before.
- **Resources:** the models and the frozen config are bundled from `Apple/Models/Workflows/Live/Resources/`.
- **Tests** are in `Apple/HackEyeTests/Parity/`. A "Copy parity fixtures" script phase rsyncs `common/fixtures/parity/` and `HackEyeTests/Parity/Fixtures/` into the test bundle (`ParityRoot/`), so the parity suites also run on the phone. `HACKEYE_PARITY_FULL=/path` (else `~/media/hackeye/parity`) enables the optional full replay.
- **Build:** the app target is built with `SWIFT_OPTIMIZATION_LEVEL = -O` in Debug too (at `-Onone` the rule stages are about 35x slower).
- **Swift only:** no OpenCV or other C/C++ libraries; Apple frameworks (Core ML, Accelerate, vImage, VideoToolbox, AVFoundation, ARKit) only.
- **Naming:** Swift types mirror the Python names (`RunState`, `FrameState`, `Item`, `SpeechPolicy`, …), and every ported function carries a `// py: <module>:<function>` comment, so reviews can diff the two side by side.

## 7. Live-only behaviour (phone precedence)

**Lab v26.7.0 (2026-12-30), after the replay gate.**

What the live workflow does differently from the whole-run Lab setup (`ego.setup: "whole"`, the v26.5.22 setup; the frozen config `hkm-v26.5.22.json` has no `ego.setup`). The golden corpus is re-captured at v26.7.0 through `CausalRunner` with the phone's runner switches and the bundled `hkm-v26.6.11.json` (`ego.setup` "causal"), so the corpus now covers the rule stages on the live path; what it cannot cover (the live front end, the ARKit capture, the sensor cutoff) is judged on the device (walk recordings, the Lab's "App vs Lab (live)" and "Cost (app timings)" panels) and, since Lab v26.7.0, **stage by stage on the phone's own stage record** (§4.4: `RnD/tools/ab/phone_replay.py` replays `CausalRunner` on the phone's seg and depth grids, frame list, sensor cutoffs, telemetry and LiDAR with the bundled config, and diffs every stage write against the record).

**Since Lab v26.7.0 the Lab's `CausalRunner` (`ego.setup: "causal"`, the default; `RnD/lab/CONTRACTS.md` section 7.3p) computes what the app's `LiveRunner` computes:**

- **Run-anchored ego series (HKA26.4 26.4.4, Lab P1):** the series (cadence, stationary, heading, walking yaw, pitch / roll, flow pan) equal the whole-run batch over the samples so far, handed to the stages as the last 30 s of rows. The cadence step `dt` is fixed at the first update like the app (`EgoIncremental`: the median diff of the vertical grid, plus the window / stride tie check). The Lab keeps a whole-recording batch computed once and recomputes per frame only a bounded tail seeded from it (bit for bit equal to the brute-force definition; 2.5 ms per frame, flat in the run length). **Fallback = the 30 s rebuild with heading stitching** (the pre-v26.7.0 causal runner), under the app's support predicate: non-mobile rig, raw IMU mode, GPS or device heading, gyro bias not corrected, samples out of order, a window-length tie.
- **ARKit walking frame (26.4.10, P2) and pan (26.4.11, P3):** when the ARKit pose is in effect, the walking frame is forced to "arkit" at setup (`ARTravelYaw` = `arwalk.py`; no FOE, no GPS series) and the tracking pan comes from the ARKit yaw (`arkitPanHeading`: the yaw step within one ARKit segment, the image shift's change over the gap otherwise, a hold when the image motion is not computed). The frozen config is unchanged (walkingFrame "auto", `arkitWalk.auto` false): both are runner behaviour, switchable in the Lab (below).
- **Image motion skipped on ARKit-live runs, on demand otherwise (P4):** when the recording's poses make the run ARKit-live under the default config (`live.arkit_live_plan`), the Lab's inference pass stores only the frame times (`motion.npz` `imageMotion` false; source frames `grab()`bed, never converted or correlated), as the phone's motion step does no image work there. A collision re-run whose config needs the image motion (switches off, other walking frame) computes it once in a motion-only pass and caches it.
- **No plane fit (P5):** none when LiDAR is in effect (26.4.14: LiDAR's scale replaces the anchor; frames without a LiDAR scale have no plane fallback, `depthPitchDeg` and the camera height unit are null) and none once the anchor is frozen (26.4.2, exact: nothing reads the fit after the freeze). No-LiDAR runs fit as before.
- **Pace (26.4.15, P6):** the phone paces its analysis statically (5 fps recording, 8 fps live-only; timings header `scheduler` "paced-5fps"). The Lab replays the sidecar's frame list; a recording without one falls back to **5 fps** (was 3). The header `scheduler` is stored in the run doc (`timingsScheduler`).
- **Runner switches (P7):** the app's `LiveRunner` switches `arkitWalking`, `arkitPanning`, `planeFitWithLidar` (and the Lab's `anchored`) are the keywords of `CausalRunner` with the app's defaults (true, true, false, true). In the Lab they are the collision re-run override group `runner` (`arkit_walking`, `arkit_panning`, `plane_fit_with_lidar`, `anchored`); **they are not keys of the device config**, so the app needs no new config keys and the export carries no `runner` group.
- **LiDAR grid (W5):** `lidar.bin` keeps every 2nd depth frame (`CaptureFeedWorkflow.swift` `depthStride` 2) and the paced analysis always falls on the unsaved ones, so the phone's own LiDAR depth of an analysed frame is not in any recording. The Lab's provider (`lab.stages.collision.lidar_provider`) answers with the time-weighted mean of the two records around the frame (median |delta `detection.lid_scale`| against the phone's: 0.0057 -> 0.0027 on 0066, 0.0062 -> 0.0029 on 0063). The golden corpus stores that answer per frame (`common/fixtures/parity/README.md`, "LiDAR provider").
- **Lens K (W5):** the Lab builds the lens from the phone's pre-setup frames (`lens_t` of `sensor_cutoff.npz`: the median K of the frames the phone's analysis was offered up to its first analysed frame, `requests.lens_frame_times`), not from the whole recording; a run without the phone's frame list keeps the whole-recording median.
- **Sensor cutoff (W5):** the per-frame cutoff of the samples a frame sees is `frame finish - rule-stage ms` of the timings line (`requests.frame_cutoff`: the moment `LiveRunner.step` pulls the samples); the Lab estimates it from the timings, the phone has the real value. Without a sidecar: `t + ego.setupSensorLeadS` (0.10 s).

**Replay gate (Opus, 2026-12-30; `tools/ab/phone_replay.py`, full walks 0062, 0063, 0065, 0066, reports in `RnD/docs/plans/v26.7.0.md` "Results").** The ego series (heading, cadence, walking yaw, flow / ARKit pan), the lens and the horizon match the phone to the last float bits on 0063 and 0066 (warm starts). The LiDAR chain cannot match (above): `detection.lid_scale` and `dmap` differ on every frame and every stage downstream differs through them, so the rule stages' parity is proven by the golden corpus the app replays (L1.3), not by the walk replay.

**Known differences (Lab vs phone, not closable in the Lab):**
- **Cold start:** a run that is the first after an app launch (0062; the app was not restarted between runs): the phone's live motion recorder starts with the live analysis, about 0.13 s after the first video frame, while the recording's telemetry IMU started 8 s earlier. The phone's heading origin and first cadence differ, and a constant 0.46 deg heading offset follows. Warm runs match.
- **Live IMU history at setup:** on 0065 the cadence is 3.082 at frame 0 against the Lab's 3.078 and the heading has a 0.007 deg offset: the phone's live IMU history at setup differs from what the telemetry holds (warm run).
- **Sensor cutoff:** estimated from the timings (above).
- **Frames the writer dropped:** the phone analysed them, the stage record has no grid for them; the replay runs them on the previous frame's grid (0063 frames 36-38, 0066 frame 118) and does not compare them.

**Proposal for the app (Xcode prompt), to close the LiDAR and start-up gaps:**
- the stage record carries the analysed frame's LiDAR grid (float16 68x120 after the depth block; a `lidar` shape and `lidarT` in the frame line) **or** the capture feed never skips the LiDAR record of an analysed frame (`depthStride` keeps the record nearest to each analysed frame);
- the timings header gets `imuStartT` (the first IMU sample the live feed holds) and `lens {fx, fy, cx, cy, w, h}` with `lensFrames` (the frames it was built from);
- the timings `frame` line gets `ingestT`, `lastImuT`, `lastGyroT`, `lastGpsT` (the real sensor cutoff instead of the estimate).

**Platform-specific, not ported (stays different on purpose):**

- **Front end:** every model input is made from the camera buffer (420f, sensor orientation) in one `VTPixelTransferSession` scale, then turned upright by vImage straight into the model's input buffer:
  - seg: scaled to the letterbox image size and rotated into a black canvas at the Lab's letterbox offset; the argmax is taken only at the 240 x 135 grid points the Lab's nearest-neighbour grid reads (identical result); the grid is 240 x round(240 * srcH / srcW) in every orientation (240 x 320 for a 960x1280 portrait recording, checked on 0062 against the phone's stage record); the depth grid is 120 x 68 in every orientation (portrait squashed, as in the Lab);
  - depth: one scale straight to 640x352 / 352x640;
  - motion: each source frame scaled to 160x90 as full-range 420; the luma plane is the gray frame (the Lab uses RGB2GRAY of the decoded RGB).
  The hardware scaler averages (no aliasing on a 1-pixel 420f checkerboard, about 0.5 ms per pass). The Lab resizes the decoded frame with INTER_AREA. This is the source of the replay's seg / depth input and the reason the replay starts from the phone's grids.
- **Live video format (26.4.13):** live-only ARKit runs use the smallest 30 fps format the seg and depth inputs still read without upscaling; recording keeps 1920x1440. A no-op on the A14 rules; Lab replays are unaffected.
- **Runtime-only paths (26.4.12 and the `EgoIncremental` runtime fallbacks):** motion backpressure and the fallback after a lost sample block happen on AVCapture runs only; the replay diff shows them if they occur in a recording.
- **ARKit pose position in the map:** the app's map does not take the ARKit *position* (`PoseTracker` integrates the ego speed along the ego heading; `ego_pose` is a sidecar value only, `WorldMap.swift:51-60`, `Stages.swift:970`). Lab-only options (Lab v26.6.8): `worldmap.poseFrom` "arkit" and `worldmap.alignWithArkit` ("full" default = as the app).
- **Camera height:** the app's is the LiDAR ground plane's 10 s median, else the setting / phone prior (`Stages.swift:498-500`, `Finish.swift:14-20`); it records the ARKit plane anchors but nothing reads them. **Lab-only option (Lab v26.6.9):** `depth.cameraHeight.source` "arkit-plane" / "auto" (`engine.egosignals.arfloor`); the default is "lidar" (= the app).
- **ARKit walking direction as a config option:** `ego.walkingFrame` "arkit" (and "auto" with `ego.arkitWalk.auto`) is the Lab config form of the ARKit travel-yaw frame. The phone forces it on ARKit runs; the Lab does the same in its live path through the runner switch (above), while the config default stays the FOE so that the whole-run setup and the golden replay do not change.
- **`ego.poseSource` and the ARKit guard (HKA26.3 A1.2):** "legacy" | "arkit" | "auto" (`PoseSourceRule`, a port of `stages.arkit_pose_in_effect`). "legacy" ignores ARKit. "arkit" / "auto" use `ARPoseTrack` when there are poses, decided **once at setup from the poses available then**: with at least `ego.arkit.minPoses` (150) poses it is not used when none is normal, and for "auto" also when fewer than `ego.arkit.minNormalFrac` (0.5) are; fewer poses are too few to judge, so ARKit is used. Batch / replay (`Pipeline.run`): the poses are the recording's `arpose` arrays, byte-for-byte the Lab's whole-run rule. Live: both runners judge the poses up to the first analysed frame's sensor cutoff (about 2 s, normally under 150: not judged). The resolved value (`poseEffective`) feeds the timings `poseUsed` counts and the hazards `settings.ego.poseSourceEffective`.
- **No GPS step length live** (it needs >= 60 s of good GPS over the whole run); the step stays the prior, corrected online by `ego.gps.speedScale`.
- **`noCut` merges** that continue an earlier phrase are not spoken again (the Lab marks them `unspoken`).
- **Runs:** a change of orientation starts a new live run (the Lab analyses each recorded part on its own); the run's video clock starts at its first source frame.
- **Scheduler:** the phone paces statically (above); every source frame gets the motion step (on ARKit-live runs: no image work).
- **Batch equivalence still holds:** fed the whole run's series, `LiveRunner` reproduces `events.json` / `hazards.json` exactly on all 6 cases (simulator and A14).

**Measured on the A14 (walks `Chest-left-iphone-0024`, `Chest-right-iphone-0026`, 2026-12-27, with the hardware front end, before the ARKit pose went live and before the HKA26.4 cuts):** about 6 analysed fps in the first minute, then 2.2-2.7 fps; thermal "serious" from minute 2-4; stage p50 (0026) preprocess 114 ms, worldmap_step 83, detection 78, seg 56, depth 16, motion 20 per source frame; speech frame-to-spoken latency 0.42-0.48 s (p50), no phrase skipped. HKA26.4 reworked the cost (run-anchored history, static pace, no plane fit with LiDAR); its figures are in the Apple DECISIONS "HKA26.4".
