//
//  SchedulerPaceTests.swift
//  HackEyeTests
//
//  HKA26.4 26.4.1: the pace switch's due rule, header label and free default.
//

import Foundation
import Testing
@testable import HackEye

struct SchedulerPaceTests {
  /// A 30 fps feed with timestamp jitter, offered to an always-idle queue: 3 fps takes every 10th frame.
  @Test func threeFpsTakesEveryTenthFrameOfA30FpsFeed() {
    var last: Double?
    var taken: [Int] = []
    for i in 0..<300 {
      let jitter = Double((i * 7919) % 11 - 5) * 0.0004  // within ±2 ms
      let t = 100 + Double(i) / 30 + jitter
      if SchedulerPace.isDue(t, last: last, fps: 3) {
        taken.append(i)
        last = t
      }
    }
    #expect(taken == Array(stride(from: 0, to: 300, by: 10)))
  }

  /// A late frame (the queue was busy) restarts the period from its own time.
  @Test func periodRestartsFromTheLastAnalysedFrame() {
    #expect(SchedulerPace.isDue(0, last: nil, fps: 3))
    #expect(!SchedulerPace.isDue(0.30, last: 0, fps: 3))
    #expect(SchedulerPace.isDue(0.32, last: 0, fps: 3))
    #expect(!SchedulerPace.isDue(0.60, last: 0.45, fps: 3))
  }

  /// 26.4.15: without the launch argument the pace is static, 5 fps recording, 8 fps live-only; the override wins.
  @Test func staticPacePerMode() throws {
    let d = try #require(UserDefaults(suiteName: "SchedulerPaceTests"))
    d.removeObject(forKey: SchedulerPace.key)
    #expect(SchedulerPace.fps(recording: true, d) == 5)
    #expect(SchedulerPace.fps(recording: false, d) == 8)
    #expect(SchedulerPace.label(SchedulerPace.fps(recording: false, d)) == "paced-8fps")
    d.set(0.0, forKey: SchedulerPace.key)
    #expect(SchedulerPace.fps(recording: true, d) == 0)
    #expect(SchedulerPace.fps(recording: false, d) == 0)
    d.set(3.0, forKey: SchedulerPace.key)
    #expect(SchedulerPace.fps(recording: false, d) == 3)
    d.removePersistentDomain(forName: "SchedulerPaceTests")
  }

  @Test func zeroIsFreeRunning() {
    #expect(SchedulerPace.isDue(0.001, last: 0, fps: 0))
    #expect(SchedulerPace.label(0) == "free")
    #expect(SchedulerPace.label(3) == "paced-3fps")
    #expect(SchedulerPace.label(2.5) == "paced-2.5fps")
  }
}
