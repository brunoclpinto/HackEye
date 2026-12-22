# engine/infer -- GPU model wrappers

Inference wrappers moved out of the flat `segmentation.py`, `letterbox.py`, `models.py`, `depth.py`, `egoflow.py` and the
letterbox part of `geometry.py` (v26.3.0 p5-01). May import numpy, scipy, cv2, torch, ultralytics and the depth-model
packages (`BOUNDARIES.toml [models.infer]`) plus `engine.core`. The flat modules are pure facades.

**Fields written:** none.

## API

| module | names | legacy |
|---|---|---|
| `segmentation/letterbox.py` | `LetterboxMeta`, `letterbox_params` (pure math), `letterbox_with_meta` (cv2 resize) | `geometry.LetterboxMeta` / `geometry.letterbox_params`, `letterbox.letterbox_with_meta` |
| `segmentation/mapping.py` | `CLASSES`, `SAFETY_LEVELS`, `NUM_CLASSES`, `SKY_CLASS_ID`, `find_mapping`, `select_mapping`, `_load_mapping`, `_CONFIG_DIR`, `_CONFIG_PATH` | `segmentation.*` |
| `segmentation/grid.py` | `SegmentationGrid`, `_mask_padding_and_finish`, `parse_grid` (dead, kept verbatim), `grid_from_semantic_mask`, `extract_objects`, `_convex_hull`, `_4_CONNECTIVITY` | `segmentation.*` |
| `segmentation/model.py` | `SegmentationModel`, `load_detector`, `to_ultralytics` (torch / ultralytics at module level) | `models.*` |
| `depth/model.py` | `DepthModel`, `VARIANTS`, `VARIANT_DIRS`, `HKM_VARIANTS`, `PROCESS_RES`, `DEFAULT_MODEL_ROOT` (torch at module level, variant packages lazy) | `depth.*` |
| `depth/hkm.py` | `HkmDepth`, `canonical_scale`, `prepare_input`, `input_size`, `hfov_focal`, `load_student_module` (v26.5.19: the HKM26.1 phone depth student; imports `learned/depth/student.py` from the HackEye-Models mount by file path; torch + cv2 at module level) | v26.5.19, none |
| `student.py` | `StudentRunner`, `is_student_checkpoint` (torch at module level; imports `engine.student`) | v26.4.3, none |
| `egoflow/flow.py` | `residual_flow`, `residual_and_foe` (v26.5.3: one flow, the residual and the focus of expansion, `engine.core.foe`), `ResidualFlowTrack` (`.foe` = the last push's FOE, a fraction of the width), `LAG_FRAMES`, `GRAD_MIN`, `MIN_TEXTURED` | `egoflow.*` |

`segmentation/__init__.py` re-exports letterbox, mapping and grid names; `model` and `depth.model` are not re-exported
(they import torch): import them by module path.

## The student runner (v26.4.3)
`StudentRunner(weights, base_path, device)` wraps `engine.student.model.Student` behind the `SegmentationModel` interface:
`predict_class_grid(letterboxed_rgb, dst_w, dst_h)` (uint8 RGB -> /255, NCHW, bf16 autocast on CUDA; seg logits upsampled bilinearly,
argmax; class names and the 48-class safety mapping come from the base checkpoint) and `predict_range(letterboxed_rgb)` (ray range
in metres, `(H/4, W/4)`). The last forward is kept per input array object, so seg and depth on the same letterboxed frame cost one pass.
`lab.stages.models._ModelCache` builds it for a `Student-*.pt` checkpoint (`HACKEYE_STUDENT_BASE`) and for the `student` /
`student-plane` depth variants (`HACKEYE_STUDENT_WEIGHTS`), reusing the seg network when both are the student.

## HKM phone depth (v26.5.19)
`DepthModel(device, "hkm")` (the Lab default since v26.5.21; `hkm-depth` / `hkm-depth-plane` and DA2 are gone) wraps `depth.hkm.HkmDepth` (weights `HACKEYE_HKM_DEPTH_WEIGHTS`, default
`/hackeye-models/Depth-HKM26.1.6-fastvit-640x352.pt`; code from `HACKEYE_MODELS_REPO`, default `/hackeye-models-repo`).
`predict(rgb, *, fx=None, fy=None, height_m=None, pitch_deg=None)`: the keyword arguments are new and optional; only hkm
reads it (fx / fy required there, in pixels of `rgb`), every other variant ignores them. Input: INTER_AREA resize to
640x352 (352x640 for a portrait frame), RGB 0..1; output: planar-z metres `exp(net) * f / 300` at `(h/4, w/4)` of the input
(88x160 landscape), `f` = mean of fx, fy scaled to the input. `height_m` = camera height above the floor, `pitch_deg` = pitch
below the horizon (down = +): both missing = the zero cond vector, a missing pitch = 0 deg.

## Invariants

- `NUM_CLASSES` / `SKY_CLASS_ID` are module globals of `mapping.py`, rebound by `select_mapping`. `grid.py` reads them as
  `mapping.<NAME>` at call time; the facade `segmentation.py` forwards them with a module `__getattr__` (never a copy).
  `CLASSES` / `SAFETY_LEVELS` are updated in place (`overlay.py` binds them at import time).
- `DepthModel` stays constructible with `__new__` (tests set attributes by hand).
- `models.py` / `depth.py` still import torch / ultralytics where they did before (module level); depth variant packages
  stay lazy inside the loaders. Tests replace `sys.modules["models"]` / `["depth"]`; the Lab imports those names lazily.
- Weights live under `~/models`, mounted at `/base-models`.
