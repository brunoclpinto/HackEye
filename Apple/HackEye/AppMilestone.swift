//
//  AppMilestone.swift
//  HackEye
//
//  The app version: the git milestone plus the step (HKA26.3, step 12 -> "26.3.12"), as the Lab's minors. It must
//  equal the app target's MARKETING_VERSION; a unit test checks it. Update both with every finished step.
//

import Foundation

enum AppMilestone {
    static let version = "26.3.16"
}

/// What the Settings tab shows about the build: the app's version and build from `Bundle.main` and the Lab version
/// of the bundled device config (the value the timings and live headers write).
struct AppVersionInfo: Equatable {
    var version: String
    var build: String
    var labVersion: String

    static func current(_ bundle: Bundle = .main) -> AppVersionInfo {
        AppVersionInfo(
            version: bundle.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "?",
            build: bundle.object(forInfoDictionaryKey: "CFBundleVersion") as? String ?? "?",
            labVersion: (try? DeviceConfig.bundled().labVersion) ?? "unknown")
    }

    var versionLine: String { "Version \(version) (\(build))" }
    var labLine: String { "Lab \(labVersion)" }
    /// What VoiceOver reads, as one element.
    var spokenLabel: String { "App version \(version), build \(build), Lab \(labVersion)" }
}
