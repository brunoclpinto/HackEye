//
//  S3ObjectsTests.swift
//  HackEyeTests
//
//  HKA26.2 X4 / X5: the object and metric-depth stages in the Lab's order (`detection`, `tracking`, `depthscale`,
//  `tracking_jump`, `egostate`, `depthscale_report`) replayed from the golden inputs of every parity case and compared
//  with `stages/<stage>.jsonl` (device-parity.md section 3). The S3 stages after the world map (`tracking_coast` ...)
//  follow once `worldmap_step` (S5) is ported: they read what it writes into the items.
//

import Foundation
import Testing
@testable import HackEye

@Suite("S3 objects + S4 depth (parity)")
struct S3ObjectsTests {

    static let stages = ["detection", "tracking", "depthscale", "tracking_jump", "egostate", "depthscale_report",
                         "worldmap_step"]

    /// The track state the later S3 stages write (roles, the said / done flags, memory ids, `lhist`, `df_prev`, the
    /// confirmation run) and what follows from it (matching, new ids): checked once `tracking_coast` ...
    /// `tracking_unseen` are ported. The items, distances, depth and ego values are checked on every frame.
    static let laterTrackState: Set<String> = [
        "tracking.tracks", "tracking.tr", "tracking.matches", "tracking.next_id", "tracking.tid", "depthscale.tr",
        "depthscale.raw_c", "tracking_jump.tr",
        // an item matched to a track the Lab had already dropped (`tracking_unseen`) keeps that track's smoothed contact
        // row: d_use drifts on a few frames of t0068 (the item distances it feeds are checked by the later stages)
        "depthscale.d_use",
        // the track ids seen this frame: the ids follow `next_id`, which drifts while `tracking_unseen` is not ported
        "worldmap_step.seen_now",
    ]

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
        let report = try GoldenReplay(golden: golden).run(stages: Self.stages, exclude: Self.laterTrackState)
        #expect(report.checked >= 18 * 40, "\(name): \(report.summary)")
        #expect(report.mismatches.isEmpty, "\(name): \(report.summary)")
    }
}
