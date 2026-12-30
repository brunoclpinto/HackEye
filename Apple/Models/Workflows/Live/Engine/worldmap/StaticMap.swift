//
//  StaticMap.swift
//  HackEye
//
//  The collision pass's online static map (HKA26.2 S5): the fused world map as the static rules read it (footprints,
//  regions, ghosts, the corridor readout, inside-solid snaps), the face / edge test of the wall-like items, the
//  blocked-ahead rule and the per-item position source. A port of `engine/worldmap/staticmap.py`, `faceedge.py`,
//  `blocked.py` and `source.py`.
//

import Foundation

// MARK: JSON helpers (the readouts go into hazards.json as the Lab writes them)

@inline(__always) nonisolated func jnum(_ x: Double) -> JSONValue { .number(pyRepr(x)) }
@inline(__always) nonisolated func jint(_ x: Int) -> JSONValue { .number(String(x)) }
@inline(__always) nonisolated func jopt(_ x: Double?) -> JSONValue { x.map(jnum) ?? .null }
nonisolated func jobj(_ pairs: [(String, JSONValue)]) -> JSONValue {
    var o = JSONObject()
    for (k, v) in pairs { o[k] = v }
    return .object(o)
}

/// Moves an item to (forward, right) metres: bearing, clock and pan follow; the image measurement is kept in
/// `imageDl` (first call).
// py: engine/worldmap/staticmap.py:set_position
nonisolated func setPosition(_ it: Item, _ fwd: Double, _ right: Double) {
    let bearing = degrees(atan2(right, fwd))
    if it.imageDl == nil {
        it.imageDl = [jnum(it.distanceM), jnum(it.lateralM), jnum(it.bearing), jint(it.clock), jint(it.clockQ),
                      .string(it.clockText), jnum(it.pan)]
    }
    it.distanceM = fwd
    it.lateralM = right
    it.bearing = bearing
    it.clock = Clock.clockFromBearing(bearing)
    it.clockQ = Clock.clockQuarter(bearing)
    it.clockText = Clock.clockText(it.clockQ)
    it.pan = Clock.panFromBearing(bearing)
}

/// `insideSolid.mode` "suppress": an item inside / behind a wall face gets no role, speech, beeps or proximity.
// py: engine/worldmap/staticmap.py:mute_solid
nonisolated func muteSolid(_ it: Item, _ smap: StaticMap?) {
    guard let smap, smap.solidMode == "suppress", it.insideSolid else { return }
    it.role = "none"; it.urgency = "none"; it.collision = false; it.summaryOk = false; it.proximity = false
    it.speak = false
}

/// A boolean dilation by a structuring element (offsets), outside = False.
nonisolated func dilateWith(_ m: [Bool], _ h: Int, _ w: Int, _ offsets: [(Int, Int)]) -> [Bool] {
    var out = [Bool](repeating: false, count: h * w)
    for i in 0..<h {
        for j in 0..<w where m[i * w + j] {
            for (di, dj) in offsets {
                let a = i + di, b = j + dj
                if a >= 0, a < h, b >= 0, b < w { out[a * w + b] = true }
            }
        }
    }
    return out
}

// MARK: - face / edge test

