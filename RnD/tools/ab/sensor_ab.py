"""v26.5.15: the sensor-loss A/B harness (generalises ``gender_ab.py``).

The truth is each phone run's default collision run c1 (LiDAR + GPS + IMU; the IMU is never dropped). A *case* is a set of simulated sensor losses
(``ego.simulate.drop``): L (LiDAR), G (GPS), LG (v26.6.4: the IMU-loss cases I, LI, GI, LGI are gone). A variant = one case + optional ``--overrides`` (correction
candidates, collision config dotted keys). Every variant runs through ``offline_pass.scratch`` (nothing is written into the Lab store).

Run it in the Lab container::

    docker exec rnd-lab-1 sh -c "cd /rnd && python tools/ab/sensor_ab.py --label baseline"
    docker exec rnd-lab-1 sh -c "cd /rnd && python tools/ab/sensor_ab.py --label a1 --cases L,LG \\
        --overrides '{\"depth.mobile.objectFactorNoLidar\": 1.2}' --baseline /debug/lab/sensor_ab/baseline.json"

Metrics per recording and pooled (objects = same frame index + track id in the truth and the variant, truth distance <= 20 m):
paired |distance - truth| (mean / median, bias by 0-3 / 3-6 / 6-10 / 10-20 m of the truth distance), a seed-0 1000-resample
bootstrap 95 % CI of the mean (variant - baseline variant) deviation when ``--baseline`` is given, else of the variant deviation;
clock (|spoken clock hour|, circular) and bearing deviation of the matched hazards, the heading series deviation; camera height and
step length vs the truth; speech (same text within 0.7 s) and beep (same kind within 0.7 s) match vs the truth, with counts per
role; the ``audit()`` counts. Variant hazards / events are kept under ``/debug/lab/sensor_ab/<label>/<case>/<rec>/`` (``--reuse`` skips
a variant whose files exist). Results: ``/debug/lab/sensor_ab/<label>.json`` + ``.md``.

Importable API for later fitting versions: ``score_variant`` (one recording), ``run_variant``, ``evaluate`` (all recordings of
a case), ``pool``, ``paired_diff`` (variant vs baseline), ``bootstrap_ci`` and ``loro`` (fit on 3 recordings, score on the 4th).
The pure helpers need no Lab (they are unit-tested)."""

from __future__ import annotations

import argparse
import json
import random
import shutil
import statistics as stats
import sys
from pathlib import Path
from typing import Any, Callable

OUT = Path("/debug/lab/sensor_ab")
RUNS_DIR = Path("/debug/lab/runs")
# The v26.5.20 truth runs (default pass of the DA2 era): the fallback of ``default_runs`` while the Lab holds no ``hkm`` default run.
V26520_RUNS = {"0014": "e7e456d28792", "0018": "74ec7f10e647", "0019": "60e87345a7e2", "0021": "59f87e3efcdb"}


def default_runs(runs_dir: Path = RUNS_DIR) -> dict[str, str]:
    """recording number -> the truth run (its default pass c1 is the truth): since v26.5.21 the latest finished default ``hkm`` run
    (no ``depthCond``, full length, collision c1 present) of each of 0014 / 0018 / 0019 / 0021; a recording without one falls back to
    the v26.5.20 run of the DA2 era (``V26520_RUNS``; those runs only exist until the Lab store is wiped)."""
    best: dict[str, tuple[str, str]] = {}
    for rj in sorted(runs_dir.glob("*/run.json")):
        try:
            d = json.loads(rj.read_text())
        except (OSError, ValueError):
            continue
        rq = d.get("request") or {}
        num = str(rq.get("recording", ""))[-4:]
        if (
            num in V26520_RUNS
            and d.get("status") == "done"
            and rq.get("depth") == "hkm"
            and not rq.get("depthCond")
            and float(rq.get("start", 0)) <= 1.0  # full length; a frame-list run (v26.6.0) starts at its first frame
            and (rj.parent / "collisions" / "c1" / "hazards.json").exists()
        ):
            key = str(d.get("createdAt", ""))
            if num not in best or key > best[num][0]:
                best[num] = (key, rj.parent.name)
    return {n: best[n][1] if n in best else rid for n, rid in V26520_RUNS.items()}


RUNS = default_runs()
CASES = ["L", "G", "LG"]
LETTER = {"L": "lidar", "G": "gps"}
BINS = ((0, 3), (3, 6), (6, 10), (10, 20))
MAX_TRUTH_M = 20.0
MATCH_S = 0.7
MIN_FREE_GB = 20.0


