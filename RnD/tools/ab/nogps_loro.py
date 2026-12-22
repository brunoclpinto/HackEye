"""v26.5.17 (W1): LORO fit of the no-GPS step corrections (``calibration.noGps.stepRatio`` / ``cadenceSlope``) on case G.

Per recording the fit data come from the truth c1 (GPS-measured step ``settings.stepLengthM``, user height, median walking cadence of
the frames). Per held-out recording the parameters are fitted on the other 3 and the variant runs on the held-out one only; the
pooled held-out result is scored against the uncorrected G variants (``--base-label``'s kept ``G/<rec>``): paired distance deviation
(bootstrap CI of corrected - uncorrected), warning-timing cost, speech / beep match and the audit tallies.

    docker exec rnd-lab-1 sh -c "cd /rnd && python tools/ab/nogps_loro.py --label w1ratio --mode ratio --base-label w1attr-G"
Modes: ``ratio`` (step = ratio x H, ratio = the median of the 3 training recordings' step / H), ``ratiomean`` (their mean),
``cadence`` (``ratio`` + slope x (cadence - ref), the OLS slope of step on cadence over the training recordings, ref = their mean
cadence), ``fixed:<r>`` (the same ratio in every fold)."""
from __future__ import annotations

import argparse
import json
import statistics as stats
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, "tools")
import offline_pass  # noqa: E402,F401
import sensor_ab as ab  # noqa: E402
import warn_timing as wt  # noqa: E402
from gps_attr import run_checked  # noqa: E402


def rec_facts(rec: str) -> dict[str, float]:
    """step (GPS-measured, truth), user height, median walking cadence of the truth's frames."""
    hz = ab.truth_of(rec)["hz"]
    st = hz["settings"]
    cad = [f["ego"]["cadenceHz"] for f in hz["frames"]
           if (f.get("ego") or {}).get("cadenceHz") and not f["ego"].get("stationary") and f["ego"]["cadenceHz"] >= 1.0]
    return {"step": float(st["stepLengthM"]), "height": float(st.get("userHeightM") or 1.78), "cad": float(stats.median(cad))}


def fit_params(facts: dict[str, dict[str, float]], train: list[str], mode: str) -> dict[str, Any]:
    ratios = [facts[r]["step"] / facts[r]["height"] for r in train]
    agg = stats.mean if mode == "ratiomean" else stats.median  # the 3 training ratios: median by default (one outlier recording)
    out: dict[str, Any] = {"calibration.noGps.stepRatio": round(agg(ratios), 5)}
    if mode == "cadence":
        cs = [facts[r]["cad"] for r in train]
        ss = [facts[r]["step"] for r in train]
        cm, sm = stats.mean(cs), stats.mean(ss)
        den = sum((c - cm) ** 2 for c in cs)
        slope = sum((c - cm) * (s - sm) for c, s in zip(cs, ss)) / den if den > 1e-9 else 0.0
        out["calibration.noGps.cadenceSlope"] = round(slope, 4)
        out["calibration.noGps.cadenceRefHz"] = round(cm, 4)
    elif mode.startswith("fixed:"):
        out["calibration.noGps.stepRatio"] = float(mode.split(":")[1])
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", required=True)
    ap.add_argument("--mode", default="ratio")
    ap.add_argument("--base-label", default="w1attr-G")
    ap.add_argument("--recs", default=",".join(ab.RUNS))
    ap.add_argument("--reuse", action="store_true")
    ap.add_argument("--case", default="G", help="G, or LG (the base label then holds LG/<rec>)")
    a = ap.parse_args()
    recs = a.recs.split(",")
    facts = {r: rec_facts(r) for r in recs}
    truths = {r: ab.truth_of(r) for r in recs}
    res: dict[str, Any] = {"label": a.label, "mode": a.mode, "facts": facts, "folds": {}}
    dd: list[float] = []
    cd: list[float] = []
    tot = {"sp": 0, "bp": 0, "spW": 0, "bpW": 0, "bsp": 0, "bbp": 0, "bspW": 0, "bbpW": 0, "n": 0}
    for held in recs:
        params = fit_params(facts, [r for r in recs if r != held], a.mode)
        hz, ev = run_checked(held, a.case, params, ab.OUT / a.label / a.case / held, truths[held]["hz"], a.reuse)
        bd = ab.OUT / a.base_label / a.case / held
        bhz = json.loads((bd / "hazards.json").read_text())
        bev = json.loads((bd / "events.json").read_text())
        bev = bev["events"] if isinstance(bev, dict) else bev
        r = ab.score_variant(held, hz, ev, truths[held], ab.slim(bhz))
        rb = ab.score_variant(held, bhz, bev, truths[held])
        diff = ab.paired_diff(truths[held]["slim"], r["_slim"], ab.slim(bhz))
        t_c, t_b = wt.timing(truths[held]["ev"], ev), wt.timing(truths[held]["ev"], bev)
        cdiff = wt.cost_diff(t_c, t_b)
        dd += diff
        cd += cdiff
        for k, rr in (("", r), ("b", rb)):
            tot[k + "sp"] += rr["speech"]["matched"]
            tot[k + "bp"] += rr["beeps"]["matched"]
            tot[k + "spW"] += rr["audit"]["speech"]["wrong"]
            tot[k + "bpW"] += rr["audit"]["beeps"]["wrong"]
        res["folds"][held] = {"params": params, "meanDev": r["dev"]["mean"], "baseMeanDev": rb["dev"]["mean"],
                              "diff": round(stats.mean(diff), 4) if diff else None, "ci": list(ab.bootstrap_ci(diff)), "n": len(diff),
                              "warnCostDiff": round(stats.mean(cdiff), 4) if cdiff else None,
                              "warn": {k: v for k, v in t_c.items() if k != "cost"}, "baseWarn": {k: v for k, v in t_b.items() if k != "cost"},
                              "speech": r["speech"]["matched"], "beeps": r["beeps"]["matched"],
                              "baseSpeech": rb["speech"]["matched"], "baseBeeps": rb["beeps"]["matched"]}
        print(held, json.dumps(res["folds"][held]), flush=True)
    res["pooled"] = {"diff": round(stats.mean(dd), 4), "ci": list(ab.bootstrap_ci(dd)), "n": len(dd),
                     "warnCostDiff": round(stats.mean(cd), 4), "warnCi": list(ab.bootstrap_ci(cd)), "nWarn": len(cd), "guard": tot}
    print(json.dumps(res["pooled"]), flush=True)
    (ab.OUT / f"{a.label}.json").write_text(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
