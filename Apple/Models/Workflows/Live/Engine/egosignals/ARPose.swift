//
//  ARPose.swift
//  HackEye
//
//  HKA26.2 (phone first, no Lab reference): the ARKit camera pose as the ego heading, speed and position of a live
//  run. ARKit's world is gravity-aligned (y up), so the camera's heading is the yaw of its viewing axis (-z) in the
//  horizontal plane, + = turning right (as the gyro heading `hcum`), and its horizontal travel is metric.
//  Checked on three outdoor ARKit walks (2026-12-27, 20 min): turns agree with the compass to 1.5 deg per 2 s (p50),
//  start-to-end distance within 4-8 % of GPS. Only `normal` tracking is used; a stretch of other states starts a new
//  segment (ARKit may move its origin when it relocalises), and the stages bridge it with the gyro heading.
//

import Foundation
import os

public nonisolated final class ARPoseTrack: @unchecked Sendable {
    /// Speed = the horizontal chord over this many seconds (a 1 s chord picks up the chest's sway).
    public static let speedWindowS = 2.0
    /// The shortest chord that gives a speed.
    public static let minSpeedSpanS = 1.0
    /// A pose further than this from the asked time is not "now".
    public static let maxGapS = 0.5
    /// Seconds of poses kept.
    public var keepS = 10.0
    /// Poses of the recording arrays consumed by `feed` (batch replay only).
    var fed = 0

    struct Sample { var t: Double; var yaw: Double; var x: Double; var z: Double; var seg: Int }
    private struct State {
        var samples: [Sample] = []
        var seg = 0
        var broken = true
        var lastYaw: Double?
        /// Poses added, and how many had normal tracking (the `ego.poseSource` "auto" guard, `PoseSourceRule`).
        var added = 0
        /// HKA26.5: the time of the newest pose added (any tracking state).
        var lastT: Double?
        var normalAdded = 0
        /// The first normal pose: the start frame of the position (y = its forward, x = its right).
        var origin: (yaw: Double, x: Double, z: Double, seg: Int)?
    }
    private let lock = OSAllocatedUnfairLock(initialState: State())

    public init() {}

    /// The poses added so far and how many of them had normal tracking.
    public var poseCounts: (poses: Int, normal: Int) { lock.withLock { ($0.added, $0.normalAdded) } }

    /// HKA26.5 26.5.3: the time (video clock) of the newest pose added so far, nil before the first.
    public var lastT: Double? { lock.withLock { $0.lastT } }

    /// The yaw (deg, + = right) of a camera-to-world transform (16 floats, column-major).
    static func yawDeg(_ T: [Float]) -> Double {
        let fx = -Double(T[8]), fz = -Double(T[10])
        return atan2(fx, -fz) * 180 / .pi
    }

    /// One frame's pose at `t` (video clock). Poses that are not `normal` only break the segment.
    public func add(t: Double, T: [Float], normal: Bool) {
        guard T.count == 16 else { return }
        lock.withLock { st in
            st.added += 1
            st.lastT = max(st.lastT ?? -.infinity, t)
            if normal { st.normalAdded += 1 }
            guard normal else { st.broken = true; return }
            if st.broken { st.seg += 1; st.broken = false }
            var y = Self.yawDeg(T)
            if let last = st.lastYaw { y = last + remainder(y - last, 360) }  // unwrapped
            st.lastYaw = y
            let s = Sample(t: t, yaw: y, x: Double(T[12]), z: Double(T[14]), seg: st.seg)
            if st.origin == nil { st.origin = (y, s.x, s.z, s.seg) }
            st.samples.append(s)
            let lo = t - keepS
            if let k = st.samples.firstIndex(where: { $0.t >= lo }), k > 0 { st.samples.removeFirst(k) }
        }
    }

    /// The pose interpolated at `t` within one segment, if a normal pose is within `maxGapS`.
    func sample(at t: Double) -> Sample? {
        lock.withLock { st in Self.interp(st.samples, t) }
    }

    static func interp(_ a: [Sample], _ t: Double) -> Sample? {
        guard let last = a.last else { return nil }
        if t >= last.t { return t - last.t <= maxGapS ? last : nil }
        guard let k = a.firstIndex(where: { $0.t >= t }) else { return nil }
        if k == 0 { return a[0].t - t <= maxGapS ? a[0] : nil }
        let p = a[k - 1], q = a[k]
        guard p.seg == q.seg else { return t - p.t <= maxGapS ? p : (q.t - t <= maxGapS ? q : nil) }
        let w = q.t > p.t ? (t - p.t) / (q.t - p.t) : 0
        return Sample(t: t, yaw: p.yaw + (q.yaw - p.yaw) * w, x: p.x + (q.x - p.x) * w, z: p.z + (q.z - p.z) * w, seg: p.seg)
    }

    /// Heading (deg, + = right, ARKit's own zero) and its segment at `t`.
    public func heading(at t: Double) -> (deg: Double, segment: Int)? {
        sample(at: t).map { ($0.yaw, $0.seg) }
    }

    /// Horizontal speed (m/s) at `t`: the chord over the last `speedWindowS` of the segment (at least
    /// `minSpeedSpanS`), nil without one.
    public func speed(at t: Double) -> Double? {
        lock.withLock { st in
            guard let now = Self.interp(st.samples, t) else { return nil }
            let lo = t - Self.speedWindowS
            guard let first = st.samples.first(where: { $0.t >= lo && $0.seg == now.seg }),
                  now.t - first.t >= Self.minSpeedSpanS else { return nil }
            return hypot(now.x - first.x, now.z - first.z) / (now.t - first.t)
        }
    }

    /// Position (m) at `t` in the start frame (x right, y forward of the first pose), in the first segment only.
    public func position(at t: Double) -> (x: Double, y: Double)? {
        lock.withLock { st in
            guard let o = st.origin, let s = Self.interp(st.samples, t), s.seg == o.seg else { return nil }
            let r = o.yaw * .pi / 180, dx = s.x - o.x, dz = s.z - o.z
            // forward (sin r, -cos r), right (cos r, sin r) in world (x, z)
            return (dx * cos(r) + dz * sin(r), dx * sin(r) - dz * cos(r))
        }
    }
}

