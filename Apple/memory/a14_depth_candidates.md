# A14 benchmark: HKM26.1 D4 depth candidates (untrained, latency / placement / parity only)

Run 2026-12-21 on BruProMax: iPhone 12 Pro Max (iPhone13,4, A14), iOS 27.2.1, wired. Branch `HKA26.1-d4-timing`.
Target `HackEyeBenchmarks` (XCTest hosted by HackEye.app, benchmark-only, not wired into the pipeline), tests
`testDepthCandidateTimings` (x2) and `testDepthCandidateTimingsCPUAndANE`, run with `xcodebuild test-without-building`.
Packages: the 25 `DepthCand-HKM26.1.4-*.mlpackage` from `Apple/HackEyeBenchmarks/DepthCandidates/` (git-ignored, excluded
from the target), copied to the app's `Documents/DepthCandidates/` and compiled on the device. Random / ImageNet / DA3
start weights: do not read anything into depth quality.

Budget for the depth model alone: median <= 25 ms and p90 <= 30 ms, `computeUnits = .all`, 10 warm-up + 50 timed
predictions, BGRA noise input from `ImageLetterboxer`, `cond` = zeros [1,4].

Thermal state: nominal at the start of every package in run 1, except da3s-252x448-int8all (fair -> fair, the last package).
Run 2 and the CPU+ANE pass waited 48-56 s for nominal before 5 packages (logged `BENCH|thermalwait`); fastvit-512x288-int8
ended run 2 at fair, da3s-518x294-fp16 ended at fair.

## Timings (run 1, `.all`)
The DA2-S and app seg reference rows were run in the same session, just before the candidates.

| Candidate | Precision | Shape (WxH) | Params M | GMACs | Compute units / planned split | Median ms | p90 ms | min / max | Load ms | First pred ms | Compile ms | Peak / delta MB | Thermal | Budget | vs DA2-S |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| zip10 | fp16 | 640x352 | 6.17 | 4.41 | all: ANE 0% (113 ops) / GPU 0% (5 ops) of 118 ops | 7.79 | 12.49 | 5.13 / 12.79 | 311 | 574.7 | 62 | 56 / +16 | nominal -> nominal | PASS | 0.26x |
| zip10 | fp16 | 352x640 | 6.17 | 4.41 | all: ANE 0% (113 ops) / GPU 0% (5 ops) of 118 ops | 7.59 | 9.29 | 5.39 / 11.02 | 311 | 1563.4 | 62 | 56 / +16 | nominal -> nominal | PASS | 0.26x |
| zip10 | int8 | 640x352 | 6.17 | 4.41 | all: ANE 0% (113 ops) / GPU 0% (5 ops) of 118 ops | 7.56 | 12.49 | 5.32 / 14.57 | 358 | 33.3 | 94 | 67 / +7 | nominal -> nominal | PASS | 0.26x |
| zip10 | int8 | 352x640 | 6.17 | 4.41 | all: ANE 0% (113 ops) / GPU 0% (5 ops) of 118 ops | 7.31 | 11.08 | 5.37 / 11.89 | 358 | 1611.7 | 94 | 67 / +7 | nominal -> nominal | PASS | 0.25x |
| zip10 | fp16 | 512x288 | 6.17 | 2.88 | all: ANE 0% (113 ops) / GPU 0% (5 ops) of 118 ops | 4.65 | 7.11 | 3.25 / 8.50 | 318 | 28.4 | 86 | 56 / +5 | nominal -> nominal | PASS | 0.16x |
| zip10 | fp16 | 288x512 | 6.17 | 2.88 | all: ANE 0% (113 ops) / GPU 0% (5 ops) of 118 ops | 4.58 | 6.95 | 3.40 / 8.09 | 318 | 1491.6 | 86 | 56 / +5 | nominal -> nominal | PASS | 0.15x |
| zip10 | int8 | 512x288 | 6.17 | 2.88 | all: ANE 0% (113 ops) / GPU 0% (5 ops) of 118 ops | 4.63 | 7.01 | 3.28 / 8.20 | 357 | 28.9 | 88 | 54 / +5 | nominal -> nominal | PASS | 0.16x |
| zip10 | int8 | 288x512 | 6.17 | 2.88 | all: ANE 0% (113 ops) / GPU 0% (5 ops) of 118 ops | 4.60 | 7.06 | 3.46 / 8.62 | 357 | 1518.9 | 88 | 54 / +5 | nominal -> nominal | PASS | 0.16x |
| zip15 | fp16 | 640x352 | 13.86 | 9.87 | all: ANE 0% (113 ops) / GPU 0% (5 ops) of 118 ops | 12.90 | 13.22 | 7.90 / 13.60 | 322 | 35.9 | 84 | 50 / +8 | nominal -> nominal | PASS | 0.44x |
| zip15 | fp16 | 352x640 | 13.86 | 9.87 | all: ANE 0% (113 ops) / GPU 0% (5 ops) of 118 ops | 13.09 | 13.35 | 8.68 / 13.44 | 322 | 2315.3 | 84 | 50 / +8 | nominal -> nominal | PASS | 0.44x |
| zip15 | int8 | 640x352 | 13.86 | 9.87 | all: ANE 0% (113 ops) / GPU 0% (5 ops) of 118 ops | 12.50 | 13.07 | 8.14 / 13.29 | 410 | 33.1 | 90 | 79 / +0 | nominal -> nominal | PASS | 0.42x |
| zip15 | int8 | 352x640 | 13.86 | 9.87 | all: ANE 0% (113 ops) / GPU 0% (5 ops) of 118 ops | 12.82 | 13.37 | 8.47 / 13.54 | 410 | 2514.5 | 90 | 79 / +0 | nominal -> nominal | PASS | 0.43x |
| zip15 | fp16 | 512x288 | 13.86 | 6.46 | all: ANE 0% (113 ops) / GPU 0% (5 ops) of 118 ops | 6.97 | 9.76 | 5.13 / 10.02 | 317 | 31.7 | 84 | 54 / +13 | nominal -> nominal | PASS | 0.24x |
| zip15 | fp16 | 288x512 | 13.86 | 6.46 | all: ANE 0% (113 ops) / GPU 0% (5 ops) of 118 ops | 6.87 | 9.90 | 5.30 / 10.26 | 317 | 2187.4 | 84 | 54 / +13 | nominal -> nominal | PASS | 0.23x |
| zip15 | int8 | 512x288 | 13.86 | 6.46 | all: ANE 0% (113 ops) / GPU 0% (5 ops) of 118 ops | 7.15 | 10.03 | 5.36 / 10.51 | 413 | 34.9 | 91 | 81 / +0 | nominal -> nominal | PASS | 0.24x |
| zip15 | int8 | 288x512 | 13.86 | 6.46 | all: ANE 0% (113 ops) / GPU 0% (5 ops) of 118 ops | 6.37 | 8.13 | 5.17 / 8.53 | 413 | 2267.3 | 91 | 81 / +0 | nominal -> nominal | PASS | 0.22x |
| zip20 | fp16 | 512x288 | 24.61 | 11.46 | all: ANE 0% (113 ops) / GPU 0% (5 ops) of 118 ops | 10.61 | 11.04 | 7.16 / 11.57 | 332 | 34.6 | 85 | 63 / +23 | nominal -> nominal | PASS | 0.36x |
| zip20 | fp16 | 288x512 | 24.61 | 11.46 | all: ANE 0% (113 ops) / GPU 0% (5 ops) of 118 ops | 10.77 | 11.01 | 7.05 / 11.36 | 332 | 3499.5 | 85 | 63 / +23 | nominal -> nominal | PASS | 0.36x |
| zip20 | int8 | 512x288 | 24.61 | 11.46 | all: ANE 0% (113 ops) / GPU 0% (5 ops) of 118 ops | 9.87 | 10.95 | 7.06 / 11.49 | 490 | 38.1 | 91 | 139 / +0 | nominal -> nominal | PASS | 0.33x |
| zip20 | int8 | 288x512 | 24.61 | 11.46 | all: ANE 0% (113 ops) / GPU 0% (5 ops) of 118 ops | 10.67 | 11.27 | 7.20 / 11.48 | 490 | 3318.7 | 91 | 139 / +0 | nominal -> nominal | PASS | 0.36x |
| zip20 | fp16 | 448x256 | 24.61 | 8.91 | all: ANE 0% (113 ops) / GPU 0% (5 ops) of 118 ops | 7.96 | 9.40 | 5.71 / 9.93 | 321 | 36.6 | 82 | 69 / +4 | nominal -> nominal | PASS | 0.27x |
| zip20 | fp16 | 256x448 | 24.61 | 8.91 | all: ANE 0% (113 ops) / GPU 0% (5 ops) of 118 ops | 7.77 | 8.55 | 5.79 / 9.53 | 321 | 1954.6 | 82 | 69 / +4 | nominal -> nominal | PASS | 0.26x |
| zip20 | int8 | 448x256 | 24.61 | 8.91 | all: ANE 0% (113 ops) / GPU 0% (5 ops) of 118 ops | 7.88 | 9.46 | 5.54 / 9.69 | 491 | 36.8 | 96 | 125 / +1 | nominal -> nominal | PASS | 0.27x |
| zip20 | int8 | 256x448 | 24.61 | 8.91 | all: ANE 0% (113 ops) / GPU 0% (5 ops) of 118 ops | 7.66 | 8.92 | 5.51 / 9.75 | 491 | 2033.9 | 96 | 125 / +1 | nominal -> nominal | PASS | 0.26x |
| fastvit | fp16 | 640x352 | 8.66 | 8.45 | all: ANE 0% (124 ops) / GPU 0% (5 ops) of 129 ops | 7.04 | 9.22 | 5.59 / 9.57 | 348 | 29.3 | 94 | 98 / +7 | nominal -> nominal | PASS | 0.24x |
| fastvit | fp16 | 352x640 | 8.66 | 8.45 | all: ANE 0% (124 ops) / GPU 0% (5 ops) of 129 ops | 8.32 | 11.80 | 6.09 / 12.54 | 348 | 1509.1 | 94 | 98 / +7 | nominal -> nominal | PASS | 0.28x |
| fastvit | int8 | 640x352 | 8.66 | 8.45 | all: ANE 0% (124 ops) / GPU 0% (5 ops) of 129 ops | 7.83 | 11.67 | 5.73 / 11.99 | 421 | 32.9 | 106 | 58 / +11 | nominal -> nominal | PASS | 0.26x |
| fastvit | int8 | 352x640 | 8.66 | 8.45 | all: ANE 0% (124 ops) / GPU 0% (5 ops) of 129 ops | 8.68 | 12.01 | 5.90 / 12.71 | 421 | 1544.3 | 106 | 58 / +11 | nominal -> nominal | PASS | 0.29x |
| fastvit | fp16 | 512x288 | 8.66 | 5.53 | all: ANE 0% (124 ops) / GPU 0% (5 ops) of 129 ops | 5.03 | 7.39 | 4.19 / 9.11 | 343 | 31.8 | 93 | 52 / +5 | nominal -> nominal | PASS | 0.17x |
| fastvit | fp16 | 288x512 | 8.66 | 5.53 | all: ANE 0% (124 ops) / GPU 0% (5 ops) of 129 ops | 5.36 | 7.49 | 4.20 / 9.49 | 343 | 1629.5 | 93 | 52 / +5 | nominal -> nominal | PASS | 0.18x |
| fastvit | int8 | 512x288 | 8.66 | 5.53 | all: ANE 0% (124 ops) / GPU 0% (5 ops) of 129 ops | 5.17 | 7.94 | 4.14 / 8.80 | 422 | 29.0 | 112 | 49 / +7 | nominal -> nominal | PASS | 0.18x |
| fastvit | int8 | 288x512 | 8.66 | 5.53 | all: ANE 0% (124 ops) / GPU 0% (5 ops) of 129 ops | 5.17 | 7.44 | 4.10 / 8.99 | 422 | 1500.8 | 112 | 49 / +7 | nominal -> nominal | PASS | 0.17x |
| da3s | fp16 | 448x252 | 25.01 | 18.62 | all: ANE 97% (685 ops) / CPU 3% (5 ops) of 690 ops | 21.17 | 21.92 | 19.12 / 22.15 | 8725 | 27.9 | 168 | 46 / +0 | nominal -> nominal | PASS | 0.72x |
| da3s | int8 | 448x252 | 25.01 | 18.62 | all: ANE 97% (685 ops) / CPU 3% (5 ops) of 690 ops | 19.50 | 20.80 | 18.48 / 20.92 | 9665 | 26.1 | 188 | 44 / +2 | nominal -> nominal | PASS | 0.66x |
| da3s | int8all | 448x252 | 25.01 | 18.62 | all: ANE 97% (685 ops) / CPU 3% (5 ops) of 690 ops | 18.44 | 20.01 | 17.24 / 20.12 | 9768 | 21.6 | 206 | 43 / +2 | nominal -> nominal | PASS | 0.62x |
| da3s | fp16 | 518x294 | 25.01 | 26.57 | all: ANE 97% (685 ops) / CPU 3% (5 ops) of 690 ops | 31.34 | 32.25 | 30.48 / 33.04 | 9876 | 35.2 | 183 | 43 / +4 | nominal -> nominal | FAIL | 1.06x |
| da3s | int8 | 518x294 | 25.01 | 26.57 | all: ANE 97% (685 ops) / CPU 3% (5 ops) of 690 ops | 33.56 | 34.56 | 30.97 / 35.32 | 11008 | 33.1 | 184 | 45 / +6 | nominal -> nominal | FAIL | 1.13x |
| da3s | int8all | 518x294 | 25.01 | 26.57 | all: ANE 97% (685 ops) / CPU 3% (5 ops) of 690 ops | 31.12 | 31.83 | 29.79 / 32.30 | 10912 | 33.3 | 225 | 44 / +2 | nominal -> nominal | FAIL | 1.05x |
| da3s | fp16 | 252x448 | 25.01 | 18.62 | all: ANE 97% (685 ops) / CPU 3% (5 ops) of 690 ops | 20.82 | 22.21 | 19.95 / 22.37 | 9020 | 24.9 | 178 | 42 / +3 | nominal -> nominal | PASS | 0.70x |
| da3s | int8 | 252x448 | 25.01 | 18.62 | all: ANE 97% (685 ops) / CPU 3% (5 ops) of 690 ops | 20.65 | 22.02 | 20.11 / 22.09 | 9867 | 24.4 | 187 | 42 / +3 | nominal -> nominal | PASS | 0.70x |
| da3s | int8all | 252x448 | 25.01 | 18.62 | all: ANE 97% (685 ops) / CPU 3% (5 ops) of 690 ops | 20.43 | 22.03 | 18.76 / 23.60 | 10073 | 21.6 | 197 | 42 / +3 | fair -> fair | PASS | 0.69x |
| ref: yolo26s-semINT8512x896 | | 512x896 | | | all: ANE 88% (162 ops) / CPU 12% (3 ops) of 165 ops | 5.16 | 5.69 | 4.68 / 5.85 | 888 | 12.4 | n/a | 52 / +12 | nominal -> nominal | | 0.17x |
| ref: DepthAnythingV2SmallF16 | | 518x392 | | | all: ANE 98% (763 ops) / CPU 2% (1 ops) of 764 ops | 29.76 | 29.93 | 29.51 / 30.20 | 56 | 38.8 | 189 | 46 / +6 | nominal -> nominal | | 1.01x |

