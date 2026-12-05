# A14 benchmark: Student-HackEye26.4-48-736-int8 (v26.4.2)

Run 2026-11-29 on BruProMax: iPhone 12 Pro Max (iPhone13,4, A14), iOS 27.2.1, wired, thermal state nominal throughout.
Target `HackEyeBenchmarks` (XCTest, hosted by HackEye.app, benchmark-only, not wired into the pipeline).

## Timings
`computeUnits = .all`, 10 warm-up + 50 timed predictions per shape, BGRA input from the app's `ImageLetterboxer` path.

| Model | Shape (WxH) | Compute units (planned split) | Median ms | p90 ms | Peak mem (footprint / delta) |
|---|---|---|---|---|---|
| Student INT8 (seg + depth) | 1280x736 | .all: ANE 96% / GPU 4% (210 + 2 of 212 ops) | 33.59 | 34.02 | 98 MB / +64 MB |
| Student INT8 (seg + depth) | 736x1280 | .all: ANE 96% / GPU 4% (210 + 2 of 212 ops) | 35.71 | 36.06 | 99 MB / +65 MB |
| yolo26s-sem INT8 (app, seg only) | 512x896 | .all: ANE 88% / CPU 12% (162 + 3 of 165 ops) | 4.67 | 4.95 | 48 MB / +12 MB |
| DA2 Small F16 (depth only) | 518x392 | .all: ANE 98% / CPU 2% (763 + 1 of 764 ops) | 29.57 | 29.79 | 42 MB / +6 MB |

Other numbers:
- Student: load 2521 ms (first load, includes on-device ANE compile). First prediction 169.6 ms at 1280x736 and 64.0 ms at 736x1280 (shape switch). min/max 31.67/35.94 and 35.02/36.84 ms.
- App seg: load 919 ms, first prediction 10.4 ms.
- DA2: compiled on device in 209 ms, load 57 ms, first prediction 43.1 ms.
- Compared with what it replaces: the student takes 33.6 ms where app seg + DA2 take 4.7 + 29.6 = 34.2 ms, at a higher input resolution.

## Load / compile errors
None. The Xcode build (`coremlc compile`, iOS 26.0 target) and every device load succeeded. The student logs this
espresso message on each load (informational, not an error), verbatim:
`[espresso] Type of image in function main's I/O contains unknown strides. Using unknown strides for MIL tensor buffers with unknown shapes is not recommended in E5ML. Please use row_alignment_in_bytes property instead.`
(the same line repeats for `seg` and `depth`)

## Caveats
- The compute split comes from `MLComputePlan` (preferred device per op, weighted by estimated cost), not from Xcode's Performance tab GUI. The plan reflects the default 1280x736 shape.
- Peak memory is the process `phys_footprint`; memory resident on the Neural Engine is under-counted (DA2's +6 MB is clearly below its 48 MB of weights).
- Single run, phone plugged in.

## Real-frame sanity
PENDING. The first attempt captured a fully black frame (camera covered: phone lying face-up, portrait, 736x1280 path),
so its seg output (98% "ego-vehicle") and depth (flat 1.44 m) say nothing about the model. The test's 0.3-30 m
depth check passed anyway, so that bound is too loose to catch a covered lens.

---

## Status and how to resume (saved 2026-11-29)

### Done
- Steps 1-4 and 6 of the original request: compile check, student timings at both shapes, app seg model timings, DA2
  reference timings, and the report above.
- Step 5 (real-frame sanity) is **not done**, see above.

### Decision: run the sanity check on recorded footage, not live
The user will record live street footage with the HackEye app, in both portrait and landscape. Running the test during
that recording was ruled out because:
- the test runs inside HackEye.app and opens its own `AVCaptureSession`, which would take the camera from the app's
  recording;
- XCTest needs the phone tethered to the Mac (cable or wireless debugging), which isn't possible on the street;
- running the model at the same time loads the ANE and heats the phone, which can drop recording frames.

Plan agreed: after the recording, pull a few portrait and landscape frames and feed them through the same letterbox ->
student -> seg argmax / lower-centre depth path. The user said "not yet" to implementing this; **wait for their go-ahead
before building it.**

### Next steps when picked up
1. Add a frame-from-file mode to `testStudentRealFrameSanity` (benchmark target only; keep the live-camera mode).
   Source frames: DevDebug builds save every camera frame at full resolution as
   `Documents/HackEye/Session_<timestamp>/frame_NNNNNN.heic` (`Models/Helpers/SaveMov.swift`, `DebugFrameSaver`).
   Pull with `xcrun devicectl device copy from --device 00008101-000478EC1AF9001E --domain-type appDataContainer
   --domain-identifier pt.brulai.HackEye --source Documents/HackEye --destination <dir>`, then push the chosen
   frames back into `Documents/HackEyeBenchmarks/frames/` (or wherever the new mode reads from).
2. Landscape frames: the app hard-codes `connection.videoRotationAngle = 90` (`Cameras/iPhone/Camera.iphone.swift`),
   so footage shot with the phone in landscape is saved sideways. The file mode must rotate those upright to test
   1280x736, unless the recording build handles orientation. Ask the user which.
3. Make the check fail on degenerate input: reject a near-black / low-variance frame, and require spatial variation
   in depth (the black frame gave a constant 1.44 m and still passed).
4. Run it on device, look at `sanity_input.png` / `sanity_seg_overlay.png` / `sanity_depth.png`, then replace the
   "Real-frame sanity" section above with the result.

### Open questions for the user
- IMU + GPS recording: there is no CoreMotion / CoreLocation code on branch `26.4.mltest`, so the recording must come
  from another build or branch. Which one, and does it also save `DebugFrameSaver` HEIC frames?
- Does that build save landscape frames upright (see step 2)?

### Current state of the work (nothing committed, branch `26.4.mltest`)
- New `Apple/HackEyeBenchmarks/`: `HackEyeBenchmarks.swift` (4 tests: `testStudentTimings`, `testAppSegModelTimings`,
  `testDA2Timings`, `testStudentRealFrameSanity`) and a copy of `Student-HackEye26.4-48-736-int8.mlpackage`
  (identical weights to `models/`).
- `HackEye.xcodeproj/project.pbxproj`: new `HackEyeBenchmarks` target (iOS 26.0, hosted by HackEye.app, depends on
  HackEye). The dependency was added by a manual edit that mirrors HackEyeTests.
- `HackEye.xcscheme`: `HackEyeBenchmarks` added to the test action (`parallelizable = NO`). The tests skip themselves on
  the simulator.
- This file.

### Environment notes
- Device: BruProMax, iPhone 12 Pro Max (iPhone13,4, A14), iOS 27.2.1, UDID `00008101-000478EC1AF9001E`. Paired with
  this Mac on 2026-11-29; Developer Mode on.
- DA2 package was downloaded to `/tmp/hackeye_da2_download/DepthAnythingV2SmallF16.mlpackage`. `/tmp` may be wiped by a
  reboot; re-download the three files under `DepthAnythingV2SmallF16.mlpackage/` from
  `https://huggingface.co/apple/coreml-depth-anything-v2-small/resolve/main/`. A copy is also in the phone's
  HackEye app `Documents/`; reinstalling the app removes it. Never commit it.
- Raw results pulled from the phone: `/tmp/hackeye_bench_results/` (`timings_*.json`, `sanity*`). Also kept on the
  phone in `Documents/HackEyeBenchmarks/`.
- Running tests: select destination `BruProMax` in Xcode, then run the `HackEyeBenchmarks` tests (HackEye scheme). The
  timing lines are printed with the prefix `BENCH|`.
