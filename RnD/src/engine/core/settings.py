"""Collision settings: the resolved camera / body / distance configuration and the legacy timing constants."""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from engine.core.log import warn_once

if TYPE_CHECKING:
    from engine.core.lens import Lens

__all__ = [
    "AUTO_FISHEYE_HFOV_DEG",
    "DISTANCE_SOURCES",
    "HORIZON_HOLD_S",
    "MIN_TRACK_AGE_S",
    "OBJECT_DISTANCES",
    "SIDE_SIGN",
    "WARMUP_S",
    "CollisionSettings",
    "mobile_height_prior",
    "resolve_projection",
    "resolve_settings",
    "step_ratio",
]

HORIZON_HOLD_S = 3.0  # keep the last good horizon this long when the estimate fails (not in the contract)
# the horizon is the mean of the raw estimates until it has had time to settle (no silence: v26.1.15)
WARMUP_S = 1.5
# a track must have lived this long before it may speak or beep (not in the first WARMUP_S of a run)
MIN_TRACK_AGE_S = 0.5


@dataclass
class CollisionSettings:
    mount: str
    hfov_deg: float
    camera_height_m: float
    step_length_m: float | None  # None = estimate, fall back to the default
    horizon_default: float
    projection: str = "rectilinear"  # resolved lens model: "rectilinear" (pinhole) or "fisheye" (equidistant)
    distance_source: str = "ground"  # "ground" | "depth" (v26.1.10 depth experiment)
    depth_level_prior: float | str | None = None  # mount override of distance.depthLevelPrior (number | "ground")
    user_height_m: float | None = None  # body mode (None = legacy mount mode)
    camera_location: str | None = None  # "waist" | "chest" | "eye" | "head"
    camera_side: str | None = None  # "left" | "center" | "right"
    # camera centre relative to the body centre (+ = camera right of body)
    lateral_offset_m: float = 0.0
    # v26.2.3: "depth" | "ground-contact" | "ground+depth" (distance.objectDistance), see groundfuse
    object_distance: str = "depth"
    # v26.2.3: False = no ground ray in any distance / map projection (distance.useHorizon)
    use_horizon: bool = True
    # v26.2.12: the step length was typed by the user (it wins over the GPS step length)
    step_length_user: bool = False
    # v26.5.1: the calibrated lens (a source ``K``, any image size; the engine scales it to its grid). None = the
    # hfov-only lens of ``hfov_deg`` + ``projection`` (the old behaviour, GoPro)
    lens: Lens | None = None
    # v26.5.5: the camera height prior of a MOBILE rig (phone harness) without LiDAR: ``heightRatioMobile`` x height of
    # the location, None when the location has none or the height was typed. ``mobile_height_prior`` applies it.
    camera_height_mobile_m: float | None = None
    # v26.5.14: the step length per metre of height (body.stepRatio); None outside body mode. (The gender and step
    # size answers of v26.5.12 were dropped.)
    step_ratio: float | None = None


AUTO_FISHEYE_HFOV_DEG = 100.0
DISTANCE_SOURCES = ("ground", "depth")
OBJECT_DISTANCES = ("depth", "ground-contact", "ground+depth")


def resolve_projection(projection: str | None, hfov_deg: float) -> str:
    """ "rectilinear" / "fisheye" pass through; None or "auto": fisheye from HFOV 100 deg up (wide action cams)."""
    if projection in ("rectilinear", "fisheye"):
        return projection
    return "fisheye" if hfov_deg >= AUTO_FISHEYE_HFOV_DEG else "rectilinear"


SIDE_SIGN = {"left": -1.0, "center": 0.0, "right": 1.0}


def step_ratio(config: dict[str, Any]) -> float:
    """Step length per metre of body height = body.stepRatio (v26.5.14: simply calculated from the height)."""
    return float(config["body"]["stepRatio"])