Notes:
- The CNN packages (zip*, fastvit) have enumerated shapes. `MLComputePlan` gives no cost estimates for them, so their
  split reads 0 %. The op counts are real: 5 ops on the GPU, the rest on the ANE. From the second run on, the test prints
  `cost n/a` in that case.
- First prediction at the second (portrait) shape of an enumerated package takes 1.5-3.5 s under `.all` (ANE re-plan on
  shape switch). Under `.cpuAndNeuralEngine` it is 4-11 ms.
- DA3-S load is 8.7-11 s (first load = on-device ANE compile, fixed-shape ViT). The CNNs load in 0.3-0.5 s.

## Second run (spread)
Whole set again, same session, ~7 min later.

| Package | Shape | Run 1 median / p90 | Run 2 median / p90 | Delta median | Run 2 thermal | Run 2 budget |
|---|---|---|---|---|---|---|
| zip10-640x352-fp16 | 640x352 | 7.79 / 12.49 | 7.30 / 7.99 | -0.49 | nominal -> nominal | PASS |
| zip10-640x352-fp16 | 352x640 | 7.59 / 9.29 | 7.33 / 7.99 | -0.27 | nominal -> nominal | PASS |
| zip10-640x352-int8 | 640x352 | 7.56 / 12.49 | 7.74 / 12.04 | +0.18 | nominal -> nominal | PASS |
| zip10-640x352-int8 | 352x640 | 7.31 / 11.08 | 7.95 / 12.03 | +0.65 | nominal -> nominal | PASS |
| zip10-512x288-fp16 | 512x288 | 4.65 / 7.11 | 4.62 / 7.46 | -0.03 | nominal -> nominal | PASS |
| zip10-512x288-fp16 | 288x512 | 4.58 / 6.95 | 4.61 / 6.90 | +0.03 | nominal -> nominal | PASS |
| zip10-512x288-int8 | 512x288 | 4.63 / 7.01 | 4.64 / 7.32 | +0.01 | nominal -> nominal | PASS |
| zip10-512x288-int8 | 288x512 | 4.60 / 7.06 | 4.55 / 7.01 | -0.04 | nominal -> nominal | PASS |
| zip15-640x352-fp16 | 640x352 | 12.90 / 13.22 | 12.94 / 13.32 | +0.04 | nominal -> nominal | PASS |
| zip15-640x352-fp16 | 352x640 | 13.09 / 13.35 | 12.95 / 13.21 | -0.14 | nominal -> nominal | PASS |
| zip15-640x352-int8 | 640x352 | 12.50 / 13.07 | 12.38 / 13.22 | -0.13 | nominal -> nominal | PASS |
| zip15-640x352-int8 | 352x640 | 12.82 / 13.37 | 12.39 / 13.49 | -0.43 | nominal -> nominal | PASS |
| zip15-512x288-fp16 | 512x288 | 6.97 / 9.76 | 6.98 / 9.39 | +0.01 | nominal -> nominal | PASS |
| zip15-512x288-fp16 | 288x512 | 6.87 / 9.90 | 6.40 / 9.76 | -0.47 | nominal -> nominal | PASS |
| zip15-512x288-int8 | 512x288 | 7.15 / 10.03 | 7.19 / 9.90 | +0.04 | nominal -> nominal | PASS |
| zip15-512x288-int8 | 288x512 | 6.37 / 8.13 | 6.69 / 8.97 | +0.32 | nominal -> nominal | PASS |
| zip20-512x288-fp16 | 512x288 | 10.61 / 11.04 | 9.93 / 10.98 | -0.69 | nominal -> nominal | PASS |
| zip20-512x288-fp16 | 288x512 | 10.77 / 11.01 | 9.90 / 11.16 | -0.86 | nominal -> nominal | PASS |
| zip20-512x288-int8 | 512x288 | 9.87 / 10.95 | 10.75 / 11.20 | +0.88 | nominal -> nominal | PASS |
| zip20-512x288-int8 | 288x512 | 10.67 / 11.27 | 9.67 / 10.87 | -1.00 | nominal -> nominal | PASS |
| zip20-448x256-fp16 | 448x256 | 7.96 / 9.40 | 7.76 / 8.41 | -0.20 | nominal -> nominal | PASS |
| zip20-448x256-fp16 | 256x448 | 7.77 / 8.55 | 7.75 / 9.20 | -0.01 | nominal -> nominal | PASS |
| zip20-448x256-int8 | 448x256 | 7.88 / 9.46 | 7.73 / 8.87 | -0.15 | nominal -> nominal | PASS |
| zip20-448x256-int8 | 256x448 | 7.66 / 8.92 | 7.77 / 9.53 | +0.11 | nominal -> nominal | PASS |
| fastvit-640x352-fp16 | 640x352 | 7.04 / 9.22 | 8.46 / 11.73 | +1.42 | nominal -> nominal | PASS |
| fastvit-640x352-fp16 | 352x640 | 8.32 / 11.80 | 8.28 / 11.26 | -0.04 | nominal -> nominal | PASS |
| fastvit-640x352-int8 | 640x352 | 7.83 / 11.67 | 8.48 / 10.77 | +0.65 | nominal -> nominal | PASS |
| fastvit-640x352-int8 | 352x640 | 8.68 / 12.01 | 8.41 / 11.93 | -0.27 | nominal -> nominal | PASS |
| fastvit-512x288-fp16 | 512x288 | 5.03 / 7.39 | 5.30 / 8.59 | +0.26 | nominal -> nominal | PASS |
| fastvit-512x288-fp16 | 288x512 | 5.36 / 7.49 | 5.41 / 8.26 | +0.05 | nominal -> nominal | PASS |
| fastvit-512x288-int8 | 512x288 | 5.17 / 7.94 | 5.59 / 9.04 | +0.42 | nominal -> fair | PASS |
| fastvit-512x288-int8 | 288x512 | 5.17 / 7.44 | 5.15 / 8.37 | -0.02 | nominal -> fair | PASS |
| da3s-448x252-fp16 | 448x252 | 21.17 / 21.92 | 18.92 / 19.16 | -2.26 | nominal -> nominal | PASS |
| da3s-448x252-int8 | 448x252 | 19.50 / 20.80 | 20.32 / 22.30 | +0.82 | nominal -> nominal | PASS |
| da3s-448x252-int8all | 448x252 | 18.44 / 20.01 | 17.21 / 17.48 | -1.23 | nominal -> nominal | PASS |
| da3s-518x294-fp16 | 518x294 | 31.34 / 32.25 | 30.57 / 31.27 | -0.77 | nominal -> fair | FAIL |
| da3s-518x294-int8 | 518x294 | 33.56 / 34.56 | 29.42 / 30.57 | -4.14 | nominal -> nominal | FAIL |
| da3s-518x294-int8all | 518x294 | 31.12 / 31.83 | 28.82 / 29.27 | -2.30 | nominal -> nominal | FAIL |
| da3s-252x448-fp16 | 252x448 | 20.82 / 22.21 | 19.69 / 19.92 | -1.14 | nominal -> nominal | PASS |
| da3s-252x448-int8 | 252x448 | 20.65 / 22.02 | 23.74 / 24.97 | +3.09 | nominal -> nominal | PASS |
| da3s-252x448-int8all | 252x448 | 20.43 / 22.03 | 19.62 / 20.95 | -0.82 | fair -> fair | PASS |

