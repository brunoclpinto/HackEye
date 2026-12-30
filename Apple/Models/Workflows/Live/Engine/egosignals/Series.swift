//
//  Series.swift
//  HackEye
//
//  engine/egosignals/series.py: the per-run ego signal series (motion-track cadence / heading, device-sensor series,
//  GPS state, stationary source) and engine/egosignals/foe.py:walking_yaw_foe (psi_w from the focus of expansion).
//

import Foundation

/// The motion track the pipeline receives (`motion` dict): per source frame t and the float32 columns widened.
public nonisolated struct MotionInput: Sendable {
    public var t: [Double]
    public var dx: [Double], dy: [Double], resid: [Double], foe: [Double]

    public init(t: [Double], dx: [Double], dy: [Double], resid: [Double], foe: [Double]) {
        self.t = t; self.dx = dx; self.dy = dy; self.resid = resid; self.foe = foe
    }
}

/// `mser`: (t, cadence, cumulative heading deg, stationary or nil) per motion sample.
public nonisolated struct MotionSeries: Sendable {
    public var mt: [Double]
    public var cad: [Double]
    public var hcum: [Double]
    public var stat: [Bool]?
}

/// `sser`: what the device sensors give the pass, on the motion track's time base.
public nonisolated struct SensorSeries: Sendable {
    public var mt: [Double]
    /// The sensors cropped to the run (+-6 s).
    public var s: Sensors
    public var statImu: [Bool] = []
    public var cad: [Double] = []
    public var pitch: [Double] = []
    public var roll: [Double] = []
    public var pitchSource: String?
    public var headingImu: [Double] = []
    public var headingGps: [Double] = []
    public var headingDev: [Double]?
    public var headingDevAbs: [Double]?
    // info
    public var biasDegPerS = 0.0
    public var biasSource = ""
    public var gpsUpdates: Int?
    public var deviceHeading: (source: String, usable: Double)?
    /// `Imu.gravityUnit(s, tauS: 1.0)`, shared by `yawRate` and `verticalSignals` (v26.4.2).
    var gravity1: NDArray?
}

/// The GPS state of the ego block (`gps_at`).
public nonisolated struct GpsState: Sendable, Equatable {
    public var lat: Double?, lon: Double?, speedMps: Double?
    public var dop: Double
    public var fix: Int
    public var good: Bool
}

