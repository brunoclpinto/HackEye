"""Run metrics of iPhone recordings (HKA26.3, DECISIONS "HKA26.3 run metrics").

Reads the timings and resources sidecars (common/docs/device-parity.md §4.1, §4.3) of each run and reports only
the measures that can't be derived from each other:

1. cpuMsPerFrame: CPU ms of the analysed frame (all stages, from `cpuMs`), raw and rescaled to the unthrottled clock.
2. throttle: the clock factor (CPU ms of a fixed-work step, now vs unthrottled) and the time it starts.
3. aneMsPerFrame: accelerator ms of the model stages = wall - CPU (seg, depth); there is no Neural Engine counter.
4. backgroundCores: process CPU - stage CPU - motion CPU, i.e. writers, ARKit, encoding, audio.
5. loadCores: process CPU; with several runs in time order, the heat model (accumulated load, leak tau 600 s,
   carried across the gaps) at each thermal transition.

v26.4.8 additions: `subMs` / `subCpuMs` (parts inside a stage, e.g. `detection.planeFit`; already inside the stage's own entry, so
never added to the totals) are reported as median CPU ms per key in `subCpuP50`, and `anchorFrozenPct` is the share of frames
whose plane anchor was frozen when detection began (the plane fit runs only before that). `preprocess` holds, from 26.4.8, the CPU
of the side queue that runs the depth input, LiDAR grid and sensors snapshot during the seg prediction (its wall is only the join wait).

Derived, reported only as a check: fps = 1000 / mean(totalMs) while the analysis queue is ~100 % busy; dropped
source frames = source fps - fps. The first STEADY_S seconds are not steady state (the live series window fills)
and are left out of the per-frame figures.

Usage (stdlib only): python3 -I run_metrics.py [--cores 6] [--tau 600] LABEL=PART_DIR[,PART_DIR...] ...
A part dir holds <name>.timings.jsonl and <name>.resources.jsonl, or timings.jsonl / resources.jsonl.
"""

from __future__ import annotations

import argparse
import glob
import json
import math
import os
import statistics as st

STEADY_S = 30.0  # the live series window (LiveRunner) fills during the first 30 s
FIXED_WORK = ("seg", "depth")  # same model, same input size every frame: their CPU ms read the clock
MODEL_STAGES = ("seg", "depth")
BIN_S = 30.0
THROTTLE_ON = 1.3  # clock factor that counts as throttled


def lines(path: str) -> list[dict]:
    out = []
    if os.path.exists(path):
        with open(path) as f:
            for raw in f:
                raw = raw.strip()
                if raw:
                    try:
                        out.append(json.loads(raw))
                    except json.JSONDecodeError:
                        pass
    return out


def sidecar(part: str, kind: str) -> str:
    hits = glob.glob(os.path.join(part, f"*.{kind}.jsonl"))
    return hits[0] if hits else os.path.join(part, f"{kind}.jsonl")


