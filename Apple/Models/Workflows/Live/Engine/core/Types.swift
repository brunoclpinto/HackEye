//
//  Types.swift
//  HackEye
//
//  engine/core/types.py (Item, Track and their constants), engine/core/geom.py (Box, iou) and engine/core/clock.py.
//  Item and Track are classes: the Python dataclasses are shared and mutated by several stages. Field order follows
//  the Python declarations (the canonical dumps list them in that order).
//

import Foundation

public nonisolated enum CoreTypes {
    /// The first track id of the lane parts of walls / buildings.
    public static let lanePartIdBase = 1_000_000
    /// bbox height / width (normalised units) of a pole-like item.
    public static let pointAspect = 3.0
}

/// Top-left origin box.
/// `Box` in the Lab (renamed: the app has a `Box` of its own).
// py: engine/core/geom.py:Box
public nonisolated struct ItemBox: Sendable, Equatable {
    public var x1: Double, y1: Double, x2: Double, y2: Double

    public init(_ x1: Double, _ y1: Double, _ x2: Double, _ y2: Double) {
        self.x1 = x1; self.y1 = y1; self.x2 = x2; self.y2 = y2
    }

    public init(_ b: [Double]) { self.init(b[0], b[1], b[2], b[3]) }

    public var w: Double { max(0.0, x2 - x1) }
    public var h: Double { max(0.0, y2 - y1) }
    public var area: Double { w * h }

    /// Intersection over union; 0 when both are degenerate.
    // py: engine/core/geom.py:iou
    public static func iou(_ a: ItemBox, _ b: ItemBox) -> Double {
        let xa = max(a.x1, b.x1), ya = max(a.y1, b.y1), xb = min(a.x2, b.x2), yb = min(a.y2, b.y2)
        let inter = max(0.0, xb - xa) * max(0.0, yb - ya)
        let union = a.area + b.area - inter
        return union <= 0 ? 0.0 : inter / union
    }
}

public nonisolated enum Clock {
    /// v26.6.11: the weight of a per-frame EMA at any frame rate. `alphaRef` is the weight tuned for one frame of `refS`
    /// seconds (`perception.refFrameS`); a frame `dt` seconds after the previous one weighs
    /// `1 - (1 - alphaRef)^(dt / refS)`. `dt <= 0`, `dt >= refS`, `refS <= 0` or a degenerate alpha gives `alphaRef`.
    // py: engine/core/clock.py:ema_weight
    public static func emaWeight(_ alphaRef: Double, _ dt: Double, _ refS: Double) -> Double {
        if dt <= 0.0 || dt >= refS || refS <= 0.0 || alphaRef <= 0.0 || alphaRef >= 1.0 { return alphaRef }
        return 1.0 - pow(1.0 - alphaRef, dt / refS)
    }

    /// Bearing, + = right (a calibrated lens: its own principal point and focal).
    // py: engine/core/clock.py:bearing_deg
    public static func bearingDeg(_ xNorm: Double, hfovDeg: Double, projection: String = "rectilinear", lens: Lens? = nil) -> Double {
        if let lens { return lens.bearingDeg(xNorm) }
        if projection == "fisheye" { return (xNorm - 0.5) * hfovDeg }
        let t = tan(radians(hfovDeg) / 2.0)
        return degrees(atan((xNorm - 0.5) * 2.0 * t))
    }

    /// 12 + round(bearing / 30), clamped to +-90 deg, as 9..12 and 1..3.
    // py: engine/core/clock.py:clock_from_bearing
    public static func clockFromBearing(_ bearing: Double) -> Int {
        let b = max(-90.0, min(90.0, bearing))
        let k = Int((b / 30.0 + 0.5).rounded(.down))
        if k == 0 { return 12 }
        return k < 0 ? 12 + k : k
    }

    /// Quarter-hour index: round(bearing / 7.5), half away from zero, clamped to +-12.
    // py: engine/core/clock.py:clock_quarter
    public static func clockQuarter(_ bearing: Double) -> Int {
        let v = bearing / 7.5
        var q = Int((abs(v) + 0.5).rounded(.down))
        if v < 0 { q = -q }
        return max(-12, min(12, q))
    }

    /// "12", "12:15", "11:45", "1", "9".
    // py: engine/core/clock.py:clock_text
    public static func clockText(_ q: Int) -> String {
        let m = ((720 + 15 * q) % 720 + 720) % 720
        let hour = m / 60 == 0 ? 12 : m / 60
        let minutes = m % 60
        return minutes == 0 ? "\(hour)" : String(format: "%d:%02d", hour, minutes)
    }

    // py: engine/core/clock.py:quarter_of_hour
    public static func quarterOfHour(_ clock: Int) -> Int { clock == 12 ? 0 : clock <= 3 ? 4 * clock : 4 * (clock - 12) }

    // py: engine/core/clock.py:pan_from_bearing
    public static func panFromBearing(_ bearing: Double) -> Double { max(-1.0, min(1.0, sin(radians(bearing)))) }
}

