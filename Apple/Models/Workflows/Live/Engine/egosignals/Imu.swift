//
//  Imu.swift
//  HackEye
//
//  engine/egosignals/imu.py: heading (yaw about gravity), pitch / roll, bob / sway, motion energy, GPS course and step
//  length. Rule code: Double.
//

import Foundation

public nonisolated enum Imu {

    /// `ego.imu` axes and signs (`default_imu_cfg` merged with the config).
    public struct Axes: Sendable {
        public let up: Int, right: Int, forward: Int
        public let pitchSign: Double, rollSign: Double

        public init(_ imu: JSONValue) {
            up = imu["accelUpAxis"].int ?? 0
            right = imu["accelRightAxis"].int ?? 1
            forward = imu["accelForwardAxis"].int ?? 2
            pitchSign = imu["pitchSign"].double ?? -1
            rollSign = imu["rollSign"].double ?? -1
        }
    }

    /// `default_imu_cfg()` merged with `cfg` (Python `{**default_imu_cfg(), **cfg}`).
    // py: engine/egosignals/imu.py:default_imu_cfg
    public static func config(_ cfg: JSONValue) -> JSONValue {
        let d: [(String, String)] = [
            ("yawSign", "-1.0"), ("gravityTauS", "0.5"), ("yawGravityTauS", "1.0"), ("accelUpAxis", "0"),
            ("accelRightAxis", "1"), ("accelForwardAxis", "2"), ("pitchSign", "-1.0"), ("rollSign", "-1.0"),
            ("biasMinStationaryS", "2.0"), ("biasLowFraction", "0.2"), ("timeOffsetS", "-0.10"),
        ]
        var o = JSONObject()
        for (k, v) in d { o[k] = .number(v) }
        return JSONValue.object(o).merged(cfg)
    }

    /// Centred moving average over `winS` of an irregularly stamped (N, C) signal.
    // py: engine/egosignals/imu.py:smooth
    public static func smooth(_ t: [Double], _ x: NDArray, _ winS: Double) -> NDArray {
        guard t.count >= 2, winS > 0 else { return x }
        let n = x.count, c = x.rowWidth
        // cs = vstack([zeros, cumsum(x, axis=0)])
        var cs = [Double](repeating: 0, count: (n + 1) * c)
        for i in 0..<n { for j in 0..<c { cs[(i + 1) * c + j] = cs[i * c + j] + x.data[i * c + j] } }
        var out = [Double](repeating: 0, count: n * c)
        for i in 0..<n {
            let lo = NP.searchLeft(t, t[i] - winS / 2.0), hi = NP.searchRight(t, t[i] + winS / 2.0)
            let d = Double(max(hi - lo, 1))
            for j in 0..<c { out[i * c + j] = (cs[hi * c + j] - cs[lo * c + j]) / d }
        }
        return NDArray(shape: x.shape, data: out)
    }

    /// The row norms of an (N, 3) array (`np.linalg.norm(a, axis=1)`).
    static func norms(_ a: NDArray) -> [Double] {
        let c = a.rowWidth
        return (0..<a.count).map { i in
            var s = 0.0
            for j in 0..<c { s += a.data[i * c + j] * a.data[i * c + j] }
            return s.squareRoot()
        }
    }

    /// The low-passed accelerometer, unit length, per accel sample.
    // py: engine/egosignals/imu.py:gravity_unit
    public static func gravityUnit(_ s: Sensors, tauS: Double) -> NDArray {
        var g = smooth(s.vector("accl_t"), s["accl"]!, tauS)
        let n = norms(g), c = g.rowWidth
        for i in 0..<g.count { for j in 0..<c { g.data[i * c + j] /= max(n[i], 1e-9) } }
        return g
    }

    /// (gyro times, yaw rate rad/s about gravity; + = turning right).
    // py: engine/egosignals/imu.py:yaw_rate
    /// `gravity1`: the caller's `gravityUnit(s, tauS: 1.0)` of the same sensors, reused when the yaw tau is 1.0 too.
    public static func yawRate(_ s: Sensors, _ cfg: JSONValue, gravity1: NDArray? = nil) -> (t: [Double], rate: [Double]) {
        let c = config(cfg)
        let tau = c["yawGravityTauS"].double ?? 1.0
        let gu = tau == 1.0 ? (gravity1 ?? gravityUnit(s, tauS: tau)) : gravityUnit(s, tauS: tau)
        let gt = s.vector("gyro_t"), at = s.vector("accl_t")
        let cols = (0..<3).map { NP.interp(gt, at, gu.column($0)) }
        let gyro = s["gyro"]!
        let sign = c["yawSign"].double ?? -1
        let rate = (0..<gt.count).map { i in
            sign * (gyro[i, 0] * cols[0][i] + gyro[i, 1] * cols[1][i] + gyro[i, 2] * cols[2][i])
        }
        return (gt, rate)
    }

    // py: engine/egosignals/imu.py:spans
    public static func spans(_ t: [Double], _ flag: [Bool], minS: Double) -> [(Double, Double)] {
        var out: [(Double, Double)] = []
        var start: Double?
        for k in t.indices {
            if flag[k] && start == nil { start = t[k] }
            if (!flag[k] || k == t.count - 1), let st = start {
                if t[k] - st >= minS { out.append((st, t[k])) }
                start = nil
            }
        }
        return out
    }

    /// (bias rad/s per gyro sample, source): median rate over the long stationary spans, else the lowest-|rate| one.
    // py: engine/egosignals/imu.py:estimate_bias
    public static func estimateBias(_ gt: [Double], _ rate: [Double], statT: [Double]?, stat: [Bool]?,
                                    _ cfg: JSONValue) -> ([Double], String) {
        let c = config(cfg)
        if let st = statT, let sf = stat, st.count > 1 {
            var centers: [Double] = [], vals: [Double] = []
            for (a, b) in spans(st, sf, minS: c["biasMinStationaryS"].double ?? 2.0) {
                let sel = gt.indices.filter { gt[$0] >= a && gt[$0] <= b }.map { rate[$0] }
                if sel.count > 50 {
                    centers.append(0.5 * (a + b))
                    vals.append(NP.median(sel))
                }
            }
            if !centers.isEmpty { return (NP.interp(gt, centers, vals), "stationary") }
        }
        if rate.count < 100 { return ([Double](repeating: 0, count: rate.count), "none") }
        let k = max(50, Int(Double(rate.count) * (c["biasLowFraction"].double ?? 0.2)))
        // np.argsort(|rate|) (quicksort, not stable): only the selected SET matters for the median
        let order = rate.indices.sorted { abs(rate[$0]) < abs(rate[$1]) }.prefix(k)
        return ([Double](repeating: NP.median(order.map { rate[$0] }), count: rate.count), "lowest")
    }

    /// Heading (deg) at `times`, 0 at the first time, + = right turn; info {biasDegPerS, biasSource}.
    // py: engine/egosignals/imu.py:heading_series
    public static func headingSeries(_ s: Sensors, _ times: [Double], statT: [Double]?, stat: [Bool]?,
                                     _ cfg: JSONValue, gravity1: NDArray? = nil) -> ([Double], biasDegPerS: Double, biasSource: String) {
        let (gt, rate) = yawRate(s, cfg, gravity1: gravity1)
        let bias: [Double], src: String
        if let b = s.values["gyro_bias_corrected"], b.truthy {
            (bias, src) = ([Double](repeating: 0, count: rate.count), "device")
        } else {
            (bias, src) = estimateBias(gt, rate, statT: statT, stat: stat, cfg)
        }
        var dt = [Double](repeating: 0, count: gt.count)
        for i in 1..<max(gt.count, 1) { dt[i] = gt[i] - gt[i - 1] }
        let cum = NP.cumsum((0..<gt.count).map { (rate[$0] - bias[$0]) * dt[$0] }).map(degrees)
        let off = cfg["timeOffsetS"].double ?? 0.0
        let h = NP.interp(times.map { $0 + off }, gt, cum)
        let h0 = h.first ?? 0
        return (h.map { $0 - h0 }, pyRound(degrees(NP.median(bias)), 4), src)
    }

    /// Heading of the camera axis (deg, + = clockwise from above) per attitude quaternion (x y z w), NaN where unusable.
    // py: engine/egosignals/imu.py:attitude_heading
    public static func attitudeHeading(_ q: NDArray) -> [Double] {
        (0..<q.count).map { i in
            let x = q[i, 0], y = q[i, 1], z = q[i, 2], w = q[i, 3]
            let finite = x.isFinite && y.isFinite && z.isFinite && w.isFinite
            let nrm = (((x * x + y * y) + z * z) + w * w).squareRoot()
            let fx = -2.0 * (x * z + y * w), fy = -2.0 * (y * z - x * w)
            let ok = finite && abs(nrm - 1.0) < 0.1 && hypot(fx, fy) >= 0.25
            return ok ? -degrees(atan2(fy, fx)) : .nan
        }
    }

    /// (relative heading, absolute heading, info) from the phone's fused attitude at `times`, or nil.
    // py: engine/egosignals/imu.py:device_heading_series
    public static func deviceHeadingSeries(_ s: Sensors, _ times: [Double], _ cfg: JSONValue)
        -> (rel: [Double], abs: [Double], source: String, usable: Double)? {
        let tAll = s.vector("heading_t")
        guard tAll.count >= 2 else { return nil }
        var src = "q"
        var h: [Double]?
        if let q = s["q"], q.count == tAll.count { h = attitudeHeading(q) }
        func finiteFrac(_ a: [Double]) -> Double { Double(a.filter(\.isFinite).count) / Double(max(a.count, 1)) }
        if h == nil || finiteFrac(h!) < 0.5 {
            let raw = s["heading"]?.data ?? [Double](repeating: .nan, count: tAll.count)
            if raw.count != tAll.count { return nil }
            src = "headingDeg"
            h = raw.map { $0 >= 0.0 ? $0 : .nan }
        }
        let hh = h!
        let okFrac = finiteFrac(hh)
        if okFrac < 0.5 { return nil }
        let keep = hh.indices.filter { hh[$0].isFinite }
        let t = keep.map { tAll[$0] }
        let unwrapped = NP.unwrap(keep.map { radians(hh[$0]) }).map(degrees)
        let off = cfg["timeOffsetS"].double ?? 0.0
        let ha = NP.interp(times.map { $0 + off }, t, unwrapped)
        guard let a0 = ha.first else { return nil }
        return (ha.map { $0 - a0 }, ha, src, pyRound(okFrac, 3))
    }

    /// (accel times, pitch deg, roll deg) from the low-passed accelerometer.
    // py: engine/egosignals/imu.py:gravity_angles
    public static func gravityAngles(_ s: Sensors, _ cfg: JSONValue) -> (t: [Double], pitch: [Double], roll: [Double]) {
        let c = config(cfg)
        let g = gravityUnit(s, tauS: c["gravityTauS"].double ?? 0.5)
        let ax = Axes(c)
        var pitch = [Double](repeating: 0, count: g.count), roll = pitch
        for i in 0..<g.count {
            let up = g[i, ax.up], right = g[i, ax.right], fwd = g[i, ax.forward]
            pitch[i] = degrees(atan2(fwd, hypot(up, right))) * ax.pitchSign
            roll[i] = degrees(atan2(right, up)) * ax.rollSign
        }
        return (s.vector("accl_t"), pitch, roll)
    }

    /// (times, pitch deg, roll deg) from the phone's gravity vector (no low-pass); nil without a usable `grav`.
    // py: engine/egosignals/imu.py:gravity_angles_device
    public static func gravityAnglesDevice(gravT: [Double], grav: [[Double]], axes: Axes)
        -> (t: [Double], pitch: [Double], roll: [Double])? {
        guard gravT.count >= 2, grav.count == gravT.count else { return nil }
        var pitch = [Double](repeating: 0, count: grav.count), roll = pitch
        for (i, g) in grav.enumerated() {
            let n = max((g[0] * g[0] + g[1] * g[1] + g[2] * g[2]).squareRoot(), 1e-9)
            let up = g[axes.up] / n, right = g[axes.right] / n, fwd = g[axes.forward] / n
            pitch[i] = degrees(atan2(fwd, hypot(up, right))) * axes.pitchSign
            roll[i] = degrees(atan2(right, up)) * axes.rollSign
        }
        return (gravT, pitch, roll)
    }

    // py: engine/egosignals/imu.py:gravity_angles_device
    public static func gravityAnglesDevice(_ s: Sensors, _ cfg: JSONValue) -> (t: [Double], pitch: [Double], roll: [Double])? {
        guard let g = s["grav"], s.has("grav_t"), s.count("grav_t") >= 2, g.count == s.count("grav_t") else { return nil }
        return gravityAnglesDevice(gravT: s.vector("grav_t"), grav: (0..<g.count).map { Array(g.row($0)) },
                                   axes: Axes(config(cfg)))
    }

    /// (uniform times, acceleration along gravity, sideways acceleration) at `rateHz`.
    // py: engine/egosignals/imu.py:vertical_signals
    public static func verticalSignals(_ s: Sensors, rateHz: Double = 60.0, gravity1: NDArray? = nil)
        -> (t: [Double], vert: [Double], side: [Double]) {
        let t = s.vector("accl_t"), a = s["accl"]!
        let gu = gravity1 ?? gravityUnit(s, tauS: 1.0)
        var vert = [Double](repeating: 0, count: a.count), side = vert
        for i in 0..<a.count {
            vert[i] = a[i, 0] * gu[i, 0] + a[i, 1] * gu[i, 1] + a[i, 2] * gu[i, 2]
            side[i] = a[i, 1] - gu[i, 1] * vert[i]
        }
        let tu = NP.arange(t[0], t[t.count - 1], 1.0 / rateHz)
        return (tu, NP.interp(tu, t, vert), NP.interp(tu, t, side))
    }

    /// (accel times, accel std + 2 x gyro std over `winS`).
    // py: engine/egosignals/imu.py:motion_energy
    public static func motionEnergy(_ s: Sensors, winS: Double = 1.0) -> (t: [Double], energy: [Double]) {
        let t = s.vector("accl_t")
        let an = norms(s["accl"]!)
        let m1 = smooth(t, NDArray(an), winS).data
        let m2 = smooth(t, NDArray(an.map { $0 * $0 }), winS).data
        let aStd = (0..<an.count).map { max(m2[$0] - m1[$0] * m1[$0], 0.0).squareRoot() }
        let gn = norms(s["gyro"]!)
        let gT = s.vector("gyro_t")
        let g1 = smooth(gT, NDArray(gn), winS).data
        let g2 = smooth(gT, NDArray(gn.map { $0 * $0 }), winS).data
        let gStd = (0..<gn.count).map { max(g2[$0] - g1[$0] * g1[$0], 0.0).squareRoot() }
        let gi = NP.interp(t, gT, gStd)
        return (t, (0..<t.count).map { aStd[$0] + 2.0 * gi[$0] })
    }

    /// psi_w (the walking direction right of the camera axis, deg) from the GPS course minus the ABSOLUTE camera
    /// heading: (psi per `times`, valid per `times`, observations, estimates, medianDeg, iqrDeg).
    // py: engine/egosignals/imu.py:walking_yaw
    public static func walkingYaw(_ s: Sensors, _ times: [Double], _ headingAbs: [Double], _ c: JSONValue)
        -> (psi: [Double], valid: [Bool], observations: Int, estimates: Int, medianDeg: Double, iqrDeg: Double) {
        let zero = [Double](repeating: 0, count: times.count), no = [Bool](repeating: false, count: times.count)
        guard s.has("gps"), s.count("gps_t") >= 10, times.count >= 2 else { return (zero, no, 0, 0, 0, 0) }
        let good = gpsGood(s, minFix: c["minFix"].int ?? 3, maxDop: c["maxDop"].double ?? 2.0)
        if good.filter({ $0 }).count < 20 { return (zero, no, 0, 0, 0, 0) }
        let gt = s.vector("gps_t")
        let (x, y) = gpsXY(s)
        let w = c["courseWindowS"].double ?? 8.0
        let minTr = c["courseMinTravelM"].double ?? 6.0, minSp = c["courseMinSpeedMps"].double ?? 0.6
        let maxTurn = c["courseMaxTurnDeg"].double ?? 25.0
        let winS = c["windowS"].double ?? 30.0, minObs = c["minObs"].int ?? 8
        let clamp = c["clampDeg"].double ?? 25.0, hold = c["holdS"].double ?? 120.0
        let minFixes = minCourseFixes(gt, w)
        var obsT: [Double] = [], obsR: [Double] = []
        for T in NP.arange(max(gt[0], times[0]) + w, min(gt[gt.count - 1], times[times.count - 1]), 1.0) {
            let idx = gt.indices.filter { good[$0] && gt[$0] > T - w && gt[$0] <= T }
            if Double(idx.count) < minFixes { continue }
            let dx = x[idx.last!] - x[idx[0]], dy = y[idx.last!] - y[idx[0]]
            let dist = hypot(dx, dy), span = gt[idx.last!] - gt[idx[0]]
            if dist < minTr || span <= 0 || dist / span < minSp { continue }
            let hw = NP.interp([T - w, T - w / 2.0, T], times, headingAbs)
            if !hw.allSatisfy(\.isFinite) || abs(wrapDeg(hw[2] - hw[0])) > maxTurn { continue }
            obsT.append(T)
            obsR.append(wrapDeg(degrees(atan2(dx, dy)) - hw[1]))
        }
        if obsT.isEmpty { return (zero, no, 0, 0, 0, 0) }
        var estT: [Double] = [], estV: [Double] = []
        for k in obsT.indices {
            let lo = NP.searchRight(obsT, obsT[k] - winS)
            let r = Array(obsR[lo...k])
            if r.count < minObs { continue }
            let m0 = degrees(atan2(NP.mean(r.map { sin(radians($0)) }), NP.mean(r.map { cos(radians($0)) })))
            estT.append(obsT[k])
            estV.append(max(-clamp, min(clamp, m0 + NP.median(r.map { wrapDeg($0 - m0) }))))
        }
        if estT.isEmpty { return (zero, no, obsT.count, 0, 0, 0) }
        var psi = zero, valid = no
        for i in times.indices {
            let k = NP.searchRight(estT, times[i]) - 1
            valid[i] = k >= 0 && times[i] - estT[max(k, 0)] <= hold
            psi[i] = valid[i] ? estV[max(k, 0)] : 0.0
        }
        let v = psi.indices.filter { valid[$0] }.map { psi[$0] }
        let med = v.isEmpty ? 0 : pyRound(NP.median(v), 2)
        let iqr = v.isEmpty ? 0 : pyRound(NP.percentile(v, 75) - NP.percentile(v, 25), 2)
        return (psi, valid, obsT.count, estT.count, med, iqr)
    }

    // MARK: GPS

    // py: engine/egosignals/imu.py:gps_good
    public static func gpsGood(_ s: Sensors, minFix: Int, maxDop: Double) -> [Bool] {
        let fix = s.vector("gps_fix"), dop = s.vector("gps_dop")
        return fix.indices.map { fix[$0] >= Double(minFix) && dop[$0] <= maxDop }
    }

    /// Local east / north metres of every GPS sample (origin = the first fixed sample).
    // py: engine/egosignals/imu.py:gps_xy
    public static func gpsXY(_ s: Sensors) -> (x: [Double], y: [Double]) {
        let g = s["gps"]!
        let lat = g.column(0), lon = g.column(1)
        let fix = s.vector("gps_fix")
        let i0 = fix.firstIndex { $0 >= 2 } ?? 0
        let c = cos(radians(lat[i0]))
        return (lon.map { ($0 - lon[i0]) * 111320.0 * c }, lat.map { ($0 - lat[i0]) * 110540.0 })
    }

    /// The sensors restricted to [t0, t1] (each stream by its own `*_t`); the other keys are dropped.
    // py: engine/egosignals/imu.py:crop
    public static func crop(_ s: Sensors, _ t0: Double, _ t1: Double) -> Sensors {
        let groups: [[String]] = [
            ["heading", "heading_t", "q"], ["gyro", "gyro_t"], ["accl", "accl_t"], ["grav", "grav_t"],
            ["gps", "gps_t", "gps_fix", "gps_dop", "gps_utc"], ["shut", "shut_t"], ["isog", "isog_t"],
        ]
        var out = Sensors()
        for keys in groups {
            guard let tt = s[keys[1]] else { continue }
            let m = tt.data.map { $0 >= t0 && $0 <= t1 }
            for k in keys { if let a = s[k] { out.arrays[k] = a.rows(where: m) } }
        }
        if let b = s.values["gyro_bias_corrected"] { out.values["gyro_bias_corrected"] = b }
        return out
    }

    // py: engine/egosignals/imu.py:wrap_deg
    public static func wrapDeg(_ d: Double) -> Double { pyMod(d + 180.0, 360.0) - 180.0 }

    // py: engine/egosignals/imu.py:_min_course_fixes
    static func minCourseFixes(_ gt: [Double], _ w: Double) -> Double {
        let md = gt.count > 1 ? NP.median(NP.diff(gt)) : 0
        let rate = gt.count > 1 && md > 0 ? 1.0 / md : 18.0
        return rate >= 10.0 ? 0.5 * w * 18 * 0.5 : max(4.0, 0.5 * w * rate * 0.5)
    }

    /// The slow GPS correction of a heading series: (offset degrees per `ht`, updates, meanOffsetDeg).
    // py: engine/egosignals/imu.py:gps_course_offset
    public static func gpsCourseOffset(_ s: Sensors, _ ht: [Double], _ heading: [Double], _ cfg: JSONValue)
        -> (offset: [Double], updates: Int, meanOffsetDeg: Double) {
        let zero = [Double](repeating: 0, count: ht.count)
        guard s.has("gps"), s.count("gps_t") >= 10, !ht.isEmpty else { return (zero, 0, 0) }
        let good = gpsGood(s, minFix: cfg["minFix"].int ?? 3, maxDop: cfg["maxDop"].double ?? 2.5)
        if good.filter({ $0 }).count < 20 { return (zero, 0, 0) }
        let gt = s.vector("gps_t")
        let (x, y) = gpsXY(s)
        let w = cfg["courseWindowS"].double ?? 8.0
        let minTr = cfg["courseMinTravelM"].double ?? 6.0, minSp = cfg["courseMinSpeedMps"].double ?? 0.6
        let maxTurn = cfg["courseMaxTurnDeg"].double ?? 25.0, reject = cfg["courseRejectDeg"].double ?? 60.0
        let tau = cfg["courseTauS"].double ?? 30.0, initN = cfg["courseInitN"].int ?? 5
        let minFixes = minCourseFixes(gt, w)
        var upsR: [Double] = []
        var e: Double?, e0: Double?, lastT = 0.0
        var evT: [Double] = [], evV: [Double] = []
        var updates = 0
        for T in NP.arange(max(gt[0], ht[0]) + w, min(gt[gt.count - 1], ht[ht.count - 1]), 1.0) {
            let idx = gt.indices.filter { good[$0] && gt[$0] > T - w && gt[$0] <= T }
            if Double(idx.count) < minFixes { continue }
            let dx = x[idx.last!] - x[idx[0]], dy = y[idx.last!] - y[idx[0]]
            let dist = hypot(dx, dy), span = gt[idx.last!] - gt[idx[0]]
            if dist < minTr || span <= 0 || dist / span < minSp { continue }
            let hw = NP.interp([T - w, T - w / 2.0, T], ht, heading)
            if abs(wrapDeg(hw[2] - hw[0])) > maxTurn { continue }
            let r = wrapDeg(degrees(atan2(dx, dy)) - hw[1])
            guard let ee0 = e0, var ee = e else {
                upsR.append(r)
                if upsR.count >= initN {
                    let med = NP.median(upsR)
                    if NP.median(upsR.map { abs(wrapDeg($0 - med)) }) < 30.0 {
                        e = med; e0 = med
                        lastT = T
                    } else {
                        upsR.removeFirst()
                    }
                }
                continue
            }
            if abs(wrapDeg(r - ee)) > reject { continue }
            let a = 1.0 - exp(-(T - lastT) / tau)
            ee += a * wrapDeg(r - ee)
            e = ee
            lastT = T
            evT.append(T)
            evV.append(wrapDeg(ee - ee0))
            updates += 1
        }
        if evT.isEmpty { return (zero, 0, 0) }
        let out = ht.map { v -> Double in
            let k = NP.searchRight(evT, v) - 1
            return k >= 0 ? evV[k] : 0.0
        }
        return (out, updates, pyRound(NP.mean(out), 2))
    }

    /// The step length from the GPS speed over the step cadence (median), or nil.
    // py: engine/egosignals/imu.py:gps_step_length
    public static func gpsStepLength(_ s: Sensors, mt: [Double], cadence: [Double], stationary: [Bool]?,
                                     _ cfg: JSONValue) -> GpsStep? {
        guard s.has("gps"), s.count("gps_t") >= 10 else { return nil }
        let gt = s.vector("gps_t")
        let good = gpsGood(s, minFix: cfg["minFix"].int ?? 3, maxDop: cfg["maxDop"].double ?? 2.5)
        guard good.contains(true), mt.count >= 2 else { return nil }
        let spd = s["gps"]!.column(3)
        let minCad = cfg["minCadenceHz"].double ?? 1.0, minSpeed = cfg["minSpeedMps"].double ?? 0.5
        var ratio: [Double] = []
        for g in gt.indices {
            var k = min(max(NP.searchLeft(mt, gt[g]), 1), mt.count - 1)
            if abs(mt[k - 1] - gt[g]) <= abs(mt[k] - gt[g]) { k -= 1 }
            let cad = cadence[k]
            let st = stationary.map { $0[k] } ?? false
            if good[g] && abs(mt[k] - gt[g]) <= 0.25 && gt[g] >= mt[0] && gt[g] <= mt[mt.count - 1]
                && cad.isFinite && cad >= minCad && !st && spd[g] >= minSpeed {
                ratio.append(spd[g] / cad)
            }
        }
        if ratio.isEmpty { return nil }
        let dt = gt.count > 1 ? NP.median(NP.diff(gt)) : 0.055
        let windowsS = Double(ratio.count) * dt
        if windowsS < (cfg["minS"].double ?? 10.0) { return nil }
        let rng = cfg["rangeM"].doubles ?? [0.5, 1.1]
        let raw = NP.median(ratio)
        return GpsStep(stepM: min(rng[1], max(rng[0], raw)), raw: raw, windowsS: windowsS, samples: ratio.count,
                       p10: NP.percentile(ratio, 10), p90: NP.percentile(ratio, 90))
    }

    // py: engine/egosignals/imu.py:gps_step_length (its result dict)
    public struct GpsStep: Sendable {
        public var stepM: Double, raw: Double, windowsS: Double
        public var samples: Int
        public var p10: Double, p90: Double
    }
}

