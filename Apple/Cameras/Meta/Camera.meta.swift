//
//  Camera.meta.swift
//  HackEye
//
//  Created by Bruno Pinto on 25/02/2026.
//

import CoreImage
import MWDATCore
import MWDATCamera
internal import UIKit

// MARK: - CameraMeta

public actor CameraMeta: Camera {
  public private(set) var state: CameraState = .disconnected(.notInit)
  public let name: String
  public let zoom: String = ""

  private let wearables: WearablesInterface
  private let deviceSelector: AutoDeviceSelector
  private var stateContinuations: [AsyncStream<CameraState>.Continuation] = []

  // SDK session objects
  private var deviceSession: DeviceSession?
  private var streamSession: StreamSession?

  // Listener tokens
  private var deviceStateToken: (any AnyListenerToken)?
  private var deviceErrorToken: (any AnyListenerToken)?
  private var streamStateToken: (any AnyListenerToken)?
  private var videoToken: (any AnyListenerToken)?
  private var streamErrorToken: (any AnyListenerToken)?

  // Monitoring
  private var deviceMonitorTask: Task<Void, Never>?
  private var eventsCallback: (@Sendable (CameraEvent) -> Void)?

  init(wearables: WearablesInterface) {
    self.wearables = wearables
    self.deviceSelector = AutoDeviceSelector(wearables: wearables)
    self.name = String(localized: "Meta Glasses")
  }

  // MARK: - Connect

  public func connect(events: @escaping @Sendable (CameraEvent) -> Void) async {
    switch state {
      case
          .connected,
          .connecting,
          .disconnecting,
          .started,
          .starting,
          .stopped,
          .stopping,
          .forceDisconnect:
        return
      case .disconnected:
        break
    }
    setState(.connecting)
    eventsCallback = events

    // 1 — Check / request camera permission.
    do {
      let status = try await wearables.checkPermissionStatus(.camera)
      if status != .granted {
        let granted = try await wearables.requestPermission(.camera)
        guard granted == .granted else {
          setState(.disconnected(.noPermissions))
          return
        }
      }
    } catch {
      setState(.disconnected(.noPermissions))
      return
    }

    // 2 — Wait for a device to become available via AutoDeviceSelector.
    print("[CameraMeta] waiting for active device…")
    let hasDevice = await waitForActiveDevice(timeout: .seconds(15))
    guard hasDevice else {
      print("[CameraMeta] no active device found within timeout")
      setState(.disconnected(.noDevice))
      return
    }
    print("[CameraMeta] active device available: \(deviceSelector.activeDevice as Any)")

    // 3 — Create and start the DeviceSession.
    guard let session = await createAndStartSession() else {
      setState(.disconnected(.noSession))
      return
    }

    // 4 — Add the stream capability (session is now .started).
    guard let stream = addStream(to: session) else {
      session.stop()
      deviceSession = nil
      setState(.disconnected(.noSession))
      return
    }

    // 5 — Set up runtime observers.
    setupDeviceSessionObservers(session)
    setupStreamObservers(stream, events: events)

    // 6 — Start device monitoring for disconnect/reconnect.
    startDeviceMonitoring()

    setState(.connected)
  }

  // MARK: - Disconnect

  public func disconnect() async {
    switch state {
      case
          .connecting,
          .disconnecting,
          .starting,
          .stopping,
          .disconnected:
        return
      case .started:
        await stop()
      case
          .forceDisconnect,
          .stopped,
          .connected:
        break
    }
    setState(.disconnecting)
    await teardown()
    setState(.disconnected(nil))
  }

  // MARK: - Start

  public func start() async {
    switch state {
      case
          .connecting,
          .disconnecting,
          .starting,
          .stopping,
          .disconnected(_),
          .forceDisconnect,
          .started:
        return
      case
          .connected,
          .stopped:
        break
    }
    setState(.starting)
    guard let streamSession else {
      setState(.disconnected(.noSession))
      return
    }
    await streamSession.start()
    setState(.started)
  }

  // MARK: - Stop

  public func stop() async {
    switch state {
      case
          .connecting,
          .disconnecting,
          .starting,
          .stopping,
          .disconnected(_),
          .forceDisconnect,
          .stopped,
          .connected:
        return
      case .started:
        break
    }
    setState(.stopping)
    await streamSession?.stop()
    setState(.stopped)
  }

  // MARK: - Session Setup

  /// Creates a DeviceSession using AutoDeviceSelector, starts it,
  /// and waits for it to reach `.started` before returning.
  private func createAndStartSession() async -> DeviceSession? {
    let session: DeviceSession
    do {
      session = try wearables.createSession(deviceSelector: deviceSelector)
    } catch {
      print("[CameraMeta] createSession failed: \(error)")
      return nil
    }
    self.deviceSession = session

    // Get stateStream BEFORE calling start() to avoid missing the .started emission.
    let stateStream = session.stateStream()
    do {
      try session.start()
      print("[CameraMeta] DeviceSession.start() called, state: \(session.state)")
    } catch {
      print("[CameraMeta] DeviceSession.start() failed: \(error)")
      deviceSession = nil
      return nil
    }

    // Wait for .started (or bail on .stopped).
    for await sdkState in stateStream {
      print("[CameraMeta] DeviceSession state: \(sdkState)")
      if sdkState == .started { return session }
      if sdkState == .stopped {
        print("[CameraMeta] DeviceSession went to .stopped before .started")
        deviceSession = nil
        return nil
      }
    }

    print("[CameraMeta] DeviceSession stateStream ended unexpectedly")
    deviceSession = nil
    return nil
  }

  /// Adds a StreamSession capability to an already-started DeviceSession.
  private func addStream(to session: DeviceSession) -> StreamSession? {
    let config = StreamSessionConfig(
      videoCodec: .raw,
      resolution: .high,
      frameRate: 7
    )
    let stream: StreamSession?
    do {
      stream = try session.addStream(config: config)
    } catch {
      print("[CameraMeta] addStream failed: \(error)")
      return nil
    }
    guard let stream else {
      print("[CameraMeta] addStream returned nil (session state: \(session.state))")
      return nil
    }
    self.streamSession = stream
    print("[CameraMeta] StreamSession created, state: \(stream.state)")
    return stream
  }

  // MARK: - Observers

  private func setupDeviceSessionObservers(_ session: DeviceSession) {
    deviceStateToken = session.statePublisher.listen { [weak self] sdkState in
      Task { [weak self] in
        await self?.handleDeviceSessionState(sdkState)
      }
    }
    deviceErrorToken = session.errorPublisher.listen { [weak self] sdkError in
      Task { [weak self] in
        print("[CameraMeta] DeviceSession error: \(sdkError)")
        await self?.forceDisconnect()
      }
    }
  }

  private func setupStreamObservers(_ stream: StreamSession, events: @escaping @Sendable (CameraEvent) -> Void) {
    streamStateToken = stream.statePublisher.listen { [weak self] sdkState in
      Task { [weak self] in
        await self?.handleStreamSessionState(sdkState)
      }
    }
    // Every frame goes out: consumers return at once and work on their own queue.
    videoToken = stream.videoFramePublisher.listen { videoFrame in
      events(.frame(CameraFrame(sampleBuffer: videoFrame.sampleBuffer, hostTime: HostClock.now())))
    }
    streamErrorToken = stream.errorPublisher.listen { [weak self] sdkError in
      Task { [weak self] in
        print("[CameraMeta] StreamSession error: \(sdkError)")
        await self?.forceDisconnect()
      }
    }
  }

  // MARK: - SDK State Handling

  private func handleDeviceSessionState(_ sdkState: DeviceSessionState) async {
    switch sdkState {
      case .started:
        break
      case .paused:
        if state == .started {
          setState(.stopped)
        }
      case .stopped:
        // DeviceSession.stopped is terminal — must tear down.
        await forceDisconnect()
      case .idle, .starting, .stopping:
        break
    }
  }

  private func handleStreamSessionState(_ sdkState: StreamSessionState) async {
    switch sdkState {
      case .streaming:
        if state == .starting { return }
        setState(.started)
      case .stopped, .paused:
        if state == .started || state == .starting {
          setState(.stopped)
        }
      case .waitingForDevice, .starting, .stopping:
        break
    }
  }

  // MARK: - Device Monitoring

  /// Waits for AutoDeviceSelector to report an active device.
  private nonisolated func waitForActiveDevice(timeout: Duration) async -> Bool {
    await withTaskGroup(of: Bool.self) { group in
      group.addTask { [deviceSelector] in
        for await device in deviceSelector.activeDeviceStream() {
          if device != nil { return true }
        }
        return false
      }
      group.addTask {
        try? await Task.sleep(for: timeout)
        return false
      }
      let result = await group.next() ?? false
      group.cancelAll()
      return result
    }
  }

  /// Monitors device availability. If the device is lost, tears down the session.
  private func startDeviceMonitoring() {
    deviceMonitorTask?.cancel()
    deviceMonitorTask = Task { [weak self, deviceSelector] in
      // Skip the first emission (current state) — we only care about changes.
      var isFirst = true
      for await device in deviceSelector.activeDeviceStream() {
        guard let self else { return }
        if isFirst { isFirst = false; continue }
        if device == nil {
          print("[CameraMeta] device lost, forcing disconnect")
          await self.forceDisconnect()
          return
        }
      }
    }
  }

  // MARK: - Teardown

  private func forceDisconnect() async {
    state = .forceDisconnect
    await disconnect()
  }

  private func teardown() async {
    deviceMonitorTask?.cancel()
    deviceMonitorTask = nil
    eventsCallback = nil
    await cancelAllTokens()
    await streamSession?.stop()
    streamSession = nil
    deviceSession?.stop()
    deviceSession = nil
  }

  private func cancelAllTokens() async {
    await deviceStateToken?.cancel()
    await deviceErrorToken?.cancel()
    await streamStateToken?.cancel()
    await videoToken?.cancel()
    await streamErrorToken?.cancel()
    deviceStateToken = nil
    deviceErrorToken = nil
    streamStateToken = nil
    videoToken = nil
    streamErrorToken = nil
  }
}

// MARK: - Publisher

public extension CameraMeta {
  func stateUpdates() -> AsyncStream<CameraState> {
    AsyncStream { cont in
      stateContinuations.append(cont)
      cont.yield(state)
    }
  }

  private func setState(_ newState: CameraState) {
    state = newState
    stateContinuations.forEach { $0.yield(newState) }
  }
}

/// Feed description
public extension CameraMeta {
  /// The glasses stream as configured in `addStream`. Nil until the stream session exists.
  func captureInfo() -> CameraCaptureInfo? {
    guard let streamSession else { return nil }
    let config = streamSession.streamSessionConfig
    let size = config.resolution.videoFrameSize
    return CameraCaptureInfo(
      source: .meta, deviceType: "metaGlasses", position: "glasses",
      uniqueID: deviceSelector.activeDevice ?? "unknown",
      formatW: Int(size.width), formatH: Int(size.height),
      fieldOfViewDeg: nil, geometricDistortionCorrection: nil,
      stabilization: "unknown", zoom: nil, hdr: nil, colorSpace: nil,
      intrinsicsDelivery: false, fps: Double(config.frameRate),
      orientation: nil, rotationAppliedDeg: 0, hasDepth: false
    )
  }
}
