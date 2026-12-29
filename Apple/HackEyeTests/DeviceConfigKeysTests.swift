//
//  DeviceConfigKeysTests.swift
//  HackEyeTests
//
//  HKA26.3 A1.1: the key test. Swift reads `collision` / `worldmap` / `sounds` as JSON trees with built-in defaults,
//  so a key missing from a new Lab export falls back silently. `Fixtures/config_keys.json` lists every key the engine
//  reads (the L1.2 audit of Lab v26.6.11, with the Swift default and the read site); the test fails when a listed key is
//  absent from the bundled config, unless the row says why ("absent" = on purpose). Every new
//  lookup a step adds goes into the fixture.
//

import Foundation
import Testing
@testable import HackEye

private final class KeysBundleToken {}

@Suite("Device config keys (A1.1)")
struct DeviceConfigKeysTests {
    struct Fixture {
        let labVersion: String, sha: String
        let read: [JSONValue], removed: [JSONValue], notRead: [JSONValue]
    }

    static func fixture(file: String = #filePath) throws -> Fixture {
        let url = Bundle(for: KeysBundleToken.self).url(forResource: "config_keys", withExtension: "json")
            ?? URL(fileURLWithPath: file).deletingLastPathComponent().appendingPathComponent("Fixtures/config_keys.json")
        let j = try JSONValue.parse(Data(contentsOf: url))
        return Fixture(labVersion: j["labVersion"].string ?? "", sha: j["configSha256"].string ?? "",
                       read: j["read"].array ?? [], removed: j["removed"].array ?? [], notRead: j["notRead"].array ?? [])
    }

    /// `a.b.<x>.c` / `a.*.c`: a placeholder matches when any child has the rest of the path.
    static func present(_ node: JSONValue, _ parts: ArraySlice<String>) -> Bool {
        guard let head = parts.first else { return true }
        guard case .object(let o) = node else { return false }
        if head.hasPrefix("<") || head == "*" { return o.keys.contains { k in o[k].map { present($0, parts.dropFirst()) } ?? false } }
        guard let child = o[head] else { return false }
        return present(child, parts.dropFirst())
    }

    static func present(_ root: JSONValue, _ path: String) -> Bool {
        present(root, path.split(separator: ".").map(String.init)[...])
    }

    @Test("The fixture is the audit of the bundled config")
    func fixtureMatchesBundle() throws {
        let f = try Self.fixture(), c = try DeviceConfig.bundled()
        #expect(f.labVersion == c.labVersion && f.sha == c.sha256)
        #expect(f.read.count > 800)
    }

    @Test("Every key the engine reads is in the bundled config, or its row says why not")
    func readKeysArePresent() throws {
        let f = try Self.fixture(), root = try DeviceConfig.bundled().raw
        var missing: [String] = [], stale: [String] = []
        for row in f.read {
            guard let path = row["path"].string else { continue }
            let here = Self.present(root, path)
            let absent = row["absent"].string
            if !here, absent == nil { missing.append("\(path) (Swift default \(row["swiftDefault"].string ?? "?"), \(row["site"].string ?? "?"))") }
            // a reason on a key that is there is stale
            if here, absent != nil { stale.append(path) }
        }
        #expect(missing.isEmpty, "\(missing.count) keys read by Swift are missing from \(DeviceConfig.bundledName):\n\(missing.joined(separator: "\n"))")
        #expect(stale.isEmpty, "rows marked absent that the config has: \(stale)")
    }

    @Test("A1.3 is done: no row is pending, the *Frames keys are removed and the *S keys are read")
    func frameRatesRulesDone() throws {
        let f = try Self.fixture(), root = try DeviceConfig.bundled().raw
        #expect(f.read.allSatisfy { $0["pending"].string == nil }, "pending rows remain")
        let readPaths = Set(f.read.compactMap { $0["path"].string })
        for key in ["perception.refFrameS", "roles.confirmS", "blocked.confirmS", "blocked.obstacle.minWidthS",
                    "motion.cut.confirmS", "motion.robust.confirmS", "motion.robust.missResetS", "motion.robust.fitSpanS",
                    "roles.nearHold.goneS", "source.imageNetS", "distance.initialAnchorS", "distance.initialAnchorMinS",
                    "tones.streakS", "tones.kindHoldS", "worldTracks.missDropS"] {
            #expect(readPaths.contains("collision.\(key)"), "\(key) is not read")
            #expect(Self.present(root, "collision.\(key)"), "\(key) is not in the config")
        }
        let removedPaths = Set(f.removed.compactMap { $0["path"].string })
        for key in ["roles.confirmFrames", "blocked.confirmFrames", "blocked.obstacle.minWidthFrames", "motion.cut.confirmFrames",
                    "motion.robust.confirmFrames", "roles.nearHold.goneFrames", "worldTracks.missDropFrames",
                    "source.imageNetFrames", "distance.initialAnchorFrames", "distance.initialAnchorMinFrames"] {
            #expect(removedPaths.contains("collision.\(key)"), "\(key) is not listed as removed")
        }
    }

    @Test("The keys the Lab deleted are not in the config, and Swift no longer lists them as read")
    func removedKeys() throws {
        let f = try Self.fixture(), root = try DeviceConfig.bundled().raw
        #expect(f.removed.count >= 20)
        let readPaths = Set(f.read.compactMap { $0["path"].string })
        for row in f.removed {
            guard let path = row["path"].string else { continue }
            #expect(!Self.present(root, path), "\(path) is in the config again")
            #expect(!readPaths.contains(path), "\(path) is both removed and read")
        }
    }

    @Test("Keys in the config that Swift does not read, with the reason")
    func notReadKeys() throws {
        let f = try Self.fixture(), root = try DeviceConfig.bundled().raw
        for row in f.notRead {
            guard let path = row["path"].string else { continue }
            #expect(Self.present(root, path), "\(path)")
            #expect(row["reason"].string?.isEmpty == false, "\(path) needs a reason")
        }
        // the Lab's causal setup is what the live runner is
        #expect(root["collision"]["ego"]["setup"].string == "causal")
    }

    @Test("The new config switches the settings, traffic and pose source")
    func switchedReads() throws {
        let c = try DeviceConfig.bundled()
        // defaultCamera (settings.mount follows the Lab's label)
        let s = resolveSettings(c.collision, mount: "head", hfovDeg: 65)
        #expect(s.mount == "chest" && s.cameraHeightM == 1.3 && s.horizonDefault == 0.45)
        // traffic.mode "on" enables the traffic surfaces on the phone (and "all" / "mobile" still do)
        for (mode, on) in [("on", true), ("all", true), ("mobile", true), ("off", false)] {
            #expect(Traffic.enabled(jobj([("mode", .string(mode))]), phone: true) == on, "\(mode)")
        }
        #expect(c.collision["ego"]["poseSource"].string == "auto")
    }
}
