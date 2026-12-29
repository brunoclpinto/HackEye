//
//  Fusion.swift
//  HackEye
//
//  The worldmap's world-frame vote grid (HKA26.2 S5): float32 class votes per layer, recentred as the user moves,
//  confronted per seen cell, cleared by negative evidence, and read back in the ego frame. A port of
//  `engine/worldmap/fusion.py` and `engine/worldmap/traffic.py` with numpy's float32 arithmetic.
//

import Foundation

/// The 8-connected scipy.ndimage helpers the traffic layer uses (square n x n masks).
nonisolated enum NDImage8 {
    /// `binary_dilation(m, structure=ones((3, 3)), iterations=k)` (outside = False).
    static func dilate(_ m: [Bool], _ n: Int, iterations k: Int) -> [Bool] {
        var cur = m
        for _ in 0..<k {
            var out = cur
            for i in 0..<n {
                for j in 0..<n where cur[i * n + j] {
                    for di in -1...1 {
                        for dj in -1...1 {
                            let a = i + di, b = j + dj
                            if a >= 0, a < n, b >= 0, b < n { out[a * n + b] = true }
                        }
                    }
                }
            }
            cur = out
        }
        return cur
    }

    /// `label(m, structure=ones((3, 3)))`: labels 1... in raster order of each component's first pixel.
    static func label(_ m: [Bool], _ n: Int) -> (labels: [Int], count: Int) {
        var lab = [Int](repeating: 0, count: n * n)
        var next = 0
        var stack: [Int] = []
        for p in 0..<(n * n) where m[p] && lab[p] == 0 {
            next += 1
            lab[p] = next
            stack.append(p)
            while let q = stack.popLast() {
                let i = q / n, j = q % n
                for di in -1...1 {
                    for dj in -1...1 {
                        let a = i + di, b = j + dj
                        guard a >= 0, a < n, b >= 0, b < n else { continue }
                        let r = a * n + b
                        if m[r] && lab[r] == 0 { lab[r] = next; stack.append(r) }
                    }
                }
            }
        }
        return (lab, next)
    }
}

/// One strip of traffic: its implied surface and mix.
public nonisolated struct TrafficStrip: Sendable {
    public var surface: String
    public var counts: [Int]          // person, cyclist, vehicle
    public var seconds: Double
    public var strong: Bool
}

