"""v26.5.20 addendum (W4): the sensor matrix scored against the user's own review of recording 0014.

Reference = the user's verdicts on the v26.5.10 output (``tests/fixtures/iphone0014_review5.json``, windows 0-32 / 50-97 / 130-146 / 225-241 s; reviews 3 and 4
add verdicts for events inside those windows that review 5 does not cover, newest verdict per event: 5 > 4 > 3). Per matrix row (0014 with its leave-one-out
profile) and the target c1, inside the windows only:

* recall: the share of ``correct`` events a pass reproduces (same type speech / beeps, same object class, clock within 1 h (circular), first event time within
  +-1.0 s; also +-2.0 s);
* false alarms: events of the pass that match an ``incorrect`` / ``remove`` verdict;
* unreviewed: events of the pass that match no verdict at all (listed, not wrong);
* step error: (pass steps - reviewed steps) of the matched events (first number of the phrase).

The engine changed since v26.5.10: c1 itself is the ceiling. The review is one walk (~160 s, ~40 events): indicative, not significant. ``winner`` per case =
the peer with the most recalled events, a tie unless an exact two-sided sign test on the discordant events against the best gives p < 0.05.

    docker exec rnd-lab-1 sh -c "cd /rnd && python tools/ab/reviewscore.py --out /debug/lab/sensor_ab/m20/reviewscore"
"""

from __future__ import annotations

import argparse
import json
import math
import re
import statistics as stats
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, "tools")
sys.path.insert(0, str(Path(__file__).parent))
import matrix as mx  # noqa: E402
import report as rp  # noqa: E402

FIX = Path("tests/fixtures")
PEERS = ["current", "da2-refit", "hkm-depth", "hkm-depth-plane"]


class _Names(dict):  # type: ignore[type-arg]
    """Row -> display name; a row without an entry is shown as itself (``--peers`` rows)."""

    def __missing__(self, key: str) -> str:
        return key


NAME = _Names({"current": "DA2 (current)", "da2-refit": "DA2 refit", "hkm-depth": "hkm-depth", "hkm-depth-plane": "hkm-plane"})
DECIDE = ["current", "hkm-depth", "hkm-depth-plane"]  # the rows the review winner is decided among
CASES = ["N", "L", "G", "LG"]  # v26.6.4: the IMU-loss cases are gone (a run needs the IMU)
PHRASE = re.compile(r"([a-z][a-z\- ]*?) at (\d+(?::\d+)?)(?: in (\d+))?")
STEPS = re.compile(r"(\d+)(?:→\d+)? steps")
TONE = re.compile(r"(crosswalk (?:in|out))")


def clock_h(s: str) -> float:
    h, _, m = s.partition(":")
    return (int(h) % 12) + (int(m) / 60 if m else 0.0)


def clock_close(a: float, b: float, tol: float = 1.0) -> bool:
    d = abs(a - b) % 12
    return min(d, 12 - d) <= tol


def phrases(e: dict[str, Any]) -> list[tuple[str, float | None, int | None]]:
    """[(class, clock hours, steps)] of an event: the beeps' label / the speech phrases / the crosswalk tones."""
    text = str(e.get("text", ""))
    out: list[tuple[str, float | None, int | None]] = []
    if e.get("type") == "beeps":
        m = TONE.search(text)
        if m:
            return [(m.group(1), None, None)]
        s = STEPS.search(text)
        ck = e.get("clockText")
        out.append((str(e.get("label") or ""), clock_h(str(ck)) if ck else None, int(s.group(1)) if s else None))
        return out
    for m in PHRASE.finditer(text.replace("·", ",")):
        cls = m.group(1).strip().split(",")[-1].strip()
        out.append((cls, clock_h(m.group(2)), int(m.group(3)) if m.group(3) else None))
    return out


def same(a: dict[str, Any], b: dict[str, Any], dt: float) -> tuple[bool, int | None]:
    """(match, step difference b - a): same type, abs time <= dt, a phrase of ``a`` found in ``b`` with the same class and the clock within 1 h."""
    if a.get("type") != b.get("type") or abs(float(a["t"]) - float(b["t"])) > dt:
        return False, None
    pb = phrases(b)
    for ca, ka, sa in phrases(a):
        for cb, kb, sb in pb:
            if ca == cb and (ka is None or kb is None or clock_close(ka, kb)):
                return True, (sb - sa) if sa is not None and sb is not None else None
    return False, None


def verdicts() -> tuple[list[tuple[float, float]], list[dict[str, Any]]]:
    """(windows, verdict list [{verdict, event, src}]): review 5, plus review 4 / 3 verdicts of events in the windows that no newer review covers."""
    d5 = json.loads((FIX / "iphone0014_review5.json").read_text())
    wins = [(w["start"], w["end"]) for w in d5["windows"]]

    def inw(t: float) -> bool:
        return any(a <= t <= b for a, b in wins)

    out = [{"verdict": a["verdict"], "event": a["event"], "src": 5} for a in d5["annotations"] if inw(a["event"]["t"])]
    for n in (4, 3):
        for a in json.loads((FIX / f"iphone0014_review{n}.json").read_text())["annotations"]:
            e = a.get("event")
            if e and a.get("kind") == "verdict" and inw(e["t"]) and not any(same(e, v["event"], 1.5)[0] for v in out):
                out.append({"verdict": a["verdict"], "event": e, "src": n})
    return wins, out


