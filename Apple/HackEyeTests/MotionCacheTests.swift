//
//  MotionCacheTests.swift
//  HackEyeTests
//
//  HKA26.4 26.4.12: the motion step's caches (previous frame's DFT, ring of Farneback expansions, kernel set-up once,
//  vDSP adds) give the same samples bit for bit as the v26.4.11 implementation (`Legacy/LegacyMotion.swift`), including
//  across a `skipImage` in the middle; and what they save per frame.
//

import Foundation
import Testing
@testable import HackEye

@Suite("26.4.12 motion caches: exact against the v26.4.11 implementation", .serialized)
struct MotionCacheTests {
    /// The 12 real motion frames of the S1 reference (a corpus frame warped step by step), played forward, backward,
    /// forward: 36 frames, with texture, so the flow and the FOE run once the lag is filled.
    private func frames() throws -> [ImageU8] {
        let url = try #require(Fixtures.s1Refs, "repo fixtures not found from #filePath")
        let a = try #require(try NPZ(url: url)["seq_frames"])
        let b = a.bytes, n = a.shape[0]
        let f = (0..<n).map { ImageU8(width: 160, height: 90, channels: 1, data: Array(b[($0 * 14400)..<(($0 + 1) * 14400)])) }
        return f + f.reversed() + f
    }

    private func same(_ a: MotionSample, _ b: MotionSample) -> Bool {
        a.t.bitPattern == b.t.bitPattern && a.dx.bitPattern == b.dx.bitPattern && a.dy.bitPattern == b.dy.bitPattern
            && a.resid.bitPattern == b.resid.bitPattern && a.foe.bitPattern == b.foe.bitPattern
    }

    @Test("every MotionSample field is bit-equal on every frame, across a skipImage in the middle")
    func samplesAreBitEqual() throws {
        let cfg = try DeviceConfig.bundled().inference.motion
        let fr = try frames()
        let old = LegacyMotionTrack(config: cfg), new = MotionTrack(config: cfg)
        var flowFrames = 0, skips = 0
        for (k, f) in fr.enumerated() {
            let t = Double(k) / 30
            let a: MotionSample, b: MotionSample
            if k == 15 || k == 27 {  // an ARKit stretch: the image is not looked at, the previous frame is gone
                a = old.skipImage(t: t); b = new.skipImage(t: t); skips += 1
            } else {
                a = old.push(gray: f, t: t, flow: k % 11 != 5)  // a few frames without the flow
                b = new.push(gray: f, t: t, flow: k % 11 != 5)
            }
            #expect(same(a, b), "frame \(k): \(a) vs \(b)")
            if a.resid.isFinite { flowFrames += 1 }
        }
        #expect(flowFrames >= 10 && skips == 2, "the sequence must exercise the flow (\(flowFrames) flow frames)")
    }

    @Test("a single pair: spectra-based shift equals the two-transform shift; expansion flow equals the direct flow")
    func pieces() throws {
        let cfg = try DeviceConfig.bundled().inference.motion
        let fr = try frames()
        let old = LegacyPhaseCorrelator(width: 160, height: 90), new = PhaseCorrelator(width: 160, height: 90)
        let fa = LegacyFarneback(cfg.farneback), fb = Farneback(cfg.farneback)
        for i in 0..<6 {
            let a = fr[i].data.map(Float.init), b = fr[i + 3].data.map(Float.init)
            let s0 = old.shift(a, b), s1 = new.shift(a, b), s2 = new.shift(new.spectrum(a), new.spectrum(b))
            #expect(s0.x.bitPattern == s1.x.bitPattern && s0.y.bitPattern == s1.y.bitPattern)
            #expect(s0.x.bitPattern == s2.x.bitPattern && s0.y.bitPattern == s2.y.bitPattern)
            let f0 = fa.flow(fr[i], fr[i + 3]), f1 = fb.flow(fr[i], fr[i + 3])
            #expect(f0.data.map(\.bitPattern) == f1.data.map(\.bitPattern))
        }
    }

    @Test("timing: median motion step per frame, old vs new")
    func timing() throws {
        let cfg = try DeviceConfig.bundled().inference.motion
        let fr = try frames()
        func median(_ run: (ImageU8, Double) -> Void) -> Double {
            var ms: [Double] = []
            for rep in 0..<3 {
                for (k, f) in fr.enumerated() where rep > 0 || k >= 8 {  // flow active (the lag is filled) in the first pass too
                    let c = ContinuousClock.now
                    run(f, Double(k) / 30)
                    ms.append((ContinuousClock.now - c) / .milliseconds(1))
                }
            }
            return ms.sorted()[ms.count / 2]
        }
        let old = LegacyMotionTrack(config: cfg), new = MotionTrack(config: cfg)
        for (k, f) in fr.prefix(8).enumerated() { _ = old.push(gray: f, t: Double(k)); _ = new.push(gray: f, t: Double(k)) }
        let o = median { f, t in _ = old.push(gray: f, t: t) }
        let n = median { f, t in _ = new.push(gray: f, t: t) }
        print("MOTIONCACHE|motion step 160x90 (gray frame to sample), median per frame (simulator): v26.4.11 \(o) ms, v26.4.12 \(n) ms")
        #expect(n < o)

        // Same-module comparison (the legacy copy lives in the unoptimised test target, the app code is optimised): the
        // app's own un-cached entry points against the cached ones, per frame in steady state.
        let pc = PhaseCorrelator(width: 160, height: 90), fb = Farneback(cfg.farneback)
        let f32 = fr.map { $0.data.map(Float.init) }
        func med(_ body: (Int) -> Void) -> Double {
            var ms: [Double] = []
            for k in 6..<fr.count {
                let c = ContinuousClock.now
                body(k)
                ms.append((ContinuousClock.now - c) / .milliseconds(1))
            }
            return ms.sorted()[ms.count / 2]
        }
        let specs = f32.map { pc.spectrum($0) }
        let exps = fr.map { fb.expand($0) }
        let pcOld = med { k in _ = pc.shift(f32[k - 1], f32[k]) }
        let pcNew = med { k in _ = pc.spectrum(f32[k]); _ = pc.shift(specs[k - 1], specs[k]) }
        let fbOld = med { k in _ = fb.flow(fr[k - 6], fr[k]) }
        let fbNew = med { k in _ = fb.expand(fr[k]); _ = fb.flow(exps[k - 6], exps[k], width: 160, height: 90) }
        print("MOTIONCACHE|same-module (app, optimised), median per frame: phase correlation two DFTs \(pcOld) ms -> one DFT \(pcNew) ms; Farneback both expansions \(fbOld) ms -> one expansion \(fbNew) ms")
    }
}
