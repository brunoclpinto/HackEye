//
//  ARKitTrimTests.swift
//  HackEyeTests
//
//  HKA26.4 26.4.13: plane detection only while recording, and the video format chosen from the supported list
//  (smallest 30 fps format the models read without upscaling for live-only runs, the default when recording or
//  when nothing fits). Plus the size-dependent mappings on a non-1920x1440 frame.
//

import ARKit
import CoreVideo
import Foundation
import Testing
@testable import HackEye

@Suite("26.4.13 ARKit session trims")
struct ARKitTrimTests {
    typealias C = ARKitVideoFormat.Candidate
    static let needs = ARKitVideoFormat.Needs(seg: (1280, 736), depth: (640, 352))
    /// What an A14-class phone lists (assumed): 4:3 and 16:9, 60 and 30 fps, plus an ultra-wide format.
    static let phoneList = [
        C(width: 1920, height: 1440, fps: 60), C(width: 1920, height: 1080, fps: 60),
        C(width: 1920, height: 1440, fps: 30), C(width: 1920, height: 1080, fps: 30),
        C(width: 1280, height: 720, fps: 30),
        C(width: 1280, height: 960, fps: 30, isWideBack: false),
    ]

    @Test func planeDetectionFollowsTheRecordingFlag() {
        #expect(ARKitVideoFormat.planeDetection(recording: true) == [.horizontal])
        #expect(ARKitVideoFormat.planeDetection(recording: false).isEmpty)
    }

    @Test func bundledNeedsAreTheModelInputs() throws {
        let n = try #require(ARKitVideoFormat.Needs.bundled())
        #expect(n.seg == (1280, 736) && n.depth == (640, 352))
    }

    @Test func adequacy() {
        let n = Self.needs
        #expect(n.isAdequate(width: 1920, height: 1440))
        #expect(n.isAdequate(width: 1280, height: 960))
        #expect(n.isAdequate(width: 1024, height: 768))
        #expect(!n.isAdequate(width: 960, height: 720))  // seg would be upscaled (736 / 720)
        #expect(!n.isAdequate(width: 640, height: 480))
        #expect(n.isAdequate(width: 1280, height: 736))
        #expect(n.isAdequate(width: 1280, height: 720))  // seg scale 1 (720 rows fill the canvas width), no upscaling
        #expect(!n.isAdequate(width: 1200, height: 700))  // min(1280 / 1200, 736 / 700) > 1: upscaled
    }

    @Test func recordingKeepsTheDefaultSize() {
        let d = C(width: 1920, height: 1440, fps: 60)
        let r = ARKitVideoFormat.choose(defaultFormat: d, candidates: Self.phoneList, recording: true, needs: Self.needs)
        #expect(r == C(width: 1920, height: 1440, fps: 30))
        let d30 = C(width: 1920, height: 1440, fps: 30)
        #expect(ARKitVideoFormat.choose(defaultFormat: d30, candidates: Self.phoneList, recording: true, needs: Self.needs) == d30)
    }

    @Test func liveOnlyPicksTheSmallestAdequate30fpsOfTheSameAspect() {
        let d = C(width: 1920, height: 1440, fps: 60)
        // only 1920x1440 / 1920x1080 / 1280x720 (16:9, not the default's aspect) and a non-wide 1280x960: nothing smaller fits
        let a = ARKitVideoFormat.choose(defaultFormat: d, candidates: Self.phoneList, recording: false, needs: Self.needs)
        #expect(a == C(width: 1920, height: 1440, fps: 30))
        let list = Self.phoneList + [
            C(width: 1280, height: 960, fps: 30), C(width: 1024, height: 768, fps: 30),
            C(width: 960, height: 720, fps: 30), C(width: 1024, height: 768, fps: 60),
        ]
        let b = ARKitVideoFormat.choose(defaultFormat: d, candidates: list, recording: false, needs: Self.needs)
        #expect(b == C(width: 1024, height: 768, fps: 30))
        // recording still keeps 1920x1440
        let c = ARKitVideoFormat.choose(defaultFormat: d, candidates: list, recording: true, needs: Self.needs)
        #expect(c == C(width: 1920, height: 1440, fps: 30))
    }

    @Test func fallbackKeepsTheDefault() {
        let d = C(width: 1920, height: 1440, fps: 60)
        // no 30 fps candidate at all: the default as it is
        let only60 = [d, C(width: 1280, height: 960, fps: 60)]
        #expect(ARKitVideoFormat.choose(defaultFormat: d, candidates: only60, recording: false, needs: Self.needs) == d)
        // no needs (config unreadable): the recording choice
        #expect(ARKitVideoFormat.choose(defaultFormat: d, candidates: Self.phoneList, recording: false, needs: nil)
            == C(width: 1920, height: 1440, fps: 30))
        #expect(ARKitVideoFormat.choose(defaultFormat: d, candidates: [], recording: false, needs: Self.needs) == d)
    }

    // MARK: - size-dependent mappings on a 1280x960 frame

    @Test func lidarIntrinsicsScaleWithTheActualFrameSize() throws {
        var depth: CVPixelBuffer?
        CVPixelBufferCreate(kCFAllocatorDefault, 256, 192, kCVPixelFormatType_DepthFloat32, nil, &depth)
        let d = try #require(depth)
        // K of a 1280x960 colour image; the depth map (256x192) is 1/5 of it
        let map = ARKitDepthMap(depthMap: d, confidenceMap: nil, fx: 1000, fy: 1005, cx: 640, cy: 480, imageW: 1280, imageH: 960)
        let r = try #require(DepthMapRotation.uprightRecord(arkit: map, t: 0, videoT: 0, orientation: .landscapeRight))
        let (sx, sy) = (256.0 / 1280, 192.0 / 960)
        #expect(r.w == 256 && r.h == 192)
        let k = DepthMapRotation.rotateIntrinsics(fx: 1000 * sx, fy: 1005 * sy, cx: 640 * sx, cy: 480 * sy, width: 256, height: 192,
                                                  angle: Int(VideoOrientation.landscapeRight.rotationAngle))
        #expect(abs(Double(r.fx) - k.fx) < 1e-3 && abs(Double(r.cx) - k.cx) < 1e-3 && abs(Double(r.cy) - k.cy) < 1e-3)
        #expect(abs(Double(r.fx) - 200) < 1e-3)  // 1000 / 5, not scaled by a 1920 constant
    }

    @Test func frontEndGeometryUsesTheBufferSize() throws {
        let fe = LiveFrontEnd()
        for (w, h) in [(1280, 960), (1920, 1440)] {
            let pb = try #require(LiveRuntimeTests.checker420(w: w, h: h))
            let (uw, uh) = LiveFrontEnd.upright(pb, angle: 90)
            #expect(uw == h && uh == w)
            let seg = try #require(fe.segInput(pb, angle: 90, dstW: 736, dstH: 1280))
            #expect(CVPixelBufferGetWidth(seg.canvas) == 736 && CVPixelBufferGetHeight(seg.canvas) == 1280)
            // 4:3 upright portrait 3:4 into 736x1280: height-limited by width, scale 736 / h
            #expect(abs(seg.meta.scale - min(736.0 / Double(h), 1280.0 / Double(w))) < 1e-12)
            #expect(seg.meta.srcW == Double(h) && seg.meta.srcH == Double(w))
            let dep = try #require(fe.depthInput(pb, angle: 90, w: 352, h: 640))
            #expect(CVPixelBufferGetWidth(dep) == 352 && CVPixelBufferGetHeight(dep) == 640)
        }
    }
}
