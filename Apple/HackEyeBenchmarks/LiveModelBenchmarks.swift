//
//  LiveModelBenchmarks.swift
//  HackEyeBenchmarks
//
//  HKA26.2 X1: A14 timing of the live workflow's models (the seg gate), plus a numeric check of
//  the seg packages against the Lab's PyTorch output. Device only, like the rest of the target.
//
//  Models:
//  - bundled with the app (Models/Workflows/Live/Resources, compiled by Xcode):
//    Seg-Yolo26m-sem-HackEye26.1-48-1280x736-int8, ...-736x1280-int8, Depth-HKM26.1.6-fastvit-640x352-int8;
//  - optional, compiled on the device: every *.mlpackage in <app Documents>/LiveModels/ (the fp16 seg
//    packages from ~/HackEyeExtras/seg-fp16/). The shape is read from the model.
//
//  Numeric check data (optional, skipped when missing), in <app Documents>/LiveCheck/:
//  - seg/: <i>.png (letterboxed 1280x736 model inputs), classIds.npy (u8 [n,736,1280], the Lab's raw
//    argmax), meta.json {"srcW", "srcH"} = common/fixtures/parity/t0003-0015__lidar/frames/seg with
//    expected.npz unzipped (the Mac stages it, see Apple/memory/a14_live_models.md).
//
//  Results: console lines "BENCH|live|..." and <app Documents>/HackEyeBenchmarks/live_*.json.
//

import XCTest
import CoreML
import UIKit
@testable import HackEye

@MainActor
final class LiveModelBenchmarks: XCTestCase {

    static let segLandscape = "Seg-Yolo26m-sem-HackEye26.1-48-1280x736-int8"
    static let segPortrait = "Seg-Yolo26m-sem-HackEye26.1-48-736x1280-int8"
    static let depthName = "Depth-HKM26.1.6-fastvit-640x352-int8"
    static let units: [MLComputeUnits] = [.cpuAndNeuralEngine, .all]

    /// A model to time: where its compiled form is and which input shapes it takes.
    struct Package {
        let name: String
        let compiledURL: URL
        let compileMs: Double?   // nil = compiled by Xcode at build time
        let shapes: [(Int, Int)] // (W, H)
    }

    override func setUpWithError() throws {
        #if targetEnvironment(simulator)
        throw XCTSkip("Live model benchmarks only produce meaningful numbers on a physical device.")
        #endif
        continueAfterFailure = true
    }

    // MARK: Timings (per package, per compute units) + seg + depth back to back

