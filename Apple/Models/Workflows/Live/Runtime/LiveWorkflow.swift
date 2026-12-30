//
//  LiveWorkflow.swift
//  HackEye
//
//  HKA26.2 X8: the Lab default run live on the camera feed, audio out (a `FeedWorkflow` in `FeedWorkflowHub`).
//  * Scheduler (HKA26.4 26.4.1): every source frame goes through the motion step (its own queue, in order); a frame is
//    then offered to the analysis queue once it is due: at least `1 / analysisFps` after the last analysed frame on the
//    video clock (`SchedulerPace`). Earlier frames are skipped (not drops). When the queue is busy a due frame replaces
//    the waiting one (the latest frame wins) and the replaced one counts as dropped. The pace is static (26.4.15): 5 fps
//    while recording, 8 fps live-only; `-debug.analysisFps <fps>` overrides it (0 = free-running).
//  * An analysed frame runs the front end (seg grid, HKM depth with its camera inputs, the LiDAR grid), then the
//    stages (`LiveRunner`), then the audio: speech goes to the speech queue, tones play at their time on the host clock
//    (a late tone plays at once).
//  * Time: a run's video clock starts at its first source frame (`t0`). A change of the phone's orientation starts a
//    new run (the Lab analyses each recorded part on its own).
//  * When a recording runs (`sink`, the Capture feed workflow): the timings header / frame / motion lines and the live
//    speech / tone / beeps lines. A speech line is written once the phrase started (`spokenT`) or was skipped.
//  Works the same with ARKit (frames from `capturedImage`, LiDAR from `sceneDepth`); the ARKit pose is the live pose.
//

import AVFoundation
import CoreML
import CoreMotion
import Foundation
import os

