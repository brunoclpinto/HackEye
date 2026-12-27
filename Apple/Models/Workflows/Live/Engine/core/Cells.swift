//
//  Cells.swift
//  HackEye
//
//  engine/core/cells.py: grid-cell thresholds as angles. The config keeps them in cells of the GoPro lens; a mobile
//  run converts them once with its own lens (lengths x lin, areas x lin^2), on a copy of the config.
//

import Foundation

public nonisolated enum Cells {
    public static let goproHfovDeg = 118.0
    public static let goproGridW = 240
    public static let goproCellDeg = goproHfovDeg / Double(goproGridW)

    public static let lengthKeys = [
        "ego.stationary.enterPx", "ego.stationary.leavePx", "geometry.minRegionRows", "surfaces.passUnderRows",
        "roles.boundaryMarginPx", "personSplit.valleyRows", "personSplit.minPiecePx", "tree.gapRows",
        "tracking.motionMinRowsBelowHorizon", "distance.groundDepth.minRowsBelowHorizon",
        "distance.groundCheck.minRowsBelowHorizon",
    ]
    public static let areaKeys = ["minComponentFraction", "distance.anchorMinCells"]

    // py: engine/core/cells.py:cell_deg
    public static func cellDeg(_ lens: Lens) -> Double { degrees(1.0 / lens.fx) }

    // py: engine/core/cells.py:CellScale
    public struct CellScale: Sendable, Equatable {
        public var on = false
        public var lin = 1.0
        public var area = 1.0
        public var cellDeg = Cells.goproCellDeg
    }

    // py: engine/core/cells.py:scale_for
    public static func scaleFor(_ lens: Lens?, mode: JSONValue, mobile: Bool) -> CellScale {
        let on: Bool
        if let m = mode.string { on = m == "mobile" ? mobile : m == "all" } else { on = mode.truthy }
        guard on, let lens else { return CellScale() }
        let cd = cellDeg(lens)
        let lin = goproCellDeg / cd
        if abs(lin - 1.0) < 1e-9 { return CellScale() }
        return CellScale(on: true, lin: lin, area: lin * lin, cellDeg: cd)
    }

    /// (config, {key: [gopro cells, run cells]}): the config itself for the identity, else a copy with the keys
    /// converted (`cells.skip` keeps its keys). Integer keys stay integers, at least 1.
    // py: engine/core/cells.py:converted_config
    public static func convertedConfig(_ config: JSONValue, _ scale: CellScale) -> (JSONValue, [(String, Double, Double)]) {
        guard scale.on else { return (config, []) }
        var out = config
        var done: [(String, Double, Double)] = []
        let skip = Set(config.section("cells")["skip"].strings ?? [])
        for (keys, f) in [(lengthKeys, scale.lin), (areaKeys, scale.area)] {
            for k in keys where !skip.contains(k) {
                let parts = k.split(separator: ".").map(String.init)
                let old = parts.reduce(out) { $0[$1] }
                guard case .number(let tok) = old, let v = old.double else { continue }
                let isInt = Int(tok) != nil
                let new: JSONValue = isInt ? .number(String(max(1, pyRound(v * f) ))) : .number(pyRepr(v * f))
                out = setting(out, parts[...], new)
                done.append((k, v, pyRound(new.double ?? 0, 6)))
            }
        }
        return (out, done)
    }

    private static func setting(_ v: JSONValue, _ path: ArraySlice<String>, _ new: JSONValue) -> JSONValue {
        guard let k = path.first else { return new }
        var o = v
        o[k] = setting(v[k], path.dropFirst(), new)
        return o
    }
}

/// Python's `repr(float)` (shortest round-trip), as a JSON number token.
public nonisolated func pyRepr(_ v: Double) -> String {
    if v.isNaN { return "NaN" }
    if v.isInfinite { return v > 0 ? "Infinity" : "-Infinity" }
    var s = "\(v)"   // Swift's description is the shortest round-trip form too
    if s.contains("e") {
        // Python: 1e-05 / 1e+16; Swift: 1e-05 / 1e+16 as well
        return s
    }
    if !s.contains(".") { s += ".0" }
    return s
}
