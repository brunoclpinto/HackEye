//
//  Camera.view.model.swift
//  HackEye
//
//  Created by Bruno Pinto on 27/02/2026.
//

import SwiftUI
internal import Combine
import AVFoundation
import CoreImage

/// Describes what the camera view should display in its action area.
enum CameraAction {
  /// An interactive button the user can tap.
  case button(icon: String, label: String, hint: String)
  /// A non-interactive status message (with a spinner).
  case status(message: String)
}

@MainActor
class CameraViewModel: ObservableObject {
  @Published var camera: CameraSnapshot
  @Published var state: CameraState = .disconnected(.notInit)
  @Published var action: CameraAction = .status(message: "Initializing")
  
  private var stateTask: Task<Void, Never>?

  init(camera: CameraSnapshot) {
    self.camera = camera
  }
  
  /// Fans the camera feed out to the active workflows (docs/plans/v26.1.1.md).
  let hub = FeedWorkflowHub()
  
  func performAction() async {
    guard let device = camera.device else {
      switch state {
        case .disconnected(_):
          break
        default:
          state = .disconnected(.notInit)
      }
      return
    }
    
    switch state {
      case .connected, .stopped:
        LocationRecorder.requestAuthorizationIfNeeded()  // first camera start (was the Live guidance switch)
        await device.start()
        let capture = CaptureSettings.current()
        if !camera.isRegistration, await device.state == .started {
          hub.setWorkflows(Self.workflows(capture: capture))
          if let info = await device.captureInfo() {
            await hub.start(camera: info)
          }
        } else {
          hub.setWorkflows([])
        }
      case .started:
        await endCapture()
        await device.stop()
      default:
        break
    }
  }
  
  /// The workflows of a camera session (HKA26.3): Live guidance always runs; Capture feed adds the recording,
  /// and then the live workflow writes its timings and live sidecars into it. With Capture feed off nothing is
  /// written.
  static func workflows(capture: CaptureSettings) -> [any FeedWorkflow] {
    let recorder = capture.enabled ? CaptureFeedWorkflow(settings: capture) : nil
    var workflows: [any FeedWorkflow] = []
    if let recorder { workflows.append(recorder) }
    workflows.append(LiveWorkflow(sink: recorder, capture: capture))
    return workflows
  }

  /// Ends the recording, if any: finishes the files. Safe to call at any time.
  func endCapture() async {
    await hub.stop()
  }

  func startObservingState() async {
    guard let camera = self.camera.device else { return }
    stateTask?.cancel()
    stateTask = Task { [weak self] in
      guard let self else { return }
      for await state in await camera.stateUpdates() {
        self.state = state
        self.action = self.actionForState(state)
        if
          state == .connected, let iphone = camera as? CameraIphone,
          await iphone.takeRestartedAfterFailure()
        {
          // The ARSession failed and the camera is back on AVCapture: start it and its workflows again.
          await self.performAction()
        }
        switch state {
          case .stopping, .stopped, .disconnecting, .disconnected, .forceDisconnect:
            // The camera stopped or was lost: finish the files (no-op when nothing records).
            // Not on `.starting`: a late update could otherwise end a recording that just began.
            await self.hub.stop()
          default:
            break
        }
      }
    }
  }

  func stopObservingState() {
    stateTask?.cancel()
    stateTask = nil
  }

  // MARK: - Private
  
  private func actionForState(_ state: CameraState) -> CameraAction {
    if camera.isRegistration {
      return actionForRegistrationState(state)
    }
    return actionForCameraState(state)
  }

  private func actionForCameraState(_ state: CameraState) -> CameraAction {
    switch state {
      case .connected, .stopped:
        return .button(
          icon: "play.fill",
          label: String(localized: "Start"),
          hint: String(localized: "Start using camera")
        )
      case .started:
        return .button(
          icon: "stop.fill",
          label: String(localized: "Stop"),
          hint: String(localized: "Stop using camera")
        )
      case .connecting:
        return .status(message: String(localized: "Connecting to camera"))
      case .starting:
        return .status(message: String(localized: "Starting camera feed"))
      case .stopping:
        return .status(message: String(localized: "Stopping camera feed"))
      case .disconnecting:
        return .status(message: String(localized: "Disconnecting from camera"))
      case .disconnected(let error):
        if let error {
          return .status(message: error.rawValue)
        }
        return .status(message: String(localized: "Disconnected"))
      case .forceDisconnect:
        return .status(message: String(localized: "Connection lost"))
    }
  }

  private func actionForRegistrationState(_ state: CameraState) -> CameraAction {
    switch state {
      case .connected:
        return .button(
          icon: "link.badge.plus",
          label: String(localized: "Register"),
          hint: String(localized: "Opens Meta AI to register this app with your glasses")
        )
      case .connecting, .starting:
        return .status(
          message: String(localized: "Waiting for registration in Meta AI. Approve the request and return to this app.")
        )
      case .started:
        return .status(
          message: String(localized: "Registration complete. Discovering cameras.")
        )
      default:
        return .status(message: state.stringValue)
    }
  }
}
