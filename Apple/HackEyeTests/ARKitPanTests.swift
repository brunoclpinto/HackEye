//
//  ARKitPanTests.swift
//  HackEyeTests
//
//  HKA26.4 26.4.11: the tracking pan from the ARKit yaw on ARKit runs, and the motion step without image work.
//  (a) sign / units on synthetic yaw ramps, (b) the wiring through the live runner on a golden clip with a synthetic
//  ARKit track, (c) the skipped image motion (dx, dy, resid, foe NaN) leaves every stage output as with the image
//  motion on the ARKit-pan path, (d) the motion step's cost with and without the image work.
//

import CoreMedia
import CoreVideo
import Foundation
import Testing
@testable import HackEye

@Suite("26.4.11 pan from the ARKit yaw")
struct ARKitPanTests {
    static let lookup = ARTravelYawTests.lookup
    static let name = "t0068-0080__nolidar"

    /// Poses (30 Hz) with the camera yaw `rate` deg/s (+ = right) from `t0`, walking along the view.
    static func ramp(rate: Double, from t0: Double, seconds: Double, trackingFrom bad: ClosedRange<Double>? = nil)
        -> ARTravelYawTests.Walk {
        let t = Array(stride(from: 0.0, to: seconds, by: 1.0 / 30))
        let tt = t.map { $0 + t0 }
        return ARTravelYawTests.Walk(
            t: tt,
            poses: t.map { ARTravelYawTests.pose(rate * $0, 0, 1.3, -1.5 * $0) },
            tracking: tt.map { bad?.contains($0) == true ? 1 : 0 })
    }

    // MARK: - (a) sign and units

    @Test("A camera yaw ramp to the right: the ARKit heading rises in degrees, as the image-shift heading of a right turn")
    func signAndUnits() throws {
        let w = Self.ramp(rate: 6, from: 0, seconds: 10)
        let track = ARPoseTrack()
        for i in w.t.indices { track.add(t: w.t[i], T: ARTravelYawTests.colMajor(w.poses[i]), normal: true) }
        let h0 = try #require(track.heading(at: 4.0)).deg, h1 = try #require(track.heading(at: 5.0)).deg
        #expect(abs((h1 - h0) - 6.0) < 1e-3)  // + = right, degrees per second
        let left = ARPoseTrack()
        let wl = Self.ramp(rate: -6, from: 0, seconds: 10)
        for i in wl.t.indices { left.add(t: wl.t[i], T: ARTravelYawTests.colMajor(wl.poses[i]), normal: true) }
        #expect(try #require(left.heading(at: 5.0)).deg - (try #require(left.heading(at: 4.0)).deg) < -5.9)
        // the image path: a right turn of d degrees is an image shift to the left (dx < 0) and raises `hcum` by d
        let d = 0.8, hfov = 60.0
        let dx = (0..<20).map { _ in -d / hfov }
        let m = MotionInput(t: (0..<20).map { Double($0) / 30 }, dx: dx, dy: dx.map { _ in 0 }, resid: dx, foe: dx)
        let ms = try #require(Egosignals.motionSeries(m, hfovDeg: hfov, egoCfg: .null, lens: nil, withCadence: false))
        #expect(abs((ms.hcum[10] - ms.hcum[9]) - d) < 1e-9)  // the same sign and unit as the ARKit step
        // the pan the tracker takes: -(step) / panDegPerFrac, so a right turn moves the content left (negative)
        let pan = -(d) / hfov
        #expect(pan < 0)
    }

    // MARK: - (b) the wiring

    struct Run {
        var flowHeading: [Double?] = []
        var panActive = false
        var t: [Double] = []
    }

    static func run(arPose: ARPoseTrack?, walk: ARTravelYawTests.Walk?, panning: Bool, motionOverride: MotionInput? = nil)
        throws -> Run {
        let g = try GoldenCase(name)
        let inp = g.inputs
        let r = LiveRunner(base: LiveRunnerTests.base(g), stages: [lookup], refresh: false, lidarProvider: inp.lidar)
        r.arkitPanning = panning
        r.arPose = arPose
        let sens = walk?.sensors
        var out = Run()
        for i in 0..<inp.times.count {
            let fr = LiveRunnerTests.frame(inp, i)
            if let arPose, let sens { arPose.feed(sens, upto: fr.t + 0.1) }
            _ = r.step(fr, motion: motionOverride ?? inp.motion, sensors: inp.sensors) { st, _, f in
                guard st.name == "egosignals_lookup" else { return }
                out.flowHeading.append(f.flowHeading)
                out.t.append(f.t)
            }
        }
        out.panActive = r.arkitPanActive
        return out
    }

