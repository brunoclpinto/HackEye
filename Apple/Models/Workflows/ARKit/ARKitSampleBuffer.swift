//
//  ARKitSampleBuffer.swift
//  HackEye
//
//  Wraps `ARFrame.capturedImage` in a `CMSampleBuffer`, so the ARKit backend feeds the writers through the
//  unchanged `CameraFrame` contract (HKA26.2). The buffer carries what the AVCapture buffers carry that the
//  workflow reads: the presentation time (host time), the camera intrinsic matrix attachment and the EXIF
//  exposure time.
//

import CoreMedia
import CoreVideo
import ImageIO
import simd

public nonisolated enum ARKitSampleBuffer {
  /// `pixelBuffer` is not copied. `intrinsics` is `ARCamera.intrinsics` (pixels of the buffer). Nil when
  /// CoreMedia refuses to build the buffer.
  public static func make(
    pixelBuffer: CVPixelBuffer, hostTime: Double, intrinsics: simd_float3x3, exposureDuration: Double?
  ) -> CMSampleBuffer? {
    var format: CMVideoFormatDescription?
    guard
      CMVideoFormatDescriptionCreateForImageBuffer(
        allocator: kCFAllocatorDefault, imageBuffer: pixelBuffer, formatDescriptionOut: &format
      ) == noErr, let format
    else { return nil }

    var timing = CMSampleTimingInfo(
      duration: .invalid,
      presentationTimeStamp: CMTime(seconds: hostTime, preferredTimescale: 600_000),
      decodeTimeStamp: .invalid
    )
    var sampleBuffer: CMSampleBuffer?
    guard
      CMSampleBufferCreateReadyWithImageBuffer(
        allocator: kCFAllocatorDefault, imageBuffer: pixelBuffer, formatDescription: format,
        sampleTiming: &timing, sampleBufferOut: &sampleBuffer
      ) == noErr, let sampleBuffer
    else { return nil }

    // Same attachment as `AVCaptureConnection.isCameraIntrinsicMatrixDeliveryEnabled`: a 3x3 float matrix as Data.
    var matrix = intrinsics
    let data = withUnsafeBytes(of: &matrix) { Data($0) }
    CMSetAttachment(
      sampleBuffer, key: kCMSampleBufferAttachmentKey_CameraIntrinsicMatrix, value: data as CFData,
      attachmentMode: CMAttachmentMode(kCMAttachmentMode_ShouldPropagate)
    )
    if let exposureDuration, exposureDuration > 0 {
      let exif: [String: Any] = [kCGImagePropertyExifExposureTime as String: exposureDuration]
      CMSetAttachment(
        sampleBuffer, key: kCGImagePropertyExifDictionary, value: exif as CFDictionary,
        attachmentMode: CMAttachmentMode(kCMAttachmentMode_ShouldPropagate)
      )
    }
    return sampleBuffer
  }
}
