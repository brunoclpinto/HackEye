# Android recording for the HackEye Lab (spec v2, 2026-12-06)

For the Claude Code session that will work on the Android app in Android Studio. This is what the HackEye Lab (the R&D rig in `RnD/`) needs from a walk recorded with the HackEye Android app. It is the Android half of **spec v2**, the platform-neutral recording format; the iPhone half is `common/docs/iphone-recording.md` (spec v1 files stay valid, section 9 of that file lists what v2 adds). **Read this file on its own: it repeats every rule the Android app needs.**

The goal is the same as on iOS: the footage is analysed and reviewed in the Lab, used to build references (metric camera path, reference depth), and used to train and test the perception models. The Lab never trusts the phone's analysis; it wants **raw, honestly timestamped sensor data** and a video whose lens geometry does not change.

**Status:** written before any Android recording exists. The Lab reader (`RnD/src/engine/egosignals/android.py`) is tested only on synthetic files. The first test recordings (section 11) will show what has to change; changes go in `Apple/memory/`-style notes (here: `Android/memory/` once the project has one) and the user relays them.

## 1. One recording = up to three files

| File | Required | What |
|---|---|---|
| `<name>.mp4` | yes | The video (section 2). `.mov` and `.mkv` are accepted too. |
| `<name>.telemetry.jsonl` | yes | Header + per-frame data + sensors + location + events (section 4). |
| `<name>.depth.bin` | **optional** | Depth frames from a ToF sensor or ARCore (section 5). The Lab works with or without it. |

- **Name:** `<Location>-<side>-android-<NNNN>`, for example `Chest-center-android-0001`. `Location` is `Chest` / `Head` / `Hand`, `side` is `left` / `center` / `right`; `NNNN` is a counter. The header (4.1) carries the same information and wins if they differ.
- **Hand-over:** the user copies the three files (USB / `adb pull`, then SFTP) to the Linux machine at `~/media/hackeye/android/<name>/`. Keep the files of one recording together. Do not transcode the video.
- One recording is one continuous run. If the phone is turned during the walk, either keep the screen orientation locked to the one it started in (preferred, section 2) or split into parts like the iOS app (`segment`, 4.1).

## 2. Video

- **Container / codec:** MP4, HEVC (H.264 is acceptable), SDR, 8-bit, 20-40 Mbit/s. No audio.
- **Camera:** one **physical** back camera, the main wide one, opened by its physical camera id. `CameraCharacteristics.LENS_FACING == LENS_FACING_BACK`.
  - **Do not** record from the *logical* multi-camera id (`REQUEST_AVAILABLE_CAPABILITIES_LOGICAL_MULTI_CAMERA`) at a zoom that can switch lenses. Pick the physical id with the widest field of view that is **not** the ultra-wide (usually the one whose `LENS_INFO_AVAILABLE_FOCAL_LENGTHS` is nearest 24-26 mm equivalent) and open it with `OutputConfiguration.setPhysicalCameraId`, or open it directly when the device exposes it.
  - The ultra-wide may be recorded too (a separate recording, `camera.lens = "ultrawide"`), never mixed with the main camera inside one file.
- **Lens geometry must stay fixed for the whole recording** (the Lab computes bearings and distances from the lens model):
  - `CONTROL_VIDEO_STABILIZATION_MODE = OFF` (electronic stabilisation crops and warps frames);
  - `LENS_OPTICAL_STABILIZATION_MODE = OFF` (OIS moves the optical centre by tens of pixels);
  - `CONTROL_ZOOM_RATIO = 1.0` and `SCALER_CROP_REGION` = the full active array (or the fixed crop the 16:9 stream needs: write it, 4.2);
  - `CONTROL_AE_TARGET_FPS_RANGE = [30, 30]`; `DISTORTION_CORRECTION_MODE` left at the device default (record it, 4.1);
  - focus: `CONTROL_AF_MODE = OFF` with `LENS_FOCUS_DISTANCE = 0` (infinity) if the device allows it, else continuous video AF; write `LENS_FOCUS_DISTANCE` per frame either way (focus breathing changes the field of view slightly).
