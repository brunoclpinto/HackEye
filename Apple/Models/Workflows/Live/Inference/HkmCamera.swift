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
    private let frameK: [[Double]]?
    private let lensK: (Double, Double)?
    /// (sensor times - mobileTimeOffsetS, engine pitch deg, + = up).
    private let pitch: (t: [Double], deg: [Double])?

    /// The camera height of a phone with telemetry: `heightRatioMobile[location] * userHeight + heightOffset[location]`
    /// (`collision.resolve_settings` camera_height_mobile_m).
    public static func mobileHeight(_ c: DeviceConfig.Cond, userHeightM: Double?, cameraLocation: String?) -> Double? {
        let loc = cameraLocation ?? c.defaultCameraLocation
        guard let ratio = c.heightRatioMobile[loc] else { return nil }
        return ratio * (userHeightM ?? c.defaultUserHeightM) + (c.heightOffsetM[loc] ?? 0)
    }

    /// - Parameters:
    ///   - frameT / frameK: per-frame times and K rows ([fx, fy, cx, cy]) of the telemetry, same count.
    ///   - lens: median fx, fy and the lens width `w` (K pixels); used when there is no per-frame K.
    ///   - gravT / grav: the gravity vector series (CoreMotion), nil = no pitch (cond pitch 0).
    // py: lab/stages/depthcond.py:HkmCamera.__init__ (sensors already extracted)
    public init(config: DeviceConfig, srcW: Int, heightM: Double, hfovDeg: Double,
                frameT: [Double]?, frameK: [[Double]]?, lens: (fx: Double, fy: Double, w: Double)?,
                gravT: [Double]?, grav: [[Double]]?) {
        self.srcW = srcW
        self.heightM = heightM
        self.hfovDeg = hfovDeg
        let lw = (lens?.w ?? 0) > 0 ? lens!.w : 0
        kScale = lw > 0 ? Double(srcW) / lw : 1
        if let ft = frameT, let fk = frameK, !fk.isEmpty, fk.count == ft.count {
            self.frameT = ft; self.frameK = fk; lensK = nil
        } else {
            self.frameT = nil; self.frameK = nil
            lensK = (lens?.fx ?? 0) > 0 ? (lens!.fx, lens!.fy) : nil
        }
        let imu = config.collision["ego"]["imu"]
        let offset = imu["mobileTimeOffsetS"].double ?? 0
        if (imu["mobilePitchSource"].string ?? "grav") == "grav", let gt = gravT, let g = grav,
           let got = Imu.gravityAnglesDevice(gravT: gt, grav: g, axes: Imu.Axes(imu)) {
            pitch = (got.t.map { $0 - offset }, got.pitch)
        } else {
            // The accelerometer fallback (no gravity vector) is not ported: the phone always records `grav`.
            pitch = nil
        }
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
            fx = fk[i][0] * kScale; fy = fk[i][1] * kScale
        } else if let l = lensK {
            fx = l.0 * kScale; fy = l.1 * kScale
        } else {
            let f = Double(srcW) / (2 * tan(hfovDeg * .pi / 180 / 2))  // engine/infer/depth/hkm.py:hfov_focal
            fx = f; fy = f
        }
        var p: Double?
        if let pitch { p = -npInterp(t, pitch.t, pitch.deg) }  // engine: + = up; the model: + = down
        return Inputs(fx: fx, fy: fy, heightM: heightM, pitchDeg: p)
    }
}
