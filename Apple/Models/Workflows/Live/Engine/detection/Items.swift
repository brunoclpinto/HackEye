//
//  Items.swift
//  HackEye
//
//  engine/detection/items.py: the connected components of the item classes below the horizon, with their contact
//  geometry (`detect_items`), the person split (`split_people`) and the tree-trunk test (`tree_trunk`).
//  `lane_part_item` is not ported: the map's corridor covers the lane part (`roles.staticSource` "map" empties
//  `laneBaseClasses`, the frozen config).
//

import Foundation

/// A depth map on its own grid (row-major, NaN = none; float16 values widened).
public nonisolated struct DepthMap: Sendable {
    public let width: Int, height: Int
    public var data: [Float]
    public init(width: Int, height: Int, data: [Float]) { self.width = width; self.height = height; self.data = data }
    @inline(__always) public subscript(r: Int, c: Int) -> Float { data[r * width + c] }
}

public nonisolated enum Detection {

    /// One piece of a component: its pixels (image coordinates), its own cropped mask and the mask's origin.
    struct Piece {
        var rr: [Int], cc: [Int]
        var mask: [Bool], mw: Int, mh: Int
        var c0: Int, r0: Int
    }

    /// The median of the finite values of `a` (`np.nanmedian`); NaN when none.
    static func nanmedian(_ a: ArraySlice<Double>) -> Double {
        let v = a.filter { !$0.isNaN }
        return v.isEmpty ? .nan : NP.median(v)
    }

    /// Cuts a person component wider than one person at its distance into one piece per person (valleys between
    /// heads, depth jumps, depth ratios); nil when nothing is cut.
    // py: engine/detection/items.py:split_people
    static func splitPeople(_ comp: [Bool], w: Int, h: Int, r0: Int, c0: Int, geo: FrameGeo, cfg: JSONValue,
                            dmap: DepthMap?, minPixels: Double, full: (mask: [Bool], w: Int, h: Int, c0: Int, r0: Int),
                            ratioDmap: DepthMap?) -> [Piece]? {
        let gh = geo.gh, gw = geo.gw
        var rowsA: [Int] = [], colsA: [Int] = []
        for r in 0..<h { for c in 0..<w where comp[r * w + c] { rowsA.append(r + r0); colsA.append(c + c0) } }
        let (row, col) = GroundGeom.bottomPoint(rowsA, colsA, [Bool](repeating: true, count: rowsA.count), gw)
        guard let dist = GroundGeom.groundDist(geo, Double(row + 1) / Double(gh), Double(col)), dist > 0 else { return nil }
        let pxM = geo.f / dist
        let one = (cfg["personWidthM"].double ?? 0.55) * pxM
        if Double(w) <= (cfg["splitWidthFactor"].double ?? 1.4) * one { return nil }
        let minW = max(cfg["minPiecePx"].double ?? 3.0, (cfg["minPieceM"].double ?? 0.25) * pxM)
        if Double(w) < 2 * minW + 2 { return nil }
        // the profile of the whole person, heads included
        var top = [Double](repeating: 0, count: w)
        for c in 0..<w {
            let ci = c + c0 - full.c0
            var ftop = Double.nan
            if ci >= 0 && ci < full.w {
                for r in 0..<full.h where full.mask[r * full.w + ci] { ftop = Double(r + full.r0); break }
            }
            var ctop = Double.nan
            for r in 0..<h where comp[r * w + c] { ctop = Double(r + r0); break }
            let img = ftop.isFinite ? ftop : ctop
            top[c] = img.isFinite ? img : Double(r0 + h)
        }
        let hProf = Double(r0 + h) - (top.min() ?? 0)
        let hgt = top.map { Double(gh) - $0 }
        let prom = max(cfg["valleyRows"].double ?? 2, (cfg["valleyFrac"].double ?? 0.08) * hProf)
        var cuts: [Int] = []
        let peaks = NDImage.findPeaks([0.0] + hgt + [0.0], prominence: prom, distance: max(1, Int(minW))).map { $0 - 1 }
        for (a, b) in zip(peaks.dropLast(), peaks.dropFirst()) {
            let seg = Array(hgt[a...b])
            let lo = seg.min()! + 1e-9
            let low = seg.indices.filter { seg[$0] <= lo }
            cuts.append(a + low[low.count / 2])
        }
        let ratio = ratioDmap != nil ? (cfg["depthRatio"].double ?? 0.0) : 0.0
        let jumpOn = dmap != nil && (cfg["splitDepthJumpM"].double ?? 0.0) > 0.0
        if jumpOn || ratio > 1.0 {
            let dsrc = (dmap ?? ratioDmap)!
            let dh = dsrc.height, dw = dsrc.width
            var dcol = [Double](repeating: .nan, count: w)
            for c in 0..<w {
                let dc = min(dw - 1, Int((Double(c + c0) + 0.5) / Double(gw) * Double(dw)))
                var v: [Double] = []
                for r in 0..<h where comp[r * w + c] {
                    let dr = min(dh - 1, Int((Double(r + r0) + 0.5) / Double(gh) * Double(dh)))
                    let x = Double(dsrc[dr, dc])
                    if x.isFinite && x > 0 { v.append(x) }
                }
                if !v.isEmpty { dcol[c] = NP.median(v) }
            }
            func anyFinite(_ s: ArraySlice<Double>) -> Bool { s.contains { $0.isFinite } }
            let g = max(1, Int((minW / 2.0).rounded(.toNearestOrEven)))
            let iMinW = Int(minW)
            if jumpOn {
                var jump = [Double](repeating: 0, count: w + 1)
                for b in 1..<w {
                    let l = dcol[max(0, b - g)..<b], r = dcol[b..<min(w, b + g)]
                    if anyFinite(l) && anyFinite(r) { jump[b] = abs(nanmedian(r) - nanmedian(l)) }
                }
                let thr = cfg["splitDepthJumpM"].double ?? 0.0
                for b in jump.indices where jump[b] >= thr {
                    let lo = max(0, b - iMinW), hi = min(w, b + iMinW + 1)
                    if jump[b] >= jump[lo..<hi].max()! - 1e-9 && !cuts.contains(b) { cuts.append(b) }
                }
            }
            if ratio > 1.0 {
                let gr = max(g, iMinW)
                var rat = [Double](repeating: 1, count: w + 1)
                for b in 1..<w {
                    let l = dcol[max(0, b - gr)..<b], r = dcol[b..<min(w, b + gr)]
                    if anyFinite(l) && anyFinite(r) {
                        let ml = nanmedian(l), mr = nanmedian(r)
                        if ml > 0 && mr > 0 { rat[b] = max(ml, mr) / min(ml, mr) }
                    }
                }
                for b in rat.indices where rat[b] >= ratio {
                    let lo = max(0, b - iMinW), hi = min(w, b + iMinW + 1)
                    if rat[b] >= rat[lo..<hi].max()! - 1e-9 && !cuts.contains(b) { cuts.append(b) }
                }
            }
        }
        cuts = Array(Set(cuts.filter { $0 > 0 && $0 < w })).sorted()
        while !cuts.isEmpty {  // merge pieces narrower than minPieceM into their narrower neighbour
            let edges = [0] + cuts + [w]
            let widths = zip(edges.dropFirst(), edges).map { Double($0 - $1) }
            let j = widths.indices.min { widths[$0] < widths[$1] }!  // the first minimum
            if widths[j] >= minW { break }
            let drop = j == 0 ? 0 : j == widths.count - 1 ? cuts.count - 1 : (widths[j - 1] <= widths[j + 1] ? j - 1 : j)
            cuts.remove(at: drop)
        }
        if cuts.isEmpty { return nil }
        let edges = [0] + cuts + [w]
        var out: [Piece] = []
        for (e0, e1) in zip(edges.dropLast(), edges.dropFirst()) {
            var m = [Bool](repeating: false, count: w * h)
            for r in 0..<h { for c in e0..<e1 { m[r * w + c] = comp[r * w + c] } }
            let (lab, n) = NDImage.label(m, width: w, height: h)
            if n == 0 { continue }
            if n > 1 {
                var counts = [Int](repeating: 0, count: n + 1)
                for l in lab { counts[Int(l)] += 1 }
                var best = 1
                for l in 1...n where counts[l] > counts[best] { best = l }
                m = lab.map { Int($0) == best }
            }
            var rr: [Int] = [], cc: [Int] = []
            for r in 0..<h { for c in 0..<w where m[r * w + c] { rr.append(r + r0); cc.append(c + c0) } }
            if Double(rr.count) < minPixels { continue }
            out.append(Piece(rr: rr, cc: cc, mask: m, mw: w, mh: h, c0: c0, r0: r0))
        }
        return out.count >= 2 ? out : nil
    }

    /// A `pole` component whose top meets a vegetation canopy (a tree trunk).
    // py: engine/detection/items.py:tree_trunk
    static func treeTrunk(_ grid: ClassGrid, _ vegId: Int, _ ref: FullRef, _ cfg: JSONValue) -> Bool {
        let gw = grid.width
        var cols: [Int] = []
        for c in ref.cols {
            if ref.rows.contains(where: { ref.labels.data[$0 * gw + c] == Int32(ref.label) }) { cols.append(c) }
        }
        if cols.isEmpty { return false }
        let top = ref.rows.lowerBound
        let lo = max(0, top - (cfg["gapRows"].int ?? 2) - 1)
        var hits = 0
        for c in cols where (lo...top).contains(where: { Int(grid.data[$0 * gw + c]) == vegId }) { hits += 1 }
        return Double(hits) / Double(cols.count) >= (cfg["minOverlap"].double ?? 0.5)
    }

    /// Components (per class, 4-connected, below the horizon) with contact geometry.
    // py: engine/detection/items.py:detect_items
    public static func detectItems(_ grid: ClassGrid, _ ids: ClassIds, _ geo: FrameGeo, _ config: JSONValue,
                                   dmap: DepthMap? = nil, ratioDmap: DepthMap? = nil,
                                   labels shared: DetectionLabels? = nil) -> [Item] {
        let gh = geo.gh, gw = geo.gw
        let minPixels = (config["minComponentFraction"].double ?? 0) * Double(gw) * Double(gh)
        let maxRange = config["geometry"]["maxRangeM"].double ?? 30
        var items: [Item] = []
        let laneBase = (config["roles"]["staticSource"].string ?? "image") == "map"
            ? [] : (config["roles"]["laneBaseClasses"].strings ?? [])
        precondition(laneBase.isEmpty, "roles.laneBaseClasses without the map source: lane_part_item is not ported")
        // v26.4.7: one bucketing pass for the grid, one labelling per class inside its own box, shared by both calls of
        // a frame (the labels depend only on the grid and the rows below the horizon)
        let lab = shared.flatMap { $0.matches(grid, geo.below) ? $0 : nil } ?? DetectionLabels(grid, geo.below)
        let splitCfg = config.section("personSplit")
        let splitOn = splitCfg["enabled"].bool ?? false
        let splitNames = Set(splitCfg["classes"].strings ?? ["person", "rider"])
        var treeCfg = config.section("tree")
        let treePole = treeCfg["poleClass"].string ?? "pole"
        let canopy = treeCfg["canopyClass"].string ?? "nature vegetation"
        let vegId = ids.names.firstIndex(of: canopy)
        if vegId == nil { treeCfg = .object(JSONObject()) }
        let cone = config["geometry"]["dangerConeFromM"].double
        let alongRatio = config["roles"]["alongPathRatio"].double ?? 0.5
        for group in Classes.itemGroups {
            for cid in ids.items[group] ?? [] {
                guard cid < 256, lab.belowCount[cid] > 0 else { continue }
                let (labels, objs) = lab.below(cid)
                for (k0, sl) in objs.enumerated() {
                    let k = Int32(k0 + 1)
                    let w = sl.cols.count, h = sl.rows.count
                    var comp = [Bool](repeating: false, count: w * h)
                    var rr: [Int] = [], cc: [Int] = []
                    for r in sl.rows {
                        for c in sl.cols where labels[r * gw + c] == k {
                            comp[(r - sl.rows.lowerBound) * w + (c - sl.cols.lowerBound)] = true
                            rr.append(r); cc.append(c)
                        }
                    }
                    if Double(rr.count) < minPixels { continue }
                    var pieces = [Piece(rr: rr, cc: cc, mask: comp, mw: w, mh: h, c0: sl.cols.lowerBound, r0: sl.rows.lowerBound)]
                    let (fl, fobj) = lab.full(cid)  // the same class without the horizon cut: heads above it
                    let fid = Int(fl.data[rr[0] * gw + cc[0]])
                    var fullRef: FullRef? = FullRef(labels: fl, rows: fobj[fid - 1].rows, cols: fobj[fid - 1].cols, label: fid)
                    if splitOn && splitNames.contains(ids.names[cid]) {
                        let fsl = fobj[fid - 1]
                        let fw = fsl.cols.count, fh = fsl.rows.count
                        var fm = [Bool](repeating: false, count: fw * fh)
                        for r in fsl.rows {
                            for c in fsl.cols { fm[(r - fsl.rows.lowerBound) * fw + c - fsl.cols.lowerBound] = fl.data[r * gw + c] == Int32(fid) }
                        }
                        if let split = splitPeople(comp, w: w, h: h, r0: sl.rows.lowerBound, c0: sl.cols.lowerBound, geo: geo,
                                                   cfg: splitCfg, dmap: dmap, minPixels: minPixels,
                                                   full: (fm, fw, fh, fsl.cols.lowerBound, fsl.rows.lowerBound),
                                                   ratioDmap: ratioDmap) {
                            pieces = split
                            fullRef = nil  // a piece of a group: its own shape
                        }
                    }
                    for p in pieces {
                        let rr = p.rr, cc = p.cc
                        let inLaneRegion = zip(rr, cc).map { geo.laneRegion[$0 * gw + $1] }
                        let inLane = zip(rr, cc).map { geo.lane[$0 * gw + $1] }
                        let everything = [Bool](repeating: true, count: rr.count)
                        let rmax = rr.max()!
                        let sel: [Bool], laneHit: Bool
                        if group == "feature" {
                            laneHit = inLane.contains(true)
                            sel = laneHit ? inLane : everything
                        } else {
                            // the contact point is the item's lowest pixel; "in the lane" only if that row touches the
                            // lane inside the walking region
                            sel = everything
                            laneHit = rr.indices.contains { rr[$0] == rmax && inLaneRegion[$0] }
                        }
                        var (row, col) = GroundGeom.bottomPoint(rr, cc, sel, gw)
                        if ids.names[cid] == "rider" {
                            // a rider's horizontal position is the middle of the wheels' row
                            let onRow = rr.indices.filter { rr[$0] == rmax }.map { cc[$0] }
                            col = (onRow.min()! + onRow.max()!) / 2
                        }
                        let contactY = Double(row + 1) / Double(gh)
                        guard let dist = GroundGeom.groundDist(geo, contactY, Double(col)), dist <= maxRange else { continue }
                        let touches = zip(rr, cc).contains { geo.regionDilated[$0 * gw + $1] }
                        // "runs along the path": its pixels with walking region directly below
                        var along = false
                        let baseRows = rr.indices.filter { geo.floorBelow[rr[$0] * gw + cc[$0]] }.map { rr[$0] }
                        if !baseRows.isEmpty {
                            let dFar = GroundGeom.groundDist(geo, Double(baseRows.min()! + 1) / Double(gh), Double(col))
                            let dNear = GroundGeom.groundDist(geo, Double(baseRows.max()! + 1) / Double(gh), Double(col))
                            if let dFar, let dNear, dFar != 0, dNear != 0 { along = dNear / dFar < alongRatio }
                        }
                        var cover = 0.0
                        let laneRowCount = (0..<gw).filter { geo.lane[row * gw + $0] }.count
                        if laneRowCount > 0 {
                            // a share of the FIXED lane width, not the cone
                            let widen = dist != 0 ? GroundGeom.dangerHalfM(dist, 1.0, cone) : 1.0
                            let onRow = rr.indices.filter { rr[$0] == row && inLane[$0] }.count
                            cover = Double(onRow) * widen / Double(laneRowCount)
                        }
                        let x = (Double(col) + 0.5) / Double(gw)
                        let bearing = Clock.bearingDeg(x, hfovDeg: geo.hfovDeg, projection: geo.projection, lens: geo.cam)
                        let name = ids.names[cid]
                        var isTree = false
                        if (treeCfg["enabled"].bool ?? false), group == "static", name == treePole, let ref = fullRef, let v = vegId {
                            isTree = treeTrunk(grid, v, ref, treeCfg)
                        }
                        let cq = Clock.clockQuarter(bearing)
                        let main = Item(
                            group: group, className: name,
                            bbox: [Double(cc.min()!) / Double(gw), Double(rr.min()!) / Double(gh),
                                   Double(cc.max()! + 1) / Double(gw), Double(rmax + 1) / Double(gh)],
                            contactY: contactY, distanceM: dist,
                            lateralM: GroundGeom.lateralOf(geo, Double(row) + 1.0, Double(col), dist) + geo.lateralOffsetM,
                            bearing: bearing, clock: Clock.clockFromBearing(bearing), pan: Clock.panFromBearing(bearing),
                            areaFrac: Double(rr.count) / Double(gh * gw), clipped: rmax == gh - 1, touches: touches,
                            laneHit: laneHit, alongPath: along, laneCover: cover, clockQ: cq, clockText: Clock.clockText(cq))
                        main.contactYRaw = contactY
                        main.areaM2 = Double(rr.count) * ((dist / geo.f) * (dist / geo.f))
                        main.people = ids.people.contains(name)
                        main.fast = ids.fast.contains(name)
                        main.thin = ids.thin.contains(name)
                        main.landmark = ids.landmark.contains(name)
                        main.baseRow = row
                        main.baseCol = col
                        main.shape = ItemShape(mask: p.mask, width: p.mw, height: p.mh, col0: p.c0, row0: p.r0)
                        main.fullRef = fullRef
                        main.tree = isTree
                        if isTree { main.thin = false }
                        items.append(main)
                    }
                }
            }
        }
        return items
    }
}

