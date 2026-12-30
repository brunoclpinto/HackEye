//
//  DeadWorkTests.swift
//  HackEyeTests
//
//  HKA26.4 26.4.2 (exact step): every dead-work removal against the code it replaced, bit for bit.
//  * `HkmCamera` (two gravity samples by binary search) vs the old whole-window arrays.
//  * `LiveRunner.ready` / `crop` binary searches vs the old filters.
//  * The lean ego series (no motion cadence under sensors, no unread GPS / device heading) vs the full series.
//  * The seg canvas pad fill vs the whole-canvas fill, on a dirty canvas.
//  * A timed replay with the detection split (plane fit) report.
//

import Accelerate
import CoreVideo
import Foundation
import Testing
@testable import HackEye

/// SplitMix64: a reproducible stream for the random inputs.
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

/// `HkmCamera` as of v26.4.1: arrays of arrays, `gravityAnglesDevice` over the whole window, `npInterp` over it.
private struct ReferenceHkmCamera {
    let srcW: Int, heightM: Double, hfovDeg: Double, kScale: Double
    let frameT: [Double]?, frameK: [[Double]]?, lensK: (Double, Double)?
    let pitch: (t: [Double], deg: [Double])?

    init(config: DeviceConfig, srcW: Int, heightM: Double, hfovDeg: Double,
         frameT: [Double]?, frameK: [[Double]]?, lens: (fx: Double, fy: Double, w: Double)?,
         gravT: [Double]?, grav: [[Double]]?) {
        self.srcW = srcW; self.heightM = heightM; self.hfovDeg = hfovDeg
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
            pitch = nil
        }
    }

    func at(_ t: Double) -> HkmCamera.Inputs {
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
            let f = Double(srcW) / (2 * tan(hfovDeg * .pi / 180 / 2))
            fx = f; fy = f
        }
        var p: Double?
        if let pitch { p = -npInterp(t, pitch.t, pitch.deg) }
        return HkmCamera.Inputs(fx: fx, fy: fy, heightM: heightM, pitchDeg: p)
    }
}

@Suite("26.4.2 dead-work removal: exact against the old code")
struct DeadWorkTests {

    private static func same(_ a: Double?, _ b: Double?) -> Bool {
        switch (a, b) {
            case (nil, nil): return true
            case let (x?, y?): return x.bitPattern == y.bitPattern || (x.isNaN && y.isNaN)
            default: return false
        }
    }

    // MARK: - HkmCamera

    @Test("HkmCamera: binary-searched gravity pair and K equal the old arrays, bit for bit")
    func hkmCamera() throws {
        let cfg = try DeviceConfig.bundled()
        var rng = Mix(s: 26_4_2)
        func u(_ lo: Double, _ hi: Double) -> Double { Double.random(in: lo..<hi, using: &rng) }
        var checked = 0
        for trial in 0..<60 {
            let nG = [2, 3, 5, 40, 600, 6000][trial % 6]
            var gt: [Double] = [], t = u(0, 5)
            for _ in 0..<nG { t += trial % 4 == 0 ? 0.01 : u(0.0, 0.03); gt.append(t) }  // trial % 4 == 0: even steps
            var grav: [[Double]] = (0..<nG).map { _ in [u(-1, 1), u(-1, 1), u(-1, 1)] }
            if trial % 7 == 0 { grav[nG / 2] = [0, 0, 0] }                    // the 1e-9 floor of the norm
            if trial % 11 == 0 { grav[nG - 1] = [.nan, 0.3, 0.2] }            // NaN in the last sample
            let nF = [0, 1, 2, 9, 300][trial % 5]
            var ft: [Double] = [], tf = u(0, 5)
            for _ in 0..<nF { tf += u(0.01, 0.05); ft.append(tf) }
            let fk: [[Double]] = (0..<nF).map { _ in [u(1000, 3000), u(1000, 3000), u(900, 1100), u(500, 700)] }
            let lens: (fx: Double, fy: Double, w: Double)? = trial % 3 == 0 ? nil : (u(1000, 3000), u(1000, 3000), 3840)
            let srcW = [1920, 3840][trial % 2]
            let gravArg: [[Double]]? = trial % 13 == 0 ? nil : grav
            let old = ReferenceHkmCamera(config: cfg, srcW: srcW, heightM: 1.28, hfovDeg: 68.3, frameT: ft, frameK: fk,
                                         lens: lens, gravT: gt, grav: gravArg)
            let new = HkmCamera(config: cfg, srcW: srcW, heightM: 1.28, hfovDeg: 68.3, frameT: ft,
                                frameK: fk.flatMap { $0 }, lens: lens, gravT: gt, grav: gravArg.map { $0.flatMap { $0 } })
            let off = cfg.collision["ego"]["imu"]["mobileTimeOffsetS"].double ?? 0
            var queries: [Double] = [gt[0] - off, gt[nG - 1] - off, gt[0] - off - 1, gt[nG - 1] - off + 1, .nan, -1e9, 1e9]
            for i in stride(from: 0, to: nG, by: max(1, nG / 7)) { queries.append(gt[i] - off) }          // on a sample
            for i in stride(from: 0, to: nG - 1, by: max(1, nG / 7)) { queries.append((gt[i] + gt[i + 1]) / 2 - off) }
            for i in stride(from: 0, to: nF, by: max(1, nF / 5)) { queries.append(ft[i]) }                // on a frame time
            for i in stride(from: 0, to: max(0, nF - 1), by: max(1, nF / 5)) { queries.append((ft[i] + ft[i + 1]) / 2) }  // K tie
            for _ in 0..<40 { queries.append(u(gt[0] - off - 0.2, gt[nG - 1] - off + 0.2)) }
            for q in queries {
                let a = old.at(q), b = new.at(q)
                #expect(Self.same(a.fx, b.fx) && Self.same(a.fy, b.fy), "trial \(trial) t \(q): K")
                #expect(Self.same(a.heightM, b.heightM))
                #expect(Self.same(a.pitchDeg, b.pitchDeg), "trial \(trial) t \(q): pitch \(String(describing: a.pitchDeg)) vs \(String(describing: b.pitchDeg))")
                checked += 1
            }
        }
        #expect(checked > 3000)
    }

