"""Offline input A/B for the phone footage (v26.5.8 W3): same model, different input preparation, scored against LiDAR.

    python tools/input_ab.py RUN OUT_DIR --range 0:110 [--fps 3] [--variants a,b,...] [--pair-every 2] [--tag A]

Run inside the rnd container, one heavy job at a time (it loads the model on the shared GPU). For every sample time of the range it decodes the
frame exactly as the Lab does (``lab.stages.frames._FrameReader``), prepares the input of each variant (``VARIANTS``), runs the same checkpoint
(forward + bilinear logit upsample + argmax, checked against ``SegmentationModel.predict_class_grid`` by ``--parity``), and turns the class map into the
stored 240x135 grid exactly like ``lab/stages/inference.py``. Scores (``tools/lidar_flat.py`` for the truth, pooled over the range):

* ``cov``     share of LiDAR-flat pixels that carry a ground class (road / sidewalk / curb / crosswalk / markings / covers) -- all flat, and the lane band (2-4.5 m, |lat| < 1.5 m)
* ``void``    share of LiDAR-flat pixels classed void (unlabelled)
* ``conf``    mean top-1 softmax probability on the LiDAR-flat pixels
* ``curb``    curb pixels per frame, and curb fragments (8-connected components) per 100 curb pixels (lower = more continuous)
* ``flick``   share of ground-region pixels (lower 55% of the grid) whose class differs between two frames 1/30 s apart (pure flicker, no ego-motion)
* ``agree``   share of pixels equal to the baseline's class
* ``ms``      model time per frame (prep + forward + upsample + argmax, GPU synchronised)"""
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

GROUND = np.array([2, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 23, 24, 25, 26, 27, 36, 38])
VOID = np.array([44, 45, 46, 47])
GRID_W, GRID_H = 240, 135


def _lb(rgb, w, h, interp):
    """Centred resize of the whole frame to the largest content that fits (w, h), black canvas; returns the canvas and the content box."""
    sh, sw = rgb.shape[:2]
    s = min(w / sw, h / sh)
    rw, rh = max(1, round(sw * s)), max(1, round(sh * s))
    img = cv2.resize(rgb, (rw, rh), interpolation=interp)
    canvas = np.zeros((h, w, 3), np.uint8)
    ox, oy = round((w - rw) / 2), round((h - rh) / 2)
    canvas[oy:oy + rh, ox:ox + rw] = img
    return canvas, (ox, oy, ox + rw, oy + rh)


def _pstretch(rgb, lo=1.0, hi=99.0):
    y = rgb.mean(2)
    a, b = np.percentile(y[::8, ::8], [lo, hi])
    if b - a < 30:
        return rgb
    return np.clip((rgb.astype(np.float32) - a) * (255.0 / (b - a)), 0, 255).astype(np.uint8)


def _clahe(rgb):
    lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB)
    lab[..., 0] = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(lab[..., 0])
    return cv2.cvtColor(lab, cv2.COLOR_LAB2RGB)


def _grayworld(rgb):
    m = rgb.reshape(-1, 3)[::97].mean(0)
    return np.clip(rgb.astype(np.float32) * (m.mean() / m), 0, 255).astype(np.uint8)


def _gamma(rgb, g):
    lut = (np.arange(256) / 255.0) ** g * 255.0
    return lut.astype(np.uint8)[rgb]


A, L = cv2.INTER_AREA, cv2.INTER_LINEAR
# name -> (input w, h, interpolation, pre-processing of the full frame or None)
VARIANTS = {
    "base": (1280, 736, L, None),                       # what the Lab does today (bilinear 3x downscale of the 4K frame)
    "area": (1280, 736, A, None),                       # antialiased downscale
    "s58p": (1280, 736, A, "pad58"),                    # GoPro px/deg: content 740x416 centred on the 1280x736 canvas
    "s58": (736, 416, A, None),                         # GoPro px/deg: 736x416 input (~10.8 px/deg)
    "s75": (960, 544, A, None),                         # 14 px/deg (the 544p profile)
    "hi15": (1920, 1088, A, None),                      # 28 px/deg
    "pstr": (1280, 736, A, "pstretch"),
    "clahe": (1280, 736, A, "clahe"),
    "gw": (1280, 736, A, "grayworld"),
    "gam": (1280, 736, A, "gamma"),                    # gamma 0.8 (lifts shadows)
    "s58_pstr": (736, 416, A, "pstretch"),
    "s58_gw": (736, 416, A, "grayworld"),
    "hi15_gw": (1920, 1088, A, "grayworld"),
    "s58_gam": (736, 416, A, "gamma"),
    "hi15_gam": (1920, 1088, A, "gamma"),
}


