//
//  LegacyWorldMap.swift
//  HackEyeTests
//
//  HKA26.4 26.4.5: the world map as of v26.4.4 (layer-major votes, copy-shift recentre, per-cell trig, per-item
//  famFull / cand / unbounded localOrientation), kept verbatim as the reference of `WorldMapExactTests`.
//  Renamed copies of `Observer`, `Fusion`, `WorldMap`, `StaticMap` and the two FaceEdge functions that changed.
//

import Foundation
@testable import HackEye

public nonisolated final class LegacyObserver: @unchecked Sendable {
    public let size: Int, oc: Int, orow: Int
    public let cell: Double
    let cfg: JSONValue
    let kind: [UInt8]
    public let gh: Int, gw: Int
    let hfov: Double
    public let camH: Double
    let latOff: Double
    let depthSource: Bool
    let useHorizon: Bool
    let objectMode: String
    let fisheye: Bool
    let gd: JSONValue
    public let cam: Lens
    public let geo: Geometry
    public let fPx: Double
    let tilt: Bool
    public let geometry: Bool
    let wobble: Double, wobbleFree: Double
    let rangeW: Double
    public let maxRange: Double
    let minFwd: Double
    /// (size * size) metres ahead of the user / to the right, row-major.
    public let fwd: [Double], right: [Double]
    let weight: [Float]
    public var faceLut = [Bool](repeating: false, count: 256)
    var skyId = -1
    let depthRows: Int, smoothCols: Int
    let outlierFrac: Double, joinFrac: Double
    let joinCols: Int
    let thickM: Double, faceThickM: Double
    let faceGround: Bool, faceScaleOcc: Bool
    let ratioMin: Int
    let ratioClamp: (Double, Double)
    var occLut = [Bool](repeating: false, count: 256)
    let hiddenFactor: Double
    let bandM: Double
    let hidBinDeg: Double
    let hidNb: Int
    let cellRange: [Double]
    let cellBin: [Int]

    // per-frame state
    public var rayClear: [Bool]?
    public var rayHidden: [Bool]?
    public var seen: [Bool] = []
    public var lastHorizon: Double?

    /// `settings` = the worldmap settings of the run (`hfovDeg`, `cameraHeightM`, `lateralOffsetM`, `projection`,
    /// `distanceSource`, `objectDistance`, `useHorizon`, `groundGeometry`); `kLens` = the run's calibrated lens.
    public init(cfg: JSONValue, settings: JSONValue, kLens: Lens?, kind: [UInt8], gh: Int, gw: Int, gdCfg: JSONValue,
                classNames: [String]) {
        let snap = cfg["snapshot"]
        size = snap["size"].int ?? 200
        oc = snap["originCol"].int ?? 100
        orow = snap["originRow"].int ?? 200
        cell = cfg["cellM"].double ?? 0.1
        self.cfg = cfg
        self.kind = kind
        self.gh = gh
        self.gw = gw
        hfov = settings["hfovDeg"].double ?? 0
        camH = settings["cameraHeightM"].double ?? 0
        latOff = settings["lateralOffsetM"].double ?? 0
        depthSource = settings["distanceSource"].string == "depth"
        useHorizon = settings["useHorizon"] != .bool(false)
        objectMode = Distfuse.resolvedMode(settings["objectDistance"].string ?? "depth", useHorizon)
        fisheye = settings["projection"].string == "fisheye"
        gd = gdCfg
        cam = lensFor(kLens, hfovDeg: hfov, projection: fisheye ? "fisheye" : "rectilinear", w: gw, h: gh)
        geo = Geometry(gh: gh, gw: gw, hfovDeg: hfov, projection: fisheye ? "fisheye" : "rectilinear", camH: camH, lens: cam)
        fPx = Geom.focalPx(Double(gw), hfov, kLens != nil ? cam : nil)
        tilt = settings["groundGeometry"].string == "tilt" && !fisheye
        // v26.6.3: the ground geometry is the tilted pinhole's only (`worldmap.lateralModel` is gone)
        geometry = tilt
        precondition(geometry, "worldmap: only the tilted-pinhole ground geometry is ported (the level formula of a non-tilt run is not)")
        wobble = cfg["wobbleDegPerS"].double ?? 0
        wobbleFree = cfg["wobbleFreeDegPerS"].double ?? 0
        rangeW = cfg["rangeWeightM"].double ?? 8
        maxRange = cfg["maxRangeM"].double ?? 20
        minFwd = cfg["minForwardM"].double ?? 0.4
        var f = [Double](repeating: 0, count: size * size), r = f, w = [Float](repeating: 0, count: size * size)
        for i in 0..<size {
            for j in 0..<size {
                let fw = Double(orow - i) * cell
                f[i * size + j] = fw
                r[i * size + j] = Double(j - oc) * cell
                let q = max(fw, 0.0) / rangeW
                w[i * size + j] = Float(1.0 / (1.0 + q * q))
            }
        }
        fwd = f
        right = r
        weight = w
        let faceClasses = Set(cfg["faceClasses"].strings ?? [])
        let occClasses = Set(cfg["occluderClasses"].strings ?? [])
        for (cid, name) in classNames.enumerated() {
            if cid < 256, faceClasses.contains(name) { faceLut[cid] = true }
            if name == "nature sky" || name == "sky" { skyId = cid }
            if cid < 256, occClasses.contains(name) { occLut[cid] = true }
        }
        depthRows = max(1, cfg["faceDepthRows"].int ?? 6)
        smoothCols = max(0, cfg["faceSmoothCols"].int ?? 3)
        outlierFrac = cfg["faceOutlierFrac"].double ?? 0.25
        joinFrac = cfg["faceJoinFrac"].double ?? 0.2
        joinCols = max(1, cfg["faceJoinCols"].int ?? 2)
        thickM = cfg["hiddenThicknessM"].double ?? cfg["faceThicknessM"].double ?? 0.3
        faceThickM = cfg["faceThicknessM"].double ?? 0.3
        faceGround = geometry && (cfg["faceGroundContact"].bool ?? false)
        faceScaleOcc = cfg["faceScaleOccluded"].bool ?? false
        ratioMin = cfg["faceRatioMinBases"].int ?? 10
        let rc = cfg["faceRatioClamp"].doubles ?? [0.6, 1.5]
        ratioClamp = (rc[0], rc[1])
        hiddenFactor = cfg["surfaceHiddenFactor"].double ?? 1.0
        bandM = cfg["hiddenBandM"].double ?? 0.0
        let binDeg = cfg["hiddenBinDeg"].double ?? 0.5
        hidBinDeg = binDeg
        hidNb = Int((180.0 / binDeg).rounded(.up))
        cellRange = zip(f, r).map { hypot($0, $1) }
        let nb = hidNb
        cellBin = zip(f, r).map { min(max(Int(((degrees(atan2($1, $0)) + 90.0) / binDeg).rounded(.down)), 0), nb - 1) }
        precondition(pyRoundInt((cfg["gapCloseM"].double ?? 0) / cell) <= 0, "worldmap: gapCloseM is not ported")
    }

    // MARK: helpers

    /// The camera height (m) the ground geometry of this frame uses.
    // py: engine/worldmap/observer.py:LegacyObserver.frame_cam_h
    public func frameCamH(_ frame: JSONValue) -> Double {
        let ego = frame["ego"]
        if tilt, ego["cameraHeightSource"].string == "lidar", ego["cameraHeightM"].truthy, let h = ego["cameraHeightM"].double {
            return h
        }
        return camH * groundScale(frame)
    }

    // py: engine/worldmap/observer.py:LegacyObserver.wobble_confidence
    func wobbleConfidence(_ frame: JSONValue) -> Double {
        guard wobble > 0, let rate = frame["ego"]["pitchRateDegS"].double else { return 1.0 }
        let q = max(0.0, rate - wobbleFree) / wobble
        return 1.0 / (1.0 + q * q)
    }

    // py: engine/worldmap/observer.py:LegacyObserver.ground_scale
    func groundScale(_ frame: JSONValue) -> Double {
        let mode = cfg["groundScale"].string ?? "auto"
        if mode == "one" || (mode == "auto" && depthSource) { return 1.0 }
        return frame["scale"].truthy ? (frame["scale"].double ?? 1.0) : 1.0
    }

    /// (rows, cols, below-surface mask) of the lowest pixel of every vertical run of an object class (not on the sky).
    // py: engine/worldmap/observer.py:LegacyObserver._bases
    func bases(_ grid: [UInt8], _ kgrid: [UInt8]) -> (rr: [Int], cc: [Int], belowSurface: [Bool]) {
        var rr: [Int] = [], cc: [Int] = []
        var belowSurface = [Bool](repeating: false, count: gh * gw)
        for r in 0..<gh {
            for c in 0..<gw {
                let p = r * gw + c
                let last = r == gh - 1
                if !last { belowSurface[p] = kgrid[p + gw] == WorldmapKinds.surface }
                guard kgrid[p] == WorldmapKinds.object else { continue }
                if !last, grid[p + gw] == grid[p] { continue }
                if skyId >= 0, !last, Int(grid[p + gw]) == skyId { continue }
                rr.append(r)
                cc.append(c)
            }
        }
        return (rr, cc, belowSurface)
    }

    /// The median depth (depth-map units) of the bottom `faceDepthRows` rows of every base's vertical run.
    // py: engine/worldmap/observer.py:LegacyObserver._run_depth
    func runDepth(_ grid: [UInt8], _ dmap: DepthMap, _ rr: [Int], _ cc: [Int]) -> [Double] {
        let dh = dmap.height, dw = dmap.width
        return rr.indices.map { i in
            let cls = grid[rr[i] * gw + cc[i]]
            let colD = min(dw - 1, Int((Double(cc[i]) + 0.5) / Double(gw) * Double(dw)))
            var vals: [Double] = []
            var alive = true
            for k in 0..<depthRows {
                let r = rr[i] - k
                alive = alive && r >= 0
                alive = alive && grid[max(r, 0) * gw + cc[i]] == cls
                let rowD = min(dh - 1, Int((Double(max(r, 0)) + 0.5) / Double(gh) * Double(dh)))
                let v = alive ? Double(dmap.data[rowD * dw + colD]) : .nan
                vals.append(v.isFinite && v > 0 ? v : .nan)
            }
            return nanMedian(vals)
        }
    }

    /// The ground base of every vertical run of an object class: (rows, cols, forward m, lateral m, body frame).
    // py: engine/worldmap/observer.py:LegacyObserver.object_bases
    public func objectBases(_ grid: [UInt8], _ frame: JSONValue, _ dmap: DepthMap?, kgrid kg: [UInt8]? = nil)
        -> (rr: [Int], cc: [Int], dist: [Double], lat: [Double]) {
        let camHF = frameCamH(frame)
        let kgrid = kg ?? grid.map { kind[Int($0)] }
        let (rr0, cc0, belowSurface) = bases(grid, kgrid)
        if rr0.isEmpty { return ([], [], [], []) }
        let horizon = frame["horizon"].double ?? 0
        let n = rr0.count
        let yB = rr0.map { (Double($0) + 1.0) / Double(gh) }
        let contact = (0..<n).map { belowSurface[rr0[$0] * gw + cc0[$0]] && yB[$0] > horizon + 1e-6 && rr0[$0] < gh - 1 }
        let ground = (0..<n).map { GroundGeom.groundPoint(geo, Double(rr0[$0]) + 1.0, Double(cc0[$0]) + 0.5, horizon, camH: camHF).fwd }
        let hasDepth = dmap != nil && frame["depthScale"].truthy
        precondition(useHorizon, "worldmap: useHorizon false is not ported")
        var dist: [Double], good: [Bool]
        if let dmap, hasDepth {
            let ds = frame["depthScale"].double ?? 0
            let rd = runDepth(grid, dmap, rr0, cc0)
            dist = rd.map { ds * $0 }
            if tilt {
                let phi = GroundGeom.pitch(geo, horizon)
                for i in 0..<n { dist[i] = dist[i] * (cos(phi) - (Double(rr0[i]) + 1.0 - cam.cy) / cam.fy * sin(phi)) }
            }
            good = dist.map { $0.isFinite && $0 > 0 }
            precondition(!(objectMode != "depth" && !frame["dcorr"].isNull && contact.contains(true)),
                         "worldmap: the per-base distance fusion (objectDistance != depth) is not ported")
            if faceGround {
                let rowsBelow = yB.map { ($0 - horizon) * Double(gh) }
                dist = faceGroundDist((0..<n).map { grid[rr0[$0] * gw + cc0[$0]] }, dist, good, contact, ground, rowsBelow)
            }
        } else {
            good = contact
            dist = (0..<n).map { good[$0] ? ground[$0] : 0.0 }
        }
        var rr: [Int] = [], cc: [Int] = [], d: [Double] = []
        for i in 0..<n where good[i] && dist[i] >= minFwd && dist[i] <= maxRange {
            rr.append(rr0[i]); cc.append(cc0[i]); d.append(dist[i])
        }
        if rr.isEmpty { return ([], [], [], []) }
        let cls = rr.indices.map { grid[rr[$0] * gw + cc[$0]] }
        let face = cls.map { faceLut[Int($0)] }
        if face.contains(true) {
            let (d2, keep) = smoothFaces(cls, cc, d, face)
            var r2: [Int] = [], c2: [Int] = [], dd: [Double] = []
            for i in rr.indices where keep[i] { r2.append(rr[i]); c2.append(cc[i]); dd.append(d2[i]) }
            rr = r2; cc = c2; d = dd
            if rr.isEmpty { return ([], [], [], []) }
        }
        let lat = rr.indices.map { GroundGeom.lateralAt(geo, Double(rr[$0]) + 1.0, Double(cc[$0]) + 0.5, d[$0], horizon) + latOff }
        return (rr, cc, d, lat)
    }

    /// A face-class base on a surface takes the lens ground distance of its base row; the class's other bases follow
    /// by the median ratio (`faceScaleOccluded`).
    // py: engine/worldmap/observer.py:LegacyObserver._face_ground
    func faceGroundDist(_ cls: [UInt8], _ dist: [Double], _ good: [Bool], _ contact: [Bool], _ ground: [Double],
                        _ rowsBelow: [Double]) -> [Double] {
        let face = cls.map { faceLut[Int($0)] }
        if !face.contains(true) { return dist }
        let minRows = gd["minRowsBelowHorizon"].double ?? 0
        let use = cls.indices.map {
            face[$0] && contact[$0] && good[$0] && ground[$0].isFinite && rowsBelow[$0] >= minRows
                && ground[$0] >= minFwd && ground[$0] <= maxRange
        }
        var out = dist
        if faceScaleOcc {
            for c in Set(cls.indices.filter { face[$0] }.map { cls[$0] }).sorted() {
                let sel = cls.indices.filter { face[$0] && cls[$0] == c }
                let own = sel.filter { use[$0] }
                if own.count >= ratioMin {
                    let ratio = min(max(NP.median(own.map { ground[$0] / dist[$0] }), ratioClamp.0), ratioClamp.1)
                    for i in sel where !use[i] && good[i] { out[i] = dist[i] * ratio }
                }
            }
        }
        for i in cls.indices where use[i] { out[i] = ground[i] }
        return out
    }

    /// A running median of the face-class distances over +-`faceSmoothCols` image columns of the same class; points
    /// further than `faceOutlierFrac` from it are dropped. Returns (dist, keep).
    // py: engine/worldmap/observer.py:LegacyObserver._smooth_faces
    func smoothFaces(_ cls: [UInt8], _ cc: [Int], _ dist: [Double], _ face: [Bool]) -> ([Double], [Bool]) {
        var out = dist
        var keep = [Bool](repeating: true, count: dist.count)
        let k = smoothCols
        for c in Set(cls.indices.filter { face[$0] }.map { cls[$0] }).sorted() {
            let idx = cls.indices.filter { face[$0] && cls[$0] == c }
            var byCol: [Int: [Double]] = [:]
            for i in idx { byCol[cc[i], default: []].append(dist[i]) }
            var medOf: [Int: Double] = [:]
            for i in idx {
                let col = cc[i]
                if medOf[col] == nil {
                    var vals: [Double] = []
                    for x in (col - k)...(col + k) { vals.append(contentsOf: byCol[x] ?? []) }
                    medOf[col] = nanMedian(vals)
                }
                let m = medOf[col] ?? .nan
                if abs(dist[i] - m) > outlierFrac * m { keep[i] = false }
                out[i] = m
            }
        }
        return (out, keep)
    }

    /// The cells on the ray from the user to each face point (up to the face minus `objectClearMarginM`): free space.
    // py: engine/worldmap/observer.py:LegacyObserver._face_rays
    func faceRays(_ cls: [UInt8], _ dist: [Double], _ latB: [Double]) {
        guard (cfg["objectClearRays"].double ?? 0) > 0 else { return }
        let margin = cfg["objectClearMarginM"].double ?? 0.3
        var d: [Double] = [], l: [Double] = [], end: [Double] = []
        for i in cls.indices where faceLut[Int(cls[i])] {
            let e = dist[i] - margin
            if e > minFwd { d.append(dist[i]); l.append(latB[i]); end.append(e) }
        }
        if d.isEmpty { return }
        let rng = zip(d, l).map { hypot($0, $1) }
        let reach = d.indices.map { end[$0] / d[$0] * rng[$0] }.max() ?? 0
        let n = Int((reach / cell).rounded(.up)) + 1
        var m = [Bool](repeating: false, count: size * size)
        for p in d.indices {
            for kk in 1...n {
                let frac = (Double(kk) * cell) / rng[p]
                let fd = frac * d[p]
                guard fd >= minFwd && fd <= end[p] else { continue }
                let row = orow - rintInt(fd / cell)
                let col = oc + rintInt(frac * l[p] / cell)
                if row >= 0, row < size, col >= 0, col < size { m[row * size + col] = true }
            }
        }
        rayClear = LegacyObserver.box3(m, size)
    }

    /// `a[1:] |= m[:-1]; a[:-1] |= m[1:]`, then the same along the columns: a 3 x 3 dilation.
    static func box3(_ m: [Bool], _ size: Int) -> [Bool] {
        var a = m
        for i in 0..<size {
            for j in 0..<size where m[i * size + j] {
                if i > 0 { a[(i - 1) * size + j] = true }
                if i < size - 1 { a[(i + 1) * size + j] = true }
            }
        }
        var b = a
        for i in 0..<size {
            for j in 0..<size where a[i * size + j] {
                if j > 0 { b[i * size + j - 1] = true }
                if j < size - 1 { b[i * size + j + 1] = true }
            }
        }
        return b
    }

    /// The cells behind an occluder face point (per bearing bin), minus the ground this frame sees; within
    /// `hiddenBandM` behind the face the frame's own ground observation yields to the face.
    // py: engine/worldmap/observer.py:LegacyObserver._hidden_cells
    func hiddenCells(_ cls: [UInt8], _ dist: [Double], _ latB: [Double], _ obs: inout [UInt8]) {
        guard hiddenFactor < 1.0 else { return }
        var r = [Double](repeating: .infinity, count: hidNb)
        var any = false
        for i in cls.indices where occLut[Int(cls[i])] {
            any = true
            let rg = hypot(dist[i], latB[i])
            let b = min(max(Int(((degrees(atan2(latB[i], dist[i])) + 90.0) / hidBinDeg).rounded(.down)), 0), hidNb - 1)
            r[b] = min(r[b], rg)
        }
        guard any else { return }
        var left = r, right = r
        for sft in [1, 2] {
            let l0 = left, r0 = right
            for i in sft..<hidNb { left[i] = l0[i].isFinite ? l0[i] : r[i - sft] }
            for i in 0..<(hidNb - sft) { right[i] = r0[i].isFinite ? r0[i] : r[i + sft] }
        }
        for i in 0..<hidNb where !r[i].isFinite {
            r[i] = left[i].isFinite && right[i].isFinite ? max(left[i], right[i]) : .infinity
        }
        var hidden = [Bool](repeating: false, count: size * size)
        for p in 0..<(size * size) {
            let rb = r[cellBin[p]]
            var h = cellRange[p] > rb + thickM
            var seesGround = kind[Int(obs[p])] == WorldmapKinds.surface && obs[p] != MapKind.unknown
            if bandM > 0 {
                let band = h && cellRange[p] <= rb + thickM + bandM && seesGround
                if band { obs[p] = MapKind.unknown; seesGround = false }
            }
            h = h && !seesGround
            hidden[p] = h
        }
        rayHidden = hidden
    }

    /// The cells of the faces: adjacent image columns of a face class with close distances are joined by a straight,
    /// `faceThicknessM` thick segment. Returns (rows, cols, class values, distance keys).
    // py: engine/worldmap/observer.py:LegacyObserver._face_cells
    func faceCells(_ grid: [UInt8], _ rr: [Int], _ cc: [Int], _ dist: [Double], _ latB: [Double])
        -> (rows: [Int], cols: [Int], vals: [UInt8], keys: [Double]) {
        let cls = rr.indices.map { grid[rr[$0] * gw + cc[$0]] }
        let face = cls.indices.filter { faceLut[Int(cls[$0])] }
        if face.isEmpty { return ([], [], [], []) }
        let order = face.enumerated().sorted {
            let a = $0.element, b = $1.element
            if cls[a] != cls[b] { return cls[a] < cls[b] }
            if cc[a] != cc[b] { return cc[a] < cc[b] }
            return $0.offset < $1.offset
        }.map(\.element)
        var segA = order, segB = order
        for q in 0..<(order.count - 1) {
            let a = order[q], b = order[q + 1]
            let dc = cc[b] - cc[a]
            if cls[a] == cls[b] && dc >= 1 && dc <= joinCols && abs(dist[a] - dist[b]) <= joinFrac * max(dist[a], dist[b]) {
                segA.append(a); segB.append(b)
            }
        }
        let nSteps = max(0, pyRoundInt(faceThickM / cell))
        let tS: [Double] = [0.0, 1.0 / 3.0, 2.0 * (1.0 / 3.0), 1.0]   // np.linspace(0, 1, 4)
        var fS: [Double] = [], rS: [Double] = [], v: [UInt8] = []
        for s in segA.indices {
            let a = segA[s], b = segB[s]
            for t in tS {
                fS.append(dist[a] * (1 - t) + dist[b] * t)
                rS.append(latB[a] * (1 - t) + latB[b] * t)
                v.append(cls[a])
            }
        }
        let rng = zip(fS, rS).map { max(hypot($0, $1), 1e-6) }
        var rows: [Int] = [], cols: [Int] = [], vals: [UInt8] = [], keys: [Double] = []
        for s in 0...nSteps {
            let off = Double(s) * cell
            for i in fS.indices {
                let g = 1 + off / rng[i]
                rows.append(orow - rintInt(fS[i] * g / cell))
                cols.append(oc + rintInt(rS[i] * g / cell))
            }
            vals.append(contentsOf: v)
            keys.append(contentsOf: fS)
        }
        return (rows, cols, vals, keys)
    }

    /// One frame: (obs classes, vote weights).
    // py: engine/worldmap/observer.py:LegacyObserver.observe
    public func observe(_ grid: [UInt8], _ frame: JSONValue, _ dmap: DepthMap?) -> (obs: [UInt8], w: [Float]) {
        var obs = [UInt8](repeating: MapKind.unknown, count: size * size)
        let horizon = frame["horizon"].double ?? 0
        lastHorizon = horizon
        geo.roll = radians(frame["ego"]["rollCorrectDeg"].double ?? 0.0)
        let camHF = frameCamH(frame)
        let kgrid = grid.map { kind[Int($0)] }
        precondition(useHorizon, "worldmap: the depth-map surfaces (useHorizon false) are not ported")
        groundSurfaces(&obs, grid, kgrid, horizon, camHF)
        rayClear = nil
        rayHidden = nil
        let (rr, cc, dist, latB) = objectBases(grid, frame, dmap, kgrid: kgrid)
        if !rr.isEmpty {
            var ry: [Int] = [], cx: [Int] = [], vv: [UInt8] = [], kk: [Double] = []
            let col = latB.map { oc + rintInt($0 / cell) }
            let row = dist.map { orow - rintInt($0 / cell) }
            let half = dist.map { min(4, rintInt($0 / fPx / 2.0 / cell)) }
            let vals = rr.indices.map { grid[rr[$0] * gw + cc[$0]] }
            for off in -4...4 {
                for i in rr.indices where half[i] >= abs(off) {
                    ry.append(row[i]); cx.append(col[i] + off); vv.append(vals[i]); kk.append(dist[i])
                }
            }
            let fc = faceCells(grid, rr, cc, dist, latB)
            ry += fc.rows; cx += fc.cols; vv += fc.vals; kk += fc.keys
            // nearer points are written last and win (a stable argsort of -key)
            let order = kk.indices.sorted { kk[$0] > kk[$1] || (kk[$0] == kk[$1] && $0 < $1) }
            for i in order where cx[i] >= 0 && cx[i] < size && ry[i] >= 0 && ry[i] < size {
                obs[ry[i] * size + cx[i]] = vv[i]
            }
            faceRays(vals, dist, latB)
            hiddenCells(vals, dist, latB, &obs)
        }
        seen = obs.map { $0 != MapKind.unknown }
        var w = (0..<(size * size)).map { seen[$0] ? weight[$0] : Float(0) }
        let gain = cfg["objectVoteGain"].double ?? 1.0
        if gain != 1.0 {
            for p in w.indices where kind[Int(obs[p])] == WorldmapKinds.object { w[p] *= Float(gain) }
        }
        let conf = wobbleConfidence(frame)
        if conf != 1.0 {
            for p in w.indices where kind[Int(obs[p])] == WorldmapKinds.surface { w[p] *= Float(conf) }
        }
        return (obs, w)
    }

    /// Surfaces: every map cell looks up the image pixel that sees it through the lens ground geometry.
    // py: engine/worldmap/observer.py:LegacyObserver._ground_surfaces
    func groundSurfaces(_ obs: inout [UInt8], _ grid: [UInt8], _ kgrid: [UInt8], _ horizon: Double, _ camHF: Double) {
        for p in 0..<(size * size) {
            let f = fwd[p]
            var ok = f >= minFwd && f <= maxRange
            let d = ok ? f : 1.0
            let lat = right[p] - latOff
            let (rowF, colF) = GroundGeom.groundPixel(geo, d, lat, horizon, camH: camHF)
            ok = ok && rowF.isFinite && colF.isFinite
            guard ok else { continue }
            let ri = Int(rowF.rounded(.down)), ci = Int(colF.rounded(.down))
            guard ri >= 0, ri < gh, ci >= 0, ci < gw else { continue }
            if kgrid[ri * gw + ci] == WorldmapKinds.surface { obs[p] = grid[ri * gw + ci] }
        }
    }
}

