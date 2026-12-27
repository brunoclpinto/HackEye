//
//  CaptureSettings.swift
//  HackEye
//
//  The main menu's Capture feed settings, saved in UserDefaults (the UI binds the same keys with @AppStorage).
//

import Foundation

/// Where the camera is worn (Lab spec section 1 and 4.1 `mount`).
public nonisolated enum MountLocation: String, CaseIterable, Sendable {
  case chest
  case head
  case hand

  /// As used in recording names: `Chest`, `Head`, `Hand`.
  public var namePart: String { rawValue.capitalized }
}

/// Which side of the body the camera is on.
public nonisolated enum MountSide: String, CaseIterable, Sendable {
  case left
  case center
  case right
}

/// A snapshot of the Capture feed settings.
public nonisolated struct CaptureSettings: Sendable {
  public enum Key {
    public static let enabled = "captureFeed.enabled"
    public static let location = "captureFeed.location"
    public static let side = "captureFeed.side"
    /// Metres; 0 means not set.
    public static let userHeightM = "captureFeed.userHeightM"
    /// ARKit recording mode (HKA26.2): an ARSession replaces the AVCapture session. Default off.
    public static let arkit = "captureFeed.arkit"
    /// Record the video at the analysis resolution (long side `workLongSide`) instead of the camera's. Default on.
    public static let workResolution = "captureFeed.workResolution"
  }

  /// The long side of the video written at work resolution: the seg input width.
  public static let workLongSide = 1280

  public var enabled: Bool
  public var location: MountLocation
  public var side: MountSide
  public var userHeightM: Double?
  /// Record through ARKit (world tracking, sceneDepth, planes) instead of the AVCapture session. Only used
  /// while `enabled` is on.
  public var arkit = false
  /// Write the video at work resolution (`workLongSide`); the telemetry K is scaled to it.
  public var workResolution = true

  /// Reads the saved settings (defaults: off, chest, center, no height, ARKit off).
  public static func current(_ defaults: UserDefaults = .standard) -> CaptureSettings {
    let height = defaults.double(forKey: Key.userHeightM)
    return CaptureSettings(
      enabled: defaults.bool(forKey: Key.enabled),
      location: MountLocation(rawValue: defaults.string(forKey: Key.location) ?? "") ?? .chest,
      side: MountSide(rawValue: defaults.string(forKey: Key.side) ?? "") ?? .center,
      userHeightM: height > 0 ? height : nil,
      arkit: defaults.bool(forKey: Key.arkit),
      workResolution: defaults.object(forKey: Key.workResolution) as? Bool ?? true
    )
  }
}
