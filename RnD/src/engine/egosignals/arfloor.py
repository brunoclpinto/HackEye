"""``ARFloorHeight``: the camera height over the floor from the ARKit horizontal plane anchors (v26.6.9, ``depth.cameraHeight.source``).

Causal. At every frame the plane anchors and the camera pose up to the sensor cutoff are read (nothing later), one sample is taken
with the R6 selection of ``tools/ab/arkit_truth.floor_height`` (the truth the harness scores against) and the value is the median of
the samples of the last ``windowSeconds`` (10):

* the plane lies under the camera: the camera, in the plane's own frame, is inside the plane's extent + ``marginM`` (0.5 m);
* the plane is ``minBelowM`` (0.3) .. ``maxBelowM`` (3.0) m below the camera; the LOWEST such plane (tables are above the floor);
* normal tracking only (the pose is no older than ``maxPoseAgeS``);
* stale-plane guard: a removed plane, or a plane whose centre / extent / transform has not changed for ``staleS`` (5 s), is skipped;
* jump guard: a sample more than ``jumpM`` (0.5 m) from the median is held back; samples that agree with each other (``jumpTolM``)
  for ``jumpHoldS`` (3 s) replace the window (a real change of floor: stairs, a ramp), a lone outlier never does.

No ARKit planes or pose (a recording without ARKit) -> ``update`` returns None and ``value`` is None: the run keeps its other source.
The app has no such source (``Apple/docs/plans/HKA26.3.md``): the Lab default is unchanged.
"""

# ruff: noqa: E501
from __future__ import annotations

from typing import Any

import numpy as np

__all__ = ["DEFAULTS", "ARFloorHeight"]

DEFAULTS: dict[str, float] = {
    "windowSeconds": 10.0,
    "minSamples": 5,
    "marginM": 0.5,
    "minBelowM": 0.3,
    "maxBelowM": 3.0,
    "staleS": 5.0,
    "maxPoseAgeS": 0.5,
    "jumpM": 0.5,
    "jumpTolM": 0.15,
    "jumpHoldS": 3.0,
}


class _Plane:
    """One plane id: its anchor lines in time order, the world transforms, local centres / extents, the removal flags and the time of
    the last change of centre / extent / transform (the stale guard)."""

    def __init__(self, lines: list[dict[str, Any]]):
        lines = sorted(lines, key=lambda p: p["t"])
        self.t = np.array([p["t"] for p in lines], dtype=float)
        self.T = np.array([np.array(p["T"], dtype=float).reshape(4, 4).T for p in lines])
        self.c = np.array([p["center"] for p in lines], dtype=float)
        self.e = np.array([p["extent"] for p in lines], dtype=float)
        self.rem = np.array([p.get("event") == "remove" for p in lines])
        self.inv = np.linalg.inv(self.T)
        self.changed = np.zeros(len(self.t))
        last = self.t[0]
        for k in range(1, len(self.t)):
            if (
                np.abs(self.c[k] - self.c[k - 1]).max() > 1e-4
                or np.abs(self.e[k] - self.e[k - 1]).max() > 1e-4
                or np.abs(self.T[k] - self.T[k - 1]).max() > 1e-4
            ):
                last = self.t[k]
            self.changed[k] = last
        self.changed[0] = self.t[0]
        self.centre_y = np.array([(self.T[k] @ np.append(self.c[k], 1.0))[1] for k in range(len(self.t))])


class ARFloorHeight:
    """The causal floor-plane camera height (see the module docstring)."""

    def __init__(self, cfg: dict[str, Any] | None = None):
        self.cfg = {**DEFAULTS, **(cfg or {})}
        self.planes: list[_Plane] = []
        self.ta: Any = np.zeros(0)
        self.poses: Any = np.zeros((0, 4, 4))
        self.trk: Any = np.zeros(0, dtype=int)
        self.samples: list[tuple[float, float]] = []
        self.pending: list[tuple[float, float]] = []
        self.guarded = 0  # samples held back by the jump guard
        self.n_update = 0
        self._cache: tuple[int, float | None] = (-1, None)

    @property
    def available(self) -> bool:
        return bool(self.planes) and len(self.ta) > 0

    def set_source(self, sens: dict[str, Any] | None) -> None:
        """The recording's ARKit streams (the full arrays: reads are cut at the sensor cutoff). Without planes / pose: unavailable."""
        self.planes = []
        if not sens or not sens.get("planes") or "arpose" not in sens or not len(sens["arpose"]):
            self.ta = np.zeros(0)
            return
        by: dict[str, list[dict[str, Any]]] = {}
        for p in sens["planes"]:
            by.setdefault(str(p.get("id")), []).append(p)
        self.planes = [_Plane(v) for v in by.values()]
        self.ta = np.asarray(sens["arpose_t"], dtype=float)
        self.poses = np.asarray(sens["arpose"], dtype=float)
        self.trk = np.asarray(sens["arpose_tracking"])

    def _sample(self, cut: float) -> float | None:
        c = self.cfg
        j = int(np.searchsorted(self.ta, cut, side="right")) - 1
        if j < 0 or cut - self.ta[j] > c["maxPoseAgeS"] or self.trk[j] != 0:
            return None
        cam = self.poses[j][:3, 3]
        cam1 = np.append(cam, 1.0)
        best: float | None = None
        for pl in self.planes:
            k = int(np.searchsorted(pl.t, cut, side="right")) - 1
            if k < 0 or pl.rem[k] or cut - pl.changed[k] > c["staleS"]:
                continue
            loc = pl.inv[k] @ cam1
            h = float(cam[1] - pl.centre_y[k])
            if (
                abs(loc[0] - pl.c[k][0]) <= pl.e[k][0] / 2.0 + c["marginM"]
                and abs(loc[2] - pl.c[k][2]) <= pl.e[k][1] / 2.0 + c["marginM"]
                and c["minBelowM"] <= h <= c["maxBelowM"]
                and (best is None or h > best)  # the lowest plane = the largest height
            ):
                best = h
        return best

    def update(self, t: float, cut: float) -> float | None:
        """One frame at video time ``t`` with the sensors up to ``cut``: take the sample, return the value."""
        self.n_update += 1
        if not self.available:
            return None
        c = self.cfg
        h = self._sample(max(cut, t))
        if h is not None:
            med = self._median(t)
            if med is not None and abs(h - med) > c["jumpM"]:
                self.guarded += 1
                if self.pending and abs(h - float(np.median([x[1] for x in self.pending]))) > c["jumpTolM"]:
                    self.pending = []
                self.pending.append((t, h))
                if t - self.pending[0][0] >= c["jumpHoldS"] and len(self.pending) >= int(c["minSamples"]):
                    self.samples, self.pending = self.pending, []
            else:
                self.pending = []
                self.samples.append((t, h))
        w = c["windowSeconds"]
        self.samples = [x for x in self.samples if x[0] >= t - w - 1e-9]
        self._cache = (self.n_update, self._median(t))
        return self._cache[1]

    def _median(self, t: float) -> float | None:
        w = [x[1] for x in self.samples if x[0] >= t - self.cfg["windowSeconds"] - 1e-9]
        return float(np.median(w)) if len(w) >= int(self.cfg["minSamples"]) else None

    def value(self) -> float | None:
        """The median over the window as of the last ``update`` (None until ``minSamples`` samples)."""
        return self._cache[1]