// py: engine/worldmap/faceedge.py
public nonisolated enum FaceEdge {
    static let edge: Int8 = 0, face: Int8 = 1, none: Int8 = 2

    /// The `roles.faceEdge` block over the defaults.
    // py: engine/worldmap/faceedge.py:settings
    static func settings(_ cfg: JSONValue) -> JSONValue {
        let d = """
        {"enabled": false, "maxAheadM": 12.0, "lineAheadM": 8.0, "lineMaxSideM": 4.0, "lineMinCells": 15,
         "lineMinSpanM": 2.0, "lineTrials": 80, "maxLineAngleDeg": 25.0, "edgeBandM": 0.25, "edgeBlurPerM": 0.02,
         "faceProtrusionM": 0.3, "crossRadiusM": 0.5, "crossAngleDeg": 45.0, "crossElongation": 2.0, "crossMinCells": 6,
         "minFaceCells": 3, "crossSideEdge": true, "seed": 7}
        """
        return ((try? JSONValue.parse(Data(d.utf8))) ?? .null).merged(cfg)
    }

    struct Line { var a: Double, b: Double, angleDeg: Double, n: Int, spanM: Double, rms: Double }

    /// The dominant near-parallel line `right = a + b fwd`: RANSAC on 2-point hypotheses, then a least-squares refit.
    // py: engine/worldmap/faceedge.py:fit_line
    static func fitLine(_ fwd: [Double], _ right: [Double], _ cfg: JSONValue, _ rng: inout PCG64Generator) -> Line? {
        let n = fwd.count
        let minCells = cfg["lineMinCells"].int ?? 15
        if n < minCells { return nil }
        let bmax = tan(radians(cfg["maxLineAngleDeg"].double ?? 25))
        let band = cfg["edgeBandM"].double ?? 0.25, blur = cfg["edgeBlurPerM"].double ?? 0.02
        let tol = fwd.map { band + blur * $0 }
        let m = min(n, 600)
        let sel = n <= m ? Array(0..<n) : rng.choiceNoReplace(n, m)
        let f = sel.map { fwd[$0] }, r = sel.map { right[$0] }, tl = sel.map { tol[$0] }
        let trials = cfg["lineTrials"].int ?? 80
        var i1 = rng.integers(0, sel.count, count: trials)
        var i2 = rng.integers(0, sel.count, count: trials)
        var df = (0..<trials).map { f[i2[$0]] - f[i1[$0]] }
        let ok = df.map { abs($0) > 0.5 }
        if !ok.contains(true) { return nil }
        i1 = i1.indices.filter { ok[$0] }.map { i1[$0] }
        i2 = i2.indices.filter { ok[$0] }.map { i2[$0] }
        df = df.filter { abs($0) > 0.5 }
        var b = i1.indices.map { (r[i2[$0]] - r[i1[$0]]) / df[$0] }
        let good = b.map { abs($0) <= bmax }
        if !good.contains(true) { return nil }
        i1 = i1.indices.filter { good[$0] }.map { i1[$0] }
        b = b.filter { abs($0) <= bmax }
        let a = i1.indices.map { r[i1[$0]] - b[$0] * f[i1[$0]] }
        var bestK = 0, bestC = -1
        for h in a.indices {
            var c = 0
            for q in f.indices where abs(r[q] - (a[h] + b[h] * f[q])) <= tl[q] { c += 1 }
            if c > bestC { bestC = c; bestK = h }
        }
        var a0 = a[bestK], b0 = b[bestK]
        var inl = (0..<n).map { abs(right[$0] - (a0 + b0 * fwd[$0])) <= tol[$0] }
        for _ in 0..<2 {
            let fi = (0..<n).filter { inl[$0] }
            if fi.count < 2 { break }
            let fv = fi.map { fwd[$0] }, rv = fi.map { right[$0] }
            if (fv.max() ?? 0) - (fv.min() ?? 0) < 1e-6 { break }
            let fit = NP.polyfit1(fv, rv)
            b0 = max(-bmax, min(bmax, fit.a))
            a0 = NP.mean(fi.map { right[$0] - b0 * fwd[$0] })
            inl = (0..<n).map { abs(right[$0] - (a0 + b0 * fwd[$0])) <= tol[$0] }
        }
        let fi = (0..<n).filter { inl[$0] }
        let ni = fi.count
        let span = ni > 0 ? (fi.map { fwd[$0] }.max() ?? 0) - (fi.map { fwd[$0] }.min() ?? 0) : 0.0
        if ni < minCells || span < (cfg["lineMinSpanM"].double ?? 2.0) { return nil }
        let rms = sqrt(NP.mean(fi.map { let e = right[$0] - (a0 + b0 * fwd[$0]); return e * e }))
        return Line(a: a0, b: b0, angleDeg: degrees(atan(b0)), n: ni, spanM: span, rms: rms)
    }

    /// The wall line per side of the walking axis of the family cells (row-major order, seeded per call).
    // py: engine/worldmap/faceedge.py:fit_wall_lines
    static func fitWallLines(_ fam: [Bool], _ fwd: [Double], _ right: [Double], _ cfg: JSONValue) -> (left: Line?, right: Line?) {
        var rng = PCG64Generator(seed: UInt32(cfg["seed"].int ?? 7))
        let ahead = cfg["lineAheadM"].double ?? 8.0, side = cfg["lineMaxSideM"].double ?? 4.0
        var lf: [Double] = [], lr: [Double] = [], rf: [Double] = [], rr: [Double] = []
        for p in fam.indices where fam[p] && fwd[p] > 0 && fwd[p] <= ahead && abs(right[p]) <= side {
            if right[p] < 0 { lf.append(fwd[p]); lr.append(right[p]) } else { rf.append(fwd[p]); rr.append(right[p]) }
        }
        let l = fitLine(lf, lr, cfg, &rng)
        let r = fitLine(rf, rr, cfg, &rng)
        return (l, r)
    }

    /// `scipy.ndimage.uniform_filter(x, size, mode="constant")` on a (h, w) float64 map: the running sum of
    /// `uniform_filter1d` along axis 0, then axis 1.
    static func uniformFilter(_ x: [Double], _ h: Int, _ w: Int, _ size: Int) -> [Double] {
        let s1 = size / 2
        func line(_ get: (Int) -> Double, _ n: Int) -> [Double] {
            func at(_ k: Int) -> Double { let i = k - s1; return i >= 0 && i < n ? get(i) : 0.0 }
            var out = [Double](repeating: 0, count: n)
            var tmp = 0.0
            for k in 0..<size { tmp += at(k) }
            out[0] = tmp / Double(size)
            if n > 1 {
                for k in 1..<n {
                    tmp += at(k + size - 1) - at(k - 1)
                    out[k] = tmp / Double(size)
                }
            }
            return out
        }
        var a = x
        for j in 0..<w {
            let col = line({ x[$0 * w + j] }, h)
            for i in 0..<h { a[i * w + j] = col[i] }
        }
        var b = a
        for i in 0..<h {
            let row = line({ a[i * w + $0] }, w)
            for j in 0..<w { b[i * w + j] = row[j] }
        }
        return b
    }

    /// Per cell: the angle (deg, 0..90) of the principal axis of the family cells within `crossRadiusM` from the
    /// forward direction; -1 where too few / too round.
    ///
    /// v26.4.5: bounded to the rows / columns that can see a family cell. A cell whose `size x size` window holds no
    /// family cell has `n == 0` exactly and gives -1 (when `crossMinCells > 0`). Inside the box the running sums of
    /// `uniformFilter` are the reference's: an empty row / column adds only signed zeros (no change of `tmp`, which
    /// starts at +0.0), so starting a pass at the first output that can see a nonzero entry gives the reference's
    /// `tmp` bit for bit (same additions in the same order). Otherwise (`crossMinCells <= 0`) the full version runs.
    // py: engine/worldmap/faceedge.py:local_orientation
    static func localOrientation(_ fam: [Bool], _ h: Int, _ w: Int, _ cell: Double, _ cfg: JSONValue) -> [Double] {
        let minCells = cfg["crossMinCells"].double ?? 6
        guard minCells > 0 else { return localOrientationFull(fam, h, w, cell, cfg) }
        var rmin = h, rmax = -1, cmin = w, cmax = -1
        for i in 0..<h {
            for j in 0..<w where fam[i * w + j] {
                if i < rmin { rmin = i }
                if i > rmax { rmax = i }
                if j < cmin { cmin = j }
                if j > cmax { cmax = j }
            }
        }
        var out = [Double](repeating: -1.0, count: h * w)
        if rmax < 0 { return out }
        let rad = max(1, pyRoundInt((cfg["crossRadiusM"].double ?? 0.5) / cell))
        let size = 2 * rad + 1
        let rows = max(0, rmin - rad)...min(h - 1, rmax + rad)
        let outCols = max(0, cmin - rad)...min(w - 1, cmax + rad)
        let nzCols = cmin...cmax
        let m = fam.map { $0 ? 1.0 : 0.0 }
        var f = [Double](repeating: 0, count: h * w), r = f
        for i in 0..<h { for j in 0..<w { f[i * w + j] = -Double(i) * cell; r[i * w + j] = Double(j) * cell } }
        func u(_ x: [Double]) -> [Double] { uniformFilterBox(x, h, w, size, rows: rows, nonzeroCols: nzCols, outCols: outCols) }
        let mf0 = m.indices.map { m[$0] * f[$0] }, mr0 = m.indices.map { m[$0] * r[$0] }
        let n = u(m)
        let uf = u(mf0), ur = u(mr0)
        let uff = u(m.indices.map { mf0[$0] * f[$0] }), urr = u(m.indices.map { mr0[$0] * r[$0] })
        let ufr = u(m.indices.map { mf0[$0] * r[$0] })
        let elong = cfg["crossElongation"].double ?? 2.0
        let sz = Double(size)
        for i in rows {
            for j in outCols {
                let p = i * w + j
                // numpy: `filtered * size * size`, two products (the last bit decides `n >= crossMinCells`)
                let np = n[p] * sz * sz
                let safe = max(np, 1.0)
                let mf = uf[p] * sz * sz / safe, mr = ur[p] * sz * sz / safe
                let vff = max(uff[p] * sz * sz / safe - mf * mf, 0.0)
                let vrr = max(urr[p] * sz * sz / safe - mr * mr, 0.0)
                let vfr = ufr[p] * sz * sz / safe - mf * mr
                let tr = vff + vrr
                let hd = (vff - vrr) / 2.0
                let det = sqrt(max(hd * hd + vfr * vfr, 0.0))
                let l1 = tr / 2.0 + det, l2 = max(tr / 2.0 - det, 1e-9)
                let ang = abs(0.5 * degrees(atan2(2.0 * vfr, vff - vrr)))
                out[p] = np >= minCells && sqrt(l1 / l2) >= elong ? ang : -1.0
            }
        }
        return out
    }

    /// `uniformFilter` computed only for the output rows `rows` and columns `outCols`, from the nonzero columns
    /// `nonzeroCols` (the others are exactly zero). Both passes start at the first output of their range: see
    /// `localOrientation` for why that equals the full filter there.
    static func uniformFilterBox(_ x: [Double], _ h: Int, _ w: Int, _ size: Int, rows: ClosedRange<Int>,
                                 nonzeroCols: ClosedRange<Int>, outCols: ClosedRange<Int>) -> [Double] {
        let s1 = size / 2
        let sz = Double(size)
        var a = [Double](repeating: 0, count: h * w)
        let k0 = rows.lowerBound, k1 = rows.upperBound
        for j in nonzeroCols {
            @inline(__always) func at(_ k: Int) -> Double { let i = k - s1; return i >= 0 && i < h ? x[i * w + j] : 0.0 }
            var tmp = 0.0
            for k in k0..<(k0 + size) { tmp += at(k) }
            a[k0 * w + j] = tmp / sz
            if k1 > k0 {
                for k in (k0 + 1)...k1 {
                    tmp += at(k + size - 1) - at(k - 1)
                    a[k * w + j] = tmp / sz
                }
            }
        }
        var b = [Double](repeating: 0, count: h * w)
        let c0 = outCols.lowerBound, c1 = outCols.upperBound
        for i in rows {
            @inline(__always) func at(_ k: Int) -> Double { let j = k - s1; return j >= 0 && j < w ? a[i * w + j] : 0.0 }
            var tmp = 0.0
            for k in c0..<(c0 + size) { tmp += at(k) }
            b[i * w + c0] = tmp / sz
            if c1 > c0 {
                for k in (c0 + 1)...c1 {
                    tmp += at(k + size - 1) - at(k - 1)
                    b[i * w + k] = tmp / sz
                }
            }
        }
        return b
    }

    /// The reference version (every cell): used when `crossMinCells <= 0`.
    static func localOrientationFull(_ fam: [Bool], _ h: Int, _ w: Int, _ cell: Double, _ cfg: JSONValue) -> [Double] {
        let rad = max(1, pyRoundInt((cfg["crossRadiusM"].double ?? 0.5) / cell))
        let size = 2 * rad + 1
        let m = fam.map { $0 ? 1.0 : 0.0 }
        var f = [Double](repeating: 0, count: h * w), r = f
        for i in 0..<h { for j in 0..<w { f[i * w + j] = -Double(i) * cell; r[i * w + j] = Double(j) * cell } }
        // numpy: `filtered * size * size`, two products (not one by size**2: the last bit decides `n >= crossMinCells`)
        func u(_ x: [Double]) -> [Double] { uniformFilter(x, h, w, size).map { $0 * Double(size) * Double(size) } }
        let mf0 = m.indices.map { m[$0] * f[$0] }, mr0 = m.indices.map { m[$0] * r[$0] }
        let n = u(m)
        let uf = u(mf0), ur = u(mr0)
        let uff = u(m.indices.map { mf0[$0] * f[$0] }), urr = u(m.indices.map { mr0[$0] * r[$0] })
        let ufr = u(m.indices.map { mf0[$0] * r[$0] })
        let minCells = cfg["crossMinCells"].double ?? 6, elong = cfg["crossElongation"].double ?? 2.0
        return n.indices.map { p in
            let safe = max(n[p], 1.0)
            let mf = uf[p] / safe, mr = ur[p] / safe
            let vff = max(uff[p] / safe - mf * mf, 0.0)
            let vrr = max(urr[p] / safe - mr * mr, 0.0)
            let vfr = ufr[p] / safe - mf * mr
            let tr = vff + vrr
            let hd = (vff - vrr) / 2.0
            let det = sqrt(max(hd * hd + vfr * vfr, 0.0))
            let l1 = tr / 2.0 + det, l2 = max(tr / 2.0 - det, 1e-9)
            let ang = abs(0.5 * degrees(atan2(2.0 * vfr, vff - vrr)))
            return n[p] >= minCells && sqrt(l1 / l2) >= elong ? ang : -1.0
        }
    }

    struct Result {
        var rows: [Int], cols: [Int], fwd: [Double], right: [Double]
        var verdict: [Int8], protrusionM: [Double], lineDistM: [Double], angleDeg: [Double], reason: [String]
    }

    /// Face / edge / none for the candidate cells (a subset of the family cells in the corridor).
    // py: engine/worldmap/faceedge.py:classify
    static func classify(_ idx: [Int], _ fwd: [Double], _ right: [Double], _ size: Int, _ cfg: JSONValue,
                         _ lines: (left: Line?, right: Line?), _ orient: [Double]) -> Result {
        let f = idx.map { fwd[$0] }, r = idx.map { right[$0] }
        let n = idx.count
        var prot = [Double](repeating: .nan, count: n), ldist = prot
        var edge = [Bool](repeating: false, count: n), hasLine = edge
        let band = cfg["edgeBandM"].double ?? 0.25, blur = cfg["edgeBlurPerM"].double ?? 0.02
        for (side, sign) in [("left", -1.0), ("right", 1.0)] {
            guard let L = side == "left" ? lines.left : lines.right else { continue }
            for q in 0..<n {
                let mine = side == "left" ? r[q] < 0 : r[q] >= 0
                guard mine else { continue }
                let lr = L.a + L.b * f[q]
                let d = abs(r[q] - lr)
                ldist[q] = d
                prot[q] = sign * (lr - r[q])
                hasLine[q] = true
                if d <= band + blur * f[q] { edge[q] = true }
            }
        }
        var other = [Bool](repeating: false, count: n)
        if cfg["crossSideEdge"].bool ?? true {
            for side in ["left", "right"] {
                guard let L = side == "left" ? lines.left : lines.right else { continue }
                let otherLine = side == "right" ? lines.left : lines.right
                if otherLine != nil { continue }
                for q in 0..<n {
                    let mine = side == "right" ? r[q] < 0 : r[q] >= 0
                    guard mine else { continue }
                    let d = abs(r[q] - (L.a + L.b * f[q]))
                    other[q] = true
                    if d <= band + blur * f[q] { edge[q] = true }
                    ldist[q] = d
                }
            }
            for q in 0..<n where other[q] { hasLine[q] = true }
        }
        let ang = idx.map { orient[$0] }
        let crossDeg = cfg["crossAngleDeg"].double ?? 45, protM = cfg["faceProtrusionM"].double ?? 0.3
        var verdict = [Int8](repeating: none, count: n), reason = [String](repeating: "", count: n)
        for q in 0..<n {
            let cross = ang[q] >= crossDeg
            let protr = (prot[q].isNaN ? -1e9 : prot[q]) >= protM
            let isFace = !edge[q] && (protr || cross || !hasLine[q])
            if edge[q] { verdict[q] = FaceEdge.edge; reason[q] = "edge" }
            if isFace {
                verdict[q] = FaceEdge.face
                if !protr && !cross { reason[q] = "noline" }
                if cross { reason[q] = "cross" }
                if protr { reason[q] = "protrusion" }
            }
        }
        return Result(rows: idx.map { $0 / size }, cols: idx.map { $0 % size }, fwd: f, right: r, verdict: verdict,
                      protrusionM: prot, lineDistM: ldist, angleDeg: ang, reason: reason)
    }

    /// The candidate's numbers: verdict, counts and the nearest face cell.
    // py: engine/worldmap/faceedge.py:summarize
    static func summarize(_ res: Result, _ cfg: JSONValue) -> [(String, JSONValue)] {
        let v = res.verdict
        let nFace = v.filter { $0 == face }.count, nEdge = v.filter { $0 == edge }.count
        let minFace = cfg["minFaceCells"].int ?? 3
        let verdictS = nFace >= minFace ? "face" : (nEdge > 0 && nFace == 0 ? "edge" : "unsure")
        var out: [(String, JSONValue)] = [("verdict", .string(verdictS)), ("cells", jint(v.count)), ("face", jint(nFace)),
                                          ("edge", jint(nEdge)), ("none", jint(v.filter { $0 == none }.count))]
        func nanMax(_ a: [Double]) -> Double? { let b = a.filter { !$0.isNaN }; return b.max() }
        func nanMin(_ a: [Double]) -> Double? { let b = a.filter { !$0.isNaN }; return b.min() }
        if nFace > 0 {
            let k = v.indices.filter { v[$0] == face }
            var j = k[0], bestV = Double.infinity
            for q in k {
                let s = res.fwd[q] + 1e-3 * abs(res.right[q])
                if s < bestV { bestV = s; j = q }
            }
            out.append(("nearestFaceM", jnum(pyRound(res.fwd[j], 2))))
            out.append(("nearestFaceRightM", jnum(pyRound(res.right[j], 2))))
            out.append(("maxProtrusionM", jopt(nanMax(k.map { res.protrusionM[$0] }).map { pyRound($0, 2) })))
            let agMax = k.map { res.angleDeg[$0] }.max() ?? -1
            out.append(("maxCrossAngleDeg", agMax < 0 ? .null : jnum(pyRound(agMax, 1))))
            out.append(("reasons", .array(Set(k.map { res.reason[$0] }).sorted().map { .string($0) })))
        }
        out.append(("minLineDistM", jopt(nanMin(res.lineDistM).map { pyRound($0, 2) })))
        out.append(("maxProtrusionAllM", jopt(nanMax(res.protrusionM).map { pyRound($0, 2) })))
        return out
    }

    // py: engine/worldmap/faceedge.py:lines_json
    static func linesJson(_ lines: (left: Line?, right: Line?)) -> JSONValue {
        func one(_ L: Line?) -> JSONValue {
            guard let L else { return .null }
            return jobj([("a", jnum(pyRound(L.a, 3))), ("b", jnum(pyRound(L.b, 4))), ("angleDeg", jnum(pyRound(L.angleDeg, 1))),
                         ("n", jint(L.n)), ("spanM", jnum(pyRound(L.spanM, 1))), ("rms", jnum(pyRound(L.rms, 3)))])
        }
        return jobj([("left", one(lines.left)), ("right", one(lines.right))])
    }
}

