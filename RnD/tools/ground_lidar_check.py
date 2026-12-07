"""Ground geometry vs LiDAR (v26.5.7): where does the map / the items put the ground, compared with the LiDAR-scaled depth?

    python tools/ground_lidar_check.py RUN [--collision cN | --set key=value ...] [--t a,b,...] [--json out.json] [--stride 2] [--rays t1,t2,...] [--no-map | --no-pixels]

Run it in the Lab container (``docker exec rnd-lab-1 sh -c "cd /rnd && python tools/ground_lidar_check.py e7680c2e2761 --collision c1"``).
``--collision cN`` reads a stored collision run; ``--set k=v ...`` (dotted collision overrides; ``--wm k=v ...`` after it for worldmap ones; ``--keep DIR`` keeps the pass's hazards / events / worldmap,
``--reuse DIR`` re-runs only the world-map pass on a kept one) re-runs the collision and
world-map passes offline into a scratch directory (``tools/offline_pass.py``: nothing is written into the Lab). ``--t a,b`` limits the pixel check
to those video times (+-1 s each).

Truth per frame (needs the recording's LiDAR run: ``ego.depthScale`` and ``ego.lidarPitchDeg``): the depth of the surface-class pixels of the
depth grid, the map's own depth (the LiDAR near fusion, ``lab.stages.worldmap.mobile_depth_fn``) x the frame's ``depthScale`` = z (m along the
optical axis); its forward distance in the level frame is ``z (cos phi - yn sin phi)`` with ``phi`` the frame's LiDAR ground-plane pitch (an
independent measurement of the tilt) and its camera-axis lateral ``xn z``. Prediction: ``Observer.ground_xy`` (the ground geometry the map's
surfaces and the items use) at the same pixel, with the frame's stored horizon and the camera height of the run.

Output: per range band of the truth forward distance (1-2, 2-3, 3-5, 5-8, 8-12, 12-20 m) the median signed relative error of the predicted
forward distance (``pred / truth - 1``) and the p90 of its magnitude, overall, by image third (left / centre / right columns) and by wobble
(frames whose |dpitch/dt| is below / above the median), the lateral error (m) by third, and the pitch check (IMU pitch - LiDAR plane pitch).
Map check: the share of rays that meet a wall-face cell and continue to surface cells past it (``worldmap_metrics.ray_scan`` ``through``), at
``--rays`` (default 14.67, 25, 68, 76 s) and pooled over the run (every 30th frame)."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import offline_pass  # noqa: E402,F401  (path setup: src/ and the RnD root)

BANDS = ((1, 2), (2, 3), (3, 5), (5, 8), (8, 12), (12, 20))
KEYS = ("overall", "left", "centre", "right", "lowWobble", "highWobble")


def parse_set(items: list[str]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for it in items:
        k, v = it.split("=", 1)
        try:
            out[k] = json.loads(v)
        except ValueError:
            out[k] = v
    return out


def collect(run_id: str, hazards: dict[str, Any], stride: int, times_sel: list[tuple[float, float]] | None, seed: int = 0) -> dict[str, np.ndarray]:
    """Pixel samples: columns fwd_pred, lat_pred, fwd_true, lat_true, col third (0-2), frame wobble (deg/s), frame index."""
    import worldmap
    from engine.worldmap.observer import Observer
    from lab import analysis
    from lab.stages import worldmap as stage_worldmap
    from lab.store import runs

    rd = analysis.run_dir(run_id)
    doc = runs.get_run(run_id)
    names = doc["classNames"]
    with np.load(rd / "grids.npz") as z:
        grids, times = z["grids"], z["t"]
    with np.load(rd / "depth.npz") as z:
        depth = z["depth"]
    cfg = worldmap.load_config()
    kinds = worldmap.class_kinds(cfg, names)
    gh, gw = grids.shape[1:]
    dh, dw = depth.shape[1:]
    ob = Observer(cfg, hazards["settings"], kinds, gh, gw, None, list(names))
    cam = ob.cam
    fn = stage_worldmap.mobile_depth_fn(doc, hazards, times, (dh, dw))
    frames = hazards["frames"]
    pitch = np.array([(f.get("ego") or {}).get("pitchDeg", np.nan) for f in frames], float)
    rate = np.abs(np.gradient(pitch, times))
    rng = np.random.default_rng(seed)
    rows_c = (np.arange(dh) + 0.5) * gh / dh
    cols_c = (np.arange(dw) + 0.5) * gw / dw
    rr, cc = np.meshgrid(rows_c, cols_c, indexing="ij")
    cls = np.zeros((dh, dw), np.int64)
    out: dict[str, list] = {k: [] for k in ("fp", "lp", "ft", "lt", "third", "rate", "i", "dp")}
    for i in range(0, len(frames), stride):
        fr = frames[i]
        ego = fr.get("ego") or {}
        ds, lp_ = ego.get("depthScale"), ego.get("lidarPitchDeg")
        if not ds or lp_ is None or not np.isfinite(rate[i]):
            continue
        if times_sel is not None and not any(a <= times[i] <= b for a, b in times_sel):
            continue
        d = np.asarray(depth[i])
        if fn is not None:
            d = fn(i, d)
        cls = grids[i][np.minimum(gh - 1, rr.astype(int)), np.minimum(gw - 1, cc.astype(int))]
        ok = (kinds[cls] == worldmap.KIND_SURFACE) & np.isfinite(d) & (d > 0)
        idx = np.flatnonzero(ok.ravel())
        if idx.size > 400:
            idx = rng.choice(idx, 400, replace=False)
        if not idx.size:
            continue
        r, c = rr.ravel()[idx], cc.ravel()[idx]
        z = d.ravel()[idx].astype(np.float64) * float(ds)
        phi = -np.radians(float(lp_))  # LiDAR pitch + = looking up -> phi + = looking down
        yn, xn = (r - cam.cy) / cam.fy, (c - cam.cx) / cam.fx
        ft = z * (np.cos(phi) - yn * np.sin(phi))
        lt = xn * z
        cam_h = ob.frame_cam_h({"ego": ego}) if hasattr(ob, "frame_cam_h") else ob.cam_h * ob.ground_scale({})
        ob.geo.roll = np.radians(float(ego.get("rollCorrectDeg") or 0.0))
        fp, lp = ob.ground_xy(r, c, float(fr["horizonY"]), cam_h)
        out["fp"].append(fp); out["lp"].append(lp); out["ft"].append(ft); out["lt"].append(lt)
        out["third"].append(np.minimum(2, (c / gw * 3).astype(int)))
        out["rate"].append(np.full(idx.size, rate[i])); out["i"].append(np.full(idx.size, i))
        out["dp"].append(np.full(idx.size, float(ego.get("pitchDeg", np.nan)) - float(lp_)))
    return {k: (np.concatenate(v) if v else np.zeros(0)) for k, v in out.items()}


def stats(x: dict[str, np.ndarray]) -> dict[str, Any]:
    ft, fp = x["ft"], x["fp"]
    good = np.isfinite(fp) & (ft > 0)
    med_rate = float(np.median(x["rate"])) if x["rate"].size else 0.0
    sets = {
        "overall": good,
        "left": good & (x["third"] == 0),
        "centre": good & (x["third"] == 1),
        "right": good & (x["third"] == 2),
        "lowWobble": good & (x["rate"] <= med_rate),
        "highWobble": good & (x["rate"] > med_rate),
    }
    res: dict[str, Any] = {"wobbleMedianDegS": round(med_rate, 2), "samples": int(good.sum()), "bands": {}}
    for key, m in sets.items():
        res["bands"][key] = {}
        for lo, hi in BANDS:
            b = m & (ft >= lo) & (ft < hi)
            if b.sum() < 30:
                res["bands"][key][f"{lo}-{hi}"] = None
                continue
            rel = fp[b] / ft[b] - 1.0
            lat = np.abs(x["lp"][b] - x["lt"][b])
            res["bands"][key][f"{lo}-{hi}"] = {"n": int(b.sum()), "medianRel": round(float(np.median(rel)), 3),
                                               "p90Abs": round(float(np.percentile(np.abs(rel), 90)), 3), "latMedianAbsM": round(float(np.median(lat)), 3)}
    mid = good & (ft >= 2) & (ft < 8)
    res["mid2to8"] = {k: (round(float(np.median(fp[m & mid] / ft[m & mid] - 1.0)), 3) if (m & mid).sum() >= 30 else None) for k, m in sets.items()}
    dp = x["dp"][np.isfinite(x["dp"])]
    res["pitchImuMinusLidarDeg"] = {"median": round(float(np.median(dp)), 2), "p95Abs": round(float(np.percentile(np.abs(dp), 95)), 2)} if dp.size else None
    return res


def render(name: str, res: dict[str, Any]) -> str:
    lines = [f"{name}: {res['samples']} ground samples, wobble median {res['wobbleMedianDegS']} deg/s; pitch IMU-LiDAR {res['pitchImuMinusLidarDeg']}",
             "median relative error of the forward distance (pred / truth - 1), p90 of |error| in brackets",
             f"{'band m':>8}" + "".join(f"{k:>16}" for k in KEYS)]
    for lo, hi in BANDS:
        row = f"{f'{lo}-{hi}':>8}"
        for k in KEYS:
            v = res["bands"][k][f"{lo}-{hi}"]
            row += f"{'-':>16}" if v is None else f"{v['medianRel'] * 100:>+8.0f}% ({v['p90Abs'] * 100:>3.0f}%)"
        lines.append(row)
    lines.append(f"{'2-8 m':>8}" + "".join(f"{(res['mid2to8'][k] or 0) * 100:>+15.0f}%" for k in KEYS))
    lines.append("lateral |error| m by third (2-8 m bands pooled not shown): " + ", ".join(
        f"{k}: " + "/".join('-' if res['bands'][k][f'{lo}-{hi}'] is None else f"{res['bands'][k][f'{lo}-{hi}']['latMedianAbsM']:.2f}" for lo, hi in BANDS[1:4]) for k in ("left", "centre", "right")))
    return "\n".join(lines)


def ray_check(npz: Any, names: list[str], t_list: list[float], pool_every: int = 30) -> dict[str, Any]:
    import worldmap
    from worldmap_metrics import ray_scan

    cfg = worldmap.load_config()
    kinds = worldmap.class_kinds(cfg, names)
    face_lut = np.zeros(256, dtype=bool)
    for cid, n_ in enumerate(names):
        if n_ in cfg.get("faceClasses", ()):
            face_lut[cid] = True
    size, oc, orow = cfg["snapshot"]["size"], cfg["snapshot"]["originCol"], cfg["snapshot"]["originRow"]
    times, classes = npz["t"], npz["classes"]
    res: dict[str, Any] = {"at": {}}
    if "agree" in npz.files:  # the map's own agreement of the frame's surfaces with the fused map (the v26.5.4 self-check)
        res["agreement"] = round(float(np.nanmean(npz["agree"])), 4)
    for tt in t_list:
        i = int(np.argmin(np.abs(times - tt)))
        r = ray_scan(classes[i], face_lut, kinds, size, oc, orow)
        res["at"][f"{tt:g}"] = {**r, "share": round(r["through"] / r["rays"], 3) if r["rays"] else None}
    hit = thru = 0
    for i in range(0, len(times), pool_every):
        r = ray_scan(classes[i], face_lut, kinds, size, oc, orow, step_deg=2.0)
        hit += r["rays"]; thru += r["through"]
    res["pooled"] = {"frames": len(range(0, len(times), pool_every)), "faceRays": hit, "through": thru, "share": round(thru / hit, 4) if hit else None}
    return res


def main() -> None:
    argv = sys.argv[1:]
    if not argv:
        print(__doc__)
        return
    run_id = argv[0]

    def val(flag: str) -> str | None:
        return argv[argv.index(flag) + 1] if flag in argv else None

    sets: list[str] = []
    wms: list[str] = []
    mode = None
    for a_ in argv[1:]:
        if a_.startswith("--"):
            mode = sets if a_ == "--set" else wms if a_ == "--wm" else None
        elif mode is not None and "=" in a_:
            mode.append(a_)
    stride = int(val("--stride") or 2)
    t_sel = [(float(x) - 1.0, float(x) + 1.0) for x in val("--t").split(",")] if val("--t") else None
    rays_t = [float(x) for x in (val("--rays") or "14.67,25,68,76").split(",")]
    from lab.store import runs

    doc = runs.get_run(run_id)
    if sets or wms or val("--reuse"):
        ov = {"collision": parse_set(sets), "worldmap": parse_set(wms)}
        with offline_pass.scratch(run_id, ov, worldmap="--no-map" not in argv, label="ground_lidar_check", reuse=val("--reuse"), keep=val("--keep")) as p:
            name = "offline " + " ".join(sets + ["wm:" + w for w in wms])
            res = {} if "--no-pixels" in argv else stats(collect(run_id, p.hazards, stride, t_sel))
            if "--no-map" not in argv:
                with np.load(p.dir / "worldmap.npz") as z:
                    res["rays"] = ray_check(z, doc["classNames"], rays_t)
    else:
        from lab import collisions

        cid = val("--collision") or (doc.get("collisions") or ["c1"])[-1]
        cdir = collisions.collision_dir(run_id, cid)
        name = f"stored {cid}"
        hazards = json.loads((cdir / "hazards.json").read_text())
        res = stats(collect(run_id, hazards, stride, t_sel))
        if (cdir / "worldmap.npz").exists() and "--no-map" not in argv:
            with np.load(cdir / "worldmap.npz") as z:
                res["rays"] = ray_check(z, doc["classNames"], rays_t)
    print(render(name, res) if "samples" in res else name)
    if "rays" in res:
        print("through-face rays (share of the rays that meet a face and continue to surface cells): " + ", ".join(
            f"{k} s: {v['through']}/{v['rays']}" for k, v in res["rays"]["at"].items()) + f"; pooled {res['rays']['pooled']['through']}/{res['rays']['pooled']['faceRays']} = {res['rays']['pooled']['share']}; map agreement {res['rays'].get('agreement')}")
    if val("--json"):
        Path(str(val("--json"))).write_text(json.dumps({"name": name, **res}, indent=1))


if __name__ == "__main__":
    main()
