//
//  NDImage.swift
//  HackEye
//
//  The scipy.ndimage / scipy.signal pieces the object stages use, with scipy's exact semantics: `label` (4-connected,
//  components numbered in raster order of their first pixel), `find_objects`, `binary_dilation` with the cross,
//  `find_peaks` (plateau midpoints, the height-priority distance filter, prominences), and a stable `argsort`.
//

import Foundation

public nonisolated enum NDImage {

    /// `scipy.ndimage.label(mask, structure=FOUR_CONNECTIVITY)`: int32 labels (0 = background) and the count.
    // py: scipy/ndimage/_measurements.py:label
    public static func label(_ m: [Bool], width w: Int, height h: Int) -> (labels: [Int32], count: Int) {
        var labels = [Int32](repeating: 0, count: w * h)
        var next: Int32 = 0
        var stack: [Int] = []
        for start in 0..<(w * h) where m[start] && labels[start] == 0 {
            next += 1
            labels[start] = next
            stack.append(start)
            while let p = stack.popLast() {
                let r = p / w, c = p % w
                if c > 0, m[p - 1], labels[p - 1] == 0 { labels[p - 1] = next; stack.append(p - 1) }
                if c < w - 1, m[p + 1], labels[p + 1] == 0 { labels[p + 1] = next; stack.append(p + 1) }
                if r > 0, m[p - w], labels[p - w] == 0 { labels[p - w] = next; stack.append(p - w) }
                if r < h - 1, m[p + w], labels[p + w] == 0 { labels[p + w] = next; stack.append(p + w) }
            }
        }
        return (labels, Int(next))
    }

    /// `scipy.ndimage.find_objects(labels)`: the bounding (rows, cols) of label 1 ... count.
    // py: scipy/ndimage/_measurements.py:find_objects
    public static func findObjects(_ labels: [Int32], width w: Int, height h: Int, count: Int)
        -> [(rows: Range<Int>, cols: Range<Int>)] {
        var r0 = [Int](repeating: Int.max, count: count + 1), r1 = [Int](repeating: -1, count: count + 1)
        var c0 = r0, c1 = r1
        for r in 0..<h {
            for c in 0..<w {
                let l = Int(labels[r * w + c])
                if l == 0 { continue }
                r0[l] = min(r0[l], r); r1[l] = max(r1[l], r)
                c0[l] = min(c0[l], c); c1[l] = max(c1[l], c)
            }
        }
        return (1...max(1, count)).prefix(count).map { (r0[$0]..<(r1[$0] + 1), c0[$0]..<(c1[$0] + 1)) }
    }

    /// `binary_dilation(mask, structure=generate_binary_structure(2, 1), iterations=n)` (border 0): the pixels within
    /// city-block distance n of a set pixel.
    // py: scipy/ndimage/_morphology.py:binary_dilation
    public static func dilate4(_ m: [Bool], width w: Int, height h: Int, iterations n: Int) -> [Bool] {
        var cur = m
        for _ in 0..<max(1, n) {
            var nxt = cur
            for r in 0..<h {
                for c in 0..<w where !cur[r * w + c] {
                    let p = r * w + c
                    if (c > 0 && cur[p - 1]) || (c < w - 1 && cur[p + 1]) || (r > 0 && cur[p - w]) || (r < h - 1 && cur[p + w]) {
                        nxt[p] = true
                    }
                }
            }
            if nxt == cur { break }
            cur = nxt
        }
        return cur
    }

    /// `np.argsort(a)` with ties in index order (numpy's sort of a short array is an insertion sort: stable).
    public static func argsortStable(_ a: [Double]) -> [Int] {
        a.indices.sorted { a[$0] != a[$1] ? a[$0] < a[$1] : $0 < $1 }
    }

    /// `scipy.signal.find_peaks(x, prominence=prom, distance=distance)`: the peak indices.
    // py: scipy/signal/_peak_finding.py:find_peaks
    public static func findPeaks(_ x: [Double], prominence pmin: Double, distance: Int) -> [Int] {
        // _local_maxima_1d: strict rise, then a plateau, then a strict fall; the plateau's midpoint
        var peaks: [Int] = []
        var i = 1
        let iMax = x.count - 1
        while i < iMax {
            if x[i - 1] < x[i] {
                var ahead = i + 1
                while ahead < iMax && x[ahead] == x[i] { ahead += 1 }
                if x[ahead] < x[i] {
                    peaks.append((i + ahead - 1) / 2)
                    i = ahead
                }
            }
            i += 1
        }
        // _select_by_peak_distance: higher peaks first remove their neighbours closer than `distance`
        if distance > 1, peaks.count > 1 {
            var keep = [Bool](repeating: true, count: peaks.count)
            let order = argsortStable(peaks.map { x[$0] })
            for k in stride(from: peaks.count - 1, through: 0, by: -1) {
                let j = order[k]
                if !keep[j] { continue }
                var m = j - 1
                while m >= 0 && peaks[j] - peaks[m] < distance { keep[m] = false; m -= 1 }
                m = j + 1
                while m < peaks.count && peaks[m] - peaks[j] < distance { keep[m] = false; m += 1 }
            }
            peaks = peaks.indices.filter { keep[$0] }.map { peaks[$0] }
        }
        // _peak_prominences (wlen none): the higher of the two bases' minima
        return peaks.filter { p in
            var leftMin = x[p], k = p
            while k >= 0 && x[k] <= x[p] { leftMin = min(leftMin, x[k]); k -= 1 }
            var rightMin = x[p]
            k = p
            while k <= iMax && x[k] <= x[p] { rightMin = min(rightMin, x[k]); k += 1 }
            return x[p] - max(leftMin, rightMin) >= pmin
        }
    }
}

