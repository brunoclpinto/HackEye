"""Score collision-course decisions against the offline course labels (v26.4.7 S1).

    tools/tracking/course_eval.sh [--split test val train] [--rec ...] [--json out.json] [--per-rec]
    python tools/tracking/course_eval.py --hazards <collision dir with hazards.json + worldmap.npz> --labels FILE.npz

The truth is ``engine.tracking.course``: for each labelled *mover* object (not static) and frame, whether the object's smoothed
future path comes within ``beepLateralM`` (0.9 m) of the user's path within ``courseMaxSeconds`` (8 s). Two truths:
``real`` (the reference pose's real future path) and ``straight`` (the user walking straight on at the current speed).
Frames whose horizon is not covered by the object path (and show no course) are *censored* and not scored; ``--min-cover-s``
lowers the cover needed (default: all 8 s).

Decisions, scored on the frames where the object is observed (``sObserved``), a frame without a decision counts as "no":

* ``image``: the pass's per-item ``collision`` flag of the hazard rows of the object's image tracks (``hCollision`` of an obs
  file written since v26.4.7). An older obs-v1 file has no such field: the flag is replayed from its hazard rows (``role`` is
  ``danger``, ``moving`` True, and ``roles.on_collision_course`` on the closing speed and sideways speed from 1 s of the
  track's own distance / lateral history). That is a proxy and the JSON says so (``imageSource``).
* ``imageDanger``: the upper bound of the image decision, any mover row with ``role == danger`` (collision or not).
* ``world``: the world tracks' ``onCourse`` (obs ``wOnCourse``; recomputed from the world track and the Lab pose for older
  files, the same constant-velocity test as ``engine.worldtracks``); ``worldTrusted`` only rows of trusted tracks.
  A world track belongs to the object holding most of its seen frames (as ``track_eval.py``; < 3 labelled seen frames: ignored).

Metrics per truth: per-frame precision / recall / F1; per episode (a run of true frames, merged over gaps of 1 frame, >= 3 frames):
hit = a decision inside it, ``latencyS`` = first decision minus episode start, ``warnS`` = first decision to the closest approach;
false beeps per minute = decision runs without any true frame; per distance band (range of the object in the reference ego frame).
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
import track_eval  # noqa: E402

from engine.tracking import course as course_mod  # noqa: E402

BANDS_M = track_eval.BANDS_M
SPLITS = track_eval.SPLITS
MIN_EPISODE_FRAMES = 3
ROLES_DEFAULTS = {
    "courseMinClosingMps": 0.2,
    "lateralVelDeadbandMps": 2.0,
    "lateralVelMaxMps": 8.0,
    "courseMaxSeconds": 8.0,
    "beepLateralM": 0.9,
}
SMOOTH_S = 1.0
DECISIONS = ("image", "imageDanger", "world", "worldTrusted")


# ----------------------------------------------------------------------------------------------------- decisions


def image_course_flag(closing: float, dist: float, lat: float, lat_vel: float, roles: dict[str, float]) -> bool:
    """``roles.on_collision_course`` on plain numbers (``course`` + the lateral dead band of ``sideways_mps``)."""
    if not np.isfinite(closing) or closing < roles["courseMinClosingMps"]:
        return False
    t_meet = dist / closing
    v = 0.0
    if np.isfinite(lat_vel) and abs(lat_vel) >= roles["lateralVelDeadbandMps"]:
        v = max(-roles["lateralVelMaxMps"], min(roles["lateralVelMaxMps"], lat_vel))
    return bool(t_meet <= roles["courseMaxSeconds"] and abs(lat + v * t_meet) <= roles["beepLateralM"])


def _slope(t: np.ndarray, y: np.ndarray) -> float:
    ok = np.isfinite(y)
    if ok.sum() < 3 or np.ptp(t[ok]) < 0.3:
        return float("nan")
    return float(np.polyfit(t[ok], y[ok], 1)[0])


def replay_collision(obs: dict[str, Any], roles: dict[str, float]) -> np.ndarray:
    """Proxy for the pass's ``collision`` flag of mover rows, for obs files without ``hCollision`` (see the module doc)."""
    frame_t = np.asarray(obs["t"], dtype=np.float64)
    hf = np.asarray(obs["hFrame"]).astype(np.int64)
    ht = frame_t[hf]
    dist = np.asarray(obs["hDistance"], dtype=np.float64)
    lat = np.asarray(obs["hLateral"], dtype=np.float64)
    out = np.zeros(len(hf), dtype=bool)
    cand = (
        (np.asarray(obs["hRole"]) == "danger")
        & (np.asarray(obs["hMoving"]) == 1)
        & (np.asarray(obs["hGroup"]) == "moving")
    )
    track = np.asarray(obs["hTrack"]).astype(np.int64)
    for tr in np.unique(track[cand]):
        rows = np.flatnonzero(track == tr)
        rows = rows[np.argsort(hf[rows], kind="stable")]
        for i in rows:
            if not cand[i]:
                continue
            win = rows[(ht[rows] <= ht[i]) & (ht[rows] >= ht[i] - SMOOTH_S)]
            closing = -_slope(ht[win], dist[win])
            lat_vel = _slope(ht[win], lat[win])
            out[i] = image_course_flag(closing, float(dist[i]), float(lat[i]), lat_vel, roles)
    return out


