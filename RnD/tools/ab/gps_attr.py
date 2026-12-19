"""v26.5.17 (W1): attribution of the -GPS drift. Runs named variants of case G (or the full-sensor default with ``"full": true``)
on the 4 phone recordings and scores each against the truth (c1) by paired distance deviation (mean / median / n), plus the
warning-timing cost and the speech / beep match. A variant can restore one GPS consumer in isolation:

    "step": "gps"          the typed step = the GPS-measured step of that recording's truth (c1 settings.stepLengthM), in-process
                           (monkeypatches ``recordings.get_settings``; nothing is written to the Lab store)
    "step": "gps*1.01"     the GPS step scaled (sensitivity probe)
    "step": 0.7            a typed step in metres
    "overrides": {...}     collision dotted keys (e.g. ``calibration.noGps.stepRatio``)
    "full": true           no simulated loss (the determinism floor: the default pass vs its own c1)

    docker exec rnd-lab-1 sh -c "cd /rnd && python tools/ab/gps_attr.py --label w1attr --variants '{\"full\": {\"full\": true}, \"G\": {}, \"Gstep\": {\"step\": \"gps\"}}'"
Output ``/debug/lab/sensor_ab/<label>.json``, kept variants ``<label>-<name>/G/<rec>/``."""
from __future__ import annotations

import argparse
import json
import statistics as stats
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, "tools")
import offline_pass  # noqa: E402,F401  (puts src/ and the RnD root on sys.path)
import sensor_ab as ab  # noqa: E402
import warn_timing as wt  # noqa: E402


def truth_step(rec: str) -> float:
    """The truth's (c1) step length in metres: the GPS-measured one when the truth used it, else the prior."""
    return float(ab.truth_of(rec)["hz"]["settings"]["stepLengthM"])


def patch_step(step_m: float | None):
    """Make ``recordings.get_settings`` return a typed step length; returns the undo function."""
    from lab import recordings

    orig = recordings.get_settings
    if step_m is None:
        return lambda: None

    def patched(*a: Any, **k: Any) -> dict[str, Any]:
        d = dict(orig(*a, **k))
        d["stepLengthM"] = step_m
        return d

    recordings.get_settings = patched  # type: ignore[assignment]

    def undo() -> None:
        recordings.get_settings = orig  # type: ignore[assignment]

    return undo


def settings_ok(hz: dict[str, Any], truth_hz: dict[str, Any]) -> bool:
    """The variant ran with the truth's recording settings: the live Lab's recording settings can be changed by a parallel E2E / form
    save while a pass runs (seen on 0014: objectDistance ground-contact, useHorizon false), which would contaminate the score."""
    a, b = hz["settings"], truth_hz["settings"]
    return all(a.get(k) == b.get(k) for k in ("objectDistance", "useHorizon", "userHeightM", "cameraSide", "cameraLocation", "hfovDeg"))


def run_checked(rec: str, case: str, extra: dict[str, Any], keep: Path, truth_hz: dict[str, Any], reuse: bool = False, tries: int = 3):
    for i in range(tries):
        hz, ev = ab.run_variant(rec, case, extra, keep, reuse and i == 0)
        if settings_ok(hz, truth_hz):
            return hz, ev
        print("settings differ from the truth's (a parallel settings save?): re-running", rec, flush=True)
    raise RuntimeError(f"{rec}: settings never matched the truth's")


def score(truth: dict[str, Any], hz: dict[str, Any], ev: list[dict[str, Any]]) -> dict[str, Any]:
    sv = ab.slim(hz)
    prs = ab.pairs(truth["slim"], sv)
    d = [abs(p[2] - p[1]) for p in prs]
    tm = wt.timing(truth["ev"], ev)
    return {"n": len(d), "mean": round(stats.mean(d), 4) if d else None, "median": round(stats.median(d), 4) if d else None,
            "speech": ab.match_events(truth["ev"], ev, "speech")["matched"], "beeps": ab.match_events(truth["ev"], ev, "beeps")["matched"],
            "nSpeech": len([e for e in ev if e.get("type") == "speech"]), "nBeeps": len([e for e in ev if e.get("type") == "beeps"]),
            "warn": {k: v for k, v in tm.items() if k != "cost"}, "cost": {str(k): v for k, v in tm["cost"].items()},
            "step": sv["step"], "_dev": d}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", required=True)
    ap.add_argument("--variants", required=True, help="JSON {name: {full, step, overrides}}")
    ap.add_argument("--recs", default=",".join(ab.RUNS))
    ap.add_argument("--truth", default=None)
    ap.add_argument("--reuse", action="store_true")
    ap.add_argument("--case", default="G", help="the sensor-loss case the variants run under (G, or LG for the stacked -LiDAR -GPS)")
    a = ap.parse_args()
    recs = a.recs.split(",")
    truths = {r: ab.truth_of(r, a.truth) for r in recs}
    res: dict[str, Any] = {"label": a.label, "truth": a.truth, "variants": {}}
    for name, v in json.loads(a.variants).items():
        extra = dict(v.get("overrides") or {})
        if v.get("full"):
            extra["ego.simulate.drop"] = []
        per = {}
        for r in recs:
            step = v.get("step")
            if isinstance(step, str) and step.startswith("gps"):  # "gps" or "gps*1.01" (a scaled GPS step: the sensitivity probe)
                step = truth_step(r) * (float(step.split("*")[1]) if "*" in step else 1.0)
            undo = patch_step(step)
            try:
                hz, ev = run_checked(r, a.case, extra, ab.OUT / f"{a.label}-{name}" / a.case / r, truths[r]["hz"], a.reuse)
            finally:
                undo()
            per[r] = score(truths[r], hz, ev)
            print(name, r, {k: x for k, x in per[r].items() if k not in ("cost", "_dev")}, flush=True)
        alld = [x for r in recs for x in per[r]["_dev"]]
        res["variants"][name] = {"recs": {r: {k: x for k, x in p.items() if k != "_dev"} for r, p in per.items()},
                                 "pooled": {"n": len(alld), "mean": round(stats.mean(alld), 4), "median": round(stats.median(alld), 4)}}
        print(name, "POOLED", res["variants"][name]["pooled"], flush=True)
        (ab.OUT / f"{a.label}.json").write_text(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
