//
//  ToneTracker.swift
//  HackEye
//
//  v26.4.3: `Tones.toneEvents` incrementally. `Tones.toneEvents` (the whole-run recomputation) stays as the reference;
//  every frame the tracker returns what that function returns for the run so far, bit for bit.
//
//  What a new frame can change in the old output:
//   - Frame i's interval end is `times[i+1]`, known once frame i+1 exists. Only the newest frame uses the provisional
//     `t0 + lastDt` (lastDt = median of every frame interval, so it moves each frame). So frames 0 ... n-2 are final:
//     their state (nextDue, lastBeep, held, kind hold), events, marks and active intervals are checkpointed once, and
//     the newest frame is replayed each call from a copy of the checkpoint with the provisional end.
//   - Soft (proximity) events are dropped while a collision beep is active. A soft event of frame j lies in
//     [times[j], times[j+1] - 1e-9), a collision interval of a later frame starts at times[j+1] or after, so a final
//     soft event is judged by the final collision intervals up to frame j, and only the newest frame's soft events
//     also meet the newest (provisional) collision interval.
//   - Crosswalk tones move out of the way of every beep mark. A mark of a frame not yet final starts at its frame's
//     t0 or later (due >= t0), so a crosswalk mark whose latest possible start + length ends before that t0 is final;
//     the others are recomputed each call over the beep marks inside their window (the marks outside it cannot
//     satisfy the overlap test, which is how the old loop skips them too).
//   - Episodes: a group closes when a later mark breaks it; the open group is kept as a running summary (first item,
//     nearest item, last track, last end) and the newest frame's marks are added to a copy.
//  The times must rise by more than 1e-8 each frame (they do: camera timestamps); if one does not, or the counts of
//  the series disagree, the tracker answers with the reference function itself.
//

import Foundation

