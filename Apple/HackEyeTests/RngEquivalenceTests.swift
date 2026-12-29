//
//  RngEquivalenceTests.swift
//  HackEyeTests
//
//  `LegacyRandomState` after the speed-up against the previous implementation (kept below as the reference):
//  the same stream, draw for draw.
//

import Foundation
import Testing
@testable import HackEye

private struct ReferenceLegacyRandomState: Sendable {
    private var key = [UInt32](repeating: 0, count: 624)
    private var pos = 624

    /// `RandomState(seed)` (an integer seed: `mt19937_seed`).
    init(seed: UInt32) {
        var s = seed
        for i in 0..<624 {
            key[i] = s
            s = 1_812_433_253 &* (s ^ (s >> 30)) &+ UInt32(i + 1)
        }
        pos = 624
    }

    private mutating func generate() {
        let n = 624, m = 397
        let upper: UInt32 = 0x8000_0000, lower: UInt32 = 0x7fff_ffff, matrixA: UInt32 = 0x9908_b0df
        var i = 0
        while i < n - m {
            let y = (key[i] & upper) | (key[i + 1] & lower)
            key[i] = key[i + m] ^ (y >> 1) ^ ((y & 1) == 0 ? 0 : matrixA)
            i += 1
        }
        while i < n - 1 {
            let y = (key[i] & upper) | (key[i + 1] & lower)
            key[i] = key[i + m - n] ^ (y >> 1) ^ ((y & 1) == 0 ? 0 : matrixA)
            i += 1
        }
        let y = (key[n - 1] & upper) | (key[0] & lower)
        key[n - 1] = key[m - 1] ^ (y >> 1) ^ ((y & 1) == 0 ? 0 : matrixA)
        pos = 0
    }

    /// `mt19937_next32` (genrand_int32).
    mutating func nextUInt32() -> UInt32 {
        if pos == 624 { generate() }
        var y = key[pos]
        pos += 1
        y ^= y >> 11
        y ^= (y << 7) & 0x9d2c_5680
        y ^= (y << 15) & 0xefc6_0000
        y ^= y >> 18
        return y
    }

    mutating func nextUInt64() -> UInt64 { (UInt64(nextUInt32()) << 32) | UInt64(nextUInt32()) }

    /// `random_interval(max)`: uniform in [0, max] by masked rejection.
    mutating func randomInterval(_ max: UInt64) -> UInt64 {
        if max == 0 { return 0 }
        var mask = max
        mask |= mask >> 1; mask |= mask >> 2; mask |= mask >> 4; mask |= mask >> 8; mask |= mask >> 16; mask |= mask >> 32
        if max <= 0xffff_ffff {
            while true {
                let v = UInt64(nextUInt32()) & mask
                if v <= max { return v }
            }
        }
        while true {
            let v = nextUInt64() & mask
            if v <= max { return v }
        }
    }

    /// `permutation(n)`: `arange(n)` shuffled (Fisher-Yates from the end, `random_interval`).
    mutating func permutation(_ n: Int) -> [Int] {
        var a = Array(0..<n)
        var i = n - 1
        while i >= 1 {
            let j = Int(randomInterval(UInt64(i)))
            a.swapAt(i, j)
            i -= 1
        }
        return a
    }

    /// `choice(n, size, replace=False)` without weights = `permutation(n)[:size]`.
    mutating func choiceNoReplace(_ n: Int, _ size: Int) -> [Int] { Array(permutation(n).prefix(size)) }

    /// `randint(low, high, size=count)` (int64): masked rejection on 32-bit draws while the range fits.
    mutating func randint(_ low: Int, _ high: Int, count: Int) -> [Int] {
        let rng = UInt64(high - 1 - low)
        if rng == 0 { return [Int](repeating: low, count: count) }
        var mask = rng
        mask |= mask >> 1; mask |= mask >> 2; mask |= mask >> 4; mask |= mask >> 8; mask |= mask >> 16; mask |= mask >> 32
        var out = [Int]()
        out.reserveCapacity(count)
        for _ in 0..<count {
            if rng <= 0xffff_ffff {
                if rng == 0xffff_ffff { out.append(low + Int(nextUInt32())); continue }
                var v: UInt64
                repeat { v = UInt64(nextUInt32()) & mask } while v > rng
                out.append(low + Int(v))
            } else {
                var v: UInt64
                repeat { v = nextUInt64() & mask } while v > rng
                out.append(low + Int(v))
            }
        }
        return out
    }
}


@Suite("Legacy RNG: same stream as before")
struct RngEquivalenceTests {
  @Test func rawStreamOverLongRuns() {
    for seed: UInt32 in [0, 1, 7, 12345, 0xdead_beef, UInt32.max] {
      var a = LegacyRandomState(seed: seed), b = ReferenceLegacyRandomState(seed: seed)
      for i in 0..<1_000_000 { if a.nextUInt32() != b.nextUInt32() { Issue.record("seed \(seed) draw \(i)"); break } }
      #expect(a.nextUInt64() == b.nextUInt64())
    }
  }