/// `np.interp(x, xp, fp)` for one x: numpy's formula (slope from the bracketing pair, the end values outside).
public nonisolated func npInterp(_ x: Double, _ xp: [Double], _ fp: [Double]) -> Double {
    guard let first = xp.first, let last = xp.last else { return .nan }
    if x.isNaN { return .nan }
    if x < first { return fp[0] }
    if x > last { return fp[fp.count - 1] }
    if x == last { return fp[fp.count - 1] }
    // binary search: xp[j] <= x < xp[j + 1]
    var lo = 0, hi = xp.count - 1
    while hi - lo > 1 {
        let mid = (lo + hi) / 2
        if xp[mid] <= x { lo = mid } else { hi = mid }
    }
    if x == xp[lo] { return fp[lo] }
    let slope = (fp[hi] - fp[lo]) / (xp[hi] - xp[lo])
    var r = slope * (x - xp[lo]) + fp[lo]
    if r.isNaN {
        r = slope * (x - xp[hi]) + fp[hi]
        if r.isNaN, fp[lo] == fp[hi] { r = fp[lo] }
    }
    return r
}

/// `np.searchsorted(a, v)` (side "left"): the first index with a[i] >= v.
public nonisolated func npSearchSortedLeft(_ a: [Double], _ v: Double) -> Int {
    var lo = 0, hi = a.count
    while lo < hi {
        let mid = (lo + hi) / 2
        if a[mid] < v { lo = mid + 1 } else { hi = mid }
    }
    return lo
}
