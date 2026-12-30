//
//  DetectionExactTests.swift
//  HackEyeTests
//
//  HKA26.4 26.4.7 (exact step): detection against the v26.4.5 implementation (`Legacy/LegacyDetection.swift`), bit for bit.
//  * (a) the items of every frame of the six golden clips through `LiveRunner`: a probe stage after `detection` runs the new
//    and the legacy `detectItems` (+ the fixed-lane features) on the same inputs, in the same state, and compares every
//    field the detection sets (never a stage-time value against a later recomputation).
//  * (b) `LidarDepth.fitPlane` and `Anchors.planeFit` against the legacy fits on random point clouds over many frames,
//    with the RNG stream after each fit.
//  * (c) `DetectionLabels` against `NDImage.label` + `findObjects` on random class grids and horizons.
//  * The detection time split (print only).
//

import Foundation
import Testing
@testable import HackEye

struct DetMix: RandomNumberGenerator {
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

final class DetectionProbe: @unchecked Sendable {
    var failures: [String] = []
    var frames = 0, items = 0, fixedFrames = 0, splitItems = 0, shapes = 0
    func fail(_ s: String) { if failures.count < 12 { failures.append(s) } }
}

@Suite("26.4.7 detection: exact against the v26.4.5 implementation", .serialized, .enabled(if: DeepTests.on))
struct DetectionExactTests {

    static func same(_ a: Double, _ b: Double) -> Bool { a.bitPattern == b.bitPattern || (a.isNaN && b.isNaN) }
    static func same(_ a: [Double], _ b: [Double]) -> Bool { a.count == b.count && zip(a, b).allSatisfy { same($0, $1) } }

    /// Every field `detectItems` sets; empty = equal.
    static func diff(_ a: Item, _ b: Item) -> [String] {
        var d: [String] = []
        func chk(_ name: String, _ ok: Bool) { if !ok { d.append(name) } }
        chk("group", a.group == b.group); chk("className", a.className == b.className)
        chk("bbox", same(a.bbox, b.bbox))
        chk("contactY", same(a.contactY, b.contactY)); chk("distanceM", same(a.distanceM, b.distanceM))
        chk("lateralM", same(a.lateralM, b.lateralM)); chk("bearing", same(a.bearing, b.bearing))
        chk("clock", a.clock == b.clock); chk("pan", same(a.pan, b.pan)); chk("areaFrac", same(a.areaFrac, b.areaFrac))
        chk("clipped", a.clipped == b.clipped); chk("touches", a.touches == b.touches)
        chk("laneHit", a.laneHit == b.laneHit); chk("alongPath", a.alongPath == b.alongPath)
        chk("laneCover", same(a.laneCover, b.laneCover)); chk("clockQ", a.clockQ == b.clockQ)
        chk("clockText", a.clockText == b.clockText); chk("contactYRaw", same(a.contactYRaw, b.contactYRaw))
        chk("areaM2", same(a.areaM2, b.areaM2)); chk("people", a.people == b.people); chk("fast", a.fast == b.fast)
        chk("thin", a.thin == b.thin); chk("landmark", a.landmark == b.landmark)
        chk("baseRow", a.baseRow == b.baseRow); chk("baseCol", a.baseCol == b.baseCol); chk("tree", a.tree == b.tree)
        switch (a.shape, b.shape) {
            case (nil, nil): break
            case let (x?, y?): chk("shape", x.mask == y.mask && x.width == y.width && x.height == y.height && x.col0 == y.col0 && x.row0 == y.row0)
            default: chk("shape nil", false)
        }
        switch (a.fullRef, b.fullRef) {
            case (nil, nil): break
            case let (x?, y?):
                chk("fullRef", x.rows == y.rows && x.cols == y.cols && x.label == y.label && x.labels.width == y.labels.width
                    && x.labels.height == y.labels.height && x.labels.data == y.labels.data)
            default: chk("fullRef nil", false)
        }
        return d
    }

