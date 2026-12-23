//
//  Motion.swift
//  HackEye
//
//  engine/motion/own.py (`OwnMotion`: the dead-reckoned world plane of the movers), engine/motion/trust.py
//  (`MoverTrust`), engine/motion/approach.py (`RobustMover`), engine/motion/state.py (`robust_speed`) and
//  engine/tracking/hold.py:mode_on. HKA26.2 X4 ports what the tracking and ego stages read; the per-item fits and
//  verdicts come with `motion_roles`.
//

import Foundation

/// A config switch: true / false, or "mobile" / "auto" = on for a mobile rig only.
// py: engine/tracking/hold.py:mode_on
public nonisolated func modeOn(_ value: JSONValue, _ mobile: Bool) -> Bool {
    if let s = value.string { return mobile && ["mobile", "auto", "on", "true"].contains(s.lowercased()) }
    return value.truthy
}

/// Closing speed you can trust (v26.5.9, `motion.trust`).
// py: engine/motion/trust.py:MoverTrust
public nonisolated final class MoverTrust: @unchecked Sendable {
    public let on: Bool
    public let cfg: JSONValue
    /// New track id -> the track it continues (set by the tracking stage).
    public var parents: [Int: Int] = [:]

    public init(_ cfg: JSONValue, mobile: Bool = false) {
        on = modeOn(cfg["enabled"].isNull ? .bool(false) : cfg["enabled"], mobile)
        self.cfg = cfg
    }
}

/// Approach / receding that survives track churn (v26.5.11, `motion.robust`).
// py: engine/motion/approach.py:RobustMover
public nonisolated final class RobustMover: @unchecked Sendable {
    public let on: Bool
    public let cfg: JSONValue
    /// A fragment's track id -> the track it continues (set by the tracking stage).
    public var parents: [Int: Int] = [:]

    public init(_ cfg: JSONValue, mobile: Bool = false) {
        on = modeOn(cfg["enabled"].isNull ? .bool(false) : cfg["enabled"], mobile)
        self.cfg = cfg
    }
}

/// The own ground velocity of a mover from its own positions on the dead-reckoned world plane.
// py: engine/motion/own.py:OwnMotion
public nonisolated final class OwnMotion: @unchecked Sendable {
    public let on: Bool
    public let cfg: JSONValue
    public let win: Double, minPts: Int, minSpan: Double, linkM: Double, linkS: Double, floor: Double
    public var hist: [Int: [(Double, Double, Double)]] = [:]
    public var last: [Int: Double] = [:]
    public var x = 0.0, y = 0.0
    public var theta: Double?
    public var known = false
    public var trust: MoverTrust
    public var robust: RobustMover

    public init(_ cfg: JSONValue) {
        on = cfg["enabled"].bool ?? false
        self.cfg = cfg
        win = cfg["windowS"].double ?? 1.2
        minPts = cfg["minPoints"].int ?? 4
        minSpan = cfg["minSpanS"].double ?? 0.6
        linkM = cfg["linkM"].double ?? 1.5
        linkS = cfg["linkS"].double ?? 0.7
        floor = cfg["scatterFloorM"].double ?? 0.12
        trust = MoverTrust(cfg.section("trust"), mobile: false)
        robust = RobustMover(cfg.section("robust"), mobile: false)
    }

    /// The trust rules are on for a mobile rig only when `motion.trust.enabled` is "mobile".
    // py: engine/motion/own.py:OwnMotion.set_rig
    public func setRig(_ mobile: Bool) {
        trust = MoverTrust(cfg.section("trust"), mobile: mobile)
        robust = RobustMover(cfg.section("robust"), mobile: mobile)
    }

    /// Our pose of this frame; `known` false when the speed or the heading is unknown.
    // py: engine/motion/own.py:OwnMotion.advance
    public func advance(_ t: Double, _ dt: Double, _ speed: Double?, _ heading: Double?) {
        guard let heading else { theta = nil; known = false; return }
        if let speed {
            let mid = theta.map { 0.5 * ($0 + heading) } ?? heading
            x += speed * dt * sin(radians(mid))
            y += speed * dt * cos(radians(mid))
        }
        theta = heading
        known = speed != nil
    }
}

public nonisolated enum MotionState {
    /// Median of the cadence-based speed over the last `windowS` (`hist` updated in place).
    // py: engine/motion/state.py:robust_speed
    public static func robustSpeed(_ hist: inout [(Double, Double)], _ t: Double, _ speed: Double, _ windowS: Double) -> Double {
        hist.append((t, speed))
        let kept = hist.filter { $0.0 >= t - windowS - 1e-9 }
        hist = kept.isEmpty ? [hist[hist.count - 1]] : kept
        return NP.median(hist.map(\.1))
    }
}

// MARK: - ego, gait

