//
//  Farneback.swift
//  HackEye
//
//  `cv2.calcOpticalFlowFarneback(prev, next, None, pyrScale, levels, winsize, iterations, polyN, polySigma, 0)`,
//  ported from OpenCV 4.x video/src/optflowgf.cpp (the CPU path with the box-blur update, flags 0), float as in
//  OpenCV; checked against cv2 4.14 (S1FrontEndTests).
//  Used by the motion track's residual flow and focus of expansion (HKA26.2 S1).
//

import Accelerate
import Foundation

public nonisolated struct Farneback: Sendable {
    public let pyrScale: Double
    public let levels: Int
    public let winsize: Int
    public let iterations: Int
    public let polyN: Int
    public let polySigma: Double
    /// v26.4.12: the polynomial-expansion kernels, set up once (they depend on `polyN` / `polySigma` only).
    private let gauss: Gaussian

    typealias Gaussian = (g: [Float], xg: [Float], xxg: [Float], ig11: Double, ig03: Double, ig33: Double, ig55: Double)

    public init(pyrScale: Double, levels: Int, winsize: Int, iterations: Int, polyN: Int, polySigma: Double) {
        self.pyrScale = pyrScale; self.levels = levels; self.winsize = winsize
        self.iterations = iterations; self.polyN = polyN; self.polySigma = polySigma
        gauss = Self.prepareGaussian(polyN: polyN, polySigma: polySigma)
    }

    public init(_ c: DeviceConfig.Farneback) {
        precondition(c.flags == 0, "only flags 0 (box blur, no initial flow) is ported")
        self.init(pyrScale: c.pyrScale, levels: c.levels, winsize: c.winsize, iterations: c.iterations,
                  polyN: c.polyN, polySigma: c.polySigma)
    }

    /// Dense flow of `next` against `prev` (8-bit single-channel, same size): interleaved (u, v) per pixel.
    // py: cv2.calcOpticalFlowFarneback (optflowgf.cpp FarnebackOpticalFlowImpl::calc)
    public func flow(_ prev: ImageU8, _ next: ImageU8) -> ImageF32 {
        precondition(prev.width == next.width && prev.height == next.height && prev.channels == 1)
        return flow(expand(prev), expand(next), width: prev.width, height: prev.height)
    }

    /// Number of pyramid levels above the full-size one for a frame of this size.
    private func levelCount(width: Int, height: Int) -> Int {
        let minSize = 32.0
        var nLevels = 0
        var scale = 1.0
        while nLevels < levels {
            scale *= pyrScale
            if Double(width) * scale < minSize || Double(height) * scale < minSize { break }
            nLevels += 1
        }
        return nLevels
    }

    /// v26.4.12: one frame's part of the flow: its polynomial expansion at every pyramid level, coarsest first (the
    /// order `flow` consumes them). It depends on the frame alone, so a frame's expansion is computed once and used as
    /// `next` and again `lag` frames later as `prev`.
    public func expand(_ img: ImageU8) -> [ImageF32] {
        let nLevels = levelCount(width: img.width, height: img.height)
        let f = ImageF32(img)
        return stride(from: nLevels, through: 0, by: -1).map { k in
            var s = 1.0
            for _ in 0..<k { s *= pyrScale }
            let sigma = (1 / s - 1) * 0.5
            let smooth = max(cvRound(sigma * 5) | 1, 3)
            let w = cvRound(Double(img.width) * s), h = cvRound(Double(img.height) * s)
            let blurred = Filter.gaussianBlur(f, ksize: smooth, sigma: sigma)
            return polyExp(Resize.linear(blurred, width: w, height: h))
        }
    }

    /// The flow from the two frames' expansions (`expand`), as `flow(_:_:)` of the frames they came from.
    public func flow(_ e0: [ImageF32], _ e1: [ImageF32], width: Int, height: Int) -> ImageF32 {
        let nLevels = levelCount(width: width, height: height)
        precondition(e0.count == nLevels + 1 && e1.count == nLevels + 1)
        var prevFlow: ImageF32?
        var flow = ImageF32(width: 1, height: 1, channels: 2)
        for (li, k) in stride(from: nLevels, through: 0, by: -1).enumerated() {
            var s = 1.0
            for _ in 0..<k { s *= pyrScale }
            let w = cvRound(Double(width) * s), h = cvRound(Double(height) * s)
            if let pf = prevFlow {
                flow = Resize.linear(pf, width: w, height: h)
                let f = Float(1 / pyrScale)
                flow.data = vDSP.multiply(f, flow.data)
            } else {
                flow = ImageF32(width: w, height: h, channels: 2)
            }
            let r = [e0[li], e1[li]]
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

    /// optflowgf.cpp `FarnebackPrepareGaussian`: the 1-D kernels g, x g, x^2 g and four entries of the inverse
    /// 6x6 moment matrix.
    func prepareGaussian() -> Gaussian { gauss }

    static func prepareGaussian(polyN: Int, polySigma: Double) -> Gaussian {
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
        let inv = invert(G)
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

    /// optflowgf.cpp `FarnebackPolyExp`: per pixel the 5 coefficients (r2..r6; r1 is not stored) of the local
    /// quadratic fit, vertical pass in float, horizontal pass in double, replicated borders.
    func polyExp(_ src: ImageF32) -> ImageF32 {
        let n = polyN
        let (g, xg, xxg, ig11, ig03, ig33, ig55) = gauss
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

    /// optflowgf.cpp `FarnebackUpdateMatrices` for rows `y0..<y1`.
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

    /// optflowgf.cpp `FarnebackUpdateFlow_Blur`: box-blurred G and h (double running sums), the flow solve per pixel,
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
