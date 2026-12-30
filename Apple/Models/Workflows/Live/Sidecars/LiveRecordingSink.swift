//
//  LiveRecordingSink.swift
//  HackEye
//
//  What the live workflow (a later phase of HKA26.2) calls to put its step costs and its speech / beeps into
//  the recording. `CaptureFeedWorkflow` implements it: it opens the sidecar files with the recording (one
//  pair per part, next to the part's `.mov`), routes every line to the part current when the call arrives,
//  and closes the files with the part. With no recording running, or before `beginLive`, every call is ignored.
//

import Foundation

public nonisolated protocol LiveRecordingSink: AnyObject, Sendable {
  /// Opens `<name>.timings.jsonl`, `<name>.live.jsonl` and `<name>.resources.jsonl` in the current part (and in every later part) with
  /// the headers built from `info`. Call once, after the recording started.
  func beginLive(info: LiveSidecarInfo)
  /// One processed frame.
  func timings(frame: TimingsFrame)
  /// One source frame's motion step.
  func timings(motion: TimingsMotion)
  /// HKA26.5 26.5.3: the `runner` line, once per runner.
  func timings(runner: TimingsRunner)
  /// One speech / tone / beeps event.
  func live(event: LiveEvent)
  /// HKA26.3 A0.7: one resources sample (once a second while the session runs).
  func resources(sample: ResourcesSample)
  /// HKA26.3 A2: a capture for the next analysed frame's stage record, or nil when no stage record is being written
  /// (no recording, the switch is off, or the writer is behind: that frame is dropped and counted).
  func stageCapture() -> StageFrameCapture?
  /// HKA26.3 A2: the analysed frame's stage record (the snapshot's `src` is filled in by the recorder).
  func stages(frame: StageSnapshot)
}

extension LiveRecordingSink {
  public func resources(sample: ResourcesSample) {}
  public func timings(runner: TimingsRunner) {}
  public func stageCapture() -> StageFrameCapture? { nil }
  public func stages(frame: StageSnapshot) {}
}
