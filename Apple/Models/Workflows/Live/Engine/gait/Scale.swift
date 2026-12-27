//
//  Scale.swift
//  HackEye
//
//  engine/gait/scale.py: the GPS speed scale of the step length (`GpsSpeedScale`). The gait `Scale` comes with S4.
//

import Foundation

/// The step length pulled toward what the GPS says (`ego.gps.speedScale`): k follows the ratio of the medians of
/// (GPS speed, cadence x prior step) once the samples span `speedMinS`.
// py: engine/gait/scale.py:GpsSpeedScale
public nonisolated final class GpsSpeedScale {
    let minS: Double, winS: Double, tau: Double, lo: Double, hi: Double
    public private(set) var k = 1.0
    var samples: [(Double, Double, Double)] = []
    var prevT: Double?

    public init(_ cfg: JSONValue) {
        minS = cfg["speedMinS"].double ?? 20.0
        winS = cfg["speedWindowS"].double ?? 60.0
        tau = cfg["speedTauS"].double ?? 40.0
        lo = cfg["speedMinScale"].double ?? 0.5
        hi = cfg["speedMaxScale"].double ?? 1.6
    }

    // py: engine/gait/scale.py:GpsSpeedScale.update
    public func update(t: Double, gpsSpeed: Double?, modelSpeed: Double?) -> Double {
        let dt = prevT.map { max(0.0, t - $0) } ?? 0.0
        prevT = t
        if let g = gpsSpeed, let m = modelSpeed, g > 0.3, m > 0.3 { samples.append((t, g, m)) }
        while let f = samples.first, t - f.0 > winS { samples.removeFirst() }
        if samples.count >= 10, samples[samples.count - 1].0 - samples[0].0 >= minS {
            var target = NP.median(samples.map(\.1)) / NP.median(samples.map(\.2))
            target = min(hi, max(lo, target))
            k += tau > 0 ? (1.0 - exp(-dt / tau)) * (target - k) : target - k
        }
        return k
    }
}
