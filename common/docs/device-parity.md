# Device parity contract (HKA26.2 / Lab v26.5.22)

The iOS app runs the Lab's default collision workflow live, with **audio output only** (speech + beeps, no visuals). This document is the contract between the Lab (Python, `RnD/`) and the app (Swift, `Apple/`). Plan: `Apple/docs/plans/HKA26.2.md`.

The Lab default is the source of truth. Parity means the same config, the same stage order and the same outputs within the tolerances in §3, given the same inputs.

## 1. Frozen device config

- **Writer:** `RnD/tools/export_device_config.py` (run inside the rnd image).
- **File:** `common/config/device/hkm-v<lab version>.json`, for example `hkm-v26.5.22.json`. One file is committed per Lab version that the app adopts.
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

## 2. Golden corpus

- **Writer:** `RnD/tools/parity_golden.py capture`, which reuses the determinism setup of `RnD/tools/equivalence.py` (spawned workers, CPU, single-threaded, fixed seeds).
- **Source:** recording `Chest-left-iphone-0014`, a default `hkm` analysis (736p, 6 fps, the Lab default inference).
- **Cases** (`<case>` = `<window>__<mode>`):
  - windows: three 40 s windows inside 0–450 s, picked by the tool for event density (most speech + beeps), listed in the manifest;
  - modes: `lidar` (the LiDAR provider on, the default) and `nolidar` (`depth.lidar.mode = "off"`, i.e. the no-LiDAR curve).
- **In git:** `common/fixtures/parity/<case>/` must stay under ~60 MB in total. The **full 0–450 s replay** (inputs + expected `events.json` / `hazards.json`) goes to `~/media/hackeye/parity/<case>/`, outside git, in the same layout.

**As built (v26.5.22):** six 12 s cases. Size limits forced deviations from §2.1 (every 4th frame in stage dumps, digests from 64 elements, `$same` references, LiDAR stored as provider answers, frames in one case). `common/fixtures/parity/README.md` is authoritative.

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
| motion (S1) | Swift port of cv2 phaseCorrelate / Farneback (Accelerate, no OpenCV): dx, dy within 0.05 px; resid, foe within 2 % relative; INTER_AREA resize within 1 grey level |
| rule stages (S2–S6, from golden inputs) | numbers within max(1e-6, 1e-6·\|v\|) (float64 in Swift); integers, labels, ids and roles exact |
| speech / beeps / tones | text, order, role, label, kind and counts exact; `t` / `tEnd` exact (same input times) |

- **Rule stages use float64** in Swift, so that replaying the golden inputs gives the same numbers.
- **Where the model stages differ** (seg / depth from Core ML), the end-to-end check compares the events only, with the equivalence rules (`RnD/tests/fixtures/equivalence/README.md`: `t` within ±1 analysed frame).

## 4. Recording sidecars (written while recording)

Both sidecars are JSON Lines, append-only and flushed per line, like the telemetry (crash safe). They live next to the `.mov` and are optional: older recordings have none. All `t` values are **host time in seconds**, the same clock as `telemetry.jsonl`.

### 4.1 `<name>.timings.jsonl`: workflow step costs

```json
{"type": "header", "spec": "hackeye-timings/1", "name": "...", "device": "iPhone13,4", "os": "27.2.1",
 "configSha256": "...", "labVersion": "v26.5.22",
 "models": {"seg": {"file": "...", "computeUnits": "cpuAndNeuralEngine"}, "depth": {"file": "...", "computeUnits": "cpuAndNeuralEngine"}},
 "scheduler": "free", "stages": ["seg", "depth", "motion", "surface_region", "...", "audio"]}
{"type": "frame", "t": 123456.80, "frameT": 123456.77, "i": 17, "src": 412, "droppedSince": 3,
 "queueMs": 1.2, "stages": {"seg": 31.4, "depth": 5.6, "surface_region": 0.4, "...": 0.0}, "totalMs": 48.9,
 "thermal": "nominal"}
{"type": "motion", "t": 123456.81, "frameT": 123456.80, "src": 413, "ms": 0.9}
{"type": "end", "t": 124050.3, "frames": 3600, "sourceFrames": 17820, "dropped": 14220, "fps": 6.06,
 "stagesP50": {"seg": 31.0}, "stagesP90": {"seg": 34.2}, "totalP50": 47.1, "totalP90": 55.0}
```