/// Surfaces from observed traffic (a phone rig): weighted presence of moving world tracks and the strips they imply.
// py: engine/worldmap/traffic.py:Traffic
public nonisolated final class Traffic: @unchecked Sendable {
    static let families = ["person", "cyclist", "vehicle"]
    static let maxStrips = 15
    let cfg: JSONValue
    let n: Int, cell: Double
    var grid: [[Float]]                 // (3, n * n)
    public var inferred: [UInt8]
    public var strip: [Int8]
    public var strong: [Bool]
    public var strips: [TrafficStrip] = []
    var pts: [[Double]] = []            // (tix, x, y, t, dt, w)
    var paths: [String: (ix: Int, last: Double?, n: Int)] = [:]
    var pathCount = 0
    var lastInfer = -Double.infinity
    var famOfIx: [Int: Int] = [:]
    public var clsOf: [String: Int] = [:]
    let r: Int
    let d2: [Float]

    init(_ tcfg: JSONValue, n: Int, cell: Double, names: [String]) {
        cfg = tcfg
        self.n = n
        self.cell = cell
        grid = [[Float]](repeating: [Float](repeating: 0, count: n * n), count: 3)
        inferred = [UInt8](repeating: MapKind.unknown, count: n * n)
        strip = [Int8](repeating: -1, count: n * n)
        strong = [Bool](repeating: false, count: n * n)
        var index: [String: Int] = [:]
        for (i, nm) in names.enumerated() where index[nm] == nil { index[nm] = i }
        for (label, name) in tcfg.section("classes").items ?? [] {
            if let nm = name.string, let i = index[nm] { clsOf[label] = i }
        }
        r = max(1, Int(((tcfg["spreadCapM"].double ?? 0.6) / cell).rounded(.up)))
        var d: [Float] = []
        for yy in -r...r { for xx in -r...r { d.append(Float(yy * yy + xx * xx)) } }
        d2 = d
    }

    // py: engine/worldmap/traffic.py:enabled
    static func enabled(_ tcfg: JSONValue, phone: Bool) -> Bool {
        let mode = tcfg["mode"].string ?? "off"
        // v26.6.4: "on" (the new export) and the frozen file's "all" / "mobile" are the same; every run is a phone's
        _ = phone
        return mode == "on" || mode == "all" || mode == "mobile"
    }

    // py: engine/worldmap/traffic.py:classify
    static func classify(_ counts: [Int], _ tcfg: JSONValue) -> String? {
        let p = counts[0], c = counts[1], v = counts[2]
        let tot = p + c + v
        if tot <= 0 { return nil }
        if Double(v) >= (tcfg["roadShare"].double ?? 0.6) * Double(tot) { return "road" }
        if Double(c) >= (tcfg["bikeShare"].double ?? 0.6) * Double(tot) { return "bike lane" }
        if v == 0 && p + c > 0 { return "sidewalk" }
        return nil
    }

    /// The window moved: new cell (i, j) holds old cell (i + sy, j + sx).
    // py: engine/worldmap/traffic.py:Traffic.recentre
    func recentre(_ sy: Int, _ sx: Int) {
        grid = grid.map { Fusion.shift($0, n, sy, sx, Float(0)) }
        inferred = Fusion.shift(inferred, n, sy, sx, MapKind.unknown)
        strip = Fusion.shift(strip, n, sy, sx, Int8(-1))
        strong = Fusion.shift(strong, n, sy, sx, false)
    }

    // py: engine/worldmap/traffic.py:Traffic._weight
    func weight(_ row: JSONValue) -> Double {
        guard let sig = row["sigmaM"].double else { return 0.0 }
        if sig > (cfg["maxSigmaM"].double ?? 2.0) { return 0.0 }
        if row["trusted"].truthy { return 1.0 }
        let ref = cfg["sigmaRefM"].double ?? 0.5
        let q = ref / max(sig, 1e-6)
        return min(1.0, max(cfg["minWeight"].double ?? 0.1, q * q))
    }

    /// Adds the seen, moving world tracks of one frame, placed from the map's own pose.
    // py: engine/worldmap/traffic.py:Traffic.deposit
    @discardableResult
    func deposit(_ t: Double, _ rows: [JSONValue]?, _ pose: (Double, Double, Double), _ x0: Double, _ y0: Double) -> Int {
        guard let rows, !rows.isEmpty else { return 0 }
        let vmin = cfg["minSpeedMps"].double ?? 0.3
        let maxDt = cfg["maxDtS"].double ?? 1.0, firstDt = cfg["firstDtS"].double ?? 0.15
        let spreadCap = cfg["spreadCapM"].double ?? 0.6
        let maxPts = cfg["maxPathPoints"].int ?? 600
        var done = 0
        let th = radians(pose.2)
        let sn = sin(th), cs = cos(th)
        for row in rows {
            guard let fam = row["family"].string, let fi = Traffic.families.firstIndex(of: fam), !row["trackId"].isNull else { continue }
            if row["state"].string == "dropped" || row["fwd"].isNull || row["right"].isNull { continue }
            guard let speed = row["speedMps"].double, speed >= vmin else { continue }
            let w = weight(row)
            if w <= 0.0 { continue }
            let tid = Traffic.pyStr(row["id"])
            var ent = paths[tid] ?? (ix: pathCount, last: nil, n: 0)
            if paths[tid] == nil { famOfIx[ent.ix] = fi; pathCount += 1 }
            let dt = ent.last == nil ? firstDt : min(max(t - (ent.last ?? t), 0.0), maxDt)
            ent.last = t
            let fw = row["fwd"].double ?? 0, rt = row["right"].double ?? 0
            let x = pose.0 + sn * fw + cs * rt, y = pose.1 + cs * fw - sn * rt
            if ent.n < maxPts {
                pts.append([Double(ent.ix), x, y, t, dt, w])
                ent.n += 1
            }
            paths[tid] = ent
            let rad = min(max(row["sigmaM"].double ?? 0.0, 2.0 * cell), spreadCap)
            let ci = Int(((y - y0) / cell).rounded(.down)), cj = Int(((x - x0) / cell).rounded(.down))
            let i0 = max(0, ci - r), i1 = min(n, ci + r + 1), j0 = max(0, cj - r), j1 = min(n, cj + r + 1)
            if i1 <= i0 || j1 <= j0 { continue }
            let lim = Float((rad / cell) * (rad / cell) + 0.5)
            let add = Float(w * dt)
            let side = 2 * r + 1
            for i in i0..<i1 {
                for j in j0..<j1 where d2[(i - ci + r) * side + (j - cj + r)] <= lim {
                    grid[fi][i * n + j] += add
                }
            }
            done += 1
        }
        return done
    }

    /// Python `str(x)` of a JSON id (an int prints without a fraction).
    static func pyStr(_ v: JSONValue) -> String {
        switch v {
        case .number(let s): return s
        case .string(let s): return s
        case .null: return "None"
        default: return v.canonical
        }
    }

    /// (Re)builds the strips every `inferEveryS` seconds. True when it ran.
    // py: engine/worldmap/traffic.py:Traffic.infer
    @discardableResult
    func infer(_ t: Double, _ x0: Double, _ y0: Double, force: Bool = false) -> Bool {
        if !force && t - lastInfer < (cfg["inferEveryS"].double ?? 1.0) { return false }
        lastInfer = t
        inferred = [UInt8](repeating: MapKind.unknown, count: n * n)
        strip = [Int8](repeating: -1, count: n * n)
        strong = [Bool](repeating: false, count: n * n)
        strips = []
        let cellMin = Float(cfg["cellMinS"].double ?? 0.3)
        let core = (0..<(n * n)).map { (grid[0][$0] + grid[1][$0]) + grid[2][$0] >= cellMin }
        if !core.contains(true) { return true }
        let join = cfg["joinCells"].int ?? 3
        let joined = NDImage8.dilate(core, n, iterations: max(1, join))
        let (lab, nl) = NDImage8.label(joined, n)
        if nl == 0 || pts.isEmpty { return true }
        var plab = [Int](repeating: 0, count: pts.count)
        for (k, p) in pts.enumerated() {
            let ii = Int(((p[2] - y0) / cell).rounded(.down)), jj = Int(((p[1] - x0) / cell).rounded(.down))
            if ii >= 0, ii < n, jj >= 0, jj < n { plab[k] = lab[ii * n + jj] }
        }
        let minCells = cfg["minCells"].int ?? 20
        var sizes = [Int](repeating: 0, count: nl + 1)
        for p in 0..<(n * n) where core[p] { sizes[lab[p]] += 1 }
        var found: [(TrafficStrip, [Bool])] = []
        for lb in Set(plab.filter { $0 > 0 }).sorted() {
            if sizes[lb] < minCells { continue }
            let sel = pts.indices.filter { plab[$0] == lb }.map { pts[$0] }
            if let res = stripInfo(lb, lab, core, sel, x0, y0) { found.append(res) }
        }
        // a stable sort by the descending number of distinct tracks
        found = found.enumerated().sorted {
            let a = $0.element.0.counts.reduce(0, +), b = $1.element.0.counts.reduce(0, +)
            return a != b ? a > b : $0.offset < $1.offset
        }.map(\.element)
        let fill = max(0, pyRoundInt((cfg["fillM"].double ?? 0.3) / cell))
        let order = Array(found.prefix(Traffic.maxStrips))
        for (k, (info, cellsMask)) in order.enumerated().reversed() {
            var area = cellsMask
            if fill > 0 { area = zip(NDImage8.dilate(area, n, iterations: fill), joined).map { $0 && $1 } }
            let cid = clsOf[info.surface]
            for p in 0..<(n * n) where area[p] {
                strip[p] = Int8(k)
                if let cid {
                    inferred[p] = UInt8(cid)
                    if info.strong { strong[p] = true }
                }
            }
        }
        strips = order.map(\.0)
        return true
    }

    /// The strip of component `lb`: nil unless it is long, continuous, travelled along, and seen enough.
    // py: engine/worldmap/traffic.py:Traffic._strip_info
    func stripInfo(_ lb: Int, _ lab: [Int], _ core: [Bool], _ pts0: [[Double]], _ x0: Double, _ y0: Double)
        -> (TrafficStrip, [Bool])? {
        let mask = (0..<(n * n)).map { lab[$0] == lb && core[$0] }
        var px: [Double] = [], py: [Double] = []
        for p in 0..<(n * n) where mask[p] {
            px.append(x0 + (Double(p % n) + 0.5) * cell)
            py.append(y0 + (Double(p / n) + 0.5) * cell)
        }
        if px.count < (cfg["minCells"].int ?? 20) { return nil }
        let cx = NP.mean(px), cy = NP.mean(py)
        let ux = px.map { $0 - cx }, uy = py.map { $0 - cy }
        // np.cov (ddof 1, re-centred) and the principal axis of the symmetric 2 x 2 matrix
        let mx = NP.mean(ux), my = NP.mean(uy)
        let m = Double(ux.count - 1)
        var sxx = 0.0, sxy = 0.0, syy = 0.0
        for i in ux.indices {
            let a = ux[i] - mx, b = uy[i] - my
            sxx += a * a; sxy += a * b; syy += b * b
        }
        sxx /= m; sxy /= m; syy /= m
        let lam = 0.5 * (sxx + syy) + sqrt(0.25 * (sxx - syy) * (sxx - syy) + sxy * sxy)
        var ax = abs(sxy) > 1e-300 ? (lam - syy, sxy) : (sxx >= syy ? (1.0, 0.0) : (0.0, 1.0))
        let nrm = hypot(ax.0, ax.1)
        ax = (ax.0 / nrm, ax.1 / nrm)
        let along = ux.indices.map { ux[$0] * ax.0 + uy[$0] * ax.1 }
        let across = ux.indices.map { -ux[$0] * ax.1 + uy[$0] * ax.0 }
        let length = NP.percentile(along, 99) - NP.percentile(along, 1)
        let width = NP.percentile(across, 95) - NP.percentile(across, 5)
        if length < (cfg["minLengthM"].double ?? 4.0) { return nil }
        if width > (cfg["maxWidthM"].double ?? 8.0) || length < (cfg["minElongation"].double ?? 1.5) * width { return nil }
        let amin = along.min() ?? 0
        let bins = along.map { Int((($0 - amin) / 0.5).rounded(.down)) }
        var occ = [Bool](repeating: false, count: (bins.max() ?? 0) + 1)
        for b in bins { occ[b] = true }
        let continuity = Double(occ.filter { $0 }.count) / Double(occ.count)
        var gap = 0.0, run = 0.0
        for o in occ {
            run = o ? 0.0 : run + 0.5
            gap = max(gap, run)
        }
        if continuity < (cfg["continuity"].double ?? 0.85) || gap > (cfg["maxGapM"].double ?? 1.5) { return nil }
        var counts = [0, 0, 0]
        var secs = 0.0
        var aligned = 0, used = 0
        let minPts = cfg["minTrackPoints"].int ?? 3
        let minTravel = cfg["minTravelM"].double ?? 1.5
        let pts = pts0.enumerated().sorted {
            let a = $0.element, b = $1.element
            if a[0] != b[0] { return a[0] < b[0] }
            if a[3] != b[3] { return a[3] < b[3] }
            return $0.offset < $1.offset
        }.map(\.element)
        var g0 = 0
        while g0 < pts.count {
            var g1 = g0
            while g1 < pts.count && pts[g1][0] == pts[g0][0] { g1 += 1 }
            let q = Array(pts[g0..<g1])
            g0 = g1
            if q.count < minPts { continue }
            let k = max(1, q.count / 3)
            let dx = NP.mean(q.suffix(k).map { $0[1] }) - NP.mean(q.prefix(k).map { $0[1] })
            let dy = NP.mean(q.suffix(k).map { $0[2] }) - NP.mean(q.prefix(k).map { $0[2] })
            let trav = hypot(dx, dy)
            if trav < minTravel { continue }
            counts[famOfIx[Int(q[0][0])] ?? 0] += 1
            used += 1
            secs += NP.pairwiseSum(q.map { $0[4] * $0[5] }[...])
            if abs((dx * ax.0 + dy * ax.1) / trav) >= (cfg["alignCos"].double ?? 0.7) { aligned += 1 }
        }
        if used < (cfg["minTracks"].int ?? 3) || secs < (cfg["minSeconds"].double ?? 6.0) { return nil }
        if Double(aligned) < (cfg["alignFrac"].double ?? 0.6) * Double(used) { return nil }
        guard let surface = Traffic.classify(counts, cfg) else { return nil }
        let strongS = used >= (cfg["strongTracks"].int ?? 8) && continuity >= (cfg["strongContinuity"].double ?? 0.9)
        return (TrafficStrip(surface: surface, counts: counts, seconds: pyRound(secs, 1), strong: strongS), mask)
    }

    /// Dominant family code of every cell: 0 none, 1 person, 2 cyclist, 3 vehicle.
    // py: engine/worldmap/traffic.py:Traffic.dominant
    func dominant() -> [UInt8] {
        let lim = Float((cfg["cellMinS"].double ?? 0.3) * 0.5)
        return (0..<(n * n)).map { p in
            let a = grid[0][p], b = grid[1][p], c = grid[2][p]
            let tot = (a + b) + c
            var k = 0
            if b > a { k = 1 }
            if c > (k == 0 ? a : b) { k = 2 }
            return tot >= lim ? UInt8(k + 1) : 0
        }
    }
}

