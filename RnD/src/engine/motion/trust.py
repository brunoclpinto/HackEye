"""Closing speed you can trust: a mover's approach / moving-away words are kept only when the track is old enough, a robust slope of its
distance over >= ``windowS`` says the same, and the bbox height (scale change, depth-free) does not contradict it."""
# ruff: noqa: E501

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any

import numpy as np
import numpy.typing as npt

if TYPE_CHECKING:
    from engine.core.types import Item

__all__ = ["MoverTrust", "theil_sen"]


def theil_sen(ts: npt.NDArray[np.float64], ys: npt.NDArray[np.float64], min_dt: float = 0.25) -> float | None:
    """Median of the pairwise slopes of pairs at least ``min_dt`` apart (outliers do not count); None without such a pair."""
    i, j = np.triu_indices(len(ts), 1)
    ok = (ts[j] - ts[i]) >= min_dt
    return float(np.median((ys[j][ok] - ys[i][ok]) / (ts[j][ok] - ts[i][ok]))) if ok.any() else None


class MoverTrust:
    """v26.5.9 (``motion.trust``, review 3 + 4: 135.17 / 136.34 cyclist, 184.34 vehicle, 230.01 person): per mover track the history of
    (t, distance, bbox height) since its last distance break, and the verdict on a motion word.

    * **age**: the track (or the fragments it continues) has been seen for ``minAgeS``;
    * **robust slope**: the Theil-Sen slope of the distance over the last ``windowS`` s (>= ``minPoints`` points over >= 0.8 window) gives a
      closing speed; "approaching" needs it to exceed our own speed by ``minAlongMps``, "moving away" to fall short of it by as much;
    * **looming**: the Theil-Sen rate of ln(bbox height) (a scale change needs no depth) must not contradict the word beyond what our own
      walking explains (``u / d``) plus ``loomTol`` per second; a clipped box has no height and does not vote;
    * **jump**: a distance that moves by more than ``jumpMps`` x dt + max(``jumpFloorM``, ``jumpFrac`` x distance) between two samples (an id switch, a depth glitch:
      184.18 s, the vehicle that read 37.3 -> 8.7 m) clears the history: the window starts again, and no claim is trusted for ``windowS``.

    Too little history (a young track, a window without enough points) is no contradiction: the claim stays unless ``strict``."""

    def __init__(self, cfg: dict[str, Any], mobile: bool = False) -> None:
        mode = cfg.get("enabled", False)
        self.on = (
            bool(mobile) and str(mode).lower() in ("mobile", "auto", "on", "true")
            if isinstance(mode, str)
            else bool(mode)
        )
        self.cfg = cfg
        self.min_age = float(cfg.get("minAgeS", 1.0))
        self.win = float(cfg.get("windowS", 1.0))
        self.min_pts = int(cfg.get("minPoints", 4))
        self.jump_mps = {
            str(k): float(v) for k, v in (cfg.get("jumpMps") or {"person": 5.0, "rider": 10.0, "vehicle": 25.0}).items()
        }
        self.jump_default = float(cfg.get("jumpDefaultMps", 8.0))
        self.jump_floor = float(cfg.get("jumpFloorM", 1.0))
        self.jump_frac = float(
            cfg.get("jumpFrac", 0.2)
        )  # a far item's depth distance is noisy in proportion to its distance
        self.min_along = float(cfg.get("minAlongMps", 0.2))
        self.loom_tol = float(cfg.get("loomTol", 0.06))
        self.look = float(cfg.get("maxLookS", 1.6))
        self.hold = float(cfg.get("holdS", 1.0))
        self.ok_t: dict[int, float] = {}
        self.broken: dict[int, float] = {}  # track id -> when its distance history was last cut by a jump
        self.strict = bool(cfg.get("strict", False))
        self.keep_s = max(float(cfg.get("keepS", 3.0)), self.look + 0.5)
        self.hist: dict[int, list[tuple[float, float, float | None]]] = {}
        self.last: dict[int, float] = {}
        self.parents: dict[int, int] = {}  # new track id -> the track it continues (set by the tracking stage)
        self.log: list[dict[str, Any]] = []

    def adopt(self, tid: int, parent: int) -> None:
        """Track ``tid`` is a fragment of ``parent``: it starts with a copy of the parent's samples."""
        if tid not in self.hist and parent in self.hist:
            self.hist[tid] = list(self.hist[parent])

    def observe(self, it: Item, t: float) -> None:
        """One keyframe sample of a mover item (call once per frame, before ``verdict``)."""
        if not self.on or it.coasting or it.ghost or it.held:
            return
        tid = it.track_id
        h = self.hist.setdefault(tid, [])
        if tid in self.parents and not h and self.parents[tid] in self.hist:
            h.extend(self.hist[self.parents[tid]])
        if it.jumped:
            h.clear()
            self.broken[tid] = t
        if h:
            dt = max(t - h[-1][0], 1e-6)
            lim = self.jump_mps.get(it.class_name, self.jump_default) * dt + max(
                self.jump_floor, self.jump_frac * min(it.distance_m, h[-1][1])
            )
            if abs(it.distance_m - h[-1][1]) > lim:
                h.clear()
                self.broken[tid] = t
        hh = None if it.clipped else max(it.bbox[3] - it.bbox[1], 1e-6)
        h.append((t, it.distance_m, hh))
        h[:] = [p for p in h if p[0] >= t - self.keep_s - 1e-9]
        self.last[tid] = t
        if len(self.hist) > 300:
            for oid in [o for o, lt in self.last.items() if t - lt > 5.0]:
                self.hist.pop(oid, None)
                self.last.pop(oid, None)
                self.parents.pop(oid, None)

    def measure(self, tid: int, t: float) -> tuple[float, float | None, float] | None:
        """(robust closing m/s, ln-height rate 1/s or None, median distance) over the last window, None while the window is not full."""
        h = self.hist.get(tid)
        if not h:
            return None
        if h[-1][0] != t:
            return None
        pts = [p for p in h if p[0] >= t - self.win - 1e-9]
        if len(pts) < self.min_pts or pts[-1][0] - pts[0][0] < 0.8 * self.win - 1e-9:
            # a track seen at gaps (frames where it was lost): look further back, up to ``maxLookS``, for the points the window lacks
            pts = [p for p in h if p[0] >= t - self.look - 1e-9]
            while len(pts) > self.min_pts and pts[1][0] <= t - 0.8 * self.win + 1e-9:
                pts = pts[1:]
            if len(pts) < self.min_pts or pts[-1][0] - pts[0][0] < 0.8 * self.win - 1e-9:
                return None
        ts = np.array([p[0] for p in pts])
        sl = theil_sen(ts, np.array([p[1] for p in pts]))
        if sl is None:
            return None
        hp = [p for p in pts if p[2] is not None]
        lr = None
        if len(hp) >= self.min_pts and hp[-1][0] - hp[0][0] >= 0.6 * self.win:
            lr = theil_sen(np.array([p[0] for p in hp]), np.log(np.array([p[2] for p in hp], dtype=float)))
        return -sl, lr, float(np.median([p[1] for p in pts]))

    def trusted(self, it: Item, t: float, first_t: float, u: float | None) -> tuple[bool, str]:
        """(ok, reason) for the motion words of the item: True when it may keep them. ``u``: our forward speed (None: not judged).
        A track that was trusted keeps it for ``holdS`` s while the window lacks points (a gap is no contradiction)."""
        ok, why = self._trusted(it, t, first_t, u)
        tid = it.track_id
        if ok:
            self.ok_t[tid] = t
        elif why in ("age", "window") and not self.strict:
            return (
                True,
                "young",
            )  # too little history to judge is no contradiction (``strict`` withdraws the claim all the same)
        elif why in ("window", "jump") and t - self.ok_t.get(tid, -math.inf) <= self.hold + 1e-9:
            return True, "held"  # trusted a moment ago: a glitch of one sample (or a gap) is no new contradiction
        return ok, why

    def _trusted(self, it: Item, t: float, first_t: float, u: float | None) -> tuple[bool, str]:
        if t - self.broken.get(it.track_id, -math.inf) < self.win + 1e-9:
            return (
                False,
                "jump",
            )  # the distance jumped within the window: no slope can be trusted (an id switch, a depth glitch)
        if t - first_t < self.min_age - 1e-9:
            return False, "age"
        m = self.measure(it.track_id, t)
        if m is None:
            return False, "window"
        closing, lrate, d_mid = m
        ego = 0.0 if u is None else float(u)
        along = closing - ego
        if it.approaching and along < self.min_along:
            return False, "slope"
        if it.receding and along > -self.min_along:
            return False, "slope"
        if lrate is not None and d_mid > 0.5 and (it.approaching or it.receding):
            excess = lrate - ego / d_mid  # the growth of the box that our own walking does not explain
            if it.approaching and excess < -self.loom_tol:
                return False, "loom"
            if it.receding and excess > self.loom_tol:
                return False, "loom"
        if not (it.approaching or it.receding) and not math.isfinite(closing):
            return False, "window"
        return True, "ok"

    def closing_of(self, tid: int, t: float) -> float | None:
        m = self.measure(tid, t)
        return None if m is None else m[0]