# ---------------------------------------------------------------- pure helpers (no Lab needed)


def case_drop(case: str) -> list[str]:
    """``"LG"`` -> ["lidar", "gps"]; ``"N"`` -> [] (nothing dropped); unknown letters raise."""
    if case == "N":  # v26.5.17: no loss = the full-sensor default re-run (the determinism floor)
        return []
    bad = [c for c in case if c not in LETTER]
    if bad or not case:
        raise ValueError(f"bad case {case!r}: letters L, G")
    return [LETTER[c] for c in "LG" if c in case]


def case_overrides(case: str, extra: dict[str, Any] | None = None) -> dict[str, Any]:
    """The collision overrides of a variant: the simulated drop plus ``extra`` (extra wins; a caller's own drop is not merged)."""
    return {"ego.simulate.drop": case_drop(case), **(extra or {})}


def slim(hz: dict[str, Any]) -> dict[str, Any]:
    """What the metrics read of a hazards doc: per frame index {trackId: (distanceM, clock, bearingDeg)} + heading; the camera
    height (median of the frames' ego.cameraHeightM, else the setting) and the step length."""
    obj: dict[int, dict[Any, tuple[float, int | None, float | None]]] = {}
    geo: dict[int, dict[Any, tuple[Any, Any]]] = {}  # v26.5.17: per frame {trackId: (className, bbox)} for the geometric pairing
    heading: dict[int, float] = {}
    hs = []
    for f in hz["frames"]:
        d = {}
        g = {}
        for z in f.get("hazards", []):
            if z.get("distanceM") is not None and z.get("trackId") is not None:
                d[z["trackId"]] = (float(z["distanceM"]), z.get("clock"), z.get("bearingDeg"))
                g[z["trackId"]] = (z.get("className"), z.get("bbox"))
        obj[f["index"]] = d
        geo[f["index"]] = g
        e = f.get("ego") or {}
        if e.get("headingDeg") is not None:
            heading[f["index"]] = float(e["headingDeg"])
        if e.get("cameraHeightM"):
            hs.append(float(e["cameraHeightM"]))
    st = hz.get("settings", {})
    cam_h = stats.median(hs) if hs else st.get("cameraHeightM")
    return {"obj": obj, "geo": geo, "heading": heading, "camH": cam_h, "step": st.get("stepLengthM"),
            "simulate": st.get("simulate")}


VRUNS: dict[str, str] = {}  # v26.5.19: recording -> the run a variant case computes on (its stored depth); empty = the truth's own run


def set_runs(mapping: dict[str, str] | None) -> None:
    """Variant runs: ``{rec: run id}``; a recording missing from it uses its default (truth) run. The truth is always ``RUNS``."""
    VRUNS.clear()
    VRUNS.update(mapping or {})


def load_runs(arg: str | None) -> dict[str, str]:
    """``--runs``: a JSON object ``{"0021": "<run id>"}`` or the path of a JSON file holding it."""
    if not arg:
        return {}
    p = Path(arg)
    m = json.loads(p.read_text() if len(arg) < 255 and p.is_file() else arg)
    bad = [k for k in m if k not in RUNS]
    if bad:
        raise ValueError(f"--runs: unknown recordings {bad}; known {list(RUNS)}")
    return {str(k): str(v) for k, v in m.items()}


PAIR = "track"  # default pairing of ``pairs`` ("track" | "geom"); the CLIs set it with ``--pair`` (``set_pair``)
GEOM_BEARING_DEG = 8.0
GEOM_MIN_IOU = 0.0


def set_pair(mode: str) -> None:
    global PAIR
    if mode not in ("track", "geom"):
        raise ValueError(f"pair mode {mode!r}: track | geom")
    PAIR = mode


def _iou(a: Any, b: Any) -> float | None:
    if not a or not b:
        return None
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return 0.0
    i = w * h
    u = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - i
    return i / u if u > 0 else 0.0


