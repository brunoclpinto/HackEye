//
//  StageRecordTests.swift
//  HackEyeTests
//
//  HKA26.3 A2: the stage record (`hackeye-stages/1`). The record's stage writes are compared with the golden corpus'
//  `stages/*.jsonl` (same encoder as the golden replay's `Canon`), the `.bin` must give back the grids the runner used,
//  and the writer must drop, not block, under a stalled sink.
//

import CoreML
import CryptoKit
import Foundation
import Testing
@testable import HackEye

/// An in-memory sink: lines and bin bytes in order, optionally stalled until released.
final class MemorySink: @unchecked Sendable {
    private let lock = NSLock()
    private(set) var lines: [Data] = []
    private(set) var bin = Data()
    let closed = DispatchSemaphore(value: 0)
    let gate = DispatchSemaphore(value: 0)
    var stalled = false

    var sink: StagesSink {
        StagesSink(
            line: { [self] d in
                if stalled { gate.wait() }
                lock.withLock { lines.append(d) }
            },
            bin: { [self] d in lock.withLock { bin.append(d) } },
            close: { [self] in closed.signal() })
    }

    func json() throws -> [JSONValue] { try lock.withLock { lines }.map { try JSONValue.parse($0) } }
}

@Suite("A2 stage record (hackeye-stages/1)", .serialized)
struct StageRecordTests {

    /// Runs a golden case through the live runner with the stage record's capture, and a writer into memory.
    struct Run {
        var records: [JSONValue] = []
        var bin = Data()
        var grids: [ClassGrid] = []
        var depths: [[Float]?] = []
        var lidars: [[Float]?] = []
        var captureMs: [Double] = []
        var totalMs: [Double] = []
        var unmapped: [String] = []
        var writerSeconds = 0.0
    }

    static func run(_ g: GoldenCase) throws -> Run {
        let inp = g.inputs
        let mem = MemorySink()
        let writer = StagesWriter(capacity: 1_000, sink: mem.sink)
        var out = Run()
        // HKA26.5 26.5.1: the live path the corpus was captured with (`LiveReplay`), the live stage list
        var cap = StageFrameCapture()
        var replay = LiveReplay(golden: g)
        replay.stages = LiveRunner.liveStages
        _ = try replay.run(afterStage: { st, s, f, _ in cap.after(st, s, f) }, perFrame: { i, _, o in
            let fr = LiveRunnerTests.frame(inp, i)
            out.captureMs.append(o.stageMs.first { $0.0 == "record" }?.1 ?? -1)
            out.totalMs.append(o.stageMs.reduce(0) { $0 + $1.1 })
            out.unmapped += cap.unmapped
            out.grids.append(fr.grid)
            out.depths.append(fr.depth)
            out.lidars.append(fr.lidar)
            writer.append(StageSnapshot(i: i, src: i, frameT: fr.t, t: fr.t, videoT: fr.t, stages: cap.stages, seg: fr.grid,
                                        depth: fr.depth, segRaw: nil, lidar: fr.lidar, lidarT: fr.lidar == nil ? nil : fr.t))
            if i % 6 == 5 { writer.drain() }  // keep the queued canonical values small
            cap = StageFrameCapture()
        })
        let t0 = Date()
        writer.finish(t: 0)
        mem.closed.wait()
        out.writerSeconds = Date().timeIntervalSince(t0)
        out.records = try mem.json()
        out.bin = mem.bin
        return out
    }

    /// `{"$same": key}` replaced by the value dumped under that key earlier in the frame.
    static func resolve(_ writes: [(stage: String, attr: String, value: JSONValue)]) -> [String: JSONValue] {
        var seen: [String: JSONValue] = [:]
        for (st, a, v) in writes {
            let key = "\(st).\(a)"
            if let ref = v["$same"].string { seen[key] = seen[ref] ?? .null } else { seen[key] = v }
        }
        return seen
    }

