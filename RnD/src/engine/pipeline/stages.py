"""The stage functions of the frame loop: ``setup`` (everything before the loop), stages 1-24 and ``finish`` (v26.3.0 p4-04, p4-05).

Each stage is the verbatim block of ``run_collision`` between two boundaries of audit 3.2, as a function
``(s: RunState, f: FrameState) -> None``; ``STAGES`` lists them in execution order with the ``RunState`` /
``FrameState`` attributes each one reads and writes (derived from its AST; a test keeps the two in step).
"""

# ruff: noqa: E501
from __future__ import annotations

import math
import os
import time
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

import numpy as np

from engine import worldmap as wmap
from engine.core import cells as _cells
from engine.core import distfuse, groundgeom
from engine.core.classes import (
    resolve_class_ids,
)
from engine.core.clock import (
    bearing_deg,
    clock_from_bearing,
    clock_quarter,
    ema_weight,
    pan_from_bearing,
)
from engine.core.clock import (
    clock_text as _clock_text,
)
from engine.core.geom import (
    Box,
    focal_px,
    steps_to,
)
from engine.core.geom import (
    round_opt as _r,
)
from engine.core.groundgeom import (
    frame_geometry as _frame_geometry,
)
from engine.core.groundgeom import (
    ground_dist as _ground_dist,
)
from engine.core.groundgeom import (
    ground_visible_from_m,
)
from engine.core.groundgeom import (
    walking_axis_offset_m as _walking_axis_offset_m,
)
from engine.core.lens import Lens, lens_for
from engine.core.log import (
    log as _log,
)
from engine.core.settings import (
    HORIZON_HOLD_S,
    MIN_TRACK_AGE_S,
    WARMUP_S,
    phone_height_prior,
)
from engine.core.types import (
    LANE_PART_ID_BASE,
    Region,
)
from engine.core.types import (
    Track as _Track,
)
from engine.core.types import (
    trusted_track as _trusted_track,
)
from engine.decision import features as decision_features
from engine.decision import runtime as decision_mod
from engine.depthscale import lidar as _lidar
from engine.depthscale.anchors import (
    DepthAnchor as _DepthAnchor,
)
from engine.depthscale.anchors import (
    InitialAnchor as _InitialAnchor,
)
from engine.depthscale.anchors import (
    PlaneAnchor as _PlaneAnchor,
)
from engine.depthscale.anchors import (
    ground_anchor as _ground_anchor,
)
from engine.depthscale.anchors import (
    plane_fit as _plane_fit,
)
from engine.depthscale.nolidar import curve_factor, far_factor, parse_curve, resolve_anchor
from engine.depthscale.scale import (
    DepthScale as _DepthScale,
)
from engine.depthscale.scale import (
    GroundCheck as _GroundCheck,
)
from engine.depthscale.scale import (
    ground_depth_distance as _ground_depth_distance,
)
from engine.depthscale.scale import (
    item_depth_m as _item_depth_m,
)
from engine.detection.items import (
    detect_items,
)
from engine.egosignals import foe as _foe
from engine.egosignals import imu
from engine.egosignals.arfloor import ARFloorHeight
from engine.egosignals.arpose import ARPoseTrack
from engine.egosignals.arwalk import ARTravelYaw
from engine.egosignals.cadence import hold_last
from engine.egosignals.series import (
    NoImuError,
)
from engine.egosignals.series import (
    flow_pan as _flow_pan,
)
from engine.egosignals.series import (
    gps_at as _gps_at,
)
from engine.egosignals.series import (
    heading_device as _heading_device,
)
from engine.egosignals.series import (
    sensor_heading as _sensor_heading,
)
from engine.egosignals.series import (
    sensor_series as _sensor_series,
)
from engine.egostate.ego import (
    Ego as _Ego,
)
from engine.gait.nogps import median_cadence as _median_cadence
from engine.gait.nogps import no_gps_step as _no_gps_step
from engine.gait.scale import (
    GpsSpeedScale,
)
from engine.gait.scale import (
    Scale as _Scale,
)
from engine.groundfuse import Corrector, HorizonSigma
from engine.memory.world import (
    WorldMemory as _WorldMemory,
)
from engine.motion.own import (
    OwnMotion as _OwnMotion,
)
from engine.motion.state import (
    motion_state as _motion_state,
)
from engine.motion.state import (
    robust_speed as _robust_speed,
)
from engine.output.hazards import (
    hazard_json as _hazard_json,
)
from engine.output.hazards import (
    lane_polygon as _lane_polygon,
)
from engine.output.hazards import (
    region_rows as _region_rows,
)
from engine.pipeline import keyframe
from engine.pipeline.glue import (
    LAST_WORLD_TRACKS_MS,
)
from engine.pipeline.glue import (
    apply_decision as _apply_decision,
)
from engine.pipeline.glue import (
    bottom_distance as _bottom_distance,
)
from engine.pipeline.glue import (
    hidden_fn as _hidden_fn,
)
from engine.pipeline.glue import (
    predict_velocities as _predict_velocities,
)
from engine.pipeline.glue import (
    world_courses as _world_courses,
)
from engine.pipeline.state import FrameState, RunState
from engine.position import fuse as pos_fuse
from engine.position import steps as pos_steps
from engine.roles.roles import (
    approach_in_zone,
)
from engine.roles.roles import (
    assign_role as _assign_role,
)
from engine.roles.roles import (
    is_static_like as _is_static_like,
)
from engine.roles.roles import (
    not_approaching as _not_approaching,
)
from engine.roles.roles import (
    pole_like as _pole_like,
)
from engine.roles.roles import (
    sideways_mps as _sideways_mps,
)
from engine.roles.roles import (
    speed_witness as _speed_witness,
)
from engine.sounds.tones import (
    resolve_sounds,
)
from engine.sounds.tones import (
    tone_events as _tone_events,
)
from engine.speech.policy import (
    SpeechPolicy,
)
from engine.speech.walls import (
    WallFollow as _WallFollow,
)
from engine.speech.walls import (
    followed_wall as _followed_wall,
)
from engine.speech.walls import (
    passing_close as _passing_close,
)
from engine.surface.horizon import (
    HorizonAbsolute,
    estimate_horizon,
)
from engine.surface.region import (
    map_surface_group,
    seed_share,
    walking_region,
)
from engine.surface.region import (
    smooth_bounds as _smooth_bounds,
)
from engine.surface.trackers import (
    CrosswalkTracker as _CrosswalkTracker,
)
from engine.surface.trackers import (
    SurfaceTracker as _SurfaceTracker,
)
from engine.surface.trackers import (
    seed_fraction as _seed_fraction,
)
from engine.tracking.coast import (
    Coast as _Coast,
)
from engine.tracking.hold import (
    NearHold as _NearHold,
)
from engine.tracking.hold import (
    mode_on as _mode_on,
)
from engine.tracking.match import (
    match as _match,
)
from engine.tracking.relink import (
    relink as _relink,
)
from engine.tracking.velocity import (
    closing_mps as _closing_mps,
)
from engine.tracking.velocity import (
    cross_velocity as _cross_velocity,
)
from engine.tracking.velocity import (
    depth_closing as _depth_closing,
)
from engine.tracking.velocity import (
    lateral_velocity as _lateral_velocity,
)
from engine.worldmap import config as wm_config
from engine.worldmap.source import (
    map_source as _map_source,
)
from engine.worldmap.staticmap import (
    StaticMap as _StaticMap,
)
from engine.worldmap.staticmap import (
    mute_solid as _mute_solid,
)
from engine.worldtracks import learned as wt_learned
from engine.worldtracks import tracks as wt_mod

if TYPE_CHECKING:
    from collections.abc import Callable

    from engine.core.types import Item

# v26.4.10: the learned walking speed is a release of HackEye-Models (``HACKEYE_STEPS_MODEL`` overrides); a missing file = ``rule``.
DEFAULT_STEPS_MODEL = "/hackeye-models/Steps-HackEye26.4.4.json"


@dataclass(frozen=True)
class Stage:
    """One registered stage: its name, the state attributes it reads / writes, its config section and its function."""

    name: str
    reads: tuple[str, ...]
    writes: tuple[str, ...]
    config_section: str | None
    fn: Callable[[RunState, FrameState], None]


def _fused_pose(s: RunState) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    """v26.4.4 (``ego.poseSource`` fused): ``engine.position.fuse.run`` over the whole clip's frame times (causal: the
    estimate of frame i uses only samples up to its time). Returns (the filter output or None, the
    ``hazards.json settings.ego`` info)."""
    want = str(s.ego_cfg.get("speedModel", "rule"))
    info: dict[str, Any] = {
        "poseSource": "fused",
        "poseSourceEffective": "legacy",
        "speedModel": want,
        "speedModelEffective": "rule",
    }
    sens = s.sser["s"]
    if "gyro" not in sens or len(sens.get("gyro_t", ())) < 2 or s.n < 2:
        info["fallback"] = "no sensors"
        return None, info
    mt = np.asarray(s.mt_s, dtype=float)
    j = np.clip(np.searchsorted(mt, s.times), 0, len(mt) - 1)
    j = np.where((j > 0) & (np.abs(mt[np.maximum(j - 1, 0)] - s.times) < np.abs(mt[j] - s.times)), j - 1, j)
    cad = np.asarray(s.cad_s, dtype=float)[j]
    stat = np.asarray(s.stat_s, dtype=bool)[j]
    speed: Any = None
    if want == "learned":
        try:
            model = pos_steps.load_model(os.environ.get("HACKEYE_STEPS_MODEL") or DEFAULT_STEPS_MODEL)
            h = s.settings.user_height_m
            h = float(h) if h is not None else float((s.config.get("body") or {}).get("defaultUserHeightM", 1.78))
            x = pos_steps.window_features(
                sens,
                s.times,
                cad,
                h,
                s.settings.camera_location == "head",
                window_s=float(model.get("windowS", pos_steps.WINDOW_S)),
            )
            speed = pos_steps.walking_speed(model, x, stat)
            info["speedModelEffective"] = "learned"
        except (OSError, ValueError, KeyError) as e:
            info["speedModelFallback"] = f"{type(e).__name__}: {e}"
    if speed is None:
        speed = np.where(stat, 0.0, cad * s.step_len)
    speed = hold_last(s.times, np.asarray(speed, dtype=float), float(s.ego_cfg["cadenceWindowSeconds"]))
    out = pos_fuse.run(s.times, sens, cad, stat, speed, s.ego_cfg.get("position"))
    info["poseSourceEffective"] = "fused"
    info["fuse"] = {"counts": out["info"]["counts"], "gpsOriginDeg": out["info"]["gpsOriginDeg"]}
    return out, info


_MARGIN_KEYS = ("dangerSteps", "movingDangerSteps", "approachDangerSteps", "proximitySteps")


def widen_roles(roles: dict[str, Any], margin: float) -> dict[str, Any]:
    """v26.5.16 (A5): a copy of ``roles`` whose warning reach keys are x ``1 + margin`` (the no-LiDAR distance uncertainty)."""
    out = dict(roles)
    for k in _MARGIN_KEYS:
        if k in out:
            out[k] = out[k] * (1.0 + margin)
    return out


def ego_series(s: RunState, gps_step: bool = True, cad_dt: float | None = None) -> None:
    """The ego series of the motion track and the sensors (part of ``setup``; ``CausalRunner`` calls it again per frame): flow / IMU
    cadence, stationary, heading, the GPS step length. ``gps_step`` False skips the GPS step length (a whole-run median).
    ``cad_dt``: the cadence resampling step fixed by the run-anchored series (v26.7.0; default the median step of the grid).
    Mirrors Swift ``Stages.egoSeries``."""
    pan = _flow_pan(s.motion, s.settings.hfov_deg, s.flow_lens)
    s.pan_deg_per_frac = (
        float(s.settings.hfov_deg) if s.flow_lens is None else math.degrees(s.flow_lens.w / s.flow_lens.fx)
    )  # degrees of image pan per image width of shift
    s.flow_hcum = (
        None if pan is None else pan[1]
    )  # the image pan the track matching needs (v26.6.4: the flow heading is gone)
    s.sser = _sensor_series(
        s.sensors, None if pan is None else pan[0], s.times, s.ego_cfg, s.settings.hfov_deg, cad_dt=cad_dt
    )
    if s.sser is None:
        raise NoImuError(
            "This recording carries no usable IMU (a gyroscope and an accelerometer with enough samples): "
            "a run needs the phone's own sensors."
        )
    s.mt_s = s.sser["mt"]
    s.h_src = s.ego_cfg.get("headingSource", "auto")
    s.cad_s, s.stat_s = s.sser["cad"], s.sser["stat_imu"]
    s.heading_source = "imu"
    _sensor_heading(s.sser, s.stat_s, s.ego_cfg)
    if "heading_dev" in s.sser and _heading_device(s.h_src, s.sser, s.ego_cfg):
        # v26.5.1: the phone's own fused attitude (CoreMotion q / headingDeg): only its changes are used, unwrapped
        s.use_gps = False
        s.hcum_s, s.heading_source = s.sser["heading_dev"], "device"
    else:
        # v26.2.12: "auto" and "imu" are the gyro heading WITH the slow GPS course correction (ego.gps.course) -- the resolved label says
        # "imu+gps" when at least one GPS update was applied; "gyro" is the pure gyro heading (label "imu")
        s.use_gps = (
            s.h_src != "gyro"
            and bool((s.ego_cfg.get("gps") or {}).get("course", True))
            and bool((s.ego_cfg.get("gps") or {}).get("enabled", True))
            # v26.5.1: a phone's 1 Hz GPS course bent the heading ~24 deg over a walk: off unless ``gps.mobileCourse``
            and bool((s.ego_cfg.get("gps") or {}).get("mobileCourse", False))
        )
        s.hcum_s = s.sser["heading_gps"] if s.use_gps else s.sser["heading_imu"]
        s.heading_source = "imu+gps" if s.use_gps and s.sser["info"].get("gpsUpdates") else "imu"
    s.mser = (s.mt_s, s.cad_s, s.hcum_s, s.stat_s)
    # v26.2.12 (O18): the step length from the GPS (median of GPS speed / step cadence over the moving, good-fix samples); a typed one wins
    if gps_step and s.sl_cfg.get("source", "auto") == "auto" and not getattr(s.settings, "step_length_user", False):
        s.gst = imu.gps_step_length(
            s.sser["s"], s.mt_s, s.cad_s, s.stat_s, {**(s.ego_cfg.get("gps") or {}), **s.sl_cfg}
        )
        if s.gst is not None:
            s.step_len = s.step_len0 = s.gst["stepM"]
            s.gps_scale = None  # the slow GPS speed scale would count the same correction twice
            s.step_source, s.step_windows_s = "gps", round(s.gst["windowsS"], 1)
            s.step_info = {k: round(v, 3) if isinstance(v, float) else v for k, v in s.gst.items()}


_FREEZE_SKIP = True  # v26.7.0 (HKA26.4 26.4.2): no plane fit once the anchor is frozen (exact; False only in the test that proves it)


def walking_frame(s: RunState) -> None:
    """The walking frame (FOE or GPS yaw) over the series (part of ``setup``; ``CausalRunner`` calls it again per frame). Mirrors Swift
    ``Stages.walkingFrame``."""
    s.walk_on = False
    s.walk_psi = s.walk_valid = None
    wf = str(s.ego_cfg.get("walkingFrame", "camera"))
    if wf not in ("auto", "camera", "foe", "gps", "arkit"):
        raise ValueError(f"ego.walkingFrame must be 'auto', 'camera', 'foe', 'gps' or 'arkit', not {wf!r}")
    # v26.5.3: "foe" = the focus-of-expansion estimator, "gps" = v26.5.1's GPS course minus the device heading; "auto"
    # = "foe" when ``ego.foe.auto`` is true (the plan's accept test: shipped false, see DECISIONS), else "gps"
    wf_kind = ("foe" if (s.ego_cfg.get("foe") or {}).get("auto", False) else "gps") if wf == "auto" else wf
    s.walk_label = s.walk_base = "gps"
    assert s.sser is not None  # ``ego_series`` raises without the IMU series
    # v26.6.10: "arkit" = the ARKit travel bearing minus the camera yaw (``ARTravelYaw``, per frame); "auto" = the ARKit one when the recording
    # has ``arpose``, the FOE / GPS rule where it has no value (before the first estimate, after the hold). The estimator persists across
    # the ``CausalRunner`` refreshes (its track and observations are per frame); the series below stay the fallback.
    ar_cfg = s.ego_cfg.get("arkitWalk") or {}
    if (wf == "arkit" or (wf == "auto" and ar_cfg.get("auto", False))) and s.ar_walk is None:
        # "auto" takes the ARKit direction only with ``ego.arkitWalk.auto`` (shipped false: the app has no such source, its "auto" is the FOE)
        ar = ARTravelYaw(ar_cfg)
        ar.set_source(s.sensors)
        if wf == "arkit" or ar.available:
            s.ar_walk = ar
    if wf == "arkit":
        wf_kind = "none"
    if wf_kind == "foe":
        s.walk_on = True
        s.walk_label = "foe"
        s.walk_psi, s.walk_valid, s.walk_info = _foe.walking_yaw_foe(
            s.mt_s,
            (s.motion or {}).get("foe"),
            s.lens,
            s.sser["heading_imu"],
            s.sser.get("stat_imu"),
            s.ego_cfg.get("foe") or {},
        )
    elif wf_kind == "gps":
        s.walk_on = True
        if "heading_dev_abs" in s.sser:
            s.walk_psi, s.walk_valid, s.walk_info = imu.walking_yaw(
                s.sser["s"],
                s.mt_s,
                s.sser["heading_dev_abs"],
                {**(s.ego_cfg.get("gps") or {}), **(s.ego_cfg.get("walkYaw") or {})},
            )
        else:
            s.walk_psi, s.walk_valid = np.zeros(len(s.mt_s)), np.zeros(len(s.mt_s), dtype=bool)
            s.walk_info = {"observations": 0, "estimates": 0, "medianDeg": 0.0, "iqrDeg": 0.0}
    s.walk_base = s.walk_label if wf_kind != "none" else None
    if s.ar_walk is not None:
        if not s.walk_on:  # "arkit": no fallback series
            s.walk_on = True
            s.walk_psi, s.walk_valid = np.zeros(len(s.mt_s)), np.zeros(len(s.mt_s), dtype=bool)
            s.walk_info = {"observations": 0, "estimates": 0, "medianDeg": 0.0, "iqrDeg": 0.0}
        s.walk_label = "arkit"