def ego_speed_of(obs: dict[str, Any]) -> np.ndarray:
    """Ego speed per frame: ``egoSpeed`` where finite, else from the Lab pose over +- 0.5 s."""
    t = np.asarray(obs["t"], dtype=np.float64)
    pose = np.asarray(obs["pose"], dtype=np.float64)
    lo = np.searchsorted(t, t - 0.5)
    hi = np.minimum(np.searchsorted(t, t + 0.5), len(t) - 1)
    dt = np.maximum(t[hi] - t[lo], 1e-6)
    pose_speed = np.hypot(pose[hi, 0] - pose[lo, 0], pose[hi, 1] - pose[lo, 1]) / dt
    speed = np.asarray(obs["egoSpeed"], dtype=np.float64)
    return np.where(np.isfinite(speed), speed, pose_speed)


def world_on_course(obs: dict[str, Any], half_m: float, horizon_s: float) -> np.ndarray:
    """Recompute ``engine.worldtracks`` ``onCourse`` (constant velocity, the user straight on at the ego speed)."""
    wf = np.asarray(obs["wFrame"]).astype(np.int64)
    pose = np.asarray(obs["pose"], dtype=np.float64)
    vf, vr = track_eval.lab_ego(
        np.asarray(obs["wVx"], dtype=np.float64), np.asarray(obs["wVy"], dtype=np.float64), pose[wf, 2]
    )
    vf = vf - ego_speed_of(obs)[wf]
    fwd, right = np.asarray(obs["wFwd"], dtype=np.float64), np.asarray(obs["wRight"], dtype=np.float64)
    vv = vf * vf + vr * vr
    with np.errstate(divide="ignore", invalid="ignore"):
        ts = np.where(vv < 1e-9, 0.0, np.clip(-(fwd * vf + right * vr) / np.where(vv < 1e-9, 1.0, vv), 0.0, horizon_s))
    cpa = np.hypot(fwd + vf * ts, right + vr * ts)
    return np.asarray((cpa <= half_m) & (ts > 0), dtype=bool)


def match_world_tracks(obs: dict[str, Any], lab: track_eval.Labels, min_seen: int) -> np.ndarray:
    """Per world-track row the label object its track is matched to (-1: none), as ``track_eval``."""
    wf = np.asarray(obs["wFrame"]).astype(np.int64)
    out = np.full(len(wf), -1, dtype=np.int64)
    if not len(wf):
        return out
    _, inv = np.unique(np.asarray(obs["wId"]).astype(str), return_inverse=True)
    order = np.argsort(inv, kind="stable")
    for rows in np.split(order, np.flatnonzero(np.diff(inv[order])) + 1):
        seen = [i for i in rows if obs["wState"][i] == "seen" and obs["wTrack"][i] >= 0]
        objs = np.array([lab.obj_of(int(obs["wTrack"][i]), int(wf[i])) for i in seen], dtype=np.int64)
        objs = objs[objs >= 0]
        if len(objs) >= min_seen:
            out[rows] = Counter(objs.tolist()).most_common(1)[0][0]
    return out


