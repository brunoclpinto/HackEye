//
//  Depthscale.swift
//  HackEye
//
//  engine/depthscale/anchors.py (the plane fit and the plane anchor), engine/depthscale/scale.py (item depth, the
//  ground-contact check, the gait level), engine/depthscale/nolidar.py (the distance curves) and
//  engine/worldmap/config.py:class_kinds (the class-kind lookup the LiDAR and the checks read).
//  Not ported (never set up by the frozen config): `InitialAnchor` / `DepthAnchor` / `ground_anchor` (anchors
//  "initial" / "per-frame"), the plane tracking of a mobile rig without LiDAR (`distance.planeTrack`, the hkm anchor is
//  "none" there) and `ground_depth_distance` (`groundDepth` fusion, `objectDistance` "depth").
//

import Foundation

public nonisolated enum WorldmapKinds {
    public static let ignore: UInt8 = 0, surface: UInt8 = 1, object: UInt8 = 2, mover: UInt8 = 3

    /// (max(n, 256),) lookup: ignore / surface / object / mover.
    // py: engine/worldmap/config.py:class_kinds
    public static func classKinds(_ cfg: JSONValue, _ classNames: [String]) -> [UInt8] {
        var kind = [UInt8](repeating: 0, count: max(classNames.count, 256))
        var index: [String: Int] = [:]
        for (i, n) in classNames.enumerated() { index[n] = i }  // a dict comprehension: the last one wins
        for (k, key) in [(surface, "surface"), (object, "object"), (mover, "mover")] {
            for name in cfg["classes"][key].strings ?? [] { if let i = index[name] { kind[i] = k } }
        }
        return kind
    }
}

// MARK: - Small dense linear algebra (3 unknowns)

nonisolated enum Lin3 {
    /// `np.linalg.solve` of a 3x3 system (LU with partial pivoting); nil when singular.
    static func solve(_ a: [[Double]], _ b: [Double]) -> [Double]? {
        var m = a, y = b
        for k in 0..<3 {
            var p = k
            for i in (k + 1)..<3 where abs(m[i][k]) > abs(m[p][k]) { p = i }
            if m[p][k] == 0 { return nil }
            if p != k { m.swapAt(p, k); y.swapAt(p, k) }
            for i in (k + 1)..<3 {
                let l = m[i][k] / m[k][k]
                for j in k..<3 { m[i][j] -= l * m[k][j] }
                y[i] -= l * y[k]
            }
        }
        var x = [0.0, 0.0, 0.0]
        for i in stride(from: 2, through: 0, by: -1) {
            var s = y[i]
            for j in (i + 1)..<3 { s -= m[i][j] * x[j] }
            x[i] = s / m[i][i]
        }
        return x
    }

    /// `np.linalg.lstsq(A, y)[0]` of an (m, 3) system (Householder QR).
    static func lstsq(_ rows: [[Double]], _ y: [Double]) -> [Double] {
        let m = rows.count
        var a = rows, b = y
        for k in 0..<3 {
            var norm = 0.0
            for i in k..<m { norm += a[i][k] * a[i][k] }
            norm = norm.squareRoot()
            if norm == 0 { continue }
            let alpha = a[k][k] > 0 ? -norm : norm
            var v = [Double](repeating: 0, count: m)
            v[k] = a[k][k] - alpha
            for i in (k + 1)..<m { v[i] = a[i][k] }
            var vv = 0.0
            for i in k..<m { vv += v[i] * v[i] }
            if vv == 0 { continue }
            for j in k..<3 {
                var s = 0.0
                for i in k..<m { s += v[i] * a[i][j] }
                let f = 2 * s / vv
                for i in k..<m { a[i][j] -= f * v[i] }
            }
            var s = 0.0
            for i in k..<m { s += v[i] * b[i] }
            let f = 2 * s / vv
            for i in k..<m { b[i] -= f * v[i] }
        }
        var x = [0.0, 0.0, 0.0]
        for i in stride(from: 2, through: 0, by: -1) {
            var s = b[i]
            for j in (i + 1)..<3 { s -= a[i][j] * x[j] }
            x[i] = a[i][i] == 0 ? 0 : s / a[i][i]
        }
        return x
    }

    /// The unit eigenvector of the smallest eigenvalue of a symmetric 3x3 matrix (cyclic Jacobi): the last right
    /// singular vector of the centred points (`np.linalg.svd(q - cen)[2][2]`, up to its sign).
    static func smallestEigenvector(_ s: [[Double]]) -> [Double] {
        var a = s
        var v: [[Double]] = [[1, 0, 0], [0, 1, 0], [0, 0, 1]]
        for _ in 0..<60 {
            let off = a[0][1] * a[0][1] + a[0][2] * a[0][2] + a[1][2] * a[1][2]
            if off < 1e-300 { break }
            for (p, q) in [(0, 1), (0, 2), (1, 2)] where a[p][q] != 0 {
                let theta = (a[q][q] - a[p][p]) / (2 * a[p][q])
                let t = (theta >= 0 ? 1.0 : -1.0) / (abs(theta) + (theta * theta + 1).squareRoot())
                let c = 1 / (t * t + 1).squareRoot(), sn = t * c
                for k in 0..<3 {
                    let akp = a[k][p], akq = a[k][q]
                    a[k][p] = c * akp - sn * akq
                    a[k][q] = sn * akp + c * akq
                }
                for k in 0..<3 {
                    let apk = a[p][k], aqk = a[q][k]
                    a[p][k] = c * apk - sn * aqk
                    a[q][k] = sn * apk + c * aqk
                }
                for k in 0..<3 {
                    let vkp = v[k][p], vkq = v[k][q]
                    v[k][p] = c * vkp - sn * vkq
                    v[k][q] = sn * vkp + c * vkq
                }
            }
        }
        let j = [0, 1, 2].min { a[$0][$0] < a[$1][$1] }!
        let e = [v[0][j], v[1][j], v[2][j]]
        let n = (e[0] * e[0] + e[1] * e[1] + e[2] * e[2]).squareRoot()
        return e.map { $0 / n }
    }
}

