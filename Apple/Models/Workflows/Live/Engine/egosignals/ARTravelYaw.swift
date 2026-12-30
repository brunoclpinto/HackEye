//
//  ARTravelYaw.swift
//  HackEye
//
//  HKA26.4 26.4.10: the walking direction from the ARKit pose (the Lab's `ARTravelYaw`, `ego.walkingFrame` "arkit").
//
//  psi_w = the walking axis relative to the camera axis, degrees, + = the walking axis is to the RIGHT of where the
//  camera looks (the convention of the FOE / GPS estimators; an item at camera bearing b is at b - psi_w from the walking
//  axis). The travel bearing of the horizontal chord of the last `chordS` seconds minus the camera yaw at the chord's
//  middle (both clockwise, the heading sense).
//
//  Causal, per frame (`update(t:cut:)`): an observation needs >= `minTravelM` of travel along the chord and a yaw change
//  < `maxTurnDeg` over it; the estimate is the circular median of the observations of the last `windowS` when there are
//  >= `minObs`, clamped to +-`clampDeg`, held `holdS` after the last estimate; before that / after the hold `update`
//  returns nil (psi_w 0, source "none").
//

import Foundation

public nonisolated final class ARTravelYaw {
    // py: engine/egosignals/arwalk.py:DEFAULTS
    static let defaults: [String: Double] = [
        "chordS": 2.0, "minTravelM": 1.0, "maxTurnDeg": 25.0, "windowS": 20.0, "minObs": 10, "clampDeg": 25.0, "holdS": 10.0,
    ]

    let chordS, minTravelM, maxTurnDeg, windowS, clampDeg, holdS: Double
    let minObs: Int
    /// The poses: the estimator's own track (fed from `source`), or the run's shared live track.
    private let ownTrack: ARPoseTrack
    private var source: Sensors?
    /// The phone: the run's own ARKit pose track (its poses arrive with the frames), read instead of a recording.
    public var shared: ARPoseTrack?
    private var obs: [(t: Double, psi: Double)] = []
    private var head = 0
    public private(set) var nObs = 0
    public private(set) var est: [Double] = []
    private var tSeen = -Double.infinity
    private var lastEst: (t: Double, psi: Double)?

    // py: engine/egosignals/arwalk.py:ARTravelYaw.__init__
    public init(_ cfg: JSONValue = .null) {
        func d(_ k: String) -> Double { cfg[k].double ?? Self.defaults[k]! }
        chordS = d("chordS"); minTravelM = d("minTravelM"); maxTurnDeg = d("maxTurnDeg"); windowS = d("windowS")
        clampDeg = d("clampDeg"); holdS = d("holdS")
        minObs = cfg["minObs"].int ?? Int(Self.defaults["minObs"]!)
        ownTrack = ARPoseTrack()
        ownTrack.keepS = chordS + 3.0
    }

    /// The recording's ARKit arrays (`arpose_t` / `arpose` / `arpose_tracking`); none / empty = never available (from the
    /// sensors alone).
    // py: engine/egosignals/arwalk.py:ARTravelYaw.set_source
    public func setSource(_ sens: Sensors?) {
        if let s = sens, s.count("arpose_t") > 0, s.count("arpose") > 0 { source = s } else { source = nil }
    }

    public var hasSource: Bool { source != nil }
    public var available: Bool { source != nil || shared != nil }

    private var track: ARPoseTrack { source == nil ? (shared ?? ownTrack) : ownTrack }

    // py: engine/egosignals/arwalk.py:_wrap
    @inline(__always) static func wrap(_ d: Double) -> Double { pyMod(d + 180.0, 360.0) - 180.0 }

    // py: engine/egosignals/arwalk.py:ARTravelYaw._observe
    private func observe(_ t: Double) -> Double? {
        let tr = track
        guard let now = tr.sample(at: t), let a = tr.sample(at: t - chordS), let mid = tr.sample(at: t - chordS / 2.0),
              now.seg == a.seg, a.seg == mid.seg else { return nil }
        if now.t - a.t < 0.75 * chordS { return nil }
        let dx = now.x - a.x, dz = now.z - a.z
        if hypot(dx, dz) < minTravelM || abs(now.yaw - a.yaw) > maxTurnDeg { return nil }
        return Self.wrap(degrees(atan2(dx, -dz)) - mid.yaw)
    }

    /// psi_w (deg) at the frame `t` from the poses up to `max(cut, t)`, nil when there is none. Call once per frame, time
    /// ascending.
    // py: engine/egosignals/arwalk.py:ARTravelYaw.update
    public func update(t: Double, cut: Double) -> Double? {
        guard available else { return nil }
        if t > tSeen {
            if let s = source { ownTrack.feed(s, upto: max(cut, t)) }
            let r = observe(t)
            if let r { obs.append((t, r)); nObs += 1 }
            while head < obs.count, obs[head].t <= t - windowS { head += 1 }
            if head > 256 { obs.removeFirst(head); head = 0 }
            // a new observation refreshes the estimate; the hold bridges the gaps
            if r != nil, obs.count - head >= minObs {
                let v = obs[head...].map(\.psi)
                let m0 = degrees(atan2(NP.mean(v.map { sin(radians($0)) }), NP.mean(v.map { cos(radians($0)) })))
                let psi = max(-clampDeg, min(clampDeg, m0 + NP.median(v.map { pyMod($0 - m0 + 180.0, 360.0) - 180.0 })))
                lastEst = (t, psi)
                est.append(psi)
            }
            tSeen = t
        }
        if let l = lastEst, t - l.t <= holdS + 1e-9 { return l.psi }
        return nil
    }

    /// The run totals the hazards' `settings.walkingFrame` carries (observations, estimates, median, iqr).
    // py: engine/egosignals/arwalk.py:ARTravelYaw.info
    public func info() -> (observations: Int, estimates: Int, medianDeg: Double, iqrDeg: Double) {
        if est.isEmpty { return (nObs, 0, 0, 0) }
        let q25 = NP.percentile(est, 25), q50 = NP.percentile(est, 50), q75 = NP.percentile(est, 75)
        return (nObs, est.count, pyRound(q50, 2), pyRound(q75 - q25, 2))
    }
}
