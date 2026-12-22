# models/

Model weights for the R&D rig. **Gitignored** except this file, `export.py`,
and `manifest.json` — weights are large and belong in the training repos, not
this one.

## Expected layout

```
models/
  detector.pt        bus detector (yolo26s), from YOLO-HackEye  (legacy CLI only)
  segmentation.pt     Mapillary Vistas v2.0 124-class semantic seg (yolo26s-sem), from HackEye-Models  (legacy CLI only)
```

The Lab does not read this folder for segmentation: it uses the releases in **HackEye-Models** `models/`
(mounted at `/hackeye-models`), today `Yolo26m-sem-HackEye26.1-48-1280.pt`.

Since v26.4.10 this folder no longer holds any v26.4 weights. The v26.4 learned models (perception student, walking-speed
model, bird's-eye refiner, tracking head, decision head) are released from **HackEye-Models** `models/` under the names
`Student-HackEye26.4.2-48-736.pt` (+ `-int8.mlpackage`, the Core ML package the phone runs, tracked there), `Steps-HackEye26.4.4.json`,
`BirdsEye-HackEye26.4.5-736.pt`, `Tracks-HackEye26.4.6.pt`, `Decision-HackEye26.4.8.pt` (+ `-distilled.pt`, `-replay.npz`,
`-report.json`). The Lab mounts that folder read-only at `/hackeye-models`; their training code, data and documentation live in
HackEye-Models `learned/` (see its `learned/README.md`). Results: `RnD/docs/DECISIONS.md` v26.4.2 / .4 / .5 / .6 / .8.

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