- `frame` covers one processed (analysed) frame: `frameT` is the camera timestamp of the frame, `t` is when processing finished, `src` is the source frame index (the telemetry `frame.i`), and `droppedSince` counts the source frames skipped since the previous processed frame.
- `motion` lines cover the per-source-frame motion step, which runs on every frame. They may be sampled (every line, or every Nth with `"every": N` in the header).
- `stages` keys are the stage names of `STAGES` plus `seg`, `depth`, `motion`, `preprocess` and `audio`, in milliseconds.

### 4.2 `<name>.live.jsonl`: live speech and beeps

```json
{"type": "header", "spec": "hackeye-live/1", "name": "...", "configSha256": "...", "labVersion": "v26.5.22"}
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

## 5. ARKit recording mode

- **Toggle:** `captureFeed.arkit` (Bool, default off), shown only while Capture feed is on.
- **When on:** an `ARSession` with `ARWorldTrackingConfiguration`, `frameSemantics = .sceneDepth` when supported, `planeDetection = .horizontal`, `worldAlignment = .gravity`, and the default video format (record which one). The AVCapture session is not used. CoreMotion keeps running.
- **Header:** `depth: {"enabled": true, "sensor": "arkit", "file": "<name>.lidar.bin"}` and `arkit: {"format": [w, h, fps], "worldAlignment": "gravity", "sceneDepth": true, "planeDetection": "horizontal"}`. The LiDAR file keeps the `HELIDAR1` container (`sceneDepth.depthMap` + `confidenceMap`, with intrinsics scaled to the depth size).
- **Frame lines** keep `K` from `ARFrame.camera.intrinsics`.
- **New line types:**

```json
{"type": "arpose", "t": 123456.80, "T": [16 floats, column-major camera-to-world], "tracking": "normal|limited|notAvailable", "reason": "initializing|excessiveMotion|insufficientFeatures|relocalizing|null"}
{"type": "plane", "t": 123456.80, "id": "uuid", "event": "add|update|remove", "center": [x, y, z], "extent": [x, z], "T": [16 floats], "alignment": "horizontal", "classification": "floor|none|..."}
```

- One `arpose` line per video frame; `plane` lines on anchor add, update (throttled to 2 Hz per anchor) and remove.
- **The live workflow in ARKit mode** gets its frames from `ARFrame.capturedImage` and its LiDAR from `sceneDepth`. It uses the same config and stages; ARKit pose is recorded but **not used** by the workflow (the Lab default uses `ego.poseSource = "legacy"`).

## 6. App layout (Swift)

- All new app code is in `Apple/Models/Workflows/` (a synced group of the app target, so files are picked up without pbxproj edits):
  - `Live/Config/`: the frozen config decoder and the sha256;
  - `Live/Inference/`: seg, depth, motion, preprocessing;
  - `Live/Engine/<package>/`: one folder per Python engine package (`surface`, `tracking`, `depthscale`, `worldmap`, `speech`, `sounds`, …), mirroring `RnD/src/engine/`;
  - `Live/Pipeline/`: `RunState`, `FrameState`, the stage list, the free-running scheduler;
  - `Live/Audio/`: speech + tone generator;
  - `Live/Sidecars/`: timings + live writers;
  - `ARKit/`: the ARKit capture backend.
- **Resources:** the models and the frozen config are bundled from `Apple/Models/Workflows/Live/Resources/`.
- **Tests** are in `Apple/HackEyeTests/Parity/`, with fixtures from `common/fixtures/parity/` copied into the test bundle by a build phase or a synced folder, and a test-plan environment variable `HACKEYE_PARITY_FULL=/path` for the full replay.
- **Swift only:** no OpenCV or other C/C++ libraries; Apple frameworks (Core ML, Accelerate, vImage, AVFoundation, ARKit) only.
- **Naming:** Swift types mirror the Python names (`RunState`, `FrameState`, `Item`, `SpeechPolicy`, …), and every ported function carries a `// py: <module>:<function>` comment, so reviews can diff the two side by side.
