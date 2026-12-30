//
//  CoreMLTuningTests.swift
//  HackEyeTests
//
//  HKA26.4 26.4.8 (exact): the one-pass depth post-processing against the legacy copy, the optimization hints and the
//  IOSurface output backings against plain models on the golden frames (landscape and the same frames turned to
//  portrait), the pooled backings under reuse, and the front end on a second queue against the serial one.
//

import CoreML
import CoreGraphics
import CoreVideo
import Foundation
import ImageIO
import Testing
@testable import HackEye

@Suite("Core ML tuning and overlap (26.4.8)", .serialized)
struct CoreMLTuningTests {

    // MARK: - Helpers

    /// An output array of float16 / float32 with a row stride wider than the row (as an IOSurface row is).
    static func array(w: Int, h: Int, type: MLMultiArrayDataType, pad: Int, _ gen: (Int) -> Float) throws -> MLMultiArray {
        let sw = 1, sh = w + pad
        let a = MLMultiArray(shape: [1, 1, h, w], dataType: type, strides: [h * sh, h * sh, sh, sw])
        var n = 0
        for y in 0..<h { for x in 0..<w {
            let v = gen(n); n += 1
            if type == .float16 { a.dataPointer.assumingMemoryBound(to: Float16.self)[y * sh + x] = Float16(v) }
            else { a.dataPointer.assumingMemoryBound(to: Float.self)[y * sh + x] = v }
        } }
        return a
    }

    /// Every element of a float16 / float32 array as float bits, by strides.
    static func bits(_ a: MLMultiArray) -> [UInt32] {
        let n = a.shape.count
        let dims = a.shape.map(\.intValue), st = a.strides.map(\.intValue)
        var out: [UInt32] = []
        out.reserveCapacity(dims.reduce(1, *))
        func walk(_ d: Int, _ off: Int) {
            if d == n {
                if a.dataType == .float16 { out.append(Float(a.dataPointer.assumingMemoryBound(to: Float16.self)[off]).bitPattern) }
                else { out.append(a.dataPointer.assumingMemoryBound(to: Float.self)[off].bitPattern) }
                return
            }
            for i in 0..<dims[d] { walk(d + 1, off + i * st[d]) }
        }
        walk(0, 0)
        return out
    }

    struct SplitMix { var s: UInt64
        mutating func next() -> UInt64 { s &+= 0x9E3779B97F4A7C15; var z = s; z = (z ^ (z >> 30)) &* 0xBF58476D1CE4E5B9; z = (z ^ (z >> 27)) &* 0x94D049BB133111EB; return z ^ (z >> 31) }
        mutating func unit() -> Float { Float(next() >> 40) / Float(1 << 24) }
    }

    // MARK: - Depth post, one pass

    @Test("Depth post in one pass equals the legacy chain bit for bit (random and model-shaped outputs)",
          arguments: [[160, 88, 0], [160, 88, 16], [88, 160, 0], [88, 160, 16], [176, 320, 0], [37, 53, 5]],
          [MLMultiArrayDataType.float16, .float32])
    func depthPostExact(_ spec: [Int], _ type: MLMultiArrayDataType) throws {
        let dims = (spec[0], spec[1]), pad = spec[2]
        let c = try DeviceConfig.bundled().inference.depth
        var rng = SplitMix(s: UInt64(dims.0 * 1000 + dims.1 + pad))
        for trial in 0..<12 {
            let a = try Self.array(w: dims.0, h: dims.1, type: type, pad: pad) { _ in
                let u = rng.unit()
                switch trial % 4 {
                case 0: return u * 40  // metres, some beyond the clip
                case 1: return u < 0.1 ? .nan : (u < 0.2 ? -u : (u < 0.25 ? .infinity : u * 3))
                case 2: return u < 0.3 ? 0 : u * 0.2  // zeros and tiny values
                default: return 1e-6 + u * 1e5  // beyond float16 range too
                }
            }
            let scale = Double(0.05 + rng.unit() * 2)
            let old = LegacyDepthPost.storedFloat(c, output: a, scale: scale)
            let new = HkmDepth.storedFloat(c, metres: HkmDepth.metres(output: a, scale: scale))
            #expect(old.count == new.count && old.count == c.grid.w * c.grid.h)
            #expect(old.map(\.bitPattern) == new.map(\.bitPattern), "shape \(dims) \(type) pad \(pad) trial \(trial)")
        }
    }

