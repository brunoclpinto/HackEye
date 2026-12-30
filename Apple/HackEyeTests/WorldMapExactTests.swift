//
//  WorldMapExactTests.swift
//  HackEyeTests
//
//  HKA26.4 26.4.5 (exact step): the world map against the v26.4.4 implementation (`Legacy/LegacyWorldMap.swift`: layer-major
//  votes, copy-shift recentre, per-cell trig, per-item famFull / cand, unbounded localOrientation), bit for bit.
//  * The six golden clips through `LiveRunner` with a probe stage after `worldmap_step` / `worldmap_keeps` /
//    `worldtracks` that replays every frame on the legacy map: classes, conf, pose, alignment, solid / corridor
//    masks, bases, seen / ray masks, the votes and counts in logical order, the traffic layer, the face / edge JSON of
//    every static item, the corridor and blocked-ahead readouts, `keeps`.
//  * Long synthetic walks (both axes, both directions, jumps beyond the window) forcing many recentres, and random
//    observation scenes (random grids, depth maps, ego rolls, speeds), compared the same way.
//  * `shiftToroidal` against `Fusion.shift` on random shifts, `replaceable` against the reference on random vote
//    vectors, `localOrientation` against the unbounded version on random family masks.
//  * Per-part timings, old vs new (print only).
//

import Foundation
import Testing
@testable import HackEye

/// SplitMix64.
struct WMMix: RandomNumberGenerator {
    var s: UInt64
    mutating func next() -> UInt64 {
        s &+= 0x9E37_79B9_7F4A_7C15
        var z = s
        z = (z ^ (z >> 30)) &* 0xBF58_476D_1CE4_E5B9
        z = (z ^ (z >> 27)) &* 0x94D0_49BB_1331_11EB
        return z ^ (z >> 31)
    }
    mutating func unit() -> Double { Double(next() >> 11) / Double(1 << 53) }
    mutating func int(_ n: Int) -> Int { Int(next() % UInt64(n)) }
    mutating func uniform(_ lo: Double, _ hi: Double) -> Double { lo + (hi - lo) * unit() }
}

/// What the probe stages record while a clip runs.
final class WorldMapProbe: @unchecked Sendable {
    var legacy: LegacyStaticMap?
    var shapes: [ObjectIdentifier: ItemShape?] = [:]
    var failures: [String] = []
    var frames = 0, keyframes = 0, votesCompared = 0, faceEdges = 0, recentres = 0, solidCells = 0
    var lastX0 = Double.nan, lastY0 = Double.nan
    func fail(_ s: String) { if failures.count < 12 { failures.append(s) } }
}

@Suite("26.4.5 world map: exact against the v26.4.4 implementation", .serialized, .enabled(if: DeepTests.on))
struct WorldMapExactTests {

    // MARK: comparison helpers

    static func same(_ a: Double, _ b: Double) -> Bool { a.bitPattern == b.bitPattern || (a.isNaN && b.isNaN) }
    static func same(_ a: Double?, _ b: Double?) -> Bool {
        switch (a, b) {
            case (nil, nil): return true
            case let (x?, y?): return same(x, y)
            default: return false
        }
    }

    /// The legacy twin of a run's static map (same constructor arguments as `Stages.setup`; the per-frame values the
    /// stages update are taken from the live map).
    static func legacyTwin(_ s: RunState, _ smap: StaticMap) -> LegacyStaticMap {
        LegacyStaticMap(present: Array(0..<min(s.classNames.count, 256)), classNames: s.classNames, config: s.config,
                        hfovDeg: s.settings.hfovDeg, cameraHeightM: s.settings.cameraHeightM,
                        useHorizon: s.settings.useHorizon, kLens: s.kLens, latOff: s.latOff,
                        projection: s.projection, source: s.source, laneHalf: smap.laneHalf, stepLen: smap.stepLen,
                        objMode: s.objMode, wcfg: s.worldmapConfig, tilt: s.tilt, gh: s.gh, gw: s.gw)
    }

    static func newTwin(_ s: RunState, _ smap: StaticMap) -> StaticMap {
        StaticMap(present: Array(0..<min(s.classNames.count, 256)), classNames: s.classNames, config: s.config,
                  hfovDeg: s.settings.hfovDeg, cameraHeightM: s.settings.cameraHeightM,
                  useHorizon: s.settings.useHorizon, kLens: s.kLens, latOff: s.latOff,
                  projection: s.projection, source: s.source, laneHalf: smap.laneHalf, stepLen: smap.stepLen,
                  objMode: s.objMode, wcfg: s.worldmapConfig, tilt: s.tilt, gh: s.gh, gw: s.gw)
    }

