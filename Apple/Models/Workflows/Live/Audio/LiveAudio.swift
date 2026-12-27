//
//  LiveAudio.swift
//  HackEye
//
//  HKA26.2 X7: what the live engine's events sound like.
//  * Speech: `AVSpeechSynthesizer` (assistive settings preferred, the best voice of the system language), driven by
//    `SpeechQueue` (the Lab player's priority / interruption / late-drop rules); the profile's `speechRate` scales the
//    default rate; "curb" is pronounced "kerb" as in the Lab.
//  * Tones: one `AVAudioSourceNode` mixing the `ToneRenderer` buffers, started on the sample clock.
//  * Session: category playback, mixing with others; others are ducked while a phrase is spoken.
//  `onSpoken` / `onPlayed` report when a phrase / tone really started (`spokenT` / `playedT` of the live sidecar), or
//  that it was skipped.
//

import AVFoundation
import Foundation
import os

public nonisolated final class LiveAudio: NSObject, AVSpeechSynthesizerDelegate, @unchecked Sendable {
    /// (the event, when it was heard on the host clock, or nil + reason when skipped).
    public var onSpoken: (@Sendable (SpeechQueue.Entry, Double?, String?) -> Void)?
    public var onPlayed: (@Sendable (ToneSpec, Double) -> Void)?
    /// The host clock in event seconds (the live pipeline's frame time base).
    public var clock: @Sendable () -> Double = { CFAbsoluteTimeGetCurrent() }

    private let engine = AVAudioEngine()
    private var source: AVAudioSourceNode?
    private let synth = AVSpeechSynthesizer()
    private let lock = OSAllocatedUnfairLock(initialState: Voices())
    private var queue = SpeechQueue()
    private let q = DispatchQueue(label: "hackeye.live-audio")
    private var utterances: [ObjectIdentifier: SpeechQueue.Entry] = [:]
    private var sampleRate = 48_000.0
    public var speechRate = 1.0
    public var kinds: JSONValue = .null

    struct Voice { var left: [Float]; var right: [Float]; var start: Int64; var pos = 0 }
    struct Voices { var list: [Voice] = []; var frame: Int64 = 0 }

    static let pronunciations = [("curb", "kerb"), ("Curb", "Kerb")]

    override public init() {
        super.init()
        synth.delegate = self
    }

    // MARK: session + engine

    public func start() throws {
        try configureSession(duck: false)
        let out = engine.outputNode.inputFormat(forBus: 0)
        sampleRate = out.sampleRate > 0 ? out.sampleRate : 48_000
        guard let fmt = AVAudioFormat(standardFormatWithSampleRate: sampleRate, channels: 2) else { return }
        let lock = self.lock
        let node = AVAudioSourceNode(format: fmt) { _, _, frameCount, abl -> OSStatus in
            let buffers = UnsafeMutableAudioBufferListPointer(abl)
            let n = Int(frameCount)
            guard buffers.count >= 2, let l = buffers[0].mData?.assumingMemoryBound(to: Float.self),
                  let r = buffers[1].mData?.assumingMemoryBound(to: Float.self) else { return noErr }
            for i in 0..<n { l[i] = 0; r[i] = 0 }
            lock.withLock { v in
                let f0 = v.frame
                for k in v.list.indices {
                    let skip = max(0, Int(v.list[k].start - f0))
                    guard skip < n else { continue }
                    var p = v.list[k].pos
                    for i in skip..<n where p < v.list[k].left.count {
                        l[i] += v.list[k].left[p]; r[i] += v.list[k].right[p]; p += 1
                    }
                    v.list[k].pos = p
                }
                v.list.removeAll { $0.pos >= $0.left.count }
                v.frame += Int64(n)
            }
            return noErr
        }
        source = node
        engine.attach(node)
        engine.connect(node, to: engine.mainMixerNode, format: fmt)
        try engine.start()
    }

    public func stop() {
        engine.stop()
        synth.stopSpeaking(at: .immediate)
        try? AVAudioSession.sharedInstance().setActive(false, options: .notifyOthersOnDeactivation)
    }

    private func configureSession(duck: Bool) throws {
        let s = AVAudioSession.sharedInstance()
        try s.setCategory(.playback, mode: .spokenAudio, options: duck ? [.mixWithOthers, .duckOthers] : [.mixWithOthers])
        try s.setActive(true)
    }

    // MARK: tones

    /// Plays a `tone` event of the events list now (late tones are played at once, as the Lab's scheduler does).
    public func play(tone event: JSONValue) {
        let spec = ToneSpec(event: event, kinds: kinds)
        let buf = ToneRenderer.render(spec, sampleRate: sampleRate)
        lock.withLock { v in v.list.append(Voice(left: buf.left, right: buf.right, start: v.frame)) }
        onPlayed?(spec, clock())
    }

    // MARK: speech

    /// A `speech` event of the events list whose time has come.
    public func speak(event e: JSONValue) {
        guard let text = e["text"].string, !text.isEmpty else { return }
        let entry = SpeechQueue.Entry(t: e["t"].double ?? clock(), role: e["role"].string ?? "context", text: text,
                                      trackId: e["trackId"].int)
        q.async { [self] in
            let dropped0 = queue.dropped.count
            let action = queue.submit(entry, now: clock())
            reportDropped(from: dropped0)
            perform(action)
        }
    }

    /// Every tick: phrases that waited too long are dropped.
    public func housekeeping() {
        q.async { [self] in
            let d0 = queue.dropped.count
            queue.housekeeping(now: clock())
            reportDropped(from: d0)
        }
    }

    private func reportDropped(from k: Int) {
        for e in queue.dropped.dropFirst(k) { onSpoken?(e, nil, "late") }
    }

    private func perform(_ action: SpeechQueue.Action) {
        switch action {
        case .none: return
        case .interrupt(let e):
            synth.stopSpeaking(at: .immediate)
            utter(e)
        case .speak(let e):
            utter(e)
        }
    }

    private func utter(_ e: SpeechQueue.Entry) {
        var text = e.text
        for (a, b) in Self.pronunciations { text = text.replacingOccurrences(of: "\\b\(a)\\b", with: b, options: .regularExpression) }
        let u = AVSpeechUtterance(string: text)
        u.prefersAssistiveTechnologySettings = true
        u.voice = Self.voice
        let lo = AVSpeechUtteranceMinimumSpeechRate, hi = AVSpeechUtteranceMaximumSpeechRate
        u.rate = min(hi, max(lo, AVSpeechUtteranceDefaultSpeechRate * Float(min(2, max(0.5, speechRate)))))
        utterances[ObjectIdentifier(u)] = e
        try? configureSession(duck: true)
        synth.speak(u)
    }

    private static let voice: AVSpeechSynthesisVoice? = {
        let lang = AVSpeechSynthesisVoice.currentLanguageCode()
        let vs = AVSpeechSynthesisVoice.speechVoices().filter { $0.language == lang }
        return vs.first { $0.quality == .premium } ?? vs.first { $0.quality == .enhanced } ?? vs.first
            ?? AVSpeechSynthesisVoice(language: lang)
    }()

    public func speechSynthesizer(_ s: AVSpeechSynthesizer, didStart u: AVSpeechUtterance) {
        let id = ObjectIdentifier(u)
        q.async { [self] in
            guard let e = utterances[id], queue.current == e else { return }
            queue.didStart()
            onSpoken?(e, clock(), nil)
        }
    }

    public func speechSynthesizer(_ s: AVSpeechSynthesizer, didFinish u: AVSpeechUtterance) { finished(u) }
    public func speechSynthesizer(_ s: AVSpeechSynthesizer, didCancel u: AVSpeechUtterance) { finished(u) }

    private func finished(_ u: AVSpeechUtterance) {
        let id = ObjectIdentifier(u)
        q.async { [self] in
            let e = utterances.removeValue(forKey: id)
            guard let e, queue.current == e else { return }  // a cut phrase: the interrupting one is current already
            try? configureSession(duck: false)
            let d0 = queue.dropped.count
            let action = queue.didFinish(now: clock())
            reportDropped(from: d0)
            perform(action)
        }
    }
}
