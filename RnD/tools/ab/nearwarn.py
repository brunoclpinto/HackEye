"""v26.5.20 addendum (W4): the peer decision of the user's framework, with a near-range warning score.

Framework (user, 2026-12-22): the target is the default all-sensor run c1 (DA2 + LiDAR + GPS + IMU); a degraded sensor case reports its gap to the
target; the decision between depth configurations is among PEERS of the same case (smallest gap wins; a tie = no significant difference, proposed: the
cheaper model).

Near / far: every c1 danger-warned track is split by the distance of c1's own object at its first warning. ``near`` = at most the LiDAR reach
(``reach``, default ``nearM + blendM`` of c1's ``hazards.json settings.depthMobile.lidar`` = 5 + 1 m: the fused depth is LiDAR up to nearM and blends
to the mono map over blendM), where c1's distance is the phone's LiDAR; ``far`` = the rest (DA2 only, plus ``unknown`` = no c1 observation of the
track near the warning, counted with far). ``hazards.json`` carries no per-object LiDAR flag (``source`` is image / track / map, ``distanceSource``
ground / depth), so the reach is the configured one, not a per-object test.

    docker exec rnd-lab-1 sh -c "cd /rnd && python tools/ab/nearwarn.py --out /debug/lab/sensor_ab/m20/nearwarn"
    docker exec rnd-lab-1 sh -c "cd /rnd && python tools/ab/nearwarn.py explain --case L --out /debug/lab/sensor_ab/m20/nearwarn-explain"

Per case x group (``loro`` = 0014 + 0018 + 0019 with their leave-one-out profiles, ``0021``) and row: near and far missed / late / mean cost per
c1-warned track (``warn_timing`` method: late seconds, 5 s per miss; cost 0 = c1) with a seed-0 bootstrap CI of the mean, the hindsight mean |dev|
(all objects, near field T < 6 m) with the target's own error as the reference; then the peer ranking (best row, significant or tie) per axis
(distance, near warning, far warning) and the summary matrix."""

from __future__ import annotations

import argparse
import json
import statistics as stats
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, "tools")
sys.path.insert(0, str(Path(__file__).parent))
import hindscore as hs  # noqa: E402
import matrix as mx  # noqa: E402
import report as rp  # noqa: E402
import warn_timing as wt  # noqa: E402

PEERS = ["current", "hkm-depth", "hkm-depth-plane"]


class _Names(dict):  # type: ignore[type-arg]
    """Row -> display name; a row without an entry is shown as itself (``--peers`` rows)."""

    def __missing__(self, key: str) -> str:
        return key


PEER_NAME = _Names({"current": "DA2", "hkm-depth": "hkm", "hkm-depth-plane": "hkm-plane"})
CASES = ["N", "L", "G", "LG"]  # v26.6.4: the IMU-loss cases are gone (a run needs the IMU)
MISS = wt.MISS_PENALTY_S
WARN_DT = 1.0  # a c1 observation of the track within this many seconds of its first warning


def reach_of(rec: str) -> float:
    """The LiDAR reach of c1's fusion: nearM + blendM (m), from its hazards.json settings (6 m by default)."""
    lc = (((rp.c1_of(rec)["hz"].get("settings") or {}).get("depthMobile") or {}).get("lidar")) or {}
    return float(lc.get("nearM", 5.0)) + float(lc.get("blendM", 1.0))


def first_obs(rec: str) -> dict[Any, dict[str, Any]]:
    """c1 track id -> {t, d, src, frame, steps, label} at its first danger warning (nearest c1 observation of the track in time; d None = none within WARN_DT)."""
    tr = rp.c1_of(rec)
    first = wt.first_warnings(tr["ev"])
    by: dict[Any, list[tuple[float, float, str | None, int, Any]]] = {}
    for f in tr["hz"]["frames"]:
        for h in f.get("hazards", []):
            if h.get("trackId") is not None and h.get("distanceM") is not None:
                by.setdefault(h["trackId"], []).append((float(f["t"]), float(h["distanceM"]), h.get("source"), f["index"], h.get("stepsTo")))
    out: dict[Any, dict[str, Any]] = {}
    for tid, (t, lab) in first.items():
        o = min(by.get(tid, []), key=lambda x: abs(x[0] - t), default=None)
        ok = o is not None and abs(o[0] - t) <= WARN_DT
        out[tid] = {"t": t, "label": lab, "d": o[1] if ok else None, "src": o[2] if ok else None, "frame": o[3] if ok else None,
                    "steps": o[4] if ok else None}
    return out


