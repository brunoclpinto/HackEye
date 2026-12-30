//
//  Hazards.swift
//  HackEye
//
//  engine/output/hazards.py and outline.py (HKA26.2 S6): the per-item hazards.json dict, the walking-lane polygon,
//  the region rows, and the item outlines (pixel-corner boundary trace + Douglas-Peucker).
//

import Foundation

public nonisolated enum Outline {
    static let epsPx = 0.75
    static let maxPoints = 32
    static let dirs = [(1, 0), (0, 1), (-1, 0), (0, -1)]  // east, south, west, north

    /// Outer boundary of a 4-connected component as pixel-corner vertices (component on the right-hand side).
    // py: engine/output/outline.py:trace_outline
    public static func traceOutline(_ mask: [Bool], width w: Int, height h: Int) -> [(Int, Int)] {
        func inside(_ c: Int, _ r: Int) -> Bool { c >= 0 && r >= 0 && c < w && r < h && mask[r * w + c] }
        guard let first = mask.firstIndex(of: true) else { return [] }
        let x0 = first % w, y0 = first / w
        func ahead(_ d: Int, _ x: Int, _ y: Int) -> ((Int, Int), (Int, Int)) {
            switch d {
            case 0: return ((x, y - 1), (x, y))
            case 1: return ((x, y), (x - 1, y))
            case 2: return ((x - 1, y), (x - 1, y - 1))
            default: return ((x - 1, y - 1), (x, y - 1))
            }
        }
        var x = x0, y = y0, d = 3
        var pts: [(Int, Int)] = []
        let limit = 4 * (w + 2) * (h + 2) + 8
        for _ in 0..<limit {
            let (l, r) = ahead(d, x, y)
            let nd: Int
            if !inside(r.0, r.1) { nd = (d + 1) % 4 } else if inside(l.0, l.1) { nd = (d + 3) % 4 } else { nd = d }
            if nd != d { pts.append((x, y)) }
            d = nd
            x += dirs[d].0; y += dirs[d].1
            if x == x0 && y == y0 && d == 3 { break }
        }
        return pts
    }

    /// Douglas-Peucker on an open polyline: indices of the kept points.
    // py: engine/output/outline.py:dp_open
    static func dpOpen(_ pts: [(Double, Double)], _ eps: Double) -> [Int] {
        var keep: Set<Int> = [0, pts.count - 1]
        var stack = [(0, pts.count - 1)]
        while let (a, b) = stack.popLast() {
            if b - a < 2 { continue }
            let sx = pts[b].0 - pts[a].0, sy = pts[b].1 - pts[a].1
            let n = hypot(sx, sy)
            var bi = 0, bd = -Double.infinity
            for (k, p) in pts[(a + 1)..<b].enumerated() {
                let rx = p.0 - pts[a].0, ry = p.1 - pts[a].1
                let dist = n == 0 ? hypot(rx, ry) : abs(sx * ry - sy * rx) / n
                if dist > bd { bd = dist; bi = k }  // argmax: the first maximum
            }
            if bd > eps {
                let k = a + 1 + bi
                keep.insert(k)
                stack += [(a, k), (k, b)]
            }
        }
        return keep.sorted()
    }

    // py: engine/output/outline.py:simplify_polygon
    static func simplifyPolygon(_ pts: [(Double, Double)], eps e0: Double = epsPx, maxPoints: Int = maxPoints) -> [(Double, Double)] {
        if pts.count <= 3 { return pts }
        var far = 0, fd = -Double.infinity
        for (k, p) in pts.enumerated() {
            let d = hypot(p.0 - pts[0].0, p.1 - pts[0].1)
            if d > fd { fd = d; far = k }
        }
        let h1 = Array(pts[...far]), h2 = Array(pts[far...]) + [pts[0]]
        var eps = e0
        while true {
            let k1 = dpOpen(h1, eps), k2 = dpOpen(h2, eps)
            let out = k1.map { h1[$0] } + k2.dropFirst().dropLast().map { h2[$0] }
            if out.count <= maxPoints { return out }
            eps *= 1.25
        }
    }

    static func normalised(_ poly: [(Double, Double)], _ gh: Int, _ gw: Int) -> JSONValue {
        .array(poly.map { .array([jnum(pyRound($0.0 / Double(gw), 4)), jnum(pyRound($0.1 / Double(gh), 4))]) })
    }

    // py: engine/output/outline.py:item_outline
    public static func itemOutline(_ it: Item, _ gh: Int, _ gw: Int) -> JSONValue? {
        guard let sh = it.shape else { return nil }
        let poly = simplifyPolygon(traceOutline(sh.mask, width: sh.width, height: sh.height)
            .map { (Double($0.0 + sh.col0), Double($0.1 + sh.row0)) })
        return normalised(poly, gh, gw)
    }

    // py: engine/output/outline.py:item_full
    public static func itemFull(_ it: Item, _ gh: Int, _ gw: Int) -> (JSONValue, JSONValue)? {
        guard let fr = it.fullRef else { return nil }
        let w = fr.cols.count, h = fr.rows.count
        var mask = [Bool](repeating: false, count: w * h)
        for r in 0..<h {
            for c in 0..<w { mask[r * w + c] = fr.labels.data[(fr.rows.lowerBound + r) * fr.labels.width + fr.cols.lowerBound + c] == Int32(fr.label) }
        }
        let r0 = fr.rows.lowerBound, c0 = fr.cols.lowerBound
        let bbox: JSONValue = .array([jnum(pyRound(Double(c0) / Double(gw), 4)), jnum(pyRound(Double(r0) / Double(gh), 4)),
                                      jnum(pyRound(Double(c0 + w) / Double(gw), 4)), jnum(pyRound(Double(r0 + h) / Double(gh), 4))])
        let poly = simplifyPolygon(traceOutline(mask, width: w, height: h).map { (Double($0.0 + c0), Double($0.1 + r0)) })
        return (bbox, normalised(poly, gh, gw))
    }
}

