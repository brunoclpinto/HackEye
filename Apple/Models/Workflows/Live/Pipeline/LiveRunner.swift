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
//  HKA26.4 26.4.4 (`incremental`): the refresh above is replaced by `EgoIncremental`, the run-anchored incremental form of
//  the Lab's whole-run series: the runner pulls each new motion / IMU / GPS sample once from an `EgoSource`, updates only
//  the samples whose values can still change, and hands the stages the last `seriesWindowS` of rows in the same shape as
//  before. Its values equal `Stages.egoSeries` / `walkingFrame` over all the samples since the run's start (the Lab's
//  batch), not the causal 30 s rebuild. A run it cannot follow exactly (see `EgoIncremental`) keeps the 30 s rebuild.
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
        /// v26.4.8: sub-timings inside a stage (name, wall ms, CPU ms), not part of the stage lists (no double counting).
        public var sub: [(String, Double, Double)] = []
        /// v26.4.8: the plane anchor was frozen when the detection stage began (the plane fit then does not run); nil without an anchor.
        public var anchorFrozen: Bool?
    }

    public let base: Base
    public let stages: [Stage]
    /// Rebuild the series before every frame (live). Off: the series of the first `step`'s inputs stand (the batch
    /// equivalence check feeds the whole run's).
    public let refresh: Bool
    /// v26.4.4: follow the ego series incrementally (needs an `EgoSource`); the 30 s rebuild stays the fallback.
    public let incremental: Bool
    /// The incremental series of this run (set on the first frame when the run is one they follow).
    public private(set) var engine: EgoIncremental?
    /// Whether the incremental series run: the caller then need not build the motion / sensors dicts for `step`.
    public var egoActive: Bool { engine?.valid ?? false }
    /// The run state once the first frame ran.
    public private(set) var state: RunState?
    /// HKA26.5 26.5.3: which ego series the last `step` used: "incremental" (the run-anchored series), "rebuild" (the
    /// series built from the motion / sensors handed in: the first frame's setup without the incremental series, or the
    /// 30 s rebuild) or "none" (no refresh ran: `refresh` off, or no samples handed in). Nil before the first step.
    public private(set) var lastEgoMode: String?
    public private(set) var frames = 0
    private var spoken = 0
    /// The last tone time reported, per stream (collision, proximity, crosswalk: each stream's tones are in order).
    private var toneMark: [String: Double] = [:]
    /// v26.4.3: the incremental tone state (`ToneTracker`); the workflow reads the beeps episodes from it.
    private(set) var toneTracker: ToneTracker?
    /// The LiDAR answer of the frame being run (the provider of `RunState.lidarIn`).
    private let lidarBox = LidarBox()
    /// The batch provider, when given (the equivalence check); else the frame's `lidar`.
    private let lidarProvider: (@Sendable (Double) -> [Float]?)?

    /// The ARKit pose track of the run (frames from an ARKit session), handed to the stages; nil = the gyro heading
    /// and cadence speed, as the Lab.
    public var arPose: ARPoseTrack?

    /// v26.4.10: on a run whose ARKit pose is in effect the walking frame is "arkit" (the config's "auto" stays for runs
    /// without). Off = the config's walking frame, the old behaviour (tests).
    public var arkitWalking = true
    /// The run's walking frame is the ARKit one (the override took effect at setup).
    public var arkitWalkActive: Bool { state?.egoCfg["walkingFrame"].string == "arkit" }

    /// v26.4.11: on a run whose ARKit pose and ARKit walking frame are in effect the tracking pan comes from the ARKit yaw
    /// (no phase correlation, so the motion step does no image work). Off = the image pan (tests).
    public var arkitPanning = true
    /// The run's tracking pan is the ARKit yaw (decided at setup).
    public var arkitPanActive: Bool { state?.arkitPan ?? false }

    /// v26.4.14 (user): LiDAR on = plane fit off, LiDAR off = plane fit on. With LiDAR the anchor's value is replaced by
    /// LiDAR's scale on every frame LiDAR has one; the cost of keeping the fallback warm is not paid. Frames without a
    /// LiDAR scale (before LiDAR's first scale, LiDAR gaps) then have no metric depth scale, and `depthPitchDeg` is null.
    /// True = the old behaviour (the fit runs with LiDAR too; tests, the Lab's batch path).
    public var planeFitWithLidar = false
    /// The run skips the plane fit (LiDAR in effect, decided at setup).
    public var planeFitOff: Bool { state?.planeFitOff ?? false }

    /// What the run uses ("arkit" | "legacy"), decided at setup from `ego.poseSource` and the poses so far; "legacy"
    /// before the first frame.
    public var poseEffective: String { state?.poseEffective ?? "legacy" }

    /// Seconds of motion / sensor samples each live refresh reads.
    public static let seriesWindowS = 30.0

    /// The live stage list: `STAGES` without `output_frame`.
    public static let liveStages = Stages.all.filter { $0.name != "output_frame" }

    public init(base: Base, stages: [Stage] = LiveRunner.liveStages, refresh: Bool = true, incremental: Bool = false,
                lidarProvider: (@Sendable (Double) -> [Float]?)? = nil) {
        self.base = base
        self.stages = stages
        self.refresh = refresh
        self.incremental = incremental
        self.lidarProvider = lidarProvider
    }

    /// Pulls the samples that arrived since the last call into the incremental series (no-op before the first frame, or
    /// when they do not run). The workflow calls it before the depth model, which reads the gravity at the frame time.
    public func ingest(_ source: EgoSource) {
        guard let e = engine, e.valid else { return }
        e.ingest(source)
    }

    /// Whether `setup` can build the series from these samples (`sensor_series`: two motion samples, 200 gyro and 100
    /// accelerometer samples within 6 s of them). Frames before are skipped.
    public static func ready(motion: MotionInput?, sensors: Sensors?) -> Bool {
        guard let m = motion, m.t.count >= 2 else { return false }
        guard let sens = sensors else { return true }
        let lo = m.t[0] - 6.0, hi = m.t[m.t.count - 1] + 6.0
        return countWithin(sens.vector("gyro_t"), lo, hi) >= 200 && countWithin(sens.vector("accl_t"), lo, hi) >= 100
    }

    /// How many of the ascending `t` lie in [`lo`, `hi`]: two binary searches (v26.4.2; was a filter over the whole array).
    static func countWithin(_ t: [Double], _ lo: Double, _ hi: Double) -> Int {
        max(0, NP.searchRight(t, hi) - NP.searchLeft(t, lo))
    }

    /// Runs one analysed frame with the motion track and the sensors received so far.
    @discardableResult
    public func step(_ fr: Frame, motion: MotionInput?, sensors: Sensors?, source: EgoSource? = nil,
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
            var followed = false
            if refresh, let e = engine, e.valid, let src = source {
                // v26.4.4: only the new samples and the provisional tail are computed
                let t0 = clock.now, c0 = ProcessResources.threadCPUMs()
                e.ingest(src)
                if e.valid {
                    e.update()
                    if e.valid && e.updated {
                        e.apply(to: s, frameT: fr.t)
                        followed = true
                    }
                }
                out.stageMs.append(("preprocess", ms(clock.now - t0)))
                out.stageCpuMs.append(("preprocess", ProcessResources.threadCPUMs() - c0))
            }
            // the 30 s rebuild: the default, and the fallback when the incremental series could not follow a sample
            lastEgoMode = followed ? "incremental" : "none"
            if refresh, !followed, motion != nil || sensors != nil {
                lastEgoMode = "rebuild"
                s.incr = nil
                let t0 = clock.now, c0 = ProcessResources.threadCPUMs()
                let lo = fr.t - Self.seriesWindowS
                let tPrev = s.prevT
                let (oldM, oldFlow) = (s.mser, s.flowHcum)
                s.motion = motion.map { Self.crop($0, from: lo) }
                s.sensors = sensors.map { Self.crop($0, from: lo - 6.0) }
                Stages.egoSeries(s, gpsStep: false, lean: true)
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
            // v26.4.10: ARKit runs use the ARKit walking frame ("arkit": no FOE / GPS series, so no Farneback); AVCapture
            // runs and runs whose pose source is not in effect keep the config's walking frame
            if arkitWalking, s.poseEffective == "arkit" {
                s.egoCfg["walkingFrame"] = .string("arkit")
                Stages.walkingFrame(s)
            }
            // v26.4.11: the pan from the ARKit yaw. Needs the ARKit walking frame (the FOE, the other reader of the image
            // motion, is off) and a heading source that is not the flow (`ego.headingSource` auto / imu / gyro / device).
            if arkitPanning, s.poseEffective == "arkit", s.egoCfg["walkingFrame"].string == "arkit",
               ["auto", "imu", "gyro", "device"].contains(s.egoCfg["headingSource"].string ?? "auto") {
                s.arkitPan = true
            }
            // v26.4.14: LiDAR in effect (`s.lidar`, set by the setup stages) -> no plane fit
            if !planeFitWithLidar, s.lidar != nil { s.planeFitOff = true }
            // v26.4.2: no cadence WindowCache in the live runner (it hit ~3 %, its key hashing cost more)
            state = s
            lastEgoMode = "rebuild"
            if incremental, refresh, let src = source, let e = EgoIncremental(s) {
                // v26.4.4: from here the ego series are the run-anchored incremental ones (the setup's batch series on
                // the first frame's samples are the same values)
                e.ingest(src)
                if e.valid {
                    e.update()
                    if e.valid && e.updated {
                        e.apply(to: s, frameT: fr.t)
                        engine = e
                        lastEgoMode = "incremental"
                    }
                }
            }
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
            if st.name == "detection" {
                out.sub += f.sub.map { ($0.name, $0.ms, $0.cpuMs) }
                out.anchorFrozen = f.anchorFrozen
            }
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
        // the tones of the run so far, past the last one reported (v26.4.3: the incremental tracker, one computation
        // per frame, shared with the beeps episodes the workflow sends)
        let tn0 = clock.now, tnc0 = ProcessResources.threadCPUMs()
        let tracker = toneTracker ?? ToneTracker(config: s.config, sounds: s.sounds)
        toneTracker = tracker
        tracker.update(s)
        var marks = toneMark
        for e in tracker.tones(after: toneMark) {
            let kind = e["kind"]?.string ?? ""
            let stream = kind.hasPrefix("collision") ? "collision" : kind
            guard let t = e["t"]?.double, t > (toneMark[stream] ?? -.infinity) else { continue }
            out.tones.append(e)
            marks[stream] = max(marks[stream] ?? -.infinity, t)
        }
        toneMark = marks
        out.tones = out.tones.stableSorted(by: { ($0["t"]?.double ?? 0) < ($1["t"]?.double ?? 0) })
        out.stageMs.append(("tones", ms(clock.now - tn0)))
        out.stageCpuMs.append(("tones", ProcessResources.threadCPUMs() - tnc0))
        return out
    }

    /// HKA26.5 26.5.3: the per-frame sensor bounds of the timings after a `step` (host seconds: video time + `t0`). `ar` /
    /// `snap` are the caller's (video time): the newest ARKit pose the track held when the step began, the newest IMU sample of
    /// the sensors snapshot handed in.
    public func sensorCut(t0: Double, ar: Double?, snap: Double?) -> TimingsSensorCut {
        let e = engine?.valid == true ? engine : nil
        return TimingsSensorCut(imu: e?.lastIMUT.map { $0 + t0 }, gps: e?.lastGPST.map { $0 + t0 }, ar: ar.map { $0 + t0 },
                                snap: snap.map { $0 + t0 }, egoMode: lastEgoMode)
    }

    /// The motion track from `t0` on.
    public static func crop(_ m: MotionInput, from t0: Double) -> MotionInput {
        let k = NP.searchLeft(m.t, t0)  // the first sample at or after t0 (ascending times)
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
        // v26.4.4: the FOE run totals once, from the incremental estimates
        if let e = engine, e.valid, e.foeOn { s.walkInfo = e.walkInfo() }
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
