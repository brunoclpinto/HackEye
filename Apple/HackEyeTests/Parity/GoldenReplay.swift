//
//  GoldenReplay.swift
//  HackEyeTests
//
//  The golden replay harness (HKA26.2 X3): loads a parity case like RnD/tools/parity_golden.py:pipeline_args, runs
//  the Swift pipeline, and after each stage compares the stage's `writes` with `stages/<stage>.jsonl` in the canonical
//  form of device-parity.md section 2.1 / common/fixtures/parity/README.md (digests from 64 elements, `$same`
//  references, NaN / infinities as strings). Tolerances: section 3 (numbers within max(1e-6, 1e-6 |v|); integers,
//  labels, ids exact; the sha256 of a digest is required for bool / integer arrays, informational for floats).
//
//  HKA26.5 26.5.1: a case whose manifest has `runner` (the whole v26.7.0 corpus) was captured through the Lab's
//  `CausalRunner` with those switches, so it is replayed through the app's live path (`LiveReplay`: `LiveRunner`,
//  one frame at a time, the samples so far). The batch `Pipeline` is kept for a manifest without `runner`.
//

import CryptoKit
import Foundation
import Testing
@testable import HackEye

// MARK: - Golden case

struct GoldenCase {
    let name: String
    let dir: URL
    let manifest: JSONValue
    let mode: String
    private(set) var inputs: PipelineInputs
    let deviceConfig: DeviceConfig

    init(_ name: String) throws {
        guard let dir = Fixtures.parityCase(name) else { throw CocoaError(.fileNoSuchFile) }
        self.name = name
        self.dir = dir
        manifest = try JSONValue.parse(Data(contentsOf: dir.appendingPathComponent("manifest.json")))
        mode = manifest["mode"].string ?? "lidar"
        deviceConfig = try DeviceConfig.bundled()
        let srcDir = manifest["inputsFrom"].string.map { dir.deletingLastPathComponent().appendingPathComponent($0) } ?? dir
        let inp = srcDir.appendingPathComponent("inputs")
        let info = manifest["inputs"]
        func npy(_ n: String) throws -> NPY { try NPY(url: inp.appendingPathComponent(n)) }
        let times = try npy("times.npy").doubles
        let g = try npy("grids.npy")
        let (n, gh, gw) = (g.shape[0], g.shape[1], g.shape[2])
        let gb = g.bytes
        let grids = (0..<n).map { ClassGrid(width: gw, height: gh, data: Array(gb[($0 * gh * gw)..<(($0 + 1) * gh * gw)])) }
        let d = try npy("depth.npy")
        let dvals = d.float16s.map(Float.init)
        let (dh, dw) = (d.shape[1], d.shape[2])
        let maps = (0..<d.shape[0]).map { Array(dvals[($0 * dh * dw)..<(($0 + 1) * dh * dw)]) }
        let mj = try JSONValue.parse(Data(contentsOf: inp.appendingPathComponent("motion.json")))
        let m = try npy("motion.npy")
        let mf = m.floats.map(Double.init)
        let cols = m.shape[1]
        func col(_ j: Int) -> [Double] { (0..<m.shape[0]).map { mf[$0 * cols + j] } }
        let motion = MotionInput(t: mj["t"].doubles ?? [], dx: col(0), dy: col(1), resid: col(2), foe: col(3))
        let sensors = Sensors(json: try JSONValue.parse(Data(contentsOf: inp.appendingPathComponent("sensors.json"))))
        // the run's config and settings (lab collision_pass)
        let cfg = RunInputs.configForMode(deviceConfig.raw["collision"], mode: mode)
        let st = info["settings"]
        var settings = resolveSettings(
            cfg, mount: st["mount"].string, hfovDeg: st["hfov_deg"].double, cameraHeightM: st["camera_height_m"].double,
            stepLengthM: st["step_length_m"].double, projection: st["projection"].string,
            distanceSource: st["distance_source"].string ?? "ground", userHeightM: st["user_height_m"].double,
            cameraLocation: st["camera_location"].string, cameraSide: st["camera_side"].string,
            objectDistance: st["object_distance"].string, useHorizon: st["use_horizon"].bool)
        if let k = RunInputs.sourceLens(sensors, hfovDeg: settings.hfovDeg, projection: settings.projection, gridW: gw,
                                        gridH: gh, headerHfov: info["headerHfovDeg"].double) {
            settings.lens = k
        }
        var anchor = info["anchor"].string
        if let forced = cfg.section("depth")["anchor"].string, !forced.isEmpty { anchor = forced }
        let depth = DepthInput(t: times, maps: maps, height: dh, width: dw, units: info["units"].string ?? "metric",
                               anchor: anchor)
        let lidarOn = FileManager.default.fileExists(atPath: inp.appendingPathComponent("lidar/index.json").path)
            && (cfg.section("depth").section("lidar")["mode"].string ?? "auto") != "off"
        let provider = lidarOn ? try StoredLidar(inp.appendingPathComponent("lidar")) : nil
        inputs = PipelineInputs(grids: grids, times: times, classNames: info["classNames"].strings ?? [], config: cfg,
                                settings: settings, motion: motion, depth: depth, sounds: info["sounds"],
                                worldmapConfig: deviceConfig.raw["worldmap"], sensors: sensors, lidarProvided: lidarOn,
                                lidar: provider.map { p in { @Sendable t in p.at(t) } })
    }

