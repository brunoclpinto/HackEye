//
//  OrderStatistics.swift
//  HackEye
//
//  Selection (quickselect) for the medians, replacing a full sort. Only used where the result is provably the
//  same bits as `sorted()[k]`: no NaN in the input (the callers check), and a selected value that is a zero falls
//  back to the sort (the order of -0.0 and 0.0, which compare equal, is the sort's).
//

nonisolated enum OrderStatistics {
    /// `np.median` of a NaN-free, non-empty array: the middle value, or `(lo + hi) / 2` of the two middle values,
    /// the same expression as with the sort. Falls back to the sort when a selected value is a zero.
    @_specialize(where T == Float)
    @_specialize(where T == Double)
    static func medianNoNaN<T: FloatingPoint>(_ a: [T]) -> T {
        let n = a.count
        let m = n / 2
        var scratch = a
        let r: T? = scratch.withUnsafeMutableBufferPointer { p -> T? in
            select(p, m)
            let hi = p[m]
            if hi == 0 { return nil }
            if n % 2 == 1 { return hi }
            var lo = p[0]
            for i in 1..<m where p[i] > lo { lo = p[i] }
            if lo == 0 { return nil }
            return (lo + hi) / 2
        }
        if let r { return r }
        let s = a.sorted()
        return n % 2 == 1 ? s[m] : (s[m - 1] + s[m]) / 2
    }

    /// Rearranges so `p[k]` is the k-th smallest, everything before it `<=` and everything after `>=`.
    @inline(__always)
    static func select<T: FloatingPoint>(_ p: UnsafeMutableBufferPointer<T>, _ k: Int) {
        var lo = 0, hi = p.count - 1
        while hi > lo {
            if hi - lo < 16 {
                var i = lo + 1
                while i <= hi {
                    let v = p[i]
                    var j = i - 1
                    while j >= lo && p[j] > v { p[j + 1] = p[j]; j -= 1 }
                    p[j + 1] = v
                    i += 1
                }
                return
            }
            let mid = lo + (hi - lo) / 2
            let a = p[lo], b = p[mid], c = p[hi]
            let pivot = a < b ? (b < c ? b : (a < c ? c : a)) : (a < c ? a : (b < c ? c : b))
            var i = lo, j = hi
            while i <= j {
                while p[i] < pivot { i += 1 }
                while p[j] > pivot { j -= 1 }
                if i <= j { p.swapAt(i, j); i += 1; j -= 1 }
            }
            if k <= j { hi = j } else if k >= i { lo = i } else { return }
        }
    }
}
