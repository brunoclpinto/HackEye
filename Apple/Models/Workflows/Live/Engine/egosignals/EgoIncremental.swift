//
//  EgoIncremental.swift
//  HackEye
//
//  HKA26.4 26.4.4: the ego series of a live run, run-anchored and incremental. It is the Lab's whole-run batch
//  (`Stages.egoSeries` lean + `walkingFrame`) evaluated over the samples received so far, maintained instead of rebuilt:
//  every value at a frame equals what `egoSeries` returns over the same motion samples and the same IMU / GPS samples
//  (cropped to the run +-6 s), bit for bit.
//
//  How it stays exact (the batch formulas are all append-stable except at their edges):
//  * Grids are anchored once and filled `start + i * delta` (numpy's `arange` fill, `Grid`), so a longer run only adds
//    points: the 60 Hz vertical grid at the first IMU sample of the crop, the cadence grid at the same start with the step
//    fixed at setup, the 10 Hz stationary grid and the 0.2 s FOE grid at the first motion sample.
//  * Running sums start at the first sample of the run and add in order, as the batch's `cumsum`: the moving-average sums
//    of the accelerometer (gravity unit) and of the motion energy, the IMU heading (rate * dt), the flow heading.
//  * Per-sample outputs that look ahead (centred 1 s moving averages, the `ahead` +0.5 s of the FOE gate, the numpy
//    `interp` onto the next sample, the nearest lookups, the stationary median and hysteresis, the cadence windows and
//    their hold) are final once the samples they read can no longer change; each structure keeps `final` counters and
//    recomputes only the rows after them (the "provisional" tail, about 1.5 s of motion rows, 8 cadence windows) from
//    checkpoints of the running state. A row is declared final only by a conservative rule, so the worst error is some
//    extra recomputation, never a stale value.
//
//  Supported setup: a phone (`imu.host`) with device-motion samples (accel, gyro, gravity on one time axis, strictly
//  increasing), corrected gyro bias, the IMU heading without GPS course, the FOE walking frame, the device gravity
//  pitch. Anything else (or a sample out of order, a lost block, a tie in the rounding of a window length) leaves `valid`
//  false and the runner falls back to the 30 s rebuild.
//

import Foundation

// MARK: - The samples that arrive

/// New motion samples (the columns the series read).
public nonisolated struct EgoMotionBlock: Sendable {
    public var t: [Double] = [], dx: [Double] = [], foe: [Double] = []
    /// Rows the source no longer holds were skipped: the series cannot continue.
    public var lost = false
    public init() {}
}

/// New IMU samples on one time axis (video clock), axes already mapped: accelerometer in the reaction convention,
/// gyro, gravity (negated), 3 values per row.
public nonisolated struct EgoIMUBlock: Sendable {
    public var t: [Double] = [], accl: [Double] = [], gyro: [Double] = [], grav: [Double] = []
    public var lost = false
    public init() {}
}

/// New GPS fixes: time, fix, dop, and `gps` (5 per row: lat, lon, alt, speed, speed).
public nonisolated struct EgoGPSBlock: Sendable {
    public var t: [Double] = [], fix: [Double] = [], dop: [Double] = [], gps: [Double] = []
    public var lost = false
    public init() {}
}

/// Where the incremental series pull their samples from (each sample is handed over once).
public nonisolated protocol EgoSource: AnyObject {
    func drainMotion() -> EgoMotionBlock
    /// The IMU samples with video time in [lo, hi] not handed over yet; earlier ones are dropped, later ones wait.
    func drainIMU(lo: Double, hi: Double) -> EgoIMUBlock
    func drainGPS(lo: Double, hi: Double) -> EgoGPSBlock
}

// MARK: - Engine