    // MARK: - The real models

    static func png(_ url: URL) throws -> ImageU8 {
        let src = try #require(CGImageSourceCreateWithURL(url as CFURL, nil))
        let img = try #require(CGImageSourceCreateImageAtIndex(src, 0, nil))
        let w = img.width, h = img.height
        var rgba = [UInt8](repeating: 0, count: w * h * 4)
        let space = img.colorSpace ?? CGColorSpace(name: CGColorSpace.sRGB)!
        rgba.withUnsafeMutableBytes { buf in
            let ctx = CGContext(data: buf.baseAddress, width: w, height: h, bitsPerComponent: 8, bytesPerRow: w * 4,
                                space: space, bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue)
            ctx?.draw(img, in: CGRect(x: 0, y: 0, width: w, height: h))
        }
        var rgb = [UInt8](repeating: 0, count: w * h * 3)
        for i in 0..<(w * h) { for c in 0..<3 { rgb[i * 3 + c] = rgba[i * 4 + c] } }
        return ImageU8(width: w, height: h, channels: 3, data: rgb)
    }

    /// The image turned 90 degrees clockwise (the golden frames, as the portrait models see a portrait frame).
    static func rotated(_ im: ImageU8) -> ImageU8 {
        var out = ImageU8(width: im.height, height: im.width, channels: im.channels)
        for y in 0..<im.height { for x in 0..<im.width { for c in 0..<im.channels {
            out.data[(x * im.height + (im.height - 1 - y)) * im.channels + c] = im.data[(y * im.width + x) * im.channels + c]
        } } }
        return out
    }

    /// Golden clip frames: (seg canvas, depth input), landscape and portrait.
    static func frames() throws -> [(seg: CVPixelBuffer, depth: CVPixelBuffer, portrait: Bool)] {
        let dir = try #require(Fixtures.parityCase("t0003-0015__lidar"), "parity corpus not found")
        var out: [(CVPixelBuffer, CVPixelBuffer, Bool)] = []
        for i in [0, 1, 3] {
            let s = try png(dir.appendingPathComponent("frames/seg/\(i).png")), d = try png(dir.appendingPathComponent("frames/depth/\(i).png"))
            out.append((try PixelBuffers.bgra(from: s), try PixelBuffers.bgra(from: d), false))
            out.append((try PixelBuffers.bgra(from: rotated(s)), try PixelBuffers.bgra(from: rotated(d)), true))
        }
        return out
    }

