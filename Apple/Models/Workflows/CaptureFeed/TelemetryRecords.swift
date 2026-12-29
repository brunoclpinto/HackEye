//
//  TelemetryRecords.swift
//  HackEye
//
//  One Codable type per line of `<name>.telemetry.jsonl` (Lab spec `common/docs/iphone-recording.md`
//  section 4). Field names are the spec's. Optional fields are left out of the JSON when nil.
//

import Foundation

/// The spec identifiers written into the files.
public nonisolated enum RecordingSpec {
  public static let telemetry = "hackeye-iphone-recording/1"
  public static let lidar = "hackeye-iphone-lidar/1"
}

// MARK: - 4.1 header

public nonisolated struct TelemetryHeader: Codable, Sendable {
  public var type = "header"
  public var spec = RecordingSpec.telemetry
  public var name: String
  public var device: Device
  public var start: Start
  public var clocks: Clocks
  public var mount: Mount
  public var camera: Camera
  public var video: Video
  public var motion: Motion
  public var location: Location
  /// v1 depth block (AVCapture LiDAR). Nil in ARKit mode, where `depth` is written instead.
  public var lidar: Lidar?
  /// Parts of one Start..Stop: a new part starts at every orientation change (plan v26.1.1, change 1).
  public var segment: Segment?
  /// ARKit mode (HKA26.2): `{enabled, sensor: "arkit", file}` replaces `lidar`.
  public var depth: Depth?
  /// ARKit mode (HKA26.2): format, world alignment, scene depth, plane detection.
  public var arkit: ARKitCaptureInfo?
  /// HKA26.3: why the session runs on AVCapture instead of ARKit (`unsupported`, `camera`, `sessionFailed`).
  public var arkitUnavailable: ARKitUnavailable?

  public struct Segment: Codable, Sendable {
    /// Name of the first part of the session.
    public var session: String
    /// 1-based part number.
    public var part: Int
    /// Name of the part before this one, nil for the first.
    public var previous: String?
  }

  public struct Device: Codable, Sendable {
    /// Model identifier, for example `iPhone13,4`.
    public var model: String
    public var marketing: String
    /// For example `iOS 27.2.1`.
    public var os: String
    /// For example `HackEye 26.1 (1)`.
    public var app: String
  }

  public struct Start: Codable, Sendable {
    /// Host time and UTC taken at the same instant at the start of the recording.
    public var hostT: Double
    public var utc: String
  }

  public struct Clocks: Codable, Sendable {
    /// `host` when checked on the device to be on the host clock, otherwise `unknown`.
    public var videoPts: String
    public var motion: String
    public var depth: String?
    public var checkedOnDevice: Bool
  }

  public struct Mount: Codable, Sendable {
    /// `chest` / `head` / `hand`.
    public var location: String
    /// `left` / `center` / `right`.
    public var side: String
    public var userHeightM: Double?
    public var notes: String
  }

  public struct Camera: Codable, Sendable {
    public var deviceType: String
    public var position: String
    public var uniqueID: String
    public var formatW: Int
    public var formatH: Int
    public var fieldOfViewDeg: Double?
    public var geometricDistortionCorrection: Bool?
    public var stabilization: String
    public var zoom: Double?
    public var hdr: Bool?
    public var colorSpace: String?
    public var intrinsicsDelivery: Bool
    public var lensCalibration: LensCalibration?
  }

  public struct Video: Codable, Sendable {
    public var file: String
    /// `hvc1` / `avc1`, or the glasses' own codec when written as delivered.
    public var codec: String
    /// Pixel size as written (upright).
    public var w: Int
    public var h: Int
    public var fps: Double
    /// Nil for Meta (frames written as delivered).
    public var orientation: VideoOrientation?
    public var rotationAppliedDeg: Int
    public var firstFrameHostT: Double
  }

  public struct Motion: Codable, Sendable {
    public var rateHz: Double
    /// `xMagneticNorthZVertical`, or `xArbitraryCorrectedZVertical` when magnetic north is unavailable.
    public var referenceFrame: String
  }

  public struct Location: Codable, Sendable {
    public var desiredAccuracy = "bestForNavigation"
    public var activityType = "fitness"
  }

  public struct Lidar: Codable, Sendable {
    public var enabled: Bool
    public var file: String?
  }

  /// Spec v2 depth block (`common/docs/iphone-recording.md` section 9).
  public struct Depth: Codable, Sendable, Equatable {
    public var enabled: Bool
    public var sensor: String
    public var file: String?

    public init(enabled: Bool, sensor: String, file: String?) {
      self.enabled = enabled
      self.sensor = sensor
      self.file = file
    }
  }
}

