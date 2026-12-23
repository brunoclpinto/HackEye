//
//  Geom.swift
//  HackEye
//
//  engine/core/geom.py (pinhole helpers), engine/core/groundgeom.py (lens ground geometry, `FrameGeo`) and the Region
//  of engine/core/types.py.
//

import Foundation

public nonisolated enum Geom {

    /// Focal length in grid pixels: (W / 2) / tan(hfov / 2); a calibrated pinhole lens: its fx.
    // py: engine/core/geom.py:focal_px
    public static func focalPx(_ gridW: Double, _ hfovDeg: Double, _ lens: Lens?) -> Double {
        if let lens, lens.model == .pinhole { return lens.fx }
        return (gridW / 2.0) / tan(radians(hfovDeg) / 2.0)
    }

    // py: engine/core/geom.py:steps_to
    public static func stepsTo(_ distanceM: Double, _ stepLengthM: Double) -> Double { distanceM / stepLengthM }

    /// Distance to a ground point seen at `yNorm`: H f / ((y - horizon) gh); nil at or above the horizon.
    // py: engine/core/geom.py:ground_distance_m
    public static func groundDistanceM(_ yNorm: Double, _ horizonY: Double, _ cameraHeightM: Double, _ gridH: Double,
                                       _ fPx: Double) -> Double? {
        if yNorm <= horizonY { return nil }
        return cameraHeightM * fPx / ((yNorm - horizonY) * gridH)
    }

    /// Sideways offset (m, + = right): ((x - 0.5) W - off) d / f.
    // py: engine/core/geom.py:lateral_m
    public static func lateralM(_ xNorm: Double, _ distanceM: Double, _ gridW: Double, _ fPx: Double,
                                _ cxOffPx: Double = 0.0) -> Double {
        ((xNorm - 0.5) * gridW - cxOffPx) * distanceM / fPx
    }
}