- **Frame rate:** constant 30 fps. Report dropped frames (4.3); never repeat or interpolate.
- **Resolution:** 1920x1080 or 3840x2160 (16:9). The Lab takes any size.
- **Orientation, important:** write the pixels **upright as the phone is held**. A walk with the phone vertical is a portrait file (1080x1920), with the phone horizontal a landscape file. **Do not rely on a rotation tag** (`MediaRecorder.setOrientationHint`, MP4 `rotation` metadata): the Lab reads width x height and ignores rotation metadata. Rotate the frames yourself, for example through a `MediaCodec` input `Surface` fed by a GL pass that applies the rotation, or by making the activity orientation match the sensor's. Keep the rotation fixed for the whole recording and write it in the header (`video.displayRotation`, `video.rotationAppliedDeg`, `video.rotationTagDeg`).
- Lock the activity's orientation to the one at the start (`requestedOrientation = SCREEN_ORIENTATION_LOCKED` after reading `Display.getRotation()`), so the sensor map of the Lab (section 6) stays valid for the whole file.

## 3. Clocks, the most important section

All times in the telemetry and depth files are **seconds, float64**, from a nanosecond clock divided by 1e9. Three clocks exist on Android:

| Clock | Where it comes from | Written as |
|---|---|---|
| **host** | `SystemClock.elapsedRealtimeNanos()` = `CLOCK_BOOTTIME`. `SensorEvent.timestamp` and `Location.getElapsedRealtimeNanos()` are on it. | `t` of `accl` / `gyro` / `grav` / `rotvec` / `gps` / `event` / `sync` lines |
| **camera** | Camera2 `SENSOR_TIMESTAMP`. Its base is `SENSOR_INFO_TIMESTAMP_SOURCE`: **`REALTIME`** = the host clock; **`UNKNOWN`** = some other clock (usually `CLOCK_MONOTONIC`, which stops while the device sleeps and so drifts from the host clock). | `t` of `frame` lines, `video.firstFrameHostT`, depth records (`t`, `videoT`) |
| **video file** | The `.mp4`'s own time, 0 at the first written frame. | not written; the Lab uses `t_video = t_camera - video.firstFrameHostT` |

- **Read `SENSOR_INFO_TIMESTAMP_SOURCE` once** and write it in `camera.timestampSource` (`"realtime"` or `"unknown"`).
- **`realtime`:** everything is on one clock. No further work.
- **`unknown`:** write **`sync` lines**: `{"type": "sync", "t": <elapsedRealtimeNanos/1e9>, "cam": <the camera clock at the same instant /1e9>}`.
  - Take the pair back to back: `System.nanoTime()` (usually `CLOCK_MONOTONIC`, the same base as an `UNKNOWN` camera clock) and `SystemClock.elapsedRealtimeNanos()`. Do it at the start, then every 30 s.
  - If you can show the camera clock really is `System.nanoTime()` (compare the first `SENSOR_TIMESTAMP` with `nanoTime()` at the capture callback), say so in `clocks.cameraIs`: `"nanoTime"`.
  - The Lab uses the median of `t - cam` over the `sync` lines. Without any, it assumes offset 0 and flags the recording as unsynchronised (the IMU / video lag is then unknown; reviews of heading will be off).
- **Do not use wall-clock time** (`System.currentTimeMillis`) for anything but `utc` fields. `Location.getTime()` is UTC wall-clock; the GPS line carries it separately (`utc`).
- **`firstFrameHostT`** = the camera-clock time (`SENSOR_TIMESTAMP`) of the first frame written to the `.mp4`. The video encoder's presentation times should be the camera timestamps of the same frames (relative to the first), so a frame at `t` is at video time `t - firstFrameHostT`.
- The camera timestamp is the start of exposure of the first row; the middle of the frame is later by `exposure/2 + rollingShutterSkew/2` (about 15-25 ms). Write `SENSOR_TIMESTAMP` as it is; the Lab absorbs the constant lag in its `timeOffsetS`.

## 4. `<name>.telemetry.jsonl`

UTF-8, **one JSON object per line**, appended while recording (so a crash keeps everything up to the last line). Every line has `"type"`. Flush at least once per second. The order of lines is the order of writing (types interleave).

