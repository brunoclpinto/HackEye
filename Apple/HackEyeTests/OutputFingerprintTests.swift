//
//  OutputFingerprintTests.swift
//  HackEyeTests
//
//  HKA26.4 fast exactness check (user, 2026-12-29): instead of running old-vs-new copies of the code after every step,
//  the six golden clips go through the live runner (optimised app code) and every frame's stage writes (the stage
//  record's canonical encoding, per stage), speech and tones, plus the run's final events / hazards documents, are
//  hashed and compared with a reference captured from the previous version.
//  * Exact steps: the fingerprints must equal the reference.
//  * Value-changing steps: the test reports which stages / frames differ (for DECISIONS); delete the reference file
//    and run again to capture the new one.
//  The reference lives next to this file (`Fixtures/fingerprints/<platform>.json`, through #filePath), so it is
//  captured and checked on the simulator (the host file system); the simulator and the phone may differ in the last
//  bit of libm, so each platform has its own file. On the phone the reference is the bundled `device.json`; without one the capture
//  is written to the app's Documents/fingerprints/device.json (fetch it into Fixtures/fingerprints/ with devicectl).
//
//  `DeepTests.on` gates the heavy old-vs-new suites (legacy copies, long synthetic runs): they run once at the end of
//  the milestone (set `forceOn` or the HK_DEEP_TESTS=1 environment variable).
//

import CryptoKit
import Foundation
import Testing
@testable import HackEye

enum DeepTests {
    /// Flip for the milestone's final deep run.
    static let forceOn = false
    static var on: Bool { forceOn || ProcessInfo.processInfo.environment["HK_DEEP_TESTS"] == "1" }
}

private final class FingerprintBundleToken {}

struct OutputFingerprintTests {
    /// Per clip: per frame a map stage -> short digest ("speech", "tones" included), then the final documents.
    struct Print: Codable, Equatable {
        var frames: [[String: String]]
        var events: String
        var hazards: String
    }

    static var platform: String {
        #if targetEnvironment(simulator)
        return "simulator"
        #else
        return "device"
        #endif
    }

    static func refURL(_ file: String = #filePath) -> URL {
        URL(fileURLWithPath: file).deletingLastPathComponent()
            .appendingPathComponent("Fixtures/fingerprints/\(platform).json")
    }

    static func digest(_ d: Data) -> String {
        SHA256.hash(data: d).prefix(12).map { String(format: "%02x", $0) }.joined()
    }

    static func fingerprint(_ name: String) throws -> Print {
        let g = try GoldenCase(name)
        let inp = g.inputs
        let r = LiveRunner(base: LiveRunnerTests.base(g), stages: LiveRunner.liveStages, refresh: false, lidarProvider: inp.lidar)
        var frames: [[String: String]] = []
        for i in 0..<inp.times.count {
            let cap = StageFrameCapture()
            let fr = LiveRunnerTests.frame(inp, i)
            let o = r.step(fr, motion: inp.motion, sensors: inp.sensors, afterStage: { cap.after($0, $1, $2) })
            var m: [String: String] = [:]
            for st in cap.stages {
                let snap = StageSnapshot(i: i, src: i, frameT: fr.t, t: fr.t, videoT: fr.t, stages: [st], seg: fr.grid,
                                         depth: fr.depth, segRaw: nil)
                let enc = StageLineEncoder.encode(snap, binOffset: 0)
                m[st.stage] = digest(enc.line + enc.bin)
            }
            m["speech"] = digest(Data(o.speech.map { $0.json.canonical }.joined(separator: "\n").utf8))
            m["tones"] = digest(Data(o.tones.map { $0.json.canonical }.joined(separator: "\n").utf8))
            frames.append(m)
        }
        let s = try #require(r.finish())
        return Print(frames: frames, events: digest(Data(s.eventsDoc.canonical.utf8)),
                     hazards: digest(Data(s.hazardsDoc.canonical.utf8)))
    }

    @Test("Every stage write, speech, tones and the final documents equal the previous version's fingerprints")
    func outputsMatchReference() throws {
        var current: [String: Print] = [:]
        for name in S2SceneTests.cases { current[name] = try Self.fingerprint(name) }
        #if targetEnvironment(simulator)
        let url = Self.refURL()
        #else
        // The device: the reference bundled with the test bundle (Fixtures/ is copied in); none -> the capture goes to
        // the app's Documents/fingerprints/device.json, to be fetched into Fixtures/fingerprints/ (devicectl).
        let url = Bundle(for: FingerprintBundleToken.self).url(forResource: Self.platform, withExtension: "json")
            ?? FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0]
                .appendingPathComponent("fingerprints/\(Self.platform).json")
        #endif
        guard let data = try? Data(contentsOf: url) else {
            try FileManager.default.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
            let enc = JSONEncoder()
            enc.outputFormatting = [.sortedKeys]
            try enc.encode(current).write(to: url)
            print("FINGERPRINT|captured reference \(url.path)")
            return
        }
        let ref = try JSONDecoder().decode([String: Print].self, from: data)
        var diffs: [String] = []
        var byStage: [String: Int] = [:]
        for name in S2SceneTests.cases {
            guard let a = current[name], let b = ref[name] else { diffs.append("\(name): missing"); continue }
            if a.frames.count != b.frames.count { diffs.append("\(name): frames \(a.frames.count) vs \(b.frames.count)") }
            for (i, (fa, fb)) in zip(a.frames, b.frames).enumerated() {
                for k in Set(fa.keys).union(fb.keys).sorted() where fa[k] != fb[k] {
                    byStage[k, default: 0] += 1
                    if diffs.count < 40 { diffs.append("\(name) frame \(i) \(k)") }
                }
            }
            if a.events != b.events { diffs.append("\(name): events doc"); byStage["eventsDoc", default: 0] += 1 }
            if a.hazards != b.hazards { diffs.append("\(name): hazards doc"); byStage["hazardsDoc", default: 0] += 1 }
        }
        print("FINGERPRINT|\(Self.platform)|differing (stage: frames) \(byStage.sorted { $0.key < $1.key })")
        #expect(diffs.isEmpty, "\(diffs)")
    }
}
