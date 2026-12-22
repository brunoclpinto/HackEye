"""LiDAR as the near-range truth (v26.5.2): the per-frame scale anchor of the mono depth, the near fusion, the
ground-plane
camera height / tilt, and the static-object depth factor of a mobile rig.

The engine never reads files: the caller hands each frame's LiDAR depth (metres, planar z, NaN = no measurement,
resampled onto the depth map's grid by the Lab) or None. LiDAR is optional (v26.5.0 rule 2): nothing here is required.

* Scale anchor: ``scale = median(LiDAR / mono)`` over the pixels with LiDAR in ``[minM, maxM]`` (0.5-5 m) that the
  segmentation calls static (surface or object class kinds); gated by ``minPixels`` (else the last scale is held for
  ``holdSeconds``, then there is none), smoothed in log space (``emaSeconds``).
* Fusion: LiDAR where valid up to ``nearM``, linear blend to the scaled mono over the next ``blendM`` metres.
* Ground plane: RANSAC + least squares over the LiDAR points of the walking region; camera height (distance of the
  camera from the plane) and pitch (+ = looking up, like the gravity pitch); a median over ``heightWindowSeconds``.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any

import numpy as np
import numpy.typing as npt

if TYPE_CHECKING:
    from engine.core.lens import Lens

__all__ = ["LidarDepth", "blend_weight", "fuse_metres", "object_correct"]

Arr = npt.NDArray[Any]

DEFAULTS: dict[str, Any] = {
    "mode": "auto",
    "nearM": 5.0,
    "blendM": 1.0,
    "minM": 0.5,
    "maxM": 5.0,
    "minPixels": 300,
    "emaSeconds": 0.5,
    "holdSeconds": 3.0,
    "holdOut": 0,
    "itemMaxM": 5.5,  # v26.5.5: an item reads the LiDAR depth under its lowest rows up to this range (0 = off)
    "itemMinCells": 3,
    "itemMinShare": 0.25,
    "itemThinCols": 8,  # a mask this many depth columns wide or less reads the near edge (percentile) of its LiDAR
    "itemThinPercentile": 5.0,
    "height": {
        "minPoints": 200,
        "iterations": 100,
        "inlierM": 0.04,
        "minInlierFraction": 0.5,
        "maxNormalDeg": 35.0,
        "maxM": 8.0,
        "windowSeconds": 10.0,
        "minFits": 5,
    },
}


def blend_weight(lid: Arr, near_m: float, blend_m: float) -> Arr:
    """Weight of the LiDAR depth in the fused depth: 1 up to ``near_m - blend_m``, linear to 0 at ``near_m``, 0
    beyond or
    where there is no LiDAR."""
    with np.errstate(invalid="ignore"):
        w = np.clip((near_m - lid) / max(blend_m, 1e-6), 0.0, 1.0)
    return np.where(np.isfinite(lid) & (lid > 0), w, 0.0)


def fuse_metres(mono_m: Arr, lid: Arr, near_m: float, blend_m: float) -> Arr:
    """The depth used (metres): ``w * LiDAR + (1 - w) * mono`` with ``blend_weight``; mono where the weight is 0."""
    w = blend_weight(lid, near_m, blend_m)
    lid0 = np.where(w > 0, lid, 0.0)
    return np.where(w >= 1.0, lid0, np.where(w > 0, w * lid0 + (1.0 - w) * mono_m, mono_m))


def object_correct(dmap: Arr, grid: Arr, object_lut: Arr, factor: float) -> Arr:
    """The mono map (raw units) with the pixels of static-object classes (``object_lut``) times ``factor``: a metric
    mono depth (tuned on DA2's; 1.0 for ``hkm``), scaled on the ground plane, reads walls, poles and parked cars
    too far (v26.5.2: LiDAR ratio about 0.7-0.8)."""
    dh, dw = dmap.shape
    gh, gw = grid.shape
    ri = np.minimum(gh - 1, ((np.arange(dh) + 0.5) / dh * gh).astype(int))
    ci = np.minimum(gw - 1, ((np.arange(dw) + 0.5) / dw * gw).astype(int))
    obj = object_lut[np.minimum(grid[ri][:, ci], len(object_lut) - 1)]
    return np.where(obj, dmap * factor, dmap).astype(dmap.dtype)


class LidarDepth:
    """Per-run LiDAR state: ``frame`` per keyframe, then ``scale`` / ``height_m`` / ``info`` / ``fuse_raw``."""

    def __init__(
        self,
        cfg: dict[str, Any],
        lens: Lens,
        dh: int,
        dw: int,
        gh: int,
        gw: int,
        static_lut: Arr,
    ) -> None:
        c = {**DEFAULTS, **cfg, "height": {**DEFAULTS["height"], **(cfg.get("height") or {})}}
        self.cfg = c
        self.near_m = float(c["nearM"])
        self.blend_m = float(c["blendM"])
        self.min_m, self.max_m = float(c["minM"]), float(c["maxM"])
        self.min_px = int(c["minPixels"])
        self.tau_s = float(c["emaSeconds"])
        self.hold_s = float(c["holdSeconds"])
        self.item_max_m = float(c["itemMaxM"])
        self.pref_min = (
            int(c["itemMinCells"]),
            float(c["itemMinShare"]),
            int(c["itemThinCols"]),
            float(c["itemThinPercentile"]),
        )
        self.pref: Arr | None = None  # the frame's ``prefer_raw`` (set by the caller each frame)
        self.static_lut = static_lut
        self.dh, self.dw, self.gh, self.gw = dh, dw, gh, gw
        self.ri = np.minimum(gh - 1, ((np.arange(dh) + 0.5) / dh * gh).astype(int))
        self.ci = np.minimum(gw - 1, ((np.arange(dw) + 0.5) / dw * gw).astype(int))
        # the rays of the depth pixels (pinhole, normalised): the lens is the grid's, the depth grid spans the same view
        col, row = np.meshgrid((np.arange(dw) + 0.5) / dw * lens.w, (np.arange(dh) + 0.5) / dh * lens.h)
        xn, yn = lens.ray(col, row)
        self.xn, self.yn = np.asarray(xn, float), np.asarray(yn, float)
        self.log_s: float | None = None
        self.seen_t = -math.inf
        self.last_fit_t = -math.inf
        self.fits: list[tuple[float, float, float]] = []  # (t, height m, pitch deg up)
        self.last_fit: tuple[float, float, float] | None = None
        self._rng = np.random.RandomState(7)

    # -- scale -------------------------------------------------------------------------------------------------------
    @property
    def scale(self) -> float | None:
        return None if self.log_s is None else math.exp(self.log_s)

    def _sample(self, mono: Arr, lid: Arr, grid: Arr) -> tuple[float | None, int]:
        cls = grid[self.ri][:, self.ci]
        ok = (
            np.isfinite(lid)
            & (lid >= self.min_m)
            & (lid <= self.max_m)
            & np.isfinite(mono)
            & (mono > 0)
            & self.static_lut[np.minimum(cls, len(self.static_lut) - 1)]
        )
        n = int(ok.sum())
        if n < self.min_px:
            return None, n
        return float(np.median(lid[ok] / mono[ok])), n

    def update_scale(self, t: float, dt: float, mono: Arr, lid: Arr | None, grid: Arr) -> int:
        """Fold the frame's ratio into the smoothed scale; returns the number of valid pixels (0 without LiDAR)."""
        n = 0
        raw = None
        if lid is not None:
            raw, n = self._sample(mono, lid, grid)
        if raw is not None and math.isfinite(raw) and raw > 0:
            x = math.log(raw)
            if self.log_s is None or t - self.seen_t > self.hold_s or self.tau_s <= 0:
                self.log_s = x
            else:
                self.log_s += (1.0 - math.exp(-max(dt, 0.0) / self.tau_s)) * (x - self.log_s)
            self.seen_t = t
        elif self.log_s is not None and t - self.seen_t > self.hold_s:
            self.log_s = None
        return n

    def prefer_raw(self, lid: Arr | None) -> Arr | None:
        """v26.5.5: the LiDAR depth in raw units (``lid / scale``) where measured within ``itemMaxM``, else NaN; None
        without LiDAR / scale / the option. ``item_depth_m`` reads it before the fused map (the fusion blends the 4-5 m
        zone back to the object-shrunk mono and a thin item's LiDAR pixels are a minority of its mask)."""
        s = self.scale
        if lid is None or s is None or self.item_max_m <= 0.0:
            return None
        with np.errstate(invalid="ignore"):
            ok = np.isfinite(lid) & (lid > 0) & (lid <= self.item_max_m)
        return np.where(ok, lid / s, np.nan).astype(np.float32)

    def fuse_raw(self, mono: Arr, lid: Arr | None) -> Arr:
        """The mono map (raw units) with the near LiDAR blended in, in raw units (so that ``scale`` x result =
        metres)."""
        s = self.scale
        if lid is None or s is None:
            return mono
        w = blend_weight(lid, self.near_m, self.blend_m)
        if not (w > 0).any():
            return mono
        lid_raw = np.where(w > 0, lid, 0.0) / s
        return np.where(w >= 1.0, lid_raw, np.where(w > 0, w * lid_raw + (1.0 - w) * mono, mono)).astype(mono.dtype)

    # -- ground plane ------------------------------------------------------------------------------------------------
    def fit_plane(self, lid: Arr, region_mask: Arr | None) -> tuple[float, float, float] | None:
        """(camera height m, pitch deg up, inlier fraction) of the ground through the LiDAR points of the walking
        region; None when the fit is not valid."""
        h = self.cfg["height"]
        if lid is None or region_mask is None:
            return None
        reg = region_mask[self.ri][:, self.ci]
        ok = reg & np.isfinite(lid) & (lid >= 0.3) & (lid <= float(h["maxM"]))
        if int(ok.sum()) < int(h["minPoints"]):
            return None
        z = lid[ok].astype(float)
        p = np.stack([self.xn[ok] * z, self.yn[ok] * z, z], axis=1)
        n_pts = len(p)
        thr = float(h["inlierM"])
        idx = self._rng.randint(0, n_pts, size=(int(h["iterations"]), 3))
        a, b, c = p[idx[:, 0]], p[idx[:, 1]], p[idx[:, 2]]
        nrm = np.cross(b - a, c - a)
        ln = np.linalg.norm(nrm, axis=1)
        good = ln > 1e-9
        if not good.any():
            return None
        nrm = nrm[good] / ln[good, None]
        d = np.einsum("ij,ij->i", nrm, a[good])
        # the plane's normal points up (-y in the camera frame): n . p = d with d = -(camera height) < 0
        flip = nrm[:, 1] > 0
        nrm[flip] *= -1.0
        d[flip] *= -1.0
        # residual of every point against every hypothesis (hypotheses x points): iterations x n_pts, a few 100 k
        res = np.abs(p @ nrm.T - d[None, :])
        inl = (res < thr).sum(axis=0)
        j = int(np.argmax(inl))
        mask = res[:, j] < thr
        for _ in range(3):  # least squares on the inliers
            q = p[mask]
            if len(q) < 3:
                return None
            cen = q.mean(axis=0)
            _u, _sv, vt = np.linalg.svd(q - cen, full_matrices=False)
            nj = vt[2]
            if nj[1] > 0:
                nj = -nj
            dj = float(nj @ cen)
            mask = np.abs(p @ nj - dj) < thr
        frac = float(mask.sum()) / n_pts
        if frac < float(h["minInlierFraction"]) or int(mask.sum()) < int(h["minPoints"]) // 2:
            return None
        tilt = math.degrees(math.acos(max(-1.0, min(1.0, -float(nj[1])))))
        if tilt > float(h["maxNormalDeg"]) or not dj < 0:
            return None
        pitch = math.degrees(math.atan2(float(nj[2]), -float(nj[1])))
        return -float(dj), pitch, frac

    def add_fit(self, t: float, fit: tuple[float, float, float] | None) -> None:
        self.last_fit = None if fit is None else (t, fit[0], fit[1])
        if fit is None:
            return
        self.fits.append((t, fit[0], fit[1]))
        w = float(self.cfg["height"]["windowSeconds"])
        self.fits = [x for x in self.fits if x[0] >= t - w - 1e-9]

    def height_m(self) -> float | None:
        """Median camera height over the window; None until ``minFits`` fits."""
        if len(self.fits) < int(self.cfg["height"]["minFits"]):
            return None
        return float(np.median([x[1] for x in self.fits]))
