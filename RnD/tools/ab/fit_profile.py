"""v26.5.20 (W3): calibrate a depth profile (``common/config/collision.json`` ``depthProfiles``) against the LiDAR hindsight truth.

Reference: the hindsight distance ``T`` of the c1 hazards (``hindsight.py``), scored with ``hindscore``. Fit recordings 0014 / 0018 / 0019, leave one
recording out; 0021 is held out and only gets the final fit. Each stage is fitted in closed form from the pairs of the start pass (case L, or case N
for ``ON``), the earlier accepted stages applied to those pairs analytically; then verified by real collision passes (``matrix.py``) on the held-out
recording and kept only if it improves the held-out score:

- ``P``  (plane profiles): ``distance.planeTrack`` gain / gamma: the multiplier ``exp(a + s * log(hRef / h))`` of log(T / d) on the plane-height ratio
  (Huber regression; ``h`` re-derived from ``ego.depthScale``), ``gain *= exp(a)``, ``gamma += s``.
- ``OL`` (plane profiles): ``depth.mobile.objectFactorNoLidar`` *= weighted median of T / d over static objects (acts on static-object pixels only).
- ``ON`` (plane profiles, case N): ``depth.mobile.objectFactor`` *= the same over statics with T >= 6 m (beyond the LiDAR reach).
- ``C``  (all): ``depth.mobile.noLidar.curve`` (knots 1, 3, 6, 10 m, flat beyond; cells up to 11 m): per-knot weighted median of T / d over the non-feature objects.
- ``F``  (v26.5.21, case N = a LiDAR pass): ``depth.mobile.lidar.farCurve`` (knots 6, 8, 10 m, flat beyond; cells 6-11 m of the variant distance, beyond the fusion
  blend ``nearM + blendM`` = 6 m): per-knot weighted median of T / d over the non-feature objects. The profile ``hkf`` is the merged ``hkm`` of v26.5.21 on the scratch
  maps (``hkm_maps.py``); its start row has the no-LiDAR curve and the far curve empty, so ``C`` (case L) and ``F`` (case N) are fitted from scratch.

Score = the band-weighted mean |dev| (mean of the per-band means over the bands 0-3 / 3-6 / 6-10 / 10-20 m of T with >= ``MIN_BAND_N`` pairs; 20-30 m is reported, it does not decide).
A stage is kept when the pooled held-out score of the three folds drops by at least 0.5 % AND at least two of the three held-out recordings improve.

    python tools/ab/fit_profile.py plan  --profile hkp --stage P      # writes rows_<profile>_<stage>.json, prints the matrix command
    python tools/ab/fit_profile.py judge --profile hkp --stage P      # scores the passes, keeps or drops the stage
    python tools/ab/fit_profile.py show  --profile hkp                # the accepted fits / overrides per fold
    python tools/ab/fit_profile.py rows  --zeros <zeros_runs.json>    # the final matrix rows (rows_final.json)
    python tools/ab/fit_profile.py profile --profile hkp              # the final profile entry (all keys) for collision.json
"""

from __future__ import annotations

import argparse
import json
import math
import statistics as stats
import sys
from pathlib import Path
from typing import Any

import numpy as np

sys.path.insert(0, "tools")
sys.path.insert(0, str(Path(__file__).parent))
import hindscore as hs  # noqa: E402
import offline_pass  # noqa: E402,F401  (puts src/ on the path)
import sensor_ab as ab  # noqa: E402

from engine.depthscale.nolidar import curve_factor, far_factor  # noqa: E402