Run-to-run medians move by up to +-1.4 ms on the CNNs and up to +-4 ms on DA3-S (518x294-int8: 33.56 -> 29.42 ms).
The budget verdict is the same in both runs for every row.

## `.cpuAndNeuralEngine` rows
Rerun rule: GPU or CPU above 5 % of the `.all` cost. The CNNs have no cost estimates (see above), so every package
with any op off the ANE was rerun, which is all of them. DA3-S is 3.3-3.4 % off-ANE, so it was skipped, except
da3s-518x294-int8all, which ran anyway. The pass does not log the `.all` share that triggered it. In run 1 that
package's `.all` plan showed CPU 3 %.

| Package | Shape | Planned split (.cpuAndNeuralEngine) | Median ms | p90 ms | min / max | .all median (run 1) | Budget |
|---|---|---|---|---|---|---|---|
| zip10-640x352-fp16 | 640x352 | ANE 114 ops / CPU 3 ops of 117 ops (cost n/a) | 4.68 | 5.18 | 4.17 / 5.92 | 7.79 | PASS |
| zip10-640x352-fp16 | 352x640 | ANE 114 ops / CPU 3 ops of 117 ops (cost n/a) | 4.50 | 4.71 | 4.18 / 4.95 | 7.59 | PASS |
| zip10-640x352-int8 | 640x352 | ANE 114 ops / CPU 3 ops of 117 ops (cost n/a) | 4.78 | 5.17 | 4.15 / 5.56 | 7.56 | PASS |
| zip10-640x352-int8 | 352x640 | ANE 114 ops / CPU 3 ops of 117 ops (cost n/a) | 4.56 | 4.79 | 4.30 / 4.94 | 7.31 | PASS |
| zip10-512x288-fp16 | 512x288 | ANE 114 ops / CPU 3 ops of 117 ops (cost n/a) | 2.69 | 2.91 | 2.54 / 3.13 | 4.65 | PASS |
| zip10-512x288-fp16 | 288x512 | ANE 114 ops / CPU 3 ops of 117 ops (cost n/a) | 2.85 | 3.17 | 2.62 / 3.32 | 4.58 | PASS |
| zip10-512x288-int8 | 512x288 | ANE 114 ops / CPU 3 ops of 117 ops (cost n/a) | 2.68 | 2.87 | 2.50 / 3.11 | 4.63 | PASS |
| zip10-512x288-int8 | 288x512 | ANE 114 ops / CPU 3 ops of 117 ops (cost n/a) | 2.85 | 3.16 | 2.71 / 3.20 | 4.60 | PASS |
| zip15-640x352-fp16 | 640x352 | ANE 114 ops / CPU 3 ops of 117 ops (cost n/a) | 7.49 | 7.83 | 6.66 / 8.37 | 12.90 | PASS |
| zip15-640x352-fp16 | 352x640 | ANE 114 ops / CPU 3 ops of 117 ops (cost n/a) | 7.70 | 8.00 | 7.21 / 8.46 | 13.09 | PASS |
| zip15-640x352-int8 | 640x352 | ANE 114 ops / CPU 3 ops of 117 ops (cost n/a) | 7.88 | 8.15 | 7.03 / 8.29 | 12.50 | PASS |
| zip15-640x352-int8 | 352x640 | ANE 114 ops / CPU 3 ops of 117 ops (cost n/a) | 8.04 | 8.45 | 7.26 / 8.57 | 12.82 | PASS |
| zip15-512x288-fp16 | 512x288 | ANE 114 ops / CPU 3 ops of 117 ops (cost n/a) | 4.47 | 4.67 | 4.06 / 4.83 | 6.97 | PASS |
| zip15-512x288-fp16 | 288x512 | ANE 114 ops / CPU 3 ops of 117 ops (cost n/a) | 4.92 | 5.14 | 4.31 / 5.22 | 6.87 | PASS |
| zip15-512x288-int8 | 512x288 | ANE 114 ops / CPU 3 ops of 117 ops (cost n/a) | 4.42 | 4.66 | 4.04 / 4.72 | 7.15 | PASS |
| zip15-512x288-int8 | 288x512 | ANE 114 ops / CPU 3 ops of 117 ops (cost n/a) | 4.76 | 5.03 | 4.30 / 5.38 | 6.37 | PASS |
| zip20-512x288-fp16 | 512x288 | ANE 114 ops / CPU 3 ops of 117 ops (cost n/a) | 6.34 | 6.56 | 6.07 / 6.72 | 10.61 | PASS |
| zip20-512x288-fp16 | 288x512 | ANE 114 ops / CPU 3 ops of 117 ops (cost n/a) | 6.71 | 7.02 | 6.06 / 7.27 | 10.77 | PASS |
| zip20-512x288-int8 | 512x288 | ANE 114 ops / CPU 3 ops of 117 ops (cost n/a) | 6.26 | 6.50 | 5.77 / 6.86 | 9.87 | PASS |
| zip20-512x288-int8 | 288x512 | ANE 114 ops / CPU 3 ops of 117 ops (cost n/a) | 6.37 | 6.52 | 6.18 / 6.62 | 10.67 | PASS |
| zip20-448x256-fp16 | 448x256 | ANE 114 ops / CPU 3 ops of 117 ops (cost n/a) | 4.99 | 5.27 | 4.75 / 5.43 | 7.96 | PASS |
| zip20-448x256-fp16 | 256x448 | ANE 114 ops / CPU 3 ops of 117 ops (cost n/a) | 4.85 | 5.10 | 4.69 / 5.20 | 7.77 | PASS |
| zip20-448x256-int8 | 448x256 | ANE 114 ops / CPU 3 ops of 117 ops (cost n/a) | 5.13 | 5.25 | 4.73 / 5.33 | 7.88 | PASS |
| zip20-448x256-int8 | 256x448 | ANE 114 ops / CPU 3 ops of 117 ops (cost n/a) | 4.96 | 5.11 | 4.60 / 5.37 | 7.66 | PASS |
| fastvit-640x352-fp16 | 640x352 | ANE 125 ops / CPU 3 ops of 128 ops (cost n/a) | 5.49 | 5.72 | 4.98 / 5.76 | 7.04 | PASS |
| fastvit-640x352-fp16 | 352x640 | ANE 125 ops / CPU 3 ops of 128 ops (cost n/a) | 5.46 | 5.71 | 5.23 / 6.02 | 8.32 | PASS |
| fastvit-640x352-int8 | 640x352 | ANE 125 ops / CPU 3 ops of 128 ops (cost n/a) | 5.63 | 5.76 | 5.05 / 5.97 | 7.83 | PASS |
| fastvit-640x352-int8 | 352x640 | ANE 125 ops / CPU 3 ops of 128 ops (cost n/a) | 4.97 | 5.25 | 4.86 / 5.89 | 8.68 | PASS |
| fastvit-512x288-fp16 | 512x288 | ANE 125 ops / CPU 3 ops of 128 ops (cost n/a) | 3.46 | 3.55 | 3.17 / 3.73 | 5.03 | PASS |
| fastvit-512x288-fp16 | 288x512 | ANE 125 ops / CPU 3 ops of 128 ops (cost n/a) | 3.58 | 3.77 | 3.36 / 3.95 | 5.36 | PASS |
| fastvit-512x288-int8 | 512x288 | ANE 125 ops / CPU 3 ops of 128 ops (cost n/a) | 3.45 | 3.60 | 3.20 / 3.64 | 5.17 | PASS |
| fastvit-512x288-int8 | 288x512 | ANE 125 ops / CPU 3 ops of 128 ops (cost n/a) | 3.58 | 3.78 | 3.36 / 3.97 | 5.17 | PASS |
| da3s-518x294-int8all | 518x294 | ANE 97% (685 ops) / CPU 3% (5 ops) of 690 ops | 28.94 | 30.21 | 28.60 / 30.63 | 31.12 | FAIL |

With the GPU out of the plan, the 5 tiny GPU ops of the CNNs (4 on the CPU, 1 joins the ANE: 117/128 top-level ops
instead of 118/129) stop costing an ANE<->GPU round trip. Median drops by ~35-40 % and p90 tightens a lot.
Example: zip15-640x352-fp16 goes from 12.90 / 13.22 ms to 7.49 / 7.83 ms.

## Ops that fall back from the ANE (`.all` plan, top 12 by estimated cost)
- zip10-640x352-fp16: ios16.mul GPU 0.00%, ios16.linear GPU 0.00%, ios16.cast GPU 0.00%, ios16.sub GPU 0.00%, ios16.mul GPU 0.00%
- zip10-640x352-int8: ios16.mul GPU 0.00%, ios16.linear GPU 0.00%, ios16.cast GPU 0.00%, ios16.sub GPU 0.00%, ios16.mul GPU 0.00%
- zip10-512x288-fp16: ios16.mul GPU 0.00%, ios16.linear GPU 0.00%, ios16.cast GPU 0.00%, ios16.sub GPU 0.00%, ios16.mul GPU 0.00%
- zip10-512x288-int8: ios16.mul GPU 0.00%, ios16.linear GPU 0.00%, ios16.cast GPU 0.00%, ios16.sub GPU 0.00%, ios16.mul GPU 0.00%
- zip15-640x352-fp16: ios16.mul GPU 0.00%, ios16.linear GPU 0.00%, ios16.cast GPU 0.00%, ios16.sub GPU 0.00%, ios16.mul GPU 0.00%
- zip15-640x352-int8: ios16.mul GPU 0.00%, ios16.linear GPU 0.00%, ios16.cast GPU 0.00%, ios16.sub GPU 0.00%, ios16.mul GPU 0.00%
- zip15-512x288-fp16: ios16.mul GPU 0.00%, ios16.linear GPU 0.00%, ios16.cast GPU 0.00%, ios16.sub GPU 0.00%, ios16.mul GPU 0.00%
- zip15-512x288-int8: ios16.mul GPU 0.00%, ios16.linear GPU 0.00%, ios16.cast GPU 0.00%, ios16.sub GPU 0.00%, ios16.mul GPU 0.00%
- zip20-512x288-fp16: ios16.mul GPU 0.00%, ios16.linear GPU 0.00%, ios16.cast GPU 0.00%, ios16.sub GPU 0.00%, ios16.mul GPU 0.00%
- zip20-512x288-int8: ios16.mul GPU 0.00%, ios16.linear GPU 0.00%, ios16.cast GPU 0.00%, ios16.sub GPU 0.00%, ios16.mul GPU 0.00%
- zip20-448x256-fp16: ios16.mul GPU 0.00%, ios16.linear GPU 0.00%, ios16.cast GPU 0.00%, ios16.sub GPU 0.00%, ios16.mul GPU 0.00%
- zip20-448x256-int8: ios16.mul GPU 0.00%, ios16.linear GPU 0.00%, ios16.cast GPU 0.00%, ios16.sub GPU 0.00%, ios16.mul GPU 0.00%
- fastvit-640x352-fp16: ios16.mul GPU 0.00%, ios16.linear GPU 0.00%, ios16.cast GPU 0.00%, ios16.sub GPU 0.00%, ios16.mul GPU 0.00%
- fastvit-640x352-int8: ios16.mul GPU 0.00%, ios16.linear GPU 0.00%, ios16.cast GPU 0.00%, ios16.sub GPU 0.00%, ios16.mul GPU 0.00%
- fastvit-512x288-fp16: ios16.mul GPU 0.00%, ios16.linear GPU 0.00%, ios16.cast GPU 0.00%, ios16.sub GPU 0.00%, ios16.mul GPU 0.00%
- fastvit-512x288-int8: ios16.mul GPU 0.00%, ios16.linear GPU 0.00%, ios16.cast GPU 0.00%, ios16.sub GPU 0.00%, ios16.mul GPU 0.00%
- da3s-448x252-fp16: ios16.conv CPU 1.71%, ios16.mul CPU 0.50%, ios16.mul CPU 0.50%, ios16.sub CPU 0.31%, ios16.cast CPU 0.24%
- da3s-448x252-int8: ios16.conv CPU 1.71%, ios16.mul CPU 0.50%, ios16.mul CPU 0.50%, ios16.sub CPU 0.31%, ios16.cast CPU 0.24%
- da3s-448x252-int8all: ios16.conv CPU 1.71%, ios16.mul CPU 0.50%, ios16.mul CPU 0.50%, ios16.sub CPU 0.31%, ios16.cast CPU 0.24%
- da3s-518x294-fp16: ios16.conv CPU 1.78%, ios16.mul CPU 0.52%, ios16.mul CPU 0.52%, ios16.sub CPU 0.33%, ios16.cast CPU 0.25%
- da3s-518x294-int8: ios16.conv CPU 1.78%, ios16.mul CPU 0.52%, ios16.mul CPU 0.52%, ios16.sub CPU 0.33%, ios16.cast CPU 0.25%
- da3s-518x294-int8all: ios16.conv CPU 1.78%, ios16.mul CPU 0.52%, ios16.mul CPU 0.52%, ios16.sub CPU 0.33%, ios16.cast CPU 0.25%
- da3s-252x448-fp16: ios16.conv CPU 1.71%, ios16.mul CPU 0.50%, ios16.mul CPU 0.50%, ios16.sub CPU 0.31%, ios16.cast CPU 0.24%
- da3s-252x448-int8: ios16.conv CPU 1.71%, ios16.mul CPU 0.50%, ios16.mul CPU 0.50%, ios16.sub CPU 0.31%, ios16.cast CPU 0.24%
- da3s-252x448-int8all: ios16.conv CPU 1.71%, ios16.mul CPU 0.50%, ios16.mul CPU 0.50%, ios16.sub CPU 0.31%, ios16.cast CPU 0.24%

