//
//  SegFrontEnd.swift
//  HackEye
//
//  The segmentation half of the Lab's inference pass (HKA26.2 S1): letterbox the source frame (INTER_AREA on a black
//  canvas), run the seg model, upsample its logits to the input size and take the argmax (what Ultralytics'
//  `semantic_mask` gives the Lab), blank the letterbox padding to `nature sky`, crop it off and resize the class map to
//  the 240-wide grid with INTER_NEAREST.
//

import CoreML
import CoreVideo
import Foundation

public nonisolated enum Letterbox {
    /// engine/infer/segmentation/letterbox.py `LetterboxMeta`.
    public struct Meta: Sendable, Equatable {
        public let srcW: Double, srcH: Double, dstW: Double, dstH: Double
        public let scale: Double, padX: Double, padY: Double
    }

    // py: engine/infer/segmentation/letterbox.py:letterbox_params
    public static func params(srcW: Double, srcH: Double, dstW: Double, dstH: Double) -> Meta {
        let scale = min(dstW / max(srcW, 1e-9), dstH / max(srcH, 1e-9))
        let rw = Double(max(1, pyRound(srcW * scale))), rh = Double(max(1, pyRound(srcH * scale)))
        return Meta(srcW: srcW, srcH: srcH, dstW: dstW, dstH: dstH, scale: scale,
                    padX: (dstW - rw) / 2, padY: (dstH - rh) / 2)
    }

    /// The letterboxed RGB canvas: INTER_AREA resize (the phone path) pasted at `round(pad)` on black.
    // py: engine/infer/segmentation/letterbox.py:letterbox_with_meta (interpolation INTER_AREA)
    public static func letterbox(_ rgb: ImageU8, dstW: Int, dstH: Int) -> (ImageU8, Meta) {
        let meta = params(srcW: Double(rgb.width), srcH: Double(rgb.height), dstW: Double(dstW), dstH: Double(dstH))
        let rw = max(1, pyRound(Double(rgb.width) * meta.scale)), rh = max(1, pyRound(Double(rgb.height) * meta.scale))
        let resized = Resize.area(rgb, width: rw, height: rh)
        var canvas = ImageU8(width: dstW, height: dstH, channels: rgb.channels)
        let ox = pyRound(meta.padX), oy = pyRound(meta.padY), cn = rgb.channels
        for y in 0..<rh {
            let d = ((oy + y) * dstW + ox) * cn, s = y * rw * cn
            canvas.data.replaceSubrange(d..<(d + rw * cn), with: resized.data[s..<(s + rw * cn)])
        }
        return (canvas, meta)
    }
}

