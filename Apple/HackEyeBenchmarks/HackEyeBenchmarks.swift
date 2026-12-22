//
//  HackEyeBenchmarks.swift
//  HackEyeBenchmarks
//
//  Benchmark-only target. Times Core ML models on a physical device and sanity-checks the
//  v26.4.2 perception student on one real camera frame. Nothing here is wired into the app
//  pipeline; the target is hosted by HackEye.app only so it can use the app's camera
//  permission and `ImageLetterboxer` (the app's preprocessing path).
//
//  Results go to the console (lines prefixed "BENCH|"), to XCTest attachments, and to
//  <app container>/Documents/HackEyeBenchmarks/ (JSON + PNGs), which can be pulled with
//  `xcrun devicectl device copy from --domain-type appDataContainer --domain-identifier pt.brulai.HackEye`.
//
//  DA2 reference: push Apple's DepthAnythingV2SmallF16.mlpackage into the app's Documents
//  folder first (it is deliberately not part of this repo); the test skips if it is missing.
//
//  HKM26.1 D4 depth candidates: copy HackEyeBenchmarks/DepthCandidates/ (git-ignored, excluded
//  from this target) to <app container>/Documents/DepthCandidates/ with `xcrun devicectl device
//  copy to`; the tests skip if its manifest.json is missing.
//

import XCTest
import CoreML
import CoreImage
import CoreImage.CIFilterBuiltins
import AVFoundation
import UIKit
import Darwin
@testable import HackEye

// MARK: - Result types

struct BenchResult: Codable {
    let model: String
    let shape: String            // W x H
    let computeUnits: String     // MLModelConfiguration.computeUnits used
    let computeSplit: String?    // MLComputePlan preferred-device split (by estimated cost)
    let compileMs: Double?       // on-device MLModel.compileModel, when applicable
    let loadMs: Double
    let firstPredictionMs: Double
    let medianMs: Double
    let p90Ms: Double
    let minMs: Double
    let maxMs: Double
    let peakFootprintMB: Double  // process phys_footprint peak while loaded + predicting
    let footprintDeltaMB: Double // peak minus footprint before load
    let thermalStart: String
    let thermalEnd: String
    let device: String
    let osVersion: String
    var aneFallbacks: [String]? = nil // ops planned off the Neural Engine: "type device cost%" (depth candidates)
    var thermalWaitS: Double? = nil   // seconds waited for thermal state nominal before loading
}

// MARK: - Benchmarks

@MainActor
final class HackEyeBenchmarks: XCTestCase {

    static let warmupCount = 10
    static let timedCount = 50

    static let studentName = "Student-HackEye26.4-48-736-int8"
    static let appSegName = "yolo26s-semINT8512x896"
    static let da2Name = "DepthAnythingV2SmallF16"

    override func setUpWithError() throws {
        #if targetEnvironment(simulator)
        throw XCTSkip("HackEyeBenchmarks only produce meaningful numbers on a physical device.")
        #endif
        continueAfterFailure = true
    }

    // MARK: Student (both enumerated shapes, one MLModel instance)

    func testStudentTimings() async throws {
        let url = try XCTUnwrap(
            Bundle(for: Self.self).url(forResource: Self.studentName, withExtension: "mlmodelc"),
            "\(Self.studentName).mlmodelc missing from the benchmark bundle"
        )
        let split = await Self.computeSplit(compiledURL: url)
        let results = try Self.bench(
            name: Self.studentName, compiledURL: url, compileMs: nil, computeSplit: split,
            shapes: [(1280, 736), (736, 1280)]
        )
        try Self.report(results, file: "student")
    }

    // MARK: Former app seg model (removed from the app in 26.1), at its own shape

    func testAppSegModelTimings() async throws {
        // Baseline for the student comparison. No longer shipped in the app; bundled here.
        let url = try XCTUnwrap(
            Bundle(for: Self.self).url(forResource: Self.appSegName, withExtension: "mlmodelc"),
            "\(Self.appSegName).mlmodelc missing from the benchmark bundle"
        )
        let split = await Self.computeSplit(compiledURL: url)
        let results = try Self.bench(
            name: Self.appSegName, compiledURL: url, compileMs: nil, computeSplit: split,
            shapes: [(512, 896)]
        )
        try Self.report(results, file: "app_seg")
    }

    // MARK: DA2 Small F16 reference, at its native shape