    /// Numbers within max(1e-6, 1e-6 |v|), everything else exact; the sha256 of a float digest is informational.
    static func matches(_ g: JSONValue, _ v: JSONValue) -> Bool {
        if let ga = g.array, let va = v.array { return ga.count == va.count && zip(ga, va).allSatisfy { matches($0, $1) } }
        if let gi = g.items, let vi = v.items {
            guard Set(gi.map(\.key)) == Set(vi.map(\.key)) else { return false }
            let digest = Compare.isDigest(g)
            let floaty = g["dtype"].string?.hasPrefix("float") ?? false
            return gi.allSatisfy { (k, x) in
                if digest, floaty, k == "sha256" { return true }
                return matches(x, v[k])
            }
        }
        if let a = Compare.number(g), let b = Compare.number(v), g.string == nil || v.string == nil || g.string == v.string {
            return Compare.close(a, b)
        }
        return g == v
    }

    @Test("The record's stage writes equal the golden corpus (same encoder)", arguments: S2SceneTests.cases)
    func recordEqualsCorpus(_ name: String) throws {
        let g = try GoldenCase(name)
        let run = try Self.run(g)
        let stride = g.manifest["stageStride"].int ?? 1
        // `detection.j` is the index into the depth series: the live runner holds one map, so it is always 0 (not the batch's i)
        let skipped = Set(g.manifest["skipped"].items?.map(\.key) ?? []).union(["detection.j"])
        #expect(run.unmapped.isEmpty, "\(name): writes with no Swift value: \(run.unmapped)")
        var corpus: [String: [Int: JSONValue]] = [:]
        for st in LiveRunner.liveStages { if let l = try g.stageLines(st.name) { corpus[st.name] = l } }
        var attrs = 0, exact = 0
        var bad: [String] = []
        for rec in run.records where rec["type"].string == "frame" {
            let i = try #require(rec["i"].int)
            guard i % stride == 0 else { continue }
            var mine: [(stage: String, attr: String, value: JSONValue)] = []
            for (st, w) in rec["stages"].items ?? [] { for (a, v) in w.items ?? [] where !skipped.contains("\(st).\(a)") { mine.append((st, a, v)) } }
            var gold: [(stage: String, attr: String, value: JSONValue)] = []
            for st in LiveRunner.liveStages {
                guard let line = corpus[st.name]?[i] else { continue }
                for (a, v) in line["writes"].items ?? [] where !skipped.contains("\(st.name).\(a)") { gold.append((st.name, a, v)) }
            }
            let m = Self.resolve(mine), c = Self.resolve(gold)
            // a different set of written attributes is a difference too, and the attributes both have are still compared
            let keyDiff = Set(m.keys).symmetricDifference(Set(c.keys))
            if !keyDiff.isEmpty { bad.append("i=\(i): keys differ \(keyDiff.sorted())") }
            for (k, gv) in c {
                attrs += 1
                guard let mv = m[k] else { continue }
                if gv.canonical == mv.canonical { exact += 1 }
                else if !Self.matches(gv, mv) { bad.append("i=\(i) \(k)") }
            }
        }
        #expect(attrs > 0)
        #expect(bad.isEmpty, "\(name): \(bad.count) differ: \(bad.prefix(15))")
        func p50(_ a: [Double]) -> Double { a.isEmpty ? 0 : a.sorted()[a.count / 2] }
        print("STAGES|\(name)|\(attrs) attrs compared, \(exact) identical as text, rest within 1e-6; capture p50 "
              + "\(String(format: "%.2f", p50(run.captureMs))) ms of \(String(format: "%.1f", p50(run.totalMs))) ms per frame; "
              + "writer drained \(run.records.count - 1) frames in \(String(format: "%.2f", run.writerSeconds)) s, "
              + "\(run.bin.count / 1024) KiB bin")
    }

