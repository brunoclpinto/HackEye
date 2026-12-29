//
//  S1FrontEndTests.swift
//  HackEyeTests
//
//  HKA26.2 X2 (S1 front end) against the parity corpus (common/fixtures/parity, tolerances of
//  common/docs/device-parity.md section 3) and the Mac-made OpenCV references (Parity/Fixtures/s1_refs.npz,
//  Parity/Tools/make_s1_refs.py: the corpus has no source frames for the motion track or the 4K resize).
//  Simulator-safe: no model runs here (the model checks are device-only, LiveModelBenchmarks).
//

import CoreGraphics
import Foundation
import ImageIO
import Testing
@testable import HackEye

@Suite("S1 front end (parity)")
struct S1FrontEndTests {

    static let caseName = "t0003-0015__lidar"

    // MARK: - Helpers

    private func config() throws -> DeviceConfig { try DeviceConfig.bundled() }

    private func refs() throws -> NPZ {
        let url = try #require(Fixtures.s1Refs, "repo fixtures not found from #filePath")
        return try NPZ(url: url)
    }

    private func caseURL() throws -> URL {
        try #require(Fixtures.parityCase(Self.caseName), "parity corpus not found from #filePath")
    }

    /// RGB bytes of a PNG as stored (no colour conversion).
    private func png(_ url: URL) throws -> ImageU8 {
        let src = try #require(CGImageSourceCreateWithURL(url as CFURL, nil))
        let img = try #require(CGImageSourceCreateImageAtIndex(src, 0, nil))
        let w = img.width, h = img.height
        var rgba = [UInt8](repeating: 0, count: w * h * 4)
        let space = img.colorSpace ?? CGColorSpace(name: CGColorSpace.sRGB)!
        rgba.withUnsafeMutableBytes { buf in
            let ctx = CGContext(data: buf.baseAddress, width: w, height: h, bitsPerComponent: 8, bytesPerRow: w * 4,
                                space: space, bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue)
            ctx?.draw(img, in: CGRect(x: 0, y: 0, width: w, height: h))
        }
        var rgb = [UInt8](repeating: 0, count: w * h * 3)
        for i in 0..<(w * h) { for c in 0..<3 { rgb[i * 3 + c] = rgba[i * 4 + c] } }
        return ImageU8(width: w, height: h, channels: 3, data: rgb)
    }

    /// The valid 1280x720 region of letterboxed corpus frame i (rows 8..727).
    private func frameRGB(_ i: Int) throws -> ImageU8 {
        let img = try png(caseURL().appendingPathComponent("frames/seg/\(i).png"))
        return img.crop(x0: 0, y0: 8, x1: 1280, y1: 728)
    }

    /// The deterministic RGB pattern of make_s1_refs.py `synth`.
    private func synth(_ w: Int, _ h: Int) -> ImageU8 {
        var d = [UInt8](repeating: 0, count: w * h * 3)
        for y in 0..<h {
            for x in 0..<w {
                for c in 0..<3 { d[(y * w + x) * 3 + c] = UInt8((x * 7 + y * 13 + ((x * y) % 31) * 5 + c * 50) % 256) }
            }
        }
        return ImageU8(width: w, height: h, channels: 3, data: d)
    }

    /// (max abs difference, count of differing values).
    private func diff(_ a: [UInt8], _ b: [UInt8]) -> (Int, Int) {
        var m = 0, n = 0
        for i in a.indices {
            let d = abs(Int(a[i]) - Int(b[i]))
            if d > 0 { n += 1; m = max(m, d) }
        }
        return (m, n)
    }

    private func relClose(_ a: Double, _ b: Double, _ rel: Double, abs absTol: Double = 0) -> Bool {
        if a.isNaN || b.isNaN { return a.isNaN && b.isNaN }
        return Swift.abs(a - b) <= max(absTol, rel * Swift.abs(b))
    }

    // MARK: - Config

