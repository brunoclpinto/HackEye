//
//  LiveRuntimeTests.swift
//  HackEyeTests
//
//  HKA26.2 X8: the live workflow's pieces that run without a camera: the sensors dict (the Lab's
//  `iphone.extract` rules), the LiDAR grid (`to_grid`), and the front end's sizes and rotation.
//

import CoreML
import CoreVideo
import Foundation
import Testing
@testable import HackEye

@Suite("Live runtime")
struct LiveRuntimeTests {

    static func imu(_ t: Double, acc: [Double] = [0, 0, 0], grav: [Double] = [0, -1, 0], gyro: [Double] = [0, 0, 0]) -> TelemetryIMU {
        TelemetryIMU(t: t, acc: acc, grav: grav, gyro: gyro, q: [0, 0, 0, 1], mag: nil, headingDeg: nil)
    }

    @Test("Sensors: video clock, reaction-convention accel, axis map per orientation")
    func sensorsAxes() throws {
        let s = LiveSensors()
        // portrait, standing still: CoreMotion gravity (0, -1, 0) g
        for i in 0..<10 { s.add(imu: Self.imu(100 + Double(i) * 0.01, acc: [0.1, 0, 0])) }
        let p = try #require(s.sensors(t0: 100, orientation: .portrait, videoW: 2160, videoH: 3840))
        #expect(p.vector("accl_t").first == 0)
        let a = try #require(p["accl"])
        // -(acc + grav) * g = (-0.1, 1, 0) * g; portrait c = (y, x, z) = (+g up, -0.1 g right, 0)
        #expect(abs(a[0, 0] - 9.80665) < 1e-9 && abs(a[0, 1] + 0.980665) < 1e-9 && a[0, 2] == 0)
        let g = try #require(p["grav"])
        #expect(g[0, 0] == 1 && g[0, 1] == 0)  // unit-g reaction: +1 up at rest
        #expect(p.values["imu"]?["host"].bool == true && p.values["source"]?.string == "iphone")
        // landscapeLeft: c = (x, -y, z)
        let l = try #require(s.sensors(t0: 100, orientation: .landscapeLeft, videoW: 3840, videoH: 2160))
        #expect(abs(l["accl"]![0, 0] + 0.980665) < 1e-9 && abs(l["accl"]![0, 1] + 9.80665) < 1e-9)
        #expect(LiveSensors.mapAxes([1, 2, 3], .landscapeRight) == [-1, 2, 3])
        #expect(LiveSensors.mapAxes([1, 2, 3], .portraitUpsideDown) == [-2, -1, 3])
    }

    @Test("Sensors: GPS fix / DOP from accuracy, NaN speed, lens of the median K, trimming")
    func sensorsGpsLens() throws {
        let s = LiveSensors()
        for i in 0..<3 { s.add(imu: Self.imu(10 + Double(i))) }
        func gps(_ t: Double, hAcc: Double, speed: Double) -> TelemetryGPS {
            TelemetryGPS(t: t, utc: "2026-12-27T10:00:00.500Z", lat: 1, lon: 2, alt: 3, altEllipsoidal: 3, hAcc: hAcc,
                         vAcc: 1, speed: speed, speedAcc: 1, course: 0, courseAcc: 1)
        }
        s.add(gps: gps(10, hAcc: 5, speed: 1.2)); s.add(gps: gps(11, hAcc: 30, speed: -1)); s.add(gps: gps(12, hAcc: -1, speed: 0))
        for (i, fx) in [3000.0, 3100, 3200].enumerated() { s.add(frameT: 10 + Double(i), k: [fx, fx, 1920, 1080], exposureS: 0.01, iso: 100) }
        let x = try #require(s.sensors(t0: 10, orientation: .landscapeLeft, videoW: 3840, videoH: 2160))
        #expect(x.vector("gps_fix") == [3, 2, 0])
        #expect(x.vector("gps_dop") == [1, 6, 9999])
        #expect(x["gps"]![1, 3].isNaN && x["gps"]![0, 4] == 1.2)
        #expect(abs(x.vector("gps_utc")[0] - 1798365600.5) < 1e-3)
        let lens = try #require(x.values["lens"])
        #expect(lens["fx"].double == 3100 && lens["w"].int == 3840)
        #expect(abs((lens["hfovDeg"].double ?? 0) - 2 * atan(3840 / 6200.0) * 180 / .pi) < 1e-9)
        #expect(x.vector("shut") == [0.01, 0.01, 0.01] && x.vector("frame_t") == [0, 1, 2])
        s.keepS = 1.5
        s.trim(now: 12)
        #expect(s.sensors(t0: 10, orientation: .landscapeLeft, videoW: 3840, videoH: 2160)?.vector("gps_t") == [1, 2])
    }