    @Test("The bin gives back the grids the runner used; the end line counts")
    func binRoundTrips() throws {
        let g = try GoldenCase("t0003-0015__lidar")
        let run = try Self.run(g)
        let frames = run.records.filter { $0["type"].string == "frame" }
        #expect(frames.count == g.inputs.times.count)
        var expectOffset = 0
        for (k, rec) in frames.enumerated() {
            let off = try #require(rec["binOffset"].int), len = try #require(rec["binLength"].int)
            #expect(off == expectOffset)
            expectOffset += len
            let seg = try #require(rec["seg"].ints)
            let grid = run.grids[k]
            #expect(seg == [grid.height, grid.width])
            let chunk = run.bin.subdata(in: off..<(off + len))
            #expect(Array(chunk.prefix(grid.data.count)) == grid.data)
            let d = try #require(run.depths[k])
            #expect(rec["depth"].ints == StageRecordSpec.depthShape)
            let lid = run.lidars[k]
            let depthBytes = chunk.dropFirst(grid.data.count)
            #expect(depthBytes.count == d.count * 2 + (lid?.count ?? 0) * 2)
            let bytes = Array(depthBytes)
            for j in 0..<d.count {
                let bits = UInt16(bytes[2 * j]) | UInt16(bytes[2 * j + 1]) << 8   // little endian
                let v = Float(Float16(bitPattern: bits))
                #expect(v.bitPattern == Float(Float16(d[j])).bitPattern || (v.isNaN && d[j].isNaN))
            }
            // HKA26.5 26.5.2: the LiDAR grid the runner was handed, after the depth
            #expect(rec["lidar"].ints == (lid == nil ? nil : StageRecordSpec.depthShape))
            if let lid {
                for j in 0..<lid.count {
                    let o = 2 * (d.count + j)
                    let bits = UInt16(bytes[o]) | UInt16(bytes[o + 1]) << 8
                    #expect(bits == (lid[j].isNaN ? 0x7E00 : Float16(lid[j]).bitPattern))
                }
            }
        }
        let end = try #require(run.records.last)
        #expect(end["type"].string == "end")
        #expect(end["frames"].int == frames.count && end["dropped"].int == 0 && end["bytes"].int == run.bin.count)
    }

    @Test("The writer drops and counts under a stalled sink, and never blocks")
    func writerDropsWhenStalled() throws {
        let mem = MemorySink()
        mem.stalled = true
        let writer = StagesWriter(capacity: 2, sink: mem.sink)
        let snap = StageSnapshot(i: 0, src: 0, frameT: 1, t: 1, videoT: 1,
                                 stages: [("surface_region", [("group", .string("road"))])],
                                 seg: ClassGrid(width: 2, height: 2, data: [1, 2, 3, 4]), depth: nil, segRaw: nil)
        let start = Date()
        var accepted = 0
        for _ in 0..<10 { if writer.append(snap) { accepted += 1 } }
        #expect(Date().timeIntervalSince(start) < 0.5, "append must not wait for the sink")
        #expect(accepted == 2 && writer.droppedCount == 8)
        #expect(!writer.admit(), "a full queue refuses before a snapshot is built")
        #expect(writer.droppedCount == 9)
        mem.stalled = false
        for _ in 0..<2 { mem.gate.signal() }
        writer.finish(t: 2)
        mem.closed.wait()
        let lines = try mem.json()
        #expect(lines.filter { $0["type"].string == "frame" }.count == 2)
        let end = try #require(lines.last)
        #expect(end["frames"].int == 2 && end["dropped"].int == 9)
        #expect(end["maxPending"].int == 2, "the high-water mark is the capacity the stalled queue filled")
        #expect(mem.bin.count == 2 * 4)
    }

