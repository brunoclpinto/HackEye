"""Collision-course labels from the offline tracks and the reference pose (v26.4.7 S1).

For a labelled mover object and a frame ``t0``: the true closest approach between the object's smoothed future path
(``labels-v1``, ``engine.tracking.offline``) and the user's real future path (the reference pose ``track.npz``) over
the next ``horizon_s`` (``roles.courseMaxSeconds``, 8 s). ``course`` = that closest approach is within
``beep_lateral_m`` (``roles.beepLateralM``, 0.9 m). The "straight" variant replaces the user's real path with the user
walking straight on at the current speed (what the image rule and the constant-velocity world tracks assume); the
object's path stays the real one.

Pure numpy, non-causal, nothing here feeds a decision. World frame = the reference ground frame (x, y, metres; the
labels' ``sX`` / ``sY``); times are video seconds.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import numpy as np
import numpy.typing as npt

if TYPE_CHECKING:
    from collections.abc import Mapping

__all__ = [
    "CourseConfig",
    "CourseResult",
    "build_course",
    "course_along",
    "episodes",
    "user_velocity",
]

F64 = npt.NDArray[np.float64]
BoolArr = npt.NDArray[np.bool_]


@dataclass(frozen=True)
class CourseConfig:
    horizon_s: float = 8.0  # roles.courseMaxSeconds
    beep_lateral_m: float = 0.9  # roles.beepLateralM: the body width (lane half-width 0.6 + the body)
    step_s: float = 0.1  # sampling of the two future paths
    speed_window_s: float = 1.0  # the user's current velocity: central difference over this window
    still_speed_mps: float = 0.1  # below this the user is standing: the straight path stays where it is
    min_cover_s: float | None = None  # a "no course" answer needs this much of the horizon covered (None = all of it)


@dataclass
class CourseResult:
    """Per query time (every field ``(M,)``)."""

    closest_m: F64  # true closest approach to the user over the horizon (NaN where the paths do not overlap)
    closest_s: F64  # its time after the query time
    course: BoolArr  # closest_m <= beep_lateral_m
    valid: BoolArr  # the answer is certain: a course was found, or both paths cover the whole horizon
    straight_m: F64  # the same against the user walking straight on at the current velocity
    straight_s: F64
    straight_course: BoolArr
    straight_valid: BoolArr  # a course was found, or the object path covers the whole horizon
    covered_s: F64  # seconds of the horizon both real paths cover


def user_velocity(ref_t: F64, ref_xy: F64, t: F64, window_s: float) -> F64:
    """The user's world velocity ``(M, 2)`` at times ``t`` (central difference of the reference over ``window_s``)."""
    lo = np.maximum(t - 0.5 * window_s, ref_t[0])
    hi = np.minimum(t + 0.5 * window_s, ref_t[-1])
    dt = np.maximum(hi - lo, 1e-6)
    out = np.empty((len(t), 2), dtype=np.float64)
    for k in range(2):
        out[:, k] = (np.interp(hi, ref_t, ref_xy[:, k]) - np.interp(lo, ref_t, ref_xy[:, k])) / dt
    return out


def _path(t: F64, xy: F64, q: F64) -> F64:
    return np.stack([np.interp(q, t, xy[:, 0]), np.interp(q, t, xy[:, 1])], axis=-1)


