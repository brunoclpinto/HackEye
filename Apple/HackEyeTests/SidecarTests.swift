//
//  SidecarTests.swift
//  HackEyeTests
//
//  `<name>.timings.jsonl` and `<name>.live.jsonl` (HKA26.2, `common/docs/device-parity.md` section 4): the
//  exact keys of every line type, the p50 / p90 summary and the writers' files.
//

import Foundation
import Testing
@testable import HackEye

@Suite("Recording sidecars")
struct SidecarTests {

  // MARK: - Helpers

  private func object<T: Encodable>(_ record: T) throws -> [String: Any] {
    let data = try JSONLineFile.encodeLine(record)
    #expect(data.last == 0x0A)
    let parsed = try JSONSerialization.jsonObject(with: data)
    return try #require(parsed as? [String: Any])
  }

  private func keys(_ object: [String: Any]) -> Set<String> { Set(object.keys) }

  private func tempURL(_ suffix: String) -> URL {
    FileManager.default.temporaryDirectory.appendingPathComponent("sidecar-\(UUID().uuidString).\(suffix)")
  }

  private func lines(of url: URL) throws -> [[String: Any]] {
    let text = try String(contentsOf: url, encoding: .utf8)
    return try text.split(separator: "\n", omittingEmptySubsequences: true).map { line in
      let parsed = try JSONSerialization.jsonObject(with: Data(line.utf8))
      return try #require(parsed as? [String: Any])
    }
  }

  private func makeFrame(t: Double, seg: Double, total: Double) -> TimingsFrame {
    TimingsFrame(
      t: t, frameT: t - 0.03, i: 0, src: 5, droppedSince: 3, queueMs: 1.2,
      stages: ["seg": seg, "depth": 5.6], totalMs: total, thermal: "nominal")
  }

  // MARK: - timings lines

