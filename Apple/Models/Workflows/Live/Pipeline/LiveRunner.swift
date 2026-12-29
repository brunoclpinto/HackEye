//
//  LiveRunner.swift
//  HackEye
//
//  HKA26.2 X8: the pipeline run causally, one analysed frame at a time (the live workflow's engine).
//
//  The Lab runs `setup` once over a whole recording: the motion / sensor series, the GPS step length and the walking
//  frame see every sample of the run. Live, only the samples so far exist, so:
//  * `setup` runs on the first analysed frame, once the series can be built (`ready`: at least two motion samples and
//    the IMU samples `sensor_series` asks for);
//  * before every later frame the series are rebuilt from the samples of the last `seriesWindowS` (`Stages.egoSeries`
//    / `walkingFrame`, the `preprocess` cost of the timings sidecar), so a frame reads the values a causal run can know
//    at a cost that does not grow with the run. The cumulative headings are stitched: each new series is offset to
//    continue the previous one at the previous frame. The window covers the longest local filter of the frozen config
//    (the FOE walking yaw's 20 s). The GPS step length (a median over at least a minute of the whole run) is not
//    computed live: the step stays the prior, corrected online by the GPS speed scale (`ego.gps.speedScale`), which the
//    batch run only switches off when it has the whole-run step;
//  * the stages run on the frame (all of `STAGES` except `output_frame`, which only builds the Lab's hazards.json);
//  * the speech events the frame added and the tones the frames so far imply (`tone_events` over the run so far, the
//    newest frame lasting the median frame interval) come back to the caller. A tone is reported once: those at or
//    before the last one reported are dropped.
//  Fed the whole run's series (`refresh: false` with full inputs), the runner is the batch pipeline frame by frame:
//  the parity test checks it reproduces `events.json`.
//

import Foundation

