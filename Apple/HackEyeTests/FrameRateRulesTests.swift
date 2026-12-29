//
//  FrameRateRulesTests.swift
//  HackEyeTests
//
//  HKA26.3 A1.3: the rules of Lab v26.6.11 do not depend on the analysis frame rate. A port of
//  RnD/tests/test_collision_v26611.py with its numbers: every converted rule gives the same timing at 3 and 10 fps on
//  synthetic tracks. The tests call the rule's own class / function (the Lab's tests do the same); where the Lab drives
//  a class the phone does not have (`InitialAnchor`: never set up by the frozen config, Depthscale.swift) the same
//  numbers run on `PlaneAnchor`, the one-shot anchor of the phone. Below the Lab's tests, the stage-level checks of the
//  confirmation / beep-streak counters (the Lab covers them through its golden corpus).
//

import Foundation
import Testing
@testable import HackEye

@Suite("Frame-rate independent rules (A1.3)")
struct FrameRateRulesTests {
    static let refS = 0.33

    static func times(_ fps: Double, _ seconds: Double) -> [Double] {
        let n = Int((seconds * fps).rounded(.toNearestOrEven))
        return (0...n).map { Double($0) / fps }
    }

    static func collision() throws -> JSONValue { try DeviceConfig.bundled().collision }

    // MARK: - the config

    @Test("The config has the seconds keys and no frame counts left")
    func configKeys() throws {
        let c = try Self.collision()
        func has(_ v: JSONValue) -> Bool { !v.isNull }
        #expect((c["roles"]["confirmS"].double ?? 0) > 0 && !has(c["roles"]["confirmFrames"]))
        #expect((c["blocked"]["confirmS"].double ?? 0) > 0 && !has(c["blocked"]["confirmFrames"]))
        #expect((c["blocked"]["obstacle"]["minWidthS"].double ?? 0) > 0 && !has(c["blocked"]["obstacle"]["minWidthFrames"]))
        #expect((c["motion"]["cut"]["confirmS"].double ?? 0) > 0 && !has(c["motion"]["cut"]["confirmFrames"]))
        #expect((c["motion"]["robust"]["confirmS"].double ?? 0) > 0 && !has(c["motion"]["robust"]["confirmFrames"]))
        #expect((c["roles"]["nearHold"]["goneS"].double ?? 0) > 0 && !has(c["roles"]["nearHold"]["goneFrames"]))
        #expect((c["source"]["imageNetS"].double ?? 0) > 0 && !has(c["source"]["imageNetFrames"]))
        #expect(!has(c["worldTracks"]["missDropFrames"]) && (c["worldTracks"]["missDropS"].double ?? 0) > 0)
        let d = c["distance"]
        #expect((d["initialAnchorS"].double ?? 0) > (d["initialAnchorMinS"].double ?? 0) && (d["initialAnchorMinS"].double ?? 0) > 0)
        #expect(!has(d["initialAnchorFrames"]) && !has(d["initialAnchorMinFrames"]))
        #expect(abs((c["perception"]["refFrameS"].double ?? 0) - Self.refS) < 1e-12)
        #expect((c["tones"]["streakS"].double ?? 0) > 0 && (c["tones"]["kindHoldS"].double ?? 0) > 0)
    }

    @Test("The reference interval confirms like the two frames it replaced")
    func referenceInterval() throws {
        let c = try Self.collision()
        // two frames at the reference interval (or any slower one) confirm; the first frame never does
        for v in [c["roles"]["confirmS"], c["blocked"]["confirmS"], c["motion"]["cut"]["confirmS"]] {
            let x = try #require(v.double)
            #expect(x > 0.0 && x <= Self.refS)
        }
    }

    @Test("The Swift defaults of the new keys are the bundled config's values")
    func swiftDefaultsEqualConfig() throws {
        let c = try Self.collision()
        // an empty config falls back to the Swift defaults
        let empty = JSONValue.object(JSONObject())
        let pol = SpeechPolicy(jobj([("speech", empty), ("contextMemory", empty), ("roles", empty)]))
        #expect(pol.confirmS == c["roles"]["confirmS"].double)
        #expect(NearHold(empty, mobile: true).goneS == c["roles"]["nearHold"]["goneS"].double)
        let anchor = PlaneAnchor(empty, cameraHeightM: 1.28)
        #expect(anchor.sFreeze == c["distance"]["initialAnchorS"].double && anchor.sMin == c["distance"]["initialAnchorMinS"].double)
        let rm = RobustMover(empty)
        #expect(rm.confirmS == c["motion"]["robust"]["confirmS"].double && rm.missResetS == c["motion"]["robust"]["missResetS"].double)
        #expect(rm.fitSpanS == c["motion"]["robust"]["fitSpanS"].double && rm.minPts == c["motion"]["robust"]["minPoints"].int)
        #expect(OwnMotion(empty).minPts == c["motion"]["minPoints"].int && OwnMotion(empty).minSpan == c["motion"]["minSpanS"].double)
        #expect(MoverTrust(empty).minPts == c["motion"]["trust"]["minPoints"].int)
        #expect(Coast(empty, hold: nil).minSpan == c["coast"]["minSpanSeconds"].double)
    }

