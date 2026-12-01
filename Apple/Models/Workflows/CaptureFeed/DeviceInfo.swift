//
//  DeviceInfo.swift
//  HackEye
//
//  Device, OS and app identity for the recording header (Lab spec section 4.1 `device`).
//

import Foundation

public nonisolated enum DeviceInfo {
  /// Hardware model identifier from `uname`, for example `iPhone13,4`.
  public static var modelIdentifier: String {
    var system = utsname()
    _ = uname(&system)
    return withUnsafeBytes(of: system.machine) { raw in
      String(decoding: raw.prefix(while: { $0 != 0 }), as: UTF8.self)
    }
  }

  /// Marketing name for iPhone 12 to 16 identifiers; unknown identifiers are returned as they are.
  public static var marketingName: String {
    let identifier = modelIdentifier
    return marketingNames[identifier] ?? identifier
  }

  /// For example `iOS 27.2.1`.
  public static var osVersion: String {
    let version = ProcessInfo.processInfo.operatingSystemVersion
    return "iOS \(version.majorVersion).\(version.minorVersion).\(version.patchVersion)"
  }

  /// For example `HackEye 26.1 (1)`.
  public static var appVersion: String {
    let short = Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "?"
    let build = Bundle.main.object(forInfoDictionaryKey: "CFBundleVersion") as? String ?? "?"
    return "HackEye \(short) (\(build))"
  }

  /// The `device` and `app` identity for a recording header.
  public static func telemetryDevice() -> TelemetryHeader.Device {
    TelemetryHeader.Device(
      model: modelIdentifier,
      marketing: marketingName,
      os: osVersion,
      app: appVersion
    )
  }

  private static let marketingNames: [String: String] = [
    // iPhone 12 family
    "iPhone13,1": "iPhone 12 mini",
    "iPhone13,2": "iPhone 12",
    "iPhone13,3": "iPhone 12 Pro",
    "iPhone13,4": "iPhone 12 Pro Max",
    // iPhone SE (2nd generation) and iPhone 11 family
    "iPhone12,8": "iPhone SE (2nd generation)",
    "iPhone12,1": "iPhone 11",
    "iPhone12,3": "iPhone 11 Pro",
    "iPhone12,5": "iPhone 11 Pro Max",
    // iPhone 13 family
    "iPhone14,4": "iPhone 13 mini",
    "iPhone14,5": "iPhone 13",
    "iPhone14,2": "iPhone 13 Pro",
    "iPhone14,3": "iPhone 13 Pro Max",
    "iPhone14,6": "iPhone SE (3rd generation)",
    // iPhone 14 family
    "iPhone14,7": "iPhone 14",
    "iPhone14,8": "iPhone 14 Plus",
    "iPhone15,2": "iPhone 14 Pro",
    "iPhone15,3": "iPhone 14 Pro Max",
    // iPhone 15 family
    "iPhone15,4": "iPhone 15",
    "iPhone15,5": "iPhone 15 Plus",
    "iPhone16,1": "iPhone 15 Pro",
    "iPhone16,2": "iPhone 15 Pro Max",
    // iPhone 16 family
    "iPhone17,3": "iPhone 16",
    "iPhone17,4": "iPhone 16 Plus",
    "iPhone17,1": "iPhone 16 Pro",
    "iPhone17,2": "iPhone 16 Pro Max",
    "iPhone17,5": "iPhone 16e",
  ]
}
