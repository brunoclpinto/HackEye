//
//  Foe.swift
//  HackEye
//
//  engine/core/foe.py: the horizontal focus of expansion of a dense flow field (HKA26.2 S1).
//

import Foundation

public nonisolated enum Foe {
    /// px of the 160 x 90 motion frame: a smaller flow has no usable direction.
    public static let minFlow: Float = 0.15
    /// px: the weight of a line is its flow magnitude up to this.
    public static let magCap = 3.0
    /// textured pixels with a usable flow needed for a verdict.
    public static let minPixels = 200

    /// Horizontal FOE position (px, pixel centres at +0.5) of the flow (u, v) over `mask`: the point nearest to the
    /// lines through every qualifying pixel along its flow (weighted least squares); NaN when too few pixels or the
    /// lines are nearly parallel.
    // py: engine/core/foe.py:foe_x
    public static func foeX(u: [Float], v: [Float], mask: [Bool], width: Int, minPixels: Int = Foe.minPixels) -> Double {
        var a11 = 0.0, a12 = 0.0, a22 = 0.0, b1 = 0.0, b2 = 0.0
        var count = 0
        for i in 0..<u.count {
            let n = hypotf(u[i], v[i])
            guard mask[i], n > minFlow else { continue }
            count += 1
            let x = Double(i % width) + 0.5, y = Double(i / width) + 0.5
            let uu = Double(u[i]), vv = Double(v[i]), nn = Double(n)
            let nx = -vv / nn, ny = uu / nn
            let wt = min(nn, magCap)
            let w2 = wt * wt
            a11 += w2 * nx * nx
            a12 += w2 * nx * ny
            a22 += w2 * ny * ny
            let c = w2 * (nx * x + ny * y)
            b1 += c * nx
            b2 += c * ny
        }
        if count < minPixels { return .nan }
        let det = a11 * a22 - a12 * a12
        if det <= 1e-9 * max(a11 * a22, 1e-12) { return .nan }
        return (a22 * b1 - a12 * b2) / det
    }
}