    func testLiveModelTimings() async throws {
        var packages = try Self.bundledPackages()
        let extra = try await Self.documentPackages()
        packages += extra
        print("BENCH|live|packages|\(packages.map(\.name).joined(separator: ", "))")

        // HKM portrait: does the depth package take 352x640 (enumerated / ranged shapes)?
        let depth = try XCTUnwrap(packages.first { $0.name == Self.depthName })
        let depthSizes = try Self.imageSizes(depth.compiledURL)
        print("BENCH|live|hkm-shapes|\(depthSizes.description)")

        var rows: [BenchResult] = []
        var fallbacks: [String: [String]] = [:]
        for units in Self.units {
            for pkg in packages {
                let waited = await HackEyeBenchmarks.waitForNominalThermal()
                let plan = await HackEyeBenchmarks.computePlan(compiledURL: pkg.compiledURL, computeUnits: units, fallbackCount: 20)
                fallbacks["\(pkg.name)|\(HackEyeBenchmarks.unitsName(units))"] = plan.fallbacks
                for f in plan.fallbacks { print("BENCH|live|fallback|\(pkg.name)|\(HackEyeBenchmarks.unitsName(units))|\(f)") }
                do {
                    var r = try HackEyeBenchmarks.bench(
                        name: pkg.name, compiledURL: pkg.compiledURL, compileMs: pkg.compileMs,
                        computeSplit: plan.split, shapes: pkg.shapes, computeUnits: units)
                    for i in r.indices {
                        r[i].aneFallbacks = plan.fallbacks
                        r[i].thermalWaitS = waited
                        print("BENCH|live|" + HackEyeBenchmarks.benchLine(r[i]))
                    }
                    rows += r
                } catch {
                    print("BENCH|live|\(pkg.name)|error|\(error)")
                    XCTFail("\(pkg.name) \(HackEyeBenchmarks.unitsName(units)): \(error)")
                }
                try HackEyeBenchmarks.report(rows, file: "live_models", printLines: false)
            }
        }

        // The real per-frame model cost: seg then depth on the same thread, one frame at a time.
        var pairs: [[String: String]] = []
        let segL = try XCTUnwrap(packages.first { $0.name == Self.segLandscape })
        let segP = try XCTUnwrap(packages.first { $0.name == Self.segPortrait })
        let portraitDepth = depthSizes.contains { $0.0 == 352 && $0.1 == 640 } ? (352, 640) : (640, 352)
        for units in Self.units {
            for (seg, segShape, depthShape) in [(segL, (1280, 736), (640, 352)), (segP, (736, 1280), portraitDepth)] {
                _ = await HackEyeBenchmarks.waitForNominalThermal()
                let r = try Self.benchPair(seg: seg, segShape: segShape, depth: depth, depthShape: depthShape, units: units)
                print("BENCH|live|pair|" + r.sorted { $0.key < $1.key }.map { "\($0.key)=\($0.value)" }.joined(separator: "|"))
                pairs.append(r)
            }
        }
        let summary: [String: Any] = [
            "hkmImageSizes": depthSizes.map { "\($0.0)x\($0.1)" },
            "hkmPortraitAccepted": depthSizes.contains { $0.0 == 352 && $0.1 == 640 },
            "segDepthPairs": pairs,
            "fallbacks": fallbacks,
            "device": HackEyeBenchmarks.deviceModel(),
            "os": UIDevice.current.systemVersion,
        ]
        try Self.writeJSON(summary, "live_pairs.json")
    }

    // MARK: Seg numeric check against the Lab's argmax

    /// Runs the landscape seg packages (bundled int8 and any 1280x736 package in Documents/LiveModels)
    /// on the Lab's letterboxed inputs; upsamples the logits 8x (bilinear, align_corners=False), takes
    /// the argmax and compares it with the Lab's raw argmax on the pixels outside the letterbox bars.
    func testLiveSegAgreement() async throws {
        let dir = HackEyeBenchmarks.documentsURL.appendingPathComponent("LiveCheck/seg", isDirectory: true)
        let classURL = dir.appendingPathComponent("classIds.npy")
        guard FileManager.default.fileExists(atPath: classURL.path) else {
            throw XCTSkip("Stage LiveCheck/seg into the app's Documents first (see Apple/memory/a14_live_models.md).")
        }
        let expected = try NPYArray(url: classURL)
        XCTAssertEqual(expected.descr, "|u1")
        let n = expected.shape[0], h = expected.shape[1], w = expected.shape[2]
        let meta = try JSONDecoder().decode([String: Double].self,
                                            from: Data(contentsOf: dir.appendingPathComponent("meta.json")))
        // Valid region in input pixels, as the Lab pastes it (letterbox.py letterbox_with_meta:
        // resized = round(src * scale), offset = round(pad)).
        let srcW = meta["srcW"] ?? Double(w), srcH = meta["srcH"] ?? Double(h)
        let scale = min(Double(w) / srcW, Double(h) / srcH)
        let rw = Int((srcW * scale).rounded()), rh = Int((srcH * scale).rounded())
        let x0 = Int(((Double(w) - Double(rw)) / 2).rounded()), y0 = Int(((Double(h) - Double(rh)) / 2).rounded())
        let x1 = x0 + rw, y1 = y0 + rh

        var packages = try Self.bundledPackages().filter { $0.name == Self.segLandscape }
        packages += try await Self.documentPackages().filter { $0.shapes.first.map { $0 == (w, h) } ?? false }
        var report: [[String: Any]] = []
        for pkg in packages {
            for units in Self.units {
                let cfg = MLModelConfiguration()
                cfg.computeUnits = units
                let model = try MLModel(contentsOf: pkg.compiledURL, configuration: cfg)
                var agree = 0, total = 0
                var perFrame: [Double] = []
                for i in 0..<n {
                    let pb = try Self.pixelBuffer(png: dir.appendingPathComponent("\(i).png"), width: w, height: h)
                    let out = try await model.prediction(from: MLDictionaryFeatureProvider(
                        dictionary: ["image": MLFeatureValue(pixelBuffer: pb)]))
                    let logits = try XCTUnwrap(out.featureValue(for: "seg")?.multiArrayValue)
                    let labels = Self.upsampledArgmax(logits, outW: w, outH: h)
                    var a = 0, t = 0
                    expected.bytes.withUnsafeBufferPointer { e in
                        let base = expected.offset + i * h * w
                        for y in y0..<y1 {
                            for x in x0..<x1 where labels[y * w + x] == Int(e[base + y * w + x]) { a += 1 }
                            t += x1 - x0
                        }
                    }
                    agree += a; total += t
                    perFrame.append(100 * Double(a) / Double(max(t, 1)))
                }
                let pct = 100 * Double(agree) / Double(max(total, 1))
                let line = String(format: "BENCH|live|segAgreement|%@|%@|%.3f%%|frames=%@", pkg.name,
                                  HackEyeBenchmarks.unitsName(units), pct,
                                  perFrame.map { String(format: "%.3f", $0) }.joined(separator: ","))
                print(line)
                report.append(["model": pkg.name, "computeUnits": HackEyeBenchmarks.unitsName(units),
                               "agreementPct": pct, "perFramePct": perFrame, "validRect": [x0, y0, x1, y1]])
            }
        }
        try Self.writeJSON(["segAgreement": report], "live_seg_agreement.json")
    }
}

