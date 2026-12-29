# iPhone recording for the HackEye Lab (spec v1, 2026-11-29; platform-neutral spec v2: section 9)

For the Claude Code session that works on `Apple/` in Xcode. This is what the HackEye Lab (the R&D rig in `RnD/`) needs from a walk recorded with the HackEye iOS app, so the footage can be:
- analysed and reviewed in the Lab;
- used to build references (metric camera path, reference depth);
- used to train and test models (the v26.4 perception student: seg + metric depth).

The user asked for it on 2026-11-29: "prepare an md file for xcode claude-agent ... with instructions on what you require for lab with all telemetry and lidar included".

**Owners:** the iOS side implements the recording described here. The Lab side (Linux machine, `RnD/`) writes the importer, a lens profile for iPhone cameras and the checks. Questions or changes: write them in `Apple/memory/` and tell the user. The user relays them, or the two sessions talk through Remote Control when connected.

## 1. One recording = up to six files

| File | Required | What |
|---|---|---|
| `<name>.mov` | yes | The video (section 2). |
| `<name>.telemetry.jsonl` | yes | Header + per-frame data + IMU + GPS + events (section 4). |
| `<name>.lidar.bin` | **optional** | LiDAR depth frames (section 5). A setting in the app turns it on or off; the Lab works with or without it. With ARKit on (section 5) it holds ARKit `sceneDepth`. |
| `<name>.timings.jsonl` | **optional** (HKA26.2); written with every recording since HKA26.3 | Step costs of the live workflow while recording (section 10). |
| `<name>.live.jsonl` | **optional** (HKA26.2); written with every recording since HKA26.3 | Speech and beeps of the live workflow while recording (section 10). |
| `<name>.resources.jsonl` | **optional** (HKA26.3); written with every recording | Memory, CPU, thermal, battery and brightness once a second (section 10). |
| `<name>.stages.jsonl` + `<name>.stages.bin` | **optional** (HKA26.3); written with every recording unless the debug switch is off | The live run's per-stage values for every analysed frame, and the seg and depth grids (section 10). |

- **Name:** `<Location>-<side>-iphone-<NNNN>`, for example `Chest-center-iphone-0001`.
  - `Location` is one of `Chest` / `Head` / `Hand`, and `side` is one of `left` / `center` / `right`, as in the Lab's names (`Chest-left-iphone-0014`).
  - `NNNN` is a counter. The header (4.1) carries the same information and wins if they differ.
- **Never split a recording into chapters.** The three files share one clock (section 3).
- **Hand-over:** the user copies the files (Files app / Finder / `devicectl`, then SFTP) to the Linux machine at `~/media/hackeye/iphone/<name>/`. Keep the files of one recording together. Do not transcode the video.

## 2. Video

- **Container / codec:** `.mov`, HEVC (H.264 is acceptable), SDR (no HDR / Dolby Vision), 8-bit, about 20–40 Mbit/s or the encoder's default quality. Audio not needed; leave it off.
- **Camera:** the **physical** back wide camera, `AVCaptureDevice.DeviceType.builtInWideAngleCamera`. If LiDAR is on, use `builtInLiDARDepthCamera`, which pairs the wide camera with the LiDAR (section 5).
  - **Do not** use a virtual multi-camera device (`builtInDualWideCamera` / `builtInTripleCamera`). Those switch lenses by themselves, and every switch changes the lens geometry mid-walk.
- **Lens geometry must stay fixed for the whole recording:**
  - video stabilisation **off** (`preferredVideoStabilizationMode = .off`): stabilisation crops and warps each frame;
  - zoom factor fixed at 1.0;
  - no lens switching;
  - geometric distortion correction left at the device default, but record its state in the header.
