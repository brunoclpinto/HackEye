//
//  ARKitRecords.swift
//  HackEye
//
//  Value types of the ARKit recording mode (HKA26.2, contract `common/docs/device-parity.md` section 5): the
//  header `arkit` block, the `arpose` and `plane` telemetry lines, the per-frame pose and the depth map as
//  delivered by `sceneDepth`.
//

import CoreVideo
import Foundation
import simd

// MARK: - Header block

/// Why a session runs on AVCapture instead of ARKit (HKA26.3), written as `arkitUnavailable` in the telemetry,
/// timings and live headers. Absent when ARKit runs.
public nonisolated enum ARKitUnavailable: String, Codable, Sendable {
  /// `ARWorldTrackingConfiguration.isSupported` is false.
  case unsupported
  /// Not the Wide camera.
  case camera
  /// The `ARSession` failed (`didFailWithError`) and the camera restarted on AVCapture.
  case sessionFailed

  /// The backend for a camera: ARKit on the Wide camera where world tracking is supported and the session
  /// has not failed; otherwise AVCapture with the reason.
  public static func backend(
    isWideCamera: Bool, arkitSupported: Bool, sessionFailed: Bool
  ) -> ARKitUnavailable? {
    if sessionFailed { return .sessionFailed }
    if !isWideCamera { return .camera }
    if !arkitSupported { return .unsupported }
    return nil
  }
}

/// The header's `arkit` block (contract section 5). `format` is `[width, height, fps]` of the ARKit video format
/// in use (sensor landscape pixels).
public nonisolated struct ARKitCaptureInfo: Codable, Sendable, Equatable {
  public var format: [Int]
  public var worldAlignment = "gravity"
  public var sceneDepth: Bool
  public var planeDetection = "horizontal"
  /// Added to `ARFrame.timestamp` to get host seconds; left out when 0 (the usual case, see `ARKitClock`).
  public var clockOffsetS: Double?
  /// The format ARKit offered by default, only when it was replaced by its 30 fps variant of the same size.
  public var defaultFormat: [Int]?

  public init(
    format: [Int], worldAlignment: String = "gravity", sceneDepth: Bool,
    planeDetection: String = "horizontal", clockOffsetS: Double? = nil, defaultFormat: [Int]? = nil
  ) {
    self.format = format
    self.worldAlignment = worldAlignment
    self.sceneDepth = sceneDepth
    self.planeDetection = planeDetection
    self.clockOffsetS = clockOffsetS
    self.defaultFormat = defaultFormat
  }
}

// MARK: - Clock

/// Converts `ARFrame.timestamp` to host seconds.
///
/// `ARFrame.timestamp` is on the `ProcessInfo.systemUptime` base (`mach_absolute_time`, no sleep), which is the
/// base of `CMClockGetHostTimeClock()`, so the conversion is the identity. It is measured once at the start
/// (`HostClock.now() - systemUptime`): a difference under 50 ms is the two reads not being simultaneous and is
/// ignored; a larger one is kept as a constant offset and written to the header (`arkit.clockOffsetS`).
public nonisolated struct ARKitClock: Sendable, Equatable {
  public let offsetS: Double

  public init(offsetS: Double) {
    self.offsetS = offsetS
  }

  public static let identityTolerance = 0.05

  public static func measure(
    hostNow: Double = HostClock.now(), systemUptime: Double = ProcessInfo.processInfo.systemUptime
  ) -> ARKitClock {
    let difference = hostNow - systemUptime
    return ARKitClock(offsetS: abs(difference) < identityTolerance ? 0 : difference)
  }

  public func hostSeconds(_ frameTimestamp: Double) -> Double {
    frameTimestamp + offsetS
  }
}

// MARK: - Matrices

public nonisolated enum ARKitMatrix {
  /// 16 floats, column-major (column 0 first), as `simd_float4x4` is laid out.
  public static func columnMajor(_ m: simd_float4x4) -> [Float] {
    [
      m.columns.0.x, m.columns.0.y, m.columns.0.z, m.columns.0.w,
      m.columns.1.x, m.columns.1.y, m.columns.1.z, m.columns.1.w,
      m.columns.2.x, m.columns.2.y, m.columns.2.z, m.columns.2.w,
      m.columns.3.x, m.columns.3.y, m.columns.3.z, m.columns.3.w,
    ]
  }
}

