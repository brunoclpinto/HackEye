"""The blocked-ahead rule of the static map: ``BlockedMixin.blocked_ahead`` (composed into ``StaticMap``)."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any

import numpy as np
import numpy.typing as npt

from engine.core.clock import clock_quarter, clock_text

if TYPE_CHECKING:
    from collections.abc import Callable

__all__ = ["BlockedMixin"]


def _wide_span(widths: list[tuple[float, float]], min_w: float) -> float:
    """v26.6.11: seconds from the first to the last frame with an obstacle width >= ``min_w`` (0 with < 2)."""
    ts = [t for t, w in widths if w >= min_w - 1e-9]
    return ts[-1] - ts[0] if len(ts) >= 2 else 0.0


class BlockedMixin:
    """Mixin of ``StaticMap``: the lane-blocked test and the free-direction search. No ``__init__``; the bare
    annotations below only describe the attributes ``blocked_ahead`` reads from ``self``."""

    classes: Any
    conf: Any
    ob: Any
    lane_half: float
    walk_yaw: float
    wfwd: Any
    wright: Any
    rotate_to_walk: Callable[[Any, Any], tuple[Any, Any]]
    min_conf: Any
    obs_widths: Any
    obs_min_w_s: Any
    _names: Any
    _blk: Any
    recent_obstacle_points: Callable[[], tuple[npt.NDArray[Any], npt.NDArray[Any]]]

    def blocked_ahead(self, bcfg: dict[str, Any]) -> dict[str, Any] | None:
        """v26.2.12 (``blocked``, review 9, 21.17 s: "inform of blocking area ahead and towards which direction the
        sidewalk continues"), follow-up (O26): the lane (+-lane half width) ahead is blocked by (A) a wall
        (``wallClasses``, fused map cells, within ``aheadM``) covering >= ``widthFrac`` of its lateral bins, or (B) an
        obstacle on the walkway (``obstacle.classes``: the fused map's cells plus the object-base points of the last
        ``recentS`` s, dead-reckoned to now) within ``obstacle.aheadM`` covering >= ``obstacle.widthFrac``. The free
        direction is the ray (every ``angleStepDeg`` within +-``angleDeg``, not 0) with the smallest |angle| whose
        walkable run reaches past the blockage + 0.5 m (and >= ``minClearM``) with no solid cell / obstacle evidence
        within ``freeHalfWidthM`` of it. Returns {kind, share, free, label, blockClock, clock, bearingDeg, clearM,
        cfwd, cright, ...} or None."""
        if self.classes is None:
            return None
        ob = self.ob
        if "_blk" not in self.__dict__:
            names = self._names
            lut: Callable[[str], npt.NDArray[Any]] = lambda key: np.array(  # noqa: E731
                [n in set(bcfg.get(key, ())) for n in names] + [False] * (256 - len(names))
            )
            self._blk = (
                lut("solidClasses"),
                lut("walkableClasses"),
                lut("wallClasses"),
                np.array(
                    [n in set((bcfg.get("obstacle") or {}).get("classes", ())) for n in names]
                    + [False] * (256 - len(names))
                ),
            )
        solid_lut, walk_lut, wall_lut, obs_lut = self._blk
        lane_half = self.lane_half
        min_ahead = float(bcfg.get("minAheadM", 0.4))
        ocfg = bcfg.get("obstacle") or {}
        conf_ok = self.conf >= self.min_conf
        nb = max(2, int(round(2 * lane_half / 0.1)))  # noqa: RUF046

        def lane_share(f: npt.NDArray[Any], r: npt.NDArray[Any], reach: float) -> tuple[float, npt.NDArray[Any]]:
            m = (f > min_ahead) & (f <= reach) & (np.abs(r) <= lane_half)
            hit = np.zeros(nb, dtype=bool)
            hit[np.clip(((r[m] + lane_half) / (2 * lane_half) * nb).astype(np.int64), 0, nb - 1)] = True
            return float(hit.mean()), m

        kind = None
        # (v26.5.8) the class id of every evidence cell (-1: an object-base point)
        ecls: npt.NDArray[Any] = np.zeros(0, dtype=np.int64)
        wmask = wall_lut[self.classes] & conf_ok
        # v26.5.1: the lane tests and the blockage position are relative to the walking axis (the pose axes at 0)
        share, m = lane_share(self.wfwd[wmask], self.wright[wmask], float(bcfg.get("aheadM", 3.0)))
        reach = float(bcfg.get("aheadM", 3.0))
        pf = pr = np.zeros(0)
        omask = None
        if share >= float(bcfg.get("widthFrac", 0.7)):
            kind = "wall"
            ef, er = self.wfwd[wmask], self.wright[wmask]
            ecls = self.classes[wmask].astype(np.int64)
        else:
            reach = float(ocfg.get("aheadM", 6.5))
            omask = obs_lut[self.classes] & conf_ok
            pf, pr = self.recent_obstacle_points()  # type: ignore[assignment]
            pfw, prw = self.rotate_to_walk(pf, pr)
            ef, er = np.concatenate([self.wfwd[omask], pfw]), np.concatenate([self.wright[omask], prw])
            ecls = np.concatenate([self.classes[omask].astype(np.int64), np.full(len(pfw), -1, dtype=np.int64)])
            share, m = lane_share(ef, er, reach)
            if share >= float(ocfg.get("widthFrac", 0.5)):
                kind = "obstacle"
        if kind is None:
            return None
        lf, _lr = ef[m], er[m]  # the evidence inside the lane
        near, far = float(lf.min()), float(lf.max())
        wide = (ef > min_ahead) & (ef <= min(reach, near + 1.5)) & (np.abs(er) <= lane_half + 1.5)
        cf, cr = float(ef[wide].mean()), float(er[wide].mean())
        block_q = clock_quarter(math.degrees(math.atan2(cr, cf)))
        # the label: the walkable class under the user (the lane 0.5-2 m ahead, majority)
        lab = "sidewalk"
        under = (self.wfwd > 0.5) & (self.wfwd <= 2.0) & (np.abs(self.wright) <= lane_half) & walk_lut[self.classes]
        if under.any():
            ids, cnt = np.unique(self.classes[under], return_counts=True)
            lab = (bcfg.get("walkableLabels") or {}).get(self._names[int(ids[int(np.argmax(cnt))])], lab)
        # v26.5.8 (review 2, 78.0 s: "wall blocking at 12:15 in 9"): what blocks (the class most of the evidence in
        # the lane has) and the walkway it stands on (the walkable class of the lane just before its near edge;
        # None = none seen there: a crosswalk that ends before the wall is not "blocked")
        blocker = None
        ids_in = ecls[m] if ecls.size == ef.size else ecls[:0]
        ids_in = ids_in[ids_in >= 0]
        if ids_in.size:
            ids_u, cnt_u = np.unique(ids_in, return_counts=True)
            top = int(ids_u[int(np.argmax(cnt_u))])
            blocker = self._names[top] if top < len(self._names) else None
        walkway = None
        before = (
            walk_lut[self.classes]
            & (self.wfwd >= max(min_ahead, near - float(bcfg.get("walkwayBeforeM", 2.0))))
            & (self.wfwd <= near - 0.1)
            & (np.abs(self.wright) <= lane_half)
        )
        if before.any():
            ids_w, cnt_w = np.unique(self.classes[before], return_counts=True)
            walkway = (bcfg.get("walkableLabels") or {}).get(self._names[int(ids_w[int(np.argmax(cnt_w))])])
        out = {
            "kind": kind,
            "share": round(share, 2),
            "label": lab,
            "cfwd": round(cf, 2),
            "cright": round(cr, 2),
            "blockQ": block_q,
            "blockClock": clock_text(block_q),
            "blocker": blocker,
            "walkway": walkway,
            "nearM": round(near, 2),
        }
        # v26.2.14 (``blocked.obstacle.minWidthM``, review 11, 87.67 s: "not at all, it's a small obstacle"): the
        # obstacle kind is only SAID when one obstacle was seen at least this wide (the lateral extent of the frame's
        # obstacle bases) in >= ``minWidthS`` seconds (first to last wide frame) of the recent frames
        min_w = getattr(self, "obs_min_w", 0.0)
        out["wideOk"] = (
            kind != "obstacle" or min_w <= 0 or _wide_span(self.obs_widths, min_w) >= self.obs_min_w_s - 1e-9
        )
        # the solid map cells and the obstacle evidence, grown by freeHalfWidthM: what a free ray must not touch
        solid = solid_lut[self.classes] & conf_ok
        if omask is None:
            pf, pr = self.recent_obstacle_points()  # type: ignore[assignment]
        if pf.size:
            rr_ = np.rint(ob.orow - pf / ob.cell).astype(np.int64)
            cc_ = np.rint(ob.oc + pr / ob.cell).astype(np.int64)
            okp = (rr_ >= 0) & (rr_ < ob.size) & (cc_ >= 0) & (cc_ < ob.size)
            solid = solid.copy()
            solid[rr_[okp], cc_[okp]] = True
        g = int(math.ceil(float(bcfg.get("freeHalfWidthM", 0.25)) / ob.cell - 1e-9))  # noqa: RUF046
        if g > 0:
            pad = np.pad(solid, g)
            grown = np.zeros_like(solid)
            n = ob.size
            for dy in range(2 * g + 1):
                for dx in range(2 * g + 1):
                    grown |= pad[dy : dy + n, dx : dx + n]
            solid = grown
        walk = walk_lut[self.classes] & (self.conf >= int(float(bcfg.get("walkMinConf", 0.3)) * 255))
        best = None
        step = float(bcfg.get("angleStepDeg", 7.5))
        max_ang = float(bcfg.get("angleDeg", 60.0))
        min_clear = float(bcfg.get("minClearM", 2.0))
        # v26.5.8 (0 = off): a deep blockage needs a free run to its near edge + this, not past its far end
        pass_depth = float(bcfg.get("passDepthM", 0.0))
        feas: list[tuple[float, float]] = []  # v26.5.9: every free ray (angle, clear m), the choice below
        for ang in np.arange(-max_ang, max_ang + 1e-6, step):
            if abs(ang) < 1e-6:
                continue
            a = math.radians(ang)
            a_pose = math.radians(ang + self.walk_yaw)  # the ray in the pose frame (the angle is walking-frame)
            k = np.arange(1, int(8.0 / ob.cell))
            rr = np.rint(ob.orow - math.cos(a_pose) * k).astype(np.int64)
            cc = np.rint(ob.oc + math.sin(a_pose) * k).astype(np.int64)
            ok = (rr >= 0) & (rr < ob.size) & (cc >= 0) & (cc < ob.size)
            if not ok.all():
                k, rr, cc = k[ok], rr[ok], cc[ok]
            blocked = solid[rr, cc]
            first_block = int(np.argmax(blocked)) if blocked.any() else len(k)
            wk = walk[rr, cc]
            # the free run: from 0.5 m out, the walkable cells before the first solid cell (gaps of unknown cells up
            # to 0.3 m allowed)
            run = 0
            gap = 0
            for j in range(int(0.5 / ob.cell), first_block):
                if wk[j]:
                    run, gap = j + 1, 0
                else:
                    gap += 1
                    if gap * ob.cell > 0.3:
                        break
            clear = run * ob.cell
            need = max(min_clear, (min(far + 0.5, near + pass_depth) if pass_depth > 0 else far + 0.5) / math.cos(a))
            if clear >= need - 1e-9:
                feas.append((float(ang), clear))
            if clear >= need - 1e-9 and (
                best is None
                or abs(ang) < abs(best[1]) - 1e-9
                or (abs(abs(ang) - abs(best[1])) <= 1e-9 and clear > best[0] + 1e-9)
            ):
                best = (clear, float(ang))
        if feas and str(bcfg.get("freeChoice", "min")) == "group":
            # v26.5.9 (``blocked.mobile.freeChoice``, review 4, 25.83 s: "it continues at 1"): the smallest |angle|
            # flips side between frames on a patchy map (a lone free ray left of a row of bins, a wide free plaza
            # right of it). The direction is the middle of the widest run of adjacent free rays (ties: the larger
            # summed clearance), snapped to a free ray of the run (ties: the one nearest straight ahead)
            runs: list[list[tuple[float, float]]] = [[feas[0]]]
            for ray in feas[1:]:
                if ray[0] - runs[-1][-1][0] <= step + 1e-6:
                    runs[-1].append(ray)
                else:
                    runs.append([ray])
            widest = max(runs, key=lambda g: (len(g), sum(c for _, c in g)))
            mid = 0.5 * (widest[0][0] + widest[-1][0])
            clear_b, ang_b = min(((c, a_) for a_, c in widest), key=lambda x: (abs(x[1] - mid), abs(x[1])))
            best = (clear_b, ang_b)
        if best is None:
            return {**out, "free": None}
        clear, ang = best  # type: ignore[assignment]
        a = math.radians(ang + self.walk_yaw)  # the pose-frame ray of the walking-frame angle
        cq = clock_quarter(ang)  # type: ignore[arg-type]
        j_end = max(0, int(clear / ob.cell) - 1)
        end_r, end_c = (
            int(np.rint(ob.orow - math.cos(a) * (j_end + 1))),
            int(np.rint(ob.oc + math.sin(a) * (j_end + 1))),
        )
        end_name = (
            self._names[int(self.classes[end_r, end_c])]
            if (0 <= end_r < ob.size and 0 <= end_c < ob.size and int(self.classes[end_r, end_c]) < len(self._names))
            else None
        )
        return {
            **out,
            "free": True,
            "endClass": end_name,
            "clearM": round(clear, 1),
            "bearingDeg": ang,
            "clockQ": cq,
            "clock": clock_text(cq),
            "fwd": round(math.cos(a) * clear, 2),
            "right": round(math.sin(a) * clear, 2),
        }
