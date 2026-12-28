"""World tracks (engine model): every item tracked in the world with position, velocity and uncertainty (constant-velocity Kalman filter)."""

# ruff: noqa: E501
from __future__ import annotations

import logging
import math
import os
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np
import numpy.typing as npt

from engine.worldtracks import learned

if TYPE_CHECKING:
    from collections.abc import Callable

    from engine.core.lens import Lens

FloatArr = npt.NDArray[np.float64]
log = logging.getLogger("hackeye.worldtracks")
WEIGHTS_ENV = "HACKEYE_TRACKS_WEIGHTS"

__all__ = ["DEFAULTS", "LEARNED_KEYS", "WT", "WorldTracks", "eig_radius", "interval", "rot", "settings"]

DEFAULTS = {
    "enabled": True,
    "accelStaticMps2": 0.05,
    "accelMoverMps2": 1.5,
    "rangeSigmaFrac": 0.12,
    "bearingSigmaDeg": 1.0,
    "rangeSigmaMinM": 0.1,
    "nonDepthRangeFactor": 2.0,
    "initSpeedSigmaStaticMps": 0.3,
    "initSpeedSigmaMoverMps": 2.0,
    "gateChi2": 9.21,
    "fovMarginDeg": 3.0,
    "coastMaxS": 4.0,
    "maxSigmaM": 3.0,
    "behindDropM": 2.0,
    "maxRangeM": 30.0,
    "horizonS": 8.0,
    "itemRadiusM": 0.3,
    "maxTracksOut": 40,
    "skipClasses": ["building", "structure bridge", "structure tunnel", "bridge", "tunnel"],
    # v26.2.11 (each switch off = the v26.2.10 behaviour: [] / 1.0 / 0 / 0 / 0 / false)
    "extendedClasses": [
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
    ],
    "headingSigmaDegPerS": 0.5,
    "poseSigmaMaxS": 4.0,
    "staticVelocityDamping": 0.5,
    "dampingDirectionalS": 1.0,
    "dampingDirectionalMinM": 0.15,
    "dampingDirectionalRatio": 0.6,
    "moverPromoteMps": 0.8,
    "moverPromoteS": 1.0,
    "missDropS": 1.0,
    "reviveS": 1.0,
    "reidOneToOne": True,
    "classMismatchCost": 2.0,
    "trustMinS": 0.5,
    "trustMaxSigmaM": 0.5,
    "trustMaxSpeedSigmaMps": 0.3,
    # v26.4.6: "rule" = the filter above (the default); "learned" = learned association + predicted path (needs the weights file,
    # else it falls back to "rule" and says so). assocMinP / assocPreGateChi2 0 = the values stored in the weights (40 for the pre-gate
    # when the training tools replay the rule tracker).
    "model": "rule",
    "learnedWeights": "/hackeye-models/Tracks-HackEye26.4.6.pt",
    "assocMinP": 0.0,
    "assocPreGateChi2": 0.0,
}
LEARNED_KEYS = (
    "model",
    "learnedWeights",
    "assocMinP",
    "assocPreGateChi2",
)  # not dumped into the hazards doc in rule mode
_HEADS: dict[str, learned.LearnedHead] = {}


def settings(cfg: dict[str, Any] | None) -> dict[str, Any]:
    out = dict(DEFAULTS)
    out.update(cfg or {})
    return out


class WT:
    __slots__ = (  # noqa: RUF023
        "id",
        "cls",
        "family",
        "group",
        "static",
        "x",
        "P",
        "t",
        "t0",
        "last_seen",
        "tid",
        "images",
        "state",
        "miss",
        "seen_now",
        "innov",
        "seen_s",
        "ivs",
        "promoted",
        "prom_t0",
        "miss_t0",
        "dead_t",
        "hist",
        "bbox_h",
        "last_z",
    )

    id: int
    cls: str
    family: str
    group: str
    static: bool
    x: FloatArr
    P: FloatArr
    t: float
    t0: float
    last_seen: float
    tid: int
    images: list[int]
    state: str
    miss: int
    seen_now: bool
    innov: float | None
    seen_s: float
    ivs: list[tuple[float, FloatArr]]
    promoted: bool
    prom_t0: float | None
    miss_t0: float | None
    dead_t: float | None
    hist: list[tuple[float, float, float]]
    bbox_h: float | None
    last_z: tuple[float, float] | None

    def __init__(self, wid: int, m: dict[str, Any], x: FloatArr, P: FloatArr, t: float) -> None:
        self.id, self.x, self.P, self.t, self.t0, self.last_seen = wid, x, P, t, t, t
        self.cls, self.family, self.group, self.static = m["cls"], m["family"], m["group"], m["static"]
        self.tid, self.images, self.state, self.miss, self.seen_now, self.innov = (
            m["tid"],
            [m["tid"]],
            "seen",
            0,
            True,
            None,
        )
        self.seen_s, self.ivs, self.promoted, self.prom_t0, self.miss_t0, self.dead_t = 0.0, [], False, None, None, None
        self.hist, self.bbox_h, self.last_z = [], m.get("bboxH"), None


