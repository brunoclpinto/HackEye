//
//  Rows.swift
//  HackEye
//
//  HKA26.4 26.4.4: a flat columnar ring buffer of Double rows with absolute indices. The row an array of the batch
//  pipeline holds at index i is row i here, whatever has been trimmed since (`base` = the first row still stored), so the
//  incremental series (`EgoIncremental`) and the live sensor buffers (`LiveSensors`) address samples the way numpy does.
//

import Foundation

public nonisolated struct Rows: Sendable {
    public let w: Int
    /// Absolute index of the first stored row.
    public private(set) var base = 0
    public private(set) var d: [Double] = []

    public init(w: Int, reserve: Int = 0) {
        self.w = w
        d.reserveCapacity(reserve * w)
    }

    /// Absolute index one past the last row.
    @inline(__always) public var end: Int { base + d.count / w }
    @inline(__always) public var count: Int { d.count / w }
    @inline(__always) public var isEmpty: Bool { d.isEmpty }

    @inline(__always) public subscript(_ r: Int, _ c: Int) -> Double {
        get { d[(r - base) * w + c] }
        set { d[(r - base) * w + c] = newValue }
    }

    /// Appends a zero row, returns its absolute index.
    @discardableResult
    public mutating func appendRow() -> Int {
        let r = end
        d.append(contentsOf: repeatElement(0.0, count: w))
        return r
    }

    /// Appends a row of `w` values.
    public mutating func append(_ v: [Double]) {
        precondition(v.count == w)
        d.append(contentsOf: v)
    }

    /// Inserts a row before absolute index `r` (rows at and after it move up by one).
    public mutating func insert(_ v: [Double], at r: Int) {
        precondition(v.count == w)
        d.insert(contentsOf: v, at: (r - base) * w)
    }

    /// Drops the rows before absolute index `r` once at least `chunk` of them can go (amortised).
    public mutating func trim(before r: Int, chunk: Int = 256) {
        let k = min(r, end) - base
        guard k >= chunk else { return }
        d.removeFirst(k * w)
        base += k
    }

    /// Forgets every row.
    public mutating func removeAll() {
        base += count
        d.removeAll(keepingCapacity: true)
    }

    /// The first absolute index in [base, end] whose column `c` is greater than `v` (numpy `searchsorted(side="right")`
    /// over an ascending column). Rows before `base` are taken to be <= v.
    public func upperBound(col c: Int, _ v: Double) -> Int {
        var lo = base, hi = end
        while lo < hi {
            let mid = (lo + hi) >> 1
            if self[mid, c] <= v { lo = mid + 1 } else { hi = mid }
        }
        return lo
    }

    /// The first absolute index in [base, end] whose column `c` is not less than `v` (`searchsorted(side="left")`).
    public func lowerBound(col c: Int, _ v: Double) -> Int {
        var lo = base, hi = end
        while lo < hi {
            let mid = (lo + hi) >> 1
            if self[mid, c] < v { lo = mid + 1 } else { hi = mid }
        }
        return lo
    }

    /// Column `c` of rows [a, b) as an array.
    public func column(_ c: Int, _ a: Int, _ b: Int) -> [Double] {
        var out = [Double]()
        out.reserveCapacity(max(0, b - a))
        var i = a
        while i < b { out.append(self[i, c]); i += 1 }
        return out
    }
}
