//
//  ARKitCapture.swift
//  HackEye
//
//  The ARKit capture backend (HKA26.2, contract `common/docs/device-parity.md` section 5). It replaces the
//  AVCapture session of `CameraIphone` on the Wide camera wherever world tracking runs (HKA26.3): an `ARSession` with
//  world tracking delivers the same `CameraEvent`s, so the recording workflow stays as it is.
//
//  - Frames: `ARFrame.capturedImage` (420f, sensor-landscape like the AVCapture buffers, so the writers rotate
//    it with the same code) wrapped by `ARKitSampleBuffer`; K from `ARFrame.camera.intrinsics`.
//  - Depth: `ARFrame.sceneDepth` (depth + confidence) as `DepthFrame(arkit:)`.
//  - Pose and planes: `ARKitFrameInfo` on every frame, `CameraEvent.plane` for plane anchors.
//  - Time: `ARFrame.timestamp` through `ARKitClock` (host clock).
//

import ARKit
import CoreMedia
import CoreVideo
import Foundation

public nonisolated final class ARKitCapture: NSObject, ARSessionDelegate, @unchecked Sendable {
  public static var isSupported: Bool { ARWorldTrackingConfiguration.isSupported }

  /// The header's `arkit` block for this session.
  public let info: ARKitCaptureInfo
  /// Pixel size of the video format (sensor landscape).
  public let imageSize: (w: Int, h: Int)
  public let fps: Int

  private let session = ARSession()
  private let configuration: ARWorldTrackingConfiguration
  private let queue = DispatchQueue(label: "camera.arkit.session.queue")
  private let events: @Sendable (CameraEvent) -> Void
  private let orientation: DeviceOrientationBox
  private let clock: ARKitClock
  /// Called once when the session fails (`didFailWithError`), after the interruption event.
  private let onFailure: @Sendable () -> Void

  // Plane state, touched only on `queue` (the session's delegate queue).
  private var knownPlanes: [UUID: TelemetryPlane] = [:]
  private var lastPlaneEmit: [UUID: Double] = [:]
  private static let planeUpdateInterval = 0.5

  init(
    orientation: DeviceOrientationBox, events: @escaping @Sendable (CameraEvent) -> Void,
    recording: Bool = true, onFailure: @escaping @Sendable () -> Void = {}
  ) {
    self.onFailure = onFailure
    self.orientation = orientation
    self.events = events
    let clock = ARKitClock.measure()
    self.clock = clock

    let config = ARWorldTrackingConfiguration()
    config.worldAlignment = .gravity
    config.planeDetection = ARKitVideoFormat.planeDetection(recording: recording)
    let sceneDepth = ARWorldTrackingConfiguration.supportsFrameSemantics(.sceneDepth)
    if sceneDepth {
      config.frameSemantics = .sceneDepth
    }

    // The video format (`ARKitVideoFormat.choose`): recording keeps the default (the 4:3 one), a 60 fps default
    // replaced by its 30 fps variant of the same size (the default is written to the header then); live-only
    // runs take the smallest 30 fps format the models still read without upscaling (26.4.13).
    let defaultFormat = config.videoFormat
    let supported = ARWorldTrackingConfiguration.supportedVideoFormats
    let pick = ARKitVideoFormat.choose(
      defaultFormat: ARKitVideoFormat.candidate(defaultFormat), candidates: supported.map(ARKitVideoFormat.candidate),
      recording: recording, needs: ARKitVideoFormat.Needs.bundled())
    var chosen = defaultFormat
    var replacedDefault: [Int]?
    if let format = supported.first(where: { ARKitVideoFormat.candidate($0) == pick }),
      ARKitVideoFormat.candidate(format) != ARKitVideoFormat.candidate(defaultFormat)
    {
      chosen = format
      config.videoFormat = format
      if recording {
        replacedDefault = [
          Int(defaultFormat.imageResolution.width), Int(defaultFormat.imageResolution.height),
          defaultFormat.framesPerSecond,
        ]
      }
    }
    // One line per session: what the device offers and what was chosen (26.4.13 device check).
    let offered = supported.map {
      "\(Int($0.imageResolution.width))x\(Int($0.imageResolution.height))@\($0.framesPerSecond)"
        + ($0.captureDeviceType == .builtInWideAngleCamera && $0.captureDevicePosition == .back ? "" : "*")
    }
    print(
      "[ARKitFormat] recording=\(recording) chosen=\(Int(chosen.imageResolution.width))x"
        + "\(Int(chosen.imageResolution.height))@\(chosen.framesPerSecond) offered=\(offered.joined(separator: ","))")
    let w = Int(chosen.imageResolution.width)
    let h = Int(chosen.imageResolution.height)
    imageSize = (w, h)
    fps = chosen.framesPerSecond
    info = ARKitCaptureInfo(
      format: [w, h, chosen.framesPerSecond], sceneDepth: sceneDepth,
      clockOffsetS: clock.offsetS == 0 ? nil : clock.offsetS, defaultFormat: replacedDefault
    )
    self.configuration = config
    super.init()
    session.delegate = self
    session.delegateQueue = queue
  }

  public func start() {
    session.run(configuration, options: [.resetTracking, .removeExistingAnchors])
  }

  public func stop() {
    session.pause()
    queue.async {
      self.knownPlanes.removeAll()
      self.lastPlaneEmit.removeAll()
    }
  }

  /// The description for recording headers. `uniqueID` is the wide camera's.
  public func captureInfo(uniqueID: String, orientation: VideoOrientation) -> CameraCaptureInfo {
    CameraCaptureInfo(
      source: .iphone, deviceType: "builtInWideAngleCamera", position: "back", uniqueID: uniqueID,
      formatW: imageSize.w, formatH: imageSize.h, fieldOfViewDeg: nil, geometricDistortionCorrection: nil,
      stabilization: "unknown", zoom: 1.0, hdr: nil, colorSpace: nil, intrinsicsDelivery: true,
      fps: Double(fps), orientation: orientation, rotationAppliedDeg: 0, hasDepth: info.sceneDepth,
      arkit: info
    )
  }

  // MARK: - ARSessionDelegate

  public func session(_ session: ARSession, didUpdate frame: ARFrame) {
    let hostTime = clock.hostSeconds(frame.timestamp)
    let camera = frame.camera
    let k = camera.intrinsics
    guard
      let sampleBuffer = ARKitSampleBuffer.make(
        pixelBuffer: frame.capturedImage, hostTime: hostTime, intrinsics: k,
        exposureDuration: camera.exposureDuration
      )
    else {
      events(.drop(hostTime: hostTime, reason: "sampleBufferFailed"))
      return
    }

    var depth: DepthFrame?
    if let sceneDepth = frame.sceneDepth {
      let map = ARKitDepthMap(
        depthMap: sceneDepth.depthMap, confidenceMap: sceneDepth.confidenceMap,
        fx: k.columns.0.x, fy: k.columns.1.y, cx: k.columns.2.x, cy: k.columns.2.y,
        imageW: CVPixelBufferGetWidth(frame.capturedImage), imageH: CVPixelBufferGetHeight(frame.capturedImage)
      )
      depth = DepthFrame(arkit: map, hostTime: hostTime)
    }

    let (tracking, reason) = Self.trackingNames(camera.trackingState)
    let pose = ARKitFrameInfo(T: ARKitMatrix.columnMajor(camera.transform), tracking: tracking, reason: reason)
    events(
      .frame(
        CameraFrame(
          sampleBuffer: sampleBuffer, hostTime: hostTime, depth: depth, lensPosition: nil,
          deviceOrientation: orientation.value, arkit: pose
        )
      )
    )
  }

  public func session(_ session: ARSession, didAdd anchors: [ARAnchor]) {
    planes(anchors, event: .add)
  }

  public func session(_ session: ARSession, didUpdate anchors: [ARAnchor]) {
    planes(anchors, event: .update)
  }

  public func session(_ session: ARSession, didRemove anchors: [ARAnchor]) {
    let now = HostClock.now()
    for case let anchor as ARPlaneAnchor in anchors {
      lastPlaneEmit[anchor.identifier] = nil
      guard var last = knownPlanes.removeValue(forKey: anchor.identifier) else { continue }
      last.event = .remove
      last.t = now
      events(.plane(last))
    }
  }

  public func sessionWasInterrupted(_ session: ARSession) {
    events(.interruption(hostTime: HostClock.now(), began: true, reason: "arSessionInterrupted"))
  }

  public func sessionInterruptionEnded(_ session: ARSession) {
    events(.interruption(hostTime: HostClock.now(), began: false, reason: "ended"))
  }

  public func session(_ session: ARSession, didFailWithError error: Error) {
    events(
      .interruption(
        hostTime: HostClock.now(), began: true, reason: "runtimeError: \(error.localizedDescription)"
      )
    )
    onFailure()
  }

  // MARK: - Helpers

  /// Adds are always written; updates at most every 0.5 s per anchor (2 Hz).
  private func planes(_ anchors: [ARAnchor], event: TelemetryPlane.Event) {
    let now = HostClock.now()
    for case let anchor as ARPlaneAnchor in anchors {
      let record = Self.record(for: anchor, event: event, t: now)
      knownPlanes[anchor.identifier] = record
      if event == .update, let last = lastPlaneEmit[anchor.identifier], now - last < Self.planeUpdateInterval {
        continue
      }
      lastPlaneEmit[anchor.identifier] = now
      events(.plane(record))
    }
  }

  private static func record(for anchor: ARPlaneAnchor, event: TelemetryPlane.Event, t: Double) -> TelemetryPlane {
    let extent = anchor.planeExtent
    return TelemetryPlane(
      t: t, id: anchor.identifier.uuidString, event: event,
      center: [anchor.center.x, anchor.center.y, anchor.center.z],
      extent: [extent.width, extent.height],
      T: ARKitMatrix.columnMajor(anchor.transform),
      alignment: anchor.alignment == .horizontal ? "horizontal" : "vertical",
      classification: classificationName(anchor)
    )
  }

  private static func classificationName(_ anchor: ARPlaneAnchor) -> String {
    switch anchor.classification {
      case .floor: return "floor"
      case .wall: return "wall"
      case .ceiling: return "ceiling"
      case .table: return "table"
      case .seat: return "seat"
      case .door: return "door"
      case .window: return "window"
      default: return "none"
    }
  }

  static func trackingNames(_ state: ARCamera.TrackingState) -> (tracking: String, reason: String?) {
    switch state {
      case .normal:
        return ("normal", nil)
      case .notAvailable:
        return ("notAvailable", nil)
      case .limited(let reason):
        switch reason {
          case .initializing: return ("limited", "initializing")
          case .excessiveMotion: return ("limited", "excessiveMotion")
          case .insufficientFeatures: return ("limited", "insufficientFeatures")
          case .relocalizing: return ("limited", "relocalizing")
          @unknown default: return ("limited", "unknown")
        }
    }
  }
}
