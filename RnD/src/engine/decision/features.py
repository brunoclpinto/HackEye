"""The features of one (frame, item) row (v26.4.8): the columns of the decision rows and what the head reads.

``FEATURES`` are the raw columns written by ``learned/decision/extract_rows.py`` of HackEye-Models (``X`` of the row files) and computed in the pass by
``item_features`` from the same sources: the item's ``hazards.json`` entry (``h``), the frame's ``ego`` dict, the item's world
track of the previous frame (``w``, a ``worldTracks`` row) and the number of frames the track was seen before (``age``). A missing
value is NaN. ``model_input`` turns the raw vector into the net's input: each column standardised with the training mean / std
(NaN reads as the mean) plus one 0 / 1 "missing" flag per column, clipped to +-6. numpy and the stdlib only.
"""

# ruff: noqa: E501

from __future__ import annotations

import math
import warnings
from typing import Any

import numpy as np
import numpy.typing as npt

F32 = npt.NDArray[np.float32]

__all__ = [
    "FEATURES",
    "N_FEATURES",
    "N_INPUT",
    "ROLES_DEFAULTS",
    "image_course",
    "item_features",
    "model_input",
    "rows_matrix",
    "world_fields",
    "world_index",
]

NAN = float("nan")
ROLES_DEFAULTS: dict[str, float] = {
    "courseMinClosingMps": 0.2,
    "lateralVelDeadbandMps": 2.0,
    "lateralVelMaxMps": 8.0,
}
FEATURES: tuple[str, ...] = (
    "distanceM",
    "steps",
    "lateralM",
    "absLateralM",
    "bearingDeg",
    "closingMps",
    "latVelMps",
    "crossMps",
    "areaFrac",
    "bboxW",
    "bboxH",
    "contactY",
    "depthM",
    "isStatic",
    "isMoving",
    "isFeature",
    "movingState",
    "sourceMap",
    "coasting",
    "ghost",
    "lanePart",
    "nearPass",
    "clipped",
    "icTtcS",
    "icLateralM",
    "wHave",
    "wTrusted",
    "wCourseOk",
    "wTtcS",
    "wCpaM",
    "wOnCourse",
    "wSigmaM",
    "wSpeedMps",
    "egoSpeedMps",
    "egoStationary",
    "ageFrames",
)
N_FEATURES = len(FEATURES)
N_INPUT = 2 * N_FEATURES  # standardised columns + missing flags
CLIP = 6.0


def _f(v: Any) -> float:
    return NAN if v is None else float(v)


def world_index(rows: list[dict[str, Any]] | None) -> dict[int, dict[str, Any]]:
    """A frame's world tracks by image track id (``imageTracks`` and ``trackId``)."""
    out: dict[int, dict[str, Any]] = {}
    for w in rows or []:
        ids = list(w.get("imageTracks") or [])
        if w.get("trackId") is not None:
            ids.append(w["trackId"])
        for tid in ids:
            out[int(tid)] = w
    return out


def world_fields(w: dict[str, Any] | None) -> list[float]:
    """(wHave, wTrusted, wCourseOk, wTtcS, wCpaM signed, wOnCourse, wSigmaM, wSpeedMps) of a world track row (the numbers
    ``pipeline.glue.world_courses`` reads: time = ``ttcS`` else ``cpaS``, ``cpaM`` signed by the side the item is on)."""
    if w is None:
        return [0.0, 0.0, 0.0, NAN, NAN, 0.0, NAN, NAN]
    ok = bool(w.get("trusted")) and w.get("cpaM") is not None and w.get("cpaS") is not None
    t = w["ttcS"] if w.get("ttcS") is not None else w.get("cpaS")
    side = w.get("right") or w.get("relHeadingDeg") or 0.0
    cpa = w.get("cpaM")
    signed = NAN if cpa is None else (-float(cpa) if side < 0 else float(cpa))
    return [
        1.0,
        float(bool(w.get("trusted"))),
        float(ok),
        _f(t),
        signed,
        float(bool(w.get("onCourse"))),
        _f(w.get("sigmaM")),
        _f(w.get("speedMps")),
    ]


def image_course(h: dict[str, Any], roles: dict[str, float]) -> tuple[float, float]:
    """``roles.image_course`` on a hazards entry: (time to meet, lateral at the meeting), NaN NaN without a closing mover."""
    c = h.get("closingMps")
    if c is None or c < roles["courseMinClosingMps"] or h.get("distanceM") is None:
        return NAN, NAN
    t = h["distanceM"] / c
    v = h.get("latVelMps")
    side = 0.0
    if v is not None and abs(v) >= roles["lateralVelDeadbandMps"]:
        side = max(-roles["lateralVelMaxMps"], min(roles["lateralVelMaxMps"], v))
    return float(t), float((h.get("lateralM") or 0.0) + side * t)


def item_features(
    h: dict[str, Any], ego: dict[str, Any], w: dict[str, Any] | None, age: int, roles: dict[str, float] | None = None
) -> list[float]:
    """The ``N_FEATURES`` raw numbers of an item (same code for the rows and the pass)."""
    r = {**ROLES_DEFAULTS, **(roles or {})}
    bb = h.get("bbox") or [NAN] * 4
    lat = _f(h.get("lateralM"))
    m = h.get("moving")
    ic = image_course(h, r)
    grp = h.get("group")
    row = [
        _f(h.get("distanceM")),
        _f(h.get("stepsTo")),
        lat,
        abs(lat),
        _f(h.get("bearingDeg")),
        _f(h.get("closingMps")),
        _f(h.get("latVelMps")),
        _f(h.get("crossMps")),
        _f(h.get("areaFrac")),
        bb[2] - bb[0],
        bb[3] - bb[1],
        _f(h.get("contactY")),
        _f(h.get("depthM")),
        float(grp == "static"),
        float(grp == "moving"),
        float(grp == "feature"),
        -1.0 if m is None else float(bool(m)),
        float(h.get("source") == "map"),
        float(bool(h.get("coasting"))),
        float(bool(h.get("ghost"))),
        float(bool(h.get("lanePart"))),
        float(bool(h.get("nearPass"))),
        float(bb[3] >= 0.999),
        ic[0],
        ic[1],
        *world_fields(w),
        _f(ego.get("speedMps")),
        float(bool(ego.get("stationary"))),
        float(age),
    ]
    assert len(row) == N_FEATURES
    return row


def column_stats(x: F32) -> tuple[F32, F32]:
    """Mean and std of each raw column over its non-missing values (std floored at 1e-3)."""
    with np.errstate(all="ignore"), warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)  # an all-missing column
        mu = np.nan_to_num(np.nanmean(x, axis=0), nan=0.0).astype(np.float32)
        sd = np.nan_to_num(np.nanstd(x, axis=0), nan=1.0).astype(np.float32)
    return mu, np.maximum(sd, 1e-3).astype(np.float32)


def model_input(x: F32, mu: F32, sd: F32) -> F32:
    """Raw ``(N, N_FEATURES)`` -> the net's ``(N, N_INPUT)``: standardised (NaN = the mean), clipped, then the missing flags."""
    x = np.asarray(x, dtype=np.float32).reshape(-1, N_FEATURES)
    miss = np.isnan(x)
    z = np.where(miss, mu, x)
    z = np.clip((z - mu) / sd, -CLIP, CLIP)
    return np.concatenate([z, miss.astype(np.float32)], axis=1).astype(np.float32)  # type: ignore[no-any-return]


def rows_matrix(rows: list[list[float]]) -> F32:
    return np.asarray(rows, dtype=np.float32).reshape(-1, N_FEATURES)


assert math.isfinite(CLIP)
