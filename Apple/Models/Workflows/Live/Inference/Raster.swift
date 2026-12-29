//
//  Raster.swift
//  HackEye
//
//  Plain CPU images and the OpenCV operations the Lab's front end uses, ported to Swift so the numbers match the
//  Lab (HKA26.2 S1, common/docs/device-parity.md section 3; no OpenCV in the app). Each port follows OpenCV 4.x's
//  algorithm (imgproc resize.cpp, color.cpp, smooth.cpp, deriv.cpp), including its rounding.
//

import Foundation

/// An 8-bit image, interleaved channels, row-major, no padding.
public nonisolated struct ImageU8: Sendable, Equatable {
    public let width: Int
    public let height: Int
    public let channels: Int
    public var data: [UInt8]

    public init(width: Int, height: Int, channels: Int, data: [UInt8]) {
        precondition(data.count == width * height * channels)
        self.width = width; self.height = height; self.channels = channels; self.data = data
    }

    public init(width: Int, height: Int, channels: Int, fill: UInt8 = 0) {
        self.init(width: width, height: height, channels: channels,
                  data: [UInt8](repeating: fill, count: width * height * channels))
    }

    /// Rows `y0..<y1`, columns `x0..<x1`.
    public func crop(x0: Int, y0: Int, x1: Int, y1: Int) -> ImageU8 {
        var out = [UInt8](repeating: 0, count: (x1 - x0) * (y1 - y0) * channels)
        let rowBytes = (x1 - x0) * channels
        data.withUnsafeBufferPointer { s in
            out.withUnsafeMutableBufferPointer { d in
                for y in y0..<y1 {
                    let si = (y * width + x0) * channels, di = (y - y0) * rowBytes
                    for k in 0..<rowBytes { d[di + k] = s[si + k] }
                }
            }
        }
        return ImageU8(width: x1 - x0, height: y1 - y0, channels: channels, data: out)
    }
}

/// A single-channel float image (or interleaved channels), row-major.
public nonisolated struct ImageF32: Sendable, Equatable {
    public let width: Int
    public let height: Int
    public let channels: Int
    public var data: [Float]

    public init(width: Int, height: Int, channels: Int = 1, data: [Float]) {
        precondition(data.count == width * height * channels)
        self.width = width; self.height = height; self.channels = channels; self.data = data
    }

    public init(width: Int, height: Int, channels: Int = 1, fill: Float = 0) {
        self.init(width: width, height: height, channels: channels,
                  data: [Float](repeating: fill, count: width * height * channels))
    }

    public init(_ u8: ImageU8) {
        self.init(width: u8.width, height: u8.height, channels: u8.channels, data: u8.data.map(Float.init))
    }
}

// MARK: - Rounding helpers (OpenCV / Python)

/// `cvRound` / `saturate_cast<int>(double)`: round half to even.
@inline(__always) nonisolated func cvRound(_ v: Double) -> Int { Int(v.rounded(.toNearestOrEven)) }
/// Python 3 `round(x)` (half to even).
@inline(__always) nonisolated func pyRound(_ v: Double) -> Int { Int(v.rounded(.toNearestOrEven)) }
/// `saturate_cast<uchar>(float)`: lrintf (half to even), clamped to 0...255.
@inline(__always) nonisolated func saturateU8(_ v: Float) -> UInt8 {
    let r = v.rounded(.toNearestOrEven)
    return r <= 0 ? 0 : (r >= 255 ? 255 : UInt8(r))
}

// MARK: - INTER_AREA