// MARK: - S1 front end on the device (HKA26.2 X2)

extension LiveModelBenchmarks {

    /// The app's S1 classes with the real models on the Lab's frames (Documents/LiveCheck): `SegModel` on the
    /// letterboxed inputs against the Lab's argmax at the input size and against its 240x135 grid (contract: >= 99.5 %
    /// identical cells), and `HkmDepthModel` on the Lab's 640x352 depth inputs with the Lab's cond against the Lab's
    /// metres (contract: median relative error <= 2 %, p95 <= 5 %).
    func testLiveFrontEndOnDevice() async throws {
        let root = HackEyeBenchmarks.documentsURL.appendingPathComponent("LiveCheck", isDirectory: true)
        let segDir = root.appendingPathComponent("seg"), depthDir = root.appendingPathComponent("depth")
        guard FileManager.default.fileExists(atPath: segDir.appendingPathComponent("grid.npy").path),
              FileManager.default.fileExists(atPath: depthDir.appendingPathComponent("metres.npy").path) else {
            throw XCTSkip("Stage LiveCheck/seg and LiveCheck/depth first (Apple/memory/a14_live_models.md).")
        }
        let cfg = try DeviceConfig.bundled()
        var report: [String: Any] = [:]

        // Seg: grid cells.
        let seg = try SegModel(config: cfg.inference.seg)
        let grid = try NPYArray(url: segDir.appendingPathComponent("grid.npy"))
        let meta = Letterbox.params(srcW: 3840, srcH: 2160, dstW: 1280, dstH: 736)
        let sky = UInt8(try XCTUnwrap(cfg.inference.seg.classID("nature sky")))
        var segPct: [Double] = []
        for i in 0..<grid.shape[0] {
            let rgb = try Self.rgb(png: segDir.appendingPathComponent("\(i).png"))
            let ids = try seg.classIDs(letterboxed: rgb)
            let g = SegGrid.grid(classIDs: ids, meta: meta, gridW: 240, gridH: 135, skyClass: sky)
            let n = 240 * 135
            var same = 0
            grid.bytes.withUnsafeBufferPointer { e in
                for k in 0..<n where g.data[k] == e[grid.offset + i * n + k] { same += 1 }
            }
            segPct.append(100 * Double(same) / Double(n))
        }
        print("BENCH|live|s1|segGridCells%|" + segPct.map { String(format: "%.3f", $0) }.joined(separator: ","))
        report["segGridCellsPct"] = segPct
        for p in segPct { XCTAssertGreaterThanOrEqual(p, 99.5) }

        // Depth: metres.
        let depth = try HkmDepthModel(config: cfg.inference.depth)
        let cond = try NPYArray(url: depthDir.appendingPathComponent("cond.npy")).floats
        let camera = try NPYArray(url: depthDir.appendingPathComponent("camera.npy")).doubles
        let metresNPY = try NPYArray(url: depthDir.appendingPathComponent("metres.npy"))
        let metres = metresNPY.floats
        let n = metresNPY.shape[1] * metresNPY.shape[2]
        var med: [Double] = [], p95: [Double] = []
        for i in 0..<metresNPY.shape[0] {
            let input = try Self.rgb(png: depthDir.appendingPathComponent("\(i).png"))
            let e = try depth.expNet(input: input, cond: Array(cond[(4 * i)..<(4 * i + 4)]))
            let scale = HkmDepth.canonicalScale(cfg.inference.depth, fx: camera[4 * i], fy: camera[4 * i + 1], srcW: 3840, srcH: 2160)
            let m = HkmDepth.metres(expNet: e.data, scale: scale)
            let rel = (0..<n).map { Double(abs(m[$0] - metres[i * n + $0]) / metres[i * n + $0]) }.sorted()
            med.append(rel[n / 2] * 100); p95.append(rel[n * 95 / 100] * 100)
        }
        print("BENCH|live|s1|depthRelErr%|median " + med.map { String(format: "%.3f", $0) }.joined(separator: ",")
              + " p95 " + p95.map { String(format: "%.3f", $0) }.joined(separator: ","))
        report["depthMedianRelErrPct"] = med
        report["depthP95RelErrPct"] = p95
        for (a, b) in zip(med, p95) { XCTAssertLessThanOrEqual(a, 2); XCTAssertLessThanOrEqual(b, 5) }
        try Self.writeJSON(report, "live_s1_device.json")
    }

