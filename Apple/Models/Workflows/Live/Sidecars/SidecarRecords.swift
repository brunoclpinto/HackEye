//
//  SidecarRecords.swift
//  HackEye
//
//  One Codable type per line of `<name>.timings.jsonl` and `<name>.live.jsonl` (contract
//  `common/docs/device-parity.md` section 4). Field names are the contract's. Optional fields are left out of
//  the JSON when nil, except `chirp`, which is written as `null` like in the contract.
//  All `t` values are host time in seconds, the clock of `telemetry.jsonl`.
//

import Foundation

/// The spec identifiers written into the sidecars.
public nonisolated enum SidecarSpec {
  public static let timings = "hackeye-timings/1"
  public static let live = "hackeye-live/1"
  public static let resources = "hackeye-resources/1"
}

/// Position of a part in a recorded chain (same meaning as the telemetry header's `segment`).
public nonisolated struct SidecarSegment: Codable, Sendable, Equatable {
  public var session: String
  public var part: Int
  public var previous: String?

  public init(session: String, part: Int, previous: String? = nil) {
    self.session = session
    self.part = part
    self.previous = previous
  }
}

// MARK: - What the live workflow tells the recorder once

/// Identity of the live run, for the sidecar headers. Given by the live workflow in `beginLive(info:)`.
public nonisolated struct LiveSidecarInfo: Sendable, Equatable {
  public var configSha256: String
  public var labVersion: String
  /// `seg` / `depth` to their file and compute units.
  public var models: [String: TimingsHeader.ModelInfo]
  /// `free` for the free-running scheduler.
  public var scheduler: String
  /// Stage names in pipeline order.
  public var stages: [String]
  /// The `motion` lines are written for every Nth source frame (1 = every frame); nil leaves the key out.
  public var motionEvery: Int?
  /// HKA26.3: why the session runs on AVCapture instead of ARKit; nil when ARKit runs.
  public var arkitUnavailable: ARKitUnavailable?
  /// HKA26.3: the live pose of the session, `arkit` (ARKit backend) or `legacy` (AVCapture fallback).
  public var poseSource: String?
  /// HKA26.3 A0.7, for the resources header: `arkit` or `avcapture`, and whether LiDAR / ARKit `sceneDepth` run.
  public var backend: String?
  public var lidar: Bool?
  public var sceneDepth: Bool?

  public init(
    configSha256: String, labVersion: String, models: [String: TimingsHeader.ModelInfo] = [:],
    scheduler: String = "free", stages: [String] = [], motionEvery: Int? = nil,
    arkitUnavailable: ARKitUnavailable? = nil, poseSource: String? = nil,
    backend: String? = nil, lidar: Bool? = nil, sceneDepth: Bool? = nil
  ) {
    self.backend = backend
    self.lidar = lidar
    self.sceneDepth = sceneDepth
    self.arkitUnavailable = arkitUnavailable
    self.poseSource = poseSource
    self.configSha256 = configSha256
    self.labVersion = labVersion
    self.models = models
    self.scheduler = scheduler
    self.stages = stages
    self.motionEvery = motionEvery
  }
}

// MARK: - timings.jsonl

public nonisolated struct TimingsHeader: Codable, Sendable, Equatable {
  public struct ModelInfo: Codable, Sendable, Equatable {
    public var file: String
    public var computeUnits: String

    public init(file: String, computeUnits: String) {
      self.file = file
      self.computeUnits = computeUnits
    }
  }

  public var type = "header"
  public var spec = SidecarSpec.timings
  public var name: String
  /// Model identifier, for example `iPhone13,4`.
  public var device: String
  /// For example `27.2.1` (no `iOS ` prefix).
  public var os: String
  public var configSha256: String
  public var labVersion: String
  /// HKA26.3: `arkit` or `legacy`, the live pose of the session.
  public var poseSource: String?
  public var models: [String: ModelInfo]
  public var scheduler: String
  public var stages: [String]
  /// The `motion` lines cover every Nth source frame.
  public var every: Int?
  /// Which part of a chain this file belongs to.
  public var segment: SidecarSegment?
  /// HKA26.3: set when the session runs on AVCapture instead of ARKit.
  public var arkitUnavailable: ARKitUnavailable?

  public init(
    name: String, device: String, os: String, configSha256: String, labVersion: String,
    models: [String: ModelInfo], scheduler: String, stages: [String], every: Int? = nil,
    segment: SidecarSegment? = nil, arkitUnavailable: ARKitUnavailable? = nil, poseSource: String? = nil
  ) {
    self.poseSource = poseSource
    self.arkitUnavailable = arkitUnavailable
    self.name = name
    self.device = device
    self.os = os
    self.configSha256 = configSha256
    self.labVersion = labVersion
    self.models = models
    self.scheduler = scheduler
    self.stages = stages
    self.every = every
    self.segment = segment
  }
}