    @Test("HKA26.5 26.5.4: the default capacity is 16; maxPending stays at 1 for a writer that keeps up")
    func writerCapacityAndHighWater() throws {
        #expect(StagesWriter.defaultCapacity == 16)
        let url = FileManager.default.temporaryDirectory.appendingPathComponent("stages-\(UUID().uuidString).stages.jsonl")
        let fileWriter = try StagesWriter(url: url)
        #expect(fileWriter.capacityLimit == 16)
        fileWriter.finish(t: 0)
        let mem = MemorySink()
        let writer = StagesWriter(capacity: 16, sink: mem.sink)
        let snap = StageSnapshot(i: 0, src: 0, frameT: 1, t: 1, videoT: 1, stages: [], seg: ClassGrid(width: 1, height: 1, data: [0]),
                                 depth: nil, segRaw: nil)
        for _ in 0..<5 { writer.append(snap); writer.drain() }
        #expect(writer.maxPendingCount == 1 && writer.droppedCount == 0)
        writer.finish(t: 1)
        mem.closed.wait()
        let end = try #require(try mem.json().last)
        #expect(end["type"].string == "end" && end["maxPending"].int == 1 && end["dropped"].int == 0 && end["frames"].int == 5)
    }

    @Test("A frame line carries the $same reference for a repeated big value, and the raw seg digest")
    func sameAndRawDigest() throws {
        let big = Canon.list((0..<100).map { .int($0) })
        let a = try MLMultiArray(shape: [1, 2, 3, 4], dataType: .float32)
        for k in 0..<24 { a[k] = NSNumber(value: Float(k) - 5) }
        let snap = StageSnapshot(i: 3, src: 7, frameT: 1.5, t: 2.5, videoT: 1, stages: [("a", [("x", big)]), ("b", [("y", big)])],
                                 seg: ClassGrid(width: 1, height: 1, data: [9]), depth: nil, segRaw: RawSegOutput(a))
        let (line, bin) = StageLineEncoder.encode(snap, binOffset: 100)
        let v = try JSONValue.parse(line)
        #expect(v["i"].int == 3 && v["src"].int == 7 && v["binOffset"].int == 100 && v["binLength"].int == 1)
        #expect(bin == Data([9]))
        #expect(v["stages"]["b"]["y"]["$same"].string == "a.x")
        let raw = v["segRaw"]
        #expect(raw["shape"].ints == [1, 2, 3, 4] && raw["dtype"].string == "float32" && raw["min"].double == -5 && raw["max"].double == 18)
        var bytes = [UInt8]()
        for k in 0..<24 { withUnsafeBytes(of: (Float(k) - 5).bitPattern.littleEndian) { bytes.append(contentsOf: $0) } }
        #expect(raw["sha256"].string == CanonJSON.hex(SHA256.hash(data: bytes)))
        // a padded (strided) output digests the same logical array
        let strides: [NSNumber] = [48, 24, 8, 1]
        let backing = UnsafeMutablePointer<Float>.allocate(capacity: 48)
        defer { backing.deallocate() }
        backing.initialize(repeating: -999, count: 48)
        for c in 0..<2 { for y in 0..<3 { for x in 0..<4 { backing[c * 24 + y * 8 + x] = Float(c * 12 + y * 4 + x) - 5 } } }
        let padded = try MLMultiArray(dataPointer: backing, shape: [1, 2, 3, 4], dataType: .float32, strides: strides, deallocator: nil)
        var out = [UInt8]()
        StageLineEncoder.digest(padded, into: &out)
        #expect(try JSONValue.parse(Data(out))["sha256"].string == raw["sha256"].string)
    }

    // MARK: - HKA26.5 26.5.2: the LiDAR grid

    @Test("The NaN of a LiDAR cell is the float16 quiet NaN 0x7E00")
    func lidarNaNBits() {
        #expect(Float16(Float.nan).bitPattern == 0x7E00)
        #expect(StageRecordSpec.lidarNaNBits == 0x7E00)
    }

    /// The float16 little-endian values of `bytes`.
    private static func float16s(_ bytes: [UInt8]) -> [UInt16] {
        stride(from: 0, to: bytes.count, by: 2).map { UInt16(bytes[$0]) | UInt16(bytes[$0 + 1]) << 8 }
    }

