//
//  LegacyMotion.swift
//  HackEyeTests
//
//  The motion step as it was before 26.4.12 (verbatim from v26.4.11 `PhaseCorrelate.swift`, `Farneback.swift`,
//  `MotionTrack.swift`, types renamed `Legacy...`; `MotionSample` and the shared filters are the app's): two forward
//  DFTs per frame pair, both Farneback pyramids per flow, the kernel set-up per `polyExp`. The reference of `MotionCacheTests`.
//

import Accelerate
import Foundation
@testable import HackEye


nonisolated final class LegacyPhaseCorrelator: @unchecked Sendable {
    let width: Int
    let height: Int
    /// `createHanningWindow((width, height), CV_32F)`.
    let window: [Float]
    // DFT matrices: cos / sin of 2 pi k n / N, symmetric.
    private let cw: [Double], sw: [Double], ch: [Double], sh: [Double]

    init(width: Int, height: Int) {
        self.width = width
        self.height = height
        window = Self.hanningWindow(width: width, height: height)
        func tables(_ n: Int) -> ([Double], [Double]) {
            var c = [Double](repeating: 0, count: n * n), s = c
            for k in 0..<n {
                for j in 0..<n {
                    let a = 2 * Double.pi * Double((k * j) % n) / Double(n)
                    c[k * n + j] = cos(a); s[k * n + j] = sin(a)
                }
            }
            return (c, s)
        }
        (cw, sw) = tables(width)
        (ch, sh) = tables(height)
    }

    /// phasecorr.cpp `createHanningWindow`: `sqrt(wr(i) * wc(j))` with `w(k) = 0.5 * (1 - cos(2 pi k / (n - 1)))`.
    static func hanningWindow(width: Int, height: Int) -> [Float] {
        let c0 = 2 * Double.pi / Double(width - 1), c1 = 2 * Double.pi / Double(height - 1)
        let wc = (0..<width).map { 0.5 * (1 - cos(c0 * Double($0))) }
        var out = [Float](repeating: 0, count: width * height)
        for i in 0..<height {
            let wr = 0.5 * (1 - cos(c1 * Double(i)))
            for j in 0..<width { out[i * width + j] = Float(wr * wc[j]) }
        }
        return out.map { $0.squareRoot() }
    }

    /// `cv2.phaseCorrelate(a, b, window)`: the sub-pixel shift (x, y) of `b` against `a` (float32 images of
    /// width x height): the cross-power spectrum `A conj(B) / |A conj(B)|`, its inverse DFT, quadrant swap, the
    /// peak, the 5x5 weighted centroid around it, and `centre - centroid`.
    func shift(_ a: [Float], _ b: [Float]) -> (x: Double, y: Double) {
        let n = width * height
        precondition(a.count == n && b.count == n)
        // Window multiply in float, as OpenCV.
        let wa = (0..<n).map { Double(a[$0] * window[$0]) }
        let wb = (0..<n).map { Double(b[$0] * window[$0]) }
        let (ar, ai) = forward(wa), (br, bi) = forward(wb)
        // P = A * conj(B); C = P * |P| / (|P|^2 + FLT_EPSILON) (magSpectrums + divSpectrums).
        var cr = [Double](repeating: 0, count: n), ci = cr
        let eps = Double(Float.ulpOfOne)
        for k in 0..<n {
            let pr = ar[k] * br[k] + ai[k] * bi[k]
            let pi = ai[k] * br[k] - ar[k] * bi[k]
            let m = (pr * pr + pi * pi).squareRoot()
            let d = m * m + eps
            cr[k] = pr * m / d
            ci[k] = pi * m / d
        }
        let c = inverseReal(cr, ci)
        // fftShift: swap quadrants (even sizes in use; odd sizes follow OpenCV's cx = cols / 2).
        let cx = width / 2, cy = height / 2
        var shifted = [Double](repeating: 0, count: n)
        for y in 0..<height {
            for x in 0..<width {
                shifted[((y + cy) % height) * width + (x + cx) % width] = c[y * width + x]
            }
        }
        // minMaxLoc: the first maximum in row-major order.
        var peak = 0
        for k in 1..<n where shifted[k] > shifted[peak] { peak = k }
        let px = peak % width, py = peak / width
        // weightedCentroid, 5x5, clamped to the image.
        let minr = max(py - 2, 0), maxr = min(py + 2, height - 1)
        let minc = max(px - 2, 0), maxc = min(px + 2, width - 1)
        var sx = 0.0, sy = 0.0, s = 0.0
        for y in minr...maxr {
            for x in minc...maxc {
                let v = shifted[y * width + x]
                sx += Double(x) * v; sy += Double(y) * v; s += v
            }
        }
        s += .ulpOfOne
        return (Double(width) / 2 - sx / s, Double(height) / 2 - sy / s)
    }

    /// 2-D DFT of a real image: X = F_H x F_W with F = C - iS.
    private func forward(_ x: [Double]) -> ([Double], [Double]) {
        let w = width, h = height
        // Row transform: R = x C_W, I = -x S_W   (h x w)
        let r1 = mul(x, h, w, cw, w), i1 = mul(x, h, w, sw, w).map { -$0 }
        // Column transform: (C_H - i S_H)(R + i I) = C_H R + S_H I + i (C_H I - S_H R)
        let a = mul(ch, h, h, r1, w), b = mul(sh, h, h, i1, w)
        let c = mul(ch, h, h, i1, w), d = mul(sh, h, h, r1, w)
        return (zip(a, b).map(+), zip(c, d).map(-))
    }

    /// Real part of the unscaled inverse 2-D DFT (F = C + iS), as `cv::idft` with a real output.
    private func inverseReal(_ xr: [Double], _ xi: [Double]) -> [Double] {
        let w = width, h = height
        // Columns: (C_H + i S_H)(xr + i xi) = C_H xr - S_H xi + i (C_H xi + S_H xr)
        let a = mul(ch, h, h, xr, w), b = mul(sh, h, h, xi, w)
        let c = mul(ch, h, h, xi, w), d = mul(sh, h, h, xr, w)
        let yr = zip(a, b).map(-), yi = zip(c, d).map(+)
        // Rows, real part only: yr C_W - yi S_W
        let e = mul(yr, h, w, cw, w), f = mul(yi, h, w, sw, w)
        return zip(e, f).map(-)
    }

    /// (m x k) * (k x n), row-major.
    private func mul(_ a: [Double], _ m: Int, _ k: Int, _ b: [Double], _ n: Int) -> [Double] {
        var out = [Double](repeating: 0, count: m * n)
        vDSP_mmulD(a, 1, b, 1, &out, 1, vDSP_Length(m), vDSP_Length(n), vDSP_Length(k))
        return out
    }
}


