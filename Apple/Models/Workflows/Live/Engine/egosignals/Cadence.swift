//
//  Cadence.swift
//  HackEye
//
//  engine/egosignals/cadence.py: the step rate from the vertical bob (stride aware) and the standing-still flag from
//  the residual flow. The spectrum is numpy's `rfft` of the zero-padded window, as a real DFT (Accelerate matrix
//  products, cached per window length), which agrees with numpy's FFT to ~1e-13.
//

import Accelerate
import Foundation

public nonisolated enum Cadence {

    /// A stride peak in dx corroborates a weaker dy peak at this fraction of the ratio.
    public static let corroboratedRatioFrac = 0.7

    /// cos / sin tables of an `n`-sample window zero-padded to `nfft`: rows = rfft bins (nfft / 2 + 1), cols = n.
    final class DFTTable: @unchecked Sendable {
        let n: Int, bins: Int
        let cosT: [Double], sinT: [Double]
        init(n: Int, nfft: Int) {
            self.n = n
            bins = nfft / 2 + 1
            var c = [Double](repeating: 0, count: bins * n), s = c
            for k in 0..<bins {
                for j in 0..<n {
                    // exact integer phase, reduced modulo nfft before the angle (as an FFT's twiddles)
                    let ph = (k * j) % nfft
                    let a = -2.0 * Double.pi * Double(ph) / Double(nfft)
                    c[k * n + j] = cos(a)
                    s[k * n + j] = sin(a)
                }
            }
            cosT = c
            sinT = s
        }
    }


    /// Per-run memo of `windowCadence` results, keyed by the exact inputs of a window (the bit patterns of the
    /// samples, `dt`, the band and every parameter): a hit returns what a recompute would, bit for bit. Two
    /// generations bound it (at most `2 * generationSize` windows); owned by one live run, never global.
    public final class WindowCache: @unchecked Sendable {
        private struct Entry { let key: [UInt64]; let value: Double }
        private var cur: [Int: [Entry]] = [:], prev: [Int: [Entry]] = [:]
        private var curCount = 0
        private let generationSize: Int
        private let lock = NSLock()
        public private(set) var hits = 0, misses = 0

        public init(generationSize: Int = 768) { self.generationSize = generationSize }

        public var hitRate: Double { hits + misses == 0 ? 0 : Double(hits) / Double(hits + misses) }

        static func key(_ seg: ArraySlice<Double>, dt: Double, band: (Double, Double), minPeakRatio: Double,
                        segDx: ArraySlice<Double>?, minStepHz: Double, harmonicRatio: Double) -> [UInt64] {
            var k = [UInt64]()
            k.reserveCapacity(10 + seg.count + (segDx?.count ?? 0))
            k.append(UInt64(seg.count))
            k.append(segDx.map { UInt64($0.count) } ?? UInt64.max)
            for v in [dt, band.0, band.1, minPeakRatio, minStepHz, harmonicRatio] { k.append(v.bitPattern) }
            for v in seg { k.append(v.bitPattern) }
            if let segDx { for v in segDx { k.append(v.bitPattern) } }
            return k
        }

        func value(for key: [UInt64], compute: () -> Double) -> Double {
            var h = Hasher()
            for w in key { h.combine(w) }
            let hash = h.finalize()
            lock.lock()
            if let e = cur[hash]?.first(where: { $0.key == key }) { hits += 1; lock.unlock(); return e.value }
            if let e = prev[hash]?.first(where: { $0.key == key }) {
                hits += 1
                insert(Entry(key: key, value: e.value), hash)
                lock.unlock()
                return e.value
            }
            misses += 1
            lock.unlock()
            let v = compute()
            lock.lock()
            insert(Entry(key: key, value: v), hash)
            lock.unlock()
            return v
        }

        private func insert(_ e: Entry, _ hash: Int) {
            if cur[hash]?.contains(where: { $0.key == e.key }) == true { return }
            if curCount >= generationSize { prev = cur; cur = [:]; curCount = 0 }
            cur[hash, default: []].append(e)
            curCount += 1
        }
    }

    static let tables = TableCache()

    final class TableCache: @unchecked Sendable {
        private var map: [Int: DFTTable] = [:]
        private let lock = NSLock()
        func table(n: Int, nfft: Int) -> DFTTable {
            lock.lock(); defer { lock.unlock() }
            let key = n << 20 | nfft
            if let t = map[key] { return t }
            let t = DFTTable(n: n, nfft: nfft)
            map[key] = t
            return t
        }
    }

    /// (rfftfreq, |rfft|^2) of a detrended, Hann-windowed window, zero-padded `pad` times.
    // py: engine/egosignals/cadence.py:spectrum
    public static func spectrum(_ seg: ArraySlice<Double>, dt: Double, pad: Int = 4) -> (freqs: [Double], power: [Double]) {
        let n = seg.count
        let idx = (0..<n).map(Double.init)
        let fit = NP.polyfit1(idx, Array(seg))
        let han = NP.hanning(n)
        var x = [Double](repeating: 0, count: n)
        for j in 0..<n { x[j] = (seg[seg.startIndex + j] - (fit.a * idx[j] + fit.b)) * han[j] }
        let nfft = pad * n
        let t = tables.table(n: n, nfft: nfft)
        var re = [Double](repeating: 0, count: t.bins), im = re
        vDSP_mmulD(t.cosT, 1, x, 1, &re, 1, vDSP_Length(t.bins), 1, vDSP_Length(n))
        vDSP_mmulD(t.sinT, 1, x, 1, &im, 1, vDSP_Length(t.bins), 1, vDSP_Length(n))
        var power = [Double](repeating: 0, count: t.bins)
        for k in 0..<t.bins { power[k] = re[k] * re[k] + im[k] * im[k] }
        // np.fft.rfftfreq(nfft, dt) = k / (nfft * dt)
        let freqs = (0..<t.bins).map { Double($0) / (Double(nfft) * dt) }
        return (freqs, power)
    }

    /// Parabolic interpolation around bin k (rejected when it moves more than a bin or leaves [lo, hi]).
    // py: engine/egosignals/cadence.py:refine
    public static func refine(_ freqs: [Double], _ power: [Double], _ k: Int, lo: Double? = nil, hi: Double? = nil) -> Double {
        var f = freqs[k]
        if k > 0, k < power.count - 1 {
            let a = power[k - 1], b = power[k], c = power[k + 1]
            let denom = a - 2 * b + c
            if denom < 0 {
                let df = freqs[1] - freqs[0]
                let shift = 0.5 * (a - c) / denom * df
                let cand = f + shift
                let inside = (lo == nil || cand >= lo! - df) && (hi == nil || cand <= hi! + df)
                if abs(shift) <= df && inside { f = cand }
            }
        }
        return f
    }

    /// (bin, ratio) of the strongest peak in [lo, hi]: peak over the RMS of the rest (lobe and drift excluded).
    // py: engine/egosignals/cadence.py:peak
    public static func peak(_ freqs: [Double], _ power: [Double], lo: Double, hi: Double, lobe: Int) -> (Int, Double)? {
        var k = -1
        for i in freqs.indices where freqs[i] >= lo && freqs[i] <= hi {
            if k < 0 || power[i] > power[k] { k = i }
        }
        guard k >= 0 else { return nil }
        var rest = [Double]()
        for i in freqs.indices where freqs[i] >= 0.25 && !(i >= max(0, k - lobe) && i < k + lobe + 1) {
            rest.append(power[i])
        }
        if rest.count < 4 { return nil }
        let m = NP.mean(rest)
        if m <= 0 { return nil }
        return (k, (power[k] / m).squareRoot())
    }

    /// The step cadence of one uniformly sampled window, or NaN without a clear peak (stride aware).
    // py: engine/egosignals/cadence.py:window_cadence
    public static func windowCadence(_ seg: ArraySlice<Double>, dt: Double, band: (Double, Double), minPeakRatio: Double,
                                     segDx: ArraySlice<Double>?, minStepHz: Double = 1.4,
                                     harmonicRatio: Double = 0.25, cache: WindowCache? = nil) -> Double {
        if let cache {
            let key = WindowCache.key(seg, dt: dt, band: band, minPeakRatio: minPeakRatio, segDx: segDx,
                                      minStepHz: minStepHz, harmonicRatio: harmonicRatio)
            return cache.value(for: key) {
                windowCadence(seg, dt: dt, band: band, minPeakRatio: minPeakRatio, segDx: segDx,
                              minStepHz: minStepHz, harmonicRatio: harmonicRatio)
            }
        }
        let pad = 4
        let lobe = 2 * pad + 2
        let (lo, hi) = band
        let (freqs, power) = spectrum(seg, dt: dt, pad: pad)
        guard let (k0, ratio0) = peak(freqs, power, lo: lo, hi: hi, lobe: lobe) else { return .nan }
        let f0 = refine(freqs, power, k0, lo: lo, hi: hi)
        var fx: Double?
        if let sdx = segDx, sdx.count == seg.count {
            let (xf, xp) = spectrum(sdx, dt: dt, pad: pad)
            if let px = peak(xf, xp, lo: 0.7, hi: 1.7, lobe: lobe), px.1 >= corroboratedRatioFrac * minPeakRatio {
                fx = refine(xf, xp, px.0, lo: 0.7, hi: 1.7)
            }
        }
        if ratio0 < minPeakRatio {
            let weakOK = fx != nil && ratio0 >= corroboratedRatioFrac * minPeakRatio
                && (abs(fx! - f0) <= 0.15 || abs(2 * fx! - f0) <= 0.2)
            if !weakOK { return .nan }
        }
        if 2 * f0 > hi { return f0 }
        var k2 = -1
        for i in freqs.indices where freqs[i] >= 2 * f0 - 0.15 && freqs[i] <= min(2 * f0 + 0.15, hi) {
            if k2 < 0 || power[i] > power[k2] { k2 = i }
        }
        if k2 < 0 { return f0 }
        let doubled = refine(freqs, power, k2, lo: lo, hi: hi)
        if f0 < minStepHz || power[k2] >= harmonicRatio * power[k0] { return doubled }
        if let fx, abs(fx - f0) <= 0.15 { return doubled }
        return f0
    }

    /// Per-sample step cadence (Hz, NaN while unknown); causal over (t - window, t], held one window.
    // py: engine/egosignals/cadence.py:estimate_cadence
    public static func estimateCadence(_ t: [Double], _ dy: [Double], windowS: Double, bandHz: [Double],
                                       minPeakRatio: Double, dx: [Double]? = nil, minStepHz: Double = 1.4,
                                       harmonicRatio: Double = 0.25, cache: WindowCache? = nil,
                                       dtOverride: Double? = nil) -> [Double] {
        var out = [Double](repeating: .nan, count: t.count)
        if t.count < 8 { return out }
        // `dtOverride` (v26.4.4): the incremental series fix the sample step at setup (the median of the grid's diffs
        // moves in the last bits as a run grows); the test reference passes the same value
        let dt = dtOverride ?? NP.median(NP.diff(t))
        guard dt > 0 else { return out }
        let tu = NP.arange(t[0], t[t.count - 1] + 1e-9, dt)
        let yu = NP.interp(tu, t, dy)
        let xu = dx.map { NP.interp(tu, t, $0) }
        let win = max(8, pyRound(windowS / dt))
        let minN = max(8, Int(0.6 * Double(win)))
        let stride = max(1, pyRound(0.1 / dt))
        let band = (bandHz[0], bandHz[1])
        var estT: [Double] = [], estF: [Double] = []
        var j = minN - 1
        while j < tu.count {
            let lo = max(0, j - win + 1)
            estT.append(tu[j])
            estF.append(windowCadence(yu[lo...j], dt: dt, band: band, minPeakRatio: minPeakRatio,
                                      segDx: xu?[lo...j], minStepHz: minStepHz, harmonicRatio: harmonicRatio,
                                      cache: cache))
            j += stride
        }
        if estT.isEmpty { return out }
        for i in t.indices {
            let k = NP.searchRight(estT, t[i] + 1e-9) - 1
            if k >= 0 { out[i] = estF[k] }
        }
        return holdLast(t, out, holdS: windowS)
    }

    /// Forward-fill NaN for up to `holdS` after the last valid value.
    // py: engine/egosignals/cadence.py:hold_last
    public static func holdLast(_ t: [Double], _ series: [Double], holdS: Double) -> [Double] {
        var out = series
        var last = Double.nan, lastT = -Double.infinity
        for i in t.indices {
            if !series[i].isNaN {
                last = series[i]
                lastT = t[i]
            } else if t[i] - lastT <= holdS {
                out[i] = last
            }
        }
        return out
    }

    /// Per-sample "standing still" from the causal median of the residual flow (enter / leave hysteresis).
    // py: engine/egosignals/cadence.py:estimate_stationary
    public static func estimateStationary(_ t: [Double], _ resid: [Double], cfg: JSONValue) -> [Bool] {
        var out = [Bool](repeating: false, count: t.count)
        if t.count < 2 { return out }
        let dt = NP.median(NP.diff(t))
        guard dt > 0 else { return out }
        let n = max(3, pyRound((cfg["medianSeconds"].double ?? 1.0) / dt))
        let enterPx = cfg["enterPx"].double ?? 0.8, leavePx = cfg["leavePx"].double ?? 1.0
        let enterS = cfg["enterSeconds"].double ?? 1.5, leaveS = cfg["leaveSeconds"].double ?? 1.0
        var state = false
        var since: Double?
        for i in t.indices {
            let w = resid[max(0, i - n + 1)...i].filter { !$0.isNaN }
            let m = Double(w.count) >= 0.5 * Double(n) ? NP.median(w) : .nan
            if !state {
                if m < enterPx {
                    since = since ?? t[i]
                    if t[i] - since! >= enterS - 1e-9 { state = true; since = nil }
                } else {
                    since = nil
                }
            } else {
                if m.isNaN || m >= leavePx {
                    since = since ?? t[i]
                    if t[i] - since! >= leaveS - 1e-9 { state = false; since = nil }
                } else {
                    since = nil
                }
            }
            out[i] = state
        }
        return out
    }
}