    /// `Stages.featuresFixedLane` on the legacy `detectItems`.
    static func legacyFixedLane(_ s: RunState, _ f: FrameState, _ items: [Item]) -> [Item] {
        let only = Set(s.geoCfg["featuresFixedLaneClasses"].strings ?? [])
        var featIds = s.ids!
        var it2: [String: [Int]] = [:]
        for (g, cl) in s.ids.items { it2[g] = g == "feature" ? cl.filter { only.isEmpty || only.contains(s.ids.names[$0]) } : [] }
        featIds.items = it2
        let geoFixed = Stages.frameGeometry(s, f, cone: nil)
        var cfg = s.config
        var geom = cfg["geometry"]
        geom["dangerConeFromM"] = .null
        cfg["geometry"] = geom
        let fixed = LegacyDetection.detectItems(f.grid, featIds, geoFixed, cfg, dmap: s.relative ? nil : f.dmap)
        return items.filter { $0.group != "feature" || (!only.isEmpty && !only.contains($0.className)) } + fixed
    }

    // MARK: (a) golden clips

    @Test("Golden clips through LiveRunner: the items equal the legacy detection, every frame", arguments: S2SceneTests.cases)
    func golden(_ name: String) throws {
        let g = try GoldenCase(name)
        let inp = g.inputs
        let probe = DetectionProbe()
        var stages: [Stage] = []
        for st in Stages.all {
            stages.append(st)
            guard st.name == "detection" else { continue }
            stages.append(Stage(name: "probe_detection", reads: [], writes: [], configSection: nil) { s, f in
                guard f.keyframe, let geo = f.geo else { return }
                probe.frames += 1
                let cone = s.geoCfg["dangerConeFromM"].double
                let dm: DepthMap? = s.relative ? nil : f.dmap, rd: DepthMap? = s.mobile ? f.dmap : nil
                let labels = DetectionLabels(f.grid, geo.below)
                var new = Detection.detectItems(f.grid, s.ids, geo, s.config, dmap: dm, ratioDmap: rd, labels: labels)
                var old = LegacyDetection.detectItems(f.grid, s.ids, geo, s.config, dmap: dm, ratioDmap: rd)
                if let c = cone, c != 0, s.geoCfg["featuresFixedLane"].bool ?? false {
                    new = Stages.featuresFixedLane(s, f, new, labels: labels)
                    old = Self.legacyFixedLane(s, f, old)
                    probe.fixedFrames += 1
                }
                if new.count != old.count { probe.fail("frame \(f.i): \(new.count) items, legacy \(old.count)"); return }
                for (k, (a, b)) in zip(new, old).enumerated() {
                    let d = Self.diff(a, b)
                    if !d.isEmpty { probe.fail("frame \(f.i) item \(k) \(a.className): \(d.joined(separator: ","))") }
                    probe.items += 1
                    if a.shape != nil { probe.shapes += 1 }
                }
            })
        }
        let r = LiveRunner(base: LiveRunnerTests.base(g), stages: stages, refresh: false, lidarProvider: inp.lidar)
        for i in 0..<inp.times.count { r.step(LiveRunnerTests.frame(inp, i), motion: inp.motion, sensors: inp.sensors) }
        print("DETEXACT|\(name)|keyframes \(probe.frames) (fixed lane \(probe.fixedFrames)), items \(probe.items), failures \(probe.failures.count)")
        #expect(probe.failures.isEmpty, "\(probe.failures)")
        #expect(probe.items > 0)
    }

    // MARK: (c) labelling on random masks

