"""The bird's-eye refiner layer of a collision run (v26.4.5, S2): ``collisions/<cid>/birdseye.npz`` (CPU torch).

``birdseye_pass(run_id, cid)`` runs the small top-down network of ``tools/birdseye/model.py`` on every world-map
frame of the run's collision run (causal: ``engine.birdseye.stack_frames`` reads only frames <= i, the same code that
built the training set) and stores, per frame, ``kind`` ``(N, 200, 200)`` uint8 (255 unknown / 1 surface / 2 object,
the coding of the reference score), ``pObject`` and ``pKnown`` (uint8 = 255 x probability) and ``t``. It never touches
the GPU queue. The layer is shown in the World map panel and scored (``mapRefined``); the collision pass does not read
it. It runs after the world-map pass when the weights exist (``HACKEYE_BIRDSEYE_WEIGHTS``, default
``/models/BirdsEye-HackEye26.4-736.pt``); ``birdseye_phase`` is that call and never raises (a failure is logged, the
run stays as it was).
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np

from lab.store import runs, util

DEFAULT_WEIGHTS = "/models/BirdsEye-HackEye26.4-736.pt"
BATCH = 8
_TOOLS = Path(__file__).resolve().parents[2] / "tools"
_cache: dict[str, Any] = {}


def birdseye_weights_path() -> Path:
    return Path(os.environ.get("HACKEYE_BIRDSEYE_WEIGHTS") or DEFAULT_WEIGHTS)


def birdseye_path(run_id: str, cid: str) -> Path:
    from lab import collisions

    return Path(collisions.collision_dir(run_id, cid)) / "birdseye.npz"


def _model(path: Path) -> tuple[Any, dict[str, Any], Any]:
    """``(net, thresholds, birdseye.model module)`` of the weights file, cached by path and mtime (CPU)."""
    if str(_TOOLS) not in sys.path:
        sys.path.insert(0, str(_TOOLS))
    from birdseye import model as bm

    key = f"{path}:{path.stat().st_mtime_ns}"
    if _cache.get("key") != key:
        net, thr = bm.load_checkpoint(path, "cpu")
        _cache.update(key=key, net=net, thr=thr)
    return _cache["net"], _cache["thr"], bm


def birdseye_pass(run_id: str, cid: str | None = None, job: Any = None) -> dict[str, Any]:
    """(Re)build ``birdseye.npz`` of collision run ``cid`` (default the latest) from its worldmap.npz. Raises
    FileNotFoundError when the weights or the world map are missing."""
    import torch

    from engine import birdseye as be
    from engine import reference as ref
    from lab import collisions
    from lab.stages import reference as stage_ref

    wpath = birdseye_weights_path()
    if not wpath.exists():
        raise FileNotFoundError(f"birdseye weights {wpath}")
    doc = runs.get_run(run_id)
    cid = collisions.resolve(doc, cid)
    cdir = Path(collisions.collision_dir(run_id, cid))
    if not (cdir / "worldmap.npz").exists():
        raise FileNotFoundError("worldmap.npz")
    cdoc = collisions.read_doc(run_id, cid) or {}
    _, lut = stage_ref._kind_lut(doc, cdoc)
    with np.load(cdir / "worldmap.npz") as z:
        wm = {k: z[k] for k in ("classes", "conf", "surface", "object", "t", "pose", "cellM", "origin")}
    net, thr, bm = _model(wpath)
    n, h, w = wm["classes"].shape
    oc, orow = (int(v) for v in wm["origin"])
    fwd, _ = ref.ego_grid(h, w, oc, orow, float(wm["cellM"]))
    kind = np.empty((n, h, w), dtype=np.uint8)
    p_obj = np.empty((n, h, w), dtype=np.uint8)
    p_known = np.empty((n, h, w), dtype=np.uint8)
    t0 = time.perf_counter()
    with torch.no_grad():
        for i0 in range(0, n, BATCH):
            idx = range(i0, min(i0 + BATCH, n))
            x = np.stack([be.quantize(be.stack_frames(wm, i, lut=lut)) for i in idx])
            pk, po = (a.numpy() for a in bm.probabilities(net(bm.to_input(torch.from_numpy(x)))))
            kind[i0 : i0 + len(x)] = bm.decide(pk, po, fwd, thr)
            p_obj[i0 : i0 + len(x)] = np.rint(po * 255).astype(np.uint8)
            p_known[i0 : i0 + len(x)] = np.rint(pk * 255).astype(np.uint8)
            if job is not None:
                job.report(job.progress)  # only the cancel check: the share of the progress belongs to the passes
    elapsed = round(time.perf_counter() - t0, 3)
    tmp = cdir / "birdseye.tmp.npz"
    np.savez_compressed(tmp, kind=kind, pObject=p_obj, pKnown=p_known, t=wm["t"], weights=np.array(wpath.name))
    os.replace(tmp, cdir / "birdseye.npz")
    util._log(f"run {run_id}: birdseye pass {cid} {n} frames {elapsed:.2f}s")
    ms = round(elapsed / max(n, 1) * 1000, 2)
    return {"frames": int(n), "elapsedSeconds": elapsed, "msMean": ms, "weights": wpath.name}


def birdseye_phase(run_id: str, cid: str, job: Any = None) -> None:
    """The job phase after the world-map pass: a no-op without weights, a failure is logged (cancellation passes)."""
    from lab.store import errors

    if not birdseye_weights_path().exists():
        return
    try:
        birdseye_pass(run_id, cid, job=job)
    except errors._Cancelled:
        raise
    except Exception as exc:
        util._log(f"run {run_id}: birdseye pass failed: {exc!r}")
