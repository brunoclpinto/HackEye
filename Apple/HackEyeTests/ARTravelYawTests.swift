//
//  ARTravelYawTests.swift
//  HackEyeTests
//
//  HKA26.4 26.4.10: the ARKit walking frame. The port tests are the cases of the Lab's `RnD/tests/test_arwalk.py` with
//  the same vectors (the expectations there are analytic: a straight walk along -z at 1.5 m/s, a camera yaw, so psi_w
//  is the negated camera yaw; no numpy output is reproduced), then the wiring: the live runner's override, the shared
//  pose track, the incremental series without the FOE, the Farneback skip.
//

import Foundation
import Testing
@testable import HackEye

@Suite("26.4.10 ARKit walking frame")
struct ARTravelYawTests {
    static let hz = 30.0
    static let speed = 1.5

    /// `tests/test_arkit_truth.py:_pose`: the camera-to-world pose looking along heading `psiDeg`, row-major 4x4.
    static func pose(_ psiDeg: Double, _ x: Double, _ y: Double, _ z: Double) -> [Double] {
        let p = psiDeg * .pi / 180
        return [cos(p), 0, -sin(p), x, 0, 1, 0, y, sin(p), 0, cos(p), z, 0, 0, 0, 1]
    }

    /// The arrays of a recording: `arpose_t`, `arpose` (n, 4, 4), `arpose_tracking`.
    struct Walk {
        var t: [Double]
        var poses: [[Double]]
        var tracking: [Double]

        var sensors: Sensors {
            var s = Sensors()
            s.arrays["arpose_t"] = NDArray(t)
            s.arrays["arpose"] = NDArray(shape: [t.count, 4, 4], data: poses.flatMap { $0 })
            s.arrays["arpose_tracking"] = NDArray(tracking)
            return s
        }
    }

    /// `tests/test_arkit_truth.py:_walk`: walks along -z (bearing 0).
    static func walk(_ seconds: Double = 40, camYaw: Double = 0, tracking: Double = 0, from t0: Double = 0) -> Walk {
        let t = Array(stride(from: 0.0, to: seconds, by: 1.0 / hz))
        return Walk(t: t.map { $0 + t0 }, poses: t.map { pose(camYaw, 0, 1.3, -speed * $0) },
                    tracking: [Double](repeating: tracking, count: t.count))
    }

    /// `_run`: one `update` per time, the cutoff `lead` after it.
    static func run(_ a: ARTravelYaw, _ ts: [Double], lead: Double = 0.1) -> [Double?] {
        ts.map { a.update(t: $0, cut: $0 + lead) }
    }

    static func arange(_ lo: Double, _ hi: Double, _ step: Double) -> [Double] {
        var out: [Double] = []
        var i = 0
        while true {
            let v = lo + Double(i) * step
            if !(v < hi) { break }
            out.append(v)
            i += 1
        }
        return out
    }

    static func make(_ w: Walk, _ cfg: JSONValue = .null) -> ARTravelYaw {
        let a = ARTravelYaw(cfg)
        a.setSource(w.sensors)
        return a
    }

    // MARK: - test_arwalk.py

    @Test("The sign is + when the walking axis is right of the camera axis")
    func sign() throws {
        for (camYaw, want) in [(-10.0, 10.0), (10.0, -10.0), (0.0, 0.0)] {
            let a = Self.make(Self.walk(camYaw: camYaw))
            let v = Self.run(a, Self.arange(0, 30, 0.2))
            #expect(abs(try #require(v.last!) - want) < 0.05)
        }
    }

    @Test("A straight walk gives the truth tool's psi_w (the camera yaw negated, 7 deg)")
    func straightWalk() throws {
        // `tr.build(s, fps=6)["psi_w"]` of this walk is bearing2 - yaw = 0 - (-7) = 7 on every chord
        let a = Self.make(Self.walk(camYaw: -7))
        let v = Self.run(a, Self.arange(0, 40, 1.0 / 6.0))
        #expect(abs(try #require(v.last!) - 7) < 0.05)
    }

