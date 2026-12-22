"""v26.5.16 (W2): grid + leave-one-recording-out selection for the correction candidates that have one scalar knob family.

For each candidate (a named collision-override dict) the case's variant is run on every recording (kept under
``/debug/lab/sensor_ab/<label>-<name>/<case>/<rec>/``); then for each held-out recording the candidate (or "off" = the uncorrected
baseline) with the lowest mean paired deviation on the other three is chosen and scored on the held-out one.
The pooled (corrected - uncorrected) per-object |dev| differences over the 4 held-out recordings give the bootstrap CI.

    docker exec rnd-lab-1 sh -c "cd /rnd && python tools/ab/grid_loro.py --label a3 --case L \\
        --grid '{\"s93\": {\"calibration.noLidar.heightScale\": 0.93}, ...}'"
"""
from __future__ import annotations

import argparse
import json
import statistics as stats
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))
import sensor_ab as ab  # noqa: E402

BASELINE = "/debug/lab/sensor_ab/baseline.json"


def mean_dev(truth: dict[str, Any], var: dict[str, Any]) -> float:
    d = [abs(p[2] - p[1]) for p in ab.pairs(truth, var)]
    return stats.mean(d) if d else float("inf")


def _clocks(prs: list) -> list[int]:
    return [c for c in (ab.clock_dev(p[3][0], p[4][0]) for p in prs) if c is not None]


def select_loro(devs: dict[str, dict[str, list[float]]], recs: list[str]) -> dict[str, str]:
    """devs[name][rec] = per-object |dev| list (name "off" = the uncorrected). Per held-out rec: the name with the lowest pooled
    mean on the other recordings."""
    pick = {}
    for held in recs:
        best = None
        for name, per in devs.items():
            v = [x for r in recs if r != held for x in per[r]]
            m = stats.mean(v) if v else float("inf")
            if best is None or m < best[0] - 1e-12:
                best = (m, name)
        pick[held] = best[1]  # type: ignore[index]
    return pick


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", required=True)
    ap.add_argument("--case", default="L")
    ap.add_argument("--grid", required=True, help="JSON {name: {dotted key: value}}")
    ap.add_argument("--baseline", default=BASELINE)
    ap.add_argument("--recs", default=",".join(ab.RUNS))
    ap.add_argument("--reuse", action="store_true")
    ap.add_argument("--pair", default="track", choices=["track", "geom"], help="object pairing (sensor_ab.set_pair)")
    ap.add_argument("--only", default="", help="comma list of grid names to run (default all)")
    a = ap.parse_args()
    ab.set_pair(a.pair)
    grid = json.loads(a.grid)
    if a.only:
        grid = {k: v for k, v in grid.items() if k in a.only.split(",")}
    recs = a.recs.split(",")
    truths = {r: ab.truth_of(r) for r in recs}
    base = ab.baseline_slims_of(a.baseline, a.case)
    devs: dict[str, dict[str, list[float]]] = {"off": {}}
    clk: dict[str, dict[str, list[int]]] = {"off": {}}  # v26.5.17: clock-hour deviation of the paired objects
    diffs: dict[str, dict[str, list[float]]] = {}
    for r in recs:
        devs["off"][r] = [abs(p[2] - p[1]) for p in ab.pairs(truths[r]["slim"], base[r])]
        clk["off"][r] = _clocks(ab.pairs(truths[r]["slim"], base[r]))
    for name, extra in grid.items():
        devs[name], diffs[name], clk[name] = {}, {}, {}
        for r in recs:
            hz, ev = ab.run_variant(r, a.case, extra, ab.OUT / f"{a.label}-{name}" / a.case / r, a.reuse)
            sv = ab.slim(hz)
            devs[name][r] = [abs(p[2] - p[1]) for p in ab.pairs(truths[r]["slim"], sv)]
            clk[name][r] = _clocks(ab.pairs(truths[r]["slim"], sv))
            diffs[name][r] = ab.paired_diff(truths[r]["slim"], sv, base[r])
            print(name, r, round(mean_dev(truths[r]["slim"], sv), 3), "base", round(mean_dev(truths[r]["slim"], base[r]), 3), flush=True)
    pick = select_loro(devs, recs)
    pooled = [x for r in recs for x in (diffs[pick[r]][r] if pick[r] != "off" else [])]
    out = {"pair": a.pair, "pick": pick,
           "clock": {n: round(stats.mean([x for r in recs for x in clk[n][r]] or [0]), 4) for n in clk},
           "n": {n: sum(len(devs[n][r]) for r in recs) for n in devs}, "grid": {n: {r: round(stats.mean(devs[n][r]), 4) for r in recs} for n in devs},
           "pooled": {n: round(stats.mean([x for r in recs for x in devs[n][r]]), 4) for n in devs},
           "looDiff": {"n": len(pooled), "mean": round(stats.mean(pooled), 4) if pooled else None,
                       "ci95": list(ab.bootstrap_ci(pooled))}}
    # whole-set (not LORO) diff per candidate with CI for reference
    out["fullDiff"] = {n: {"mean": round(stats.mean(x for r in recs for x in diffs[n][r]), 4),
                           "ci95": list(ab.bootstrap_ci([x for r in recs for x in diffs[n][r]]))} for n in diffs}
    print(json.dumps(out, indent=1))
    (ab.OUT / f"{a.label}-loro.json").write_text(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
