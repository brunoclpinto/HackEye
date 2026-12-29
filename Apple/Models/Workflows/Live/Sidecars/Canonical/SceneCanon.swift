//
//  SceneCanon.swift
//  HackEye
//
//  The Swift values of the S2 writes (surface_region ... surface_crosswalk) in canonical form, shared by the
//  golden replay and the stage record (HKA26.3 A2).
//

import Foundation

nonisolated enum SceneCanon {
    static func region(_ r: Region?, gh: Int, gw: Int) -> Canon {
        guard let r else { return .null }
        return .dict([("group", .string(r.group)), ("label", .string(r.label)),
                      ("mask", .bools(r.mask, shape: [gh, gw])), ("left", .f64(r.left)), ("right", .f64(r.right))])
    }

    static func gps(_ g: GpsState?) -> Canon {
        guard let g else { return .null }
        return .dict([("lat", .opt(g.lat)), ("lon", .opt(g.lon)), ("speedMps", .opt(g.speedMps)), ("dop", .double(g.dop)),
                      ("fix", .int(g.fix)), ("good", .bool(g.good))])
    }

    static func egoSens(_ e: EgoSens) -> Canon {
        guard e.present else { return .dict([]) }
        var d: [(String, Canon)] = [("pitchDeg", .opt(e.pitchDeg)), ("rollDeg", .opt(e.rollDeg)), ("gps", gps(e.gps))]
        if let v = e.rollCorrectDeg { d.append(("rollCorrectDeg", .double(v))) }
        if let v = e.horizonImageY { d.append(("horizonImageY", .double(v))) }
        if let v = e.pitchRateDegS { d.append(("pitchRateDegS", .double(v))) }
        return .dict(d)
    }

    /// The canonical value of a Python attribute name (frame state first, as the dumper), nil = not mapped yet.
    static func value(_ attr: String, _ s: RunState, _ f: FrameState) -> Canon? {
        switch attr {
        // surface_region
        case "adopted": return f.adopted.map { .list([.opt($0.old), .string($0.new), .bool($0.announce)]) } ?? .null
        case "group": return .opt(f.group)
        case "prev_group": return .opt(s.prevGroup)
        case "prev_left": return .f64opt(s.prevLeft)
        case "prev_right": return .f64opt(s.prevRight)
        case "region": return region(f.region, gh: s.gh, gw: s.gw)
        // surface_horizon
        case "first_t": return .opt(s.firstT)
        case "h_state": return .double(s.hState)
        case "horizon": return .double(s.horizon)
        case "last_estimate_t": return .double(s.lastEstimateT)
        case "a_b": return .opt(f.aB)
        case "max_step": return .opt(f.maxStep)
        case "raw": return .opt(f.raw)
        case "step": return .opt(f.step)
        case "target": return .opt(f.target)
        case "warm": return .opt(f.warm)
        // egosignals_lookup
        case "_roll": return .opt(f.roll)
        case "cad": return .f64opt(f.cad)
        case "cadence": return .opt(f.cadence)
        case "ego_pose": return .dict(f.egoPose.sorted { $0.key < $1.key }.map { ($0.key, .double($0.value)) })
        case "ego_sens": return egoSens(f.egoSens)
        case "flow_heading": return .opt(f.flowHeading)
        case "g_now": return gps(f.gNow)
        case "ground_visible": return .opt(f.groundVisible)
        case "hcum": return .f64opt(f.hcum)
        case "heading": return .opt(f.heading)
        case "j": return .opt(f.j)
        case "mt": return .f64opt(f.mt)
        case "pitch_now": return .opt(f.pitchNow)
        case "roll_now": return .opt(f.rollNow)
        case "stat": return f.stat.map { .bools($0) } ?? .null
        case "stationary": return .bool(f.stationary)
        case "step_len": return .double(s.stepLen)
        case "walk_cadence": return .opt(f.walkCadence)
        case "walk_src": return .opt(f.walkSrc)
        case "walk_yaw": return .double(f.walkYaw)
        // surface_crosswalk
        case "cw_change": return .opt(f.cwChange)
        default: return nil
        }
    }
}