public nonisolated final class LegacyFusion: @unchecked Sendable {
    let cfg: JSONValue
    let cell: Double
    public let n: Int
    let lam: Double
    let conflict: Double, voteCap: Double
    let confront: Bool
    let floor: Double, full: Double
    public let classes: [UInt8]
    let isSurface: [Bool]
    let lut: [Int]
    let surfLayers: [Int], objLayers: [Int]
    var votes: [[Float]]               // (K, n * n)
    var count: [UInt16]
    public var x0: Double, y0: Double
    var tBase = 0.0
    public var tr: Traffic?
    var names: [String] = []
    var grp: [Int] = []
    var void: [Bool] = []

    init(_ cfg: JSONValue, kind: [UInt8], present: [Int], startXY: (Double, Double), names: [String]?, traffic: Bool) {
        self.cfg = cfg
        cell = cfg["cellM"].double ?? 0.1
        n = pyRoundInt((cfg["windowM"].double ?? 64) / cell)
        let decayMode = cfg["decay"].string ?? "time"
        lam = decayMode == "time" ? log(2.0) / (cfg["halfLifeSeconds"].double ?? 1) : 0.0
        precondition(lam == 0.0, "worldmap: decay time is not ported")
        conflict = cfg["conflictFactor"].double ?? 1.0
        voteCap = cfg["voteCap"].double ?? 0.0
        confront = conflict < 1.0 || voteCap > 0.0
        floor = cfg["weightFloor"].double ?? 0.25
        full = cfg["confFullWeight"].double ?? 3
        var keep = present.filter { kind[$0] == WorldmapKinds.surface || kind[$0] == WorldmapKinds.object }
        if keep.isEmpty { keep = [0] }
        classes = keep.map { UInt8($0) }
        let isS = keep.map { kind[$0] == WorldmapKinds.surface }
        isSurface = isS
        var l = [Int](repeating: -1, count: 256)
        for (k, c) in keep.enumerated() { l[c] = k }
        lut = l
        surfLayers = isS.indices.filter { isS[$0] }
        objLayers = isS.indices.filter { !isS[$0] }
        let nn = n
        votes = [[Float]](repeating: [Float](repeating: 0, count: nn * nn), count: max(1, keep.count))
        count = [UInt16](repeating: 0, count: nn * nn)
        x0 = startXY.0 - Double(nn) * cell / 2.0
        y0 = startXY.1 - Double(nn) * cell / 2.0
        if traffic, let names, cfg["traffic"].truthy {
            tr = Traffic(cfg["traffic"], n: n, cell: cell, names: names)
            self.names = names
            var g = [Int](repeating: -1, count: 256)
            for (gi, (_, members)) in (cfg["traffic"].section("groups").items ?? []).enumerated() {
                for m in members.strings ?? [] { if let i = names.firstIndex(of: m) { g[i] = gi } }
            }
            grp = g
            let unsure = Set(cfg["traffic"]["unsureClasses"].strings ?? [])
            void = names.map { unsure.contains($0) } + [Bool](repeating: false, count: max(0, 256 - names.count))
        }
    }

    /// `new[i, j] = old[i + sy, j + sx]` (fill outside).
    static func shift<T>(_ a: [T], _ n: Int, _ sy: Int, _ sx: Int, _ fill: T) -> [T] {
        var out = [T](repeating: fill, count: n * n)
        let i0 = max(0, -sy), i1 = min(n, n - sy), j0 = max(0, -sx), j1 = min(n, n - sx)
        if i1 > i0 && j1 > j0 {
            for i in i0..<i1 { for j in j0..<j1 { out[i * n + j] = a[(i + sy) * n + j + sx] } }
        }
        return out
    }

    /// Deposits one frame's world tracks and (every `inferEveryS`) rebuilds the strips.
    // py: engine/worldmap/fusion.py:LegacyFusion.traffic_update
    public func trafficUpdate(_ t: Double, _ rows: [JSONValue]?, _ pose: (Double, Double, Double)) {
        guard let tr else { return }
        tr.deposit(t, rows, pose, x0, y0)
        tr.infer(t, x0, y0)
    }

    // py: engine/worldmap/fusion.py:LegacyFusion._recentre
    func recentre(_ x: Double, _ y: Double, marginM: Double = 22.0) {
        let half = Double(n) * cell / 2.0
        let cx = x0 + half, cy = y0 + half
        if abs(x - cx) <= half - marginM && abs(y - cy) <= half - marginM { return }
        let sx = pyRoundInt((x - cx) / cell), sy = pyRoundInt((y - cy) / cell)
        votes = votes.map { LegacyFusion.shift($0, n, sy, sx, Float(0)) }
        count = LegacyFusion.shift(count, n, sy, sx, UInt16(0))
        x0 += Double(sx) * cell
        y0 += Double(sy) * cell
        tr?.recentre(sy, sx)
    }

    /// (world row, world column) of an ego point seen from `pose`.
    // py: engine/worldmap/fusion.py:LegacyFusion._ego_to_world_idx
    @inline(__always)
    func egoToWorldIdx(_ fwd: Double, _ right: Double, _ s: Double, _ c: Double, _ pose: (Double, Double, Double)) -> (Int, Int) {
        let wx = pose.0 + s * fwd + c * right
        let wy = pose.1 + c * fwd - s * right
        return (Int(((wy - y0) / cell).rounded(.down)), Int(((wx - x0) / cell).rounded(.down)))
    }

    /// Inverse mapping: every world cell of the ego window's bounding box looks up the observation cell it falls in.
    // py: engine/worldmap/fusion.py:LegacyFusion.update
    public func update(_ t: Double, _ pose: (Double, Double, Double), _ obs: [UInt8], _ w: [Float], _ ob: LegacyObserver) {
        recentre(pose.0, pose.1)
        let x = pose.0, y = pose.1, th = radians(pose.2)
        let s = sin(th), c = cos(th)
        let size = ob.size
        let fLo = Double(ob.orow - size) * cell, fHi = Double(ob.orow) * cell
        let rLo = Double(-ob.oc) * cell, rHi = Double(size - ob.oc) * cell
        var wxs: [Double] = [], wys: [Double] = []
        for f in [fLo, fHi] { for r in [rLo, rHi] { wxs.append(x + s * f + c * r); wys.append(y + c * f - s * r) } }
        let j0 = max(0, Int((((wxs.min() ?? 0) - x0) / cell).rounded(.down)))
        let j1 = min(n, Int((((wxs.max() ?? 0) - x0) / cell).rounded(.up)))
        let i0 = max(0, Int((((wys.min() ?? 0) - y0) / cell).rounded(.down)))
        let i1 = min(n, Int((((wys.max() ?? 0) - y0) / cell).rounded(.up)))
        if i1 <= i0 || j1 <= j0 { return }
        var ii: [Int] = [], jj: [Int] = [], rows: [Int] = [], cols: [Int] = [], inb: [Bool] = []
        let cnt = (i1 - i0) * (j1 - j0)
        ii.reserveCapacity(cnt); jj.reserveCapacity(cnt); rows.reserveCapacity(cnt); cols.reserveCapacity(cnt)
        for i in i0..<i1 {
            for j in j0..<j1 {
                let dx = x0 + (Double(j) + 0.5) * cell - x
                let dy = y0 + (Double(i) + 0.5) * cell - y
                let fwd = dx * s + dy * c
                let right = dx * c - dy * s
                let col = Int((Double(ob.oc) + right / cell + 0.5).rounded(.down))
                let row = Int((Double(ob.orow) - fwd / cell + 0.5).rounded(.down))
                inb.append(col >= 0 && col < size && row >= 0 && row < size)
                ii.append(i); jj.append(j)
                rows.append(min(max(row, 0), size - 1)); cols.append(min(max(col, 0), size - 1))
            }
        }
        clearStaleObjects(obs, ob, rows, cols, ii, jj, inb, ob.lastHorizon)
        cutHiddenSurfaces(ob, rows, cols, ii, jj, inb)
        var ks: [Int] = [], ia: [Int] = [], ja: [Int] = [], amp: [Float] = []
        for q in ii.indices where inb[q] {
            let p = rows[q] * size + cols[q]
            let cls = obs[p]
            guard cls != MapKind.unknown else { continue }
            let k = lut[Int(cls)]
            guard k >= 0 else { continue }
            ks.append(k); ia.append(ii[q]); ja.append(jj[q]); amp.append(w[p] * Float(1.0))
        }
        if ks.isEmpty { return }
        if confront {
            addConfronted(ks, ia, ja, amp, 1.0)
        } else {
            for q in ks.indices { votes[ks[q]][ia[q] * n + ja[q]] += amp[q] }
        }
        for q in ia.indices { count[ia[q] * n + ja[q]] &+= 1 }
    }

    /// The new votes at the SEEN world cells: the other classes of the same layer group x `conflictFactor`, then the
    /// group's total capped at `voteCap` (float32, as numpy).
    // py: engine/worldmap/fusion.py:LegacyFusion._add_confronted
    func addConfronted(_ ks: [Int], _ ia: [Int], _ ja: [Int], _ a: [Float], _ scale: Double) {
        let conf32 = Float(conflict)
        let cap32 = Float(voteCap * scale)
        for layers in [surfLayers, objLayers] where !layers.isEmpty {
            let inGroup = Set(layers)
            for q in ks.indices where inGroup.contains(ks[q]) {
                let p = ia[q] * n + ja[q]
                var v = layers.map { votes[$0][p] }
                let pos = layers.firstIndex(of: ks[q]) ?? 0
                if conflict < 1.0 {
                    let own = v[pos]
                    for l in v.indices { v[l] *= conf32 }
                    v[pos] = own
                }
                v[pos] += a[q]
                if voteCap > 0.0 {
                    var tot: Float = 0
                    for l in v.indices { tot = l == 0 ? v[0] : tot + v[l] }
                    let f = min(Float(1.0), cap32 / max(tot, Float(1e-12)))
                    for l in v.indices { v[l] *= f }
                }
                for (l, layer) in layers.enumerated() { votes[layer][p] = v[l] }
            }
        }
    }

    /// The stored winning surface class (UNKNOWN where the map has none with at least `minVotes`) at ego points.
    // py: engine/worldmap/fusion.py:LegacyFusion.surface_at
    public func surfaceAt(_ pose: (Double, Double, Double), _ fwd: [Double], _ right: [Double], _ t: Double,
                          _ minVotes: Double) -> [UInt8] {
        if surfLayers.isEmpty { return [UInt8](repeating: MapKind.unknown, count: fwd.count) }
        let th = radians(pose.2)
        let s = sin(th), c = cos(th)
        let mv = Float(minVotes)
        return fwd.indices.map { q in
            let (iy, ix) = egoToWorldIdx(fwd[q], right[q], s, c, pose)
            let inside = iy >= 0 && iy < n && ix >= 0 && ix < n
            let p = min(max(iy, 0), n - 1) * n + min(max(ix, 0), n - 1)
            var tot: Float = 0, best = 0, bestV = -Float.infinity
            for (l, layer) in surfLayers.enumerated() {
                let v = votes[layer][p]
                tot = l == 0 ? v : tot + v
                if v > bestV { bestV = v; best = l }
            }
            return inside && tot * Float(1.0) > mv ? classes[surfLayers[best]] : MapKind.unknown
        }
    }

    /// A world cell the frame sees as a surface loses `1 - objectClearFactor` of its object votes, except near a cell
    /// the frame writes as an object, and except a band at the bottom edge of the image.
    // py: engine/worldmap/fusion.py:LegacyFusion._clear_stale_objects
    func clearStaleObjects(_ obs: [UInt8], _ ob: LegacyObserver, _ row: [Int], _ col: [Int], _ ii: [Int], _ jj: [Int],
                           _ ok: [Bool], _ frameHorizon: Double?) {
        let f = cfg["objectClearFactor"].double ?? 1.0
        if f >= 1.0 || objLayers.isEmpty { return }
        let size = ob.size
        let kgrid = obs.map { ob.kind[Int($0)] }
        var near = (0..<(size * size)).map { kgrid[$0] == WorldmapKinds.object && obs[$0] != MapKind.unknown }
        let m = pyRoundInt((cfg["objectClearMarginM"].double ?? 0.3) / cell)
        for _ in 0..<m { near = LegacyObserver.box3(near, size) }
        var clear = (0..<(size * size)).map { kgrid[$0] == WorldmapKinds.surface && obs[$0] != MapKind.unknown }
        if let rc = ob.rayClear { for p in clear.indices where rc[p] { clear[p] = true } }
        var dBottom = 0.0
        if let fh = frameHorizon {
            dBottom = GroundGeom.groundPoint(ob.geo, Double(ob.gh), Double(ob.gw) / 2.0, fh, camH: ob.camH).fwd
            if !dBottom.isFinite { dBottom = 0.0 }
        }
        let lim = dBottom + (cfg["objectClearBottomM"].double ?? 0.5)
        for p in clear.indices { clear[p] = clear[p] && !near[p] && ob.fwd[p] >= lim }
        let f32 = Float(f)
        for q in ii.indices where ok[q] && clear[row[q] * size + col[q]] {
            let p = ii[q] * n + jj[q]
            for k in objLayers { votes[k][p] *= f32 }
        }
    }

    /// A world cell that maps to an ego cell hidden behind a building loses `1 - surfaceHiddenFactor` of its surface
    /// votes.
    // py: engine/worldmap/fusion.py:LegacyFusion._cut_hidden_surfaces
    func cutHiddenSurfaces(_ ob: LegacyObserver, _ row: [Int], _ col: [Int], _ ii: [Int], _ jj: [Int], _ ok: [Bool]) {
        let f = cfg["surfaceHiddenFactor"].double ?? 1.0
        guard let hid = ob.rayHidden, f < 1.0 else { return }
        let f32 = Float(f)
        for q in ii.indices where ok[q] && hid[row[q] * ob.size + col[q]] {
            let p = ii[q] * n + jj[q]
            for k in surfLayers { votes[k][p] *= f32 }
        }
    }

    /// The traffic layer may replace the map's surface here (unsure segmentation), never on an object.
    // py: engine/worldmap/fusion.py:LegacyFusion._replaceable
    func replaceable(_ v: [Float], _ p: Int, _ inside: Bool) -> Bool {
        guard let tr else { return false }
        let c = tr.cfg
        guard tr.inferred[p] != MapKind.unknown, inside else { return false }
        if surfLayers.isEmpty { return true }
        let sub = surfLayers.map { v[$0] }
        var raw: Float = 0, top = 0
        for (l, x) in sub.enumerated() {
            raw = l == 0 ? x : raw + x
            if x > sub[top] { top = l }
        }
        let topV = sub[top]
        let share = topV / max(raw, Float(1e-12))
        let known = raw * Float(1.0) > Float(floor)
        let cid = Int(classes[surfLayers[top]])
        let limit = tr.strong[p] ? (c["strongMaxShare"].double ?? 0.8) : (c["maxShare"].double ?? 0.6)
        var unsure = !known || Double(share) < limit || void[cid]
        if sub.count > 1 {
            let second = sub.sorted()[sub.count - 2]
            var sec = 0, secV = -Float.infinity
            for (l, x) in sub.enumerated() {
                let y = x == topV ? Float(-1.0) : x
                if y > secV { secV = y; sec = l }
            }
            let secCls = Int(classes[surfLayers[sec]])
            let g1 = grp[cid], g2 = grp[secCls]
            let split = known && g1 >= 0 && g2 >= 0 && g1 != g2
                && Double(second) >= (c["splitShare"].double ?? 0.25) * Double(raw)
            unsure = unsure || split
        }
        if let keep = c["keepGroup"].string, let gid = (c.section("groups").items ?? []).firstIndex(where: { $0.key == keep }) {
            let roadName = c["classes"]["road"].string
            let roadCls = roadName.flatMap { names.firstIndex(of: $0) } ?? -1
            if known && grp[cid] == gid && Int(tr.inferred[p]) != roadCls { unsure = false }
        }
        return unsure
    }

    /// The fused map in the ego frame: (classes, conf).
    /// v26.4.2: the Python snapshot's other outputs (the surface / object layers, the dominant traffic family per cell and
    /// the packed traffic table with the strip table) had no reader on the phone (`trafficRegion` is the X6 stub, the
    /// stage record does not write them; the Lab reads only the `rep` bit of the packed table). They are not computed;
    /// when X6 brings traffic back, restore `Traffic.dominant()` and the packed table from git history (v26.4.1).
    // py: engine/worldmap/fusion.py:LegacyFusion.snapshot
    public func snapshot(_ t: Double, _ pose: (Double, Double, Double), _ ob: LegacyObserver)
        -> (classes: [UInt8], conf: [UInt8]) {
        let size = ob.size
        let th = radians(pose.2)
        let s = sin(th), c = cos(th)
        let floor32 = Float(floor), full32 = Float(full)
        let win = cfg["objectWinShare"].double ?? 0.0
        let win32 = Float(win)
        let useWin = win > 0.0 && !objLayers.isEmpty && !surfLayers.isEmpty
        let K = votes.count
        var classesOut = [UInt8](repeating: MapKind.unknown, count: size * size)
        var conf = [UInt8](repeating: 0, count: size * size)
        var v = [Float](repeating: 0, count: K)
        for p in 0..<(size * size) {
            let (iy0, ix0) = egoToWorldIdx(ob.fwd[p], ob.right[p], s, c, pose)
            let inside = iy0 >= 0 && iy0 < n && ix0 >= 0 && ix0 < n
            let iy = min(max(iy0, 0), n - 1), ix = min(max(ix0, 0), n - 1)
            let q = iy * n + ix
            var vsum: Float = 0, top = 0
            for k in 0..<K {
                v[k] = votes[k][q]
                vsum = k == 0 ? v[k] : vsum + v[k]
                if v[k] > v[top] { top = k }
            }
            let total = vsum * Float(1.0)
            let share = v[top] / max(vsum, Float(1e-12))
            let known = inside && total > floor32
            var cls = known ? classes[top] : MapKind.unknown
            var cf: Float = known ? Float(255.0) * min(Float(1.0), total / full32) * share : 0
            if useWin {
                var oRaw: Float = 0, oTop = 0
                for (l, k) in objLayers.enumerated() {
                    oRaw = l == 0 ? v[k] : oRaw + v[k]
                    if v[k] > v[objLayers[oTop]] { oTop = l }
                }
                let oDec = oRaw * Float(1.0)
                if inside && oDec > floor32 && oRaw >= win32 * max(vsum, Float(1e-12)) && isSurface[top] {
                    let oShare = v[objLayers[oTop]] / max(oRaw, Float(1e-12))
                    cls = classes[objLayers[oTop]]
                    cf = Float(255.0) * min(Float(1.0), oDec / full32) * oShare
                }
            }
            if let tr, replaceable(v, q, inside), ob.kind[Int(cls)] != WorldmapKinds.object {
                cls = tr.inferred[q]
                cf = max(cf, Float(255.0 * (tr.cfg["inferredConf"].double ?? 0.6)))
            }
            classesOut[p] = cls
            conf[p] = UInt8(cf)
        }
        return (classesOut, conf)
    }
}

