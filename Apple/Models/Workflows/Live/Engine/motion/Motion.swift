//
//  Motion.swift
//  HackEye
//
//  engine/motion/own.py (`OwnMotion`: the dead-reckoned world plane of the movers), engine/motion/trust.py
//  (`MoverTrust`), engine/motion/approach.py (`RobustMover`), engine/motion/state.py (`robust_speed`) and
//  engine/tracking/hold.py:mode_on. HKA26.2 X4 ports what the tracking and ego stages read; the per-item fits and
//  verdicts come with `motion_roles`.
//

import Foundation

/// A config switch: true / false, or "mobile" / "auto" = on for a mobile rig only.
// py: engine/tracking/hold.py:mode_on
public nonisolated func modeOn(_ value: JSONValue, _ mobile: Bool) -> Bool {
    if let s = value.string { return mobile && ["mobile", "auto", "on", "true"].contains(s.lowercased()) }
    return value.truthy
}

/// Median of the pairwise slopes of pairs at least `minDt` apart; nil without such a pair.
// py: engine/motion/trust.py:theil_sen
nonisolated func theilSen(_ ts: [Double], _ ys: [Double], minDt: Double = 0.25) -> Double? {
    var sl: [Double] = []
    for i in 0..<ts.count {
        for j in (i + 1)..<max(ts.count, i + 1) where ts[j] - ts[i] >= minDt { sl.append((ys[j] - ys[i]) / (ts[j] - ts[i])) }
    }
    return sl.isEmpty ? nil : NP.median(sl)
}

