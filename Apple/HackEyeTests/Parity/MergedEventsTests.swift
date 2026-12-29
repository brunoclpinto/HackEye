//
//  MergedEventsTests.swift
//  HackEyeTests
//
//  HKA26.3 A1.4: a `noCut` continuation merged into an emitted phrase is exported as `unspoken` (the text is what was
//  handed to the speech queue), as the Lab's `speech.noCut.unspoken` (policy.py `_mark_unspoken`, stages.py
//  `export_spoken`). Nothing changes in what is spoken.
//

import Foundation
import Testing
@testable import HackEye

@Suite("Merged events shape (A1.4)")
struct MergedEventsTests {
    static func policy(unspoken: Bool) throws -> SpeechPolicy {
        var cfg = try DeviceConfig.bundled().collision
        cfg["speech"]["noCut"]["unspoken"] = .bool(unspoken)
        return SpeechPolicy(cfg)
    }

    @Test("A merge keeps the emitted text, joins the appended phrases in unspoken, and sets merged")
    func mergeShape() throws {
        let p = try Self.policy(unspoken: true)
        let ev = SpeechEvent()
        ev["text"] = .string("pole ahead")
        // the policy's two merge sites: mark, then append to the text in place (the timing state reads the full text)
        p.markUnspoken(ev, "car left")
        ev["text"] = .string("\(ev.text), car left")
        p.markUnspoken(ev, "step down")
        ev["text"] = .string("\(ev.text), step down")
        #expect(ev.text == "pole ahead, car left, step down")
        SpeechPolicy.exportSpoken([ev])
        #expect(ev.text == "pole ahead")
        #expect(ev["unspoken"]?.string == "car left, step down")
        #expect(ev["merged"] == .bool(true))
        #expect(ev["spokenText"] == nil)
    }

    @Test("With speech.noCut.unspoken off the merge is the old one (text carries the continuation)")
    func off() throws {
        let p = try Self.policy(unspoken: false)
        let ev = SpeechEvent()
        ev["text"] = .string("pole ahead")
        p.markUnspoken(ev, "car left")
        ev["text"] = .string("\(ev.text), car left")
        SpeechPolicy.exportSpoken([ev])
        #expect(ev.text == "pole ahead, car left")
        #expect(ev["unspoken"] == nil && ev["spokenText"] == nil)
    }

    @Test("Replayed cases export no spokenText, and every merged speech event has unspoken", arguments: S2SceneTests.cases)
    func replayedCases(_ name: String) throws {
        let s = Pipeline().run(try GoldenCase(name).inputs)
        let speech = (s.eventsDoc["events"].array ?? []).filter { $0["type"].string == "speech" }
        for e in speech {
            #expect(e["spokenText"].isNull)
            if e["merged"].bool == true { #expect(e["unspoken"].string?.isEmpty == false, "\(name): \(e["text"].string ?? "")") }
            else { #expect(e["unspoken"].isNull) }
        }
    }
}
