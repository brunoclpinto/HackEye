"""Frames for the user's spot (v26.5.8 W3): a long unlabelled (void) stretch of LiDAR-flat ground 2-4.5 m ahead in the lane.

    python tools/spot_candidates.py RUN OUT_DIR [--flat flat.npz] [--top 8] [--t a,b,...]

Needs ``flat.npz`` (``python tools/domain_gap.py flat RUN OUT_DIR/flat.npz``). Ranks windows of >= 1.5 s where the share of void classes
(void ground / dynamic / static / unlabeled) among the flat pixels 2-4.5 m ahead and |lateral| < 0.8 m is high, and renders per
candidate time: the frame, the class overlay (Lab palette, void in magenta, LiDAR-flat pixels outlined), the world map of the collision run.
Run inside the rnd container (``docker compose run --rm --entrypoint python rnd tools/spot_candidates.py ...``)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from worldmap_render import palette, snapshot_image  # noqa: E402

VOID = (44, 45, 46, 47)


def scores(grids, flat, fwd, lat, ok):
    rr = np.minimum(grids.shape[1] - 1, ((np.arange(90) + .5) * grids.shape[1] / 90).astype(int))
    cc = np.minimum(grids.shape[2] - 1, ((np.arange(160) + .5) * grids.shape[2] / 160).astype(int))
    s = np.zeros(len(grids))
    for i in np.flatnonzero(ok):
        g = grids[i][np.ix_(rr, cc)]
        m = flat[i] & (fwd[i] >= 2) & (fwd[i] < 4.5) & (np.abs(lat[i]) < 0.8)
        if m.sum() > 30:
            s[i] = np.isin(g[m], VOID).mean()
    return s


def windows(t, s, hi=0.35, lo=0.25, min_n=9):
    ss = np.convolve(s, np.ones(6) / 6, "same")
    out, i = [], 0
    while i < len(s):
        if ss[i] > hi:
            j = i
            while j < len(s) and ss[j] > lo:
                j += 1
            if j - i >= min_n:
                out.append((i, j, float(ss[i:j].mean()), i + int(np.argmax(ss[i:j]))))
            i = j
        else:
            i += 1
    return sorted(out, key=lambda x: -(x[1] - x[0]) * x[2])


def render(run_dir, doc, i, t, flat, out_dir):
    names = doc["classNames"]
    lut = palette(names)[:, ::-1].copy()  # worldmap_render's palette is RGB written as BGR; this one is drawn as RGB -> BGR
    with np.load(run_dir / "grids.npz") as z:
        g = z["grids"][i]
    cd = run_dir / "collisions" / doc["collisions"][-1]
    with np.load(cd / "worldmap.npz") as z:
        wm_cls = z["classes"][i]
        wm_conf = z["conf"][i]
    rec = doc["request"]["recording"]
    cap = cv2.VideoCapture(f"/media/{rec}/{rec}.mov")
    cap.set(cv2.CAP_PROP_POS_MSEC, float(t) * 1000.0)
    ok, frame = cap.read()
    frame = cv2.resize(frame, (1280, 720))
    seg = lut[g]
    seg[g == 45] = (255, 0, 255)
    seg = cv2.resize(seg, (1280, 720), interpolation=cv2.INTER_NEAREST)
    ov = cv2.addWeighted(frame, 0.5, seg, 0.5, 0)
    f = cv2.resize(flat[i].astype(np.uint8), (1280, 720), interpolation=cv2.INTER_NEAREST)
    cnt, _ = cv2.findContours(f, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    cv2.drawContours(ov, cnt, -1, (255, 255, 255), 1)
    snap = snapshot_image(wm_cls, wm_conf, lut)
    ov = cv2.resize(ov, (int(1280 * snap.shape[0] / 720), snap.shape[0]))
    cv2.putText(ov, f"t={t:.2f}s", (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (255, 255, 255), 2)
    cv2.imwrite(str(out_dir / f"frame_{t:06.2f}.jpg"), frame)
    cv2.imwrite(str(out_dir / f"overlay_{t:06.2f}.jpg"), ov)
    cv2.imwrite(str(out_dir / f"map_{t:06.2f}.png"), snap)
    cv2.imwrite(str(out_dir / f"panel_{t:06.2f}.jpg"), np.hstack([ov, snap]))


def main():
    a = sys.argv[1:]
    run_id, out = a[0], Path(a[1])
    out.mkdir(parents=True, exist_ok=True)
    def val(k, d=None):
        return a[a.index(k) + 1] if k in a else d
    from lab import analysis
    rd = analysis.run_dir(run_id)
    doc = json.loads((rd / "run.json").read_text())
    z = np.load(val("--flat", str(out / "flat.npz")))
    flat, fwd, lat, ok, t = z["flat"], z["fwd"].astype(np.float32), z["lat"].astype(np.float32), z["ok"], z["t"]
    grids = np.load(rd / "grids.npz")["grids"]
    if val("--t"):
        sel = [(int(np.argmin(np.abs(t - float(x)))), float(x)) for x in val("--t").split(",")]
    else:
        s = scores(grids, flat, fwd, lat, ok)
        ws = windows(t, s)[: int(val("--top", 8))]
        for i, j, m, pk in ws:
            print(f"window t={t[i]:.1f}-{t[j - 1]:.1f} s  {t[j - 1] - t[i]:.1f} s  void share {m:.2f}  peak {t[pk]:.1f}")
        sel = [(pk, float(t[pk])) for _, _, _, pk in ws]
    for i, tt in sel:
        render(rd, doc, i, float(t[i]), flat, out)
        print("rendered", f"{t[i]:.2f}")


if __name__ == "__main__":
    main()