  @Test func timingsHeaderKeys() throws {
    let header = TimingsHeader(
      name: "Chest-center-iphone-0001", device: "iPhone13,4", os: "27.2.1", configSha256: "abc",
      labVersion: "v26.5.22",
      models: [
        "seg": .init(file: "seg.mlpackage", computeUnits: "cpuAndNeuralEngine"),
        "depth": .init(file: "depth.mlpackage", computeUnits: "cpuAndNeuralEngine"),
      ],
      scheduler: "free", stages: ["seg", "depth", "motion", "audio"])
    let line = try object(header)
    #expect(
      keys(line) == [
        "type", "spec", "name", "device", "os", "configSha256", "labVersion", "models", "scheduler", "stages",
      ])
    #expect(line["type"] as? String == "header")
    #expect(line["spec"] as? String == "hackeye-timings/1")
    let models = try #require(line["models"] as? [String: Any])
    #expect(keys(models) == ["seg", "depth"])
    let seg = try #require(models["seg"] as? [String: Any])
    #expect(keys(seg) == ["file", "computeUnits"])
  }

  @Test func timingsHeaderOptionalKeys() throws {
    var header = TimingsHeader(
      name: "n", device: "d", os: "1", configSha256: "x", labVersion: "v", models: [:], scheduler: "free",
      stages: [], every: 2, segment: SidecarSegment(session: "s", part: 2, previous: "p"))
    let line = try object(header)
    #expect(keys(line).isSuperset(of: ["every", "segment"]))
    let segment = try #require(line["segment"] as? [String: Any])
    #expect(keys(segment) == ["session", "part", "previous"])
    header.every = nil
    #expect(try object(header)["every"] == nil)
  }

  @Test func timingsFrameKeys() throws {
    let line = try object(makeFrame(t: 123456.80, seg: 31.4, total: 48.9))
    #expect(
      keys(line) == [
        "type", "t", "frameT", "i", "src", "droppedSince", "queueMs", "stages", "totalMs", "thermal",
      ])
    #expect(line["type"] as? String == "frame")
    #expect(line["thermal"] as? String == "nominal")
    #expect(line["droppedSince"] as? Int == 3)
    let stages = try #require(line["stages"] as? [String: Double])
    #expect(stages["seg"] == 31.4)
  }

  @Test func timingsMotionKeys() throws {
    let line = try object(TimingsMotion(t: 123456.81, frameT: 123456.80, src: 413, ms: 0.9))
    #expect(keys(line) == ["type", "t", "frameT", "src", "ms"])
    #expect(line["type"] as? String == "motion")
  }

  @Test func timingsEndKeys() throws {
    let end = TimingsEnd(
      t: 124050.3, frames: 3600, sourceFrames: 17820, dropped: 14220, fps: 6.06, stagesP50: ["seg": 31.0],
      stagesP90: ["seg": 34.2], totalP50: 47.1, totalP90: 55.0)
    let line = try object(end)
    #expect(
      keys(line) == [
        "type", "t", "frames", "sourceFrames", "dropped", "fps", "stagesP50", "stagesP90", "totalP50", "totalP90",
        "poseUsed",
      ])
    #expect(line["type"] as? String == "end")
    #expect(line["sourceFrames"] as? Int == 17820)
  }

  // MARK: - poseSource and poseUsed (HKA26.3)

  @Test func headersCarryPoseSourceForBothBackends() throws {
    for (source, unavailable) in [("arkit", nil), ("legacy", ARKitUnavailable.camera)] as [(String, ARKitUnavailable?)] {
      let timings = try object(
        TimingsHeader(
          name: "n", device: "d", os: "27", configSha256: "a", labVersion: "v26.5.22", models: [:],
          scheduler: "free", stages: [], arkitUnavailable: unavailable, poseSource: source))
      let live = try object(
        LiveHeader(name: "n", configSha256: "a", labVersion: "v26.5.22", arkitUnavailable: unavailable, poseSource: source))
      for line in [timings, live] {
        #expect(line["poseSource"] as? String == source)
        #expect(line["arkitUnavailable"] as? String == unavailable?.rawValue)
      }
    }
  }

  @Test func frameLineDoesNotCarryThePoseFlag() throws {
    let line = try object(
      TimingsFrame(
        t: 1, frameT: 1, i: 0, src: 0, droppedSince: 0, queueMs: 0, stages: [:], totalMs: 1, thermal: "nominal",
        usedARKitPose: true))
    #expect(line["usedARKitPose"] == nil)
  }

  @Test func endCountsFramesWithAndWithoutTheArkitPoseWhenItIsLostHalfway() throws {
    let url = tempURL("timings.jsonl")
    defer { try? FileManager.default.removeItem(at: url) }
    let writer = try TimingsWriter(url: url)
    for k in 0..<10 {
      var frame = makeFrame(t: 100 + Double(k) * 0.5, seg: 30, total: 40)
      frame.usedARKitPose = k < 6  // the ARKit session fails after 6 analysed frames
      writer.append(frame)
    }
    writer.finish(t: 110, sourceFrames: 20)
    let end = try #require(try lines(of: url).last)
    let used = try #require(end["poseUsed"] as? [String: Int])
    #expect(used == ["arkit": 6, "legacy": 4])
  }

  // MARK: - summary

  @Test func percentilesInterpolateLikeNumpy() {
    #expect(TimingsWriter.percentile([1, 2, 3, 4, 5], 50) == 3)
    #expect(abs(TimingsWriter.percentile([1, 2, 3, 4, 5], 90) - 4.6) < 1e-12)
    #expect(TimingsWriter.percentile([5, 1, 4, 2, 3], 50) == 3)
    #expect(TimingsWriter.percentile([10, 20], 50) == 15)
    #expect(TimingsWriter.percentile([7], 90) == 7)
    #expect(TimingsWriter.percentile([], 50) == 0)
    #expect(TimingsWriter.percentile([1, 2, 3], 0) == 1)
    #expect(TimingsWriter.percentile([1, 2, 3], 100) == 3)
  }

  @Test func summaryHasFpsDroppedAndPercentiles() {
    let end = TimingsWriter.summary(
      t: 200, frames: 5, sourceFrames: 12, firstT: 100, lastT: 102,
      stageSamples: ["seg": [30, 31, 32, 33, 34], "depth": [5, 5, 5, 5, 5]],
      totalSamples: [40, 41, 42, 43, 44])
    #expect(end.frames == 5)
    #expect(end.sourceFrames == 12)
    #expect(end.dropped == 7)
    #expect(end.fps == 2.0)  // (5 - 1) / 2 s
    #expect(end.stagesP50["seg"] == 32)
    #expect(abs((end.stagesP90["seg"] ?? 0) - 33.6) < 1e-9)
    #expect(end.stagesP50["depth"] == 5)
    #expect(end.totalP50 == 42)
    #expect(abs(end.totalP90 - 43.6) < 1e-9)
  }

  @Test func summaryWithOneFrameHasZeroFps() {
    let end = TimingsWriter.summary(
      t: 1, frames: 1, sourceFrames: 0, firstT: 1, lastT: 1, stageSamples: [:], totalSamples: [10])
    #expect(end.fps == 0)
    #expect(end.dropped == 0)
  }

  // MARK: - timings file

  @Test func timingsWriterWritesHeaderFramesMotionAndEnd() throws {
    let url = tempURL("timings.jsonl")
    defer { try? FileManager.default.removeItem(at: url) }
    let writer = try TimingsWriter(url: url)
    writer.writeHeader(
      TimingsHeader(
        name: "n", device: "iPhone13,4", os: "27.2.1", configSha256: "abc", labVersion: "v26.5.22",
        models: [:], scheduler: "free", stages: ["seg"]))
    writer.append(makeFrame(t: 100, seg: 30, total: 40))
    writer.append(TimingsMotion(t: 100.1, frameT: 100.0, src: 1, ms: 0.9))
    writer.append(makeFrame(t: 100.5, seg: 32, total: 44))
    writer.append(makeFrame(t: 101, seg: 34, total: 48))
    // Lines are on disk before finish (flushed per line).
    #expect(try lines(of: url).count == 5)
    writer.finish(t: 102, sourceFrames: 10)
    writer.append(makeFrame(t: 103, seg: 1, total: 1))  // ignored after finish

    let all = try lines(of: url)
    #expect(all.map { $0["type"] as? String } == ["header", "frame", "motion", "frame", "frame", "end"])
    let end = try #require(all.last)
    #expect(end["frames"] as? Int == 3)
    #expect(end["sourceFrames"] as? Int == 10)
    #expect(end["dropped"] as? Int == 7)
    #expect(end["fps"] as? Double == 2.0)
    #expect((end["stagesP50"] as? [String: Double])?["seg"] == 32)
    #expect(end["totalP50"] as? Double == 44)
  }

  // MARK: - live lines

  @Test func liveHeaderKeys() throws {
    let line = try object(LiveHeader(name: "n", configSha256: "abc", labVersion: "v26.5.22"))
    #expect(keys(line) == ["type", "spec", "name", "configSha256", "labVersion"])
    #expect(line["spec"] as? String == "hackeye-live/1")
  }

  @Test func liveSpeechKeys() throws {
    let speech = LiveSpeech(
      t: 123460.10, frameT: 123460.03, role: "danger", text: "pole at 12 in 8", trackId: 12, urgency: "danger",
      clock: 12, clockText: "12:15", pan: 0.0, spokenT: 123460.31)
    let line = try object(speech)
    #expect(
      keys(line) == [
        "type", "t", "frameT", "role", "text", "trackId", "urgency", "clock", "clockText", "pan", "spokenT",
      ])
    #expect(line["type"] as? String == "speech")
    #expect(line["trackId"] as? Int == 12)
    // A skipped utterance adds `skipped` and `skipReason`.
    var skipped = speech
    skipped.skipped = true
    skipped.skipReason = "audioBusy"
    skipped.spokenT = nil
    let skippedLine = try object(skipped)
    #expect(skippedLine["skipped"] as? Bool == true)
    #expect(skippedLine["skipReason"] as? String == "audioBusy")
    #expect(skippedLine["spokenT"] == nil)
  }

  @Test func liveToneKeysWriteNullChirp() throws {
    let tone = LiveTone(
      t: 123461.00, frameT: 123460.97, kind: "collision-center", frequencyHz: 880, durationSeconds: 0.08,
      gain: 1.0, chirp: nil, pan: 0.0, playedT: 123461.01)
    let line = try object(tone)
    #expect(
      keys(line) == [
        "type", "t", "frameT", "kind", "frequencyHz", "durationSeconds", "gain", "chirp", "pan", "playedT",
      ])
    #expect(line["chirp"] is NSNull)
    #expect(line["type"] as? String == "tone")
  }

  @Test func liveToneChirpObject() throws {
    let tone = LiveTone(
      t: 1, frameT: 0.9, kind: "proximity", role: "danger", trackId: 7, urgency: "danger",
      frequencyHz: 440, durationSeconds: 0.12, gain: 0.25,
      chirp: .init(count: 2, gapSeconds: 0.1, attackSeconds: 0.04), pan: 0.4)
    let line = try object(tone)
    #expect(keys(line).isSuperset(of: ["role", "trackId", "urgency", "chirp"]))
    let chirp = try #require(line["chirp"] as? [String: Any])
    #expect(keys(chirp) == ["count", "gapSeconds", "attackSeconds"])
  }

  @Test func liveBeepsKeys() throws {
    let beeps = LiveBeeps(
      t: 123461.00, tEnd: 123463.5, kind: "collision-center", label: "pole", clock: 12, minSteps: 2.1,
      urgency: "final", text: "beeps · center · pole at 12 · 8→2 steps")
    let line = try object(beeps)
    #expect(
      keys(line) == ["type", "t", "tEnd", "kind", "label", "clock", "minSteps", "urgency", "text"])
    #expect(line["type"] as? String == "beeps")
    #expect(line["text"] as? String == "beeps · center · pole at 12 · 8→2 steps")
  }

  @Test func liveEndKeys() throws {
    let line = try object(LiveEnd(t: 124050.3, speech: 41, tones: 380, beeps: 22))
    #expect(keys(line) == ["type", "t", "speech", "tones", "beeps"])
    #expect(line["tones"] as? Int == 380)
  }

  @Test func liveEventTimeRoutesLines() {
    let speech = LiveEvent.speech(LiveSpeech(t: 1, frameT: 0, role: "context", text: "x"))
    let tone = LiveEvent.tone(LiveTone(t: 2, frameT: 0, kind: "k", frequencyHz: 1, durationSeconds: 1))
    let beeps = LiveEvent.beeps(LiveBeeps(t: 3, tEnd: 4, kind: "k", text: "t"))
    #expect([speech.t, tone.t, beeps.t] == [1, 2, 3])
  }

  // MARK: - live file

  @Test func liveWriterCountsEventsInEndLine() throws {
    let url = tempURL("live.jsonl")
    defer { try? FileManager.default.removeItem(at: url) }
    let writer = try LiveEventsWriter(url: url)
    writer.writeHeader(LiveHeader(name: "n", configSha256: "abc", labVersion: "v26.5.22"))
    writer.append(.speech(LiveSpeech(t: 1, frameT: 0.9, role: "danger", text: "pole")))
    writer.append(.tone(LiveTone(t: 1, frameT: 0.9, kind: "collision-center", frequencyHz: 880, durationSeconds: 0.08)))
    writer.append(.tone(LiveTone(t: 1.2, frameT: 1.1, kind: "collision-center", frequencyHz: 880, durationSeconds: 0.08)))
    writer.append(.beeps(LiveBeeps(t: 1, tEnd: 2, kind: "collision-center", text: "beeps")))
    writer.finish(t: 3)
    writer.append(.speech(LiveSpeech(t: 4, frameT: 3.9, role: "danger", text: "late")))  // ignored

    let all = try lines(of: url)
    #expect(all.map { $0["type"] as? String } == ["header", "speech", "tone", "tone", "beeps", "end"])
    let end = try #require(all.last)
    #expect(end["speech"] as? Int == 1)
    #expect(end["tones"] as? Int == 2)
    #expect(end["beeps"] as? Int == 1)
  }
}

