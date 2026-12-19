"""v26.5.16 (W2, A5): grid + LORO selection on the warning-timing score (see warn_timing.py), plus the guard of the picks.

    docker exec rnd-lab-1 sh -c "cd /rnd && python tools/ab/warn_loro.py --label a5 --case L --grid '{\"m10\": {\"calibration.noLidar.stepMargin\": 0.1}}'"
"""
from __future__ import annotations

import argparse
import json
import statistics as stats
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, "tools")
import sensor_ab as ab  # noqa: E402
import warn_timing as wt  # noqa: E402

EXTRA_COST_S = 1.0


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", required=True)
    ap.add_argument("--case", default="L")
    ap.add_argument("--grid", required=True)
    ap.add_argument("--baseline", default=ab.OUT.as_posix() + "/baseline.json")
    ap.add_argument("--reuse", action="store_true")
    a = ap.parse_args()
    grid = json.loads(a.grid)
    recs = list(ab.RUNS)
    truths = {r: ab.truth_of(r) for r in recs}
    bdir = Path(json.load(open(a.baseline))["dir"]) / a.case
    ev = {"off": {}}
    sc: dict[str, dict[str, dict]] = {"off": {}}
    for r in recs:
        e = json.load(open(bdir / r / "events.json"))
        ev["off"][r] = e["events"] if isinstance(e, dict) else e
        sc["off"][r] = wt.timing(truths[r]["ev"], ev["off"][r])
    for name, extra in grid.items():
        sc[name] = {}
        for r in recs:
            hz, e = ab.run_variant(r, a.case, extra, ab.OUT / f"{a.label}-{name}" / a.case / r, a.reuse)
            sc[name][r] = wt.timing(truths[r]["ev"], e)
            m = ab.match_events(truths[r]["ev"], e, "speech")["matched"], ab.match_events(truths[r]["ev"], e, "beeps")["matched"]
            print(name, r, {k: v for k, v in sc[name][r].items() if k != "cost"}, "match sp/bp", m, flush=True)

    def tot(name, rs):
        c = [x for r in rs for x in sc[name][r]["cost"].values()]
        ex = sum(sc[name][r]["extra"] for r in rs)
        return (sum(c) + EXTRA_COST_S * ex) / max(1, len(c))

    pick = {h: min(sc, key=lambda n: tot(n, [r for r in recs if r != h]) - (1e-9 if n == "off" else 0)) for h in recs}
    diffs = [x for h in recs for x in wt.cost_diff(sc[pick[h]][h], sc["off"][h])]
    out = {"pick": pick, "tot": {n: round(tot(n, recs), 4) for n in sc},
           "perRec": {n: {r: {k: v for k, v in sc[n][r].items() if k != "cost"} for r in recs} for n in sc},
           "looDiff": {"n": len(diffs), "mean": round(stats.mean(diffs), 4) if diffs else None, "ci95": list(ab.bootstrap_ci(diffs))},
           "fullDiff": {n: {"mean": round(stats.mean(x for r in recs for x in wt.cost_diff(sc[n][r], sc["off"][r])), 4),
                            "ci95": list(ab.bootstrap_ci([x for r in recs for x in wt.cost_diff(sc[n][r], sc["off"][r])]))}
                        for n in sc if n != "off"}}
    print(json.dumps(out, indent=1))
    (ab.OUT / f"{a.label}-loro.json").write_text(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
