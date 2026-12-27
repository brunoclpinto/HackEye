//
//  JSONLineFile.swift
//  HackEye
//
//  Append-only JSON Lines file for the sidecars: one compact object per line, written to the file at once
//  (flushed per line, crash safe like the telemetry).
//

import Foundation

/// Thread-safe. `write` may be called from any queue.
public nonisolated final class JSONLineFile: @unchecked Sendable {
  private let lock = NSLock()
  private let handle: FileHandle
  private let encoder: JSONEncoder
  private var closed = false
  /// Lines written.
  public private(set) var lineCount = 0

  /// Creates the file, replacing any existing one.
  public init(url: URL) throws {
    guard FileManager.default.createFile(atPath: url.path, contents: nil) else {
      throw CocoaError(.fileWriteUnknown, userInfo: [NSFilePathErrorKey: url.path])
    }
    handle = try FileHandle(forWritingTo: url)
    let encoder = JSONEncoder()
    encoder.outputFormatting = [.withoutEscapingSlashes]
    encoder.nonConformingFloatEncodingStrategy = .convertToString(
      positiveInfinity: "inf", negativeInfinity: "-inf", nan: "nan"
    )
    self.encoder = encoder
  }

  /// One line as UTF-8 with a trailing newline, as written to the file.
  public static func encodeLine<T: Encodable>(_ record: T) throws -> Data {
    let encoder = JSONEncoder()
    encoder.outputFormatting = [.withoutEscapingSlashes]
    encoder.nonConformingFloatEncodingStrategy = .convertToString(
      positiveInfinity: "inf", negativeInfinity: "-inf", nan: "nan"
    )
    var data = try encoder.encode(record)
    data.append(0x0A)
    return data
  }

  public func write<T: Encodable>(_ record: T) {
    lock.withLock {
      guard !closed, var line = try? encoder.encode(record) else { return }
      line.append(0x0A)
      do {
        try handle.write(contentsOf: line)
        lineCount += 1
      } catch {
        print("[JSONLineFile] write failed: \(error)")
      }
    }
  }

  public func close() {
    lock.withLock {
      guard !closed else { return }
      closed = true
      try? handle.synchronize()
      try? handle.close()
    }
  }
}
