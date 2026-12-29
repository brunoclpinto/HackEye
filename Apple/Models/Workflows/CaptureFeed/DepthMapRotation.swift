//
//  DepthMapRotation.swift
//  HackEye
//
//  Rotates LiDAR depth maps (and their intrinsics) upright, like the video (Lab spec section 5).
//

import Accelerate
import AVFoundation
import CoreVideo

/// Pure rotation helpers. Convention: `angle` is the clockwise rotation applied to the sensor (landscape)
/// image, as `VideoOrientation.rotationAngle` and `AVCaptureConnection.videoRotationAngle`: 0 = none, 90 =
/// 90 degrees clockwise (portrait), 180, 270 = 90 degrees counter-clockwise.
public nonisolated enum DepthMapRotation {
  /// Rotates a row-major image. Output size is `(height, width)` for 90 and 270.
  public static func rotate<T>(
    _ src: [T], width: Int, height: Int, angle: Int
  ) -> (pixels: [T], width: Int, height: Int) {
    rotateGeneric(src, width: width, height: height, angle: angle)
  }

  /// The per-pixel implementation behind `rotate`.
  static func rotateGeneric<T>(
    _ src: [T], width: Int, height: Int, angle: Int
  ) -> (pixels: [T], width: Int, height: Int) {
    let a = ((angle % 360) + 360) % 360
    guard a != 0, !src.isEmpty, src.count >= width * height else { return (src, width, height) }
    var out = src
    switch a {
      case 90:
        // (x, y) -> (height - 1 - y, x); output is `height` wide, `width` tall.
        for y in 0..<height {
          for x in 0..<width {
            out[x * height + (height - 1 - y)] = src[y * width + x]
          }
        }
        return (out, height, width)
      case 180:
        let n = width * height
        for i in 0..<n { out[n - 1 - i] = src[i] }
        return (out, width, height)
      case 270:
        // (x, y) -> (y, width - 1 - x); output is `height` wide, `width` tall.
        for y in 0..<height {
          for x in 0..<width {
            out[(width - 1 - x) * height + y] = src[y * width + x]
          }
        }
        return (out, height, width)
      default:
        return (src, width, height)
    }
  }

  /// The record path: the same permutation as the generic `rotate` for 16-bit pixels, by vImage (a pure copy of
  /// 16-bit words, so the bytes are identical). `src` has `height` rows of `width` pixels, `rowBytes` apart.
  /// Output size is `(height, width)` for 90 and 270.
  public static func rotateU16(
    base: UnsafeRawPointer, rowBytes: Int, width: Int, height: Int, angle: Int
  ) -> (pixels: [UInt16], width: Int, height: Int) {
    let a = ((angle % 360) + 360) % 360
    let swap = a == 90 || a == 270
    let ow = swap ? height : width, oh = swap ? width : height
    let constant: Int
    switch a {
      case 90: constant = kRotate90DegreesClockwise
      case 180: constant = kRotate180DegreesClockwise
      case 270: constant = kRotate270DegreesClockwise
      default: constant = kRotate0DegreesClockwise
    }
    guard width > 0, height > 0 else { return ([], width, height) }
    var failed = false
    let out = [UInt16](unsafeUninitializedCapacity: width * height) { buf, count in
      var s = vImage_Buffer(
        data: UnsafeMutableRawPointer(mutating: base), height: vImagePixelCount(height),
        width: vImagePixelCount(width), rowBytes: rowBytes)
      var d = vImage_Buffer(
        data: buf.baseAddress!, height: vImagePixelCount(oh), width: vImagePixelCount(ow), rowBytes: ow * 2)
      let err = vImageRotate90_Planar16U(&s, &d, UInt8(constant), 0, vImage_Flags(kvImageNoFlags))
      failed = err != kvImageNoError
      count = failed ? 0 : width * height
    }
    if failed { return ([], ow, oh) }
    return (out, ow, oh)
  }

  /// `rotate` for 16-bit pixels by vImage; the same result as the generic one (including the pass-through
  /// cases and the untouched tail of a source longer than `width * height`).
  public static func rotate(
    _ src: [UInt16], width: Int, height: Int, angle: Int
  ) -> (pixels: [UInt16], width: Int, height: Int) {
    let a = ((angle % 360) + 360) % 360
    guard a != 0, !src.isEmpty, src.count >= width * height, width > 0, height > 0, a % 90 == 0 else {
      return rotateGeneric(src, width: width, height: height, angle: angle)
    }
    var r = src.withUnsafeBytes {
      rotateU16(base: $0.baseAddress!, rowBytes: width * 2, width: width, height: height, angle: a)
    }
    if r.pixels.count < src.count { r.pixels.append(contentsOf: src[r.pixels.count...]) }
    return r
  }

  /// Intrinsics after rotating the image. `width` / `height` are the unrotated image size, coordinates are
  /// continuous pixel coordinates.
  public static func rotateIntrinsics(
    fx: Double, fy: Double, cx: Double, cy: Double, width: Int, height: Int, angle: Int
  ) -> (fx: Double, fy: Double, cx: Double, cy: Double) {
    let w = Double(width)
    let h = Double(height)
    switch ((angle % 360) + 360) % 360 {
      case 90: return (fy, fx, h - cy, cx)
      case 180: return (fx, fy, w - cx, h - cy)
      case 270: return (fy, fx, cy, w - cx)
      default: return (fx, fy, cx, cy)
    }
  }

  /// Converts `depth` to Float16 metres, rotates it to `orientation` and builds the record with intrinsics
  /// for the rotated map. No per-pixel confidence is available from AVFoundation, so `confidence` is nil.
  /// Missing calibration gives zero intrinsics. Returns nil if the pixel buffer cannot be read.
  public static func uprightRecord(
    from depth: AVDepthData, t: Double, videoT: Double, orientation: VideoOrientation
  ) -> LidarRecord? {
    let converted =
      depth.depthDataType == kCVPixelFormatType_DepthFloat16
      ? depth : depth.converting(toDepthDataType: kCVPixelFormatType_DepthFloat16)
    let map = converted.depthDataMap
    guard CVPixelBufferGetPixelFormatType(map) == kCVPixelFormatType_DepthFloat16 else { return nil }

    CVPixelBufferLockBaseAddress(map, .readOnly)
    defer { CVPixelBufferUnlockBaseAddress(map, .readOnly) }
    guard let base = CVPixelBufferGetBaseAddress(map) else { return nil }
    let w = CVPixelBufferGetWidth(map)
    let h = CVPixelBufferGetHeight(map)
    let bytesPerRow = CVPixelBufferGetBytesPerRow(map)
    let angle = Int(orientation.rotationAngle)
    let rotated = rotateU16(base: UnsafeRawPointer(base), rowBytes: bytesPerRow, width: w, height: h, angle: angle)

    var k: (fx: Double, fy: Double, cx: Double, cy: Double) = (0, 0, 0, 0)
    if let calibration = converted.cameraCalibrationData {
      let m = calibration.intrinsicMatrix
      let ref = calibration.intrinsicMatrixReferenceDimensions
      if ref.width > 0, ref.height > 0 {
        let sx = Double(w) / Double(ref.width)
        let sy = Double(h) / Double(ref.height)
        k = rotateIntrinsics(
          fx: Double(m.columns.0.x) * sx, fy: Double(m.columns.1.y) * sy,
          cx: Double(m.columns.2.x) * sx, cy: Double(m.columns.2.y) * sy,
          width: w, height: h, angle: angle
        )
      }
    }
    return LidarRecord(
      t: t, videoT: videoT, w: rotated.width, h: rotated.height,
      fx: Float(k.fx), fy: Float(k.fy), cx: Float(k.cx), cy: Float(k.cy),
      depthBits: rotated.pixels, confidence: nil
    )
  }
}
