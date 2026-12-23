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
        // S4 (X5): dscale, gait_check, anchor (DepthScale / PlaneAnchor / InitialAnchor / DepthAnchor)
        let lm = s.distCfg["depthLevelMode"]
        s.levelMode = lm.truthy ? (lm.string ?? "continuous")
            : (s.distCfg.section("levelModeByAnchor")[s.anchorMode ?? ""].string ?? (s.anchorMode == "initial" ? "freeze" : "continuous"))
        s.levelPrior = .string("ground")
        if s.anchorMode == "initial" {
            s.levelPrior = !s.settings.depthLevelPrior.isNull ? s.settings.depthLevelPrior
                : (s.distCfg["depthLevelPrior"].isNull ? .string("ground") : s.distCfg["depthLevelPrior"])
        }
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
        if s.gdOn {
            s.gdGeo = Geometry(gh: s.gh, gw: s.gw, hfovDeg: s.settings.hfovDeg, projection: s.projection,
                               camH: s.settings.cameraHeightM, lens: s.lens)
            // S4 (X5): Corrector, HorizonSigma, surf_lut (ground + depth fusion; off in the frozen config)
        }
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
        // S4 / S3 (X4, X5): lidar (LidarDepth), obj_factor / obj_lut, nl_curve, far_curve / far_reach, gcheck, planeTrack
        let sm = cnl["stepMargin"].double ?? 0.0
        if s.mobile, !s.lidarProvided || lidMode == "off", s.depthMaps != nil, sm > 0.0 {
            s.roles = widenRoles(s.roles, sm)
        }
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
        // S4 (X5): ego (Ego)
        s.surface = SurfaceTracker(s.config["surfaces"])
        s.crosswalk = CrosswalkTracker(s.config["crosswalk"])
        s.cwName = s.config["crosswalk"]["class"].string ?? "crosswalk"
        s.cwClass = s.classNames.firstIndex(of: s.cwName)
        s.cwMarks = []
        // S3-S6 (X4-X7): scale, policy (speech), world memory, holds, coast, world tracks, decision, static map,
        // beeps, blocked, mover ... are set up by their steps.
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

    // MARK: - not yet ported (no-ops)

    static func detection(_ s: RunState, _ f: FrameState) {}  // S3, X4
    static func tracking(_ s: RunState, _ f: FrameState) {}  // S3, X4
    static func depthscale(_ s: RunState, _ f: FrameState) {}  // S4, X5
    static func trackingJump(_ s: RunState, _ f: FrameState) {}  // S3, X4
    static func egostate(_ s: RunState, _ f: FrameState) {}  // S4, X5
    static func keyframePropagate(_ s: RunState, _ f: FrameState) {}  // S4, X5
    static func depthscaleReport(_ s: RunState, _ f: FrameState) {}  // S4, X5
    static func worldmapStep(_ s: RunState, _ f: FrameState) {}  // S5, X6
    static func keyframeHold(_ s: RunState, _ f: FrameState) {}  // S4, X5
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
