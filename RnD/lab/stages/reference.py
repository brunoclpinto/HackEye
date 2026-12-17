"""The offline reference of a finished run (v26.4.0): metric camera path, reference depth, hindsight map and the scores
of the Lab's own pose / map / depth against them. GPU work is the injected model only (``engine.infer.reference_da3``).

Pipeline (docs/plans/v26.4.0.md): keyframes at ``reference.fps`` through the Lab frame reader -> undistort (equidistant
fisheye -> the rectified view of ``engine.reference.rect_geometry``: the run's input size x ``outScale``, focal from
``rectLongFovDeg``, principal point at the analysed window's centre ray) -> per window of ``window`` keyframes the
model gives poses, depth and confidence -> metric scale from the ground plane (surface-class pixels, camera height
of the run's c1) -> chain the
windows -> gravity align -> reference depth (ray range) -> hindsight map -> scores -> ``reference.png``. Everything
below the model call is pure numpy; pixels whose source ray falls outside the fisheye image are invalid and masked out
of every step.

Files written to ``runs/<id>/reference/``: ``track.npz``, ``depth.npz``, ``hindsight.npz``, ``reference.png``,
``reference.json``. ``collision`` / ``worldmap`` (flat modules) are imported lazily, as the other stages do.
"""

from __future__ import annotations

import json
import math
import os
import pathlib
import shutil
import time
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Protocol

import cv2
import numpy as np
import numpy.typing as npt

from engine import birdseye
from engine import reference as ref
from lab import collisions, recordings
from lab.stages.frames import _FrameReader
from lab.store import collision_docs as cdocs
from lab.store import runs, util

if TYPE_CHECKING:
    from pathlib import Path

__all__ = [
    "ModelLike",
    "NoLibraryReference",
    "build_reference",
    "copy_to_library",
    "doc_path",
    "gait_from_sensors",
    "gait_metrics",
    "library_dir",
    "reference_dir",
    "score_against_library",
    "window_starts",
]

Arr = npt.NDArray[Any]
Report = Callable[[float], None]

SURFACE, OBJECT, MOVER = 1, 2, 3
# progress shares of the stages: read / model / chain + depth / hindsight / scores
P_READ, P_MODEL, P_CHAIN, P_HINDSIGHT = 0.08, 0.80, 0.84, 0.92


class ModelLike(Protocol):
    def infer(self, images: list[Arr]) -> tuple[Arr, Arr, Arr, Arr]: ...

    def release(self) -> None: ...


def _source_lens(resolved: dict[str, Any], src_w: int, src_h: int) -> Any:
    """The calibrated pinhole ``Lens`` of the run's collision (``resolved.lens``, source K, in grid pixels) scaled to
    the source frame; None for GoPro / hfov-only runs (the equidistant fisheye of ``hfovDeg``)."""
    lens = collisions.lens_of(resolved)
    if lens is None or lens.model != "pinhole":
        return None
    return lens.scaled_to(src_w, src_h)


def reference_dir(run_id: str) -> Path:
    return runs.run_dir(run_id) / "reference"  # type: ignore[no-any-return]  # lab.store is followed as Any here


def _default_model(process_res: int) -> ModelLike:
    from engine.infer.reference_da3 import ReferenceModel

    return ReferenceModel(process_res=process_res)


def window_starts(n: int, window: int, stride: int) -> list[tuple[int, int]]:
    """``[(first, end)]`` keyframe ranges: ``window`` keyframes every ``stride``, the last one pushed back so it ends on
    the last keyframe; fewer keyframes than a window give one window."""
    if n < 3:
        raise RuntimeError(f"Only {n} keyframe(s) could be read; the reference needs at least 3")
    if n <= window:
        return [(0, n)]
    starts = list(range(0, n - window + 1, stride))
    if starts[-1] + window < n:
        starts.append(n - window)
    return [(s, s + window) for s in starts]


@dataclass
class _Frame:
    """What a keyframe keeps after its window ran."""

    rng: Arr  # (h, w) float16 ray range in metres, NaN invalid
    conf: Arr  # (h, w) float16
    intr: tuple[float, float, float, float]  # fx, fy, cx, cy at the working resolution
    window: int
    scale: float
    source: str


def _w2c_to_c2w(ext: Arr) -> Arr:
    out = np.zeros((len(ext), 4, 4))
    w2c = np.tile(np.eye(4), (len(ext), 1, 1))
    w2c[:, :3, :4] = ext
    for i in range(len(ext)):
        out[i] = np.linalg.inv(w2c[i])
    return out


def _pixel_rays(shape: tuple[int, int], intr: tuple[float, float, float, float], stride: int) -> tuple[Arr, Arr]:
    """Normalised ``(x, y)`` ray slopes of the pixels ``[::stride, ::stride]`` of a ``shape`` image."""
    fx, fy, cx, cy = intr
    u = np.arange(0, shape[1], stride, dtype=np.float64)
    v = np.arange(0, shape[0], stride, dtype=np.float64)
    return np.broadcast_to(((u - cx) / fx)[None, :], (len(v), len(u))), np.broadcast_to(
        ((v - cy) / fy)[:, None], (len(v), len(u))
    )


def doc_path(run_id: str) -> Path:
    return reference_dir(run_id) / "reference.json"


def _save_npz(path: Path, **arrays: Any) -> None:
    tmp = path.with_name(path.stem + ".tmp.npz")
    np.savez_compressed(tmp, **arrays)
    os.replace(tmp, path)


def _label(lo: float, hi: float) -> str:
    return f"{lo:g}-{hi:g}"


def _nearest(times: Arr, t: Arr) -> Arr:
    """Index of the nearest element of the sorted ``times`` for every ``t``."""
    j = np.clip(np.searchsorted(times, t), 1, max(len(times) - 1, 1))
    j = np.minimum(j, len(times) - 1)
    prev = np.maximum(j - 1, 0)
    return np.where(np.abs(times[prev] - t) <= np.abs(times[j] - t), prev, j)


