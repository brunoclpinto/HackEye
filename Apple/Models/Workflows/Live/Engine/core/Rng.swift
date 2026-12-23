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
    public mutating func nextUInt32() -> UInt32 {
        if pos == 624 { generate() }
        var y = key[pos]
        pos += 1
        y ^= y >> 11
        y ^= (y << 7) & 0x9d2c_5680
        y ^= (y << 15) & 0xefc6_0000
        y ^= y >> 18
        return y
    }

    public mutating func nextUInt64() -> UInt64 { (UInt64(nextUInt32()) << 32) | UInt64(nextUInt32()) }

    /// `random_interval(max)`: uniform in [0, max] by masked rejection.
    public mutating func randomInterval(_ max: UInt64) -> UInt64 {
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
    public mutating func permutation(_ n: Int) -> [Int] {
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
    public mutating func choiceNoReplace(_ n: Int, _ size: Int) -> [Int] { Array(permutation(n).prefix(size)) }

    /// `randint(low, high, size=count)` (int64): masked rejection on 32-bit draws while the range fits.
    public mutating func randint(_ low: Int, _ high: Int, count: Int) -> [Int] {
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