    @Test("LiDAR grid: area mean of the measured pixels, NaN below half cover")
    func lidarGrid() {
        // 4 x 2 LiDAR pixels -> 2 x 1 cells; left cell all measured (1, 3, 1, 3), right cell one of four measured
        let v: [Float] = [1, 3, 5, .nan, 1, 3, 0, 0]
        let bits = v.map { Float16($0).bitPattern }
        let g = LiveFrontEnd.lidarGrid(bits: bits, width: 4, height: 2, gridW: 2, gridH: 1)
        #expect(g[0] == 2)
        #expect(g[1].isNaN)
        // exactly half measured: kept
        let h = LiveFrontEnd.lidarGrid(bits: [Float(4), 0].map { Float16($0).bitPattern }, width: 2, height: 1, gridW: 1, gridH: 1)
        #expect(h == [4])
    }

    /// A BGRA buffer with a red top-left pixel block and a blue top-right one (sensor orientation).
    static func marker(w: Int, h: Int) -> CVPixelBuffer? {
        var pb: CVPixelBuffer?
        let attrs = [kCVPixelBufferIOSurfacePropertiesKey: [:]] as CFDictionary
        CVPixelBufferCreate(kCFAllocatorDefault, w, h, kCVPixelFormatType_32BGRA, attrs, &pb)
        guard let pb else { return nil }
        CVPixelBufferLockBaseAddress(pb, [])
        let row = CVPixelBufferGetBytesPerRow(pb)
        let base = CVPixelBufferGetBaseAddress(pb)!.assumingMemoryBound(to: UInt8.self)
        for y in 0..<h {
            for x in 0..<w {
                let p = base + y * row + x * 4
                let left = x < w / 4, top = y < h / 4, right = x >= 3 * w / 4
                p[0] = top && right ? 255 : 0  // B
                p[1] = 0
                p[2] = top && left ? 255 : 0   // R
                p[3] = 255
            }
        }
        CVPixelBufferUnlockBaseAddress(pb, [])
        return pb
    }

    /// BGRA pixel (b, g, r) of a buffer.
    static func px(_ pb: CVPixelBuffer, _ x: Int, _ y: Int) -> (b: UInt8, g: UInt8, r: UInt8) {
        CVPixelBufferLockBaseAddress(pb, .readOnly)
        defer { CVPixelBufferUnlockBaseAddress(pb, .readOnly) }
        let p = CVPixelBufferGetBaseAddress(pb)!.assumingMemoryBound(to: UInt8.self) + y * CVPixelBufferGetBytesPerRow(pb) + x * 4
        return (p[0], p[1], p[2])
    }

    @Test("Front end: the seg canvas is the upright frame letterboxed on black, at the Lab's geometry")
    func segCanvas() throws {
        let pb = try #require(Self.marker(w: 3840, h: 2160))
        let fe = LiveFrontEnd()
        let land = try #require(fe.segInput(pb, angle: 0, dstW: 1280, dstH: 736))
        #expect(CVPixelBufferGetWidth(land.canvas) == 1280 && CVPixelBufferGetHeight(land.canvas) == 736)
        #expect(land.meta == Letterbox.params(srcW: 3840, srcH: 2160, dstW: 1280, dstH: 736))
        #expect(Self.px(land.canvas, 640, 3) == (0, 0, 0))                // top padding (8 rows)
        #expect(Self.px(land.canvas, 20, 20).r > 200)                    // red top-left
        #expect(Self.px(land.canvas, 1260, 20).b > 200)                  // blue top-right
        // portrait (90 clockwise): 736 x 1280 canvas, 720 wide image at x 8; sensor top-left -> top-right
        let port = try #require(fe.segInput(pb, angle: 90, dstW: 736, dstH: 1280))
        #expect(CVPixelBufferGetWidth(port.canvas) == 736 && CVPixelBufferGetHeight(port.canvas) == 1280)
        #expect(Self.px(port.canvas, 3, 640) == (0, 0, 0) && Self.px(port.canvas, 732, 640) == (0, 0, 0))
        #expect(Self.px(port.canvas, 715, 20).r > 200)
        #expect(Self.px(port.canvas, 715, 1260).b > 200)
    }

    /// A 1-pixel black / white checkerboard in the camera's format (420f, neutral chroma): a scaler that point-samples
    /// gives 0 / 255, an area filter ~128.
    static func checker420(w: Int, h: Int) -> CVPixelBuffer? {
        var pb: CVPixelBuffer?
        CVPixelBufferCreate(kCFAllocatorDefault, w, h, kCVPixelFormatType_420YpCbCr8BiPlanarFullRange,
                            [kCVPixelBufferIOSurfacePropertiesKey: [:]] as CFDictionary, &pb)
        guard let pb else { return nil }
        CVPixelBufferLockBaseAddress(pb, [])
        let y = CVPixelBufferGetBaseAddressOfPlane(pb, 0)!.assumingMemoryBound(to: UInt8.self)
        let yr = CVPixelBufferGetBytesPerRowOfPlane(pb, 0)
        for r in 0..<h { for c in 0..<w { y[r * yr + c] = (r + c) % 2 == 0 ? 255 : 0 } }
        let uv = CVPixelBufferGetBaseAddressOfPlane(pb, 1)!.assumingMemoryBound(to: UInt8.self)
        let uvr = CVPixelBufferGetBytesPerRowOfPlane(pb, 1)
        for r in 0..<(h / 2) { for c in 0..<w { uv[r * uvr + c] = 128 } }
        CVPixelBufferUnlockBaseAddress(pb, [])
        return pb
    }

