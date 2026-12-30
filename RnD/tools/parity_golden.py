"""Golden corpus of the Lab default workflow for the device parity tests (``common/docs/device-parity.md`` section 2).

``capture`` cuts three windows out of the first 450 s of a recording's default ``hkm`` Lab run (the ones with the most
speech + beeps), writes every input of the collision pass for each window and mode (``lidar`` / ``nolidar``), runs the
pass on those stored inputs in a deterministic CPU worker (``tools/equivalence.py`` setup: spawned process, one
thread, fixed seeds), and dumps what each stage wrote after it ran (``stages/<stage>.jsonl``) with the run's
``events.json`` / ``hazards.json``. It also writes the full 0-450 s replay (no per-stage dumps) outside git.
``verify`` re-runs the pass from the stored inputs in a fresh worker and requires every dumped file to match byte for
byte. Run inside the rnd image from ``RnD/`` (GPU only for the model frames of ``capture``)::

    docker compose run --rm -v ~/media/hackeye/parity:/parity --entrypoint python rnd \
        tools/parity_golden.py capture --full-out /parity
    docker compose run --rm --entrypoint python rnd tools/parity_golden.py verify [--case <name>] [--full /parity]

Layout of one case: ``common/fixtures/parity/README.md``.
"""

# ruff: noqa: E501
from __future__ import annotations

import argparse
import dataclasses
import hashlib
import json
import math
import multiprocessing
import shutil
import sys
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import numpy as np

if TYPE_CHECKING:
    from collections.abc import Callable

    import numpy.typing as npt

RND = Path(__file__).resolve().parents[1]
for _p in (str(Path(__file__).resolve().parent), str(RND / "src"), str(RND)):
    if _p not in sys.path:
        sys.path.insert(0, _p)
import equivalence  # noqa: E402  (tools/equivalence.py: the determinism setup, reused)

Json = Any

FORMAT = 1
MODES = ("lidar", "nolidar")
WINDOW_S = 12.0  # contract: 40 s; shortened to keep the in-git corpus under 60 MB (README)
STAGE_STRIDE = 4  # stage dumps of every 4th analysed frame (the pass itself runs every frame)
N_WINDOWS = 3
SEARCH_END_S = 450.0
FRAME_COUNT = 4  # frames/seg and frames/depth: the first frames of the first window (contract: 12 of each window)
SAME_MIN_CHARS = 256  # a value this long that equals one dumped earlier in the frame is {"$same": "<stage>.<attr>"}
BIG_ARRAY = 64  # arrays with at least this many elements are digests in the stage dumps (contract: 4096, see README)
LIDAR_MAX_GAP_S = 0.070
MOTION_COLUMNS = ("dx", "dy", "resid", "foe")
SENSOR_MARGIN_BEFORE_S = 10.0
SENSOR_MARGIN_AFTER_S = 2.0
MOTION_MARGIN_S = 0.5
LIDAR_MARGIN_S = 1.0
# sensor arrays: the array whose rows are timed by another array (default: ``<key>_t``)
SENSOR_TIME_KEY = {
    "q": "gyro_t",
    "game_q": "game_q_t",
    "gps_fix": "gps_t",
    "gps_dop": "gps_t",
    "gps_utc": "gps_t",
    "frame_K": "frame_t",
    "arpose": "arpose_t",
    "arpose_tracking": "arpose_t",
}
# sensor entries left out of a case: nothing the frozen config reads (``planes`` = the ARKit plane anchors, 2.6 MB on a walk;
# only ``depth.cameraHeight.source`` "arkit-plane" / "auto" reads them, the frozen config's is "lidar")
SENSOR_LEFT_OUT = ("planes",)


def common_dir() -> Path:
    from engine.core.paths import find_common_dir

    return Path(find_common_dir())


def fixtures_dir() -> Path:
    return common_dir() / "fixtures" / "parity"


# --- canonical values ---------------------------------------------------------------------------------------------


class Skip(Exception):
    """An attribute value with no stable canonical form (callable, engine object); the message is the reason."""


def _float(v: float) -> float | str:
    """A float as JSON: finite values at full float64 precision; NaN / infinities as the strings Swift's
    ``nonConformingFloatDecodingStrategy.convertFromString`` takes."""
    if math.isfinite(v):
        return float(v)
    return "NaN" if math.isnan(v) else ("Infinity" if v > 0 else "-Infinity")


def _fix_floats(x: Any) -> Any:
    if isinstance(x, list):
        return [_fix_floats(e) for e in x]
    if isinstance(x, float):
        return _float(x)
    return x


def array_json(a: npt.NDArray[Any]) -> Any:
    """An array as nested lists (non-finite floats as strings)."""
    out = a.tolist()
    if a.dtype.kind == "f" and not bool(np.isfinite(a).all()):
        out = _fix_floats(out)
    return out


def digest(a: npt.NDArray[Any]) -> dict[str, Any]:
    """The digest of an array too big to store: shape, dtype, mean / min / max (NaN-aware), sha256 of the bytes."""
    stats: dict[str, Any] = {"mean": None, "min": None, "max": None}
    if a.size and a.dtype.kind in "fiub":
        v = a.astype(np.float64) if a.dtype.kind != "f" else a
        if a.dtype.kind != "f" or bool(np.isfinite(v).any()):
            fin = v[np.isfinite(v)]
            stats = {
                "mean": _float(float(fin.mean())),
                "min": _float(float(fin.min())),
                "max": _float(float(fin.max())),
            }
    return {
        "shape": list(a.shape),
        "dtype": str(a.dtype),
        **stats,
        "sha256": hashlib.sha256(np.ascontiguousarray(a).tobytes()).hexdigest(),
    }


