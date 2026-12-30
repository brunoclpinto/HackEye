//
//  StageRecord.swift
//  HackEye
//
//  HKA26.3 A2: `<name>.stages.jsonl` + `<name>.stages.bin` (spec `hackeye-stages/1`, `common/docs/device-parity.md`
//  section 4.4): per analysed frame, every stage's `writes` in the canonical form of the golden corpus, the seg class
//  grid as `setup()` received it, the stored depth grid and (HKA26.5 26.5.2) the LiDAR grid the runner was handed.
//
//  Cost split (v26.4.9). On the analysis thread: `StageFrameCapture.after` freezes each stage's writes right after the
//  stage ran (`StageValue.snapshot`: value types kept, mutable items / tracks / regions copied; cheap scalars built at
//  once). On the writer's background queue: the `Canon` values of the costly writes, the JSON text, the `$same`
//  references, every sha256 / digest (including the model's raw seg output) and the file writes. The writer never blocks the caller:
//  a bounded queue, a frame is dropped and counted when it is full.
//

import CoreML
import CryptoKit
import Foundation

// MARK: - The debug switch

/// A hidden switch (no UI): UserDefaults key `debug.stageRecord`, default on. `defaults write <bundle id> debug.stageRecord
/// -bool NO` or the launch argument `-debug.stageRecord NO` turns the stage record off. The project has no other
/// debug / developer switch since DevDebug was removed in v26.1.
public nonisolated enum StageRecordSwitch {
    public static let key = "debug.stageRecord"
    /// `bool(forKey:)` also reads a launch argument (`-debug.stageRecord NO` arrives as the string "NO").
    public static func isOn(_ defaults: UserDefaults = .standard) -> Bool {
        defaults.object(forKey: key) == nil ? true : defaults.bool(forKey: key)
    }
}

// MARK: - Records

public nonisolated enum StageRecordSpec {
    public static let spec = "hackeye-stages/1"
    /// Attributes the record never writes, with the reason (the corpus' `skipped`, plus `output_frame`).
    public static let skipped: [String: String] = [
        "worldtracks._t_wt": "wall-clock timer (time.perf_counter), not part of the result",
        "detection.geo": "engine object engine.core.groundgeom.Geometry",
        "output_frame": "not run live (it only builds the Lab's hazards.json)",
    ]
    /// Attributes written as `null` while the engine object is absent (no LiDAR depth scale) and left out while it
    /// exists, as in the corpus (`skipped` of the lidar cases only).
    public static let skippedWhenObject: [String: String] = [
        "egostate_pathchange.dscale": "engine object engine.depthscale.scale.DepthScale (null when absent)",
        "egostate_pathchange.gait_check": "engine object engine.depthscale.scale.DepthScale (null when absent)",
    ]
    public static let depthShape = [68, 120]
    /// The float16 bits of a LiDAR cell without a value (`Float16(Float.nan).bitPattern`).
    public static let lidarNaNBits: UInt16 = 0x7E00

    /// Stage name -> the `writes` attributes the record dumps, in the stage's order.
    public static func recordedStages(_ stages: [Stage] = LiveRunner.liveStages) -> [(name: String, writes: [String])] {
        stages.compactMap { st in
            let w = st.writes.filter { skipped["\(st.name).\($0)"] == nil }
            return w.isEmpty ? nil : (st.name, w)
        }
    }
}

