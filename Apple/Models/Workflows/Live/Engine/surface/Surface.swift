//
//  Surface.swift
//  HackEye
//
//  engine/surface/: the walking region (region.py), the horizon (horizon.py) and the surface / crosswalk trackers
//  (trackers.py). Grids are (H, W) row-major class ids.
//

import Foundation

/// A class grid of one frame (`uint8 [gh, gw]`).
public nonisolated struct ClassGrid: Sendable {
    public let width: Int, height: Int
    public let data: [UInt8]

    public init(width: Int, height: Int, data: [UInt8]) {
        precondition(data.count == width * height)
        self.width = width
        self.height = height
        self.data = data
    }

    /// `grid.max()`.
    public var maxValue: Int { Int(data.max() ?? 0) }
}

public nonisolated enum SurfaceRegion {

    /// The seed box rows / columns: `[int(y0 gh) : max(ceil(y1 gh), int(y0 gh) + 1)]` (same for x).
    static func seedRange(_ box: [Double], gh: Int, gw: Int) -> (rows: Range<Int>, cols: Range<Int>) {
        let r0 = Int(box[1] * Double(gh)), c0 = Int(box[0] * Double(gw))
        let r1 = max(Int((box[3] * Double(gh)).rounded(.up)), r0 + 1)
        let c1 = max(Int((box[2] * Double(gw)).rounded(.up)), c0 + 1)
        return (r0..<min(r1, gh), c0..<min(c1, gw))
    }

    /// `np.bincount(box.ravel(), minlength=grid.max() + 1)`.
    static func boxCounts(_ grid: ClassGrid, _ box: [Double]) -> [Int] {
        let (rows, cols) = seedRange(box, gh: grid.height, gw: grid.width)
        var counts = [Int](repeating: 0, count: max(grid.maxValue + 1, 256))
        for r in rows { for c in cols { counts[Int(grid.data[r * grid.width + c])] += 1 } }
        return counts
    }

    /// The region of the surface group under the seed box, or nil without surface pixels.
    // py: engine/surface/region.py:walking_region
    public static func walkingRegion(_ grid: ClassGrid, _ ids: ClassIds, _ config: JSONValue) -> Region? {
        let gh = grid.height, gw = grid.width
        let box = config["surfaces"]["seedBox"].doubles ?? [0.4, 0.9, 0.6, 1.0]
        let counts = boxCounts(grid, box)
        let limit = grid.maxValue + 1  // numpy: cls[cls < len(counts)]
        var best: (Int, Int, String)?
        for (group, cls) in ids.surfaceGroups where !cls.isEmpty {
            let per = cls.filter { $0 < limit }.map { counts[$0] }
            guard let mx = per.max(), mx > 0 else { continue }
            let key = (mx, per.reduce(0, +), group)
            if best == nil || (key.0, key.1) > (best!.0, best!.1) { best = key }
        }
        guard let group = best?.2 else { return nil }
        let groupIds = Set(ids.surfaceGroup(group))
        let inside = Set(ids.inside)
        let n = gw * gh
        var seed = [Bool](repeating: false, count: n), allowed = seed
        for i in 0..<n {
            let c = Int(grid.data[i])
            seed[i] = groupIds.contains(c)
            allowed[i] = seed[i] || inside.contains(c)
        }
        let (rows, cols) = seedRange(box, gh: gh, gw: gw)
        let labels = label4(allowed, width: gw, height: gh)
        var keep = Set<Int>()
        for r in rows { for c in cols where seed[r * gw + c] && labels[r * gw + c] > 0 { keep.insert(labels[r * gw + c]) } }
        var mask = [Bool](repeating: false, count: n)
        var left = [Double](repeating: .nan, count: gh), right = left
        for r in 0..<gh {
            var first = -1, last = -1
            for c in 0..<gw where keep.contains(labels[r * gw + c]) {
                mask[r * gw + c] = true
                if first < 0 { first = c }
                last = c
            }
            if first >= 0 {
                left[r] = Double(first) / Double(gw)
                right[r] = Double(last + 1) / Double(gw)
            }
        }
        let label = config["surfaces"]["groups"][group]["label"].string ?? group
        return Region(group: group, label: label, mask: mask, left: left, right: right)
    }

    /// `scipy.ndimage.label` with 4-connectivity: 0 = background, components numbered from 1 in scan order.
    static func label4(_ m: [Bool], width w: Int, height h: Int) -> [Int] {
        var labels = [Int](repeating: 0, count: w * h)
        var next = 0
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
        return labels
    }

    /// Per-row EMA; a row that is invalid now stays invalid, a new row starts at its value.
    // py: engine/surface/region.py:smooth_bounds
    public static func smoothBounds(_ prev: [Double]?, _ cur: [Double], alpha: Double = 0.5) -> [Double] {
        guard let prev else { return cur }
        var out = cur
        for i in cur.indices where !prev[i].isNaN && !cur[i].isNaN {
            out[i] = (1 - alpha) * prev[i] + alpha * cur[i]
        }
        return out
    }

    /// The share of the seed box's walkable-surface pixels that belong to the leading group (0 when none).
    // py: engine/surface/region.py:seed_share
    public static func seedShare(_ grid: ClassGrid, _ ids: ClassIds, _ config: JSONValue) -> Double {
        let counts = boxCounts(grid, config["surfaces"]["seedBox"].doubles ?? [0.4, 0.9, 0.6, 1.0])
        let limit = grid.maxValue + 1
        let perGroup = ids.surfaceGroups.filter { !$0.ids.isEmpty }
            .map { $0.ids.filter { $0 < limit }.reduce(0) { $0 + counts[$1] } }
        let total = perGroup.reduce(0, +)
        return total > 0 ? Double(perGroup.max() ?? 0) / Double(total) : 0.0
    }

    /// The surface group the map's traffic-inferred cells under the user's lane hold (`aheadM` range, +-`laneHalf`),
    /// or nil. Arrays are the map's cells, flat.
    // py: engine/surface/region.py:map_surface_group
    public static func mapSurfaceGroup(classes: [Int], replaced: [Bool], fwd: [Double], right: [Double],
                                       ids: ClassIds, laneHalf: Double, cfg: JSONValue) -> String? {
        let ahead = cfg["aheadM"].doubles ?? [0.5, 3.0]
        var cls: [Int] = []
        for i in classes.indices where replaced[i] && fwd[i] >= ahead[0] && fwd[i] <= ahead[1] && abs(right[i]) <= laneHalf {
            cls.append(classes[i])
        }
        if cls.count < (cfg["minCells"].int ?? 40) { return nil }
        var best: (Int, String)?
        var total = 0
        for (group, gids) in ids.surfaceGroups {
            let s = Set(gids)
            let k = cls.filter { s.contains($0) }.count
            total += k
            if best == nil || k > best!.0 { best = (k, group) }
        }
        guard let b = best, total > 0, Double(b.0) >= (cfg["minShare"].double ?? 0.6) * Double(total) else { return nil }
        return b.1
    }
}

