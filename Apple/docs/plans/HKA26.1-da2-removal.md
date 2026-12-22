# HKA26.1: remove the DA2 reference from HackEyeBenchmarks

Status: prompt ready 2026-12-22, for the user's Xcode session. User decision: DA2 is out, and HKM26.1 is the depth model (HackEye v26.5.21).
The app has no DA2 runtime path; only the benchmark target references it.

## Prompt for Claude Code in Xcode

```
In HackEye (branch HKL26.5, pull first), remove the DA2 depth reference from the benchmark target. DA2 is retired (decision 2026-12-22, HackEye v26.5.21: HKM26.1 is the depth model).

1. Apple/HackEyeBenchmarks/HackEyeBenchmarks.swift:
   - delete the header comment paragraph "DA2 reference: push Apple's DepthAnythingV2SmallF16.mlpackage ...";
   - delete `static let da2Name`;
   - delete the "// MARK: DA2 Small F16 reference" section, including `testDA2Timings()`;
   - remove any helper left unused only because of it (check the build warnings).
   Keep the HKM depth candidate tests and the student tests unchanged.
2. Build the HackEyeBenchmarks target for the iPhone 12 Pro Max with no new warnings, then run `testDepthCandidateTimingsCPUAndANE` once to confirm the target still works.
3. On the device, delete Documents/DepthAnythingV2SmallF16.mlpackage from the HackEye app container if it is there (`xcrun devicectl device info files` / remove), without touching the recordings.
4. Update Apple/memory/a14_depth_candidates.md with one line: "DA2 reference removed 2026-12-22 (retired; HKM26.1 is the depth model)".
5. Commit "HKA26.1: remove the DA2 benchmark reference (DA2 retired)" and push to HKL26.5.
```

## HKM model file (2026-12-22)

The HKM depth model replaces DA2 as a file in the Apple project: `Apple/Models/Workflows/Live/Resources/Depth-HKM26.1.6-fastvit-640x352-int8.mlpackage` (moved there for HKA26.2, so the app target bundles it) (copied from HackEye-Models `models/`, 8.5 MB, 640x352 int8, run with `.cpuAndNeuralEngine`). It is in no target yet (user: file only, no code update); wiring it into the app is a later request.