public nonisolated enum SegGrid {

    /// Grid height of a full-frame run: `round(gridW * srcH / srcW)`.
    public static func gridHeight(gridW: Int, srcW: Int, srcH: Int) -> Int {
        pyRound(Double(gridW) * Double(srcH) / Double(srcW))
    }

    /// Class ids of the model input (dstH x dstW, already argmaxed) -> the stored grid (gridH x gridW).
    // py: lab/stages/inference.py:_run_job (grid_from_semantic_mask, crop, INTER_NEAREST)
    public static func grid(classIDs: ImageU8, meta: Letterbox.Meta, gridW: Int, gridH: Int, skyClass: UInt8) -> ImageU8 {
        let masked = maskPadding(classIDs, meta: meta, skyClass: skyClass)
        let y0 = pyRound(meta.padY), y1 = pyRound(meta.padY + meta.srcH * meta.scale)
        let x0 = pyRound(meta.padX), x1 = pyRound(meta.padX + meta.srcW * meta.scale)
        return Resize.nearest(masked.crop(x0: x0, y0: y0, x1: x1, y1: y1), width: gridW, height: gridH)
    }

    /// Cells outside the letterbox's valid rows / columns become `skyClass`.
    // py: engine/infer/segmentation/grid.py:_mask_padding_and_finish
    public static func maskPadding(_ ids: ImageU8, meta: Letterbox.Meta, skyClass: UInt8) -> ImageU8 {
        let gw = ids.width, gh = ids.height
        let sx = meta.dstW / Double(gw), sy = meta.dstH / Double(gh)
        let c0 = Int((meta.padX / sx).rounded(.down)), c1 = Int(((meta.dstW - meta.padX) / sx).rounded(.up)) - 1
        let r0 = Int((meta.padY / sy).rounded(.down)), r1 = Int(((meta.dstH - meta.padY) / sy).rounded(.up)) - 1
        var out = ids
        for y in 0..<gh {
            for x in 0..<gw where y < r0 || y > r1 || x < c0 || x > c1 { out.data[y * gw + x] = skyClass }
        }
        return out
    }

    /// Bilinear upsample (align_corners=False, as torch `F.interpolate`) of (1, C, h, w) logits to outW x outH and
    /// the argmax over C per pixel (the first maximum wins, as torch.argmax).
    public static func upsampledArgmax(_ a: MLMultiArray, outW: Int, outH: Int) -> ImageU8 {
        let c = a.shape[1].intValue, h = a.shape[2].intValue, w = a.shape[3].intValue
        let sc = a.strides[1].intValue, sh = a.strides[2].intValue, sw = a.strides[3].intValue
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
        return upsampledArgmax(logits: src, classes: c, width: w, height: h, outW: outW, outH: outH)
    }

    /// The half-pixel bilinear taps (i0, i1, frac) of each output index (torch `F.interpolate`, align_corners=False).
    static func bilinearTaps(_ out: Int, _ inn: Int) -> [(Int, Int, Float)] {
        let scale = Float(inn) / Float(out)
        return (0..<out).map { i in
            let s = max((Float(i) + 0.5) * scale - 0.5, 0)
            let i0 = min(Int(s), inn - 1)
            return (i0, min(i0 + 1, inn - 1), s - Float(i0))
        }
    }

    /// The stored grid straight from the logits: `grid(classIDs: upsampledArgmax(logits, canvas size), ...)` with the
    /// argmax taken only at the canvas pixels the nearest-neighbour grid reads (the same grid, about 1/30 of the work:
    /// 240 x 135 points instead of 1280 x 736).
    public static func sampledGrid(_ a: MLMultiArray, meta: Letterbox.Meta, gridW: Int, gridH: Int, skyClass: UInt8) -> ImageU8 {
        let outW = Int(meta.dstW), outH = Int(meta.dstH)
        let c = a.shape[1].intValue, h = a.shape[2].intValue, w = a.shape[3].intValue
        let sc = a.strides[1].intValue, sh = a.strides[2].intValue, sw = a.strides[3].intValue
        let tx = bilinearTaps(outW, w), ty = bilinearTaps(outH, h)
        // the padding mask (maskPadding at the canvas size) and the crop + nearest offsets (grid)
        let c0 = Int(meta.padX.rounded(.down)), c1 = Int((meta.dstW - meta.padX).rounded(.up)) - 1
        let r0 = Int(meta.padY.rounded(.down)), r1 = Int((meta.dstH - meta.padY).rounded(.up)) - 1
        let y0 = pyRound(meta.padY), y1 = pyRound(meta.padY + meta.srcH * meta.scale)
        let x0 = pyRound(meta.padX), x1 = pyRound(meta.padX + meta.srcW * meta.scale)
        let ifx = Double(x1 - x0) / Double(gridW), ify = Double(y1 - y0) / Double(gridH)
        let xs = (0..<gridW).map { x0 + min(Int((Double($0) * ifx).rounded(.down)), x1 - x0 - 1) }
        let ys = (0..<gridH).map { y0 + min(Int((Double($0) * ify).rounded(.down)), y1 - y0 - 1) }
        var labels = [UInt8](repeating: skyClass, count: gridW * gridH)
        func run<T: BinaryFloatingPoint>(_ p: UnsafePointer<T>) {
            for (gy, oy) in ys.enumerated() where oy >= r0 && oy <= r1 {
                let (yA, yB, fy) = ty[oy]
                for (gx, ox) in xs.enumerated() where ox >= c0 && ox <= c1 {
                    let (xA, xB, fx) = tx[ox]
                    let w00 = (1 - fy) * (1 - fx), w01 = (1 - fy) * fx, w10 = fy * (1 - fx), w11 = fy * fx
                    let i00 = yA * sh + xA * sw, i01 = yA * sh + xB * sw, i10 = yB * sh + xA * sw, i11 = yB * sh + xB * sw
                    var best = 0
                    var bestV = -Float.infinity
                    var base = 0
                    for k in 0..<c {
                        let v = w00 * Float(p[base + i00]) + w01 * Float(p[base + i01]) + w10 * Float(p[base + i10])
                            + w11 * Float(p[base + i11])
                        if v > bestV { bestV = v; best = k }
                        base += sc
                    }
                    labels[gy * gridW + gx] = UInt8(best)
                }
            }
        }
        if a.dataType == .float16 {
            run(a.dataPointer.assumingMemoryBound(to: Float16.self))
        } else {
            run(a.dataPointer.assumingMemoryBound(to: Float.self))
        }
        return ImageU8(width: gridW, height: gridH, channels: 1, data: labels)
    }

    /// The same on a plain (C, h, w) float array.
    public static func upsampledArgmax(logits src: [Float], classes c: Int, width w: Int, height h: Int,
                                       outW: Int, outH: Int) -> ImageU8 {
        let tx = bilinearTaps(outW, w), ty = bilinearTaps(outH, h)
        var labels = [UInt8](repeating: 0, count: outW * outH)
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
                    labels[oy * outW + ox] = UInt8(best)
                }
            }
        }
        return ImageU8(width: outW, height: outH, channels: 1, data: labels)
    }
}