    @Test("Round trip: seg, depth then LiDAR in the bin; lidar shape and lidarT in the line; NaN kept")
    func lidarRoundTrip() throws {
        let n = StageRecordSpec.depthShape.reduce(1, *)
        let depth = (0..<n).map { Float($0 % 50) * 0.25 }
        // a negative-sign NaN and a signalling-looking payload too: both must come out as 0x7E00
        var lidar = (0..<n).map { $0 % 7 == 0 ? Float.nan : 0.5 + Float($0 % 400) * 0.03125 }
        lidar[1] = -Float.nan
        lidar[2] = Float(bitPattern: 0x7FA0_0001)
        let seg = ClassGrid(width: 3, height: 2, data: [1, 2, 3, 4, 5, 6])
        let snap = StageSnapshot(i: 1, src: 2, frameT: 10, t: 10.1, videoT: 0.5, stages: [], seg: seg, depth: depth, segRaw: nil,
                                 lidar: lidar, lidarT: 9.987654321)
        let (line, bin) = StageLineEncoder.encode(snap, binOffset: 0)
        let v = try JSONValue.parse(line)
        #expect(v["lidar"].ints == StageRecordSpec.depthShape)
        #expect(v["lidarT"].double == 9.987654321)
        #expect(v["depth"].ints == StageRecordSpec.depthShape)
        #expect(v["binLength"].int == bin.count)
        #expect(bin.count == seg.data.count + 2 * n + 2 * n)
        let bytes = [UInt8](bin)
        #expect(Array(bytes.prefix(seg.data.count)) == seg.data)
        let d = Self.float16s(Array(bytes[seg.data.count..<(seg.data.count + 2 * n)]))
        let l = Self.float16s(Array(bytes[(seg.data.count + 2 * n)...]))
        for j in 0..<n {
            #expect(d[j] == Float16(depth[j]).bitPattern)
            if lidar[j].isNaN { #expect(l[j] == 0x7E00, "cell \(j)") } else { #expect(l[j] == Float16(lidar[j]).bitPattern) }
        }
    }

    @Test("A frame without LiDAR writes null and no LiDAR bytes")
    func lidarAbsent() throws {
        let n = StageRecordSpec.depthShape.reduce(1, *)
        let seg = ClassGrid(width: 1, height: 1, data: [7])
        let withDepth = StageSnapshot(i: 0, src: 0, frameT: 1, t: 1, videoT: 0, stages: [], seg: seg,
                                      depth: [Float](repeating: 1, count: n), segRaw: nil)
        let (line, bin) = StageLineEncoder.encode(withDepth, binOffset: 0)
        let v = try JSONValue.parse(line)
        #expect(v["lidar"].isNull && v["lidarT"].isNull)
        #expect(line.range(of: Data("\"lidar\":null,\"lidarT\":null".utf8)) != nil)
        #expect(bin.count == 1 + 2 * n && v["binLength"].int == bin.count)
    }

    @Test("The header lists the lidar bin block after depth; old keys unchanged")
    func lidarHeader() throws {
        let h = StagesHeader(name: "x", configSha256: "s", labVersion: "v", poseSource: nil)
        #expect(h.spec == "hackeye-stages/1")
        let v = try JSONValue.parse(JSONEncoder().encode(h))
        let lid = v["bin"]["lidar"]
        #expect(lid["dtype"].string == "float16" && lid["shape"].ints == StageRecordSpec.depthShape)
        #expect(lid["layout"].string == "row-major little-endian, metres, NaN = none; after depth")
        #expect(v["bin"]["depth"]["layout"].string == "row-major little-endian, metres, NaN = none")
        #expect(v["bin"]["seg"]["dtype"].string == "uint8")
    }

    @Test("The debug switch is on unless turned off")
    func debugSwitch() {
        let d = UserDefaults(suiteName: "StageRecordTests")!
        d.removePersistentDomain(forName: "StageRecordTests")
        #expect(StageRecordSwitch.isOn(d))
        d.set(false, forKey: StageRecordSwitch.key)
        #expect(!StageRecordSwitch.isOn(d))
        d.removePersistentDomain(forName: "StageRecordTests")
    }
}