nonisolated final class ToneTracker: @unchecked Sendable {
    typealias Mark = Tones.Mark

    /// One episode with the key the workflow dedupes by.
    struct Entry { var ev: SpeechEvent; var key: String }

    /// The key a beeps episode is sent under (`LiveWorkflow.sendBeeps`).
    static func episodeKey(_ e: SpeechEvent) -> String {
        let j = e.json
        return "\(j["t"].double ?? 0)|\(j["kind"].string ?? "")|\(j["trackId"].int ?? -1)"
    }

    // MARK: - Configuration (fixed per run)

    private let tones: JSONValue, kinds: JSONValue
    private let holdS: Double, gapS: Double, bySteps: JSONValue, refInterval: Double, centerQ: Int
    private let prox: JSONValue, chirp: JSONValue, nChirp: Int, chirpGap: Double
    private let chunk: Double, contSteps: Double, kindHold: Double
    private let proxOn: Bool
    private let cwCfg: JSONValue, cwMaxOff: Double

    init(config: JSONValue, sounds: JSONValue) {
        let tones = config["tones"]
        self.tones = tones
        kinds = Tones.resolveSounds(tones, sounds).kinds
        holdS = tones["holdSeconds"].double ?? 0.5
        gapS = tones["episodeGapSeconds"].double ?? 1.5
        bySteps = tones["bySteps"]
        refInterval = Tones.toneInterval(tones["maxSteps"].double ?? 5, bySteps)
        centerQ = tones["centerQuarters"].int ?? 1
        prox = tones.section("proximity")
        chirp = prox.section("chirp")
        nChirp = chirp["count"].int ?? 2
        chirpGap = chirp["gapSeconds"].double ?? 0.1
        chunk = tones["continuousChunkSeconds"].double ?? 0.25
        contSteps = tones["continuousSteps"].double ?? 1.5
        kindHold = tones["kindHoldS"].double ?? 0.3
        proxOn = prox.truthy
        cwCfg = tones.section("crosswalk")
        cwMaxOff = cwCfg["maxOffsetSeconds"].double ?? 0.3
    }

    // MARK: - State

    /// What the frame loop carries from one frame to the next.
    struct LoopState {
        var nextDue = -Double.infinity, lastBeep = -Double.infinity
        var held: (Item, Double)?
        var kindCur: String?, kindTrk: Int?, cand: String?
        var candT0 = 0.0
    }

    /// The open beeps group of a stream.
    struct Group {
        var t: Double
        var first: Item, nearest: Item
        var kind: String
        var lastTrack: Int
        var lastTEnd: Double
    }

    /// One stream's checkpoint.
    struct Stream {
        var loop = LoopState()
        var events: [SpeechEvent] = []
        var evT: [Double] = []
        var markA: [Double] = [], markB: [Double] = []
        var active: [(Double, Double)] = []
        var closed: [Entry] = []
        var open: Group?
    }

    /// What one frame emits.
    struct Emit {
        var events: [SpeechEvent] = []
        var marks: [Mark] = []
        var active: [(Double, Double)] = []
    }

    private var col = Stream(), soft = Stream()
    private var committed = 0
    private var maxLen = 0.0
    // crosswalk
    private var cwFinal = 0
    private var cwEvents: [SpeechEvent] = []
    private var cwClosed: [Entry] = []
    // provisional (the newest frame, and the crosswalk marks not final)
    private var provCol: Emit?, provSoft: Emit?
    private var provCwEvents: [SpeechEvent] = [], provCwEps: [SpeechEvent] = []
    // the frame-interval median
    private var sortedDt: [Double] = []
    private var seenTimes = 0
    private var broken = false
    private var refCache: (n: Int, events: [SpeechEvent], episodes: [SpeechEvent])?
    private var inputs: (col: [(Item?, Set<Int>)], prox: [(Item?, Set<Int>)], times: [Double], cw: [(Double, String)]) = ([], [], [], [])

    // MARK: - Update

    /// Brings the tracker to the run's current frame count.
    func update(_ s: RunState) {
        update(collision: s.frameCollision, proximity: s.frameProximity, times: s.times, cwMarks: s.cwMarks)
    }

    func update(collision: [(Item?, Set<Int>)], proximity: [(Item?, Set<Int>)], times T: [Double], cwMarks: [(Double, String)]) {
        // the arrays are kept only for the reference fallback: holding them would make the caller's next append copy
        defer { inputs = broken ? (collision, proximity, T, cwMarks) : ([], [], [], []) }
        let nF = collision.count
        if nF < committed || nF > T.count || proximity.count != nF { reset(); broken = true }
        if !broken && seenTimes > T.count { reset() }
        // frame intervals, as they arrive
        while seenTimes < T.count {
            if seenTimes >= 1 {
                let d = T[seenTimes] - T[seenTimes - 1]
                if !(d > 1e-8) { broken = true }
                let k = Self.lowerBound(sortedDt, d)
                sortedDt.insert(d, at: k)
            }
            seenTimes += 1
        }
        refCache = nil
        provCol = nil; provSoft = nil
        provCwEvents = []; provCwEps = []
        if broken { return }
        if cwMarks.count < cwFinal { reset(); broken = true; return }

        // the final frames: those with a next frame time
        let target = max(0, min(nF, T.count - 1))
        while committed < target {
            let i = committed
            commit(collision[i], proximity: proximity[i], t0: T[i], t1: T[i + 1])
            committed += 1
        }
        // the crosswalk marks that can no longer move
        let cw = cwMarks
        if committed < T.count {
            let horizon = T[committed]
            while cwFinal < cw.count {
                let (t, what) = cw[cwFinal]
                let length = cwLength(what)
                guard t + cwMaxOff + length + 1e-6 < horizon else { break }
                let (ev, ep, _) = crosswalk(t, what, extra: [])
                cwEvents.append(ev)
                cwClosed.append(Entry(ev: ep, key: Self.episodeKey(ep)))
                cwFinal += 1
            }
        }
        // the newest frame, provisional
        if nF > committed {
            let i = committed
            let t0 = T[i]
            let t1 = t0 + (T.count > 1 ? Self.median(sortedDt) : 1.0)
            var pc = Emit()
            var lc = col.loop
            frame(&lc, soft: false, collision[i], t0, t1, &pc)
            var ps = Emit()
            if proxOn {
                var ls = soft.loop
                var raw = Emit()
                frame(&ls, soft: true, proximity[i], t0, t1, &raw)
                for k in raw.events.indices {
                    let et = raw.events[k]["t"]?.double ?? 0
                    if !busy(et, col.active, extra: pc.active) {
                        ps.events.append(raw.events[k]); ps.marks.append(raw.marks[k])
                    }
                }
            }
            provCol = pc; provSoft = ps
        }
        // the crosswalk marks still open
        if cwFinal < cw.count {
            var extra = provCol?.marks.map { ($0.t, $0.tEnd) } ?? []
            extra += provSoft?.marks.map { ($0.t, $0.tEnd) } ?? []
            for k in cwFinal..<cw.count {
                let (ev, ep, _) = crosswalk(cw[k].0, cw[k].1, extra: extra)
                provCwEvents.append(ev); provCwEps.append(ep)
            }
        }
    }

    private func reset() {
        col = Stream(); soft = Stream()
        committed = 0; maxLen = 0
        cwFinal = 0; cwEvents = []; cwClosed = []
        sortedDt = []; seenTimes = 0
        broken = false
        refCache = nil
    }

    // MARK: - Frame loop (the body of `Tones.toneEvents.stream`, one frame)

    private func frame(_ st: inout LoopState, soft isSoft: Bool, _ fr: (Item?, Set<Int>), _ t0: Double, _ t1: Double,
                       _ out: inout Emit) {
        var top = fr.0
        let present = fr.1
        if let tp = top {
            st.held = (tp, t0)
        } else if let h = st.held, !present.contains(h.0.trackId), t0 - h.1 <= holdS {
            top = h.0
        } else {
            st.held = nil
            st.kindCur = nil
            return
        }
        let it = top!
        out.active.append((t0, t1))
        var kind = "proximity"
        if !isSoft {
            let rawKind = Tones.collisionKind(it.clockQ, centerQ)
            if st.kindCur == nil || it.trackId != st.kindTrk {
                st.kindCur = rawKind; st.cand = nil
            } else if rawKind == st.kindCur {
                st.cand = nil
            } else {
                if st.cand != rawKind { st.cand = rawKind; st.candT0 = t0 }
                if t0 - st.candT0 >= kindHold - 1e-9 { st.kindCur = rawKind; st.cand = nil }
            }
            st.kindTrk = it.trackId
            kind = st.kindCur ?? rawKind
        }
        let snd = kinds[kind]
        let freq = snd["pitchHz"].double ?? 0, dur = (snd["durationMs"].double ?? 0) / 1000.0
        let interval: Double, length: Double
        if isSoft {
            interval = snd["intervalS"].double ?? 0
            length = Double(nChirp) * dur + Double(nChirp - 1) * chirpGap
        } else {
            let continuous = it.steps <= contSteps
            interval = continuous ? chunk : Tones.toneInterval(it.steps, bySteps) * (snd["intervalS"].double ?? 0) / refInterval
            length = continuous ? chunk : dur
        }
        var due = max(t0, min(st.nextDue, st.lastBeep + interval))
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
            ev["durationSeconds"] = jnum(pyRound(isSoft ? dur : length, 4))
            if !isSoft && it.steps <= contSteps { ev["continuous"] = .bool(true) }
            if isSoft {
                ev["gain"] = jnum(prox["gain"].double ?? 0.25)
                ev["chirp"] = jobj([("count", jint(nChirp)), ("gapSeconds", jnum(chirpGap)),
                                    ("attackSeconds", jnum(chirp["attackSeconds"].double ?? 0.03))])
            }
            out.events.append(ev)
            out.marks.append((due, due + length, it, kind))
            maxLen = max(maxLen, length)
            st.lastBeep = due
            due += interval
        }
        st.nextDue = due
    }

    private func commit(_ c: (Item?, Set<Int>), proximity p: (Item?, Set<Int>), t0: Double, t1: Double) {
        var ec = Emit()
        frame(&col.loop, soft: false, c, t0, t1, &ec)
        col.active.append(contentsOf: ec.active)
        for k in ec.events.indices {
            col.events.append(ec.events[k])
            col.evT.append(ec.events[k]["t"]?.double ?? 0)
            col.markA.append(ec.marks[k].t); col.markB.append(ec.marks[k].tEnd)
            addMark(&col, ec.marks[k])
        }
        guard proxOn else { return }
        var es = Emit()
        frame(&soft.loop, soft: true, p, t0, t1, &es)
        for k in es.events.indices {
            let et = es.events[k]["t"]?.double ?? 0
            if busy(et, col.active, extra: []) { continue }
            soft.events.append(es.events[k])
            soft.evT.append(et)
            soft.markA.append(es.marks[k].t); soft.markB.append(es.marks[k].tEnd)
            addMark(&soft, es.marks[k])
        }
    }

    /// `busy.contains { $0.0 - 1e-9 <= et && et < $0.1 + 1e-9 }` over the final intervals (ascending ends: scanned
    /// from the end until an interval ends before `et`) and the newest frame's.
    private func busy(_ et: Double, _ active: [(Double, Double)], extra: [(Double, Double)]) -> Bool {
        var k = active.count - 1
        while k >= 0 {
            let (a, b) = active[k]
            if !(et < b + 1e-9) { break }
            if a - 1e-9 <= et { return true }
            k -= 1
        }
        for (a, b) in extra where a - 1e-9 <= et && et < b + 1e-9 { return true }
        return false
    }

    // MARK: - Episodes

    private func addMark(_ st: inout Stream, _ m: Mark) {
        if let ep = Self.add(&st.open, m, gapS) { st.closed.append(Entry(ev: ep, key: Self.episodeKey(ep))) }
    }

    /// Adds a mark to the open group; the episode it closes, if any.
    private static func add(_ open: inout Group?, _ m: Mark, _ gapS: Double) -> SpeechEvent? {
        var closed: SpeechEvent?
        if let g = open, m.item.trackId != g.lastTrack || m.kind != g.kind || m.t - g.lastTEnd >= gapS {
            closed = episode(g)
            open = nil
        }
        if var g = open {
            if m.item.steps < g.nearest.steps { g.nearest = m.item }
            g.lastTrack = m.item.trackId
            g.lastTEnd = m.tEnd
            open = g
        } else {
            open = Group(t: m.t, first: m.item, nearest: m.item, kind: m.kind, lastTrack: m.item.trackId, lastTEnd: m.tEnd)
        }
        return closed
    }

    private static func episode(_ g: Group) -> SpeechEvent {
        let nearest = g.nearest, first = g.first, kind = g.kind
        let lo = max(1, Int(nearest.steps.rounded(.toNearestOrEven))), hi = max(1, Int(first.steps.rounded(.toNearestOrEven)))
        let stepsTxt = hi != lo ? "\(hi)→\(lo) steps" : "\(lo) steps"
        let head = kind == "proximity" ? "soft" : "beeps · \(Tones.sideWord[kind] ?? "")"
        let ev = SpeechEvent()
        ev["t"] = jnum(pyRound(g.t, 4))
        ev["tEnd"] = jnum(pyRound(g.lastTEnd, 4))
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
        return ev
    }

    /// The beeps episodes of the run so far (what `Tones.toneEvents` returns second), minus the closed ones whose key
    /// is in `sent` (they never change again, so the caller's dedupe would skip them anyway).
    func episodes(sent: Set<String>) -> [SpeechEvent] {
        if broken { return reference().episodes }
        col.closed.removeAll { sent.contains($0.key) }
        soft.closed.removeAll { sent.contains($0.key) }
        cwClosed.removeAll { sent.contains($0.key) }
        func prov(_ c: Stream, _ p: Emit?) -> [SpeechEvent] {
            var open = c.open
            var list: [SpeechEvent] = []
            for m in p?.marks ?? [] { if let ep = Self.add(&open, m, gapS) { list.append(ep) } }
            if let g = open { list.append(Self.episode(g)) }
            return list
        }
        var cats: [[SpeechEvent]] = [col.closed.map(\.ev) + prov(col, provCol), soft.closed.map(\.ev) + prov(soft, provSoft)]
        var cw = cwClosed.map(\.ev)
        cw += provCwEps
        cats.append(cw)
        var all: [(Double, Int, SpeechEvent)] = []
        for c in cats { for e in c { all.append((e["t"]?.double ?? 0, all.count, e)) } }
        all.sort { $0.0 != $1.0 ? $0.0 < $1.0 : $0.1 < $1.1 }
        return all.map { $0.2 }
    }

    // MARK: - Tones for the audio

    /// The tone events of the run so far (the first return of `Tones.toneEvents`, order included) that can still be
    /// news: those after the last reported time of their stream. The caller keeps its own filter.
    func tones(after mark: [String: Double]) -> [SpeechEvent] {
        if broken { return reference().events }
        var out: [SpeechEvent] = []
        func tail(_ events: [SpeechEvent], _ ts: [Double], _ m: Double) {
            var k = ts.count
            while k > 0 && ts[k - 1] > m { k -= 1 }
            out.append(contentsOf: events[k...])
        }
        tail(col.events, col.evT, mark["collision"] ?? -.infinity)
        out.append(contentsOf: provCol?.events ?? [])
        tail(soft.events, soft.evT, mark["proximity"] ?? -.infinity)
        out.append(contentsOf: provSoft?.events ?? [])
        out.append(contentsOf: cwEvents)
        out.append(contentsOf: provCwEvents)
        return out
    }

    private func reference() -> (events: [SpeechEvent], episodes: [SpeechEvent]) {
        let n = inputs.col.count
        if let c = refCache, c.n == n { return (c.events, c.episodes) }
        let (e, ep) = Tones.toneEvents(inputs.col, inputs.times, tones, inputs.prox, inputs.cw, kinds)
        refCache = (n, e, ep)
        return (e, ep)
    }

    // MARK: - Crosswalk

    private func cwLength(_ what: String) -> Double {
        let kind = what == "enter" ? "crosswalk-in" : "crosswalk-out"
        let c = cwCfg[what == "enter" ? "in" : "out"], snd = kinds[kind]
        let count = c["count"].int ?? 1
        let dur = (snd["durationMs"].double ?? 0) / 1000.0
        let gap = count > 1 ? (snd["intervalS"].double ?? 0.0) : 0.0
        return Double(count) * dur + Double(count - 1) * gap
    }

    /// `Tones.crosswalkTones` for one mark: the beep marks that can overlap it are the final ones whose start lies in
    /// [t - maxLen, t + maxOff + length] (the others fail the overlap test) plus `extra` (the newest frame's), in the
    /// old sort order.
    private func crosswalk(_ t: Double, _ what: String, extra: [(Double, Double)]) -> (SpeechEvent, SpeechEvent, Double) {
        let kind = what == "enter" ? "crosswalk-in" : "crosswalk-out"
        let c = cwCfg[what == "enter" ? "in" : "out"], snd = kinds[kind]
        let count = c["count"].int ?? 1
        let dur = (snd["durationMs"].double ?? 0) / 1000.0
        let gap = count > 1 ? (snd["intervalS"].double ?? 0.0) : 0.0
        let length = Double(count) * dur + Double(count - 1) * gap
        let lo = t - max(maxLen, length) - 1e-6, hi = t + cwMaxOff + length + 1e-6
        var cand: [(Double, Double)] = []
        for st in [col, soft] {
            var k = Self.lowerBound(st.markA, lo)
            while k < st.markA.count && st.markA[k] <= hi { cand.append((st.markA[k], st.markB[k])); k += 1 }
        }
        for e in extra where e.0 >= lo && e.0 <= hi { cand.append(e) }
        let busy = cand.sorted { $0.0 != $1.0 ? $0.0 < $1.0 : $0.1 < $1.1 }
        var start = t
        for (a, b) in busy where a < start + length + 1e-9 && b > start - 1e-9 { start = min(b + 0.02, t + cwMaxOff) }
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
        let arrow = what == "enter" ? "⇥ crosswalk in" : "⇤ crosswalk out"
        let ep = SpeechEvent()
        ep["t"] = ev["t"]
        ep["tEnd"] = jnum(pyRound(start + length, 4))
        ep["type"] = .string("beeps")
        ep["kind"] = .string(kind)
        ep["role"] = .string("feature")
        ep["urgency"] = .string("none")
        ep["text"] = .string("\(arrow) · \(count == 1 ? "one deep tone" : "two deep tones")")
        return (ev, ep, start)
    }

    // MARK: - Sorted helpers

    /// The first index whose value is not below `x`.
    private static func lowerBound(_ a: [Double], _ x: Double) -> Int {
        var lo = 0, hi = a.count
        while lo < hi {
            let m = (lo + hi) >> 1
            if a[m] < x { lo = m + 1 } else { hi = m }
        }
        return lo
    }

    /// `np.median` of the sorted frame intervals (`OrderStatistics.medianNoNaN`: the middle value, or `(lo + hi) / 2`).
    private static func median(_ s: [Double]) -> Double {
        let n = s.count, m = n / 2
        return n % 2 == 1 ? s[m] : (s[m - 1] + s[m]) / 2
    }
}