- **Frame rate:** constant 30 fps (lock `activeVideoMinFrameDuration` = `activeVideoMaxFrameDuration` = 1/30). Report dropped frames (4.3), never repeat or interpolate.
- **Resolution:** the largest 16:9 format that supports the chosen device (1920x1080 or 3840x2160), and 4:3 if that is all the LiDAR device offers. The Lab takes any size: its production input is 1280x736 landscape / 736x1280 portrait, resized from the source.
  - **Work resolution (HKA26.2, default on; `captureFeed.workResolution`):** the camera still captures at its format (`camera.formatW/H`), but the `.mov` is written with its long side scaled to 1280 (1280x720 / 720x1280 from 16:9, 1280x960 / 960x1280 from ARKit's 1920x1440), by the hardware scaler, at 12 Mbit/s. `video.w/h` is the written size, and `K` is scaled to it (still written pixels). The LiDAR file and `lensCalibration` / its `calibration` keep their own reference sizes. Turning the setting off writes the full camera size as before.
- **Orientation, important:**
  - Write the pixels **upright as the phone is held**. A walk with the phone vertical is a portrait file (for example 1080x1920); a walk with the phone horizontal is a landscape file. Do not rely on a rotation tag or a `preferredTransform`: the Lab reads width x height and ignores rotation metadata.
  - Today `Cameras/iPhone/Camera.iphone.swift` hard-codes `videoRotationAngle = 90`, so landscape footage would come out sideways. For recording, set the rotation from the phone's orientation **at the start** and keep it fixed for that recording. Record that orientation in the header.
- **Exposure / focus:** auto is fine, but record the values per frame (4.3). If possible, lock focus at infinity (or `.continuousAutoFocus` with a far range restriction): focus breathing changes the field of view slightly.

## 3. One clock

- Every timestamp in the telemetry and LiDAR files is **host time in seconds**: the `CMClockGetHostTimeClock()` / `mach_absolute_time` time base, as a float64.
  - Video sample buffer presentation times from `AVCaptureVideoDataOutput` are on this clock.
  - `CMDeviceMotion.timestamp` and `CMLogItem.timestamp` are seconds since boot on the same mach time base.
  - `AVDepthData` timestamps are on this clock as well.
- Check once that these agree on the device, and write the result in the header (`clocks` in 4.1).
- **`CLLocation.timestamp` is wall-clock time, not host time.** For GPS, write both: the host time at delivery (`t`) and the location's own UTC time (`utc`).
- The header also stores one **(host time, UTC) pair** taken at the same instant at start, so the Lab can map any UTC to host time.
- **The video file's own time 0** (first written frame): write the host time of the first frame written to the `.mov` as `video.firstFrameHostT`. Lab time `t_video = t_host - firstFrameHostT`.

## 4. `<name>.telemetry.jsonl`

UTF-8, **one JSON object per line**, appended while recording (so a crash keeps everything up to the last line). Every line has `"type"`. Flush at least once per second. The order of lines is the order of writing (types interleave).

### 4.1 First line: `header`
```json
{"type": "header", "spec": "hackeye-iphone-recording/1",
 "name": "Chest-center-iphone-0001",
 "device": {"model": "iPhone13,4", "marketing": "iPhone 12 Pro Max", "os": "iOS 27.2.1", "app": "HackEye 1.4 (123)"},
 "start": {"hostT": 123456.789, "utc": "2026-11-30T10:15:00.123Z"},
 "clocks": {"videoPts": "host", "motion": "host", "depth": "host", "checkedOnDevice": true},
 "mount": {"location": "chest", "side": "center", "userHeightM": 1.69, "notes": ""},
 "camera": {"deviceType": "builtInWideAngleCamera", "position": "back", "uniqueID": "...",
            "formatW": 1920, "formatH": 1080, "fieldOfViewDeg": 69.4, "geometricDistortionCorrection": true,
            "stabilization": "off", "zoom": 1.0, "hdr": false, "colorSpace": "sRGB",
            "intrinsicsDelivery": true,
            "lensCalibration": null},
 "video": {"file": "Chest-center-iphone-0001.mov", "codec": "hvc1", "w": 1080, "h": 1920, "fps": 30,
           "orientation": "portrait", "rotationAppliedDeg": 90, "firstFrameHostT": 123456.801},
 "motion": {"rateHz": 100, "referenceFrame": "xMagneticNorthZVertical"},
 "location": {"desiredAccuracy": "bestForNavigation", "activityType": "fitness"},
 "lidar": {"enabled": true, "file": "Chest-center-iphone-0001.lidar.bin"}}
```
- `mount` (v26.5.12, the user answers only things they know): `location` is one of `waist`, `chest`, `eye`, `head`, `hand`; `userHeightM` is the user's height in metres (v26.5.14: the default user height is the `stature.json` value (`common/config/stature.json`, `heightM`) of the device region (ISO 3166-1 alpha-2, e.g. `Locale.current.region`), the `world` value (1.654 m) when the region is unknown; the user can still change it. Gender and step size are not asked (v26.5.14); the step length prior is 0.415 x height; a `mount.sex` / `mount.stepSize` key from an older app is ignored). The Lab reads these as defaults; a step length measured from GPS still overrides the step prior.
- `video.w` / `video.h` are the pixel size **as written** (upright). `orientation` is `portrait` / `landscapeLeft` / `landscapeRight`.
- `camera.fieldOfViewDeg` is `activeFormat.videoFieldOfView` (horizontal, sensor landscape).
- `lensCalibration`: if `AVCameraCalibrationData` is available (it is with the LiDAR depth camera), write `intrinsicMatrix`, `intrinsicMatrixReferenceDimensions`, `lensDistortionCenter` and `lensDistortionLookupTable` (as a list) once here. It is the most useful single item for the Lab, which otherwise has to guess the lens.

### 4.2 `frame`: one line per video frame written to the `.mov`
```json
{"type": "frame", "i": 0, "t": 123456.801, "exposureS": 0.0041, "iso": 64, "lensPos": 0.81,
 "K": [1503.2, 1503.2, 539.6, 959.1]}
```
- `i` is the 0-based index in the `.mov`, and `t` the host time of that frame.
- `exposureS` / `iso` come from the frame's metadata (`kCGImagePropertyExifExposureTime` / ISO in the sample buffer attachments) or from the device at that moment.
- `K` = `[fx, fy, cx, cy]` **in the written (upright) pixel coordinates**, from the `kCMSampleBufferAttachmentKey_CameraIntrinsicMatrix` attachment (enable `isCameraIntrinsicMatrixDeliveryEnabled` on the connection). Leave it out if not available.

### 4.3 `drop`: a frame the encoder or the output dropped
```json
{"type": "drop", "t": 123460.1, "reason": "outOfBuffers"}
```

### 4.4 `imu`: CoreMotion device motion, 100 Hz
```json
{"type": "imu", "t": 123456.81, "acc": [0.01, -0.98, 0.12], "grav": [0.0, -0.99, 0.1],
 "gyro": [0.02, -0.01, 0.30], "q": [0.71, 0.0, 0.0, 0.70], "mag": [12.0, -30.1, -40.2], "headingDeg": 182.4}
```
- From `CMMotionManager.startDeviceMotionUpdates(using: .xMagneticNorthZVertical)` with `deviceMotionUpdateInterval = 0.01` (use `.xArbitraryCorrectedZVertical` if magnetic north is unavailable, and say so in the header).
- **Units and frames as CoreMotion gives them:**
  - `acc` = `userAcceleration` (g, gravity removed);
  - `grav` = `gravity` (g);
  - `gyro` = `rotationRate` (rad/s, bias-corrected);
  - `q` = `attitude.quaternion` `[x, y, z, w]`;
  - `mag` = `magneticField.field` (µT) when the accuracy is not uncalibrated;
  - `headingDeg` = `heading`.
- All vectors are in the device frame: x right, y up, z out of the screen, with the phone in portrait.
- The Lab adds `acc + grav` to get the raw accelerometer (step rhythm / gait check) and uses `gyro` for heading. Do not rotate anything into the camera frame; the Lab does that with `video.orientation`.
- If device motion cannot run at 100 Hz, record the raw `CMAccelerometerData` (g, with gravity) and `CMGyroData` (rad/s) as `{"type": "accl", "t", "v": [x,y,z]}` and `{"type": "gyro", "t", "v": [x,y,z]}` instead. The Lab reads either.

### 4.5 `gps`: every `CLLocation` delivered
```json
{"type": "gps", "t": 123457.02, "utc": "2026-11-30T10:15:01.000Z", "lat": 38.7071, "lon": -9.1355,
 "alt": 31.2, "altEllipsoidal": 84.0, "hAcc": 4.1, "vAcc": 3.0, "speed": 1.32, "speedAcc": 0.4,
 "course": 271.0, "courseAcc": 12.0}
```
- `CLLocationManager` settings: `desiredAccuracy = kCLLocationAccuracyBestForNavigation`, `activityType = .fitness`, `distanceFilter = kCLDistanceFilterNone`, `pausesLocationUpdatesAutomatically = false`.
- Use background location if the screen locks while recording (the app already has a screen curtain for active sessions, commit `4033f83`).
- Negative accuracy, speed or course mean "invalid" in CoreLocation: write them as they are; the Lab filters them.
- The Lab uses GPS as a scale check of the reference path (ratio of path length to GPS length) and needs `hAcc` to discard bad fixes.

### 4.6 `event`: anything that matters for trusting the data
```json
{"type": "event", "t": 123500.0, "kind": "thermal", "value": "serious"}
```
- `kind` is one of:
  - `thermal` (`ProcessInfo.thermalState` changes);
  - `interruption` (capture session interrupted / resumed);
  - `orientationChanged` (the phone turned during the walk: the video keeps its start orientation, but the Lab wants to know);
  - `lidarOff` / `lidarOn` (if LiDAR is dropped to save heat);
  - `note` (a free text the user taps in, for example "crossing").

### 4.7 Last line: `end`
```json
{"type": "end", "t": 124050.3, "frames": 17820, "drops": 3, "imu": 59400, "gps": 594, "lidarFrames": 8900}
```
A file without `end` is still read, and the Lab treats it as cut off at the last line.

## 5. `<name>.lidar.bin` (optional)

- **Source:**
  - `AVCaptureDevice.DeviceType.builtInLiDARDepthCamera` (iOS 15.4+) with an `AVCaptureDepthDataOutput`, synchronised with the video output through `AVCaptureDataOutputSynchronizer`;
  - `depthDataFormat`: `kCVPixelFormatType_DepthFloat16` (**depth in metres, not disparity**);
  - `isFilteringEnabled = false` (filtering fills holes with invented values: the Lab wants only measured pixels, with their confidence).
- **Rate:** every 2nd or 3rd video frame (10–15 Hz) is enough; the Lab works at 6 fps.
- **ARKit mode (HKA26.2; the default since HKA26.3):** on the Wide camera, wherever ARKit world tracking is supported, an `ARSession` replaces the AVCapture session, for a recording, Live guidance or both (there is no switch any more; the old `captureFeed.arkit` setting is deleted at launch). Contract: `common/docs/device-parity.md` section 5.
  - **Session:** `ARWorldTrackingConfiguration`, `worldAlignment = .gravity`, `planeDetection = [.horizontal]`, `frameSemantics = .sceneDepth` when the phone supports it (LiDAR). The video format is ARKit's default; if the default runs at 60 fps it is replaced by its 30 fps variant of the same size (the spec's 30 fps), and the default is then written as `arkit.defaultFormat`. CoreMotion, GPS and the thermal events keep running as before.
  - **Frames:** `ARFrame.capturedImage` (YUV 420f, sensor-landscape like the AVCapture frames) goes through the same writer, rotation and part logic; `K` is `ARFrame.camera.intrinsics`, rotated to the written pixels as usual; `exposureS` comes from `ARCamera.exposureDuration` (no `iso`, no `lensPos`).
  - **Clock:** `ARFrame.timestamp` is on the `ProcessInfo.systemUptime` base (`mach_absolute_time`, no sleep), the same base as `CMClockGetHostTimeClock()`, so it is used as host time as it is. The app measures `HostClock.now() - systemUptime` once at the start: under 50 ms it is ignored, otherwise it is added to every ARKit time and written as `arkit.clockOffsetS`. `clocks.videoPts` is still checked against the host clock on the device.
  - **Header:** `depth: {"enabled": true, "sensor": "arkit", "file": "<name>.lidar.bin"}` replaces `lidar` (`enabled` is false and `file` absent on a phone without LiDAR; the sensor stays `arkit`), and `arkit: {"format": [w, h, fps], "worldAlignment": "gravity", "sceneDepth": true, "planeDetection": "horizontal"}` is added (plus `clockOffsetS` and `defaultFormat` when they apply). `camera.deviceType` stays `builtInWideAngleCamera`; `fieldOfViewDeg`, `lensCalibration`, `stabilization` (`unknown`) are not known from ARKit.
  - **Depth file:** the same `HELIDAR1` container, file header `sensor: "arkit"`. `sceneDepth.depthMap` (Float32 m, usually 256x192) is stored as Float16, with its **confidence map** (`hasConfidence = 1`, 0 low / 1 medium / 2 high) and the intrinsics of the colour image scaled to the depth size; both are rotated upright like the video. `calibration.intrinsicMatrix` is the colour image's, with `referenceW` / `referenceH` its size. Every 2nd frame is written, as with AVCapture.
  - **`arpose`** (one line per video frame, written after its `frame` line):
    `{"type": "arpose", "t": 123456.80, "T": [16 floats, column-major camera-to-world, gravity-aligned world], "tracking": "normal|limited|notAvailable", "reason": "initializing|excessiveMotion|insufficientFeatures|relocalizing|null"}`. `reason` is `null` unless `tracking` is `limited`.
  - **`plane`** (anchor add, update throttled to 2 Hz per anchor, remove):
    `{"type": "plane", "t": 123456.80, "id": "<uuid>", "event": "add|update|remove", "center": [x, y, z], "extent": [x, z], "T": [16 floats], "alignment": "horizontal", "classification": "floor|wall|ceiling|table|seat|door|window|none"}`. `center` is in the anchor's own coordinates, `T` is anchor-to-world. A `remove` repeats the last known values. **Parts:** a new part (orientation change) starts with an `update` line for every plane still known, so each part stands alone.
  - **The pose is used live (HKA26.2, user 2026-12-27):** the app (Live guidance always runs since HKA26.3) takes its heading and speed from the ARKit pose (`common/docs/device-parity.md` §5). Since Lab v26.6.7 the Lab does the same: its default `ego.poseSource = "auto"` uses the `arpose` lines whenever the recording has them, else the legacy gyro / cadence pose. From HKA26.3 ARKit runs on every supported session (live-only included).
  - **Without ARKit support** on the phone, on the Ultra Wide / Telephoto entries, or after an `ARSession` failure, the normal AVCapture path runs and the telemetry header gets `arkitUnavailable`: `"unsupported"` | `"camera"` | `"sessionFailed"` (the key is absent when ARKit runs). The timings and live sidecar headers carry the same key.