def decisions_of(
    obs: dict[str, Any], lab: track_eval.Labels, roles: dict[str, float], half_m: float, horizon_s: float, min_seen: int
) -> tuple[dict[str, np.ndarray], str]:
    """Boolean decision per label state row for every entry of ``DECISIONS``; and where the image flag came from."""
    n = len(lab.z["sObj"])
    dec = {k: np.zeros(n, dtype=bool) for k in DECISIONS}
    mover_obj = ~lab.static
    hf = np.asarray(obs["hFrame"]).astype(np.int64)
    if "hCollision" in obs:
        coll, source = np.asarray(obs["hCollision"]) > 0, "obs hCollision"
    else:
        coll, source = replay_collision(obs, roles), "replay from hazard rows (proxy)"
    danger = np.asarray(obs["hRole"]) == "danger"
    htr = np.asarray(obs["hTrack"]).astype(np.int64)
    for i in range(len(hf)):
        if htr[i] < 0 or not (coll[i] or danger[i]):
            continue
        o = lab.obj_of(int(htr[i]), int(hf[i]))
        if o < 0 or not mover_obj[o]:
            continue
        r = lab.rows_at(np.array([o]), np.array([hf[i]]))[0]
        if r >= 0:
            dec["image"][r] |= bool(coll[i])
            dec["imageDanger"][r] |= bool(danger[i])
    if len(obs["wFrame"]):
        on = np.asarray(obs["wOnCourse"]) > 0 if "wOnCourse" in obs else world_on_course(obs, half_m, horizon_s)
        match = match_world_tracks(obs, lab, min_seen)
        trusted = (np.asarray(obs["wFlags"]) & 2) > 0
        wf = np.asarray(obs["wFrame"]).astype(np.int64)
        for i in np.flatnonzero((match >= 0) & on):
            o = int(match[i])
            if not mover_obj[o]:
                continue
            r = lab.rows_at(np.array([o]), np.array([wf[i]]))[0]
            if r >= 0:
                dec["world"][r] = True
                dec["worldTrusted"][r] |= bool(trusted[i])
    return dec, source


# ----------------------------------------------------------------------------------------------------- scoring


class Pool:
    """Pooled counts of one decision source against one truth over recordings."""

    def __init__(self) -> None:
        self.tp = self.fp = self.fn = self.tn = 0
        self.minutes = 0.0
        self.band = {b: [0, 0, 0] for b in range(len(BANDS_M))}  # tp, fp, fn
        self.ep_total = self.ep_hit = 0
        self.latency: list[float] = []
        self.warn: list[float] = []
        self.runs = self.false_runs = 0

    def add(
        self,
        truth: np.ndarray,
        valid: np.ndarray,
        dec: np.ndarray,
        scored: np.ndarray,
        obj_rows: list[np.ndarray],
        t: np.ndarray,
        closest_s: np.ndarray,
        rng: np.ndarray,
    ) -> None:
        m = scored & valid
        self.tp += int((m & truth & dec).sum())
        self.fp += int((m & ~truth & dec).sum())
        self.fn += int((m & truth & ~dec).sum())
        self.tn += int((m & ~truth & ~dec).sum())
        band = np.searchsorted(BANDS_M, rng, side="right") - 1
        for b in self.band:
            mb = m & (band == b)
            self.band[b][0] += int((mb & truth & dec).sum())
            self.band[b][1] += int((mb & ~truth & dec).sum())
            self.band[b][2] += int((mb & truth & ~dec).sum())
        for rows in obj_rows:
            tr = truth[rows] & valid[rows]
            for a, b in course_mod.episodes(tr, max_gap=1):
                if (b - a + 1) < MIN_EPISODE_FRAMES or not scored[rows[a : b + 1]].any():
                    continue
                self.ep_total += 1
                hits = np.flatnonzero(dec[rows[a : b + 1]]) + a
                if len(hits):
                    self.ep_hit += 1
                    self.latency.append(float(t[rows[hits[0]]] - t[rows[a]]))
                    cs = closest_s[rows[hits[0]]]
                    if np.isfinite(cs):
                        self.warn.append(float(cs))
            d = dec[rows] & scored[rows]
            for a, b in course_mod.episodes(d, max_gap=1):
                seg = slice(a, b + 1)
                if not (valid[rows][seg]).any():
                    continue
                self.runs += 1
                self.false_runs += int(not (truth[rows][seg] & valid[rows][seg]).any())

    def summary(self) -> dict[str, Any]:
        def pr(tp: int, fp: int, fn: int) -> dict[str, Any]:
            p = tp / (tp + fp) if tp + fp else None
            r = tp / (tp + fn) if tp + fn else None
            f1 = 2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else None
            return {"tp": tp, "fp": fp, "fn": fn, "precision": _r(p), "recall": _r(r), "f1": _r(f1)}

        return {
            "frames": {**pr(self.tp, self.fp, self.fn), "scored": self.tp + self.fp + self.fn + self.tn},
            "episodes": {
                "n": self.ep_total,
                "hit": self.ep_hit,
                "recall": _r(self.ep_hit / self.ep_total) if self.ep_total else None,
                "latencyS": {"median": track_eval.q(self.latency, 50), "p90": track_eval.q(self.latency, 90)},
                "warnS": {"median": track_eval.q(self.warn, 50), "p10": track_eval.q(self.warn, 10)},
            },
            "decisionRuns": {"n": self.runs, "false": self.false_runs},
            "falseBeepsPerMin": _r(self.false_runs / self.minutes) if self.minutes else None,
            "bands": [{"band": track_eval.band_name(b), **pr(*v)} for b, v in self.band.items()],
        }


