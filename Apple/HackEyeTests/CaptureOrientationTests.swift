//
//  CaptureOrientationTests.swift
//  HackEyeTests
//
//  `VideoOrientation` <-> `videoRotationAngle` mapping (Lab spec sections 2 and 4.1).
//

import CoreGraphics
import Testing
@testable import HackEye

@Suite("Video orientation")
struct CaptureOrientationTests {

  private let all: [VideoOrientation] = [.portrait, .portraitUpsideDown, .landscapeLeft, .landscapeRight]

  @Test func rotationAngleRoundTripsForAllOrientations() {
    for orientation in all {
      #expect(VideoOrientation(rotationAngle: orientation.rotationAngle) == orientation)
    }
  }

  @Test func angleFromInitMatchesRotationAngle() {
    #expect(VideoOrientation.portrait.rotationAngle == 90)
    #expect(VideoOrientation.landscapeLeft.rotationAngle == 0)
    #expect(VideoOrientation.landscapeRight.rotationAngle == 180)
    #expect(VideoOrientation.portraitUpsideDown.rotationAngle == 270)
  }

  @Test func angle360MeansLandscapeLeft() {
    #expect(VideoOrientation(rotationAngle: 360) == .landscapeLeft)
  }

  @Test func unsupportedAngleIsNil() {
    #expect(VideoOrientation(rotationAngle: 45) == nil)
  }
}
