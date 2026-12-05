"""Offline reference of a Lab run, headless (v26.4.0): builds ``runs/<id>/reference/`` and prints the metrics.

    docker compose run --rm rnd python tools/reference_report.py <runId> [--json]

Runs the same stage as the Lab's "Build reference" button (``lab.stages.reference.build_reference``): DA3-BASE on the GPU per window
(loaded for the job, released at the end), then the CPU steps. Needs the run done with its c1 collision run. Do not run it while
the GPU is in use by something else. Writes ``reference.json``, ``track.npz``, ``depth.npz``, ``hindsight.npz`` and ``reference.png``.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import lab.stages.reference as stage


def _fmt(v: object, digits: int = 3) -> str:
    return "-" if v is None else f"{v:.{digits}f}" if isinstance(v, float) else str(v)


def print_metrics(doc: dict) -> None:
    m = doc["metrics"]
    p = m["pose"]
    print(
        f"reference {doc['version']}  {doc['keyframes']} keyframes  {doc['timings']['totalS']} s  (collision {doc['collision']})"
    )
    print(f"pose: path {_fmt(p['pathM'], 1)} m in {_fmt(p['durationS'], 1)} s, GPS ratio {_fmt(p['gpsRatio'], 2)}")
    lr, rg = p.get("labVsRef"), p.get("refVsGyro")
    if lr:
        print(
            f"  lab vs ref: position error {_fmt(lr['transErrM'], 2)} m, heading error {_fmt(lr['headingErrDeg'], 1)} deg, "
            f"speed ratio {_fmt(lr['speedRatio'], 2)} ({lr['segments']} segments)"
        )
    if rg:
        print(f"  ref vs gyro: heading error {_fmt(rg['headingErrDeg'], 1)} deg per 10 s ({rg['segments']} segments)")
    print("map (band: object precision / recall / IoU, surface agree, lab unknown, cells):")
    for b in m["map"]["bands"]:
        print(
            f"  {b['band']:>6} m  {_fmt(b['objPrecision'])} {_fmt(b['objRecall'])} {_fmt(b['objIoU'])}  "
            f"{_fmt(b['surfaceAgree'])}  {_fmt(b['labUnknownShare'])}  {b['cells']}"
        )
    print("depth (band: abs-rel median / p90, cells):")
    for b in m["depth"]["bands"]:
        print(f"  {b['band']:>6} m  {_fmt(b['absRelMedian'])} {_fmt(b['absRelP90'])}  {b['count']}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("run_id")
    ap.add_argument("--json", action="store_true", help="print the whole reference.json instead of the table")
    args = ap.parse_args()
    t0 = time.monotonic()
    last = [-1]

    def report(fraction: float) -> None:
        pct = int(fraction * 100)
        if pct // 5 != last[0] // 5:
            last[0] = pct
            print(f"[{time.monotonic() - t0:6.1f}s] {pct}%", file=sys.stderr, flush=True)

    doc = stage.build_reference(args.run_id, report=report)
    if args.json:
        print(json.dumps(doc, indent=2))
    else:
        print_metrics(doc)


if __name__ == "__main__":
    main()