// MARK: - HKA26.5 26.5.3: the runner line and the per-frame sensor bounds

/// A replay source that reports its IMU rows lost from the `loseAt`-th IMU drain on (the incremental series then stop).
private final class LosingEgoSource: EgoSource {
  let inner: ReplayEgoSource
  var loseAt = Int.max
  private var drains = 0
  init(_ inner: ReplayEgoSource) { self.inner = inner }
  func drainMotion() -> EgoMotionBlock { inner.drainMotion() }
  func drainIMU(lo: Double, hi: Double) -> EgoIMUBlock {
    drains += 1
    var b = inner.drainIMU(lo: lo, hi: hi)
    if drains >= loseAt { b.lost = true }
    return b
  }
  func drainGPS(lo: Double, hi: Double) -> EgoGPSBlock { inner.drainGPS(lo: lo, hi: hi) }
}

@Suite("Timings parity fields (HKA26.5)")
struct TimingsParityFieldsTests {

  private func object<T: Encodable>(_ record: T) throws -> [String: Any] {
    let data = try JSONLineFile.encodeLine(record)
    return try #require(try JSONSerialization.jsonObject(with: data) as? [String: Any])
  }

  @Test func sensorCutRoundTripsAndLeavesOutNil() throws {
    let cut = TimingsSensorCut(imu: 101.25, gps: 99.5, ar: 101.3, snap: nil, egoMode: "incremental")
    var frame = TimingsFrame(t: 2, frameT: 1.9, i: 0, src: 0, droppedSince: 0, queueMs: 0, stages: [:], totalMs: 1,
                             thermal: "nominal", sensorCut: cut)
    let line = try object(frame)
    let c = try #require(line["sensorCut"] as? [String: Any])
    #expect(Set(c.keys) == ["imu", "gps", "ar", "egoMode"])
    #expect(c["imu"] as? Double == 101.25 && c["egoMode"] as? String == "incremental")
    let back = try JSONDecoder().decode(TimingsFrame.self, from: try JSONLineFile.encodeLine(frame))
    #expect(back.sensorCut == cut)
    frame.sensorCut = nil
    #expect(try object(frame)["sensorCut"] == nil)
    #expect(try object(TimingsSensorCut()).isEmpty)
  }

