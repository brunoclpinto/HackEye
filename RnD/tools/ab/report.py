"""v26.5.20 (W3): the decision tables of the sensor-case x depth-profile matrix (``matrix.py`` jobs) against the hindsight truth.

    python tools/ab/report.py --rows current,da2-refit,hkm-depth,hkm-depth-plane --cases N,L,G,I,LG,LI,GI,LGI --ref da2-refit --out /debug/lab/sensor_ab/m20/report

Per case and group of recordings (``loro`` = 0014 + 0018 + 0019, each scored with its leave-one-out profile; ``0021`` = the held-out recording) one
table, rows = profiles: hindsight distance error (all / near field T < 6 m / per band of T, static vs mover), the paired difference vs the reference
row with a seed-0 bootstrap 95 % CI (all objects and near field), the old c1 deviation (continuity), warnings vs c1 (missed / late / extra, cost
diff CI, tracks first warned beyond 8 m = DA2-dependent), speech / beep match and audit wrong. Then the verdict matrix (case x profile): ``BETTER``
= the ship rule (distance CI < 0 in the hindsight truth AND the near field, missed warnings down, warning-cost CI < 0, guard: speech / beep match
not lower, audit wrong not higher), ``tie`` = nothing significantly worse, ``WORSE`` otherwise; the failing legs are listed
(d = distance, n = near field, m = missed, c = cost, g = guard). The bootstrap resamples objects (numpy, seed 0, 1000 resamples)."""

from __future__ import annotations

import argparse
import json
import statistics as stats
import sys
from pathlib import Path
from typing import Any

import numpy as np

sys.path.insert(0, "tools")
sys.path.insert(0, str(Path(__file__).parent))
import hindscore as hs  # noqa: E402
import matrix as mx  # noqa: E402
import sensor_ab as ab  # noqa: E402
import warn_timing as wt  # noqa: E402

GROUPS = {"loro": ["0014", "0018", "0019"], "0021": ["0021"]}
FAR_M = 8.0
_C1: dict[str, Any] = {}
_TR: dict[str, Any] = {}


def np_ci(vals: list[float], n: int = 1000, seed: int = 0) -> tuple[float, float]:
    """Percentile bootstrap 95 % CI of the mean (numpy, seed 0)."""
    if not vals:
        return (0.0, 0.0)
    v = np.asarray(vals, float)
    rng = np.random.default_rng(seed)
    k = len(v)
    means = np.empty(n)
    for i in range(n):
        means[i] = v[rng.integers(0, k, k)].mean()
    return (round(float(np.percentile(means, 2.5)), 4), round(float(np.percentile(means, 97.5)), 4))


def c1_of(rec: str) -> dict[str, Any]:
    if rec not in _C1:
        ab.set_pair("geom")
        _C1[rec] = ab.truth_of(rec, "c1")
        _TR[rec] = hs.load_truth(rec)
    return _C1[rec]


_FAR: dict[str, set[Any]] = {}


def far_tracks(rec: str) -> set[Any]:
    """c1 danger-warned track ids whose first warning is beyond ``FAR_M`` (the hazard's c1 distance at that time): DA2-dependent."""
    if rec in _FAR:
        return _FAR[rec]
    tr = c1_of(rec)
    first = wt.first_warnings(tr["ev"])
    by_tid: dict[Any, list[tuple[float, float]]] = {}
    for f in tr["hz"]["frames"]:
        for h in f.get("hazards", []):
            if h.get("trackId") is not None and h.get("distanceM") is not None:
                by_tid.setdefault(h["trackId"], []).append((float(f["t"]), float(h["distanceM"])))
    far = set()
    for tid, (t, _lab) in first.items():
        obs = by_tid.get(tid)
        if obs and min(obs, key=lambda o: abs(o[0] - t))[1] > FAR_M:
            far.add(tid)
    _FAR[rec] = far
    return far