    // MARK: - per-frame EMAs

    @Test("emaWeight is the tuned weight at the reference interval and composes in time")
    func emaWeight() {
        let ref = Self.refS
        #expect(abs(Clock.emaWeight(0.5, ref, ref) - 0.5) < 1e-12)
        #expect(Clock.emaWeight(0.3, 0.0, ref) == 0.3)  // no time information: the tuned weight
        #expect(Clock.emaWeight(0.3, 0.1, 0.0) == 0.3)
        #expect(Clock.emaWeight(0.3, 0.5, ref) == 0.3)  // slower than the reference keeps the tuned weight
        #expect(Clock.emaWeight(0.3, -1.0, ref) == 0.3)
        // two steps of dt/2 smooth like one step of dt
        for a in [0.05, 0.3, 0.5] {
            let w1 = Clock.emaWeight(a, ref, ref), w2 = Clock.emaWeight(a, ref / 2, ref)
            #expect(abs(pow(1 - w2, 2) - (1 - w1)) < 1e-12)
        }
    }

    @Test("An EMA step response is the same in time at 3 and 10 fps", arguments: [0.05, 0.3, 0.5])
    func emaStepResponse(_ alpha: Double) {
        func settle(_ fps: Double) -> Double {
            var x = 0.0, t = 0.0
            while t < 1.0 - 1e-9 {
                x += Clock.emaWeight(alpha, 1.0 / fps, 1.0 / 3.0) * (1.0 - x)
                t += 1.0 / fps
            }
            return x
        }
        #expect(abs(settle(3.0) - settle(10.0)) <= 1e-6)  // 1 s at 1/3 s steps vs 1/10 s steps
    }

    // MARK: - one-shot anchors (PlaneAnchor; the Lab also runs InitialAnchor, which the phone does not have)

    static func freezeTimePlane(_ fps: Double) -> Double {
        let a = PlaneAnchor(jobj([("initialAnchorS", jnum(1.65)), ("initialAnchorMinS", jnum(0.65))]), cameraHeightM: 1.28)
        for t in times(fps, 6.0) {
            a.update(PlaneFit(heightUnits: 2.0, pitchDeg: 5.0, inliers: 500, fraction: 0.9), 1.0 / fps)
            if a.frozen { return t }
        }
        return .infinity
    }

    @Test("The one-shot anchor freezes after the same seconds at any rate")
    func anchorFreezes() {
        let t3 = Self.freezeTimePlane(3.0), t10 = Self.freezeTimePlane(10.0)
        #expect(1.65 <= t3 && t3 <= 1.65 + 1.0 / 3 + 1e-9)
        #expect(1.65 <= t10 && t10 <= 1.65 + 0.1 + 1e-9)
        #expect(abs(t3 - t10) <= 1.0 / 3 + 1e-9)
    }

    @Test("The anchor is usable after the minimum seconds, not after a count")
    func anchorUsable() {
        for fps in [3.0, 10.0] {
            let a = PlaneAnchor(jobj([("initialAnchorS", jnum(1.65)), ("initialAnchorMinS", jnum(0.65))]), cameraHeightM: 1.28)
            var usable: Double?
            for t in Self.times(fps, 3.0) {
                a.update(PlaneFit(heightUnits: 2.0, pitchDeg: 5.0, inliers: 500, fraction: 0.9), 1.0 / fps)
                if a.value != nil { usable = t; break }
            }
            let u = try? #require(usable)
            #expect(u != nil && 0.65 <= u! && u! <= 0.65 + 1 / fps + 1e-9, "\(fps) fps: \(String(describing: usable))")
        }
    }

    @Test("The anchor needs three valid fits as well as the seconds")
    func anchorFloor() {
        let a = PlaneAnchor(jobj([("initialAnchorS", jnum(1.65)), ("initialAnchorMinS", jnum(0.65))]), cameraHeightM: 1.28)
        let fit = PlaneFit(heightUnits: 2.0, pitchDeg: 5.0, inliers: 500, fraction: 0.9)
        a.update(fit, 0.0)
        a.update(nil, 5.0)  // a long gap, one fit: seconds are there, the count is not
        #expect(a.value == nil && !a.frozen)
        a.update(fit, 0.1)
        #expect(a.value == nil && !a.frozen)
        a.update(fit, 0.1)
        #expect(a.value != nil && a.frozen)
    }

