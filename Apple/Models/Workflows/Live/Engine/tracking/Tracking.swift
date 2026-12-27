//
//  Tracking.swift
//  HackEye
//
//  engine/tracking/match.py (greedy item-to-track matching), engine/tracking/relink.py (a new mover track where a
//  mover track was a moment ago) and engine/tracking/velocity.py (closing speeds, sideways velocities).
//

import Foundation

public nonisolated enum Tracking {

    /// Greedy matching, same group + class + lane part; IoU (with the pan-moved box for people in a hard turn) or the
    /// ground gate. {item index: track id}.
    // py: engine/tracking/match.py:match
    public static func match(_ tracks: OrderedMap<Int, Track>, _ items: [Item], _ t: Double, _ trk: JSONValue,
                             panShift: Double = 0.0, people: Set<String> = []) -> OrderedMap<Int, Int> {
        var pairs: [(Double, Int, Int)] = []
        let minShift = trk["panMatchMinShift"].double ?? 0.0
        for (tid, tr) in tracks.items {
            let dt = t - tr.lastT
            let expected = -(tr.closing ?? 0.0) * dt
            let moved: ItemBox? = abs(panShift) >= minShift && people.contains(tr.className)
                ? ItemBox(tr.box.x1 + panShift, tr.box.y1, tr.box.x2 + panShift, tr.box.y2) : nil
            for (ii, it) in items.enumerated() {
                if it.group != tr.group || it.className != tr.className || it.lanePart != tr.lanePart { continue }
                var v = ItemBox.iou(tr.box, ItemBox(it.bbox))
                if let moved { v = max(v, ItemBox.iou(moved, ItemBox(it.bbox))) }
                let gate = abs(it.lateralM - tr.lastLateral) <= (trk["groundGateLateralM"].double ?? 0)
                    && abs((it.distanceM - tr.lastDistance) - expected) <= (trk["groundGateDistanceFrac"].double ?? 0) * it.distanceM
                if v >= (trk["iouMatch"].double ?? 0) || gate { pairs.append((v + (gate ? 0.5 : 0.0), tid, ii)) }
            }
        }
        pairs = pairs.stableSorted { $0.0 > $1.0 }
        var used = Set<Int>()
        var out = OrderedMap<Int, Int>()
        for (_, tid, ii) in pairs {
            if used.contains(tid) || out.contains(ii) { continue }
            used.insert(tid)
            out[ii] = tid
        }
        return out
    }

    // py: engine/tracking/relink.py:_bearing
    static func bearing(_ lateral: Double, _ distance: Double) -> Double { degrees(atan2(lateral, max(distance, 1e-6))) }

    /// {item index: (parent track id, takeover)} for every unmatched mover item that continues a track.
    // py: engine/tracking/relink.py:relink
    public static func relink(_ tracks: OrderedMap<Int, Track>, _ items: [Item], _ matches: OrderedMap<Int, Int>,
                              _ t: Double, _ cfg: JSONValue) -> OrderedMap<Int, (Int, Bool)> {
        let relinkS = cfg["relinkS"].double ?? 1.0
        let relinkM = cfg["relinkM"].double ?? 1.5
        let bear = cfg["relinkBearingDeg"].double ?? 10.0
        let far = cfg["farM"].double ?? 15.0
        let aliveClasses = Set(cfg["aliveClasses"].strings ?? ["rider", "vehicle"])
        var aliveM: [String: Double] = [:]
        for (k, v) in cfg.section("aliveM").items ?? [] { aliveM[k] = v.double }
        let taken = Set(matches.values)
        var cur: [Int: Item] = [:]
        for (ii, tid) in matches.items { cur[tid] = items[ii] }
        var pairs: [(Double, Int, Int, Bool)] = []
        for (ii, it) in items.enumerated() {
            if matches.contains(ii) || it.group != "moving" || it.lanePart || it.coasting || it.ghost { continue }
            let unreliable = it.clipped || it.distanceM >= far
            for (tid, tr) in tracks.items {
                if tr.group != "moving" || tr.className != it.className || tr.lanePart { continue }
                let alive = taken.contains(tid)
                if alive && !aliveClasses.contains(it.className) { continue }
                var dt = t - tr.lastT
                let pd: Double, pl: Double
                if alive {
                    let src = cur[tid]!
                    (pd, pl, dt) = (src.distanceM, src.lateralM, 0.0)  // the fragment sits beside its parent's item
                } else {
                    if dt <= 0 || dt > relinkS + 1e-9 { continue }
                    (pd, pl) = (tr.lastDistance, tr.lastLateral)
                }
                var dPos = hypot(it.distanceM - pd, it.lateralM - pl)
                if !alive, let c = tr.closing {
                    let pred = pd - c * dt
                    dPos = min(dPos, hypot(it.distanceM - pred, it.lateralM - pl))
                }
                let lim = alive ? (aliveM[it.className] ?? relinkM) : relinkM
                let db = abs(bearing(it.lateralM, it.distanceM) - bearing(pl, pd))
                if dPos <= lim {
                    pairs.append((dPos, ii, tid, alive))
                } else if unreliable && !(alive && aliveM[it.className] != nil) && db <= bear {
                    pairs.append((relinkM + db / 100.0, ii, tid, alive))
                }
            }
        }
        pairs = pairs.stableSorted { $0.0 < $1.0 }
        var out = OrderedMap<Int, (Int, Bool)>()
        var used = Set<Int>()
        for (_, ii, tid, alive) in pairs {
            if out.contains(ii) || (!alive && used.contains(tid)) { continue }
            out[ii] = (tid, !alive)
            if !alive { used.insert(tid) }
        }
        return out
    }

    /// The centred least-squares slope of (t, y): sum(tc (y - mean y)) / sum(tc^2) with numpy's pairwise sums.
    static func slope(_ t: [Double], _ y: [Double]) -> Double? {
        let tm = NP.mean(t), ym = NP.mean(y)
        let tc = t.map { $0 - tm }
        let denom = NP.pairwiseSum(tc.map { $0 * $0 }[...])
        if denom <= 0 { return nil }
        return NP.pairwiseSum(zip(tc, y).map { $0 * ($1 - ym) }[...]) / denom
    }

    /// -slope of distance over time, every history row re-projected through the current horizon.
    // py: engine/tracking/velocity.py:closing_mps
    public static func closingMps(_ history: [(Double, Double)], _ horizon: Double, _ cameraHeightM: Double, _ gh: Int,
                                  _ f: Double, _ minRows: Double, _ minSpanS: Double, minPoints: Int = 3) -> Double? {
        let kept = history.filter { ($0.1 - horizon) * Double(gh) >= minRows }
        guard kept.count >= minPoints, let last = kept.last, let first = kept.first, let hl = history.last,
              last.0 - first.0 >= minSpanS, last.0 == hl.0 else { return nil }
        let d = kept.map { cameraHeightM * f / (($0.1 - horizon) * Double(gh)) }
        return slope(kept.map(\.0), d).map { -$0 }
    }

    /// -slope of the metric depth history; >= 3 points, >= `minSpanS` of history, latest point = now.
    // py: engine/tracking/velocity.py:depth_closing
    public static func depthClosing(_ history: [(Double, Double)], _ tNow: Double, _ minSpanS: Double,
                                    minPoints: Int = 3) -> Double? {
        guard history.count >= minPoints, let l = history.last, let f = history.first, l.0 == tNow,
              l.0 - f.0 >= minSpanS else { return nil }
        return slope(history.map(\.0), history.map(\.1)).map { -$0 }
    }

    /// Sideways ground velocity (m/s, + = right) in the camera frame of the newest sample, from (t, lateral m,
    /// distance m, heading deg) samples; nil without >= 3 points over >= `minSpanS` or a heading.
    // py: engine/tracking/velocity.py:lateral_velocity
    public static func lateralVelocity(_ hist: [[Double?]], _ minSpanS: Double, minPoints: Int = 3) -> Double? {
        guard hist.count >= minPoints, let l = hist.last, let f = hist.first, l[0]! - f[0]! >= minSpanS,
              !hist.contains(where: { $0[3] == nil }) else { return nil }
        let thNow = l[3]!
        let lat = hist.map { $0[1]! - radians(thNow - $0[3]!) * $0[2]! }
        return slope(hist.map { $0[0]! }, lat)
    }

    /// Velocity across the line of sight (m/s, + = right) from the bearing rate of (t, lateral, distance, heading,
    /// bearing) samples; nil with < 4 points over < 0.7 of the window or without a heading / speed.
    // py: engine/tracking/velocity.py:cross_velocity
    public static func crossVelocity(_ hist: [[Double?]], _ speed: Double?, _ windowS: Double) -> Double? {
        let pts = hist.isEmpty ? [] : hist.filter { $0[0]! >= hist.last![0]! - windowS - 1e-9 }
        guard let speed, pts.count >= 4, pts.last![0]! - pts.first![0]! >= 0.7 * windowS,
              !pts.contains(where: { $0[3] == nil }) else { return nil }
        let th = pts.map { radians($0[4]! + $0[3]!) }
        guard let rate = slope(pts.map { $0[0]! }, th) else { return nil }
        let rng = NP.mean(pts.map { hypot($0[2]!, $0[1]!) })
        return rng * rate - speed * sin(radians(NP.mean(pts.map { $0[4]! })))
    }
}