def setup(
    grids: Any,
    times: Any,
    class_names: Any,
    config: Any,
    settings: Any,
    motion: Any,
    depth: Any,
    window: Any,
    sounds: Any,
    worldmap_config: Any,
    progress: Any,
    sensors: Any,
    lidar: Any = None,
) -> RunState:
    """The setup block of ``run_collision`` (everything before the frame loop): builds, fills and returns the run state ``s``."""
    s = RunState()
    s.grids = grids
    s.times = times
    s.class_names = class_names
    s.config = config
    s.settings = settings
    s.motion = motion
    s.depth = depth
    s.window = window
    s.sounds = sounds
    s.worldmap_config = worldmap_config
    s.progress = progress
    s.sensors = sensors
    s.lidar_in = lidar
    if s.worldmap_config is None:
        s.worldmap_config = wm_config.default_config_loader()
    s.grids = np.asarray(s.grids)
    s.times = np.asarray(s.times, dtype=float)
    s.n, s.gh, s.gw = s.grids.shape
    s.ids = resolve_class_ids(s.config, s.class_names)
    # v26.5.1: a calibrated lens (source K, pinhole) from the settings, scaled to the grid; None = the hfov-only maths
    s.k_lens = getattr(s.settings, "lens", None)
    if s.k_lens is not None:
        s.k_lens = lens_for(s.k_lens, s.settings.hfov_deg, s.gw, s.gh)
    s.f = focal_px(s.gw, s.settings.hfov_deg, s.k_lens)
    # v26.5.3 (2.3c): the grid-cell thresholds of the rules are cells of the reference lens (``core/cells.py``); the phone converts them
    # with its own lens (same angles, same metres).
    # v26.5.5: the phone's camera height prior (no LiDAR only; a LiDAR run measures its own height)
    _lid_mode = str(((s.config.get("depth") or {}).get("lidar") or {}).get("mode", "auto"))
    _cnl = (s.config.get("calibration") or {}).get("noLidar") or {}  # v26.5.16 A3
    s.settings = phone_height_prior(
        s.settings,
        s.lidar_in is not None and _lid_mode != "off",
        float(_cnl.get("heightScale", 1.0)),
        float(_cnl.get("heightOffsetM", 0.0)),
    )
    s.cell_scale = _cells.scale_for(
        s.k_lens if s.k_lens is not None else Lens.from_hfov(s.settings.hfov_deg, s.gw, s.gh),
        (s.config.get("cells") or {}).get("mode", "mobile"),
    )
    s.config, s.cell_keys = _cells.converted_config(s.config, s.cell_scale)
    s.geo_cfg, s.roles, s.trk = s.config["geometry"], s.config["roles"], s.config["tracking"]
    s.lane_half = s.geo_cfg["laneHalfWidthM"]
    s.labels = s.config.get("spokenLabels", {})
    s.parked_labels = s.config.get("parkedLabels", {})
    s.default_step = s.geo_cfg["defaultStepLengthM"]
    s.lat_off = _walking_axis_offset_m(s.settings)
    s.ego_cfg = s.config["ego"]
    # steps and the gait calibration use this step length: the per-recording value overrides the prior
    s.step_len = (
        s.settings.step_length_m
        if s.settings.step_length_m is not None
        else float(s.ego_cfg.get("priorStepLengthM", s.default_step))
    )
    s.step_len0 = s.step_len
    s.sl_cfg = s.ego_cfg.get("stepLength") or {}
    s.step_source = "user" if getattr(s.settings, "step_length_user", False) else "prior"
    s.step_windows_s = 0.0
    s.step_info = None
    s.gps_cfg = s.ego_cfg.get("gps") or {}
    s.gps_scale = (
        GpsSpeedScale(s.gps_cfg) if (s.gps_cfg.get("enabled", True) and s.gps_cfg.get("speedScale", False)) else None
    )

    s.dist_cfg = s.config.get("distance", {})
    # anchor horizon: "estimated" (the frame's smoothed horizon), "fixed" (the mount preset's), or a row fraction
    s._ah = s.dist_cfg.get("anchorHorizon", "estimated")
    s.anchor_horizon = (
        s.settings.horizon_default if s._ah == "fixed" else float(s._ah) if isinstance(s._ah, (int, float)) else None
    )
    s.depth_rows_frac = float(s.dist_cfg.get("depthLowestRowsFrac", 0.25))
    s.source = getattr(s.settings, "distance_source", "ground")
    s.lens = s.k_lens if s.k_lens is not None else Lens.from_hfov(s.settings.hfov_deg, s.gw, s.gh)
    s.depth_t = s.depth_maps = None
    s.anchor_mode = None
    if s.depth is not None:
        s.anchor_mode = s.depth.get("anchor") or (
            "per-frame" if s.depth.get("units", "metric") == "relative" else "none"
        )
        # v26.5.21 (``hkm``): plane + LiDAR when a LiDAR is read, else the plain metric map
        _lid_read = bool(s.lidar_in is not None and _lid_mode != "off")
        s.anchor_mode = resolve_anchor(s.anchor_mode, _lid_read)
        if s.anchor_mode not in ("per-frame", "initial", "plane", "none"):
            s.anchor_mode = "none"
    s.relative = s.anchor_mode in ("per-frame", "initial", "plane")  # anchored on the ground (else plain metric metres)
    s.plane = s.anchor_mode == "plane"  # scale from the ground plane + camera height; no gait level (gait is a check)
    s.dscale = _DepthScale(s.ego_cfg, s.dist_cfg) if s.relative else None
    s.gait_check = _DepthScale(s.ego_cfg, s.dist_cfg) if s.plane else None
    s.anchor = (
        (
            _PlaneAnchor(s.dist_cfg, s.settings.camera_height_m)
            if s.plane
            else _InitialAnchor(s.dist_cfg)
            if s.anchor_mode == "initial"
            else _DepthAnchor(s.dist_cfg)
        )
        if s.relative
        else None
    )
    # level c (``_DepthScale``): mode "continuous" | "freeze", and the prior used before its first estimate.
    # The prior (number | "ground") only applies to the initial anchor; per-frame depth borrows the ground k.
    s.level_mode = s.dist_cfg.get("depthLevelMode") or s.dist_cfg.get("levelModeByAnchor", {}).get(
        s.anchor_mode, "freeze" if s.anchor_mode == "initial" else "continuous"
    )
    s.level_prior = "ground"
    if s.anchor_mode == "initial":
        s.level_prior = (
            s.settings.depth_level_prior
            if getattr(s.settings, "depth_level_prior", None) is not None
            else s.dist_cfg.get("depthLevelPrior", "ground")
        )
    if s.dscale is not None:
        s.dscale.freeze = s.level_mode == "freeze"
    s.recalibrate = s.anchor_mode in ("initial", "plane") and bool(s.dist_cfg.get("recalibrateOnPathChange", False))
    s.anchor_rows = float(s.trk["motionMinRowsBelowHorizon"])
    # v26.2.3: ground ray + depth (distance.objectDistance / useHorizon); active for depth distances with the horizon on
    s.gd_cfg = distfuse.settings(s.dist_cfg)
    s.obj_mode = distfuse.resolved_mode(
        getattr(s.settings, "object_distance", "depth"), getattr(s.settings, "use_horizon", True)
    )
    s.gd_on = s.source == "depth" and s.depth is not None and s.obj_mode != "depth"
    s.corrector = s.hsig = s.surf_lut = None
    if s.gd_on:
        s.gd_geo = groundgeom.Geometry(s.gh, s.gw, s.settings.hfov_deg, s.settings.camera_height_m, s.lens)
        s.corrector = Corrector(s.gd_cfg, s.gd_geo)
        s.hsig = HorizonSigma(s.gd_cfg, s.gh)
        s.surf_lut = (
            wmap.class_kinds(
                s.worldmap_config if s.worldmap_config is not None else wmap.load_config(), list(s.class_names)
            )
            == wmap.KIND_SURFACE
        )
    if s.depth is not None and len(s.depth["t"]):
        s.depth_t = np.asarray(s.depth["t"], dtype=float)
        s.depth_maps = s.depth["depth"]

    s.win_bounds = (0.0, 1.0)
    if s.window is not None:
        s.win_bounds = (s.window["c0"] / s.gw, (s.window["c0"] + s.window["cols"]) / s.gw)
    # v26.5.3: the flow heading is the lens bearing of the image shift (a K lens); the hfov-only lens keeps ``dx * hfov``
    s.flow_lens = s.k_lens if s.cell_scale.on else None  # (``cells.mode`` false = the hfov maths)
    ego_series(s)
    # v26.5.17 (W1, ``calibration.noGps``): a phone WITHOUT a GPS (real or simulated) has only the prior step (ratio x height); the
    # keys (default null = off) replace the ratio and / or add a cadence term (the run's own median walking cadence)
    _cng = (s.config.get("calibration") or {}).get("noGps") or {}
    if (
        s.step_source == "prior"
        and (_cng.get("stepRatio") is not None or _cng.get("cadenceSlope") is not None)
        and len(s.sensors.get("gps_t", ())) < 10
        and s.sl_cfg.get("source", "auto") == "auto"
        and not getattr(s.settings, "step_length_user", False)
    ):
        _ng = _no_gps_step(
            _cng,
            getattr(s.settings, "user_height_m", None),
            getattr(s.settings, "step_ratio", None),
            _median_cadence(s.mser[1], s.mser[3], float(s.sl_cfg.get("minCadenceHz", 1.0))),
            (float(s.sl_cfg.get("rangeM", [0.5, 1.1])[0]), float(s.sl_cfg.get("rangeM", [0.5, 1.1])[1])),
        )
        if _ng is not None:
            s.step_len = s.step_len0 = _ng
            s.step_source = "noGps"
    # v26.5.1 (user Q1): the walking frame. ``ego.walkingFrame`` "auto" = "foe" | "gps" (the phone's host IMU), "camera" =
    # the lane, the clock and "ahead" follow the camera axis. psi_w comes from the GPS course and the
    # phone's ABSOLUTE attitude heading; without them it is 0 ("none").
    s.walk_on = False
    _hzc = s.config.get("horizon") or {}
    # v26.5.7: a phone (pinhole lens) takes the ABSOLUTE gravity horizon (``horizon.mobileSource``) and, with depth distances, the tilted
    # pinhole ground geometry (``horizon.mobileTilt``)
    s.hz_abs = str(_hzc.get("mobileSource", "absolute")) == "absolute"
    s.tilt = bool(s.source == "depth" and _hzc.get("mobileTilt", True))
    s.tilt_features = bool(s.tilt and (s.config.get("distance") or {}).get("mobileFeatureGround", True))
    s.roll_on = bool(s.ego_cfg.get("rollCorrect", False) or s.ego_cfg.get("mobileRollCorrect", False))
    s.walk_psi = s.walk_valid = None
    s.walk_info = None
    # v26.5.2: LiDAR depth (optional): the scale anchor, the near fusion and the ground-plane height; and the
    # near-range correction of the scaled mono depth (it is not used on a frame whose scale is LiDAR's)
    s.lidar = None
    s.obj_factor = s.obj_lut = None
    s.lid_cfg = (s.config.get("depth") or {}).get("lidar") or {}
    if (
        s.lidar_in is not None
        and s.relative
        and s.depth_maps is not None
        and str(s.lid_cfg.get("mode", "auto")) != "off"
    ):
        _kinds = wmap.class_kinds(
            s.worldmap_config if s.worldmap_config is not None else wmap.load_config(), list(s.class_names)
        )
        s.lidar = _lidar.LidarDepth(
            s.lid_cfg,
            s.lens,
            s.depth_maps.shape[-2],
            s.depth_maps.shape[-1],
            s.gh,
            s.gw,
            (_kinds == wmap.KIND_SURFACE) | (_kinds == wmap.KIND_OBJECT),  # static ground and static objects
        )
    _mob = (s.config.get("depth") or {}).get("mobile") or {}
    # v26.5.6: a run WITHOUT LiDAR uses ``objectFactorNoLidar`` when set (LiDAR runs keep ``objectFactor``)
    _of = float(
        _mob.get("objectFactorNoLidar", _mob.get("objectFactor", 1.0))
        if s.lidar is None
        else _mob.get("objectFactor", 1.0)
    )
    if s.plane and _of != 1.0 and s.depth_maps is not None:
        s.obj_factor = _of
        _kinds = wmap.class_kinds(
            s.worldmap_config if s.worldmap_config is not None else wmap.load_config(), list(s.class_names)
        )
        s.obj_lut = _kinds == wmap.KIND_OBJECT
    # v26.5.16 A1: a run WITHOUT LiDAR corrects the depth distance by a fitted curve (``depth.mobile.noLidar.curve``)
    s.nl_curve = None
    if s.lidar is None and s.depth_maps is not None:
        s.nl_curve = parse_curve((_mob.get("noLidar") or {}).get("curve"))
    # v26.5.21: a run WITH LiDAR corrects the scaled mono distance beyond the fusion blend by a fitted curve (``depth.mobile.lidar.farCurve``)
    s.far_curve = None
    s.far_reach = 0.0  # (a float once the rig has a LiDAR)
    if s.lidar is not None:
        s.far_curve = parse_curve((_mob.get("lidar") or {}).get("farCurve"))
        s.far_reach = float(s.lidar.near_m) + float(s.lidar.blend_m)
    # v26.5.16 A5: a run WITHOUT LiDAR widens the warning reach by ``calibration.noLidar.stepMargin`` (a fraction: 0.2 = +20 %)
    _sm = float(_cnl.get("stepMargin", 0.0))
    if s.lidar is None and _sm > 0.0:
        s.roles = widen_roles(s.roles, _sm)
    # v26.5.9: the ground-contact cross-check of the depth distance beyond the LiDAR's reach
    s.gcheck = None
    _gc = (s.config.get("distance") or {}).get("groundCheck") or {}
    if s.lidar is not None:  # v26.5.16 A4: the near no-LiDAR rule set is never read on a LiDAR pass
        _gc = {k: v for k, v in _gc.items() if k != "noLidar"}
    if s.source == "depth" and s.depth_maps is not None and _gc.get("enabled", False):
        s.gcheck = _GroundCheck(
            _gc,
            s.gh,
            wmap.class_kinds(
                s.worldmap_config if s.worldmap_config is not None else wmap.load_config(), list(s.class_names)
            )
            == wmap.KIND_SURFACE,
        )
    # v26.5.4: a run WITHOUT LiDAR keeps tracking the plane scale (LiDAR runs keep the frozen plane fallback)
    _pt = (s.config.get("distance") or {}).get("planeTrack") or {}
    if s.plane and s.lidar is None and s.depth_maps is not None and _pt.get("enabled", False):
        s.anchor.set_track(_pt)
    s.ar_walk = None
    walking_frame(s)
    s.fused = None
    s.pose_info = None
    s.pose_source = str(s.ego_cfg.get("poseSource", "legacy"))
    if s.pose_source not in ("legacy", "fused", "arkit", "auto"):
        raise ValueError(f"ego.poseSource must be 'legacy', 'arkit', 'auto' or 'fused', not {s.pose_source!r}")
    s.ar_track = s.ar_src = s.ar_cut = s.ar_off = s.ar_seg = s.ar_last = s.ar_last_leg = None
    s.pose_eff = s.pose_source if s.pose_source == "fused" else "legacy"
    if s.pose_source == "fused":
        s.fused, s.pose_info = _fused_pose(s)
    elif s.pose_source in ("arkit", "auto"):
        _arkit_pose(s)
    _camera_height_setup(s)
    s.ego = _Ego()
    s.surface = _SurfaceTracker(s.config["surfaces"])
    s.crosswalk = _CrosswalkTracker(s.config["crosswalk"])
    s.cw_name = s.config["crosswalk"].get("class", "crosswalk")
    s.cw_class = list(s.class_names).index(s.cw_name) if s.cw_name in s.class_names else None
    s.cw_marks = []
    s.scale = _Scale(s.ego_cfg, s.step_len)
    s.policy = SpeechPolicy(s.config)
    s.world = _WorldMemory(s.config.get("memory", {}), enabled=s.mser is not None)
    s.policy.world = s.world
    # v26.5.3: the near-zone hold (statics from memory; movers coast longer) and the side hold
    s.hold = _NearHold(s.roles.get("nearHold") or {})
    s.thin_pole = _mode_on((s.roles.get("thinPole") or {}).get("enabled", False))  # v26.5.8
    _sh = s.roles.get("sideHold") or {}
    s.side_on = _mode_on(_sh.get("enabled", False))
    s.coast = _Coast(
        s.config.get("coast", {}),
        {
            "side": float(_sh.get("seconds", 4.0)) if s.side_on else None,
            "near": float((s.roles.get("nearHold") or {}).get("moverSeconds", 4.0)) if s.hold.on else None,
            "edgeDeg": float(_sh.get("edgeMarginDeg", 5.0)),
            "edgeFrac": float(_sh.get("edgeFrac", 0.02)),
            "minSpeedMps": float(_sh.get("minSpeedMps", 0.3)),
            "maxPersonMps": float(_sh.get("maxPersonMps", 2.5)),
            "maxMps": float(_sh.get("maxMps", 8.0)),
            "minAgeS": float(_sh.get("minAgeS", 1.0)),
            "nearM": s.hold.margin_m,
        }
        if (s.side_on or s.hold.on)
        else None,
    )
    s.hold_surf = None
    if s.hold.on:
        s.hold_surf = (
            wmap.class_kinds(
                s.worldmap_config if s.worldmap_config is not None else wmap.load_config(), list(s.class_names)
            )
            == wmap.KIND_SURFACE
        )
    _pb = (
        s.roles.get("peopleBeside") or {}
    )  # v26.5.3: people beside the path stay silent; a person we catch up on beeps
    s.pb_on = _mode_on(_pb.get("enabled", False))
    s.pb_cfg = _pb
    s.pb_counts = {"beside": 0, "catchUp": 0}
    s.pb_log = []
    s.wtracks = wt_mod.WorldTracks(
        s.config.get("worldTracks"), s.lane_half, s.settings.hfov_deg, s.k_lens
    )  # v26.2.9: shadow mode, feeds no decision
    s.decision = decision_mod.DecisionPass(s.config.get("decision"))  # v26.4.8: "rule" unless asked for
    s.wt_rows = None
    s.smap = None  # v26.2.1: the online world map the static rules read (roles.staticSource "map")
    if s.roles.get("staticSource", "image") == "map" and s.n:
        s.smap = _StaticMap(
            wmap,
            s.grids,
            s.times,
            s.class_names,
            s.config,
            s.settings,
            s.lat_off,
            s.source,
            s.lane_half,
            s.step_len,
            s.obj_mode,
            wcfg=s.worldmap_config,
            tilt=s.tilt,
        )
    s.map_ms = []
    s.jump_cfg = s.config.get("distance", {}).get("jump") or {}
    s.stable_s = float(s.config["speech"].get("thinStableS", 0.0))
    s.follow_cfg = s.config.get("beeps") or {}
    s.follow = {}  # (family, side) -> {"t": last activity, "t_real": last real beep, "lat": the episode's lateral}
    s.follow_cfg = {**s.follow_cfg, **(s.follow_cfg.get("follow") or {})}
    s.wfollow = _WallFollow(s.follow_cfg)  # v26.2.13: the ratio rule (the distance closes less than the walking speed)
    s.pass_cfg = s.follow_cfg.get("passing") or {}  # v26.2.13: soft beeps for a person passing close
    s.full_all = bool((s.config.get("output") or {}).get("fullAllItems", False))
    s.mover = _OwnMotion(s.config.get("motion") or {})  # v26.2.14: the own velocity of the movers
    s.policy.motion_on = s.mover.on
    s.blk_cfg = s.config.get("blocked") or {}
    s.blk_cfg = {
        **s.blk_cfg,
        **(s.blk_cfg.get("mobile") or {}),
    }  # v26.5.8: ``blocked.mobile`` overrides the keys of the phone
    s.policy.blocked_cfg = s.blk_cfg  # (v26.5.8: the policy keeps what the blockage stands on out of its other phrases)
    s.policy.thin_defer = _mode_on(
        s.policy.cfg.get("thinDefer", False)
    )  # v26.5.8: no thin notice one frame before the same pole's danger phrase
    s.policy.blocked_dup = _mode_on((s.policy.cfg.get("blockedDup") or {}).get("enabled", False))  # v26.5.8
    s.policy.away_warned_on = _mode_on(
        (s.policy.away_cfg or {}).get("warnedGate", False)
    )  # v26.5.9: "moved away" only for an object warned about, not just now
    for _flag, _key in (
        ("nocut_on", "noCut"),
        ("samewall_on", "sameWall"),
        ("sidebeep_on", "sideBeep"),
        ("take_on", "blockedTake"),
    ):  # v26.5.9: the composition rules (``speech.<key>.enabled``)
        setattr(s.policy, _flag, _mode_on((s.policy.cfg.get(_key) or {}).get("enabled", False)))
    s.policy.silent_on = _mode_on(
        (s.policy.silent_cfg or {}).get("enabled", False)
    )  # v26.5.8: no phrase for what cannot hit us
    s.blk_run, s.blk_last_t, s.blk_pos, s.blk_kind = 0, -math.inf, None, None
    s.blk_start_t = -math.inf
    s.blk_seen_t, s.blk_open = (
        -math.inf,
        False,
    )  # follow-up (O26): one phrase per blockage; it ends after clearS s without one
    s.meas_hist = []
    s.meas_win = float((s.config["speech"].get("predictive") or {}).get("measuredWindowS", 1.5))
    s.reset_classes = frozenset(s.jump_cfg.get("resetClasses", ("vehicle", "rider")))
    s.tree_cfg_run = s.config.get("tree") or {}
    s.src_cfg = s.config.get("source") or {}  # v26.2.11: where the items' positions come from
    s.map_mode = str(s.src_cfg.get("mode", "image")) == "map" and s.smap is not None
    s.src_counts = {"map": 0, "track": 0, "image": 0}
    s.policy.speech_rate = resolve_sounds(s.config["tones"], s.sounds)["speechRate"]
    s.under_rows = int(s.config["surfaces"].get("passUnderRows", 6))
    s.under_gone_s = float(s.config["surfaces"].get("passUnderGoneSeconds", 1.5))
    s.under_min_w = float(s.config["surfaces"].get("passUnderMinWidth", 0.15))
    s.tracks = {}
    s.next_id = 1
    s.next_lane_part_id = (
        LANE_PART_ID_BASE  # lane parts have their own id range: they do not shift the ids of the ordinary tracks
    )
    s.prev_group = None
    s.prev_left = s.prev_right = None
    s.horizon = s.settings.horizon_default
    s.h_state = s.horizon  # the image horizon estimate's own state (the gravity horizon never feeds back into it)
    s.hz_cfg = s.config.get("horizon") or {}
    s.hz_source = "absolute" if s.hz_abs else "image"
    s.hz_off = HorizonAbsolute(s.hz_cfg, s.lens) if s.hz_abs else None
    s.raws = []
    s.last_estimate_t = -math.inf
    s.first_t = None
    s.frames_out = []
    s.frame_collision = []
    s.frame_proximity = []
    s.events = []
    s.prev_t = float(s.times[0]) if s.n else 0.0
    s.beep_run = 0  # consecutive frames with a collision beep driver
    s.beep_t0 = None  # v26.6.11: ... since when
    s.people_classes = frozenset(s.config["classes"].get("people", []))
    s.last_hard_pan_t = -math.inf  # the last frame with a hard camera pan (see ``_match`` / ``roles.panSettleSeconds``)
    s.prev_heading = None  # camera heading of the previous frame: the scene's pan since then moves the tracks' boxes
    s.held_speed = None  # last cadence-based ego speed and when (v26.1.11, item 7)
    s.held_t = -math.inf
    s.ego_hist = []  # recent ego speeds for the robust (median) speed of the motion states (v26.1.13)
    s.ego_hist_t0 = None  # when the current continuous history began (v26.1.15: the window must be full)
    s.ref_s = float((s.config.get("perception") or {}).get("refFrameS", 0.33))
    s.kf_every = keyframe.every(s.config)  # v26.4.9: 1 = every tick runs the perception stages
    s.kf_xy, s.kf_th, s.kf_pose, s.kf_t, s.kf_items, s.kf_hold = (0.0, 0.0), 0.0, (0.0, 0.0, 0.0), 0.0, [], {}
    return s