/// One processed (analysed) frame.
public nonisolated struct TimingsFrame: Codable, Sendable, Equatable {
  public var type = "frame"
  /// When processing finished.
  public var t: Double
  /// The camera timestamp of the frame. The recorder finds the part by it.
  public var frameT: Double
  /// 0-based index of the processed frame.
  public var i: Int
  /// Source frame index. The caller gives the index in its own count of frames; the recorder replaces it with
  /// the telemetry `frame.i` of the part's `.mov` when it can find the frame by `frameT`.
  public var src: Int
  /// Source frames skipped since the previous processed frame.
  public var droppedSince: Int
  public var queueMs: Double
  /// Milliseconds per stage (`seg`, `depth`, `motion`, `preprocess`, `audio` and the rule stages).
  public var stages: [String: Double]
  public var totalMs: Double
  /// `ProcessInfo.ThermalState` as `nominal`, `fair`, `serious` or `critical`.
  public var thermal: String
  /// HKA26.3: the frame came with the ARKit pose. Not written to the file: it only feeds the end line's `poseUsed`.
  public var usedARKitPose = false
  /// HKA26.3 A0.7: CPU milliseconds per stage (`CLOCK_THREAD_CPUTIME_ID` of the thread that ran it), same keys
  /// as `stages`. Wall minus CPU is time spent waiting (Neural Engine, GPU, locks).
  public var cpuMs: [String: Double]?
  /// HKA26.3 A0.7: `phys_footprint` when the frame finished.
  public var memFootprintMB: Double?
  /// HKA26.4 26.4.8: sub-timings inside a stage, wall and CPU milliseconds (`detection.planeFit`, `detection.lidarFit`,
  /// `detection.items`, `detection.geometry`, `detection.itemDepth`, `detection.rest`; `preprocess.side` = the side
  /// queue's work that overlaps the seg prediction). Kept apart from `stages` / `cpuMs`: those are what
  /// `run_metrics.py` sums, the parts of a stage are already in its entry (no double counting).
  public var subMs: [String: Double]?
  public var subCpuMs: [String: Double]?
  /// HKA26.4 26.4.8: the plane anchor was frozen when the detection stage began (then the plane fit does not run).
  public var anchorFrozen: Bool?
  /// HKA26.5 26.5.3: which sensor samples the frame's step saw (device-parity.md section 4.5).
  public var sensorCut: TimingsSensorCut?

  private enum CodingKeys: String, CodingKey {
    case type, t, frameT, i, src, droppedSince, queueMs, stages, totalMs, thermal, cpuMs, memFootprintMB
    case subMs, subCpuMs, anchorFrozen, sensorCut
  }

  public init(
    t: Double, frameT: Double, i: Int, src: Int, droppedSince: Int, queueMs: Double,
    stages: [String: Double], totalMs: Double, thermal: String, usedARKitPose: Bool = false,
    cpuMs: [String: Double]? = nil, memFootprintMB: Double? = nil,
    subMs: [String: Double]? = nil, subCpuMs: [String: Double]? = nil, anchorFrozen: Bool? = nil,
    sensorCut: TimingsSensorCut? = nil
  ) {
    self.sensorCut = sensorCut
    self.subMs = subMs
    self.subCpuMs = subCpuMs
    self.anchorFrozen = anchorFrozen
    self.cpuMs = cpuMs
    self.memFootprintMB = memFootprintMB
    self.usedARKitPose = usedARKitPose
    self.t = t
    self.frameT = frameT
    self.i = i
    self.src = src
    self.droppedSince = droppedSince
    self.queueMs = queueMs
    self.stages = stages
    self.totalMs = totalMs
    self.thermal = thermal
  }
}