/// Closing speed you can trust (v26.5.9, `motion.trust`).
// py: engine/motion/trust.py:MoverTrust
public nonisolated final class MoverTrust: @unchecked Sendable {
    public let on: Bool
    public let cfg: JSONValue
    let minAge: Double, win: Double
    let minPts: Int
    var jumpMps: [String: Double] = [:]
    let jumpDefault: Double, jumpFloor: Double, jumpFrac: Double, minAlong: Double, loomTol: Double, look: Double, hold: Double
    var okT: [Int: Double] = [:]
    var broken: [Int: Double] = [:]
    let strict: Bool
    let keepS: Double
    var hist: [Int: [(Double, Double, Double?)]] = [:]
    var last: [Int: Double] = [:]
    /// New track id -> the track it continues (set by the tracking stage).
    public var parents: [Int: Int] = [:]

    public init(_ cfg: JSONValue, mobile: Bool = false) {
        on = modeOn(cfg["enabled"].isNull ? .bool(false) : cfg["enabled"], mobile)
        self.cfg = cfg
        minAge = cfg["minAgeS"].double ?? 1.0
        win = cfg["windowS"].double ?? 1.0
        minPts = cfg["minPoints"].int ?? 3  // v26.6.11: a floor of 3 (the Swift default follows the config)
        if case .object(let o) = cfg["jumpMps"] {
            for k in o.keys { jumpMps[k] = o[k]?.double }
        } else {
            jumpMps = ["person": 5.0, "rider": 10.0, "vehicle": 25.0]
        }
        jumpDefault = cfg["jumpDefaultMps"].double ?? 8.0
        jumpFloor = cfg["jumpFloorM"].double ?? 1.0
        jumpFrac = cfg["jumpFrac"].double ?? 0.2
        minAlong = cfg["minAlongMps"].double ?? 0.2
        loomTol = cfg["loomTol"].double ?? 0.06
        look = cfg["maxLookS"].double ?? 1.6
        hold = cfg["holdS"].double ?? 1.0
        strict = cfg["strict"].bool ?? false
        keepS = max(cfg["keepS"].double ?? 3.0, look + 0.5)
    }

    /// One keyframe sample of a mover item.
    // py: engine/motion/trust.py:MoverTrust.observe
    public func observe(_ it: Item, _ t: Double) {
        if !on || it.coasting || it.ghost || !it.held.isEmpty { return }
        let tid = it.trackId
        var h = hist[tid] ?? []
        if let p = parents[tid], h.isEmpty, let ph = hist[p] { h += ph }
        if it.jumped { h.removeAll(); broken[tid] = t }
        if let l = h.last {
            let dt = max(t - l.0, 1e-6)
            let lim = (jumpMps[it.className] ?? jumpDefault) * dt + max(jumpFloor, jumpFrac * min(it.distanceM, l.1))
            if abs(it.distanceM - l.1) > lim { h.removeAll(); broken[tid] = t }
        }
        let hh: Double? = it.clipped ? nil : max(it.bbox[3] - it.bbox[1], 1e-6)
        h.append((t, it.distanceM, hh))
        hist[tid] = h.filter { $0.0 >= t - keepS - 1e-9 }
        last[tid] = t
        if hist.count > 300 {
            for (o, lt) in last where t - lt > 5.0 { hist[o] = nil; last[o] = nil; parents[o] = nil }
        }
    }

    /// (robust closing m/s, ln-height rate 1/s or nil, median distance) over the last window.
    // py: engine/motion/trust.py:MoverTrust.measure
    public func measure(_ tid: Int, _ t: Double) -> (Double, Double?, Double)? {
        guard let h = hist[tid], let l = h.last, l.0 == t else { return nil }
        var pts = h.filter { $0.0 >= t - win - 1e-9 }
        if pts.count < minPts || pts[pts.count - 1].0 - pts[0].0 < 0.8 * win - 1e-9 {
            pts = h.filter { $0.0 >= t - look - 1e-9 }
            while pts.count > minPts && pts[1].0 <= t - 0.8 * win + 1e-9 { pts.removeFirst() }
            if pts.count < minPts || pts[pts.count - 1].0 - pts[0].0 < 0.8 * win - 1e-9 { return nil }
        }
        guard let sl = theilSen(pts.map(\.0), pts.map(\.1)) else { return nil }
        let hp = pts.filter { $0.2 != nil }
        var lr: Double?
        if hp.count >= minPts && hp[hp.count - 1].0 - hp[0].0 >= 0.6 * win {
            lr = theilSen(hp.map(\.0), hp.map { log($0.2 ?? 1) })
        }
        return (-sl, lr, NP.median(pts.map(\.1)))
    }

    /// (ok, reason) for the motion words of the item.
    // py: engine/motion/trust.py:MoverTrust.trusted
    public func trusted(_ it: Item, _ t: Double, _ firstT: Double, _ u: Double?) -> (Bool, String) {
        let (ok, why) = trustedRaw(it, t, firstT, u)
        let tid = it.trackId
        if ok {
            okT[tid] = t
        } else if (why == "age" || why == "window") && !strict {
            return (true, "young")
        } else if (why == "window" || why == "jump") && t - (okT[tid] ?? -.infinity) <= hold + 1e-9 {
            return (true, "held")
        }
        return (ok, why)
    }

    // py: engine/motion/trust.py:MoverTrust._trusted
    func trustedRaw(_ it: Item, _ t: Double, _ firstT: Double, _ u: Double?) -> (Bool, String) {
        if t - (broken[it.trackId] ?? -.infinity) < win + 1e-9 { return (false, "jump") }
        if t - firstT < minAge - 1e-9 { return (false, "age") }
        guard let (closing, lrate, dMid) = measure(it.trackId, t) else { return (false, "window") }
        let ego = u ?? 0.0
        let along = closing - ego
        if it.approaching && along < minAlong { return (false, "slope") }
        if it.receding && along > -minAlong { return (false, "slope") }
        if let lrate, dMid > 0.5, it.approaching || it.receding {
            let excess = lrate - ego / dMid
            if it.approaching && excess < -loomTol { return (false, "loom") }
            if it.receding && excess > loomTol { return (false, "loom") }
        }
        if !(it.approaching || it.receding) && !closing.isFinite { return (false, "window") }
        return (true, "ok")
    }
}

