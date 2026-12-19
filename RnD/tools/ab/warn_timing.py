"""v26.5.16 (W2, A5): the warning-timing score of a no-LiDAR variant vs the truth (c1).

Per track id that the truth warns (role "danger" speech / beeps; first event time), the variant's first warning time of the same track
id: ``late`` = max(0, t_variant - t_truth) (never later than the truth is the goal), ``early`` = max(0, t_truth - t_variant), a
``miss`` when the variant never warns that track. ``extra`` = tracks the variant warns that the truth does not (phantom risk).
The paired difference of ``late`` (+ ``MISS_PENALTY_S`` per miss) between a corrected and the uncorrected variant, per truth-warned
track, gets the bootstrap CI (< 0 = better). Track ids pair only while the variant's tracking agrees with the truth's (L: it does)."""
from __future__ import annotations

from typing import Any

MISS_PENALTY_S = 5.0


WINDOW_S = 4.0


def _label(e: dict[str, Any]) -> str:
    return str(e.get("label") or str(e.get("text", "")).split(" at ")[0].replace("beeps · ", "").split(" · ")[-1])


def first_warnings(events: list[dict[str, Any]]) -> dict[Any, tuple[float, str]]:
    """track id -> (first danger warning time, label)."""
    out: dict[Any, tuple[float, str]] = {}
    for e in events:
        if e.get("type") in ("speech", "beeps") and e.get("role") == "danger" and e.get("trackId") is not None:
            t = float(e["t"])
            if e["trackId"] not in out or t < out[e["trackId"]][0]:
                out[e["trackId"]] = (t, _label(e))
    return out


def pair_tracks(tw: dict[Any, tuple[float, str]], vw: dict[Any, tuple[float, str]]) -> dict[Any, Any]:
    """Track ids drift between runs (a re-numbered track): truth track -> variant track, same label, first warnings within
    ``WINDOW_S``; greedy by smallest time gap."""
    cand = sorted((abs(tv[0] - tt[0]), k, j) for k, tt in tw.items() for j, tv in vw.items()
                  if tt[1] == tv[1] and abs(tv[0] - tt[0]) <= WINDOW_S)
    out: dict[Any, Any] = {}
    used: set[Any] = set()
    for _, k, j in cand:
        if k not in out and j not in used:
            out[k] = j
            used.add(j)
    return out


def timing(truth_ev: list[dict[str, Any]], var_ev: list[dict[str, Any]]) -> dict[str, Any]:
    tw, vw = first_warnings(truth_ev), first_warnings(var_ev)
    pm = pair_tracks(tw, vw)
    per: dict[Any, float] = {}  # cost of each truth-warned track: late seconds, miss penalty
    late, early, miss = [], [], 0
    for k, t in tw.items():
        if k in pm:
            d = vw[pm[k]][0] - t[0]
            late.append(max(0.0, d))
            early.append(max(0.0, -d))
            per[k] = max(0.0, d)
        else:
            miss += 1
            per[k] = MISS_PENALTY_S
    return {"truth": len(tw), "matched": len(late), "miss": miss, "extra": len([j for j in vw if j not in set(pm.values())]),
            "lateN": sum(1 for x in late if x > 0.0), "lateMean": round(sum(late) / len(late), 4) if late else None,
            "earlyMean": round(sum(early) / len(early), 4) if early else None, "cost": per}


def cost_diff(cand: dict[str, Any], base: dict[str, Any]) -> list[float]:
    """Per truth-warned track: cost(candidate) - cost(uncorrected)."""
    return [cand["cost"][k] - base["cost"][k] for k in cand["cost"] if k in base["cost"]]