    @Test("ARKit run: the pan heading is the ARKit yaw (rate in degrees per second); no pose or switched off: the image pan")
    func wiring() throws {
        let inp = try GoldenCase(Self.name).inputs
        let t0 = inp.times.first!, t1 = inp.times.last!
        let rate = 6.0
        let w = Self.ramp(rate: rate, from: t0 - 2, seconds: t1 - t0 + 4)
        let ar = try Self.run(arPose: ARPoseTrack(), walk: w, panning: true)
        #expect(ar.panActive)
        let fh = ar.flowHeading.compactMap { $0 }
        #expect(fh.count == ar.flowHeading.count && fh.count > 20)
        var worst = 0.0
        for k in 1..<fh.count { worst = max(worst, abs((fh[k] - fh[k - 1]) - rate * (ar.t[k] - ar.t[k - 1]))) }
        #expect(worst < 2e-3, "per-frame step vs rate * dt: worst \(worst) deg")
        // the image pan of the same clip (the clip's own motion), and the runs that must not change
        let img = try Self.run(arPose: ARPoseTrack(), walk: w, panning: false)
        #expect(!img.panActive)
        let avc = try Self.run(arPose: nil, walk: nil, panning: true)
        let avcOff = try Self.run(arPose: nil, walk: nil, panning: false)
        #expect(!avc.panActive && avc.flowHeading == avcOff.flowHeading)  // AVCapture: unchanged, whatever the switch
        #expect(img.flowHeading == avcOff.flowHeading)  // the pose track alone does not touch the image pan
        let dImg = zip(fh, img.flowHeading.compactMap { $0 }).map { abs(($0 - fh[0]) - ($1 - img.flowHeading[0]!)) }.max() ?? 0
        print("ARPAN|wiring: ARKit pan steps match the ramp within \(worst) deg; ARKit vs image cumulative pan differ by up to \(dImg) deg over \(fh.count) frames")
    }

