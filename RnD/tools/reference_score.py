"""Score runs against their recording's library reference (v26.4.3).

    docker exec rnd-lab-1 python /rnd/tools/reference_score.py <run-id> [<run-id> ...] [--cid c2]

CPU only, no model: ``lab.stages.reference.score_against_library`` per run (it also writes ``runs/<id>/reference-score.json``).
Prints one compact table per run: depth abs-rel median per band, map object IoU / surface agreement per band, and the
labVsRef heading error and speed ratio. The library is ``HACKEYE_REFERENCE_DIR`` (default ``/media/reference``)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lab.stages import reference as stage  # noqa: E402


def _f(v: float | None, digits: int = 3) -> str:
    return "-" if v is None else f"{v:.{digits}f}"


def table(res: dict[str, Any]) -> str:
    m = res["metrics"]
    lines = [
        f"{res['runId']}  {res['recording']}  {res['cid']}  vs {res['referenceRunId']}  depth={res.get('depthKind') or '-'}"
    ]
    lines.append(
        f"  {'band':>6}  {'depth absRel med':>16}  {'bias':>7}  {'depthRange med':>14}  {'bias':>7}  {'depth n':>8}"
        f"  {'map objIoU':>10}  {'map surfAgree':>13}"
    )
    depth = {b["band"]: b for b in m["depth"]["bands"]}
    drange = {b["band"]: b for b in (m.get("depthRange") or m["depth"])["bands"]}
    maps = {b["band"]: b for b in m["map"]["bands"]}
    refined = {b["band"]: b for b in (m.get("mapRefined") or {"bands": []})["bands"]}  # v26.4.5: only with birdseye.npz
    for band in list(depth) + [b for b in maps if b not in depth]:
        d, dr, mp = depth.get(band, {}), drange.get(band, {}), maps.get(band, {})
        lines.append(
            f"  {band:>6}  {_f(d.get('absRelMedian')):>16}  {_f(d.get('biasMedian')):>7}  "
            f"{_f(dr.get('absRelMedian')):>14}  {_f(dr.get('biasMedian')):>7}  {d.get('count', '-'):>8}  "
            f"{_f(mp.get('objIoU')):>10}  {_f(mp.get('surfaceAgree')):>13}"
        )
    if refined:
        lines.append("  mapRefined (the refiner layer, same cells; map = the online map above)")
        lines.append(f"  {'band':>6}  {'objPrec':>8}  {'objRecall':>9}  {'objIoU':>7}  {'surfAgree':>9}  {'unknown':>8}  | map: {'IoU':>6} {'surf':>6} {'unk':>6} {'prec':>6} {'rec':>6}")
        for band, rf in refined.items():
            mp = maps.get(band, {})
            lines.append(
                f"  {band:>6}  {_f(rf.get('objPrecision')):>8}  {_f(rf.get('objRecall')):>9}  {_f(rf.get('objIoU')):>7}"
                f"  {_f(rf.get('surfaceAgree')):>9}  {_f(rf.get('labUnknownShare')):>8}  |      {_f(mp.get('objIoU')):>6} "
                f"{_f(mp.get('surfaceAgree')):>6} {_f(mp.get('labUnknownShare')):>6} {_f(mp.get('objPrecision')):>6} {_f(mp.get('objRecall')):>6}"
            )
    lv = m["pose"]["labVsRef"]
    if lv is None:
        lines.append("  labVsRef: none (no world map)")
    else:
        lines.append(
            f"  labVsRef: heading err {_f(lv['headingErrDeg'], 2)} deg, speed ratio {_f(lv['speedRatio'])}, "
            f"{lv['segments']} segment(s)"
        )
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("runs", nargs="+", help="run ids")
    ap.add_argument("--cid", default=None, help="collision run (default the latest usable)")
    args = ap.parse_args()
    rc = 0
    for run_id in args.runs:
        try:
            print(table(stage.score_against_library(run_id, args.cid)))
        except Exception as exc:  # noqa: BLE001
            print(f"{run_id}: FAILED {exc!r}")
            rc = 1
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
