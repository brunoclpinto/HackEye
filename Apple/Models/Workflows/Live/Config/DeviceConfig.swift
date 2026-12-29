//
//  DeviceConfig.swift
//  HackEye
//
//  The device config (common/docs/device-parity.md section 1): `hkm-v26.6.11.json` (frozen at v26.5.22 in HKA26.2), bundled from
//  Models/Workflows/Live/Resources. The app reads every constant of the Lab default from here and never hardcodes
//  one that is in it. `collision`, `worldmap` and `sounds` are kept as JSON trees (the Python reads them as dicts);
//  `inference` is typed.
//

import Foundation

public nonisolated struct DeviceConfig: Sendable {
    /// The bundled device config (HKA26.3 A1.1: Lab v26.6.11, provisional until the Lab re-export L1.1 reproduces its sha).
    public static let bundledName = "hkm-v26.6.11"

    public let spec: String
    public let labVersion: String
    public let depthProfile: String
    /// `collision.load_config()` merged with the `hkm` depth profile.
    public let collision: JSONValue
    public let worldmap: JSONValue
    public let sounds: JSONValue
    public let inference: Inference
    /// The `sha256` written in the file.
    public let sha256: String
    /// sha256 of the canonical JSON of every key but `sha256`, computed here (must equal `sha256`).
    public let computedSHA256: String
    public let raw: JSONValue

    public enum ConfigError: Error, Equatable {
        case missingResource
        case missingKey(String)
        case shaMismatch(file: String, computed: String)
    }

    /// The bundled config. Throws when it is missing, malformed or its hash does not match.
    public static func bundled(_ bundle: Bundle = .main) throws -> DeviceConfig {
        guard let url = bundle.url(forResource: bundledName, withExtension: "json") else {
            throw ConfigError.missingResource
        }
        return try DeviceConfig(data: Data(contentsOf: url))
    }

    public init(data: Data, verify: Bool = true) throws {
        let root = try JSONValue.parse(data)
        guard case .object(var top) = root else { throw ConfigError.missingKey("<root>") }
        raw = root
        sha256 = root["sha256"].string ?? ""
        top.removeValue(forKey: "sha256")
        computedSHA256 = JSONValue.object(top).canonicalSHA256
        if verify, sha256 != computedSHA256 {
            throw ConfigError.shaMismatch(file: sha256, computed: computedSHA256)
        }
        func str(_ k: String) throws -> String {
            guard let s = root[k].string else { throw ConfigError.missingKey(k) }
            return s
        }
        spec = try str("spec")
        labVersion = try str("labVersion")
        depthProfile = try str("depthProfile")
        collision = root["collision"]
        worldmap = root["worldmap"]
        sounds = root["sounds"]
        inference = try Inference(root["inference"])
    }

    // MARK: inference

    public struct Inference: Sendable {
        public let seg: Seg
        public let depth: Depth
        public let motion: Motion

        init(_ j: JSONValue) throws {
            seg = try Seg(j["seg"])
            depth = try Depth(j["depth"])
            motion = try Motion(j["motion"])
        }
    }

    public struct Seg: Sendable {
        public let model: String
        public let inputLandscape: (w: Int, h: Int)
        public let inputPortrait: (w: Int, h: Int)
        /// Grid of a landscape 16:9 frame (240 x 135); the height rule is `round(gridW * srcH / srcW)`.
        public let grid: (w: Int, h: Int)
        public let classes: [String]
        public let noData: UInt8
        public let resample: String

        init(_ j: JSONValue) throws {
            model = try need(j["model"].string, "inference.seg.model")
            inputLandscape = try pair(j["inputLandscape"], "inference.seg.inputLandscape")
            inputPortrait = try pair(j["inputPortrait"], "inference.seg.inputPortrait")
            grid = try pair(j["grid"], "inference.seg.grid")
            classes = try need(j["classes"].strings, "inference.seg.classes")
            noData = UInt8(try need(j["noData"].int, "inference.seg.noData"))
            resample = try need(j["resample"].string, "inference.seg.resample")
        }

        /// Index of a class name (e.g. `nature sky`, `mapping.SKY_CLASS_ID`).
        public func classID(_ name: String) -> Int? { classes.firstIndex(of: name) }
    }

    public struct Depth: Sendable {
        public let model: String
        public let inputLandscape: (w: Int, h: Int)
        public let inputPortrait: (w: Int, h: Int)
        public let outputStride: Int
        public let grid: (w: Int, h: Int)
        public let canonicalFocal: Double
        public let clipM: (min: Double, max: Double)
        public let cond: Cond

        init(_ j: JSONValue) throws {
            model = try need(j["model"].string, "inference.depth.model")
            inputLandscape = try pair(j["inputLandscape"], "inference.depth.inputLandscape")
            inputPortrait = try pair(j["inputPortrait"], "inference.depth.inputPortrait")
            outputStride = try need(j["outputStride"].int, "inference.depth.outputStride")
            grid = try pair(j["grid"], "inference.depth.grid")
            canonicalFocal = try need(j["canonicalFocal"].double, "inference.depth.canonicalFocal")
            let clip = try need(j["storage"]["clipM"].doubles, "inference.depth.storage.clipM")
            guard clip.count == 2 else { throw ConfigError.missingKey("inference.depth.storage.clipM") }
            clipM = (clip[0], clip[1])
            cond = try Cond(j["cond"])
        }
    }

    public struct Cond: Sendable {
        public let dim: Int
        public let heightRefM: Double
        public let heightScaleM: Double
        /// `radians(30)`: the pitch scale of the second cond feature.
        public let pitchScaleRad: Double
        public let heightRatioMobile: [String: Double]
        public let heightOffsetM: [String: Double]
        public let defaultUserHeightM: Double
        public let defaultCameraLocation: String
        public let pitchSource: String
        public let mobileTimeOffsetS: Double
        public let gravityTauS: Double

        init(_ j: JSONValue) throws {
            dim = try need(j["dim"].int, "inference.depth.cond.dim")
            heightRefM = try need(j["heightRefM"].double, "inference.depth.cond.heightRefM")
            heightScaleM = try need(j["heightScaleM"].double, "inference.depth.cond.heightScaleM")
            // Written as the text "radians(30)" in the file.
            let scale = try need(j["pitchScaleRad"].string ?? j["pitchScaleRad"].double.map { "\($0)" },
                                 "inference.depth.cond.pitchScaleRad")
            if let d = Double(scale) {
                pitchScaleRad = d
            } else if scale.hasPrefix("radians("), let deg = Double(scale.dropFirst(8).dropLast()) {
                pitchScaleRad = deg * .pi / 180
            } else {
                throw ConfigError.missingKey("inference.depth.cond.pitchScaleRad")
            }
            heightRatioMobile = (j["heightRatioMobile"].object ?? [:]).compactMapValues(\.double)
            heightOffsetM = (j["heightOffsetM"].object ?? [:]).compactMapValues(\.double)
            defaultUserHeightM = try need(j["defaultUserHeightM"].double, "inference.depth.cond.defaultUserHeightM")
            defaultCameraLocation = try need(j["defaultCameraLocation"].string, "inference.depth.cond.defaultCameraLocation")
            pitchSource = try need(j["pitchSource"].string, "inference.depth.cond.pitchSource")
            mobileTimeOffsetS = try need(j["mobileTimeOffsetS"].double, "inference.depth.cond.mobileTimeOffsetS")
            gravityTauS = try need(j["gravityTauS"].double, "inference.depth.cond.gravityTauS")
        }
    }

    public struct Motion: Sendable {
        public let size: (w: Int, h: Int)
        public let lagFrames: Int
        public let gradMin: Double
        public let minTextured: Int
        public let farneback: Farneback

        init(_ j: JSONValue) throws {
            size = try pair(j["size"], "inference.motion.size")
            let r = j["residualFlow"]
            lagFrames = try need(r["lagFrames"].int, "inference.motion.residualFlow.lagFrames")
            gradMin = try need(r["gradMin"].double, "inference.motion.residualFlow.gradMin")
            minTextured = try need(r["minTextured"].int, "inference.motion.residualFlow.minTextured")
            farneback = try Farneback(r["farneback"])
        }
    }

    /// `cv2.calcOpticalFlowFarneback` parameters.
    public struct Farneback: Sendable {
        public let pyrScale: Double
        public let levels: Int
        public let winsize: Int
        public let iterations: Int
        public let polyN: Int
        public let polySigma: Double
        public let flags: Int

        init(_ j: JSONValue) throws {
            pyrScale = try need(j["pyrScale"].double, "farneback.pyrScale")
            levels = try need(j["levels"].int, "farneback.levels")
            winsize = try need(j["winsize"].int, "farneback.winsize")
            iterations = try need(j["iterations"].int, "farneback.iterations")
            polyN = try need(j["polyN"].int, "farneback.polyN")
            polySigma = try need(j["polySigma"].double, "farneback.polySigma")
            flags = try need(j["flags"].int, "farneback.flags")
        }
    }
}

private nonisolated func need<T>(_ v: T?, _ key: String) throws -> T {
    guard let v else { throw DeviceConfig.ConfigError.missingKey(key) }
    return v
}

private nonisolated func pair(_ j: JSONValue, _ key: String) throws -> (w: Int, h: Int) {
    guard let a = j.ints, a.count == 2 else { throw DeviceConfig.ConfigError.missingKey(key) }
    return (a[0], a[1])
}