    func testDA2Timings() async throws {
        let pkg = Self.documentsURL.appendingPathComponent("\(Self.da2Name).mlpackage")
        guard FileManager.default.fileExists(atPath: pkg.path) else {
            throw XCTSkip("Push \(Self.da2Name).mlpackage into the app's Documents folder to run the DA2 reference.")
        }
        let t0 = Self.nowMs()
        let compiled = try await MLModel.compileModel(at: pkg)
        let compileMs = Self.nowMs() - t0
        defer { try? FileManager.default.removeItem(at: compiled) }

        let split = await Self.computeSplit(compiledURL: compiled)
        // Native input read from the model, not hard-coded (expected 518 x 392).
        let cfg = MLModelConfiguration()
        cfg.computeUnits = .all
        let probe = try MLModel(contentsOf: compiled, configuration: cfg)
        let c = try XCTUnwrap(probe.modelDescription.inputDescriptionsByName["image"]?.imageConstraint)
        let shape = (c.pixelsWide, c.pixelsHigh)

        let results = try Self.bench(
            name: Self.da2Name, compiledURL: compiled, compileMs: compileMs, computeSplit: split,
            shapes: [shape]
        )
        try Self.report(results, file: "da2")
    }

    // MARK: HKM26.1 D4 depth candidates (untrained; latency / placement only)

    /// Every package in Documents/DepthCandidates/manifest.json, at each of its shapes, with
    /// computeUnits = .all.
    func testDepthCandidateTimings() async throws {
        try await runDepthCandidates(computeUnits: .all, file: "depth_candidates")
    }

    /// The packages whose .all plan puts more than 5 % of the cost on the GPU or CPU (or, when the
    /// plan has no cost estimates, any op), again with computeUnits = .cpuAndNeuralEngine (the
    /// ANE-only latency).
    func testDepthCandidateTimingsCPUAndANE() async throws {
        try await runDepthCandidates(computeUnits: .cpuAndNeuralEngine, file: "depth_candidates_cpu_ane",
                                     onlyIfOffANEAbove: 5)
    }

    struct DepthCandidate: Decodable {
        let package: String
        let shapes: [[Int]]  // [W, H]
    }

    /// Manifest order, optionally narrowed by Documents/DepthCandidates/only.txt (one package stem
    /// per line). Per package: wait for thermal nominal, compile on device, compute plan, bench
    /// every shape, delete the compiled model.
    private func runDepthCandidates(computeUnits: MLComputeUnits, file: String,
                                    onlyIfOffANEAbove threshold: Double? = nil) async throws {
        let dir = Self.documentsURL.appendingPathComponent("DepthCandidates", isDirectory: true)
        let manifestURL = dir.appendingPathComponent("manifest.json")
        guard FileManager.default.fileExists(atPath: manifestURL.path) else {
            throw XCTSkip("Copy the depth candidates into the app's Documents/DepthCandidates/ first.")
        }
        let raw = try Data(contentsOf: manifestURL)
        let manifest = try JSONDecoder().decode([String: DepthCandidate].self, from: raw)
        // JSON objects are unordered once decoded; recover the file order from the key positions.
        let text = String(decoding: raw, as: UTF8.self)
        let position = { (stem: String) in text.range(of: "\"\(stem)\"")?.lowerBound ?? text.endIndex }
        var stems = manifest.keys.sorted { position($0) < position($1) }
        let onlyURL = dir.appendingPathComponent("only.txt")
        if let only = try? String(contentsOf: onlyURL, encoding: .utf8) {
            let keep = Set(only.split(whereSeparator: \.isNewline).map { $0.trimmingCharacters(in: .whitespaces) })
            stems = stems.filter { keep.contains($0) }
            print("BENCH|only.txt|\(stems.count) packages")
        }

        var results: [BenchResult] = []
        for stem in stems {
            guard let entry = manifest[stem] else { continue }
            let waited = await Self.waitForNominalThermal()
            print(String(format: "BENCH|thermalwait|%@|%.0fs|%@", stem, waited, Self.thermalName()))

            let pkg = dir.appendingPathComponent(entry.package)
            let compiled: URL, compileMs: Double
            do {
                let t0 = Self.nowMs()
                compiled = try await MLModel.compileModel(at: pkg)
                compileMs = Self.nowMs() - t0
            } catch {
                print("BENCH|\(stem)|compile error|\(error)")
                XCTFail("\(stem) compile: \(error)")
                continue
            }
            defer { try? FileManager.default.removeItem(at: compiled) }

            let planAll = await Self.computePlan(compiledURL: compiled)
            if let threshold {
                // Without cost estimates (enumerated shapes) any op planned off the ANE counts.
                let off = (planAll.share["GPU"] ?? 0) + (planAll.share["CPU"] ?? 0) + (planAll.share["other"] ?? 0)
                let costKnown = !planAll.share.isEmpty
                guard costKnown ? off > threshold : !planAll.fallbacks.isEmpty else {
                    print(String(format: "BENCH|%@|skip|off-ANE %.1f%% <= %.0f%% under .all", stem, off, threshold))
                    continue
                }
            }
            let plan = computeUnits == .all
                ? planAll : await Self.computePlan(compiledURL: compiled, computeUnits: computeUnits)
            for f in plan.fallbacks { print("BENCH|fallback|\(stem)|\(f)") }

            do {
                var rows = try Self.bench(
                    name: stem, compiledURL: compiled, compileMs: compileMs, computeSplit: plan.split,
                    shapes: entry.shapes.map { ($0[0], $0[1]) }, computeUnits: computeUnits)
                for i in rows.indices {
                    rows[i].aneFallbacks = plan.fallbacks
                    rows[i].thermalWaitS = waited
                    print(Self.benchLine(rows[i]))
                }
                results += rows
            } catch {
                print("BENCH|\(stem)|load/predict error|\(error)")
                XCTFail("\(stem) load/predict: \(error)")
            }
            // Written after every package so a crash mid-set keeps what was measured.
            try Self.report(results, file: file, printLines: false)
        }
    }

