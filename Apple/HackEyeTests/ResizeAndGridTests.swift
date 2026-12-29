//
//  ResizeAndGridTests.swift
//  HackEyeTests
//
//  HKA26.3 A0.2: the portrait crash. The float INTER_AREA resize must follow cv2 when an axis upscales (the portrait
//  depth map, 88 x 160 -> 120 x 68), and every orientation x backend must reach the same grids without a trap.
//

import CoreVideo
import Foundation
import Testing
@testable import HackEye

private final class BundleToken {}

@Suite("Resize and grids per orientation")
struct ResizeAndGridTests {

    // MARK: - cv2 vectors (RnD/tools/resize_vectors.py)

    /// A vector of Fixtures/resize: the test bundle's copy (device), else the source tree.
    static func vector(_ name: String, file: String = #filePath) throws -> NPY {
        if let url = Bundle(for: BundleToken.self).url(forResource: name, withExtension: "npy") { return try NPY(url: url) }
        let url = URL(fileURLWithPath: file).deletingLastPathComponent().appendingPathComponent("Fixtures/resize/\(name).npy")
        return try NPY(url: url)
    }

    /// Distance in float steps (ulps) between two finite floats, via the ordered bit pattern.
    static func ulps(_ a: Float, _ b: Float) -> Int {
        func key(_ f: Float) -> Int {
            let i = Int(Int32(bitPattern: f.bitPattern))
            return i < 0 ? Int(Int32.min) - i : i
        }
        return abs(key(a) - key(b))
    }