    // MARK: - ready / crop

    @Test("ready: the binary-search count equals the filter, on random sorted stamps and edge boundaries")
    func readyCount() {
        var rng = Mix(s: 7)
        func old(_ t: [Double], _ lo: Double, _ hi: Double) -> Int { t.filter { $0 >= lo && $0 <= hi }.count }
        for trial in 0..<400 {
            let n = [0, 1, 2, 50, 400][trial % 5]
            var t: [Double] = [], x = Double.random(in: -3..<3, using: &rng)
            for _ in 0..<n {
                // duplicates and values on the boundaries are the point
                x += [0.0, 0.5, 0.01, 1.0][Int.random(in: 0..<4, using: &rng)]
                t.append(x)
            }
            var bounds: [(Double, Double)] = [(-100, 100), (5, 4), (0, 0), (.infinity, .infinity), (-.infinity, .infinity)]
            for _ in 0..<12 {
                let a = t.isEmpty ? 0 : t[Int.random(in: 0..<t.count, using: &rng)]
                let b = t.isEmpty ? 1 : t[Int.random(in: 0..<t.count, using: &rng)]
                bounds.append((a, b)); bounds.append((a, a)); bounds.append((a - 0.25, b + 0.25))
            }
            for (lo, hi) in bounds {
                #expect(LiveRunner.countWithin(t, lo, hi) == old(t, lo, hi), "t \(t.count) lo \(lo) hi \(hi)")
            }
        }
    }

    @Test("crop: the binary-searched start equals firstIndex")
    func cropStart() {
        var rng = Mix(s: 9)
        for trial in 0..<200 {
            let n = [0, 1, 3, 100][trial % 4]
            var t: [Double] = [], x = 0.0
            for _ in 0..<n { x += [0.0, 0.033, 0.034][Int.random(in: 0..<3, using: &rng)]; t.append(x) }
            let m = MotionInput(t: t, dx: t, dy: t, resid: t, foe: t)
            for t0 in [-1.0, 0.0, 0.033, 1.0, 1000.0] + t.prefix(5).map { $0 } {
                let k = t.firstIndex { $0 >= t0 } ?? t.count
                let c = LiveRunner.crop(m, from: t0)
                #expect(c.t == (k > 0 ? Array(t[k...]) : t))
            }
        }
    }

    // MARK: - ego series

    private struct Snap: Equatable {
        var v: [String: [UInt64]] = [:]
        var s: [String: String] = [:]
        mutating func add(_ k: String, _ a: [Double]?) { v[k] = a?.map(\.bitPattern) }
        mutating func add(_ k: String, _ a: [Bool]?) { v[k] = a?.map { $0 ? 1 : 0 } }
    }