// MARK: - anchors.py

// py: engine/depthscale/anchors.py:PlaneFit
public nonisolated struct PlaneFit: Sendable {
    /// Camera height above the fitted plane, in depth units.
    public var heightUnits: Double
    /// + = looking down.
    public var pitchDeg: Double
    public var inliers: Int
    public var fraction: Double
}

public nonisolated enum Anchors {
    /// The ground plane through the walking-region cells, from the z-depth map and the pixel rays (nil = invalid
    /// frame): deterministic RANSAC, then least squares on the inliers with 3 rounds of 2.5 x MAD rejection.
    /// `resid(s)` entries `<= tau`, counted two lanes at a time: `abs(w*s0 + xn*s1 + s2 - yn) <= tau` in the scalar order.
    static func residCount(_ w: [Double], _ xn: [Double], _ yn: [Double], _ s: [Double], _ tau: Double) -> Int {
        let n = w.count
        let s0 = SIMD2<Double>(repeating: s[0]), s1 = SIMD2<Double>(repeating: s[1]), s2 = SIMD2<Double>(repeating: s[2])
        let tv = SIMD2<Double>(repeating: tau), zero = SIMD2<Double>(repeating: 0)
        var acc = SIMD2<Int64>(repeating: 0), k = 0
        if n >= 2 {
            w.withUnsafeBufferPointer { bw in xn.withUnsafeBufferPointer { bx in yn.withUnsafeBufferPointer { by in
                let pw = UnsafeRawPointer(bw.baseAddress!), px = UnsafeRawPointer(bx.baseAddress!), py = UnsafeRawPointer(by.baseAddress!)
                while k + 2 <= n {
                    let o = k * 8
                    let vw = pw.loadUnaligned(fromByteOffset: o, as: SIMD2<Double>.self)
                    let vx = px.loadUnaligned(fromByteOffset: o, as: SIMD2<Double>.self)
                    let vy = py.loadUnaligned(fromByteOffset: o, as: SIMD2<Double>.self)
                    let r = vw * s0 + vx * s1 + s2 - vy
                    let a = r.replacing(with: -r, where: r .< zero)
                    acc &+= SIMD2<Int64>(repeating: 0).replacing(with: 1, where: a .<= tv)
                    k += 2
                }
            } } }
        }
        var cnt = Int(acc[0] &+ acc[1])
        while k < n {
            if abs(w[k] * s[0] + xn[k] * s[1] + s[2] - yn[k]) <= tau { cnt += 1 }
            k += 1
        }
        return cnt
    }

    // py: engine/depthscale/anchors.py:plane_fit
    public static func planeFit(_ region: Region?, _ dmap: DepthMap, _ horizon: Double, _ gh: Int, _ gw: Int, _ f: Double,
                                _ minRows: Double, _ hfovDeg: Double, _ projection: String, _ distCfg: JSONValue,
                                _ lens: Lens?) -> PlaneFit? {
        guard let region else { return nil }
        let (cx, cy) = lens.map { ($0.cx, $0.cy) } ?? (Double(gw) / 2.0, Double(gh) / 2.0)
        let (fx, fy) = lens.map { ($0.fx, $0.fy) } ?? (f, f)
        let dh = dmap.height, dw = dmap.width
        var z: [Double] = [], px: [Double] = [], py: [Double] = []
        let dcol = (0..<gw).map { min(dw - 1, Int((Double($0) + 0.5) / Double(gw) * Double(dw))) }  // per column, once
        for r in 0..<gh {
            if Double(r) + 0.5 - horizon * Double(gh) < minRows { continue }
            let dr = min(dh - 1, Int((Double(r) + 0.5) / Double(gh) * Double(dh)))
            for c in 0..<gw where region.mask[r * gw + c] {
                let v = Double(dmap[dr, dcol[c]])
                if v.isFinite && v > 0 {
                    z.append(v); px.append(Double(c) + 0.5 - cx); py.append(Double(r) + 0.5 - cy)
                }
            }
        }
        let minCells = distCfg["anchorMinCells"].int ?? 150
        if z.count < minCells { return nil }
        var xn: [Double], yn: [Double]
        if projection == "fisheye" {
            let fEq = lens?.fx ?? Double(gw) / radians(hfovDeg)
            xn = []; yn = []
            var z2: [Double] = []
            for k in z.indices {
                let r = hypot(px[k], py[k]), theta = r / fEq, ct = cos(theta)
                if ct <= 1e-3 { continue }
                let sor = r > 0 ? sin(theta) / max(r, 1e-12) : 0.0
                xn.append(sor * px[k] / ct); yn.append(sor * py[k] / ct); z2.append(z[k])
            }
            z = z2
        } else {
            xn = px.map { $0 / fx }
            yn = py.map { $0 / fy }
        }
        let n = z.count
        if n < minCells { return nil }
        let w = z.map { 1.0 / $0 }
        let rows = (0..<n).map { [w[$0], xn[$0], 1.0] }
        func resid(_ s: [Double]) -> [Double] { (0..<n).map { abs(w[$0] * s[0] + xn[$0] * s[1] + s[2] - yn[$0]) } }
        // RANSAC start (deterministic)
        var rng = LegacyRandomState(seed: 12345)
        let tau = distCfg["planeRansacTol"].double ?? 0.02
        var best: [Double]? = nil, bestCnt = -1
        for _ in 0..<(distCfg["planeRansacTrials"].int ?? 60) {
            let idx = rng.choiceNoReplace(n, 3)
            guard let sol = Lin3.solve(idx.map { rows[$0] }, idx.map { yn[$0] }) else { continue }
            let cnt = residCount(w, xn, yn, sol, tau)
            if cnt > bestCnt { (best, bestCnt) = (sol, cnt) }
        }
        guard var sol = best else { return nil }
        var inl = resid(sol).map { $0 <= tau }
        for _ in 0..<3 {
            let sel = inl.indices.filter { inl[$0] }
            if sel.count < 3 { return nil }
            sol = Lin3.lstsq(sel.map { rows[$0] }, sel.map { yn[$0] })
            let res = resid(sol)
            let thr = max(2.5 * NP.median(sel.map { res[$0] }), 1e-3)
            let new = res.map { $0 <= thr }
            if new == inl { break }
            inl = new
        }
        let nIn = inl.filter { $0 }.count
        if nIn < minCells || Double(nIn) / Double(n) < (distCfg["planeMinInlierFraction"].double ?? 0.6) { return nil }
        let (c, a, b) = (sol[0], sol[1], sol[2])
        let norm = (1.0 + a * a + b * b).squareRoot()
        if c <= 0 || degrees(atan(hypot(a, b))) > (distCfg["planeMaxNormalDeg"].double ?? 35.0) { return nil }
        return PlaneFit(heightUnits: c / norm, pitchDeg: degrees(asin(max(-1.0, min(1.0, -b / norm)))), inliers: nIn,
                        fraction: Double(nIn) / Double(n))
    }
}

