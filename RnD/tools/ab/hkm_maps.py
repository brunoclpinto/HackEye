"""v26.5.21: an ``hkm`` depth map for a stored run, written as a SCRATCH run (never through the live Lab).

A run's grids / motion do not depend on the depth model, so the scratch run symlinks them from the source run (any depth) and only the
depth map is computed: the same frames (times of the source ``grids.npz``), the same camera inputs (``lab.stages.depthcond.HkmCamera``,
``--cond imu`` | ``zeros``), the same 120x68 float16 resize as ``lab.stages.inference``. Use it with a scratch Lab dir:

    HACKEYE_LAB_DIR=/debug/scratch-w5/lab python tools/ab/hkm_maps.py --src e7e456d28792 --new 5c0a00140001 --cond imu
    HACKEYE_LAB_DIR=/debug/scratch-w5/lab python tools/matrix.py ...   (collision passes read the scratch store)

``--lab-dir`` (default ``$HACKEYE_LAB_DIR``) must already hold the symlinked ``recordings`` / ``sensors`` / ``reviews`` / ``runs`` of the live
store; this tool adds ``runs/<new>/`` only (own directory, symlinks to the source's grids / motion). Landscape full-frame runs only.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))


def ticks_of(req: dict) -> list[float]:  # type: ignore[type-arg]
    """The analysed-frame ticks of a run request: the listed times of a frame-list run (v26.6.0, no ``fps`` needed), else ``start + k / fps``."""
    if req.get("frameTimes"):
        return [float(t) for t in req["frameTimes"]]
    start, fps = float(req["start"]), float(req.get("fps") or 6.0)
    return [start + k / fps for k in range(int(np.ceil((float(req["end"]) - start) * fps - 1e-9)))]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True, help="source run id (grids / motion are linked from it)")
    ap.add_argument("--new", required=True, help="the scratch run id (12 hex)")
    ap.add_argument("--cond", default="imu", choices=["imu", "zeros"])
    ap.add_argument("--lab-dir", default=os.environ.get("HACKEYE_LAB_DIR", ""))
    a = ap.parse_args()
    if not a.lab_dir or os.environ.get("HACKEYE_LAB_DIR") != a.lab_dir:
        print("set HACKEYE_LAB_DIR to the scratch lab dir (and pass the same --lab-dir)", file=sys.stderr)
        return 2
    import torch

    from engine.infer.depth.model import DepthModel
    from lab import recordings
    from lab.stages.depthcond import HkmCamera
    from lab.stages.frames import _FrameReader
    from lab.store import constants

    src = Path(a.lab_dir) / "runs" / a.src
    doc = json.loads((src / "run.json").read_text())
    req = doc["request"]
    assert doc.get("orientation", "landscape") == "landscape" and doc.get("gridWindow") is None, "landscape full-frame only"
    rec = recordings.get_recording(req["recording"])
    assert rec is not None
    with np.load(src / "grids.npz") as z:
        t_grids = z["t"]
    cam = HkmCamera(rec, a.cond)
    sens = recordings.sensors_for(rec["id"]) if rec.get("telemetry") else None
    reader = _FrameReader(rec, motion_end=None, frame_times=(sens or {}).get("frame_t"))
    model = DepthModel(torch.device("cuda"), "hkm")
    ticks = ticks_of(req)
    n_target = len(ticks)
    maps: list[np.ndarray] = []
    times: list[float] = []
    t0 = time.time()
    try:
        for k in range(n_target):
            got = reader.read(ticks[k])
            if got is None:
                break
            frame_t, bgr = got
            if reader.frame_t is not None and times and frame_t <= times[-1] + 1e-9:
                continue
            raw, units = model.predict(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB), **cam.at(frame_t))
            small = cv2.resize(raw, (constants.DEPTH_W, constants.DEPTH_H), interpolation=cv2.INTER_AREA)
            small[~np.isfinite(small) | (small <= 0)] = np.nan
            maps.append(np.clip(small, constants.DEPTH_MIN_M, constants.DEPTH_MAX_M).astype(np.float16))
            times.append(frame_t)
            if k % 600 == 0:
                print(f"{a.new} {k}/{n_target} {time.time() - t0:.0f}s", flush=True)
    finally:
        reader.close()
    if len(times) != len(t_grids) or not np.allclose(times, t_grids):
        print(f"time mismatch: {len(times)} vs {len(t_grids)} frames", file=sys.stderr)
        return 1
    new = Path(a.lab_dir) / "runs" / a.new
    new.mkdir(parents=True, exist_ok=True)
    for n in ("grids.npz", "motion.npz", "sensor_cutoff.npz"):  # the last one only exists for frame-list runs (v26.6.0)
        link = new / n
        if (src / n).exists() and not link.exists():
            link.symlink_to((src / n).resolve())
    np.savez_compressed(
        new / "depth.npz",
        depth=np.stack(maps),
        t=np.array(times, np.float64),
        units=np.array("metric"),
        anchor=np.array(constants.DEPTH_ANCHOR["hkm"]),
    )
    doc = {**doc, "id": a.new, "depth": "hkm", "request": {**req, "depth": "hkm", **({"depthCond": "zeros"} if a.cond == "zeros" else {})}}
    doc.pop("collisions", None)
    doc.pop("collisionSeq", None)
    (new / "run.json").write_text(json.dumps(doc))
    print(f"{a.new}: {len(maps)} maps, {time.time() - t0:.0f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