def _ffill_interp(t_src: Arr, values: list[float | None], t_dst: Arr) -> Arr | None:
    v = np.array([np.nan if x is None else float(x) for x in values])
    ok = np.isfinite(v)
    if ok.sum() < 2:
        return None
    out: Arr = np.interp(t_dst, t_src[ok], v[ok])
    return out


# --------------------------------------------------------------------------------------------------------------------
# The stage
# --------------------------------------------------------------------------------------------------------------------


def build_reference(
    run_id: str,
    report: Report | None = None,
    model_factory: Callable[[], ModelLike] | None = None,
    reader_factory: Callable[[dict[str, Any]], Any] | None = None,
    end_s: float | None = None,
) -> dict[str, Any]:
    """Build the reference of ``run_id`` and write its files; returns the ``reference.json`` document (``done``).
    ``end_s`` (v26.5.2, tools / tests only; the job never passes it) stops the keyframes at that recording time, inside
    the run's range: the reference of the first part of a longer run.
    ``report(fraction)`` is called between windows (it raises ``errors._Cancelled`` when the job was cancelled). The
    model (``model_factory()``, default DA3-BASE on the GPU) is created here and released before the CPU steps."""
    t_start = time.perf_counter()
    timings: dict[str, float] = {}
    rep: Report = report or (lambda _f: None)
    cfg = ref.load_config()
    run = runs.get_run(run_id)
    if run is None:
        raise FileNotFoundError(f"unknown run {run_id}")
    if run.get("status") != "done":
        raise RuntimeError(f"Run is {run.get('status')}, not done")
    req = run["request"]
    rec = recordings.get_recording(req["recording"])
    if rec is None:
        raise RuntimeError("Recording disappeared")
    ids = cdocs.ids(run)
    if not ids:
        raise RuntimeError("The run has no collision run (c1); build it first")
    cid = "c1" if "c1" in ids else ids[-1]
    cdoc = cdocs.read_doc(run_id, cid) or {}
    resolved = cdoc.get("resolved") or {}
    cam_h = resolved.get("cameraHeightM")
    hfov = resolved.get("hfovDeg")
    if not cam_h or not hfov:
        raise RuntimeError(f"collision {cid} has no resolved camera height / field of view")
    cam_h, hfov = float(cam_h), float(hfov)
    out = runs.run_dir(run_id)
    cdir = cdocs.collision_dir(run_id, cid)
    src_w, src_h = int(run.get("srcW") or rec["width"]), int(run.get("srcH") or rec["height"])
    lens = _source_lens(resolved, src_w, src_h)
    sens: dict[str, Any] | None = None
    if lens is not None:  # a phone: the calibrated pinhole lens; per-frame times from its telemetry
        try:
            sens = recordings.sensors_for(req["recording"])
        except Exception as exc:  # no telemetry: nominal times, as GoPro
            util._log(f"run {run_id}: sensors unavailable for the reference reader ({exc!r})")

    with np.load(out / "grids.npz") as z:
        grids, grid_t = z["grids"], np.asarray(z["t"], dtype=np.float64)
    gh, gw = grids.shape[1:]
    hazards: dict[str, Any] | None = None
    if (cdir / "hazards.json").exists():
        hazards = json.loads((cdir / "hazards.json").read_text())
    wm: dict[str, Arr] | None = None
    if (cdir / "worldmap.npz").exists():
        with np.load(cdir / "worldmap.npz") as z:
            wm = {k: z[k] for k in ("classes", "t", "pose", "cellM", "origin")}
    depth_npz: dict[str, Any] | None = None
    if (out / "depth.npz").exists():
        with np.load(out / "depth.npz") as z:
            depth_npz = {"t": np.asarray(z["t"], dtype=np.float64), "depth": z["depth"], "units": str(z["units"])}
    wcfg, kind_lut = _kind_lut(run, cdoc)

    # ---- 1-2 keyframes, undistort, classes ------------------------------------------------------------------------
    t0 = time.perf_counter()
    spec = run.get("inputSpec") or {}
    if not spec.get("w") or not spec.get("h"):
        raise RuntimeError("The run has no input size (inputSpec)")
    geom = ref.rect_geometry(
        src_w,
        src_h,
        hfov,
        run.get("window"),
        int(spec["w"]),
        int(spec["h"]),
        float(cfg["rectLongFovDeg"]),
        float(cfg["outScale"]),
        lens,
    )
    wgeom = geom.scaled(0.5)  # the work grid (model output, depth, hindsight) is half the rectified view
    work_w, work_h = wgeom.out_w, wgeom.out_h
    mx, my = ref.rectify_map_geom(src_w, src_h, hfov, geom, clamp=False, lens=lens)
    wmx, wmy = ref.rectify_map_geom(src_w, src_h, hfov, wgeom, clamp=False, lens=lens)
    valid_work, gx_map, gy_map = _work_maps(wmx, wmy, src_w, src_h, gw, gh)

    fps = float(cfg["fps"])
    start, end = float(req["start"]), float(req["end"])
    if end_s is not None:
        end = min(end, float(end_s))
    n_nominal = math.floor((end - start) * fps + 1e-9)
    if reader_factory is not None:
        reader = reader_factory(rec)
    elif lens is not None:
        reader = _FrameReader(rec, frame_times=(sens or {}).get("frame_t"))
    else:
        reader = _FrameReader(rec)
    rects: list[Arr | None] = []
    kinds: list[Arr] = []
    try:
        for k in range(n_nominal):
            got = reader.read(start + k / fps)
            if got is None:
                break
            bgr = got[1]
            img = cv2.remap(bgr, mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=(0, 0, 0))
            rects.append(np.ascontiguousarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB)))
            kinds.append(_class_kinds(grids, grid_t, start + k / fps, kind_lut, gy_map, gx_map, valid_work))
            rep(P_READ * (k + 1) / max(n_nominal, 1))
    finally:
        reader.close()
    n = len(rects)
    t_kf = start + np.arange(n) / fps
    wins = window_starts(n, int(cfg["window"]), int(cfg["stride"]))
    timings["readS"] = round(time.perf_counter() - t0, 2)

    # ---- 3-7 windows: model, metric scale, reference depth ----------------------------------------------------------
    ransac = cfg["planeRansac"]
    stride_px = max(1, int(cfg["pointStride"]))
    frames: dict[int, _Frame] = {}
    win_c2w: list[Arr] = []
    win_keys: list[Arr] = []
    plane0: tuple[Arr, float] | None = None
    win_planes: list[tuple[Arr, float] | None] = []
    last_scale: float | None = None
    model = (model_factory or (lambda: _default_model(int(cfg["modelProcessRes"]))))()
    t_model = 0.0
    known_intrinsics = str(cfg.get("intrinsics", "known")) == "known"
    known_intr = (wgeom.f, wgeom.f, wgeom.cx, wgeom.cy)
    focal_ratio: list[float] = []
    used_res: list[int | None] = []
    t_fit = 0.0
    try:
        for w, (a, b) in enumerate(wins):
            tm = time.perf_counter()
            imgs = [rects[i] for i in range(a, b)]
            ext, depth, conf, ixt = model.infer([im for im in imgs if im is not None])
            used_res.append(getattr(model, "used_res", None))
            t_model += time.perf_counter() - tm
            tf = time.perf_counter()
            c2w = _w2c_to_c2w(np.asarray(ext, dtype=np.float64))
            m_h, m_w = depth.shape[1:]
            d_w = np.empty((b - a, work_h, work_w))
            c_w = np.empty((b - a, work_h, work_w))
            intrs: list[tuple[float, float, float, float]] = []
            for r in range(b - a):
                d_w[r] = cv2.resize(depth[r], (work_w, work_h), interpolation=cv2.INTER_LINEAR)
                c_w[r] = cv2.resize(conf[r], (work_w, work_h), interpolation=cv2.INTER_LINEAR)
                k_m = ixt[r]
                model_intr = (
                    float(k_m[0, 0]) * work_w / m_w,
                    float(k_m[1, 1]) * work_h / m_h,
                    (float(k_m[0, 2]) + 0.5) * work_w / m_w - 0.5,
                    (float(k_m[1, 2]) + 0.5) * work_h / m_h - 0.5,
                )
                focal_ratio.append(model_intr[0] / wgeom.f)
                # C3: DA3 guesses the focal 12-46% long on these views (the scale then runs high); the lens is known
                intrs.append(known_intr if known_intrinsics else model_intr)
            # surface points above the window's confidence percentile, in the window frame
            pts: list[Arr] = []
            dep: list[Arr] = []
            conf_sel: list[Arr] = []
            for r in range(b - a):
                rx, ry = _pixel_rays((work_h, work_w), intrs[r], stride_px)
                d_s, c_s = d_w[r][::stride_px, ::stride_px], c_w[r][::stride_px, ::stride_px]
                ok = (kinds[a + r][::stride_px, ::stride_px] == SURFACE) & valid_work[::stride_px, ::stride_px]
                ok &= np.isfinite(d_s) & (d_s > 0) & np.isfinite(c_s)
                cam = np.stack([rx[ok] * d_s[ok], ry[ok] * d_s[ok], d_s[ok]], axis=1)
                pts.append(cam @ c2w[r][:3, :3].T + c2w[r][:3, 3])
                dep.append(d_s[ok])
                conf_sel.append(c_s[ok])
            all_pts, all_dep, all_conf = np.concatenate(pts), np.concatenate(dep), np.concatenate(conf_sel)
            plane: tuple[Arr, float] | None = None
            scale: float | None = None
            n_inl = 0
            if len(all_pts) >= 3:
                keep = all_conf >= np.percentile(all_conf, float(cfg["confPercentile"]))
                tol = float(ransac["inlierFrac"]) * float(np.median(all_dep[keep]))
                normal, d_pl, inl = ref.fit_plane_ransac(
                    all_pts[keep], int(ransac["iterations"]), tol, int(ransac["seed"])
                )
                n_inl = int(inl.sum())
                if n_inl >= int(cfg["minPlanePoints"]):
                    s = ref.window_scale(c2w[:, :3, 3], normal, d_pl, cam_h)
                    if math.isfinite(s) and s > 0:
                        scale, plane = s, (normal, d_pl)
            source = "plane"
            if scale is None:
                if last_scale is None:
                    raise RuntimeError(f"No ground plane in the first window ({n_inl} inlier points)")
                scale, source = last_scale, "carried"
            last_scale = scale
            if w == 0:
                if plane is None:
                    raise RuntimeError("No ground plane in the first window")
                normal, d_pl = plane
                if float(np.median(c2w[:, :3, 3] @ normal + d_pl)) < 0.0:
                    normal, d_pl = -normal, -d_pl  # the cameras are above the ground
                plane0 = (normal, d_pl * scale)
            win_planes.append((plane[0], plane[1] * scale) if plane is not None else None)
            scaled = c2w.copy()
            scaled[:, :3, 3] *= scale
            win_c2w.append(scaled)
            win_keys.append(np.arange(a, b))
            for r in range(b - a):
                i = a + r
                if i in frames:  # a keyframe in two windows takes the earlier window's depth
                    continue
                rx, ry = _pixel_rays((work_h, work_w), intrs[r], 1)
                z = d_w[r] * scale
                rng_m = z * np.sqrt(1.0 + rx * rx + ry * ry)
                rng_m[~valid_work | ~np.isfinite(z) | (d_w[r] <= 0)] = np.nan
                frames[i] = _Frame(rng_m.astype(np.float16), c_w[r].astype(np.float16), intrs[r], w, scale, source)
            for i in range(a, b):
                if i < (wins[w + 1][0] if w + 1 < len(wins) else b):
                    rects[i] = None
            t_fit += time.perf_counter() - tf
            rep(P_READ + (P_MODEL - P_READ) * (w + 1) / len(wins))
    finally:
        model.release()
    timings["modelS"], timings["fitS"] = round(t_model, 2), round(t_fit, 2)
    assert plane0 is not None

    # ---- 6 chain, gravity align -------------------------------------------------------------------------------------
    up, plane_d = plane0
    if cfg.get("gravityAnchor", False):
        chained, corr = ref.chain_windows_anchored(
            win_c2w, win_keys, win_planes, up, plane_d, float(cfg.get("maxTiltCorrDeg", 10.0))
        )
    else:
        chained, corr = ref.chain_windows(win_c2w, win_keys), []
    poses = np.stack([chained[i] for i in range(n)])
    tilts = [float(c["tiltDeg"]) for c in corr]
    shifts = [float(c["shiftM"]) for c in corr]
    chain_doc = {
        "windows": len(win_c2w),
        "anchored": sum(1 for c in corr if c["applied"]),
        "tiltDegMedian": round(float(np.median(tilts)), 2) if tilts else None,
        "tiltDegMax": round(max(tilts), 2) if tilts else None,
        "shiftMMedian": round(float(np.median(shifts)), 3) if shifts else None,
        "shiftMMax": round(max(shifts), 3) if shifts else None,
    }
    xy, heading, height = ref.track_2d(poses, up, plane_d=plane_d)
    basis = ref.ground_frame(poses[0], up)
    origin = poses[0][:3, 3]
    rep(P_CHAIN)

    # ---- 8 hindsight map --------------------------------------------------------------------------------------------
    th = time.perf_counter()

    def hindsight_frames() -> Iterator[dict[str, Any]]:
        for i in range(n):
            f = frames[i]
            rx, ry = _pixel_rays((work_h, work_w), f.intr, stride_px)
            r_s = f.rng[::stride_px, ::stride_px].astype(np.float64)
            ok = np.isfinite(r_s) & (r_s > 0) & valid_work[::stride_px, ::stride_px]
            z = r_s[ok] / np.sqrt(1.0 + rx[ok] ** 2 + ry[ok] ** 2)
            cam = np.stack([rx[ok] * z, ry[ok] * z, z], axis=1)
            world = cam @ poses[i][:3, :3].T + poses[i][:3, 3]
            yield {
                "points": ref.to_ground(world, basis, origin, plane_d),
                "kinds": kinds[i][::stride_px, ::stride_px][ok],
                "conf": f.conf[::stride_px, ::stride_px].astype(np.float64)[ok],
                "camera_xy": xy[i],
            }
            if i % 20 == 0:
                rep(P_CHAIN + (P_HINDSIGHT - P_CHAIN) * i / n)

    hind = ref.hindsight_map(
        hindsight_frames(),
        cell_m=float(cfg["cellM"]),
        max_range_m=float(cfg["hindsightMaxM"]),
        obj_min_h=float(cfg["objMinH"]),
        obj_max_h=float(cfg["objMaxH"]),
        surf_tol_m=float(cfg["surfTolM"]),
    )
    timings["hindsightS"] = round(time.perf_counter() - th, 2)

    # ---- 9 scores ---------------------------------------------------------------------------------------------------
    ts = time.perf_counter()
    bands = [float(v) for v in cfg["bands"]]
    t_rel = np.arange(n) / fps  # nominal times from the start: segments begin at multiples of ``stepS``
    path_m = float(np.linalg.norm(np.diff(xy, axis=0), axis=1).sum())
    pose_doc: dict[str, Any] = {
        "pathM": round(path_m, 2),
        "durationS": round(float(t_rel[-1]), 2),
        "gpsRatio": None,
        "labVsRef": None,
        "refVsGyro": None,
    }
    pose_doc["gait"] = gait_metrics(
        req["recording"],
        start,
        end,
        path_m,
        float(t_rel[-1]),
        resolved.get("userHeightM"),
        cam_h,
        cfg,
        resolved.get("stepRatio"),
    )
    seg, step = float(cfg["segmentS"]), float(cfg["stepS"])
    frames_hz = (hazards or {}).get("frames") or []
    hz_t = np.array([float(f["t"]) for f in frames_hz])
    egos = [f.get("ego") or {} for f in frames_hz]
    if len(frames_hz):
        pose_doc["gpsRatio"] = _gps_ratio(t_kf, xy, hz_t, egos)
        gyro = _ffill_interp(hz_t, [e.get("headingDeg") for e in egos], t_kf)
        if gyro is not None:  # the Lab's heading is + right; the reference's counter-clockwise
            pe = ref.relative_pose_errors(
                t_rel, xy, heading, np.zeros_like(xy), -np.unwrap(np.radians(gyro)) * 180 / np.pi, seg, step
            )
            pose_doc["refVsGyro"] = {"headingErrDeg": _r(pe["headingDeg"], 2), "segments": pe["segments"]}
    map_doc: dict[str, Any] = {"bands": []}
    lab_xy_aligned: Arr | None = None
    if wm is not None and len(wm["t"]):
        pose_doc["labVsRef"], lab_xy_aligned = _lab_vs_ref(wm, t_kf, t_rel, xy, heading, seg, step)
        map_doc = _map_scores(wm, wcfg, kind_lut, hind, t_kf, xy, heading, bands)
    depth_doc = _depth_scores(
        depth_npz,
        hazards,
        [frames[i].rng for i in range(n)],
        kinds,
        valid_work,
        (src_w, src_h, hfov, wgeom, lens),
        t_kf,
        bands,
    )
    metrics = {"pose": pose_doc, "map": map_doc, "depth": depth_doc, "chain": chain_doc}
    timings["scoresS"] = round(time.perf_counter() - ts, 2)
    rep(P_HINDSIGHT)

    # ---- 10 files ----------------------------------------------------------------------------------------------------
    rdir = reference_dir(run_id)
    rdir.mkdir(parents=True, exist_ok=True)
    win_id = np.array([frames[i].window for i in range(n)], dtype=np.int32)
    _save_npz(
        rdir / "track.npz",
        t=t_kf,
        xy=xy,
        headingDeg=heading,
        heightM=height,
        window=win_id,
        scale=np.array([frames[i].scale for i in range(n)]),
        scaleSource=np.array([frames[i].source for i in range(n)]),
    )
    _save_npz(
        rdir / "depth.npz",
        t=t_kf,
        range=np.stack([frames[i].rng for i in range(n)]),
        f=np.float64(wgeom.f),
        cx=np.float64(wgeom.cx),
        cy=np.float64(wgeom.cy),
        outW=np.int32(work_w),
        outH=np.int32(work_h),
        rectLongFovDeg=np.float64(wgeom.long_fov_deg),
    )
    _save_npz(
        rdir / "hindsight.npz",
        kind=hind["kind"],
        rangeM=hind["rangeM"].astype(np.float16),
        x0=np.float64(hind["x0"]),
        y0=np.float64(hind["y0"]),
        cellM=np.float64(hind["cellM"]),
    )
    img = ref.render_png(hind, xy, lab_xy_aligned)
    ok, buf = cv2.imencode(".png", img[..., ::-1])
    if not ok:
        raise RuntimeError("PNG encode failed")
    (rdir / "reference.tmp.png").write_bytes(buf.tobytes())
    os.replace(rdir / "reference.tmp.png", rdir / "reference.png")
    timings["totalS"] = round(time.perf_counter() - t_start, 2)
    timings["windows"] = len(wins)
    doc: dict[str, Any] = {
        "status": "done",
        "progress": 1.0,
        "error": None,
        "runId": run_id,
        "collision": cid,
        "version": cfg["version"],
        "builtAt": util._now(),
        "keyframes": n,
        "settings": {
            **cfg,
            "cameraHeightM": cam_h,
            "hfovDeg": hfov,
            "lens": None if lens is None else lens.to_dict("K"),  # v26.5.2: the source-size pinhole lens of a phone
            "srcW": src_w,
            "srcH": src_h,
            "window": run.get("window"),
            "inputSpec": {"w": int(spec["w"]), "h": int(spec["h"])},
            "rect": geom.as_dict(),
            "work": wgeom.as_dict(),
            "modelProcessResUsed": used_res,  # per window (smaller than modelProcessRes after a VRAM fallback)
            # p10 / p50 / p90 of DA3's own focal over the known one (C3: diagnostic; the known lens is used)
            "modelFocalRatio": [round(float(np.percentile(focal_ratio, q)), 3) for q in (10, 50, 90)]
            if focal_ratio
            else None,
        },
        "timings": timings,
        "metrics": metrics,
    }
    util._write_json(doc_path(run_id), doc)
    copy_to_library(run_id, req["recording"])
    util._log(f"run {run_id}: reference built, {n} keyframes, {len(wins)} windows, {timings['totalS']:.1f}s")
    return doc


