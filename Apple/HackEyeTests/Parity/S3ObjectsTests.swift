//
//  S3ObjectsTests.swift
//  HackEyeTests
//
//  HKA26.2 X4 ... X7: the object, metric-depth, world-map, world-track and speech stages in the Lab's order
//  (`detection` ... `worldtracks`, `egostate_pathchange`, `speech`, `sounds_beeps`) replayed from the golden inputs of every parity case and compared with
//  `stages/<stage>.jsonl` (device-parity.md section 3).
//

import Foundation
import Testing
@testable import HackEye

@Suite("S3 objects + S4 depth (parity)")
struct S3ObjectsTests {

    static let stages = ["detection", "tracking", "depthscale", "tracking_jump", "egostate", "depthscale_report",
                         "worldmap_step", "keyframe_hold", "tracking_coast", "motion_roles",
                         "tracking_jump_final", "speech_passing", "tracking_confirm", "worldmap_keeps", "tracking_unseen",
                         "memory", "worldtracks", "egostate_pathchange", "speech", "sounds_beeps", "output_frame"]

    @Test("The legacy numpy RandomState draws match numpy")
    func legacyRandom() {
        var a = LegacyRandomState(seed: 12345)
        #expect(a.choiceNoReplace(10, 3) == [0, 7, 3])
        var b = LegacyRandomState(seed: 7)
        #expect(b.randint(0, 1000, count: 6) == [175, 196, 537, 502, 579, 211])
    }

    @Test("scipy find_peaks: plateau midpoints, distance, prominence")
    func findPeaks() {
        let x: [Double] = [0, 3, 3, 3, 1, 5, 2, 2, 6, 0]
        #expect(NDImage.findPeaks(x, prominence: 0, distance: 1) == [2, 5, 8])
        #expect(NDImage.findPeaks(x, prominence: 3, distance: 1) == [5, 8])
        #expect(NDImage.findPeaks(x, prominence: 0, distance: 4) == [2, 8])
    }

    @Test("Object + depth stages match the golden dumps", arguments: S2SceneTests.cases)
    func objectStages(_ name: String) throws {
        let golden = try GoldenCase(name)
        // `detection.j` is the index into the depth series: the live runner holds the frame's map only, so it is 0 there (the
        // Lab's CausalRunner keeps the whole series: i)
        let live = LiveReplay.applies(golden)
        let report = try GoldenReplay(golden: golden).run(stages: Self.stages, exclude: live ? ["detection.j"] : [])
        let real = report.mismatches
        let stride = golden.manifest["stageStride"].int ?? 4
        #expect(report.checked >= (golden.inputs.times.count + stride - 1) / stride * 40, "\(name): \(report.summary)")
        let detail = real.prefix(25).joined(separator: "\n")
        #expect(real.isEmpty, "\(name): \(real.count) mismatches:\n\(detail)")
    }
}
