"""Surfaces behind wall faces (v26.5.8, O47): classify the through-rays of a world-map pass and measure the share.

    python tools/worldmap_through.py RUN [--collision c1] [--wm key=value ...] [--t 14.67,25,68,76] [--every 30] [--t1 SEC] [--json out.json]
                                         [--render DIR]

Builds the map in memory from the run's stored files (no write into the Lab; the LiDAR near fusion of a mobile rig, as the pass has it), under
``--wm`` worldmap overrides, and for the sampled frames (``--t`` times at the 0.5 deg ray step; every ``--every``-th frame at 2 deg, as
``ground_lidar_check``) scans the snapshot's rays from the user: a *through* ray meets a face cell (``faceClasses``) and continues to surface
cells within 30 cells past the face run (``worldmap_metrics.ray_scan``). Each through ray is classed by its first surface cell past the face:

  seen      the frame itself sees that cell as ground (``Observer.seen`` + a surface observation): a road really seen past the wall's end / over a
            low wall (or a mislabelled ground pixel); stays by design
  hidden    not seen, behind an occluder (``Observer.ray_hidden``): the votes ``surfaceHiddenFactor`` leaves
  open      not seen and not behind an occluder: stored votes of earlier frames / poses, behind a face that the current frame does not hide
            (a non-occluder face class such as a fence / barrier wall, or a face that is only in the map)
and the face by its current-frame evidence: ``faceNow`` (the frame's own observation holds a face cell on that ray) or ``faceOld`` (the face is
only the map's memory), and by the face class. ``--render DIR`` saves the snapshot of the ``--t`` frames with the through cells marked (PNG).
Prints the shares, the pooled through share and the map's self-agreement (``agree`` mean)."""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import offline_pass  # noqa: E402,F401  (path setup: src/ and the RnD root)