    @Test("DetectionLabels == NDImage.label + findObjects, on random class grids, horizons and shapes")
    func labelsRandom() {
        var rng = DetMix(s: 0x4C41_4245)
        var compared = 0, comps = 0
        for trial in 0..<300 {
            let gw = 3 + rng.int(60), gh = 3 + rng.int(60)
            let nCls = 1 + rng.int(8)
            // blobs: rectangles / noise / stripes, so components are large, thin, nested and touching the borders
            var data = [UInt8](repeating: 0, count: gw * gh)
            switch trial % 3 {
                case 0: for i in data.indices { data[i] = UInt8(rng.int(nCls)) }
                case 1:
                    for _ in 0..<(2 + rng.int(12)) {
                        let r0 = rng.int(gh), c0 = rng.int(gw), r1 = min(gh, r0 + 1 + rng.int(gh)), c1 = min(gw, c0 + 1 + rng.int(gw))
                        let v = UInt8(rng.int(nCls))
                        for r in r0..<r1 { for c in c0..<c1 { data[r * gw + c] = v } }
                    }
                default:
                    for r in 0..<gh { for c in 0..<gw { data[r * gw + c] = UInt8(((r / (1 + trial % 4)) + (c * (trial % 3)) / 7) % nCls) } }
            }
            let horizon = rng.int(gh + 1)
            let below = (0..<gh).map { $0 >= horizon || rng.int(11) == 0 }  // mostly a horizon, some stray rows
            let grid = ClassGrid(width: gw, height: gh, data: data)
            let lab = DetectionLabels(grid, below)
            #expect(lab.matches(grid, below))
            for cid in 0..<min(256, nCls + 2) {
                let mask = (0..<(gw * gh)).map { below[$0 / gw] && Int(data[$0]) == cid }
                let cnt = mask.reduce(0) { $0 + ($1 ? 1 : 0) }
                #expect(lab.belowCount[cid] == cnt)
                if cnt > 0 {
                    let (l0, n0) = NDImage.label(mask, width: gw, height: gh)
                    let o0 = NDImage.findObjects(l0, width: gw, height: gh, count: n0)
                    let (l1, o1) = lab.below(cid)
                    #expect(l0 == l1, "trial \(trial) class \(cid) below labels")
                    #expect(o0.count == o1.count && zip(o0, o1).allSatisfy { $0.rows == $1.rows && $0.cols == $1.cols }, "trial \(trial) objs")
                    comps += n0
                }
                let fm = data.map { Int($0) == cid }
                if fm.contains(true) {
                    let (l0, n0) = NDImage.label(fm, width: gw, height: gh)
                    let o0 = NDImage.findObjects(l0, width: gw, height: gh, count: n0)
                    let (l1, o1) = lab.full(cid)
                    #expect(l0 == l1.data, "trial \(trial) class \(cid) full labels")
                    #expect(o0.count == o1.count && zip(o0, o1).allSatisfy { $0.rows == $1.rows && $0.cols == $1.cols })
                    comps += n0
                }
                compared += 1
            }
            // the cache is only for the grid it was built from
            var other = data; other[rng.int(data.count)] &+= 1
            #expect(!lab.matches(ClassGrid(width: gw, height: gh, data: other), below))
            var other2 = below; other2[rng.int(gh)].toggle()
            #expect(!lab.matches(grid, other2))
        }
        print("DETEXACT|labels|\(compared) class labellings, \(comps) components")
    }

    // MARK: (b) plane fits on random point clouds

    static func lidar(_ cfg: JSONValue, dh: Int, dw: Int, gh: Int, gw: Int) -> LidarDepth {
        LidarDepth(cfg, lens: .fromHfov(65, projection: "rectilinear", w: Double(gw), h: Double(gh)),
                   dh: dh, dw: dw, gh: gh, gw: gw, staticLut: [Bool](repeating: true, count: 8))
    }

    @Test("LidarDepth.fitPlane == the legacy fit on random clouds over many frames, RNG stream included")
    func lidarFitRandom() {
        var rng = DetMix(s: 0x4C49_4441)
        var fits = 0, nils = 0, frames = 0
        for config in 0..<6 {
            var cfg = JSONValue.object(JSONObject())
            cfg["height"] = .object(JSONObject())
            if config % 2 == 1 { cfg["height"]["inlierM"] = .number(["0.02", "0.04", "0.08"][config / 2]) }
            if config >= 2 { cfg["height"]["iterations"] = .number(["100", "37", "150"][config / 2 - 1]) }
            if config == 4 { cfg["height"]["minPoints"] = .number("20") }
            let dh = [24, 31, 48, 19, 64, 7][config], dw = [32, 45, 64, 23, 85, 9][config]
            let gh = 160, gw = 200
            let newL = Self.lidar(cfg, dh: dh, dw: dw, gh: gh, gw: gw)
            let oldL = Self.lidar(cfg, dh: dh, dw: dw, gh: gh, gw: gw)
            for frame in 0..<120 {
                // a ground plane (camera height, pitch) seen through the depth pixels' rays, noise, holes and outliers
                let camH = rng.uniform(0.8, 1.8), pitch = rng.uniform(-0.3, 0.3)
                let noise = rng.uniform(0, 0.08), outliers = rng.uniform(0, 0.5)
                var lid = [Float](repeating: 0, count: dh * dw)
                for k in lid.indices {
                    let yn = newL.yn[k]
                    let u = rng.unit()
                    if u < 0.05 { lid[k] = .nan; continue }
                    if u < 0.1 { lid[k] = 0; continue }
                    if u < 0.1 + outliers { lid[k] = Float(rng.uniform(0.1, 12)); continue }
                    let den = yn - pitch
                    lid[k] = den > 0.02 ? Float(camH / den + rng.uniform(-noise, noise)) : Float(rng.uniform(0.5, 9))
                }
                let region = frame % 7 == 3 ? nil : (0..<(gh * gw)).map { _ in rng.int(10) != 0 }
                let lidIn: [Float]? = frame % 11 == 5 ? nil : lid
                let n = newL.fitPlane(lidIn, region), o = oldL.legacyFitPlane(lidIn, region)
                frames += 1
                switch (n, o) {
                    case (nil, nil): nils += 1
                    case let (a?, b?):
                        fits += 1
                        #expect(Self.same(a.0, b.0) && Self.same(a.1, b.1) && Self.same(a.2, b.2), "config \(config) frame \(frame): \(a) vs \(b)")
                    default: Issue.record("config \(config) frame \(frame): \(String(describing: n)) vs \(String(describing: o))")
                }
                var ra = newL.rng, rb = oldL.rng
                #expect((0..<4).allSatisfy { _ in ra.nextUInt32() == rb.nextUInt32() }, "config \(config) frame \(frame): RNG stream")
            }
        }
        print("DETEXACT|lidar fit|\(frames) frames, \(fits) fits, \(nils) nil")
        #expect(fits > 50)
    }