def canon(v: Any) -> Any:
    """The canonical value of ``v`` (contract section 2.1): dataclasses become dicts of their fields, arrays below
    ``BIG_ARRAY`` elements become lists and bigger ones a digest, floats keep their full precision, sets become sorted
    lists. Raises ``Skip`` for a value with no stable form."""
    if v is None or isinstance(v, (bool, str)):
        return v
    if isinstance(v, (int, np.integer)):
        return int(v)
    if isinstance(v, (float, np.floating)):
        return _float(float(v))
    if isinstance(v, np.ndarray):
        if v.dtype.kind not in "fiub":
            raise Skip(f"array of dtype {v.dtype}")
        return array_json(v) if v.size < BIG_ARRAY else digest(v)
    if dataclasses.is_dataclass(v) and not isinstance(v, type):
        return {f.name: canon(getattr(v, f.name)) for f in dataclasses.fields(v)}
    if isinstance(v, dict):
        return {_key(k): canon(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [canon(x) for x in v]
    if isinstance(v, (set, frozenset)):
        items = [canon(x) for x in v]
        return sorted(items, key=lambda x: json.dumps(x, sort_keys=True, ensure_ascii=False))
    if isinstance(v, slice):
        return {"slice": [canon(v.start), canon(v.stop), canon(v.step)]}
    if callable(v):
        raise Skip(f"callable {type(v).__name__}")
    raise Skip(f"engine object {type(v).__module__}.{type(v).__name__}")


def _key(k: Any) -> str:
    if isinstance(k, str):
        return k
    if isinstance(k, (int, np.integer)) and not isinstance(k, bool):
        return str(int(k))
    return json.dumps(canon(k), ensure_ascii=False, separators=(",", ":"))


def dumps(v: Any) -> str:
    """One canonical JSON text (compact, no NaN tokens)."""
    return json.dumps(v, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def sha256_text(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


# --- source: the Lab run ------------------------------------------------------------------------------------------


@dataclass
class Source:
    """Everything the collision pass of a stored Lab run reads, for the whole run."""

    run_id: str
    rec_id: str
    run: dict[str, Any]
    rec: dict[str, Any]
    grids: npt.NDArray[Any]
    times: npt.NDArray[Any]
    depth: npt.NDArray[Any]
    units: str
    anchor: str
    motion: dict[str, npt.NDArray[Any]]
    sensors: dict[str, Any]
    stored: dict[str, Any]
    side: str
    header_hfov: float | None
    lidar_reader: Any


def load_source(run_id: str) -> Source:
    from engine.egosignals import iphone
    from lab import recordings
    from lab.stages import collision as stage_collision
    from lab.stages import lidar as stage_lidar
    from lab.store import constants, runs

    run = runs.get_run(run_id)
    if run is None:
        raise SystemExit(f"run {run_id} not found")
    rec_id = run["request"]["recording"]
    rec = recordings.get_recording(rec_id) or {}
    out = Path(runs.run_dir(run_id))
    with np.load(out / "grids.npz") as z:
        grids, times = z["grids"], z["t"]
    with np.load(out / "depth.npz") as z:
        depth = z["depth"]
        units = str(z["units"])
        anchor = str(z["anchor"])
    if anchor not in ("plane-lidar",) or units != "metric":
        raise SystemExit(f"run {run_id}: depth units {units!r} anchor {anchor!r} is not a default hkm run")
    with np.load(out / "motion.npz") as z:
        motion = {k: z[k] for k in z.files}
    sens = recordings.sensors_for(rec_id)
    if sens is None:
        raise SystemExit(f"recording {rec_id} has no telemetry")
    lens_t = stage_collision.lens_times_for(
        out
    )  # v26.7.0: the phone's lens = the K of its frames up to the first analysed one
    if lens_t is not None:
        sens = iphone.lens_of_frames(sens, lens_t) or sens
    stored = recordings.get_settings(rec_id, "chest")
    side = str(run["request"].get("side") or stored["cameraSide"])
    del constants
    return Source(
        run_id=run_id,
        rec_id=rec_id,
        run=run,
        rec=rec,
        grids=grids,
        times=times,
        depth=depth,
        units=units,
        anchor=anchor,
        motion=motion,
        sensors=sens,
        stored=stored,
        side=side,
        header_hfov=(rec.get("headerDefaults") or {}).get("hfovDeg"),
        lidar_reader=stage_lidar.open_reader(rec),
    )


def pick_windows(
    events: list[dict[str, Any]], n: int, length: float, hi: float, lo: float = 0.0
) -> list[tuple[float, float, int]]:
    """The ``n`` non-overlapping ``length``-second windows inside ``lo``..``hi`` with the most speech + beeps events
    (whole-second starts; ties go to the earlier window), as ``(t0, t1, count)`` in time order."""
    ts = np.array([float(e["t"]) for e in events if e.get("type") in ("speech", "beeps")], np.float64)
    starts = np.arange(lo, hi - length + 1e-9, 1.0)
    counts = [int(((ts >= t0) & (ts < t0 + length)).sum()) for t0 in starts]
    chosen: list[tuple[float, float, int]] = []
    for k in sorted(range(len(starts)), key=lambda k: (-counts[k], starts[k])):
        t0 = float(starts[k])
        if all(t0 + length <= a or t0 >= b for a, b, _ in chosen):
            chosen.append((t0, t0 + length, counts[k]))
        if len(chosen) == n:
            break
    return sorted(chosen)


# --- the inputs of one case ---------------------------------------------------------------------------------------


@dataclass
class LidarInputs:
    """The LiDAR provider of a case: one virtual record per analysed frame the provider answers (``video_t`` = the frame time,
    ``record`` = the frame's index in ``times``) and the grid it returns (``row`` into ``grids``)."""

    record: npt.NDArray[Any]
    video_t: npt.NDArray[Any]
    row: npt.NDArray[Any]
    grids: npt.NDArray[Any]  # float32 [u, h, w], NaN = no measurement
    max_gap_s: float = LIDAR_MAX_GAP_S
    hold_out: int = 0
    nearest: npt.NDArray[Any] | None = None  # the real record nearest to each virtual record (information only)
    raw: dict[str, Any] = field(default_factory=dict)  # a few raw frames (depth, conf, K) for the to_grid check


@dataclass
class CaseInputs:
    times: npt.NDArray[Any]
    grids: npt.NDArray[Any]
    depth: npt.NDArray[Any]
    motion_t: npt.NDArray[Any]
    motion: npt.NDArray[Any]  # float32 [m, len(MOTION_COLUMNS)]
    sensors: dict[str, Any]
    lidar: LidarInputs | None
    info: dict[str, Any]  # manifest["inputs"]: units, anchor, settings args, header hfov, class names, sounds


def _slice_sensors(sens: dict[str, Any], t0: float, t1: float) -> dict[str, Any]:
    lo, hi = t0 - SENSOR_MARGIN_BEFORE_S, t1 + SENSOR_MARGIN_AFTER_S
    masks: dict[str, npt.NDArray[Any]] = {}
    out: dict[str, Any] = {}
    for k, v in sens.items():
        if k in SENSOR_LEFT_OUT:
            continue
        if not isinstance(v, np.ndarray) or v.ndim == 0:
            out[k] = bool(np.asarray(v)) if isinstance(v, np.ndarray) else v
            continue
        tk = SENSOR_TIME_KEY.get(k, k[:-2] if k.endswith("_t") else f"{k}_t")
        tk = k if k.endswith("_t") else tk
        if tk not in sens:
            raise SystemExit(f"sensor array {k!r} has no time array {tk!r}")
        if tk not in masks:
            t = np.asarray(sens[tk], np.float64)
            masks[tk] = (t >= lo) & (t <= hi)
        if len(sens[tk]) != len(v):
            raise SystemExit(f"sensor array {k!r}: {len(v)} rows, time array {tk!r}: {len(sens[tk])}")
        out[k] = v[masks[tk]]
    return out


def _lidar_inputs(src: Source, times: npt.NDArray[Any], t0: float, t1: float, depth_hw: tuple[int, int]) -> LidarInputs:
    """The provider of the case (v26.7.0): the Lab's ``lab.stages.collision.lidar_provider`` answer for each analysed frame
    (the time-weighted mean of the two records around the frame: ``lidar.bin`` keeps every 2nd depth frame, so no record sits at
    an analysed frame), stored as one *virtual record* per frame (``videoT`` = the frame time, ``row`` = its grid). The stored
    provider (``StoredLidar``) is unchanged: the nearest record within ``maxGapS`` of the frame time is the frame's own grid."""
    from lab.stages import collision as stage_collision
    from lab.stages import lidar as stage_lidar

    rd = src.lidar_reader
    provider = stage_collision.lidar_provider(src.rec, depth_hw)
    if provider is None:
        raise SystemExit(f"recording {src.rec_id} has no LiDAR")
    vt = np.asarray(rd.video_t, np.float64)
    frames, nearest, grids = [], [], []
    for i, t in enumerate(times):
        g = provider(float(t))
        if g is None:
            continue
        k = rd.at_video_t(float(t))
        frames.append(i)
        nearest.append(-1 if k is None else int(k))
        grids.append(np.asarray(g, np.float32))
    raw_depth, raw_conf, raw_k = [], [], []
    for k in sorted({k for k in nearest if k >= 0})[
        :FRAME_COUNT
    ]:  # the first real records the frames used: to_grid check
        d, c, fx, fy, cx, cy = rd.read(k)
        raw_depth.append(d.astype(np.float16))
        if c is not None:
            raw_conf.append(c)
        raw_k.append(
            {
                "record": k,
                "videoT": float(vt[k]),
                "w": int(d.shape[1]),
                "h": int(d.shape[0]),
                "fx": fx,
                "fy": fy,
                "cx": cx,
                "cy": cy,
            }
        )
    del stage_lidar
    n = len(frames)
    return LidarInputs(
        record=np.asarray(frames, np.int64),  # virtual record id = the analysed frame's index in times.npy
        video_t=np.asarray(times, np.float64)[frames] if n else np.zeros(0),
        row=np.arange(n, dtype=np.int64),
        grids=np.stack(grids) if n else np.zeros((0, *depth_hw), np.float32),
        nearest=np.asarray(nearest, np.int64),
        raw={
            "depth": np.stack(raw_depth) if raw_depth else None,
            "conf": np.stack(raw_conf) if raw_conf else None,
            "K": raw_k,
        },
    )


def slice_inputs(src: Source, t0: float, t1: float, class_names: list[str], sounds: dict[str, Any]) -> CaseInputs:
    """The inputs of the window ``[t0, t1)`` of the source run (frames, depth, motion, sensors, LiDAR)."""
    sel = np.nonzero((src.times >= t0) & (src.times < t1))[0]
    times = src.times[sel]
    mt = src.motion["t"]
    msel = (mt >= t0 - MOTION_MARGIN_S) & (mt <= t1 + MOTION_MARGIN_S)
    cols = [np.asarray(src.motion[c], np.float32)[msel] for c in MOTION_COLUMNS]
    depth = src.depth[sel]
    lidar = _lidar_inputs(src, times, t0, t1, (depth.shape[-2], depth.shape[-1])) if src.lidar_reader else None
    st = src.stored
    return CaseInputs(
        times=times,
        grids=src.grids[sel],
        depth=depth,
        motion_t=np.asarray(mt, np.float64)[msel],
        motion=np.stack(cols, axis=1),
        sensors=_slice_sensors(src.sensors, t0, t1),
        lidar=lidar,
        info={
            "units": src.units,
            "anchor": src.anchor,
            "classNames": class_names,
            "srcW": int(src.run["srcW"]),
            "srcH": int(src.run["srcH"]),
            "headerHfovDeg": src.header_hfov,
            "side": src.side,
            "settings": {  # collision.resolve_settings arguments (the recording's stored settings)
                "mount": st["mount"],
                "hfov_deg": st["hfovDeg"],
                "camera_height_m": st["cameraHeightM"],
                "step_length_m": st["stepLengthM"],
                "distance_source": st["distanceSource"],
                "user_height_m": st["userHeightM"],
                "camera_location": st["cameraLocation"],
                "camera_side": src.side,
                "object_distance": st["objectDistance"],
                "use_horizon": st["useHorizon"],
            },
            "sounds": sounds,
        },
    )


# --- writing and reading a case -----------------------------------------------------------------------------------


def _save_npy(path: Path, a: npt.NDArray[Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    np.save(path, np.ascontiguousarray(a), allow_pickle=False)


def _write_json(path: Path, doc: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(dumps(doc) + "\n", encoding="utf-8")


FLOAT32_SENSORS = (
    "arpose",
)  # v26.7.1: float32 on the phone (``simd_float4x4``), stored as the shortest float32 decimals


def f32_json(a: npt.NDArray[Any]) -> Any:
    """An array of float32-exact values as nested lists of the shortest float32 decimal (what the phone records)."""
    return _f32_nested(np.asarray(a, np.float32))


def _f32_nested(a: npt.NDArray[Any]) -> Any:
    if a.ndim == 0:
        return float(str(a))
    return [_f32_nested(x) for x in a]


def _sensors_json(sens: dict[str, Any]) -> dict[str, Any]:
    return {
        k: (f32_json(v) if k in FLOAT32_SENSORS else array_json(v)) if isinstance(v, np.ndarray) else v
        for k, v in sens.items()
    }


def write_inputs(case: Path, c: CaseInputs) -> None:
    inp = case / "inputs"
    _save_npy(inp / "times.npy", c.times.astype(np.float64))
    _save_npy(inp / "grids.npy", c.grids.astype(np.uint8))
    _save_npy(inp / "depth.npy", c.depth.astype(np.float16))
    _save_npy(inp / "motion.npy", c.motion.astype(np.float32))
    _write_json(inp / "motion.json", {"columns": list(MOTION_COLUMNS), "t": array_json(c.motion_t)})
    _write_json(inp / "sensors.json", _sensors_json(c.sensors))
    if c.lidar is not None:
        write_lidar(inp, c.lidar)


def write_lidar(inp: Path, ld: LidarInputs) -> None:
    lid = inp / "lidar"
    _save_npy(lid / "grids.npy", ld.grids)
    _write_json(
        lid / "index.json",
        {
            "record": ld.record.tolist(),
            "videoT": array_json(ld.video_t),
            "row": ld.row.tolist(),
            "maxGapS": ld.max_gap_s,
            "holdOut": ld.hold_out,
            "grid": list(ld.grids.shape[1:]),
            "nearestRecord": [] if ld.nearest is None else ld.nearest.tolist(),
            "rule": "virtual record per analysed frame (record = index in times.npy, videoT = the frame time): the record "
            "nearest to the video time (stable sort of videoT) within maxGapS; row = its entry of grids.npy, the Lab "
            "provider's answer for that frame (the time-weighted mean of the two LiDAR records around the frame; NaN = "
            "no measurement). nearestRecord = the real LiDAR record nearest to the frame (information only)",
        },
    )
    if ld.raw.get("K"):
        _save_npy(lid / "depth.npy", ld.raw["depth"])
        if ld.raw.get("conf") is not None:
            _save_npy(lid / "conf.npy", ld.raw["conf"])
        _write_json(lid / "K.json", ld.raw["K"])


def read_inputs(case: Path, info: dict[str, Any]) -> CaseInputs:
    inp = case / "inputs"
    mj = json.loads((inp / "motion.json").read_text())
    if mj["columns"] != list(MOTION_COLUMNS):
        raise SystemExit(f"{case}: motion columns {mj['columns']}")
    raw = json.loads((inp / "sensors.json").read_text())
    sens: dict[str, Any] = {}
    for k, v in raw.items():
        if isinstance(v, list):
            # v26.7.1: the phone's ARKit poses are float32 (read as float32, then widened)
            sens[k] = (
                np.asarray(v, dtype=np.float32).astype(np.float64)
                if k in FLOAT32_SENSORS
                else np.asarray(v, dtype=np.float64)
            )
        elif isinstance(v, bool):
            sens[k] = np.array(v)
        else:
            sens[k] = v
    lidar = None
    if (inp / "lidar" / "index.json").exists():
        ix = json.loads((inp / "lidar" / "index.json").read_text())
        lidar = LidarInputs(
            record=np.asarray(ix["record"], np.int64),
            video_t=np.asarray(ix["videoT"], np.float64),
            row=np.asarray(ix["row"], np.int64),
            grids=np.load(inp / "lidar" / "grids.npy", allow_pickle=False),
            max_gap_s=float(ix["maxGapS"]),
            hold_out=int(ix["holdOut"]),
            nearest=np.asarray(ix["nearestRecord"], np.int64) if ix.get("nearestRecord") else None,
        )
    return CaseInputs(
        times=np.load(inp / "times.npy", allow_pickle=False),
        grids=np.load(inp / "grids.npy", allow_pickle=False),
        depth=np.load(inp / "depth.npy", allow_pickle=False),
        motion_t=np.asarray(mj["t"], np.float64),
        motion=np.load(inp / "motion.npy", allow_pickle=False),
        sensors=sens,
        lidar=lidar,
        info=info,
    )


class StoredLidar:
    """The LiDAR provider (``t -> grid | None``) of a stored case: ``lab.stages.collision.lidar_provider`` over the
    stored index and grids (same nearest-record rule, same one-entry cache)."""

    def __init__(self, ld: LidarInputs) -> None:
        self.ld = ld
        self.order = np.argsort(ld.video_t, kind="stable")
        self.sorted_t = ld.video_t[self.order]
        self.cache: dict[int, npt.NDArray[Any]] = {}

    def __call__(self, t: float) -> npt.NDArray[Any] | None:
        s = self.sorted_t
        if not len(s):
            return None
        j = int(np.searchsorted(s, float(t)))
        cand = [c for c in (j - 1, j) if 0 <= c < len(s)]
        best = min(cand, key=lambda c: abs(float(s[c]) - float(t)))
        pos = int(self.order[best])
        if abs(float(s[best]) - float(t)) > self.ld.max_gap_s:
            return None
        k = int(self.ld.record[pos])
        if self.ld.hold_out > 0 and k % self.ld.hold_out == 0:
            return None
        row = int(self.ld.row[pos])
        if row < 0:
            raise KeyError(f"LiDAR record {k} queried at t={t} has no stored grid")
        if k not in self.cache:
            self.cache.clear()
            self.cache[k] = self.ld.grids[row].copy()
        return self.cache[k]


# --- running a case -----------------------------------------------------------------------------------------------


def load_device_config(path: Path) -> dict[str, Any]:
    doc: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return doc


def config_for_mode(device: dict[str, Any], mode: str) -> dict[str, Any]:
    """The collision config of a mode: the frozen config; ``nolidar`` = ``depth.lidar.mode`` "off" (a run override)."""
    import copy

    from lab import collisions

    cfg: dict[str, Any] = copy.deepcopy(device["collision"])
    if mode == "nolidar":
        cfg = collisions.apply_overrides(cfg, {"collision": {"depth.lidar.mode": "off"}}, "collision")
    return cfg


def pipeline_args(c: CaseInputs, device: dict[str, Any], mode: str) -> dict[str, Any]:
    """The ``Pipeline.run`` keyword arguments of stored inputs, built like ``lab.stages.collision.collision_pass``."""
    import collision
    from lab import collisions

    cfg = config_for_mode(device, mode)
    info = c.info
    # the frozen corpus manifests still carry the v26.6.2 ``projection`` key (a pinhole always since v26.6.3)
    settings = collision.resolve_settings(cfg, **{k: v for k, v in info["settings"].items() if k != "projection"})
    k_lens = collisions.source_lens(
        c.sensors,
        settings.hfov_deg,
        c.grids.shape[2],
        c.grids.shape[1],
        header_hfov=info["headerHfovDeg"],
    )
    if k_lens is not None:
        settings = dataclasses.replace(settings, lens=k_lens)
    motion = {"t": c.motion_t}
    for j, name in enumerate(MOTION_COLUMNS):
        motion[name] = np.ascontiguousarray(c.motion[:, j])
    depth = {"t": c.times, "depth": c.depth, "units": info["units"], "anchor": info["anchor"]}
    forced = str((cfg.get("depth") or {}).get("anchor") or "")
    if forced:
        depth["anchor"] = forced
    lid_cfg = (cfg.get("depth") or {}).get("lidar") or {}
    provider = None
    if c.lidar is not None and str(lid_cfg.get("mode", "auto")) != "off":
        provider = StoredLidar(c.lidar)
    args: dict[str, Any] = {
        "grids": c.grids,
        "times": c.times,
        "class_names": info["classNames"],
        "config": cfg,
        "settings": settings,
        "motion": motion,
        "depth": depth,
        "sounds": info["sounds"],
        "worldmap_config": device["worldmap"],
        "sensors": c.sensors,
        "lidar": provider,
    }
    return args


class StageDumper:
    """Wraps every ``Stage.fn`` so that the stage's declared ``writes`` are canonicalised after it ran."""

    def __init__(self, stride: int = 1) -> None:
        self.stride = max(1, stride)
        self.lines: dict[str, list[str]] = {}
        self.skipped: dict[str, str] = {
            "worldtracks._t_wt": "wall-clock timer (time.perf_counter), not part of the result"
        }
        self.frame = -1
        self.seen: dict[str, str] = {}  # canonical text of a big value -> "<stage>.<attr>" of its first dump this frame

    def wrap(self, stages: list[Any]) -> list[Any]:
        from engine.pipeline.state import FrameState

        frame_fields = {f.name for f in dataclasses.fields(FrameState)}
        out = []
        for st in stages:
            if st.writes:
                self.lines[st.name] = []
            out.append(dataclasses.replace(st, fn=self._wrapped(st, frame_fields)))
        return out

    def _wrapped(self, st: Any, frame_fields: set[str]) -> Callable[[Any, Any], None]:
        def run(s: Any, f: Any) -> None:
            st.fn(s, f)
            if not st.writes or int(f.i) % self.stride:
                return
            if f.i != self.frame:
                self.frame, self.seen = f.i, {}
            writes: dict[str, Any] = {}
            for attr in st.writes:
                key = f"{st.name}.{attr}"
                if key in self.skipped:
                    continue
                try:
                    val = canon(getattr(f if attr in frame_fields else s, attr))
                except Skip as exc:
                    self.skipped[key] = str(exc)
                    continue
                text = dumps(val)
                if len(text) >= SAME_MIN_CHARS and text in self.seen:  # an identical big value was dumped earlier
                    val = {"$same": self.seen[text]}
                elif len(text) >= SAME_MIN_CHARS:
                    self.seen[text] = key
                writes[attr] = val
            self.lines[st.name].append(dumps({"i": int(f.i), "t": _float(float(f.t)), "writes": writes}))

        return run


def run_case(case_dir: str, device_path: str, out_dir: str, dump: bool) -> dict[str, Any]:
    """Worker entry: load the stored inputs of ``case_dir``, run the pass with the frozen config, write the stage
    dumps (``dump``), ``events.json`` and ``hazards.json`` to ``out_dir``. Returns a summary."""
    equivalence._seed()
    from engine.pipeline.pipeline import Pipeline
    from engine.pipeline.stages import STAGES

    case, out = Path(case_dir), Path(out_dir)
    man = json.loads((case / "manifest.json").read_text())
    device = load_device_config(Path(device_path))
    src_dir = case.parent / man["inputsFrom"] if man.get("inputsFrom") else case
    c = read_inputs(src_dir, man["inputs"])
    dumper = StageDumper(int(man.get("stageStride", 1)))
    pipe = Pipeline(dumper.wrap(list(STAGES)) if dump else list(STAGES))
    t0 = time.perf_counter()
    hazards, events = pipe.run(**pipeline_args(c, device, man["mode"]))
    elapsed = time.perf_counter() - t0
    hz, ev = canon(hazards), canon(events)
    _write_json(out / "events.json", ev)
    _write_json(out / "hazards.json", hz)
    sizes: dict[str, int] = {}
    if dump:
        for name, lines in dumper.lines.items():
            p = out / "stages" / f"{name}.jsonl"
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("".join(ln + "\n" for ln in lines), encoding="utf-8")
            sizes[name] = p.stat().st_size
    return {
        "frames": len(c.times),
        "seconds": round(elapsed, 2),
        "skipped": dumper.skipped,
        "stageBytes": sizes,
        "stages": [{"name": st.name, "reads": list(st.reads), "writes": list(st.writes)} for st in STAGES],
        "events": len(ev["events"]),
    }


def _pool() -> ProcessPoolExecutor:
    return ProcessPoolExecutor(
        max_workers=1, mp_context=multiprocessing.get_context("spawn"), initializer=equivalence.setup_worker
    )


# --- model frames (S1) --------------------------------------------------------------------------------------------


def write_model_frames(src: Source, times: npt.NDArray[Any], case: Path, n: int, device: str = "gpu") -> dict[str, Any]:
    """``frames/seg`` and ``frames/depth`` of the first ``n`` analysed frames: the model inputs as PNG and
    ``expected.npz`` with the raw outputs (what a Swift front end is checked against). Uses the Lab's model cache, the
    Lab's frame reader and its camera conditioning, on the GPU. Returns agreement figures against the stored run."""
    import cv2
    import torch

    from engine.infer.depth import hkm
    from lab.stages.depthcond import HkmCamera
    from lab.stages.frames import _FrameReader
    from lab.stages.models import _ModelCache
    from lab.store import constants
    from letterbox import letterbox_with_meta
    from profiles import resolve_input_spec
    from segmentation import grid_from_semantic_mask

    req, rec = src.run["request"], src.rec
    cache = _ModelCache()
    model = cache.get(req["model"], device)
    dmodel = cache.get_depth("hkm", device)
    cam = HkmCamera(rec, "imu")
    reader = _FrameReader(rec, frame_times=src.sensors.get("frame_t"))
    spec = resolve_input_spec(int(rec["width"]), int(rec["height"]), "736p", None, None)
    grid_h = round(constants.GRID_W * int(rec["height"]) / int(rec["width"]))
    seg_in, seg_ids, seg_grid = [], [], []
    d_in, d_cond, d_cam, d_net, d_m, d_store = [], [], [], [], [], []
    mod = dmodel.hkm.mod
    try:
        for i in range(n):
            t = float(times[i])
            got = reader.read(t)
            if got is None or abs(got[0] - t) > 1e-9:
                raise SystemExit(f"frame at t={t} not read (got {None if got is None else got[0]})")
            rgb = cv2.cvtColor(got[1], cv2.COLOR_BGR2RGB)
            # segmentation, as lab.stages.inference does it
            lb, meta = letterbox_with_meta(rgb, spec.dst_w, spec.dst_h, cv2.INTER_AREA)
            ids = np.asarray(model.predict_class_grid(lb, spec.dst_w, spec.dst_h))
            g = grid_from_semantic_mask(ids, meta).class_ids
            y0, y1 = round(meta.pad_y), round(meta.pad_y + meta.src_h * meta.scale)
            x0, x1 = round(meta.pad_x), round(meta.pad_x + meta.src_w * meta.scale)
            crop = g[y0:y1, x0:x1].astype(np.uint8)
            seg_in.append(lb)
            seg_ids.append(ids.astype(np.uint8))
            seg_grid.append(cv2.resize(crop, (constants.GRID_W, grid_h), interpolation=cv2.INTER_NEAREST))
            # depth, as HkmDepth.predict does it (the net output is kept)
            camd = cam.at(t)
            img = hkm.prepare_input(rgb)
            pitch = 0.0 if camd["pitch_deg"] is None else camd["pitch_deg"]
            cond = mod.cond_features(float(cast("float", camd["height_m"])), pitch)
            x = torch.from_numpy(img).to(dmodel.device).permute(2, 0, 1).unsqueeze(0).float() / 255.0
            with torch.inference_mode():
                out = dmodel.hkm.net(x, cond.reshape(1, -1).to(dmodel.device))
            fx, fy = cast("float", camd["fx"]), cast("float", camd["fy"])
            scale = hkm.canonical_scale(fx, fy, (rgb.shape[1], rgb.shape[0]))
            net = out[0, 0].float().cpu().numpy().astype(np.float32)
            metres = (torch.exp(out[0, 0].float()) * scale).cpu().numpy().astype(np.float32)
            ref = dmodel.predict(rgb, **camd)[0]
            if not np.array_equal(ref, metres):
                raise SystemExit(f"frame {i}: the network output does not reproduce DepthModel.predict")
            small = cv2.resize(metres, (constants.DEPTH_W, constants.DEPTH_H), interpolation=cv2.INTER_AREA)
            small[~np.isfinite(small) | (small <= 0)] = np.nan
            d_in.append(img)
            d_cond.append(cond.numpy().astype(np.float32))
            d_cam.append(
                [camd["fx"], camd["fy"], camd["height_m"], np.nan if camd["pitch_deg"] is None else camd["pitch_deg"]]
            )
            d_net.append(net)
            d_m.append(metres)
            d_store.append(np.clip(small, constants.DEPTH_MIN_M, constants.DEPTH_MAX_M).astype(np.float16))
    finally:
        reader.close()
        cache.release()
    for i in range(n):
        png = [cv2.IMWRITE_PNG_COMPRESSION, 9]
        cv2.imwrite(str(case / "frames" / "seg" / f"{i}.png"), cv2.cvtColor(seg_in[i], cv2.COLOR_RGB2BGR), png)
        cv2.imwrite(str(case / "frames" / "depth" / f"{i}.png"), cv2.cvtColor(d_in[i], cv2.COLOR_RGB2BGR), png)
    seg_dir, dep_dir = case / "frames" / "seg", case / "frames" / "depth"
    np.savez_compressed(
        seg_dir / "expected.npz", classIds=np.stack(seg_ids), grid=np.stack(seg_grid), times=np.asarray(times[:n])
    )
    np.savez_compressed(
        dep_dir / "expected.npz",
        cond=np.stack(d_cond),
        camera=np.asarray(d_cam, np.float64),  # fx, fy, heightM, pitchDeg (NaN = none), pixels of the source frame
        net=np.stack(d_net),
        metres=np.stack(d_m),
        stored=np.stack(d_store),
        times=np.asarray(times[:n]),
    )
    return {"frames": n}


def _frame_dirs(case: Path) -> None:
    (case / "frames" / "seg").mkdir(parents=True, exist_ok=True)
    (case / "frames" / "depth").mkdir(parents=True, exist_ok=True)


# --- capture / verify ---------------------------------------------------------------------------------------------


def _runner_keys() -> dict[str, bool]:
    """The runner switches the pass ran with: ``CausalRunner``'s defaults, which are the phone's (the pass passes none)."""
    from engine.core.config import RUNNER_KEYS

    return dict(RUNNER_KEYS)


def _manifest(
    name: str,
    version: str,
    device: dict[str, Any],
    src: Source,
    window: tuple[float, float],
    mode: str,
    c: CaseInputs,
    extra: dict[str, Any],
) -> dict[str, Any]:
    return {
        "format": FORMAT,
        "case": name,
        "recording": src.rec_id,
        "sourceRun": src.run_id,
        "labVersion": version,
        "mode": mode,
        "window": [window[0], window[1]],
        "frames": len(c.times),
        "deviceConfigSha256": device["sha256"],
        "collisionConfigSha256": sha256_text(dumps(config_for_mode(device, mode))),
        "inputs": c.info,
        "lidarRecords": 0 if c.lidar is None else len(c.lidar.record),
        "stageStride": STAGE_STRIDE if not extra.get("full") else 1,
        "canonical": {"listMax": BIG_ARRAY - 1, "sameMinChars": SAME_MIN_CHARS},
        "runner": _runner_keys(),
        **extra,
    }


def _window_name(t0: float, t1: float) -> str:
    return f"t{int(t0):04d}-{int(t1):04d}"


def _dir_bytes(p: Path) -> int:
    return sum(f.stat().st_size for f in p.rglob("*") if f.is_file())


def _run_worker(case: Path, device_path: Path, out: Path, dump: bool) -> dict[str, Any]:
    with _pool() as pool:
        res: dict[str, Any] = pool.submit(run_case, str(case), str(device_path), str(out), dump).result()
    return res


def _device_config(version: str, file: str | None = None) -> tuple[dict[str, Any], Path]:
    """The frozen config of a capture: ``file`` (a name under ``common/config/device``, e.g. the one the app bundles) as it is,
    else ``hkm-<version>.json``, written when missing or out of date."""
    import export_device_config as edc

    if file:
        path = edc.out_path(version).parent / file
        return load_device_config(path), path
    doc = edc.build(version)
    path = edc.out_path(version)
    if not path.exists() or load_device_config(path).get("sha256") != doc["sha256"]:
        edc.write(doc, path)
        print(f"device config written: {path}")
    return load_device_config(path), path


def capture(args: argparse.Namespace) -> int:
    version = args.lab_version or (RND / "VERSION").read_text().strip()
    device, device_path = _device_config(version, args.device_config)
    src = load_source(args.run)
    names = device["inference"]["seg"]["classes"]
    if names != src.run["classNames"]:
        raise SystemExit("the run's class names differ from the device config")
    sounds = device["sounds"]["overrides"]
    from lab.store import runs

    base = Path(runs.run_dir(src.run_id)) / "collisions" / "c1"
    lab_events = json.loads((base / "events.json").read_text())["events"]
    if args.window_start is not None:  # a window given (the 10 fps twin of another run's window)
        a = float(args.window_start)
        ts = np.array([float(e["t"]) for e in lab_events if e.get("type") in ("speech", "beeps")], np.float64)
        windows = [(a, a + args.window_s, int(((ts >= a) & (ts < a + args.window_s)).sum()))]
    else:
        windows = pick_windows(lab_events, args.windows, args.window_s, SEARCH_END_S, args.min_start)
    print("windows:", [(a, b, n) for a, b, n in windows])
    out_root = Path(args.out) if args.out else fixtures_dir()
    prefix = args.prefix
    modes = tuple(args.modes.split(","))
    if out_root.exists():
        for d in out_root.iterdir():
            if d.is_dir() and d.name.startswith(prefix + "t") and "__" in d.name:
                shutil.rmtree(d)
    summary: dict[str, Any] = {"windows": [], "cases": {}}
    for t0, t1, count in windows:
        c = slice_inputs(src, t0, t1, names, sounds)
        for mode in modes:
            name = f"{prefix}{_window_name(t0, t1)}__{mode}"
            case = out_root / name
            extra: dict[str, Any] = {
                "events": count,
                "eventsNote": "speech + beeps of the Lab run in the window (selection score)",
            }
            if args.device_config:
                extra["deviceConfigFile"] = args.device_config
            extra["stageStride"] = args.stage_stride
            if mode == modes[0]:
                write_inputs(case, c)
            else:  # the inputs of the window are the same in every mode: stored once, in the first mode's folder
                extra["inputsFrom"] = f"{prefix}{_window_name(t0, t1)}__{modes[0]}"
            _write_json(case / "manifest.json", _manifest(name, version, device, src, (t0, t1), mode, c, extra))
            if mode == modes[0] and args.frames and (t0, t1) == (windows[0][0], windows[0][1]):
                _frame_dirs(case)
                write_model_frames(src, c.times, case, args.frames)
            res = _run_worker(case, device_path, case, dump=True)
            man = json.loads((case / "manifest.json").read_text())
            man.update(
                stages=res["stages"],
                skipped=res["skipped"],
                eventCount=res["events"],
                files=sorted(str(f.relative_to(case)) for f in case.rglob("*") if f.is_file()),
            )
            _write_json(case / "manifest.json", man)
            summary["cases"][name] = {"bytes": _dir_bytes(case), "seconds": res["seconds"], "skipped": res["skipped"]}
            mb = summary["cases"][name]["bytes"] / 1e6
            print(f"{name}: {mb:.1f} MB, pass {res['seconds']} s, {len(res['skipped'])} skipped")
    if args.full_out:
        full = Path(args.full_out)
        c = slice_inputs(src, 0.0, SEARCH_END_S, names, sounds)
        for mode in MODES:
            name = f"full0000-{int(SEARCH_END_S):04d}__{mode}"
            case = full / name
            if case.exists():
                shutil.rmtree(case)
            extra = {"full": True}
            if mode == MODES[0]:
                write_inputs(case, c)
            else:
                extra["inputsFrom"] = f"full0000-{int(SEARCH_END_S):04d}__{MODES[0]}"
            _write_json(
                case / "manifest.json", _manifest(name, version, device, src, (0.0, SEARCH_END_S), mode, c, extra)
            )
            res = _run_worker(case, device_path, case, dump=False)
            print(f"{name}: {res['events']} events, pass {res['seconds']} s")
    if args.check_lab:
        check_lab(src, device, device_path, Path(args.full_out or tempfile.mkdtemp(prefix="parity-lab-")))
    total = _dir_bytes(out_root)
    print(f"in-git total {total / 1e6:.1f} MB ({out_root})")
    (out_root / "capture.json").write_text(json.dumps({"summary": summary, "totalBytes": total}, indent=1) + "\n")
    return 0


def recapture(args: argparse.Namespace) -> int:
    """Re-run the stored cases at the current code (v26.7.0): same seg / depth / motion / sensors inputs, LiDAR inputs rebuilt
    with the Lab provider from the recording (``--lidar``), new stage dumps, events, hazards and manifest fields. Needs no source
    run; the model-frame folders are kept."""
    from types import SimpleNamespace

    from lab import recordings
    from lab.stages import lidar as stage_lidar

    version = args.lab_version or (RND / "VERSION").read_text().strip()
    device, device_path = _device_config(version, args.device_config)
    root = Path(args.dir) if args.dir else fixtures_dir()
    cases = sorted(p for p in root.iterdir() if (p / "manifest.json").exists())
    if args.case:
        cases = [p for p in cases if p.name in args.case]
    for case in cases:
        man = json.loads((case / "manifest.json").read_text())
        src_dir = case.parent / man["inputsFrom"] if man.get("inputsFrom") else case
        if args.lidar and not man.get("inputsFrom") and (case / "inputs" / "lidar").is_dir():
            rec = recordings.get_recording(man["recording"])
            if rec is None:
                raise SystemExit(f"recording {man['recording']} not in the Lab dir")
            c = read_inputs(case, man["inputs"])
            src = SimpleNamespace(rec=rec, rec_id=man["recording"], lidar_reader=stage_lidar.open_reader(rec))
            t0, t1 = man["window"]
            c.lidar = _lidar_inputs(
                cast("Source", src), c.times, float(t0), float(t1), (c.depth.shape[-2], c.depth.shape[-1])
            )
            shutil.rmtree(case / "inputs" / "lidar")
            write_lidar(case / "inputs", c.lidar)
            man["lidarRecords"] = len(c.lidar.record)
        else:
            c = read_inputs(src_dir, man["inputs"])
        man.update(
            labVersion=version,
            deviceConfigSha256=device["sha256"],
            collisionConfigSha256=sha256_text(dumps(config_for_mode(device, man["mode"]))),
            runner=_runner_keys(),
        )
        if args.device_config:
            man["deviceConfigFile"] = args.device_config
        elif "deviceConfigFile" in man:
            del man["deviceConfigFile"]
        _write_json(case / "manifest.json", man)
        for old in (case / "stages").glob("*.jsonl") if (case / "stages").is_dir() else []:
            old.unlink()
        res = _run_worker(case, device_path, case, dump=True)
        man = json.loads((case / "manifest.json").read_text())
        man.update(
            stages=res["stages"],
            skipped=res["skipped"],
            eventCount=res["events"],
            files=sorted(str(f.relative_to(case)) for f in case.rglob("*") if f.is_file()),
        )
        _write_json(case / "manifest.json", man)
        print(f"{case.name}: {_dir_bytes(case) / 1e6:.1f} MB, pass {res['seconds']} s, {res['events']} events")
    print(f"in-git total {_dir_bytes(root) / 1e6:.1f} MB ({root})")
    return 0


def walk(args: argparse.Namespace) -> int:
    """L1.4 (HKA26.3 plan, phase L1): the events (speech, beeps, tones) of a Lab run on the phone's frame list, stored as
    ``common/fixtures/parity/walks/<name>.events.json`` with the run's config sha: the LiveRunner walk golden. The document is
    the run's own ``collisions/c1/events.json`` (the Lab's pass: the phone's frame list, its sensor cutoffs and lens)."""
    from lab.store import runs

    version = args.lab_version or (RND / "VERSION").read_text().strip()
    device, _ = _device_config(version, args.device_config)
    src = load_source(args.run)
    base = Path(runs.run_dir(src.run_id)) / "collisions" / "c1"
    doc = json.loads((base / "events.json").read_text())
    t = np.asarray(src.times, np.float64)
    out = Path(args.out) if args.out else fixtures_dir() / "walks" / f"{args.name}.events.json"
    wrapper = {
        "format": FORMAT,
        "name": args.name,
        "recording": src.rec_id,
        "sourceRun": src.run_id,
        "labVersion": version,
        "window": [float(t[0]), float(t[-1])],
        "frames": len(t),
        "frameTimesFrom": src.run["request"].get("frameTimesFrom") or args.frames_from,
        "deviceConfigSha256": device["sha256"],
        "deviceConfigFile": args.device_config,
        "collisionConfigSha256": sha256_text(dumps(config_for_mode(device, "lidar"))),
        "runner": _runner_keys(),
        "events": canon(doc),
    }
    _write_json(out, wrapper)
    print(f"{out}: {out.stat().st_size / 1e6:.2f} MB, {len(doc.get('events', []))} events, {len(t)} frames")
    return 0


def check_lab(src: Source, device: dict[str, Any], device_path: Path, scratch: Path) -> None:
    """The replay of the whole Lab run from stored inputs must equal the Lab's own ``collisions/c1`` output."""
    from lab.store import runs

    names = device["inference"]["seg"]["classes"]
    c = slice_inputs(src, 0.0, float(src.times[-1]) + 1.0, names, device["sounds"]["overrides"])
    case = scratch / "_labcheck"
    if case.exists():
        shutil.rmtree(case)
    write_inputs(case, c)
    t1 = float(src.times[-1]) + 1.0
    _write_json(case / "manifest.json", _manifest("_labcheck", "", device, src, (0.0, t1), "lidar", c, {}))
    try:
        _run_worker(case, device_path, case, dump=False)
        base = Path(runs.run_dir(src.run_id)) / "collisions" / "c1"
        ours = {n: json.loads((case / f"{n}.json").read_text()) for n in ("events", "hazards")}
        lab = {n: canon(json.loads((base / f"{n}.json").read_text())) for n in ("events", "hazards")}
        for n in ("events", "hazards"):
            same = dumps(ours[n]) == dumps(lab[n])
            print(f"check-lab {n}: {'IDENTICAL to the Lab run ' + src.run_id + '/c1' if same else 'DIFFERS'}")
            if not same:
                a, b = dumps(ours[n]), dumps(lab[n])
                k = next((i for i, (x, y) in enumerate(zip(a, b, strict=False)) if x != y), min(len(a), len(b)))
                print(f"  first difference at char {k}:")
                print(f"  ours ...{a[max(0, k - 80) : k + 80]}")
                print(f"  lab  ...{b[max(0, k - 80) : k + 80]}")
    finally:
        shutil.rmtree(case, ignore_errors=True)


def _diff(a: Path, b: Path) -> str | None:
    """None when the two files are byte-identical, else a short description of the first difference."""
    if not a.exists() or not b.exists():
        return f"missing {a if not a.exists() else b}"
    ta, tb = a.read_text(encoding="utf-8"), b.read_text(encoding="utf-8")
    if ta == tb:
        return None
    la, lb = ta.splitlines(), tb.splitlines()
    for i, (x, y) in enumerate(zip(la, lb, strict=False)):
        if x != y:
            k = (
                next(j for j, (p, q) in enumerate(zip(x, y, strict=False)) if p != q)
                if x[: min(len(x), len(y))] != y[: min(len(x), len(y))]
                else min(len(x), len(y))
            )
            return f"{a.name} line {i}: stored ...{x[max(0, k - 60) : k + 60]} / re-run ...{y[max(0, k - 60) : k + 60]}"
    return f"{a.name}: {len(la)} vs {len(lb)} lines"


def verify_case(case: Path, device_path: Path) -> list[str]:
    """Re-run ``case`` in a fresh worker and compare every dumped file; the list of problems (empty = bit-exact)."""
    problems: list[str] = []
    man = json.loads((case / "manifest.json").read_text())
    device = load_device_config(device_path)
    if device["sha256"] != man["deviceConfigSha256"]:
        problems.append(f"device config sha256 {device['sha256']} != manifest {man['deviceConfigSha256']}")
    with tempfile.TemporaryDirectory(prefix="parity-verify-") as tmp:
        out = Path(tmp)
        _run_worker(case, device_path, out, dump=(case / "stages").is_dir())
        for f in ("events.json", "hazards.json"):
            d = _diff(case / f, out / f)
            if d:
                problems.append(d)
        for st in sorted((case / "stages").glob("*.jsonl")) if (case / "stages").is_dir() else []:
            d = _diff(st, out / "stages" / st.name)
            if d:
                problems.append(d)
    return problems


def verify(args: argparse.Namespace) -> int:
    import export_device_config as edc

    root = Path(args.dir) if args.dir else fixtures_dir()
    cases = sorted(p for p in root.iterdir() if (p / "manifest.json").exists())
    if args.case:
        cases = [p for p in cases if p.name in args.case]
    if not cases:
        raise SystemExit(f"no cases in {root}")
    bad = 0
    drift_checked: set[str] = set()
    for case in cases:
        man = json.loads((case / "manifest.json").read_text())
        version = man["labVersion"]
        device_path = (
            edc.out_path(version).parent / man["deviceConfigFile"]
            if man.get("deviceConfigFile")
            else edc.out_path(version)
        )
        cfg_version = (
            str(load_device_config(device_path).get("labVersion", version)) if device_path.exists() else version
        )
        if cfg_version not in drift_checked and not args.no_config_drift:
            drift_checked.add(cfg_version)
            now = edc.build(cfg_version)["sha256"]
            if now != man["deviceConfigSha256"]:
                print(f"CONFIG DRIFT: the code builds sha256 {now}, the corpus has {man['deviceConfigSha256']}")
                bad += 1
        t0 = time.perf_counter()
        problems = verify_case(case, device_path)
        status = "ok (bit-exact)" if not problems else "FAILED"
        print(f"{case.name}: {status} [{time.perf_counter() - t0:.1f} s]")
        for p in problems:
            print("  " + p)
        bad += bool(problems)
    return 1 if bad else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    cap = sub.add_parser("capture", help="write the corpus (inputs, stage dumps, events, hazards, model frames)")
    cap.add_argument("--run", default="657a75ff3253", help="Lab run id (a default hkm run of the recording)")
    cap.add_argument("--lab-version", default=None, help="manifest labVersion (default: RnD/VERSION)")
    cap.add_argument(
        "--device-config",
        default=None,
        help="file name under common/config/device to run with (default: hkm-<lab version>.json, written when missing)",
    )
    cap.add_argument("--stage-stride", type=int, default=STAGE_STRIDE, help="stage dumps of every n-th analysed frame")
    cap.add_argument("--prefix", default="", help="case name prefix (only cases of this prefix are replaced in --out)")
    cap.add_argument("--modes", default=",".join(MODES), help="comma list of lidar,nolidar")
    cap.add_argument("--min-start", type=float, default=0.0, help="the windows start at or after this video time (s)")
    cap.add_argument("--window-start", type=float, default=None, help="one window at this start instead of the densest")
    cap.add_argument("--out", default=None, help="default: common/fixtures/parity")
    cap.add_argument("--full-out", default=None, help="directory of the full 0-450 s replay (outside git)")
    cap.add_argument("--windows", type=int, default=N_WINDOWS)
    cap.add_argument("--window-s", type=float, default=WINDOW_S)
    cap.add_argument("--frames", type=int, default=FRAME_COUNT, help="model frames per window (0 = none)")
    cap.add_argument("--check-lab", action="store_true", help="also replay the whole run and compare with the Lab's c1")
    cap.set_defaults(fn=capture)
    wk = sub.add_parser("walk", help="write the walk golden (events of a Lab run on the phone's frame list)")
    wk.add_argument("--run", required=True, help="Lab run id")
    wk.add_argument("--name", default="iphone0024-0-180")
    wk.add_argument("--out", default=None, help="default: common/fixtures/parity/walks/<name>.events.json")
    wk.add_argument(
        "--frames-from", default="the phone's frame list", help="where the run's frame times came from (a note)"
    )
    wk.add_argument("--lab-version", default=None, help="default: RnD/VERSION")
    wk.add_argument("--device-config", default=None, help="file name under common/config/device")
    wk.set_defaults(fn=walk)
    rec = sub.add_parser("recapture", help="re-run the stored cases at the current code (no source run needed)")
    rec.add_argument("--dir", default=None, help="default: common/fixtures/parity")
    rec.add_argument("--case", action="append", help="only this case (repeatable)")
    rec.add_argument("--lab-version", default=None, help="manifest labVersion (default: RnD/VERSION)")
    rec.add_argument(
        "--device-config", default=None, help="file name under common/config/device (default: hkm-<lab version>.json)"
    )
    rec.add_argument(
        "--lidar", action="store_true", help="rebuild the LiDAR inputs with the Lab provider from the recording"
    )
    rec.set_defaults(fn=recapture)
    ver = sub.add_parser(
        "verify", help="re-run the stored inputs in a fresh worker; stage dumps must match bit for bit"
    )
    ver.add_argument("--dir", default=None, help="default: common/fixtures/parity (or the full replay directory)")
    ver.add_argument("--case", action="append", help="only this case (repeatable)")
    ver.add_argument(
        "--no-config-drift", action="store_true", help="skip the check that the code still builds the config"
    )
    ver.set_defaults(fn=verify)
    ns = ap.parse_args(argv)
    rc: int = ns.fn(ns)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
