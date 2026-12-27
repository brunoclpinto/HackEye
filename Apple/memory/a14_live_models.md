# A14 timing of the HKA26.2 live models (X1, 2026-12-22)

iPhone 12 Pro Max (iPhone13,4, A14), iOS 27.2.1, Xcode SDK iOS 27.3. Test: `HackEyeBenchmarks/LiveModelBenchmarks.swift`
(`testLiveModelTimings`, `testLiveSegAgreement`). 10 warm-ups + 50 timed predictions, noise input, `cond` = zeros,
thermal nominal at start and end of every row. Raw JSON on the device: `Documents/HackEyeBenchmarks/timings_live_models.json`,
`live_pairs.json`, `live_seg_agreement.json`.

## Seg gate: PASSED
Seg int8 1280x736 median **26.6 ms** under `.cpuAndNeuralEngine` (limit 60 ms). Ships: the int8 packages in `Live/Resources`.

## Per model (bundled int8, compiled by Xcode, so no on-device compile time)

| model | input | units | load ms | first ms | median ms | p90 ms | plan |
|---|---|---|---|---|---|---|---|
| Seg 1280x736 int8 | 1280x736 | cpuAndNeuralEngine | 1358 | 51.2 | 26.56 | 27.22 | ANE 100 % (185 ops) |
| Seg 736x1280 int8 | 736x1280 | cpuAndNeuralEngine | 1266 | 56.4 | 27.81 | 28.23 | ANE 100 % (185 ops) |
| Depth HKM26.1.6 int8 | 640x352 | cpuAndNeuralEngine | 391 | 19.7 | 5.46 | 5.61 | ANE 118 ops / CPU 4 |
| Seg 1280x736 int8 | 1280x736 | all | 1370 | 39.0 | 26.48 | 27.09 | ANE 100 % (185 ops) |
| Seg 736x1280 int8 | 736x1280 | all | 1342 | 43.0 | 28.08 | 28.46 | ANE 100 % (185 ops) |
| Depth HKM26.1.6 int8 | 640x352 | all | 429 | 70.7 | 7.61 | 11.18 | ANE 118 ops / GPU 4 |

- Load time includes the ANE compile of the bundled `.mlmodelc` (about 1.3 s per seg orientation, 0.4 s depth): load both seg
  orientations at startup, not on rotation.
- Depth ops off the ANE (both settings): `add`, `reshape`, `conv`, `cast`, the `cond` path (same 4 as HKM26.1.5, see
  `a14_depth_candidates.md`). Under `.all` they go to the GPU and cost about 2 ms more with a worse p90, so **use
  `.cpuAndNeuralEngine` for depth**. Core ML gives no cost estimate for the depth model (enumerated shapes).

## Seg + depth back to back (the per-frame model cost)

| pair | units | total median / p90 ms | seg in pair | depth in pair |
|---|---|---|---|---|
| seg 1280x736 + depth 640x352 | cpuAndNeuralEngine | 32.43 / 33.16 | 26.54 | 5.87 |
| seg 736x1280 + depth 352x640 | cpuAndNeuralEngine | 34.07 / 34.83 | 28.15 | 5.91 |
| seg 1280x736 + depth 640x352 | all | 33.50 / 34.21 | 26.85 | 6.68 |
| seg 736x1280 + depth 352x640 | all | 35.10 / 35.69 | 28.41 | 6.66 |

The model ceiling is about 30 analysed fps before preprocessing and the rule stages; the Lab analyses at 6 fps.

## HKM portrait
The depth package accepts **352x640** (enumerated shapes `640x352`, `352x640`). No separate portrait package is needed.

## Seg numeric check
Input: the Lab's 4 letterboxed 1280x736 frames and raw PyTorch argmax (`common/fixtures/parity/t0003-0015__lidar/frames/seg`,
`expected.npz` `classIds`), logits upsampled 8x bilinear (`align_corners=False`), argmax, compared on the pixels inside
the letterbox bars (source 3840x2160, rows 8-727).
- Seg int8 1280x736: **99.917 %** agreement (frames 99.911 / 99.925 / 99.899 / 99.933), identical under both units.
  Contract bar (device-parity.md §3): 99.5 %.

## Not done yet (needs `~/HackEyeExtras/` on the Mac, missing on 2026-12-22)
- fp16 seg packages (`seg-fp16/`): copy into the app's `Documents/LiveModels/`, then rerun `testLiveModelTimings` (they
  are compiled on the device and timed; compile time is reported) and `testLiveSegAgreement` (the 1280x736 one is checked).
- `ref-seg/*.npz` check: not written; the plan's check was run on the parity frames above instead. Add it once the npz
  layout is visible.

## S1 front end on the device (X2, 2026-12-23)
`testLiveFrontEndOnDevice`: the app's `SegModel` / `HkmDepthModel` (Live/Inference) on the Lab's frames.
- Seg grid 240x135 against the Lab's grid: 99.904 / 99.935 / 99.836 / 99.920 % identical cells (contract >= 99.5 %).
- Depth metres against the Lab's (PyTorch) metres, same cond: median relative error 0.64-0.76 %, p95 2.2-3.2 %
  (contract: median <= 2 %, p95 <= 5 %).

## How to rerun
`devicectl copy to` replaces the destination folder: stage `seg/` and `depth/` together and copy once.
```
ST=$(mktemp -d)/LiveCheck; mkdir -p $ST/seg $ST/depth; P=common/fixtures/parity/t0003-0015__lidar/frames
cp $P/seg/*.png $ST/seg/; unzip -q $P/seg/expected.npz -d $ST/seg; echo '{"srcW": 3840, "srcH": 2160}' > $ST/seg/meta.json
cp $P/depth/*.png $ST/depth/; unzip -q $P/depth/expected.npz -d $ST/depth
xcrun devicectl device copy to --device <udid> --domain-type appDataContainer --domain-identifier pt.brulai.HackEye \
  --source $ST --destination Documents/LiveCheck
# fp16: --source ~/HackEyeExtras/seg-fp16 --destination Documents/LiveModels
```
Then run `LiveModelBenchmarks` on the device (phone unlocked).
