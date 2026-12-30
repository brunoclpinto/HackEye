//
//  HkmDepth.swift
//  HackEye
//
//  The HKM26.1 depth half of the Lab's inference pass (HKA26.2 S1, engine/infer/depth/hkm.py and
//  lab/stages/inference.py `_depth_map`): INTER_AREA input preparation, the cond vector, metres =
//  exp(net) * f / 300 (the Core ML package already applies the exp), and the stored 120x68 float16 map.
//

import CoreML
import CoreVideo
import Foundation
import os

public nonisolated enum HkmDepth {

    /// Network input (w, h): landscape for a landscape (or square) frame, portrait otherwise.
    // py: engine/infer/depth/hkm.py:input_size
    public static func inputSize(_ c: DeviceConfig.Depth, width: Int, height: Int) -> (w: Int, h: Int) {
        width >= height ? c.inputLandscape : c.inputPortrait
    }

    /// INTER_AREA to the input width (height `round(h * ow / w)`), then INTER_AREA to the input height.
    // py: engine/infer/depth/hkm.py:prepare_input
    public static func prepareInput(_ c: DeviceConfig.Depth, rgb: ImageU8) -> ImageU8 {
        let (ow, oh) = inputSize(c, width: rgb.width, height: rgb.height)
        let midH = max(1, pyRound(Double(rgb.height) * Double(ow) / Double(rgb.width)))
        var img = Resize.area(rgb, width: ow, height: midH)
        if midH != oh { img = Resize.area(img, width: ow, height: oh) }
        return img
    }

    /// Metres per canonical unit: `0.5 * (fx * ow / w + fy * oh / h) / 300`.
    // py: engine/infer/depth/hkm.py:canonical_scale
    public static func canonicalScale(_ c: DeviceConfig.Depth, fx: Double, fy: Double, srcW: Int, srcH: Int) -> Double {
        let (ow, oh) = inputSize(c, width: srcW, height: srcH)
        return 0.5 * (fx * Double(ow) / Double(srcW) + fy * Double(oh) / Double(srcH)) / c.canonicalFocal
    }

    /// The cond vector: [(h - 1.4) / 0.5, pitch / 30 deg, sin(pitch), cos(pitch) - 1] (pitch in rad, + = down);
    /// zeros when both are missing; one missing = pitch 0 / height 1.4 m.
    // py: HackEye-Models learned/depth/student.py:cond_features (as called by engine/infer/depth/hkm.py:HkmDepth.predict)
    public static func cond(_ c: DeviceConfig.Cond, heightM: Double?, pitchDeg: Double?) -> [Float] {
        if heightM == nil, pitchDeg == nil { return [Float](repeating: 0, count: c.dim) }
        // float32 throughout, as the torch code (checked against the corpus cond vectors bit for bit).
        let h = Float(heightM ?? c.heightRefM)
        let p = Float(pitchDeg ?? 0) * Float(Double.pi / 180)
        return [(h - Float(c.heightRefM)) / Float(c.heightScaleM), p / Float(c.pitchScaleRad), sinf(p), cosf(p) - 1]
    }

    /// Metres (planar z) of the model's exp output: `exp(net) * scale`, in float32 as torch.
    public static func metres(expNet: [Float], scale: Double) -> [Float] {
        let s = Float(scale)
        return expNet.map { $0 * s }
    }

    /// v26.4.8: metres of the model's output array in one pass: `Float(half) * scale` per element (the widening to float32 and
    /// the multiplication of `expNet` + `metres`, without the intermediate array). Same operations, same order, same bits.
    public static func metres(output a: MLMultiArray, scale: Double) -> ImageF32 {
        let h = a.shape[a.shape.count - 2].intValue, w = a.shape[a.shape.count - 1].intValue
        let sh = a.strides[a.shape.count - 2].intValue, sw = a.strides[a.shape.count - 1].intValue
        let s = Float(scale)
        var v = [Float](repeating: 0, count: w * h)
        if a.dataType == .float16 {
            let p = a.dataPointer.assumingMemoryBound(to: Float16.self)
            for y in 0..<h { for x in 0..<w { v[y * w + x] = Float(p[y * sh + x * sw]) * s } }
        } else {
            let p = a.dataPointer.assumingMemoryBound(to: Float.self)
            for y in 0..<h { for x in 0..<w { v[y * w + x] = p[y * sh + x * sw] * s } }
        }
        return ImageF32(width: w, height: h, data: v)
    }

    /// v26.4.8: `stored(...)` widened back to float32 (what the stages read) in one pass: the clipped value rounded to
    /// float16 and widened, without the float16 array between.
    public static func storedFloat(_ c: DeviceConfig.Depth, metres: ImageF32) -> [Float] {
        let small = Resize.area(metres, width: c.grid.w, height: c.grid.h)
        let lo = Float(c.clipM.min), hi = Float(c.clipM.max)
        return small.data.map { v in
            guard v.isFinite, v > 0 else { return Float(Float16.nan) }
            return Float(Float16(min(max(v, lo), hi)))
        }
    }

    /// The stored depth map: INTER_AREA to the grid, non-finite or <= 0 -> NaN, clipped to `clipM`, float16.
    // py: lab/stages/inference.py:_run_job._depth_map (metric units, full frame)
    public static func stored(_ c: DeviceConfig.Depth, metres: ImageF32) -> [Float16] {
        let small = Resize.area(metres, width: c.grid.w, height: c.grid.h)
        let lo = Float(c.clipM.min), hi = Float(c.clipM.max)
        return small.data.map { v in
            guard v.isFinite, v > 0 else { return Float16.nan }
            return Float16(min(max(v, lo), hi))
        }
    }
}