/// Approach / receding that survives track churn (v26.5.11, `motion.robust`).
// py: engine/motion/approach.py:RobustMover
public nonisolated final class RobustMover: @unchecked Sendable {
    struct State {
        var kind = "", run = 0, kindRun = "", tOk = -Double.infinity
        var closing: Double?, dNow: Double?, lat: Double?
        var miss = 0
        /// v26.6.11: when the current verdict run started / when the verdict was first missing.
        var runT0: Double?, missT0: Double?
    }
    struct Fit { var closing, appShare, recShare, sigma, span, excess, dNow, lat: Double }

    public let on: Bool
    public let cfg: JSONValue
    let win: Double, minPts: Int, minSpan: Double, recedeSpan: Double, keep: Double, minAlong: Double
    let recedeMps: Double, sigmaCap: Double, agree: Double
    var maxMps: [String: Double] = [:]
    let loomTol: Double, confirmS: Double, missResetS: Double, fitSpanS: Double, hold: Double
    var hist: [Int: [(Double, Double, Double?, Double)]] = [:]
    var last: [Int: Double] = [:]
    /// A fragment's track id -> the track it continues (set by the tracking stage).
    public var parents: [Int: Int] = [:]
    var state: [Int: State] = [:]

    public init(_ cfg: JSONValue, mobile: Bool = false) {
        on = modeOn(cfg["enabled"].isNull ? .bool(false) : cfg["enabled"], mobile)
        self.cfg = cfg
        win = cfg["windowS"].double ?? 1.5
        minPts = cfg["minPoints"].int ?? 3  // v26.6.11: the Swift defaults follow the config
        minSpan = cfg["minSpanS"].double ?? 1.0
        fitSpanS = cfg["fitSpanS"].double ?? 1.2  // the window must span this much before it is fitted
        recedeSpan = cfg["confirmMovingS"].double ?? 0.8
        keep = cfg["keepS"].double ?? 3.0
        minAlong = cfg["minAlongMps"].double ?? 0.5
        recedeMps = cfg["recedeMps"].double ?? 0.3
        sigmaCap = cfg["sigmaCapMps"].double ?? 1.0
        agree = cfg["agree"].double ?? 0.6
        if case .object(let o) = cfg["maxMps"] {
            for k in o.keys { maxMps[k] = o[k]?.double }
        } else {
            maxMps = ["person": 10.0, "rider": 16.0, "vehicle": 30.0]
        }
        loomTol = cfg["loomTol"].double ?? 0.12
        confirmS = cfg["confirmS"].double ?? 0.6  // seconds a verdict must hold (was `confirmFrames`)
        missResetS = cfg["missResetS"].double ?? 0.3  // no verdict for this long restarts the confirmation
        hold = cfg["holdS"].double ?? 0.8
    }

    /// One keyframe sample of a mover item (before `verdict`).
    // py: engine/motion/approach.py:RobustMover.observe
    public func observe(_ it: Item, _ t: Double) {
        if !on || it.coasting || it.ghost || !it.held.isEmpty { return }
        let tid = it.trackId
        var h: [(Double, Double, Double?, Double)]
        if let e = hist[tid] {
            h = e
        } else {
            let p = parents[tid]
            h = p.flatMap { hist[$0] } ?? []
            if let p, let ps = state[p] { state[tid] = ps }
        }
        hist[tid] = h
        if let l = h.last, l.0 >= t - 1e-9 { return }
        let hh: Double? = it.clipped ? nil : max(it.bbox[3] - it.bbox[1], 1e-6)
        h.append((t, it.distanceM, hh, it.lateralM))
        hist[tid] = h.filter { $0.0 >= t - keep - 1e-9 }
        last[tid] = t
        if hist.count > 300 {
            for (o, lt) in last where t - lt > 5.0 { hist[o] = nil; last[o] = nil; parents[o] = nil; state[o] = nil }
        }
    }

    // py: engine/motion/approach.py:RobustMover.fit
    func fit(_ tid: Int, _ t: Double, _ u: Double) -> Fit? {
        guard let h = hist[tid], let l = h.last, abs(l.0 - t) <= 1e-6 else { return nil }
        let pts = h.filter { $0.0 >= t - win - 1e-9 }
        if pts.count < minPts || pts[pts.count - 1].0 - pts[0].0 < max(min(minSpan, recedeSpan), fitSpanS) - 1e-9 { return nil }
        let ts = pts.map(\.0), ds = pts.map(\.1)
        var sl: [Double] = []
        for i in 0..<ts.count { for j in (i + 1)..<max(ts.count, i + 1) where ts[j] - ts[i] >= 0.3 { sl.append((ds[j] - ds[i]) / (ts[j] - ts[i])) } }
        if sl.isEmpty { return nil }
        let closing = -NP.median(sl)
        let icpt = NP.median(ts.indices.map { ds[$0] + closing * ts[$0] })
        let r = ts.indices.map { ds[$0] - (icpt - closing * ts[$0]) }
        let mr = NP.median(r)
        let scale = max(1.4826 * NP.median(r.map { abs($0 - mr) }), 0.3)
        let mt = NP.mean(ts)
        let sxx = NP.pairwiseSum(ts.map { ($0 - mt) * ($0 - mt) }[...])
        let sigma = sxx > 0 ? scale / sqrt(sxx) : .infinity
        let dMid = NP.median(ds)
        let hp = pts.filter { $0.2 != nil }
        var excess = Double.nan
        if hp.count >= minPts && hp[hp.count - 1].0 - hp[0].0 >= 0.6 * win && dMid > 0.5,
           let lr = theilSen(hp.map(\.0), hp.map { log($0.2 ?? 1) }) {
            excess = lr - u / dMid
        }
        let n = Double(sl.count)
        return Fit(closing: closing, appShare: Double(sl.filter { -$0 - u >= minAlong }.count) / n,
                   recShare: Double(sl.filter { -$0 <= -recedeMps }.count) / n, sigma: sigma, span: ts[ts.count - 1] - ts[0],
                   excess: excess, dNow: icpt - closing * t, lat: NP.median(pts.map(\.3)))
    }

    /// ("approach" | "recede" | "", robust closing, fitted distance now, median lateral) of this track now.
    // py: engine/motion/approach.py:RobustMover.verdict
    public func verdict(_ tid: Int, _ t: Double, _ u: Double?, _ cls: String = "person") -> (String, Double?, Double?, Double?) {
        var st = state[tid] ?? State()
        defer { state[tid] = st }
        guard let u, let h = hist[tid], let l = h.last, abs(l.0 - t) <= 1e-6 else {
            return !st.kind.isEmpty && u != nil ? (st.kind, st.closing, st.dNow, st.lat) : ("", nil, nil, nil)
        }
        var cur = ""
        if let f = fit(tid, t, u) {
            let c = f.closing, ex = f.excess
            if abs(c) > (maxMps[cls] ?? 8.0) {
            } else if c - u >= minAlong && f.span >= minSpan - 1e-9 && f.appShare >= agree && !(!ex.isNaN && ex < -loomTol) {
                cur = "approach"
            } else if c <= -max(recedeMps, min(f.sigma, sigmaCap)) && f.span >= recedeSpan - 1e-9 && f.recShare >= agree
                        && !(!ex.isNaN && ex > loomTol) {
                cur = "recede"
            }
            st.closing = c; st.dNow = f.dNow; st.lat = f.lat
            if cur.isEmpty {
                if st.kind == "approach" && c - u < -0.3 { st.kind = "" }
                if st.kind == "recede" && c > -0.5 * recedeMps { st.kind = "" }
            }
        }
        if !cur.isEmpty && !st.kind.isEmpty && cur != st.kind { st.kind = "" }
        if !cur.isEmpty {
            if st.kindRun != cur { st.runT0 = t }
            st.run = st.kindRun == cur ? st.run + 1 : 1
            st.kindRun = cur
            if t - st.runT0! >= confirmS - 1e-9 { st.kind = cur; st.tOk = t }
            st.miss = 0; st.missT0 = nil
        } else {
            st.miss += 1
            st.missT0 = st.missT0 ?? t
            if t - st.missT0! >= missResetS - 1e-9 { st.run = 0; st.kindRun = ""; st.runT0 = nil }  // a gap does not restart the confirmation
        }
        if !st.kind.isEmpty && t - st.tOk > hold + 1e-9 && cur != st.kind { st.kind = "" }
        return !st.kind.isEmpty ? (st.kind, st.closing, st.dNow, st.lat) : ("", nil, nil, nil)
    }
}