def _traffic_region(s: RunState, f: FrameState, sm: Any, lane_half: float) -> Any:
    """v26.5.13 (phone, ``worldmap.traffic``): the image's seed-box vote is unsure (the leading surface group holds less than
    ``surfaces.mapSurface.maxShare`` of the box's surface pixels, or the box has none) and the map (previous frame) holds
    traffic-inferred cells under the user's lane: the region takes that group (same mask / bounds, new label). Unchanged
    (the very same object) in every other case, and without an image region, so a run without such a region is untouched."""
    mcfg = s.config["surfaces"].get("mapSurface")
    if not mcfg or sm is None or sm.wm.fusion.tr is None or sm.classes is None or sm.wm.last_traffic is None:
        return f.region
    if f.region is None or seed_share(f.grid, s.ids, s.config) >= float(mcfg.get("maxShare", 0.6)):
        return f.region
    grp = map_surface_group(
        sm.classes,
        ((sm.wm.last_traffic[0] >> 6) & 1).astype(bool),
        sm.ob.fwd,
        sm.ob.right,
        s.ids,
        float(lane_half),
        mcfg,
    )
    if grp is None or f.region.group == grp:
        return f.region
    return Region(grp, s.config["surfaces"]["groups"][grp]["label"], f.region.mask, f.region.left, f.region.right)


def surface_region(s: RunState, f: FrameState) -> None:
    if not f.keyframe:  # v26.4.9: no image on this tick: the last keyframe's frame values stand
        keyframe.restore_fields(s, f)
        return
    # 1. walking region (+ debounced surface)
    f.region = walking_region(f.grid, s.ids, s.config)
    # v26.5.13: the traffic-inferred surface where the image seed vote is unsure
    f.region = _traffic_region(s, f, s.smap, s.lane_half)
    f.group = None if f.region is None else f.region.group
    f.adopted = s.surface.update(f.t, f.group)
    if f.adopted is not None:
        s.policy.surface_adopted(f.adopted[0], f.adopted[1], s.config["surfaces"], f.adopted[2])
    if f.group != s.prev_group:
        s.prev_left = s.prev_right = None  # smoothing restarts with a new surface
    s.prev_group = f.group


def surface_horizon(s: RunState, f: FrameState) -> None:
    if not f.keyframe:
        return
    # 2. horizon, fitted on the raw bounds: averaging a clamped row (0.0) with an
    #    unclamped one would fake an edge and tilt the line
    f.raw = None if f.region is None else estimate_horizon(f.region.left, f.region.right, s.config, s.win_bounds)
    if f.region is not None:
        f.a_b = ema_weight(0.5, f.dt, s.ref_s)  # v26.6.11: smooth_bounds' default weight 0.5 per reference interval
        f.region.left = s.prev_left = _smooth_bounds(s.prev_left, f.region.left, f.a_b)
        f.region.right = s.prev_right = _smooth_bounds(s.prev_right, f.region.right, f.a_b)
    s.first_t = f.t if s.first_t is None else s.first_t
    f.warm = f.t - s.first_t >= WARMUP_S - 1e-9  # until then: the mean of the raw estimates so far
    if f.raw is not None:
        s.raws.append(f.raw)
        s.last_estimate_t = f.t
    s.horizon = s.h_state
    if not f.warm:
        s.horizon = float(np.mean(s.raws)) if s.raws else s.settings.horizon_default
    elif f.raw is None and f.t - s.last_estimate_t <= HORIZON_HOLD_S:
        pass  # a brief failed estimate keeps the last good horizon
    else:
        f.target = s.settings.horizon_default if f.raw is None else f.raw
        f.step = ema_weight(s.geo_cfg["horizonEma"], f.dt, s.ref_s) * (f.target - s.horizon)
        f.max_step = s.geo_cfg["horizonMaxStep"] * (
            f.dt / s.ref_s if f.dt > 0 and s.ref_s > 0 else 1.0
        )  # v26.6.11: per reference interval
        s.horizon += max(-f.max_step, min(f.max_step, f.step))
    s.h_state = s.horizon


CAMERA_HEIGHT_SOURCES = ("lidar", "arkit-plane", "auto", "setting")


def _camera_height_setup(s: RunState) -> None:
    """v26.6.9 (``depth.cameraHeight.source``): which camera height the ground geometry uses. "lidar" (default = the app: the LiDAR
    ground plane's, else the setting / phone prior) | "arkit-plane" (``ARFloorHeight``, else the setting) | "auto" (LiDAR when
    measured, else the ARKit floor plane, else the setting) | "setting". The ARKit floor is only built for the sources that read it."""
    ch = (s.config.get("depth") or {}).get("cameraHeight") or {}
    s.h_source = str(ch.get("source", "lidar"))
    if s.h_source not in CAMERA_HEIGHT_SOURCES:
        raise ValueError(f"depth.cameraHeight.source must be one of {CAMERA_HEIGHT_SOURCES}, not {s.h_source!r}")
    s.arfloor = None
    if s.h_source in ("arkit-plane", "auto") and s.sensors and s.sensors.get("planes"):
        s.arfloor = ARFloorHeight(ch.get("arkitPlane"))
        s.arfloor.set_source(s.sensors)


def _arfloor_update(s: RunState, f: FrameState) -> None:
    """Take this frame's ARKit floor-plane sample (sensors up to the frame's cutoff); the median is read by ``_camera_height``."""
    if s.arfloor is not None:
        cut = s.ar_cut if s.ar_cut is not None else f.t + float(s.ego_cfg.get("setupSensorLeadS", 0.10))
        s.arfloor.update(f.t, cut)


def _camera_height(s: RunState) -> tuple[float | None, str]:
    """(height m, source) of the measured camera height of the chosen source; (None, "setting") = the setting / prior."""
    src = s.h_source
    lid = None if (s.lidar is None or src in ("arkit-plane", "setting")) else s.lidar.height_m()
    if lid is not None:
        return lid, "lidar"
    ar = None if (s.arfloor is None or src in ("lidar", "setting")) else s.arfloor.value()
    return (ar, "arkit-plane") if ar is not None else (None, "setting")


def _camera_height_m(s: RunState) -> float:
    """The camera height the visible-ground distance uses: the chosen source's (``_camera_height``: the LiDAR ground plane's median
    over 10 s by default, v26.5.2), else the setting."""
    h = _camera_height(s)[0]
    return float(s.settings.camera_height_m) if h is None else h


def _lidar_ego(s: RunState, f: FrameState) -> dict[str, Any]:
    """v26.5.2: the ego block's camera height (with its source) and LiDAR fields; nothing without a LiDAR run (v26.6.9: or an
    ARKit floor source)."""
    if s.lidar is None and s.arfloor is None:
        return {}
    h, src = _camera_height(s)
    return {
        "cameraHeightM": _r(float(s.settings.camera_height_m) if h is None else h, 3),
        "cameraHeightSource": src,
        **(f.lid_out or {}),
    }


def arkit_pose_in_effect(sens: dict[str, Any] | None, ego_cfg: dict[str, Any], pose_source: str) -> bool:
    """Whether the ARKit pose gives the heading / speed of a run (``ego.poseSource`` "arkit" | "auto") on these sensors: "arkit" uses
    it whenever the sensors have ``arpose``; "auto" only when at least ``ego.arkit.minNormalFrac`` of the poses have normal tracking
    (the app uses it for every ARKit run). No ``arpose`` -> legacy, so recordings without ARKit are unchanged. Shared by ``setup`` and
    ``engine.pipeline.live.arkit_live_plan``."""
    if pose_source not in ("arkit", "auto") or not sens or "arpose" not in sens or not len(sens["arpose"]):
        return False
    frac = float(np.mean(np.asarray(sens["arpose_tracking"]) == 0))
    acfg = ego_cfg.get("arkit") or {}
    # v26.6.8: the causal setup sees only the first frames' poses, and ARKit starts with ~1.4 s of "limited" tracking (walk
    # 0025): too few poses to judge (``minPoses``) = the app's rule (ARKit frames -> the ARKit pose); the track's own
    # segments handle the non-normal stretch
    judged = len(sens["arpose"]) >= int(acfg.get("minPoses", 150))
    return not (judged and (frac <= 0.0 or (pose_source == "auto" and frac < float(acfg.get("minNormalFrac", 0.5)))))


def _arkit_pose(s: RunState) -> None:
    """v26.6.7 (``ego.poseSource`` "arkit" | "auto"): the phone's ARKit pose (Swift ``RunState.arPose``): the heading and speed of
    the run come from ``ARPoseTrack`` (``arkit_pose_in_effect`` decides). The track is fed per frame from the arrays (``_arkit_feed``)."""
    if not arkit_pose_in_effect(s.sensors, s.ego_cfg, s.pose_source):
        return
    sens = s.sensors
    assert sens is not None
    s.ar_track = ARPoseTrack()
    s.ar_src = (sens["arpose_t"], sens["arpose"], sens["arpose_tracking"])
    s.pose_eff = "arkit"
    s.pose_info = {"poseSource": s.pose_source, "poseSourceEffective": "arkit"}


def _arkit_feed(s: RunState, f: FrameState) -> None:
    """The poses the phone has when it analyses this frame: every pose up to the sensor cutoff (per frame under CausalRunner, else
    ``t + ego.setupSensorLeadS``); the track keeps its own 10 s."""
    ta, poses, trk = s.ar_src
    cut = s.ar_cut if s.ar_cut is not None else f.t + float(s.ego_cfg.get("setupSensorLeadS", 0.10))
    s.ar_track.feed(ta, poses, trk, max(cut, f.t))


def _arkit_heading(s: RunState, f: FrameState) -> None:
    """Swift ``Stages.arkitHeading``: the ARKit heading in place of the gyro heading. A new ARKit segment starts at the heading the
    run had; without a normal pose the heading follows the gyro's change from the last ARKit one."""
    ar = s.ar_track
    legacy = f.heading
    _arkit_feed(s, f)
    h = ar.heading(f.t)
    if h is not None:
        if s.ar_off is None or s.ar_seg != h[1]:
            base = (
                legacy
                if s.ar_last is None
                else s.ar_last + (legacy - (legacy if s.ar_last_leg is None else s.ar_last_leg))
            )
            s.ar_off = base - h[0]
            s.ar_seg = h[1]
        f.heading = h[0] + s.ar_off
        p = ar.position(f.t)
        if p is not None:
            f.ego_pose = {"poseX": _r(p[0], 2), "poseY": _r(p[1], 2)}
            smap = getattr(s, "smap", None)
            if smap is not None and smap.wm.cfg.get("poseFrom") == "arkit":
                # v26.6.8: the run's heading of the start frame's forward (the map places the position with it)
                f.ego_pose["poseFrameDeg"] = _r(s.ar_off + ar.origin[0], 1)
    elif s.ar_last is not None and s.ar_last_leg is not None:
        f.heading = s.ar_last + (legacy - s.ar_last_leg)
    s.ar_last = f.heading
    s.ar_last_leg = legacy


def _arkit_pan_heading(s: RunState, f: FrameState) -> None:
    """v26.7.0 (Swift ``Stages.arkitPanHeading``, HKA26.4 26.4.11): ``f.flow_heading``, the cumulative heading the tracking pan
    differences, from the ARKit yaw instead of the image shift. Same quantity and sign as ``flow_hcum`` (degrees, + = the camera turns
    right): each frame adds the yaw change since the last frame within one ARKit segment. With no normal pose, or a new segment (the origin
    may jump), the step is the image shift's change over the same span (``flow_hcum`` at both frame times), 0 once the image motion
    is not computed: the heading holds."""
    step = 0.0
    h = s.ar_track.heading(f.t)
    last = s.ar_pan_last
    if h is not None and last is not None and last[1] == h[1]:
        step = h[0] - last[0]
    elif s.ar_pan_prev_t is not None and s.flow_hcum is not None and len(s.flow_hcum) == len(f.mt):
        step = float(np.interp(f.t, f.mt, s.flow_hcum)) - float(np.interp(s.ar_pan_prev_t, f.mt, s.flow_hcum))
    if h is not None:
        s.ar_pan_last = (h[0], h[1])
    s.ar_pan_cum = (s.ar_pan_cum or 0.0) + step
    s.ar_pan_prev_t = f.t
    f.flow_heading = s.ar_pan_cum