- CNNs (zip10/15/20, fastvit): the same 5 ops on the GPU in every package: `linear`, `mul` x2, `sub`, `cast`. That is
  the `cond` [1,4] path and the input normalisation / cast, on tiny tensors. No cost shares (enumerated shapes).
- DA3-S: the same 5 ops on the CPU in every package, 3.3-3.4 % of the cost: `conv` (1.7 %), `mul` x2, `sub`, `cast`.
  Core ML logs the reason for the conv (20x in run 1), verbatim:
  `Error: kernel width and height should be multiple of 8 for large kernel but are 14 and 14`
  This is the ViT 14x14 / stride 14 patch embedding. The `sub` / `mul` / `cast` are the input normalisation in front of it.

## Core ML parity (Mac, `ComputeUnit.CPU_ONLY`, coremltools 9.0, Python 3.13)
Relative error |y - ref| / |ref| against the fp32 reference in `ref/*.npz`, with the ref image at the package's first
shape (the image in ref/ is landscape HxW except for da3s-252x448).

| Package | Precision | Ref image (HxW) | Output | Expected (out_wh) | Shape OK | cond0 median / max rel err | cond1 median / max rel err | Flag |
|---|---|---|---|---|---|---|---|---|
| zip10-640x352-fp16 | fp16 | 352x640 | [1, 1, 176, 320] | [1, 1, 176, 320] | yes | 1.13 % / 6.8 % | 1.08 % / 6.7 % |  |
| zip10-640x352-int8 | int8 | 352x640 | [1, 1, 176, 320] | [1, 1, 176, 320] | yes | 10.82 % / 80.3 % | 11.18 % / 80.1 % |  |
| zip10-512x288-fp16 | fp16 | 288x512 | [1, 1, 144, 256] | [1, 1, 144, 256] | yes | 1.39 % / 4.8 % | 1.54 % / 4.6 % |  |
| zip10-512x288-int8 | int8 | 288x512 | [1, 1, 144, 256] | [1, 1, 144, 256] | yes | 14.65 % / 27.2 % | 14.77 % / 27.4 % |  |
| zip15-640x352-fp16 | fp16 | 352x640 | [1, 1, 176, 320] | [1, 1, 176, 320] | yes | 0.96 % / 5.4 % | 0.90 % / 5.7 % |  |
| zip15-640x352-int8 | int8 | 352x640 | [1, 1, 176, 320] | [1, 1, 176, 320] | yes | 10.17 % / 35.4 % | 9.84 % / 33.7 % |  |
| zip15-512x288-fp16 | fp16 | 288x512 | [1, 1, 144, 256] | [1, 1, 144, 256] | yes | 1.73 % / 6.1 % | 1.66 % / 6.3 % |  |
| zip15-512x288-int8 | int8 | 288x512 | [1, 1, 144, 256] | [1, 1, 144, 256] | yes | 6.55 % / 34.6 % | 6.86 % / 34.0 % |  |
| zip20-512x288-fp16 | fp16 | 288x512 | [1, 1, 144, 256] | [1, 1, 144, 256] | yes | 2.78 % / 8.7 % | 2.86 % / 7.7 % |  |
| zip20-512x288-int8 | int8 | 288x512 | [1, 1, 144, 256] | [1, 1, 144, 256] | yes | 15.52 % / 38.1 % | 15.90 % / 39.2 % |  |
| zip20-448x256-fp16 | fp16 | 256x448 | [1, 1, 128, 224] | [1, 1, 128, 224] | yes | 1.73 % / 5.6 % | 1.76 % / 5.4 % |  |
| zip20-448x256-int8 | int8 | 256x448 | [1, 1, 128, 224] | [1, 1, 128, 224] | yes | 19.49 % / 43.3 % | 19.26 % / 43.1 % |  |
| fastvit-640x352-fp16 | fp16 | 352x640 | [1, 1, 88, 160] | [1, 1, 88, 160] | yes | 0.79 % / 5.5 % | 0.72 % / 5.1 % |  |
| fastvit-640x352-int8 | int8 | 352x640 | [1, 1, 88, 160] | [1, 1, 88, 160] | yes | 1.24 % / 6.8 % | 1.36 % / 7.2 % |  |
| fastvit-512x288-fp16 | fp16 | 288x512 | [1, 1, 72, 128] | [1, 1, 72, 128] | yes | 0.75 % / 5.0 % | 0.69 % / 4.2 % |  |
| fastvit-512x288-int8 | int8 | 288x512 | [1, 1, 72, 128] | [1, 1, 72, 128] | yes | 1.23 % / 6.9 % | 1.36 % / 6.4 % |  |
| da3s-448x252-fp16 | fp16 | 252x448 | [1, 1, 72, 128] | [1, 1, 72, 128] | yes | 0.64 % / 2.4 % | 0.65 % / 2.5 % |  |
| da3s-448x252-int8 | int8 | 252x448 | [1, 1, 72, 128] | [1, 1, 72, 128] | yes | 1.42 % / 5.8 % | 1.42 % / 5.4 % |  |
| da3s-448x252-int8all | int8all | 252x448 | [1, 1, 72, 128] | [1, 1, 72, 128] | yes | 3.15 % / 6.1 % | 3.13 % / 5.9 % |  |
| da3s-518x294-fp16 | fp16 | 294x518 | [1, 1, 84, 148] | [1, 1, 84, 148] | yes | 0.39 % / 2.7 % | 0.38 % / 2.6 % |  |
| da3s-518x294-int8 | int8 | 294x518 | [1, 1, 84, 148] | [1, 1, 84, 148] | yes | 0.46 % / 4.0 % | 0.45 % / 3.8 % |  |
| da3s-518x294-int8all | int8all | 294x518 | [1, 1, 84, 148] | [1, 1, 84, 148] | yes | 4.09 % / 7.5 % | 4.05 % / 7.3 % |  |
| da3s-252x448-fp16 | fp16 | 448x252 | [1, 1, 128, 72] | [1, 1, 128, 72] | yes | 5.93 % / 7.9 % | 5.78 % / 8.0 % | fp16 median > 3 % |
| da3s-252x448-int8 | int8 | 448x252 | [1, 1, 128, 72] | [1, 1, 128, 72] | yes | 6.92 % / 9.6 % | 6.74 % / 9.8 % |  |
| da3s-252x448-int8all | int8all | 448x252 | [1, 1, 128, 72] | [1, 1, 128, 72] | yes | 14.90 % / 18.6 % | 14.66 % / 17.8 % |  |

- All output shapes match manifest `out_wh` (as (1,1,h,w)).
- FLAG: da3s-252x448-fp16 median 5.9 % (> 3 %). The two landscape DA3-S fp16 packages are at 0.4-0.6 %, so the
  portrait DA3-S export is off. The int8 / int8all variants of 252x448 are also about 4-5x worse than their landscape
  twins.
- fp16 medians above the 1 % expectation but below 3 %: zip10 (1.1-1.5 %), zip15-512x288 (1.7 %), zip20 (1.7-2.9 %).
- int8 (random weights, report only): zip 6.5-19.5 % median, fastvit 1.2-1.4 %, da3s 0.5-6.9 % (int8all 3.1-14.9 %).

## Load / compile errors (verbatim)
No compile or load failure: all 25 packages compiled on the device (59-225 ms) and every test passed (0 failures).
Messages in the device log:
- On every enumerated (CNN) package load, 112x over the three passes:
  `[e5rt] E5RT encountered an STL exception. msg = tensor_buffer has known strides while the model has FlexibleShapeInfo. Strides must be unknown on all dimensions..`
  `[coreml] E5RT: tensor_buffer has known strides while the model has FlexibleShapeInfo. Strides must be unknown on all dimensions. (11)`
  `[espresso] Type of image in function main's I/O contains unknown strides. Using unknown strides for MIL tensor buffers with unknown shapes is not recommended in E5ML. Please use row_alignment_in_bytes property instead.` (same line for `depth`)
  Predictions run regardless.
- First package (zip10-640x352-fp16) of run 2 and of the CPU+ANE pass, once each:
  `[espresso] [Espresso::handle_ex_plan] exception=ANECF error: failed to load ANE model file:///private/var/mobile/Containers/Data/Application/<uuid>/tmp/DepthCand-HKM26.1.4-zip10-640x352-fp16.mlmodelc/model.mil Error=Couldn’t communicate with a helper application.`
  `[e5rt] E5RT encountered an STL exception. msg = MILCompilerForANE error: failed to compile ANE model using ANEF. Error=Couldn’t communicate with a helper application..`
  `[coreml] Error plan build: -1.`
  The timings of that package in both passes are in line with run 1, so Core ML recovered (transient ANE helper failure).
- DA3-S: `Error: kernel width and height should be multiple of 8 for large kernel but are 14 and 14` (see above).

## Caveats
- The compute split comes from `MLComputePlan` (preferred device per top-level op, weighted by estimated cost), not
  from Xcode's Performance report. For enumerated packages there is no cost, only op counts, and the plan reflects
  the default shape.