/// `ego.poseSource` (HKA26.3 A1.2): "legacy" | "arkit" | "auto" (the Lab's "fused" is not ported). "legacy" ignores the
/// ARKit pose; "arkit" and "auto" use `ARPoseTrack` when there are poses, judged by the guard below.
public nonisolated enum PoseSourceRule {
    public static let supported: Set<String> = ["legacy", "arkit", "auto"]

    /// Whether the run takes its heading and speed from the ARKit pose, from the poses available at setup.
    /// `poses` = the number of ARKit poses, `normal` = those with normal tracking. No poses -> legacy. With at least
    /// `ego.arkit.minPoses` poses (150) the pose is judged: not usable when none is normal, and for "auto" also when
    /// fewer than `ego.arkit.minNormalFrac` (0.5) are; fewer poses are too few to judge and ARKit is used.
    // py: engine/pipeline/stages.py:_arkit_pose (v26.6.8)
    public static func useARKit(poseSource: String, ego: JSONValue, poses: Int, normal: Int) -> Bool {
        guard poseSource != "legacy", poses > 0 else { return false }
        let frac = Double(normal) / Double(poses)
        let acfg = ego["arkit"]
        let judged = poses >= (acfg["minPoses"].int ?? 150)
        if judged, frac <= 0.0 || (poseSource == "auto" && frac < (acfg["minNormalFrac"].double ?? 0.5)) { return false }
        return true
    }
}

extension ARPoseTrack {
    /// `ARPoseTrack.feed`: adds the poses of the recording arrays (`arpose_t`, `arpose` (n, 4, 4) row-major
    /// camera-to-world, `arpose_tracking` code 0 = normal) with `t <= upto` that were not added yet.
    // py: engine/egosignals/arpose.py:ARPoseTrack.feed
    func feed(_ sensors: Sensors, upto: Double) {
        let ta = sensors.vector("arpose_t"), m = sensors.vector("arpose"), trk = sensors.vector("arpose_tracking")
        guard !ta.isEmpty, m.count == ta.count * 16, trk.count == ta.count else { return }
        var n = ta.count
        while n > 0, ta[n - 1] > upto { n -= 1 }  // searchsorted(ta, upto, side="right")
        while fed < n {
            let i = fed
            // row-major m[r][c] -> column-major T[c * 4 + r]
            var T = [Float](repeating: 0, count: 16)
            for r in 0..<4 { for c in 0..<4 { T[c * 4 + r] = Float(m[i * 16 + r * 4 + c]) } }
            add(t: ta[i], T: T, normal: Int(trk[i]) == 0)
            fed += 1
        }
    }
}
