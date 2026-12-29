//
//  PoseSourceTests.swift
//  HackEyeTests
//
//  HKA26.3 A1.2: `ego.poseSource` "legacy" | "arkit" | "auto", and the Lab's ARKit judged guard
//  (`ego.arkit.minPoses` / `minNormalFrac`, stages.py:_arkit_pose), on a golden case with and without `arpose`.
//

import Foundation
import Testing
@testable import HackEye

@Suite("poseSource (A1.2)")
struct PoseSourceTests {
    static let caseName = "t0003-0015__lidar"

    // MARK: - the guard

    @Test("the judged guard, as the Lab")
    func rule() {
        let ego = jobj([("arkit", jobj([("minPoses", jint(150)), ("minNormalFrac", jnum(0.5))]))])
        func use(_ src: String, _ n: Int, _ normal: Int, _ e: JSONValue = ego) -> Bool {
            PoseSourceRule.useARKit(poseSource: src, ego: e, poses: n, normal: normal)
        }
        // legacy ignores ARKit; no poses -> legacy
        #expect(!use("legacy", 300, 300))
        #expect(!use("auto", 0, 0) && !use("arkit", 0, 0))
        // judged (>= 150 poses): arkit needs any normal pose, auto at least minNormalFrac
        #expect(use("auto", 300, 300) && use("arkit", 300, 300))
        #expect(use("auto", 300, 150) && !use("auto", 300, 149))
        #expect(use("arkit", 300, 1))
        #expect(!use("arkit", 300, 0) && !use("auto", 300, 0))
        // too few to judge (the causal setup sees ~2 s of poses): ARKit, whatever the tracking
        #expect(use("auto", 149, 0) && use("arkit", 149, 0) && use("auto", 100, 10))
        // the keys' own defaults (150, 0.5) when the config has none
        #expect(use("auto", 149, 0, .null) && !use("auto", 150, 74, .null) && use("auto", 150, 75, .null))
    }

    // MARK: - on a golden case

    /// ARKit poses over the case's time span (evenly spaced, walking straight at 1.4 m/s).
    static func sensors(_ base: Sensors, times: [Double], poses: Int, normal: (Int) -> Bool) -> Sensors {
        var s = base
        let t0 = times.first ?? 0, span = (times.last ?? 0) - t0
        let ts = (0..<poses).map { t0 + span * Double($0) / Double(max(1, poses - 1)) }
        var m: [Double] = []
        for t in ts { m += [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, -1.4 * (t - t0), 0, 0, 0, 1] }
        s.arrays["arpose_t"] = NDArray(ts)
        s.arrays["arpose"] = NDArray(shape: [poses, 4, 4], data: m)
        s.arrays["arpose_tracking"] = NDArray((0..<poses).map { normal($0) ? 0.0 : 1.0 })
        return s
    }

    func inputs(_ source: String, poses: Int = 0, normal: @escaping (Int) -> Bool = { _ in true }) throws -> PipelineInputs {
        var g = try GoldenCase(Self.caseName)
        let base = g.inputs.sensors ?? Sensors()
        g.perturb { inp in
            inp.config["ego"]["poseSource"] = .string(source)
            if poses > 0 { inp.sensors = Self.sensors(base, times: inp.times, poses: poses, normal: normal) }
        }
        return g.inputs
    }

    @Test("setup resolves the three values with and without arpose")
    func setupResolves() throws {
        for src in ["legacy", "arkit", "auto"] {
            let none = Stages.setup(try inputs(src))
            #expect(none.poseSource == src && none.poseEffective == "legacy", "\(src) without arpose")
            let withPose = Stages.setup(try inputs(src, poses: 360))
            #expect(withPose.poseEffective == (src == "legacy" ? "legacy" : "arkit"), "\(src) with arpose")
        }
        // 30 % normal: auto falls back to legacy, arkit stays
        let mostlyBad = { (i: Int) in i % 10 < 3 }
        #expect(Stages.setup(try inputs("auto", poses: 360, normal: mostlyBad)).poseEffective == "legacy")
        #expect(Stages.setup(try inputs("arkit", poses: 360, normal: mostlyBad)).poseEffective == "arkit")
        // no normal pose at all: legacy for both
        #expect(Stages.setup(try inputs("arkit", poses: 360, normal: { _ in false })).poseEffective == "legacy")
        #expect(Stages.setup(try inputs("auto", poses: 360, normal: { _ in false })).poseEffective == "legacy")
        // too few poses to judge: ARKit
        #expect(Stages.setup(try inputs("auto", poses: 100, normal: { _ in false })).poseEffective == "arkit")
    }

    @Test("the pipeline runs every value; legacy ignores arpose; arkit says so in the hazards")
    func pipelineRuns() throws {
        let plain = Pipeline().run(try inputs("legacy"))
        #expect(plain.hazardsDoc["settings"]["ego"].isNull)
        let ignored = Pipeline().run(try inputs("legacy", poses: 360))
        #expect(ignored.hazardsDoc == plain.hazardsDoc && ignored.eventsDoc == plain.eventsDoc)
        let autoNone = Pipeline().run(try inputs("auto"))
        #expect(autoNone.hazardsDoc == plain.hazardsDoc && autoNone.eventsDoc == plain.eventsDoc)
        for src in ["arkit", "auto"] {
            let s = Pipeline().run(try inputs(src, poses: 360))
            let ego = s.hazardsDoc["settings"]["ego"]
            #expect(ego["poseSource"].string == src && ego["poseSourceEffective"].string == "arkit")
            #expect(s.arPose != nil)
        }
    }

    @Test("the live track counts its poses (the runner's causal guard)")
    func trackCounts() {
        let a = ARPoseTrack()
        let T: [Float] = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]
        for i in 0..<200 { a.add(t: Double(i) / 30, T: T, normal: i % 4 == 0) }
        a.add(t: 7, T: [1], normal: true)  // not a pose
        #expect(a.poseCounts.poses == 200 && a.poseCounts.normal == 50)
    }
}
