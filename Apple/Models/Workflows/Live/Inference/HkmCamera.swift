//
//  HkmCamera.swift
//  HackEye
//
//  lab/stages/depthcond.py `HkmCamera`: the per-frame camera inputs of the HKM depth model (HKA26.2 S1): focal
//  lengths from the nearest per-frame K, the phone-on-chest camera height, and the pitch below the horizon from the
//  gravity vector at t + mobileTimeOffsetS.
//

import Foundation

public nonisolated struct HkmCamera: Sendable {

    /// `HkmCamera.at(t)`: fx, fy in pixels of the source frame; nil = no information.
    public struct Inputs: Sendable, Equatable {
        public let fx: Double
        public let fy: Double
        public let heightM: Double?
        public let pitchDeg: Double?
    }

    public let srcW: Int
    public let heightM: Double
    public let hfovDeg: Double
    public let kScale: Double
    private let frameT: [Double]?
    /// The per-frame K rows [fx, fy, cx, cy], flat (4 per frame).
    private let frameK: [Double]?
    private let lensK: (Double, Double)?
    /// The gravity series and what `at` needs to turn two of its samples into the pitch (HKA26.4 26.4.2: no pitch array
    /// over the whole window per frame).
    private let gravity: (t: [Double], flat: [Double], axes: Imu.Axes, offset: Double)?

    /// The camera height of a phone with telemetry: `heightRatioMobile[location] * userHeight + heightOffset[location]`
    /// (`collision.resolve_settings` camera_height_mobile_m).
    public static func mobileHeight(_ c: DeviceConfig.Cond, userHeightM: Double?, cameraLocation: String?) -> Double? {
        let loc = cameraLocation ?? c.defaultCameraLocation
        guard let ratio = c.heightRatioMobile[loc] else { return nil }
        return ratio * (userHeightM ?? c.defaultUserHeightM) + (c.heightOffsetM[loc] ?? 0)
    }

    /// - Parameters:
    ///   - frameT / frameK: per-frame times and K rows ([fx, fy, cx, cy], flat, 4 per frame) of the telemetry, same count.
    ///   - lens: median fx, fy and the lens width `w` (K pixels); used when there is no per-frame K.
    ///   - gravT / grav: the gravity vector series (CoreMotion, flat, 3 per sample), nil = no pitch (cond pitch 0).
    // py: lab/stages/depthcond.py:HkmCamera.__init__ (sensors already extracted)
    public init(config: DeviceConfig, srcW: Int, heightM: Double, hfovDeg: Double,
                frameT: [Double]?, frameK: [Double]?, lens: (fx: Double, fy: Double, w: Double)?,
                gravT: [Double]?, grav: [Double]?) {
        self.srcW = srcW
        self.heightM = heightM
        self.hfovDeg = hfovDeg
        let lw = (lens?.w ?? 0) > 0 ? lens!.w : 0
        kScale = lw > 0 ? Double(srcW) / lw : 1
        if let ft = frameT, let fk = frameK, !fk.isEmpty, fk.count / 4 == ft.count {
            self.frameT = ft; self.frameK = fk; lensK = nil
        } else {
            self.frameT = nil; self.frameK = nil
            lensK = (lens?.fx ?? 0) > 0 ? (lens!.fx, lens!.fy) : nil
        }
        let imu = config.collision["ego"]["imu"]
        let offset = imu["mobileTimeOffsetS"].double ?? 0
        // `Imu.gravityAnglesDevice` needs two samples and one gravity row per time
        if (imu["mobilePitchSource"].string ?? "grav") == "grav", let gt = gravT, let g = grav,
           gt.count >= 2, g.count / 3 == gt.count {
            gravity = (gt, g, Imu.Axes(imu), offset)
        } else {
            // The accelerometer fallback (no gravity vector) is not ported: the phone always records `grav`.
            gravity = nil
        }
    }

    /// The rows-of-arrays form (tests, the Lab fixtures).
    public init(config: DeviceConfig, srcW: Int, heightM: Double, hfovDeg: Double,
                frameT: [Double]?, frameK: [[Double]]?, lens: (fx: Double, fy: Double, w: Double)?,
                gravT: [Double]?, grav: [[Double]]?) {
        self.init(config: config, srcW: srcW, heightM: heightM, hfovDeg: hfovDeg, frameT: frameT,
                  frameK: frameK.map { Array($0.joined()) }, lens: lens, gravT: gravT, grav: grav.map { Array($0.joined()) })
    }

    // py: lab/stages/depthcond.py:HkmCamera.at
    public func at(_ t: Double) -> Inputs {
        let fx: Double, fy: Double
        if let ft = frameT, let fk = frameK {
            var i = 0
            if ft.count > 1 {
                i = min(max(npSearchSortedLeft(ft, t), 1), ft.count - 1)
                if abs(ft[i - 1] - t) <= abs(ft[i] - t) { i -= 1 }
            }
            fx = fk[i * 4] * kScale; fy = fk[i * 4 + 1] * kScale
        } else if let l = lensK {
            fx = l.0 * kScale; fy = l.1 * kScale
        } else {
            let f = Double(srcW) / (2 * tan(hfovDeg * .pi / 180 / 2))  // engine/infer/depth/hkm.py:hfov_focal
            fx = f; fy = f
        }
        var p: Double?
        if let gravity { p = -pitchAt(t, gravity) }  // engine: + = up; the model: + = down
        return Inputs(fx: fx, fy: fy, heightM: heightM, pitchDeg: p)
    }

    /// `npInterp(t, gravT - offset, pitchDeg)` with the pitch (`Imu.gravityAnglesDevice`'s formula) computed only for the
    /// samples numpy's interp reads: the bracketing pair found by the same binary search, or an end sample.
    private func pitchAt(_ x: Double, _ g: (t: [Double], flat: [Double], axes: Imu.Axes, offset: Double)) -> Double {
        let n = g.t.count
        @inline(__always) func xp(_ j: Int) -> Double { g.t[j] - g.offset }
        func fp(_ j: Int) -> Double {
            let a = g.flat[j * 3], b = g.flat[j * 3 + 1], c = g.flat[j * 3 + 2]
            let nn = max((a * a + b * b + c * c).squareRoot(), 1e-9)
            let v = [a, b, c]
            let up = v[g.axes.up] / nn, right = v[g.axes.right] / nn, fwd = v[g.axes.forward] / nn
            return degrees(atan2(fwd, hypot(up, right))) * g.axes.pitchSign
        }
        if x.isNaN { return .nan }
        if x < xp(0) { return fp(0) }
        if x > xp(n - 1) { return fp(n - 1) }
        if x == xp(n - 1) { return fp(n - 1) }
        var lo = 0, hi = n - 1
        while hi - lo > 1 {
            let mid = (lo + hi) / 2
            if xp(mid) <= x { lo = mid } else { hi = mid }
        }
        if x == xp(lo) { return fp(lo) }
        let slope = (fp(hi) - fp(lo)) / (xp(hi) - xp(lo))
        var r = slope * (x - xp(lo)) + fp(lo)
        if r.isNaN {
            r = slope * (x - xp(hi)) + fp(hi)
            if r.isNaN, fp(lo) == fp(hi) { r = fp(lo) }
        }
        return r
    }
}
