"""Robust approach / receding verdict of a mover that survives image-track churn and distance noise (v26.5.11, review 5)."""
# ruff: noqa: E501

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any

import numpy as np

from engine.core.config import mode_on
from engine.motion.trust import theil_sen

if TYPE_CHECKING:
    from engine.core.types import Item

__all__ = ["RobustMover"]


class RobustMover:
    """v26.5.11 (``motion.robust``, review 5, 239 s: the person who walked straight at us was seen from ~234.5 s at ~18 m, but the image tracks
    churned every 0.5-1 s and the contact-row distance jumped by +-4 m from frame to frame, so ``closingMps`` stayed None until 238.35 s;
    137.2 s: the cyclist who rode away at 4 m/s was spoken).

    Per mover track (the history of a re-linked fragment starts with its parent's: ``parents``, set by the tracking stage) the keyframe samples
    (t, distance, bbox height) of the last ``keepS`` s are kept WITHOUT the jump resets of ``MoverTrust``: a jump is one outlier among the pairwise
    slopes, not the start of a new window. Over the last ``windowS`` s (>= ``minPoints`` samples spanning >= ``minSpanS``) the Theil-Sen slope of the
    distance (the median of the pairwise slopes, pairs >= 0.3 s apart) is the robust closing speed (the rate the gap shrinks at, our own walking
    included). Verdicts:

    * **approach**: the mover's own speed towards us (closing minus our speed ``u``) is >= ``minAlongMps`` AND at least ``agree`` of the pairwise
      slopes say so (a handful of wild pairs cannot decide), and the bbox looming (Theil-Sen of ln height, depth-free) does not contradict it beyond
      what our own walking explains (``loomTol``);
    * **recede**: the gap grows by more than max(``recedeMps``, the slope's sigma, capped at ``sigmaCapMps``), over a span >= ``confirmMovingS`` (the
      rule of ``speech.away``), by the same share of pairs and the same looming check.

    A verdict must hold for ``confirmS`` seconds (on consecutive keyframes) to be established; an established one is kept ``holdS`` s through frames without
    a verdict (a gap, a lost sample) and ends at once when the opposite verdict is reached or the measured closing no longer supports it (a
    receding mover that turns back or stops in the path: the closing is positive again). ``verdict`` is "approach" | "recede" | "" with the
    robust closing speed."""

    def __init__(self, cfg: dict[str, Any]) -> None:
        self.on = mode_on(cfg.get("enabled", False))
        self.cfg = cfg
        self.win = float(cfg.get("windowS", 1.5))
        self.min_pts = int(cfg.get("minPoints", 5))
        self.min_span = float(cfg.get("minSpanS", 1.0))
        self.fit_span = float(
            cfg.get("fitSpanS", 0.0)
        )  # v26.6.11: the window must span this much before it is fitted (5 points at the reference rate)
        self.recede_span = float(cfg.get("confirmMovingS", 0.8))
        self.keep = float(cfg.get("keepS", 3.0))
        self.min_along = float(cfg.get("minAlongMps", 0.5))
        self.recede_mps = float(cfg.get("recedeMps", 0.3))
        self.sigma_cap = float(cfg.get("sigmaCapMps", 1.0))
        self.agree = float(cfg.get("agree", 0.6))
        self.max_mps = {
            str(k): float(v) for k, v in (cfg.get("maxMps") or {"person": 10.0, "rider": 16.0, "vehicle": 30.0}).items()
        }
        self.loom_tol = float(cfg.get("loomTol", 0.12))
        self.confirm_s = float(
            cfg.get("confirmS", 0.3)
        )  # v26.6.11: seconds a verdict must hold (was ``confirmFrames``)
        self.miss_s = float(
            cfg.get("missResetS", 0.3)
        )  # v26.6.11: no verdict for this long restarts the confirmation (was 2 frames)
        self.hold = float(cfg.get("holdS", 0.8))
        self.hist: dict[int, list[tuple[float, float, float | None, float]]] = {}
        self.last: dict[int, float] = {}
        self.parents: dict[int, int] = {}  # a fragment's track id -> the track it continues (set by the tracking stage)
        self.state: dict[int, dict[str, Any]] = {}

    def observe(self, it: Item, t: float) -> None:
        """One keyframe sample of a mover item (before ``verdict``)."""
        if not self.on or it.coasting or it.ghost or it.held:
            return
        tid = it.track_id
        h = self.hist.get(tid)
        if h is None:
            p = self.parents.get(tid)
            h = list(self.hist.get(p, [])) if p is not None else []
            self.hist[tid] = h
            if p is not None and p in self.state:
                self.state[tid] = dict(self.state[p])
        if h and h[-1][0] >= t - 1e-9:
            return
        hh = None if it.clipped else max(it.bbox[3] - it.bbox[1], 1e-6)
        h.append((t, it.distance_m, hh, it.lateral_m))
        h[:] = [p for p in h if p[0] >= t - self.keep - 1e-9]
        self.last[tid] = t
        if len(self.hist) > 300:
            for oid in [o for o, lt in self.last.items() if t - lt > 5.0]:
                for d in (self.hist, self.last, self.parents, self.state):
                    d.pop(oid, None)

    def fit(self, tid: int, t: float, u: float) -> dict[str, float] | None:
        """The robust fit over the last window: closing (m/s), share of pairs per verdict, sigma, looming excess, span; None while the window is
        not full (too few samples / too short a span)."""
        h = self.hist.get(tid)
        if not h or abs(h[-1][0] - t) > 1e-6:
            return None
        pts = [p for p in h if p[0] >= t - self.win - 1e-9]
        if (
            len(pts) < self.min_pts
            or pts[-1][0] - pts[0][0] < max(min(self.min_span, self.recede_span), self.fit_span) - 1e-9
        ):
            return None
        ts = np.array([p[0] for p in pts])
        ds = np.array([p[1] for p in pts])
        i, j = np.triu_indices(len(ts), 1)
        ok = (ts[j] - ts[i]) >= 0.3
        if not ok.any():
            return None
        sl = (ds[j][ok] - ds[i][ok]) / (ts[j][ok] - ts[i][ok])  # d(distance)/dt of every pair
        closing = -float(np.median(sl))
        # sigma of the slope from the scatter about the line (as ``OwnMotion.estimate``)
        icpt = float(np.median(ds + closing * ts))  # the fitted line: distance(t) = icpt - closing * t
        r = ds - (icpt - closing * ts)
        scale = max(1.4826 * float(np.median(np.abs(r - np.median(r)))), 0.3)
        sxx = float(((ts - ts.mean()) ** 2).sum())
        sigma = scale / math.sqrt(sxx) if sxx > 0 else math.inf
        d_mid = float(np.median(ds))
        hp = [p for p in pts if p[2] is not None]
        excess: float | None = None
        if len(hp) >= self.min_pts and hp[-1][0] - hp[0][0] >= 0.6 * self.win and d_mid > 0.5:
            lr = theil_sen(np.array([p[0] for p in hp]), np.log(np.array([p[2] for p in hp], dtype=float)))
            if lr is not None:
                excess = lr - u / d_mid  # the growth of the box that our own walking does not explain
        return {
            "closing": closing,
            "app_share": float(np.mean(-sl - u >= self.min_along)),
            "rec_share": float(np.mean(-sl <= -self.recede_mps)),
            "sigma": sigma,
            "span": float(ts[-1] - ts[0]),
            "excess": math.nan if excess is None else excess,
            "d_now": icpt - closing * t,
            "lat": float(np.median([p[3] for p in pts])),
        }

    def verdict(
        self, tid: int, t: float, u: float | None, cls: str = "person"
    ) -> tuple[str, float | None, float | None, float | None]:
        """("approach" | "recede" | "", robust closing m/s, fitted distance now, median lateral of the window) of this track now (``u``: our forward speed, None = unknown: no
        verdict; a closing speed beyond ``maxMps`` of the class is a depth glitch, no verdict)."""
        st = self.state.setdefault(
            tid,
            {"kind": "", "run": 0, "run_t0": None, "miss_t0": None, "kind_run": "", "t_ok": -math.inf, "closing": None},
        )
        h = self.hist.get(tid)
        if (
            u is None or not h or abs(h[-1][0] - t) > 1e-6
        ):  # no sample this frame (not a keyframe): the verdict stands as it was
            return (
                (str(st["kind"]), st["closing"], st.get("d_now"), st.get("lat"))
                if (st["kind"] and u is not None)
                else ("", None, None, None)
            )
        f = self.fit(tid, t, float(u))
        cur = ""
        if f is not None:
            c, ex = f["closing"], f["excess"]
            if abs(c) > self.max_mps.get(cls, 8.0):
                pass
            elif (
                c - u >= self.min_along
                and f["span"] >= self.min_span - 1e-9
                and f["app_share"] >= self.agree
                and not (not math.isnan(ex) and ex < -self.loom_tol)
            ):
                cur = "approach"
            elif (
                c <= -max(self.recede_mps, min(f["sigma"], self.sigma_cap))
                and f["span"] >= self.recede_span - 1e-9
                and f["rec_share"] >= self.agree
                and not (not math.isnan(ex) and ex > self.loom_tol)
            ):
                cur = "recede"
            st["closing"], st["d_now"], st["lat"] = c, f["d_now"], f["lat"]
            if cur == "":  # the measured closing no longer supports the established verdict: it ends at once
                if st["kind"] == "approach" and c - u < -0.3:
                    st["kind"] = ""
                if st["kind"] == "recede" and c > -0.5 * self.recede_mps:
                    st["kind"] = ""
        if cur and st["kind"] and cur != st["kind"]:
            st["kind"] = ""  # the opposite verdict ends the established one at once
        if cur:
            if st["kind_run"] != cur:
                st["run_t0"] = t
            st["run"] = st["run"] + 1 if st["kind_run"] == cur else 1
            st["kind_run"] = cur
            if t - st["run_t0"] >= self.confirm_s - 1e-9:
                st["kind"], st["t_ok"] = cur, t
            st["miss"], st["miss_t0"] = 0, None
        else:
            st["miss"] = st.get("miss", 0) + 1
            st["miss_t0"] = t if st.get("miss_t0") is None else st["miss_t0"]
            if (
                t - st["miss_t0"] >= self.miss_s - 1e-9
            ):  # a gap in the verdict (a wild sample) does not restart the confirmation
                st["run"], st["kind_run"], st["run_t0"] = 0, "", None
        if st["kind"] and t - st["t_ok"] > self.hold + 1e-9 and cur != st["kind"]:
            st["kind"] = ""
        return (
            (str(st["kind"]), st["closing"], st.get("d_now"), st.get("lat")) if st["kind"] else ("", None, None, None)
        )
