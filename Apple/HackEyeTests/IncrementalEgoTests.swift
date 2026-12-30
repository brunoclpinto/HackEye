//
//  IncrementalEgoTests.swift
//  HackEyeTests
//
//  HKA26.4 26.4.4: the run-anchored incremental ego series against the Lab's whole-run batch.
//  * Equivalence: for each frame of a causal replay (the bundled golden clips, and a 10 minute run tiled from a clip) every
//    series row the incremental engine holds (cadence, stationary, IMU heading, flow heading, walking yaw and its validity,
//    pitch, roll) and every value `egosignals_lookup` reads at the frame equal `Stages.egoSeries` + `walkingFrame` over all
//    the samples up to that frame, bit for bit. The batch takes the cadence grid step the engine fixed at setup
//    (`RunState.cadenceDtOverride`; the median of the grid's diffs moves in the last bits as a run grows), and a
//    separate report counts how often the natural step would have differed.
//  * The pieces: grids, the cached cadence window, the columnar sensor buffers, the gravity rows of `HkmCamera`.
//  * Old vs new report (printed, not asserted): the 30 s causal runner against the incremental one on the clips.
//

import Foundation
import Testing
@testable import HackEye

// MARK: - Replay source

/// The causal feed of a recorded run: the samples up to `limit` (the frame time), each handed over once. HKA26.5: the
/// IMU / GPS samples up to `sensorLimit` when set (the Lab's sensor cutoff, frame time + `ego.setupSensorLeadS`).
final class ReplayEgoSource: EgoSource {
    let motion: MotionInput
    let t: [Double], accl: NDArray, gyro: NDArray, grav: NDArray
    let gt: [Double], gfix: [Double], gdop: [Double], gps: NDArray?
    var limit = -Double.infinity
    var sensorLimit: Double?
    private var sensorCut: Double { sensorLimit ?? limit }
    private var m = 0, i = 0, g = 0

    init(motion: MotionInput, sensors s: Sensors) {
        self.motion = motion
        t = s.vector("accl_t"); accl = s["accl"]!; gyro = s["gyro"]!; grav = s["grav"]!
        gt = s.vector("gps_t"); gfix = s.vector("gps_fix"); gdop = s.vector("gps_dop"); gps = s["gps"]
    }

    func drainMotion() -> EgoMotionBlock {
        var b = EgoMotionBlock()
        while m < motion.t.count, motion.t[m] <= limit {
            b.t.append(motion.t[m]); b.dx.append(motion.dx[m]); b.foe.append(motion.foe[m])
            m += 1
        }
        return b
    }

    func drainIMU(lo: Double, hi: Double) -> EgoIMUBlock {
        var b = EgoIMUBlock()
        while i < t.count {
            let ti = t[i]
            if ti > min(hi, sensorCut) { break }
            let r = i
            i += 1
            if ti < lo { continue }
            b.t.append(ti)
            b.accl += accl.row(r); b.gyro += gyro.row(r); b.grav += grav.row(r)
        }
        return b
    }

    func drainGPS(lo: Double, hi: Double) -> EgoGPSBlock {
        var b = EgoGPSBlock()
        while g < gt.count {
            let ti = gt[g]
            if ti > min(hi, sensorCut) { break }
            let r = g
            g += 1
            if ti < lo { continue }
            b.t.append(ti); b.fix.append(gfix[r]); b.dop.append(gdop[r])
            if let gps { b.gps += gps.row(r) }
        }
        return b
    }
}

private func bits(_ a: Double, _ b: Double) -> Bool { a.bitPattern == b.bitPattern || (a.isNaN && b.isNaN) }
private func bits(_ a: Double?, _ b: Double?) -> Bool {
    switch (a, b) {
        case (nil, nil): return true
        case let (x?, y?): return bits(x, y)
        default: return false
    }
}

@Suite("26.4.4 incremental ego series", .enabled(if: DeepTests.on))
struct IncrementalEgoTests {

    static let lookupStage = Stages.all.first { $0.name == "egosignals_lookup" }!
    static let clips = ["t0003-0015__nolidar", "t0068-0080__nolidar", "t0269-0281__nolidar"]

