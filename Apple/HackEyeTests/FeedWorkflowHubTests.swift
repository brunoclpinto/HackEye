//
//  FeedWorkflowHubTests.swift
//  HackEyeTests
//
//  `FeedWorkflowHub` fan-out: start, consume, stop, and workflows that fail to start (Lab spec / plan v26.1.1).
//

import Foundation
import Testing
@testable import HackEye

@Suite("Feed workflow hub")
struct FeedWorkflowHubTests {

  struct FakeError: Error {}

  /// Records what it was given. Thread-safe: the hub calls it from the camera's queue.
  nonisolated final class FakeWorkflow: FeedWorkflow, @unchecked Sendable {
    let id: String
    private let failsToStart: Bool
    private let lock = NSLock()
    private var startAttempts = 0
    private var startedWith: [CameraCaptureInfo] = []
    private var consumed: [String] = []
    private var stops = 0

    init(id: String, failsToStart: Bool = false) {
      self.id = id
      self.failsToStart = failsToStart
    }

    func start(camera: CameraCaptureInfo) async throws {
      lock.withLock { startAttempts += 1 }
      if failsToStart { throw FakeError() }
      lock.withLock { startedWith.append(camera) }
    }

    func consume(_ event: CameraEvent) {
      guard case .drop(_, let reason) = event else { return }
      lock.withLock { consumed.append(reason) }
    }

    func stop() async {
      lock.withLock { stops += 1 }
    }

    var attempts: Int { lock.withLock { startAttempts } }
    var starts: [CameraCaptureInfo] { lock.withLock { startedWith } }
    var reasons: [String] { lock.withLock { consumed } }
    var stopCount: Int { lock.withLock { stops } }
  }

  private func makeCamera() -> CameraCaptureInfo {
    CameraCaptureInfo(
      source: .iphone, deviceType: "builtInWideAngleCamera", position: "back", uniqueID: "test-camera",
      formatW: 1920, formatH: 1080, fieldOfViewDeg: 69.4, geometricDistortionCorrection: true,
      stabilization: "off", zoom: 1.0, hdr: false, colorSpace: "sRGB",
      intrinsicsDelivery: true, fps: 30, orientation: .portrait, rotationAppliedDeg: 90, hasDepth: false
    )
  }

  @Test func startStartsEveryWorkflowWithTheCameraInfo() async {
    let a = FakeWorkflow(id: "a")
    let b = FakeWorkflow(id: "b")
    let hub = FeedWorkflowHub()
    hub.setWorkflows([a, b])

    let camera = makeCamera()
    await hub.start(camera: camera)

    #expect(a.starts.count == 1)
    #expect(b.starts.count == 1)
    #expect(a.starts.first?.uniqueID == "test-camera")
    #expect(b.starts.first?.formatW == 1920)
  }

  @Test func consumeReachesEveryActiveWorkflow() async {
    let a = FakeWorkflow(id: "a")
    let b = FakeWorkflow(id: "b")
    let hub = FeedWorkflowHub()
    hub.setWorkflows([a, b])
    await hub.start(camera: makeCamera())

    hub.consume(.drop(hostTime: 1.0, reason: "outOfBuffers"))
    hub.consume(.drop(hostTime: 2.0, reason: "frameWasLate"))

    #expect(a.reasons == ["outOfBuffers", "frameWasLate"])
    #expect(b.reasons == ["outOfBuffers", "frameWasLate"])
  }

  @Test func stopStopsEveryWorkflowAndConsumeReachesNone() async {
    let a = FakeWorkflow(id: "a")
    let b = FakeWorkflow(id: "b")
    let hub = FeedWorkflowHub()
    hub.setWorkflows([a, b])
    await hub.start(camera: makeCamera())

    await hub.stop()
    #expect(a.stopCount == 1)
    #expect(b.stopCount == 1)

    hub.consume(.drop(hostTime: 3.0, reason: "afterStop"))
    #expect(a.reasons.isEmpty)
    #expect(b.reasons.isEmpty)
  }

  @Test func workflowThatFailsToStartIsLeftOut() async {
    let good = FakeWorkflow(id: "good")
    let bad = FakeWorkflow(id: "bad", failsToStart: true)
    let hub = FeedWorkflowHub()
    hub.setWorkflows([good, bad])
    await hub.start(camera: makeCamera())

    #expect(bad.attempts == 1)
    hub.consume(.drop(hostTime: 4.0, reason: "x"))
    #expect(good.reasons == ["x"])
    #expect(bad.reasons.isEmpty)

    await hub.stop()
    #expect(good.stopCount == 1)
    #expect(bad.stopCount == 0)
  }

  @Test func consumeBeforeStartReachesNone() {
    let a = FakeWorkflow(id: "a")
    let hub = FeedWorkflowHub()
    hub.setWorkflows([a])

    hub.consume(.drop(hostTime: 5.0, reason: "early"))
    #expect(a.reasons.isEmpty)
  }
}
