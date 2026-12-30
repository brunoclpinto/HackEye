//
//  NumPy.swift
//  HackEye
//
//  The numpy / Python numerics the ported engine leans on, with numpy's exact semantics (lengths, sides, NaN
//  handling, tie rules), so that replaying the Lab's inputs gives the Lab's numbers (HKA26.2, rule stages in Double).
//

import Foundation

/// A float64 array of any rank in C order (numpy `ndarray`, dtype float64). Sensors (`accl` is (N, 3), `q` (N, 4), ...)
/// and the per-run series use it.
public nonisolated struct NDArray: Sendable, Equatable {
    public var shape: [Int]
    public var data: [Double]

    public init(shape: [Int], data: [Double]) {
        precondition(shape.reduce(1, *) == data.count, "NDArray shape \(shape) does not hold \(data.count) values")
        self.shape = shape
        self.data = data
    }

    public init(_ v: [Double]) { self.init(shape: [v.count], data: v) }

    public init(rows: [[Double]]) {
        let c = rows.first?.count ?? 0
        self.init(shape: [rows.count, c], data: rows.flatMap { $0 })
    }

    /// `len(a)`.
    public var count: Int { shape.first ?? 0 }
    /// Values per row (1 for a vector).
    public var rowWidth: Int { shape.count > 1 ? shape.dropFirst().reduce(1, *) : 1 }

    public subscript(i: Int, j: Int) -> Double { data[i * rowWidth + j] }

    /// `a[:, j]` of a 2-D array (or the vector itself).
    public func column(_ j: Int) -> [Double] {
        let w = rowWidth
        if shape.count == 1 { return data }
        return (0..<count).map { data[$0 * w + j] }
    }

    /// `a[i]` as a flat row.
    public func row(_ i: Int) -> ArraySlice<Double> {
        let w = rowWidth
        return data[(i * w)..<((i + 1) * w)]
    }

    /// `a[mask]` along the first axis.
    public func rows(where mask: [Bool]) -> NDArray {
        let w = rowWidth
        var out: [Double] = []
        out.reserveCapacity(data.count)
        var n = 0
        for i in 0..<count where mask[i] {
            out.append(contentsOf: data[(i * w)..<((i + 1) * w)])
            n += 1
        }
        return NDArray(shape: [n] + shape.dropFirst(), data: out)
    }
}