- Peak memory is the process `phys_footprint`. Memory resident on the ANE is under-counted.
- Phone plugged in. Low Power Mode and screen state were not checked from the Mac.
- Results JSON: pulled from the phone to `/tmp/d4_results/{run1,run2,cpuane}/` (also on the phone in
  `Documents/HackEyeBenchmarks/`; each pass overwrites `timings_depth_candidates.json` there).

## BENCH| lines (run 1)
```
BENCH|yolo26s-semINT8512x896|512x896|units=all|split=ANE 88% (162 ops) / CPU 12% (3 ops) of 165 ops|compile=n/a|load=888.1ms|first=12.4ms|median=5.16ms|p90=5.69ms|min=4.68|max=5.85|peak=52MB|delta=12MB|thermal=nominal->nominal|iPhone13,4 iOS 27.2.1
BENCH|DepthAnythingV2SmallF16|518x392|units=all|split=ANE 98% (763 ops) / CPU 2% (1 ops) of 764 ops|compile=189ms|load=55.6ms|first=38.8ms|median=29.76ms|p90=29.93ms|min=29.51|max=30.20|peak=46MB|delta=6MB|thermal=nominal->nominal|iPhone13,4 iOS 27.2.1
BENCH|DepthCand-HKM26.1.4-zip10-640x352-fp16|640x352|units=all|split=ANE 0% (113 ops) / GPU 0% (5 ops) of 118 ops|compile=62ms|load=311.3ms|first=574.7ms|median=7.79ms|p90=12.49ms|min=5.13|max=12.79|peak=56MB|delta=16MB|thermal=nominal->nominal|iPhone13,4 iOS 27.2.1
BENCH|DepthCand-HKM26.1.4-zip10-640x352-fp16|352x640|units=all|split=ANE 0% (113 ops) / GPU 0% (5 ops) of 118 ops|compile=62ms|load=311.3ms|first=1563.4ms|median=7.59ms|p90=9.29ms|min=5.39|max=11.02|peak=56MB|delta=16MB|thermal=nominal->nominal|iPhone13,4 iOS 27.2.1
BENCH|DepthCand-HKM26.1.4-zip10-640x352-int8|640x352|units=all|split=ANE 0% (113 ops) / GPU 0% (5 ops) of 118 ops|compile=94ms|load=357.6ms|first=33.3ms|median=7.56ms|p90=12.49ms|min=5.32|max=14.57|peak=67MB|delta=7MB|thermal=nominal->nominal|iPhone13,4 iOS 27.2.1
BENCH|DepthCand-HKM26.1.4-zip10-640x352-int8|352x640|units=all|split=ANE 0% (113 ops) / GPU 0% (5 ops) of 118 ops|compile=94ms|load=357.6ms|first=1611.7ms|median=7.31ms|p90=11.08ms|min=5.37|max=11.89|peak=67MB|delta=7MB|thermal=nominal->nominal|iPhone13,4 iOS 27.2.1
BENCH|DepthCand-HKM26.1.4-zip10-512x288-fp16|512x288|units=all|split=ANE 0% (113 ops) / GPU 0% (5 ops) of 118 ops|compile=86ms|load=318.1ms|first=28.4ms|median=4.65ms|p90=7.11ms|min=3.25|max=8.50|peak=56MB|delta=5MB|thermal=nominal->nominal|iPhone13,4 iOS 27.2.1
BENCH|DepthCand-HKM26.1.4-zip10-512x288-fp16|288x512|units=all|split=ANE 0% (113 ops) / GPU 0% (5 ops) of 118 ops|compile=86ms|load=318.1ms|first=1491.6ms|median=4.58ms|p90=6.95ms|min=3.40|max=8.09|peak=56MB|delta=5MB|thermal=nominal->nominal|iPhone13,4 iOS 27.2.1
BENCH|DepthCand-HKM26.1.4-zip10-512x288-int8|512x288|units=all|split=ANE 0% (113 ops) / GPU 0% (5 ops) of 118 ops|compile=88ms|load=357.0ms|first=28.9ms|median=4.63ms|p90=7.01ms|min=3.28|max=8.20|peak=54MB|delta=5MB|thermal=nominal->nominal|iPhone13,4 iOS 27.2.1
BENCH|DepthCand-HKM26.1.4-zip10-512x288-int8|288x512|units=all|split=ANE 0% (113 ops) / GPU 0% (5 ops) of 118 ops|compile=88ms|load=357.0ms|first=1518.9ms|median=4.60ms|p90=7.06ms|min=3.46|max=8.62|peak=54MB|delta=5MB|thermal=nominal->nominal|iPhone13,4 iOS 27.2.1
BENCH|DepthCand-HKM26.1.4-zip15-640x352-fp16|640x352|units=all|split=ANE 0% (113 ops) / GPU 0% (5 ops) of 118 ops|compile=84ms|load=321.8ms|first=35.9ms|median=12.90ms|p90=13.22ms|min=7.90|max=13.60|peak=50MB|delta=8MB|thermal=nominal->nominal|iPhone13,4 iOS 27.2.1
BENCH|DepthCand-HKM26.1.4-zip15-640x352-fp16|352x640|units=all|split=ANE 0% (113 ops) / GPU 0% (5 ops) of 118 ops|compile=84ms|load=321.8ms|first=2315.3ms|median=13.09ms|p90=13.35ms|min=8.68|max=13.44|peak=50MB|delta=8MB|thermal=nominal->nominal|iPhone13,4 iOS 27.2.1
BENCH|DepthCand-HKM26.1.4-zip15-640x352-int8|640x352|units=all|split=ANE 0% (113 ops) / GPU 0% (5 ops) of 118 ops|compile=90ms|load=410.3ms|first=33.1ms|median=12.50ms|p90=13.07ms|min=8.14|max=13.29|peak=79MB|delta=0MB|thermal=nominal->nominal|iPhone13,4 iOS 27.2.1
BENCH|DepthCand-HKM26.1.4-zip15-640x352-int8|352x640|units=all|split=ANE 0% (113 ops) / GPU 0% (5 ops) of 118 ops|compile=90ms|load=410.3ms|first=2514.5ms|median=12.82ms|p90=13.37ms|min=8.47|max=13.54|peak=79MB|delta=0MB|thermal=nominal->nominal|iPhone13,4 iOS 27.2.1
BENCH|DepthCand-HKM26.1.4-zip15-512x288-fp16|512x288|units=all|split=ANE 0% (113 ops) / GPU 0% (5 ops) of 118 ops|compile=84ms|load=316.8ms|first=31.7ms|median=6.97ms|p90=9.76ms|min=5.13|max=10.02|peak=54MB|delta=13MB|thermal=nominal->nominal|iPhone13,4 iOS 27.2.1
BENCH|DepthCand-HKM26.1.4-zip15-512x288-fp16|288x512|units=all|split=ANE 0% (113 ops) / GPU 0% (5 ops) of 118 ops|compile=84ms|load=316.8ms|first=2187.4ms|median=6.87ms|p90=9.90ms|min=5.30|max=10.26|peak=54MB|delta=13MB|thermal=nominal->nominal|iPhone13,4 iOS 27.2.1
BENCH|DepthCand-HKM26.1.4-zip15-512x288-int8|512x288|units=all|split=ANE 0% (113 ops) / GPU 0% (5 ops) of 118 ops|compile=91ms|load=413.3ms|first=34.9ms|median=7.15ms|p90=10.03ms|min=5.36|max=10.51|peak=81MB|delta=0MB|thermal=nominal->nominal|iPhone13,4 iOS 27.2.1
BENCH|DepthCand-HKM26.1.4-zip15-512x288-int8|288x512|units=all|split=ANE 0% (113 ops) / GPU 0% (5 ops) of 118 ops|compile=91ms|load=413.3ms|first=2267.3ms|median=6.37ms|p90=8.13ms|min=5.17|max=8.53|peak=81MB|delta=0MB|thermal=nominal->nominal|iPhone13,4 iOS 27.2.1
BENCH|DepthCand-HKM26.1.4-zip20-512x288-fp16|512x288|units=all|split=ANE 0% (113 ops) / GPU 0% (5 ops) of 118 ops|compile=85ms|load=332.3ms|first=34.6ms|median=10.61ms|p90=11.04ms|min=7.16|max=11.57|peak=63MB|delta=23MB|thermal=nominal->nominal|iPhone13,4 iOS 27.2.1
BENCH|DepthCand-HKM26.1.4-zip20-512x288-fp16|288x512|units=all|split=ANE 0% (113 ops) / GPU 0% (5 ops) of 118 ops|compile=85ms|load=332.3ms|first=3499.5ms|median=10.77ms|p90=11.01ms|min=7.05|max=11.36|peak=63MB|delta=23MB|thermal=nominal->nominal|iPhone13,4 iOS 27.2.1
BENCH|DepthCand-HKM26.1.4-zip20-512x288-int8|512x288|units=all|split=ANE 0% (113 ops) / GPU 0% (5 ops) of 118 ops|compile=91ms|load=490.1ms|first=38.1ms|median=9.87ms|p90=10.95ms|min=7.06|max=11.49|peak=139MB|delta=0MB|thermal=nominal->nominal|iPhone13,4 iOS 27.2.1
BENCH|DepthCand-HKM26.1.4-zip20-512x288-int8|288x512|units=all|split=ANE 0% (113 ops) / GPU 0% (5 ops) of 118 ops|compile=91ms|load=490.1ms|first=3318.7ms|median=10.67ms|p90=11.27ms|min=7.20|max=11.48|peak=139MB|delta=0MB|thermal=nominal->nominal|iPhone13,4 iOS 27.2.1
BENCH|DepthCand-HKM26.1.4-zip20-448x256-fp16|448x256|units=all|split=ANE 0% (113 ops) / GPU 0% (5 ops) of 118 ops|compile=82ms|load=320.8ms|first=36.6ms|median=7.96ms|p90=9.40ms|min=5.71|max=9.93|peak=69MB|delta=4MB|thermal=nominal->nominal|iPhone13,4 iOS 27.2.1
BENCH|DepthCand-HKM26.1.4-zip20-448x256-fp16|256x448|units=all|split=ANE 0% (113 ops) / GPU 0% (5 ops) of 118 ops|compile=82ms|load=320.8ms|first=1954.6ms|median=7.77ms|p90=8.55ms|min=5.79|max=9.53|peak=69MB|delta=4MB|thermal=nominal->nominal|iPhone13,4 iOS 27.2.1
BENCH|DepthCand-HKM26.1.4-zip20-448x256-int8|448x256|units=all|split=ANE 0% (113 ops) / GPU 0% (5 ops) of 118 ops|compile=96ms|load=491.1ms|first=36.8ms|median=7.88ms|p90=9.46ms|min=5.54|max=9.69|peak=125MB|delta=1MB|thermal=nominal->nominal|iPhone13,4 iOS 27.2.1
BENCH|DepthCand-HKM26.1.4-zip20-448x256-int8|256x448|units=all|split=ANE 0% (113 ops) / GPU 0% (5 ops) of 118 ops|compile=96ms|load=491.1ms|first=2033.9ms|median=7.66ms|p90=8.92ms|min=5.51|max=9.75|peak=125MB|delta=1MB|thermal=nominal->nominal|iPhone13,4 iOS 27.2.1
BENCH|DepthCand-HKM26.1.4-fastvit-640x352-fp16|640x352|units=all|split=ANE 0% (124 ops) / GPU 0% (5 ops) of 129 ops|compile=94ms|load=348.5ms|first=29.3ms|median=7.04ms|p90=9.22ms|min=5.59|max=9.57|peak=98MB|delta=7MB|thermal=nominal->nominal|iPhone13,4 iOS 27.2.1
BENCH|DepthCand-HKM26.1.4-fastvit-640x352-fp16|352x640|units=all|split=ANE 0% (124 ops) / GPU 0% (5 ops) of 129 ops|compile=94ms|load=348.5ms|first=1509.1ms|median=8.32ms|p90=11.80ms|min=6.09|max=12.54|peak=98MB|delta=7MB|thermal=nominal->nominal|iPhone13,4 iOS 27.2.1
BENCH|DepthCand-HKM26.1.4-fastvit-640x352-int8|640x352|units=all|split=ANE 0% (124 ops) / GPU 0% (5 ops) of 129 ops|compile=106ms|load=420.7ms|first=32.9ms|median=7.83ms|p90=11.67ms|min=5.73|max=11.99|peak=58MB|delta=11MB|thermal=nominal->nominal|iPhone13,4 iOS 27.2.1
BENCH|DepthCand-HKM26.1.4-fastvit-640x352-int8|352x640|units=all|split=ANE 0% (124 ops) / GPU 0% (5 ops) of 129 ops|compile=106ms|load=420.7ms|first=1544.3ms|median=8.68ms|p90=12.01ms|min=5.90|max=12.71|peak=58MB|delta=11MB|thermal=nominal->nominal|iPhone13,4 iOS 27.2.1
BENCH|DepthCand-HKM26.1.4-fastvit-512x288-fp16|512x288|units=all|split=ANE 0% (124 ops) / GPU 0% (5 ops) of 129 ops|compile=93ms|load=343.1ms|first=31.8ms|median=5.03ms|p90=7.39ms|min=4.19|max=9.11|peak=52MB|delta=5MB|thermal=nominal->nominal|iPhone13,4 iOS 27.2.1
BENCH|DepthCand-HKM26.1.4-fastvit-512x288-fp16|288x512|units=all|split=ANE 0% (124 ops) / GPU 0% (5 ops) of 129 ops|compile=93ms|load=343.1ms|first=1629.5ms|median=5.36ms|p90=7.49ms|min=4.20|max=9.49|peak=52MB|delta=5MB|thermal=nominal->nominal|iPhone13,4 iOS 27.2.1
BENCH|DepthCand-HKM26.1.4-fastvit-512x288-int8|512x288|units=all|split=ANE 0% (124 ops) / GPU 0% (5 ops) of 129 ops|compile=112ms|load=422.5ms|first=29.0ms|median=5.17ms|p90=7.94ms|min=4.14|max=8.80|peak=49MB|delta=7MB|thermal=nominal->nominal|iPhone13,4 iOS 27.2.1
BENCH|DepthCand-HKM26.1.4-fastvit-512x288-int8|288x512|units=all|split=ANE 0% (124 ops) / GPU 0% (5 ops) of 129 ops|compile=112ms|load=422.5ms|first=1500.8ms|median=5.17ms|p90=7.44ms|min=4.10|max=8.99|peak=49MB|delta=7MB|thermal=nominal->nominal|iPhone13,4 iOS 27.2.1
BENCH|DepthCand-HKM26.1.4-da3s-448x252-fp16|448x252|units=all|split=ANE 97% (685 ops) / CPU 3% (5 ops) of 690 ops|compile=168ms|load=8725.4ms|first=27.9ms|median=21.17ms|p90=21.92ms|min=19.12|max=22.15|peak=46MB|delta=0MB|thermal=nominal->nominal|iPhone13,4 iOS 27.2.1
BENCH|DepthCand-HKM26.1.4-da3s-448x252-int8|448x252|units=all|split=ANE 97% (685 ops) / CPU 3% (5 ops) of 690 ops|compile=188ms|load=9665.0ms|first=26.1ms|median=19.50ms|p90=20.80ms|min=18.48|max=20.92|peak=44MB|delta=2MB|thermal=nominal->nominal|iPhone13,4 iOS 27.2.1
BENCH|DepthCand-HKM26.1.4-da3s-448x252-int8all|448x252|units=all|split=ANE 97% (685 ops) / CPU 3% (5 ops) of 690 ops|compile=206ms|load=9768.0ms|first=21.6ms|median=18.44ms|p90=20.01ms|min=17.24|max=20.12|peak=43MB|delta=2MB|thermal=nominal->nominal|iPhone13,4 iOS 27.2.1
BENCH|DepthCand-HKM26.1.4-da3s-518x294-fp16|518x294|units=all|split=ANE 97% (685 ops) / CPU 3% (5 ops) of 690 ops|compile=183ms|load=9875.9ms|first=35.2ms|median=31.34ms|p90=32.25ms|min=30.48|max=33.04|peak=43MB|delta=4MB|thermal=nominal->nominal|iPhone13,4 iOS 27.2.1
BENCH|DepthCand-HKM26.1.4-da3s-518x294-int8|518x294|units=all|split=ANE 97% (685 ops) / CPU 3% (5 ops) of 690 ops|compile=184ms|load=11008.2ms|first=33.1ms|median=33.56ms|p90=34.56ms|min=30.97|max=35.32|peak=45MB|delta=6MB|thermal=nominal->nominal|iPhone13,4 iOS 27.2.1
BENCH|DepthCand-HKM26.1.4-da3s-518x294-int8all|518x294|units=all|split=ANE 97% (685 ops) / CPU 3% (5 ops) of 690 ops|compile=225ms|load=10912.2ms|first=33.3ms|median=31.12ms|p90=31.83ms|min=29.79|max=32.30|peak=44MB|delta=2MB|thermal=nominal->nominal|iPhone13,4 iOS 27.2.1
BENCH|DepthCand-HKM26.1.4-da3s-252x448-fp16|252x448|units=all|split=ANE 97% (685 ops) / CPU 3% (5 ops) of 690 ops|compile=178ms|load=9020.3ms|first=24.9ms|median=20.82ms|p90=22.21ms|min=19.95|max=22.37|peak=42MB|delta=3MB|thermal=nominal->nominal|iPhone13,4 iOS 27.2.1
BENCH|DepthCand-HKM26.1.4-da3s-252x448-int8|252x448|units=all|split=ANE 97% (685 ops) / CPU 3% (5 ops) of 690 ops|compile=187ms|load=9867.0ms|first=24.4ms|median=20.65ms|p90=22.02ms|min=20.11|max=22.09|peak=42MB|delta=3MB|thermal=nominal->nominal|iPhone13,4 iOS 27.2.1
BENCH|DepthCand-HKM26.1.4-da3s-252x448-int8all|252x448|units=all|split=ANE 97% (685 ops) / CPU 3% (5 ops) of 690 ops|compile=197ms|load=10072.5ms|first=21.6ms|median=20.43ms|p90=22.03ms|min=18.76|max=23.60|peak=42MB|delta=3MB|thermal=fair->fair|iPhone13,4 iOS 27.2.1
```

