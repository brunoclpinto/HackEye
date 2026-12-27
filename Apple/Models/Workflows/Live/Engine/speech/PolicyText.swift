//
//  PolicyText.swift
//  HackEye
//
//  The mixins of `SpeechPolicy`: phrases (engine/speech/text.py), context memory (context.py) and the known-wall memory
//  (walls.py), plus the wall-following beep memory (`WallFollow`, `followedWall`).
//

import Foundation

// MARK: - text.py

extension SpeechPolicy {
    /// Python `str.format` for the templates (`{name}` fields only).
    static func format(_ tpl: String, _ kw: [String: String]) -> String {
        var out = ""
        var i = tpl.startIndex
        while i < tpl.endIndex {
            if tpl[i] == "{", let j = tpl[i...].firstIndex(of: "}") {
                let name = String(tpl[tpl.index(after: i)..<j])
                out += kw[name] ?? ""
                i = tpl.index(after: j)
            } else {
                out.append(tpl[i])
                i = tpl.index(after: i)
            }
        }
        return out
    }

    // py: engine/speech/text.py:TextMixin._n
    static func n(_ steps: Double) -> Int { max(1, Int(steps.rounded(.toNearestOrEven))) }

    // py: engine/speech/text.py:TextMixin._join_clocks
    static func joinClocks(_ items: [Item]) -> String {
        var seen = Set<String>(), pairs: [(Int, String)] = []
        for i in items where seen.insert("\(i.clockQ)|\(i.clockText)").inserted { pairs.append((i.clockQ, i.clockText)) }
        let cs = pairs.sorted { $0.0 != $1.0 ? $0.0 < $1.0 : $0.1 < $1.1 }.map(\.1)
        return cs.count == 1 ? cs[0] : cs.dropLast().joined(separator: ", ") + " and " + cs.last!
    }

    // py: engine/speech/text.py:TextMixin._steps_txt
    static func stepsTxt(_ it: Item) -> String? {
        guard it.steps.isFinite else { return nil }
        let k = n(it.steps)
        return k == 1 ? "1 step" : String(k)
    }

    // py: engine/speech/text.py:TextMixin._fmt
    func fmt(_ template: String, _ kw: [String: String?]) -> String {
        var tpl = cfg["templates"][template].string ?? ""
        if (kw["steps"] ?? nil) == nil { tpl = tpl.replacingOccurrences(of: " in {steps}", with: "") }
        return Self.format(tpl, kw.compactMapValues { $0 })
    }

    // py: engine/speech/text.py:TextMixin._text
    func text(_ template: String, _ it: Item?, label: String = "") -> String {
        guard let it else { return Self.format(cfg["templates"][template].string ?? "", ["label": label]) }
        if template == "approach" && it.fast && !it.ownOk {
            return fmt("approachFast", ["label": it.label, "clock": it.clockText, "steps": nil])
        }
        if template == "approach" && !it.fromSide.isEmpty && cfg["templates"]["approachSide"] != .null {
            return fmt("approachSide", ["label": it.label, "clock": it.clockText, "steps": Self.stepsTxt(it), "side": it.fromSide])
        }
        return fmt(template, ["label": it.label, "clock": it.clockText, "steps": Self.stepsTxt(it)])
    }

    // py: engine/speech/text.py:TextMixin._plural
    static func plural(_ label: String) -> String { label.hasSuffix("s") ? label : label + "s" }

    /// The phrase template of an item from its measured motion.
    // py: engine/speech/text.py:TextMixin._kind
    static func kind(_ it: Item, _ base: String) -> String {
        var approach = it.moving == true && !it.receding && (it.approaching || (it.fast && (it.role == "danger" || it.role == "final")))
        if it.ownOk { approach = it.moving == true && it.approaching && !it.receding }
        if approach && (it.egoSettled || it.ownFast) { return "approach" }
        if !it.egoSettled { return base }
        if it.people && it.moving == true && it.receding { return "receding" }
        if it.people && it.moving == false { return it.className == "rider" ? "stopped" : "standing" }
        return base
    }

