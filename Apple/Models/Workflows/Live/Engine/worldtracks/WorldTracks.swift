//
//  WorldTracks.swift
//  HackEye
//
//  World tracks (HKA26.2 X6, the rule model): every item tracked in the world with position, velocity and uncertainty
//  (a constant-velocity Kalman filter). A port of `engine/worldtracks/tracks.py`; the learned head (`model` "learned")
//  is not ported (the frozen config is "rule").
//

import Foundation

/// Tiny row-major matrices in numpy's operation order (sequential dot products; LAPACK-order 2x2 solve / inverse).
nonisolated enum Mat {
    /// (n x k) @ (k x m), row-major.
    static func mul(_ a: [Double], _ b: [Double], _ n: Int, _ k: Int, _ m: Int) -> [Double] {
        var c = [Double](repeating: 0, count: n * m)
        for i in 0..<n {
            for j in 0..<m {
                var s = 0.0
                for q in 0..<k { s += a[i * k + q] * b[q * m + j] }
                c[i * m + j] = s
            }
        }
        return c
    }

    static func transpose(_ a: [Double], _ n: Int, _ m: Int) -> [Double] {
        var c = [Double](repeating: 0, count: n * m)
        for i in 0..<n { for j in 0..<m { c[j * n + i] = a[i * m + j] } }
        return c
    }

    /// `np.linalg.solve` of a 2x2 system (getrf with partial pivoting + getrs); nil when singular.
    static func solve2(_ s: [Double], _ b: (Double, Double)) -> (Double, Double)? {
        var a00 = s[0], a01 = s[1], a10 = s[2], a11 = s[3]
        var b0 = b.0, b1 = b.1
        if abs(a10) > abs(a00) { swap(&a00, &a10); swap(&a01, &a11); swap(&b0, &b1) }
        if a00 == 0 { return nil }
        let l = a10 / a00
        let u11 = a11 - l * a01
        if u11 == 0 { return nil }
        let y1 = b1 - b0 * l
        let x1 = y1 / u11
        let x0 = (b0 - x1 * a01) / a00
        return (x0, x1)
    }

    /// `np.linalg.inv` of a 2x2 matrix (getrf + getri).
    static func inv2(_ s: [Double]) -> [Double] {
        var a00 = s[0], a01 = s[1], a10 = s[2], a11 = s[3]
        let piv = abs(a10) > abs(a00)
        if piv { swap(&a00, &a10); swap(&a01, &a11) }
        let l = a10 / a00
        let u11 = a11 - l * a01
        // dtrtri: the inverse of U
        let i00 = 1.0 / a00, i11 = 1.0 / u11
        let i01 = -(i00 * a01) * i11
        // dgetri: inv(A) L = inv(U), column 0 from column 1
        var c00 = i00 - i01 * l, c01 = i01
        var c10 = 0.0 - i11 * l, c11 = i11
        if piv { swap(&c00, &c01); swap(&c10, &c11) }
        return [c00, c01, c10, c11]
    }
}

/// One world track.
// py: engine/worldtracks/tracks.py:WT
public nonisolated final class WT: @unchecked Sendable {
    public let id: Int
    public var cls: String
    public let family: String
    public var group: String
    public var isStatic: Bool
    public var x: [Double]
    public var P: [Double]
    public var t: Double
    public let t0: Double
    public var lastSeen: Double
    public var tid: Int
    public var images: [Int]
    public var state = "seen"
    public var miss = 0
    public var seenNow = true
    public var innov: Double?
    public var seenS = 0.0
    public var ivs: [(Double, (Double, Double))] = []
    public var promoted = false
    public var promT0: Double?
    public var missT0: Double?
    public var deadT: Double?
    public var bboxH: Double?
    public var lastZ: (Double, Double)?

    init(_ wid: Int, _ m: WorldTracks.Measurement, _ x: [Double], _ P: [Double], _ t: Double) {
        id = wid; self.x = x; self.P = P; self.t = t; t0 = t; lastSeen = t
        cls = m.cls; family = m.family; group = m.group; isStatic = m.isStatic
        tid = m.tid; images = [m.tid]
        bboxH = m.bboxH
    }
}

