//
//  LidarFileWriter.swift
//  HackEye
//
//  Writes `<name>.lidar.bin` (Lab spec section 5): little-endian, append-only.
//

import Foundation

// MARK: - Header

/// The JSON header of the `.lidar.bin` file (spec section 5).
public nonisolated struct LidarFileHeader: Codable, Sendable {
  public var spec = RecordingSpec.lidar
  public var name: String
  public var depthW: Int
  public var depthH: Int
  public var units = "m"
  public var type = "depthFloat16"
  public var filtered = false
  public var confidence = ["0": "low", "1": "medium", "2": "high"]
  public var orientation: VideoOrientation
  public var rotationAppliedDeg: Int
  public var calibration: Calibration?
  /// Depth source in spec v2 (`arkit`); left out for the v1 AVCapture LiDAR files.
  public var sensor: String?

  public struct Calibration: Codable, Sendable {
    /// 3x3, row-major rows, in the reference dimensions.
    public var intrinsicMatrix: [[Double]]
    public var referenceW: Double
    public var referenceH: Double
    public var extrinsicToVideo: [[Double]]?

    public init(
      intrinsicMatrix: [[Double]], referenceW: Double, referenceH: Double,
      extrinsicToVideo: [[Double]]? = nil
    ) {
      self.intrinsicMatrix = intrinsicMatrix
      self.referenceW = referenceW
      self.referenceH = referenceH
      self.extrinsicToVideo = extrinsicToVideo
    }
  }

  public init(
    name: String, depthW: Int, depthH: Int, orientation: VideoOrientation, rotationAppliedDeg: Int,
    calibration: Calibration? = nil
  ) {
    self.name = name
    self.depthW = depthW
    self.depthH = depthH
    self.orientation = orientation
    self.rotationAppliedDeg = rotationAppliedDeg
    self.calibration = calibration
  }
}

// MARK: - Record

/// One depth frame, already upright.
public nonisolated struct LidarRecord: Sendable {
  /// Host time of the depth frame.
  public var t: Double
  /// Host time of the synchronised video frame, or NaN.
  public var videoT: Double
  public var w: Int
  public var h: Int
  public var fx: Float
  public var fy: Float
  public var cx: Float
  public var cy: Float
  /// Float16 bit patterns of the depth in metres, row-major, `w * h` values.
  public var depthBits: [UInt16]
  /// Confidence 0/1/2, `w * h` values, when available.
  public var confidence: [UInt8]?

  public init(
    t: Double, videoT: Double, w: Int, h: Int, fx: Float, fy: Float, cx: Float, cy: Float,
    depthBits: [UInt16], confidence: [UInt8]? = nil
  ) {
    self.t = t
    self.videoT = videoT
    self.w = w
    self.h = h
    self.fx = fx
    self.fy = fy
    self.cx = cx
    self.cy = cy
    self.depthBits = depthBits
    self.confidence = confidence
  }
}

// MARK: - Writer

/// Writes the LiDAR file. Not thread-safe: call every method from one serial queue.
public nonisolated final class LidarFileWriter {
  private let handle: FileHandle
  private var headerWritten = false
  private var closed = false
  /// Number of records written.
  public private(set) var recordCount = 0

  public init(url: URL) throws {
    guard FileManager.default.createFile(atPath: url.path, contents: nil) else {
      throw CocoaError(.fileWriteUnknown, userInfo: [NSFilePathErrorKey: url.path])
    }
    handle = try FileHandle(forWritingTo: url)
  }

  /// Writes magic, JSON length and JSON. Once; a second call does nothing.
  public func writeHeader(_ header: LidarFileHeader) throws {
    guard !headerWritten, !closed else { return }
    try handle.write(contentsOf: Self.encodeHeader(header))
    headerWritten = true
  }

  /// Appends one record. The header must have been written first.
  public func append(_ record: LidarRecord) throws {
    guard headerWritten, !closed else { throw CocoaError(.fileWriteUnknown) }
    try handle.write(contentsOf: Self.encodeRecord(record))
    recordCount += 1
  }

  public func finish() {
    guard !closed else { return }
    closed = true
    try? handle.synchronize()
    try? handle.close()
  }

  // MARK: - Encoding

  /// `HELIDAR1`, uint32 JSON length, JSON (UTF-8).
  public static func encodeHeader(_ header: LidarFileHeader) throws -> Data {
    let encoder = JSONEncoder()
    encoder.outputFormatting = [.withoutEscapingSlashes]
    let json = try encoder.encode(header)
    var data = Data("HELIDAR1".utf8)
    appendLE(&data, UInt32(json.count))
    data.append(json)
    return data
  }

  /// `DFRM`, t, videoT, w, h, fx, fy, cx, cy, hasConfidence + 3 zero bytes, depth, confidence if present.
  public static func encodeRecord(_ record: LidarRecord) -> Data {
    let count = record.w * record.h
    let confidence = record.confidence.flatMap { $0.count == count ? $0 : nil }
    var data = Data()
    data.reserveCapacity(48 + count * 2 + (confidence == nil ? 0 : count))
    data.append(contentsOf: Array("DFRM".utf8))
    appendLE(&data, record.t.bitPattern)
    appendLE(&data, record.videoT.bitPattern)
    appendLE(&data, UInt16(truncatingIfNeeded: record.w))
    appendLE(&data, UInt16(truncatingIfNeeded: record.h))
    appendLE(&data, record.fx.bitPattern)
    appendLE(&data, record.fy.bitPattern)
    appendLE(&data, record.cx.bitPattern)
    appendLE(&data, record.cy.bitPattern)
    data.append(confidence == nil ? 0 : 1)
    data.append(contentsOf: [0, 0, 0])
    var depth = record.depthBits
    if depth.count != count {
      depth = Array(depth.prefix(count)) + [UInt16](repeating: 0, count: max(0, count - depth.count))
    }
    depth.withUnsafeBufferPointer { buffer in
      for value in buffer { appendLE(&data, value) }
    }
    if let confidence { data.append(contentsOf: confidence) }
    return data
  }

  private static func appendLE<T: FixedWidthInteger>(_ data: inout Data, _ value: T) {
    withUnsafeBytes(of: value.littleEndian) { data.append(contentsOf: $0) }
  }
}