def _r(v: float | None) -> float | None:
    return None if v is None else round(float(v), 3)


class Acc:
    """Pooled scores of the recordings of one split."""

    def __init__(self, min_seen: int = 3, min_cover_s: float | None = None) -> None:
        self.min_seen = min_seen
        self.min_cover_s = min_cover_s
        self.pools = {(d, tr): Pool() for d in DECISIONS for tr in ("real", "straight")}
        self.minutes = 0.0
        self.movers = 0
        self.rows = {
            "moverRows": 0,
            "observed": 0,
            "validReal": 0,
            "trueReal": 0,
            "validStraight": 0,
            "trueStraight": 0,
        }
        self.image_source = ""

    def add(
        self,
        obs: dict[str, Any],
        lab: track_eval.Labels,
        ref_t: np.ndarray,
        ref_xy: np.ndarray,
        roles: dict[str, float],
        half_m: float,
        horizon_s: float,
    ) -> None:
        cfg = course_mod.CourseConfig(
            horizon_s=roles["courseMaxSeconds"], beep_lateral_m=roles["beepLateralM"], min_cover_s=self.min_cover_s
        )
        cs = course_mod.build_course(lab.z, ref_t, ref_xy, cfg)
        dec, self.image_source = decisions_of(obs, lab, roles, half_m, horizon_s, self.min_seen)
        t = lab.frame_t[lab.z["sFrame"]]
        minutes = float(lab.frame_t[-1] - lab.frame_t[0]) / 60.0 if len(lab.frame_t) > 1 else 0.0
        self.minutes += minutes
        mover = np.asarray(cs["isMover"], dtype=bool)
        observed = np.asarray(lab.z["sObserved"], dtype=bool)
        scored = mover & observed
        s_obj = lab.z["sObj"]
        bounds = np.flatnonzero(np.diff(s_obj)) + 1
        obj_rows = [r for r in np.split(np.arange(len(s_obj)), bounds) if len(r) and mover[r[0]]]
        self.movers += len(obj_rows)
        rng = np.hypot(lab.z["sFwd"], lab.z["sRight"]).astype(np.float64)
        truths = {
            "real": (np.asarray(cs["cCourse"], dtype=bool), np.asarray(cs["cValid"], dtype=bool)),
            "straight": (np.asarray(cs["cStraightCourse"], dtype=bool), np.asarray(cs["cStraightValid"], dtype=bool)),
        }
        self.rows["moverRows"] += int(mover.sum())
        self.rows["observed"] += int(scored.sum())
        for name, (tr, va) in truths.items():
            cap = name.capitalize()
            self.rows[f"valid{cap}"] += int((scored & va).sum())
            self.rows[f"true{cap}"] += int((scored & va & tr).sum())
            closest = np.asarray(cs["cClosestS" if name == "real" else "cStraightS"], dtype=np.float64)
            for d in DECISIONS:
                pool = self.pools[(d, name)]
                pool.minutes += minutes
                pool.add(tr, va, dec[d], scored, obj_rows, t, closest, rng)

    def summary(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "minutes": round(self.minutes, 2),
            "moverObjects": self.movers,
            "rows": self.rows,
            "imageSource": self.image_source,
        }
        for tr in ("real", "straight"):
            out[tr] = {d: self.pools[(d, tr)].summary() for d in DECISIONS}
        return out