---

## Open concerns raised by the user after the run (2026-12-21)

### 1. The candidates were not timed at production resolution
Production input is **1280x736 landscape / 736x1280 portrait** (`common/docs/iphone-recording.md`; the v26.4.2 student was
timed there: 33.6 ms for seg + depth). The candidates were timed at their **export shapes**, at most 640x352 (zip10, zip15,
fastvit), 512x288 (zip20) and 518x294 (DA3-S). The benchmark could not do otherwise: the input shapes are fixed inside each
package when the rig exports it (HackEye-Models HKM26.1). Enumerated packages accept only their two shapes and DA3-S only
one, and Core ML rejects any other size. The prompt also asked for exactly the manifest shapes.
No document gives the reason for the choice (not the plan, `manifest.json` or `export_report.json`). 640x352 looks like
1280x736 halved and rounded to a multiple of 32 (an exact half would be 640x368), i.e. a "depth at half resolution" design.
This is a guess, to be confirmed by the HKM26.1 D4 owner.

**So the table above is depth-only latency at about half resolution, not the cost at the production input.** Extrapolation
to 1280x736 (about 4x the pixels; **not measured**):
- CNNs scale roughly with the pixel count, so zip15 would be about 30-50 ms under `.all` and fail the budget. zip10 and
  fastvit might stay near or under 25 ms with `.cpuAndNeuralEngine`.
- DA3-S: attention grows with the square of the token count, so it would be far over budget.

### 2. Unknown accuracy loss from running depth at half resolution
**Not measured anywhere yet.** These packages are untrained, so their output says nothing about depth quality at any
resolution, and the Mac parity only checks Core ML against PyTorch. No experiment in the repo compares depth accuracy
against input resolution. The RnD 544p-736p race (`RnD/docs/DECISIONS.md`, "Inference-resolution selector") compared
segmentation only.

Context (facts):

| Model | Input | Pixels | Depth output |
|---|---|---|---|
| DA2-S (the Lab's depth today, phone reference) | 518x392 | 203k | — |
| Candidates, largest | 640x352 | 225k | zip 320x176 (stride 2) · fastvit 160x88 · DA3-S 148x84 / 128x72 |
| v26.4.2 student | 1280x736 | 942k | 320x184 |

- The depth the Lab uses today already runs on fewer pixels than the candidates' largest input.
- zip's depth map at 640x352 is almost the student's output grid at 1280x736. fastvit and DA3-S output 2-2.5x coarser.

What would be lost in principle (reasoning, not measured): **thin and distant objects**. With the iPhone wide camera
(fx about 900 px at 1280 width), a 10 cm pole at 15 m is about 6 px wide at 1280, 3 px at 640 and about 1.5 px on zip's
320 output, so its depth blurs into the background. **Object edges** are also affected, since depth is sampled under
1280x736 seg masks. The near-field ground and large surfaces (walls, cars, people within about 10 m) should change little.

### 3. How to settle it (HackEye-Models / RnD side, not this repo)
1. **Proxy now, before training:** run DA2 or the v26.4.2 student at 640x352 and at 1280x736 on the same recorded iPhone
   frames against the recording's LiDAR (`.lidar.bin`). Report AbsRel binned by distance (0-5 / 5-10 / 10-20 m), plus a
   thin-object slice (poles, signs, kerbs by seg class).
2. **After training a candidate:** the same evaluation for the candidate at both resolutions.
3. **If the loss is large:** the rig re-exports the candidates at 1280x736 / 736x1280 (or whatever D4 decides) into
   `Apple/HackEyeBenchmarks/DepthCandidates/`. `testDepthCandidateTimings` reruns them without code changes. For the
   `.all` vs `.cpuAndNeuralEngine` finding to carry over, use `.cpuAndNeuralEngine` for the CNNs or move the `cond` /
   normalisation ops onto the ANE.
4. **If the loss is small:** the half-resolution numbers above stand, and zip15 or fastvit pass the budget with a wide
   margin.

### 4. Where results go (answered)
There is no dedicated results folder. RnD puts `<plan>-results.md` next to its plan, and the Apple plans README says
results go into `docs/DECISIONS.md`. The user chose to keep this report in `Apple/memory/` as it is (2026-12-21).


---

## Run 2 (HKM26.1.5, trained FastViT)

Run 2026-12-21 (afternoon) on BruProMax: iPhone 12 Pro Max (iPhone13,4, A14), iOS 27.2.1, wired. Same branch, same
tests, no Swift change. Plan: `docs/plans/HKA26.1-d4-timing.md` "Run 2".
Packages: the 6 `Depth-HKM26.1.5-fastvit-<W>x<H>-<fp16|int8>.mlpackage` (trained FastViT-S12 + FPN, ANE-clean rewrite,
each enumerating landscape + portrait). Passes: `testDepthCandidateTimings` twice (run A, run B), then
`testDepthCandidateTimingsCPUAndANE` once. Every package has ops off the ANE, so the CPU+ANE pass covered all 6.
Thermal state nominal at the start and end of every package in all three passes (0 s waits).

Changes needed:
- `HackEye.xcodeproj/project.pbxproj`: the benchmark target's exclusion list was swapped to the 11 run-2 files (6
  packages, 3 refs, 2 JSON). Otherwise Xcode would compile the new packages into the test bundle. The bundle is 26 MB as
  before.
