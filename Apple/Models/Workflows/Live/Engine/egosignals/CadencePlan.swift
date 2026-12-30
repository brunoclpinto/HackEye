//
//  CadencePlan.swift
//  HackEye
//
//  HKA26.4 26.4.4: `Cadence.windowCadence` with the per-(n, nfft, dt) work done once and the sideways spectrum computed
//  only when a branch reads it. Every arithmetic expression is the one of `spectrum` / `NP.polyfit1` / `NP.hanning` /
//  `windowCadence` (same operations, same order), so the result is bit-identical to `windowCadence`; only quantities
//  that depend on the window length alone (the sample index vector, its mean and sum of squares, the Hann window, the
//  frequency axis, the DFT table) are cached.
//

import Accelerate
import Foundation

extension Cadence {

    /// What `spectrum` recomputes per call but depends only on (n, dt).
    final class Plan: @unchecked Sendable {
        let n: Int, nfft: Int, dt: Double
        let idx: [Double], han: [Double]
        /// `NP.polyfit1`'s x-only terms: the mean of the index vector and its sum of squared deviations.
        let mx: Double, sxx: Double
        let table: DFTTable
        let freqs: [Double]

        init(n: Int, dt: Double, pad: Int = 4) {
            self.n = n
            self.dt = dt
            nfft = pad * n
            idx = (0..<n).map(Double.init)
            han = NP.hanning(n)
            let nD = Double(n)
            mx = idx.reduce(0, +) / nD
            var s = 0.0
            for i in idx.indices {
                let dx = idx[i] - mx
                s += dx * dx
            }
            sxx = s
            table = Cadence.tables.table(n: n, nfft: nfft)
            // np.fft.rfftfreq(nfft, dt) = k / (nfft * dt)
            let nf = nfft
            freqs = (0..<table.bins).map { Double($0) / (Double(nf) * dt) }
        }

        /// |rfft|^2 of the detrended, Hann-windowed `seg` (`spectrum`'s power).
        func power(_ seg: [Double]) -> [Double] {
            precondition(seg.count == n)
            var sum = 0.0
            for v in seg { sum += v }
            let my = sum / Double(n)
            var sxy = 0.0
            for i in 0..<n {
                let dx = idx[i] - mx
                sxy += dx * (seg[i] - my)
            }
            let a = sxy / sxx
            let b = my - a * mx
            var x = [Double](repeating: 0, count: n)
            for j in 0..<n { x[j] = (seg[j] - (a * idx[j] + b)) * han[j] }
            let bins = table.bins
            var re = [Double](repeating: 0, count: bins), im = re
            vDSP_mmulD(table.cosT, 1, x, 1, &re, 1, vDSP_Length(bins), 1, vDSP_Length(n))
            vDSP_mmulD(table.sinT, 1, x, 1, &im, 1, vDSP_Length(bins), 1, vDSP_Length(n))
            var power = [Double](repeating: 0, count: bins)
            for k in 0..<bins { power[k] = re[k] * re[k] + im[k] * im[k] }
            return power
        }
    }

    /// `windowCadence(seg, dt:, band:, ..., segDx:)` for a window and its sideways twin of the same length.
    static func windowCadence(_ seg: [Double], segDx: [Double], plan: Plan, band: (Double, Double), minPeakRatio: Double,
                              minStepHz: Double, harmonicRatio: Double) -> Double {
        let pad = 4
        let lobe = 2 * pad + 2
        let (lo, hi) = band
        let freqs = plan.freqs
        let power = plan.power(seg)
        guard let (k0, ratio0) = peak(freqs, power, lo: lo, hi: hi, lobe: lobe) else { return .nan }
        let f0 = refine(freqs, power, k0, lo: lo, hi: hi)
        // the sideways peak (`fx`): only the weak-peak check and the harmonic branch read it
        var fxDone = false
        var fxValue: Double?
        func fx() -> Double? {
            if !fxDone {
                fxDone = true
                let xp = plan.power(segDx)
                if let px = peak(freqs, xp, lo: 0.7, hi: 1.7, lobe: lobe), px.1 >= corroboratedRatioFrac * minPeakRatio {
                    fxValue = refine(freqs, xp, px.0, lo: 0.7, hi: 1.7)
                }
            }
            return fxValue
        }
        if ratio0 < minPeakRatio {
            guard ratio0 >= corroboratedRatioFrac * minPeakRatio, let f = fx(),
                  abs(f - f0) <= 0.15 || abs(2 * f - f0) <= 0.2 else { return .nan }
        }
        if 2 * f0 > hi { return f0 }
        var k2 = -1
        for i in freqs.indices where freqs[i] >= 2 * f0 - 0.15 && freqs[i] <= min(2 * f0 + 0.15, hi) {
            if k2 < 0 || power[i] > power[k2] { k2 = i }
        }
        if k2 < 0 { return f0 }
        let doubled = refine(freqs, power, k2, lo: lo, hi: hi)
        if f0 < minStepHz || power[k2] >= harmonicRatio * power[k0] { return doubled }
        if let f = fx(), abs(f - f0) <= 0.15 { return doubled }
        return f0
    }
}
