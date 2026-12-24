//
//  Stages.swift
//  HackEye
//
//  engine/pipeline/stages.py: `Stage`, `setup` (everything before the frame loop), the stage functions and `STAGES`
//  in the Lab's execution order. The registry (names, reads, writes, config sections) is generated from the Python
//  `STAGES`. HKA26.2 X3 ports the setup the scene stages need and the S2 stages (`surface_region`, `surface_horizon`,
//  `egosignals_lookup`, `surface_crosswalk`); the other stages are no-ops until their step (S3 X4 ... S6 X7).
//

import Foundation

// py: engine/pipeline/stages.py:Stage
public nonisolated struct Stage: Sendable {
    public let name: String
    public let reads: [String]
    public let writes: [String]
    public let configSection: String?
    public let fn: @Sendable (RunState, FrameState) -> Void
}

public nonisolated enum Stages {

    // py: engine/pipeline/stages.py:STAGES
    public static let all: [Stage] = [
        Stage(name: "surface_region",
              reads: ["adopted", "config", "grid", "group", "ids", "keyframe", "lane_half", "policy", "prev_group", "region", "smap", "surface", "t"],
              writes: ["adopted", "group", "prev_group", "prev_left", "prev_right", "region"],
              configSection: "surfaces", fn: Stages.surfaceRegion),
        Stage(name: "surface_horizon",
              reads: ["config", "first_t", "geo_cfg", "h_state", "horizon", "keyframe", "last_estimate_t", "prev_left", "prev_right", "raw", "raws", "region", "settings", "step", "t", "target", "warm", "win_bounds"],
              writes: ["first_t", "h_state", "horizon", "last_estimate_t", "prev_left", "prev_right", "raw", "step", "target", "warm"],
              configSection: "geometry", fn: Stages.surfaceHorizon),
        Stage(name: "egosignals_lookup",
              reads: ["_roll", "cad", "cadence", "ego_cfg", "ego_sens", "flow_hcum", "fused", "g_now", "gd_geo", "gd_on", "gps_scale", "h_state", "hcum", "hz_off", "hz_source", "i", "item_lens", "j", "lens", "mobile", "mser", "mt", "pitch_now", "roll_on", "roll_now", "sser", "stat", "stationary", "step_len0", "t", "walk_cadence", "walk_label", "walk_on", "walk_psi", "walk_src", "walk_valid", "walk_yaw"],
              writes: ["_roll", "cad", "cadence", "ego_pose", "ego_sens", "flow_heading", "g_now", "ground_visible", "hcum", "heading", "horizon", "j", "mt", "pitch_now", "roll_now", "stat", "stationary", "step_len", "walk_cadence", "walk_src", "walk_yaw"],
              configSection: "ego", fn: Stages.egosignalsLookup),
        Stage(name: "surface_crosswalk",
              reads: ["config", "crosswalk", "cw_change", "cw_class", "cw_marks", "grid", "keyframe", "stationary", "t"],
              writes: ["cw_change"],
              configSection: "surfaces", fn: Stages.surfaceCrosswalk),
        Stage(name: "detection",
              reads: ["_roll", "a_cells", "a_hz", "a_raw", "anchor", "anchor_horizon", "anchor_rows", "config", "depth_maps", "depth_rays", "depth_rows_frac", "depth_t", "dist_cfg", "dmap", "dt", "f", "geo", "geo_cfg", "gh", "grid", "gw", "horizon", "ids", "items", "j", "k", "k_lens", "keyframe", "lane_half", "lat_off", "lens", "lens_all", "lid_scale", "lidar", "mobile", "obj_factor", "obj_lut", "plane", "projection", "region", "relative", "roles", "roll_on", "scale", "settings", "t", "tilt", "walk_yaw"],
              writes: ["a_cells", "a_hz", "a_raw", "dmap", "geo", "items", "j", "k", "lid_scale"],
              configSection: "geometry", fn: Stages.detection),
        Stage(name: "tracking",
              reads: ["a_c", "a_t", "anchor", "d_s", "f", "flow_heading", "geo", "gh", "horizon", "hz_abs", "items", "k", "keyframe", "lat_off", "lid_scale", "matches", "min_span", "mobile", "mover", "next_id", "next_lane_part_id", "pan_deg_per_frac", "pan_shift", "people_classes", "prev_heading", "raw_closing", "relative", "settings", "t", "tid", "tr", "tracks", "trk", "warm"],
              writes: ["a_c", "a_t", "d_s", "last_hard_pan_t", "matches", "min_span", "next_id", "next_lane_part_id", "pan_shift", "prev_heading", "raw_closing", "tid", "tr", "tracks"],
              configSection: "tracking", fn: Stages.tracking),
        Stage(name: "depthscale",
              reads: ["a_now", "anchor", "c_source", "corrector", "d_use", "dc_rep", "dmap", "ds", "dscale", "dt", "gait_check", "gcheck", "gd_cfg", "gd_geo", "gd_on", "gh", "grid", "horizon", "hsig", "item_lens", "items", "keyframe", "lat_off", "level", "level_prior", "lid_scale", "nl_curve", "far_curve", "far_reach", "obj_mode", "plane", "prior_c", "r", "raw_c", "region", "relative", "sc_total", "scale", "sig_rows", "smap", "source", "step_len", "tilt_features", "surf_lut", "t", "tr", "tracks", "trk", "walk_cadence", "walls", "wit", "y_l"],
              writes: ["a_now", "c_source", "d_use", "dc_rep", "depth_scale_source", "ds", "level", "prior_c", "r", "raw_c", "sc_total", "sig_rows", "tr", "walls", "wit", "y_l"],
              configSection: "distance", fn: Stages.depthscale),
        Stage(name: "tracking_jump",
              reads: ["d_before", "d_before_t", "items", "jump_cfg", "keyframe", "reset_classes", "t", "tr", "tracks"],
              writes: ["d_before", "d_before_t", "tr"],
              configSection: "distance", fn: Stages.trackingJump),
        Stage(name: "egostate",
              reads: ["a_now", "cadence", "config", "depth_distances", "depth_maps", "dt", "ego", "ego_cfg", "ego_hist", "ego_hist_t0", "ego_speed", "ego_win", "fused", "heading", "held_speed", "held_t", "i", "items", "keyframe", "last_hard_pan_t", "mover", "relative", "roles", "scale", "source", "stationary", "step_len", "t", "walk_cadence"],
              writes: ["depth_distances", "ego_hist_t0", "ego_motion", "ego_settled", "ego_speed", "ego_win", "held_speed", "held_t", "turned"],
              configSection: "ego", fn: Stages.egostate),
        Stage(name: "keyframe_propagate",
              reads: ["keyframe", "kf_every"],
              writes: ["items"],
              configSection: "perception", fn: Stages.keyframePropagate),
        Stage(name: "depthscale_report",
              reads: ["a_now", "anchor", "depth_maps", "depth_scale_out", "ds", "level", "plane", "relative", "settings"],
              writes: ["depth_scale_out"],
              configSection: nil, fn: Stages.depthscaleReport),
        Stage(name: "worldmap_step",
              reads: ["anchor", "dc_rep", "depth_scale_out", "dmap", "ego_motion", "ego_sens", "ego_speed", "frame_in", "g", "grid", "heading", "horizon", "i", "items", "keyframe", "lid_scale", "map_mode", "map_ms", "mobile", "plane", "scale", "seen_now", "smap", "src_cfg", "src_counts", "stationary", "step_len", "t", "tracks", "walk_on", "walk_yaw", "wtracks"],
              writes: ["corridor_out", "frame_in", "g", "seen_now"],
              configSection: "source", fn: Stages.worldmapStep),
        Stage(name: "keyframe_hold",
              reads: ["keyframe", "kf_every"],
              writes: [],
              configSection: "perception", fn: Stages.keyframeHold),
        Stage(name: "tracking_coast",
              reads: ["coast", "dt", "ground_visible", "hold", "hold_pose", "items", "keyframe", "lane_half", "map_mode", "policy", "real", "smap", "src_cfg", "stationary", "step_len", "t", "tracks", "walk_cadence", "walk_yaw", "world", "wtracks"],
              writes: ["hold_pose", "real"],
              configSection: "coast", fn: Stages.trackingCoast),
        Stage(name: "motion_roles",
              reads: ["along", "base", "c_rate", "decision", "ego", "ego_motion", "ego_settled", "ego_speed", "gait_check", "gh", "heading", "items", "keyframe", "labels", "lane_half", "lens", "lid_scale", "mobile", "mover", "parked_labels", "pb_on", "plane", "policy", "projection", "region", "roles", "settings", "smap", "source", "span", "src_cfg", "stationary", "step_len", "t", "tau", "thin_pole", "tr", "tracks", "tree_cfg_run", "trk", "under_min_w", "under_rows", "valid", "weak_lost", "wt_course", "wt_rows"],
              writes: ["along", "base", "c_rate", "span", "tau", "tr", "valid", "weak_lost"],
              configSection: "roles", fn: Stages.motionRoles),
        Stage(name: "tracking_jump_final",
              reads: ["df", "df_t", "items", "jump_cfg", "stable_s", "t", "tr", "tracks"],
              writes: ["df", "df_t", "tr"],
              configSection: "distance", fn: Stages.trackingJumpFinal),
        Stage(name: "speech_passing",
              reads: ["items", "pass_cfg", "stationary"],
              writes: [],
              configSection: "beeps", fn: Stages.speechPassing),
        Stage(name: "tracking_confirm",
              reads: ["coast", "ground_visible", "hold", "items", "keyframe", "lens", "policy", "seen_tracks", "side_on", "t", "tr", "tracks", "world"],
              writes: ["seen_tracks", "tr"],
              configSection: nil, fn: Stages.trackingConfirm),
        Stage(name: "worldmap_keeps",
              reads: ["items", "policy", "smap", "stationary", "t", "tr", "tracks"],
              writes: ["tr"],
              configSection: nil, fn: Stages.worldmapKeeps),
        Stage(name: "tracking_unseen",
              reads: ["seen_tracks", "surface", "t", "tracks", "under_gone_s"],
              writes: [],
              configSection: "surfaces", fn: Stages.trackingUnseen),
        Stage(name: "memory",
              reads: ["dt", "ego_speed", "fused", "heading", "items", "one_pose", "smap", "stationary", "step_len", "t", "tracks", "walk_cadence", "world"],
              writes: [],
              configSection: "memory", fn: Stages.memory),
        Stage(name: "worldtracks",
              reads: ["_t_wt", "decision", "f", "gh", "horizon", "items", "k", "keyframe", "map_mode", "policy", "roles", "settings", "smap", "t", "world", "wt_out", "wtracks"],
              writes: ["_t_wt", "wt_course", "wt_out", "wt_rows"],
              configSection: "worldTracks", fn: Stages.worldtracks),
        Stage(name: "egostate_pathchange",
              reads: ["adopted", "anchor", "config", "dist_cfg", "dscale", "ego_cfg", "items", "path_change", "plane", "policy", "recalibrate", "t", "turned"],
              writes: ["dscale", "gait_check", "path_change"],
              configSection: "pathChange", fn: Stages.egostatePathchange),
        Stage(name: "speech",
              reads: ["blk", "blk_cfg", "blk_early", "blk_kind", "blk_last_t", "blk_open", "blk_pos", "blk_run", "blk_seen_t", "blk_start_t", "bx", "by", "config", "dt", "ego_cfg", "ego_speed", "events", "first_t", "items", "meas_hist", "meas_win", "policy", "smap", "speech", "stationary", "step_len", "surface", "surface_known", "t", "th_", "tracks", "txt", "w_now", "wfollow", "world", "wtracks"],
              writes: ["blk", "blk_early", "blk_kind", "blk_last_t", "blk_open", "blk_pos", "blk_run", "blk_seen_t", "blk_start_t", "bx", "by", "speech", "surface_known", "th_", "txt", "w_now"],
              configSection: "speech", fn: Stages.speech),
        Stage(name: "sounds_beeps",
              reads: ["beep_run", "beeping", "config", "follow", "follow_cfg", "frame_collision", "frame_proximity", "items", "near_soft", "policy", "roles", "t", "wfollow"],
              writes: ["beep_run", "beeping", "near_soft"],
              configSection: "tones", fn: Stages.soundsBeeps),
        Stage(name: "output_frame",
              reads: ["a_now", "anchor", "anchor_mode", "c_source", "cadence", "corridor_out", "dc_rep", "depth_maps", "depth_scale_out", "depth_scale_source", "ds", "ego_pose", "ego_sens", "ego_speed", "frames_out", "full_all", "gait_check", "geo", "geo_cfg", "gh", "ground_visible", "gw", "heading", "horizon", "hz_abs", "i", "items", "keyframe", "kf_every", "lane_half", "mobile", "path_change", "plane", "raw", "region", "relative", "roles", "scale", "smap", "speed_known", "stationary", "step_len", "t", "walk_on", "walk_src", "walk_yaw", "wt_out"],
              writes: ["speed_known"],
              configSection: nil, fn: Stages.outputFrame),
    ]

    // MARK: - setup

    /// The setup block of `run_collision` (everything before the frame loop).
    // py: engine/pipeline/stages.py:setup
    public static func setup(_ inp: PipelineInputs) -> RunState {
        let s = RunState(settings: inp.settings)
        s.grids = inp.grids
        s.times = inp.times
        s.classNames = inp.classNames
        s.config = inp.config
        s.motion = inp.motion
        s.depth = inp.depth
        s.window = inp.window
        s.sounds = inp.sounds
        s.worldmapConfig = inp.worldmapConfig
        s.sensors = inp.sensors
        s.lidarProvided = inp.lidarProvided
        s.lidarIn = inp.lidarProvided ? inp.lidar : nil
        s.n = inp.grids.count
        s.gh = inp.grids.first?.height ?? 0
        s.gw = inp.grids.first?.width ?? 0
        s.ids = resolveClassIds(s.config, s.classNames)
        // a calibrated lens (source K, pinhole) scaled to the grid; never on a fisheye run
        s.kLens = s.settings.lens
        if s.kLens != nil, s.settings.projection == "fisheye" { s.kLens = nil }
        if let k = s.kLens { s.kLens = lensFor(k, hfovDeg: s.settings.hfovDeg, projection: "rectilinear", w: s.gw, h: s.gh) }
        s.f = Geom.focalPx(Double(s.gw), s.settings.hfovDeg, s.kLens)
        let proj = s.settings.projection
        let egoSensors = s.config["ego"]["sensors"].isNull ? true : s.config["ego"]["sensors"].truthy
        let mob0 = s.sensors != nil && egoSensors && Egosignals.isMobile(s.sensors) && proj != "fisheye"
        let lidMode = s.config.section("depth").section("lidar")["mode"].string ?? "auto"
        let cnl = s.config.section("calibration").section("noLidar")
        s.settings = mobileHeightPrior(s.settings, mobile: mob0, lidarActive: s.lidarProvided && lidMode != "off",
                                       scale: cnl["heightScale"].double ?? 1.0, offsetM: cnl["heightOffsetM"].double ?? 0.0)
        let cellsMode = s.config.section("cells")["mode"]
        s.cellScale = Cells.scaleFor(
            s.kLens ?? (mob0 ? Lens.fromHfov(s.settings.hfovDeg, projection: "rectilinear", w: Double(s.gw), h: Double(s.gh)) : nil),
            mode: cellsMode.isNull ? .string("mobile") : cellsMode, mobile: mob0)
        (s.config, s.cellKeys) = Cells.convertedConfig(s.config, s.cellScale)
        s.geoCfg = s.config["geometry"]
        s.roles = s.config["roles"]
        s.trk = s.config["tracking"]
        s.laneHalf = s.geoCfg["laneHalfWidthM"].double ?? 0.6
        s.labels = s.config["spokenLabels"]
        s.parkedLabels = s.config["parkedLabels"]
        s.defaultStep = s.geoCfg["defaultStepLengthM"].double ?? 0.7
        s.latOff = GroundGeom.walkingAxisOffsetM(s.settings)
        s.egoCfg = s.config["ego"]
        s.stepLen = s.settings.stepLengthM ?? s.egoCfg["priorStepLengthM"].double ?? s.defaultStep
        s.stepLen0 = s.stepLen
        s.slCfg = s.egoCfg.section("stepLength")
        s.stepSource = s.settings.stepLengthUser ? "user" : "prior"
        s.stepWindowsS = 0.0
        s.stepInfo = nil
        s.gpsCfg = s.egoCfg.section("gps")
        if s.sensors != nil, egoSensors, s.gpsCfg["enabled"].bool ?? true, s.gpsCfg["speedScale"].bool ?? false {
            s.gpsScale = GpsSpeedScale(s.gpsCfg)
        }
        s.distCfg = s.config["distance"]
        // anchor horizon: "estimated" (the frame's smoothed horizon), "fixed" (the mount preset's) or a row fraction
        let ah = s.distCfg["anchorHorizon"]
        s.anchorHorizon = ah.string == "fixed" ? s.settings.horizonDefault : ah.double
        s.depthRowsFrac = s.distCfg["depthLowestRowsFrac"].double ?? 0.25
        s.source = s.settings.distanceSource
        s.projection = s.settings.projection
        s.depthRays = (s.distCfg["depthRayModel"].string ?? "lens") == "pinhole" ? "rectilinear" : s.projection
        s.lens = s.kLens ?? Lens.fromHfov(s.settings.hfovDeg, projection: s.projection == "fisheye" ? "fisheye" : "rectilinear",
                                         w: Double(s.gw), h: Double(s.gh))
        if let d = s.depth {
            var mode = d.anchor ?? (d.units == "relative" ? "per-frame" : "none")
            // v26.5.21 (hkm): plane + LiDAR when a LiDAR is read, else the plain metric map
            let lidRead = mob0 && s.lidarProvided && lidMode != "off"
            if mode == "plane-lidar" { mode = lidRead ? "plane" : "none" }  // py: engine/depthscale/nolidar.py:resolve_anchor
            if !["per-frame", "initial", "plane", "none"].contains(mode) { mode = "none" }
            s.anchorMode = mode
        }
        s.relative = ["per-frame", "initial", "plane"].contains(s.anchorMode ?? "")
        s.plane = s.anchorMode == "plane"
        s.dscale = s.relative ? DepthScale(s.egoCfg, s.distCfg) : nil
        s.gaitCheck = s.plane ? DepthScale(s.egoCfg, s.distCfg) : nil
        // anchors "initial" / "per-frame" (InitialAnchor / DepthAnchor) are never set up by the frozen config
        precondition(!s.relative || s.plane, "depth anchor \(s.anchorMode ?? "") is not ported (plane / none only)")
        s.anchor = s.plane ? PlaneAnchor(s.distCfg, cameraHeightM: s.settings.cameraHeightM) : nil
        let lm = s.distCfg["depthLevelMode"]
        s.levelMode = lm.truthy ? (lm.string ?? "continuous")
            : (s.distCfg.section("levelModeByAnchor")[s.anchorMode ?? ""].string ?? (s.anchorMode == "initial" ? "freeze" : "continuous"))
        s.levelPrior = .string("ground")
        if s.anchorMode == "initial" {
            s.levelPrior = !s.settings.depthLevelPrior.isNull ? s.settings.depthLevelPrior
                : (s.distCfg["depthLevelPrior"].isNull ? .string("ground") : s.distCfg["depthLevelPrior"])
        }
        s.dscale?.freeze = s.levelMode == "freeze"
        s.recalibrate = ["initial", "plane"].contains(s.anchorMode ?? "") && (s.distCfg["recalibrateOnPathChange"].bool ?? false)
        s.anchorRows = s.trk["motionMinRowsBelowHorizon"].double ?? 0
        s.gdCfg = Distfuse.settings(s.distCfg)
        s.itemLensMode = s.distCfg["itemLens"].string ?? "depth"
        s.lensAll = s.itemLensMode == "all" && s.source == "depth"
        if s.projection == "fisheye", ["depth", "all"].contains(s.itemLensMode) {
            s.itemLens = Geometry(gh: s.gh, gw: s.gw, hfovDeg: s.settings.hfovDeg, projection: s.projection,
                                  camH: s.settings.cameraHeightM, lens: s.lens)
        }
        s.objMode = Distfuse.resolvedMode(s.settings.objectDistance, s.settings.useHorizon)
        s.gdOn = s.source == "depth" && s.depth != nil && s.objMode != "depth"
        // the ground + depth fusion (Corrector, HorizonSigma: `distance.objectDistance` other than "depth") is off in
        // the frozen config and not ported
        precondition(!s.gdOn, "distance.objectDistance \(s.objMode) (ground + depth fusion) is not ported")
        if let d = s.depth, !d.t.isEmpty {
            s.depthT = d.t
            s.depthMaps = d.maps
        }
        s.winBounds = (0.0, 1.0)
        if let w = s.window { s.winBounds = (Double(w.c0) / Double(s.gw), Double(w.c0 + w.cols) / Double(s.gw)) }
        // the flow heading is the lens bearing of the image shift (a K lens); the hfov-only lens keeps dx * hfov
        s.flowLens = s.cellScale.on ? s.kLens : nil
        // calibration.noImu: a phone whose sensors have no gyro / accelerometer arrays
        let cni = s.config.section("calibration").section("noImu")
        s.noImu = s.sensors != nil && egoSensors && Egosignals.isMobile(s.sensors) && s.projection != "fisheye"
            && !((s.sensors?.has("gyro") ?? false) && (s.sensors?.has("accl") ?? false))
        var egoM = s.egoCfg
        var cniSt = JSONObject()
        for (k, v) in cni.section("stationary").items ?? [] where !v.isNull { cniSt[k] = v }
        if s.noImu, !cniSt.keys.isEmpty {
            egoM["stationary"] = s.egoCfg.section("stationary").merged(.object(cniSt))
        }
        if s.noImu, !cni["horizonEma"].isNull || !cni["horizonMaxStep"].isNull {
            for k in ["horizonEma", "horizonMaxStep"] where !cni[k].isNull { s.geoCfg[k] = cni[k] }
        }
        s.mser = Egosignals.motionSeries(s.motion, hfovDeg: s.settings.hfovDeg, egoCfg: egoM, lens: s.flowLens)
        if s.noImu, var m = s.mser,
           (cni["flowHeadingGain"].double ?? 1.0) != 1.0 || (cni["flowHeadingTauS"].double ?? 0.0) > 0.0 {
            m.hcum = Egosignals.flowHeadingFilter(m.mt, m.hcum, cni)
            s.mser = m
        }
        // degrees of flow heading per image width of shift
        s.panDegPerFrac = s.flowLens.map { degrees($0.w / $0.fx) } ?? s.settings.hfovDeg
        s.flowHcum = s.mser?.hcum
        s.sser = egoSensors && s.sensors != nil
            ? Egosignals.sensorSeries(s.sensors, s.mser, s.times, s.egoCfg, hfovDeg: s.settings.hfovDeg) : nil
        s.headingSource = "flow"
        s.cadenceSource = "image"
        s.stationarySource = "image"
        if var ss = s.sser {
            s.mtS = ss.mt
            s.cSrc = s.egoCfg["cadenceSource"].string ?? "auto"
            s.stSrc = s.egoCfg["stationarySource"].string ?? "auto"
            s.hSrc = s.egoCfg["headingSource"].string ?? "auto"
            s.flowStat = s.mser?.stat
            let useImuCad = ["auto", "imu"].contains(s.cSrc) || s.mser == nil
            s.cadS = useImuCad ? ss.cad : s.mser?.cad
            s.cadenceSource = useImuCad ? "imu" : "image"
            if s.flowStat == nil || s.stSrc == "imu" {
                (s.statS, s.stationarySource) = (ss.statImu, "imu")
            } else if s.stSrc == "image" {
                s.statS = s.flowStat
            } else if s.stSrc == "both" {
                s.statS = zip(s.flowStat!, ss.statImu).map { $0 && $1 }
                s.stationarySource = "both"
            } else if s.stSrc == "either" {
                s.statS = zip(s.flowStat!, ss.statImu).map { $0 || $1 }
                s.stationarySource = "either"
            } else {
                let (st, name) = Egosignals.autoStationary(s.flowStat, ss.statImu)
                (s.statS, s.stationarySource) = (st, name)
            }
            Egosignals.sensorHeading(&ss, s.statS, s.egoCfg)
            let hAuto = ["auto", "imu", "gyro", "device"].contains(s.hSrc)
            if hAuto, ss.headingDev != nil, Egosignals.headingDevice(s.hSrc, s.egoCfg) {
                s.useGps = false
                (s.hcumS, s.headingSource) = (ss.headingDev, "device")
            } else if hAuto {
                let g = s.egoCfg.section("gps")
                s.useGps = s.hSrc != "gyro" && (g["course"].bool ?? true) && (g["enabled"].bool ?? true)
                    && (!Egosignals.isMobile(s.sensors) || (g["mobileCourse"].bool ?? false))
                s.hcumS = s.useGps ? ss.headingGps : ss.headingImu
                s.headingSource = s.useGps && (ss.gpsUpdates ?? 0) > 0 ? "imu+gps" : "imu"
            } else {
                s.hcumS = s.flowHcum ?? ss.headingImu
            }
            s.sser = ss
            s.mser = MotionSeries(mt: s.mtS!, cad: s.cadS!, hcum: s.hcumS!, stat: s.statS)
            // the step length from the GPS (median of GPS speed / step cadence); a typed one wins
            if (s.slCfg["source"].string ?? "auto") == "auto", !s.settings.stepLengthUser {
                s.gst = Imu.gpsStepLength(ss.s, mt: s.mtS!, cadence: s.cadS!, stationary: s.statS,
                                          s.egoCfg.section("gps").merged(s.slCfg))
                if let g = s.gst {
                    s.stepLen = g.stepM
                    s.stepLen0 = g.stepM
                    s.gpsScale = nil  // the slow GPS speed scale would count the same correction twice
                    (s.stepSource, s.stepWindowsS) = ("gps", pyRound(g.windowsS, 1))
                    s.stepInfo = g
                }
            }
        }
        // calibration.noImu.gpsStep: a phone without IMU arrays but with a GPS: the step length from the image cadence
        if s.noImu, s.sser == nil, let m = s.mser, cni["gpsStep"].bool ?? false, let sens = s.sensors, egoSensors,
           Egosignals.isMobile(sens), s.projection != "fisheye", (s.slCfg["source"].string ?? "auto") == "auto",
           !s.settings.stepLengthUser,
           let g = Imu.gpsStepLength(sens, mt: m.mt, cadence: m.cad, stationary: m.stat, s.egoCfg.section("gps").merged(s.slCfg)) {
            s.gst = g
            s.stepLen = g.stepM
            s.stepLen0 = g.stepM
            s.gpsScale = nil
            (s.stepSource, s.stepWindowsS) = ("gps", pyRound(g.windowsS, 1))
            s.stepInfo = g
        }
        // calibration.noGps (a phone without a GPS): both keys are null in the frozen config, so the prior stands.
        // engine.gait.nogps is ported with S4 if they are ever set.
        precondition(s.config.section("calibration").section("noGps")["stepRatio"].isNull
                     && s.config.section("calibration").section("noGps")["cadenceSlope"].isNull,
                     "calibration.noGps keys set: engine.gait.nogps is not ported yet")
        // the walking frame
        s.walkOn = false
        s.mobile = s.sensors != nil && egoSensors && Egosignals.isMobile(s.sensors) && s.projection != "fisheye"
        let hzc = s.config.section("horizon")
        s.hzAbs = s.sser != nil && s.mobile && s.lens.model == .pinhole && (hzc["mobileSource"].string ?? "absolute") == "absolute"
        s.tilt = s.mobile && s.lens.model == .pinhole && s.source == "depth" && (hzc["mobileTilt"].bool ?? true)
        s.tiltFeatures = s.tilt && (s.config.section("distance")["mobileFeatureGround"].bool ?? true)
        s.rollOn = s.sser != nil && ((s.egoCfg["rollCorrect"].bool ?? false) || (s.mobile && (s.egoCfg["mobileRollCorrect"].bool ?? false)))
        s.walkPsi = nil
        s.walkValid = nil
        // the LiDAR depth (a mobile rig): the scale anchor, the near fusion, the ground-plane height
        s.lidar = nil
        s.objFactor = nil
        s.lidCfg = s.config.section("depth").section("lidar")
        let kinds = WorldmapKinds.classKinds(s.worldmapConfig, s.classNames)
        if s.lidarIn != nil, s.mobile, s.relative, s.depthMaps != nil, let d = s.depth, (s.lidCfg["mode"].string ?? "auto") != "off" {
            s.lidar = LidarDepth(s.lidCfg, lens: s.lens, dh: d.height, dw: d.width, gh: s.gh, gw: s.gw,
                                 staticLut: kinds.map { $0 == WorldmapKinds.surface || $0 == WorldmapKinds.object })
        }
        let mob = s.config.section("depth").section("mobile")
        let of = s.lidar == nil ? (mob["objectFactorNoLidar"].double ?? mob["objectFactor"].double ?? 1.0)
            : (mob["objectFactor"].double ?? 1.0)
        precondition(!(s.mobile && s.plane && of != 1.0 && s.depthMaps != nil),
                     "depth.mobile.objectFactor != 1 (object_correct) is not ported")
        s.nlCurve = s.mobile && s.lidar == nil && s.depthMaps != nil ? NoLidar.parseCurve(mob.section("noLidar")["curve"]) : nil
        s.farCurve = nil
        s.farReach = 0.0
        if let l = s.lidar {
            s.farCurve = NoLidar.parseCurve(mob.section("lidar")["farCurve"])
            s.farReach = l.nearM + l.blendM
        }
        let sm = cnl["stepMargin"].double ?? 0.0
        if s.mobile, s.lidar == nil, sm > 0.0 {
            s.roles = widenRoles(s.roles, sm)
        }
        // the ground-contact cross-check of a depth distance beyond the LiDAR's reach
        s.gcheck = nil
        var gc = s.config.section("distance").section("groundCheck")
        if s.lidar != nil, case .object(var o) = gc { _ = o.removeValue(forKey: "noLidar"); gc = .object(o) }
        if s.mobile, s.source == "depth", s.depthMaps != nil, gc["enabled"].bool ?? false {
            s.gcheck = GroundCheck(gc, gh: s.gh, surfLut: kinds.map { $0 == WorldmapKinds.surface })
        }
        let pt = s.config.section("distance").section("planeTrack")
        precondition(!(s.mobile && s.plane && s.lidar == nil && s.depthMaps != nil && (pt["enabled"].bool ?? false)),
                     "distance.planeTrack (a plane anchor without LiDAR) is not ported")
        let wf = s.egoCfg["walkingFrame"].string ?? "camera"
        precondition(["auto", "camera", "foe", "gps"].contains(wf), "ego.walkingFrame must be auto, camera, foe or gps")
        let wfKind = s.mobile && s.sser != nil
            ? (wf == "auto" ? ((s.egoCfg.section("foe")["auto"].bool ?? false) ? "foe" : "gps") : wf)
            : "camera"
        s.walkLabel = "gps"
        if wfKind == "foe", let ss = s.sser {
            s.walkOn = true
            s.walkLabel = "foe"
            let r = Egosignals.walkingYawFoe(s.mtS!, s.motion?.foe, s.lens, ss.headingImu, ss.statImu, s.egoCfg.section("foe"))
            (s.walkPsi, s.walkValid) = (r.psi, r.valid)
            s.walkInfo = (r.observations, r.estimates, r.medianDeg, r.iqrDeg)
        } else if wfKind == "gps", let ss = s.sser {
            s.walkOn = true
            if let abs = ss.headingDevAbs {
                let r = Imu.walkingYaw(ss.s, s.mtS!, abs, s.egoCfg.section("gps").merged(s.egoCfg.section("walkYaw")))
                (s.walkPsi, s.walkValid) = (r.psi, r.valid)
                s.walkInfo = (r.observations, r.estimates, r.medianDeg, r.iqrDeg)
            } else {
                s.walkPsi = [Double](repeating: 0, count: s.mtS!.count)
                s.walkValid = [Bool](repeating: false, count: s.mtS!.count)
                s.walkInfo = (0, 0, 0, 0)
            }
        }
        s.poseSource = s.egoCfg["poseSource"].string ?? "legacy"
        precondition(s.poseSource == "legacy", "ego.poseSource fused is not ported (the frozen config is legacy)")
        s.ego = Ego()
        s.surface = SurfaceTracker(s.config["surfaces"])
        s.crosswalk = CrosswalkTracker(s.config["crosswalk"])
        s.cwName = s.config["crosswalk"]["class"].string ?? "crosswalk"
        s.cwClass = s.classNames.firstIndex(of: s.cwName)
        s.cwMarks = []
        s.scale = GaitScale(s.egoCfg, priorStepM: s.stepLen)
        // v26.2.1: the online world map the static rules read (roles.staticSource "map")
        s.smap = nil
        if (s.roles["staticSource"].string ?? "image") == "map" && s.n > 0 {
            s.smap = StaticMap(present: Array(0..<min(s.classNames.count, 256)), classNames: s.classNames, config: s.config,
                               hfovDeg: s.settings.hfovDeg, cameraHeightM: s.settings.cameraHeightM,
                               useHorizon: s.settings.useHorizon, kLens: s.kLens, latOff: s.latOff,
                               projection: s.projection, source: s.source, laneHalf: s.laneHalf, stepLen: s.stepLen,
                               objMode: s.objMode, wcfg: s.worldmapConfig, tilt: s.tilt, gh: s.gh, gw: s.gw)
        }
        s.mapMs = []
        s.srcCfg = s.config.section("source")  // v26.2.11: where the items' positions come from
        s.mapMode = (s.srcCfg["mode"].string ?? "image") == "map" && s.smap != nil
        s.srcCounts = ["map": 0, "track": 0, "image": 0]
        // S5 / S6 (X6, X7): policy (speech), world memory, holds, coast, world tracks, decision, static map, beeps,
        // blocked ... are set up by their steps.
        s.mover = OwnMotion(s.config.section("motion"))  // the own velocity of the movers
        s.mover.setRig(s.mobile)
        s.jumpCfg = s.config.section("distance").section("jump")
        s.resetClasses = Set(s.jumpCfg["resetClasses"].strings ?? ["vehicle", "rider"])
        s.tracks = OrderedMap()
        s.nextId = 1
        s.nextLanePartId = CoreTypes.lanePartIdBase  // lane parts have their own id range
        s.prevGroup = nil
        s.prevLeft = nil
        s.prevRight = nil
        s.horizon = s.settings.horizonDefault
        s.hState = s.horizon  // the image horizon's own state (the gravity horizon never feeds back into it)
        s.hzCfg = s.config.section("horizon")
        s.hzSource = s.sser != nil ? (s.hzCfg["source"].string ?? "image") : "image"
        if s.hzAbs { s.hzSource = "absolute" }
        if s.hzAbs {
            s.hzOff = HorizonAbsolute(cfg: s.hzCfg, lens: s.lens)
        } else if s.hzSource != "image" {
            var hc = s.hzCfg
            hc["horizonValidRange"] = s.geoCfg["horizonValidRange"]
            s.hzOff = HorizonGravity(cfg: hc, gh: s.gh, gw: s.gw, hfovDeg: s.settings.hfovDeg, projection: s.projection,
                                     lens: s.lens)
        }
        s.raws = []
        s.lastEstimateT = -.infinity
        s.firstT = nil
        s.prevT = s.n > 0 ? s.times[0] : 0.0
        s.peopleClasses = Set(s.config["classes"]["people"].strings ?? [])
        s.lastHardPanT = -.infinity  // the last frame with a hard camera pan
        s.prevHeading = nil
        s.heldSpeed = nil
        s.heldT = -.infinity
        s.egoHist = []
        s.egoHistT0 = nil
        s.kfEvery = Keyframe.every(s.config)
        return s
    }

    /// A copy of `roles` whose warning reach keys are x (1 + margin) (the no-LiDAR distance uncertainty).
    // py: engine/pipeline/stages.py:widen_roles
    public static func widenRoles(_ roles: JSONValue, _ margin: Double) -> JSONValue {
        var out = roles
        for k in ["dangerSteps", "movingDangerSteps", "approachDangerSteps", "proximitySteps"] {
            if let v = roles[k].double { out[k] = .number(pyRepr(v * (1.0 + margin))) }
        }
        return out
    }

    // MARK: - S2 scene

    /// The traffic-inferred surface where the image seed vote is unsure (phone, `worldmap.traffic`): needs the online
    /// map of the previous frame (S5, X6). Without it the region stands (the corpus never changes a region here).
    // py: engine/pipeline/stages.py:_traffic_region
    static func trafficRegion(_ s: RunState, _ f: FrameState) -> Region? {
        let mcfg = s.config["surfaces"]["mapSurface"]
        guard mcfg.truthy, s.smap != nil else { return f.region }
        // X6: sm.wm.fusion.tr / sm.classes / sm.wm.last_traffic -> SurfaceRegion.mapSurfaceGroup
        return f.region
    }

    // py: engine/pipeline/stages.py:surface_region
    static func surfaceRegion(_ s: RunState, _ f: FrameState) {
        guard f.keyframe else { return }  // keyframeEvery 1 in the frozen config: every tick is a keyframe
        // 1. walking region (+ debounced surface)
        f.region = SurfaceRegion.walkingRegion(f.grid, s.ids, s.config)
        f.region = trafficRegion(s, f)
        f.group = f.region?.group
        f.adopted = s.surface.update(t: f.t, group: f.group)
        if let a = f.adopted { s.policy.surfaceAdopted(a.old, a.new, s.config["surfaces"], a.announce) }
        if f.group != s.prevGroup {
            s.prevLeft = nil  // smoothing restarts with a new surface
            s.prevRight = nil
        }
        s.prevGroup = f.group
    }

    // py: engine/pipeline/stages.py:surface_horizon
    static func surfaceHorizon(_ s: RunState, _ f: FrameState) {
        guard f.keyframe else { return }
        // 2. horizon, fitted on the raw bounds
        f.raw = f.region.flatMap { SurfaceHorizon.estimateHorizon(left: $0.left, right: $0.right, config: s.config,
                                                                  bounds: s.winBounds) }
        if let r = f.region {
            r.left = SurfaceRegion.smoothBounds(s.prevLeft, r.left)
            s.prevLeft = r.left
            r.right = SurfaceRegion.smoothBounds(s.prevRight, r.right)
            s.prevRight = r.right
        }
        s.firstT = s.firstT ?? f.t
        let warm = f.t - s.firstT! >= EngineSettings.warmupS - 1e-9
        f.warm = warm
        if let raw = f.raw {
            s.raws.append(raw)
            s.lastEstimateT = f.t
        }
        s.horizon = s.hState
        if !warm {
            s.horizon = s.raws.isEmpty ? s.settings.horizonDefault : NP.mean(s.raws)
        } else if f.raw == nil && f.t - s.lastEstimateT <= EngineSettings.horizonHoldS {
            // a brief failed estimate keeps the last good horizon
        } else {
            let target = f.raw ?? s.settings.horizonDefault
            f.target = target
            let step = (s.geoCfg["horizonEma"].double ?? 0.05) * (target - s.horizon)
            f.step = step
            let mx = s.geoCfg["horizonMaxStep"].double ?? 0.004
            s.horizon += max(-mx, min(mx, step))
        }
        s.hState = s.horizon
    }

    /// The camera height the visible-ground distance uses: the LiDAR ground plane's when measured, else the setting.
    // py: engine/pipeline/stages.py:_camera_height_m
    static func cameraHeightM(_ s: RunState) -> Double { s.lidar?.heightM() ?? s.settings.cameraHeightM }

    // py: engine/pipeline/stages.py:egosignals_lookup
    static func egosignalsLookup(_ s: RunState, _ f: FrameState) {
        f.cadence = nil
        f.heading = nil
        f.flowHeading = nil
        f.stationary = false
        f.egoSens = EgoSens()
        f.egoPose = [:]
        f.walkYaw = 0.0
        f.walkSrc = nil
        f.groundVisible = nil
        if let m = s.mser {
            f.mt = m.mt; f.cad = m.cad; f.hcum = m.hcum; f.stat = m.stat
            var j = min(max(NP.searchLeft(m.mt, f.t), 0), m.mt.count - 1)
            if j > 0 && abs(m.mt[j - 1] - f.t) < abs(m.mt[j] - f.t) { j -= 1 }
            f.j = j
            f.cadence = m.cad[j].isNaN ? nil : m.cad[j]
            f.heading = npInterp(f.t, m.mt, m.hcum)
            f.flowHeading = f.heading
            if s.sser != nil, let fh = s.flowHcum { f.flowHeading = npInterp(f.t, m.mt, fh) }  // the image shift
            f.stationary = m.stat?[j] ?? false
            if let ss = s.sser {
                let pitch = npInterp(f.t, m.mt, ss.pitch), roll = npInterp(f.t, m.mt, ss.roll)
                f.pitchNow = pitch
                f.rollNow = roll
                f.egoSens = EgoSens(present: true, pitchDeg: pyRound(pitch, 2), rollDeg: pyRound(roll, 2),
                                    gps: Egosignals.gpsAt(ss.s, f.t, s.egoCfg.section("gps")))
                if s.rollOn { f.egoSens.rollCorrectDeg = pyRound(roll, 2) }  // the roll the ground geometry undoes
                if let hz = s.hzOff {
                    s.horizon = hz.update(t: f.t, pitchDeg: pitch, hImg: s.hState, source: s.hzSource)
                    f.egoSens.horizonImageY = pyRound(s.hState, 4)
                }
                if s.mobile {
                    // the phone's wobble: |d pitch / dt| (deg/s, central difference over +-50 ms)
                    f.egoSens.pitchRateDegS = pyRound(
                        abs(npInterp(f.t + 0.05, m.mt, ss.pitch) - npInterp(f.t - 0.05, m.mt, ss.pitch)) / 0.1, 2)
                    // psi_w at this frame and where the lowest row meets the ground along it
                    if s.walkOn, let valid = s.walkValid, let psi = s.walkPsi {
                        f.walkSrc = valid[j] ? s.walkLabel : "none"
                        f.walkYaw = f.walkSrc != "none" ? psi[j] : 0.0
                    }
                    f.groundVisible = GroundGeom.groundVisibleFromM(s.lens, pitchDeg: pitch, cameraHeightM: cameraHeightM(s),
                                                                    walkYawDeg: f.walkYaw)
                }
            }
        }
        f.walkCadence = f.stationary ? nil : f.cadence  // a standing user's bob is not a gait
        if s.sser != nil, s.rollOn {
            f.roll = radians(f.egoSens.rollCorrectDeg ?? 0.0)
            for g in [s.itemLens, s.gdOn ? s.gdGeo : nil] { g?.roll = f.roll ?? 0 }
        }
        if let gs = s.gpsScale, s.sser != nil {
            f.gNow = f.egoSens.gps
            let g = f.gNow
            s.stepLen = s.stepLen0 * gs.update(t: f.t, gpsSpeed: (g?.good ?? false) ? g?.speedMps : nil,
                                               modelSpeed: f.walkCadence.flatMap { $0 != 0 ? $0 * s.stepLen0 : nil })
        }
    }

    // py: engine/pipeline/stages.py:surface_crosswalk
    static func surfaceCrosswalk(_ s: RunState, _ f: FrameState) {
        guard f.keyframe else { return }
        // stepping onto / off a crosswalk (the crosswalk share under the feet)
        f.cwChange = s.crosswalk.update(t: f.t, fraction: SurfaceTrackers.seedFraction(
            f.grid, s.cwClass, s.config["surfaces"]["seedBox"].doubles ?? [0.4, 0.9, 0.6, 1.0]), stationary: f.stationary)
        if let c = f.cwChange { s.cwMarks.append((f.t, c)) }
    }

    // MARK: - S3 objects / S4 metric depth + ego state

    /// The arguments of `frame_geometry` of this frame (`cone` nil = the fixed lane).
    static func frameGeometry(_ s: RunState, _ f: FrameState, cone: Double?) -> FrameGeo {
        let geo = GroundGeom.frameGeometry(
            gh: s.gh, gw: s.gw, horizon: s.horizon,
            // the tilted ground geometry is exact: the LiDAR plane's camera height, not x the gait scale k
            cameraHeightM: s.tilt ? cameraHeightM(s) : s.settings.cameraHeightM * (f.k ?? 1.0),
            f: s.f, hfovDeg: s.settings.hfovDeg, laneHalfM: s.laneHalf, region: f.region,
            marginPx: s.roles["boundaryMarginPx"].int ?? 0, projection: s.projection, lateralOffsetM: s.latOff,
            lensGround: s.lensAll, cam: s.lens, walkYawDeg: f.walkYaw, tilt: s.tilt, coneFromM: cone)
        if s.tilt && s.rollOn, let lg = geo.lens { lg.roll = f.roll ?? 0.0 }  // the tilted geometry undoes the roll
        return geo
    }

    /// The feature items again on the FIXED lane (the danger cone is for dangers only); they replace the cone's.
    // py: engine/pipeline/stages.py:_features_fixed_lane
    static func featuresFixedLane(_ s: RunState, _ f: FrameState, _ items: [Item]) -> [Item] {
        let only = Set(s.geoCfg["featuresFixedLaneClasses"].strings ?? [])  // empty = every feature class
        var featIds = s.ids!
        var it2: [String: [Int]] = [:]
        for (g, cl) in s.ids.items {
            it2[g] = g == "feature" ? cl.filter { only.isEmpty || only.contains(s.ids.names[$0]) } : []
        }
        featIds.items = it2
        let geoFixed = frameGeometry(s, f, cone: nil)
        var cfg = s.config
        var geom = cfg["geometry"]
        geom["dangerConeFromM"] = .null
        cfg["geometry"] = geom
        let fixed = Detection.detectItems(f.grid, featIds, geoFixed, cfg, dmap: s.relative ? nil : f.dmap)
        return items.filter { $0.group != "feature" || (!only.isEmpty && !only.contains($0.className)) } + fixed
    }

    /// The frame's LiDAR: scale anchor, ground-plane height, near fusion. Sets `lid_scale` / `lid_out`; returns the
    /// depth map the items, the ground and the map read.
    // py: engine/pipeline/stages.py:_lidar_depth
    static func lidarDepth(_ s: RunState, _ f: FrameState, _ dmap: DepthMap) -> DepthMap {
        let lid = s.lidarIn?(f.t)
        let l = s.lidar!
        let n = l.updateScale(f.t, f.dt, dmap, lid, f.grid)
        f.lidScale = l.scale
        if lid != nil { l.addFit(f.t, l.fitPlane(lid, f.region?.mask)) }
        let lf = l.lastFit.flatMap { $0.0 == f.t ? $0 : nil }
        f.lidOut = LidarOut(lidarPixels: n, lidarHeightM: lf.map { pyRound($0.1, 3) }, lidarPitchDeg: lf.map { pyRound($0.2, 2) })
        l.pref = l.preferRaw(lid)  // read by the item depth
        return f.lidScale != nil ? l.fuseRaw(dmap, lid) : dmap
    }

    // py: engine/pipeline/stages.py:detection
    static func detection(_ s: RunState, _ f: FrameState) {
        guard f.keyframe else { return }
        f.k = s.scale.value  // gait scale from the frames so far
        let cone = s.geoCfg["dangerConeFromM"].double
        f.geo = frameGeometry(s, f, cone: cone)
        f.dmap = nil
        if let maps = s.depthMaps, let dt = s.depthT, let d = s.depth {
            var j = min(max(NP.searchLeft(dt, f.t), 0), dt.count - 1)
            if j > 0 && abs(dt[j - 1] - f.t) < abs(dt[j] - f.t) { j -= 1 }
            f.j = j
            f.dmap = DepthMap(width: d.width, height: d.height, data: maps[j])
        }
        // the people split reads metric depth only; a phone's split also reads the depth ratios
        f.items = Detection.detectItems(f.grid, s.ids, f.geo!, s.config, dmap: s.relative ? nil : f.dmap,
                                        ratioDmap: s.mobile ? f.dmap : nil)
        if let c = cone, c != 0, s.geoCfg["featuresFixedLane"].bool ?? false {
            f.items = featuresFixedLane(s, f, f.items!)  // the cone is for dangers only
        }
        guard var dmap = f.dmap else { return }
        if s.relative {
            f.aHz = s.anchorHorizon ?? s.horizon  // fixed: no horizon jitter
            s.anchor!.update(Anchors.planeFit(f.region, dmap, f.aHz!, s.gh, s.gw, s.f, s.anchorRows, s.settings.hfovDeg,
                                              s.depthRays, s.distCfg, s.kLens), f.dt)
        }
        f.lidScale = nil
        if s.lidar != nil {
            dmap = lidarDepth(s, f, dmap)
            f.dmap = dmap
        }
        for it in f.items! {
            it.depthOn = true
            let pref = s.lidar != nil && f.lidScale != nil && it.group == "static" ? s.lidar!.pref : nil
            it.depthRaw = DepthItems.itemDepthM(it, dmap, s.gh, s.gw, s.depthRowsFrac, prefer: pref,
                                                preferMin: s.lidar?.prefMin ?? (3, 0.25, 8, 5.0))
        }
    }

    // py: engine/pipeline/stages.py:tracking
    static func tracking(_ s: RunState, _ f: FrameState) {
        guard f.keyframe else { return }
        let trk = s.trk
        let maxMissed = trk["maxMissedSeconds"].double ?? 1.0
        s.tracks.filter { f.t - $1.lastT <= maxMissed }
        f.panShift = 0.0
        if let fh = f.flowHeading, let ph = s.prevHeading, s.settings.hfovDeg > 0 {
            f.panShift = max(-0.25, min(0.25, -(fh - ph) / s.panDegPerFrac))
        }
        s.prevHeading = f.flowHeading
        if abs(f.panShift!) >= (trk["panMatchMinShift"].double ?? .infinity) { s.lastHardPanT = f.t }
        let items = f.items ?? []
        var matches = Tracking.match(s.tracks, items, f.t, trk, panShift: f.panShift!, people: s.peopleClasses)
        var relinked = OrderedMap<Int, (Int, Bool)>()
        if modeOn(trk.section("relink")["enabled"].isNull ? .bool(false) : trk.section("relink")["enabled"], s.mobile) {
            // a new mover track where a mover track was a moment ago is the same object
            relinked = Tracking.relink(s.tracks, items, matches, f.t, trk.section("relink"))
            for (ii, v) in relinked.items where v.1 { matches[ii] = v.0 }
        }
        f.matches = matches
        let histS = trk["historySeconds"].double ?? 2.0
        let motionMin = trk["motionMinSeconds"].double ?? 0.75
        for (ii, it) in items.enumerated() {
            f.tid = matches[ii]
            if f.tid == nil {
                if it.lanePart {
                    f.tid = s.nextLanePartId
                    s.nextLanePartId += 1
                } else {
                    f.tid = s.nextId
                    s.nextId += 1
                }
                let tid = f.tid!
                s.tracks[tid] = Track(id: tid, group: it.group, className: it.className, box: ItemBox(it.bbox), lastT: f.t,
                                      firstT: f.t, lastDistance: it.distanceM, lastLateral: it.lateralM, lanePart: it.lanePart)
                if let rl = relinked[ii] {  // a fragment of a track that is still alive: its age, "said" state, motion
                    let par = s.tracks[rl.0]!, tr = s.tracks[tid]!
                    f.tr = tr
                    (tr.firstT, tr.said, tr.memId, tr.linkedT) = (par.firstT, par.said, par.memId, par.linkedT)
                    (tr.dangerDone, tr.finalDone, tr.approachDone, tr.thinDone) = (par.dangerDone, par.finalDone, par.approachDone, par.thinDone)
                    (tr.mstate, tr.moving, tr.alongS, tr.alongT) = (par.mstate, par.moving, par.alongS, par.alongT)
                    (tr.closing, tr.stillT0, tr.contextSeen) = (par.closing, par.stillT0, par.contextSeen)
                    s.mover.trust.parents[tid] = rl.0
                    s.mover.robust.parents[tid] = rl.0
                }
            }
            let tr = s.tracks[f.tid!]!
            f.tr = tr
            (tr.box, tr.lastT, tr.lastDistance, tr.lastLateral) = (ItemBox(it.bbox), f.t, it.distanceM, it.lateralM)
            if it.clipped {  // distance is only a lower bound: no closing from it
                tr.history.removeAll()
            } else {
                tr.history.append((f.t, it.contactYRaw - (s.hzAbs ? s.horizon : 0.0)))  // rows relative to their own frame's
                tr.history = tr.history.filter { $0.0 >= f.t - histS - 1e-9 }
            }
            f.minSpan = it.people ? (trk["peopleMotionMinSeconds"].double ?? motionMin) : motionMin
            f.rawClosing = Tracking.closingMps(tr.history, s.hzAbs ? 0.0 : s.horizon, s.settings.cameraHeightM, s.gh, s.f,
                                               trk["motionMinRowsBelowHorizon"].double ?? 0, f.minSpan!)
            tr.closing = f.rawClosing.map { $0 * f.k! }  // same units as the distances
            tr.presentRun += 1
            // the distance, lateral and steps are read from a per-track smoothed contact row
            if it.clipped {
                tr.contactS = nil
            } else {
                let aC = trk["contactEma"].double ?? 0.5
                f.aC = aC
                tr.contactS = tr.contactS.map { aC * it.contactY + (1 - aC) * $0 } ?? it.contactY
                f.dS = GroundGeom.groundDist(f.geo!, tr.contactS!, Double(it.baseCol))
                if let dS = f.dS, it.distanceM > 0 {
                    it.lateralM = (it.lateralM - s.latOff) * (dS / it.distanceM) + s.latOff
                    it.distanceM = dS
                }
            }
            if s.relative {  // anchored ground metres
                f.aT = f.lidScale == nil ? s.anchor?.value : f.lidScale
                it.depthRaw = f.aT.flatMap { a in it.depthRaw.map { a * $0 } }
            }
            if let dr = it.depthRaw {
                tr.dhist.append((f.t, dr))
                tr.dhist = tr.dhist.filter { $0.0 >= f.t - histS - 1e-9 }
            }
            (it.trackId, it.closingRaw, it.closing) = (f.tid!, f.rawClosing, tr.closing)
            it.presentRun = tr.presentRun
            // during the start warm-up the 2-frame confirmation is the only gate
            it.settled = !(f.warm ?? false) || f.t - tr.firstT >= EngineSettings.minTrackAgeS - 1e-9
        }
    }

    // py: engine/pipeline/stages.py:depthscale
    static func depthscale(_ s: RunState, _ f: FrameState) {
        guard f.keyframe else { return }
        let items = f.items ?? []
        let motionMin = s.trk["motionMinSeconds"].double ?? 0.75
        // depth in metres: metric maps as they are; relative maps anchored per frame (the plane's scale)
        if s.relative {
            var wit: [(Double, Double)] = []
            for it in items where it.depthRaw != nil && RolePredicates.poleLike(it) {
                f.r = Tracking.depthClosing(s.tracks[it.trackId]!.dhist, f.t, motionMin)
                if let r = f.r { wit.append((it.bearing, r)) }
            }
            f.wit = wit
            f.priorC = s.levelPrior.double ?? s.scale.value
            // the plane scale is final; the gait only checks it
            let v = f.walkCadence.flatMap { $0 != 0 ? $0 * s.stepLen : nil }
            s.gaitCheck!.update(f.t, s.gaitCheck!.sample(v, wit), f.dt)
            (f.level, s.cSource, s.depthScaleSource) = (1.0, "plane", "plane")
            f.aNow = s.anchor!.value
            f.ds = f.aNow == nil ? nil : f.level
            if let ls = f.lidScale {  // LiDAR's scale replaces the plane level
                (f.aNow, f.ds, f.level, s.cSource, s.depthScaleSource) = (ls, 1.0, 1.0, "lidar", "lidar")
            }
        } else {
            (f.ds, f.aNow, s.cSource, s.depthScaleSource, f.level) = (1.0, nil, "metric", "metric", nil)
        }
        f.dcRep = nil
        for it in items {
            guard let raw = it.depthRaw, let ds = f.ds else { continue }
            let tr = s.tracks[it.trackId]!
            f.tr = tr
            it.depthM = ds * raw
            if s.tiltFeatures && it.group == "feature" { continue }  // a feature lies on the ground: the tilted ray's
            guard s.source == "depth" else { continue }
            var dUse = it.depthM!
            f.dUse = dUse
            if let gc = s.gcheck, !it.lanePart {  // ground contact beyond the LiDAR's reach
                if let dGc = gc.apply(it, f.grid, tr.contactS ?? it.contactY, s.horizon, it.distanceM) { dUse = dGc }
            }
            if let nl = s.nlCurve, !it.lanePart { dUse *= NoLidar.curveFactor(nl, dUse) }
            if let fc = s.farCurve, f.lidScale != nil, !it.lanePart { dUse *= NoLidar.farFactor(fc, dUse, s.farReach) }
            f.dUse = dUse
            // metric now: no ground scale; the lateral keeps its bearing at the new distance
            if let il = s.itemLens, it.baseCol >= 0 {
                f.yL = tr.contactS ?? it.contactY
                it.lateralM = GroundGeom.lateralAt(il, f.yL! * Double(s.gh), Double(it.baseCol) + 0.5, dUse, s.horizon) + s.latOff
            } else if it.distanceM > 0 {
                it.lateralM = (it.lateralM - s.latOff) * (dUse / it.distanceM) + s.latOff
            }
            (it.distanceM, it.fromDepth) = (dUse, true)
            f.rawC = Tracking.depthClosing(tr.dhist, f.t,
                                           it.people ? (s.trk["peopleMotionMinSeconds"].double ?? motionMin) : motionMin)
            tr.closing = f.rawC.map { ds * $0 }
            it.closing = tr.closing
        }
    }

    // py: engine/pipeline/stages.py:tracking_jump
    static func trackingJump(_ s: RunState, _ f: FrameState) {
        guard f.keyframe, s.jumpCfg["enabled"].bool ?? false else { return }
        // a distance that jumps between consecutive frames is a measurement glitch: no closing across it
        let j = s.jumpCfg
        for it in f.items ?? [] {
            let tr = s.tracks[it.trackId]!
            f.tr = tr
            (f.dBefore, f.dBeforeT) = (tr.dPrev, tr.dPrevT)
            (tr.dPrev, tr.dPrevT) = (it.distanceM, f.t)
            if let db = f.dBefore, !it.clipped, f.t - f.dBeforeT! <= (j["maxGapS"].double ?? 0.4) + 1e-9,
               min(db, it.distanceM) <= (j["nearM"].double ?? 1e9),
               abs(it.distanceM - db) > max(j["minM"].double ?? 1.0, (j["frac"].double ?? 0.4) * db) {
                tr.jumpT = f.t
                if s.resetClasses.contains(it.className) {  // a vehicle / rider: no speed from a history across the glitch
                    it.jumped = true
                    tr.history.removeAll()
                    tr.dhist.removeAll()
                    tr.lhist.removeAll()
                    (tr.alongS, tr.mstate, tr.stillT0) = (nil, nil, nil)
                    (it.closing, it.closingRaw) = (nil, nil)
                    tr.closing = nil
                }
            }
        }
    }

    // py: engine/pipeline/stages.py:egostate
    static func egostate(_ s: RunState, _ f: FrameState) {
        s.ego.cadence = f.cadence
        let vmax = s.egoCfg["speedMaxMps"].double ?? 6.0
        s.ego.updateSpeed(f.keyframe ? (f.items ?? []).filter {
            RolePredicates.speedWitness($0) && 0.0 <= $0.closingRaw! && $0.closingRaw! <= vmax
        }.map { $0.closingRaw! } : [], f.t, s.egoCfg)
        s.scale.update(f.t, f.walkCadence, s.ego.speed, f.dt)
        // ego speed in the units of the distances: walking cadence x step length (held for cadenceWindowSeconds)
        f.depthDistances = s.source == "depth" && s.depthMaps != nil && (!s.relative || f.aNow != nil)
        let wc = f.walkCadence.flatMap { $0 != 0 ? $0 : nil }
        if f.stationary {
            f.egoSpeed = 0.0
        } else if let wc, s.scale.k != nil || f.depthDistances! {
            f.egoSpeed = wc * s.stepLen
            s.heldSpeed = f.egoSpeed
            s.heldT = f.t
        } else if let h = s.heldSpeed, f.t - s.heldT <= (s.egoCfg["cadenceWindowSeconds"].double ?? 4.0) + 1e-9 {
            f.egoSpeed = h
        } else if s.heldSpeed == nil, s.scale.k == nil, let v = s.ego.speed {
            f.egoSpeed = v * s.scale.value
        } else {
            f.egoSpeed = nil
        }
        // motion states are judged against the median of the last egoMedianSeconds of the speed
        f.egoWin = s.roles["egoMedianSeconds"].double ?? 0.0
        if f.egoSpeed == nil || f.stationary {
            s.egoHist.removeAll()
            s.egoHistT0 = nil
            f.egoMotion = f.egoSpeed
            f.egoSettled = f.egoSpeed != nil
        } else {
            if s.egoHist.isEmpty { s.egoHistT0 = f.t }
            f.egoMotion = MotionState.robustSpeed(&s.egoHist, f.t, f.egoSpeed!, f.egoWin!)
            f.egoSettled = f.egoWin! <= 0 || f.t - s.egoHistT0! >= f.egoWin! - 1e-9
        }
        // no motion words for panSettleSeconds after a hard pan
        if f.t - s.lastHardPanT < (s.roles["panSettleSeconds"].double ?? 0.0) - 1e-9 { f.egoSettled = false }
        f.turned = s.ego.updateHeading(f.heading, f.t, s.config["pathChange"], f.dt)
        if s.mover.on { s.mover.advance(f.t, f.dt, f.stationary ? 0.0 : f.egoSpeed, f.heading) }
    }

    /// The ego pose every tick and the items of non-keyframes: `perception.keyframeEvery` 1 analyses every tick.
    // py: engine/pipeline/stages.py:keyframe_propagate
    static func keyframePropagate(_ s: RunState, _ f: FrameState) {
        precondition(s.kfEvery <= 1, "perception.keyframeEvery > 1 is not ported")
    }

    // py: engine/pipeline/stages.py:keyframe_hold
    static func keyframeHold(_ s: RunState, _ f: FrameState) {}

    // py: engine/pipeline/stages.py:depthscale_report
    static func depthscaleReport(_ s: RunState, _ f: FrameState) {
        f.depthScaleOut = nil
        if s.depthMaps != nil, let ds = f.ds {
            f.depthScaleOut = s.relative ? pyRound(ds * f.aNow!, 4) : ds
        }
        if f.depthScaleOut == nil, s.depthMaps != nil, s.plane, let fit = s.anchor?.fit, fit.heightUnits > 0 {
            // the plane anchor is usable from initialAnchorMinFrames valid fits; until then the frame's own fit
            if let lv = f.level, lv != 0 { f.depthScaleOut = pyRound(s.settings.cameraHeightM / fit.heightUnits * lv, 4) }
        }
    }

    // MARK: - not yet ported (no-ops)

    /// The ego block of `frame_in` (`ego_sens` keys after the speed / heading block).
    static func egoSensJSON(_ e: EgoSens) -> [(String, JSONValue)] {
        guard e.present else { return [] }
        let gps: JSONValue = e.gps.map {
            jobj([("lat", jopt($0.lat)), ("lon", jopt($0.lon)), ("speedMps", jopt($0.speedMps)), ("dop", jnum($0.dop)),
                  ("fix", jint($0.fix)), ("good", .bool($0.good))])
        } ?? .null
        var d: [(String, JSONValue)] = [("pitchDeg", jopt(e.pitchDeg)), ("rollDeg", jopt(e.rollDeg)), ("gps", gps)]
        if let v = e.rollCorrectDeg { d.append(("rollCorrectDeg", jnum(v))) }
        if let v = e.horizonImageY { d.append(("horizonImageY", jnum(v))) }
        if let v = e.pitchRateDegS { d.append(("pitchRateDegS", jnum(v))) }
        return d
    }

    // py: engine/pipeline/stages.py:worldmap_step
    static func worldmapStep(_ s: RunState, _ f: FrameState) {
        f.corridorOut = nil
        guard let smap = s.smap else { return }
        if s.walkOn { smap.setWalkYaw(f.walkYaw) }  // the map's corridor and "ahead" tests follow the walking axis
        // the map of this frame (causal), fed with the same ego values the hazards.json stores
        var ego: [(String, JSONValue)] = [("speedMps", jopt(roundOpt(f.egoSpeed, 2))), ("headingDeg", jopt(roundOpt(f.heading, 1))),
                                          ("stationary", .bool(f.stationary)),
                                          ("depthPitchDeg", s.plane ? jopt(roundOpt(s.anchor?.pitchDeg, 1)) : .null)]
        ego += egoSensJSON(f.egoSens)
        f.frameIn = jobj([("horizon", jnum(pyRound(s.horizon, 4))), ("scale", jnum(pyRound(s.scale.value, 3))),
                          ("depthScale", jopt(f.depthScaleOut)), ("dcorr", f.dcRep ?? .null), ("ego", jobj(ego))])
        let frameIn = f.frameIn ?? .null
        let items = f.items ?? []
        if f.keyframe {
            smap.update(f.t, f.i, frameIn, f.dmap, f.grid.data)
            s.mapMs.append(smap.ms)
            for it in items { smap.measure(it) }
        } else {  // no image: dead-reckon the pose, read the map there, keep the items' measured places
            smap.advance(f.t, f.i, frameIn)
        }
        if s.mapMode && f.keyframe {
            var tr: [Int: Track] = [:]
            for (k, v) in s.tracks.items { tr[k] = v }
            mapSource(items, tr, smap, wtOn: s.wtOn, trusted: s.wtTrusted, s.srcCfg, f.t, s.stepLen, f.egoMotion ?? f.egoSpeed,
                      &s.srcCounts,
                      imageNearM: s.mobile && f.lidScale != nil ? (s.srcCfg["lidarNearM"].double ?? 0.0) : 0.0)
        }
        f.seenNow = Set(items.map(\.trackId))
        var out = items
        for (tid, tr) in s.tracks.items {
            if f.seenNow?.contains(tid) == true || tr.ghostSrc == nil { continue }
            f.g = smap.ghost(tr, f.t)
            guard let g = f.g else {
                tr.ghostSrc = nil
                tr.ghostT0 = nil
                continue
            }
            tr.ghostT0 = tr.ghostT0 ?? f.t
            tr.lastT = f.t
            tr.presentRun += f.keyframe ? 1 : 0  // counted on keyframes
            g.presentRun = tr.presentRun
            out.append(g)
        }
        f.items = out
        f.corridorOut = smap.corridor()
    }
    static func trackingCoast(_ s: RunState, _ f: FrameState) {}  // S3, X4
    static func motionRoles(_ s: RunState, _ f: FrameState) {}  // S3, X4
    static func trackingJumpFinal(_ s: RunState, _ f: FrameState) {}  // S3, X4
    static func speechPassing(_ s: RunState, _ f: FrameState) {}  // S6, X7
    static func trackingConfirm(_ s: RunState, _ f: FrameState) {}  // S3, X4
    static func worldmapKeeps(_ s: RunState, _ f: FrameState) {}  // S5, X6
    static func trackingUnseen(_ s: RunState, _ f: FrameState) {}  // S3, X4
    static func memory(_ s: RunState, _ f: FrameState) {}  // S5, X6
    static func worldtracks(_ s: RunState, _ f: FrameState) {}  // S5, X6
    static func egostatePathchange(_ s: RunState, _ f: FrameState) {}  // S5, X6
    static func speech(_ s: RunState, _ f: FrameState) {}  // S6, X7
    static func soundsBeeps(_ s: RunState, _ f: FrameState) {}  // S6, X7
    static func outputFrame(_ s: RunState, _ f: FrameState) {}  // S6, X7
}

