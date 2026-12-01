//
//  RecordingNamerTests.swift
//  HackEyeTests
//
//  `RecordingNamer` names and per-source counters (Lab spec section 1).
//

import Foundation
import Testing
@testable import HackEye

@Suite("Recording namer")
struct RecordingNamerTests {

  /// A temp root folder and a fresh UserDefaults suite, removed when `body` returns.
  private func withFixtures(_ body: (URL, UserDefaults) throws -> Void) rethrows {
    let root = FileManager.default.temporaryDirectory
      .appendingPathComponent("namer-\(UUID().uuidString)", isDirectory: true)
    let suite = UUID().uuidString
    let defaults = UserDefaults(suiteName: suite)!
    defer {
      try? FileManager.default.removeItem(at: root)
      defaults.removePersistentDomain(forName: suite)
    }
    try body(root, defaults)
  }

  @Test func firstNameIsNumberedFromOneAndFolderIsCreated() throws {
    try withFixtures { root, defaults in
      let first = try RecordingNamer.next(
        location: .chest, side: .center, source: .iphone, root: root, defaults: defaults)

      #expect(first.name == "Chest-center-iphone-0001")
      #expect(first.folder == root.appendingPathComponent("Chest-center-iphone-0001", isDirectory: true))
      #expect(FileManager.default.fileExists(atPath: first.folder.path))
    }
  }

  @Test func nextNameIncrementsCounter() throws {
    try withFixtures { root, defaults in
      _ = try RecordingNamer.next(location: .chest, side: .center, source: .iphone, root: root, defaults: defaults)
      let second = try RecordingNamer.next(location: .chest, side: .center, source: .iphone, root: root, defaults: defaults)

      #expect(second.name == "Chest-center-iphone-0002")
      #expect(FileManager.default.fileExists(atPath: second.folder.path))
    }
  }

  @Test func countersArePerSource() throws {
    try withFixtures { root, defaults in
      _ = try RecordingNamer.next(location: .chest, side: .center, source: .iphone, root: root, defaults: defaults)
      _ = try RecordingNamer.next(location: .chest, side: .center, source: .iphone, root: root, defaults: defaults)
      let meta = try RecordingNamer.next(location: .chest, side: .center, source: .meta, root: root, defaults: defaults)

      #expect(meta.name == "Chest-center-meta-0001")
    }
  }

  @Test func locationAndSideAreInName() throws {
    try withFixtures { root, defaults in
      let named = try RecordingNamer.next(location: .head, side: .left, source: .iphone, root: root, defaults: defaults)

      #expect(named.name == "Head-left-iphone-0001")
    }
  }

  @Test func existingFolderIsSkipped() throws {
    try withFixtures { root, defaults in
      _ = try RecordingNamer.next(location: .head, side: .left, source: .iphone, root: root, defaults: defaults)
      _ = try RecordingNamer.next(location: .head, side: .left, source: .iphone, root: root, defaults: defaults)

      // Someone already has folder 0003 (for example from an older session): the counter must move past it.
      let taken = root.appendingPathComponent("Head-left-iphone-0003", isDirectory: true)
      try FileManager.default.createDirectory(at: taken, withIntermediateDirectories: true)

      let next = try RecordingNamer.next(location: .head, side: .left, source: .iphone, root: root, defaults: defaults)
      #expect(next.name == "Head-left-iphone-0004")
      #expect(FileManager.default.fileExists(atPath: next.folder.path))
    }
  }

  @Test func mountLocationNameParts() {
    #expect(MountLocation.chest.namePart == "Chest")
    #expect(MountLocation.head.namePart == "Head")
    #expect(MountLocation.hand.namePart == "Hand")
  }
}
