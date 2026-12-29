//
//  CaptureSettingsTests.swift
//  HackEyeTests
//
//  `CaptureSettings.current` defaults and saved values.
//

import Foundation
import Testing
@testable import HackEye

@Suite("Capture settings")
struct CaptureSettingsTests {

  private func withDefaults(_ body: (UserDefaults) -> Void) {
    let suite = UUID().uuidString
    let defaults = UserDefaults(suiteName: suite)!
    defer { defaults.removePersistentDomain(forName: suite) }
    body(defaults)
  }

  @Test func defaultsWhenNothingIsSaved() {
    withDefaults { defaults in
      let settings = CaptureSettings.current(defaults)

      #expect(settings.enabled == false)
      #expect(settings.location == .chest)
      #expect(settings.side == .center)
      #expect(settings.userHeightM == nil)
      #expect(settings.workResolution == true)
    }
  }

  @Test func workResolutionCanBeTurnedOff() {
    withDefaults { defaults in
      defaults.set(false, forKey: CaptureSettings.Key.workResolution)
      #expect(CaptureSettings.current(defaults).workResolution == false)
    }
  }

  @Test func readsSavedValues() {
    withDefaults { defaults in
      defaults.set(true, forKey: CaptureSettings.Key.enabled)
      defaults.set("head", forKey: CaptureSettings.Key.location)
      defaults.set("left", forKey: CaptureSettings.Key.side)
      defaults.set(1.78, forKey: CaptureSettings.Key.userHeightM)

      let settings = CaptureSettings.current(defaults)

      #expect(settings.enabled == true)
      #expect(settings.location == .head)
      #expect(settings.side == .left)
      #expect(settings.userHeightM == 1.78)
    }
  }

  @Test func zeroHeightMeansNotSet() {
    withDefaults { defaults in
      defaults.set(0.0, forKey: CaptureSettings.Key.userHeightM)

      #expect(CaptureSettings.current(defaults).userHeightM == nil)
    }
  }

  @Test func unknownSavedStringsFallBackToDefaults() {
    withDefaults { defaults in
      defaults.set("pocket", forKey: CaptureSettings.Key.location)
      defaults.set("top", forKey: CaptureSettings.Key.side)

      let settings = CaptureSettings.current(defaults)
      #expect(settings.location == .chest)
      #expect(settings.side == .center)
    }
  }

  @Test func migrationRemovesTheRetiredKeysAndKeepsTheRest() {
    withDefaults { defaults in
      defaults.set(false, forKey: "live.guidance")
      defaults.set(true, forKey: "captureFeed.arkit")
      defaults.set("head", forKey: CaptureSettings.Key.location)

      LegacySettingsMigration.run(defaults)
      LegacySettingsMigration.run(defaults)  // idempotent

      #expect(defaults.object(forKey: "live.guidance") == nil)
      #expect(defaults.object(forKey: "captureFeed.arkit") == nil)
      #expect(CaptureSettings.current(defaults).location == .head)
    }
  }

  @MainActor
  @Test func liveRunsWithoutCaptureFeedAndRecordsWithIt() {
    var off = CaptureSettings.current(UserDefaults(suiteName: UUID().uuidString)!)
    off.enabled = false
    #expect(CameraViewModel.workflows(capture: off).map(\.id) == ["live"])
    var on = off
    on.enabled = true
    #expect(CameraViewModel.workflows(capture: on).map(\.id) == ["CaptureFeed", "live"])
  }
}
