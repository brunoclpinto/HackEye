//
//  Settings.swift
//  HackEye
//
//  engine/core/settings.py: the resolved camera / body / distance settings and the legacy timing constants.
//

import Foundation

public nonisolated enum EngineSettings {
    /// Keep the last good horizon this long when the estimate fails.
    public static let horizonHoldS = 3.0
    /// The horizon is the mean of the raw estimates until it had time to settle.
    public static let warmupS = 1.5
    /// A track must have lived this long before it may speak or beep.
    public static let minTrackAgeS = 0.5
    public static let autoFisheyeHfovDeg = 100.0
    public static let distanceSources = ["ground", "depth"]
    public static let objectDistances = ["depth", "ground-contact", "ground+depth"]
    public static let sideSign: [String: Double] = ["left": -1.0, "center": 0.0, "right": 1.0]

    // py: engine/core/settings.py:resolve_projection
    public static func resolveProjection(_ projection: String?, hfovDeg: Double) -> String {
        if let p = projection, p == "rectilinear" || p == "fisheye" { return p }
        return hfovDeg >= autoFisheyeHfovDeg ? "fisheye" : "rectilinear"
    }

    // py: engine/core/settings.py:step_ratio
    public static func stepRatio(_ config: JSONValue) -> Double { config["body"]["stepRatio"].double ?? 0 }
}

// py: engine/core/settings.py:CollisionSettings
public nonisolated struct CollisionSettings: Sendable {
    public var mount: String
    public var hfovDeg: Double
    public var cameraHeightM: Double
    public var stepLengthM: Double?
    public var horizonDefault: Double
    public var projection = "rectilinear"
    public var distanceSource = "ground"
    /// A number or "ground" (mount override of `distance.depthLevelPrior`).
    public var depthLevelPrior: JSONValue = .null
    public var userHeightM: Double?
    public var cameraLocation: String?
    public var cameraSide: String?
    public var lateralOffsetM = 0.0
    public var objectDistance = "depth"
    public var useHorizon = true
    public var stepLengthUser = false
    public var lens: Lens?
    public var cameraHeightMobileM: Double?
    public var stepRatio: Double?
}

/// Explicit values win over the mount preset / body geometry; nil falls back to the defaults.
// py: engine/core/settings.py:resolve_settings
public nonisolated func resolveSettings(
    _ config: JSONValue, mount mountIn: String? = nil, hfovDeg: Double? = nil, cameraHeightM: Double? = nil,
    stepLengthM: Double? = nil, projection: String? = nil, distanceSource dsIn: String = "ground",
    userHeightM: Double? = nil, cameraLocation: String? = nil, cameraSide: String? = nil,
    objectDistance odIn: String? = nil, useHorizon: Bool? = nil
) -> CollisionSettings {
    // v26.6.2: the one phone default (`defaultCamera`; `mount` is only its label and the argument is ignored: a phone
    // recording carries its mount in the header). v26.6.3: no default field of view (the Lab raises `NoLensError`;
    // every caller here passes the device's)
    _ = mountIn
    let preset = config["defaultCamera"]
    let mount = preset["mount"].string ?? ""
    let hfov = hfovDeg ?? 0
    let distanceSource = EngineSettings.distanceSources.contains(dsIn) ? dsIn : "ground"
    let body = config["body"]
    var bodyH: Double?, loc: String?, side: String?
    var latOff = 0.0
    var camH = preset["cameraHeightM"].double ?? 0
    var horizon = preset["horizon"].double ?? 0.5
    var step: Double?
    var mobileH: Double?
    var ratio: Double?
    if body.truthy, cameraLocation != nil || userHeightM != nil {
        let locs = body["cameraLocations"]
        let defLoc = body["defaultCameraLocation"].string ?? "chest"
        var l = cameraLocation ?? defLoc
        if locs[l].isNull { l = defLoc }
        loc = l
        let spec = locs[l]
        let bh = userHeightM ?? body["defaultUserHeightM"].double ?? 0
        bodyH = bh
        var sd = cameraSide ?? "center"
        if EngineSettings.sideSign[sd] == nil { sd = "center" }
        side = sd
        let offset = spec["heightOffsetM"].double ?? 0.0
        camH = (spec["heightRatio"].double ?? 0) * bh + offset
        let r = EngineSettings.stepRatio(config)
        ratio = r
        step = r * bh
        if let hm = spec["heightRatioMobile"].double { mobileH = hm * bh + offset }
        horizon = spec["horizon"].double ?? horizon
        latOff = (EngineSettings.sideSign[sd] ?? 0) * (spec["sideOffsetM"].double ?? 0.0)
    }
    let dcfg = config["distance"]
    var od = odIn ?? dcfg["objectDistance"].string ?? "depth"
    if !EngineSettings.objectDistances.contains(od) { od = "depth" }
    let useH = useHorizon ?? (dcfg["useHorizon"].bool ?? true)
    if let ch = cameraHeightM {
        camH = ch
        mobileH = nil
    }
    if let sl = stepLengthM { step = sl }
    var s = CollisionSettings(mount: mount, hfovDeg: hfov, cameraHeightM: camH, stepLengthM: step,
                              horizonDefault: horizon)
    s.projection = EngineSettings.resolveProjection(projection, hfovDeg: hfov)
    s.distanceSource = distanceSource
    s.depthLevelPrior = preset["depthLevelPrior"]
    s.userHeightM = bodyH
    s.cameraLocation = loc
    s.cameraSide = side
    s.lateralOffsetM = latOff
    s.objectDistance = od
    s.useHorizon = useH
    s.stepLengthUser = stepLengthM != nil
    s.cameraHeightMobileM = mobileH
    s.stepRatio = ratio
    return s
}

/// A mobile rig WITHOUT LiDAR takes its mobile camera height prior (x `scale` + `offsetM`); otherwise unchanged.
// py: engine/core/settings.py:mobile_height_prior
public nonisolated func mobileHeightPrior(_ settings: CollisionSettings, mobile: Bool, lidarActive: Bool,
                                          scale: Double = 1.0, offsetM: Double = 0.0) -> CollisionSettings {
    guard mobile, !lidarActive, let h = settings.cameraHeightMobileM else { return settings }
    var s = settings
    s.cameraHeightM = h * scale + offsetM
    return s
}