    /// Every world-map state of the new map against the legacy one; returns what differs.
    @_optimize(speed)
    static func compare(_ a: StaticMap, _ b: LegacyStaticMap, votes: Bool, _ probe: WorldMapProbe? = nil) -> [String] {
        var bad: [String] = []
        func chk(_ ok: Bool, _ what: String) { if !ok { bad.append(what) } }
        chk(a.classes == b.classes, "classes")
        chk(a.conf == b.conf, "conf")
        chk(same(a.pose.0, b.pose.0) && same(a.pose.1, b.pose.1) && same(a.pose.2, b.pose.2), "pose")
        chk(a.solid == b.solid, "solid")
        chk(a.solidGhost == b.solidGhost, "solidGhost")
        chk(a.wallSolid == b.wallSolid, "wallSolid")
        chk(a.corrFull == b.corrFull, "corrFull")
        chk(a.bRr == b.bRr && a.bCc == b.bCc && a.bRow == b.bRow && a.bCol == b.bCol, "bases")
        chk(a.stationary == b.stationary && a.frameI == b.frameI, "stationary / frame")
        let wa = a.wm, wb = b.wm
        chk(same(wa.alignTh, wb.alignTh) && same(wa.alignDeg, wb.alignDeg) && same(wa.alignM, wb.alignM), "align")
        chk(same(wa.agree, wb.agree) && same(wa.agreePrior, wb.agreePrior), "agree")
        chk(same(wa.lastPose.0, wb.lastPose.0) && same(wa.lastPose.1, wb.lastPose.1) && same(wa.lastPose.2, wb.lastPose.2), "lastPose")
        chk(a.ob.seen == b.ob.seen, "seen")
        chk(a.ob.rayClear == b.ob.rayClear, "rayClear")
        chk(a.ob.rayHidden == b.ob.rayHidden, "rayHidden")
        chk(same(a.ob.lastHorizon, b.ob.lastHorizon), "lastHorizon")
        let fa = wa.fusion, fb = wb.fusion
        chk(same(fa.x0, fb.x0) && same(fa.y0, fb.y0), "x0 / y0")
        if let ta = fa.tr, let tb = fb.tr {
            chk(ta.inferred == tb.inferred && ta.strip == tb.strip && ta.strong == tb.strong, "traffic grids")
            chk(ta.strips.count == tb.strips.count
                && zip(ta.strips, tb.strips).allSatisfy { $0.surface == $1.surface && $0.counts == $1.counts
                    && same($0.seconds, $1.seconds) && $0.strong == $1.strong }, "traffic strips")
        }
        if votes {
            probe?.votesCompared += 1
            let n = fa.n, K = fa.K
            chk(K == fb.votes.count && n == fb.n, "vote layout")
            if K == fb.votes.count && n == fb.n {
                var firstBad: String?
                outer: for i in 0..<n {
                    for j in 0..<n {
                        let base = fa.physCell(i, j) * K
                        for k in 0..<K where fa.votes[base + k].bitPattern != fb.votes[k][i * n + j].bitPattern {
                            firstBad = "votes layer \(k) cell (\(i), \(j))"
                            break outer
                        }
                    }
                }
                if let firstBad { bad.append(firstBad) }
                chk(fa.logicalCount() == fb.count, "count")
            }
        }
        return bad
    }

    /// The face / edge readout and the per-item results of one item on the new and the legacy map.
    static func compareItems(_ a: Item, _ b: Item, _ ctx: String) -> [String] {
        var bad: [String] = []
        if a.faceEdge != b.faceEdge { bad.append("\(ctx) faceEdge") }
        if a.mapSource != b.mapSource || a.mapJudged != b.mapJudged || a.mapCells != b.mapCells { bad.append("\(ctx) map fields") }
        if !same(a.distanceM, b.distanceM) || !same(a.lateralM, b.lateralM) || !same(a.bearing, b.bearing) { bad.append("\(ctx) position") }
        if a.mapWorld != b.mapWorld { bad.append("\(ctx) mapWorld") }
        return bad
    }

    /// The state of a first frame of a clip (setup done), for the synthetic tests.
    static func firstState(_ name: String) throws -> RunState {
        let g = try GoldenCase(name)
        let inp = g.inputs
        let r = LiveRunner(base: LiveRunnerTests.base(g), stages: Stages.all, refresh: false, lidarProvider: inp.lidar)
        r.step(LiveRunnerTests.frame(inp, 0), motion: inp.motion, sensors: inp.sensors)
        return try #require(r.state)
    }

    // MARK: - golden clips through LiveRunner