/// A dict that keeps insertion order (Python `dict`): the tracks, the matches.
public nonisolated struct OrderedMap<Key: Hashable, Value> {
    public private(set) var keys: [Key] = []
    private var store: [Key: Value] = [:]

    public init() {}

    public var count: Int { keys.count }
    public var isEmpty: Bool { keys.isEmpty }
    public var values: [Value] { keys.map { store[$0]! } }
    public var items: [(key: Key, value: Value)] { keys.map { ($0, store[$0]!) } }

    public subscript(_ k: Key) -> Value? {
        get { store[k] }
        set {
            if let v = newValue {
                if store.updateValue(v, forKey: k) == nil { keys.append(k) }
            } else if store.removeValue(forKey: k) != nil {
                keys.removeAll { $0 == k }
            }
        }
    }

    public func contains(_ k: Key) -> Bool { store[k] != nil }

    /// `{k: v for k, v in d.items() if keep(v)}`.
    public mutating func filter(_ keep: (Key, Value) -> Bool) {
        keys = keys.filter { k in
            if keep(k, store[k]!) { return true }
            store.removeValue(forKey: k)
            return false
        }
    }
}

extension Array {
    /// Python's `sorted(key=...)` / `list.sort(key=...)`: stable.
    nonisolated func stableSorted(by less: (Element, Element) -> Bool) -> [Element] {
        enumerated().sorted { a, b in
            if less(a.element, b.element) { return true }
            if less(b.element, a.element) { return false }
            return a.offset < b.offset
        }.map(\.element)
    }
}

public nonisolated enum NP16 {
    /// numpy's pairwise sum of a float32 array (`np.add.reduce` in float32).
    public static func pairwiseSum(_ a: ArraySlice<Float>) -> Float {
        let n = a.count, b = a.startIndex
        if n < 8 {
            var r: Float = -0.0
            for i in 0..<n { r += a[b + i] }
            return n == 0 ? 0 : r
        }
        if n <= 128 {
            var r = [Float](repeating: 0, count: 8)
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

    /// `np.median` of a float32 array: the middle value, or the float32 mean of the middle two.
    public static func median(_ a: [Float]) -> Float {
        if a.isEmpty || a.contains(where: \.isNaN) { return .nan }
        let s = a.sorted()
        let m = s.count / 2
        return s.count % 2 == 1 ? s[m] : (s[m - 1] + s[m]) / 2
    }

    /// `x.astype(np.float16)` widened back to Float (round to nearest even).
    @inline(__always) public static func half(_ x: Float) -> Float { Float(Float16(x)) }
}