/// The own ground velocity of a mover from its own positions on the dead-reckoned world plane.
// py: engine/motion/own.py:OwnMotion
public nonisolated final class OwnMotion: @unchecked Sendable {
    public let on: Bool
    public let cfg: JSONValue
    public let win: Double, minPts: Int, minSpan: Double, linkM: Double, linkS: Double, floor: Double
    public var hist = OrderedMap<Int, [(Double, Double, Double)]>()
    public var last: [Int: Double] = [:]
    public var x = 0.0, y = 0.0
    public var theta: Double?
    public var known = false
    var cache: [Int: (Double, Double, Double)?] = [:]
    public var trust: MoverTrust
    public var robust: RobustMover

    public init(_ cfg: JSONValue) {
        on = cfg["enabled"].bool ?? false
        self.cfg = cfg
        win = cfg["windowS"].double ?? 1.2
        minPts = cfg["minPoints"].int ?? 3  // v26.6.11: a floor of 3; the time rule below carries the rest
        minSpan = cfg["minSpanS"].double ?? 0.8
        linkM = cfg["linkM"].double ?? 1.5
        linkS = cfg["linkS"].double ?? 0.7
        floor = cfg["scatterFloorM"].double ?? 0.12
        trust = MoverTrust(cfg.section("trust"), mobile: false)
        robust = RobustMover(cfg.section("robust"), mobile: false)
    }

    /// The trust rules are on for a mobile rig only when `motion.trust.enabled` is "mobile".
    // py: engine/motion/own.py:OwnMotion.set_rig
    public func setRig(_ mobile: Bool) {
        trust = MoverTrust(cfg.section("trust"), mobile: mobile)
        robust = RobustMover(cfg.section("robust"), mobile: mobile)
    }

    /// Our pose of this frame; `known` false when the speed or the heading is unknown.
    // py: engine/motion/own.py:OwnMotion.advance
    public func advance(_ t: Double, _ dt: Double, _ speed: Double?, _ heading: Double?) {
        cache.removeAll()
        guard let heading else { theta = nil; known = false; return }
        if let speed {
            let mid = theta.map { 0.5 * ($0 + heading) } ?? heading
            x += speed * dt * sin(radians(mid))
            y += speed * dt * cos(radians(mid))
        }
        theta = heading
        known = speed != nil
    }

    // py: engine/motion/own.py:OwnMotion._world
    func world(_ it: Item) -> (Double, Double) {
        let th = radians(theta ?? 0.0)
        return (x + sin(th) * it.distanceM + cos(th) * it.lateralM, y + cos(th) * it.distanceM - sin(th) * it.lateralM)
    }

    // py: engine/motion/own.py:OwnMotion.observe
    public func observe(_ it: Item, _ t: Double) {
        trust.observe(it, t)
        robust.observe(it, t)
        if !known || (it.clipped && !it.fromDepth) || it.jumped { return }
        let tid = it.trackId
        let (wx, wy) = world(it)
        var h: [(Double, Double, Double)]
        if let e = hist[tid] {
            h = e
        } else {  // a new track: the fragment of a mover lost a moment ago continues its history
            var best: Int?, bestD = linkM
            for (oid, oh) in hist.items where oid != tid && t - (last[oid] ?? -.infinity) <= linkS && !oh.isEmpty {
                let d = hypot(oh[oh.count - 1].1 - wx, oh[oh.count - 1].2 - wy)
                if d <= bestD { best = oid; bestD = d }
            }
            h = best.flatMap { hist[$0] } ?? []
        }
        h.append((t, wx, wy))
        hist[tid] = h.filter { $0.0 >= t - win - 1e-9 }
        last[tid] = t
        if hist.count > 300 {
            for (o, lt) in last where t - lt > 5.0 { hist[o] = nil; last[o] = nil }
        }
    }

    /// (forward m/s, right m/s, sigma m/s) in our frame now, or nil.
    // py: engine/motion/own.py:OwnMotion.estimate
    public func estimate(_ tid: Int, _ t: Double) -> (Double, Double, Double)? {
        guard let h = hist[tid], let l = h.last, let theta, l.0 == t, h.count >= minPts, l.0 - h[0].0 >= minSpan - 1e-9 else { return nil }
        if let c = cache[tid] { return c }
        let ts = h.map(\.0)
        let mt = NP.mean(ts)
        let sxx = NP.pairwiseSum(ts.map { ($0 - mt) * ($0 - mt) }[...])
        var v: [Double] = []
        var sg = 0.0
        for k in 1...2 {
            let xs = h.map { k == 1 ? $0.1 : $0.2 }
            guard let s_ = theilSen(ts, xs), sxx > 0 else { cache[tid] = .some(nil); return nil }
            let icpt = NP.median(ts.indices.map { xs[$0] - s_ * ts[$0] })
            let r = ts.indices.map { xs[$0] - (s_ * ts[$0] + icpt) }
            let mr = NP.median(r)
            let scale = max(1.4826 * NP.median(r.map { abs($0 - mr) }), floor)
            v.append(s_)
            sg = max(sg, scale / sqrt(sxx))
        }
        let th = radians(theta)
        let out = (v[0] * sin(th) + v[1] * cos(th), v[0] * cos(th) - v[1] * sin(th), sg)
        cache[tid] = out
        return out
    }

    /// Set the item's own velocity and, when usable, the motion words, the side it comes from and the near-pass flag.
    // py: engine/motion/own.py:OwnMotion.classify
    public func classify(_ it: Item, _ t: Double, _ u: Double?, _ words: Bool = true) {
        let c = cfg
        guard let (vf, vr, sg) = estimate(it.trackId, t) else { return }
        it.own = [pyRound(vf, 3), pyRound(vr, 3), pyRound(sg, 3)]
        let vehicle = it.className == "vehicle"
        if sg > (c["sigmaMaxMps"].double ?? 0.5) {
            if it.fast && words { it.moving = nil; it.approaching = false; it.receding = false; it.ownOk = true }
            return
        }
        it.ownOk = true
        if let u { it.ownClosing = u - vf }
        if !words { return }
        let mins = c["minSpeedMps"]
        let vmin = mins[vehicle ? "vehicle" : "person"].double ?? (vehicle ? 0.8 : 0.4)
        let speed = hypot(vf, vr)
        let rng = max(hypot(it.distanceM, it.lateralM), 1e-6)
        let toward = -(it.distanceM * vf + it.lateralM * vr) / rng
        if speed >= vmin && speed >= (c["sigmaK"].double ?? 1.0) * sg {
            it.moving = !it.fast ? true : (it.moving == true ? true : it.moving)
            it.approaching = toward >= 0.7 * vmin && (!it.fast || it.approaching)
            it.receding = toward <= -0.7 * vmin && (!it.fast || it.receding)
            if abs(vr) >= (c["sideMps"].double ?? 0.5) && vr * it.lateralM < 0.0 { it.fromSide = it.lateralM > 0 ? "right" : "left" }
            if it.approaching, let u, u - vf >= (c["nearPassMinClosingMps"].double ?? 0.3) {
                let tPass = it.distanceM / (u - vf)
                it.nearPass = tPass <= (c["nearPassS"].double ?? 4.0) && abs(it.lateralM + vr * tPass) <= (c["nearPassM"].double ?? 1.3)
            }
        } else {
            it.approaching = false; it.receding = false
            if vehicle {
                it.moving = false
            } else if speed < (c["standingMps"].double ?? 0.3) {
                it.moving = false
            }
        }
    }

    /// A mover keeps its motion claim only when `MoverTrust.trusted` agrees; returns the reason it was withdrawn.
    // py: engine/motion/own.py:OwnMotion.vet
    @discardableResult
    public func vet(_ it: Item, _ t: Double, _ firstT: Double, _ u: Double?) -> String {
        if !trust.on || it.group != "moving" || it.coasting || it.ghost || !it.held.isEmpty { return "" }
        if it.moving != true && !it.approaching && !it.receding { return "" }
        let (ok, why) = trust.trusted(it, t, firstT, u)
        if ok { return "" }
        it.approaching = false; it.receding = false; it.nearPass = false
        it.fromSide = ""
        if it.fast { it.moving = nil }
        it.closing = nil
        return why
    }

    /// The robust verdict of `RobustMover` on a mover replaces the motion claim of the frame.
    // py: engine/motion/own.py:OwnMotion.robust_apply
    @discardableResult
    public func robustApply(_ it: Item, _ t: Double, _ u: Double?) -> String {
        if !robust.on || it.group != "moving" || it.coasting || it.ghost || !it.held.isEmpty { return "" }
        var (kind, c, dNow, lat) = robust.verdict(it.trackId, t, u, it.className)
        if !it.people || (kind == "approach" && it.fast) { kind = "" }
        it.robust = kind
        it.robustM = kind.isEmpty ? nil : dNow
        it.robustLat = kind.isEmpty ? nil : lat
        if kind == "approach" {
            it.moving = true; it.approaching = true; it.receding = false; it.closing = c
        } else if kind == "recede" {
            it.moving = true; it.approaching = false; it.receding = true; it.nearPass = false; it.closing = c
        }
        return kind
    }

    /// A rider / vehicle is not spoken while new and of unknown motion, nor once measured moving away.
    // py: engine/motion/own.py:OwnMotion.quiet
    @discardableResult
    public func quiet(_ it: Item, _ t: Double, _ firstT: Double) -> String {
        let tr = trust
        if it.robust == "recede" && it.role == "danger" { it.speak = false; return "robust" }
        if !tr.on || it.group != "moving" || !it.fast || it.role != "danger" || it.coasting || it.ghost { return "" }
        let c = tr.cfg
        if it.moving == nil && t - firstT < (c["holdFastS"].double ?? tr.minAge) - 1e-9 && it.steps > (c["holdMinSteps"].double ?? 3.0) {
            it.speak = false
            return "young"
        }
        if it.receding && it.moving == true {
            let m = tr.measure(it.trackId, t)
            if m == nil || (m?.0 ?? 0) <= -(c["passedMps"].double ?? 1.0) { it.speak = false; return "passed" }
        }
        if it.ownOk, let own = it.own, let oc = it.ownClosing, oc <= -max(c["passedOwnMps"].double ?? 0.3, own[2]) {
            it.speak = false
            return "away"
        }
        return ""
    }
}