    // MARK: - Equivalence against the batch

    /// Compares the engine's rows and the lookup at the frame with the batch over `motion` / `sensors` up to the frame.
    /// Returns the number of values compared; mismatches are appended to `out`.
    private static func compare(_ r: LiveRunner, _ s: RunState, _ f: FrameState, ref: RunState, motion: MotionInput,
                                sensors: Sensors, tag: String, out: inout [String], naturalDtDiffers: inout Int) -> Int {
        guard let eng = r.engine else { out.append("\(tag): no engine"); return 0 }
        var n = 0
        func chk(_ name: String, _ a: Double, _ b: Double) {
            n += 1
            if !bits(a, b) && out.count < 40 { out.append("\(tag): \(name) \(a) vs \(b)") }
        }
        func chkB(_ name: String, _ a: Bool, _ b: Bool) {
            n += 1
            if a != b && out.count < 40 { out.append("\(tag): \(name) \(a) vs \(b)") }
        }
        // the batch over everything up to now
        ref.motion = motion
        ref.sensors = sensors
        ref.cadenceDtOverride = eng.cadenceDt
        Stages.egoSeries(ref, gpsStep: false, lean: true)
        Stages.walkingFrame(ref)
        guard let m = ref.mser, let ss = ref.sser, let flow = ref.flowHcum, let psi = ref.walkPsi, let valid = ref.walkValid else {
            out.append("\(tag): batch has no series"); return n
        }
        // the engine's whole ring: row index = the batch's array index
        let range = eng.motionRowRange
        if range.upperBound != m.mt.count { out.append("\(tag): \(range.upperBound) rows vs batch \(m.mt.count)") }
        for k in range where k < m.mt.count {
            let row = eng.motionRow(k)
            chk("mt[\(k)]", row.t, m.mt[k])
            chk("cad[\(k)]", row.cad, m.cad[k])
            chk("hcum[\(k)]", row.hcum, m.hcum[k])
            chkB("stat[\(k)]", row.stat, m.stat![k])
            chk("flow[\(k)]", row.flow, flow[k])
            chk("psi[\(k)]", row.psi, psi[k])
            chkB("walkValid[\(k)]", row.valid, valid[k])
        }
        // pitch / roll are evaluated lazily at the rows numpy reads: check the last 40 rows
        for k in range.suffix(40) where k < ss.pitch.count {
            let pr = eng.pitchRollAtMotionRow(k)
            chk("pitch[\(k)]", pr.pitch, ss.pitch[k])
            chk("roll[\(k)]", pr.roll, ss.roll[k])
        }
        // the window arrays the stages (and the stage record) see
        if let w = s.mser, !w.mt.isEmpty, let k0 = m.mt.firstIndex(where: { bits($0, w.mt[0]) }) {
            if k0 + w.mt.count != m.mt.count { out.append("\(tag): window of \(w.mt.count) rows ends at \(k0 + w.mt.count) of \(m.mt.count)") }
            for q in 0..<w.mt.count where k0 + q < m.mt.count {
                chk("win.cad[\(q)]", w.cad[q], m.cad[k0 + q])
                chk("win.hcum[\(q)]", w.hcum[q], m.hcum[k0 + q])
                chkB("win.stat[\(q)]", w.stat![q], m.stat![k0 + q])
                chk("win.flow[\(q)]", s.flowHcum![q], flow[k0 + q])
                chk("win.psi[\(q)]", s.walkPsi![q], psi[k0 + q])
            }
        } else {
            out.append("\(tag): no window")
        }
        // what the lookup reads at this frame
        let g = FrameState()
        g.t = f.t
        Stages.egosignalsLookup(ref, g)
        chk("f.cadence", f.cadence ?? .nan, g.cadence ?? .nan)
        chkB("f.cadence nil", f.cadence == nil, g.cadence == nil)
        chk("f.heading", f.heading ?? .nan, g.heading ?? .nan)
        chk("f.flowHeading", f.flowHeading ?? .nan, g.flowHeading ?? .nan)
        chkB("f.stationary", f.stationary, g.stationary)
        chk("f.pitchNow", f.pitchNow ?? .nan, g.pitchNow ?? .nan)
        chk("f.rollNow", f.rollNow ?? .nan, g.rollNow ?? .nan)
        chk("f.pitchDeg", f.egoSens.pitchDeg ?? .nan, g.egoSens.pitchDeg ?? .nan)
        chk("f.rollDeg", f.egoSens.rollDeg ?? .nan, g.egoSens.rollDeg ?? .nan)
        chk("f.pitchRate", f.egoSens.pitchRateDegS ?? .nan, g.egoSens.pitchRateDegS ?? .nan)
        n += 1
        if f.egoSens.gps != g.egoSens.gps && out.count < 40 { out.append("\(tag): f.gps \(String(describing: f.egoSens.gps)) vs \(String(describing: g.egoSens.gps))") }
        chk("f.walkYaw", f.walkYaw, g.walkYaw)
        n += 1
        if f.walkSrc != g.walkSrc && out.count < 40 { out.append("\(tag): f.walkSrc \(String(describing: f.walkSrc)) vs \(String(describing: g.walkSrc))") }
        chk("f.groundVisible", f.groundVisible ?? .nan, g.groundVisible ?? .nan)
        chk("f.walkCadence", f.walkCadence ?? .nan, g.walkCadence ?? .nan)
        if let a = f.mt, let b = g.mt, let ja = f.j, let jb = g.j { chk("f.mt[j]", a[ja], b[jb]) }
        // the natural step of the batch (the median of its vertical grid's diffs) vs the one the engine fixed (information)
        if let t0 = motion.t.first, let t1 = motion.t.last, let fixed = eng.cadenceDt {
            let vt = Imu.verticalSignals(Imu.crop(sensors, t0 - 6.0, t1 + 6.0), rateHz: 60.0).t
            if NP.median(NP.diff(vt)).bitPattern != fixed.bitPattern { naturalDtDiffers += 1 }
        }
        return n
    }

