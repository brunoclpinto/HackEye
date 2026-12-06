"""v26.5.5 (W2): offline collision pass of a Lab run, in memory, scored against the recording's LiDAR.

Never writes into the run (no collision id is allocated): it rebuilds the settings exactly like ``lab.stages.collision.collision_pass``,
calls ``run_collision`` with optional config overrides (``--cfg dotted.key=<json>``), and prints

* band tables (median abs rel / bias per LiDAR band 0-1, 1-2, 2-3, 3-5, 5-8 m and 0-5 m) of the scaled mono depth as the pass used it
  (``ego.depthScale`` and the static-object factor), on the halves ``--split`` seconds apart, and
* the speech / beep counts and the camera height setting the pass resolved.

``--lidar on|off``: ``off`` sets ``depth.lidar.mode`` to ``off`` (the pass ignores the LiDAR provider; the no-LiDAR rules apply).
``--dump FILE``: write the ego depth scale per frame and the events (json) for later comparison; ``--same A B`` compares two dumps.

Run inside the lab container: ``python3 /rnd/tools/mobile_prior_check.py <runId> --lidar off --split 450``.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import sys
from typing import Any

import numpy as np

sys.path.insert(0, "/rnd/src")
sys.path.insert(0, "/rnd")


def run_pass(run_id: str, cfg: dict[str, Any], lidar: str) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], np.ndarray, Any]:
    import collision
    import worldmap

    from lab import collisions, recordings
    from lab import sounds as lab_sounds
    from lab.stages.collision import ego_sources, lidar_provider
    from lab.store import constants, runs

    doc = runs.get_run(run_id)
    config = collision.load_config()
    for k, v in cfg.items():
        d = config
        parts = k.split(".")
        for p in parts[:-1]:
            d = d[p]
        if v == "__delete__":
            d.pop(parts[-1], None)
        else:
            d[parts[-1]] = v
    if lidar == "off":
        config["depth"]["lidar"]["mode"] = "off"
    wcfg = worldmap.load_config()
    stored = recordings.get_settings(doc["request"]["recording"], config["defaultMount"])
    side = doc["request"].get("side") or stored["cameraSide"]
    settings = collision.resolve_settings(
        config, stored["mount"], stored["hfovDeg"], stored["cameraHeightM"], stored["stepLengthM"],
        projection=stored["projection"], distance_source=stored["distanceSource"], user_height_m=stored["userHeightM"],
        camera_location=stored["cameraLocation"], camera_side=side, object_distance=stored["objectDistance"],
        use_horizon=stored["useHorizon"],
    )
    out = runs.run_dir(run_id)
    with np.load(out / "grids.npz") as z:
        grids, times = z["grids"], z["t"]
    motion = None
    if (out / "motion.npz").exists():
        with np.load(out / "motion.npz") as z:
            motion = {"t": z["t"], "dx": z["dx"], "dy": z["dy"]}
            for key in ("resid", "foe"):
                if key in z.files:
                    motion[key] = z[key]
    sens = recordings.sensors_for(doc["request"]["recording"])
    rec = recordings.get_recording(doc["request"]["recording"]) or {}
    k_lens = collisions.source_lens(sens, settings.hfov_deg, settings.projection, grids.shape[2], grids.shape[1],
                                    header_hfov=(rec.get("headerDefaults") or {}).get("hfovDeg"))
    if k_lens is not None:
        settings = dataclasses.replace(settings, lens=k_lens)
    with np.load(out / "depth.npz") as z:
        units = str(z["units"]) if "units" in z.files else "metric"
        anchor = str(z["anchor"]) if "anchor" in z.files else ""
        variant = doc["request"].get("depth") or doc.get("depth") or ""
        if anchor in constants.SUPERSEDED_ANCHORS.get(variant, ()):
            anchor = ""
        if anchor not in ("per-frame", "initial", "plane", "none"):
            anchor = constants.DEPTH_ANCHOR.get(variant)
        if anchor is None:
            anchor = "per-frame" if units == "relative" else "none"
        depth = {"t": z["t"], "depth": z["depth"], "units": units, "anchor": anchor}
    extra: dict[str, Any] = {"sensors": sens}
    lid_cfg = config["depth"]["lidar"]
    provider = lidar_provider(rec, depth["depth"].shape[-2:], int(lid_cfg.get("holdOut", 0)))
    if provider is not None:
        extra["lidar"] = provider
    ego_sources(sens)
    hazards, events = collision.run_collision(grids, times, doc["classNames"], config, settings, motion, depth=depth,
                                              sounds=lab_sounds.profile(), worldmap_config=wcfg, **extra)
    return hazards, events, doc, times, depth


def scales_of(hazards: dict[str, Any], n: int) -> np.ndarray:
    out = np.full(n, np.nan)
    for f in hazards.get("frames", []):
        i, v = f.get("index"), (f.get("ego") or {}).get("depthScale")
        if isinstance(i, int) and 0 <= i < n and isinstance(v, (int, float)):
            out[i] = v
    return out


def band_tables(run_id: str, doc: dict[str, Any], hazards: dict[str, Any], split: float, gain: float = 1.0) -> dict[str, Any]:
    from engine.pipeline import object_kinds
    from lab import recordings
    from lab.stages import lidar as sl
    from lab.store import runs

    rec = recordings.get_recording(doc["request"]["recording"])
    reader = sl.open_reader(rec)
    with np.load(runs.run_dir(run_id) / "depth.npz") as z:
        depth, times = z["depth"].astype(np.float32), z["t"]
    sc = scales_of(hazards, len(times)) * gain
    factor = ((hazards.get("settings") or {}).get("depthMobile") or {}).get("objectFactor")
    objfix = None
    if factor:
        with np.load(runs.run_dir(run_id) / "grids.npz") as z:
            grids = z["grids"]
        objfix = (grids, object_kinds(doc["classNames"]), float(factor))
    res = {}
    for name, sel in (("first", times < split), ("second", times >= split), ("all", times >= 0)):
        idx = np.nonzero(sel)[0]
        b = sl.score(depth[idx], times[idx], reader, False, sc[idx],
                     objfix=None if objfix is None else (objfix[0][idx], objfix[1], objfix[2]))
        res[name] = {"matched": b["matched"], "bands": b["bands"], "near": b["near"]}
    return res


def grid_search(run_id: str, doc: dict[str, Any], hazards: dict[str, Any], split: float, gains: list[float], factors: list[float]) -> None:
    """Score the scaled mono depth for every (gain, objectFactor) pair on each half: the mean of the median abs rel of the 1-2, 2-3
    and 3-5 m bands (and the 1-2 m bias). The plane scale does not depend on the object factor, so one pass serves the grid."""
    from engine.pipeline import object_correct, object_kinds
    from lab import recordings
    from lab.stages import lidar as sl
    from lab.store import runs

    reader = sl.open_reader(recordings.get_recording(doc["request"]["recording"]))
    with np.load(runs.run_dir(run_id) / "depth.npz") as z:
        depth, times = z["depth"].astype(np.float32), z["t"]
    with np.load(runs.run_dir(run_id) / "grids.npz") as z:
        grids = z["grids"]
    lut = object_kinds(doc["classNames"])
    sc = scales_of(hazards, len(times))
    lids = {}
    for i, t in enumerate(times):
        k = reader.at_video_t(float(t))
        if k is not None and np.isfinite(sc[i]):
            lids[i] = sl.to_grid(reader.read(k)[0], depth.shape[-1], depth.shape[-2])
    for f in factors:
        dfix = {i: (object_correct(depth[i], grids[i], lut, f) if f != 1.0 else depth[i]) for i in lids}
        for g in gains:
            row = []
            for half, sel in (("first", lambda t: t < split), ("second", lambda t: t >= split)):
                pa = [[] for _ in sl.BANDS]
                pb = [[] for _ in sl.BANDS]
                for i, lid in lids.items():
                    if not sel(times[i]):
                        continue
                    for j, (a, b, _n, _nb) in enumerate(sl.frame_stats(dfix[i] * float(sc[i] * g), lid, False)):
                        pa[j].append(a)
                        pb[j].append(b)
                docs = [sl._band_doc(lo, hi, np.concatenate(pa[j]), np.concatenate(pb[j]), 1, 1) for j, (lo, hi) in enumerate(sl.BANDS)]
                mean3 = np.mean([docs[j]["medAbsRel"] for j in (1, 2, 3)])
                row.append(f"{half}: mean(1-2,2-3,3-5) medAbsRel {mean3:.4f}  1-2 m {docs[1]['medAbsRel']}/{docs[1]['biasRel']}  3-5 m bias {docs[3]['biasRel']}")
            print(f"objectFactor {f:.2f} gain x{g:.3f}: " + " | ".join(row), flush=True)


def print_tables(tag: str, res: dict[str, Any]) -> None:
    for half, r in res.items():
        print(f"{tag} [{half}] matched {r['matched']}")
        for b in [*r["bands"], r["near"]]:
            print(f"   {b['lo']:.0f}-{b['hi']:.0f} m  n {b['n']:>9}  medAbsRel {b['medAbsRel']}  biasRel {b['biasRel']}  biasM {b['biasM']}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("run", nargs="?")
    ap.add_argument("--lidar", default="off", choices=["on", "off"])
    ap.add_argument("--cfg", action="append", default=[])
    ap.add_argument("--split", type=float, default=450.0)
    ap.add_argument("--gains", help="comma list: also score the near bands with the pass's scale x each gain (planeTrack gain fit)")
    ap.add_argument("--grid", help="gains:factors, e.g. 0.88,0.9:0.65,0.7,0.75 (scale multipliers x objectFactors)")
    ap.add_argument("--dump")
    ap.add_argument("--same", nargs=2)
    ap.add_argument("--tag", default="run")
    a = ap.parse_args()
    if a.same:
        A, B = (json.load(open(p)) for p in a.same)
        print("identical" if A == B else "DIFFERENT", {k: A[k] == B[k] for k in A})
        return
    cfg = {kv.split("=", 1)[0]: json.loads(kv.split("=", 1)[1]) for kv in a.cfg}
    hazards, events, doc, times, _ = run_pass(a.run, cfg, a.lidar)
    evs = events.get("events", [])
    counts = {"speech": sum(e.get("type") == "speech" for e in evs), "beeps": sum(e.get("type") == "beeps" for e in evs)}
    print(a.tag, "cameraHeightM(setting)", (hazards.get("settings") or {}).get("cameraHeightM"), counts)
    res = band_tables(a.run, doc, hazards, a.split)
    print_tables(a.tag, res)
    for g in [float(x) for x in a.gains.split(",")] if a.gains else []:
        r = band_tables(a.run, doc, hazards, a.split, g)
        print(f"gain x{g:.3f}: " + " | ".join(
            f"{h}: 0-5 m medAbsRel {r[h]['near']['medAbsRel']} bias {r[h]['near']['biasRel']}; 1-2 m {r[h]['bands'][1]['medAbsRel']} / {r[h]['bands'][1]['biasRel']}"
            for h in ("first", "second")))
    if a.grid:
        gs, fs = a.grid.split(":")
        grid_search(a.run, doc, hazards, a.split, [float(x) for x in gs.split(",")], [float(x) for x in fs.split(",")])
    if a.dump:
        json.dump({"scales": [None if not np.isfinite(v) else v for v in scales_of(hazards, len(times))],
                   "events": events, "frames": hazards.get("frames"), "counts": counts, "bands": res}, open(a.dump, "w"))


if __name__ == "__main__":
    main()