public nonisolated enum MotionState {
    /// Median of the cadence-based speed over the last `windowS` (`hist` updated in place).
    // py: engine/motion/state.py:robust_speed
    public static func robustSpeed(_ hist: inout [(Double, Double)], _ t: Double, _ speed: Double, _ windowS: Double) -> Double {
        hist.append((t, speed))
        let kept = hist.filter { $0.0 >= t - windowS - 1e-9 }
        hist = kept.isEmpty ? [hist[hist.count - 1]] : kept
        return NP.median(hist.map(\.1))
    }

    /// Motion state of a mover from its smoothed own speed along the line of sight, with hysteresis.
    // py: engine/motion/state.py:motion_state
    public static func motionState(_ tr: Track, _ t: Double, _ along: Double, _ side: Double, _ cross: Double?,
                                   _ roles: JSONValue, vehicle: Bool = false) -> String? {
        let prev = tr.mstate
        var enter = roles["approachingMps"].double ?? 0.4, leave = roles["motionLeaveMps"].double ?? 0.3
        if vehicle, let v = roles["vehicleApproachingMps"].double {
            enter = v
            leave = 0.7 * enter
        }
        let stillMax = roles["standingMps"].double ?? 0.3, hold = roles["standingHoldSeconds"].double ?? 1.0
        let crossMax = roles["standingMaxCrossMps"].double ?? 0.6
        let sideways = cross.map { abs($0) >= crossMax } ?? false
        if side != 0.0 { tr.stillT0 = nil; return "side" }
        if along >= enter || (prev == "approach" && along >= leave) { tr.stillT0 = nil; return "approach" }
        if along <= -enter || (prev == "recede" && along <= -leave) { tr.stillT0 = nil; return "recede" }
        if sideways || abs(along) >= (prev == "still" ? enter : stillMax) { tr.stillT0 = nil; return nil }
        if tr.stillT0 == nil { tr.stillT0 = t }
        return prev == "still" || t - (tr.stillT0 ?? t) >= hold - 1e-9 ? "still" : nil
    }
}

