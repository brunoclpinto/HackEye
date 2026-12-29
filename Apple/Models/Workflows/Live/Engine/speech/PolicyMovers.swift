//
//  PolicyMovers.swift
//  HackEye
//
//  engine/speech/movers.py: the "moved away", "cutting in front" and "moving away ahead" phrases of `SpeechPolicy`.
//

import Foundation

extension SpeechPolicy {
    /// Per mover track: when it last was a collision item (and where), since when it stood still, since when it leaves.
    // py: engine/speech/movers.py:MoversMixin.observe_movers
    public func observeMovers(_ t: Double, _ items: [Item], _ tracks: Tracks) {
        guard awayOn else { return }
        let a = awayCfg
        let latW = a["latWindowS"].double ?? 0.4
        var seen = Set<Int>()
        for it in items {
            if it.group != "moving" || (it.coasting && it.held != "side") || it.ghost { continue }
            let tid = it.trackId
            seen.insert(tid)
            var st = awayState[tid] ?? AwayState()
            defer { awayState[tid] = st }
            if let tr = tracks[tid], let said = tr.said { awayWarnedT[tid] = max(awayWarnedT[tid] ?? -Double.infinity, said[3]) }
            if it.collision && it.role == "danger" { awayWarnedT[tid] = t }
            if it.moving == false {
                if st.stillT0 == nil { st.stillT0 = t }
            } else if it.moving == true {
                st.stillT0 = nil
            }
            if it.role == "danger" { st.danQ = it.clockQ }
            if it.role == "danger" && (it.collision || (motionOn && it.ownOk && it.receding)) {
                st.colT = t; st.leaveT0 = nil
                continue
            }
            if t - st.colT > (a["recentS"].double ?? 2.0) + 1e-9 {
                st.leaveT0 = nil
                continue
            }
            let lh = tracks[tid]!.lhist
            let old = lh.reversed().first { t - ($0[0] ?? 0) >= latW - 1e-9 }
            let latSpeed = old.map { (abs(it.lateralM) - abs($0[1] ?? 0)) / max(t - ($0[0] ?? 0), 1e-6) } ?? 0.0
            let margin = a["marginM"].double ?? 0.2
            let out = abs(it.lateralM) > laneHalf + margin && latSpeed >= (a["minLatMps"].double ?? 0.2)
            let grows = it.receding && it.moving == true && old != nil
                && it.distanceM - (old![2] ?? 0) >= (a["minGrowM"].double ?? 0.3)
            let beyond = abs(it.lateralM) > laneHalf + margin
            let leaving = (out || grows || (st.leaveT0 != nil && beyond))
                && (it.closing == nil || it.closing! <= (a["maxClosingMps"].double ?? 1.0))
            if leaving {
                if st.leaveT0 == nil {
                    st.leaveT0 = t
                    st.staticAtLeave = st.stillT0 != nil && t - st.stillT0! >= (a["staticS"].double ?? 1.0) - 1e-9
                }
            } else {
                st.leaveT0 = nil
            }
        }
        for tid in awayState.keys where !seen.contains(tid) && t - awayState[tid]!.colT > 10.0 {
            awayState[tid] = nil
            awayWarnedT[tid] = nil
        }
    }

    /// The "moved away" / "started walking away" phrase of a mover that has been leaving the lane.
    // py: engine/speech/movers.py:MoversMixin.away_speech
    public func awaySpeech(_ t: Double, _ items: [Item]) -> SpeechEvent? {
        guard awayOn else { return nil }
        let a = awayCfg
        for it in items {
            guard var st = awayState[it.trackId], let leave = st.leaveT0, it.group == "moving",
                  !(it.coasting && it.held != "side"), !it.ghost else { continue }
            let stat = st.staticAtLeave ?? false
            if stat && silentOn && (worldSpeed[it.trackId] ?? 0.0) < (a["startMinMps"].double ?? 0.5) - 1e-9 { continue }
            let need = stat ? (a["confirmS"].double ?? 0.0) : (a["confirmMovingS"].double ?? 0.8)
            if t - leave < need - 1e-9 || t - st.firedT < (a["cooldownS"].double ?? 10.0) - 1e-9 { continue }
            if awayWarnedOn && !stat {
                let w = awayWarnedT[it.trackId] ?? -Double.infinity
                let passed = it.fast && it.receding && it.closing != nil && it.closing! <= -(a["passedMps"].double ?? 1.0)
                let gated = w == -Double.infinity ? (a["neverWarned"].bool ?? true) : t - w < (a["minGapS"].double ?? 3.0) - 1e-9
                if passed || gated {
                    st.firedT = t; st.leaveT0 = nil; st.colT = -Double.infinity
                    awayState[it.trackId] = st
                    continue
                }
            }
            if !gapOk(t, priority: true, danger: true) { continue }
            let tpl = a["templates"][stat ? "started" : "moved"].string ?? ""
            let verb = it.className == "person" ? "walking" : "moving"
            let text = Self.format(tpl, ["label": it.label, "clock": Clock.clockText(st.danQ), "verb": verb])
            st.firedT = t; st.leaveT0 = nil; st.colT = -Double.infinity
            awayState[it.trackId] = st
            return event(t, "danger", text, it, "danger")
        }
        return nil
    }

