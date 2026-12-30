"""Run-level and per-frame state of the frame pipeline: the locals of ``run_collision`` as attributes (v26.3.0 p4-03).

``RunState`` is built once per run (the parameters, the setup values and everything carried from frame to frame);
``FrameState`` is rebuilt at the top of every frame (names assigned in the frame loop and always assigned before
they are read). Fields are listed in the order of first assignment in ``run_collision``; every default is None or a
fresh empty container.
"""

# ruff: noqa: E501

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class RunState:
    """Locals of ``run_collision`` that live for the whole run."""

    grids: Any = None
    times: Any = None
    class_names: Any = None
    config: Any = None
    settings: Any = None
    motion: Any = None
    depth: Any = None
    window: Any = None
    sounds: Any = None
    worldmap_config: Any = None
    progress: Any = None
    sensors: Any = None
    n: Any = None
    gh: Any = None
    gw: Any = None
    ids: Any = None
    f: Any = None
    geo_cfg: Any = None
    roles: Any = None
    trk: Any = None
    lane_half: Any = None
    labels: Any = None
    parked_labels: Any = None
    default_step: Any = None
    lat_off: Any = None
    ego_cfg: Any = None
    step_len: Any = None
    step_len0: Any = None
    sl_cfg: Any = None
    step_source: Any = None
    step_windows_s: Any = None
    step_info: Any = None
    gps_cfg: Any = None
    gps_scale: Any = None
    dist_cfg: Any = None
    _ah: Any = None
    anchor_horizon: Any = None
    depth_rows_frac: Any = None
    source: Any = None
    k_lens: Any = None
    lens: Any = None
    depth_t: Any = None
    depth_maps: Any = None
    lidar_in: Any = None
    lidar: Any = None
    obj_factor: Any = None
    obj_lut: Any = None
    nl_curve: Any = None  # v26.5.16 A1: no-LiDAR distance curve knots (None = off)
    far_curve: Any = None  # v26.5.21: far-range curve knots of a LiDAR pass (None = off)
    far_reach: Any = None  # v26.5.21: metres up to which ``far_curve`` is 1.0 (nearM + blendM)
    lid_cfg: Any = None
    anchor_mode: Any = None
    relative: Any = None
    plane: Any = None
    dscale: Any = None
    gait_check: Any = None
    anchor: Any = None
    level_mode: Any = None
    level_prior: Any = None
    recalibrate: Any = None
    anchor_rows: Any = None
    gd_cfg: Any = None
    obj_mode: Any = None
    gd_on: Any = None
    corrector: Any = None
    hsig: Any = None
    surf_lut: Any = None
    gcheck: Any = None
    gd_geo: Any = None
    win_bounds: Any = None
    mser: Any = None
    flow_hcum: Any = None
    sser: Any = None
    heading_source: Any = None
    mt_s: Any = None
    h_src: Any = None
    cad_s: Any = None
    stat_s: Any = None
    use_gps: Any = None
    walk_on: Any = None
    cell_scale: Any = None
    cell_keys: Any = None
    pan_deg_per_frac: Any = None
    flow_lens: Any = None
    walk_psi: Any = None
    walk_valid: Any = None
    walk_info: Any = None
    walk_label: Any = None
    walk_base: Any = None
    ar_walk: Any = None
    hcum_s: Any = None
    gst: Any = None
    ego: Any = None
    surface: Any = None
    crosswalk: Any = None
    cw_name: Any = None
    cw_class: Any = None
    cw_marks: Any = None
    scale: Any = None
    policy: Any = None
    world: Any = None
    coast: Any = None
    hold: Any = None  # v26.5.3: engine.tracking.hold.NearHold
    thin_pole: Any = None  # v26.5.8: roles.thinPole resolved for this rig
    hold_surf: Any = None
    side_on: Any = None
    pb_on: Any = None
    pb_cfg: Any = None
    pb_counts: Any = None
    pb_log: Any = None
    wtracks: Any = None
    wt_course: Any = None  # v26.4.7: image track id -> (seconds, signed lateral m, onCourse) of the previous frame
    decision: Any = None  # v26.4.8: engine.decision.DecisionPass (its ``on`` is False under rule / fallback)
    wt_rows: Any = None  # v26.4.8: image track id -> world-track features of the previous frame (decision learned)
    _op: Any = None
    fused: Any = None  # v26.4.4: engine.position.fuse output per frame (poseSource fused) or None
    pose_info: Any = None
    pose_source: Any = None
    pose_eff: Any = (
        None  # v26.6.7: "arkit" when the ARKit pose gives the heading / speed of this run, else "legacy" (or "fused")
    )
    h_source: Any = None  # v26.6.9: depth.cameraHeight.source ("lidar" default), set in setup
    arfloor: Any = None  # v26.6.9: egosignals.arfloor.ARFloorHeight (sources that read the ARKit floor), else None
    ar_track: Any = (
        None  # v26.6.7: engine.egosignals.arpose.ARPoseTrack (Swift RunState.arPose), None = the gyro / cadence pose
    )
    ar_src: Any = None  # the (arpose_t, arpose, arpose_tracking) arrays the track is fed from (the full run)
    ar_cut: Any = (
        None  # the sensor cutoff of the current frame (video clock), set per frame by CausalRunner; None = t + lead
    )
    ar_off: Any = None  # the heading offset (pipeline heading - ARKit yaw) of the current ARKit segment
    ar_seg: Any = None
    ar_last: Any = None  # the last heading given and the legacy heading of that frame: the bridge across a gap
    ar_last_leg: Any = None
    arkit_pan: Any = None  # v26.7.0 (HKA26.4 26.4.11): the tracking pan comes from the ARKit yaw (set by CausalRunner, ``arkit_live``)
    ar_pan_last: Any = None  # (ARKit heading deg, segment) of the last frame that had a normal pose
    ar_pan_cum: Any = (
        None  # the cumulative pan heading (deg) the tracker differences, as ``flow_hcum`` is for the image pan
    )
    ar_pan_prev_t: Any = None
    plane_fit_off: Any = (
        None  # v26.7.0 (HKA26.4 26.4.14): no plane fit (a live run with LiDAR: LiDAR's scale replaces the anchor)
    )
    smap: Any = None
    map_ms: Any = None
    jump_cfg: Any = None
    stable_s: Any = None
    follow_cfg: Any = None
    follow: Any = None
    wfollow: Any = None
    pass_cfg: Any = None
    full_all: Any = None
    mover: Any = None
    blk_cfg: Any = None
    blk_run: Any = None
    blk_last_t: Any = None
    blk_pos: Any = None
    blk_kind: Any = None
    blk_seen_t: Any = None
    blk_open: Any = None
    blk_start_t: Any = None  # v26.5.8: when the blockage in view was first seen
    meas_hist: Any = None
    meas_win: Any = None
    reset_classes: Any = None
    tree_cfg_run: Any = None
    src_cfg: Any = None
    map_mode: Any = None
    src_counts: Any = None
    under_rows: Any = None
    under_gone_s: Any = None
    under_min_w: Any = None
    tracks: Any = None
    next_id: Any = None
    next_lane_part_id: Any = None
    prev_group: Any = None
    prev_left: Any = None
    prev_right: Any = None
    horizon: Any = None
    h_state: Any = None
    hz_cfg: Any = None
    hz_source: Any = None
    hz_off: Any = None
    hz_abs: Any = None  # v26.5.7: the absolute gravity horizon is on (mobile rig)
    tilt: Any = None  # v26.5.7: the tilted pinhole ground geometry is on (mobile rig, depth distances)
    tilt_features: Any = (
        None  # v26.5.7: ground features (crosswalk, curb, pothole) keep the tilted ground distance on a phone
    )
    roll_on: Any = (
        None  # v26.5.7: the roll the ground geometry undoes (ego.rollCorrect, or mobileRollCorrect on a mobile rig)
    )
    raws: Any = None
    last_estimate_t: Any = None
    first_t: Any = None
    frames_out: Any = None
    frame_collision: Any = None
    frame_proximity: Any = None
    events: Any = None
    prev_t: Any = None
    beep_run: Any = None
    beep_t0: Any = None
    people_classes: Any = None
    last_hard_pan_t: Any = None
    prev_heading: Any = None
    held_speed: Any = None
    held_t: Any = None
    ego_hist: Any = None
    ego_hist_t0: Any = None
    c_source: Any = None
    depth_scale_source: Any = None
    tone_events: Any = None
    episodes: Any = None
    version: Any = None
    hazards_doc: Any = None
    ref_s: Any = None  # v26.6.11: perception.refFrameS (the interval the per-frame EMAs were tuned for)
    kf_every: Any = None  # v26.4.9: perception.keyframeEvery (1 = every tick is a keyframe)
    kf_xy: Any = None  # v26.4.9: our own dead-reckoned position (x east, y north) for the item propagation
    kf_th: Any = None  # ... and heading (deg)
    kf_pose: Any = None  # ... (x, y, heading) at the last keyframe
    kf_t: Any = None  # ... its time
    kf_items: Any = None  # ... its measured items (copies)
    kf_hold: Any = None  # ... the frame values the skipped perception stages leave (``keyframe.HELD_FIELDS``)


