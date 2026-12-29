//
//  FeedWorkflow.swift
//  HackEye
//
//  Contracts between the cameras and the workflows that consume their feed (plan: docs/plans/v26.1.1.md).
//  Cameras deliver `CameraEvent`s off the main actor; `FeedWorkflowHub` fans them out to every active
//  workflow. Each workflow returns from `consume` at once and does its work on its own queue, so several
//  workflows run side by side without slowing the camera.
//

import AVFoundation
import CoreMedia

// MARK: - Host clock

/// Host time in seconds: the `CMClockGetHostTimeClock()` / `mach_absolute_time` base used by every
/// recording timestamp (Lab spec section 3).
public nonisolated enum HostClock {
  public static func now() -> Double {
    CMClockGetTime(CMClockGetHostTimeClock()).seconds
  }

  /// Converts `time` on `clock` (for example a capture session's synchronization clock) to host seconds.
  public static func seconds(_ time: CMTime, on clock: CMClock?) -> Double {
    guard let clock else { return time.seconds }
    return CMSyncConvertTime(time, from: clock, to: CMClockGetHostTimeClock()).seconds
  }

  /// UTC timestamp as ISO 8601 with milliseconds, for example `2026-11-30T10:15:00.123Z`.
  public static func utcString(_ date: Date) -> String {
    date.formatted(
      Date.ISO8601FormatStyle(includingFractionalSeconds: true, timeZone: .gmt)
    )
  }
}

// MARK: - Orientation

/// Orientation of the written (upright) frames. Names follow `UIDeviceOrientation`: `landscapeLeft` is the
/// phone turned with its top to the left (home side on the right), which is the back camera's native,
/// unrotated sensor orientation.
public nonisolated enum VideoOrientation: String, Codable, Sendable {
  case portrait
  case portraitUpsideDown
  case landscapeLeft
  case landscapeRight

  /// Maps an `AVCaptureConnection.videoRotationAngle` (back camera) to the orientation it produces.
  public init?(rotationAngle: CGFloat) {
    switch Int(rotationAngle.rounded()) {
      case 0, 360: self = .landscapeLeft
      case 90: self = .portrait
      case 180: self = .landscapeRight
      case 270: self = .portraitUpsideDown
      default: return nil
    }
  }

  /// The `videoRotationAngle` (back camera) that produces this orientation.
  public var rotationAngle: CGFloat {
    switch self {
      case .landscapeLeft: return 0
      case .portrait: return 90
      case .landscapeRight: return 180
      case .portraitUpsideDown: return 270
    }
  }
}

// MARK: - Frames and events

/// One synchronised LiDAR depth map. Exactly one of `depthData` (AVFoundation: sensor orientation, unfiltered,
/// `DepthFloat16` metres) and `arkit` (ARKit `sceneDepth`: Float32 metres + confidence) is set.
public nonisolated struct DepthFrame: @unchecked Sendable {
  public let depthData: AVDepthData?
  /// ARKit `sceneDepth` (HKA26.2), in the sensor's native orientation like the video.
  public let arkit: ARKitDepthMap?
  /// Host time of the depth map.
  public let hostTime: Double

  public init(depthData: AVDepthData, hostTime: Double) {
    self.depthData = depthData
    self.arkit = nil
    self.hostTime = hostTime
  }

  public init(arkit: ARKitDepthMap, hostTime: Double) {
    self.depthData = nil
    self.arkit = arkit
    self.hostTime = hostTime
  }
}

