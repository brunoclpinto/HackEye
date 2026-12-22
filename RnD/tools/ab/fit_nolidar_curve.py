"""v26.5.16 A1: leave-one-recording-out fit of the no-LiDAR distance curve (``depth.mobile.noLidar.curve``).

Fit on the training recordings' uncorrected variant (``--baseline`` = a finished ``sensor_ab`` label): for each knot the median of
truth / variant distance over the objects whose variant distance lies within the knot's log-distance cell (the geometric mid-points
to the neighbouring knots; the end knots reach to 0 / 20 m). ``--mono`` makes the corrected distance ``d * f(d)`` non-decreasing
(pool-adjacent-violators on d * f). Score = ``sensor_ab.loro`` on the held-out recording, CI of (corrected - baseline).

    docker exec rnd-lab-1 sh -c "cd /rnd && python tools/ab/fit_nolidar_curve.py --label a1_5k --knots 1,3,6,10,20 \\
        --baseline /debug/lab/sensor_ab/baseline2.json"
"""

from __future__ import annotations

import argparse
import json
import math
import statistics as stats
import sys
from typing import Any

sys.path.insert(0, "tools/ab")
import sensor_ab as sa  # noqa: E402


def _wmedian(vals: list[float], w: list[float]) -> float:
    """Weighted median: the factor f minimising sum |f * v - t| over a cell is the median of t / v with weights v."""
    order = sorted(range(len(vals)), key=lambda i: vals[i])
    half = sum(w) / 2.0
    acc = 0.0
    for i in order:
        acc += w[i]
        if acc >= half:
            return vals[i]
    return vals[order[-1]]


def fit_curve(truth: dict[str, dict[str, Any]], var: dict[str, dict[str, Any]], recs: list[str], knots: list[float],
              mono: bool = False, shrink: float = 1.0, max_var: float = 12.0, wmed: bool = False) -> list[list[float]]:
    """Per-knot median truth/variant ratio over ``recs`` (``var`` = the uncorrected variants' slims, ``truth`` the truths' slims)."""
    prs = []
    for r in recs:
        prs += [(p[2], p[1]) for p in sa.pairs(truth[r], var[r]) if 0 < p[2] <= max_var]  # the paired set is truth <= 20 m: a variant distance near 20 is censored (ratio biased low)
    edges = [0.0] + [math.sqrt(a * b) for a, b in zip(knots, knots[1:])] + [1e9]
    fac = []
    for i, k in enumerate(knots):
        cell = [(v, t) for v, t in prs if edges[i] <= v < edges[i + 1]]
        f = (_wmedian([t / v for v, t in cell], [v for v, _ in cell]) if wmed else stats.median([t / v for v, t in cell])) if len(cell) >= 20 else 1.0
        fac.append(1.0 + shrink * (f - 1.0))
    if mono:  # d * f must not decrease: pool adjacent violators on the corrected knot distance
        y = [k * f for k, f in zip(knots, fac)]
        blocks = [[v, 1] for v in y]
        i = 0
        while i < len(blocks) - 1:
            if blocks[i][0] > blocks[i + 1][0]:
                a, b = blocks[i], blocks[i + 1]
                blocks[i:i + 2] = [[(a[0] * a[1] + b[0] * b[1]) / (a[1] + b[1]), a[1] + b[1]]]
                i = max(i - 1, 0)
            else:
                i += 1
        y = [b[0] for b in blocks for _ in range(b[1])]
        fac = [v / k for v, k in zip(y, knots)]
    return [[k, round(f, 4)] for k, f in zip(knots, fac)]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", required=True)
    ap.add_argument("--cases", default="L,LG")
    ap.add_argument("--knots", default="1,3,6,10,20")
    ap.add_argument("--mono", action="store_true")
    ap.add_argument("--wmed", action="store_true", help="per-knot weighted median (weights = variant distance): minimises the mean |dev|")
    ap.add_argument("--shrink", type=float, default=1.0)
    ap.add_argument("--maxvar", type=float, default=12.0, help="fit only on objects whose variant distance is <= this (truth<=20 censoring)")
    ap.add_argument("--baseline", required=True)
    ap.add_argument("--reuse", action="store_true")
    a = ap.parse_args()
    knots = [float(k) for k in a.knots.split(",")]
    truths = {r: sa.truth_of(r) for r in sa.RUNS}
    out: dict[str, Any] = {"label": a.label, "knots": knots, "mono": a.mono, "cases": {}}
    for case in a.cases.split(","):
        bs = sa.baseline_slims_of(a.baseline, case)
        ts = {r: truths[r]["slim"] for r in sa.RUNS}

        def fit(train: list[str]) -> dict[str, Any]:
            return {"depth.mobile.noLidar.curve": fit_curve(ts, bs, train, knots, a.mono, a.shrink, a.maxvar, a.wmed)}

        res = sa.loro(fit, case, a.label, bs, reuse=a.reuse)
        out["cases"][case] = sa._clean(res)
        print(case, json.dumps(res["params"]), json.dumps({k: v for k, v in res["result"]["pooled"].items() if k in ("mean", "median", "vsBaseline", "speech", "beeps")}), flush=True)
        (sa.OUT / f"{a.label}.json").write_text(json.dumps(out, indent=1))
        sa_md = {"label": a.label, "overrides": {"loro": True, "knots": knots, "mono": a.mono}, "baseline": a.baseline,
                 "cases": {c: v["result"] for c, v in out["cases"].items()}}
        (sa.OUT / f"{a.label}.md").write_text(sa.markdown(sa_md))


if __name__ == "__main__":
    main()