def prep(name, rgb):
    w, h, interp, pre = VARIANTS[name]
    if pre == "pstretch":
        rgb = _pstretch(rgb)
    elif pre == "clahe":
        rgb = _clahe(rgb)
    elif pre == "grayworld":
        rgb = _grayworld(rgb)
    elif pre == "gamma":
        rgb = _gamma(rgb, 0.8)
    if pre == "pad58":
        small = cv2.resize(rgb, (736, 414), interpolation=interp)
        canvas = np.zeros((h, w, 3), np.uint8)
        ox, oy = (w - 736) // 2, (h - 414) // 2
        canvas[oy:oy + 414, ox:ox + 736] = small
        return canvas, (ox, oy, ox + 736, oy + 414)
    return _lb(rgb, w, h, interp)


class Net:
    def __init__(self, path):
        import torch
        from engine.infer.segmentation.model import SegmentationModel
        self.torch = torch
        self.sm = SegmentationModel(path, torch.device("cuda"))
        self.net = self.sm.model.model.eval().cuda()

    def run(self, canvas, box):
        """(class grid uint8 (135, 240), top-1 probability (135, 240)) of one prepared input; the grid as the Lab stores it."""
        torch = self.torch
        h, w = canvas.shape[:2]
        x = torch.from_numpy(canvas).cuda().permute(2, 0, 1)[None].float() / 255.0
        with torch.no_grad():
            lg = self.net(x)
            lg = torch.nn.functional.interpolate(lg, size=(h, w), mode="bilinear", align_corners=False)
            p = lg.softmax(1)
            conf, cls = p.max(1)
        x0, y0, x1, y1 = box
        cls = cls[0, y0:y1, x0:x1]
        conf = conf[0, y0:y1, x0:x1]
        ch, cw = cls.shape
        ri = torch.from_numpy((np.arange(GRID_H) * ch / GRID_H).astype(np.int64)).cuda()  # cv2 INTER_NEAREST sampling
        ci = torch.from_numpy((np.arange(GRID_W) * cw / GRID_W).astype(np.int64)).cuda()
        g = cls[ri][:, ci].to(torch.uint8).cpu().numpy()
        c = conf[ri][:, ci].cpu().numpy()
        return g, c


def metrics_frame(g, conf, truth):
    """Per-frame sums for the pooled score: truth = (flat, fwd, lat) at 90x160."""
    flat, fwd, lat = truth
    rr = np.minimum(GRID_H - 1, ((np.arange(90) + .5) * GRID_H / 90).astype(int))
    cc = np.minimum(GRID_W - 1, ((np.arange(160) + .5) * GRID_W / 160).astype(int))
    G, C = g[np.ix_(rr, cc)], conf[np.ix_(rr, cc)]
    lane = flat & (fwd >= 2) & (fwd < 4.5) & (np.abs(lat) < 1.5)
    out = {"n": int(flat.sum()), "cov": int(np.isin(G[flat], GROUND).sum()), "void": int(np.isin(G[flat], VOID).sum()),
           "conf": float(C[flat].sum()), "nl": int(lane.sum()), "covl": int(np.isin(G[lane], GROUND).sum()),
           "voidl": int(np.isin(G[lane], VOID).sum())}
    curb = (g == 2).astype(np.uint8)
    out["curbpx"] = int(curb.sum())
    out["curbfrag"] = int(cv2.connectedComponents(curb, connectivity=8)[0] - 1) if curb.any() else 0
    return out


