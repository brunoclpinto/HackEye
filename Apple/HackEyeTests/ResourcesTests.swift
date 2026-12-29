//
//  ResourcesTests.swift
//  HackEyeTests
//
//  HKA26.3 A0.7: the resources sampler and sidecar, the per-thread CPU readings, the per-stage `cpuMs` and the
//  MetricKit archive (`common/docs/device-parity.md` section 4.3).
//

import Foundation
import Testing
@testable import HackEye

@Suite("Resources sidecar", .serialized)
struct ResourcesTests {

  private func sample(t: Double, mem: Double = 100, cpu: Double = 10, thermal: String = "nominal", level: Double? = nil)
    -> ResourcesSample
  {
    ResourcesSample(
      t: t, memFootprintMB: mem, memAvailableMB: 1000, cpuPct: cpu, cpuPctNamed: ["other": cpu], thermal: thermal,
      battery: level.map { ResourcesBattery(level: $0, state: "unplugged", lowPowerMode: false) },
      brightness: 0.5, fps: 6, droppedSource: 2)
  }

  /// Runs `body` on `count` threads named `hackeye.test.busy` spinning until it returns, and gives them back.
  private func withBusyThreads<T>(_ count: Int, _ body: () throws -> T) rethrows -> T {
    let stop = ManagedFlag()
    var threads: [Thread] = []
    for _ in 0..<count {
      let thread = Thread { while !stop.isSet { _ = (0..<1000).reduce(0, &+) } }
      thread.name = "hackeye.test.busy"
      thread.start()
      threads.append(thread)
    }
    defer { stop.set() }
    return try body()
  }

  private final class ManagedFlag: @unchecked Sendable {
    private let lock = NSLock()
    private var value = false
    var isSet: Bool { lock.withLock { value } }
    func set() { lock.withLock { value = true } }
  }