/// The bundled HKM depth package.
public nonisolated final class HkmDepthModel: @unchecked Sendable {
    public let config: DeviceConfig.Depth
    private let model: MLModel
    private let condArray: MLMultiArray
    /// v26.4.8: the output shape is not in the package's description (it follows the input size), so a pool is made for
    /// an input size after its first prediction (which runs plain), from the shape that came back.
    private let backingOn: Bool
    private let pools = OSAllocatedUnfairLock(initialState: [[Int]: OutputBackingPool]())

    public static func resourceName(_ c: DeviceConfig.Depth) -> String { "\(c.model)-int8" }

    /// Whether the model predicts into pooled IOSurface backings (26.4.8).
    public var usesBackings: Bool { backingOn && !pools.withLock { $0.isEmpty } }

    public init(config: DeviceConfig.Depth, bundle: Bundle = .main, computeUnits: MLComputeUnits = .cpuAndNeuralEngine,
                tuning: CoreMLTuning = .shipped) throws {
        self.config = config
        let name = Self.resourceName(config)
        guard let url = bundle.url(forResource: name, withExtension: "mlmodelc") else {
            throw CocoaError(.fileNoSuchFile, userInfo: [NSFilePathErrorKey: name])
        }
        model = try MLModel(contentsOf: url, configuration: tuning.configuration(computeUnits: computeUnits))
        backingOn = tuning.backings
        let shape = model.modelDescription.inputDescriptionsByName["cond"]?.multiArrayConstraint?.shape
            ?? [1, NSNumber(value: config.cond.dim)]
        condArray = try MLMultiArray(shape: shape, dataType: .float32)
    }

    /// One prediction (with the pooled output backing when the model has one).
    private func predict(_ pb: CVPixelBuffer, cond: [Float]) throws -> MLFeatureProvider {
        for i in 0..<cond.count { condArray[i] = NSNumber(value: cond[i]) }
        let input = try MLDictionaryFeatureProvider(dictionary: [
            "image": MLFeatureValue(pixelBuffer: pb), "cond": MLFeatureValue(multiArray: condArray)])
        guard backingOn else { return try model.prediction(from: input) }
        let key = [CVPixelBufferGetWidth(pb), CVPixelBufferGetHeight(pb)]
        if let pool = pools.withLock({ $0[key] }) { return try model.prediction(from: input, options: pool.options()) }
        let out = try model.prediction(from: input)
        if let a = out.featureValue(for: "depth")?.multiArrayValue, a.dataType == .float16,
           let pool = OutputBackingPool(name: "depth", shape: a.shape.map(\.intValue)) {
            pools.withLock { $0[key] = pool }
        }
        return out
    }

    /// exp(net) at the model output (H/4 x W/4 of the input) for a prepared input and cond.
    public func expNet(input: ImageU8, cond: [Float]) throws -> ImageF32 {
        try expNet(pixelBuffer: PixelBuffers.bgra(from: input), cond: cond)
    }

    /// The same for a BGRA buffer at the input size.
    public func expNet(pixelBuffer pb: CVPixelBuffer, cond: [Float]) throws -> ImageF32 {
        let out = try predict(pb, cond: cond)
        guard let a = out.featureValue(for: "depth")?.multiArrayValue else { throw CocoaError(.coderValueNotFound) }
        let h = a.shape[a.shape.count - 2].intValue, w = a.shape[a.shape.count - 1].intValue
        let sh = a.strides[a.shape.count - 2].intValue, sw = a.strides[a.shape.count - 1].intValue
        var v = [Float](repeating: 0, count: w * h)
        if a.dataType == .float16 {
            let p = a.dataPointer.assumingMemoryBound(to: Float16.self)
            for y in 0..<h { for x in 0..<w { v[y * w + x] = Float(p[y * sh + x * sw]) } }
        } else {
            let p = a.dataPointer.assumingMemoryBound(to: Float.self)
            for y in 0..<h { for x in 0..<w { v[y * w + x] = p[y * sh + x * sw] } }
        }
        return ImageF32(width: w, height: h, data: v)
    }

    /// The model's raw output (exp(net), H/4 x W/4) of a BGRA input and cond.
    func output(pixelBuffer pb: CVPixelBuffer, cond: [Float]) throws -> MLMultiArray {
        let out = try predict(pb, cond: cond)
        guard let a = out.featureValue(for: "depth")?.multiArrayValue else { throw CocoaError(.coderValueNotFound) }
        return a
    }

    /// v26.4.8: the phone's depth map on the grid (float32 widened from the stored float16) of a BGRA network input made
    /// by the front end: the same values as `depth(input:...).stored.map(Float.init)`, without the intermediate arrays.
    public func storedFloat(input pb: CVPixelBuffer, srcW: Int, srcH: Int, camera: HkmCamera.Inputs) throws -> [Float] {
        let a = try output(pixelBuffer: pb, cond: HkmDepth.cond(config.cond, heightM: camera.heightM, pitchDeg: camera.pitchDeg))
        let scale = HkmDepth.canonicalScale(config, fx: camera.fx, fy: camera.fy, srcW: srcW, srcH: srcH)
        return HkmDepth.storedFloat(config, metres: HkmDepth.metres(output: a, scale: scale))
    }

    /// The stored depth map of a BGRA network input made by the phone's front end (`LiveFrontEnd.depthInput`) from a
    /// `srcW x srcH` upright frame, with its camera inputs (K on that frame).
    public func depth(input pb: CVPixelBuffer, srcW: Int, srcH: Int, camera: HkmCamera.Inputs) throws -> (metres: ImageF32, stored: [Float16]) {
        let e = try expNet(pixelBuffer: pb, cond: HkmDepth.cond(config.cond, heightM: camera.heightM, pitchDeg: camera.pitchDeg))
        let scale = HkmDepth.canonicalScale(config, fx: camera.fx, fy: camera.fy, srcW: srcW, srcH: srcH)
        let m = ImageF32(width: e.width, height: e.height, data: HkmDepth.metres(expNet: e.data, scale: scale))
        return (m, HkmDepth.stored(config, metres: m))
    }

    /// The stored depth map of an RGB source frame with its camera inputs.
    // py: engine/infer/depth/hkm.py:HkmDepth.predict + lab/stages/inference.py:_run_job._depth_map
    public func depth(rgb: ImageU8, camera: HkmCamera.Inputs) throws -> (metres: ImageF32, stored: [Float16]) {
        let input = HkmDepth.prepareInput(config, rgb: rgb)
        let e = try expNet(input: input, cond: HkmDepth.cond(config.cond, heightM: camera.heightM, pitchDeg: camera.pitchDeg))
        let scale = HkmDepth.canonicalScale(config, fx: camera.fx, fy: camera.fy, srcW: rgb.width, srcH: rgb.height)
        let m = ImageF32(width: e.width, height: e.height, data: HkmDepth.metres(expNet: e.data, scale: scale))
        return (m, HkmDepth.stored(config, metres: m))
    }
}