def egosignals_lookup(s: RunState, f: FrameState) -> None:
    f.cadence = f.heading = f.flow_heading = None
    f.stationary = False
    f.ego_sens = {}
    f.ego_pose = {}
    f.walk_yaw, f.walk_src, f.ground_visible = 0.0, None, None
    f.mt, f.cad, f.hcum, f.stat = s.mser
    f.j = int(np.clip(np.searchsorted(f.mt, f.t), 0, len(f.mt) - 1))
    if f.j > 0 and abs(f.mt[f.j - 1] - f.t) < abs(f.mt[f.j] - f.t):
        f.j -= 1
    f.cadence = None if np.isnan(f.cad[f.j]) else float(f.cad[f.j])
    f.heading = f.flow_heading = float(np.interp(f.t, f.mt, f.hcum))
    if s.flow_hcum is not None:
        f.flow_heading = float(np.interp(f.t, f.mt, s.flow_hcum))  # the image shift the track matching needs
    if s.fused is not None:  # v26.4.4: the fused filter's heading replaces the gyro heading; the pose is reported
        f.heading = float(s.fused["headingDeg"][f.i])
        f.ego_pose = {
            "poseX": _r(float(s.fused["x"][f.i]), 2),
            "poseY": _r(float(s.fused["y"][f.i]), 2),
            "poseSigmaM": _r(float(s.fused["sigmaXY"][f.i]), 2),
            "poseSource": "fused",
        }
    if s.ar_track is not None:  # v26.6.7: the phone's ARKit pose (after the legacy heading, before it is used)
        _arkit_heading(s, f)
        if s.arkit_pan:  # v26.7.0: the tracking pan from the ARKit yaw
            _arkit_pan_heading(s, f)
    f.stationary = f.stat is not None and bool(f.stat[f.j])
    f.pitch_now, f.roll_now = (
        float(np.interp(f.t, f.mt, s.sser["pitch"])),
        float(np.interp(f.t, f.mt, s.sser["roll"])),
    )
    f.ego_sens = {
        "pitchDeg": _r(f.pitch_now, 2),
        "rollDeg": _r(f.roll_now, 2),
        "gps": _gps_at(s.sser["s"], f.t, s.ego_cfg.get("gps") or {}),
    }
    if s.roll_on:
        f.ego_sens["rollCorrectDeg"] = _r(
            f.roll_now, 2
        )  # the roll the ground geometry undoes (items here, the map in worldmap.Observer)
    if s.hz_off is not None:
        s.horizon = s.hz_off.update(f.t, f.pitch_now)
        f.ego_sens["horizonImageY"] = round(s.h_state, 4)
    # v26.5.7: the phone's wobble: |d pitch / dt| (deg/s, central difference of the pitch series over +-50 ms) at this frame;
    # the world map votes this frame's surfaces with less weight when it is large (``worldmap.wobbleDegPerS``)
    f.ego_sens["pitchRateDegS"] = _r(
        abs(float(np.interp(f.t + 0.05, f.mt, s.sser["pitch"])) - float(np.interp(f.t - 0.05, f.mt, s.sser["pitch"])))
        / 0.1,
        2,
    )
    # v26.5.1: psi_w (the walking axis right of the camera axis) at this frame, and where the picture's lowest row meets
    # the ground along it (the live tilt, the lens, the camera height)
    if s.walk_on:
        f.walk_src = s.walk_base if bool(s.walk_valid[f.j]) else "none"
        f.walk_yaw = float(s.walk_psi[f.j]) if f.walk_src != "none" else 0.0
        if s.ar_walk is not None:  # v26.6.10: the ARKit travel direction where it has a value, else the series above
            cut = s.ar_cut if s.ar_cut is not None else f.t + float(s.ego_cfg.get("setupSensorLeadS", 0.10))
            ar_psi = s.ar_walk.update(f.t, cut)
            if ar_psi is not None:
                f.walk_src, f.walk_yaw = "arkit", ar_psi
    _arfloor_update(s, f)
    f.ground_visible = ground_visible_from_m(s.lens, f.pitch_now, _camera_height_m(s), f.walk_yaw)
    f.walk_cadence = None if f.stationary else f.cadence  # a standing user's bob is not a gait
    if s.roll_on:
        f._roll = math.radians(f.ego_sens.get("rollCorrectDeg") or 0.0)
        if s.gd_on:
            s.gd_geo.roll = f._roll
    if s.gps_scale is not None:
        f.g_now = f.ego_sens.get("gps")
        s.step_len = s.step_len0 * s.gps_scale.update(
            f.t,
            f.g_now["speedMps"] if f.g_now and f.g_now["good"] else None,
            f.walk_cadence * s.step_len0 if f.walk_cadence else None,
        )


def surface_crosswalk(s: RunState, f: FrameState) -> None:
    if not f.keyframe:
        return
    # v26.1.14: stepping onto / off a crosswalk (the crosswalk share under the feet)
    f.cw_change = s.crosswalk.update(
        f.t, _seed_fraction(f.grid, s.cw_class, s.config["surfaces"]["seedBox"]), f.stationary
    )
    if f.cw_change:
        s.cw_marks.append((f.t, f.cw_change))


def _lidar_depth(s: RunState, f: FrameState) -> Any:
    """v26.5.2: the frame's LiDAR (None = none / held out): scale anchor, ground-plane height, near fusion. Sets
    ``f.lid_scale`` (the smoothed scale while it holds) and ``f.lid_out`` (the ego block's LiDAR fields); returns the
    depth map (raw units) the items, the ground and the map read."""
    lid = s.lidar_in(f.t)
    L = s.lidar
    n = L.update_scale(f.t, f.dt, f.dmap, lid, f.grid)
    f.lid_scale = L.scale
    if lid is not None:
        L.add_fit(f.t, L.fit_plane(lid, None if f.region is None else f.region.mask))
    f.lid_out = {
        "lidarPixels": n,
        "lidarHeightM": None if L.last_fit is None or L.last_fit[0] != f.t else _r(L.last_fit[1], 3),
        "lidarPitchDeg": None if L.last_fit is None or L.last_fit[0] != f.t else _r(L.last_fit[2], 2),
    }
    L.pref = L.prefer_raw(lid)  # v26.5.5: read by the item depth (``item_depth_m``)
    return L.fuse_raw(f.dmap, lid) if f.lid_scale is not None else f.dmap


def _features_fixed_lane(s: RunState, f: FrameState, items: list[Any], geo_args: Any) -> list[Any]:
    """v26.5.9 (``geometry.featuresFixedLane``, review 4, 84.34 s "crosswalk at 11:45 in 12": a crosswalk across the road beside the
    promenade, ending at the solid line, 1.4 m off the path at 9.6 m: false positive): the danger cone (``dangerConeFromM``) is for dangers
    only, features (crosswalk, curb, ...) keep the FIXED lane. The feature items are detected again on a fixed-lane geometry (the feature
    classes only, the cone off so ``lane_cover`` keeps its share of the fixed lane) and replace the cone's feature items; the others stay."""
    only = frozenset(s.geo_cfg.get("featuresFixedLaneClasses") or ())  # empty = every feature class
    feat_ids = replace(
        s.ids,
        items={
            g: ([c for c in cl if not only or s.ids.names[c] in only] if g == "feature" else [])
            for g, cl in s.ids.items.items()
        },
    )
    fixed_args = list(geo_args)
    fixed_args[-1] = None  # (the cone is the last argument)
    geo_fixed = _frame_geometry(*fixed_args)
    if s.tilt and s.roll_on and geo_fixed.lens is not None:
        geo_fixed.lens.roll = f._roll
    cfg = {**s.config, "geometry": {**s.config["geometry"], "dangerConeFromM": None}}
    fixed = detect_items(f.grid, feat_ids, geo_fixed, cfg, None if s.relative else f.dmap)
    return [it for it in items if it.group != "feature" or (only and it.class_name not in only)] + fixed


def detection(s: RunState, f: FrameState) -> None:
    if not f.keyframe:
        return
    # 3. items
    f.k = s.scale.value  # gait scale from the frames so far: metres are real-world
    cone = s.geo_cfg.get("dangerConeFromM")
    geo_args = (
        s.gh,
        s.gw,
        s.horizon,
        # v26.5.7: the tilted ground geometry is exact: the LiDAR plane's camera height, NOT x the gait scale k (k = 0.5 - 0.7 on the phone:
        # it was fitted to make the 1.3 - 5 x too far level-camera distances close at the walking speed)
        _camera_height_m(s) if s.tilt else s.settings.camera_height_m * f.k,
        s.f,
        s.settings.hfov_deg,
        s.lane_half,
        f.region,
        s.roles["boundaryMarginPx"],
        s.lat_off,
        s.lens,
        f.walk_yaw,
        s.tilt,
        cone,
    )
    f.geo = _frame_geometry(*geo_args)
    if s.tilt and s.roll_on and f.geo.lens is not None:
        f.geo.lens.roll = (
            f._roll
        )  # v26.5.7 (ego.rollCorrect on the phone): the tilted ground geometry undoes the camera roll
    f.dmap = None
    if s.depth_maps is not None:
        f.j = int(np.clip(np.searchsorted(s.depth_t, f.t), 0, len(s.depth_t) - 1))
        if f.j > 0 and abs(s.depth_t[f.j - 1] - f.t) < abs(s.depth_t[f.j] - f.t):
            f.j -= 1
        f.dmap = np.asarray(s.depth_maps[f.j])
    f.items = detect_items(
        f.grid, s.ids, f.geo, s.config, None if s.relative else f.dmap, f.dmap
    )  # v26.2.10: the people split reads metric depth only; v26.5.9: a phone's split also reads the depth RATIOS
    if cone and s.geo_cfg.get("featuresFixedLane", False):
        f.items = _features_fixed_lane(s, f, f.items, geo_args)  # v26.5.9: the cone is for dangers only
    if f.dmap is not None:
        if s.relative:
            f.a_hz = s.anchor_horizon if s.anchor_horizon is not None else s.horizon  # fixed: no horizon jitter
            # v26.7.0 (HKA26.4 26.4.14): no plane fit on a live run with LiDAR (``plane_fit_off``: LiDAR's scale replaces the anchor);
            # (26.4.2): none once the anchor is frozen: ``update`` then changes nothing but ``fit``, which only ``depthscale_report``
            # reads while the anchor has no value (a frozen one has), and the fit's RNG is seeded per call. Plane tracking
            # (``distance.planeTrack``, ``anchor.track``) keeps updating after the freeze, so it keeps the fit too.
            if s.plane:
                if not (s.plane_fit_off or (_FREEZE_SKIP and s.anchor.frozen and s.anchor.track is None)):
                    fit = _plane_fit(
                        f.region,
                        f.dmap,
                        f.a_hz,
                        s.gh,
                        s.gw,
                        s.f,
                        s.anchor_rows,
                        s.settings.hfov_deg,
                        s.dist_cfg,
                        s.k_lens,
                    )
                    s.anchor.update(fit, f.dt)
            else:
                f.a_raw, f.a_cells = _ground_anchor(
                    f.region, f.dmap, f.a_hz, s.settings.camera_height_m, s.gh, s.gw, s.f, s.anchor_rows
                )
                s.anchor.update(f.t, f.dt, f.a_raw, f.a_cells)
        f.lid_scale = None
        if (
            s.obj_factor is not None
        ):  # v26.5.2: a mobile rig: the plane-scaled mono reads static objects too far (tuned on LiDAR)
            f.dmap = _lidar.object_correct(f.dmap, f.grid, s.obj_lut, s.obj_factor)
        if s.lidar is not None:
            f.dmap = _lidar_depth(s, f)
        for it in f.items:
            it.depth_on = True
            it.depth_raw = _item_depth_m(
                it,
                f.dmap,
                s.gh,
                s.gw,
                s.depth_rows_frac,
                s.lidar.pref if s.lidar is not None and f.lid_scale is not None and it.group == "static" else None,
                s.lidar.pref_min if s.lidar is not None else (3, 0.25, 8, 5.0),
            )


def tracking(s: RunState, f: FrameState) -> None:
    if not f.keyframe:
        return
    # 4. tracking
    s.tracks = {k: v for k, v in s.tracks.items() if f.t - v.last_t <= s.trk["maxMissedSeconds"]}
    f.pan_shift = 0.0
    if f.flow_heading is not None and s.prev_heading is not None and s.settings.hfov_deg > 0:
        f.pan_shift = max(-0.25, min(0.25, -(f.flow_heading - s.prev_heading) / s.pan_deg_per_frac))
    s.prev_heading = f.flow_heading
    if abs(f.pan_shift) >= s.trk.get("panMatchMinShift", math.inf):
        s.last_hard_pan_t = f.t
    f.matches = _match(s.tracks, f.items, f.t, s.trk, f.pan_shift, s.people_classes)
    relinked: dict[int, tuple[int, bool]] = {}
    if _mode_on((s.trk.get("relink") or {}).get("enabled", False)):
        # v26.5.9: a new mover track where a mover track was a moment ago is the same object (the cyclist at 135 s: 4 ids in 1 s)
        relinked = _relink(s.tracks, f.items, f.matches, f.t, s.trk["relink"])
        for ii, (pid, take) in relinked.items():
            if take:
                f.matches[ii] = pid
    for ii, it in enumerate(f.items):
        f.tid = f.matches.get(ii)
        if f.tid is None:
            if it.lane_part:
                f.tid, s.next_lane_part_id = s.next_lane_part_id, s.next_lane_part_id + 1
            else:
                f.tid, s.next_id = s.next_id, s.next_id + 1
            s.tracks[f.tid] = _Track(
                f.tid,
                it.group,
                it.class_name,
                Box(*it.bbox),
                f.t,
                f.t,
                it.distance_m,
                it.lateral_m,
                lane_part=it.lane_part,
            )
            if ii in relinked:  # a fragment of a track that is still alive: its age, its "said" state and its motion
                par = s.tracks[relinked[ii][0]]
                f.tr = s.tracks[f.tid]
                f.tr.first_t, f.tr.said, f.tr.mem_id, f.tr.linked_t = par.first_t, par.said, par.mem_id, par.linked_t
                f.tr.danger_done, f.tr.final_done, f.tr.approach_done, f.tr.thin_done = (
                    par.danger_done,
                    par.final_done,
                    par.approach_done,
                    par.thin_done,
                )
                f.tr.mstate, f.tr.moving, f.tr.along_s, f.tr.along_t = par.mstate, par.moving, par.along_s, par.along_t
                f.tr.closing, f.tr.still_t0, f.tr.context_seen = par.closing, par.still_t0, par.context_seen
                s.mover.trust.parents[f.tid] = relinked[ii][0]
                s.mover.robust.parents[f.tid] = relinked[ii][0]  # v26.5.11
        f.tr = s.tracks[f.tid]
        f.tr.box, f.tr.last_t, f.tr.last_distance, f.tr.last_lateral = (
            Box(*it.bbox),
            f.t,
            it.distance_m,
            it.lateral_m,
        )
        if it.clipped:  # distance is only a lower bound: no closing from it
            f.tr.history.clear()
        else:
            f.tr.history.append(
                (f.t, it.contact_y_raw - (s.horizon if s.hz_abs else 0.0))
            )  # absolute horizon: rows relative to their own frame's
            f.tr.history = [h for h in f.tr.history if h[0] >= f.t - s.trk["historySeconds"] - 1e-9]
        # v26.1.12 (review 5, 90.8 s): a person's motion is available after ~0.5 s (a person who steps into view close by
        # has no 0.75 s to wait); everything else keeps motionMinSeconds
        f.min_span = (
            s.trk.get("peopleMotionMinSeconds", s.trk["motionMinSeconds"]) if it.people else s.trk["motionMinSeconds"]
        )
        f.raw_closing = _closing_mps(
            f.tr.history,
            0.0 if s.hz_abs else s.horizon,
            s.settings.camera_height_m,
            s.gh,
            s.f,
            s.trk["motionMinRowsBelowHorizon"],
            f.min_span,
        )
        f.tr.closing = None if f.raw_closing is None else f.raw_closing * f.k  # same units as the distances
        f.tr.present_run += 1
        if f.tr.present_t0 is None:
            f.tr.present_t0 = f.t  # v26.6.11: the confirmation counts seconds, not frames
        # the contact row jumps by a row or two with segmentation noise (up to 20-50 percent of a near
        # item's steps): the distance, lateral and steps are read from a per-track smoothed row
        if it.clipped:
            f.tr.contact_s = None
        else:
            f.a_c = ema_weight(
                s.trk.get("contactEma", 0.5), f.dt, s.ref_s
            )  # v26.6.11: the same smoothing in time at any rate
            f.tr.contact_s = (
                it.contact_y if f.tr.contact_s is None else f.a_c * it.contact_y + (1 - f.a_c) * f.tr.contact_s
            )
            f.d_s = _ground_dist(f.geo, f.tr.contact_s, it.base_col)
            if f.d_s is not None and it.distance_m > 0:
                it.lateral_m = (it.lateral_m - s.lat_off) * (f.d_s / it.distance_m) + s.lat_off
                it.distance_m = f.d_s
        if s.relative:  # anchored ground metres (before the level c)
            f.a_t = s.anchor.value if f.lid_scale is None else f.lid_scale
            it.depth_raw = None if (f.a_t is None or it.depth_raw is None) else f.a_t * it.depth_raw
        if it.depth_raw is not None:
            f.tr.dhist.append((f.t, it.depth_raw))  # relative: anchored metres, the level c applies at use
            f.tr.dhist = [h for h in f.tr.dhist if h[0] >= f.t - s.trk["historySeconds"] - 1e-9]
        it.track_id, it.closing_raw, it.closing = f.tid, f.raw_closing, f.tr.closing
        it.present_run = f.tr.present_run
        it.present_s = f.t - f.tr.present_t0
        # v26.1.15 (review 7): during the start warm-up the 2-frame confirmation (roles.confirmFrames) is the only gate
        it.settled = (not f.warm) or f.t - f.tr.first_t >= MIN_TRACK_AGE_S - 1e-9


