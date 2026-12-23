//
//  S2SceneTests.swift
//  HackEyeTests
//
//  HKA26.2 X3: the pipeline skeleton and the S2 scene stages (`surface_region`, `surface_horizon`,
//  `egosignals_lookup`, `surface_crosswalk`) replayed from the golden inputs of every parity case, compared with
//  `stages/<stage>.jsonl` (device-parity.md section 3: numbers within max(1e-6, 1e-6 |v|), the rest exact).
//

import Foundation
import Testing
@testable import HackEye

@Suite("S2 scene (parity)")
struct S2SceneTests {

    static let cases = [
        "t0003-0015__lidar", "t0003-0015__nolidar", "t0068-0080__lidar", "t0068-0080__nolidar",
        "t0269-0281__lidar", "t0269-0281__nolidar",
    ]
    static let sceneStages = ["surface_region", "surface_horizon", "egosignals_lookup", "surface_crosswalk"]

    @Test("The stage registry mirrors the Lab's STAGES")
    func registry() throws {
        let golden = try GoldenCase(Self.cases[0])
        let lab = golden.manifest["stages"].array ?? []
        #expect(lab.count == Stages.all.count)
        for (g, st) in zip(lab, Stages.all) {
            #expect(g["name"].string == st.name)
            #expect(g["reads"].strings == st.reads)
            #expect(g["writes"].strings == st.writes)
        }
    }

    @Test("Setup resolves the Lab's run settings")
    func setup() throws {
        let golden = try GoldenCase(Self.cases[0])
        let s = Stages.setup(golden.inputs)
        #expect(s.mobile && s.hzAbs && s.rollOn && s.walkOn && s.tilt)
        #expect(s.walkLabel == "foe" && s.hzSource == "absolute" && s.anchorMode == "plane")
        #expect(s.headingSource == "imu" && s.cadenceSource == "imu" && s.stationarySource == "imu")
        #expect(s.stepSource == "prior" && s.stepLen == 0.7387 && s.gpsScale != nil)
        #expect(abs(s.f - 176.95846557617188) < 1e-9 && abs(s.cellScale.lin - 1.518516366260778) < 1e-12)
        #expect(abs(s.panDegPerFrac - 77.7074272110516) < 1e-9)
        #expect(abs(s.settings.cameraHeightM - 1.2816) < 1e-12)
        // the nolidar case takes the mobile height prior and no plane anchor
        let nl = Stages.setup(try GoldenCase(Self.cases[1]).inputs)
        #expect(nl.anchorMode == "none" && abs(nl.settings.cameraHeightM - 1.4062) < 1e-9)
    }

    @Test("S2 scene stages match the golden dumps", arguments: cases)
    func sceneStages(_ name: String) throws {
        let golden = try GoldenCase(name)
        // ground_visible uses the LiDAR ground-plane camera height once the LiDAR has measured it: S4 (X5) ports
        // the LiDAR depth, so a lidar case checks it on the nolidar twin only (same inputs, setting height).
        let exclude: Set<String> = golden.mode == "lidar" ? ["egosignals_lookup.ground_visible"] : []
        let report = try GoldenReplay(golden: golden).run(stages: Self.sceneStages, exclude: exclude)
        // every 4th of 72 frames x (6 + 10 + 21 + 1) writes, less the exclusions
        #expect(report.checked >= 18 * 37, "\(name): \(report.summary)")
        #expect(report.mismatches.isEmpty, "\(name): \(report.summary)")
    }

    @Test("The replay catches a wrong value (negative control)")
    func negativeControl() throws {
        var golden = try GoldenCase(Self.cases[1])
        golden.perturb { $0.settings.horizonDefault += 0.01; $0.motion?.dx[100] += 0.05 }
        let report = try GoldenReplay(golden: golden).run(stages: Self.sceneStages)
        let keys = Set(report.mismatches.map { String($0.prefix { $0 != "[" }) })
        #expect(keys.contains("surface_horizon.horizon"))
        #expect(keys.contains("egosignals_lookup.flow_heading"))
    }

    /// The full series behind the digests of `egosignals_lookup` (cadence, stationary, pitch / roll, headings, the
    /// FOE walking yaw, the image-flow series), element by element against the Lab's setup
    /// (Parity/Tools/make_s2_refs.py -> Parity/Fixtures/s2_refs.npz).
    @Test("Setup series match the Lab element by element", arguments: ["t0003-0015", "t0068-0080", "t0269-0281"])
    func setupSeries(_ window: String) throws {
        let url = try #require(Fixtures.repoRoot()?.appendingPathComponent("Apple/HackEyeTests/Parity/Fixtures/s2_refs.npz"))
        let refs = try NPZ(url: url)
        let s = Stages.setup(try GoldenCase("\(window)__lidar").inputs)
        let ss = try #require(s.sser)
        let flow = try #require(Egosignals.motionSeries(s.motion, hfovDeg: s.settings.hfovDeg, egoCfg: s.egoCfg, lens: s.flowLens))
        let swift: [(String, [Double])] = [
            ("mt", s.mtS ?? []), ("cad_imu", ss.cad), ("stat_imu", ss.statImu.map { $0 ? 1 : 0 }), ("pitch", ss.pitch),
            ("roll", ss.roll), ("heading_imu", ss.headingImu), ("heading_gps", ss.headingGps),
            ("heading_dev", ss.headingDev ?? []), ("heading_dev_abs", ss.headingDevAbs ?? []), ("flow_cad", flow.cad),
            ("flow_hcum", flow.hcum), ("flow_stat", (flow.stat ?? []).map { $0 ? 1 : 0 }),
            ("walk_psi", s.walkPsi ?? []), ("walk_valid", (s.walkValid ?? []).map { $0 ? 1 : 0 }),
        ]
        for (k, v) in swift {
            let ref = try #require(refs.arrays["\(window)/\(k)"], "missing \(k)").doubles
            #expect(ref.count == v.count, "\(window)/\(k): \(ref.count) vs \(v.count)")
            let bad = zip(ref, v).enumerated().filter { !Compare.close($0.element.0, $0.element.1) }
            #expect(bad.isEmpty, "\(window)/\(k): \(bad.count) of \(v.count) differ, first \(bad.prefix(3).map { "[\($0.offset)] \($0.element.0) vs \($0.element.1)" })")
        }
    }
}