public nonisolated enum Hazards {
    // py: engine/output/hazards.py:lane_polygon
    public static func lanePolygon(_ geo: FrameGeo, _ laneHalfM: Double, _ farDistanceM: Double, _ coneFromM: Double?) -> JSONValue {
        let yaw = geo.walkYawDeg
        let cam = geo.tilt ? geo.cam : nil
        let gh = Double(geo.gh), gw = Double(geo.gw)
        let cosPhi = cam.map { cos(atan(($0.cy - geo.horizon * gh) / $0.fy)) } ?? 1.0
        func half(_ y: Double) -> Double {
            var h = cosPhi * laneHalfM * (y - geo.horizon) * gh / geo.cameraHeightM / gw
            let ahead = (y - geo.horizon) * gh
            if let c = coneFromM, c != 0, ahead > 1e-9 { h *= GroundGeom.dangerHalfM(geo.f * geo.cameraHeightM / ahead, 1.0, c) }
            return yaw != 0 ? h / cos(radians(yaw)) : h
        }
        func mid(_ y: Double) -> Double {
            let m = 0.5 - cosPhi * geo.lateralOffsetM * (y - geo.horizon) * gh / geo.cameraHeightM / gw
            return yaw != 0 ? m + geo.f * tan(radians(yaw)) / gw : m
        }
        func yAt(_ dist: Double) -> Double {
            if let cam {
                let phi = atan((cam.cy - geo.horizon * gh) / cam.fy)
                let y = (cam.cy + cam.fy * tan(atan(geo.cameraHeightM / dist) - phi)) / gh
                return min(1.0, max(y, 0.0, geo.horizon))
            }
            return max(min(1.0, geo.horizon + geo.cameraHeightM * geo.f / (dist * gh)), geo.horizon)
        }
        let yFar = yAt(farDistanceM)
        func cl(_ x: Double) -> JSONValue { jnum(pyRound(min(1.0, max(0.0, x)), 4)) }
        var right: [JSONValue] = [.array([cl(mid(1.0) + half(1.0)), jnum(1.0)])]
        var left: [JSONValue] = [.array([cl(mid(1.0) - half(1.0)), jnum(1.0)])]
        if let c = coneFromM, c != 0, farDistanceM > c {
            let yc = yAt(c)
            if yFar < yc && yc < 1.0 {
                right.append(.array([cl(mid(yc) + half(yc)), jnum(pyRound(yc, 4))]))
                left.append(.array([cl(mid(yc) - half(yc)), jnum(pyRound(yc, 4))]))
            }
        }
        right.append(.array([cl(mid(yFar) + half(yFar)), jnum(pyRound(yFar, 4))]))
        left.append(.array([cl(mid(yFar) - half(yFar)), jnum(pyRound(yFar, 4))]))
        return .array([left[0]] + right + left.dropFirst().reversed())
    }

    // py: engine/output/hazards.py:region_rows
    public static func regionRows(_ region: Region?, step: Int = 4) -> JSONValue {
        guard let region else { return .array([]) }
        let gh = region.left.count
        var out: [JSONValue] = []
        var r = gh - 1
        while r >= 0 {
            if !region.left[r].isNaN {
                out.append(.array([jnum(pyRound((Double(r) + 0.5) / Double(gh), 3)), jnum(pyRound(region.left[r], 3)),
                                   jnum(pyRound(region.right[r], 3))]))
            }
            r -= step
        }
        return .array(out)
    }

    // py: engine/output/hazards.py:hazard_json
    public static func hazardJSON(_ it: Item, _ gh: Int, _ gw: Int, _ fullAll: Bool) -> JSONValue {
        guard case .object(var out) = hazardDict(it) else { return .null }
        if gh > 0 && gw > 0 && (it.role != "none" || fullAll) {
            if it.role != "none", let o = Outline.itemOutline(it, gh, gw), o.truthy { out["outline"] = o }
            if let full = Outline.itemFull(it, gh, gw) {
                out["bboxFull"] = full.0
                if full.1.truthy { out["outlineFull"] = full.1 }
            }
        }
        return .object(out)
    }

    // py: engine/output/hazards.py:hazard_dict
    /// `bbox` holds numpy float64s in the Lab (`cc.min() / gw`, engine/detection/items.py), so it rounds as numpy
    /// (`npRound`; HKA26.5, seen on the 240x320 portrait grid, where k / 320 lands on a 4-decimal tie).
    public static func hazardDict(_ it: Item) -> JSONValue {
        var d: [(String, JSONValue)] = [
            ("trackId", jint(it.trackId)), ("className", .string(it.className)), ("group", .string(it.group)),
            ("label", .string(it.label)), ("role", .string(it.role)),
            ("moving", it.group == "moving" ? (it.moving.map { JSONValue.bool($0) } ?? .null) : .bool(false)),
            ("bbox", .array(it.bbox.map { jnum(npRound($0, 4)) })), ("contactY", jnum(pyRound(it.contactY, 4))),
            ("bearingDeg", jnum(pyRound(it.bearing, 2))), ("clock", jint(it.clock)), ("clockText", .string(it.clockText)),
            ("pan", jnum(pyRound(it.pan, 4))), ("distanceM", jnum(pyRound(it.distanceM, 2))),
            ("lateralM", jnum(pyRound(it.lateralM, 2))), ("stepsTo", jnum(pyRound(it.steps, 1))),
            ("closingMps", jopt(roundOpt(it.closing, 2))), ("urgency", .string(it.urgency)),
            ("areaFrac", jnum(pyRound(it.areaFrac, 5))), ("collision", .bool(it.collision)),
            ("latVelMps", jopt(roundOpt(it.latVel, 2))), ("crossMps", jopt(roundOpt(it.crossMps, 2))),
        ]
        if it.depthOn { d.append(("depthM", jopt(roundOpt(it.depthM, 2)))) }
        if it.lanePart { d.append(("lanePart", .bool(true))) }
        if it.group == "static" && !it.mapSource.isEmpty { d += [("source", .string(it.mapSource)), ("mapCells", jint(it.mapCells))] }
        if !it.srcsel.isEmpty { d.append(("source", .string(it.srcsel))) }
        if let dl = it.imageDl, !dl.isEmpty {
            d += [("imageDistanceM", jnum(pyRound(dl[0].double ?? 0, 2))), ("imageLateralM", jnum(pyRound(dl[1].double ?? 0, 2)))]
        }
        if it.ghost { d.append(("ghost", .bool(true))) }
        if it.coasting { d.append(("coasting", .bool(true))) }
        if !it.held.isEmpty { d += [("heldFromMemory", .bool(true)), ("held", .string(it.held))] }
        if it.insideSolid { d.append(("insideSolid", .bool(true))) }
        if it.solidCorrected { d += [("solidCorrected", .bool(true)), ("rawDistanceM", jnum(pyRound(it.rawDistanceM ?? 0, 2)))] }
        if let fe = it.faceEdge, fe.truthy { d.append(("faceEdge", fe)) }
        if let own = it.own, !own.isEmpty { d.append(("ownMps", .array(own.map(jnum)))) }
        if !it.fromSide.isEmpty { d.append(("fromSide", .string(it.fromSide))) }
        if it.nearPass { d.append(("nearPass", .bool(true))) }
        if !it.courseSrc.isEmpty { d.append(("courseSource", .string(it.courseSrc))) }
        if !it.distSource.isEmpty {
            d += [("distanceSource", .string(it.distSource)), ("rawDepthM", jopt(roundOpt(it.rawDepthM, 2))),
                  ("groundM", jopt(roundOpt(it.groundM, 2)))]
        }
        return jobj(d)
    }
}
