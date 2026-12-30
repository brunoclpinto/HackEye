//
//  Camera.iphone.swift
//  HackEye
//
//  Created by Bruno Pinto on 25/02/2026.
//

import AVFoundation
import CoreImage
internal import UIKit

/// Readable name of a dropped-frame reason attachment (`FrameWasLate` becomes `frameWasLate`).
nonisolated private func droppedReasonName(_ sampleBuffer: CMSampleBuffer) -> String {
  guard
    let reason = CMGetAttachment(
      sampleBuffer, key: kCMSampleBufferAttachmentKey_DroppedFrameReason, attachmentModeOut: nil
    ) as? String
  else { return "unknown" }
  if reason == kCMSampleBufferDroppedFrameReason_FrameWasLate as String { return "frameWasLate" }
  if reason == kCMSampleBufferDroppedFrameReason_OutOfBuffers as String { return "outOfBuffers" }
  if reason == kCMSampleBufferDroppedFrameReason_Discontinuity as String { return "discontinuity" }
  return reason
}

/// The phone's current orientation, written by the camera actor and read by the delegates on the output queue.
nonisolated final class DeviceOrientationBox: @unchecked Sendable {
  private let lock = NSLock()
  private var current: VideoOrientation
  
  init(_ orientation: VideoOrientation) { current = orientation }
  
  var value: VideoOrientation {
    get { lock.withLock { current } }
    set { lock.withLock { current = newValue } }
  }
}

nonisolated private final class IphoneCameraOutputDelegate: NSObject, AVCaptureVideoDataOutputSampleBufferDelegate {
  let events: @Sendable (CameraEvent) -> Void
  /// The session's synchronization clock, to convert presentation times to host time.
  let clock: CMClock?
  /// The active capture device, read for `lensPosition` on every frame.
  let device: AVCaptureDevice
  let orientation: DeviceOrientationBox
  
  init(device: AVCaptureDevice, orientation: DeviceOrientationBox, clock: CMClock?, events: @escaping @Sendable (CameraEvent) -> Void) {
    self.device = device
    self.orientation = orientation
    self.clock = clock
    self.events = events
    super.init()
  }
  
  func captureOutput(_ output: AVCaptureOutput,
                     didOutput sampleBuffer: CMSampleBuffer,
                     from connection: AVCaptureConnection) {
    let hostTime = HostClock.seconds(CMSampleBufferGetPresentationTimeStamp(sampleBuffer), on: clock)
    events(.frame(CameraFrame(
      sampleBuffer: sampleBuffer, hostTime: hostTime, lensPosition: Float(device.lensPosition),
      deviceOrientation: orientation.value
    )))
  }

  func captureOutput(_ output: AVCaptureOutput,
                     didDrop sampleBuffer: CMSampleBuffer,
                     from connection: AVCaptureConnection) {
    let hostTime = HostClock.seconds(CMSampleBufferGetPresentationTimeStamp(sampleBuffer), on: clock)
    events(.drop(hostTime: hostTime, reason: droppedReasonName(sampleBuffer)))
  }
}