public nonisolated struct StagesHeader: Codable, Sendable, Equatable {
    public struct StageEntry: Codable, Sendable, Equatable {
        public var name: String
        public var writes: [String]
    }
    public struct BinGrid: Codable, Sendable, Equatable {
        public var dtype: String
        /// [rows, cols]; the seg grid's rows follow the video aspect (`seg` in each frame line), so nil there.
        public var shape: [Int]?
        public var layout: String
    }
    public struct Canonical: Codable, Sendable, Equatable {
        public var listMax = CanonJSON.digestFrom - 1
        public var sameMinChars = CanonJSON.sameMinChars
    }
    public var type = "header"
    public var spec = StageRecordSpec.spec
    public var name: String
    public var configSha256: String
    public var labVersion: String
    public var poseSource: String?
    public var stages: [StageEntry]
    public var skipped: [String: String]
    public var bin: [String: BinGrid] = [
        "seg": .init(dtype: "uint8", shape: nil, layout: "row-major, 240 columns, rows per frame line `seg`"),
        "depth": .init(dtype: "float16", shape: StageRecordSpec.depthShape, layout: "row-major little-endian, metres, NaN = none"),
        // HKA26.5 26.5.2: readers that do not know the key skip it (the frame line's offsets are explicit)
        "lidar": .init(dtype: "float16", shape: StageRecordSpec.depthShape,
                       layout: "row-major little-endian, metres, NaN = none; after depth"),
    ]
    public var canonical = Canonical()
    public var segRaw = "model output digest {shape, dtype, mean, min, max, sha256} of the logits, key `segRaw` in each frame line"
    public var segment: SidecarSegment?

    enum CodingKeys: String, CodingKey {
        case type, spec, name, configSha256, labVersion, poseSource, stages, skipped, bin, canonical, segRaw, segment
    }

    public init(name: String, configSha256: String, labVersion: String, poseSource: String?, stages: [Stage] = LiveRunner.liveStages,
                segment: SidecarSegment? = nil) {
        self.name = name
        self.configSha256 = configSha256
        self.labVersion = labVersion
        self.poseSource = poseSource
        self.stages = StageRecordSpec.recordedStages(stages).map { .init(name: $0.name, writes: $0.writes) }
        self.skipped = StageRecordSpec.skipped.merging(StageRecordSpec.skippedWhenObject) { a, _ in a }
        self.segment = segment
    }
}

public nonisolated struct StagesEnd: Codable, Sendable, Equatable {
    public var type = "end"
    public var t: Double
    /// Frame lines written.
    public var frames: Int
    /// Frames dropped because the writer was behind.
    public var dropped: Int
    /// Bytes written to the `.bin`.
    public var bytes: Int
    /// HKA26.5 26.5.4: the most frames that waited in the writer's queue at once (its high-water mark).
    public var maxPending: Int = 0
}

/// The model's raw seg output (the logits), kept by reference until the writer's queue digests it.
public nonisolated struct RawSegOutput: @unchecked Sendable {
    public let array: MLMultiArray
    public init(_ array: MLMultiArray) { self.array = array }
}

/// One analysed frame, ready for the writer: value types and references only.
public nonisolated struct StageSnapshot: @unchecked Sendable {
    public var i: Int
    public var src: Int
    public var frameT: Double
    public var t: Double
    /// Seconds on the run's video clock (the corpus' `t`).
    public var videoT: Double
    public var stages: [(stage: String, writes: [(String, StageValue)])]
    public var seg: ClassGrid
    /// The stored depth grid (float16 values widened), 68 x 120, or nil.
    public var depth: [Float]?
    public var segRaw: RawSegOutput?
    /// HKA26.5 26.5.2: the LiDAR grid handed to `runner.step` (68 x 120, metres, NaN = none), or nil without LiDAR.
    public var lidar: [Float]?
    /// The host time (s) of the depth frame that grid came from.
    public var lidarT: Double?

    public init(i: Int, src: Int, frameT: Double, t: Double, videoT: Double, stages: [(stage: String, writes: [(String, Canon)])],
                seg: ClassGrid, depth: [Float]?, segRaw: RawSegOutput?, lidar: [Float]? = nil, lidarT: Double? = nil) {
        self.init(i: i, src: src, frameT: frameT, t: t, videoT: videoT,
                  values: stages.map { ($0.stage, $0.writes.map { ($0.0, StageValue.ready($0.1)) }) },
                  seg: seg, depth: depth, segRaw: segRaw, lidar: lidar, lidarT: lidarT)
    }

    public init(i: Int, src: Int, frameT: Double, t: Double, videoT: Double, values: [(stage: String, writes: [(String, StageValue)])],
                seg: ClassGrid, depth: [Float]?, segRaw: RawSegOutput?, lidar: [Float]? = nil, lidarT: Double? = nil) {
        self.i = i; self.src = src; self.frameT = frameT; self.t = t; self.videoT = videoT
        self.stages = values; self.seg = seg; self.depth = depth; self.segRaw = segRaw
        self.lidar = lidar; self.lidarT = lidarT
    }
}

// MARK: - Analysis thread