nonisolated struct LegacyFarneback: Sendable {
    let pyrScale: Double
    let levels: Int
    let winsize: Int
    let iterations: Int
    let polyN: Int
    let polySigma: Double

    init(pyrScale: Double, levels: Int, winsize: Int, iterations: Int, polyN: Int, polySigma: Double) {
        self.pyrScale = pyrScale; self.levels = levels; self.winsize = winsize
        self.iterations = iterations; self.polyN = polyN; self.polySigma = polySigma
    }

    init(_ c: DeviceConfig.Farneback) {
        precondition(c.flags == 0, "only flags 0 (box blur, no initial flow) is ported")
        self.init(pyrScale: c.pyrScale, levels: c.levels, winsize: c.winsize, iterations: c.iterations,
                  polyN: c.polyN, polySigma: c.polySigma)
    }

    /// Dense flow of `next` against `prev` (8-bit single-channel, same size): interleaved (u, v) per pixel.
    // py: cv2.calcOpticalFlowLegacyFarneback (optflowgf.cpp LegacyFarnebackOpticalFlowImpl::calc)
    func flow(_ prev: ImageU8, _ next: ImageU8) -> ImageF32 {
        precondition(prev.width == next.width && prev.height == next.height && prev.channels == 1)
        let minSize = 32.0
        var nLevels = 0
        var scale = 1.0
        while nLevels < levels {
            scale *= pyrScale
            if Double(prev.width) * scale < minSize || Double(prev.height) * scale < minSize { break }
            nLevels += 1
        }
        let fimgs = [ImageF32(prev), ImageF32(next)]
        var prevFlow: ImageF32?
        var flow = ImageF32(width: 1, height: 1, channels: 2)
        for k in stride(from: nLevels, through: 0, by: -1) {
            var s = 1.0
            for _ in 0..<k { s *= pyrScale }
            let sigma = (1 / s - 1) * 0.5
            let smooth = max(cvRound(sigma * 5) | 1, 3)
            let w = cvRound(Double(prev.width) * s), h = cvRound(Double(prev.height) * s)
            if let pf = prevFlow {
                flow = Resize.linear(pf, width: w, height: h)
                let f = Float(1 / pyrScale)
                for i in flow.data.indices { flow.data[i] *= f }
            } else {
                flow = ImageF32(width: w, height: h, channels: 2)
            }
            let r = fimgs.map { img -> ImageF32 in
                let blurred = Filter.gaussianBlur(img, ksize: smooth, sigma: sigma)
                return polyExp(Resize.linear(blurred, width: w, height: h))
            }
            var m = ImageF32(width: w, height: h, channels: 5)
            updateMatrices(r[0], r[1], flow, &m, 0, h)
            for i in 0..<iterations {
                updateFlowBlur(r[0], r[1], &flow, &m, blockSize: winsize, updateMatrices: i < iterations - 1)
            }
            prevFlow = flow
        }
        return flow
    }

    // MARK: Polynomial expansion

    /// optflowgf.cpp `LegacyFarnebackPrepareGaussian`: the 1-D kernels g, x g, x^2 g and four entries of the inverse
    /// 6x6 moment matrix.
    func prepareGaussian() -> (g: [Float], xg: [Float], xxg: [Float], ig11: Double, ig03: Double, ig33: Double, ig55: Double) {
        let n = polyN
        let sigma = polySigma < Double(Float.ulpOfOne) ? Double(n) * 0.3 : polySigma
        var g = [Float](repeating: 0, count: 2 * n + 1), xg = g, xxg = g
        var s = 0.0
        for x in -n...n {
            g[x + n] = Float(exp(Double(-x * x) / (2 * sigma * sigma)))
            s += Double(g[x + n])
        }
        s = 1 / s
        for x in -n...n {
            g[x + n] = Float(Double(g[x + n]) * s)
            xg[x + n] = Float(x) * g[x + n]
            xxg[x + n] = Float(x * x) * g[x + n]
        }
        var G = [[Double]](repeating: [Double](repeating: 0, count: 6), count: 6)
        for y in -n...n {
            for x in -n...n {
                let gy = g[y + n], gx = g[x + n]
                let fx = Float(x), fy = Float(y)
                G[0][0] += Double(gy * gx)
                G[1][1] += Double(gy * gx * fx * fx)
                G[3][3] += Double(gy * gx * fx * fx * fx * fx)
                G[5][5] += Double(gy * gx * fx * fx * fy * fy)
            }
        }
        G[2][2] = G[1][1]; G[0][3] = G[1][1]; G[0][4] = G[1][1]; G[3][0] = G[1][1]; G[4][0] = G[1][1]
        G[4][4] = G[3][3]
        G[3][4] = G[5][5]; G[4][3] = G[5][5]
        let inv = Self.invert(G)
        return (g, xg, xxg, inv[1][1], inv[0][3], inv[3][3], inv[5][5])
    }

    /// Gauss-Jordan inverse with partial pivoting (OpenCV uses Cholesky; the values agree to rounding).
    static func invert(_ m: [[Double]]) -> [[Double]] {
        let n = m.count
        var a = m
        var inv = (0..<n).map { i in (0..<n).map { $0 == i ? 1.0 : 0.0 } }
        for c in 0..<n {
            var p = c
            for r in (c + 1)..<n where abs(a[r][c]) > abs(a[p][c]) { p = r }
            a.swapAt(c, p); inv.swapAt(c, p)
            let d = a[c][c]
            for j in 0..<n { a[c][j] /= d; inv[c][j] /= d }
            for r in 0..<n where r != c {
                let f = a[r][c]
                if f == 0 { continue }
                for j in 0..<n { a[r][j] -= f * a[c][j]; inv[r][j] -= f * inv[c][j] }
            }
        }
        return inv
    }

    /// optflowgf.cpp `LegacyFarnebackPolyExp`: per pixel the 5 coefficients (r2..r6; r1 is not stored) of the local
    /// quadratic fit, vertical pass in float, horizontal pass in double, replicated borders.
    func polyExp(_ src: ImageF32) -> ImageF32 {
        let n = polyN
        let (g, xg, xxg, ig11, ig03, ig33, ig55) = prepareGaussian()
        let width = src.width, height = src.height
        var dst = [Float](repeating: 0, count: width * height * 5)
        // row has n*3 floats of border on each side; index i maps to storage i + n*3.
        let off = n * 3
        var row = [Float](repeating: 0, count: (width + n * 2) * 3)
        src.data.withUnsafeBufferPointer { s in
            for y in 0..<height {
                var g0 = g[n]
                let srow0 = y * width
                for x in 0..<width {
                    row[off + x * 3] = s[srow0 + x] * g0
                    row[off + x * 3 + 1] = 0
                    row[off + x * 3 + 2] = 0
                }
                for k in 1...n {
                    g0 = g[n + k]
                    let g1 = xg[n + k], g2 = xxg[n + k]
                    let r0 = max(y - k, 0) * width, r1 = min(y + k, height - 1) * width
                    for x in 0..<width {
                        let p = s[r0 + x] + s[r1 + x]
                        let t0 = row[off + x * 3] + g0 * p
                        let t1 = row[off + x * 3 + 1] + g1 * (s[r1 + x] - s[r0 + x])
                        let t2 = row[off + x * 3 + 2] + g2 * p
                        row[off + x * 3] = t0; row[off + x * 3 + 1] = t1; row[off + x * 3 + 2] = t2
                    }
                }
                for x in 0..<(n * 3) {
                    row[off - 1 - x] = row[off + 2 - x]
                    row[off + width * 3 + x] = row[off + width * 3 + x - 3]
                }
                for x in 0..<width {
                    g0 = g[n]
                    var b1 = Double(row[off + x * 3] * g0), b2 = 0.0, b3 = Double(row[off + x * 3 + 1] * g0)
                    var b4 = 0.0, b5 = Double(row[off + x * 3 + 2] * g0), b6 = 0.0
                    for k in 1...n {
                        let rp = off + (x + k) * 3, rm = off + (x - k) * 3
                        let tg = Double(row[rp] + row[rm])
                        g0 = g[n + k]
                        b1 += tg * Double(g0)
                        b4 += tg * Double(xxg[n + k])
                        b2 += Double(row[rp] - row[rm]) * Double(xg[n + k])
                        b3 += Double(row[rp + 1] + row[rm + 1]) * Double(g0)
                        b6 += Double(row[rp + 1] - row[rm + 1]) * Double(xg[n + k])
                        b5 += Double(row[rp + 2] + row[rm + 2]) * Double(g0)
                    }
                    let d = (y * width + x) * 5
                    dst[d + 1] = Float(b2 * ig11)
                    dst[d] = Float(b3 * ig11)
                    dst[d + 3] = Float(b1 * ig03 + b4 * ig33)
                    dst[d + 2] = Float(b1 * ig03 + b5 * ig33)
                    dst[d + 4] = Float(b6 * ig55)
                }
            }
        }
        return ImageF32(width: width, height: height, channels: 5, data: dst)
    }

    // MARK: Flow update

    /// optflowgf.cpp `LegacyFarnebackUpdateMatrices` for rows `y0..<y1`.
    func updateMatrices(_ r0: ImageF32, _ r1: ImageF32, _ flow: ImageF32, _ m: inout ImageF32, _ y0: Int, _ y1: Int) {
        let border: [Float] = [0.14, 0.14, 0.4472, 0.4472, 0.4472]
        let BORDER = 5
        let width = flow.width, height = flow.height
        let step1 = width * 5
        for y in y0..<y1 {
            for x in 0..<width {
                let dx = flow.data[(y * width + x) * 2], dy = flow.data[(y * width + x) * 2 + 1]
                var fx = Float(x) + dx, fy = Float(y) + dy
                let x1 = Int(fx.rounded(.down)), y1i = Int(fy.rounded(.down))
                var r2: Float, r3: Float, r4: Float, r5: Float, r6: Float
                fx -= Float(x1); fy -= Float(y1i)
                let R0 = (y * width + x) * 5
                if x1 >= 0, x1 < width - 1, y1i >= 0, y1i < height - 1 {
                    let a00 = (1 - fx) * (1 - fy), a01 = fx * (1 - fy), a10 = (1 - fx) * fy, a11 = fx * fy
                    let p = y1i * step1 + x1 * 5
                    func tap(_ c: Int) -> Float {
                        a00 * r1.data[p + c] + a01 * r1.data[p + 5 + c] + a10 * r1.data[p + step1 + c]
                            + a11 * r1.data[p + step1 + 5 + c]
                    }
                    r2 = tap(0); r3 = tap(1); r4 = tap(2); r5 = tap(3); r6 = tap(4)
                    r4 = (r0.data[R0 + 2] + r4) * 0.5
                    r5 = (r0.data[R0 + 3] + r5) * 0.5
                    r6 = (r0.data[R0 + 4] + r6) * 0.25
                } else {
                    r2 = 0; r3 = 0
                    r4 = r0.data[R0 + 2]
                    r5 = r0.data[R0 + 3]
                    r6 = r0.data[R0 + 4] * 0.5
                }
                r2 = (r0.data[R0] - r2) * 0.5
                r3 = (r0.data[R0 + 1] - r3) * 0.5
                r2 += r4 * dy + r6 * dx
                r3 += r6 * dy + r5 * dx
                if x < BORDER || x >= width - BORDER || y < BORDER || y >= height - BORDER {
                    let scale = (x < BORDER ? border[x] : 1) * (x >= width - BORDER ? border[width - x - 1] : 1)
                        * (y < BORDER ? border[y] : 1) * (y >= height - BORDER ? border[height - y - 1] : 1)
                    r2 *= scale; r3 *= scale; r4 *= scale; r5 *= scale; r6 *= scale
                }
                let M = (y * width + x) * 5
                m.data[M] = r4 * r4 + r6 * r6
                m.data[M + 1] = (r4 + r5) * r6
                m.data[M + 2] = r5 * r5 + r6 * r6
                m.data[M + 3] = r4 * r2 + r6 * r3
                m.data[M + 4] = r6 * r2 + r5 * r3
            }
        }
    }

    /// optflowgf.cpp `LegacyFarnebackUpdateFlow_Blur`: box-blurred G and h (double running sums), the flow solve per pixel,
    /// then (all but the last iteration) the matrices re-computed from the new flow.
    func updateFlowBlur(_ r0: ImageF32, _ r1: ImageF32, _ flow: inout ImageF32, _ m: inout ImageF32,
                        blockSize: Int, updateMatrices update: Bool) {
        let width = flow.width, height = flow.height
        let mm = blockSize / 2
        let scale = 1 / Double(blockSize * blockSize)
        let base = (mm + 1) * 5
        var vsum = [Double](repeating: 0, count: (width + mm * 2 + 2) * 5)
        for x in 0..<(width * 5) { vsum[base + x] = Double(m.data[x]) * Double(mm + 2) }
        if mm > 1 {
            for y in 1..<mm {
                let r = min(y, height - 1) * width * 5
                for x in 0..<(width * 5) { vsum[base + x] += Double(m.data[r + x]) }
            }
        }
        for y in 0..<height {
            let s0 = max(y - mm - 1, 0) * width * 5, s1 = min(y + mm, height - 1) * width * 5
            for x in 0..<(width * 5) { vsum[base + x] += Double(m.data[s1 + x]) - Double(m.data[s0 + x]) }
            for x in 0..<((mm + 1) * 5) {
                vsum[base - 1 - x] = vsum[base + 4 - x]
                vsum[base + width * 5 + x] = vsum[base + width * 5 + x - 5]
            }
            var g11 = vsum[base] * Double(mm + 2)
            var g12 = vsum[base + 1] * Double(mm + 2)
            var g22 = vsum[base + 2] * Double(mm + 2)
            var h1 = vsum[base + 3] * Double(mm + 2)
            var h2 = vsum[base + 4] * Double(mm + 2)
            if mm > 1 {
                for x in 1..<mm {
                    g11 += vsum[base + x * 5]; g12 += vsum[base + x * 5 + 1]; g22 += vsum[base + x * 5 + 2]
                    h1 += vsum[base + x * 5 + 3]; h2 += vsum[base + x * 5 + 4]
                }
            }
            for x in 0..<width {
                let a = base + (x + mm) * 5, b = base + (x - mm) * 5 - 5
                g11 += vsum[a] - vsum[b]
                g12 += vsum[a + 1] - vsum[b + 1]
                g22 += vsum[a + 2] - vsum[b + 2]
                h1 += vsum[a + 3] - vsum[b + 3]
                h2 += vsum[a + 4] - vsum[b + 4]
                let g11_ = g11 * scale, g12_ = g12 * scale, g22_ = g22 * scale, h1_ = h1 * scale, h2_ = h2 * scale
                let idet = 1 / (g11_ * g22_ - g12_ * g12_ + 1e-3)
                flow.data[(y * width + x) * 2] = Float((g11_ * h2_ - g12_ * h1_) * idet)
                flow.data[(y * width + x) * 2 + 1] = Float((g22_ * h1_ - g12_ * h2_) * idet)
            }
        }
        if update { updateMatrices(r0, r1, flow, &m, 0, height) }
    }
}

