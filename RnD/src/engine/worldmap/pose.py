"""Worldmap pose: the user's dead-reckoned pose frame by frame, and its integration over a whole run."""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import numpy.typing as npt

from engine.core.pose import DeadReckoner

__all__ = ["PoseTracker", "integrate_pose"]


class PoseTracker:
    """The user's pose, frame by frame: exactly what the collision pass's world memory integrates (speed x dt along the
    mean heading; stationary = 0). The offline ``build`` and the collision pass feed it the same (rounded) ego
    values.

    v26.6.8 (``worldmap.poseFrom`` "arkit"): a frame whose ego carries ``poseX`` / ``poseY`` (the ARKit position in
    the start frame of the first pose, x right, y forward; ``ARPoseTrack.position``) is placed at the anchor (the
    dead-reckoned pose of the first such frame) plus the ARKit displacement since that frame, turned by
    the start frame's rotation (``ego.poseFrameDeg``: the run's heading of the start frame's forward). A frame without
    ``poseX`` (no ARKit, tracking lost, a gap) is dead-reckoned from the last placed pose as before. ``ar_used`` = the
    frame carries an ARKit position (whatever ``poseFrom`` says). Without the key (or without ARKit) the tracker is the
    dead reckoner, byte for byte."""

    def __init__(self, coll_cfg: dict[str, Any], wm_cfg: dict[str, Any] | None = None) -> None:
        self.wm = DeadReckoner(float(coll_cfg.get("memory", {}).get("speedHoldSeconds", 5.0)))
        self.prev_t: float | None = None
        self.last_heading = 0.0
        self.arkit = (wm_cfg or {}).get("poseFrom", "speed") == "arkit"
        self.ar_used = False
        self._ar_anchor: tuple[float, float, float, float, float] | None = None  # (x, y, sin h, cos h, poseX0)
        self._ar_py0 = 0.0

    def advance(self, t: float, ego: dict[str, Any]) -> tuple[float, float, float]:
        dt = 0.0 if self.prev_t is None else float(t - self.prev_t)
        self.prev_t = float(t)
        h = ego.get("headingDeg")
        h = self.last_heading if h is None else float(h)
        self.last_heading = h
        speed = 0.0 if ego.get("stationary") else ego.get("speedMps")
        self.wm.advance(float(t), dt, speed, h)
        px, py = ego.get("poseX"), ego.get("poseY")
        self.ar_used = px is not None and py is not None  # an ARKit pose runs (``alignWithArkit`` reads it)
        if self.arkit and px is not None and py is not None:
            if self._ar_anchor is None:
                # the start frame's forward is the run's heading ``poseFrameDeg`` (the heading at the first pose; the
                # frame's own heading when the key is absent)
                r = math.radians(float(ego.get("poseFrameDeg", h)))
                self._ar_anchor = (self.wm.x, self.wm.y, math.sin(r), math.cos(r), float(px))
                self._ar_py0 = float(py)
            ax, ay, sn, cs, px0 = self._ar_anchor
            dx, dy = float(px) - px0, float(py) - self._ar_py0
            self.wm.x = ax + dx * cs + dy * sn
            self.wm.y = ay - dx * sn + dy * cs
        return (self.wm.x, self.wm.y, h)


def integrate_pose(
    times: npt.NDArray[np.float64],
    egos: list[dict[str, Any]],
    coll_cfg: dict[str, Any],
    wm_cfg: dict[str, Any] | None = None,
) -> npt.NDArray[np.float64]:
    """(N, 3) x east, y north (m), heading deg (0 = initial direction, + = right turn) over a whole run."""
    pt = PoseTracker(coll_cfg, wm_cfg)
    out = np.zeros((len(times), 3))
    for i, (t, e) in enumerate(zip(times, egos)):  # noqa: B905
        out[i] = pt.advance(float(t), e)
    return out
