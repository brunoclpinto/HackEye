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
  /// Opens `<name>.timings.jsonl` and `<name>.live.jsonl` in the current part (and in every later part) with
  /// the headers built from `info`. Call once, after the recording started.
  func beginLive(info: LiveSidecarInfo)
  /// One processed frame.
  func timings(frame: TimingsFrame)
  /// One source frame's motion step.
  func timings(motion: TimingsMotion)
  /// One speech / tone / beeps event.
  func live(event: LiveEvent)
}
