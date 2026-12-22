"""v26.5.20 (W3): the LiDAR hindsight distance truth of the c1 hazards, from the HKM26.1 D0 labels.

Each recording's hazards (default run, collision c1) get a distance T taken from the D0 depth labels
(``~/media/hackeye-models/learned/depth/<rec>/labels/blk_*.npz``: tier 1 = the frame's own LiDAR, tier 2 = the static map of the past
5 s + next 25 s of LiDAR, only on curated ``valid`` frames; ``meta.npz`` ``t`` = video time of each label frame):

- static (hazard group ``static``): median label depth (planar z, tier 1 + tier 2) of the lowest ``LOW_FRAC`` of the object's mask rows
  (the engine's own object-depth rows); a thin object (< ``THIN_PX`` label px wide) reads the ``THIN_PCT``-th percentile (near edge).
- feature (``feature``: curb, crosswalk, ...: lies on the ground): the HORIZONTAL ground distance of the same pixels (3D point, minus its
  component along the camera's gravity-up), as the engine reports it for a ground feature.
- mover (``moving``: person, rider, vehicle): tier 1 only (D0 masks movers out of tier 2), so <= ~8 m; the lowest 25 % rows, else the lowest 60 %. Beyond that, the same track's FUTURE
  tier-1 position back-propagated: the track's world position (D0 pose R, T) over its next observations is fitted with a constant velocity
  (first ``FUT_FIT_S`` s of observations, >= ``FUT_MIN_OBS`` observations over >= ``FUT_MIN_SPAN_S`` s, rms <= ``FUT_MAX_RMS_M``,
  contiguous track, speed <= ``FUT_MAX_SPEED``), extrapolated back at most ``FUT_HORIZON_S`` s to the hazard's time and read as the planar
  depth in that frame's camera. Otherwise no truth.

``src`` of a truth value: 1 = tier 1 pixels only, 2 = at least one tier-2 pixel in the median set, 3 = future back-propagation, 0 = none.
Run in a container that mounts the labels (``/depth``) and the Lab store (``/debug``), e.g. ``tools/ab/hindsight.py build --recs 0014,0021``.
Output ``/debug/lab/hindsight/<rec>.npz`` (arrays ``frame, tid, kind, c1, truth, src, cls``) and ``summary.json`` (coverage per band).
The pure helpers (``robust_depth``, ``fit_track``, ``coverage``) are unit-tested."""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any

import numpy as np

REC_DIR = {"0014": "Chest-left-iphone-0014", "0018": "Chest-right-iphone-0018", "0019": "Chest-right-iphone-0019",
           "0021": "Chest-right-iphone-0021"}
RUNS = {"0014": "e7e456d28792", "0018": "74ec7f10e647", "0019": "60e87345a7e2", "0021": "59f87e3efcdb"}
DEPTH = Path("/depth")
RUNS_DIR = Path("/debug/lab/runs")
OUT = Path("/debug/lab/hindsight")
LABEL_W, LABEL_H = 640, 360
LOW_FRAC = 0.25  # the engine's depthLowestRowsFrac
MOVER_FALLBACK_FRAC = 0.6  # a mover with too few tier-1 pixels in its lowest rows reads the lowest 60 % (an upright body is at one depth)
THIN_PX = 43  # 8 depth columns of 120 -> label px
THIN_PCT = 20.0
MIN_PX = 12
MIN_FRAC = 0.15  # of the lowest-rows mask pixels
MAX_T_M = 30.0
MAX_FRAME_GAP_S = 0.05
BANDS = ((0, 3), (3, 6), (6, 10), (10, 20), (20, 30))
KINDS = {"static": 0, "feature": 1, "moving": 2}
FUT_HORIZON_S = 3.0
FUT_FIT_S = 1.5
FUT_MIN_OBS = 4
FUT_MIN_SPAN_S = 0.6
FUT_MAX_RMS_M = 0.25
FUT_MAX_SPEED = 15.0
FUT_MAX_GAP_S = 0.5


# ---------------------------------------------------------------- pure helpers


