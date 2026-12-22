//
//  LiveEventsWriter.swift
//  HackEye
//
//  Writes `<name>.live.jsonl` (contract `common/docs/device-parity.md` section 4.2): header, one line per
//  speech / tone / beeps event of the live run, and an end line with the counts.
//

import Foundation

public nonisolated final class LiveEventsWriter: @unchecked Sendable {
  private let file: JSONLineFile
  private let lock = NSLock()
  private var speech = 0
  private var tones = 0
  private var beeps = 0
  private var finished = false

  public init(url: URL) throws {
    file = try JSONLineFile(url: url)
  }

  public func writeHeader(_ header: LiveHeader) {
    file.write(header)
  }

  public func append(_ event: LiveEvent) {
    let accepted = lock.withLock { () -> Bool in
      guard !finished else { return false }
      switch event {
        case .speech: speech += 1
        case .tone: tones += 1
        case .beeps: beeps += 1
      }
      return true
    }
    guard accepted else { return }
    switch event {
      case .speech(let record): file.write(record)
      case .tone(let record): file.write(record)
      case .beeps(let record): file.write(record)
    }
  }

  /// Writes the end line and closes the file.
  public func finish(t: Double) {
    let end: LiveEnd? = lock.withLock {
      guard !finished else { return nil }
      finished = true
      return LiveEnd(t: t, speech: speech, tones: tones, beeps: beeps)
    }
    guard let end else { return }
    file.write(end)
    file.close()
  }
}
