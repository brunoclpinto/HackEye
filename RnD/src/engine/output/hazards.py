"""Hazards output: the per-item hazards.json dict, the walking-lane polygon and the region rows."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any

import numpy as np

from engine.core.geom import round_opt as _r
from engine.core.groundgeom import danger_half_m
from engine.output.outline import item_full, item_outline

if TYPE_CHECKING:
    from engine.core.groundgeom import FrameGeo
    from engine.core.types import Item, Region

__all__ = ["hazard_dict", "hazard_json", "lane_polygon", "region_rows"]


def lane_polygon(
    geo: FrameGeo, lane_half_m: float, far_distance_m: float, cone_from_m: float | None = None
) -> list[list[float]]:
    yaw = getattr(geo, "walk_yaw_deg", 0.0)
    cam = geo.cam if getattr(geo, "tilt", False) else None  # the K lens of a tilted-pinhole run (v26.5.7)
    # v26.5.7 (a phone, tilted pinhole): the lane's pixel half width is cos(phi) x the level formula's, phi = the
    # pitch the horizon implies; the far end of the lane is the row that sees the ground ``far_distance_m`` ahead; the
    # horizon may lie above the image
    cos_phi = math.cos(math.atan((cam.cy - geo.horizon * geo.gh) / cam.fy)) if cam is not None else 1.0

    def half(y: float) -> float:
        h = cos_phi * lane_half_m * (y - geo.horizon) * geo.gh / geo.camera_height_m / geo.gw
        ahead = (y - geo.horizon) * geo.gh
        if cone_from_m and ahead > 1e-9:  # v26.5.8 follow-up: past ``cone_from_m`` the lane keeps its angle
            h *= float(danger_half_m(geo.f * geo.camera_height_m / ahead, 1.0, cone_from_m))
        return h / math.cos(math.radians(yaw)) if yaw else h

    def mid(y: float) -> float:
        m = 0.5 - cos_phi * geo.lateral_offset_m * (y - geo.horizon) * geo.gh / geo.camera_height_m / geo.gw
        # v26.5.1: the lane runs along the walking axis, ``yaw`` degrees right of the camera axis (f tan(yaw) px)
        return m + geo.f * math.tan(math.radians(yaw)) / geo.gw if yaw else m

    def y_at(dist: float) -> float:
        if cam is not None:
            phi = math.atan((cam.cy - geo.horizon * geo.gh) / cam.fy)  # + = looking down
            y = (cam.cy + cam.fy * math.tan(math.atan(geo.camera_height_m / dist) - phi)) / geo.gh
            return min(1.0, max(y, 0.0, geo.horizon))
        return max(min(1.0, geo.horizon + geo.camera_height_m * geo.f / (dist * geo.gh)), geo.horizon)

    y_far = y_at(far_distance_m)

    def cl(x: float) -> float:
        return round(min(1.0, max(0.0, x)), 4)

    right = [[cl(mid(1.0) + half(1.0)), 1.0]]
    left = [[cl(mid(1.0) - half(1.0)), 1.0]]
    if cone_from_m and far_distance_m > cone_from_m:
        y_c = y_at(cone_from_m)  # the lane widens from here: one more vertex per side
        if y_far < y_c < 1.0:
            right.append([cl(mid(y_c) + half(y_c)), round(y_c, 4)])
            left.append([cl(mid(y_c) - half(y_c)), round(y_c, 4)])
    right.append([cl(mid(y_far) + half(y_far)), round(y_far, 4)])
    left.append([cl(mid(y_far) - half(y_far)), round(y_far, 4)])
    return [left[0], *right, *left[:0:-1]]


def region_rows(region: Region | None, step: int = 4) -> list[list[float]]:
    if region is None:
        return []
    gh = len(region.left)
    return [
        [round((r + 0.5) / gh, 3), round(float(region.left[r]), 3), round(float(region.right[r]), 3)]
        for r in range(gh - 1, -1, -step)
        if not np.isnan(region.left[r])
    ]


def hazard_json(it: Item, gh: int = 0, gw: int = 0, full_all: bool = False) -> dict[str, Any]:
    out = hazard_dict(it)
    if gh and gw and (it.role != "none" or full_all):
        if it.role != "none":
            outline = item_outline(it, gh, gw)
            if outline:
                out["outline"] = outline
        # v26.2.14 (``output.fullAllItems``) (review 11, Lab note 1: "not able to click on objects above the horizon
        # line"): the whole component of EVERY item that has a shape, not only of those with a role (a no-role building
        # was cut at the horizon, so it could not be selected above it)
        full = item_full(it, gh, gw)
        if full is not None:
            out["bboxFull"] = full[0]
            if full[1]:
                out["outlineFull"] = full[1]
    return out


def hazard_dict(it: Item) -> dict[str, Any]:
    return {
        "trackId": it.track_id,
        "className": it.class_name,
        "group": it.group,
        "label": it.label,
        "role": it.role,
        "moving": it.moving if it.group == "moving" else False,
        "bbox": [round(v, 4) for v in it.bbox],
        "contactY": round(it.contact_y, 4),
        "bearingDeg": round(it.bearing, 2),
        "clock": it.clock,
        "clockText": it.clock_text,
        "pan": round(it.pan, 4),
        "distanceM": round(it.distance_m, 2),
        "lateralM": round(it.lateral_m, 2),
        "stepsTo": round(it.steps, 1),
        "closingMps": _r(it.closing, 2),
        "urgency": it.urgency,
        "areaFrac": round(it.area_frac, 5),
        "collision": bool(it.collision),
        "latVelMps": _r(it.lat_vel, 2),
        "crossMps": _r(it.cross_mps, 2),
        **({"depthM": _r(it.depth_m, 2)} if it.depth_on else {}),
        **({"lanePart": True} if it.lane_part else {}),
        **({"source": it.map_source, "mapCells": it.map_cells} if it.group == "static" and it.map_source else {}),
        **({"source": it.srcsel} if it.srcsel else {}),
        **(
            {"imageDistanceM": round(it.image_dl[0], 2), "imageLateralM": round(it.image_dl[1], 2)}
            if it.image_dl
            else {}
        ),
        **({"ghost": True} if it.ghost else {}),
        **({"coasting": True} if it.coasting else {}),
        **({"heldFromMemory": True, "held": it.held} if it.held else {}),
        **({"insideSolid": True} if it.inside_solid else {}),
        **(
            {"solidCorrected": True, "rawDistanceM": round(it.raw_distance_m, 2)}  # type: ignore[arg-type]  # set with solid_corrected
            if it.solid_corrected
            else {}
        ),
        **({"faceEdge": it.face_edge} if it.face_edge else {}),
        **({"ownMps": list(it.own)} if it.own else {}),
        **({"fromSide": it.from_side} if it.from_side else {}),
        **({"nearPass": True} if it.near_pass else {}),
        **({"courseSource": it.course_src} if it.course_src else {}),
        **(
            {"distanceSource": it.dist_source, "rawDepthM": _r(it.raw_depth_m, 2), "groundM": _r(it.ground_m, 2)}
            if it.dist_source
            else {}
        ),
    }