/// HKA26.5 26.5.3: the sensor bounds of one analysed frame, host seconds (the telemetry's clock; the Lab converts with
/// `firstFrameHostT`). A key is left out when it has no value.
public nonisolated struct TimingsSensorCut: Codable, Sendable, Equatable {
  /// The newest IMU / GPS sample the run-anchored series (`EgoIncremental.ingest`) had taken in after the step.
  public var imu: Double?
  public var gps: Double?
  /// The newest ARKit pose the run's pose track held when the step began.
  public var ar: Double?
  /// The newest IMU sample of the sensors snapshot handed to the step (the first frame's setup, the 30 s rebuild).
  public var snap: Double?
  /// "incremental" | "rebuild" | "none": the ego series the step used (`LiveRunner.lastEgoMode`).
  public var egoMode: String?

  public init(imu: Double? = nil, gps: Double? = nil, ar: Double? = nil, snap: Double? = nil, egoMode: String? = nil) {
    self.imu = imu; self.gps = gps; self.ar = ar; self.snap = snap; self.egoMode = egoMode
  }
}

/// HKA26.5 26.5.3: the `runner` line, once per runner (the first frame of a run, after its step): the inputs the run was
/// set up with. Times are host seconds. `lens`, `imuStartT` and `gpsStartT` are written as null when absent.
public nonisolated struct TimingsRunner: Codable, Sendable, Equatable {
  public struct LensK: Codable, Sendable, Equatable {
    public var hfovDeg: Double
    public var fx: Double, fy: Double, cx: Double, cy: Double, w: Double, h: Double
    public init(hfovDeg: Double, fx: Double, fy: Double, cx: Double, cy: Double, w: Double, h: Double) {
      self.hfovDeg = hfovDeg; self.fx = fx; self.fy = fy; self.cx = cx; self.cy = cy; self.w = w; self.h = h
    }
  }
  public struct Switches: Codable, Sendable, Equatable {
    public var arkitWalking: Bool
    public var arkitPanning: Bool
    public var planeFitWithLidar: Bool
    public init(arkitWalking: Bool, arkitPanning: Bool, planeFitWithLidar: Bool) {
      self.arkitWalking = arkitWalking; self.arkitPanning = arkitPanning; self.planeFitWithLidar = planeFitWithLidar
    }
  }
  public var type = "runner"
  /// When the line was made.
  public var t: Double
  /// The camera timestamp of the run's first analysed frame.
  public var frameT: Double
  /// Its source frame index (replaced by the part's telemetry index, as `TimingsFrame.src`).
  public var src: Int
  /// The run's generation (a new run at each orientation change).
  public var gen: Int
  /// The run's lens (`settings.lens`: the median per-frame K on the grid, with the run's hfov), or null.
  public var lens: LensK?
  /// The host times of the frames whose K entered that median.
  public var lensFrames: [Double]
  /// The host time of the oldest IMU / GPS sample the live sensors held when the run was set up, or null.
  public var imuStartT: Double?
  public var gpsStartT: Double?
  /// The run-anchored incremental series run (`EgoIncremental` valid after setup).
  public var incremental: Bool
  public var switches: Switches
  /// "arkit" | "legacy".
  public var poseEffective: String

  private enum CodingKeys: String, CodingKey {
    case type, t, frameT, src, gen, lens, lensFrames, imuStartT, gpsStartT, incremental, switches, poseEffective
  }

  public init(t: Double, frameT: Double, src: Int, gen: Int, lens: LensK?, lensFrames: [Double], imuStartT: Double?,
              gpsStartT: Double?, incremental: Bool, switches: Switches, poseEffective: String) {
    self.t = t; self.frameT = frameT; self.src = src; self.gen = gen; self.lens = lens; self.lensFrames = lensFrames
    self.imuStartT = imuStartT; self.gpsStartT = gpsStartT; self.incremental = incremental; self.switches = switches
    self.poseEffective = poseEffective
  }

  public func encode(to encoder: Encoder) throws {
    var c = encoder.container(keyedBy: CodingKeys.self)
    try c.encode(type, forKey: .type)
    try c.encode(t, forKey: .t)
    try c.encode(frameT, forKey: .frameT)
    try c.encode(src, forKey: .src)
    try c.encode(gen, forKey: .gen)
    try c.encode(lens, forKey: .lens)  // null when absent
    try c.encode(lensFrames, forKey: .lensFrames)
    try c.encode(imuStartT, forKey: .imuStartT)
    try c.encode(gpsStartT, forKey: .gpsStartT)
    try c.encode(incremental, forKey: .incremental)
    try c.encode(switches, forKey: .switches)
    try c.encode(poseEffective, forKey: .poseEffective)
  }
}