OUT = Path("/debug/lab/sensor_ab/m20")
FIT_RECS = ["0014", "0018", "0019"]
FOLDS = {"0014": ["0018", "0019"], "0018": ["0014", "0019"], "0019": ["0014", "0018"], "0021": ["0014", "0018", "0019"]}
# the curve is fitted where the truth has coverage (the truth of far objects exists only where the map saw them: fitting there is biased
# low); beyond the last knot the factor stays flat
KNOTS = [1.0, 3.0, 6.0, 10.0]
MAX_VAR_M = 11.0
MIN_BAND_N = 30
# the decision score uses the bands to 20 m: the truth of 20-30 m exists for 0-25 % of the objects (13 - 465 per recording), the tier-2 map
# only sees them where its geometry reaches, so that band is reported but does not decide
SCORE_BANDS = hs.BANDS[:4]
MIN_GAIN = 0.005  # a stage must lower the pooled held-out score by at least 0.5 % (noise floor)
CONFIG = Path("/common/config/collision.json")
PROFILES: dict[str, dict[str, Any]] = {
    "da2": {"name": "da2-metric-outdoor-small", "start_row": "da2cur", "plane": True,
            "runs": {"0014": "e7e456d28792", "0018": "74ec7f10e647", "0019": "60e87345a7e2", "0021": "59f87e3efcdb"}},
    "hkf": {"name": "hkm", "start_row": "s0hkf", "plane": False, "empty": ["depth.mobile.noLidar.curve", "depth.mobile.lidar.farCurve"],
            "runs": {"0014": "5ca0014000a1", "0018": "5ca0018000a1", "0019": "5ca0019000a1", "0021": "5ca0021000a1"}},
    "hkm": {"name": "hkm-depth", "start_row": "s0hkm", "plane": False,
            "runs": {"0014": "f4542c6df4a0", "0018": "4aa7278c12fc", "0019": "17a98d1b2b30", "0021": "c204a5336268"}},
    "hkp": {"name": "hkm-depth-plane", "start_row": "s0hkp", "plane": True,
            "runs": {"0014": "7d87fc1113f6", "0018": "9fdd3120de4b", "0019": "f43e0371702b", "0021": "e296419d86f0"}},
}
STAGES = {"P": "L", "OL": "L", "C": "L", "ON": "N", "F": "N"}
N_CHAIN = ("ON", "F")  # the stages fitted on the LiDAR (case N) passes; the others are on the case L passes
F_KNOTS = [6.0, 8.0, 10.0]
F_REACH = 6.0  # nearM + blendM of ``depth.lidar``
F_MAX_VAR_M = 11.0
KEY = {"gain": "distance.planeTrack.gain", "gamma": "distance.planeTrack.gamma", "hRef": "distance.planeTrack.hRefUnits",
       "ofl": "depth.mobile.objectFactorNoLidar", "of": "depth.mobile.objectFactor", "curve": "depth.mobile.noLidar.curve",
       "far": "depth.mobile.lidar.farCurve"}


# ---------------------------------------------------------------- pure fitting helpers


def wmedian(vals: list[float], weights: list[float]) -> float:
    """The weighted median (value whose cumulative weight first reaches half)."""
    order = sorted(range(len(vals)), key=lambda i: vals[i])
    half = sum(weights) / 2.0
    acc = 0.0
    for i in order:
        acc += weights[i]
        if acc >= half:
            return vals[i]
    return vals[order[-1]]


def huber_line(x: np.ndarray, y: np.ndarray, iters: int = 30) -> tuple[float, float]:
    """Robust y = a + s x (Huber IRLS, scale = 1.4826 MAD): returns (a, s)."""
    w = np.ones_like(x)
    a = s = 0.0
    for _ in range(iters):
        sw = w.sum()
        mx = (w * x).sum() / sw
        my = (w * y).sum() / sw
        vx = (w * (x - mx) ** 2).sum()
        s = float((w * (x - mx) * (y - my)).sum() / vx) if vx > 1e-12 else 0.0
        a = float(my - s * mx)
        r = y - (a + s * x)
        sc = 1.4826 * float(np.median(np.abs(r - np.median(r)))) or 1e-6
        k = 1.345 * sc
        w = np.where(np.abs(r) <= k, 1.0, k / np.maximum(np.abs(r), 1e-9))
    return a, s


