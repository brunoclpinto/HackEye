//
//  VideoWorkResolutionTests.swift
//  HackEyeTests
//
//  The video writer at work resolution: a sensor-orientation source is scaled (long side 1280) and rotated, the
//  written file has the scaled upright size, and `scale` is the factor the telemetry K is multiplied by.
//

import AVFoundation
import CoreMedia
import CoreVideo
import Foundation
import Testing
@testable import HackEye

@Suite("Video writer at work resolution")
struct VideoWorkResolutionTests {

  /// A 420f sample buffer of `w x h` (a luma ramp) at `t`.
  static func frame(w: Int, h: Int, t: Double) -> CMSampleBuffer? {
    var pb: CVPixelBuffer?
    CVPixelBufferCreate(kCFAllocatorDefault, w, h, kCVPixelFormatType_420YpCbCr8BiPlanarFullRange,
                        [kCVPixelBufferIOSurfacePropertiesKey: [:]] as CFDictionary, &pb)
    guard let pb else { return nil }
    CVPixelBufferLockBaseAddress(pb, [])
    let y = CVPixelBufferGetBaseAddressOfPlane(pb, 0)!.assumingMemoryBound(to: UInt8.self)
    let yr = CVPixelBufferGetBytesPerRowOfPlane(pb, 0)
    for r in 0..<h { for c in 0..<w { y[r * yr + c] = UInt8((c * 255) / w) } }
    let uv = CVPixelBufferGetBaseAddressOfPlane(pb, 1)!.assumingMemoryBound(to: UInt8.self)
    let uvr = CVPixelBufferGetBytesPerRowOfPlane(pb, 1)
    for r in 0..<(h / 2) { for c in 0..<w { uv[r * uvr + c] = 128 } }
    CVPixelBufferUnlockBaseAddress(pb, [])
    var fmt: CMVideoFormatDescription?
    CMVideoFormatDescriptionCreateForImageBuffer(allocator: nil, imageBuffer: pb, formatDescriptionOut: &fmt)
    guard let fmt else { return nil }
    var timing = CMSampleTimingInfo(duration: .invalid, presentationTimeStamp: CMTime(seconds: t, preferredTimescale: 600),
                                    decodeTimeStamp: .invalid)
    var sb: CMSampleBuffer?
    CMSampleBufferCreateReadyWithImageBuffer(allocator: nil, imageBuffer: pb, formatDescription: fmt,
                                             sampleTiming: &timing, sampleBufferOut: &sb)
    return sb
  }

  @Test("ARKit 1920x1440 portrait -> 960x1280 file, scale 2/3", arguments: [(1920, 1440, 90, 960, 1280), (3840, 2160, 0, 1280, 720)])
  func scaledAndRotated(_ c: (Int, Int, Int, Int, Int)) async throws {
    let (sw, sh, angle, ow, oh) = c
    let url = FileManager.default.temporaryDirectory.appendingPathComponent("work-\(UUID().uuidString).mov")
    defer { try? FileManager.default.removeItem(at: url) }
    let w = try VideoFileWriter(url: url, sourceWidth: sw, sourceHeight: sh, rotationAngle: angle, maxLongSide: 1280)
    #expect(w.outputSize?.w == ow && w.outputSize?.h == oh)
    #expect(abs(w.scale.x - Double(angle % 180 == 0 ? ow : oh) / Double(sw)) < 1e-9)
    var appended = 0
    for i in 0..<10 {
      let sb = try #require(Self.frame(w: sw, h: sh, t: Double(i) / 30))
      // the writer may be busy for a moment; give it time like the camera's frame interval
      for _ in 0..<50 {
        if case .appended = w.append(sb, hostTime: 1000 + Double(i) / 30) { appended += 1; break }
        try await Task.sleep(for: .milliseconds(10))
      }
    }
    #expect(appended == 10)
    #expect(await w.finish())
    let track = try #require(try await AVURLAsset(url: url).loadTracks(withMediaType: .video).first)
    let size = try await track.load(.naturalSize)
    #expect(Int(size.width) == ow && Int(size.height) == oh)
  }

  @Test("Without a limit the writer keeps the source size")
  func fullResolution() throws {
    let url = FileManager.default.temporaryDirectory.appendingPathComponent("full-\(UUID().uuidString).mov")
    defer { try? FileManager.default.removeItem(at: url) }
    let w = try VideoFileWriter(url: url, sourceWidth: 1920, sourceHeight: 1440, rotationAngle: 90)
    #expect(w.outputSize?.w == 1440 && w.outputSize?.h == 1920)
    #expect(w.scale == (1, 1))
  }
}
