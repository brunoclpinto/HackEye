"""Defaults and merge of the fused-pose filter config (``ego.position`` of ``collision.json``)."""

from __future__ import annotations

import copy
from typing import Any

__all__ = ["default_cfg", "merged"]

_DEFAULT: dict[str, Any] = {
    # process noise
    "yawRateSigmaDegS": 0.1,  # white noise of the gyro rate (deg/s per sqrt(Hz)), adds heading variance
    "biasWalkDegSPerS": 0.005,  # random walk of the gyro bias (deg/s per sqrt(s))
    "accelSigma": 0.5,  # random walk of the walking speed (m/s per sqrt(s))
    "posSigmaPerSqrtS": 0.02,  # tiny position noise (m per sqrt(s)), keeps the filter from being overconfident
    # initial state
    "biasInitSigmaDegS": 0.5,
    "speedInitSigma": 1.0,
    # speed measurement (the pass's rule speed or the learned one)
    "speed": {"enabled": True, "relSigma": 0.25, "minSigma": 0.1, "gate": 9.0, "holdS": 5.0},
    # stationary: zero-velocity update plus a bias measurement from the gyro rate
    "stationary": {
        "enabled": True,
        "zuptSigma": 0.03,
        "biasEnabled": True,
        "rateSigmaDegS": 1.0,
        "maxRateDegS": 3.0,
        "minS": 1.0,
        "gate": 9.0,
    },
    # walking straight: a small yaw rate is a weak look at the gyro bias (no standing span needed); off
    "walk": {"enabled": False, "minSpeedMps": 0.3, "maxRateDegS": 3.0, "rateSigmaDegS": 10.0, "gate": 9.0},
    # GPS: position of good fixes, course only when moving. Off by default (v26.4.4 E3): on 10 s segments it adds no
    # information beyond the gyro + walking speed, and its course noise raised the heading error
    # (Chest-0004 2.9 -> 4.5 deg)
    "gps": {
        "enabled": False,
        "minFix": 3,
        "maxDop": 2.5,
        "sigmaM": 3.0,
        "minSigmaM": 2.0,
        "everyS": 1.0,
        "gate": 9.21,
        "originSigmaDeg": 5.0,
        "course": True,
        "courseWindowS": 8.0,
        "courseEveryS": 1.0,
        "courseMinTravelM": 6.0,
        "courseMinSpeedMps": 0.6,
        "courseMaxTurnDeg": 25.0,
        "courseSigmaDeg": 10.0,
        "courseGate": 9.0,
        "courseInitN": 5,
    },
    # online map's alignment proposal (offline use; the pass has no map when the filter runs): off
    "align": {"enabled": False, "sigmaDeg": 3.0, "gate": 9.0},
    "timeOffsetS": -0.10,  # the video frame at t shows what the gyro felt at t + offset (clamped to <= 0: causal)
}


def default_cfg() -> dict[str, Any]:
    return copy.deepcopy(_DEFAULT)


def merged(cfg: dict[str, Any] | None) -> dict[str, Any]:
    """The defaults with ``cfg`` laid over them (one level of nested dicts is merged key by key)."""
    out = default_cfg()
    for k, v in (cfg or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k].update(v)
        else:
            out[k] = v
    return out