/// One video frame from any camera.
/// iPhone: the sample buffer is in the sensor's native (landscape) orientation; `deviceOrientation` says how the
/// phone was held. Meta: as the glasses deliver it, which may be a compressed (not decoded) buffer.
public nonisolated struct CameraFrame: @unchecked Sendable {
  public let sampleBuffer: CMSampleBuffer
  /// iPhone: presentation time converted to host time. Meta: host time when the phone received the frame.
  public let hostTime: Double
  /// The LiDAR depth map synchronised with this frame, if any.
  public let depth: DepthFrame?
  /// `AVCaptureDevice.lensPosition` (0 = closest focus, 1 = farthest) when the frame was delivered; iPhone only.
  public let lensPosition: Float?
  /// The phone's orientation when this frame was captured (iPhone). The pixels themselves stay in the sensor's
  /// native orientation (rotation angle 0); a workflow that wants upright pixels rotates them to this orientation.
  /// A recording starts a new part when it changes (plan v26.1.1, changes 1 and 2). Nil for Meta.
  public let deviceOrientation: VideoOrientation?
  /// ARKit mode only (HKA26.2): the camera pose and tracking state of this frame. For ARKit the sample buffer
  /// wraps `ARFrame.capturedImage` (see `ARKitSampleBuffer`), so the writers see an ordinary frame.
  public let arkit: ARKitFrameInfo?

  public init(
    sampleBuffer: CMSampleBuffer, hostTime: Double, depth: DepthFrame? = nil, lensPosition: Float? = nil,
    deviceOrientation: VideoOrientation? = nil, arkit: ARKitFrameInfo? = nil
  ) {
    self.sampleBuffer = sampleBuffer
    self.hostTime = hostTime
    self.depth = depth
    self.lensPosition = lensPosition
    self.deviceOrientation = deviceOrientation
    self.arkit = arkit
  }
}

/// Everything a camera reports while connected.
public nonisolated enum CameraEvent: @unchecked Sendable {
  case frame(CameraFrame)
  /// A frame the capture output dropped, with the reason (for example `outOfBuffers`, `frameWasLate`).
  case drop(hostTime: Double, reason: String)
  /// The capture session was interrupted (`began == true`) or resumed.
  case interruption(hostTime: Double, began: Bool, reason: String)
  /// The device turned. Frames follow it; their own `orientation` says when the pixels changed.
  case orientationChanged(hostTime: Double, orientation: VideoOrientation)
  /// ARKit mode only: a horizontal plane anchor was added, updated (throttled to 2 Hz per anchor) or removed.
  case plane(TelemetryPlane)
}

// MARK: - Capture description

/// The active capture configuration of a camera, for recording headers (Lab spec 4.1 `camera` and `video`).
public nonisolated struct CameraCaptureInfo: Sendable {
  public enum Source: String, Sendable {
    case iphone
    case meta
  }

  public var source: Source
  /// `AVCaptureDevice.DeviceType` raw name without the prefix (`builtInWideAngleCamera`,
  /// `builtInLiDARDepthCamera`, ...), or `metaGlasses`.
  public var deviceType: String
  /// `back` for iPhone cameras, `glasses` for Meta.
  public var position: String
  public var uniqueID: String
  /// `activeFormat` dimensions in sensor orientation (landscape). Meta: the stream size.
  public var formatW: Int
  public var formatH: Int
  /// `activeFormat.videoFieldOfView` (horizontal, sensor landscape).
  public var fieldOfViewDeg: Double?
  public var geometricDistortionCorrection: Bool?
  /// `off` on iPhone (always), `unknown` on Meta.
  public var stabilization: String
  public var zoom: Double?
  public var hdr: Bool?
  public var colorSpace: String?
  /// Whether `K` is delivered with each frame.
  public var intrinsicsDelivery: Bool
  /// Nominal frame rate.
  public var fps: Double
  /// The phone's orientation when the description was taken (each frame carries its own). Nil for Meta.
  public var orientation: VideoOrientation?
  public var rotationAppliedDeg: Int
  /// LiDAR depth is delivered with the frames.
  public var hasDepth: Bool
  /// Set when the frames come from an ARKit session (HKA26.2): the header gets `depth.sensor = "arkit"` and
  /// an `arkit` block.
  public var arkit: ARKitCaptureInfo?
  /// Set when the session runs on AVCapture although ARKit is the default (HKA26.3).
  public var arkitUnavailable: ARKitUnavailable?

  public init(
    source: Source, deviceType: String, position: String, uniqueID: String,
    formatW: Int, formatH: Int, fieldOfViewDeg: Double?, geometricDistortionCorrection: Bool?,
    stabilization: String, zoom: Double?, hdr: Bool?, colorSpace: String?,
    intrinsicsDelivery: Bool, fps: Double, orientation: VideoOrientation?,
    rotationAppliedDeg: Int, hasDepth: Bool, arkit: ARKitCaptureInfo? = nil,
    arkitUnavailable: ARKitUnavailable? = nil
  ) {
    self.source = source
    self.deviceType = deviceType
    self.position = position
    self.uniqueID = uniqueID
    self.formatW = formatW
    self.formatH = formatH
    self.fieldOfViewDeg = fieldOfViewDeg
    self.geometricDistortionCorrection = geometricDistortionCorrection
    self.stabilization = stabilization
    self.zoom = zoom
    self.hdr = hdr
    self.colorSpace = colorSpace
    self.intrinsicsDelivery = intrinsicsDelivery
    self.fps = fps
    self.orientation = orientation
    self.rotationAppliedDeg = rotationAppliedDeg
    self.hasDepth = hasDepth
    self.arkit = arkit
    self.arkitUnavailable = arkitUnavailable
  }
}

