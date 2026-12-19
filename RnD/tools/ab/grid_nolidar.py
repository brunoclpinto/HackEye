"""v26.5.16 A2: grid over the no-LiDAR formula keys, scored per recording, LORO pick, pooled CI of (picked - baseline).

Every candidate is a dict of collision dotted keys (``distance.planeTrack.gain`` / ``.gamma`` / ``.hRefUnits`` / ``.emaSeconds``,
``depth.mobile.objectFactorNoLidar``); all four recordings run once per candidate (kept under ``/debug/lab/sensor_ab/<label>/<case>/<rec>/``,
reused when present). The LORO pick for a held-out recording = the candidate with the lowest mean |dev| summed over the other three.

    docker exec rnd-lab-1 sh -c "cd /rnd && python tools/ab/grid_nolidar.py run --label a2g --case L --grid grid.json --shard 0/3 \\
        --baseline /debug/lab/sensor_ab/baseline2.json"
    docker exec rnd-lab-1 sh -c "cd /rnd && python tools/ab/grid_nolidar.py pick --label a2g --case L --baseline ..."

``grid.json`` = {"candidates": {"name": {dotted keys}, ...}}. ``run`` writes ``<label>/<case>/_cand/<name>.json`` (per recording sum |dev| and n);
``pick`` does the LORO selection (scores the pick from the kept variants, with the audit) and writes ``<label>.json`` + ``.md``."""

from __future__ import annotations

import argparse
import json
import statistics as stats
import sys
from typing import Any

sys.path.insert(0, "tools/ab")
import sensor_ab as sa  # noqa: E402


def cand_dir(label: str, case: str):
    d = sa.OUT / label / case / "_cand"
    d.mkdir(parents=True, exist_ok=True)
    return d


def run(a: argparse.Namespace) -> None:
    grid = json.loads(open(a.grid).read())["candidates"]
    names = sorted(grid)
    i, n = (int(x) for x in a.shard.split("/"))
    truths = {r: sa.truth_of(r) for r in sa.RUNS}
    for name in names[i::n]:
        out = cand_dir(a.label, a.case) / f"{name}.json"
        if out.exists():
            continue
        res: dict[str, Any] = {"name": name, "keys": grid[name], "recs": {}}
        for rec in sa.RUNS:
            keep = sa.OUT / f"{a.label}_{name}" / a.case / rec
            hz, ev = sa.run_variant(rec, a.case, grid[name], keep, True)
            prs = sa.pairs(truths[rec]["slim"], sa.slim(hz))
            res["recs"][rec] = {"n": len(prs), "sum": sum(abs(p[2] - p[1]) for p in prs)}
        out.write_text(json.dumps(res))
        tot = sum(v["sum"] for v in res["recs"].values()) / sum(v["n"] for v in res["recs"].values())
        print(name, round(tot, 3), flush=True)


def pick(a: argparse.Namespace) -> None:
    sys.path.insert(0, "tools")
    import offline_pass  # noqa: F401  (puts the Lab packages on the path for the audit)

    cands = {p.stem: json.loads(p.read_text()) for p in cand_dir(a.label, a.case).glob("*.json")}
    truths = {r: sa.truth_of(r) for r in sa.RUNS}
    bs = sa.baseline_slims_of(a.baseline, a.case)
    per: dict[str, Any] = {}
    chosen = {}
    diffs: list[float] = []
    for held in sa.RUNS:
        train = [r for r in sa.RUNS if r != held]

        def score(c: dict[str, Any]) -> float:
            return sum(c["recs"][r]["sum"] for r in train) / sum(c["recs"][r]["n"] for r in train)

        name = min(cands, key=lambda k: score(cands[k]))
        chosen[held] = {"name": name, "keys": cands[name]["keys"], "trainMean": round(score(cands[name]), 4)}
        hz, ev = sa.run_variant(held, a.case, cands[name]["keys"], sa.OUT / f"{a.label}_{name}" / a.case / held, True)
        per[held] = sa.score_variant(held, hz, ev, truths[held], bs[held])
        diffs += sa.paired_diff(truths[held]["slim"], per[held]["_slim"], bs[held])
    pooled = sa.pool(per)
    pooled["vsBaseline"] = {"n": len(diffs), "meanDiff": round(stats.mean(diffs), 4), "ci95": list(sa.bootstrap_ci(diffs))}
    res = {"label": a.label, "overrides": {"loro-pick": chosen}, "baseline": a.baseline, "dir": str(sa.OUT / a.label),
           "cases": {a.case: sa._clean({"recs": per, "pooled": pooled})}, "chosen": chosen,
           "table": {k: {r: round(v["recs"][r]["sum"] / v["recs"][r]["n"], 3) for r in sa.RUNS} | {
               "all": round(sum(x["sum"] for x in v["recs"].values()) / sum(x["n"] for x in v["recs"].values()), 3)}
               for k, v in sorted(cands.items())}}
    (sa.OUT / f"{a.label}_{a.case}.json").write_text(json.dumps(res, indent=1))
    (sa.OUT / f"{a.label}_{a.case}.md").write_text(sa.markdown(res))
    print(json.dumps({"chosen": chosen, "vsBaseline": pooled["vsBaseline"], "mean": pooled["mean"]}, indent=1))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["run", "pick"])
    ap.add_argument("--label", required=True)
    ap.add_argument("--case", default="L")
    ap.add_argument("--grid")
    ap.add_argument("--shard", default="0/1")
    ap.add_argument("--baseline", required=True)
    a = ap.parse_args()
    (run if a.cmd == "run" else pick)(a)


if __name__ == "__main__":
    main()