    // py: engine/speech/text.py:TextMixin._entry
    func entry(_ template: String, _ group: [Item]) -> String {
        var near = group[0]
        for i in group.dropFirst() {
            let a = i.steps.isFinite ? i.steps : .infinity, b = near.steps.isFinite ? near.steps : .infinity
            if a < b { near = i }
        }
        let clocks = Set(group.map(\.clockQ))
        let steps = Self.stepsTxt(near)
        if let word = Self.stateWords[template] {
            if template == "approach" && near.fast && !near.ownOk {
                return fmt("approachFast", ["label": near.label, "clock": Self.joinClocks(group), "steps": nil])
            }
            if template == "approach" && group.count == 1 && !near.fromSide.isEmpty && cfg["templates"]["approachSide"] != .null {
                return fmt("approachSide", ["label": near.label, "clock": Self.joinClocks(group), "steps": steps, "side": near.fromSide])
            }
            if clocks.count == 1 || template == "approach" || template == "receding" {
                return fmt(template, ["label": near.label, "clock": Self.joinClocks(group), "steps": steps])
            }
            return fmt("multi", ["label": "\(near.label) \(word)", "clocks": Self.joinClocks(group), "steps": steps])
        }
        if template == "thin" {
            let label = group.count > 1 ? Self.plural(near.label) : near.label
            return fmt("thinNotice", ["label": label, "clocks": Self.joinClocks(group), "steps": steps])
        }
        if clocks.count == 1 { return text(template, near) }
        return fmt("multi", ["label": near.label, "clocks": Self.joinClocks(group), "steps": steps])
    }

    /// "sidewalk blocked at 12 in 5, continues 11:15" / "wall blocking at 12:15 in 9".
    // py: engine/speech/text.py:TextMixin.blocked_text
    public func blockedText(_ blk: JSONValue, _ steps: Double, _ bcfg: JSONValue) -> String {
        let tpl = bcfg["templates"]
        let k = Self.n(steps)
        let st = k == 1 ? "1 step" : String(k)
        let free = blk["free"].truthy && blk["clock"].truthy
        let blocker = blk["blocker"].string
        let label: String, key: String
        if blocker == nil || (bcfg["walkwayBlockers"].strings ?? []).contains(blocker!) {
            label = blk["walkway"].truthy ? (blk["walkway"].string ?? "") : (blk["label"].string ?? "")
            key = free ? "free" : "none"
        } else {
            label = bcfg["blockerLabels"][blocker!].string ?? "obstacle"
            key = free ? "blocker" : "blockerNone"
        }
        let t = tpl[key].string ?? tpl[free ? "free" : "none"].string ?? ""
        return Self.format(t, ["label": label, "clock": blk["blockClock"].string ?? "", "free": blk["clock"].string ?? "None",
                               "steps": st])
    }

    // py: engine/speech/text.py:TextMixin._words
    static func words(_ text: String) -> Int {
        text.replacingOccurrences(of: ",", with: " ").split(whereSeparator: { $0 == " " || $0 == "\n" || $0 == "\t" }).count
    }
}

// MARK: - context.py

extension SpeechPolicy {
    /// A path change: a new view, context memory cleared.
    // py: engine/speech/context.py:ContextMixin.clear_context
    public func clearContext(_ t: Double?) {
        memory = OrderedMap()
        pendingSince = OrderedMap()
        thinArmed = true
        firstSummary = false
        summary = true; summarySince = t
    }

    // py: engine/speech/context.py:ContextMixin._key
    static func key(_ it: Item) -> String { it.family.isEmpty ? it.label : it.family }

    // py: engine/speech/context.py:ContextMixin._known
    func known(_ key: String) -> Bool { memory.contains(key) }

    // py: engine/speech/context.py:ContextMixin._mem
    var mem: Bool { world?.active ?? false }

    // py: engine/speech/context.py:ContextMixin._seen_before
    func seenBefore(_ it: Item, named: Bool = true, approach: Bool = false, danger: Bool = false) -> Bool {
        if danger { return mem && it.memId != nil && it.memDanger && (it.memApproach || !approach) }
        return mem && it.memId != nil && (it.memNamed || !named) && (it.memApproach || !approach)
    }