public nonisolated final class LiveWorkflow: FeedWorkflow, @unchecked Sendable {
    public let id = "live"

    /// The loaded models and config, shared by every run (loading takes seconds).
    final class Models: @unchecked Sendable {
        let config: DeviceConfig
        let seg: SegModel
        let depth: HkmDepthModel
        init() throws {
            config = try DeviceConfig.bundled()
            seg = try SegModel(config: config.inference.seg)
            depth = try HkmDepthModel(config: config.inference.depth)
        }
    }
    private static let modelsLock = OSAllocatedUnfairLock<Models?>(initialState: nil)
    static func loadModels() throws -> Models {
        if let m = modelsLock.withLock({ $0 }) { return m }
        let m = try Models()
        modelsLock.withLock { $0 = m }
        return m
    }

    private weak var sink: (any LiveRecordingSink)?
    private let capture: CaptureSettings
    private let motionQueue = DispatchQueue(label: "hackeye.live.motion", qos: .userInitiated)
    private let analysisQueue = DispatchQueue(label: "hackeye.live.analysis", qos: .userInitiated)
    /// v26.4.8: builds the depth input, the LiDAR grid and the sensors snapshot while the seg model predicts.
    private let sideQueue = DispatchQueue(label: "hackeye.live.side", qos: .userInitiated)
    private let sideFront = LiveFrontEnd()
    private let state = OSAllocatedUnfairLock(initialState: Shared())
    private let sensors = LiveSensors()
    private var motionRecorder: MotionRecorder?
    private var location: LocationRecorder?
    private let audio = LiveAudio()
    private var models: Models?

    /// Wall and CPU milliseconds of one source frame's motion step.
    struct MotionCost { var ms: Double; var cpuMs: Double }

    /// HKA26.3 A0.7: one sample a second while the session runs; its lines go to the recording sink.
    private var sampler: ResourceSampler?

    /// What the camera queue, the motion queue and the analysis queue share.
    struct Shared {
        var running = false
        var busy = false
        var waiting: (CameraFrame, Int, MotionCost)?
        /// Video-clock time of the last frame that started an analysis (pacing).
        var lastStartT: Double?
        var droppedSince = 0
        /// Running totals for the resources sampler.
        var analysedTotal = 0
        var droppedTotal = 0
        var srcCount = 0
        /// v26.4.12: motion steps queued or running; a frame arriving while one is pending only stamps its time.
        var motionPending = 0
        var motionSkipped = 0
        var stopped = false
    }

    // Motion-queue state.
    private var motionTrack: MotionTrack?
    /// The run's ARKit poses (ARKit frames only): the heading / speed source of the stages (`ARPoseTrack`).
    private var arPose: ARPoseTrack?
    private var motionFront = LiveFrontEnd()
    /// v26.4.4: the run's motion samples (a growing ring the analysis queue reads by absolute index); replaced at a new run.
    private var motionStore = LiveMotion()
    private var orientation: VideoOrientation = .landscapeLeft
    private var t0: Double?
    private var generation = 0
    /// v26.4.10: the generation whose runner put the ARKit walking frame in effect (set on the analysis queue, read by the
    /// motion step): only then is the optical flow (FOE) skipped. A run whose pose guard rejects ARKit keeps the flow.
    private let arkitWalkGeneration = OSAllocatedUnfairLock<Int?>(initialState: nil)
    /// v26.4.11: the same for the tracking pan from the ARKit yaw: once set for the run's generation the motion step does
    /// no image work (no gray frame, no phase correlation, no flow), it only stamps the time.
    private let arkitPanGeneration = OSAllocatedUnfairLock<Int?>(initialState: nil)

    // Analysis-queue state.
    private let front = LiveFrontEnd()
    private var runner: LiveRunner?
    private var runGeneration = -1
    /// The video-clock origin of the current run (analysis queue).
    private var runT0: Double?
    /// v26.4.4: this run's feed of new motion / IMU / GPS samples to the incremental series.
    private var egoSource: LiveEgoSource?
    private var analysed = 0
    private var hkmCameraT: Double = -.infinity
    private var speechLines: [(SpeechQueue.Entry, LiveSpeech)] = []
    private var beepsSent: Set<String> = []
    private var lastFrameT = 0.0
    /// Analysed frames per second the scheduler aims at (0: free-running), read when the session starts.
    private var pace = SchedulerPace.liveFps

    public init(sink: (any LiveRecordingSink)?, capture: CaptureSettings = .current()) {
        self.sink = sink
        self.capture = capture
    }

    // MARK: - FeedWorkflow

    public func start(camera: CameraCaptureInfo) async throws {
        guard camera.source == .iphone else { throw CocoaError(.featureUnsupported) }
        let loadStart = HostClock.now()
        pace = SchedulerPace.fps(recording: capture.enabled)
        let m: Models
        do { m = try Self.loadModels() } catch { print("[Live] model load failed: \(error)"); throw error }
        print("[Live] started: models in \(String(format: "%.1f", HostClock.now() - loadStart)) s, camera \(camera.formatW)x\(camera.formatH) @\(camera.fps), depth \(camera.hasDepth), arkit \(camera.arkit != nil), recording \(sink != nil)")
        models = m
        let sounds = m.config.sounds
        audio.kinds = sounds["kinds"]
        audio.speechRate = sounds["speechRate"].double ?? 1.0  // the resolved table of the device config
        audio.onSpoken = { [weak self] entry, heardT, reason in self?.spoken(entry, heardT, reason) }
        try audio.start()
        let rec = MotionRecorder(onIMU: { [sensors] in sensors.add(imu: $0) }, onRaw: { [sensors] in sensors.add(raw: $0) })
        _ = rec.start()
        motionRecorder = rec
        location = await MainActor.run { [sensors] in
            let l = LocationRecorder(onGPS: { sensors.add(gps: $0) })
            l.start()
            return l
        }
        sink?.beginLive(info: LiveSidecarInfo(
            configSha256: m.config.sha256, labVersion: m.config.labVersion,
            models: ["seg": .init(file: SegModel.resourceName(m.config.inference.seg, m.config.inference.seg.inputLandscape),
                                  computeUnits: "cpuAndNeuralEngine"),
                     "depth": .init(file: HkmDepthModel.resourceName(m.config.inference.depth), computeUnits: "cpuAndNeuralEngine")],
            scheduler: SchedulerPace.label(pace),
            stages: ["seg", "depth", "motion", "preprocess"] + LiveRunner.liveStages.map(\.name) + ["tones", "audio"],
            arkitUnavailable: camera.arkitUnavailable,
            poseSource: camera.arkit != nil ? "arkit" : "legacy",
            backend: camera.arkit != nil ? "arkit" : "avcapture", lidar: camera.hasDepth,
            sceneDepth: camera.hasDepth && camera.arkit != nil))
        state.withLock { $0 = Shared(); $0.running = true }
        let sampler = ResourceSampler(
            counters: { [weak self] in self?.state.withLock { ($0.analysedTotal, $0.droppedTotal) } ?? (0, 0) },
            emit: { [weak self] in self?.sink?.resources(sample: $0) })
        self.sampler = sampler
        await sampler.start()
    }

    public func consume(_ event: CameraEvent) {
        guard case .frame(let frame) = event else { return }
        let (src, busy) = state.withLock { s -> (Int?, Bool) in
            guard s.running else { return (nil, false) }
            s.srcCount += 1
            // v26.4.12 backpressure: a motion step still pending (running or queued) -> this frame's image work is skipped
            let busy = s.motionPending > 0
            if busy { s.motionSkipped += 1 } else { s.motionPending += 1 }
            return (s.srcCount - 1, busy)
        }
        guard let src else { return }
        if busy {
            motionQueue.async { [self] in motionSkip(frame, src: src) }
        } else {
            motionQueue.async { [self] in
                motionStep(frame, src: src)
                state.withLock { $0.motionPending -= 1 }
            }
        }
    }

    public func stop() async {
        let wasRunning = state.withLock { s -> Bool in
            let r = s.running
            s.running = false
            s.waiting = nil
            return r
        }
        guard wasRunning else { return }
        await withCheckedContinuation { (c: CheckedContinuation<Void, Never>) in
            motionQueue.async { [self] in analysisQueue.async { [self] in endRun(); c.resume() } }
        }
        await sampler?.stop()
        sampler = nil
        motionRecorder?.stop()
        motionRecorder = nil
        let loc = location
        location = nil
        await MainActor.run { loc?.stop() }
        audio.stop()
    }

    // MARK: - Motion (every source frame, in order)

    /// v26.4.12: the motion step of a frame that arrived while another step was pending: no image work and not offered to
    /// the analysis. The sample keeps the series' time grid: its time with NaN dx / dy / resid / foe (the readers map NaN to
    /// "no shift" / "no verdict"), and the track keeps its previous frame, so the next real step's shift spans both frames
    /// (the pan is not lost). The first frame of a run and a change of orientation are never skipped (they start the run).
    private func motionSkip(_ frame: CameraFrame, src: Int) {
        guard let t0, let track = motionTrack, models != nil,
              (frame.deviceOrientation ?? orientation) == orientation else {
            motionStep(frame, src: src)
            return
        }
        let t = frame.hostTime - t0
        if let a = frame.arkit { arPose?.add(t: t, T: a.T, normal: a.tracking == "normal") }
        let s = track.skippedSample(t: t)
        motionStore.append(t: s.t, dx: Double(s.dx), dy: Double(s.dy), resid: Double(s.resid), foe: Double(s.foe))
        motionStore.trim(before: s.t - LiveRunner.seriesWindowS - 10)
    }

    private func motionStep(_ frame: CameraFrame, src: Int) {
        guard let pb = CMSampleBufferGetImageBuffer(frame.sampleBuffer), let m = models else { return }
        let o = frame.deviceOrientation ?? orientation
        if t0 == nil || o != orientation {
            // a new run: the video clock and the motion track start again
            orientation = o
            t0 = frame.hostTime
            generation += 1
            motionTrack = MotionTrack(config: m.config.inference.motion)
            arPose = frame.arkit != nil ? ARPoseTrack() : nil
            motionStore = LiveMotion()
        }
        guard let t0, let track = motionTrack else { return }
        if let a = frame.arkit { arPose?.add(t: frame.hostTime - t0, T: a.T, normal: a.tracking == "normal") }
        let start = ContinuousClock.now, cpuStart = ProcessResources.threadCPUMs()
        let angle = Int(orientation.rotationAngle)
        if arPose != nil, arkitPanGeneration.withLock({ $0 }) == generation {
            // v26.4.11: the pan is the ARKit yaw and the walking frame the ARKit one: nothing reads the image motion
            let s = track.skipImage(t: frame.hostTime - t0)
            motionStore.append(t: s.t, dx: Double(s.dx), dy: Double(s.dy), resid: Double(s.resid), foe: Double(s.foe))
            motionStore.trim(before: s.t - LiveRunner.seriesWindowS - 10)
        } else if let gray = motionFront.motionGray(pb, angle: angle, w: track.width, h: track.height) {
            // v26.4.10: an ARKit run's walking frame is "arkit" (no FOE), so the optical flow (Farneback) is not computed
            let skipFlow = arPose != nil && arkitWalkGeneration.withLock { $0 } == generation
            let s = track.push(gray: gray, t: frame.hostTime - t0, flow: !skipFlow)
            motionStore.append(t: s.t, dx: Double(s.dx), dy: Double(s.dy), resid: Double(s.resid), foe: Double(s.foe))
            // keep the samples the refresh reads (the series window plus margin)
            motionStore.trim(before: s.t - LiveRunner.seriesWindowS - 10)
        }
        let ms = Self.ms(ContinuousClock.now - start)
        let cost = MotionCost(ms: ms, cpuMs: ProcessResources.threadCPUMs() - cpuStart)
        sink?.timings(motion: TimingsMotion(t: HostClock.now(), frameT: frame.hostTime, src: src, ms: ms))
        offer(frame, src: src, motion: cost)
    }

    /// The paced scheduler: skip a frame that is not due yet; run a due frame now if idle, else replace the waiting one.
    private func offer(_ frame: CameraFrame, src: Int, motion cost: MotionCost) {
        let pace = pace
        let go = state.withLock { s -> Bool in
            guard s.running else { return false }
            if !SchedulerPace.isDue(frame.hostTime, last: s.lastStartT, fps: pace) { return false }
            if s.busy {
                if s.waiting != nil { s.droppedSince += 1; s.droppedTotal += 1 }
                s.waiting = (frame, src, cost)
                return false
            }
            s.busy = true
            s.lastStartT = frame.hostTime
            return true
        }
        guard go else { return }
        let gen = generation, o = orientation, t0 = t0 ?? frame.hostTime
        let store = motionStore, moEnd = store.end  // the motion samples up to this frame
        let ap = arPose
        let queued = HostClock.now()
        analysisQueue.async { [self] in
            analyse(frame, src: src, generation: gen, orientation: o, t0: t0, arPose: ap, motion: store, motionEnd: moEnd,
                    queuedAt: queued, motionCost: cost)
            let next = state.withLock { s -> (CameraFrame, Int, MotionCost)? in
                let w = s.waiting
                s.waiting = nil
                s.busy = false
                return w
            }
            if let (f, s, mc) = next { motionQueue.async { [self] in offer(f, src: s, motion: mc) } }
        }
    }

    // MARK: - Analysis

    /// What the side queue hands back at the join (written there, read after `DispatchGroup.wait`).
    private final class SideWork: @unchecked Sendable {
        var sens: Sensors?
        var mo: MotionInput?
        var camera: HkmCamera?
        var depthInput: CVPixelBuffer?
        var lidar: [Float]?
        /// HKA26.5: the host time of the depth frame `lidar` came from.
        var lidarT: Double?
        var hfov = 68.3
        /// Wall and thread CPU milliseconds of the whole side job.
        var ms = 0.0, cpuMs = 0.0
    }

    /// The sensors / motion the stages and the depth camera read: with the incremental series running the runner drains
    /// its new samples (no dicts), else the dicts are built.
    private func snapshot(following: Bool, runner: LiveRunner?, t0: Double, orientation o: VideoOrientation, videoW: Int,
                          videoH: Int, motion store: LiveMotion, motionEnd moEnd: Int) -> (Sensors?, MotionInput?) {
        if following, let runner, let source = egoSource {
            runner.ingest(source)
            return (nil, nil)
        }
        return (sensors.sensors(t0: t0, orientation: o, videoW: videoW, videoH: videoH), store.window(end: moEnd))
    }

    private func analyse(_ frame: CameraFrame, src: Int, generation gen: Int, orientation o: VideoOrientation, t0: Double,
                         arPose: ARPoseTrack?,
                         motion store: LiveMotion, motionEnd moEnd: Int, queuedAt: Double, motionCost: MotionCost) {
        guard let m = models, let pb = CMSampleBufferGetImageBuffer(frame.sampleBuffer) else { return }
        let begin = HostClock.now()
        let clock = ContinuousClock()
        var stageMs: [(String, Double)] = []
        var cpuMs: [(String, Double)] = []
        guard frame.hostTime >= t0 else { return }  // re-offered from a run that ended
        if gen != runGeneration { endRun(); startRun(gen, t0: t0, orientation: o, motion: store) }
        egoSource?.motionEnd = moEnd
        let angle = Int(o.rotationAngle)
        // the frame's K (upright) and exposure into the sensors
        var k: [Double]?
        if let raw = SampleBufferMetadata.rawIntrinsics(frame.sampleBuffer) {
            let r = DepthMapRotation.rotateIntrinsics(fx: raw.fx, fy: raw.fy, cx: raw.cx, cy: raw.cy,
                                                      width: CVPixelBufferGetWidth(pb), height: CVPixelBufferGetHeight(pb),
                                                      angle: angle)
            k = [r.fx, r.fy, r.cx, r.cy]
        }
        let exposure = SampleBufferMetadata.exposure(frame.sampleBuffer)
        sensors.add(frameT: frame.hostTime, k: k, exposureS: exposure.exposureS, iso: exposure.iso)
        sensors.trim(now: frame.hostTime)
        let quarter = angle % 180 != 0
        let videoW = quarter ? CVPixelBufferGetHeight(pb) : CVPixelBufferGetWidth(pb)
        let videoH = quarter ? CVPixelBufferGetWidth(pb) : CVPixelBufferGetHeight(pb)
        var p0 = clock.now
        var c0 = ProcessResources.threadCPUMs()
        var prepCpu = 0.0
        var prep = 0.0
        // v26.4.4: with the incremental series running, no dicts: the runner drains the new samples (before the depth
        // model, which reads the gravity at this frame's time); otherwise (warm-up, first frame, fallback) the dicts as before
        let following = runner?.egoActive == true
        let t = frame.hostTime - t0
        var sens: Sensors?
        var mo: MotionInput?
        // v26.4.8: the Neural Engine runs the seg model while the CPU waits; a second queue builds everything the depth
        // model and the stages need that does not depend on seg (the sensors snapshot / series ingest, the depth input
        // and its camera inputs, the LiDAR grid) in that time. Once the run has started (the common case) all of it is
        // on the side queue; before that (warm-up, first frame) the snapshot stays here: a warming-up frame must not
        // reach the models.
        let steady = runner?.state != nil
        if !steady {
            (sens, mo) = snapshot(following: following, runner: runner, t0: t0, orientation: o, videoW: videoW, videoH: videoH,
                                  motion: store, motionEnd: moEnd)
            prep = Self.ms(clock.now - p0)
            prepCpu += ProcessResources.threadCPUMs() - c0
            guard LiveRunner.ready(motion: mo, sensors: sens) else {
                Self.note("warming up: motion \(mo?.t.count ?? 0), imu \(sensors.imuCount)")
                return
            }
        }
        // seg: the camera frame letterboxed into the model's input in one hardware pass
        p0 = clock.now; c0 = ProcessResources.threadCPUMs()
        let segSize = videoW >= videoH ? m.config.inference.seg.inputLandscape : m.config.inference.seg.inputPortrait
        var segResult: (gridImg: ImageU8, rawSeg: MLMultiArray)?
        var segFailure = "front end failed (seg input)"
        let segIn = front.segInput(pb, angle: angle, dstW: segSize.w, dstH: segSize.h)
        // the side queue starts once the seg input is made: both scale the camera frame on the same hardware scaler, and
        // started together they queue behind each other (measured: the overlap then saved 2 ms instead of 5)
        // the side queue (one frame at a time; `sideFront` is only used there, `front` only on this thread; the sensors,
        // the motion store and the series feed lock internally; the runner is only read by the side queue until the join)
        let side = SideWork()
        let sideGroup = DispatchGroup()
        let side0 = runner
        sideQueue.async(group: sideGroup) { [self] in
            let w0 = ContinuousClock.now, k0 = ProcessResources.threadCPUMs()
            if steady {
                (side.sens, side.mo) = snapshot(following: following, runner: side0, t0: t0, orientation: o, videoW: videoW,
                                                videoH: videoH, motion: store, motionEnd: moEnd)
            } else {
                (side.sens, side.mo) = (sens, mo)
            }
            let s = side.sens
            let cond = m.config.inference.depth.cond
            side.hfov = Self.hfov(s, fallback: 68.3)
            let cameraHeight = HkmCamera.mobileHeight(cond, userHeightM: capture.userHeightM,
                                                      cameraLocation: capture.location.rawValue) ?? cond.heightRefM
            if following, let engine = side0?.engine {
                // the nearest per-frame K of a frame is its own (its time is the query), the pitch interpolates the two gravity
                // samples around it: the same inputs as the dict held, without building it (kScale is 1 either way)
                let off = m.config.collision["ego"]["imu"]["mobileTimeOffsetS"].double ?? 0
                let grav = engine.gravityRows(around: t, offset: off)
                side.camera = HkmCamera(config: m.config, srcW: videoW, heightM: cameraHeight, hfovDeg: side.hfov, frameT: [t],
                                        frameK: k ?? [.nan, .nan, .nan, .nan], lens: nil, gravT: grav?.t, grav: grav?.flat)
            } else {
                side.camera = HkmCamera(
                    config: m.config, srcW: videoW, heightM: cameraHeight,
                    hfovDeg: side.hfov, frameT: s?.vector("frame_t"),
                    frameK: s?["frame_K"]?.data,
                    lens: Self.lensFK(s), gravT: s?.vector("grav_t"),
                    grav: s?["grav"]?.data)
            }
            let dSize = HkmDepth.inputSize(m.config.inference.depth, width: videoW, height: videoH)
            side.depthInput = sideFront.depthInput(pb, angle: angle, w: dSize.w, h: dSize.h)
            // LiDAR on the depth grid
            if let d = frame.depth {
                let rec = d.depthData.flatMap { DepthMapRotation.uprightRecord(from: $0, t: d.hostTime, videoT: frame.hostTime, orientation: o) }
                    ?? d.arkit.flatMap { DepthMapRotation.uprightRecord(arkit: $0, t: d.hostTime, videoT: frame.hostTime, orientation: o) }
                if let rec {
                    let g = m.config.inference.depth.grid
                    side.lidar = LiveFrontEnd.lidarGrid(bits: rec.depthBits, width: rec.w, height: rec.h, gridW: g.w, gridH: g.h)
                    side.lidarT = d.hostTime
                }
            }
            side.ms = Self.ms(ContinuousClock.now - w0)
            side.cpuMs = ProcessResources.threadCPUMs() - k0
        }
        if let segIn {
            do {
                let r = try m.seg.gridAndLogits(canvas: segIn.canvas, meta: segIn.meta)
                segResult = (r.grid, r.logits)
            } catch { segFailure = "seg failed: \(error)" }
        }
        let segWall = Self.ms(clock.now - p0), segCpu = ProcessResources.threadCPUMs() - c0
        // join: the wait beyond the seg time is the side queue's remainder (wall, on this thread)
        p0 = clock.now; c0 = ProcessResources.threadCPUMs()
        sideGroup.wait()
        prep += Self.ms(clock.now - p0)
        prepCpu += (ProcessResources.threadCPUMs() - c0) + side.cpuMs  // the side queue's CPU, measured on its thread
        guard let (gridImg, rawSeg) = segResult else { Self.note(segFailure); return }
        sens = side.sens
        mo = side.mo
        let grid = ClassGrid(width: gridImg.width, height: gridImg.height, data: gridImg.data)
        stageMs.append(("seg", segWall))
        cpuMs.append(("seg", segCpu))
        // depth with the camera inputs of this frame
        p0 = clock.now; c0 = ProcessResources.threadCPUMs()
        let hfov = side.hfov
        let depth = side.depthInput.flatMap { input in
            try? m.depth.storedFloat(input: input, srcW: videoW, srcH: videoH, camera: side.camera!.at(t))
        }
        stageMs.append(("depth", Self.ms(clock.now - p0)))
        cpuMs.append(("depth", ProcessResources.threadCPUMs() - c0))
        let lidar = side.lidar
        // the stages
        var newRunner = false
        // HKA26.5 26.5.3: what a new runner is set up with (read before its first step: its source drains from there)
        var setupInputs: (lensFrames: [Double], imu: Double?, gps: Double?)?
        if runner == nil {
            runner = makeRunner(m, sens: sens, hfov: hfov, grid: grid, lidar: frame.depth != nil)
            runner?.arPose = arPose
            if arPose != nil { print("[Live] pose: ARKit heading and speed") }
            newRunner = true
            let oldest = sensors.oldestHostTimes
            setupInputs = (sensors.lensFrameTimes, oldest.imu, oldest.gps)
        }
        guard let runner else { return }
        // HKA26.5 26.5.3: the newest ARKit pose the track holds as the step begins, the newest IMU sample of the snapshot
        let arCut = arPose?.lastT
        let snapCut = sens?.vector("accl_t").last
        let capture = sink?.stageCapture()
        let out = runner.step(LiveRunner.Frame(t: t, grid: grid, depth: depth, lidar: lidar), motion: mo, sensors: sens,
                              source: egoSource, afterStage: capture.map { c in { st, s, f in c.after(st, s, f) } })
        if newRunner, let si = setupInputs {
            let k = runner.base.settings.lens
            sink?.timings(runner: TimingsRunner(
                t: HostClock.now(), frameT: frame.hostTime, src: src, gen: gen,
                lens: k.map { .init(hfovDeg: runner.base.settings.hfovDeg, fx: $0.fx, fy: $0.fy, cx: $0.cx, cy: $0.cy, w: $0.w, h: $0.h) },
                lensFrames: si.lensFrames, imuStartT: si.imu, gpsStartT: si.gps, incremental: runner.egoActive,
                switches: .init(arkitWalking: runner.arkitWalking, arkitPanning: runner.arkitPanning,
                                planeFitWithLidar: runner.planeFitWithLidar),
                poseEffective: runner.poseEffective))
        }
        let cut = runner.sensorCut(t0: t0, ar: arCut, snap: snapCut)
        if runner.arkitWalkActive { arkitWalkGeneration.withLock { $0 = gen } }
        if runner.arkitPanActive { arkitPanGeneration.withLock { $0 = gen } }
        for (name, v) in out.stageMs {
            if name == "preprocess" { prep += v } else { stageMs.append((name, v)) }
        }
        for (name, v) in out.stageCpuMs {
            if name == "preprocess" { prepCpu += v } else { cpuMs.append((name, v)) }
        }
        stageMs.append(("preprocess", prep))
        cpuMs.append(("preprocess", prepCpu))
        // v26.4.8: sub-timings, apart from the stage lists (the parts are already inside their stage's entry)
        var subMs: [String: Double] = ["preprocess.side": side.ms], subCpu: [String: Double] = ["preprocess.side": side.cpuMs]
        for (name, w, c) in out.sub { subMs[name] = w; subCpu[name] = c }
        stageMs.append(("motion", motionCost.ms))  // the motion step of this source frame
        cpuMs.append(("motion", motionCost.cpuMs))  // measured on the motion queue's thread
        // audio
        p0 = clock.now; c0 = ProcessResources.threadCPUMs()
        audio.clock = { HostClock.now() - t0 }
        for e in out.speech {
            let j = e.json
            guard let text = j["text"].string else { continue }
            let entry = SpeechQueue.Entry(t: j["t"].double ?? t, role: j["role"].string ?? "context", text: text,
                                          trackId: j["trackId"].int)
            speechLines.append((entry, LiveSpeech(
                t: t0 + entry.t, frameT: frame.hostTime, role: entry.role, text: text, trackId: entry.trackId,
                urgency: j["urgency"].string, clock: j["clock"].int, clockText: j["clockText"].string, pan: j["pan"].double)))
            print("[Live] say (\(entry.role)) t \(String(format: "%.1f", entry.t)): \(text)")
            audio.speak(event: j)
        }
        for e in out.tones { schedule(tone: e.json, t0: t0, frameT: frame.hostTime) }
        audio.housekeeping()
        sendBeeps(runner, t0: t0, now: t, final: false)
        stageMs.append(("audio", Self.ms(clock.now - p0)))
        cpuMs.append(("audio", ProcessResources.threadCPUMs() - c0))
        // timings
        let end = HostClock.now()
        let dropped = state.withLock { s -> Int in
            let d = s.droppedSince
            s.droppedSince = 0
            s.analysedTotal += 1
            return d
        }
        var dict: [String: Double] = [:]
        for (k, v) in stageMs { dict[k, default: 0] += v }
        var cpuDict: [String: Double] = [:]
        for (k, v) in cpuMs { cpuDict[k, default: 0] += v }
        sink?.timings(frame: TimingsFrame(
            t: end, frameT: frame.hostTime, i: analysed, src: src, droppedSince: dropped,
            queueMs: max(0, (begin - queuedAt) * 1000), stages: dict, totalMs: (end - begin) * 1000,
            thermal: Self.thermal(), usedARKitPose: frame.arkit != nil && runner.poseEffective == "arkit",
            cpuMs: cpuDict, memFootprintMB: ProcessResources.footprintMB(),
            subMs: subMs, subCpuMs: subCpu, anchorFrozen: out.anchorFrozen, sensorCut: cut))
        if let capture {
            sink?.stages(frame: StageSnapshot(
                i: analysed, src: src, frameT: frame.hostTime, t: end, videoT: t, values: capture.values, seg: grid, depth: depth,
                segRaw: RawSegOutput(rawSeg), lidar: lidar, lidarT: lidar == nil ? nil : side.lidarT))
        }
        analysed += 1
        report(dict, total: (end - begin) * 1000, dropped: dropped, speech: out.speech.count, tones: out.tones.count, t: t)
        lastFrameT = t
    }

    private func startRun(_ gen: Int, t0: Double, orientation o: VideoOrientation, motion store: LiveMotion) {
        runGeneration = gen
        runT0 = t0
        runner = nil
        beepsSent = []
        egoSource = LiveEgoSource(sensors: sensors, motion: store, t0: t0, orientation: o)
    }

    /// Ends the current run: the beeps episodes not sent yet.
    private func endRun() {
        guard let r = runner, let t0 = runT0 else { return }
        sendBeeps(r, t0: t0, now: .infinity, final: true)
        runner = nil
    }

    private func makeRunner(_ m: Models, sens: Sensors?, hfov: Double, grid: ClassGrid, lidar: Bool) -> LiveRunner {
        let cfg = RunInputs.configForMode(m.config.collision, mode: lidar ? "lidar" : "nolidar")
        let mount = capture.location == .hand ? "handheld" : capture.location.rawValue
        var settings = resolveSettings(
            cfg, mount: mount, hfovDeg: hfov, cameraHeightM: nil, stepLengthM: nil, projection: "rectilinear",
            distanceSource: "depth", userHeightM: capture.userHeightM, cameraLocation: capture.location.rawValue,
            cameraSide: capture.side.rawValue, objectDistance: "depth", useHorizon: true)
        if let k = RunInputs.sourceLens(sens, hfovDeg: settings.hfovDeg, projection: settings.projection, gridW: grid.width,
                                        gridH: grid.height, headerHfov: hfov) {
            settings.lens = k
        }
        let g = m.config.inference.depth.grid
        let base = LiveRunner.Base(
            config: cfg, settings: settings, classNames: m.config.inference.seg.classes,
            sounds: jobj([("kinds", jobj([])), ("speechRate", .null)]), worldmapConfig: m.config.worldmap,
            depthHeight: g.h, depthWidth: g.w, depthAnchor: "plane-lidar", lidarProvided: lidar)
        return LiveRunner(base: base, incremental: true)
    }

    // MARK: - Audio out

    private func schedule(tone e: JSONValue, t0: Double, frameT: Double) {
        let tt = t0 + (e["t"].double ?? 0)
        let delay = tt - HostClock.now()
        let play: @Sendable () -> Void = { [weak self] in
            guard let self else { return }
            self.audio.play(tone: e)
            let c = e["chirp"]
            self.sink?.live(event: .tone(LiveTone(
                t: tt, frameT: frameT, kind: e["kind"].string ?? "", role: e["role"].string, trackId: e["trackId"].int,
                urgency: e["urgency"].string, frequencyHz: e["frequencyHz"].double ?? 0,
                durationSeconds: e["durationSeconds"].double ?? 0, gain: e["gain"].double,
                chirp: c.isNull ? nil : LiveTone.Chirp(count: c["count"].int ?? 1, gapSeconds: c["gapSeconds"].double ?? 0,
                                                       attackSeconds: c["attackSeconds"].double ?? 0),
                pan: e["pan"].double, playedT: HostClock.now())))
        }
        if delay > 0.002 { DispatchQueue.global(qos: .userInteractive).asyncAfter(deadline: .now() + delay, execute: play) } else { play() }
    }

    /// A phrase started or was skipped: its live line.
    private func spoken(_ entry: SpeechQueue.Entry, _ heardT: Double?, _ reason: String?) {
        analysisQueue.async { [self] in
            guard let k = speechLines.firstIndex(where: { $0.0 == entry }) else { return }
            var line = speechLines.remove(at: k).1
            if let h = heardT, let t0 = runT0 { line.spokenT = t0 + h }
            if let reason { line.skipped = true; line.skipReason = reason }
            sink?.live(event: .speech(line))
        }
    }

    /// The beeps episodes that ended (more than the episode gap before `now`), each once.
    private func sendBeeps(_ r: LiveRunner, t0: Double, now: Double, final: Bool) {
        // v26.4.2: the episodes feed only the recording sink; without one the second tones computation is dead work
        guard sink != nil, let s = r.state, let tracker = r.toneTracker else { return }
        let gap = s.config["tones"]["episodeGapSeconds"].double ?? 1.5
        // v26.4.3: the tracker's episodes (the whole-run function's output; the closed ones already sent are left out)
        for e in tracker.episodes(sent: beepsSent) {
            let j = e.json
            guard let t = j["t"].double, let tEnd = j["tEnd"].double, final || tEnd < now - gap - 1.0 else { continue }
            let key = ToneTracker.episodeKey(e)
            guard !beepsSent.contains(key) else { continue }
            beepsSent.insert(key)
            sink?.live(event: .beeps(LiveBeeps(
                t: t0 + t, tEnd: t0 + tEnd, kind: j["kind"].string ?? "", role: j["role"].string, trackId: j["trackId"].int,
                label: j["label"].string, clock: j["clock"].int, minSteps: j["minSteps"].double, urgency: j["urgency"].string,
                text: j["text"].string ?? "")))
        }
    }

    // MARK: - Console diagnostics

    private var recent: [[String: Double]] = []
    private var recentEvents = (speech: 0, tones: 0, dropped: 0)
    private var reportT = 0.0

    /// Every 20 analysed frames: fps, p50 per stage (top 6), events, drops, thermal.
    private func report(_ st: [String: Double], total: Double, dropped: Int, speech: Int, tones: Int, t: Double) {
        var d = st
        d["total"] = total
        recent.append(d)
        recentEvents.speech += speech; recentEvents.tones += tones; recentEvents.dropped += dropped
        guard recent.count >= 20 else { return }
        let fps = Double(recent.count - 1) / max(1e-6, t - reportT)
        func p50(_ k: String) -> Double { let v = recent.compactMap { $0[k] }.sorted(); return v.isEmpty ? 0 : v[v.count / 2] }
        let keys = Set(recent.flatMap(\.keys)).subtracting(["total"])
        let top = keys.map { ($0, p50($0)) }.sorted { $0.1 > $1.1 }.prefix(6)
            .map { "\($0.0) \(String(format: "%.1f", $0.1))" }.joined(separator: ", ")
        print("[Live] t \(String(format: "%.1f", t)) s, frame \(analysed): \(String(format: "%.2f", fps)) fps, total p50 \(String(format: "%.1f", p50("total"))) ms; \(top); speech \(recentEvents.speech), tones \(recentEvents.tones), dropped \(recentEvents.dropped), thermal \(Self.thermal())")
        recent = []
        recentEvents = (0, 0, 0)
        reportT = t
    }

    private static let noteLock = OSAllocatedUnfairLock(initialState: [String: Double]())
    /// A console note, at most once every 2 s per message kind.
    static func note(_ msg: String) {
        let key = String(msg.prefix(12)), now = HostClock.now()
        let go = noteLock.withLock { d -> Bool in
            if let last = d[key], now - last < 2 { return false }
            d[key] = now
            return true
        }
        if go { print("[Live] \(msg)") }
    }

    // MARK: - Helpers

    static func hfov(_ s: Sensors?, fallback: Double) -> Double { s?.values["lens"]?["hfovDeg"].double ?? fallback }

    static func lensFK(_ s: Sensors?) -> (fx: Double, fy: Double, w: Double)? {
        guard let l = s?.values["lens"], let fx = l["fx"].double, let fy = l["fy"].double, let w = l["w"].double else { return nil }
        return (fx, fy, w)
    }

    static func ms(_ d: Duration) -> Double {
        let c = d.components
        return Double(c.seconds) * 1000 + Double(c.attoseconds) / 1e15
    }

    static func thermal() -> String {
        switch ProcessInfo.processInfo.thermalState {
            case .nominal: return "nominal"
            case .fair: return "fair"
            case .serious: return "serious"
            case .critical: return "critical"
            @unknown default: return "nominal"
        }
    }
}