- **Check on the device:** list which `activeFormat`s of `builtInLiDARDepthCamera` support depth (`supportedDepthDataFormats` not empty), with their video size and fps. Pick the largest that gives 30 fps video. If that forces 4:3 or a lower resolution, that is fine; write it in `camera.formatW/H`.
  - The list goes into `Apple/memory/` once. The Lab side wants to see it.

**Layout, little-endian, append-only:**

```
file header:
  8 bytes  magic "HELIDAR1"
  uint32   n = length of the JSON that follows
  n bytes  UTF-8 JSON: {"spec": "hackeye-iphone-lidar/1", "name": "...", "depthW": 320, "depthH": 240,
                        "units": "m", "type": "depthFloat16", "filtered": false,
                        "confidence": {"0": "low", "1": "medium", "2": "high"},
                        "orientation": "portrait", "rotationAppliedDeg": 90,
                        "calibration": {"intrinsicMatrix": [...], "referenceW": 4032, "referenceH": 3024,
                                        "extrinsicToVideo": [...]}}
then one record per depth frame:
  4 bytes  magic "DFRM"
  float64  t           host time of the depth frame (section 3)
  float64  videoT      host time of the synchronised video frame (the same frame's "t" in 4.2), or NaN
  uint16   w, uint16 h  depth map size as written
  float32  fx, fy, cx, cy   intrinsics of this depth map in its own written pixels
  uint8    hasConfidence (0/1), then 3 bytes of zero padding
  w*h      float16   depth in metres, row-major; 0 or NaN = no measurement
  w*h      uint8     confidence 0/1/2 (only if hasConfidence = 1), from AVDepthData's depthDataQuality /
                     the confidence map when available
```
- **Rotate the depth map like the video** (upright), and give `fx, fy, cx, cy` for the rotated map, so a depth pixel lines up with the video frame by scaling alone.
- Size: 320x240 → about 230 KB per frame with confidence. At 12 Hz that is about 160 MB per minute.
- **A switch in the app** (for example `Record LiDAR` in the recording settings) turns it on or off. Off: no `.lidar.bin`, and `header.lidar.enabled = false`.

