//
//  ToneRenderer.swift
//  HackEye
//
//  HKA26.2 X7: the tones of the events list as audio samples, with the Lab player's rules
//  (`RnD/lab/static/js/features/audio/audio.js` `playTone` / `_tonePart`): the sound profile sets pitch and duration per
//  kind (a continuous collision chunk keeps its length), `count` sines (1...4) `max(0.03, duration) + gapSeconds` apart,
//  peak `gain` (0.5 by default), linear attack / release ramps of `attackSeconds` (5 ms by default, at most half the
//  tone), and an equal-power stereo pan (WebAudio `StereoPannerNode` for a mono source).
//

import Foundation

/// One tone event, ready to play.
public nonisolated struct ToneSpec: Sendable, Equatable {
    public var t: Double
    public var kind: String
    public var frequencyHz: Double
    public var durationSeconds: Double
    public var gain: Double
    public var pan: Double
    public var count: Int
    public var gapSeconds: Double
    public var attackSeconds: Double

    static let peakGain = 0.5
    static let edgeS = 0.005

    /// The spec of a `tone` event, the profile (`Tones.resolveSounds(...).kinds`) overriding pitch and duration.
    public init(event e: JSONValue, kinds: JSONValue) {
        t = e["t"].double ?? 0
        kind = e["kind"].string ?? "collision-center"
        var freq = e["frequencyHz"].double ?? 880
        var dur = e["durationSeconds"].double ?? 0.08
        let prof = kinds[kind]
        if let p = prof["pitchHz"].double, p != 0 { freq = p }
        if let d = prof["durationMs"].double, d != 0, !(e["continuous"].bool ?? false) { dur = d / 1000.0 }
        frequencyHz = freq
        durationSeconds = max(0.03, dur)
        gain = min(1, max(0, e["gain"].double ?? Self.peakGain))
        pan = min(1, max(-1, e["pan"].double ?? 0))
        let chirp = e["chirp"]
        count = max(1, min(4, chirp["count"].int ?? 1))
        gapSeconds = chirp["gapSeconds"].double ?? 0
        attackSeconds = chirp["attackSeconds"].double ?? Self.edgeS
    }

    /// Seconds from the start of one part to the next.
    public var step: Double { durationSeconds + gapSeconds }
    /// The whole sound: `count` parts.
    public var lengthSeconds: Double { Double(count - 1) * step + durationSeconds }

    /// (left, right) channel gains of the equal-power pan.
    public var panGains: (Double, Double) {
        let x = (pan + 1) / 2
        return (cos(x * .pi / 2), sin(x * .pi / 2))
    }
}

public nonisolated enum ToneRenderer {
    /// The envelope of one part at `s` seconds from its start: linear ramp up, hold, linear ramp down.
    static func envelope(_ s: Double, _ dur: Double, _ ramp: Double, _ peak: Double) -> Double {
        guard s >= 0, s < dur else { return 0 }
        if ramp <= 0 { return peak }
        if s < ramp { return peak * s / ramp }
        if s > dur - ramp { return peak * (dur - s) / ramp }
        return peak
    }

    /// Interleaved-free stereo samples of the whole tone (all its parts), at `sampleRate`.
    public static func render(_ spec: ToneSpec, sampleRate: Double) -> (left: [Float], right: [Float]) {
        let n = Int((spec.lengthSeconds * sampleRate).rounded(.up))
        var left = [Float](repeating: 0, count: n), right = left
        let (gl, gr) = spec.panGains
        let ramp = min(spec.attackSeconds, spec.durationSeconds / 2)
        for k in 0..<spec.count {
            let t0 = Double(k) * spec.step
            let i0 = Int((t0 * sampleRate).rounded()), m = Int((spec.durationSeconds * sampleRate).rounded(.up))
            for j in 0..<m where i0 + j < n {
                let s = Double(j) / sampleRate
                let v = sin(2 * .pi * spec.frequencyHz * s) * envelope(s, spec.durationSeconds, ramp, spec.gain)
                left[i0 + j] += Float(v * gl)
                right[i0 + j] += Float(v * gr)
            }
        }
        return (left, right)
    }
}