# --------------------------------------------------------------------------------------------------------------------
# Scores
# --------------------------------------------------------------------------------------------------------------------


def gait_metrics(
    rec_id: str,
    start: float,
    end: float,
    path_m: float,
    duration_s: float,
    user_height_m: float | None,
    camera_height_m: float,
    cfg: dict[str, Any],
    step_per_height: float | None = None,
) -> dict[str, Any]:
    """``metrics.pose.gait`` of a reference path (v26.4.1): the accelerometer cadence of the recording over
    ``[start, end]`` against the step the path implies. ``{"ok": None, "reason": ...}`` without telemetry / walking."""
    try:
        sensors = recordings.sensors_for(rec_id)
    except Exception as exc:  # a recording without readable telemetry only loses the check
        return {"ok": None, "reason": f"telemetry unreadable: {exc!r}"}
    return gait_from_sensors(
        sensors, start, end, path_m, duration_s, user_height_m, camera_height_m, cfg, step_per_height
    )


def gait_from_sensors(
    sensors: dict[str, Any] | None,
    start: float,
    end: float,
    path_m: float,
    duration_s: float,
    user_height_m: float | None,
    camera_height_m: float,
    cfg: dict[str, Any],
    step_per_height: float | None = None,
) -> dict[str, Any]:
    """`gait_metrics` on telemetry already in hand (``accl`` / ``accl_t`` on the recording's time line)."""
    g = cfg["gait"]
    if not sensors or sensors.get("accl") is None or len(sensors.get("accl_t", [])) < 16:
        return {"ok": None, "reason": "no accelerometer"}
    t = np.asarray(sensors["accl_t"], dtype=np.float64)
    sel = (t >= start) & (t <= end)
    accl = np.asarray(sensors["accl"], dtype=np.float64)[sel]
    hz, share = ref.cadence(accl, t[sel], float(g["segmentS"]), g["bandHz"], float(g["peakRatio"]))
    if user_height_m is None or step_per_height is None:
        import collision  # flat module, imported lazily like the stage's other flat modules

        body_cfg = collision.load_config()
        if user_height_m is None:
            user_height_m = float(body_cfg["body"]["defaultUserHeightM"])
        if step_per_height is None:  # v26.5.12: the body model's step ratio (not set + medium), not a second constant
            step_per_height = collision.step_ratio(body_cfg)
    return ref.gait_check(
        path_m, duration_s, hz, share, float(user_height_m), float(step_per_height), g["okRatio"], camera_height_m
    )


