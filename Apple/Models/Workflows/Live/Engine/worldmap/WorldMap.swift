//
//  WorldMap.swift
//  HackEye
//
//  The worldmap driver (HKA26.2 S5): the dead-reckoned pose, its alignment against the map, the observation, the
//  fusion and the ego-frame snapshot, frame by frame. A port of `engine/core/pose.py`, `engine/worldmap/pose.py` and
//  `engine/worldmap/build.py:WorldMap` (online: `frames=None`).
//

import Foundation

/// Dead-reckoned pose (x, y, heading) with a latched walking speed.
// py: engine/core/pose.py:DeadReckoner
public nonisolated final class DeadReckoner: @unchecked Sendable {
    public let holdS: Double
    public var x = 0.0, y = 0.0
    public var theta: Double?
    public var speed: Double?
    public var speedT = -Double.infinity

    public init(holdS: Double = 5.0) { self.holdS = holdS }

    // py: engine/core/pose.py:DeadReckoner.advance
    public func advance(_ t: Double, _ dt: Double, _ speed: Double?, _ headingDeg: Double?,
                        pose: (Double, Double, Double)? = nil) {
        guard let h = headingDeg else { theta = nil; return }
        if let speed { self.speed = speed; speedT = t }
        if let pose {
            x = pose.0; y = pose.1; theta = pose.2
        } else {
            let v = (self.speed != nil && t - speedT <= holdS + 1e-9) ? (self.speed ?? 0) : 0.0
            let mid = theta == nil ? h : 0.5 * ((theta ?? 0) + h)
            x += v * dt * sin(radians(mid))
            y += v * dt * cos(radians(mid))
            theta = h
        }
    }
}

/// The user's pose frame by frame, exactly what the collision pass's world memory integrates.
// py: engine/worldmap/pose.py:PoseTracker
public nonisolated final class PoseTracker: @unchecked Sendable {
    let wm: DeadReckoner
    var prevT: Double?
    var lastHeading = 0.0

    public init(_ collCfg: JSONValue) {
        wm = DeadReckoner(holdS: collCfg.section("memory")["speedHoldSeconds"].double ?? 5.0)
    }

    // py: engine/worldmap/pose.py:PoseTracker.advance
    public func advance(_ t: Double, _ ego: JSONValue) -> (Double, Double, Double) {
        let dt = prevT == nil ? 0.0 : t - (prevT ?? t)
        prevT = t
        let h = ego["headingDeg"].double ?? lastHeading
        lastHeading = h
        let speed: Double? = ego["stationary"].truthy ? 0.0 : ego["speedMps"].double
        wm.advance(t, dt, speed, h)
        return (wm.x, wm.y, h)
    }
}