    // py: engine/speech/context.py:ContextMixin._register
    func register(_ t: Double, _ it: Item, _ tracks: Tracks, named: Bool = true, approach: Bool = false, danger: Bool = false) {
        if named && samewallOn && knownClasses.contains(it.className) {
            wallSpots = wallSpots.filter { t - $0.0 <= samewallS }
            wallSpots.append((t, it.wx, it.wy, it.steps, Double(it.clockQ)))
        }
        guard mem, let world else { return }
        if it.memId == nil {
            it.memId = world.add(it, t, named: named)
            tracks[it.trackId]!.memId = it.memId
        }
        let mid = it.memId!
        var e = world.entries[mid]!
        e.named = e.named || named
        e.approach = e.approach || approach
        e.danger = e.danger || danger
        world.entries[mid] = e
        it.memNamed = e.named; it.memApproach = e.approach; it.memDanger = e.danger
    }

    // py: engine/speech/context.py:ContextMixin.observe_context
    public func observeContext(_ t: Double, _ keys: Set<String>) {
        for k in keys where memory.contains(k) { memory[k] = t }
        for k in memory.keys where t - memory[k]! > forgetS { memory[k] = nil }
    }

    // py: engine/speech/context.py:ContextMixin.surface_adopted
    public func surfaceAdopted(_ old: String?, _ new: String, _ surfaces: JSONValue, _ announce: Bool) {
        guard announce else { return }
        let groups = Set(surfaces["announceGroups"].strings ?? [])
        if groups.contains(new) || (old.map(groups.contains) ?? false) {
            surfacePending = (new, surfaces["groups"][new]["label"].string ?? "")
        }
    }

    // py: engine/speech/context.py:ContextMixin.memory_if_spoken
    func memoryIfSpoken(_ t: Double, _ it: Item) {
        if contextSpeak.contains(it.label) { memory[Self.key(it)] = t }
    }
}

// MARK: - walls.py

extension SpeechPolicy {
    // py: engine/speech/walls.py:WallsMixin.note_wall
    public func noteWall(_ t: Double, _ it: Item) {
        guard knownOn, knownClasses.contains(it.className) else { return }
        knownWalls = knownWalls.filter { t - $0.t <= knownS }
        knownWalls.append(KnownWall(t: t, fam: Self.key(it), wx: it.wx, wy: it.wy, steps: it.steps, q: it.clockQ, sup: nil))
    }

    // py: engine/speech/walls.py:WallsMixin._known_wall
    func knownWall(_ t: Double, _ it: Item) -> Bool {
        guard knownOn, knownClasses.contains(it.className) else { return false }
        let fam = Self.key(it)
        for k in knownWalls.indices {
            let w = knownWalls[k]
            if w.fam != fam || t - w.t > knownS { continue }
            if hypot(it.wx - w.wx, it.wy - w.wy) <= knownM || t - (w.sup ?? -Double.infinity) <= 1.0
                || (t - w.t <= knownRelS && abs(it.steps - w.steps) <= knownSteps && abs(it.clockQ - w.q) <= knownQuarters) {
                knownWalls[k].sup = t
                return true
            }
        }
        return false
    }
}

/// The wall-following beep memory state of `followedWall`: (family, side) -> the episode.
public nonisolated struct FollowEpisode { var t: Double; var tReal: Double; var lat: Double }

/// True = this beep driver is a wall the user is walking along (no new beep episode).
// py: engine/speech/walls.py:followed_wall
public nonisolated func followedWall(_ it: Item, _ t: Double, _ state: inout [String: FollowEpisode], _ cfg: JSONValue) -> Bool {
    guard (cfg["classes"].strings ?? []).contains(it.className) else { return false }
    let side: String? = it.clockQ <= -2 ? "left" : it.clockQ >= 2 ? "right" : nil
    guard let side, it.steps > (cfg["nearSteps"].double ?? 1.0) else { return false }
    let key = SpeechPolicy.key(it) + "\u{0}" + side
    if var st = state[key], t - st.tReal <= (cfg["gapS"].double ?? 1.5) {
        st.tReal = t; st.t = t
        state[key] = st
        return false
    }
    if let st = state[key], t - st.t <= (cfg["followQuietS"].double ?? 6.0), abs(it.lateralM - st.lat) <= (cfg["lateralM"].double ?? 0.4) {
        return true
    }
    state[key] = FollowEpisode(t: t, tReal: t, lat: it.lateralM)
    return false
}

