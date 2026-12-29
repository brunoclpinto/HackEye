//
//  ResourcesSidecar.swift
//  HackEye
//
//  HKA26.3 A0.7: `<name>.resources.jsonl` (spec `hackeye-resources/1`, `common/docs/device-parity.md` section 4.3).
//  `ResourceSampler` takes one sample a second on its own low-priority queue while a live session runs;
//  `ResourcesWriter` puts the samples into the file through a bounded buffer on a background serial queue, so
//  neither the analysis nor the capture path ever waits for the disk.
//

import Foundation
internal import UIKit
import os

// MARK: - Records

public nonisolated struct ResourcesBattery: Codable, Sendable, Equatable {
  /// 0...1.
  public var level: Double
  /// `unplugged`, `charging`, `full` or `unknown`.
  public var state: String
  public var lowPowerMode: Bool

  public init(level: Double, state: String, lowPowerMode: Bool) {
    self.level = level
    self.state = state
    self.lowPowerMode = lowPowerMode
  }
}

public nonisolated struct ResourcesHeader: Codable, Sendable, Equatable {
  public var type = "header"
  public var spec = SidecarSpec.resources
  public var name: String
  public var device: String
  public var os: String
  public var appVersion: String
  public var labVersion: String
  /// `arkit` or `avcapture` (A0.6).
  public var backend: String?
  public var lidar: Bool?
  public var sceneDepth: Bool?
  /// At the start of the part; absent when the level is unknown (simulator).
  public var battery: ResourcesBattery?
  public var segment: SidecarSegment?

  public init(
    name: String, device: String, os: String, appVersion: String, labVersion: String, backend: String? = nil,
    lidar: Bool? = nil, sceneDepth: Bool? = nil, battery: ResourcesBattery? = nil, segment: SidecarSegment? = nil
  ) {
    self.name = name
    self.device = device
    self.os = os
    self.appVersion = appVersion
    self.labVersion = labVersion
    self.backend = backend
    self.lidar = lidar
    self.sceneDepth = sceneDepth
    self.battery = battery
    self.segment = segment
  }
}

public nonisolated struct ResourcesSample: Codable, Sendable, Equatable {
  public var type = "sample"
  public var t: Double
  public var memFootprintMB: Double
  public var memAvailableMB: Double
  /// Whole process, 100 = all cores busy.
  public var cpuPct: Double
  /// Threads the app names itself (`hackeye.*`) by name, and `other` for the rest. Same unit as `cpuPct`.
  public var cpuPctNamed: [String: Double]
  public var thermal: String
  public var battery: ResourcesBattery?
  public var brightness: Double?
  /// Analysed frames in the last interval, per second.
  public var fps: Double
  /// Source frames dropped in the last interval.
  public var droppedSource: Int

  public init(
    t: Double, memFootprintMB: Double, memAvailableMB: Double, cpuPct: Double, cpuPctNamed: [String: Double],
    thermal: String, battery: ResourcesBattery?, brightness: Double?, fps: Double, droppedSource: Int
  ) {
    self.t = t
    self.memFootprintMB = memFootprintMB
    self.memAvailableMB = memAvailableMB
    self.cpuPct = cpuPct
    self.cpuPctNamed = cpuPctNamed
    self.thermal = thermal
    self.battery = battery
    self.brightness = brightness
    self.fps = fps
    self.droppedSource = droppedSource
  }
}

public nonisolated struct ResourcesEnd: Codable, Sendable, Equatable {
  public struct Stat: Codable, Sendable, Equatable {
    public var p50: Double
    public var p90: Double
    public var max: Double
  }
  public struct BatterySummary: Codable, Sendable, Equatable {
    public var levelStart: Double
    public var levelEnd: Double
    /// The smallest level change seen between two samples (the level moves in coarse steps); nil with none.
    public var smallestStep: Double?
  }
  public var type = "end"
  public var t: Double
  public var duration: Double
  /// Samples offered to the writer (written + dropped).
  public var samples: Int
  /// Samples the bounded buffer dropped because the sink was behind.
  public var dropped: Int
  public var mem: Stat
  public var cpu: Stat
  public var battery: BatterySummary?
  /// First `t` at which the thermal state was `fair` / `serious` / `critical` (key absent when never reached).
  public var thermalFirstT: [String: Double]
}

/// What the writer's sink receives, in file order.
public nonisolated enum ResourcesLine: Sendable {
  case header(ResourcesHeader)
  case sample(ResourcesSample)
  case end(ResourcesEnd)
}

