# models/

Model weights for the R&D rig. **Gitignored** except this file, `export.py`,
and `manifest.json` — weights are large and belong in the training repos, not
this one.

## Expected layout

```
models/
  detector.pt        bus detector (yolo26s), from YOLO-HackEye
  segmentation.pt     Mapillary Vistas v2.0 124-class semantic seg (yolo26s-sem), from HackEye-Models
  Student-HackEye26.4-48-736.pt               v26.4.2 perception student (seg + metric depth), from RnD/tools/student
  Student-HackEye26.4-48-736-int8.mlpackage   its Core ML export for the phone (TRACKED in git, 13 MB; added with
                                              `git add -f`, the folder is ignored)
```

The student's Core ML package is the one exception to "weights are not in this repo": the user decided on 2026-11-29 ("go
with INT8, one package for both orientations") that the gated INT8 package is small enough to commit. Only gated releases
are committed; its `.pt` (58 MB) stays local. Results: `RnD/docs/DECISIONS.md` v26.4.2.

See `manifest.json` for source repos and expected shapes.

## Getting weights here

Pull the fine-tuned checkpoints from the training repos directly — **do not**
try to convert the CoreML packages in `Apple/Models/YOLO/*.mlpackage` back
into a PyTorch format; that's the wrong direction and likely lossy (those are
already INT8-quantized CoreML exports).

## Verifying a checkpoint before trusting it

```
docker compose -f RnD/compose.yaml run --rm rnd python /models/export.py --checkpoint /models/segmentation.pt
```

For the segmentation checkpoint specifically, confirm the printed task and
class count look like a 124-class Mapillary Vistas v2.0 semantic head —
Ultralytics' "segment" task is *instance* segmentation and will not match.
If the checkpoint doesn't line up, `RnD/src/segmentation.py:parse_grid` will
raise a clear error at runtime rather than silently misinterpreting the
output.