public nonisolated enum SurfaceHorizon {

    /// Intersection of lines fitted to the left / right bounds, or nil when not credible.
    // py: engine/surface/horizon.py:estimate_horizon
    public static func estimateHorizon(left: [Double], right: [Double], config: JSONValue,
                                       bounds: (Double, Double) = (0.0, 1.0)) -> Double? {
        let geo = config["geometry"]
        let gh = left.count
        let minRows = geo["minRegionRows"].double ?? 12
        var fits: [(a: Double, b: Double)] = []
        for (bound, isLeft) in [(left, true), (right, false)] {
            var rows: [Int] = []
            for r in 0..<gh where !bound[r].isNaN {
                let clamped = isLeft ? bound[r] <= bounds.0 + 1e-6 : bound[r] >= bounds.1 - 1e-6
                if !clamped { rows.append(r) }
            }
            if Double(rows.count) < minRows { return nil }
            rows = Array(rows[(rows.count - Int((0.7 * Double(rows.count)).rounded(.up)))...])
            if Double(rows.count) < minRows { return nil }
            fits.append(NP.polyfit1(rows.map { (Double($0) + 0.5) / Double(gh) }, rows.map { bound[$0] }))
        }
        let (al, bl) = fits[0], (ar, br) = fits[1]
        guard al < -0.02, ar > 0.02 else { return nil }
        let hy = (br - bl) / (al - ar)
        let rng = geo["horizonValidRange"].doubles ?? [0.25, 0.75]
        return rng[0] <= hy && hy <= rng[1] ? hy : nil
    }
}