@dataclass
class FrameState:
    """Locals of ``run_collision`` assigned inside the frame loop, rebuilt for every frame."""

    i: Any = None  # the frame index (the loop variable ``i``), set in the preamble so that the stages can read it
    t: Any = None
    dt: Any = None
    grid: Any = None
    region: Any = None
    group: Any = None
    adopted: Any = None
    raw: Any = None
    warm: Any = None
    target: Any = None
    step: Any = None
    max_step: Any = None
    a_b: Any = None
    cadence: Any = None
    heading: Any = None
    flow_heading: Any = None
    stationary: Any = None
    ego_sens: Any = None
    ego_pose: Any = None
    mt: Any = None
    cad: Any = None
    hcum: Any = None
    stat: Any = None
    j: Any = None
    pitch_now: Any = None
    walk_yaw: Any = None
    walk_src: Any = None
    ground_visible: Any = None
    hold_pose: Any = None
    roll_now: Any = None
    walk_cadence: Any = None
    _roll: Any = None
    g_now: Any = None
    cw_change: Any = None
    k: Any = None
    geo: Any = None
    dmap: Any = None
    lid_scale: Any = None
    lid_out: Any = None
    items: Any = None
    a_hz: Any = None
    a_raw: Any = None
    a_cells: Any = None
    pan_shift: Any = None
    matches: Any = None
    tid: Any = None
    tr: Any = None
    min_span: Any = None
    raw_closing: Any = None
    a_c: Any = None
    d_s: Any = None
    a_t: Any = None
    wit: Any = field(default_factory=list)
    r: Any = None
    prior_c: Any = None
    level: Any = None
    a_now: Any = None
    ds: Any = None
    dc_rep: Any = None
    sig_rows: Any = None
    sc_total: Any = None
    walls: Any = None
    d_use: Any = None
    y_l: Any = None
    raw_c: Any = None
    d_before: Any = None
    d_before_t: Any = None
    depth_distances: Any = None
    ego_speed: Any = None
    ego_win: Any = None
    ego_motion: Any = None
    ego_settled: Any = None
    turned: Any = None
    depth_scale_out: Any = None
    corridor_out: Any = None
    frame_in: Any = None
    seen_now: Any = None
    g: Any = None
    real: Any = None
    span: Any = None
    valid: Any = None
    c_rate: Any = None
    along: Any = None
    tau: Any = None
    base: Any = None
    weak_lost: Any = None
    df: Any = None
    df_t: Any = None
    seen_tracks: Any = None
    wt_out: Any = None
    _t_wt: Any = None
    path_change: Any = None
    surface_known: Any = None
    w_now: Any = None
    speech: Any = None
    blk: Any = None
    blk_early: Any = None  # v26.5.9: the blockage was computed before the speech policy ran (``speech.blockedTake``)
    th_: Any = None
    bx: Any = None
    by: Any = None
    txt: Any = None
    beeping: Any = None
    near_soft: Any = None
    speed_known: Any = None
    keyframe: Any = None  # v26.4.9: this tick runs the perception stages (always True at keyframeEvery 1)