    // MARK: Real-frame sanity check for the student

    func testStudentRealFrameSanity() async throws {
        let url = try XCTUnwrap(Bundle(for: Self.self).url(forResource: Self.studentName, withExtension: "mlmodelc"))
        let cfg = MLModelConfiguration()
        cfg.computeUnits = .all
        let model = try MLModel(contentsOf: url, configuration: cfg)

        // One frame from the app's camera path settings (back wide camera, default preset,
        // 420f), rotated horizon-level for however the phone is held. Landscape -> 1280x736,
        // portrait -> 736x1280.
        let granted = await AVCaptureDevice.requestAccess(for: .video)
        try XCTSkipUnless(granted, "Camera permission not granted to HackEye on the device.")
        let (frame, rotation) = try Self.grabFrame()
        let landscape = frame.extent.width > frame.extent.height
        let (dstW, dstH) = landscape ? (1280, 736) : (736, 1280)

        // Same preprocessing the app uses for its seg model.
        let (letterboxed, meta) = ImageLetterboxer.letterboxWithMeta(
            frame, srcW: frame.extent.width, srcH: frame.extent.height,
            dstW: Double(dstW), dstH: Double(dstH))
        let pb = try ImageLetterboxer.makePixelBuffer(width: dstW, height: dstH)
        ImageLetterboxer.render(letterboxed, to: pb)

        let out = try await model.prediction(from: MLDictionaryFeatureProvider(
            dictionary: ["image": MLFeatureValue(pixelBuffer: pb)]))
        let seg = try XCTUnwrap(out.featureValue(for: "seg")?.multiArrayValue)
        let depth = try XCTUnwrap(out.featureValue(for: "depth")?.multiArrayValue)

        let segShape = seg.shape.map(\.intValue)
        let depthShape = depth.shape.map(\.intValue)
        XCTAssertEqual(segShape, [1, 48, dstH / 8, dstW / 8])
        XCTAssertEqual(depthShape, [1, 1, dstH / 4, dstW / 4])

        // Valid (non-letterbox) region in model-input pixels.
        let valid = CGRect(x: meta.padX, y: meta.padY,
                           width: meta.srcW * meta.scale, height: meta.srcH * meta.scale)

        // Seg: argmax per grid cell, histograms for whole frame / top third / bottom third.
        let gh = segShape[2], gw = segShape[3]
        let labels = Self.argmax(seg)
        func histogram(_ y0: Double, _ y1: Double) -> [(String, Double)] {
            var counts = [Int](repeating: 0, count: 48); var total = 0
            for gy in 0..<gh {
                let py = (Double(gy) + 0.5) * 8
                let ry = (py - valid.minY) / valid.height
                guard ry >= y0, ry < y1 else { continue }
                for gx in 0..<gw {
                    let px = (Double(gx) + 0.5) * 8
                    guard px >= valid.minX, px < valid.maxX else { continue }
                    counts[labels[gy * gw + gx]] += 1; total += 1
                }
            }
            return counts.enumerated().filter { $0.element > 0 }
                .sorted { $0.element > $1.element }.prefix(5)
                .map { (Self.classNames[$0.offset], 100 * Double($0.element) / Double(max(total, 1))) }
        }
        func fmt(_ h: [(String, Double)]) -> String { h.map { "\($0.0) \(String(format: "%.0f", $0.1))%" }.joined(separator: ", ") }
        let histAll = histogram(0, 1), histTop = histogram(0, 1.0 / 3), histBottom = histogram(2.0 / 3, 1)

        // Depth: lower-centre box (x 40-60 %, y 70-90 % of the valid area) + global health.
        let dh = depthShape[2], dw = depthShape[3]
        let d = Self.floats(depth)
        var box: [Float] = []; var nanCount = 0, zeroCount = 0
        var finite: [Float] = []
        for y in 0..<dh {
            for x in 0..<dw {
                let v = d[y * dw + x]
                if !v.isFinite { nanCount += 1; continue }
                if v == 0 { zeroCount += 1 }
                finite.append(v)
                let rx = ((Double(x) + 0.5) * 4 - valid.minX) / valid.width
                let ry = ((Double(y) + 0.5) * 4 - valid.minY) / valid.height
                if rx >= 0.4, rx < 0.6, ry >= 0.7, ry < 0.9 { box.append(v) }
            }
        }
        finite.sort(); box.sort()
        let boxMedian = box.isEmpty ? Float.nan : box[box.count / 2]
        let summary: [String: String] = [
            "input": "\(dstW)x\(dstH)",
            "cameraFrame": "\(Int(frame.extent.width))x\(Int(frame.extent.height)) rotation \(Int(rotation))",
            "segShape": "\(segShape)", "segDataType": "\(seg.dataType.rawValue == MLMultiArrayDataType.float16.rawValue ? "Float16" : "Float32")",
            "depthShape": "\(depthShape)",
            "segTop5Frame": fmt(histAll), "segTop5TopThird": fmt(histTop), "segTop5BottomThird": fmt(histBottom),
            "depthLowerCentreMedianM": String(format: "%.2f", boxMedian),
            "depthLowerCentreRangeM": box.isEmpty ? "n/a" : String(format: "%.2f-%.2f", box[box.count / 10], box[box.count * 9 / 10]),
            "depthFrameMinMaxM": finite.isEmpty ? "n/a" : String(format: "%.2f / %.2f", finite.first!, finite.last!),
            "depthNaNOrInf": "\(nanCount)", "depthZeros": "\(zeroCount)",
        ]
        for (k, v) in summary.sorted(by: { $0.key < $1.key }) { print("BENCH|sanity|\(k)|\(v)") }

        XCTAssertEqual(nanCount, 0, "depth has NaN/Inf values")
        XCTAssertTrue(boxMedian.isFinite && boxMedian > 0.3 && boxMedian < 30,
                      "lower-centre depth \(boxMedian) m is not 'a few metres'")

        // Images for eyeballing: the frame as fed, the seg argmax (8x nearest upsample) blended
        // over it, and the depth map.
        let ctx = ImageLetterboxer.ciContext
        let inputCG = try XCTUnwrap(ctx.createCGImage(letterboxed, from: CGRect(x: 0, y: 0, width: dstW, height: dstH)))
        let inputRGBA = Self.rgba(of: inputCG)
        var overlay = [UInt8](repeating: 255, count: dstW * dstH * 4)
        for y in 0..<dstH {
            for x in 0..<dstW {
                let cls = labels[min(y / 8, gh - 1) * gw + min(x / 8, gw - 1)]
                let c = Self.palette(cls)
                let i = (y * dstW + x) * 4
                for k in 0..<3 { overlay[i + k] = UInt8(0.45 * Double(inputRGBA[i + k]) + 0.55 * Double(c[k])) }
            }
        }
        let dMax = finite.isEmpty ? 1 : max(finite[finite.count * 95 / 100], 0.1)
        var depthImg = [UInt8](repeating: 255, count: dw * dh * 4)
        for i in 0..<(dw * dh) {
            let v = d[i].isFinite ? min(d[i] / dMax, 1) : 0
            let g = UInt8(255 * (1 - v)) // near = bright
            depthImg[i * 4] = g; depthImg[i * 4 + 1] = g; depthImg[i * 4 + 2] = g
        }

        let dir = try Self.outputDir()
        let files: [(String, Data?)] = [
            ("sanity_input.png", UIImage(cgImage: inputCG).pngData()),
            ("sanity_seg_overlay.png", Self.png(overlay, dstW, dstH)),
            ("sanity_depth.png", Self.png(depthImg, dw, dh)),
            ("sanity.json", try JSONSerialization.data(withJSONObject: summary, options: [.prettyPrinted, .sortedKeys])),
        ]
        for (name, data) in files {
            guard let data else { continue }
            try data.write(to: dir.appendingPathComponent(name))
            let a = XCTAttachment(data: data, uniformTypeIdentifier: name.hasSuffix(".png") ? "public.png" : "public.json")
            a.name = name; a.lifetime = .keepAlways; add(a)
        }
    }
}