/// LiDAR device: video and depth arrive together through the synchronizer.
nonisolated private final class IphoneCameraSyncDelegate: NSObject, AVCaptureDataOutputSynchronizerDelegate {
  let events: @Sendable (CameraEvent) -> Void
  let clock: CMClock?
  let videoOutput: AVCaptureVideoDataOutput
  let depthOutput: AVCaptureDepthDataOutput
  /// The active capture device, read for `lensPosition` on every frame.
  let device: AVCaptureDevice
  let orientation: DeviceOrientationBox
  
  init(
    device: AVCaptureDevice,
    orientation: DeviceOrientationBox,
    videoOutput: AVCaptureVideoDataOutput,
    depthOutput: AVCaptureDepthDataOutput,
    clock: CMClock?,
    events: @escaping @Sendable (CameraEvent) -> Void
  ) {
    self.device = device
    self.orientation = orientation
    self.videoOutput = videoOutput
    self.depthOutput = depthOutput
    self.clock = clock
    self.events = events
    super.init()
  }
  
  func dataOutputSynchronizer(_ synchronizer: AVCaptureDataOutputSynchronizer,
                              didOutput synchronizedDataCollection: AVCaptureSynchronizedDataCollection) {
    guard
      let video = synchronizedDataCollection.synchronizedData(for: videoOutput)
        as? AVCaptureSynchronizedSampleBufferData
    else { return }
    
    if video.sampleBufferWasDropped {
      let reason: String
      switch video.droppedReason {
        case .lateData: reason = "frameWasLate"
        case .outOfBuffers: reason = "outOfBuffers"
        case .discontinuity: reason = "discontinuity"
        default: reason = "unknown"
      }
      events(.drop(hostTime: HostClock.seconds(video.timestamp, on: clock), reason: reason))
      return
    }
    
    var depth: DepthFrame?
    if
      let synced = synchronizedDataCollection.synchronizedData(for: depthOutput)
        as? AVCaptureSynchronizedDepthData,
      !synced.depthDataWasDropped
    {
      depth = DepthFrame(depthData: synced.depthData, hostTime: HostClock.seconds(synced.timestamp, on: clock))
    }
    let sampleBuffer = video.sampleBuffer
    let hostTime = HostClock.seconds(CMSampleBufferGetPresentationTimeStamp(sampleBuffer), on: clock)
    events(.frame(CameraFrame(
      sampleBuffer: sampleBuffer, hostTime: hostTime, depth: depth, lensPosition: Float(device.lensPosition),
      deviceOrientation: orientation.value
    )))
  }
}

