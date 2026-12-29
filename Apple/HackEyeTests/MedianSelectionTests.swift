//
//  MedianSelectionTests.swift
//  HackEyeTests
//
//  The selection based medians against the old full-sort ones: bit-identical results.
//

import Foundation
import Testing
@testable import HackEye

@_optimize(speed) private func refMedianF(_ a: [Float]) -> Float {
  if a.isEmpty { return .nan }
  let s = a.sorted()
  let m = s.count / 2
  return s.count % 2 == 1 ? s[m] : (s[m - 1] + s[m]) / 2
}
private func refMedianD(_ a: [Double]) -> Double {
  if a.isEmpty || a.contains(where: \.isNaN) { return .nan }
  let s = a.sorted()
  let m = s.count / 2
  return s.count % 2 == 1 ? s[m] : (s[m - 1] + s[m]) / 2
}
private func refMedianFNaNChecked(_ a: [Float]) -> Float {
  if a.isEmpty || a.contains(where: \.isNaN) { return .nan }
  return refMedianF(a)
}

private struct SplitMix: RandomNumberGenerator {
  var s: UInt64
  mutating func next() -> UInt64 {
    s &+= 0x9E37_79B9_7F4A_7C15
    var z = s
    z = (z ^ (z >> 30)) &* 0xBF58_476D_1CE4_E5B9
    z = (z ^ (z >> 27)) &* 0x94D0_49BB_1331_11EB
    return z ^ (z >> 31)
  }
}

@Suite("Median by selection")
struct MedianSelectionTests {
  private func floats(_ rng: inout SplitMix, count: Int, kind: Int) -> [Float] {
    (0..<count).map { _ in
      switch kind {
        case 0: return Float.random(in: -100...100, using: &rng)
        case 1: return Float(Int.random(in: -3...3, using: &rng))  // many ties
        case 2: return [0, -0.0, 0, -0.0, 1, -1].randomElement(using: &rng)!  // signed zeros
        case 3: return [Float.infinity, -.infinity, 0, 1, -1, .greatestFiniteMagnitude, .leastNonzeroMagnitude].randomElement(using: &rng)!
        case 4: return Float(bitPattern: UInt32.random(in: 0...UInt32.max, using: &rng))  // any bits; NaN mapped below
        default: return 7
      }
    }.map { $0.isNaN ? 0.25 : $0 }
  }

  @Test func floatMediansAreBitIdentical() {
    var rng = SplitMix(s: 1)
    var checked = 0
    for n in Array(0...40) + [63, 64, 65, 100, 255, 256, 1000, 4097, 20000] {
      for kind in 0...5 {
        for _ in 0..<(n > 1000 ? 3 : 25) {
          var a = floats(&rng, count: n, kind: kind)
          if kind == 5 && n > 2 { a[Int.random(in: 0..<n, using: &rng)] = 8 }
          #expect(numpyMedian(a).bitPattern == refMedianF(a).bitPattern, "n=\(n) kind=\(kind)")
          #expect(NP16.median(a).bitPattern == refMedianFNaNChecked(a).bitPattern)
          let d = a.map(Double.init)
          #expect(NP.median(d).bitPattern == refMedianD(d).bitPattern)
          checked += 1
        }
      }
    }
    #expect(checked > 1000)
  }

  @Test func sortedAndReverseInputs() {
    for n in [1, 2, 3, 16, 17, 33, 1000, 1001] {
      let up = (0..<n).map { Float($0) * 0.37 - 5 }
      for a in [up, up.reversed(), up.map { _ in Float(2) }] {
        #expect(numpyMedian(a).bitPattern == refMedianF(a).bitPattern)
        #expect(NP.median(a.map(Double.init)).bitPattern == refMedianD(a.map(Double.init)).bitPattern)
      }
    }
  }

  @Test func nanSemanticsKept() {
    var rng = SplitMix(s: 9)
    for n in [1, 2, 3, 4, 7, 20, 200] {
      for _ in 0..<20 {
        var a = (0..<n).map { _ in Float.random(in: -5...5, using: &rng) }
        for _ in 0..<Int.random(in: 1...3, using: &rng) { a[Int.random(in: 0..<n, using: &rng)] = .nan }
        // numpyMedian keeps the sort for NaN (no NaN check in the original)
        #expect(numpyMedian(a).bitPattern == refMedianF(a).bitPattern)
        #expect(NP16.median(a).isNaN)
        #expect(NP.median(a.map(Double.init)).isNaN)
      }
    }
    #expect(numpyMedian([]).isNaN && NP.median([]).isNaN && NP16.median([]).isNaN)
    // negative-payload / signalling NaN
    let weird = [Float(bitPattern: 0xffc0_0001), 1, 2, Float(bitPattern: 0x7fa0_0000)]
    #expect(numpyMedian(weird).bitPattern == refMedianF(weird).bitPattern)
  }

  @Test func benchmark() {
    var rng = SplitMix(s: 3)
    for n in [30, 300, 5000, 20000, 60000] {
      let a = (0..<n).map { _ in Float.random(in: -10...10, using: &rng) }
      let reps = max(3, 400_000 / n)
      var sink: Float = 0
      let t0 = ContinuousClock.now
      for _ in 0..<reps { sink += refMedianF(a) }
      let t1 = ContinuousClock.now
      for _ in 0..<reps { sink += numpyMedian(a) }
      let t2 = ContinuousClock.now
      func us(_ d: Duration) -> Double { Double(d.components.attoseconds) / 1e12 / Double(reps) + Double(d.components.seconds) * 1e6 / Double(reps) }
      print("BENCH median n=\(n): old \(String(format: "%.1f", us(t1 - t0))) us, new \(String(format: "%.1f", us(t2 - t1))) us (\(sink))")
    }
  }
}