    @Test("inlierCount == the scalar count, odd lengths, ties on the threshold, NaN")
    func inlierCountRandom() {
        var rng = DetMix(s: 0x434E_5421)
        for trial in 0..<400 {
            let n = rng.int(60)
            var x = [Double](), y = [Double](), z = [Double]()
            for _ in 0..<n {
                x.append(rng.uniform(-3, 3)); y.append(rng.uniform(-3, 3)); z.append(rng.uniform(0.3, 8))
                if rng.int(40) == 0 { z[z.count - 1] = .nan }
            }
            let nrm = (rng.uniform(-1, 1), rng.uniform(-1, 1), rng.uniform(-1, 1)), d = rng.uniform(-2, 2)
            let thr = trial % 5 == 0 ? 0 : rng.uniform(0, 1)
            let ref = (0..<n).reduce(0) { $0 + (abs(x[$1] * nrm.0 + y[$1] * nrm.1 + z[$1] * nrm.2 - d) < thr ? 1 : 0) }
            #expect(LidarDepth.inlierCount(x, y, z, nrm, d, thr) == ref)
        }
    }

    @Test("Anchors.planeFit == the legacy fit on random depth maps and regions")
    func anchorFitRandom() {
        var rng = DetMix(s: 0x414E_4348)
        var cfg = JSONValue.object(JSONObject())
        var fits = 0, nils = 0
        for trial in 0..<60 {
            if trial == 20 { cfg["planeRansacTrials"] = .number("25") }
            if trial == 40 { cfg["planeRansacTol"] = .number("0.05") }
            let gh = 40 + rng.int(60), gw = 40 + rng.int(80), dh = 20 + rng.int(40), dw = 20 + rng.int(60)
            let mask = (0..<(gh * gw)).map { _ in rng.int(8) != 0 }
            let region = Region(group: "g", label: "l", mask: mask, left: [], right: [])
            let camH = rng.uniform(0.8, 1.8), a = rng.uniform(-0.2, 0.2)
            let hz = rng.uniform(0.2, 0.5)
            var data = [Float](repeating: .nan, count: dh * dw)
            for r in 0..<dh {
                for c in 0..<dw {
                    let yn = (Double(r) + 0.5) / Double(dh) - 0.5
                    let den = yn + 0.3 - a * (Double(c) / Double(dw) - 0.5)
                    var v = den > 0.03 ? camH / den : -1
                    if rng.int(12) == 0 { v = rng.uniform(0.2, 20) }
                    data[r * dw + c] = rng.int(30) == 0 ? .nan : Float(v)
                }
            }
            let dmap = DepthMap(width: dw, height: dh, data: data)
            let projection = trial % 4 == 3 ? "fisheye" : "rectilinear"
            let lens: Lens? = trial % 5 == 2 ? .fromHfov(70, projection: projection, w: Double(gw), h: Double(gh)) : nil
            let n = Anchors.planeFit(region, dmap, hz, gh, gw, Double(gw) / 1.4, 3, 70, projection, cfg, lens)
            let o = Anchors.legacyPlaneFit(region, dmap, hz, gh, gw, Double(gw) / 1.4, 3, 70, projection, cfg, lens)
            switch (n, o) {
                case (nil, nil): nils += 1
                case let (x?, y?):
                    fits += 1
                    #expect(Self.same(x.heightUnits, y.heightUnits) && Self.same(x.pitchDeg, y.pitchDeg) && x.inliers == y.inliers
                            && Self.same(x.fraction, y.fraction), "trial \(trial): \(x) vs \(y)")
                default: Issue.record("trial \(trial): \(String(describing: n)) vs \(String(describing: o))")
            }
        }
        print("DETEXACT|anchor fit|60 clouds, \(fits) fits, \(nils) nil")
        #expect(fits > 5)
    }