def main():
    a = sys.argv[1:]
    run_id, out = a[0], Path(a[1])
    out.mkdir(parents=True, exist_ok=True)

    def val(k, d=None):
        return a[a.index(k) + 1] if k in a else d
    t0, t1 = (float(x) for x in val("--range", "0:110").split(":"))
    fps = float(val("--fps", 3))
    pair_every = int(val("--pair-every", 2))
    tag = val("--tag", "A")
    names = (val("--variants") or ",".join(VARIANTS)).split(",")
    from lab import analysis, recordings
    from lab.stages import lidar as L_
    from lab.stages.frames import _FrameReader
    from lidar_flat import flat_ground
    doc = json.loads((analysis.run_dir(run_id) / "run.json").read_text())
    rec = recordings.get_recording(doc["request"]["recording"])
    sens = recordings.sensors_for(rec["id"]) if rec.get("telemetry") else None
    reader = _FrameReader(rec, motion_end=None, frame_times=(sens or {}).get("frame_t"))
    lidar = L_.open_reader(rec)
    net = Net(doc["request"]["model"])
    if "--parity" in a:
        from letterbox import letterbox_with_meta
        got = reader.read(30.0)
        rgb = cv2.cvtColor(got[1], cv2.COLOR_BGR2RGB)
        lb, meta = letterbox_with_meta(rgb, 1280, 736)
        ref = net.sm.predict_class_grid(lb, 1280, 736)
        canvas, box = prep("base", rgb)
        cls = net.run(canvas, box)[0]
        y0, y1, x0, x1 = round(meta.pad_y), round(meta.pad_y + meta.src_h * meta.scale), round(meta.pad_x), round(meta.pad_x + meta.src_w * meta.scale)
        rg = cv2.resize(ref[y0:y1, x0:x1].astype(np.uint8), (GRID_W, GRID_H), interpolation=cv2.INTER_NEAREST)
        print("parity with SegmentationModel.predict_class_grid (stored-grid level): %.5f" % float((rg == cls).mean()))
        return
    times = np.arange(t0, t1, 1.0 / fps)
    acc = {n: {} for n in names}
    ms = {n: [] for n in names}
    flick = {n: [0, 0] for n in names}
    agree = {n: [0, 0] for n in names}
    grids = {n: [] for n in names}
    done = 0
    for si, t in enumerate(times):
        got = reader.read(float(t))
        if got is None:
            break
        ft, bgr = got
        k = lidar.at_video_t(ft) if lidar is not None else None
        truth = None
        if k is not None:
            d, _c, fx, fy, cx, cy = lidar.read(k)
            f, fw, la, _h = flat_ground(d, fx, fy, cx, cy)
            if f.any():
                truth = (f[::2, ::2], fw[::2, ::2], la[::2, ::2])
        rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
        pair = None
        if pair_every and si % pair_every == 0:
            g2 = reader.read(float(ft) + 1.0 / 30.0)
            if g2 is not None and g2[0] > ft:
                pair = cv2.cvtColor(g2[1], cv2.COLOR_BGR2RGB)
        base_g = None
        for n in names:
            tt = time.perf_counter()
            canvas, box = prep(n, rgb)
            g, c = net.run(canvas, box)
            net.torch.cuda.synchronize()
            ms[n].append((time.perf_counter() - tt) * 1000)
            grids[n].append(g)
            if n == names[0]:
                base_g = g
            agree[n][0] += int((g == base_g).sum())
            agree[n][1] += g.size
            if truth is not None:
                for kk, v in metrics_frame(g, c, truth).items():
                    acc[n][kk] = acc[n].get(kk, 0) + v
                acc[n]["frames"] = acc[n].get("frames", 0) + 1
            if pair is not None:
                canvas2, box2 = prep(n, pair)
                g2_, _ = net.run(canvas2, box2)
                lo = int(GRID_H * 0.45)
                flick[n][0] += int((g2_[lo:] != g[lo:]).sum())
                flick[n][1] += g[lo:].size
        done += 1
        if done % 50 == 0:
            print(f"[{tag}] {done}/{len(times)}", flush=True)
    rows = {}
    for n in names:
        s = acc[n]
        rows[n] = {"frames": s.get("frames", 0), "cov": s["cov"] / s["n"], "covLane": s["covl"] / max(1, s["nl"]),
                   "void": s["void"] / s["n"], "voidLane": s["voidl"] / max(1, s["nl"]), "conf": s["conf"] / s["n"],
                   "curbPx": s["curbpx"] / s["frames"], "curbFragPer100": 100.0 * s["curbfrag"] / max(1, s["curbpx"]),
                   "flicker": flick[n][0] / max(1, flick[n][1]), "agreeBase": agree[n][0] / max(1, agree[n][1]),
                   "ms": float(np.median(ms[n]))}
    (out / f"ab_{tag}.json").write_text(json.dumps({"range": [t0, t1], "fps": fps, "rows": rows}, indent=1))
    np.savez_compressed(out / f"grids_{tag}.npz", t=times[: len(grids[names[0]])], **{n: np.stack(v) for n, v in grids.items()})
    print(f"{'variant':10s} {'cov':>6s} {'covLane':>8s} {'void':>6s} {'voidL':>6s} {'conf':>6s} {'curbPx':>7s} {'frag/100':>8s} {'flick':>7s} {'agree':>6s} {'ms':>6s}")
    for n, r in rows.items():
        print(f"{n:10s} {r['cov']:6.3f} {r['covLane']:8.3f} {r['void']:6.3f} {r['voidLane']:6.3f} {r['conf']:6.3f} {r['curbPx']:7.0f} {r['curbFragPer100']:8.2f} {r['flicker']:7.4f} {r['agreeBase']:6.3f} {r['ms']:6.1f}")


if __name__ == "__main__":
    main()
