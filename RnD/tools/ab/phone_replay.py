"""v26.7.0 P9: the match proof. Replays the Lab's ``CausalRunner`` on the phone's OWN stage record and diffs it.

A recording of the app (>= 26.3) carries ``<name>.stages.jsonl`` + ``.stages.bin`` (``common/docs/device-parity.md`` 4.4): per
analysed frame the seg class grid and depth grid the rule stages received, and what every stage wrote after it ran. This tool
feeds those grids to the Lab's ``CausalRunner`` (``Pipeline.run``, the same call ``lab.stages.collision.collision_pass`` makes)
with the phone's frame list and per-frame sensor cutoffs (``<name>.timings.jsonl``), the recording's telemetry and LiDAR, and the
phone's bundled device config (``common/config/device/hkm-v26.7.0.json`` by default; the record header's ``configSha256`` must
equal its ``sha256``). After each stage it canonicalises the stage's declared writes with ``tools/parity_golden.py`` (``canon``,
digests, ``listMax`` / ``sameMinChars``) and diffs them against the record frame by frame. The replay never holds more than one
frame of stage values and the record is streamed.

Two numeric verdicts per write: **exact** (equal canonical value) and **within tolerance** (device-parity section 3: floats
within ``max(1e-6, 1e-6 * |v|)``; integers, labels, ids, roles, strings and shapes exact; a digest whose bytes differ but whose
shape / dtype are equal and whose mean / min / max are within tolerance counts as within tolerance, flagged ``digestOnly``).
The difference between the two is libm last-bit noise. Speech, beeps and tones of the replay are compared with ``live.jsonl``.

Frames the writer dropped (a gap in ``i``) were analysed by the phone but have no grid in the bin. The replay still has to run
them (the runner state depends on every frame): they take the nearest earlier recorded frame's grid and depth, are not
compared, and every frame after the first one is reported in a separate "after the first gap" bucket next to the clean one.

Run inside the rnd image from ``RnD/`` (CPU only; the Lab container is never touched)::

    docker compose run --rm --entrypoint python rnd tools/ab/phone_replay.py --recording Chest-left-iphone-0066 --end 60
    # from a git worktree use the absolute-path compose file instead:
    docker compose -f tools/check.compose.yaml run --rm --no-deps --entrypoint python check tools/ab/phone_replay.py ...

Options: ``--recording`` (name, folder under the media dir), ``--start`` / ``--end`` (video seconds; the runner always starts at
frame 0, ``--start`` only limits the comparison), ``--stride`` (compare every N-th recorded frame), ``--device-config``,
``--out`` (directory for ``<name>.<start>-<end>.phone_replay.json`` + ``.md``), ``--ignore`` (stage.attr left out; default
``detection.j``, which the phone always writes as 0), ``--dump-frames N`` (both full values of every differing write of the first N
frames, in the json under ``dump``).

v26.7.1: a recording of app 26.5 or later carries the inputs the phone used (``device-parity.md`` 4.4 / 4.5) and the replay takes them: the
LiDAR grid of each analysed frame from the stage record (``lidar``), the lens from the timings ``runner`` line, the IMU / GPS history from
its ``imuStartT`` / ``gpsStartT``, the runner switches, and the per-frame sensor bounds from ``sensorCut`` (``imu`` / ``gps`` / ``ar``;
``snap`` on the first frame and on the frames whose ``egoMode`` is "rebuild"); ``--estimate`` forgets them (the report's ``inputs.sources``
says which were used). A recording without the fields keeps the estimates below.

Replay inputs the Lab only approximates when the fields are absent (the phone's real values are not in any sidecar), with switches to test what they cost:
``--finish-lead S`` sets each frame's sensor cutoff to ``frame finish time - S`` (default: the Lab's ``requests.frame_cutoff``,
finish minus the rule stages' time, the moment ``LiveRunner.step`` pulls the samples), ``--lens`` ``phone`` (default: the median K
of the frames the phone's analysis was offered up to its first analysed frame, ``requests.lens_frame_times``) | ``median`` (the
whole recording) | ``first`` (every telemetry frame up to the first cutoff), ``--cutoff-shift`` adds a constant to every cutoff. The
LiDAR frame is ``collision.lidar_provider``'s estimate of the phone's own depth frame (``lidar.bin`` keeps every 2nd depth frame,
never an analysed one). Image motion: see the P4 note in ``build_inputs``."""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