    // MARK: - where detection's time goes (print only)

    @Test("Detection time split on the phone", arguments: ["t0068-0080__lidar", "t0003-0015__lidar", "t0269-0281__lidar"])
    func timeSplit(_ name: String) throws {
        let g = try GoldenCase(name)
        let inp = g.inputs
        let m = try #require(inp.motion)
        let base = LiveRunnerTests.base(g)
        let r = LiveRunner(base: base)
        let clock = ContinuousClock()
        func ms(_ d: Duration) -> Double { Double(d.components.attoseconds) / 1e15 + Double(d.components.seconds) * 1e3 }
        var parts: [String: [Double]] = [:]
        var stageMs: [Double] = []
        for i in 0..<inp.times.count {
            let t = inp.times[i]
            let mi = LiveRunnerTests.motion(m, upTo: t)
            let si = inp.sensors.map { LiveRunnerTests.sensors($0, upTo: t) }
            guard r.state != nil || LiveRunner.ready(motion: mi, sensors: si) else { continue }
            let o = r.step(LiveRunnerTests.frame(inp, i), motion: mi, sensors: si, afterStage: { st, s, f in
                guard st.name == "detection", f.keyframe, let geo = f.geo else { return }
                var t0 = clock.now
                let dm: DepthMap? = s.relative ? nil : f.dmap
                let first = Detection.detectItems(f.grid, s.ids, geo, s.config, dmap: dm, ratioDmap: s.mobile ? f.dmap : nil)
                parts["detectItems #1", default: []].append(ms(clock.now - t0))
                t0 = clock.now
                _ = Stages.featuresFixedLane(s, f, first)
                parts["featuresFixedLane (frameGeometry + detectItems #2)", default: []].append(ms(clock.now - t0))
                if let l = s.lidar, let lid = s.lidarIn?(f.t) {
                    let saved = l.rng
                    t0 = clock.now
                    _ = l.fitPlane(lid, f.region?.mask)
                    parts["LidarDepth.fitPlane", default: []].append(ms(clock.now - t0))
                    l.rng = saved
                    parts["fitPlane points"] = (parts["fitPlane points"] ?? []) + []
                }
                if s.relative, let dmap = f.dmap, let aHz = f.aHz, !(s.anchor?.frozen ?? true) {
                    t0 = clock.now
                    _ = Anchors.planeFit(f.region, dmap, aHz, s.gh, s.gw, s.f, s.anchorRows, s.settings.hfovDeg, s.depthRays, s.distCfg, s.kLens)
                    parts["Anchors.planeFit (before freeze)", default: []].append(ms(clock.now - t0))
                    // its random draws alone: 60 trials, each a whole permutation of the n region cells (the stream must stay)
                    var rr = LegacyRandomState(seed: 12345)
                    let nCells = f.region?.mask.reduce(0) { $0 + ($1 ? 1 : 0) } ?? 0
                    t0 = clock.now
                    for _ in 0..<60 { _ = rr.choiceNoReplace(max(nCells, 4), 3) }
                    parts["  of which the 60 RANSAC draws (n = region cells)", default: []].append(ms(clock.now - t0))
                }
            })
            if let d = o.stageMs.first(where: { $0.0 == "detection" }) { stageMs.append(d.1) }
        }
        func p50(_ a: [Double]) -> Double { a.isEmpty ? 0 : a.sorted()[a.count / 2] }
        print("DETSPLIT|\(name)|detection stage p50 \(String(format: "%.2f", p50(stageMs))) ms (\(stageMs.count) frames); "
              + parts.filter { !$0.value.isEmpty }.sorted { $0.key < $1.key }
                  .map { "\($0.key) p50 \(String(format: "%.2f", p50($0.value))) (n \($0.value.count))" }.joined(separator: "; "))
    }
}