    private static func snap(_ s: RunState) -> Snap {
        var o = Snap()
        o.add("mser.mt", s.mser?.mt); o.add("mser.cad", s.mser?.cad); o.add("mser.hcum", s.mser?.hcum)
        o.add("mser.stat", s.mser?.stat); o.add("flowHcum", s.flowHcum)
        o.add("mtS", s.mtS); o.add("cadS", s.cadS); o.add("statS", s.statS); o.add("hcumS", s.hcumS)
        o.add("statImu", s.sser?.statImu); o.add("ss.cad", s.sser?.cad); o.add("pitch", s.sser?.pitch)
        o.add("roll", s.sser?.roll); o.add("headingImu", s.sser?.headingImu)
        o.add("bias", s.sser.map { [$0.biasDegPerS] })
        o.add("walkPsi", s.walkPsi); o.add("walkValid", s.walkValid)
        o.add("walkInfo", s.walkInfo.map { [Double($0.observations), Double($0.estimates), $0.medianDeg, $0.iqrDeg] })
        o.s["headingSource"] = s.headingSource; o.s["cadenceSource"] = s.cadenceSource
        o.s["useGps"] = "\(s.useGps)"; o.s["stepSource"] = s.stepSource
        return o
    }

    @Test("Lean ego series equal the full ones on every series the stages read", arguments: S2SceneTests.cases)
    func leanSeries(_ name: String) throws {
        let g = try GoldenCase(name)
        let s = Stages.setup(g.inputs)
        Stages.egoSeries(s, gpsStep: false, lean: false)
        Stages.walkingFrame(s)
        let full = Self.snap(s)
        Stages.egoSeries(s, gpsStep: false, lean: true)
        Stages.walkingFrame(s)
        let lean = Self.snap(s)
        #expect(full == lean, "\(name): \(Set(full.v.keys).filter { full.v[$0] != lean.v[$0] }.sorted()) \(full.s == lean.s ? "" : "strings differ")")
        #expect(s.sser != nil)
        // other branches of the gates (not the bundled values): the device heading as the source, the GPS walking frame,
        // the gyro source, GPS course off
        for (key, value) in [("headingSource", "device"), ("headingSource", "gyro"), ("headingSource", "flow"), ("walkingFrame", "gps"),
                             ("walkingFrame", "foe"), ("walkingFrame", "camera")] {
            var inp = g.inputs
            var cfg = inp.config
            cfg["ego"][key] = .string(value)
            inp.config = cfg
            let t = Stages.setup(inp)
            Stages.egoSeries(t, gpsStep: false, lean: false)
            Stages.walkingFrame(t)
            let a = Self.snap(t)
            Stages.egoSeries(t, gpsStep: false, lean: true)
            Stages.walkingFrame(t)
            #expect(a == Self.snap(t), "\(name) \(key)=\(value)")
        }
    }