// MARK: - Timing

extension HackEyeBenchmarks {

    /// Loads the model once (computeUnits = .all unless given), then per shape: first prediction,
    /// `warmupCount` warm-ups, `timedCount` timed predictions. Models with a `cond` input get
    /// zeros of its shape (the depth candidates' camera height / pitch conditioning).
    static func bench(name: String, compiledURL: URL, compileMs: Double?, computeSplit: String?,
                      shapes: [(Int, Int)], computeUnits: MLComputeUnits = .all) throws -> [BenchResult] {
        var results: [BenchResult] = []
        try autoreleasepool {
            let baseline = footprintBytes()
            var peak = baseline
            let thermalStart = thermalName()

            let cfg = MLModelConfiguration()
            cfg.computeUnits = computeUnits
            let t0 = nowMs()
            let model = try MLModel(contentsOf: compiledURL, configuration: cfg)
            let loadMs = nowMs() - t0
            peak = max(peak, footprintBytes())

            var cond: MLMultiArray?
            if let c = model.modelDescription.inputDescriptionsByName["cond"]?.multiArrayConstraint {
                let a = try MLMultiArray(shape: c.shape, dataType: .float32)
                for i in 0..<a.count { a[i] = 0 }
                cond = a
            }

            for (w, h) in shapes {
                var inputs: [String: MLFeatureValue] = [
                    "image": MLFeatureValue(pixelBuffer: try noiseBuffer(width: w, height: h))]
                if let cond { inputs["cond"] = MLFeatureValue(multiArray: cond) }
                let provider = try MLDictionaryFeatureProvider(dictionary: inputs)

                let f0 = nowMs()
                _ = try model.prediction(from: provider)
                let firstMs = nowMs() - f0

                for _ in 0..<warmupCount {
                    _ = try model.prediction(from: provider)
                }
                peak = max(peak, footprintBytes())

                var times: [Double] = []
                for _ in 0..<timedCount {
                    let s = nowMs()
                    _ = try model.prediction(from: provider)
                    times.append(nowMs() - s)
                    peak = max(peak, footprintBytes())
                }
                times.sort()
                let median = (times[times.count / 2 - 1] + times[times.count / 2]) / 2
                let p90 = times[Int((0.9 * Double(times.count)).rounded(.up)) - 1]

                results.append(BenchResult(
                    model: name, shape: "\(w)x\(h)", computeUnits: unitsName(computeUnits), computeSplit: computeSplit,
                    compileMs: compileMs, loadMs: loadMs, firstPredictionMs: firstMs,
                    medianMs: median, p90Ms: p90, minMs: times.first!, maxMs: times.last!,
                    peakFootprintMB: Double(peak) / 1_048_576,
                    footprintDeltaMB: Double(peak &- baseline) / 1_048_576,
                    thermalStart: thermalStart, thermalEnd: thermalName(),
                    device: deviceModel(), osVersion: UIDevice.current.systemVersion))
            }
        }
        return results
    }