def near_set(recs: list[str], reach: float | None = None) -> tuple[set[tuple[str, Any]], set[tuple[str, Any]], int]:
    """(near keys, far keys, unknown count) of the c1-warned tracks of ``recs``; a key is (rec, c1 track id)."""
    near: set[tuple[str, Any]] = set()
    far: set[tuple[str, Any]] = set()
    unk = 0
    for rec in recs:
        r = reach if reach is not None else reach_of(rec)
        for tid, o in first_obs(rec).items():
            if o["d"] is None:
                unk += 1
                far.add((rec, tid))
            elif o["d"] <= r:
                near.add((rec, tid))
            else:
                far.add((rec, tid))
    return near, far, unk


def mean_ci(v: list[float]) -> dict[str, Any]:
    return {"n": len(v), "mean": round(stats.mean(v), 4) if v else None, "ci": list(rp.np_ci(v))}


def count(cost: dict[tuple[str, Any], float], keys: set[tuple[str, Any]]) -> dict[str, Any]:
    v = [cost[k] for k in keys if k in cost]
    miss = sum(1 for c in v if c >= MISS)
    late = sum(1 for c in v if 0 < c < MISS)
    return {"n": len(v), "missed": miss, "late": late, **{k: x for k, x in mean_ci(v).items() if k != "n"}}


def paired(cost_a: dict[tuple[str, Any], float], cost_b: dict[tuple[str, Any], float], keys: set[tuple[str, Any]]) -> dict[str, Any]:
    """a - b per track (< 0 = a is better)."""
    return mean_ci([cost_a[k] - cost_b[k] for k in keys if k in cost_a and k in cost_b])


def rank(means: dict[str, float | None], diffs: dict[tuple[str, str], dict[str, Any]]) -> dict[str, Any]:
    """Peer ranking on one axis (lower = better): the best row, and the peers not significantly worse than it (CI of other - best not above 0 ... lower bound <= 0).
    ``winner`` = the best alone, or ``tie`` listing every peer within noise of the best."""
    valid = {k: v for k, v in means.items() if v is not None}
    best = min(valid, key=lambda k: valid[k])
    within = [best] + [k for k in valid if k != best and diffs[(k, best)]["ci"][0] <= 0]
    return {"best": best, "within": within, "winner": best if len(within) == 1 else "tie", "means": valid}


def label_of(rk: dict[str, Any]) -> str:
    if rk["winner"] != "tie":
        return PEER_NAME[rk["best"]]
    return "tie " + "=".join(PEER_NAME[k] for k in rk["within"])


def fm(x: Any, nd: int = 2) -> str:
    return "-" if x is None else f"{x:.{nd}f}"