/// World-frame float32 class votes (`windowM` square of `cellM` cells, recentred), plus an observation count.
// py: engine/worldmap/fusion.py:Fusion
public nonisolated final class Fusion: @unchecked Sendable {
    let cfg: JSONValue
    let cell: Double
    public let n: Int
    let lam: Double
    let conflict: Double, voteCap: Double
    let confront: Bool
    let floor: Double, full: Double
    public let classes: [UInt8]
    let isSurface: [Bool]
    let lut: [Int]
    let surfLayers: [Int], objLayers: [Int]
    var votes: [[Float]]               // (K, n * n)
    var count: [UInt16]
    public var x0: Double, y0: Double
    var tBase = 0.0
    public var tr: Traffic?
    public var lastTraffic: (packed: [UInt8], table: [[UInt8]])?
    var names: [String] = []
    var grp: [Int] = []
    var void: [Bool] = []

    init(_ cfg: JSONValue, kind: [UInt8], present: [Int], startXY: (Double, Double), names: [String]?, traffic: Bool) {
        self.cfg = cfg
        cell = cfg["cellM"].double ?? 0.1
        n = pyRoundInt((cfg["windowM"].double ?? 64) / cell)
        let decayMode = cfg["decay"].string ?? "time"
        lam = decayMode == "time" ? log(2.0) / (cfg["halfLifeSeconds"].double ?? 1) : 0.0
        precondition(lam == 0.0, "worldmap: decay time is not ported")
        conflict = cfg["conflictFactor"].double ?? 1.0
        voteCap = cfg["voteCap"].double ?? 0.0
        confront = conflict < 1.0 || voteCap > 0.0
        floor = cfg["weightFloor"].double ?? 0.25
        full = cfg["confFullWeight"].double ?? 3
        var keep = present.filter { kind[$0] == WorldmapKinds.surface || kind[$0] == WorldmapKinds.object }
        if keep.isEmpty { keep = [0] }
        classes = keep.map { UInt8($0) }
        let isS = keep.map { kind[$0] == WorldmapKinds.surface }
        isSurface = isS
        var l = [Int](repeating: -1, count: 256)
        for (k, c) in keep.enumerated() { l[c] = k }
        lut = l
        surfLayers = isS.indices.filter { isS[$0] }
        objLayers = isS.indices.filter { !isS[$0] }
        let nn = n
        votes = [[Float]](repeating: [Float](repeating: 0, count: nn * nn), count: max(1, keep.count))
        count = [UInt16](repeating: 0, count: nn * nn)
        x0 = startXY.0 - Double(nn) * cell / 2.0
        y0 = startXY.1 - Double(nn) * cell / 2.0
        if traffic, let names, cfg["traffic"].truthy {
            tr = Traffic(cfg["traffic"], n: n, cell: cell, names: names)
            self.names = names
            var g = [Int](repeating: -1, count: 256)
            for (gi, (_, members)) in (cfg["traffic"].section("groups").items ?? []).enumerated() {
                for m in members.strings ?? [] { if let i = names.firstIndex(of: m) { g[i] = gi } }
            }
            grp = g
            let unsure = Set(cfg["traffic"]["unsureClasses"].strings ?? [])
            void = names.map { unsure.contains($0) } + [Bool](repeating: false, count: max(0, 256 - names.count))
        }
    }

    /// `new[i, j] = old[i + sy, j + sx]` (fill outside).
    static func shift<T>(_ a: [T], _ n: Int, _ sy: Int, _ sx: Int, _ fill: T) -> [T] {
        var out = [T](repeating: fill, count: n * n)
        let i0 = max(0, -sy), i1 = min(n, n - sy), j0 = max(0, -sx), j1 = min(n, n - sx)
        if i1 > i0 && j1 > j0 {
            for i in i0..<i1 { for j in j0..<j1 { out[i * n + j] = a[(i + sy) * n + j + sx] } }
        }
        return out
    }

    /// Deposits one frame's world tracks and (every `inferEveryS`) rebuilds the strips.
    // py: engine/worldmap/fusion.py:Fusion.traffic_update
    public func trafficUpdate(_ t: Double, _ rows: [JSONValue]?, _ pose: (Double, Double, Double)) {
        guard let tr else { return }
        tr.deposit(t, rows, pose, x0, y0)
        tr.infer(t, x0, y0)
    }

    // py: engine/worldmap/fusion.py:Fusion._recentre
    func recentre(_ x: Double, _ y: Double, marginM: Double = 22.0) {
        let half = Double(n) * cell / 2.0
        let cx = x0 + half, cy = y0 + half
        if abs(x - cx) <= half - marginM && abs(y - cy) <= half - marginM { return }
        let sx = pyRoundInt((x - cx) / cell), sy = pyRoundInt((y - cy) / cell)
        votes = votes.map { Fusion.shift($0, n, sy, sx, Float(0)) }
        count = Fusion.shift(count, n, sy, sx, UInt16(0))
        x0 += Double(sx) * cell
        y0 += Double(sy) * cell
        tr?.recentre(sy, sx)
    }

    /// (world row, world column) of an ego point seen from `pose`.
    // py: engine/worldmap/fusion.py:Fusion._ego_to_world_idx
    @inline(__always)
    func egoToWorldIdx(_ fwd: Double, _ right: Double, _ s: Double, _ c: Double, _ pose: (Double, Double, Double)) -> (Int, Int) {
        let wx = pose.0 + s * fwd + c * right
        let wy = pose.1 + c * fwd - s * right
        return (Int(((wy - y0) / cell).rounded(.down)), Int(((wx - x0) / cell).rounded(.down)))
    }

    /// Inverse mapping: every world cell of the ego window's bounding box looks up the observation cell it falls in.
    // py: engine/worldmap/fusion.py:Fusion.update
    public func update(_ t: Double, _ pose: (Double, Double, Double), _ obs: [UInt8], _ w: [Float], _ ob: Observer) {
        recentre(pose.0, pose.1)
        let x = pose.0, y = pose.1, th = radians(pose.2)
        let s = sin(th), c = cos(th)
        let size = ob.size
        let fLo = Double(ob.orow - size) * cell, fHi = Double(ob.orow) * cell
        let rLo = Double(-ob.oc) * cell, rHi = Double(size - ob.oc) * cell
        var wxs: [Double] = [], wys: [Double] = []
        for f in [fLo, fHi] { for r in [rLo, rHi] { wxs.append(x + s * f + c * r); wys.append(y + c * f - s * r) } }
        let j0 = max(0, Int((((wxs.min() ?? 0) - x0) / cell).rounded(.down)))
        let j1 = min(n, Int((((wxs.max() ?? 0) - x0) / cell).rounded(.up)))
        let i0 = max(0, Int((((wys.min() ?? 0) - y0) / cell).rounded(.down)))
        let i1 = min(n, Int((((wys.max() ?? 0) - y0) / cell).rounded(.up)))
        if i1 <= i0 || j1 <= j0 { return }
        var ii: [Int] = [], jj: [Int] = [], rows: [Int] = [], cols: [Int] = [], inb: [Bool] = []
        let cnt = (i1 - i0) * (j1 - j0)
        ii.reserveCapacity(cnt); jj.reserveCapacity(cnt); rows.reserveCapacity(cnt); cols.reserveCapacity(cnt)
        for i in i0..<i1 {
            for j in j0..<j1 {
                let dx = x0 + (Double(j) + 0.5) * cell - x
                let dy = y0 + (Double(i) + 0.5) * cell - y
                let fwd = dx * s + dy * c
                let right = dx * c - dy * s
                let col = Int((Double(ob.oc) + right / cell + 0.5).rounded(.down))
                let row = Int((Double(ob.orow) - fwd / cell + 0.5).rounded(.down))
                inb.append(col >= 0 && col < size && row >= 0 && row < size)
                ii.append(i); jj.append(j)
                rows.append(min(max(row, 0), size - 1)); cols.append(min(max(col, 0), size - 1))
            }
        }
        clearStaleObjects(obs, ob, rows, cols, ii, jj, inb, ob.lastHorizon)
        cutHiddenSurfaces(ob, rows, cols, ii, jj, inb)
        var ks: [Int] = [], ia: [Int] = [], ja: [Int] = [], amp: [Float] = []
        for q in ii.indices where inb[q] {
            let p = rows[q] * size + cols[q]
            let cls = obs[p]
            guard cls != MapKind.unknown else { continue }
            let k = lut[Int(cls)]
            guard k >= 0 else { continue }
            ks.append(k); ia.append(ii[q]); ja.append(jj[q]); amp.append(w[p] * Float(1.0))
        }
        if ks.isEmpty { return }
        if confront {
            addConfronted(ks, ia, ja, amp, 1.0)
        } else {
            for q in ks.indices { votes[ks[q]][ia[q] * n + ja[q]] += amp[q] }
        }
        for q in ia.indices { count[ia[q] * n + ja[q]] &+= 1 }
    }

    /// The new votes at the SEEN world cells: the other classes of the same layer group x `conflictFactor`, then the
    /// group's total capped at `voteCap` (float32, as numpy).
    // py: engine/worldmap/fusion.py:Fusion._add_confronted
    func addConfronted(_ ks: [Int], _ ia: [Int], _ ja: [Int], _ a: [Float], _ scale: Double) {
        let conf32 = Float(conflict)
        let cap32 = Float(voteCap * scale)
        for layers in [surfLayers, objLayers] where !layers.isEmpty {
            let inGroup = Set(layers)
            for q in ks.indices where inGroup.contains(ks[q]) {
                let p = ia[q] * n + ja[q]
                var v = layers.map { votes[$0][p] }
                let pos = layers.firstIndex(of: ks[q]) ?? 0
                if conflict < 1.0 {
                    let own = v[pos]
                    for l in v.indices { v[l] *= conf32 }
                    v[pos] = own
                }
                v[pos] += a[q]
                if voteCap > 0.0 {
                    var tot: Float = 0
                    for l in v.indices { tot = l == 0 ? v[0] : tot + v[l] }
                    let f = min(Float(1.0), cap32 / max(tot, Float(1e-12)))
                    for l in v.indices { v[l] *= f }
                }
                for (l, layer) in layers.enumerated() { votes[layer][p] = v[l] }
            }
        }
    }

    /// The stored winning surface class (UNKNOWN where the map has none with at least `minVotes`) at ego points.
    // py: engine/worldmap/fusion.py:Fusion.surface_at
    public func surfaceAt(_ pose: (Double, Double, Double), _ fwd: [Double], _ right: [Double], _ t: Double,
                          _ minVotes: Double) -> [UInt8] {
        if surfLayers.isEmpty { return [UInt8](repeating: MapKind.unknown, count: fwd.count) }
        let th = radians(pose.2)
        let s = sin(th), c = cos(th)
        let mv = Float(minVotes)
        return fwd.indices.map { q in
            let (iy, ix) = egoToWorldIdx(fwd[q], right[q], s, c, pose)
            let inside = iy >= 0 && iy < n && ix >= 0 && ix < n
            let p = min(max(iy, 0), n - 1) * n + min(max(ix, 0), n - 1)
            var tot: Float = 0, best = 0, bestV = -Float.infinity
            for (l, layer) in surfLayers.enumerated() {
                let v = votes[layer][p]
                tot = l == 0 ? v : tot + v
                if v > bestV { bestV = v; best = l }
            }
            return inside && tot * Float(1.0) > mv ? classes[surfLayers[best]] : MapKind.unknown
        }
    }

    /// A world cell the frame sees as a surface loses `1 - objectClearFactor` of its object votes, except near a cell
    /// the frame writes as an object, and except a band at the bottom edge of the image.
    // py: engine/worldmap/fusion.py:Fusion._clear_stale_objects
    func clearStaleObjects(_ obs: [UInt8], _ ob: Observer, _ row: [Int], _ col: [Int], _ ii: [Int], _ jj: [Int],
                           _ ok: [Bool], _ frameHorizon: Double?) {
        let f = cfg["objectClearFactor"].double ?? 1.0
        if f >= 1.0 || objLayers.isEmpty { return }
        let size = ob.size
        let kgrid = obs.map { ob.kind[Int($0)] }
        var near = (0..<(size * size)).map { kgrid[$0] == WorldmapKinds.object && obs[$0] != MapKind.unknown }
        let m = pyRoundInt((cfg["objectClearMarginM"].double ?? 0.3) / cell)
        for _ in 0..<m { near = Observer.box3(near, size) }
        var clear = (0..<(size * size)).map { kgrid[$0] == WorldmapKinds.surface && obs[$0] != MapKind.unknown }
        if let rc = ob.rayClear { for p in clear.indices where rc[p] { clear[p] = true } }
        var dBottom = 0.0
        if let fh = frameHorizon {
            dBottom = GroundGeom.groundPoint(ob.geo, Double(ob.gh), Double(ob.gw) / 2.0, fh, camH: ob.camH).fwd
            if !dBottom.isFinite { dBottom = 0.0 }
        }
        let lim = dBottom + (cfg["objectClearBottomM"].double ?? 0.5)
        for p in clear.indices { clear[p] = clear[p] && !near[p] && ob.fwd[p] >= lim }
        let f32 = Float(f)
        for q in ii.indices where ok[q] && clear[row[q] * size + col[q]] {
            let p = ii[q] * n + jj[q]
            for k in objLayers { votes[k][p] *= f32 }
        }
    }

    /// A world cell that maps to an ego cell hidden behind a building loses `1 - surfaceHiddenFactor` of its surface
    /// votes.
    // py: engine/worldmap/fusion.py:Fusion._cut_hidden_surfaces
    func cutHiddenSurfaces(_ ob: Observer, _ row: [Int], _ col: [Int], _ ii: [Int], _ jj: [Int], _ ok: [Bool]) {
        let f = cfg["surfaceHiddenFactor"].double ?? 1.0
        guard let hid = ob.rayHidden, f < 1.0 else { return }
        let f32 = Float(f)
        for q in ii.indices where ok[q] && hid[row[q] * ob.size + col[q]] {
            let p = ii[q] * n + jj[q]
            for k in surfLayers { votes[k][p] *= f32 }
        }
    }

    /// The traffic layer may replace the map's surface here (unsure segmentation), never on an object.
    // py: engine/worldmap/fusion.py:Fusion._replaceable
    func replaceable(_ v: [Float], _ p: Int, _ inside: Bool) -> Bool {
        guard let tr else { return false }
        let c = tr.cfg
        guard tr.inferred[p] != MapKind.unknown, inside else { return false }
        if surfLayers.isEmpty { return true }
        let sub = surfLayers.map { v[$0] }
        var raw: Float = 0, top = 0
        for (l, x) in sub.enumerated() {
            raw = l == 0 ? x : raw + x
            if x > sub[top] { top = l }
        }
        let topV = sub[top]
        let share = topV / max(raw, Float(1e-12))
        let known = raw * Float(1.0) > Float(floor)
        let cid = Int(classes[surfLayers[top]])
        let limit = tr.strong[p] ? (c["strongMaxShare"].double ?? 0.8) : (c["maxShare"].double ?? 0.6)
        var unsure = !known || Double(share) < limit || void[cid]
        if sub.count > 1 {
            let second = sub.sorted()[sub.count - 2]
            var sec = 0, secV = -Float.infinity
            for (l, x) in sub.enumerated() {
                let y = x == topV ? Float(-1.0) : x
                if y > secV { secV = y; sec = l }
            }
            let secCls = Int(classes[surfLayers[sec]])
            let g1 = grp[cid], g2 = grp[secCls]
            let split = known && g1 >= 0 && g2 >= 0 && g1 != g2
                && Double(second) >= (c["splitShare"].double ?? 0.25) * Double(raw)
            unsure = unsure || split
        }
        if let keep = c["keepGroup"].string, let gid = (c.section("groups").items ?? []).firstIndex(where: { $0.key == keep }) {
            let roadName = c["classes"]["road"].string
            let roadCls = roadName.flatMap { names.firstIndex(of: $0) } ?? -1
            if known && grp[cid] == gid && Int(tr.inferred[p]) != roadCls { unsure = false }
        }
        return unsure
    }

    /// The fused map in the ego frame: (classes, conf, surface layer, object layer).
    // py: engine/worldmap/fusion.py:Fusion.snapshot
    public func snapshot(_ t: Double, _ pose: (Double, Double, Double), _ ob: Observer)
        -> (classes: [UInt8], conf: [UInt8], surface: [UInt8], object: [UInt8]) {
        let size = ob.size
        let th = radians(pose.2)
        let s = sin(th), c = cos(th)
        let floor32 = Float(floor), full32 = Float(full)
        let win = cfg["objectWinShare"].double ?? 0.0
        let win32 = Float(win)
        let useWin = win > 0.0 && !objLayers.isEmpty && !surfLayers.isEmpty
        let K = votes.count
        var classesOut = [UInt8](repeating: MapKind.unknown, count: size * size)
        var conf = [UInt8](repeating: 0, count: size * size)
        var surf = classesOut, objs = classesOut
        var iyA = [Int](repeating: 0, count: size * size), ixA = iyA, inA = [Bool](repeating: false, count: size * size)
        var rep = [Bool](repeating: false, count: size * size)
        var v = [Float](repeating: 0, count: K)
        let domAll = tr?.dominant()
        for p in 0..<(size * size) {
            let (iy0, ix0) = egoToWorldIdx(ob.fwd[p], ob.right[p], s, c, pose)
            let inside = iy0 >= 0 && iy0 < n && ix0 >= 0 && ix0 < n
            let iy = min(max(iy0, 0), n - 1), ix = min(max(ix0, 0), n - 1)
            iyA[p] = iy; ixA[p] = ix; inA[p] = inside
            let q = iy * n + ix
            var vsum: Float = 0, top = 0
            for k in 0..<K {
                v[k] = votes[k][q]
                vsum = k == 0 ? v[k] : vsum + v[k]
                if v[k] > v[top] { top = k }
            }
            let total = vsum * Float(1.0)
            let share = v[top] / max(vsum, Float(1e-12))
            let known = inside && total > floor32
            var cls = known ? classes[top] : MapKind.unknown
            var cf: Float = known ? Float(255.0) * min(Float(1.0), total / full32) * share : 0
            if useWin {
                var oRaw: Float = 0, oTop = 0
                for (l, k) in objLayers.enumerated() {
                    oRaw = l == 0 ? v[k] : oRaw + v[k]
                    if v[k] > v[objLayers[oTop]] { oTop = l }
                }
                let oDec = oRaw * Float(1.0)
                if inside && oDec > floor32 && oRaw >= win32 * max(vsum, Float(1e-12)) && isSurface[top] {
                    let oShare = v[objLayers[oTop]] / max(oRaw, Float(1e-12))
                    cls = classes[objLayers[oTop]]
                    cf = Float(255.0) * min(Float(1.0), oDec / full32) * oShare
                }
            }
            // the separate layers
            for (sel, isS) in [(surfLayers, true), (objLayers, false)] where !sel.isEmpty {
                var ssum: Float = 0, st = 0
                for (l, k) in sel.enumerated() {
                    ssum = l == 0 ? v[k] : ssum + v[k]
                    if v[k] > v[sel[st]] { st = l }
                }
                if inside && ssum * Float(1.0) > floor32 {
                    if isS { surf[p] = classes[sel[st]] } else { objs[p] = classes[sel[st]] }
                }
            }
            if let tr, replaceable(v, q, inside), ob.kind[Int(cls)] != WorldmapKinds.object {
                rep[p] = true
                let inf = tr.inferred[q]
                cls = inf
                cf = max(cf, Float(255.0 * (tr.cfg["inferredConf"].double ?? 0.6)))
                surf[p] = inf
            }
            classesOut[p] = cls
            conf[p] = UInt8(cf)
        }
        if let tr, let dom = domAll {
            var packed = [UInt8](repeating: 0, count: size * size)
            for p in 0..<(size * size) {
                let q = iyA[p] * n + ixA[p]
                let d: UInt8 = inA[p] ? dom[q] : 0
                let st = Int(tr.strip[q])
                let stv = inA[p] && st >= 0 ? st : 15
                packed[p] = UInt8(truncatingIfNeeded: Int(d) | (stv << 2) | ((rep[p] ? 1 : 0) << 6))
            }
            var table = [[UInt8]](repeating: [UInt8](repeating: 0, count: 5), count: 15)
            for (k, info) in tr.strips.prefix(15).enumerated() {
                table[k] = [UInt8(min(info.counts[0], 255)), UInt8(min(info.counts[1], 255)), UInt8(min(info.counts[2], 255)),
                            UInt8(tr.clsOf[info.surface] ?? 255), UInt8(min(Int(info.seconds), 255))]
            }
            lastTraffic = (packed, table)
        }
        return (classesOut, conf, surf, objs)
    }
}