    static func benchLine(_ r: BenchResult) -> String {
        String(format: "BENCH|%@|%@|units=%@|split=%@|compile=%@|load=%.1fms|first=%.1fms|median=%.2fms|p90=%.2fms|min=%.2f|max=%.2f|peak=%.0fMB|delta=%.0fMB|thermal=%@->%@|%@ iOS %@",
               r.model, r.shape, r.computeUnits, r.computeSplit ?? "n/a",
               r.compileMs.map { String(format: "%.0fms", $0) } ?? "n/a",
               r.loadMs, r.firstPredictionMs, r.medianMs, r.p90Ms, r.minMs, r.maxMs,
               r.peakFootprintMB, r.footprintDeltaMB, r.thermalStart, r.thermalEnd,
               r.device, r.osVersion)
    }

    static func report(_ results: [BenchResult], file: String, printLines: Bool = true) throws {
        if printLines {
            for r in results { print(benchLine(r)) }
        }
        let enc = JSONEncoder()
        enc.outputFormatting = [.prettyPrinted, .sortedKeys]
        let data = try enc.encode(results)
        try data.write(to: try outputDir().appendingPathComponent("timings_\(file).json"))
        let a = XCTAttachment(data: data, uniformTypeIdentifier: "public.json")
        a.name = "timings_\(file).json"; a.lifetime = .keepAlways
        XCTContext.runActivity(named: "timings \(file)") { $0.add(a) }
    }