// MARK: - the static map

/// The collision pass's online world map and what the static rules read from it.
// py: engine/worldmap/staticmap.py:StaticMap
public nonisolated final class StaticMap: @unchecked Sendable {
    /// v26.6.11: seconds from the first to the last frame with an obstacle width >= `minW` (0 with fewer than two).
    // py: engine/worldmap/blocked.py:_wide_span
    static func wideSpan(_ widths: [(Double, Double)], _ minW: Double) -> Double {
        let ts = widths.filter { $0.1 >= minW - 1e-9 }.map(\.0)
        guard ts.count >= 2, let first = ts.first, let last = ts.last else { return 0.0 }
        return last - first
    }

    public let wm: WorldMap
    public let ob: Observer
    let cell: Double
    let stepLen: Double
    let corrMargin: Double
    public let laneHalf: Double
    let coneFrom: Double?
    var corrFull: [Bool]
    public var walkYaw = 0.0
    var wfwdA: [Double]?, wrightA: [Double]?
    let minConf: Int, ghostConf: Int
    let rad: Int
    let disk: [(Int, Int)]
    let imageFallback: Bool
    public let judged: Set<String>
    public let solidMode: String
    let solidOn: Bool
    let solidDepth: Double
    let solidRays: Int
    var wallLut = [Bool](repeating: false, count: 256)
    var wallSolid: [Bool]?
    let ghostS: Double, ghostNearM: Double
    let labels: JSONValue
    var fam: [String: [Bool]] = [:]
    let names: [String]
    var obsLut = [Bool](repeating: false, count: 256)
    let obsRecentS: Double
    let obsOn: Bool
    var obsHist: [(Double, [Double], [Double])] = []
    let obsMinW: Double
    /// v26.6.11: seconds between the first and the last wide frame (was `minWidthFrames` 2); the Swift default follows the config.
    let obsMinWS: Double
    var obsWidths: [(Double, Double)] = []
    let obsReach: Double
    let feCfg: JSONValue?
    public var feLines: JSONValue?
    public var stationary = false
    var feRes: [Int: FaceEdge.Result] = [:]
    var feCache: [String: ([Bool], (left: FaceEdge.Line?, right: FaceEdge.Line?), [Double])] = [:]
    /// v26.4.5: the family's solid cells (`solid && lut[class]`), once per family and frame (reset in `indexCells`).
    var feFull: [String: [Bool]] = [:]
    public var ms = 0.0
    public var classes: [UInt8]?
    public var conf: [UInt8]?
    var solid: [Bool] = [], solidGhost: [Bool] = []
    public var pose: (Double, Double, Double) = (0, 0, 0)
    var bRr: [Int] = [], bCc: [Int] = [], bRow: [Int] = [], bCol: [Int] = []
    public var frameI = 0
    var blk: (solid: [Bool], walk: [Bool], wall: [Bool], obstacle: [Bool])?

    /// `settings` = (hfovDeg, cameraHeightM, useHorizon) of the run; `present` = the classes the run's grids hold.
    public init(present: [Int], classNames: [String], config: JSONValue, hfovDeg: Double, cameraHeightM: Double,
                useHorizon: Bool, kLens: Lens?, latOff: Double, projection: String, source: String, laneHalf: Double,
                stepLen: Double, objMode: String, wcfg: JSONValue, tilt: Bool, gh: Int, gw: Int) {
        let roles = config["roles"]
        var ws: [(String, JSONValue)] = [("hfovDeg", jnum(hfovDeg))]
        ws.append(("cameraHeightM", jnum(cameraHeightM)))
        ws += [("lateralOffsetM", jnum(latOff)), ("projection", .string(projection)), ("distanceSource", .string(source)),
               ("objectDistance", .string(objMode)), ("useHorizon", .bool(useHorizon))]
        if tilt { ws.append(("groundGeometry", .string("tilt"))) }
        wm = WorldMap(present: present, classNames: classNames, settings: jobj(ws),
                      kLens: projection != "fisheye" ? kLens : nil, collCfg: config, cfg: wcfg, gh: gh, gw: gw)
        ob = wm.observer
        cell = ob.cell
        self.stepLen = stepLen
        corrMargin = roles["mapCorridorMarginM"].double ?? 0.0
        self.laneHalf = laneHalf
        coneFrom = config["geometry"]["dangerConeFromM"].double
        corrFull = []
        minConf = Int(((roles["mapMinConf"].double ?? 0.7) * 255.0 - 1e-9).rounded(.up))
        ghostConf = Int(((roles["mapGhostMinConf"].double ?? 0.3) * 255.0 - 1e-9).rounded(.up))
        rad = max(0, pyRoundInt((roles["mapFootprintRadiusM"].double ?? 0.3) / ob.cell))
        var dk: [(Int, Int)] = []
        for yy in -rad...rad { for xx in -rad...rad where Double(yy * yy + xx * xx) <= Double(rad * rad) + 0.5 { dk.append((yy, xx)) } }
        disk = dk
        imageFallback = roles["mapImageFallback"].bool ?? true
        judged = Set(roles["mapJudgedClasses"].strings ?? [])
        let isd = roles.section("insideSolid")
        solidMode = isd["mode"].string ?? "off"
        solidOn = solidMode == "snap" || solidMode == "suppress"
        solidDepth = isd["solidDepthM"].double ?? 0.5
        solidRays = max(1, isd["minRayCells"].int ?? 2)
        for (cid, name) in classNames.enumerated() where cid < 256 && judged.contains(name) { wallLut[cid] = true }
        ghostS = roles["mapGhostSeconds"].double ?? 2.0
        ghostNearM = roles["mapGhostNearM"].double ?? 2.0
        labels = config["spokenLabels"]
        for (cid, name) in classNames.enumerated() where cid < 256 && wm.kind[cid] == WorldmapKinds.object {
            let lab = labels[name].string ?? name.replacingOccurrences(of: "-", with: " ")
            var l = fam[lab] ?? [Bool](repeating: false, count: 256)
            l[cid] = true
            fam[lab] = l
        }
        names = classNames
        let bk = config.section("blocked")
        let ocfg = bk.section("obstacle")
        let oc = Set(ocfg["classes"].strings ?? [])
        for (cid, name) in classNames.enumerated() where cid < 256 && oc.contains(name) { obsLut[cid] = true }
        obsRecentS = ocfg["recentS"].double ?? 0.7
        obsOn = (bk["enabled"].bool ?? false) && obsLut.contains(true)
        obsMinW = ocfg["minWidthM"].double ?? 0.0
        obsMinWS = ocfg["minWidthS"].double ?? 0.15
        obsReach = ocfg["aheadM"].double ?? 6.5
        let fe = roles.section("faceEdge")
        feCfg = fe["enabled"].truthy ? FaceEdge.settings(fe) : nil
        corrFull = corridorMask(ob.fwd, ob.right)
    }

    func corridorMask(_ f: [Double], _ r: [Double]) -> [Bool] {
        f.indices.map { f[$0] > 0.0 && abs(r[$0]) <= half(f[$0]) + corrMargin }
    }

    /// The danger lane's half width at forward distance `fwd`.
    // py: engine/worldmap/staticmap.py:StaticMap._half
    func half(_ fwd: Double) -> Double { GroundGeom.dangerHalfM(fwd, laneHalf, coneFrom) }

    public var wfwd: [Double] { wfwdA ?? ob.fwd }
    public var wright: [Double] { wrightA ?? ob.right }

    /// Fuses frame `t` (pose, observation, votes, snapshot) and indexes the object-base points of its image.
    // py: engine/worldmap/staticmap.py:StaticMap.update
    public func update(_ t: Double, _ i: Int, _ frame0: JSONValue, _ dmap: DepthMap?, _ grid: [UInt8]) {
        let t0 = Date()
        let frame = wm.resolveFrame(frame0)
        let r = wm.step(t, frame, grid, dmap)
        classes = r.classes
        conf = r.conf
        ms = Date().timeIntervalSince(t0) * 1000.0
        frameI = i
        stationary = frame["ego"]["stationary"].truthy
        feLines = nil
        feRes = [:]
        feCache = [:]
        indexCells()
        let bases = ob.lastBases   // v26.4.5: observe's own `objectBases` of this frame (same grid / frame / depth map)
        bRr = []; bCc = []; bRow = []; bCol = []
        for q in bases.rr.indices {
            let row = ob.orow - rintInt(bases.dist[q] / ob.cell)
            let col = ob.oc + rintInt(bases.lat[q] / ob.cell)
            if row >= 0, row < ob.size, col >= 0, col < ob.size {
                bRr.append(bases.rr[q]); bCc.append(bases.cc[q]); bRow.append(row); bCol.append(col)
            }
        }
        if obsOn {
            var fwd: [Double] = [], right: [Double] = []
            for q in bRr.indices where obsLut[min(Int(grid[bRr[q] * ob.gw + bCc[q]]), 255)] {
                fwd.append(Double(ob.orow - bRow[q]) * ob.cell)
                right.append(Double(bCol[q] - ob.oc) * ob.cell)
            }
            let (x, y, th) = pose
            let s_ = sin(radians(th)), c_ = cos(radians(th))
            obsHist.append((t, fwd.indices.map { x + s_ * fwd[$0] + c_ * right[$0] },
                            fwd.indices.map { y + c_ * fwd[$0] - s_ * right[$0] }))
            obsHist = obsHist.filter { $0.0 >= t - obsRecentS - 1e-9 }
            let near = fwd.indices.filter { fwd[$0] > 0.0 && fwd[$0] <= obsReach && abs(right[$0]) <= laneHalf + 1.0 }
            let rs = near.map { right[$0] }
            obsWidths.append((t, near.count >= 2 ? (rs.max() ?? 0) - (rs.min() ?? 0) : 0.0))
            obsWidths = obsWidths.filter { $0.0 >= t - obsRecentS - 1e-9 }
        }
    }

    /// The corridor and the "ahead" tests follow the walking axis, `deg` degrees right of the camera axis.
    // py: engine/worldmap/staticmap.py:StaticMap.set_walk_yaw
    public func setWalkYaw(_ deg: Double) {
        if deg == walkYaw { return }
        walkYaw = deg
        if deg != 0 {
            let c = cos(radians(deg)), s_ = sin(radians(deg))
            wfwdA = ob.fwd.indices.map { ob.fwd[$0] * c + ob.right[$0] * s_ }
            wrightA = ob.fwd.indices.map { ob.right[$0] * c - ob.fwd[$0] * s_ }
        } else {
            wfwdA = nil; wrightA = nil
        }
        corrFull = corridorMask(wfwd, wright)
    }

    // py: engine/worldmap/staticmap.py:StaticMap.rotate_to_walk
    func rotateToWalk(_ fwd: [Double], _ right: [Double]) -> ([Double], [Double]) {
        if walkYaw == 0 { return (fwd, right) }
        let c = cos(radians(walkYaw)), s_ = sin(radians(walkYaw))
        return (fwd.indices.map { fwd[$0] * c + right[$0] * s_ }, fwd.indices.map { right[$0] * c - fwd[$0] * s_ })
    }

    // py: engine/worldmap/staticmap.py:StaticMap._index_cells
    func indexCells() {
        pose = wm.lastPose
        guard let classes, let conf else { return }
        let isObj = classes.map { wm.kind[Int($0)] == WorldmapKinds.object }
        solid = classes.indices.map { isObj[$0] && Int(conf[$0]) >= minConf }
        solidGhost = classes.indices.map { isObj[$0] && Int(conf[$0]) >= ghostConf }
        wallSolid = solidOn ? classes.indices.map { wallLut[Int(classes[$0])] && Int(conf[$0]) >= minConf } : nil
        feFull = [:]
    }

    /// A non-keyframe: the pose is dead-reckoned and the fused map is read at the new pose.
    // py: engine/worldmap/staticmap.py:StaticMap.advance
    public func advance(_ t: Double, _ i: Int, _ frame0: JSONValue) {
        let frame = wm.resolveFrame(frame0)
        let r = wm.advance(t, frame)
        classes = r.classes
        conf = r.conf
        frameI = i
        stationary = frame["ego"]["stationary"].truthy
        indexCells()
    }

    /// The obstacle-class base points of the last `recentS` s in the current ego frame.
    // py: engine/worldmap/staticmap.py:StaticMap.recent_obstacle_points
    func recentObstaclePoints() -> ([Double], [Double]) {
        if obsHist.isEmpty { return ([], []) }
        let (x, y, th) = pose
        let s_ = sin(radians(th)), c_ = cos(radians(th))
        let wx = obsHist.flatMap(\.1).map { $0 - x }, wy = obsHist.flatMap(\.2).map { $0 - y }
        return (wx.indices.map { wx[$0] * s_ + wy[$0] * c_ }, wx.indices.map { wx[$0] * c_ - wy[$0] * s_ })
    }

    // MARK: solid areas

    /// The near border of the solid area the point lies inside / behind by more than `solidDepthM`, or nil.
    // py: engine/worldmap/staticmap.py:StaticMap.solid_border
    func solidBorder(_ fwd: Double, _ right: Double) -> (Double, Double)? {
        guard let ws = wallSolid, fwd > 0.0 else { return nil }
        let dist = hypot(fwd, right)
        let n = Int(dist / ob.cell)
        if n < 4 + solidRays { return nil }
        let ks = Array(4...n)
        let hit: [Bool] = ks.map { k in
            let rr = rintInt(Double(ob.orow) - fwd / dist * Double(k))
            let cc = rintInt(Double(ob.oc) + right / dist * Double(k))
            return rr >= 0 && rr < ob.size && cc >= 0 && cc < ob.size && ws[rr * ob.size + cc]
        }
        var first: Int?
        if solidRays > 1 {
            if hit.count >= solidRays {
                for s in 0...(hit.count - solidRays) where hit[s..<(s + solidRays)].allSatisfy({ $0 }) { first = s; break }
            }
        } else {
            first = hit.firstIndex(of: true)
        }
        guard let i0 = first else { return nil }
        let k0 = Double(ks[i0])
        if dist - k0 * ob.cell <= solidDepth { return nil }
        return (fwd / dist * k0 * ob.cell, right / dist * k0 * ob.cell)
    }

    func pointInSolid(_ fwd: Double, _ right: Double) -> Bool { solidBorder(fwd, right) != nil }

    /// An item whose map position is inside / behind a wall face is moved along its bearing to the near border.
    // py: engine/worldmap/staticmap.py:StaticMap.snap_solid
    func snapSolid(_ it: Item, imageNearM: Double = 0.0, shortM: Double = 0.3) {
        if !solidOn || it.ghost || judged.contains(it.className) { return }
        guard let b = solidBorder(it.distanceM, it.lateralM) else { return }
        if imageNearM > 0.0 {
            let dImg = it.imageDl?.first?.double ?? it.distanceM
            if dImg <= imageNearM && b.0 < dImg - shortM { return }
        }
        it.insideSolid = true
        if solidMode == "snap" {
            it.rawDistanceM = it.distanceM
            let bearing = degrees(atan2(b.1, b.0))
            it.distanceM = b.0; it.lateralM = b.1; it.bearing = bearing
            it.clock = Clock.clockFromBearing(bearing); it.clockQ = Clock.clockQuarter(bearing)
            it.clockText = Clock.clockText(it.clockQ)
            it.pan = Clock.panFromBearing(bearing)
            it.solidCorrected = true
        }
    }

    // MARK: measurement

    func familyKey(_ it: Item) -> String { labels[it.className].string ?? it.className.replacingOccurrences(of: "-", with: " ") }

    // py: engine/worldmap/staticmap.py:StaticMap._lut
    func lut(_ it: Item) -> [Bool]? { fam[familyKey(it)] }

    /// (forward, right) of the nearest corridor cell of the family inside the patch, the corridor count and the family
    /// count.
    // py: engine/worldmap/staticmap.py:StaticMap._corridor_cells
    func corridorCells(_ patch: [Bool], _ ph: Int, _ pw: Int, _ lut: [Bool], _ r0: Int, _ c0: Int, full: Bool = false)
        -> (Double?, Double?, Int, Int) {
        guard let classes else { return (nil, nil, 0, 0) }
        let sol = full ? solidGhost : solid
        var nf = 0, n = 0
        var best: (Double, Double)?, bestV = Double.infinity
        for i in 0..<ph {
            for j in 0..<pw {
                let p = (r0 + i) * ob.size + c0 + j
                guard patch[i * pw + j], sol[p], lut[Int(classes[p])] else { continue }
                nf += 1
                guard corrFull[p] else { continue }
                n += 1
                let v = ob.fwd[p] + 1e-3 * abs(ob.right[p])
                if v < bestV { bestV = v; best = (ob.fwd[p], ob.right[p]) }
            }
        }
        guard n > 0, let best else { return (nil, nil, 0, nf) }
        return (best.0, best.1, n, nf)
    }

    // py: engine/worldmap/staticmap.py:StaticMap._apply
    func apply(_ it: Item, _ fwd: Double, _ right: Double, _ n: Int) {
        setPosition(it, fwd, right)
        it.mapCells = n
        let (x, y, th) = pose
        let s_ = sin(radians(th)), c_ = cos(radians(th))
        it.mapWorld = [x + s_ * fwd + c_ * right, y + c_ * fwd - s_ * right]
    }

    /// (footprint mask, height, width, row0, col0) of a static item's ground-base pixels on the map, grown by the
    /// footprint radius; nil if it has none.
    // py: engine/worldmap/staticmap.py:StaticMap._footprint
    func footprint(_ it: Item, _ lut: [Bool]?) -> (fp: [Bool], h: Int, w: Int, r0: Int, c0: Int)? {
        guard lut != nil, let shape = it.shape, !bRr.isEmpty else { return nil }
        var rows: [Int] = [], cols: [Int] = []
        for q in bRr.indices {
            let rb = bRr[q] - shape.row0, cb = bCc[q] - shape.col0
            if rb >= 0, rb < shape.height, cb >= 0, cb < shape.width, shape.mask[rb * shape.width + cb] {
                rows.append(bRow[q]); cols.append(bCol[q])
            }
        }
        if rows.isEmpty { return nil }
        let R = rad, size = ob.size
        let pr0 = max(0, (rows.min() ?? 0) - R), pr1 = min(size, (rows.max() ?? 0) + R + 1)
        let pc0 = max(0, (cols.min() ?? 0) - R), pc1 = min(size, (cols.max() ?? 0) + R + 1)
        let h = pr1 - pr0, w = pc1 - pc0
        var fp = [Bool](repeating: false, count: h * w)
        for q in rows.indices { fp[(rows[q] - pr0) * w + cols[q] - pc0] = true }
        if R > 0 { fp = dilateWith(fp, h, w, disk) }
        return (fp, h, w, pr0, pc0)
    }

    /// The face / edge test on the corridor cells of a static item's family on its footprint: sets `it.faceEdge`.
    // py: engine/worldmap/staticmap.py:StaticMap.faceedge
    func faceedge(_ it: Item) {
        it.faceEdge = nil
        guard let cfg = feCfg, it.group == "static", let classes else { return }
        let l = lut(it)
        guard let l, let fpr = footprint(it, l) else { return }
        let size = ob.size
        let key = familyKey(it)
        let famFull: [Bool]
        if let cachedFull = feFull[key] { famFull = cachedFull } else {
            famFull = classes.indices.map { solid[$0] && l[Int(classes[$0])] }
            feFull[key] = famFull
        }
        // the candidate cells as an ascending index list (raster order, as the Bool grid's `filter` gave)
        var cand: [Int] = []
        for i in 0..<fpr.h {
            for j in 0..<fpr.w {
                let p = (fpr.r0 + i) * size + fpr.c0 + j
                if fpr.fp[i * fpr.w + j] && famFull[p] && corrFull[p] { cand.append(p) }
            }
        }
        guard !cand.isEmpty else { return }
        if feCache[key] == nil {
            let maxAhead = cfg["maxAheadM"].double ?? 12
            let famA = famFull.indices.map { famFull[$0] && ob.fwd[$0] <= maxAhead }
            let orient = FaceEdge.localOrientation(famA, size, size, cell, cfg)
            feCache[key] = (famA, FaceEdge.fitWallLines(famA, ob.fwd, ob.right, cfg), orient)
        }
        guard let cached = feCache[key] else { return }
        let res = FaceEdge.classify(cand, ob.fwd, ob.right, size, cfg, cached.1, cached.2)
        var out = FaceEdge.summarize(res, cfg)
        let lines = FaceEdge.linesJson(cached.1)
        out.append(("lines", lines))
        for (name, code) in [("faceCells", FaceEdge.face), ("edgeCells", FaceEdge.edge)] {
            let k = res.verdict.indices.filter { res.verdict[$0] == code }.prefix(60)
            if !k.isEmpty {
                out.append((name, .array(k.map { .array([jnum(pyRound(res.fwd[$0], 2)), jnum(pyRound(res.right[$0], 2))]) })))
            }
        }
        out.append(("stationary", .bool(stationary)))
        out.append(("imageLaneHit", .bool(it.laneHit)))
        out.append(("imageAlongPath", .bool(it.alongPath)))
        it.faceEdge = jobj(out)
        feRes[it.trackId] = res
        feLines = lines
    }

    /// A static item of a wall-like class is judged on the map alone (the face / edge test).
    // py: engine/worldmap/staticmap.py:StaticMap.measure
    public func measure(_ it: Item) {
        guard it.group == "static" else { return }
        it.mapSource = "image"
        faceedge(it)
        if !judged.contains(it.className) || feCfg == nil { return }
        let fe = it.faceEdge
        if fe == nil && imageFallback { return }
        it.mapJudged = true
        guard let fe else { return }
        it.mapSource = "map"
        if stationary || fe["verdict"].string != "face" { return }
        apply(it, fe["nearestFaceM"].double ?? 0, fe["nearestFaceRightM"].double ?? 0, fe["face"].int ?? 0)
    }

    /// The 8-connected region of fused object cells of the item's family that its footprint touches: (forward, right
    /// of its nearest cell, corridor cells, cells, width across the line of sight), or nil.
    // py: engine/worldmap/staticmap.py:StaticMap.region
    func region(_ it: Item, _ padM: Double, _ minCells: Int) -> (Double, Double, Int, Int, Double)? {
        guard let classes else { return nil }
        let l = lut(it)
        guard let l, let fpr = footprint(it, l) else { return nil }
        let size = ob.size
        let P = pyRoundInt(padM / cell)
        let r0 = max(0, fpr.r0 - P), c0 = max(0, fpr.c0 - P)
        let r1 = min(size, fpr.r0 + fpr.h + P), c1 = min(size, fpr.c0 + fpr.w + P)
        let h = r1 - r0, w = c1 - c0
        var famM = [Bool](repeating: false, count: h * w)
        for i in 0..<h { for j in 0..<w { let p = (r0 + i) * size + c0 + j; famM[i * w + j] = solid[p] && l[Int(classes[p])] } }
        if !famM.contains(true) { return nil }
        let lab = NDImage8.labelRect(famM, h, w)
        var ids = Set<Int>()
        for i in 0..<fpr.h {
            for j in 0..<fpr.w where fpr.fp[i * fpr.w + j] {
                let q = (fpr.r0 - r0 + i) * w + fpr.c0 - c0 + j
                if famM[q] && lab[q] > 0 { ids.insert(lab[q]) }
            }
        }
        if ids.isEmpty { return nil }
        var fwd: [Double] = [], right: [Double] = []
        var nCorr = 0
        for i in 0..<h {
            for j in 0..<w where ids.contains(lab[i * w + j]) {
                let p = (r0 + i) * size + c0 + j
                fwd.append(ob.fwd[p]); right.append(ob.right[p])
                if corrFull[p] { nCorr += 1 }
            }
        }
        if fwd.count < minCells { return nil }
        var k = 0, bestV = Double.infinity
        for q in fwd.indices { let v = fwd[q] + 1e-3 * abs(right[q]); if v < bestV { bestV = v; k = q } }
        let b = atan2(right[k], fwd[k])
        let across = fwd.indices.map { -sin(b) * fwd[$0] + cos(b) * right[$0] }
        let width = ((across.max() ?? 0) - (across.min() ?? 0)) + cell
        return (fwd[k], right[k], nCorr, fwd.count, width)
    }

    /// World position of the item's image measurement.
    // py: engine/worldmap/staticmap.py:StaticMap.locate
    func locate(_ it: Item) {
        let (x, y, th) = pose
        let s_ = sin(radians(th)), c_ = cos(radians(th))
        it.mapWorld = [x + s_ * it.distanceM + c_ * it.lateralM, y + c_ * it.distanceM - s_ * it.lateralM]
    }

    /// A static danger that left the image keeps its place in the map: the item again, measured from the cells near
    /// where it was.
    // py: engine/worldmap/staticmap.py:StaticMap.ghost
    public func ghost(_ tr: Track, _ t: Double) -> Item? {
        guard let src = tr.ghostSrc, let mw = src.mapWorld else { return nil }
        if let g0 = tr.ghostT0, t - g0 > ghostS + 1e-9 { return nil }
        guard let l = lut(src) else { return nil }
        let (x, y, th) = pose
        let s_ = sin(radians(th)), c_ = cos(radians(th))
        let dx = mw[0] - x, dy = mw[1] - y
        let fwd = dx * s_ + dy * c_, right = dx * c_ - dy * s_
        if fwd <= 0.0 { return nil }
        let size = ob.size
        let row = ob.orow - pyRoundInt(fwd / ob.cell), col = ob.oc + pyRoundInt(right / ob.cell)
        let R = rad + 3
        let pr0 = max(0, row - R), pr1 = min(size, row + R + 1), pc0 = max(0, col - R), pc1 = min(size, col + R + 1)
        if pr1 <= pr0 || pc1 <= pc0 { return nil }
        let h = pr1 - pr0, w = pc1 - pc0
        let (f2, r2, n, _) = corridorCells([Bool](repeating: true, count: h * w), h, w, l, pr0, pc0, full: true)
        guard n >= 1, let f2, let r2 else { return nil }
        let g = src.copy()
        g.ghost = true; g.shape = nil; g.fullRef = nil; g.clipped = true; g.mapSource = "map"
        apply(g, f2, r2, n)
        return g
    }

    /// May this item's track be followed as a ghost once the image loses it?
    // py: engine/worldmap/staticmap.py:StaticMap.keeps
    public func keeps(_ it: Item) -> Bool {
        it.group == "static" && it.role == "danger" && it.collision && (it.clipped || it.distanceM <= ghostNearM)
    }

    /// The nearest object cell of any class in the walking corridor (Lab readout).
    // py: engine/worldmap/staticmap.py:StaticMap.corridor
    public func corridor() -> JSONValue {
        guard let classes else { return .null }
        let wf = wfwd
        var k = -1, best = Double.infinity
        for p in solid.indices where solid[p] && corrFull[p] && wf[p] < best { best = wf[p]; k = p }
        if k < 0 { return .null }
        return jobj([("nearestM", jnum(pyRound(best, 2))), ("nearestSteps", jnum(pyRound(best / stepLen, 1))),
                     ("className", .string(classesName(Int(classes[k]))))])
    }

    func classesName(_ cid: Int) -> String { cid < names.count ? names[cid] : String(cid) }

    // MARK: blocked ahead

    /// The lane ahead is blocked by a wall or an obstacle on the walkway; the free direction is the ray with the
    /// smallest |angle| whose walkable run reaches past the blockage.
    // py: engine/worldmap/blocked.py:BlockedMixin.blocked_ahead
    public func blockedAhead(_ bcfg: JSONValue) -> JSONValue {
        guard let classes, let conf else { return .null }
        if blk == nil {
            func lutOf(_ list: [String]) -> [Bool] {
                let s = Set(list)
                return names.map { s.contains($0) } + [Bool](repeating: false, count: max(0, 256 - names.count))
            }
            blk = (lutOf(bcfg["solidClasses"].strings ?? []), lutOf(bcfg["walkableClasses"].strings ?? []),
                   lutOf(bcfg["wallClasses"].strings ?? []), lutOf(bcfg.section("obstacle")["classes"].strings ?? []))
        }
        guard let (solidLut, walkLut, wallLut2, obsLut2) = blk else { return .null }
        let lh = laneHalf
        let minAhead = bcfg["minAheadM"].double ?? 0.4
        let ocfg = bcfg.section("obstacle")
        let confOk = conf.map { Int($0) >= minConf }
        let nb = max(2, pyRoundInt(2 * lh / 0.1))
        let size = ob.size
        let wf = wfwd, wr = wright

        func laneShare(_ f: [Double], _ r: [Double], _ reach: Double) -> (Double, [Bool]) {
            let m = f.indices.map { f[$0] > minAhead && f[$0] <= reach && abs(r[$0]) <= lh }
            var hit = [Bool](repeating: false, count: nb)
            for q in f.indices where m[q] { hit[min(max(Int((r[q] + lh) / (2 * lh) * Double(nb)), 0), nb - 1)] = true }
            return (Double(hit.filter { $0 }.count) / Double(nb), m)
        }

        var kind: String?
        var ecls: [Int] = []
        let wmask = classes.indices.filter { wallLut2[Int(classes[$0])] && confOk[$0] }
        var (share, m) = laneShare(wmask.map { wf[$0] }, wmask.map { wr[$0] }, bcfg["aheadM"].double ?? 3.0)
        var reach = bcfg["aheadM"].double ?? 3.0
        var pf: [Double] = [], pr: [Double] = []
        var omaskUsed = false
        var ef: [Double] = [], er: [Double] = []
        if share >= (bcfg["widthFrac"].double ?? 0.7) {
            kind = "wall"
            ef = wmask.map { wf[$0] }; er = wmask.map { wr[$0] }
            ecls = wmask.map { Int(classes[$0]) }
        } else {
            reach = ocfg["aheadM"].double ?? 6.5
            let omask = classes.indices.filter { obsLut2[Int(classes[$0])] && confOk[$0] }
            omaskUsed = true
            (pf, pr) = recentObstaclePoints()
            let (pfw, prw) = rotateToWalk(pf, pr)
            ef = omask.map { wf[$0] } + pfw
            er = omask.map { wr[$0] } + prw
            ecls = omask.map { Int(classes[$0]) } + [Int](repeating: -1, count: pfw.count)
            (share, m) = laneShare(ef, er, reach)
            if share >= (ocfg["widthFrac"].double ?? 0.5) { kind = "obstacle" }
        }
        guard let kind else { return .null }
        let lf = ef.indices.filter { m[$0] }.map { ef[$0] }
        let near = lf.min() ?? 0, far = lf.max() ?? 0
        let wide = ef.indices.filter { ef[$0] > minAhead && ef[$0] <= min(reach, near + 1.5) && abs(er[$0]) <= lh + 1.5 }
        let cf = NP.mean(wide.map { ef[$0] }), cr = NP.mean(wide.map { er[$0] })
        let blockQ = Clock.clockQuarter(degrees(atan2(cr, cf)))
        func majority(_ ids: [Int]) -> Int? {
            var cnt: [Int: Int] = [:]
            for i in ids { cnt[i, default: 0] += 1 }
            var best: Int?, bestC = -1
            for i in cnt.keys.sorted() where cnt[i] ?? 0 > bestC { bestC = cnt[i] ?? 0; best = i }
            return best
        }
        let wl = bcfg.section("walkableLabels")
        var lab = "sidewalk"
        let under = classes.indices.filter { wf[$0] > 0.5 && wf[$0] <= 2.0 && abs(wr[$0]) <= lh && walkLut[Int(classes[$0])] }
        if let top = majority(under.map { Int(classes[$0]) }) { lab = wl[names[top]].string ?? lab }
        var blocker: JSONValue = .null
        let idsIn = (ecls.count == ef.count ? ecls.indices.filter { m[$0] }.map { ecls[$0] } : []).filter { $0 >= 0 }
        if let top = majority(idsIn) { blocker = top < names.count ? .string(names[top]) : .null }
        var walkway: JSONValue = .null
        let bmin = max(minAhead, near - (bcfg["walkwayBeforeM"].double ?? 2.0))
        let before = classes.indices.filter { walkLut[Int(classes[$0])] && wf[$0] >= bmin && wf[$0] <= near - 0.1 && abs(wr[$0]) <= lh }
        if let top = majority(before.map { Int(classes[$0]) }) { walkway = wl[names[top]] }
        var out: [(String, JSONValue)] = [("kind", .string(kind)), ("share", jnum(pyRound(share, 2))), ("label", .string(lab)),
                                          ("cfwd", jnum(pyRound(cf, 2))), ("cright", jnum(pyRound(cr, 2))),
                                          ("blockQ", jint(blockQ)), ("blockClock", .string(Clock.clockText(blockQ))),
                                          ("blocker", blocker), ("walkway", walkway), ("nearM", jnum(pyRound(near, 2)))]
        let wideOk = kind != "obstacle" || obsMinW <= 0 || StaticMap.wideSpan(obsWidths, obsMinW) >= obsMinWS - 1e-9
        out.append(("wideOk", .bool(wideOk)))
        var solidM = classes.indices.map { solidLut[Int(classes[$0])] && confOk[$0] }
        if !omaskUsed { (pf, pr) = recentObstaclePoints() }
        for q in pf.indices {
            let rr = rintInt(Double(ob.orow) - pf[q] / ob.cell), cc = rintInt(Double(ob.oc) + pr[q] / ob.cell)
            if rr >= 0, rr < size, cc >= 0, cc < size { solidM[rr * size + cc] = true }
        }
        let g = Int(((bcfg["freeHalfWidthM"].double ?? 0.25) / ob.cell - 1e-9).rounded(.up))
        if g > 0 {
            var offs: [(Int, Int)] = []
            for dy in -g...g { for dx in -g...g { offs.append((dy, dx)) } }
            solidM = dilateWith(solidM, size, size, offs)
        }
        let walkMin = Int((bcfg["walkMinConf"].double ?? 0.3) * 255)
        let walk = classes.indices.map { walkLut[Int(classes[$0])] && Int(conf[$0]) >= walkMin }
        var best: (Double, Double)?
        let step = bcfg["angleStepDeg"].double ?? 7.5
        let maxAng = bcfg["angleDeg"].double ?? 60.0
        let minClear = bcfg["minClearM"].double ?? 2.0
        let passDepth = bcfg["passDepthM"].double ?? 0.0
        var feas: [(Double, Double)] = []
        let kMax = Int(8.0 / ob.cell)
        for ang in NP.arange(-maxAng, maxAng + 1e-6, step) {
            if abs(ang) < 1e-6 { continue }
            let a = radians(ang)
            let aPose = radians(ang + walkYaw)
            var rays: [(Int, Int)] = []
            for k in 1..<kMax {
                let rr = rintInt(Double(ob.orow) - cos(aPose) * Double(k)), cc = rintInt(Double(ob.oc) + sin(aPose) * Double(k))
                if rr >= 0, rr < size, cc >= 0, cc < size { rays.append((rr, cc)) }
            }
            let blocked = rays.map { solidM[$0.0 * size + $0.1] }
            let firstBlock = blocked.firstIndex(of: true) ?? rays.count
            let wk = rays.map { walk[$0.0 * size + $0.1] }
            var run = 0, gap = 0
            var j = Int(0.5 / ob.cell)
            while j < firstBlock {
                if wk[j] {
                    run = j + 1; gap = 0
                } else {
                    gap += 1
                    if Double(gap) * ob.cell > 0.3 { break }
                }
                j += 1
            }
            let clear = Double(run) * ob.cell
            let need = max(minClear, (passDepth > 0 ? min(far + 0.5, near + passDepth) : far + 0.5) / cos(a))
            if clear >= need - 1e-9 {
                feas.append((ang, clear))
                if best == nil || abs(ang) < abs(best?.1 ?? 0) - 1e-9
                    || (abs(abs(ang) - abs(best?.1 ?? 0)) <= 1e-9 && clear > (best?.0 ?? 0) + 1e-9) {
                    best = (clear, ang)
                }
            }
        }
        if !feas.isEmpty && (bcfg["freeChoice"].string ?? "min") == "group" {
            var runs: [[(Double, Double)]] = [[feas[0]]]
            for ray in feas.dropFirst() {
                if let lastRay = runs[runs.count - 1].last, ray.0 - lastRay.0 <= step + 1e-6 {
                    runs[runs.count - 1].append(ray)
                } else {
                    runs.append([ray])
                }
            }
            var widest = runs[0]
            func sumC(_ g: [(Double, Double)]) -> Double { g.reduce(0.0) { $0 + $1.1 } }
            for g2 in runs.dropFirst() where g2.count > widest.count || (g2.count == widest.count && sumC(g2) > sumC(widest)) {
                widest = g2
            }
            let mid = 0.5 * (widest[0].0 + widest[widest.count - 1].0)
            var pick = widest[0]
            for ray in widest.dropFirst() {
                let k1 = (abs(ray.0 - mid), abs(ray.0)), k0 = (abs(pick.0 - mid), abs(pick.0))
                if k1 < k0 { pick = ray }
            }
            best = (pick.1, pick.0)
        }
        guard let (clear, ang) = best else {
            out.append(("free", .null))
            return jobj(out)
        }
        let a = radians(ang + walkYaw)
        let cq = Clock.clockQuarter(ang)
        let jEnd = max(0, Int(clear / ob.cell) - 1)
        let endR = rintInt(Double(ob.orow) - cos(a) * Double(jEnd + 1)), endC = rintInt(Double(ob.oc) + sin(a) * Double(jEnd + 1))
        var endName: JSONValue = .null
        if endR >= 0, endR < size, endC >= 0, endC < size, Int(classes[endR * size + endC]) < names.count {
            endName = .string(names[Int(classes[endR * size + endC])])
        }
        out += [("free", .bool(true)), ("endClass", endName), ("clearM", jnum(pyRound(clear, 1))), ("bearingDeg", jnum(ang)),
                ("clockQ", jint(cq)), ("clock", .string(Clock.clockText(cq))), ("fwd", jnum(pyRound(cos(a) * clear, 2))),
                ("right", jnum(pyRound(sin(a) * clear, 2)))]
        return jobj(out)
    }
}

