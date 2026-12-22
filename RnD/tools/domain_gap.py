"""Domain gap of the phone footage (v26.5.8 W3): flat-ground recall against LiDAR and class statistics against the GoPro fixtures.

    python tools/domain_gap.py flat RUN OUT.npz          # LiDAR-flat masks of every grid frame (half LiDAR resolution)
    python tools/domain_gap.py recall RUN FLAT.npz       # class shares of the LiDAR-flat pixels (all / lane band 2-4 m) + ground recall
    python tools/domain_gap.py gopro                     # class shares and flat-ground-ish shares of the GoPro fixture grids

Run inside the rnd container. ``flat`` reads the recording's ``.lidar.bin`` (``tools/lidar_flat.py``)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

GROUND = (2, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 23, 24, 25, 26, 27, 36, 38)  # surface classes + painted markings + covers
VOID = (44, 45, 46, 47)
LEVEL = {"road": (13, 9, 10, 12, 14, 15), "sidewalk": (16, 11, 17), "curb": (2,), "orange": (2, 7, 8)}


def cmd_flat(run_id, out):
    from lab import analysis, recordings
    from lab.stages import lidar as L
    from lidar_flat import flat_ground
    doc = json.loads((analysis.run_dir(run_id) / "run.json").read_text())
    r = L.open_reader(recordings.get_recording(doc["request"]["recording"]))
    t = np.load(analysis.run_dir(run_id) / "grids.npz")["t"]
    n = len(t)
    F = np.zeros((n, 90, 160), bool)
    FW = np.full((n, 90, 160), np.nan, np.float16)
    LA = FW.copy()
    OK = np.zeros(n, bool)
    for i in range(n):
        k = r.at_video_t(float(t[i]))
        if k is None:
            continue
        d, _c, fx, fy, cx, cy = r.read(k)
        f, fw, la, _h = flat_ground(d, fx, fy, cx, cy)
        if f.any():
            F[i], FW[i], LA[i], OK[i] = f[::2, ::2], fw[::2, ::2], la[::2, ::2], True
    np.savez_compressed(out, flat=F, fwd=FW, lat=LA, ok=OK, t=t)
    print("flat frames", int(OK.sum()), "of", n)


def sample_idx(shape):
    rr = np.minimum(shape[0] - 1, ((np.arange(90) + .5) * shape[0] / 90).astype(int))
    cc = np.minimum(shape[1] - 1, ((np.arange(160) + .5) * shape[1] / 160).astype(int))
    return rr, cc


def cmd_recall(run_id, flat_path):
    from lab import analysis
    rd = analysis.run_dir(run_id)
    names = json.loads((rd / "run.json").read_text())["classNames"]
    g = np.load(rd / "grids.npz")["grids"]
    z = np.load(flat_path)
    F, FW, LA, ok = z["flat"], z["fwd"].astype(np.float32), z["lat"].astype(np.float32), z["ok"]
    rr, cc = sample_idx(g.shape[1:])
    a = np.zeros(48)
    b = np.zeros(48)
    for i in np.flatnonzero(ok):
        G = g[i][np.ix_(rr, cc)]
        a += np.bincount(G[F[i]], minlength=48)
        m = F[i] & (FW[i] >= 2) & (FW[i] < 4) & (np.abs(LA[i]) < 1.5)
        b += np.bincount(G[m], minlength=48)
    for lab, c in (("all flat", a), ("lane 2-4 m", b)):
        print(f"{lab}: {int(c.sum())} px; ground-class recall {c[list(GROUND)].sum() / c.sum():.3f}; void {c[list(VOID)].sum() / c.sum():.3f}")
        for k in np.argsort(-c)[:10]:
            print(f"   {names[k]:24s} {c[k] / c.sum() * 100:5.1f}%")


def cmd_gopro():
    """Class shares in the lower 45% of the frame (the ground band): GoPro fixture grids (4929, Chest-0002 / 0004) vs the phone's run and fixtures."""
    fx = Path(__file__).resolve().parents[1] / "tests" / "fixtures"
    names = json.load(open(fx / "chest0004_review11.json"))["classNames"]
    sets: dict[str, np.ndarray] = {}
    for p in sorted(fx.glob("*.npz")):
        z = np.load(p)
        keys = [k for k in z.files if k.endswith("_grids")]
        if not keys:
            continue
        fam = "iphone" if p.stem.startswith("iphone0014") else "gopro"
        c = sets.setdefault(fam, np.zeros(48))
        for k in keys:
            g = z[k][:, int(135 * 0.55):]
            c += np.bincount(g.ravel().astype(int).clip(0, 47), minlength=48)[:48]
    for fam, c in sets.items():
        print(fam, f"{int(c.sum())} ground-band cells; ground {c[list(GROUND)].sum() / c.sum():.3f} void {c[list(VOID)].sum() / c.sum():.3f}")
    allc = np.zeros(48)
    for fam, c in sets.items():
        allc += c
    print(f"{'class':24s}" + "".join(f"{f:>9s}" for f in sets))
    for k in np.argsort(-allc)[:14]:
        print(f"{names[k]:24s}" + "".join(f"{sets[f][k] / sets[f].sum() * 100:8.1f}%" for f in sets))


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "flat":
        cmd_flat(sys.argv[2], sys.argv[3])
    elif cmd == "recall":
        cmd_recall(sys.argv[2], sys.argv[3])
    elif cmd == "gopro":
        cmd_gopro()