  @Test func runnerLineKeysAndNulls() throws {
    let sw = TimingsRunner.Switches(arkitWalking: true, arkitPanning: true, planeFitWithLidar: false)
    var r = TimingsRunner(t: 10, frameT: 9.9, src: 3, gen: 1,
                          lens: .init(hfovDeg: 51.1, fx: 176.9, fy: 176.9, cx: 120, cy: 160, w: 240, h: 320),
                          lensFrames: [9.5, 9.7, 9.9], imuStartT: 1.25, gpsStartT: nil, incremental: true, switches: sw,
                          poseEffective: "arkit")
    let line = try object(r)
    #expect(Set(line.keys) == ["type", "t", "frameT", "src", "gen", "lens", "lensFrames", "imuStartT", "gpsStartT",
                               "incremental", "switches", "poseEffective"])
    #expect(line["type"] as? String == "runner")
    #expect(line["gpsStartT"] is NSNull)
    let lens = try #require(line["lens"] as? [String: Any])
    #expect(Set(lens.keys) == ["hfovDeg", "fx", "fy", "cx", "cy", "w", "h"])
    let s = try #require(line["switches"] as? [String: Any])
    #expect(Set(s.keys) == ["arkitWalking", "arkitPanning", "planeFitWithLidar"])
    #expect(try JSONDecoder().decode(TimingsRunner.self, from: try JSONLineFile.encodeLine(r)) == r)
    r.lens = nil
    r.imuStartT = nil
    let l2 = try object(r)
    #expect(l2["lens"] is NSNull && l2["imuStartT"] is NSNull)
  }

  @Test func timingsWriterWritesTheRunnerLine() throws {
    let url = FileManager.default.temporaryDirectory.appendingPathComponent("runner-\(UUID().uuidString).jsonl")
    let w = try TimingsWriter(url: url)
    let sw = TimingsRunner.Switches(arkitWalking: true, arkitPanning: false, planeFitWithLidar: false)
    w.append(TimingsRunner(t: 1, frameT: 1, src: 0, gen: 1, lens: nil, lensFrames: [], imuStartT: nil, gpsStartT: nil,
                           incremental: false, switches: sw, poseEffective: "legacy"))
    w.finish(t: 2, sourceFrames: 0)
    let text = try String(contentsOf: url, encoding: .utf8)
    #expect(text.contains("\"type\":\"runner\""))
    #expect(text.split(separator: "\n").count == 2)  // the runner line and the end line
  }

  @Test("sensorCut.imu is the newest IMU sample up to the limit; egoMode follows the path the step took")
  func liveRunnerSensorCut() throws {
    let g = try GoldenCase("t0003-0015__nolidar")
    let inp = g.inputs
    let m = try #require(inp.motion), sens = try #require(inp.sensors)
    let lookup = Stages.all.first { $0.name == "egosignals_lookup" }!
    let accT = sens.vector("accl_t"), gpsT = sens.vector("gps_t")
    let src = LosingEgoSource(ReplayEgoSource(motion: m, sensors: sens))
    let r = LiveRunner(base: LiveRunnerTests.base(g), stages: [lookup], incremental: true, lidarProvider: inp.lidar)
    var ran = 0, rebuilt = 0
    for i in 0..<inp.times.count {
      let t = inp.times[i]
      let mi = LiveRunnerTests.motion(m, upTo: t), si = LiveRunnerTests.sensors(sens, upTo: t)
      if r.state == nil, !LiveRunner.ready(motion: mi, sensors: si) { continue }
      src.inner.limit = t
      if ran == 30 { src.loseAt = 0 }  // from here every IMU drain is lost: the series stop, the 30 s rebuild runs
      r.step(LiveRunner.Frame(t: t, grid: inp.grids[i], depth: inp.depth.map { $0.maps[i] }), motion: mi, sensors: si,
             source: src)
      let cut = r.sensorCut(t0: 100, ar: nil, snap: si.vector("accl_t").last)
      #expect(cut.snap == si.vector("accl_t").last.map { $0 + 100 })
      if ran < 30 {
        #expect(r.lastEgoMode == "incremental", "frame \(i)")
        let newest = try #require(accT.last { $0 <= t })
        #expect(cut.imu == newest + 100, "frame \(i): \(String(describing: cut.imu)) vs \(newest + 100)")
        if let gNewest = gpsT.last(where: { $0 <= t }), let gc = cut.gps { #expect(gc <= gNewest + 100) }
      } else {
        #expect(r.lastEgoMode == "rebuild", "frame \(i)")
        #expect(cut.imu == nil && cut.gps == nil)
        rebuilt += 1
      }
      ran += 1
    }
    #expect(ran > 40 && rebuilt > 10)
    // the batch feed (refresh off): no series refresh after the first frame
    let b = LiveRunner(base: LiveRunnerTests.base(g), stages: [lookup], refresh: false)
    b.step(LiveRunner.Frame(t: inp.times[0], grid: inp.grids[0], depth: nil), motion: m, sensors: sens)
    #expect(b.lastEgoMode == "rebuild")
    b.step(LiveRunner.Frame(t: inp.times[1], grid: inp.grids[1], depth: nil), motion: m, sensors: sens)
    #expect(b.lastEgoMode == "none")
  }

  @Test func poseTrackLastT() {
    let tr = ARPoseTrack()
    #expect(tr.lastT == nil)
    let T: [Float] = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]
    tr.add(t: 1.0, T: T, normal: true)
    tr.add(t: 1.5, T: T, normal: false)
    #expect(tr.lastT == 1.5)
  }

  @Test func liveSensorsSetupInputs() {
    let s = LiveSensors()
    #expect(s.oldestHostTimes.imu == nil && s.oldestHostTimes.gps == nil && s.lensFrameTimes.isEmpty)
    s.add(frameT: 10, k: [500, 500, 320, 240], exposureS: nil, iso: nil)
    s.add(frameT: 10.2, k: nil, exposureS: nil, iso: nil)
    s.add(frameT: 10.4, k: [501, 501, 320, 240], exposureS: nil, iso: nil)
    #expect(s.lensFrameTimes == [10, 10.4])
  }
}
