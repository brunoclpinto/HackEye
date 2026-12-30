//
//  TimingsWriter.swift
//  HackEye
//
//  Writes `<name>.timings.jsonl` (contract `common/docs/device-parity.md` section 4.1): header, one `frame`
//  line per processed frame, `motion` lines, and an end line with the summary (fps, p50 / p90 per stage).
//

import Foundation

public nonisolated final class TimingsWriter: @unchecked Sendable {
  private let file: JSONLineFile
  private let lock = NSLock()

  // Summary state, guarded by `lock`.
  private var frameCount = 0
  private var firstT: Double?
  private var lastT: Double?
  private var stageSamples: [String: [Double]] = [:]
  private var totalSamples: [Double] = []
  private var arkitFrames = 0
  private var finished = false

  public init(url: URL) throws {
    file = try JSONLineFile(url: url)
  }

  public func writeHeader(_ header: TimingsHeader) {
    file.write(header)
  }

  public func append(_ frame: TimingsFrame) {
    lock.withLock {
      guard !finished else { return }
      frameCount += 1
      if firstT == nil { firstT = frame.t }
      lastT = frame.t
      for (stage, ms) in frame.stages { stageSamples[stage, default: []].append(ms) }
      totalSamples.append(frame.totalMs)
      if frame.usedARKitPose { arkitFrames += 1 }
    }
    file.write(frame)
  }

  public func append(_ motion: TimingsMotion) {
    lock.withLock { guard !finished else { return } }
    file.write(motion)
  }

  /// HKA26.5 26.5.3: the `runner` line (not part of the summary).
  public func append(_ runner: TimingsRunner) {
    let open = lock.withLock { !finished }
    guard open else { return }
    file.write(runner)
  }

  /// Writes the end line and closes the file. `sourceFrames` is the part's source frame count.
  public func finish(t: Double, sourceFrames: Int) {
    let summary: TimingsEnd? = lock.withLock {
      guard !finished else { return nil }
      finished = true
      return Self.summary(
        t: t, frames: frameCount, sourceFrames: sourceFrames, firstT: firstT, lastT: lastT,
        stageSamples: stageSamples, totalSamples: totalSamples,
        poseUsed: .init(arkit: arkitFrames, legacy: frameCount - arkitFrames)
      )
    }
    guard let summary else { return }
    file.write(summary)
    file.close()
  }

  // MARK: - Summary

  /// The end line for the given samples.
  public static func summary(
    t: Double, frames: Int, sourceFrames: Int, firstT: Double?, lastT: Double?,
    stageSamples: [String: [Double]], totalSamples: [Double],
    poseUsed: TimingsEnd.PoseUsed = .init(arkit: 0, legacy: 0)
  ) -> TimingsEnd {
    var fps = 0.0
    if frames > 1, let firstT, let lastT, lastT > firstT {
      fps = Double(frames - 1) / (lastT - firstT)
    }
    var p50: [String: Double] = [:]
    var p90: [String: Double] = [:]
    for (stage, samples) in stageSamples {
      p50[stage] = percentile(samples, 50)
      p90[stage] = percentile(samples, 90)
    }
    return TimingsEnd(
      t: t, frames: frames, sourceFrames: sourceFrames, dropped: max(0, sourceFrames - frames), fps: fps,
      stagesP50: p50, stagesP90: p90, totalP50: percentile(totalSamples, 50),
      totalP90: percentile(totalSamples, 90), poseUsed: poseUsed
    )
  }

  /// Percentile `p` (0...100) by linear interpolation between the closest ranks (numpy's default), so the
  /// Lab gets the same numbers from the same samples. 0 for no samples.
  public static func percentile(_ samples: [Double], _ p: Double) -> Double {
    guard !samples.isEmpty else { return 0 }
    let sorted = samples.sorted()
    if sorted.count == 1 { return sorted[0] }
    let rank = min(max(p, 0), 100) / 100 * Double(sorted.count - 1)
    let lower = Int(rank.rounded(.down))
    let upper = min(lower + 1, sorted.count - 1)
    let fraction = rank - Double(lower)
    return sorted[lower] + (sorted[upper] - sorted[lower]) * fraction
  }
}