### 4.1 First line: `header`
```json
{"type": "header", "spec": "hackeye-recording/2", "platform": "android",
 "name": "Chest-center-android-0001",
 "device": {"model": "SM-S918B", "manufacturer": "samsung", "marketing": "Galaxy S23 Ultra",
            "os": "Android 15", "sdk": 35, "app": "HackEye 1.0 (1)"},
 "start": {"hostT": 123456.789, "utc": "2026-12-07T10:15:00.123Z"},
 "clocks": {"videoPts": "host", "sensors": "host", "depth": "host", "cameraIs": "realtime", "checkedOnDevice": true},
 "mount": {"location": "chest", "side": "center", "userHeightM": 1.78, "sex": null, "stepSize": null, "notes": ""},
 "display": {"naturalOrientation": "portrait", "startRotation": 0},
 "camera": {"id": "0", "physicalId": "2", "facing": "back", "lens": "wide",
            "timestampSource": "realtime", "formatW": 1920, "formatH": 1080, "fieldOfViewDeg": 77.0,
            "sensorOrientation": 90, "stabilization": "off", "opticalStabilization": "off", "zoom": 1.0,
            "distortionCorrectionMode": "off", "rollingShutterSkewNs": 18000000,
            "lensCalibration": {
              "intrinsicMatrix": [[1503.2, 0, 539.6], [0, 1503.2, 959.1], [0, 0, 1]],
              "intrinsicMatrixReferenceDimensions": {"w": 1080, "h": 1920},
              "distortion": {"model": "brownConrady5", "coeffs": [0.0, 0.0, 0.0, 0.0, 0.0], "corrected": true},
              "android": {"LENS_INTRINSIC_CALIBRATION": [3300.0, 3300.0, 2016.0, 1512.0, 0.0],
                          "LENS_DISTORTION": [0.0, 0.0, 0.0, 0.0, 0.0],
                          "LENS_POSE_REFERENCE": "PRIMARY_CAMERA",
                          "LENS_POSE_ROTATION": [0, 0, 0, 1], "LENS_POSE_TRANSLATION": [0, 0, 0],
                          "referenceArray": {"w": 4032, "h": 3024},
                          "SENSOR_INFO_ACTIVE_ARRAY_SIZE": [0, 0, 4032, 3024],
                          "SENSOR_INFO_PRE_CORRECTION_ACTIVE_ARRAY_SIZE": [0, 0, 4032, 3024],
                          "SENSOR_INFO_PIXEL_ARRAY_SIZE": [4080, 3072],
                          "SCALER_CROP_REGION": [0, 378, 4032, 2268]}}},
 "video": {"file": "Chest-center-android-0001.mp4", "codec": "hvc1", "w": 1080, "h": 1920, "fps": 30,
           "orientation": "portrait", "displayRotation": 0, "rotationAppliedDeg": 90, "rotationTagDeg": 0,
           "firstFrameHostT": 123456.801},
 "sensors": {"rateHz": 100, "accelerometer": {"name": "LSM6DSO Accelerometer", "maxRange": 78.4, "resolution": 0.0024},
             "gyroscope": {"type": "gyroscope", "name": "LSM6DSO Gyroscope"},
             "gravity": {"present": true}, "rotationVector": {"type": "rotationVector", "present": true}},
 "location": {"provider": "fused", "intervalMs": 1000, "priority": "highAccuracy"},
 "depth": {"enabled": true, "sensor": "tof", "file": "Chest-center-android-0001.depth.bin"}}
```
- **`spec`** is `"hackeye-recording/2"`, **`platform`** is `"android"`. (iPhone files are `hackeye-iphone-recording/1` with no `platform`: the Lab treats a missing platform as iOS.)
- **`video.w` / `video.h`** are the pixel size **as written** (upright). `video.orientation` is `portrait` / `landscapeLeft` / `landscapeRight` / `portraitUpsideDown`. **`video.displayRotation`** is `Display.getRotation()` at the start in degrees (`ROTATION_0` = 0, `ROTATION_90` = 90, `ROTATION_180` = 180, `ROTATION_270` = 270): **the Lab's IMU axis map is keyed by it** (it wins over `orientation` if both are given, section 6). `rotationAppliedDeg` is the rotation you applied to the sensor image; `rotationTagDeg` is whatever the container's rotation metadata says (should be 0).
- `camera.lensCalibration.intrinsicMatrix` is **in written (upright) pixel coordinates**, scaled to the video: this is what the Lab uses if the frame lines carry no `K`. Compute it as in 4.2. The `android` sub-object keeps the raw Camera2 values for audit.
- `camera.distortion.corrected` is true when the output is already distortion-corrected (`DISTORTION_CORRECTION_MODE` FAST or HIGH_QUALITY, which most main cameras do for the preview and video streams): then `coeffs` are informational. If it is false, the Lab will need the coefficients: write `LENS_DISTORTION` as it is (`[kappa_1 .. kappa_5]`, Brown-Conrady: `kappa_1..3` radial, `kappa_4, kappa_5` tangential, in normalised coordinates).
- **`segment`** (only when you split a session at orientation changes, like the iOS app): `"segment": {"session": "<first part's name>", "part": 2, "previous": "<previous part's name>"}`. Parts are complete recordings sharing the host clock.
- `mount.userHeightM` is the user's height in metres (the Lab derives the camera height from it).
- `mount.sex` (v26.5.12) is `"male"`, `"female"` or `null` (not set: averaged body ratios) and `mount.stepSize` is `"short"`, `"medium"`, `"long"` or `null` (= medium). They are the only calibration answers beyond the height (the user does not measure anything): gender picks the body proportions, step size scales the step-length prior (about x0.90 / 1.00 / 1.11). A step length measured from GPS still overrides the prior. Any other value is read as `null`.
- `mount.location` is one of `waist`, `chest`, `eye`, `head`, `hand` (v26.5.12; `hand` = phone held in the hand).
- **v1 iPhone-only keys you do not need:** `camera.deviceType`, `motion`, `lidar`, `clocks.motion`.