    /// Preferred-device split from MLComputePlan, weighted by estimated op cost (what the
    /// Xcode performance report shows as the compute-unit mapping).
    static func computeSplit(compiledURL: URL) async -> String? {
        await computePlan(compiledURL: compiledURL).split
    }

    /// `computeSplit` plus the per-device cost shares and the ops whose preferred device is
    /// not the Neural Engine ("type device cost%", most expensive first, top `fallbackCount`).
    static func computePlan(compiledURL: URL, computeUnits: MLComputeUnits = .all, fallbackCount: Int = 12)
        async -> (split: String, share: [String: Double], fallbacks: [String]) {
        let cfg = MLModelConfiguration()
        cfg.computeUnits = computeUnits
        do {
            let plan = try await MLComputePlan.load(contentsOf: compiledURL, configuration: cfg)
            guard case let .program(program) = plan.modelStructure,
                  let main = program.functions["main"] else { return ("not an mlprogram", [:], []) }
            var cost: [String: Double] = [:], ops: [String: Int] = [:]
            var offANE: [(type: String, device: String, cost: Double)] = []
            for op in main.block.operations {
                guard let usage = plan.deviceUsage(for: op) else { continue }
                let key: String
                switch usage.preferred {
                case .neuralEngine: key = "ANE"
                case .gpu: key = "GPU"
                case .cpu: key = "CPU"
                @unknown default: key = "other"
                }
                let w = plan.estimatedCost(of: op)?.weight ?? 0
                cost[key, default: 0] += w
                ops[key, default: 0] += 1
                if key != "ANE" { offANE.append((op.operatorName, key, w)) }
            }
            // Core ML gives no cost estimates for models with enumerated input shapes; say so
            // instead of printing 0 %, and leave `share` empty.
            let hasCost = cost.values.reduce(0, +) > 0
            let totalCost = max(cost.values.reduce(0, +), 1e-9)
            let totalOps = ops.values.reduce(0, +)
            let split = ["ANE", "GPU", "CPU", "other"].compactMap { k in
                guard let n = ops[k] else { return nil }
                return hasCost
                    ? String(format: "%@ %.0f%% (%d ops)", k, 100 * (cost[k] ?? 0) / totalCost, n)
                    : "\(k) \(n) ops"
            }.joined(separator: " / ") + " of \(totalOps) ops" + (hasCost ? "" : " (cost n/a)")
            let fallbacks = offANE.sorted { $0.cost > $1.cost }.prefix(fallbackCount).map {
                hasCost ? String(format: "%@ %@ %.2f%%", $0.type, $0.device, 100 * $0.cost / totalCost)
                        : "\($0.type) \($0.device) cost n/a"
            }
            return (split, hasCost ? cost.mapValues { 100 * $0 / totalCost } : [:], fallbacks)
        } catch {
            return ("compute plan error: \(error)", [:], [])
        }
    }

    /// BGRA buffer from the app's own `ImageLetterboxer` helpers, filled with noise so the
    /// timing isn't flattered by a constant image.
    static func noiseBuffer(width: Int, height: Int) throws -> CVPixelBuffer {
        let pb = try ImageLetterboxer.makePixelBuffer(width: width, height: height)
        let noise = CIFilter.randomGenerator().outputImage!
            .cropped(to: CGRect(x: 0, y: 0, width: width, height: height))
        ImageLetterboxer.render(noise, to: pb)
        return pb
    }
}

// MARK: - Camera frame

extension HackEyeBenchmarks {

    private final class FrameGrabber: NSObject, AVCaptureVideoDataOutputSampleBufferDelegate {
        private let lock = NSLock()
        private var remaining: Int
        private(set) var buffer: CVPixelBuffer?
        let done = DispatchSemaphore(value: 0)

        init(skip: Int) { remaining = skip }

        func captureOutput(_ output: AVCaptureOutput, didOutput sampleBuffer: CMSampleBuffer,
                           from connection: AVCaptureConnection) {
            lock.lock(); defer { lock.unlock() }
            guard buffer == nil else { return }
            if remaining > 0 { remaining -= 1; return }  // let exposure / focus settle
            buffer = CMSampleBufferGetImageBuffer(sampleBuffer)
            done.signal()
        }
    }

