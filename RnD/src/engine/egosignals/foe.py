"""psi_w from the focus of expansion (v26.5.3, ``ego.walkingFrame`` "foe"; plan O27).

``engine.core.foe`` gives, per motion frame, where the walking direction pierces the image (``motion["foe"]``, a
fraction of the width). The Lens turns it into a horizontal bearing: that bearing IS the walking axis relative to the
camera axis (``psi_w``, + = to the right of where the camera looks), without any heading or GPS. A sample counts only
while the user walks straight (the gyro heading changes by less than ``maxYawRateDegS`` over +-0.5 s) and is not
standing still; ``psi_w`` is the median of the valid bearings of the last ``windowS`` (needs ``minObs``), clamped to
+-``clampDeg``, re-evaluated every ``stepS`` and held for ``holdS`` after the last estimate."""

from __future__ import annotations

import itertools
from typing import TYPE_CHECKING, Any

import numpy as np
import numpy.typing as npt

if TYPE_CHECKING:
    from engine.core.lens import Lens

__all__ = ["detect_shifts", "foe_bearing", "foe_estimates", "foe_gate", "foe_hold", "walking_yaw_foe"]

Arr = npt.NDArray[Any]


def _abs_dev(x: Arr) -> float:
    return float(np.abs(x - np.median(x)).sum()) if len(x) else 0.0


def detect_shifts(
    t: Arr, psi: Arr, min_step_deg: float = 3.0, min_segment_s: float = 60.0, min_gain: float = 0.5
) -> list[float]:
    """v26.5.4: the times of the harness shifts in a ``psi_w`` series (a step of the median that stays): binary
    segmentation on 1 s samples. A split at ``c`` (>= ``min_segment_s`` from either end, tried every 2 s) is kept
    when the medians left / right of it differ by >= ``min_step_deg`` and it removes at least ``min_gain`` deg per
    sample of absolute deviation from the segment medians; both sides are then split again. Offline (diagnostic: it
    reads the whole walk); ``t`` ascending, ``psi`` only where valid."""
    t, psi = np.asarray(t, dtype=float), np.asarray(psi, dtype=float)
    if len(t) < 2:
        return []
    sec, first = np.unique(np.floor(t).astype(int), return_index=True)
    tt, pp = sec.astype(float), psi[first]

    def split(lo: float, hi: float) -> list[float]:
        a, b = int(np.searchsorted(tt, lo)), int(np.searchsorted(tt, hi))
        base = _abs_dev(pp[a:b])
        best: tuple[float, float, float, float] | None = None
        for c in np.arange(lo + min_segment_s, hi - min_segment_s + 1e-9, 2.0):
            k = int(np.searchsorted(tt, c))
            gain = base - _abs_dev(pp[a:k]) - _abs_dev(pp[k:b])
            if best is None or gain > best[0]:
                best = (gain, float(c), float(np.median(pp[a:k])), float(np.median(pp[k:b])))
        if best is None or abs(best[3] - best[2]) < min_step_deg or best[0] / max(b - a, 1) < min_gain:
            return []
        return [*split(lo, best[1]), best[1], *split(best[1], hi)]

    return sorted(split(float(tt[0]), float(tt[-1]) + 1.0))


def segment_stats(t: Arr, psi: Arr, cuts: list[float]) -> list[dict[str, float]]:
    """Per stable segment between the shifts ``cuts``: {fromS, toS, medianDeg, iqrDeg, n}."""
    t, psi = np.asarray(t, dtype=float), np.asarray(psi, dtype=float)
    edges = [float(t[0]), *cuts, float(t[-1]) + 1e-6]
    out = []
    for a, b in itertools.pairwise(edges):
        v = psi[(t >= a) & (t < b)]
        q = np.percentile(v, [25, 50, 75]) if len(v) else np.zeros(3)
        out.append(
            {
                "fromS": round(a, 1),
                "toS": round(b, 1),
                "medianDeg": round(float(q[1]), 2),
                "iqrDeg": round(float(q[2] - q[0]), 2),
                "n": len(v),
            }
        )
    return out


def foe_bearing(foe: Arr, lens: Lens) -> Arr:
    """The horizontal bearing (deg) of each FOE sample (nan = none)."""
    return np.array([lens.bearing_deg(float(x)) if np.isfinite(x) else np.nan for x in np.asarray(foe, dtype=float)])


