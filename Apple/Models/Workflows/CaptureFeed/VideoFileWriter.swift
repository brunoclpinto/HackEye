//
//  VideoFileWriter.swift
//  HackEye
//
//  Writes `<name>.mov` (Lab spec section 2) with AVAssetWriter. Frames are re-timed to host time, so the
//  file's timeline is host time minus the first frame's host time.
//

import AVFoundation
import CoreMedia
import VideoToolbox

/// Writes video frames to a `.mov`. Not thread-safe: call every method from one serial queue.
///
/// Decoded frames (iPhone) are encoded to HEVC Main 8-bit at the buffer's pixel size, with no transform (the
/// pixels are already upright). Compressed frames (Meta glasses) are written as delivered (passthrough).
public nonisolated final class VideoFileWriter {
  public enum AppendResult {
    /// The frame was written; `index` is its 0-based index in the `.mov`.
    case appended(index: Int)
    /// The frame was not written.
    case dropped(reason: String)
  }

  private let writer: AVAssetWriter
  private var input: AVAssetWriterInput?
  private var count = 0
  private var failed = false

  /// Codec of the written video: `hvc1` for encoded frames, the source format's FourCC for passthrough.
  public private(set) var codec: String = "hvc1"
  /// Pixel size as written, known after the first frame.
  public private(set) var outputSize: (w: Int, h: Int)?
  /// Host time of the first frame written to the `.mov`.
  public private(set) var firstFrameHostTime: Double?

  /// Milliseconds spent in the last `append` call (for slow-frame logging).
  public private(set) var lastAppendMs: Double = 0

  // Sensor-orientation mode (`init(url:sourceWidth:sourceHeight:rotationAngle:)`).
  private var adaptor: AVAssetWriterInputPixelBufferAdaptor?
  private var rotationSession: VTPixelRotationSession?
  /// Work-resolution mode: the source scaled (sensor orientation) before the rotation.
  private var scaleSession: VTPixelTransferSession?
  private var scalePool: CVPixelBufferPool?
  /// Written pixels per source pixel along the source's x and y (1 at full resolution).
  public private(set) var scale: (x: Double, y: Double) = (1, 1)
  private var fallbackPool: CVPixelBufferPool?
  private var sessionStarted = false

  private static let timescale: CMTimeScale = 600_000

  public init(url: URL) throws {
    try? FileManager.default.removeItem(at: url)
    writer = try AVAssetWriter(outputURL: url, fileType: .mov)
    writer.movieFragmentInterval = CMTime(seconds: 2, preferredTimescale: 600)
    writer.shouldOptimizeForNetworkUse = false
  }

  /// For decoded iPhone frames in the sensor's native orientation: this writer rotates each frame clockwise by
  /// `rotationAngle` (0, 90, 180, 270) with `VTPixelRotationSession` and encodes HEVC Main at the rotated size.
  /// The writer is started here, so the encoder is warm before the first frame; the session starts at the first
  /// `append`. Source frames must be `420YpCbCr8BiPlanarFullRange` of `sourceWidth` x `sourceHeight`.
  /// With `maxLongSide`, frames larger than that are first scaled down in hardware (`VTPixelTransferSession`, an
  /// area-like average) so the long side is `maxLongSide` (even sizes); `scale` gives the factor for the intrinsics.
  public init(url: URL, sourceWidth: Int, sourceHeight: Int, rotationAngle: Int, maxLongSide: Int? = nil) throws {
    try? FileManager.default.removeItem(at: url)
    writer = try AVAssetWriter(outputURL: url, fileType: .mov)
    writer.movieFragmentInterval = CMTime(seconds: 2, preferredTimescale: 600)
    writer.shouldOptimizeForNetworkUse = false

    let angle = ((rotationAngle % 360) + 360) % 360
    guard [0, 90, 180, 270].contains(angle) else { throw CocoaError(.fileWriteUnknown) }
    let swap = angle == 90 || angle == 270
    let f = maxLongSide.map { min(1.0, Double($0) / Double(max(sourceWidth, sourceHeight))) } ?? 1
    func even(_ v: Int) -> Int { max(2, Int((Double(v) * f / 2).rounded()) * 2) }
    let sw = f < 1 ? even(sourceWidth) : sourceWidth, sh = f < 1 ? even(sourceHeight) : sourceHeight
    let w = swap ? sh : sw
    let h = swap ? sw : sh
    let bitRate = w * h <= 1280 * 960 ? 12_000_000 : (w * h <= 1920 * 1080 ? 30_000_000 : 40_000_000)
    let settings: [String: Any] = [
      AVVideoCodecKey: AVVideoCodecType.hevc,
      AVVideoWidthKey: w,
      AVVideoHeightKey: h,
      AVVideoCompressionPropertiesKey: [
        AVVideoAverageBitRateKey: bitRate,
        AVVideoExpectedSourceFrameRateKey: 30,
        AVVideoProfileLevelKey: kVTProfileLevel_HEVC_Main_AutoLevel as String,
      ] as [String: Any],
    ]
    let newInput = AVAssetWriterInput(mediaType: .video, outputSettings: settings)
    newInput.expectsMediaDataInRealTime = true
    let attributes: [String: Any] = [
      kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_420YpCbCr8BiPlanarFullRange,
      kCVPixelBufferWidthKey as String: w,
      kCVPixelBufferHeightKey as String: h,
      kCVPixelBufferIOSurfacePropertiesKey as String: [String: Any](),
    ]
    let newAdaptor = AVAssetWriterInputPixelBufferAdaptor(
      assetWriterInput: newInput, sourcePixelBufferAttributes: attributes)
    guard writer.canAdd(newInput) else { throw CocoaError(.fileWriteUnknown) }
    writer.add(newInput)

    if sw != sourceWidth || sh != sourceHeight {
      var session: VTPixelTransferSession?
      guard VTPixelTransferSessionCreate(allocator: kCFAllocatorDefault, pixelTransferSessionOut: &session) == noErr,
        let session
      else { throw CocoaError(.fileWriteUnknown) }
      VTSessionSetProperty(session, key: kVTPixelTransferPropertyKey_RealTime, value: kCFBooleanTrue)
      scaleSession = session
      if angle != 0 {
        // the scaled frame in sensor orientation, rotated afterwards into the writer's buffer
        var sensorAttrs = attributes
        sensorAttrs[kCVPixelBufferWidthKey as String] = sw
        sensorAttrs[kCVPixelBufferHeightKey as String] = sh
        var pool: CVPixelBufferPool?
        CVPixelBufferPoolCreate(nil, nil, sensorAttrs as CFDictionary, &pool)
        scalePool = pool
      }
      scale = (Double(sw) / Double(sourceWidth), Double(sh) / Double(sourceHeight))
    }
    if angle != 0 || scaleSession != nil {
      var pool: CVPixelBufferPool?
      CVPixelBufferPoolCreate(nil, nil, attributes as CFDictionary, &pool)
      fallbackPool = pool
    }
    if angle != 0 {
      var session: VTPixelRotationSession?
      guard VTPixelRotationSessionCreate(kCFAllocatorDefault, &session)
        == noErr, let session
      else { throw CocoaError(.fileWriteUnknown) }
      let value: CFString =
        angle == 90 ? kVTRotation_CW90 : (angle == 180 ? kVTRotation_180 : kVTRotation_CCW90)
      guard
        VTSessionSetProperty(session, key: kVTPixelRotationPropertyKey_Rotation, value: value) == noErr
      else { throw CocoaError(.fileWriteUnknown) }
      rotationSession = session
    }
    guard writer.startWriting() else {
      throw writer.error ?? CocoaError(.fileWriteUnknown)
    }
    input = newInput
    adaptor = newAdaptor
    codec = "hvc1"
    outputSize = (w, h)
  }

  deinit {
    if let rotationSession { VTPixelRotationSessionInvalidate(rotationSession) }
    if let scaleSession { VTPixelTransferSessionInvalidate(scaleSession) }
  }

  /// Appends one frame, re-timed so its presentation time is `hostTime`.
  public func append(_ sampleBuffer: CMSampleBuffer, hostTime: Double) -> AppendResult {
    let started = DispatchTime.now().uptimeNanoseconds
    defer { lastAppendMs = Double(DispatchTime.now().uptimeNanoseconds - started) / 1e6 }
    if adaptor != nil { return appendRotated(sampleBuffer, hostTime: hostTime) }
    if failed { return .dropped(reason: "writerFailed") }
    if input == nil {
      guard startWriting(with: sampleBuffer, hostTime: hostTime) else {
        failed = true
        return .dropped(reason: "writerFailed")
      }
    }
    guard let input else { return .dropped(reason: "writerFailed") }
    guard writer.status == .writing else {
      failed = true
      return .dropped(reason: "writerFailed")
    }
    guard input.isReadyForMoreMediaData else { return .dropped(reason: "writerNotReady") }

    let pts = CMTime(seconds: hostTime, preferredTimescale: Self.timescale)
    // Compressed frames keep decode order = presentation order (the glasses' stream has no reordering).
    let dts: CMTime = CMSampleBufferGetImageBuffer(sampleBuffer) == nil ? pts : .invalid
    var timing = CMSampleTimingInfo(duration: .invalid, presentationTimeStamp: pts, decodeTimeStamp: dts)
    var retimed: CMSampleBuffer?
    let status = CMSampleBufferCreateCopyWithNewTiming(
      allocator: kCFAllocatorDefault, sampleBuffer: sampleBuffer, sampleTimingEntryCount: 1,
      sampleTimingArray: &timing, sampleBufferOut: &retimed
    )
    guard status == noErr, let retimed, input.append(retimed) else {
      return .dropped(reason: "writerFailed")
    }
    let index = count
    count += 1
    return .appended(index: index)
  }

  /// Finishes the file. Returns false when no frame was ever written (the file is removed) or when the writer
  /// failed; a failed file is kept, since its 2 s fragments up to the failure stay readable.
  public func finish() async -> Bool {
    guard let input, count > 0 else {
      if writer.status == .writing { writer.cancelWriting() }
      try? FileManager.default.removeItem(at: writer.outputURL)
      return false
    }
    guard writer.status == .writing else { return false }
    input.markAsFinished()
    await writer.finishWriting()
    return writer.status == .completed
  }

  // MARK: - Sensor-orientation mode

  private func appendRotated(_ sb: CMSampleBuffer, hostTime: Double) -> AppendResult {
    guard let adaptor, let input else { return .dropped(reason: "writerFailed") }
    guard !failed, writer.status == .writing else {
      failed = true
      return .dropped(reason: "writerFailed")
    }
    guard let source = CMSampleBufferGetImageBuffer(sb) else { return .dropped(reason: "writerFailed") }
    guard input.isReadyForMoreMediaData else { return .dropped(reason: "writerNotReady") }

    func writerBuffer() -> CVPixelBuffer? {
      var destination: CVPixelBuffer?
      if let pool = adaptor.pixelBufferPool {
        CVPixelBufferPoolCreatePixelBuffer(nil, pool, &destination)
      }
      if destination == nil, let fallbackPool {
        CVPixelBufferPoolCreatePixelBuffer(nil, fallbackPool, &destination)
      }
      return destination
    }
    var output = source
    if let scaleSession {
      // work resolution: scale first (into the writer's buffer directly when there is no rotation)
      var scaled: CVPixelBuffer?
      if rotationSession != nil, let scalePool {
        CVPixelBufferPoolCreatePixelBuffer(nil, scalePool, &scaled)
      } else {
        scaled = writerBuffer()
      }
      guard let scaled, VTPixelTransferSessionTransferImage(scaleSession, from: source, to: scaled) == noErr
      else { return .dropped(reason: "writerFailed") }
      output = scaled
    }
    if let rotationSession {
      guard let destination = writerBuffer(),
        VTPixelRotationSessionRotateImage(rotationSession, output, destination) == noErr
      else { return .dropped(reason: "writerFailed") }
      output = destination
    }
    let pts = CMTime(seconds: hostTime, preferredTimescale: Self.timescale)
    if !sessionStarted {
      writer.startSession(atSourceTime: pts)
      sessionStarted = true
      firstFrameHostTime = hostTime
    }
    guard adaptor.append(output, withPresentationTime: pts) else { return .dropped(reason: "writerFailed") }
    let index = count
    count += 1
    return .appended(index: index)
  }

  // MARK: - Setup

  private func startWriting(with sb: CMSampleBuffer, hostTime: Double) -> Bool {
    let newInput: AVAssetWriterInput
    if let pixelBuffer = CMSampleBufferGetImageBuffer(sb) {
      let w = CVPixelBufferGetWidth(pixelBuffer)
      let h = CVPixelBufferGetHeight(pixelBuffer)
      let bitRate = w * h <= 1920 * 1080 ? 30_000_000 : 40_000_000
      let settings: [String: Any] = [
        AVVideoCodecKey: AVVideoCodecType.hevc,
        AVVideoWidthKey: w,
        AVVideoHeightKey: h,
        AVVideoCompressionPropertiesKey: [
          AVVideoAverageBitRateKey: bitRate,
          AVVideoExpectedSourceFrameRateKey: 30,
          AVVideoProfileLevelKey: kVTProfileLevel_HEVC_Main_AutoLevel as String,
        ] as [String: Any],
      ]
      newInput = AVAssetWriterInput(mediaType: .video, outputSettings: settings)
      codec = "hvc1"
      outputSize = (w, h)
    } else if let format = CMSampleBufferGetFormatDescription(sb) {
      newInput = AVAssetWriterInput(mediaType: .video, outputSettings: nil, sourceFormatHint: format)
      codec = Self.fourCC(CMFormatDescriptionGetMediaSubType(format))
      let dims = CMVideoFormatDescriptionGetDimensions(format)
      outputSize = (Int(dims.width), Int(dims.height))
    } else {
      return false
    }
    newInput.expectsMediaDataInRealTime = true
    guard writer.canAdd(newInput) else { return false }
    writer.add(newInput)
    guard writer.startWriting() else { return false }
    writer.startSession(atSourceTime: CMTime(seconds: hostTime, preferredTimescale: Self.timescale))
    input = newInput
    firstFrameHostTime = hostTime
    return true
  }

  private static func fourCC(_ code: FourCharCode) -> String {
    let bytes = [
      UInt8((code >> 24) & 0xFF), UInt8((code >> 16) & 0xFF), UInt8((code >> 8) & 0xFF), UInt8(code & 0xFF),
    ]
    return String(decoding: bytes, as: UTF8.self)
  }
}
