//
//  Policy.swift
//  HackEye
//
//  engine/speech/policy.py: `SpeechPolicy` (HKA26.2 S6): state, priorities, one phrase per frame (`step`) and the
//  predictive-speech helpers. The mixins are in PolicyText.swift (text, context, walls) and PolicyMovers.swift.
//

import Foundation

/// A speech event (`dict` in the Lab): kept by reference because a later frame may continue its text (`noCut` merges).
public nonisolated final class SpeechEvent: @unchecked Sendable {
    public var d = JSONObject()
    public init() {}
    public var json: JSONValue { .object(d) }
    public subscript(_ k: String) -> JSONValue? {
        get { d[k] }
        set { d[k] = newValue }
    }
    public var text: String { d["text"]?.string ?? "" }
}

// py: engine/speech/policy.py:SpeechPolicy
public nonisolated final class SpeechPolicy: @unchecked Sendable {
    public typealias Tracks = OrderedMap<Int, Track>
    typealias View = (Item?) -> Item?
    typealias Parts = [([Item], String)]

    /// The time of the last rule-9b mute (only the pipeline's log line reads it).
    public var rule9bT: Double?
    static let labelCooldownS = 5.0

    public let cfg: JSONValue
    let forgetS: Double
    let finalSteps: Double
    /// `roles.confirmS` (v26.6.11, was `confirmFrames`): seconds a role must hold before it is spoken.
    public var confirmS: Double
    let maxItems: Int, maxEntries: Int
    let thinRearmS: Double, featureGapS: Double, featureNewSteps: Double
    /// Our own walking, in steps (set by the driver).
    public var travelSteps = 0.0
    let landmarks: Set<String>
    var thinArmed = true
    var lastThinSeen = -Double.infinity
    let thinRange: (Double, Double)
    var dangerFirst: [Int: Double] = [:]
    let motionWaitS: Double, motionWaitSteps: Double
    var lastT: Double?, lastPrioT: Double?, lastDangerT: Double?, lastSayT: Double?
    /// The last frame with a collision beep driver (set by the driver).
    public var lastBeepT: Double?
    let afterDangerS: Double
    /// Context label (family) -> last seen.
    var memory = OrderedMap<String, Double>()
    var pendingSince = OrderedMap<String, Double>()
    var featureLabelT: [String: (Double, Double)] = [:]
    var dangerLabelT: [String: Double] = [:]
    var surfacePending: (String, String)?
    let contextSpeak: Set<String>
    var summary = true
    var firstSummary = true
    var summarySince: Double?
    /// Object permanence (v26.1.7); set by the driver.
    public var world: WorldMemory?
    /// The user stands still; set by the driver each frame.
    public var stationary = false
    /// v26.2.11 `speech.predictive`: say the position the item has when the phrase ends.
    public var predCfg: JSONValue = .null
    public let predOn: Bool
    let predLatency: Double, predWps: Double, predMinSteps: Double, predPassed: Double, predMaxAdv: Double
    let predClockHold: Int
    public let predMeasFloor: Double
    /// The measured ego speed (static witnesses' closing speed), set by the driver.
    public var egoMeas: Double?
    let laneHalf: Double
    let minVoice: Double
    let zoneOn: Bool, zoneClasses: Set<String>, zoneHalf: Double
    let reannOn: Bool, reannQuarters: Int, reannSteps: Double, reannGapS: Double
    let colocM: Double
    let knownOn: Bool, knownS: Double, knownRelS: Double, knownM: Double, knownSteps: Double, knownQuarters: Int
    let knownClasses: Set<String>
    /// The last frame a wall phrase was held back (followed / known).
    public var quietT = -Double.infinity
    var quietSlot = Set<Int>()
    struct KnownWall { var t: Double; var fam: String; var wx: Double; var wy: Double; var steps: Double; var q: Int; var sup: Double? }
    var knownWalls: [KnownWall] = []
    public let awayOn: Bool
    let awayCfg: JSONValue
    struct AwayState {
        var colT = -Double.infinity, danQ = 0, stillT0: Double?, leaveT0: Double?, firedT = -Double.infinity
        var staticAtLeave: Bool?
    }
    var awayState = OrderedMap<Int, AwayState>()
    var awayWarnedT: [Int: Double] = [:]
    /// The sound profile's speechRate (set by the driver).
    public var speechRate = 1.0
    /// Our ground speed (m/s), nil = unknown (no prediction); set by the driver each frame.
    public var egoU: Double?
    /// v26.5.1: the walking axis the spoken clock is relative to (set by `tracking_coast`).
    public var walkYaw = 0.0
    public var predStats: (phrases: Int, changed: Int, dropped: Int) = (0, 0, 0)
    public var blockedSpot: (Double, Double)?
    public var blockedCfg: JSONValue = .object(JSONObject())
    public var blockedDup = false
    public var nocutOn = false
    let nocutMargin: Double, nocutMaxS: Double, nocutMergeS: Double, nocutStretch: Double
    /// `speech.noCut.unspoken` (v26.6.0): a merged continuation is exported as `unspoken`, not in `text`.
    let unspokenOn: Bool
    final class OpenFeature { var ev: SpeechEvent; var t: Double; var along: Double; var end: Double
        init(ev: SpeechEvent, t: Double, along: Double, end: Double) { self.ev = ev; self.t = t; self.along = along; self.end = end } }
    var openFeature: OpenFeature?
    var queued: SpeechEvent?
    var waitS = 0.0
    var speakingUntil = -Double.infinity
    public var samewallOn = false
    let samewallM: Double, samewallS: Double, samewallSteps: Double, samewallQuarters: Int, samewallRelS: Double
    var wallSpots: [(Double, Double, Double, Double, Double)] = []
    public var sidebeepOn = false
    public let sidebeepCfg: JSONValue
    /// Track id -> when its soft beep was due (read by the driver).
    public var sideBeeps: [Int: Double] = [:]
    public var takeOn = false
    /// A blockage ready to be said now (world point), set by the driver.
    public var blockedPending: (Double, Double)?
    public var takeT = -Double.infinity
    public let silentCfg: JSONValue
    public var worldSpeed: [Int: Double] = [:]
    public var thinDefer = false
    public var silentOn = false
    public var motionOn: Bool
    let moAgainSteps: Double, moAgainGap: Double
    let cutCfg: JSONValue, robustCfg: JSONValue, aheadCfg: JSONValue
    struct MoverState {
        var outT = -Double.infinity, outSince: Double?, cutRun = 0, cutT0: Double?, cutFired = -Double.infinity
        var aheadT0: Double?, aheadDone = false, aheadFired = -Double.infinity
    }
    var moverState = OrderedMap<Int, MoverState>()
    public var awayWarnedOn = false

    static let stateWords = ["standing": "standing", "stopped": "stopped", "receding": "moving away", "approach": "approaching"]

    // py: engine/speech/policy.py:SpeechPolicy.__init__
    public init(_ config: JSONValue = .object(JSONObject())) {
        let c = config["speech"]
        cfg = c
        forgetS = config["contextMemory"]["forgetAfterSeconds"].double ?? 30.0
        let roles = config["roles"]
        finalSteps = roles["finalSteps"].double ?? 0
        confirmS = roles["confirmS"].double ?? 0.15  // v26.6.11: the Swift default follows the config (Lab code default 0.0)
        maxItems = c["contextMaxItems"].int ?? 1
        maxEntries = c["maxEntries"].int ?? 3
        thinRearmS = c["thinRearmSeconds"].double ?? 8.0
        featureGapS = c["featureLabelGapSeconds"].double ?? 6.0
        featureNewSteps = c["featureNewCrossingSteps"].double ?? 5.0
        landmarks = Set(config["classes"]["landmark"].strings ?? [])
        thinRange = (roles["thinNoticeSteps"].double ?? 15, roles["thinNoticeLateralM"].double ?? 2.5)
        motionWaitS = c["peopleMotionWaitSeconds"].double ?? 1.5
        motionWaitSteps = c["peopleMotionWaitSteps"].double ?? 6
        afterDangerS = roles["contextAfterDangerSeconds"].double ?? 0.0
        contextSpeak = Set(config["contextSpeak"].strings ?? [])
        let pr = c.section("predictive")
        predCfg = pr
        predOn = pr["enabled"].bool ?? false
        predLatency = pr["startLatencyS"].double ?? 0.2
        predWps = pr["wordsPerSecond"].double ?? 2.8
        predMinSteps = pr["minSteps"].double ?? 1
        predPassed = pr["passedM"].double ?? 0.3
        predMaxAdv = pr["maxAdvanceM"].double ?? 0.0
        predClockHold = pr["clockHoldQuarters"].int ?? 0
        predMeasFloor = pr["measuredFloor"].double ?? 0.0
        laneHalf = config["geometry"]["laneHalfWidthM"].double ?? 0
        minVoice = c["minVoiceSteps"].double ?? 0
        let zo = c.section("zoneOnly")
        zoneOn = zo["enabled"].bool ?? false
        zoneClasses = Set(zo["classes"].strings ?? [])
        zoneHalf = zo["halfWidthM"].double ?? 0.0
        let ra = c.section("reannounce")
        reannOn = ra["enabled"].bool ?? false
        reannQuarters = ra["clockQuarters"].int ?? 4
        reannSteps = ra["growSteps"].double ?? 3.0
        reannGapS = ra["minGapS"].double ?? 1.0
        colocM = c["colocatedM"].double ?? 0.0
        let kw = c.section("knownWall")
        knownOn = kw["enabled"].bool ?? false
        knownS = kw["windowS"].double ?? 30.0
        knownRelS = kw["relativeS"].double ?? 12.0
        knownM = kw["worldM"].double ?? 2.0
        knownSteps = kw["steps"].double ?? 1.5
        knownQuarters = kw["quarters"].int ?? 1
        knownClasses = Set(config.section("beeps").section("follow")["classes"].strings ?? [])
        let aw = c.section("away")
        awayOn = aw["enabled"].bool ?? false
        awayCfg = aw
        let nc = c.section("noCut")
        nocutMargin = nc["marginS"].double ?? 0.3
        nocutMaxS = nc["maxHoldS"].double ?? 1.5
        nocutMergeS = nc["mergeS"].double ?? 0.0
        nocutStretch = nc["stretchSteps"].double ?? 4.0
        unspokenOn = nc["unspoken"].bool ?? false
        let sw = c.section("sameWall")
        samewallM = sw["worldM"].double ?? 2.5
        samewallS = sw["holdS"].double ?? 30.0
        samewallSteps = sw["steps"].double ?? 2.5
        samewallQuarters = sw["quarters"].int ?? 2
        samewallRelS = sw["relativeS"].double ?? 30.0
        sidebeepCfg = c.section("sideBeep")
        blockedCfg = config.section("blocked")
        silentCfg = c.section("silent")
        let mo = config.section("motion")
        motionOn = mo["enabled"].bool ?? false
        moAgainSteps = mo["againSteps"].double ?? 2.0
        moAgainGap = mo["againGapS"].double ?? 1.5
        cutCfg = mo.section("cut")
        robustCfg = mo.section("robust")
        aheadCfg = mo.section("ahead")
    }

    var rate: Double { max(predWps * speechRate, 1e-6) }

    // MARK: predictive speech (v26.2.11)

    /// The item as it is SPOKEN now: a mover with an established robust approach at its fitted distance.
    // py: engine/speech/policy.py:SpeechPolicy._spoken
    func spoken(_ it: Item) -> Item {
        guard it.robust == "approach", let rm = it.robustM, it.steps > 0, it.distanceM > 1e-6 else { return it }
        let c = it.copy()
        c.distanceM = rm; c.steps = rm * it.steps / it.distanceM
        return c
    }

    /// The item as it is `dt` seconds from now; nil = passed.
    // py: engine/speech/policy.py:SpeechPolicy._view
    func view(_ it0: Item, _ dt: Double) -> Item? {
        var it = it0
        let rob = it.robust == "approach" && it.robustM != nil && it.closing != nil
        if rob { it = spoken(it) }
        var u = (egoU ?? 0.0) == 0 ? 0.0 : egoU!
        if rob {
            u = max(it.closing ?? 0.0, 0.0)
        } else if predMeasFloor > 0, let em = egoMeas {
            u = min(u, max(em, predMeasFloor * u))
        }
        var vf = 0.0, vr = 0.0
        if let pv = it.predV, !rob { vf = pv[0]; vr = pv[1] }
        let f0 = it.distanceM
        var f = f0 + (vf - u) * dt
        let r = it.lateralM + vr * dt
        if rob && predMaxAdv > 0 { f = max(f, f0 - predMaxAdv) }
        if f < predPassed { return nil }
        if predMaxAdv > 0 && f0 - f > predMaxAdv { f = f0 - predMaxAdv }
        var bearing = degrees(atan2(r, f))
        var cq = Clock.clockQuarter(bearing - walkYaw)
        if predClockHold > 0 && abs(cq - it.clockQ) > predClockHold {
            cq = it.clockQ
            bearing = it.bearing
        }
        let steps = f0 > 1e-6 ? it.steps * f / f0 : it.steps
        let c = it.copy()
        c.distanceM = f; c.lateralM = r; c.bearing = bearing; c.clock = Clock.clockFromBearing(bearing - walkYaw)
        c.clockQ = cq; c.clockText = Clock.clockText(cq); c.steps = max(steps, predMinSteps)
        return c
    }

    /// A beeping item this close is left out of the phrase (the beeps say it); nil = dropped.
    // py: engine/speech/policy.py:SpeechPolicy._voice
    func voice(_ it: Item?) -> Item? {
        guard let it, minVoice > 0 else { return it }
        if it.collision && (it.role == "danger" || it.role == "final") && Double(Self.n(it.steps)) <= minVoice + 1e-9 { return nil }
        return it
    }

    // py: engine/speech/policy.py:SpeechPolicy._reannounce
    func reannounce(_ t: Double, _ it: Item, _ tr: Track) -> Bool {
        guard reannOn, it.group == "static", it.speak, it.collision, tr.dangerDone, let said = tr.said else { return false }
        let q0 = said[1], s0 = said[2], t0 = said[3]
        if t - t0 < reannGapS - 1e-9 { return false }
        return abs(Double(it.clockQ) - q0) >= Double(reannQuarters) || it.steps - s0 >= reannSteps
    }

    // py: engine/speech/policy.py:SpeechPolicy._closing_again
    func closingAgain(_ t: Double, _ it: Item, _ tr: Track) -> Bool {
        guard motionOn && it.nearPass && it.speak else { return false }
        var ref: (Double, Double)?
        if mem, let mid = it.memId { ref = world?.saidAt(mid) }
        if ref == nil && tr.dangerDone, let s = tr.said { ref = (s[2], s[3]) }
        guard let ref else { return false }
        return ref.0 - it.steps >= moAgainSteps - 1e-9 && t - ref.1 >= moAgainGap - 1e-9
            && Self.kind(it, "danger") == "approach"
    }

    // py: engine/speech/policy.py:SpeechPolicy._zone_ok
    func zoneOk(_ it: Item) -> Bool {
        !zoneOn || !zoneClasses.contains(it.className) || it.collision || abs(it.lateralM) <= zoneHalf
    }

    // py: engine/speech/policy.py:SpeechPolicy._covers_blockage
    func coversBlockage(_ it: Item) -> Bool {
        guard blockedDup, let sp = blockedSpot else { return false }
        return (blockedCfg["solidClasses"].strings ?? []).contains(it.className)
            && hypot(it.wx - sp.0, it.wy - sp.1) <= (blockedCfg["sameSpotM"].double ?? 3.0)
    }

    // py: engine/speech/policy.py:SpeechPolicy._solid
    func solid(_ it: Item) -> Bool {
        it.group == "static" && (blockedCfg["solidClasses"].strings ?? []).contains(it.className)
    }

    // py: engine/speech/policy.py:SpeechPolicy._takes_blockage
    func takesBlockage(_ it: Item) -> Bool {
        guard takeOn, let bp = blockedPending, solid(it) else { return false }
        return hypot(it.wx - bp.0, it.wy - bp.1) <= (blockedCfg["sameSpotM"].double ?? 3.0)
    }

    /// The steps the blockage phrase says, and the `predicted` info (nil when the prediction is off).
    // py: engine/speech/policy.py:SpeechPolicy.blocked_steps
    public func blockedSteps(_ blk: JSONValue, _ stepLen: Double, _ bcfg: JSONValue) -> (Double, JSONValue?) {
        var ref = blk["cfwd"].double ?? 0
        if (bcfg["distanceFrom"].string ?? "centroid") == "near", let nm = blk["nearM"].double { ref = nm }
        let now = ref / stepLen
        guard bcfg["predictive"].truthy && predOn, let u0 = egoU else { return (now, nil) }
        let head = blockedText(blk, now, bcfg).components(separatedBy: ", continues")[0]
        let dt = predLatency + Double(Self.words(head)) / rate
        var u = u0
        if predMeasFloor > 0, let em = egoMeas { u = min(u, max(em, predMeasFloor * u)) }
        var adv = u * dt
        if predMaxAdv > 0 { adv = min(adv, predMaxAdv) }
        let steps = max((ref - adv) / stepLen, predMinSteps)
        let info = jobj([
            ("dt", jnum(pyRound(dt, 2))),
            ("phraseS", jnum(pyRound(predLatency + Double(Self.words(blockedText(blk, steps, bcfg))) / rate, 2))),
            ("steps", jint(Self.n(steps))), ("stepsNow", jint(Self.n(now))),
            ("fwd", jnum(pyRound(max(ref - adv, 0.0), 2))), ("advanceM", jnum(pyRound(adv, 2))),
        ])
        return (steps, info)
    }

    // py: engine/speech/policy.py:SpeechPolicy._merge_into_feature
    func mergeIntoFeature(_ t: Double, _ pendD: [Item]) -> OpenFeature? {
        guard let of = openFeature, nocutOn, !pendD.isEmpty, let ls = lastSayT, abs(ls - of.t) <= 1e-9,
              !(t - of.t > max(nocutMergeS, of.end - of.t)), !(t < of.t) else { return nil }
        for i in pendD {
            if i.nearPass || i.fast || (i.collision && i.steps <= finalSteps) { return nil }
            if abs(travelSteps + i.steps - of.along) > nocutStretch { return nil }
        }
        return of
    }

    // py: engine/speech/policy.py:SpeechPolicy._same_wall
    func sameWall(_ t: Double, _ it: Item) -> Bool {
        guard samewallOn, !it.collision, knownClasses.contains(it.className) else { return false }
        return wallSpots.contains { w in
            t - w.0 <= samewallS
                && (hypot(it.wx - w.1, it.wy - w.2) <= samewallM
                    || (t - w.0 <= samewallRelS && abs(it.steps - w.3) <= samewallSteps
                        && abs(Double(it.clockQ) - w.4) <= Double(samewallQuarters)))
        }
    }

    // py: engine/speech/policy.py:SpeechPolicy._side_beep
    func sideBeep(_ it: Item) -> Bool {
        let sb = sidebeepCfg
        guard sidebeepOn, !summary, it.group == "static", it.role == "context",
              (sb["classes"].strings ?? []).contains(it.className),
              abs(it.lateralM) <= (sb["lateralM"].double ?? 2.5) else { return false }
        let limit = sb["steps"].double ?? 2.0
        if predOn && egoU != nil {
            guard let v = view(it, predLatency + 5 / rate) else { return true }
            return Double(Self.n(v.steps)) <= limit + 1e-9
        }
        return it.steps <= limit
    }

    // py: engine/speech/policy.py:SpeechPolicy._silent
    func silent(_ it: Item) -> Bool {
        let sl = silentCfg
        guard silentOn else { return false }
        if it.group == "moving" {
            if it.robust == "recede" { return true }
            if !(sl["movers"].bool ?? true) || it.collision || it.nearPass { return false }
            if abs(it.lateralM) <= laneHalf + (sl["moverLateralMarginM"].double ?? 0.7) { return false }
            return it.receding || (it.moving == true && !it.approaching
                                   && (it.closing == nil || it.closing! <= (sl["notClosingMps"].double ?? 0.2)))
        }
        if it.group == "static" && it.role == "context" && (sl["staticLateralM"].double ?? 0.0) > 0 {
            return abs(it.lateralM) > sl["staticLateralM"].double! && (sl["staticClasses"].strings ?? []).contains(it.className)
        }
        return false
    }

    /// (text, predicted info) of a phrase; see policy.py.
    // py: engine/speech/policy.py:SpeechPolicy._compose
    func compose(_ build: (View) -> Parts, _ lead: Item?, _ wrap: ((String) -> String)? = nil) -> (String?, JSONObject?) {
        let wrap = wrap ?? { $0 }
        let parts = build { [self] it in voice(it.map(spoken)) }
        let text = parts.isEmpty ? nil : wrap(parts.map(\.1).joined(separator: ", "))
        guard predOn, egoU != nil, let text else { return (text, nil) }
        var dts: [ObjectIdentifier: Double] = [:]
        var words = 0
        var order: [ObjectIdentifier] = []
        var byId = OrderedMap<ObjectIdentifier, Item>()
        for (grp, seg) in parts {
            words += Self.words(seg)
            for it in grp {
                let k = ObjectIdentifier(it)
                dts[k] = predLatency + Double(words) / rate
                order.append(k)
                byId[k] = it
            }
        }
        let phraseS = predLatency + Double(words) / rate
        let wait = waitS
        var views: [ObjectIdentifier: Item?] = [:]
        for (k, it) in byId.items { views[k] = view(it, dts[k]! + wait) }
        let parts2 = build { [self] it in
            guard let it else { return voice(nil) }
            if let v = views[ObjectIdentifier(it)] { return voice(v) }
            return voice(it)
        }
        let text2 = parts2.isEmpty ? nil : wrap(parts2.map(\.1).joined(separator: ", "))
        predStats.phrases += 1
        predStats.dropped += views.values.filter { $0 == nil }.count
        if text2 != text { predStats.changed += 1 }
        var info = JSONObject()
        let leadK = lead.map(ObjectIdentifier.init)
        info["dt"] = jnum(pyRound(leadK.flatMap { dts[$0] } ?? phraseS, 2))
        info["phraseS"] = jnum(pyRound(phraseS, 2))
        info["textNow"] = .string(text)
        if order.count > 1 { info["dts"] = .array(order.map { jnum(pyRound(dts[$0]!, 2)) }) }
        if let leadK, let vv = views[leadK], let v = vv {
            info["steps"] = jint(Self.n(v.steps))
            info["clock"] = .string(v.clockText)
            info["fwd"] = jnum(pyRound(v.distanceM, 2))
            info["right"] = jnum(pyRound(v.lateralM, 2))
        }
        return (text2, info)
    }

    // py: engine/speech/policy.py:SpeechPolicy._with_prediction
    func withPrediction(_ ev: SpeechEvent, _ info0: JSONObject?, _ lead: Item?) -> SpeechEvent {
        guard var info = info0 else { return ev }
        if let lead { info["stepsNow"] = jint(Self.n(lead.steps)) }
        var p = JSONObject()
        for k in ["dt", "phraseS", "dts", "steps", "clock", "fwd", "right", "stepsNow", "textNow"] {
            if let v = info[k] { p[k] = v }
        }
        ev["predicted"] = .object(p)
        return ev
    }

    // py: engine/speech/policy.py:SpeechPolicy._feature_allowed
    func featureAllowed(_ t: Double, _ it: Item) -> Bool {
        let over = cfg["featureLabelOverrides"][it.className]
        guard let last = featureLabelT[it.label], t - last.0 < (over["gapSeconds"].double ?? featureGapS) else { return true }
        return abs(travelSteps + it.steps - last.1) >= (over["newCrossingSteps"].double ?? featureNewSteps)
    }

    // py: engine/speech/policy.py:SpeechPolicy._motion_pending
    func motionPending(_ t: Double, _ it: Item) -> Bool {
        it.people && it.moving == nil && it.egoKnown && it.egoSettled && it.steps > motionWaitSteps
            && t - (dangerFirst[it.trackId] ?? t) < motionWaitS
    }

    // py: engine/speech/policy.py:SpeechPolicy._danger_recent
    func dangerRecent(_ t: Double) -> Bool {
        guard let last = [lastDangerT, lastBeepT].compactMap({ $0 }).max() else { return false }
        return t - last < afterDangerS - 1e-9
    }

    // py: engine/speech/policy.py:SpeechPolicy._gap_ok
    public func gapOk(_ t: Double, priority: Bool = false, danger: Bool = false, urgent: Bool = false) -> Bool {
        var gap = cfg["globalMinGapSeconds"].double ?? 0
        if danger {
            gap = min(gap, cfg["priorityMinGapSeconds"].double ?? gap)
            if urgent { return lastSayT == nil || t - lastSayT! >= gap - 1e-9 }
            return lastDangerT == nil || t - lastDangerT! >= gap - 1e-9
        }
        if priority {
            gap = min(gap, cfg["priorityMinGapSeconds"].double ?? gap)
            return lastPrioT == nil || t - lastPrioT! >= gap - 1e-9
        }
        return lastT == nil || t - lastT! >= gap - 1e-9
    }

    // py: engine/speech/policy.py:SpeechPolicy._event
    @discardableResult
    public func event(_ t: Double, _ role: String, _ text: String, _ it: Item?, _ urgency: String = "none") -> SpeechEvent {
        lastT = t
        if !text.isEmpty {
            lastSayT = t
            speakingUntil = t + predLatency + Double(Self.words(text)) / rate + nocutMargin
        }
        if ["danger", "final", "feature"].contains(role) { lastPrioT = t }
        if role == "danger" || role == "final" { lastDangerT = t }
        let ev = SpeechEvent()
        ev["t"] = jnum(pyRound(t, 4))
        ev["type"] = .string("speech")
        ev["role"] = .string(role)
        ev["text"] = .string(text)
        ev["trackId"] = it.map { jint($0.trackId) } ?? .null
        ev["urgency"] = .string(urgency)
        ev["clock"] = it.map { jint($0.clock) } ?? .null
        ev["clockText"] = it.map { .string($0.clockText) } ?? .null
        ev["pan"] = it.map { jnum(pyRound($0.pan, 4)) } ?? jnum(0.0)
        return ev
    }

    /// Records the phrase bookkeeping of a danger item said (or consumed as said).
    private func markDanger(_ tr: Track, _ i: Item, _ t: Double) {
        tr.dangerDone = true
        tr.said = [i.distanceM, Double(i.clockQ), i.steps, t]
    }

    // py: engine/speech/policy.py:SpeechPolicy.step
    public func step(_ t: Double, _ items0: [Item], _ tracks: Tracks, _ surfaceKnown: Bool = true) -> SpeechEvent? {
        if summarySince == nil { summarySince = t }
        if summary && t - summarySince! > EngineSettings.warmupS + 1e-9 && surfaceKnown { summary = false; firstSummary = false }
        let everything = items0
        if everything.contains(where: { $0.thin && $0.steps <= thinRange.0 }) {
            lastThinSeen = t
        } else if !thinArmed && t - lastThinSeen >= thinRearmS {
            thinArmed = true
        }
        let items = items0.filter(\.settled)
        let ok: (Item) -> Bool = { [confirmS] in $0.roleS >= confirmS - 1e-9 }  // confirmed over `confirmS` seconds
        let danger = items.filter { $0.role == "danger" && ok($0) }.stableSorted { $0.steps < $1.steps }
        for i in danger where dangerFirst[i.trackId] == nil { dangerFirst[i.trackId] = t }
        // 1. final: once per track, ignores the global gap
        for it in danger {
            let tr = tracks[it.trackId]!
            if it.urgency == "final" && !tr.finalDone && it.speak && !it.unstable {
                let again = closingAgain(t, it, tr)
                tr.finalDone = true
                markDanger(tr, it, t)
                tr.approachDone = tr.approachDone || Self.kind(it, "final") == "approach"
                tr.thinDone = tr.thinDone || it.thin
                memoryIfSpoken(t, it)
                var mute = seenBefore(it, danger: true) && !again
                let mute9b = !mute && it.group == "static" && !it.thin && tr.contextSeen && !it.memNamed && dangerRecent(t)
                if mute9b { rule9bT = t }
                mute = mute || mute9b || it.followed
                if !mute {
                    register(t, it, tracks, danger: true)
                    if mem, let mid = it.memId { world?.markSaid(mid, it.steps, t) }
                }
                let kind = Self.kind(it, "final")
                let (txt, info) = compose({ [self] v in
                    guard let vi = v(it) else { return [] }
                    return [([it], self.text(kind, vi))]
                }, it)
                let ev = event(t, "final", txt ?? "", it, "final")
                return (mute || txt == nil) ? nil : withPrediction(ev, info, it)
            }
        }
        // 2./3. danger, features and the notice for thin objects, one phrase
        var reann = Set(danger.filter { reannounce(t, $0, tracks[$0.trackId]!) }.map(\.trackId))
        reann.formUnion(danger.filter { closingAgain(t, $0, tracks[$0.trackId]!) }.map(\.trackId))
        reann.formUnion(danger.filter { robustAgain(t, $0, tracks[$0.trackId]!) }.map(\.trackId))
        var pendD = danger.filter { i in
            let tr = tracks[i.trackId]!
            return i.speak && !i.unstable
                && (!tr.dangerDone || (!tr.approachDone && Self.kind(i, "danger") == "approach") || reann.contains(i.trackId))
                && (t - (dangerLabelT[i.label] ?? -Double.infinity) >= Self.labelCooldownS || reann.contains(i.trackId))
                && !motionPending(t, i)
        }
        if pendD.contains(where: { $0.followed || knownClasses.contains($0.className) }) {
            let kept = pendD.filter { !$0.followed && (reann.contains($0.trackId) || !knownWall(t, $0)) }
            if kept.isEmpty && !pendD.isEmpty {
                quietT = t
                let fresh = pendD.filter { !quietSlot.contains($0.trackId) }
                if !fresh.isEmpty {
                    quietSlot.formUnion(fresh.map(\.trackId))
                    event(t, "danger", "", nil)
                    return nil
                }
            }
            pendD = kept
        }
        var takers = pendD.filter(takesBlockage)
        if !takers.isEmpty && gapOk(t, priority: true, danger: true) {
            takeT = t
        } else {
            takers = []
        }
        for i in pendD.filter({ i in takers.contains { $0 === i } || coversBlockage(i) || silent(i) || sameWall(t, i) }) {
            markDanger(tracks[i.trackId]!, i, t)
            register(t, i, tracks, danger: true)
            pendD.removeAll { $0 === i }
        }
        var droppedClose: [Item] = []
        if colocM > 0 && pendD.count > 1 {
            var chosen: [Item] = []
            for i in pendD.stableSorted(by: { $0.distanceM < $1.distanceM }) {
                if i.group == "static" && i.collision && chosen.contains(where: { c in
                    c.group == "static" && c.collision && hypot(i.distanceM - c.distanceM, i.lateralM - c.lateralM) <= colocM
                }) {
                    droppedClose.append(i)
                } else {
                    chosen.append(i)
                }
            }
            if !droppedClose.isEmpty { pendD.removeAll { i in droppedClose.contains { $0 === i } } }
        }
        var pendF = items.filter { i in
            i.role == "feature" && ok(i) && !tracks[i.trackId]!.featureDone && featureAllowed(t, i)
        }.stableSorted { a, b in
            let ka = landmarks.contains(a.className) ? 0 : 1, kb = landmarks.contains(b.className) ? 0 : 1
            return ka != kb ? ka < kb : a.steps < b.steps
        }
        let pendT = items.filter { i in
            i.thin && i.presentS >= confirmS - 1e-9 && !tracks[i.trackId]!.thinDone && i.steps <= thinRange.0
                && abs(i.lateralM) <= thinRange.1 && !stationary && zoneOk(i) && !i.unstable
                && !(thinDefer && i.role == "danger" && !ok(i))
        }
        let inDanger = Set(pendD.map(\.trackId))
        var note = pendT.filter { !inDanger.contains($0.trackId) }
        if colocM > 0 && !note.isEmpty && !pendD.isEmpty {
            let near = note.filter { i in
                i.collision && pendD.contains { c in
                    c.group == "static" && c.collision && c.distanceM <= i.distanceM
                        && hypot(i.distanceM - c.distanceM, i.lateralM - c.lateralM) <= colocM
                }
            }
            if !near.isEmpty {
                droppedClose.append(contentsOf: near)
                note.removeAll { i in near.contains { $0 === i } }
            }
        }
        if !thinArmed {
            for i in note { register(t, i, tracks, named: false) }
            note = []
        }
        let retro = mergeIntoFeature(t, pendD)
        if retro != nil { pendF = []; note = [] }
        if !pendD.isEmpty || !pendF.isEmpty || !note.isEmpty {
            var wait = 0.0
            if !pendD.isEmpty && nocutOn && t < speakingUntil
                && !pendD.contains(where: { $0.nearPass || $0.fast || ($0.collision && $0.steps <= finalSteps) }) {
                wait = min(speakingUntil - t, nocutMaxS)
            }
            let q = queued
            let merge = nocutOn && q != nil && t <= (q!["t"]?.double ?? 0) + 0.1
            if let retro {
                wait = (retro.t - t) + Double(Self.words(retro.ev.text)) / rate
            } else if merge, let q {
                wait = ((q["t"]?.double ?? 0) - t) + Double(Self.words(q.text)) / rate
            } else if !gapOk(t, priority: true, danger: !pendD.isEmpty, urgent: motionOn && pendD.contains(where: \.nearPass)) {
                return nil
            }
            for i in droppedClose {
                let tr = tracks[i.trackId]!
                tr.dangerDone = true
                tr.thinDone = tr.thinDone || i.thin
                tr.said = [i.distanceM, Double(i.clockQ), i.steps, t]
                register(t, i, tracks, danger: true)
            }
            var entries: [(String, [Item])] = []
            for (kind, pool) in [("danger", pendD), ("feature", pendF)] {
                var keys: [String] = [], byKey: [String: (String, [Item])] = [:]
                for i in pool {
                    let tpl = kind == "danger" ? Self.kind(i, "danger") : "feature"
                    let key = i.label + "\u{0}" + tpl
                    if byKey[key] == nil { keys.append(key); byKey[key] = (tpl, []) }
                    byKey[key]!.1.append(i)
                }
                for k in keys { entries.append(byKey[k]!) }
            }
            var thinKeys: [String] = [], byThin: [String: [Item]] = [:]
            for i in note {
                if byThin[i.label] == nil { thinKeys.append(i.label); byThin[i.label] = [] }
                byThin[i.label]!.append(i)
            }
            let thinGroups = thinKeys.map { byThin[$0]! }.stableSorted { a, b in
                a.map(\.steps).min()! < b.map(\.steps).min()!
            }
            entries.append(contentsOf: thinGroups.map { ("thin", $0) })
            entries = Array(entries.prefix(maxEntries))
            var cover: [Item] = []
            for (kind, grp) in entries {
                if kind == "thin" {
                    for i in grp { tracks[i.trackId]!.thinDone = true }
                    let mine = Set(grp.map(\.trackId))
                    for i in items where i.thin {
                        tracks[i.trackId]!.thinDone = true
                        if mem && i.steps <= thinRange.0 && !mine.contains(i.trackId) { cover.append(i) }
                    }
                    thinArmed = false
                    continue
                }
                for i in grp {
                    let tr = tracks[i.trackId]!
                    if kind == "feature" {
                        tr.featureDone = true
                        featureLabelT[i.label] = (t, travelSteps + i.steps)
                    } else {
                        markDanger(tr, i, t)
                        tr.approachDone = tr.approachDone || kind == "approach"
                        tr.thinDone = tr.thinDone || i.thin
                        dangerLabelT[i.label] = t
                        memoryIfSpoken(t, i)
                    }
                }
            }
            var voiced: [(String, [Item])] = []
            for (kind, grp) in entries {
                let isDanger = kind != "feature" && kind != "thin"
                let vg = grp.filter { i in
                    reann.contains(i.trackId)
                        || !seenBefore(i, named: kind != "thin", approach: kind == "approach", danger: isDanger)
                }
                if !vg.isEmpty {
                    voiced.append((kind, vg))
                    for i in vg {
                        register(t, i, tracks, approach: kind == "approach", danger: isDanger)
                        noteWall(t, i)
                        if isDanger && mem, let mid = i.memId { world?.markSaid(mid, i.steps, t) }
                    }
                }
            }
            for i in cover { register(t, i, tracks, named: false) }
            if voiced.isEmpty {
                event(t, "feature", "", nil)
                return nil
            }
            let lead = voiced.first(where: { $0.0 != "thin" })?.1[0] ?? voiced[0].1[0]
            let build: (View) -> Parts = { [self] v in
                var parts: Parts = []
                for (kind, grp) in voiced {
                    let alive = grp.compactMap { i in v(i).map { (i, $0) } }
                    if !alive.isEmpty { parts.append((alive.map(\.0), self.entry(kind, alive.map(\.1)))) }
                }
                return parts
            }
            waitS = wait
            let (text, info) = compose(build, lead)
            waitS = 0.0
            guard let text else {
                event(t, "feature", "", nil)
                return nil
            }
            if let retro {
                let ev0 = retro.ev
                markUnspoken(ev0, text)
                ev0["text"] = .string("\(ev0.text), \(text)")
                speakingUntil = retro.t + predLatency + Double(Self.words(ev0.text)) / rate + nocutMargin
                retro.end = speakingUntil
                if case .object(var p) = ev0["predicted"] ?? .null {
                    p["phraseS"] = jnum(pyRound(predLatency + Double(Self.words(ev0.text)) / rate, 2))
                    p["merged"] = .string(text)
                    ev0["predicted"] = .object(p)
                }
                ev0["merged"] = .bool(true)
                return nil
            }
            if merge, let q {
                markUnspoken(q, text)
                q["text"] = .string("\(q.text), \(text)")
                speakingUntil = (q["t"]?.double ?? 0) + predLatency + Double(Self.words(q.text)) / rate + nocutMargin
                return nil
            }
            if voiced.contains(where: { $0.0 != "feature" && $0.0 != "thin" }) {
                let ev = withPrediction(event(t + wait, "danger", text, lead, "danger"), info, lead)
                queued = wait > 0 ? ev : nil
                return ev
            }
            let ev = withPrediction(event(t, "feature", text, lead), info, lead)
            if nocutMergeS > 0 && voiced.contains(where: { $0.0 == "feature" }) {
                openFeature = OpenFeature(ev: ev, t: t, along: travelSteps + lead.steps, end: speakingUntil)
            }
            return ev
        }
        if !danger.isEmpty {
            pendingSince = OrderedMap()
            return nil
        }
        // 4. surface
        if let sp = surfacePending {
            if !gapOk(t) { return nil }
            surfacePending = nil
            return event(t, "surface", text("surface", nil, label: sp.1), nil)
        }
        if dangerRecent(t) {
            pendingSince = OrderedMap()
            return nil
        }
        // 5. context
        var pool: [Item]
        if summary {
            pool = everything.filter { $0.roleS >= confirmS - 1e-9 }
            if firstSummary { pool = pool.filter { $0.role == "context" || $0.summaryOk } }
        } else if surfaceKnown {
            pool = items
        } else {
            return nil
        }
        var cands = OrderedMap<String, Item>()
        for it in pool {
            if (it.role == "context" || (summary && firstSummary && it.summaryOk)) && contextSpeak.contains(it.label)
                && zoneOk(it) && !coversBlockage(it) && !silent(it) {
                let key = Self.key(it)
                if sideBeep(it) && !known(key) {
                    memory[key] = t
                    sideBeeps[it.trackId] = t
                    register(t, it, tracks)
                    continue
                }
                if sameWall(t, it) { continue }
                if !known(key) && (cands[key] == nil || it.distanceM < cands[key]!.distanceM) { cands[key] = it }
            }
        }
        for key in pendingSince.keys where !cands.contains(key) { pendingSince[key] = nil }
        for key in cands.keys where pendingSince[key] == nil { pendingSince[key] = t }
        let maxDelay = cfg["contextMaxDelaySeconds"].double ?? 0
        for key in cands.keys where t - pendingSince[key]! > maxDelay + 1e-9 {
            memory[key] = t
            cands[key] = nil
            pendingSince[key] = nil
        }
        if cands.isEmpty || !gapOk(t) { return nil }
        if summary && t - cands.keys.map({ pendingSince[$0]! }).min()! < (cfg["summaryHoldSeconds"].double ?? 0.0) - 1e-9 {
            return nil
        }
        var chosen = Array(cands.keys.stableSorted { cands[$0]!.distanceM < cands[$1]!.distanceM }.prefix(maxItems))
        for key in chosen {
            memory[key] = t
            pendingSince[key] = nil
        }
        summary = false; firstSummary = false
        chosen = chosen.filter { !seenBefore(cands[$0]!) }
        if chosen.isEmpty {
            event(t, "context", "", nil)
            return nil
        }
        for key in chosen { register(t, cands[key]!, tracks) }
        let first = cands[chosen[0]]!
        let groupTpl = cfg["templates"]["contextGroup"].string ?? "{items}"
        let (text, info) = compose({ [self] v in
            chosen.compactMap { k in v(cands[k]!).map { ([cands[k]!], self.text("context", $0)) } }
        }, first, { Self.format(groupTpl, ["items": $0]) })
        guard let text else {
            event(t, "context", "", nil)
            return nil
        }
        return withPrediction(event(t, "context", text, first), info, first)
    }
}

extension SpeechPolicy {
    /// `ev` is about to get `appended` merged into its text (in place, so the timing state stays exact). The phone hands
    /// a phrase to its speech queue the frame it is emitted, so the part merged later is never spoken: the text as
    /// emitted is kept (`spokenText`, set once, written back as `text` by `finish`) and the appended part is `unspoken`.
    // py: engine/speech/policy.py:SpeechPolicy._mark_unspoken
    func markUnspoken(_ ev: SpeechEvent, _ appended: String) {
        guard unspokenOn else { return }
        if ev["spokenText"] == nil { ev["spokenText"] = ev["text"] }
        ev["unspoken"] = .string(ev["unspoken"]?.string.map { "\($0), \(appended)" } ?? appended)
        ev["merged"] = .bool(true)
    }

    /// `export_spoken`: the exported `text` of a merged phrase is what was spoken.
    // py: engine/pipeline/stages.py:export_spoken
    static func exportSpoken(_ events: [SpeechEvent]) {
        for e in events {
            if let spoken = e["spokenText"] {
                e["text"] = spoken
                e["spokenText"] = nil
            }
        }
    }
}