    /// The largest |G - 128| over a sample of a BGRA buffer's interior.
    static func worstFromGray(_ pb: CVPixelBuffer) -> Int {
        var worst = 0
        let w = CVPixelBufferGetWidth(pb), h = CVPixelBufferGetHeight(pb)
        for y in stride(from: 4, to: h - 4, by: 7) {
            for x in stride(from: 4, to: w - 4, by: 7) { worst = max(worst, abs(Int(px(pb, x, y).g) - 128)) }
        }
        return worst
    }

    @Test("Front end: depth input sizes, and the hardware downscale averages (no aliasing)")
    func depthInput() throws {
        let fe = LiveFrontEnd()
        let pb = try #require(Self.marker(w: 3840, h: 2160))
        let land = try #require(fe.depthInput(pb, angle: 0, w: 640, h: 352))
        #expect(CVPixelBufferGetWidth(land) == 640 && CVPixelBufferGetHeight(land) == 352)
        let port = try #require(fe.depthInput(pb, angle: 90, w: 352, h: 640))
        #expect(CVPixelBufferGetWidth(port) == 352 && CVPixelBufferGetHeight(port) == 640)
        #expect(Self.px(port, 345, 5).r > 200 && Self.px(port, 345, 635).b > 200)
        // the camera's 420f through the hardware scaler: an area-like average, no aliasing (a BGRA source takes another
        // path that does alias: worst 60 on the same pattern)
        let ck = try #require(Self.checker420(w: 3840, h: 2160))
        let d = try #require(fe.depthInput(ck, angle: 0, w: 640, h: 352))
        let seg = try #require(fe.segInput(ck, angle: 90, dstW: 736, dstH: 1280))
        let wd = Self.worstFromGray(d)
        var ws = 0
        for y in stride(from: 20, to: 1260, by: 7) {
            for x in stride(from: 20, to: 716, by: 7) { ws = max(ws, abs(Int(Self.px(seg.canvas, x, y).g) - 128)) }
        }
        print("FRONT|checker 420f 3840x2160: depth 640x352 worst |g - 128| = \(wd), seg 720x1280 worst \(ws)")
        #expect(wd <= 8 && ws <= 8, "the hardware downscale aliases: depth \(wd), seg \(ws)")
    }

    @Test("Front end: the motion frame is the upright luma at the motion size")
    func motionGray() throws {
        let fe = LiveFrontEnd()
        let pb = try #require(Self.marker(w: 3840, h: 2160))
        let g = try #require(fe.motionGray(pb, angle: 90, w: 90, h: 160))
        #expect(g.width == 90 && g.height == 160 && g.channels == 1)
        // portrait: the red block is top-right, the blue one bottom-right, the rest black
        #expect(g.data[5 * 90 + 85] > 30 && g.data[155 * 90 + 85] > 5 && g.data[80 * 90 + 10] < 5)
        let l = try #require(fe.motionGray(pb, angle: 0, w: 160, h: 90))
        #expect(l.data[5 * 160 + 5] > 30 && l.data[60 * 160 + 80] < 5)
    }

    @Test("Seg grid sampled from the logits equals the full-resolution argmax path", arguments: [false, true])
    func sampledSegGrid(_ portrait: Bool) throws {
        let (cw, ch, lw, lh) = portrait ? (736, 1280, 184, 320) : (1280, 736, 320, 184)
        let c = 12
        let a = try MLMultiArray(shape: [1, NSNumber(value: c), NSNumber(value: lh), NSNumber(value: lw)], dataType: .float32)
        var rng = SystemRandomNumberGenerator()
        let p = a.dataPointer.assumingMemoryBound(to: Float.self)
        for i in 0..<(c * lh * lw) { p[i] = Float.random(in: -4...4, using: &rng) }
        let meta = Letterbox.params(srcW: portrait ? 2160 : 3840, srcH: portrait ? 3840 : 2160, dstW: Double(cw), dstH: Double(ch))
        let gw = 240, gh = SegGrid.gridHeight(gridW: gw, srcW: Int(meta.srcW), srcH: Int(meta.srcH))
        let full = SegGrid.grid(classIDs: SegGrid.upsampledArgmax(a, outW: cw, outH: ch), meta: meta, gridW: gw, gridH: gh, skyClass: 7)
        let fast = SegGrid.sampledGrid(a, meta: meta, gridW: gw, gridH: gh, skyClass: 7)
        #expect(fast.width == full.width && fast.height == full.height)
        #expect(fast.data == full.data)
    }
}
