"""Learned head of the world tracks (v26.4.6): the association MLP and the path predictor, numpy inference only.

The weights file (``Tracks-HackEye26.4.6.pt`` in HackEye-Models ``models/``) is a numpy ``.npz`` archive (pickle-free, ``allow_pickle=False``) kept
under the ``.pt`` name of the plan: ``learned/tracking/train.py`` of HackEye-Models writes it, this module reads it. Imports only numpy and the
stdlib (``engine/BOUNDARIES.toml``): the networks are tiny MLPs run as plain matrix products.

* **Association** (``assoc_*``): a score ``p`` in (0, 1) for a (world track, new image observation) pair of one family.
  ``pair_features`` builds the ``ASSOC_DIM`` numbers; the cost used for the one-to-one assignment is ``-log p`` and a pair
  below ``assocMinP`` is not a candidate.
* **Prediction** (``pred_*``): per track, the displacement of the item itself at 1 / 2 / 3 s (``HORIZONS_S``) in the ego frame
  of now, as the constant-velocity displacement plus a learned residual, and a log-variance per horizon. Inputs
  (``track_features``): the last 2 s of its causal positions in the ego frame, its velocity, the ego speed and turn rate,
  the family and a 32 x 32 patch (0.25 m) of the online map's kinds around it, pooled to 8 x 8 x 2.
* **Map kinds** (``kind_grid``): the online world map as an 80 x 80 grid at 0.25 m in the ego frame (forward 0 .. 20 m, right
  -10 .. +10 m), 0 unknown / ignored / mover, 1 surface, 2 object. ``learned/tracking/kinds.py`` stores the same grid for the
  training frames.
"""

# ruff: noqa: E501
from __future__ import annotations

import json
import math
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np
import numpy.typing as npt

if TYPE_CHECKING:
    from collections.abc import Sequence

F32 = npt.NDArray[np.float32]
F64 = npt.NDArray[np.float64]
U8 = npt.NDArray[np.uint8]

__all__ = [
    "ASSOC_DIM",
    "FAMILIES",
    "GRID_CELL_M",
    "GRID_N",
    "HORIZONS_S",
    "LAGS_S",
    "PRED_DIM",
    "LearnedHead",
    "compete_features",
    "family_index",
    "kind_grid",
    "load_head",
    "pair_features",
    "patch_batch",
    "patch_features",
    "path_metrics",
    "track_features",
    "write_weights",
]

