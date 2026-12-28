"""``ARTravelYaw``: the walking direction from the ARKit pose (v26.6.10, ``ego.walkingFrame`` "arkit" | "auto").

psi_w = the walking axis relative to the camera axis, degrees, + = the walking axis is to the RIGHT of where the camera looks (the
CONTRACTS convention of the FOE / GPS estimators; an item at camera bearing b is at b - psi_w from the walking axis). ARKit: the travel
bearing of the horizontal chord of the last ``chordS`` (2) seconds minus the camera yaw at the chord's middle (both clockwise, the
heading sense; ``tools/ab/arkit_truth`` ``psi_w = bearing2 - yaw`` is the same number on a centred chord).

Causal, per frame (``update(t, cut)``): the poses up to the sensor cutoff are read (``ARPoseTrack``: normal tracking only, a stretch of
other states starts a new segment and a chord never crosses one). An observation needs >= ``minTravelM`` (1 m) of travel along the chord
and a yaw change < ``maxTurnDeg`` (25) over it. The estimate is the circular median of the observations of the last ``windowS`` (20 s)
when there are >= ``minObs`` (10), clamped to +-``clampDeg`` (25), held ``holdS`` (10 s) after the last estimate; before that / after
the hold ``update`` returns None (psi_w 0, source "none", the pipeline falls back to the other estimator under ``auto``).
"""

# ruff: noqa: E501
from __future__ import annotations

import math
from collections import deque
from typing import Any

import numpy as np

from engine.egosignals.arpose import ARPoseTrack

__all__ = ["DEFAULTS", "ARTravelYaw"]

DEFAULTS: dict[str, float] = {
    "chordS": 2.0,
    "minTravelM": 1.0,
    "maxTurnDeg": 25.0,
    "windowS": 20.0,
    "minObs": 10,
    "clampDeg": 25.0,
    "holdS": 10.0,
}


def _wrap(d: float) -> float:
    return (d + 180.0) % 360.0 - 180.0


class ARTravelYaw:
    """The causal ARKit travel-direction walking yaw (see the module docstring)."""

    def __init__(self, cfg: dict[str, Any] | None = None):
        self.cfg = {**DEFAULTS, **(cfg or {})}
        self.track = ARPoseTrack(keep_s=float(self.cfg["chordS"]) + 3.0)
        self.src: Any = None
        self.obs: deque[tuple[float, float]] = deque()
        self.n_obs = 0
        self.est: list[float] = []
        self._t_seen = -math.inf
        self.last_est: tuple[float, float] | None = None  # (t, psi)

    def set_source(self, sens: Any) -> None:
        """The recording's ARKit arrays (``arpose_t`` / ``arpose`` / ``arpose_tracking``); None / empty = never available."""
        if sens is not None and "arpose" in sens and len(sens["arpose"]):
            self.src = (sens["arpose_t"], sens["arpose"], sens["arpose_tracking"])
        else:
            self.src = None

    @property
    def available(self) -> bool:
        return self.src is not None

    def _observe(self, t: float) -> float | None:
        c = self.cfg
        chord = float(c["chordS"])
        tr = self.track
        now, a, mid = tr.sample(t), tr.sample(t - chord), tr.sample(t - chord / 2.0)
        if now is None or a is None or mid is None or not (now.seg == a.seg == mid.seg):
            return None
        if now.t - a.t < 0.75 * chord:
            return None
        dx, dz = now.x - a.x, now.z - a.z
        if math.hypot(dx, dz) < float(c["minTravelM"]) or abs(now.yaw - a.yaw) > float(c["maxTurnDeg"]):
            return None
        return _wrap(math.degrees(math.atan2(dx, -dz)) - mid.yaw)

    def update(self, t: float, cut: float) -> float | None:
        """psi_w (deg) at the frame ``t`` from the poses up to ``max(cut, t)``, None when there is none. Call once per frame, time ascending."""
        if self.src is None:
            return None
        c = self.cfg
        if t > self._t_seen:
            ta, poses, trk = self.src
            self.track.feed(ta, poses, trk, max(cut, t))
            r = self._observe(t)
            if r is not None:
                self.obs.append((t, r))
                self.n_obs += 1
            while self.obs and self.obs[0][0] <= t - float(c["windowS"]):
                self.obs.popleft()
            if r is not None and len(self.obs) >= int(
                c["minObs"]
            ):  # a new observation refreshes the estimate; the hold bridges the gaps
                v = np.array([o[1] for o in self.obs])
                m0 = math.degrees(math.atan2(np.sin(np.radians(v)).mean(), np.cos(np.radians(v)).mean()))
                cl = float(c["clampDeg"])
                psi = max(-cl, min(cl, m0 + float(np.median((v - m0 + 180.0) % 360.0 - 180.0))))
                self.last_est = (t, psi)
                self.est.append(psi)
            self._t_seen = t
        if self.last_est is not None and t - self.last_est[0] <= float(c["holdS"]) + 1e-9:
            return self.last_est[1]
        return None

    def info(self) -> dict[str, Any]:
        e = np.asarray(self.est)
        q = np.percentile(e, [25, 50, 75]) if len(e) else (0.0, 0.0, 0.0)
        return {
            "observations": self.n_obs,
            "estimates": len(e),
            "medianDeg": round(float(q[1]), 2),
            "iqrDeg": round(float(q[2] - q[0]), 2),
        }