    /// Changes the inputs (negative controls).
    mutating func perturb(_ change: (inout PipelineInputs) -> Void) { change(&inputs) }

    /// `stages/<stage>.jsonl` by frame index (nil when the stage writes nothing).
    func stageLines(_ stage: String) throws -> [Int: JSONValue]? {
        let url = dir.appendingPathComponent("stages/\(stage).jsonl")
        guard FileManager.default.fileExists(atPath: url.path) else { return nil }
        var out: [Int: JSONValue] = [:]
        for line in try String(contentsOf: url, encoding: .utf8).split(separator: "\n") where !line.isEmpty {
            let v = try JSONValue.parse(Data(line.utf8))
            if let i = v["i"].int { out[i] = v }
        }
        return out
    }
}

/// The LiDAR provider of a stored case (RnD/tools/parity_golden.py:StoredLidar): the record nearest in video time
/// (stable sort) within `maxGapS`, its stored grid on the depth grid (float32, NaN = none).
final class StoredLidar: Sendable {
    let record: [Int], row: [Int]
    let order: [Int], sortedT: [Double]
    let maxGapS: Double, holdOut: Int
    let grids: [[Float]]

    init(_ dir: URL) throws {
        let ix = try JSONValue.parse(Data(contentsOf: dir.appendingPathComponent("index.json")))
        record = ix["record"].ints ?? []
        row = ix["row"].ints ?? []
        let vt = ix["videoT"].doubles ?? []
        order = vt.indices.sorted { vt[$0] != vt[$1] ? vt[$0] < vt[$1] : $0 < $1 }
        sortedT = order.map { vt[$0] }
        maxGapS = ix["maxGapS"].double ?? 0.07
        holdOut = ix["holdOut"].int ?? 0
        let g = try NPY(url: dir.appendingPathComponent("grids.npy"))
        let v = g.floats, per = g.shape[1] * g.shape[2]
        grids = (0..<g.shape[0]).map { Array(v[($0 * per)..<(($0 + 1) * per)]) }
    }

    func at(_ t: Double) -> [Float]? {
        if sortedT.isEmpty { return nil }
        let j = NP.searchLeft(sortedT, t)
        let cand = [j - 1, j].filter { $0 >= 0 && $0 < sortedT.count }
        let best = cand.min { abs(sortedT[$0] - t) < abs(sortedT[$1] - t) }!
        if abs(sortedT[best] - t) > maxGapS { return nil }
        let pos = order[best]
        if holdOut > 0 && record[pos] % holdOut == 0 { return nil }
        precondition(row[pos] >= 0, "LiDAR record \(record[pos]) queried at t=\(t) has no stored grid")
        return grids[row[pos]]
    }
}

// MARK: - Replay

struct ReplayReport {
    var checked = 0
    var mismatches: [String] = []
    /// Float digests whose sha256 differs while shape / mean / min / max agree (bit-level differences).
    var floatShaDiffs = 0
    var perStage: [String: Int] = [:]

    var summary: String {
        "checked \(checked) values, \(mismatches.count) mismatches, \(floatShaDiffs) float digests differ in the last bits"
            + (mismatches.isEmpty ? "" : ":\n" + mismatches.prefix(25).joined(separator: "\n"))
    }
}