// MARK: - ego, gait

/// The smoothed walking speed and the sustained path-change detector.
// py: engine/egostate/ego.py:Ego
public nonisolated final class Ego: @unchecked Sendable {
    public var speed: Double?
    public var speedT = -Double.infinity
    public var cadence: Double?
    public var heading: Double?
    public var refHeading: Double?
    public var exceedSince: Double?

    public init() {}

    // py: engine/egostate/ego.py:Ego.update_speed
    public func updateSpeed(_ closings: [Double], _ t: Double, _ cfg: JSONValue, dt: Double = 0.0, refS: Double = 0.0) {
        if closings.count >= (cfg["speedMinTracks"].int ?? 1) {
            let v = NP.median(closings)
            let a = Clock.emaWeight(cfg["speedEma"].double ?? 0.3, dt, refS)  // v26.6.11: `speedEma` is the weight per reference interval
            speed = speed.map { (1 - a) * $0 + a * v } ?? v
            speedT = t
        } else if speed != nil && t - speedT > 5.0 {
            speed = nil  // stale
        }
    }

    /// True when the heading has stayed more than headingDeg off the slow reference for sustainSeconds.
    // py: engine/egostate/ego.py:Ego.update_heading
    public func updateHeading(_ heading: Double?, _ t: Double, _ cfg: JSONValue, _ dt: Double) -> Bool {
        self.heading = heading
        guard let heading else { return false }
        var ref = refHeading ?? heading
        ref += (heading - ref) * min(1.0, dt / (cfg["referenceTauSeconds"].double ?? 1))
        refHeading = ref
        if abs(heading - ref) <= (cfg["headingDeg"].double ?? 0) {
            exceedSince = nil
            return false
        }
        if exceedSince == nil { exceedSince = t }
        if t - exceedSince! >= (cfg["sustainSeconds"].double ?? 0) {
            refHeading = heading
            exceedSince = nil
            return true
        }
        return false
    }
}