public nonisolated final class EgoIncremental: @unchecked Sendable {

    // MARK: columns
    enum ImuC {
        static let t = 0, ax = 1, ay = 2, az = 3, gx = 4, gy = 5, gz = 6, vx = 7, vy = 8, vz = 9
        /// Inclusive running sums (the batch's `cs[i + 1]`): accelerometer rows, |a|, |a|^2, |gyro|, |gyro|^2.
        static let sax = 10, say = 11, saz = 12, san = 13, san2 = 14, sgn = 15, sgn2 = 16
        static let ux = 17, uy = 18, uz = 19, vert = 20, side = 21, rate = 22, cum = 23, cumDeg = 24, energy = 25
        static let w = 26
    }
    enum VtC { static let t = 0, vert = 1, side = 2, held = 3, w = 4 }
    enum TcC { static let t = 0, yu = 1, xu = 2, w = 3 }
    enum StC { static let t = 0, eu = 1, st = 2, w = 3 }
    enum MtC { static let t = 0, flow = 1, bear = 2, cad = 3, stat = 4, hcum = 5, ok = 6, psi = 7, valid = 8, w = 9 }
    enum GpC { static let t = 0, fix = 1, dop = 2, lat = 3, lon = 4, alt = 5, sp = 6, w = 7 }

    /// Seconds of history the rings keep (the stage record's 30 s plus margin; the FOE window is 20 s).
    static let keepS = 40.0

    // MARK: configuration (read once)
    private let lens: Lens
    private let flowPinhole: Bool
    private let flowW: Double, flowFx: Double, hfovDeg: Double
    private let halfG: Double, halfE: Double, maxHalf: Double
    private let yawSign: Double
    private let headingOff: Double, pitchOff: Double
    private let axes: Imu.Axes
    private let rateHz: Double
    private let cadWindowS: Double, cadBand: (Double, Double), cadMinPeakRatio: Double, cadMinStepHz: Double
    private let cadHarmonic: Double
    private let statN: Int, statEnterPx: Double, statLeavePx: Double, statEnterS: Double, statLeaveS: Double
    private let foeWin: Double, foeMinObs: Int, foeClamp: Double, foeHold: Double, foeStep: Double, foeMaxRate: Double

    /// False once a sample or a rounding cannot be followed exactly; the runner then rebuilds from windows.
    public private(set) var valid = true
    /// True once `update` has run over at least two motion and two IMU samples (before that the series hold nothing).
    public private(set) var updated = false
    /// The cadence grid's step, fixed when the grid first has 8 points (`estimate_cadence` takes the median of the
    /// grid's diffs, which moves in the last bits as a run grows). Nil before.
    public private(set) var cadenceDt: Double?
    /// HKA26.5 26.5.3: the time (video clock) of the newest IMU / GPS sample `ingest` took in so far (the timings'
    /// `sensorCut`); nil before the first one.
    public private(set) var lastIMUT: Double?
    public private(set) var lastGPST: Double?

    // MARK: data
    private var imu = Rows(w: ImuC.w, reserve: 4600)
    private var vt = Rows(w: VtC.w, reserve: 2600)
    private var tc = Rows(w: TcC.w, reserve: 2600)
    private var win = Rows(w: 2, reserve: 500)
    private var ts = Rows(w: StC.w, reserve: 500)
    private var mt = Rows(w: MtC.w, reserve: 1400)
    private var gps = Rows(w: GpC.w, reserve: 64)
    private var gpsSensorsCache: (end: Int, sensors: Sensors)?
    private var estT: [Double] = [], estV: [Double] = []

    private var mt0 = 0.0, mtLast = 0.0
    private var imuT0: Double?

    // finality counters (absolute row counts: rows below are final)
    private var fImu = 0
    private var ptrG = (lo: 0, hi: 0), ptrE = (lo: 0, hi: 0)
    private var vFinal = 0, cFinal = 0, wFinal = 0, outFinal = 0, sFinal = 0
    private var hFinalK = 0, cadFinalK = 0, statFinalK = 0, okFinal = 0, teFinal = 0, estCommit = 0, psiFinalK = 0
    private var obsCommitted = 0
    private var h0 = 0.0, h0Final = false
    /// v26.4.10: the FOE walking yaw runs (the "foe" walking frame); with "arkit" the FOE gate, estimates and psi are skipped.
    private(set) var foeOn = true
    // checkpoints
    private var holdLast = Double.nan, holdLastT = -Double.infinity
    private var stState = false, stSinceSet = false, stSince = 0.0
    // cadence parameters from the fixed step
    private var cadGrid: Grid?
    private var cadWin = 0, cadMinN = 0, cadStride = 0
    private var plans: [Int: Cadence.Plan] = [:]

    // MARK: setup

    /// Nil when the run is not one the incremental series follow exactly (see the file header).
    public init?(_ s: RunState) {
        guard s.mobile, let ss = s.sser, let sens = s.sensors, s.lens != nil else { return nil }
        let kind = Stages.walkingFrameKind(s)
        guard kind == "foe" || kind == "arkit" else { return nil }
        foeOn = kind == "foe"
        guard s.headingSource == "imu", !s.useGps else { return nil }
        guard sens.values["gyro_bias_corrected"]?.truthy == true, ss.pitchSource == "grav" else { return nil }
        let at = sens.vector("accl_t")
        guard !at.isEmpty, at == sens.vector("gyro_t"), at == sens.vector("grav_t") else { return nil }
        let icfg = s.egoCfg.section("imu")
        let c = Imu.config(icfg)
        guard (c["yawGravityTauS"].double ?? 1.0) == 1.0 else { return nil }
        lens = s.lens
        if let fl = s.flowLens, fl.model == .pinhole {
            flowPinhole = true; flowW = fl.w; flowFx = fl.fx
        } else {
            flowPinhole = false; flowW = 0; flowFx = 0
        }
        hfovDeg = s.settings.hfovDeg
        let winS = icfg["activityWindowS"].double ?? 1.0
        guard winS > 0 else { return nil }
        halfG = 1.0 / 2.0
        halfE = winS / 2.0
        maxHalf = max(halfG, halfE)
        yawSign = c["yawSign"].double ?? -1
        headingOff = icfg["timeOffsetS"].double ?? 0.0
        pitchOff = icfg["mobileTimeOffsetS"].double ?? 0.0
        axes = Imu.Axes(c)
        rateHz = icfg["cadenceRateHz"].double ?? 60.0
        let ego = s.egoCfg
        cadWindowS = ego["cadenceWindowSeconds"].double ?? 4
        let band = ego["cadenceBandHz"].doubles ?? [0.8, 3.5]
        cadBand = (band[0], band[1])
        cadMinPeakRatio = ego["cadenceMinPeakRatio"].double ?? 3
        cadMinStepHz = ego["minStepHz"].double ?? 1.4
        cadHarmonic = ego["harmonicMinRatio"].double ?? 0.25
        var stDefault = JSONObject()
        for (k, v) in Egosignals.imuStationaryDefault { stDefault[k] = .number(v) }
        let stCfg = JSONValue.object(stDefault).merged(icfg.section("stationary"))
        // the median length is `round(medianSeconds / dt)` with dt the 10 Hz grid's median step (0.1 to the last bits)
        let ratio = (stCfg["medianSeconds"].double ?? 1.0) / 0.1
        guard abs((ratio - ratio.rounded(.down)) - 0.5) > 1e-6 else { return nil }
        statN = max(3, pyRound(ratio))
        statEnterPx = stCfg["enterPx"].double ?? 0.8
        statLeavePx = stCfg["leavePx"].double ?? 1.0
        statEnterS = stCfg["enterSeconds"].double ?? 1.5
        statLeaveS = stCfg["leaveSeconds"].double ?? 1.0
        let foe = ego.section("foe")
        foeWin = foe["windowS"].double ?? 20.0
        foeMinObs = foe["minObs"].int ?? 30
        foeClamp = foe["clampDeg"].double ?? 25.0
        foeHold = foe["holdS"].double ?? 10.0
        foeStep = foe["stepS"].double ?? 0.2
        foeMaxRate = foe["maxYawRateDegS"].double ?? 6.0
        guard foeStep > 0, rateHz > 0 else { return nil }
    }

    // MARK: grid and interpolation helpers

    /// `np.arange(start, stop, step)`'s values (`DOUBLE_fill`): the i-th point is independent of `stop`.
    struct Grid {
        let start: Double, step: Double, delta: Double
        init(start: Double, step: Double) { self.start = start; self.step = step; delta = (start + step) - start }
        @inline(__always) func value(_ i: Int) -> Double {
            i == 0 ? start : (i == 1 ? start + step : start.addingProduct(Double(i), delta))
        }
        func count(stop: Double) -> Int { max(Int(((stop - start) / step).rounded(.up)), 0) }
    }

    /// Where `np.interp` reads: rows lo and hi (lo == hi: one row), `clamp` = x at or past the last row.
    struct Br { var lo: Int, hi: Int, clamp: Bool }

    @inline(__always)
    static func bracket(_ x: Double, _ a: Int, _ e: Int, _ xp: (Int) -> Double) -> Br {
        if x.isNaN || e <= a { return Br(lo: a, hi: a, clamp: false) }
        if x < xp(a) { return Br(lo: a, hi: a, clamp: false) }
        if x >= xp(e - 1) { return Br(lo: e - 1, hi: e - 1, clamp: true) }
        var lo = a, hi = e - 1
        while hi - lo > 1 {
            let mid = (lo + hi) >> 1
            if xp(mid) <= x { lo = mid } else { hi = mid }
        }
        if x == xp(lo) { return Br(lo: lo, hi: lo, clamp: false) }
        return Br(lo: lo, hi: hi, clamp: false)
    }

    /// `np.interp`'s value from the bracket (`npInterp`'s slope formula and NaN rescue).
    @inline(__always)
    static func eval(_ x: Double, _ b: Br, _ xp: (Int) -> Double, _ fp: (Int) -> Double) -> Double {
        if x.isNaN { return .nan }
        if b.lo == b.hi { return fp(b.lo) }
        let flo = fp(b.lo), fhi = fp(b.hi)
        let slope = (fhi - flo) / (xp(b.hi) - xp(b.lo))
        var r = slope * (x - xp(b.lo)) + flo
        if r.isNaN {
            r = slope * (x - xp(b.hi)) + fhi
            if r.isNaN, flo == fhi { r = flo }
        }
        return r
    }

    /// The largest row index the interpolation reads (the end when it clamps: more samples would change it).
    @inline(__always) static func maxRead(_ b: Br, end e: Int) -> Int { b.clamp ? e : b.hi }

    @inline(__always) private func imuBracket(_ x: Double) -> Br {
        Self.bracket(x, imu.base, imu.end) { self.imu[$0, ImuC.t] }
    }

    // MARK: ingest

    /// Pulls the new samples from `src` and appends them (motion first: the IMU / GPS crop follows its first and last time).
    public func ingest(_ src: EgoSource) {
        guard valid else { return }
        let m = src.drainMotion()
        if m.lost { valid = false; return }
        appendMotion(m)
        guard valid, mt.end > 0 else { return }
        let lo = mt0 - 6.0, hi = mtLast + 6.0
        let i = src.drainIMU(lo: lo, hi: hi)
        if i.lost { valid = false; return }
        appendIMU(i)
        if let x = i.t.last { lastIMUT = x }
        let g = src.drainGPS(lo: lo, hi: hi)
        if g.lost { valid = false; return }
        appendGPS(g)
        if let x = g.t.last { lastGPST = x }
    }

    private func appendMotion(_ b: EgoMotionBlock) {
        guard b.t.count == b.dx.count, b.t.count == b.foe.count else { valid = false; return }
        for i in 0..<b.t.count {
            let t = b.t[i]
            if mt.end > 0 && !(t > mtLast) { valid = false; return }
            let r = mt.appendRow()
            let dx = b.dx[i].isNaN ? 0 : b.dx[i]
            // `Egosignals.motionSeries`: the lens bearing of the image shift, or -dx * hfov
            let step: Double = flowPinhole ? -degrees(atan(dx * flowW / flowFx)) : -dx * hfovDeg
            let prev = r == 0 ? 0.0 : mt[r - 1, MtC.flow]
            mt[r, MtC.t] = t
            mt[r, MtC.flow] = prev + step
            let f = b.foe[i]
            mt[r, MtC.bear] = f.isFinite ? lens.bearingDeg(f) : .nan
            mt[r, MtC.cad] = .nan
            if r == 0 { mt0 = t }
            mtLast = t
        }
    }

    private func appendIMU(_ b: EgoIMUBlock) {
        let n = b.t.count
        guard b.accl.count == 3 * n, b.gyro.count == 3 * n, b.grav.count == 3 * n else { valid = false; return }
        for i in 0..<n {
            let t = b.t[i]
            if imu.end > 0 && !(t > imu[imu.end - 1, ImuC.t]) { valid = false; return }
            let r = imu.appendRow()
            if r == 0 { imuT0 = t }
            let ax = b.accl[3 * i], ay = b.accl[3 * i + 1], az = b.accl[3 * i + 2]
            let gx = b.gyro[3 * i], gy = b.gyro[3 * i + 1], gz = b.gyro[3 * i + 2]
            imu[r, ImuC.t] = t
            imu[r, ImuC.ax] = ax; imu[r, ImuC.ay] = ay; imu[r, ImuC.az] = az
            imu[r, ImuC.gx] = gx; imu[r, ImuC.gy] = gy; imu[r, ImuC.gz] = gz
            imu[r, ImuC.vx] = b.grav[3 * i]; imu[r, ImuC.vy] = b.grav[3 * i + 1]; imu[r, ImuC.vz] = b.grav[3 * i + 2]
            // the running sums `smooth` builds with `cs[i + 1] = cs[i] + x`, from the first sample of the run
            func prev(_ c: Int) -> Double { r == 0 ? 0.0 : imu[r - 1, c] }
            imu[r, ImuC.sax] = prev(ImuC.sax) + ax
            imu[r, ImuC.say] = prev(ImuC.say) + ay
            imu[r, ImuC.saz] = prev(ImuC.saz) + az
            // `Imu.norms`: sqrt of the sequential sum of squares
            var sa = 0.0; sa += ax * ax; sa += ay * ay; sa += az * az
            let an = sa.squareRoot()
            var sg = 0.0; sg += gx * gx; sg += gy * gy; sg += gz * gz
            let gn = sg.squareRoot()
            imu[r, ImuC.san] = prev(ImuC.san) + an
            imu[r, ImuC.san2] = prev(ImuC.san2) + an * an
            imu[r, ImuC.sgn] = prev(ImuC.sgn) + gn
            imu[r, ImuC.sgn2] = prev(ImuC.sgn2) + gn * gn
        }
    }

    private func appendGPS(_ b: EgoGPSBlock) {
        let n = b.t.count
        guard b.fix.count == n, b.dop.count == n, b.gps.count == 5 * n else { valid = false; return }
        for i in 0..<n {
            let r = gps.appendRow()
            gps[r, GpC.t] = b.t[i]
            gps[r, GpC.fix] = b.fix[i]
            gps[r, GpC.dop] = b.dop[i]
            gps[r, GpC.lat] = b.gps[5 * i]; gps[r, GpC.lon] = b.gps[5 * i + 1]; gps[r, GpC.alt] = b.gps[5 * i + 2]
            gps[r, GpC.sp] = b.gps[5 * i + 3]
        }
    }

    // MARK: update

    /// Brings every series up to the samples ingested so far.
    public func update() {
        guard valid, mt.end >= 2, imu.end >= 2 else { return }
        updateImu()
        updateVertical()
        updateCadence()
        guard valid else { return }
        updateStationary()
        updateMotion()
        trimRings()
        updated = true
    }

    // MARK: IMU rows: gravity unit, motion energy, yaw rate, heading sum

    private func updateImu() {
        let n = imu.end
        let tLast = imu[n - 1, ImuC.t]
        var fNew = fImu
        while fNew < n && imu[fNew, ImuC.t] + maxHalf + 1e-9 < tLast { fNew += 1 }
        var gLo = max(ptrG.lo, imu.base), gHi = max(ptrG.hi, imu.base)
        var eLo = max(ptrE.lo, imu.base), eHi = max(ptrE.hi, imu.base)
        var i = fImu
        while i < n {
            let ti = imu[i, ImuC.t]
            // `smooth`: lo = searchLeft(t, t_i - w / 2), hi = searchRight(t, t_i + w / 2); both monotone in i
            let lG = ti - halfG, hG = ti + halfG, lE = ti - halfE, hE = ti + halfE
            while gLo < n && imu[gLo, ImuC.t] < lG { gLo += 1 }
            while gHi < n && imu[gHi, ImuC.t] <= hG { gHi += 1 }
            while eLo < n && imu[eLo, ImuC.t] < lE { eLo += 1 }
            while eHi < n && imu[eHi, ImuC.t] <= hE { eHi += 1 }
            if i == fNew { ptrG = (gLo, gHi); ptrE = (eLo, eHi) }
            computeImuRow(i, gLo, gHi, eLo, eHi)
            i += 1
        }
        fImu = fNew
    }

    private func computeImuRow(_ i: Int, _ gl: Int, _ gh: Int, _ el: Int, _ eh: Int) {
        @inline(__always) func cs(_ k: Int, _ c: Int) -> Double { k == 0 ? 0.0 : imu[k - 1, c] }
        // gravity unit: smooth(accl, 1 s) normalised (`gravityUnit`)
        let dG = Double(max(gh - gl, 1))
        var g0 = (cs(gh, ImuC.sax) - cs(gl, ImuC.sax)) / dG
        var g1 = (cs(gh, ImuC.say) - cs(gl, ImuC.say)) / dG
        var g2 = (cs(gh, ImuC.saz) - cs(gl, ImuC.saz)) / dG
        var sq = 0.0; sq += g0 * g0; sq += g1 * g1; sq += g2 * g2
        let den = max(sq.squareRoot(), 1e-9)
        g0 /= den; g1 /= den; g2 /= den
        imu[i, ImuC.ux] = g0; imu[i, ImuC.uy] = g1; imu[i, ImuC.uz] = g2
        // `verticalSignals`
        let ax = imu[i, ImuC.ax], ay = imu[i, ImuC.ay], az = imu[i, ImuC.az]
        let vert = ax * g0 + ay * g1 + az * g2
        imu[i, ImuC.vert] = vert
        imu[i, ImuC.side] = ay - g1 * vert
        // `yawRate` and the running heading sum of `headingSeries` (bias 0: corrected gyro)
        let gx = imu[i, ImuC.gx], gy = imu[i, ImuC.gy], gz = imu[i, ImuC.gz]
        let rate = yawSign * (gx * g0 + gy * g1 + gz * g2)
        imu[i, ImuC.rate] = rate
        let dt = i == 0 ? 0.0 : imu[i, ImuC.t] - imu[i - 1, ImuC.t]
        let term = (rate - 0.0) * dt
        let cum = (i == 0 ? 0.0 : imu[i - 1, ImuC.cum]) + term
        imu[i, ImuC.cum] = cum
        imu[i, ImuC.cumDeg] = degrees(cum)
        // `motionEnergy`: accel std + 2 x gyro std over the activity window
        let dE = Double(max(eh - el, 1))
        let m1 = (cs(eh, ImuC.san) - cs(el, ImuC.san)) / dE
        let m2 = (cs(eh, ImuC.san2) - cs(el, ImuC.san2)) / dE
        let aStd = max(m2 - m1 * m1, 0.0).squareRoot()
        let q1 = (cs(eh, ImuC.sgn) - cs(el, ImuC.sgn)) / dE
        let q2 = (cs(eh, ImuC.sgn2) - cs(el, ImuC.sgn2)) / dE
        let gStd = max(q2 - q1 * q1, 0.0).squareRoot()
        imu[i, ImuC.energy] = aStd + 2.0 * gStd
    }

    // MARK: 60 Hz vertical grid

    private func updateVertical() {
        let n = imu.end
        guard let t0 = imuT0 else { return }
        let tLast = imu[n - 1, ImuC.t]
        let grid = Grid(start: t0, step: 1.0 / rateHz)
        let nV = grid.count(stop: tLast)
        while vt.end < nV {
            let r = vt.appendRow()
            vt[r, VtC.t] = grid.value(r)
            vt[r, VtC.held] = .nan
        }
        var j = vFinal
        var newFinal = vFinal, allFinal = true
        while j < vt.end {
            let x = vt[j, VtC.t]
            let br = imuBracket(x)
            vt[j, VtC.vert] = Self.eval(x, br, { self.imu[$0, ImuC.t] }, { self.imu[$0, ImuC.vert] })
            vt[j, VtC.side] = Self.eval(x, br, { self.imu[$0, ImuC.t] }, { self.imu[$0, ImuC.side] })
            if allFinal && Self.maxRead(br, end: imu.end) < fImu { newFinal = j + 1 } else { allFinal = false }
            j += 1
        }
        vFinal = newFinal
    }

    // MARK: cadence: windows on the fixed-step grid, held per vertical-grid sample

    private func updateCadence() {
        guard vt.end >= 8, let t0 = imuT0 else { return }
        if cadenceDt == nil {
            // `estimate_cadence`: dt = median of the diffs of its time axis (the vertical grid), once
            let dt = NP.median(NP.diff(vt.column(VtC.t, vt.base, vt.end)))
            guard dt > 0 else { valid = false; return }
            let winRatio = cadWindowS / dt, strideRatio = 0.1 / dt
            // the window length and stride are roundings of these: a tie would make them length dependent
            guard abs((winRatio - winRatio.rounded(.down)) - 0.5) > 1e-6,
                  abs((strideRatio - strideRatio.rounded(.down)) - 0.5) > 1e-6 else { valid = false; return }
            cadenceDt = dt
            cadGrid = Grid(start: t0, step: dt)
            cadWin = max(8, pyRound(winRatio))
            cadMinN = max(8, Int(0.6 * Double(cadWin)))
            cadStride = max(1, pyRound(strideRatio))
        }
        guard let dt = cadenceDt, let grid = cadGrid else { return }
        let vtLast = vt[vt.end - 1, VtC.t]
        let nC = grid.count(stop: vtLast + 1e-9)
        while tc.end < nC {
            let r = tc.appendRow()
            tc[r, TcC.t] = grid.value(r)
        }
        // resampled bob and sideways signals (`np.interp(tu, t, dy / dx)`)
        var j = cFinal
        var newFinal = cFinal, allFinal = true
        while j < tc.end {
            let x = tc[j, TcC.t]
            let br = Self.bracket(x, vt.base, vt.end) { self.vt[$0, VtC.t] }
            tc[j, TcC.yu] = Self.eval(x, br, { self.vt[$0, VtC.t] }, { self.vt[$0, VtC.vert] })
            tc[j, TcC.xu] = Self.eval(x, br, { self.vt[$0, VtC.t] }, { self.vt[$0, VtC.side] })
            if allFinal && Self.maxRead(br, end: vt.end) < vFinal { newFinal = j + 1 } else { allFinal = false }
            j += 1
        }
        cFinal = newFinal
        // windows: j_m = minN - 1 + m * stride, over yu[lo...j_m]
        var m = wFinal
        while true {
            let jm = cadMinN - 1 + m * cadStride
            if jm >= tc.end { break }
            let lo = max(0, jm - cadWin + 1)
            let n = jm - lo + 1
            let plan: Cadence.Plan
            if let p = plans[n] { plan = p } else { plan = Cadence.Plan(n: n, dt: dt); plans[n] = plan }
            let f = Cadence.windowCadence(tc.column(TcC.yu, lo, jm + 1), segDx: tc.column(TcC.xu, lo, jm + 1), plan: plan,
                                          band: cadBand, minPeakRatio: cadMinPeakRatio, minStepHz: cadMinStepHz,
                                          harmonicRatio: cadHarmonic)
            if m >= win.end { win.appendRow() }
            win[m, 0] = tc[jm, TcC.t]
            win[m, 1] = f
            m += 1
        }
        // a window is final once every sample it reads is
        let wEnd = win.end
        while wFinal < wEnd && cadMinN - 1 + wFinal * cadStride < cFinal { wFinal += 1 }
        // per vertical-grid sample: the last window at or before it, then `hold_last`
        var bNew = outFinal
        if wFinal < wEnd {
            let tw = win[wFinal, 0]
            while bNew < vt.end && vt[bNew, VtC.t] + 1e-9 < tw { bNew += 1 }
        } else {
            bNew = vt.end
        }
        var last = holdLast, lastT = holdLastT
        var saved = (last, lastT)
        var i = outFinal
        while i < vt.end {
            if i == bNew { saved = (last, lastT) }
            let ti = vt[i, VtC.t]
            let k = win.upperBound(col: 0, ti + 1e-9) - 1
            var v = k >= win.base ? win[k, 1] : Double.nan
            if !v.isNaN {
                last = v
                lastT = ti
            } else if ti - lastT <= cadWindowS {
                v = last
            }
            vt[i, VtC.held] = v
            i += 1
        }
        if bNew == vt.end { saved = (last, lastT) }
        (holdLast, holdLastT) = saved
        outFinal = bNew
    }

    // MARK: 10 Hz stationary grid

    private func updateStationary() {
        let grid = Grid(start: mt0, step: 0.1)
        let nS = grid.count(stop: mtLast + 0.05)
        while ts.end < nS {
            let r = ts.appendRow()
            ts[r, StC.t] = grid.value(r)
        }
        var allFinal = true
        var newFinal = sFinal
        var ckpt = (stState, stSinceSet, stSince)
        var j = sFinal
        while j < ts.end {
            let x = ts[j, StC.t]
            let br = imuBracket(x)
            ts[j, StC.eu] = Self.eval(x, br, { self.imu[$0, ImuC.t] }, { self.imu[$0, ImuC.energy] })
            let fin = allFinal && Self.maxRead(br, end: imu.end) < fImu
            // `estimate_stationary`: the causal median of the last n values, enter / leave hysteresis
            let lo = max(0, j - statN + 1)
            var w = [Double]()
            w.reserveCapacity(statN)
            var q = lo
            while q <= j { let v = ts[q, StC.eu]; if !v.isNaN { w.append(v) }; q += 1 }
            let med = Double(w.count) >= 0.5 * Double(statN) ? NP.median(w) : Double.nan
            if !stState {
                if med < statEnterPx {
                    stSince = stSinceSet ? stSince : x
                    stSinceSet = true
                    if x - stSince >= statEnterS - 1e-9 { stState = true; stSinceSet = false }
                } else {
                    stSinceSet = false
                }
            } else {
                if med.isNaN || med >= statLeavePx {
                    stSince = stSinceSet ? stSince : x
                    stSinceSet = true
                    if x - stSince >= statLeaveS - 1e-9 { stState = false; stSinceSet = false }
                } else {
                    stSinceSet = false
                }
            }
            ts[j, StC.st] = stState ? 1 : 0
            if fin {
                newFinal = j + 1
                ckpt = (stState, stSinceSet, stSince)
            } else {
                allFinal = false
            }
            j += 1
        }
        // the machine resumes from the state after the last final row
        (stState, stSinceSet, stSince) = ckpt
        sFinal = newFinal
    }

    // MARK: motion-time series, FOE walking yaw

    private func updateMotion() {
        let m = mt.end
        let nImu = imu.end
        // heading at the first motion sample (`h0`), until its two bracketing samples are final
        if !h0Final {
            let x = mt0 + headingOff
            let br = imuBracket(x)
            h0 = Self.eval(x, br, { self.imu[$0, ImuC.t] }, { self.imu[$0, ImuC.cumDeg] })
            h0Final = Self.maxRead(br, end: nImu) < fImu
        }
        // heading: interp(mt + off, gyro t, cumulative heading) - h0
        var allFinal = h0Final
        var newH = hFinalK
        var k = hFinalK
        while k < m {
            let x = mt[k, MtC.t] + headingOff
            let br = imuBracket(x)
            let h = Self.eval(x, br, { self.imu[$0, ImuC.t] }, { self.imu[$0, ImuC.cumDeg] })
            mt[k, MtC.hcum] = h - h0
            if allFinal && Self.maxRead(br, end: nImu) < fImu { newH = k + 1 } else { allFinal = false }
            k += 1
        }
        hFinalK = newH
        // cadence: the held value at the vertical-grid sample at or just before the motion time
        allFinal = true
        var newC = cadFinalK
        k = cadFinalK
        while k < m {
            let tk = mt[k, MtC.t] + 1e-9
            let idx = min(max(vt.upperBound(col: VtC.t, tk) - 1, 0), vt.end - 1)
            mt[k, MtC.cad] = vt[idx, VtC.held]
            if allFinal && idx < vt.end - 1 && idx < outFinal { newC = k + 1 } else { allFinal = false }
            k += 1
        }
        cadFinalK = newC
        // stationary: the same lookup on the 10 Hz grid
        allFinal = true
        var newS = statFinalK
        k = statFinalK
        while k < m {
            let tk = mt[k, MtC.t] + 1e-9
            let idx = min(max(ts.upperBound(col: StC.t, tk) - 1, 0), ts.end - 1)
            mt[k, MtC.stat] = ts[idx, StC.st]
            if allFinal && idx < ts.end - 1 && idx < sFinal { newS = k + 1 } else { allFinal = false }
            k += 1
        }
        statFinalK = newS
        guard foeOn else { return }
        // FOE gate: finite bearing, |heading(t + 0.5) - heading(t - 0.5)| < max rate, not stationary
        allFinal = true
        var newOk = okFinal
        var obs = 0
        k = okFinal
        while k < m {
            let tk = mt[k, MtC.t]
            let xa = tk + 0.5, xb = tk - 0.5
            let ba = Self.bracket(xa, mt.base, mt.end) { self.mt[$0, MtC.t] }
            let bb = Self.bracket(xb, mt.base, mt.end) { self.mt[$0, MtC.t] }
            let ahead = Self.eval(xa, ba, { self.mt[$0, MtC.t] }, { self.mt[$0, MtC.hcum] })
            let behind = Self.eval(xb, bb, { self.mt[$0, MtC.t] }, { self.mt[$0, MtC.hcum] })
            var ok = mt[k, MtC.bear].isFinite
            ok = ok && abs(ahead - behind) < foeMaxRate
            ok = ok && mt[k, MtC.stat] == 0
            mt[k, MtC.ok] = ok ? 1 : 0
            if allFinal && Self.maxRead(ba, end: m) < hFinalK && Self.maxRead(bb, end: m) < hFinalK && k < statFinalK {
                newOk = k + 1
                if ok { obs += 1 }
            } else {
                allFinal = false
            }
            k += 1
        }
        okFinal = newOk
        obsCommitted += obs
        updateEstimates()
        // psi_w at each motion time: the last estimate at or before it, held `holdS`
        let nTe = Grid(start: mt0, step: foeStep).count(stop: mtLast + 1e-9)
        let teGrid = Grid(start: mt0, step: foeStep)
        var newP = psiFinalK
        var pAll = true
        k = psiFinalK
        while k < m {
            let tk = mt[k, MtC.t]
            let ke = estT.isEmpty ? -1 : Self.upperBound(estT, tk) - 1
            let held = ke >= 0 && tk - estT[max(ke, 0)] <= foeHold
            mt[k, MtC.valid] = held ? 1 : 0
            mt[k, MtC.psi] = held ? estV[ke] : 0.0
            if pAll && (teFinal >= nTe || tk < teGrid.value(teFinal)) { newP = k + 1 } else { pAll = false }
            k += 1
        }
        psiFinalK = newP
    }

    /// The FOE estimates (`walking_yaw_foe`): at each 0.2 s step from the first motion time, the median bearing of the
    /// gated samples of the last `windowS`, clamped; points whose samples are all final are kept, the others recomputed.
    private func updateEstimates() {
        let grid = Grid(start: mt0, step: foeStep)
        let nTe = grid.count(stop: mtLast + 1e-9)
        if estT.count > estCommit { estT.removeSubrange(estCommit...); estV.removeSubrange(estCommit...) }
        var e = teFinal
        var allFinal = true
        var newFinal = teFinal, newCommit = estCommit
        var vals = [Double]()
        while e < nTe {
            let te = grid.value(e)
            let hi = mt.upperBound(col: MtC.t, te), lo = mt.upperBound(col: MtC.t, te - foeWin)
            if lo < hi {
                vals.removeAll(keepingCapacity: true)
                var r = lo
                while r < hi { if mt[r, MtC.ok] != 0 { vals.append(mt[r, MtC.bear]) }; r += 1 }
                if vals.count >= foeMinObs {
                    estT.append(te)
                    estV.append(max(-foeClamp, min(foeClamp, NP.median(vals))))
                }
            }
            if allFinal && te <= mtLast && hi <= okFinal {
                newFinal = e + 1
                newCommit = estT.count
            } else {
                allFinal = false
            }
            e += 1
        }
        teFinal = newFinal
        estCommit = newCommit
    }

    /// `np.searchsorted(a, v, side="right")`.
    private static func upperBound(_ a: [Double], _ v: Double) -> Int {
        var lo = 0, hi = a.count
        while lo < hi {
            let mid = (lo + hi) >> 1
            if a[mid] <= v { lo = mid + 1 } else { hi = mid }
        }
        return lo
    }

    // MARK: rings

    private func trimRings() {
        guard imu.end > 0 else { return }
        let tLast = imu[imu.end - 1, ImuC.t]
        let cut = tLast - Self.keepS
        let imuCut = min(imu.lowerBound(col: ImuC.t, cut), min(ptrG.lo, ptrE.lo) - 2, fImu - 2)
        imu.trim(before: imuCut)
        // the grids: keep what the provisional tails and the windows read (a window is 4 s)
        vt.trim(before: min(vt.lowerBound(col: VtC.t, cut), vFinal - 2, outFinal - 2))
        tc.trim(before: min(tc.lowerBound(col: TcC.t, cut), cFinal - 2 * cadWin))
        win.trim(before: min(win.lowerBound(col: 0, cut), wFinal - 2))
        ts.trim(before: min(ts.lowerBound(col: StC.t, cut), sFinal - statN - 2))
        let mCut = mt.lowerBound(col: MtC.t, mtLast - Self.keepS)
        mt.trim(before: min(mCut, min(hFinalK, cadFinalK, statFinalK, foeOn ? okFinal : .max, foeOn ? psiFinalK : .max) - 2))
        if gps.end > 0 { gps.trim(before: gps.lowerBound(col: GpC.t, mtLast - Self.keepS), chunk: 16) }
    }

    // MARK: what the stages read

    /// Sets the run state's series to the last `seriesWindowS` seconds of motion rows (the shape the stage record
    /// serialises) and hands the stage lookup this engine for the interpolations at the frame.
    public func apply(to s: RunState, frameT: Double) {
        let m1 = mt.end
        let m0 = max(mt.base, mt.lowerBound(col: MtC.t, frameT - LiveRunner.seriesWindowS))
        let t = mt.column(MtC.t, m0, m1)
        var stat = [Bool](), valid = [Bool]()
        stat.reserveCapacity(m1 - m0); valid.reserveCapacity(m1 - m0)
        for k in m0..<m1 { stat.append(mt[k, MtC.stat] != 0); valid.append(mt[k, MtC.valid] != 0) }
        s.mser = MotionSeries(mt: t, cad: mt.column(MtC.cad, m0, m1), hcum: mt.column(MtC.hcum, m0, m1), stat: stat)
        s.flowHcum = mt.column(MtC.flow, m0, m1)
        if foeOn {
            s.walkOn = true
            s.walkLabel = "foe"
            s.walkBase = "foe"
            s.walkPsi = mt.column(MtC.psi, m0, m1)
            s.walkValid = valid
        } else {  // v26.4.10 "arkit": no series, the estimator answers per frame (`walkingFrame`'s zeros)
            s.walkOn = true
            s.walkPsi = [Double](repeating: 0, count: m1 - m0)
            s.walkValid = [Bool](repeating: false, count: m1 - m0)
        }
        if var ss = s.sser {
            ss.s = gpsSensors()
            s.sser = ss
        }
        s.incr = self
    }

    /// The GPS fixes in the shape `Egosignals.gpsAt` reads.
    private func gpsSensors() -> Sensors {
        if let c = gpsSensorsCache, c.end == gps.end { return c.sensors }
        var out = Sensors()
        let n = gps.count
        if n > 0 {
            var g = [Double]()
            g.reserveCapacity(5 * n)
            for r in gps.base..<gps.end {
                g += [gps[r, GpC.lat], gps[r, GpC.lon], gps[r, GpC.alt], gps[r, GpC.sp], gps[r, GpC.sp]]
            }
            out.arrays["gps"] = NDArray(shape: [n, 5], data: g)
            out.arrays["gps_t"] = NDArray(gps.column(GpC.t, gps.base, gps.end))
            out.arrays["gps_fix"] = NDArray(gps.column(GpC.fix, gps.base, gps.end))
            out.arrays["gps_dop"] = NDArray(gps.column(GpC.dop, gps.base, gps.end))
        }
        gpsSensorsCache = (gps.end, out)
        return out
    }

    /// (pitch, roll) deg at video time `x`: `np.interp(x, mt, pitch)` where the series is the device gravity's angles
    /// interpolated at `mt + mobileTimeOffsetS`, evaluated only at the (at most two) motion rows numpy reads.
    public func pitchRoll(at x: Double) -> (pitch: Double, roll: Double) {
        let br = Self.bracket(x, mt.base, mt.end) { self.mt[$0, MtC.t] }
        let xp: (Int) -> Double = { self.mt[$0, MtC.t] }
        let p = Self.eval(x, br, xp, { self.angles(atMotionRow: $0).pitch })
        let r = Self.eval(x, br, xp, { self.angles(atMotionRow: $0).roll })
        return (p, r)
    }

    /// Pitch deg at `x` (the phone's wobble reads this at t +- 0.05 s).
    public func pitch(at x: Double) -> Double {
        let br = Self.bracket(x, mt.base, mt.end) { self.mt[$0, MtC.t] }
        return Self.eval(x, br, { self.mt[$0, MtC.t] }, { self.angles(atMotionRow: $0).pitch })
    }

    /// The series value of the batch at motion row `k`: `np.interp(mt[k] + off, grav t, angle)`.
    private func angles(atMotionRow k: Int) -> (pitch: Double, roll: Double) {
        let x = mt[k, MtC.t] + pitchOff
        let br = imuBracket(x)
        let xp: (Int) -> Double = { self.imu[$0, ImuC.t] }
        let p = Self.eval(x, br, xp, { self.gravityAngles($0).pitch })
        let r = Self.eval(x, br, xp, { self.gravityAngles($0).roll })
        return (p, r)
    }

    /// `Imu.gravityAnglesDevice` at one gravity sample.
    private func gravityAngles(_ i: Int) -> (pitch: Double, roll: Double) {
        let a = imu[i, ImuC.vx], b = imu[i, ImuC.vy], c = imu[i, ImuC.vz]
        let n = max((a * a + b * b + c * c).squareRoot(), 1e-9)
        @inline(__always) func comp(_ ax: Int) -> Double { ax == 0 ? a : (ax == 1 ? b : c) }
        let up = comp(axes.up) / n, right = comp(axes.right) / n, fwd = comp(axes.forward) / n
        return (degrees(atan2(fwd, hypot(up, right))) * axes.pitchSign, degrees(atan2(right, up)) * axes.rollSign)
    }

    /// The gravity samples `HkmCamera` interpolates at video time `x` (`np.interp(x, grav_t - offset, pitch)`): the two
    /// bracketing rows, or the first / last two when x is outside, so the interpolation reads the same samples as over
    /// the whole series. Nil with fewer than two samples.
    public func gravityRows(around x: Double, offset: Double) -> (t: [Double], flat: [Double])? {
        let a = imu.base, e = imu.end
        guard e - a >= 2 else { return nil }
        let br = Self.bracket(x, a, e) { self.imu[$0, ImuC.t] - offset }
        var lo = br.lo, hi = br.hi
        if lo == hi { if hi + 1 < e { hi = lo + 1 } else { lo = hi - 1 } }
        var t = [Double](), flat = [Double]()
        for r in lo...hi {
            t.append(imu[r, ImuC.t])
            flat += [imu[r, ImuC.vx], imu[r, ImuC.vy], imu[r, ImuC.vz]]
        }
        return (t, flat)
    }

    /// `walking_yaw_foe`'s run totals: (observations, estimates, median, iqr of the estimates).
    public func walkInfo() -> (observations: Int, estimates: Int, medianDeg: Double, iqrDeg: Double) {
        var obs = obsCommitted
        var k = okFinal
        while k < mt.end { if mt[k, MtC.ok] != 0 { obs += 1 }; k += 1 }
        if estT.isEmpty { return (obs, 0, 0, 0) }
        let q25 = NP.percentile(estV, 25), q50 = NP.percentile(estV, 50), q75 = NP.percentile(estV, 75)
        return (obs, estT.count, pyRound(q50, 2), pyRound(q75 - q25, 2))
    }

    // MARK: inspection (tests)

    /// Motion rows of the series: (t, cad, hcum, stat, flow, psi, valid) per row in [from, to).
    public var motionRowRange: Range<Int> { mt.base..<mt.end }
    public func motionRow(_ k: Int) -> (t: Double, cad: Double, hcum: Double, stat: Bool, flow: Double, psi: Double, valid: Bool) {
        (mt[k, MtC.t], mt[k, MtC.cad], mt[k, MtC.hcum], mt[k, MtC.stat] != 0, mt[k, MtC.flow], mt[k, MtC.psi],
         mt[k, MtC.valid] != 0)
    }
    /// The batch's series value at motion row `k` (pitch, roll).
    public func pitchRollAtMotionRow(_ k: Int) -> (pitch: Double, roll: Double) { angles(atMotionRow: k) }
    public var estimateCount: Int { estT.count }
}
