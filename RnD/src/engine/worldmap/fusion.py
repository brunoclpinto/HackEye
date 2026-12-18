"""Worldmap fusion: the world-frame vote grid (decayed class votes, recentred as the user moves)."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any

import numpy as np
import numpy.typing as npt

from engine.core import groundgeom
from engine.worldmap.config import KIND_OBJECT, KIND_SURFACE, UNKNOWN
from engine.worldmap.traffic import Traffic

if TYPE_CHECKING:
    from engine.worldmap.observer import Observer

__all__ = ["Fusion"]


class Fusion:
    """World-frame decayed class votes (0.10 m cells, ``windowM`` square, recentred), plus an observation count."""

    def __init__(
        self,
        cfg: dict[str, Any],
        kind: npt.NDArray[Any],
        present: npt.NDArray[Any],
        start_xy: tuple[float, float],
        names: list[str] | None = None,
        traffic: bool = False,
    ):
        self.cfg = cfg
        self.cell = float(cfg["cellM"])
        self.n = int(round(cfg["windowM"] / self.cell))  # noqa: RUF046
        self.decay_mode = str(cfg.get("decay", "time"))  # v26.2.10: "none" (facts persist) | "time" (v26.2.9)
        self.lam = math.log(2.0) / float(cfg["halfLifeSeconds"]) if self.decay_mode == "time" else 0.0
        self.conflict = float(cfg.get("conflictFactor", 1.0))  # v26.2.10: other classes of a SEEN cell's layer x this
        self.vote_cap = float(cfg.get("voteCap", 0.0))  # ...and the layer total is capped (0 = off)
        self.confront = self.conflict < 1.0 or self.vote_cap > 0.0
        self.floor = float(cfg["weightFloor"])
        self.full = float(cfg["confFullWeight"])
        keep = [int(c) for c in present if kind[c] in (KIND_SURFACE, KIND_OBJECT)]
        keep = keep or [0]  # a run with no surface / object class at all: one empty layer
        self.classes = np.array(keep, dtype=np.uint8)
        self.is_surface = np.array(
            [kind[c] == KIND_SURFACE for c in keep]
        )  # per vote layer: surface class / object class
        self.lut = np.full(256, -1, dtype=np.int16)
        for k, c in enumerate(keep):
            self.lut[c] = k
        self.surf_layers = np.flatnonzero(self.is_surface)
        self.obj_layers = np.flatnonzero(~self.is_surface)
        self.layer_pos = np.zeros(len(keep), dtype=np.int64)  # position of a layer inside its group
        self.layer_pos[self.surf_layers] = np.arange(self.surf_layers.size)
        self.layer_pos[self.obj_layers] = np.arange(self.obj_layers.size)
        self.votes = np.zeros((max(1, len(keep)), self.n, self.n), dtype=np.float32)
        self.count = np.zeros((self.n, self.n), dtype=np.uint16)
        self.x0 = start_xy[0] - self.n * self.cell / 2.0  # world coordinates of the window's corner (cell 0,0)
        self.y0 = start_xy[1] - self.n * self.cell / 2.0
        self.t_base = 0.0
        # v26.5.13: surfaces from observed traffic (a phone rig, ``worldmap.traffic.mode``); None = the layer is off
        # and every read below is the v26.5.12 one
        self.tr: Traffic | None = None
        self.last_traffic: tuple[npt.NDArray[Any], npt.NDArray[Any]] | None = None
        if traffic and names is not None and cfg.get("traffic"):
            self.tr = Traffic(cfg["traffic"], self.n, self.cell, list(names))
            self.names = list(names)
            self._grp = self._groups(cfg["traffic"])
            self._void = np.array([nm in set(cfg["traffic"].get("unsureClasses", ())) for nm in self.names])

    def _groups(self, tcfg: dict[str, Any]) -> npt.NDArray[Any]:
        """Group id of every class (-1 none): the walkable groups the 'split' test compares."""
        grp = np.full(256, -1, dtype=np.int16)
        for g, (_name, members) in enumerate((tcfg.get("groups") or {}).items()):
            for m in members:
                if m in self.names:
                    grp[self.names.index(m)] = g
        return grp

    def traffic_update(self, t: float, rows: list[dict[str, Any]] | None, pose: tuple[float, float, float]) -> None:
        """Deposit one frame's world tracks (placed from the map's ``pose``) and (every ``inferEveryS``) rebuild the
        strips."""
        if self.tr is None:
            return
        self.tr.deposit(t, rows, pose, self.x0, self.y0)
        self.tr.infer(t, self.x0, self.y0)

    def _recentre(self, x: float, y: float, margin_m: float = 22.0) -> None:
        half = self.n * self.cell / 2.0
        cx, cy = self.x0 + half, self.y0 + half
        if abs(x - cx) <= half - margin_m and abs(y - cy) <= half - margin_m:
            return
        sx = int(round((x - cx) / self.cell))  # noqa: RUF046
        sy = int(round((y - cy) / self.cell))  # noqa: RUF046
        n = self.n
        new_v = np.zeros_like(self.votes)
        new_c = np.zeros_like(self.count)
        # new cell (i, j) holds old cell (i + sy, j + sx)
        i0, i1 = max(0, -sy), min(n, n - sy)
        j0, j1 = max(0, -sx), min(n, n - sx)
        if i1 > i0 and j1 > j0:
            new_v[:, i0:i1, j0:j1] = self.votes[:, i0 + sy : i1 + sy, j0 + sx : j1 + sx]
            new_c[i0:i1, j0:j1] = self.count[i0 + sy : i1 + sy, j0 + sx : j1 + sx]
        self.votes, self.count = new_v, new_c
        self.x0 += sx * self.cell
        self.y0 += sy * self.cell
        if self.tr is not None:
            self.tr.recentre(sy, sx)

    def _ego_to_world_idx(
        self, fwd: npt.NDArray[Any], right: npt.NDArray[Any], pose: tuple[float, float, float]
    ) -> tuple[npt.NDArray[np.int64], npt.NDArray[np.int64]]:
        x, y, th = pose[0], pose[1], math.radians(pose[2])
        s, c = math.sin(th), math.cos(th)
        wx = x + s * fwd + c * right
        wy = y + c * fwd - s * right
        return (
            np.floor((wy - self.y0) / self.cell).astype(np.int64),
            np.floor((wx - self.x0) / self.cell).astype(np.int64),
        )

    def update(
        self, t: float, pose: tuple[float, float, float], obs: npt.NDArray[Any], w: npt.NDArray[Any], observer: Observer
    ) -> None:
        """Inverse mapping: every world cell of the ego window's bounding box looks up the observation cell it falls
        in."""
        self._recentre(pose[0], pose[1])
        if self.lam > 0.0 and t - self.t_base > 20.0:  # keep exp(lambda t) in range
            self.votes *= np.float32(math.exp(-self.lam * (t - self.t_base)))
            self.t_base = t
        x, y, th = pose[0], pose[1], math.radians(pose[2])
        s, c = math.sin(th), math.cos(th)
        size, cell = observer.size, self.cell
        f_lo, f_hi = (observer.orow - size) * cell, observer.orow * cell
        r_lo, r_hi = -observer.oc * cell, (size - observer.oc) * cell
        corners = [(f, r) for f in (f_lo, f_hi) for r in (r_lo, r_hi)]
        wxs = [x + s * f + c * r for f, r in corners]
        wys = [y + c * f - s * r for f, r in corners]
        j0 = max(0, int(math.floor((min(wxs) - self.x0) / cell)))  # noqa: RUF046
        j1 = min(self.n, int(math.ceil((max(wxs) - self.x0) / cell)))  # noqa: RUF046
        i0 = max(0, int(math.floor((min(wys) - self.y0) / cell)))  # noqa: RUF046
        i1 = min(self.n, int(math.ceil((max(wys) - self.y0) / cell)))  # noqa: RUF046
        if i1 <= i0 or j1 <= j0:
            return
        ii, jj = np.mgrid[i0:i1, j0:j1]
        dx = self.x0 + (jj + 0.5) * cell - x
        dy = self.y0 + (ii + 0.5) * cell - y
        fwd = dx * s + dy * c
        right = dx * c - dy * s
        col = np.floor(observer.oc + right / cell + 0.5).astype(np.int64)
        row = np.floor(observer.orow - fwd / cell + 0.5).astype(np.int64)
        ok = (col >= 0) & (col < size) & (row >= 0) & (row < size)
        col, row = np.clip(col, 0, size - 1), np.clip(row, 0, size - 1)
        cls = obs[row, col]
        inb = ok.copy()
        ok &= cls != UNKNOWN
        self._clear_stale_objects(obs, observer, row, col, ii, jj, inb, getattr(observer, "last_horizon", None))
        self._cut_hidden_surfaces(observer, row, col, ii, jj, inb)
        k = self.lut[cls]
        ok &= k >= 0
        if not ok.any():
            return
        scale = math.exp(self.lam * (t - self.t_base))
        amp = w[row, col] * np.float32(scale)
        if self.confront:
            self._add_confronted(k[ok], ii[ok], jj[ok], amp[ok], scale)
        else:
            self.votes[k[ok], ii[ok], jj[ok]] += amp[ok]
        self.count[ii[ok], jj[ok]] += 1

    def _add_confronted(
        self, ks: npt.NDArray[Any], ia: npt.NDArray[Any], ja: npt.NDArray[Any], a: npt.NDArray[Any], scale: float
    ) -> None:
        """v26.2.10: the new votes ``a`` of class layers ``ks`` at the SEEN world cells (ia, ja) (each cell once): first
        the votes of every other class of the same layer group (surface / object) are multiplied by ``conflictFactor``,
        then the group's total at the cell is capped at ``voteCap`` (x ``scale``: the stored votes are pre-multiplied by
        exp(lambda t), 1 without decay)."""
        for layers in (self.surf_layers, self.obj_layers):
            if not layers.size:
                continue
            m = np.flatnonzero(np.isin(ks, layers))
            if not m.size:
                continue
            i_, j_, pos, a_ = ia[m], ja[m], self.layer_pos[ks[m]], a[m]
            v = self.votes[layers[:, None], i_[None, :], j_[None, :]]  # (L, M) copy
            cols = np.arange(m.size)
            if self.conflict < 1.0:
                keep_own = v[pos, cols].copy()
                v *= np.float32(self.conflict)
                v[pos, cols] = keep_own
            v[pos, cols] += a_
            if self.vote_cap > 0.0:
                tot = v.sum(axis=0)
                v *= np.minimum(
                    np.float32(1.0), np.float32(self.vote_cap * scale) / np.maximum(tot, np.float32(1e-12))
                )[None, :]
            self.votes[layers[:, None], i_[None, :], j_[None, :]] = v

    def _replaceable(
        self, v: npt.NDArray[Any], iy: npt.NDArray[Any], ix: npt.NDArray[Any], inside: npt.NDArray[Any], decay: Any
    ) -> npt.NDArray[Any]:
        """v26.5.13 authority: the cells (of the stacked votes ``v`` read at world cells iy, ix) where an inferred
        surface may replace the map's. Only where the segmentation is unsure: its surface votes are below the floor,
        the winning surface class holds less than ``maxShare`` of them (``strongMaxShare`` in a well-observed
        strip), the winner is a class listed in ``unsureClasses`` (void ground), or the two leading classes belong to
        different walkable groups. Never where the cell is an object / wall."""
        tr = self.tr
        assert tr is not None
        c = tr.cfg
        has = tr.inferred[iy, ix] != UNKNOWN
        has &= inside
        if not self.surf_layers.size:
            return np.asarray(has)
        sub = v[self.surf_layers]
        raw = sub.sum(axis=0)
        top = sub.argmax(axis=0)
        top_v = np.take_along_axis(sub, top[None], 0)[0]
        share = top_v / np.maximum(raw, 1e-12)
        known = raw * decay > self.floor
        cid = self.classes[self.surf_layers][top]
        limit = np.where(tr.strong[iy, ix], float(c.get("strongMaxShare", 0.8)), float(c.get("maxShare", 0.6)))
        unsure = ~known | (share < limit) | self._void[cid.astype(np.int64)]
        if sub.shape[0] > 1:  # a split between walkable groups: the runner-up holds a quarter of the votes
            second = np.partition(sub, -2, axis=0)[-2]
            sec = np.where(sub == top_v[None], -1.0, sub).argmax(axis=0)
            sec_cls = self.classes[self.surf_layers][sec]
            g1, g2 = self._grp[cid.astype(np.int64)], self._grp[sec_cls.astype(np.int64)]
            split = known & (g1 >= 0) & (g2 >= 0) & (g1 != g2) & (second >= float(c.get("splitShare", 0.25)) * raw)
            unsure |= split
        # v26.5.13 safety (Opus gate): a cell the segmentation reads as road-group (road, crosswalk, rail ...) is
        # never turned into a walkable surface by traffic (people crossing a road do not make it a sidewalk);
        # only an inferred road may replace it
        keep = c.get("keepGroup")
        if keep is not None and keep in (c.get("groups") or {}):
            gid = list((c.get("groups") or {}).keys()).index(keep)
            road_cls = self.names.index(c["classes"]["road"]) if c["classes"].get("road") in self.names else -1
            unsure &= ~(known & (self._grp[cid.astype(np.int64)] == gid) & (tr.inferred[iy, ix] != road_cls))
        return np.asarray(has & unsure)

    def apply_traffic(
        self,
        v: npt.NDArray[Any],
        iy: npt.NDArray[Any],
        ix: npt.NDArray[Any],
        inside: npt.NDArray[Any],
        decay: Any,
        classes: npt.NDArray[Any],
        conf: Any,
        surf: npt.NDArray[Any] | None,
        observer: Observer,
    ) -> tuple[npt.NDArray[Any], Any, npt.NDArray[Any] | None, npt.NDArray[Any]]:
        """Replace the unsure surface cells by the inferred ones in the combined classes, the confidence (at least
        ``inferredConf``) and the surface layer; returns them and the boolean mask of the replaced cells."""
        tr = self.tr
        assert tr is not None
        rep = self._replaceable(v, iy, ix, inside, decay)
        rep &= observer.kind[classes] != KIND_OBJECT  # an object / wall is never overwritten (an unknown cell is not)
        if not rep.any():
            return classes, conf, surf, rep
        inf = tr.inferred[iy, ix]
        classes = np.where(rep, inf, classes).astype(np.uint8)
        conf = np.where(rep, np.maximum(conf, 255.0 * float(tr.cfg.get("inferredConf", 0.6))), conf)
        if surf is not None:
            surf = np.where(rep, inf, surf).astype(np.uint8)
        return classes, conf, surf, rep

    def traffic_layer(
        self, iy: npt.NDArray[Any], ix: npt.NDArray[Any], inside: npt.NDArray[Any], rep: Any
    ) -> tuple[Any, Any]:
        """The ego-frame traffic layer: (packed uint8 grid, strip table (15, 5) uint8), see ``Traffic``. Packed = the
        dominant family (bits 0-1: 1 person, 2 cyclist, 3 vehicle) | strip index << 2 (15 = none) | replaced << 6.
        Table row per strip: people, bikes, vehicles (distinct tracks), class id, seconds."""
        tr = self.tr
        assert tr is not None
        dom = tr.dominant()[iy, ix] * inside
        st = tr.strip[iy, ix].astype(np.int64)
        st = np.where(inside & (st >= 0), st, 15)
        packed = (dom | (st << 2) | (rep.astype(np.uint8) << 6)).astype(np.uint8)
        table = np.zeros((15, 5), dtype=np.uint8)
        for k, info in enumerate(tr.strips[:15]):
            cn = info["counts"]
            table[k] = (
                min(cn["person"], 255),
                min(cn["cyclist"], 255),
                min(cn["vehicle"], 255),
                tr.cls_of.get(info["surface"], 255),
                min(int(info["seconds"]), 255),
            )
        return packed, table

    def surface_at(
        self,
        pose: tuple[float, float, float],
        fwd: npt.NDArray[Any],
        right: npt.NDArray[Any],
        t: float,
        min_votes: float,
        inferred: bool = False,
    ) -> npt.NDArray[Any]:
        """v26.2.10: the stored winning surface class (UNKNOWN where the map has none with at least ``min_votes``) at
        ego points seen from ``pose``. ``inferred`` (v26.5.13): where the traffic layer may replace it (unsure
        segmentation), the inferred class; the pose alignment never asks for it (it compares OBSERVED surfaces)."""
        iy, ix = self._ego_to_world_idx(fwd, right, pose)
        inside = (iy >= 0) & (iy < self.n) & (ix >= 0) & (ix < self.n)
        iy, ix = np.clip(iy, 0, self.n - 1), np.clip(ix, 0, self.n - 1)
        if not self.surf_layers.size:
            return np.full(fwd.shape, UNKNOWN, dtype=np.uint8)
        v = self.votes[self.surf_layers[:, None], iy[None, :], ix[None, :]]
        known = inside & (v.sum(axis=0) * np.float32(self._decay(t)) > min_votes)
        out = np.where(known, self.classes[self.surf_layers][v.argmax(axis=0)], UNKNOWN).astype(np.uint8)
        if inferred and self.tr is not None:
            rep = self._replaceable(self.votes[:, iy, ix], iy, ix, inside, np.float32(self._decay(t)))
            out = np.where(rep, self.tr.inferred[iy, ix], out).astype(np.uint8)
        return out

    def _clear_stale_objects(
        self,
        obs: npt.NDArray[Any],
        observer: Observer,
        row: npt.NDArray[Any],
        col: npt.NDArray[Any],
        ii: npt.NDArray[Any],
        jj: npt.NDArray[Any],
        ok: npt.NDArray[Any],
        frame_horizon: float | None = None,
    ) -> None:
        """v26.2.5 negative evidence: a world cell that the current frame sees as a surface (visible ground) loses ``1 -
        objectClearFactor`` of its object votes, except within ``objectClearMarginM`` of a cell the frame writes as an
        object (the horizon-projected ground and the depth-placed wall disagree by a few tenths). Surface votes are
        untouched; the stored (pre-multiplied) votes scale linearly."""
        f = float(self.cfg.get("objectClearFactor", 1.0))
        obj_layers = np.flatnonzero(~self.is_surface)
        if f >= 1.0 or not obj_layers.size:
            return
        kgrid = observer.kind[obs]
        is_obj = (kgrid == KIND_OBJECT) & (obs != UNKNOWN)
        near = is_obj.copy()
        m = int(round(float(self.cfg.get("objectClearMarginM", 0.3)) / self.cell))  # noqa: RUF046
        for _ in range(m):  # square dilation by the margin
            a = near.copy()
            a[1:] |= near[:-1]
            a[:-1] |= near[1:]
            b = a.copy()
            b[:, 1:] |= a[:, :-1]
            b[:, :-1] |= a[:, 1:]
            near = b
        clear = (kgrid == KIND_SURFACE) & (obs != UNKNOWN)
        if getattr(observer, "ray_clear", None) is not None:
            clear |= observer.ray_clear
        clear &= ~near
        # an object whose base left the bottom of the image stands just nearer than the nearest visible ground: keep a
        # band at the bottom edge
        if frame_horizon is None:
            d_bottom = 0.0
        elif (
            observer.geometry
        ):  # v26.2.7: the forward distance of the last image row on the centre column, through the lens
            d_bottom = float(
                groundgeom.ground_point(
                    observer.geo, float(observer.gh), observer.gw / 2.0, float(frame_horizon), observer.cam_h
                )[0]
            )
            d_bottom = d_bottom if math.isfinite(d_bottom) else 0.0
        else:
            d_bottom = float(observer.cam_h) * observer.f_px / (max(1.0 - float(frame_horizon), 1e-6) * observer.gh)
        clear &= observer.fwd >= d_bottom + float(self.cfg.get("objectClearBottomM", 0.5))
        sel = ok & clear[row, col]
        if sel.any():
            for k in obj_layers:
                self.votes[k, ii[sel], jj[sel]] *= np.float32(f)

    def _cut_hidden_surfaces(
        self,
        observer: Observer,
        row: npt.NDArray[Any],
        col: npt.NDArray[Any],
        ii: npt.NDArray[Any],
        jj: npt.NDArray[Any],
        ok: npt.NDArray[Any],
    ) -> None:
        """v26.2.7: a world cell that maps to an ego cell hidden behind a building (``Observer.ray_hidden``) loses ``1 -
        surfaceHiddenFactor`` of its stored SURFACE votes (a street cannot be seen through a facade); object votes are
        untouched. Mirrors ``_clear_stale_objects``."""
        hid = getattr(observer, "ray_hidden", None)
        f = float(self.cfg.get("surfaceHiddenFactor", 1.0))
        if hid is None or f >= 1.0:
            return
        sel = ok & hid[row, col]
        if sel.any():
            for k in np.flatnonzero(self.is_surface):
                self.votes[k, ii[sel], jj[sel]] *= np.float32(f)

    def _decay(self, t: float) -> float:
        return math.exp(-self.lam * (t - self.t_base))

    def snapshot(
        self, t: float, pose: tuple[float, float, float], observer: Observer, layers: bool = False
    ) -> tuple[Any, ...]:
        """The fused map in the ego frame: (classes, conf), or with ``layers`` (classes, conf, surface, object): the
        winning surface class and the winning object class of every cell on their own (255 = none), so that an object
        does not hide the surface under it."""
        iy, ix = self._ego_to_world_idx(observer.fwd, observer.right, pose)
        inside = (iy >= 0) & (iy < self.n) & (ix >= 0) & (ix < self.n)
        iy, ix = np.clip(iy, 0, self.n - 1), np.clip(ix, 0, self.n - 1)
        v = self.votes[:, iy, ix]  # (K, size, size)
        decay = np.float32(self._decay(t))
        total = v.sum(axis=0) * decay
        top = v.argmax(axis=0)
        share = np.take_along_axis(v, top[None], 0)[0] / np.maximum(v.sum(axis=0), 1e-12)
        known = inside & (total > self.floor)
        classes = np.where(known, self.classes[top], UNKNOWN).astype(np.uint8)
        conf = np.where(known, 255.0 * np.minimum(1.0, total / self.full) * share, 0.0)
        # v26.2.5: a thin wall line is not hidden by the big surface area projected through it: a cell is the winning
        # object class when the object layers hold at least ``objectWinShare`` of its (decayed) weight, above the
        # floor
        win = float(self.cfg.get("objectWinShare", 0.0))
        if win > 0.0 and (~self.is_surface).any() and self.is_surface.any():
            vo = v[~self.is_surface]
            o_raw = vo.sum(axis=0)
            o_dec = o_raw * decay
            o_win = (
                inside & (o_dec > self.floor) & (o_raw >= win * np.maximum(v.sum(axis=0), 1e-12)) & self.is_surface[top]
            )
            if o_win.any():
                o_top = vo.argmax(axis=0)
                o_share = np.take_along_axis(vo, o_top[None], 0)[0] / np.maximum(o_raw, 1e-12)
                classes = np.where(o_win, self.classes[~self.is_surface][o_top], classes).astype(np.uint8)
                conf = np.where(o_win, 255.0 * np.minimum(1.0, o_dec / self.full) * o_share, conf)
        gap = self.close_gaps(classes, conf, observer) if observer.gap_tab is not None else None
        if gap is not None:
            classes, conf = classes.copy(), np.asarray(conf, dtype=np.float64).copy()
            classes.ravel()[gap[0]] = gap[1]
            conf.ravel()[gap[0]] = gap[2]
        surf_inf: npt.NDArray[Any] | None = None
        if self.tr is not None:  # v26.5.13: the inferred surface where the segmentation is unsure
            surf_base = None
            if layers and self.is_surface.any():
                sub0 = v[self.is_surface]
                ok0 = inside & (sub0.sum(axis=0) * decay > self.floor)
                surf_base = np.where(ok0, self.classes[self.is_surface][sub0.argmax(axis=0)], UNKNOWN).astype(np.uint8)
            elif layers:
                surf_base = np.full(classes.shape, UNKNOWN, dtype=np.uint8)
            classes, conf, surf_inf, rep = self.apply_traffic(
                v, iy, ix, inside, decay, classes, conf, surf_base, observer
            )
            self.last_traffic = self.traffic_layer(iy, ix, inside, rep)
        if not layers:
            return classes, conf.astype(np.uint8)
        out = []
        for sel in (self.is_surface, ~self.is_surface):
            if not sel.any():
                out.append(np.full(classes.shape, UNKNOWN, dtype=np.uint8))
                continue
            sub = v[sel]
            ok = inside & (sub.sum(axis=0) * decay > self.floor)
            out.append(np.where(ok, self.classes[sel][sub.argmax(axis=0)], UNKNOWN).astype(np.uint8))
        if gap is not None:
            out[1].ravel()[gap[0]] = gap[1]  # the closed gap is a face in the object layer too
        if surf_inf is not None:
            out[0] = surf_inf
        return classes, conf.astype(np.uint8), out[0], out[1]

    @staticmethod
    def close_gaps(
        classes: npt.NDArray[Any], conf: npt.NDArray[Any], observer: Observer
    ) -> tuple[npt.NDArray[Any], npt.NDArray[Any], npt.NDArray[Any]] | None:
        """v26.2.7 (``gapCloseM``): an unknown cell whose line toward the user meets a surface cell, and whose line away
        from the user meets a face-class cell, both within ``gapCloseM``, is a seam between a sidewalk and a building: a
        ground and a wall do not have a gap between them. Returns (flat cell indices, face classes, face confs) of the
        cells that take the nearest face cell's class and conf, or None."""
        toward, away = observer.gap_tab  # type: ignore[misc]  # set by Observer when gapCloseM > 0, as before
        n = classes.size
        flat = np.append(classes.ravel(), np.uint8(UNKNOWN))
        cand = np.flatnonzero(flat[:n] == UNKNOWN)
        if not cand.size:
            return None
        surf = (observer.kind[flat[toward[:, cand]]] == KIND_SURFACE).any(axis=0)
        cand = cand[surf]
        if not cand.size:
            return None
        is_face = observer.face_lut[flat[away[:, cand]]]
        ok = is_face.any(axis=0)
        if not ok.any():
            return None
        cand, is_face = cand[ok], is_face[:, ok]
        src = away[is_face.argmax(axis=0), cand]  # flat index of the nearest face cell
        return cand, flat[src], np.append(np.asarray(conf).ravel(), 0)[src]

    def world_classes(self, t: float) -> tuple[npt.NDArray[Any], npt.NDArray[Any]]:
        """Whole window: (classes uint8 [255 unknown], decayed total weight); for metrics."""
        total = self.votes.sum(axis=0) * np.float32(self._decay(t))
        cls = np.where(total > self.floor, self.classes[self.votes.argmax(axis=0)], UNKNOWN).astype(np.uint8)
        return cls, total