/// The bundled seg model (landscape and portrait packages) and the full seg front end of one source frame.
public nonisolated final class SegModel: @unchecked Sendable {
    public let config: DeviceConfig.Seg
    private let landscape: MLModel
    private let portrait: MLModel
    private let skyClass: UInt8
    private var backings: [ObjectIdentifier: OutputBackingPool] = [:]

    /// Whether both packages predict into pooled IOSurface backings (26.4.8).
    public var usesBackings: Bool { backings.count == 2 }

    /// Bundle resource names of the two packages (`Seg-<model>-<W>x<H>-int8`).
    public static func resourceName(_ c: DeviceConfig.Seg, _ size: (w: Int, h: Int)) -> String {
        "Seg-" + c.model.replacingOccurrences(of: "-1280", with: "") + "-\(size.w)x\(size.h)-int8"
    }

    public init(config: DeviceConfig.Seg, bundle: Bundle = .main, computeUnits: MLComputeUnits = .cpuAndNeuralEngine,
                tuning: CoreMLTuning = .shipped) throws {
        self.config = config
        let cfg = tuning.configuration(computeUnits: computeUnits)
        func load(_ size: (w: Int, h: Int)) throws -> MLModel {
            let name = Self.resourceName(config, size)
            guard let url = bundle.url(forResource: name, withExtension: "mlmodelc") else {
                throw CocoaError(.fileNoSuchFile, userInfo: [NSFilePathErrorKey: name])
            }
            return try MLModel(contentsOf: url, configuration: cfg)
        }
        landscape = try load(config.inputLandscape)
        portrait = try load(config.inputPortrait)
        if tuning.backings {
            for m in [landscape, portrait] {
                backings[ObjectIdentifier(m)] = OutputBackingPool(name: "seg", description: m.modelDescription.outputDescriptionsByName["seg"])
            }
        }
        guard let sky = config.classID("nature sky") else { throw DeviceConfig.ConfigError.missingKey("nature sky") }
        skyClass = UInt8(sky)
    }

    /// Class ids at the model input size of a letterboxed RGB canvas.
    public func classIDs(letterboxed: ImageU8) throws -> ImageU8 {
        let model = letterboxed.width >= letterboxed.height ? landscape : portrait
        let pb = try PixelBuffers.bgra(from: letterboxed)
        let out = try model.prediction(from: MLDictionaryFeatureProvider(dictionary: ["image": MLFeatureValue(pixelBuffer: pb)]))
        guard let logits = out.featureValue(for: "seg")?.multiArrayValue else {
            throw CocoaError(.coderValueNotFound)
        }
        return SegGrid.upsampledArgmax(logits, outW: letterboxed.width, outH: letterboxed.height)
    }

    /// The stored grid (240 wide) of a letterboxed BGRA canvas made by the phone's front end (`LiveFrontEnd.segInput`).
    public func grid(canvas: CVPixelBuffer, meta: Letterbox.Meta) throws -> ImageU8 {
        try gridAndLogits(canvas: canvas, meta: meta).grid
    }

    /// The same, with the model's raw output (the logits, by reference) for the stage record's digest.
    public func gridAndLogits(canvas: CVPixelBuffer, meta: Letterbox.Meta) throws -> (grid: ImageU8, logits: MLMultiArray) {
        let model = CVPixelBufferGetWidth(canvas) >= CVPixelBufferGetHeight(canvas) ? landscape : portrait
        let input = try MLDictionaryFeatureProvider(dictionary: ["image": MLFeatureValue(pixelBuffer: canvas)])
        let out = try backings[ObjectIdentifier(model)].map { try model.prediction(from: input, options: $0.options()) }
            ?? model.prediction(from: input)
        guard let logits = out.featureValue(for: "seg")?.multiArrayValue else { throw CocoaError(.coderValueNotFound) }
        let gh = SegGrid.gridHeight(gridW: config.grid.w, srcW: Int(meta.srcW), srcH: Int(meta.srcH))
        return (SegGrid.sampledGrid(logits, meta: meta, gridW: config.grid.w, gridH: gh, skyClass: skyClass), logits)
    }

    /// The stored grid (240 wide) of an RGB source frame.
    // py: lab/stages/inference.py:_run_job (letterbox, predict_class_grid, grid)
    public func grid(rgb: ImageU8) throws -> ImageU8 {
        let size = rgb.width >= rgb.height ? config.inputLandscape : config.inputPortrait
        let (canvas, meta) = Letterbox.letterbox(rgb, dstW: size.w, dstH: size.h)
        let ids = try classIDs(letterboxed: canvas)
        let gh = SegGrid.gridHeight(gridW: config.grid.w, srcW: rgb.width, srcH: rgb.height)
        return SegGrid.grid(classIDs: ids, meta: meta, gridW: config.grid.w, gridH: gh, skyClass: skyClass)
    }
}

