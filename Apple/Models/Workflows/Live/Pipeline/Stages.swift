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
              reads: ["a_b", "config", "dt", "first_t", "geo_cfg", "h_state", "horizon", "keyframe", "last_estimate_t", "max_step", "prev_left", "prev_right", "raw", "raws", "ref_s", "region", "settings", "step", "t", "target", "warm", "win_bounds"],
              writes: ["a_b", "first_t", "h_state", "horizon", "last_estimate_t", "max_step", "prev_left", "prev_right", "raw", "step", "target", "warm"],
              configSection: "geometry", fn: Stages.surfaceHorizon),
        Stage(name: "egosignals_lookup",
              reads: ["_roll", "ar_cut", "ar_track", "ar_walk", "arkit_pan", "cad", "cadence", "ego_cfg", "ego_sens", "flow_hcum", "fused", "g_now", "gd_geo", "gd_on", "gps_scale", "h_state", "hcum", "hz_off", "i", "j", "lens", "mser", "mt", "pitch_now", "roll_on", "roll_now", "sser", "stat", "stationary", "step_len0", "t", "walk_cadence", "walk_base", "walk_on", "walk_psi", "walk_src", "walk_valid", "walk_yaw"],
              writes: ["_roll", "cad", "cadence", "ego_pose", "ego_sens", "flow_heading", "g_now", "ground_visible", "hcum", "heading", "horizon", "j", "mt", "pitch_now", "roll_now", "stat", "stationary", "step_len", "walk_cadence", "walk_src", "walk_yaw"],
              configSection: "ego", fn: Stages.egosignalsLookup),
        Stage(name: "surface_crosswalk",
              reads: ["config", "crosswalk", "cw_change", "cw_class", "cw_marks", "grid", "keyframe", "stationary", "t"],
              writes: ["cw_change"],
              configSection: "surfaces", fn: Stages.surfaceCrosswalk),
        Stage(name: "detection",
              reads: ["_roll", "a_cells", "a_hz", "a_raw", "anchor", "anchor_horizon", "anchor_rows", "config", "depth_maps", "depth_rows_frac", "depth_t", "dist_cfg", "dmap", "dt", "f", "geo", "geo_cfg", "gh", "grid", "gw", "horizon", "ids", "items", "j", "k", "k_lens", "keyframe", "lane_half", "lat_off", "lens", "lid_scale", "lidar", "obj_factor", "obj_lut", "plane", "plane_fit_off", "region", "relative", "roles", "roll_on", "scale", "settings", "t", "tilt", "walk_yaw"],
              writes: ["a_cells", "a_hz", "a_raw", "dmap", "geo", "items", "j", "k", "lid_scale"],
              configSection: "geometry", fn: Stages.detection),
        Stage(name: "tracking",
              reads: ["a_c", "a_t", "anchor", "d_s", "dt", "f", "flow_heading", "geo", "gh", "horizon", "hz_abs", "items", "k", "keyframe", "lat_off", "lid_scale", "matches", "min_span", "mover", "next_id", "next_lane_part_id", "pan_deg_per_frac", "pan_shift", "people_classes", "prev_heading", "raw_closing", "ref_s", "relative", "settings", "t", "tid", "tr", "tracks", "trk", "warm"],
              writes: ["a_c", "a_t", "d_s", "last_hard_pan_t", "matches", "min_span", "next_id", "next_lane_part_id", "pan_shift", "prev_heading", "raw_closing", "tid", "tr", "tracks"],
              configSection: "tracking", fn: Stages.tracking),
        Stage(name: "depthscale",
              reads: ["a_now", "anchor", "c_source", "corrector", "d_use", "dc_rep", "dmap", "ds", "dscale", "dt", "gait_check", "gcheck", "gd_cfg", "gd_geo", "gd_on", "gh", "grid", "horizon", "hsig", "items", "keyframe", "lat_off", "level", "level_prior", "lid_scale", "nl_curve", "far_curve", "far_reach", "obj_mode", "plane", "prior_c", "r", "raw_c", "region", "relative", "sc_total", "scale", "sig_rows", "smap", "source", "step_len", "tilt_features", "surf_lut", "t", "tr", "tracks", "trk", "walk_cadence", "walls", "wit"],
              writes: ["a_now", "c_source", "d_use", "dc_rep", "depth_scale_source", "ds", "level", "prior_c", "r", "raw_c", "sc_total", "sig_rows", "tr", "walls", "wit", "y_l"],
              configSection: "distance", fn: Stages.depthscale),
        Stage(name: "tracking_jump",
              reads: ["d_before", "d_before_t", "items", "jump_cfg", "keyframe", "reset_classes", "t", "tr", "tracks"],
              writes: ["d_before", "d_before_t", "tr"],
              configSection: "distance", fn: Stages.trackingJump),
        Stage(name: "egostate",
              reads: ["a_now", "ar_track", "cadence", "config", "depth_distances", "depth_maps", "dt", "ego", "ego_cfg", "ego_hist", "ego_hist_t0", "ego_speed", "ego_win", "fused", "heading", "held_speed", "held_t", "i", "items", "keyframe", "last_hard_pan_t", "mover", "ref_s", "relative", "roles", "scale", "source", "stationary", "step_len", "t", "walk_cadence"],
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
              reads: ["anchor", "ar_track", "dc_rep", "depth_scale_out", "dmap", "ego_motion", "ego_pose", "ego_sens", "ego_speed", "frame_in", "g", "grid", "heading", "horizon", "i", "items", "keyframe", "lid_scale", "map_mode", "map_ms", "plane", "scale", "seen_now", "smap", "src_cfg", "src_counts", "stationary", "step_len", "t", "tracks", "walk_on", "walk_yaw", "wtracks"],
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
              reads: ["along", "base", "c_rate", "decision", "ego", "ego_motion", "ego_settled", "ego_speed", "gait_check", "gh", "heading", "items", "keyframe", "labels", "lane_half", "lens", "lid_scale", "mover", "parked_labels", "pb_on", "plane", "policy", "region", "roles", "settings", "smap", "source", "span", "src_cfg", "stationary", "step_len", "t", "tau", "thin_pole", "tr", "tracks", "tree_cfg_run", "trk", "under_min_w", "under_rows", "valid", "weak_lost", "wt_course", "wt_rows"],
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
              reads: ["ar_track", "dt", "ego_speed", "fused", "heading", "items", "smap", "stationary", "step_len", "t", "tracks", "walk_cadence", "world"],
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
              reads: ["beep_run", "beep_t0", "beeping", "config", "follow", "follow_cfg", "frame_collision", "frame_proximity", "items", "near_soft", "policy", "roles", "t", "wfollow"],
              writes: ["beep_run", "beep_t0", "beeping", "near_soft"],
              configSection: "tones", fn: Stages.soundsBeeps),
        Stage(name: "output_frame",
              reads: ["a_now", "anchor", "anchor_mode", "c_source", "cadence", "corridor_out", "dc_rep", "depth_maps", "depth_scale_out", "depth_scale_source", "ds", "ego_pose", "ego_sens", "ego_speed", "frames_out", "full_all", "gait_check", "geo", "geo_cfg", "gh", "ground_visible", "gw", "heading", "horizon", "hz_abs", "i", "items", "keyframe", "kf_every", "lane_half", "path_change", "plane", "raw", "region", "relative", "roles", "scale", "smap", "speed_known", "stationary", "step_len", "t", "walk_on", "walk_src", "walk_yaw", "wt_out"],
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
        // v26.6.4: the sensors are always on (`ego.sensors` is gone)
        let mob0 = s.sensors != nil && Egosignals.isMobile(s.sensors) && proj != "fisheye"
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
        if s.sensors != nil, s.gpsCfg["enabled"].bool ?? true, s.gpsCfg["speedScale"].bool ?? false {
            s.gpsScale = GpsSpeedScale(s.gpsCfg)
        }
        s.distCfg = s.config["distance"]
        // anchor horizon: "estimated" (the frame's smoothed horizon), "fixed" (the mount preset's) or a row fraction
        let ah = s.distCfg["anchorHorizon"]
        s.anchorHorizon = ah.string == "fixed" ? s.settings.horizonDefault : ah.double
        s.depthRowsFrac = s.distCfg["depthLowestRowsFrac"].double ?? 0.25
        s.source = s.settings.distanceSource
        s.projection = s.settings.projection
        // v26.6.3: the depth rays are the pinhole's (`distance.depthRayModel` is gone; `depthRays` stays "rectilinear")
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
        // v26.6.3: no fisheye item geometry (`distance.itemLens` is gone)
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
        egoSeries(s)
        // calibration.noGps (a phone without a GPS): both keys are null in the frozen config, so the prior stands.
        // engine.gait.nogps is ported with S4 if they are ever set.
        precondition(s.config.section("calibration").section("noGps")["stepRatio"].isNull
                     && s.config.section("calibration").section("noGps")["cadenceSlope"].isNull,
                     "calibration.noGps keys set: engine.gait.nogps is not ported yet")
        // the walking frame
        s.walkOn = false
        s.mobile = s.sensors != nil && Egosignals.isMobile(s.sensors) && s.projection != "fisheye"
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
        walkingFrame(s)
        s.poseSource = s.egoCfg["poseSource"].string ?? "legacy"
        precondition(PoseSourceRule.supported.contains(s.poseSource), "ego.poseSource \(s.poseSource) is not ported (legacy, arkit, auto)")
        // v26.6.8: decided once from the poses of the setup's sensors (batch: the whole recording; the live runner
        // re-decides from the poses it has at setup)
        let arp = s.sensors?.count("arpose") ?? 0
        let arn = s.sensors?.vector("arpose_tracking").filter { $0 == 0 }.count ?? 0
        s.poseEffective = PoseSourceRule.useARKit(poseSource: s.poseSource, ego: s.egoCfg, poses: arp, normal: arn) ? "arkit" : "legacy"
        s.ego = Ego()
        s.surface = SurfaceTracker(s.config["surfaces"])
        s.crosswalk = CrosswalkTracker(s.config["crosswalk"])
        s.cwName = s.config["crosswalk"]["class"].string ?? "crosswalk"
        s.cwClass = s.classNames.firstIndex(of: s.cwName)
        s.cwMarks = []
        s.scale = GaitScale(s.egoCfg, priorStepM: s.stepLen)
        s.policy = SpeechPolicy(s.config)
        s.world = WorldMemory(s.config.section("memory"), enabled: s.mser != nil)
        // v26.5.3 (mobile rigs only): the near-zone hold (statics from memory; movers coast longer) and the side hold
        let nh = s.roles.section("nearHold")
        s.hold = NearHold(nh, mobile: s.mobile)
        s.thinPole = modeOn(s.roles.section("thinPole")["enabled"], s.mobile)  // v26.5.8
        let sh = s.roles.section("sideHold")
        s.sideOn = modeOn(sh["enabled"], s.mobile)
        let coastHold: JSONValue? = (s.sideOn || s.hold.on) ? jobj([
            ("side", s.sideOn ? jnum(sh["seconds"].double ?? 4.0) : .null),
            ("near", s.hold.on ? jnum(nh["moverSeconds"].double ?? 4.0) : .null),
            ("edgeDeg", jnum(sh["edgeMarginDeg"].double ?? 5.0)), ("edgeFrac", jnum(sh["edgeFrac"].double ?? 0.02)),
            ("minSpeedMps", jnum(sh["minSpeedMps"].double ?? 0.3)), ("maxPersonMps", jnum(sh["maxPersonMps"].double ?? 2.5)),
            ("maxMps", jnum(sh["maxMps"].double ?? 8.0)), ("minAgeS", jnum(sh["minAgeS"].double ?? 1.0)),
            ("nearM", jnum(s.hold.marginM)),
        ]) : nil
        s.coast = Coast(s.config.section("coast"), hold: coastHold)
        s.holdSurf = s.hold.on ? WorldmapKinds.classKinds(s.worldmapConfig, s.classNames).map { $0 == WorldmapKinds.surface } : nil
        // v26.2.11: the world memory and the world tracks use the online map's corrected pose
        s.wtracks = WorldTracks(s.config.section("worldTracks"), laneHalfM: s.laneHalf, hfovDeg: s.settings.hfovDeg, lens: s.kLens)
        s.wtOn = s.wtracks.on
        let wt = s.wtracks!
        s.wtTrusted = { tid, t in wt.trusted(tid, t).map { (x: $0.x, y: $0.y, vx: $0.vx, vy: $0.vy) } }
        s.wtLookup = wt.on ? { tid, t in wt.lookup(tid, t) } : nil
        s.policy.world = s.world
        let pb = s.roles.section("peopleBeside")  // v26.5.3: people beside the path stay silent; a person we catch up on beeps
        s.pbOn = modeOn(pb["enabled"], s.mobile)
        s.pbCfg = pb
        s.stableS = s.config.section("speech")["thinStableS"].double ?? 0.0
        var follow = s.config.section("beeps")
        if case .object(let fo) = follow["follow"] { for k in fo.keys { follow[k] = fo[k] ?? .null } }
        s.followCfg = follow
        s.follow = [:]
        s.wfollow = WallFollow(follow)  // v26.2.13: the ratio rule (the distance closes less than the walking speed)
        s.fullAll = s.config.section("output")["fullAllItems"].bool ?? false
        s.passCfg = follow.section("passing")  // v26.2.13: soft beeps for a person passing close
        s.treeCfgRun = s.config.section("tree")
        s.underRows = s.config["surfaces"]["passUnderRows"].int ?? 6
        s.underGoneS = s.config["surfaces"]["passUnderGoneSeconds"].double ?? 1.5
        s.underMinW = s.config["surfaces"]["passUnderMinWidth"].double ?? 0.15
        s.onePose = s.sser != nil  // v26.6.4: one pose always on (`ego.onePose` is gone)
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
        s.policy.motionOn = s.mover.on
        s.blkCfg = s.config.section("blocked")
        if s.mobile { s.blkCfg = s.blkCfg.merged(s.blkCfg.section("mobile")) }  // v26.5.8: `blocked.mobile` (phone only)
        s.policy.blockedCfg = s.blkCfg
        let pc = s.policy.cfg
        s.policy.thinDefer = modeOn(pc["thinDefer"], s.mobile)
        s.policy.blockedDup = modeOn(pc.section("blockedDup")["enabled"], s.mobile)
        s.policy.awayWarnedOn = modeOn(s.policy.awayCfg["warnedGate"], s.mobile)
        s.policy.nocutOn = modeOn(pc.section("noCut")["enabled"], s.mobile)
        s.policy.samewallOn = modeOn(pc.section("sameWall")["enabled"], s.mobile)
        s.policy.sidebeepOn = modeOn(pc.section("sideBeep")["enabled"], s.mobile)
        s.policy.takeOn = modeOn(pc.section("blockedTake")["enabled"], s.mobile)
        s.policy.silentOn = modeOn(s.policy.silentCfg["enabled"], s.mobile)
        s.blkRun = 0; s.blkLastT = -Double.infinity; s.blkPos = nil; s.blkKind = nil
        s.blkStartT = -Double.infinity
        s.blkSeenT = -Double.infinity; s.blkOpen = false
        s.measHist = []
        s.measWin = s.config["speech"].section("predictive")["measuredWindowS"].double ?? 1.5
        s.policy.speechRate = Tones.speechRate(s.config["tones"], s.sounds)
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
        // v26.6.4: only the absolute horizon (`horizon.source` / `gravityWeight` / `levelTauS` are gone)
        s.hzSource = s.hzAbs ? "absolute" : "image"
        if s.hzAbs { s.hzOff = HorizonAbsolute(cfg: s.hzCfg, lens: s.lens) }
        s.raws = []
        s.lastEstimateT = -.infinity
        s.firstT = nil
        s.prevT = s.n > 0 ? s.times[0] : 0.0
        s.peopleClasses = Set(s.config["classes"]["people"].strings ?? [])
        s.lastHardPanT = -.infinity  // the last frame with a hard camera pan
        s.prevHeading = nil
        s.heldSpeed = nil
        s.refS = s.config.section("perception")["refFrameS"].double ?? 0.33  // v26.6.11 (Swift default = the config value)
        s.beepT0 = nil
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
            let aB = Clock.emaWeight(0.5, f.dt, s.refS)  // v26.6.11: smooth_bounds' default weight 0.5 per reference interval
            f.aB = aB
            r.left = SurfaceRegion.smoothBounds(s.prevLeft, r.left, alpha: aB)
            s.prevLeft = r.left
            r.right = SurfaceRegion.smoothBounds(s.prevRight, r.right, alpha: aB)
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
            let step = Clock.emaWeight(s.geoCfg["horizonEma"].double ?? 0.05, f.dt, s.refS) * (target - s.horizon)
            f.step = step
            // v26.6.11: `horizonMaxStep` is per reference interval
            let mx = (s.geoCfg["horizonMaxStep"].double ?? 0.004) * (f.dt > 0 && s.refS > 0 ? f.dt / s.refS : 1.0)
            f.maxStep = mx
            s.horizon += max(-mx, min(mx, step))
        }
        s.hState = s.horizon
    }

    /// The camera height the visible-ground distance uses: the LiDAR ground plane's when measured, else the setting.
    // py: engine/pipeline/stages.py:_camera_height_m
    static func cameraHeightM(_ s: RunState) -> Double { s.lidar?.heightM() ?? s.settings.cameraHeightM }

    /// The ego series of the motion track and the sensors: flow / IMU cadence, stationary, heading, the GPS step
    /// length. Part of `setup`; the live runner (X8) calls it again as samples arrive, so each analysed frame reads the
    /// series of the data seen so far.
    // py: engine/pipeline/stages.py:setup (the motion / sensor series)
    /// `gpsStep`: false skips the GPS step length (a whole-run median, live leaves the step to the GPS speed scale).
    /// `lean`: the live refresh (state from `setup` already persists `mobile`): skips the series nothing reads, the GPS
    /// course offset unless the GPS heading is used and the device heading unless the heading source or the GPS walking
    /// frame reads it. `setup` keeps everything (the golden parity tests read all of them).
    static func egoSeries(_ s: RunState, gpsStep: Bool = true, lean: Bool = false) {
        let egoM = s.egoCfg
        s.mser = Egosignals.motionSeries(s.motion, hfovDeg: s.settings.hfovDeg, egoCfg: egoM, lens: s.flowLens,
                                       cadenceCache: s.cadenceCache, withCadence: false)
        // degrees of flow heading per image width of shift
        s.panDegPerFrac = s.flowLens.map { degrees($0.w / $0.fx) } ?? s.settings.hfovDeg
        s.flowHcum = s.mser?.hcum
        s.sser = s.sensors != nil
            ? Egosignals.sensorSeries(s.sensors, s.mser, s.times, s.egoCfg, hfovDeg: s.settings.hfovDeg,
                                       cadenceCache: s.cadenceCache, cadenceDt: s.cadenceDtOverride) : nil
        // v26.4.2: the camera-motion cadence is discarded when the sensor series exists (`s.mser` is rebuilt below with
        // the IMU's); computed only when there is none
        if s.sser == nil, var m = s.mser, let mo = s.motion {
            m.cad = Egosignals.motionCadence(mo, egoCfg: egoM, cadenceCache: s.cadenceCache)
            s.mser = m
        }
        s.headingSource = "flow"
        s.cadenceSource = "image"
        s.stationarySource = "image"
        if var ss = s.sser {
            s.mtS = ss.mt
            s.hSrc = s.egoCfg["headingSource"].string ?? "auto"
            // v26.6.4: the cadence and the stationary state are the IMU's (`ego.cadenceSource` / `stationarySource` and the
            // flow stationary estimate are gone)
            s.cadS = ss.cad
            s.cadenceSource = "imu"
            (s.statS, s.stationarySource) = (ss.statImu, "imu")
            let hAuto = ["auto", "imu", "gyro", "device"].contains(s.hSrc)
            let needDevice = !lean || (hAuto && Egosignals.headingDevice(s.hSrc, s.egoCfg)) || walkingFrameKind(s) == "gps"
            Egosignals.sensorHeading(&ss, s.statS, s.egoCfg, needGps: !lean, needDevice: needDevice)
            if hAuto, ss.headingDev != nil, Egosignals.headingDevice(s.hSrc, s.egoCfg) {
                s.useGps = false
                (s.hcumS, s.headingSource) = (ss.headingDev, "device")
            } else if hAuto {
                let g = s.egoCfg.section("gps")
                s.useGps = s.hSrc != "gyro" && (g["course"].bool ?? true) && (g["enabled"].bool ?? true)
                    && (!Egosignals.isMobile(s.sensors) || (g["mobileCourse"].bool ?? false))
                if lean && s.useGps { Egosignals.sensorGpsHeading(&ss, s.egoCfg) }
                s.hcumS = s.useGps ? ss.headingGps : ss.headingImu
                s.headingSource = s.useGps && (ss.gpsUpdates ?? 0) > 0 ? "imu+gps" : "imu"
            } else {
                s.hcumS = s.flowHcum ?? ss.headingImu
            }
            s.sser = ss
            s.mser = MotionSeries(mt: s.mtS!, cad: s.cadS!, hcum: s.hcumS!, stat: s.statS)
            // the step length from the GPS (median of GPS speed / step cadence); a typed one wins
            if gpsStep, (s.slCfg["source"].string ?? "auto") == "auto", !s.settings.stepLengthUser {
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
    }

    /// "camera", "foe", "gps" or "arkit": the walking frame the config and the run resolve to.
    static func walkingFrameKind(_ s: RunState) -> String {
        let wf = s.egoCfg["walkingFrame"].string ?? "camera"
        return s.mobile && s.sser != nil
            ? (wf == "auto" ? ((s.egoCfg.section("foe")["auto"].bool ?? false) ? "foe" : "gps") : wf)
            : "camera"
    }

    /// The walking frame (FOE or GPS yaw) over the series. Part of `setup`; called again by the live runner.
    // py: engine/pipeline/stages.py:setup (the walking frame)
    static func walkingFrame(_ s: RunState) {
        s.walkOn = false
        s.walkPsi = nil
        s.walkValid = nil
        let wf = s.egoCfg["walkingFrame"].string ?? "camera"
        precondition(["auto", "camera", "foe", "gps", "arkit"].contains(wf), "ego.walkingFrame must be auto, camera, foe, gps or arkit")
        let wfKind = walkingFrameKind(s)
        s.walkLabel = "gps"
        // v26.4.10: "arkit" = the ARKit travel bearing minus the camera yaw (`ARTravelYaw`, per frame); "auto" = the ARKit one
        // only with `ego.arkitWalk.auto` (shipped false). The estimator persists across the live refreshes.
        let arCfg = s.egoCfg.section("arkitWalk")
        if s.sser != nil, s.arWalk == nil, wf == "arkit" || (wf == "auto" && (arCfg["auto"].bool ?? false)) {
            let ar = ARTravelYaw(arCfg)
            ar.setSource(s.sensors)
            if wf == "arkit" || ar.available { s.arWalk = ar }
        }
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
        s.walkBase = wfKind == "arkit" ? nil : s.walkLabel
        if s.arWalk != nil {
            if !s.walkOn {  // "arkit": no fallback series
                s.walkOn = true
                s.walkPsi = [Double](repeating: 0, count: s.mtS!.count)
                s.walkValid = [Bool](repeating: false, count: s.mtS!.count)
                s.walkInfo = (0, 0, 0, 0)
            }
            s.walkLabel = "arkit"
        }
    }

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
            if s.arPose != nil { arkitHeading(s, f) }
            if s.arkitPan, let ar = s.arPose { arkitPanHeading(s, f, ar, m) }
            if let ss = s.sser {
                // v26.4.4: with the incremental series, pitch / roll are interpolated at the frame only
                let pitch: Double, roll: Double
                if let inc = s.incr {
                    let pr = inc.pitchRoll(at: f.t)
                    (pitch, roll) = (pr.pitch, pr.roll)
                } else {
                    (pitch, roll) = (npInterp(f.t, m.mt, ss.pitch), npInterp(f.t, m.mt, ss.roll))
                }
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
                    let pAhead = s.incr?.pitch(at: f.t + 0.05) ?? npInterp(f.t + 0.05, m.mt, ss.pitch)
                    let pBehind = s.incr?.pitch(at: f.t - 0.05) ?? npInterp(f.t - 0.05, m.mt, ss.pitch)
                    f.egoSens.pitchRateDegS = pyRound(abs(pAhead - pBehind) / 0.1, 2)
                    // psi_w at this frame and where the lowest row meets the ground along it
                    if s.walkOn, let valid = s.walkValid, let psi = s.walkPsi {
                        f.walkSrc = valid[j] ? (s.walkBase ?? s.walkLabel) : "none"
                        f.walkYaw = f.walkSrc != "none" ? psi[j] : 0.0
                        // v26.4.10: the ARKit travel direction where it has a value, else the series above
                        if let ar = s.arWalk {
                            if ar.shared == nil, !ar.hasSource { ar.shared = s.arPose }
                            let cut = f.t + (s.egoCfg["setupSensorLeadS"].double ?? 0.10)
                            if let psiAr = ar.update(t: f.t, cut: cut) { (f.walkSrc, f.walkYaw) = ("arkit", psiAr) }
                        }
                    }
                    f.groundVisible = GroundGeom.groundVisibleFromM(s.lens, pitchDeg: pitch, cameraHeightM: cameraHeightM(s),
                                                                    walkYawDeg: f.walkYaw)
                }
            }
        }
        f.walkCadence = f.stationary ? nil : f.cadence  // a standing user's bob is not a gait
        if s.sser != nil, s.rollOn {
            f.roll = radians(f.egoSens.rollCorrectDeg ?? 0.0)
            if s.gdOn { s.gdGeo?.roll = f.roll ?? 0 }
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
            lensGround: false, cam: s.lens, walkYawDeg: f.walkYaw, tilt: s.tilt, coneFromM: cone)
        if s.tilt && s.rollOn, let lg = geo.lens { lg.roll = f.roll ?? 0.0 }  // the tilted geometry undoes the roll
        return geo
    }

    /// The feature items again on the FIXED lane (the danger cone is for dangers only); they replace the cone's.
    // py: engine/pipeline/stages.py:_features_fixed_lane
    static func featuresFixedLane(_ s: RunState, _ f: FrameState, _ items: [Item], labels: DetectionLabels? = nil) -> [Item] {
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
        let fixed = Detection.detectItems(f.grid, featIds, geoFixed, cfg, dmap: s.relative ? nil : f.dmap, labels: labels)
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
        // v26.4.8: sub-timings of the stage (wall and thread CPU ms) for the timings sidecar; `rest` is what the parts leave
        let clock = ContinuousClock(), w0 = clock.now, c0 = ProcessResources.threadCPUMs()
        f.sub = []
        let frozenAtStart = s.anchor?.frozen  // the fit runs only while it is not
        defer {
            let w = Double((clock.now - w0).components.seconds) * 1000 + Double((clock.now - w0).components.attoseconds) / 1e15
            let c = ProcessResources.threadCPUMs() - c0
            f.sub.append(("detection.rest", max(0, w - f.sub.reduce(0) { $0 + $1.ms }), max(0, c - f.sub.reduce(0) { $0 + $1.cpuMs })))
            f.anchorFrozen = frozenAtStart
        }
        func timed<T>(_ name: String, _ body: () -> T) -> T {
            let t0 = clock.now, tc = ProcessResources.threadCPUMs()
            let r = body()
            let d = clock.now - t0
            f.sub.append((name, Double(d.components.seconds) * 1000 + Double(d.components.attoseconds) / 1e15,
                          ProcessResources.threadCPUMs() - tc))
            return r
        }
        f.k = s.scale.value  // gait scale from the frames so far
        let cone = s.geoCfg["dangerConeFromM"].double
        f.geo = timed("detection.geometry") { frameGeometry(s, f, cone: cone) }
        f.dmap = nil
        if let maps = s.depthMaps, let dt = s.depthT, let d = s.depth {
            var j = min(max(NP.searchLeft(dt, f.t), 0), dt.count - 1)
            if j > 0 && abs(dt[j - 1] - f.t) < abs(dt[j] - f.t) { j -= 1 }
            f.j = j
            f.dmap = DepthMap(width: d.width, height: d.height, data: maps[j])
        }
        // the people split reads metric depth only; a phone's split also reads the depth ratios
        timed("detection.items") {
            let labels = DetectionLabels(f.grid, f.geo!.below)  // shared by both calls (v26.4.7)
            f.items = Detection.detectItems(f.grid, s.ids, f.geo!, s.config, dmap: s.relative ? nil : f.dmap,
                                            ratioDmap: s.mobile ? f.dmap : nil, labels: labels)
            if let c = cone, c != 0, s.geoCfg["featuresFixedLane"].bool ?? false {
                f.items = featuresFixedLane(s, f, f.items!, labels: labels)  // the cone is for dangers only
            }
        }
        guard var dmap = f.dmap else { return }
        if s.relative {
            f.aHz = s.anchorHorizon ?? s.horizon  // fixed: no horizon jitter
            // v26.4.2: once frozen, `update` changes nothing but `fit`, which nothing reads (`depthscale_report` falls back to it
            // only while the anchor has no value, and a frozen anchor has one); the fit's RNG is seeded per call. So skip it.
            // v26.4.14: not on a live run with LiDAR (`planeFitOff`): LiDAR's scale replaces the anchor there
            if !s.anchor!.frozen && !s.planeFitOff {
                timed("detection.planeFit") {
                    s.anchor!.update(Anchors.planeFit(f.region, dmap, f.aHz!, s.gh, s.gw, s.f, s.anchorRows, s.settings.hfovDeg,
                                                      s.depthRays, s.distCfg, s.kLens), f.dt)
                }
            }
        }
        f.lidScale = nil
        if s.lidar != nil {
            dmap = timed("detection.lidarFit") { lidarDepth(s, f, dmap) }
            f.dmap = dmap
        }
        timed("detection.itemDepth") {
            for it in f.items! {
                it.depthOn = true
                let pref = s.lidar != nil && f.lidScale != nil && it.group == "static" ? s.lidar!.pref : nil
                it.depthRaw = DepthItems.itemDepthM(it, dmap, s.gh, s.gw, s.depthRowsFrac, prefer: pref,
                                                    preferMin: s.lidar?.prefMin ?? (3, 0.25, 8, 5.0))
            }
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
            if tr.presentT0 == nil { tr.presentT0 = f.t }  // v26.6.11: the confirmation counts seconds, not frames
            // the distance, lateral and steps are read from a per-track smoothed contact row
            if it.clipped {
                tr.contactS = nil
            } else {
                let aC = Clock.emaWeight(trk["contactEma"].double ?? 0.5, f.dt, s.refS)  // v26.6.11: the same smoothing in time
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
            it.presentS = f.t - tr.presentT0!
            // during the start warm-up the confirmation (`roles.confirmS`) is the only gate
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
            if it.distanceM > 0 {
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

    /// v26.4.11 (live ARKit runs): `f.flowHeading`, the cumulative heading the tracking pan differences, from the ARKit
    /// yaw instead of the image shift. Same quantity and sign as `flowHcum` (degrees, + = the camera turns right; the
    /// pan is `-(fh - prev) / panDegPerFrac`): each frame adds the yaw change since the last frame within one ARKit
    /// segment. Phase correlation ignores parallax; the yaw is the camera's rotation. When there is no normal pose or
    /// the segment changed (the origin may jump) the step is the image shift's change over the same span (`flowHcum`
    /// interpolated at both frame times), which is 0 once the image motion is not computed: the heading holds.
    static func arkitPanHeading(_ s: RunState, _ f: FrameState, _ ar: ARPoseTrack, _ m: MotionSeries) {
        var step = 0.0
        let h = ar.heading(at: f.t)
        if let h, let last = s.arPanLast, last.seg == h.segment {
            step = h.deg - last.deg
        } else if let prevT = s.arPanPrevT, let fh = s.flowHcum, fh.count == m.mt.count {
            step = npInterp(f.t, m.mt, fh) - npInterp(prevT, m.mt, fh)
        }
        if let h { s.arPanLast = (h.deg, h.segment) }
        s.arPanCum += step
        s.arPanPrevT = f.t
        f.flowHeading = s.arPanCum
    }

    /// HKA26.2 live only: the ARKit heading in place of the gyro heading. A new ARKit segment starts at the heading
    /// the run had; without a normal pose the heading follows the gyro's change from the last ARKit one.
    static func arkitHeading(_ s: RunState, _ f: FrameState) {
        guard let ar = s.arPose, let legacy = f.heading else { return }
        if let h = ar.heading(at: f.t) {
            if s.arOffset == nil || s.arSegment != h.segment {
                s.arOffset = (s.arLastHeading.map { $0 + (legacy - (s.arLastLegacy ?? legacy)) } ?? legacy) - h.deg
                s.arSegment = h.segment
            }
            f.heading = h.deg + s.arOffset!
            if let p = ar.position(at: f.t) { f.egoPose = ["poseX": pyRound(p.x, 2), "poseY": pyRound(p.y, 2)] }
        } else if let last = s.arLastHeading, let lastLegacy = s.arLastLegacy {
            f.heading = last + (legacy - lastLegacy)
        }
        s.arLastHeading = f.heading
        s.arLastLegacy = legacy
    }

    // py: engine/pipeline/stages.py:egostate
    static func egostate(_ s: RunState, _ f: FrameState) {
        s.ego.cadence = f.cadence
        let vmax = s.egoCfg["speedMaxMps"].double ?? 6.0
        s.ego.updateSpeed(f.keyframe ? (f.items ?? []).filter {
            RolePredicates.speedWitness($0) && 0.0 <= $0.closingRaw! && $0.closingRaw! <= vmax
        }.map { $0.closingRaw! } : [], f.t, s.egoCfg, dt: f.dt, refS: s.refS)
        s.scale.update(f.t, f.walkCadence, s.ego.speed, f.dt)
        // ego speed in the units of the distances: walking cadence x step length (held for cadenceWindowSeconds)
        f.depthDistances = s.source == "depth" && s.depthMaps != nil && (!s.relative || f.aNow != nil)
        let wc = f.walkCadence.flatMap { $0 != 0 ? $0 : nil }
        if f.stationary {
            f.egoSpeed = 0.0
        } else if let ar = s.arPose, s.scale.k != nil || f.depthDistances!, let v = ar.speed(at: f.t) {
            // HKA26.2 live only: the ARKit speed (metric) in place of cadence x step length
            f.egoSpeed = v
            s.heldSpeed = v
            s.heldT = f.t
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
            // the plane anchor is usable from initialAnchorMinS seconds (3 valid fits); until then the frame's own fit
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
            g.presentS = tr.presentT0.map { f.t - $0 } ?? 0.0
            out.append(g)
        }
        f.items = out
        f.corridorOut = smap.corridor()
    }
    /// v26.5.1: the spoken clock and the pan are relative to the walking axis (bearing - psi_w); `bearing` stays.
    // py: engine/pipeline/stages.py:_walk_clock
    static func walkClock(_ items: [Item], _ walkYaw: Double) {
        if walkYaw == 0 { return }
        for it in items {
            let b = it.bearing - walkYaw
            it.clock = Clock.clockFromBearing(b)
            it.clockQ = Clock.clockQuarter(b)
            it.clockText = Clock.clockText(it.clockQ)
            it.pan = Clock.panFromBearing(b)
        }
    }

    /// The pose the held items are placed from: the online map's corrected pose ("one pose"), else the world memory's.
    // py: engine/pipeline/stages.py:_hold_pose
    static func holdPose(_ s: RunState) -> (Double, Double, Double)? {
        if s.onePose, let smap = s.smap { return smap.pose }
        guard let th = s.world.theta else { return nil }
        return (s.world.x, s.world.y, th)
    }

    /// `view(fwd, right) -> (inside the picture, clear walkable ground there)` of this frame.
    // py: engine/pipeline/stages.py:_hold_view
    static func holdView(_ s: RunState, _ f: FrameState) -> (Double, Double) -> (Bool, Bool) {
        let h = cameraHeightM(s)
        let p = radians(f.pitchNow ?? 0.0)
        let sp = sin(p), cp = cos(p)
        let grid: ClassGrid = f.grid, surf = s.holdSurf ?? [], share = s.hold.surfaceShare
        return { fwd, right in
            let zc = fwd * cp - h * sp, yc = h * cp + fwd * sp  // camera axes (the optical axis is `pitch` above the horizon)
            if zc <= 0.05 { return (false, false) }
            let (col, row) = s.lens.project(right / zc, yc / zc)
            let r = Int(row), c = Int(col)
            if !(1 <= c && c < s.gw - 1 && 0 <= r && r < s.gh - 1) { return (false, false) }
            var n = 0, sum = 0.0
            for rr in max(0, r - 2)...r {
                for cc in (c - 1)...(c + 1) {
                    let v = min(max(Int(grid.data[rr * s.gw + cc]), 0), surf.count - 1)
                    sum += surf[v] ? 1.0 : 0.0
                    n += 1
                }
            }
            return (true, sum / Double(n) >= share)
        }
    }

    // py: engine/pipeline/stages.py:tracking_coast
    static func trackingCoast(_ s: RunState, _ f: FrameState) {
        s.policy.walkYaw = f.walkYaw
        var items = f.items ?? []
        if s.hold.on {  // v26.5.3: statics of the lane that left the bottom edge, from memory (mobile rigs)
            f.holdPose = holdPose(s)
            s.hold.advance(f.dt, f.stationary || (f.walkCadence ?? 0) == 0 ? nil : (f.walkCadence ?? 0) * s.stepLen)
            var seen = OrderedMap<Int, Item>()
            for it in items where !it.ghost { seen[it.trackId] = it }
            var seenD: [Int: Item] = [:]
            for (k, v) in seen.items { seenD[k] = v }
            items += s.hold.items(f.t, seenD, f.holdPose, s.tracks, s.laneHalf, s.stepLen, f.keyframe, s.wtLookup,
                                  f.groundVisible, f.keyframe && f.groundVisible != nil ? holdView(s, f) : nil,
                                  Set(items.filter(\.ghost).map(\.trackId)), seenOrder: seen.values)
        }
        if s.coast.on {
            var real = OrderedMap<Int, Item>()
            for it in items { real[it.trackId] = it }
            f.real = real
            let trusted = s.wtTrusted, t = f.t
            let ext: ((Int) -> WorldTrackLookup?)? = s.mapMode && (s.srcCfg["coastFromTracks"].bool ?? true) && s.wtOn
                ? { tid in trusted(tid, t).map { WorldTrackLookup(x: $0.x, y: $0.y, vx: $0.vx, vy: $0.vy, trusted: true,
                                                                   isStatic: false, promoted: false) } }
                : nil
            let blocked: ((Double, Double) -> Bool)? = s.smap.flatMap { m in m.solidOn ? { m.pointInSolid($0, $1) } : nil }
            items += s.coast.items(f.t, real, s.world, s.tracks, s.stepLen, blocked: blocked, ext: ext)
        }
        f.items = items
        walkClock(items, f.walkYaw)
    }
    /// v26.5.3 (mobile rigs): a person beside the path stays silent unless they move into it; a person we catch up on
    /// gets the beep, not a phrase. Lateral offsets are measured from the walking axis.
    // py: engine/pipeline/stages.py:_people_beside
    static func peopleBeside(_ s: RunState, _ f: FrameState, _ it: Item) {
        let c = s.pbCfg
        if Roles.approachInZone(it, s.roles, s.laneHalf) { return }
        var lat = it.lateralM
        if f.walkYaw != 0 {
            let a = radians(f.walkYaw)
            lat = it.lateralM * cos(a) - it.distanceM * sin(a)
        }
        let minLat = c["minLatMps"].double ?? 0.2, margin = c["besideMarginM"].double ?? 0.7
        if it.role == "danger" && !it.collision && !it.fast {
            let byLat = it.latVel.map { lat * $0 < 0.0 && abs($0) >= minLat } ?? false
            let byOwn = it.ownOk && it.own.map { lat * $0[1] < 0.0 && abs($0[1]) >= minLat } == true
            let into = byLat || byOwn
            if into, let within = c["intoWithinS"].double, abs(lat) > s.laneHalf + margin {
                let vIn: Double? = (it.ownOk && it.own.map { abs($0[1]) >= minLat } == true) ? it.own?[1] : it.latVel
                var tIn = within
                if let cl = it.closing, cl > 0.2 { tIn = min(tIn, it.distanceM / cl) }
                if vIn.map({ abs(lat + $0 * tIn) > s.laneHalf + margin }) ?? true {
                    it.speak = false
                    s.pbCounts["quiet", default: 0] += 1
                }
            }
            if abs(lat) > s.laneHalf + margin && !into {
                it.role = "none"; it.urgency = "none"; it.collision = false; it.summaryOk = false
                s.pbCounts["beside", default: 0] += 1
                s.pbLog.append(jobj([("t", jnum(pyRound(f.t, 2))), ("track", jint(it.trackId)), ("kind", .string("beside")),
                                     ("class", .string(it.className)), ("lateralM", jnum(pyRound(lat, 2))),
                                     ("steps", jnum(pyRound(it.steps, 1))), ("label", .string(it.label)),
                                     ("clock", .string(it.clockText))]))
                return
            }
        }
        let movingDanger = s.roles["movingDangerSteps"].double ?? (s.roles["dangerSteps"].double ?? 0)
        if it.moving == true && it.receding && !it.fast, let cl = it.closing, cl >= (c["catchUpMinClosingMps"].double ?? 0.2),
           abs(lat) <= (s.roles["beepLateralM"].double ?? 0.9), 0.0 < it.steps, it.steps <= movingDanger, it.settled {
            it.role = "danger"; it.collision = true; it.speak = false
            it.urgency = it.steps <= (s.roles["finalSteps"].double ?? 0) ? "final" : "danger"
            s.pbCounts["catchUp", default: 0] += 1
            s.pbLog.append(jobj([("t", jnum(pyRound(f.t, 2))), ("track", jint(it.trackId)), ("kind", .string("catchUp")),
                                 ("class", .string(it.className)), ("lateralM", jnum(pyRound(lat, 2))),
                                 ("steps", jnum(pyRound(it.steps, 1))), ("closingMps", jnum(pyRound(cl, 2))),
                                 ("label", .string(it.label)), ("clock", .string(it.clockText))]))
        }
    }

    // py: engine/pipeline/stages.py:motion_roles
    static func motionRoles(_ s: RunState, _ f: FrameState) {
        // 6-8. steps, parked vs moving, roles
        f.span = nil
        let worldCourse = (s.roles["courseSource"].string ?? "image") == "world"
        precondition(!worldCourse, "roles.courseSource world is not ported")
        if let region = f.region {
            let valid = region.left.indices.filter { !region.left[$0].isNaN }
            f.valid = valid
            if let lo = valid.min(), let hi = valid.max() { f.span = (Double(lo) / Double(s.gh), Double(hi + 1) / Double(s.gh)) }
        }
        let u: Double? = f.egoMotion ?? f.egoSpeed
        for it in f.items ?? [] {
            guard let tr = s.tracks[it.trackId] else { continue }
            f.tr = tr
            if it.coasting {  // v26.2.2: a predicted mover keeps the motion state of its last measurement
                it.egoKnown = f.egoSpeed != nil; it.egoSettled = f.egoSettled ?? false
                it.steps = Geom.stepsTo(it.distanceM, s.stepLen)
                Roles.assignRole(it, f.span, s.roles, s.laneHalf, s.stepLen, f.stationary, s.thinPole)
                if f.stationary && !(it.moving == true && it.collision) {
                    it.role = "none"; it.urgency = "none"; it.collision = false; it.summaryOk = false; it.proximity = false
                }
                muteSolid(it, s.smap)
                continue
            }
            it.moving = nil; it.approaching = false
            it.egoKnown = f.egoSpeed != nil
            it.egoSettled = f.egoSettled ?? false
            it.ownFast = it.fast && it.closing.map {
                $0 - (s.roles["maxWalkingMps"].double ?? 2.0) >= (s.roles["approachingMps"].double ?? 0.4)
            } == true
            if !f.keyframe {
                // v26.4.9: the sideways history holds the keyframes' measurements
            } else if it.clipped {
                tr.lhist.removeAll()
            } else {
                tr.lhist.append([f.t, it.lateralM, it.distanceM, f.heading,
                                 Clock.bearingDeg((it.bbox[0] + it.bbox[2]) / 2.0, hfovDeg: s.settings.hfovDeg,
                                                  projection: s.projection, lens: s.lens)])
                let hs = s.trk["historySeconds"].double ?? 0
                tr.lhist = tr.lhist.filter { ($0[0] ?? 0) >= f.t - hs - 1e-9 }
            }
            it.latVel = Tracking.lateralVelocity(tr.lhist, s.trk["motionMinSeconds"].double ?? 0)
            it.crossMps = Tracking.crossVelocity(tr.lhist, f.egoMotion, s.roles["crossWindowSeconds"].double ?? 1.0)
            if let tm = it.trackMotion { it.latVel = tm[1]; it.crossMps = tm[2] }
            if s.mover.on && it.group == "moving" && f.keyframe { s.mover.observe(it, f.t) }
            if it.group == "static" || it.group == "feature" {
                it.moving = false
            } else if let closing = it.closing, let em = f.egoMotion {
                var cRate = 1.0
                if s.plane && s.source == "depth", let g = s.gaitCheck?.value, g != 0 { cRate = g }
                cRate = max(0.8, min(2.5, cRate))
                f.cRate = cRate
                var along = (closing - em / cRate) * cRate
                let tau = s.roles["motionSmoothSeconds"].double ?? 0.0
                f.tau = tau
                if let tm = it.trackMotion {
                    along = tm[0]; tr.alongS = along
                } else if tr.alongS == nil || tau <= 0 || f.t - tr.alongT > (s.trk["maxMissedSeconds"].double ?? 0) {
                    tr.alongS = along
                } else if let a0 = tr.alongS {
                    tr.alongS = a0 + (1.0 - exp(-(f.t - tr.alongT) / tau)) * (along - a0)
                }
                tr.alongT = f.t
                f.along = tr.alongS
                tr.mstate = MotionState.motionState(tr, f.t, tr.alongS ?? along, Roles.sidewaysMps(it, s.roles), it.crossMps,
                                                    s.roles, vehicle: it.className == "vehicle")
                it.moving = tr.mstate.map { $0 != "still" }
                it.approaching = tr.mstate == "approach"
                it.receding = tr.mstate == "recede"
            }
            if s.mover.on && it.group == "moving" && it.egoKnown {  // v26.2.14: the motion words from the mover's own positions
                s.mover.classify(it, f.t, u, it.egoSettled)
                s.mover.vet(it, f.t, tr.firstT, u)
                s.mover.robustApply(it, f.t, u)
            }
            tr.moving = it.moving
            s.smap?.snapSolid(it, imageNearM: s.mobile && f.lidScale != nil ? (s.srcCfg["lidarNearM"].double ?? 0.0) : 0.0,
                              shortM: s.srcCfg["lidarShortM"].double ?? 0.3)
            it.steps = Geom.stepsTo(it.distanceM, s.stepLen)
            var base = s.labels[it.className].string ?? it.className.replacingOccurrences(of: "-", with: " ")
            it.family = base
            if it.tree {  // v26.2.12: a trunk in a tree pit: spoken "tree", the family of the vegetation
                base = s.treeCfgRun["label"].string ?? "tree"
                it.family = s.labels[s.treeCfgRun["canopyClass"].string ?? "nature vegetation"].string ?? "vegetation"
            }
            f.base = base
            it.label = it.group == "moving" && it.moving == false ? (s.parkedLabels[it.className].string ?? base) : base
            if Roles.notApproaching(it, s.ego.speed) && it.group != "moving" { it.alongPath = true }
            if it.lanePart && !it.lanePartWeak { tr.lpStrongT = f.t }
            let weakLost = it.lanePart && it.lanePartWeak
                && (tr.lpStrongT.map { f.t - $0 > (s.roles["laneBaseHoldSeconds"].double ?? 0.0) + 1e-9 } ?? true)
            f.weakLost = weakLost
            if it.lanePart && (weakLost || it.closingRaw == nil || s.ego.speed == nil
                                || (it.closingRaw ?? 0) < (s.roles["laneBaseMinClosingMps"].double ?? 0.0)
                                || f.t - tr.firstT < (s.roles["laneBaseMinAgeSeconds"].double ?? 0.0) - 1e-9) {
                it.alongPath = true
            }
            Roles.assignRole(it, f.span, s.roles, s.laneHalf, s.stepLen, f.stationary, s.thinPole)
            muteSolid(it, s.smap)
            if s.pbOn && it.people && it.group == "moving" { peopleBeside(s, f, it) }
            if s.mover.on { s.mover.quiet(it, f.t, tr.firstT) }  // v26.5.9: a new / passed rider is not spoken
            if it.lanePart && it.role != "danger" {
                it.role = "none"; it.urgency = "none"; it.collision = false; it.summaryOk = false
            }
            if f.stationary && !(it.group == "moving" && it.moving == true && it.collision) {
                it.role = "none"; it.urgency = "none"; it.collision = false; it.summaryOk = false; it.proximity = false
            }
            if it.role == "feature" && it.laneHit && !it.alongPath {
                tr.featureFrames += f.keyframe ? 1 : 0  // it crosses the lane: what a surface change may be backed by
                if f.keyframe {  // v26.6.11: ... counted in seconds (the sum of the gaps between its frames, a gap capped at 1 s)
                    if let last = tr.featureLastT { tr.featureS += min(f.t - last, 1.0) }
                    tr.featureLastT = f.t
                }
            }
            if it.group == "feature" && (it.className == "curb" || it.className == "crosswalk") && it.laneHit
                && it.contactY * Double(s.gh) > Double(s.gh - s.underRows) && it.bbox[2] - it.bbox[0] >= s.underMinW
                && tr.featureS >= s.policy.confirmS - 1e-9 {
                tr.underLast = f.t  // contact in the bottom rows inside the lane: under our feet
            }
        }
        // v26.4.8 `decision` (the learned head): not ported; the frozen config's model "rule" leaves it off
    }

    // py: engine/pipeline/stages.py:tracking_jump_final
    static func trackingJumpFinal(_ s: RunState, _ f: FrameState) {
        guard s.jumpCfg["enabled"].bool ?? false else { return }
        for it in f.items ?? [] where !(it.coasting || it.ghost) {
            guard let tr = s.tracks[it.trackId] else { continue }
            f.tr = tr
            f.df = tr.dfPrev; f.dfT = tr.dfPrevT
            tr.dfPrev = it.distanceM; tr.dfPrevT = f.t
            if let df = f.df, !it.clipped, f.t - (f.dfT ?? -.infinity) <= (s.jumpCfg["maxGapS"].double ?? 0.4) + 1e-9,
               min(df, it.distanceM) <= (s.jumpCfg["nearM"].double ?? 1e9),
               abs(it.distanceM - df) > max(s.jumpCfg["minM"].double ?? 1.0, (s.jumpCfg["frac"].double ?? 0.4) * df) {
                tr.jumpT = f.t
            }
            it.unstable = (it.thin || it.tree) && f.t - tr.jumpT < s.stableS - 1e-9
        }
    }

    /// A moving person / rider / vehicle closing in, near and outside the beeping lane: the soft sound.
    // py: engine/speech/walls.py:passing_close
    static func passingClose(_ it: Item, _ cfg: JSONValue) -> Bool {
        guard it.group == "moving", !it.coasting || it.held == "side", !it.ghost, it.moving == true, !it.receding,
              !it.collision, let c = it.closing else { return false }
        return c >= (cfg["minClosingMps"].double ?? 0.8) && abs(it.lateralM) <= (cfg["lateralM"].double ?? 1.5)
            && it.steps <= (cfg["maxSteps"].double ?? 4.0)
    }

    // py: engine/pipeline/stages.py:speech_passing
    static func speechPassing(_ s: RunState, _ f: FrameState) {
        guard s.passCfg["enabled"].bool ?? false, !f.stationary else { return }
        for it in f.items ?? [] where passingClose(it, s.passCfg) { it.proximity = true }
    }

    /// Confirmation: how many consecutive analysed frames each track has held its role.
    // py: engine/pipeline/stages.py:tracking_confirm
    static func trackingConfirm(_ s: RunState, _ f: FrameState) {
        var seen = Set<Int>()
        defer { f.seenTracks = seen }
        let items = f.items ?? []
        if !f.keyframe {  // v26.4.9: confirmation counts keyframes
            for it in items {
                guard let tr = s.tracks[it.trackId] else { continue }
                f.tr = tr
                it.roleRun = tr.role == it.role ? tr.roleRun : 1
                it.proxRun = it.proximity ? tr.proxRun : 0
                it.roleS = tr.role == it.role && tr.roleT0 != nil ? f.t - tr.roleT0! : 0.0
                it.proxS = it.proximity && tr.proxT0 != nil ? f.t - tr.proxT0! : -1.0
                seen.insert(it.trackId)
            }
            return
        }
        let lensRange = (s.lens.bearingDeg(0.0), s.lens.bearingDeg(1.0))
        for it in items {
            guard let tr = s.tracks[it.trackId] else { continue }
            f.tr = tr
            if tr.role != it.role || tr.roleT0 == nil { tr.roleT0 = f.t }  // v26.6.11: the role run starts now
            tr.roleRun = tr.role == it.role ? tr.roleRun + 1 : 1
            tr.role = it.role
            tr.contextSeen = tr.contextSeen || it.role == "context"
            it.roleRun = tr.roleRun
            it.roleS = f.t - tr.roleT0!
            if !it.proximity { tr.proxT0 = nil } else if tr.proxT0 == nil { tr.proxT0 = f.t }
            tr.proxRun = it.proximity ? tr.proxRun + 1 : 0
            it.proxRun = tr.proxRun
            it.proxS = tr.proxT0.map { f.t - $0 } ?? -1.0
            seen.insert(it.trackId)
            if it.jumped {
                s.coast.hist[it.trackId] = nil  // the glitch is not a position to extrapolate from
            } else {
                s.coast.observe(it, f.t, s.world, view: s.sideOn || s.hold.on ? (f.groundVisible, lensRange.0, lensRange.1) : nil)
                if s.hold.on { s.hold.observe(it, f.t, holdPose(s), f.groundVisible, s.policy.confirmS) }
            }
        }
    }

    // py: engine/pipeline/stages.py:worldmap_keeps
    static func worldmapKeeps(_ s: RunState, _ f: FrameState) {
        guard let smap = s.smap else { return }
        for it in f.items ?? [] where it.group == "static" {
            guard let tr = s.tracks[it.trackId] else { continue }
            f.tr = tr
            if smap.keeps(it) && it.settled && it.roleS >= s.policy.confirmS - 1e-9 && !f.stationary {  // a confirmed danger only
                if it.mapWorld == nil { smap.locate(it) }
                tr.ghostSrc = it
                tr.ghostT0 = it.ghost ? (tr.ghostT0 ?? f.t) : nil
            } else {
                tr.ghostSrc = nil; tr.ghostT0 = nil
            }
        }
    }

    // py: engine/pipeline/stages.py:tracking_unseen
    static func trackingUnseen(_ s: RunState, _ f: FrameState) {
        let seen = f.seenTracks ?? []
        for (tid, tr) in s.tracks.items where !seen.contains(tid) {
            tr.role = "none"; tr.roleRun = 0; tr.presentRun = 0; tr.proxRun = 0
            tr.roleT0 = nil; tr.presentT0 = nil; tr.proxT0 = nil
            if let ul = tr.underLast, !tr.underFired, f.t - ul <= s.underGoneS + 1e-9 {
                tr.underFired = true  // a curb / crosswalk edge went under the user and out of view
                s.surface.noteEvidence(f.t)
            }
        }
    }
    /// World memory: where are we, and which remembered (announced) object is each item?
    // py: engine/pipeline/stages.py:memory
    static func memory(_ s: RunState, _ f: FrameState) {
        let speed: Double? = f.stationary ? 0.0
            : (s.fused != nil || s.arPose != nil ? f.egoSpeed : ((f.walkCadence ?? 0) != 0 ? (f.walkCadence ?? 0) * s.stepLen : f.egoSpeed))
        s.world.advance(f.t, f.dt, speed, f.heading, pose: s.onePose ? s.smap?.pose : nil)
        s.world.link(f.items ?? [], s.tracks, f.t)
    }

    /// Forward distance of the last image row on the centre column (the ground seen at the bottom).
    // py: engine/pipeline/glue.py:bottom_distance
    static func bottomDistance(_ ob: Observer?, _ horizon: Double, _ camH: Double, _ gh: Int, _ fpx: Double) -> Double {
        if let ob, ob.geometry {
            let d = GroundGeom.groundPoint(ob.geo, Double(ob.gh), Double(ob.gw) / 2.0, horizon, camH: ob.camH).fwd
            return d.isFinite ? d : 0.0
        }
        return camH * fpx / (max(1.0 - horizon, 1e-6) * Double(gh))
    }

    /// `(fwd, right) -> Bool`: the online map's cell there is hidden behind a building in this frame.
    // py: engine/pipeline/glue.py:hidden_fn
    static func hiddenFn(_ ob: Observer?) -> ((Double, Double) -> Bool)? {
        guard let ob, let hid = ob.rayHidden else { return nil }
        let n = ob.size, orow = ob.orow, oc = ob.oc, cell = ob.cell
        return { fwd, right in
            let r = orow - pyRoundInt(fwd / cell), c = oc + pyRoundInt(right / cell)
            return 0 <= r && r < n && 0 <= c && c < n && hid[r * n + c]
        }
    }

    /// Predictive speech: a mover with a trusted, moving world track carries its velocity in our frame (`pred_v`).
    // py: engine/pipeline/glue.py:predict_velocities
    static func predictVelocities(_ items: [Item], _ wt: WorldTracks, _ t: Double, _ theta: Double, _ pcfg: JSONValue) {
        let top = pcfg["maxMoverMps"].double ?? 12.0
        for it in items where it.group == "moving" && !it.lanePart && !it.ghost {
            guard let e = wt.trusted(it.trackId, t), !e.isStatic, hypot(e.vx, e.vy) <= top else { continue }
            let v = GroundGeom.egoFrame((0.0, 0.0, degrees(theta)), e.vx, e.vy)
            it.predV = [v.fwd, v.right]
        }
    }

    // py: engine/pipeline/stages.py:worldtracks
    static func worldtracks(_ s: RunState, _ f: FrameState) {
        f.wtOut = nil
        guard s.wtracks.on else { return }
        let t0 = CFAbsoluteTimeGetCurrent()
        let items = f.items ?? []
        var ms: [WorldTracks.Measurement] = []
        if f.keyframe {
            for it in items where !(it.lanePart || it.ghost || it.coasting) {
                let img = s.mapMode && !(it.imageDl ?? []).isEmpty ? it.imageDl : nil
                ms.append(.init(tid: it.trackId, cls: it.className, family: it.family.isEmpty ? it.label : it.family,
                                group: it.group, isStatic: RolePredicates.isStaticLike(it),
                                fwd: img?.first?.double ?? it.distanceM, right: (img?.count ?? 0) > 1 ? (img?[1].double ?? it.lateralM) : it.lateralM,
                                depth: it.fromDepth, bboxH: it.bbox.count >= 4 ? it.bbox[3] - it.bbox[1] : 0.0))
            }
        }
        let pose: (Double, Double, Double)? = s.world.theta.map { (s.world.x, s.world.y, $0) }
        let rows = s.wtracks.step(f.t, pose, ms,
                                  dBottom: bottomDistance(s.smap?.ob, s.horizon, s.settings.cameraHeightM * (f.k ?? 1.0), s.gh, s.f),
                                  hidden: hiddenFn(s.smap?.ob), predictOnly: !f.keyframe)
        f.wtOut = rows
        s.wtracks.ms.append((CFAbsoluteTimeGetCurrent() - t0) * 1000.0)
        if let smap = s.smap {  // v26.5.13: the seen movers feed the traffic layer (read by the next frame's snapshot)
            smap.wm.fusion.trafficUpdate(f.t, rows, smap.pose)
        }
        precondition((s.roles["courseSource"].string ?? "image") != "world", "roles.courseSource world is not ported")
        if s.policy.predOn, let th = s.world.theta {
            predictVelocities(items, s.wtracks, f.t, radians(th), s.policy.predCfg)
        }
    }

    // MARK: - S5 / S6: path change, speech, beeps

    // py: engine/pipeline/stages.py:egostate_pathchange
    static func egostatePathchange(_ s: RunState, _ f: FrameState) {
        let pc = (f.turned ?? false)
            || ((s.config["pathChange"]["onSurfaceChange"].bool ?? false) && f.adopted != nil && f.adopted!.old != nil)
        f.pathChange = pc
        if pc {
            s.policy.clearContext(f.t)
            if s.recalibrate {
                s.anchor?.reset()
                if s.plane {
                    s.gaitCheck = DepthScale(s.egoCfg, s.distCfg)
                } else if let d = s.dscale, d.freeze {
                    s.dscale = DepthScale(s.egoCfg, s.distCfg)
                    s.dscale!.freeze = true
                }
            }
        }
        var keys = Set<String>()
        for it in f.items ?? [] where (it.role == "context" || it.role == "danger") && RolePredicates.isStaticLike(it) {
            keys.insert(SpeechPolicy.key(it))
        }
        s.policy.observeContext(f.t, keys)
    }

    /// `blocked.mobile.freeWaitFirstS` (nil = absent or negative: off).
    // py: engine/pipeline/stages.py:_free_wait_first
    static func freeWaitFirst(_ s: RunState) -> Double? {
        guard let v = s.blkCfg["freeWaitFirstS"].double, v >= 0 else { return nil }
        return v
    }

    /// May the blockage be said yet?
    // py: engine/pipeline/stages.py:_free_ready
    static func freeReady(_ s: RunState, _ f: FrameState, _ since: Double) -> Bool {
        if let first = freeWaitFirst(s), s.policy.takeT >= f.t - since - 1e-9 { return since >= first - 1e-9 }
        return (f.blk ?? .null)["free"].truthy || since >= (s.blkCfg["freeWaitS"].double ?? 0.0) - 1e-9
    }

    /// The world point of the blockage (`f.th_`, `f.bx`, `f.by`).
    private static func blockagePoint(_ s: RunState, _ f: FrameState, _ blk: JSONValue) {
        let th = radians(s.world.theta!)
        f.thArg = th
        let cf = blk["cfwd"].double ?? 0, cr = blk["cright"].double ?? 0
        f.bx = s.world.x + sin(th) * cf + cos(th) * cr
        f.by = s.world.y + cos(th) * cf - sin(th) * cr
    }

    private static func newSpot(_ s: RunState, _ f: FrameState) -> Bool {
        guard let p = s.blkPos else { return true }
        return hypot(f.bx! - p.0, f.by! - p.1) > (s.blkCfg["sameSpotM"].double ?? 3.0)
    }

    // py: engine/pipeline/stages.py:speech
    static func speech(_ s: RunState, _ f: FrameState) {
        let items = f.items ?? []
        f.surfaceKnown = s.surface.stable != nil
            || f.t - (s.firstT ?? f.t) >= (s.config["surfaces"]["debounceSeconds"].double ?? 0) - 1e-9
        if let es = f.egoSpeed { s.policy.travelSteps += es * f.dt / s.stepLen }
        s.policy.stationary = f.stationary
        s.policy.egoU = f.egoSpeed
        if s.wfollow.on {  // v26.2.13: walls the user walks along (no phrase, no new beep episode)
            s.wfollow.advance(f.dt, f.stationary ? 0.0 : f.egoSpeed)
            s.wfollow.observe(f.t, items)
        }
        if s.policy.predMeasFloor > 0 {  // v26.2.12: the speed the static witnesses really close at
            let vmax = s.egoCfg["speedMaxMps"].double ?? 0
            let wNow = items.compactMap { it -> Double? in
                guard RolePredicates.speedWitness(it), let c = it.closing, c >= 0.0, c <= vmax else { return nil }
                return c
            }
            f.wNow = wNow
            if !wNow.isEmpty { s.measHist.append((f.t, NP.median(wNow))) }
            s.measHist = s.measHist.filter { $0.0 >= f.t - s.measWin - 1e-9 }
            s.policy.egoMeas = s.measHist.count >= 3 ? NP.median(s.measHist.map(\.1)) : nil
        }
        if s.policy.silentOn && s.wtracks.on {  // v26.5.8: "started moving" is a start measured on the world track
            var ws: [Int: Double] = [:]
            for it in items where it.group == "moving" {
                if let e = s.wtracks.trusted(it.trackId, f.t) { ws[it.trackId] = hypot(e.vx, e.vy) }
            }
            s.policy.worldSpeed = ws
        }
        s.policy.observeMovers(f.t, items, s.tracks)
        s.policy.blockedPending = nil
        f.blkEarly = false
        let blkOn = s.blkCfg["enabled"].bool ?? false
        let moving = !f.stationary && (f.egoSpeed ?? 0) != 0 && s.world.theta != nil
        if s.policy.takeOn && blkOn, let smap = s.smap, moving, !s.blkOpen,
           f.t - s.blkLastT >= (s.blkCfg["cooldownS"].double ?? 5.0) {
            f.blk = smap.blockedAhead(s.blkCfg)
            f.blkEarly = true
            if let blk = f.blk, blk != .null, blk["wideOk"].bool ?? true {
                blockagePoint(s, f, blk)
                if newSpot(s, f) { s.policy.blockedPending = (f.bx!, f.by!) }
            }
        }
        f.speech = s.policy.step(f.t, items, s.tracks, f.surfaceKnown ?? false)
        if f.speech == nil { f.speech = s.policy.awaySpeech(f.t, items) }
        if f.speech == nil { f.speech = s.policy.motionSpeech(f.t, items, s.tracks) }
        if f.speech == nil && s.policy.quietT == f.t {
            s.blkRun = 0
        } else if f.speech == nil && blkOn, let smap = s.smap, moving {
            if !(f.blkEarly ?? false) { f.blk = smap.blockedAhead(s.blkCfg) }
            let blk: JSONValue? = (f.blk == nil || f.blk == .null) ? nil : f.blk
            if let blk {
                s.blkRun = blk["kind"].string == s.blkKind ? s.blkRun + 1 : 1
            } else {
                s.blkRun = 0
            }
            if s.blkRun == 1 { s.blkStartT = f.t }
            s.blkKind = blk?["kind"].string
            if f.t - s.blkSeenT > (s.blkCfg["clearS"].double ?? 2.0) {
                s.blkOpen = false
                s.policy.blockedSpot = nil
            }
            if blk != nil { s.blkSeenT = f.t }
            if let blk, !s.blkOpen, blk["wideOk"].bool ?? true,
               (s.policy.takeT == f.t && freeWaitFirst(s) == nil)
                || (freeReady(s, f, f.t - s.blkStartT) && f.t - s.blkStartT >= (s.blkCfg["confirmS"].double ?? 0.15) - 1e-9  // v26.6.11: seconds
                    && f.t - s.blkLastT >= (s.blkCfg["cooldownS"].double ?? 5.0) && s.policy.gapOk(f.t, priority: true)) {
                blockagePoint(s, f, blk)
                if newSpot(s, f) {
                    let (steps, pred) = s.policy.blockedSteps(blk, s.stepLen, s.blkCfg)
                    let txt = s.policy.blockedText(blk, steps, s.blkCfg)
                    f.txt = txt
                    let ev = s.policy.event(f.t, "feature", txt, nil)
                    var b = JSONObject()
                    for k in ["kind", "share", "clearM", "bearingDeg", "clock", "blockClock", "endClass", "cfwd", "cright",
                              "blocker", "walkway"] {
                        if case .object(let o) = blk, let v = o[k] { b[k] = v }
                    }
                    if let pred {
                        ev["predicted"] = pred
                        b["nearM"] = blk["nearM"]
                    }
                    ev["blocked"] = .object(b)
                    f.speech = ev
                    s.blkLastT = f.t; s.blkPos = (f.bx!, f.by!); s.blkOpen = true
                    s.policy.blockedSpot = (f.bx!, f.by!)
                }
            }
        } else if f.speech != nil {
            s.blkRun = 0
        } else if blkOn {
            s.blkRun = 0
        }
        if let ev = f.speech { s.events.append(ev) }
    }

    // py: engine/pipeline/stages.py:sounds_beeps
    static func soundsBeeps(_ s: RunState, _ f: FrameState) {
        let items = f.items ?? []
        let maxSteps = s.config["tones"]["maxSteps"].double ?? (s.roles["dangerSteps"].double ?? 0)
        var beeping = items.filter {
            $0.role == "danger" && $0.collision && $0.settled && $0.roleS >= s.policy.confirmS - 1e-9 && $0.steps <= maxSteps
        }
        if s.wfollow.on {  // a wall due a beep, real or quiet, is a wall event
            for it in beeping where s.wfollow.classes.contains(it.className) && s.wfollow.candidate(f.t, it) {
                s.policy.noteWall(f.t, it)
            }
        }
        if (s.followCfg["enabled"].bool ?? false) && !beeping.isEmpty {
            beeping = beeping.filter { !followedWall($0, f.t, &s.follow, s.followCfg) }
        }
        if s.wfollow.on && !beeping.isEmpty {
            let gap = s.followCfg["gapS"].double ?? 1.5
            beeping = beeping.filter { !s.wfollow.quiet(f.t, $0, gap) }
        }
        if s.wfollow.on {
            for it in beeping where s.wfollow.classes.contains(it.className) { s.wfollow.beeped(f.t, it) }
        }
        f.beeping = beeping
        s.beepRun = beeping.isEmpty ? 0 : s.beepRun + 1
        s.beepT0 = beeping.isEmpty ? nil : (s.beepT0 ?? f.t)  // v26.6.11: the streak counts seconds
        if let b0 = s.beepT0, f.t - b0 >= (s.config["tones"]["streakS"].double ?? 0.15) - 1e-9 { s.policy.lastBeepT = f.t }
        let ids = Set(items.map(\.trackId))
        s.frameCollision.append((beeping.min { $0.steps < $1.steps }, ids))
        var nearSoft = items.filter { $0.proximity && $0.settled && $0.proxS >= s.policy.confirmS - 1e-9 }
        let hold = s.policy.sidebeepCfg["holdS"].double ?? 1.0
        if !s.policy.sideBeeps.isEmpty {  // v26.5.9 (`speech.sideBeep`): a soft beep instead of the phrase
            nearSoft += items.filter { it in
                it.settled && f.t - (s.policy.sideBeeps[it.trackId] ?? -Double.infinity) <= hold && !nearSoft.contains { $0 === it }
            }
        }
        f.nearSoft = nearSoft
        s.frameProximity.append((nearSoft.min { $0.steps < $1.steps }, ids))
    }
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
