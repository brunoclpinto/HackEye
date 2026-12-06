"""Score a library reference against the recording's own sensors (v26.5.2): LiDAR depth bands and the GPS path.

    docker exec rnd-lab-1 python /rnd/tools/reference_check.py Chest-left-iphone-0014 [--out file.json]

Reads ``<library>/<rec>/reference/{reference.json, track.npz, depth.npz}`` (``HACKEYE_REFERENCE_DIR``), CPU only.

* LiDAR: the reference ray range of every keyframe becomes planar z (view rays ``((u - cx) / f, (v - cy) / f)``) and is
  compared with the LiDAR depth frame nearest in video time (``at_video_t``, 70 ms) looked up through the rectify map
  of the reference (the LiDAR image spans the video's field of view). Bands 0-1, 1-2, 2-3, 3-5, 5-8 m of the LiDAR
  value: ``medAbsRel`` and ``biasRel`` (signed median of (ref - lidar) / lidar), ``biasM``.
* GPS: the good fixes (fix >= 2, dop <= 2) in the reference's time span are projected to a local plane; the reference path is aligned to
  them by a rigid fit (rotation + translation, no scale) over the common keyframes. Reports path lengths and their
  ratio, the rms / p95 residual after the alignment, and the same over 60 s segments (each re-aligned), the shape check.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine import reference as ref  # noqa: E402
from lab import collisions  # noqa: E402
from lab import recordings  # noqa: E402
from lab.stages import lidar as lidar_stage  # noqa: E402
from lab.stages import reference as stage  # noqa: E402

BANDS = lidar_stage.BANDS
MAX_DOP = 2.0  # GPS warm-up fixes (dop 3-4.4 in the first minute of 0014) wander by tens of metres: not a path


def lidar_check(rec: dict[str, Any], doc: dict[str, Any], rdir: Path) -> dict[str, Any] | None:
    reader = lidar_stage.open_reader(rec)
    if reader is None:
        return None
    s = doc["settings"]
    src_w, src_h, hfov = int(s["srcW"]), int(s["srcH"]), float(s["hfovDeg"])
    lens = collisions.lens_of({"lens": s["lens"]}) if s.get("lens") else None
    with np.load(rdir / "depth.npz") as z:
        t, rng = np.asarray(z["t"], np.float64), z["range"]
        wg = ref.RectGeom(
            int(z["outW"]), int(z["outH"]), float(z["f"]), float(z["cx"]), float(z["cy"]), float(z["rectLongFovDeg"])
        )
    mx, my = ref.rectify_map_geom(src_w, src_h, hfov, wg, clamp=False, lens=lens)
    inside = (mx >= 0) & (mx <= src_w - 1) & (my >= 0) & (my <= src_h - 1)
    u = (np.arange(wg.out_w) - wg.cx) / wg.f
    v = (np.arange(wg.out_h) - wg.cy) / wg.f
    secant = np.sqrt(1.0 + u[None, :] ** 2 + v[:, None] ** 2)
    pa: list[list[np.ndarray[Any, Any]]] = [[] for _ in BANDS]
    pb: list[list[np.ndarray[Any, Any]]] = [[] for _ in BANDS]
    nl = [0] * len(BANDS)
    nb = [0] * len(BANDS)
    matched = 0
    for i, ti in enumerate(t):
        k = reader.at_video_t(float(ti))
        if k is None:
            continue
        lid, *_ = reader.read(k)
        lh, lw = lid.shape
        lx = ((mx + 0.5) / src_w * lw - 0.5).astype(np.float32)
        ly = ((my + 0.5) / src_h * lh - 0.5).astype(np.float32)
        lz = cv2.remap(
            np.nan_to_num(lid, nan=0.0), lx, ly, cv2.INTER_NEAREST, borderMode=cv2.BORDER_CONSTANT, borderValue=0
        )
        lz = np.where(inside & (lz > 0), lz, np.nan)
        rz = np.where(np.isfinite(rng[i]) & (rng[i] > 0), rng[i] / secant, np.nan)
        matched += 1
        for j, (a, b, n, n_both) in enumerate(
            lidar_stage.frame_stats(rz.astype(np.float32), lz.astype(np.float32), False)
        ):
            pa[j].append(a)
            pb[j].append(b)
            nl[j] += n
            nb[j] += n_both
    bands = []
    for j, (lo, hi) in enumerate(BANDS):
        a = np.concatenate(pa[j]) if pa[j] else np.empty(0, np.float32)
        b = np.concatenate(pb[j]) if pb[j] else np.empty(0, np.float32)
        bands.append(lidar_stage._band_doc(lo, hi, a, b, nl[j], nb[j]))
    return {"frames": len(t), "matched": matched, "bands": bands}


def _rigid(a: np.ndarray[Any, Any], b: np.ndarray[Any, Any]) -> np.ndarray[Any, Any]:
    """``a`` (n, 2) rotated and shifted onto ``b`` (least squares, no scale)."""
    ca, cb = a.mean(0), b.mean(0)
    h = (a - ca).T @ (b - cb)
    u, _, vt = np.linalg.svd(h)
    d = np.sign(np.linalg.det(vt.T @ u.T))
    r = vt.T @ np.diag([1.0, d]) @ u.T
    return (a - ca) @ r.T + cb  # type: ignore[no-any-return]


def gps_check(sens: dict[str, Any] | None, rdir: Path) -> dict[str, Any] | None:
    if not sens or sens.get("gps") is None:
        return None
    with np.load(rdir / "track.npz") as z:
        t, xy = np.asarray(z["t"], np.float64), np.asarray(z["xy"], np.float64)
    g = np.asarray(sens["gps"], np.float64)
    gt = np.asarray(sens["gps_t"], np.float64)
    fix = np.asarray(sens.get("gps_fix", np.full(len(gt), 3)))
    dop = np.asarray(sens["gps_dop"], np.float64) if sens.get("gps_dop") is not None else np.zeros(len(gt))
    ok = (
        np.isfinite(g[:, 0])
        & np.isfinite(g[:, 1])
        & (fix >= 2)
        & (dop <= MAX_DOP)
        & (gt >= t[0] - 2)
        & (gt <= t[-1] + 2)
    )
    if ok.sum() < 8:
        return {"ok": None, "reason": f"{int(ok.sum())} good fixes"}
    gt, g = gt[ok], g[ok]
    lat0 = math.radians(g[:, 0].mean())
    e = (g[:, 1] - g[0, 1]) * 111320.0 * math.cos(lat0)
    n = (g[:, 0] - g[0, 0]) * 110540.0
    gps_len = float(np.hypot(np.diff(e), np.diff(n)).sum())
    ge, gn = np.interp(t, gt, e), np.interp(t, gt, n)
    inr = (t >= gt[0]) & (t <= gt[-1])
    gxy = np.stack([ge, gn], 1)[inr]
    rxy = xy[inr]
    ref_len = float(np.linalg.norm(np.diff(rxy, axis=0), axis=1).sum())
    g_len = float(np.linalg.norm(np.diff(gxy, axis=0), axis=1).sum())
    al = _rigid(rxy, gxy)
    res = np.linalg.norm(al - gxy, axis=1)
    out: dict[str, Any] = {
        "fixes": int(ok.sum()),
        "refPathM": round(ref_len, 1),
        "gpsPathM": round(g_len, 1),
        "ratio": round(ref_len / g_len, 3) if g_len > 0 else None,
        "rmsM": round(float(np.sqrt((res**2).mean())), 2),
        "p95M": round(float(np.percentile(res, 95)), 2),
        "gpsFixLengthM": round(gps_len, 1),
    }
    seg = []
    tt = t[inr]
    for s0 in np.arange(tt[0], tt[-1] - 30.0, 60.0):
        m = (tt >= s0) & (tt < s0 + 60.0)
        if m.sum() < 20:
            continue
        a, b = rxy[m], gxy[m]
        la, lb = (
            float(np.linalg.norm(np.diff(a, axis=0), axis=1).sum()),
            float(np.linalg.norm(np.diff(b, axis=0), axis=1).sum()),
        )
        r2 = np.linalg.norm(_rigid(a, b) - b, axis=1)
        seg.append(
            {
                "t0": round(float(s0), 1),
                "ratio": round(la / lb, 3) if lb > 3 else None,
                "rmsM": round(float(np.sqrt((r2**2).mean())), 2),
            }
        )
    out["segments60s"] = seg
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("recording")
    ap.add_argument("--out")
    args = ap.parse_args()
    rdir = stage.library_dir() / args.recording / "reference"
    doc = json.loads((rdir / "reference.json").read_text())
    rec = recordings.get_recording(args.recording) or {}
    res = {
        "recording": args.recording,
        "referenceRunId": doc.get("runId"),
        "keyframes": doc.get("keyframes"),
        "lidar": lidar_check(rec, doc, rdir),
        "gps": gps_check(recordings.sensors_for(args.recording), rdir),
    }
    txt = json.dumps(res, indent=1)
    print(txt)
    if args.out:
        Path(args.out).write_text(txt)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
