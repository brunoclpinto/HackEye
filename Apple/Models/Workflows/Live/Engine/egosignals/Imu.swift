//
//  Imu.swift
//  HackEye
//
//  engine/egosignals/imu.py (the parts the live front end needs; HKA26.2 S1). Rule code: Double.
//

import Foundation

public nonisolated enum Imu {

    /// `ego.imu` axes and signs (`default_imu_cfg` merged with the config).
    public struct Axes: Sendable {
        public let up: Int, right: Int, forward: Int
        public let pitchSign: Double, rollSign: Double

        public init(_ imu: JSONValue) {
            up = imu["accelUpAxis"].int ?? 0
            right = imu["accelRightAxis"].int ?? 1
            forward = imu["accelForwardAxis"].int ?? 2
            pitchSign = imu["pitchSign"].double ?? -1
            rollSign = imu["rollSign"].double ?? -1
        }
    }

    /// (times, pitch deg, roll deg) from the phone's gravity vector (no low-pass); nil without a usable `grav`.
    /// pitch + = looking up, roll + = right side down.
    // py: engine/egosignals/imu.py:gravity_angles_device
    public static func gravityAnglesDevice(gravT: [Double], grav: [[Double]], axes: Axes)
        -> (t: [Double], pitch: [Double], roll: [Double])? {
        guard gravT.count >= 2, grav.count == gravT.count else { return nil }
        var pitch = [Double](repeating: 0, count: grav.count), roll = pitch
        for (i, g) in grav.enumerated() {
            let n = max((g[0] * g[0] + g[1] * g[1] + g[2] * g[2]).squareRoot(), 1e-9)
            let up = g[axes.up] / n, right = g[axes.right] / n, fwd = g[axes.forward] / n
            pitch[i] = atan2(fwd, hypot(up, right)) * 180 / .pi * axes.pitchSign
            roll[i] = atan2(right, up) * 180 / .pi * axes.rollSign
        }
        return (gravT, pitch, roll)
    }
}

/// `np.interp(x, xp, fp)` for one x: linear inside, the end values outside (xp ascending).
public nonisolated func npInterp(_ x: Double, _ xp: [Double], _ fp: [Double]) -> Double {
    guard let first = xp.first, let last = xp.last else { return .nan }
    if x <= first { return fp[0] }
    if x >= last { return fp[fp.count - 1] }
    // binary search: xp[i] <= x < xp[i + 1]
    var lo = 0, hi = xp.count - 1
    while hi - lo > 1 {
        let mid = (lo + hi) / 2
        if xp[mid] <= x { lo = mid } else { hi = mid }
    }
    let dx = xp[hi] - xp[lo]
    if dx == 0 { return fp[lo] }
    let slope = (fp[hi] - fp[lo]) / dx
    return slope * (x - xp[lo]) + fp[lo]
}

/// `np.searchsorted(a, v)` (side "left"): the first index with a[i] >= v.
public nonisolated func npSearchSortedLeft(_ a: [Double], _ v: Double) -> Int {
    var lo = 0, hi = a.count
    while lo < hi {
        let mid = (lo + hi) / 2
        if a[mid] < v { lo = mid + 1 } else { hi = mid }
    }
    return lo
}