public actor CameraIphone: Camera {
  public private(set) var state: CameraState = .disconnected(.notInit)
  public let name: String
  public let zoom: String
  
  private let device: AVCaptureDevice
  /// The back LiDAR depth camera, for the Wide entry on a LiDAR iPhone.
  private let lidarDevice: AVCaptureDevice?
  /// The device the session runs on: `device`, or `lidarDevice` while Capture feed is on.
  private var activeDevice: AVCaptureDevice
  private var session: AVCaptureSession?
  private var input: AVCaptureDeviceInput?
  private var output: AVCaptureVideoDataOutput?
  private var videoConnection: AVCaptureConnection?
  private var depthOutput: AVCaptureDepthDataOutput?
  private var synchronizer: AVCaptureDataOutputSynchronizer?
  /// The video delegate, or the synchronizer delegate on the LiDAR device.
  private var delegate: NSObject?
  /// ARKit mode (HKA26.2): replaces `session` and its outputs.
  private var arkit: ARKitCapture?
  /// HKA26.3: why this camera runs on AVCapture instead of ARKit; nil while ARKit runs.
  private var arkitUnavailable: ARKitUnavailable?
  /// Set when the ARSession failed: later connects of this camera stay on AVCapture.
  private var arkitSessionFailed = false
  /// Set when a failed ARSession was replaced by AVCapture and the view model should restart the workflows.
  private var restartedAfterFailure = false
  private var events: (@Sendable (CameraEvent) -> Void)?
  private var rotationCoordinator: AVCaptureDevice.RotationCoordinator?
  private var rotationObservation: NSKeyValueObservation?
  private var notificationTokens: [NSObjectProtocol] = []
  /// The phone's current orientation, shared with the delegates to tag every frame.
  private var orientationBox = DeviceOrientationBox(.portrait)
  /// The last angle reported as `.orientationChanged` (or applied at connect), to avoid duplicates.
  private var lastReportedAngle: CGFloat?
  /// The back-camera angle for the phone's physical orientation; nil when flat or unknown.
  private var deviceAngle: CGFloat?
  private var generatingDeviceOrientation = false
  private let sessionQueue = DispatchQueue(label: "camera.session.queue")
  private var stateContinuations: [AsyncStream<CameraState>.Continuation] = []
  
  init(device: AVCaptureDevice, lidarDevice: AVCaptureDevice? = nil) async {
    self.device = device
    self.lidarDevice = lidarDevice
    self.activeDevice = device
    self.name = await device.deviceType.humanReadable
    self.zoom = await device.deviceType.zoom
  }
  
  public func connect(events: @escaping @Sendable (CameraEvent) -> Void) async {
    switch state {
      case
          .connected,
          .connecting,
          .disconnecting,
          .started,
          .starting,
          .stopped,
          .stopping,
          .forceDisconnect:
        return
      case
          .disconnected:
        break
    }
    
    setState(.connecting)
    guard await AVCaptureDevice.requestAccess(for: .video) else {
      await forceDisconnect()
      setState(.disconnected(.noPermissions))
      return
    }
    
    // ARKit is the session on the Wide camera wherever world tracking runs (HKA26.3), for Capture feed, Live
    // guidance or both. Anything else uses AVCapture, and the reason goes into the headers.
    arkitUnavailable = ARKitUnavailable.backend(
      isWideCamera: device.deviceType == .builtInWideAngleCamera, arkitSupported: ARKitCapture.isSupported,
      sessionFailed: arkitSessionFailed
    )
    if arkitUnavailable == nil {
      await connectARKit(events: events)
      return
    }
    await connectCapture(events: events)
  }

  /// The AVCapture session (the fallback backend).
  private func connectCapture(events: @escaping @Sendable (CameraEvent) -> Void) async {
    // LiDAR whenever the device has one: Live guidance always runs (HKA26.3)
    let useLidar = lidarDevice != nil
    let activeDevice = useLidar ? (lidarDevice ?? device) : device
    self.activeDevice = activeDevice
    activeDevice.configureForRecording(lidar: useLidar)
    
    let session = AVCaptureSession()
    // Keep the format chosen above; the default preset would replace it.
    session.sessionPreset = .inputPriority
    session.beginConfiguration()
    
    guard
      let input = try? AVCaptureDeviceInput(device: activeDevice),
      session.canAddInput(input)
    else {
      session.commitConfiguration()
      await forceDisconnect()
      setState(.disconnected(.noInput))
      return
    }
    session.addInput(input)
    
    let output = AVCaptureVideoDataOutput()
    output.alwaysDiscardsLateVideoFrames = true
    output.videoSettings = [
      kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_420YpCbCr8BiPlanarFullRange
    ]
    
    guard session.canAddOutput(output) else {
      session.commitConfiguration()
      await forceDisconnect()
      setState(.disconnected(.noOutput))
      return
    }
    session.addOutput(output)
    
    var depthOutput: AVCaptureDepthDataOutput?
    if useLidar {
      let depth = AVCaptureDepthDataOutput()
      depth.isFilteringEnabled = false
      depth.alwaysDiscardsLateDepthData = true
      guard session.canAddOutput(depth) else {
        session.commitConfiguration()
        await forceDisconnect()
        setState(.disconnected(.noOutput))
        return
      }
      session.addOutput(depth)
      depthOutput = depth
    }
    
    guard let connection = output.connection(with: .video) else {
      session.commitConfiguration()
      await forceDisconnect()
      setState(.disconnected(.noVideo))
      return
    }
    if connection.isVideoStabilizationSupported {
      connection.preferredVideoStabilizationMode = .off
    }
    if connection.isCameraIntrinsicMatrixDeliverySupported {
      connection.isCameraIntrinsicMatrixDeliveryEnabled = true
    }
    
    // The connection stays in sensor orientation (angle 0) for the whole session: changing it while running
    // stalls the pipeline. Frames are tagged with the phone's orientation instead. The coordinator can lag
    // when the phone is already turned as the screen opens, so the physical orientation is tracked too.
    if connection.isVideoRotationAngleSupported(0) {
      connection.videoRotationAngle = 0
    }
    let physical = await MainActor.run { () -> UIDeviceOrientation in
      UIDevice.current.beginGeneratingDeviceOrientationNotifications()
      return UIDevice.current.orientation
    }
    generatingDeviceOrientation = true
    deviceAngle = Self.rotationAngle(for: physical)
    let coordinator = AVCaptureDevice.RotationCoordinator(device: activeDevice, previewLayer: nil)
    let angle = deviceAngle ?? coordinator.videoRotationAngleForHorizonLevelCapture
    lastReportedAngle = angle
    orientationBox = DeviceOrientationBox(VideoOrientation(rotationAngle: angle) ?? .portrait)
    
    // Depth stays in sensor orientation (rotated in software later).
    if
      let depthConnection = depthOutput?.connection(with: .depthData),
      depthConnection.isVideoRotationAngleSupported(0)
    {
      depthConnection.videoRotationAngle = 0
    }
    
    let outputQueue = DispatchQueue(label: "camera.stream.video.output.queue")
    if let depthOutput {
      let syncDelegate = IphoneCameraSyncDelegate(
        device: activeDevice, orientation: orientationBox, videoOutput: output, depthOutput: depthOutput, clock: session.synchronizationClock, events: events
      )
      let synchronizer = AVCaptureDataOutputSynchronizer(dataOutputs: [output, depthOutput])
      synchronizer.setDelegate(syncDelegate, queue: outputQueue)
      self.synchronizer = synchronizer
      self.delegate = syncDelegate
    } else {
      let videoDelegate = IphoneCameraOutputDelegate(device: activeDevice, orientation: orientationBox, clock: session.synchronizationClock, events: events)
      output.setSampleBufferDelegate(videoDelegate, queue: outputQueue)
      self.delegate = videoDelegate
    }
    
    session.commitConfiguration()
    
    self.session = session
    self.input = input
    self.output = output
    self.depthOutput = depthOutput
    self.videoConnection = connection
    self.events = events
    self.rotationCoordinator = coordinator
    observeRotation(of: coordinator)
    observeSession(session, events: events)
    
    setState(.connected)
  }
  
  public func disconnect() async {
    switch state {
      case
          .connecting,
          .disconnecting,
          .starting,
          .stopping,
          .disconnected:
        return
      case
          .started:
        _ = await stop()
        break
      case
          .forceDisconnect,
          .stopped,
          .connected:
        break
    }
    setState(.disconnecting)
    
    let session = self.session
    if session == nil, arkit == nil {
      setState(.disconnected(.noSession))
      return
    }
    arkit?.stop()
    rotationObservation?.invalidate()
    rotationObservation = nil
    rotationCoordinator = nil
    if generatingDeviceOrientation {
      generatingDeviceOrientation = false
      await MainActor.run { UIDevice.current.endGeneratingDeviceOrientationNotifications() }
    }
    deviceAngle = nil
    lastReportedAngle = nil
    notificationTokens.forEach { NotificationCenter.default.removeObserver($0) }
    notificationTokens = []
    synchronizer?.setDelegate(nil, queue: nil)
    synchronizer = nil
    
    if let session {
      session.beginConfiguration()
      
      if let output {
        output.setSampleBufferDelegate(nil, queue: nil)
      }
      
      if let depthOutput = self.depthOutput { session.removeOutput(depthOutput) }
      if let output = self.output { session.removeOutput(output) }
      if let input = self.input { session.removeInput(input) }
      
      session.commitConfiguration()
    }
    
    self.videoConnection = nil
    self.output = nil
    self.depthOutput = nil
    self.input = nil
    self.delegate = nil
    self.arkit = nil
    self.events = nil
    self.session = nil
    
    setState(.disconnected(nil))
  }
  
  public func start() async {
    switch state {
      case
          .connecting,
          .disconnecting,
          .starting,
          .stopping,
          .disconnected(_),
          .forceDisconnect,
          .started:
        return
      case
          .connected,
          .stopped:
        break
    }
    
    setState(.starting)
    
    if let arkit {
      arkit.start()
      setState(.started)
      return
    }
    guard let session else {
      await forceDisconnect()
      setState(.disconnected(.noSession))
      return
    }
    guard delegate != nil else {
      await forceDisconnect()
      setState(.disconnected(.noDelegate))
      return
    }
    if !session.isRunning {
      session.startRunning()
    }
    
    setState(.started)
  }
  
  public func stop() async {
    switch state {
      case
          .connecting,
          .disconnecting,
          .starting,
          .stopping,
          .disconnected(_),
          .forceDisconnect,
          .stopped,
          .connected:
        return
      case
          .started:
        break
    }
    setState(.stopping)
    
    if let arkit {
      arkit.stop()
      setState(.stopped)
      return
    }
    guard let session else {
      await forceDisconnect()
      setState(.disconnected(.noSession))
      return
    }
    
    guard delegate != nil else {
      await forceDisconnect()
      setState(.disconnected(.noDelegate))
      return
    }
    
    if session.isRunning {
      session.stopRunning()
    }
    
    setState(.stopped)
  }
}