- Phone: `devicectl` has no delete, and `copy to` merges into the existing folder. So the 25 run-1 `DepthCand-HKM26.1.4-*`
  packages, their refs and run 1's `MAC_PROMPT.txt` are still in `Documents/DepthCandidates` (about 670 MB). They were not
  timed: the test only runs what the (overwritten) `manifest.json` lists, and there is no `only.txt`. Removing them needs
  an app reinstall, which would also wipe the walk recordings in `Documents/.Trash`, so they were left alone.

### Timings (run A, `.all`; CPU+ANE columns from the third pass)
Budget: median <= 25 ms and p90 <= 30 ms. "vs run 1" = this median divided by run 1's untrained FastViT 640x352 median
of the same precision and orientation (fp16 7.04 / 8.32 ms, int8 7.83 / 8.68 ms).

| Package | Precision | Shape (WxH) | Params M | GMACs | Planned split (.all) | Median ms | p90 ms | min / max | CPU+ANE median / p90 | Load ms | First pred ms | Compile ms | Peak / delta MB | Budget .all | Budget CPU+ANE | vs run 1 640x352 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| fastvit-640x352-fp16 | fp16 | 640x352 | 8.68 | 8.45 | ANE 118 ops / GPU 4 ops of 122 ops (cost n/a) | 8.15 | 8.57 | 5.80 / 8.97 | 5.18 / 5.39 | 344 | 414.3 | 160 | 53 / +15 | PASS | PASS | 1.16x |
| fastvit-640x352-fp16 | fp16 | 352x640 | 8.68 | 8.45 | ANE 118 ops / GPU 4 ops of 122 ops (cost n/a) | 8.03 | 8.55 | 5.86 / 8.83 | 5.01 / 5.07 | 344 | 1517.1 | 160 | 53 / +15 | PASS | PASS | 0.97x |
| fastvit-640x352-int8 | int8 | 640x352 | 8.68 | 8.45 | ANE 118 ops / GPU 4 ops of 122 ops (cost n/a) | 8.95 | 12.07 | 6.40 / 12.54 | 5.47 / 5.74 | 401 | 31.5 | 111 | 79 / +11 | PASS | PASS | 1.14x |
| fastvit-640x352-int8 | int8 | 352x640 | 8.68 | 8.45 | ANE 118 ops / GPU 4 ops of 122 ops (cost n/a) | 8.63 | 12.46 | 6.06 / 13.65 | 5.43 / 5.53 | 401 | 1478.3 | 111 | 79 / +11 | PASS | PASS | 0.99x |
| fastvit-960x544-fp16 | fp16 | 960x544 | 8.68 | 19.58 | ANE 118 ops / GPU 4 ops of 122 ops (cost n/a) | 17.95 | 20.46 | 13.94 / 22.57 | 12.29 / 12.63 | 332 | 53.8 | 96 | 74 / +25 | PASS | PASS | 2.55x |
| fastvit-960x544-fp16 | fp16 | 544x960 | 8.68 | 19.58 | ANE 118 ops / GPU 4 ops of 122 ops (cost n/a) | 18.31 | 20.11 | 13.61 / 20.90 | 12.84 / 13.15 | 332 | 1712.3 | 96 | 74 / +25 | PASS | PASS | 2.20x |
| fastvit-960x544-int8 | int8 | 960x544 | 8.68 | 19.58 | ANE 118 ops / GPU 4 ops of 122 ops (cost n/a) | 17.65 | 20.00 | 14.20 / 21.22 | 12.40 / 12.81 | 399 | 43.2 | 110 | 65 / +19 | PASS | PASS | 2.25x |
| fastvit-960x544-int8 | int8 | 544x960 | 8.68 | 19.58 | ANE 118 ops / GPU 4 ops of 122 ops (cost n/a) | 17.46 | 19.76 | 13.62 / 21.10 | 12.80 / 13.20 | 399 | 1704.0 | 110 | 67 / +21 | PASS | PASS | 2.01x |
| fastvit-1280x736-fp16 | fp16 | 1280x736 | 8.68 | 35.31 | ANE 118 ops / GPU 4 ops of 122 ops (cost n/a) | 24.47 | 25.58 | 23.94 / 27.83 | 23.35 / 24.70 | 330 | 76.8 | 94 | 103 / +48 | PASS | PASS | 3.48x |
| fastvit-1280x736-fp16 | fp16 | 736x1280 | 8.68 | 35.31 | ANE 118 ops / GPU 4 ops of 122 ops (cost n/a) | 24.27 | 26.94 | 22.98 / 27.86 | 23.79 / 24.05 | 330 | 1877.6 | 94 | 103 / +48 | PASS | PASS | 2.92x |
| fastvit-1280x736-int8 | int8 | 1280x736 | 8.68 | 35.31 | ANE 118 ops / GPU 4 ops of 122 ops (cost n/a) | 24.49 | 26.28 | 22.01 / 28.76 | 23.40 / 24.65 | 399 | 58.6 | 103 | 92 / +46 | PASS | PASS | 3.13x |
| fastvit-1280x736-int8 | int8 | 736x1280 | 8.68 | 35.31 | ANE 118 ops / GPU 4 ops of 122 ops (cost n/a) | 24.57 | 25.10 | 23.37 / 26.24 | 23.84 / 24.08 | 399 | 1801.4 | 103 | 92 / +46 | PASS | PASS | 2.83x |

- No cost estimates (enumerated shapes, as in run 1): the split is op counts.
- First prediction at the portrait shape under `.all`: 1.5-1.9 s (ANE re-plan on shape switch, as in run 1). Under
  `.cpuAndNeuralEngine` it is 7-28 ms.
- Compute scales with the pixel count: 640 -> 960 -> 1280 is 1 : 2.3 : 4.2 in GMACs and about 1 : 2.2 : 3.0 in `.all`
  median.

### Second run (spread)
| Package | Shape | Run A median / p90 | Run B median / p90 | Delta median | Run B thermal | Run B budget |
|---|---|---|---|---|---|---|
| fastvit-640x352-fp16 | 640x352 | 8.15 / 8.57 | 8.21 / 8.77 | +0.05 | nominal -> nominal | PASS |
| fastvit-640x352-fp16 | 352x640 | 8.03 / 8.55 | 8.10 / 8.43 | +0.07 | nominal -> nominal | PASS |
| fastvit-640x352-int8 | 640x352 | 8.95 / 12.07 | 8.20 / 9.13 | -0.75 | nominal -> nominal | PASS |
| fastvit-640x352-int8 | 352x640 | 8.63 / 12.46 | 8.14 / 11.27 | -0.49 | nominal -> nominal | PASS |
| fastvit-960x544-fp16 | 960x544 | 17.95 / 20.46 | 17.61 / 19.52 | -0.34 | nominal -> nominal | PASS |
| fastvit-960x544-fp16 | 544x960 | 18.31 / 20.11 | 17.64 / 19.69 | -0.68 | nominal -> nominal | PASS |
| fastvit-960x544-int8 | 960x544 | 17.65 / 20.00 | 17.69 / 20.04 | +0.04 | nominal -> nominal | PASS |
| fastvit-960x544-int8 | 544x960 | 17.46 / 19.76 | 18.07 / 20.30 | +0.61 | nominal -> nominal | PASS |
| fastvit-1280x736-fp16 | 1280x736 | 24.47 / 25.58 | 24.62 / 27.21 | +0.15 | nominal -> nominal | PASS |
| fastvit-1280x736-fp16 | 736x1280 | 24.27 / 26.94 | 23.78 / 25.62 | -0.49 | nominal -> nominal | PASS |
| fastvit-1280x736-int8 | 1280x736 | 24.49 / 26.28 | 23.63 / 26.01 | -0.86 | nominal -> nominal | PASS |
| fastvit-1280x736-int8 | 736x1280 | 24.57 / 25.10 | 24.14 / 25.96 | -0.43 | nominal -> nominal | PASS |

Run-to-run medians move by at most +-0.9 ms. The verdict is the same in both runs. The worst p90 at 1280x736 is 27.21 ms
(run B).

### `.cpuAndNeuralEngine`
| Package | Shape | Planned split | Median ms | p90 ms | min / max | First pred ms | .all median (run A) | Speed-up | Budget |
|---|---|---|---|---|---|---|---|---|---|
| fastvit-640x352-fp16 | 640x352 | ANE 118 ops / CPU 4 ops of 122 ops (cost n/a) | 5.18 | 5.39 | 4.90 / 6.44 | 11.6 | 8.15 | 36 % | PASS |
| fastvit-640x352-fp16 | 352x640 | ANE 118 ops / CPU 4 ops of 122 ops (cost n/a) | 5.01 | 5.07 | 4.94 / 5.58 | 6.6 | 8.03 | 38 % | PASS |
| fastvit-640x352-int8 | 640x352 | ANE 118 ops / CPU 4 ops of 122 ops (cost n/a) | 5.47 | 5.74 | 4.99 / 6.12 | 9.3 | 8.95 | 39 % | PASS |
| fastvit-640x352-int8 | 352x640 | ANE 118 ops / CPU 4 ops of 122 ops (cost n/a) | 5.43 | 5.53 | 5.22 / 6.00 | 7.2 | 8.63 | 37 % | PASS |
| fastvit-960x544-fp16 | 960x544 | ANE 118 ops / CPU 4 ops of 122 ops (cost n/a) | 12.29 | 12.63 | 11.88 / 13.75 | 26.0 | 17.95 | 32 % | PASS |
| fastvit-960x544-fp16 | 544x960 | ANE 118 ops / CPU 4 ops of 122 ops (cost n/a) | 12.84 | 13.15 | 12.45 / 13.88 | 16.7 | 18.31 | 30 % | PASS |
| fastvit-960x544-int8 | 960x544 | ANE 118 ops / CPU 4 ops of 122 ops (cost n/a) | 12.40 | 12.81 | 11.71 / 13.52 | 27.4 | 17.65 | 30 % | PASS |
| fastvit-960x544-int8 | 544x960 | ANE 118 ops / CPU 4 ops of 122 ops (cost n/a) | 12.80 | 13.20 | 12.26 / 13.74 | 15.3 | 17.46 | 27 % | PASS |
| fastvit-1280x736-fp16 | 1280x736 | ANE 118 ops / CPU 4 ops of 122 ops (cost n/a) | 23.35 | 24.70 | 22.40 / 27.15 | 46.6 | 24.47 | 5 % | PASS |
| fastvit-1280x736-fp16 | 736x1280 | ANE 118 ops / CPU 4 ops of 122 ops (cost n/a) | 23.79 | 24.05 | 23.20 / 25.46 | 27.7 | 24.27 | 2 % | PASS |
| fastvit-1280x736-int8 | 1280x736 | ANE 118 ops / CPU 4 ops of 122 ops (cost n/a) | 23.40 | 24.65 | 22.52 / 25.85 | 43.3 | 24.49 | 4 % | PASS |
| fastvit-1280x736-int8 | 736x1280 | ANE 118 ops / CPU 4 ops of 122 ops (cost n/a) | 23.84 | 24.08 | 23.16 / 25.13 | 28.4 | 24.57 | 3 % | PASS |