// MARK: - Workflow

/// A workflow fed by the camera stream. Several can run side by side.
public nonisolated protocol FeedWorkflow: AnyObject, Sendable {
  var id: String { get }
  /// Called once the camera is started, with its locked configuration.
  func start(camera: CameraCaptureInfo) async throws
  /// Called on the camera's queue for every event. Must return at once; do the work on your own queue.
  func consume(_ event: CameraEvent)
  /// Ends the workflow's session (for a recording: finish the files). Safe to call when not started.
  func stop() async
}

// MARK: - Hub

/// Fans camera events out to every active workflow.
public nonisolated final class FeedWorkflowHub: @unchecked Sendable {
  private let lock = NSLock()
  private var workflows: [any FeedWorkflow] = []
  private var active: [any FeedWorkflow] = []

  public init() {}

  /// Replaces the registered workflows. Takes effect at the next `start`.
  public func setWorkflows(_ workflows: [any FeedWorkflow]) {
    lock.withLock { self.workflows = workflows }
  }

  /// Starts every registered workflow concurrently. A workflow that fails to start is left out.
  public func start(camera: CameraCaptureInfo) async {
    await stop()
    let candidates = lock.withLock { workflows }
    var started: [any FeedWorkflow] = []
    await withTaskGroup(of: (any FeedWorkflow)?.self) { group in
      for workflow in candidates {
        group.addTask {
          do {
            try await workflow.start(camera: camera)
            return workflow
          } catch {
            print("[FeedWorkflowHub] \(workflow.id) failed to start: \(error)")
            return nil
          }
        }
      }
      for await workflow in group {
        if let workflow { started.append(workflow) }
      }
    }
    lock.withLock { active = started }
  }

  /// Stops every active workflow concurrently.
  public func stop() async {
    let running = lock.withLock { () -> [any FeedWorkflow] in
      let running = active
      active = []
      return running
    }
    await withTaskGroup(of: Void.self) { group in
      for workflow in running {
        group.addTask { await workflow.stop() }
      }
    }
  }

  /// Delivers one event to every active workflow. Called on the camera's queue.
  public func consume(_ event: CameraEvent) {
    let running = lock.withLock { active }
    for workflow in running {
      workflow.consume(event)
    }
  }

  /// A sendable closure to hand to `Camera.connect(events:)`.
  public var sink: @Sendable (CameraEvent) -> Void {
    { [weak self] event in self?.consume(event) }
  }
}