    /// Mirrors `CameraIphone.connect`: back wide-angle camera, default session preset,
    /// 420YpCbCr8BiPlanarFullRange, CIImage(cvPixelBuffer:). The app hard-codes rotation 90
    /// (portrait); here the rotation follows gravity so a landscape-held phone gives an upright
    /// landscape frame.
    static func grabFrame() throws -> (CIImage, CGFloat) {
        guard let device = AVCaptureDevice.default(.builtInWideAngleCamera, for: .video, position: .back) else {
            throw XCTSkip("No back wide-angle camera")
        }
        let session = AVCaptureSession()
        session.beginConfiguration()
        let input = try AVCaptureDeviceInput(device: device)
        guard session.canAddInput(input) else { throw XCTSkip("Cannot add camera input") }
        session.addInput(input)
        let output = AVCaptureVideoDataOutput()
        output.alwaysDiscardsLateVideoFrames = true
        output.videoSettings = [kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_420YpCbCr8BiPlanarFullRange]
        let grabber = FrameGrabber(skip: 45)
        output.setSampleBufferDelegate(grabber, queue: DispatchQueue(label: "bench.camera"))
        guard session.canAddOutput(output) else { throw XCTSkip("Cannot add camera output") }
        session.addOutput(output)
        let coordinator = AVCaptureDevice.RotationCoordinator(device: device, previewLayer: nil)
        let rotation = coordinator.videoRotationAngleForHorizonLevelCapture
        if let conn = output.connection(with: .video), conn.isVideoRotationAngleSupported(rotation) {
            conn.videoRotationAngle = rotation
        }
        session.commitConfiguration()
        session.startRunning()
        defer { session.stopRunning() }

        guard grabber.done.wait(timeout: .now() + 15) == .success, let pb = grabber.buffer else {
            throw XCTSkip("No camera frame within 15 s")
        }
        return (CIImage(cvPixelBuffer: pb), rotation)
    }
}

// MARK: - Helpers

extension HackEyeBenchmarks {

    /// HackEye26.1-48 taxonomy, from common/config/safety_mapping_hackeye48.json.
    static let classNames = [
        "animal", "barrier", "curb", "barrier fence", "barrier guard-rail", "divider", "barrier wall",
        "flat bike-lane", "crosswalk", "flat driveway", "parking", "flat pedestrian-area", "flat rail-track",
        "flat road", "flat road-shoulder", "flat service-lane", "flat sidewalk", "flat traffic-island",
        "structure bridge", "building", "structure tunnel", "person", "rider", "lane-line-dashed",
        "continuous solid", "marking-other", "discrete stop-line", "symbol bicycle", "nature mountain",
        "terrain", "nature sky", "nature snow", "nature vegetation", "nature water", "sign",
        "sidewalk-obstacle", "utility-cover", "pole", "object pothole", "traffic-light",
        "traffic-light pedestrians", "traffic-sign", "vehicle", "ego-vehicle", "void dynamic",
        "void ground", "void static", "void unlabeled",
    ]

    /// Readable colours for the classes that matter for the check; everything else gets a hash colour.
    static func palette(_ cls: Int) -> [UInt8] {
        switch Self.classNames[cls] {
        case "flat sidewalk", "flat pedestrian-area": return [0, 200, 0]
        case "flat road": return [220, 0, 0]
        case "crosswalk", "curb", "flat bike-lane": return [255, 140, 0]
        case "building": return [90, 90, 200]
        case "nature sky": return [120, 200, 255]
        case "nature vegetation", "terrain": return [0, 110, 40]
        case "vehicle": return [200, 0, 200]
        case "person", "rider": return [255, 255, 0]
        default:
            let h = UInt32(cls) &* 2_654_435_761
            return [UInt8(truncatingIfNeeded: h >> 8), UInt8(truncatingIfNeeded: h >> 16), UInt8(truncatingIfNeeded: h >> 24)]
        }
    }

    /// Argmax over the class axis of a (1, C, H, W) array, honouring strides.
    static func argmax(_ a: MLMultiArray) -> [Int] {
        let c = a.shape[1].intValue, h = a.shape[2].intValue, w = a.shape[3].intValue
        let sc = a.strides[1].intValue, sh = a.strides[2].intValue, sw = a.strides[3].intValue
        var out = [Int](repeating: 0, count: h * w)
        func run<T: BinaryFloatingPoint>(_ p: UnsafePointer<T>) {
            for y in 0..<h {
                for x in 0..<w {
                    let base = y * sh + x * sw
                    var best = 0; var bestV = p[base]
                    for k in 1..<c where p[base + k * sc] > bestV { bestV = p[base + k * sc]; best = k }
                    out[y * w + x] = best
                }
            }
        }
        if a.dataType == .float16 {
            run(a.dataPointer.assumingMemoryBound(to: Float16.self))
        } else {
            run(a.dataPointer.assumingMemoryBound(to: Float.self))
        }
        return out
    }