/// A cropped component mask with its origin: `(mask, col0, row0)` (the outline source).
public nonisolated struct ItemShape: Sendable {
    public var mask: [Bool]
    public var width: Int, height: Int
    public var col0: Int, row0: Int
}

/// `full_ref`: (the labelled full-class grid, the component's row / column slices, its label).
public nonisolated struct FullRef: @unchecked Sendable {
    public var labels: LabelGrid
    public var rows: Range<Int>, cols: Range<Int>
    public var label: Int
}

/// A labelled grid (`scipy.ndimage.label` output, int32), shared by the items of one class.
public nonisolated final class LabelGrid: @unchecked Sendable {
    public let width: Int, height: Int
    public let data: [Int32]
    public init(width: Int, height: Int, data: [Int32]) { self.width = width; self.height = height; self.data = data }
}

/// One connected component of an item class in one frame.
// py: engine/core/types.py:Item
public nonisolated final class Item: @unchecked Sendable {
    public var group: String
    public var className: String
    public var bbox: [Double]
    public var contactY: Double
    public var distanceM: Double
    public var lateralM: Double
    public var bearing: Double
    public var clock: Int
    public var pan: Double
    public var areaFrac: Double
    public var clipped: Bool
    public var touches: Bool
    public var laneHit: Bool
    public var alongPath: Bool
    public var laneCover: Double
    public var contactYRaw = 0.0
    public var areaM2 = 0.0
    public var trackId = 0
    public var closing: Double?
    public var moving: Bool?
    public var approaching = false
    public var steps = 0.0
    public var label = ""
    public var role = "none"
    public var urgency = "none"
    public var settled = false
    public var family = ""
    public var roleRun = 0
    /// v26.6.11: seconds the track has held `role` (0 on the first frame; `roles.confirmS`).
    public var roleS = -1.0
    public var closingRaw: Double?
    public var landmark = false
    public var receding = false
    public var egoKnown = false
    public var ownFast = false
    public var egoSettled = false
    public var summaryOk = false
    public var people = false
    public var fast = false
    public var speak = true
    public var thin = false
    public var collision = false
    public var proxRun = 0
    /// v26.6.11: seconds as a proximity item (-1 = not one).
    public var proxS = -1.0
    public var proximity = false
    public var presentRun = 0
    /// v26.6.11: seconds the track has been seen (0 on the first frame, -1 = not tracked).
    public var presentS = -1.0
    public var wx = 0.0
    public var wy = 0.0
    public var memId: Int?
    public var memNamed = false
    public var memApproach = false
    public var memDanger = false
    public var shape: ItemShape?
    public var clockQ: Int
    public var clockText: String
    public var depthM: Double?
    public var depthOn = false
    public var depthRaw: Double?
    public var fromDepth = false
    public var latVel: Double?
    public var crossMps: Double?
    /// (rows, cols) the depth is read from instead of the lowest rows.
    public var depthCells: (rows: [Int], cols: [Int])?
    public var lanePartWeak = false
    public var lanePart = false
    public var mapSource = ""
    public var mapCells = 0
    public var mapWorld: [Double]?
    public var imageDl: [JSONValue]?
    public var solidCorrected = false
    public var rawDistanceM: Double?
    public var insideSolid = false
    public var coasting = false
    public var ghost = false
    public var held = ""
    public var mapJudged = false
    public var faceEdge: JSONValue?
    public var baseRow = -1
    public var baseCol = -1
    public var distSource = ""
    public var rawDepthM: Double?
    public var groundM: Double?
    public var srcsel = ""
    public var trackMotion: [Double]?
    public var tree = false
    public var unstable = false
    public var jumped = false
    public var fullRef: FullRef?
    public var predV: [Double]?
    public var wcourse: (Double, Double, Bool)?
    public var courseSrc = ""
    public var followed = false
    public var own: [Double]?
    public var ownOk = false
    public var ownClosing: Double?
    public var nearPass = false
    public var fromSide = ""
    public var robust = ""
    public var robustM: Double?
    public var robustLat: Double?

    public init(group: String, className: String, bbox: [Double], contactY: Double, distanceM: Double, lateralM: Double,
                bearing: Double, clock: Int, pan: Double, areaFrac: Double, clipped: Bool, touches: Bool, laneHit: Bool,
                alongPath: Bool, laneCover: Double, clockQ: Int? = nil, clockText: String = "") {
        self.group = group; self.className = className; self.bbox = bbox; self.contactY = contactY
        self.distanceM = distanceM; self.lateralM = lateralM; self.bearing = bearing; self.clock = clock; self.pan = pan
        self.areaFrac = areaFrac; self.clipped = clipped; self.touches = touches; self.laneHit = laneHit
        self.alongPath = alongPath; self.laneCover = laneCover
        // __post_init__
        let q = clockQ ?? Clock.quarterOfHour(clock)
        self.clockQ = q
        self.clockText = clockText.isEmpty ? Clock.clockText(q) : clockText
    }

    /// `dataclasses.replace(it)` / `copy.copy(it)`: a shallow copy (arrays are values in Swift; the labelled grid is
    /// shared, as in Python).
    public func copy() -> Item {
        let c = Item(group: group, className: className, bbox: bbox, contactY: contactY, distanceM: distanceM,
                     lateralM: lateralM, bearing: bearing, clock: clock, pan: pan, areaFrac: areaFrac, clipped: clipped,
                     touches: touches, laneHit: laneHit, alongPath: alongPath, laneCover: laneCover, clockQ: clockQ,
                     clockText: clockText)
        c.contactYRaw = contactYRaw; c.areaM2 = areaM2; c.trackId = trackId; c.closing = closing; c.moving = moving
        c.approaching = approaching; c.steps = steps; c.label = label; c.role = role; c.urgency = urgency
        c.settled = settled; c.family = family; c.roleRun = roleRun; c.roleS = roleS; c.closingRaw = closingRaw; c.landmark = landmark
        c.receding = receding; c.egoKnown = egoKnown; c.ownFast = ownFast; c.egoSettled = egoSettled
        c.summaryOk = summaryOk; c.people = people; c.fast = fast; c.speak = speak; c.thin = thin
        c.collision = collision; c.proxRun = proxRun; c.proxS = proxS; c.proximity = proximity; c.presentRun = presentRun
        c.presentS = presentS
        c.wx = wx; c.wy = wy; c.memId = memId; c.memNamed = memNamed; c.memApproach = memApproach
        c.memDanger = memDanger; c.shape = shape; c.depthM = depthM; c.depthOn = depthOn; c.depthRaw = depthRaw
        c.fromDepth = fromDepth; c.latVel = latVel; c.crossMps = crossMps; c.depthCells = depthCells
        c.lanePartWeak = lanePartWeak; c.lanePart = lanePart; c.mapSource = mapSource; c.mapCells = mapCells
        c.mapWorld = mapWorld; c.imageDl = imageDl; c.solidCorrected = solidCorrected; c.rawDistanceM = rawDistanceM
        c.insideSolid = insideSolid; c.coasting = coasting; c.ghost = ghost; c.held = held; c.mapJudged = mapJudged
        c.faceEdge = faceEdge; c.baseRow = baseRow; c.baseCol = baseCol; c.distSource = distSource
        c.rawDepthM = rawDepthM; c.groundM = groundM; c.srcsel = srcsel; c.trackMotion = trackMotion; c.tree = tree
        c.unstable = unstable; c.jumped = jumped; c.fullRef = fullRef; c.predV = predV; c.wcourse = wcourse
        c.courseSrc = courseSrc; c.followed = followed; c.own = own; c.ownOk = ownOk; c.ownClosing = ownClosing
        c.nearPass = nearPass; c.fromSide = fromSide; c.robust = robust; c.robustM = robustM; c.robustLat = robustLat
        return c
    }
}