struct GoldenReplay {
    let golden: GoldenCase

    /// Runs the whole pipeline and compares the writes of `stages` on every dumped frame. `exclude` = "stage.attr"
    /// keys that a later step ports (each with its reason at the call site).
    func run(stages names: [String], exclude: Set<String> = []) throws -> ReplayReport {
        var lines: [String: [Int: JSONValue]] = [:]
        for st in Stages.all { if let l = try golden.stageLines(st.name) { lines[st.name] = l } }
        var report = ReplayReport()
        var seen: [String: JSONValue] = [:]  // "<stage>.<attr>" -> golden value dumped earlier this frame
        var frame = -1
        let observe: (Stage, RunState, FrameState, Int) -> Void = { st, s, f, i in
            guard let byFrame = lines[st.name], let line = byFrame[i] else { return }
            if i != frame { frame = i; seen = [:] }
            let writes = line["writes"]
            for (attr, g) in writes.items ?? [] {
                let key = "\(st.name).\(attr)"
                var gv = g
                if let ref = g["$same"].string { gv = seen[ref] ?? .null } else { seen[key] = g }
                guard names.contains(st.name), !exclude.contains(key) else { continue }
                guard let v = SceneCanon.value(attr, s, f) ?? ObjectCanon.value(attr, s, f) else {
                    report.mismatches.append("\(key): no Swift value")
                    continue
                }
                var out: [String] = []
                Compare.values(gv, v, "\(key)[i=\(i)]", &out, &report.floatShaDiffs)
                report.checked += 1
                report.perStage[st.name, default: 0] += 1
                report.mismatches += out
            }
        }
        if LiveReplay.applies(golden) {
            let res = try LiveReplay(golden: golden).run(afterStage: observe)
            if res.warmup > 0 { report.mismatches.append("warm-up: \(res.warmup) frames skipped (the corpus has \(LiveReplay.corpusWarmup(golden)))") }
        } else {
            Pipeline().run(golden.inputs) { st, s, f in observe(st, s, f, f.i) }
        }
        return report
    }

    /// The case's `events.json` / `hazards.json` as the app produces them (the same path as `run`).
    func documents() throws -> (events: JSONValue, hazards: JSONValue) {
        if LiveReplay.applies(golden) {
            let res = try LiveReplay(golden: golden).run()
            return (res.events, res.hazards)
        }
        let s = Pipeline().run(golden.inputs)
        return (s.eventsDoc, s.hazardsDoc)
    }
}

// MARK: - Live replay

/// A golden case through the app's live path, the way the Lab's `CausalRunner` captured it (RnD
/// engine/pipeline/live.py, `tools/parity_golden.py:run_case` with `pipeline_args`, which passes no sensor cutoffs):
/// * `LiveRunner(incremental:)` with the manifest's `runner` switches (`anchored` = the incremental ego series);
/// * frames before `LiveRunner.ready` are skipped (the Lab's warm-up; every case of the corpus has none);
/// * frame `t` sees the motion samples up to `t` and the IMU / GPS / ARKit samples up to `t + ego.setupSensorLeadS`
///   (`ReplayEgoSource`, the ARKit pose track fed like the phone's);
/// * the tones are the ones streamed frame by frame, the beeps episodes and speech those of `finish` (the Lab's
///   `pre + streamed + episodes`), and the hazards carry `settings.egoSetup` {mode "causal", warmupFrames}.
struct LiveReplay {
    let golden: GoldenCase
    /// The stages run per frame: all of them, `output_frame` included (the Lab's hazards.json needs it).
    var stages: [Stage] = Stages.all

    struct Result {
        var runner: LiveRunner
        var state: RunState
        /// Frames skipped before the first ready one.
        var warmup: Int
        var events: JSONValue
        var hazards: JSONValue
    }

    /// Whether the case was captured through `CausalRunner` (its manifest has the runner switches).
    static func applies(_ g: GoldenCase) -> Bool { !g.manifest["runner"].isNull }

    static func corpusWarmup(_ g: GoldenCase) -> Int {
        let url = g.dir.appendingPathComponent("hazards.json")
        return (try? JSONValue.parse(Data(contentsOf: url)))?["settings"]["egoSetup"]["warmupFrames"].int ?? 0
    }