/// Collects one frame's stage writes. `after` is the `LiveRunner.step` observer; it runs on the analysis thread.
public nonisolated final class StageFrameCapture: @unchecked Sendable {
    /// The frozen writes (the `Canon` of the costly ones is built by whoever reads `stages` or encodes the snapshot).
    public private(set) var values: [(stage: String, writes: [(String, StageValue)])] = []
    public private(set) var unmapped: [String] = []

    public init() {}

    /// The writes as `Canon` values (builds them: tests; the writer builds them on its own queue).
    public var stages: [(stage: String, writes: [(String, Canon)])] {
        values.map { ($0.stage, $0.writes.map { ($0.0, $0.1.build()) }) }
    }

    public func after(_ st: Stage, _ s: RunState, _ f: FrameState) {
        var writes: [(String, StageValue)] = []
        for attr in st.writes {
            let key = "\(st.name).\(attr)"
            if StageRecordSpec.skipped[key] != nil { continue }
            guard let v = StageValue.snapshot(attr, s, f) else {
                unmapped.append(key)
                continue
            }
            // an engine object has no stable value: left out; absent it is `null`, as the corpus has it
            // (those two are scalar writes, built at once)
            if StageRecordSpec.skippedWhenObject[key] != nil, case .ready(let c) = v, case .string = c { continue }
            writes.append((attr, v))
        }
        if !writes.isEmpty { values.append((st.name, writes)) }
    }
}

// MARK: - Line encoder (writer queue)