    @Test func configDecodesAndHashMatches() throws {
        let c = try config()
        #expect(c.sha256 == c.computedSHA256)
        // the bundled config (HKA26.3 A1.1; provisional until the Lab re-export L1.1 reproduces this sha)
        #expect(DeviceConfig.bundledName == "hkm-v26.6.11")
        #expect(c.labVersion == "v26.6.11")
        #expect(c.sha256 == "eaed4ca267d65e251deaaa5125effad3c37ae786fc8d7331964d3546f48fcc89")
        let manifest = try JSONValue.parse(Data(contentsOf: caseURL().appendingPathComponent("manifest.json")))
        if (manifest["labVersion"].string ?? "") != c.labVersion {
            withKnownIssue(GoldenCorpus.staleReason) { #expect(manifest["deviceConfigSha256"].string == c.sha256) }
        } else {
            #expect(manifest["deviceConfigSha256"].string == c.sha256)
        }
        #expect(c.inference.seg.classes.count == 48)
        #expect(c.inference.seg.classID("nature sky") == 30)
        #expect(c.inference.seg.grid.w == 240 && c.inference.seg.grid.h == 135)
        #expect(c.inference.depth.grid.w == 120 && c.inference.depth.grid.h == 68)
        #expect(c.inference.motion.size.w == 160 && c.inference.motion.size.h == 90)
        #expect(c.inference.motion.lagFrames == 6)
        #expect(abs(c.inference.depth.cond.pitchScaleRad - .pi / 6) < 1e-15)
        #expect(c.collision["ego"]["imu"]["mobileTimeOffsetS"].double == -0.025)
    }

    @Test func canonicalJSONMatchesPython() throws {
        // Python: json.dumps({"b": [1.0, -0.025, 1e-05], "a": "é\n\"x\"", "c": null, "d": true}, sort_keys=True,
        //         separators=(",", ":"), ensure_ascii=False)
        let v = try JSONValue.parse(Data(#"{"b": [1.0, -0.025, 1e-05], "a": "é\n\"x\"", "c": null, "d": true}"#.utf8))
        #expect(v.canonical == #"{"a":"é\n\"x\"","b":[1.0,-0.025,1e-05],"c":null,"d":true}"#)
    }

    // MARK: - Resize and colour (OpenCV references)

    @Test func grayMatchesOpenCV() throws {
        let r = try refs()
        let gray = ColorConversion.rgbToGray(try frameRGB(0).crop(x0: 400, y0: 300, x1: 720, y1: 480))
        let (m, n) = diff(gray.data, try #require(r["gray_crop"]).bytes)
        #expect(n == 0, "gray differs from cv2 on \(n) pixels (max \(m))")
    }

    @Test(arguments: [("area_synth_640x360", 1920, 1080, 640, 360), ("area_synth_160x90", 1920, 1080, 160, 90),
                      ("area_synth_704x400", 1920, 1080, 704, 400), ("area_synth2_320x180", 640, 360, 320, 180)])
    func interAreaMatchesOpenCV(_ name: String, _ sw: Int, _ sh: Int, _ w: Int, _ h: Int) throws {
        let r = try refs()
        let out = Resize.area(synth(sw, sh), width: w, height: h)
        let (m, n) = diff(out.data, try #require(r[name]).bytes)
        // Contract: within 1 grey level. The integer-ratio cases are exact; the fractional case differs by 1 on
        // 130 of 844,800 values from the Mac's cv2 4.14 arm64 wheel, while a plain float emulation of OpenCV's
        // ResizeArea_Invoker reproduces this port exactly (the wheel's arm64 path rounds differently; the Lab runs
        // x86 Linux).
        #expect(m <= 1, "\(name): max diff \(m) on \(n) values")
        #expect(Double(n) <= 0.0005 * Double(out.data.count), "\(name): \(n) values differ by 1")
    }

    @Test func interAreaFloatMatchesOpenCV() throws {
        let r = try refs()
        var src = [Float](repeating: 0, count: 160 * 88)
        let s = synth(160, 88)
        for i in 0..<(160 * 88) { src[i] = Float(s.data[i * 3]) / 25 + 0.3 }
        let out = Resize.area(ImageF32(width: 160, height: 88, data: src), width: 120, height: 68)
        let ref = try #require(r["area_float_120x68"]).floats
        let worst = zip(out.data, ref).map { abs($0 - $1) / max(abs($1), 1e-6) }.max() ?? 0
        #expect(worst < 1e-5, "float INTER_AREA worst relative error \(worst)")
    }

    @Test func depthInputPreparationMatchesOpenCVAndLab() throws {
        let r = try refs()
        let c = try config().inference.depth
        let rgb = try frameRGB(0)
        let mid = Resize.area(rgb, width: 640, height: 360)
        let (m1, n1) = diff(mid.data, try #require(r["rgb_640x360_f0"]).bytes)
        #expect(n1 == 0, "640x360: \(n1) values differ (max \(m1))")
        let input = HkmDepth.prepareInput(c, rgb: rgb)
        #expect(input.width == 640 && input.height == 352)
        let (m2, n2) = diff(input.data, try #require(r["rgb_640x352_f0"]).bytes)
        #expect(n2 == 0, "640x352: \(n2) values differ (max \(m2))")
        // Against the Lab's own depth input (made from the 4K frame, ours from the 1280x720 letterbox content):
        // the contract's 1 grey level, for nearly every value.
        let lab = try png(caseURL().appendingPathComponent("frames/depth/0.png"))
        let d = zip(input.data, lab.data).map { abs(Int($0) - Int($1)) }
        let within1 = Double(d.filter { $0 <= 1 }.count) / Double(d.count)
        #expect(within1 > 0.99, "only \(within1 * 100) % of the values within 1 grey level of the Lab's depth input")
    }

    /// A portrait frame (720 x 1280, the live front end upright) goes to 352 x 626, then up to 352 x 640: OpenCV's
    /// INTER_AREA upscale (linear, area-mode taps). The device trapped here before it was ported.
    @Test func portraitDepthInputUpscales() throws {
        let c = try config().inference.depth
        let flat = ImageU8(width: 720, height: 1280, channels: 3, data: [UInt8](repeating: 137, count: 720 * 1280 * 3))
        let input = HkmDepth.prepareInput(c, rgb: flat)
        #expect(input.width == 352 && input.height == 640)
        #expect(input.data.allSatisfy { $0 == 137 })
        // a vertical ramp stays a ramp: rows non-decreasing, each within one level of the exact area-mode blend
        var ramp = [UInt8](repeating: 0, count: 2 * 626)
        for y in 0..<626 { ramp[2 * y] = UInt8(y * 255 / 625); ramp[2 * y + 1] = ramp[2 * y] }
        let up = Resize.area(ImageU8(width: 2, height: 626, channels: 1, data: ramp), width: 2, height: 640)
        let col = (0..<640).map { up.data[2 * $0] }
        #expect(zip(col, col.dropFirst()).allSatisfy { $0 <= $1 })
        let (taps, _) = Resize.areaUpTaps(ssize: 626, dsize: 640)
        for (d, t) in taps.enumerated() {
            let a = Double(ramp[2 * t.s]), b = Double(ramp[2 * min(t.s + 1, 625)])
            let exact = (a * Double(t.a0) + b * Double(t.a1)) / 2048
            #expect(abs(Double(col[d]) - exact) <= 1, "row \(d): \(col[d]) vs \(exact)")
        }
    }

    // MARK: - Motion (OpenCV + the Lab's motion code)

    @Test func sobelMagnitudeMatchesOpenCV() throws {
        let r = try refs()
        let frames = try #require(r["gray_160x90"]).bytes
        let g = ImageU8(width: 160, height: 90, channels: 1, data: Array(frames[0..<14400]))
        let (gx, gy) = Filter.sobel3(g)
        let ref = try #require(r["sobel_mag"]).floats
        let worst = zip(zip(gx, gy).map { hypotf($0, $1) }, ref).map { abs($0 - $1) }.max() ?? 0
        #expect(worst < 1e-3)
    }

    @Test func grayMotionFramesMatchOpenCV() throws {
        let r = try refs()
        let c = try config()
        let track = MotionTrack(config: c.inference.motion)
        let ref = try #require(r["gray_160x90"]).bytes
        for i in 0..<4 {
            let small = track.motionFrame(rgb: try frameRGB(i))
            let (m, n) = diff(small.data, Array(ref[(i * 14400)..<((i + 1) * 14400)]))
            #expect(n == 0, "frame \(i): \(n) pixels differ (max \(m))")
        }
    }

    private func motionFrames(_ r: NPZ, _ key: String) throws -> [ImageU8] {
        let a = try #require(r[key])
        let b = a.bytes, n = a.shape[0]
        return (0..<n).map { ImageU8(width: 160, height: 90, channels: 1, data: Array(b[($0 * 14400)..<(($0 + 1) * 14400)])) }
    }

    @Test func phaseCorrelateMatchesOpenCV() throws {
        let r = try refs()
        let f = try motionFrames(r, "gray_160x90")
        let ref = try #require(r["pc_pairs"]).doubles
        let pc = PhaseCorrelator(width: 160, height: 90)
        for (k, (a, b)) in [(0, 1), (1, 2), (2, 3)].enumerated() {
            let s = pc.shift(f[a].data.map(Float.init), f[b].data.map(Float.init))
            #expect(abs(s.x - ref[2 * k]) <= 0.05 && abs(s.y - ref[2 * k + 1]) <= 0.05,
                    "pair \(k): (\(s.x), \(s.y)) vs cv2 (\(ref[2 * k]), \(ref[2 * k + 1]))")
        }
    }

    @Test func farnebackMatchesOpenCV() throws {
        let r = try refs()
        let c = try config()
        let f = try motionFrames(r, "gray_160x90")
        let ref = try #require(r["flow_pairs"]).floats
        let fb = Farneback(c.inference.motion.farneback)
        for (k, (a, b)) in [(0, 1), (1, 2), (2, 3)].enumerated() {
            let flow = fb.flow(f[a], f[b])
            let part = Array(ref[(k * 28800)..<((k + 1) * 28800)])
            let d = zip(flow.data, part).map { abs($0 - $1) }
            let worst = d.max() ?? 0, mean = d.reduce(0, +) / Float(d.count)
            #expect(worst < 0.01, "pair \(k): flow max |diff| \(worst) px, mean \(mean)")
        }
    }

    @Test func residualFlowAndFoeMatchTheLab() throws {
        let r = try refs()
        let c = try config()
        let f = try motionFrames(r, "gray_160x90")
        let ref = try #require(r["ra_pairs"]).doubles
        let track = ResidualFlowTrack(config: c.inference.motion)
        for (k, (a, b)) in [(0, 1), (1, 2), (2, 3)].enumerated() {
            let (resid, foe) = track.residualAndFoe(f[a], f[b])
            #expect(relClose(resid, ref[2 * k], 0.02), "pair \(k): resid \(resid) vs \(ref[2 * k])")
            #expect(relClose(foe, ref[2 * k + 1], 0.02), "pair \(k): foe \(foe) vs \(ref[2 * k + 1])")
        }
    }

    @Test func motionTrackSequenceMatchesTheLab() throws {
        let r = try refs()
        let c = try config()
        let frames = try motionFrames(r, "seq_frames")
        let ref = try #require(r["seq_motion"]).doubles
        let track = MotionTrack(config: c.inference.motion)
        for (k, f) in frames.enumerated() {
            let m = track.push(gray: f, t: Double(k) / 30)
            let row = Array(ref[(k * 4)..<(k * 4 + 4)])
            #expect(abs(Double(m.dx) - row[0]) * 160 <= 0.05, "frame \(k): dx \(m.dx) vs \(row[0])")
            #expect(abs(Double(m.dy) - row[1]) * 90 <= 0.05, "frame \(k): dy \(m.dy) vs \(row[1])")
            #expect(relClose(Double(m.resid), row[2], 0.02), "frame \(k): resid \(m.resid) vs \(row[2])")
            #expect(relClose(Double(m.foe), row[3], 0.02), "frame \(k): foe \(m.foe) vs \(row[3])")
        }
    }

    // MARK: - Seg and depth post-processing (corpus frames, exact)

    @Test func segGridFromTheLabsArgmaxIsExact() throws {
        let c = try config().inference.seg
        let npz = try NPZ(url: caseURL().appendingPathComponent("frames/seg/expected.npz"))
        let ids = try #require(npz["classIds"]), grid = try #require(npz["grid"])
        let meta = Letterbox.params(srcW: 3840, srcH: 2160, dstW: 1280, dstH: 736)
        #expect(meta.padY == 8 && meta.padX == 0)
        let gh = SegGrid.gridHeight(gridW: c.grid.w, srcW: 3840, srcH: 2160)
        #expect(gh == 135)
        let idb = ids.bytes, gb = grid.bytes
        for i in 0..<ids.shape[0] {
            let img = ImageU8(width: 1280, height: 736, channels: 1, data: Array(idb[(i * 1280 * 736)..<((i + 1) * 1280 * 736)]))
            let g = SegGrid.grid(classIDs: img, meta: meta, gridW: c.grid.w, gridH: gh, skyClass: UInt8(c.classID("nature sky") ?? 0))
            let (_, n) = diff(g.data, Array(gb[(i * 240 * 135)..<((i + 1) * 240 * 135)]))
            #expect(n == 0, "frame \(i): \(n) grid cells differ")
        }
    }

    @Test func upsampledArgmaxIsBilinearHalfPixel() throws {
        // 2 classes on a 2x2 grid, 4x upsample: class 1 wins where its bilinear logit is larger.
        let logits: [Float] = [0, 0, 0, 0,  1, -1, -1, -1]  // class 1 high only at (0, 0)
        let out = SegGrid.upsampledArgmax(logits: logits, classes: 2, width: 2, height: 2, outW: 8, outH: 8)
        // Source coordinate of output i: (i + 0.5) / 4 - 0.5, clamped at 0: rows / cols 0..2 stay at the first
        // sample (weight >= 0.5); the logit of class 1 there is >= 0.
        #expect(out.data[0] == 1)
        #expect(out.data[7 * 8 + 7] == 0)
        #expect(out.data[2 * 8 + 2] == 1)  // s = 0.125: 1*(0.875^2) - (1 - 0.875^2) > 0
        #expect(out.data[4 * 8 + 4] == 0)  // s = 0.625: 0.375^2 - (1 - 0.375^2) < 0
    }

    @Test func depthCondMetresAndStorageMatchTheLab() throws {
        let c = try config().inference.depth
        let npz = try NPZ(url: caseURL().appendingPathComponent("frames/depth/expected.npz"))
        let cam = try #require(npz["camera"]).doubles, cond = try #require(npz["cond"]).floats
        let net = try #require(npz["net"]).floats, metres = try #require(npz["metres"]).floats
        let stored = try #require(npz["stored"]).float16s
        let n = try #require(npz["camera"]).shape[0]
        let netN = 88 * 160, storedN = 68 * 120
        for i in 0..<n {
            let (fx, fy, h, p) = (cam[4 * i], cam[4 * i + 1], cam[4 * i + 2], cam[4 * i + 3])
            let cv = HkmDepth.cond(c.cond, heightM: h.isNaN ? nil : h, pitchDeg: p.isNaN ? nil : p)
            #expect(cv == Array(cond[(4 * i)..<(4 * i + 4)]), "frame \(i): cond \(cv)")
            let scale = HkmDepth.canonicalScale(c, fx: fx, fy: fy, srcW: 3840, srcH: 2160)
            let e = net[(i * netN)..<((i + 1) * netN)].map { expf($0) }
            let m = HkmDepth.metres(expNet: e, scale: scale)
            let ref = Array(metres[(i * netN)..<((i + 1) * netN)])
            let worst = zip(m, ref).map { abs($0 - $1) / $1 }.max() ?? 0
            #expect(worst < 1e-6, "frame \(i): metres worst relative error \(worst)")
            // Storage from the Lab's own metres: exact float16.
            let s = HkmDepth.stored(c, metres: ImageF32(width: 160, height: 88, data: ref))
            let sref = Array(stored[(i * storedN)..<((i + 1) * storedN)])
            var bad = 0
            for k in 0..<storedN where !(s[k] == sref[k] || (s[k].isNaN && sref[k].isNaN)) { bad += 1 }
            #expect(bad == 0, "frame \(i): \(bad) stored depth cells differ")
        }
    }

    @Test func hkmCameraFromSensorsMatchesTheLab() throws {
        let cfg = try config()
        let url = try caseURL()
        let s = try JSONValue.parse(Data(contentsOf: url.appendingPathComponent("inputs/sensors.json")))
        let npz = try NPZ(url: url.appendingPathComponent("frames/depth/expected.npz"))
        let times = try #require(npz["times"]).doubles, cam = try #require(npz["camera"]).doubles
        let lens = s["lens"]
        let height = try #require(HkmCamera.mobileHeight(cfg.inference.depth.cond, userHeightM: 1.78, cameraLocation: "chest"))
        let camera = HkmCamera(
            config: cfg, srcW: 3840, heightM: height, hfovDeg: 68.3,
            frameT: s["frame_t"].doubles, frameK: s["frame_K"].array?.compactMap(\.doubles),
            lens: (lens["fx"].double ?? 0, lens["fy"].double ?? 0, lens["w"].double ?? 0),
            gravT: s["grav_t"].doubles, grav: s["grav"].array?.compactMap(\.doubles))
        for (i, t) in times.enumerated() {
            let a = camera.at(t)
            #expect(a.fx == cam[4 * i] && a.fy == cam[4 * i + 1], "frame \(i): K \(a.fx), \(a.fy)")
            #expect(abs((a.heightM ?? .nan) - cam[4 * i + 2]) < 1e-12)
            #expect(abs((a.pitchDeg ?? .nan) - cam[4 * i + 3]) < 1e-9, "frame \(i): pitch \(String(describing: a.pitchDeg)) vs \(cam[4 * i + 3])")
        }
    }
}