    /// One causal replay through the incremental runner, compared with the batch every `every` frames.
    static func replay(_ g: GoldenCase, motion m: MotionInput, sensors sens: Sensors, frames: [Double], grids: (Int) -> ClassGrid,
                               depth: (Int) -> [Float]?, every: Int, tag: String) throws
        -> (checked: Int, compared: Int, mismatches: [String], frames: Int, ms: Double, dtDiffers: Int) {
        let base = LiveRunnerTests.base(g)
        var inp = g.inputs
        let r = LiveRunner(base: base, stages: [lookupStage], incremental: true, lidarProvider: inp.lidar)
        let src = ReplayEgoSource(motion: m, sensors: sens)
        var ref: RunState?
        var out: [String] = []
        var checked = 0, compared = 0, ran = 0
        var dtDiffers = 0
        var frame = 0
        var ms = 0.0
        for (i, t) in frames.enumerated() {
            let first = r.state == nil
            let doCompare = first || i % every == 0 || i == frames.count - 1
            // the dicts of the samples so far: the first frame's setup and the batch reference need them, no other frame
            let mi = (first || doCompare) ? LiveRunnerTests.motion(m, upTo: t) : nil
            let si = (first || doCompare) ? LiveRunnerTests.sensors(sens, upTo: t) : nil
            if first, !LiveRunner.ready(motion: mi, sensors: si) { continue }
            if ref == nil, let mi, let si {
                inp.motion = mi
                inp.sensors = si
                ref = Stages.setup(inp)
            }
            src.limit = t
            let fr = LiveRunner.Frame(t: t, grid: grids(i), depth: depth(i), lidar: nil)
            let c0 = Date()
            _ = r.step(fr, motion: first ? mi : nil, sensors: first ? si : nil, source: src) { st, s, f in
                guard st.name == "egosignals_lookup", doCompare, let ref, let mi, let si else { return }
                checked += Self.compare(r, s, f, ref: ref, motion: mi, sensors: si, tag: "\(tag) frame \(frame) t \(t)",
                                        out: &out, naturalDtDiffers: &dtDiffers)
                compared += 1
            }
            ms += Date().timeIntervalSince(c0) * 1000
            if !r.egoActive && out.count < 40 { out.append("\(tag) frame \(frame): the incremental series stopped") }
            frame += 1
            ran += 1
        }
        return (checked, compared, out, ran, ms, dtDiffers)
    }

