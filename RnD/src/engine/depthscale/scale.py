"""Depth scale: the gait-calibrated level of the anchored depth, per-item depth and the ground+depth distance."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any, cast

import numpy as np
import numpy.typing as npt

from engine.core import distfuse, groundgeom

if TYPE_CHECKING:
    from engine.core.groundgeom import Geometry
    from engine.core.types import Item, Track

__all__ = ["DepthScale", "GroundCheck", "ground_depth_distance", "item_depth_m"]


def item_depth_m(
    it: Item,
    dmap: npt.NDArray[Any],
    gh: int,
    gw: int,
    lowest_frac: float,
    prefer: npt.NDArray[Any] | None = None,
    prefer_min: tuple[int, float, int, float] = (3, 0.25, 8, 5.0),
) -> float | None:
    """Median metric depth under the lowest ``lowest_frac`` of the item's rows (component pixels, mapped by
    normalised coordinates onto the depth grid); None without a valid pixel.

    v26.5.5 ``prefer`` (a static item of a mobile rig on a frame with a LiDAR scale: ``LidarDepth.prefer_raw``, the
    LiDAR depth in raw units, NaN = none or out of range): when at least ``prefer_min[0]`` of those pixels and
    ``prefer_min[1]`` of them carry it, the median is taken over them alone. A thin item (pole) or one in the 4-5 m
    blend zone read the mono background / the object-factor-shrunk mono where LiDAR saw the item (1-1.7 m off in the
    audit). The item's mask is a few depth columns off the LiDAR (camera / LiDAR parallax): a THIN item (<=
    ``prefer_min[2]`` depth columns) reads the ``prefer_min[3]``-th percentile (its near edge; its neighbours in the
    mask are farther), a wide one the median. ``prefer`` None: unchanged."""
    # a lane part stands where its base is, not where the whole building's lowest rows are
    if it.depth_cells is not None:
        rr, cc = it.depth_cells
    else:
        mask, c0, r0 = cast("tuple[Any, Any, Any]", it.shape)
        rr, cc = np.nonzero(mask)
        rr = rr + r0
        cc = cc + c0
    if rr.size == 0:
        return None
    h = int(rr.max() - rr.min() + 1)
    keep = rr >= rr.max() + 1 - max(1, int(math.ceil(lowest_frac * h)))  # noqa: RUF046
    dh, dw = dmap.shape
    dr = np.minimum(dh - 1, ((rr[keep] + 0.5) / gh * dh).astype(int))
    dc = np.minimum(dw - 1, ((cc[keep] + 0.5) / gw * dw).astype(int))
    v = dmap[dr, dc].astype(float)
    ok = np.isfinite(v) & (v > 0.0)
    if prefer is not None:
        pv = prefer[dr, dc].astype(float)
        pk = np.isfinite(pv) & (pv > 0.0)
        if int(pk.sum()) >= prefer_min[0] and pk.mean() >= prefer_min[1]:
            width = int(dc.max() - dc.min() + 1)
            if width <= prefer_min[2]:
                return float(np.percentile(pv[pk], prefer_min[3]))
            return float(np.median(pv[pk]))
    v = v[ok]
    return None if v.size == 0 else float(np.median(v))


def ground_depth_distance(
    it: Item,
    tr: Track,
    grid: npt.NDArray[Any],
    surf_lut: npt.NDArray[Any],
    horizon: float,
    geo: Geometry,
    gh: int,
    rep: dict[str, Any],
    cfg: dict[str, Any],
    mode: str,
) -> float:
    """v26.2.3: the distance of an item from its scaled depth and the ground ray of its base (``distfuse.resolve``);
    sets ``raw_depth_m`` / ``ground_m`` / ``dist_source``. A base is in contact when it is not clipped and the pixel
    below it is a surface class."""
    contact = (
        (not it.clipped)
        and 0 <= it.base_row < gh - 1
        and it.base_col >= 0
        and bool(surf_lut[grid[it.base_row + 1, it.base_col]])
    )
    y = tr.contact_s if tr.contact_s is not None else it.contact_y
    rows_below = (y - horizon) * gh
    col_c = (it.base_col if it.base_col >= 0 else geo.gw // 2) + 0.5
    g_arr, sg_arr = groundgeom.ground_m(
        geo, np.array([y * gh]), np.array([col_c]), horizon, rep, float(rep["sigmaRows"])
    )
    g = float(g_arr[0]) if rows_below > 0 else float("nan")
    d, src = distfuse.resolve([it.depth_m], [g], sg_arr, [rows_below], [contact], rep, cfg, mode)
    it.raw_depth_m = it.depth_m
    it.ground_m = g if (contact and math.isfinite(g) and rows_below >= cfg["minRowsBelowHorizon"]) else None
    it.dist_source = distfuse.SRC_NAMES[int(src[0])]
    return float(d[0])


class GroundCheck:
    """v26.5.9 (``distance.groundCheck``; mobile rigs): the ground-contact cross-check of a depth distance beyond the
    LiDAR's reach.

    The LiDAR anchors the mono depth where it can see (<= 5 m); beyond that the scaled mono reads up to ~1.5-1.9 times
    long (a person at 9 m read 16 m, review 4, 142.0 s) or, under a merged component, too near. The tilted ground
    geometry of v26.5.7 (gravity horizon, LiDAR camera height) is within ~2 % of the LiDAR at 1-8 m and does not drift
    with range. For an item of a ground-standing class that stands on a surface (the pixel below its lowest pixel is a
    surface class, not clipped, ``minRowsBelowHorizon`` rows below the horizon), a depth distance that disagrees with
    the ground contact by more than ``maxRatio`` is replaced by the ground contact (``mode`` "replace"; "blend" = the
    geometric mean). The depth must lie beyond ``fromM`` (the LiDAR's reach): what the LiDAR measured stays, whatever
    the ground contact says (a near LiDAR reading under a far contact is a real, other surface)."""

    def __init__(self, cfg: dict[str, Any], gh: int, surf_lut: npt.NDArray[Any]):
        self.classes = frozenset(cfg.get("classes", ("person", "rider", "vehicle")))
        self.from_m = float(cfg.get("fromM", 5.0))
        self.min_rows = float(cfg.get("minRowsBelowHorizon", 4.0))
        self.max_ratio = float(cfg.get("maxRatio", 1.25))
        self.max_ground_m = float(cfg.get("maxGroundM", 40.0))
        self.mode = str(cfg.get("mode", "replace"))
        self.gh = int(gh)
        self.surf_lut = surf_lut
        # v26.5.16 (A4): ``noLidar`` = a near-range rule set (no-LiDAR passes only; the caller adds it): for a depth distance in
        # [fromM, toM] the ground contact is blended (``weight`` of the ground in log space) when it disagrees by > maxRatio
        nl = cfg.get("noLidar") or {}
        self.near: dict[str, float] | None = None
        if nl.get("enabled", False):
            self.near = {"from": float(nl.get("fromM", 2.0)), "to": float(nl.get("toM", 6.0)),
                         "ratio": float(nl.get("maxRatio", 1.25)), "w": float(nl.get("weight", 0.5))}

    def apply(self, it: Item, grid: npt.NDArray[Any], y: float, horizon: float, ground_m: float) -> float | None:
        """The replacement distance (m) of ``it`` (``it.depth_m`` = its depth distance, ``ground_m`` the ground
        contact distance of its smoothed contact row ``y``), or None to keep the depth. Sets ``raw_depth_m``,
        ``ground_m`` and ``dist_source`` ("ground") on a replacement."""
        d = it.depth_m
        if d is None or not (d > 0.0) or it.class_name not in self.classes:
            return None
        if not (math.isfinite(ground_m) and 0.0 < ground_m <= self.max_ground_m):
            return None
        if it.clipped or not 0 <= it.base_row < self.gh - 1 or it.base_col < 0:
            return None
        if (y - horizon) * self.gh < self.min_rows or not bool(self.surf_lut[grid[it.base_row + 1, it.base_col]]):
            return None
        nr = self.near
        if nr is not None and nr["from"] <= d <= nr["to"]:
            if not (d > ground_m * nr["ratio"] or ground_m > d * nr["ratio"]):
                return None
            it.raw_depth_m, it.ground_m, it.dist_source = d, ground_m, "ground"
            return math.exp((1.0 - nr["w"]) * math.log(d) + nr["w"] * math.log(ground_m))
        if d <= self.from_m or not (d > ground_m * self.max_ratio or ground_m > d * self.max_ratio):
            return None
        it.raw_depth_m, it.ground_m, it.dist_source = d, ground_m, "ground"
        return math.sqrt(d * ground_m) if self.mode == "blend" else ground_m


class DepthScale:
    """Absolute level ``c`` of the anchored depth (``a_t * rel``, ground-metre units): a dimensionless
    correction, gait calibrated.

    Depth maps are z-depth (planar, along the optical axis), so walking along the axis a static witness's
    anchored depth falls at ``v / c`` with ``v = cadence * step length`` whatever its bearing (no cosine
    factor); one sample is ``v / r`` with ``r`` the closing rate of the witness's anchored depth (without
    ``c``, so no feedback). The bearing gate only limits the effect of a heading off the optical axis.
    Per frame the median over the witnesses is one sample; the estimate is the median of the samples of the
    last ``calibrationWindowSeconds`` (first one at once, later ones blended in log space with the
    ``_Scale`` time constant) and the applied level slews at <= ``scaleMaxChangePerSecond``.
    ``value`` is None until the first estimate (the caller then uses the ground scale k).
    Never uses the ground closing speeds.
    """

    def __init__(self, ego_cfg: dict[str, Any], dist_cfg: dict[str, Any]):
        self.window_s = float(ego_cfg.get("calibrationWindowSeconds", 20.0))
        self.min_samples = int(dist_cfg.get("depthLevelMinSamples", ego_cfg.get("calibrationMinSamples", 12)))
        self.tau_min_s = float(ego_cfg.get("calibrationEmaMinSeconds", 3.0))
        self.tau_s = float(ego_cfg.get("calibrationEmaSeconds", 40.0))
        self.max_rate = float(ego_cfg.get("scaleMaxChangePerSecond", 0.25))
        self.lo, self.hi = dist_cfg.get("depthLevelRange", [0.3, 5.0])
        self.max_bearing = float(dist_cfg.get("depthWitnessMaxBearingDeg", 40.0))
        self.min_speed = float(dist_cfg.get("depthWitnessMinEgoSpeed", 0.5))
        self.freeze = False  # "freeze" level mode: first estimate is held for the run
        self.age_s = 0.0
        self.samples: list[tuple[float, float]] = []
        self.target: float | None = None
        self.applied: float | None = None

    def sample(self, ego_speed: float | None, witnesses: list[tuple[float, float]]) -> float | None:
        """witnesses = [(bearing deg, closing rate of the anchored depth)]; the frame's level sample or None."""
        if ego_speed is None or ego_speed < self.min_speed:
            return None
        vals = [ego_speed / r for b, r in witnesses if r > 0 and abs(b) <= self.max_bearing]
        return float(np.median(vals)) if vals else None

    def update(self, t: float, sample: float | None, dt: float, start: float | None = None) -> None:
        """``start`` (freeze mode): the level in use before the first estimate; ``applied`` then ramps from it
        to the frozen target at the slew limit and the target never changes again."""
        if self.freeze and self.target is not None:
            sample = None  # frozen: no further estimates
        if sample is not None and math.isfinite(sample) and sample > 0:
            self.samples.append((t, sample))
        self.samples = [x for x in self.samples if x[0] >= t - self.window_s - 1e-9]
        if len(self.samples) >= self.min_samples and not (self.freeze and self.target is not None):
            inst = min(self.hi, max(self.lo, float(np.median([x[1] for x in self.samples]))))
            if self.target is None:
                self.target = inst
                self.applied = start if (self.freeze and start is not None and start > 0) else inst
            else:
                self.age_s += max(dt, 0.0)
                tau = min(self.tau_s, max(self.tau_min_s, self.age_s))
                a = 1.0 - math.exp(-max(dt, 0.0) / tau)
                self.target = math.exp(math.log(self.target) + a * (math.log(inst) - math.log(self.target)))
        if self.target is not None and self.applied != self.target:
            lim = self.max_rate * max(dt, 0.0)
            self.applied = math.exp(
                math.log(cast("float", self.applied))
                + max(-lim, min(lim, math.log(self.target) - math.log(cast("float", self.applied))))
            )

    @property
    def value(self) -> float | None:
        return self.applied

    @property
    def holding(self) -> bool:
        """Freeze mode and the ramp to the frozen level is done."""
        return (
            self.freeze
            and self.target is not None
            and math.isclose(cast("float", self.applied), self.target, rel_tol=1e-9)
        )
