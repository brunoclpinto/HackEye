"""Where each real item's position comes from in the collision pass (``source.mode`` "map"): ``map_source``."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any, Protocol

from engine.core.groundgeom import ego_frame
from engine.core.types import trusted_track
from engine.worldmap.staticmap import set_position

if TYPE_CHECKING:
    from engine.core.types import Item

__all__ = ["map_source"]


class _SourceMap(Protocol):
    """What ``map_source`` reads of the static map."""

    pose: tuple[float, float, float]
    judged: Any

    def region(self, it: Any, pad: float, min_cells: int) -> Any: ...

    def _apply(self, it: Any, *args: Any) -> Any: ...


class _WorldTracks(Protocol):
    """What ``map_source`` reads of the world tracks."""

    on: bool

    def lookup(self, tid: int, t: float) -> Any: ...


def _keep_image_range(it: Item, d_img: float, short_m: float) -> None:
    """v26.5.4: the map / track put ``it`` nearer than its (LiDAR-fused) image distance ``d_img`` by more than
    ``short_m``: stretch the position back to ``d_img`` along the same ray (bearing, clock and pan unchanged)."""
    fwd, right = it.distance_m, it.lateral_m
    if fwd > 0.0 and fwd < d_img - short_m:
        set_position(it, d_img, right * d_img / fwd)


def _keep_image_far(it: Item, d_img: float, far_m: float) -> None:
    """v26.5.5: a judged wall's face is placed farther than its (LiDAR-fused) image distance ``d_img`` by more than
    ``far_m``: pull the position in to ``d_img + far_m`` along the same ray (bearing, clock and role unchanged)."""
    fwd, right = it.distance_m, it.lateral_m
    lim = d_img + far_m
    if fwd > lim > 0.0:
        set_position(it, lim, right * lim / fwd)


def map_source(
    items: list[Item],
    tracks: dict[int, Any],
    smap: _SourceMap,
    wtracks: _WorldTracks,
    cfg: dict[str, Any],
    t: float,
    step_len: float,
    u: float | None,
    counts: dict[str, int],
    image_near_m: float = 0.0,
) -> None:
    """source.mode "map" (v26.2.11): where each real item's position comes from, ``item.srcsel``.

    * a static item (not judged by the face / edge test, which already is the map's) -> its 8-connected region of
      fused map cells (``_StaticMap.region``): the nearest cell is its distance / lateral / clock; ``map``;
    * a mover with a TRUSTED world track -> the track's position at ``t`` and its velocity (``track``): the closing
      speed, the sideways velocity and the own speed along the line of sight come from the track instead of the
      image's contact-row history;
    * the image safety net (``imageNetSteps`` / ``imageNetS``): an item within 3 steps, a new track (< 0.3 s
      old) or a mover whose world track is not trusted (or jumps from the image by more than ``maxTrackJumpM``)
      stays as the image measured it (``image``).
    * v26.5.4 ``image_near_m`` > 0 (a mobile rig on a frame with a LiDAR scale): an item whose image distance is
      within it (the LiDAR-fused depth is metric there) is never placed nearer than the image by more than
      ``lidarShortM`` (0.3): the map's nearest cell and the track position were 0.1-0.9 m short against LiDAR
      (p10 -0.9 m vs -0.2 m for the image). The item keeps the map / track bearing, role and lane cells; only its
      distance (and lateral, along the same ray) is taken from the image. It covers a solid snap too (the item
      inside a solid was moved to the solid's front, 0.5-1.3 m short). Judged walls (``roles.mapJudgedClasses``)
      are left to the face / edge test.
    * v26.5.5 ``lidarFarM`` (0.3; 0 = off): a JUDGED wall's face distance (the nearest protruding face cell; the wall's
      edge cells alongside the path are nearer and not counted) is at most ``lidarFarM`` beyond the image distance
      while that is within ``image_near_m``: the face read 0.8-2.9 m farther than the LiDAR wall (10.2, 523.3, 613.0,
      901.2 s of 0014).
    The image item stays the carrier of the identity, the overlay (bbox, outline), the confirmation and the speech
    bookkeeping."""
    net_steps, net_s = (
        float(cfg.get("imageNetSteps", 3.0)),
        float(cfg.get("imageNetS", 0.3)),
    )  # v26.6.11: seconds (was imageNetFrames 2)
    pad, min_cells = float(cfg.get("regionPadM", 2.0)), int(cfg.get("regionMinCells", 2))
    jump_m, jump_frac = float(cfg.get("maxTrackJumpM", 3.0)), float(cfg.get("maxTrackJumpFrac", 0.35))
    short_m = float(cfg.get("lidarShortM", 0.3))
    far_m = float(cfg.get("lidarFarM", 0.3))
    pose = smap.pose
    for it in items:
        if it.lane_part or it.ghost or it.coasting:
            continue
        tr = tracks[it.track_id]
        it.srcsel = "image"
        net = it.distance_m / step_len <= net_steps or tr.present_t0 is None or t - tr.present_t0 < net_s - 1e-9
        # the image measurement (a solid snap may have moved the item already)
        d_img = it.image_dl[0] if it.image_dl is not None else it.distance_m
        judged = it.group == "static" and (it.map_judged or it.class_name in smap.judged)
        # a judged wall keeps its face-cell distance (it IS the map's judgement)
        lidar_near = 0.0 < d_img <= image_near_m and not judged
        if it.group == "static":
            if judged:  # the face / edge test: already the map's
                it.srcsel = "map" if it.image_dl is not None else "image"
                if image_near_m > 0.0 and far_m > 0.0 and it.image_dl is not None and 0.0 < d_img <= image_near_m:
                    _keep_image_far(it, d_img, far_m)  # v26.5.5
            elif not net:
                reg = smap.region(it, pad, min_cells)
                if reg is not None:
                    smap._apply(it, reg[0], reg[1], reg[2])
                    it.map_source, it.srcsel = "map", "map"
        elif it.group == "moving" and not net and u is not None and wtracks.on:
            e = trusted_track(wtracks, it.track_id, t)
            if e is not None:
                fwd, right = ego_frame(pose, e["x"], e["y"])
                if fwd > 0.0 and math.hypot(fwd - it.distance_m, right - it.lateral_m) <= max(
                    jump_m, jump_frac * it.distance_m
                ):
                    vf, vr = ego_frame((0.0, 0.0, pose[2]), e["vx"], e["vy"])
                    rng = max(math.hypot(fwd, right), 1e-6)
                    uf, ur = fwd / rng, right / rng
                    set_position(it, fwd, right)
                    it.pred_v = (vf, vr)
                    it.closing = -(uf * (vf - u) + ur * vr)  # the gap's shrink rate, our own speed included
                    it.track_motion = (-(uf * vf + ur * vr), vr, -ur * vf + uf * vr)
                    it.srcsel = "track"
        if lidar_near:
            _keep_image_range(it, d_img, short_m)
        counts[it.srcsel] += 1