    @Test("Golden clips, every frame: the incremental series equal the batch over the samples so far", arguments: clips)
    func clipEquivalence(_ name: String) throws {
        let g = try GoldenCase(name)
        let inp = g.inputs
        let m = try #require(inp.motion), sens = try #require(inp.sensors)
        let res = try Self.replay(g, motion: m, sensors: sens, frames: inp.times,
                                  grids: { inp.grids[$0] }, depth: { i in inp.depth.map { d in d.maps[i] } }, every: 1, tag: name)
        print("INCR|\(name)|equivalence: \(res.frames) frames, \(res.compared) compared against the batch, \(res.checked) values, \(res.mismatches.count) mismatches; the batch's natural cadence step differed from the fixed one at \(res.dtDiffers) of those frames")
        #expect(res.compared > 50)
        #expect(res.mismatches.isEmpty, "\(name): \(res.mismatches.joined(separator: "\n"))")
    }

    /// A clip tiled `n` times end to end: the IMU / GPS rows of [lo - 1, hi + 1] around the motion range, shifted one
    /// period each, so the times stay strictly increasing and the run is `n` clips long.
    static func tiled(_ m: MotionInput, _ s: Sensors, n: Int) -> (MotionInput, Sensors) {
        let lo = m.t.first! , hi = m.t.last!
        let tLo = lo - 1, tHi = hi + 1
        let period = tHi - tLo + 0.01
        let c = Imu.crop(s, tLo, tHi)
        var mo = MotionInput(t: [], dx: [], dy: [], resid: [], foe: [])
        for k in 0..<n {
            let off = Double(k) * period
            mo.t += m.t.map { $0 + off }; mo.dx += m.dx; mo.dy += m.dy; mo.resid += m.resid; mo.foe += m.foe
        }
        var out = Sensors()
        out.values = s.values
        for (key, a) in c.arrays {
            var data: [Double] = []
            data.reserveCapacity(a.data.count * n)
            for k in 0..<n {
                let off = Double(k) * period
                data += (key.hasSuffix("_t") || key == "gps_utc") ? a.data.map { $0 + off } : a.data
            }
            var shape = a.shape
            shape[0] *= n
            out.arrays[key] = NDArray(shape: shape, data: data)
        }
        return (mo, out)
    }

    @Test("A 10 minute run tiled from a clip: the incremental series equal the batch, bit for bit")
    func longRunEquivalence() throws {
        let g = try GoldenCase("t0068-0080__nolidar")
        let inp = g.inputs
        let m = try #require(inp.motion), sens = try #require(inp.sensors)
        let (mAll, sAll) = Self.tiled(m, sens, n: 52)
        #expect((mAll.t.last ?? 0) - (mAll.t.first ?? 0) > 600)
        // a frame every 10th motion sample (3 fps), from 2 s in
        var frames: [Double] = []
        var k = 60
        while k < mAll.t.count { frames.append(mAll.t[k]); k += 10 }
        let n = inp.grids.count
        let res = try Self.replay(g, motion: mAll, sensors: sAll, frames: frames,
                                  grids: { inp.grids[$0 % n] }, depth: { i in inp.depth.map { d in d.maps[i % n] } },
                                  every: 120, tag: "long")
        print("INCR|long|equivalence: \(res.frames) frames over \(Int((mAll.t.last ?? 0) - (mAll.t.first ?? 0))) s, \(res.compared) compared against the batch, \(res.checked) values, \(res.mismatches.count) mismatches; natural cadence step differed at \(res.dtDiffers) compares; incremental step avg \(String(format: "%.2f", res.ms / Double(max(res.frames, 1)))) ms (with the batch compares)")
        #expect(res.compared >= 10)
        #expect(res.mismatches.isEmpty, "long: \(res.mismatches.joined(separator: "\n"))")
    }

