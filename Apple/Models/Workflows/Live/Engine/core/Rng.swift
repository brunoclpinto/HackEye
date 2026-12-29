//
//  Rng.swift
//  HackEye
//
//  numpy's legacy `np.random.RandomState` (MT19937), bit for bit, for the parts the engine draws from: the plane
//  fits' RANSAC (`RandomState(12345).choice(n, 3, replace=False)` = `permutation(n)[:3]`,
//  `RandomState(7).randint(0, n, size)`). The fits are deterministic in the Lab; the same draws keep them identical.
//

import Foundation

// py: numpy/random/mtrand.pyx:RandomState (legacy seeding, random_interval, shuffle, randint)
public nonisolated struct LegacyRandomState: Sendable {
    private var key = [UInt32](repeating: 0, count: 624)
    private var pos = 624

    /// `RandomState(seed)` (an integer seed: `mt19937_seed`).
    public init(seed: UInt32) {
        var s = seed
        for i in 0..<624 {
            key[i] = s
            s = 1_812_433_253 &* (s ^ (s >> 30)) &+ UInt32(i + 1)
        }
        pos = 624
    }

    /// The twist of all 624 words (`mt19937_gen`), on a raw pointer.
    @inline(__always)
    private static func twist(_ key: UnsafeMutablePointer<UInt32>) {
        let n = 624, m = 397
        let upper: UInt32 = 0x8000_0000, lower: UInt32 = 0x7fff_ffff, matrixA: UInt32 = 0x9908_b0df
        var i = 0
        while i < n - m {
            let y = (key[i] & upper) | (key[i + 1] & lower)
            key[i] = key[i + m] ^ (y >> 1) ^ ((0 &- (y & 1)) & matrixA)
            i += 1
        }
        while i < n - 1 {
            let y = (key[i] & upper) | (key[i + 1] & lower)
            key[i] = key[i + m - n] ^ (y >> 1) ^ ((0 &- (y & 1)) & matrixA)
            i += 1
        }
        let y = (key[n - 1] & upper) | (key[0] & lower)
        key[n - 1] = key[m - 1] ^ (y >> 1) ^ ((0 &- (y & 1)) & matrixA)
    }

    /// `mt19937_next32` on a raw pointer and a local position.
    @inline(__always)
    private static func next32(_ key: UnsafeMutablePointer<UInt32>, _ pos: inout Int) -> UInt32 {
        if pos == 624 { twist(key); pos = 0 }
        var y = key[pos]
        pos += 1
        y ^= y >> 11
        y ^= (y << 7) & 0x9d2c_5680
        y ^= (y << 15) & 0xefc6_0000
        y ^= y >> 18
        return y
    }

    /// The smallest all-ones mask covering `max` (numpy's shift cascade), for `max > 0`.
    @inline(__always)
    private static func mask(_ max: UInt64) -> UInt64 { UInt64.max >> UInt64(max.leadingZeroBitCount) }

    /// `random_interval(max)` on a raw pointer and a local position.
    @inline(__always)
    private static func interval(_ key: UnsafeMutablePointer<UInt32>, _ pos: inout Int, _ max: UInt64) -> UInt64 {
        if max == 0 { return 0 }
        let mask = mask(max)
        if max <= 0xffff_ffff {
            let m32 = UInt32(truncatingIfNeeded: mask), max32 = UInt32(truncatingIfNeeded: max)
            while true {
                let v = next32(key, &pos) & m32
                if v <= max32 { return UInt64(v) }
            }
        }
        while true {
            let hi = UInt64(next32(key, &pos))
            let v = ((hi << 32) | UInt64(next32(key, &pos))) & mask
            if v <= max { return v }
        }
    }

    /// `mt19937_next32` (genrand_int32).
    public mutating func nextUInt32() -> UInt32 {
        var p = pos
        let v = key.withUnsafeMutableBufferPointer { Self.next32($0.baseAddress!, &p) }
        pos = p
        return v
    }

    public mutating func nextUInt64() -> UInt64 { (UInt64(nextUInt32()) << 32) | UInt64(nextUInt32()) }

    /// `random_interval(max)`: uniform in [0, max] by masked rejection.
    public mutating func randomInterval(_ max: UInt64) -> UInt64 {
        var p = pos
        let v = key.withUnsafeMutableBufferPointer { Self.interval($0.baseAddress!, &p, max) }
        pos = p
        return v
    }

    /// The first `keep` entries of `permutation(n)`: `arange(n)` shuffled (Fisher-Yates from the end,
    /// `random_interval`). The whole shuffle is drawn (the stream is the same as the full permutation's).
    private mutating func shuffled(_ n: Int, keep: Int) -> [Int] {
        var p = pos
        if keep >= 1, keep <= 4, keep < n, n - 1 <= 0xffff_ffff {
            // Only the first `keep` entries are wanted: draw every j (the stream is the full shuffle's), then undo the
            // swaps backwards on the `keep` final positions; where they started is their value (arange).
            let js = [UInt32](unsafeUninitializedCapacity: n - 1) { b, count in
                key.withUnsafeMutableBufferPointer { kb in
                    let k = kb.baseAddress!
                    var i = n - 1, w = 0
                    while i >= 1 {
                        b[w] = UInt32(truncatingIfNeeded: Self.interval(k, &p, UInt64(i)))
                        w += 1
                        i -= 1
                    }
                }
                count = n - 1
            }
            pos = p
            var q = (0, 1, 2, 3)
            js.withUnsafeBufferPointer { jb in
                var i = 1
                while i < n {
                    let j = Int(jb[n - 1 - i])
                    q.0 = q.0 == i ? j : (q.0 == j ? i : q.0)
                    q.1 = q.1 == i ? j : (q.1 == j ? i : q.1)
                    q.2 = q.2 == i ? j : (q.2 == j ? i : q.2)
                    q.3 = q.3 == i ? j : (q.3 == j ? i : q.3)
                    i += 1
                }
            }
            return Array([q.0, q.1, q.2, q.3][0..<keep])
        }
        let out = [Int](unsafeUninitializedCapacity: n) { a, count in
            for i in 0..<n { a[i] = i }
            key.withUnsafeMutableBufferPointer { kb in
                let k = kb.baseAddress!
                var i = n - 1
                while i >= 1 {
                    let j = Int(Self.interval(k, &p, UInt64(i)))
                    let t = a[i]; a[i] = a[j]; a[j] = t
                    i -= 1
                }
            }
            count = n
        }
        pos = p
        return keep >= n ? out : Array(out[0..<keep])
    }

    /// `permutation(n)`: `arange(n)` shuffled (Fisher-Yates from the end, `random_interval`).
    public mutating func permutation(_ n: Int) -> [Int] { shuffled(n, keep: n) }

    /// `choice(n, size, replace=False)` without weights = `permutation(n)[:size]`.
    public mutating func choiceNoReplace(_ n: Int, _ size: Int) -> [Int] { shuffled(n, keep: max(0, size)) }

    /// `randint(low, high, size=count)` (int64): masked rejection on 32-bit draws while the range fits.
    public mutating func randint(_ low: Int, _ high: Int, count: Int) -> [Int] {
        let rng = UInt64(high - 1 - low)
        if rng == 0 { return [Int](repeating: low, count: count) }
        let mask = Self.mask(rng)
        var p = pos
        var out = [Int]()
        out.reserveCapacity(count)
        key.withUnsafeMutableBufferPointer { kb in
            let k = kb.baseAddress!
            for _ in 0..<count {
                if rng <= 0xffff_ffff {
                    if rng == 0xffff_ffff { out.append(low + Int(Self.next32(k, &p))); continue }
                    var v: UInt64
                    repeat { v = UInt64(Self.next32(k, &p)) & mask } while v > rng
                    out.append(low + Int(v))
                } else {
                    var v: UInt64
                    repeat {
                        let hi = UInt64(Self.next32(k, &p))
                        v = ((hi << 32) | UInt64(Self.next32(k, &p))) & mask
                    } while v > rng
                    out.append(low + Int(v))
                }
            }
        }
        pos = p
        return out
    }
}