/// The class buckets of one frame's grid and the labellings built from them (`detect_items`' `label` of each class below
/// the horizon, and of the whole class for the person split / tree test). One pass over the grid finds each class's
/// bounding box (all cells, and the cells below the horizon); a class is labelled only inside its box, in the same raster
/// order, so the numbers equal `NDImage.label` on the whole grid. Shared by the two `detectItems` calls of a frame.
public nonisolated final class DetectionLabels: @unchecked Sendable {
    typealias Objects = [(rows: Range<Int>, cols: Range<Int>)]
    struct Box { var r0 = Int.max, r1 = -1, c0 = Int.max, c1 = -1 }  // r1 / c1 inclusive while collecting
    let gh: Int, gw: Int
    let data: [UInt8]
    let belowRows: [Bool]
    /// Cells of each class below the horizon (0 = nothing to label).
    private(set) var belowCount = [Int](repeating: 0, count: 256)
    private var allBox = [Box](repeating: Box(), count: 256)
    private var belowBox = [Box](repeating: Box(), count: 256)
    private var belowCache: [Int: ([Int32], Objects)] = [:]
    private var fullCache: [Int: (LabelGrid, Objects)] = [:]

    init(_ grid: ClassGrid, _ below: [Bool]) {
        gh = grid.height; gw = grid.width; data = grid.data; belowRows = below
        data.withUnsafeBufferPointer { g in
            for r in 0..<gh {
                let isBelow = below[r], row = r * gw
                var c = 0
                while c < gw {  // runs of one class
                    let v = g[row + c]
                    var e = c + 1
                    while e < gw && g[row + e] == v { e += 1 }
                    let k = Int(v)
                    allBox[k].r0 = min(allBox[k].r0, r); allBox[k].r1 = max(allBox[k].r1, r)
                    allBox[k].c0 = min(allBox[k].c0, c); allBox[k].c1 = max(allBox[k].c1, e - 1)
                    if isBelow {
                        belowCount[k] += e - c
                        belowBox[k].r0 = min(belowBox[k].r0, r); belowBox[k].r1 = max(belowBox[k].r1, r)
                        belowBox[k].c0 = min(belowBox[k].c0, c); belowBox[k].c1 = max(belowBox[k].c1, e - 1)
                    }
                    c = e
                }
            }
        }
    }

    /// True when these labels were built from this grid and these below-horizon rows.
    func matches(_ grid: ClassGrid, _ below: [Bool]) -> Bool {
        grid.width == gw && grid.height == gh && below == belowRows && grid.data == data
    }

    /// The components of class `cid` on the rows below the horizon: labels (whole-grid layout) and their boxes.
    func below(_ cid: Int) -> ([Int32], Objects) {
        if let c = belowCache[cid] { return c }
        let r = label(cid, belowBox[cid], belowOnly: true)
        belowCache[cid] = r
        return r
    }

    /// The components of class `cid` over the whole grid.
    func full(_ cid: Int) -> (LabelGrid, Objects) {
        if let c = fullCache[cid] { return c }
        let (l, o) = label(cid, allBox[cid], belowOnly: false)
        let r = (LabelGrid(width: gw, height: gh, data: l), o)
        fullCache[cid] = r
        return r
    }

    /// `NDImage.label` (4-connected, raster numbering) + `findObjects` of `grid == cid` (rows below the horizon only when
    /// `belowOnly`) inside `box`; cells outside the box are not in the class, so they stay 0.
    private func label(_ cid: Int, _ box: Box, belowOnly: Bool) -> ([Int32], Objects) {
        var labels = [Int32](repeating: 0, count: gw * gh)
        guard box.r1 >= 0 else { return (labels, []) }
        let r0 = box.r0, r1 = box.r1, c0 = box.c0, c1 = box.c1, w = gw
        let cls = UInt8(cid)
        var next: Int32 = 0
        var stack: [Int] = []
        var ro = [Int](), rx = [Int](), co = [Int](), cx = [Int]()
        data.withUnsafeBufferPointer { g in
            belowRows.withUnsafeBufferPointer { bl in
                labels.withUnsafeMutableBufferPointer { L in
                    for r in r0...r1 {
                        if belowOnly && !bl[r] { continue }
                        for c in c0...c1 {
                            let s = r * w + c
                            guard g[s] == cls, L[s] == 0 else { continue }
                            next += 1
                            L[s] = next
                            stack.append(s)
                            while let p = stack.popLast() {
                                let pr = p / w, pc = p % w
                                if pc > c0, g[p - 1] == cls, L[p - 1] == 0 { L[p - 1] = next; stack.append(p - 1) }
                                if pc < c1, g[p + 1] == cls, L[p + 1] == 0 { L[p + 1] = next; stack.append(p + 1) }
                                if pr > r0, g[p - w] == cls, (!belowOnly || bl[pr - 1]), L[p - w] == 0 { L[p - w] = next; stack.append(p - w) }
                                if pr < r1, g[p + w] == cls, (!belowOnly || bl[pr + 1]), L[p + w] == 0 { L[p + w] = next; stack.append(p + w) }
                            }
                        }
                    }
                    let n = Int(next)
                    ro = [Int](repeating: Int.max, count: n + 1); rx = [Int](repeating: -1, count: n + 1)
                    co = ro; cx = rx
                    for r in r0...r1 {
                        for c in c0...c1 {
                            let l = Int(L[r * w + c])
                            if l == 0 { continue }
                            ro[l] = min(ro[l], r); rx[l] = max(rx[l], r)
                            co[l] = min(co[l], c); cx[l] = max(cx[l], c)
                        }
                    }
                }
            }
        }
        let n = Int(next)
        return (labels, (0..<n).map { (ro[$0 + 1]..<(rx[$0 + 1] + 1), co[$0 + 1]..<(cx[$0 + 1] + 1)) })
    }
}