def plane_height(sc: float, H: float, gain: float, gamma: float, h_ref: float) -> float | None:
    """The tracked plane height h (depth units) behind a logged ``depthScale``: sc = gain * (H / h) * (hRef / h) ** (gamma - 1)."""
    if sc <= 0 or H <= 0 or gamma == 0:
        return None
    return float((gain * H * h_ref ** (gamma - 1.0) / sc) ** (1.0 / gamma))


def score_pairs(prs: list[hs.Pair], bands: tuple[tuple[int, int], ...] = SCORE_BANDS) -> float | None:
    """Band-weighted mean |dev|: the mean of the per-band mean |variant - T| over the ``bands`` of T with >= ``MIN_BAND_N`` pairs."""
    means = []
    for lo, hi in bands:
        d = [abs(p[2] - p[1]) for p in prs if lo <= p[1] < hi]
        if len(d) >= MIN_BAND_N:
            means.append(stats.mean(d))
    return round(stats.mean(means), 4) if means else None


# ---------------------------------------------------------------- the transformed pairs of a fold


def curve_of(fits: dict[str, Any]) -> list[tuple[float, float]] | None:
    c = (fits.get("C") or {}).get("curve")
    return [(float(k), float(f)) for k, f in c] if c else None


def transform(prs: list[hs.Pair], fits: dict[str, Any], start: dict[str, Any], H: float) -> list[tuple[float, float, int]]:
    """(T, d', kind) of the pairs with the accepted ``fits`` applied analytically: plane multiplier, static factor, curve (non-features only,
    as the engine: a ground feature's distance is the ground ray's)."""
    out = []
    cv = curve_of(fits)
    pf = fits.get("P")
    g0, gm0, hr0 = start[KEY["gain"]], start[KEY["gamma"]], start[KEY["hRef"]]
    for p in prs:
        d = p[2]
        kind = p[3]
        if kind != hs.FEATURE:
            if pf and p[6]:
                h = plane_height(p[6], H, g0, gm0, hr0)
                if h:
                    d *= math.exp(pf["a"] + pf["s"] * math.log(hr0 / h))
            if "OL" in fits and kind == hs.STATIC:
                d *= fits["OL"]["f"]
            if "ON" in fits and kind == hs.STATIC:
                d *= fits["ON"]["f"]
            if cv:
                d *= curve_factor(cv, d)
            if fits.get("F"):
                d *= far_factor([(float(k), float(f)) for k, f in fits["F"]["curve"]], d, F_REACH)
        out.append((p[1], d, kind))
    return out


def fit_stage(stage: str, data: dict[str, list[hs.Pair]], fits: dict[str, dict[str, Any]], start: dict[str, Any],
              Hs: dict[str, float]) -> dict[str, Any] | None:
    """The stage's fit from ``data`` (rec -> start-pass pairs) with the accepted ``fits`` (rec -> fits of the fold ... the fold's own, same for all recs) applied."""
    tp: list[tuple[float, float, int]] = []
    xs: list[float] = []
    ys: list[float] = []
    g0, gm0, hr0 = start[KEY["gain"]], start[KEY["gamma"]], start[KEY["hRef"]]
    for rec, prs in data.items():
        if stage == "P":
            for p in prs:
                if p[3] == hs.FEATURE or not p[6] or not (0.5 <= p[1] <= 25.0) or p[2] < 0.3:
                    continue
                h = plane_height(p[6], Hs[rec], g0, gm0, hr0)
                if h:
                    xs.append(math.log(hr0 / h))
                    ys.append(math.log(p[1] / p[2]))
        else:
            tp += transform(prs, fits, start, Hs[rec])
    if stage == "P":
        if len(xs) < 300:
            return None
        a, s = huber_line(np.array(xs), np.array(ys))
        return {"a": round(a, 4), "s": round(s, 4), "n": len(xs), "hRef": hr0}
    if stage in ("OL", "ON"):
        sel = [(t, d) for t, d, k in tp if k == hs.STATIC and 0.5 <= t <= 25.0 and d > 0.3 and (stage == "OL" or t >= 6.0)]
        if len(sel) < 200:
            return None
        return {"f": round(wmedian([t / d for t, d in sel], [d for _t, d in sel]), 4), "n": len(sel)}
    if stage == "C":
        sel = [(t, d) for t, d, k in tp if k != hs.FEATURE and 0 < d <= MAX_VAR_M]
        edges = [0.0] + [math.sqrt(a * b) for a, b in zip(KNOTS, KNOTS[1:], strict=False)] + [1e9]
        curve = []
        ns = []
        for i, kn in enumerate(KNOTS):
            cell = [(d, t) for t, d in sel if edges[i] <= d < edges[i + 1]]
            f = wmedian([t / d for d, t in cell], [d for d, _ in cell]) if len(cell) >= 20 else 1.0
            curve.append([kn, round(f, 4)])
            ns.append(len(cell))
        return {"curve": curve, "n": ns}
    if stage == "F":
        sel = [(t, d) for t, d, k in tp if k != hs.FEATURE and F_REACH < d <= F_MAX_VAR_M]
        edges = [0.0] + [math.sqrt(a * b) for a, b in zip(F_KNOTS, F_KNOTS[1:], strict=False)] + [1e9]
        curve = []
        ns = []
        for i, kn in enumerate(F_KNOTS):
            cell = [(d, t) for t, d in sel if edges[i] <= d < edges[i + 1]]
            f = wmedian([t / d for d, t in cell], [d for d, _ in cell]) if len(cell) >= 20 else 1.0
            curve.append([kn, round(f, 4)])
            ns.append(len(cell))
        return {"curve": curve, "n": ns}
    raise ValueError(stage)


