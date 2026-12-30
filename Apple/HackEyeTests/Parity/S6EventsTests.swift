//
//  S6EventsTests.swift
//  HackEyeTests
//
//  HKA26.2 X7: event parity. Replaying a case must produce the Lab's `events.json` (text, order, role, label, kind,
//  counts, `t`) and its `hazards.json` within the §3 tolerances (device-parity.md).
//

import Foundation
import Testing
@testable import HackEye

@Suite("S6 events + hazards (parity)")
struct S6EventsTests {

    /// The walking-frame diagnostics the offline harness adds (shifts / segments; see the X3 log entry): not part of
    /// the live engine.
    static let offlineOnly: Set<String> = ["shiftsS", "segments", "segmentIqrDeg"]

    static func strip(_ v: JSONValue) -> JSONValue {
        guard case .object(var o) = v else { return v }
        for k in offlineOnly { o.removeValue(forKey: k) }
        return .object(o)
    }

    @Test("events.json and hazards.json match the Lab", arguments: S2SceneTests.cases)
    func documents(_ name: String) throws {
        let golden = try GoldenCase(name)
        // HKA26.5 26.5.1: the same path as the stage replay (the live runner for a CausalRunner capture)
        let (events, hazards) = try GoldenReplay(golden: golden).documents()
        let gEvents = try JSONValue.parse(Data(contentsOf: golden.dir.appendingPathComponent("events.json")))
        var out: [String] = []
        var sha = 0
        let gev = gEvents["events"].array ?? [], sev = events["events"].array ?? []
        Compare.values(gEvents, Canon.json(events), "events", &out, &sha)
        var gHaz = try JSONValue.parse(Data(contentsOf: golden.dir.appendingPathComponent("hazards.json")))
        gHaz["settings"]["walkingFrame"] = Self.strip(gHaz["settings"]["walkingFrame"])
        Compare.values(gHaz, Canon.json(hazards), "hazards", &out, &sha)
        let detail = out.prefix(25).joined(separator: "\n")
        #expect(gev.count == sev.count, "\(name): \(gev.count) golden events, \(sev.count) Swift")
        #expect(out.isEmpty, "\(name): \(out.count) mismatches:\n\(detail)")
    }
}
