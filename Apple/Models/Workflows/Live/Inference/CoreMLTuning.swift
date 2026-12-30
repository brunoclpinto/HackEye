//
//  CoreMLTuning.swift
//  HackEye
//
//  HKA26.4 26.4.8: how the live models are loaded and called. Timing only: the outputs are bit for bit the same
//  (`CoreMLTuningTests`).
//  * `optimizationHints`: the shapes never change (one input size per package), so `reshapeFrequency = .infrequent`
//    and `specializationStrategy = .fastPrediction`.
//  * `outputBackings`: the model writes its float16 output straight into an IOSurface-backed pixel buffer
//    (`OneComponent16Half`) from a pool, instead of Core ML allocating and copying an array per prediction. A buffer
//    returns to the pool when the output array that owns it is released (the stage record may hold it past the frame).
//

import CoreML
import CoreVideo
import Foundation

public nonisolated struct CoreMLTuning: Sendable {
    public var hints = true
    public var backings = true

    /// What the app ships.
    public static let shipped = CoreMLTuning()
    /// As before 26.4.8 (the reference of the tests).
    public static let plain = CoreMLTuning(hints: false, backings: false)

    func configuration(computeUnits: MLComputeUnits) -> MLModelConfiguration {
        let cfg = MLModelConfiguration()
        cfg.computeUnits = computeUnits
        if hints {
            cfg.optimizationHints.reshapeFrequency = .infrequent
            cfg.optimizationHints.specializationStrategy = .fastPrediction
        }
        return cfg
    }
}

/// A pool of IOSurface-backed float16 pixel buffers shaped as one model output (`[.., h, w]` -> a `w` x `(.. * h)`
/// `OneComponent16Half` buffer, `MLMultiArray(pixelBuffer:shape:)`).
public nonisolated final class OutputBackingPool: @unchecked Sendable {
    public let name: String
    public let shape: [NSNumber]
    private let pool: CVPixelBufferPool

    /// Nil when the output is not a float16 multi-array of fixed shape (rank >= 2).
    public convenience init?(name: String, description: MLFeatureDescription?) {
        guard let c = description?.multiArrayConstraint, c.dataType == .float16 else { return nil }
        self.init(name: name, shape: c.shape.map(\.intValue))
    }

    /// A pool for outputs of this shape (`[.., h, w]`: a `w` x `(.. * h)` buffer).
    public init?(name: String, shape dims: [Int]) {
        guard dims.count >= 2, dims.allSatisfy({ $0 > 0 }) else { return nil }
        let w = dims[dims.count - 1], h = dims.dropLast().reduce(1, *)
        let attrs: [CFString: Any] = [kCVPixelBufferPixelFormatTypeKey: kCVPixelFormatType_OneComponent16Half,
                                      kCVPixelBufferWidthKey: w, kCVPixelBufferHeightKey: h,
                                      kCVPixelBufferIOSurfacePropertiesKey: [:] as CFDictionary]
        var p: CVPixelBufferPool?
        guard CVPixelBufferPoolCreate(kCFAllocatorDefault, nil, attrs as CFDictionary, &p) == kCVReturnSuccess, let p else { return nil }
        self.name = name
        shape = dims.map { NSNumber(value: $0) }
        pool = p
    }

    /// A free buffer as an output array, or nil.
    public func next() -> MLMultiArray? {
        var pb: CVPixelBuffer?
        guard CVPixelBufferPoolCreatePixelBuffer(kCFAllocatorDefault, pool, &pb) == kCVReturnSuccess, let pb else { return nil }
        return try? MLMultiArray(pixelBuffer: pb, shape: shape)
    }

    /// The prediction options that make the model write into a free buffer (default options without one).
    public func options() -> MLPredictionOptions {
        let o = MLPredictionOptions()
        if let a = next() { o.outputBackings = [name: a] }
        return o
    }
}