def library_dir() -> Path:
    """The reference library (``HACKEYE_REFERENCE_DIR``, default ``/media/reference``): one folder per recording."""
    return pathlib.Path(os.environ.get("HACKEYE_REFERENCE_DIR", "/media/reference"))


def copy_to_library(run_id: str, recording: str) -> None:
    """Copy ``reference/`` + ``run.json`` + the c1 ``collision.json`` of a finished build into
    ``<library>/<recording>/``, replacing the earlier copy but keeping its ``review.json``. A failure is logged, never
    raised."""
    try:
        src = runs.run_dir(run_id)
        dst = library_dir() / recording
        dst.mkdir(parents=True, exist_ok=True)
        shutil.rmtree(dst / "reference", ignore_errors=True)
        shutil.copytree(src / "reference", dst / "reference")
        files = {"run.json": src / "run.json", "collision.json": src / "collisions" / "c1" / "collision.json"}
        for name, path in files.items():
            if path.exists():
                shutil.copy2(path, dst / name)
    except Exception as exc:
        util._log(f"run {run_id}: library copy failed: {exc!r}")


def _r(v: float | None, digits: int) -> float | None:
    return None if v is None else round(float(v), digits)


def _gps_ratio(
    t_kf: Arr, xy: Arr, hz_t: Arr, egos: list[dict[str, Any]], min_speed: float = 0.5, min_path_m: float = 20.0
) -> float | None:
    """Reference path / GPS path over the keyframe steps with a good GPS fix and a moving user (GPS speed)."""
    if len(t_kf) < 2:
        return None
    mid = 0.5 * (t_kf[:-1] + t_kf[1:])
    idx = _nearest(hz_t, mid)
    ref_len = np.linalg.norm(np.diff(xy, axis=0), axis=1)
    gps_len = 0.0
    used = 0.0
    for s, i in enumerate(idx):
        g = egos[int(i)].get("gps") or {}
        speed = g.get("speedMps")
        if not g.get("good") or speed is None or float(speed) < min_speed or abs(hz_t[int(i)] - mid[s]) > 1.0:
            continue
        gps_len += float(speed) * float(t_kf[s + 1] - t_kf[s])
        used += float(ref_len[s])
    return round(used / gps_len, 3) if gps_len >= min_path_m else None