/// `AVCameraCalibrationData`, written once in the header (spec 4.1 `lensCalibration`).
public nonisolated struct LensCalibration: Codable, Sendable {
  /// 3x3, row-major rows: `[[fx, 0, cx], [0, fy, cy], [0, 0, 1]]`, in reference-dimension pixels.
  public var intrinsicMatrix: [[Double]]
  public var intrinsicMatrixReferenceDimensions: Size
  public var lensDistortionCenter: [Double]
  public var lensDistortionLookupTable: [Double]
  public var inverseLensDistortionLookupTable: [Double]?
  /// 4x3 extrinsic matrix rows (rotation + translation), as AVFoundation gives it.
  public var extrinsicMatrix: [[Double]]?
  public var pixelSizeMm: Double?

  public struct Size: Codable, Sendable {
    public var w: Double
    public var h: Double
  }
}

// MARK: - 4.2 frame

public nonisolated struct TelemetryFrame: Codable, Sendable {
  public var type = "frame"
  /// 0-based index in the `.mov`.
  public var i: Int
  /// Host time of the frame.
  public var t: Double
  public var exposureS: Double?
  public var iso: Double?
  public var lensPos: Double?
  /// `[fx, fy, cx, cy]` in the written (upright) pixel coordinates.
  public var K: [Double]?
}

// MARK: - 4.3 drop

public nonisolated struct TelemetryDrop: Codable, Sendable {
  public var type = "drop"
  public var t: Double
  public var reason: String
}

// MARK: - 4.4 imu (and the raw fallback)

public nonisolated struct TelemetryIMU: Codable, Sendable {
  public var type = "imu"
  public var t: Double
  /// `userAcceleration` (g, gravity removed).
  public var acc: [Double]
  /// `gravity` (g).
  public var grav: [Double]
  /// `rotationRate` (rad/s).
  public var gyro: [Double]
  /// `attitude.quaternion` `[x, y, z, w]`.
  public var q: [Double]
  /// `magneticField.field` (µT), only when calibrated.
  public var mag: [Double]?
  public var headingDeg: Double?
}

/// Raw fallback when device motion cannot run at 100 Hz: `type` is `accl` (g, with gravity) or `gyro` (rad/s).
public nonisolated struct TelemetryRawVector: Codable, Sendable {
  public var type: String
  public var t: Double
  public var v: [Double]
}

// MARK: - 4.5 gps

public nonisolated struct TelemetryGPS: Codable, Sendable {
  public var type = "gps"
  /// Host time at delivery.
  public var t: Double
  /// The location's own timestamp (UTC).
  public var utc: String
  public var lat: Double
  public var lon: Double
  public var alt: Double
  public var altEllipsoidal: Double
  public var hAcc: Double
  public var vAcc: Double
  public var speed: Double
  public var speedAcc: Double
  public var course: Double
  public var courseAcc: Double
}

// MARK: - 4.6 event

public nonisolated struct TelemetryEvent: Codable, Sendable {
  /// Spec kinds: `thermal`, `interruption`, `orientationChanged`, `lidarOff`, `lidarOn`, `note`.
  public enum Kind: String, Codable, Sendable {
    case thermal
    case interruption
    case orientationChanged
    case lidarOff
    case lidarOn
    case note
  }

  public var type = "event"
  public var t: Double
  public var kind: Kind
  public var value: String
}

// MARK: - 4.7 end

public nonisolated struct TelemetryEnd: Codable, Sendable {
  public var type = "end"
  public var t: Double
  public var frames: Int
  public var drops: Int
  public var imu: Int
  public var gps: Int
  public var lidarFrames: Int
}