    /// The runner of the case (the manifest's switches).
    static func runner(_ g: GoldenCase, stages: [Stage]) -> LiveRunner {
        let sw = g.manifest["runner"]
        let r = LiveRunner(base: LiveRunnerTests.base(g), stages: stages, refresh: true,
                           incremental: sw["anchored"].bool ?? true, lidarProvider: g.inputs.lidar)
        r.arkitWalking = sw["arkit_walking"].bool ?? true
        r.arkitPanning = sw["arkit_panning"].bool ?? true
        r.planeFitWithLidar = sw["plane_fit_with_lidar"].bool ?? false
        return r
    }

    /// Runs the case; `afterStage` gets the stage, the run and frame state, and the frame's index in the case.
    func run(afterStage: ((Stage, RunState, FrameState, Int) -> Void)? = nil,
             perFrame: ((Int, LiveRunner, LiveRunner.Output) -> Void)? = nil) throws -> Result {
        let inp = golden.inputs
        let m = try #require(inp.motion, "\(golden.name): no motion track")
        let sens = try #require(inp.sensors, "\(golden.name): no sensors")
        let lead = inp.config.section("ego")["setupSensorLeadS"].double ?? 0.10
        let r = Self.runner(golden, stages: stages)
        let src = ReplayEgoSource(motion: m, sensors: sens)
        // the phone adds each ARKit pose as its frame arrives; the Lab reads them up to the frame's sensor cutoff
        let track: ARPoseTrack? = sens.count("arpose_t") > 0 ? ARPoseTrack() : nil
        r.arPose = track
        var warmup = 0
        var streamed: [SpeechEvent] = []
        for i in 0..<inp.times.count {
            let t = inp.times[i]
            let cut = t + lead
            let mi = LiveRunnerTests.motion(m, upTo: t)
            let si = LiveRunnerTests.sensors(sens, upTo: cut)
            if r.state == nil, !LiveRunner.ready(motion: mi, sensors: si) { warmup += 1; continue }
            if let track { track.feed(sens, upto: cut) }
            src.limit = t
            src.sensorLimit = cut
            let o = r.step(LiveRunnerTests.frame(inp, i), motion: mi, sensors: si, source: src,
                           afterStage: afterStage.map { cb in { st, s, f in cb(st, s, f, i) } })
            streamed += o.tones
            perFrame?(i, r, o)
        }
        let s = try #require(r.finish(), "\(golden.name): no frame ran")
        // the Lab's causal events: the speech so far, the tones streamed per frame, the beeps episodes of `finish`
        let kept = s.events.filter { $0["type"]?.string != "tone" }
        let ordered = (kept.filter { $0["type"]?.string != "beeps" } + streamed + kept.filter { $0["type"]?.string == "beeps" })
            .stableSorted { a, b in
                func key(_ e: SpeechEvent) -> (Double, Int, Int) {
                    let ty = e["type"]?.string ?? ""
                    return (e["t"]?.double ?? 0, ty != "speech" ? 1 : 0, ty != "beeps" ? 1 : 0)
                }
                return key(a) < key(b)
            }
        var events = s.eventsDoc
        events["events"] = .array(ordered.map(\.json))
        var hazards = s.hazardsDoc
        hazards["settings"]["egoSetup"] = jobj([("mode", .string("causal")), ("warmupFrames", jint(warmup))])
        return Result(runner: r, state: s, warmup: warmup, events: events, hazards: hazards)
    }
}

// MARK: - Comparison

enum Compare {
    static func close(_ a: Double, _ b: Double) -> Bool {
        if a.isNaN || b.isNaN { return a.isNaN && b.isNaN }
        if a.isInfinite || b.isInfinite { return a == b }
        return abs(a - b) <= max(1e-6, 1e-6 * abs(a))
    }

    /// A golden number / non-finite string as a Double.
    static func number(_ g: JSONValue) -> Double? {
        if let d = g.double { return d }
        switch g.string {
        case "NaN": return .nan
        case "Infinity": return .infinity
        case "-Infinity": return -.infinity
        default: return nil
        }
    }

    static func isDigest(_ g: JSONValue) -> Bool { !g["sha256"].isNull && !g["shape"].isNull && !g["dtype"].isNull }

