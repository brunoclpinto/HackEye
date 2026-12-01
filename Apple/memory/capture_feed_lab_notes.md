# Capture feed: notes for the Lab (iOS side, v26.1.1, 2026-11-30)

The iOS app implements `common/docs/iphone-recording.md` v1 as the **Capture feed** switch on the main menu
(plan `Apple/docs/plans/v26.1.1.md`, decisions `Apple/docs/DECISIONS.md` v26.1.1). Built and unit-tested; the
section 7 device test is pending. Findings from it get added here.

## Where the files are
`Documents/HackEye/<name>/` in the app container (Files app → On My iPhone → HackEye → HackEye), one folder per
recording: `<name>.mov`, `<name>.telemetry.jsonl`, `<name>.lidar.bin` (LiDAR only). Pull from a Mac with
`xcrun devicectl device copy from --device <udid> --domain-type appDataContainer --domain-identifier pt.brulai.HackEye --source Documents/HackEye --destination <dir>`.

## Deviations from spec v1 and choices the Lab should know
- **Recordings are split at every orientation change (user decision, overrides section 1 "never split").** One
  Start..Stop gives a chain of parts; each part is a complete recording (own name with the next counter number,
  own `.mov` / telemetry / `.lidar.bin`) whose pixels are upright in that part's orientation. The header links
  them: `segment: {session: <first part's name>, part: <1-based>, previous: <previous part's name, absent for
  part 1>}`. All parts share the host clock, so they can be stitched; part boundaries are exactly one frame apart
  (no frame lost). The switch happens within a frame of the turn; `orientationChanged` events mark the turn.
- **Rotation is done in software:** the camera stays at its native orientation; each frame is rotated into its
  part's orientation before encoding (`video.rotationAppliedDeg` is that rotation). `K` is the sensor intrinsic
  matrix rotated exactly the same way; it matches the scaled LiDAR calibration to within a pixel.
- **Meta glasses recordings (extension):** name `<Location>-<side>-meta-<NNNN>`; `camera.deviceType = "metaGlasses"`,
  `position = "glasses"`; no LiDAR, no `K`, no exposure. A frame's `t` is the phone's host time when it received
  the frame; the `.mov` uses the same times, so the variable ~7 fps stream keeps its real timing.
  `video.orientation` is left out and `rotationAppliedDeg = 0` (written as delivered). `imu` / `gps` are the
  phone's, not the head's (`mount.notes` says so). Compressed frames are written without transcoding.
- **Other iPhone lenses:** Ultra Wide and Telephoto record too (`builtInUltraWideCamera` / `builtInTelephotoCamera`),
  without LiDAR. LiDAR is always on for the Wide camera of a LiDAR iPhone (user: "always included when lidar is
  present"), so there is no `Record LiDAR` toggle.
- **Orientation:** names follow `UIDeviceOrientation` (`landscapeLeft` = top of the phone to the left, the back
  camera's native sensor orientation, `rotationAppliedDeg = 0`). `portraitUpsideDown` (270) can also occur.
- **LiDAR confidence:** AVFoundation gives no per-pixel confidence for `builtInLiDARDepthCamera`, so every record has
  `hasConfidence = 0`. Every 2nd synchronised depth frame is written (about 15 Hz at 30 fps video).
- **LiDAR calibration:** `calibration.extrinsicToVideo` is the depth data's `extrinsicMatrix` as 3 rows of 4.
  The header's `camera.lensCalibration` comes from the first depth frame's `cameraCalibrationData`
  (null on non-LiDAR lenses).
- **Telemetry extras:** `lensCalibration` also has `inverseLensDistortionLookupTable`, `extrinsicMatrix` and
  `pixelSizeMm`; `frame.lensPos` is `AVCaptureDevice.lensPosition` at delivery.
- **Drops:** `drop` reasons are `frameWasLate`, `outOfBuffers`, `discontinuity` (capture) and `writerNotReady`,
  `writerFailed` (encoder).
- **Clocks:** `clocks.*` is `host` when the first video frame / latest motion sample / first depth map is within 1 s
  of the host clock at that moment, else `unknown`; `checkedOnDevice` is always true.
- **Ending:** Stop, leaving the camera screen, losing the camera or the app going to the background ends the
  recording (no background capture). The `.mov` is written in 2 s fragments, so a crash keeps a readable file.
- **Spec section 8:** `DebugFrameSaver` was removed in v26.1 at the user's request; recordings replace it.

## LiDAR formats on the iPhone 12 Pro Max (iPhone13,4, iOS 27.2.1), 2026-11-30
`builtInLiDARDepthCamera` formats with depth (each in 420v / 420f, some also x420 10-bit; depth always offered as
hdis / fdis / hdep / fdep = Float16 / Float32 disparity and depth):

| Video | fps | Depth |
|---|---|---|
| 640x480 | 1–60 | 320x240 |
| 1280x720 | 1–30 and 1–60 | 320x180 |
| 1440x1080 | 1–60 | 320x240 |
| 1920x1080 | 1–30 and 1–60 | 320x180 |
| 1920x1440 | 1–60 | 320x240 |
| 3840x2160 | 1–30 and 1–60 | 320x180 |
| 4032x3024 | 1–30 | 320x240 |

The app picks the largest 16:9 format with 30 fps: **3840x2160 420f, depth 320x180 `hdep` (DepthFloat16)**.
So a LiDAR recording is 4K 16:9 with 320x180 depth (180x320 when portrait); 4:3 (4032x3024 / 320x240) is not needed.

## Device test results (iPhone 12 Pro Max, indoor, 2026-11-30)
- One 40 s recording turned through 0° / 90° / 180° / 270°: 4 parts, 1488 frames, 0 drops, part boundaries
  33 ms apart, all upright, depth aligned with the video, `K` = LiDAR calibration scaled.
- Earlier single-orientation recordings: frame lines = `.mov` frames, 30 fps, imu 99.5 Hz with heading, 2–6 gps
  fixes indoors (hAcc 8–16 m), LiDAR 15 Hz (every 2nd depth frame), clocks all `host`.

## Pending device checks (spec section 7)
- Outdoors: gps quality on a walk; heat and file size on a long recording (about 300 MB/min at 4K).
- Ultra Wide / Telephoto and Meta glasses recordings.