class Cell:
    """One (row, case, group): the pooled pairs and counts over the group's recordings."""

    def __init__(self, row: str, case: str, recs: list[str], out: Path) -> None:
        self.row, self.case, self.recs = row, case, recs
        self.pairs: list[hs.Pair] = []
        self.c1dev: list[float] = []
        self.warn: dict[str, Any] = {"truth": 0, "miss": 0, "extra": 0, "late": 0}
        self.cost: dict[tuple[str, Any], float] = {}
        self.cost_far: set[tuple[str, Any]] = set()
        self.guard = {"sp": 0, "spT": 0, "bp": 0, "bpT": 0, "spW": 0, "bpW": 0}
        for rec in recs:
            tr = c1_of(rec)
            j = mx.load_job(row, case, rec, out)
            sl = j["slim"]
            self.pairs += [((rec, *p[0]), *p[1:]) for p in hs.hpairs(tr["slim"], sl, _TR[rec])]  # keys unique across recordings
            self.c1dev += [abs(p[2] - p[1]) for p in ab.pairs(tr["slim"], sl, mode="geom")]
            w = wt.timing(tr["ev"], j["events"])
            self.warn["truth"] += w["truth"]
            self.warn["miss"] += w["miss"]
            self.warn["extra"] += w["extra"]
            self.warn["late"] += w["lateN"]
            far = far_tracks(rec)
            for k, c in w["cost"].items():
                self.cost[(rec, k)] = c
                if k in far:
                    self.cost_far.add((rec, k))
            sp, bp = ab.match_events(tr["ev"], j["events"], "speech"), ab.match_events(tr["ev"], j["events"], "beeps")
            self.guard["sp"] += sp["matched"]
            self.guard["spT"] += sp["truth"]
            self.guard["bp"] += bp["matched"]
            self.guard["bpT"] += bp["truth"]
            a = j.get("audit") or {}
            self.guard["spW"] += int((a.get("speech") or {}).get("wrong", 0))
            self.guard["bpW"] += int((a.get("beeps") or {}).get("wrong", 0))
        self.stats = hs.band_stats(self.pairs)


def diff_vs(cell: Cell, ref: Cell) -> dict[str, Any]:
    """Paired differences (cell - ref): distance (all objects, near field), warning cost; mean + CI."""
    d = hs.paired_dev_diff(cell.pairs, ref.pairs)
    dn = hs.paired_dev_diff(cell.pairs, ref.pairs, near_only=True)
    ck = [cell.cost[k] - ref.cost[k] for k in cell.cost if k in ref.cost]
    ckn = [cell.cost[k] - ref.cost[k] for k in cell.cost if k in ref.cost and k not in cell.cost_far]

    def m(v: list[float]) -> dict[str, Any]:
        return {"n": len(v), "mean": round(stats.mean(v), 4) if v else None, "ci": list(np_ci(v))}

    return {"dist": m(d), "near": m(dn), "cost": m(ck), "costNear": m(ckn)}


def verdict(cell: Cell, ref: Cell, df: dict[str, Any]) -> tuple[str, str]:
    """(BETTER | tie | WORSE, failing legs) of ``cell`` vs ``ref``."""
    legs = {
        "d": df["dist"]["ci"][1] < 0,
        "n": df["near"]["ci"][1] < 0,
        "m": cell.warn["miss"] < ref.warn["miss"],
        "c": df["cost"]["ci"][1] < 0,
        "g": cell.guard["sp"] >= ref.guard["sp"] and cell.guard["bp"] >= ref.guard["bp"]
        and cell.guard["spW"] <= ref.guard["spW"] and cell.guard["bpW"] <= ref.guard["bpW"],
    }
    if all(legs.values()):
        return "BETTER", ""
    worse = (df["dist"]["ci"][0] > 0 or df["near"]["ci"][0] > 0 or df["cost"]["ci"][0] > 0
             or cell.warn["miss"] > ref.warn["miss"] or not legs["g"])
    return ("WORSE" if worse else "tie"), "".join(k for k, v in legs.items() if not v)


def tier(better: bool, worse: bool) -> str:
    return "BETTER" if better else ("WORSE" if worse else "tie")


def split_verdicts(cell: Cell, ref: Cell, df: dict[str, Any]) -> tuple[str, str]:
    """(distance verdict, warning verdict): the distance legs (hindsight CI, near-field CI) apart from the warning legs (missed, cost CI, guard)."""
    d = tier(df["dist"]["ci"][1] < 0 and df["near"]["ci"][1] < 0, df["dist"]["ci"][0] > 0 or df["near"]["ci"][0] > 0)
    g_ok = (cell.guard["sp"] >= ref.guard["sp"] and cell.guard["bp"] >= ref.guard["bp"]
            and cell.guard["spW"] <= ref.guard["spW"] and cell.guard["bpW"] <= ref.guard["bpW"])
    w = tier(cell.warn["miss"] < ref.warn["miss"] and df["cost"]["ci"][1] < 0 and g_ok,
             df["cost"]["ci"][0] > 0 or cell.warn["miss"] > ref.warn["miss"] or not g_ok)
    return d, w


def fmt(x: Any, nd: int = 2) -> str:
    return "-" if x is None else f"{x:.{nd}f}"