    @Test("Float INTER_AREA with an upscaled axis equals cv2 within 1 ulp, NaN where cv2 has NaN", arguments: ["portrait", "landscape"])
    func floatAreaMatchesCV2(_ name: String) throws {
        let inp = try Self.vector("\(name)_in"), ref = try Self.vector("\(name)_out")
        #expect(inp.descr == "<f4" && ref.descr == "<f4" && ref.shape == [68, 120])
        let src = ImageF32(width: inp.shape[1], height: inp.shape[0], data: inp.floats)
        let out = Resize.area(src, width: 120, height: 68)
        #expect(out.width == 120 && out.height == 68)
        let want = ref.floats
        var worst = 0, nanWant = 0, worstAbs: Float = 0
        for i in want.indices {
            if want[i].isNaN {
                nanWant += 1
                #expect(out.data[i].isNaN, "cell \(i): cv2 NaN, ours \(out.data[i])")
            } else {
                #expect(!out.data[i].isNaN, "cell \(i): cv2 \(want[i]), ours NaN")
                if !out.data[i].isNaN {
                    worst = max(worst, Self.ulps(out.data[i], want[i]))
                    worstAbs = max(worstAbs, abs(out.data[i] - want[i]))
                }
            }
        }
        print("RESIZE|\(name): worst \(worst) ulp, max abs \(worstAbs), \(nanWant) NaN cells")
        // portrait is the new linear path: 1 ulp. Landscape (both axes shrink) is the existing area-average path, left
        // unchanged: cv2 sums in another order, 12 ulp at most near zero crossings (1.9e-6 absolute), pinned loosely.
        #expect(nanWant > 0)
        if name == "portrait" { #expect(worst <= 1, "worst \(worst) ulp") } else { #expect(worstAbs <= 4e-6, "max abs \(worstAbs)") }
    }

    // MARK: - Every orientation x backend

    enum Backend: CaseIterable {
        case arkit, avcapture
        /// The sensor frame (landscape) the camera delivers.
        var size: (w: Int, h: Int) { self == .arkit ? (1920, 1440) : (1920, 1080) }
        /// The LiDAR depth map in the sensor's orientation (ARKit sceneDepth 256 x 192; AVCapture 320 x 180).
        var lidar: (w: Int, h: Int) { self == .arkit ? (256, 192) : (320, 180) }
    }

    static let orientations: [VideoOrientation] = [.portrait, .portraitUpsideDown, .landscapeLeft, .landscapeRight]

    @Test("Front end + depth + LiDAR grids: depth 120x68 and seg 240 x round(240*H/W) in every orientation and backend",
          arguments: orientations, Backend.allCases)
    func gridsPerOrientation(_ o: VideoOrientation, _ backend: Backend) throws {
        let c = try DeviceConfig.bundled().inference
        let pb = try #require(LiveRuntimeTests.checker420(w: backend.size.w, h: backend.size.h))
        let fe = LiveFrontEnd()
        let angle = Int(o.rotationAngle)
        let quarter = angle % 180 != 0
        let w = quarter ? backend.size.h : backend.size.w, h = quarter ? backend.size.w : backend.size.h
        let portrait = h > w

        // seg: canvas at the model input, then the stored grid (classes stand in for the model output)
        let segSize = w >= h ? c.seg.inputLandscape : c.seg.inputPortrait
        let seg = try #require(fe.segInput(pb, angle: angle, dstW: segSize.w, dstH: segSize.h))
        #expect(CVPixelBufferGetWidth(seg.canvas) == segSize.w && CVPixelBufferGetHeight(seg.canvas) == segSize.h)
        let gh = SegGrid.gridHeight(gridW: c.seg.grid.w, srcW: w, srcH: h)
        #expect(gh == Int((240.0 * Double(h) / Double(w)).rounded(.toNearestOrEven)))
        let ids = ImageU8(width: segSize.w, height: segSize.h, channels: 1, fill: 3)
        let grid = SegGrid.grid(classIDs: ids, meta: seg.meta, gridW: c.seg.grid.w, gridH: gh, skyClass: 30)
        #expect(grid.width == 240 && grid.height == gh)

        // depth: input buffer, then the model-output-shaped map (H/4 x W/4; the Core ML model is not run here)
        let d = HkmDepth.inputSize(c.depth, width: w, height: h)
        #expect(portrait == (d == c.depth.inputPortrait))
        let input = try #require(fe.depthInput(pb, angle: angle, w: d.w, h: d.h))
        #expect(CVPixelBufferGetWidth(input) == d.w && CVPixelBufferGetHeight(input) == d.h)
        let (ow, oh) = (d.w / 4, d.h / 4)
        #expect(portrait ? (ow == 88 && oh == 160) : (ow == 160 && oh == 88))
        var m = ImageF32(width: ow, height: oh, fill: 2.5)
        m.data[7 * ow + 5] = .nan
        let stored = HkmDepth.stored(c.depth, metres: m)
        #expect(stored.count == 120 * 68 && c.depth.grid.w == 120 && c.depth.grid.h == 68)
        #expect(stored.contains { $0.isFinite })

        // LiDAR: the sensor-orientation map rotated upright, then the grid
        let bits = [UInt16](repeating: Float16(1.5).bitPattern, count: backend.lidar.w * backend.lidar.h)
        let rot = DepthMapRotation.rotate(bits, width: backend.lidar.w, height: backend.lidar.h, angle: angle)
        let lg = LiveFrontEnd.lidarGrid(bits: rot.pixels, width: rot.width, height: rot.height, gridW: 120, gridH: 68)
        #expect(lg.count == 120 * 68 && lg.allSatisfy { abs($0 - 1.5) < 1e-5 })

        // motion: the upright luma at the track's size, two frames through the tracker
        let track = MotionTrack(config: c.motion)
        for i in 0..<2 {
            let g = try #require(fe.motionGray(pb, angle: angle, w: track.width, h: track.height))
            #expect(g.width == 160 && g.height == 90)
            _ = track.push(gray: g, t: Double(i) / 10)
        }
    }

    /// The model output of every depth input is the shape the grid resize has to take, in both orientations.
    @Test("stored() takes the portrait (88 x 160) and the landscape (160 x 88) model output")
    func storedBothShapes() throws {
        let c = try DeviceConfig.bundled().inference.depth
        for (w, h) in [(88, 160), (160, 88), (176, 320), (320, 176)] {
            let s = HkmDepth.stored(c, metres: ImageF32(width: w, height: h, fill: 3))
            #expect(s.count == 120 * 68 && s.allSatisfy { $0 == 3 })
        }
    }
}