public nonisolated enum PixelBuffers {
    /// A 32BGRA pixel buffer with the RGB bytes copied as they are.
    public static func bgra(from rgb: ImageU8) throws -> CVPixelBuffer {
        precondition(rgb.channels >= 3)
        var pb: CVPixelBuffer?
        let attrs = [kCVPixelBufferIOSurfacePropertiesKey: [:]] as CFDictionary
        let status = CVPixelBufferCreate(kCFAllocatorDefault, rgb.width, rgb.height, kCVPixelFormatType_32BGRA, attrs, &pb)
        guard status == kCVReturnSuccess, let pb else { throw CocoaError(.featureUnsupported) }
        CVPixelBufferLockBaseAddress(pb, [])
        defer { CVPixelBufferUnlockBaseAddress(pb, []) }
        guard let base = CVPixelBufferGetBaseAddress(pb)?.assumingMemoryBound(to: UInt8.self) else {
            throw CocoaError(.featureUnsupported)
        }
        let rowBytes = CVPixelBufferGetBytesPerRow(pb), cn = rgb.channels
        rgb.data.withUnsafeBufferPointer { s in
            for y in 0..<rgb.height {
                for x in 0..<rgb.width {
                    let si = (y * rgb.width + x) * cn, d = y * rowBytes + x * 4
                    base[d] = s[si + 2]; base[d + 1] = s[si + 1]; base[d + 2] = s[si]; base[d + 3] = 255
                }
            }
        }
        return pb
    }
}
