//
//  IncrementalTonesTests.swift
//  HackEyeTests
//
//  HKA26.4 26.4.3 (exact step): `ToneTracker` against `Tones.toneEvents` (the whole-run recomputation, kept as the
//  reference), frame by frame, and `pyRound`'s fast path against the `String(format:)` implementation, bit for bit.
//

import Foundation
import Testing
@testable import HackEye

private struct Mix: RandomNumberGenerator {
    var s: UInt64
    mutating func next() -> UInt64 {
        s &+= 0x9E37_79B9_7F4A_7C15
        var z = s
        z = (z ^ (z >> 30)) &* 0xBF58_476D_1CE4_E5B9
        z = (z ^ (z >> 27)) &* 0x94D0_49BB_1331_11EB
        return z ^ (z >> 31)
    }
    mutating func unit() -> Double { Double(next() >> 11) / Double(1 << 53) }
}

@Suite("26.4.3 incremental tones and pyRound", .enabled(if: DeepTests.on))
struct IncrementalTonesTests {

    // MARK: - pyRound

    static func same(_ a: Double, _ b: Double) -> Bool { a.bitPattern == b.bitPattern || (a.isNaN && b.isNaN) }

    @Test("pyRound fast path equals the String(format:) implementation bit for bit")
    func pyRoundBitwise() {
        var g = Mix(s: 26_4_3)
        // every nd the code base uses, plus the edges of the fast path
        let nds = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 12, 15, 17, 22]
        var bad = 0, n = 0, fast = 0
        func check(_ x: Double, _ nd: Int) {
            n += 1
            let a = pyRound(x, nd), b = pyRoundSlow(x, nd)
            if !Self.same(a, b) {
                bad += 1
                if bad < 8 { Issue.record("pyRound(\(x), \(nd)) = \(a) vs \(b)") }
            }
        }
        let specials: [Double] = [0, -0.0, .nan, .infinity, -.infinity, .greatestFiniteMagnitude, -.greatestFiniteMagnitude,
                                  .leastNormalMagnitude, .leastNonzeroMagnitude, -.leastNonzeroMagnitude, 0.5, 1.5, 2.5, -0.5,
                                  -1.5, -2.5, 0.05, 0.15, 0.25, 0.35, 2.675, 1.005, 1e15, 1e16, 2e22, 4503599627370496.5,
                                  1099511627776.0, 1099511627775.5, 123456789.123456789]
        for nd in nds { for x in specials { check(x, nd) } }
        for _ in 0..<1_500_000 {
            let nd = nds[Int(g.next() % UInt64(nds.count))]
            let scale = pow(10.0, Double(nd))
            let x: Double
            switch g.next() % 9 {
            case 0: x = (g.unit() - 0.5) * 200  // typical values
            case 1: x = (g.unit() - 0.5) * 2e4
            case 2:  // an exact tie in decimal: k + 0.5 over 10^nd (the double nearest it)
                x = (Double(Int64(g.next() % 2_000_000) - 1_000_000) + 0.5) / scale
            case 3:  // a near tie: the tie +- a few ulps
                var t = (Double(Int64(g.next() % 2_000_000) - 1_000_000) + 0.5) / scale
                for _ in 0..<Int(g.next() % 6) { t = g.next() % 2 == 0 ? t.nextUp : t.nextDown }
                x = t
            case 4:  // near a tie, relative 1e-3 .. 1e-12
                let t = (Double(Int64(g.next() % 200_000) - 100_000) + 0.5) / scale
                x = t * (1 + (g.unit() - 0.5) * pow(10.0, -Double(3 + g.next() % 10)))
            case 5: x = Double(bitPattern: g.next())  // any bit pattern (huge, tiny, NaN, inf)
            case 6: x = (g.unit() - 0.5) * pow(10.0, Double(Int(g.next() % 30) - 15))
            case 7: x = Double(Int64(g.next() % 2_000_001) - 1_000_000) / scale  // already rounded
            default: x = (g.unit() - 0.5) * 2 * 1_099_511_627_776.0 / scale * (1 + (g.unit() - 0.5) * 1e-6)  // the 2^40 edge
            }
            if x.isFinite, abs(x * scale) <= 1_099_511_627_776.0 { fast += 1 }
            check(x, nd)
        }
        #expect(bad == 0)
        #expect(fast > 1_000_000)
        print("PYROUND|\(n) values, \(fast) in the fast range, \(bad) differ")
    }

    // MARK: - the tracker

    static func json(_ e: [SpeechEvent]) -> [JSONValue] { e.map(\.json) }

    /// Fails with the frame number when the tracker differs from the reference.
    static func assertEqual(_ tr: ToneTracker, _ col: [(Item?, Set<Int>)], _ prox: [(Item?, Set<Int>)], _ times: [Double],
                            _ cw: [(Double, String)], _ tones: JSONValue, _ kinds: JSONValue, _ ctx: String) -> Bool {
        let (ev, ep) = Tones.toneEvents(col, times, tones, prox, cw, kinds)
        let a = json(tr.tones(after: [:])), b = json(ev)
        let c = json(tr.episodes(sent: [])), d = json(ep)
        if a == b && c == d { return true }
        Issue.record("\(ctx): tones \(a == b ? "same" : "DIFFER \(a.count) vs \(b.count)"), episodes \(c == d ? "same" : "DIFFER \(c.count) vs \(d.count)")")
        return false
    }

    @Test("Corpus clips through LiveRunner: tracker == whole recomputation at every frame (causal and batch feed)",
          arguments: S2SceneTests.cases)
    func corpus(_ name: String) throws {
        let g = try GoldenCase(name)
        let inp = g.inputs
        let m = try #require(inp.motion)
        var frames = 0
        var allOk = true
        // causal feed
        do {
            let r = LiveRunner(base: LiveRunnerTests.base(g))
            for i in 0..<inp.times.count {
                let t = inp.times[i]
                let mi = LiveRunnerTests.motion(m, upTo: t)
                let si = inp.sensors.map { LiveRunnerTests.sensors($0, upTo: t) }
                guard r.state != nil || LiveRunner.ready(motion: mi, sensors: si) else { continue }
                r.step(LiveRunnerTests.frame(inp, i), motion: mi, sensors: si)
                let s = try #require(r.state), tr = try #require(r.toneTracker)
                let tones = s.config["tones"]
                if !Self.assertEqual(tr, s.frameCollision, s.frameProximity, s.times, s.cwMarks, tones,
                                     Tones.resolveSounds(tones, s.sounds).kinds, "\(name) causal frame \(i)") { allOk = false; break }
                frames += 1
            }
        }
        // batch feed: the whole times array is known from the start
        do {
            let r = LiveRunner(base: LiveRunnerTests.base(g), stages: Stages.all, refresh: false, lidarProvider: inp.lidar)
            for i in 0..<inp.times.count {
                r.step(LiveRunnerTests.frame(inp, i), motion: inp.motion, sensors: inp.sensors)
                let s = try #require(r.state), tr = try #require(r.toneTracker)
                let tones = s.config["tones"]
                if !Self.assertEqual(tr, s.frameCollision, s.frameProximity, s.times, s.cwMarks, tones,
                                     Tones.resolveSounds(tones, s.sounds).kinds, "\(name) batch frame \(i)") { allOk = false; break }
                frames += 1
            }
        }
        #expect(allOk)
        print("TONES|\(name)|\(frames) frames compared")
    }

    // MARK: - synthetic long runs

    struct Synth {
        var times: [Double] = []
        var col: [(Item?, Set<Int>)] = [], prox: [(Item?, Set<Int>)] = []
        var cw: [(Double, String)] = []
        /// the number of cw marks known at each frame, so a replay can reveal them as the run goes
        var cwAt: [Int] = []
    }

    static func item(_ track: Int, _ q: Int, _ steps: Double, _ pan: Double, _ label: String) -> Item {
        let it = FrameRateRulesTests.heldItem()
        it.trackId = track; it.clockQ = q; it.steps = steps; it.pan = pan; it.label = label
        it.urgency = steps < 2 ? "now" : "soon"
        return it
    }

    /// `seconds` of frames at 2.5 - 5 fps with gaps, random beeping / proximity items and crosswalk marks.
    static func synth(seconds: Double, seed: UInt64, cwBetween: Bool) -> Synth {
        var g = Mix(s: seed)
        var s = Synth()
        var t = 0.0
        var track = 1, ptrack = 100
        var colOn = false, proxOn = false
        var q = 0, steps = 4.0
        var cwEnter = true
        var lastT = 0.0
        while t < seconds {
            s.times.append(t)
            // collision stream
            if colOn { if g.unit() < 0.06 { colOn = false } } else if g.unit() < 0.12 { colOn = true; track += 1; q = Int(g.next() % 9) - 4; steps = 0.8 + g.unit() * 6 }
            q = max(-5, min(5, q + (g.unit() < 0.15 ? Int(g.next() % 3) - 1 : 0)))
            steps = max(0.3, min(8, steps + (g.unit() - 0.5) * 0.6))
            if g.unit() < 0.05 { steps = 1.5 }  // the continuous boundary
            let ids: Set<Int> = Set([track, track + 1000].filter { _ in g.unit() < 0.8 })
            if colOn {
                s.col.append((item(track, q, steps, (g.unit() - 0.5) * 2, "pole"), ids.union([track])))
            } else {
                s.col.append((nil, g.unit() < 0.5 ? ids : []))  // the hold may carry the item over
            }
            // proximity stream
            if proxOn { if g.unit() < 0.08 { proxOn = false } } else if g.unit() < 0.1 { proxOn = true; ptrack += 1 }
            if proxOn { s.prox.append((item(ptrack, q, 2 + g.unit() * 4, 0.1, "bench"), [ptrack])) } else { s.prox.append((nil, [])) }
            // crosswalk marks
            if g.unit() < 0.012 {
                let mt = cwBetween ? lastT + (t - lastT) * g.unit() : t
                s.cw.append((mt, cwEnter ? "enter" : "exit"))
                cwEnter.toggle()
            }
            s.cwAt.append(s.cw.count)
            lastT = t
            t += g.unit() < 0.03 ? 1.5 + g.unit() * 2.5 : 0.2 + g.unit() * 0.2
        }
        return s
    }

    static func tonesConfig() throws -> (JSONValue, JSONValue) {
        let tones = try DeviceConfig.bundled().collision["tones"]
        return (tones, Tones.resolveSounds(tones, .null).kinds)
    }

    /// Replays `s` frame by frame; every call compares the tracker with the whole recomputation (`every`: stride).
    /// Also compares what the runner (tones past the stream marks) and the workflow (episodes sent once) would do.
    static func replay(_ s: Synth, every: Int, label: String) throws -> (frames: Int, tones: Int, soft: Int, cw: Int, eps: Int) {
        let (tones, kinds) = try tonesConfig()
        // `tr` is used as the workflow uses it (its sent episodes leave it); `tp` never purges: the pure comparison
        let tr = ToneTracker(config: jobj([("tones", tones)]), sounds: .null)
        let tp = ToneTracker(config: jobj([("tones", tones)]), sounds: .null)
        var col: [(Item?, Set<Int>)] = [], prox: [(Item?, Set<Int>)] = [], times: [Double] = []
        var markOld: [String: Double] = [:], markNew: [String: Double] = [:]
        var sentOld = Set<String>(), sentNew = Set<String>()
        var outOld: [String] = [], outNew: [String] = []
        var emitted = 0, nsoft = 0, ncw = 0, neps = 0
        let n = s.times.count
        for i in 0..<n {
            col.append(s.col[i]); prox.append(s.prox[i]); times.append(s.times[i])
            let cw = Array(s.cw[0..<s.cwAt[i]])
            tr.update(collision: col, proximity: prox, times: times, cwMarks: cw)
            tp.update(collision: col, proximity: prox, times: times, cwMarks: cw)
            let last = i == n - 1
            guard i % every == 0 || last || i < 40 else {
                // keep the stream marks and the sent sets advancing on every frame, as the runner does
                _ = Self.runnerFilter(tr, &markNew, &emitted)
                let ref = Tones.toneEvents(col, times, tones, prox, cw, kinds)
                _ = Self.runnerFilter(ref.0, &markOld)
                Self.send(tr.episodes(sent: sentNew), &sentNew, &outNew, now: s.times[i], final: false, tones: tones)
                Self.send(ref.1, &sentOld, &outOld, now: s.times[i], final: false, tones: tones)
                continue
            }
            let (ev, ep) = Tones.toneEvents(col, times, tones, prox, cw, kinds)
            let a = json(tp.tones(after: [:])), b = json(ev)
            let c = json(tp.episodes(sent: [])), d = json(ep)
            if a != b || c != d {
                if c != d { print("EPDIFF|new \(c.map { "\($0["t"].double ?? 0)/\($0["kind"].string ?? "")/\($0["tEnd"].double ?? 0)" }) ref \(d.map { "\($0["t"].double ?? 0)/\($0["kind"].string ?? "")/\($0["tEnd"].double ?? 0)" })") }
                Issue.record("\(label) frame \(i): tones \(a == b ? "same" : "DIFFER \(a.count) vs \(b.count)"), episodes \(c == d ? "same" : "DIFFER \(c.count) vs \(d.count)")")
                return (i, 0, 0, 0, 0)
            }
            // what the runner would hand the audio, and the beeps the workflow would send
            let nn = Self.runnerFilter(tr, &markNew, &emitted), oo = Self.runnerFilter(ev, &markOld)
            if json(nn) != json(oo) { Issue.record("\(label) frame \(i): runner tones differ"); return (i, 0, 0, 0, 0) }
            Self.send(tr.episodes(sent: sentNew), &sentNew, &outNew, now: s.times[i], final: last, tones: tones)
            Self.send(ep, &sentOld, &outOld, now: s.times[i], final: last, tones: tones)
            if outNew != outOld { Issue.record("\(label) frame \(i): sent episodes differ"); return (i, 0, 0, 0, 0) }
            if last {
                nsoft = ev.filter { $0["kind"]?.string == "proximity" }.count
                ncw = ev.filter { $0["kind"]?.string?.hasPrefix("crosswalk") == true }.count
                neps = ep.count
            }
        }
        #expect(outNew == outOld, "\(label): the sent episodes differ")
        return (n, emitted, nsoft, ncw, neps)
    }

    /// `LiveRunner.step`'s filter over the tracker's candidates.
    static func runnerFilter(_ tr: ToneTracker, _ mark: inout [String: Double], _ emitted: inout Int) -> [SpeechEvent] {
        let r = runnerFilter(tr.tones(after: mark), &mark)
        emitted += r.count
        return r
    }

    static func runnerFilter(_ events: [SpeechEvent], _ toneMark: inout [String: Double]) -> [SpeechEvent] {
        var marks = toneMark
        var out: [SpeechEvent] = []
        for e in events {
            let kind = e["kind"]?.string ?? ""
            let stream = kind.hasPrefix("collision") ? "collision" : kind
            guard let t = e["t"]?.double, t > (toneMark[stream] ?? -.infinity) else { continue }
            out.append(e)
            marks[stream] = max(marks[stream] ?? -.infinity, t)
        }
        toneMark = marks
        return out.stableSorted(by: { ($0["t"]?.double ?? 0) < ($1["t"]?.double ?? 0) })
    }

    /// `LiveWorkflow.sendBeeps`'s loop.
    static func send(_ episodes: [SpeechEvent], _ sent: inout Set<String>, _ out: inout [String], now: Double, final: Bool,
                     tones: JSONValue) {
        let gap = tones["episodeGapSeconds"].double ?? 1.5
        for e in episodes {
            let j = e.json
            guard let t = j["t"].double, let tEnd = j["tEnd"].double, final || tEnd < now - gap - 1.0 else { continue }
            let key = ToneTracker.episodeKey(e)
            guard !sent.contains(key) else { continue }
            sent.insert(key)
            out.append("\(key)|\(tEnd)|\(j["text"].string ?? "")|\(j["minSteps"].double ?? -1)")
        }
    }

    @Test("Synthetic 13 minute run: tracker == whole recomputation at every frame; sent beeps and runner tones equal")
    func synthetic13() throws {
        let s = Self.synth(seconds: 13 * 60, seed: 7, cwBetween: false)
        #expect(s.times.count > 2000)
        let r = try Self.replay(s, every: 1, label: "13min")
        #expect(r.frames == s.times.count)
        #expect(r.tones > 500 && r.soft > 20 && r.cw > 5 && r.eps > 50)
        print("TONES|synthetic 13 min|\(r.frames) frames, \(r.tones) tones streamed, \(r.soft) soft, \(r.cw) crosswalk, \(r.eps) episodes")
    }

    @Test("Synthetic runs with crosswalk marks between frames and other seeds", arguments: [UInt64(1), 2, 3, 4])
    func syntheticSeeds(_ seed: UInt64) throws {
        let s = Self.synth(seconds: 150, seed: seed, cwBetween: seed % 2 == 0)
        let r = try Self.replay(s, every: 1, label: "seed \(seed)")
        #expect(r.frames == s.times.count)
    }

    @Test("Non-increasing frame times fall back to the reference and stay equal")
    func brokenTimes() throws {
        var s = Self.synth(seconds: 30, seed: 9, cwBetween: false)
        s.times[20] = s.times[19]  // a duplicate stamp
        let r = try Self.replay(s, every: 1, label: "dup")
        #expect(r.frames == s.times.count)
    }

    // MARK: - timing

    @Test("Per-frame cost at minute 1 and minute 12 of a synthetic run, old vs new")
    func timing() throws {
        let s = Self.synth(seconds: 13 * 60, seed: 7, cwBetween: false)
        let (tones, kinds) = try Self.tonesConfig()
        let tr = ToneTracker(config: jobj([("tones", tones)]), sounds: .null)
        var col: [(Item?, Set<Int>)] = [], prox: [(Item?, Set<Int>)] = [], times: [Double] = []
        var newMs: [Int: Double] = [:], oldMs: [Int: Double] = [:], newCpu: [Int: Double] = [:], oldCpu: [Int: Double] = [:]
        let clock = ContinuousClock()
        func ms(_ d: Duration) -> Double { Double(d.components.seconds) * 1e3 + Double(d.components.attoseconds) / 1e15 }
        var cwN = 0
        var mark: [String: Double] = [:]
        for i in 0..<s.times.count {
            col.append(s.col[i]); prox.append(s.prox[i]); times.append(s.times[i])
            let cw = Array(s.cw[0..<s.cwAt[i]]); cwN = cw.count
            let minute = Int(s.times[i] / 60)
            let c0 = ProcessResources.threadCPUMs()
            let t0 = clock.now
            tr.update(collision: col, proximity: prox, times: times, cwMarks: cw)
            _ = Self.runnerFilter(tr.tones(after: mark), &mark)
            _ = tr.episodes(sent: [])  // the sink case: the second user of the old whole-run call
            let dt = ms(clock.now - t0), dc = ProcessResources.threadCPUMs() - c0
            if minute == 1 || minute == 12 { newMs[minute, default: 0] += dt; newCpu[minute, default: 0] += dc }
            if minute == 1 || minute == 12 {
                let r0 = ProcessResources.threadCPUMs()
                let t1 = clock.now
                _ = Tones.toneEvents(col, times, tones, prox, cw, kinds)  // the runner's call
                let one = ms(clock.now - t1), oneC = ProcessResources.threadCPUMs() - r0
                oldMs[minute, default: 0] += one; oldCpu[minute, default: 0] += oneC
            }
        }
        _ = cwN
        let n1 = Double(s.times.indices.filter { Int(s.times[$0] / 60) == 1 }.count)
        let n12 = Double(s.times.indices.filter { Int(s.times[$0] / 60) == 12 }.count)
        func f(_ x: Double) -> String { String(format: "%.3f", x) }
        print("TONETIME|minute 1: old (one whole-run call) \(f(oldMs[1]! / n1)) ms wall \(f(oldCpu[1]! / n1)) ms cpu per frame; "
              + "new (update + tones + episodes) \(f(newMs[1]! / n1)) ms wall \(f(newCpu[1]! / n1)) ms cpu")
        print("TONETIME|minute 12: old (one whole-run call) \(f(oldMs[12]! / n12)) ms wall \(f(oldCpu[12]! / n12)) ms cpu per frame; "
              + "new (update + tones + episodes) \(f(newMs[12]! / n12)) ms wall \(f(newCpu[12]! / n12)) ms cpu")
    }
}