def robust_depth(vals: np.ndarray, width_px: int, minimum: int = MIN_PX, area: int | None = None) -> float | None:
    """Median of the valid label depths (``vals``), the near ``THIN_PCT``-th percentile for a thin object; None when too few
    pixels (< ``minimum`` or < ``MIN_FRAC`` of ``area``, the lowest-rows mask pixel count)."""
    v = vals[np.isfinite(vals) & (vals > 0)]
    if v.size < minimum or (area is not None and v.size < MIN_FRAC * area):
        return None
    return float(np.percentile(v, THIN_PCT)) if width_px < THIN_PX else float(np.median(v))


def fit_track(obs: list[tuple[float, np.ndarray]]) -> tuple[np.ndarray, np.ndarray, float] | None:
    """Constant-velocity fit of (t, world xyz) observations: (position at the first t, velocity, rms residual) or None (fewer than
    ``FUT_MIN_OBS`` observations or a span under ``FUT_MIN_SPAN_S``)."""
    if len(obs) < FUT_MIN_OBS:
        return None
    t = np.array([o[0] for o in obs])
    p = np.stack([o[1] for o in obs])
    if t[-1] - t[0] < FUT_MIN_SPAN_S:
        return None
    a = np.stack([np.ones_like(t), t - t[0]], 1)
    coef, *_ = np.linalg.lstsq(a, p, rcond=None)
    res = p - a @ coef
    return coef[0], coef[1], float(math.sqrt((res**2).sum(1).mean()))


def band_of(d: float) -> str | None:
    for lo, hi in BANDS:
        if lo <= d < hi:
            return f"{lo}-{hi}"
    return None


def coverage(c1: np.ndarray, kind: np.ndarray, src: np.ndarray) -> dict[str, Any]:
    """Share of the hazards (per band of the c1 distance, static / feature / mover) that got a truth value, and the sources."""
    out: dict[str, Any] = {}
    for kn, kv in KINDS.items():
        for lo, hi in BANDS:
            sel = (kind == kv) & (c1 >= lo) & (c1 < hi)
            n = int(sel.sum())
            if n:
                out[f"{kn} {lo}-{hi}"] = {"n": n, "covered": round(float((src[sel] > 0).mean()), 4),
                                          "tier1": int((src[sel] == 1).sum()), "tier2": int((src[sel] == 2).sum()),
                                          "future": int((src[sel] == 3).sum())}
    return out


# ---------------------------------------------------------------- the build (needs the labels)


def _mask_of(h: dict[str, Any]) -> np.ndarray:
    import cv2

    m = np.zeros((LABEL_H, LABEL_W), np.uint8)
    poly = h.get("outlineFull") or h.get("outline")
    if poly and len(poly) >= 3:
        pts = np.array([[x * LABEL_W, y * LABEL_H] for x, y in poly], np.float32)
        cv2.fillPoly(m, [np.round(pts).astype(np.int32)], 1)
    if not m.any():
        b = h.get("bboxFull") or h["bbox"]
        x0, y0 = int(b[0] * LABEL_W), int(b[1] * LABEL_H)
        x1, y1 = max(x0 + 1, int(math.ceil(b[2] * LABEL_W))), max(y0 + 1, int(math.ceil(b[3] * LABEL_H)))
        m[max(0, y0):min(LABEL_H, y1), max(0, x0):min(LABEL_W, x1)] = 1
    return m


def _object_pixels(h: dict[str, Any], frac: float = LOW_FRAC) -> tuple[np.ndarray, np.ndarray, int, int] | None:
    """(rows, cols, width px, lowest-rows count) of the lowest ``frac`` of the mask rows (label px)."""
    rr, cc = np.nonzero(_mask_of(h))
    if rr.size == 0:
        return None
    hgt = int(rr.max() - rr.min() + 1)
    keep = rr >= rr.max() + 1 - max(1, int(math.ceil(frac * hgt)))
    width = int(cc.max() - cc.min() + 1)
    return rr[keep], cc[keep], width, int(keep.sum())