def score(events: list[dict[str, Any]], wins: list[tuple[float, float]], vs: list[dict[str, Any]]) -> dict[str, Any]:
    ev = [e for e in events if e.get("type") in ("speech", "beeps") and any(a <= float(e["t"]) <= b for a, b in wins)]
    res: dict[str, Any] = {"events": len(ev)}
    for dt in (1.0, 2.0):
        hit = []
        errs = []
        for v in vs:
            if v["verdict"] != "correct":
                continue
            ms = [same(v["event"], e, dt) for e in ev]
            ok = [m for m in ms if m[0]]
            hit.append(bool(ok))
            errs += [m[1] for m in ok[:1] if m[1] is not None]
        res[f"hit{dt:g}"] = hit
        res[f"recall{dt:g}"] = [sum(hit), len(hit)]
        res[f"stepErr{dt:g}"] = {"n": len(errs), "mean": round(stats.mean(errs), 2) if errs else None, "meanAbs": round(stats.mean(abs(x) for x in errs), 2) if errs else None}
    bad = [v for v in vs if v["verdict"] in ("incorrect", "remove")]
    res["falseAlarms"] = [[round(float(e["t"]), 1), e["text"][:50]] for e in ev if any(same(v["event"], e, 1.0)[0] for v in bad)]
    res["unreviewed"] = [[round(float(e["t"]), 1), e["text"][:60]] for e in ev if not any(same(v["event"], e, 1.0)[0] for v in vs)]
    return res


def sign_p(a: list[bool], b: list[bool]) -> float:
    """Exact two-sided sign test on the discordant events of two hit vectors."""
    n10 = sum(1 for x, y in zip(a, b, strict=True) if x and not y)
    n01 = sum(1 for x, y in zip(a, b, strict=True) if y and not x)
    n = n10 + n01
    if n == 0:
        return 1.0
    k = min(n10, n01)
    return min(1.0, 2 * sum(math.comb(n, i) for i in range(k + 1)) / 2**n)


def winner(sc: dict[str, dict[str, Any]], peers: list[str]) -> str:
    best = max(peers, key=lambda r: sum(sc[r]["hit1"]))
    within = [best] + [r for r in peers if r != best and sign_p(sc[best]["hit1"], sc[r]["hit1"]) >= 0.05]
    return NAME[best] if len(within) == 1 else "tie " + "=".join(NAME[r] for r in within)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", default="/debug/lab/sensor_ab/m20/reviewscore")
    ap.add_argument("--jobs", default=str(mx.OUT))
    ap.add_argument("--peers", default=None, help="v26.5.21: comma list of matrix rows to score and decide among (default: the v26.5.20 rows)")
    a = ap.parse_args()
    if a.peers:
        PEERS[:] = a.peers.split(",")
        DECIDE[:] = PEERS
        NAME.clear()  # rows are shown under their own names
    wins, vs = verdicts()
    cnt = {k: sum(1 for v in vs if v["verdict"] == k) for k in ("correct", "incorrect", "remove")}
    md = [f"# review score on 0014 (windows {wins}; verdicts {cnt}, of which older reviews: {sum(1 for v in vs if v['src'] != 5)})", ""]
    c1 = score(rp.c1_of("0014")["ev"], wins, vs)
    md += [f"c1 (the target, today's engine) = the ceiling: recall {c1['recall1'][0]}/{c1['recall1'][1]} (+-1 s), {c1['recall2'][0]}/{c1['recall2'][1]} (+-2 s), false alarms {len(c1['falseAlarms'])}, unreviewed {len(c1['unreviewed'])}, step error {c1['stepErr1']}", ""]
    res: dict[str, Any] = {"windows": wins, "verdicts": cnt, "c1": c1, "cases": {}}
    summ: dict[str, str] = {}
    for case in CASES:
        sc = {r: score(mx.load_job(r, case, "0014", Path(a.jobs))["events"], wins, vs) for r in PEERS}
        res["cases"][case] = sc
        md += [f"## case {case}", "", "| row | recall +-1 s | recall +-2 s | false alarms | unreviewed | step err mean / mean abs (n) | events in windows |", "|---|---|---|---|---|---|---|",
               f"| c1 (target) | {c1['recall1'][0]}/{c1['recall1'][1]} | {c1['recall2'][0]}/{c1['recall2'][1]} | {len(c1['falseAlarms'])} | {len(c1['unreviewed'])} | {c1['stepErr1']['mean']} / {c1['stepErr1']['meanAbs']} ({c1['stepErr1']['n']}) | {c1['events']} |"]
        for r in PEERS:
            s = sc[r]
            md.append(f"| {NAME[r]} | {s['recall1'][0]}/{s['recall1'][1]} | {s['recall2'][0]}/{s['recall2'][1]} | {len(s['falseAlarms'])} | {len(s['unreviewed'])} | "
                      f"{s['stepErr1']['mean']} / {s['stepErr1']['meanAbs']} ({s['stepErr1']['n']}) | {s['events']} |")
        summ[case] = winner(sc, DECIDE)
        md += ["", f"review winner (peers {' / '.join(NAME[r] for r in DECIDE)}, sign test p < 0.05 vs the best): **{summ[case]}**", ""]
    md += ["## Review winner per case", "", "| case | review winner |", "|---|---|"] + [f"| {c} | {w} |" for c, w in summ.items()]
    res["winner"] = summ
    md += ["", "## Unreviewed and false-alarm events of c1 (today's engine) in the windows", "", f"false alarms: {c1['falseAlarms']}", "", f"unreviewed: {c1['unreviewed']}"]
    out = Path(a.out)
    out.with_suffix(".md").write_text("\n".join(md))
    out.with_suffix(".json").write_text(json.dumps(res, indent=1, default=str))
    print("\n".join(md))


if __name__ == "__main__":
    main()
