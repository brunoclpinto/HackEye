"""v26.7.0 P1: the run-anchored ego series on a real walk: every Nth frame equals the whole-run batch bit for bit, and the cost
per frame stays flat.

    python -m tests.anchored_walk_check [recording id, default Chest-left-iphone-0066] [every, default 25]

Runs in the check container (``/media`` holds the recordings; the sensor cache goes to a temp dir). The walk's own inputs are its
telemetry (``lab.store.recordings.sensors_for``), its frame times and sensor cutoffs (the ``timings`` sidecar). The Lab's motion
track needs the video pass, so a deterministic stand-in is used (a golden clip's motion repeated over the walk): the series under
test read the IMU of the walk and only the stand-in's dx / FOE columns. Prints the check and ``refresh`` ms p50 of the first and
last minute."""

from __future__ import annotations

import math
import os
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np

RND = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(RND / "src"), str(RND)]
os.environ.setdefault("HACKEYE_LAB_DIR", tempfile.mkdtemp(prefix="anchored-walk-"))

DEVICE = RND.parent / "common" / "config" / "device" / "hkm-v26.6.11.json"
CLIP = RND.parent / "common" / "fixtures" / "parity" / "t0003-0015__lidar" / "inputs"


def walk_inputs(rec_id: str) -> tuple[Any, dict[str, Any], np.ndarray, np.ndarray]:
    """(run-state stand-in, sensors, frame times, sensor cutoffs) of a recording; None-free or an exception."""
    import json

    from engine.core.lens import Lens
    from lab.store import recordings, requests

    rec = recordings.get_recording(rec_id)
    if rec is None or not rec.get("timings"):
        raise SystemExit(f"{rec_id}: no recording or no timings sidecar under {recordings.MEDIA_DIR}")
    sens = recordings.sensors_for(rec_id)
    if sens is None:
        raise SystemExit(f"{rec_id}: no telemetry")
    name = Path(str(rec["timings"])).name
    times, cuts = requests.read_frame_timings(rec, name)
    keep = [i for i in range(len(times)) if math.isfinite(cuts[i])]
    t, c = np.asarray(times)[keep], np.asarray(cuts)[keep]
    ok = np.concatenate([[True], np.diff(t) > 1e-9])  # the analysis rule: a frame time that does not advance is the same frame
    t, c = t[ok], c[ok]
    cfg = json.loads(DEVICE.read_text())["collision"]
    hfov = 65.0
    s = SimpleNamespace(
        ego_cfg=cfg["ego"],
        settings=SimpleNamespace(hfov_deg=hfov),
        flow_lens=None,
        lens=Lens.from_hfov(hfov, 240.0, 135.0),
        sser={"pitchSource": "grav"},
        heading_source="imu",
        use_gps=False,
        ar_walk=None,
        times=t,
        sensors=None,
        motion=None,
    )
    return s, sens, t, c


def stand_in_motion(t_start: float, t_end: float) -> dict[str, Any]:
    """A 30 Hz motion track over [t_start, t_end]: the golden clip's dx / dy / resid / FOE repeated."""
    import json

    mj = json.loads((CLIP / "motion.json").read_text())
    base_t, cols = np.asarray(mj["t"], np.float64), np.load(CLIP / "motion.npy").astype(np.float64)
    period = float(base_t[-1] - base_t[0]) + 0.034
    n = int(math.ceil((t_end - t_start) / period)) + 1
    m: dict[str, Any] = {"t": np.concatenate([base_t - base_t[0] + t_start + k * period for k in range(n)])}
    for j, key in enumerate(mj["columns"]):
        m[key] = np.concatenate([cols[:, j]] * n)
    return m


def _rebuild_ms(s: Any, motion: dict[str, Any], sens: dict[str, Any], t: float, cutoff: float) -> float:
    """What ``CausalRunner._refresh`` costs without the engine: ``ego_series`` + ``walking_frame`` over the last 30 s."""
    import copy

    from engine.pipeline.live import crop_motion, crop_sensors
    from engine.pipeline.stages import ego_series, walking_frame

    b = copy.copy(s)
    a = time.perf_counter()
    b.motion = crop_motion(motion, t - 30.0, t)
    b.sensors = crop_sensors(sens, t - 36.0, cutoff)
    ego_series(b, gps_step=False)
    walking_frame(b)
    return (time.perf_counter() - a) * 1000.0


def check(rec_id: str = "Chest-left-iphone-0066", every: int = 25) -> dict[str, Any]:
    from tests.test_anchored_ego import WIN, diffs, reference_rows

    from engine.egosignals.anchored import AnchoredEgo
    from engine.pipeline.live import crop_sensors, ready

    s, sens, times, cuts = walk_inputs(rec_id)
    motion = stand_in_motion(float(times[0]) - 0.5, float(times[-1]) + 1.0)
    motion = {k: v[: int(np.searchsorted(motion["t"], float(times[-1]) + 1.0))] for k, v in motion.items()}
    # the first frame the run analyses: >= 2 motion samples and the IMU samples ``ready`` wants (``CausalRunner.run``)
    i0 = next(
        i
        for i in range(len(times))
        if ready({"t": motion["t"][: int(np.searchsorted(motion["t"], times[i], side="right"))]}, crop_sensors(sens, -math.inf, float(cuts[i])))
    )
    times, cuts = times[i0:], cuts[i0:]
    why: list[str] = []
    eng = AnchoredEgo.create(s, motion, sens, float(times[0]), float(cuts[0]), why)
    if eng is None:
        raise SystemExit(f"{rec_id}: the app's engine would not follow this run ({why[0]}): nothing to check")
    ms: list[float] = []
    old_ms: list[float] = []  # today's 30 s rebuild at the checked frames
    bad: list[str] = []
    checked = 0
    for i, (t, c) in enumerate(zip(times, cuts, strict=True)):
        a = time.perf_counter()
        got = eng.rows(float(t), float(c), WIN)
        ms.append((time.perf_counter() - a) * 1000.0)
        if i % every == 0 or i == len(times) - 1:
            want = reference_rows(s, motion, sens, float(t), float(c), eng.dt)
            old_ms.append(_rebuild_ms(s, motion, sens, float(t), float(c)))
            checked += 1
            d = diffs(got, want)
            if d:
                bad.append(f"frame {i} t={t:.2f}: {d}")
    first = [m for m, t in zip(ms, times, strict=True) if t < times[0] + 60.0]
    last = [m for m, t in zip(ms, times, strict=True) if t >= times[-1] - 60.0]
    out = {
        "recording": rec_id,
        "frames": len(times),
        "durationS": round(float(times[-1] - times[0]), 1),
        "checked": checked,
        "mismatches": bad,
        "refreshMsP50FirstMinute": round(float(np.median(first)), 2),
        "refreshMsP50LastMinute": round(float(np.median(last)), 2),
        "rebuild30sMsP50": round(float(np.median(old_ms)), 2),
    }
    return out


if __name__ == "__main__":
    res = check(*(sys.argv[1:2] or ["Chest-left-iphone-0066"]), *([int(sys.argv[2])] if len(sys.argv) > 2 else []))  # type: ignore[arg-type]
    for k, v in res.items():
        print(f"{k}: {v}")
    sys.exit(1 if res["mismatches"] else 0)