/// Publisher
public extension CameraIphone {
  func stateUpdates() -> AsyncStream<CameraState> {
    AsyncStream { cont in
      stateContinuations.append(cont)
      cont.yield(state) // initial state
    }
  }
  
  private func setState(_ newState: CameraState) {
    state = newState
    stateContinuations.forEach { $0.yield(newState) }
  }
}

/// Support
private extension CameraIphone {
  private func forceDisconnect() async {
    state = .forceDisconnect
    _ = await disconnect()
  }
}

/// Orientation and interruptions
private extension CameraIphone {
  func observeRotation(of coordinator: AVCaptureDevice.RotationCoordinator) {
    rotationObservation = coordinator.observe(\.videoRotationAngleForHorizonLevelCapture, options: [.new]) {
      [weak self] coordinator, _ in
      let angle = coordinator.videoRotationAngleForHorizonLevelCapture
      Task { await self?.rotationAngleChanged(angle) }
    }
  }
  
  func rotationAngleChanged(_ angle: CGFloat) {
    reportAngle(angle)
  }
  
  func deviceOrientationChanged(_ orientation: UIDeviceOrientation) {
    guard let angle = Self.rotationAngle(for: orientation) else { return }
    deviceAngle = angle
    reportAngle(angle)
  }
  
  /// Records a new angle from either source; updates the orientation and emits once per real change.
  func reportAngle(_ angle: CGFloat) {
    guard angle != lastReportedAngle else { return }
    lastReportedAngle = angle
    if let orientation = VideoOrientation(rotationAngle: angle) {
      orientationBox.value = orientation
      events?(.orientationChanged(hostTime: HostClock.now(), orientation: orientation))
    }
  }
  