public nonisolated enum Egosignals {

    public static let imuStationaryDefault: [(String, String)] = [
        ("medianSeconds", "0.3"), ("enterPx", "0.5"), ("leavePx", "0.8"), ("enterSeconds", "1.5"), ("leaveSeconds", "1.0"),
    ]

    /// The camera-motion cadence (the dy track's step frequency). Only read when there is no sensor series: with one,
    /// `Stages.egoSeries` replaces it with the IMU's.
    public static func motionCadence(_ motion: MotionInput, egoCfg: JSONValue,
                                     cadenceCache: Cadence.WindowCache? = nil) -> [Double] {
        let dx = motion.dx.map { $0.isNaN ? 0 : $0 }, dy = motion.dy.map { $0.isNaN ? 0 : $0 }
        return Cadence.estimateCadence(motion.t, dy, windowS: egoCfg["cadenceWindowSeconds"].double ?? 4,
                                       bandHz: egoCfg["cadenceBandHz"].doubles ?? [0.8, 3.5],
                                       minPeakRatio: egoCfg["cadenceMinPeakRatio"].double ?? 3,
                                       dx: dx, minStepHz: egoCfg["minStepHz"].double ?? 1.4,
                                       harmonicRatio: egoCfg["harmonicMinRatio"].double ?? 0.25,
                                       cache: cadenceCache)
    }

    /// (t, cadence, cumulative heading, stationary) of the motion track, or nil. The heading step is the lens
    /// bearing of the image shift (a calibrated pinhole) or `-dx * hfov`. `withCadence: false` leaves `cad` empty
    /// (the caller computes it with `motionCadence` if it ends up needing it).
    // py: engine/egosignals/series.py:motion_series
    public static func motionSeries(_ motion: MotionInput?, hfovDeg: Double, egoCfg: JSONValue, lens: Lens?,
                                    cadenceCache: Cadence.WindowCache? = nil, withCadence: Bool = true) -> MotionSeries? {
        guard let motion, motion.t.count >= 2 else { return nil }
        let mt = motion.t
        let dx = motion.dx.map { $0.isNaN ? 0 : $0 }
        let cad = withCadence ? motionCadence(motion, egoCfg: egoCfg, cadenceCache: cadenceCache) : []
        // v26.6.4: no flow stationary estimate (`ego.stationary.*` is gone); the IMU's is the one used
        let stat: [Bool]? = nil
        let steps: [Double]
        if let lens, lens.model == .pinhole {
            steps = dx.map { -degrees(atan($0 * lens.w / lens.fx)) }
        } else {
            steps = dx.map { -$0 * hfovDeg }
        }
        return MotionSeries(mt: mt, cad: cad, hcum: NP.cumsum(steps), stat: stat)
    }

    /// Index in the sorted `tu` of the sample at or just before each `t` (clipped).
    // py: engine/egosignals/series.py:nearest
    public static func nearest(_ tu: [Double], _ t: [Double]) -> [Int] {
        t.map { min(max(NP.searchRight(tu, $0 + 1e-9) - 1, 0), tu.count - 1) }
    }

    /// Everything the device sensors give the pass on the motion track's time base, or nil without usable sensors.
    // py: engine/egosignals/series.py:sensor_series
    public static func sensorSeries(_ sens: Sensors?, _ mser: MotionSeries?, _ times: [Double], _ egoCfg: JSONValue,
                                    hfovDeg: Double, cadenceCache: Cadence.WindowCache? = nil,
                                    cadenceDt: Double? = nil) -> SensorSeries? {
        guard let sens, sens.has("gyro"), sens.has("accl") else { return nil }
        let mt = mser?.mt ?? times
        guard mt.count >= 2 else { return nil }
        let s = Imu.crop(sens, mt[0] - 6.0, mt[mt.count - 1] + 6.0)
        if s.count("gyro_t") < 200 || s.count("accl_t") < 100 { return nil }
        let icfg = egoCfg.section("imu")
        var out = SensorSeries(mt: mt, s: s)
        let (et, en) = Imu.motionEnergy(s, winS: icfg["activityWindowS"].double ?? 1.0)
        let tu = NP.arange(mt[0], mt[mt.count - 1] + 0.05, 0.1)
        var stDefault = JSONObject()
        for (k, v) in imuStationaryDefault { stDefault[k] = .number(v) }
        let stCfg = JSONValue.object(stDefault).merged(icfg.section("stationary"))
        let st = Cadence.estimateStationary(tu, NP.interp(tu, et, en), cfg: stCfg)
        out.statImu = nearest(tu, mt).map { st[$0] }
        let gu1 = Imu.gravityUnit(s, tauS: 1.0)
        out.gravity1 = gu1
        let (vt, vert, side) = Imu.verticalSignals(s, rateHz: icfg["cadenceRateHz"].double ?? 60.0, gravity1: gu1)
        let cad = Cadence.estimateCadence(vt, vert, windowS: egoCfg["cadenceWindowSeconds"].double ?? 4,
                                          bandHz: egoCfg["cadenceBandHz"].doubles ?? [0.8, 3.5],
                                          minPeakRatio: egoCfg["cadenceMinPeakRatio"].double ?? 3,
                                          dx: side, minStepHz: egoCfg["minStepHz"].double ?? 1.4,
                                          harmonicRatio: egoCfg["harmonicMinRatio"].double ?? 0.25,
                                          cache: cadenceCache, dtOverride: cadenceDt)
        out.cad = nearest(vt, mt).map { cad[$0] }
        var gcfg = icfg
        gcfg["gravityTauS"] = egoCfg["gravityTauS"].isNull ? .number("0.5") : egoCfg["gravityTauS"]
        if isMobile(sens) {
            let dev = (icfg["mobilePitchSource"].string ?? "grav") == "grav" ? Imu.gravityAnglesDevice(s, icfg) : nil
            // v26.4.2: the low-passed accelerometer angles are overwritten by the device gravity's, so only computed without it
            let (pt, pitch, roll) = dev ?? Imu.gravityAngles(s, gcfg)
            let off = icfg["mobileTimeOffsetS"].double ?? 0.0
            out.pitchSource = dev != nil ? "grav" : "accl"
            if dev == nil && off == 0.0 {
                let k = nearest(pt, mt)
                out.pitch = k.map { pitch[$0] }
                out.roll = k.map { roll[$0] }
                return out
            }
            let shifted = mt.map { $0 + off }
            out.pitch = NP.interp(shifted, pt, pitch)
            out.roll = NP.interp(shifted, pt, roll)
            return out
        }
        let (pt, pitch, roll) = Imu.gravityAngles(s, gcfg)
        let k = nearest(pt, mt)
        out.pitch = k.map { pitch[$0] }
        out.roll = k.map { roll[$0] }
        return out
    }

    /// The GPS state at `t` (the sample at or just before it), or nil.
    // py: engine/egosignals/series.py:gps_at
    public static func gpsAt(_ s: Sensors, _ t: Double, _ cfg: JSONValue) -> GpsState? {
        let gt = s.vector("gps_t")
        guard !gt.isEmpty else { return nil }
        let k = min(max(NP.searchRight(gt, t + 1e-9) - 1, 0), gt.count - 1)
        if abs(gt[k] - t) > 1.5 { return nil }
        let fix = Int(s.vector("gps_fix")[k]), dop = s.vector("gps_dop")[k]
        let good = fix >= (cfg["minFix"].int ?? 3) && dop <= (cfg["maxDop"].double ?? 2.5) && (cfg["enabled"].bool ?? true)
        let has = fix >= 2
        let g = s["gps"]!
        return GpsState(lat: has ? pyRound(g[k, 0], 7) : nil, lon: has ? pyRound(g[k, 1], 7) : nil,
                        speedMps: g[k, 3].isNaN ? nil : pyRound(g[k, 3], 2), dop: pyRound(dop, 2), fix: fix, good: good)
    }

    /// A mobile rig: the sensors come with the phone's host IMU (`imu.host`).
    // py: engine/egosignals/series.py:is_mobile
    public static func isMobile(_ sens: Sensors?) -> Bool { sens?.values["imu"]?["host"].truthy ?? false }

    // py: engine/egosignals/series.py:heading_device
    public static func headingDevice(_ source: String, _ egoCfg: JSONValue) -> Bool {
        if source == "device" { return true }
        return source == "auto" && (egoCfg["autoHeading"].string ?? "imu") == "device"
    }

    /// Fill `sser` with the gyro heading, its GPS-corrected twin and the device heading. `needGps` / `needDevice` false
    /// (the live refresh, when nothing reads them) skip the GPS course offset and the device heading series.
    // py: engine/egosignals/series.py:sensor_heading
    public static func sensorHeading(_ sser: inout SensorSeries, _ stat: [Bool]?, _ egoCfg: JSONValue,
                                     needGps: Bool = true, needDevice: Bool = true) {
        let icfg = egoCfg.section("imu")
        let mt = sser.mt
        let (h, bias, src) = Imu.headingSeries(sser.s, mt, statT: stat != nil ? mt : nil, stat: stat, icfg,
                                               gravity1: sser.gravity1)
        sser.headingImu = h
        sser.biasDegPerS = bias
        sser.biasSource = src
        sser.headingGps = h
        if needGps { sensorGpsHeading(&sser, egoCfg) }
        if needDevice, let dev = Imu.deviceHeadingSeries(sser.s, mt, icfg) {
            sser.headingDev = dev.rel
            sser.headingDevAbs = dev.abs
            sser.deviceHeading = (dev.source, dev.usable)
        }
    }

    /// The GPS-corrected heading (`headingGps`, `gpsUpdates`) over `headingImu`.
    public static func sensorGpsHeading(_ sser: inout SensorSeries, _ egoCfg: JSONValue) {
        let g = egoCfg.section("gps")
        if (g["enabled"].bool ?? true) && sser.s.has("gps") {
            let h = sser.headingImu
            let (off, updates, _) = Imu.gpsCourseOffset(sser.s, sser.mt, h, g)
            sser.headingGps = zip(h, off).map { $0 + $1 }
            sser.gpsUpdates = updates
        }
    }

    /// psi_w from the focus of expansion: (psi per t, valid per t, observations, estimates, median, iqr).
    /// The offline diagnostics of the Python info (harness shifts, segments) are not computed.
    // py: engine/egosignals/foe.py:walking_yaw_foe
    public static func walkingYawFoe(_ t: [Double], _ foe: [Double]?, _ lens: Lens, _ headingDeg: [Double],
                                     _ stationary: [Bool]?, _ cfg: JSONValue)
        -> (psi: [Double], valid: [Bool], observations: Int, estimates: Int, medianDeg: Double, iqrDeg: Double) {
        let zero = [Double](repeating: 0, count: t.count), no = [Bool](repeating: false, count: t.count)
        guard let foe, t.count >= 2, foe.count == t.count else { return (zero, no, 0, 0, 0, 0) }
        let win = cfg["windowS"].double ?? 20.0, minObs = cfg["minObs"].int ?? 30
        let clamp = cfg["clampDeg"].double ?? 25.0, hold = cfg["holdS"].double ?? 10.0
        let step = cfg["stepS"].double ?? 0.2
        let maxRate = cfg["maxYawRateDegS"].double ?? 6.0
        let bearing = foe.map { $0.isFinite ? lens.bearingDeg($0) : .nan }
        var ok = bearing.map(\.isFinite)
        let ahead = NP.interp(t.map { $0 + 0.5 }, t, headingDeg), behind = NP.interp(t.map { $0 - 0.5 }, t, headingDeg)
        for i in t.indices {
            ok[i] = ok[i] && abs(ahead[i] - behind[i]) < maxRate
            if let st = stationary { ok[i] = ok[i] && !st[i] }
        }
        let observations = ok.filter { $0 }.count
        var estT: [Double] = [], estV: [Double] = []
        for te in NP.arange(t[0], t[t.count - 1] + 1e-9, step) {
            let hi = NP.searchRight(t, te), lo = NP.searchRight(t, te - win)
            guard lo < hi else { continue }
            let sel = (lo..<hi).filter { ok[$0] }
            if sel.count < minObs { continue }
            estT.append(te)
            estV.append(max(-clamp, min(clamp, NP.median(sel.map { bearing[$0] }))))
        }
        if estT.isEmpty { return (zero, no, observations, 0, 0, 0) }
        var psi = zero, valid = no
        for i in t.indices {
            let k = NP.searchRight(estT, t[i]) - 1
            valid[i] = k >= 0 && t[i] - estT[max(k, 0)] <= hold
            psi[i] = valid[i] ? estV[max(k, 0)] : 0.0
        }
        let q25 = NP.percentile(estV, 25), q50 = NP.percentile(estV, 50), q75 = NP.percentile(estV, 75)
        return (psi, valid, observations, estT.count, pyRound(q50, 2), pyRound(q75 - q25, 2))
    }
}