    /// RGB bytes of a PNG as stored.
    static func rgb(png: URL) throws -> ImageU8 {
        let image = try XCTUnwrap(UIImage(contentsOfFile: png.path)?.cgImage, "cannot decode \(png.lastPathComponent)")
        let w = image.width, h = image.height
        let space = image.colorSpace ?? CGColorSpace(name: CGColorSpace.sRGB)!
        var rgba = [UInt8](repeating: 0, count: w * h * 4)
        rgba.withUnsafeMutableBytes { buf in
            let ctx = CGContext(data: buf.baseAddress, width: w, height: h, bitsPerComponent: 8, bytesPerRow: w * 4,
                                space: space, bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue)
            ctx?.draw(image, in: CGRect(x: 0, y: 0, width: w, height: h))
        }
        var rgb = [UInt8](repeating: 0, count: w * h * 3)
        for k in 0..<(w * h) { for c in 0..<3 { rgb[k * 3 + c] = rgba[k * 4 + c] } }
        return ImageU8(width: w, height: h, channels: 3, data: rgb)
    }
}

// MARK: - Helpers

extension LiveModelBenchmarks {

    /// The three live models compiled into the app bundle (the test host).
    static func bundledPackages() throws -> [Package] {
        let shapes = [segLandscape: [(1280, 736)], segPortrait: [(736, 1280)], depthName: [(640, 352)]]
        return try [segLandscape, segPortrait, depthName].map { name in
            let url = try XCTUnwrap(Bundle.main.url(forResource: name, withExtension: "mlmodelc"),
                                    "\(name).mlmodelc missing from the app bundle")
            return Package(name: name, compiledURL: url, compileMs: nil, shapes: shapes[name] ?? [])
        }
    }