def rot(theta_deg: float) -> FloatArr:
    """(fwd, right) -> (dx, dy)."""
    th = math.radians(theta_deg)
    s, c = math.sin(th), math.cos(th)
    return np.array([[s, c], [c, -s]])


def eig_radius(P: FloatArr) -> float:
    a, b, d = P[0, 0], P[0, 1], P[1, 1]
    return math.sqrt(max(0.5 * (a + d) + math.sqrt(max(0.25 * (a - d) ** 2 + b * b, 0.0)), 0.0))


def interval(lo_a: float, hi_a: float, p: float, v: float, lo: float, hi: float) -> tuple[float, float] | None:
    """The t in [lo_a, hi_a] where lo <= p + v t <= hi, or None."""
    if abs(v) < 1e-9:
        return (lo_a, hi_a) if lo <= p <= hi else None
    t1, t2 = (lo - p) / v, (hi - p) / v
    a, b = max(lo_a, min(t1, t2)), min(hi_a, max(t1, t2))
    return (a, b) if a <= b else None


class WorldTracks:
    def __init__(self, cfg: dict[str, Any] | None, lane_half_m: float, hfov_deg: float, lens: Lens | None = None):
        self.cfg = settings(cfg)
        self.on = bool(self.cfg["enabled"])
        self.half = float(lane_half_m) + float(self.cfg["itemRadiusM"])
        self.hfov = float(hfov_deg)
        self.lens = lens  # v26.5.1: a calibrated lens gives the (asymmetric) view edges; None = +-hfov / 2
        self.skip = frozenset(self.cfg["skipClasses"])
        self.extended = frozenset(self.cfg["extendedClasses"])
        self.dead: dict[
            int, WT
        ] = {}  # dropped for being missing, still predicted for ``reviveS`` (re-identification only)
        self._ctx: tuple[FloatArr, FloatArr] | None = None
        self.tracks: dict[int, WT] = {}  # world id number -> track
        self.link: dict[int, int] = {}  # image track id -> world id number
        self.next = 1
        self.prev_pose: tuple[float, float, float] | None = None
        self.prev_t: float | None = None
        self.ego_speed = 0.0
        self.ms: list[float] = []
        self.head: learned.LearnedHead | None = None
        self.model_active = "rule"
        self.fallback: str | None = None
        # training tools only: ``collect(t, [(image track id, track, d2, pair features)])`` for every candidate pair of a
        # re-identification, ``collect_pred(t, tracks, features, baselines)`` for the tracks of the output
        self.collect: Callable[[float, list[tuple[int, WT, float, list[float]]]], None] | None = None
        self.collect_pred: (
            Callable[[float, list[WT], npt.NDArray[np.float32], npt.NDArray[np.float32]], None] | None
        ) = None
        self.pose_hist: list[tuple[float, float]] = []
        self.turn_dps = 0.0
        self._track_state = False
        if str(self.cfg["model"]) == "learned":
            self._load_head()
        elif str(self.cfg["model"]) != "rule":
            raise ValueError(f"worldTracks.model must be 'rule' or 'learned', not {self.cfg['model']!r}")

    def _load_head(self) -> None:
        path = Path(os.environ.get(WEIGHTS_ENV) or str(self.cfg["learnedWeights"]))
        try:
            key = f"{path}:{path.stat().st_mtime_ns}"
            if key not in _HEADS:
                _HEADS[key] = learned.load_head(path)
            self.head = _HEADS[key]
            self.model_active = "learned"
        except (OSError, ValueError, KeyError) as exc:
            self.fallback = f"worldTracks.model 'learned' needs weights {path}: {exc}; using 'rule'"
            log.warning(self.fallback)

    # ------------------------------------------------------------------ helpers
    def _R(self, fwd: float, right: float, depth: bool, M: FloatArr) -> FloatArr:
        c = self.cfg
        r = max(math.hypot(fwd, right), 1e-3)
        sr = max(c["rangeSigmaFrac"] * r * (1.0 if depth else c["nonDepthRangeFactor"]), c["rangeSigmaMinM"])
        st = r * math.radians(c["bearingSigmaDeg"])
        u = np.array([fwd, right]) / r
        w = np.array([-u[1], u[0]])
        E = sr * sr * np.outer(u, u) + st * st * np.outer(w, w)
        return M @ E @ M.T  # type: ignore[no-any-return]  # numpy matmul stub returns Any

    def _predict(self, tr: WT, t: float) -> None:
        dt = t - tr.t
        if dt <= 0:
            return
        q = (self.cfg["accelStaticMps2"] if tr.static else self.cfg["accelMoverMps2"]) ** 2
        F = np.eye(4)
        F[0, 2] = F[1, 3] = dt
        Q = np.zeros((4, 4))
        a, b, d = dt**3 / 3.0, dt * dt / 2.0, dt
        for k in (0, 1):
            Q[k, k], Q[k, k + 2], Q[k + 2, k], Q[k + 2, k + 2] = a, b, b, d
        tr.x = F @ tr.x
        tr.P = F @ tr.P @ F.T + q * Q
        tr.t = t
        damp = self.cfg["staticVelocityDamping"]
        if damp < 1.0 and tr.static and not tr.promoted and not self._directional(tr, t):
            tr.x[2:4] *= damp**dt
            tr.P[2:4, :] *= damp**dt
            tr.P[:, 2:4] *= damp**dt

    def _directional(self, tr: WT, t: float) -> bool:
        """The innovations of the last ``dampingDirectionalS`` all point the same way (the item really moves): no damping then."""
        c = self.cfg
        iv = [(ti, v) for ti, v in tr.ivs if t - ti <= c["dampingDirectionalS"] + 1e-9]
        if len(iv) < 3 or iv[-1][0] - iv[0][0] < 0.6 * c["dampingDirectionalS"]:
            return False
        vs = np.array([v for _, v in iv])
        mean_norm = float(np.mean(np.hypot(vs[:, 0], vs[:, 1])))
        net = float(np.hypot(*vs.mean(axis=0)))
        return net >= c["dampingDirectionalMinM"] and net >= c["dampingDirectionalRatio"] * mean_norm  # type: ignore[no-any-return]  # cfg values are Any

    def _Rx(self, tr: WT, z: FloatArr, R: FloatArr, t: float) -> FloatArr:
        """R plus the pose uncertainty: the heading may have drifted by ``headingSigmaDegPerS`` x the time since the track was last updated."""
        c = self.cfg
        if c["headingSigmaDegPerS"] <= 0 or self._ctx is None:
            return R
        origin, _M = self._ctx
        d = z - origin
        r = math.hypot(d[0], d[1])
        if r < 1e-6:
            return R
        ang = math.radians(c["headingSigmaDegPerS"]) * min(max(t - tr.last_seen, 0.0), c["poseSigmaMaxS"])
        w = np.array([-d[1], d[0]]) / r
        return R + (r * ang) ** 2 * np.outer(w, w)  # type: ignore[no-any-return]  # numpy stub returns Any

    @staticmethod
    def _maha(tr: WT, z: FloatArr, R: FloatArr) -> float:
        S = tr.P[:2, :2] + R
        r = z - tr.x[:2]
        try:
            return float(r @ np.linalg.solve(S, r))
        except np.linalg.LinAlgError:
            return math.inf

    @staticmethod
    def _update(tr: WT, z: FloatArr, R: FloatArr) -> None:
        S = tr.P[:2, :2] + R
        K = tr.P[:, :2] @ np.linalg.inv(S)
        tr.x = tr.x + K @ (z - tr.x[:2])
        I_KH = np.eye(4)
        I_KH[:, :2] -= K
        tr.P = I_KH @ tr.P @ I_KH.T + K @ R @ K.T

    def _new(self, m: dict[str, Any], z: FloatArr, R: FloatArr, t: float) -> WT:
        c = self.cfg
        sv = c["initSpeedSigmaStaticMps"] if m["static"] else c["initSpeedSigmaMoverMps"]
        P = np.zeros((4, 4))
        P[:2, :2] = R
        P[2, 2] = P[3, 3] = sv * sv
        tr = WT(self.next, m, np.array([z[0], z[1], 0.0, 0.0]), P, t)
        tr.last_z = (float(z[0]), float(z[1]))
        self.tracks[self.next] = tr
        self.link[m["tid"]] = self.next
        self.next += 1
        return tr

    # ------------------------------------------------------------------ one analysed frame
    def step(
        self,
        t: float,
        pose: tuple[float, float, float] | None,
        measurements: list[dict[str, Any]],
        d_bottom: float = 0.0,
        hidden: Callable[[float, float], bool] | None = None,
        kinds: npt.NDArray[np.uint8] | None = None,
        predict_only: bool = False,
    ) -> list[dict[str, Any]]:
        """``predict_only`` (v26.4.9, a non-keyframe: no image): the tracks are predicted to ``t`` and reported, and nothing is
        counted as seen or missed (``measurements`` is empty; ``state`` / ``miss`` keep their keyframe values).
        ``measurements``: dicts {tid, cls, family, group, static, fwd, right, depth}. ``hidden(fwd, right)`` -> bool (the map's hidden cells).
        ``kinds``: the online map's ``learned.kind_grid`` of this frame (learned mode only; a measurement may carry ``bboxH``).
        Returns this frame's ``worldTracks`` list."""
        if not self.on or pose is None:
            return []
        c = self.cfg
        x0, y0, th = pose
        if self.prev_pose is not None and self.prev_t is not None and t - self.prev_t > 1e-9:
            self.ego_speed = math.hypot(x0 - self.prev_pose[0], y0 - self.prev_pose[1]) / (t - self.prev_t)
        self.prev_pose, self.prev_t = pose, t
        M = rot(th)
        origin = np.array([x0, y0])
        self._ctx = (origin, M)
        self._track_state = self.head is not None or self.collect_pred is not None
        if self._track_state:
            self._note_pose(t, th)
        for tr in self.tracks.values():
            self._predict(tr, t)
            tr.seen_now = False
            tr.innov = None
        expired = []
        for tr in list(self.dead.values()):
            if t - tr.dead_t > c["reviveS"]:  # type: ignore[operator]  # dead_t is set for every track in self.dead
                del self.dead[tr.id]
                expired.append(tr)
            else:
                self._predict(tr, t)
        zs = []
        for m in measurements:
            if m["cls"] in self.skip or m["cls"] in self.extended:
                continue
            z = origin + M @ np.array([m["fwd"], m["right"]])
            zs.append((m, z, self._R(m["fwd"], m["right"], m["depth"], M)))
        claimed: set[int] = set()
        pending = []
        for m, z, R in zs:  # already linked image tracks first
            wn = self.link.get(m["tid"])
            tr = self.tracks.get(wn) if wn is not None else None  # type: ignore[assignment]  # same name as the loop above, WT | None here
            if tr is None:
                self.link.pop(m["tid"], None)
                pending.append((m, z, R))
            elif self._maha(tr, z, self._Rx(tr, z, R, t)) <= c["gateChi2"]:
                self._take(tr, m, z, self._Rx(tr, z, R, t), t)
                claimed.add(tr.id)
            else:  # a jump: a new world track, the old link ends
                self.link.pop(m["tid"], None)
                pending.append((m, z, R))
        cands = [
            tr
            for tr in list(self.tracks.values()) + list(self.dead.values())
            if tr.id not in claimed and not tr.seen_now and tr.state != "dropped"
        ]
        if self.collect is not None:
            rows = self._pair_rows(pending, cands, t, M)
            self.collect(t, [(pending[i][0]["tid"], tr, d, f) for i, tr, d, f in rows])
        assign: dict[int, WT]
        if self.head is not None:
            assign = self._assign_learned(pending, cands, t, M)
        elif c["reidOneToOne"]:
            pairs = []
            for i, (m, z, R) in enumerate(pending):
                for tr in cands:
                    if tr.family != m["family"]:
                        continue
                    d = self._maha(tr, z, self._Rx(tr, z, R, t))
                    if d <= c["gateChi2"]:
                        pairs.append((d + (0.0 if tr.cls == m["cls"] else c["classMismatchCost"]), i, tr.id))
            pairs.sort(key=lambda p: p[0])
            used_m: set[int] = set()
            used_t: set[int] = set()
            assign = {}
            by_id = {tr.id: tr for tr in cands}
            for _, i, wid in pairs:
                if i in used_m or wid in used_t:
                    continue
                used_m.add(i)
                used_t.add(wid)
                assign[i] = by_id[wid]
        else:
            assign = {}
            taken: set[int] = set()
            for i, (m, z, R) in enumerate(pending):
                best, bd = None, c["gateChi2"]
                for tr in cands:
                    if tr.id in taken or tr.family != m["family"]:
                        continue
                    d = self._maha(tr, z, self._Rx(tr, z, R, t))
                    if d <= bd:
                        best, bd = tr, d
                if best is not None:
                    assign[i] = best
                    taken.add(best.id)
        for i, (m, z, R) in enumerate(pending):
            best = assign.get(i)
            if best is not None:
                if best.id in self.dead:  # revived
                    del self.dead[best.id]
                    self.tracks[best.id] = best
                    best.dead_t = None
                if best.tid is not None and self.link.get(best.tid) == best.id:
                    del self.link[best.tid]
                self.link[m["tid"]] = best.id
                best.tid = m["tid"]
                best.images.append(m["tid"])
                self._take(best, m, z, self._Rx(best, z, R, t), t)
                if self.head is not None and best.static and not best.promoted:
                    # learned mode: a static item found again after a gap did not move; the jump of the re-acquisition is
                    # pose / range error, not velocity (the rule's tight gate never lets it in)
                    sv = c["initSpeedSigmaStaticMps"]
                    best.x[2:4] = 0.0
                    best.P[2:4, :] = 0.0
                    best.P[:, 2:4] = 0.0
                    best.P[2, 2] = best.P[3, 3] = sv * sv
                claimed.add(best.id)
            else:
                tr = self._new(m, z, R, t)
                tr.seen_now = True
                claimed.add(tr.id)
        # unseen tracks
        out: list[dict[str, Any]] = []
        out_trs: list[tuple[WT, float, float]] = []  # the track, fwd, right of each ``out`` row (learned mode)
        if self._track_state:
            for tr in self.tracks.values():
                tr.hist.append((t, float(tr.x[0]), float(tr.x[1])))
                while len(tr.hist) > 1 and t - tr.hist[0][0] > learned.HIST_S:
                    del tr.hist[0]
        half_fov = self.hfov / 2.0 - c["fovMarginDeg"]
        fov_lo, fov_hi = (-half_fov, half_fov) if self.lens is None else self.lens.bearing_range_deg()
        if self.lens is not None:
            fov_lo, fov_hi = fov_lo + c["fovMarginDeg"], fov_hi - c["fovMarginDeg"]
        for tr in list(self.tracks.values()):
            dx, dy = tr.x[0] - x0, tr.x[1] - y0
            fwd, right = M.T @ np.array([dx, dy])
            fwd, right = float(fwd), float(right)
            rng = math.hypot(fwd, right)
            drop = rng > c["maxRangeM"] or fwd < -c["behindDropM"] or eig_radius(tr.P[:2, :2]) > c["maxSigmaM"]
            if predict_only:
                pass  # no image: a missed observation is not an unseen track
            elif not tr.seen_now:
                bearing = math.degrees(math.atan2(right, fwd)) if rng > 1e-6 else 0.0
                oov = (
                    fwd < 0
                    or (abs(bearing) > half_fov if self.lens is None else not fov_lo <= bearing <= fov_hi)
                    or fwd < d_bottom
                    or (hidden is not None and bool(hidden(fwd, right)))
                )
                if oov:
                    tr.state, tr.miss, tr.miss_t0 = "out-of-view", 0, None
                    drop = drop or t - tr.last_seen > c["coastMaxS"]
                else:
                    tr.state = "missing"
                    tr.miss += 1
                    if tr.miss_t0 is None:
                        tr.miss_t0 = t
                    gone = (
                        t - tr.miss_t0 >= c["missDropS"] - 1e-9
                    )  # v26.6.11: seconds only (the 3-frame floor of missDropFrames went)
                    if gone and not drop and c["reviveS"] > 0:  # kept (unseen in the output) for re-identification
                        del self.tracks[tr.id]
                        if tr.tid is not None and self.link.get(tr.tid) == tr.id:
                            del self.link[tr.tid]
                        tr.dead_t = t
                        self.dead[tr.id] = tr
                        continue
                    drop = drop or gone
            else:
                tr.state, tr.miss, tr.miss_t0 = "seen", 0, None
            if drop:
                tr.state = "dropped"
            out.append(self._json(tr, t, fwd, right, M))
            out_trs.append((tr, fwd, right))
            if drop:
                del self.tracks[tr.id]
                if tr.tid is not None and self.link.get(tr.tid) == tr.id:
                    del self.link[tr.tid]
        for tr in expired:  # gave up waiting for a re-identification: reported once as dropped
            fwd, right = M.T @ np.array([tr.x[0] - x0, tr.x[1] - y0])
            tr.state = "dropped"
            out.append(self._json(tr, t, float(fwd), float(right), M))
            out_trs.append((tr, float(fwd), float(right)))
        if not self._track_state:
            out.sort(key=lambda d: (d["fwd"] ** 2 + d["right"] ** 2))
            return out[: int(c["maxTracksOut"])]
        order = sorted(range(len(out)), key=lambda k: (out[k]["fwd"] ** 2 + out[k]["right"] ** 2))[
            : int(c["maxTracksOut"])
        ]
        kept = [out[k] for k in order]
        kept_trs = [out_trs[k] for k in order]
        idx, xs, bases = self._pred_inputs(kept_trs, t, M, kinds)
        if self.collect_pred is not None and idx:
            self.collect_pred(t, [kept_trs[k][0] for k in idx], xs, bases)
        if self.head is not None:
            self._apply_learned(kept, kept_trs, idx, xs, bases)
        return kept

    def lookup(self, tid: int, t: float) -> dict[str, Any] | None:
        """(v26.2.11, map mode / predictive speech) The world track an image track belongs to, predicted to time ``t`` on its constant
        velocity: {x, y, vx, vy, trusted, state, static, promoted, seenS} or None. ``trusted`` = the output flag as of its last update."""
        wn = self.link.get(tid)
        tr = self.tracks.get(wn) if wn is not None else None
        if tr is None:
            return None
        c = self.cfg
        dt = max(0.0, t - tr.t)
        sig, vsig = eig_radius(tr.P[:2, :2]), eig_radius(tr.P[2:4, 2:4])
        trusted = bool(
            tr.seen_s >= c["trustMinS"]
            and sig <= c["trustMaxSigmaM"]
            and vsig <= c["trustMaxSpeedSigmaMps"]
            and tr.state != "dropped"
        )
        return {
            "x": float(tr.x[0] + tr.x[2] * dt),
            "y": float(tr.x[1] + tr.x[3] * dt),
            "vx": float(tr.x[2]),
            "vy": float(tr.x[3]),
            "trusted": trusted,
            "state": tr.state,
            "static": bool(tr.static),
            "promoted": bool(tr.promoted),
            "seenS": float(tr.seen_s),
            "id": f"W{tr.id}",
        }

    def _take(self, tr: WT, m: dict[str, Any], z: FloatArr, R: FloatArr, t: float) -> None:
        tr.innov = float(
            np.hypot(*(z - tr.x[:2]))
        )  # predicted vs measured position (the re-acquisition error after a gap)
        tr.ivs.append((t, z - tr.x[:2]))
        del tr.ivs[:-12]
        self._update(tr, z, R)
        c = self.cfg
        tr.seen_s += min(max(t - tr.last_seen, 0.0), 0.5)
        tr.seen_now, tr.last_seen, tr.miss, tr.state, tr.miss_t0 = True, t, 0, "seen", None
        tr.cls, tr.group = m["cls"], m["group"]
        tr.last_z = (float(z[0]), float(z[1]))
        if m.get("bboxH"):
            tr.bbox_h = float(m["bboxH"])
        if (
            c["moverPromoteMps"] > 0
            and m["static"]
            and not tr.promoted
            and math.hypot(tr.x[2], tr.x[3]) > c["moverPromoteMps"]
        ):
            tr.prom_t0 = t if tr.prom_t0 is None else tr.prom_t0
            if t - tr.prom_t0 >= c["moverPromoteS"]:
                tr.promoted = True
        elif not tr.promoted:
            tr.prom_t0 = None
        tr.static = bool(m["static"]) and not tr.promoted
        tr.tid = m["tid"]
        if m["tid"] not in tr.images:
            tr.images.append(m["tid"])

    # ------------------------------------------------------------------ learned head (v26.4.6)
    def _note_pose(self, t: float, th: float) -> None:
        """The ego turn rate (deg/s) over the last second of heading."""
        self.pose_hist.append((t, th))
        while len(self.pose_hist) > 1 and t - self.pose_hist[0][0] > 1.0:
            del self.pose_hist[0]
        t0, th0 = self.pose_hist[0]
        dth = (th - th0 + 180.0) % 360.0 - 180.0
        self.turn_dps = dth / (t - t0) if t - t0 > 1e-6 else 0.0

    def _pair_rows(
        self, pending: list[tuple[dict[str, Any], FloatArr, FloatArr]], cands: list[WT], t: float, M: FloatArr
    ) -> list[tuple[int, WT, float, list[float]]]:
        """``(pending index, track, Mahalanobis d2, pair features)`` of every same-family pair inside the loose pre-gate."""
        pre = float(self.cfg["assocPreGateChi2"]) or (self.head.pre_gate if self.head is not None else 40.0)
        rows: list[tuple[int, WT, float, list[float]]] = []
        for i, (m, z, R) in enumerate(pending):
            rng = math.hypot(m["fwd"], m["right"])
            for tr in cands:
                if tr.family != m["family"]:
                    continue
                Rx = self._Rx(tr, z, R, t)
                d2 = self._maha(tr, z, Rx)
                if d2 > pre:
                    continue
                S = M.T @ (tr.P[:2, :2] + Rx) @ M
                de = M.T @ (z - tr.x[:2])
                ratio = m["bboxH"] / tr.bbox_h if m.get("bboxH") and tr.bbox_h else None
                f = learned.pair_features(
                    d_ego=(float(de[0]), float(de[1])),
                    s_ego=(math.sqrt(max(float(S[0, 0]), 0.0)), math.sqrt(max(float(S[1, 1]), 0.0))),
                    maha=d2,
                    gap_s=t - tr.last_seen,
                    class_match=tr.cls == m["cls"],
                    tr_static=bool(tr.static),
                    m_static=bool(m["static"]),
                    bbox_ratio=ratio,
                    tr_age_s=t - tr.t0,
                    tr_seen_s=tr.seen_s,
                    tr_speed=math.hypot(tr.x[2], tr.x[3]),
                    tr_speed_sigma=eig_radius(tr.P[2:4, 2:4]),
                    promoted=tr.promoted,
                    depth=bool(m["depth"]),
                    m_range=rng,
                    tr_sigma=eig_radius(tr.P[:2, :2]),
                    dead=tr.id in self.dead,
                    ego_speed=self.ego_speed,
                    dist_last=math.hypot(z[0] - tr.last_z[0], z[1] - tr.last_z[1]) if tr.last_z is not None else 0.0,
                    family=m["family"],
                )
                rows.append((i, tr, d2, f))
        by_m: dict[int, list[float]] = {}
        by_t: dict[int, list[float]] = {}
        for i, tr, d2, _f in rows:
            by_m.setdefault(i, []).append(d2)
            by_t.setdefault(tr.id, []).append(d2)
        for _i, (i, tr, d2, f) in enumerate(rows):
            f.extend(learned.compete_features(d2, by_m[i], by_t[tr.id]))
        return rows

    def _assign_learned(
        self, pending: list[tuple[dict[str, Any], FloatArr, FloatArr]], cands: list[WT], t: float, M: FloatArr
    ) -> dict[int, WT]:
        """One-to-one re-identification by the learned pair probability (cost -log p, pairs under ``assocMinP`` are out)."""
        assert self.head is not None
        rows = self._pair_rows(pending, cands, t, M)
        if not rows:
            return {}
        p = self.head.assoc_prob(np.asarray([r[3] for r in rows], dtype=np.float32))
        min_p = float(self.cfg["assocMinP"]) or self.head.assoc_min_p
        pairs = sorted(
            ((-math.log(max(float(pk), 1e-12)), r[0], r[1].id) for pk, r in zip(p, rows, strict=True) if pk >= min_p)
        )
        by_id = {tr.id: tr for tr in cands}
        used_m: set[int] = set()
        used_t: set[int] = set()
        assign: dict[int, WT] = {}
        for _, i, wid in pairs:
            if i in used_m or wid in used_t:
                continue
            used_m.add(i)
            used_t.add(wid)
            assign[i] = by_id[wid]
        return assign

    def _pred_inputs(
        self, trs: list[tuple[WT, float, float]], t: float, M: FloatArr, kinds: npt.NDArray[np.uint8] | None
    ) -> tuple[list[int], npt.NDArray[np.float32], npt.NDArray[np.float32]]:
        """``(indices into trs, features (n, PRED_DIM), constant-velocity baselines (n, 6))`` of the tracks that get a prediction."""
        idx = [k for k, (tr, _f, _r) in enumerate(trs) if tr.state != "dropped" and tr.hist]
        if not idx:
            return idx, np.zeros((0, learned.PRED_DIM), np.float32), np.zeros((0, 6), np.float32)
        n = len(idx)
        lags = np.asarray(learned.LAGS_S)
        lag_disp = np.empty((n, len(lags), 2))
        lag_ok = np.empty((n, len(lags)), dtype=bool)
        pos = np.empty((n, 2))
        vel = np.empty((n, 2))
        cols = np.empty((n, 7))  # sigma, vel sigma, static, promoted, seen_s, unseen_s, seen_now
        fam = np.empty(n, dtype=np.intp)
        for j, k in enumerate(idx):
            tr, fwd, right = trs[k]
            h = np.asarray(tr.hist)
            at = t - lags
            lag_disp[j] = tr.x[:2] - np.stack(
                [np.interp(at, h[:, 0], h[:, 1]), np.interp(at, h[:, 0], h[:, 2])], axis=1
            )
            lag_ok[j] = h[0, 0] <= at + 1e-6
            pos[j] = fwd, right
            vel[j] = tr.x[2:4]
            cols[j] = (
                eig_radius(tr.P[:2, :2]),
                eig_radius(tr.P[2:4, 2:4]),
                tr.static,
                tr.promoted,
                tr.seen_s,
                0.0 if tr.seen_now else t - tr.last_seen,
                tr.seen_now,
            )
            fam[j] = learned.family_index(tr.family)
        patch = learned.patch_batch(kinds, pos[:, 0], pos[:, 1])
        xs, bases = learned.track_features(
            lag_disp=lag_disp @ M,  # rows (dx, dy) -> M.T @ (dx, dy): (fwd, right)
            lag_ok=lag_ok,
            pos=pos,
            vel_ego=vel @ M,
            sigma=cols[:, 0],
            vel_sigma=cols[:, 1],
            static=cols[:, 2],
            promoted=cols[:, 3],
            ego_speed=self.ego_speed,
            ego_turn_dps=self.turn_dps,
            seen_s=cols[:, 4],
            unseen_s=cols[:, 5],
            seen_now=cols[:, 6],
            family=fam,
            patch=patch,
        )
        return idx, xs, bases

    def _apply_learned(
        self,
        rows: list[dict[str, Any]],
        trs: list[tuple[WT, float, float]],
        idx: list[int],
        xs: npt.NDArray[np.float32],
        bases: npt.NDArray[np.float32],
    ) -> None:
        """Predicted path of every output track: ``predPath`` and the path fields (cpa, ttc, onCourse) read it."""
        assert self.head is not None
        c = self.cfg
        for row in rows:
            row["predPath"] = None
        if not idx:
            return
        disp, sig = self.head.predict(xs, bases)
        for j, k in enumerate(idx):
            _tr, fwd, right = trs[k]
            cpa, ts, on, ttc = learned.path_metrics(
                fwd, right, disp[j], self.ego_speed, self.half, c["itemRadiusM"], c["horizonS"], interval
            )
            row = rows[k]
            row["cpaM"], row["cpaS"], row["onCourse"] = round(cpa, 2), round(ts, 2), bool(on)
            row["ttcS"] = None if ttc is None else round(ttc, 2)
            row["predPath"] = [
                {
                    "s": s,
                    "fwd": round(float(fwd + disp[j, h, 0]), 2),
                    "right": round(float(right + disp[j, h, 1]), 2),
                    "sigmaM": round(float(sig[j, h]), 2),
                }
                for h, s in enumerate(learned.HORIZONS_S)
            ]

    # ------------------------------------------------------------------ path test and output
    def _json(self, tr: WT, t: float, fwd: float, right: float, M: FloatArr) -> dict[str, Any]:
        c = self.cfg
        v_ego = M.T @ tr.x[2:4]  # world velocity in the ego frame (fwd, right)
        vf, vr = float(v_ego[0]) - self.ego_speed, float(v_ego[1])
        speed = math.hypot(tr.x[2], tr.x[3])
        vv = vf * vf + vr * vr
        ts = 0.0 if vv < 1e-9 else min(max(-(fwd * vf + right * vr) / vv, 0.0), c["horizonS"])
        cpa = math.hypot(fwd + vf * ts, right + vr * ts)
        on = cpa <= self.half and ts > 0
        ttc = None
        if on:
            ri = c["itemRadiusM"]
            a = interval(0.0, c["horizonS"], fwd, vf, -ri, ri)
            if a is not None:
                b = interval(a[0], a[1], right, vr, -self.half, self.half)
                if b is not None:
                    ttc = b[0]
        rel_h = None if math.sqrt(vv) < 0.05 else math.degrees(math.atan2(vr, vf))
        head = None if speed < 0.05 else math.degrees(math.atan2(tr.x[2], tr.x[3]))
        r2: Callable[[Any], float | None] = lambda v: None if v is None else round(float(v), 2)  # noqa: E731
        sig = eig_radius(tr.P[:2, :2])
        vsig = eig_radius(tr.P[2:4, 2:4])
        trusted = bool(
            tr.seen_s >= c["trustMinS"]
            and sig <= c["trustMaxSigmaM"]
            and vsig <= c["trustMaxSpeedSigmaMps"]
            and tr.state != "dropped"
        )
        return {
            "id": f"W{tr.id}",
            "class": tr.cls,
            "family": tr.family,
            "group": tr.group,
            "staticLike": bool(tr.static),
            "state": tr.state,
            "imageTracks": list(tr.images),
            "trackId": tr.tid if tr.seen_now else None,
            "x": r2(tr.x[0]),
            "y": r2(tr.x[1]),
            "vx": r2(tr.x[2]),
            "vy": r2(tr.x[3]),
            "fwd": r2(fwd),
            "right": r2(right),
            "speedMps": r2(speed),
            "headingDeg": None if head is None else round(head, 1),
            "relHeadingDeg": None if rel_h is None else round(rel_h, 1),
            "sigmaM": r2(eig_radius(tr.P[:2, :2])),
            "cpaM": r2(cpa),
            "cpaS": r2(ts),
            "onCourse": bool(on),
            "ttcS": r2(ttc),
            "innovM": r2(tr.innov),
            "trusted": trusted,
            "speedSigmaMps": r2(vsig),
            "seenS": r2(tr.seen_s),
            "promoted": bool(tr.promoted),
            "age": r2(t - tr.t0),
            "unseenS": r2(0.0 if tr.seen_now else t - tr.last_seen),
        }