/// The world tracks of a run (`collision.worldTracks`).
// py: engine/worldtracks/tracks.py:WorldTracks
public nonisolated final class WorldTracks: @unchecked Sendable {
    public struct Measurement {
        public var tid: Int, cls: String, family: String, group: String
        public var isStatic: Bool
        public var fwd: Double, right: Double
        public var depth: Bool
        public var bboxH: Double?
    }

    public let on: Bool
    let half: Double
    let hfov: Double
    let lens: Lens?
    let skip: Set<String>, extended: Set<String>
    var dead = OrderedMap<Int, WT>()
    var ctx: ((Double, Double), [Double])?
    public var tracks = OrderedMap<Int, WT>()
    var link: [Int: Int] = [:]
    var next = 1
    var prevPose: (Double, Double, Double)?
    var prevT: Double?
    var egoSpeed = 0.0
    public var ms: [Double] = []

    // config
    let accelStatic: Double, accelMover: Double, rangeSigmaFrac: Double, bearingSigmaDeg: Double, rangeSigmaMin: Double
    let nonDepthRangeFactor: Double, initSpeedSigmaStatic: Double, initSpeedSigmaMover: Double, gateChi2: Double
    let fovMarginDeg: Double, coastMaxS: Double, missDropFrames: Int, maxSigmaM: Double, behindDropM: Double
    let maxRangeM: Double, horizonS: Double, itemRadiusM: Double, maxTracksOut: Int
    let headingSigmaDegPerS: Double, poseSigmaMaxS: Double, staticVelocityDamping: Double
    let dampingDirectionalS: Double, dampingDirectionalMinM: Double, dampingDirectionalRatio: Double
    let moverPromoteMps: Double, moverPromoteS: Double, missDropS: Double, reviveS: Double
    let reidOneToOne: Bool, classMismatchCost: Double
    let trustMinS: Double, trustMaxSigmaM: Double, trustMaxSpeedSigmaMps: Double

    public init(_ cfg: JSONValue, laneHalfM: Double, hfovDeg: Double, lens: Lens?) {
        func d(_ k: String, _ v: Double) -> Double { cfg[k].double ?? v }
        on = cfg["enabled"].bool ?? true
        itemRadiusM = d("itemRadiusM", 0.3)
        half = laneHalfM + itemRadiusM
        hfov = hfovDeg
        self.lens = lens
        skip = Set(cfg["skipClasses"].strings ?? ["building", "structure bridge", "structure tunnel", "bridge", "tunnel"])
        extended = Set(cfg["extendedClasses"].strings ?? [
            "curb", "crosswalk", "barrier", "barrier fence", "barrier guard-rail", "barrier wall", "divider",
            "nature vegetation", "vegetation", "terrain", "nature terrain", "fence", "wall", "guard-rail",
        ])
        accelStatic = d("accelStaticMps2", 0.05); accelMover = d("accelMoverMps2", 1.5)
        rangeSigmaFrac = d("rangeSigmaFrac", 0.12); bearingSigmaDeg = d("bearingSigmaDeg", 1.0)
        rangeSigmaMin = d("rangeSigmaMinM", 0.1); nonDepthRangeFactor = d("nonDepthRangeFactor", 2.0)
        initSpeedSigmaStatic = d("initSpeedSigmaStaticMps", 0.3); initSpeedSigmaMover = d("initSpeedSigmaMoverMps", 2.0)
        gateChi2 = d("gateChi2", 9.21); fovMarginDeg = d("fovMarginDeg", 3.0); coastMaxS = d("coastMaxS", 4.0)
        missDropFrames = cfg["missDropFrames"].int ?? 3; maxSigmaM = d("maxSigmaM", 3.0); behindDropM = d("behindDropM", 2.0)
        maxRangeM = d("maxRangeM", 30.0); horizonS = d("horizonS", 8.0); maxTracksOut = cfg["maxTracksOut"].int ?? 40
        headingSigmaDegPerS = d("headingSigmaDegPerS", 0.5); poseSigmaMaxS = d("poseSigmaMaxS", 4.0)
        staticVelocityDamping = d("staticVelocityDamping", 0.5); dampingDirectionalS = d("dampingDirectionalS", 1.0)
        dampingDirectionalMinM = d("dampingDirectionalMinM", 0.15); dampingDirectionalRatio = d("dampingDirectionalRatio", 0.6)
        moverPromoteMps = d("moverPromoteMps", 0.8); moverPromoteS = d("moverPromoteS", 1.0)
        missDropS = d("missDropS", 1.0); reviveS = d("reviveS", 1.0)
        reidOneToOne = cfg["reidOneToOne"].bool ?? true; classMismatchCost = d("classMismatchCost", 2.0)
        trustMinS = d("trustMinS", 0.5); trustMaxSigmaM = d("trustMaxSigmaM", 0.5)
        trustMaxSpeedSigmaMps = d("trustMaxSpeedSigmaMps", 0.3)
        let model = cfg["model"].string ?? "rule"
        precondition(model == "rule", "worldTracks.model \(model) is not ported (the frozen config is rule)")
    }

    /// (fwd, right) -> (dx, dy).
    // py: engine/worldtracks/tracks.py:rot
    static func rot(_ thetaDeg: Double) -> [Double] {
        let th = radians(thetaDeg)
        let s = sin(th), c = cos(th)
        return [s, c, c, -s]
    }

    // py: engine/worldtracks/tracks.py:eig_radius
    static func eigRadius(_ a: Double, _ b: Double, _ d: Double) -> Double {
        sqrt(max(0.5 * (a + d) + sqrt(max(0.25 * pow(a - d, 2) + b * b, 0.0)), 0.0))
    }

    static func posSigma(_ P: [Double]) -> Double { eigRadius(P[0], P[1], P[5]) }
    static func velSigma(_ P: [Double]) -> Double { eigRadius(P[10], P[11], P[15]) }

    /// The t in [loA, hiA] where lo <= p + v t <= hi, or nil.
    // py: engine/worldtracks/tracks.py:interval
    static func interval(_ loA: Double, _ hiA: Double, _ p: Double, _ v: Double, _ lo: Double, _ hi: Double) -> (Double, Double)? {
        if abs(v) < 1e-9 { return lo <= p && p <= hi ? (loA, hiA) : nil }
        let t1 = (lo - p) / v, t2 = (hi - p) / v
        let a = max(loA, min(t1, t2)), b = min(hiA, max(t1, t2))
        return a <= b ? (a, b) : nil
    }

    static func outer(_ u: (Double, Double)) -> [Double] { [u.0 * u.0, u.0 * u.1, u.1 * u.0, u.1 * u.1] }

    // py: engine/worldtracks/tracks.py:WorldTracks._R
    func R(_ fwd: Double, _ right: Double, _ depth: Bool, _ M: [Double]) -> [Double] {
        let r = max(hypot(fwd, right), 1e-3)
        let sr = max(rangeSigmaFrac * r * (depth ? 1.0 : nonDepthRangeFactor), rangeSigmaMin)
        let st = r * radians(bearingSigmaDeg)
        let u = (fwd / r, right / r)
        let w = (-u.1, u.0)
        let ou = Self.outer(u), ow = Self.outer(w)
        let E = (0..<4).map { sr * sr * ou[$0] + st * st * ow[$0] }
        return Mat.mul(Mat.mul(M, E, 2, 2, 2), Mat.transpose(M, 2, 2), 2, 2, 2)
    }

    // py: engine/worldtracks/tracks.py:WorldTracks._predict
    func predict(_ tr: WT, _ t: Double) {
        let dt = t - tr.t
        if dt <= 0 { return }
        let q = pow(tr.isStatic ? accelStatic : accelMover, 2)
        var F = [Double](repeating: 0, count: 16)
        for k in 0..<4 { F[k * 5] = 1.0 }
        F[2] = dt; F[7] = dt
        var Q = [Double](repeating: 0, count: 16)
        let a = pow(dt, 3) / 3.0, b = dt * dt / 2.0, d = dt
        for k in 0..<2 {
            Q[k * 4 + k] = a; Q[k * 4 + k + 2] = b; Q[(k + 2) * 4 + k] = b; Q[(k + 2) * 4 + k + 2] = d
        }
        tr.x = Mat.mul(F, tr.x, 4, 4, 1)
        let FP = Mat.mul(F, tr.P, 4, 4, 4)
        let FPF = Mat.mul(FP, Mat.transpose(F, 4, 4), 4, 4, 4)
        tr.P = (0..<16).map { FPF[$0] + q * Q[$0] }
        tr.t = t
        let damp = staticVelocityDamping
        if damp < 1.0 && tr.isStatic && !tr.promoted && !directional(tr, t) {
            let f = pow(damp, dt)
            tr.x[2] *= f; tr.x[3] *= f
            for r in 2..<4 { for c in 0..<4 { tr.P[r * 4 + c] *= f } }
            for r in 0..<4 { for c in 2..<4 { tr.P[r * 4 + c] *= f } }
        }
    }

    /// The innovations of the last `dampingDirectionalS` all point the same way (the item really moves).
    // py: engine/worldtracks/tracks.py:WorldTracks._directional
    func directional(_ tr: WT, _ t: Double) -> Bool {
        let iv = tr.ivs.filter { t - $0.0 <= dampingDirectionalS + 1e-9 }
        guard iv.count >= 3, let f = iv.first, let l = iv.last, l.0 - f.0 >= 0.6 * dampingDirectionalS else { return false }
        let meanNorm = NP.mean(iv.map { hypot($0.1.0, $0.1.1) })
        var sx = 0.0, sy = 0.0
        for e in iv { sx += e.1.0; sy += e.1.1 }  // mean(axis=0): row by row
        let net = hypot(sx / Double(iv.count), sy / Double(iv.count))
        return net >= dampingDirectionalMinM && net >= dampingDirectionalRatio * meanNorm
    }

    /// R plus the pose uncertainty: the heading may have drifted since the track was last updated.
    // py: engine/worldtracks/tracks.py:WorldTracks._Rx
    func Rx(_ tr: WT, _ z: (Double, Double), _ R: [Double], _ t: Double) -> [Double] {
        guard headingSigmaDegPerS > 0, let (origin, _) = ctx else { return R }
        let d = (z.0 - origin.0, z.1 - origin.1)
        let r = hypot(d.0, d.1)
        if r < 1e-6 { return R }
        let ang = radians(headingSigmaDegPerS) * min(max(t - tr.lastSeen, 0.0), poseSigmaMaxS)
        let w = (-d.1 / r, d.0 / r)
        let ow = Self.outer(w)
        let k = pow(r * ang, 2)
        return (0..<4).map { R[$0] + k * ow[$0] }
    }

    static func S(_ tr: WT, _ R: [Double]) -> [Double] { [tr.P[0] + R[0], tr.P[1] + R[1], tr.P[4] + R[2], tr.P[5] + R[3]] }

    // py: engine/worldtracks/tracks.py:WorldTracks._maha
    static func maha(_ tr: WT, _ z: (Double, Double), _ R: [Double]) -> Double {
        let r = (z.0 - tr.x[0], z.1 - tr.x[1])
        guard let s = Mat.solve2(S(tr, R), r) else { return .infinity }
        return r.0 * s.0 + r.1 * s.1
    }

    // py: engine/worldtracks/tracks.py:WorldTracks._update
    static func update(_ tr: WT, _ z: (Double, Double), _ R: [Double]) {
        let Si = Mat.inv2(S(tr, R))
        let P2 = (0..<4).flatMap { [tr.P[$0 * 4], tr.P[$0 * 4 + 1]] }  // P[:, :2]
        let K = Mat.mul(P2, Si, 4, 2, 2)
        let innov = [z.0 - tr.x[0], z.1 - tr.x[1]]
        let Kv = Mat.mul(K, innov, 4, 2, 1)
        tr.x = (0..<4).map { tr.x[$0] + Kv[$0] }
        var IKH = [Double](repeating: 0, count: 16)
        for k in 0..<4 { IKH[k * 5] = 1.0 }
        for r in 0..<4 { for c in 0..<2 { IKH[r * 4 + c] -= K[r * 2 + c] } }
        let a = Mat.mul(Mat.mul(IKH, tr.P, 4, 4, 4), Mat.transpose(IKH, 4, 4), 4, 4, 4)
        let b = Mat.mul(Mat.mul(K, R, 4, 2, 2), Mat.transpose(K, 4, 2), 4, 2, 4)
        tr.P = (0..<16).map { a[$0] + b[$0] }
    }

    // py: engine/worldtracks/tracks.py:WorldTracks._new
    @discardableResult
    func new(_ m: Measurement, _ z: (Double, Double), _ R: [Double], _ t: Double) -> WT {
        let sv = m.isStatic ? initSpeedSigmaStatic : initSpeedSigmaMover
        var P = [Double](repeating: 0, count: 16)
        P[0] = R[0]; P[1] = R[1]; P[4] = R[2]; P[5] = R[3]
        P[10] = sv * sv; P[15] = sv * sv
        let tr = WT(next, m, [z.0, z.1, 0.0, 0.0], P, t)
        tr.lastZ = z
        tracks[next] = tr
        link[m.tid] = next
        next += 1
        return tr
    }

    /// One analysed frame; returns this frame's `worldTracks` rows. `predictOnly` (a non-keyframe): the tracks are
    /// predicted to `t` and reported, nothing is counted as seen or missed.
    // py: engine/worldtracks/tracks.py:WorldTracks.step
    public func step(_ t: Double, _ pose: (Double, Double, Double)?, _ measurements: [Measurement], dBottom: Double = 0.0,
                     hidden: ((Double, Double) -> Bool)? = nil, predictOnly: Bool = false) -> [JSONValue] {
        guard on, let pose else { return [] }
        let (x0, y0, th) = pose
        if let pp = prevPose, let pt = prevT, t - pt > 1e-9 { egoSpeed = hypot(x0 - pp.0, y0 - pp.1) / (t - pt) }
        prevPose = pose; prevT = t
        let M = Self.rot(th)
        let origin = (x0, y0)
        ctx = (origin, M)
        for tr in tracks.values {
            predict(tr, t)
            tr.seenNow = false
            tr.innov = nil
        }
        var expired: [WT] = []
        for tr in dead.values {
            if t - (tr.deadT ?? t) > reviveS {
                dead[tr.id] = nil
                expired.append(tr)
            } else {
                predict(tr, t)
            }
        }
        var zs: [(Measurement, (Double, Double), [Double])] = []
        for m in measurements {
            if skip.contains(m.cls) || extended.contains(m.cls) { continue }
            let z = (origin.0 + (M[0] * m.fwd + M[1] * m.right), origin.1 + (M[2] * m.fwd + M[3] * m.right))
            zs.append((m, z, R(m.fwd, m.right, m.depth, M)))
        }
        var claimed = Set<Int>()
        var pending: [(Measurement, (Double, Double), [Double])] = []
        for (m, z, R) in zs {  // already linked image tracks first
            let tr = link[m.tid].flatMap { tracks[$0] }
            if let tr {
                if Self.maha(tr, z, Rx(tr, z, R, t)) <= gateChi2 {
                    take(tr, m, z, Rx(tr, z, R, t), t)
                    claimed.insert(tr.id)
                } else {  // a jump: a new world track, the old link ends
                    link[m.tid] = nil
                    pending.append((m, z, R))
                }
            } else {
                link[m.tid] = nil
                pending.append((m, z, R))
            }
        }
        let cands = (tracks.values + dead.values).filter { !claimed.contains($0.id) && !$0.seenNow && $0.state != "dropped" }
        var assign: [Int: WT] = [:]
        if reidOneToOne {
            var pairs: [(Double, Int, Int)] = []
            for (i, (m, z, R)) in pending.enumerated() {
                for tr in cands where tr.family == m.family {
                    let d = Self.maha(tr, z, Rx(tr, z, R, t))
                    if d <= gateChi2 { pairs.append((d + (tr.cls == m.cls ? 0.0 : classMismatchCost), i, tr.id)) }
                }
            }
            let sorted = pairs.enumerated().sorted { ($0.element.0, $0.offset) < ($1.element.0, $1.offset) }.map(\.element)
            var usedM = Set<Int>(), usedT = Set<Int>()
            var byId: [Int: WT] = [:]
            for tr in cands { byId[tr.id] = tr }
            for (_, i, wid) in sorted {
                if usedM.contains(i) || usedT.contains(wid) { continue }
                usedM.insert(i); usedT.insert(wid)
                assign[i] = byId[wid]
            }
        } else {
            var taken = Set<Int>()
            for (i, (m, z, R)) in pending.enumerated() {
                var best: WT?, bd = gateChi2
                for tr in cands where !taken.contains(tr.id) && tr.family == m.family {
                    let d = Self.maha(tr, z, Rx(tr, z, R, t))
                    if d <= bd { best = tr; bd = d }
                }
                if let best { assign[i] = best; taken.insert(best.id) }
            }
        }
        for (i, (m, z, R)) in pending.enumerated() {
            if let best = assign[i] {
                if dead.contains(best.id) {  // revived
                    dead[best.id] = nil
                    tracks[best.id] = best
                    best.deadT = nil
                }
                if link[best.tid] == best.id { link[best.tid] = nil }
                link[m.tid] = best.id
                best.tid = m.tid
                best.images.append(m.tid)
                take(best, m, z, Rx(best, z, R, t), t)
                claimed.insert(best.id)
            } else {
                let tr = new(m, z, R, t)
                tr.seenNow = true
                claimed.insert(tr.id)
            }
        }
        // unseen tracks
        var out: [(JSONValue, Double)] = []
        let halfFov = hfov / 2.0 - fovMarginDeg
        var fovLo = -halfFov, fovHi = halfFov
        if let lens { fovLo = lens.bearingDeg(0.0) + fovMarginDeg; fovHi = lens.bearingDeg(1.0) - fovMarginDeg }
        for tr in tracks.values {
            let dx = tr.x[0] - x0, dy = tr.x[1] - y0
            let fwd = M[0] * dx + M[2] * dy, right = M[1] * dx + M[3] * dy  // M.T @ (dx, dy)
            let rng = hypot(fwd, right)
            var drop = rng > maxRangeM || fwd < -behindDropM || Self.posSigma(tr.P) > maxSigmaM
            if predictOnly {
                // no image: a missed observation is not an unseen track
            } else if !tr.seenNow {
                let bearing = rng > 1e-6 ? degrees(atan2(right, fwd)) : 0.0
                let oov = fwd < 0 || (lens == nil ? abs(bearing) > halfFov : !(fovLo <= bearing && bearing <= fovHi))
                    || fwd < dBottom || (hidden?(fwd, right) ?? false)
                if oov {
                    tr.state = "out-of-view"; tr.miss = 0; tr.missT0 = nil
                    drop = drop || t - tr.lastSeen > coastMaxS
                } else {
                    tr.state = "missing"
                    tr.miss += 1
                    if tr.missT0 == nil { tr.missT0 = t }
                    let gone = tr.miss >= missDropFrames && t - (tr.missT0 ?? t) >= missDropS - 1e-9
                    if gone && !drop && reviveS > 0 {  // kept (unseen in the output) for re-identification
                        tracks[tr.id] = nil
                        if link[tr.tid] == tr.id { link[tr.tid] = nil }
                        tr.deadT = t
                        dead[tr.id] = tr
                        continue
                    }
                    drop = drop || gone
                }
            } else {
                tr.state = "seen"; tr.miss = 0; tr.missT0 = nil
            }
            if drop { tr.state = "dropped" }
            out.append(json(tr, t, fwd, right, M))
            if drop {
                tracks[tr.id] = nil
                if link[tr.tid] == tr.id { link[tr.tid] = nil }
            }
        }
        for tr in expired {  // gave up waiting for a re-identification: reported once as dropped
            let dx = tr.x[0] - x0, dy = tr.x[1] - y0
            tr.state = "dropped"
            out.append(json(tr, t, M[0] * dx + M[2] * dy, M[1] * dx + M[3] * dy, M))
        }
        let order = out.enumerated().sorted { ($0.element.1, $0.offset) < ($1.element.1, $1.offset) }
        return order.prefix(maxTracksOut).map(\.element.0)
    }

    /// The world track an image track belongs to, predicted to `t` on its constant velocity.
    // py: engine/worldtracks/tracks.py:WorldTracks.lookup
    public func lookup(_ tid: Int, _ t: Double) -> WorldTrackLookup? {
        guard let wn = link[tid], let tr = tracks[wn] else { return nil }
        let dt = max(0.0, t - tr.t)
        let trusted = tr.seenS >= trustMinS && Self.posSigma(tr.P) <= trustMaxSigmaM
            && Self.velSigma(tr.P) <= trustMaxSpeedSigmaMps && tr.state != "dropped"
        return WorldTrackLookup(x: tr.x[0] + tr.x[2] * dt, y: tr.x[1] + tr.x[3] * dt, vx: tr.x[2], vy: tr.x[3],
                                trusted: trusted, isStatic: tr.isStatic, promoted: tr.promoted)
    }

    /// `trusted_track`: the lookup when trusted, else nil.
    // py: engine/core/types.py:trusted_track
    public func trusted(_ tid: Int, _ t: Double) -> WorldTrackLookup? {
        guard let e = lookup(tid, t), e.trusted else { return nil }
        return e
    }

    // py: engine/worldtracks/tracks.py:WorldTracks._take
    func take(_ tr: WT, _ m: Measurement, _ z: (Double, Double), _ R: [Double], _ t: Double) {
        let iv = (z.0 - tr.x[0], z.1 - tr.x[1])
        tr.innov = hypot(iv.0, iv.1)  // predicted vs measured position (the re-acquisition error after a gap)
        tr.ivs.append((t, iv))
        if tr.ivs.count > 12 { tr.ivs.removeFirst(tr.ivs.count - 12) }
        Self.update(tr, z, R)
        tr.seenS += min(max(t - tr.lastSeen, 0.0), 0.5)
        tr.seenNow = true; tr.lastSeen = t; tr.miss = 0; tr.state = "seen"; tr.missT0 = nil
        tr.cls = m.cls; tr.group = m.group
        tr.lastZ = z
        if let b = m.bboxH, b != 0 { tr.bboxH = b }
        if moverPromoteMps > 0 && m.isStatic && !tr.promoted && hypot(tr.x[2], tr.x[3]) > moverPromoteMps {
            tr.promT0 = tr.promT0 ?? t
            if t - (tr.promT0 ?? t) >= moverPromoteS { tr.promoted = true }
        } else if !tr.promoted {
            tr.promT0 = nil
        }
        tr.isStatic = m.isStatic && !tr.promoted
        tr.tid = m.tid
        if !tr.images.contains(m.tid) { tr.images.append(m.tid) }
    }

    /// One output row; the second value is the sort key (rounded fwd^2 + right^2).
    // py: engine/worldtracks/tracks.py:WorldTracks._json
    func json(_ tr: WT, _ t: Double, _ fwd: Double, _ right: Double, _ M: [Double]) -> (JSONValue, Double) {
        let ve0 = M[0] * tr.x[2] + M[2] * tr.x[3], ve1 = M[1] * tr.x[2] + M[3] * tr.x[3]  // M.T @ v
        let vf = ve0 - egoSpeed, vr = ve1
        let speed = hypot(tr.x[2], tr.x[3])
        let vv = vf * vf + vr * vr
        let ts = vv < 1e-9 ? 0.0 : min(max(-(fwd * vf + right * vr) / vv, 0.0), horizonS)
        let cpa = hypot(fwd + vf * ts, right + vr * ts)
        let onC = cpa <= half && ts > 0
        var ttc: Double?
        if onC, let a = Self.interval(0.0, horizonS, fwd, vf, -itemRadiusM, itemRadiusM),
           let b = Self.interval(a.0, a.1, right, vr, -half, half) {
            ttc = b.0
        }
        let relH: Double? = sqrt(vv) < 0.05 ? nil : degrees(atan2(vr, vf))
        let head: Double? = speed < 0.05 ? nil : degrees(atan2(tr.x[2], tr.x[3]))
        func r2(_ v: Double?) -> JSONValue { v.map { jnum(pyRound($0, 2)) } ?? .null }
        let sig = Self.posSigma(tr.P), vsig = Self.velSigma(tr.P)
        let trusted = tr.seenS >= trustMinS && sig <= trustMaxSigmaM && vsig <= trustMaxSpeedSigmaMps && tr.state != "dropped"
        let rf = pyRound(fwd, 2), rr = pyRound(right, 2)
        let row = jobj([
            ("id", .string("W\(tr.id)")), ("class", .string(tr.cls)), ("family", .string(tr.family)),
            ("group", .string(tr.group)), ("staticLike", .bool(tr.isStatic)), ("state", .string(tr.state)),
            ("imageTracks", .array(tr.images.map { jint($0) })), ("trackId", tr.seenNow ? jint(tr.tid) : .null),
            ("x", r2(tr.x[0])), ("y", r2(tr.x[1])), ("vx", r2(tr.x[2])), ("vy", r2(tr.x[3])),
            ("fwd", jnum(rf)), ("right", jnum(rr)), ("speedMps", r2(speed)),
            ("headingDeg", head.map { jnum(pyRound($0, 1)) } ?? .null),
            ("relHeadingDeg", relH.map { jnum(pyRound($0, 1)) } ?? .null),
            ("sigmaM", r2(sig)), ("cpaM", r2(cpa)), ("cpaS", r2(ts)), ("onCourse", .bool(onC)), ("ttcS", r2(ttc)),
            ("innovM", r2(tr.innov)), ("trusted", .bool(trusted)), ("speedSigmaMps", r2(vsig)), ("seenS", r2(tr.seenS)),
            ("promoted", .bool(tr.promoted)), ("age", r2(t - tr.t0)),
            ("unseenS", r2(tr.seenNow ? 0.0 : t - tr.lastSeen)),
        ])
        return (row, rf * rf + rr * rr)
    }
}