/// engine/core/distfuse.py (the parts the setup reads; the fusion itself comes with S4).
public nonisolated enum Distfuse {
    public static let modes = ["depth", "ground-contact", "ground+depth"]

    /// The `distance.groundDepth` block with defaults.
    // py: engine/core/distfuse.py:settings
    public static func settings(_ distCfg: JSONValue) -> JSONValue {
        let d = """
        {"minRowsBelowHorizon": 4.0, "binEdgesM": [1, 3, 5, 7, 9, 11, 12, 13, 14, 15, 16, 17, 18, 20, 24, 30],
         "minBinSamples": 25, "refGroundM": [2.0, 8.0], "refMinSamples": 80, "emaSeconds": 1.0, "holdSeconds": 2.0,
         "extrapolate": "prior", "priorCurve": [[5.8, 1.0], [12.7, 0.876], [14.4, 0.71], [15.1, 0.58], [16.0, 0.44],
         [17.6, 0.27]], "rhoMin": 0.2, "maxCorrectedM": 45.0, "depthRelErr": 0.12, "rowSigma": 0.5,
         "sanityFactor": 0.7, "fuseMaxM": 40.0, "horizonWindowSeconds": 3.0, "fuse": true, "gate": true}
        """
        let base = (try? JSONValue.parse(Data(d.utf8))) ?? .null
        return base.merged(distCfg.section("groundDepth"))
    }

    /// The effective object distance: with the horizon off there is no ground ray at all.
    // py: engine/core/distfuse.py:resolved_mode
    public static func resolvedMode(_ mode: String?, _ useHorizon: Bool?) -> String {
        if useHorizon == false { return "depth" }
        return mode.map { modes.contains($0) ? $0 : "depth" } ?? "depth"
    }
}
