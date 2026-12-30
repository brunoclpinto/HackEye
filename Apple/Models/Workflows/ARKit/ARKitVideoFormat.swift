//
//  ARKitVideoFormat.swift
//  HackEye
//
//  HKA26.4 26.4.13: the ARKit session's video format and plane detection as pure functions (ARKit does not run on
//  the simulator, so the choice is testable on a list of candidates).
//
//  Format choice
//  - Recording (Capture feed on): the default format (ARKit's 4:3 one, 1920x1440 on the phones), or its 30 fps
//    variant of the same size when the default is above 30 fps (the Lab spec's recordings are 30 fps; the
//    replaced default goes into the header).
//  - Live only: the smallest 30 fps candidate that is still at least what the front-ends need, same camera
//    (wide, back) and same aspect as the default (a 16:9 format is a crop of the sensor, which would narrow the
//    field of view the models and the LiDAR mapping assume). "Needs" (`Needs`): no upscaling for the seg letterbox
//    (`min(segW / w, segH / h) <= 1`) and the depth input (`w >= depthW`, `h >= depthH`); the same in both
//    orientations (the portrait inputs are the landscape ones swapped, the frame is rotated), and the motion size
//    (160x90) is far below both. Smallest = fewest pixels.
//  - No such candidate (or no needs): the recording choice, i.e. the default is kept.
//  Everything downstream reads the frame's actual size (K from `ARFrame.camera.intrinsics` in image pixels, the
//  LiDAR scale from `imageW` / `imageH`, the front-ends from the pixel buffer), see DECISIONS "HKA26.4 26.4.13".
//

import ARKit
import Foundation

public nonisolated enum ARKitVideoFormat {
  public struct Candidate: Equatable, Sendable {
    public var width: Int
    public var height: Int
    public var fps: Int
    /// The wide back camera (a format of the ultra-wide or telephoto is never chosen for live-only runs).
    public var isWideBack: Bool
    public init(width: Int, height: Int, fps: Int, isWideBack: Bool = true) {
      self.width = width
      self.height = height
      self.fps = fps
      self.isWideBack = isWideBack
    }
    var pixels: Int { width * height }
  }

  /// The smallest frame the models read without upscaling, in landscape terms (the portrait inputs are swapped).
  public struct Needs: Equatable, Sendable {
    public var seg: (w: Int, h: Int)
    public var depth: (w: Int, h: Int)
    public init(seg: (w: Int, h: Int), depth: (w: Int, h: Int)) {
      self.seg = seg
      self.depth = depth
    }
    public static func == (a: Needs, b: Needs) -> Bool { a.seg == b.seg && a.depth == b.depth }

    /// The bundled config's model inputs (1280x736 seg, 640x352 depth); nil when the config cannot be read.
    public static func bundled() -> Needs? {
      guard let c = try? DeviceConfig.bundled() else { return nil }
      return Needs(seg: c.inference.seg.inputLandscape, depth: c.inference.depth.inputLandscape)
    }

    /// Whether a `w x h` sensor-landscape frame feeds both models without upscaling, in either orientation.
    public func isAdequate(width w: Int, height h: Int) -> Bool {
      let scale = min(Double(seg.w) / Double(w), Double(seg.h) / Double(h))
      return scale <= 1 && w >= depth.w && h >= depth.h
    }
  }

  /// The format of the session. `defaultFormat` is the configuration's own; `candidates` is the supported list.
  public static func choose(
    defaultFormat: Candidate, candidates: [Candidate], recording: Bool, needs: Needs?
  ) -> Candidate {
    let kept = keepSize(defaultFormat: defaultFormat, candidates: candidates)
    guard !recording, let needs else { return kept }
    let aspect = Double(defaultFormat.width) / Double(defaultFormat.height)
    let pick = candidates
      .filter {
        $0.fps == 30 && $0.isWideBack && abs(Double($0.width) / Double($0.height) - aspect) < 0.01
          && needs.isAdequate(width: $0.width, height: $0.height)
      }
      .min { $0.pixels < $1.pixels }
    return pick ?? kept
  }

  /// The default, or its 30 fps variant of the same size when the default runs faster.
  static func keepSize(defaultFormat d: Candidate, candidates: [Candidate]) -> Candidate {
    guard d.fps > 30,
      let thirty = candidates.first(where: { $0.width == d.width && $0.height == d.height && $0.fps == 30 })
    else { return d }
    return thirty
  }

  /// Plane anchors are only written by the recording (`CameraEvent.plane` -> `CaptureFeedWorkflow`); the live
  /// pipeline does not read them, so they are detected only while recording.
  public static func planeDetection(recording: Bool) -> ARWorldTrackingConfiguration.PlaneDetection {
    recording ? [.horizontal] : []
  }

  static func candidate(_ f: ARConfiguration.VideoFormat) -> Candidate {
    Candidate(
      width: Int(f.imageResolution.width), height: Int(f.imageResolution.height), fps: f.framesPerSecond,
      isWideBack: f.captureDeviceType == .builtInWideAngleCamera && f.captureDevicePosition == .back)
  }
}