/// Gait calibration of the metric scale: k = median(cadence) x step / median(raw ego speed).
// py: engine/gait/scale.py:Scale
public nonisolated final class GaitScale: @unchecked Sendable {
    public let windowS: Double, minSamples: Int, tauMinS: Double, tauS: Double
    public var ageS = 0.0
    public let lo: Double, hi: Double
    public let minRaw: Double
    public let priorStepM: Double
    public var samples: [(Double, Double, Double)] = []
    public var k: Double?
    public var applied = 1.0
    public let maxRate: Double
    public var fromGait = false

    public init(_ cfg: JSONValue, priorStepM: Double) {
        windowS = cfg["calibrationWindowSeconds"].double ?? 20.0
        minSamples = cfg["calibrationMinSamples"].int ?? 18
        tauMinS = cfg["calibrationEmaMinSeconds"].double ?? 3.0
        tauS = cfg["calibrationEmaSeconds"].double ?? 40.0
        let r = cfg["scaleRange"].doubles ?? [0.5, 4.0]
        (lo, hi) = (r[0], r[1])
        minRaw = cfg["calibrationMinRawSpeed"].double ?? 0.2
        self.priorStepM = priorStepM
        maxRate = cfg["scaleMaxChangePerSecond"].double ?? 0.25
        if cfg["scalePrior"].truthy, let p = cfg["scalePrior"].double {
            k = p; applied = p
            ageS = cfg["scalePriorSeconds"].double ?? 30.0
        }
    }

    // py: engine/gait/scale.py:Scale.update
    public func update(_ t: Double, _ cadence: Double?, _ rawSpeed: Double?, _ dt: Double) {
        if let c = cadence, c > 0, let v = rawSpeed, v > 0 { samples.append((t, c, v)) }
        samples = samples.filter { $0.0 >= t - windowS - 1e-9 }
        estimate(dt)
        if let k, applied != k {
            let lim = maxRate * max(dt, 0.0)
            applied = exp(log(applied) + max(-lim, min(lim, log(k) - log(applied))))
        }
    }

    // py: engine/gait/scale.py:Scale._estimate
    func estimate(_ dt: Double) {
        if samples.count < minSamples { return }
        let v = NP.median(samples.map(\.2))
        if v < minRaw { return }
        let kInst = min(hi, max(lo, NP.median(samples.map(\.1)) * priorStepM / v))
        if let k0 = k {
            fromGait = true
            ageS += max(dt, 0.0)
            let tau = min(tauS, max(tauMinS, ageS))
            let a = 1.0 - exp(-max(dt, 0.0) / tau)
            k = exp(log(k0) + a * (log(kInst) - log(k0)))
        } else {
            k = kInst
            fromGait = true
        }
    }

    // py: engine/gait/scale.py:Scale.value
    public var value: Double { applied }
}