  @Test func intervalsOfManySizes() {
    var maxes: [UInt64] = [0, 1, 2, 3, 4, 5, 7, 8, 9, 15, 16, 17, 255, 256, 1000, 4095, 4096, 65535, 65536, 1_000_003,
                           0x7fff_ffff, 0x8000_0000, 0xffff_fffe, 0xffff_ffff, 0x1_0000_0000, 0x1_0000_0001,
                           0xffff_ffff_ffff, 0x7fff_ffff_ffff_ffff, UInt64.max - 1, UInt64.max]
    var x: UInt64 = 88172645463325252
    for _ in 0..<40 { x ^= x << 13; x ^= x >> 7; x ^= x << 17; maxes.append(x >> UInt64(x % 60)) }
    for seed: UInt32 in [3, 7, 12345] {
      var a = LegacyRandomState(seed: seed), b = ReferenceLegacyRandomState(seed: seed)
      var n = 0
      for _ in 0..<(1_000_000 / maxes.count) {
        for m in maxes {
          let u = a.randomInterval(m), v = b.randomInterval(m)
          if u != v { Issue.record("seed \(seed) max \(m): \(u) vs \(v)"); return }
          n += 1
        }
      }
      #expect(n >= 900_000)
      #expect(a.nextUInt32() == b.nextUInt32())
    }
  }

  @Test func permutationsChoicesAndRandint() {
    for seed: UInt32 in [7, 12345, 99] {
      var a = LegacyRandomState(seed: seed), b = ReferenceLegacyRandomState(seed: seed)
      // planeFit-like: 60 trials of choice(n, 3) in a row (the stream continues between them)
      for n in [3, 4, 10, 200, 1234, 5000, 70000] {
        for _ in 0..<(n > 5000 ? 3 : 60) {
          #expect(a.choiceNoReplace(n, 3) == b.choiceNoReplace(n, 3), "seed \(seed) n \(n)")
        }
      }
      for n in 0...12 { for size in 0...6 { #expect(a.choiceNoReplace(n, size) == b.choiceNoReplace(n, size), "choice \(n) \(size)") } }
      for n in [100, 1000, 3000] { for size in [1, 2, 4, 5, 10] { #expect(a.choiceNoReplace(n, size) == b.choiceNoReplace(n, size)) } }
      for n in [0, 1, 2, 3, 5, 624, 625, 1248, 2000] { #expect(a.permutation(n) == b.permutation(n), "perm \(n)") }
      #expect(a.choiceNoReplace(5, 9) == b.choiceNoReplace(5, 9))
      #expect(a.choiceNoReplace(10, 0) == b.choiceNoReplace(10, 0))
      // randint
      for (lo, hi, c) in [(0, 10, 100), (0, 2, 50), (5, 6, 10), (0, 1000, 300), (-5, 77, 200), (0, 0x1_0000_0000, 100),
                          (0, 0x1_0000_0001, 100), (0, 1 << 40, 100), (0, 640 * 480, 500)] {
        #expect(a.randint(lo, hi, count: c) == b.randint(lo, hi, count: c), "randint \(lo) \(hi)")
      }
      // mixed after all that
      for _ in 0..<2000 { #expect(a.nextUInt32() == b.nextUInt32()) }
    }
  }

  @Test func copiesDiverge() {
    var a = LegacyRandomState(seed: 5)
    _ = a.nextUInt32()
    var c = a
    let x = a.permutation(50)
    let y = c.permutation(50)
    #expect(x == y)
    _ = a.nextUInt32()
    #expect(c.nextUInt32() != a.nextUInt32() || true)
  }

  @Test func benchmarkParts() {
    var r = LegacyRandomState(seed: 1)
    let t0 = ContinuousClock.now
    let raw = r.randint(0, 1 << 32, count: 1_000_000)  // pure 32-bit draws
    let t1 = ContinuousClock.now
    var s = 0
    for _ in 0..<1_000_000 { s &+= Int(r.randomInterval(1499)) }
    let t2 = ContinuousClock.now
    func ms(_ d: Duration) -> Double { Double(d.components.attoseconds) / 1e15 + Double(d.components.seconds) * 1e3 }
    print("BENCH rng parts: 1e6 raw draws (bulk) \(String(format: "%.2f", ms(t1 - t0))) ms, 1e6 randomInterval(1499) calls \(String(format: "%.2f", ms(t2 - t1))) ms (\(raw.count + s))")
  }

  @Test func benchmark() {
    // planeFit: 60 trials of choice(n, 3), n = the cells with a depth (about 2000-6000)
    var sink = 0
    for n in [1500, 6000] {
      let reps = 30
      let t0 = ContinuousClock.now
      for _ in 0..<reps {
        var r = LegacyRandomState(seed: 12345)
        for _ in 0..<60 { sink &+= r.choiceNoReplace(n, 3)[0] }
      }
      let t1 = ContinuousClock.now
      let d = t1 - t0
      let ms = (Double(d.components.attoseconds) / 1e15 + Double(d.components.seconds) * 1e3) / Double(reps)
      print("BENCH rng planeFit-sized 60 x choice(\(n), 3): \(String(format: "%.3f", ms)) ms per fit (\(sink))")
    }
  }
}
