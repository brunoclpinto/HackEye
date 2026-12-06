"""v26.5.3: the focus-of-expansion walking frame on a stored run (``ego.walkingFrame`` "foe").

    python tools/foe_check.py augment <run dir> <video> [--workers 8]   add ``foe`` to the run's motion.npz (the flow pass)
    python tools/foe_check.py report  <run dir> <recording dir> [--collision c6]   psi_w from ``foe``: whole walk, halves, IQR

``augment`` replays the Lab's motion pass (``egoflow.ResidualFlowTrack`` over the 160 x 90 gray frames, one per source
frame) in parallel segments and stores the per-frame FOE (fraction of the width) next to the run's ``resid``; it also
checks that its ``resid`` equals the stored one (the same flow). A fresh Lab analysis writes ``foe`` itself.
``report`` runs ``engine.egosignals.foe.walking_yaw_foe`` with the run's lens (``collisions/<id>/collision.json``)
and prints the accept test of the plan: whole-walk IQR < 6 deg and the IQR of each half < 6 deg (0-450 s / 450-end),
next to v26.5.1's GPS-minus-heading estimate. Run it in the Lab container (numpy, OpenCV)."""

from __future__ import annotations

import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from engine.core.lens import Lens  # noqa: E402
from engine.egosignals import foe, imu, iphone, series  # noqa: E402

LAG = 6


def _segment(job: tuple[str, int, int]) -> tuple[int, Any, Any]:
    import cv2

    from engine.infer.egoflow import ResidualFlowTrack

    video, a, b = job
    cap = cv2.VideoCapture(video)
    start = max(0, a - LAG)
    cap.set(cv2.CAP_PROP_POS_FRAMES, start)
    track = ResidualFlowTrack()
    resid: list[float] = []
    fx: list[float] = []
    for i in range(start, b):
        ok, bgr = cap.read()
        if not ok:
            break
        small = cv2.resize(cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY), (160, 90), interpolation=cv2.INTER_AREA)
        r = track.push(small)
        if i >= a:
            resid.append(r)
            fx.append(track.foe)
    return a, np.array(resid, np.float32), np.array(fx, np.float32)


def augment(run_dir: str, video: str, workers: int = 8) -> None:
    path = Path(run_dir) / "motion.npz"
    with np.load(path) as z:
        arrays = {k: z[k] for k in z.files}
    n = len(arrays["t"])
    cuts = [k * n // workers for k in range(workers + 1)]
    with ProcessPoolExecutor(workers) as ex:
        parts = sorted(ex.map(_segment, [(video, cuts[k], cuts[k + 1]) for k in range(workers)]), key=lambda p: p[0])
    resid = np.concatenate([p[1] for p in parts])
    fx = np.concatenate([p[2] for p in parts])
    if len(fx) != n:
        raise SystemExit(f"decoded {len(fx)} frames, the run has {n}")
    old = arrays["resid"]
    same = np.isclose(resid, old, equal_nan=True, atol=1e-3)
    skip = np.zeros(n, dtype=bool)
    for c in cuts[1:-1]:
        skip[c : c + LAG] = True  # the first frames of a segment lack their 6 predecessors in the stored pass
    print(f"resid equals the stored one on {int((same | skip).sum())}/{n} frames")
    arrays["foe"] = fx
    np.savez_compressed(path, **arrays)
    print(f"foe: {int(np.isfinite(fx).sum())}/{n} frames with a verdict, median {float(np.nanmedian(fx)):.3f}")


def _stats(v: Any) -> dict[str, float]:
    v = np.asarray(v, dtype=float)
    v = v[np.isfinite(v)]
    if len(v) < 5:
        return {"n": float(len(v))}
    q = np.percentile(v, [10, 25, 50, 75, 90])
    return {"n": float(len(v)), "median": round(float(q[2]), 2), "iqr": round(float(q[3] - q[1]), 2), "p10": round(float(q[0]), 2), "p90": round(float(q[4]), 2)}


def report(run_dir: str, rec_dir: str, collision: str = "c6", cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    rd = Path(run_dir)
    with np.load(rd / "motion.npz") as z:
        t, f = z["t"], z["foe"]
    lens = Lens.from_dict(json.loads((rd / "collisions" / collision / "collision.json").read_text())["resolved"]["lens"])
    rec = Path(rec_dir)
    s = iphone.extract(str(rec / f"{rec.name}.telemetry.jsonl"))
    assert s is not None
    ego = json.loads((ROOT.parent / "common" / "config" / "collision.json").read_text())["ego"]
    sser = series.sensor_series(s, None, t, ego, 70.0)
    assert sser is not None
    series.sensor_heading(sser, sser["stat_imu"], ego)
    psi, valid, info = foe.walking_yaw_foe(t, f, lens, sser["heading_imu"], sser["stat_imu"], {**(ego.get("foe") or {}), **(cfg or {})})
    out: dict[str, Any] = {"info": info, "all": _stats(psi[valid]), "0-450": _stats(psi[valid & (t < 450)]), "450-end": _stats(psi[valid & (t >= 450)])}
    if "heading_dev_abs" in sser:
        g, gv, _ = imu.walking_yaw(sser["s"], t, sser["heading_dev_abs"], {**ego["gps"], **ego["walkYaw"]})
        out["gps"] = {"all": _stats(g[gv]), "0-450": _stats(g[gv & (t < 450)]), "450-end": _stats(g[gv & (t >= 450)])}
    return out


def main(argv: list[str]) -> None:
    if len(argv) >= 3 and argv[0] == "augment":
        w = int(argv[argv.index("--workers") + 1]) if "--workers" in argv else 8
        augment(argv[1], argv[2], w)
    elif len(argv) >= 3 and argv[0] == "report":
        c = argv[argv.index("--collision") + 1] if "--collision" in argv else "c6"
        print(json.dumps(report(argv[1], argv[2], c), indent=1))
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