/// The horizon's gravity / absolute source (`update` has one signature for both).
public nonisolated protocol HorizonSource: AnyObject {
    func update(t: Double, pitchDeg: Double, hImg: Double, source: String) -> Double
}

/// The horizon row from the gravity pitch plus a slow image level ("gravity" / "fused").
// py: engine/surface/horizon.py:HorizonGravity
public nonisolated final class HorizonGravity: HorizonSource {
    let rowsPerDeg: Double, tau: Double, weight: Double, lo: Double, hi: Double
    var level: Double?
    var n = 0
    var prevT: Double?

    public init(cfg: JSONValue, gh: Int, gw: Int, hfovDeg: Double, projection: String, lens: Lens?) {
        let geo = Geometry(gh: gh, gw: gw, hfovDeg: hfovDeg, projection: projection, camH: 1.0, lens: lens)
        rowsPerDeg = (geo.fisheye ? geo.fEq : geo.fPin) * Double.pi / 180.0 / Double(gh)
        tau = cfg["levelTauS"].double ?? 30.0
        weight = cfg["gravityWeight"].double ?? 0.5
        let r = cfg["horizonValidRange"].doubles ?? [0.25, 0.75]
        lo = r[0]; hi = r[1]
    }

    public func update(t: Double, pitchDeg: Double, hImg: Double, source: String) -> Double {
        let raw = pitchDeg * rowsPerDeg
        let dt = prevT.map { max(0.0, t - $0) } ?? 0.0
        prevT = t
        let d = hImg - raw
        n += 1
        if let l = level {
            level = l + max(1.0 / Double(n), min(1.0, tau > 0 ? dt / tau : 1.0)) * (d - l)
        } else {
            level = d
        }
        let hg = min(hi, max(lo, (level ?? 0) + raw))
        return source == "gravity" ? hg : hImg + weight * (hg - hImg)
    }
}

/// The horizon row of a pinhole camera from its absolute IMU tilt alone (the mobile default): no level, no clamp.
// py: engine/surface/horizon.py:HorizonAbsolute
public nonisolated final class HorizonAbsolute: HorizonSource {
    let cy: Double, fy: Double, gh: Double, offset: Double

    public init(cfg: JSONValue, lens: Lens) {
        cy = lens.cy; fy = lens.fy; gh = lens.h
        offset = cfg["mobilePitchOffsetDeg"].double ?? 0.0
    }

    // py: engine/surface/horizon.py:HorizonAbsolute.row_of
    public func rowOf(_ pitchDeg: Double) -> Double { (cy + fy * tan(radians(pitchDeg + offset))) / gh }

    public func update(t: Double, pitchDeg: Double, hImg: Double, source: String) -> Double { rowOf(pitchDeg) }
}

/// Is the user standing on a crosswalk? "enter" / "exit" on the deciding frame.
// py: engine/surface/trackers.py:CrosswalkTracker
public nonisolated final class CrosswalkTracker {
    let enterF: Double, enterS: Double, exitF: Double, exitS: Double
    public private(set) var inside = false
    var since: Double?

    public init(_ cfg: JSONValue) {
        enterF = cfg["enterFraction"].double ?? 0
        enterS = cfg["enterSeconds"].double ?? 0
        exitF = cfg["exitFraction"].double ?? 0
        exitS = cfg["exitSeconds"].double ?? 0
    }

    public func update(t: Double, fraction: Double, stationary: Bool) -> String? {
        if !inside {
            if stationary || fraction < enterF { since = nil; return nil }
            since = since ?? t
            if t - since! >= enterS - 1e-9 { inside = true; since = nil; return "enter" }
            return nil
        }
        if fraction > exitF { since = nil; return nil }
        since = since ?? t
        if t - since! >= exitS - 1e-9 { inside = false; since = nil; return "exit" }
        return nil
    }
}