    @Test("No sensors: the camera-motion cadence is computed, equal to the full motion series")
    func motionCadenceWithoutSensors() throws {
        let g = try GoldenCase("t0068-0080__nolidar")
        let s = Stages.setup(g.inputs)
        s.sensors = nil  // (a setup without sensors is not a phone run; the series stage alone is what is under test)
        Stages.egoSeries(s, gpsStep: false, lean: false)
        #expect(s.sser == nil)
        let m = try #require(s.mser)
        let ref = try #require(Egosignals.motionSeries(s.motion, hfovDeg: s.settings.hfovDeg, egoCfg: s.egoCfg, lens: s.flowLens))
        #expect(!m.cad.isEmpty)
        #expect(m.cad.map(\.bitPattern) == ref.cad.map(\.bitPattern))
        // lean again (live refresh) with no sensors
        Stages.egoSeries(s, gpsStep: false, lean: true)
        #expect(s.mser?.cad.map(\.bitPattern) == ref.cad.map(\.bitPattern))
        // with sensors the cadence is skipped, and the stages read the IMU's
        let lean = try #require(Egosignals.motionSeries(s.motion, hfovDeg: s.settings.hfovDeg, egoCfg: s.egoCfg, lens: s.flowLens,
                                                        withCadence: false))
        #expect(lean.cad.isEmpty && lean.hcum.map(\.bitPattern) == ref.hcum.map(\.bitPattern))
    }

    // MARK: - seg canvas

    private static func makeBGRA(_ w: Int, _ h: Int, fill: UInt8? = nil, random rng: inout Mix) -> CVPixelBuffer {
        var pb: CVPixelBuffer?
        CVPixelBufferCreate(kCFAllocatorDefault, w, h, kCVPixelFormatType_32BGRA,
                            [kCVPixelBufferIOSurfacePropertiesKey: [:] as CFDictionary] as CFDictionary, &pb)
        let b = pb!
        CVPixelBufferLockBaseAddress(b, [])
        let base = CVPixelBufferGetBaseAddress(b)!.assumingMemoryBound(to: UInt8.self)
        let row = CVPixelBufferGetBytesPerRow(b)
        for y in 0..<h { for x in 0..<(w * 4) { base[y * row + x] = fill ?? UInt8.random(in: 0...255, using: &rng) } }
        CVPixelBufferUnlockBaseAddress(b, [])
        return b
    }

    private static func bytes(_ pb: CVPixelBuffer) -> [UInt8] {
        CVPixelBufferLockBaseAddress(pb, .readOnly)
        defer { CVPixelBufferUnlockBaseAddress(pb, .readOnly) }
        let w = CVPixelBufferGetWidth(pb), h = CVPixelBufferGetHeight(pb), row = CVPixelBufferGetBytesPerRow(pb)
        let base = CVPixelBufferGetBaseAddress(pb)!.assumingMemoryBound(to: UInt8.self)
        var out: [UInt8] = []
        for y in 0..<h { out += UnsafeBufferPointer(start: base + y * row, count: w * 4) }
        return out
    }

    @Test("Seg canvas: clearing only the pad around the rotated image equals clearing everything, on a dirty canvas")
    func segCanvasPad() {
        var rng = Mix(s: 42)
        let (cw, ch) = (96, 64)
        for angle in [0, 90, 180, 270] {
            for (sw, sh, x, y) in [(96, 40, 0, 12), (40, 64, 28, 0), (64, 40, 16, 12), (30, 50, 0, 0), (96, 64, 0, 0)] {
                let small = Self.makeBGRA(sw, sh, random: &rng)
                let quarter = angle % 180 != 0
                let (rw, rh) = quarter ? (sh, sw) : (sw, sh)
                guard x + rw <= cw, y + rh <= ch else { continue }
                let ref = Self.makeBGRA(cw, ch, fill: 0x5A, random: &rng)
                let new = Self.makeBGRA(cw, ch, fill: 0xC3, random: &rng)  // a different dirt: the pad must not depend on it
                LiveFrontEnd.fillBlack(ref)
                #expect(LiveFrontEnd.rotate(small, angle: angle, into: ref, x: x, y: y))
                LiveFrontEnd.fillBlackOutside(new, x: x, y: y, w: rw, h: rh)
                #expect(LiveFrontEnd.rotate(small, angle: angle, into: new, x: x, y: y))
                #expect(Self.bytes(ref) == Self.bytes(new), "angle \(angle) \(sw)x\(sh) at \(x),\(y)")
            }
        }
        // an empty / outside rect clears everything
        let all = Self.makeBGRA(cw, ch, fill: 0x11, random: &rng)
        LiveFrontEnd.fillBlackOutside(all, x: 500, y: 500, w: 10, h: 10)
        #expect(Self.bytes(all).enumerated().allSatisfy { $0.offset % 4 == 3 ? $0.element == 255 : $0.element == 0 })
    }

    @Test("segInput over changing orientation and size equals the whole-canvas fill")
    func segInputSequence() {
        var rng = Mix(s: 43)
        let fe = LiveFrontEnd()
        let seq: [(Int, Int, Int)] = [(640, 480, 0), (480, 640, 90), (640, 480, 0), (320, 480, 270), (640, 480, 180), (600, 600, 0), (640, 480, 0)]
        for (w, h, angle) in seq {
            let src = Self.makeBGRA(w, h, random: &rng)
            guard let got = fe.segInput(src, angle: angle, dstW: 256, dstH: 192) else { Issue.record("segInput nil"); continue }
            // the old path: whole canvas black, then the rotated image
            let (uw, uh) = LiveFrontEnd.upright(src, angle: angle)
            let meta = Letterbox.params(srcW: Double(uw), srcH: Double(uh), dstW: 256, dstH: 192)
            let rw = max(1, pyRound(Double(uw) * meta.scale)), rh = max(1, pyRound(Double(uh) * meta.scale))
            let quarter = angle % 180 != 0
            guard let small = fe.scaled(src, w: quarter ? rh : rw, h: quarter ? rw : rh) else { Issue.record("scaled nil"); continue }
            let ref = Self.makeBGRA(256, 192, fill: 0x77, random: &rng)
            LiveFrontEnd.fillBlack(ref)
            #expect(LiveFrontEnd.rotate(small, angle: angle, into: ref, x: pyRound(meta.padX), y: pyRound(meta.padY)))
            #expect(Self.bytes(ref) == Self.bytes(got.canvas), "\(w)x\(h) angle \(angle)")
        }
    }

    @Test("A frozen PlaneAnchor ignores further fits (value, pitch, height, span, counts)")
    func frozenAnchorIgnoresFits() {
        let cfg = JSONValue.object(JSONObject())
        let a = PlaneAnchor(cfg, cameraHeightM: 1.28)
        var rng = Mix(s: 5)
        var t = 0
        while !a.frozen && t < 100 {
            a.update(PlaneFit(heightUnits: Double.random(in: 0.9..<1.1, using: &rng), pitchDeg: 5, inliers: 400, fraction: 0.9), 0.3)
            t += 1
        }
        #expect(a.frozen)
        let before = (a.value, a.pitchDeg, a.heightUnits, a.spanS, a.scales, a.pitches, a.heights)
        for _ in 0..<20 { a.update(PlaneFit(heightUnits: Double.random(in: 0.1..<9, using: &rng), pitchDeg: -9, inliers: 1, fraction: 1), 0.3) }
        a.update(nil, 0.3)
        let after = (a.value, a.pitchDeg, a.heightUnits, a.spanS, a.scales, a.pitches, a.heights)
        #expect(before.0 == after.0 && before.1 == after.1 && before.2 == after.2 && before.3 == after.3)
        #expect(before.4 == after.4 && before.5 == after.5 && before.6 == after.6)
        #expect(a.value != nil)
    }

    // MARK: - timed replay, with the detection split

    @Test("Timed live replay: per-stage p50, detection split into the plane fit", arguments: ["t0068-0080__lidar", "t0068-0080__nolidar", "t0003-0015__lidar", "t0269-0281__lidar"])
    func timedReplay(_ name: String) throws {
        let g = try GoldenCase(name)
        let inp = g.inputs
        let m = try #require(inp.motion)
        var base = LiveRunnerTests.base(g)
        base.depthAnchor = "plane"  // the phone's mode (plane + LiDAR): the plane fit runs
        let r = LiveRunner(base: base)
        var unreadFit = 0
        var perStage: [String: [Double]] = [:], total: [Double] = []
        var fitMs: [Double] = [], fitFrozenMs: [Double] = [], detectionMs: [Double] = []
        var fitCalls = 0, frozenFrames = 0
        let clock = ContinuousClock()
        for i in 0..<inp.times.count {
            let t = inp.times[i]
            let mi = LiveRunnerTests.motion(m, upTo: t)
            let si = inp.sensors.map { LiveRunnerTests.sensors($0, upTo: t) }
            guard r.state != nil || LiveRunner.ready(motion: mi, sensors: si) else { continue }
            let o = r.step(LiveRunnerTests.frame(inp, i), motion: mi, sensors: si, afterStage: { st, s, f in
                if st.name == "depthscale_report", s.anchor?.frozen ?? false, f.depthScaleOut == nil { unreadFit += 1 }
                guard st.name == "detection", s.relative, let dmap = f.dmap, let aHz = f.aHz else { return }
                // the fit the stage used to run every frame: timed here on the frame's own inputs
                let t0 = clock.now
                _ = Anchors.planeFit(f.region, dmap, aHz, s.gh, s.gw, s.f, s.anchorRows, s.settings.hfovDeg, s.depthRays, s.distCfg, s.kLens)
                let ms = Double((clock.now - t0).components.attoseconds) / 1e15 + Double((clock.now - t0).components.seconds) * 1e3
                if s.anchor?.frozen ?? false { fitFrozenMs.append(ms); frozenFrames += 1 } else { fitMs.append(ms); fitCalls += 1 }
            })
            total.append(o.stageMs.reduce(0) { $0 + $1.1 })
            for (k, v) in o.stageMs { perStage[k, default: []].append(v) }
            if let d = o.stageMs.first(where: { $0.0 == "detection" }) { detectionMs.append(d.1) }
        }
        func p50(_ a: [Double]) -> Double { a.isEmpty ? 0 : a.sorted()[a.count / 2] }
        func f1(_ x: Double) -> String { String(format: "%.1f", x) }
        // frozen: the reported scale never needs the (no longer updated) `anchor.fit`
        #expect(unreadFit == 0)
        print("DEADWORK|\(name)|frames \(r.frames) total p50 \(f1(p50(total))) ms; stages "
              + perStage.map { ($0.key, p50($0.value)) }.sorted { $0.1 > $1.1 }.prefix(8).map { "\($0.0) \(f1($0.1))" }.joined(separator: ", ")
              + "; plane fit before freeze: \(fitCalls) frames p50 \(f1(p50(fitMs))) ms, after freeze (skipped now): \(frozenFrames) frames p50 \(f1(p50(fitFrozenMs))) ms; detection p50 \(f1(p50(detectionMs))) ms")
    }
}
