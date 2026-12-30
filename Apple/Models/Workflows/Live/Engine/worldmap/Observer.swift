//
//  Observer.swift
//  HackEye
//
//  The worldmap's per-frame observation (HKA26.2 S5): surfaces by inverse ground projection through the lens ground
//  geometry, object bases at their depth, the joined wall faces, the free rays in front of them and the cells hidden
//  behind the occluders. A port of `engine/worldmap/observer.py`; float32 only where numpy keeps float32 (the weights).
//

import Foundation

/// The worldmap's class kinds and the unknown cell value.
public nonisolated enum MapKind {
    public static let unknown: UInt8 = 255
}

/// Python `round(x)` to an Int (half to even).
@inline(__always) nonisolated func pyRoundInt(_ x: Double) -> Int { Int(x.rounded(.toNearestOrEven)) }
/// numpy `rint` (half to even) to an Int.
@inline(__always) nonisolated func rintInt(_ x: Double) -> Int { Int(x.rounded(.toNearestOrEven)) }

/// numpy `nanmedian` of a list (NaN when every value is NaN).
nonisolated func nanMedian(_ a: [Double]) -> Double {
    let v = a.filter { !$0.isNaN }
    return v.isEmpty ? .nan : NP.median(v)
}

/// One frame's ego-centric observation: (classes uint8 [255 = unknown], weight float32).
// py: engine/worldmap/observer.py:Observer
public nonisolated final class Observer: @unchecked Sendable {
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
    /// v26.4.5: this frame's `objectBases` (observe computed them; `StaticMap.update` reads them instead of repeating the
    /// call on the same grid / frame / depth map).
    public var lastBases: (rr: [Int], cc: [Int], dist: [Double], lat: [Double]) = ([], [], [], [])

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
    // py: engine/worldmap/observer.py:Observer.frame_cam_h
    public func frameCamH(_ frame: JSONValue) -> Double {
        let ego = frame["ego"]
        if tilt, ego["cameraHeightSource"].string == "lidar", ego["cameraHeightM"].truthy, let h = ego["cameraHeightM"].double {
            return h
        }
        return camH * groundScale(frame)
    }

    // py: engine/worldmap/observer.py:Observer.wobble_confidence
    func wobbleConfidence(_ frame: JSONValue) -> Double {
        guard wobble > 0, let rate = frame["ego"]["pitchRateDegS"].double else { return 1.0 }
        let q = max(0.0, rate - wobbleFree) / wobble
        return 1.0 / (1.0 + q * q)
    }

    // py: engine/worldmap/observer.py:Observer.ground_scale
    func groundScale(_ frame: JSONValue) -> Double {
        let mode = cfg["groundScale"].string ?? "auto"
        if mode == "one" || (mode == "auto" && depthSource) { return 1.0 }
        return frame["scale"].truthy ? (frame["scale"].double ?? 1.0) : 1.0
    }

    /// (rows, cols, below-surface mask) of the lowest pixel of every vertical run of an object class (not on the sky).
    // py: engine/worldmap/observer.py:Observer._bases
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
    // py: engine/worldmap/observer.py:Observer._run_depth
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
    // py: engine/worldmap/observer.py:Observer.object_bases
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
    // py: engine/worldmap/observer.py:Observer._face_ground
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
    // py: engine/worldmap/observer.py:Observer._smooth_faces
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
    // py: engine/worldmap/observer.py:Observer._face_rays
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
        rayClear = Observer.box3(m, size)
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
    // py: engine/worldmap/observer.py:Observer._hidden_cells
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
    // py: engine/worldmap/observer.py:Observer._face_cells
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
    // py: engine/worldmap/observer.py:Observer.observe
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
        lastBases = (rr, cc, dist, latB)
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
    /// v26.4.5: the frame-constant trig (pitch, its cos / sin, the roll's cos / sin) is computed once and the row-only
    /// parts (`z`, `y`, `y / z`, `y / z * fy`) once per row; every per-cell expression is the one of
    /// `GroundGeom.groundPixel` / `Lens.project` (same operands, same order).
    // py: engine/worldmap/observer.py:Observer._ground_surfaces
    func groundSurfaces(_ obs: inout [UInt8], _ grid: [UInt8], _ kgrid: [UInt8], _ horizon: Double, _ camHF: Double) {
        let lens = geo.lens
        if lens.model == .equidistant {   // the generic per-cell path (an equidistant lens has per-cell trig)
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
            return
        }
        let phi = GroundGeom.pitch(geo, horizon)
        let h = camHF
        let cp = cos(phi), sp = sin(phi)
        let roll = geo.roll
        let rolled = roll != 0
        let cr = cos(roll), sr = sin(roll)
        let fx = lens.fx, fy = lens.fy, cx = lens.cx, cy = lens.cy
        var lat = [Double](repeating: 0, count: size)
        for j in 0..<size { lat[j] = right[j] - latOff }
        for i in 0..<size {
            let f = fwd[i * size]
            guard f >= minFwd && f <= maxRange else { continue }
            let z = f * cp + h * sp
            let y = h * cp - f * sp
            guard z > 1e-6 else { continue }   // NaN row / column: skipped by the finite test
            let yn = y / z
            let pyRow = yn * fy
            for j in 0..<size {
                let xn = lat[j] / z
                var px = xn * fx, py = pyRow
                if rolled { (px, py) = (px * cr + py * sr, -px * sr + py * cr) }
                let colF = px + cx, rowF = py + cy
                guard rowF.isFinite && colF.isFinite else { continue }
                let ri = Int(rowF.rounded(.down)), ci = Int(colF.rounded(.down))
                guard ri >= 0, ri < gh, ci >= 0, ci < gw else { continue }
                if kgrid[ri * gw + ci] == WorldmapKinds.surface { obs[i * size + j] = grid[ri * gw + ci] }
            }
        }
    }
}