def overrides_of(fits: dict[str, Any], start: dict[str, Any]) -> dict[str, Any]:
    """Dotted collision overrides of a fold's accepted fits (keys the fits do not touch are left to the profile)."""
    o: dict[str, Any] = {}
    if "P" in fits:
        o[KEY["gain"]] = round(start[KEY["gain"]] * math.exp(fits["P"]["a"]), 4)
        o[KEY["gamma"]] = round(start[KEY["gamma"]] + fits["P"]["s"], 4)
    if "OL" in fits:
        o[KEY["ofl"]] = round(start[KEY["ofl"]] * fits["OL"]["f"], 4)
    if "ON" in fits:
        o[KEY["of"]] = round(start[KEY["of"]] * fits["ON"]["f"], 4)
    if "C" in fits:
        o[KEY["curve"]] = fits["C"]["curve"]
    if "F" in fits:
        o[KEY["far"]] = fits["F"]["curve"]
    return o


# ---------------------------------------------------------------- Lab-backed part

_C1: dict[str, dict[str, Any]] = {}
_TR: dict[str, Any] = {}


def start_params(profile: str) -> dict[str, Any]:
    cfg = json.loads(CONFIG.read_text())
    start = dict(cfg["depthProfiles"][PROFILES[profile]["name"]])
    for k in PROFILES[profile].get("empty", []):  # a profile re-fitted from scratch: its fitted curves are the start's empty ones
        start[k] = []
    return start


def start_overrides(profile: str) -> dict[str, Any]:
    """The collision overrides of a profile's start row: the profile, plus the empty curves of a profile fitted from scratch."""
    return {"depth.profile": PROFILES[profile]["name"], **{k: [] for k in PROFILES[profile].get("empty", [])}}


def pairs_of(row: str, case: str, rec: str) -> list[hs.Pair]:
    ab.set_pair("geom")
    if rec not in _C1:
        _C1[rec] = ab.truth_of(rec, "c1")["slim"]
        _TR[rec] = hs.load_truth(rec)
    import matrix as mx

    sl = mx.load_job(row, case, rec)["slim"]
    return hs.hpairs(_C1[rec], sl, _TR[rec])


def state_path(profile: str) -> Path:
    return OUT / f"fit_{profile}.json"


def load_state(profile: str) -> dict[str, Any]:
    p = state_path(profile)
    if p.exists():
        return json.loads(p.read_text())  # type: ignore[no-any-return]
    return {"profile": profile, "accepted": {f: {} for f in FOLDS}, "baseRow": {"L": PROFILES[profile]["start_row"], "N": PROFILES[profile]["start_row"]},
            "log": []}


