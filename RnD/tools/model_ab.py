"""Offline model A/B on phone footage (2026-12-08, user: "the issue could be the fine-tuning"): same frames, same input
preparation, different segmentation checkpoints, scored against the LiDAR.

    python tools/model_ab.py RUN OUT_DIR --range 0:110 [--fps 3] [--models m48,x124,student,ade] [--tag A]
                             [--spot 60:66] [--input area]

Every model sees the Lab's phone input (``tools/input_ab.py`` variant ``--input``, default ``area`` = the v26.5.8 setting)
of the frames ``lab.stages.frames._FrameReader`` decodes. Classes are grouped **by name** per model (``groups``), so models
with other taxonomies (124-class Vistas, 150-class ADE20K) are scored on the same footing:

* ``cov`` / ``covLane``  LiDAR-flat pixels that get a walkable-ground class (all, and the 2-4.5 m lane band)
* ``void``  LiDAR-flat pixels classed void / unlabelled (ADE20K has no void class: always 0)
* ``conf``  mean top-1 probability on LiDAR-flat pixels; ``curbFrag`` curb fragments per 100 curb pixels; ``flicker`` as input_ab
* ``spot``  the class mix (top 4, share of LiDAR-flat lane pixels) inside ``--spot`` (the user's review-2 stretch)
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from input_ab import GRID_H, GRID_W, prep  # noqa: E402

MODELS = {
    "m48": "/hackeye-models/Yolo26m-sem-HackEye26.1-48-1280.pt",       # the Lab default (Vistas merged to 48, from ADE20K)
    "x124": "/hackeye-models/Yolo26x-sem-Vistas124-HackEye-1280.pt",    # x, full Vistas 124 classes
    "student": "/hackeye-models/Student-HackEye26.4.2-48-736.pt",       # m48 further trained on the GoPro footage
    "ade": "/base-models/ultralytics/yolo26m-sem-ade20k.pt",            # the pre-training only: no Vistas at all
}
ADE_GROUND = {"road", "sidewalk", "floor", "path", "runway", "dirt track", "earth", "sand", "rug"}


def groups(names: list[str]) -> dict[str, np.ndarray]:
    """Class ids per group from the class names: ground (walkable surfaces + markings on them), void, curb."""
    g, v, c = [], [], []
    for i, n in enumerate(names):
        s = n.lower()
        if s.startswith("void"):
            v.append(i)
        elif "curb" in s and "cut" not in s:
            c.append(i)
            g.append(i)
        elif (s.startswith(("flat", "marking", "continuous", "discrete", "arrow", "hatched", "symbol"))
              or s in {"crosswalk", "parking", "lane-line-dashed", "utility-cover", "object pothole", "object manhole",
                       "object catch-basin", "object water-valve"} or s in ADE_GROUND):
            g.append(i)
    return {"ground": np.array(g, int), "void": np.array(v, int), "curb": np.array(c, int)}


class Net:
    def __init__(self, path: str):
        import torch
        self.torch = torch
        self.student = Path(path).name.startswith("Student-")
        if self.student:
            from engine.infer.student import StudentRunner
            self.r = StudentRunner(path, MODELS["m48"], torch.device("cuda"))
            self.names = self.r.names
        else:
            from ultralytics import YOLO
            y = YOLO(path)
            self.net = y.model.eval().cuda()
            self.names = [str(n) for n in y.names.values()]

    def run(self, canvas, box):
        torch = self.torch
        h, w = canvas.shape[:2]
        with torch.no_grad():
            if self.student:
                lg = self.r.forward(np.ascontiguousarray(canvas))[0].float()
            else:
                x = torch.from_numpy(canvas).cuda().permute(2, 0, 1)[None].float() / 255.0
                lg = self.net(x)
                lg = lg[0] if isinstance(lg, (tuple, list)) else lg
            lg = torch.nn.functional.interpolate(lg, size=(h, w), mode="bilinear", align_corners=False)
            conf, cls = lg.softmax(1).max(1)
        x0, y0, x1, y1 = box
        cls, conf = cls[0, y0:y1, x0:x1], conf[0, y0:y1, x0:x1]
        ch, cw = cls.shape
        ri = torch.from_numpy((np.arange(GRID_H) * ch / GRID_H).astype(np.int64)).cuda()
        ci = torch.from_numpy((np.arange(GRID_W) * cw / GRID_W).astype(np.int64)).cuda()
        return cls[ri][:, ci].to(torch.int32).cpu().numpy(), conf[ri][:, ci].float().cpu().numpy()


def sample(g, conf, truth):
    flat, fwd, lat = truth
    rr = np.minimum(GRID_H - 1, ((np.arange(90) + .5) * GRID_H / 90).astype(int))
    cc = np.minimum(GRID_W - 1, ((np.arange(160) + .5) * GRID_W / 160).astype(int))
    G, C = g[np.ix_(rr, cc)], conf[np.ix_(rr, cc)]
    lane = flat & (fwd >= 2) & (fwd < 4.5) & (np.abs(lat) < 1.5)
    return G, C, flat, lane


def main():
    a = sys.argv[1:]
    run_id, out = a[0], Path(a[1])
    out.mkdir(parents=True, exist_ok=True)

    def val(k, d=None):
        return a[a.index(k) + 1] if k in a else d
    t0, t1 = (float(x) for x in val("--range", "0:110").split(":"))
    s0, s1 = (float(x) for x in val("--spot", "60:66").split(":"))
    fps, tag, inp = float(val("--fps", 3)), val("--tag", "A"), val("--input", "area")
    keys = val("--models", ",".join(MODELS)).split(",")
    from lab import analysis, recordings
    from lab.stages import lidar as L_
    from lab.stages.frames import _FrameReader
    from lidar_flat import flat_ground
    doc = json.loads((analysis.run_dir(run_id) / "run.json").read_text())
    rec = recordings.get_recording(doc["request"]["recording"])
    sens = recordings.sensors_for(rec["id"]) if rec.get("telemetry") else None
    reader = _FrameReader(rec, motion_end=None, frame_times=(sens or {}).get("frame_t"))
    lidar = L_.open_reader(rec)
    nets = {k: Net(MODELS[k]) for k in keys}
    grp = {k: groups(n.names) for k, n in nets.items()}
    acc = {k: dict(n=0, cov=0, void=0, conf=0.0, nl=0, covl=0, voidl=0, curbpx=0, frag=0, fl=0, fn=0, frames=0) for k in keys}
    spot = {k: np.zeros(len(nets[k].names), np.int64) for k in keys}
    ms = {k: [] for k in keys}
    times = np.arange(t0, t1, 1.0 / fps)
    for si, t in enumerate(times):
        got = reader.read(float(t))
        if got is None:
            break
        ft, bgr = got
        k_ = lidar.at_video_t(ft) if lidar is not None else None
        truth = None
        if k_ is not None:
            d, _c, fx, fy, cx, cy = lidar.read(k_)
            f, fw, la, _h = flat_ground(d, fx, fy, cx, cy)
            if f.any():
                truth = (f[::2, ::2], fw[::2, ::2], la[::2, ::2])
        canvas, box = prep(inp, cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB))
        pair = None
        if si % 2 == 0:
            g2 = reader.read(float(ft) + 1.0 / 30.0)
            if g2 is not None and g2[0] > ft:
                pair = prep(inp, cv2.cvtColor(g2[1], cv2.COLOR_BGR2RGB))
        for k in keys:
            tt = time.perf_counter()
            g, c = nets[k].run(canvas, box)
            ms[k].append((time.perf_counter() - tt) * 1000)
            s, G_ = acc[k], grp[k]
            curb = np.isin(g, G_["curb"]).astype(np.uint8)
            s["curbpx"] += int(curb.sum())
            s["frag"] += int(cv2.connectedComponents(curb, connectivity=8)[0] - 1) if curb.any() else 0
            if pair is not None:
                gp, _ = nets[k].run(*pair)
                lo = int(GRID_H * 0.45)
                s["fl"] += int((gp[lo:] != g[lo:]).sum())
                s["fn"] += g[lo:].size
            if truth is None:
                continue
            G, C, flat, lane = sample(g, c, truth)
            s["frames"] += 1
            s["n"] += int(flat.sum())
            s["cov"] += int(np.isin(G[flat], G_["ground"]).sum())
            s["void"] += int(np.isin(G[flat], G_["void"]).sum())
            s["conf"] += float(C[flat].sum())
            s["nl"] += int(lane.sum())
            s["covl"] += int(np.isin(G[lane], G_["ground"]).sum())
            s["voidl"] += int(np.isin(G[lane], G_["void"]).sum())
            if s0 <= ft < s1:
                spot[k] += np.bincount(G[lane], minlength=len(spot[k]))[: len(spot[k])]
        if (si + 1) % 50 == 0:
            print(f"[{tag}] {si + 1}/{len(times)}", flush=True)
    rows = {}
    for k in keys:
        s = acc[k]
        sp = spot[k]
        top = [(nets[k].names[i], round(float(sp[i] / max(1, sp.sum())), 3)) for i in np.argsort(-sp)[:4] if sp[i]]
        rows[k] = {"model": MODELS[k], "frames": s["frames"], "cov": s["cov"] / max(1, s["n"]), "covLane": s["covl"] / max(1, s["nl"]),
                   "void": s["void"] / max(1, s["n"]), "voidLane": s["voidl"] / max(1, s["nl"]), "conf": s["conf"] / max(1, s["n"]),
                   "curbFragPer100": 100.0 * s["frag"] / max(1, s["curbpx"]), "flicker": s["fl"] / max(1, s["fn"]),
                   "ms": float(np.median(ms[k])), "spot": top}
    (out / f"model_ab_{tag}.json").write_text(json.dumps({"run": run_id, "range": [t0, t1], "spot": [s0, s1], "input": inp, "rows": rows}, indent=1))
    print(f"{'model':8s} {'cov':>6s} {'covL':>6s} {'void':>6s} {'voidL':>6s} {'conf':>5s} {'frag':>5s} {'flick':>6s} {'ms':>5s}  spot")
    for k, r in rows.items():
        print(f"{k:8s} {r['cov']:6.3f} {r['covLane']:6.3f} {r['void']:6.3f} {r['voidLane']:6.3f} {r['conf']:5.3f} {r['curbFragPer100']:5.2f} {r['flicker']:6.3f} {r['ms']:5.1f}  {r['spot']}")


if __name__ == "__main__":
    main()