def depthscale(s: RunState, f: FrameState) -> None:
    if not f.keyframe:
        return
    # 4b. depth in metres: metric maps as they are; relative maps anchored per frame, levelled by gait
    if s.relative:
        f.wit = []
        for it in f.items:
            if it.depth_raw is not None and _pole_like(it):
                f.r = _depth_closing(s.tracks[it.track_id].dhist, f.t, s.trk["motionMinSeconds"])
                if f.r is not None:
                    f.wit.append((it.bearing, f.r))
        f.prior_c = s.level_prior if isinstance(s.level_prior, (int, float)) else s.scale.value
        if s.plane:
            # the plane scale is final; the gait only checks it (~1 = camera height and walking agree)
            s.gait_check.update(
                f.t, s.gait_check.sample(f.walk_cadence * s.step_len if f.walk_cadence else None, f.wit), f.dt
            )
            f.level, s.c_source, s.depth_scale_source = 1.0, "plane", "plane"
        else:
            s.dscale.update(
                f.t,
                s.dscale.sample(f.walk_cadence * s.step_len if f.walk_cadence else None, f.wit),
                f.dt,
                start=f.prior_c,
            )
            f.level = s.dscale.value
        if s.plane:
            pass
        elif f.level is not None:
            s.c_source = "frozen" if s.dscale.holding else "gait"
            s.depth_scale_source = "gait"
        else:
            f.level = f.prior_c
            s.c_source = "prior" if isinstance(s.level_prior, (int, float)) else "ground"
            s.depth_scale_source = "ground" if s.c_source == "ground" else "prior"
        f.a_now = s.anchor.value
        f.ds = None if f.a_now is None else f.level
        if (
            f.lid_scale is not None
        ):  # v26.5.2: LiDAR's scale replaces the plane / gait level (``a_now`` x ``ds`` = metres per unit)
            f.a_now, f.ds, f.level, s.c_source, s.depth_scale_source = f.lid_scale, 1.0, 1.0, "lidar", "lidar"
    else:
        f.ds, f.a_now, s.c_source, s.depth_scale_source, f.level = 1.0, None, "metric", "metric", None
    f.dc_rep = None
    if s.gd_on:
        f.sig_rows = s.hsig.update(f.t, s.horizon)
        f.sc_total = None if (f.dmap is None or f.ds is None) else (f.ds * f.a_now if s.relative else f.ds)
        # v26.2.7: the walls' bases that stand on a surface calibrate the depth curve where the walking region does not reach
        f.walls = None
        if s.smap is not None and f.dmap is not None and f.sc_total and float(s.gd_cfg.get("wallSampleWeight", 0)) > 0:
            f.walls = wmap.face_contact_samples(s.smap.ob, f.grid, f.dmap, f.sc_total, s.horizon)
        f.dc_rep = s.corrector.update(
            f.t,
            None if f.region is None else f.region.mask,
            f.dmap,
            f.sc_total or 0.0,
            s.horizon,
            f.sig_rows,
            extra=f.walls,
        )
    for it in f.items:
        if it.depth_raw is None or f.ds is None:
            continue
        f.tr = s.tracks[it.track_id]
        it.depth_m = f.ds * it.depth_raw  # metric: ds = 1; relative: depth_raw is anchored, ds the level c
        if s.tilt_features and it.group == "feature":
            continue  # v26.5.7: a feature lies ON the ground (crosswalk, curb, pothole): its distance is the tilted ground ray's, not the mono depth's
        if s.source == "depth":
            f.d_use = it.depth_m
            if f.dc_rep is not None:  # v26.2.3: range-corrected depth fused with the ground ray of a base on a surface
                f.d_use = _ground_depth_distance(
                    it, f.tr, f.grid, s.surf_lut, s.horizon, s.gd_geo, s.gh, f.dc_rep, s.gd_cfg, s.obj_mode
                )
            if s.gcheck is not None and not it.lane_part:  # v26.5.9: ground contact beyond the LiDAR's reach
                d_gc = s.gcheck.apply(
                    it, f.grid, f.tr.contact_s if f.tr.contact_s is not None else it.contact_y, s.horizon, it.distance_m
                )
                if d_gc is not None:
                    f.d_use = d_gc
            if s.nl_curve is not None and not it.lane_part:  # v26.5.16 A1
                f.d_use *= curve_factor(s.nl_curve, f.d_use)
            if (
                s.far_curve is not None and f.lid_scale is not None and not it.lane_part
            ):  # v26.5.21: LiDAR pass, beyond the blend
                f.d_use *= far_factor(s.far_curve, f.d_use, s.far_reach)
            # metric now: no ground scale. Lateral keeps its bearing at the new distance.
            f.y_l = None  # always None since v26.6.3 (the fisheye item lateral was its only value); the parity corpus records it
            if it.distance_m > 0:
                it.lateral_m = (it.lateral_m - s.lat_off) * (f.d_use / it.distance_m) + s.lat_off
            it.distance_m, it.from_depth = f.d_use, True
            f.raw_c = _depth_closing(
                f.tr.dhist,
                f.t,
                s.trk.get("peopleMotionMinSeconds", s.trk["motionMinSeconds"])
                if it.people
                else s.trk["motionMinSeconds"],
            )
            f.tr.closing = None if f.raw_c is None else f.ds * f.raw_c
            it.closing = f.tr.closing


def tracking_jump(s: RunState, f: FrameState) -> None:
    if not f.keyframe:
        return
    # 4c. (v26.2.12) a distance that jumps between consecutive frames (review 9, 24.5 s: the top of a skip read 5.6 -> 2.65 -> 2.17 -> 0.96 m
    # with a frozen box) is a measurement glitch: no closing speed from the history across it, no coasting from it, and a thin item stays
    # unspoken for ``speech.thinStableS``
    if s.jump_cfg.get("enabled", False):
        for it in f.items:
            f.tr = s.tracks[it.track_id]
            f.d_before, f.d_before_t = f.tr.d_prev, f.tr.d_prev_t
            f.tr.d_prev, f.tr.d_prev_t = it.distance_m, f.t
            if (
                f.d_before is not None
                and not it.clipped
                and f.t - f.d_before_t <= s.jump_cfg.get("maxGapS", 0.4) + 1e-9
                and min(f.d_before, it.distance_m) <= float(s.jump_cfg.get("nearM", 1e9))
                and abs(it.distance_m - f.d_before)
                > max(float(s.jump_cfg.get("minM", 1.0)), float(s.jump_cfg.get("frac", 0.4)) * f.d_before)
            ):
                f.tr.jump_t = f.t
                if it.class_name in s.reset_classes:  # a vehicle / rider: no speed from a history across the glitch
                    it.jumped = True
                    f.tr.history.clear()
                    f.tr.dhist.clear()
                    f.tr.lhist.clear()
                    f.tr.along_s, f.tr.mstate, f.tr.still_t0 = None, None, None
                    it.closing = it.closing_raw = None
                    f.tr.closing = None


def egostate(s: RunState, f: FrameState) -> None:
    # 5. ego
    s.ego.cadence = f.cadence
    s.ego.update_speed(
        [it.closing_raw for it in f.items if _speed_witness(it) and 0.0 <= it.closing_raw <= s.ego_cfg["speedMaxMps"]]
        if f.keyframe
        else [],  # v26.4.9: propagated items are no witnesses
        f.t,
        s.ego_cfg,
        f.dt,
        s.ref_s,
    )
    s.scale.update(f.t, f.walk_cadence, s.ego.speed, f.dt)
    # ego speed in the units of the (calibrated) distances: walking cadence times the step length once
    # the scale is known (always, with metric depth distances). v26.1.11 (review 4): when the cadence drops out the
    # last cadence-based speed is held for ``cadenceWindowSeconds`` and then the speed is unknown; the pole-witness
    # speed is only the cold-start guess before any gait scale exists (it read 0.59 m/s while walking at 1.4, so a
    # standing person "approached"). A user measured standing still has speed 0.
    f.depth_distances = (
        s.source == "depth" and s.depth_maps is not None and (not s.relative or f.a_now is not None)
    )  # metres from depth now
    if f.stationary:
        f.ego_speed = 0.0
    elif (
        s.ar_track is not None
        and (s.scale.k is not None or f.depth_distances)
        and (ar_v := s.ar_track.speed(f.t)) is not None
    ):
        f.ego_speed = s.held_speed = (
            ar_v  # v26.6.7 (Swift egostate): the ARKit speed (metric) in place of cadence x step length
        )
        s.held_t = f.t
    elif f.walk_cadence and (s.scale.k is not None or f.depth_distances):
        f.ego_speed = s.held_speed = f.walk_cadence * s.step_len
        s.held_t = f.t
    elif s.held_speed is not None and f.t - s.held_t <= s.ego_cfg["cadenceWindowSeconds"] + 1e-9:
        f.ego_speed = s.held_speed
    elif s.held_speed is None and s.scale.k is None and s.ego.speed is not None:
        f.ego_speed = s.ego.speed * s.scale.value
    else:
        f.ego_speed = None
    if s.fused is not None and f.ego_speed is not None and not f.stationary:
        f.ego_speed = float(s.fused["speedMps"][f.i])  # v26.4.4: the fused speed; unknown stays unknown
    # v26.1.13 (review 6, 374.0 s): motion states are judged against a robust ego speed, the median of the last
    # ``egoMedianSeconds`` of the cadence-based speed, so that a momentary spike does not turn "approaching" into "standing"
    # v26.1.15 (review 7, 2.0 / 3.2 s): while the history is shorter than the window the median is still ramping
    # (0.59 at 2.0 s, 1.28 at 3.2 s: a standing person read "approaching"), so the motion words and the people motion wait wait for
    # a full window. A user measured standing still has a known speed 0 at once.
    f.ego_win = s.roles.get("egoMedianSeconds", 0.0)
    if f.ego_speed is None or f.stationary:
        s.ego_hist.clear()
        s.ego_hist_t0 = None
        f.ego_motion = f.ego_speed
        f.ego_settled = f.ego_speed is not None
    else:
        if not s.ego_hist:
            s.ego_hist_t0 = f.t
        f.ego_motion = _robust_speed(s.ego_hist, f.t, f.ego_speed, f.ego_win)
        f.ego_settled = f.ego_win <= 0 or f.t - s.ego_hist_t0 >= f.ego_win - 1e-9
    # v26.1.16 (review 8, 27.3 s): a hard head turn throws the cadence / ego speed off (2.09 against 1.2 m/s in the two seconds around
    # it), so a person's motion state read "standing" while they crossed: no motion words for ``panSettleSeconds`` after a hard pan
    if f.t - s.last_hard_pan_t < s.roles.get("panSettleSeconds", 0.0) - 1e-9:
        f.ego_settled = False
    f.turned = s.ego.update_heading(f.heading, f.t, s.config["pathChange"], f.dt)
    if s.mover.on:
        s.mover.advance(f.t, f.dt, 0.0 if f.stationary else f.ego_speed, f.heading)


def keyframe_propagate(s: RunState, f: FrameState) -> None:
    # v26.4.9: our own ego pose every tick; a keyframe keeps its perception values, any other tick gets the items of the last
    # keyframe moved by the ego motion since (and a world-track mover by its velocity)
    if s.kf_every <= 1:
        return
    keyframe.advance_pose(s, f)
    if f.keyframe:
        keyframe.hold_fields(s, f)
    else:
        f.items = keyframe.propagate_frame(s, f)


def keyframe_hold(s: RunState, f: FrameState) -> None:
    # v26.4.9: the keyframe's measured items (after the map's measurement), which the next ticks propagate
    if s.kf_every > 1 and f.keyframe:
        keyframe.hold_items(s, f)


def depthscale_report(s: RunState, f: FrameState) -> None:
    f.depth_scale_out = None if s.depth_maps is None or f.ds is None else _r(f.ds * f.a_now, 4) if s.relative else f.ds
    if (
        f.depth_scale_out is None
        and s.depth_maps is not None
        and s.plane
        and s.anchor.fit is not None
        and s.anchor.fit.height_units > 0
    ):
        # v26.2.5: the plane anchor is usable from ``initialAnchorMinFrames`` valid fits; until then the frame's own fit seeds the scale
        # the world map reads (frames 0-1 had none, so the map placed the first facade by the horizon alone). Nothing else reads it.
        f.depth_scale_out = _r(s.settings.camera_height_m / s.anchor.fit.height_units * f.level, 4) if f.level else None


def worldmap_step(s: RunState, f: FrameState) -> None:
    f.corridor_out = None
    if s.smap is not None:
        if s.walk_on:
            s.smap.set_walk_yaw(
                f.walk_yaw or 0.0
            )  # v26.5.1: the map's corridor and "ahead" tests follow the walking axis
        # v26.2.1: the map of this frame (causal), fed with the same ego values the hazards.json stores, so that the offline
        # ``worldmap.build`` reproduces it; static items are then judged on it; a static danger that left the image is a ghost
        f.frame_in = {
            "horizon": round(s.horizon, 4),
            "scale": round(s.scale.value, 3),
            "depthScale": f.depth_scale_out,
            "dcorr": f.dc_rep,
            "ego": {
                "speedMps": _r(f.ego_speed, 2),
                "headingDeg": _r(f.heading, 1),
                "stationary": f.stationary,
                "depthPitchDeg": _r(s.anchor.pitch_deg, 1) if s.plane else None,
                **f.ego_sens,
                # v26.6.8 (``worldmap.poseFrom`` "arkit"): the ARKit position, as hazards.json stores it
                **(
                    {k: v for k, v in f.ego_pose.items() if k in ("poseX", "poseY", "poseFrameDeg")}
                    if s.ar_track is not None and s.smap.wm.cfg.get("poseFrom") == "arkit"
                    else {}
                ),
            },
        }
        if f.keyframe:
            s.smap.update(f.i, f.frame_in, f.dmap, f.grid)
            s.map_ms.append(s.smap.ms)
            for it in f.items:
                s.smap.measure(it)
        else:  # v26.4.9: no image: dead-reckon the pose, read the map there, keep the items' measured places
            s.smap.advance(f.i, f.frame_in)
        if s.map_mode and f.keyframe:
            _map_source(
                f.items,
                s.tracks,
                s.smap,
                s.wtracks,
                s.src_cfg,
                f.t,
                s.step_len,
                f.ego_motion if f.ego_motion is not None else f.ego_speed,
                s.src_counts,
                # v26.5.4: a frame with a LiDAR scale on a mobile rig: items within LiDAR range keep the (metric) image distance
                float(s.src_cfg.get("lidarNearM", 0.0)) if f.lid_scale is not None else 0.0,
            )
        f.seen_now = {it.track_id for it in f.items}
        for tid, tr in s.tracks.items():
            if tid in f.seen_now or tr.ghost_src is None:
                continue
            f.g = s.smap.ghost(tr, f.t)
            if f.g is None:
                tr.ghost_src = tr.ghost_t0 = None
                continue
            tr.ghost_t0 = f.t if tr.ghost_t0 is None else tr.ghost_t0
            tr.last_t = f.t
            tr.present_run += f.keyframe  # v26.4.9: counted on keyframes
            f.g.present_run = tr.present_run
            f.g.present_s = f.t - tr.present_t0 if tr.present_t0 is not None else 0.0
            f.items.append(f.g)
        f.corridor_out = s.smap.corridor()


def _walk_clock(items: list[Item], walk_yaw: float) -> None:
    """v26.5.1: the spoken clock and the pan are relative to the WALKING axis: bearing (camera frame) - psi_w. Every item of
    the frame, whichever stage made it (image, map, propagated, coasted, ghost); ``bearing`` stays the camera bearing."""
    if not walk_yaw:
        return
    for it in items:
        b = it.bearing - walk_yaw
        it.clock = clock_from_bearing(b)
        it.clock_q = clock_quarter(b)
        it.clock_text = _clock_text(it.clock_q)
        it.pan = pan_from_bearing(b)


def _hold_pose(s: RunState) -> tuple[float, float, float] | None:
    """The pose (x, y, heading deg) the held items are placed from: the online map's corrected pose of this frame
    ("one pose"), else the world memory's."""
    if s.smap is not None:
        pose: tuple[float, float, float] = s.smap.pose
        return pose
    if s.world.theta is None:
        return None
    return (s.world.x, s.world.y, s.world.theta)


def _hold_view(s: RunState, f: FrameState) -> Any:
    """``view(fwd, right) -> (inside the picture, clear walkable ground there)`` of this frame (the live tilt, the camera
    height, the lens; the ground cells of the label grid in a small window above the place's base)."""
    h = _camera_height_m(s)
    p = math.radians(f.pitch_now or 0.0)
    sp, cp = math.sin(p), math.cos(p)

    def view(fwd: float, right: float) -> tuple[bool, bool]:
        zc, yc = (
            fwd * cp - h * sp,
            h * cp + fwd * sp,
        )  # the point in camera axes (the optical axis is ``pitch`` above the horizon)
        if zc <= 0.05:
            return False, False
        col, row = s.lens.project(right / zc, yc / zc)
        r, c = int(float(row)), int(float(col))
        if not (1 <= c < s.gw - 1 and 0 <= r < s.gh - 1):
            return False, False
        win = np.clip(f.grid[max(0, r - 2) : r + 1, c - 1 : c + 2].astype(np.int64), 0, len(s.hold_surf) - 1)
        return True, float(s.hold_surf[win].mean()) >= s.hold.surface_share

    return view


def tracking_coast(s: RunState, f: FrameState) -> None:
    s.policy.walk_yaw = f.walk_yaw or 0.0
    if s.hold.on:  # v26.5.3: statics of the lane that left the bottom edge, from memory (mobile rigs)
        f.hold_pose = _hold_pose(s)
        s.hold.advance(f.dt, None if f.stationary or not f.walk_cadence else f.walk_cadence * s.step_len)
        f.items.extend(
            s.hold.items(
                f.t,
                {it.track_id: it for it in f.items if not it.ghost},
                f.hold_pose,
                s.tracks,
                s.lane_half,
                s.step_len,
                f.keyframe,
                (lambda tid, t: s.wtracks.lookup(tid, t)) if s.wtracks.on else None,
                f.ground_visible,
                _hold_view(s, f) if f.keyframe and f.ground_visible is not None else None,
                {it.track_id for it in f.items if it.ghost},
            )
        )
    if s.coast.on:
        f.real = {it.track_id: it for it in f.items}
        f.items.extend(
            s.coast.items(
                f.t,
                f.real,
                s.world,
                s.tracks,
                s.step_len,
                s.smap.point_in_solid if s.smap is not None and s.smap.solid_on else None,
                (lambda tid: _trusted_track(s.wtracks, tid, f.t))
                if (s.map_mode and s.src_cfg.get("coastFromTracks", True) and s.wtracks.on)
                else None,
            )
        )
    _walk_clock(f.items, f.walk_yaw)


def _people_beside(s: RunState, f: FrameState, it: Item) -> None:
    """v26.5.3 (backlog 5, user "go with your picks"; mobile rigs): a person beside the path stays silent unless they move into
    it, and a person we catch up on (the same lane, the gap closing although they walk away) gets the beep, not a phrase.
    Lateral offsets are measured from the WALKING axis (psi_w)."""
    c = s.pb_cfg
    if approach_in_zone(it, s.roles, s.lane_half):
        return  # v26.5.11: a mover with an established approach that meets us within the people zone is no person "beside the path"
    lat = it.lateral_m
    if f.walk_yaw:
        a = math.radians(f.walk_yaw)
        lat = it.lateral_m * math.cos(a) - it.distance_m * math.sin(a)
    if it.role == "danger" and not it.collision and not it.fast:
        into = (
            it.lat_vel is not None and lat * it.lat_vel < 0.0 and abs(it.lat_vel) >= float(c.get("minLatMps", 0.2))
        ) or (
            it.own_ok
            and it.own is not None
            and lat * it.own[1] < 0.0
            and abs(it.own[1]) >= float(c.get("minLatMps", 0.2))
        )
        if into and c.get("intoWithinS") is not None and abs(lat) > s.lane_half + float(c.get("besideMarginM", 0.7)):
            # v26.5.9 (review 3, 180.18 / 228.35 s: "out of collision range"): moving towards the walking axis puts the person in the lane
            # only when it gets there within ``intoWithinS`` s (or by the time we meet); by the sign of a noisy sideways speed alone it
            # keeps its role (the beeps of a near pass stand) but is not spoken
            v_in = (
                it.own[1]
                if (it.own_ok and it.own is not None and abs(it.own[1]) >= float(c.get("minLatMps", 0.2)))
                else it.lat_vel
            )
            t_in = float(c["intoWithinS"])
            if it.closing is not None and it.closing > 0.2:
                t_in = min(t_in, it.distance_m / it.closing)
            if v_in is None or abs(lat + v_in * t_in) > s.lane_half + float(c.get("besideMarginM", 0.7)):
                it.speak = False
                s.pb_counts["quiet"] = s.pb_counts.get("quiet", 0) + 1
        if abs(lat) > s.lane_half + float(c.get("besideMarginM", 0.7)) and not into:
            it.role, it.urgency, it.collision, it.summary_ok = "none", "none", False, False
            s.pb_counts["beside"] += 1
            s.pb_log.append(
                {
                    "t": round(f.t, 2),
                    "track": it.track_id,
                    "kind": "beside",
                    "class": it.class_name,
                    "lateralM": round(lat, 2),
                    "steps": round(it.steps, 1),
                    "label": it.label,
                    "clock": it.clock_text,
                }
            )
            return
    if (
        it.moving is True
        and it.receding
        and not it.fast
        and it.closing is not None
        and it.closing >= float(c.get("catchUpMinClosingMps", 0.2))
        and abs(lat) <= s.roles.get("beepLateralM", 0.9)
        and 0.0 < it.steps <= s.roles.get("movingDangerSteps", s.roles["dangerSteps"])
        and it.settled
    ):
        it.role, it.collision, it.speak = "danger", True, False
        it.urgency = "final" if it.steps <= s.roles["finalSteps"] else "danger"
        s.pb_counts["catchUp"] += 1
        s.pb_log.append(
            {
                "t": round(f.t, 2),
                "track": it.track_id,
                "kind": "catchUp",
                "class": it.class_name,
                "lateralM": round(lat, 2),
                "steps": round(it.steps, 1),
                "closingMps": round(it.closing, 2),
                "label": it.label,
                "clock": it.clock_text,
            }
        )