    // MARK: - blocked.obstacle.minWidthS

    @Test("A wide obstacle is said after the same span at any rate", arguments: [3.0, 10.0])
    func wideObstacle(_ fps: Double) {
        var widths: [(Double, Double)] = []
        var seenAt: Double?
        for t in Self.times(fps, 2.0) {
            widths.append((t, 1.0))
            if seenAt == nil && StaticMap.wideSpan(widths, 0.8) >= 0.3 - 1e-9 { seenAt = t }
        }
        let s = seenAt ?? -1
        #expect(seenAt != nil && 0.3 <= s && s <= 0.3 + 1 / fps + 1e-9)
        #expect(StaticMap.wideSpan([(0.0, 1.0)], 0.8) == 0.0)  // one wide frame never counts
        #expect(abs(StaticMap.wideSpan([(0.0, 1.0), (0.1, 0.1), (0.4, 1.0)], 0.8) - 0.4) < 1e-12)
    }

    // MARK: - motion.robust (approach / recede)

    static func moverItem(_ dist: Double) -> Item {
        let it = Item(group: "moving", className: "person", bbox: [0.4, 0.3, 0.5, 0.9], contactY: 0.9, distanceM: dist, lateralM: 0.2,
                      bearing: 0.0, clock: 12, pan: 0.0, areaFrac: 0.01, clipped: false, touches: true, laneHit: true,
                      alongPath: false, laneCover: 0.3)
        it.trackId = 7
        return it
    }

    static func robustEstablishedAt(_ fps: Double) -> Double {
        let cfg = jobj([("enabled", .bool(true)), ("windowS", jnum(1.5)), ("minPoints", jint(3)), ("minSpanS", jnum(1.0)),
                        ("fitSpanS", jnum(1.2)), ("confirmMovingS", jnum(0.8)), ("confirmS", jnum(0.6)), ("missResetS", jnum(0.3)),
                        ("holdS", jnum(1.5)), ("agree", jnum(0.5)), ("loomTol", jnum(10.0))])
        let m = RobustMover(cfg)
        for t in times(fps, 6.0) {
            m.observe(moverItem(20.0 - 2.5 * t), t)  // closes at 2.5 m/s; we stand still-ish (u = 0.5)
            if m.verdict(7, t, 0.5).0 == "approach" { return t }
        }
        return .infinity
    }

    @Test("An approach is established after the same seconds at 3 and 10 fps")
    func approachEstablished() {
        let t3 = Self.robustEstablishedAt(3.0), t10 = Self.robustEstablishedAt(10.0)
        #expect(t3.isFinite && t10.isFinite)
        #expect(abs(t3 - t10) <= 0.4)  // the fit window (1.3 s) plus the confirmation (0.6 s) are seconds at both rates
        #expect(t10 >= 1.2 + 0.6 - 0.2)  // and not earlier than those seconds
    }

    @Test("A gap in the verdict shorter than missResetS does not restart the confirmation")
    func robustMissReset() {
        // a track that approaches, then one frame without a measurement of its own: the run keeps its start
        let cfg = jobj([("enabled", .bool(true)), ("windowS", jnum(1.5)), ("minPoints", jint(3)), ("minSpanS", jnum(1.0)),
                        ("fitSpanS", jnum(1.2)), ("confirmMovingS", jnum(0.8)), ("confirmS", jnum(0.6)), ("missResetS", jnum(0.3)),
                        ("holdS", jnum(1.5)), ("agree", jnum(0.5)), ("loomTol", jnum(10.0))])
        func runUntilEstablished(skip: Set<Int>) -> Double {
            let m = RobustMover(cfg)
            for (k, t) in Self.times(10.0, 6.0).enumerated() {
                if skip.contains(k) { continue }  // no sample: verdict() sees the previous t only
                m.observe(Self.moverItem(20.0 - 2.5 * t), t)
                if m.verdict(7, t, 0.5).0 == "approach" { return t }
            }
            return .infinity
        }
        let plain = runUntilEstablished(skip: [])
        #expect(plain.isFinite)
        // one skipped frame (0.1 s < missResetS) does not push the establishment out by the run length
        #expect(abs(runUntilEstablished(skip: [14]) - plain) <= 0.2)
    }

    // MARK: - roles.nearHold.goneS