/// One-shot plane anchor: scale = camera height / fitted camera height (running median, usable from
/// `initialAnchorMinS` (0.65) s after the first valid fit and frozen at `initialAnchorS` (1.65) s; v26.6.11: seconds, the
/// same at any frame rate; the time runs on every frame once the first fit is valid; at least 3 fits either way).
// py: engine/depthscale/anchors.py:PlaneAnchor
public nonisolated final class PlaneAnchor: @unchecked Sendable {
    public let cameraHeightM: Double
    public let sFreeze: Double, sMin: Double
    /// Seconds since the first valid fit.
    public var spanS = 0.0
    public var scales: [Double] = [], pitches: [Double] = [], heights: [Double] = []
    public var frozen = false
    public var fit: PlaneFit?

    public init(_ distCfg: JSONValue, cameraHeightM: Double) {
        self.cameraHeightM = cameraHeightM
        sFreeze = distCfg["initialAnchorS"].double ?? 1.65  // the Swift defaults equal the bundled config
        sMin = min(distCfg["initialAnchorMinS"].double ?? 0.65, sFreeze)
    }

    // py: engine/depthscale/anchors.py:PlaneAnchor.reset
    public func reset() {
        spanS = 0.0
        scales = []; pitches = []; heights = []
        frozen = false
        fit = nil
    }

    // py: engine/depthscale/anchors.py:PlaneAnchor.update
    public func update(_ fit: PlaneFit?, _ dt: Double = 0.0) {
        self.fit = fit
        if frozen { return }
        if !scales.isEmpty { spanS += max(dt, 0.0) }
        guard let fit, fit.heightUnits > 0 else { return }
        scales.append(cameraHeightM / fit.heightUnits)
        pitches.append(fit.pitchDeg)
        heights.append(fit.heightUnits)
        frozen = scales.count >= 3 && spanS >= sFreeze - 1e-9
    }

    func med(_ v: [Double]) -> Double? { v.count >= 3 && spanS >= sMin - 1e-9 ? NP.median(v) : nil }

    // py: engine/depthscale/anchors.py:PlaneAnchor.value
    public var value: Double? { med(scales) }
    // py: engine/depthscale/anchors.py:PlaneAnchor.pitch_deg
    public var pitchDeg: Double? { med(pitches) }
    // py: engine/depthscale/anchors.py:PlaneAnchor.height_units
    public var heightUnits: Double? { med(heights) }
}