    @Test("Golden clips through LiveRunner: every world-map output equals the v26.4.4 map, per frame",
          arguments: S2SceneTests.cases)
    func golden(_ name: String) throws {
        let g = try GoldenCase(name)
        let inp = g.inputs
        let probe = WorldMapProbe()
        var stages: [Stage] = []
        for st in Stages.all {
            if st.name == "worldmap_step" {   // the shapes as `measure` saw them (a later step of the stage may clear them)
                stages.append(Stage(name: "probe_shapes", reads: [], writes: [], configSection: nil) { _, f in
                    probe.shapes = [:]
                    for it in f.items ?? [] { probe.shapes[ObjectIdentifier(it)] = it.shape }
                })
            }
            stages.append(st)
            if st.name == "worldmap_step" {
                stages.append(Stage(name: "probe_map", reads: [], writes: [], configSection: nil) { s, f in
                    guard let smap = s.smap else { return }
                    if probe.legacy == nil { probe.legacy = Self.legacyTwin(s, smap) }
                    guard let old = probe.legacy else { return }
                    if s.walkOn { old.setWalkYaw(f.walkYaw) }
                    let frameIn = f.frameIn ?? .null
                    var itemBad: [String] = []
                    if f.keyframe {
                        old.update(f.t, f.i, frameIn, f.dmap, f.grid.data)
                        for it in f.items ?? [] where it.group == "static" {
                            // both maps judged at the same point (after the stage, with the shape `measure` saw): the
                            // stage's own value was taken in a different state, so it is not comparable with the twin's
                            let stageFE = it.faceEdge
                            let keepShape = it.shape
                            if let sh = probe.shapes[ObjectIdentifier(it)] { it.shape = sh }
                            smap.faceedge(it)
                            let newFE = it.faceEdge
                            old.faceedge(it)
                            let oldFE = it.faceEdge
                            it.shape = keepShape
                            if oldFE != newFE { itemBad.append("item \(it.trackId) faceEdge new \(String(describing: newFE?.canonical)) old \(String(describing: oldFE?.canonical))") }
                            if newFE != nil { probe.faceEdges += 1 }
                            it.faceEdge = stageFE
                        }
                        probe.keyframes += 1
                    } else {
                        old.advance(f.t, f.i, frameIn)
                    }
                    probe.frames += 1
                    if probe.lastX0 == probe.lastX0, !Self.same(smap.wm.fusion.x0, probe.lastX0) || !Self.same(smap.wm.fusion.y0, probe.lastY0) {
                        probe.recentres += 1
                    }
                    probe.lastX0 = smap.wm.fusion.x0; probe.lastY0 = smap.wm.fusion.y0
                    probe.solidCells += smap.solid.reduce(0) { $0 + ($1 ? 1 : 0) }
                    let bad = Self.compare(smap, old, votes: f.i % 8 == 0 || (probe.recentres > 0 && f.i % 4 == 0), probe) + itemBad
                    if smap.corridor() != old.corridor() { probe.fail("frame \(f.i) corridor") }
                    if f.keyframe && smap.blockedAhead(s.blkCfg) != old.blockedAhead(s.blkCfg) { probe.fail("frame \(f.i) blockedAhead") }
                    if !bad.isEmpty { probe.fail("frame \(f.i): \(bad.joined(separator: ", "))") }
                })
            }
            if st.name == "worldmap_keeps" {
                stages.append(Stage(name: "probe_keeps", reads: [], writes: [], configSection: nil) { s, f in
                    guard let smap = s.smap, let old = probe.legacy else { return }
                    for it in f.items ?? [] where smap.keeps(it) != old.keeps(it) { probe.fail("frame \(f.i) keeps \(it.trackId)") }
                })
            }
            if st.name == "worldtracks" {
                stages.append(Stage(name: "probe_traffic", reads: [], writes: [], configSection: nil) { s, f in
                    guard s.wtracks.on, let smap = s.smap, let old = probe.legacy else { return }
                    old.wm.fusion.trafficUpdate(f.t, f.wtOut, smap.pose)
                })
            }
        }
        let r = LiveRunner(base: LiveRunnerTests.base(g), stages: stages, refresh: false, lidarProvider: inp.lidar)
        for i in 0..<inp.times.count {
            r.step(LiveRunnerTests.frame(inp, i), motion: inp.motion, sensors: inp.sensors)
        }
        #expect(probe.frames == inp.times.count)
        #expect(probe.failures.isEmpty, "\(probe.failures)")
        print("WORLDMAP-EXACT|\(name)|frames \(probe.frames) key \(probe.keyframes) votes compared \(probe.votesCompared) face/edge items \(probe.faceEdges) recentres \(probe.recentres) solid cells \(probe.solidCells)")
    }

    // MARK: - synthetic scenes

    /// A block scene: columns in bands, each with an object class above a surface class and sky above that.
    struct Scene {
        var grid: [UInt8]
        var depth: DepthMap
        var bands: [(c0: Int, c1: Int, top: Int, bottom: Int, cls: UInt8)]
    }

