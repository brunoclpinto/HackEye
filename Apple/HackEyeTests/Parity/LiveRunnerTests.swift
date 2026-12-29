//
//  LiveRunnerTests.swift
//  HackEyeTests
//
//  HKA26.2 X8: the live runner and the full replay.
//  * Fed the whole run's series, the runner (setup on the first frame, one frame at a time, the latest grid / depth
//    only) must be the batch pipeline: `events.json` and `hazards.json` exactly as the Lab's, on every case.
//  * Causal (the series rebuilt from the samples up to each frame, as live): it runs, and the report says how far its
//    events move from the Lab's whole-run ones and what the refresh costs.
//  * Full replay (`HACKEYE_PARITY_FULL`, outside git): 0-450 s, both modes, through the batch pipeline: `events.json`
//    exactly. Skipped when the corpus is not on this Mac.
//

import Foundation
import Testing
@testable import HackEye

@Suite("X8 live runner + full replay (parity)")
struct LiveRunnerTests {

    static func base(_ g: GoldenCase) -> LiveRunner.Base {
        let inp = g.inputs
        return LiveRunner.Base(config: inp.config, settings: inp.settings, classNames: inp.classNames, sounds: inp.sounds,
                               worldmapConfig: inp.worldmapConfig, depthHeight: inp.depth?.height ?? 0,
                               depthWidth: inp.depth?.width ?? 0, depthUnits: inp.depth?.units ?? "metric",
                               depthAnchor: inp.depth?.anchor, lidarProvided: inp.lidarProvided, window: inp.window)
    }

    static func frame(_ inp: PipelineInputs, _ i: Int) -> LiveRunner.Frame {
        LiveRunner.Frame(t: inp.times[i], grid: inp.grids[i], depth: inp.depth.map { $0.maps[i] },
                         lidar: inp.lidar?(inp.times[i]))
    }

    /// The motion track up to `t`.
    static func motion(_ m: MotionInput, upTo t: Double) -> MotionInput {
        let n = m.t.firstIndex { $0 > t } ?? m.t.count
        return MotionInput(t: Array(m.t[..<n]), dx: Array(m.dx[..<n]), dy: Array(m.dy[..<n]),
                           resid: Array(m.resid[..<n]), foe: Array(m.foe[..<n]))
    }

    /// The sensors up to `t` (the flags, lens and frame K kept).
    static func sensors(_ s: Sensors, upTo t: Double) -> Sensors {
        var out = Imu.crop(s, -.infinity, t)
        for (k, v) in s.values { out.values[k] = v }
        for k in ["frame_t", "frame_K"] { if let a = s[k] { out.arrays[k] = a } }
        return out
    }

    @Test("Fed the whole run, the live runner is the batch pipeline", arguments: S2SceneTests.cases)
    func batchEquivalence(_ name: String) throws {
        let g = try GoldenCase(name)
        let inp = g.inputs
        let r = LiveRunner(base: Self.base(g), stages: Stages.all, refresh: false, lidarProvider: inp.lidar)
        var speech = 0, tones = 0
        for i in 0..<inp.times.count {
            let o = r.step(Self.frame(inp, i), motion: inp.motion, sensors: inp.sensors)
            speech += o.speech.count
            tones += o.tones.count
        }
        let s = try #require(r.finish())
        // strict (config independent): the runner is the Swift batch pipeline on the same inputs
        let batch = Pipeline().run(g.inputs)
        #expect(s.eventsDoc == batch.eventsDoc, "\(name): events differ from the batch pipeline")
        #expect(s.hazardsDoc == batch.hazardsDoc, "\(name): hazards differ from the batch pipeline")
        let batchSpeech = (batch.eventsDoc["events"].array ?? []).filter { $0["type"].string == "speech" }.count
        #expect(speech == batchSpeech, "\(name): \(speech) speech events streamed, \(batchSpeech) in the batch events")
        var out: [String] = []
        var sha = 0
        let gEvents = try JSONValue.parse(Data(contentsOf: g.dir.appendingPathComponent("events.json")))
        Compare.values(gEvents, Canon.json(s.eventsDoc), "events", &out, &sha)
        var gHaz = try JSONValue.parse(Data(contentsOf: g.dir.appendingPathComponent("hazards.json")))
        gHaz["settings"]["walkingFrame"] = S6EventsTests.strip(gHaz["settings"]["walkingFrame"])
        Compare.values(gHaz, Canon.json(s.hazardsDoc), "hazards", &out, &sha)
        // what the live audio would have been handed while running
        let ev = gEvents["events"].array ?? []
        let gSpeech = ev.filter { $0["type"].string == "speech" }.count
        let gTones = ev.filter { $0["type"].string == "tone" }.count
        GoldenCorpus.known(g) {
            #expect(out.isEmpty, "\(name): \(out.count) mismatches:\n\(out.prefix(25).joined(separator: "\n"))")
            #expect(speech == gSpeech, "\(name): \(speech) speech events streamed, \(gSpeech) in events.json")
        }
        print("LIVE|\(name)|streamed speech \(speech)/\(gSpeech) tones \(tones)/\(gTones)")
    }