    @Test("Hints and output backings leave the seg logits / grid and the depth output bit for bit (on the device)")
    func modelsBitwise() throws {
        let cfg = try DeviceConfig.bundled()
        let plainSeg = try SegModel(config: cfg.inference.seg, tuning: .plain)
        let plainDepth = try HkmDepthModel(config: cfg.inference.depth, tuning: .plain)
        let variants: [(String, CoreMLTuning)] = [("hints", .init(hints: true, backings: false)),
                                                  ("backings", .init(hints: false, backings: true)),
                                                  ("both", .shipped)]
        let frames = try Self.frames()
        let cond = HkmDepth.cond(cfg.inference.depth.cond, heightM: 1.4, pitchDeg: 5)
        // plain references
        var refSeg: [[UInt32]] = [], refGrid: [[UInt8]] = [], refDepth: [[UInt32]] = []
        for f in frames {
            let meta = Letterbox.params(srcW: Double(f.portrait ? 720 : 1280), srcH: Double(f.portrait ? 1280 : 720),
                                        dstW: Double(CVPixelBufferGetWidth(f.seg)), dstH: Double(CVPixelBufferGetHeight(f.seg)))
            let r = try plainSeg.gridAndLogits(canvas: f.seg, meta: meta)
            refSeg.append(Self.bits(r.logits)); refGrid.append(r.grid.data)
            refDepth.append(Self.bits(try plainDepth.output(pixelBuffer: f.depth, cond: cond)))
        }
        for (name, tuning) in variants {
            let seg = try SegModel(config: cfg.inference.seg, tuning: tuning)
            let depth = try HkmDepthModel(config: cfg.inference.depth, tuning: tuning)
            var held: [MLMultiArray] = []  // outputs kept alive: pooled buffers must not be reused under them
            for pass in 0..<2 {
                for (i, f) in frames.enumerated() {
                    let meta = Letterbox.params(srcW: Double(f.portrait ? 720 : 1280), srcH: Double(f.portrait ? 1280 : 720),
                                                dstW: Double(CVPixelBufferGetWidth(f.seg)), dstH: Double(CVPixelBufferGetHeight(f.seg)))
                    let r = try seg.gridAndLogits(canvas: f.seg, meta: meta)
                    #expect(Self.bits(r.logits) == refSeg[i], "\(name) seg logits frame \(i) pass \(pass)")
                    #expect(r.grid.data == refGrid[i], "\(name) seg grid frame \(i) pass \(pass)")
                    let d = try depth.output(pixelBuffer: f.depth, cond: cond)
                    #expect(Self.bits(d) == refDepth[i], "\(name) depth frame \(i) pass \(pass)")
                    held.append(r.logits); held.append(d)
                }
            }
            // the pools were built (depth's after its first prediction per input size)
            #expect(seg.usesBackings == tuning.backings && depth.usesBackings == tuning.backings, "\(name): backing pools not built")
            // an earlier output is intact after later predictions (the pool did not hand its buffer out again)
            let first = Self.bits(held[0])
            #expect(first == refSeg[0], "\(name): the first held seg output changed")
            let firstDepth = Self.bits(held[1])
            #expect(firstDepth == refDepth[0], "\(name): the first held depth output changed")
            print("TUNING|\(name): seg + depth outputs bit-identical over \(frames.count) frames x 2 passes")
        }
    }