    static func scene(_ rng: inout WMMix, gh: Int, gw: Int, surfaces: [UInt8], objects: [UInt8], sky: UInt8?) -> Scene {
        var grid = [UInt8](repeating: sky ?? objects[0], count: gh * gw)
        let dh = 48, dw = 64
        var depth = [Float](repeating: .nan, count: dh * dw)
        var bands: [(c0: Int, c1: Int, top: Int, bottom: Int, cls: UInt8)] = []
        // the ground: a surface class per band of rows
        var row = gh * 6 / 10
        while row < gh {
            let h = max(2, rng.int(gh / 6) + 2)
            let cls = surfaces[rng.int(surfaces.count)]
            for r in row..<min(gh, row + h) { for c in 0..<gw { grid[r * gw + c] = cls } }
            row += h
        }
        for r in (gh * 4 / 10)..<(gh * 6 / 10) { for c in 0..<gw { grid[r * gw + c] = surfaces[0] } }
        var c0 = 0
        while c0 < gw {
            let c1 = min(gw, c0 + 6 + rng.int(max(1, gw / 6)))
            if rng.unit() < 0.7 {
                let top = gh / 5 + rng.int(max(1, gh / 4))
                let bottom = min(gh * 6 / 10 + rng.int(max(1, gh / 8)), gh - 1)
                let cls = objects[rng.int(objects.count)]
                if bottom > top {
                    for r in top..<bottom { for c in c0..<c1 { grid[r * gw + c] = cls } }
                    bands.append((c0, c1, top, bottom, cls))
                    let d = Float(rng.uniform(1.5, 14.0))
                    for r in (top * dh / gh)...min(dh - 1, (bottom * dh / gh)) {
                        for c in (c0 * dw / gw)...min(dw - 1, (c1 * dw / gw)) { depth[r * dw + c] = (rng.unit() < 0.03 ? Float.nan : d) }
                    }
                }
            }
            c0 = c1
        }
        // the ground's depth: grows towards the top rows
        for r in (dh * 6 / 10)..<dh { for c in 0..<dw where depth[r * dw + c].isNaN { depth[r * dw + c] = Float(30.0 / Double(r - dh / 2 + 1)) } }
        return Scene(grid: grid, depth: DepthMap(width: dw, height: dh, data: depth), bands: bands)
    }

    enum Pattern { case cardinal, randomWalk, stationary }

