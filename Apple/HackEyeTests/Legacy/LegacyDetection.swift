//
//  LegacyDetection.swift
//  HackEyeTests
//
//  Verbatim copies of the v26.4.5 detection code (`Detection.detectItems` with a whole-grid label per class, the
//  three-pass `LidarDepth.fitPlane`, `Anchors.planeFit`), the references of `DetectionExactTests`.
//

import Foundation
@testable import HackEye

enum LegacyDetection {
    /// Components (per class, 4-connected, below the horizon) with contact geometry.
    // py: engine/detection/items.py:detect_items
    static func detectItems(_ grid: ClassGrid, _ ids: ClassIds, _ geo: FrameGeo, _ config: JSONValue,
                                   dmap: DepthMap? = nil, ratioDmap: DepthMap? = nil) -> [Item] {
        let gh = geo.gh, gw = geo.gw
        let minPixels = (config["minComponentFraction"].double ?? 0) * Double(gw) * Double(gh)
        let maxRange = config["geometry"]["maxRangeM"].double ?? 30
        var items: [Item] = []
        let laneBase = (config["roles"]["staticSource"].string ?? "image") == "map"
            ? [] : (config["roles"]["laneBaseClasses"].strings ?? [])
        precondition(laneBase.isEmpty, "roles.laneBaseClasses without the map source: lane_part_item is not ported")
        var present = [Int](repeating: 0, count: grid.maxValue + 1)
        for v in grid.data { present[Int(v)] += 1 }
        let splitCfg = config.section("personSplit")
        let splitOn = splitCfg["enabled"].bool ?? false
        let splitNames = Set(splitCfg["classes"].strings ?? ["person", "rider"])
        var fullCache: [Int: (LabelGrid, [(rows: Range<Int>, cols: Range<Int>)])] = [:]
        var treeCfg = config.section("tree")
        let treePole = treeCfg["poleClass"].string ?? "pole"
        let canopy = treeCfg["canopyClass"].string ?? "nature vegetation"
        let vegId = ids.names.firstIndex(of: canopy)
        if vegId == nil { treeCfg = .object(JSONObject()) }
        let cone = config["geometry"]["dangerConeFromM"].double
        let alongRatio = config["roles"]["alongPathRatio"].double ?? 0.5
        for group in Classes.itemGroups {
            for cid in ids.items[group] ?? [] {
                if cid >= present.count || present[cid] == 0 { continue }
                var mask = [Bool](repeating: false, count: gh * gw)
                var anyPx = false
                for r in 0..<gh where geo.below[r] {
                    for c in 0..<gw where Int(grid.data[r * gw + c]) == cid { mask[r * gw + c] = true; anyPx = true }
                }
                if !anyPx { continue }
                let (labels, n) = NDImage.label(mask, width: gw, height: gh)
                let objs = NDImage.findObjects(labels, width: gw, height: gh, count: n)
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
                    var pieces = [Detection.Piece(rr: rr, cc: cc, mask: comp, mw: w, mh: h, c0: sl.cols.lowerBound, r0: sl.rows.lowerBound)]
                    if fullCache[cid] == nil {  // the same class without the horizon cut: heads above it
                        let (fl, fn) = NDImage.label(grid.data.map { Int($0) == cid }, width: gw, height: gh)
                        fullCache[cid] = (LabelGrid(width: gw, height: gh, data: fl),
                                          NDImage.findObjects(fl, width: gw, height: gh, count: fn))
                    }
                    let (fl, fobj) = fullCache[cid]!
                    let fid = Int(fl.data[rr[0] * gw + cc[0]])
                    var fullRef: FullRef? = FullRef(labels: fl, rows: fobj[fid - 1].rows, cols: fobj[fid - 1].cols, label: fid)
                    if splitOn && splitNames.contains(ids.names[cid]) {
                        let fsl = fobj[fid - 1]
                        let fw = fsl.cols.count, fh = fsl.rows.count
                        var fm = [Bool](repeating: false, count: fw * fh)
                        for r in fsl.rows {
                            for c in fsl.cols { fm[(r - fsl.rows.lowerBound) * fw + c - fsl.cols.lowerBound] = fl.data[r * gw + c] == Int32(fid) }
                        }
                        if let split = Detection.splitPeople(comp, w: w, h: h, r0: sl.rows.lowerBound, c0: sl.cols.lowerBound, geo: geo,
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
                            isTree = Detection.treeTrunk(grid, v, ref, treeCfg)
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

extension LidarDepth {
    /// (camera height m, pitch deg up, inlier fraction) of the ground through the LiDAR points of the walking region.
    // py: engine/depthscale/lidar.py:LidarDepth.fit_plane
    func legacyFitPlane(_ lid: [Float]?, _ regionMask: [Bool]?) -> (Double, Double, Double)? {
        guard let lid, let regionMask else { return nil }
        var p: [(Double, Double, Double)] = []  // (float32 comparisons: numpy casts the Python floats to the array's type)
        for r in 0..<dh {
            for c in 0..<dw {
                let k = r * dw + c, l = lid[k]
                guard regionMask[ri[r] * gw + ci[c]], l.isFinite, l >= Float(0.3), l <= Float(hMaxM) else { continue }
                let z = Double(l)
                p.append((xn[k] * z, yn[k] * z, z))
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
        for j in nrms.indices {
            let n = nrms[j], d = ds[j]
            let cnt = p.reduce(0) { $0 + (abs($1.0 * n.0 + $1.1 * n.1 + $1.2 * n.2 - d) < thr ? 1 : 0) }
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
}

extension Anchors {
    /// The ground plane through the walking-region cells, from the z-depth map and the pixel rays (nil = invalid
    /// frame): deterministic RANSAC, then least squares on the inliers with 3 rounds of 2.5 x MAD rejection.
    // py: engine/depthscale/anchors.py:plane_fit
    static func legacyPlaneFit(_ region: Region?, _ dmap: DepthMap, _ horizon: Double, _ gh: Int, _ gw: Int, _ f: Double,
                                _ minRows: Double, _ hfovDeg: Double, _ projection: String, _ distCfg: JSONValue,
                                _ lens: Lens?) -> PlaneFit? {
        guard let region else { return nil }
        let (cx, cy) = lens.map { ($0.cx, $0.cy) } ?? (Double(gw) / 2.0, Double(gh) / 2.0)
        let (fx, fy) = lens.map { ($0.fx, $0.fy) } ?? (f, f)
        let dh = dmap.height, dw = dmap.width
        var z: [Double] = [], px: [Double] = [], py: [Double] = []
        for r in 0..<gh {
            if Double(r) + 0.5 - horizon * Double(gh) < minRows { continue }
            let dr = min(dh - 1, Int((Double(r) + 0.5) / Double(gh) * Double(dh)))
            for c in 0..<gw where region.mask[r * gw + c] {
                let v = Double(dmap[dr, min(dw - 1, Int((Double(c) + 0.5) / Double(gw) * Double(dw)))])
                if v.isFinite && v > 0 {
                    z.append(v); px.append(Double(c) + 0.5 - cx); py.append(Double(r) + 0.5 - cy)
                }
            }
        }
        let minCells = distCfg["anchorMinCells"].int ?? 150
        if z.count < minCells { return nil }
        var xn: [Double], yn: [Double]
        if projection == "fisheye" {
            let fEq = lens?.fx ?? Double(gw) / radians(hfovDeg)
            xn = []; yn = []
            var z2: [Double] = []
            for k in z.indices {
                let r = hypot(px[k], py[k]), theta = r / fEq, ct = cos(theta)
                if ct <= 1e-3 { continue }
                let sor = r > 0 ? sin(theta) / max(r, 1e-12) : 0.0
                xn.append(sor * px[k] / ct); yn.append(sor * py[k] / ct); z2.append(z[k])
            }
            z = z2
        } else {
            xn = px.map { $0 / fx }
            yn = py.map { $0 / fy }
        }
        let n = z.count
        if n < minCells { return nil }
        let w = z.map { 1.0 / $0 }
        let rows = (0..<n).map { [w[$0], xn[$0], 1.0] }
        func resid(_ s: [Double]) -> [Double] { (0..<n).map { abs(w[$0] * s[0] + xn[$0] * s[1] + s[2] - yn[$0]) } }
        // RANSAC start (deterministic)
        var rng = LegacyRandomState(seed: 12345)
        let tau = distCfg["planeRansacTol"].double ?? 0.02
        var best: [Double]? = nil, bestCnt = -1
        for _ in 0..<(distCfg["planeRansacTrials"].int ?? 60) {
            let idx = rng.choiceNoReplace(n, 3)
            guard let sol = Lin3.solve(idx.map { rows[$0] }, idx.map { yn[$0] }) else { continue }
            let cnt = resid(sol).filter { $0 <= tau }.count
            if cnt > bestCnt { (best, bestCnt) = (sol, cnt) }
        }
        guard var sol = best else { return nil }
        var inl = resid(sol).map { $0 <= tau }
        for _ in 0..<3 {
            let sel = inl.indices.filter { inl[$0] }
            if sel.count < 3 { return nil }
            sol = Lin3.lstsq(sel.map { rows[$0] }, sel.map { yn[$0] })
            let res = resid(sol)
            let thr = max(2.5 * NP.median(sel.map { res[$0] }), 1e-3)
            let new = res.map { $0 <= thr }
            if new == inl { break }
            inl = new
        }
        let nIn = inl.filter { $0 }.count
        if nIn < minCells || Double(nIn) / Double(n) < (distCfg["planeMinInlierFraction"].double ?? 0.6) { return nil }
        let (c, a, b) = (sol[0], sol[1], sol[2])
        let norm = (1.0 + a * a + b * b).squareRoot()
        if c <= 0 || degrees(atan(hypot(a, b))) > (distCfg["planeMaxNormalDeg"].double ?? 35.0) { return nil }
        return PlaneFit(heightUnits: c / norm, pitchDeg: degrees(asin(max(-1.0, min(1.0, -b / norm)))), inliers: nIn,
                        fraction: Double(nIn) / Double(n))
    }
}
