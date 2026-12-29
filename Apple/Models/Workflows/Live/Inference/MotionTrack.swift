//
//  MotionTrack.swift
//  HackEye
//
//  The per-source-frame ego-motion track of the Lab's inference pass (HKA26.2 S1): every source frame is turned into
//  a 160x90 gray frame; the phase correlation with the previous one gives (dx, dy) and the dense flow against the
//  frame `lagFrames` earlier gives the residual flow and the focus of expansion.
//

import Foundation

/// One row of the motion track (`motion.npz`: t, dx, dy, resid, foe).
public nonisolated struct MotionSample: Sendable, Equatable {
    public let t: Double
    /// Shift as a fraction of the frame width / height (float32 in the Lab).
    public let dx: Float
    public let dy: Float
    /// Residual flow in px of the motion frame, NaN = no verdict.
    public let resid: Float
    /// Horizontal focus of expansion, fraction of the width, NaN = none.
    public let foe: Float
}

public nonisolated final class MotionTrack: @unchecked Sendable {
    public let width: Int
    public let height: Int
    private let correlator: PhaseCorrelator
    private let flow: ResidualFlowTrack
    private var prev: [Float]?

    public init(config: DeviceConfig.Motion) {
        width = config.size.w
        height = config.size.h
        correlator = PhaseCorrelator(width: width, height: height)
        flow = ResidualFlowTrack(config: config)
    }

    /// The motion frame of a source frame: `INTER_AREA(BGR2GRAY(frame), (160, 90))`.
    // py: lab/stages/frames.py:_FrameReader._motion (gray + resize)
    public func motionFrame(rgb: ImageU8) -> ImageU8 {
        Resize.area(ColorConversion.rgbToGray(rgb), width: width, height: height)
    }

    /// One source frame's motion step, from its 160x90 gray frame.
    // py: lab/stages/frames.py:_FrameReader._motion
    public func push(gray small: ImageU8, t: Double) -> MotionSample {
        precondition(small.width == width && small.height == height && small.channels == 1)
        let f = small.data.map(Float.init)
        var dx: Float = 0, dy: Float = 0
        if let prev {
            let s = correlator.shift(prev, f)
            dx = Float(s.x / Double(width))
            dy = Float(s.y / Double(height))
        }
        prev = f
        let resid = flow.push(small)
        return MotionSample(t: t, dx: dx, dy: dy, resid: Float(resid), foe: Float(flow.foe))
    }
}

/// `engine.infer.egoflow.flow.ResidualFlowTrack`: residual flow against the frame `lag` source frames earlier.
public nonisolated final class ResidualFlowTrack: @unchecked Sendable {
    public let lag: Int
    public let gradMin: Float
    public let minTextured: Int
    public let farneback: Farneback
    private var ring: [ImageU8] = []
    /// The FOE (fraction of the width) of the last push.
    public private(set) var foe = Double.nan

    public init(config: DeviceConfig.Motion) {
        lag = config.lagFrames
        gradMin = Float(config.gradMin)
        minTextured = config.minTextured
        farneback = Farneback(config.farneback)
    }

    // py: engine/infer/egoflow/flow.py:ResidualFlowTrack.push
    public func push(_ gray: ImageU8) -> Double {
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
    public func residualAndFoe(_ prev: ImageU8, _ cur: ImageU8) -> (Double, Double) {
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

/// `np.median` of a float32 array: the middle value, or the float32 mean of the two middle values.
nonisolated func numpyMedian(_ a: [Float]) -> Float {
    if a.isEmpty { return .nan }
    // no NaN: selection gives the same bits as the sort; with NaN keep the sort (its order is not a total one)
    if !a.contains(where: \.isNaN) { return OrderStatistics.medianNoNaN(a) }
    let s = a.sorted()
    let m = s.count / 2
    return s.count % 2 == 1 ? s[m] : (s[m - 1] + s[m]) / 2
}
