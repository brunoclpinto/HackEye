//
//  Lens.swift
//  HackEye
//
//  engine/core/lens.py: the camera lens (intrinsics, image size, projection model). Pixel centres at +0.5; a ray is
//  (xn, yn) of the camera ray (xn, yn, 1), x right, y down.
//

import Foundation

public nonisolated struct Lens: Sendable, Equatable, CustomStringConvertible {
    public enum Model: String, Sendable { case pinhole, equidistant }

    public let fx: Double, fy: Double, cx: Double, cy: Double, w: Double, h: Double
    public let model: Model
    /// Set by `fromHfov` only: the field of view it was built from (keeps the old closed forms). Not part of identity.
    public let hfovHint: Double?

    public init(fx: Double, fy: Double, cx: Double, cy: Double, w: Double, h: Double, model: Model = .pinhole,
                hfovHint: Double? = nil) {
        self.fx = fx; self.fy = fy; self.cx = cx; self.cy = cy; self.w = w; self.h = h
        self.model = model
        self.hfovHint = hfovHint
    }

    public static func == (a: Lens, b: Lens) -> Bool {
        a.fx == b.fx && a.fy == b.fy && a.cx == b.cx && a.cy == b.cy && a.w == b.w && a.h == b.h && a.model == b.model
    }

    public var description: String { "Lens(fx=\(fx), fy=\(fy), cx=\(cx), cy=\(cy), w=\(w), h=\(h), model=\(model))" }

    static func model(ofProjection p: String) -> Model? {
        switch p {
        case "rectilinear", "pinhole": return .pinhole
        case "fisheye", "equidistant": return .equidistant
        default: return nil
        }
    }

    /// The hfov-only lens: equidistant `f = w / hfov_rad`, pinhole `f = (w / 2) / tan(hfov / 2)`, centred.
    // py: engine/core/lens.py:Lens.from_hfov
    public static func fromHfov(_ hfovDeg: Double, projection: String, w: Double, h: Double) -> Lens {
        let model = Self.model(ofProjection: projection) ?? .pinhole
        let f = model == .equidistant ? w / radians(hfovDeg) : (w / 2.0) / tan(radians(hfovDeg) / 2.0)
        return Lens(fx: f, fy: f, cx: w / 2.0, cy: h / 2.0, w: w, h: h, model: model, hfovHint: hfovDeg)
    }

    // py: engine/core/lens.py:Lens.from_K
    public static func fromK(fx: Double, fy: Double, cx: Double, cy: Double, w: Double, h: Double,
                             model: Model = .pinhole) -> Lens {
        Lens(fx: fx, fy: fy, cx: cx, cy: cy, w: w, h: h, model: model)
    }

    /// The lens of a `gridW` x `gridH` image of the whole frame (each axis by its own factor) plus `pad`.
    // py: engine/core/lens.py:Lens.scaled_to
    public func scaledTo(_ gridW: Double, _ gridH: Double, window: (x0: Double, y0: Double, w: Double, h: Double)? = nil,
                         pad: (Double, Double) = (0, 0)) -> Lens {
        let win = window ?? (0, 0, w, h)
        let sx = gridW / win.w, sy = gridH / win.h
        return Lens(fx: fx * sx, fy: fy * sy, cx: (cx - win.x0) * sx + pad.0, cy: (cy - win.y0) * sy + pad.1,
                    w: gridW, h: gridH, model: model)
    }

    /// (xn, yn) of the pixel position (`col`, `row`); `roll` (rad, + = right side down) undone first. NaN where an
    /// equidistant ray points sideways or backwards.
    // py: engine/core/lens.py:Lens.ray
    public func ray(_ col: Double, _ row: Double, roll: Double = 0) -> (xn: Double, yn: Double) {
        var px = col - cx, py = row - cy
        if roll != 0 {
            let cr = cos(roll), sr = sin(roll)
            (px, py) = (px * cr - py * sr, px * sr + py * cr)
        }
        if model == .pinhole { return (px / fx, py / fy) }
        if fx != fy { py *= fx / fy }
        let r = hypot(px, py)
        let theta = r / fx
        let ct = cos(theta)
        let k = r > 0 ? tan(theta) / max(r, 1e-12) : 1.0 / fx
        return ct > 1e-3 ? (k * px, k * py) : (.nan, .nan)
    }

    /// The inverse of `ray`.
    // py: engine/core/lens.py:Lens.project
    public func project(_ xn: Double, _ yn: Double, roll: Double = 0) -> (col: Double, row: Double) {
        var px: Double, py: Double
        if model == .equidistant {
            let rho = hypot(xn, yn)
            let r = atan(rho) * fx
            let k = rho > 0 ? r / max(rho, 1e-12) : fx
            px = k * xn; py = k * yn
            if fx != fy { py *= fy / fx }
        } else {
            px = xn * fx; py = yn * fy
        }
        if roll != 0 {
            let cr = cos(roll), sr = sin(roll)
            (px, py) = (px * cr + py * sr, -px * sr + py * cr)
        }
        return (px + cx, py + cy)
    }

    // py: engine/core/lens.py:Lens._angle_deg
    func angleDeg(_ u: Double, _ f: Double) -> Double {
        model == .equidistant ? degrees(u / f) : degrees(atan(u / f))
    }

    /// Horizontal bearing (deg, + = right) of the column `xNorm` (fraction of the width) on the principal row.
    // py: engine/core/lens.py:Lens.bearing_deg
    public func bearingDeg(_ xNorm: Double) -> Double {
        if let hint = hfovHint, cx == w / 2.0 {
            if model == .equidistant { return (xNorm - 0.5) * hint }
            let t = tan(radians(hint) / 2.0)
            return degrees(atan((xNorm - 0.5) * 2.0 * t))
        }
        return angleDeg(xNorm * w - cx, fx)
    }

    // py: engine/core/lens.py:Lens.pan_fraction
    public func panFraction(from: Double, to: Double) -> Double {
        if let hint = hfovHint, cx == w / 2.0 { return (to - from) / hint }
        if model == .equidistant { return radians(to - from) * fx / w }
        return fx * (tan(radians(to)) - tan(radians(from))) / w
    }

    // py: engine/core/lens.py:Lens.hfov_deg
    public var hfovDeg: Double { hfovHint ?? (angleDeg(w - cx, fx) + angleDeg(cx, fx)) }

    // py: engine/core/lens.py:Lens.vfov_deg
    public var vfovDeg: Double { angleDeg(h - cy, fy) + angleDeg(cy, fy) }

    /// `resolved.lens`: {fx, fy, cx, cy, w, h, model, source}.
    // py: engine/core/lens.py:Lens.to_dict
    public func toDict(source: String = "K") -> [(String, Any)] {
        [("fx", fx), ("fy", fy), ("cx", cx), ("cy", cy), ("w", w), ("h", h), ("model", model.rawValue), ("source", source)]
    }
}

/// The lens of a `w` x `h` grid: `lens` scaled to it, else the hfov-only lens.
// py: engine/core/lens.py:lens_for
public nonisolated func lensFor(_ lens: Lens?, hfovDeg: Double, projection: String, w: Int, h: Int) -> Lens {
    guard let lens else { return .fromHfov(hfovDeg, projection: projection, w: Double(w), h: Double(h)) }
    return (lens.w, lens.h) == (Double(w), Double(h)) ? lens : lens.scaledTo(Double(w), Double(h))
}
