//
//  Coast.swift
//  HackEye
//
//  Coast (HKA26.2 S3): a mover that left the image keeps its last world velocity for a bounded time. A port of
//  `engine/tracking/coast.py`.
//

import Foundation

/// Read-only view of a dead-reckoned pose.
// py: engine/core/pose.py:PoseLike
public nonisolated protocol PoseLike: AnyObject {
    var x: Double { get }
    var y: Double { get }
    var theta: Double? { get }
    var speed: Double? { get }
    var speedT: Double { get }
    var holdS: Double { get }
}

extension DeadReckoner: PoseLike {}

/// A mover that disappears keeps its last world velocity for a bounded time (never spoken unless held at a side).
// py: engine/tracking/coast.py:Coast
public nonisolated final class Coast: @unchecked Sendable {
    public let on: Bool
    let seconds: Double, vehicleSeconds: Double
    let histS: Double
    let minPoints: Int
    let minSpan: Double, maxSpeed: Double, maxRange: Double, rematch: Double
    var hist: [Int: [(Double, Double, Double)]] = [:]
    var last = OrderedMap<Int, (Item, Double)>()
    var active = OrderedMap<Int, [(String, JSONValue)]>()
    public var episodes: [JSONValue] = []
    let sideS: Double?, nearS: Double?
    let edgeDeg: Double, nearM: Double, edgeFrac: Double
    let minSpeed: Double, maxPersonMps: Double, maxMps: Double, minAgeS: Double
    var flag: [Int: (Bool, Bool)] = [:]

    /// `hold`: the mobile side / near holds (nil = none).
    public init(_ cfg: JSONValue, hold: JSONValue?) {
        on = cfg["enabled"].bool ?? false
        seconds = cfg["seconds"].double ?? 2.0
        vehicleSeconds = cfg["vehicleSeconds"].double ?? seconds
        histS = cfg["histSeconds"].double ?? 1.0
        minPoints = cfg["minPoints"].int ?? 3
        minSpan = cfg["minSpanSeconds"].double ?? 0.66  // v26.6.11 (the Swift default follows the config)
        maxSpeed = cfg["maxSpeedMps"].double ?? 15.0
        maxRange = cfg["maxRangeM"].double ?? 30.0
        rematch = cfg["rematchRadiusM"].double ?? 2.0
        let h = hold ?? .null
        sideS = h["side"].double
        nearS = h["near"].double
        edgeDeg = h["edgeDeg"].double ?? 5.0
        nearM = h["nearM"].double ?? 0.5
        edgeFrac = h["edgeFrac"].double ?? 0.02
        minSpeed = h["minSpeedMps"].double ?? 0.3
        maxPersonMps = h["maxPersonMps"].double ?? 2.5
        maxMps = h["maxMps"].double ?? 8.0
        minAgeS = h["minAgeS"].double ?? 1.0
    }

    /// `view` (mobile rigs with a hold): (ground visible from m, left edge bearing, right edge bearing).
    // py: engine/tracking/coast.py:Coast.observe
    public func observe(_ it: Item, _ t: Double, _ world: PoseLike, view: (Double?, Double, Double)? = nil) {
        guard on, it.group == "moving", !it.coasting, !it.clipped, let theta = world.theta else { return }
        if let (gv, lo, hi) = view {
            flag[it.trackId] = (it.bearing <= lo + edgeDeg || it.bearing >= hi - edgeDeg || it.bbox[0] <= edgeFrac
                                    || it.bbox[2] >= 1.0 - edgeFrac,
                                gv.map { it.distanceM <= $0 + nearM } ?? false)
        }
        let th = radians(theta)
        let s_ = sin(th), c_ = cos(th)
        var h = hist[it.trackId] ?? []
        h.append((t, world.x + s_ * it.distanceM + c_ * it.lateralM, world.y + c_ * it.distanceM - s_ * it.lateralM))
        hist[it.trackId] = h.filter { $0.0 >= t - histS - 1e-9 }
        last[it.trackId] = (it, t)
    }

    // py: engine/tracking/coast.py:Coast._velocity
    func velocity(_ tid: Int) -> (Double, Double)? {
        let h = hist[tid] ?? []
        guard h.count >= minPoints, let f = h.first, let l = h.last, l.0 - f.0 >= minSpan - 1e-9 else { return nil }
        let mt = NP.mean(h.map(\.0)), mx = NP.mean(h.map(\.1)), my = NP.mean(h.map(\.2))
        let tt = h.map { $0.0 - mt }
        let den = NP.pairwiseSum(tt.map { $0 * $0 }[...])
        if den <= 1e-9 { return nil }
        let vx = NP.pairwiseSum(h.indices.map { tt[$0] * (h[$0].1 - mx) }[...]) / den
        let vy = NP.pairwiseSum(h.indices.map { tt[$0] * (h[$0].2 - my) }[...]) / den
        if hypot(vx, vy) > maxSpeed { return nil }
        return (vx, vy)
    }

    // py: engine/tracking/coast.py:Coast._end
    func end(_ tid: Int, _ t: Double, _ why: String) {
        flag[tid] = nil
        if var ep = active[tid] {
            active[tid] = nil
            ep.append(("t1", jnum(pyRound(t, 2))))
            ep.append(("end", .string(why)))
            episodes.append(jobj(ep))
        }
    }

    func drop(_ tid: Int) { last[tid] = nil; hist[tid] = nil }

    /// The coasting items of this frame. `ext`: image track id -> its trusted world track (predicted to `t`) or nil.
    // py: engine/tracking/coast.py:Coast.items
    public func items(_ t: Double, _ seen: OrderedMap<Int, Item>, _ world: PoseLike, _ tracks: OrderedMap<Int, Track>,
                      _ stepLen: Double, blocked: ((Double, Double) -> Bool)? = nil,
                      ext: ((Int) -> WorldTrackLookup?)? = nil) -> [Item] {
        var out: [Item] = []
        guard on, let theta = world.theta else { return out }
        let th = radians(theta)
        let s_ = sin(th), c_ = cos(th)
        for tid in last.keys {
            guard let (it0, tLast) = last[tid] else { continue }
            if seen.contains(tid) { end(tid, t, "rematch"); continue }
            guard let tr = tracks[tid] else { end(tid, t, "lost"); drop(tid); continue }
            let e = ext?(tid)
            let v: (Double, Double)? = e.map { ($0.vx, $0.vy) } ?? velocity(tid)
            var horizonS = it0.className == "vehicle" ? vehicleSeconds : seconds
            var held = ""
            if let fl = flag[tid], let v, minSpeed <= hypot(v.0, v.1), hypot(v.0, v.1) <= (it0.people ? maxPersonMps : maxMps),
               tLast - tr.firstT >= minAgeS - 1e-9, it0.people || it0.moving == true {
                if let ss = sideS, fl.0 {
                    held = "side"; horizonS = max(horizonS, ss)
                } else if let ns = nearS, fl.1 {
                    held = "near"; horizonS = max(horizonS, ns)
                }
            }
            guard let v, !(t - tLast > horizonS + 1e-9), t - tLast > 0 else {
                if t - tLast > horizonS + 1e-9 { end(tid, t, "expired"); drop(tid) }
                continue
            }
            var wx: Double, wy: Double
            if let e {
                wx = e.x; wy = e.y
            } else {
                guard let hl = hist[tid]?.last else { continue }
                wx = hl.1 + v.0 * (t - hl.0); wy = hl.2 + v.1 * (t - hl.0)
            }
            let dx = wx - world.x, dy = wy - world.y
            let fwd = dx * s_ + dy * c_, right = dx * c_ - dy * s_
            if fwd <= 0.0 { end(tid, t, "passed"); drop(tid); continue }
            let rng = hypot(fwd, right)
            if let blocked, blocked(fwd, right) { end(tid, t, "solid"); drop(tid); continue }
            if rng > maxRange { end(tid, t, "range"); drop(tid); continue }
            if seen.values.contains(where: {
                $0.className == it0.className && !$0.coasting && hypot($0.distanceM - fwd, $0.lateralM - right) <= rematch + 0.1 * rng
            }) {
                end(tid, t, "rematch"); drop(tid); continue
            }
            let ev = (world.speed != nil && t - world.speedT <= world.holdS + 1e-9) ? (world.speed ?? 0.0) : 0.0
            let vrel = (v.0 - ev * s_, v.1 - ev * c_)
            let closing = -((dx * vrel.0 + dy * vrel.1) / max(rng, 1e-6))
            let bearing = degrees(atan2(right, fwd))
            let g = it0.copy()
            g.coasting = true; g.shape = nil; g.fullRef = nil; g.clipped = true; g.speak = false
            g.distanceM = fwd; g.lateralM = right; g.bearing = bearing
            g.clock = Clock.clockFromBearing(bearing); g.clockQ = Clock.clockQuarter(bearing)
            g.clockText = Clock.clockText(Clock.clockQuarter(bearing)); g.pan = Clock.panFromBearing(bearing)
            g.closing = closing; g.closingRaw = closing; g.mapCells = 0; g.mapWorld = nil; g.imageDl = nil
            g.srcsel = e != nil ? "track" : it0.srcsel
            g.held = held
            if held == "side" && !it0.fromSide.isEmpty && it0.speak { g.speak = true }
            if active[tid] == nil {
                var ep: [(String, JSONValue)] = [("track", jint(tid)), ("class", .string(it0.className)), ("t0", jnum(pyRound(t, 2))),
                                                 ("steps0", jnum(pyRound(Geom.stepsTo(fwd, stepLen), 1))),
                                                 ("speedMps", jnum(pyRound(hypot(v.0, v.1), 2))),
                                                 ("moving", it0.moving.map { JSONValue.bool($0) } ?? .null)]
                if !held.isEmpty { ep += [("held", .string(held)), ("bearing0", jnum(pyRound(bearing, 1)))] }
                active[tid] = ep
            }
            tr.lastT = t; tr.lastDistance = fwd; tr.lastLateral = right
            tr.presentRun += 1
            g.presentRun = tr.presentRun
            g.presentS = tr.presentT0.map { t - $0 } ?? 0.0
            out.append(g)
        }
        return out
    }
}