def ci_s(d: dict[str, Any]) -> str:
    return f"{fm(d['mean'])} [{fm(d['ci'][0])}, {fm(d['ci'][1])}]"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("mode", nargs="?", default="run", choices=["run", "explain"])
    ap.add_argument("--cases", default=",".join(CASES))
    ap.add_argument("--case", default="L", help="explain: the case")
    ap.add_argument("--reach", type=float, default=None, help="near/far limit in m (default: nearM + blendM of c1's settings)")
    ap.add_argument("--out", default="/debug/lab/sensor_ab/m20/nearwarn")
    ap.add_argument("--jobs", default=str(mx.OUT))
    ap.add_argument("--examples", type=int, default=10)
    ap.add_argument("--peers", default=None, help="v26.5.21: comma list of matrix rows to rank (default current,hkm-depth,hkm-depth-plane)")
    a = ap.parse_args()
    if a.peers:
        PEERS[:] = a.peers.split(",")
        PEER_NAME.clear()  # rows are shown under their own names
    if a.mode == "explain":
        explain(a)
        return
    jobs = Path(a.jobs)
    res: dict[str, Any] = {"peers": PEERS, "reach": {r: a.reach if a.reach is not None else reach_of(r) for r in ("0014", "0018", "0019", "0021")}, "cases": {}}
    md = [f"# near-range warning score and peer decision (reach {sorted(set(res['reach'].values()))} m)", ""]
    split: dict[str, Any] = {}
    for gname, recs in rp.GROUPS.items():
        near, far, unk = near_set(recs, a.reach)
        split[gname] = {"near": len(near), "far": len(far), "unknown": unk}
    md += ["c1-warned tracks: " + "; ".join(f"{g}: {s['near']} near, {s['far']} far (of which {s['unknown']} without a c1 observation)" for g, s in split.items()), ""]
    res["split"] = split
    summary: dict[str, dict[str, dict[str, str]]] = {}
    for case in a.cases.split(","):
        res["cases"][case] = {}
        for gname, recs in rp.GROUPS.items():
            near, far, _ = near_set(recs, a.reach)
            cells = {r: rp.Cell(r, case, recs, jobs) for r in PEERS}
            c1_dev = [abs(p[5] - p[1]) for p in cells[PEERS[0]].pairs]
            c1_near = [abs(p[5] - p[1]) for p in cells[PEERS[0]].pairs if p[1] < hs.NEAR_M]
            md += [f"## case {case}, {gname}", "",
                   "(a) gap to the target c1 (cost 0 = same warnings as c1; mean cost per c1-warned track with CI; distance = hindsight mean |dev| m, near field T < 6 m)", "",
                   "| row | near: missed / late / of | near cost [CI] | far: missed / late / of | far cost [CI] | dist all | dist near | |",
                   "|---|---|---|---|---|---|---|---|",
                   f"| c1 (target) | 0 / 0 / {len(near)} | 0 | 0 / 0 / {len(far)} | 0 | {fm(stats.mean(c1_dev) if c1_dev else None)} | {fm(stats.mean(c1_near) if c1_near else None)} | LiDAR + GPS + IMU |"]
            row: dict[str, Any] = {}
            for r in PEERS:
                c = cells[r]
                row[r] = {"near": count(c.cost, near), "far": count(c.cost, far), "distAll": c.stats["all"].get("mean"), "distNear": c.stats["near"].get("mean"),
                          "guard": c.guard, "warn": c.warn}
                n, f = row[r]["near"], row[r]["far"]
                md.append(f"| {PEER_NAME[r]} | {n['missed']} / {n['late']} / {n['n']} | {ci_s(n)} | {f['missed']} / {f['late']} / {f['n']} | {ci_s(f)} | "
                          f"{fm(row[r]['distAll'])} | {fm(row[r]['distNear'])} | |")
            # peer differences (a - b), every ordered pair among the peers
            pd: dict[str, dict[tuple[str, str], dict[str, Any]]] = {"dist": {}, "near": {}, "far": {}}
            for x in PEERS:
                for y in PEERS:
                    if x == y:
                        continue
                    pd["dist"][(x, y)] = mean_ci(hs.paired_dev_diff(cells[x].pairs, cells[y].pairs))
                    pd["near"][(x, y)] = paired(cells[x].cost, cells[y].cost, near)
                    pd["far"][(x, y)] = paired(cells[x].cost, cells[y].cost, far)
            ranks = {ax: rank({r: (row[r]["distAll"] if ax == "dist" else row[r][ax]["mean"]) for r in PEERS}, pd[ax]) for ax in pd}
            md += ["", "(b) peer ranking (paired difference to the best, CI; lower = better)", "", "| axis | winner | row - best [CI] |", "|---|---|---|"]
            for ax, rk in ranks.items():
                others = "; ".join(f"{PEER_NAME[k]} {ci_s(pd[ax][(k, rk['best'])])}" for k in PEERS if k != rk["best"])
                md.append(f"| {ax} | {label_of(rk)} | {others} |")
            md.append("")
            res["cases"][case][gname] = {"rows": row, "ranks": ranks,
                                         "diffs": {ax: {f"{x}|{y}": v for (x, y), v in d.items()} for ax, d in pd.items()}}
            summary.setdefault(case, {})[gname] = {ax: label_of(rk) for ax, rk in ranks.items()}
    md += ["## Summary matrix: peer winner per axis (tie = within CI of the best; the cheaper model is the proposed tie-break, unconfirmed)", ""]
    for gname in rp.GROUPS:
        md += [f"### {gname}", "", "| case | distance | near warning | far warning |", "|---|---|---|---|"]
        for case in a.cases.split(","):
            s = summary[case][gname]
            md.append(f"| {case} | {s['dist']} | {s['near']} | {s['far']} |")
        md.append("")
    out = Path(a.out)
    out.with_suffix(".md").write_text("\n".join(md))
    out.with_suffix(".json").write_text(json.dumps(res, indent=1, default=str))
    print("\n".join(md))


