//
//  ARKitDepthRecord.swift
//  HackEye
//
//  Turns an ARKit `sceneDepth` map into the `HELIDAR1` record of the Lab spec section 5 (HKA26.2): Float32
//  metres become Float16, depth and confidence are rotated upright like the video, and the colour image's
//  intrinsics are scaled to the depth map's size and rotated with it.
//

import CoreVideo
import Foundation

extension DepthMapRotation {
  /// Nil when the depth map is not `DepthFloat32` or cannot be read.
  public nonisolated static func uprightRecord(
    arkit map: ARKitDepthMap, t: Double, videoT: Double, orientation: VideoOrientation
  ) -> LidarRecord? {
    let depth = map.depthMap
    guard CVPixelBufferGetPixelFormatType(depth) == kCVPixelFormatType_DepthFloat32 else { return nil }
    let w = CVPixelBufferGetWidth(depth)
    let h = CVPixelBufferGetHeight(depth)
    guard w > 0, h > 0, map.imageW > 0, map.imageH > 0 else { return nil }

    CVPixelBufferLockBaseAddress(depth, .readOnly)
    defer { CVPixelBufferUnlockBaseAddress(depth, .readOnly) }
    guard let base = CVPixelBufferGetBaseAddress(depth) else { return nil }
    let bytesPerRow = CVPixelBufferGetBytesPerRow(depth)
    var bits = [UInt16](repeating: 0, count: w * h)
    for y in 0..<h {
      let row = base.advanced(by: y * bytesPerRow).assumingMemoryBound(to: Float.self)
      for x in 0..<w {
        bits[y * w + x] = Float16(row[x]).bitPattern
      }
    }

    let angle = Int(orientation.rotationAngle)
    let rotated = rotate(bits, width: w, height: h, angle: angle)

    var confidence: [UInt8]?
    if let confidenceMap = map.confidenceMap,
      CVPixelBufferGetWidth(confidenceMap) == w, CVPixelBufferGetHeight(confidenceMap) == h
    {
      CVPixelBufferLockBaseAddress(confidenceMap, .readOnly)
      defer { CVPixelBufferUnlockBaseAddress(confidenceMap, .readOnly) }
      if let confidenceBase = CVPixelBufferGetBaseAddress(confidenceMap) {
        let confidenceRow = CVPixelBufferGetBytesPerRow(confidenceMap)
        var values = [UInt8](repeating: 0, count: w * h)
        for y in 0..<h {
          let row = confidenceBase.advanced(by: y * confidenceRow).assumingMemoryBound(to: UInt8.self)
          for x in 0..<w { values[y * w + x] = row[x] }
        }
        confidence = rotate(values, width: w, height: h, angle: angle).pixels
      }
    }

    let sx = Double(w) / Double(map.imageW)
    let sy = Double(h) / Double(map.imageH)
    let k = rotateIntrinsics(
      fx: Double(map.fx) * sx, fy: Double(map.fy) * sy, cx: Double(map.cx) * sx, cy: Double(map.cy) * sy,
      width: w, height: h, angle: angle
    )
    return LidarRecord(
      t: t, videoT: videoT, w: rotated.width, h: rotated.height,
      fx: Float(k.fx), fy: Float(k.fy), cx: Float(k.cx), cy: Float(k.cy),
      depthBits: rotated.pixels, confidence: confidence
    )
  }
}
