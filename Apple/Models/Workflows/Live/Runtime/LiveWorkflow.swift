//
//  LiveWorkflow.swift
//  HackEye
//
//  HKA26.2 X8: the Lab default run live on the camera feed, audio out (a `FeedWorkflow` in `FeedWorkflowHub`).
//  * Free-running scheduler: every source frame goes through the motion step (its own queue, in order); then the
//    frame is offered to the analysis queue. When that queue is busy the offered frame replaces the waiting one (the
//    latest frame wins) and the replaced one counts as dropped.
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
        var droppedSince = 0
        /// Running totals for the resources sampler.
        var analysedTotal = 0
        var droppedTotal = 0
        var srcCount = 0
        var stopped = false
    }

    // Motion-queue state.
    private var motionTrack: MotionTrack?
    /// The run's ARKit poses (ARKit frames only): the heading / speed source of the stages (`ARPoseTrack`).
    private var arPose: ARPoseTrack?
    private var motionFront = LiveFrontEnd()
    private var motion = MotionInput(t: [], dx: [], dy: [], resid: [], foe: [])
    private let motionLock = NSLock()
    private var orientation: VideoOrientation = .landscapeLeft
    private var t0: Double?
    private var generation = 0

    // Analysis-queue state.
    private let front = LiveFrontEnd()
    private var runner: LiveRunner?
    private var runGeneration = -1
    /// The video-clock origin of the current run (analysis queue).
    private var runT0: Double?
    private var analysed = 0
    private var hkmCameraT: Double = -.infinity
    private var speechLines: [(SpeechQueue.Entry, LiveSpeech)] = []
    private var beepsSent: Set<String> = []
    private var lastFrameT = 0.0

    public init(sink: (any LiveRecordingSink)?, capture: CaptureSettings = .current()) {
        self.sink = sink
        self.capture = capture
    }

    // MARK: - FeedWorkflow

    public func start(camera: CameraCaptureInfo) async throws {
        guard camera.source == .iphone else { throw CocoaError(.featureUnsupported) }
        let loadStart = HostClock.now()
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
            scheduler: "free",
            stages: ["seg", "depth", "motion", "preprocess"] + LiveRunner.liveStages.map(\.name) + ["audio"],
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
        let src = state.withLock { s -> Int? in
            guard s.running else { return nil }
            s.srcCount += 1
            return s.srcCount - 1
        }
        guard let src else { return }
        motionQueue.async { [self] in motionStep(frame, src: src) }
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
            motionLock.withLock { motion = MotionInput(t: [], dx: [], dy: [], resid: [], foe: []) }
        }
        guard let t0, let track = motionTrack else { return }
        if let a = frame.arkit { arPose?.add(t: frame.hostTime - t0, T: a.T, normal: a.tracking == "normal") }
        let start = ContinuousClock.now, cpuStart = ProcessResources.threadCPUMs()
        let angle = Int(orientation.rotationAngle)
        if let gray = motionFront.motionGray(pb, angle: angle, w: track.width, h: track.height) {
            let s = track.push(gray: gray, t: frame.hostTime - t0)
            motionLock.withLock {
                motion.t.append(s.t); motion.dx.append(Double(s.dx)); motion.dy.append(Double(s.dy))
                motion.resid.append(Double(s.resid)); motion.foe.append(Double(s.foe))
                // keep the samples the refresh reads
                if let k = motion.t.firstIndex(where: { $0 >= s.t - LiveRunner.seriesWindowS - 10 }), k > 0 {
                    motion = LiveRunner.crop(motion, from: motion.t[k])
                }
            }
        }
        let ms = Self.ms(ContinuousClock.now - start)
        let cost = MotionCost(ms: ms, cpuMs: ProcessResources.threadCPUMs() - cpuStart)
        sink?.timings(motion: TimingsMotion(t: HostClock.now(), frameT: frame.hostTime, src: src, ms: ms))
        offer(frame, src: src, motion: cost)
    }

    /// The free-running scheduler: run now if idle, else replace the waiting frame.
    private func offer(_ frame: CameraFrame, src: Int, motion cost: MotionCost) {
        let go = state.withLock { s -> Bool in
            guard s.running else { return false }
            if s.busy {
                if s.waiting != nil { s.droppedSince += 1; s.droppedTotal += 1 }
                s.waiting = (frame, src, cost)
                return false
            }
            s.busy = true
            return true
        }
        guard go else { return }
        let gen = generation, o = orientation, t0 = t0 ?? frame.hostTime
        let mo = motionLock.withLock { motion }
        let ap = arPose
        let queued = HostClock.now()
        analysisQueue.async { [self] in
            analyse(frame, src: src, generation: gen, orientation: o, t0: t0, arPose: ap, motion: mo, queuedAt: queued,
                    motionCost: cost)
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

    private func analyse(_ frame: CameraFrame, src: Int, generation gen: Int, orientation o: VideoOrientation, t0: Double,
                         arPose: ARPoseTrack?,
                         motion mo: MotionInput, queuedAt: Double, motionCost: MotionCost) {
        guard let m = models, let pb = CMSampleBufferGetImageBuffer(frame.sampleBuffer) else { return }
        let begin = HostClock.now()
        let clock = ContinuousClock()
        var stageMs: [(String, Double)] = []
        var cpuMs: [(String, Double)] = []
        guard frame.hostTime >= t0 else { return }  // re-offered from a run that ended
        if gen != runGeneration { endRun(); startRun(gen, t0: t0) }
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
        let sens = sensors.sensors(t0: t0, orientation: o, videoW: videoW, videoH: videoH)
        var prep = Self.ms(clock.now - p0)
        prepCpu += ProcessResources.threadCPUMs() - c0
        let t = frame.hostTime - t0
        guard LiveRunner.ready(motion: mo, sensors: sens) || runner?.state != nil else {
            Self.note("warming up: motion \(mo.t.count), imu \(sensors.imuCount)")
            return
        }
        // seg: the camera frame letterboxed into the model's input in one hardware pass
        p0 = clock.now; c0 = ProcessResources.threadCPUMs()
        let segSize = videoW >= videoH ? m.config.inference.seg.inputLandscape : m.config.inference.seg.inputPortrait
        guard let segIn = front.segInput(pb, angle: angle, dstW: segSize.w, dstH: segSize.h) else {
            Self.note("front end failed (seg input)"); return
        }
        let gridImg: ImageU8
        let rawSeg: MLMultiArray
        do { (gridImg, rawSeg) = try m.seg.gridAndLogits(canvas: segIn.canvas, meta: segIn.meta) } catch { Self.note("seg failed: \(error)"); return }
        let grid = ClassGrid(width: gridImg.width, height: gridImg.height, data: gridImg.data)
        stageMs.append(("seg", Self.ms(clock.now - p0)))
        cpuMs.append(("seg", ProcessResources.threadCPUMs() - c0))
        // depth with the camera inputs of this frame
        p0 = clock.now; c0 = ProcessResources.threadCPUMs()
        let cond = m.config.inference.depth.cond
        let hfov = Self.hfov(sens, fallback: 68.3)
        let camera = HkmCamera(
            config: m.config, srcW: videoW,
            heightM: HkmCamera.mobileHeight(cond, userHeightM: capture.userHeightM, cameraLocation: capture.location.rawValue)
                ?? cond.heightRefM,
            hfovDeg: hfov, frameT: sens?.vector("frame_t"),
            frameK: sens?["frame_K"].map { a in (0..<a.shape[0]).map { Array(a.data[($0 * 4)..<($0 * 4 + 4)]) } },
            lens: Self.lensFK(sens), gravT: sens?.vector("grav_t"),
            grav: sens?["grav"].map { a in (0..<a.shape[0]).map { Array(a.data[($0 * 3)..<($0 * 3 + 3)]) } })
        let dSize = HkmDepth.inputSize(m.config.inference.depth, width: videoW, height: videoH)
        let depth = front.depthInput(pb, angle: angle, w: dSize.w, h: dSize.h).flatMap { input in
            (try? m.depth.depth(input: input, srcW: videoW, srcH: videoH, camera: camera.at(t)))?.stored.map(Float.init)
        }
        stageMs.append(("depth", Self.ms(clock.now - p0)))
        cpuMs.append(("depth", ProcessResources.threadCPUMs() - c0))
        // LiDAR on the depth grid
        p0 = clock.now; c0 = ProcessResources.threadCPUMs()
        var lidar: [Float]?
        if let d = frame.depth {
            let rec = d.depthData.flatMap { DepthMapRotation.uprightRecord(from: $0, t: d.hostTime, videoT: frame.hostTime, orientation: o) }
                ?? d.arkit.flatMap { DepthMapRotation.uprightRecord(arkit: $0, t: d.hostTime, videoT: frame.hostTime, orientation: o) }
            if let rec {
                let g = m.config.inference.depth.grid
                lidar = LiveFrontEnd.lidarGrid(bits: rec.depthBits, width: rec.w, height: rec.h, gridW: g.w, gridH: g.h)
            }
        }
        prep += Self.ms(clock.now - p0)
        prepCpu += ProcessResources.threadCPUMs() - c0
        // the stages
        if runner == nil {
            runner = makeRunner(m, sens: sens, hfov: hfov, grid: grid, lidar: frame.depth != nil)
            runner?.arPose = arPose
            if arPose != nil { print("[Live] pose: ARKit heading and speed") }
        }
        guard let runner else { return }
        let capture = sink?.stageCapture()
        let out = runner.step(LiveRunner.Frame(t: t, grid: grid, depth: depth, lidar: lidar), motion: mo, sensors: sens,
                              afterStage: capture.map { c in { st, s, f in c.after(st, s, f) } })
        for (name, v) in out.stageMs {
            if name == "preprocess" { prep += v } else { stageMs.append((name, v)) }
        }
        for (name, v) in out.stageCpuMs {
            if name == "preprocess" { prepCpu += v } else { cpuMs.append((name, v)) }
        }
        stageMs.append(("preprocess", prep))
        cpuMs.append(("preprocess", prepCpu))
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
            cpuMs: cpuDict, memFootprintMB: ProcessResources.footprintMB()))
        if let capture {
            sink?.stages(frame: StageSnapshot(
                i: analysed, src: src, frameT: frame.hostTime, t: end, videoT: t, stages: capture.stages, seg: grid, depth: depth,
                segRaw: RawSegOutput(rawSeg)))
        }
        analysed += 1
        report(dict, total: (end - begin) * 1000, dropped: dropped, speech: out.speech.count, tones: out.tones.count, t: t)
        lastFrameT = t
    }

    private func startRun(_ gen: Int, t0: Double) {
        runGeneration = gen
        runT0 = t0
        runner = nil
        beepsSent = []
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
        return LiveRunner(base: base)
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
        guard let s = r.state else { return }
        let tones = s.config["tones"]
        let gap = tones["episodeGapSeconds"].double ?? 1.5
        let (_, episodes) = Tones.toneEvents(s.frameCollision, s.times, tones, s.frameProximity, s.cwMarks,
                                            Tones.resolveSounds(tones, s.sounds).kinds)
        for e in episodes {
            let j = e.json
            guard let t = j["t"].double, let tEnd = j["tEnd"].double, final || tEnd < now - gap - 1.0 else { continue }
            let key = "\(t)|\(j["kind"].string ?? "")|\(j["trackId"].int ?? -1)"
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
