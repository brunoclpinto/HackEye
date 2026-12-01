//
//  DeviceEventMonitor.swift
//  HackEye
//
//  Thermal state changes for a Capture recording (Lab spec section 4.6, `thermal` events).
//

import Foundation

public nonisolated final class DeviceEventMonitor: @unchecked Sendable {
  private let onEvent: @Sendable (TelemetryEvent) -> Void
  private let lock = NSLock()
  private var observer: NSObjectProtocol?

  public init(onEvent: @escaping @Sendable (TelemetryEvent) -> Void) {
    self.onEvent = onEvent
  }

  /// Emits the current thermal state, then one event per change.
  public func start() {
    stop()
    emitThermal()
    let token = NotificationCenter.default.addObserver(
      forName: ProcessInfo.thermalStateDidChangeNotification,
      object: nil,
      queue: nil
    ) { [weak self] _ in
      self?.emitThermal()
    }
    lock.withLock { observer = token }
  }

  /// Removes the thermal observer.
  public func stop() {
    lock.withLock {
      if let observer {
        NotificationCenter.default.removeObserver(observer)
      }
      observer = nil
    }
  }

  private func emitThermal() {
    onEvent(
      TelemetryEvent(
        t: HostClock.now(),
        kind: .thermal,
        value: Self.name(ProcessInfo.processInfo.thermalState)
      )
    )
  }

  private static func name(_ state: ProcessInfo.ThermalState) -> String {
    switch state {
      case .nominal: return "nominal"
      case .fair: return "fair"
      case .serious: return "serious"
      case .critical: return "critical"
      @unknown default: return "unknown"
    }
  }
}