  @Test func samplerEmitsAllFieldsWithMonotonicTime() async throws {
    let collected = Collected<ResourcesSample>()
    let sampler = ResourceSampler(interval: 0.2, counters: { (analysed: 5, dropped: 1) }, emit: { collected.add($0) })
    await sampler.start()
    try await Task.sleep(for: .milliseconds(1300))
    await sampler.stop()
    let samples = collected.items
    #expect(samples.count >= 4)
    for pair in zip(samples, samples.dropFirst()) { #expect(pair.1.t > pair.0.t) }
    for s in samples {
      #expect(s.memFootprintMB > 1)
      #expect(s.memAvailableMB > 0)
      #expect(s.cpuPct >= 0)
      #expect(s.cpuPctNamed["other"] != nil)
      #expect(["nominal", "fair", "serious", "critical"].contains(s.thermal))
      #expect(s.fps == 0 && s.droppedSource == 0)  // the counters did not move
    }
    let data = try JSONLineFile.encodeLine(try #require(samples.first))
    let object = try #require(try JSONSerialization.jsonObject(with: data) as? [String: Any])
    let required: Set = ["type", "t", "memFootprintMB", "memAvailableMB", "cpuPct", "cpuPctNamed", "thermal", "fps", "droppedSource"]
    #expect(required.isSubset(of: Set(object.keys)))
  }

  @Test(arguments: [1, 2]) func cpuPercentOfBusyThreads(busy: Int) {
    let cores = ProcessInfo.processInfo.activeProcessorCount
    guard busy <= cores else { return }
    let (a, b) = withBusyThreads(busy) { () -> (ProcessResources.CPUSnapshot, ProcessResources.CPUSnapshot) in
      Thread.sleep(forTimeInterval: 0.2)
      let a = ProcessResources.cpuSnapshot()
      Thread.sleep(forTimeInterval: 1.0)
      return (a, ProcessResources.cpuSnapshot())
    }
    let (total, named) = ProcessResources.cpuPercent(from: a, to: b)
    let expected = 100.0 / Double(cores) * Double(busy)
    // Other suites run in this process at the same time (Core ML, the replays), which only adds CPU: the
    // process total must reach the busy threads' share, and the named share (the busy threads alone) must
    // match it within 15 points. Run alone, the total is within 15 points of `expected` as well.
    #expect(total >= expected - 15, "cpuPct \(total) vs \(expected) on \(cores) cores")
    #expect(abs((named["hackeye.test.busy"] ?? 0) - expected) <= 15, "named \(named)")
    #expect(named["other"] != nil)
  }

  @Test func stageCpuMsIsNotAboveWallMs() async {
    // A stage that waits as well as computes: the CPU time of its thread stays below the wall time.
    let (wall, cpu) = await Task.detached { () -> (Double, Double) in
      let clock = ContinuousClock()
      let t0 = clock.now, c0 = ProcessResources.threadCPUMs()
      Thread.sleep(forTimeInterval: 0.03)
      let until = clock.now + .milliseconds(30)
      while clock.now < until { _ = (0..<1000).reduce(0, &+) }
      return (LiveWorkflow.ms(clock.now - t0), ProcessResources.threadCPUMs() - c0)
    }.value
    #expect(cpu <= wall + 0.5, "cpu \(cpu) ms, wall \(wall) ms")
    #expect(cpu >= 15 && wall - cpu >= 15)
  }

  @Test func writerDropsInsteadOfBlockingWithAStalledSink() throws {
    let gate = DispatchSemaphore(value: 0)
    let closed = DispatchSemaphore(value: 0)
    let lines = Collected<ResourcesLine>()
    let writer = ResourcesWriter(
      capacity: 8, sink: { line in
        if case .sample = line { gate.wait() }
        lines.add(line)
      }, close: { closed.signal() })
    let start = ContinuousClock.now
    var accepted = 0
    for i in 0..<1000 where writer.append(sample(t: Double(i))) { accepted += 1 }
    let elapsed = LiveWorkflow.ms(ContinuousClock.now - start)
    #expect(elapsed < 500, "append took \(elapsed) ms with a stalled sink")
    #expect(accepted == 8)
    #expect(writer.droppedCount == 992)
    writer.finish(t: 2000)
    for _ in 0..<8 { gate.signal() }
    #expect(closed.wait(timeout: .now() + 5) == .success)
    let items = lines.items
    guard case .end(let end) = try #require(items.last) else { Issue.record("no end line"); return }
    #expect(end.dropped == 992)
    #expect(end.samples == 1000)
    #expect(items.filter { if case .sample = $0 { true } else { false } }.count == 8)
  }

  @Test func endSummaryHasMemCpuBatteryAndThermalLine() throws {
    let closed = DispatchSemaphore(value: 0)
    let lines = Collected<ResourcesLine>()
    let writer = ResourcesWriter(capacity: 64, sink: { lines.add($0) }, close: { closed.signal() })
    writer.writeHeader(ResourcesHeader(name: "n", device: "d", os: "27", appVersion: "26.3 (1)", labVersion: "v",
                                       backend: "arkit", lidar: true, sceneDepth: true,
                                       battery: ResourcesBattery(level: 0.80, state: "unplugged", lowPowerMode: false)))
    writer.append(sample(t: 10, mem: 100, cpu: 10, level: 0.80))
    writer.append(sample(t: 11, mem: 200, cpu: 20, thermal: "fair", level: 0.79))
    writer.append(sample(t: 12, mem: 300, cpu: 30, thermal: "serious", level: 0.77))
    writer.finish(t: 13)
    #expect(closed.wait(timeout: .now() + 5) == .success)
    guard case .end(let end) = try #require(lines.items.last) else { Issue.record("no end line"); return }
    #expect(end.mem.p50 == 200 && end.mem.max == 300)
    #expect(end.cpu.p50 == 20)
    #expect(end.duration == 3)
    #expect(end.thermalFirstT == ["fair": 11, "serious": 12])
    #expect(end.battery?.levelStart == 0.80 && end.battery?.levelEnd == 0.77)
    #expect(abs((end.battery?.smallestStep ?? 0) - 0.01) < 1e-9)
    guard case .header(let header) = try #require(lines.items.first) else { Issue.record("no header"); return }
    #expect(header.spec == "hackeye-resources/1")
  }

  @Test func frameLineKeepsItsKeysAndAddsCpuAndMemory() throws {
    func object(_ f: TimingsFrame) throws -> [String: Any] {
      try #require(try JSONSerialization.jsonObject(with: try JSONLineFile.encodeLine(f)) as? [String: Any])
    }
    var frame = TimingsFrame(t: 1, frameT: 1, i: 0, src: 0, droppedSince: 0, queueMs: 0, stages: ["seg": 3], totalMs: 3, thermal: "nominal")
    let old = Set(try object(frame).keys)
    #expect(old == ["type", "t", "frameT", "i", "src", "droppedSince", "queueMs", "stages", "totalMs", "thermal"])
    frame.cpuMs = ["seg": 1]
    frame.memFootprintMB = 321
    #expect(Set(try object(frame).keys) == old.union(["cpuMs", "memFootprintMB"]))
  }

  @Test func metricKitArchiveSavesAndExportsEachFileOnce() throws {
    let root = FileManager.default.temporaryDirectory.appendingPathComponent("mk-\(UUID().uuidString)")
    defer { try? FileManager.default.removeItem(at: root) }
    let archive = MetricKitArchive(directory: root.appendingPathComponent("metrickit"))
    let date = Date(timeIntervalSince1970: 1_800_000_000)
    let first = try #require(archive.save(Data("{}".utf8), date: date, kind: "metrics"))
    let second = try #require(archive.save(Data("{}".utf8), date: date, kind: "metrics"))
    #expect(first.lastPathComponent.hasSuffix("-metrics.json"))
    #expect(second.lastPathComponent.hasSuffix("-metrics-2.json"))
    let rec1 = root.appendingPathComponent("rec1")
    #expect(archive.exportNew(to: rec1).count == 2)
    #expect(FileManager.default.fileExists(atPath: rec1.appendingPathComponent("metrickit/\(first.lastPathComponent)").path))
    archive.save(Data("{}".utf8), date: date, kind: "diagnostics")
    let rec2 = root.appendingPathComponent("rec2")
    #expect(archive.exportNew(to: rec2).count == 1)
    #expect(archive.exportNew(to: root.appendingPathComponent("rec3")).isEmpty)
  }
}

private final class Collected<T: Sendable>: @unchecked Sendable {
  private let lock = NSLock()
  private var values: [T] = []
  func add(_ v: T) { lock.withLock { values.append(v) } }
  var items: [T] { lock.withLock { values } }
}