/// Drives the passes frame by frame (online, the collision pass: each `step` gets the frame's horizon / scales / ego).
// py: engine/worldmap/build.py:WorldMap
public nonisolated final class WorldMap: @unchecked Sendable {
    public let cfg: JSONValue
    public let kind: [UInt8]
    public let gh: Int, gw: Int
    public let observer: Observer
    let poseTracker: PoseTracker
    let alignOn: Bool
    var props: [(Double, Double, Double)] = []
    public var alignTh = 0.0
    var posC = [0.0, 0.0]
    var rawPrev: (Double, Double)?
    public let fusion: Fusion
    public var lastTraffic: (packed: [UInt8], table: [[UInt8]])?
    var lastDs: Double?
    let firstDs: Double?
    public var lastPose: (Double, Double, Double) = (0, 0, 0)
    public var lastLayers: (surface: [UInt8], object: [UInt8])?
    public var lastFrame: JSONValue = .null
    public var lastDmap: DepthMap?
    public var alignDeg = 0.0, alignM = 0.0
    public var agree = Double.nan, agreePrior = Double.nan

    /// `present` = the class ids the run's grids hold (the fusion's vote layers); `settings` as `Observer`.
    public init(present: [Int], classNames: [String], settings: JSONValue, kLens: Lens?, collCfg: JSONValue,
                cfg cfg0: JSONValue, gh: Int, gw: Int, firstDs: Double? = nil) {
        let phone = settings["groundGeometry"].string == "tilt" && settings["projection"].string != "fisheye"
        cfg = phone && cfg0["tilt"].truthy ? cfg0.merged(cfg0["tilt"]) : cfg0
        kind = WorldmapKinds.classKinds(cfg, classNames)
        self.gh = gh
        self.gw = gw
        observer = Observer(cfg: cfg, settings: settings, kLens: kLens, kind: kind, gh: gh, gw: gw,
                            gdCfg: Distfuse.settings(collCfg.section("distance")), classNames: classNames)
        poseTracker = PoseTracker(collCfg)
        let ego = collCfg.section("ego")
        alignOn = (cfg["poseAlign"].bool ?? false) && (ego["onePoseAlign"].isNull ? true : ego["onePoseAlign"].truthy)
        fusion = Fusion(cfg, kind: kind, present: present, startXY: (0.0, 0.0), names: classNames,
                        traffic: Traffic.enabled(cfg["traffic"], phone: phone))
        self.firstDs = firstDs
    }

    /// A frame without a depth scale uses the last known one of the run.
    // py: engine/worldmap/build.py:WorldMap.resolve_frame
    func resolveFrame(_ frame: JSONValue) -> JSONValue {
        if frame["depthScale"].truthy {
            lastDs = frame["depthScale"].double
            return frame
        }
        guard let ds = lastDs ?? firstDs, ds != 0 else { return frame }
        var f = frame
        f["depthScale"] = .number(pyRepr(ds))
        return f
    }

    /// Confronts the pose with the map (`poseAlign`). Returns (pose, the unshifted pose's score or nan).
    // py: engine/worldmap/build.py:WorldMap._align
    func align(_ t: Double, _ pose: (Double, Double, Double), _ obs: [UInt8]) -> ((Double, Double, Double), Double) {
        let ob = observer
        let stride = max(1, cfg["alignStride"].int ?? 3)
        var fwd: [Double] = [], right: [Double] = [], want: [UInt8] = []
        for i in Swift.stride(from: 0, to: ob.size, by: stride) {
            for j in Swift.stride(from: 0, to: ob.size, by: stride) {
                let p = i * ob.size + j
                guard ob.seen[p], kind[Int(obs[p])] == WorldmapKinds.surface, obs[p] != MapKind.unknown,
                      ob.fwd[p] <= ob.maxRange else { continue }
                fwd.append(ob.fwd[p]); right.append(ob.right[p]); want.append(obs[p])
            }
        }
        if fwd.isEmpty { return (pose, .nan) }
        let minVotes = cfg["alignMinVotes"].double ?? 1.0
        let minCells = (cfg["alignMinCells"].double ?? 500) / Double(stride * stride)

        func score(_ p: (Double, Double, Double)) -> (Double, Int) {
            let cls = fusion.surfaceAt(p, fwd, right, t, minVotes)
            var n = 0, same = 0
            for q in cls.indices where cls[q] != MapKind.unknown {
                n += 1
                if cls[q] == want[q] { same += 1 }
            }
            return (n > 0 ? Double(same) / Double(n) : 0.0, n)
        }

        let (base, n0) = score(pose)
        if Double(n0) < minCells { return (pose, .nan) }
        if !alignOn { return (pose, base) }
        let (x, y, th) = pose
        var best = base, bestP = pose

        func consider(_ p: (Double, Double, Double)) {
            let (sc, n) = score(p)
            if Double(n) >= 0.9 * Double(n0) && sc > best + 1e-9 { best = sc; bestP = p }
        }

        let deg = cfg["alignDeg"].double ?? 2.0, step = cfg["alignStepDeg"].double ?? 0.5
        for d in NP.arange(-deg, deg + 1e-9, step) where abs(d) > 1e-9 { consider((x, y, th + d)) }
        let sh = cfg["alignShiftM"].double ?? 0.3, sstep = cfg["alignShiftStepM"].double ?? 0.1
        let bth = bestP.2
        let s_ = sin(radians(bth)), c_ = cos(radians(bth))
        for (ux, uy) in [(s_, c_), (c_, -s_)] {
            let (cx, cy, cth) = bestP
            for d in NP.arange(-sh, sh + 1e-9, sstep) where abs(d) > 1e-9 { consider((cx + d * ux, cy + d * uy, cth)) }
        }
        let good = best - base >= (cfg["alignMinGain"].double ?? 0.03)
        let dthP = good ? bestP.2 - th : 0.0
        let (sx, sy) = good ? (bestP.0 - x, bestP.1 - y) : (0.0, 0.0)
        let sH = sin(radians(th)), cH = cos(radians(th))
        let pf = sx * sH + sy * cH, pr = sx * cH - sy * sH
        props.append((dthP, pf, pr))
        let win = max(1, cfg["alignWindow"].int ?? 6)
        if props.count > win { props.removeFirst(props.count - win) }
        let med = (NP.median(props.map(\.0)), NP.median(props.map(\.1)), NP.median(props.map(\.2)))
        let move = cfg["alignMoveDeg"].double ?? step
        let dth = min(max(med.0, -move), move)
        let df = min(max(med.1, -sstep), sstep), dr = min(max(med.2, -sstep), sstep)
        if dth == 0.0 && df == 0.0 && dr == 0.0 { return (pose, base) }
        props = props.map { ($0.0 - dth, $0.1 - df, $0.2 - dr) }
        let p2 = (x + df * sH + dr * cH, y + df * cH - dr * sH, th + dth)
        alignTh += dth
        posC = [p2.0, p2.1]
        return (p2, base)
    }

    /// The frame's dead-reckoned pose: (the tracker's raw pose, the corrected pose before the alignment).
    // py: engine/worldmap/build.py:WorldMap._dead_reckon
    func deadReckon(_ t: Double, _ frame: JSONValue) -> ((Double, Double, Double), (Double, Double, Double)) {
        let raw = poseTracker.advance(t, frame["ego"])
        if let rp = rawPrev {
            let ddx = raw.0 - rp.0, ddy = raw.1 - rp.1
            let a = radians(alignTh)
            posC[0] += ddx * cos(a) + ddy * sin(a)
            posC[1] += -ddx * sin(a) + ddy * cos(a)
        } else {
            posC = [raw.0, raw.1]
        }
        rawPrev = (raw.0, raw.1)
        return (raw, (posC[0], posC[1], raw.2 + alignTh))
    }

    /// A non-keyframe: the pose is dead-reckoned and the fused map read at it. Returns (classes, conf).
    // py: engine/worldmap/build.py:WorldMap.advance
    public func advance(_ t: Double, _ frame0: JSONValue) -> (classes: [UInt8], conf: [UInt8]) {
        let frame = resolveFrame(frame0)
        let (raw, pose) = deadReckon(t, frame)
        lastPose = pose
        alignDeg = alignTh
        alignM = hypot(posC[0] - raw.0, posC[1] - raw.1)
        let snap = fusion.snapshot(t, pose, observer)
        lastLayers = (snap.surface, snap.object)
        lastTraffic = fusion.lastTraffic
        return (snap.classes, snap.conf)
    }

    /// One frame: pose + observation + fusion + snapshot. Returns (obs, classes, conf).
    // py: engine/worldmap/build.py:WorldMap.step
    public func step(_ t: Double, _ frame0: JSONValue, _ grid: [UInt8], _ dmap: DepthMap?)
        -> (obs: [UInt8], classes: [UInt8], conf: [UInt8]) {
        let frame = resolveFrame(frame0)
        let (raw, pose0) = deadReckon(t, frame)
        let (obs, w) = observer.observe(grid, frame, dmap)
        let (pose, prior) = align(t, pose0, obs)
        lastPose = pose
        alignDeg = alignTh
        alignM = hypot(posC[0] - raw.0, posC[1] - raw.1)
        agreePrior = prior
        fusion.update(t, pose, obs, w, observer)
        let snap = fusion.snapshot(t, pose, observer)
        lastLayers = (snap.surface, snap.object)
        lastTraffic = fusion.lastTraffic
        let seen = observer.seen
        let nSeen = seen.filter { $0 }.count
        if nSeen > 0 {
            var same = 0
            for p in seen.indices where seen[p] && snap.classes[p] == obs[p] { same += 1 }
            agree = Double(same) / Double(nSeen)
        }
        lastFrame = frame
        lastDmap = dmap
        return (obs, snap.classes, snap.conf)
    }
}