/// The smoothed walking speed and the sustained path-change detector.
// py: engine/egostate/ego.py:Ego
public nonisolated final class Ego: @unchecked Sendable {
    public var speed: Double?
    public var speedT = -Double.infinity
    public var cadence: Double?
    public var heading: Double?
    public var refHeading: Double?
    public var exceedSince: Double?

    public init() {}

    // py: engine/egostate/ego.py:Ego.update_speed
    public func updateSpeed(_ closings: [Double], _ t: Double, _ cfg: JSONValue) {
        if closings.count >= (cfg["speedMinTracks"].int ?? 1) {
            let v = NP.median(closings)
            let a = cfg["speedEma"].double ?? 0.3
            speed = speed.map { (1 - a) * $0 + a * v } ?? v
            speedT = t
        } else if speed != nil && t - speedT > 5.0 {
            speed = nil  // stale
        }
    }

    /// True when the heading has stayed more than headingDeg off the slow reference for sustainSeconds.
    // py: engine/egostate/ego.py:Ego.update_heading
    public func updateHeading(_ heading: Double?, _ t: Double, _ cfg: JSONValue, _ dt: Double) -> Bool {
        self.heading = heading
        guard let heading else { return false }
        var ref = refHeading ?? heading
        ref += (heading - ref) * min(1.0, dt / (cfg["referenceTauSeconds"].double ?? 1))
        refHeading = ref
        if abs(heading - ref) <= (cfg["headingDeg"].double ?? 0) {
            exceedSince = nil
            return false
        }
        if exceedSince == nil { exceedSince = t }
        if t - exceedSince! >= (cfg["sustainSeconds"].double ?? 0) {
            refHeading = heading
            exceedSince = nil
            return true
        }
        return false
    }
}

/// Gait calibration of the metric scale: k = median(cadence) x step / median(raw ego speed).
// py: engine/gait/scale.py:Scale
public nonisolated final class GaitScale: @unchecked Sendable {
    public let windowS: Double, minSamples: Int, tauMinS: Double, tauS: Double
    public var ageS = 0.0
    public let lo: Double, hi: Double
    public let minRaw: Double
    public let priorStepM: Double
    public var samples: [(Double, Double, Double)] = []
    public var k: Double?
    public var applied = 1.0
    public let maxRate: Double
    public var fromGait = false

    public init(_ cfg: JSONValue, priorStepM: Double) {
        windowS = cfg["calibrationWindowSeconds"].double ?? 20.0
        minSamples = cfg["calibrationMinSamples"].int ?? 18
        tauMinS = cfg["calibrationEmaMinSeconds"].double ?? 3.0
        tauS = cfg["calibrationEmaSeconds"].double ?? 40.0
        let r = cfg["scaleRange"].doubles ?? [0.5, 4.0]
        (lo, hi) = (r[0], r[1])
        minRaw = cfg["calibrationMinRawSpeed"].double ?? 0.2
        self.priorStepM = priorStepM
        maxRate = cfg["scaleMaxChangePerSecond"].double ?? 0.25
        if cfg["scalePrior"].truthy, let p = cfg["scalePrior"].double {
            k = p; applied = p
            ageS = cfg["scalePriorSeconds"].double ?? 30.0
        }
    }

    // py: engine/gait/scale.py:Scale.update
    public func update(_ t: Double, _ cadence: Double?, _ rawSpeed: Double?, _ dt: Double) {
        if let c = cadence, c > 0, let v = rawSpeed, v > 0 { samples.append((t, c, v)) }
        samples = samples.filter { $0.0 >= t - windowS - 1e-9 }
        estimate(dt)
        if let k, applied != k {
            let lim = maxRate * max(dt, 0.0)
            applied = exp(log(applied) + max(-lim, min(lim, log(k) - log(applied))))
        }
    }

    // py: engine/gait/scale.py:Scale._estimate
    func estimate(_ dt: Double) {
        if samples.count < minSamples { return }
        let v = NP.median(samples.map(\.2))
        if v < minRaw { return }
        let kInst = min(hi, max(lo, NP.median(samples.map(\.1)) * priorStepM / v))
        if let k0 = k {
            fromGait = true
            ageS += max(dt, 0.0)
            let tau = min(tauS, max(tauMinS, ageS))
            let a = 1.0 - exp(-max(dt, 0.0) / tau)
            k = exp(log(k0) + a * (log(kInst) - log(k0)))
        } else {
            k = kInst
            fromGait = true
        }
    }

    // py: engine/gait/scale.py:Scale.value
    public var value: Double { applied }
}

// MARK: - roles predicates

public nonisolated enum RolePredicates {
    /// Can this item tell us our own speed? A static pole-like item with a closing.
    // py: engine/roles/roles.py:speed_witness
    public static func speedWitness(_ it: Item) -> Bool { it.closingRaw != nil && poleLike(it) }

    /// Static, tall and thin, not clipped, not running along the path.
    // py: engine/roles/roles.py:pole_like
    public static func poleLike(_ it: Item) -> Bool {
        if it.group != "static" || it.clipped || it.alongPath || it.lanePart { return false }
        let w = it.bbox[2] - it.bbox[0], h = it.bbox[3] - it.bbox[1]
        return h >= CoreTypes.pointAspect * w
    }

    /// A static thin-class item that is tall and narrow and not cut by the bottom edge.
    // py: engine/roles/roles.py:is_tall_thin
    public static func isTallThin(_ it: Item) -> Bool {
        if it.group != "static" || !it.thin || it.clipped || it.lanePart { return false }
        let w = it.bbox[2] - it.bbox[0], h = it.bbox[3] - it.bbox[1]
        return h >= CoreTypes.pointAspect * w
    }
}