    @Test("Output descriptions of the live models (printed)")
    func outputDescriptions() throws {
        let cfg = try DeviceConfig.bundled()
        let depthURL = try #require(Bundle.main.url(forResource: HkmDepthModel.resourceName(cfg.inference.depth), withExtension: "mlmodelc"))
        var urls = [("depth", depthURL)]
        for size in [cfg.inference.seg.inputLandscape, cfg.inference.seg.inputPortrait] {
            let n = SegModel.resourceName(cfg.inference.seg, size)
            urls.append((n, try #require(Bundle.main.url(forResource: n, withExtension: "mlmodelc"))))
        }
        for (name, url) in urls {
            let m = try MLModel(contentsOf: url)
            for (k, d) in m.modelDescription.outputDescriptionsByName {
                let c = d.multiArrayConstraint
                print("TUNING-DESC|\(name) output \(k): type \(d.type.rawValue) dtype \(c?.dataType.rawValue ?? -1) shape \(c?.shape.map(\.intValue) ?? []) shapeConstraint \(String(describing: c?.shapeConstraint.type.rawValue))")
            }
        }
    }

    /// MLComputePlan of the three packages with the app's compute units and hints (debug function: not in the app).
    /// Printed: operations per preferred device, and every operation that is not on the Neural Engine, by name.
    @Test("Compute plan: the device of every operation of the live models (printed)")
    func computePlan() async throws {
        let cfg = try DeviceConfig.bundled()
        var urls = [("depth", try #require(Bundle.main.url(forResource: HkmDepthModel.resourceName(cfg.inference.depth), withExtension: "mlmodelc")))]
        for size in [cfg.inference.seg.inputLandscape, cfg.inference.seg.inputPortrait] {
            let n = SegModel.resourceName(cfg.inference.seg, size)
            urls.append((n, try #require(Bundle.main.url(forResource: n, withExtension: "mlmodelc"))))
        }
        for (name, url) in urls {
            let plan = try await MLComputePlan.load(contentsOf: url, configuration: CoreMLTuning.shipped.configuration(computeUnits: .cpuAndNeuralEngine))
            guard case let .program(program) = plan.modelStructure else { Issue.record("\(name): not a program"); continue }
            var unknownNames: [String: Int] = [:]
            var counts: [String: Int] = [:], offNE: [String: [String]] = [:], unknown = 0, total = 0
            func device(_ d: MLComputeDevice) -> String {
                switch d { case .cpu: return "cpu"; case .gpu: return "gpu"; case .neuralEngine: return "neuralEngine"; @unknown default: return "other" }
            }
            func walk(_ ops: [MLModelStructure.Program.Operation]) {
                for op in ops {
                    for b in op.blocks { walk(b.operations) }
                    if op.operatorName == "const" { continue }
                    total += 1
                    guard let u = plan.deviceUsage(for: op) else { unknown += 1; counts["unknown", default: 0] += 1; unknownNames[op.operatorName, default: 0] += 1; continue }
                    let d = device(u.preferred)
                    counts[d, default: 0] += 1
                    if d != "neuralEngine" {
                        let supported = u.supported.map(device).joined(separator: "+")
                        offNE[d, default: []].append("\(op.operatorName):\(op.outputs.first?.name ?? "?") [supported \(supported)]")
                    }
                }
            }
            for (fname, f) in program.functions { print("PLAN|\(name): function \(fname)"); walk(f.block.operations) }
            print("PLAN|\(name): \(total) operations (consts left out): \(counts.sorted { $0.key < $1.key }.map { "\($0.key) \($0.value)" }.joined(separator: ", "))")
            print("PLAN|\(name): no device usage for: \(unknownNames.sorted { $0.key < $1.key }.map { "\($0.key) x\($0.value)" }.joined(separator: ", "))")
            for (d, ops) in offNE.sorted(by: { $0.key < $1.key }) { print("PLAN|\(name): \(d) ops (\(ops.count)): \(ops.joined(separator: "; "))") }
            #expect(total > 0)
        }
    }

    @Test("Prediction wall time per tuning (printed): median of 25 predictions on the golden frames")
    func modelTiming() throws {
        let cfg = try DeviceConfig.bundled()
        let frames = try Self.frames().filter { !$0.portrait }
        let cond = HkmDepth.cond(cfg.inference.depth.cond, heightM: 1.4, pitchDeg: 5)
        let tunings: [(String, CoreMLTuning)] = [("plain", .plain), ("hints", .init(hints: true, backings: false)),
                                                 ("backings", .init(hints: false, backings: true)), ("both", .shipped)]
        let clock = ContinuousClock()
        func med(_ v: [Double]) -> Double { v.sorted()[v.count / 2] }
        for (name, tuning) in tunings {
            let seg = try SegModel(config: cfg.inference.seg, tuning: tuning)
            let depth = try HkmDepthModel(config: cfg.inference.depth, tuning: tuning)
            let f = frames[0]
            let meta = Letterbox.params(srcW: 1280, srcH: 720, dstW: 1280, dstH: 736)
            var s: [Double] = [], d: [Double] = []
            for i in 0..<25 {
                let t0 = clock.now
                _ = try seg.gridAndLogits(canvas: f.seg, meta: meta)
                let t1 = clock.now
                _ = try depth.output(pixelBuffer: f.depth, cond: cond)
                let t2 = clock.now
                if i >= 3 {
                    s.append(Double((t1 - t0).components.attoseconds) / 1e15 + Double((t1 - t0).components.seconds) * 1000)
                    d.append(Double((t2 - t1).components.attoseconds) / 1e15 + Double((t2 - t1).components.seconds) * 1000)
                }
            }
            print("TUNING-TIME|\(name): seg p50 \(String(format: "%.1f", med(s))) ms, depth p50 \(String(format: "%.1f", med(d))) ms")
        }
    }

    // MARK: - Detection sub-timings in the sidecar

    @Test("Detection sub-timings: parts add up to the stage, the frozen flag is set, the sidecar line carries them and old lines still decode")
    func detectionSubTimings() throws {
        let g = try GoldenCase("t0003-0015__lidar")
        let inp = g.inputs
        let m = try #require(inp.motion)
        var base = LiveRunnerTests.base(g)
        base.depthAnchor = "plane"
        let r = LiveRunner(base: base)
        var seen = 0, frozen = 0, last: LiveRunner.Output?
        for i in 0..<inp.times.count {
            let t = inp.times[i]
            let mi = LiveRunnerTests.motion(m, upTo: t)
            let si = inp.sensors.map { LiveRunnerTests.sensors($0, upTo: t) }
            guard r.state != nil || LiveRunner.ready(motion: mi, sensors: si) else { continue }
            let o = r.step(LiveRunnerTests.frame(inp, i), motion: mi, sensors: si)
            guard let det = o.stageMs.first(where: { $0.0 == "detection" })?.1, let detCpu = o.stageCpuMs.first(where: { $0.0 == "detection" })?.1 else { continue }
            seen += 1
            let names = Set(o.sub.map(\.0))
            #expect(names.isSuperset(of: ["detection.geometry", "detection.items", "detection.itemDepth", "detection.rest"]), "\(names)")
            // wall: parts + rest == the stage (rest is the remainder), within the clock reads between them
            #expect(abs(o.sub.reduce(0) { $0 + $1.1 } - det) < 0.5, "parts \(o.sub.reduce(0) { $0 + $1.1 }) vs stage \(det)")
            #expect(abs(o.sub.reduce(0) { $0 + $1.2 } - detCpu) < 0.5)
            if o.anchorFrozen == true { frozen += 1 }
            #expect(o.sub.contains { $0.0 == "detection.planeFit" } == (o.anchorFrozen == false))
            last = o
        }
        #expect(seen > 0)
        print("SUB|t0003: \(seen) frames, anchor frozen at the start of \(frozen); last parts \(last?.sub.map { "\($0.0) \(String(format: "%.2f", $0.1))" } ?? [])")
        // the sidecar line
        let o = try #require(last)
        var sub: [String: Double] = [:]; for (n, w, _) in o.sub { sub[n] = w }
        let f = TimingsFrame(t: 1, frameT: 1, i: 0, src: 0, droppedSince: 0, queueMs: 0, stages: ["seg": 1], totalMs: 1, thermal: "nominal",
                             cpuMs: ["seg": 1], subMs: sub, subCpuMs: sub, anchorFrozen: o.anchorFrozen)
        let data = try JSONEncoder().encode(f)
        let back = try JSONDecoder().decode(TimingsFrame.self, from: data)
        #expect(back.subMs == sub && back.anchorFrozen == o.anchorFrozen && back.cpuMs == ["seg": 1])
        let old = try JSONEncoder().encode(TimingsFrame(t: 1, frameT: 1, i: 0, src: 0, droppedSince: 0, queueMs: 0, stages: [:], totalMs: 1, thermal: "nominal"))
        let obj = try #require(try JSONSerialization.jsonObject(with: old) as? [String: Any])
        #expect(obj["subMs"] == nil && obj["subCpuMs"] == nil && obj["anchorFrozen"] == nil)
    }

    @Test("Overlap timing (printed): seg prediction + depth input + LiDAR grid, serial vs the side queue, ARKit 1920x1440 frame")
    func overlapTiming() throws {
        let cfg = try DeviceConfig.bundled()
        let c = cfg.inference
        let seg = try SegModel(config: c.seg), depth = try HkmDepthModel(config: c.depth)
        let pb = try #require(LiveRuntimeTests.checker420(w: 1920, h: 1440))
        let lidarBits = [UInt16](repeating: Float16(2.5).bitPattern, count: 256 * 192)
        let front = LiveFrontEnd(), sideFront = LiveFrontEnd()
        let side = DispatchQueue(label: "test.overlap"), clock = ContinuousClock()
        func ms(_ d: Duration) -> Double { Double(d.components.attoseconds) / 1e15 + Double(d.components.seconds) * 1e3 }
        func segPart() throws {
            let s = try #require(front.segInput(pb, angle: 0, dstW: c.seg.inputLandscape.w, dstH: c.seg.inputLandscape.h))
            _ = try seg.gridAndLogits(canvas: s.canvas, meta: s.meta)
        }
        func sidePart(_ fe: LiveFrontEnd) {
            _ = fe.depthInput(pb, angle: 0, w: c.depth.inputLandscape.w, h: c.depth.inputLandscape.h)
            _ = LiveFrontEnd.lidarGrid(bits: lidarBits, width: 256, height: 192, gridW: 120, gridH: 68)
        }
        // parts: the seg input alone, the prediction alone (canvas ready), the side job alone; then the prediction with the
        // side job beside it (canvas ready), and the side job split in its depth input and its LiDAR grid
        let canvas = try #require(front.segInput(pb, angle: 0, dstW: c.seg.inputLandscape.w, dstH: c.seg.inputLandscape.h))
        var serial: [Double] = [], overlapped: [Double] = [], sideMs: [Double] = [], inputMs: [Double] = [], predMs: [Double] = []
        var depthInMs: [Double] = [], lidarMs: [Double] = [], predBeside: [Double] = []
        for i in 0..<28 {
            var t0 = clock.now
            try segPart(); sidePart(front)
            let a = ms(clock.now - t0)
            t0 = clock.now
            let g = DispatchGroup()
            var sw = 0.0
            // as the workflow: the side job starts once the seg input is made (one hardware scaler for both)
            let s = try #require(front.segInput(pb, angle: 0, dstW: c.seg.inputLandscape.w, dstH: c.seg.inputLandscape.h))
            side.async(group: g) { let s0 = clock.now; sidePart(sideFront); sw = ms(clock.now - s0) }
            _ = try seg.gridAndLogits(canvas: s.canvas, meta: s.meta)
            g.wait()
            let b = ms(clock.now - t0)
            t0 = clock.now
            _ = front.segInput(pb, angle: 0, dstW: c.seg.inputLandscape.w, dstH: c.seg.inputLandscape.h)
            let inp = ms(clock.now - t0)
            t0 = clock.now
            _ = try seg.gridAndLogits(canvas: canvas.canvas, meta: canvas.meta)
            let pr = ms(clock.now - t0)
            t0 = clock.now
            _ = sideFront.depthInput(pb, angle: 0, w: c.depth.inputLandscape.w, h: c.depth.inputLandscape.h)
            let di = ms(clock.now - t0)
            t0 = clock.now
            _ = LiveFrontEnd.lidarGrid(bits: lidarBits, width: 256, height: 192, gridW: 120, gridH: 68)
            let ld = ms(clock.now - t0)
            t0 = clock.now
            let g2 = DispatchGroup()
            side.async(group: g2) { sidePart(sideFront) }
            _ = try seg.gridAndLogits(canvas: canvas.canvas, meta: canvas.meta)
            let pb2 = ms(clock.now - t0)
            g2.wait()
            if i >= 4 { serial.append(a); overlapped.append(b); sideMs.append(sw); inputMs.append(inp); predMs.append(pr)
                        depthInMs.append(di); lidarMs.append(ld); predBeside.append(pb2) }
        }
        func med(_ v: [Double]) -> Double { v.sorted()[v.count / 2] }
        print("OVERLAP|serial p50 \(String(format: "%.1f", med(serial))) ms, overlapped p50 \(String(format: "%.1f", med(overlapped))) ms, side job p50 \(String(format: "%.1f", med(sideMs))) ms; seg input \(String(format: "%.1f", med(inputMs))), prediction \(String(format: "%.1f", med(predMs))), prediction beside the side job \(String(format: "%.1f", med(predBeside))), depth input \(String(format: "%.1f", med(depthInMs))), lidar grid \(String(format: "%.1f", med(lidarMs)))")
    }

    // MARK: - Front end on a second queue

    @Test("Front-end inputs built on a second queue equal the serial ones (every orientation x backend)",
          arguments: ResizeAndGridTests.orientations, ResizeAndGridTests.Backend.allCases)
    func overlappedFrontEnd(_ o: VideoOrientation, _ backend: ResizeAndGridTests.Backend) throws {
        let c = try DeviceConfig.bundled().inference
        let pb = try #require(LiveRuntimeTests.checker420(w: backend.size.w, h: backend.size.h))
        let angle = Int(o.rotationAngle), quarter = angle % 180 != 0
        let w = quarter ? backend.size.h : backend.size.w, h = quarter ? backend.size.w : backend.size.h
        let segSize = w >= h ? c.seg.inputLandscape : c.seg.inputPortrait
        let dSize = HkmDepth.inputSize(c.depth, width: w, height: h)
        var bitsIn = [UInt16](repeating: 0, count: backend.lidar.w * backend.lidar.h)
        var rng = SplitMix(s: 7)
        for i in bitsIn.indices { bitsIn[i] = rng.unit() < 0.3 ? 0 : Float16(0.5 + rng.unit() * 6).bitPattern }
        let rot = DepthMapRotation.rotate(bitsIn, width: backend.lidar.w, height: backend.lidar.h, angle: angle)

        func bytes(_ b: CVPixelBuffer) -> [UInt8] {
            CVPixelBufferLockBaseAddress(b, .readOnly); defer { CVPixelBufferUnlockBaseAddress(b, .readOnly) }
            let rb = CVPixelBufferGetBytesPerRow(b), wd = CVPixelBufferGetWidth(b) * 4
            var out: [UInt8] = []
            let base = CVPixelBufferGetBaseAddress(b)!.assumingMemoryBound(to: UInt8.self)
            for y in 0..<CVPixelBufferGetHeight(b) { out += UnsafeBufferPointer(start: base + y * rb, count: wd) }
            return out
        }
        struct Result: Equatable { var seg: [UInt8]; var depth: [UInt8]; var lidar: [UInt32] }
        func build(_ fe: LiveFrontEnd) -> Result {
            let seg = fe.segInput(pb, angle: angle, dstW: segSize.w, dstH: segSize.h)!
            let d = fe.depthInput(pb, angle: angle, w: dSize.w, h: dSize.h)!
            let g = LiveFrontEnd.lidarGrid(bits: rot.pixels, width: rot.width, height: rot.height, gridW: 120, gridH: 68)
            return Result(seg: bytes(seg.canvas), depth: bytes(d), lidar: g.map(\.bitPattern))
        }
        let serial = LiveFrontEnd()
        let want = build(serial)
        // seg on this thread, depth + lidar on a second queue with its own front end, several rounds
        let side = DispatchQueue(label: "test.side"), sideFE = LiveFrontEnd()
        for round in 0..<5 {
            var depthBytes: [UInt8] = [], lidar: [UInt32] = []
            let g = DispatchGroup()
            side.async(group: g) {
                depthBytes = bytes(sideFE.depthInput(pb, angle: angle, w: dSize.w, h: dSize.h)!)
                lidar = LiveFrontEnd.lidarGrid(bits: rot.pixels, width: rot.width, height: rot.height, gridW: 120, gridH: 68).map(\.bitPattern)
            }
            let seg = bytes(serial.segInput(pb, angle: angle, dstW: segSize.w, dstH: segSize.h)!.canvas)
            g.wait()
            #expect(seg == want.seg && depthBytes == want.depth && lidar == want.lidar, "round \(round)")
        }
    }
}