// MARK: - nolidar.py

public nonisolated enum NoLidar {
    /// `[[d, factor], ...]` -> sorted knots; nil when empty / absent.
    // py: engine/depthscale/nolidar.py:parse_curve
    public static func parseCurve(_ raw: JSONValue) -> [(Double, Double)]? {
        guard let a = raw.array, !a.isEmpty else { return nil }
        let pts = a.map { ($0[0].double ?? 0, $0[1].double ?? 0) }.sorted { $0.0 != $1.0 ? $0.0 < $1.0 : $0.1 < $1.1 }
        return pts.isEmpty ? nil : pts
    }

    /// The factor at distance `d` (linear between knots, clamped at the ends).
    // py: engine/depthscale/nolidar.py:curve_factor
    public static func curveFactor(_ curve: [(Double, Double)], _ d: Double) -> Double {
        if d <= curve[0].0 { return curve[0].1 }
        for (p0, p1) in zip(curve, curve.dropFirst()) where d <= p1.0 {
            return p1.0 > p0.0 ? p0.1 + (p1.1 - p0.1) * (d - p0.0) / (p1.0 - p0.0) : p1.1
        }
        return curve[curve.count - 1].1
    }

    /// The far-range factor of a LiDAR pass: 1 up to `reachM`, a ramp to the first knot, then `curveFactor`.
    // py: engine/depthscale/nolidar.py:far_factor
    public static func farFactor(_ curve: [(Double, Double)], _ d: Double, _ reachM: Double) -> Double {
        if d <= reachM { return 1.0 }
        if d < curve[0].0 { return 1.0 + (curve[0].1 - 1.0) * (d - reachM) / (curve[0].0 - reachM) }
        return curveFactor(curve, d)
    }
}