nonisolated final class LegacyMotionTrack: @unchecked Sendable {
    let width: Int
    let height: Int
    private let correlator: LegacyPhaseCorrelator
    private let flow: LegacyResidualFlowTrack
    private var prev: [Float]?

    init(config: DeviceConfig.Motion) {
        width = config.size.w
        height = config.size.h
        correlator = LegacyPhaseCorrelator(width: width, height: height)
        flow = LegacyResidualFlowTrack(config: config)
    }

    /// The motion frame of a source frame: `INTER_AREA(BGR2GRAY(frame), (160, 90))`.
    // py: lab/stages/frames.py:_FrameReader._motion (gray + resize)
    func motionFrame(rgb: ImageU8) -> ImageU8 {
        Resize.area(ColorConversion.rgbToGray(rgb), width: width, height: height)
    }

    /// v26.4.11 (ARKit runs, pan from the ARKit yaw): the sample of a source frame whose image was not looked at. The
    /// time stays (it is the series' time base); `dx`, `dy`, `resid` and `foe` are NaN, which every reader maps to
    /// "no shift" (`motionSeries`, `motionCadence`, `EgoIncremental`: NaN -> 0; the FOE reads NaN as none). The next
    /// pushed gray frame would start without a previous one (dx 0).
    func skipImage(t: Double) -> MotionSample {
        prev = nil
        return MotionSample(t: t, dx: .nan, dy: .nan, resid: .nan, foe: .nan)
    }

    /// One source frame's motion step, from its 160x90 gray frame.
    // py: lab/stages/frames.py:_FrameReader._motion
    /// `flow` false (v26.4.10, ARKit runs): no LegacyFarneback / FOE; `resid` and `foe` are NaN (their only reader is the FOE
    /// walking yaw, which an ARKit run does not use; `dx` and `dy` still come from the phase correlation).
    func push(gray small: ImageU8, t: Double, flow runFlow: Bool = true) -> MotionSample {
        precondition(small.width == width && small.height == height && small.channels == 1)
        let f = small.data.map(Float.init)
        var dx: Float = 0, dy: Float = 0
        if let prev {
            let s = correlator.shift(prev, f)
            dx = Float(s.x / Double(width))
            dy = Float(s.y / Double(height))
        }
        prev = f
        guard runFlow else { return MotionSample(t: t, dx: dx, dy: dy, resid: .nan, foe: .nan) }
        let resid = flow.push(small)
        return MotionSample(t: t, dx: dx, dy: dy, resid: Float(resid), foe: Float(flow.foe))
    }
}

