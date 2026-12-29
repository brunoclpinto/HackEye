//
//  AppVersionTests.swift
//  HackEyeTests
//
//  The app's marketing version matches the milestone constant (HKA26.3 A0.1).
//

import Foundation
import Testing
@testable import HackEye

struct AppVersionTests {
    /// The test bundle is hosted by the app (TEST_HOST), so `Bundle.main` is HackEye.app.
    @Test func marketingVersionMatchesMilestone() {
        #expect(Bundle.main.bundleIdentifier == "pt.brulai.HackEye")
        let v = Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String
        #expect(v == AppMilestone.version)
    }
}

struct AppVersionInfoTests {
    @Test func spokenLabelReadsVersionBuildAndLab() {
        let info = AppVersionInfo(version: "26.3", build: "4", labVersion: "v26.5.22")
        #expect(info.spokenLabel == "App version 26.3, build 4, Lab v26.5.22")
        #expect(info.versionLine == "Version 26.3 (4)")
        #expect(info.labLine == "Lab v26.5.22")
    }

    @Test func currentReadsTheBundleAndTheBundledConfig() throws {
        let info = AppVersionInfo.current()
        #expect(info.version == AppMilestone.version)
        #expect(info.labVersion == (try DeviceConfig.bundled().labVersion))
        #expect(info.build == Bundle.main.object(forInfoDictionaryKey: "CFBundleVersion") as? String)
    }
}