    /// A mover with an established robust approach whose last phrase is older than `againS` is said again, once.
    // py: engine/speech/movers.py:MoversMixin._robust_again
    func robustAgain(_ t: Double, _ it: Item, _ tr: Track) -> Bool {
        if it.robust != "approach" || !it.speak || !motionOn { return false }
        let a = robustCfg["againS"].double ?? -1.0
        if a < 0 { return false }
        var last = -Double.infinity
        if let s = tr.said { last = s[3] }
        if mem, let mid = it.memId, let ref = world?.saidAt(mid) { last = max(last, ref.1) }
        return last > -Double.infinity && t - last >= a - 1e-9
    }

    // py: engine/speech/movers.py:MoversMixin._cut_warned
    func cutWarned(_ t: Double, _ tid: Int, _ tracks: Tracks) -> Bool {
        let w = cutCfg["warnedS"].double ?? -1.0
        if w < 0 || !awayWarnedOn { return false }
        var last = awayWarnedT[tid] ?? -Double.infinity
        if let tr = tracks[tid], let s = tr.said { last = max(last, s[3]) }
        return t - last <= w + 1e-9
    }

    /// "person cutting in front" (final) / "person moving away at 12 in 4" (danger), from a person's own velocity.
    // py: engine/speech/movers.py:MoversMixin.motion_speech
    public func motionSpeech(_ t: Double, _ items: [Item], _ tracks: Tracks) -> SpeechEvent? {
        guard motionOn else { return nil }
        let cut = cutCfg, ah = aheadCfg
        let lane = laneHalf
        var seen = Set<Int>()
        var fire: (String, Item)?
        for it in items {
            if it.group != "moving" || it.className != "person" || it.coasting || it.ghost || !it.settled { continue }
            let tid = it.trackId
            seen.insert(tid)
            var st = moverState[tid] ?? MoverState()
            defer { moverState[tid] = st }
            let lat = it.lateralM
            if abs(lat) > lane + (cut["outMarginM"].double ?? 0.15) {
                st.outT = t
                st.outSince = st.outSince ?? t
                if t - st.outSince! >= (ah["rearmOutS"].double ?? 1.0) - 1e-9 { st.aheadDone = false }
            } else {
                st.outSince = nil
            }
            guard it.ownOk, let own = it.own, !own.isEmpty, !stationary else {
                st.cutRun = 0; st.cutT0 = nil; st.aheadT0 = nil
                continue
            }
            let vf = own[0], vr = own[1]
            let rng = max(hypot(it.distanceM, lat), 1e-6)
            let into = lat * vr < 0 && abs(vr) >= (cut["minLatMps"].double ?? 0.3)
                && abs(lat + vr * (cut["withinS"].double ?? 1.5)) <= lane
                && abs(lat) <= lane + (cut["edgeM"].double ?? 0.5)
                && t - st.outT <= (cut["recentOutS"].double ?? 2.5)
                && it.steps <= (cut["maxSteps"].double ?? 4.0)
                && !cutWarned(t, tid, tracks)
            st.cutRun = into ? st.cutRun + 1 : 0
            st.cutT0 = into ? (st.cutT0 ?? t) : nil  // v26.6.11: seconds, not frames
            let away = (it.distanceM * vf + lat * vr) / rng
            let ahead = abs(lat) <= lane && it.steps <= (ah["maxSteps"].double ?? 5.0)
                && away >= (ah["minAwayMps"].double ?? 0.4) && abs(vr) <= (ah["maxLatMps"].double ?? 0.3)
                && it.ownClosing != nil && it.ownClosing! <= (ah["maxCloseMps"].double ?? 0.3)
            if ahead { st.aheadT0 = st.aheadT0 ?? t } else { st.aheadT0 = nil }
            if fire != nil { continue }
            if let c0 = st.cutT0, t - c0 >= (cut["confirmS"].double ?? 0.15) - 1e-9 && t - st.cutFired >= (cut["cooldownS"].double ?? 10.0) - 1e-9 {
                fire = ("cut", it)
            } else if let a0 = st.aheadT0, t - a0 >= (ah["stableS"].double ?? 1.0) - 1e-9, !st.aheadDone,
                      t - st.aheadFired >= (ah["cooldownS"].double ?? 10.0) - 1e-9 {
                fire = ("ahead", it)
            }
        }
        for tid in moverState.keys where !seen.contains(tid) && t - max(moverState[tid]!.outT, moverState[tid]!.cutFired) > 10.0 {
            moverState[tid] = nil
        }
        guard let (kind, it) = fire, gapOk(t, priority: true, danger: true) else { return nil }
        var st = moverState[it.trackId]!
        defer { moverState[it.trackId] = st }
        if kind == "cut" {
            st.cutFired = t; st.cutRun = 0; st.cutT0 = nil
            st.aheadDone = false
            let tpl = cfg["templates"]["cut"].string ?? "{label} cutting in front"
            return event(t, "final", Self.format(tpl, ["label": it.label]), it, "final")
        }
        st.aheadFired = t; st.aheadDone = true
        return event(t, "danger", fmt("receding", ["label": it.label, "clock": it.clockText, "steps": Self.stepsTxt(it)]),
                     it, "danger")
    }
}
