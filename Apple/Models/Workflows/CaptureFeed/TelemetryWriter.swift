//
//  TelemetryWriter.swift
//  HackEye
//
//  Writes `<name>.telemetry.jsonl` (Lab spec section 4): one compact JSON object per line, header first,
//  appended while recording.
//

import Foundation

/// Thread-safe JSONL writer. `append` may be called from any queue.
///
/// Until `writeHeader` is called, lines are kept in memory in order (the header can only be built once the
/// first frame arrives). After that, lines are buffered and written to the file by a private serial queue at
/// most every 0.5 s, so data reaches the file at least once per second and a crash keeps everything up to the
/// last flush.
public nonisolated final class TelemetryWriter: @unchecked Sendable {
  private let lock = NSLock()
  private let ioQueue = DispatchQueue(label: "hackeye.telemetry.writer")
  private let encoder: JSONEncoder
  private let handle: FileHandle

  // All of the following is guarded by `lock`.
  private var headerWritten = false
  private var finished = false
  private var pending: [Data] = []
  private var buffer = Data()
  private var flushScheduled = false

  private static let flushInterval: TimeInterval = 0.5

  /// Creates the file (replacing any existing one).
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

  public var isHeaderWritten: Bool {
    lock.withLock { headerWritten }
  }

  /// Encodes `record` as one line. Lines appended before the header is written are held in memory.
  public func append<T: Encodable & Sendable>(_ record: T) {
    lock.withLock {
      guard !finished, var line = try? encoder.encode(record) else { return }
      line.append(0x0A)
      if headerWritten {
        buffer.append(line)
        scheduleFlushLocked()
      } else {
        pending.append(line)
      }
    }
  }

  /// Writes the header as the first line, then the lines held so far, then streams. A second call is ignored.
  public func writeHeader(_ header: TelemetryHeader) {
    lock.withLock {
      guard !headerWritten, !finished else { return }
      headerWritten = true
      if var line = try? encoder.encode(header) {
        line.append(0x0A)
        buffer.append(line)
      }
      for line in pending { buffer.append(line) }
      pending.removeAll()
      scheduleFlushLocked()
    }
  }

  /// Appends the end line, writes everything and closes the file. If the header was never written, the held
  /// lines are written without one. Blocks until the data is on disk.
  public func finish(_ end: TelemetryEnd) {
    let data: Data? = lock.withLock {
      guard !finished else { return nil }
      finished = true
      if var line = try? encoder.encode(end) {
        line.append(0x0A)
        if headerWritten {
          buffer.append(line)
        } else {
          pending.append(line)
        }
      }
      for line in pending { buffer.append(line) }
      pending.removeAll()
      let data = buffer
      buffer = Data()
      return data
    }
    guard let data else { return }
    ioQueue.sync {
      // Anything scheduled earlier has already been drained into `data` or written by a flush ahead of us.
      if !data.isEmpty { try? handle.write(contentsOf: data) }
      try? handle.synchronize()
      try? handle.close()
    }
  }

  // MARK: - Flushing

  /// Call with `lock` held.
  private func scheduleFlushLocked() {
    guard !flushScheduled else { return }
    flushScheduled = true
    ioQueue.asyncAfter(deadline: .now() + Self.flushInterval) { [weak self] in
      self?.flush()
    }
  }

  private func flush() {
    let data: Data = lock.withLock {
      flushScheduled = false
      let data = buffer
      buffer = Data()
      return data
    }
    if !data.isEmpty { try? handle.write(contentsOf: data) }
  }
}