def motion_roles(s: RunState, f: FrameState) -> None:
    # 6-8. steps, parked vs moving, roles
    f.span = None
    world_course = s.roles.get("courseSource", "image") == "world"
    if f.region is not None:
        f.valid = np.flatnonzero(~np.isnan(f.region.left))
        if f.valid.size:
            f.span = (f.valid.min() / s.gh, (f.valid.max() + 1) / s.gh)
    for it in f.items:
        f.tr = s.tracks[it.track_id]
        if world_course:  # v26.4.7: the world step runs after this stage, so this is the previous frame's track
            it.wcourse = (s.wt_course or {}).get(it.track_id) if it.group == "moving" else None
        if it.coasting:
            # v26.2.2: a predicted mover keeps the motion state of its last measurement; only the geometry is new
            it.ego_known, it.ego_settled = f.ego_speed is not None, f.ego_settled
            it.steps = steps_to(it.distance_m, s.step_len)
            _assign_role(it, f.span, s.roles, s.lane_half, s.step_len, f.stationary, s.thin_pole)
            if f.stationary and not (it.moving is True and it.collision):
                it.role, it.urgency, it.collision, it.summary_ok, it.proximity = "none", "none", False, False, False
            _mute_solid(it, s.smap)
            continue
        it.moving, it.approaching = (None, False)
        it.ego_known = f.ego_speed is not None
        it.ego_settled = f.ego_settled
        # v26.1.16 (review 8): a rider / vehicle may be called "approaching" on an unsettled ego speed only when it closes faster
        # than we could walk (closing - maxWalkingMps >= approachingMps); else the plain phrase
        it.own_fast = (
            it.fast
            and it.closing is not None
            and it.closing - s.roles.get("maxWalkingMps", 2.0) >= s.roles.get("approachingMps", 0.4)
        )
        if not f.keyframe:
            pass  # v26.4.9: the sideways history holds the keyframes' measurements
        elif it.clipped:
            f.tr.lhist.clear()
        else:
            f.tr.lhist.append(
                (
                    f.t,
                    it.lateral_m,
                    it.distance_m,
                    f.heading,
                    bearing_deg((it.bbox[0] + it.bbox[2]) / 2.0, s.settings.hfov_deg, s.lens),
                )
            )
            f.tr.lhist = [h for h in f.tr.lhist if h[0] >= f.t - s.trk["historySeconds"] - 1e-9]
        it.lat_vel = _lateral_velocity(f.tr.lhist, s.trk["motionMinSeconds"])
        it.cross_mps = _cross_velocity(f.tr.lhist, f.ego_motion, s.roles.get("crossWindowSeconds", 1.0))
        if it.track_motion is not None:  # (source "track") the world track's velocity instead of the image's
            it.lat_vel, it.cross_mps = it.track_motion[1], it.track_motion[2]
        if s.mover.on and it.group == "moving" and f.keyframe:
            s.mover.observe(it, f.t)
        if it.group == "static" or it.group == "feature":  # noqa: PLR1714
            it.moving = False
        elif it.closing is not None and f.ego_motion is not None:
            # ground velocity: along the line of sight (closing minus our own speed) and, when clearly there, sideways (v26.1.11)
            # v26.1.11: depth closing rates read LOW against the gait (review 4: depthGaitCheck 1.2-1.6, a standing
            # person's closing 0.85 m/s against our 1.4), so a static person looked like one walking away. The
            # witnesses' own level (``gait_check``, the median of walking speed / witness closing rate) puts
            # both on the gait's scale: ``(closing - v / c) * c``; c = 1 without an estimate (cold start, ground source).
            f.c_rate = s.gait_check.value if (s.plane and s.source == "depth" and s.gait_check.value) else 1.0
            f.c_rate = max(0.8, min(2.5, f.c_rate))
            f.along = (it.closing - f.ego_motion / f.c_rate) * f.c_rate
            # v26.1.11: a far person's depth closing swings 1.0 <-> 4.0 m/s from frame to frame (review 4, 87 s: a
            # person walking towards us read "standing"); judged on a smoothed speed (motionSmoothSeconds)
            f.tau = s.roles.get("motionSmoothSeconds", 0.0)
            if it.track_motion is not None:  # (source "track") the world track is a filtered velocity already
                f.along = f.tr.along_s = it.track_motion[0]
            elif f.tr.along_s is None or f.tau <= 0 or f.t - f.tr.along_t > s.trk["maxMissedSeconds"]:
                f.tr.along_s = f.along
            else:
                f.tr.along_s += (1.0 - math.exp(-(f.t - f.tr.along_t) / f.tau)) * (f.along - f.tr.along_s)
            f.tr.along_t = f.t
            f.along = f.tr.along_s
            # v26.1.12 (review 5): three-way with hysteresis, see ``_motion_state``. Standing needs |along| < 0.3 m/s held for 1 s
            # and no sideways motion; approaching / moving away need 0.4 m/s; in between the motion is unknown (None) and the
            # plain phrase is said.
            f.tr.mstate = _motion_state(
                f.tr, f.t, f.along, _sideways_mps(it, s.roles), it.cross_mps, s.roles, it.class_name == "vehicle"
            )
            it.moving = None if f.tr.mstate is None else f.tr.mstate != "still"
            it.approaching = f.tr.mstate == "approach"
            it.receding = f.tr.mstate == "recede"
        if (
            s.mover.on and it.group == "moving" and it.ego_known
        ):  # v26.2.14: the motion words from the mover's own positions (once our speed has settled)
            s.mover.classify(it, f.t, f.ego_motion if f.ego_motion is not None else f.ego_speed, it.ego_settled)
            s.mover.vet(it, f.t, f.tr.first_t, f.ego_motion if f.ego_motion is not None else f.ego_speed)  # v26.5.9
            s.mover.robust_apply(
                it, f.t, f.ego_motion if f.ego_motion is not None else f.ego_speed
            )  # v26.5.11: approach / receding over the whole object history
        f.tr.moving = it.moving
        if s.smap is not None:
            s.smap.snap_solid(
                it,
                float(s.src_cfg.get("lidarNearM", 0.0)) if f.lid_scale is not None else 0.0,
                float(s.src_cfg.get("lidarShortM", 0.3)),
            )
        it.steps = steps_to(it.distance_m, s.step_len)
        f.base = s.labels.get(it.class_name, it.class_name.replace("-", " "))
        it.family = f.base
        if it.tree:  # v26.2.12: a trunk in a tree pit: spoken "tree", the family of the vegetation
            f.base = str(s.tree_cfg_run.get("label", "tree"))
            it.family = s.labels.get(s.tree_cfg_run.get("canopyClass", "nature vegetation"), "vegetation")
        it.label = (
            s.parked_labels.get(it.class_name, f.base) if (it.group == "moving" and it.moving is False) else f.base
        )
        if _not_approaching(it, s.ego.speed) and it.group != "moving":
            it.along_path = True
        if it.lane_part and not it.lane_part_weak:
            f.tr.lp_strong_t = f.t
        f.weak_lost = (
            it.lane_part
            and it.lane_part_weak
            and (f.tr.lp_strong_t is None or f.t - f.tr.lp_strong_t > s.roles.get("laneBaseHoldSeconds", 0.0) + 1e-9)
        )
        if it.lane_part and (
            f.weak_lost
            or it.closing_raw is None
            or s.ego.speed is None
            or it.closing_raw < s.roles.get("laneBaseMinClosingMps", 0.0)
            or f.t - f.tr.first_t < s.roles.get("laneBaseMinAgeSeconds", 0.0) - 1e-9
        ):
            # v26.1.16 follow-up: a lane part is only believed once it is measured to close on us as we walk (a wall that bends
            # across the camera axis keeps or gains distance: chest0002 51-52 s) and has been tracked for ``laneBaseMinAgeSeconds`` (a
            # burst of a few frames beside a path is segmentation noise: 4929 review 5, 51.0-51.3 s); until then it is no danger
            it.along_path = True
        _assign_role(it, f.span, s.roles, s.lane_half, s.step_len, f.stationary, s.thin_pole)
        _mute_solid(it, s.smap)
        if s.pb_on and it.people and it.group == "moving":
            _people_beside(s, f, it)
        if s.mover.on:
            s.mover.quiet(it, f.t, f.tr.first_t)  # v26.5.9: a new / passed rider is not spoken
        if it.lane_part and it.role != "danger":
            it.role, it.urgency, it.collision, it.summary_ok = (
                "none",
                "none",
                False,
                False,
            )  # context is the side wall's job
        if f.stationary and not (it.group == "moving" and it.moving is True and it.collision):
            # v26.1.11: standing still, nothing static is announced and only a mover on a collision course
            # (its own velocity: ours is 0) is a danger
            it.role, it.urgency, it.collision, it.summary_ok, it.proximity = "none", "none", False, False, False
        # v26.1.15 (review 7): no start silence on a prior horizon. Until the horizon has settled (WARMUP_S) it is the
        # mean of the raw estimates, else the mount / body preset; the plain ground-geometry distance serves until the depth
        # anchor has its first plane fit. The 2-frame confirmation stays the minimum.
        if it.role == "feature" and it.lane_hit and not it.along_path:
            f.tr.feature_frames += f.keyframe  # it crosses the lane: what a surface change may be backed by
            if (
                f.keyframe
            ):  # v26.6.11: ... counted in seconds (the sum of the gaps between its frames, a gap capped at 1 s)
                if f.tr.feature_last_t is not None:
                    f.tr.feature_s += min(f.t - f.tr.feature_last_t, 1.0)
                f.tr.feature_last_t = f.t
        if (
            it.group == "feature"
            and it.class_name in ("curb", "crosswalk")
            and it.lane_hit
            and it.contact_y * s.gh > s.gh - s.under_rows
            and it.bbox[2] - it.bbox[0] >= s.under_min_w
            and f.tr.feature_s >= s.policy.confirm_s - 1e-9
        ):
            # v26.1.11 (review 4, 159.8 s: the wrong "road"): only a curb / crosswalk that crossed the lane for
            # >= confirmS seconds can go *under* us (a fragment along the path or a flicker cannot); the timing rule
            # of ``_SurfaceTracker`` does the rest
            f.tr.under_last = f.t  # contact in the bottom rows inside the lane: under our feet
    if (
        s.decision is not None and s.decision.on
    ):  # v26.4.8: the learned head decides collision / speak of the danger items (role and urgency stay)
        _apply_decision(
            f.items,
            s.decision,
            s.wt_rows,
            {"speedMps": _r(f.ego_speed, 2), "stationary": f.stationary},
            s.roles,
            count_age=f.keyframe,
        )


def tracking_jump_final(s: RunState, f: FrameState) -> None:
    # (v26.2.12) the FINAL distance (after the map / solid snap) jumping is a glitch too: a thin item stays unspoken for ``thinStableS``
    if s.jump_cfg.get("enabled", False):
        for it in f.items:
            if it.coasting or it.ghost:
                continue
            f.tr = s.tracks[it.track_id]
            f.df, f.df_t = f.tr.df_prev, f.tr.df_prev_t
            f.tr.df_prev, f.tr.df_prev_t = it.distance_m, f.t
            if (
                f.df is not None
                and not it.clipped
                and f.t - f.df_t <= s.jump_cfg.get("maxGapS", 0.4) + 1e-9
                and min(f.df, it.distance_m) <= float(s.jump_cfg.get("nearM", 1e9))
                and abs(it.distance_m - f.df)
                > max(float(s.jump_cfg.get("minM", 1.0)), float(s.jump_cfg.get("frac", 0.4)) * f.df)
            ):
                f.tr.jump_t = f.t
            it.unstable = (it.thin or it.tree) and f.t - f.tr.jump_t < s.stable_s - 1e-9


def speech_passing(s: RunState, f: FrameState) -> None:
    if s.pass_cfg.get("enabled", False) and not f.stationary:
        for it in f.items:
            if _passing_close(it, s.pass_cfg):
                it.proximity = True


def tracking_confirm(s: RunState, f: FrameState) -> None:
    # confirmation: how many consecutive analysed frames each track has held its role
    f.seen_tracks = set()
    if not f.keyframe:
        # v26.4.9: confirmation counts keyframes: a propagated item holds its track's count (a changed role starts again)
        for it in f.items:
            f.tr = s.tracks[it.track_id]
            it.role_run = f.tr.role_run if f.tr.role == it.role else 1
            it.prox_run = f.tr.prox_run if it.proximity else 0
            it.role_s = f.t - f.tr.role_t0 if (f.tr.role == it.role and f.tr.role_t0 is not None) else 0.0
            it.prox_s = f.t - f.tr.prox_t0 if (it.proximity and f.tr.prox_t0 is not None) else -1.0
            f.seen_tracks.add(it.track_id)
        return
    for it in f.items:
        f.tr = s.tracks[it.track_id]
        if f.tr.role != it.role or f.tr.role_t0 is None:
            f.tr.role_t0 = f.t  # v26.6.11: the role run starts now
        f.tr.role_run = f.tr.role_run + 1 if f.tr.role == it.role else 1
        f.tr.role = it.role
        f.tr.context_seen = f.tr.context_seen or it.role == "context"
        it.role_run = f.tr.role_run
        it.role_s = f.t - f.tr.role_t0
        if not it.proximity:
            f.tr.prox_t0 = None
        elif f.tr.prox_t0 is None:
            f.tr.prox_t0 = f.t
        f.tr.prox_run = f.tr.prox_run + 1 if it.proximity else 0
        it.prox_run = f.tr.prox_run
        it.prox_s = f.t - f.tr.prox_t0 if f.tr.prox_t0 is not None else -1.0
        f.seen_tracks.add(it.track_id)
        if it.jumped:
            s.coast.hist.pop(it.track_id, None)  # the glitch is not a position to extrapolate from
        else:
            s.coast.observe(
                it,
                f.t,
                s.world,
                (f.ground_visible, *s.lens.bearing_range_deg()) if (s.side_on or s.hold.on) else None,
            )
            if s.hold.on:
                s.hold.observe(it, f.t, _hold_pose(s), f.ground_visible, s.policy.confirm_s)


def worldmap_keeps(s: RunState, f: FrameState) -> None:
    if s.smap is not None:
        for it in f.items:
            if it.group != "static":
                continue
            f.tr = s.tracks[it.track_id]
            if (
                s.smap.keeps(it) and it.settled and it.role_s >= s.policy.confirm_s - 1e-9 and not f.stationary
            ):  # a confirmed danger only
                if it.map_world is None:
                    s.smap.locate(it)
                f.tr.ghost_src = it
                f.tr.ghost_t0 = f.t if it.ghost and f.tr.ghost_t0 is None else (f.tr.ghost_t0 if it.ghost else None)
            else:
                f.tr.ghost_src = f.tr.ghost_t0 = None


def tracking_unseen(s: RunState, f: FrameState) -> None:
    for tid, tr in s.tracks.items():
        if tid not in f.seen_tracks:
            tr.role, tr.role_run, tr.present_run, tr.prox_run = "none", 0, 0, 0
            tr.role_t0 = tr.present_t0 = tr.prox_t0 = None
            if tr.under_last is not None and not tr.under_fired and f.t - tr.under_last <= s.under_gone_s + 1e-9:
                tr.under_fired = True  # a curb / crosswalk edge went under the user and out of view
                s.surface.note_evidence(f.t)


def memory(s: RunState, f: FrameState) -> None:
    # world memory: where are we, and which remembered (announced) object is each item?
    s.world.advance(
        f.t,
        f.dt,
        0.0
        if f.stationary
        else (
            f.ego_speed
            if s.fused is not None or s.ar_track is not None
            else (f.walk_cadence * s.step_len if f.walk_cadence else f.ego_speed)
        ),
        f.heading,
        s.smap.pose if s.smap is not None else None,
    )
    s.world.link(f.items, s.tracks, f.t)


def _map_kinds(s: RunState) -> Any:
    """The online map of this frame as the learned head reads it (``engine.worldtracks.learned.kind_grid``), None without a map."""
    sm = s.smap
    if sm is None or sm.classes is None:
        return None
    return wt_learned.kind_grid(sm.wm.kind[sm.classes], sm.cell, (int(sm.ob.oc), int(sm.ob.orow)))