public nonisolated enum GroundGeom {

    // py: engine/core/groundgeom.py:walking_axis_offset_m
    public static func walkingAxisOffsetM(_ settings: CollisionSettings) -> Double { settings.lateralOffsetM }

    /// The distance (m) along the walking axis where the picture's lowest row meets the ground; nil when that ray
    /// does not reach it (looking up) or the tilt is unknown.
    // py: engine/core/groundgeom.py:ground_visible_from_m
    public static func groundVisibleFromM(_ lens: Lens, pitchDeg: Double?, cameraHeightM: Double,
                                          walkYawDeg: Double = 0) -> Double? {
        guard let p = pitchDeg, p.isFinite, cameraHeightM > 0 else { return nil }
        let yn = lens.ray(lens.cx, lens.h).yn
        let alpha = degrees(atan(yn))
        guard alpha.isFinite else { return nil }
        let depression = alpha - p
        if depression <= 0.5 { return nil }
        let d = cameraHeightM / tan(radians(depression))
        return walkYawDeg != 0 ? d / cos(radians(walkYawDeg)) : d
    }

    /// The camera pitch (rad, + = looking down) the horizon row implies.
    // py: engine/core/groundgeom.py:pitch
    public static func pitch(_ geo: Geometry, _ horizon: Double) -> Double {
        let off = geo.lens.cy - horizon * Double(geo.gh)
        return geo.fisheye ? off / geo.lens.fy : atan(off / geo.lens.fy)
    }

    /// The normalised camera ray of grid position (row coordinate, column coordinate).
    // py: engine/core/groundgeom.py:ray_dir
    public static func rayDir(_ geo: Geometry, _ rowB: Double, _ colC: Double) -> (xn: Double, yn: Double) {
        geo.lens.ray(colC, rowB, roll: geo.roll)
    }

    /// z-depth (m) of the ground point seen at (row, col) for a flat floor `camH` below the camera; NaN above the
    /// horizon.
    // py: engine/core/groundgeom.py:ground_z
    public static func groundZ(_ geo: Geometry, _ rowB: Double, _ colC: Double, _ horizon: Double, camH: Double? = nil) -> Double {
        let yn = rayDir(geo, rowB, colC).yn
        let phi = pitch(geo, horizon)
        let h = camH ?? geo.camH
        let down = yn * cos(phi) + sin(phi)
        return down > 1e-4 ? h / down : .nan
    }

    /// The floor point seen at (row, col): (forward m, right m) in the level camera frame; NaN above the horizon.
    // py: engine/core/groundgeom.py:ground_point
    public static func groundPoint(_ geo: Geometry, _ rowB: Double, _ colC: Double, _ horizon: Double,
                                   camH: Double? = nil) -> (fwd: Double, right: Double) {
        let (xn, yn) = rayDir(geo, rowB, colC)
        let z = groundZ(geo, rowB, colC, horizon, camH: camH)
        let phi = pitch(geo, horizon)
        return (z * (cos(phi) - yn * sin(phi)), xn * z)
    }

    /// The inverse of `groundPoint`: the grid position (row, col) that sees the floor point; NaN behind the camera.
    // py: engine/core/groundgeom.py:ground_pixel
    public static func groundPixel(_ geo: Geometry, _ fwd: Double, _ right: Double, _ horizon: Double,
                                   camH: Double? = nil) -> (row: Double, col: Double) {
        let phi = pitch(geo, horizon)
        let h = camH ?? geo.camH
        let cp = cos(phi), sp = sin(phi)
        let z = fwd * cp + h * sp
        let y = h * cp - fwd * sp
        let ok = z > 1e-6
        let (col, row) = geo.lens.project(ok ? right / z : .nan, ok ? y / z : .nan, roll: geo.roll)
        return (row, col)
    }

    /// The right offset (m) of the pixel's ray at the forward distance `fwd`.
    // py: engine/core/groundgeom.py:lateral_at
    public static func lateralAt(_ geo: Geometry, _ rowB: Double, _ colC: Double, _ fwd: Double, _ horizon: Double) -> Double {
        let (xn, yn) = rayDir(geo, rowB, colC)
        let phi = pitch(geo, horizon)
        return xn * fwd / (cos(phi) - yn * sin(phi))
    }

    /// The half width of the danger lane at distance `d`: the fixed lane up to `coneFromM`, then a constant angle.
    // py: engine/core/groundgeom.py:danger_half_m
    public static func dangerHalfM(_ d: Double, _ laneHalfM: Double, _ coneFromM: Double?) -> Double {
        guard let c = coneFromM, c > 0 else { return laneHalfM }
        return laneHalfM * max(1.0, d / c)
    }

    /// The per-frame geometry (lane, dilated region, floor below) from the horizon.
    // py: engine/core/groundgeom.py:frame_geometry
    public static func frameGeometry(gh: Int, gw: Int, horizon: Double, cameraHeightM: Double, f: Double, hfovDeg: Double,
                                     laneHalfM: Double, region: Region?, marginPx: Int, projection: String = "rectilinear",
                                     lateralOffsetM: Double = 0.0, lensGround: Bool = true, cam: Lens? = nil,
                                     walkYawDeg: Double = 0.0, tilt: Bool = false, coneFromM: Double? = nil) -> FrameGeo {
        let rowsBottom = (0..<gh).map { (Double($0) + 1.0) / Double(gh) }
        let below = rowsBottom.map { $0 > horizon + 1e-9 }
        var cosPhi = 1.0
        if tilt, let cam { cosPhi = cos(atan((cam.cy - horizon * Double(gh)) / cam.fy)) }
        var halfPx = (0..<gh).map { below[$0] ? laneHalfM * cosPhi * (rowsBottom[$0] - horizon) * Double(gh) / cameraHeightM : -1.0 }
        if let c = coneFromM, c != 0 {
            for r in 0..<gh {
                let aheadPx = (rowsBottom[r] - horizon) * Double(gh)
                let dRow = below[r] ? f * cameraHeightM / max(aheadPx, 1e-9) : 0.0
                halfPx[r] = below[r] ? halfPx[r] * dangerHalfM(dRow, 1.0, c) : -1.0
            }
        }
        let cxRef = cam?.cx ?? Double(gw) / 2.0
        let colC = (0..<gw).map { Double($0) + 0.5 - cxRef }
        var lane = [Bool](repeating: false, count: gh * gw)
        let shift: [Double] = (0..<gh).map {
            lateralOffsetM != 0 && below[$0] ? lateralOffsetM * cosPhi * (rowsBottom[$0] - horizon) * Double(gh) / cameraHeightM : 0.0
        }
        if walkYawDeg != 0 {
            let yaw = radians(walkYawDeg)
            let fx = cam?.fx ?? f
            for r in 0..<gh {
                let lim = halfPx[r] / cos(yaw)
                for c in 0..<gw { lane[r * gw + c] = abs(colC[c] + shift[r] - fx * tan(yaw)) <= lim }
            }
        } else if lateralOffsetM != 0 {
            for r in 0..<gh { for c in 0..<gw { lane[r * gw + c] = abs(colC[c] + shift[r]) <= halfPx[r] } }
        } else {
            for r in 0..<gh { for c in 0..<gw { lane[r * gw + c] = abs(colC[c]) <= halfPx[r] } }
        }
        let dil: [Bool]
        if let region {
            dil = marginPx > 0 ? NDImage.dilate4(region.mask, width: gw, height: gh, iterations: max(1, marginPx)) : region.mask
        } else {
            dil = [Bool](repeating: false, count: gh * gw)
        }
        var floor = [Bool](repeating: false, count: gh * gw)
        if let region { for p in 0..<((gh - 1) * gw) { floor[p] = region.mask[p + gw] } }
        let tiltOn = tilt && cam != nil && projection != "fisheye"
        let lens: Geometry? = (projection == "fisheye" && lensGround) || tiltOn
            ? Geometry(gh: gh, gw: gw, hfovDeg: hfovDeg, projection: projection, camH: cameraHeightM, lens: cam) : nil
        return FrameGeo(gh: gh, gw: gw, f: f, horizon: horizon, cameraHeightM: cameraHeightM, hfovDeg: hfovDeg,
                        projection: projection, below: below, lane: lane, laneRegion: zip(lane, dil).map { $0 && $1 },
                        regionDilated: dil, floorBelow: floor, lateralOffsetM: lateralOffsetM, lens: lens, cam: cam,
                        walkYawDeg: walkYawDeg, tilt: tiltOn)
    }

    /// Forward distance (m) of the floor point at the bottom edge `yNorm` of column `col`; nil at or above the horizon.
    // py: engine/core/groundgeom.py:ground_dist
    public static func groundDist(_ geo: FrameGeo, _ yNorm: Double, _ col: Double) -> Double? {
        guard let lg = geo.lens else {
            return Geom.groundDistanceM(yNorm, geo.horizon, geo.cameraHeightM, Double(geo.gh), geo.f)
        }
        let fwd = groundPoint(lg, yNorm * Double(geo.gh), col + 0.5, geo.horizon).fwd
        return fwd.isFinite && fwd > 0.0 ? fwd : nil
    }

    /// Camera-axis lateral (m, + right) of the pixel `col` at forward distance `dist`; `row` = its bottom edge.
    // py: engine/core/groundgeom.py:lateral_of
    public static func lateralOf(_ geo: FrameGeo, _ row: Double, _ col: Double, _ dist: Double) -> Double {
        guard let lg = geo.lens else {
            return Geom.lateralM((col + 0.5) / Double(geo.gw), dist, Double(geo.gw), geo.f,
                                 geo.cam.map { $0.cx - Double(geo.gw) / 2.0 } ?? 0.0)
        }
        return lateralAt(lg, row, col + 0.5, dist, geo.horizon)
    }

    /// Lowest selected pixel; on that row the column nearest the image centre (the first on a tie).
    // py: engine/core/groundgeom.py:bottom_point
    public static func bottomPoint(_ rows: [Int], _ cols: [Int], _ sel: [Bool], _ gw: Int) -> (row: Int, col: Int) {
        var r = Int.min
        for k in rows.indices where sel[k] { r = max(r, rows[k]) }
        var best = -1, bestD = Double.infinity
        for k in rows.indices where sel[k] && rows[k] == r {
            let d = abs(Double(cols[k]) + 0.5 - Double(gw) / 2.0)
            if d < bestD { bestD = d; best = cols[k] }
        }
        return (r, best)
    }

    /// World (x, y) -> (forward, right) metres of the pose (x, y, heading deg).
    // py: engine/core/groundgeom.py:ego_frame
    public static func egoFrame(_ pose: (Double, Double, Double), _ x: Double, _ y: Double) -> (fwd: Double, right: Double) {
        let th = radians(pose.2)
        let s = sin(th), c = cos(th)
        let dx = x - pose.0, dy = y - pose.1
        return (dx * s + dy * c, dx * c - dy * s)
    }
}