def _map_scores(
    wm: dict[str, Arr],
    wcfg: dict[str, Any],
    kind_lut: Arr,
    hind: dict[str, Any],
    t_kf: Arr,
    xy: Arr,
    heading: Arr,
    bands: list[float],
    lab_kinds: Arr | None = None,
) -> dict[str, Any]:
    """Band rows of the Lab's map against the hindsight map. ``lab_kinds`` (v26.4.5): per world-map frame kinds
    (255 / 1 / 2) to score instead of the class grids' kinds, e.g. the refiner layer."""
    classes = wm["classes"]
    size_h, size_w = classes.shape[1:]
    oc, orow = (int(v) for v in wm["origin"])
    cell = float(wm["cellM"])
    fwd, right = ref.ego_grid(size_h, size_w, oc, orow, cell)
    to_kind = np.full(256, 255, dtype=np.uint8)
    to_kind[kind_lut == SURFACE] = SURFACE
    to_kind[kind_lut == OBJECT] = OBJECT
    near = _nearest(np.asarray(wm["t"], dtype=np.float64), t_kf)
    use = np.abs(np.asarray(wm["t"])[near] - t_kf) <= 1.0
    idx = np.flatnonzero(use)
    if not len(idx):
        return {"bands": []}
    lab = np.empty((len(idx), size_h, size_w), dtype=np.uint8)
    refk = np.empty_like(lab)
    for r, i in enumerate(idx):
        lab[r] = to_kind[classes[near[i]]] if lab_kinds is None else lab_kinds[near[i]]
        refk[r] = ref.hindsight_in_snapshot(hind, xy[i], float(heading[i]), fwd, right)
    scores = ref.map_band_scores(lab, refk, fwd, bands)
    return {
        "bands": [
            {
                "band": _label(*s["bandM"]),
                "objPrecision": _r(s["objectPrecision"], 4),
                "objRecall": _r(s["objectRecall"], 4),
                "objIoU": _r(s["objectIoU"], 4),
                "surfaceAgree": _r(s["surfaceAgreement"], 4),
                "labUnknownShare": _r(s["labUnknownShare"], 4),
                "cells": s["cells"],
            }
            for s in scores
        ]
    }