public nonisolated enum NP {

    // MARK: Constructors

    /// `np.arange(start, stop, step)` (float): length `ceil((stop - start) / step)`, values `start + i * step`.
    public static func arange(_ start: Double, _ stop: Double, _ step: Double) -> [Double] {
        let n = Int(((stop - start) / step).rounded(.up))
        guard n > 0 else { return [] }
        // numpy's DOUBLE_fill: a[0] = start, a[1] = start + step, then start + i * delta with delta = a[1] - a[0]
        // (fused multiply-add on arm64)
        let delta = (start + step) - start
        return (0..<n).map { $0 == 0 ? start : ($0 == 1 ? start + step : start.addingProduct(Double($0), delta)) }
    }

    /// `np.hanning(n)`.
    public static func hanning(_ n: Int) -> [Double] {
        if n < 1 { return [] }
        if n == 1 { return [1] }
        return (0..<n).map { 0.5 - 0.5 * cos(2.0 * Double.pi * Double($0) / Double(n - 1)) }
    }

    // MARK: Searching

    /// `np.searchsorted(a, v, side="left")`: the first index with `a[i] >= v`.
    public static func searchLeft(_ a: [Double], _ v: Double) -> Int { npSearchSortedLeft(a, v) }

    /// `np.searchsorted(a, v, side="right")`: the first index with `a[i] > v`.
    public static func searchRight(_ a: [Double], _ v: Double) -> Int {
        var lo = 0, hi = a.count
        while lo < hi {
            let mid = (lo + hi) / 2
            if a[mid] <= v { lo = mid + 1 } else { hi = mid }
        }
        return lo
    }

    /// `int(np.argmax(a))`: the first maximum (NaN wins, as numpy).
    public static func argmax(_ a: [Double]) -> Int {
        var best = 0
        for i in a.indices {
            if a[i].isNaN { return i }
            if a[i] > a[best] { best = i }
        }
        return best
    }

    // MARK: Statistics

    /// `np.median` (NaN when any value is NaN, as numpy; NaN for an empty array).
    public static func median(_ a: [Double]) -> Double {
        if a.isEmpty || a.contains(where: \.isNaN) { return .nan }
        return OrderStatistics.medianNoNaN(a)
    }

    /// `np.percentile(a, q)` (linear interpolation, the numpy default).
    public static func percentile(_ a: [Double], _ q: Double) -> Double {
        if a.isEmpty || a.contains(where: \.isNaN) { return .nan }
        let s = a.sorted()
        let pos = q / 100.0 * Double(s.count - 1)
        let lo = Int(pos.rounded(.down)), hi = min(lo + 1, s.count - 1)
        let g = pos - Double(lo)
        // numpy's _lerp: a + (b - a) * g, evaluated from the far end when g >= 0.5
        let d = s[hi] - s[lo]
        return g >= 0.5 ? s[hi] - d * (1 - g) : s[lo] + d * g
    }

    /// `np.mean` (pairwise summation like numpy, so long series agree to the last bits).
    public static func mean(_ a: [Double]) -> Double {
        a.isEmpty ? .nan : pairwiseSum(a[...]) / Double(a.count)
    }

    /// numpy's pairwise summation (blocks of 128, 8 accumulators): `np.sum` of a contiguous float64 array.
    public static func pairwiseSum(_ a: ArraySlice<Double>) -> Double {
        let n = a.count, b = a.startIndex
        if n < 8 {
            var r = -0.0
            for i in 0..<n { r += a[b + i] }
            return n == 0 ? 0 : r
        }
        if n <= 128 {
            var r = [Double](repeating: 0, count: 8)
            for j in 0..<8 { r[j] = a[b + j] }
            var i = 8
            while i < n - (n % 8) {
                for j in 0..<8 { r[j] += a[b + i + j] }
                i += 8
            }
            var res = ((r[0] + r[1]) + (r[2] + r[3])) + ((r[4] + r[5]) + (r[6] + r[7]))
            while i < n { res += a[b + i]; i += 1 }
            return res
        }
        var n2 = n / 2
        n2 -= n2 % 8
        return pairwiseSum(a[b..<(b + n2)]) + pairwiseSum(a[(b + n2)..<(b + n)])
    }

    /// `np.cumsum`.
    public static func cumsum(_ a: [Double]) -> [Double] {
        var out = a, acc = 0.0
        for i in a.indices { acc += a[i]; out[i] = acc }
        return out
    }

    /// `np.diff`.
    public static func diff(_ a: [Double]) -> [Double] {
        a.count < 2 ? [] : (1..<a.count).map { a[$0] - a[$0 - 1] }
    }

    /// `np.unwrap` of radians (period 2 pi), numpy's formula.
    public static func unwrap(_ p: [Double]) -> [Double] {
        guard p.count > 1 else { return p }
        var out = p
        var correction = 0.0
        for i in 1..<p.count {
            let dd = p[i] - p[i - 1]
            // ddmod = mod(dd + pi, 2 pi) - pi, with ddmod = pi where ddmod == -pi and dd > 0
            var ddmod = pyMod(dd + .pi, 2 * .pi) - .pi
            if ddmod == -.pi, dd > 0 { ddmod = .pi }
            var ph = ddmod - dd
            if abs(dd) < .pi { ph = 0 }
            correction += ph
            out[i] = p[i] + correction
        }
        return out
    }

    /// `np.polyfit(x, y, 1)` -> (slope, intercept): least squares through numpy's scaled lstsq (same normal
    /// solution; agrees to ~1e-15).
    public static func polyfit1(_ x: [Double], _ y: [Double]) -> (a: Double, b: Double) {
        let n = Double(x.count)
        let mx = x.reduce(0, +) / n, my = y.reduce(0, +) / n
        var sxx = 0.0, sxy = 0.0
        for i in x.indices {
            let dx = x[i] - mx
            sxx += dx * dx
            sxy += dx * (y[i] - my)
        }
        let a = sxy / sxx
        return (a, my - a * mx)
    }

    /// `np.interp` over many x.
    public static func interp(_ x: [Double], _ xp: [Double], _ fp: [Double]) -> [Double] {
        x.map { npInterp($0, xp, fp) }
    }
}