def resolve_settings(
    config: dict[str, Any],
    mount: str | None = None,
    hfov_deg: float | None = None,
    camera_height_m: float | None = None,
    step_length_m: float | None = None,
    projection: str | None = None,
    distance_source: str = "ground",
    user_height_m: float | None = None,
    camera_location: str | None = None,
    camera_side: str | None = None,
    object_distance: str | None = None,
    use_horizon: bool | None = None,
) -> CollisionSettings:
    """Explicit values win over the mount preset / body geometry; None falls back to defaults.

    Body mode (``camera_location`` or ``user_height_m`` given, ``config["body"]``): camera height =
    body.cameraLocations[location].heightRatio x height + heightOffsetM, step length = body.stepRatio x
    height, horizon from the location,
    lateral offset = side sign x sideOffsetM. Otherwise the legacy mount preset (lateral offset 0).
    ``camera_height_m`` / ``step_length_m`` are hidden expert overrides (fixtures, tests)."""
    mount = mount or config["defaultMount"]
    if mount not in config["mountPresets"]:
        warn_once(f"unknown mount '{mount}', using '{config['defaultMount']}'")
        mount = config["defaultMount"]
    preset = config["mountPresets"][mount]
    hfov = float(config["defaultHfovDeg"] if hfov_deg is None else hfov_deg)
    if distance_source not in DISTANCE_SOURCES:
        warn_once(f"unknown distance source '{distance_source}', using 'ground'")
        distance_source = "ground"
    body = config.get("body")
    body_h = loc = side = None
    lat_off = 0.0
    cam_h = float(preset["cameraHeightM"])
    horizon = float(preset["horizon"])
    step = None
    mobile_h = None
    ratio = None
    if body and (camera_location is not None or user_height_m is not None):
        locs = body["cameraLocations"]
        loc = camera_location or body.get("defaultCameraLocation", "chest")
        if loc not in locs:
            warn_once(f"unknown camera location '{loc}', using '{body.get('defaultCameraLocation', 'chest')}'")
            loc = body.get("defaultCameraLocation", "chest")
        spec = locs[loc]
        body_h = float(user_height_m if user_height_m is not None else body["defaultUserHeightM"])
        side = camera_side or "center"
        if side not in SIDE_SIGN:
            warn_once(f"unknown camera side '{side}', using 'center'")
            side = "center"
        cam_h = float(spec["heightRatio"]) * body_h + float(spec.get("heightOffsetM", 0.0))
        ratio = step_ratio(config)
        step = ratio * body_h
        if "heightRatioMobile" in spec:  # v26.5.5: measured on a phone-on-chest harness with LiDAR (a prior only)
            mobile_h = float(spec["heightRatioMobile"]) * body_h + float(spec.get("heightOffsetM", 0.0))
        horizon = float(spec["horizon"])
        lat_off = SIDE_SIGN[side] * float(spec.get("sideOffsetM", 0.0))
    dcfg = config.get("distance", {})
    if object_distance is None:
        object_distance = dcfg.get("objectDistance", "depth")
    if object_distance not in OBJECT_DISTANCES:
        warn_once(f"unknown object distance '{object_distance}', using 'depth'")
        object_distance = "depth"
    use_h = bool(dcfg.get("useHorizon", True) if use_horizon is None else use_horizon)
    if camera_height_m is not None:
        cam_h = float(camera_height_m)
        mobile_h = None  # a typed camera height wins over every prior
    if step_length_m is not None:
        step = float(step_length_m)
    return CollisionSettings(
        mount=mount,
        hfov_deg=hfov,
        camera_height_m=cam_h,
        step_length_m=step,
        horizon_default=horizon,
        projection=resolve_projection(projection, hfov),
        distance_source=distance_source,
        depth_level_prior=preset.get("depthLevelPrior"),
        user_height_m=body_h,
        camera_location=loc,
        camera_side=side,
        lateral_offset_m=lat_off,
        object_distance=object_distance,
        use_horizon=use_h,
        step_length_user=step_length_m is not None,
        camera_height_mobile_m=mobile_h,
        step_ratio=ratio,
    )


def mobile_height_prior(
    settings: CollisionSettings, mobile: bool, lidar_active: bool, scale: float = 1.0, offset_m: float = 0.0
) -> CollisionSettings:
    """v26.5.5: a mobile rig WITHOUT LiDAR takes the camera height of its mobile prior (``heightRatioMobile`` x
    height of the body location). A GoPro run (not mobile), a LiDAR run (it measures its own height) and a typed
    height are returned unchanged (same object)."""
    h = getattr(settings, "camera_height_mobile_m", None)
    if not mobile or lidar_active or h is None:
        return settings
    # v26.5.16 (A3): ``calibration.noLidar.heightScale`` x prior + ``heightOffsetM`` (1.0 / 0.0 = the prior untouched);
    # still a formula of the user's height (the prior is ratio x height)
    return dataclasses.replace(settings, camera_height_m=h * float(scale) + float(offset_m))