nonisolated extension NDImage8 {
    /// 8-connected labels of an (h, w) mask, numbered in raster order of each component's first pixel.
    static func labelRect(_ m: [Bool], _ h: Int, _ w: Int) -> [Int] {
        var lab = [Int](repeating: 0, count: h * w)
        var next = 0
        var stack: [Int] = []
        for p in 0..<(h * w) where m[p] && lab[p] == 0 {
            next += 1
            lab[p] = next
            stack.append(p)
            while let q = stack.popLast() {
                let i = q / w, j = q % w
                for di in -1...1 {
                    for dj in -1...1 {
                        let a = i + di, b = j + dj
                        guard a >= 0, a < h, b >= 0, b < w else { continue }
                        let r = a * w + b
                        if m[r] && lab[r] == 0 { lab[r] = next; stack.append(r) }
                    }
                }
            }
        }
        return lab
    }
}

// MARK: - the position source of every real item

/// What `mapSource` reads of a world track at `t`: (x, y, vx, vy), or nil when untrusted / unknown.
public typealias TrustedTrackLookup = (_ tid: Int, _ t: Double) -> (x: Double, y: Double, vx: Double, vy: Double)?

/// The (LiDAR-fused) image distance is kept when the map / track put the item nearer by more than `shortM`.
// py: engine/worldmap/source.py:_keep_image_range
nonisolated func keepImageRange(_ it: Item, _ dImg: Double, _ shortM: Double) {
    let fwd = it.distanceM, right = it.lateralM
    if fwd > 0.0 && fwd < dImg - shortM { setPosition(it, dImg, right * dImg / fwd) }
}

