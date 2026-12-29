//
//  MetricKitArchive.swift
//  HackEye
//
//  HKA26.3 A0.7: saves the MetricKit payloads the system delivers (daily aggregates, up to 24 h late) as
//  `Documents/metrickit/<date>-<kind>.json`, and copies the ones not exported yet next to a recording when it
//  ends (the app has no export step: the recordings are copied out of Documents by hand).
//

import Foundation
import MetricKit

public nonisolated final class MetricKitArchive: NSObject, MXMetricManagerSubscriber, @unchecked Sendable {
  public static let shared = MetricKitArchive()

  /// `Documents/metrickit`.
  public let directory: URL
  private let lock = NSLock()
  private static let exportedMarker = ".exported"

  public init(directory: URL? = nil) {
    let docs = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0]
    self.directory = directory ?? docs.appendingPathComponent("metrickit", isDirectory: true)
    super.init()
  }

  /// Subscribes at app start.
  public func start() { MXMetricManager.shared.add(self) }

  public func didReceive(_ payloads: [MXMetricPayload]) {
    for p in payloads { save(p.jsonRepresentation(), date: p.timeStampEnd, kind: "metrics") }
  }

  public func didReceive(_ payloads: [MXDiagnosticPayload]) {
    for p in payloads { save(p.jsonRepresentation(), date: p.timeStampEnd, kind: "diagnostics") }
  }

  /// Writes `<date>-<kind>.json` (`-2`, `-3` ... when that name exists). Returns the file.
  @discardableResult
  public func save(_ json: Data, date: Date, kind: String) -> URL? {
    lock.withLock {
      let fm = FileManager.default
      do {
        try fm.createDirectory(at: directory, withIntermediateDirectories: true)
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.dateFormat = "yyyy-MM-dd"
        let base = "\(f.string(from: date))-\(kind)"
        var url = directory.appendingPathComponent("\(base).json")
        var n = 2
        while fm.fileExists(atPath: url.path) {
          url = directory.appendingPathComponent("\(base)-\(n).json")
          n += 1
        }
        try json.write(to: url, options: .atomic)
        return url
      } catch {
        print("[MetricKit] cannot save a payload: \(error)")
        return nil
      }
    }
  }

  /// Copies the payload files written since the last export into `folder/metrickit/` and remembers them.
  /// Returns the names copied.
  @discardableResult
  public func exportNew(to folder: URL) -> [String] {
    lock.withLock {
      let fm = FileManager.default
      let markerURL = directory.appendingPathComponent(Self.exportedMarker)
      let done = Set(((try? String(contentsOf: markerURL, encoding: .utf8)) ?? "").split(separator: "\n").map(String.init))
      let names = ((try? fm.contentsOfDirectory(atPath: directory.path)) ?? [])
        .filter { $0.hasSuffix(".json") && !done.contains($0) }.sorted()
      guard !names.isEmpty else { return [] }
      let target = folder.appendingPathComponent("metrickit", isDirectory: true)
      var copied: [String] = []
      do {
        try fm.createDirectory(at: target, withIntermediateDirectories: true)
        for name in names {
          let dst = target.appendingPathComponent(name)
          if fm.fileExists(atPath: dst.path) { try fm.removeItem(at: dst) }
          try fm.copyItem(at: directory.appendingPathComponent(name), to: dst)
          copied.append(name)
        }
      } catch {
        print("[MetricKit] export failed: \(error)")
      }
      if !copied.isEmpty {
        let all = (done.union(copied)).sorted().joined(separator: "\n")
        try? all.write(to: markerURL, atomically: true, encoding: .utf8)
      }
      return copied
    }
  }
}
