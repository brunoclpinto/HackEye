//
//  Tones.swift
//  HackEye
//
//  engine/sounds/tones.py (HKA26.2 S6): the notification sounds: parking-sensor collision beeps (left / center /
//  right), the soft proximity chirp, the crosswalk tones, and the beeps episodes the events list shows.
//

import Foundation

public nonisolated enum Tones {
    static let sideWord = ["collision-left": "left", "collision-center": "center", "collision-right": "right"]

    // py: engine/sounds/tones.py:collision_kind
    public static func collisionKind(_ quarter: Int, _ centerQuarters: Int = 1) -> String {
        abs(quarter) <= centerQuarters ? "collision-center" : quarter < 0 ? "collision-left" : "collision-right"
    }

    private static func num(_ v: JSONValue) -> Double? {
        guard case .number = v, let d = v.double, d.isFinite else { return nil }
        return d
    }

    /// The Lab-wide sound profile: `tones.sounds` overridden by `profile`, clamped to `tones.soundRanges`.
    // py: engine/sounds/tones.py:resolve_sounds
    public static func resolveSounds(_ tones: JSONValue, _ profile: JSONValue) -> (kinds: JSONValue, speechRate: Double) {
        let rng = tones["soundRanges"]
        var kinds = tones["sounds"]
        for (k, ent) in profile.section("kinds").items ?? [] {
            guard kinds[k] != .null, case .object = ent else { continue }
            for f in ["pitchHz", "durationMs", "intervalS"] {
                if let v = num(ent[f]), kinds[k][f] != .null {
                    let lo = rng[f][0].double ?? -Double.infinity, hi = rng[f][1].double ?? Double.infinity
                    kinds[k][f] = jnum(max(lo, min(hi, v)))
                }
            }
        }
        var rate = tones["speechRate"].double ?? 1.0
        if let r = num(profile["speechRate"]) {
            rate = max(rng["speechRate"][0].double ?? 0, min(rng["speechRate"][1].double ?? 1e9, r))
        }
        return (kinds, rate)
    }

    public static func speechRate(_ tones: JSONValue, _ profile: JSONValue) -> Double { resolveSounds(tones, profile).speechRate }

    /// Beep interval in seconds, linearly interpolated by steps, clamped to the table ends.
    // py: engine/sounds/tones.py:tone_interval
    public static func toneInterval(_ steps: Double, _ bySteps: JSONValue) -> Double {
        let rows = (bySteps.array ?? []).map { ($0[0].double ?? 0, $0[1].double ?? 0) }.stableSorted { $0.0 < $1.0 }
        return NP.interp([steps], rows.map(\.0), rows.map(\.1))[0]
    }

    typealias Mark = (t: Double, tEnd: Double, item: Item, kind: String)

    /// (tone events, beeps-episode events).
    // py: engine/sounds/tones.py:tone_events
    public static func toneEvents(_ frameCollision: [(Item?, Set<Int>)], _ times: [Double], _ tones: JSONValue,
                                  _ frameProximity: [(Item?, Set<Int>)], _ crosswalk: [(Double, String)],
                                  _ sounds: JSONValue) -> ([SpeechEvent], [SpeechEvent]) {
        let kinds = sounds
        let lastDt = times.count > 1 ? NP.median(NP.diff(times)) : 1.0
        let holdS = tones["holdSeconds"].double ?? 0.5
        let gapS = tones["episodeGapSeconds"].double ?? 1.5
        let bySteps = tones["bySteps"]
        let refInterval = toneInterval(tones["maxSteps"].double ?? 5, bySteps)
        let centerQ = tones["centerQuarters"].int ?? 1
        let prox = tones.section("proximity")
        let chirp = prox.section("chirp")
        let nChirp = chirp["count"].int ?? 2
        let chirpGap = chirp["gapSeconds"].double ?? 0.1

        func stream(_ frames: [(Item?, Set<Int>)], _ name: String) -> ([SpeechEvent], [Mark], [(Double, Double)]) {
            let soft = name == "proximity"
            let chunk = tones["continuousChunkSeconds"].double ?? 0.25
            let contSteps = tones["continuousSteps"].double ?? 1.5
            var events: [SpeechEvent] = [], marks: [Mark] = [], active: [(Double, Double)] = []
            var nextDue = -Double.infinity, lastBeep = -Double.infinity
            var held: (Item, Double)?
            // v26.6.11 (`tones.kindHoldS`): the sector (pitch / kind) of the same driving track changes only after the new
            // sector held for this long: a frame that crosses a sector line is a chance per frame (the Swift default
            // follows the config; the Lab code default is 0)
            let kindHold = tones["kindHoldS"].double ?? 0.3
            var kindCur: String?, kindTrk: Int?, cand: String?
            var candT0 = 0.0
            for (i, fr) in frames.enumerated() {
                var top = fr.0
                let present = fr.1
                let t0 = times[i]
                let t1 = i + 1 < times.count ? times[i + 1] : t0 + lastDt
                if let tp = top {
                    held = (tp, t0)
                } else if let h = held, !present.contains(h.0.trackId), t0 - h.1 <= holdS {
                    top = h.0
                } else {
                    held = nil
                    kindCur = nil
                    continue
                }
                let it = top!
                active.append((t0, t1))
                var kind = "proximity"
                if !soft {
                    let rawKind = collisionKind(it.clockQ, centerQ)
                    if kindCur == nil || it.trackId != kindTrk {
                        kindCur = rawKind; cand = nil
                    } else if rawKind == kindCur {
                        cand = nil
                    } else {
                        if cand != rawKind { cand = rawKind; candT0 = t0 }
                        if t0 - candT0 >= kindHold - 1e-9 { kindCur = rawKind; cand = nil }
                    }
                    kindTrk = it.trackId
                    kind = kindCur ?? rawKind
                }
                let snd = kinds[kind]
                let freq = snd["pitchHz"].double ?? 0, dur = (snd["durationMs"].double ?? 0) / 1000.0
                let interval: Double, length: Double
                if soft {
                    interval = snd["intervalS"].double ?? 0
                    length = Double(nChirp) * dur + Double(nChirp - 1) * chirpGap
                } else {
                    let continuous = it.steps <= contSteps
                    interval = continuous ? chunk : toneInterval(it.steps, bySteps) * (snd["intervalS"].double ?? 0) / refInterval
                    length = continuous ? chunk : dur
                }
                var due = max(t0, min(nextDue, lastBeep + interval))
                while due < t1 - 1e-9 {
                    let ev = SpeechEvent()
                    ev["t"] = jnum(pyRound(due, 4))
                    ev["type"] = .string("tone")
                    ev["kind"] = .string(kind)
                    ev["role"] = .string("danger")
                    ev["trackId"] = jint(it.trackId)
                    ev["urgency"] = .string(it.urgency)
                    ev["pan"] = jnum(pyRound(it.pan, 4))
                    ev["frequencyHz"] = jnum(pyRound(freq, 1))
                    ev["durationSeconds"] = jnum(pyRound(soft ? dur : length, 4))
                    if !soft && it.steps <= contSteps { ev["continuous"] = .bool(true) }
                    if soft {
                        ev["gain"] = jnum(prox["gain"].double ?? 0.25)
                        ev["chirp"] = jobj([("count", jint(nChirp)), ("gapSeconds", jnum(chirpGap)),
                                            ("attackSeconds", jnum(chirp["attackSeconds"].double ?? 0.03))])
                    }
                    events.append(ev)
                    marks.append((due, due + length, it, kind))
                    lastBeep = due
                    due += interval
                }
                nextDue = due
            }
            return (events, marks, active)
        }

        let (events, marks, busy) = stream(frameCollision, "collision")
        var softEvents: [SpeechEvent] = [], softMarks: [Mark] = []
        if !frameProximity.isEmpty && prox.truthy {
            let (se, sm, _) = stream(frameProximity, "proximity")
            for k in se.indices {
                let et = se[k]["t"]?.double ?? 0
                if !busy.contains(where: { $0.0 - 1e-9 <= et && et < $0.1 + 1e-9 }) {
                    softEvents.append(se[k]); softMarks.append(sm[k])
                }
            }
        }
        var episodes: [SpeechEvent] = []
        let (cwEvents, cwEpisodes) = crosswalkTones(crosswalk, tones.section("crosswalk"), marks + softMarks, kinds)

        func build(_ ms: [Mark]) {
            var cur: [Mark] = []
            func flush() {
                guard !cur.isEmpty else { return }
                var nearest = cur[0].item
                for m in cur.dropFirst() where m.item.steps < nearest.steps { nearest = m.item }
                let first = cur[0].item
                let kind = cur[0].kind
                let lo = max(1, Int(nearest.steps.rounded(.toNearestOrEven))), hi = max(1, Int(first.steps.rounded(.toNearestOrEven)))
                let stepsTxt = hi != lo ? "\(hi)→\(lo) steps" : "\(lo) steps"
                let head = kind == "proximity" ? "soft" : "beeps · \(sideWord[kind] ?? "")"
                let ev = SpeechEvent()
                ev["t"] = jnum(pyRound(cur[0].t, 4))
                ev["tEnd"] = jnum(pyRound(cur.last!.tEnd, 4))
                ev["type"] = .string("beeps")
                ev["kind"] = .string(kind)
                ev["role"] = .string("danger")
                ev["trackId"] = jint(nearest.trackId)
                ev["label"] = .string(nearest.label)
                ev["clock"] = jint(nearest.clock)
                ev["clockText"] = .string(nearest.clockText)
                ev["minSteps"] = jnum(pyRound(nearest.steps, 1))
                ev["urgency"] = .string(nearest.urgency)
                ev["text"] = .string("\(head) · \(nearest.label) at \(nearest.clockText) · \(stepsTxt)")
                episodes.append(ev)
            }
            for m in ms {
                if let last = cur.last, m.item.trackId != last.item.trackId || m.kind != last.kind || m.t - last.tEnd >= gapS {
                    flush()
                    cur = []
                }
                cur.append(m)
            }
            flush()
        }
        build(marks)
        build(softMarks)
        episodes.append(contentsOf: cwEpisodes)
        episodes = episodes.stableSorted { ($0["t"]?.double ?? 0) < ($1["t"]?.double ?? 0) }
        return (events + softEvents + cwEvents, episodes)
    }

    // py: engine/sounds/tones.py:crosswalk_tones
    static func crosswalkTones(_ marks: [(Double, String)], _ cfg: JSONValue, _ other: [Mark],
                               _ kinds: JSONValue) -> ([SpeechEvent], [SpeechEvent]) {
        guard !marks.isEmpty, cfg.truthy else { return ([], []) }
        let busy = other.map { ($0.t, $0.tEnd) }.sorted { $0.0 != $1.0 ? $0.0 < $1.0 : $0.1 < $1.1 }
        let maxOff = cfg["maxOffsetSeconds"].double ?? 0.3
        var events: [SpeechEvent] = [], episodes: [SpeechEvent] = []
        for (t, what) in marks {
            let kind = what == "enter" ? "crosswalk-in" : "crosswalk-out"
            let c = cfg[what == "enter" ? "in" : "out"], snd = kinds[kind]
            let count = c["count"].int ?? 1
            let dur = (snd["durationMs"].double ?? 0) / 1000.0
            let gap = count > 1 ? (snd["intervalS"].double ?? 0.0) : 0.0
            let length = Double(count) * dur + Double(count - 1) * gap
            var start = t
            for (a, b) in busy where a < start + length + 1e-9 && b > start - 1e-9 { start = min(b + 0.02, t + maxOff) }
            let ev = SpeechEvent()
            ev["t"] = jnum(pyRound(start, 4))
            ev["type"] = .string("tone")
            ev["kind"] = .string(kind)
            ev["role"] = .string("feature")
            ev["urgency"] = .string("none")
            ev["pan"] = jnum(0.0)
            ev["frequencyHz"] = jnum(pyRound(snd["pitchHz"].double ?? 0, 1))
            ev["durationSeconds"] = jnum(pyRound(dur, 4))
            ev["gain"] = jnum(c["gain"].double ?? 0.5)
            ev["chirp"] = jobj([("count", jint(count)), ("gapSeconds", jnum(gap)),
                                ("attackSeconds", jnum(c["attackSeconds"].double ?? 0.03))])
            events.append(ev)
            let arrow = what == "enter" ? "⇥ crosswalk in" : "⇤ crosswalk out"
            let ep = SpeechEvent()
            ep["t"] = ev["t"]
            ep["tEnd"] = jnum(pyRound(start + length, 4))
            ep["type"] = .string("beeps")
            ep["kind"] = .string(kind)
            ep["role"] = .string("feature")
            ep["urgency"] = .string("none")
            ep["text"] = .string("\(arrow) · \(count == 1 ? "one deep tone" : "two deep tones")")
            episodes.append(ep)
        }
        return (events, episodes)
    }
}