    @Test("It needs minObs observations and minTravel; a standing user never gets an estimate")
    func minObsAndTravel() throws {
        let a = Self.make(Self.walk())
        let v = Self.run(a, Self.arange(0, 30, 0.2))
        let first = try #require(v.firstIndex { $0 != nil })
        #expect(0.2 * Double(first) >= 1.5 + 9 * 0.2 - 0.01)  // a >= 1.5 s chord first, then minObs observations
        var w = Self.walk()
        w.poses = w.poses.map { var p = $0; p[11] = 0; return p }  // standing: no travel
        let b = Self.make(w)
        #expect(Self.run(b, Self.arange(0, 30, 0.2)).allSatisfy { $0 == nil })
        #expect(b.nObs == 0)
    }

    @Test("Limited tracking gives nothing; a gap is held, then dropped")
    func trackingGap() throws {
        let a = Self.make(Self.walk(tracking: 1))
        #expect(Self.run(a, Self.arange(0, 30, 0.2)).allSatisfy { $0 == nil })
        var w = Self.walk(40, camYaw: -10)
        w.tracking = zip(w.t, w.tracking).map { $0 > 20 && $0 < 40 ? 1 : $1 }  // lost from 20 s
        let b = Self.make(w)
        let v = Self.run(b, Self.arange(0, 39.9, 0.2))
        #expect(abs(try #require(v[Int(25.0 / 0.2)]) - 10) < 0.05)  // held (holdS 10) over the loss
        #expect(v[Int(35.0 / 0.2)] == nil)
    }

    @Test("A chord never crosses a segment, and a turn is rejected")
    func segmentsAndTurns() throws {
        var w = Self.walk(30)
        for i in w.t.indices {
            if w.t[i] > 15 { w.poses[i][11] += 100 }  // a relocalisation jump: the origin moves
            if w.t[i] > 15 && w.t[i] < 15.5 { w.tracking[i] = 2 }  // the lost frames start a new segment
        }
        let a = Self.make(w)
        let v = Self.run(a, Self.arange(0, 30, 0.2)).compactMap { $0 }
        #expect(v.map { abs($0) }.max()! < 0.05)  // the 100 m jump never became a bearing
        // a sharp turn: the yaw changes 40 deg within the chord -> no observation
        var s = Self.walk(30)
        for i in s.t.indices {
            let yaw = s.t[i] < 15 ? 0.0 : 20.0 * (s.t[i] - 15)
            s.poses[i] = Self.pose(min(yaw, 90), 0, 1.3, -Self.speed * s.t[i])
        }
        var cfg = JSONObject()
        cfg["minObs"] = .number("1")
        let b = Self.make(s, .object(cfg))
        _ = Self.run(b, Self.arange(14, 18, 0.2))
        #expect(b.nObs > 0 && b.nObs < 20)  // the turning stretch contributes none
    }

    @Test("Causal: a later pose is not read")
    func causal() {
        let s = Self.walk(60, camYaw: -10)
        var s2 = s
        for i in s2.t.indices where s2.t[i] > 30 { s2.poses[i] = Self.pose(10, 0, 1.3, -Self.speed * s2.t[i]) }  // swings after 30 s
        let ts = Self.arange(0, 30, 0.2)
        let a = Self.make(s), b = Self.make(s2)
        #expect(Self.run(a, ts) == Self.run(b, ts))
    }

    @Test("Clamp and no source")
    func clampAndNoSource() throws {
        let a = Self.make(Self.walk(camYaw: -40))
        #expect(abs(try #require(Self.run(a, Self.arange(0, 30, 0.2)).last!) - 25) < 1e-9)  // clamped
        let b = ARTravelYaw()
        b.setSource(nil)
        #expect(!b.available && b.update(t: 1.0, cut: 1.1) == nil)
    }

    // MARK: - the wiring

    @Test("The live runner's shared pose track gives the same series as the recording's arrays")
    func sharedTrack() {
        let w = Self.walk(40, camYaw: -7)
        let own = Self.make(w)
        let track = ARPoseTrack()
        let shared = ARTravelYaw()
        shared.shared = track
        let ts = Self.arange(0, 39, 0.2)
        var a: [Double?] = [], b: [Double?] = []
        for t in ts {
            for i in w.t.indices where w.t[i] <= t + 0.1 && i >= track.poseCounts.poses {
                track.add(t: w.t[i], T: Self.colMajor(w.poses[i]), normal: w.tracking[i] == 0)
            }
            a.append(own.update(t: t, cut: t + 0.1))
            b.append(shared.update(t: t, cut: t + 0.1))
        }
        #expect(a.count == b.count && zip(a, b).allSatisfy { $0 == $1 })
        #expect(a.last! != nil)
    }