    /// Runs the new and the legacy map side by side on random scenes along a walk and compares them every frame.
    static func walk(seed: UInt64, frames: Int, pattern: Pattern, label: String) throws -> (recentres: Int, votes: Int, faceEdges: Int) {
        let s = try firstState("t0003-0015__lidar")
        let proto = try #require(s.smap)
        let a = newTwin(s, proto), b = legacyTwin(s, proto)
        var rng = WMMix(s: seed)
        let kind = a.wm.kind
        let surfaces = (0..<min(s.classNames.count, 256)).filter { kind[$0] == WorldmapKinds.surface }.map { UInt8($0) }
        let objects = (0..<min(s.classNames.count, 256)).filter { kind[$0] == WorldmapKinds.object }.map { UInt8($0) }
        let sky = s.classNames.firstIndex(of: "nature sky").map { UInt8($0) } ?? s.classNames.firstIndex(of: "sky").map { UInt8($0) }
        let judged = a.judged.sorted()
        var scn = scene(&rng, gh: s.gh, gw: s.gw, surfaces: surfaces, objects: objects, sky: sky)
        var t = 0.0, heading = 0.0
        var recentres = 0, votesCompared = 0, faceEdges = 0
        var lastX0 = a.wm.fusion.x0, lastY0 = a.wm.fusion.y0
        var failures: [String] = []
        for i in 0..<frames {
            let phase = i / 10
            if i % 10 == 0 { scn = scene(&rng, gh: s.gh, gw: s.gw, surfaces: surfaces, objects: objects, sky: sky) }
            var speed: Double, dt = 1.0
            switch pattern {
                case .cardinal:
                    heading = Double((phase / 3) % 4) * 90.0 + rng.uniform(-3, 3)   // north, east, south, west, ...
                    speed = rng.uniform(2.0, 9.0)
                    if i == 47 { speed = 60.0 }                                     // one jump of 60 m
                    if i == 95 { speed = 95.0; heading += 45 }                      // and one beyond the window (> 64 m)
                case .randomWalk:
                    heading += rng.uniform(-40, 40)
                    speed = rng.unit() < 0.15 ? 0 : rng.uniform(0.5, 12.0)
                    dt = rng.uniform(0.2, 1.5)
                case .stationary:
                    speed = 0
                    heading = 20
                    dt = 0.3
            }
            t += dt
            var ego: [(String, JSONValue)] = [("speedMps", jnum(speed)), ("headingDeg", jnum(heading)),
                                              ("stationary", .bool(pattern == .stationary || speed == 0))]
            if rng.unit() < 0.5 { ego.append(("rollCorrectDeg", jnum(rng.uniform(-6, 6)))) }
            if rng.unit() < 0.5 { ego.append(("pitchRateDegS", jnum(rng.uniform(0, 40)))) }
            if rng.unit() < 0.3 { ego += [("cameraHeightSource", .string("lidar")), ("cameraHeightM", jnum(rng.uniform(1.0, 1.5)))] }
            let useDepth = rng.unit() < 0.8
            let frame = jobj([("horizon", jnum(rng.uniform(0.35, 0.5))), ("scale", jnum(rng.uniform(0.9, 1.1))),
                              ("depthScale", useDepth ? jnum(rng.uniform(0.8, 1.2)) : .null), ("dcorr", .null),
                              ("ego", jobj(ego))])
            let dmap: DepthMap? = useDepth && rng.unit() < 0.9 ? scn.depth : nil
            let keyframe = rng.unit() < 0.85
            if keyframe {
                a.update(t, i, frame, dmap, scn.grid)
                b.update(t, i, frame, dmap, scn.grid)
                // static items on this scene's bands: the same two items measured on each map
                for (q, band) in scn.bands.prefix(4).enumerated() {
                    func mk() -> Item {
                        let it = Item(group: "static", className: judged.isEmpty ? "building" : judged[q % judged.count],
                                      bbox: [0.2, 0.2, 0.5, 0.8], contactY: 0.8, distanceM: 4.0, lateralM: 0.3, bearing: 4.0, clock: 12,
                                      pan: 0.0, areaFrac: 0.05, clipped: false, touches: true, laneHit: q % 2 == 0, alongPath: q % 3 == 0,
                                      laneCover: 0.2)
                        it.trackId = q + 1
                        let w = band.c1 - band.c0, h = band.bottom - band.top
                        it.shape = ItemShape(mask: [Bool](repeating: true, count: w * h), width: w, height: h, col0: band.c0, row0: band.top)
                        return it
                    }
                    let ia = mk(), ib = mk()
                    a.measure(ia); b.measure(ib)
                    if ia.faceEdge != nil { faceEdges += 1 }
                    failures += compareItems(ia, ib, "frame \(i) item \(q)")
                    if a.keeps(ia) != b.keeps(ib) { failures.append("frame \(i) item \(q) keeps") }
                }
            } else {
                a.advance(t, i, frame)
                b.advance(t, i, frame)
            }
            let moved = !same(a.wm.fusion.x0, lastX0) || !same(a.wm.fusion.y0, lastY0)
            if moved { recentres += 1 }
            lastX0 = a.wm.fusion.x0; lastY0 = a.wm.fusion.y0
            let doVotes = moved || i % 5 == 0 || i == frames - 1
            if doVotes { votesCompared += 1 }
            var bad = compare(a, b, votes: doVotes)
            if a.corridor() != b.corridor() { bad.append("corridor") }
            if keyframe && a.blockedAhead(s.blkCfg) != b.blockedAhead(s.blkCfg) { bad.append("blockedAhead") }
            if !bad.isEmpty { failures.append("frame \(i): \(bad.joined(separator: ", "))") }
            if failures.count > 6 { break }
        }
        #expect(failures.isEmpty, "\(label): \(failures.prefix(8))")
        return (recentres, votesCompared, faceEdges)
    }

    @Test("A long walk (both axes, both directions, jumps) forces many recentres: the votes follow the legacy map")
    func longWalk() throws {
        let r = try Self.walk(seed: 2645, frames: 120, pattern: .cardinal, label: "cardinal")
        #expect(r.recentres >= 20, "only \(r.recentres) recentres")
        print("WORLDMAP-EXACT|long walk|recentres \(r.recentres) votes compared \(r.votes) face/edge \(r.faceEdges)")
    }

    @Test("Random observation scenes with a random walk (turns, stops, irregular steps)", arguments: [11, 12, 13])
    func randomWalk(_ seed: Int) throws {
        let r = try Self.walk(seed: UInt64(seed), frames: 70, pattern: .randomWalk, label: "random \(seed)")
        print("WORLDMAP-EXACT|random walk \(seed)|recentres \(r.recentres) votes compared \(r.votes) face/edge \(r.faceEdges)")
    }

    @Test("Random scenes seen again and again from one place (the votes saturate, solid cells, face / edge test)")
    func stationaryScenes() throws {
        let r = try Self.walk(seed: 77, frames: 60, pattern: .stationary, label: "stationary")
        print("WORLDMAP-EXACT|stationary|recentres \(r.recentres) votes compared \(r.votes) face/edge \(r.faceEdges)")
    }

    // MARK: - parts

    /// A small fusion on its own: n = 64 cells.
    static func smallFusion(layers: Int) -> (Fusion, [UInt8]) {
        let cfg = jobj([("cellM", jnum(0.1)), ("windowM", jnum(6.4)), ("decay", .string("none")), ("conflictFactor", jnum(0.4)), ("voteCap", jnum(6.0))])
        var kind = [UInt8](repeating: 0, count: 256)
        for k in 0..<layers { kind[k] = k % 2 == 0 ? WorldmapKinds.surface : WorldmapKinds.object }
        let f = Fusion(cfg, kind: kind, present: Array(0..<layers), startXY: (0, 0), names: nil, traffic: false)
        return (f, kind)
    }

