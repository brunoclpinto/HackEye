//
//  CaptureFeedWorkflow.swift
//  HackEye
//
//  The Capture feed workflow: records the camera feed for the HackEye Lab (spec
//  `common/docs/iphone-recording.md`, plan docs/plans/v26.1.1.md). One recording = `<name>.mov`,
//  `<name>.telemetry.jsonl` and, with LiDAR, `<name>.lidar.bin`, in `Documents/HackEye/<name>/`.
//  A recording is a chain of parts, one per orientation (plan change 1): each part is a normal recording.
//

import AVFoundation
import CoreMedia
import Foundation
import os

/// Records the feed as a chain of parts, one per orientation. iPhone frames arrive in the sensor's orientation
/// and each part's writer rotates them upright for the part's orientation. When the phone turns, the next part
/// is prepared on a separate queue while frames keep going to the current part; at the first frame in the new
/// orientation after it is ready, the current part is finished and the new one takes over (no frame is lost).
///
/// Every piece of mutable state lives on one private serial queue: `consume` and the sensor callbacks only
/// enqueue work, so the camera is never blocked. A finished part's video is finished in a Task (it is async)
/// while new frames already go to the next part; `stop()` awaits all of those.
public nonisolated final class CaptureFeedWorkflow: FeedWorkflow, LiveRecordingSink, @unchecked Sendable {
  public let id = "CaptureFeed"

  private let settings: CaptureSettings
  private let queue = DispatchQueue(label: "hackeye.capturefeed")
  /// Creates the files and encoder of the next part, so the recording queue never waits for them.
  private let prepQueue = DispatchQueue(label: "hackeye.capturefeed.prep")

  /// Counts of one part.
  private struct Counters {
    var frames = 0
    var drops = 0
    var imu = 0
    var gps = 0
    var lidarFrames = 0
    var depthSeen = 0
  }

  /// One recording of the chain: its files, counters and header state. Used only on `queue`, and by its own
  /// finish Task after it has been detached.
  private final class Part: @unchecked Sendable {
    var number = 0
    let name: String
    let folder: URL
    let orientation: VideoOrientation?
    let rotationDeg: Int
    let video: VideoFileWriter
    let telemetry: TelemetryWriter
    let lidar: LidarFileWriter?
    var counters: Counters
    /// Sidecars of the live workflow (`LiveRecordingSink`); nil until `beginLive`. One pair per part.
    var timings: TimingsWriter?
    var live: LiveEventsWriter?
    var resources: ResourcesWriter?
    /// HKA26.3 A2: the stage record (`<name>.stages.jsonl` + `.bin`); nil when the debug switch is off.
    var stages: StagesWriter?
    /// The last frames written to the `.mov` (host time and telemetry index), to give sidecar lines their `src`.
    var recentFrames: [(t: Double, i: Int)] = []
    var lidarHeaderWritten = false
    var lidarFailed = false
    var headerWritten = false

    func noteFrame(t: Double, index: Int) {
      recentFrames.append((t, index))
      if recentFrames.count > 512 { recentFrames.removeFirst(256) }
    }

    func index(forFrameT t: Double) -> Int? {
      recentFrames.last(where: { $0.t == t })?.i
    }

    init(
      name: String, folder: URL, orientation: VideoOrientation?, rotationDeg: Int,
      video: VideoFileWriter, telemetry: TelemetryWriter, lidar: LidarFileWriter?, counters: Counters
    ) {
      self.name = name
      self.folder = folder
      self.orientation = orientation
      self.rotationDeg = rotationDeg
      self.video = video
      self.telemetry = telemetry
      self.lidar = lidar
      self.counters = counters
    }
  }

  // MARK: Session state (touched only on `queue`)

  private var started = false
  private var stopping = false
  private var camera: CameraCaptureInfo?
  private var motion: MotionRecorder?
  private var location: LocationRecorder?
  private var monitor: DeviceEventMonitor?
  private var motionInfo: (mode: MotionRecorder.Mode, referenceFrame: String, rateHz: Double)?
  private var startHostT = 0.0
  private var startUTC = ""
  /// Set by `beginLive`: from then on every part gets a timings and a live sidecar.
  private var liveInfo: LiveSidecarInfo?
  /// The current part's stage writer, readable from the analysis thread without a hop (`stageCapture`).
  private let stagesGate = OSAllocatedUnfairLock<StagesWriter?>(initialState: nil)
  /// ARKit mode: the planes known now (not removed), so a new part can start with them.
  private var planeState: [String: TelemetryPlane] = [:]
  private var lastFrameHostT = 0.0

  private var part: Part?
  private var partCount = 0
  private var sessionName: String?
  private var previousName: String?
  /// The next part, ready and waiting for the first frame in its orientation.
  private var prepared: Part?
  /// Orientation of the part being prepared on `prepQueue`, if any.
  private var preparing: VideoOrientation?
  /// Identifies the latest preparation; an older one that finishes is discarded.
  private var prepGeneration = 0
  private var prepFailed = false
  private var lastSlowLog = 0.0
  private var finishTasks: [Task<Void, Never>] = []
  /// The folder of the last part saved with frames (on `queue`): the MetricKit payloads go next to it at stop.
  private var exportFolder: URL?

  private var videoClock: String?
  private var depthClock: String?
  private var lensCalibration: LensCalibration?
  private var lensCalibrationChecked = false

  /// Header is written at the latest after this many frames, with or without the lens calibration.
  private static let headerFrameLimit = 30
  /// Every Nth depth frame is written (30 fps video gives 15 Hz).
  private static let depthStride = 2
  /// Largest difference between a clock's timestamp and the host clock for it to count as the host clock.
  private static let clockTolerance = 1.0
  /// Recording-queue time per frame above which a line is logged.
  private static let slowFrameMs = 30.0

  public init(settings: CaptureSettings) {
    self.settings = settings
  }

  // MARK: - FeedWorkflow

  /// Creates the first part (files and encoder, so they are warm before frames arrive) and starts the sensors.
  public func start(camera: CameraCaptureInfo) async throws {
    let first = try buildPart(orientation: Self.firstOrientation(camera), camera: camera)
    // The same instant for both clocks (spec section 3).
    let startHostT = HostClock.now()
    let startUTC = HostClock.utcString(Date())

    let motion = MotionRecorder(
      onIMU: { [weak self] record in
        self?.queue.async { self?.emit(record, kind: .imu) }
      },
      onRaw: { [weak self] record in
        self?.queue.async { self?.emit(record, kind: .imu) }
      }
    )
    let monitor = DeviceEventMonitor(onEvent: { [weak self] event in
      self?.queue.async { self?.emit(event, kind: .other) }
    })
    let motionInfo = motion.start()
    monitor.start()
    let location = await MainActor.run {
      let recorder = LocationRecorder(onGPS: { [weak self] record in
        self?.queue.async { self?.emit(record, kind: .gps) }
      })
      recorder.start()
      return recorder
    }

    await withCheckedContinuation { (continuation: CheckedContinuation<Void, Never>) in
      queue.async {
        self.camera = camera
        self.motion = motion
        self.location = location
        self.monitor = monitor
        self.motionInfo = motionInfo
        self.startHostT = startHostT
        self.startUTC = startUTC
        self.adopt(first)
        self.started = true
        continuation.resume()
      }
    }
  }

  public func consume(_ event: CameraEvent) {
    queue.async { self.handle(event) }
  }

  public func stop() async {
    // 1. Stop accepting camera events; take the sensors.
    let sensors = await withCheckedContinuation {
      (continuation: CheckedContinuation<(MotionRecorder?, LocationRecorder?, DeviceEventMonitor?)?, Never>) in
      queue.async {
        guard self.started, !self.stopping else {
          continuation.resume(returning: nil)
          return
        }
        self.stopping = true
        continuation.resume(returning: (self.motion, self.location, self.monitor))
      }
    }
    guard let sensors else { return }
    sensors.0?.stop()
    sensors.2?.stop()
    if let location = sensors.1 {
      await MainActor.run { location.stop() }
    }

    // 2. Let a part still being prepared reach the queue (it is discarded there, since we are stopping).
    await withCheckedContinuation { (continuation: CheckedContinuation<Void, Never>) in
      prepQueue.async { continuation.resume() }
    }

    // 3. After the sensor callbacks already enqueued: end the current part and take every finish Task.
    let tasks = await withCheckedContinuation { (continuation: CheckedContinuation<[Task<Void, Never>], Never>) in
      queue.async {
        if let part = self.part {
          self.part = nil
          self.endPart(part)
        }
        self.discardPrepared()
        self.prepGeneration += 1
        self.preparing = nil
        self.started = false
        self.location = nil
        self.monitor = nil
        let tasks = self.finishTasks
        self.finishTasks = []
        continuation.resume(returning: tasks)
      }
    }
    for task in tasks { await task.value }
    // 4. HKA26.3 A0.7: the MetricKit payloads written since the last export go next to the recording.
    let folder = await withCheckedContinuation { (continuation: CheckedContinuation<URL?, Never>) in
      queue.async {
        let f = self.exportFolder
        self.exportFolder = nil
        continuation.resume(returning: f)
      }
    }
    if let folder { MetricKitArchive.shared.exportNew(to: folder) }
  }

  // MARK: - Events (on `queue`)

  private enum LineKind {
    case imu, gps, other
  }

  /// Sensor lines go to the current part.
  private func emit<T: Encodable & Sendable>(_ record: T, kind: LineKind) {
    guard let part else { return }
    switch kind {
      case .imu: part.counters.imu += 1
      case .gps: part.counters.gps += 1
      case .other: break
    }
    part.telemetry.append(record)
  }

  private func handle(_ event: CameraEvent) {
    guard started, !stopping else { return }
    switch event {
      case .frame(let frame):
        handle(frame)
      case .drop(let hostTime, let reason):
        countDrop()
        emit(TelemetryDrop(t: hostTime, reason: reason), kind: .other)
      case .interruption(let hostTime, let began, let reason):
        emit(
          TelemetryEvent(t: hostTime, kind: .interruption, value: began ? "began: \(reason)" : "ended"),
          kind: .other
        )
      case .orientationChanged(let hostTime, let orientation):
        emit(
          TelemetryEvent(t: hostTime, kind: .orientationChanged, value: orientation.rawValue), kind: .other
        )
      case .plane(let plane):
        planeState[plane.id] = plane.event == .remove ? nil : plane
        emit(plane, kind: .other)
    }
  }

  private func countDrop() {
    part?.counters.drops += 1
  }

  private func handle(_ frame: CameraFrame) {
    guard let camera, part != nil else { return }
    lastFrameHostT = frame.hostTime
    let frameStart = DispatchTime.now().uptimeNanoseconds
    switchPartIfReady(for: frame.deviceOrientation, camera: camera)
    guard let part else { return }
    var depthMs = 0.0

    switch part.video.append(frame.sampleBuffer, hostTime: frame.hostTime) {
      case .appended(let index):
        part.counters.frames += 1
        if videoClock == nil {
          let near = abs(frame.hostTime - HostClock.now()) < Self.clockTolerance
          videoClock = near ? "host" : "unknown"
        }
        let exposure = SampleBufferMetadata.exposure(frame.sampleBuffer)
        var k: [Double]?
        if let raw = SampleBufferMetadata.rawIntrinsics(frame.sampleBuffer) {
          if camera.source == .iphone, let size = bufferSize(frame.sampleBuffer) {
            // Sensor pixels in, upright written pixels out: the writer scaled the frame (work resolution) and
            // rotated it by the part's angle.
            let sc = part.video.scale
            let r = DepthMapRotation.rotateIntrinsics(
              fx: raw.fx * sc.x, fy: raw.fy * sc.y, cx: raw.cx * sc.x, cy: raw.cy * sc.y,
              width: Int((Double(size.w) * sc.x).rounded()), height: Int((Double(size.h) * sc.y).rounded()),
              angle: part.rotationDeg
            )
            k = [r.fx, r.fy, r.cx, r.cy]
          } else {
            k = [raw.fx, raw.fy, raw.cx, raw.cy]
          }
        }
        part.telemetry.append(
          TelemetryFrame(
            i: index, t: frame.hostTime, exposureS: exposure.exposureS, iso: exposure.iso,
            lensPos: frame.lensPosition.map(Double.init), K: k
          )
        )
        part.noteFrame(t: frame.hostTime, index: index)
        if let pose = frame.arkit {
          part.telemetry.append(
            TelemetryARPose(t: frame.hostTime, T: pose.T, tracking: pose.tracking, reason: pose.reason)
          )
        }
      case .dropped(let reason):
        part.counters.drops += 1
        part.telemetry.append(TelemetryDrop(t: frame.hostTime, reason: reason))
    }

    if camera.hasDepth, let depth = frame.depth {
      let depthStart = DispatchTime.now().uptimeNanoseconds
      handle(depth, videoTime: frame.hostTime, camera: camera, part: part)
      depthMs = Double(DispatchTime.now().uptimeNanoseconds - depthStart) / 1e6
    }

    if !part.headerWritten, part.counters.frames > 0,
      !camera.hasDepth || lensCalibration != nil || camera.arkit != nil
        || part.counters.frames >= Self.headerFrameLimit
    {
      writeHeader(part)
    }

    let totalMs = Double(DispatchTime.now().uptimeNanoseconds - frameStart) / 1e6
    if totalMs > Self.slowFrameMs, frame.hostTime - lastSlowLog >= 1 {
      lastSlowLog = frame.hostTime
      print(
        "[CaptureFeed] slow frame \(Int(totalMs)) ms (append \(Int(part.video.lastAppendMs)), depth \(Int(depthMs)))"
      )
    }
  }

  private func handle(_ depth: DepthFrame, videoTime: Double, camera: CameraCaptureInfo, part: Part) {
    guard !part.lidarFailed, let lidar = part.lidar else { return }
    part.counters.depthSeen += 1
    if depthClock == nil {
      let near = abs(depth.hostTime - videoTime) < Self.clockTolerance
      depthClock = near ? "host" : "unknown"
    }
    if !lensCalibrationChecked {
      lensCalibrationChecked = true
      if let data = depth.depthData?.cameraCalibrationData {
        lensCalibration = LensCalibration(data)
      }
    }
    // The first depth frame of a part is always written (it carries the file header); then every Nth.
    guard !part.lidarHeaderWritten || (part.counters.depthSeen - 1) % Self.depthStride == 0 else { return }
    let orientation = part.orientation ?? .landscapeLeft
    let rotated: LidarRecord?
    if let data = depth.depthData {
      rotated = DepthMapRotation.uprightRecord(
        from: data, t: depth.hostTime, videoT: videoTime, orientation: orientation
      )
    } else if let map = depth.arkit {
      rotated = DepthMapRotation.uprightRecord(
        arkit: map, t: depth.hostTime, videoT: videoTime, orientation: orientation
      )
    } else {
      rotated = nil
    }
    guard let record = rotated else { return }
    do {
      if !part.lidarHeaderWritten {
        var calibration: LidarFileHeader.Calibration?
        if let lens = lensCalibration {
          calibration = LidarFileHeader.Calibration(
            intrinsicMatrix: lens.intrinsicMatrix,
            referenceW: lens.intrinsicMatrixReferenceDimensions.w,
            referenceH: lens.intrinsicMatrixReferenceDimensions.h,
            extrinsicToVideo: lens.extrinsicMatrix
          )
        }
        var sensor: String?
        if calibration == nil, let map = depth.arkit {
          // ARKit: the colour image's intrinsics and size are the reference of the scaled depth intrinsics.
          calibration = LidarFileHeader.Calibration(
            intrinsicMatrix: [
              [Double(map.fx), 0, Double(map.cx)], [0, Double(map.fy), Double(map.cy)], [0, 0, 1],
            ],
            referenceW: Double(map.imageW), referenceH: Double(map.imageH)
          )
        }
        if depth.arkit != nil { sensor = "arkit" }
        var fileHeader = LidarFileHeader(
          name: part.name, depthW: record.w, depthH: record.h, orientation: orientation,
          rotationAppliedDeg: part.rotationDeg, calibration: calibration
        )
        fileHeader.sensor = sensor
        try lidar.writeHeader(fileHeader)
        part.lidarHeaderWritten = true
      }
      try lidar.append(record)
      part.counters.lidarFrames += 1
    } catch {
      part.lidarFailed = true
      print("[CaptureFeed] LiDAR write failed, video continues: \(error)")
      part.telemetry.append(TelemetryEvent(t: HostClock.now(), kind: .lidarOff, value: "writeError"))
    }
  }

  // MARK: - Parts (on `queue`)

  private static func firstOrientation(_ camera: CameraCaptureInfo) -> VideoOrientation? {
    camera.source == .iphone ? (camera.orientation ?? .portrait) : nil
  }

  /// Makes `part` the current one. Part numbers and the session name follow the order of adoption.
  private func adopt(_ new: Part) {
    partCount += 1
    new.number = partCount
    if sessionName == nil { sessionName = new.name }
    let previous = part?.name
    part = new
    if let liveInfo { openSidecars(new, info: liveInfo, previous: previous) }
    // ARKit: the planes still known at the turn start the new part, so each part stands alone.
    for plane in planeState.values.sorted(by: { $0.id < $1.id }) {
      var snapshot = plane
      snapshot.event = .update
      snapshot.t = lastFrameHostT
      new.telemetry.append(snapshot)
    }
  }

  // MARK: - Sidecars (on `queue`)

  /// Creates `<name>.timings.jsonl` and `<name>.live.jsonl` for `part` and writes their headers. A file that
  /// cannot be created is skipped (the recording goes on).
  private func openSidecars(_ part: Part, info: LiveSidecarInfo, previous: String?) {
    let segment = SidecarSegment(session: sessionName ?? part.name, part: part.number, previous: previous)
    let version = ProcessInfo.processInfo.operatingSystemVersion
    do {
      let timings = try TimingsWriter(url: part.folder.appendingPathComponent("\(part.name).timings.jsonl"))
      timings.writeHeader(
        TimingsHeader(
          name: part.name, device: DeviceInfo.modelIdentifier,
          os: "\(version.majorVersion).\(version.minorVersion).\(version.patchVersion)",
          configSha256: info.configSha256, labVersion: info.labVersion, models: info.models,
          scheduler: info.scheduler, stages: info.stages, every: info.motionEvery, segment: segment,
          arkitUnavailable: info.arkitUnavailable, poseSource: info.poseSource
        )
      )
      part.timings = timings
    } catch {
      print("[CaptureFeed] cannot create the timings sidecar: \(error)")
    }
    do {
      let live = try LiveEventsWriter(url: part.folder.appendingPathComponent("\(part.name).live.jsonl"))
      live.writeHeader(
        LiveHeader(
          name: part.name, configSha256: info.configSha256, labVersion: info.labVersion, segment: segment,
          arkitUnavailable: info.arkitUnavailable, poseSource: info.poseSource
        )
      )
      part.live = live
    } catch {
      print("[CaptureFeed] cannot create the live sidecar: \(error)")
    }
    do {
      let resources = try ResourcesWriter(url: part.folder.appendingPathComponent("\(part.name).resources.jsonl"))
      let app = Bundle.main.infoDictionary
      let appVersion = "\(app?["CFBundleShortVersionString"] as? String ?? "?") (\(app?["CFBundleVersion"] as? String ?? "?"))"
      resources.writeHeader(
        ResourcesHeader(
          name: part.name, device: DeviceInfo.modelIdentifier,
          os: "\(version.majorVersion).\(version.minorVersion).\(version.patchVersion)", appVersion: appVersion,
          labVersion: info.labVersion, backend: info.backend, lidar: info.lidar, sceneDepth: info.sceneDepth,
          battery: DeviceStatus.latestBattery, segment: segment))
      part.resources = resources
    } catch {
      print("[CaptureFeed] cannot create the resources sidecar: \(error)")
    }
    if StageRecordSwitch.isOn() {
      do {
        let stages = try StagesWriter(url: part.folder.appendingPathComponent("\(part.name).stages.jsonl"))
        stages.writeHeader(
          StagesHeader(
            name: part.name, configSha256: info.configSha256, labVersion: info.labVersion, poseSource: info.poseSource,
            segment: segment))
        part.stages = stages
      } catch {
        print("[CaptureFeed] cannot create the stages sidecar: \(error)")
      }
    }
    stagesGate.withLock { $0 = part.stages }
  }

  // MARK: - LiveRecordingSink

  public func beginLive(info: LiveSidecarInfo) {
    queue.async {
      guard self.started, !self.stopping else { return }
      self.liveInfo = info
      if let part = self.part, part.timings == nil, part.live == nil {
        self.openSidecars(part, info: info, previous: part.number > 1 ? self.previousName : nil)
      }
    }
  }

  public func timings(frame: TimingsFrame) {
    queue.async {
      guard let part = self.part, let writer = part.timings else { return }
      var line = frame
      if let index = part.index(forFrameT: frame.frameT) { line.src = index }
      writer.append(line)
    }
  }

  public func timings(motion: TimingsMotion) {
    queue.async {
      guard let part = self.part, let writer = part.timings else { return }
      var line = motion
      if let index = part.index(forFrameT: motion.frameT) { line.src = index }
      writer.append(line)
    }
  }

  public func timings(runner: TimingsRunner) {
    queue.async {
      guard let part = self.part, let writer = part.timings else { return }
      var line = runner
      if let index = part.index(forFrameT: runner.frameT) { line.src = index }
      writer.append(line)
    }
  }

  public func resources(sample: ResourcesSample) {
    queue.async {
      self.part?.resources?.append(sample)
    }
  }

  public func stageCapture() -> StageFrameCapture? {
    guard let writer = stagesGate.withLock({ $0 }), writer.admit() else { return nil }
    return StageFrameCapture()
  }

  public func stages(frame: StageSnapshot) {
    queue.async {
      guard let part = self.part, let writer = part.stages else { return }
      var snap = frame
      if let index = part.index(forFrameT: frame.frameT) { snap.src = index }
      writer.append(snap)
    }
  }

  public func live(event: LiveEvent) {
    queue.async {
      self.part?.live?.append(event)
    }
  }

  /// Switches to the prepared part when the frame is in its orientation; otherwise starts, keeps or cancels
  /// the preparation. Frames keep going to the current part until the switch.
  private func switchPartIfReady(for deviceOrientation: VideoOrientation?, camera: CameraCaptureInfo) {
    guard let current = part, let o = deviceOrientation, camera.source == .iphone else { return }
    if current.orientation == o {
      // Back to the current orientation: any preparation is no longer needed.
      discardPrepared()
      if preparing != nil {
        preparing = nil
        prepGeneration += 1
      }
    } else if let prepared, prepared.orientation == o {
      self.prepared = nil
      adopt(prepared)
      endPart(current, link: true)
    } else {
      discardPrepared()
      if preparing != o, !prepFailed { startPreparing(o, camera: camera) }
    }
  }

  private func discardPrepared() {
    guard let unused = prepared else { return }
    prepared = nil
    endPart(unused, link: false)
  }

  /// Builds the part for `orientation` on `prepQueue` and hands it back to `queue`.
  private func startPreparing(_ orientation: VideoOrientation, camera: CameraCaptureInfo) {
    prepGeneration += 1
    let generation = prepGeneration
    preparing = orientation
    prepQueue.async {
      let built: Part?
      do {
        built = try self.buildPart(orientation: orientation, camera: camera)
      } catch {
        print("[CaptureFeed] cannot prepare the next recording: \(error)")
        built = nil
      }
      self.queue.async {
        guard let built else {
          if generation == self.prepGeneration { self.preparing = nil; self.prepFailed = true }
          return
        }
        if self.started, !self.stopping, generation == self.prepGeneration {
          self.preparing = nil
          self.prepared = built
        } else {
          self.endPart(built, link: false)
        }
      }
    }
  }

  /// Creates the files and writers of a part (next counter number). Callable from any queue, one at a time.
  private func buildPart(orientation: VideoOrientation?, camera: CameraCaptureInfo) throws -> Part {
    let (name, folder) = try RecordingNamer.next(
      location: settings.location, side: settings.side, source: camera.source
    )
    do {
      let url = folder.appendingPathComponent("\(name).mov")
      let video: VideoFileWriter
      if let orientation, camera.source == .iphone {
        video = try VideoFileWriter(
          url: url, sourceWidth: camera.formatW, sourceHeight: camera.formatH,
          rotationAngle: Int(orientation.rotationAngle),
          maxLongSide: settings.workResolution ? CaptureSettings.workLongSide : nil
        )
      } else {
        video = try VideoFileWriter(url: url)
      }
      let telemetry = try TelemetryWriter(url: folder.appendingPathComponent("\(name).telemetry.jsonl"))
      var lidar: LidarFileWriter?
      if camera.hasDepth {
        lidar = try LidarFileWriter(url: folder.appendingPathComponent("\(name).lidar.bin"))
      }
      let rotationDeg = orientation.map { Int($0.rotationAngle) } ?? camera.rotationAppliedDeg
      return Part(
        name: name, folder: folder, orientation: orientation, rotationDeg: rotationDeg, video: video,
        telemetry: telemetry, lidar: lidar, counters: Counters()
      )
    } catch {
      try? FileManager.default.removeItem(at: folder)
      throw error
    }
  }

  /// Finishes `part`'s files in the background; `stop()` awaits the Task. `link` makes it the previous part.
  private func endPart(_ part: Part, link: Bool = true) {
    if link { previousName = part.name }
    let task = Task {
      _ = await part.video.finish()
      await withCheckedContinuation { (continuation: CheckedContinuation<Void, Never>) in
        queue.async {
          self.finalize(part)
          continuation.resume()
        }
      }
    }
    finishTasks.append(task)
  }

  /// Header if still missing, end line, close the files, or delete an empty part.
  private func finalize(_ part: Part) {
    if part.counters.frames > 0, !part.headerWritten { writeHeader(part) }
    let c = part.counters
    part.telemetry.finish(
      TelemetryEnd(
        t: HostClock.now(), frames: c.frames, drops: c.drops, imu: c.imu, gps: c.gps,
        lidarFrames: c.lidarFrames
      )
    )
    part.lidar?.finish()
    let endT = HostClock.now()
    part.timings?.finish(t: endT, sourceFrames: c.frames)
    part.live?.finish(t: endT)
    part.resources?.finish(t: endT)
    part.stages?.finish(t: endT)
    if c.frames > 0 { exportFolder = part.folder }
    if c.frames == 0 {
      try? FileManager.default.removeItem(at: part.folder)
      print("[CaptureFeed] no frames, removed \(part.name)")
    } else {
      print(
        "[CaptureFeed] saved \(part.name) (part \(part.number), \(part.orientation?.rawValue ?? "as delivered")): "
          + "\(c.frames) frames, \(c.drops) drops"
      )
    }
  }

  private func writeHeader(_ part: Part) {
    guard !part.headerWritten, let camera, let size = part.video.outputSize,
      let firstFrame = part.video.firstFrameHostTime, let motionInfo
    else { return }
    part.headerWritten = true

    let now = HostClock.now()
    let motionClock: String
    if let last = motion?.lastTimestamp, abs(last - now) < Self.clockTolerance {
      motionClock = "host"
    } else {
      motionClock = "unknown"
    }
    let notes =
      camera.source == .meta
      ? "Meta glasses recording: imu and gps are the phone's, not the head's. Frame t is the phone's arrival time."
      : ""
    let name = part.name
    part.telemetry.writeHeader(
      TelemetryHeader(
        name: name,
        device: DeviceInfo.telemetryDevice(),
        start: .init(hostT: startHostT, utc: startUTC),
        clocks: .init(
          videoPts: videoClock ?? "unknown", motion: motionClock,
          depth: camera.hasDepth ? (depthClock ?? "unknown") : nil, checkedOnDevice: true
        ),
        mount: .init(
          location: settings.location.rawValue, side: settings.side.rawValue,
          userHeightM: settings.userHeightM, notes: notes
        ),
        camera: .init(
          deviceType: camera.deviceType, position: camera.position, uniqueID: camera.uniqueID,
          formatW: camera.formatW, formatH: camera.formatH, fieldOfViewDeg: camera.fieldOfViewDeg,
          geometricDistortionCorrection: camera.geometricDistortionCorrection,
          stabilization: camera.stabilization, zoom: camera.zoom, hdr: camera.hdr,
          colorSpace: camera.colorSpace, intrinsicsDelivery: camera.intrinsicsDelivery,
          lensCalibration: lensCalibration
        ),
        video: .init(
          file: "\(name).mov", codec: part.video.codec, w: size.w, h: size.h, fps: camera.fps,
          orientation: part.orientation, rotationAppliedDeg: part.rotationDeg,
          firstFrameHostT: firstFrame
        ),
        motion: .init(rateHz: motionInfo.rateHz, referenceFrame: motionInfo.referenceFrame),
        location: .init(),
        lidar: camera.arkit == nil
          ? TelemetryHeader.Lidar(enabled: camera.hasDepth, file: camera.hasDepth ? "\(name).lidar.bin" : nil)
          : nil,
        segment: .init(session: sessionName ?? name, part: part.number, previous: part.number > 1 ? previousName : nil),
        depth: camera.arkit == nil
          ? nil
          : TelemetryHeader.Depth(
            enabled: camera.hasDepth, sensor: "arkit", file: camera.hasDepth ? "\(name).lidar.bin" : nil
          ),
        arkit: camera.arkit,
        arkitUnavailable: camera.arkitUnavailable
      )
    )
  }

  private func bufferSize(_ sampleBuffer: CMSampleBuffer) -> (w: Int, h: Int)? {
    guard let pixelBuffer = CMSampleBufferGetImageBuffer(sampleBuffer) else { return nil }
    return (CVPixelBufferGetWidth(pixelBuffer), CVPixelBufferGetHeight(pixelBuffer))
  }
}
