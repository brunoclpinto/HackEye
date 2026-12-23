//
//  Geom.swift
//  HackEye
//
//  engine/core/geom.py (pinhole helpers) and the parts of engine/core/groundgeom.py and engine/core/types.py the
//  scene stages (S2) need. The rest of groundgeom comes with the stages that use it (S3, S4).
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