def explain(a: argparse.Namespace) -> None:
    """Missed warnings of the LORO pool in one case: near vs far per row, and examples of near tracks DA2 keeps and hkm misses."""
    recs = rp.GROUPS["loro"]
    jobs = Path(a.jobs)
    near, far, _ = near_set(recs, a.reach)
    cells = {r: rp.Cell(r, a.case, recs, jobs) for r in PEERS}
    md = [f"# case {a.case}, loro: where the missed warnings are", "", "| row | near missed / of | far missed / of |", "|---|---|---|"]
    for r in PEERS:
        n, f = count(cells[r].cost, near), count(cells[r].cost, far)
        md.append(f"| {PEER_NAME[r]} | {n['missed']} / {n['n']} | {f['missed']} / {f['n']} |")
    md += ["", f"Examples: near tracks DA2 warns and hkm-depth misses (first {a.examples} by time per recording, spread)", "",
           "| rec | t s | class | c1 d m (source) | c1 steps | hindsight T m | DA2 d m / steps | hkm d m / steps | hkm-plane d m / steps | hkm warns same class later / other |",
           "|---|---|---|---|---|---|---|---|---|---|"]
    pr: dict[str, dict[tuple[str, int, Any], tuple[float, float]]] = {}
    for r in PEERS:
        pr[r] = {}
        for p in cells[r].pairs:
            rec, fr, tid = p[0]
            pr[r][(rec, fr, tid)] = (p[2], p[1])
    slim_step: dict[tuple[str, str], float] = {}
    exs: list[tuple[str, float, Any]] = []
    for k in sorted(near):
        if cells["current"].cost.get(k, MISS) < MISS and cells["hkm-depth"].cost.get(k, 0) >= MISS:
            exs.append((k[0], first_obs(k[0])[k[1]]["t"], k[1]))
    exs.sort(key=lambda e: (e[0], e[1]))
    pick = exs[:: max(1, len(exs) // a.examples)][: a.examples]
    rows_json = {n: json.loads((jobs / "rows_final.json").read_text())[n] for n in PEERS}
    for rec, t, tid in pick:
        o = first_obs(rec)[tid]
        cells_d = []
        for r in PEERS:
            v = pr[r].get((rec, o["frame"], tid))
            sl = mx.load_job(r, a.case, rec, jobs)["slim"]
            step = sl.get("step") or 0.7
            slim_step[(r, rec)] = step
            cells_d.append("-" if v is None else f"{v[0]:.2f} / {v[0] / step:.1f}")
        T = next((v[1] for v in pr["current"].values() if False), None)
        tv = rp._TR[rec].get((o["frame"], tid))
        md.append(f"| {rec} | {t:.1f} | {o['label']} | {o['d']:.2f} ({o['src']}) | {o['steps']} | {fm(tv[0]) if tv else '-'} | " + " | ".join(cells_d) + " | |")
    del rows_json
    out = Path(a.out)
    out.with_suffix(".md").write_text("\n".join(md))
    print("\n".join(md))


if __name__ == "__main__":
    main()
