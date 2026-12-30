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
    /// The LiDAR provider is on.
    public var lidarProvided: Bool
    /// The LiDAR provider: video time -> the LiDAR depth (m, float32, NaN = none) on the depth grid, or nil.
    public var lidar: (@Sendable (Double) -> [Float]?)?

    public init(grids: [ClassGrid], times: [Double], classNames: [String], config: JSONValue,
                settings: CollisionSettings, motion: MotionInput?, depth: DepthInput?, window: (c0: Int, cols: Int)? = nil,
                sounds: JSONValue = .null, worldmapConfig: JSONValue = .null, sensors: Sensors?, lidarProvided: Bool,
                lidar: (@Sendable (Double) -> [Float]?)? = nil) {
        self.grids = grids; self.times = times; self.classNames = classNames; self.config = config
        self.settings = settings; self.motion = motion; self.depth = depth; self.window = window
        self.sounds = sounds; self.worldmapConfig = worldmapConfig; self.sensors = sensors
        self.lidarProvided = lidarProvided
        self.lidar = lidar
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
    public var lidarIn: (@Sendable (Double) -> [Float]?)?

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
    public var objMode = "depth"
    public var gdOn = false
    public var gdGeo: Geometry?
    public var winBounds = (0.0, 1.0)
    public var flowLens: Lens?
    public var mser: MotionSeries?
    public var panDegPerFrac = 0.0
    public var flowHcum: [Double]?
    public var sser: SensorSeries?
    public var headingSource = "flow"
    public var cadenceSource = "image"
    public var stationarySource = "image"
    public var mtS: [Double]?
    public var hSrc = "auto"
    public var cadS: [Double]?
    /// The live runner's memo of cadence windows (nil in the batch pipeline).
    public var cadenceCache: Cadence.WindowCache?
    /// v26.4.4: the incremental ego series (nil = the series are the arrays above, whole or windowed).
    public var incr: EgoIncremental?
    /// v26.4.4 (tests): the cadence grid step the batch uses instead of the median of the grid's diffs.
    public var cadenceDtOverride: Double?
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
    /// v26.4.10: the estimator behind the "arkit" walking frame (`ARTravelYaw`), nil without one; `walkBase` = the series
    /// estimator under it ("foe" | "gps"), nil for "arkit" alone (no fallback series).
    public var arWalk: ARTravelYaw?
    public var walkBase: String?
    /// `ego.poseSource` as configured ("legacy" | "arkit" | "auto") and what the run uses ("legacy" | "arkit"):
    /// "arkit" = the heading and speed come from `ARPoseTrack` (`PoseSourceRule`).
    public var poseSource = "legacy"
    public var poseEffective = "legacy"
    public var surface: SurfaceTracker!
    public var crosswalk: CrosswalkTracker!
    public var cwName = "crosswalk"
    public var cwClass: Int?
    public var cwMarks: [(Double, String)] = []
    public var policy = SpeechPolicy()
    /// The online world map the static rules read (`roles.staticSource` "map").
    public var smap: StaticMap?
    public var mapMs: [Double] = []
    /// `source`: where the items' positions come from; `map_mode` = mode "map" with a static map.
    public var srcCfg: JSONValue = .null
    public var mapMode = false
    public var srcCounts: [String: Int] = ["map": 0, "track": 0, "image": 0]
    /// The world tracks' `on` and trusted lookup for `map_source` (set by the world tracks, X6).
    public var wtOn = false
    public var wtTrusted: TrustedTrackLookup = { _, _ in nil }
    /// The world tracks' lookup the holds read (`WorldTracks.lookup`, X6; nil = world tracks off).
    public var wtLookup: ((Int, Double) -> WorldTrackLookup?)?
    // S3: the world memory, the holds, the coast (tracking_coast ... tracking_confirm)
    public var world: WorldMemory!
    public var hold: NearHold!
    public var thinPole = false
    public var sideOn = false
    public var coast: Coast!
    public var holdSurf: [Bool]?
    public var onePose = false
    public var wtracks: WorldTracks!
    // S3: motion_roles ... tracking_unseen
    public var pbOn = false
    public var pbCfg: JSONValue = .null
    public var pbCounts: [String: Int] = ["beside": 0, "catchUp": 0]
    public var pbLog: [JSONValue] = []
    public var stableS = 0.0
    public var passCfg: JSONValue = .null
    public var treeCfgRun: JSONValue = .null
    public var underRows = 6
    public var underGoneS = 1.5
    public var underMinW = 0.15
    /// `roles.courseSource` "world" / the decision's world index (not ported: always nil).
    public var wtCourse: JSONValue?
    public var wtRows: JSONValue?
    public var kfEvery = 1
    // S6: speech, beeps (X7)
    public var followCfg: JSONValue = .null
    public var follow: [String: FollowEpisode] = [:]
    public var wfollow: WallFollow!
    public var blkCfg: JSONValue = .null
    public var blkRun = 0
    public var blkLastT = -Double.infinity
    public var blkPos: (Double, Double)?
    public var blkKind: String?
    public var blkStartT = -Double.infinity
    public var blkSeenT = -Double.infinity
    public var blkOpen = false
    public var measHist: [(Double, Double)] = []
    public var measWin = 1.5
    /// The speech events, then (finish) the tone events and beep episodes.
    public var events: [SpeechEvent] = []
    /// Per frame: (the nearest beep driver, the track ids in view); the same for the soft sound.
    public var frameCollision: [(Item?, Set<Int>)] = []
    public var frameProximity: [(Item?, Set<Int>)] = []
    public var beepRun = 0
    /// v26.6.11: the first frame of the current beeping streak (nil = none); `tones.streakS`.
    public var beepT0: Double?
    /// v26.6.11: `perception.refFrameS`, the interval the per-frame EMAs were tuned for.
    public var refS = 0.33
    public var fullAll = false
    /// The hazards.json frames, then (finish) the documents.
    public var framesOut: [JSONValue] = []
    public var hazardsDoc: JSONValue = .null
    public var eventsDoc: JSONValue = .null
    // S3 / S4 setup
    public var dscale: DepthScale?
    public var gaitCheck: DepthScale?
    public var anchor: PlaneAnchor?
    public var lidar: LidarDepth?
    public var objFactor: Double?
    public var lidCfg: JSONValue = .null
    public var nlCurve: [(Double, Double)]?
    public var farCurve: [(Double, Double)]?
    public var farReach = 0.0
    public var gcheck: GroundCheck?
    public var ego = Ego()
    public var scale: GaitScale!
    public var mover: OwnMotion!
    public var jumpCfg: JSONValue = .null
    public var resetClasses: Set<String> = []
    public var peopleClasses: Set<String> = []
    public var fused: AnyObject?
    /// HKA26.2 live only (phone first, no Lab reference): the ARKit pose track. When set, a normal ARKit pose gives
    /// the heading (continuing the previous heading across tracking gaps, bridged by the gyro) and the speed.
    /// Nil in every replay, so the batch pipeline is unchanged.
    public var arPose: ARPoseTrack?
    /// The heading offset (pipeline heading - ARKit yaw) of the current ARKit segment.
    public var arOffset: Double?
    public var arSegment: Int?
    /// The last heading given and the legacy (gyro) heading of that frame: the bridge across a gap.
    public var arLastHeading: Double?
    public var arLastLegacy: Double?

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
    public var tracks = OrderedMap<Int, Track>()
    public var nextId = 1
    public var nextLanePartId = CoreTypes.lanePartIdBase
    public var lastHardPanT = -Double.infinity
    public var prevHeading: Double?
    /// v26.4.11: the tracking pan comes from the ARKit yaw (set at the first frame of an ARKit run, see `LiveRunner`).
    public var arkitPan = false
    /// v26.4.14: a run with LiDAR takes its metric scale from LiDAR, so the plane fit (the relative-depth anchor, ~26 ms
    /// per frame on the A14) is not run (set at the first frame, see `LiveRunner.planeFitWithLidar`).
    public var planeFitOff = false
    /// The cumulative pan heading (deg, + = right, as `flowHcum`) built from the ARKit yaw, the last ARKit sample used
    /// (yaw, segment) and the time of the last frame it was advanced at.
    public var arPanCum = 0.0
    public var arPanLast: (deg: Double, seg: Int)?
    public var arPanPrevT: Double?
    public var heldSpeed: Double?
    public var heldT = -Double.infinity
    public var egoHist: [(Double, Double)] = []
    public var egoHistT0: Double?
    public var cSource: String?
    public var depthScaleSource: String?

    init(settings: CollisionSettings) { self.settings = settings }
}

