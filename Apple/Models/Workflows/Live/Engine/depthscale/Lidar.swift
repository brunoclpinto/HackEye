//
//  Lidar.swift
//  HackEye
//
//  engine/depthscale/lidar.py: the LiDAR as the near-range truth: the per-frame scale anchor of the mono depth, the
//  near fusion, the ground-plane camera height. The mono map is float16 and the LiDAR float32, so the ratio, the
//  fusion and the raw LiDAR keep numpy's float32 / float16 arithmetic (the fused map is float16 like the Lab's).
//  `object_correct` (`depth.mobile.objectFactor` != 1 with a plane anchor) is not ported: hkm's factor is 1.
//

import Foundation

/// The per-run LiDAR state: `updateScale` per keyframe, then `scale` / `heightM` / `fuseRaw`.
// py: engine/depthscale/lidar.py:LidarDepth
public nonisolated final class LidarDepth: LidarHeight, @unchecked Sendable {
    public let nearM: Double, blendM: Double, minM: Double, maxM: Double
    public let minPx: Int
    public let tauS: Double, holdS: Double, itemMaxM: Double
    public let prefMin: (Int, Double, Int, Double)
    let hMinPoints: Int, hIterations: Int, hInlierM: Double, hMinInlierFraction: Double, hMaxNormalDeg: Double
    let hMaxM: Double, hWindowS: Double, hMinFits: Int
    /// The frame's `prefer_raw` (set by the caller each frame).
    public var pref: DepthMap?
    public let staticLut: [Bool]
    public let dh: Int, dw: Int, gh: Int, gw: Int
    let ri: [Int], ci: [Int]
    let xn: [Double], yn: [Double]
    public var logS: Double?
    public var seenT = -Double.infinity
    public var fits: [(Double, Double, Double)] = []
    public var lastFit: (Double, Double, Double)?
    var rng = LegacyRandomState(seed: 7)

    public init(_ cfg: JSONValue, lens: Lens, dh: Int, dw: Int, gh: Int, gw: Int, staticLut: [Bool]) {
        let h = cfg.section("height")
        nearM = cfg["nearM"].double ?? 5.0
        blendM = cfg["blendM"].double ?? 1.0
        minM = cfg["minM"].double ?? 0.5
        maxM = cfg["maxM"].double ?? 5.0
        minPx = cfg["minPixels"].int ?? 300
        tauS = cfg["emaSeconds"].double ?? 0.5
        holdS = cfg["holdSeconds"].double ?? 3.0
        itemMaxM = cfg["itemMaxM"].double ?? 5.5
        prefMin = (cfg["itemMinCells"].int ?? 3, cfg["itemMinShare"].double ?? 0.25, cfg["itemThinCols"].int ?? 8,
                   cfg["itemThinPercentile"].double ?? 5.0)
        hMinPoints = h["minPoints"].int ?? 200
        hIterations = h["iterations"].int ?? 100
        hInlierM = h["inlierM"].double ?? 0.04
        hMinInlierFraction = h["minInlierFraction"].double ?? 0.5
        hMaxNormalDeg = h["maxNormalDeg"].double ?? 35.0
        hMaxM = h["maxM"].double ?? 8.0
        hWindowS = h["windowSeconds"].double ?? 10.0
        hMinFits = h["minFits"].int ?? 5
        self.staticLut = staticLut
        (self.dh, self.dw, self.gh, self.gw) = (dh, dw, gh, gw)
        ri = (0..<dh).map { min(gh - 1, Int((Double($0) + 0.5) / Double(dh) * Double(gh))) }
        ci = (0..<dw).map { min(gw - 1, Int((Double($0) + 0.5) / Double(dw) * Double(gw))) }
        // the rays of the depth pixels: the grid's lens, the depth grid spans the same view
        var x = [Double](), y = [Double]()
        for r in 0..<dh {
            for c in 0..<dw {
                let ray = lens.ray((Double(c) + 0.5) / Double(dw) * lens.w, (Double(r) + 0.5) / Double(dh) * lens.h)
                x.append(ray.xn); y.append(ray.yn)
            }
        }
        (xn, yn) = (x, y)
    }

    // py: engine/depthscale/lidar.py:LidarDepth.scale
    public var scale: Double? { logS.map { exp($0) } }

    /// float32 `np.clip((near - lid) / blend, 0, 1)`, 0 where there is no LiDAR.
    // py: engine/depthscale/lidar.py:blend_weight
    func blendWeight(_ lid: Float) -> Float {
        guard lid.isFinite, lid > 0 else { return 0 }
        return min(1, max(0, (Float(nearM) - lid) / Float(max(blendM, 1e-6))))
    }

    // py: engine/depthscale/lidar.py:LidarDepth._sample
    func sample(_ mono: DepthMap, _ lid: [Float], _ grid: ClassGrid) -> (Double?, Int) {
        var ratios: [Float] = []
        let lo = Float(minM), hi = Float(maxM)
        for r in 0..<dh {
            for c in 0..<dw {
                let l = lid[r * dw + c], m = mono.data[r * dw + c]
                guard l.isFinite, l >= lo, l <= hi, m.isFinite, m > 0 else { continue }
                let cls = Int(grid.data[ri[r] * gw + ci[c]])
                guard staticLut[min(cls, staticLut.count - 1)] else { continue }
                ratios.append(l / m)
            }
        }
        if ratios.count < minPx { return (nil, ratios.count) }
        return (Double(NP16.median(ratios)), ratios.count)
    }

    /// Folds the frame's ratio into the smoothed scale; the number of valid pixels (0 without LiDAR).
    // py: engine/depthscale/lidar.py:LidarDepth.update_scale
    public func updateScale(_ t: Double, _ dt: Double, _ mono: DepthMap, _ lid: [Float]?, _ grid: ClassGrid) -> Int {
        var n = 0
        var raw: Double? = nil
        if let lid { (raw, n) = sample(mono, lid, grid) }
        if let r = raw, r.isFinite, r > 0 {
            let x = log(r)
            if let ls = logS, !(t - seenT > holdS), tauS > 0 {
                logS = ls + (1.0 - exp(-max(dt, 0.0) / tauS)) * (x - ls)
            } else {
                logS = x
            }
            seenT = t
        } else if logS != nil && t - seenT > holdS {
            logS = nil
        }
        return n
    }

    /// The LiDAR depth in raw units (`lid / scale`, float32) within `itemMaxM`, else NaN; nil without LiDAR / scale.
    // py: engine/depthscale/lidar.py:LidarDepth.prefer_raw
    public func preferRaw(_ lid: [Float]?) -> DepthMap? {
        guard let lid, let s = scale, itemMaxM > 0 else { return nil }
        let s32 = Float(s), mx = Float(itemMaxM)
        return DepthMap(width: dw, height: dh, data: lid.map { $0.isFinite && $0 > 0 && $0 <= mx ? $0 / s32 : .nan })
    }

    /// The mono map (raw units) with the near LiDAR blended in (float16, like the mono map).
    // py: engine/depthscale/lidar.py:LidarDepth.fuse_raw
    public func fuseRaw(_ mono: DepthMap, _ lid: [Float]?) -> DepthMap {
        guard let lid, let s = scale else { return mono }
        let w = lid.map(blendWeight)
        if !w.contains(where: { $0 > 0 }) { return mono }
        let s32 = Float(s)
        var out = mono
        for k in lid.indices where w[k] > 0 {
            let lr = lid[k] / s32
            out.data[k] = NP16.half(w[k] >= 1 ? lr : w[k] * lr + (1 - w[k]) * mono.data[k])
        }
        return out
    }

    /// The points within `thr` of the plane (n, d): `abs(x*n0 + y*n1 + z*n2 - d) < thr`, the scalar expression in the same
    /// operation order, two lanes at a time (no fused multiply-add: Swift does not contract).
    static func inlierCount(_ x: [Double], _ y: [Double], _ z: [Double], _ n: (Double, Double, Double), _ d: Double,
                            _ thr: Double) -> Int {
        let count = x.count
        if count == 0 { return 0 }
        let n0 = SIMD2<Double>(repeating: n.0), n1 = SIMD2<Double>(repeating: n.1), n2 = SIMD2<Double>(repeating: n.2)
        let dv = SIMD2<Double>(repeating: d), tv = SIMD2<Double>(repeating: thr), zero = SIMD2<Double>(repeating: 0)
        var acc = SIMD2<Int64>(repeating: 0), k = 0
        x.withUnsafeBufferPointer { bx in y.withUnsafeBufferPointer { by in z.withUnsafeBufferPointer { bz in
            let px = UnsafeRawPointer(bx.baseAddress!), py = UnsafeRawPointer(by.baseAddress!), pz = UnsafeRawPointer(bz.baseAddress!)
            while k + 2 <= count {
                let o = k * 8
                let vx = px.loadUnaligned(fromByteOffset: o, as: SIMD2<Double>.self)
                let vy = py.loadUnaligned(fromByteOffset: o, as: SIMD2<Double>.self)
                let vz = pz.loadUnaligned(fromByteOffset: o, as: SIMD2<Double>.self)
                let r = vx * n0 + vy * n1 + vz * n2 - dv
                let a = r.replacing(with: -r, where: r .< zero)
                acc &+= SIMD2<Int64>(repeating: 0).replacing(with: 1, where: a .< tv)
                k += 2
            }
        } } }
        var cnt = Int(acc[0] &+ acc[1])
        while k < count {
            if abs(x[k] * n.0 + y[k] * n.1 + z[k] * n.2 - d) < thr { cnt += 1 }
            k += 1
        }
        return cnt
    }

    /// (camera height m, pitch deg up, inlier fraction) of the ground through the LiDAR points of the walking region.
    // py: engine/depthscale/lidar.py:LidarDepth.fit_plane
    public func fitPlane(_ lid: [Float]?, _ regionMask: [Bool]?) -> (Double, Double, Double)? {
        guard let lid, let regionMask else { return nil }
        var p: [(Double, Double, Double)] = []  // (float32 comparisons: numpy casts the Python floats to the array's type)
        var sx: [Double] = [], sy: [Double] = [], sz: [Double] = []  // the same points, columnar, for the candidate counts
        for r in 0..<dh {
            for c in 0..<dw {
                let k = r * dw + c, l = lid[k]
                guard regionMask[ri[r] * gw + ci[c]], l.isFinite, l >= Float(0.3), l <= Float(hMaxM) else { continue }
                let z = Double(l)
                let q = (xn[k] * z, yn[k] * z, z)
                p.append(q); sx.append(q.0); sy.append(q.1); sz.append(q.2)
            }
        }
        let nPts = p.count
        if nPts < hMinPoints { return nil }
        let thr = hInlierM
        let idx = rng.randint(0, nPts, count: hIterations * 3)
        var nrms: [(Double, Double, Double)] = [], ds: [Double] = []
        for it in 0..<hIterations {
            let a = p[idx[3 * it]], b = p[idx[3 * it + 1]], c = p[idx[3 * it + 2]]
            let u = (b.0 - a.0, b.1 - a.1, b.2 - a.2), v = (c.0 - a.0, c.1 - a.1, c.2 - a.2)
            var n = (u.1 * v.2 - u.2 * v.1, u.2 * v.0 - u.0 * v.2, u.0 * v.1 - u.1 * v.0)
            let ln = (n.0 * n.0 + n.1 * n.1 + n.2 * n.2).squareRoot()
            guard ln > 1e-9 else { continue }
            n = (n.0 / ln, n.1 / ln, n.2 / ln)
            var d = n.0 * a.0 + n.1 * a.1 + n.2 * a.2
            if n.1 > 0 { n = (-n.0, -n.1, -n.2); d = -d }  // the normal points up: d = -(camera height) < 0
            nrms.append(n); ds.append(d)
        }
        if nrms.isEmpty { return nil }
        var bestJ = 0, bestCnt = -1
        for j in nrms.indices {  // the draws are all made; each count is an integer, the first maximum wins (strict >)
            let cnt = Self.inlierCount(sx, sy, sz, nrms[j], ds[j], thr)
            if cnt > bestCnt { (bestJ, bestCnt) = (j, cnt) }
        }
        var mask = p.map { abs($0.0 * nrms[bestJ].0 + $0.1 * nrms[bestJ].1 + $0.2 * nrms[bestJ].2 - ds[bestJ]) < thr }
        var nj = [0.0, 0.0, 0.0], dj = 0.0
        for _ in 0..<3 {  // least squares on the inliers
            let q = p.indices.filter { mask[$0] }.map { p[$0] }
            if q.count < 3 { return nil }
            var cen = (0.0, 0.0, 0.0)
            for x in q { cen.0 += x.0; cen.1 += x.1; cen.2 += x.2 }
            let m = Double(q.count)
            cen = (cen.0 / m, cen.1 / m, cen.2 / m)
            var s = [[Double]](repeating: [0, 0, 0], count: 3)
            for x in q {
                let e = [x.0 - cen.0, x.1 - cen.1, x.2 - cen.2]
                for i in 0..<3 { for j in 0..<3 { s[i][j] += e[i] * e[j] } }
            }
            nj = Lin3.smallestEigenvector(s)
            if nj[1] > 0 { nj = nj.map { -$0 } }
            dj = nj[0] * cen.0 + nj[1] * cen.1 + nj[2] * cen.2
            mask = p.map { abs($0.0 * nj[0] + $0.1 * nj[1] + $0.2 * nj[2] - dj) < thr }
        }
        let cnt = mask.filter { $0 }.count
        let frac = Double(cnt) / Double(nPts)
        if frac < hMinInlierFraction || cnt < hMinPoints / 2 { return nil }
        let tilt = degrees(acos(max(-1.0, min(1.0, -nj[1]))))
        if tilt > hMaxNormalDeg || !(dj < 0) { return nil }
        return (-dj, degrees(atan2(nj[2], -nj[1])), frac)
    }

    // py: engine/depthscale/lidar.py:LidarDepth.add_fit
    public func addFit(_ t: Double, _ fit: (Double, Double, Double)?) {
        lastFit = fit.map { (t, $0.0, $0.1) }
        guard let fit else { return }
        fits.append((t, fit.0, fit.1))
        fits = fits.filter { $0.0 >= t - hWindowS - 1e-9 }
    }

    /// Median camera height over the window; nil until `minFits` fits.
    // py: engine/depthscale/lidar.py:LidarDepth.height_m
    public func heightM() -> Double? { fits.count < hMinFits ? nil : NP.median(fits.map(\.1)) }
}