    static func heldItem() -> Item {
        let it = Item(group: "static", className: "pole", bbox: [0.4, 0.4, 0.5, 0.9], contactY: 0.9, distanceM: 2.3, lateralM: 0.0,
                      bearing: 0.0, clock: 12, pan: 0.0, areaFrac: 0.01, clipped: true, touches: true, laneHit: true,
                      alongPath: false, laneCover: 0.3)
        it.trackId = 1; it.role = "danger"; it.collision = true; it.settled = true; it.roleS = 1.0
        return it
    }

    static func goneAfter(_ fps: Double) -> Double {
        let h = NearHold(jobj([("enabled", .bool(true)), ("goneS", jnum(0.3))]), mobile: true)
        h.observe(heldItem(), 0.0, (0.0, 0.0, 0.0), 2.4, 0.3)
        var tracks = OrderedMap<Int, Track>()
        tracks[1] = Track(id: 1, group: "static", className: "pole", box: ItemBox([0.4, 0.4, 0.5, 0.9]), lastT: 0.0, firstT: 0.0,
                          lastDistance: 0.0, lastLateral: 0.0)
        for t in times(fps, 3.0).dropFirst() {
            let out = h.items(t, [:], (0.0, -0.7, 0.0), tracks, 0.6, 0.7, true, nil, 2.4, { _, _ in (true, true) }, nil, seenOrder: [])
            if out.isEmpty { return t }
        }
        return .infinity
    }

    @Test("A held item is gone after the same seconds at 3 and 10 fps")
    func heldGone() {
        let t3 = Self.goneAfter(3.0), t10 = Self.goneAfter(10.0)
        #expect(0.3 <= t10 - 0.1 && t10 - 0.1 <= 0.3 + 0.2 && 0.3 <= t3 - 1 / 3 && t3 - 1 / 3 <= 0.3 + 0.34, "\(t3) \(t10)")
        #expect(abs(t3 - t10) <= 0.4)
    }

    @Test("A held item needs a confirmed role (seconds) to be remembered")
    func holdNeedsConfirmedRole() {
        let h = NearHold(jobj([("enabled", .bool(true)), ("goneS", jnum(0.3))]), mobile: true)
        let young = Self.heldItem()
        young.roleS = 0.1
        h.observe(young, 0.0, (0.0, 0.0, 0.0), 2.4, 0.15)
        var tracks = OrderedMap<Int, Track>()
        tracks[1] = Track(id: 1, group: "static", className: "pole", box: ItemBox([0.4, 0.4, 0.5, 0.9]), lastT: 0.0, firstT: 0.0,
                          lastDistance: 0.0, lastLateral: 0.0)
        #expect(h.items(0.1, [:], (0.0, -0.7, 0.0), tracks, 0.6, 0.7, true, nil, 2.4, { _, _ in (true, true) }, nil, seenOrder: []).isEmpty)
        h.observe(Self.heldItem(), 0.2, (0.0, 0.0, 0.0), 2.4, 0.15)
        #expect(h.items(0.3, [:], (0.0, -0.7, 0.0), tracks, 0.6, 0.7, true, nil, 2.4, { _, _ in (true, true) }, nil, seenOrder: []).count == 1)
    }

    // MARK: - tones.kindHoldS

    static func beepItem(_ quarter: Int, track: Int = 3) -> Item {
        let it = heldItem()
        it.trackId = track; it.clockQ = quarter; it.steps = 3.0; it.pan = 0.0; it.clipped = false
        return it
    }

    static func episodes(_ fps: Double, hold: Double) throws -> Int {
        let ts = times(fps, 6.0)
        // the nearest collision item sits on the line between the center and the right sector and flips every frame
        let frames: [(Item?, Set<Int>)] = ts.indices.map { (beepItem($0 % 2 == 1 ? 1 : 2), [3]) }
        var tones = try collision()["tones"]
        tones["kindHoldS"] = jnum(hold)
        let kinds = Tones.resolveSounds(tones, .null).kinds
        let (_, eps) = Tones.toneEvents(frames, ts, tones, [], [], kinds)
        return eps.filter { $0["kind"]?.string?.hasPrefix("collision") == true }.count
    }

    @Test("A sector line does not split the beep episodes at any rate")
    func sectorLine() throws {
        #expect(min(try Self.episodes(10.0, hold: 0.0), try Self.episodes(3.0, hold: 0.0)) > 5)  // without the hold: every flip splits
        #expect(try Self.episodes(3.0, hold: 0.3) <= 2 && Self.episodes(10.0, hold: 0.3) <= 2)
    }