def _depth_scores(
    depth_npz: dict[str, Any] | None,
    hazards: dict[str, Any] | None,
    rngs: Sequence[Arr],
    kinds: Sequence[Arr],
    valid_work: Arr,
    geo: tuple[Any, ...],
    t_kf: Arr,
    bands: list[float],
    *,
    to_range: bool = False,
    bias: bool = False,
) -> dict[str, Any]:
    """The Lab's metric depth (the stored depth map times the frame's depth scale) against the reference ray range, on
    the Lab's depth grid. Relative-depth runs (no metric units) have no score. ``rngs[i]`` / ``kinds[i]`` belong to
    keyframe ``t_kf[i]``. The stored map is compared to the reference range as it is, whatever its ``kind`` (a z-depth
    map as the build always did, a ``range`` map from the student exactly). ``to_range`` multiplies the map by the
    secant of each cell's source ray first (z-depth -> ray range, the same equidistant lens
    the reference uses); ``bias`` adds ``biasMedian`` (signed median of ``(est - ref) / ref``) to every band. Both are
    off in the build, whose numbers and document stay as they were."""
    if depth_npz is None or depth_npz["units"] != "metric":
        return {"bands": []}
    src_w, src_h, hfov, wgeom = geo[:4]
    lens = geo[4] if len(geo) > 4 else None
    d_t, d_maps = depth_npz["t"], depth_npz["depth"]
    dh, dw = d_maps.shape[1:]
    rows, cols, inside = ref.grid_to_rect_geom(src_w, src_h, hfov, wgeom, dw, dh, lens)
    scales = _depth_scales(hazards, len(d_t))
    secant: Arr = np.ones((dh, dw), np.float32)
    if to_range:
        from engine.student.labels import source_plane

        sx = (np.arange(dw, dtype=np.float64) + 0.5) * src_w / dw - 0.5
        sy = (np.arange(dh, dtype=np.float64) + 0.5) * src_h / dh - 0.5
        px, py, front = source_plane(
            np.broadcast_to(sx[None, :], (dh, dw)), np.broadcast_to(sy[:, None], (dh, dw)), src_w, src_h, hfov, lens
        )
        secant = np.where(front, np.sqrt(1.0 + px * px + py * py), np.nan).astype(np.float32)
    near = _nearest(d_t, t_kf)
    ok_t = np.abs(d_t[near] - t_kf) <= 1.0
    idx = np.flatnonzero(ok_t)
    if not len(idx):
        return {"bands": []}
    ref_g = np.full((len(idx), dh, dw), np.nan, dtype=np.float32)
    lab_g = np.empty_like(ref_g)
    for r, i in enumerate(idx):
        j = int(near[i])
        rng = rngs[int(i)][rows, cols].astype(np.float32)
        good = inside & valid_work[rows, cols] & (kinds[int(i)][rows, cols] != MOVER)
        ref_g[r] = np.where(good, rng, np.nan)
        lab_g[r] = d_maps[j].astype(np.float32) * np.float32(scales[j]) * secant
    out = ref.depth_band_abs_rel(ref_g, lab_g, bands)
    docs = [
        {
            "band": _label(*b["bandM"]),
            "absRelMedian": _r(b["median"], 4),
            "absRelP90": _r(b["p90"], 4),
            "count": b["count"],
        }
        for b in out
    ]
    if bias:
        ok = np.isfinite(ref_g) & np.isfinite(lab_g) & (ref_g > 0.0)
        signed = (lab_g.astype(np.float64) - ref_g) / np.where(ref_g > 0.0, ref_g, 1.0)
        for d, b in zip(docs, out, strict=True):
            lo, hi = b["bandM"]
            vals = signed[ok & (ref_g >= lo) & (ref_g < hi)]
            d["biasMedian"] = _r(float(np.median(vals)), 4) if vals.size else None
    return {"bands": docs}