def geom_match(td: dict[Any, tuple[float, Any, Any]], tg: dict[Any, tuple[Any, Any]], vd: dict[Any, tuple[float, Any, Any]],
               vg: dict[Any, tuple[Any, Any]], max_m: float = MAX_TRUTH_M, tol_deg: float = GEOM_BEARING_DEG,
               min_iou: float = GEOM_MIN_IOU) -> list[tuple[Any, Any]]:
    """One frame, no track ids: greedy one-to-one (truth object, variant object) pairs of the SAME class whose bearings differ by
    <= ``tol_deg`` (and, when both have a box, whose image boxes overlap with IoU > ``min_iou``), cheapest first (cost = |bearing diff| / tol
    + (1 - IoU); the distance is NOT used, so the deviation is not biased towards zero). Only truth objects <= ``max_m``."""
    cand = []
    for tid, (tm, _tc, tb) in td.items():
        if tm > max_m or tb is None:
            continue
        tcls, tbox = tg.get(tid, (None, None))
        for vid, (_vm, _vc, vb) in vd.items():
            if vb is None:
                continue
            vcls, vbox = vg.get(vid, (None, None))
            if tcls != vcls:
                continue
            db = abs(float(vb) - float(tb))
            if db > tol_deg:
                continue
            iou = _iou(tbox, vbox)
            if iou is not None and iou <= min_iou:
                continue
            cand.append((db / tol_deg + (1.0 - (iou if iou is not None else 0.0)), str(tid), str(vid), tid, vid))
    cand.sort(key=lambda c: c[:3])
    ut: set[Any] = set()
    uv: set[Any] = set()
    out = []
    for _c, _a, _b, tid, vid in cand:
        if tid in ut or vid in uv:
            continue
        ut.add(tid)
        uv.add(vid)
        out.append((tid, vid))
    return out


def pairs(truth: dict[str, Any], var: dict[str, Any], max_m: float = MAX_TRUTH_M,
          mode: str | None = None) -> list[tuple[Any, float, float, Any, Any]]:
    """[(key, truth m, variant m, truth (clock, bearing), variant (clock, bearing))] of the objects present in both, truth <= max_m,
    sorted by key (frame index, truth track id). ``mode`` "track" (default ``PAIR``) = the same frame index + track id; "geom" (v26.5.17) =
    per frame the same class + bearing within ``GEOM_BEARING_DEG`` + image-box overlap, greedy one-to-one (track ids drift once the IMU
    is gone, v26.5.15: 5-199 pairs per recording); the key is (frame, TRUTH track id) either way."""
    mode = mode or PAIR
    out = []
    for i, td in truth["obj"].items():
        vd = var["obj"].get(i)
        if not vd:
            continue
        if mode == "geom":
            for tid, vid in geom_match(td, (truth.get("geo") or {}).get(i, {}), vd, (var.get("geo") or {}).get(i, {}), max_m):
                tm, tc, tb = td[tid]
                vm, vc, vb = vd[vid]
                out.append(((i, tid), tm, vm, (tc, tb), (vc, vb)))
            continue
        for tid, (tm, tc, tb) in td.items():
            if tm <= max_m and tid in vd:
                vm, vc, vb = vd[tid]
                out.append(((i, tid), tm, vm, (tc, tb), (vc, vb)))
    return sorted(out, key=lambda p: (p[0][0], str(p[0][1])))


def bin_of(d: float, bins: tuple[tuple[int, int], ...] = BINS) -> str | None:
    for lo, hi in bins:
        if lo <= d < hi:
            return f"{lo}-{hi}m"
    return None


def bias_bins(prs: list[tuple[Any, float, float, Any, Any]]) -> dict[str, dict[str, float | int]]:
    """Per truth-distance bin: n, mean |dev|, bias (variant - truth)."""
    out: dict[str, dict[str, float | int]] = {}
    for lo, hi in BINS:
        sel = [p for p in prs if lo <= p[1] < hi]
        if sel:
            out[f"{lo}-{hi}m"] = {"n": len(sel), "mae": round(stats.mean(abs(p[2] - p[1]) for p in sel), 4),
                                  "bias": round(stats.mean(p[2] - p[1] for p in sel), 4)}
    return out


def bootstrap_ci(vals: list[float], n: int = 1000, seed: int = 0, lo: float = 2.5, hi: float = 97.5) -> tuple[float, float]:
    """Percentile bootstrap CI of the mean (``random.seed(seed)``, ``n`` resamples); (0, 0) for no values."""
    if not vals:
        return (0.0, 0.0)
    rnd = random.Random(seed)
    k = len(vals)
    means = sorted(sum(vals[rnd.randrange(k)] for _ in range(k)) / k for _ in range(n))
    return (round(means[int(len(means) * lo / 100)], 4), round(means[min(len(means) - 1, int(len(means) * hi / 100))], 4))