public nonisolated final class LegacyWorldMap: @unchecked Sendable {
    public let cfg: JSONValue
    public let kind: [UInt8]
    public let gh: Int, gw: Int
    public let observer: LegacyObserver
    let poseTracker: PoseTracker
    let alignOn: Bool
    var props: [(Double, Double, Double)] = []
    public var alignTh = 0.0
    var posC = [0.0, 0.0]
    var rawPrev: (Double, Double)?
    public let fusion: LegacyFusion
    var lastDs: Double?
    let firstDs: Double?
    public var lastPose: (Double, Double, Double) = (0, 0, 0)
    public var lastFrame: JSONValue = .null
    public var lastDmap: DepthMap?
    public var alignDeg = 0.0, alignM = 0.0
    public var agree = Double.nan, agreePrior = Double.nan

    /// `present` = the class ids the run's grids hold (the fusion's vote layers); `settings` as `LegacyObserver`.
    public init(present: [Int], classNames: [String], settings: JSONValue, kLens: Lens?, collCfg: JSONValue,
                cfg cfg0: JSONValue, gh: Int, gw: Int, firstDs: Double? = nil) {
        let phone = settings["groundGeometry"].string == "tilt" && settings["projection"].string != "fisheye"
        cfg = phone && cfg0["tilt"].truthy ? cfg0.merged(cfg0["tilt"]) : cfg0
        kind = WorldmapKinds.classKinds(cfg, classNames)
        self.gh = gh
        self.gw = gw
        observer = LegacyObserver(cfg: cfg, settings: settings, kLens: kLens, kind: kind, gh: gh, gw: gw,
                            gdCfg: Distfuse.settings(collCfg.section("distance")), classNames: classNames)
        poseTracker = PoseTracker(collCfg)
        let ego = collCfg.section("ego")
        alignOn = (cfg["poseAlign"].bool ?? false) && (ego["onePoseAlign"].isNull ? true : ego["onePoseAlign"].truthy)
        fusion = LegacyFusion(cfg, kind: kind, present: present, startXY: (0.0, 0.0), names: classNames,
                        traffic: Traffic.enabled(cfg["traffic"], phone: phone))
        self.firstDs = firstDs
    }

    /// A frame without a depth scale uses the last known one of the run.
    // py: engine/worldmap/build.py:LegacyWorldMap.resolve_frame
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
    // py: engine/worldmap/build.py:LegacyWorldMap._align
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
    // py: engine/worldmap/build.py:LegacyWorldMap._dead_reckon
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
    // py: engine/worldmap/build.py:LegacyWorldMap.advance
    public func advance(_ t: Double, _ frame0: JSONValue) -> (classes: [UInt8], conf: [UInt8]) {
        let frame = resolveFrame(frame0)
        let (raw, pose) = deadReckon(t, frame)
        lastPose = pose
        alignDeg = alignTh
        alignM = hypot(posC[0] - raw.0, posC[1] - raw.1)
        let snap = fusion.snapshot(t, pose, observer)
        return (snap.classes, snap.conf)
    }

    /// One frame: pose + observation + fusion + snapshot. Returns (obs, classes, conf).
    // py: engine/worldmap/build.py:LegacyWorldMap.step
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

public nonisolated final class LegacyStaticMap: @unchecked Sendable {
    /// v26.6.11: seconds from the first to the last frame with an obstacle width >= `minW` (0 with fewer than two).
    // py: engine/worldmap/blocked.py:_wide_span
    static func wideSpan(_ widths: [(Double, Double)], _ minW: Double) -> Double {
        let ts = widths.filter { $0.1 >= minW - 1e-9 }.map(\.0)
        guard ts.count >= 2, let first = ts.first, let last = ts.last else { return 0.0 }
        return last - first
    }

    public let wm: LegacyWorldMap
    public let ob: LegacyObserver
    let cell: Double
    let stepLen: Double
    let corrMargin: Double
    public let laneHalf: Double
    let coneFrom: Double?
    var corrFull: [Bool]
    public var walkYaw = 0.0
    var wfwdA: [Double]?, wrightA: [Double]?
    let minConf: Int, ghostConf: Int
    let rad: Int
    let disk: [(Int, Int)]
    let imageFallback: Bool
    public let judged: Set<String>
    public let solidMode: String
    let solidOn: Bool
    let solidDepth: Double
    let solidRays: Int
    var wallLut = [Bool](repeating: false, count: 256)
    var wallSolid: [Bool]?
    let ghostS: Double, ghostNearM: Double
    let labels: JSONValue
    var fam: [String: [Bool]] = [:]
    let names: [String]
    var obsLut = [Bool](repeating: false, count: 256)
    let obsRecentS: Double
    let obsOn: Bool
    var obsHist: [(Double, [Double], [Double])] = []
    let obsMinW: Double
    /// v26.6.11: seconds between the first and the last wide frame (was `minWidthFrames` 2); the Swift default follows the config.
    let obsMinWS: Double
    var obsWidths: [(Double, Double)] = []
    let obsReach: Double
    let feCfg: JSONValue?
    public var feLines: JSONValue?
    public var stationary = false
    var feRes: [Int: FaceEdge.Result] = [:]
    var feCache: [String: ([Bool], (left: FaceEdge.Line?, right: FaceEdge.Line?), [Double])] = [:]
    public var ms = 0.0
    public var classes: [UInt8]?
    public var conf: [UInt8]?
    var solid: [Bool] = [], solidGhost: [Bool] = []
    public var pose: (Double, Double, Double) = (0, 0, 0)
    var bRr: [Int] = [], bCc: [Int] = [], bRow: [Int] = [], bCol: [Int] = []
    public var frameI = 0
    var blk: (solid: [Bool], walk: [Bool], wall: [Bool], obstacle: [Bool])?

    /// `settings` = (hfovDeg, cameraHeightM, useHorizon) of the run; `present` = the classes the run's grids hold.
    public init(present: [Int], classNames: [String], config: JSONValue, hfovDeg: Double, cameraHeightM: Double,
                useHorizon: Bool, kLens: Lens?, latOff: Double, projection: String, source: String, laneHalf: Double,
                stepLen: Double, objMode: String, wcfg: JSONValue, tilt: Bool, gh: Int, gw: Int) {
        let roles = config["roles"]
        var ws: [(String, JSONValue)] = [("hfovDeg", jnum(hfovDeg))]
        ws.append(("cameraHeightM", jnum(cameraHeightM)))
        ws += [("lateralOffsetM", jnum(latOff)), ("projection", .string(projection)), ("distanceSource", .string(source)),
               ("objectDistance", .string(objMode)), ("useHorizon", .bool(useHorizon))]
        if tilt { ws.append(("groundGeometry", .string("tilt"))) }
        wm = LegacyWorldMap(present: present, classNames: classNames, settings: jobj(ws),
                      kLens: projection != "fisheye" ? kLens : nil, collCfg: config, cfg: wcfg, gh: gh, gw: gw)
        ob = wm.observer
        cell = ob.cell
        self.stepLen = stepLen
        corrMargin = roles["mapCorridorMarginM"].double ?? 0.0
        self.laneHalf = laneHalf
        coneFrom = config["geometry"]["dangerConeFromM"].double
        corrFull = []
        minConf = Int(((roles["mapMinConf"].double ?? 0.7) * 255.0 - 1e-9).rounded(.up))
        ghostConf = Int(((roles["mapGhostMinConf"].double ?? 0.3) * 255.0 - 1e-9).rounded(.up))
        rad = max(0, pyRoundInt((roles["mapFootprintRadiusM"].double ?? 0.3) / ob.cell))
        var dk: [(Int, Int)] = []
        for yy in -rad...rad { for xx in -rad...rad where Double(yy * yy + xx * xx) <= Double(rad * rad) + 0.5 { dk.append((yy, xx)) } }
        disk = dk
        imageFallback = roles["mapImageFallback"].bool ?? true
        judged = Set(roles["mapJudgedClasses"].strings ?? [])
        let isd = roles.section("insideSolid")
        solidMode = isd["mode"].string ?? "off"
        solidOn = solidMode == "snap" || solidMode == "suppress"
        solidDepth = isd["solidDepthM"].double ?? 0.5
        solidRays = max(1, isd["minRayCells"].int ?? 2)
        for (cid, name) in classNames.enumerated() where cid < 256 && judged.contains(name) { wallLut[cid] = true }
        ghostS = roles["mapGhostSeconds"].double ?? 2.0
        ghostNearM = roles["mapGhostNearM"].double ?? 2.0
        labels = config["spokenLabels"]
        for (cid, name) in classNames.enumerated() where cid < 256 && wm.kind[cid] == WorldmapKinds.object {
            let lab = labels[name].string ?? name.replacingOccurrences(of: "-", with: " ")
            var l = fam[lab] ?? [Bool](repeating: false, count: 256)
            l[cid] = true
            fam[lab] = l
        }
        names = classNames
        let bk = config.section("blocked")
        let ocfg = bk.section("obstacle")
        let oc = Set(ocfg["classes"].strings ?? [])
        for (cid, name) in classNames.enumerated() where cid < 256 && oc.contains(name) { obsLut[cid] = true }
        obsRecentS = ocfg["recentS"].double ?? 0.7
        obsOn = (bk["enabled"].bool ?? false) && obsLut.contains(true)
        obsMinW = ocfg["minWidthM"].double ?? 0.0
        obsMinWS = ocfg["minWidthS"].double ?? 0.15
        obsReach = ocfg["aheadM"].double ?? 6.5
        let fe = roles.section("faceEdge")
        feCfg = fe["enabled"].truthy ? FaceEdge.settings(fe) : nil
        corrFull = corridorMask(ob.fwd, ob.right)
    }

    func corridorMask(_ f: [Double], _ r: [Double]) -> [Bool] {
        f.indices.map { f[$0] > 0.0 && abs(r[$0]) <= half(f[$0]) + corrMargin }
    }

    /// The danger lane's half width at forward distance `fwd`.
    // py: engine/worldmap/staticmap.py:LegacyStaticMap._half
    func half(_ fwd: Double) -> Double { GroundGeom.dangerHalfM(fwd, laneHalf, coneFrom) }

    public var wfwd: [Double] { wfwdA ?? ob.fwd }
    public var wright: [Double] { wrightA ?? ob.right }

    /// Fuses frame `t` (pose, observation, votes, snapshot) and indexes the object-base points of its image.
    // py: engine/worldmap/staticmap.py:LegacyStaticMap.update
    public func update(_ t: Double, _ i: Int, _ frame0: JSONValue, _ dmap: DepthMap?, _ grid: [UInt8]) {
        let t0 = Date()
        let frame = wm.resolveFrame(frame0)
        let r = wm.step(t, frame, grid, dmap)
        classes = r.classes
        conf = r.conf
        ms = Date().timeIntervalSince(t0) * 1000.0
        frameI = i
        stationary = frame["ego"]["stationary"].truthy
        feLines = nil
        feRes = [:]
        feCache = [:]
        indexCells()
        let bases = ob.objectBases(grid, frame, dmap)
        bRr = []; bCc = []; bRow = []; bCol = []
        for q in bases.rr.indices {
            let row = ob.orow - rintInt(bases.dist[q] / ob.cell)
            let col = ob.oc + rintInt(bases.lat[q] / ob.cell)
            if row >= 0, row < ob.size, col >= 0, col < ob.size {
                bRr.append(bases.rr[q]); bCc.append(bases.cc[q]); bRow.append(row); bCol.append(col)
            }
        }
        if obsOn {
            var fwd: [Double] = [], right: [Double] = []
            for q in bRr.indices where obsLut[min(Int(grid[bRr[q] * ob.gw + bCc[q]]), 255)] {
                fwd.append(Double(ob.orow - bRow[q]) * ob.cell)
                right.append(Double(bCol[q] - ob.oc) * ob.cell)
            }
            let (x, y, th) = pose
            let s_ = sin(radians(th)), c_ = cos(radians(th))
            obsHist.append((t, fwd.indices.map { x + s_ * fwd[$0] + c_ * right[$0] },
                            fwd.indices.map { y + c_ * fwd[$0] - s_ * right[$0] }))
            obsHist = obsHist.filter { $0.0 >= t - obsRecentS - 1e-9 }
            let near = fwd.indices.filter { fwd[$0] > 0.0 && fwd[$0] <= obsReach && abs(right[$0]) <= laneHalf + 1.0 }
            let rs = near.map { right[$0] }
            obsWidths.append((t, near.count >= 2 ? (rs.max() ?? 0) - (rs.min() ?? 0) : 0.0))
            obsWidths = obsWidths.filter { $0.0 >= t - obsRecentS - 1e-9 }
        }
    }

    /// The corridor and the "ahead" tests follow the walking axis, `deg` degrees right of the camera axis.
    // py: engine/worldmap/staticmap.py:LegacyStaticMap.set_walk_yaw
    public func setWalkYaw(_ deg: Double) {
        if deg == walkYaw { return }
        walkYaw = deg
        if deg != 0 {
            let c = cos(radians(deg)), s_ = sin(radians(deg))
            wfwdA = ob.fwd.indices.map { ob.fwd[$0] * c + ob.right[$0] * s_ }
            wrightA = ob.fwd.indices.map { ob.right[$0] * c - ob.fwd[$0] * s_ }
        } else {
            wfwdA = nil; wrightA = nil
        }
        corrFull = corridorMask(wfwd, wright)
    }

    // py: engine/worldmap/staticmap.py:LegacyStaticMap.rotate_to_walk
    func rotateToWalk(_ fwd: [Double], _ right: [Double]) -> ([Double], [Double]) {
        if walkYaw == 0 { return (fwd, right) }
        let c = cos(radians(walkYaw)), s_ = sin(radians(walkYaw))
        return (fwd.indices.map { fwd[$0] * c + right[$0] * s_ }, fwd.indices.map { right[$0] * c - fwd[$0] * s_ })
    }

    // py: engine/worldmap/staticmap.py:LegacyStaticMap._index_cells
    func indexCells() {
        pose = wm.lastPose
        guard let classes, let conf else { return }
        let isObj = classes.map { wm.kind[Int($0)] == WorldmapKinds.object }
        solid = classes.indices.map { isObj[$0] && Int(conf[$0]) >= minConf }
        solidGhost = classes.indices.map { isObj[$0] && Int(conf[$0]) >= ghostConf }
        wallSolid = solidOn ? classes.indices.map { wallLut[Int(classes[$0])] && Int(conf[$0]) >= minConf } : nil
    }

    /// A non-keyframe: the pose is dead-reckoned and the fused map is read at the new pose.
    // py: engine/worldmap/staticmap.py:LegacyStaticMap.advance
    public func advance(_ t: Double, _ i: Int, _ frame0: JSONValue) {
        let frame = wm.resolveFrame(frame0)
        let r = wm.advance(t, frame)
        classes = r.classes
        conf = r.conf
        frameI = i
        stationary = frame["ego"]["stationary"].truthy
        indexCells()
    }

    /// The obstacle-class base points of the last `recentS` s in the current ego frame.
    // py: engine/worldmap/staticmap.py:LegacyStaticMap.recent_obstacle_points
    func recentObstaclePoints() -> ([Double], [Double]) {
        if obsHist.isEmpty { return ([], []) }
        let (x, y, th) = pose
        let s_ = sin(radians(th)), c_ = cos(radians(th))
        let wx = obsHist.flatMap(\.1).map { $0 - x }, wy = obsHist.flatMap(\.2).map { $0 - y }
        return (wx.indices.map { wx[$0] * s_ + wy[$0] * c_ }, wx.indices.map { wx[$0] * c_ - wy[$0] * s_ })
    }

    // MARK: solid areas

    /// The near border of the solid area the point lies inside / behind by more than `solidDepthM`, or nil.
    // py: engine/worldmap/staticmap.py:LegacyStaticMap.solid_border
    func solidBorder(_ fwd: Double, _ right: Double) -> (Double, Double)? {
        guard let ws = wallSolid, fwd > 0.0 else { return nil }
        let dist = hypot(fwd, right)
        let n = Int(dist / ob.cell)
        if n < 4 + solidRays { return nil }
        let ks = Array(4...n)
        let hit: [Bool] = ks.map { k in
            let rr = rintInt(Double(ob.orow) - fwd / dist * Double(k))
            let cc = rintInt(Double(ob.oc) + right / dist * Double(k))
            return rr >= 0 && rr < ob.size && cc >= 0 && cc < ob.size && ws[rr * ob.size + cc]
        }
        var first: Int?
        if solidRays > 1 {
            if hit.count >= solidRays {
                for s in 0...(hit.count - solidRays) where hit[s..<(s + solidRays)].allSatisfy({ $0 }) { first = s; break }
            }
        } else {
            first = hit.firstIndex(of: true)
        }
        guard let i0 = first else { return nil }
        let k0 = Double(ks[i0])
        if dist - k0 * ob.cell <= solidDepth { return nil }
        return (fwd / dist * k0 * ob.cell, right / dist * k0 * ob.cell)
    }

    func pointInSolid(_ fwd: Double, _ right: Double) -> Bool { solidBorder(fwd, right) != nil }

    /// An item whose map position is inside / behind a wall face is moved along its bearing to the near border.
    // py: engine/worldmap/staticmap.py:LegacyStaticMap.snap_solid
    func snapSolid(_ it: Item, imageNearM: Double = 0.0, shortM: Double = 0.3) {
        if !solidOn || it.ghost || judged.contains(it.className) { return }
        guard let b = solidBorder(it.distanceM, it.lateralM) else { return }
        if imageNearM > 0.0 {
            let dImg = it.imageDl?.first?.double ?? it.distanceM
            if dImg <= imageNearM && b.0 < dImg - shortM { return }
        }
        it.insideSolid = true
        if solidMode == "snap" {
            it.rawDistanceM = it.distanceM
            let bearing = degrees(atan2(b.1, b.0))
            it.distanceM = b.0; it.lateralM = b.1; it.bearing = bearing
            it.clock = Clock.clockFromBearing(bearing); it.clockQ = Clock.clockQuarter(bearing)
            it.clockText = Clock.clockText(it.clockQ)
            it.pan = Clock.panFromBearing(bearing)
            it.solidCorrected = true
        }
    }

    // MARK: measurement

    func familyKey(_ it: Item) -> String { labels[it.className].string ?? it.className.replacingOccurrences(of: "-", with: " ") }

    // py: engine/worldmap/staticmap.py:LegacyStaticMap._lut
    func lut(_ it: Item) -> [Bool]? { fam[familyKey(it)] }

    /// (forward, right) of the nearest corridor cell of the family inside the patch, the corridor count and the family
    /// count.
    // py: engine/worldmap/staticmap.py:LegacyStaticMap._corridor_cells
    func corridorCells(_ patch: [Bool], _ ph: Int, _ pw: Int, _ lut: [Bool], _ r0: Int, _ c0: Int, full: Bool = false)
        -> (Double?, Double?, Int, Int) {
        guard let classes else { return (nil, nil, 0, 0) }
        let sol = full ? solidGhost : solid
        var nf = 0, n = 0
        var best: (Double, Double)?, bestV = Double.infinity
        for i in 0..<ph {
            for j in 0..<pw {
                let p = (r0 + i) * ob.size + c0 + j
                guard patch[i * pw + j], sol[p], lut[Int(classes[p])] else { continue }
                nf += 1
                guard corrFull[p] else { continue }
                n += 1
                let v = ob.fwd[p] + 1e-3 * abs(ob.right[p])
                if v < bestV { bestV = v; best = (ob.fwd[p], ob.right[p]) }
            }
        }
        guard n > 0, let best else { return (nil, nil, 0, nf) }
        return (best.0, best.1, n, nf)
    }

    // py: engine/worldmap/staticmap.py:LegacyStaticMap._apply
    func apply(_ it: Item, _ fwd: Double, _ right: Double, _ n: Int) {
        setPosition(it, fwd, right)
        it.mapCells = n
        let (x, y, th) = pose
        let s_ = sin(radians(th)), c_ = cos(radians(th))
        it.mapWorld = [x + s_ * fwd + c_ * right, y + c_ * fwd - s_ * right]
    }

    /// (footprint mask, height, width, row0, col0) of a static item's ground-base pixels on the map, grown by the
    /// footprint radius; nil if it has none.
    // py: engine/worldmap/staticmap.py:LegacyStaticMap._footprint
    func footprint(_ it: Item, _ lut: [Bool]?) -> (fp: [Bool], h: Int, w: Int, r0: Int, c0: Int)? {
        guard lut != nil, let shape = it.shape, !bRr.isEmpty else { return nil }
        var rows: [Int] = [], cols: [Int] = []
        for q in bRr.indices {
            let rb = bRr[q] - shape.row0, cb = bCc[q] - shape.col0
            if rb >= 0, rb < shape.height, cb >= 0, cb < shape.width, shape.mask[rb * shape.width + cb] {
                rows.append(bRow[q]); cols.append(bCol[q])
            }
        }
        if rows.isEmpty { return nil }
        let R = rad, size = ob.size
        let pr0 = max(0, (rows.min() ?? 0) - R), pr1 = min(size, (rows.max() ?? 0) + R + 1)
        let pc0 = max(0, (cols.min() ?? 0) - R), pc1 = min(size, (cols.max() ?? 0) + R + 1)
        let h = pr1 - pr0, w = pc1 - pc0
        var fp = [Bool](repeating: false, count: h * w)
        for q in rows.indices { fp[(rows[q] - pr0) * w + cols[q] - pc0] = true }
        if R > 0 { fp = dilateWith(fp, h, w, disk) }
        return (fp, h, w, pr0, pc0)
    }

    /// The face / edge test on the corridor cells of a static item's family on its footprint: sets `it.faceEdge`.
    // py: engine/worldmap/staticmap.py:LegacyStaticMap.faceedge
    func faceedge(_ it: Item) {
        it.faceEdge = nil
        guard let cfg = feCfg, it.group == "static", let classes else { return }
        let l = lut(it)
        guard let l, let fpr = footprint(it, l) else { return }
        let size = ob.size
        let famFull = classes.indices.map { solid[$0] && l[Int(classes[$0])] }
        var cand = [Bool](repeating: false, count: size * size)
        var any = false
        for i in 0..<fpr.h {
            for j in 0..<fpr.w {
                let p = (fpr.r0 + i) * size + fpr.c0 + j
                if fpr.fp[i * fpr.w + j] && famFull[p] && corrFull[p] { cand[p] = true; any = true }
            }
        }
        guard any else { return }
        let key = familyKey(it)
        if feCache[key] == nil {
            let maxAhead = cfg["maxAheadM"].double ?? 12
            let famA = famFull.indices.map { famFull[$0] && ob.fwd[$0] <= maxAhead }
            let orient = LegacyFaceEdge.localOrientation(famA, size, size, cell, cfg)
            feCache[key] = (famA, FaceEdge.fitWallLines(famA, ob.fwd, ob.right, cfg), orient)
        }
        guard let cached = feCache[key] else { return }
        let res = LegacyFaceEdge.classify(cand, ob.fwd, ob.right, size, cfg, cached.1, cached.2)
        var out = FaceEdge.summarize(res, cfg)
        let lines = FaceEdge.linesJson(cached.1)
        out.append(("lines", lines))
        for (name, code) in [("faceCells", FaceEdge.face), ("edgeCells", FaceEdge.edge)] {
            let k = res.verdict.indices.filter { res.verdict[$0] == code }.prefix(60)
            if !k.isEmpty {
                out.append((name, .array(k.map { .array([jnum(pyRound(res.fwd[$0], 2)), jnum(pyRound(res.right[$0], 2))]) })))
            }
        }
        out.append(("stationary", .bool(stationary)))
        out.append(("imageLaneHit", .bool(it.laneHit)))
        out.append(("imageAlongPath", .bool(it.alongPath)))
        it.faceEdge = jobj(out)
        feRes[it.trackId] = res
        feLines = lines
    }

    /// A static item of a wall-like class is judged on the map alone (the face / edge test).
    // py: engine/worldmap/staticmap.py:LegacyStaticMap.measure
    public func measure(_ it: Item) {
        guard it.group == "static" else { return }
        it.mapSource = "image"
        faceedge(it)
        if !judged.contains(it.className) || feCfg == nil { return }
        let fe = it.faceEdge
        if fe == nil && imageFallback { return }
        it.mapJudged = true
        guard let fe else { return }
        it.mapSource = "map"
        if stationary || fe["verdict"].string != "face" { return }
        apply(it, fe["nearestFaceM"].double ?? 0, fe["nearestFaceRightM"].double ?? 0, fe["face"].int ?? 0)
    }

    /// The 8-connected region of fused object cells of the item's family that its footprint touches: (forward, right
    /// of its nearest cell, corridor cells, cells, width across the line of sight), or nil.
    // py: engine/worldmap/staticmap.py:LegacyStaticMap.region
    func region(_ it: Item, _ padM: Double, _ minCells: Int) -> (Double, Double, Int, Int, Double)? {
        guard let classes else { return nil }
        let l = lut(it)
        guard let l, let fpr = footprint(it, l) else { return nil }
        let size = ob.size
        let P = pyRoundInt(padM / cell)
        let r0 = max(0, fpr.r0 - P), c0 = max(0, fpr.c0 - P)
        let r1 = min(size, fpr.r0 + fpr.h + P), c1 = min(size, fpr.c0 + fpr.w + P)
        let h = r1 - r0, w = c1 - c0
        var famM = [Bool](repeating: false, count: h * w)
        for i in 0..<h { for j in 0..<w { let p = (r0 + i) * size + c0 + j; famM[i * w + j] = solid[p] && l[Int(classes[p])] } }
        if !famM.contains(true) { return nil }
        let lab = NDImage8.labelRect(famM, h, w)
        var ids = Set<Int>()
        for i in 0..<fpr.h {
            for j in 0..<fpr.w where fpr.fp[i * fpr.w + j] {
                let q = (fpr.r0 - r0 + i) * w + fpr.c0 - c0 + j
                if famM[q] && lab[q] > 0 { ids.insert(lab[q]) }
            }
        }
        if ids.isEmpty { return nil }
        var fwd: [Double] = [], right: [Double] = []
        var nCorr = 0
        for i in 0..<h {
            for j in 0..<w where ids.contains(lab[i * w + j]) {
                let p = (r0 + i) * size + c0 + j
                fwd.append(ob.fwd[p]); right.append(ob.right[p])
                if corrFull[p] { nCorr += 1 }
            }
        }
        if fwd.count < minCells { return nil }
        var k = 0, bestV = Double.infinity
        for q in fwd.indices { let v = fwd[q] + 1e-3 * abs(right[q]); if v < bestV { bestV = v; k = q } }
        let b = atan2(right[k], fwd[k])
        let across = fwd.indices.map { -sin(b) * fwd[$0] + cos(b) * right[$0] }
        let width = ((across.max() ?? 0) - (across.min() ?? 0)) + cell
        return (fwd[k], right[k], nCorr, fwd.count, width)
    }

    /// World position of the item's image measurement.
    // py: engine/worldmap/staticmap.py:LegacyStaticMap.locate
    func locate(_ it: Item) {
        let (x, y, th) = pose
        let s_ = sin(radians(th)), c_ = cos(radians(th))
        it.mapWorld = [x + s_ * it.distanceM + c_ * it.lateralM, y + c_ * it.distanceM - s_ * it.lateralM]
    }

    /// A static danger that left the image keeps its place in the map: the item again, measured from the cells near
    /// where it was.
    // py: engine/worldmap/staticmap.py:LegacyStaticMap.ghost
    public func ghost(_ tr: Track, _ t: Double) -> Item? {
        guard let src = tr.ghostSrc, let mw = src.mapWorld else { return nil }
        if let g0 = tr.ghostT0, t - g0 > ghostS + 1e-9 { return nil }
        guard let l = lut(src) else { return nil }
        let (x, y, th) = pose
        let s_ = sin(radians(th)), c_ = cos(radians(th))
        let dx = mw[0] - x, dy = mw[1] - y
        let fwd = dx * s_ + dy * c_, right = dx * c_ - dy * s_
        if fwd <= 0.0 { return nil }
        let size = ob.size
        let row = ob.orow - pyRoundInt(fwd / ob.cell), col = ob.oc + pyRoundInt(right / ob.cell)
        let R = rad + 3
        let pr0 = max(0, row - R), pr1 = min(size, row + R + 1), pc0 = max(0, col - R), pc1 = min(size, col + R + 1)
        if pr1 <= pr0 || pc1 <= pc0 { return nil }
        let h = pr1 - pr0, w = pc1 - pc0
        let (f2, r2, n, _) = corridorCells([Bool](repeating: true, count: h * w), h, w, l, pr0, pc0, full: true)
        guard n >= 1, let f2, let r2 else { return nil }
        let g = src.copy()
        g.ghost = true; g.shape = nil; g.fullRef = nil; g.clipped = true; g.mapSource = "map"
        apply(g, f2, r2, n)
        return g
    }

    /// May this item's track be followed as a ghost once the image loses it?
    // py: engine/worldmap/staticmap.py:LegacyStaticMap.keeps
    public func keeps(_ it: Item) -> Bool {
        it.group == "static" && it.role == "danger" && it.collision && (it.clipped || it.distanceM <= ghostNearM)
    }

    /// The nearest object cell of any class in the walking corridor (Lab readout).
    // py: engine/worldmap/staticmap.py:LegacyStaticMap.corridor
    public func corridor() -> JSONValue {
        guard let classes else { return .null }
        let wf = wfwd
        var k = -1, best = Double.infinity
        for p in solid.indices where solid[p] && corrFull[p] && wf[p] < best { best = wf[p]; k = p }
        if k < 0 { return .null }
        return jobj([("nearestM", jnum(pyRound(best, 2))), ("nearestSteps", jnum(pyRound(best / stepLen, 1))),
                     ("className", .string(classesName(Int(classes[k]))))])
    }

    func classesName(_ cid: Int) -> String { cid < names.count ? names[cid] : String(cid) }

    // MARK: blocked ahead

    /// The lane ahead is blocked by a wall or an obstacle on the walkway; the free direction is the ray with the
    /// smallest |angle| whose walkable run reaches past the blockage.
    // py: engine/worldmap/blocked.py:BlockedMixin.blocked_ahead
    public func blockedAhead(_ bcfg: JSONValue) -> JSONValue {
        guard let classes, let conf else { return .null }
        if blk == nil {
            func lutOf(_ list: [String]) -> [Bool] {
                let s = Set(list)
                return names.map { s.contains($0) } + [Bool](repeating: false, count: max(0, 256 - names.count))
            }
            blk = (lutOf(bcfg["solidClasses"].strings ?? []), lutOf(bcfg["walkableClasses"].strings ?? []),
                   lutOf(bcfg["wallClasses"].strings ?? []), lutOf(bcfg.section("obstacle")["classes"].strings ?? []))
        }
        guard let (solidLut, walkLut, wallLut2, obsLut2) = blk else { return .null }
        let lh = laneHalf
        let minAhead = bcfg["minAheadM"].double ?? 0.4
        let ocfg = bcfg.section("obstacle")
        let confOk = conf.map { Int($0) >= minConf }
        let nb = max(2, pyRoundInt(2 * lh / 0.1))
        let size = ob.size
        let wf = wfwd, wr = wright

        func laneShare(_ f: [Double], _ r: [Double], _ reach: Double) -> (Double, [Bool]) {
            let m = f.indices.map { f[$0] > minAhead && f[$0] <= reach && abs(r[$0]) <= lh }
            var hit = [Bool](repeating: false, count: nb)
            for q in f.indices where m[q] { hit[min(max(Int((r[q] + lh) / (2 * lh) * Double(nb)), 0), nb - 1)] = true }
            return (Double(hit.filter { $0 }.count) / Double(nb), m)
        }

        var kind: String?
        var ecls: [Int] = []
        let wmask = classes.indices.filter { wallLut2[Int(classes[$0])] && confOk[$0] }
        var (share, m) = laneShare(wmask.map { wf[$0] }, wmask.map { wr[$0] }, bcfg["aheadM"].double ?? 3.0)
        var reach = bcfg["aheadM"].double ?? 3.0
        var pf: [Double] = [], pr: [Double] = []
        var omaskUsed = false
        var ef: [Double] = [], er: [Double] = []
        if share >= (bcfg["widthFrac"].double ?? 0.7) {
            kind = "wall"
            ef = wmask.map { wf[$0] }; er = wmask.map { wr[$0] }
            ecls = wmask.map { Int(classes[$0]) }
        } else {
            reach = ocfg["aheadM"].double ?? 6.5
            let omask = classes.indices.filter { obsLut2[Int(classes[$0])] && confOk[$0] }
            omaskUsed = true
            (pf, pr) = recentObstaclePoints()
            let (pfw, prw) = rotateToWalk(pf, pr)
            ef = omask.map { wf[$0] } + pfw
            er = omask.map { wr[$0] } + prw
            ecls = omask.map { Int(classes[$0]) } + [Int](repeating: -1, count: pfw.count)
            (share, m) = laneShare(ef, er, reach)
            if share >= (ocfg["widthFrac"].double ?? 0.5) { kind = "obstacle" }
        }
        guard let kind else { return .null }
        let lf = ef.indices.filter { m[$0] }.map { ef[$0] }
        let near = lf.min() ?? 0, far = lf.max() ?? 0
        let wide = ef.indices.filter { ef[$0] > minAhead && ef[$0] <= min(reach, near + 1.5) && abs(er[$0]) <= lh + 1.5 }
        let cf = NP.mean(wide.map { ef[$0] }), cr = NP.mean(wide.map { er[$0] })
        let blockQ = Clock.clockQuarter(degrees(atan2(cr, cf)))
        func majority(_ ids: [Int]) -> Int? {
            var cnt: [Int: Int] = [:]
            for i in ids { cnt[i, default: 0] += 1 }
            var best: Int?, bestC = -1
            for i in cnt.keys.sorted() where cnt[i] ?? 0 > bestC { bestC = cnt[i] ?? 0; best = i }
            return best
        }
        let wl = bcfg.section("walkableLabels")
        var lab = "sidewalk"
        let under = classes.indices.filter { wf[$0] > 0.5 && wf[$0] <= 2.0 && abs(wr[$0]) <= lh && walkLut[Int(classes[$0])] }
        if let top = majority(under.map { Int(classes[$0]) }) { lab = wl[names[top]].string ?? lab }
        var blocker: JSONValue = .null
        let idsIn = (ecls.count == ef.count ? ecls.indices.filter { m[$0] }.map { ecls[$0] } : []).filter { $0 >= 0 }
        if let top = majority(idsIn) { blocker = top < names.count ? .string(names[top]) : .null }
        var walkway: JSONValue = .null
        let bmin = max(minAhead, near - (bcfg["walkwayBeforeM"].double ?? 2.0))
        let before = classes.indices.filter { walkLut[Int(classes[$0])] && wf[$0] >= bmin && wf[$0] <= near - 0.1 && abs(wr[$0]) <= lh }
        if let top = majority(before.map { Int(classes[$0]) }) { walkway = wl[names[top]] }
        var out: [(String, JSONValue)] = [("kind", .string(kind)), ("share", jnum(pyRound(share, 2))), ("label", .string(lab)),
                                          ("cfwd", jnum(pyRound(cf, 2))), ("cright", jnum(pyRound(cr, 2))),
                                          ("blockQ", jint(blockQ)), ("blockClock", .string(Clock.clockText(blockQ))),
                                          ("blocker", blocker), ("walkway", walkway), ("nearM", jnum(pyRound(near, 2)))]
        let wideOk = kind != "obstacle" || obsMinW <= 0 || LegacyStaticMap.wideSpan(obsWidths, obsMinW) >= obsMinWS - 1e-9
        out.append(("wideOk", .bool(wideOk)))
        var solidM = classes.indices.map { solidLut[Int(classes[$0])] && confOk[$0] }
        if !omaskUsed { (pf, pr) = recentObstaclePoints() }
        for q in pf.indices {
            let rr = rintInt(Double(ob.orow) - pf[q] / ob.cell), cc = rintInt(Double(ob.oc) + pr[q] / ob.cell)
            if rr >= 0, rr < size, cc >= 0, cc < size { solidM[rr * size + cc] = true }
        }
        let g = Int(((bcfg["freeHalfWidthM"].double ?? 0.25) / ob.cell - 1e-9).rounded(.up))
        if g > 0 {
            var offs: [(Int, Int)] = []
            for dy in -g...g { for dx in -g...g { offs.append((dy, dx)) } }
            solidM = dilateWith(solidM, size, size, offs)
        }
        let walkMin = Int((bcfg["walkMinConf"].double ?? 0.3) * 255)
        let walk = classes.indices.map { walkLut[Int(classes[$0])] && Int(conf[$0]) >= walkMin }
        var best: (Double, Double)?
        let step = bcfg["angleStepDeg"].double ?? 7.5
        let maxAng = bcfg["angleDeg"].double ?? 60.0
        let minClear = bcfg["minClearM"].double ?? 2.0
        let passDepth = bcfg["passDepthM"].double ?? 0.0
        var feas: [(Double, Double)] = []
        let kMax = Int(8.0 / ob.cell)
        for ang in NP.arange(-maxAng, maxAng + 1e-6, step) {
            if abs(ang) < 1e-6 { continue }
            let a = radians(ang)
            let aPose = radians(ang + walkYaw)
            var rays: [(Int, Int)] = []
            for k in 1..<kMax {
                let rr = rintInt(Double(ob.orow) - cos(aPose) * Double(k)), cc = rintInt(Double(ob.oc) + sin(aPose) * Double(k))
                if rr >= 0, rr < size, cc >= 0, cc < size { rays.append((rr, cc)) }
            }
            let blocked = rays.map { solidM[$0.0 * size + $0.1] }
            let firstBlock = blocked.firstIndex(of: true) ?? rays.count
            let wk = rays.map { walk[$0.0 * size + $0.1] }
            var run = 0, gap = 0
            var j = Int(0.5 / ob.cell)
            while j < firstBlock {
                if wk[j] {
                    run = j + 1; gap = 0
                } else {
                    gap += 1
                    if Double(gap) * ob.cell > 0.3 { break }
                }
                j += 1
            }
            let clear = Double(run) * ob.cell
            let need = max(minClear, (passDepth > 0 ? min(far + 0.5, near + passDepth) : far + 0.5) / cos(a))
            if clear >= need - 1e-9 {
                feas.append((ang, clear))
                if best == nil || abs(ang) < abs(best?.1 ?? 0) - 1e-9
                    || (abs(abs(ang) - abs(best?.1 ?? 0)) <= 1e-9 && clear > (best?.0 ?? 0) + 1e-9) {
                    best = (clear, ang)
                }
            }
        }
        if !feas.isEmpty && (bcfg["freeChoice"].string ?? "min") == "group" {
            var runs: [[(Double, Double)]] = [[feas[0]]]
            for ray in feas.dropFirst() {
                if let lastRay = runs[runs.count - 1].last, ray.0 - lastRay.0 <= step + 1e-6 {
                    runs[runs.count - 1].append(ray)
                } else {
                    runs.append([ray])
                }
            }
            var widest = runs[0]
            func sumC(_ g: [(Double, Double)]) -> Double { g.reduce(0.0) { $0 + $1.1 } }
            for g2 in runs.dropFirst() where g2.count > widest.count || (g2.count == widest.count && sumC(g2) > sumC(widest)) {
                widest = g2
            }
            let mid = 0.5 * (widest[0].0 + widest[widest.count - 1].0)
            var pick = widest[0]
            for ray in widest.dropFirst() {
                let k1 = (abs(ray.0 - mid), abs(ray.0)), k0 = (abs(pick.0 - mid), abs(pick.0))
                if k1 < k0 { pick = ray }
            }
            best = (pick.1, pick.0)
        }
        guard let (clear, ang) = best else {
            out.append(("free", .null))
            return jobj(out)
        }
        let a = radians(ang + walkYaw)
        let cq = Clock.clockQuarter(ang)
        let jEnd = max(0, Int(clear / ob.cell) - 1)
        let endR = rintInt(Double(ob.orow) - cos(a) * Double(jEnd + 1)), endC = rintInt(Double(ob.oc) + sin(a) * Double(jEnd + 1))
        var endName: JSONValue = .null
        if endR >= 0, endR < size, endC >= 0, endC < size, Int(classes[endR * size + endC]) < names.count {
            endName = .string(names[Int(classes[endR * size + endC])])
        }
        out += [("free", .bool(true)), ("endClass", endName), ("clearM", jnum(pyRound(clear, 1))), ("bearingDeg", jnum(ang)),
                ("clockQ", jint(cq)), ("clock", .string(Clock.clockText(cq))), ("fwd", jnum(pyRound(cos(a) * clear, 2))),
                ("right", jnum(pyRound(sin(a) * clear, 2)))]
        return jobj(out)
    }
}

nonisolated enum LegacyFaceEdge {
    typealias Result = FaceEdge.Result
    typealias Line = FaceEdge.Line
    static let none = FaceEdge.none

    /// `scipy.ndimage.uniform_filter(x, size, mode="constant")` on a (h, w) float64 map: the running sum of
    /// `uniform_filter1d` along axis 0, then axis 1.
    static func uniformFilter(_ x: [Double], _ h: Int, _ w: Int, _ size: Int) -> [Double] {
        let s1 = size / 2
        func line(_ get: (Int) -> Double, _ n: Int) -> [Double] {
            func at(_ k: Int) -> Double { let i = k - s1; return i >= 0 && i < n ? get(i) : 0.0 }
            var out = [Double](repeating: 0, count: n)
            var tmp = 0.0
            for k in 0..<size { tmp += at(k) }
            out[0] = tmp / Double(size)
            if n > 1 {
                for k in 1..<n {
                    tmp += at(k + size - 1) - at(k - 1)
                    out[k] = tmp / Double(size)
                }
            }
            return out
        }
        var a = x
        for j in 0..<w {
            let col = line({ x[$0 * w + j] }, h)
            for i in 0..<h { a[i * w + j] = col[i] }
        }
        var b = a
        for i in 0..<h {
            let row = line({ a[i * w + $0] }, w)
            for j in 0..<w { b[i * w + j] = row[j] }
        }
        return b
    }

    /// Per cell: the angle (deg, 0..90) of the principal axis of the family cells within `crossRadiusM` from the
    /// forward direction; -1 where too few / too round.
    // py: engine/worldmap/faceedge.py:local_orientation
    static func localOrientation(_ fam: [Bool], _ h: Int, _ w: Int, _ cell: Double, _ cfg: JSONValue) -> [Double] {
        let rad = max(1, pyRoundInt((cfg["crossRadiusM"].double ?? 0.5) / cell))
        let size = 2 * rad + 1
        let m = fam.map { $0 ? 1.0 : 0.0 }
        var f = [Double](repeating: 0, count: h * w), r = f
        for i in 0..<h { for j in 0..<w { f[i * w + j] = -Double(i) * cell; r[i * w + j] = Double(j) * cell } }
        // numpy: `filtered * size * size`, two products (not one by size**2: the last bit decides `n >= crossMinCells`)
        func u(_ x: [Double]) -> [Double] { uniformFilter(x, h, w, size).map { $0 * Double(size) * Double(size) } }
        let mf0 = m.indices.map { m[$0] * f[$0] }, mr0 = m.indices.map { m[$0] * r[$0] }
        let n = u(m)
        let uf = u(mf0), ur = u(mr0)
        let uff = u(m.indices.map { mf0[$0] * f[$0] }), urr = u(m.indices.map { mr0[$0] * r[$0] })
        let ufr = u(m.indices.map { mf0[$0] * r[$0] })
        let minCells = cfg["crossMinCells"].double ?? 6, elong = cfg["crossElongation"].double ?? 2.0
        return n.indices.map { p in
            let safe = max(n[p], 1.0)
            let mf = uf[p] / safe, mr = ur[p] / safe
            let vff = max(uff[p] / safe - mf * mf, 0.0)
            let vrr = max(urr[p] / safe - mr * mr, 0.0)
            let vfr = ufr[p] / safe - mf * mr
            let tr = vff + vrr
            let hd = (vff - vrr) / 2.0
            let det = sqrt(max(hd * hd + vfr * vfr, 0.0))
            let l1 = tr / 2.0 + det, l2 = max(tr / 2.0 - det, 1e-9)
            let ang = abs(0.5 * degrees(atan2(2.0 * vfr, vff - vrr)))
            return n[p] >= minCells && sqrt(l1 / l2) >= elong ? ang : -1.0
        }
    }

    /// Face / edge / none for the candidate cells (a subset of the family cells in the corridor).
    // py: engine/worldmap/faceedge.py:classify
    static func classify(_ cand: [Bool], _ fwd: [Double], _ right: [Double], _ size: Int, _ cfg: JSONValue,
                         _ lines: (left: Line?, right: Line?), _ orient: [Double]) -> Result {
        let idx = cand.indices.filter { cand[$0] }
        let f = idx.map { fwd[$0] }, r = idx.map { right[$0] }
        let n = idx.count
        var prot = [Double](repeating: .nan, count: n), ldist = prot
        var edge = [Bool](repeating: false, count: n), hasLine = edge
        let band = cfg["edgeBandM"].double ?? 0.25, blur = cfg["edgeBlurPerM"].double ?? 0.02
        for (side, sign) in [("left", -1.0), ("right", 1.0)] {
            guard let L = side == "left" ? lines.left : lines.right else { continue }
            for q in 0..<n {
                let mine = side == "left" ? r[q] < 0 : r[q] >= 0
                guard mine else { continue }
                let lr = L.a + L.b * f[q]
                let d = abs(r[q] - lr)
                ldist[q] = d
                prot[q] = sign * (lr - r[q])
                hasLine[q] = true
                if d <= band + blur * f[q] { edge[q] = true }
            }
        }
        var other = [Bool](repeating: false, count: n)
        if cfg["crossSideEdge"].bool ?? true {
            for side in ["left", "right"] {
                guard let L = side == "left" ? lines.left : lines.right else { continue }
                let otherLine = side == "right" ? lines.left : lines.right
                if otherLine != nil { continue }
                for q in 0..<n {
                    let mine = side == "right" ? r[q] < 0 : r[q] >= 0
                    guard mine else { continue }
                    let d = abs(r[q] - (L.a + L.b * f[q]))
                    other[q] = true
                    if d <= band + blur * f[q] { edge[q] = true }
                    ldist[q] = d
                }
            }
            for q in 0..<n where other[q] { hasLine[q] = true }
        }
        let ang = idx.map { orient[$0] }
        let crossDeg = cfg["crossAngleDeg"].double ?? 45, protM = cfg["faceProtrusionM"].double ?? 0.3
        var verdict = [Int8](repeating: none, count: n), reason = [String](repeating: "", count: n)
        for q in 0..<n {
            let cross = ang[q] >= crossDeg
            let protr = (prot[q].isNaN ? -1e9 : prot[q]) >= protM
            let isFace = !edge[q] && (protr || cross || !hasLine[q])
            if edge[q] { verdict[q] = FaceEdge.edge; reason[q] = "edge" }
            if isFace {
                verdict[q] = FaceEdge.face
                if !protr && !cross { reason[q] = "noline" }
                if cross { reason[q] = "cross" }
                if protr { reason[q] = "protrusion" }
            }
        }
        return Result(rows: idx.map { $0 / size }, cols: idx.map { $0 % size }, fwd: f, right: r, verdict: verdict,
                      protrusionM: prot, lineDistM: ldist, angleDeg: ang, reason: reason)
    }
}