def course_along(
    obj_t: F64,
    obj_xy: F64,
    ref_t: F64,
    ref_xy: F64,
    query_t: F64,
    cfg: CourseConfig | None = None,
) -> CourseResult:
    """Closest approach of one object to the user after each query time (see the module docstring)."""
    c = cfg or CourseConfig()
    q = np.asarray(query_t, dtype=np.float64)
    m = len(q)
    s = np.arange(0.0, c.horizon_s + 1e-9, c.step_s)
    times = q[:, None] + s[None, :]  # (M, K)
    flat = times.ravel()
    obj = _path(obj_t, obj_xy, flat).reshape(m, len(s), 2)
    user = _path(ref_t, ref_xy, flat).reshape(m, len(s), 2)
    v0 = user_velocity(ref_t, ref_xy, q, c.speed_window_s)
    speed = np.hypot(v0[:, 0], v0[:, 1])
    v0 = np.where((speed >= c.still_speed_mps)[:, None], v0, 0.0)
    p0 = _path(ref_t, ref_xy, q)
    straight = p0[:, None, :] + v0[:, None, :] * s[None, :, None]
    obj_ok = times <= obj_t[-1] + 1e-9
    both_ok = obj_ok & (times <= ref_t[-1] + 1e-9)
    d_real = np.where(both_ok, np.hypot(*np.moveaxis(obj - user, -1, 0)), np.inf)
    d_str = np.where(obj_ok, np.hypot(*np.moveaxis(obj - straight, -1, 0)), np.inf)
    out_m, out_s, out_c = [], [], []
    for d in (d_real, d_str):
        k = np.argmin(d, axis=1)
        best = d[np.arange(m), k]
        found = np.isfinite(best)
        out_m.append(np.where(found, best, np.nan))
        out_s.append(np.where(found, s[k], np.nan))
        out_c.append(found & (best <= c.beep_lateral_m))
    covered = np.minimum.reduce([np.full(m, c.horizon_s), obj_t[-1] - q, ref_t[-1] - q])
    covered = np.maximum(covered, 0.0)
    obj_cover = np.clip(obj_t[-1] - q, 0.0, c.horizon_s)
    full = (c.horizon_s if c.min_cover_s is None else min(c.min_cover_s, c.horizon_s)) - 1e-6
    return CourseResult(
        closest_m=out_m[0],
        closest_s=out_s[0],
        course=out_c[0],
        valid=out_c[0] | (covered >= full),
        straight_m=out_m[1],
        straight_s=out_s[1],
        straight_course=out_c[1],
        straight_valid=out_c[1] | (obj_cover >= full),
        covered_s=covered,
    )


def build_course(
    labels: Mapping[str, npt.NDArray[np.generic]], ref_t: F64, ref_xy: F64, cfg: CourseConfig | None = None
) -> dict[str, npt.NDArray[np.generic]]:
    """Course labels of every state row of a ``labels-v1`` recording (movers only).

    Returns ``(S,)`` arrays aligned with the labels' state rows: ``cClosestM``, ``cClosestS``, ``cCourse``,
    ``cValid``, ``cStraightM``, ``cStraightS``, ``cStraightCourse``, ``cStraightValid``, ``cCoveredS``; plus
    ``isMover`` ``(S,)`` bool (the row's object is not static)."""
    s_obj = np.asarray(labels["sObj"]).astype(np.int64)
    s_frame = np.asarray(labels["sFrame"]).astype(np.int64)
    frame_t = np.asarray(labels["frameT"], dtype=np.float64)
    static = np.asarray(labels["objStatic"]).astype(bool)
    n = len(s_obj)
    f8 = np.full(n, np.nan)
    out: dict[str, npt.NDArray[np.generic]] = {
        "cClosestM": f8.copy(),
        "cClosestS": f8.copy(),
        "cStraightM": f8.copy(),
        "cStraightS": f8.copy(),
        "cCoveredS": f8.copy(),
        "cCourse": np.zeros(n, dtype=bool),
        "cValid": np.zeros(n, dtype=bool),
        "cStraightCourse": np.zeros(n, dtype=bool),
        "cStraightValid": np.zeros(n, dtype=bool),
        "isMover": ~static[s_obj] if n else np.zeros(0, dtype=bool),
    }
    if n == 0:
        return out
    sx = np.asarray(labels["sX"], dtype=np.float64)
    sy = np.asarray(labels["sY"], dtype=np.float64)
    bounds = np.flatnonzero(np.diff(s_obj)) + 1
    for rows in np.split(np.arange(n), bounds):
        if static[s_obj[rows[0]]]:
            continue
        t = frame_t[s_frame[rows]]
        r = course_along(t, np.stack([sx[rows], sy[rows]], axis=1), ref_t, ref_xy, t, cfg)
        out["cClosestM"][rows] = r.closest_m
        out["cClosestS"][rows] = r.closest_s
        out["cStraightM"][rows] = r.straight_m
        out["cStraightS"][rows] = r.straight_s
        out["cCoveredS"][rows] = r.covered_s
        out["cCourse"][rows] = r.course
        out["cValid"][rows] = r.valid
        out["cStraightCourse"][rows] = r.straight_course
        out["cStraightValid"][rows] = r.straight_valid
    return out


def episodes(flag: BoolArr, max_gap: int = 1) -> list[tuple[int, int]]:
    """Runs ``(first, last)`` (inclusive) of True in ``flag``; runs at most ``max_gap`` False entries apart merge."""
    idx = np.flatnonzero(flag)
    if not len(idx):
        return []
    out: list[tuple[int, int]] = []
    a = b = int(idx[0])
    for i in idx[1:]:
        if int(i) - b - 1 <= max_gap:
            b = int(i)
        else:
            out.append((a, b))
            a = b = int(i)
    out.append((a, b))
    return out
