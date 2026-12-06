# ruff: noqa: E501
"""Keyframes (v26.4.9): the perception stages run every ``perception.keyframeEvery`` ticks, the logic ticks at the full rate.

A keyframe tick (``FrameState.keyframe``) is today's pass. On the ticks in between there is no new image:

* the perception stages are skipped and their frame values held (``HELD_FIELDS``: the walking region, the ground geometry,
  the depth map and scale of the last keyframe);
* the items of the last keyframe are propagated (``propagate_items``): their place in the ego frame is moved by the ego
  motion since the keyframe (a heading + speed dead reckoning of its own, ``advance_pose``), and a mover also by its
  world track's velocity; the bounding box follows the bearing change (the Lab overlay only);
* the online map is dead-reckoned and read at the new pose, the world tracks predict without counting a miss;
* the confirmation, miss and closing-speed counters advance on keyframes only.

``keyframeEvery`` 1 (the default) never reaches any of this: every function here is a no-op for it.
"""

from __future__ import annotations

import copy
import math
from typing import TYPE_CHECKING, Any

from engine.core import clock
from engine.core.groundgeom import ego_frame
from engine.core.types import Item, trusted_track

if TYPE_CHECKING:
    from engine.pipeline.state import FrameState, RunState

__all__ = [
    "HELD_FIELDS",
    "advance_pose",
    "every",
    "hold_fields",
    "hold_items",
    "is_keyframe",
    "propagate_frame",
    "propagate_items",
    "restore_fields",
]

# The per-frame values of the skipped perception stages that later stages (and the output) read.
HELD_FIELDS: tuple[str, ...] = (
    "a_now",
    "dc_rep",
    "dmap",
    "ds",
    "geo",
    "group",
    "k",
    "level",
    "lid_out",
    "raw",
    "region",
)


def every(config: dict[str, Any]) -> int:
    """``perception.keyframeEvery`` (>= 1; 1 = every tick is a keyframe)."""
    return max(1, int((config.get("perception") or {}).get("keyframeEvery", 1)))


def is_keyframe(s: RunState, i: int) -> bool:
    """The first tick and every ``keyframeEvery``-th one."""
    return bool(s.kf_every <= 1 or i % s.kf_every == 0)


def advance_pose(s: RunState, f: FrameState) -> None:
    """The ego pose of this tick in a frame of our own (x east, y north, heading deg): the ego speed along the heading
    over ``dt`` (0 when standing or unknown). Only the displacement since the keyframe is used."""
    th = s.kf_th if f.heading is None else float(f.heading)
    v = 0.0 if (f.stationary or f.ego_speed is None) else float(f.ego_speed)
    r = math.radians(th)
    s.kf_xy = (s.kf_xy[0] + v * f.dt * math.sin(r), s.kf_xy[1] + v * f.dt * math.cos(r))
    s.kf_th = th


def hold_fields(s: RunState, f: FrameState) -> None:
    s.kf_hold = {n: getattr(f, n) for n in HELD_FIELDS}


def restore_fields(s: RunState, f: FrameState) -> None:
    for n, v in (s.kf_hold or {}).items():
        setattr(f, n, v)


def hold_items(s: RunState, f: FrameState) -> None:
    """Keep the keyframe's measured items (before the coasted / ghost ones, which every tick makes again) and its pose."""
    s.kf_items = [copy.copy(it) for it in f.items if not (it.ghost or it.coasting)]
    s.kf_t = f.t
    s.kf_pose = (s.kf_xy[0], s.kf_xy[1], s.kf_th)


def _to_world(pose: tuple[float, float, float], fwd: float, right: float) -> tuple[float, float]:
    """(forward, right) of ``pose`` -> world (x, y): the inverse of ``ego_frame``."""
    r = math.radians(pose[2])
    s_, c_ = math.sin(r), math.cos(r)
    return pose[0] + fwd * s_ + right * c_, pose[1] + fwd * c_ - right * s_


def _place(it: Item, fwd: float, right: float) -> None:
    """Move an item to (forward, right) metres: bearing, clock and pan follow (``worldmap.set_position`` without the
    ``image_dl`` bookkeeping, which the keyframe measurement already holds)."""
    bearing = math.degrees(math.atan2(right, fwd))
    it.distance_m, it.lateral_m, it.bearing = fwd, right, bearing
    it.clock = clock.clock_from_bearing(bearing)
    it.clock_q = clock.clock_quarter(bearing)
    it.clock_text = clock.clock_text(it.clock_q)
    it.pan = clock.pan_from_bearing(bearing)


def propagate_items(
    items: list[Item],
    pose0: tuple[float, float, float],
    pose1: tuple[float, float, float],
    dt: float,
    velocity: Any,
    hfov_deg: float,
    lens: Any = None,
) -> list[Item]:
    """The keyframe's ``items`` (measured at ``pose0``) as they stand ``dt`` seconds later at ``pose1``: copies, moved by the ego
    motion and by ``velocity(item)`` (the item's own world velocity (vx, vy) in the frame of the poses, or None = at rest).
    An item behind us, or whose box has left the image sideways, is dropped (the next keyframe would not see it either)."""
    out: list[Item] = []
    for src in items:
        it = copy.copy(src)
        fwd0, right0 = it.distance_m, it.lateral_m
        x, y = _to_world(pose0, fwd0, right0)
        v = velocity(it)
        if v is not None:
            x, y = x + v[0] * dt, y + v[1] * dt
        fwd, right = ego_frame(pose1, x, y)
        if fwd <= 0.0:
            continue
        old_bearing = it.bearing
        _place(it, fwd, right)
        if len(it.bbox) >= 4 and hfov_deg > 0:
            dx = (
                (it.bearing - old_bearing) / hfov_deg
                if lens is None
                else lens.pan_fraction(old_bearing, it.bearing)  # v26.5.3: a calibrated lens (pinhole K)
            )
            box = [it.bbox[0] + dx, it.bbox[1], it.bbox[2] + dx, it.bbox[3], *it.bbox[4:]]
            if box[2] <= 0.0 or box[0] >= 1.0:
                continue
            it.bbox = box
        out.append(it)
    return out


def propagate_frame(s: RunState, f: FrameState) -> list[Item]:
    """The keyframe's items at this tick: the ego motion since the keyframe, a trusted world-track mover on its velocity."""
    pose1 = (s.kf_xy[0], s.kf_xy[1], s.kf_th)
    theta = None if s.world.theta is None else float(s.world.theta)
    top = float((s.policy.cfg.get("predictive") or {}).get("maxMoverMps", 12.0))

    def velocity(it: Item) -> tuple[float, float] | None:
        if it.group != "moving" or it.lane_part or it.ghost or theta is None or not s.wtracks.on:
            return None
        e = trusted_track(s.wtracks, it.track_id, f.t)
        if e is None or e["static"] or math.hypot(e["vx"], e["vy"]) > top:
            return None
        # the track's frame is the world memory's: take its velocity into the ego frame there, then into ours
        vf, vr = ego_frame((0.0, 0.0, theta), e["vx"], e["vy"])
        return _to_world((0.0, 0.0, s.kf_th), vf, vr)

    return propagate_items(
        s.kf_items or [], s.kf_pose, pose1, f.t - s.kf_t, velocity, float(s.settings.hfov_deg), s.flow_lens
    )