public nonisolated final class LiveRunner: @unchecked Sendable {

    /// What stays fixed for a run.
    public struct Base: Sendable {
        public var config: JSONValue
        public var settings: CollisionSettings
        public var classNames: [String]
        public var sounds: JSONValue
        public var worldmapConfig: JSONValue
        /// The depth grid and its stored units / anchor (`DepthInput` without maps).
        public var depthHeight: Int
        public var depthWidth: Int
        public var depthUnits: String
        public var depthAnchor: String?
        public var lidarProvided: Bool
        public var window: (c0: Int, cols: Int)?

        public init(config: JSONValue, settings: CollisionSettings, classNames: [String], sounds: JSONValue,
                    worldmapConfig: JSONValue, depthHeight: Int, depthWidth: Int, depthUnits: String = "metric",
                    depthAnchor: String?, lidarProvided: Bool, window: (c0: Int, cols: Int)? = nil) {
            self.config = config; self.settings = settings; self.classNames = classNames; self.sounds = sounds
            self.worldmapConfig = worldmapConfig; self.depthHeight = depthHeight; self.depthWidth = depthWidth
            self.depthUnits = depthUnits; self.depthAnchor = depthAnchor; self.lidarProvided = lidarProvided
            self.window = window
        }
    }

    /// One analysed frame.
    public struct Frame: Sendable {
        public var t: Double
        public var grid: ClassGrid
        /// Metric depth on the depth grid (float16 widened, NaN = none), or nil.
        public var depth: [Float]?
        /// The LiDAR depth on the depth grid for this frame (the provider's answer), or nil.
        public var lidar: [Float]?

        public init(t: Double, grid: ClassGrid, depth: [Float]?, lidar: [Float]? = nil) {
            self.t = t; self.grid = grid; self.depth = depth; self.lidar = lidar
        }
    }

    /// What one frame produced.
    public struct Output {
        /// The speech events the frame added (in order).
        public var speech: [SpeechEvent] = []
        /// Tones not reported before (the events list's `tone` items).
        public var tones: [SpeechEvent] = []
        /// Milliseconds per stage, `preprocess` = the series refresh.
        public var stageMs: [(String, Double)] = []
        /// HKA26.3 A0.7: the CPU ms of the same steps, same names, on the calling thread.
        public var stageCpuMs: [(String, Double)] = []
    }

    public let base: Base
    public let stages: [Stage]
    /// Rebuild the series before every frame (live). Off: the series of the first `step`'s inputs stand (the batch
    /// equivalence check feeds the whole run's).
    public let refresh: Bool
    /// The run state once the first frame ran.
    public private(set) var state: RunState?
    public private(set) var frames = 0
    private var spoken = 0
    /// The last tone time reported, per stream (collision, proximity, crosswalk: each stream's tones are in order).
    private var toneMark: [String: Double] = [:]
    /// The LiDAR answer of the frame being run (the provider of `RunState.lidarIn`).
    private let lidarBox = LidarBox()
    /// The batch provider, when given (the equivalence check); else the frame's `lidar`.
    private let lidarProvider: (@Sendable (Double) -> [Float]?)?

    /// The ARKit pose track of the run (frames from an ARKit session), handed to the stages; nil = the gyro heading
    /// and cadence speed, as the Lab.
    public var arPose: ARPoseTrack?

    /// What the run uses ("arkit" | "legacy"), decided at setup from `ego.poseSource` and the poses so far; "legacy"
    /// before the first frame.
    public var poseEffective: String { state?.poseEffective ?? "legacy" }

    /// Seconds of motion / sensor samples each live refresh reads.
    public static let seriesWindowS = 30.0

    /// The live stage list: `STAGES` without `output_frame`.
    public static let liveStages = Stages.all.filter { $0.name != "output_frame" }

    public init(base: Base, stages: [Stage] = LiveRunner.liveStages, refresh: Bool = true,
                lidarProvider: (@Sendable (Double) -> [Float]?)? = nil) {
        self.base = base
        self.stages = stages
        self.refresh = refresh
        self.lidarProvider = lidarProvider
    }

    /// Whether `setup` can build the series from these samples (`sensor_series`: two motion samples, 200 gyro and 100
    /// accelerometer samples within 6 s of them). Frames before are skipped.
    public static func ready(motion: MotionInput?, sensors: Sensors?) -> Bool {
        guard let m = motion, m.t.count >= 2 else { return false }
        guard let sens = sensors else { return true }
        let lo = m.t[0] - 6.0, hi = m.t[m.t.count - 1] + 6.0
        func n(_ k: String) -> Int { sens.vector(k).filter { $0 >= lo && $0 <= hi }.count }
        return n("gyro_t") >= 200 && n("accl_t") >= 100
    }

    /// Runs one analysed frame with the motion track and the sensors received so far.
    @discardableResult
    public func step(_ fr: Frame, motion: MotionInput?, sensors: Sensors?,
                     afterStage: ((Stage, RunState, FrameState) -> Void)? = nil) -> Output {
        var out = Output()
        var recordMs = 0.0, recordCpuMs = 0.0
        let clock = ContinuousClock()
        lidarBox.value = fr.lidar
        let depthMaps: [[Float]] = fr.depth.map { [$0] } ?? []
        let s: RunState
        if let st = state {
            s = st
            s.times.append(fr.t)
            s.n += 1
            s.grids = [fr.grid]
            if let d = fr.depth { s.depthT = [fr.t]; s.depthMaps = [d] }
            if refresh {
                let t0 = clock.now, c0 = ProcessResources.threadCPUMs()
                let lo = fr.t - Self.seriesWindowS
                let tPrev = s.prevT
                let (oldM, oldFlow) = (s.mser, s.flowHcum)
                s.motion = motion.map { Self.crop($0, from: lo) }
                s.sensors = sensors.map { Self.crop($0, from: lo - 6.0) }
                Stages.egoSeries(s, gpsStep: false)
                Stages.walkingFrame(s)
                // the cumulative headings continue the previous series
                if let o = oldM, var m = s.mser, !m.mt.isEmpty, !o.mt.isEmpty {
                    let off = npInterp(tPrev, o.mt, o.hcum) - npInterp(tPrev, m.mt, m.hcum)
                    m.hcum = m.hcum.map { $0 + off }
                    s.mser = m
                    if let of = oldFlow, let nf = s.flowHcum {
                        let fo = npInterp(tPrev, o.mt, of) - npInterp(tPrev, m.mt, nf)
                        s.flowHcum = nf.map { $0 + fo }
                    }
                }
                out.stageMs.append(("preprocess", ms(clock.now - t0)))
                out.stageCpuMs.append(("preprocess", ProcessResources.threadCPUMs() - c0))
            }
        } else {
            let t0 = clock.now, c0 = ProcessResources.threadCPUMs()
            let depth = fr.depth.map { _ in
                DepthInput(t: [fr.t], maps: depthMaps, height: base.depthHeight, width: base.depthWidth,
                           units: base.depthUnits, anchor: base.depthAnchor)
            }
            let box = lidarBox
            let provider: (@Sendable (Double) -> [Float]?)? = lidarProvider ?? { _ in box.value }
            let inp = PipelineInputs(grids: [fr.grid], times: [fr.t], classNames: base.classNames, config: base.config,
                                     settings: base.settings, motion: motion, depth: depth, window: base.window,
                                     sounds: base.sounds, worldmapConfig: base.worldmapConfig, sensors: sensors,
                                     lidarProvided: base.lidarProvided, lidar: provider)
            s = Stages.setup(inp)
            precondition(s.kfEvery == 1, "perception.keyframeEvery > 1 is not ported")
            // the Lab's CausalRunner judges the poses it has at setup; so does the phone (the runner's own track)
            let c = arPose?.poseCounts ?? (poses: 0, normal: 0)
            s.poseEffective = PoseSourceRule.useARKit(poseSource: s.poseSource, ego: s.egoCfg, poses: c.poses, normal: c.normal)
                ? "arkit" : "legacy"
            if refresh { s.cadenceCache = Cadence.WindowCache() }
            state = s
            out.stageMs.append(("preprocess", ms(clock.now - t0)))
            out.stageCpuMs.append(("preprocess", ProcessResources.threadCPUMs() - c0))
        }
        s.arPose = s.poseEffective == "arkit" ? arPose : nil
        // the frame preamble (Pipeline.begin) on the latest grid
        let f = FrameState()
        f.i = frames
        f.t = fr.t
        f.dt = max(0.0, f.t - s.prevT)
        s.prevT = f.t
        f.grid = fr.grid
        f.keyframe = true
        for st in stages {
            let t0 = clock.now, c0 = ProcessResources.threadCPUMs()
            st.fn(s, f)
            out.stageMs.append((st.name, ms(clock.now - t0)))
            out.stageCpuMs.append((st.name, ProcessResources.threadCPUMs() - c0))
            // HKA26.3 A2: the stage record's capture, timed apart so the stage costs stay the stages' own
            if let afterStage {
                let r0 = clock.now, rc0 = ProcessResources.threadCPUMs()
                afterStage(st, s, f)
                recordMs += ms(clock.now - r0)
                recordCpuMs += ProcessResources.threadCPUMs() - rc0
            }
        }
        if afterStage != nil {
            out.stageMs.append(("record", recordMs))
            out.stageCpuMs.append(("record", recordCpuMs))
        }
        frames += 1
        // the speech this frame added
        if s.events.count > spoken {
            out.speech = Array(s.events[spoken...])
            spoken = s.events.count
        }
        // the tones of the run so far, past the last one reported
        let tones = s.config["tones"]
        let (toneEv, _) = Tones.toneEvents(s.frameCollision, s.times, tones, s.frameProximity, s.cwMarks,
                                          Tones.resolveSounds(tones, s.sounds).kinds)
        var marks = toneMark
        for e in toneEv {
            let kind = e["kind"]?.string ?? ""
            let stream = kind.hasPrefix("collision") ? "collision" : kind
            guard let t = e["t"]?.double, t > (toneMark[stream] ?? -.infinity) else { continue }
            out.tones.append(e)
            marks[stream] = max(marks[stream] ?? -.infinity, t)
        }
        toneMark = marks
        out.tones = out.tones.stableSorted(by: { ($0["t"]?.double ?? 0) < ($1["t"]?.double ?? 0) })
        return out
    }

    /// The motion track from `t0` on.
    public static func crop(_ m: MotionInput, from t0: Double) -> MotionInput {
        let k = m.t.firstIndex { $0 >= t0 } ?? m.t.count
        guard k > 0 else { return m }
        return MotionInput(t: Array(m.t[k...]), dx: Array(m.dx[k...]), dy: Array(m.dy[k...]),
                           resid: Array(m.resid[k...]), foe: Array(m.foe[k...]))
    }

    /// The sensors from `t0` on (the flags, lens and frame K kept).
    public static func crop(_ s: Sensors, from t0: Double) -> Sensors {
        var out = Imu.crop(s, t0, .infinity)
        for (k, v) in s.values { out.values[k] = v }
        for k in ["frame_t", "frame_K"] { if let a = s[k] { out.arrays[k] = a } }
        return out
    }

    /// Ends the run: `finish` (events.json with tones and beeps episodes, hazards.json). Nil before the first frame.
    @discardableResult
    public func finish() -> RunState? {
        guard let s = state else { return nil }
        Stages.finish(s)
        return s
    }

    private func ms(_ d: Duration) -> Double {
        let c = d.components
        return Double(c.seconds) * 1000 + Double(c.attoseconds) / 1e15
    }
}

/// The LiDAR answer of the frame being run.
nonisolated final class LidarBox: @unchecked Sendable {
    var value: [Float]?
}