def worldtracks(s: RunState, f: FrameState) -> None:
    f.wt_out = None
    if s.wtracks.on:
        f._t_wt = time.perf_counter()
        f.wt_out = s.wtracks.step(
            f.t,
            (s.world.x, s.world.y, s.world.theta) if s.world.theta is not None else None,
            [
                {
                    "tid": it.track_id,
                    "cls": it.class_name,
                    "family": it.family or it.label,
                    "group": it.group,
                    "static": _is_static_like(it),
                    "fwd": it.image_dl[0]
                    if (s.map_mode and it.image_dl)
                    else it.distance_m,  # map mode: the image measurement, not what the track itself placed
                    "right": it.image_dl[1] if (s.map_mode and it.image_dl) else it.lateral_m,
                    "depth": bool(it.from_depth),
                    "bboxH": float(it.bbox[3] - it.bbox[1]) if len(it.bbox) >= 4 else 0.0,  # learned association only
                }
                for it in f.items
                if f.keyframe and not (it.lane_part or it.ghost or it.coasting)
            ],
            _bottom_distance(
                s.smap.ob if s.smap is not None else None, s.horizon, s.settings.camera_height_m * f.k, s.gh, s.f
            ),
            _hidden_fn(s.smap.ob if s.smap is not None else None),
            _map_kinds(s) if s.wtracks.head is not None else None,
            predict_only=not f.keyframe,  # v26.4.9: a missed observation is not an unseen track
        )
        s.wtracks.ms.append((time.perf_counter() - f._t_wt) * 1000.0)
        if s.smap is not None and s.smap.wm.fusion.tr is not None:  # v26.5.13: the seen movers feed the traffic layer
            s.smap.wm.fusion.traffic_update(
                f.t, f.wt_out, s.smap.pose
            )  # (read by the NEXT frame's map snapshot, as build())
        if s.roles.get("courseSource", "image") == "world":
            # read by motion_roles of the NEXT frame (roles run before this stage)
            s.wt_course = _world_courses(f.wt_out)
        if (
            s.decision is not None and s.decision.on
        ):  # v26.4.8: read by the decision at the end of motion_roles of the NEXT frame
            s.wt_rows = decision_features.world_index(f.wt_out)
        if s.policy.pred_on and s.world.theta is not None:
            _predict_velocities(f.items, s.wtracks, f.t, math.radians(s.world.theta), s.policy.cfg["predictive"])


def egostate_pathchange(s: RunState, f: FrameState) -> None:
    # 9. path change
    f.path_change = f.turned or (
        s.config["pathChange"]["onSurfaceChange"] and f.adopted is not None and f.adopted[0] is not None
    )
    if f.path_change:
        s.policy.clear_context(f.t)
        if s.recalibrate:
            s.anchor.reset()
            if s.plane:
                s.gait_check = _DepthScale(s.ego_cfg, s.dist_cfg)
            elif s.dscale.freeze:
                s.dscale = _DepthScale(s.ego_cfg, s.dist_cfg)
                s.dscale.freeze = True
        _log(f"t={f.t:.1f}s path change ({'turn' if f.turned else 'surface'}); context memory cleared")
    s.policy.observe_context(
        f.t, {it.family or it.label for it in f.items if it.role in ("context", "danger") and _is_static_like(it)}
    )


def _free_wait_first(s: RunState) -> float | None:
    """``blocked.mobile.freeWaitFirstS`` (None = absent or negative: off, the blockage phrase replaces its blocker's at once)."""
    v = s.blk_cfg.get("freeWaitFirstS")
    return None if v is None or float(v) < 0 else float(v)


def _free_ready(s: RunState, f: FrameState, since: float) -> bool:
    """v26.5.8 / v26.5.10 (``blocked.mobile.freeWaitS`` / ``freeWaitFirstS``, review 4, 25.83 s: "it continues at 1", the user's answer F: "wait ~1 s
    and say continues 1"): may the blockage be said yet? One whose blocker's phrase was taken (``speech.blockedTake``: first sight) is said
    ``freeWaitFirstS`` after it was first seen, with the free direction of that moment (the first free ray can be the lone one on the wrong side:
    25.5 s "continues 11:15", from 25.67 s "continues 1"); any other one as soon as it has a free direction, or after ``freeWaitS``."""
    first = _free_wait_first(s)
    if first is not None and s.policy.take_t >= f.t - since - 1e-9:
        return bool(since >= first - 1e-9)
    return bool(f.blk.get("free") or since >= float(s.blk_cfg.get("freeWaitS", 0.0)) - 1e-9)


def speech(s: RunState, f: FrameState) -> None:
    # speech
    # context waits for the first surface (up to the old debounce, no longer: the persistence needed
    # to *announce* a surface is longer now, but the scene summary must not wait for it)
    f.surface_known = s.surface.stable is not None or f.t - s.first_t >= s.config["surfaces"]["debounceSeconds"] - 1e-9
    if f.ego_speed is not None:
        s.policy.travel_steps += f.ego_speed * f.dt / s.step_len
    s.policy.stationary = f.stationary
    s.policy.ego_u = f.ego_speed
    if s.wfollow.on:  # v26.2.13: walls the user walks along (no phrase, no new beep episode)
        s.wfollow.advance(f.dt, 0.0 if f.stationary else f.ego_speed)
        s.wfollow.observe(f.t, f.items)
    if (
        s.policy.pred_meas_floor > 0
    ):  # v26.2.12: the speed the static witnesses really close at (over the last measuredWindowS)
        f.w_now = [
            it.closing
            for it in f.items
            if _speed_witness(it) and it.closing is not None and 0.0 <= it.closing <= s.ego_cfg["speedMaxMps"]
        ]
        if f.w_now:
            s.meas_hist.append((f.t, float(np.median(f.w_now))))
        s.meas_hist[:] = [h for h in s.meas_hist if h[0] >= f.t - s.meas_win - 1e-9]
        s.policy.ego_meas = float(np.median([h[1] for h in s.meas_hist])) if len(s.meas_hist) >= 3 else None
    if s.policy.silent_on and s.wtracks.on:  # v26.5.8: "started moving" is a start measured on the world track
        s.policy.world_speed = {
            it.track_id: math.hypot(e["vx"], e["vy"])
            for it in f.items
            if it.group == "moving"
            for e in [_trusted_track(s.wtracks, it.track_id, f.t)]
            if e is not None
        }
    s.policy.observe_movers(f.t, f.items, s.tracks)
    s.policy.blocked_pending = None
    f.blk_early = False
    if (
        s.policy.take_on
        and s.blk_cfg.get("enabled", False)
        and s.smap is not None
        and not f.stationary
        and f.ego_speed
        and s.world.theta is not None
        and not s.blk_open
        and f.t - s.blk_last_t >= float(s.blk_cfg.get("cooldownS", 5.0))
    ):  # v26.5.9: a blockage that could be said now (its blocker's own phrase is replaced by it, ``speech.blockedTake``)
        f.blk, f.blk_early = s.smap.blocked_ahead(s.blk_cfg), True
        if f.blk is not None and f.blk.get("wideOk", True):
            f.th_ = math.radians(s.world.theta)
            f.bx = s.world.x + math.sin(f.th_) * f.blk["cfwd"] + math.cos(f.th_) * f.blk["cright"]
            f.by = s.world.y + math.cos(f.th_) * f.blk["cfwd"] - math.sin(f.th_) * f.blk["cright"]
            if s.blk_pos is None or math.hypot(f.bx - s.blk_pos[0], f.by - s.blk_pos[1]) > float(
                s.blk_cfg.get("sameSpotM", 3.0)
            ):
                s.policy.blocked_pending = (f.bx, f.by)
    f.speech = s.policy.step(f.t, f.items, s.tracks, f.surface_known)
    if s.policy.rule9b_t == f.t:
        _log(f"t={f.t:.1f}s rule 9b: a final for a never-named background item inside a danger run is silent")
    if f.speech is None:
        f.speech = s.policy.away_speech(f.t, f.items)  # v26.2.13: a danger that left the lane by its own motion
    if f.speech is None:
        f.speech = s.policy.motion_speech(
            f.t, f.items, s.tracks
        )  # v26.2.14: "cutting in front" / "moving away" ahead, from the person's own velocity
    if f.speech is None and s.policy.quiet_t == f.t:
        s.blk_run = 0
    elif (
        f.speech is None
        and s.blk_cfg.get("enabled", False)
        and s.smap is not None
        and not f.stationary
        and f.ego_speed
        and s.world.theta is not None
    ):
        if not f.blk_early:
            f.blk = s.smap.blocked_ahead(s.blk_cfg)
        s.blk_run = (
            s.blk_run + 1 if f.blk is not None and f.blk["kind"] == s.blk_kind else (1 if f.blk is not None else 0)
        )  # confirmed as one kind
        if s.blk_run == 1:
            s.blk_start_t = f.t  # v26.5.8: when this blockage was first seen (``blocked.freeWaitS``)
        s.blk_kind = f.blk["kind"] if f.blk is not None else None
        if f.t - s.blk_seen_t > float(s.blk_cfg.get("clearS", 2.0)):
            s.blk_open = False
            s.policy.blocked_spot = None
        if f.blk is not None:
            s.blk_seen_t = f.t
        if (
            f.blk is not None
            and not s.blk_open
            and f.blk.get("wideOk", True)
            and (
                (
                    s.policy.take_t == f.t and _free_wait_first(s) is None
                )  # v26.5.9: its blocker's phrase was just consumed: this phrase is its replacement, now
                or (
                    _free_ready(s, f, f.t - s.blk_start_t)
                    # v26.5.8: the free direction is the most useful part: wait a moment for it (mobile)
                    and f.t - s.blk_start_t >= float(s.blk_cfg.get("confirmS", 0.3)) - 1e-9  # v26.6.11: seconds
                    and f.t - s.blk_last_t >= float(s.blk_cfg.get("cooldownS", 5.0))
                    and s.policy._gap_ok(f.t, priority=True)
                )
            )
        ):
            f.th_ = math.radians(s.world.theta)
            f.bx = s.world.x + math.sin(f.th_) * f.blk["cfwd"] + math.cos(f.th_) * f.blk["cright"]
            f.by = s.world.y + math.cos(f.th_) * f.blk["cfwd"] - math.sin(f.th_) * f.blk["cright"]
            if s.blk_pos is None or math.hypot(f.bx - s.blk_pos[0], f.by - s.blk_pos[1]) > float(
                s.blk_cfg.get("sameSpotM", 3.0)
            ):
                steps_, pred_ = s.policy.blocked_steps(f.blk, s.step_len, s.blk_cfg)
                f.txt = s.policy.blocked_text(f.blk, steps_, s.blk_cfg)
                f.speech = s.policy._event(f.t, "feature", f.txt, None)
                f.speech["blocked"] = {
                    k: f.blk[k]
                    for k in (
                        "kind",
                        "share",
                        "clearM",
                        "bearingDeg",
                        "clock",
                        "blockClock",
                        "endClass",
                        "cfwd",
                        "cright",
                        "blocker",
                        "walkway",
                    )
                    if k in f.blk
                }
                # v26.5.10: the near edge the number is based on (a phone's event only)
                if pred_ is not None:
                    f.speech["predicted"] = pred_
                    f.speech["blocked"]["nearM"] = f.blk.get("nearM")
                s.blk_last_t, s.blk_pos, s.blk_open = f.t, (f.bx, f.by), True
                s.policy.blocked_spot = (f.bx, f.by)
    elif f.speech is not None:  # noqa: SIM114
        s.blk_run = 0
    elif s.blk_cfg.get("enabled", False):
        s.blk_run = 0
    if f.speech:
        s.events.append(f.speech)


def sounds_beeps(s: RunState, f: FrameState) -> None:
    f.beeping = [
        it
        for it in f.items
        if it.role == "danger"
        and it.collision
        and it.settled
        and it.role_s >= s.policy.confirm_s - 1e-9
        and it.steps <= s.config["tones"].get("maxSteps", s.roles["dangerSteps"])
    ]
    if s.wfollow.on:
        for it in f.beeping:  # a wall due a beep, real or quiet, is a wall event (the memory of the quiet rules)
            if it.class_name in s.wfollow.classes and s.wfollow.candidate(f.t, it):
                s.policy.note_wall(f.t, it)
    if s.follow_cfg.get("enabled", False) and f.beeping:
        f.beeping = [it for it in f.beeping if not _followed_wall(it, f.t, s.follow, s.follow_cfg)]
    if s.wfollow.on and f.beeping:
        f.beeping = [it for it in f.beeping if not s.wfollow.quiet(f.t, it, float(s.follow_cfg.get("gapS", 1.5)))]
    if s.wfollow.on:
        for it in f.beeping:
            if it.class_name in s.wfollow.classes:
                s.wfollow.beeped(f.t, it)
    # a stream of beeps (>= 2 frames in a row) is danger activity; a single pass-by beep is not (review 8, 6.2 s: the building at 2
    # steps right after the first beep of a passing person was a wanted context phrase)
    s.beep_run = s.beep_run + 1 if f.beeping else 0
    s.beep_t0 = (f.t if s.beep_t0 is None else s.beep_t0) if f.beeping else None  # v26.6.11: the streak counts seconds
    if s.beep_t0 is not None and f.t - s.beep_t0 >= float(s.config["tones"].get("streakS", 0.3)) - 1e-9:
        s.policy.last_beep_t = f.t
    s.frame_collision.append(
        (min(f.beeping, key=lambda it: it.steps) if f.beeping else None, {it.track_id for it in f.items})
    )
    f.near_soft = [it for it in f.items if it.proximity and it.settled and it.prox_s >= s.policy.confirm_s - 1e-9]
    hold = float((s.policy.sidebeep_cfg or {}).get("holdS", 1.0))
    if (
        s.policy.side_beeps
    ):  # v26.5.9 (``speech.sideBeep``): a new wall right beside us, a soft beep instead of the phrase
        f.near_soft += [
            it
            for it in f.items
            if it.settled and f.t - s.policy.side_beeps.get(it.track_id, -math.inf) <= hold and it not in f.near_soft
        ]
    s.frame_proximity.append(
        (min(f.near_soft, key=lambda it: it.steps) if f.near_soft else None, {it.track_id for it in f.items})
    )


def output_frame(s: RunState, f: FrameState) -> None:
    f.speed_known = f.ego_speed is not None
    s.frames_out.append(
        {
            "index": f.i,
            "t": round(f.t, 4),
            "horizonY": round(s.horizon, 4),
            "horizonEstimated": f.raw is not None
            or bool(s.hz_abs),  # v26.5.7: the phone's horizon is measured (gravity) every frame
            "region": None
            if f.region is None
            else {"surface": f.region.group, "label": f.region.label, "rows": _region_rows(f.region)},
            "lane": _lane_polygon(
                f.geo, s.lane_half, s.roles["dangerSteps"] * s.step_len, s.geo_cfg.get("dangerConeFromM")
            ),
            "ego": {
                "speedMps": _r(f.ego_speed, 2),
                "cadenceHz": _r(f.cadence, 2),
                "stepLengthM": round(s.step_len, 2),
                "headingDeg": _r(f.heading, 1),
                "stationary": f.stationary,
                **f.ego_sens,
                **f.ego_pose,
                "depthAnchor": _r(f.a_now, 4),
                "depthAnchorMode": s.anchor_mode,
                "depthPitchDeg": _r(s.anchor.pitch_deg, 1) if s.plane else None,
                "depthCameraHeightUnits": _r(s.anchor.height_units, 4) if s.plane else None,
                "depthGaitCheck": _r(s.gait_check.value, 3) if s.plane else None,
                "depthScale": f.depth_scale_out,
                "depthScaleSource": "none" if s.depth_maps is None or f.ds is None else s.depth_scale_source,
                "depthLevel": None if not s.relative or f.ds is None else _r(f.ds, 4),
                "depthLevelSource": None if not s.relative or f.ds is None else s.c_source,
                "scale": round(s.scale.value, 3),
                "scaleSource": "gait" if s.scale.from_gait else "prior" if s.scale.k is not None else "none",
                "estimated": {"speed": f.speed_known, "cadence": f.cadence is not None, "stepLength": False},
                "groundVisibleFromM": _r(f.ground_visible, 2),
                **_lidar_ego(s, f),
                **({"walkYawDeg": _r(f.walk_yaw, 2), "walkYawSource": f.walk_src} if s.walk_on else {}),
            },
            "pathChange": bool(f.path_change),
            **({"keyframe": bool(f.keyframe)} if s.kf_every > 1 else {}),
            **({"depthCorrection": f.dc_rep} if f.dc_rep is not None else {}),
            **({"corridor": f.corridor_out} if s.smap is not None else {}),
            **({"faceEdgeLines": s.smap.fe_lines} if s.smap is not None and s.smap.fe_lines else {}),
            **({"worldTracks": f.wt_out} if f.wt_out is not None else {}),
            "hazards": [_hazard_json(it, s.gh, s.gw, s.full_all) for it in sorted(f.items, key=lambda it: it.steps)],
        }
    )


def export_spoken(events: list[dict[str, Any]]) -> None:
    """v26.6.0 (``speech.noCut.unspoken``): the exported ``text`` of a merged phrase is what was spoken (``spokenText``, dropped); the part
    merged in after it was handed to the speech queue stays as ``unspoken`` (with ``merged: true``)."""
    for e in events:
        if "spokenText" in e:
            e["text"] = e.pop("spokenText")