// MARK: - roles predicates

public nonisolated enum RolePredicates {
    /// Can this item tell us our own speed? A static pole-like item with a closing.
    // py: engine/roles/roles.py:speed_witness
    public static func speedWitness(_ it: Item) -> Bool { it.closingRaw != nil && poleLike(it) }

    /// Static, tall and thin, not clipped, not running along the path.
    // py: engine/roles/roles.py:pole_like
    public static func poleLike(_ it: Item) -> Bool {
        if it.group != "static" || it.clipped || it.alongPath || it.lanePart { return false }
        let w = it.bbox[2] - it.bbox[0], h = it.bbox[3] - it.bbox[1]
        return h >= CoreTypes.pointAspect * w
    }

    /// A static thin-class item that is tall and narrow and not cut by the bottom edge.
    // py: engine/roles/roles.py:is_tall_thin
    public static func isTallThin(_ it: Item) -> Bool {
        if it.group != "static" || !it.thin || it.clipped || it.lanePart { return false }
        let w = it.bbox[2] - it.bbox[0], h = it.bbox[3] - it.bbox[1]
        return h >= CoreTypes.pointAspect * w
    }

    /// Static things, and vehicles of unknown or measured-stationary motion; people / riders / animals are movers.
    // py: engine/roles/roles.py:is_static_like
    public static func isStaticLike(_ it: Item) -> Bool {
        if it.group == "static" { return true }
        if it.group == "moving" { return it.people ? false : it.moving != true }
        return false
    }
}