def clock_dev(a: int | None, b: int | None) -> int | None:
    """Circular hour distance of two spoken clocks (12 == 0)."""
    if a is None or b is None:
        return None
    d = abs(int(a) % 12 - int(b) % 12)
    return min(d, 12 - d)


def dev_stats(prs: list[tuple[Any, float, float, Any, Any]]) -> dict[str, Any]:
    if not prs:
        return {"n": 0}
    dev = [abs(p[2] - p[1]) for p in prs]
    ck = [c for c in (clock_dev(p[3][0], p[4][0]) for p in prs) if c is not None]
    bd = [abs(p[3][1] - p[4][1]) for p in prs if p[3][1] is not None and p[4][1] is not None]
    return {"n": len(prs), "mean": round(stats.mean(dev), 4), "median": round(stats.median(dev), 4),
            "bias": round(stats.mean(p[2] - p[1] for p in prs), 4), "bins": bias_bins(prs),
            "clockMean": round(stats.mean(ck), 4) if ck else None,
            "clockDiff": round(sum(1 for c in ck if c) / len(ck), 4) if ck else None,
            "bearingMean": round(stats.mean(bd), 3) if bd else None}


def heading_dev(truth: dict[str, Any], var: dict[str, Any]) -> float | None:
    """Mean |frame heading (deg, wrapped difference)| over the frames both have."""
    d = []
    for i, h in truth["heading"].items():
        if i in var["heading"]:
            x = (var["heading"][i] - h + 180.0) % 360.0 - 180.0
            d.append(abs(x))
    return round(stats.mean(d), 3) if d else None


def match_events(truth: list[dict[str, Any]], var: list[dict[str, Any]], kind: str, tol: float = MATCH_S) -> dict[str, Any]:
    """Greedy one-to-one match of ``kind`` events ("speech": same text; "beeps": same ``kind`` field) within ``tol`` seconds.
    Returns truth / variant counts, matched, and the same per ``role``."""
    key = "text" if kind == "speech" else "kind"
    tr = sorted((e for e in truth if e.get("type") == kind), key=lambda e: e["t"])
    va = sorted((e for e in var if e.get("type") == kind), key=lambda e: e["t"])
    used = [False] * len(va)
    roles: dict[str, dict[str, int]] = {}
    hit = 0
    for e in tr:
        r = roles.setdefault(str(e.get("role")), {"truth": 0, "variant": 0, "matched": 0})
        r["truth"] += 1
        best = None
        for j, v in enumerate(va):
            if used[j] or v[key] != e[key]:
                continue
            dt = abs(v["t"] - e["t"])
            if dt <= tol and (best is None or dt < best[0]):
                best = (dt, j)
        if best is not None:
            used[best[1]] = True
            hit += 1
            r["matched"] += 1
    for v in va:
        roles.setdefault(str(v.get("role")), {"truth": 0, "variant": 0, "matched": 0})["variant"] += 1
    return {"truth": len(tr), "variant": len(va), "matched": hit, "roles": roles}


def paired_diff(truth: dict[str, Any], var: dict[str, Any], base: dict[str, Any]) -> list[float]:
    """Per object (truth <= 20 m, in all three) |variant - truth| - |baseline - truth|: < 0 = the variant is better."""
    bp = {p[0]: p[2] for p in pairs(truth, base)}
    return [abs(p[2] - p[1]) - abs(bp[p[0]] - p[1]) for p in pairs(truth, var) if p[0] in bp]