    /// Every *.mlpackage in Documents/LiveModels, compiled on the device (compile time measured).
    /// Compiled models are cached per run in the temporary directory.
    static func documentPackages() async throws -> [Package] {
        let dir = HackEyeBenchmarks.documentsURL.appendingPathComponent("LiveModels", isDirectory: true)
        guard let items = try? FileManager.default.contentsOfDirectory(at: dir, includingPropertiesForKeys: nil) else {
            print("BENCH|live|no Documents/LiveModels (fp16 seg packages not staged)")
            return []
        }
        var out: [Package] = []
        for pkg in items.filter({ $0.pathExtension == "mlpackage" }).sorted(by: { $0.path < $1.path }) {
            let name = pkg.deletingPathExtension().lastPathComponent
            if let cached = compiledCache[name] { out.append(cached); continue }
            let t0 = HackEyeBenchmarks.nowMs()
            let compiled = try await MLModel.compileModel(at: pkg)
            let ms = HackEyeBenchmarks.nowMs() - t0
            let size = try imageSizes(compiled).first ?? (0, 0)
            let p = Package(name: name, compiledURL: compiled, compileMs: ms, shapes: [size])
            compiledCache[name] = p
            out.append(p)
        }
        return out
    }

    private static var compiledCache: [String: Package] = [:]

    /// Image sizes the model's `image` input accepts: the default size, plus every enumerated size, or
    /// the range bounds for a ranged input.
    static func imageSizes(_ compiledURL: URL) throws -> [(Int, Int)] {
        let model = try MLModel(contentsOf: compiledURL)
        guard let c = model.modelDescription.inputDescriptionsByName["image"]?.imageConstraint else { return [] }
        var sizes = [(c.pixelsWide, c.pixelsHigh)]
        let sc = c.sizeConstraint
        switch sc.type {
        case .enumerated:
            for s in sc.enumeratedImageSizes where !sizes.contains(where: { $0 == (s.pixelsWide, s.pixelsHigh) }) {
                sizes.append((s.pixelsWide, s.pixelsHigh))
            }
        case .range:
            let wr = sc.pixelsWideRange, hr = sc.pixelsHighRange
            print("BENCH|live|range|w \(wr.location)..\(wr.location + wr.length - 1) h \(hr.location)..\(hr.location + hr.length - 1)")
            if wr.contains(352), hr.contains(640) { sizes.append((352, 640)) }
        default:
            break
        }
        return sizes
    }

    /// Seg then depth, sequentially, 10 warm-ups and 50 timed frames (median, p90 of the sum and of
    /// each model inside the pair).
    static func benchPair(seg: Package, segShape: (Int, Int), depth: Package, depthShape: (Int, Int),
                          units: MLComputeUnits) throws -> [String: String] {
        let cfg = MLModelConfiguration()
        cfg.computeUnits = units
        let segModel = try MLModel(contentsOf: seg.compiledURL, configuration: cfg)
        let depthModel = try MLModel(contentsOf: depth.compiledURL, configuration: cfg)
        let segIn = try MLDictionaryFeatureProvider(dictionary: [
            "image": MLFeatureValue(pixelBuffer: try HackEyeBenchmarks.noiseBuffer(width: segShape.0, height: segShape.1))])
        var depthInputs: [String: MLFeatureValue] = [
            "image": MLFeatureValue(pixelBuffer: try HackEyeBenchmarks.noiseBuffer(width: depthShape.0, height: depthShape.1))]
        if let c = depthModel.modelDescription.inputDescriptionsByName["cond"]?.multiArrayConstraint {
            let a = try MLMultiArray(shape: c.shape, dataType: .float32)
            for i in 0..<a.count { a[i] = 0 }
            depthInputs["cond"] = MLFeatureValue(multiArray: a)
        }
        let depthIn = try MLDictionaryFeatureProvider(dictionary: depthInputs)

        for _ in 0..<HackEyeBenchmarks.warmupCount {
            _ = try segModel.prediction(from: segIn)
            _ = try depthModel.prediction(from: depthIn)
        }
        var segT: [Double] = [], depthT: [Double] = [], sumT: [Double] = []
        for _ in 0..<HackEyeBenchmarks.timedCount {
            let a = HackEyeBenchmarks.nowMs()
            _ = try segModel.prediction(from: segIn)
            let b = HackEyeBenchmarks.nowMs()
            _ = try depthModel.prediction(from: depthIn)
            let c = HackEyeBenchmarks.nowMs()
            segT.append(b - a); depthT.append(c - b); sumT.append(c - a)
        }
        func stats(_ v: [Double]) -> String {
            let s = v.sorted()
            let median = (s[s.count / 2 - 1] + s[s.count / 2]) / 2
            let p90 = s[Int((0.9 * Double(s.count)).rounded(.up)) - 1]
            return String(format: "median %.2f / p90 %.2f ms", median, p90)
        }
        return [
            "units": HackEyeBenchmarks.unitsName(units),
            "seg": "\(seg.name) \(segShape.0)x\(segShape.1)",
            "depth": "\(depth.name) \(depthShape.0)x\(depthShape.1)",
            "pairMs": stats(sumT), "segInPairMs": stats(segT), "depthInPairMs": stats(depthT),
            "thermalEnd": HackEyeBenchmarks.thermalName(),
        ]
    }