    static func colMajor(_ m: [Double]) -> [Float] {
        var T = [Float](repeating: 0, count: 16)
        for r in 0..<4 { for c in 0..<4 { T[c * 4 + r] = Float(m[r * 4 + c]) } }
        return T
    }

    static let lookup = Stages.all.first { $0.name == "egosignals_lookup" }!

    /// One run of a golden mobile clip through the lookup stage, with the ARKit pose track `walk` (as the phone feeds it).
    static func replay(_ name: String, walk: Walk?, arkitWalking: Bool, incremental: Bool = false)
        throws -> (walkSrc: [String?], walkYaw: [Double], label: String, info: (observations: Int, estimates: Int, medianDeg: Double, iqrDeg: Double)?,
                   foeSeen: Bool) {
        let g = try GoldenCase(name)
        let inp = g.inputs
        let r = LiveRunner(base: LiveRunnerTests.base(g), stages: [lookup], refresh: false, incremental: incremental,
                           lidarProvider: inp.lidar)
        r.arkitWalking = arkitWalking
        let track = walk.map { _ in ARPoseTrack() }
        r.arPose = track
        let poseSens = walk?.sensors
        var src: [String?] = [], yaw: [Double] = []
        var label = ""
        for i in 0..<inp.times.count {
            let fr = LiveRunnerTests.frame(inp, i)
            if let track, let poseSens { track.feed(poseSens, upto: fr.t + 0.1) }
            _ = r.step(fr, motion: inp.motion, sensors: inp.sensors) { st, s, f in
                guard st.name == "egosignals_lookup" else { return }
                src.append(f.walkSrc)
                yaw.append(f.walkYaw)
                label = s.walkLabel
            }
        }
        return (src, yaw, label, r.state?.arWalk?.info(), r.state?.motion?.foe.contains { $0.isFinite } ?? false)
    }

    @Test("ARKit run: the walking frame is arkit; no pose track or no ARKit pose: the config's walking frame is kept")
    func override() throws {
        let name = "t0068-0080__nolidar"
        let inp = try GoldenCase(name).inputs
        let t0 = inp.times.first!, t1 = inp.times.last!
        let w = Self.walk(t1 - t0 + 4, camYaw: -8, from: t0 - 2)
        let new = try Self.replay(name, walk: w, arkitWalking: true)
        #expect(new.label == "arkit")
        let valid = new.walkSrc.enumerated().filter { $0.element == "arkit" }
        #expect(valid.count > 10)
        #expect(valid.allSatisfy { abs(new.walkYaw[$0.offset] - 8) < 0.05 })  // the camera is 8 deg left of the walk
        #expect(new.walkSrc.filter { $0 != "arkit" }.allSatisfy { $0 == "none" })  // no fallback series
        #expect(new.info.map { $0.observations > 0 && $0.estimates > 0 } == true)
        // the old behaviour (the config's walking frame, FOE) on the same inputs
        let old = try Self.replay(name, walk: w, arkitWalking: false)
        #expect(old.label == "foe" && old.walkSrc.contains { $0 == "foe" })
        // an AVCapture run (no pose track): unchanged by the override
        let avc = try Self.replay(name, walk: nil, arkitWalking: true)
        let avcOff = try Self.replay(name, walk: nil, arkitWalking: false)
        #expect(avc.label == "foe" && avc.walkSrc == avcOff.walkSrc && avc.walkYaw == avcOff.walkYaw)
        let d = zip(new.walkYaw, old.walkYaw).map { abs($0 - $1) }.sorted()
        print("ARWALK|override on \(name): arkit coverage \(valid.count)/\(new.walkSrc.count), FOE coverage \(old.walkSrc.filter { $0 == "foe" }.count)/\(old.walkSrc.count); |dpsi| p50 \(d[d.count / 2]) p90 \(d[d.count * 9 / 10])")
    }

