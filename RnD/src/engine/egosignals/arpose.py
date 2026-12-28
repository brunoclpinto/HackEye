"""``ARPoseTrack``: the ARKit camera pose as the ego heading, speed and position (v26.6.7).

A line-by-line port of the app's ``Apple/Models/Workflows/Live/Engine/egosignals/ARPose.swift`` (HKA26.2); the Swift file is the
reference ("the phone takes precedence"). ARKit's world is gravity-aligned (y up); the camera heading is the yaw of its viewing
axis (-z) in the horizontal plane, + = turning right, its horizontal travel is metric.

Index mapping. Swift gets 16 floats, column-major (``T[c * 4 + r]`` = matrix row r, column c). The recording importer stores the
same transform row-major as ``arpose`` (N, 4, 4) (``M[r, c]``, the 16 floats transposed), so::

    Swift T[8]  = M[0, 2]   T[10] = M[2, 2]   (the third column, the camera's back axis)
    Swift T[12] = M[0, 3]   T[14] = M[2, 3]   (the translation: x, z)
    yaw  = atan2(-T[8], T[10]) = atan2(-M[0, 2], M[2, 2])   (Swift: fx = -T[8], fz = -T[10], atan2(fx, -fz))

Only ``normal`` tracking is used; a stretch of other states starts a new segment (ARKit may move its origin when it relocalises).
Causal: a query at ``t`` reads only poses added so far.
"""

# ruff: noqa: E501
from __future__ import annotations

import math
from bisect import bisect_left
from typing import Any, NamedTuple

import numpy as np

__all__ = ["ARPoseTrack", "Sample", "yaw_deg"]

SPEED_WINDOW_S = 2.0  # speed = the horizontal chord over this many seconds
MIN_SPEED_SPAN_S = 1.0  # the shortest chord that gives a speed
MAX_GAP_S = 0.5  # a pose further than this from the asked time is not "now"


class Sample(NamedTuple):
    t: float
    yaw: float
    x: float
    z: float
    seg: int


def yaw_deg(m: Any) -> float:
    """The yaw (deg, + = right) of a camera-to-world transform, (4, 4) row-major (Swift ``yawDeg`` of the column-major 16)."""
    return math.atan2(-float(m[0][2]), float(m[2][2])) * 180.0 / math.pi


class ARPoseTrack:
    """Port of Swift ``ARPoseTrack`` (``add`` / ``heading`` / ``speed`` / ``position``)."""

    speed_window_s = SPEED_WINDOW_S
    min_speed_span_s = MIN_SPEED_SPAN_S
    max_gap_s = MAX_GAP_S

    def __init__(self, keep_s: float = 10.0) -> None:
        self.keep_s = keep_s  # seconds of poses kept
        self.samples: list[Sample] = []
        self._ts: list[float] = []
        self.seg = 0
        self.broken = True
        self.last_yaw: float | None = None
        self.origin: tuple[float, float, float, int] | None = None  # (yaw, x, z, seg) of the first normal pose
        self.fed = 0  # poses consumed by ``feed``

    def add(self, t: float, m: Any, normal: bool) -> None:
        """One frame's pose at ``t`` (video clock). Poses that are not ``normal`` only break the segment."""
        if np.shape(m) != (4, 4):
            return
        if not normal:
            self.broken = True
            return
        if self.broken:
            self.seg += 1
            self.broken = False
        y = yaw_deg(m)
        if self.last_yaw is not None:
            y = self.last_yaw + math.remainder(
                y - self.last_yaw, 360.0
            )  # unwrapped (Swift ``remainder``: IEEE, ties to even)
        self.last_yaw = y
        s = Sample(float(t), y, float(m[0][3]), float(m[2][3]), self.seg)
        if self.origin is None:
            self.origin = (y, s.x, s.z, s.seg)
        self.samples.append(s)
        self._ts.append(s.t)
        k = bisect_left(self._ts, t - self.keep_s)
        if k > 0:
            del self.samples[:k]
            del self._ts[:k]

    def feed(self, ta: Any, poses: Any, tracking: Any, upto: float) -> None:
        """Add the poses of the recording arrays (``arpose_t`` / ``arpose`` / ``arpose_tracking``, normal = code 0) with
        ``t <= upto`` that were not added yet (the app adds each pose when its frame arrives)."""
        n = int(np.searchsorted(ta, upto, side="right"))
        for i in range(self.fed, n):
            self.add(float(ta[i]), poses[i], int(tracking[i]) == 0)
        self.fed = max(self.fed, n)

    def _interp(self, t: float) -> Sample | None:
        a = self.samples
        if not a:
            return None
        last = a[-1]
        if t >= last.t:
            return last if t - last.t <= self.max_gap_s else None
        k = bisect_left(self._ts, t)  # first sample with s.t >= t (exists: t < last.t)
        if k == 0:
            return a[0] if a[0].t - t <= self.max_gap_s else None
        p, q = a[k - 1], a[k]
        if p.seg != q.seg:
            if t - p.t <= self.max_gap_s:
                return p
            return q if q.t - t <= self.max_gap_s else None
        w = (t - p.t) / (q.t - p.t) if q.t > p.t else 0.0
        return Sample(t, p.yaw + (q.yaw - p.yaw) * w, p.x + (q.x - p.x) * w, p.z + (q.z - p.z) * w, p.seg)

    def sample(self, t: float) -> Sample | None:
        """The pose interpolated at ``t`` within one segment, if a normal pose is within ``max_gap_s``."""
        return self._interp(t)

    def heading(self, t: float) -> tuple[float, int] | None:
        """(heading deg, + = right, ARKit's own zero; segment) at ``t``."""
        s = self._interp(t)
        return None if s is None else (s.yaw, s.seg)

    def speed(self, t: float) -> float | None:
        """Horizontal speed (m/s) at ``t``: the chord over the last ``speed_window_s`` of the segment (at least
        ``min_speed_span_s``), None without one."""
        now = self._interp(t)
        if now is None:
            return None
        lo = t - self.speed_window_s
        first = None
        for k in range(
            bisect_left(self._ts, lo), len(self.samples)
        ):  # Swift ``first(where: t >= lo && seg == now.seg)``
            if self.samples[k].seg == now.seg:
                first = self.samples[k]
                break
        if first is None or now.t - first.t < self.min_speed_span_s:
            return None
        return math.hypot(now.x - first.x, now.z - first.z) / (now.t - first.t)

    def position(self, t: float) -> tuple[float, float] | None:
        """Position (m) at ``t`` in the start frame (x right, y forward of the first pose), in the first segment only."""
        o = self.origin
        s = self._interp(t)
        if o is None or s is None or s.seg != o[3]:
            return None
        r = o[0] * math.pi / 180.0
        dx, dz = s.x - o[1], s.z - o[2]
        # forward (sin r, -cos r), right (cos r, sin r) in world (x, z)
        return dx * math.cos(r) + dz * math.sin(r), dx * math.sin(r) - dz * math.cos(r)
