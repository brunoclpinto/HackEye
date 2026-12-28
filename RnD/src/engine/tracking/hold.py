"""Near-zone hold: a static item that was in the lane and left the bottom of the picture stays an item (v26.5.3)."""

from __future__ import annotations

import math
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from engine.core.clock import clock_from_bearing, clock_quarter, clock_text, pan_from_bearing
from engine.core.config import mode_on
from engine.core.geom import steps_to

if TYPE_CHECKING:
    from collections.abc import Callable

    from engine.core.types import Item, Track

__all__ = ["NearHold", "mode_on"]


class NearHold:
    """A static item (pole, sign, obstacle, ...) that was a danger in the lane and then left the bottom edge of the
    picture (the camera sees the ground only from ``groundVisibleFromM`` ahead; a phone chest camera: 2.4 m) is kept
    as a ``ghost`` item with ``held = "near"`` until the user has passed it (its along-track distance is below 0) or
    the picture shows clear walkable ground where it should be (``gone``).

    Its place is its trusted static world track (else its last measured world position); the distance and the
    lateral position come from the CURRENT pose (the ego motion propagates it: speed or steps x step length), so the
    ordinary rules read it as if visible: the same role, the same 0-2 step ladder (beeps, "stop"). It is never fed
    back to the world tracks (a ghost is not a measurement). Config ``roles.nearHold``."""

    def __init__(self, cfg: dict[str, Any]) -> None:
        self.on = mode_on(cfg.get("enabled", False))
        self.margin_m = float(cfg.get("marginM", 0.5))  # "near the bottom edge": distance <= visible-from + this
        self.max_s = float(cfg.get("maxS", 10.0))
        self.gone_margin_m = float(cfg.get("goneMarginM", 0.4))  # only judged gone this far beyond the visible ground
        self.gone_s = float(cfg.get("goneS", 0.3))  # v26.6.11: seconds (was ``goneFrames`` 2)
        self.surface_share = float(cfg.get("surfaceShare", 0.8))
        self.rematch = float(cfg.get("rematchRadiusM", 1.0))
        self.lane_margin_m = float(cfg.get("laneMarginM", 0.15))
        self.last: dict[int, dict[str, Any]] = {}  # track -> last in-view measurement that qualifies
        self.active: dict[int, dict[str, Any]] = {}
        self.episodes: list[dict[str, Any]] = []

    def observe(
        self,
        it: Item,
        t: float,
        pose: tuple[float, float, float] | None,
        ground_visible: float | None,
        confirm_s: float,
    ) -> None:
        """Called for every real item of a keyframe after the roles: remember it while it qualifies."""
        if not self.on or pose is None or it.ghost or it.coasting or it.held:
            return
        tid = it.track_id
        near = it.clipped or (ground_visible is not None and it.distance_m <= ground_visible + self.margin_m)
        if not (
            it.group == "static"
            and it.role == "danger"
            and it.collision
            and it.settled
            and it.role_s >= confirm_s - 1e-9
        ):
            self.last.pop(tid, None)
            return
        if not near:
            # in view and not at the edge: the memory of an earlier exit does not apply to it
            self.last[tid] = {"t": t, "it": it, "wx": 0.0, "wy": 0.0, "near": False}
            return
        x, y, th = pose
        s_, c_ = math.sin(math.radians(th)), math.cos(math.radians(th))
        self.last[tid] = {
            "t": t,
            "it": it,
            "pose": (x, y),
            "near": True,
            "wx": x + s_ * it.distance_m + c_ * it.lateral_m,
            "wy": y + c_ * it.distance_m - s_ * it.lateral_m,
        }

    def _end(self, tid: int, t: float, why: str, **extra: Any) -> None:
        ep = self.active.pop(tid, None)
        if ep is not None:
            ep["t1"], ep["end"] = round(t, 2), why
            ep["heldS"] = round(t - ep["t0"], 2)
            ep.update(extra)
            self.episodes.append(ep)
        self.last.pop(tid, None)

    def advance(self, dt: float, gait_mps: float | None) -> None:
        """Add the distance the gait says was walked (cadence x step length) to every running hold: the check of the
        propagated distance (the pose) against the steps."""
        if gait_mps:
            for ep in self.active.values():
                ep["gaitM"] = round(ep.get("gaitM", 0.0) + gait_mps * dt, 3)

    def items(
        self,
        t: float,
        seen: dict[int, Item],
        pose: tuple[float, float, float] | None,
        tracks: dict[int, Track],
        lane_half: float,
        step_len: float,
        keyframe: bool,
        wlookup: Callable[[int, float], dict[str, Any] | None] | None,
        ground_visible: float | None,
        view: Callable[[float, float], tuple[bool, bool]] | None,
        ghosted: set[int] | None = None,
    ) -> list[Item]:
        """The held items of this frame. ``view(fwd, right)`` -> (inside the picture, clear walkable ground there);
        ``ghosted``: tracks the online map already keeps as a ghost this frame (they need no hold)."""
        out: list[Item] = []
        if not self.on or pose is None:
            return out
        x, y, th = pose
        s_, c_ = math.sin(math.radians(th)), math.cos(math.radians(th))
        for tid in list(self.last):
            e = self.last[tid]
            it0: Item = e["it"]
            if not e["near"]:
                continue
            wx, wy = e["wx"], e["wy"]
            src = "measured"
            w = wlookup(tid, t) if wlookup is not None else None
            if w is not None and w.get("static") and w.get("trusted") and not w.get("promoted"):
                wx, wy, src = w["x"], w["y"], "track"
            dx, dy = wx - x, wy - y
            fwd, right = dx * s_ + dy * c_, dx * c_ - dy * s_
            if tid in seen:
                if tid in self.active:  # it came back into view: the propagated place against the measurement
                    me = seen[tid]
                    self._end(
                        tid,
                        t,
                        "rematch",
                        measuredM=round(me.distance_m, 2),
                        propagatedM=round(fwd, 2),
                        clippedNow=bool(me.clipped),
                    )
                continue
            if ghosted is not None and tid in ghosted:
                continue
            if tid not in tracks:
                self._end(tid, t, "lost")
                continue
            if tid not in self.active:
                self.active[tid] = {
                    "track": tid,
                    "class": it0.class_name,
                    "t0": round(t, 2),
                    "tExit": round(e["t"], 2),
                    "exitM": round(it0.distance_m, 2),
                    "exitClipped": bool(it0.clipped),
                    "groundVisibleM": None if ground_visible is None else round(ground_visible, 2),
                    "place": src,
                    "gone": 0,
                    "gone_t0": None,
                    "steps0": round(steps_to(max(fwd, 0.0), step_len), 1),
                    "lastM": round(fwd, 2),
                    "poseXY0": (
                        round(e["pose"][0], 2),
                        round(e["pose"][1], 2),
                    ),  # where the user was when the item was last measured
                }
            ep = self.active[tid]
            ep["lastM"] = round(fwd, 2)
            if fwd <= 0.0:
                self._end(tid, t, "passed", walkedM=round(math.hypot(x - ep["poseXY0"][0], y - ep["poseXY0"][1]), 2))
                continue
            if t - ep["t0"] > self.max_s + 1e-9:
                self._end(tid, t, "expired")
                continue
            twin = next(
                (
                    o
                    for o in seen.values()
                    if o.class_name == it0.class_name
                    and not o.coasting
                    and not o.ghost
                    and math.hypot(o.distance_m - fwd, o.lateral_m - right) <= self.rematch + 0.1 * fwd
                ),
                None,
            )
            if twin is not None:  # the same object came back under another track: the propagated place against it
                self._end(
                    tid,
                    t,
                    "rematch",
                    propagatedM=round(fwd, 2),
                    measuredM=round(twin.distance_m, 2),
                    lateralErrM=round(abs(twin.lateral_m - right), 2),
                    otherTrack=twin.track_id,
                )
                continue
            if (
                keyframe
                and view is not None
                and ground_visible is not None
                and fwd >= ground_visible + self.gone_margin_m
            ):
                inside, clear = view(fwd, right)
                if not (inside and clear):
                    ep["gone_t0"] = None
                elif ep.get("gone_t0") is None:
                    ep["gone_t0"] = t
                if ep.get("gone_t0") is not None and t - ep["gone_t0"] >= self.gone_s - 1e-9:
                    self._end(tid, t, "gone", propagatedM=round(fwd, 2))
                    continue
            bearing = math.degrees(math.atan2(right, fwd))
            lane = abs(right) <= lane_half + self.lane_margin_m
            g = replace(
                it0,
                ghost=True,
                held="near",
                shape=None,
                full_ref=None,
                clipped=True,
                distance_m=fwd,
                lateral_m=right,
                bearing=bearing,
                clock=clock_from_bearing(bearing),
                clock_q=clock_quarter(bearing),
                clock_text=clock_text(clock_quarter(bearing)),
                pan=pan_from_bearing(bearing),
                lane_hit=lane,
                map_cells=1 if lane else 0,
                map_world=(wx, wy),
                image_dl=None,
            )
            tr = tracks[tid]
            tr.last_t, tr.last_distance, tr.last_lateral = t, fwd, right
            tr.present_run += keyframe
            g.present_run = tr.present_run
            g.present_s = t - tr.present_t0 if tr.present_t0 is not None else 0.0
            out.append(g)
        return out
