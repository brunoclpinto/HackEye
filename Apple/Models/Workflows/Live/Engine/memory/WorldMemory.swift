//
//  WorldMemory.swift
//  HackEye
//
//  The collision pass's world memory (HKA26.2 S3): the dead-reckoned pose plus the remembered objects. A port of
//  `engine/memory/world.py`.
//

import Foundation

/// The dead-reckoned pose and the objects already announced, so that a re-detected object is not new.
// py: engine/memory/world.py:WorldMemory
public nonisolated final class WorldMemory: PoseLike, @unchecked Sendable {
    public struct Entry {
        public var family: String
        public var x: Double, y: Double
        public var named: Bool
        public var approach = false
        public var danger = false
        public var seen: Double, fresh: Double
        public var owner: Int
        public var said: (Double, Double)?
    }

    public let enabled: Bool
    let radius: Double, rangeFrac: Double, maxRange: Double, behind: Double
    let reckoner: DeadReckoner
    let seenHoldS: Double, takeoverS: Double, adoptS: Double
    let overrides: [String: Double]
    public var entries = OrderedMap<Int, Entry>()
    var next = 1

    public init(_ cfg: JSONValue, enabled: Bool = true) {
        self.enabled = enabled && (cfg["enabled"].bool ?? true)
        radius = cfg["matchRadiusM"].double ?? 2.5
        rangeFrac = cfg["matchRangeFraction"].double ?? 0.10
        maxRange = cfg["maxRangeM"].double ?? 30.0
        behind = cfg["behindM"].double ?? -1.0
        reckoner = DeadReckoner(holdS: cfg["speedHoldSeconds"].double ?? 5.0)
        seenHoldS = cfg["seenHoldSeconds"].double ?? 1.0
        takeoverS = cfg["moverTakeoverSeconds"].double ?? 1.0
        adoptS = cfg["ownerAdoptSeconds"].double ?? 3.0
        var o: [String: Double] = [:]
        if case .object(let ob) = cfg["radiusOverrides"] { for k in ob.keys { o[k] = ob[k]?.double } }
        overrides = o
    }

    public var x: Double { reckoner.x }
    public var y: Double { reckoner.y }
    public var theta: Double? { reckoner.theta }
    public var speed: Double? { reckoner.speed }
    public var speedT: Double { reckoner.speedT }
    public var holdS: Double { reckoner.holdS }
    public var active: Bool { enabled && theta != nil }

    // py: engine/memory/world.py:WorldMemory.advance
    public func advance(_ t: Double, _ dt: Double, _ speed: Double?, _ headingDeg: Double?,
                        pose: (Double, Double, Double)? = nil) {
        reckoner.advance(t, dt, speed, headingDeg, pose: pose)
        guard headingDeg != nil, let theta else { return }
        let fx = sin(radians(theta)), fy = cos(radians(theta))
        for eid in entries.keys {
            guard let e = entries[eid] else { continue }
            let dx = e.x - x, dy = e.y - y
            if t - e.seen <= seenHoldS { continue }
            if dx * fx + dy * fy < behind || hypot(dx, dy) > maxRange { entries[eid] = nil }
        }
    }

    // py: engine/memory/world.py:WorldMemory.locate
    public func locate(_ it: Item) -> (Double, Double) {
        let th = radians(theta ?? 0.0)
        return (x + sin(th) * it.distanceM + cos(th) * it.lateralM, y + cos(th) * it.distanceM - sin(th) * it.lateralM)
    }

    // py: engine/memory/world.py:WorldMemory.match
    public func match(_ it: Item, _ t: Double = 0.0) -> Int? {
        var best: Int?, bestD = Double.infinity
        let mover = it.people || it.moving == true
        let fam = it.family.isEmpty ? it.label : it.family
        let reach = (overrides[fam] ?? radius) + rangeFrac * it.distanceM
        for (eid, e) in entries.items {
            if e.family != fam { continue }
            if mover && t - e.fresh > takeoverS { continue }
            let d = hypot(e.x - it.wx, e.y - it.wy)
            if d <= reach && d < bestD { best = eid; bestD = d }
        }
        return best
    }

    // py: engine/memory/world.py:WorldMemory.refresh
    public func refresh(_ eid: Int, _ it: Item, _ t: Double) {
        guard var e = entries[eid] else { return }
        e.x = it.wx; e.y = it.wy; e.seen = t; e.fresh = t; e.owner = it.trackId
        entries[eid] = e
    }

    // py: engine/memory/world.py:WorldMemory.add
    @discardableResult
    public func add(_ it: Item, _ t: Double, named: Bool = true) -> Int {
        let eid = next
        next += 1
        entries[eid] = Entry(family: it.family.isEmpty ? it.label : it.family, x: it.wx, y: it.wy, named: named,
                             seen: t, fresh: t, owner: it.trackId)
        return eid
    }

    // py: engine/memory/world.py:WorldMemory.link
    public func link(_ items: [Item], _ tracks: OrderedMap<Int, Track>, _ t: Double) {
        for it in items {
            it.memId = nil
            if !active { continue }
            (it.wx, it.wy) = locate(it)
            guard let tr = tracks[it.trackId] else { continue }
            if tr.memId == nil || !entries.contains(tr.memId ?? -1) {
                tr.memId = match(it, t)
                tr.linkedT = t
            }
            guard let mid = tr.memId, var e = entries[mid] else { continue }
            it.memId = mid
            it.memNamed = e.named
            it.memApproach = e.approach
            it.memDanger = e.danger
            if e.owner != it.trackId && t - tr.linkedT >= adoptS { e.owner = it.trackId }
            if e.owner == it.trackId { e.seen = t }
            entries[mid] = e
            if (it.people || it.moving == true) && (e.owner == it.trackId || t - e.fresh <= takeoverS) {
                refresh(mid, it, t)
            }
        }
    }

    // py: engine/memory/world.py:WorldMemory.mark_said
    public func markSaid(_ memId: Int, _ steps: Double, _ t: Double) { entries[memId]?.said = (steps, t) }

    // py: engine/memory/world.py:WorldMemory.said_at
    public func saidAt(_ memId: Int) -> (Double, Double)? { entries[memId]?.said }
}