// MARK: - scale.py

public nonisolated enum DepthItems {
    /// Median metric depth under the lowest `lowestFrac` of the item's rows; with `prefer` (the LiDAR in raw units of a
    /// static item) the LiDAR pixels alone when enough of them carry it (a thin item: the near-edge percentile).
    // py: engine/depthscale/scale.py:item_depth_m
    public static func itemDepthM(_ it: Item, _ dmap: DepthMap, _ gh: Int, _ gw: Int, _ lowestFrac: Double,
                                  prefer: DepthMap? = nil, preferMin: (Int, Double, Int, Double) = (3, 0.25, 8, 5.0)) -> Double? {
        var rr: [Int] = [], cc: [Int] = []
        if let dc = it.depthCells {
            (rr, cc) = (dc.rows, dc.cols)
        } else if let sh = it.shape {
            for r in 0..<sh.height { for c in 0..<sh.width where sh.mask[r * sh.width + c] { rr.append(r + sh.row0); cc.append(c + sh.col0) } }
        }
        guard let rmax = rr.max(), let rmin = rr.min() else { return nil }
        let h = rmax - rmin + 1
        let lim = rmax + 1 - max(1, Int((lowestFrac * Double(h)).rounded(.up)))
        let dh = dmap.height, dw = dmap.width
        var drs: [Int] = [], dcs: [Int] = []
        for k in rr.indices where rr[k] >= lim {
            drs.append(min(dh - 1, Int((Double(rr[k]) + 0.5) / Double(gh) * Double(dh))))
            dcs.append(min(dw - 1, Int((Double(cc[k]) + 0.5) / Double(gw) * Double(dw))))
        }
        if let prefer {
            let pv = zip(drs, dcs).map { Double(prefer[$0, $1]) }
            let pk = pv.filter { $0.isFinite && $0 > 0 }
            if pk.count >= preferMin.0 && Double(pk.count) / Double(pv.count) >= preferMin.1 {
                let width = dcs.max()! - dcs.min()! + 1
                if width <= preferMin.2 { return NP.percentile(pk, preferMin.3) }
                return NP.median(pk)
            }
        }
        let v = zip(drs, dcs).map { Double(dmap[$0, $1]) }.filter { $0.isFinite && $0 > 0 }
        return v.isEmpty ? nil : NP.median(v)
    }
}

/// The ground-contact cross-check of a depth distance beyond the LiDAR's reach (mobile rigs).
// py: engine/depthscale/scale.py:GroundCheck
public nonisolated final class GroundCheck: @unchecked Sendable {
    public let classes: Set<String>
    public let fromM: Double, minRows: Double, maxRatio: Double, maxGroundM: Double
    public let mode: String
    public let gh: Int
    public let surfLut: [Bool]
    public var near: (from: Double, to: Double, ratio: Double, w: Double)?

    public init(_ cfg: JSONValue, gh: Int, surfLut: [Bool]) {
        classes = Set(cfg["classes"].strings ?? ["person", "rider", "vehicle"])
        fromM = cfg["fromM"].double ?? 5.0
        minRows = cfg["minRowsBelowHorizon"].double ?? 4.0
        maxRatio = cfg["maxRatio"].double ?? 1.25
        maxGroundM = cfg["maxGroundM"].double ?? 40.0
        mode = cfg["mode"].string ?? "replace"
        self.gh = gh
        self.surfLut = surfLut
        let nl = cfg.section("noLidar")
        if nl["enabled"].bool ?? false {
            near = (nl["fromM"].double ?? 2.0, nl["toM"].double ?? 6.0, nl["maxRatio"].double ?? 1.25, nl["weight"].double ?? 0.5)
        }
    }

    /// The replacement distance (m) of `it`, or nil to keep the depth; sets raw_depth_m / ground_m / dist_source.
    // py: engine/depthscale/scale.py:GroundCheck.apply
    public func apply(_ it: Item, _ grid: ClassGrid, _ y: Double, _ horizon: Double, _ groundM: Double) -> Double? {
        guard let d = it.depthM, d > 0, classes.contains(it.className) else { return nil }
        guard groundM.isFinite, groundM > 0, groundM <= maxGroundM else { return nil }
        if it.clipped || !(0 <= it.baseRow && it.baseRow < gh - 1) || it.baseCol < 0 { return nil }
        if (y - horizon) * Double(gh) < minRows || !surfLut[Int(grid.data[(it.baseRow + 1) * grid.width + it.baseCol])] {
            return nil
        }
        if let nr = near, nr.from <= d, d <= nr.to {
            if !(d > groundM * nr.ratio || groundM > d * nr.ratio) { return nil }
            (it.rawDepthM, it.groundM, it.distSource) = (d, groundM, "ground")
            return exp((1.0 - nr.w) * log(d) + nr.w * log(groundM))
        }
        if d <= fromM || !(d > groundM * maxRatio || groundM > d * maxRatio) { return nil }
        (it.rawDepthM, it.groundM, it.distSource) = (d, groundM, "ground")
        return mode == "blend" ? (d * groundM).squareRoot() : groundM
    }
}