/// The part of the LiDAR depth (`engine.depthscale.lidar.LidarDepth`) the scene stages read: its ground-plane camera
/// height (median over 10 s), nil until measured.
public nonisolated protocol LidarHeight: AnyObject {
    func heightM() -> Double?
}

/// `lid_out`: the ego block's LiDAR fields of the frame.
public nonisolated struct LidarOut: Sendable {
    public var lidarPixels: Int
    public var lidarHeightM: Double?
    public var lidarPitchDeg: Double?
}

// py: engine/pipeline/state.py:FrameState
public nonisolated final class FrameState: @unchecked Sendable {
    public var i = 0
    public var t = 0.0
    public var dt = 0.0
    public var grid: ClassGrid!
    public var keyframe = true
    /// v26.4.8: the detection stage's sub-timings (name, wall ms, thread CPU ms) and whether the plane anchor was frozen
    /// after it; only read by the runner for the timings sidecar.
    public var sub: [(name: String, ms: Double, cpuMs: Double)] = []
    public var anchorFrozen: Bool?
    // S2: surface_region / surface_horizon
    public var region: Region?
    public var group: String?
    public var adopted: SurfaceAdoption?
    public var raw: Double?
    public var warm: Bool?
    public var target: Double?
    public var step: Double?
    /// v26.6.11: the weight of the region-bounds smoothing this frame (`emaWeight(0.5, dt, refS)`); the clamp of the horizon step.
    public var aB: Double?
    public var maxStep: Double?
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
    // S3: detection
    public var k: Double?
    public var geo: FrameGeo?
    public var dmap: DepthMap?
    public var lidScale: Double?
    public var lidOut: LidarOut?
    public var items: [Item]?
    public var aHz: Double?
    public var aRaw: Double?
    public var aCells: Int?
    // S3: tracking
    public var panShift: Double?
    public var matches: OrderedMap<Int, Int>?
    public var tid: Int?
    public var tr: Track?
    public var minSpan: Double?
    public var rawClosing: Double?
    public var aC: Double?
    public var dS: Double?
    public var aT: Double?
    // S4: depthscale
    /// (a fresh empty list by default, like the Python field)
    public var wit: [(Double, Double)]? = []
    public var r: Double?
    public var priorC: Double?
    public var level: Double?
    public var aNow: Double?
    public var ds: Double?
    public var dcRep: JSONValue?
    public var sigRows: Double?
    public var scTotal: Double?
    public var walls: JSONValue?
    public var dUse: Double?
    public var yL: Double?
    public var rawC: Double?
    // S3: tracking_jump
    public var dBefore: Double?
    public var dBeforeT: Double?
    // S4: egostate
    public var depthDistances: Bool?
    public var egoSpeed: Double?
    public var egoWin: Double?
    public var egoMotion: Double?
    public var egoSettled: Bool?
    public var turned: Bool?
    // S4: depthscale_report
    public var depthScaleOut: Double?
    // S5: worldmap_step
    public var corridorOut: JSONValue?
    public var frameIn: JSONValue?
    public var seenNow: Set<Int>?
    public var g: Item?
    // S3: tracking_coast
    public var holdPose: (Double, Double, Double)?
    public var real: OrderedMap<Int, Item>?
    // S5: worldtracks
    public var wtOut: [JSONValue]?
    // S3: motion_roles, tracking_jump_final, tracking_confirm
    public var span: (Double, Double)?
    public var valid: [Int]?
    public var cRate: Double?
    public var along: Double?
    public var tau: Double?
    public var base: String?
    public var weakLost: Bool?
    public var df: Double?
    public var dfT: Double?
    public var seenTracks: Set<Int>?
    // S5 / S6
    public var pathChange: Bool?
    public var surfaceKnown: Bool?
    public var wNow: [Double]?
    public var blk: JSONValue?
    public var blkEarly: Bool?
    public var thArg: Double?
    public var bx: Double?
    public var by: Double?
    public var speech: SpeechEvent?
    public var txt: String?
    public var beeping: [Item]?
    public var nearSoft: [Item]?
    public var speedKnown: Bool?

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
