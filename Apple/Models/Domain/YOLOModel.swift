import Foundation
import CoreML

// MARK: - YOLOModel

public final class YOLOModel: @unchecked Sendable {

    public enum Source {
        case bundle(name: String, bundle: Bundle = .main)
        case mlModel(MLModel)
        case compiledURL(URL)
    }

    public let model: MLModel
    public let inputName: String
    public let outputName: String

    public init(_ source: Source, computeUnits: MLComputeUnits = .all) throws {
        let cfg = MLModelConfiguration()
        cfg.computeUnits = computeUnits

        switch source {
        case .bundle(let name, let bundle):
            guard let url = bundle.url(forResource: name, withExtension: "mlmodelc") else {
                throw NSError(domain: "YOLOModel", code: 1, userInfo: [NSLocalizedDescriptionKey: "Missing \(name).mlmodelc in bundle"])
            }
            self.model = try MLModel(contentsOf: url, configuration: cfg)

        case .mlModel(let m):
            self.model = m

        case .compiledURL(let url):
            self.model = try MLModel(contentsOf: url, configuration: cfg)
        }

        let inputs = Array(model.modelDescription.inputDescriptionsByName.keys)
        guard !inputs.isEmpty else {
            throw NSError(domain: "YOLOModel", code: 2, userInfo: [NSLocalizedDescriptionKey: "Model has no inputs"])
        }
        self.inputName = inputs.contains("image") ? "image" : inputs[0]

        let outputs = Array(model.modelDescription.outputDescriptionsByName.keys)
        guard !outputs.isEmpty else {
            throw NSError(domain: "YOLOModel", code: 3, userInfo: [NSLocalizedDescriptionKey: "Model has no outputs"])
        }
        self.outputName = outputs[0]
    }

    public func predict(pixelBuffer: CVPixelBuffer) throws -> MLMultiArray {
        let provider = try MLDictionaryFeatureProvider(dictionary: [
            inputName: MLFeatureValue(pixelBuffer: pixelBuffer)
        ])
        let out = try model.prediction(from: provider)
        guard let fv = out.featureValue(for: outputName), let arr = fv.multiArrayValue else {
            throw NSError(domain: "YOLOModel", code: 4, userInfo: [NSLocalizedDescriptionKey: "Output \(outputName) is not MLMultiArray"])
        }
        return arr
    }
}