/// The analysis pace. HKA26.4 26.4.15 (user, 2026-12-30, from the device runs): static 5 fps while recording (Capture
/// feed on), 8 fps live-only; free-running throttles within 1.5 min either way. `-debug.analysisFps <fps>` (a launch
/// argument or default) overrides both, 0 = free-running; the rules are frame-rate independent since v26.6.11.
public nonisolated enum SchedulerPace {
    public static let recordingFps = 5.0
    public static let liveFps = 8.0
    public static let key = "debug.analysisFps"

    /// The run's pace: the override if set, else the static fps of the mode.
    public static func fps(recording: Bool, _ d: UserDefaults = .standard) -> Double {
        guard d.object(forKey: key) != nil else { return recording ? recordingFps : liveFps }
        return max(0, d.double(forKey: key))
    }

    /// The header's `scheduler`: "free" or "paced-<fps>fps".
    public static func label(_ fps: Double) -> String {
        fps > 0 ? "paced-\(String(format: "%g", fps))fps" : "free"  // %g: no locale, "3" not "3.0"
    }

    /// A frame is due when it is at least one period after the last analysed one, less half a 30 fps source frame
    /// (so a 30 fps feed gives exactly every 10th frame at 3 fps, despite timestamp jitter).
    public static func isDue(_ t: Double, last: Double?, fps: Double) -> Bool {
        guard fps > 0, let last else { return true }
        return t - last >= 1 / fps - 1 / 60
    }
}
