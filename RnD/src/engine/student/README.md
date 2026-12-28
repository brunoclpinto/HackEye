# engine/student -- the perception student (v26.4.2, milestone v26.4 stage 1)

One network on the production input (1280x736 landscape / 736x1280 portrait, raw frame) with two heads: the app's
48-class segmentation and a metric ray-range depth head. It is meant to replace "M-1280 seg + DA2-small" on the phone; the
depth teacher is the v26.4 reference, not DA2. Plan: `docs/plans/v26.4.2.md`. May import numpy, scipy, cv2, torch, ultralytics, PIL,
`engine.core` and `engine.reference` (`BOUNDARIES.toml [models.student]`). The Lab runs it through `engine.infer.student` (v26.4.3).

**Fields written:** none.

TODO (v26.5.2): `labels.py` (`range_to_z`, `source_plane`, the rectified-view maps) keep the hfov-only pinhole lens when no `lens` is given; the Lab converts a calibrated run's ranges with `Lens.range_to_z` instead (`lab.collisions.range_to_z`).

## API

| module | names | purpose |
|---|---|---|
| `model.py` | `Student`, `DepthHead`, `load_base`, `load_student`, `save_weights`, `make_tiny_base` | `Student(base)` wraps an Ultralytics `SemanticSegmentationModel` (backbone + neck + `SemanticSegment`): it runs the layers itself, keeps P2 (layer 2, stride 4), P3 (layer 16, stride 8), P4 (layer 13, stride 16); the seg path is the unchanged Ultralytics head (logits `(B, 48, H/8, W/8)`, eval == `base(x)` exactly), the `DepthHead` (FPN over P4 -> P3 -> P2, `softplus` + 0.05, initialised to 8 m) gives metres `(B, 1, H/4, W/4)`. `param_groups(lr_backbone, lr_seg, lr_depth)`, `freeze_base`, `teacher()` (frozen copy). Checkpoints are `{"state", "depthWidth"}` on top of the teacher checkpoint's architecture |
| `losses.py` | `depth_loss`, `silog_l1_terms`, `seg_distill_loss`, `seg_gt_loss` | depth: scale-invariant log loss (`lam` 0.5) + L1 on the log range, valid pixels, optional per-pixel weight; seg: KL(teacher\|\|student) at T=1 + CE on the teacher argmax, CE on curated masks (ignore 255, logits bilinearly upsampled) |
| `labels.py` | `letterbox_geometry`, `source_to_rect`, `source_plane`, `build_range_map`, `apply_range_map`, `View`, `landscape_view`, `portrait_view`, `portrait_x0s`, `render_view`, `sample_grid`, `range_to_cm` / `cm_to_range`, `range_to_z` (ray range -> planar z through the pinhole lens, used when the collision pass loads a student `depth.npz`), `band_index`, `band_weights`, `merge_lut` | pure geometry and label maths: the reference's rectified range grid mapped onto the landscape input through the pinhole lens (nearest pixel, invalid outside the rectified crop / source / content, beyond 25 m, no value); portrait windows as an isotropic affine view of the landscape input (a view pixel keeps the ray of the landscape pixel it shows); inverse-frequency range-band weights (mean 1 over valid pixels, capped 10x, empty band 0); the 124 -> 48 class merge |
| `data.py` | `StudentDataset`, `OrientedBatchSampler`, `read_index`, `views_of` | the on-disk cache and its torch `Dataset` (`ds[(i, view)]`, view = `landscape` / `portrait-left` / `-center` / `-right`); batches share one orientation |