RND = Path(__file__).resolve().parents[2]
for _p in (str(RND / "tools"), str(RND / "src"), str(RND)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import parity_golden as pg  # noqa: E402  (canon / dumps / StageDumper / load_device_config)

from lab.stages.phonerecord import PhoneRecord, PhoneRecordError, RecordFrame  # noqa: E402


DEFAULT_DEVICE = "hkm-v26.7.0.json"
# writes that differ by construction (device-parity 4.4: the live runner keeps one depth map, so ``detection.j`` is always 0)
KNOWN_LIVE_DIFFERENCES = ("detection.j",)
ABS_TOL = 1e-6
REL_TOL = 1e-6
EVENT_T_TOL = 2e-4  # the Lab rounds an event's t to 4 decimals
SHOW_CHARS = 300
MAX_LEAVES = 12  # leaf differences listed per attribute
MAX_FRAME_ROWS = 20000
_MISSING = "<missing>"
_STAT_KEYS = ("mean", "min", "max")


# --- the diff of two canonical values ---------------------------------------------------------------------------


@dataclass
class Leaf:
    """One differing leaf of a canonical value: ``path`` inside the attribute, the phone's and the replay's value, and whether
    the difference is within the device-parity tolerance."""

    path: str
    phone: Any
    replay: Any
    tol: bool
    digest_only: bool = False


def _is_num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def within_tol(a: float, b: float) -> bool:
    """``|a - b| <= max(1e-6, 1e-6 * |b|)`` (device-parity section 3, rule stages); ``b`` = the phone's value."""
    return abs(a - b) <= max(ABS_TOL, REL_TOL * abs(b))


def _is_digest(v: Any) -> bool:
    return isinstance(v, dict) and "sha256" in v and "shape" in v and "dtype" in v


def diff_values(phone: Any, replay: Any, path: str = "", out: list[Leaf] | None = None, limit: int = MAX_LEAVES) -> list[Leaf]:
    """The differing leaves of two canonical values (``phone`` = the record, ``replay`` = the Lab). Equal values give []. Lists
    of different length and keys on one side only are one leaf each. A digest is one leaf when only its sha256 / stats differ."""
    leaves: list[Leaf] = [] if out is None else out
    if len(leaves) >= limit or phone == replay:
        return leaves
    if _is_digest(phone) and _is_digest(replay):
        same_form = phone.get("shape") == replay.get("shape") and phone.get("dtype") == replay.get("dtype")
        stats_ok = same_form and all(_stat_ok(phone.get(k), replay.get(k)) for k in _STAT_KEYS)
        leaves.append(Leaf(path or ".", _short_digest(phone), _short_digest(replay), stats_ok, digest_only=stats_ok))
    elif isinstance(phone, dict) and isinstance(replay, dict):
        for k in phone.keys() | replay.keys():
            sub = f"{path}.{k}" if path else str(k)
            if k not in replay:
                leaves.append(Leaf(sub, phone[k], _MISSING, False))
            elif k not in phone:
                leaves.append(Leaf(sub, _MISSING, replay[k], False))
            else:
                diff_values(phone[k], replay[k], sub, leaves, limit)
            if len(leaves) >= limit:
                break
    elif isinstance(phone, list) and isinstance(replay, list):
        if len(phone) != len(replay):
            leaves.append(Leaf(f"{path}[len]", len(phone), len(replay), False))
        else:
            for k, (x, y) in enumerate(zip(phone, replay, strict=True)):
                diff_values(x, y, f"{path}[{k}]", leaves, limit)
                if len(leaves) >= limit:
                    break
    elif _is_num(phone) and _is_num(replay):
        both_int = isinstance(phone, int) and isinstance(replay, int)
        leaves.append(Leaf(path or ".", phone, replay, (not both_int) and within_tol(float(replay), float(phone))))
    else:
        leaves.append(Leaf(path or ".", phone, replay, False))
    return leaves


def _stat_ok(a: Any, b: Any) -> bool:
    if a is None or b is None:
        return a is b
    if _is_num(a) and _is_num(b):
        return within_tol(float(b), float(a))
    return bool(a == b)


def _short_digest(d: dict[str, Any]) -> dict[str, Any]:
    return {k: (str(v)[:12] if k == "sha256" else v) for k, v in d.items()}


def resolve_same(val: Any, seen: dict[str, Any]) -> Any:
    """A ``{"$same": "<stage>.<attr>"}`` reference of the record replaced by the value dumped earlier in the frame."""
    if isinstance(val, dict) and len(val) == 1 and "$same" in val:
        return seen.get(str(val["$same"]), val)
    return val


def diff_stage(
    phone: dict[str, Any], replay: dict[str, Any], skipped: set[str], stage: str, seen_phone: dict[str, Any]
) -> dict[str, list[Leaf]]:
    """The differing attributes of one stage's writes: ``{attr: leaves}``. ``phone`` = the record's writes of the stage (with
    ``$same`` references, resolved against ``seen_phone``, which collects the frame's values as they come), ``replay`` = the
    Lab's canonical writes. Attributes the record's header lists as skipped are ignored on both sides."""
    out: dict[str, list[Leaf]] = {}
    for attr, raw in phone.items():
        seen_phone[f"{stage}.{attr}"] = resolve_same(raw, seen_phone)
    for attr in list(phone.keys() | replay.keys()):
        if f"{stage}.{attr}" in skipped or stage in skipped:
            continue
        a = seen_phone.get(f"{stage}.{attr}", _MISSING) if attr in phone else _MISSING
        b = replay.get(attr, _MISSING)
        leaves = diff_values(a, b, "")
        if leaves:
            out[attr] = leaves
    return out


# --- the streaming comparison -----------------------------------------------------------------------------------


def _show(v: Any) -> str:
    s = json.dumps(v, ensure_ascii=False, separators=(",", ":"), default=str)
    return s if len(s) <= SHOW_CHARS else s[:SHOW_CHARS] + f"...(+{len(s) - SHOW_CHARS} chars)"


@dataclass
class StageStats:
    compared: int = 0
    exact_diff_frames: int = 0
    beyond_tol_frames: int = 0
    attrs_exact: Counter[str] = field(default_factory=Counter)
    attrs_beyond: Counter[str] = field(default_factory=Counter)
    digest_only: Counter[str] = field(default_factory=Counter)


@dataclass
class Bucket:
    """Counters of one set of frames (clean = before the first dropped frame, all = every compared frame)."""

    frames: int = 0
    exact_diff_frames: int = 0
    beyond_tol_frames: int = 0
    stages: dict[str, StageStats] = field(default_factory=dict)

    def stage(self, name: str) -> StageStats:
        return self.stages.setdefault(name, StageStats())


class Comparer:
    """Wraps the pipeline's stages: after each stage ran, diff its canonical writes with the record's frame, in lock step with
    the record stream. Nothing but counters, the first differences and a one-line row per differing frame is kept."""

    def __init__(
        self,
        record_frames: Any,
        stage_order: list[str],
        skipped: set[str],
        start_t: float,
        end_t: float,
        stride: int,
        gap_from: int | None,
        dump_below: int = 0,
    ) -> None:
        self.frames = iter(record_frames)
        self.pending: RecordFrame | None = next(self.frames, None)
        self.order = {n: k for k, n in enumerate(stage_order)}
        self.skipped = set(skipped)
        self.start_t, self.end_t, self.stride = start_t, end_t, max(1, stride)
        self.gap_from = gap_from  # frames with index >= this are "after the first gap"
        self.dumper = pg.StageDumper()
        self.dumper.skipped.update({k: "record header" for k in skipped})
        self.all, self.clean = Bucket(), Bucket()
        self.first_exact: dict[str, Any] | None = None
        self.first_beyond: dict[str, Any] | None = None
        self.first_by_attr: dict[str, dict[str, Any]] = {}
        self.rows: list[dict[str, Any]] = []
        self.not_run: list[int] = []  # recorded frames the replay did not run (warmup)
        self.no_record: list[int] = []  # replay frames with no record line (dropped by the writer)
        self.cur: RecordFrame | None = None
        self.cur_i = -1
        self.cur_diffs: list[tuple[str, str, list[Leaf]]] = []
        self.cur_seen: dict[str, Any] = {}
        self.compare_cur = False
        self.compared_frames = 0
        self.dump_below = dump_below  # frames with index < this keep both full values of every differing write
        self.dump: list[dict[str, Any]] = []

    # -- frame bookkeeping
    def _advance(self, i: int) -> None:
        """Close the previous frame and find the record frame of replay frame ``i``."""
        self._close()
        self.cur_i = i
        while self.pending is not None and self.pending.i < i:
            if self._eligible(self.pending):
                self.not_run.append(self.pending.i)
            self.pending = next(self.frames, None)
        self.cur = None
        if self.pending is not None and self.pending.i == i:
            self.cur = self.pending
            self.pending = next(self.frames, None)
        else:
            self.no_record.append(i)
        self.compare_cur = self.cur is not None and self._eligible(self.cur)
        self.cur_diffs = []
        self.cur_seen = {}

    def _eligible(self, fr: RecordFrame) -> bool:
        return self.start_t <= fr.video_t <= self.end_t and fr.i % self.stride == 0

    def _close(self) -> None:
        fr = self.cur
        if fr is None or not self.compare_cur:
            return
        self.compared_frames += 1
        clean = self.gap_from is None or fr.i < self.gap_from
        buckets = [self.all] + ([self.clean] if clean else [])
        beyond = any(not lf.tol for _, _, leaves in self.cur_diffs for lf in leaves)
        for b in buckets:
            b.frames += 1
            b.exact_diff_frames += bool(self.cur_diffs)
            b.beyond_tol_frames += bool(beyond)
        if self.cur_diffs and len(self.rows) < MAX_FRAME_ROWS:
            stage, attr, leaves = self.cur_diffs[0]
            self.rows.append(
                {
                    "i": fr.i,
                    "t": round(fr.video_t, 4),
                    "first": f"{stage}.{attr}",
                    "writes": len(self.cur_diffs),
                    "beyondTolerance": beyond,
                    "afterGap": not clean,
                }
            )

    def finish(self) -> None:
        self._close()
        self.cur = None
        while self.pending is not None:  # recorded frames after the last replayed frame
            if self._eligible(self.pending):
                self.not_run.append(self.pending.i)
            self.pending = next(self.frames, None)

    # -- the stage hook
    def wrap(self, stages: list[Any]) -> list[Any]:
        import dataclasses

        from engine.pipeline.state import FrameState

        frame_fields = {f.name for f in dataclasses.fields(FrameState)}
        out = []
        for st in stages:
            live = bool(st.writes) and st.name not in self.skipped  # a stage the phone does not run live is not compared
            out.append(dataclasses.replace(st, fn=self._wrapped(st, frame_fields)) if live else st)
        return out

    def _wrapped(self, st: Any, frame_fields: set[str]) -> Any:
        def run(s: Any, f: Any) -> None:
            st.fn(s, f)
            if int(f.i) != self.cur_i:
                self._advance(int(f.i))
            if not self.compare_cur or self.cur is None:
                return
            writes: dict[str, Any] = {}
            for attr in st.writes:
                key = f"{st.name}.{attr}"
                if key in self.skipped or key in self.dumper.skipped:
                    continue
                try:
                    writes[attr] = pg.canon(getattr(f if attr in frame_fields else s, attr))
                except pg.Skip as exc:
                    self.dumper.skipped[key] = str(exc)
            self._compare(st.name, writes)

        return run

    def _compare(self, stage: str, replay: dict[str, Any]) -> None:
        fr = self.cur
        assert fr is not None
        phone = fr.stages.get(stage, {})
        diffs = diff_stage(phone, replay, self.skipped | set(self.dumper.skipped), stage, self.cur_seen)
        clean = self.gap_from is None or fr.i < self.gap_from
        buckets = [self.all] + ([self.clean] if clean else [])
        for b in buckets:
            b.stage(stage).compared += 1
        for attr, leaves in diffs.items():
            self.cur_diffs.append((stage, attr, leaves))
            beyond = any(not lf.tol for lf in leaves)
            lf0 = next((lf for lf in leaves if not lf.tol), leaves[0])
            info = {
                "i": fr.i,
                "t": round(fr.video_t, 4),
                "stage": stage,
                "attr": attr,
                "path": lf0.path,
                "phone": _show(lf0.phone),
                "replay": _show(lf0.replay),
                "withinTolerance": not beyond,
                "afterGap": not clean,
            }
            if self.first_exact is None:
                self.first_exact = info
            if beyond and self.first_beyond is None:
                self.first_beyond = info
            self.first_by_attr.setdefault(f"{stage}.{attr}", {**info, "leaves": len(leaves)})
            if fr.i < self.dump_below:
                self.dump.append(
                    {"i": fr.i, "stage": stage, "attr": attr, "phone": self.cur_seen.get(f"{stage}.{attr}"), "replay": replay.get(attr)}
                )
            for b in buckets:
                ss = b.stage(stage)
                ss.attrs_exact[attr] += 1
                if beyond:
                    ss.attrs_beyond[attr] += 1
                if all(lf.digest_only for lf in leaves):
                    ss.digest_only[attr] += 1
        if diffs:
            for b in buckets:
                ss = b.stage(stage)
                ss.exact_diff_frames += 1
                ss.beyond_tol_frames += any(not lf.tol for leaves in diffs.values() for lf in leaves)


# --- the inputs of the replay -----------------------------------------------------------------------------------


@dataclass
class Inputs:
    name: str
    rec: dict[str, Any]
    device: dict[str, Any]
    t0: float
    times: np.ndarray[Any, Any]
    cutoff: Any  # one array (the Lab's estimate) or ``engine.pipeline.live.SensorCuts`` (the phone's ``sensorCut``)
    index_of: dict[int, int]  # phone frame index i -> position in the replay frame list
    dropped: list[int]  # frame indices in the timings list with no record line
    grids: np.ndarray[Any, Any]
    depth: np.ndarray[Any, Any]
    motion: dict[str, Any]
    sensors: dict[str, Any]
    settings: Any
    lidar: Any
    class_names: list[str]
    max_dt: float
    n_timings: int
    sources: dict[str, Any] = field(default_factory=dict)  # where each input came from (the report)
    runner_switches: dict[str, bool] | None = None  # the runner line's switches (the Lab's names), None = the defaults


def build_inputs(
    name: str,
    device: dict[str, Any],
    end_t: float | None,
    cutoff_shift: float = 0.0,
    finish_lead: float | None = None,
    lens_mode: str = "phone",
    use_fields: bool = True,
    lidar_mode: str = "record",
) -> tuple[Inputs, PhoneRecord]:
    """Everything the runner needs, from the recording's folder: the phone's frame list + cutoffs (timings), its grids (bin), the
    telemetry sensors, the LiDAR provider, the settings the Lab derives for the recording. v26.7.1: with the HKA26.5 fields
    (``use_fields``, a recording from app 26.5 on) the LiDAR grid is the record's own, the lens the ``runner`` line's, the IMU / GPS
    start the runner's ``imuStartT`` / ``gpsStartT`` and the cutoffs the per-frame ``sensorCut``; without them (an older
    recording, or ``use_fields`` False) the estimates of v26.7.0."""
    import dataclasses

    import collision
    from engine.core.lens import Lens
    from engine.egosignals import iphone
    from lab import collisions, recordings
    from lab.stages import collision as stage_collision
    from lab.stages import phonegrids
    from lab.store import requests as store_requests

    rec = recordings.get_recording(name)
    if rec is None:
        raise SystemExit(f"recording {name!r} not found under {recordings.MEDIA_DIR}")
    pf = phonegrids.load(rec, end_t, cutoff_shift, finish_lead, with_fields=use_fields)
    pr = pf.record
    pr.check_config(device)
    t0 = pf.t0
    timings_path = Path(str(rec["timings"]))
    rows, cols = pf.grids.shape[1:]
    dh, dw = pf.depth.shape[1:]
    runner = pf.runner
    cuts = pf.cuts

    sens = recordings.sensors_for(name)
    if sens is None:
        raise SystemExit(f"{name}: no telemetry")
    if runner is not None and (runner.imu_start is not None or runner.gps_start is not None):
        sens = crop_setup_history(sens, runner.imu_start, runner.gps_start)
    header_hfov = (rec.get("headerDefaults") or {}).get("hfovDeg")
    stored = recordings.get_settings(name, device["collision"]["defaultCamera"]["mount"])
    phone_lens = runner.lens if (runner is not None and runner.lens and lens_mode == "phone") else None
    if phone_lens is not None:  # the runner line's lens (settings.lens of the phone's run, on its grid)
        header_hfov = float(phone_lens["hfovDeg"])
        stored = {**stored, "hfovDeg": header_hfov}
    elif lens_mode == "first":  # diagnostic: every telemetry frame up to the first cutoff
        sens, header_hfov = _lens_of_first_frames(sens, float(pf.cutoff[0]))
        stored = {**stored, "hfovDeg": header_hfov}
    elif lens_mode == "phone":  # the phone's lens = the median K of the frames its analysis was offered up to its first frame
        lens_t = store_requests.lens_frame_times(rec, timings_path.name)
        new = iphone.lens_of_frames(sens, lens_t) if lens_t else None
        if new is not None:
            sens, header_hfov = new, float(new["lens"]["hfovDeg"])
            stored = {**stored, "hfovDeg": header_hfov}
    cfg = pg.config_for_mode(device, "lidar")
    settings = collision.resolve_settings(
        cfg,
        stored["mount"],
        stored["hfovDeg"],
        stored["cameraHeightM"],
        stored["stepLengthM"],
        distance_source=stored["distanceSource"],
        user_height_m=stored["userHeightM"],
        camera_location=stored["cameraLocation"],
        camera_side=stored["cameraSide"],
        object_distance=stored["objectDistance"],
        use_horizon=stored["useHorizon"],
    )
    if phone_lens is not None:
        k_lens = Lens.from_K(phone_lens["fx"], phone_lens["fy"], phone_lens["cx"], phone_lens["cy"], phone_lens["w"], phone_lens["h"])
    else:
        k_lens = collisions.source_lens(sens, settings.hfov_deg, cols, rows, header_hfov=header_hfov)
    if k_lens is not None:
        settings = dataclasses.replace(settings, lens=k_lens)
    lid_cfg = dict((cfg.get("depth") or {}).get("lidar") or {})
    provider = None
    lidar_source = "none"
    if str(lid_cfg.get("mode", "auto")) != "off":
        if lidar_mode == "record" and pf.lidar is not None and pf.lidar_has is not None and bool(pf.lidar_has.any()):
            provider = phonegrids.lidar_provider(pf.times, pf.lidar, pf.lidar_has)
            lidar_source = "record"
        else:
            provider = stage_collision.lidar_provider(rec, (dh, dw), int(lid_cfg.get("holdOut", 0)))
            lidar_source = "lidar.bin estimate" if provider is not None else "none"
    # P4 (v26.7.0): the ARKit-live phone has no image motion: the source-frame times with NaN values
    mt = np.asarray(pf.motion_t, np.float64)
    nan = np.full(len(mt), np.nan)
    motion = {"t": mt, "dx": nan.copy(), "dy": nan.copy(), "resid": nan.copy(), "foe": nan.copy()}
    inp = Inputs(
        name=name,
        rec=rec,
        device=device,
        t0=t0,
        times=pf.times,
        cutoff=cuts if cuts is not None else pf.cutoff,
        index_of={i: k for k, i in enumerate(pf.idx)},
        dropped=pf.dropped,
        grids=pf.grids,
        depth=pf.depth,
        motion=motion,
        sensors=sens,
        settings=settings,
        lidar=provider,
        class_names=list(device["inference"]["seg"]["classes"]),
        max_dt=pf.max_dt,
        n_timings=pf.n_timings,
        sources={
            "lidar": lidar_source,
            "lens": "runner line" if phone_lens is not None else lens_mode,
            "cutoff": "sensorCut" if cuts is not None else "estimate",
            "setupHistory": "runner imuStartT / gpsStartT" if runner is not None else "telemetry from the start",
            "runnerSwitches": None if runner is None else runner.switches,
        },
        runner_switches=None if runner is None else dict(runner.switches),
    )
    return inp, pr


def crop_setup_history(sens: dict[str, Any], imu_start: float | None, gps_start: float | None) -> dict[str, Any]:
    """``sens`` without the IMU rows before ``imu_start`` and the GPS fixes before ``gps_start`` (video clock): the history a cold
    start's live sensors did not hold at setup (the runner line's ``imuStartT`` / ``gpsStartT``). A shallow copy."""
    out = dict(sens)
    imu_keys = {"accl", "gyro", "grav", "heading", "q", "game_q"}
    if imu_start is not None:
        for k in list(out):
            tk = {"accl": "accl_t", "gyro": "gyro_t", "grav": "grav_t", "heading": "heading_t", "q": "gyro_t", "game_q": "game_q_t"}.get(k)
            if k in imu_keys and tk in sens and k in sens and len(sens[k]) == len(sens[tk]):
                keep = np.asarray(sens[tk], np.float64) >= imu_start
                out[k] = np.asarray(sens[k])[keep]
        for tk in ("accl_t", "gyro_t", "grav_t", "heading_t", "game_q_t"):
            if tk in sens:
                out[tk] = np.asarray(sens[tk])[np.asarray(sens[tk], np.float64) >= imu_start]
    if gps_start is not None and "gps_t" in sens:
        keep = np.asarray(sens["gps_t"], np.float64) >= gps_start
        for k in ("gps", "gps_t", "gps_fix", "gps_dop", "gps_utc"):
            if k in sens:
                out[k] = np.asarray(sens[k])[keep]
    return out


def _lens_of_first_frames(sens: dict[str, Any], upto: float) -> tuple[dict[str, Any], float]:
    """``sens`` with ``lens`` rebuilt from the median K of the telemetry frames up to ``upto`` (video clock), and its hfov."""
    ft, fk = np.asarray(sens["frame_t"], np.float64), np.asarray(sens["frame_K"], np.float64)
    ok = (ft <= upto) & np.isfinite(fk).all(axis=1)
    k = np.median(fk[ok], axis=0)
    lens = dict(sens["lens"])
    lens.update(fx=float(k[0]), fy=float(k[1]), cx=float(k[2]), cy=float(k[3]))
    lens["hfovDeg"] = float(math.degrees(2.0 * math.atan(float(lens["w"]) / (2.0 * k[0]))))
    return {**sens, "lens": lens}, float(lens["hfovDeg"])


def run_args(inp: Inputs) -> dict[str, Any]:
    """The ``Pipeline.run`` keyword arguments (the ones ``collision_pass`` passes, from the phone's inputs)."""
    cfg = pg.config_for_mode(inp.device, "lidar")
    forced = str((cfg.get("depth") or {}).get("anchor") or "") or "plane-lidar"
    return {
        "grids": inp.grids,
        "times": inp.times,
        "class_names": inp.class_names,
        "config": cfg,
        "settings": inp.settings,
        "motion": inp.motion,
        "depth": {"t": inp.times, "depth": inp.depth, "units": "metric", "anchor": forced},
        "sounds": inp.device["sounds"]["overrides"],
        "worldmap_config": inp.device["worldmap"],
        "sensors": inp.sensors,
        "lidar": inp.lidar,
        "sensor_cutoff_t": inp.cutoff,
        **({"runner": inp.runner_switches} if inp.runner_switches else {}),
    }


# --- speech and tones against live.jsonl --------------------------------------------------------------------------

_EVENT_KEYS = {
    "speech": ("text", "role", "clock", "urgency"),
    "tone": ("kind", "frequencyHz", "durationSeconds", "urgency"),
    "beeps": ("kind", "label", "clock", "text"),
}


def compare_events(live: list[dict[str, Any]], lab: list[dict[str, Any]], end_t: float) -> dict[str, Any]:
    """Counts per type and the first mismatch, matching in order per type: same text / kind / role ... (exact) and ``t`` within
    ``EVENT_T_TOL``. ``live`` is ``appsidecars.read_live(...)["events"]`` (video clock), ``lab`` the replay's ``events.json``
    items; events of unspoken Lab items (``unspoken``) and the phone's ``skipped`` ones are left out and counted."""
    out: dict[str, Any] = {}
    for typ, keys in _EVENT_KEYS.items():
        a = [e for e in live if e["type"] == typ and e["t"] <= end_t and not e.get("skipped")]
        b = [e for e in lab if e.get("type") == typ and e["t"] <= end_t and not e.get("unspoken")]
        skipped_live = sum(1 for e in live if e["type"] == typ and e["t"] <= end_t and e.get("skipped"))
        unspoken_lab = sum(1 for e in lab if e.get("type") == typ and e["t"] <= end_t and e.get("unspoken"))
        same = 0
        first: dict[str, Any] | None = None
        for x, y in zip(a, b, strict=False):
            bad = [k for k in keys if k in x and x[k] != y.get(k)]
            if abs(float(x["t"]) - float(y["t"])) > EVENT_T_TOL:
                bad.append("t")
            if bad:
                if first is None:
                    first = {"index": same, "keys": bad, "phone": _event_show(x, keys), "replay": _event_show(y, keys)}
                break
            same += 1
        out[typ] = {
            "phone": len(a),
            "replay": len(b),
            "equalPrefix": same,
            "phoneSkipped": skipped_live,
            "replayUnspoken": unspoken_lab,
            "equal": len(a) == len(b) == same,
            "firstMismatch": first
            or (None if len(a) == len(b) else {"index": same, "keys": ["count"], "phone": len(a), "replay": len(b)}),
        }
    return out


def _event_show(e: dict[str, Any], keys: tuple[str, ...]) -> dict[str, Any]:
    return {"t": e.get("t"), **{k: e.get(k) for k in keys}}


# --- the report ---------------------------------------------------------------------------------------------------


def _bucket_doc(b: Bucket) -> dict[str, Any]:
    return {
        "framesCompared": b.frames,
        "framesWithDifferingWrite": b.exact_diff_frames,
        "framesBeyondTolerance": b.beyond_tol_frames,
        "stages": {
            name: {
                "compared": s.compared,
                "framesDiffering": s.exact_diff_frames,
                "framesBeyondTolerance": s.beyond_tol_frames,
                "attrs": dict(s.attrs_exact.most_common()),
                "attrsBeyondTolerance": dict(s.attrs_beyond.most_common()),
                "attrsDigestOnly": dict(s.digest_only.most_common()),
            }
            for name, s in b.stages.items()
            if s.exact_diff_frames
        },
    }


def markdown(doc: dict[str, Any]) -> str:
    a = doc["inputs"]
    lines = [
        f"# Phone replay: {doc['recording']}",
        "",
        f"- device config `{doc['deviceConfig']}` sha256 `{doc['configSha256'][:12]}` (record header equal)",
        f"- window {doc['window']} s, stride {doc['stride']}; replay frames {a['replayFrames']} (timings list {a['timingsFrames']}), "
        f"recorded {a['recordedFrames']}, dropped by the writer {len(a['droppedFrames'])} {a['droppedFrames'][:20]}",
        f"- inputs: {', '.join(f'{k} = {v}' for k, v in a.get('sources', {}).items() if k != 'runnerSwitches')}",
        f"- ignored writes (known live differences): {', '.join(doc.get('ignored', [])) or 'none'}",
        f"- max |videoT - (frameT - t0)| of recorded frames: {a['maxTimeDeviationS']:.2e} s; replay run {doc['seconds']} s",
        f"- recorded frames the replay did not run (warmup): {len(doc['notRun'])} {doc['notRun'][:20]}",
        "",
    ]
    for key, title in (("clean", "Before the first dropped frame"), ("all", "All compared frames")):
        b = doc[key]
        lines += [
            f"## {title}",
            "",
            f"frames compared {b['framesCompared']}, with a differing write {b['framesWithDifferingWrite']}, "
            f"beyond tolerance {b['framesBeyondTolerance']}",
            "",
        ]
        if b["stages"]:
            lines += ["| stage | frames differing | beyond tol | attributes (frames) |", "|---|---|---|---|"]
            for name, s in b["stages"].items():
                attrs = ", ".join(f"{k} {v}" for k, v in list(s["attrs"].items())[:8])
                lines.append(f"| {name} | {s['framesDiffering']} | {s['framesBeyondTolerance']} | {attrs} |")
            lines.append("")
    for key, title in (("firstDifference", "First differing write (exact)"), ("firstBeyondTolerance", "First beyond tolerance")):
        d = doc.get(key)
        lines.append(f"## {title}")
        lines.append("")
        if d is None:
            lines += ["none", ""]
            continue
        lines += [
            f"frame {d['i']} (t {d['t']} s) stage `{d['stage']}` attr `{d['attr']}` path `{d['path']}`"
            + (" (after a gap)" if d["afterGap"] else ""),
            "",
            f"- phone:  `{d['phone']}`",
            f"- replay: `{d['replay']}`",
            "",
        ]
    lines += ["## First appearance per attribute (frame order)", "", "| frame | stage.attr | within tol | phone | replay |", "|---|---|---|---|---|"]
    for k, d in sorted(doc["firstByAttr"].items(), key=lambda kv: (kv[1]["i"], kv[0]))[:60]:
        ph = d["phone"].replace("|", "/")[:70]
        rp = d["replay"].replace("|", "/")[:70]
        lines.append(f"| {d['i']} | {k} | {d['withinTolerance']} | `{ph}` | `{rp}` |")
    lines += ["", "## Speech, beeps, tones against live.jsonl", "", "| type | phone | replay | equal prefix | equal | first mismatch |", "|---|---|---|---|---|---|"]
    for typ, e in doc["events"].items():
        lines.append(
            f"| {typ} | {e['phone']} | {e['replay']} | {e['equalPrefix']} | {e['equal']} | `{_show(e['firstMismatch'])[:160] if e['firstMismatch'] else '-'}` |"
        )
    lines.append("")
    return "\n".join(lines)


def replay(
    name: str,
    device_path: Path,
    start_t: float = 0.0,
    end_t: float | None = None,
    stride: int = 1,
    dump_below: int = 0,
    cutoff_shift: float = 0.0,
    finish_lead: float | None = None,
    lens_mode: str = "phone",
    ignore: tuple[str, ...] = KNOWN_LIVE_DIFFERENCES,
    use_fields: bool = True,
    lidar_mode: str = "record",
) -> dict[str, Any]:
    """Run the replay and return the report document (``dump`` = both full values of the differing writes of the first
    ``dump_below`` frames)."""
    from engine.pipeline.pipeline import Pipeline
    from engine.pipeline.stages import STAGES
    from lab.features import appsidecars

    device = pg.load_device_config(device_path)
    inp, pr = build_inputs(name, device, end_t, cutoff_shift, finish_lead, lens_mode, use_fields, lidar_mode)
    writes = pr.stage_writes
    ours = {
        st.name: [a for a in st.writes if f"{st.name}.{a}" not in pr.skipped]
        for st in STAGES
        if st.writes and st.name not in pr.skipped
    }
    drift = {
        s: {"phone": writes.get(s), "lab": ours.get(s)}
        for s in sorted(writes.keys() | ours.keys())
        if writes.get(s) != ours.get(s)
    }
    t_hi = math.inf if end_t is None else end_t
    gap_from = min(inp.dropped) if inp.dropped else None
    cmp_ = Comparer(
        pr.frames(until_video_t=None if end_t is None else end_t + 1.0, validate=False),
        list(ours),
        pr.skipped | set(ignore),
        start_t,
        t_hi,
        stride,
        gap_from,
        dump_below,
    )
    pipe = Pipeline(cmp_.wrap(list(STAGES)))
    t_run = time.perf_counter()
    _, events = pipe.run(**run_args(inp))
    seconds = round(time.perf_counter() - t_run, 1)
    cmp_.finish()
    live_path = Path(inp.rec["chapters"][0]["file"]).parent / f"{name}.live.jsonl"
    if live_path.exists():
        live = appsidecars.read_live(live_path, inp.t0)["events"]
        ev = compare_events(live, events["events"], float(inp.times[-1]) + 1e-6)
    else:
        ev = {}
    return {
        "recording": name,
        "deviceConfig": device_path.name,
        "configSha256": pr.config_sha,
        "window": [start_t, end_t],
        "stride": stride,
        "seconds": seconds,
        "inputs": {
            "replayFrames": len(inp.times),
            "timingsFrames": inp.n_timings,
            "recordedFrames": len(inp.times) - len(inp.dropped),
            "droppedFrames": inp.dropped,
            "maxTimeDeviationS": inp.max_dt,
            "motion": "source-frame times, values NaN (the ARKit-live phone has no image motion)",
            "sources": inp.sources,
        },
        "ignored": list(ignore),
        "stageDeclarationDrift": drift,
        "notRun": cmp_.not_run,
        "noRecord": cmp_.no_record,
        "clean": _bucket_doc(cmp_.clean),
        "all": _bucket_doc(cmp_.all),
        "firstDifference": cmp_.first_exact,
        "firstBeyondTolerance": cmp_.first_beyond,
        "firstByAttr": cmp_.first_by_attr,
        "frames": cmp_.rows,
        "events": ev,
        "dump": cmp_.dump,
    }


def pick_device(name: str) -> Path:
    """The bundled device config whose ``sha256`` the recording's stage record header names (v26.7.1), else ``DEFAULT_DEVICE``."""
    from lab import recordings
    from lab.stages import phonegrids

    folder = pg.common_dir() / "config" / "device"
    rec = recordings.get_recording(name)
    paths = phonegrids.stage_paths(rec) if rec is not None else None
    if paths is not None:
        sha = PhoneRecord(*paths).config_sha
        for f in sorted(folder.glob("hkm-*.json")):
            if json.loads(f.read_text(encoding="utf-8")).get("sha256") == sha:
                return f
    return folder / DEFAULT_DEVICE


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0] if __doc__ else "")
    ap.add_argument("--recording", required=True)
    ap.add_argument("--start", type=float, default=0.0, help="first video second compared")
    ap.add_argument("--end", type=float, default=None, help="last video second replayed and compared")
    ap.add_argument("--stride", type=int, default=1, help="compare every N-th recorded frame")
    ap.add_argument("--dump-frames", type=int, default=0, help="keep both full values of every differing write of the first N frames")
    ap.add_argument("--cutoff-shift", type=float, default=0.0, help="diagnostic: seconds added to every sensor cutoff")
    ap.add_argument("--finish-lead", type=float, default=None, help="diagnostic: cutoff = frame finish time minus this (s)")
    ap.add_argument("--lens", choices=("phone", "median", "first"), default="phone", help="lens K = the phone's (frames offered to its analysis up to the first frame) | whole-recording median | every telemetry frame up to the first cutoff")
    ap.add_argument("--estimate", action="store_true", help="ignore the HKA26.5 record fields (LiDAR grid, runner line, sensorCut): the v26.7.0 estimates")
    ap.add_argument("--lidar", choices=("record", "bin"), default="record", help="LiDAR grid: the stage record's own (float16: not the phone's float32 bit for bit) | the lidar.bin estimate (v26.7.0)")
    ap.add_argument("--ignore", default=",".join(KNOWN_LIVE_DIFFERENCES), help="comma list of stage.attr left out of the diff ('' = none)")
    ap.add_argument("--device-config", default=None, help=f"path of the device config (default common/config/device/{DEFAULT_DEVICE})")
    ap.add_argument("--out", default="/tmp/phone_replay", help="output directory")
    args = ap.parse_args(argv)
    dev = Path(args.device_config) if args.device_config else pick_device(args.recording)
    try:
        doc = replay(args.recording, dev, args.start, args.end, args.stride, args.dump_frames, args.cutoff_shift, args.finish_lead, args.lens, tuple(x for x in args.ignore.split(",") if x), not args.estimate, args.lidar)
    except PhoneRecordError as exc:
        raise SystemExit(f"stage record: {exc}") from exc
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    tag = f"{args.recording}.{int(args.start)}-{'end' if args.end is None else int(args.end)}"
    (out / f"{tag}.phone_replay.json").write_text(json.dumps(doc, indent=1, ensure_ascii=False, default=str) + "\n", encoding="utf-8")
    md = markdown(doc)
    (out / f"{tag}.phone_replay.md").write_text(md, encoding="utf-8")
    print(md)
    print(f"wrote {out / (tag + '.phone_replay.json')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