public nonisolated enum StageLineEncoder {
    /// The `frame` line (with its newline) and the bytes to append to the `.bin`, at `binOffset`.
    public static func encode(_ snap: StageSnapshot, binOffset: Int) -> (line: Data, bin: Data) {
        var bin = Data(capacity: snap.seg.data.count + 4 * StageRecordSpec.depthShape.reduce(1, *))
        bin.append(contentsOf: snap.seg.data)
        if let d = snap.depth {
            var bits = [UInt16](repeating: 0, count: d.count)
            for k in 0..<d.count { bits[k] = Float16(d[k]).bitPattern.littleEndian }
            bits.withUnsafeBytes { bin.append(contentsOf: $0) }
        }
        // HKA26.5 26.5.2: the LiDAR grid after the depth, float16, every NaN as the quiet NaN 0x7E00
        if let l = snap.lidar {
            var bits = [UInt16](repeating: 0, count: l.count)
            for k in 0..<l.count { bits[k] = (l[k].isNaN ? StageRecordSpec.lidarNaNBits : Float16(l[k]).bitPattern).littleEndian }
            bits.withUnsafeBytes { bin.append(contentsOf: $0) }
        }
        var o = [UInt8]()
        o.reserveCapacity(1 << 16)
        func put(_ s: String) { o.append(contentsOf: s.utf8) }
        put("{\"type\":\"frame\",\"i\":\(snap.i),\"src\":\(snap.src),\"frameT\":")
        CanonJSON.double(snap.frameT, into: &o)
        put(",\"t\":"); CanonJSON.double(snap.t, into: &o)
        put(",\"videoT\":"); CanonJSON.double(snap.videoT, into: &o)
        put(",\"binOffset\":\(binOffset),\"binLength\":\(bin.count),\"seg\":[\(snap.seg.height),\(snap.seg.width)],\"depth\":")
        put(snap.depth == nil ? "null" : "[\(StageRecordSpec.depthShape[0]),\(StageRecordSpec.depthShape[1])]")
        put(",\"lidar\":")
        put(snap.lidar == nil ? "null" : "[\(StageRecordSpec.depthShape[0]),\(StageRecordSpec.depthShape[1])]")
        put(",\"lidarT\":")
        if let lt = snap.lidarT { CanonJSON.double(lt, into: &o) } else { put("null") }
        put(",\"segRaw\":")
        if let raw = snap.segRaw { digest(raw.array, into: &o) } else { put("null") }
        put(",\"stages\":{")
        var seen: [[UInt8]: String] = [:]
        for (si, st) in snap.stages.enumerated() {
            if si > 0 { o.append(0x2C) }
            CanonJSON.string(st.stage, into: &o)
            put(":{")
            for (ai, (attr, value)) in st.writes.enumerated() {
                if ai > 0 { o.append(0x2C) }
                CanonJSON.string(attr, into: &o)
                o.append(0x3A)
                var text = [UInt8]()
                CanonJSON.encode(value.build(), into: &text)
                let key = "\(st.stage).\(attr)"
                // length in characters, as the corpus writer counts
                let chars = text.reduce(0) { $0 + (($1 & 0xC0) == 0x80 ? 0 : 1) }
                if chars >= CanonJSON.sameMinChars, let first = seen[text] {
                    put("{\"$same\":"); CanonJSON.string(first, into: &o); o.append(0x7D)
                } else {
                    if chars >= CanonJSON.sameMinChars { seen[text] = key }
                    o.append(contentsOf: text)
                }
            }
            o.append(0x7D)
        }
        put("}}\n")
        return (Data(o), bin)
    }

    /// The digest {shape, dtype, mean, min, max, sha256} of a Core ML output in C order (the array may be strided).
    static func digest(_ a: MLMultiArray, into out: inout [UInt8]) {
        let shape = a.shape.map(\.intValue), strides = a.strides.map(\.intValue)
        let dtype = a.dataType == .float16 ? "float16" : a.dataType == .double ? "float64" : "float32"
        let n = shape.reduce(1, *)
        let size = a.dataType == .float16 ? 2 : a.dataType == .double ? 8 : 4
        var hasher = SHA256()
        var sum = 0.0, lo = Double.infinity, hi = -Double.infinity, count = 0
        let inner = shape.last ?? 1, innerStride = strides.last ?? 1
        let rows = inner > 0 ? n / inner : 0
        var rowBuf = [UInt8](repeating: 0, count: inner * size)
        let base = UnsafeRawPointer(a.dataPointer)
        for r in 0..<rows {
            // the element offset of row r: unravel the leading dimensions
            var rem = r, off = 0
            for d in stride(from: shape.count - 2, through: 0, by: -1) {
                off += (rem % shape[d]) * strides[d]
                rem /= shape[d]
            }
            rowBuf.withUnsafeMutableBytes { dst in
                for x in 0..<inner {
                    let src = base + (off + x * innerStride) * size
                    dst.baseAddress!.advanced(by: x * size).copyMemory(from: src, byteCount: size)
                }
                for x in 0..<inner {
                    let v: Double
                    switch size {
                    case 2: v = Double(Float(Float16(bitPattern: dst.load(fromByteOffset: x * 2, as: UInt16.self))))
                    case 8: v = dst.load(fromByteOffset: x * 8, as: Double.self)
                    default: v = Double(dst.load(fromByteOffset: x * 4, as: Float.self))
                    }
                    if v.isFinite { sum += v; if v < lo { lo = v }; if v > hi { hi = v }; count += 1 }
                }
                hasher.update(bufferPointer: UnsafeRawBufferPointer(dst))
            }
        }
        let st: (mean: Double, min: Double, max: Double)? = count > 0 ? (sum / Double(count), lo, hi) : nil
        CanonJSON.digestObject(shape: shape, dtype: dtype, stats: st, sha256: CanonJSON.hex(hasher.finalize()), into: &out)
    }
}

// MARK: - Writer

/// What the writer's sink receives. A test sink stalls or records; the file sink appends.
public nonisolated struct StagesSink: Sendable {
    public var line: @Sendable (Data) -> Void
    public var bin: @Sendable (Data) -> Void
    public var close: @Sendable () -> Void

    public init(line: @escaping @Sendable (Data) -> Void, bin: @escaping @Sendable (Data) -> Void,
                close: @escaping @Sendable () -> Void) {
        self.line = line; self.bin = bin; self.close = close
    }

    public static func files(jsonl: URL, bin: URL) throws -> StagesSink {
        for u in [jsonl, bin] {
            guard FileManager.default.createFile(atPath: u.path, contents: nil) else {
                throw CocoaError(.fileWriteUnknown, userInfo: [NSFilePathErrorKey: u.path])
            }
        }
        let lineHandle = try FileHandle(forWritingTo: jsonl), binHandle = try FileHandle(forWritingTo: bin)
        return StagesSink(
            line: { try? lineHandle.write(contentsOf: $0) }, bin: { try? binHandle.write(contentsOf: $0) },
            close: { try? lineHandle.synchronize(); try? lineHandle.close(); try? binHandle.synchronize(); try? binHandle.close() })
    }
}