    @Test("The incremental step costs the same late in a long run as early (no batch compare)")
    func stepCostIsBounded() throws {
        let g = try GoldenCase("t0068-0080__nolidar")
        let inp = g.inputs
        let m = try #require(inp.motion), sens = try #require(inp.sensors)
        let (mAll, sAll) = Self.tiled(m, sens, n: 52)
        let src = ReplayEgoSource(motion: mAll, sensors: sAll)
        let r = LiveRunner(base: LiveRunnerTests.base(g), stages: [Self.lookupStage], incremental: true, lidarProvider: inp.lidar)
        var times: [(Double, Double)] = []
        var k = 60
        let n = inp.grids.count
        while k < mAll.t.count {
            let t = mAll.t[k]
            let first = r.state == nil
            src.limit = t
            let fr = LiveRunner.Frame(t: t, grid: inp.grids[(k / 10) % n], depth: inp.depth.map { $0.maps[(k / 10) % n] })
            let c0 = Date()
            _ = r.step(fr, motion: first ? LiveRunnerTests.motion(mAll, upTo: t) : nil,
                       sensors: first ? LiveRunnerTests.sensors(sAll, upTo: t) : nil, source: src)
            times.append((t, Date().timeIntervalSince(c0) * 1000))
            k += 10
        }
        #expect(r.egoActive)
        func p50(_ a: [Double]) -> Double { a.sorted()[a.count / 2] }
        let t0 = mAll.t[0]
        let early = p50(times.filter { $0.0 > t0 + 40 && $0.0 < t0 + 80 }.map(\.1))
        let late = p50(times.filter { $0.0 > (mAll.t.last ?? 0) - 40 }.map(\.1))
        let line = "INCR|cost|\(times.count) frames over \(Int((mAll.t.last ?? 0) - t0)) s: step (series + lookup) p50 \(String(format: "%.2f", early)) ms at 40-80 s, \(String(format: "%.2f", late)) ms in the last 40 s"
        print(line)
        #expect(late < early * 1.5 + 1)
    }

    // MARK: - Pieces

    private struct Mix: RandomNumberGenerator {
        var s: UInt64
        mutating func next() -> UInt64 {
            s &+= 0x9E37_79B9_7F4A_7C15
            var z = s
            z = (z ^ (z >> 30)) &* 0xBF58_476D_1CE4_E5B9
            z = (z ^ (z >> 27)) &* 0x94D0_49BB_1331_11EB
            return z ^ (z >> 31)
        }
    }