// MARK: - Writer

/// Never blocks the caller: a sample goes to a serial background queue and, when `capacity` samples are
/// already waiting, it is dropped and counted (the count is in the `end` line). The `end` line carries the
/// summary of every sample offered, dropped ones included.
public nonisolated final class ResourcesWriter: @unchecked Sendable {
  private let queue = DispatchQueue(label: "hackeye.resources.writer", qos: .utility)
  private let capacity: Int
  private let sink: @Sendable (ResourcesLine) -> Void
  private let close: @Sendable () -> Void
  private let lock = NSLock()

  // Guarded by `lock`.
  private var pending = 0
  private var dropped = 0
  private var finished = false
  private var samples: [ResourcesSample] = []
  private var firstT: Double?
  private var thermalFirst: [String: Double] = [:]
  private var batteryStart: Double?
  private var batteryLast: Double?
  private var smallestStep: Double?

  /// The file writer: lines go to `<name>.resources.jsonl`.
  public convenience init(url: URL, capacity: Int = 32) throws {
    let file = try JSONLineFile(url: url)
    self.init(
      capacity: capacity,
      sink: { line in
        switch line {
          case .header(let h): file.write(h)
          case .sample(let s): file.write(s)
          case .end(let e): file.write(e)
        }
      },
      close: { file.close() })
  }

  /// A writer with its own sink (tests).
  public init(capacity: Int, sink: @escaping @Sendable (ResourcesLine) -> Void, close: @escaping @Sendable () -> Void) {
    self.capacity = max(1, capacity)
    self.sink = sink
    self.close = close
  }

  public func writeHeader(_ header: ResourcesHeader) {
    lock.withLock {
      firstT = nil
      batteryStart = header.battery?.level
      batteryLast = header.battery?.level
    }
    queue.async { [sink] in sink(.header(header)) }
  }

  /// Returns at once. False when the sample was dropped.
  @discardableResult
  public func append(_ sample: ResourcesSample) -> Bool {
    let accepted = lock.withLock { () -> Bool? in
      guard !finished else { return nil }
      samples.append(sample)
      if firstT == nil { firstT = sample.t }
      if sample.thermal != "nominal", thermalFirst[sample.thermal] == nil { thermalFirst[sample.thermal] = sample.t }
      if let level = sample.battery?.level {
        if batteryStart == nil { batteryStart = level }
        if let last = batteryLast, level != last {
          let step = abs(level - last)
          smallestStep = Swift.min(smallestStep ?? step, step)
        }
        batteryLast = level
      }
      if pending >= capacity {
        dropped += 1
        return false
      }
      pending += 1
      return true
    }
    guard let accepted else { return false }
    guard accepted else { return false }
    queue.async { [sink, self] in
      sink(.sample(sample))
      lock.withLock { pending -= 1 }
    }
    return true
  }

  /// Samples dropped so far.
  public var droppedCount: Int { lock.withLock { dropped } }

  /// Queues the end line and closes the sink after everything queued before it. Returns at once.
  public func finish(t: Double) {
    let end: ResourcesEnd? = lock.withLock {
      guard !finished else { return nil }
      finished = true
      let mem = samples.map(\.memFootprintMB)
      let cpu = samples.map(\.cpuPct)
      func stat(_ v: [Double]) -> ResourcesEnd.Stat {
        .init(p50: TimingsWriter.percentile(v, 50), p90: TimingsWriter.percentile(v, 90), max: v.max() ?? 0)
      }
      var battery: ResourcesEnd.BatterySummary?
      if let start = batteryStart, let last = batteryLast {
        battery = .init(levelStart: start, levelEnd: last, smallestStep: smallestStep)
      }
      return ResourcesEnd(
        t: t, duration: firstT.map { Swift.max(0, t - $0) } ?? 0, samples: samples.count, dropped: dropped,
        mem: stat(mem), cpu: stat(cpu), battery: battery, thermalFirstT: thermalFirst)
    }
    guard let end else { return }
    queue.async { [sink, close] in
      sink(.end(end))
      close()
    }
  }
}

// MARK: - Device status (battery, brightness)