    @Test("shiftToroidal == Fusion.shift (copy) on random shifts, zero, negative and beyond the window; votes and counts")
    func toroidalShift() {
        var rng = WMMix(s: 4_5)
        for layers in [1, 2, 5, 9] {
            let (f, _) = Self.smallFusion(layers: layers)
            let n = f.n, K = f.K
            // reference model: layer-major logical arrays
            var ref = [[Float]](repeating: [Float](repeating: 0, count: n * n), count: K)
            var refCount = [UInt16](repeating: 0, count: n * n)
            for step in 0..<400 {
                // random writes through the toroidal index
                for _ in 0..<300 {
                    let i = rng.int(n), j = rng.int(n), k = rng.int(K)
                    let v = Float(rng.uniform(0.0, 4.0))
                    f.votes[f.physCell(i, j) * K + k] += v
                    ref[k][i * n + j] += v
                    f.count[f.physCell(i, j)] &+= 1
                    refCount[i * n + j] &+= 1
                }
                var sy = 0, sx = 0
                switch step % 6 {
                    case 0: sy = rng.int(21) - 10; sx = rng.int(21) - 10
                    case 1: sy = 0; sx = rng.int(9) - 4
                    case 2: sy = rng.int(9) - 4; sx = 0
                    case 3: sy = n + rng.int(5); sx = rng.int(7) - 3        // beyond the window
                    case 4: sy = -(n - 1); sx = n - 1                       // one cell of overlap
                    default: sy = rng.int(2 * n + 1) - n; sx = rng.int(2 * n + 1) - n
                }
                if step % 7 == 0 { sy = 0; sx = 0 }
                f.shiftToroidal(sy, sx)
                ref = ref.map { Fusion.shift($0, n, sy, sx, Float(0)) }
                refCount = Fusion.shift(refCount, n, sy, sx, UInt16(0))
                for k in 0..<K where f.logicalVotes(k).map(\.bitPattern) != ref[k].map(\.bitPattern) {
                    Issue.record("layers \(layers) step \(step) shift (\(sy), \(sx)): layer \(k) differs")
                    return
                }
                if f.logicalCount() != refCount {
                    Issue.record("layers \(layers) step \(step) shift (\(sy), \(sx)): counts differ")
                    return
                }
            }
        }
    }

    /// New and legacy fusions with the run's real world-map config (traffic layer on).
    static func trafficFusions(_ s: RunState) throws -> (Fusion, LegacyFusion) {
        let smap = try #require(s.smap)
        let cfg = smap.wm.cfg
        let kind = smap.wm.kind
        let present = Array(0..<min(s.classNames.count, 256))
        let a = Fusion(cfg, kind: kind, present: present, startXY: (0, 0), names: s.classNames, traffic: true)
        let b = LegacyFusion(cfg, kind: kind, present: present, startXY: (0, 0), names: s.classNames, traffic: true)
        return (a, b)
    }

    @Test("replaceable (precomputed layers and thresholds, second-largest pass) == the reference on random vote vectors")
    func replaceableRandom() throws {
        let s = try Self.firstState("t0003-0015__lidar")
        let (a, b) = try Self.trafficFusions(s)
        let ta = try #require(a.tr), tb = try #require(b.tr)
        let K = a.K
        #expect(K == b.votes.count)
        var rng = WMMix(s: 99)
        let classIds = (0..<min(s.classNames.count, 255)).map { UInt8($0) }
        var checked = 0, trues = 0, splits = 0
        for trial in 0..<120_000 {
            var v = [Float](repeating: 0, count: K)
            switch trial % 6 {
                case 0: for k in 0..<K { v[k] = Float(rng.uniform(0, 2)) }                             // dense
                case 1: for _ in 0..<(1 + rng.int(3)) { v[rng.int(K)] = Float(rng.uniform(0, 3)) }    // sparse
                case 2: let x = Float(rng.uniform(0.1, 2)); for k in 0..<K where rng.unit() < 0.3 { v[k] = x }   // ties
                case 3: for k in a.surfLayers where rng.unit() < 0.5 { v[k] = Float(rng.int(4)) * 0.5 }           // coarse values, ties
                case 4:                                                                               // two large surface layers
                    if a.surfLayers.count >= 2 {
                        v[a.surfLayers[rng.int(a.surfLayers.count)]] = Float(rng.uniform(1, 3))
                        v[a.surfLayers[rng.int(a.surfLayers.count)]] = Float(rng.uniform(0.3, 3))
                    }
                default: for k in 0..<K { v[k] = rng.unit() < 0.5 ? 0 : Float(rng.uniform(0, 6)) }
            }
            if trial % 997 == 0, let k = a.surfLayers.first { v[k] = .nan }                           // a NaN vote
            let strong = rng.unit() < 0.5
            let inferred = classIds[rng.int(classIds.count)]
            tb.inferred[0] = inferred; tb.strong[0] = strong
            ta.inferred[0] = inferred; ta.strong[0] = strong
            let want = b.replaceable(v, 0, true)
            let got = v.withUnsafeBufferPointer { a.replaceable($0.baseAddress!, strong, inferred) }
            if want != got {
                Issue.record("trial \(trial): replaceable \(got) vs \(want) for \(v)")
                return
            }
            checked += 1
            if want { trues += 1 }
            if !want && trial % 6 == 4 { splits += 1 }
        }
        #expect(checked == 120_000 && trues > 100 && trues < checked - 100, "trues \(trues) of \(checked)")
        print("WORLDMAP-EXACT|replaceable|\(checked) vectors, \(trues) replaceable, \(splits) kept in two-layer cases")
    }