    @Test("Grids: start + i * delta, the numpy fill, whatever the length")
    func grids() {
        var rng = Mix(s: 4_4)
        var checked = 0
        for _ in 0..<300 {
            let start = Double.random(in: 0..<2000, using: &rng)
            let step = [0.1, 0.2, 1.0 / 60.0, 0.016666666666666666, 0.0166666666666667, 0.05][Int.random(in: 0..<6, using: &rng)]
            let stop = start + Double.random(in: 0..<900, using: &rng)
            let a = NP.arange(start, stop, step)
            let g = EgoIncremental.Grid(start: start, step: step)
            #expect(g.count(stop: stop) == a.count)
            for i in stride(from: 0, to: a.count, by: max(1, a.count / 400)) {
                #expect(g.value(i).bitPattern == a[i].bitPattern)
                checked += 1
            }
            // a longer run only adds points
            let longer = NP.arange(start, stop + 37, step)
            for i in stride(from: 0, to: a.count, by: max(1, a.count / 50)) { #expect(longer[i].bitPattern == a[i].bitPattern) }
        }
        #expect(checked > 3000)
    }

    @Test("Cadence window with the cached plan and the lazy sideways spectrum equals windowCadence, bit for bit")
    func cadenceWindow() {
        var rng = Mix(s: 0xCADE)
        var peaks = 0, nans = 0
        for trial in 0..<240 {
            let n = [144, 150, 200, 239, 240][trial % 5]
            let dt = [1.0 / 60.0, 0.016666666666666666, 0.01666666666666667, 0.016666666666666677][trial % 4]
            let f = Double.random(in: 0.5..<3.9, using: &rng)
            let amp = [0.0, 0.3, 1.0, 2.0][trial % 4]
            let sideF = trial % 3 == 0 ? f : Double.random(in: 0.5..<2.2, using: &rng)
            var seg = [Double](), side = [Double]()
            for i in 0..<n {
                let t = Double(i) * dt
                seg.append(amp * sin(2 * .pi * f * t) + 0.4 * Double.random(in: -1..<1, using: &rng) + 0.02 * t)
                side.append(0.8 * sin(2 * .pi * sideF * t + 1) + 0.3 * Double.random(in: -1..<1, using: &rng))
            }
            if trial % 17 == 0 { seg[n / 2] = .nan }
            let band = (0.8, 3.5)
            let old = Cadence.windowCadence(seg[...], dt: dt, band: band, minPeakRatio: 3, segDx: side[...], minStepHz: 1.4,
                                            harmonicRatio: 0.25)
            let plan = Cadence.Plan(n: n, dt: dt)
            let new = Cadence.windowCadence(seg, segDx: side, plan: plan, band: band, minPeakRatio: 3, minStepHz: 1.4,
                                            harmonicRatio: 0.25)
            #expect(bits(old, new), "trial \(trial) n \(n): \(old) vs \(new)")
            if old.isNaN { nans += 1 } else { peaks += 1 }
        }
        #expect(peaks > 40 && nans > 5)
    }

    @Test("Rows: absolute indices survive trimming; bounds equal numpy's searchsorted")
    func rows() {
        var rng = Mix(s: 99)
        var r = Rows(w: 3)
        var t = 0.0
        var all: [Double] = []
        for _ in 0..<3000 {
            t += Double.random(in: 0.001..<0.02, using: &rng)
            all.append(t)
            r.append([t, 2 * t, -t])
        }
        r.trim(before: 1200, chunk: 1)
        #expect(r.base == 1200 && r.end == 3000)
        for q in [1200, 1201, 2000, 2999] { #expect(r[q, 0] == all[q] && r[q, 1] == 2 * all[q]) }
        for _ in 0..<200 {
            let v = Double.random(in: all[1200]..<(all[2999] + 0.5), using: &rng)
            #expect(r.upperBound(col: 0, v) == NP.searchRight(all, v))
            #expect(r.lowerBound(col: 0, v) == NP.searchLeft(all, v))
        }
        r.insert([all[2000] + 1e-9, 0, 0], at: r.upperBound(col: 0, all[2000]))
        #expect(r.end == 3001 && r[2001, 0] == all[2000] + 1e-9 && r[2002, 0] == all[2001])
    }

    @Test("Live sensor drain: mapped rows equal the dict's, per orientation; reordering is reported")
    func drainMatchesDict() throws {
        var rng = Mix(s: 7)
        for o in [VideoOrientation.portrait, .portraitUpsideDown, .landscapeLeft, .landscapeRight] {
            let s = LiveSensors()
            var t = 100.0
            for _ in 0..<500 {
                t += Double.random(in: 0.005..<0.015, using: &rng)
                func v() -> [Double] { (0..<3).map { _ in Double.random(in: -2..<2, using: &rng) } }
                var grav = v()
                if Int.random(in: 0..<50, using: &rng) == 0 { grav[1] = .nan }
                s.add(imu: TelemetryIMU(t: t, acc: v(), grav: grav, gyro: v(), q: [0, 0, 0, 1], mag: nil, headingDeg: nil))
            }
            let t0 = 99.0
            let dict = try #require(s.sensors(t0: t0, orientation: o, videoW: 3840, videoH: 2160))
            var cur = LiveSensors.Cursor()
            var blk = s.drainIMU(&cur, t0: t0, orientation: o, lo: -.infinity, hi: .infinity)
            #expect(!blk.lost && blk.t.count == 500)
            #expect(blk.t == dict.vector("accl_t"))
            #expect(blk.accl.map(\.bitPattern) == dict["accl"]!.data.map(\.bitPattern))
            #expect(blk.gyro.map(\.bitPattern) == dict["gyro"]!.data.map(\.bitPattern))
            #expect(blk.grav.map(\.bitPattern) == dict["grav"]!.data.map(\.bitPattern))
            // nothing handed over twice; bounds: hi keeps the rest for a later call
            blk = s.drainIMU(&cur, t0: t0, orientation: o, lo: -.infinity, hi: .infinity)
            #expect(blk.t.isEmpty)
            var cur2 = LiveSensors.Cursor()
            let part = s.drainIMU(&cur2, t0: t0, orientation: o, lo: 2.0, hi: 3.0)
            #expect(part.t.allSatisfy { $0 >= 2.0 && $0 <= 3.0 } && !part.t.isEmpty)
            let rest = s.drainIMU(&cur2, t0: t0, orientation: o, lo: 2.0, hi: .infinity)
            #expect(rest.t.first.map { $0 > 3.0 } ?? true)
            // a sample out of order: inserted in place (as the old stable sort), and a reader past it is told
            s.add(imu: TelemetryIMU(t: 100.5, acc: [0, 0, 0], grav: [0, 0, 1], gyro: [0, 0, 0], q: [0, 0, 0, 1], mag: nil, headingDeg: nil))
            let tAfter = try #require(s.sensors(t0: t0, orientation: o, videoW: 3840, videoH: 2160)).vector("accl_t")
            #expect(tAfter == tAfter.sorted() && tAfter.count == 501)
            #expect(s.drainIMU(&cur, t0: t0, orientation: o, lo: -.infinity, hi: .infinity).lost)
        }
    }

    @Test("HkmCamera on the engine's gravity rows equals the dict's arrays")
    func gravityRowsCamera() throws {
        let g = try GoldenCase("t0068-0080__nolidar")
        let inp = g.inputs
        let m = try #require(inp.motion), sens = try #require(inp.sensors)
        let cfg = try DeviceConfig.bundled()
        let off = cfg.collision["ego"]["imu"]["mobileTimeOffsetS"].double ?? 0
        let src = ReplayEgoSource(motion: m, sensors: sens)
        let r = LiveRunner(base: LiveRunnerTests.base(g), stages: [Self.lookupStage], incremental: true, lidarProvider: inp.lidar)
        var checked = 0
        for (i, t) in inp.times.enumerated() {
            let mi = LiveRunnerTests.motion(m, upTo: t), si = LiveRunnerTests.sensors(sens, upTo: t)
            guard r.state != nil || LiveRunner.ready(motion: mi, sensors: si) else { continue }
            src.limit = t
            let first = r.state == nil
            r.step(LiveRunner.Frame(t: t, grid: inp.grids[i], depth: inp.depth.map { $0.maps[i] }), motion: first ? mi : nil,
                   sensors: first ? si : nil, source: src)
            guard let e = r.engine, i % 7 == 0 else { continue }
            let rows = try #require(e.gravityRows(around: t, offset: off))
            let a = HkmCamera(config: cfg, srcW: 3840, heightM: 1.28, hfovDeg: 68.3, frameT: [t],
                              frameK: [2800, 2800, 1900, 1100], lens: nil, gravT: rows.t, grav: rows.flat)
            let b = HkmCamera(config: cfg, srcW: 3840, heightM: 1.28, hfovDeg: 68.3, frameT: [t],
                              frameK: [2800, 2800, 1900, 1100], lens: nil, gravT: si.vector("grav_t"), grav: si["grav"]!.data)
            // production queries the camera only at the frame's own time; the rows are the bracket around it
            for q in [t] {
                #expect(bits(a.at(q).pitchDeg, b.at(q).pitchDeg), "t \(t) q \(q): \(String(describing: a.at(q).pitchDeg)) vs \(String(describing: b.at(q).pitchDeg))")
                checked += 1
            }
        }
        #expect(checked > 5)
    }

    // MARK: - Old vs new report

    /// One causal replay of the whole stage list; per frame the values the lookup stage read.
    private struct Run {
        var lookups: [(t: Double, vals: [String: Double?])] = []
        var events: [String] = []
        var speech = 0, tones = 0
        var prepMs: [Double] = []
    }

    private static func run(_ g: GoldenCase, incremental: Bool) throws -> Run {
        let inp = g.inputs
        let m = try #require(inp.motion), sens = try #require(inp.sensors)
        let r = LiveRunner(base: LiveRunnerTests.base(g), incremental: incremental)
        let src = incremental ? ReplayEgoSource(motion: m, sensors: sens) : nil
        var run = Run()
        for i in 0..<inp.times.count {
            let t = inp.times[i]
            let mi = LiveRunnerTests.motion(m, upTo: t), si = LiveRunnerTests.sensors(sens, upTo: t)
            guard r.state != nil || LiveRunner.ready(motion: mi, sensors: si) else { continue }
            src?.limit = t
            let useDicts = !incremental || r.state == nil
            let o = r.step(LiveRunnerTests.frame(inp, i), motion: useDicts ? mi : nil, sensors: useDicts ? si : nil, source: src) { st, _, f in
                guard st.name == "egosignals_lookup" else { return }
                run.lookups.append((t, ["cadence": f.cadence, "heading": f.heading, "flowHeading": f.flowHeading,
                                        "stationary": f.stationary ? 1 : 0, "pitch": f.pitchNow, "roll": f.rollNow,
                                        "pitchRate": f.egoSens.pitchRateDegS, "walkYaw": f.walkYaw,
                                        "walkOn": f.walkSrc == "foe" ? 1 : 0]))
            }
            run.speech += o.speech.count
            run.tones += o.tones.count
            for e in o.speech {
                run.events.append("speech|\(String(format: "%.2f", e["t"]?.double ?? -1))|\(e["text"]?.string ?? "")")
            }
            for e in o.tones {
                run.events.append("tone|\(String(format: "%.2f", e["t"]?.double ?? -1))|\(e["kind"]?.string ?? "")")
            }
            run.prepMs.append(o.stageMs.filter { $0.0 == "preprocess" }.reduce(0) { $0 + $1.1 })
        }
        if incremental { #expect(r.egoActive, "\(g.name): the incremental series stopped") }
        return run
    }

    @Test("Report: the 30 s causal runner against the incremental one (series and events; printed, not asserted)",
          arguments: ["t0003-0015__lidar", "t0068-0080__lidar", "t0269-0281__lidar"])
    func oldVersusNew(_ name: String) throws {
        let g = try GoldenCase(name)
        let old = try Self.run(g, incremental: false)
        let new = try Self.run(g, incremental: true)
        var lines: [String] = []
        let n = min(old.lookups.count, new.lookups.count)
        for key in ["cadence", "heading", "flowHeading", "stationary", "pitch", "roll", "pitchRate", "walkYaw", "walkOn"] {
            var differ = 0, maxAbs = 0.0, firstT: Double?
            for i in 0..<n {
                let a = old.lookups[i].vals[key] ?? nil, b = new.lookups[i].vals[key] ?? nil
                if !bits(a, b) {
                    differ += 1
                    if let x = a, let y = b, x.isFinite, y.isFinite { maxAbs = max(maxAbs, abs(x - y)) }
                    if firstT == nil { firstT = old.lookups[i].t }
                }
            }
            lines.append("\(key): \(differ)/\(n) frames differ, max |d| \(String(format: "%.4g", maxAbs))"
                         + (firstT.map { ", first at t \(String(format: "%.2f", $0))" } ?? ""))
        }
        let oldSet = Set(old.events), newSet = Set(new.events)
        let onlyOld = old.events.filter { !newSet.contains($0) }, onlyNew = new.events.filter { !oldSet.contains($0) }
        print("INCR|\(name)|old vs new: \(n) frames; speech \(old.speech) vs \(new.speech), tones \(old.tones) vs \(new.tones); events \(old.events.count) vs \(new.events.count), \(onlyOld.count) only in old, \(onlyNew.count) only in new")
        for l in lines { print("INCR|\(name)|series \(l)") }
        for e in onlyOld.prefix(12) { print("INCR|\(name)|event only in old: \(e)") }
        for e in onlyNew.prefix(12) { print("INCR|\(name)|event only in new: \(e)") }
        func p50(_ a: [Double]) -> Double { a.isEmpty ? 0 : a.sorted()[a.count / 2] }
        print("INCR|\(name)|preprocess p50 \(String(format: "%.2f", p50(old.prepMs))) ms old, \(String(format: "%.2f", p50(new.prepMs))) ms new")
        #expect(n > 50)
    }
}