// MARK: - Per frame

/// Pose and tracking state of one `ARFrame` (becomes an `arpose` line).
public nonisolated struct ARKitFrameInfo: Sendable, Equatable {
  /// Camera-to-world, 16 floats column-major.
  public var T: [Float]
  /// `normal`, `limited` or `notAvailable`.
  public var tracking: String
  /// `initializing`, `excessiveMotion`, `insufficientFeatures`, `relocalizing`; nil unless `limited`.
  public var reason: String?

  public init(T: [Float], tracking: String, reason: String? = nil) {
    self.T = T
    self.tracking = tracking
    self.reason = reason
  }
}

/// `ARFrame.sceneDepth` as delivered: Float32 metres in the sensor's native orientation, plus the confidence
/// map (0 low, 1 medium, 2 high) and the intrinsics of the colour image (`imageW` x `imageH`), which the depth
/// map is scaled from.
public nonisolated struct ARKitDepthMap: @unchecked Sendable {
  public let depthMap: CVPixelBuffer
  public let confidenceMap: CVPixelBuffer?
  public let fx: Float
  public let fy: Float
  public let cx: Float
  public let cy: Float
  public let imageW: Int
  public let imageH: Int

  public init(
    depthMap: CVPixelBuffer, confidenceMap: CVPixelBuffer?, fx: Float, fy: Float, cx: Float, cy: Float,
    imageW: Int, imageH: Int
  ) {
    self.depthMap = depthMap
    self.confidenceMap = confidenceMap
    self.fx = fx
    self.fy = fy
    self.cx = cx
    self.cy = cy
    self.imageW = imageW
    self.imageH = imageH
  }
}

// MARK: - Telemetry lines

/// `arpose`: one line per video frame (contract section 5). `reason` is written as `null` when absent.
public nonisolated struct TelemetryARPose: Codable, Sendable, Equatable {
  public var type = "arpose"
  public var t: Double
  /// Camera-to-world, 16 floats column-major.
  public var T: [Float]
  public var tracking: String
  public var reason: String?

  public init(t: Double, T: [Float], tracking: String, reason: String? = nil) {
    self.t = t
    self.T = T
    self.tracking = tracking
    self.reason = reason
  }

  private enum CodingKeys: String, CodingKey {
    case type, t, T, tracking, reason
  }

  public func encode(to encoder: Encoder) throws {
    var container = encoder.container(keyedBy: CodingKeys.self)
    try container.encode(type, forKey: .type)
    try container.encode(t, forKey: .t)
    try container.encode(T, forKey: .T)
    try container.encode(tracking, forKey: .tracking)
    try container.encode(reason, forKey: .reason)
  }
}

/// `plane`: a plane anchor added, updated (throttled to 2 Hz per anchor) or removed (contract section 5).
public nonisolated struct TelemetryPlane: Codable, Sendable, Equatable {
  public enum Event: String, Codable, Sendable {
    case add
    case update
    case remove
  }

  public var type = "plane"
  public var t: Double
  /// The anchor's UUID.
  public var id: String
  public var event: Event
  /// `ARPlaneAnchor.center`, in the anchor's own coordinates.
  public var center: [Float]
  /// `[x, z]` = `ARPlaneAnchor.planeExtent` width and height.
  public var extent: [Float]
  /// The anchor's transform (anchor-to-world), 16 floats column-major.
  public var T: [Float]
  public var alignment: String
  /// `floor`, `wall`, `ceiling`, `table`, `seat`, `door`, `window` or `none`.
  public var classification: String

  public init(
    t: Double, id: String, event: Event, center: [Float], extent: [Float], T: [Float],
    alignment: String = "horizontal", classification: String
  ) {
    self.t = t
    self.id = id
    self.event = event
    self.center = center
    self.extent = extent
    self.T = T
    self.alignment = alignment
    self.classification = classification
  }
}
