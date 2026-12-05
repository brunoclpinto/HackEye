"""Offline (non-causal) tracks of a recording: the label for identity and for each item's real path (v26.4.6).

Every image observation of point-like items and movers is placed in the reference world frame with the reference pose,
image tracks become segments, segments of one object are linked with hindsight, and each object is smoothed (RTS).
Pure numpy (+ scipy for the static clustering); nothing here is causal and nothing feeds a decision.

Conventions: reference ground frame (x first forward direction, y left, heading counter-clockwise from +x, degrees);
ego ``(fwd, right)`` of a pose ``(xy, a)``: world = xy + cos(a) fwd + sin(a) right, sin(a) fwd - cos(a) right.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import numpy as np
import numpy.typing as npt
from scipy.cluster.hierarchy import fcluster, linkage

if TYPE_CHECKING:
    from collections.abc import Mapping

__all__ = [
    "LABEL_FORMAT",
    "OfflineConfig",
    "Segment",
    "build_segments",
    "build_tracks_ref",
    "ego_of",
    "interp_pose",
    "link_movers",
    "link_statics",
    "place",
    "rts_smooth",
    "select_observations",
]

F64 = npt.NDArray[np.float64]
LABEL_FORMAT = "tracks-ref-v1"

# engine.worldtracks.DEFAULTS skipClasses + extendedClasses (copied: this model imports only engine.core)
SKIP_CLASSES = ("building", "structure bridge", "structure tunnel", "bridge", "tunnel")
EXTENDED_CLASSES = (
    "curb",
    "crosswalk",
    "barrier",
    "barrier fence",
    "barrier guard-rail",
    "barrier wall",
    "divider",
    "nature vegetation",
    "vegetation",
    "terrain",
    "nature terrain",
    "fence",
    "wall",
    "guard-rail",
)


@dataclass(frozen=True)
class OfflineConfig:
    link_static_m: float = 1.0  # static segments of one family closer than this (average linkage) are one object
    link_gap_s: float = 3.0  # mover segments are bridged over at most this gap
    link_mover_m: float = 1.5  # ... when the constant-velocity bridge lands within this
    split_gap_s: float = 3.0  # an image track id seen again after more than this starts a new segment
    min_obs: int = 3  # segments with fewer observations are dropped
    max_range_m: float = 30.0
    range_scale: float = 1.0  # multiplies the Lab range (fwd, right); 1.0 = the Lab's metric depth as it is
    sigma_frac: float = 0.12  # position sigma = max(sigma_frac * range, sigma_min_m)
    sigma_min_m: float = 0.15
    accel_mover: float = 1.0  # white-acceleration sigma (m/s^2) of the mover smoother
    walk_static: float = 0.02  # position random walk (m / sqrt(s)) of the static smoother
    init_speed_sigma: float = 2.0
    end_velocity_s: float = 1.5  # window for the velocity at a segment's ends
    max_speed_mps: float = 12.0
    still_spread_m: float = 0.5  # a mover object whose smoothed positions spread less than this (>= 2 s) is `still`
    sources: tuple[str, ...] = ("image",)
    skip_classes: tuple[str, ...] = SKIP_CLASSES
    extended_classes: tuple[str, ...] = EXTENDED_CLASSES
    extra: dict[str, Any] = field(default_factory=dict)


# ----------------------------------------------------------------------------------------------- geometry


def interp_pose(ref_t: F64, ref_xy: F64, ref_heading_deg: F64, t: F64) -> tuple[F64, F64]:
    """Reference pose at times ``t`` (linear in xy, linear in the unwrapped heading; clamped outside the track)."""
    x = np.interp(t, ref_t, ref_xy[:, 0])
    y = np.interp(t, ref_t, ref_xy[:, 1])
    h = np.degrees(np.interp(t, ref_t, np.unwrap(np.radians(ref_heading_deg))))
    return np.stack([x, y], axis=1), np.asarray(h, dtype=np.float64)


def place(fwd: F64, right: F64, xy: F64, heading_deg: F64) -> F64:
    """World ``(n, 2)`` of ego ``(fwd, right)`` seen from poses ``xy`` ``(n, 2)`` with ``heading_deg`` ``(n,)``."""
    a = np.radians(heading_deg)
    c, s = np.cos(a), np.sin(a)
    return np.stack([xy[:, 0] + c * fwd + s * right, xy[:, 1] + s * fwd - c * right], axis=1)


def ego_of(world: F64, xy: F64, heading_deg: F64) -> tuple[F64, F64]:
    """Inverse of :func:`place`: ``(fwd, right)`` of world points seen from the poses."""
    a = np.radians(heading_deg)
    c, s = np.cos(a), np.sin(a)
    dx, dy = world[:, 0] - xy[:, 0], world[:, 1] - xy[:, 1]
    return c * dx + s * dy, s * dx - c * dy


# ----------------------------------------------------------------------------------------------- observations


@dataclass
class Obs:
    """Selected, placed observations (sorted by frame)."""

    frame: npt.NDArray[np.int64]
    track: npt.NDArray[np.int64]
    cls: npt.NDArray[np.str_]
    family: npt.NDArray[np.str_]
    static: npt.NDArray[np.bool_]
    fwd: F64
    right: F64
    sigma: F64
    world: F64


def select_observations(
    obs: Mapping[str, Any], frame_t: F64, ref_xy: F64, ref_heading_deg: F64, cfg: OfflineConfig
) -> Obs:
    """Filter the ``obs-v1`` hazard rows (image source, tracked, not coasting / ghost / lane part, point-like or mover
    class, finite range <= ``max_range_m``) and place them in the reference frame at their frame's pose.
    ``ref_xy`` / ``ref_heading_deg`` are the reference pose at ``frame_t`` (see :func:`interp_pose`)."""
    frame = np.asarray(obs["hFrame"]).astype(np.int64)
    track = np.asarray(obs["hTrack"]).astype(np.int64)
    cls = np.asarray(obs["hClass"]).astype(str)
    label = np.asarray(obs["hLabel"]).astype(str)
    group = np.asarray(obs["hGroup"]).astype(str)
    moving = np.asarray(obs["hMoving"]).astype(np.int64)
    source = np.asarray(obs["hSource"]).astype(str)
    flags = np.asarray(obs["hFlags"]).astype(np.int64)
    fwd = np.asarray(obs["hDistance"], dtype=np.float64) * cfg.range_scale
    right = np.asarray(obs["hLateral"], dtype=np.float64) * cfg.range_scale
    drop = set(cfg.skip_classes) | set(cfg.extended_classes)
    rng = np.hypot(fwd, right)
    keep = (
        (track >= 0)
        & (flags == 0)
        & np.isin(source, list(cfg.sources))
        & ~np.isin(cls, list(drop))
        & np.isfinite(fwd)
        & np.isfinite(right)
        & (rng <= cfg.max_range_m)
        & (frame >= 0)
        & (frame < len(frame_t))
    )
    idx = np.flatnonzero(keep)
    idx = idx[np.argsort(frame[idx], kind="stable")]
    fr = frame[idx]
    fam = np.where(label[idx] != "", label[idx], cls[idx])
    world = place(fwd[idx], right[idx], ref_xy[fr], ref_heading_deg[fr])
    sigma = np.maximum(cfg.sigma_frac * rng[idx], cfg.sigma_min_m)
    return Obs(
        frame=fr,
        track=track[idx],
        cls=cls[idx],
        family=fam,
        static=(group[idx] == "static") | (moving[idx] == 0),
        fwd=fwd[idx],
        right=right[idx],
        sigma=sigma,
        world=world,
    )


# ----------------------------------------------------------------------------------------------- segments


@dataclass
class Segment:
    track: int
    rows: npt.NDArray[np.int64]  # indices into the Obs arrays
    frames: npt.NDArray[np.int64]
    t: F64
    world: F64
    sigma: F64
    static: bool
    cls: str
    family: str
    pos: F64 = field(default_factory=lambda: np.zeros(2))  # precision-weighted mean position
    start: tuple[F64, F64] = field(default_factory=lambda: (np.zeros(2), np.zeros(2)))  # (position, velocity) at t[0]
    end: tuple[F64, F64] = field(default_factory=lambda: (np.zeros(2), np.zeros(2)))  # ... at t[-1]


def _majority(values: npt.NDArray[np.str_]) -> str:
    u, n = np.unique(values, return_counts=True)
    return str(u[int(np.argmax(n))])


def _end_state(t: F64, world: F64, sigma: F64, at_end: bool, window_s: float, max_speed: float) -> tuple[F64, F64]:
    """Position and velocity at a segment end from a weighted line fit over the last / first ``window_s``."""
    sel = t >= t[-1] - window_s if at_end else t <= t[0] + window_s
    tt, pp, ww = t[sel], world[sel], 1.0 / sigma[sel] ** 2
    t_ref = t[-1] if at_end else t[0]
    if len(tt) < 3 or tt[-1] - tt[0] < 0.3:
        return np.average(pp, axis=0, weights=ww), np.zeros(2)
    x = tt - t_ref
    sw = ww.sum()
    mx = (ww * x).sum() / sw
    sxx = (ww * (x - mx) ** 2).sum()
    v = np.zeros(2) if sxx < 1e-9 else (ww[:, None] * (x - mx)[:, None] * pp).sum(axis=0) / sxx
    sp = float(np.hypot(*v))
    if sp > max_speed:
        v = v * (max_speed / sp)
    pos = np.average(pp, axis=0, weights=ww) - v * mx
    return pos, v


def build_segments(o: Obs, frame_t: F64, cfg: OfflineConfig) -> list[Segment]:
    """One segment per image track id (split where it is unseen for more than ``split_gap_s``)."""
    segs: list[Segment] = []
    order = np.argsort(o.track, kind="stable")  # stable: frame order kept inside a track
    tr = o.track[order]
    bounds = np.flatnonzero(np.diff(tr)) + 1
    for rows in np.split(order, bounds):
        if not len(rows):
            continue
        t = frame_t[o.frame[rows]]
        cut = np.flatnonzero(np.diff(t) > cfg.split_gap_s) + 1
        for part in np.split(np.arange(len(rows)), cut):
            if len(part) < cfg.min_obs:
                continue
            r = rows[part]
            tt, world, sigma = t[part], o.world[r], o.sigma[r]
            seg = Segment(
                track=int(o.track[r[0]]),
                rows=r,
                frames=o.frame[r],
                t=tt,
                world=world,
                sigma=sigma,
                static=float(np.mean(o.static[r])) >= 0.5,
                cls=_majority(o.cls[r]),
                family=_majority(o.family[r]),
            )
            seg.pos = np.average(world, axis=0, weights=1.0 / sigma**2)
            seg.start = _end_state(tt, world, sigma, False, cfg.end_velocity_s, cfg.max_speed_mps)
            seg.end = _end_state(tt, world, sigma, True, cfg.end_velocity_s, cfg.max_speed_mps)
            segs.append(seg)
    return segs


# ----------------------------------------------------------------------------------------------- linking


def link_statics(segs: list[Segment], cfg: OfflineConfig) -> npt.NDArray[np.int64]:
    """Group ids (0..) of ``segs`` (all static): same family, average-linkage distance <= ``link_static_m``."""
    gid = np.full(len(segs), -1, dtype=np.int64)
    nxt = 0
    for fam in sorted({s.family for s in segs}):
        idx = [i for i, s in enumerate(segs) if s.family == fam]
        if len(idx) == 1:
            gid[idx[0]] = nxt
            nxt += 1
            continue
        pts = np.stack([segs[i].pos for i in idx])
        lab = fcluster(linkage(pts, method="average"), t=cfg.link_static_m, criterion="distance")
        for k, i in enumerate(idx):
            gid[i] = nxt + int(lab[k]) - 1
        nxt += int(lab.max())
    inv: npt.NDArray[np.int64] = np.unique(gid, return_inverse=True)[1].astype(np.int64)
    return inv


def link_movers(segs: list[Segment], cfg: OfflineConfig) -> npt.NDArray[np.int64]:
    """Group ids of mover ``segs``: a segment is followed by one that starts within ``link_gap_s`` after it and lies
    within ``link_mover_m`` of the constant-velocity bridge (forward from the end or backward from the start)."""
    n = len(segs)
    start_t = np.array([s.t[0] for s in segs])
    order = np.argsort(start_t, kind="stable")
    cand: list[tuple[float, int, int]] = []
    for a in range(n):
        sa = segs[a]
        lo = np.searchsorted(start_t[order], sa.t[-1] - 1e-9, side="left")
        hi = np.searchsorted(start_t[order], sa.t[-1] + cfg.link_gap_s + 1e-9, side="right")
        for b in order[lo:hi]:
            sb = segs[int(b)]
            if int(b) == a or sb.family != sa.family or sb.t[0] < sa.t[-1] - 1e-9:
                continue
            g = float(sb.t[0] - sa.t[-1])
            fwd_err = float(np.hypot(*(sa.end[0] + sa.end[1] * g - sb.start[0])))
            bwd_err = float(np.hypot(*(sb.start[0] - sb.start[1] * g - sa.end[0])))
            err = min(fwd_err, bwd_err)
            if err <= cfg.link_mover_m:
                cand.append((err, a, int(b)))
    cand.sort()
    succ: dict[int, int] = {}
    pred: dict[int, int] = {}
    for _, a, b in cand:
        if a in succ or b in pred:
            continue
        succ[a], pred[b] = b, a
    gid = np.full(n, -1, dtype=np.int64)
    nxt = 0
    for a in range(n):
        if a in pred:
            continue
        c = a
        while True:
            gid[c] = nxt
            if c not in succ:
                break
            c = succ[c]
        nxt += 1
    return gid


# ----------------------------------------------------------------------------------------------- smoothing


def rts_smooth(
    t: F64,
    z: F64,
    var: F64,
    *,
    static: bool,
    accel: float = 1.0,
    walk: float = 0.02,
    init_speed_sigma: float = 2.0,
) -> tuple[F64, F64, F64]:
    """Rauch-Tung-Striebel smoother of positions ``z`` ``(K, 2)`` (NaN rows = no measurement) at times ``t`` with
    measurement variance ``var`` ``(K,)``. Mover: constant velocity, white acceleration ``accel`` (m/s^2); static: a
    constant position with a ``walk`` m/sqrt(s) random walk and velocity 0. Both axes share the covariance (the
    measurement noise is isotropic). Returns ``(pos (K, 2), vel (K, 2), sigma (K,))``."""
    k = len(t)
    pos = np.zeros((k, 2))
    vel = np.zeros((k, 2))
    sig = np.zeros(k)
    if k == 0:
        return pos, vel, sig
    if static:
        xf = np.zeros((k, 2))
        pf = np.zeros(k)
        xp = np.zeros((k, 2))
        pp = np.zeros(k)
        x = np.array([0.0, 0.0])
        p = 1e6
        for i in range(k):
            dt = 0.0 if i == 0 else float(t[i] - t[i - 1])
            p += walk * walk * dt
            xp[i], pp[i] = x, p
            if not math.isnan(z[i, 0]):
                if p >= 1e5:
                    x = z[i].copy()
                    p = float(var[i])
                else:
                    g = p / (p + var[i])
                    x = x + g * (z[i] - x)
                    p = (1.0 - g) * p
            xf[i], pf[i] = x, p
        xs, ps = xf.copy(), pf.copy()
        for i in range(k - 2, -1, -1):
            c = pf[i] / pp[i + 1]
            xs[i] = xf[i] + c * (xs[i + 1] - xp[i + 1])
            ps[i] = pf[i] + c * c * (ps[i + 1] - pp[i + 1])
        return xs, vel, np.sqrt(np.maximum(ps, 0.0))
    # constant velocity: per axis state (p, v), shared 2 x 2 covariance
    xf2 = np.zeros((k, 2, 2))  # [step, axis, (p, v)]
    pf2 = np.zeros((k, 2, 2))
    xp2 = np.zeros((k, 2, 2))
    pp2 = np.zeros((k, 2, 2))
    fm = np.zeros((k, 2, 2))
    x = np.zeros((2, 2))
    big = 1e6
    p_mat = np.array([[big, 0.0], [0.0, init_speed_sigma**2]])
    first = True
    q2 = accel * accel
    for i in range(k):
        dt = 0.0 if i == 0 else float(t[i] - t[i - 1])
        f = np.array([[1.0, dt], [0.0, 1.0]])
        fm[i] = f
        x = x @ f.T
        q = q2 * np.array([[dt**3 / 3.0, dt**2 / 2.0], [dt**2 / 2.0, dt]])
        p_mat = f @ p_mat @ f.T + q
        xp2[i], pp2[i] = x, p_mat
        if not math.isnan(z[i, 0]):
            if first:
                x = np.array([[z[i, 0], 0.0], [z[i, 1], 0.0]])
                p_mat = np.array([[var[i], 0.0], [0.0, init_speed_sigma**2]])
                first = False
            else:
                s = p_mat[0, 0] + var[i]
                kg = p_mat[:, 0] / s
                innov = z[i] - x[:, 0]
                x = x + innov[:, None] * kg[None, :]
                p_mat = p_mat - np.outer(kg, p_mat[0, :])
        xf2[i], pf2[i] = x, p_mat
    xs2, ps2 = xf2.copy(), pf2.copy()
    for i in range(k - 2, -1, -1):
        c = pf2[i] @ fm[i + 1].T @ np.linalg.inv(pp2[i + 1])
        xs2[i] = xf2[i] + (xs2[i + 1] - xp2[i + 1]) @ c.T
        ps2[i] = pf2[i] + c @ (ps2[i + 1] - pp2[i + 1]) @ c.T
    return xs2[:, :, 0], xs2[:, :, 1], np.sqrt(np.maximum(ps2[:, 0, 0], 0.0))


# ----------------------------------------------------------------------------------------------- the labels


def build_tracks_ref(
    obs: Mapping[str, Any],
    ref_t: F64,
    ref_xy: F64,
    ref_heading_deg: F64,
    cfg: OfflineConfig | None = None,
) -> dict[str, npt.NDArray[Any]]:
    """The ``tracks-ref`` arrays (see ``engine/tracking/README.md``) of one recording from its ``obs-v1`` arrays and its
    reference track (``track.npz``: ``t``, ``xy``, ``headingDeg``)."""
    cfg = cfg or OfflineConfig()
    frame_t = np.asarray(obs["t"], dtype=np.float64)
    xy, head = interp_pose(
        np.asarray(ref_t, dtype=np.float64),
        np.asarray(ref_xy, dtype=np.float64),
        np.asarray(ref_heading_deg, dtype=np.float64),
        frame_t,
    )
    o = select_observations(obs, frame_t, xy, head, cfg)
    segs = build_segments(o, frame_t, cfg)
    n_seg = len(segs)
    stat_idx = [i for i, s in enumerate(segs) if s.static]
    mov_idx = [i for i, s in enumerate(segs) if not s.static]
    group = np.full(n_seg, -1, dtype=np.int64)
    n_groups = 0
    if stat_idx:
        g = link_statics([segs[i] for i in stat_idx], cfg)
        group[stat_idx] = g
        n_groups = int(g.max()) + 1
    if mov_idx:
        g = link_movers([segs[i] for i in mov_idx], cfg)
        group[mov_idx] = g + n_groups
        n_groups += int(g.max()) + 1
    # objects ordered by their first time
    first_t = np.full(n_groups, np.inf)
    for i, s in enumerate(segs):
        first_t[group[i]] = min(first_t[group[i]], s.t[0])
    rank = np.empty(n_groups, dtype=np.int64)
    rank[np.argsort(first_t, kind="stable")] = np.arange(n_groups)
    obj_of_seg = rank[group] if n_seg else group
    n_obj = n_groups

    cols: dict[str, list[Any]] = {
        k: []
        for k in (
            "sObj",
            "sFrame",
            "sX",
            "sY",
            "sVx",
            "sVy",
            "sSigma",
            "sObserved",
            "sFwd",
            "sRight",
            "sVFwd",
            "sVRight",
        )
    }
    obj_cls: list[str] = [""] * n_obj
    obj_fam: list[str] = [""] * n_obj
    obj_group_static = np.zeros(n_obj, dtype=bool)
    obj_still = np.zeros(n_obj, dtype=bool)
    obj_t0 = np.zeros(n_obj)
    obj_t1 = np.zeros(n_obj)
    obj_nseg = np.zeros(n_obj, dtype=np.int32)
    obj_nobs = np.zeros(n_obj, dtype=np.int32)
    obj_speed = np.zeros(n_obj, dtype=np.float32)
    members: list[list[int]] = [[] for _ in range(n_obj)]
    for i in range(n_seg):
        members[int(obj_of_seg[i])].append(i)
    for oi in range(n_obj):
        ms = members[oi]
        rows = np.concatenate([segs[i].rows for i in ms])
        obj_cls[oi] = _majority(o.cls[rows])
        obj_fam[oi] = _majority(o.family[rows])
        is_static = sum(len(segs[i].rows) for i in ms if segs[i].static) * 2 >= len(rows)
        obj_group_static[oi] = is_static
        obj_nseg[oi], obj_nobs[oi] = len(ms), len(rows)
        fr = o.frame[rows]
        f0, f1 = int(fr.min()), int(fr.max())
        steps = np.arange(f0, f1 + 1)
        tt = frame_t[steps]
        z = np.full((len(steps), 2), np.nan)
        var = np.ones(len(steps))
        w = 1.0 / o.sigma[rows] ** 2
        slot = fr - f0
        wsum = np.bincount(slot, weights=w, minlength=len(steps))
        for a in range(2):
            z[:, a] = np.bincount(slot, weights=w * o.world[rows, a], minlength=len(steps))
        seen = wsum > 0
        z[seen] /= wsum[seen, None]
        z[~seen] = np.nan
        var[seen] = 1.0 / wsum[seen]
        pos, vel, sg = rts_smooth(
            tt,
            z,
            var,
            static=is_static,
            accel=cfg.accel_mover,
            walk=cfg.walk_static,
            init_speed_sigma=cfg.init_speed_sigma,
        )
        obj_t0[oi], obj_t1[oi] = tt[0], tt[-1]
        spread = float(np.median(np.hypot(*(pos - np.median(pos, axis=0)).T)))
        obj_still[oi] = (not is_static) and tt[-1] - tt[0] >= 2.0 and spread < cfg.still_spread_m
        obj_speed[oi] = float(np.median(np.hypot(vel[:, 0], vel[:, 1])))
        fwd, right = ego_of(pos, xy[steps], head[steps])
        a = np.radians(head[steps])
        c, s_ = np.cos(a), np.sin(a)
        vf = c * vel[:, 0] + s_ * vel[:, 1]
        vr = s_ * vel[:, 0] - c * vel[:, 1]
        cols["sObj"].append(np.full(len(steps), oi, dtype=np.int32))
        cols["sFrame"].append(steps.astype(np.int32))
        cols["sX"].append(pos[:, 0])
        cols["sY"].append(pos[:, 1])
        cols["sVx"].append(vel[:, 0])
        cols["sVy"].append(vel[:, 1])
        cols["sSigma"].append(sg)
        cols["sObserved"].append(seen)
        cols["sFwd"].append(fwd)
        cols["sRight"].append(right)
        cols["sVFwd"].append(vf)
        cols["sVRight"].append(vr)

    def cat(name: str, dtype: Any) -> npt.NDArray[Any]:
        return np.concatenate(cols[name]).astype(dtype) if cols[name] else np.zeros(0, dtype=dtype)

    out: dict[str, npt.NDArray[Any]] = {
        "format": np.array(LABEL_FORMAT),
        "frameT": frame_t,
        "refPose": np.column_stack([xy, head]),
        "objClass": np.array(obj_cls, dtype="U40"),
        "objFamily": np.array(obj_fam, dtype="U40"),
        "objStatic": obj_group_static | obj_still,
        "objGroupStatic": obj_group_static,
        "objT0": obj_t0,
        "objT1": obj_t1,
        "objNSeg": obj_nseg,
        "objNObs": obj_nobs,
        "objSpeedMedian": obj_speed,
        "sObj": cat("sObj", np.int32),
        "sFrame": cat("sFrame", np.int32),
        "sX": cat("sX", np.float32),
        "sY": cat("sY", np.float32),
        "sVx": cat("sVx", np.float32),
        "sVy": cat("sVy", np.float32),
        "sSigma": cat("sSigma", np.float32),
        "sObserved": cat("sObserved", bool),
        "sFwd": cat("sFwd", np.float32),
        "sRight": cat("sRight", np.float32),
        "sVFwd": cat("sVFwd", np.float32),
        "sVRight": cat("sVRight", np.float32),
        "segTrack": np.array([s.track for s in segs], dtype=np.int32),
        "segObj": obj_of_seg.astype(np.int32),
        "segFrame0": np.array([s.frames[0] for s in segs], dtype=np.int32),
        "segFrame1": np.array([s.frames[-1] for s in segs], dtype=np.int32),
        "segStatic": np.array([s.static for s in segs], dtype=bool),
        "segClass": np.array([s.cls for s in segs], dtype="U40"),
        "segFamily": np.array([s.family for s in segs], dtype="U40"),
        "segN": np.array([len(s.rows) for s in segs], dtype=np.int32),
    }
    return out
