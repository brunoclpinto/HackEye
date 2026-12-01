//
//  DepthRotationTests.swift
//  HackEyeTests
//
//  `DepthMapRotation` (image and intrinsics) and `SampleBufferMetadata.uprightK` (Lab spec sections 4.2 and 5).
//

import Testing
@testable import HackEye

@Suite("Depth map rotation")
struct DepthRotationTests {

  private let source = [0, 1, 2, 3, 4, 5]  // width 3, height 2

  // MARK: - Image rotation

  @Test func rotate90SwapsSizeAndMovesPixels() {
    let r = DepthMapRotation.rotate(source, width: 3, height: 2, angle: 90)

    #expect(r.width == 2)
    #expect(r.height == 3)
    #expect(r.pixels == [3, 0, 4, 1, 5, 2])
  }

  @Test func rotate180ReversesPixels() {
    let r = DepthMapRotation.rotate(source, width: 3, height: 2, angle: 180)

    #expect(r.width == 3)
    #expect(r.height == 2)
    #expect(r.pixels == [5, 4, 3, 2, 1, 0])
  }

  @Test func rotate270() {
    let r = DepthMapRotation.rotate(source, width: 3, height: 2, angle: 270)

    #expect(r.width == 2)
    #expect(r.height == 3)
    #expect(r.pixels == [2, 5, 1, 4, 0, 3])
  }

  @Test func rotate0IsUnchanged() {
    let r = DepthMapRotation.rotate(source, width: 3, height: 2, angle: 0)

    #expect(r.width == 3)
    #expect(r.height == 2)
    #expect(r.pixels == source)
  }

  @Test func fourQuarterTurnsReturnOriginal() {
    var current = (pixels: source, width: 3, height: 2)
    for _ in 0..<4 {
      current = DepthMapRotation.rotate(current.pixels, width: current.width, height: current.height, angle: 90)
    }

    #expect(current.width == 3)
    #expect(current.height == 2)
    #expect(current.pixels == source)
  }

  // MARK: - Intrinsics

  @Test func intrinsics90() {
    let r = DepthMapRotation.rotateIntrinsics(fx: 1500, fy: 1600, cx: 100, cy: 200, width: 300, height: 400, angle: 90)

    #expect(r.fx == 1600)
    #expect(r.fy == 1500)
    #expect(r.cx == 400 - 200)
    #expect(r.cy == 100)
  }

  @Test func intrinsics180() {
    let r = DepthMapRotation.rotateIntrinsics(fx: 1500, fy: 1600, cx: 100, cy: 200, width: 300, height: 400, angle: 180)

    #expect(r.fx == 1500)
    #expect(r.fy == 1600)
    #expect(r.cx == 300 - 100)
    #expect(r.cy == 400 - 200)
  }

  @Test func intrinsics270() {
    let r = DepthMapRotation.rotateIntrinsics(fx: 1500, fy: 1600, cx: 100, cy: 200, width: 300, height: 400, angle: 270)

    #expect(r.fx == 1600)
    #expect(r.fy == 1500)
    #expect(r.cx == 200)
    #expect(r.cy == 300 - 100)
  }

  @Test func intrinsics0IsUnchanged() {
    let r = DepthMapRotation.rotateIntrinsics(fx: 1500, fy: 1600, cx: 100, cy: 200, width: 300, height: 400, angle: 0)

    #expect(r.fx == 1500)
    #expect(r.fy == 1600)
    #expect(r.cx == 100)
    #expect(r.cy == 200)
  }

  /// A principal point placed at a pixel centre must land on the centre of the pixel where `rotate` put that
  /// source pixel, for every angle. This ties the image rule and the intrinsics rule together.
  @Test func principalPointFollowsPixelRule() {
    let width = 3
    let height = 2
    let indices = Array(0..<(width * height))

    for angle in [90, 180, 270] {
      let rotated = DepthMapRotation.rotate(indices, width: width, height: height, angle: angle)
      for k in indices {
        let x = k % width
        let y = k / width
        // Where rotate put source pixel k in the output.
        let at = rotated.pixels.firstIndex(of: k)!
        let row = at / rotated.width
        let col = at % rotated.width

        let mapped = DepthMapRotation.rotateIntrinsics(
          fx: 1, fy: 1, cx: Double(x) + 0.5, cy: Double(y) + 0.5,
          width: width, height: height, angle: angle
        )
        #expect(mapped.cx == Double(col) + 0.5, "angle \(angle), pixel \(k)")
        #expect(mapped.cy == Double(row) + 0.5, "angle \(angle), pixel \(k)")
      }
    }
  }

  // MARK: - Upright intrinsics of a delivered buffer

  @Test func uprightKRotatesUnrotatedSensorMatrix() {
    // Buffer is upright 1080x1920 (portrait); the attachment still describes the 1920x1080 sensor image.
    let raw = (fx: 1500.0, fy: 1500.0, cx: 960.0, cy: 540.0)
    let k = SampleBufferMetadata.uprightK(raw, bufferWidth: 1080, bufferHeight: 1920, angle: 90)

    #expect(k == [1500, 1500, 1080 - 540, 960])
  }

  @Test func uprightKLeavesAlreadyUprightMatrixAlone() {
    let raw = (fx: 1500.0, fy: 1500.0, cx: 540.0, cy: 960.0)
    let k = SampleBufferMetadata.uprightK(raw, bufferWidth: 1080, bufferHeight: 1920, angle: 90)

    #expect(k == [1500, 1500, 540, 960])
  }

  @Test func uprightKAngle0IsAlwaysUnchanged() {
    let raw = (fx: 1500.0, fy: 1500.0, cx: 960.0, cy: 540.0)
    let k = SampleBufferMetadata.uprightK(raw, bufferWidth: 1080, bufferHeight: 1920, angle: 0)

    #expect(k == [1500, 1500, 960, 540])
  }
}