public nonisolated enum Resize {

    /// One source sample of a destination cell (`DecimateAlpha` in resize.cpp).
    struct Tap { let di: Int; let si: Int; let alpha: Float }

    /// resize.cpp `computeResizeAreaTab`.
    static func areaTab(ssize: Int, dsize: Int, scale: Double) -> [Tap] {
        var tab: [Tap] = []
        for dx in 0..<dsize {
            let fsx1 = Double(dx) * scale
            let fsx2 = fsx1 + scale
            let cellWidth = min(scale, Double(ssize) - fsx1)
            var sx1 = Int(fsx1.rounded(.up)), sx2 = Int(fsx2.rounded(.down))
            sx2 = min(sx2, ssize - 1)
            sx1 = min(sx1, sx2)
            if Double(sx1) - fsx1 > 1e-3 {
                tab.append(Tap(di: dx, si: sx1 - 1, alpha: Float((Double(sx1) - fsx1) / cellWidth)))
            }
            if sx1 < sx2 {
                for sx in sx1..<sx2 { tab.append(Tap(di: dx, si: sx, alpha: Float(1.0 / cellWidth))) }
            }
            if fsx2 - Double(sx2) > 1e-3 {
                tab.append(Tap(di: dx, si: sx2, alpha: Float(min(min(fsx2 - Double(sx2), 1.0), cellWidth) / cellWidth)))
            }
        }
        return tab
    }

    /// `cv2.resize(src, (w, h), interpolation=cv2.INTER_AREA)`, 8-bit. A downscale on both axes is the area
    /// average; any upscale (the portrait depth input: 626 -> 640 rows) is OpenCV's linear path with area-mode taps.
    public static func area(_ src: ImageU8, width w: Int, height h: Int) -> ImageU8 {
        if w == src.width, h == src.height { return src }
        let sx = Double(src.width) / Double(w), sy = Double(src.height) / Double(h)
        if sx < 1 || sy < 1 { return areaUp(src, width: w, height: h) }
        let isx = Int(sx.rounded()), isy = Int(sy.rounded())
        if abs(sx - Double(isx)) < .ulpOfOne, abs(sy - Double(isy)) < .ulpOfOne {
            return areaFast(src, width: w, height: h, sx: isx, sy: isy)
        }
        let rows = areaGeneral(Self.floatRows(src), sw: src.width, sh: src.height, cn: src.channels, w: w, h: h)
        return ImageU8(width: w, height: h, channels: src.channels, data: rows.map(saturateU8))
    }

    /// INTER_AREA for a float image, no rounding. A downscale on both axes is the area average; otherwise (the
    /// portrait depth map, 88x160 -> 120x68) OpenCV's linear path with area-mode taps on both axes.
    public static func area(_ src: ImageF32, width w: Int, height h: Int) -> ImageF32 {
        if w == src.width, h == src.height { return src }
        let sx = Double(src.width) / Double(w), sy = Double(src.height) / Double(h)
        if sx < 1 || sy < 1 { return areaUp(src, width: w, height: h) }
        let isx = Int(sx.rounded()), isy = Int(sy.rounded())
        if abs(sx - Double(isx)) < .ulpOfOne, abs(sy - Double(isy)) < .ulpOfOne {
            // resizeAreaFast_<float, float>: sum * (1/area) in float.
            let cn = src.channels, area = isx * isy
            let scale = 1 / Float(area)
            var out = [Float](repeating: 0, count: w * h * cn)
            src.data.withUnsafeBufferPointer { s in
                for dy in 0..<h {
                    for dx in 0..<w {
                        for c in 0..<cn {
                            var sum: Float = 0
                            for ky in 0..<isy {
                                let row = (dy * isy + ky) * src.width
                                for kx in 0..<isx { sum += s[(row + dx * isx + kx) * cn + c] }
                            }
                            out[(dy * w + dx) * cn + c] = sum * scale
                        }
                    }
                }
            }
            return ImageF32(width: w, height: h, channels: cn, data: out)
        }
        let rows = areaGeneral(src.data, sw: src.width, sh: src.height, cn: src.channels, w: w, h: h)
        return ImageF32(width: w, height: h, channels: src.channels, data: rows)
    }

    private static func floatRows(_ src: ImageU8) -> [Float] { src.data.map(Float.init) }

    /// Fixed-point scale of the 8-bit linear coefficients (`INTER_RESIZE_COEF_SCALE`).
    static let coefScale: Float = 2048

    /// The area-mode linear taps of one axis (resize.cpp `resize`, generic path with `area_mode`):
    /// `sx = floor(d * scale)`, `f = (d + 1) - (sx + 1) / scale` folded into [0, 1), the last source sample alone.
    /// Returns the source index, the two fixed-point weights, and the first index that reads one sample only.
    static func areaUpTaps(ssize: Int, dsize: Int) -> (taps: [(s: Int, a0: Int, a1: Int)], limit: Int) {
        let (g, limit) = areaUpGeometry(ssize: ssize, dsize: dsize)
        // saturate_cast<short>(cbuf[k] * INTER_RESIZE_COEF_SCALE)
        return (g.map { ($0.s, Int(((1 - $0.f) * coefScale).rounded(.toNearestOrEven)), Int(($0.f * coefScale).rounded(.toNearestOrEven))) }, limit)
    }

    /// The source index and float weight `f` (the second tap's weight; the first is `1 - f`) of every destination
    /// index, and the first index that reads one sample only. Shared by the 8-bit and the float linear paths.
    static func areaUpGeometry(ssize: Int, dsize: Int) -> (taps: [(s: Int, f: Float)], limit: Int) {
        let inv = Double(dsize) / Double(ssize), scale = 1 / inv
        var limit = dsize
        var taps: [(s: Int, f: Float)] = []
        for d in 0..<dsize {
            var s = Int((Double(d) * scale).rounded(.down))
            var f = Float(Double(d + 1) - Double(s + 1) * inv)
            f = f <= 0 ? 0 : f - f.rounded(.down)
            if s < 0 { f = 0; s = 0 }
            if s + 1 >= ssize {
                limit = min(limit, d)
                if s >= ssize - 1 { f = 0; s = ssize - 1 }
            }
            taps.append((s, f))
        }
        return (taps, limit)
    }

    /// resize.cpp `resizeGeneric_` for float: `HResizeLinear<float, float, float>` (`S[sx] * a0 + S[sx + 1] * a1`, or
    /// `S[sx] * a0` from the first one-sample index) into float rows, then `VResizeLinear<float, float, float>`
    /// (`S0 * b0 + S1 * b1`). Float weights, no fixed point, no rounding; a NaN in either tap's sample propagates even
    /// at weight 0 (0 * NaN = NaN), as in cv2.
    private static func areaUp(_ src: ImageF32, width w: Int, height h: Int) -> ImageF32 {
        let cn = src.channels, sw = src.width
        let (xt, xmax) = areaUpGeometry(ssize: sw, dsize: w)
        let (yt, _) = areaUpGeometry(ssize: src.height, dsize: h)
        let width = w * cn
        var cache: [Int: [Float]] = [:]
        func row(_ y: Int) -> [Float] {
            if let r = cache[y] { return r }
            var r = [Float](repeating: 0, count: width)
            src.data.withUnsafeBufferPointer { s in
                let base = y * sw * cn
                for dx in 0..<w {
                    let t = xt[dx], i = base + t.s * cn
                    let a0 = 1 - t.f, a1 = t.f
                    for c in 0..<cn {
                        r[dx * cn + c] = dx < xmax ? s[i + c] * a0 + s[i + cn + c] * a1 : s[i + c] * a0
                    }
                }
            }
            cache[y] = r
            return r
        }
        var out = [Float](repeating: 0, count: width * h)
        for dy in 0..<h {
            let t = yt[dy]
            let s0 = row(t.s), s1 = row(min(t.s + 1, src.height - 1))
            let b0 = 1 - t.f, b1 = t.f
            for x in 0..<width { out[dy * width + x] = s0[x] * b0 + s1[x] * b1 }
        }
        return ImageF32(width: w, height: h, channels: cn, data: out)
    }

    /// resize.cpp `resizeGeneric_` for uchar with `HResizeLinear` (int sums of short weights) and `VResizeLinear`
    /// (`VResizeLinearVec_32s8u` on 16-byte blocks: `((S0 >> 4) * b0 >> 16) + ((S1 >> 4) * b1 >> 16) + 2) >> 2`, the
    /// tail `(S0 * b0 + S1 * b1 + 2^21) >> 22`).
    private static func areaUp(_ src: ImageU8, width w: Int, height h: Int) -> ImageU8 {
        let cn = src.channels, sw = src.width
        let (xt, xmax) = areaUpTaps(ssize: sw, dsize: w)
        let (yt, _) = areaUpTaps(ssize: src.height, dsize: h)
        let width = w * cn
        let one = Int(coefScale)
        func hrow(_ y: Int) -> [Int32] {
            var r = [Int32](repeating: 0, count: width)
            src.data.withUnsafeBufferPointer { s in
                let row = y * sw * cn
                for dx in 0..<w {
                    let t = xt[dx], i = row + t.s * cn
                    for c in 0..<cn {
                        let v = dx < xmax ? Int(s[i + c]) * t.a0 + Int(s[i + cn + c]) * t.a1 : Int(s[i + c]) * one
                        r[dx * cn + c] = Int32(v)
                    }
                }
            }
            return r
        }
        var cache: [Int: [Int32]] = [:]
        func row(_ y: Int) -> [Int32] {
            if let r = cache[y] { return r }
            let r = hrow(y); cache[y] = r
            return r
        }
        let simd = width - width % 16
        var out = [UInt8](repeating: 0, count: width * h)
        for dy in 0..<h {
            let t = yt[dy]
            let s0 = row(t.s), s1 = row(min(t.s + 1, src.height - 1))
            let b0 = Int32(t.a0), b1 = Int32(t.a1)
            for x in 0..<width {
                let v: Int32
                if x < simd {
                    v = ((((s0[x] >> 4) * b0) >> 16) + (((s1[x] >> 4) * b1) >> 16) + 2) >> 2
                } else {
                    v = (s0[x] * b0 + s1[x] * b1 + (1 << 21)) >> 22
                }
                out[dy * width + x] = UInt8(clamping: v)
            }
        }
        return ImageU8(width: w, height: h, channels: cn, data: out)
    }

    /// resize.cpp `resizeAreaFast_` for uchar: an integer sum per cell, then `saturate_cast<uchar>(sum * (1.f/area))`;
    /// the 2x2 case is the SIMD path `(a + b + c + d + 2) >> 2`.
    private static func areaFast(_ src: ImageU8, width w: Int, height h: Int, sx: Int, sy: Int) -> ImageU8 {
        let cn = src.channels, area = sx * sy
        let scale = 1 / Float(area)
        let twoByTwo = sx == 2 && sy == 2 && (cn == 1 || cn == 3 || cn == 4)
        var out = [UInt8](repeating: 0, count: w * h * cn)
        src.data.withUnsafeBufferPointer { s in
            out.withUnsafeMutableBufferPointer { d in
                for dy in 0..<h {
                    for dx in 0..<w {
                        for c in 0..<cn {
                            var sum = 0
                            for ky in 0..<sy {
                                let row = (dy * sy + ky) * src.width + dx * sx
                                for kx in 0..<sx { sum += Int(s[(row + kx) * cn + c]) }
                            }
                            d[(dy * w + dx) * cn + c] = twoByTwo ? UInt8((sum + 2) >> 2) : saturateU8(Float(sum) * scale)
                        }
                    }
                }
            }
        }
        return ImageU8(width: w, height: h, channels: cn, data: out)
    }

    /// resize.cpp `ResizeArea_Invoker`: per destination row, the source rows of its y taps are each reduced along x
    /// (`buf = sum alpha * src`) and summed with their beta, all in float.
    private static func areaGeneral(_ src: [Float], sw: Int, sh: Int, cn: Int, w: Int, h: Int) -> [Float] {
        let xtab = areaTab(ssize: sw, dsize: w, scale: Double(sw) / Double(w))
        let ytab = areaTab(ssize: sh, dsize: h, scale: Double(sh) / Double(h))
        var out = [Float](repeating: 0, count: w * h * cn)
        var buf = [Float](repeating: 0, count: w * cn)
        var sum = [Float](repeating: 0, count: w * cn)
        var prevDy = -1
        src.withUnsafeBufferPointer { s in
            for tap in ytab {
                for i in buf.indices { buf[i] = 0 }
                let row = tap.si * sw
                for xt in xtab {
                    for c in 0..<cn { buf[xt.di * cn + c] += s[(row + xt.si) * cn + c] * xt.alpha }
                }
                if tap.di != prevDy {
                    if prevDy >= 0 {
                        for i in 0..<(w * cn) { out[prevDy * w * cn + i] = sum[i] }
                    }
                    for i in 0..<(w * cn) { sum[i] = tap.alpha * buf[i] }
                    prevDy = tap.di
                } else {
                    for i in 0..<(w * cn) { sum[i] += tap.alpha * buf[i] }
                }
            }
        }
        if prevDy >= 0 {
            for i in 0..<(w * cn) { out[prevDy * w * cn + i] = sum[i] }
        }
        return out
    }

    // MARK: INTER_NEAREST

    /// `cv2.resize(src, (w, h), interpolation=cv2.INTER_NEAREST)`: `sx = floor(dx * srcW / w)`, clamped.
    public static func nearest(_ src: ImageU8, width w: Int, height h: Int) -> ImageU8 {
        let ifx = Double(src.width) / Double(w), ify = Double(src.height) / Double(h)
        let cn = src.channels
        let xofs = (0..<w).map { min(Int((Double($0) * ifx).rounded(.down)), src.width - 1) }
        var out = [UInt8](repeating: 0, count: w * h * cn)
        for dy in 0..<h {
            let sy = min(Int((Double(dy) * ify).rounded(.down)), src.height - 1)
            for dx in 0..<w {
                for c in 0..<cn { out[(dy * w + dx) * cn + c] = src.data[(sy * src.width + xofs[dx]) * cn + c] }
            }
        }
        return ImageU8(width: w, height: h, channels: cn, data: out)
    }

    // MARK: INTER_LINEAR (float)

    /// `cv2.resize(src, (w, h), interpolation=cv2.INTER_LINEAR)` for float images: half-pixel centres, float
    /// coefficients, edge samples clamped (resize.cpp `resizeGeneric_` with `HResizeLinear` / `VResizeLinear`).
    public static func linear(_ src: ImageF32, width w: Int, height h: Int) -> ImageF32 {
        if w == src.width, h == src.height { return src }
        let cn = src.channels
        func taps(_ dsize: Int, _ ssize: Int) -> [(Int, Float)] {
            let scale = Double(ssize) / Double(dsize)
            return (0..<dsize).map { d in
                var f = Float((Double(d) + 0.5) * scale - 0.5)
                var s = Int(f.rounded(.down))
                f -= Float(s)
                if s < 0 { f = 0; s = 0 }
                if s >= ssize - 1 { f = 0; s = ssize - 1 }
                return (s, f)
            }
        }
        let xt = taps(w, src.width), yt = taps(h, src.height)
        var out = [Float](repeating: 0, count: w * h * cn)
        // Horizontal pass per source row, then vertical blend (HResize then VResize).
        func hrow(_ y: Int) -> [Float] {
            var r = [Float](repeating: 0, count: w * cn)
            for dx in 0..<w {
                let (s, f) = xt[dx]
                let s1 = min(s + 1, src.width - 1)
                for c in 0..<cn {
                    let a = src.data[(y * src.width + s) * cn + c], b = src.data[(y * src.width + s1) * cn + c]
                    r[dx * cn + c] = f == 0 ? a * (1 - f) : a * (1 - f) + b * f
                }
            }
            return r
        }
        var cache: [Int: [Float]] = [:]
        for dy in 0..<h {
            let (s, f) = yt[dy]
            let r0 = cache[s] ?? hrow(s); cache[s] = r0
            let s1 = min(s + 1, src.height - 1)
            let r1 = cache[s1] ?? hrow(s1); cache[s1] = r1
            for i in 0..<(w * cn) { out[dy * w * cn + i] = r0[i] * (1 - f) + r1[i] * f }
        }
        return ImageF32(width: w, height: h, channels: cn, data: out)
    }
}