### 4.2 `frame`: one line per video frame written to the file
```json
{"type": "frame", "i": 0, "t": 123456.801, "exposureS": 0.0041, "iso": 64, "lensPos": 0.0,
 "K": [1503.2, 1503.2, 539.6, 959.1]}
```
- `i` is the 0-based index in the video, `t` the **camera clock** time of the frame (`SENSOR_TIMESTAMP`/1e9).
- `exposureS` = `SENSOR_EXPOSURE_TIME`/1e9, `iso` = `SENSOR_SENSITIVITY`, `lensPos` = `LENS_FOCUS_DISTANCE` (diopters; 0 = infinity). All from the `TotalCaptureResult` of that frame.
- `K` = `[fx, fy, cx, cy]` **in the written (upright) pixel coordinates**. From the capture result's `LENS_INTRINSIC_CALIBRATION` `[f_x, f_y, c_x, c_y, s]` (coordinates in the array named by `LENS_POSE_REFERENCE` docs: the `PRE_CORRECTION_ACTIVE_ARRAY`, origin top-left):
  1. subtract the crop's origin: `cx' = cx - crop.left`, `cy' = cy - crop.top` (crop = the frame's `SCALER_CROP_REGION`; map it from the active array to the pre-correction array first if they differ);
  2. scale to the sensor-oriented video size: `sx = videoSensorW / crop.width`, `sy = videoSensorH / crop.height`; `fx' = fx * sx`, `fy' = fy * sy`, `cx' *= sx`, `cy' *= sy`;
  3. rotate with the video (`rotationAppliedDeg`, same rule as the frames): for 90 deg clockwise `fx_out = fy'`, `fy_out = fx'`, `cx_out = H - cy'`, `cy_out = cx'` with `H` = the sensor-oriented height.
  Leave `K` out if the device reports no intrinsics (`LENS_INTRINSIC_CALIBRATION` null). The Lab then falls back to `lensCalibration.intrinsicMatrix`, then to `camera.fieldOfViewDeg`.
- If `DISTORTION_CORRECTION_MODE` is off and `LENS_DISTORTION` is non-zero, the pinhole `K` is only the paraxial approximation: record `distortion.corrected = false` and the coefficients.

### 4.3 `drop`: a frame the camera or the encoder dropped
```json
{"type": "drop", "t": 123460.1, "reason": "bufferLost"}
```
`reason` is `bufferLost` (`onCaptureBufferLost`), `captureFailed` (`onCaptureFailed`), `encoderBackpressure`, or `discontinuity` (a gap in `SENSOR_TIMESTAMP` larger than 1.5 frame periods). `t` is on the camera clock if known, else the host clock.