def row_cells(st: dict[str, Any]) -> list[str]:
    def c(k: str) -> str:
        s = st.get(k, {"n": 0})
        return "-" if not s["n"] else f"{s['mean']:.2f} ({s['n']})"

    return [f"{fmt(st['all'].get('mean'))} / {fmt(st['all'].get('median'))}", c("near")] + [c(f"static {lo}-{hi}") for lo, hi in hs.BANDS] + [c(f"mover {lo}-{hi}") for lo, hi in hs.BANDS]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--rows", default="current,da2-refit,hkm-depth,hkm-depth-plane")
    ap.add_argument("--cases", default="N,L,G,I,LG,LI,GI,LGI")
    ap.add_argument("--ref", default="da2-refit")
    ap.add_argument("--out", default="/debug/lab/sensor_ab/m20/report")
    ap.add_argument("--jobs", default=str(mx.OUT))
    a = ap.parse_args()
    rows, cases, jobs = a.rows.split(","), a.cases.split(","), Path(a.jobs)
    res: dict[str, Any] = {"rows": rows, "ref": a.ref, "cases": {}}
    md = [f"# matrix report (reference row {a.ref}; hindsight truth)", ""]
    verd: dict[str, dict[str, dict[str, str]]] = {}
    sverd: dict[str, dict[str, dict[str, str]]] = {}
    for case in cases:
        res["cases"][case] = {}
        for gname, recs in GROUPS.items():
            cells = {r: Cell(r, case, recs, jobs) for r in rows}
            ref = cells[a.ref]
            res["cases"][case][gname] = {}
            md += [f"## case {case}, {gname} ({', '.join(recs)})", "",
                   "| profile | hindsight mean / median m | near <6 m | static 0-3 | 3-6 | 6-10 | 10-20 | 20-30 | mover 0-3 | 3-6 | 6-10 | 10-20 | 20-30 |",
                   "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
            for r in rows:
                md.append(f"| {r} | " + " | ".join(row_cells(cells[r].stats)) + " |")
            md += ["", "| profile | diff vs ref, all [CI] | diff near [CI] | old c1 mean / median | missed / late / extra (of truth) | cost diff [CI]: all tracks / without tracks first warned beyond 8 m (DA2-dependent) | speech / beeps match | audit wrong sp / bp | verdict |",
                   "|---|---|---|---|---|---|---|---|---|"]
            for r in rows:
                c = cells[r]
                df = None if r == a.ref else diff_vs(c, ref)
                v = ("-", "") if df is None else verdict(c, ref, df)
                verd.setdefault(case, {}).setdefault(gname, {})[r] = v[0] + (f" ({v[1]})" if v[1] else "")
                sv = split_verdicts(c, ref, df) if df is not None else ("-", "-")
                sverd.setdefault(case, {}).setdefault(gname, {})[r] = f"{sv[0]} / {sv[1]}"
                dd = "" if df is None else f"{fmt(df['dist']['mean'])} [{fmt(df['dist']['ci'][0])}, {fmt(df['dist']['ci'][1])}]"
                dn = "" if df is None else f"{fmt(df['near']['mean'])} [{fmt(df['near']['ci'][0])}, {fmt(df['near']['ci'][1])}]"
                cd = "" if df is None else f"{fmt(df['cost']['mean'])} [{fmt(df['cost']['ci'][0])}, {fmt(df['cost']['ci'][1])}] / {fmt(df['costNear']['mean'])} [{fmt(df['costNear']['ci'][0])}, {fmt(df['costNear']['ci'][1])}]"
                w = c.warn
                g = c.guard
                md.append(f"| {r} | {dd} | {dn} | {fmt(stats.mean(c.c1dev) if c.c1dev else None)} / {fmt(stats.median(c.c1dev) if c.c1dev else None)} | "
                          f"{w['miss']} / {w['late']} / {w['extra']} (of {w['truth']}) | {cd} | {g['sp']}/{g['spT']} , {g['bp']}/{g['bpT']} | {g['spW']} / {g['bpW']} | {v[0]} {v[1]} |")
                res["cases"][case][gname][r] = {"stats": c.stats, "diff": df, "verdict": v, "warn": w, "guard": g,
                                                 "c1": [round(stats.mean(c.c1dev), 4) if c.c1dev else None, len(c.c1dev)]}
            md.append("")
    md += ["## Verdict matrix (case x profile, vs " + a.ref + ")", ""]
    for gname in GROUPS:
        md += [f"### {gname}", "", "| case | " + " | ".join(r for r in rows if r != a.ref) + " |", "|---|" + "---|" * (len(rows) - 1)]
        for case in cases:
            md.append(f"| {case} | " + " | ".join(verd[case][gname][r] for r in rows if r != a.ref) + " |")
        md.append("")
    md += ["", "## Split verdict matrix: distance (hindsight + near field) / warnings (missed, cost, guard vs c1)", ""]
    for gname in GROUPS:
        md += [f"### {gname}", "", "| case | " + " | ".join(r for r in rows if r != a.ref) + " |", "|---|" + "---|" * (len(rows) - 1)]
        for case in cases:
            md.append(f"| {case} | " + " | ".join(sverd[case][gname][r] for r in rows if r != a.ref) + " |")
        md.append("")
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.with_suffix(".md").write_text("\n".join(md))
    out.with_suffix(".json").write_text(json.dumps(res, indent=1, default=str))
    print("\n".join(md))


if __name__ == "__main__":
    main()
