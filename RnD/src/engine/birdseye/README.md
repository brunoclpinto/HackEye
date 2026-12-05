# engine/birdseye -- inputs and labels of the bird's-eye refiner (v26.4.5)

Pure numpy (`inputs.py`; `net.py`, the refiner network, also needs torch). The shared input code of the refiner (HackEye-Models `learned/birdseye/` trains it, `lab/stages/birdseye.py` runs it, the phone will
too): the same channels everywhere. Imports `engine.core`, `engine.worldmap`, `engine.reference`. Plan: `docs/plans/v26.4.5.md`.

**Fields written:** none.

| name | purpose |
|---|---|
| `kind_lut(class_names, wm_cfg)` | class id -> kind, 256 entries: 0 unknown / 1 surface / 2 object / 3 mover, 255 (no data) = 0. Moved here from `lab.stages.reference._kind_lut` (which calls it) |
| `frame_channels(classes, conf, surface, object, lut)` | 6 channels of one world-map frame: kind one-hot (unknown incl. movers / surface / object), conf / 255, surface layer present, object layer present |
| `warp_to(channels, pose_from, pose_to, fwd, right)` | an earlier snapshot resampled (nearest cell) into the ego frame of `pose_to`; cells outside the snapshot are unknown |
| `stack_frames(wm, i, history_s=(1, 2), lut=...)` | 18 channels: frame i + the frames nearest t - 1 s / t - 2 s (warped into i; unknown when none within 0.5 s). Causal |
| `stack_inputs(...)` | the 20-channel model input: `stack_frames` + `coord_channels` (forward m / 20, right m / 10) |
| `quantize` / `dequantize` | stored channels <-> uint8 (value x 255): the dataset stores the 18 channels, the coordinates are recomputed (`add_coords`) |
| `label_kinds(hindsight, xy, heading, fwd, right)` | labels of a keyframe: the hindsight map in the REFERENCE pose's ego frame, 255 unknown / 1 surface / 2 object (movers unknown) |

Channel layout (20): `0-5` frame i, `6-11` t - 1 s, `12-17` t - 2 s, `18` forward, `19` right; each frame: 0 unknown, 1 surface,
2 object, 3 conf, 4 surface layer present, 5 object layer present. Left-right flip = flip the width axis and negate channel 19.

Dataset: `learned/birdseye/build_dataset.py` (`learned/birdseye/dataset.sh`) of HackEye-Models writes `~/media/hackeye-models/learned/birdseye/ds-v1/<rec>.npz`
(`x` uint8 `(N, 18, 200, 200)`, `y` uint8 `(N, 200, 200)`, `t`, `wmT`, `meta`) and `manifest.json` (split by recording).

## Model, training and the Lab layer (S2, W2)

`net.py` (v26.4.10: moved here from the old tools folder, the Lab runs it): `BirdsEyeNet`, a 4-level U-Net (24-48-96-192, 1.02 M parameters, 6.6 GFLOPs per map) on the 20 input channels (the 18 stored
channels / 255 plus the two coordinate channels, recomputed). Heads: `kind` (2 logits, surface vs object, weighted CE on the cells the reference knows,
per-band 1/sqrt(frequency) class weights) and `known` (1 logit, BCE on all cells). Per-band rule: unknown when `p(known) < tau_known`, else object when
`p(object) >= tau_obj`, else surface; the thresholds are chosen on val (`train.py`, `--thresholds-only` to redo it): every val recording keeps the online
map's surface agreement (within 0.01) and reference-known object IoU, and the object IoU is maximised. `train.py` / `evaluate.py` run through
`learned/birdseye/run.sh` of HackEye-Models (GPU, `~/media/hackeye-models/learned/birdseye` at `/birdseye`). Release weights: `BirdsEye-HackEye26.4.5-736.pt` in HackEye-Models `models/` (local, not committed).
The Lab layer is `lab/stages/birdseye.py` (CONTRACTS 5.1, routes in 8).
