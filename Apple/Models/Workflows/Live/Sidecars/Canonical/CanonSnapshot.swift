//
//  CanonSnapshot.swift
//  HackEye
//
//  HKA26.4 26.4.9: the stage record's analysis-thread half. `StageValue.snapshot` freezes what the canonical encoders
//  of one write read and leaves the building of the `Canon` value to the writer queue. The expensive writes (items,
//  tracks, masks, depth map, series arrays, JSON documents) are snapshotted: value types as they are (arrays are
//  copy-on-write), the mutable `Item` / `Track` / `Region` instances copied. The cheap scalar writes are built at
//  once, exactly as before. The `Canon` of a snapshot is built by the same `SceneCanon` / `ObjectCanon` functions on
//  the copies, so the bytes are identical.
//

import Foundation

/// One write's value: built already, or a closure over a frozen snapshot.
public nonisolated enum StageValue: @unchecked Sendable {
    case ready(Canon)
    case deferred(@Sendable () -> Canon)

    public func build() -> Canon {
        switch self {
        case .ready(let c): return c
        case .deferred(let f): return f()
        }
    }

    /// nil = the attribute is not mapped.
    static func snapshot(_ attr: String, _ s: RunState, _ f: FrameState) -> StageValue? {
        if let d = deferred(attr, s, f) { return .deferred(d) }
        guard let c = SceneCanon.value(attr, s, f) ?? ObjectCanon.value(attr, s, f) else { return nil }
        return .ready(c)
    }

    /// The attributes whose canon is costly to build; nil = build at once.
    private static func deferred(_ attr: String, _ s: RunState, _ f: FrameState) -> (@Sendable () -> Canon)? {
        switch attr {
        case "region":
            let r = f.region.map { Region(group: $0.group, label: $0.label, mask: $0.mask, left: $0.left, right: $0.right) }
            let gh = s.gh, gw = s.gw
            return { SceneCanon.region(r, gh: gh, gw: gw) }
        case "mt": let a = f.mt; return { .f64opt(a) }
        case "cad": let a = f.cad; return { .f64opt(a) }
        case "hcum": let a = f.hcum; return { .f64opt(a) }
        case "stat": let a = f.stat; return { a.map { .bools($0) } ?? .null }
        case "dmap": let d = f.dmap; return { ObjectCanon.depthMap(d) }
        case "items":
            let a = f.items?.map { $0.copy() }
            return { a.map { .list($0.map(ObjectCanon.item)) } ?? .null }
        case "tr": let t = f.tr?.copy(); return { t.map(ObjectCanon.track) ?? .null }
        case "tracks":
            let a = s.tracks.items.map { (String($0.key), $0.value.copy()) }
            return { .dict(a.map { ($0.0, ObjectCanon.track($0.1)) }) }
        case "g": let g = f.g?.copy(); return { g.map(ObjectCanon.item) ?? .null }
        case "real":
            let a = f.real?.items.map { (String($0.key), $0.value.copy()) }
            return { a.map { r in .dict(r.map { ($0.0, ObjectCanon.item($0.1)) }) } ?? .null }
        case "beeping": let a = f.beeping?.map { $0.copy() }; return { a.map { .list($0.map(ObjectCanon.item)) } ?? .null }
        case "near_soft": let a = f.nearSoft?.map { $0.copy() }; return { a.map { .list($0.map(ObjectCanon.item)) } ?? .null }
        case "dc_rep": let j = f.dcRep; return { j.map(Canon.json) ?? .null }
        case "walls": let j = f.walls; return { j.map(Canon.json) ?? .null }
        case "corridor_out": let j = f.corridorOut; return { j.map(Canon.json) ?? .null }
        case "frame_in": let j = f.frameIn; return { j.map(Canon.json) ?? .null }
        case "wt_out": let a = f.wtOut; return { a.map { .list($0.map(Canon.json)) } ?? .null }
        case "wt_course": let j = s.wtCourse; return { j.map(Canon.json) ?? .null }
        case "wt_rows": let j = s.wtRows; return { j.map(Canon.json) ?? .null }
        case "blk": let j = f.blk; return { j.map(Canon.json) ?? .null }
        case "speech": let j = f.speech?.json; return { j.map(Canon.json) ?? .null }
        default: return nil
        }
    }
}
