"""Learned walking speed (v26.4.4, S2): step length from the body's own motion, no image and no GPS.

Per frame time ``t`` a 2 s causal window ``(t - 2, t]`` of the accelerometer and gyro gives a few features: the step
cadence (the pass's own estimate), the bob and sway RMS, the acceleration and rotation energy, the user's height and the
mount. A ridge regression maps them to the **step length** (speed / cadence, the stage 0 reference being the target);
the walking speed is cadence x step length. A standing user (the stationary flag) has speed 0; an unknown cadence has an
unknown speed (nan), which `fill_speed` holds for a few seconds like the dead reckoner does.

About ten numbers (the ``Steps-HackEye26.4.4.json`` release of HackEye-Models, read from
``HACKEYE_STEPS_MODEL``) so the phone can run it. Pure numpy.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import numpy as np
import numpy.typing as npt

from engine.egosignals import imu
from engine.egosignals.cadence import hold_last

__all__ = [
    "FEATURES",
    "WINDOW_S",
    "fill_speed",
    "load_model",
    "loro_splits",
    "make_model",
    "predict_step",
    "raw_coefficients",
    "ridge_fit",
    "ridge_predict",
    "segment_speed_ratios",
    "walking_speed",
    "window_features",
]

F64 = npt.NDArray[np.float64]
BoolArr = npt.NDArray[np.bool_]

WINDOW_S = 2.0
FEATURES: tuple[str, ...] = (
    "cadenceHz",
    "bobRms",
    "swayRms",
    "accelStd",
    "gyroRms",
    "userHeightM",
    "mountHead",
)
_MIN_FILL = 0.5  # a window needs this share of its samples


def _window_var(ts: F64, x: F64, tf: F64, window_s: float) -> F64:
    """Sum over the columns of ``x`` (N, C) of the variance within ``(t - window_s, t]`` per frame time; nan when the
    window holds less than half of the samples its length implies."""
    x = x.reshape(len(ts), -1)
    out = np.full(len(tf), np.nan)
    if len(ts) < 8:
        return out
    rate = 1.0 / float(np.median(np.diff(ts)))
    x = x - x.mean(axis=0)  # conditioning of the running sums (gravity is ~100 in squares)
    zero = np.zeros((1, x.shape[1]))
    c1, c2 = np.vstack([zero, np.cumsum(x, axis=0)]), np.vstack([zero, np.cumsum(x * x, axis=0)])
    lo = np.searchsorted(ts, tf - window_s, side="right")
    hi = np.searchsorted(ts, tf, side="right")
    n = (hi - lo).astype(np.float64)
    ok = n >= _MIN_FILL * window_s * rate
    nn = np.maximum(n, 1.0)[:, None]
    mean = (c1[hi] - c1[lo]) / nn
    var = (c2[hi] - c2[lo]) / nn - mean**2
    out[ok] = np.maximum(var.sum(axis=1), 0.0)[ok]
    return out


def window_features(
    s: dict[str, Any],
    t_frames: npt.ArrayLike,
    cadence_hz: npt.ArrayLike,
    user_height_m: float,
    head: bool,
    window_s: float = WINDOW_S,
    rate_hz: float = 60.0,
) -> F64:
    """The (N, len(FEATURES)) feature matrix at the frame times. ``s`` is the (cropped) sensors dict
    (``accl`` / ``accl_t`` with the channels up, right, forward; ``gyro`` / ``gyro_t``); ``cadence_hz`` the step
    cadence at the frame times (nan = unknown). Windows without enough samples give nan in the motion features."""
    tf = np.asarray(t_frames, dtype=np.float64)
    cad = np.asarray(cadence_hz, dtype=np.float64)
    out = np.full((len(tf), len(FEATURES)), np.nan)
    out[:, 0] = cad
    out[:, 5] = float(user_height_m)
    out[:, 6] = 1.0 if head else 0.0
    accl_t = np.asarray(s["accl_t"], dtype=np.float64)
    vt, vert, side = imu.vertical_signals(s, rate_hz)
    out[:, 1] = np.sqrt(_window_var(vt, vert, tf, window_s))
    out[:, 2] = np.sqrt(_window_var(vt, side, tf, window_s))
    norm = np.linalg.norm(np.asarray(s["accl"], dtype=np.float64), axis=1)
    out[:, 3] = np.sqrt(_window_var(accl_t, norm, tf, window_s))
    out[:, 4] = np.sqrt(_window_var(np.asarray(s["gyro_t"], dtype=np.float64), np.asarray(s["gyro"]), tf, window_s))
    return out


def ridge_fit(x: F64, y: F64, lam: float = 1.0) -> dict[str, Any]:
    """Ridge regression on standardised columns: ``y ~ intercept + coef . (x - mean) / scale``.

    A column without variance (every recording the same height, say) gets scale 1 and weight 0. Returns
    ``{mean, scale, coef, intercept, lambda}``."""
    x = np.asarray(x, dtype=np.float64)
    y = np.asarray(y, dtype=np.float64)
    mean = x.mean(axis=0)
    scale = x.std(axis=0)
    flat = scale < 1e-9
    scale = np.where(flat, 1.0, scale)
    z = np.where(flat, 0.0, (x - mean) / scale)
    ym = float(y.mean())
    a = z.T @ z + lam * np.eye(z.shape[1])
    coef = np.linalg.solve(a, z.T @ (y - ym))
    return {
        "mean": mean.tolist(),
        "scale": scale.tolist(),
        "coef": coef.tolist(),
        "intercept": ym,
        "lambda": float(lam),
    }


def ridge_predict(model: dict[str, Any], x: F64) -> F64:
    z = (np.asarray(x, dtype=np.float64) - np.asarray(model["mean"])) / np.asarray(model["scale"])
    out: F64 = float(model["intercept"]) + z @ np.asarray(model["coef"])
    return out


def raw_coefficients(model: dict[str, Any]) -> tuple[F64, float]:
    """The same model on raw feature values: ``(w, b)`` with ``y = b + w . x``."""
    w = np.asarray(model["coef"]) / np.asarray(model["scale"])
    b = float(model["intercept"]) - float(w @ np.asarray(model["mean"]))
    return w, b


def make_model(fit: dict[str, Any], **meta: Any) -> dict[str, Any]:
    """The steps model document (``Steps-*.json``): the fit plus the feature names, the step clamp and free metadata."""
    return {
        "features": list(FEATURES),
        "windowS": WINDOW_S,
        "stepRangeM": [0.3, 1.4],
        **fit,
        **meta,
    }


def load_model(path: str | Path) -> dict[str, Any]:
    doc: dict[str, Any] = json.loads(Path(path).read_text())
    if list(doc["features"]) != list(FEATURES):
        raise ValueError(f"steps model features {doc['features']} differ from {list(FEATURES)}")
    return doc


def predict_step(model: dict[str, Any], x: F64) -> F64:
    """Step length in metres per feature row, clamped to ``stepRangeM``; nan where a feature is nan."""
    lo, hi = (float(v) for v in model.get("stepRangeM", (0.3, 1.4)))
    step: F64 = np.clip(ridge_predict(model, x), lo, hi)
    return np.where(np.isfinite(np.asarray(x)).all(axis=1), step, np.nan)


def walking_speed(model: dict[str, Any], x: F64, stationary: npt.ArrayLike) -> F64:
    """Walking speed per frame in m/s: cadence x predicted step length; 0 while the stationary flag is set; nan when the
    cadence or a feature is unknown (the caller holds it, `fill_speed`)."""
    x = np.asarray(x, dtype=np.float64)
    stat = np.asarray(stationary, dtype=bool)
    v: F64 = x[:, 0] * predict_step(model, x)
    return np.where(stat, 0.0, v)


def fill_speed(t: npt.ArrayLike, speed: npt.ArrayLike, hold_s: float = 5.0) -> F64:
    """What the dead reckoner does with an unknown speed: the last known one is held for ``hold_s`` seconds, then 0."""
    tt = np.asarray(t, dtype=np.float64)
    held = hold_last(tt, np.asarray(speed, dtype=np.float64), hold_s)
    out: F64 = np.nan_to_num(held, nan=0.0).astype(np.float64)
    return out


def loro_splits(recordings: list[str]) -> list[tuple[str, list[str]]]:
    """Leave-one-recording-out: ``(held_out, the others)`` per recording; the held-out is never in the train set."""
    return [(r, [o for o in recordings if o != r]) for r in recordings]


def segment_speed_ratios(
    t: npt.ArrayLike, speed: npt.ArrayLike, ref_xy: npt.ArrayLike, segment_s: float = 10.0, step_s: float = 5.0
) -> list[float]:
    """Path length of the speed (sum of v dt, the speed of a frame holding until the next) over the path length of the
    reference, per ``segment_s`` segment starting at a multiple of ``step_s`` (the ``relative_pose_errors`` rule);
    segments over which the reference does not move are left out."""
    ts = np.asarray(t, dtype=np.float64)
    v = np.asarray(speed, dtype=np.float64)
    seg_ref = np.linalg.norm(np.diff(np.asarray(ref_xy, dtype=np.float64).reshape(-1, 2), axis=0), axis=1)
    dt = np.diff(ts)
    seg_lab = v[1:] * dt  # the pose at frame i+1 is reached with the speed of frame i+1, as PoseTracker.advance
    out: list[float] = []
    for i0 in range(len(ts)):
        q = ts[i0] / step_s
        if abs(q - round(q)) * step_s > 1e-6:
            continue
        j = int(np.searchsorted(ts, ts[i0] + segment_s - 1e-6))
        if j >= len(ts) or abs(ts[j] - (ts[i0] + segment_s)) > 1e-6:
            continue
        ref_len = float(seg_ref[i0:j].sum())
        if ref_len > 1e-9 and not math.isnan(ref_len):
            out.append(float(seg_lab[i0:j].sum()) / ref_len)
    return out
