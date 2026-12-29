//
//  DepthRotationVImageTests.swift
//  HackEyeTests
//
//  The vImage record rotation against the old per-pixel one: identical bytes.
//

import Foundation
import Testing
@testable import HackEye

/// The old implementation, kept as the reference.
@_optimize(speed)
private func refRotate<T>(_ src: [T], width: Int, height: Int, angle: Int) -> (pixels: [T], width: Int, height: Int) {
  let a = ((angle % 360) + 360) % 360
  guard a != 0, !src.isEmpty, src.count >= width * height else { return (src, width, height) }
  var out = src
  switch a {
    case 90:
      for y in 0..<height { for x in 0..<width { out[x * height + (height - 1 - y)] = src[y * width + x] } }
      return (out, height, width)
    case 180:
      let n = width * height
      for i in 0..<n { out[n - 1 - i] = src[i] }
      return (out, width, height)
    case 270:
      for y in 0..<height { for x in 0..<width { out[(width - 1 - x) * height + y] = src[y * width + x] } }
      return (out, height, width)
    default:
      return (src, width, height)
  }
}

@Suite("Depth rotation by vImage")
struct DepthRotationVImageTests {
  private func random(_ n: Int, seed: UInt64) -> [UInt16] {
    var s = seed
    return (0..<n).map { _ in
      s = s &* 6_364_136_223_846_793_005 &+ 1_442_695_040_888_963_407
      return UInt16(truncatingIfNeeded: s >> 40)
    }
  }

  @Test func identicalOnAllAnglesAndOddSizes() {
    let sizes = [(1, 1), (1, 7), (7, 1), (2, 3), (3, 2), (5, 5), (16, 9), (17, 31), (33, 64), (255, 193), (256, 192), (257, 191), (640, 480)]
    var n = 0
    for (w, h) in sizes {
      let src = random(w * h, seed: UInt64(w * 1000 + h))
      for angle in [-270, -180, -90, 0, 45, 90, 180, 270, 360, 450, 540, 630] {
        let a = DepthMapRotation.rotate(src, width: w, height: h, angle: angle)
        let b = refRotate(src, width: w, height: h, angle: angle)
        #expect(a.pixels == b.pixels && a.width == b.width && a.height == b.height, "\(w)x\(h) @ \(angle)")
        n += 1
      }
    }
    #expect(n > 100)
  }

  @Test func edgeCases() {
    let empty: [UInt16] = []
    #expect(DepthMapRotation.rotate(empty, width: 0, height: 0, angle: 90).pixels == [])
    // too short a source: passed through
    let short = random(5, seed: 1)
    let r = DepthMapRotation.rotate(short, width: 3, height: 3, angle: 90)
    #expect(r.pixels == short && r.width == 3 && r.height == 3)
    // a source longer than width * height keeps its tail
    let long = random(20, seed: 2)
    for angle in [90, 180, 270] {
      let a = DepthMapRotation.rotate(long, width: 3, height: 4, angle: angle)
      let b = refRotate(long, width: 3, height: 4, angle: angle)
      #expect(a.pixels == b.pixels && a.width == b.width && a.height == b.height)
    }
    // zero sizes with a non-empty source
    for angle in [90, 180, 270] {
      let a = DepthMapRotation.rotate(long, width: 0, height: 4, angle: angle)
      let b = refRotate(long, width: 0, height: 4, angle: angle)
      #expect(a.pixels == b.pixels && a.width == b.width && a.height == b.height)
    }
  }

  @Test func rowPaddingIsSkipped() {
    let w = 13, h = 9, stride = 13 + 5
    let tight = random(w * h, seed: 5)
    var padded = [UInt16](repeating: 0xdead, count: stride * h)
    for y in 0..<h { for x in 0..<w { padded[y * stride + x] = tight[y * w + x] } }
    for angle in [0, 90, 180, 270] {
      let a = padded.withUnsafeBytes {
        DepthMapRotation.rotateU16(base: $0.baseAddress!, rowBytes: stride * 2, width: w, height: h, angle: angle)
      }
      let b = refRotate(tight, width: w, height: h, angle: angle)
      #expect(a.pixels == b.pixels && a.width == b.width && a.height == b.height, "angle \(angle)")
    }
  }

  @Test func benchmark256x192() {
    let w = 256, h = 192
    let src = random(w * h, seed: 9)
    let reps = 2000
    var sink = 0
    for angle in [90, 270, 180] {
      let t0 = ContinuousClock.now
      // old = the generic per-pixel code, built in the app (-O)
      for _ in 0..<reps { sink &+= Int(DepthMapRotation.rotateGeneric(src, width: w, height: h, angle: angle).pixels[5]) }
      let t1 = ContinuousClock.now
      for _ in 0..<reps { sink &+= Int(DepthMapRotation.rotate(src, width: w, height: h, angle: angle).pixels[5]) }
      let t2 = ContinuousClock.now
      func us(_ d: Duration) -> Double { (Double(d.components.attoseconds) / 1e12 + Double(d.components.seconds) * 1e6) / Double(reps) }
      print("BENCH rotate 256x192 @\(angle): old \(String(format: "%.1f", us(t1 - t0))) us, new \(String(format: "%.1f", us(t2 - t1))) us (\(sink))")
    }
  }
}
