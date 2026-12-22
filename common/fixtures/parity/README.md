# Device parity golden corpus (Lab v26.5.22)

What the Lab's default workflow (`hkm` depth, 736p, 6 fps) computes for short windows of `Chest-left-iphone-0014`, stored so that the iOS app can be checked against it stage by stage. Contract: `common/docs/device-parity.md` section 2 and 3. Writer and checker: `RnD/tools/parity_golden.py` (see `RnD/lab/CONTRACTS.md` section 5.2). The frozen config the cases were run with is `common/config/device/hkm-v26.5.22.json` (`deviceConfigSha256` in every manifest).

## Cases

`<window>__<mode>`, window `tSSSS-EEEE` = video seconds. Source: default `hkm` Lab run `657a75ff3253` (0-907 s), windows chosen by the tool as the densest (speech + beeps events of the Lab's `c1`) non-overlapping 12 s windows inside 0-450 s:

| window | speech + beeps in the Lab run |
|---|---|
| t0003-0015 | 8 |
| t0068-0080 | 6 |
| t0269-0281 | 7 |

Modes: `lidar` (LiDAR provider on) and `nolidar` (`depth.lidar.mode = "off"`, the no-LiDAR curve). Each window is a cold start (the pass starts at the window's first frame).

## Layout of a case

```
manifest.json      case, recording, sourceRun, labVersion, mode, window, frames, deviceConfigSha256, collisionConfigSha256,
                   inputs {units, anchor, classNames, srcW/srcH, headerHfovDeg, side, settings (resolve_settings arguments), sounds},
                   inputsFrom (nolidar only), stageStride, canonical {listMax, sameMinChars}, stages [{name, reads, writes}], skipped, files
inputs/times.npy        float64 [n]            analysed frame times (video clock, s)
inputs/grids.npy        uint8   [n,135,240]    seg class grid
inputs/depth.npy        float16 [n,68,120]     metric depth (m)
inputs/motion.npy       float32 [m,4]          columns dx, dy, resid, foe (resid / foe NaN where no verdict)
inputs/motion.json      {columns, t}           t = video time of each source frame (float64 list)
inputs/sensors.json     the sensors dict of the pass (arrays as lists), cut to [t0-10 s, t1+2 s]
inputs/lidar/index.json, grids.npy   (lidar mode) provider data, see below
inputs/lidar/depth.npy, K.json       raw LiDAR frames (first 4 used records) for checking the resampling; conf.npy when present
frames/seg/<i>.png      letterboxed 1280x736 model input (first window, lidar case only)
frames/seg/expected.npz classIds uint8 [n,736,1280] (raw model argmax), grid uint8 [n,135,240], times
frames/depth/<i>.png    640x352 model input
frames/depth/expected.npz  cond f32 [n,4], camera f64 [n,4] (fx, fy, heightM, pitchDeg; NaN = none), net f32 [n,88,160], metres f32 [n,88,160], stored f16 [n,68,120], times
stages/<stage>.jsonl    one line per dumped frame: {"i", "t", "writes": {attr: value}}
events.json, hazards.json   the run's output, canonical
```

`.npy` files are plain NPY v1 (little-endian, C order, no pickles). The `nolidar` case has no `inputs/`: its manifest says `inputsFrom` = the `lidar` case of the same window (the inputs are identical; only the config differs).

**LiDAR provider.** `index.json` lists every LiDAR record with video time inside the window +-1 s (`record` = global id, `videoT`), `row` = its row in `grids.npy` (-1 = not used by any analysed frame) and `maxGapS` 0.07. The provider answers `t` with the record nearest to `t` in `videoT` (stable sort) when within `maxGapS`, else none; the answer is `grids.npy[row]` (float32 on the 68x120 depth grid, NaN = no measurement; `lab.stages.lidar.to_grid`: area resample, a cell needs >= 50 % measured pixels). Asking for a record without a row is an error (corpus incomplete).

## Canonical values (stage dumps, events, hazards)

Dataclasses become dicts of their fields; dict keys become strings; lists / tuples become lists; sets become sorted lists; a `slice` becomes `{"slice": [start, stop, step]}`; floats keep full float64 precision (float32 values are widened); NaN / infinities are the strings `"NaN"`, `"Infinity"`, `"-Infinity"` (Swift: `nonConformingFloatDecodingStrategy.convertFromString`); a numpy array with fewer than 64 elements is a nested list, a bigger one the digest `{"shape", "dtype", "mean", "min", "max", "sha256"}` (sha256 of the C-order bytes; mean / min / max over finite values). A value of at least 256 characters that equals one dumped earlier in the same frame is `{"$same": "<stage>.<attr>"}` (the first dump holds it).

`stages/<stage>.jsonl` holds the stage's declared `writes` (`engine.pipeline.stages.Stage.writes`) after the stage ran; an attribute that lives on the frame state (`FrameState`) is read from it, the others from the run state. Stages with no `writes` have no file.

**Skipped attributes** (listed with the reason in every manifest under `skipped`): `detection.geo` (engine object `Geometry`: lens + camera, rebuilt from the config), `egostate_pathchange.dscale` and `egostate_pathchange.gait_check` (engine objects `DepthScale`, lidar cases only: the gait scale is observable through `depthscale` / `egostate` values), `worldtracks._t_wt` (a `perf_counter` timer).

## Deviations from the contract (and why)

1. **Windows are 12 s, not 40 s**, and **stage dumps cover every 4th analysed frame** (`stageStride` 4; `hazards.json` / `events.json` hold every frame): with 40 s windows, full dumps, both modes and model frames the corpus is 150+ MB; the contract caps it at ~60 MB. The pass itself runs every frame, so every dumped line carries the state accumulated over all earlier frames. The full 0-450 s replay (events + hazards, all frames) is outside git.
2. **Arrays of 64 or more elements are digests** (contract: 4096). Item shape masks and per-frame series made the stage files 5x bigger.
3. **`$same` references** (not in the contract): lossless de-duplication of the item / track lists that several stages write.
4. **`inputs/lidar/`** holds the provider's answers (`grids.npy`) instead of the raw frames of the whole window (a raw 256x192 frame is 3x the size of its grid), plus the raw frames of the first 4 used records to check the resampling.
5. **`frames/` only in the first window's `lidar` case and only 4 frames** (contract: 12 of each window): a 1280x736 PNG is 1.5 MB.
6. **`nolidar` cases share the `lidar` case's inputs** (`inputsFrom`).

## Regenerate and check

From `RnD/` (GPU used only for `frames/`):

```
docker compose run --rm -v ~/media/hackeye/parity:/parity --entrypoint python rnd tools/parity_golden.py capture --full-out /parity --check-lab
docker compose run --rm --entrypoint python rnd tools/parity_golden.py verify                 # this corpus
docker compose run --rm -v ~/media/hackeye/parity:/parity --entrypoint python rnd tools/parity_golden.py verify --dir /parity   # full replay
```

`verify` re-runs every case in a fresh spawned CPU worker and requires `events.json`, `hazards.json` and every stage file to match byte for byte, and the code to still build the same device config. `capture --check-lab` replays the whole Lab run from stored inputs and requires its events and hazards to equal the Lab's own `collisions/c1`.

Full replay (0-450 s, both modes: inputs, `events.json`, `hazards.json`, no stage dumps): `~/media/hackeye/parity/full0000-0450__lidar` and `__nolidar`, same layout.
