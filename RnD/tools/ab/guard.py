"""v26.5.16 (W2): the guard of kept variants (speech / beep match vs the truth, audit wrong) vs a baseline label, pooled over the 4 recordings.

    python tools/ab/guard.py <case> <label-dir> [<label-dir> ...]      (label dir under /debug/lab/sensor_ab, e.g. a4-w50r; baseline = 'baseline')"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import sensor_ab as ab  # noqa: E402


def guard(case: str, label: str) -> dict:
    tot = {"sp": 0, "bp": 0, "spTruth": 0, "bpTruth": 0, "spWrong": 0, "bpWrong": 0, "spReal": 0, "bpReal": 0, "spN": 0, "bpN": 0}
    for rec in ab.RUNS:
        d = ab.OUT / label / case / rec
        hz = json.loads((d / "hazards.json").read_text())
        e = json.loads((d / "events.json").read_text())
        e = e["events"] if isinstance(e, dict) else e
        r = ab.score_variant(rec, hz, e, ab.truth_of(rec))
        tot["sp"] += r["speech"]["matched"]; tot["bp"] += r["beeps"]["matched"]
        tot["spTruth"] += r["speech"]["truth"]; tot["bpTruth"] += r["beeps"]["truth"]
        tot["spN"] += r["speech"]["variant"]; tot["bpN"] += r["beeps"]["variant"]
        for k, kind in (("sp", "speech"), ("bp", "beeps")):
            a = r["audit"][kind]
            tot[k + "Wrong"] += a["wrong"]; tot[k + "Real"] += a["real"]
    return tot


if __name__ == "__main__":
    case = sys.argv[1]
    for lb in sys.argv[2:]:
        print(lb, case, json.dumps(guard(case, lb)), flush=True)