def foe_gate(t: Arr, bearing: Arr, heading_deg: Arr, stationary: Arr | None, max_rate: float) -> Arr:
    """The samples that count: a finite bearing, the gyro heading turning less than ``max_rate`` deg over +-0.5 s,
    not standing."""
    ok = np.isfinite(bearing)
    hd = np.asarray(heading_deg, dtype=float)
    rate = np.abs(np.interp(t + 0.5, t, hd) - np.interp(t - 0.5, t, hd))  # deg over 1 s
    ok &= rate < max_rate
    if stationary is not None:
        ok &= ~np.asarray(stationary, dtype=bool)
    return ok


def foe_estimates(
    t: Arr, bearing: Arr, ok: Arr, te: Arr, win: float, min_obs: int, clamp: float
) -> tuple[list[float], list[float]]:
    """The estimates at the times ``te``: the median bearing of the counted samples of the last ``win`` seconds (>=
    ``min_obs`` of them), clamped. ``t`` must reach back ``win`` seconds before the first ``te`` (or start where the
    run does)."""
    est_t: list[float] = []
    est_v: list[float] = []
    for e in te:
        hi = int(np.searchsorted(t, e, side="right"))
        lo = int(np.searchsorted(t, e - win, side="right"))
        m = ok[lo:hi]
        if int(m.sum()) < min_obs:
            continue
        est_t.append(float(e))
        est_v.append(float(max(-clamp, min(clamp, float(np.median(bearing[lo:hi][m]))))))
    return est_t, est_v


def foe_hold(t: Arr, et: Arr, ev: Arr, hold: float) -> tuple[Arr, Arr]:
    """(psi, valid) per ``t``: the last estimate at or before it, held ``hold`` seconds (0 / False before and after)."""
    k = np.searchsorted(et, t, side="right") - 1
    valid = (k >= 0) & (t - et[np.clip(k, 0, None)] <= hold)
    return np.where(valid, ev[np.clip(k, 0, None)], 0.0), valid


def walking_yaw_foe(
    t: Arr,
    foe: Arr | None,
    lens: Lens,
    heading_deg: Arr,
    stationary: Arr | None,
    cfg: dict[str, Any] | None = None,
) -> tuple[Arr, Arr, dict[str, Any]]:
    """(psi_w per ``t``, valid per ``t``, info {"observations", "estimates", "medianDeg", "iqrDeg", "source"}).

    ``t``: the motion track's times; ``foe``: the FOE per ``t`` (fraction of the width, nan = none) or None;
    ``lens``: the grid lens; ``heading_deg``: the camera's gyro heading on ``t`` (turn gate); ``stationary``: bool per
    ``t`` (a standing user has no expansion) or None."""
    c = cfg or {}
    t = np.asarray(t, dtype=float)
    zero, no = np.zeros(len(t)), np.zeros(len(t), dtype=bool)
    info: dict[str, Any] = {"observations": 0, "estimates": 0, "medianDeg": 0.0, "iqrDeg": 0.0, "source": "foe"}
    if foe is None or len(t) < 2 or len(foe) != len(t):
        return zero, no, info
    win, min_obs = float(c.get("windowS", 20.0)), int(c.get("minObs", 30))
    clamp, hold = float(c.get("clampDeg", 25.0)), float(c.get("holdS", 10.0))
    step = float(c.get("stepS", 0.2))
    max_rate = float(c.get("maxYawRateDegS", 6.0))
    bearing = foe_bearing(foe, lens)
    ok = foe_gate(t, bearing, heading_deg, stationary, max_rate)
    info["observations"] = int(ok.sum())
    est_t, est_v = foe_estimates(t, bearing, ok, np.arange(t[0], t[-1] + 1e-9, step), win, min_obs, clamp)
    info["estimates"] = len(est_t)
    if not est_t:
        return zero, no, info
    et, ev = np.asarray(est_t), np.asarray(est_v)
    psi, valid = foe_hold(t, et, ev, hold)
    q = np.percentile(ev, [25, 50, 75])
    info["medianDeg"], info["iqrDeg"] = round(float(q[1]), 2), round(float(q[2] - q[0]), 2)
    # v26.5.4 (diagnostic, offline): the harness shifts of the walk and the IQR of each stable segment between them
    cuts = detect_shifts(t[valid], psi[valid], float(c.get("shiftMinDeg", 3.0)), float(c.get("shiftMinSegmentS", 60.0)))
    segs = segment_stats(t[valid], psi[valid], cuts)
    info["shiftsS"] = [round(x, 1) for x in cuts]
    info["segments"] = segs
    info["segmentIqrDeg"] = max(x["iqrDeg"] for x in segs)
    return psi, valid, info
