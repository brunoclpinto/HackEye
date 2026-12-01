//
//  RecordingNamer.swift
//  HackEye
//
//  Names and creates the folder of each Capture feed recording: `<Location>-<side>-<iphone|meta>-<NNNN>`
//  (Lab spec `common/docs/iphone-recording.md` section 1). One counter per source, kept in UserDefaults.
//  Recordings go to `Documents/HackEye/<name>/`, where the old debug saver wrote its sessions.
//

import Foundation

public nonisolated enum RecordingNamer {
  /// `<Documents>/HackEye`, visible in the Files app.
  public static var rootFolder: URL {
    FileManager.default
      .urls(for: .documentDirectory, in: .userDomainMask)[0]
      .appendingPathComponent("HackEye", isDirectory: true)
  }

  /// Picks the next free name for `source`, creates its folder under `root` and returns both.
  /// The counter moves past any folder that already exists, so no recording is ever overwritten.
  public static func next(
    location: MountLocation,
    side: MountSide,
    source: CameraCaptureInfo.Source,
    root: URL = rootFolder,
    defaults: UserDefaults = .standard
  ) throws -> (name: String, folder: URL) {
    let fileManager = FileManager.default
    let counterKey = "captureFeed.counter.\(source.rawValue)"
    var number = defaults.integer(forKey: counterKey) + 1

    var name = makeName(location: location, side: side, source: source, number: number)
    var folder = root.appendingPathComponent(name, isDirectory: true)
    while fileManager.fileExists(atPath: folder.path) {
      number += 1
      name = makeName(location: location, side: side, source: source, number: number)
      folder = root.appendingPathComponent(name, isDirectory: true)
    }

    try fileManager.createDirectory(at: folder, withIntermediateDirectories: true)
    defaults.set(number, forKey: counterKey)
    return (name: name, folder: folder)
  }

  private static func makeName(
    location: MountLocation,
    side: MountSide,
    source: CameraCaptureInfo.Source,
    number: Int
  ) -> String {
    "\(location.namePart)-\(side.rawValue)-\(source.rawValue)-\(String(format: "%04d", number))"
  }
}