def _depth_scales(hazards: dict[str, Any] | None, n: int) -> Arr:
    """The per-frame depth scale of the collision pass (nearest known, then the first known, else 1)."""
    out = np.ones(n)
    frames_hz = (hazards or {}).get("frames") or []
    known = [(f.get("ego") or {}).get("depthScale") for f in frames_hz[:n]]
    first = next((float(v) for v in known if v), 1.0)
    last = first
    for i in range(n):
        v = known[i] if i < len(known) else None
        if v:
            last = float(v)
        out[i] = last
    return out


def _kind_lut(run: dict[str, Any], cdoc: dict[str, Any]) -> tuple[dict[str, Any], Arr]:
    """``(worldmap config with the collision run's overrides, class id -> kind LUT)`` of a run; 255 (no data) is 0.
    The LUT rule lives in ``engine.birdseye.kind_lut`` (moved there in v26.4.5)."""
    import worldmap
    from lab import collisions

    wcfg = collisions.apply_overrides(worldmap.load_config(), cdoc.get("overrides") or {}, "worldmap")
    lut = np.asarray(birdseye.kind_lut(list(run["classNames"]), wcfg), dtype=np.uint8)
    return wcfg, lut


def _work_maps(wmx: Arr, wmy: Arr, src_w: int, src_h: int, gw: int, gh: int) -> tuple[Arr, Arr, Arr]:
    """``(valid, gx, gy)`` of the work grid: its pixels whose source ray falls inside the fisheye frame, and the cell of
    the run's class grid under each."""
    valid = (wmx >= 0) & (wmx <= src_w - 1) & (wmy >= 0) & (wmy <= src_h - 1)
    gx = np.clip(np.floor((wmx + 0.5) * gw / src_w).astype(np.int64), 0, gw - 1)
    gy = np.clip(np.floor((wmy + 0.5) * gh / src_h).astype(np.int64), 0, gh - 1)
    return valid, gx, gy


def _class_kinds(grids: Arr, grid_t: Arr, t: float, kind_lut: Arr, gy_map: Arr, gx_map: Arr, valid_work: Arr) -> Arr:
    """The class kinds (0 none / 1 surface / 2 object / 3 mover) on the work grid at time ``t`` (nearest class grid)."""
    j = int(_nearest(grid_t, np.array([t]))[0])
    kind = kind_lut[grids[j][gy_map, gx_map]]
    kind[~valid_work] = 0
    return kind  # type: ignore[no-any-return]


def _lab_vs_ref(
    wm: dict[str, Arr], t_kf: Arr, t_rel: Arr, xy: Arr, heading: Arr, seg: float, step: float
) -> tuple[dict[str, Any], Arr]:
    """``metrics.pose.labVsRef`` of the Lab's world-map pose against the reference path, and the Lab path rotated and
    shifted onto the reference's start (for the picture)."""
    lab_pose = np.stack(
        [
            np.interp(t_kf, wm["t"], wm["pose"][:, 0]),
            np.interp(t_kf, wm["t"], wm["pose"][:, 1]),
            np.degrees(np.interp(t_kf, wm["t"], np.unwrap(np.radians(wm["pose"][:, 2])))),
        ],
        axis=1,
    )
    lab_xy, lab_h = ref.lab_pose_to_reference(lab_pose)
    pe = ref.relative_pose_errors(t_rel, xy, heading, lab_xy, lab_h, seg, step)
    doc = {
        "transErrM": _r(pe["transM"], 3),
        "headingErrDeg": _r(pe["headingDeg"], 2),
        "speedRatio": _r(pe["speedRatio"], 3),
        "segments": pe["segments"],
    }
    rot = math.radians(float(heading[0] - lab_h[0]))
    rm = np.array([[math.cos(rot), -math.sin(rot)], [math.sin(rot), math.cos(rot)]])
    return doc, (lab_xy - lab_xy[0]) @ rm.T + xy[0]


class NoLibraryReference(FileNotFoundError):
    """The recording has no (complete) reference in the library."""