// py: engine/core/types.py:Track
public nonisolated final class Track: @unchecked Sendable {
    public var id: Int
    public var group: String
    public var className: String
    public var box: ItemBox
    public var lastT: Double
    public var firstT: Double
    public var lastDistance: Double
    public var lastLateral: Double
    /// (t, contact row) samples.
    public var history: [(Double, Double)] = []
    public var closing: Double?
    public var moving: Bool?
    public var dangerDone = false
    public var finalDone = false
    public var featureDone = false
    public var thinDone = false
    public var contactS: Double?
    public var presentRun = 0
    /// v26.6.11: when the present run started (`presentS` = now - this).
    public var presentT0: Double?
    public var role = "none"
    public var roleRun = 0
    /// v26.6.11: when the track started holding `role`.
    public var roleT0: Double?
    public var memId: Int?
    public var linkedT = 0.0
    public var underLast: Double?
    public var underFired = false
    public var dhist: [(Double, Double)] = []
    /// (t, lateral m, distance m, heading deg).
    public var lhist: [[Double?]] = []
    public var lpStrongT: Double?
    public var lanePart = false
    public var alongS: Double?
    public var alongT = 0.0
    public var featureFrames = 0
    /// v26.6.11: ... in seconds (the sum of the gaps between those frames, a gap capped at 1 s).
    public var featureS = 0.0
    public var featureLastT: Double?
    public var approachDone = false
    public var mstate: String?
    public var proxRun = 0
    /// v26.6.11: when the proximity run started.
    public var proxT0: Double?
    public var contextSeen = false
    public var ghostSrc: Item?
    public var ghostT0: Double?
    public var stillT0: Double?
    public var dPrev: Double?
    public var dPrevT = -Double.infinity
    public var dfPrev: Double?
    public var dfPrevT = -Double.infinity
    public var jumpT = -Double.infinity
    /// (distance m, clock quarter, steps, t) of the last danger phrase.
    public var said: [Double]?

    /// v26.4.9: a copy of every field (arrays are values; `ghostSrc` is copied too), for the stage record's snapshot.
    public func copy() -> Track {
        let c = Track(id: id, group: group, className: className, box: box, lastT: lastT, firstT: firstT,
                      lastDistance: lastDistance, lastLateral: lastLateral, lanePart: lanePart)
        c.history = history; c.closing = closing; c.moving = moving; c.dangerDone = dangerDone; c.finalDone = finalDone
        c.featureDone = featureDone; c.thinDone = thinDone; c.contactS = contactS; c.presentRun = presentRun
        c.presentT0 = presentT0; c.role = role; c.roleRun = roleRun; c.roleT0 = roleT0; c.memId = memId
        c.linkedT = linkedT; c.underLast = underLast; c.underFired = underFired; c.dhist = dhist; c.lhist = lhist
        c.lpStrongT = lpStrongT; c.alongS = alongS; c.alongT = alongT; c.featureFrames = featureFrames
        c.featureS = featureS; c.featureLastT = featureLastT; c.approachDone = approachDone; c.mstate = mstate
        c.proxRun = proxRun; c.proxT0 = proxT0; c.contextSeen = contextSeen; c.ghostSrc = ghostSrc?.copy()
        c.ghostT0 = ghostT0; c.stillT0 = stillT0; c.dPrev = dPrev; c.dPrevT = dPrevT; c.dfPrev = dfPrev
        c.dfPrevT = dfPrevT; c.jumpT = jumpT; c.said = said
        return c
    }

    public init(id: Int, group: String, className: String, box: ItemBox, lastT: Double, firstT: Double,
                lastDistance: Double, lastLateral: Double, lanePart: Bool = false) {
        self.id = id; self.group = group; self.className = className; self.box = box; self.lastT = lastT
        self.firstT = firstT; self.lastDistance = lastDistance; self.lastLateral = lastLateral; self.lanePart = lanePart
    }
}