## Dataset cache (HackEye-Models `learned/student/build_dataset.py`, `/student/<name>/`)
`meta.json`, `index.jsonl`, `images/<id>.jpg` (letterboxed 1280x736 input), `labels/<id>.npz` (`rng` uint16 cm on the landscape label grid, 0 = invalid, one
cell per 2 input pixels = 640x368; `teacher` uint8 class map), `gt/<id>.png` (curated mask merged to 48 classes, 255 ignore).
Cells on person / rider / vehicle / animal / ego-vehicle / sky (the teacher's class map) are invalid in the range label. Splits by
recording: test = Chest-center-0004, Head-center-0001, Chest-center-0002. `bandWeights` come from the train items only.

## Tools (HackEye-Models `learned/student/`, run through `learned/student/run.sh`, a one-off `docker run --gpus all` of `hackeye-rnd`)
- `build_dataset.py`: reference library + recordings -> cache (teacher M-1280 run here), plus the curated HackEye26.1-124 frames.
- `train.py`: bf16 AMP, cosine LR with warm-up, resumable; LR backbone / seg head 1e-5, depth head 1e-3; first epoch backbone + seg head frozen.
  Landscape batches (70 %) and portrait-window batches (30 %). Teacher distillation online (frozen M-1280 forward on the same input).
- `evaluate.py`: seg mIoU vs the teacher on the curated val masks; depth abs-rel per band (mean, median, p90) vs DA2-small (raw and
  median-aligned); `--view portrait-center` (or `-left` / `-right`) scores depth on a portrait window; params / GFLOPs / ms.
  Raw DA2 is not the production baseline (the Lab scales it with the collision pass's ground-plane `depthScale`): gate 2 compares
  with the Lab DA2 score stored in each test reference (`metrics.depth`), see DECISIONS v26.4.2.
- `export_coreml.py`: **one** Core ML package for both orientations (enumerated input shape 1280x736 default / 736x1280) with **INT8** weights (linear symmetric, per channel; fp16 activations; mlprogram, iOS 16), as the user chose on 2026-11-29; `--precision fp16` as a fallback. ONNX (fp32, per shape) for parity checks. `--int8-sim-out` writes a checkpoint with the same INT8 weight round trip, so `evaluate.py` scores what the phone runs.

## Release
`Student-HackEye26.4.2-48-736` (run `s1`, 2026-11-29; released as v26.4.2): `Student-HackEye26.4.2-48-736-int8.mlpackage` (tracked in the HackEye-Models repo, `models/`, 13 MB) and
`Student-HackEye26.4.2-48-736.pt` (same folder, local, mounted at `/hackeye-models`). HackEye's own `models/` no longer holds them. Results and known issues: `docs/DECISIONS.md` v26.4.2.

## Core ML export, what works where
`coremltools` is not in the `hackeye-rnd` image and must not be added to it. On Linux, inside the one-off container only:

    STUDENT_PIP="coremltools onnx numpy==2.2.5" learned/student/run.sh export_coreml.py --weights /student/runs/<run>/weights.pt \
        --out /student/export --format both

(the `numpy==2.2.5` pin matters: coremltools 9 fails to convert the attention block with the numpy that pip would otherwise pull in).
It writes `Student-HackEye26.4.2-48-736-int8.mlpackage` (input `image`, RGB, scale 1/255, shape 1280x736 or 736x1280; outputs `seg`
logits at 1/8 and `depth` metres at 1/4) plus the ONNX. Conversion works on Linux but a `.mlpackage` can only be **run** on a Mac. On the Mac:
1. copy the `.mlpackage` (or the `.onnx` and run `pip install coremltools onnx` + `coremltools.converters.convert("x.onnx", ...)` if the Linux conversion is unavailable);
2. open it in Xcode (Performance tab, "Generate performance report" on the A14 iPhone) or load it with `MLModel` and time `prediction`;
3. app side: bilinear-upsample `seg` 8x then argmax, `depth` 4x to the input.
The ONNX of the smoke checkpoint matches the PyTorch output to 2e-5 (seg) / 4e-6 (depth) in onnxruntime.

## Tests
`tests/engine/student/` (labels geometry against `engine.reference.rectify`, losses, model on a tiny random `yolo26n-sem`, CPU build_dataset
on a fixture library + 2 train steps incl. resume, frozen epoch and portrait batches). The GPU smoke is not a test.