def parse_set(items: list[str]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for it in items:
        k, v = it.split("=", 1)
        try:
            out[k] = json.loads(v)
        except ValueError:
            out[k] = v
    return out


def ray_cells(a: float, size: int, oc: int, orow: int) -> list[tuple[int, int]]:
    seq: list[tuple[int, int]] = []
    for k in range(1, 300):
        ri, ci = int(orow - k * 0.5 * math.cos(a)), int(oc + k * 0.5 * math.sin(a))
        if ri < 0 or ci < 0 or ci >= size or ri >= size:
            break
        if seq and seq[-1] == (ri, ci):
            continue
        seq.append((ri, ci))
    return seq


class Ages:
    """Last write time of a surface / a face vote per world cell (absolute cell index), recorded by patching ``Fusion.update`` /
    ``_add_confronted`` (``--ages``; the first ~200 s of a walk fit the 6000-cell square)."""

    N = 6000

    def __init__(self, fusion_cls: Any, surf_names: set[str], face_names: set[str]) -> None:
        self.surf = np.full((self.N, self.N), -1e9, dtype=np.float32)
        self.face = np.full((self.N, self.N), -1e9, dtype=np.float32)
        self.t = 0.0
        self.cls = fusion_cls
        me = self
        orig_add, orig_upd = fusion_cls._add_confronted, fusion_cls.update

        def add(fs: Any, ks: Any, ia: Any, ja: Any, a: Any, scale: float) -> None:
            ox, oy = int(round(fs.x0 / fs.cell)) + me.N // 2, int(round(fs.y0 / fs.cell)) + me.N // 2
            sl = np.isin(ks, [k for k in range(len(fs.classes)) if fs.is_surface[k]])
            fl = np.isin(ks, [k for k in range(len(fs.classes)) if int(fs.classes[k]) in me.face_ids])
            me.surf[ia[sl] + oy, ja[sl] + ox] = me.t
            me.face[ia[fl] + oy, ja[fl] + ox] = me.t
            orig_add(fs, ks, ia, ja, a, scale)

        def upd(fs: Any, t: float, *args: Any, **kw: Any) -> None:
            me.t = float(t)
            orig_upd(fs, t, *args, **kw)

        self.face_ids: set[int] = set()
        fusion_cls._add_confronted, fusion_cls.update = add, upd
        del surf_names, face_names

    def at(self, wm: Any, r: int, c: int) -> tuple[float, float]:
        ob, f = wm.observer, wm.fusion
        iy, ix = f._ego_to_world_idx(np.array([ob.fwd[r, c]]), np.array([ob.right[r, c]]), wm.last_pose)
        ox, oy = int(round(f.x0 / f.cell)) + self.N // 2, int(round(f.y0 / f.cell)) + self.N // 2
        return float(self.surf[iy[0] + oy, ix[0] + ox]), float(self.face[iy[0] + oy, ix[0] + ox])


def classify(classes: np.ndarray, obs: np.ndarray, wm: Any, face_lut: np.ndarray, kind: np.ndarray, names: list[str], step_deg: float,
             half_deg: float = 80.0, ages: Ages | None = None, t: float = 0.0, fov_deg: float = 68.3) -> tuple[int, int, dict[str, int], list[tuple[int, int]]]:
    """(rays meeting a face, through rays, class counts, first through cells)."""
    import worldmap

    ob = wm.observer
    size, oc, orow = ob.size, ob.oc, ob.orow
    seen = ob.seen
    hid = ob.ray_hidden if ob.ray_hidden is not None else np.zeros_like(seen)
    hit = thru = 0
    cnt: dict[str, int] = {}
    cells: list[tuple[int, int]] = []

    def bump(k: str) -> None:
        cnt[k] = cnt.get(k, 0) + 1

    for a in np.radians(np.arange(-half_deg, half_deg + 1e-9, step_deg)):
        seq = ray_cells(float(a), size, oc, orow)
        vals = [int(classes[r, c]) for r, c in seq]
        first = next((j for j, v in enumerate(vals) if v != worldmap.UNKNOWN and face_lut[v]), None)
        if first is None:
            continue
        hit += 1
        j = first
        while j < len(vals) and vals[j] != worldmap.UNKNOWN and face_lut[vals[j]]:
            j += 1
        tgt = next((q for q in range(j, min(len(vals), j + 30)) if vals[q] != worldmap.UNKNOWN and kind[vals[q]] == worldmap.KIND_SURFACE), None)
        if tgt is None:
            continue
        thru += 1
        r, c = seq[tgt]
        fr, fc = seq[first]
        # the frame's own face on this ray: any face observation within 2 cells of the map's face run
        face_now = False
        for q in range(max(0, first - 2), min(len(seq), j + 2)):
            if face_lut[int(obs[seq[q][0], seq[q][1]])] and int(obs[seq[q][0], seq[q][1]]) != worldmap.UNKNOWN:
                face_now = True
                break
        how = "seen" if (seen[r, c] and kind[int(obs[r, c])] == worldmap.KIND_SURFACE and int(obs[r, c]) != worldmap.UNKNOWN) else (
            "hidden" if hid[r, c] else "open")
        bump(how)
        gcells = tgt - j
        bump("gap:" + ("<=0.1 m" if gcells <= 1 else "<=0.3 m" if gcells <= 3 else "<=0.5 m" if gcells <= 5 else "<=1 m" if gcells <= 10 else "<=2 m" if gcells <= 20 else "<=3 m"))
        bump(("inFov" if abs(math.degrees(float(a))) <= fov_deg / 2 else "outFov") + "/" + how)
        if ages is not None and how == "open":
            ts, tf = ages.at(wm, r, c)
            _, tface = ages.at(wm, fr, fc)
            bump("surfAge:" + ("<0.5s" if t - ts < 0.5 else "<2s" if t - ts < 2 else "<10s" if t - ts < 10 else ">=10s"))
            bump("faceAge:" + ("<0.5s" if t - tface < 0.5 else "<2s" if t - tface < 2 else "<10s" if t - tface < 10 else ">=10s"))
            bump("surfFirst" if ts < tface else "faceFirst")
        bump(("faceNow" if face_now else "faceOld") + "/" + how)
        bump("face:" + names[vals[first]] + "/" + how)
        cells.append((r, c))
    return hit, thru, cnt, cells


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("run_id")
    ap.add_argument("--collision", default=None)
    ap.add_argument("--wm", nargs="*", default=[])
    ap.add_argument("--t", default="14.67,25,68,76")
    ap.add_argument("--every", type=int, default=30)
    ap.add_argument("--t1", type=float, default=1e9)
    ap.add_argument("--json", default=None)
    ap.add_argument("--render", default=None)
    ap.add_argument("--ages", action="store_true")
    a = ap.parse_args()

    import collision
    import worldmap
    from lab import collisions
    from lab.stages import worldmap as stage_worldmap
    from lab.store import runs

    doc = runs.get_run(a.run_id)
    rd = runs.run_dir(a.run_id)
    cid = collisions.resolve(doc, a.collision)
    hazards = json.loads((collisions.collision_dir(a.run_id, cid) / "hazards.json").read_text())
    with np.load(rd / "grids.npz") as z:
        grids, times = z["grids"], z["t"]
    depth = None
    if (rd / "depth.npz").exists():
        with np.load(rd / "depth.npz") as z:
            depth = {"t": z["t"], "depth": z["depth"]}
    names = doc["classNames"]
    cfg = {**worldmap.load_config(), **parse_set(a.wm)}
    extra: dict[str, Any] = {}
    if depth is not None:
        fn = stage_worldmap.mobile_depth_fn(doc, hazards, times, depth["depth"].shape[-2:])
        if fn is not None:
            extra["dmap_fn"] = fn
    n = int(np.searchsorted(times, a.t1)) if a.t1 < 1e8 else len(times)
    kinds = worldmap.class_kinds(cfg, names)
    face_lut = np.zeros(256, dtype=bool)
    for cid_, n_ in enumerate(names):
        if n_ in cfg.get("faceClasses", ()):
            face_lut[cid_] = True
    fov = float(hazards["settings"].get("hfovDeg", 68.3))
    t_list = [float(x) for x in a.t.split(",")] if a.t else []
    t_idx = {int(np.argmin(np.abs(times - tt))): tt for tt in t_list}
    out: dict[str, Any] = {"at": {}, "pooled": {}}
    pooled: dict[str, int] = {}
    ph = pt = 0
    renders: dict[int, tuple[np.ndarray, np.ndarray, list[tuple[int, int]]]] = {}

    ages_box: list[Ages] = []
    if a.ages:
        from engine.worldmap.fusion import Fusion

        ag0 = Ages(Fusion, set(), set())
        ag0.face_ids = {i_ for i_ in range(256) if face_lut[i_]}
        ages_box.append(ag0)

    def hook(i: int, wm: Any, obs: Any, cls: Any) -> None:
        nonlocal ph, pt
        ag = ages_box[0] if ages_box else None
        if i in t_idx:
            h, t_, c_, cells = classify(cls, obs, wm, face_lut, kinds, names, 0.5, ages=ag, t=float(times[i]), fov_deg=fov)
            out["at"][f"{t_idx[i]:g}"] = {"rays": h, "through": t_, "share": round(t_ / h, 3) if h else None, **c_}
            if a.render:
                renders[i] = (cls.copy(), np.asarray(obs).copy(), cells)
        if i % a.every == 0:
            h, t_, c_, _ = classify(cls, obs, wm, face_lut, kinds, names, 2.0, ages=ag, t=float(times[i]), fov_deg=fov)
            ph += h
            pt += t_
            for k, v in c_.items():
                pooled[k] = pooled.get(k, 0) + v

    grids_s, times_s = grids[:n], times[:n]
    hz = {**hazards, "frames": hazards["frames"][:n]}
    res = worldmap.build(grids_s, times_s, names, hz, collision.load_config(), cfg, depth, hook=hook, **extra)
    out["pooled"] = {"faceRays": ph, "through": pt, "share": round(pt / ph, 4) if ph else None, **pooled}
    out["agreement"] = round(float(np.nanmean(res["agree"])), 4)
    out["agreePrior"] = round(float(np.nanmean(res["agreePrior"])), 4)
    out["msMean"] = round(float(res["ms"].mean()), 2)
    print(json.dumps(out, indent=1))
    if a.json:
        Path(a.json).write_text(json.dumps(out, indent=1))
    if a.render and renders:
        Path(a.render).mkdir(parents=True, exist_ok=True)
        import cv2

        lut = np.zeros((256, 3), np.uint8)
        for i_, n_ in enumerate(names):
            if face_lut[i_]:
                lut[i_] = (200, 40, 40)
            elif kinds[i_] == worldmap.KIND_SURFACE:
                lut[i_] = {"flat road": (110, 110, 120), "crosswalk": (235, 235, 235), "flat sidewalk": (90, 170, 90), "curb": (60, 100, 60)}.get(
                    n_, (120, 150, 170))
            else:
                lut[i_] = (230, 150, 40)
        lut[worldmap.UNKNOWN] = (0, 0, 0)
        for i, (cls, ob_, cells) in renders.items():
            panels = []
            for m in (cls, ob_):
                img = lut[m].copy()
                if m is cls:
                    for r, c in cells:
                        img[r, c] = (255, 255, 0)
                img = cv2.resize(img, None, fx=4, fy=4, interpolation=cv2.INTER_NEAREST)
                x0, y0 = int((100 + 0.5) * 4), int((200 + 0.5) * 4)
                for sgn in (-1, 1):
                    cv2.line(img, (x0, y0), (int(x0 + sgn * 800 * math.tan(math.radians(fov / 2))), y0 - 800), (255, 255, 255), 1)
                for mm in range(5, 20, 5):
                    cv2.line(img, (0, int((200 - mm * 10) * 4)), (800, int((200 - mm * 10) * 4)), (80, 80, 80), 1)
                panels.append(img)
            cv2.imwrite(str(Path(a.render) / f"through_{t_idx[i]:g}.png"), np.concatenate(panels, axis=1)[:, :, ::-1])

if __name__ == "__main__":
    main()