/// The gait-calibrated level `c` of the anchored depth (a plane run uses it only as a check).
// py: engine/depthscale/scale.py:DepthScale
public nonisolated final class DepthScale: @unchecked Sendable {
    public let windowS: Double, minSamples: Int, tauMinS: Double, tauS: Double, maxRate: Double
    public let lo: Double, hi: Double, maxBearing: Double, minSpeed: Double
    public var freeze = false
    public var ageS = 0.0
    public var samples: [(Double, Double)] = []
    public var target: Double?
    public var applied: Double?

    public init(_ egoCfg: JSONValue, _ distCfg: JSONValue) {
        windowS = egoCfg["calibrationWindowSeconds"].double ?? 20.0
        minSamples = distCfg["depthLevelMinSamples"].int ?? egoCfg["calibrationMinSamples"].int ?? 12
        tauMinS = egoCfg["calibrationEmaMinSeconds"].double ?? 3.0
        tauS = egoCfg["calibrationEmaSeconds"].double ?? 40.0
        maxRate = egoCfg["scaleMaxChangePerSecond"].double ?? 0.25
        let r = distCfg["depthLevelRange"].doubles ?? [0.3, 5.0]
        (lo, hi) = (r[0], r[1])
        maxBearing = distCfg["depthWitnessMaxBearingDeg"].double ?? 40.0
        minSpeed = distCfg["depthWitnessMinEgoSpeed"].double ?? 0.5
    }

    /// witnesses = [(bearing deg, closing rate of the anchored depth)]; the frame's level sample or nil.
    // py: engine/depthscale/scale.py:DepthScale.sample
    public func sample(_ egoSpeed: Double?, _ witnesses: [(Double, Double)]) -> Double? {
        guard let v = egoSpeed, v >= minSpeed else { return nil }
        let vals = witnesses.filter { $0.1 > 0 && abs($0.0) <= maxBearing }.map { v / $0.1 }
        return vals.isEmpty ? nil : NP.median(vals)
    }

    // py: engine/depthscale/scale.py:DepthScale.update
    public func update(_ t: Double, _ sample: Double?, _ dt: Double, start: Double? = nil) {
        var sample = sample
        if freeze && target != nil { sample = nil }  // frozen: no further estimates
        if let x = sample, x.isFinite, x > 0 { samples.append((t, x)) }
        samples = samples.filter { $0.0 >= t - windowS - 1e-9 }
        if samples.count >= minSamples && !(freeze && target != nil) {
            let inst = min(hi, max(lo, NP.median(samples.map(\.1))))
            if let tg = target {
                ageS += max(dt, 0.0)
                let tau = min(tauS, max(tauMinS, ageS))
                let a = 1.0 - exp(-max(dt, 0.0) / tau)
                target = exp(log(tg) + a * (log(inst) - log(tg)))
            } else {
                target = inst
                applied = (freeze && (start ?? 0) > 0) ? start : inst
            }
        }
        if let tg = target, applied != tg {
            let lim = maxRate * max(dt, 0.0)
            let ap = applied!
            applied = exp(log(ap) + max(-lim, min(lim, log(tg) - log(ap))))
        }
    }

    // py: engine/depthscale/scale.py:DepthScale.value
    public var value: Double? { applied }

    // py: engine/depthscale/scale.py:DepthScale.holding
    public var holding: Bool {
        guard freeze, let tg = target, let ap = applied else { return false }
        return abs(ap - tg) <= 1e-9 * max(abs(ap), abs(tg))
    }
}
