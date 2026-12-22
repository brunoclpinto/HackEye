"""v26.5.17 (W2): one table for kept variants vs a baseline label dir: paired distance deviation (``--pair geom`` default), the
(candidate - baseline) per-object diff with its seed-0 bootstrap CI, the clock-hour deviation, the warning-timing cost diff
(``warn_timing``) and the guard (speech / beep match vs the truth, audit wrong).

    python tools/ab/compare.py <case> <baseline-label-dir> <label-dir> [<label-dir> ...]      (dirs under /debug/lab/sensor_ab;
    a grid_loro label dir is ``<label>-<name>``)"""
from __future__ import annotations

import json
import statistics as stats
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, "tools")
import sensor_ab as ab  # noqa: E402
import warn_timing as wt  # noqa: E402


def load(label: str, case: str, rec: str) -> tuple[dict, list]:
    d = ab.OUT / label / case / rec
    e = json.loads((d / "events.json").read_text())
    return json.loads((d / "hazards.json").read_text()), e["events"] if isinstance(e, dict) else e


def table(case: str, base: str, labels: list[str], pair: str = "geom", audit: bool = True, recs: list[str] | None = None) -> list[dict]:
    ab.set_pair(pair)
    recs = recs or list(ab.RUNS)
    truths = {r: ab.truth_of(r) for r in recs}
    bl = {r: load(base, case, r) for r in recs}
    bsl = {r: ab.slim(bl[r][0]) for r in recs}
    bw = {r: wt.timing(truths[r]["ev"], bl[r][1]) for r in recs}
    rows = []
    for lb in [base] + labels:
        dev, ck, diff, wdiff = [], [], [], []
        wn = {"truth": 0, "miss": 0, "extra": 0, "lateN": 0}  # v26.5.19: missed / late / extra warnings, pooled
        g = {"sp": 0, "bp": 0, "spWrong": 0, "bpWrong": 0}
        for r in recs:
            hz, ev = bl[r] if lb == base else load(lb, case, r)
            sv = ab.slim(hz)
            prs = ab.pairs(truths[r]["slim"], sv)
            dev += [abs(p[2] - p[1]) for p in prs]
            ck += [c for c in (ab.clock_dev(p[3][0], p[4][0]) for p in prs) if c is not None]
            if lb != base:
                diff += ab.paired_diff(truths[r]["slim"], sv, bsl[r])
                wdiff += wt.cost_diff(wt.timing(truths[r]["ev"], ev), bw[r])
            wt_ = bw[r] if lb == base else wt.timing(truths[r]["ev"], ev)
            for k in wn:
                wn[k] += wt_[k]
            sc = ab.score_variant(r, hz, ev, truths[r], with_audit=audit)
            g["sp"] += sc["speech"]["matched"]
            g["bp"] += sc["beeps"]["matched"]
            if audit:
                g["spWrong"] += sc["audit"]["speech"]["wrong"]
                g["bpWrong"] += sc["audit"]["beeps"]["wrong"]
        rows.append({"label": lb, "n": len(dev), "mean": round(stats.mean(dev), 4), "median": round(stats.median(dev), 3),
                     "clock": round(stats.mean(ck), 4) if ck else None,
                     "diff": None if lb == base else {"mean": round(stats.mean(diff), 4), "ci95": list(ab.bootstrap_ci(diff))},
                     "warnDiff": None if lb == base else {"mean": round(stats.mean(wdiff), 4), "ci95": list(ab.bootstrap_ci(wdiff))},
                     "warn": wn, "guard": g})
    return rows


if __name__ == "__main__":
    args = sys.argv[1:]
    recs = None
    if "--recs" in args:  # v26.5.19: only these recordings (e.g. 0021 for the L / LI cases)
        i = args.index("--recs")
        recs = args[i + 1].split(",")
        del args[i:i + 2]
    for row in table(args[0], args[1], args[2:], recs=recs):
        print(json.dumps(row), flush=True)