/// `engine.infer.egoflow.flow.LegacyResidualFlowTrack`: residual flow against the frame `lag` source frames earlier.
nonisolated final class LegacyResidualFlowTrack: @unchecked Sendable {
    let lag: Int
    let gradMin: Float
    let minTextured: Int
    let farneback: LegacyFarneback
    private var ring: [ImageU8] = []
    /// The FOE (fraction of the width) of the last push.
    private(set) var foe = Double.nan

    init(config: DeviceConfig.Motion) {
        lag = config.lagFrames
        gradMin = Float(config.gradMin)
        minTextured = config.minTextured
        farneback = LegacyFarneback(config.farneback)
    }

    // py: engine/infer/egoflow/flow.py:LegacyResidualFlowTrack.push
    func push(_ gray: ImageU8) -> Double {
        var out = Double.nan
        foe = .nan
        if ring.count >= lag {
            (out, foe) = residualAndFoe(ring[ring.count - lag], gray)
        }
        ring.append(gray)
        if ring.count > lag { ring.removeFirst() }
        return out
    }

    /// (residual flow px, FOE as a fraction of the width), NaN without texture.
    // py: engine/infer/egoflow/flow.py:residual_and_foe
    func residualAndFoe(_ prev: ImageU8, _ cur: ImageU8) -> (Double, Double) {
        let (gx, gy) = Filter.sobel3(prev)
        let tex = zip(gx, gy).map { hypotf($0, $1) > gradMin }
        if tex.reduce(0, { $0 + ($1 ? 1 : 0) }) < minTextured { return (.nan, .nan) }
        let flow = farneback.flow(prev, cur)
        let n = prev.width * prev.height
        var u: [Float] = [], v: [Float] = []
        for i in 0..<n where tex[i] { u.append(flow.data[2 * i]); v.append(flow.data[2 * i + 1]) }
        let mu = numpyMedian(u), mv = numpyMedian(v)
        let resid = Double(numpyMedian(zip(u, v).map { hypotf($0 - mu, $1 - mv) }))
        let fu = (0..<n).map { flow.data[2 * $0] }, fv = (0..<n).map { flow.data[2 * $0 + 1] }
        let fx = Foe.foeX(u: fu, v: fv, mask: tex, width: prev.width)
        return (resid, fx / Double(prev.width))
    }
}

