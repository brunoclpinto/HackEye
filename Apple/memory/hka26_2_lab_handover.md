# HKA26.2: notes for the Lab (iOS side, 2026-12-27)

The on-device Lab workflow (plan `Apple/docs/plans/HKA26.2.md`, decisions `Apple/docs/DECISIONS.md` HKA26.2) runs live on the iPhone 12 Pro Max (A14). The rule stages are the Lab's v26.5.22 exactly: `events.json` / `hazards.json` match on all 6 parity cases, on the device too. What the Lab should know:

## User decisions that change the contract
- **The phone takes precedence over the Lab for live behaviour** (user, 2026-12-27). The Lab stays the oracle for the replay parity of the shared rule stages; live-only code is built for the phone.
- **Stale in `common/docs/device-parity.md`** (iOS may not edit it; please update):
  - Section on ARKit (line ~136): "ARKit pose is recorded but **not used** by the workflow". That is now false. In ARKit mode the live run takes its **heading** (ARKit yaw, + = right) and **speed** (2 s horizontal chord) from the ARKit pose. Tracking gaps are bridged by the gyro heading. `ego_pose` gets `poseX` / `poseY`. This is not a Lab `poseSource` value: it is live-only (`RunState.arPose`). A Lab replay of an ARKit recording uses the gyro / cadence (legacy) and will differ from what the phone said.
  - S1 front end (INTER_AREA from the decoded frame): the live front end now scales the camera buffer in one hardware pass (`VTPixelTransferSession`, an area-like average with no aliasing on a 1-pixel checkerboard) straight into each model's input. Motion gray is the frame's luma (BT.709), not RGB2GRAY. The letterbox geometry is the Lab's. Contract section 3 already compares the model stages by events only.
- **Full replay (0-450 s corpus): dropped** (user, 2026-12-27); `LiveRunnerTests.fullReplay` stays, skipped.

## Recordings
- **Work resolution (default on, `captureFeed.workResolution`):** the `.mov` long side is 1280 (1280x720 from 4K, 1280x960 / 960x1280 from ARKit 1920x1440), 12 Mbit/s. `video.w/h` is the written size and the per-frame `K` is scaled to it (written pixels). `camera.formatW/H` is still the capture size. The LiDAR file and its calibration keep their own reference sizes. `common/docs/iphone-recording.md` section 2 is updated.
- **Walks of 2026-12-27** (all ARKit 1920x1440 @ 30, chest, full resolution: recorded before the work-resolution change), on the Mac in `~/Movies/HackEye/`. The plan said `~/media/hackeye/iphone/` by SFTP; the user moves them.
  - `Chest-left-iphone-0024`: 6 min, with live guidance;
  - `Chest-right-iphone-0025`: 5 min, without;
  - `Chest-right-iphone-0026`: 10 min, with.
  The `.live.jsonl` holds what the phone said and played; `.timings.jsonl` the per-stage cost.

## Measured on the A14 (walks 0024 / 0026)
- **Analysed fps:** about 6 in the first minute, then 2.2-2.7; thermal "serious" from minute 2-4.
- **Stage p50, 0026:** preprocess (the live series refresh) 114 ms, worldmap_step 83, detection 78, seg 56, depth 16, motion 20 per source frame.
- **Speech:** frame-to-spoken latency 0.42-0.48 s (p50), no phrase skipped.
- **ARKit vs other sensors:**
  - tracking normal on 99.8 % of frames;
  - yaw turns vs the compass 1.5-2.6 deg per 2 s (p50);
  - start-to-end distance within 4-8 % of GPS;
  - speed p50 1.45 vs GPS 1.41 m/s.
- **Live deviations that are unavoidable:** the series are rebuilt from the last 30 s; there is no GPS step length live; a `noCut` continuation is not spoken again. See the plan's X8 log.

## Lab side (2026-12-27)
- Done: `common/docs/device-parity.md` updated (status, §1 inference note, §2 full replay dropped, §5 ARKit pose used live, §6 layout / fixtures / build, new §7 live-only behaviour); `common/docs/iphone-recording.md` ARKit pose note; `RnD/docs/DECISIONS.md` HKA26.2 entry; `RnD/lab/CONTRACTS.md` §9.6 expected differences.