    @Test("A new track or a gap restarts the sector from the raw kind")
    func sectorRestart() throws {
        var tones = try Self.collision()["tones"]
        tones["kindHoldS"] = jnum(10.0)  // never changes within the test
        let kinds = Tones.resolveSounds(tones, .null).kinds
        // track 3 starts left, flips right: it keeps the left kind; track 4 right after starts from its own raw kind (right)
        let ts = Self.times(10.0, 1.0)
        let frames: [(Item?, Set<Int>)] = ts.indices.map { k in
            k < 4 ? (Self.beepItem(-3, track: 3), [3]) : k < 8 ? (Self.beepItem(3, track: 3), [3]) : (Self.beepItem(3, track: 4), [4])
        }
        let (events, _) = Tones.toneEvents(frames, ts, tones, [], [], kinds)
        let byTrack = Dictionary(grouping: events.compactMap { e -> (Int, String)? in
            guard let t = e["trackId"]?.int, let k = e["kind"]?.string else { return nil }
            return (t, k)
        }, by: { $0.0 })
        #expect(Set((byTrack[3] ?? []).map(\.1)) == ["collision-left"])
        #expect(Set((byTrack[4] ?? []).map(\.1)) == ["collision-right"])
    }

    @Test("The beep streak is a number of seconds")
    func streakConfig() throws {
        #expect(abs((try Self.collision()["tones"]["streakS"].double ?? 0) - 0.15) < 1e-12)
    }

    // MARK: - the stage-level counters (seconds since the run started)

    static func stageState() throws -> RunState {
        Stages.setup(try GoldenCase("t0003-0015__lidar").inputs)
    }

    static func frame(_ s: RunState, _ t: Double, items: [Item]) -> FrameState {
        let f = FrameState()
        f.t = t
        f.keyframe = true
        f.items = items
        return f
    }

    @Test("tracking_confirm counts seconds: the role run, the proximity run, the unseen reset")
    func confirmSeconds() throws {
        let s = try Self.stageState()
        s.tracks[1] = Track(id: 1, group: "static", className: "pole", box: ItemBox([0.4, 0.4, 0.5, 0.9]), lastT: 0.0, firstT: 0.0,
                            lastDistance: 2.0, lastLateral: 0.0)
        func step(_ t: Double, role: String, prox: Bool) -> Item {
            let it = Self.heldItem()
            it.role = role; it.proximity = prox
            let f = Self.frame(s, t, items: [it])
            Stages.trackingConfirm(s, f)
            return it
        }
        let a = step(0.0, role: "danger", prox: false)
        #expect(a.roleS == 0.0 && a.proxS == -1.0)  // 0 on the first frame, -1 = not a proximity item
        let b = step(0.1, role: "danger", prox: true)
        #expect(abs(b.roleS - 0.1) < 1e-12 && b.proxS == 0.0)
        let c = step(0.25, role: "danger", prox: true)
        #expect(abs(c.roleS - 0.25) < 1e-12 && abs(c.proxS - 0.15) < 1e-12)
        #expect(c.roleS >= s.policy.confirmS - 1e-9 && c.proxS >= s.policy.confirmS - 1e-9)
        let d = step(0.3, role: "context", prox: false)  // the role changes: the run restarts; the proximity run ends
        #expect(d.roleS == 0.0 && d.proxS == -1.0)
        // the track is not seen: all three runs restart
        let f = Self.frame(s, 0.4, items: [])
        f.seenTracks = []
        Stages.trackingUnseen(s, f)
        let tr = try #require(s.tracks[1])
        #expect(tr.roleT0 == nil && tr.presentT0 == nil && tr.proxT0 == nil && tr.role == "none")
        let e = step(0.5, role: "context", prox: false)
        #expect(e.roleS == 0.0)
    }

    @Test("sounds_beeps: a streak marks danger activity after streakS seconds at any rate", arguments: [3.0, 10.0])
    func beepStreak(_ fps: Double) throws {
        let s = try Self.stageState()
        var first: Double?
        for t in Self.times(fps, 2.0) {
            let it = Self.beepItem(0)
            it.roleS = 1.0
            let f = Self.frame(s, t, items: [it])
            Stages.soundsBeeps(s, f)
            if first == nil, s.policy.lastBeepT != nil { first = t }
        }
        let t = try #require(first)
        #expect(0.15 <= t + 1e-9 && t <= 0.15 + 1.0 / fps + 1e-9, "\(fps) fps: \(t)")
        // a frame without a beep driver ends the streak
        let f = Self.frame(s, 2.5, items: [])
        Stages.soundsBeeps(s, f)
        #expect(s.beepT0 == nil)
    }
}