    /// BGRA pixel buffer with the PNG's 8-bit RGB values copied as they are (no colour management),
    /// so the model sees exactly the Lab's input.
    static func pixelBuffer(png: URL, width: Int, height: Int) throws -> CVPixelBuffer {
        let image = try XCTUnwrap(UIImage(contentsOfFile: png.path)?.cgImage, "cannot decode \(png.lastPathComponent)")
        XCTAssertEqual(image.width, width); XCTAssertEqual(image.height, height)
        // Decode into an RGBA buffer in the image's own colour space: no conversion of the values.
        let space = image.colorSpace ?? CGColorSpace(name: CGColorSpace.sRGB)!
        var rgba = [UInt8](repeating: 0, count: width * height * 4)
        rgba.withUnsafeMutableBytes { buf in
            let ctx = CGContext(data: buf.baseAddress, width: width, height: height, bitsPerComponent: 8,
                                bytesPerRow: width * 4, space: space,
                                bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue)
            ctx?.draw(image, in: CGRect(x: 0, y: 0, width: width, height: height))
        }
        let pb = try ImageLetterboxer.makePixelBuffer(width: width, height: height)
        CVPixelBufferLockBaseAddress(pb, [])
        defer { CVPixelBufferUnlockBaseAddress(pb, []) }
        let rowBytes = CVPixelBufferGetBytesPerRow(pb)
        let dst = try XCTUnwrap(CVPixelBufferGetBaseAddress(pb)).assumingMemoryBound(to: UInt8.self)
        for y in 0..<height {
            for x in 0..<width {
                let s = (y * width + x) * 4, d = y * rowBytes + x * 4
                dst[d] = rgba[s + 2]; dst[d + 1] = rgba[s + 1]; dst[d + 2] = rgba[s]; dst[d + 3] = 255
            }
        }
        return pb
    }

    /// Bilinear upsample of (1, C, h, w) logits to outW x outH with align_corners=False
    /// (torch.nn.functional.interpolate), then the argmax over C per output pixel.
    static func upsampledArgmax(_ a: MLMultiArray, outW: Int, outH: Int) -> [Int] {
        let c = a.shape[1].intValue, h = a.shape[2].intValue, w = a.shape[3].intValue
        let sc = a.strides[1].intValue, sh = a.strides[2].intValue, sw = a.strides[3].intValue
        // Logits as Float, [c][h][w] contiguous.
        var src = [Float](repeating: 0, count: c * h * w)
        func load<T: BinaryFloatingPoint>(_ p: UnsafePointer<T>) {
            for k in 0..<c { for y in 0..<h { for x in 0..<w {
                src[(k * h + y) * w + x] = Float(p[k * sc + y * sh + x * sw])
            } } }
        }
        if a.dataType == .float16 {
            load(a.dataPointer.assumingMemoryBound(to: Float16.self))
        } else {
            load(a.dataPointer.assumingMemoryBound(to: Float.self))
        }
        // Source coordinate per output index: (i + 0.5) * in/out - 0.5, clamped at 0 (PyTorch).
        func taps(_ out: Int, _ inn: Int) -> [(Int, Int, Float)] {
            let scale = Float(inn) / Float(out)
            return (0..<out).map { i in
                let s = max((Float(i) + 0.5) * scale - 0.5, 0)
                let i0 = min(Int(s), inn - 1)
                let i1 = min(i0 + 1, inn - 1)
                return (i0, i1, s - Float(i0))
            }
        }
        let tx = taps(outW, w), ty = taps(outH, h)
        var labels = [Int](repeating: 0, count: outW * outH)
        src.withUnsafeBufferPointer { p in
            let plane = h * w
            for oy in 0..<outH {
                let (y0, y1, fy) = ty[oy]
                for ox in 0..<outW {
                    let (x0, x1, fx) = tx[ox]
                    let w00 = (1 - fy) * (1 - fx), w01 = (1 - fy) * fx, w10 = fy * (1 - fx), w11 = fy * fx
                    let i00 = y0 * w + x0, i01 = y0 * w + x1, i10 = y1 * w + x0, i11 = y1 * w + x1
                    var best = 0
                    var bestV = -Float.infinity
                    var base = 0
                    for k in 0..<c {
                        let v = w00 * p[base + i00] + w01 * p[base + i01] + w10 * p[base + i10] + w11 * p[base + i11]
                        if v > bestV { bestV = v; best = k }
                        base += plane
                    }
                    labels[oy * outW + ox] = best
                }
            }
        }
        return labels
    }

