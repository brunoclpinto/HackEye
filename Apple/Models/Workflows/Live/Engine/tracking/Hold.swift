//
//  Hold.swift
//  HackEye
//
//  The near-zone hold (HKA26.2 S3): a static lane danger that left the bottom of the picture stays an item, placed
//  from memory until passed or seen gone. A port of `engine/tracking/hold.py`.
//

import Foundation

/// What the rules read of a world track at `t` (`WorldTracks.lookup`).
public nonisolated struct WorldTrackLookup: Sendable {
    public var x: Double, y: Double, vx: Double, vy: Double
    public var trusted: Bool
    public var isStatic: Bool
    public var promoted: Bool
}

/// The near-zone hold of the static lane dangers (config `roles.nearHold`).
// py: engine/tracking/hold.py:NearHold
public nonisolated final class NearHold: @unchecked Sendable {
    struct Last { var t: Double; var it: Item; var pose: (Double, Double); var near: Bool; var wx: Double; var wy: Double }

    public let on: Bool
    public let marginM: Double
    let maxS: Double
    let goneMarginM: Double
    let goneS: Double
    public let surfaceShare: Double
    let rematch: Double
    let laneMarginM: Double
    var last = OrderedMap<Int, Last>()
    var active = OrderedMap<Int, [(String, JSONValue)]>()
    var activeNum: [Int: (t0: Double, goneT0: Double?, poseXY0: (Double, Double))] = [:]
    public var episodes: [JSONValue] = []

    public init(_ cfg: JSONValue, mobile: Bool) {
        on = modeOn(cfg["enabled"], mobile)
        marginM = cfg["marginM"].double ?? 0.5
        maxS = cfg["maxS"].double ?? 10.0
        goneMarginM = cfg["goneMarginM"].double ?? 0.4
        goneS = cfg["goneS"].double ?? 0.15  // v26.6.11: seconds (was `goneFrames` 2); the Swift default follows the config (Lab code default 0.3)
        surfaceShare = cfg["surfaceShare"].double ?? 0.8
        rematch = cfg["rematchRadiusM"].double ?? 1.0
        laneMarginM = cfg["laneMarginM"].double ?? 0.15
    }

    /// Called for every real item of a keyframe after the roles: remember it while it qualifies.
    // py: engine/tracking/hold.py:NearHold.observe
    public func observe(_ it: Item, _ t: Double, _ pose: (Double, Double, Double)?, _ groundVisible: Double?, _ confirmS: Double) {
        guard on, let pose, !it.ghost, !it.coasting, it.held.isEmpty else { return }
        let tid = it.trackId
        let near = it.clipped || (groundVisible.map { it.distanceM <= $0 + marginM } ?? false)
        if !(it.group == "static" && it.role == "danger" && it.collision && it.settled && it.roleS >= confirmS - 1e-9) {
            last[tid] = nil
            return
        }
        if !near {
            last[tid] = Last(t: t, it: it, pose: (0, 0), near: false, wx: 0, wy: 0)
            return
        }
        let (x, y, th) = pose
        let s_ = sin(radians(th)), c_ = cos(radians(th))
        last[tid] = Last(t: t, it: it, pose: (x, y), near: true, wx: x + s_ * it.distanceM + c_ * it.lateralM,
                         wy: y + c_ * it.distanceM - s_ * it.lateralM)
    }

    // py: engine/tracking/hold.py:NearHold._end
    func end(_ tid: Int, _ t: Double, _ why: String, _ extra: [(String, JSONValue)] = []) {
        if var ep = active[tid] {
            active[tid] = nil
            let t0 = activeNum[tid]?.t0 ?? t
            activeNum[tid] = nil
            ep.append(("t1", jnum(pyRound(t, 2))))
            ep.append(("end", .string(why)))
            ep.append(("heldS", jnum(pyRound(t - t0, 2))))
            for (k, v) in extra {
                if let i = ep.firstIndex(where: { $0.0 == k }) { ep[i].1 = v } else { ep.append((k, v)) }
            }
            episodes.append(jobj(ep))
        }
        last[tid] = nil
    }

    /// Adds the distance the gait says was walked to every running hold.
    // py: engine/tracking/hold.py:NearHold.advance
    public func advance(_ dt: Double, _ gaitMps: Double?) {
        guard let g = gaitMps, g != 0 else { return }
        for (tid, var ep) in active.items {
            let cur = ep.first(where: { $0.0 == "gaitM" })?.1.double ?? 0.0
            let v = jnum(pyRound(cur + g * dt, 3))
            if let i = ep.firstIndex(where: { $0.0 == "gaitM" }) { ep[i].1 = v } else { ep.append(("gaitM", v)) }
            active[tid] = ep
        }
    }

    /// The held items of this frame. `view(fwd, right)` -> (inside the picture, clear walkable ground there).
    // py: engine/tracking/hold.py:NearHold.items
    public func items(_ t: Double, _ seen: [Int: Item], _ pose: (Double, Double, Double)?, _ tracks: OrderedMap<Int, Track>,
                      _ laneHalf: Double, _ stepLen: Double, _ keyframe: Bool,
                      _ wlookup: ((Int, Double) -> WorldTrackLookup?)?, _ groundVisible: Double?,
                      _ view: ((Double, Double) -> (Bool, Bool))?, _ ghosted: Set<Int>?, seenOrder: [Item]) -> [Item] {
        var out: [Item] = []
        guard on, let pose else { return out }
        let (x, y, th) = pose
        let s_ = sin(radians(th)), c_ = cos(radians(th))
        for tid in last.keys {
            guard let e = last[tid] else { continue }
            let it0 = e.it
            if !e.near { continue }
            var wx = e.wx, wy = e.wy
            var src = "measured"
            if let w = wlookup?(tid, t), w.isStatic, w.trusted, !w.promoted { wx = w.x; wy = w.y; src = "track" }
            let dx = wx - x, dy = wy - y
            let fwd = dx * s_ + dy * c_, right = dx * c_ - dy * s_
            if let me = seen[tid] {
                if active.contains(tid) {
                    end(tid, t, "rematch", [("measuredM", jnum(pyRound(me.distanceM, 2))), ("propagatedM", jnum(pyRound(fwd, 2))),
                                            ("clippedNow", .bool(me.clipped))])
                }
                continue
            }
            if let ghosted, ghosted.contains(tid) { continue }
            guard let tr = tracks[tid] else { end(tid, t, "lost"); continue }
            if !active.contains(tid) {
                active[tid] = [("track", jint(tid)), ("class", .string(it0.className)), ("t0", jnum(pyRound(t, 2))),
                               ("tExit", jnum(pyRound(e.t, 2))), ("exitM", jnum(pyRound(it0.distanceM, 2))),
                               ("exitClipped", .bool(it0.clipped)), ("groundVisibleM", jopt(groundVisible.map { pyRound($0, 2) })),
                               ("place", .string(src)), ("gone", jint(0)), ("gone_t0", .null),
                               ("steps0", jnum(pyRound(Geom.stepsTo(max(fwd, 0.0), stepLen), 1))), ("lastM", jnum(pyRound(fwd, 2))),
                               ("poseXY0", .array([jnum(pyRound(e.pose.0, 2)), jnum(pyRound(e.pose.1, 2))]))]
                activeNum[tid] = (pyRound(t, 2), nil, (pyRound(e.pose.0, 2), pyRound(e.pose.1, 2)))
            }
            setEp(tid, "lastM", jnum(pyRound(fwd, 2)))
            guard let num = activeNum[tid] else { continue }
            if fwd <= 0.0 {
                end(tid, t, "passed", [("walkedM", jnum(pyRound(hypot(x - num.poseXY0.0, y - num.poseXY0.1), 2)))])
                continue
            }
            if t - num.t0 > maxS + 1e-9 { end(tid, t, "expired"); continue }
            let twin = seenOrder.first {
                $0.className == it0.className && !$0.coasting && !$0.ghost
                    && hypot($0.distanceM - fwd, $0.lateralM - right) <= rematch + 0.1 * fwd
            }
            if let twin {
                end(tid, t, "rematch", [("propagatedM", jnum(pyRound(fwd, 2))), ("measuredM", jnum(pyRound(twin.distanceM, 2))),
                                        ("lateralErrM", jnum(pyRound(abs(twin.lateralM - right), 2))), ("otherTrack", jint(twin.trackId))])
                continue
            }
            if keyframe, let view, let gv = groundVisible, fwd >= gv + goneMarginM {
                let (inside, clear) = view(fwd, right)
                // v26.6.11: seconds since the first clear-and-inside frame (`gone_t0`), not a count of frames
                let g0: Double? = inside && clear ? (num.goneT0 ?? t) : nil
                activeNum[tid]?.goneT0 = g0
                setEp(tid, "gone_t0", g0.map { jnum($0) } ?? .null)
                if let g0, t - g0 >= goneS - 1e-9 { end(tid, t, "gone", [("propagatedM", jnum(pyRound(fwd, 2)))]); continue }
            }
            let bearing = degrees(atan2(right, fwd))
            let lane = abs(right) <= laneHalf + laneMarginM
            let g = it0.copy()
            g.ghost = true; g.held = "near"; g.shape = nil; g.fullRef = nil; g.clipped = true
            g.distanceM = fwd; g.lateralM = right; g.bearing = bearing
            g.clock = Clock.clockFromBearing(bearing); g.clockQ = Clock.clockQuarter(bearing)
            g.clockText = Clock.clockText(Clock.clockQuarter(bearing)); g.pan = Clock.panFromBearing(bearing)
            g.laneHit = lane; g.mapCells = lane ? 1 : 0; g.mapWorld = [wx, wy]; g.imageDl = nil
            tr.lastT = t; tr.lastDistance = fwd; tr.lastLateral = right
            tr.presentRun += keyframe ? 1 : 0
            g.presentRun = tr.presentRun
            g.presentS = tr.presentT0.map { t - $0 } ?? 0.0
            out.append(g)
        }
        return out
    }

    func setEp(_ tid: Int, _ key: String, _ v: JSONValue) {
        guard var ep = active[tid] else { return }
        if let i = ep.firstIndex(where: { $0.0 == key }) { ep[i].1 = v } else { ep.append((key, v)) }
        active[tid] = ep
    }
}