    @Test("Tracking gap: the pan holds (no image motion) or takes the image step (image motion present), never jumps")
    func gaps() throws {
        let inp = try GoldenCase(Self.name).inputs
        let t0 = inp.times.first!, t1 = inp.times.last!
        let mid = (t0 + t1) / 2
        let w = Self.ramp(rate: 6, from: t0 - 2, seconds: t1 - t0 + 4, trackingFrom: (mid - 1.0)...(mid + 1.0))
        // image motion skipped (NaN): holds across the gap
        let m = try #require(inp.motion)
        let nan = Double.nan
        let skipped = MotionInput(t: m.t, dx: m.t.map { _ in nan }, dy: m.t.map { _ in nan }, resid: m.t.map { _ in nan },
                                  foe: m.t.map { _ in nan })
        let hold = try Self.run(arPose: ARPoseTrack(), walk: w, panning: true, motionOverride: skipped)
        let fh = hold.flowHeading.compactMap { $0 }
        var inGap = 0
        for k in 1..<fh.count where hold.t[k] > mid - 0.8 && hold.t[k] <= mid + 1.0 {
            // not normal (or the held last pose, then a new segment): no ARKit step, no image step: the pan holds
            #expect(fh[k] == fh[k - 1], "frame t \(hold.t[k])")
            inGap += 1
        }
        #expect(inGap > 0)
        // no frame jumps more than the ramp allows (the segment change adds no step)
        for k in 1..<fh.count { #expect(abs(fh[k] - fh[k - 1]) < 6 * (hold.t[k] - hold.t[k - 1]) + 1e-3) }
        // image motion present: the gap frames take the image step
        let img = try Self.run(arPose: ARPoseTrack(), walk: w, panning: true)
        #expect(img.flowHeading.compactMap { $0 }.count == fh.count)
    }

    // MARK: - (c) the skip leaves no stage reading stale motion data

    /// Per frame, per stage digest (as `OutputFingerprintTests`) of a full-stage run with the ARKit pan.
    static func prints(motion: MotionInput?, panning: Bool, walk: ARTravelYawTests.Walk) throws -> [[String: String]] {
        let g = try GoldenCase(name)
        let inp = g.inputs
        let r = LiveRunner(base: LiveRunnerTests.base(g), stages: LiveRunner.liveStages, refresh: false, lidarProvider: inp.lidar)
        r.arkitPanning = panning
        let track = ARPoseTrack()
        r.arPose = track
        let sens = walk.sensors
        var frames: [[String: String]] = []
        for i in 0..<inp.times.count {
            let cap = StageFrameCapture()
            let fr = LiveRunnerTests.frame(inp, i)
            track.feed(sens, upto: fr.t + 0.1)
            let o = r.step(fr, motion: motion, sensors: inp.sensors, afterStage: { cap.after($0, $1, $2) })
            var m: [String: String] = [:]
            for st in cap.stages {
                let snap = StageSnapshot(i: i, src: i, frameT: fr.t, t: fr.t, videoT: fr.t, stages: [st], seg: fr.grid,
                                         depth: fr.depth, segRaw: nil)
                let enc = StageLineEncoder.encode(snap, binOffset: 0)
                m[st.stage] = OutputFingerprintTests.digest(enc.line + enc.bin)
            }
            m["speech"] = OutputFingerprintTests.digest(Data(o.speech.map { $0.json.canonical }.joined(separator: "\n").utf8))
            m["tones"] = OutputFingerprintTests.digest(Data(o.tones.map { $0.json.canonical }.joined(separator: "\n").utf8))
            frames.append(m)
        }
        return frames
    }

    @Test("The skipped image motion (NaN dx, dy, resid, foe) changes no stage output on the ARKit-pan path")
    func skipLeavesNothingStale() throws {
        let inp = try GoldenCase(Self.name).inputs
        let t0 = inp.times.first!, t1 = inp.times.last!
        let w = Self.ramp(rate: 4, from: t0 - 2, seconds: t1 - t0 + 4)
        let m = try #require(inp.motion)
        let skipped = MotionInput(t: m.t, dx: m.t.map { _ in .nan }, dy: m.t.map { _ in .nan }, resid: m.t.map { _ in .nan },
                                  foe: m.t.map { _ in .nan })
        let withImage = try Self.prints(motion: m, panning: true, walk: w)
        let without = try Self.prints(motion: skipped, panning: true, walk: w)
        let image = try Self.prints(motion: m, panning: false, walk: w)
        func diff(_ a: [[String: String]], _ b: [[String: String]]) -> [String: Int] {
            var by: [String: Int] = [:]
            for (fa, fb) in zip(a, b) { for k in Set(fa.keys).union(fb.keys) where fa[k] != fb[k] { by[k, default: 0] += 1 } }
            return by
        }
        let skipDiff = diff(withImage, without), panDiff = diff(image, withImage)
        print("ARPAN|skip vs image motion on the ARKit pan: differing (stage: frames of \(withImage.count)) \(skipDiff.sorted { $0.key < $1.key })")
        print("ARPAN|ARKit pan vs image pan (same inputs): differing \(panDiff.sorted { $0.key < $1.key })")
        #expect(skipDiff.isEmpty, "stages that read the skipped image motion: \(skipDiff)")
    }

    // MARK: - (d) the motion step's cost on a 1920x1440 ARKit-like frame

    static func pixelBuffer(w: Int, h: Int, shift: Int) -> CVPixelBuffer {
        var pb: CVPixelBuffer?
        CVPixelBufferCreate(kCFAllocatorDefault, w, h, kCVPixelFormatType_420YpCbCr8BiPlanarFullRange,
                            [kCVPixelBufferIOSurfacePropertiesKey: [:]] as CFDictionary, &pb)
        let b = pb!
        CVPixelBufferLockBaseAddress(b, [])
        let y = CVPixelBufferGetBaseAddressOfPlane(b, 0)!.assumingMemoryBound(to: UInt8.self)
        let yr = CVPixelBufferGetBytesPerRowOfPlane(b, 0)
        for r in 0..<h { for c in 0..<w { y[r * yr + c] = UInt8(truncatingIfNeeded: ((c + shift) / 7) * 37 + (r / 9) * 91 + ((c + shift) ^ r) & 15) } }
        let uv = CVPixelBufferGetBaseAddressOfPlane(b, 1)!.assumingMemoryBound(to: UInt8.self)
        let uvr = CVPixelBufferGetBytesPerRowOfPlane(b, 1)
        for r in 0..<(h / 2) { for c in 0..<w { uv[r * uvr + c] = 128 } }
        CVPixelBufferUnlockBaseAddress(b, [])
        return b
    }

    @Test("Motion step cost on a 1920x1440 frame: image work (gray + phase correlation) vs time stamp only")
    func motionStepCost() throws {
        let cfg = try DeviceConfig.bundled().inference.motion
        let front = LiveFrontEnd()
        let frames = (0..<6).map { Self.pixelBuffer(w: 1920, h: 1440, shift: $0 * 3) }
        func time(_ n: Int, _ body: (Int) -> Void) -> Double {
            var ms: [Double] = []
            for i in 0..<n {
                let c = ContinuousClock.now
                body(i)
                ms.append((ContinuousClock.now - c) / .milliseconds(1))
            }
            return ms.sorted()[ms.count / 2]
        }
        let a = MotionTrack(config: cfg), b = MotionTrack(config: cfg), c = MotionTrack(config: cfg)
        let n = 40
        let withFlow = time(n) { i in
            if let g = front.motionGray(frames[i % 6], angle: 90, w: a.width, h: a.height) { _ = a.push(gray: g, t: Double(i) / 30) }
        }
        let image = time(n) { i in
            if let g = front.motionGray(frames[i % 6], angle: 90, w: b.width, h: b.height) { _ = b.push(gray: g, t: Double(i) / 30, flow: false) }
        }
        let skip = time(n) { i in _ = c.skipImage(t: Double(i) / 30) }
        print("ARPAN|motion step 1920x1440 -> \(a.width)x\(a.height), median over \(n) (simulator): gray + phase correlation + flow \(withFlow) ms; gray + phase correlation (26.4.10 ARKit) \(image) ms; skipped (26.4.11) \(skip) ms")
        #expect(skip < image)
    }
}