  /// Back-camera rotation angle for a physical device orientation; nil for faceUp, faceDown, unknown.
  static func rotationAngle(for orientation: UIDeviceOrientation) -> CGFloat? {
    switch orientation {
      case .portrait: return 90
      case .landscapeLeft: return 0
      case .portraitUpsideDown: return 270
      case .landscapeRight: return 180
      default: return nil
    }
  }
  
  /// Follows the phone's physical orientation (also used in ARKit mode, which has no capture session).
  func observeDeviceOrientation() {
    notificationTokens.append(NotificationCenter.default.addObserver(
      forName: UIDevice.orientationDidChangeNotification, object: nil, queue: nil
    ) { [weak self] _ in
      Task { @MainActor in
        let orientation = UIDevice.current.orientation
        await self?.deviceOrientationChanged(orientation)
      }
    })
  }
  
  func observeSession(_ session: AVCaptureSession, events: @escaping @Sendable (CameraEvent) -> Void) {
    let center = NotificationCenter.default
    observeDeviceOrientation()
    notificationTokens.append(center.addObserver(
      forName: AVCaptureSession.wasInterruptedNotification, object: session, queue: nil
    ) { note in
      let raw = note.userInfo?[AVCaptureSessionInterruptionReasonKey] as? Int
      let reason = raw.flatMap { AVCaptureSession.InterruptionReason(rawValue: $0) }
      let name: String
      switch reason {
        case .videoDeviceNotAvailableInBackground: name = "videoDeviceNotAvailableInBackground"
        case .audioDeviceInUseByAnotherClient: name = "audioDeviceInUseByAnotherClient"
        case .videoDeviceInUseByAnotherClient: name = "videoDeviceInUseByAnotherClient"
        case .videoDeviceNotAvailableWithMultipleForegroundApps:
          name = "videoDeviceNotAvailableWithMultipleForegroundApps"
        case .videoDeviceNotAvailableDueToSystemPressure: name = "videoDeviceNotAvailableDueToSystemPressure"
        default: name = "unknown(\(raw.map(String.init) ?? "nil"))"
      }
      events(.interruption(hostTime: HostClock.now(), began: true, reason: name))
    })
    notificationTokens.append(center.addObserver(
      forName: AVCaptureSession.interruptionEndedNotification, object: session, queue: nil
    ) { _ in
      events(.interruption(hostTime: HostClock.now(), began: false, reason: "ended"))
    })
    notificationTokens.append(center.addObserver(
      forName: AVCaptureSession.runtimeErrorNotification, object: session, queue: nil
    ) { note in
      let error = note.userInfo?[AVCaptureSessionErrorKey] as? NSError
      events(.interruption(
        hostTime: HostClock.now(), began: true, reason: "runtimeError: \(error?.localizedDescription ?? "unknown")"
      ))
    })
  }
}