/// A judged wall's face placed farther than the image distance by more than `farM` is pulled in.
// py: engine/worldmap/source.py:_keep_image_far
nonisolated func keepImageFar(_ it: Item, _ dImg: Double, _ farM: Double) {
    let fwd = it.distanceM, right = it.lateralM
    let lim = dImg + farM
    if fwd > lim && lim > 0.0 { setPosition(it, lim, right * lim / fwd) }
}

/// `source.mode` "map": where each real item's position comes from (`item.srcsel`).
// py: engine/worldmap/source.py:map_source
nonisolated func mapSource(_ items: [Item], _ tracks: [Int: Track], _ smap: StaticMap, wtOn: Bool, trusted: TrustedTrackLookup,
                           _ cfg: JSONValue, _ t: Double, _ stepLen: Double, _ u: Double?, _ counts: inout [String: Int],
                           imageNearM: Double = 0.0) {
    let netSteps = cfg["imageNetSteps"].double ?? 3.0, netS = cfg["imageNetS"].double ?? 0.15  // v26.6.11: seconds (was imageNetFrames 2)
    let pad = cfg["regionPadM"].double ?? 2.0, minCells = cfg["regionMinCells"].int ?? 2
    let jumpM = cfg["maxTrackJumpM"].double ?? 3.0, jumpFrac = cfg["maxTrackJumpFrac"].double ?? 0.35
    let shortM = cfg["lidarShortM"].double ?? 0.3
    let farM = cfg["lidarFarM"].double ?? 0.3
    let pose = smap.pose
    for it in items {
        if it.lanePart || it.ghost || it.coasting { continue }
        guard let tr = tracks[it.trackId] else { continue }
        it.srcsel = "image"
        let net = it.distanceM / stepLen <= netSteps || tr.presentT0 == nil || t - tr.presentT0! < netS - 1e-9
        let dImg = it.imageDl?.first?.double ?? it.distanceM
        let judged = it.group == "static" && (it.mapJudged || smap.judged.contains(it.className))
        let lidarNear = 0.0 < dImg && dImg <= imageNearM && !judged
        if it.group == "static" {
            if judged {
                it.srcsel = it.imageDl != nil ? "map" : "image"
                if imageNearM > 0.0 && farM > 0.0 && it.imageDl != nil && 0.0 < dImg && dImg <= imageNearM {
                    keepImageFar(it, dImg, farM)
                }
            } else if !net, let reg = smap.region(it, pad, minCells) {
                smap.apply(it, reg.0, reg.1, reg.2)
                it.mapSource = "map"
                it.srcsel = "map"
            }
        } else if it.group == "moving" && !net, let u, wtOn, let e = trusted(it.trackId, t) {
            let (fwd, right) = GroundGeom.egoFrame(pose, e.x, e.y)
            if fwd > 0.0 && hypot(fwd - it.distanceM, right - it.lateralM) <= max(jumpM, jumpFrac * it.distanceM) {
                let (vf, vr) = GroundGeom.egoFrame((0.0, 0.0, pose.2), e.vx, e.vy)
                let rng = max(hypot(fwd, right), 1e-6)
                let uf = fwd / rng, ur = right / rng
                setPosition(it, fwd, right)
                it.predV = [vf, vr]
                it.closing = -(uf * (vf - u) + ur * vr)
                it.trackMotion = [-(uf * vf + ur * vr), vr, -ur * vf + uf * vr]
                it.srcsel = "track"
            }
        }
        if lidarNear { keepImageRange(it, dImg, shortM) }
        counts[it.srcsel, default: 0] += 1
    }
}