The 4 off-ANE ops move from the GPU to the CPU. At 640x352 and 960x544 this saves 27-39 % (about 3 and 5.5 ms), as in
run 1. At 1280x736 it saves only 2-5 % (0.5-1.1 ms), but the spread tightens (p90 24.05-24.70 against 25.10-26.94 ms).

### Ops off the ANE: before / after the rewrite (`.all` plan; identical in all 6 packages and both runs)
| | Run 1 (untrained FastViT, HKM26.1.4) | Run 2 (HKM26.1.5, ANE-clean) |
|---|---|---|
| On the GPU | `linear` (cond), `sub`, `mul` x2 (image normalisation / cond), `cast` (5 ops) | `add`, `reshape`, `conv`, `cast` (4 ops) |
| Under `.cpuAndNeuralEngine` | the same ops on the CPU (3 + 1 to ANE) | the same 4 ops on the CPU |

What the plan asked:
- cond `linear`: **gone** (no `linear` in the plan any more).
- image `sub` / `mul`: **gone**. The 3 FiLM `mul` are on the ANE.
- `add` on the image (ImageType per-channel mean bias): **GPU** under `.all`, CPU under `.cpuAndNeuralEngine`.
- `cast` of `cond` (fp32 -> fp16): **GPU** / CPU.
- Also off the ANE: the `reshape` of `cond` and one `conv`, GPU / CPU. MLComputePlan reports op types only (no
  names). Since the `reshape` and `cast` of `cond` are also off the ANE, this `conv` is most likely the first 1x1 conv of
  the `cond` path on its [1,4]-sized tensor (inference, not verified).
- **So the GPU round trip is not gone.** It now comes from the image `add` and the small `cond` path. Fixing it on the
  export side would mean: fold the mean bias into the first conv's bias (no separate `add`), feed `cond` as fp16 or
  broadcast it inside the conv graph, and avoid a 1x1 conv on a 1x1-spatial tensor. Until then, `.cpuAndNeuralEngine`
  removes it at no measured cost.

### Core ML parity (Mac, CPU_ONLY, coremltools 9.0; ref = real street frame, trained weights, first shape of the package)
| Package | Precision | Ref image (HxW) | Output | Expected (out_wh) | Shape OK | cond0 median / max rel err | cond1 median / max rel err | Flag |
|---|---|---|---|---|---|---|---|---|
| fastvit-640x352-fp16 | fp16 | 352x640 | [1, 1, 88, 160] | [1, 1, 88, 160] | yes | 0.22 % / 1.7 % | 0.13 % / 1.3 % |  |
| fastvit-640x352-int8 | int8 | 352x640 | [1, 1, 88, 160] | [1, 1, 88, 160] | yes | 0.71 % / 7.5 % | 0.46 % / 6.7 % |  |
| fastvit-960x544-fp16 | fp16 | 544x960 | [1, 1, 136, 240] | [1, 1, 136, 240] | yes | 0.35 % / 1.7 % | 0.32 % / 1.5 % |  |
| fastvit-960x544-int8 | int8 | 544x960 | [1, 1, 136, 240] | [1, 1, 136, 240] | yes | 0.61 % / 13.7 % | 0.62 % / 14.0 % |  |
| fastvit-1280x736-fp16 | fp16 | 736x1280 | [1, 1, 184, 320] | [1, 1, 184, 320] | yes | 0.20 % / 1.9 % | 0.26 % / 1.5 % |  |
| fastvit-1280x736-int8 | int8 | 736x1280 | [1, 1, 184, 320] | [1, 1, 184, 320] | yes | 0.80 % / 7.8 % | 0.97 % / 8.6 % |  |

- fp16 median 0.13-0.35 % (< 1 % expected; none above 3 %). int8 median 0.46-0.97 % (simulated 0.5-0.9 %; 1280x736 cond1
  is 0.97 %). All output shapes match `out_wh`.
- Portrait shapes (random uint8 image, cond zeros): all 6 packages load and predict at both enumerated shapes, with
  finite output and the expected shape: 640x352 / 352x640 -> 88x160 / 160x88, 960x544 / 544x960 -> 136x240 / 240x136,
  1280x736 / 736x1280 -> 184x320 / 320x184.

### Errors (verbatim)
No compile, load or prediction failure (0 test failures in 3 passes). The only Core ML messages are the same 4 lines as
run 1's enumerated packages, 42x each:
`[e5rt] E5RT encountered an STL exception. msg = tensor_buffer has known strides while the model has FlexibleShapeInfo. Strides must be unknown on all dimensions..`
`[coreml] E5RT: tensor_buffer has known strides while the model has FlexibleShapeInfo. Strides must be unknown on all dimensions. (11)`
`[espresso] Type of image in function main's I/O contains unknown strides. Using unknown strides for MIL tensor buffers with unknown shapes is not recommended in E5ML. Please use row_alignment_in_bytes property instead.` (same line for `depth`)
No ANE helper errors this time.

### Summary
- **`.all`:** every resolution passes, including production 1280x736 / 736x1280, but only just: median 23.6-24.6 ms
  (limit 25), p90 25.1-27.2 ms (limit 30). 960x544 (17.5-18.3 / 19.5-20.5 ms) and 640x352 (8.0-9.0 ms) pass with margin.
- **`.cpuAndNeuralEngine`:** every resolution passes. 1280x736 at 23.4-23.8 / 24.1-24.7 ms, 960x544 at 12.3-12.8 ms,
  640x352 at 5.0-5.5 ms.
- **GPU round trip: not gone.** The cond `linear` and the image `sub` / `mul` are gone, but the image `add`, the cond
  `cast` / `reshape` and one small `conv` are still planned on the GPU under `.all`. It costs about 3-5.5 ms at 640 / 960,
  but under 1.1 ms at 1280x736.

Raw JSON: `/tmp/d4_results/{r2a,r2b,r2cpuane}/` on the Mac (the newest `timings_depth_candidates*.json` in each).

### BENCH| lines (run A)
```
BENCH|Depth-HKM26.1.5-fastvit-640x352-fp16|640x352|units=all|split=ANE 118 ops / GPU 4 ops of 122 ops (cost n/a)|compile=160ms|load=343.9ms|first=414.3ms|median=8.15ms|p90=8.57ms|min=5.80|max=8.97|peak=53MB|delta=15MB|thermal=nominal->nominal|iPhone13,4 iOS 27.2.1
BENCH|Depth-HKM26.1.5-fastvit-640x352-fp16|352x640|units=all|split=ANE 118 ops / GPU 4 ops of 122 ops (cost n/a)|compile=160ms|load=343.9ms|first=1517.1ms|median=8.03ms|p90=8.55ms|min=5.86|max=8.83|peak=53MB|delta=15MB|thermal=nominal->nominal|iPhone13,4 iOS 27.2.1
BENCH|Depth-HKM26.1.5-fastvit-640x352-int8|640x352|units=all|split=ANE 118 ops / GPU 4 ops of 122 ops (cost n/a)|compile=111ms|load=400.6ms|first=31.5ms|median=8.95ms|p90=12.07ms|min=6.40|max=12.54|peak=79MB|delta=11MB|thermal=nominal->nominal|iPhone13,4 iOS 27.2.1
BENCH|Depth-HKM26.1.5-fastvit-640x352-int8|352x640|units=all|split=ANE 118 ops / GPU 4 ops of 122 ops (cost n/a)|compile=111ms|load=400.6ms|first=1478.3ms|median=8.63ms|p90=12.46ms|min=6.06|max=13.65|peak=79MB|delta=11MB|thermal=nominal->nominal|iPhone13,4 iOS 27.2.1
BENCH|Depth-HKM26.1.5-fastvit-960x544-fp16|960x544|units=all|split=ANE 118 ops / GPU 4 ops of 122 ops (cost n/a)|compile=96ms|load=332.5ms|first=53.8ms|median=17.95ms|p90=20.46ms|min=13.94|max=22.57|peak=74MB|delta=25MB|thermal=nominal->nominal|iPhone13,4 iOS 27.2.1
BENCH|Depth-HKM26.1.5-fastvit-960x544-fp16|544x960|units=all|split=ANE 118 ops / GPU 4 ops of 122 ops (cost n/a)|compile=96ms|load=332.5ms|first=1712.3ms|median=18.31ms|p90=20.11ms|min=13.61|max=20.90|peak=74MB|delta=25MB|thermal=nominal->nominal|iPhone13,4 iOS 27.2.1
BENCH|Depth-HKM26.1.5-fastvit-960x544-int8|960x544|units=all|split=ANE 118 ops / GPU 4 ops of 122 ops (cost n/a)|compile=110ms|load=399.2ms|first=43.2ms|median=17.65ms|p90=20.00ms|min=14.20|max=21.22|peak=65MB|delta=19MB|thermal=nominal->nominal|iPhone13,4 iOS 27.2.1
BENCH|Depth-HKM26.1.5-fastvit-960x544-int8|544x960|units=all|split=ANE 118 ops / GPU 4 ops of 122 ops (cost n/a)|compile=110ms|load=399.2ms|first=1704.0ms|median=17.46ms|p90=19.76ms|min=13.62|max=21.10|peak=67MB|delta=21MB|thermal=nominal->nominal|iPhone13,4 iOS 27.2.1
BENCH|Depth-HKM26.1.5-fastvit-1280x736-fp16|1280x736|units=all|split=ANE 118 ops / GPU 4 ops of 122 ops (cost n/a)|compile=94ms|load=330.4ms|first=76.8ms|median=24.47ms|p90=25.58ms|min=23.94|max=27.83|peak=103MB|delta=48MB|thermal=nominal->nominal|iPhone13,4 iOS 27.2.1
BENCH|Depth-HKM26.1.5-fastvit-1280x736-fp16|736x1280|units=all|split=ANE 118 ops / GPU 4 ops of 122 ops (cost n/a)|compile=94ms|load=330.4ms|first=1877.6ms|median=24.27ms|p90=26.94ms|min=22.98|max=27.86|peak=103MB|delta=48MB|thermal=nominal->nominal|iPhone13,4 iOS 27.2.1
BENCH|Depth-HKM26.1.5-fastvit-1280x736-int8|1280x736|units=all|split=ANE 118 ops / GPU 4 ops of 122 ops (cost n/a)|compile=103ms|load=399.0ms|first=58.6ms|median=24.49ms|p90=26.28ms|min=22.01|max=28.76|peak=92MB|delta=46MB|thermal=nominal->nominal|iPhone13,4 iOS 27.2.1
BENCH|Depth-HKM26.1.5-fastvit-1280x736-int8|736x1280|units=all|split=ANE 118 ops / GPU 4 ops of 122 ops (cost n/a)|compile=103ms|load=399.0ms|first=1801.4ms|median=24.57ms|p90=25.10ms|min=23.37|max=26.24|peak=92MB|delta=46MB|thermal=nominal->nominal|iPhone13,4 iOS 27.2.1
```