# ----------------------------------------------------------------------------------------------------- CLI


def load_roles(path: Path | None) -> dict[str, float]:
    roles = dict(ROLES_DEFAULTS)
    if path and path.exists():
        doc = json.loads(path.read_text()).get("roles", {})
        roles.update({k: float(doc[k]) for k in roles if k in doc})
    return roles


def load_reference(ref_dir: Path, rec: str) -> tuple[np.ndarray, np.ndarray]:
    with np.load(ref_dir / rec / "reference" / "track.npz") as z:
        return np.asarray(z["t"], dtype=np.float64), np.asarray(z["xy"], dtype=np.float64)


def score_recording(acc: Acc, obs_path: Path, labels_path: Path, ref_dir: Path, roles: dict[str, float]) -> None:
    obs = track_eval.load_obs(obs_path)
    lab = track_eval.load_labels(labels_path)
    rec = json.loads(str(lab.z["meta"]))["recording"]
    meta = json.loads(str(obs["meta"])) if "meta" in obs else {}
    lane = float(meta.get("settings", {}).get("laneHalfWidthM", 0.6))
    wt = meta.get("worldTracksSettings", {})
    half = lane + float(wt.get("itemRadiusM", 0.3))
    acc.add(obs, lab, *load_reference(ref_dir, rec), roles, half, float(wt.get("horizonS", 8.0)))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--obs-dir", type=Path, default=Path("/tracking/obs-v1"))
    ap.add_argument("--labels-dir", type=Path, default=Path("/tracking/labels-v1"))
    ap.add_argument("--reference-dir", type=Path, default=Path("/reference"))
    ap.add_argument("--config", type=Path, default=Path("/cfg/collision.json"), help="collision.json (its roles block)")
    ap.add_argument("--split", nargs="*", default=None)
    ap.add_argument("--rec", nargs="*")
    ap.add_argument("--hazards", type=Path, help="a collision dir (hazards.json + worldmap.npz) instead of obs-dir")
    ap.add_argument("--labels", type=Path, help="the labels file for --hazards")
    ap.add_argument("--min-seen", type=int, default=3)
    ap.add_argument(
        "--min-cover-s",
        type=float,
        default=None,
        help="a no-course frame needs this much future path (default: the 8 s horizon)",
    )
    ap.add_argument("--json", type=Path)
    ap.add_argument("--per-rec", action="store_true")
    a = ap.parse_args(argv)
    roles = load_roles(a.config)
    result: dict[str, Any] = {"roles": roles}
    if a.hazards:
        if not a.labels:
            ap.error("--hazards needs --labels")
        acc = Acc(a.min_seen, a.min_cover_s)
        score_recording(acc, a.hazards, a.labels, a.reference_dir, roles)
        result["run"] = acc.summary()
    else:
        man = json.loads((a.labels_dir / "manifest.json").read_text())
        groups: dict[str, list[str]] = {}
        if a.rec:
            groups["rec"] = list(a.rec)
        for s in a.split or ([] if a.rec else list(SPLITS)):
            groups[s] = list(man["split"][s])
        for name, recs in groups.items():
            acc = Acc(a.min_seen, a.min_cover_s)
            for rec in recs:
                args = (a.obs_dir / f"{rec}.npz", a.labels_dir / f"{rec}.npz", a.reference_dir, roles)
                score_recording(acc, *args)
                if a.per_rec:
                    one = Acc(a.min_seen, a.min_cover_s)
                    score_recording(one, *args)
                    result.setdefault("perRecording", {})[rec] = one.summary()
            result[name] = {"recordings": recs, **acc.summary()}
    text = json.dumps(result, indent=1)
    print(text)
    if a.json:
        a.json.write_text(text + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