def score_against_library(run_id: str, cid: str | None = None) -> dict[str, Any]:
    """Score a run against the reference its recording has in the library (v26.4.3; CPU only, no model).

    Reads ``<library>/<recording>/reference/{reference.json, track.npz, depth.npz, hindsight.npz}`` and, for the run's
    collision run ``cid`` (default the latest usable), its world map, hazards and class grids, plus the run's own
    ``depth.npz``. Same rules and score code as the build: movers are masked out of the depth score, the run's class
    grids give the kinds, only keyframes inside the run's range count (a 0-454 s run scores against the full-length
    reference). Returns ``{recording, runId, cid, referenceRunId, depthKind, metrics: {pose: {labVsRef}, map, depth,
    depthRange}}`` and writes it to ``runs/<id>/reference-score.json``. Raises `NoLibraryReference` without a library
    copy, ``RuntimeError`` for a run without a usable collision run."""
    run = runs.get_run(run_id)
    if run is None:
        raise FileNotFoundError(f"unknown run {run_id}")
    req = run["request"]
    recording = str(req["recording"])
    rdir = library_dir() / recording / "reference"
    try:
        doc = json.loads((rdir / "reference.json").read_text())
        with np.load(rdir / "track.npz") as z:
            t_all, xy_all, head_all = (np.asarray(z[k], dtype=np.float64) for k in ("t", "xy", "headingDeg"))
        with np.load(rdir / "hindsight.npz") as z:
            hind = {k: z[k] for k in ("kind", "x0", "y0", "cellM")}
        with np.load(rdir / "depth.npz") as z:
            ref_rng = z["range"]
            wgeom = ref.RectGeom(
                int(z["outW"]),
                int(z["outH"]),
                float(z["f"]),
                float(z["cx"]),
                float(z["cy"]),
                float(z["rectLongFovDeg"]),
            )
    except (OSError, ValueError, KeyError) as exc:
        raise NoLibraryReference(f"{recording}: no usable reference in the library ({exc!r})") from None
    if doc.get("status") != "done":
        raise NoLibraryReference(f"{recording}: the library reference is not done")
    s = doc["settings"]
    cfg = {**ref.load_config(), **{k: s[k] for k in ("bands", "segmentS", "stepS") if k in s}}
    ids = cdocs.ids(run)
    cid = cid or cdocs.latest(run)
    if not cid or cid not in ids:
        raise RuntimeError(f"collision run {cid or '(none)'} not found; the run needs a collision run to be scored")
    cdoc = cdocs.read_doc(run_id, cid) or {}
    if cdoc.get("status", "done") != "done":
        raise RuntimeError(f"collision {cid} is {cdoc.get('status')}, not done")
    cdir = cdocs.collision_dir(run_id, cid)
    out = runs.run_dir(run_id)
    src_w, src_h, hfov = int(s["srcW"]), int(s["srcH"]), float(s["hfovDeg"])
    lens = collisions.lens_of({"lens": s["lens"]}) if s.get("lens") else None  # v26.5.2 (phone references)

    # the run's keyframes: the reference's, inside the run's range
    start, end = float(req["start"]), float(req["end"])
    sel = np.flatnonzero((t_all >= start - 1e-6) & (t_all <= end + 1e-6))
    if not len(sel):
        raise RuntimeError("the library reference has no keyframe inside the run's range")
    t_kf, xy, heading = t_all[sel], xy_all[sel], head_all[sel]
    t_rel = t_kf - t_all[0]  # segments begin at multiples of ``stepS`` from the reference's start

    with np.load(out / "grids.npz") as z:
        grids, grid_t = z["grids"], np.asarray(z["t"], dtype=np.float64)
    gh, gw = grids.shape[1:]
    hazards: dict[str, Any] | None = None
    if (cdir / "hazards.json").exists():
        hazards = json.loads((cdir / "hazards.json").read_text())
    wm: dict[str, Arr] | None = None
    if (cdir / "worldmap.npz").exists():
        with np.load(cdir / "worldmap.npz") as z:
            wm = {k: z[k] for k in ("classes", "t", "pose", "cellM", "origin")}
    depth_npz: dict[str, Any] | None = None
    depth_kind: str | None = None
    if (out / "depth.npz").exists():
        with np.load(out / "depth.npz") as z:
            depth_npz = {"t": np.asarray(z["t"], dtype=np.float64), "depth": z["depth"], "units": str(z["units"])}
            depth_kind = str(z["kind"]) if "kind" in z.files else "z"
    wcfg, kind_lut = _kind_lut(run, cdoc)
    wmx, wmy = ref.rectify_map_geom(src_w, src_h, hfov, wgeom, clamp=False, lens=lens)
    valid_work, gx_map, gy_map = _work_maps(wmx, wmy, src_w, src_h, gw, gh)
    kinds = [_class_kinds(grids, grid_t, float(t), kind_lut, gy_map, gx_map, valid_work) for t in t_kf]

    bands = [float(v) for v in cfg["bands"]]
    seg, step = float(cfg["segmentS"]), float(cfg["stepS"])
    lab_vs_ref: dict[str, Any] | None = None
    map_doc: dict[str, Any] = {"bands": []}
    map_refined: dict[str, Any] | None = None
    if wm is not None and len(wm["t"]):
        lab_vs_ref, _ = _lab_vs_ref(wm, t_kf, t_rel, xy, heading, seg, step)
        map_doc = _map_scores(wm, wcfg, kind_lut, hind, t_kf, xy, heading, bands)
        if (cdir / "birdseye.npz").exists():  # v26.4.5: the refiner layer, scored on the same cells
            with np.load(cdir / "birdseye.npz") as z:
                refined = z["kind"]
            if len(refined) == len(wm["t"]):
                map_refined = _map_scores(wm, wcfg, kind_lut, hind, t_kf, xy, heading, bands, lab_kinds=refined)
    rngs, geo = list(ref_rng[sel]), (src_w, src_h, hfov, wgeom, lens)
    depth_doc = _depth_scores(depth_npz, hazards, rngs, kinds, valid_work, geo, t_kf, bands, bias=True)
    # z-depth is compared as the build does (``depth``) and as a ray range
    # (``depthRange``); a range map is the same twice
    depth_range = (
        _depth_scores(depth_npz, hazards, rngs, kinds, valid_work, geo, t_kf, bands, to_range=True, bias=True)
        if depth_kind == "z"
        else depth_doc
    )
    result: dict[str, Any] = {
        "recording": recording,
        "runId": run_id,
        "cid": cid,
        "referenceRunId": doc.get("runId"),
        "depthKind": depth_kind,
        "metrics": {"pose": {"labVsRef": lab_vs_ref}, "map": map_doc, "depth": depth_doc, "depthRange": depth_range},
    }
    if map_refined is not None:  # v26.4.5: the same band rows for the refiner layer (only when birdseye.npz exists)
        result["metrics"]["mapRefined"] = map_refined
    util._write_json(out / "reference-score.json", result)
    return result
