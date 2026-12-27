//
//  LiveAudioTests.swift
//  HackEyeTests
//
//  HKA26.2 X7: tone buffer generation (frequency, length, pan, chirp, the profile override) and the speech queue's
//  priority / interruption / late-drop rules (the Lab player, audio.js).
//

import Foundation
import Testing
@testable import HackEye

@Suite("Live audio")
struct LiveAudioTests {
    static func ev(_ s: String) -> JSONValue { (try? JSONValue.parse(Data(s.utf8))) ?? .null }
    static let kinds = ev(#"{"collision-center": {"pitchHz": 880, "durationMs": 80, "intervalS": 0.5}, "proximity": {"pitchHz": 440, "durationMs": 120, "intervalS": 1.2}}"#)

    /// Upward zero crossings per second of a channel.
    static func frequency(_ x: [Float], _ sr: Double) -> Double {
        var n = 0, first = -1, last = -1
        for i in 1..<x.count where x[i - 1] <= 0 && x[i] > 0 {
            if first < 0 { first = i }
            last = i; n += 1
        }
        return n > 1 ? Double(n - 1) * sr / Double(last - first) : 0
    }

    @Test("A collision beep: profile pitch / duration, length, peak and centre pan")
    func collisionBeep() {
        let e = Self.ev(#"{"t": 1.0, "type": "tone", "kind": "collision-center", "frequencyHz": 600.0, "durationSeconds": 0.2, "pan": 0.0}"#)
        let spec = ToneSpec(event: e, kinds: Self.kinds)
        #expect(spec.frequencyHz == 880 && spec.durationSeconds == 0.08 && spec.count == 1 && spec.gain == 0.5)
        let sr = 48_000.0
        let (l, r) = ToneRenderer.render(spec, sampleRate: sr)
        #expect(l.count == Int((0.08 * sr).rounded(.up)))
        #expect(abs(Self.frequency(l, sr) - 880) < 5)
        #expect(l == r)
        let peak = l.map { abs($0) }.max() ?? 0
        #expect(abs(Double(peak) - 0.5 * cos(.pi / 4)) < 0.01)
        #expect(l.first == 0 && abs(l.last ?? 1) < 0.02)  // the 5 ms ramps
    }

    @Test("A continuous chunk keeps its own length")
    func continuousChunk() {
        let e = Self.ev(#"{"t": 1.0, "type": "tone", "kind": "collision-center", "durationSeconds": 0.25, "continuous": true}"#)
        #expect(ToneSpec(event: e, kinds: Self.kinds).durationSeconds == 0.25)
    }

    @Test("Pan is equal power: hard right is silent on the left")
    func pan() {
        let e = Self.ev(#"{"t": 0, "kind": "collision-right", "frequencyHz": 1100.0, "durationSeconds": 0.08, "pan": 1.0}"#)
        let (l, r) = ToneRenderer.render(ToneSpec(event: e, kinds: .null), sampleRate: 44_100)
        #expect(l.allSatisfy { abs($0) < 1e-6 })
        #expect((r.map { abs($0) }.max() ?? 0) > 0.45)
        let half = ToneSpec(event: Self.ev(#"{"pan": -0.5}"#), kinds: .null).panGains
        #expect(abs(half.0 * half.0 + half.1 * half.1 - 1) < 1e-12 && half.0 > half.1)
    }

    @Test("The proximity chirp: two soft sines a gap apart")
    func chirp() {
        let e = Self.ev(#"{"t": 0, "kind": "proximity", "frequencyHz": 440.0, "durationSeconds": 0.12, "gain": 0.25, "chirp": {"count": 2, "gapSeconds": 0.1, "attackSeconds": 0.04}}"#)
        let spec = ToneSpec(event: e, kinds: Self.kinds)
        let sr = 10_000.0
        let (l, _) = ToneRenderer.render(spec, sampleRate: sr)
        #expect(abs(spec.lengthSeconds - 0.34) < 1e-9)
        #expect(l.count == 3400)
        // silence in the gap, sound in both parts
        #expect(l[1250..<2150].allSatisfy { abs($0) < 1e-6 })
        #expect((l[0..<1200].map { abs($0) }.max() ?? 0) > 0.15)
        #expect((l[2200..<3400].map { abs($0) }.max() ?? 0) > 0.15)
        #expect(abs(Self.frequency(Array(l[0..<1200]), sr) - 440) < 10)
    }

    @Test("Speech queue: a higher priority interrupts, an equal one waits, a late one is dropped")
    func speechQueue() {
        var q = SpeechQueue()
        let ctx = SpeechQueue.Entry(t: 10.0, role: "context", text: "building at 2 in 5")
        #expect(q.submit(ctx, now: 10.0) == .speak(ctx))
        q.didStart()
        let danger = SpeechQueue.Entry(t: 10.2, role: "danger", text: "pole at 12 in 3")
        #expect(q.submit(danger, now: 10.2) == .interrupt(danger))
        #expect(q.waiting.isEmpty)  // the context phrase was heard: it does not come back
        let feature = SpeechQueue.Entry(t: 10.3, role: "feature", text: "curb at 12 in 4")
        #expect(q.submit(feature, now: 10.3) == .none)
        let surface = SpeechQueue.Entry(t: 10.4, role: "surface", text: "crosswalk")
        #expect(q.submit(surface, now: 10.4) == .none)
        #expect(q.waiting.map(\.role) == ["feature", "surface"])
        // the danger ends 1.2 s after the feature's time: the feature is late (> 1 s), the surface is not
        #expect(q.didFinish(now: 11.35) == .speak(surface))
        #expect(q.dropped == [feature])
    }

    @Test("A cut phrase that was never heard goes back to the queue")
    func cutBeforeStart() {
        var q = SpeechQueue()
        let feature = SpeechQueue.Entry(t: 5.0, role: "feature", text: "crosswalk at 12 in 6")
        _ = q.submit(feature, now: 5.0)
        let final = SpeechQueue.Entry(t: 5.1, role: "final", text: "person at 12 in 1")
        #expect(q.submit(final, now: 5.1) == .interrupt(final))
        #expect(q.waiting == [feature])
        #expect(q.didFinish(now: 5.8) == .speak(feature))
    }
}
