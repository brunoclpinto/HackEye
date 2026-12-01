//
//  MotionRecorder.swift
//  HackEye
//
//  CoreMotion samples for a Capture recording (Lab spec section 4.4). Device motion at 100 Hz, or the raw
//  accelerometer and gyro when device motion is not available. Timestamps are seconds since boot, on the
//  same base as `HostClock.now()`.
//

import CoreMotion
import Foundation

public nonisolated final class MotionRecorder: @unchecked Sendable {
  /// What `start` runs: device motion, or the raw sensors as a fallback.
  public enum Mode: String, Sendable {
    case deviceMotion
    case raw
  }

  private let motion = CMMotionManager()
  private let queue: OperationQueue = {
    let queue = OperationQueue()
    queue.maxConcurrentOperationCount = 1
    return queue
  }()
  private let onIMU: @Sendable (TelemetryIMU) -> Void
  private let onRaw: @Sendable (TelemetryRawVector) -> Void
  private let lock = NSLock()
  private var latest: Double?

  /// Latest sample timestamp (seconds since boot), for checking the clocks.
  public var lastTimestamp: Double? {
    lock.withLock { latest }
  }

  public init(
    onIMU: @escaping @Sendable (TelemetryIMU) -> Void,
    onRaw: @escaping @Sendable (TelemetryRawVector) -> Void
  ) {
    self.onIMU = onIMU
    self.onRaw = onRaw
  }

  /// Starts the best available motion source at 100 Hz and reports what it runs.
  public func start() -> (mode: Mode, referenceFrame: String, rateHz: Double) {
    let rateHz = 100.0
    if motion.isDeviceMotionAvailable {
      motion.deviceMotionUpdateInterval = 1 / rateHz
      let magnetic = CMMotionManager.availableAttitudeReferenceFrames().contains(.xMagneticNorthZVertical)
      let frame: CMAttitudeReferenceFrame = magnetic ? .xMagneticNorthZVertical : .xArbitraryCorrectedZVertical
      motion.startDeviceMotionUpdates(using: frame, to: queue) { [weak self] data, _ in
        guard let self, let data else { return }
        self.handle(data, magnetic: magnetic)
      }
      let referenceFrame = magnetic ? "xMagneticNorthZVertical" : "xArbitraryCorrectedZVertical"
      return (.deviceMotion, referenceFrame, rateHz)
    }

    motion.accelerometerUpdateInterval = 1 / rateHz
    motion.gyroUpdateInterval = 1 / rateHz
    if motion.isAccelerometerAvailable {
      motion.startAccelerometerUpdates(to: queue) { [weak self] data, _ in
        guard let self, let data else { return }
        self.setLatest(data.timestamp)
        let a = data.acceleration
        self.onRaw(TelemetryRawVector(type: "accl", t: data.timestamp, v: [a.x, a.y, a.z]))
      }
    }
    if motion.isGyroAvailable {
      motion.startGyroUpdates(to: queue) { [weak self] data, _ in
        guard let self, let data else { return }
        self.setLatest(data.timestamp)
        let r = data.rotationRate
        self.onRaw(TelemetryRawVector(type: "gyro", t: data.timestamp, v: [r.x, r.y, r.z]))
      }
    }
    return (.raw, "none", rateHz)
  }

  /// Stops every motion update.
  public func stop() {
    motion.stopDeviceMotionUpdates()
    motion.stopAccelerometerUpdates()
    motion.stopGyroUpdates()
  }

  private func handle(_ data: CMDeviceMotion, magnetic: Bool) {
    setLatest(data.timestamp)
    let a = data.userAcceleration
    let g = data.gravity
    let r = data.rotationRate
    let q = data.attitude.quaternion
    let field = data.magneticField
    let mag: [Double]? = field.accuracy == .uncalibrated
      ? nil
      : [field.field.x, field.field.y, field.field.z]
    let heading: Double? = magnetic && data.heading >= 0 ? data.heading : nil
    onIMU(
      TelemetryIMU(
        t: data.timestamp,
        acc: [a.x, a.y, a.z],
        grav: [g.x, g.y, g.z],
        gyro: [r.x, r.y, r.z],
        q: [q.x, q.y, q.z, q.w],
        mag: mag,
        headingDeg: heading
      )
    )
  }

  private func setLatest(_ timestamp: Double) {
    lock.withLock { latest = timestamp }
  }
}