    /// Row-major floats of a (1, 1, H, W) array, honouring strides.
    static func floats(_ a: MLMultiArray) -> [Float] {
        let h = a.shape[2].intValue, w = a.shape[3].intValue
        let sh = a.strides[2].intValue, sw = a.strides[3].intValue
        var out = [Float](repeating: 0, count: h * w)
        func run<T: BinaryFloatingPoint>(_ p: UnsafePointer<T>) {
            for y in 0..<h { for x in 0..<w { out[y * w + x] = Float(p[y * sh + x * sw]) } }
        }
        if a.dataType == .float16 {
            run(a.dataPointer.assumingMemoryBound(to: Float16.self))
        } else {
            run(a.dataPointer.assumingMemoryBound(to: Float.self))
        }
        return out
    }

    static func rgba(of image: CGImage) -> [UInt8] {
        let w = image.width, h = image.height
        var px = [UInt8](repeating: 0, count: w * h * 4)
        px.withUnsafeMutableBytes { buf in
            let ctx = CGContext(data: buf.baseAddress, width: w, height: h, bitsPerComponent: 8, bytesPerRow: w * 4,
                                space: CGColorSpaceCreateDeviceRGB(),
                                bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)
            ctx?.draw(image, in: CGRect(x: 0, y: 0, width: w, height: h))
        }
        return px
    }

    static func png(_ rgba: [UInt8], _ w: Int, _ h: Int) -> Data? {
        guard let provider = CGDataProvider(data: Data(rgba) as CFData),
              let cg = CGImage(width: w, height: h, bitsPerComponent: 8, bitsPerPixel: 32, bytesPerRow: w * 4,
                               space: CGColorSpaceCreateDeviceRGB(),
                               bitmapInfo: CGBitmapInfo(rawValue: CGImageAlphaInfo.noneSkipLast.rawValue),
                               provider: provider, decode: nil, shouldInterpolate: false, intent: .defaultIntent)
        else { return nil }
        return UIImage(cgImage: cg).pngData()
    }

    static var documentsURL: URL {
        FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0]
    }

    static func outputDir() throws -> URL {
        let dir = documentsURL.appendingPathComponent("HackEyeBenchmarks", isDirectory: true)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        return dir
    }

    static func nowMs() -> Double { Double(DispatchTime.now().uptimeNanoseconds) / 1_000_000 }

    static func footprintBytes() -> UInt64 {
        var info = task_vm_info_data_t()
        var count = mach_msg_type_number_t(MemoryLayout<task_vm_info_data_t>.size / MemoryLayout<integer_t>.size)
        let kr = withUnsafeMutablePointer(to: &info) {
            $0.withMemoryRebound(to: integer_t.self, capacity: Int(count)) {
                task_info(mach_task_self_, task_flavor_t(TASK_VM_INFO), $0, &count)
            }
        }
        return kr == KERN_SUCCESS ? info.phys_footprint : 0
    }

    static func unitsName(_ u: MLComputeUnits) -> String {
        switch u {
        case .all: return "all"
        case .cpuAndNeuralEngine: return "cpuAndNeuralEngine"
        case .cpuAndGPU: return "cpuAndGPU"
        case .cpuOnly: return "cpuOnly"
        @unknown default: return "unknown"
        }
    }

    /// Polls until the thermal state is nominal or `maxSeconds` pass; returns the seconds waited.
    static func waitForNominalThermal(maxSeconds: Double = 90) async -> Double {
        let t0 = nowMs()
        while ProcessInfo.processInfo.thermalState != .nominal, nowMs() - t0 < maxSeconds * 1000 {
            try? await Task.sleep(for: .seconds(1))
        }
        return (nowMs() - t0) / 1000
    }

    static func thermalName() -> String {
        switch ProcessInfo.processInfo.thermalState {
        case .nominal: return "nominal"
        case .fair: return "fair"
        case .serious: return "serious"
        case .critical: return "critical"
        @unknown default: return "unknown"
        }
    }

    static func deviceModel() -> String {
        var sys = utsname()
        uname(&sys)
        return withUnsafeBytes(of: &sys.machine) { String(decoding: $0.prefix { $0 != 0 }, as: UTF8.self) }
    }
}