def pool(per_rec: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Pooled stats over recordings' ``pairs`` lists (each entry needs ``_pairs``)."""
    allp = [p for r in per_rec.values() for p in r["_pairs"]]
    out = dev_stats(allp)
    out["ci95"] = list(bootstrap_ci([abs(p[2] - p[1]) for p in allp]))
    for k in ("speech", "beeps"):
        t = sum(r[k]["truth"] for r in per_rec.values())
        m = sum(r[k]["matched"] for r in per_rec.values())
        v = sum(r[k]["variant"] for r in per_rec.values())
        out[k] = {"truth": t, "variant": v, "matched": m, "matchFrac": round(m / t, 4) if t else None}
    return out


# ---------------------------------------------------------------- Lab-backed part


def free_gb(path: Path = OUT) -> float:
    p = path
    while not p.exists():
        p = p.parent
    return shutil.disk_usage(p).free / 1e9


def _load(path: Path) -> Any:
    return json.loads(path.read_text())


def latest_collision(rid: str) -> str:
    """The highest-numbered collision id of a run that has hazards + events (ids are never reused; a failed slot has no files)."""
    cs = []
    for d in (RUNS_DIR / rid / "collisions").glob("c*"):
        if d.name[1:].isdigit() and (d / "hazards.json").exists() and (d / "events.json").exists():
            cs.append(int(d.name[1:]))
    if not cs:
        raise FileNotFoundError(f"no finished collision under run {rid}")
    return f"c{max(cs)}"


def truth_of(rec: str, cid: str | None = None) -> dict[str, Any]:
    """The truth = collision ``cid`` of the recording's run (default: its latest finished collision)."""
    rid = RUNS[rec]
    d = RUNS_DIR / rid / "collisions" / (cid or latest_collision(rid))
    ev = _load(d / "events.json")
    ev = ev["events"] if isinstance(ev, dict) else ev
    hz = _load(d / "hazards.json")
    return {"hz": hz, "ev": ev, "slim": slim(hz)}


def run_variant(rec: str, case: str, extra: dict[str, Any] | None = None, keep: Path | None = None,
                reuse: bool = False) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """(hazards, events) of recording ``rec`` under ``case`` + ``extra`` collision overrides; kept under ``keep`` when given;
    ``reuse`` loads an earlier kept result."""
    if reuse and keep is not None and (keep / "hazards.json").exists() and (keep / "events.json").exists():
        e = _load(keep / "events.json")
        return _load(keep / "hazards.json"), e["events"] if isinstance(e, dict) else e
    sys.path.insert(0, "tools")
    import offline_pass

    if keep is not None and free_gb() < MIN_FREE_GB:
        raise RuntimeError(f"only {free_gb():.1f} GB free under {OUT}: not keeping variants")
    with offline_pass.scratch(VRUNS.get(rec, RUNS[rec]), {"collision": case_overrides(case, extra)}, keep=keep) as p:
        ev = p.events["events"] if isinstance(p.events, dict) else p.events
        return p.hazards, ev


def score_variant(rec: str, hz: dict[str, Any], ev: list[dict[str, Any]], tr: dict[str, Any],
                  base: dict[str, Any] | None = None, with_audit: bool = True) -> dict[str, Any]:
    """The metrics of one recording's variant vs its truth (``tr`` = ``truth_of(rec)``); ``base`` = the baseline variant's
    ``slim`` for the paired CI."""
    sv = slim(hz)
    prs = pairs(tr["slim"], sv)
    out: dict[str, Any] = {"dev": dev_stats(prs), "_pairs": prs, "headingMeanDeg": heading_dev(tr["slim"], sv),
                           "camH": {"truth": tr["slim"]["camH"], "variant": sv["camH"]},
                           "step": {"truth": tr["slim"]["step"], "variant": sv["step"]},
                           "speech": match_events(tr["ev"], ev, "speech"), "beeps": match_events(tr["ev"], ev, "beeps"),
                           "_slim": sv}
    d = [abs(p[2] - p[1]) for p in prs]
    if base is not None:
        diff = paired_diff(tr["slim"], sv, base)
        out["vsBaseline"] = {"n": len(diff), "meanDiff": round(stats.mean(diff), 4) if diff else None,
                             "ci95": list(bootstrap_ci(diff))}
    else:
        out["ci95"] = list(bootstrap_ci(d))
    if with_audit:
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
        sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
        import engine.core.paths  # noqa: F401  (loads src/engine before tests/ shadows it)
        from lab import recordings
        from lab.stages import lidar as stage_lidar
        from lab.stages.audit import audit
        from lab.store import runs

        rid = RUNS[rec]
        reader = stage_lidar.open_reader(recordings.get_recording(runs.get_run(rid)["request"]["recording"]) or {})
        a = audit(rid, hz, ev, reader)
        out["audit"] = {"speech": a["speech"], "beeps": a["beeps"]}
    return out


def evaluate(case: str, extra: dict[str, Any] | None = None, label: str = "adhoc", recs: list[str] | None = None,
             baseline_slims: dict[str, dict[str, Any]] | None = None, reuse: bool = False,
             truths: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
    """All recordings of one variant: {"recs": {rec: metrics}, "pooled": {...}}. Pooled vs-baseline diffs are concatenated."""
    recs = recs or list(RUNS)
    per: dict[str, dict[str, Any]] = {}
    alldiff: list[float] = []
    for rec in recs:
        tr = (truths or {}).get(rec) or truth_of(rec)
        hz, ev = run_variant(rec, case, extra, OUT / label / case / rec, reuse)
        base = (baseline_slims or {}).get(rec)
        per[rec] = score_variant(rec, hz, ev, tr, base)
        if base is not None:
            alldiff += paired_diff(tr["slim"], per[rec]["_slim"], base)
        print(case, rec, json.dumps({k: v for k, v in per[rec].items() if not k.startswith("_")})[:300], flush=True)
    pooled = pool(per)
    if baseline_slims is not None:
        pooled["vsBaseline"] = {"n": len(alldiff), "meanDiff": round(stats.mean(alldiff), 4) if alldiff else None,
                                "ci95": list(bootstrap_ci(alldiff))}
    return {"recs": per, "pooled": pooled}


def loro(fit: Callable[[list[str]], dict[str, Any]], case: str, label: str = "loro",
         baseline_slims: dict[str, dict[str, Any]] | None = None, recs: list[str] | None = None,
         reuse: bool = False) -> dict[str, Any]:
    """Leave-one-recording-out: for each held-out recording ``fit(train recs)`` returns the collision overrides fitted on the
    other recordings; the variant runs on the held-out recording only. Returns {"params": {held-out: overrides},
    "result": the pooled-over-held-out evaluate()-style dict}."""
    recs = recs or list(RUNS)
    per: dict[str, dict[str, Any]] = {}
    params: dict[str, Any] = {}
    alldiff: list[float] = []
    for held in recs:
        extra = fit([r for r in recs if r != held])
        params[held] = extra
        tr = truth_of(held)
        hz, ev = run_variant(held, case, extra, OUT / label / case / held, reuse)
        base = (baseline_slims or {}).get(held)
        per[held] = score_variant(held, hz, ev, tr, base)
        if base is not None:
            alldiff += paired_diff(tr["slim"], per[held]["_slim"], base)
    pooled = pool(per)
    if baseline_slims is not None:
        pooled["vsBaseline"] = {"n": len(alldiff), "meanDiff": round(stats.mean(alldiff), 4) if alldiff else None,
                                "ci95": list(bootstrap_ci(alldiff))}
    return {"params": params, "result": {"recs": per, "pooled": pooled}}


def baseline_slims_of(path: str | Path, case: str) -> dict[str, dict[str, Any]]:
    """The slim hazards of a finished label's case (from its kept files), for ``paired_diff``."""
    b = _load(Path(path))
    d = Path(b["dir"]) / case
    return {rec: slim(_load(d / rec / "hazards.json")) for rec in b["cases"][case]["recs"]}


def _clean(o: Any) -> Any:
    if isinstance(o, dict):
        return {k: _clean(v) for k, v in o.items() if not k.startswith("_")}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    return o


def audit_sum(recs: dict[str, Any], kind: str) -> str:
    """Pooled audit tally "real/wrong/phantom (total)" of ``kind`` ("speech" / "beeps") over the recordings."""
    tot: dict[str, int] = {}
    for r in recs.values():
        for k, v in ((r.get("audit") or {}).get(kind) or {}).items():
            tot[k] = tot.get(k, 0) + int(v)
    if not tot:
        return "-"
    return f"{tot.get('real', 0)}/{tot.get('wrong', 0)}/{tot.get('phantom', 0)} ({tot.get('total', 0)})"


def markdown(res: dict[str, Any]) -> str:
    """The pooled table (one row per case), then one table per case with the recordings."""
    L = [f"# sensor_ab `{res['label']}`", "", f"overrides: `{json.dumps(res.get('overrides') or {})}`"
         + (f"; baseline: `{res['baseline']}`" if res.get("baseline") else ""), "",
         "Pooled (objects <= 20 m of the truth; dev = |distance - truth| in m; bias = variant - truth)", "",
         "| case | n | mean | median | bias 0-3 | 3-6 | 6-10 | 10-20 | CI95 | clock hrs | speech match | beep match | audit speech r/w/p | audit beeps r/w/p |",
         "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]

    def f(x: Any) -> str:
        return "-" if x is None else (f"{x:.2f}" if isinstance(x, float) else str(x))

    for case, c in res["cases"].items():
        p = c["pooled"]
        bb = p.get("bins", {})
        ci = (p.get("vsBaseline") or {}).get("ci95") or p.get("ci95")
        tag = "d" if p.get("vsBaseline") else ""
        a_sp, a_bp = audit_sum(c["recs"], "speech"), audit_sum(c["recs"], "beeps")
        L.append(
            f"| {case} | {p['n']} | {f(p.get('mean'))} | {f(p.get('median'))} | "
            + " | ".join(f(bb.get(k, {}).get("bias")) for k in ("0-3m", "3-6m", "6-10m", "10-20m"))
            + f" | {tag}{f(ci[0]) if ci else '-'}..{f(ci[1]) if ci else '-'} | {f(p.get('clockMean'))} | "
            f"{p['speech']['matched']}/{p['speech']['truth']} | {p['beeps']['matched']}/{p['beeps']['truth']} | "
            f"{a_sp} | {a_bp} |"
        )
    L.append("")
    for case, c in res["cases"].items():
        L += [f"## {case}", "", "| rec | n | mean | median | bias | clock hrs | heading dev deg | cam H truth / var | step truth / var | speech | beeps | audit speech | audit beeps |",
              "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
        for rec, r in c["recs"].items():
            d = r["dev"]
            L.append(
                f"| {rec} | {d.get('n')} | {f(d.get('mean'))} | {f(d.get('median'))} | {f(d.get('bias'))} | {f(d.get('clockMean'))} | "
                f"{f(r.get('headingMeanDeg'))} | {f(r['camH']['truth'])} / {f(r['camH']['variant'])} | "
                f"{f(r['step']['truth'])} / {f(r['step']['variant'])} | {r['speech']['matched']}/{r['speech']['truth']} (+{r['speech']['variant'] - r['speech']['matched']}) | "
                f"{r['beeps']['matched']}/{r['beeps']['truth']} (+{r['beeps']['variant'] - r['beeps']['matched']}) | "
                f"{audit_sum({rec: r}, 'speech')} | {audit_sum({rec: r}, 'beeps')} |"
            )
        L.append("")
    return "\n".join(L)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--label", required=True)
    ap.add_argument("--cases", default=",".join(CASES))
    ap.add_argument("--recs", default=",".join(RUNS))
    ap.add_argument("--overrides", default="{}", help="JSON of collision dotted keys applied to every case")
    ap.add_argument("--baseline", default=None, help="a finished label's results .json: the CI is of (variant - baseline)")
    ap.add_argument("--reuse", action="store_true", help="reuse kept variants of this label")
    ap.add_argument("--pair", default="track", choices=["track", "geom"],
                    help="object pairing: track = frame + track id (v26.5.15); geom = per frame same class + bearing + box overlap (v26.5.17)")
    ap.add_argument("--runs", default=None, help="v26.5.19: variant runs {rec: run id} (JSON or a file): the cases use those runs' stored "
                    "depth, the truth stays the default runs' c1")
    ap.add_argument("--extra-runs", default=None, help="v26.6.9: more truth runs {rec number: run id} (JSON), e.g. the ARKit walks "
                    "0024 / 0025 / 0026 (the default set is the four GPS-only walks); pass them in --recs")
    ap.add_argument("--truth", default=None, help="the truth collision id (default: the latest finished collision of each run)")
    a = ap.parse_args()
    if a.extra_runs:
        RUNS.update({str(k): str(v) for k, v in json.loads(a.extra_runs).items()})
    set_pair(a.pair)
    set_runs(load_runs(a.runs))
    extra = json.loads(a.overrides)
    recs = a.recs.split(",")
    OUT.mkdir(parents=True, exist_ok=True)
    print(f"free disk: {free_gb():.0f} GB", flush=True)
    truths = {r: truth_of(r, a.truth) for r in recs}
    res: dict[str, Any] = {"label": a.label, "pair": a.pair, "runs": VRUNS, "overrides": extra, "baseline": a.baseline, "dir": str(OUT / a.label), "cases": {}}
    for case in a.cases.split(","):
        bs = baseline_slims_of(a.baseline, case) if a.baseline else None
        res["cases"][case] = evaluate(case, extra, a.label, recs, bs, a.reuse, truths)
        clean = _clean(res)
        (OUT / f"{a.label}.json").write_text(json.dumps(clean, indent=1))  # saved after every case
        (OUT / f"{a.label}.md").write_text(markdown(clean))
    print((OUT / f"{a.label}.md").read_text())


if __name__ == "__main__":
    main()
