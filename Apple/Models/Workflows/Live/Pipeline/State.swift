//
//  State.swift
//  HackEye
//
//  engine/pipeline/state.py: `RunState` (built once per run: the parameters, the setup values and everything carried
//  from frame to frame) and `FrameState` (rebuilt for every frame). Fields mirror the Python names (camelCase); each
//  step of HKA26.2 adds the fields of the stages it ports (S2 scene: X3).
//

import Foundation

/// The depth input of a pass (`depth` dict): the stored maps on the analysed frame times.
public nonisolated struct DepthInput: Sendable {
    public var t: [Double]
    /// One map per time, (h, w) row-major metres (float16 widened), NaN = none.
    public var maps: [[Float]]
    public var height: Int, width: Int
    /// "metric" | "relative".
    public var units: String
    /// The anchor mode asked for ("plane-lidar", "plane", "none", ...).
    public var anchor: String?

    public init(t: [Double], maps: [[Float]], height: Int, width: Int, units: String, anchor: String?) {
        self.t = t; self.maps = maps; self.height = height; self.width = width; self.units = units; self.anchor = anchor
    }
}

/// What `Pipeline.run` receives (the keywords of `run_collision`).
public nonisolated struct PipelineInputs: Sendable {
    public var grids: [ClassGrid]
    public var times: [Double]
    public var classNames: [String]
    public var config: JSONValue
    public var settings: CollisionSettings
    public var motion: MotionInput?
    public var depth: DepthInput?
    /// The analysed window of a portrait run ({c0, cols}); nil = the whole grid.
    public var window: (c0: Int, cols: Int)?
    public var sounds: JSONValue
    public var worldmapConfig: JSONValue
    public var sensors: Sensors?
    /// The LiDAR provider is on (S4 adds the provider itself).
    public var lidarProvided: Bool

    public init(grids: [ClassGrid], times: [Double], classNames: [String], config: JSONValue,
                settings: CollisionSettings, motion: MotionInput?, depth: DepthInput?, window: (c0: Int, cols: Int)? = nil,
                sounds: JSONValue = .null, worldmapConfig: JSONValue = .null, sensors: Sensors?, lidarProvided: Bool) {
        self.grids = grids; self.times = times; self.classNames = classNames; self.config = config
        self.settings = settings; self.motion = motion; self.depth = depth; self.window = window
        self.sounds = sounds; self.worldmapConfig = worldmapConfig; self.sensors = sensors
        self.lidarProvided = lidarProvided
    }
}

/// The adopted-surface call of `surface_region` (old, new, announce).
public typealias SurfaceAdoption = (old: String?, new: String, announce: Bool)

