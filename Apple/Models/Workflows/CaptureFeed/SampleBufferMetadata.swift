//
//  SampleBufferMetadata.swift
//  HackEye
//
//  Per-frame metadata from sample buffer attachments (Lab spec 4.2) and the header lens calibration (4.1).
//

import AVFoundation
import CoreMedia
import ImageIO
import simd

public nonisolated enum SampleBufferMetadata {
  /// Exposure time (s) and ISO from the EXIF dictionary attachment.
  public static func exposure(_ sb: CMSampleBuffer) -> (exposureS: Double?, iso: Double?) {
    guard
      let exif = CMGetAttachment(sb, key: kCGImagePropertyExifDictionary, attachmentModeOut: nil)
        as? [String: Any]
    else { return (nil, nil) }
    let exposure = (exif[kCGImagePropertyExifExposureTime as String] as? NSNumber)?.doubleValue
    let iso = (exif[kCGImagePropertyExifISOSpeedRatings as String] as? [NSNumber])?.first?.doubleValue
    return (exposure, iso)
  }

  /// The camera intrinsic matrix attachment as `fx, fy, cx, cy`, exactly as delivered.
  public static func rawIntrinsics(_ sb: CMSampleBuffer) -> (fx: Double, fy: Double, cx: Double, cy: Double)? {
    guard
      let data = CMGetAttachment(
        sb, key: kCMSampleBufferAttachmentKey_CameraIntrinsicMatrix, attachmentModeOut: nil) as? Data,
      data.count >= MemoryLayout<matrix_float3x3>.size
    else { return nil }
    let m = data.withUnsafeBytes { $0.loadUnaligned(as: matrix_float3x3.self) }
    return (Double(m.columns.0.x), Double(m.columns.1.y), Double(m.columns.2.x), Double(m.columns.2.y))
  }

  /// `[fx, fy, cx, cy]` in the delivered (upright) buffer's pixels.
  ///
  /// The buffer is already rotated by the connection, but the intrinsic matrix attachment may still describe
  /// the unrotated sensor image. For 90 / 270 the principal point then lies nearer the half of the buffer
  /// height than of its width (`|cx - bufferHeight/2| < |cx - bufferWidth/2|`), and the matrix is rotated
  /// here with the sensor size (`width = bufferHeight`, `height = bufferWidth`). Otherwise it is returned as
  /// is. This is a heuristic: check on device which case the attachment follows.
  public static func uprightK(
    _ raw: (fx: Double, fy: Double, cx: Double, cy: Double), bufferWidth: Int, bufferHeight: Int, angle: Int
  ) -> [Double] {
    let a = ((angle % 360) + 360) % 360
    if a == 90 || a == 270 {
      let looksUnrotated =
        abs(raw.cx - Double(bufferHeight) / 2) < abs(raw.cx - Double(bufferWidth) / 2)
      if looksUnrotated {
        let r = DepthMapRotation.rotateIntrinsics(
          fx: raw.fx, fy: raw.fy, cx: raw.cx, cy: raw.cy, width: bufferHeight, height: bufferWidth, angle: a)
        return [r.fx, r.fy, r.cx, r.cy]
      }
    }
    return [raw.fx, raw.fy, raw.cx, raw.cy]
  }
}

extension LensCalibration {
  /// Maps `AVCameraCalibrationData` for the header's `lensCalibration`.
  public nonisolated init(_ c: AVCameraCalibrationData) {
    let k = c.intrinsicMatrix
    intrinsicMatrix = (0..<3).map { r in
      [Double(k.columns.0[r]), Double(k.columns.1[r]), Double(k.columns.2[r])]
    }
    intrinsicMatrixReferenceDimensions = Size(
      w: Double(c.intrinsicMatrixReferenceDimensions.width),
      h: Double(c.intrinsicMatrixReferenceDimensions.height))
    lensDistortionCenter = [Double(c.lensDistortionCenter.x), Double(c.lensDistortionCenter.y)]
    lensDistortionLookupTable = Self.floats(c.lensDistortionLookupTable)
    inverseLensDistortionLookupTable = c.inverseLensDistortionLookupTable.map(Self.floats)
    let e = c.extrinsicMatrix
    extrinsicMatrix = (0..<3).map { r in
      [Double(e.columns.0[r]), Double(e.columns.1[r]), Double(e.columns.2[r]), Double(e.columns.3[r])]
    }
    pixelSizeMm = Double(c.pixelSize)
  }

  private nonisolated static func floats(_ data: Data?) -> [Double] {
    guard let data else { return [] }
    let n = data.count / MemoryLayout<Float>.size
    return data.withUnsafeBytes { raw in
      (0..<n).map { Double(raw.loadUnaligned(fromByteOffset: $0 * MemoryLayout<Float>.size, as: Float.self)) }
    }
  }
}