/// Never blocks the caller: a frame goes to a serial background queue and, when `capacity` frames already wait,
/// it is dropped and counted (`dropped` in the `end` line). The JSON, the digests and the writes all happen on the queue.
/// HKA26.5 26.5.4: the default capacity is 16 (was 4, which dropped frames on 0063 and 0066 walks); a queued snapshot is
/// about 0.2 MB, so the worst case holds about 3 MB. The `end` line reports the queue's high-water mark (`maxPending`).
public nonisolated final class StagesWriter: @unchecked Sendable {
    public static let defaultCapacity = 16
    private let queue = DispatchQueue(label: "hackeye.stages.writer", qos: .utility)
    private let capacity: Int
    private let sink: StagesSink
    private let lock = NSLock()
    // `lock`: callers' view.
    private var pending = 0
    private var maxPending = 0
    private var dropped = 0
    private var finished = false
    // writer queue only
    private var offset = 0
    private var written = 0
    // `lock`: the queue's cost (building the `Canon` values, the JSON, the digests, the writes), ms
    private var encodeMsTotal = 0.0
    private var encodeMsMax = 0.0
    private var encodedFrames = 0

    public convenience init(url: URL, capacity: Int = StagesWriter.defaultCapacity) throws {
        try self.init(
            capacity: capacity, sink: .files(jsonl: url, bin: url.deletingPathExtension().appendingPathExtension("bin")))
    }

    public init(capacity: Int, sink: StagesSink) {
        self.capacity = max(1, capacity)
        self.sink = sink
    }

    public func writeHeader(_ header: StagesHeader) {
        guard let data = try? JSONLineFile.encodeLine(header) else { return }
        queue.async { [sink] in sink.line(data) }
    }

    /// Before building a snapshot: false (and the drop counted) when the queue is full.
    public func admit() -> Bool {
        lock.withLock {
            if finished { return false }
            if pending >= capacity { dropped += 1; return false }
            return true
        }
    }

    /// Returns at once. False when the frame was dropped.
    @discardableResult
    public func append(_ snap: StageSnapshot) -> Bool {
        let ok = lock.withLock { () -> Bool in
            if finished { return false }
            if pending >= capacity { dropped += 1; return false }
            pending += 1
            maxPending = max(maxPending, pending)
            return true
        }
        guard ok else { return false }
        queue.async { [self] in
            let t0 = DispatchTime.now().uptimeNanoseconds
            let (line, bin) = StageLineEncoder.encode(snap, binOffset: offset)
            sink.bin(bin)
            sink.line(line)
            offset += bin.count
            written += 1
            let ms = Double(DispatchTime.now().uptimeNanoseconds - t0) / 1e6
            lock.withLock { pending -= 1; encodedFrames += 1; encodeMsTotal += ms; encodeMsMax = max(encodeMsMax, ms) }
        }
        return true
    }

    public var droppedCount: Int { lock.withLock { dropped } }
    /// The queue's high-water mark so far.
    public var maxPendingCount: Int { lock.withLock { maxPending } }
    public var capacityLimit: Int { capacity }

    /// v26.4.9: the writer queue's cost per frame (wall ms, off the analysis thread): mean and max, and the frames.
    public var writerCost: (frames: Int, meanMs: Double, maxMs: Double) {
        lock.withLock {
            (encodedFrames, encodeMsTotal / Double(max(1, encodedFrames)), encodeMsMax)
        }
    }

    /// Returns when everything queued so far has been written (tests).
    public func drain() { queue.sync {} }

    /// Queues the end line and closes the sink after everything queued before it. Returns at once.
    public func finish(t: Double) {
        let go = lock.withLock { () -> Bool in
            if finished { return false }
            finished = true
            return true
        }
        guard go else { return }
        queue.async { [self] in
            let (d, hw) = lock.withLock { (dropped, maxPending) }
            let end = StagesEnd(t: t, frames: written, dropped: d, bytes: offset, maxPending: hw)
            if let data = try? JSONLineFile.encodeLine(end) { sink.line(data) }
            sink.close()
            let c = writerCost
            print("[Stages] writer queue: \(c.frames) frames, mean \(String(format: "%.1f", c.meanMs)) ms, max \(String(format: "%.1f", c.maxMs)) ms")
        }
    }
}
