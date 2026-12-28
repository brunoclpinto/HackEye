"""v26.5.13: surfaces from observed traffic.

Where people, cyclists and vehicles are seen moving, the ground under them is a sidewalk, a bike lane or a road,
whatever the segmentation made of it. ``Traffic`` keeps, in the fusion's world frame:

* ``grid[family, i, j]``: seconds of weighted presence of moving world tracks (spread over their position sigma),
* the tracks' path points (world x / y, velocity, dt, weight), for distinct-track counts and the direction of travel,
* ``inferred[i, j]``: the surface class that the strips of traffic imply (``UNKNOWN`` = none),
* ``strip[i, j]``: the index of the strip a cell belongs to (-1 none), ``strips``: their mix.

Strips = connected groups of traffic cells, elongated along the direction the tracks travel. A strip is classified
by the family mix of its distinct tracks (``classify``). The fusion applies ``inferred`` only where the segmentation
is unsure (see ``Fusion.apply_traffic``). Pure numpy / scipy, no I/O.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import numpy.typing as npt
from scipy import ndimage

from engine.worldmap.config import UNKNOWN

__all__ = ["FAMILIES", "Traffic", "classify", "enabled"]

FAMILIES = ("person", "cyclist", "vehicle")
FAM_INDEX = {f: k for k, f in enumerate(FAMILIES)}
MAX_STRIPS = 15  # the per-cell strip index (4 bits in the stored layer; 15 = none)


def enabled(tcfg: dict[str, Any] | None) -> bool:
    """``traffic.mode``: "off" | "on" ("mobile" and "all" are the strings of the frozen device config: the same as
    "on" since v26.6.4,
    every run is a phone's)."""
    return str((tcfg or {}).get("mode", "off")) in ("on", "all", "mobile")


def classify(counts: dict[str, int], tcfg: dict[str, Any]) -> str | None:
    """The surface a strip of ``counts`` distinct tracks per family implies: "road" / "bike lane" / "sidewalk" / None.
    vehicles >= ``roadShare`` of the tracks -> road; cyclists >= ``bikeShare`` -> bike lane; no vehicle at all (people
    and cyclists only) -> sidewalk; a mix with some vehicles but no majority -> None."""
    p, c, v = (counts.get(f, 0) for f in FAMILIES)
    tot = p + c + v
    if tot <= 0:
        return None
    if v >= float(tcfg.get("roadShare", 0.6)) * tot:
        return "road"
    if c >= float(tcfg.get("bikeShare", 0.6)) * tot:
        return "bike lane"
    if v == 0 and p + c > 0:
        return "sidewalk"
    return None


class Traffic:
    """The traffic layer of one ``Fusion`` (same n x n window, same corner)."""

    def __init__(self, tcfg: dict[str, Any], n: int, cell: float, names: list[str]):
        self.cfg = tcfg
        self.n, self.cell = n, cell
        self.grid: npt.NDArray[Any] = np.zeros((len(FAMILIES), n, n), dtype=np.float32)
        self.inferred: npt.NDArray[Any] = np.full((n, n), UNKNOWN, dtype=np.uint8)
        self.strip: npt.NDArray[Any] = np.full((n, n), -1, dtype=np.int8)
        self.strong: npt.NDArray[Any] = np.zeros(
            (n, n), dtype=bool
        )  # cells of a well-observed strip (the relaxed share)
        self.strips: list[dict[str, Any]] = []  # index = the ``strip`` value
        # path points of every moving track: rows (track index, x, y, t, dt, w); tid -> {"ix", "fam", "last", "n"}
        self.pts: npt.NDArray[Any] = np.zeros((4096, 6), dtype=np.float64)
        self.np_ = 0
        self.paths: dict[str, dict[str, Any]] = {}
        self.last_infer = -math.inf
        self.fam_of_ix: dict[int, int] = {}
        index = {nm: i for i, nm in enumerate(names)}
        self.cls_of: dict[str, int] = {}
        for label, name in (tcfg.get("classes") or {}).items():
            if name in index:
                self.cls_of[label] = index[name]
        r = max(1, math.ceil(float(tcfg.get("spreadCapM", 0.6)) / cell))
        yy, xx = np.mgrid[-r : r + 1, -r : r + 1]
        self._r = r
        self._d2 = (yy * yy + xx * xx).astype(np.float32)

    # ------------------------------------------------------------------ recentring
    def recentre(self, sy: int, sx: int) -> None:
        """The window moved: new cell (i, j) holds old cell (i + sy, j + sx)."""
        n = self.n

        def shift(a: npt.NDArray[Any], fill: Any) -> npt.NDArray[Any]:
            out = np.full_like(a, fill)
            i0, i1 = max(0, -sy), min(n, n - sy)
            j0, j1 = max(0, -sx), min(n, n - sx)
            if i1 > i0 and j1 > j0:
                out[..., i0:i1, j0:j1] = a[..., i0 + sy : i1 + sy, j0 + sx : j1 + sx]
            return out

        self.grid = shift(self.grid, 0)
        self.inferred = shift(self.inferred, UNKNOWN)
        self.strip = shift(self.strip, -1)
        self.strong = shift(self.strong, False)

    # ------------------------------------------------------------------ deposits
    def _weight(self, row: dict[str, Any]) -> float:
        """Trust of a track: 1 when trusted, else (sigmaRef / sigma)^2 clipped; None / huge sigma = not used."""
        c = self.cfg
        sig = row.get("sigmaM")
        if sig is None:
            return 0.0
        sig = float(sig)
        if sig > float(c.get("maxSigmaM", 2.0)):
            return 0.0
        if row.get("trusted"):
            return 1.0
        ref = float(c.get("sigmaRefM", 0.5))
        return float(min(1.0, max(float(c.get("minWeight", 0.1)), (ref / max(sig, 1e-6)) ** 2)))

    def _push(self, tix: int, x: float, y: float, t: float, dt: float, w: float) -> None:
        if self.np_ >= self.pts.shape[0]:
            self.pts = np.concatenate([self.pts, np.zeros_like(self.pts)], axis=0)
        self.pts[self.np_] = (tix, x, y, t, dt, w)
        self.np_ += 1

    def deposit(
        self, t: float, rows: list[dict[str, Any]] | None, pose: tuple[float, float, float], x0: float, y0: float
    ) -> int:
        """Add the seen, moving world tracks of one frame (``worldTracks`` rows). The track's place is its (forward,
        right) metres from the MAP's own ``pose`` (x, y, heading deg): the same frame as the votes, online and in the
        offline pass (the tracks' own world x / y live in the world memory's frame, which the offline pass cannot
        reproduce). ``x0, y0`` = the window corner. Returns the number of tracks deposited."""
        if not rows:
            return 0
        c = self.cfg
        vmin = float(c.get("minSpeedMps", 0.3))
        max_dt, first_dt = float(c.get("maxDtS", 1.0)), float(c.get("firstDtS", 0.15))
        spread_cap = float(c.get("spreadCapM", 0.6))
        max_pts = int(c.get("maxPathPoints", 600))
        n, cell = self.n, self.cell
        done = 0
        th = math.radians(pose[2])
        sn, cs = math.sin(th), math.cos(th)
        for row in rows:
            fam = row.get("family")
            if fam not in FAM_INDEX or row.get("trackId") is None:
                continue  # not a traffic family, or not seen now
            if row.get("state") == "dropped" or row.get("fwd") is None or row.get("right") is None:
                continue
            speed = row.get("speedMps")
            if speed is None or float(speed) < vmin:
                continue
            w = self._weight(row)
            if w <= 0.0:
                continue
            tid = str(row.get("id"))
            ent = self.paths.get(tid)
            if ent is None:
                ent = {"ix": len(self.paths), "last": None, "n": 0}
                self.fam_of_ix[ent["ix"]] = FAM_INDEX[fam]
                self.paths[tid] = ent
            dt = first_dt if ent["last"] is None else min(max(t - float(ent["last"]), 0.0), max_dt)
            ent["last"] = t
            fw, rt = float(row["fwd"]), float(row["right"])
            x, y = pose[0] + sn * fw + cs * rt, pose[1] + cs * fw - sn * rt
            if ent["n"] < max_pts:
                self._push(int(ent["ix"]), x, y, t, dt, w)
                ent["n"] += 1
            rad = min(max(float(row.get("sigmaM") or 0.0), 2.0 * cell), spread_cap)
            ci, cj = math.floor((y - y0) / cell), math.floor((x - x0) / cell)
            r = self._r
            i0, i1, j0, j1 = max(0, ci - r), min(n, ci + r + 1), max(0, cj - r), min(n, cj + r + 1)
            if i1 <= i0 or j1 <= j0:
                continue
            d2 = self._d2[i0 - ci + r : i1 - ci + r, j0 - cj + r : j1 - cj + r]
            self.grid[FAM_INDEX[fam], i0:i1, j0:j1] += np.where(d2 <= (rad / cell) ** 2 + 0.5, w * dt, 0.0).astype(
                np.float32
            )
            done += 1
        return done

    # ------------------------------------------------------------------ strips
    def infer(self, t: float, x0: float, y0: float, force: bool = False) -> bool:
        """(Re)build the strips every ``inferEveryS`` seconds of map time. True when it ran."""
        c = self.cfg
        if not force and t - self.last_infer < float(c.get("inferEveryS", 1.0)):
            return False
        self.last_infer = t
        n, cell = self.n, self.cell
        self.inferred.fill(UNKNOWN)
        self.strip.fill(-1)
        self.strong.fill(False)
        self.strips = []
        tot = self.grid.sum(axis=0)
        core = tot >= float(c.get("cellMinS", 0.3))
        if not core.any():
            return True
        join = int(c.get("joinCells", 3))
        eight = np.ones((3, 3), bool)
        joined = ndimage.binary_dilation(core, structure=eight, iterations=max(1, join))
        lab, nl = ndimage.label(joined, structure=eight)
        if nl == 0 or self.np_ == 0:
            return True
        p = self.pts[: self.np_]
        ii = np.floor((p[:, 2] - y0) / cell).astype(np.int64)
        jj = np.floor((p[:, 1] - x0) / cell).astype(np.int64)
        ok = (ii >= 0) & (ii < n) & (jj >= 0) & (jj < n)
        plab = np.zeros(len(p), dtype=np.int64)
        plab[ok] = lab[ii[ok], jj[ok]]
        found: list[tuple[dict[str, Any], npt.NDArray[Any]]] = []
        min_cells = int(c.get("minCells", 20))
        sizes = np.bincount(lab[core], minlength=nl + 1)  # traffic cells per component
        for lb in np.unique(plab[plab > 0]):
            if sizes[lb] < min_cells:
                continue
            res = self._strip_info(int(lb), lab, core, p[plab == lb], x0, y0)
            if res is not None:
                found.append(res)
        found.sort(key=lambda e: -sum(e[0]["counts"].values()))
        fill = max(0, int(round(float(c.get("fillM", 0.3)) / cell)))  # noqa: RUF046
        order = found[:MAX_STRIPS]
        for k, (info, cells_mask) in reversed(list(enumerate(order))):  # strongest strips painted last
            area = cells_mask
            if fill:
                area = ndimage.binary_dilation(area, structure=eight, iterations=fill) & joined
            cid = self.cls_of.get(info["surface"])
            self.strip[area] = k
            if cid is not None:
                self.inferred[area] = cid
                if info["strong"]:
                    self.strong[area] = True
        self.strips = [info for info, _m in order]
        return True

    def _strip_info(
        self,
        lb: int,
        lab: npt.NDArray[Any],
        core: npt.NDArray[Any],
        pts: npt.NDArray[Any],
        x0: float,
        y0: float,
    ) -> tuple[dict[str, Any], npt.NDArray[Any]] | None:
        """The strip of component ``lb`` (``pts`` = the path points inside it, rows tix, x, y, t, dt, w): None unless it
        is long, continuous, travelled along, and seen enough."""
        c = self.cfg
        cell = self.cell
        mask = (lab == lb) & core
        ii, jj = np.nonzero(mask)
        if ii.size < int(c.get("minCells", 20)):
            return None
        px, py = x0 + (jj + 0.5) * cell, y0 + (ii + 0.5) * cell
        cx, cy = float(px.mean()), float(py.mean())
        cov = np.cov(np.vstack([px - cx, py - cy]))
        _evals, evecs = np.linalg.eigh(cov)
        ax = evecs[:, 1]  # principal axis (unit vector, world x / y)
        along = (px - cx) * ax[0] + (py - cy) * ax[1]
        across = -(px - cx) * ax[1] + (py - cy) * ax[0]
        length = float(np.percentile(along, 99) - np.percentile(along, 1))
        width = float(np.percentile(across, 95) - np.percentile(across, 5))
        if length < float(c.get("minLengthM", 4.0)):
            return None
        if width > float(c.get("maxWidthM", 8.0)) or length < float(c.get("minElongation", 1.5)) * width:
            return None
        # continuity: the share of 0.5 m bins along the axis that hold traffic cells, and the longest gap
        bins = np.floor((along - along.min()) / 0.5).astype(np.int64)
        occ = np.zeros(int(bins.max()) + 1, dtype=bool)
        occ[bins] = True
        continuity = float(occ.mean())
        gap = run = 0.0
        for o in occ:
            run = 0.0 if o else run + 0.5
            gap = max(gap, run)
        if continuity < float(c.get("continuity", 0.85)) or gap > float(c.get("maxGapM", 1.5)):
            return None
        # distinct travellers (>= minTrackPoints points inside, >= minTravelM from the start to the end of their stay),
        # their time inside and whether they travel along the strip's axis
        counts: dict[str, int] = {f: 0 for f in FAMILIES}
        secs = 0.0
        aligned = used = 0
        min_pts = int(c.get("minTrackPoints", 3))
        min_travel = float(c.get("minTravelM", 1.5))
        order = np.lexsort((pts[:, 3], pts[:, 0]))
        pts = pts[order]
        bounds = np.flatnonzero(np.diff(pts[:, 0]) != 0) + 1
        for g in np.split(np.arange(len(pts)), bounds):
            if len(g) < min_pts:
                continue
            q = pts[g]
            k = max(1, len(q) // 3)
            dx = float(q[-k:, 1].mean() - q[:k, 1].mean())
            dy = float(q[-k:, 2].mean() - q[:k, 2].mean())
            trav = math.hypot(dx, dy)
            if trav < min_travel:
                continue  # it stood about in the strip: not a traveller
            counts[FAMILIES[self.fam_of_ix[int(q[0, 0])]]] += 1
            used += 1
            secs += float((q[:, 4] * q[:, 5]).sum())
            if abs((dx * ax[0] + dy * ax[1]) / trav) >= float(c.get("alignCos", 0.7)):
                aligned += 1
        if used < int(c.get("minTracks", 3)) or secs < float(c.get("minSeconds", 6.0)):
            return None
        if aligned < float(c.get("alignFrac", 0.6)) * used:
            return None
        surface = classify(counts, c)
        if surface is None:
            return None
        info = {
            "surface": surface,
            "counts": counts,
            "seconds": round(secs, 1),
            "lengthM": round(length, 1),
            "widthM": round(width, 1),
            "continuity": round(continuity, 2),
            "strong": used >= int(c.get("strongTracks", 8)) and continuity >= float(c.get("strongContinuity", 0.9)),
        }
        return info, mask

    # ------------------------------------------------------------------ read
    def dominant(self) -> npt.NDArray[Any]:
        """Dominant family code of every cell: 0 none, 1 person, 2 cyclist, 3 vehicle (seconds >= ``cellMinS`` / 2)."""
        tot = self.grid.sum(axis=0)
        code = (self.grid.argmax(axis=0) + 1).astype(np.uint8)
        return np.where(tot >= float(self.cfg.get("cellMinS", 0.3)) * 0.5, code, 0).astype(np.uint8)
