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

import CryptoKit
import Foundation
@testable import HackEye

// MARK: - Canonical values of the Swift state

/// A canonical value (contract section 2.1) on the Swift side.
indirect enum Canon {
    case null
    case bool(Bool)
    case int(Int)
    case double(Double)
    case string(String)
    case list([Canon])
    case dict([(String, Canon)])
    /// An ndarray: shape, numpy dtype name, values (widened) and the raw C-order bytes for the digest.
    case array(shape: [Int], dtype: String, values: [Double], bytes: [UInt8])

    static func opt(_ v: Double?) -> Canon { v.map { .double($0) } ?? .null }
    static func opt(_ v: String?) -> Canon { v.map { .string($0) } ?? .null }
    static func opt(_ v: Int?) -> Canon { v.map { .int($0) } ?? .null }
    static func opt(_ v: Bool?) -> Canon { v.map { .bool($0) } ?? .null }

    static func f64(_ a: [Double], shape: [Int]? = nil) -> Canon {
        var bytes = [UInt8]()
        bytes.reserveCapacity(a.count * 8)
        for v in a { withUnsafeBytes(of: v.bitPattern.littleEndian) { bytes.append(contentsOf: $0) } }
        return .array(shape: shape ?? [a.count], dtype: "float64", values: a, bytes: bytes)
    }

    static func i64(_ a: [Int], shape: [Int]? = nil) -> Canon {
        var bytes = [UInt8]()
        for v in a { withUnsafeBytes(of: Int64(v).littleEndian) { bytes.append(contentsOf: $0) } }
        return .array(shape: shape ?? [a.count], dtype: "int64", values: a.map(Double.init), bytes: bytes)
    }

    static func bools(_ a: [Bool], shape: [Int]? = nil) -> Canon {
        .array(shape: shape ?? [a.count], dtype: "bool", values: a.map { $0 ? 1 : 0 }, bytes: a.map { $0 ? 1 : 0 })
    }

    static func f64opt(_ a: [Double]?) -> Canon { a.map { f64($0) } ?? .null }

    /// A float16 array (values already rounded to half precision).
    static func f16(_ a: [Float], shape: [Int]) -> Canon {
        var bytes = [UInt8]()
        bytes.reserveCapacity(a.count * 2)
        for v in a { withUnsafeBytes(of: Float16(v).bitPattern.littleEndian) { bytes.append(contentsOf: $0) } }
        return .array(shape: shape, dtype: "float16", values: a.map(Double.init), bytes: bytes)
    }

    static func i32(_ a: [Int32], shape: [Int]) -> Canon {
        var bytes = [UInt8]()
        bytes.reserveCapacity(a.count * 4)
        for v in a { withUnsafeBytes(of: v.littleEndian) { bytes.append(contentsOf: $0) } }
        return .array(shape: shape, dtype: "int32", values: a.map(Double.init), bytes: bytes)
    }

    /// A config / JSON value as it is.
    static func json(_ v: JSONValue) -> Canon {
        switch v {
        case .null: return .null
        case .bool(let b): return .bool(b)
        case .string(let s): return .string(s)
        case .array(let a): return .list(a.map(json))
        case .object(let o): return .dict(o.keys.map { ($0, json(o[$0] ?? .null)) })
        default:
            if let i = v.int, case .number(let tok) = v, Int(tok) != nil { return .int(i) }
            return .opt(v.double)
        }
    }
}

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
        Pipeline().run(golden.inputs) { st, s, f in
            guard let byFrame = lines[st.name], let line = byFrame[f.i] else { return }
            if f.i != frame { frame = f.i; seen = [:] }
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
                Compare.values(gv, v, "\(key)[i=\(f.i)]", &out, &report.floatShaDiffs)
                report.checked += 1
                report.perStage[st.name, default: 0] += 1
                report.mismatches += out
            }
        }
        return report
    }
}

// MARK: - The Swift values of the S2 writes

enum SceneCanon {
    static func region(_ r: Region?, gh: Int, gw: Int) -> Canon {
        guard let r else { return .null }
        return .dict([("group", .string(r.group)), ("label", .string(r.label)),
                      ("mask", .bools(r.mask, shape: [gh, gw])), ("left", .f64(r.left)), ("right", .f64(r.right))])
    }

    static func gps(_ g: GpsState?) -> Canon {
        guard let g else { return .null }
        return .dict([("lat", .opt(g.lat)), ("lon", .opt(g.lon)), ("speedMps", .opt(g.speedMps)), ("dop", .double(g.dop)),
                      ("fix", .int(g.fix)), ("good", .bool(g.good))])
    }

    static func egoSens(_ e: EgoSens) -> Canon {
        guard e.present else { return .dict([]) }
        var d: [(String, Canon)] = [("pitchDeg", .opt(e.pitchDeg)), ("rollDeg", .opt(e.rollDeg)), ("gps", gps(e.gps))]
        if let v = e.rollCorrectDeg { d.append(("rollCorrectDeg", .double(v))) }
        if let v = e.horizonImageY { d.append(("horizonImageY", .double(v))) }
        if let v = e.pitchRateDegS { d.append(("pitchRateDegS", .double(v))) }
        return .dict(d)
    }

    /// The canonical value of a Python attribute name (frame state first, as the dumper), nil = not mapped yet.
    static func value(_ attr: String, _ s: RunState, _ f: FrameState) -> Canon? {
        switch attr {
        // surface_region
        case "adopted": return f.adopted.map { .list([.opt($0.old), .string($0.new), .bool($0.announce)]) } ?? .null
        case "group": return .opt(f.group)
        case "prev_group": return .opt(s.prevGroup)
        case "prev_left": return .f64opt(s.prevLeft)
        case "prev_right": return .f64opt(s.prevRight)
        case "region": return region(f.region, gh: s.gh, gw: s.gw)
        // surface_horizon
        case "first_t": return .opt(s.firstT)
        case "h_state": return .double(s.hState)
        case "horizon": return .double(s.horizon)
        case "last_estimate_t": return .double(s.lastEstimateT)
        case "raw": return .opt(f.raw)
        case "step": return .opt(f.step)
        case "target": return .opt(f.target)
        case "warm": return .opt(f.warm)
        // egosignals_lookup
        case "_roll": return .opt(f.roll)
        case "cad": return .f64opt(f.cad)
        case "cadence": return .opt(f.cadence)
        case "ego_pose": return .dict(f.egoPose.sorted { $0.key < $1.key }.map { ($0.key, .double($0.value)) })
        case "ego_sens": return egoSens(f.egoSens)
        case "flow_heading": return .opt(f.flowHeading)
        case "g_now": return gps(f.gNow)
        case "ground_visible": return .opt(f.groundVisible)
        case "hcum": return .f64opt(f.hcum)
        case "heading": return .opt(f.heading)
        case "j": return .opt(f.j)
        case "mt": return .f64opt(f.mt)
        case "pitch_now": return .opt(f.pitchNow)
        case "roll_now": return .opt(f.rollNow)
        case "stat": return f.stat.map { .bools($0) } ?? .null
        case "stationary": return .bool(f.stationary)
        case "step_len": return .double(s.stepLen)
        case "walk_cadence": return .opt(f.walkCadence)
        case "walk_src": return .opt(f.walkSrc)
        case "walk_yaw": return .double(f.walkYaw)
        // surface_crosswalk
        case "cw_change": return .opt(f.cwChange)
        default: return nil
        }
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