GRID_N = 80
GRID_CELL_M = 0.25
GRID_FWD_M = 20.0
GRID_HALF_M = 10.0
PATCH_N = 32
POOL = 4
HORIZONS_S: tuple[float, ...] = (1.0, 2.0, 3.0)
LAGS_S: tuple[float, ...] = (0.5, 1.0, 1.5, 2.0)
HIST_S = 2.2  # history kept per track (the longest lag plus a frame)
FAMILIES: tuple[str, ...] = ("person", "cyclist", "vehicle", "pole", "sign", "obstacle", "other")
_FAMILY_OF = {
    "person": 0,
    "pedestrian": 0,
    "cyclist": 1,
    "rider": 1,
    "vehicle": 2,
    "pole": 3,
    "sign": 4,
    "traffic sign": 4,
    "traffic light": 4,
    "pedestrian light": 4,
    "obstacle": 5,
}
ASSOC_DIM = 21 + len(FAMILIES) + 6
PRED_DIM = 3 * len(LAGS_S) + 14 + len(FAMILIES) + 2 * (PATCH_N // POOL) ** 2


def family_index(family: str) -> int:
    return _FAMILY_OF.get(family, len(FAMILIES) - 1)


def _onehot(family: str) -> list[float]:
    out = [0.0] * len(FAMILIES)
    out[family_index(family)] = 1.0
    return out


# ------------------------------------------------------------------------------------------------ map kinds
@lru_cache(maxsize=8)
def _grid_index(
    cell: float, origin: tuple[int, int]
) -> tuple[npt.NDArray[np.intp], npt.NDArray[np.intp], npt.NDArray[np.bool_]]:
    fwd = GRID_FWD_M - (np.arange(GRID_N) + 0.5) * GRID_CELL_M
    right = -GRID_HALF_M + (np.arange(GRID_N) + 0.5) * GRID_CELL_M
    return (
        origin[1] - np.rint(fwd / cell).astype(np.intp),
        origin[0] + np.rint(right / cell).astype(np.intp),
        fwd > 0,
    )


def kind_grid(kind: U8, cell: float, origin: tuple[int, int]) -> U8:
    """The ego snapshot ``kind`` ``(H, W)`` of an online map frame (0 unknown / ignored, 1 surface, 2 object, 3 mover; user at
    ``origin = (col, row)``, ``cell`` m) -> the ``(80, 80)`` grid at 0.25 m. Movers and everything else count as unknown."""
    rows, cols, _ = _grid_index(float(cell), (int(origin[0]), int(origin[1])))
    h, w = kind.shape
    rr = np.clip(rows, 0, h - 1)
    cc = np.clip(cols, 0, w - 1)
    out = np.asarray(kind)[np.ix_(rr, cc)].astype(np.uint8)
    inside = ((rows >= 0) & (rows < h))[:, None] & ((cols >= 0) & (cols < w))[None, :]
    out = np.where(inside & (out <= 2), out, 0).astype(np.uint8)
    return out


def patch_batch(grid: U8 | None, fwd: F64, right: F64) -> F32:
    """The 32 x 32 windows of ``grid`` around each (fwd, right) (unknown outside the grid), pooled by 4: ``(N, 2 * 8 * 8)``
    fractions of surface cells then object cells (integral images: one pass over the grid, a few lookups per track)."""
    n_pool = PATCH_N // POOL
    n = len(fwd)
    out = np.zeros((n, 2, n_pool, n_pool), dtype=np.float32)
    if grid is None or n == 0:
        return out.reshape(n, -1)
    pad = PATCH_N + 1
    ci = np.clip(np.floor((GRID_FWD_M - fwd) / GRID_CELL_M), -PATCH_N // 2 - 1, GRID_N + PATCH_N // 2).astype(np.intp)
    cj = np.clip(np.floor((right + GRID_HALF_M) / GRID_CELL_M), -PATCH_N // 2 - 1, GRID_N + PATCH_N // 2).astype(
        np.intp
    )
    r0 = ci - PATCH_N // 2 + pad  # window corner in the padded grid
    c0 = cj - PATCH_N // 2 + pad
    steps = np.arange(n_pool + 1) * POOL
    rows = (r0[:, None] + steps[None, :])[:, :, None]  # (N, 9, 1)
    cols = (c0[:, None] + steps[None, :])[:, None, :]  # (N, 1, 9)
    padded = np.pad(np.asarray(grid), pad)
    for k, kind in enumerate((1, 2)):
        integ = np.zeros((padded.shape[0] + 1, padded.shape[1] + 1), dtype=np.int32)
        integ[1:, 1:] = (padded == kind).cumsum(axis=0).cumsum(axis=1)
        tot = integ[rows, cols]  # (N, 9, 9)
        cell = tot[:, 1:, 1:] - tot[:, :-1, 1:] - tot[:, 1:, :-1] + tot[:, :-1, :-1]
        out[:, k] = cell / float(POOL * POOL)
    return out.reshape(n, -1)


def patch_features(grid: U8 | None, fwd: float, right: float) -> F32:
    """``patch_batch`` of one position: ``(2 * 8 * 8,)``."""
    out: F32 = patch_batch(grid, np.array([fwd]), np.array([right]))[0]
    return out


# ------------------------------------------------------------------------------------------------ features
def pair_features(
    *,
    d_ego: tuple[float, float],
    s_ego: tuple[float, float],
    maha: float,
    gap_s: float,
    class_match: bool,
    tr_static: bool,
    m_static: bool,
    bbox_ratio: float | None,
    tr_age_s: float,
    tr_seen_s: float,
    tr_speed: float,
    tr_speed_sigma: float,
    promoted: bool,
    depth: bool,
    m_range: float,
    tr_sigma: float,
    dead: bool,
    ego_speed: float,
    dist_last: float,
    family: str,
) -> list[float]:
    """The ``ASSOC_DIM`` numbers of a (track, observation) pair. ``d_ego`` is the observation minus the track's predicted
    position in the ego frame, ``s_ego`` the sigmas (sqrt of the innovation covariance diagonal) there."""
    z0 = max(-10.0, min(10.0, d_ego[0] / max(s_ego[0], 1e-3)))
    z1 = max(-10.0, min(10.0, d_ego[1] / max(s_ego[1], 1e-3)))
    ratio = 0.0 if bbox_ratio is None or bbox_ratio <= 0 else max(-2.0, min(2.0, math.log(bbox_ratio)))
    return [
        z0,
        z1,
        math.log1p(min(maha, 1e4)),
        math.log1p(math.hypot(d_ego[0], d_ego[1])),
        math.log1p(max(gap_s, 0.0)),
        float(class_match),
        float(tr_static),
        float(m_static),
        ratio,
        math.log1p(max(tr_age_s, 0.0)),
        math.log1p(max(tr_seen_s, 0.0)),
        min(tr_speed, 5.0),
        min(tr_speed_sigma, 3.0),
        float(promoted),
        float(depth),
        math.log1p(max(m_range, 0.0)),
        math.log1p(max(tr_sigma, 0.0)),
        float(dead),
        min(ego_speed, 3.0),
        math.log1p(max(dist_last, 0.0)),
        min(dist_last / max(gap_s, 0.05), 20.0) / 5.0,
        *_onehot(family),
    ]


def compete_features(d2: float, same_obs: list[float], same_track: list[float]) -> list[float]:
    """The 6 competition numbers of a pair, appended after ``pair_features``: ``d2`` against the other candidates of the same
    observation (``same_obs``: the d2 of all its pairs, itself included) and of the same track (``same_track``): the rank, the
    count and the margin to the best alternative (+10 when there is none)."""

    def margin(ds: list[float]) -> float:
        rest = list(ds)
        if d2 in rest:
            rest.remove(d2)
        return 5.0 if not rest else max(-10.0, min(10.0, min(rest) - d2)) / 2.0

    return [
        float(min(sum(1 for d in same_obs if d < d2), 5)),
        float(min(sum(1 for d in same_track if d < d2), 5)),
        math.log1p(len(same_obs)),
        math.log1p(len(same_track)),
        margin(same_obs),
        margin(same_track),
    ]


def _clip(v: float, lim: float) -> float:
    return max(-lim, min(lim, v))


def track_features(
    *,
    lag_disp: F64,
    lag_ok: npt.NDArray[np.bool_],
    pos: F64,
    vel_ego: F64,
    sigma: F64,
    vel_sigma: F64,
    static: F64,
    promoted: F64,
    ego_speed: float,
    ego_turn_dps: float,
    seen_s: F64,
    unseen_s: F64,
    seen_now: F64,
    family: npt.NDArray[np.intp],
    patch: F32,
) -> tuple[F32, F32]:
    """``(features (N, PRED_DIM), baseline (N, 6))`` of N tracks. ``lag_disp[n, k]`` = (fwd, right) of the vector from the track's
    position ``LAGS_S[k]`` s ago to now, in the ego frame of now, ``lag_ok`` whether the history reaches back that far;
    ``pos`` its position and ``vel_ego`` its world velocity in that frame; ``static`` / ``promoted`` / ``seen_now`` 0 or 1;
    ``family`` indices of ``FAMILIES``. The baseline is the constant-velocity displacement at ``HORIZONS_S`` (fwd, right each)."""
    n = len(sigma)
    lag = np.clip(lag_disp, -10.0, 10.0).reshape(n, -1) / 5.0
    fam = np.zeros((n, len(FAMILIES)))
    fam[np.arange(n), family] = 1.0
    cols = [
        np.clip(pos, -30.0, 30.0) / 10.0,
        np.clip(vel_ego, -8.0, 8.0),
        np.minimum(np.hypot(vel_ego[:, 0], vel_ego[:, 1]), 8.0)[:, None],
        np.minimum(sigma, 3.0)[:, None],
        np.minimum(vel_sigma, 3.0)[:, None],
        static[:, None],
        promoted[:, None],
        np.full((n, 1), min(ego_speed, 3.0)),
        np.full((n, 1), _clip(ego_turn_dps, 90.0) / 30.0),
        np.log1p(np.maximum(seen_s, 0.0))[:, None],
        np.log1p(np.maximum(unseen_s, 0.0))[:, None],
        seen_now[:, None],
    ]
    x = np.concatenate([lag, lag_ok.astype(np.float64), *cols, fam], axis=1)
    base = np.concatenate([vel_ego * h for h in HORIZONS_S], axis=1)
    return np.concatenate([x, patch], axis=1).astype(np.float32), base.astype(np.float32)


# ------------------------------------------------------------------------------------------------ networks
class _Mlp:
    def __init__(self, z: Any, prefix: str) -> None:
        n = int(z[f"{prefix}_n"])
        self.w = [np.asarray(z[f"{prefix}_w{i}"], dtype=np.float32) for i in range(n)]
        self.b = [np.asarray(z[f"{prefix}_b{i}"], dtype=np.float32) for i in range(n)]
        self.mu = np.asarray(z[f"{prefix}_mu"], dtype=np.float32)
        self.sd = np.asarray(z[f"{prefix}_sd"], dtype=np.float32)

    def __call__(self, x: F32) -> F32:
        h = (x - self.mu) / self.sd
        for i, (w, b) in enumerate(zip(self.w, self.b, strict=True)):
            h = h @ w + b
            if i < len(self.w) - 1:
                h = np.maximum(h, 0.0)
        return h.astype(np.float32)


class LearnedHead:
    """The two MLPs of a weights file. ``assoc_min_p`` (probability) and ``pre_gate`` (loose chi-square gate of the candidate pairs)
    are the values chosen on the validation split."""

    def __init__(self, z: Any, name: str) -> None:
        self.name = name
        self.meta: dict[str, Any] = json.loads(str(z["meta"]))
        if int(self.meta["assocDim"]) != ASSOC_DIM or int(self.meta["predDim"]) != PRED_DIM:
            raise ValueError(
                f"{name}: feature layout {self.meta['assocDim']}/{self.meta['predDim']} != {ASSOC_DIM}/{PRED_DIM}"
            )
        self.assoc = _Mlp(z, "assoc")
        self.pred = _Mlp(z, "pred")
        self.assoc_min_p = float(self.meta.get("assocMinP", 0.5))
        self.pre_gate = float(self.meta.get("assocPreGateChi2", 40.0))

    def assoc_prob(self, x: F32) -> F64:
        """``x`` ``(N, ASSOC_DIM)`` -> probabilities ``(N,)``."""
        if len(x) == 0:
            return np.zeros(0)
        z = self.assoc(x)[:, 0].astype(np.float64)
        return 1.0 / (1.0 + np.exp(-np.clip(z, -30.0, 30.0)))

    def predict(self, x: F32, base: F32) -> tuple[F64, F64]:
        """``x`` ``(N, PRED_DIM)``, ``base`` ``(N, 6)`` -> displacements ``(N, 3, 2)`` (fwd, right at 1 / 2 / 3 s, ego frame of now)
        and sigmas ``(N, 3)`` (m)."""
        if len(x) == 0:
            return np.zeros((0, 3, 2)), np.zeros((0, 3))
        o = self.pred(x).astype(np.float64)
        disp = (base.astype(np.float64) + o[:, :6]).reshape(-1, 3, 2)
        sigma = np.exp(0.5 * np.clip(o[:, 6:9], -8.0, 6.0))
        return disp, sigma


def load_head(path: str | Path) -> LearnedHead:
    """Read a weights file (an ``.npz`` archive; raises when missing or malformed)."""
    p = Path(path)
    with np.load(p, allow_pickle=False) as z:
        return LearnedHead(z, p.name)


def write_weights(
    path: str | Path,
    assoc: tuple[Sequence[npt.NDArray[Any]], Sequence[npt.NDArray[Any]], npt.NDArray[Any], npt.NDArray[Any]],
    pred: tuple[Sequence[npt.NDArray[Any]], Sequence[npt.NDArray[Any]], npt.NDArray[Any], npt.NDArray[Any]],
    meta: dict[str, Any],
) -> None:
    """Write a weights file. ``assoc`` / ``pred`` = (weight matrices, bias vectors, input mean, input std) of each MLP (ReLU between
    layers, linear output: 1 logit for the association, 9 numbers for the predictor: 6 residuals + 3 log-variances). The feature
    layout is stamped into ``meta``."""
    arrs: dict[str, Any] = {}
    for prefix, (ws, bs, mu, sd) in (("assoc", assoc), ("pred", pred)):
        arrs[f"{prefix}_n"] = np.array(len(ws))
        for i, (w, b) in enumerate(zip(ws, bs, strict=True)):
            arrs[f"{prefix}_w{i}"] = np.asarray(w, dtype=np.float32)
            arrs[f"{prefix}_b{i}"] = np.asarray(b, dtype=np.float32)
        arrs[f"{prefix}_mu"] = np.asarray(mu, dtype=np.float32)
        arrs[f"{prefix}_sd"] = np.asarray(sd, dtype=np.float32)
    arrs["meta"] = np.array(json.dumps({**meta, "assocDim": ASSOC_DIM, "predDim": PRED_DIM}, sort_keys=True))
    with Path(path).open("wb") as fh:  # a file object: numpy does not append ".npz" to the name
        np.savez(fh, **arrs)


# ------------------------------------------------------------------------------------------------ the path of a prediction
def path_metrics(
    fwd: float,
    right: float,
    disp: F64,
    ego_speed: float,
    half: float,
    item_r: float,
    horizon_s: float,
    interval: Any,
) -> tuple[float, float, bool, float | None]:
    """``(cpaM, cpaS, onCourse, ttcS)`` of an item at (fwd, right) that moves by ``disp`` ``(3, 2)`` after 1 / 2 / 3 s (piecewise
    linear, the last segment continued to ``horizon_s``) while the user walks straight ahead at ``ego_speed``. The same
    definitions as the constant-velocity fields: the closest approach inside the horizon and the first time the item is inside the
    item-radius x lane box."""
    knots = [0.0, *HORIZONS_S]
    pts = [(0.0, 0.0), *((float(d[0]), float(d[1])) for d in disp)]
    if horizon_s > knots[-1]:
        dt = knots[-1] - knots[-2]
        vx, vy = (pts[-1][0] - pts[-2][0]) / dt, (pts[-1][1] - pts[-2][1]) / dt
        extra = horizon_s - knots[-1]
        knots.append(horizon_s)
        pts.append((pts[-1][0] + vx * extra, pts[-1][1] + vy * extra))
    rel = [(fwd + p[0] - ego_speed * s, right + p[1]) for s, p in zip(knots, pts, strict=True)]
    best_d, best_s = math.hypot(*rel[0]), 0.0
    ttc: float | None = None
    for k in range(len(knots) - 1):
        s0, s1 = knots[k], knots[k + 1]
        if s1 > horizon_s + 1e-9:
            break
        a, b = rel[k], rel[k + 1]
        vf, vr = (b[0] - a[0]) / (s1 - s0), (b[1] - a[1]) / (s1 - s0)
        vv = vf * vf + vr * vr
        u = 0.0 if vv < 1e-12 else min(max(-(a[0] * vf + a[1] * vr) / vv, 0.0), s1 - s0)
        d = math.hypot(a[0] + vf * u, a[1] + vr * u)
        if d < best_d - 1e-9:
            best_d, best_s = d, s0 + u
        if ttc is None:
            iv = interval(s0, s1, a[0] - vf * s0, vf, -item_r, item_r)
            if iv is not None:
                iv2 = interval(iv[0], iv[1], a[1] - vr * s0, vr, -half, half)
                if iv2 is not None:
                    ttc = iv2[0]
    on = best_d <= half and best_s > 0
    return best_d, best_s, bool(on), (ttc if on else None)