/// Everything derived from the horizon, shared by all items of one frame.
// py: engine/core/groundgeom.py:FrameGeo
public nonisolated final class FrameGeo: @unchecked Sendable {
    public let gh: Int, gw: Int
    public let f: Double
    public let horizon: Double
    public let cameraHeightM: Double
    public let hfovDeg: Double
    public let projection: String
    /// (H,) rows whose bottom edge is below the horizon.
    public let below: [Bool]
    /// (H, W) the danger lane.
    public let lane: [Bool]
    public let laneRegion: [Bool]
    public let regionDilated: [Bool]
    public let floorBelow: [Bool]
    public let lateralOffsetM: Double
    /// The lens ground geometry (a fisheye run, or the tilted pinhole of a phone); nil = the pinhole formulas.
    public let lens: Geometry?
    public let cam: Lens?
    public let walkYawDeg: Double
    public let tilt: Bool

    init(gh: Int, gw: Int, f: Double, horizon: Double, cameraHeightM: Double, hfovDeg: Double, projection: String,
         below: [Bool], lane: [Bool], laneRegion: [Bool], regionDilated: [Bool], floorBelow: [Bool], lateralOffsetM: Double,
         lens: Geometry?, cam: Lens?, walkYawDeg: Double, tilt: Bool) {
        self.gh = gh; self.gw = gw; self.f = f; self.horizon = horizon; self.cameraHeightM = cameraHeightM
        self.hfovDeg = hfovDeg; self.projection = projection; self.below = below; self.lane = lane
        self.laneRegion = laneRegion; self.regionDilated = regionDilated; self.floorBelow = floorBelow
        self.lateralOffsetM = lateralOffsetM; self.lens = lens; self.cam = cam; self.walkYawDeg = walkYawDeg; self.tilt = tilt
    }
}

