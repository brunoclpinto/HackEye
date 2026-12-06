"""psi_w from the focus of expansion (v26.5.3, ``ego.walkingFrame`` "foe"; plan O27).

``engine.core.foe`` gives, per motion frame, where the walking direction pierces the image (``motion["foe"]``, a
fraction of the width). The Lens turns it into a horizontal bearing: that bearing IS the walking axis relative to the
camera axis (``psi_w``, + = to the right of where the camera looks), without any heading or GPS. A sample counts only
while the user walks straight (the gyro heading changes by less than ``maxYawRateDegS`` over +-0.5 s) and is not
standing still; ``psi_w`` is the median of the valid bearings of the last ``windowS`` (needs ``minObs``), clamped to
+-``clampDeg``, re-evaluated every ``stepS`` and held for ``holdS`` after the last estimate."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import numpy as np
import numpy.typing as npt

if TYPE_CHECKING:
    from engine.core.lens import Lens

__all__ = ["walking_yaw_foe"]

Arr = npt.NDArray[Any]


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
    f = np.asarray(foe, dtype=float)
    bearing = np.array([lens.bearing_deg(float(x)) if np.isfinite(x) else np.nan for x in f])
    ok = np.isfinite(bearing)
    hd = np.asarray(heading_deg, dtype=float)
    rate = np.abs(np.interp(t + 0.5, t, hd) - np.interp(t - 0.5, t, hd))  # deg over 1 s
    ok &= rate < max_rate
    if stationary is not None:
        ok &= ~np.asarray(stationary, dtype=bool)
    info["observations"] = int(ok.sum())
    est_t: list[float] = []
    est_v: list[float] = []
    for te in np.arange(t[0], t[-1] + 1e-9, step):
        hi = int(np.searchsorted(t, te, side="right"))
        lo = int(np.searchsorted(t, te - win, side="right"))
        m = ok[lo:hi]
        if int(m.sum()) < min_obs:
            continue
        est_t.append(float(te))
        est_v.append(float(max(-clamp, min(clamp, float(np.median(bearing[lo:hi][m]))))))
    info["estimates"] = len(est_t)
    if not est_t:
        return zero, no, info
    et, ev = np.asarray(est_t), np.asarray(est_v)
    k = np.searchsorted(et, t, side="right") - 1
    valid = (k >= 0) & (t - et[np.clip(k, 0, None)] <= hold)
    psi = np.where(valid, ev[np.clip(k, 0, None)], 0.0)
    q = np.percentile(ev, [25, 50, 75])
    info["medianDeg"], info["iqrDeg"] = round(float(q[1]), 2), round(float(q[2] - q[0]), 2)
    return psi, valid, info