// py: engine/pipeline/state.py:RunState
public nonisolated final class RunState: @unchecked Sendable {
    // MARK: parameters
    public var grids: [ClassGrid] = []
    public var times: [Double] = []
    public var classNames: [String] = []
    public var config: JSONValue = .null
    public var settings: CollisionSettings
    public var motion: MotionInput?
    public var depth: DepthInput?
    public var window: (c0: Int, cols: Int)?
    public var sounds: JSONValue = .null
    public var worldmapConfig: JSONValue = .null
    public var sensors: Sensors?
    public var lidarProvided = false

    // MARK: setup
    public var n = 0, gh = 0, gw = 0
    public var ids: ClassIds!
    public var kLens: Lens?
    public var f = 0.0
    public var cellScale = Cells.CellScale()
    public var cellKeys: [(String, Double, Double)] = []
    public var geoCfg: JSONValue = .null
    public var roles: JSONValue = .null
    public var trk: JSONValue = .null
    public var laneHalf = 0.0
    public var labels: JSONValue = .null
    public var parkedLabels: JSONValue = .null
    public var defaultStep = 0.0
    public var latOff = 0.0
    public var egoCfg: JSONValue = .null
    public var stepLen = 0.0
    public var stepLen0 = 0.0
    public var slCfg: JSONValue = .null
    public var stepSource = "prior"
    public var stepWindowsS = 0.0
    public var stepInfo: Imu.GpsStep?
    public var gpsCfg: JSONValue = .null
    public var gpsScale: GpsSpeedScale?
    public var distCfg: JSONValue = .null
    public var anchorHorizon: Double?
    public var depthRowsFrac = 0.25
    public var source = "ground"
    public var projection = "rectilinear"
    public var depthRays = "rectilinear"
    public var lens: Lens!
    public var depthT: [Double]?
    public var depthMaps: [[Float]]?
    public var anchorMode: String?
    public var relative = false
    public var plane = false
    public var levelMode = "continuous"
    public var levelPrior: JSONValue = .string("ground")
    public var recalibrate = false
    public var anchorRows = 0.0
    public var gdCfg: JSONValue = .null
    public var itemLensMode = "depth"
    public var lensAll = false
    public var itemLens: Geometry?
    public var objMode = "depth"
    public var gdOn = false
    public var gdGeo: Geometry?
    public var winBounds = (0.0, 1.0)
    public var flowLens: Lens?
    public var noImu = false
    public var mser: MotionSeries?
    public var panDegPerFrac = 0.0
    public var flowHcum: [Double]?
    public var sser: SensorSeries?
    public var headingSource = "flow"
    public var cadenceSource = "image"
    public var stationarySource = "image"
    public var mtS: [Double]?
    public var cSrc = "auto", stSrc = "auto", hSrc = "auto"
    public var flowStat: [Bool]?
    public var cadS: [Double]?
    public var statS: [Bool]?
    public var useGps = false
    public var hcumS: [Double]?
    public var gst: Imu.GpsStep?
    public var walkOn = false
    public var mobile = false
    public var hzAbs = false
    public var tilt = false
    public var tiltFeatures = false
    public var rollOn = false
    public var walkPsi: [Double]?
    public var walkValid: [Bool]?
    public var walkInfo: (observations: Int, estimates: Int, medianDeg: Double, iqrDeg: Double)?
    public var walkLabel = "gps"
    public var poseSource = "legacy"
    public var surface: SurfaceTracker!
    public var crosswalk: CrosswalkTracker!
    public var cwName = "crosswalk"
    public var cwClass: Int?
    public var cwMarks: [(Double, String)] = []
    public var policy = SpeechPolicy()
    /// The online world map (S5); nil until X6 ports it.
    public var smap: AnyObject?
    /// The LiDAR depth (S4); nil until X5 ports it.
    public var lidar: LidarHeight?
    public var kfEvery = 1

    // MARK: carried from frame to frame
    public var prevGroup: String?
    public var prevLeft: [Double]?
    public var prevRight: [Double]?
    public var horizon = 0.45
    public var hState = 0.45
    public var hzCfg: JSONValue = .null
    public var hzSource = "image"
    public var hzOff: HorizonSource?
    public var raws: [Double] = []
    public var lastEstimateT = -Double.infinity
    public var firstT: Double?
    public var prevT = 0.0

    init(settings: CollisionSettings) { self.settings = settings }
}

/// The part of the LiDAR depth (`engine.depthscale.lidar.LidarDepth`) the scene stages read: its ground-plane camera
/// height (median over 10 s), nil until measured.
public nonisolated protocol LidarHeight: AnyObject {
    func heightM() -> Double?
}

// py: engine/pipeline/state.py:FrameState
public nonisolated final class FrameState: @unchecked Sendable {
    public var i = 0
    public var t = 0.0
    public var dt = 0.0
    public var grid: ClassGrid!
    public var keyframe = true
    // S2: surface_region / surface_horizon
    public var region: Region?
    public var group: String?
    public var adopted: SurfaceAdoption?
    public var raw: Double?
    public var warm: Bool?
    public var target: Double?
    public var step: Double?
    // S2: egosignals_lookup
    public var cadence: Double?
    public var heading: Double?
    public var flowHeading: Double?
    public var stationary = false
    public var egoSens = EgoSens()
    /// `ego_pose`: empty unless the fused pose runs (`ego.poseSource` "fused", not ported).
    public var egoPose: [String: Double] = [:]
    public var mt: [Double]?
    public var cad: [Double]?
    public var hcum: [Double]?
    public var stat: [Bool]?
    public var j: Int?
    public var pitchNow: Double?
    public var rollNow: Double?
    public var walkYaw = 0.0
    public var walkSrc: String?
    public var groundVisible: Double?
    public var walkCadence: Double?
    public var roll: Double?
    /// `g_now` = `ego_sens["gps"]` when the GPS speed scale runs.
    public var gNow: GpsState?
    // S2: surface_crosswalk
    public var cwChange: String?

    public init() {}
}

/// `ego_sens` (the ego block's sensor fields), keys in the Python insertion order.
public nonisolated struct EgoSens: Sendable {
    /// False = `{}` (no sensor series).
    public var present = false
    public var pitchDeg: Double?
    public var rollDeg: Double?
    public var gps: GpsState?
    public var rollCorrectDeg: Double?
    public var horizonImageY: Double?
    public var pitchRateDegS: Double?
}