    static func writeJSON(_ obj: Any, _ name: String) throws {
        let data = try JSONSerialization.data(withJSONObject: obj, options: [.prettyPrinted, .sortedKeys])
        try data.write(to: try HackEyeBenchmarks.outputDir().appendingPathComponent(name))
        let a = XCTAttachment(data: data, uniformTypeIdentifier: "public.json")
        a.name = name; a.lifetime = .keepAlways
        XCTContext.runActivity(named: name) { $0.add(a) }
    }
}

// MARK: - NPY v1 reader (enough for the u8 class-id arrays)

struct NPYArray {
    let descr: String
    let shape: [Int]
    let bytes: [UInt8]
    let offset: Int  // start of the data in `bytes`

    init(url: URL) throws {
        let data = try Data(contentsOf: url)
        bytes = [UInt8](data)
        guard bytes.count > 10, bytes[0] == 0x93, String(decoding: bytes[1..<6], as: UTF8.self) == "NUMPY" else {
            throw NSError(domain: "NPY", code: 1, userInfo: [NSLocalizedDescriptionKey: "not an NPY file"])
        }
        let headerLen: Int
        if bytes[6] == 1 {
            headerLen = Int(bytes[8]) | Int(bytes[9]) << 8
            offset = 10 + headerLen
        } else {
            headerLen = Int(bytes[8]) | Int(bytes[9]) << 8 | Int(bytes[10]) << 16 | Int(bytes[11]) << 24
            offset = 12 + headerLen
        }
        let header = String(decoding: bytes[(offset - headerLen)..<offset], as: UTF8.self)
        func value(_ key: String) -> String? {
            guard let r = header.range(of: "'\(key)': ") else { return nil }
            return String(header[r.upperBound...])
        }
        descr = value("descr").map { String($0.dropFirst().prefix { $0 != "'" }) } ?? ""
        if value("fortran_order")?.hasPrefix("True") == true {
            throw NSError(domain: "NPY", code: 2, userInfo: [NSLocalizedDescriptionKey: "fortran order not supported"])
        }
        let shapeText = value("shape").map { String($0.dropFirst().prefix { $0 != ")" }) } ?? ""
        shape = shapeText.split(separator: ",").compactMap { Int($0.trimmingCharacters(in: .whitespaces)) }
    }

    private var count: Int { shape.reduce(1, *) }

    private func load<T>(_ t: T.Type) -> [T] {
        bytes.withUnsafeBytes { raw in
            Array(UnsafeRawBufferPointer(rebasing: raw[offset...]).bindMemory(to: T.self).prefix(count))
        }
    }

    /// `<f4` / `<f8` / `<f2` as Float.
    var floats: [Float] {
        switch descr {
        case "<f4": return load(Float.self)
        case "<f8": return load(Double.self).map(Float.init)
        case "<f2": return load(Float16.self).map(Float.init)
        default: return []
        }
    }

    var doubles: [Double] {
        switch descr {
        case "<f8": return load(Double.self)
        case "<f4": return load(Float.self).map(Double.init)
        default: return []
        }
    }
}