/// Feed description and orientation
public extension CameraIphone {
  func captureInfo() -> CameraCaptureInfo? {
    if let arkit {
      return arkit.captureInfo(uniqueID: device.uniqueID, orientation: orientationBox.value)
    }

    guard let videoConnection else { return nil }
    let format = activeDevice.activeFormat
    let dims = format.videoDimensions
    return CameraCaptureInfo(
      source: .iphone,
      deviceType: activeDevice.deviceType.captureName,
      position: "back",
      uniqueID: activeDevice.uniqueID,
      formatW: Int(dims.width),
      formatH: Int(dims.height),
      fieldOfViewDeg: Double(format.videoFieldOfView),
      geometricDistortionCorrection: activeDevice.isGeometricDistortionCorrectionSupported
        ? activeDevice.isGeometricDistortionCorrectionEnabled : nil,
      stabilization: "off",
      zoom: Double(activeDevice.videoZoomFactor),
      hdr: activeDevice.isVideoHDREnabled,
      colorSpace: activeDevice.activeColorSpace.captureName,
      intrinsicsDelivery: videoConnection.isCameraIntrinsicMatrixDeliveryEnabled,
      fps: 30,
      orientation: orientationBox.value,
      rotationAppliedDeg: 0,
      hasDepth: depthOutput != nil,
      arkitUnavailable: arkitUnavailable
    )
  }
}

/// ARKit recording mode (HKA26.2)
private extension CameraIphone {
  /// Connects the ARKit backend instead of the AVCapture session. The phone's orientation is tracked as in
  /// the normal path (frames are sensor-landscape in both), and every frame is tagged with it.
  func connectARKit(events: @escaping @Sendable (CameraEvent) -> Void) async {
    activeDevice = device
    let physical = await MainActor.run { () -> UIDeviceOrientation in
      UIDevice.current.beginGeneratingDeviceOrientationNotifications()
      return UIDevice.current.orientation
    }
    generatingDeviceOrientation = true
    deviceAngle = Self.rotationAngle(for: physical)
    // The coordinator needs only the device, not a running session.
    let coordinator = AVCaptureDevice.RotationCoordinator(device: device, previewLayer: nil)
    let angle = deviceAngle ?? coordinator.videoRotationAngleForHorizonLevelCapture
    lastReportedAngle = angle
    orientationBox = DeviceOrientationBox(VideoOrientation(rotationAngle: angle) ?? .portrait)
    
    // Plane detection and the full-size video format are for the recording only (26.4.13).
    let recording = CaptureSettings.current().enabled
    let capture = ARKitCapture(orientation: orientationBox, events: events, recording: recording) { [weak self] in
      Task { await self?.arkitSessionDidFail() }
    }
    self.arkit = capture
    self.delegate = capture
    self.events = events
    self.rotationCoordinator = coordinator
    observeRotation(of: coordinator)
    observeDeviceOrientation()
    setState(.connected)
  }

  /// The ARSession failed (`didFailWithError`): tear ARKit down and rebuild the session on AVCapture, marked
  /// `sessionFailed`. The `.stopped` on the way finishes the recording files (the new backend has another
  /// frame size); `.connected` follows and `takeRestartedAfterFailure()` lets the view model start again.
  func arkitSessionDidFail() async {
    guard arkit != nil, state == .started, let events else { return }
    arkitSessionFailed = true
    await disconnect()  // from `.started`: stops (`.stopped` finishes the files), then tears down
    setState(.connecting)
    arkitUnavailable = .sessionFailed
    restartedAfterFailure = true
    await connectCapture(events: events)
    if state != .connected { restartedAfterFailure = false }
  }
}

public extension CameraIphone {
  /// True once after a failed ARSession was replaced by AVCapture: the caller starts the camera and its
  /// workflows again.
  func takeRestartedAfterFailure() -> Bool {
    defer { restartedAfterFailure = false }
    return restartedAfterFailure
  }
}