/// Battery and brightness are UIKit and main-thread: the sampler asks the main actor for them each tick and
/// reads the last answer, so it never waits for the main thread.
public nonisolated enum DeviceStatus {
  private struct Cache {
    var battery: ResourcesBattery?
    var brightness: Double?
  }
  private static let cache = OSAllocatedUnfairLock(initialState: Cache())
  private static let monitoringWas = OSAllocatedUnfairLock<Bool?>(initialState: nil)

  public static var latestBattery: ResourcesBattery? { cache.withLock { $0.battery } }
  public static var latestBrightness: Double? { cache.withLock { $0.brightness } }

  /// Turns battery monitoring on (the previous setting is restored by `endMonitoring`) and reads the status.
  @MainActor public static func beginMonitoring() {
    if monitoringWas.withLock({ $0 }) == nil {
      monitoringWas.withLock { $0 = UIDevice.current.isBatteryMonitoringEnabled }
    }
    UIDevice.current.isBatteryMonitoringEnabled = true
    refresh()
  }

  @MainActor public static func endMonitoring() {
    if let was = monitoringWas.withLock({ v -> Bool? in let w = v; v = nil; return w }) {
      UIDevice.current.isBatteryMonitoringEnabled = was
    }
  }

  @MainActor public static func refresh() {
    let device = UIDevice.current
    var battery: ResourcesBattery?
    if device.isBatteryMonitoringEnabled, device.batteryLevel >= 0 {
      let state: String
      switch device.batteryState {
        case .unplugged: state = "unplugged"
        case .charging: state = "charging"
        case .full: state = "full"
        default: state = "unknown"
      }
      battery = ResourcesBattery(
        level: Double(device.batteryLevel), state: state, lowPowerMode: ProcessInfo.processInfo.isLowPowerModeEnabled)
    }
    let scene = UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first
    let brightness = scene.map { Double($0.screen.brightness) }
    cache.withLock { $0 = Cache(battery: battery, brightness: brightness) }
  }
}

// MARK: - Sampler

/// One sample per `interval` on a utility queue, from `start` to `stop`.
public nonisolated final class ResourceSampler: @unchecked Sendable {
  private let queue = DispatchQueue(label: "hackeye.resources.sampler", qos: .utility)
  private let interval: Double
  private let counters: @Sendable () -> (analysed: Int, dropped: Int)
  private let emit: @Sendable (ResourcesSample) -> Void
  private var timer: DispatchSourceTimer?

  // Sampler-queue state.
  private var lastCPU: ProcessResources.CPUSnapshot?
  private var lastCounters = (analysed: 0, dropped: 0)

  /// `counters` gives the running totals of analysed frames and dropped source frames.
  public init(
    interval: Double = 1, counters: @escaping @Sendable () -> (analysed: Int, dropped: Int),
    emit: @escaping @Sendable (ResourcesSample) -> Void
  ) {
    self.interval = interval
    self.counters = counters
    self.emit = emit
  }

  public func start() async {
    await MainActor.run { DeviceStatus.beginMonitoring() }
    queue.sync {
      guard timer == nil else { return }
      lastCPU = ProcessResources.cpuSnapshot()
      lastCounters = counters()
      let timer = DispatchSource.makeTimerSource(queue: queue)
      timer.schedule(deadline: .now() + interval, repeating: interval, leeway: .milliseconds(20))
      timer.setEventHandler { [weak self] in self?.tick() }
      self.timer = timer
      timer.resume()
    }
  }

  public func stop() async {
    queue.sync {
      timer?.cancel()
      timer = nil
    }
    await MainActor.run { DeviceStatus.endMonitoring() }
  }

  private func tick() {
    let now = ProcessResources.cpuSnapshot()
    let c = counters()
    var cpu = 0.0
    var named: [String: Double] = ["other": 0]
    if let last = lastCPU {
      (cpu, named) = ProcessResources.cpuPercent(from: last, to: now)
    }
    let dt = lastCPU.map { now.wall - $0.wall } ?? interval
    let fps = Double(max(0, c.analysed - lastCounters.analysed)) / max(dt, 1e-6)
    let dropped = max(0, c.dropped - lastCounters.dropped)
    lastCPU = now
    lastCounters = c
    emit(
      ResourcesSample(
        t: HostClock.now(), memFootprintMB: ProcessResources.footprintMB(), memAvailableMB: ProcessResources.availableMB(),
        cpuPct: cpu, cpuPctNamed: named, thermal: Self.thermal(), battery: DeviceStatus.latestBattery,
        brightness: DeviceStatus.latestBrightness, fps: fps, droppedSource: dropped))
    Task { @MainActor in DeviceStatus.refresh() }  // the answer for the next tick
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