    @Test("localOrientation (bounded to the occupied rows / columns) == the unbounded one, bitwise, on random masks")
    func localOrientationRandom() throws {
        let cfg = FaceEdge.settings(jobj([("enabled", .bool(true))]))
        let legacy = LegacyFaceEdge.self
        var rng = WMMix(s: 31)
        let h = 200, w = 200, cell = 0.1
        var checked = 0, nonNeg = 0
        for trial in 0..<60 {
            var fam = [Bool](repeating: false, count: h * w)
            switch trial % 10 {
                case 0: break                                                                   // empty
                case 1: fam[rng.int(h) * w + rng.int(w)] = true                                 // one cell
                case 2: for p in fam.indices { fam[p] = true }                                   // full
                case 3:                                                                         // a thin wall line
                    let c = rng.int(w), r0 = rng.int(h / 2)
                    for r in r0..<min(h, r0 + 60) { fam[r * w + c] = true }
                case 4: for _ in 0..<40 { fam[rng.int(h) * w + rng.int(w)] = true }             // scattered
                case 5:                                                                         // corners and borders
                    fam[0] = true; fam[w - 1] = true; fam[(h - 1) * w] = true; fam[h * w - 1] = true
                case 6:                                                                         // a blob at the border
                    for r in 0..<12 { for c in 0..<9 { fam[r * w + c] = rng.unit() < 0.7 } }
                case 7:                                                                         // two far patches
                    for r in 20..<40 { for c in 30..<36 { fam[r * w + c] = true } }
                    for r in 150..<190 { for c in 160..<165 { fam[r * w + c] = true } }
                case 8:                                                                         // a diagonal wall
                    for k in 0..<120 { let r = 10 + k, c = 20 + k / 2; if r < h && c < w { fam[r * w + c] = true; if c + 1 < w { fam[r * w + c + 1] = true } } }
                default:                                                                        // random rectangle clusters
                    for _ in 0..<(1 + rng.int(4)) {
                        let r0 = rng.int(h - 5), c0 = rng.int(w - 5), hh = 1 + rng.int(30), ww = 1 + rng.int(12)
                        for r in r0..<min(h, r0 + hh) { for c in c0..<min(w, c0 + ww) { fam[r * w + c] = rng.unit() < 0.9 } }
                    }
            }
            for variant in 0..<3 {
                var c = cfg
                if variant == 1 { c = c.merged(jobj([("crossMinCells", jnum(3.0)), ("crossElongation", jnum(1.2)), ("crossRadiusM", jnum(0.3))])) }
                if variant == 2 { c = c.merged(jobj([("crossMinCells", jnum(0.0))])) }               // the full path
                let a = FaceEdge.localOrientation(fam, h, w, cell, c)
                let b = legacy.localOrientation(fam, h, w, cell, c)
                guard a.count == b.count, zip(a, b).allSatisfy({ $0.bitPattern == $1.bitPattern || ($0.isNaN && $1.isNaN) }) else {
                    Issue.record("trial \(trial) variant \(variant): localOrientation differs")
                    return
                }
                checked += 1
                nonNeg += a.filter { $0 >= 0 }.count
            }
        }
        #expect(nonNeg > 100, "only \(nonNeg) oriented cells were exercised")
        print("WORLDMAP-EXACT|localOrientation|\(checked) masks, \(nonNeg) oriented cells")
    }

    // MARK: - timing

