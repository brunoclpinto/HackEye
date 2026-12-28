"""v26.6.8 gate: the ARKit position in the world map's pose (``worldmap.poseFrom``) on ARKit walks, in the Lab container.

    docker exec rnd-lab-1 sh -c "cd /rnd && python tools/worldmap_arpose.py <runId>[:<rec>] ... [--variants speed,arkit,...] [--json out.json]"

Per run and variant (``worldmap`` overrides on top of the shipped config; the collision pass AND the offline map pass run in a scratch
directory, nothing is written into the run): the map's pose against the ARKit truth (``/debug/lab/calib/truth/<rec>.npz``, 6 fps grid,
``tools/ab/calib.position_error`` over 30 / 60 s windows, median every 5 s), the map agreement (``agree`` / ``agreePrior`` mean, p10),
the alignment's correction at the end, the world tracks' metrics (``worldtracks_metrics``) and the ms per frame of the map.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "ab"))
import offline_pass  # noqa: E402
import worldtracks_metrics as wtm  # noqa: E402
from ab import calib  # noqa: E402

VARIANTS = {   # v26.6.7 = "speed" (the pose from the ARKit speed x heading, the map's full alignment)
    "speed": {"alignWithArkit": "full"},
    "speed-small": {"alignWithArkit": "small"},
    "speed-off": {"alignWithArkit": "off"},
    "arkit": {"poseFrom": "arkit", "alignWithArkit": "small"},
    "arkit-off": {"poseFrom": "arkit", "alignWithArkit": "off"},
    "arkit-full": {"poseFrom": "arkit", "alignWithArkit": "full"},
}
TRUTH = HERE.parent.parent / "debug" / "lab" / "calib" / "truth"


def _s(v) -> dict:
    v = v[np.isfinite(v)]
    return {"mean": round(float(v.mean()), 4), "p10": round(float(np.percentile(v, 10)), 4)} if v.size else {}


def score(run_id: str, rec: str, name: str, over: dict) -> dict:
    tr = {k: np.asarray(v) for k, v in np.load(TRUTH / f"{rec}.npz", allow_pickle=True).items()}
    with offline_pass.scratch(run_id, {"worldmap": over}, worldmap=True, label=f"arpose-{name}") as p:
        with np.load(p.dir / "worldmap.npz") as z:
            t, pose = z["t"], z["pose"]
            agree, prior = z["agree"], z["agreePrior"]
            adeg, am, ms = z["alignDeg"], z["alignM"], z["ms"]
        acc = wtm.Acc()
        acc.add_doc(p.hazards)
        wt = acc.summary()
    tg = tr["t"]
    inside = (tg >= t[0]) & (tg <= t[-1])
    est = {"x": np.where(inside, np.interp(tg, t, pose[:, 0]), np.nan), "y": np.where(inside, np.interp(tg, t, pose[:, 1]), np.nan),
           "heading": np.where(inside, np.interp(tg, t, pose[:, 2]), np.nan)}
    # the position alone: the heading of the body frame replaced by the truth yaw + the run's median offset, so that the
    # causal ARKit heading's lag (a pose read up to the frame's cutoff) does not count as position error
    dyaw = np.interp(t, tg, tr["yaw"])
    off = float(np.nanmedian(pose[:, 2] - dyaw))
    est_p = {**est, "heading": np.where(inside, tr["yaw"] + off, np.nan)}
    return {
        "posOnly30_m": round(calib.position_error(est_p, tr, 30.0), 3),
        "posOnly60_m": round(calib.position_error(est_p, tr, 60.0), 3),
        "pos30_m": round(calib.position_error(est, tr, 30.0), 3),
        "pos60_m": round(calib.position_error(est, tr, 60.0), 3),
        "agree": _s(agree), "agreePrior": _s(prior),
        "alignDegEnd": round(float(adeg[-1]), 2), "alignMMax": round(float(np.max(am)), 2),
        "msMean": round(float(np.mean(ms)), 2),
        "worldTracks": {k: wt[k] for k in ("1_poseDriftProxy", "2_continuity", "2b_trusted", "4_missing")},
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("runs", nargs="+", help="<runId>:<recording>")
    ap.add_argument("--variants", default=",".join(VARIANTS))
    ap.add_argument("--json", default=None)
    a = ap.parse_args()
    out: dict = {}
    for spec in a.runs:
        run_id, rec = spec.split(":")
        for name in a.variants.split(","):
            r = score(run_id, rec, name, VARIANTS[name])
            out[f"{rec}/{name}"] = r
            d = r["worldTracks"]["1_poseDriftProxy"]["pointLike"]
            print(f"{rec} {name:11s} pos30 {r['pos30_m']} pos60 {r['pos60_m']} (position only {r['posOnly30_m']} / {r['posOnly60_m']}) | agree {r['agree'].get('mean')} prior {r['agreePrior'].get('mean')} "
                  f"| align {r['alignDegEnd']} deg max {r['alignMMax']} m | wt pointLike speed p50 {d['speedMedianMps']} spread p50 {d['positionSpreadMedianM']} "
                  f"| {r['msMean']} ms", flush=True)
    if a.json:
        Path(a.json).write_text(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