def finish(s: RunState) -> tuple[dict[str, Any], dict[str, Any]]:
    s.tone_events, s.episodes = _tone_events(
        s.frame_collision,
        s.times,
        s.config["tones"],
        s.frame_proximity,
        s.cw_marks,
        resolve_sounds(s.config["tones"], s.sounds),
    )
    export_spoken(s.events)
    s.events.extend(s.tone_events)
    s.events.extend(s.episodes)
    s.events.sort(key=lambda e: (e["t"], e["type"] != "speech", e["type"] != "beeps"))
    s.version = s.config["version"]
    s.hazards_doc = {
        "version": s.version,
        "projection": "rectilinear",  # a fixed output label since v26.6.3 (the lens is always a pinhole); the parity corpus carries it
        "distanceSource": s.source,
        "settings": {
            "mount": s.settings.mount,
            "hfovDeg": s.settings.hfov_deg,
            **({"lens": s.k_lens.to_dict("K")} if s.k_lens is not None else {}),
            **(
                {"groundGeometry": "tilt"} if s.tilt else {}
            ),  # v26.5.7: the map's surfaces / laterals use the tilted pinhole (phone, depth distances)
            "cameraHeightM": s.settings.camera_height_m,
            "laneHalfWidthM": s.lane_half,
            "priorStepLengthM": s.step_len0,
            "stepLengthM": s.step_len0 if s.step_source in ("gps", "noGps") else s.settings.step_length_m,
            "stepLengthSource": s.step_source,
            "gpsStepWindowsS": s.step_windows_s,
            **({"gpsStep": s.step_info} if s.step_info else {}),
            "userHeightM": s.settings.user_height_m,
            # the step length per metre of height behind the prior (body mode only)
            **({"stepRatio": round(float(s.settings.step_ratio), 4)} if s.settings.step_ratio is not None else {}),
            "cameraLocation": s.settings.camera_location,
            "cameraSide": s.settings.camera_side,
            "lateralOffsetM": s.lat_off,
            "objectDistance": getattr(s.settings, "object_distance", "depth"),
            "useHorizon": bool(getattr(s.settings, "use_horizon", True)),
        },
        "gridW": s.gw,
        "gridH": s.gh,
        "egoAvailable": True,
        "frames": s.frames_out,
    }
    if s.smap is not None:
        s.hazards_doc["settings"]["onePose"] = True
    if s.pose_info is not None:  # v26.4.4: only when poseSource is not the default, so legacy output is unchanged
        s.hazards_doc["settings"]["ego"] = s.pose_info
    if s.map_mode:
        s.hazards_doc["settings"]["sourceMode"] = "map"
        s.hazards_doc["settings"]["sourceCounts"] = dict(s.src_counts)
    if s.policy.pred_on:
        s.hazards_doc["settings"]["predictive"] = dict(s.policy.pred_stats)
    s.hazards_doc["settings"].update(
        {
            "headingSource": s.heading_source,
            # v26.6.4: fixed labels (the cadence and the stationary state always come from the IMU); the keys stay for the parity corpus
            "cadenceSource": "imu",
            "stationarySource": "imu",
            "horizonSource": s.hz_source,
            "gyroBiasDegPerS": s.sser["info"].get("biasDegPerS"),
            "gyroBiasSource": s.sser["info"].get("biasSource"),
            "gpsUpdates": s.sser["info"].get("gpsUpdates", 0) if s.heading_source == "imu+gps" else 0,
        }
    )
    if s.cell_scale.on:  # v26.5.3
        s.hazards_doc["settings"]["cells"] = {**s.cell_scale.info(), "keys": s.cell_keys}
    if s.walk_on:  # v26.5.1
        s.hazards_doc["settings"]["walkingFrame"] = {
            "mode": "walking",
            "estimator": s.walk_label,
            **(s.walk_info if s.ar_walk is None else s.ar_walk.info()),
            **(
                {}
                if s.ar_walk is None or s.walk_base is None
                else {"fallback": s.walk_base, "fallbackInfo": s.walk_info}
            ),
        }
    if s.obj_factor is not None or s.lidar is not None:  # v26.5.2: anchored depth
        s.hazards_doc["settings"]["depthMobile"] = {
            **({"objectFactor": s.obj_factor} if s.obj_factor is not None else {}),
            **({"lidar": {k: s.lidar.cfg[k] for k in ("nearM", "blendM", "holdOut")}} if s.lidar is not None else {}),
        }
    if s.coast.on:
        for tid in list(s.coast.active):
            s.coast._end(tid, float(s.times[-1]) if s.n else 0.0, "end")
        s.hazards_doc["coast"] = {"episodes": s.coast.episodes}
    if s.pb_on:
        s.hazards_doc["people"] = {"counts": s.pb_counts, "log": s.pb_log}
    if s.hold.on:
        for tid in list(s.hold.active):
            s.hold._end(tid, float(s.times[-1]) if s.n else 0.0, "end")
        s.hazards_doc["hold"] = {"episodes": s.hold.episodes}
    if s.wtracks.on:
        s.hazards_doc["worldTracksSettings"] = dict(s.wtracks.cfg)
        if (
            s.wtracks.cfg["model"] == "rule"
        ):  # v26.4.6: the learned-head keys are written only when asked for (0 drift of the doc)
            for k in wt_mod.LEARNED_KEYS:
                s.hazards_doc["worldTracksSettings"].pop(k, None)
        else:  # what actually ran: learned, or the fallback and why
            s.hazards_doc["worldTracksSettings"]["modelActive"] = s.wtracks.model_active
            s.hazards_doc["worldTracksSettings"]["fallback"] = s.wtracks.fallback
        LAST_WORLD_TRACKS_MS[:] = s.wtracks.ms
    if (
        s.decision is not None and s.decision.cfg["model"] != "rule"
    ):  # v26.4.8: written only when asked for (0 drift of the doc under rule)
        s.hazards_doc["decisionSettings"] = s.decision.doc()
    if s.kf_every > 1:  # v26.4.9: only when asked for (0 drift of the doc at the default)
        s.hazards_doc["settings"]["keyframeEvery"] = s.kf_every
    if s.window is not None:  # absent for full-frame runs (their output is unchanged)
        s.hazards_doc["window"] = dict(s.window)
    return s.hazards_doc, {"version": s.version, "events": s.events}


STAGES: list[Stage] = [
    Stage(
        "surface_region",
        (
            "adopted",
            "config",
            "grid",
            "group",
            "ids",
            "keyframe",
            "lane_half",
            "policy",
            "prev_group",
            "region",
            "smap",
            "surface",
            "t",
        ),
        (
            "adopted",
            "group",
            "prev_group",
            "prev_left",
            "prev_right",
            "region",
        ),
        "surfaces",
        surface_region,
    ),
    Stage(
        "surface_horizon",
        (
            "a_b",
            "config",
            "dt",
            "first_t",
            "geo_cfg",
            "h_state",
            "horizon",
            "keyframe",
            "last_estimate_t",
            "max_step",
            "prev_left",
            "prev_right",
            "raw",
            "raws",
            "ref_s",
            "region",
            "settings",
            "step",
            "t",
            "target",
            "warm",
            "win_bounds",
        ),
        (
            "a_b",
            "first_t",
            "h_state",
            "horizon",
            "last_estimate_t",
            "max_step",
            "prev_left",
            "prev_right",
            "raw",
            "step",
            "target",
            "warm",
        ),
        "geometry",
        surface_horizon,
    ),
    Stage(
        "egosignals_lookup",
        (
            "_roll",
            "ar_cut",
            "ar_track",
            "ar_walk",
            "arkit_pan",
            "cad",
            "cadence",
            "ego_cfg",
            "ego_sens",
            "flow_hcum",
            "fused",
            "g_now",
            "gd_geo",
            "gd_on",
            "gps_scale",
            "h_state",
            "hcum",
            "hz_off",
            "i",
            "j",
            "lens",
            "mser",
            "mt",
            "pitch_now",
            "roll_on",
            "roll_now",
            "sser",
            "stat",
            "stationary",
            "step_len0",
            "t",
            "walk_cadence",
            "walk_base",
            "walk_on",
            "walk_psi",
            "walk_src",
            "walk_valid",
            "walk_yaw",
        ),
        (
            "_roll",
            "cad",
            "cadence",
            "ego_pose",
            "ego_sens",
            "flow_heading",
            "g_now",
            "ground_visible",
            "hcum",
            "heading",
            "horizon",
            "j",
            "mt",
            "pitch_now",
            "roll_now",
            "stat",
            "stationary",
            "step_len",
            "walk_cadence",
            "walk_src",
            "walk_yaw",
        ),
        "ego",
        egosignals_lookup,
    ),
    Stage(
        "surface_crosswalk",
        (
            "config",
            "crosswalk",
            "cw_change",
            "cw_class",
            "cw_marks",
            "grid",
            "keyframe",
            "stationary",
            "t",
        ),
        ("cw_change",),
        "surfaces",
        surface_crosswalk,
    ),
    Stage(
        "detection",
        (
            "_roll",
            "a_cells",
            "a_hz",
            "a_raw",
            "anchor",
            "anchor_horizon",
            "anchor_rows",
            "config",
            "depth_maps",
            "depth_rows_frac",
            "depth_t",
            "dist_cfg",
            "dmap",
            "dt",
            "f",
            "geo",
            "geo_cfg",
            "gh",
            "grid",
            "gw",
            "horizon",
            "ids",
            "items",
            "j",
            "k",
            "k_lens",
            "keyframe",
            "lane_half",
            "lat_off",
            "lens",
            "lid_scale",
            "lidar",
            "obj_factor",
            "obj_lut",
            "plane",
            "plane_fit_off",
            "region",
            "relative",
            "roles",
            "roll_on",
            "scale",
            "settings",
            "t",
            "tilt",
            "walk_yaw",
        ),
        (
            "a_cells",
            "a_hz",
            "a_raw",
            "dmap",
            "geo",
            "items",
            "j",
            "k",
            "lid_scale",
        ),
        "geometry",
        detection,
    ),
    Stage(
        "tracking",
        (
            "a_c",
            "a_t",
            "anchor",
            "d_s",
            "dt",
            "f",
            "flow_heading",
            "geo",
            "gh",
            "horizon",
            "hz_abs",
            "items",
            "k",
            "keyframe",
            "lat_off",
            "lid_scale",
            "matches",
            "min_span",
            "mover",
            "next_id",
            "next_lane_part_id",
            "pan_deg_per_frac",
            "pan_shift",
            "people_classes",
            "prev_heading",
            "raw_closing",
            "ref_s",
            "relative",
            "settings",
            "t",
            "tid",
            "tr",
            "tracks",
            "trk",
            "warm",
        ),
        (
            "a_c",
            "a_t",
            "d_s",
            "last_hard_pan_t",
            "matches",
            "min_span",
            "next_id",
            "next_lane_part_id",
            "pan_shift",
            "prev_heading",
            "raw_closing",
            "tid",
            "tr",
            "tracks",
        ),
        "tracking",
        tracking,
    ),
    Stage(
        "depthscale",
        (
            "a_now",
            "anchor",
            "c_source",
            "corrector",
            "d_use",
            "dc_rep",
            "dmap",
            "ds",
            "dscale",
            "dt",
            "gait_check",
            "gcheck",
            "gd_cfg",
            "gd_geo",
            "gd_on",
            "gh",
            "grid",
            "horizon",
            "hsig",
            "items",
            "keyframe",
            "lat_off",
            "level",
            "level_prior",
            "lid_scale",
            "nl_curve",
            "far_curve",
            "far_reach",
            "obj_mode",
            "plane",
            "prior_c",
            "r",
            "raw_c",
            "region",
            "relative",
            "sc_total",
            "scale",
            "sig_rows",
            "smap",
            "source",
            "step_len",
            "tilt_features",
            "surf_lut",
            "t",
            "tr",
            "tracks",
            "trk",
            "walk_cadence",
            "walls",
            "wit",
        ),
        (
            "a_now",
            "c_source",
            "d_use",
            "dc_rep",
            "depth_scale_source",
            "ds",
            "level",
            "prior_c",
            "r",
            "raw_c",
            "sc_total",
            "sig_rows",
            "tr",
            "walls",
            "wit",
            "y_l",
        ),
        "distance",
        depthscale,
    ),
    Stage(
        "tracking_jump",
        (
            "d_before",
            "d_before_t",
            "items",
            "jump_cfg",
            "keyframe",
            "reset_classes",
            "t",
            "tr",
            "tracks",
        ),
        (
            "d_before",
            "d_before_t",
            "tr",
        ),
        "distance",
        tracking_jump,
    ),
    Stage(
        "egostate",
        (
            "a_now",
            "ar_track",
            "cadence",
            "config",
            "depth_distances",
            "depth_maps",
            "dt",
            "ego",
            "ego_cfg",
            "ego_hist",
            "ego_hist_t0",
            "ego_speed",
            "ego_win",
            "fused",
            "heading",
            "held_speed",
            "held_t",
            "i",
            "items",
            "keyframe",
            "last_hard_pan_t",
            "mover",
            "ref_s",
            "relative",
            "roles",
            "scale",
            "source",
            "stationary",
            "step_len",
            "t",
            "walk_cadence",
        ),
        (
            "depth_distances",
            "ego_hist_t0",
            "ego_motion",
            "ego_settled",
            "ego_speed",
            "ego_win",
            "held_speed",
            "held_t",
            "turned",
        ),
        "ego",
        egostate,
    ),
    Stage(
        "keyframe_propagate",
        (
            "keyframe",
            "kf_every",
        ),
        ("items",),
        "perception",
        keyframe_propagate,
    ),
    Stage(
        "depthscale_report",
        ("a_now", "anchor", "depth_maps", "depth_scale_out", "ds", "level", "plane", "relative", "settings"),
        ("depth_scale_out",),
        None,
        depthscale_report,
    ),
    Stage(
        "worldmap_step",
        (
            "anchor",
            "ar_track",
            "dc_rep",
            "depth_scale_out",
            "dmap",
            "ego_motion",
            "ego_pose",
            "ego_sens",
            "ego_speed",
            "frame_in",
            "g",
            "grid",
            "heading",
            "horizon",
            "i",
            "items",
            "keyframe",
            "lid_scale",
            "map_mode",
            "map_ms",
            "plane",
            "scale",
            "seen_now",
            "smap",
            "src_cfg",
            "src_counts",
            "stationary",
            "step_len",
            "t",
            "tracks",
            "walk_on",
            "walk_yaw",
            "wtracks",
        ),
        (
            "corridor_out",
            "frame_in",
            "g",
            "seen_now",
        ),
        "source",
        worldmap_step,
    ),
    Stage(
        "keyframe_hold",
        (
            "keyframe",
            "kf_every",
        ),
        (),
        "perception",
        keyframe_hold,
    ),
    Stage(
        "tracking_coast",
        (
            "coast",
            "dt",
            "ground_visible",
            "hold",
            "hold_pose",
            "items",
            "keyframe",
            "lane_half",
            "map_mode",
            "policy",
            "real",
            "smap",
            "src_cfg",
            "stationary",
            "step_len",
            "t",
            "tracks",
            "walk_cadence",
            "walk_yaw",
            "world",
            "wtracks",
        ),
        (
            "hold_pose",
            "real",
        ),
        "coast",
        tracking_coast,
    ),
    Stage(
        "motion_roles",
        (
            "along",
            "base",
            "c_rate",
            "decision",
            "ego",
            "ego_motion",
            "ego_settled",
            "ego_speed",
            "gait_check",
            "gh",
            "heading",
            "items",
            "keyframe",
            "labels",
            "lane_half",
            "lens",
            "lid_scale",
            "mover",
            "parked_labels",
            "pb_on",
            "plane",
            "policy",
            "region",
            "roles",
            "settings",
            "smap",
            "source",
            "span",
            "src_cfg",
            "stationary",
            "step_len",
            "t",
            "tau",
            "thin_pole",
            "tr",
            "tracks",
            "tree_cfg_run",
            "trk",
            "under_min_w",
            "under_rows",
            "valid",
            "weak_lost",
            "wt_course",
            "wt_rows",
        ),
        (
            "along",
            "base",
            "c_rate",
            "span",
            "tau",
            "tr",
            "valid",
            "weak_lost",
        ),
        "roles",
        motion_roles,
    ),
    Stage(
        "tracking_jump_final",
        ("df", "df_t", "items", "jump_cfg", "stable_s", "t", "tr", "tracks"),
        ("df", "df_t", "tr"),
        "distance",
        tracking_jump_final,
    ),
    Stage(
        "speech_passing",
        ("items", "pass_cfg", "stationary"),
        (),
        "beeps",
        speech_passing,
    ),
    Stage(
        "tracking_confirm",
        (
            "coast",
            "ground_visible",
            "hold",
            "items",
            "keyframe",
            "lens",
            "policy",
            "seen_tracks",
            "side_on",
            "t",
            "tr",
            "tracks",
            "world",
        ),
        (
            "seen_tracks",
            "tr",
        ),
        None,
        tracking_confirm,
    ),
    Stage(
        "worldmap_keeps",
        ("items", "policy", "smap", "stationary", "t", "tr", "tracks"),
        ("tr",),
        None,
        worldmap_keeps,
    ),
    Stage(
        "tracking_unseen",
        ("seen_tracks", "surface", "t", "tracks", "under_gone_s"),
        (),
        "surfaces",
        tracking_unseen,
    ),
    Stage(
        "memory",
        (
            "ar_track",
            "dt",
            "ego_speed",
            "fused",
            "heading",
            "items",
            "smap",
            "stationary",
            "step_len",
            "t",
            "tracks",
            "walk_cadence",
            "world",
        ),
        (),
        "memory",
        memory,
    ),
    Stage(
        "worldtracks",
        (
            "_t_wt",
            "decision",
            "f",
            "gh",
            "horizon",
            "items",
            "k",
            "keyframe",
            "map_mode",
            "policy",
            "roles",
            "settings",
            "smap",
            "t",
            "world",
            "wt_out",
            "wtracks",
        ),
        (
            "_t_wt",
            "wt_course",
            "wt_out",
            "wt_rows",
        ),
        "worldTracks",
        worldtracks,
    ),
    Stage(
        "egostate_pathchange",
        (
            "adopted",
            "anchor",
            "config",
            "dist_cfg",
            "dscale",
            "ego_cfg",
            "items",
            "path_change",
            "plane",
            "policy",
            "recalibrate",
            "t",
            "turned",
        ),
        ("dscale", "gait_check", "path_change"),
        "pathChange",
        egostate_pathchange,
    ),
    Stage(
        "speech",
        (
            "blk",
            "blk_cfg",
            "blk_early",
            "blk_kind",
            "blk_last_t",
            "blk_open",
            "blk_pos",
            "blk_run",
            "blk_seen_t",
            "blk_start_t",
            "bx",
            "by",
            "config",
            "dt",
            "ego_cfg",
            "ego_speed",
            "events",
            "first_t",
            "items",
            "meas_hist",
            "meas_win",
            "policy",
            "smap",
            "speech",
            "stationary",
            "step_len",
            "surface",
            "surface_known",
            "t",
            "th_",
            "tracks",
            "txt",
            "w_now",
            "wfollow",
            "world",
            "wtracks",
        ),
        (
            "blk",
            "blk_early",
            "blk_kind",
            "blk_last_t",
            "blk_open",
            "blk_pos",
            "blk_run",
            "blk_seen_t",
            "blk_start_t",
            "bx",
            "by",
            "speech",
            "surface_known",
            "th_",
            "txt",
            "w_now",
        ),
        "speech",
        speech,
    ),
    Stage(
        "sounds_beeps",
        (
            "beep_run",
            "beep_t0",
            "beeping",
            "config",
            "follow",
            "follow_cfg",
            "frame_collision",
            "frame_proximity",
            "items",
            "near_soft",
            "policy",
            "roles",
            "t",
            "wfollow",
        ),
        ("beep_run", "beep_t0", "beeping", "near_soft"),
        "tones",
        sounds_beeps,
    ),
    Stage(
        "output_frame",
        (
            "a_now",
            "anchor",
            "anchor_mode",
            "c_source",
            "cadence",
            "corridor_out",
            "dc_rep",
            "depth_maps",
            "depth_scale_out",
            "depth_scale_source",
            "ds",
            "ego_pose",
            "ego_sens",
            "ego_speed",
            "frames_out",
            "full_all",
            "gait_check",
            "geo",
            "geo_cfg",
            "gh",
            "ground_visible",
            "gw",
            "heading",
            "horizon",
            "hz_abs",
            "i",
            "items",
            "keyframe",
            "kf_every",
            "lane_half",
            "path_change",
            "plane",
            "raw",
            "region",
            "relative",
            "roles",
            "scale",
            "smap",
            "speed_known",
            "stationary",
            "step_len",
            "t",
            "walk_on",
            "walk_src",
            "walk_yaw",
            "wt_out",
        ),
        ("speed_known",),
        None,
        output_frame,
    ),
]