    @Test("The incremental series with the arkit walking frame equal the batch (no FOE series)", arguments: ["t0003-0015__nolidar", "t0068-0080__nolidar"])
    func incrementalWithoutFoe(_ name: String) throws {
        var g = try GoldenCase(name)
        g.perturb { $0.config["ego"]["walkingFrame"] = .string("arkit") }
        let inp = g.inputs
        let m = try #require(inp.motion), sens = try #require(inp.sensors)
        let res = try IncrementalEgoTests.replay(g, motion: m, sensors: sens, frames: inp.times, grids: { inp.grids[$0] },
                                                 depth: { i in inp.depth.map { d in d.maps[i] } }, every: 3, tag: name)
        #expect(res.compared > 20)
        #expect(res.mismatches.isEmpty, "\(res.mismatches.joined(separator: "\n"))")
    }

    @Test("Farneback skipped: dx and dy are the same, resid and foe are NaN")
    func farnebackSkip() throws {
        let cfg = try DeviceConfig.bundled().inference.motion
        let a = MotionTrack(config: cfg), b = MotionTrack(config: cfg)
        var rng = SystemRandomNumberGenerator()
        var frame = ImageU8(width: cfg.size.w, height: cfg.size.h, channels: 1,
                            data: (0..<(cfg.size.w * cfg.size.h)).map { _ in UInt8.random(in: 0...255, using: &rng) })
        for i in 0..<12 {
            let sa = a.push(gray: frame, t: Double(i) / 30)
            let sb = b.push(gray: frame, t: Double(i) / 30, flow: false)
            #expect(sa.dx == sb.dx && sa.dy == sb.dy)
            #expect(sb.resid.isNaN && sb.foe.isNaN)
            frame = ImageU8(width: frame.width, height: frame.height, channels: 1, data: frame.data.shifted(by: 1))
        }
    }

    // MARK: - recorded walk (owed: no ARKit walk with video on the Xcode Mac)

    /// `HK_ARKIT_TELEMETRY` = the `telemetry.jsonl` of an ARKit recording: its poses (re-based to the clip's start) go
    /// through the runner over a golden mobile clip with the old (auto, FOE) and the new (arkit) walking frame.
    static var recordedPath: String? { ProcessInfo.processInfo.environment["HK_ARKIT_TELEMETRY"] }

    @Test("Recorded ARKit poses: old (FOE) vs new (arkit) walk yaw", .enabled(if: ARTravelYawTests.recordedPath != nil))
    func recorded() throws {
        let path = try #require(Self.recordedPath)
        let text = try String(contentsOf: URL(fileURLWithPath: path), encoding: .utf8)
        var t: [Double] = [], poses: [[Double]] = [], trk: [Double] = []
        for line in text.split(separator: "\n") where line.contains("\"arpose\"") {
            guard let j = try? JSONValue.parse(Data(line.utf8)), let tt = j["t"].double,
                  let T = j["T"].array?.compactMap({ $0.double }), T.count == 16 else { continue }
            t.append(tt)
            poses.append((0..<16).map { T[($0 % 4) * 4 + $0 / 4] })  // column-major file floats -> row-major
            trk.append(j["tracking"].string == "normal" ? 0 : 1)
        }
        try #require(!t.isEmpty)
        let name = "t0068-0080__nolidar"
        let t0 = try GoldenCase(name).inputs.times.first!
        let w = Walk(t: t.map { $0 - t[0] + t0 - 1 }, poses: poses, tracking: trk)
        let new = try Self.replay(name, walk: w, arkitWalking: true)
        let old = try Self.replay(name, walk: w, arkitWalking: false)
        let d = zip(new.walkYaw, old.walkYaw).enumerated().filter { new.walkSrc[$0.offset] == "arkit" && old.walkSrc[$0.offset] == "foe" }
            .map { abs($0.element.0 - $0.element.1) }.sorted()
        print("ARWALK|recorded \(t.count) poses: arkit coverage \(new.walkSrc.filter { $0 == "arkit" }.count)/\(new.walkSrc.count), FOE \(old.walkSrc.filter { $0 == "foe" }.count)/\(old.walkSrc.count); both valid \(d.count): |dpsi| p50 \(d.isEmpty ? .nan : d[d.count / 2]) p90 \(d.isEmpty ? .nan : d[d.count * 9 / 10])")
    }
}

private extension Array where Element == UInt8 {
    func shifted(by k: Int) -> [UInt8] { Array(self[k...] + self[..<k]) }
}