/// The per-source-frame motion step.
public nonisolated struct TimingsMotion: Codable, Sendable, Equatable {
  public var type = "motion"
  public var t: Double
  public var frameT: Double
  /// As in `TimingsFrame.src`.
  public var src: Int
  public var ms: Double

  public init(t: Double, frameT: Double, src: Int, ms: Double) {
    self.t = t
    self.frameT = frameT
    self.src = src
    self.ms = ms
  }
}

public nonisolated struct TimingsEnd: Codable, Sendable, Equatable {
  public var type = "end"
  public var t: Double
  /// Processed frames.
  public var frames: Int
  /// Source frames of the part (the `.mov`'s frame count).
  public var sourceFrames: Int
  /// `sourceFrames - frames`, not below 0.
  public var dropped: Int
  /// `(frames - 1) / (last frame t - first frame t)`; 0 with fewer than two frames.
  public var fps: Double
  public var stagesP50: [String: Double]
  public var stagesP90: [String: Double]
  public var totalP50: Double
  public var totalP90: Double
  /// HKA26.3: the processed frames that had the ARKit pose and those that had not (the session dropped to the
  /// legacy pose); the two add up to `frames`.
  public var poseUsed: PoseUsed

  public struct PoseUsed: Codable, Sendable, Equatable {
    public var arkit: Int
    public var legacy: Int

    public init(arkit: Int, legacy: Int) {
      self.arkit = arkit
      self.legacy = legacy
    }
  }

  public init(
    t: Double, frames: Int, sourceFrames: Int, dropped: Int, fps: Double,
    stagesP50: [String: Double], stagesP90: [String: Double], totalP50: Double, totalP90: Double,
    poseUsed: PoseUsed = PoseUsed(arkit: 0, legacy: 0)
  ) {
    self.poseUsed = poseUsed
    self.t = t
    self.frames = frames
    self.sourceFrames = sourceFrames
    self.dropped = dropped
    self.fps = fps
    self.stagesP50 = stagesP50
    self.stagesP90 = stagesP90
    self.totalP50 = totalP50
    self.totalP90 = totalP90
  }
}

// MARK: - live.jsonl

public nonisolated struct LiveHeader: Codable, Sendable, Equatable {
  public var type = "header"
  public var spec = SidecarSpec.live
  public var name: String
  public var configSha256: String
  public var labVersion: String
  /// HKA26.3: `arkit` or `legacy`, the live pose of the session.
  public var poseSource: String?
  public var segment: SidecarSegment?
  /// HKA26.3: set when the session runs on AVCapture instead of ARKit.
  public var arkitUnavailable: ARKitUnavailable?

  public init(
    name: String, configSha256: String, labVersion: String, segment: SidecarSegment? = nil,
    arkitUnavailable: ARKitUnavailable? = nil, poseSource: String? = nil
  ) {
    self.poseSource = poseSource
    self.arkitUnavailable = arkitUnavailable
    self.name = name
    self.configSha256 = configSha256
    self.labVersion = labVersion
    self.segment = segment
  }
}

/// The Lab's `events.json` items (`RnD/lab/CONTRACTS.md` section 7.15) plus the contract's additions
/// (`frameT`, `spokenT` / `playedT`, `skipped`). `urgency` is the Lab's string (`none`, `danger`, `final`).
public nonisolated struct LiveSpeech: Codable, Sendable, Equatable {
  public var type = "speech"
  public var t: Double
  public var frameT: Double
  public var role: String
  public var text: String
  public var trackId: Int?
  public var urgency: String?
  public var clock: Int?
  public var clockText: String?
  public var pan: Double?
  /// When the speech actually started.
  public var spokenT: Double?
  /// True when the audio layer dropped the utterance (still busy); `skipReason` says why.
  public var skipped: Bool?
  public var skipReason: String?

  public init(
    t: Double, frameT: Double, role: String, text: String, trackId: Int? = nil, urgency: String? = nil,
    clock: Int? = nil, clockText: String? = nil, pan: Double? = nil, spokenT: Double? = nil,
    skipped: Bool? = nil, skipReason: String? = nil
  ) {
    self.t = t
    self.frameT = frameT
    self.role = role
    self.text = text
    self.trackId = trackId
    self.urgency = urgency
    self.clock = clock
    self.clockText = clockText
    self.pan = pan
    self.spokenT = spokenT
    self.skipped = skipped
    self.skipReason = skipReason
  }
}

