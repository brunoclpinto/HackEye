//
//  ObjectCanon.swift
//  HackEye
//
//  The canonical values (contract section 2.1) of the S3 / S4 writes: items and tracks as dicts of their dataclass
//  fields, the depth map as a float16 digest, the frame / run attributes of detection ... depthscale_report.
//  Moved into the app target by HKA26.3 A2: shared by the golden replay and the stage record.
//

import Foundation

nonisolated enum ObjectCanon {
    static func box(_ b: ItemBox) -> Canon {
        .dict([("x1", .double(b.x1)), ("y1", .double(b.y1)), ("x2", .double(b.x2)), ("y2", .double(b.y2))])
    }

    static func pairs(_ a: [(Double, Double)]) -> Canon { .list(a.map { .list([.double($0.0), .double($0.1)]) }) }

    static func doubles(_ a: [Double]?) -> Canon { a.map { .list($0.map { .double($0) }) } ?? .null }

    static func slice(_ r: Range<Int>) -> Canon { .dict([("slice", .list([.int(r.lowerBound), .int(r.upperBound), .null]))]) }

    // py: engine/core/types.py:Item (dataclass fields, in order)
    static func item(_ it: Item) -> Canon {
        let shape: Canon = it.shape.map {
            .list([.bools($0.mask, shape: [$0.height, $0.width]), .int($0.col0), .int($0.row0)])
        } ?? .null
        let fullRef: Canon = it.fullRef.map {
            .list([.i32($0.labels.data, shape: [$0.labels.height, $0.labels.width]), .list([slice($0.rows), slice($0.cols)]),
                   .int($0.label)])
        } ?? .null
        let depthCells: Canon = it.depthCells.map {
            .list([.list($0.rows.map { .int($0) }), .list($0.cols.map { .int($0) })])
        } ?? .null
        let wcourse: Canon = it.wcourse.map { .list([.double($0.0), .double($0.1), .bool($0.2)]) } ?? .null
        return .dict([
            ("group", .string(it.group)), ("class_name", .string(it.className)), ("bbox", doubles(it.bbox)),
            ("contact_y", .double(it.contactY)), ("distance_m", .double(it.distanceM)), ("lateral_m", .double(it.lateralM)),
            ("bearing", .double(it.bearing)), ("clock", .int(it.clock)), ("pan", .double(it.pan)),
            ("area_frac", .double(it.areaFrac)), ("clipped", .bool(it.clipped)), ("touches", .bool(it.touches)),
            ("lane_hit", .bool(it.laneHit)), ("along_path", .bool(it.alongPath)), ("lane_cover", .double(it.laneCover)),
            ("contact_y_raw", .double(it.contactYRaw)), ("area_m2", .double(it.areaM2)), ("track_id", .int(it.trackId)),
            ("closing", .opt(it.closing)), ("moving", .opt(it.moving)), ("approaching", .bool(it.approaching)),
            ("steps", .double(it.steps)), ("label", .string(it.label)), ("role", .string(it.role)),
            ("urgency", .string(it.urgency)), ("settled", .bool(it.settled)), ("family", .string(it.family)),
            ("role_run", .int(it.roleRun)), ("role_s", .double(it.roleS)), ("closing_raw", .opt(it.closingRaw)), ("landmark", .bool(it.landmark)),
            ("receding", .bool(it.receding)), ("ego_known", .bool(it.egoKnown)), ("own_fast", .bool(it.ownFast)),
            ("ego_settled", .bool(it.egoSettled)), ("summary_ok", .bool(it.summaryOk)), ("people", .bool(it.people)),
            ("fast", .bool(it.fast)), ("speak", .bool(it.speak)), ("thin", .bool(it.thin)), ("collision", .bool(it.collision)),
            ("prox_run", .int(it.proxRun)), ("prox_s", .double(it.proxS)), ("proximity", .bool(it.proximity)),
            ("present_run", .int(it.presentRun)), ("present_s", .double(it.presentS)),
            ("wx", .double(it.wx)), ("wy", .double(it.wy)), ("mem_id", .opt(it.memId)), ("mem_named", .bool(it.memNamed)),
            ("mem_approach", .bool(it.memApproach)), ("mem_danger", .bool(it.memDanger)), ("shape", shape),
            ("clock_q", .int(it.clockQ)), ("clock_text", .string(it.clockText)), ("depth_m", .opt(it.depthM)),
            ("depth_on", .bool(it.depthOn)), ("depth_raw", .opt(it.depthRaw)), ("from_depth", .bool(it.fromDepth)),
            ("lat_vel", .opt(it.latVel)), ("cross_mps", .opt(it.crossMps)), ("depth_cells", depthCells),
            ("lane_part_weak", .bool(it.lanePartWeak)), ("lane_part", .bool(it.lanePart)), ("map_source", .string(it.mapSource)),
            ("map_cells", .int(it.mapCells)), ("map_world", doubles(it.mapWorld)),
            ("image_dl", it.imageDl.map { .list($0.map(Canon.json)) } ?? .null), ("solid_corrected", .bool(it.solidCorrected)),
            ("raw_distance_m", .opt(it.rawDistanceM)), ("inside_solid", .bool(it.insideSolid)), ("coasting", .bool(it.coasting)),
            ("ghost", .bool(it.ghost)), ("held", .string(it.held)), ("map_judged", .bool(it.mapJudged)),
            ("face_edge", it.faceEdge.map(Canon.json) ?? .null), ("base_row", .int(it.baseRow)), ("base_col", .int(it.baseCol)),
            ("dist_source", .string(it.distSource)), ("raw_depth_m", .opt(it.rawDepthM)), ("ground_m", .opt(it.groundM)),
            ("srcsel", .string(it.srcsel)), ("track_motion", doubles(it.trackMotion)), ("tree", .bool(it.tree)),
            ("unstable", .bool(it.unstable)), ("jumped", .bool(it.jumped)), ("full_ref", fullRef), ("pred_v", doubles(it.predV)),
            ("wcourse", wcourse), ("course_src", .string(it.courseSrc)), ("followed", .bool(it.followed)), ("own", doubles(it.own)),
            ("own_ok", .bool(it.ownOk)), ("own_closing", .opt(it.ownClosing)), ("near_pass", .bool(it.nearPass)),
            ("from_side", .string(it.fromSide)), ("robust", .string(it.robust)), ("robust_m", .opt(it.robustM)),
            ("robust_lat", .opt(it.robustLat)),
        ])
    }

    // py: engine/core/types.py:Track
    static func track(_ t: Track) -> Canon {
        .dict([
            ("id", .int(t.id)), ("group", .string(t.group)), ("class_name", .string(t.className)), ("box", box(t.box)),
            ("last_t", .double(t.lastT)), ("first_t", .double(t.firstT)), ("last_distance", .double(t.lastDistance)),
            ("last_lateral", .double(t.lastLateral)), ("history", pairs(t.history)), ("closing", .opt(t.closing)),
            ("moving", .opt(t.moving)), ("danger_done", .bool(t.dangerDone)), ("final_done", .bool(t.finalDone)),
            ("feature_done", .bool(t.featureDone)), ("thin_done", .bool(t.thinDone)), ("contact_s", .opt(t.contactS)),
            ("present_run", .int(t.presentRun)), ("present_t0", .opt(t.presentT0)), ("role", .string(t.role)),
            ("role_run", .int(t.roleRun)), ("role_t0", .opt(t.roleT0)),
            ("mem_id", .opt(t.memId)), ("linked_t", .double(t.linkedT)), ("under_last", .opt(t.underLast)),
            ("under_fired", .bool(t.underFired)), ("dhist", pairs(t.dhist)),
            ("lhist", .list(t.lhist.map { .list($0.map { .opt($0) }) })), ("lp_strong_t", .opt(t.lpStrongT)),
            ("lane_part", .bool(t.lanePart)), ("along_s", .opt(t.alongS)), ("along_t", .double(t.alongT)),
            ("feature_frames", .int(t.featureFrames)), ("feature_s", .double(t.featureS)), ("feature_last_t", .opt(t.featureLastT)),
            ("approach_done", .bool(t.approachDone)), ("mstate", .opt(t.mstate)),
            ("prox_run", .int(t.proxRun)), ("prox_t0", .opt(t.proxT0)), ("context_seen", .bool(t.contextSeen)),
            ("ghost_src", t.ghostSrc.map(item) ?? .null), ("ghost_t0", .opt(t.ghostT0)), ("still_t0", .opt(t.stillT0)),
            ("d_prev", .opt(t.dPrev)), ("d_prev_t", .double(t.dPrevT)), ("df_prev", .opt(t.dfPrev)),
            ("df_prev_t", .double(t.dfPrevT)), ("jump_t", .double(t.jumpT)), ("said", doubles(t.said)),
        ])
    }

    static func depthMap(_ d: DepthMap?) -> Canon {
        guard let d else { return .null }
        return .f16(d.data, shape: [d.height, d.width])
    }

    /// The canonical value of a Python attribute name of the S3 / S4 stages, nil = not mapped.
    static func value(_ attr: String, _ s: RunState, _ f: FrameState) -> Canon? {
        switch attr {
        // detection
        case "a_cells": return .opt(f.aCells)
        case "a_hz": return .opt(f.aHz)
        case "a_raw": return .opt(f.aRaw)
        case "dmap": return depthMap(f.dmap)
        case "items": return f.items.map { .list($0.map(item)) } ?? .null
        case "k": return .opt(f.k)
        case "lid_scale": return .opt(f.lidScale)
        // tracking
        case "a_c": return .opt(f.aC)
        case "a_t": return .opt(f.aT)
        case "d_s": return .opt(f.dS)
        case "last_hard_pan_t": return .double(s.lastHardPanT)
        case "matches": return f.matches.map { m in .dict(m.items.map { (String($0.key), .int($0.value)) }) } ?? .null
        case "min_span": return .opt(f.minSpan)
        case "next_id": return .int(s.nextId)
        case "next_lane_part_id": return .int(s.nextLanePartId)
        case "pan_shift": return .opt(f.panShift)
        case "prev_heading": return .opt(s.prevHeading)
        case "raw_closing": return .opt(f.rawClosing)
        case "tid": return .opt(f.tid)
        case "tr": return f.tr.map(track) ?? .null
        case "tracks": return .dict(s.tracks.items.map { (String($0.key), track($0.value)) })
        // depthscale
        case "a_now": return .opt(f.aNow)
        case "c_source": return .opt(s.cSource)
        case "d_use": return .opt(f.dUse)
        case "dc_rep": return f.dcRep.map(Canon.json) ?? .null
        case "depth_scale_source": return .opt(s.depthScaleSource)
        case "ds": return .opt(f.ds)
        case "level": return .opt(f.level)
        case "prior_c": return .opt(f.priorC)
        case "r": return .opt(f.r)
        case "raw_c": return .opt(f.rawC)
        case "sc_total": return .opt(f.scTotal)
        case "sig_rows": return .opt(f.sigRows)
        case "walls": return f.walls.map(Canon.json) ?? .null
        case "wit": return f.wit.map(pairs) ?? .null
        case "y_l": return .opt(f.yL)
        // tracking_jump
        case "d_before": return .opt(f.dBefore)
        case "d_before_t": return .opt(f.dBeforeT)
        // egostate
        case "depth_distances": return .opt(f.depthDistances)
        case "ego_hist_t0": return .opt(s.egoHistT0)
        case "ego_motion": return .opt(f.egoMotion)
        case "ego_settled": return .opt(f.egoSettled)
        case "ego_speed": return .opt(f.egoSpeed)
        case "ego_win": return .opt(f.egoWin)
        case "held_speed": return .opt(s.heldSpeed)
        case "held_t": return .double(s.heldT)
        case "turned": return .opt(f.turned)
        // depthscale_report
        case "depth_scale_out": return .opt(f.depthScaleOut)
        // worldmap_step
        case "corridor_out": return f.corridorOut.map(Canon.json) ?? .null
        case "frame_in": return f.frameIn.map(Canon.json) ?? .null
        case "g": return f.g.map(item) ?? .null
        case "seen_now": return f.seenNow.map { ids in .list(ids.sorted { String($0) < String($1) }.map { .int($0) }) } ?? .null
        // S3: tracking_coast
        case "hold_pose": return f.holdPose.map { .list([.double($0.0), .double($0.1), .double($0.2)]) } ?? .null
        case "real": return f.real.map { r in .dict(r.items.map { (String($0.key), item($0.value)) }) } ?? .null
        // S3: motion_roles ... tracking_confirm
        case "along": return .opt(f.along)
        case "base": return .opt(f.base)
        case "c_rate": return .opt(f.cRate)
        case "span": return f.span.map { .list([.double($0.0), .double($0.1)]) } ?? .null
        case "tau": return .opt(f.tau)
        case "valid": return f.valid.map { .i64($0) } ?? .null
        case "weak_lost": return .opt(f.weakLost)
        case "df": return .opt(f.df)
        case "df_t": return .opt(f.dfT)
        case "seen_tracks": return f.seenTracks.map { ids in .list(ids.sorted { String($0) < String($1) }.map { .int($0) }) } ?? .null
        case "wt_course": return s.wtCourse.map(Canon.json) ?? .null
        case "wt_rows": return s.wtRows.map(Canon.json) ?? .null
        // S5: worldtracks
        case "wt_out": return f.wtOut.map { .list($0.map(Canon.json)) } ?? .null
        // S5 / S6: egostate_pathchange, speech, sounds_beeps, output_frame
        case "path_change": return .opt(f.pathChange)
        // (the dumper writes a `_DepthScale` it cannot serialise as null; Swift has none in those runs either)
        case "dscale": return s.dscale == nil ? .null : .string("DepthScale")
        case "gait_check": return s.gaitCheck == nil ? .null : .string("DepthScale")
        case "surface_known": return .opt(f.surfaceKnown)
        case "w_now": return doubles(f.wNow)
        case "blk": return f.blk.map(Canon.json) ?? .null
        case "blk_early": return .opt(f.blkEarly)
        case "blk_kind": return .opt(s.blkKind)
        case "blk_last_t": return .double(s.blkLastT)
        case "blk_open": return .bool(s.blkOpen)
        case "blk_pos": return s.blkPos.map { .list([.double($0.0), .double($0.1)]) } ?? .null
        case "blk_run": return .int(s.blkRun)
        case "blk_seen_t": return .double(s.blkSeenT)
        case "blk_start_t": return .double(s.blkStartT)
        case "bx": return .opt(f.bx)
        case "by": return .opt(f.by)
        case "th_": return .opt(f.thArg)
        case "txt": return .opt(f.txt)
        case "speech": return f.speech.map { Canon.json($0.json) } ?? .null
        case "beep_run": return .int(s.beepRun)
        case "beep_t0": return .opt(s.beepT0)
        case "beeping": return f.beeping.map { .list($0.map(item)) } ?? .null
        case "near_soft": return f.nearSoft.map { .list($0.map(item)) } ?? .null
        case "speed_known": return .opt(f.speedKnown)
        default: return nil
        }
    }
}
