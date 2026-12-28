"""v26.5.21: the validation table of the merged ``hkm`` against its two predecessors, from the JSON of ``report.py``, ``nearwarn.py`` and
``reviewscore.py`` (run with ``--peers`` / ``--rows`` naming the same rows):

    python tools/ab/validate_table.py --suffix v26521 --rows hkm-depth,hkm-depth-plane,hkm --out /debug/lab/sensor_ab/m20/validate-v26521.md

One row per case x group (``loro`` = 0014 + 0018 + 0019 with their leave-one-out profiles, ``0021`` = held out) x row: hindsight mean |dev| (all objects /
near field T < 6 m), missed warnings vs c1 of the near / far tracks (near = within the LiDAR reach 6 m), the 0014 review recall (+-1 s, case rows only
in the ``loro`` group, the review is on 0014), and for the last row the paired difference of each other row to it (distance and warning cost, mean [CI];
> 0 = that row is worse than the last row). ``clearly worse`` = a difference whose CI lies entirely on the wrong side for the last row."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

CASES = ["N", "L", "G", "LG"]  # v26.6.4: the IMU-loss cases are gone (a run needs the IMU)


def f(x: Any) -> str:
    return "-" if x is None else f"{x:.2f}"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dir", default="/debug/lab/sensor_ab/m20")
    ap.add_argument("--suffix", default="v26521")
    ap.add_argument("--rows", default="hkm-depth,hkm-depth-plane,hkm")
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    d = Path(a.dir)
    rep = json.loads((d / f"report-{a.suffix}.json").read_text())["cases"]
    nw = json.loads((d / f"nearwarn-{a.suffix}.json").read_text())["cases"]
    rv = json.loads((d / f"reviewscore-{a.suffix}.json").read_text())["cases"]
    rows = a.rows.split(",")
    last = rows[-1]
    md = [
        f"| case | group | row | dist all / near m | near missed / of | far missed / of | 0014 review recall +-1 s | vs {last}: dist [CI] | vs {last}: warn cost [CI] |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    worse: list[str] = []
    for case in CASES:
        for g in ("loro", "0021"):
            for r in rows:
                c, n = rep[case][g][r], nw[case][g]["rows"][r]
                rec = rv[case][r]["recall1"] if g == "loro" else None
                df = c["diff"]
                dd = wc = ""
                if df is not None:
                    dd = f"{f(df['dist']['mean'])} [{f(df['dist']['ci'][0])}, {f(df['dist']['ci'][1])}]"
                    wc = f"{f(df['cost']['mean'])} [{f(df['cost']['ci'][0])}, {f(df['cost']['ci'][1])}]"
                    if df["dist"]["ci"][1] < 0:
                        worse.append(f"{case} {g}: {last} is worse than {r} on distance ({dd})")
                    if df["cost"]["ci"][1] < 0:
                        worse.append(f"{case} {g}: {last} is worse than {r} on warnings ({wc})")
                md.append(
                    f"| {case} | {g} | {r} | {f(c['stats']['all']['mean'])} / {f(c['stats']['near']['mean'])} | {n['near']['missed']} / {n['near']['n']} | "
                    f"{n['far']['missed']} / {n['far']['n']} | {'' if rec is None else f'{rec[0]} / {rec[1]}'} | {dd} | {wc} |"
                )
    md += ["", "Cells where the last row is significantly worse than a peer (CI of peer - last row entirely below 0):", ""]
    md += [f"- {w}" for w in worse] or ["- none"]
    text = "\n".join(md)
    if a.out:
        Path(a.out).write_text(text)
    print(text)


if __name__ == "__main__":
    main()
