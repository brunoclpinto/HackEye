//
//  LegacyDepthPost.swift
//  HackEyeTests
//
//  The depth post-processing as it was before 26.4.8 (verbatim, `HkmDepthModel.expNet` + `HkmDepth.metres` + `stored`
//  + `.map(Float.init)`), kept as the reference of `CoreMLTuningTests`.
//

import CoreML
import Foundation
@testable import HackEye

enum LegacyDepthPost {
    /// `HkmDepthModel.expNet`'s read of the output array.
    static func expNet(_ a: MLMultiArray) -> ImageF32 {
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

    /// The workflow's old `depth(input:...)?.stored.map(Float.init)` from the output array.
    static func storedFloat(_ c: DeviceConfig.Depth, output a: MLMultiArray, scale: Double) -> [Float] {
        let e = expNet(a)
        let m = ImageF32(width: e.width, height: e.height, data: HkmDepth.metres(expNet: e.data, scale: scale))
        return HkmDepth.stored(c, metres: m).map(Float.init)
    }
}