## 6. What the Lab does with it (for orientation, not for the app to implement)

| Data | Lab use |
|---|---|
| Video | Analysis runs (seg, depth, collision, speech, map), review playback, reference builds, training frames. |
| `K`, `lensCalibration`, `fieldOfViewDeg` | Lens model for the iPhone camera. The iPhone wide is close to rectilinear (the pinhole `K` the Lab builds its lens from). |
| `imu` | Gait cadence and step check (scale), heading (gyro), camera tilt / horizon from gravity, a stationary-user signal. |
| `gps` | Path-length scale check of the reference; walk map. |
| `frame` exposure / ISO | Motion-blur and low-light flags. |
| `lidar` | Measured metric depth for 0–5 m: scores the student's and the reference's near range, checks the reference's scale on the ground, and can become near-range training labels. |
| `mount.userHeightM`, `location`, `side` | Body-based calibration (camera height and step length from the user's height (step length = 0.415 x height), and the mount). |

## 7. Before the first street walk: a 30 s test

1. Record 30 s indoors or on a street with LiDAR on, then 30 s with LiDAR off: portrait, then landscape.
2. On the Mac, check that:
   - the `.mov` plays upright;
   - the telemetry `frame` lines = the `.mov` frame count (minus `drop`s);
   - the `imu` rate is about 100 Hz, and `gps` lines exist outdoors;
   - `.lidar.bin` parses (header JSON, then records of the size in section 5).
3. Hand the four test recordings to the Lab side (section 1). The Lab side writes the importer against them and reports any change needed before real walks.

## 8. Constraints that still apply

- **Recording only, with one exception (HKA26.2).** Do not run Core ML models during a recording walk: it heats the phone and costs frames (decision in `Apple/memory/a14_student_benchmark.md`). The real-frame sanity check of the student runs later, on frames from these recordings. **Exception:** the live workflow (`common/docs/device-parity.md`) may run its Core ML models while recording; that is its purpose, and its cost is what the timings sidecar (section 10) measures. Recordings made with it running carry `.timings.jsonl` and `.live.jsonl`.
- Do not change the existing detection / speech behaviour of the app for this. Recording is a separate mode or a DevDebug option.
- `DebugFrameSaver` (HEIC per frame) is not needed for Lab recordings; the video replaces it. Keep it for its current debug use.

## 9. Spec v2: platform-neutral (2026-12-06)

Spec v2 makes the recording format platform-neutral so an Android app can write the same three-file recording (`common/docs/android-recording.md`). **Everything above stays valid**: an iPhone file written to v1 (`spec: "hackeye-iphone-recording/1"`, no `platform`, `.lidar.bin`) is read as before, bit for bit, and the iOS app does not have to change. A v2 iOS writer may add the keys below; nothing in them is required of iOS.

| Item | v1 (iPhone) | v2 (platform-neutral) |
|---|---|---|
| Header `spec` | `hackeye-iphone-recording/1` | `hackeye-recording/2` (iPhone files may keep v1) |
| Header `platform` | absent = iOS | `"ios"` or `"android"` (the Lab reads absent as `"ios"`) |
| Name | `<Location>-<side>-iphone-<NNNN>` | `<Location>-<side>-<iphone\|android\|meta>-<NNNN>` |
| Folder at the Lab | `~/media/hackeye/iphone/<name>/` | `.../android/<name>/` |
| Video | `.mov` | `.mp4` / `.mov` / `.mkv`; pixels written upright, rotation tags ignored |
| Frame `t` / `video.firstFrameHostT` | host clock (`mach` time) | the **camera clock**; equals the host clock unless `camera.timestampSource` is `unknown` (Android), then `sync` lines map it |
| IMU lines | `imu` (CoreMotion device motion, 100 Hz) | iOS: `imu`; Android: one line per sensor `accl` (m/s^2, with gravity, +g up at rest), `gyro` (+ `sensor`, `bias`), `grav`, `rotvec` (quaternion x y z w; ROTATION_VECTOR is absolute, GAME_ROTATION_VECTOR is not a compass) |
| Display orientation | `video.orientation` (UIDeviceOrientation names) | the same names plus `video.displayRotation` (0 / 90 / 180 / 270, Android `Display.getRotation()`); the Lab's axis map is keyed by it |
| GPS | `gps` (CoreLocation) | the same line; Android adds `provider`, `mock`, `altMsl`; missing values are -1 |
| Lens | `K` per frame, `camera.lensCalibration` (AVCameraCalibrationData) | the same `K` and `intrinsicMatrix` (written pixels); Android keeps the Camera2 values under `lensCalibration.android` and `distortion.{coeffs, corrected}` |
| Depth file | `<name>.lidar.bin`, header `spec: "hackeye-iphone-lidar/1"` | the same `HELIDAR1` container; Android `<name>.depth.bin`, header `spec: "hackeye-depth/2"` and a `sensor` field: `lidar` (default, iOS), `tof` (Camera2 `DEPTH16`), `arcore` (Raw Depth). Depth in metres, float16, upright, confidence 0 / 1 / 2 |
| Header depth block | `lidar: {enabled, file}` | `depth: {enabled, sensor, file}` (the Lab reads either) |
| New line type | | `sync` `{t, cam}`: a (host, camera) clock pair |

**Clock rule for every platform:** sensor / location lines are on the host clock; frame lines, `firstFrameHostT` and depth records are on the camera clock. On iOS and on Android with `REALTIME` the two are the same clock.

**What the Lab does (`RnD/src/engine/egosignals/mobile.py`):** `platform_of(header)` picks the reader (`iphone` or `android`), both return the same `extract()` keys, and the depth container is read by one `LidarReader`. The Lab's recording discovery marks a recording `source: "android"` from `platform`, an `android` spec string or an `-android-` name.

**Open until a real Android recording exists:** the Android axis map and sign tests are synthetic; the camera-clock sync, the `K` transform and the depth sources are untested on a device (section 11 of the Android spec lists the checks).

## 10. Sidecars (optional, HKA26.2)

Two more files can sit next to the `.mov`, written while recording by the live workflow (the on-device run of the Lab default). Both are JSON Lines, append-only and flushed per line (crash safe), with the same host-time `t` as the telemetry. Older recordings have none; the Lab reads a recording with or without them. The exact schema is `common/docs/device-parity.md` section 4:
- **`<name>.timings.jsonl`** (`hackeye-timings/1`): a `header` (device, OS, config sha256, Lab version, models and compute units, scheduler, stage names), one `frame` line per processed frame (`frameT`, `i`, `src`, `droppedSince`, `queueMs`, per-stage `stages` in ms, `totalMs`, `thermal`), `motion` lines for the per-source-frame motion step, and an `end` line with `frames`, `sourceFrames`, `dropped`, `fps`, and `stagesP50` / `stagesP90` / `totalP50` / `totalP90`. Percentiles are linear interpolation (numpy default); `fps` is `(frames - 1)` over the time between the first and last processed frame.
- **`<name>.live.jsonl`** (`hackeye-live/1`): a `header`, then the live run's `speech`, `tone` and `beeps` lines (the Lab's `events.json` items plus `frameT`, `spokenT` / `playedT`, `skipped` / `skipReason`), and an `end` line with the counts. `tone.chirp` is written as `null` when absent. `urgency` is the Lab's string (`none`, `danger`, `final`).
- **`<name>.resources.jsonl`** (`hackeye-resources/1`, HKA26.3): a `header` (device, OS, app and Lab version, backend, LiDAR / sceneDepth, battery at start), one `sample` a second (`memFootprintMB`, `memAvailableMB`, `cpuPct`, `cpuPctNamed`, `thermal`, `battery`, `brightness`, `fps`, `droppedSource`) and an `end` line (mem / cpu p50 / p90 / max, battery start / end, first thermal times, `dropped` samples). The `frame` lines of the timings file also carry `memFootprintMB` and `cpuMs` per stage. Schema: `common/docs/device-parity.md` section 4.3. Next to the recording the app may also copy a `metrickit/` folder with the MetricKit payloads written since the last recording (daily aggregates, up to 24 h late).
- **`<name>.stages.jsonl` + `<name>.stages.bin`** (`hackeye-stages/1`, HKA26.3): the stage record. The jsonl has a `header` (config sha256, Lab and pose source, the stages and their `writes`, skipped attributes with the reason, grid shapes and dtypes), one `frame` line per analysed frame (`i`, `src`, `frameT`, `t`, `videoT`, `binOffset`, `binLength`, `seg`, `depth`, `segRaw`, and `stages`: for each stage the `writes` attributes in the golden corpus' canonical form) and an `end` line (`frames`, `dropped`, `bytes`). The `.bin` has, per frame at `binOffset`, the seg class grid as the rules received it (uint8, `seg` = [rows, 240]) followed by the stored depth grid (float16 little-endian, 68 x 120, metres), about 49 KB a frame (about 0.5 GB an hour at 3 fps). Schema: `common/docs/device-parity.md` section 4.4.
- **Parts:** one set of sidecars per part, in the part's folder, named like the part (`<part name>.timings.jsonl`), so each part is a self-contained recording. Both headers carry `segment` (`session`, `part`, `previous`) like the telemetry's. A line goes to the part that is current when it is written; `src` is the telemetry `frame.i` of that part's `.mov` (found by the frame's `frameT`). The `end` line of a part counts only that part's lines (`sourceFrames` = the part's frame count).
- **Always written with a recording (HKA26.3):** Live guidance runs on every camera session and is no longer a setting, so every recording has the three files above (plus the stage record, unless the debug switch is off). With Capture feed off the live workflow still runs and nothing is written. Older recordings (before HKA26.3) may have none.