    @Test("Causal: the series rebuilt from the samples so far", arguments: S2SceneTests.cases)
    func causal(_ name: String) throws {
        let g = try GoldenCase(name)
        let inp = g.inputs
        let m = try #require(inp.motion)
        let r = LiveRunner(base: Self.base(g))
        var speech: [String] = [], tones = 0, skipped = 0
        var prep: [Double] = [], total: [Double] = []
        var perStage: [String: [Double]] = [:]
        for i in 0..<inp.times.count {
            let t = inp.times[i]
            let mi = Self.motion(m, upTo: t)
            let si = inp.sensors.map { Self.sensors($0, upTo: t) }
            guard r.state != nil || LiveRunner.ready(motion: mi, sensors: si) else { skipped += 1; continue }
            let o = r.step(Self.frame(inp, i), motion: mi, sensors: si)
            speech += o.speech.compactMap { $0["text"]?.string }
            tones += o.tones.count
            prep.append(o.stageMs.first { $0.0 == "preprocess" }?.1 ?? 0)
            total.append(o.stageMs.reduce(0) { $0 + $1.1 })
            for (k, v) in o.stageMs { perStage[k, default: []].append(v) }
        }
        #expect(r.frames + skipped == inp.times.count)
        let gEvents = try JSONValue.parse(Data(contentsOf: g.dir.appendingPathComponent("events.json")))
        let gSpeech = (gEvents["events"].array ?? []).filter { $0["type"].string == "speech" }.compactMap { $0["text"].string }
        let same = zip(speech, gSpeech).filter { $0 == $1 }.count
        func p50(_ a: [Double]) -> Double { a.isEmpty ? 0 : a.sorted()[a.count / 2] }
        print("LIVE|\(name)|causal frames \(r.frames) (warm-up \(skipped)) speech \(speech.count) vs Lab \(gSpeech.count)"
              + " (\(same) same text in order), tones \(tones); preprocess p50 \(String(format: "%.1f", p50(prep))) ms,"
              + " last \(String(format: "%.1f", prep.last ?? 0)) ms; frame total p50 \(String(format: "%.1f", p50(total))) ms; top "
              + perStage.map { ($0.key, p50($0.value)) }.sorted { $0.1 > $1.1 }.prefix(5)
                .map { "\($0.0) \(String(format: "%.1f", $0.1))" }.joined(separator: ", "))
    }