/// Lens + camera of the grid: ray / ground maths (the per-frame `roll` is set by `egosignals_lookup`).
// py: engine/core/groundgeom.py:Geometry
public nonisolated final class Geometry: @unchecked Sendable {
    public let gh: Int, gw: Int
    public let lens: Lens
    public let hfov: Double
    public let fisheye: Bool
    public let camH: Double
    public let fEq: Double, fPin: Double
    public var roll = 0.0

    public init(gh: Int, gw: Int, hfovDeg: Double, projection: String, camH: Double, lens: Lens? = nil) {
        self.gh = gh
        self.gw = gw
        let l = lens ?? .fromHfov(hfovDeg, projection: projection == "fisheye" ? "fisheye" : "rectilinear",
                                  w: Double(gw), h: Double(gh))
        self.lens = l
        hfov = lens == nil ? hfovDeg : l.hfovDeg
        fisheye = l.model == .equidistant
        self.camH = camH
        fEq = fisheye ? l.fx : Double(gw) / radians(hfov)
        fPin = !fisheye ? l.fx : (Double(gw) / 2.0) / tan(radians(hfov) / 2.0)
    }
}

/// The walking region of one frame.
// py: engine/core/types.py:Region
public nonisolated final class Region: @unchecked Sendable {
    public var group: String
    public var label: String
    /// (H, W) row-major.
    public var mask: [Bool]
    /// (H,) normalised x, NaN = the row has no region.
    public var left: [Double]
    public var right: [Double]

    public init(group: String, label: String, mask: [Bool], left: [Double], right: [Double]) {
        self.group = group
        self.label = label
        self.mask = mask
        self.left = left
        self.right = right
    }
}