## Changes
- v1 (2026-11-29): first version.
- v2 (2026-12-06): section 9, the platform-neutral spec v2 (Android). The iPhone v1 format is unchanged.
- 2026-12-22 (HKA26.2 A1): the optional ARKit mode (section 5: `depth.sensor = "arkit"`, `arkit` header block, `arpose` and `plane` lines, ARKit `sceneDepth` with confidence in the `HELIDAR1` file), the optional sidecars `.timings.jsonl` and `.live.jsonl` (section 10) and the live-workflow exception in section 8. With ARKit off nothing changes.
- 2026-12-27 (HKA26.2): work-resolution video (section 2), on by default.
- 2026-12-28 (HKA26.3): Live guidance is always on, so every recording has `.timings.jsonl` and `.live.jsonl` (section 10).
- 2026-12-28 (HKA26.3): new optional sidecar `.resources.jsonl` (section 10), `memFootprintMB` and `cpuMs` in the timings `frame` lines, MetricKit payloads copied into `metrickit/`.
- 2026-12-28 (HKA26.3): ARKit is the default backend on the Wide camera (no switch); header key `arkitUnavailable` when AVCapture runs instead.

## Future idea (parked 2026-12-20, not to implement yet)
Record several **back** cameras at once (wide + ultra-wide, maybe telephoto) with `AVCaptureMultiCamSession`. The aim is more field-of-view variety for the depth model: the wide camera's LiDAR labels can be reprojected into the ultra-wide with the factory extrinsics. The front camera is **not** considered (user decision).

Open questions for an on-device probe:
- Can `builtInLiDARDepthCamera` be part of a multi-cam device set?
- What are the maximum multi-cam formats? Expect ≤1920x1440, no 4K.
- How does heat build up over a 15-minute walk?
- 2026-12-28 (HKA26.3): new optional sidecar pair `.stages.jsonl` + `.stages.bin` (section 10, device-parity 4.4): every stage's writes per analysed frame, the seg and depth grids.