def build(rec: str, shift: int = 0, limit_frames: int | None = None) -> dict[str, Any]:
    """The truth arrays of one recording (``shift`` = label-frame offset, for the time-mapping check)."""
    d = DEPTH / REC_DIR[rec]
    meta = np.load(d / "meta.npz")
    mt = meta["t"]
    pose = np.load(d / "pose.npz")
    rot, trn = pose["R"], pose["T"]
    k = meta["k_rgb"] / 2.0
    up = meta["up_cam"]
    hz = json.loads((RUNS_DIR / RUNS[rec] / "collisions" / "c1" / "hazards.json").read_text())
    frames = hz["frames"][:limit_frames] if limit_frames else hz["frames"]
    # label frame row for each hazard frame time
    ft = np.array([f["t"] for f in frames])
    row = np.clip(np.searchsorted(mt, ft), 1, len(mt) - 1)
    row = np.where(np.abs(mt[row - 1] - ft) <= np.abs(mt[row] - ft), row - 1, row)
    gap = np.abs(mt[row] - ft)
    row = np.clip(row + shift, 0, len(mt) - 1)
    by_row: dict[int, list[int]] = {}
    for fi, r in enumerate(row):
        if gap[fi] <= MAX_FRAME_GAP_S:
            by_row.setdefault(int(r), []).append(fi)
    mover_obs: dict[Any, list[tuple[float, np.ndarray, int]]] = {}  # trackId -> (t, world xyz, frame idx) tier-1 observations
    hz_index: dict[tuple[int, Any], int] = {}
    cols: dict[str, list[Any]] = {k_: [] for k_ in ("frame", "tid", "kind", "c1", "truth", "src", "cls", "t")}
    n_blocks = len(list((d / "labels").glob("blk_*.npz")))
    for bi, f in enumerate(sorted((d / "labels").glob("blk_*.npz"))):
        z = np.load(f)
        ids = z["ids"]
        depth_cm, tier = z["depth_cm"], z["tier"]
        pos = {int(i): j for j, i in enumerate(ids)}
        for r, fis in by_row.items():
            if r not in pos:
                continue
            j = pos[r]
            dm = depth_cm[j].astype(np.float32) / 100.0
            tr = tier[j]
            fx, fy, cx, cy = k[r]
            for fi in fis:
                fr = frames[fi]
                for h in fr.get("hazards", []):
                    tid = h.get("trackId")
                    if tid is None or h.get("distanceM") is None:
                        continue
                    grp = h.get("group", "static")
                    kind = KINDS.get(grp, 0)
                    px = _object_pixels(h)
                    val: float | None = None
                    src = 0
                    for attempt in (0, 1):
                        if attempt == 1:
                            if grp != "moving" or val is not None:
                                break
                            px = _object_pixels(h, MOVER_FALLBACK_FRAC)
                        if px is None:
                            break
                        rr, cc, width, area = px
                        dv = dm[rr, cc]
                        tv = tr[rr, cc]
                        ok = dv > 0
                        if grp == "moving":
                            ok &= tv == 1
                        else:
                            ok &= tv >= 1
                        if grp == "feature":
                            x = (cc + 0.5 - cx) / fx * dv
                            y = (rr + 0.5 - cy) / fy * dv
                            p = np.stack([x, y, dv], 1)
                            hh = p @ up[r]
                            dv = np.sqrt(np.maximum((p**2).sum(1) - hh**2, 0.0))
                        vv = np.where(ok, dv, np.nan)
                        val = robust_depth(vv, width, MIN_PX, area)
                        if val is not None and val > MAX_T_M:
                            val = None
                        if val is not None:
                            src = 2 if bool(((tv == 2) & ok).any()) else 1
                        if grp == "moving" and val is not None:  # tier-1 observation of the track for the future back-propagation
                            xi = (cc[ok] + 0.5 - cx) / fx * dm[rr, cc][ok]
                            yi = (rr[ok] + 0.5 - cy) / fy * dm[rr, cc][ok]
                            pc = np.array([np.median(xi), np.median(yi), np.median(dm[rr, cc][ok])])
                            mover_obs.setdefault(tid, []).append((float(fr["t"]), rot[r] @ pc + trn[r], fi))
                    cols["frame"].append(int(fr["index"]))
                    cols["tid"].append(int(tid))
                    cols["kind"].append(kind)
                    cols["c1"].append(float(h["distanceM"]))
                    cols["truth"].append(float("nan") if val is None else val)
                    cols["src"].append(src)
                    cols["cls"].append(str(h.get("className")))
                    cols["t"].append(float(fr["t"]))
                    hz_index[(fi, tid)] = len(cols["frame"]) - 1
        if (bi + 1) % 10 == 0:
            print(rec, f"block {bi + 1}/{n_blocks}", flush=True)
    # future back-propagation for movers without a tier-1 truth
    fut = 0
    fidx_of_t = {fi: float(f["t"]) for fi, f in enumerate(frames)}
    present: dict[Any, set[int]] = {}
    for fi, f in enumerate(frames):
        for h in f.get("hazards", []):
            if h.get("trackId") is not None:
                present.setdefault(h["trackId"], set()).add(fi)
    tr_t = np.array([fidx_of_t[i] for i in range(len(frames))])
    for (fi, tid), n in list(hz_index.items()):
        if cols["kind"][n] != 2 or not math.isnan(cols["truth"][n]) or gap[fi] > MAX_FRAME_GAP_S:
            continue
        t0 = fidx_of_t[fi]
        obs = [o for o in mover_obs.get(tid, []) if t0 < o[0] <= t0 + FUT_HORIZON_S]
        if len(obs) < FUT_MIN_OBS:
            continue
        obs.sort(key=lambda o: o[0])
        first = obs[0][0]
        fit_obs = [(o[0], o[1]) for o in obs if o[0] <= first + FUT_FIT_S]
        # the track stays in the hazard list from t0 to its first observation (no gap above FUT_MAX_GAP_S)
        between = sorted(tr_t[i] for i in present.get(tid, ()) if t0 <= tr_t[i] <= first)
        if not between or any(b - a > FUT_MAX_GAP_S for a, b in zip(between, between[1:])) or between[0] - t0 > FUT_MAX_GAP_S:
            continue
        ft_ = fit_track(fit_obs)
        if ft_ is None:
            continue
        p0, vel, rms = ft_
        if rms > FUT_MAX_RMS_M or float(np.linalg.norm(vel)) > FUT_MAX_SPEED:
            continue
        pw = p0 + vel * (t0 - fit_obs[0][0])
        r = int(row[fi])
        pcam = rot[r].T @ (pw - trn[r])
        if pcam[2] <= 0.3 or pcam[2] > MAX_T_M:
            continue
        cols["truth"][n] = float(pcam[2])
        cols["src"][n] = 3
        fut += 1
    out = {k_: np.array(v) for k_, v in cols.items()}
    out["_future"] = fut  # type: ignore[assignment]
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("cmd", choices=["build", "check"])
    ap.add_argument("--recs", default=",".join(REC_DIR))
    ap.add_argument("--shifts", default="-1,0,1", help="check: label-frame offsets tried")
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    summ: dict[str, Any] = {}
    if a.cmd == "check":  # the time mapping: c1 vs the truth of tier-1 static objects <= 5 m, per label-frame offset
        for rec in a.recs.split(","):
            for sh in (int(x) for x in a.shifts.split(",")):
                o = build(rec, sh, limit_frames=700)
                sel = (o["kind"] == 0) & np.isfinite(o["truth"]) & (o["truth"] < 5) & (o["src"] == 1)
                dd = np.abs(o["c1"][sel] - o["truth"][sel])
                print(rec, "shift", sh, "n", int(sel.sum()), "median |c1 - T|", round(float(np.median(dd)), 4), flush=True)
        return
    for rec in a.recs.split(","):
        o = build(rec)
        fut = o.pop("_future")
        np.savez_compressed(OUT / f"{rec}.npz", **o)
        summ[rec] = {"n": int(len(o["frame"])), "future": int(fut), "coverage": coverage(o["c1"], o["kind"], o["src"])}
        print(rec, json.dumps(summ[rec])[:600], flush=True)
        (OUT / "summary.json").write_text(json.dumps(summ, indent=1))


if __name__ == "__main__":
    sys.exit(main())