def Hs_of(row: str, case: str) -> dict[str, float]:
    import matrix as mx

    return {r: float(mx.load_job(row, case, r)["slim"].get("H") or 0.0) for r in ab.RUNS}


def row_name(profile: str, stage: str) -> str:
    """The matrix row of a stage's verification passes (the curve row names the knot count: the 5-knot first try is not reused)."""
    return f"{profile}-{stage}" + (f"k{len(KNOTS)}" if stage == "C" else "")


def plan(profile: str, stage: str) -> None:
    st = load_state(profile)
    case = STAGES[stage]
    start = start_params(profile)
    src_row = PROFILES[profile]["start_row"]
    Hs = Hs_of(src_row, case)
    data = {r: pairs_of(src_row, case, r) for r in FIT_RECS}
    perrec: dict[str, Any] = {}
    cand: dict[str, Any] = {}
    for fold, train in FOLDS.items():
        chain = {k: v for k, v in st["accepted"][fold].items() if (k in N_CHAIN) == (stage in N_CHAIN)}  # the N chain and the L chain are independent
        fit = fit_stage(stage, {r: data[r] for r in train}, chain, start, Hs)
        fits = dict(st["accepted"][fold])
        if fit is not None:
            fits[stage] = fit
        cand[fold] = fits
        perrec[fold] = overrides_of({k: v for k, v in fits.items() if (k in N_CHAIN) == (stage in N_CHAIN)}, start)
        print(profile, stage, "fold", fold, json.dumps(fit)[:300], flush=True)
    base = row_name(profile, stage)
    row, k = base, 0
    while True:  # a row name is never reused for different parameters (its jobs would be taken for the new ones)
        rows = {row: {"runs": PROFILES[profile]["runs"], "overrides": start_overrides(profile), "perRec": perrec}}
        old = OUT / f"rows_{row}.json"
        if not old.exists() or json.loads(old.read_text()) == json.loads(json.dumps(rows)):
            break
        k += 1
        row = f"{base}{chr(96 + k)}"
    old.write_text(json.dumps(rows, indent=1))
    st.setdefault("rowNames", {})[stage] = row
    st.setdefault("candidates", {})[stage] = cand
    state_path(profile).write_text(json.dumps(st, indent=1))
    print(f"python tools/ab/matrix.py --rows {OUT}/rows_{row}.json --cases {case} --workers 4  # row {row}")


def judge(profile: str, stage: str) -> None:
    st = load_state(profile)
    case = STAGES[stage]
    row = st.get("rowNames", {}).get(stage) or row_name(profile, stage)
    base = st["baseRow"][case]
    res: dict[str, Any] = {"stage": stage, "row": row, "base": base}
    better = 0
    pool_c: list[hs.Pair] = []
    pool_b: list[hs.Pair] = []
    for rec in FIT_RECS + ["0021"]:
        pc, pb = pairs_of(row, case, rec), pairs_of(base, case, rec)
        sc_, sb_ = score_pairs(pc), score_pairs(pb)
        # same objects only (pairing differs a little between passes): the paired objects of both
        kc = {p[0] for p in pc} & {p[0] for p in pb}
        pcc = [p for p in pc if p[0] in kc]
        pbb = [p for p in pb if p[0] in kc]
        sc2, sb2 = score_pairs(pcc), score_pairs(pbb)
        d = hs.paired_dev_diff(pcc, pbb)
        res[rec] = {"candidate": sc2, "base": sb2, "n": len(kc), "meanDiff": round(stats.mean(d), 4) if d else None,
                    "meanDevCandidate": round(stats.mean(abs(p[2] - p[1]) for p in pcc), 4) if pcc else None,
                    "meanDevBase": round(stats.mean(abs(p[2] - p[1]) for p in pbb), 4) if pbb else None}
        if rec in FIT_RECS:
            pool_c += pcc
            pool_b += pbb
            if sc2 is not None and sb2 is not None and sc2 < sb2:
                better += 1
    res["pooled3"] = {"candidate": score_pairs(pool_c), "base": score_pairs(pool_b)}
    pc3, pb3 = res["pooled3"]["candidate"], res["pooled3"]["base"]
    ok = pc3 is not None and pb3 is not None and pc3 < pb3 * (1.0 - MIN_GAIN) and better >= 2
    res["improvedRecs"] = better
    res["accepted"] = bool(ok)
    print(json.dumps(res, indent=1))
    if ok:
        for fold, fits in st["candidates"][stage].items():
            if stage in fits:  # only this stage's fit: the L and N chains are judged separately and must not overwrite each other
                st["accepted"][fold][stage] = fits[stage]
        st["baseRow"][case] = row
    st["log"].append(res)
    st.get("candidates", {}).pop(stage, None)
    state_path(profile).write_text(json.dumps(st, indent=1))