    /// `n` copies of a case's motion and sensors, each `period` s after the previous one.
    static func tiled(_ m: MotionInput, _ s: Sensors, period: Double, n: Int) -> (MotionInput, Sensors) {
        var mo = MotionInput(t: [], dx: [], dy: [], resid: [], foe: [])
        for k in 0..<n {
            let off = Double(k) * period
            mo.t += m.t.map { $0 + off }; mo.dx += m.dx; mo.dy += m.dy; mo.resid += m.resid; mo.foe += m.foe
        }
        var out = Sensors()
        out.values = s.values
        let groups: [[String]] = [["heading", "heading_t", "q"], ["gyro", "gyro_t"], ["accl", "accl_t"], ["grav", "grav_t"],
                                  ["gps", "gps_t", "gps_fix", "gps_dop", "gps_utc"], ["shut", "shut_t"], ["isog", "isog_t"],
                                  ["frame_K", "frame_t"]]
        for keys in groups {
            for key in keys {
                guard let a = s[key] else { continue }
                var data: [Double] = []
                for k in 0..<n {
                    let off = Double(k) * period
                    data += key.hasSuffix("_t") ? a.data.map { $0 + off } : (key == "gps_utc" ? a.data.map { $0 + off } : a.data)
                }
                var shape = a.shape
                shape[0] *= n
                out.arrays[key] = NDArray(shape: shape, data: data)
            }
        }
        return (mo, out)
    }

    @Test("The live refresh costs the same late in a run as early")
    func refreshCostIsBounded() throws {
        let g = try GoldenCase("t0068-0080__nolidar")
        let inp = g.inputs
        let m = try #require(inp.motion), sens = try #require(inp.sensors)
        let lo = max(m.t.first ?? 0, inp.times[0] - 1), hi = m.t.last ?? 0
        let mc = Self.motion(m, upTo: hi), period = hi - lo + 0.05
        let (mt, st) = Self.tiled(LiveRunner.crop(mc, from: lo), LiveRunner.crop(sens, from: lo), period: period, n: 20)
        let r = LiveRunner(base: Self.base(g))
        var prep: [(Double, Double)] = []
        var t = inp.times[0] + 2
        let tEnd = lo + 20 * period - 1
        var i = 0
        while t < tEnd {
            let k = i % inp.times.count
            let fr = LiveRunner.Frame(t: t, grid: inp.grids[k], depth: inp.depth.map { $0.maps[k] })
            let o = r.step(fr, motion: Self.motion(mt, upTo: t), sensors: Self.sensors(st, upTo: t))
            prep.append((t, o.stageMs.first { $0.0 == "preprocess" }?.1 ?? 0))
            t += 1.0; i += 1
        }
        func p50(_ a: [Double]) -> Double { a.sorted()[a.count / 2] }
        let early = p50(prep.filter { $0.0 > lo + 40 && $0.0 < lo + 80 }.map(\.1))
        let late = p50(prep.filter { $0.0 > tEnd - 40 }.map(\.1))
        let line = "LIVE|refresh|\(prep.count) frames over \(Int(tEnd - lo)) s: preprocess p50 \(String(format: "%.1f", early)) ms"
              + " at 40-80 s, \(String(format: "%.1f", late)) ms in the last 40 s"
        print(line)
        try? line.write(toFile: "/tmp/hackeye-live-refresh.txt", atomically: true, encoding: .utf8)
        #expect(late < early * 1.5 + 2)
    }

    static let fullCases = ["full0000-0450__lidar", "full0000-0450__nolidar"]

    @Test("Full replay 0-450 s: events.json exactly", .enabled(if: Fixtures.fullParity != nil), arguments: fullCases)
    func fullReplay(_ name: String) throws {
        let g = try GoldenCase(name)
        let t0 = Date()
        let s = Pipeline().run(g.inputs)
        let secs = Date().timeIntervalSince(t0)
        var out: [String] = []
        var sha = 0
        let gEvents = try JSONValue.parse(Data(contentsOf: g.dir.appendingPathComponent("events.json")))
        Compare.values(gEvents, Canon.json(s.eventsDoc), "events", &out, &sha)
        print("LIVE|\(name)|full replay \(g.inputs.times.count) frames in \(String(format: "%.1f", secs)) s,"
              + " \(out.count) mismatches")
        #expect(out.isEmpty, "\(name): \(out.count) mismatches:\n\(out.prefix(25).joined(separator: "\n"))")
    }
}