/// Python `a % b` for floats (the sign of b).
@inline(__always) public nonisolated func pyMod(_ a: Double, _ b: Double) -> Double {
    let r = fmod(a, b)
    return (r != 0 && (r < 0) != (b < 0)) ? r + b : r
}

/// Python `round(x, nd)`: the double nearest to the correctly rounded decimal (half to even on the exact binary value).
public nonisolated func pyRound(_ x: Double, _ nd: Int) -> Double {
    guard x.isFinite else { return x }
    // v26.4.3 exact fast path. 10^nd is exact for nd <= 22, so y = fl(x * 10^nd) is within |y| * 2^-53 of the true
    // product R. With |y| <= 2^40 that is under 2^-13; when y is farther than 2^-10 from a .5 tie, R rounds to the same
    // integer N as y does. The slow path prints "%.ndf" (correctly rounded, N / 10^nd exactly) and parses it, i.e. the
    // double nearest to N / 10^nd; the IEEE division N / 10^nd of two exact operands is that same double. The sign of
    // a zero result is kept (rounded() of -0.3 is -0.0, as "%.4f" prints "-0.0000").
    if nd >= 0 && nd <= 22 {
        let scale = pyRoundPow10[nd]
        let y = x * scale
        let a = abs(y)
        if a <= 1_099_511_627_776.0 {  // 2^40
            let frac = a - a.rounded(.down)
            if abs(frac - 0.5) > 0.0009765625 {  // 2^-10
                return y.rounded(.toNearestOrEven) / scale
            }
        }
    }
    return pyRoundSlow(x, nd)
}

/// Python's `round(x, nd)` on a numpy float64 (`np.float64.__round__` = `np.around`): `rint(x * 10^nd) / 10^nd`, half to
/// even on the scaled product, not the correctly rounded decimal of `pyRound`. They differ at a decimal tie the product
/// lands on (HKA26.5: `round(298 / 320, 4)` is 0.9312 on a numpy value, 0.9313 on a Python float).
// py: numpy/_core/src/multiarray/calculation.c:PyArray_Round
public nonisolated func npRound(_ x: Double, _ nd: Int) -> Double {
    guard x.isFinite, nd >= 0, nd <= 22 else { return pyRound(x, nd) }
    let f = pyRoundPow10[nd]
    return (x * f).rounded(.toNearestOrEven) / f
}

/// The reference `pyRound` (v26.4.3 keeps it as the fallback and the test oracle).
public nonisolated func pyRoundSlow(_ x: Double, _ nd: Int) -> Double {
    guard x.isFinite else { return x }
    return Double(String(format: "%.\(nd)f", x)) ?? x
}

private nonisolated let pyRoundPow10: [Double] = [
    1e0, 1e1, 1e2, 1e3, 1e4, 1e5, 1e6, 1e7, 1e8, 1e9, 1e10, 1e11, 1e12, 1e13, 1e14, 1e15, 1e16, 1e17, 1e18, 1e19,
    1e20, 1e21, 1e22,
]

/// `round_opt` (`_r` in the stages): `None` stays `None`.
// py: engine/core/geom.py:round_opt
public nonisolated func roundOpt(_ x: Double?, _ nd: Int) -> Double? { x.map { pyRound($0, nd) } }

/// `math.degrees` / `np.degrees`: x * (180 / pi) with the constant folded (CPython and numpy).
@inline(__always) public nonisolated func degrees(_ x: Double) -> Double { x * (180.0 / Double.pi) }
/// `math.radians` / `np.radians`: x * (pi / 180).
@inline(__always) public nonisolated func radians(_ x: Double) -> Double { x * (Double.pi / 180.0) }
