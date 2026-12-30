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
    /// v26.4.12: the previous frame's forward DFT (the phase correlation's `a`), reset wherever the previous frame is.
    private var prev: PhaseCorrelator.Spectrum?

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

    /// v26.4.11 (ARKit runs, pan from the ARKit yaw): the sample of a source frame whose image was not looked at. The
    /// time stays (it is the series' time base); `dx`, `dy`, `resid` and `foe` are NaN, which every reader maps to
    /// "no shift" (`motionSeries`, `motionCadence`, `EgoIncremental`: NaN -> 0; the FOE reads NaN as none). The next
    /// pushed gray frame would start without a previous one (dx 0).
    public func skipImage(t: Double) -> MotionSample {
        prev = nil  // and with it the cached spectrum
        return MotionSample(t: t, dx: .nan, dy: .nan, resid: .nan, foe: .nan)
    }

    /// v26.4.12 (motion backpressure): the sample of a frame whose image work was dropped. Unlike `skipImage` the previous
    /// frame (and its cached spectrum) stays, so the next pushed frame's shift spans the dropped one.
    public func skippedSample(t: Double) -> MotionSample {
        MotionSample(t: t, dx: .nan, dy: .nan, resid: .nan, foe: .nan)
    }

    /// One source frame's motion step, from its 160x90 gray frame.
    // py: lab/stages/frames.py:_FrameReader._motion
    /// `flow` false (v26.4.10, ARKit runs): no Farneback / FOE; `resid` and `foe` are NaN (their only reader is the FOE
    /// walking yaw, which an ARKit run does not use; `dx` and `dy` still come from the phase correlation).
    public func push(gray small: ImageU8, t: Double, flow runFlow: Bool = true) -> MotionSample {
        precondition(small.width == width && small.height == height && small.channels == 1)
        let f = small.data.map(Float.init)
        var dx: Float = 0, dy: Float = 0
        let spec = correlator.spectrum(f)  // this frame's transform, kept for the next pair
        if let prev {
            let s = correlator.shift(prev, spec)
            dx = Float(s.x / Double(width))
            dy = Float(s.y / Double(height))
        }
        prev = spec
        guard runFlow else { return MotionSample(t: t, dx: dx, dy: dy, resid: .nan, foe: .nan) }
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
    /// v26.4.12: the last `lag` frames with their (lazily computed) Farneback expansions. A frame is `cur` once, then
    /// `prev` `lag` pushes later; its expansion is computed the first time a flow needs it and kept until it leaves.
    /// Like the frames before it, the ring is not reset by `MotionTrack.skipImage` (a new run makes a new track).
    private final class Entry {
        let gray: ImageU8
        var expansion: [ImageF32]?
        init(_ g: ImageU8) { gray = g }
    }
    private var ring: [Entry] = []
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
            let p = ring[ring.count - lag]
            let c = Entry(gray)
            (out, foe) = residualAndFoe(p.gray, gray) {
                let e0 = p.expansion ?? farneback.expand(p.gray)
                p.expansion = e0
                let e1 = farneback.expand(gray)
                c.expansion = e1
                return farneback.flow(e0, e1, width: gray.width, height: gray.height)
            }
            ring.append(c)
        } else {
            ring.append(Entry(gray))
        }
        if ring.count > lag { ring.removeFirst() }
        return out
    }

    /// (residual flow px, FOE as a fraction of the width), NaN without texture.
    // py: engine/infer/egoflow/flow.py:residual_and_foe
    public func residualAndFoe(_ prev: ImageU8, _ cur: ImageU8) -> (Double, Double) {
        residualAndFoe(prev, cur) { farneback.flow(prev, cur) }
    }

    private func residualAndFoe(_ prev: ImageU8, _ cur: ImageU8, flowOf: () -> ImageF32) -> (Double, Double) {
        let (gx, gy) = Filter.sobel3(prev)
        let tex = zip(gx, gy).map { hypotf($0, $1) > gradMin }
        if tex.reduce(0, { $0 + ($1 ? 1 : 0) }) < minTextured { return (.nan, .nan) }
        let flow = flowOf()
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
