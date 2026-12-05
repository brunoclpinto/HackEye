"""Scores of the online pipeline against the reference: map per distance band, relative pose error, depth per band."""

from __future__ import annotations

from itertools import pairwise
from typing import TYPE_CHECKING, Any

import numpy as np
import numpy.typing as npt

if TYPE_CHECKING:
    from collections.abc import Sequence

__all__ = ["BANDS_M", "depth_band_abs_rel", "map_band_scores", "relative_pose_errors", "wrap_deg"]

BANDS_M: tuple[float, ...] = (0.0, 5.0, 10.0, 15.0, 20.0)
_UNKNOWN, _SURFACE, _OBJECT = 255, 1, 2
F64 = npt.NDArray[np.float64]


def wrap_deg(a: npt.ArrayLike) -> F64:
    """Angles in degrees wrapped to [-180, 180)."""
    out: F64 = (np.asarray(a, dtype=np.float64) + 180.0) % 360.0 - 180.0
    return out


def _ratio(num: int, den: int) -> float | None:
    return None if den == 0 else float(num) / float(den)


def map_band_scores(
    lab_kind: npt.ArrayLike, ref_kind: npt.ArrayLike, ahead_m: npt.ArrayLike, bands: Sequence[float] = BANDS_M
) -> list[dict[str, Any]]:
    """Per half-open distance band ``[lo, hi)`` (by ``ahead_m``, broadcast against the grids): the Lab snapshot's kinds
    against the reference's, over the cells known (not 255) in both. Keys: ``bandM``, ``cells``, ``objectPrecision``,
    ``objectRecall``, ``objectIoU``, ``surfaceAgreement`` (both surface / reference surface) and ``labUnknownShare``
    (Lab unknown / reference known, over the cells the reference knows). Undefined ratios are None."""
    lab = np.asarray(lab_kind)
    ref = np.asarray(ref_kind)
    ahead = np.broadcast_to(np.asarray(ahead_m, dtype=np.float64), lab.shape)
    out: list[dict[str, Any]] = []
    for lo, hi in pairwise(bands):
        in_band = (ahead >= lo) & (ahead < hi)
        ref_known = in_band & (ref != _UNKNOWN)
        both = ref_known & (lab != _UNKNOWN)
        lab_obj, ref_obj = both & (lab == _OBJECT), both & (ref == _OBJECT)
        inter = int(np.count_nonzero(lab_obj & ref_obj))
        union = int(np.count_nonzero(lab_obj | ref_obj))
        ref_surf = both & (ref == _SURFACE)
        out.append(
            {
                "bandM": [lo, hi],
                "cells": int(np.count_nonzero(both)),
                "objectPrecision": _ratio(inter, int(np.count_nonzero(lab_obj))),
                "objectRecall": _ratio(inter, int(np.count_nonzero(ref_obj))),
                "objectIoU": _ratio(inter, union),
                "surfaceAgreement": _ratio(int(np.count_nonzero(ref_surf & (lab == _SURFACE))), int(ref_surf.sum())),
                "labUnknownShare": _ratio(int(np.count_nonzero(ref_known & (lab == _UNKNOWN))), int(ref_known.sum())),
            }
        )
    return out


def _median(values: Sequence[float | None]) -> float | None:
    got = [v for v in values if v is not None]
    return float(np.median(got)) if got else None


def relative_pose_errors(
    t: npt.ArrayLike,
    ref_xy: npt.ArrayLike,
    ref_heading_deg: npt.ArrayLike,
    lab_xy: npt.ArrayLike,
    lab_heading_deg: npt.ArrayLike,
    segment_s: float = 10.0,
    step_s: float = 5.0,
) -> dict[str, Any]:
    """Relative pose error of the Lab path against the reference on ``segment_s`` segments that start at the samples
    whose ``t`` is a multiple of ``step_s`` and need a sample at ``t + segment_s``. Each pose pair is expressed in its
    own segment-start frame, so the two paths need no common frame. Per segment: ``transErrM`` = |d_lab - d_ref|,
    ``headingErrDeg`` = |wrap(dheading_lab - dheading_ref)|, ``speedRatios`` = Lab / reference path length (None when
    the reference did not move). Keys ``segments``, ``transM`` / ``headingDeg`` / ``speedRatio`` (medians, None without
    segment) and the three per-segment lists."""
    ts = np.asarray(t, dtype=np.float64)
    rxy = np.asarray(ref_xy, dtype=np.float64).reshape(-1, 2)
    lxy = np.asarray(lab_xy, dtype=np.float64).reshape(-1, 2)
    rh = np.asarray(ref_heading_deg, dtype=np.float64)
    lh = np.asarray(lab_heading_deg, dtype=np.float64)
    trans: list[float] = []
    head: list[float] = []
    speed: list[float | None] = []

    def local(xy: F64, h: F64, i0: int, i1: int) -> F64:
        a = np.radians(h[i0])
        rot = np.array([[np.cos(a), np.sin(a)], [-np.sin(a), np.cos(a)]])  # world -> start frame
        d: F64 = rot @ (xy[i1] - xy[i0])
        return d

    for i0 in range(len(ts)):
        q = ts[i0] / step_s
        if abs(q - round(q)) * step_s > 1e-6:
            continue
        j = int(np.searchsorted(ts, ts[i0] + segment_s - 1e-6))
        if j >= len(ts) or abs(ts[j] - (ts[i0] + segment_s)) > 1e-6:
            continue
        trans.append(float(np.linalg.norm(local(lxy, lh, i0, j) - local(rxy, rh, i0, j))))
        head.append(float(abs(wrap_deg((lh[j] - lh[i0]) - (rh[j] - rh[i0])))))
        len_ref = float(np.linalg.norm(np.diff(rxy[i0 : j + 1], axis=0), axis=1).sum())
        len_lab = float(np.linalg.norm(np.diff(lxy[i0 : j + 1], axis=0), axis=1).sum())
        speed.append(len_lab / len_ref if len_ref > 1e-9 else None)
    return {
        "segments": len(trans),
        "transM": _median(trans),
        "headingDeg": _median(head),
        "speedRatio": _median(speed),
        "transErrM": trans,
        "headingErrDeg": head,
        "speedRatios": speed,
    }


def depth_band_abs_rel(
    ref_range: npt.ArrayLike, depth: npt.ArrayLike, bands: Sequence[float] = BANDS_M
) -> list[dict[str, Any]]:
    """Abs-rel error ``|depth - ref| / ref`` of the Lab depth against the reference range, over the finite cells with
    ``ref > 0``, per half-open band of the reference range: ``bandM``, ``count``, ``median``, ``p90`` (None without
    cells)."""
    ref = np.asarray(ref_range, dtype=np.float64)
    est = np.asarray(depth, dtype=np.float64)
    ok = np.isfinite(ref) & np.isfinite(est) & (ref > 0.0)
    rel = np.abs(est - ref) / np.where(ref > 0.0, ref, 1.0)
    out: list[dict[str, Any]] = []
    for lo, hi in pairwise(bands):
        vals = rel[ok & (ref >= lo) & (ref < hi)]
        out.append(
            {
                "bandM": [lo, hi],
                "count": int(vals.size),
                "median": float(np.median(vals)) if vals.size else None,
                "p90": float(np.percentile(vals, 90)) if vals.size else None,
            }
        )
    return out