### 4.4 Motion sensors, one line type per sensor
Register with `SensorManager.registerListener(listener, sensor, 10_000 /* 100 Hz, microseconds */, 0 /* no batching */)`. **Do not batch** (`maxReportLatencyUs = 0`); batching delays delivery and the timestamps are still right, but a crash then loses the batch. On Android 12+ rates above 200 Hz need `HIGH_SAMPLING_RATE_SENSORS`; 100 Hz does not. Use `event.timestamp` (the sensor's own time), never the time your callback runs. **All vectors are in the sensor frame, which is fixed to the device's natural orientation and does NOT rotate with the screen** (x right, y up toward the top of the screen, z out of the screen; the back camera looks along -z). **Do not rotate or remap anything** (no `SensorManager.remapCoordinateSystem`): the Lab does the mapping from `video.displayRotation`.

```json
{"type": "accl", "t": 123456.81, "v": [0.12, 9.71, 0.45]}
{"type": "gyro", "t": 123456.81, "v": [0.02, -0.01, 0.30], "sensor": "gyroscope"}
{"type": "gyro", "t": 123456.81, "v": [0.02, -0.01, 0.30], "sensor": "gyroscopeUncalibrated", "bias": [0.001, 0.0, -0.002]}
{"type": "grav", "t": 123456.81, "v": [0.0, 9.80, 0.1]}
{"type": "rotvec", "t": 123456.81, "q": [0.0, 0.0, 0.38, 0.92], "sensor": "rotationVector", "headingAccRad": 0.2}
```
| Line | Sensor | Units | Notes |
|---|---|---|---|
| `accl` | `TYPE_ACCELEROMETER` | m/s^2, **with gravity**, as delivered | at rest it reads **+9.8 on the axis that points up** (face-up on a table: z = +9.8). Required. |
| `gyro` | `TYPE_GYROSCOPE` or `TYPE_GYROSCOPE_UNCALIBRATED` | rad/s, right-hand rule, as delivered | Required. Write **one** of the two. `gyroscope` is bias-compensated by the platform (the Lab then skips its own bias removal); with `gyroscopeUncalibrated` write the `bias` (`values[3..5]`) too, and the Lab subtracts it. Without `bias` the Lab estimates the bias itself. |
| `grav` | `TYPE_GRAVITY` | m/s^2, as delivered | optional; same sign as `accl` (up positive at rest). The Lab can derive gravity from `accl` otherwise. |
| `rotvec` | `TYPE_ROTATION_VECTOR` (preferred) or `TYPE_GAME_ROTATION_VECTOR` | quaternion `[x, y, z, w]` | from `values` through `SensorManager.getQuaternionFromVector` (which returns w first: **reorder to x, y, z, w**). `rotationVector` fuses the magnetometer: world frame ENU (x east, y north, z up), an **absolute** heading. `gameRotationVector` has an arbitrary yaw reference: the Lab keeps it but does not use it as a compass. `headingAccRad` = `values[4]` if present. Optional but strongly wanted. |

- Write all sensors at their own rates (they will not share timestamps). A device without a gyroscope is not supported.
- If the accelerometer or gyroscope stops, write an `event` `sensorGap` (4.6).

### 4.5 `gps`: every fix of the fused location provider
```json
{"type": "gps", "t": 123457.02, "utc": "2026-12-07T10:15:01.000Z", "lat": 38.7071, "lon": -9.1355,
 "alt": 84.0, "altMsl": 31.2, "hAcc": 4.1, "vAcc": 3.0, "speed": 1.32, "speedAcc": 0.4,
 "course": 271.0, "courseAcc": 12.0, "provider": "fused", "mock": false}
```
- Use `FusedLocationProviderClient` with `Priority.PRIORITY_HIGH_ACCURACY`, interval 1000 ms, `setMinUpdateDistanceMeters(0)`; or `LocationManager.GPS_PROVIDER` on a device without Play Services (`provider` says which).
- `t` = `Location.getElapsedRealtimeNanos()/1e9` (the host clock, **not** the time of delivery); `utc` = `Location.getTime()` as ISO-8601.
- `alt` = `getAltitude()` (WGS-84 ellipsoid), `altMsl` = `getMslAltitudeMeters()` (API 34+, else omit). `hAcc` = `getAccuracy()`, `vAcc` = `getVerticalAccuracyMeters()`, `speed` = `getSpeed()`, `speedAcc` = `getSpeedAccuracyMetersPerSecond()`, `course` = `getBearing()`, `courseAcc` = `getBearingAccuracyDegrees()`.
- **A missing value** (`hasSpeed() == false`, no accuracy) is written as **-1**, as CoreLocation does; the Lab filters negatives. `mock` = `isMock()` (API 31+).
- The Lab uses GPS as a scale check of the reference path and `hAcc` to discard bad fixes.

### 4.6 `event`: anything that matters for trusting the data
```json
{"type": "event", "t": 123500.0, "kind": "thermal", "value": "severe"}
```
`kind` is one of: `thermal` (`PowerManager.getCurrentThermalStatus` changes), `interruption` (camera disconnected / session closed and reopened), `orientationChanged` (the display rotation changed during the walk), `depthOff` / `depthOn`, `sensorGap` (a sensor stopped for more than 0.5 s), `batterySaver`, `note` (a free text the user taps in, for example "crossing").

### 4.7 `sync`: camera-clock to host-clock pairs (section 3)
```json
{"type": "sync", "t": 123456.790, "cam": 98765.432}
```
Needed when `camera.timestampSource` is `unknown`; harmless (and useful as a check) when it is `realtime`.

### 4.8 Last line: `end`
```json
{"type": "end", "t": 124050.3, "frames": 17820, "drops": 3, "accl": 59400, "gyro": 59400, "gps": 594, "depthFrames": 8900}
```
A file without `end` is still read, and the Lab treats it as cut off at the last line.

## 5. `<name>.depth.bin` (optional)

The **same binary container as the iPhone's `.lidar.bin`** (magic `HELIDAR1`, little-endian, append-only), with a `sensor` field in the header JSON. The Lab reads iOS LiDAR and Android depth with one reader.

- **Source, one of:**
  - **`"tof"`**: a time-of-flight depth camera through Camera2 (`REQUEST_AVAILABLE_CAPABILITIES_DEPTH_OUTPUT`, `ImageFormat.DEPTH16`). Few phones expose it to apps; check `CameraCharacteristics` of every camera id for `DEPTH_OUTPUT` and list what you find (section 11).
  - **`"arcore"`**: ARCore **Raw Depth** (`Frame.acquireRawDepthImage16Bits()` plus `acquireRawDepthConfidenceImage()`), on devices where ARCore supports it. ARCore takes over the camera session (like ARKit on iOS), so use it only if Camera2 cannot give depth and the video can still be recorded unstabilised; say so in `depth.notes`.
  - No depth at all is fine: `depth.enabled = false`, no file.
- **Convert to the file's format on the device:** depth in **metres, float16**, not millimetres or disparity. Decode `DEPTH16` as: `range_mm = sample & 0x1FFF`, `code = sample >> 13`; depth = `range_mm / 1000` (0 = no measurement). Confidence code `c` (Android: 0 = 100 %, 1 = 0 %, 2..7 = (c-1)/7): write `2` (high) when `c == 0` or `c >= 7`, `1` (medium) for `c` 4-6, `0` (low) for `c` 1-3. For ARCore's 0-255 confidence: `< 85` -> 0, `< 170` -> 1, else 2. (The Lab ships these as `android.depth16_to_metres` and `android.arcore_confidence`; match them.)
- **Rate:** every 2nd or 3rd video frame (10-15 Hz) is enough; the Lab works at 6 fps.
- **Rotate the depth map like the video** (upright) and give `fx, fy, cx, cy` for the rotated map (in depth pixels), so a depth pixel lines up with the video frame by scaling alone. A ToF sensor's intrinsics come from its own `LENS_INTRINSIC_CALIBRATION`; ARCore's from the depth image's camera intrinsics.
- Times: `t` = the depth frame's timestamp **on the camera clock** (`Image.getTimestamp()` of the depth stream, or ARCore `Frame.getTimestamp()`); `videoT` = the camera-clock time of the video frame it is synchronised with, or NaN.

**Layout (identical to iOS v1):**
```
file header:
  8 bytes  magic "HELIDAR1"
  uint32   n = length of the JSON that follows
  n bytes  UTF-8 JSON: {"spec": "hackeye-depth/2", "sensor": "tof", "name": "...", "depthW": 240, "depthH": 180,
                        "units": "m", "type": "depthFloat16", "filtered": false,
                        "confidence": {"0": "low", "1": "medium", "2": "high"},
                        "orientation": "portrait", "rotationAppliedDeg": 90,
                        "calibration": {"intrinsicMatrix": [...], "extrinsicToVideo": [...]}, "notes": ""}
then one record per depth frame:
  4 bytes  magic "DFRM"
  float64  t           camera-clock time of the depth frame
  float64  videoT      camera-clock time of the synchronised video frame, or NaN
  uint16   w, uint16 h  depth map size as written
  float32  fx, fy, cx, cy   intrinsics of this depth map in its own written pixels
  uint8    hasConfidence (0/1), then 3 bytes of zero padding
  w*h      float16   depth in metres, row-major; 0 or NaN = no measurement
  w*h      uint8     confidence 0/1/2 (only if hasConfidence = 1)
```
`extrinsicToVideo` = the depth camera's `LENS_POSE_ROTATION` / `LENS_POSE_TRANSLATION` relative to the video camera (3 rows of 4), if known. Do not filter or inpaint depth (no hole filling): the Lab wants only measured pixels.

## 6. How the Lab maps the sensors (so you know what not to do)

The Lab turns the device frame into its camera channels (up, right, back) with the **display rotation the video was recorded in**, as for the iPhone. Android's sensor frame is the natural-orientation frame, which is CoreMotion's portrait frame, so the same table applies:

| `video.displayRotation` | `video.orientation` | camera up in device axes | camera right | channels (up, right, back) |
|---|---|---|---|---|
| 0 | `portrait` | +y | +x | (y, x, z) |
| 90 | `landscapeLeft` | +x | -y | (x, -y, z) |
| 180 | `portraitUpsideDown` | -y | -x | (-y, -x, z) |
| 270 | `landscapeRight` | -x | +y | (-x, y, z) |

(`ROTATION_90` is the device turned **counter-clockwise** from natural: top of the phone to the left.) For a tablet whose natural orientation is landscape the table is the same, keyed by the rotation relative to natural. The accelerometer needs no sign flip (it already reads +g up at rest); gyro and gravity use the same map. **Check on the device** with the 30 s test (section 11): hold the phone upright in portrait, turn right on the spot, and look at the `gyro` lines: the rate about the vertical axis (y in portrait) must be **negative** for a right turn (clockwise seen from above).

`rotationVector` quaternions are rotated by the Lab from ENU to the compass frame it uses; you write them as the sensor gives them.

## 7. What the Lab does with it

| Data | Lab use |
|---|---|
| Video | Analysis runs (seg, depth, collision, speech, map), review playback, reference builds, training frames. |
| `K`, `lensCalibration`, `fieldOfViewDeg` | Lens model of the phone camera. |
| `accl`, `gyro`, `grav` | Gait cadence and step check (scale), heading (gyro), camera tilt / horizon from gravity, a stationary-user signal. |
| `rotvec` | The phone's absolute heading (compass) for the walking direction. |
| `gps` | Path-length scale check of the reference; walk map. |
| `frame` exposure / ISO | Motion-blur and low-light flags. |
| `depth` | Measured metric depth for 0-5 m: scores the models' near range, checks the reference's scale on the ground, becomes near-range training labels. |
| `mount.userHeightM`, `sex`, `stepSize`, `location`, `side` | Body-based calibration (camera height and step length from the user's height, gender and step size, and the mount). |

## 8. Android app implementation notes

- **Foreground service** with `foregroundServiceType="camera|location"` (and the matching permissions: `CAMERA`, `ACCESS_FINE_LOCATION`, `FOREGROUND_SERVICE_CAMERA`, `FOREGROUND_SERVICE_LOCATION`, `HIGH_SAMPLING_RATE_SENSORS` only if above 200 Hz) so the recording survives the screen going off. A `PARTIAL_WAKE_LOCK` and `FLAG_KEEP_SCREEN_ON` while recording. Android 14+ restricts starting camera foreground services from the background: start it from the visible activity.
- **Do not run the on-device models while recording** (heat, dropped frames), as on iOS. Recording is a separate mode.
- **Write the telemetry on a dedicated thread** through a bounded queue (a single `BufferedWriter`, flush every second); never block a sensor callback or the camera thread on disk I/O. A full queue is an `event` (`sensorGap`), not a dropped line silently.
- Check once that `SENSOR_TIMESTAMP` and the sensor timestamps agree to within a second (`clocks.checkedOnDevice`).
- One recording per Start..Stop. Stop, losing the camera, or the service being killed ends it; the video should be written in fragments (`MediaMuxer` with `MediaMuxer.setOutputFormat(MUXER_OUTPUT_MPEG_4)`; fragmented MP4 where available) so a crash keeps a playable file.

## 9. Constraints that still apply

- **Recording only.** Do not change existing detection / speech behaviour of the app for this; recording is a separate mode.
- Do not transcode, resample or smooth any sensor stream. Raw is what the Lab needs.
- Do not add anything to the telemetry that identifies the user (no account, no Wi-Fi names). Location is the walk's own.

## 10. A ready prompt for the Android Studio session

> You are working in the HackEye Android project in Android Studio. Read `common/docs/android-recording.md` (spec v2, Android half) in the repository first; it is the contract. Implement a **Recording mode** ("Capture feed", a separate mode that does not change detection or speech) that writes, per Start..Stop, a folder `<name>/` with `<name>.mp4`, `<name>.telemetry.jsonl` and, if the device has depth, `<name>.depth.bin`, exactly as the spec describes (section 4 for every line type, section 3 for the clocks, section 5 for the depth container).
>
> Do in this order, and report after each step what you found on the device:
> 1. **Device probe screen** (dump to `Android/memory/android_recording_device.md` and show on screen): for every camera id, `LENS_FACING`, `LOGICAL_MULTI_CAMERA` physical ids, `LENS_INFO_AVAILABLE_FOCAL_LENGTHS`, `SENSOR_INFO_TIMESTAMP_SOURCE` (REALTIME or UNKNOWN), `SENSOR_ORIENTATION`, active / pre-correction array sizes, `LENS_INTRINSIC_CALIBRATION` and `LENS_DISTORTION` availability, `DISTORTION_CORRECTION_AVAILABLE_MODES`, supported stream sizes at 30 fps, whether `DEPTH_OUTPUT` exists; and for sensors: accelerometer, gyroscope (calibrated / uncalibrated), gravity, rotation vector, game rotation vector with name, vendor, max range, min delay.
> 2. **Video**: one physical back wide camera by physical id, 30 fps constant, stabilisation (video and optical) off, zoom 1.0, 1920x1080 or 3840x2160, HEVC, **pixels written upright** (rotate in a GL pass into the `MediaCodec` input surface, do not use an orientation hint), the activity orientation locked to the one at the start.
> 3. **Telemetry**: header, one `frame` line per written frame with `K` computed per section 4.2, `drop` lines, `accl` / `gyro` / `grav` / `rotvec` at 100 Hz with `event.timestamp`, `gps` from the fused provider with `getElapsedRealtimeNanos`, `event` and `end`. If the camera timestamp source is UNKNOWN write `sync` lines.
> 4. **Depth**: only if step 1 shows `DEPTH_OUTPUT` (ToF) or ARCore Raw Depth works alongside the unstabilised video; otherwise leave it out and say so.
> 5. **Unit tests** for the pure parts (the `K` transform, the `DEPTH16` decode, the telemetry line writers) and a **30 s test** per section 11: portrait then landscape, one right turn on the spot, then walk 10 m. Hand the files to the user; the Lab side checks them.
>
> Rules: raw sensor data only (no remapping, no smoothing); times from the sensors' own timestamps; never rely on a rotation tag; never batch sensors; do not run the perception models while recording; note any deviation from the spec in `Android/memory/` and tell the user.

## 11. Before the first street walk: a 30 s test

1. Record 30 s with the phone vertical (portrait), then 30 s horizontal (landscape), with depth on if the device has it. In each: stand still 5 s, turn right on the spot about 90 degrees, walk 10 m.
2. Check that:
   - the `.mp4` plays upright;
   - the telemetry `frame` lines = the video's frame count (minus `drop`s);
   - `accl` / `gyro` are about 100 Hz, `rotvec` at its rate, `gps` lines exist outdoors;
   - `accl` reads +9.8 on the up axis at rest;
   - for a right turn the gyro rate about the vertical axis is negative;
   - `sync` lines exist if `timestampSource` is `unknown`;
   - `.depth.bin` parses (header JSON, then records of the size in section 5).
3. Hand the recordings and the device probe to the Lab side. The Lab side checks the axis map, the clocks and the intrinsics against them, and reports any change needed before real walks.

## Changes
- v2 (2026-12-06): first Android version; written with the platform-neutral spec v2 (`common/docs/iphone-recording.md` section 9).