/// v26.2.13 (`beeps.follow.windowS`): a wall the user walks along (its distance closes less than the walking).
// py: engine/speech/walls.py:WallFollow
public nonisolated final class WallFollow: @unchecked Sendable {
    let window: Double
    public let on: Bool
    let minRatio: Double, minWalk: Double, minSpan: Double, gap: Double, jump: Double
    let besideS: Double, recentS: Double, nearSteps: Double
    public let classes: Set<String>
    var walked = 0.0
    var hist = OrderedMap<Int, [(Double, Double, Double)]>()
    var first: [Int: Double] = [:]
    var lastFollowed: [String: Double] = [:]
    var candLast: [String: Double] = [:]
    var prevEnd: [String: Double] = [:]
    let runGap: Double
    var lastReal: [String: Double] = [:]

    public init(_ cfg: JSONValue) {
        window = (cfg["enabled"].bool ?? true) ? (cfg["windowS"].double ?? 0.0) : 0.0
        on = window > 0
        minRatio = cfg["minCloseRatio"].double ?? 0.4
        minWalk = cfg["minWalkM"].double ?? 0.5
        minSpan = cfg["minSpanS"].double ?? 0.5 * window
        gap = cfg["gapMaxS"].double ?? 0.7
        jump = cfg["jumpM"].double ?? 3.0
        besideS = cfg["besideS"].double ?? 5.0
        recentS = cfg["recentS"].double ?? 4.5
        nearSteps = cfg["nearSteps"].double ?? 1.0
        classes = Set(cfg["classes"].strings ?? [])
        runGap = cfg["gapS"].double ?? 1.5
    }

    // py: engine/speech/walls.py:WallFollow.advance
    public func advance(_ dt: Double, _ speed: Double?) {
        if let speed, speed > 0 { walked += speed * dt }
    }

    // py: engine/speech/walls.py:WallFollow.observe
    public func observe(_ t: Double, _ items: [Item]) {
        for it in items {
            if !classes.contains(it.className) || it.coasting || it.ghost {
                it.followed = false
                continue
            }
            let tid = it.trackId, fam = SpeechPolicy.key(it)
            var h = hist[tid] ?? []
            if first[tid] == nil { first[tid] = t }
            if let last = h.last, t - last.0 > gap || it.distanceM - last.1 >= jump { h.removeAll() }
            h.append((t, it.distanceM, walked))
            while let f = h.first, t - f.0 > window + 1e-9 { h.removeFirst() }
            hist[tid] = h
            it.followed = it.steps > nearSteps && ratio(t, it.distanceM, h)
            if it.followed { lastFollowed[fam] = t }
            if it.followed && t - first[tid]! < besideS - 1e-9 && t - lastEvent(t, fam) > recentS { it.followed = false }
        }
        for tid in hist.keys where t - hist[tid]!.last!.0 > 2.0 {
            hist[tid] = nil
            first[tid] = nil
        }
    }

    // py: engine/speech/walls.py:WallFollow._ratio
    func ratio(_ t: Double, _ dNow: Double, _ h: [(Double, Double, Double)]) -> Bool {
        if t - h[0].0 < minSpan - 1e-9 { return false }
        let half = h.filter { $0.0 <= h[0].0 + 0.5 * (t - h[0].0) + 1e-9 }
        var m = half[0]
        for x in half.dropFirst() where x.1 < m.1 { m = x }
        let w = walked - m.2
        return w >= minWalk - 1e-9 && (m.1 - dNow) < minRatio * w
    }

    // py: engine/speech/walls.py:WallFollow.quiet
    public func quiet(_ t: Double, _ it: Item, _ gapS: Double) -> Bool {
        it.followed && t - (lastReal[SpeechPolicy.key(it)] ?? -Double.infinity) > gapS
    }

    // py: engine/speech/walls.py:WallFollow._last_event
    func lastEvent(_ t: Double, _ fam: String) -> Double {
        let last = candLast[fam] ?? -Double.infinity
        return t - last <= runGap ? (prevEnd[fam] ?? -Double.infinity) : last
    }

    // py: engine/speech/walls.py:WallFollow.candidate
    public func candidate(_ t: Double, _ it: Item) -> Bool {
        let fam = SpeechPolicy.key(it)
        let last = candLast[fam] ?? -Double.infinity
        let start = t - last > runGap
        if start { prevEnd[fam] = last }
        candLast[fam] = t
        return start
    }

    // py: engine/speech/walls.py:WallFollow.beeped
    public func beeped(_ t: Double, _ it: Item) { lastReal[SpeechPolicy.key(it)] = t }
}