    static func values(_ g: JSONValue, _ v: Canon, _ path: String, _ out: inout [String], _ floatSha: inout Int) {
        func fail(_ why: String) { out.append("\(path): \(why)") }
        switch v {
        case .null:
            if !g.isNull { fail("golden \(g.canonical.prefix(80)), Swift null") }
        case .bool(let b):
            if g.bool != b { fail("golden \(g.canonical.prefix(80)), Swift \(b)") }
        case .int(let i):
            guard let d = g.double else { return fail("golden \(g.canonical.prefix(80)), Swift \(i)") }
            if case .number(let tok) = g, Int(tok) != nil, Int(tok) != i { return fail("golden \(tok), Swift \(i)") }
            if !close(d, Double(i)) { fail("golden \(d), Swift \(i)") }
        case .double(let x):
            guard let d = number(g) else { return fail("golden \(g.canonical.prefix(80)), Swift \(x)") }
            if !close(d, x) { fail("golden \(d), Swift \(x) (diff \(x - d))") }
        case .string(let s):
            if g.string != s { fail("golden \(g.canonical.prefix(80)), Swift \"\(s)\"") }
        case .list(let a):
            guard let ga = g.array, ga.count == a.count else {
                return fail("golden \(g.canonical.prefix(80)), Swift list of \(a.count)")
            }
            for (k, (x, y)) in zip(ga, a).enumerated() { values(x, y, "\(path)[\(k)]", &out, &floatSha) }
        case .dict(let d):
            guard let items = g.items else { return fail("golden \(g.canonical.prefix(80)), Swift dict") }
            let gk = Set(items.map(\.key)), sk = Set(d.map(\.0))
            if gk != sk { return fail("keys golden \(gk.sorted()) vs Swift \(sk.sorted())") }
            for (k, x) in d { values(g[k], x, "\(path).\(k)", &out, &floatSha) }
        case .array(let shape, let dtype, let vals, let bytes):
            let count = shape.reduce(1, *)
            if count < 64 {
                // a nested list in C order
                var flat: [JSONValue] = []
                func walk(_ x: JSONValue) { if let a = x.array { a.forEach(walk) } else { flat.append(x) } }
                walk(g)
                guard flat.count == count else { return fail("golden list of \(flat.count), Swift array of \(count)") }
                for (k, (x, y)) in zip(flat, vals).enumerated() {
                    if dtype == "bool" {
                        if x.bool != (y != 0) { fail("[\(k)] golden \(x.canonical), Swift \(y != 0)") }
                    } else if let d = number(x), !close(d, y) {
                        fail("[\(k)] golden \(d), Swift \(y)")
                    }
                }
                return
            }
            guard isDigest(g) else { return fail("golden is not a digest: \(g.canonical.prefix(80))") }
            let gs = g["shape"].ints ?? []
            if gs != shape { return fail("shape golden \(gs), Swift \(shape)") }
            if g["dtype"].string != dtype { return fail("dtype golden \(g["dtype"].string ?? "?"), Swift \(dtype)") }
            let fin = vals.filter(\.isFinite)
            // numpy's mean of a float16 array: a float32 pairwise sum, divided, rounded to float16
            let mean = dtype == "float16" ? Double(Float16(NP16.pairwiseSum(fin.map(Float.init)[...]) / Float(fin.count)))
                : NP.mean(fin)
            let stats: [(String, Double?)] = fin.isEmpty ? [("mean", nil), ("min", nil), ("max", nil)]
                : [("mean", mean), ("min", fin.min()), ("max", fin.max())]
            for (k, x) in stats {
                let gv = g[k]
                if let x {
                    guard let d = number(gv) else { fail("\(k) golden \(gv.canonical), Swift \(x)"); continue }
                    if !close(d, x) { fail("\(k) golden \(d), Swift \(x)") }
                } else if !gv.isNull {
                    fail("\(k) golden \(gv.canonical), Swift none")
                }
            }
            let sha = SHA256.hash(data: Data(bytes)).map { String(format: "%02x", $0) }.joined()
            if sha != g["sha256"].string {
                if dtype.hasPrefix("float") { floatSha += 1 } else { fail("sha256 differs (\(dtype))") }
            }
        }
    }
}
