//
//  PhaseCorrelate.swift
//  HackEye
//
//  `cv2.phaseCorrelate(prev, cur, window)` and `cv2.createHanningWindow` (OpenCV imgproc phasecorr.cpp), for the
//  motion track's per-source-frame shift (HKA26.2 S1). The 2-D DFT is computed in double with Accelerate matrix
//  products (the 160 x 90 motion frame: 90 is not a length vDSP's FFT supports).
//

import Accelerate
import Foundation

public nonisolated final class PhaseCorrelator: @unchecked Sendable {
    public let width: Int
    public let height: Int
    /// `createHanningWindow((width, height), CV_32F)`.
    public let window: [Float]
    // DFT matrices: cos / sin of 2 pi k n / N, symmetric.
    private let cw: [Double], sw: [Double], ch: [Double], sh: [Double]

    public init(width: Int, height: Int) {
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
    public static func hanningWindow(width: Int, height: Int) -> [Float] {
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
    public func shift(_ a: [Float], _ b: [Float]) -> (x: Double, y: Double) {
        shift(spectrum(a), spectrum(b))
    }

    /// v26.4.12: the forward DFT of a windowed frame (real and imaginary parts), the part of `shift` that depends on one
    /// frame only: a frame is transformed once and reused as the next pair's `a`.
    public struct Spectrum: Sendable {
        let re: [Double], im: [Double]
    }

    public func spectrum(_ a: [Float]) -> Spectrum {
        let n = width * height
        precondition(a.count == n)
        // Window multiply in float, as OpenCV.
        let wa = (0..<n).map { Double(a[$0] * window[$0]) }
        let (r, i) = forward(wa)
        return Spectrum(re: r, im: i)
    }

    /// `shift` from the two frames' spectra (bit-identical to `shift(a, b)` of the frames they came from).
    public func shift(_ sa: Spectrum, _ sb: Spectrum) -> (x: Double, y: Double) {
        let n = width * height
        let (ar, ai) = (sa.re, sa.im), (br, bi) = (sb.re, sb.im)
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
        let r1 = mul(x, h, w, cw, w)
        let i1 = vDSP.negative(mul(x, h, w, sw, w))
        // Column transform: (C_H - i S_H)(R + i I) = C_H R + S_H I + i (C_H I - S_H R)
        let a = mul(ch, h, h, r1, w), b = mul(sh, h, h, i1, w)
        let c = mul(ch, h, h, i1, w), d = mul(sh, h, h, r1, w)
        return (add(a, b), sub(c, d))
    }

    /// Real part of the unscaled inverse 2-D DFT (F = C + iS), as `cv::idft` with a real output.
    private func inverseReal(_ xr: [Double], _ xi: [Double]) -> [Double] {
        let w = width, h = height
        // Columns: (C_H + i S_H)(xr + i xi) = C_H xr - S_H xi + i (C_H xi + S_H xr)
        let a = mul(ch, h, h, xr, w), b = mul(sh, h, h, xi, w)
        let c = mul(ch, h, h, xi, w), d = mul(sh, h, h, xr, w)
        let yr = sub(a, b), yi = add(c, d)
        // Rows, real part only: yr C_W - yi S_W
        let e = mul(yr, h, w, cw, w), f = mul(yi, h, w, sw, w)
        return sub(e, f)
    }

    /// Elementwise a + b / a - b (exact, the same IEEE operation as the scalar loop).
    private func add(_ a: [Double], _ b: [Double]) -> [Double] { vDSP.add(a, b) }
    private func sub(_ a: [Double], _ b: [Double]) -> [Double] { vDSP.subtract(a, b) }

    /// (m x k) * (k x n), row-major.
    private func mul(_ a: [Double], _ m: Int, _ k: Int, _ b: [Double], _ n: Int) -> [Double] {
        var out = [Double](repeating: 0, count: m * n)
        vDSP_mmulD(a, 1, b, 1, &out, 1, vDSP_Length(m), vDSP_Length(n), vDSP_Length(k))
        return out
    }
}