def run(label: str, parts: list[str], cores: int) -> dict:
    frames, motion, samples = [], [], []
    for p in parts:
        t = lines(sidecar(p, "timings"))
        frames += [x for x in t if x.get("type") == "frame"]
        motion += [x for x in t if x.get("type") == "motion"]
        samples += [x for x in lines(sidecar(p, "resources")) if x.get("type") == "sample"]
    if not frames or not samples:
        return {"label": label, "error": "no frames or no samples"}
    t0, t1 = samples[0]["t"], samples[-1]["t"]
    dur = t1 - t0
    cpu = lambda f, s: (f.get("cpuMs") or {}).get(s, 0.0)  # noqa: E731

    # Clock factor per bin: median CPU ms of the fixed-work steps vs the fastest bin (the unthrottled clock).
    bins: dict[int, list[dict]] = {}
    for f in frames:
        bins.setdefault(int((f["t"] - t0) // BIN_S), []).append(f)
    fixed = {b: st.median(sum(cpu(f, s) for s in FIXED_WORK) for f in fs) for b, fs in bins.items() if len(fs) >= 5}
    ref = min(fixed.values())
    factor = {b: v / ref for b, v in fixed.items()}
    onset = next((b * BIN_S for b in sorted(factor) if factor[b] >= THROTTLE_ON), None)

    steady = [f for f in frames if f["t"] - t0 >= STEADY_S]
    raw = [sum((f.get("cpuMs") or {}).values()) for f in steady]
    norm = [sum((f.get("cpuMs") or {}).values()) / factor.get(int((f["t"] - t0) // BIN_S), 1.0) for f in steady]
    ane = [sum(max(0.0, f["stages"].get(s, 0.0) - cpu(f, s)) for s in MODEL_STAGES) for f in steady]

    stage_core_s = sum(sum((f.get("cpuMs") or {}).values()) for f in frames) / 1000
    motion_core_s = sum((m.get("cpuMs") if m.get("cpuMs") is not None else m.get("ms", 0.0)) for m in motion) / 1000
    proc_core_s, prev = 0.0, t0
    for x in samples:
        proc_core_s += x["cpuPct"] / 100 * cores * (x["t"] - prev)
        prev = x["t"]

    thermal, last = {}, None
    for x in samples:
        if x["thermal"] != last:
            thermal[x["thermal"]] = round(x["t"] - t0)
            last = x["thermal"]
    fps = len(frames) / dur
    sub: dict[str, list[float]] = {}
    for f in steady:
        for k, v in (f.get("subCpuMs") or {}).items():
            sub.setdefault(k, []).append(v)
    frozen = [f["anchorFrozen"] for f in steady if "anchorFrozen" in f]
    return {
        "label": label,
        "durationS": round(dur),
        "frames": len(frames),
        "cpuMsPerFrame": round(st.median(raw), 1),
        "cpuMsPerFrameUnthrottled": round(st.median(norm), 1),
        "throttleFactor": round(st.median(factor[b] for b in factor if onset is not None and b * BIN_S >= onset), 2)
        if onset is not None
        else 1.0,
        "throttleOnsetS": onset,
        "aneMsPerFrame": round(st.median(ane), 1),
        "backgroundCores": round((proc_core_s - stage_core_s - motion_core_s) / dur, 2),
        "loadCores": round(proc_core_s / dur, 2),
        "thermalFirstS": thermal,
        "subCpuP50": {k: round(st.median(v), 2) for k, v in sorted(sub.items())},
        "anchorFrozenPct": round(100 * sum(frozen) / len(frozen)) if frozen else None,
        "check": {
            "fps": round(fps, 2),
            "fpsFromTotalMs": round(1000 / st.mean(f["totalMs"] for f in frames), 2),
            "analysisBusyPct": round(sum(f["totalMs"] for f in frames) / 1000 / dur * 100),
        },
        "_samples": samples,
        "_cores": cores,
    }


def heat(results: list[dict], tau: float) -> None:
    """Accumulated load with a leak (dH/dt = load - H / tau) across the runs in the given (time) order, gaps
    included (no app load); adds the heat at each thermal transition."""
    h, t = 0.0, None
    for r in results:
        if "_samples" not in r:
            continue
        marks, last = {}, "nominal"
        for x in r["_samples"]:
            if t is not None:
                dt = x["t"] - t
                load = x["cpuPct"] / 100 * r["_cores"] if dt <= 5 else 0.0  # a longer step is a gap: no app load
                h = h * math.exp(-dt / tau) + load * dt
            t = x["t"]
            if x["thermal"] != last:
                marks[x["thermal"]] = round(h)
                last = x["thermal"]
        r["heatAtTransition"] = marks


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--cores", type=int, default=6, help="CPU cores of the device (A14: 6)")
    ap.add_argument("--tau", type=float, default=600.0, help="heat leak time constant, s")
    ap.add_argument("runs", nargs="+", help="LABEL=PART_DIR[,PART_DIR...] in time order")
    a = ap.parse_args()
    results = [run(lbl, dirs.split(","), a.cores) for lbl, dirs in (r.split("=", 1) for r in a.runs)]
    heat(results, a.tau)
    for r in results:
        r.pop("_samples", None)
        r.pop("_cores", None)
        print(json.dumps(r))


if __name__ == "__main__":
    main()