public nonisolated enum SurfaceTrackers {
    /// Share of cells of `classId` in the seed box.
    // py: engine/surface/trackers.py:seed_fraction
    public static func seedFraction(_ grid: ClassGrid, _ classId: Int?, _ seedBox: [Double]) -> Double {
        guard let classId else { return 0.0 }
        let (rows, cols) = SurfaceRegion.seedRange(seedBox, gh: grid.height, gw: grid.width)
        var k = 0
        for r in rows { for c in cols where Int(grid.data[r * grid.width + c]) == classId { k += 1 } }
        return Double(k) / Double(max(1, rows.count * cols.count))
    }
}

/// The adopted surface group, changed only on strict evidence (see the Python docstring).
// py: engine/surface/trackers.py:SurfaceTracker
public nonisolated final class SurfaceTracker {
    let windowS: Double, majority: Double, persistS: Double
    let needEvidence: Bool, announceFirst: Bool
    let lookbackS: Double, leadS: Double
    public private(set) var stable: String?
    var window: [(Double, String)] = []
    var evidence: [Double] = []
    var run: String?
    var runSince = 0.0
    /// group -> (since, last seen), in first-seen order.
    var seen: [String: (Double, Double)] = [:]

    public init(_ cfg: JSONValue) {
        windowS = cfg["windowSeconds"].double ?? 10.0
        majority = cfg["majority"].double ?? 0.7
        persistS = cfg["minPersistSeconds"].double ?? 8.0
        needEvidence = cfg["requireCrossingEvidence"].bool ?? true
        announceFirst = cfg["announceFirstSurface"].bool ?? false
        lookbackS = cfg["evidenceLookbackSeconds"].double ?? windowS
        leadS = cfg["evidenceLeadSeconds"].double ?? 1e9
    }

    // py: engine/surface/trackers.py:SurfaceTracker.note_evidence
    public func noteEvidence(_ t: Double) {
        evidence.append(t)
        evidence = evidence.filter { $0 >= t - 60.0 }
    }

    /// (old, new, announce) when a new group is adopted (old nil for the first), else nil.
    // py: engine/surface/trackers.py:SurfaceTracker.update
    public func update(t: Double, group: String?) -> (old: String?, new: String, announce: Bool)? {
        if let g = group {
            window.append((t, g))
            let (since, last) = seen[g] ?? (t, t)
            seen[g] = (t - last <= 1.5 + 1e-9 ? since : t, t)
            if g != run { run = g; runSince = t }
        }
        let lo = t - windowS - 1e-9
        while let f = window.first, f.0 < lo { window.removeFirst() }
        guard let first = window.first, t - first.0 >= persistS - 1e-9 else { return nil }
        // counts in first-seen order of the window (Python dict): max() keeps the first of equal counts
        var order: [String] = []
        var counts: [String: Int] = [:]
        for (_, g) in window {
            if counts[g] == nil { order.append(g) }
            counts[g, default: 0] += 1
        }
        var leader = order[0]
        for g in order where counts[g]! > counts[leader]! { leader = g }
        if Double(counts[leader]!) < majority * Double(window.count) - 1e-9 || leader == stable { return nil }
        if leader != run || t - runSince < persistS - 1e-9 { return nil }
        guard let old = stable else {
            stable = leader
            return (nil, leader, announceFirst)
        }
        let began = seen[leader]!.0
        let crossed = evidence.contains { began - lookbackS - 1e-9 <= $0 && $0 <= min(t, began + leadS) + 1e-9 }
        if needEvidence && !crossed { return nil }
        stable = leader
        evidence.removeAll()
        return (old, leader, true)
    }
}