def show(profile: str) -> None:
    st = load_state(profile)
    start = start_params(profile)
    for fold, fits in st["accepted"].items():
        print(profile, fold, json.dumps(overrides_of(fits, start)))
    print("base rows", st["baseRow"])


def final_profile(profile: str) -> dict[str, Any]:
    """The profile entry (all keys) of the final fit (fitted on 0014 + 0018 + 0019; what 0021 is scored with)."""
    st = load_state(profile)
    return {**start_params(profile), **overrides_of(st["accepted"]["0021"], start_params(profile))}


def rows_final(zeros_file: str | None) -> None:
    """The matrix rows file of the final comparison: current DA2 (``current`` -> the ``da2cur`` jobs), da2-refit, hkm-depth, hkm-depth-plane;
    every recording scored with its leave-one-out profile, 0021 with the final one; hkm rows use the ``depthCond zeros`` runs for IMU-dropped
    cases (one map serves both hkm variants: ``depth.anchor`` is forced)."""
    zeros = json.loads(Path(zeros_file).read_text()) if zeros_file else {}
    zr = {ab_rec: zeros[f"Chest-{'left' if ab_rec == '0014' else 'right'}-iphone-{ab_rec}"] for ab_rec in ab.RUNS if f"Chest-{'left' if ab_rec == '0014' else 'right'}-iphone-{ab_rec}" in zeros}
    rows: dict[str, Any] = {"current": {"runs": PROFILES["da2"]["runs"], "overrides": {"depth.profile": PROFILES["da2"]["name"]}}}
    names = {"da2": "da2-refit", "hkm": "hkm-depth", "hkp": "hkm-depth-plane"}
    for prof, row in names.items():
        st = load_state(prof)
        start = start_params(prof)
        info = PROFILES[prof]
        ov: dict[str, Any] = {"depth.profile": info["name"]}
        r: dict[str, Any] = {"runs": info["runs"], "overrides": ov, "perRec": {f: overrides_of(fits, start) for f, fits in st["accepted"].items()}}
        if prof != "da2":
            r["zerosRuns"] = zr  # the IMU-dropped cases read the depthCond zeros map, one map for both hkm variants: the anchor is set here
            r["zerosOverrides"] = {"depth.anchor": "plane" if info["plane"] else "none"}
        rows[row] = r
    (OUT / "rows_final.json").write_text(json.dumps(rows, indent=1))
    print(json.dumps(rows, indent=1))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("cmd", choices=["plan", "judge", "show", "rows", "profile"])
    ap.add_argument("--profile", default=None, choices=list(PROFILES))
    ap.add_argument("--zeros", default=None, help="rows: the zeros_runs.json of the depthCond zeros analyses")
    ap.add_argument("--stage", choices=list(STAGES), default=None)
    a = ap.parse_args()
    {"plan": lambda: plan(a.profile, a.stage), "judge": lambda: judge(a.profile, a.stage), "show": lambda: show(a.profile),
     "rows": lambda: rows_final(a.zeros), "profile": lambda: print(json.dumps(final_profile(a.profile)))}[a.cmd]()


if __name__ == "__main__":
    main()
