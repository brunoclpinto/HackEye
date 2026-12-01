//
//  LocationRecorder.swift
//  HackEye
//
//  GPS fixes for a Capture recording (Lab spec section 4.5). Foreground only: the app has no location
//  background mode. Invalid values (negative accuracy, speed, course) are written as delivered.
//

import CoreLocation
import Foundation

@MainActor
public final class LocationRecorder: NSObject, CLLocationManagerDelegate {
  /// Used only to ask for permission from the main menu, without a recording running.
  private static let authorizationManager = CLLocationManager()

  private let manager = CLLocationManager()
  nonisolated let onGPS: @Sendable (TelemetryGPS) -> Void

  public init(onGPS: @escaping @Sendable (TelemetryGPS) -> Void) {
    self.onGPS = onGPS
    super.init()
    manager.delegate = self
  }

  /// Asks for when-in-use permission, if the user has not answered yet.
  public static func requestAuthorizationIfNeeded() {
    if authorizationManager.authorizationStatus == .notDetermined {
      authorizationManager.requestWhenInUseAuthorization()
    }
  }

  /// Starts GPS updates at the highest navigation accuracy.
  public func start() {
    if manager.authorizationStatus == .notDetermined {
      manager.requestWhenInUseAuthorization()
    }
    manager.desiredAccuracy = kCLLocationAccuracyBestForNavigation
    manager.activityType = .fitness
    manager.distanceFilter = kCLDistanceFilterNone
    manager.pausesLocationUpdatesAutomatically = false
    manager.startUpdatingLocation()
  }

  /// Stops GPS updates.
  public func stop() {
    manager.stopUpdatingLocation()
  }

  public nonisolated func locationManager(_ manager: CLLocationManager, didUpdateLocations locations: [CLLocation]) {
    let t = HostClock.now()
    for location in locations {
      onGPS(
        TelemetryGPS(
          t: t,
          utc: HostClock.utcString(location.timestamp),
          lat: location.coordinate.latitude,
          lon: location.coordinate.longitude,
          alt: location.altitude,
          altEllipsoidal: location.ellipsoidalAltitude,
          hAcc: location.horizontalAccuracy,
          vAcc: location.verticalAccuracy,
          speed: location.speed,
          speedAcc: location.speedAccuracy,
          course: location.course,
          courseAcc: location.courseAccuracy
        )
      )
    }
  }
}