/// numpy's `np.random.default_rng(seed)`: `SeedSequence` + `PCG64` (XSL-RR 128/64), with the `Generator` draws the
/// face / edge test uses (`integers` and `choice(n, m, replace=False)`, both on Lemire's bounded 32-bit method).
// py: numpy/random/_pcg64.pyx:PCG64, numpy/random/bit_generator.pyx:SeedSequence, numpy/random/_generator.pyx:Generator
public nonisolated struct PCG64Generator: Sendable {
    private var hi: UInt64, lo: UInt64          // the 128-bit LCG state
    private let incHi: UInt64, incLo: UInt64
    private var hasUInt32 = false
    private var uinteger: UInt32 = 0
    private static let mulHi: UInt64 = 2_549_297_995_355_413_924, mulLo: UInt64 = 4_865_540_595_714_422_341

    public init(seed: UInt32) {
        // SeedSequence(seed): pool of 4 words from the entropy [seed]
        let initA: UInt32 = 0x43b0_d7e5, multA: UInt32 = 0x931e_8875, initB: UInt32 = 0x8b51_f9dd, multB: UInt32 = 0x58f3_8ded
        let mixL: UInt32 = 0xca01_f9dd, mixR: UInt32 = 0x4973_f715
        var hc = initA
        func hashmix(_ v: UInt32) -> UInt32 {
            var value = v ^ hc
            hc = hc &* multA
            value = value &* hc
            return value ^ (value >> 16)
        }
        func mix(_ x: UInt32, _ y: UInt32) -> UInt32 {
            let r = mixL &* x &- mixR &* y
            return r ^ (r >> 16)
        }
        var pool = [UInt32](repeating: 0, count: 4)
        for i in 0..<4 { pool[i] = hashmix(i == 0 ? seed : 0) }
        for s in 0..<4 { for d in 0..<4 where s != d { pool[d] = mix(pool[d], hashmix(pool[s])) } }
        // generate_state(4, uint64): 8 uint32 words, little-endian pairs
        var h2 = initB
        var w = [UInt32](repeating: 0, count: 8)
        for i in 0..<8 {
            var v = pool[i % 4] ^ h2
            h2 = h2 &* multB
            v = v &* h2
            w[i] = v ^ (v >> 16)
        }
        let v64 = (0..<4).map { UInt64(w[2 * $0]) | (UInt64(w[2 * $0 + 1]) << 32) }
        // pcg64_set_seed: state = (v0 << 64) + v1, inc = (v2 << 64) + v3; srandom: inc = (inc << 1) | 1
        incHi = (v64[2] << 1) | (v64[3] >> 63)
        incLo = (v64[3] << 1) | 1
        hi = 0; lo = 0
        step()
        let (l, c) = lo.addingReportingOverflow(v64[1])
        lo = l
        hi = hi &+ v64[0] &+ (c ? 1 : 0)
        step()
    }

    private mutating func step() {
        // state = state * MUL + inc (mod 2^128)
        let p = lo.multipliedFullWidth(by: Self.mulLo)
        var nh = p.high &+ lo &* Self.mulHi &+ hi &* Self.mulLo
        let (nl, c) = p.low.addingReportingOverflow(incLo)
        nh = nh &+ incHi &+ (c ? 1 : 0)
        (hi, lo) = (nh, nl)
    }

    /// The 128-bit state as (high, low) (for the tests).
    public var state: (UInt64, UInt64) { (hi, lo) }

    public mutating func nextUInt64() -> UInt64 {
        step()
        let x = hi ^ lo
        let rot = UInt64(hi >> 58)
        return (x >> rot) | (x << ((64 &- rot) & 63))
    }

    public mutating func nextUInt32() -> UInt32 {
        if hasUInt32 { hasUInt32 = false; return uinteger }
        let n = nextUInt64()
        hasUInt32 = true
        uinteger = UInt32(n >> 32)
        return UInt32(n & 0xffff_ffff)
    }

    /// `random_bounded_uint64(0, rng)` for rng below 2^32 - 1: Lemire's method on a 32-bit draw.
    mutating func boundedLemire(_ rng: UInt64) -> UInt64 {
        if rng == 0 { return 0 }
        precondition(rng < 0xffff_ffff, "Generator: only ranges below 2^32 are ported")
        let excl = rng + 1
        var m = UInt64(nextUInt32()) * excl
        var left = m & 0xffff_ffff
        if left < excl {
            let threshold = (UInt64(UInt32.max) - rng) % excl
            while left < threshold { m = UInt64(nextUInt32()) * excl; left = m & 0xffff_ffff }
        }
        return m >> 32
    }

    /// `Generator.integers(low, high, count)` (int64, high exclusive, a range below 2^32).
    public mutating func integers(_ low: Int, _ high: Int, count: Int) -> [Int] {
        (0..<count).map { _ in low + Int(boundedLemire(UInt64(high - low - 1))) }
    }

    /// `Generator.choice(n, m, replace=False)` (shuffle=True, no p) for n <= 10000: Floyd's sampling, then a
    /// Fisher-Yates shuffle of the sample (`_shuffle_int(m, 1)`).
    public mutating func choiceNoReplace(_ n: Int, _ m: Int) -> [Int] {
        precondition(!(n > 10000 && m > n / 50), "Generator.choice: the tail-shuffle branch is not ported")
        var seen = Set<Int>()
        var idx = [Int](repeating: 0, count: m)
        for j in (n - m)..<n {
            let val = Int(boundedLemire(UInt64(j)))
            if seen.insert(val).inserted { idx[j - n + m] = val } else { seen.insert(j); idx[j - n + m] = j }
        }
        var i = m - 1
        while i >= 1 {
            let k = Int(boundedLemire(UInt64(i)))
            idx.swapAt(i, k)
            i -= 1
        }
        return idx
    }
}