    @Test("Per-part timings, old vs new (print only): snapshot, observe, fusion update, measure")
    func timing() throws {
        let s = try Self.firstState("t0003-0015__lidar")
        let proto = try #require(s.smap)
        let a = Self.newTwin(s, proto), b = Self.legacyTwin(s, proto)
        var rng = WMMix(s: 5)
        let kind = a.wm.kind
        let surfaces = (0..<min(s.classNames.count, 256)).filter { kind[$0] == WorldmapKinds.surface }.map { UInt8($0) }
        let objects = (0..<min(s.classNames.count, 256)).filter { kind[$0] == WorldmapKinds.object }.map { UInt8($0) }
        let sky = s.classNames.firstIndex(of: "nature sky").map { UInt8($0) } ?? s.classNames.firstIndex(of: "sky").map { UInt8($0) }
        let judged = a.judged.sorted()
        let scn = Self.scene(&rng, gh: s.gh, gw: s.gw, surfaces: surfaces, objects: objects, sky: sky)
        func frame(_ speed: Double) -> JSONValue {
            jobj([("horizon", jnum(0.42)), ("scale", jnum(1.0)), ("depthScale", jnum(1.0)), ("dcorr", .null),
                  ("ego", jobj([("speedMps", jnum(speed)), ("headingDeg", jnum(10)), ("stationary", .bool(false)),
                                ("pitchRateDegS", jnum(3.0))]))])
        }
        func items() -> [Item] {
            scn.bands.prefix(5).enumerated().map { q, band in
                let it = Item(group: "static", className: judged.isEmpty ? "building" : judged[q % judged.count],
                              bbox: [0.2, 0.2, 0.5, 0.8], contactY: 0.8, distanceM: 4.0, lateralM: 0.3, bearing: 4.0, clock: 12,
                              pan: 0.0, areaFrac: 0.05, clipped: false, touches: true, laneHit: true, alongPath: false, laneCover: 0.2)
                it.trackId = q + 1
                let w = band.c1 - band.c0, h = band.bottom - band.top
                it.shape = ItemShape(mask: [Bool](repeating: true, count: w * h), width: w, height: h, col0: band.c0, row0: band.top)
                return it
            }
        }
        // warm up: 40 frames at 1 m per frame
        var t = 0.0
        for i in 0..<40 { t += 1.0; a.update(t, i, frame(1.0), scn.depth, scn.grid); b.update(t, i, frame(1.0), scn.depth, scn.grid) }
        func median(_ x: [Double]) -> Double { x.sorted()[x.count / 2] }
        func ms(_ body: () -> Void) -> Double {
            let t0 = ContinuousClock.now
            body()
            let d = ContinuousClock.now - t0
            return Double(d.components.seconds) * 1e3 + Double(d.components.attoseconds) / 1e15
        }
        var snapA: [Double] = [], snapB: [Double] = [], obsA: [Double] = [], obsB: [Double] = []
        var fusA: [Double] = [], fusB: [Double] = [], meaA: [Double] = [], meaB: [Double] = []
        var totA: [Double] = [], totB: [Double] = []
        let n = 25
        for i in 0..<n {
            t += 1.0
            let fr = frame(1.0)
            // observe + fusion update + snapshot of each, timed apart (pose advanced by the wm)
            let pa = a.wm.lastPose, pb = b.wm.lastPose
            var oa: (obs: [UInt8], w: [Float])!, ob: (obs: [UInt8], w: [Float])!
            obsA.append(ms { oa = a.wm.observer.observe(scn.grid, fr, scn.depth) })
            obsB.append(ms { ob = b.wm.observer.observe(scn.grid, fr, scn.depth) })
            fusA.append(ms { a.wm.fusion.update(t, pa, oa.obs, oa.w, a.wm.observer) })
            fusB.append(ms { b.wm.fusion.update(t, pb, ob.obs, ob.w, b.wm.observer) })
            snapA.append(ms { _ = a.wm.fusion.snapshot(t, pa, a.wm.observer) })
            snapB.append(ms { _ = b.wm.fusion.snapshot(t, pb, b.wm.observer) })
            // a whole frame: update (step + object bases) and the per-item measure
            let ia = items(), ib = items()
            totA.append(ms { a.update(t, 40 + i, fr, scn.depth, scn.grid) })
            totB.append(ms { b.update(t, 40 + i, fr, scn.depth, scn.grid) })
            meaA.append(ms { for it in ia { a.measure(it) } })
            meaB.append(ms { for it in ib { b.measure(it) } })
        }
        func line(_ name: String, _ x: [Double], _ y: [Double]) -> String {
            func f(_ v: Double) -> String { String(format: "%.2f", v) }
            return "\(name): old \(f(median(y))) ms, new \(f(median(x))) ms (x\(String(format: "%.1f", median(y) / max(median(x), 1e-9))))"
        }
        print("WORLDMAP-TIMING|" + [line("snapshot", snapA, snapB), line("observe", obsA, obsB), line("fusion.update", fusA, fusB),
                                    line("StaticMap.update (observe + fusion + snapshot + bases)", totA, totB),
                                    line("measure (5 items)", meaA, meaB)].joined(separator: " | "))
    }
}