// MARK: - Colour

public nonisolated enum ColorConversion {
    /// `cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)` (= BGR2GRAY of the same pixels) for 8-bit:
    /// `(R*9798 + G*19235 + B*3735 + 16384) >> 15` (OpenCV 4.x color_rgb fixed point, 15 bits; checked against
    /// cv2 4.14 on 200k random pixels).
    public static func rgbToGray(_ src: ImageU8) -> ImageU8 {
        precondition(src.channels >= 3)
        let cn = src.channels, n = src.width * src.height
        var out = [UInt8](repeating: 0, count: n)
        src.data.withUnsafeBufferPointer { s in
            for i in 0..<n {
                let r = Int(s[i * cn]), g = Int(s[i * cn + 1]), b = Int(s[i * cn + 2])
                out[i] = UInt8((r * 9798 + g * 19235 + b * 3735 + 16384) >> 15)
            }
        }
        return ImageU8(width: src.width, height: src.height, channels: 1, data: out)
    }
}

// MARK: - Filters

public nonisolated enum Filter {

    /// `BORDER_REFLECT_101` index.
    @inline(__always) static func reflect101(_ i: Int, _ n: Int) -> Int {
        if n == 1 { return 0 }
        var i = i
        while i < 0 || i >= n { i = i < 0 ? -i : 2 * n - 2 - i }
        return i
    }

    /// `cv2.getGaussianKernel(n, sigma, CV_32F)`: the fixed small kernels for an odd n <= 7 and sigma <= 0, else
    /// `exp(-x^2 / (2 sigma^2))` normalised (sigma <= 0: `0.3 * ((n - 1) * 0.5 - 1) + 0.8`).
    public static func gaussianKernel(_ n: Int, sigma: Double) -> [Float] {
        let small: [Int: [Float]] = [1: [1], 3: [0.25, 0.5, 0.25], 5: [0.0625, 0.25, 0.375, 0.25, 0.0625],
                                     7: [0.03125, 0.109375, 0.21875, 0.28125, 0.21875, 0.109375, 0.03125]]
        if n % 2 == 1, n <= 7, sigma <= 0, let k = small[n] { return k }
        let s = sigma > 0 ? sigma : ((Double(n) - 1) * 0.5 - 1) * 0.3 + 0.8
        let scale2 = -0.5 / (s * s)
        var k = [Double](repeating: 0, count: n)
        var sum = 0.0
        for i in 0..<n {
            let x = Double(i) - Double(n - 1) * 0.5
            k[i] = exp(scale2 * x * x)
            sum += k[i]
        }
        return k.map { Float($0 / sum) }
    }

    /// `cv2.GaussianBlur(src, (k, k), sigma, sigma)` for a single-channel float image, BORDER_REFLECT_101, separable
    /// (rows, then columns).
    public static func gaussianBlur(_ src: ImageF32, ksize: Int, sigma: Double) -> ImageF32 {
        let k = gaussianKernel(ksize, sigma: sigma)
        let r = ksize / 2, w = src.width, h = src.height
        var tmp = [Float](repeating: 0, count: w * h)
        for y in 0..<h {
            for x in 0..<w {
                var s: Float = 0
                for i in 0..<ksize { s += k[i] * src.data[y * w + reflect101(x + i - r, w)] }
                tmp[y * w + x] = s
            }
        }
        var out = [Float](repeating: 0, count: w * h)
        for y in 0..<h {
            for x in 0..<w {
                var s: Float = 0
                for i in 0..<ksize { s += k[i] * tmp[reflect101(y + i - r, h) * w + x] }
                out[y * w + x] = s
            }
        }
        return ImageF32(width: w, height: h, data: out)
    }

    /// `cv2.Sobel(src, cv2.CV_32F, 1, 0, ksize=3)` and `(0, 1)`, BORDER_REFLECT_101, 8-bit single channel.
    public static func sobel3(_ src: ImageU8) -> (gx: [Float], gy: [Float]) {
        let w = src.width, h = src.height
        var gx = [Float](repeating: 0, count: w * h), gy = gx
        src.data.withUnsafeBufferPointer { s in
            @inline(__always) func p(_ x: Int, _ y: Int) -> Float { Float(s[reflect101(y, h) * w + reflect101(x, w)]) }
            for y in 0..<h {
                for x in 0..<w {
                    gx[y * w + x] = (p(x + 1, y - 1) - p(x - 1, y - 1)) + 2 * (p(x + 1, y) - p(x - 1, y))
                        + (p(x + 1, y + 1) - p(x - 1, y + 1))
                    gy[y * w + x] = (p(x - 1, y + 1) - p(x - 1, y - 1)) + 2 * (p(x, y + 1) - p(x, y - 1))
                        + (p(x + 1, y + 1) - p(x + 1, y - 1))
                }
            }
        }
        return (gx, gy)
    }
}