public nonisolated struct LiveTone: Codable, Sendable, Equatable {
  public struct Chirp: Codable, Sendable, Equatable {
    public var count: Int
    public var gapSeconds: Double
    public var attackSeconds: Double

    public init(count: Int, gapSeconds: Double, attackSeconds: Double) {
      self.count = count
      self.gapSeconds = gapSeconds
      self.attackSeconds = attackSeconds
    }
  }

  public var type = "tone"
  public var t: Double
  public var frameT: Double
  public var kind: String
  public var role: String?
  public var trackId: Int?
  public var urgency: String?
  public var frequencyHz: Double
  public var durationSeconds: Double
  public var gain: Double?
  /// Written as `null` when absent.
  public var chirp: Chirp?
  public var pan: Double?
  /// When the tone actually started.
  public var playedT: Double?
  public var skipped: Bool?
  public var skipReason: String?

  public init(
    t: Double, frameT: Double, kind: String, role: String? = nil, trackId: Int? = nil, urgency: String? = nil,
    frequencyHz: Double, durationSeconds: Double, gain: Double? = nil, chirp: Chirp? = nil, pan: Double? = nil,
    playedT: Double? = nil, skipped: Bool? = nil, skipReason: String? = nil
  ) {
    self.t = t
    self.frameT = frameT
    self.kind = kind
    self.role = role
    self.trackId = trackId
    self.urgency = urgency
    self.frequencyHz = frequencyHz
    self.durationSeconds = durationSeconds
    self.gain = gain
    self.chirp = chirp
    self.pan = pan
    self.playedT = playedT
    self.skipped = skipped
    self.skipReason = skipReason
  }

  private enum CodingKeys: String, CodingKey {
    case type, t, frameT, kind, role, trackId, urgency, frequencyHz, durationSeconds, gain, chirp, pan
    case playedT, skipped, skipReason
  }

  public func encode(to encoder: Encoder) throws {
    var container = encoder.container(keyedBy: CodingKeys.self)
    try container.encode(type, forKey: .type)
    try container.encode(t, forKey: .t)
    try container.encode(frameT, forKey: .frameT)
    try container.encode(kind, forKey: .kind)
    try container.encodeIfPresent(role, forKey: .role)
    try container.encodeIfPresent(trackId, forKey: .trackId)
    try container.encodeIfPresent(urgency, forKey: .urgency)
    try container.encode(frequencyHz, forKey: .frequencyHz)
    try container.encode(durationSeconds, forKey: .durationSeconds)
    try container.encodeIfPresent(gain, forKey: .gain)
    try container.encode(chirp, forKey: .chirp)
    try container.encodeIfPresent(pan, forKey: .pan)
    try container.encodeIfPresent(playedT, forKey: .playedT)
    try container.encodeIfPresent(skipped, forKey: .skipped)
    try container.encodeIfPresent(skipReason, forKey: .skipReason)
  }
}

/// One beeps episode: what the review panel and the timeline show.
public nonisolated struct LiveBeeps: Codable, Sendable, Equatable {
  public var type = "beeps"
  public var t: Double
  public var tEnd: Double
  public var kind: String
  public var role: String?
  public var trackId: Int?
  public var label: String?
  public var clock: Int?
  public var minSteps: Double?
  public var urgency: String?
  public var text: String

  public init(
    t: Double, tEnd: Double, kind: String, role: String? = nil, trackId: Int? = nil, label: String? = nil,
    clock: Int? = nil, minSteps: Double? = nil, urgency: String? = nil, text: String
  ) {
    self.t = t
    self.tEnd = tEnd
    self.kind = kind
    self.role = role
    self.trackId = trackId
    self.label = label
    self.clock = clock
    self.minSteps = minSteps
    self.urgency = urgency
    self.text = text
  }
}

public nonisolated struct LiveEnd: Codable, Sendable, Equatable {
  public var type = "end"
  public var t: Double
  public var speech: Int
  public var tones: Int
  public var beeps: Int

  public init(t: Double, speech: Int, tones: Int, beeps: Int) {
    self.t = t
    self.speech = speech
    self.tones = tones
    self.beeps = beeps
  }
}

/// One line of the live sidecar between header and end.
public nonisolated enum LiveEvent: Sendable, Equatable {
  case speech(LiveSpeech)
  case tone(LiveTone)
  case beeps(LiveBeeps)

  /// Time used to route the line to a part and to order it.
  public var t: Double {
    switch self {
      case .speech(let e): return e.t
      case .tone(let e): return e.t
      case .beeps(let e): return e.t
    }
  }
}
