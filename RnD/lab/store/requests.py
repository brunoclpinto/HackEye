"""Run request validation, the run id and the request-derived helpers (moved verbatim from lab/analysis.py).

Reads `recordings.get_recording`, `models.list_models` and the constants as attributes of their store modules at call
time, so the patches tests make on the flat modules (which forward here) are seen.
"""

# ruff: noqa: E501

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

import profiles
from lab.store import constants, models, recordings
from lab.store.errors import NO_IMU_MESSAGE, NO_LENS_MESSAGE, RunError

MAX_FRAME_TIMES = 200_000


def first_frame_host_t(telemetry: str | None) -> float:
    """``video.firstFrameHostT`` of the telemetry header (0.0 when absent: sidecar times are then video times); the
    same rule as ``lab.stages.lidar.first_frame_host_t``."""
    if not telemetry:
        return 0.0
    try:
        with open(telemetry, encoding="utf-8", errors="replace") as f:
            head = json.loads(f.readline())
        t = float(((head or {}).get("video") or {}).get("firstFrameHostT") or 0.0)
    except (OSError, ValueError, TypeError, AttributeError):
        return 0.0
    return t if t == t and abs(t) != float("inf") else 0.0  # noqa: PLR0124


# v26.7.0: the stages the phone's ``step`` runs after it has pulled the sensor samples (``LiveRunner.step`` ingest, then
# the rule stages); seg / depth run before it, ``motion`` is the other queue and ``preprocess`` is the input work.
CUTOFF_BEFORE_INGEST = ("seg", "depth", "motion", "preprocess")
CUTOFF_FALLBACK_LEAD_S = 0.017  # a frame line without ``stages``: the median of the rule stages' time (0066 / 0063)


def frame_cutoff(line: dict[str, Any]) -> float:
    """The host time up to which the phone had sensor samples for one ``frame`` line of the timings (NaN without
    ``t``): its finish time minus the rule stages' time (``stages`` ms of every stage but
    ``CUTOFF_BEFORE_INGEST``), the moment ``LiveRunner.step`` pulled the samples that arrived
    (``e.ingest(src)``, v26.4.4: the IMU is read up to what has arrived); ``CUTOFF_FALLBACK_LEAD_S`` before
    the finish when the line has no ``stages``. Before v26.7.0: finish - ``totalMs`` (the frame's begin),
    about 0.1 s earlier (frame 0 of 0066: its series match the phone's exactly with the cutoff in finish -
    [0.0163, 0.0238] s; the rule stages add up to 0.0145 s plus the series update inside ``preprocess``)."""
    t = line.get("t")
    if t is None:
        return float("nan")
    st = line.get("stages")
    if not isinstance(st, dict) or not st:
        return float(t) - CUTOFF_FALLBACK_LEAD_S
    try:
        ms = sum(float(v) for k, v in st.items() if k not in CUTOFF_BEFORE_INGEST)
    except (TypeError, ValueError):
        return float("nan")
    return float(t) - ms / 1000.0


def read_frame_timings(rec: dict[str, Any], name: str) -> tuple[list[float], list[float]]:
    """``(times, cutoffs)`` of a sidecar, row for row (a ``*.json`` list has NaN cutoffs).

    ``cutoffs[i]`` = the per-frame sensor cutoff on the video clock (v26.6.0): ``frame_cutoff(line) -
    firstFrameHostT`` of a ``frame`` line, the moment the phone's step read the sensors for that frame (v26.7.0:
    finish minus the rule stages' time; was finish - ``totalMs``; NaN when the line has no ``t``). Same
    host-to-video mapping as the frame time. See ``read_frame_times_sidecar`` for the file rules."""
    nan = float("nan")
    if not name or Path(name).name != name:
        raise RunError("frameTimesFrom must be a file name in the recording's folder")
    chapters = rec.get("chapters") or []
    if not chapters:
        raise RunError("frameTimesFrom: the recording has no files")
    path = Path(chapters[0]["file"]).parent / name
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        raise RunError(f"frameTimesFrom: cannot read {name!r} next to the recording") from None
    try:
        if name.endswith(".jsonl"):
            t0 = first_frame_host_t(rec.get("telemetry"))
            rows = [r for r in (json.loads(ln) for ln in text.splitlines() if ln.strip()) if r.get("type") == "frame"]
            times = [float(r["frameT"]) - t0 for r in rows]
            cuts = [frame_cutoff(r) - t0 if frame_cutoff(r) == frame_cutoff(r) else nan for r in rows]
            return times, cuts
        doc = json.loads(text)
        vals = [float(v) for v in doc]
        return vals, [nan] * len(vals)
    except (ValueError, TypeError, KeyError):
        raise RunError(f"frameTimesFrom: {name!r} is not a timings.jsonl or a JSON list of seconds") from None


def lens_frame_times(rec: dict[str, Any], name: str) -> list[float] | None:
    """v26.7.0: the video-clock times of the frames the phone's ``LiveSensors`` held when it built its lens
    (``makeRunner``, ``RunInputs.sourceLens``: the median K of every frame ``analyse`` added up to the first
    fully analysed one): the frames the paced scheduler started from the first source frame on
    (``SchedulerPace.isDue``: at least ``1 / fps - 1 / 60`` after the last started one; the warm-up frames add
    their K and return early, so they have no ``frame`` line), the first ``frame`` line included. Replayed
    over the timings file's ``motion`` lines (one per source frame that went through the motion step) with the
    header's ``scheduler`` ("paced-<fps>fps"). None when the file has no such lines, no paced scheduler, or
    the replay does not end on the first ``frame`` line's source frame (the lens then stays the whole
    recording's)."""
    chapters = rec.get("chapters") or []
    if not name or Path(name).name != name or not chapters or not name.endswith(".jsonl"):
        return None
    try:
        text = (Path(chapters[0]["file"]).parent / name).read_text(encoding="utf-8")
        t0 = first_frame_host_t(rec.get("telemetry"))
        fps = 0.0
        first: dict[str, Any] | None = None
        motion: list[float] = []
        for ln in text.splitlines():
            if not ln.strip():
                continue
            d = json.loads(ln)
            kind = d.get("type")
            if kind == "header":
                m = re.fullmatch(r"paced-(\d+(?:\.\d+)?)fps", str(d.get("scheduler") or ""))
                fps = float(m.group(1)) if m else 0.0
            elif kind == "frame" and (first is None or int(d["i"]) < int(first["i"])):
                first = d
            elif kind == "motion":
                motion.append(float(d["frameT"]))
    except (OSError, ValueError, TypeError, KeyError):
        return None
    if fps <= 0 or first is None or not motion:
        return None
    end = float(first["frameT"])
    started: list[float] = []
    for ft in sorted(motion):
        if ft > end + 1e-6:
            break
        if not started or ft - started[-1] >= 1.0 / fps - 1.0 / 60.0:
            started.append(ft)
    if not started or abs(started[-1] - end) > 1e-6:
        return None
    return [x - t0 for x in started]


def read_timings_scheduler(rec: dict[str, Any], name: str) -> str | None:
    """v26.7.0: the ``scheduler`` of a ``*.timings.jsonl`` header ("free", "paced-5fps", ...), None when the file is not a
    timings sidecar, has no header or no such key."""
    if not name.endswith(".jsonl") or Path(name).name != name or not rec.get("chapters"):
        return None
    try:
        with open(Path(rec["chapters"][0]["file"]).parent / name, encoding="utf-8", errors="replace") as f:
            head = json.loads(f.readline())
    except (OSError, ValueError):
        return None
    v = head.get("scheduler") if isinstance(head, dict) and head.get("type") == "header" else None
    return str(v) if isinstance(v, str) and v else None


def read_frame_times_sidecar(rec: dict[str, Any], name: str) -> list[float]:
    """The analysed-frame times (video-clock seconds) of a sidecar in the recording's folder: ``*.timings.jsonl``
    (``common/docs/device-parity.md`` section 4.1: the ``frame`` lines' ``frameT`` host times minus
    ``video.firstFrameHostT``) or a ``*.json`` file holding a list of seconds."""
    return read_frame_timings(rec, name)[0]


def sensor_cutoffs(rec: dict[str, Any], name: str, times: list[float]) -> list[float] | None:
    """The per-frame sensor cutoffs (video clock) aligned with ``times`` (the normalised request's ``frameTimes``:
    sorted, de-duplicated, rounded to 1 us). Two sidecar rows on one rounded time give the later cutoff. None when any
    frame has no cutoff (a ``*.json`` list, or lines without ``t`` / ``totalMs``): the engine then uses its default."""
    raw_t, raw_c = read_frame_timings(rec, name)
    by_t: dict[float, float] = {}
    for t, c in zip(raw_t, raw_c, strict=True):
        k = round(t, 6)
        by_t[k] = max(by_t[k], c) if k in by_t and by_t[k] == by_t[k] else c
    try:
        out = [by_t[round(t, 6)] for t in times]
    except KeyError:
        return None
    return out if all(c == c and abs(c) != float("inf") for c in out) else None  # noqa: PLR0124


def collapse_cutoffs(seen: list[tuple[float, float]]) -> list[float]:
    """Per analysed frame cutoffs from ``(source frame time, cutoff)`` of every tick that got a frame, in tick order:
    ticks that land on the same source frame (the frame time does not advance, the analysis rule) collapse into one
    analysed frame and keep the larger cutoff."""
    out: list[float] = []
    last_t: float | None = None
    for t, c in seen:
        if last_t is not None and t <= last_t + 1e-9:
            out[-1] = max(out[-1], c)
        else:
            out.append(c)
            last_t = t
    return out


def _auto_sidecar(req: dict[str, Any], rec: dict[str, Any]) -> str | None:
    """v26.6.0: the sidecar a request without its own frame schedule (no ``frameTimes`` / ``frameTimesFrom`` / ``fps``)
    analyses: the phone's ``<name>.timings.jsonl`` when the recording has one that holds frames, else None (``constants.FALLBACK_FPS``,
    5 fps since v26.7.0)."""
    if any(req.get(k) is not None for k in ("frameTimes", "frameTimesFrom", "fps")) or not rec.get("timings"):
        return None
    name = Path(str(rec["timings"])).name
    try:
        return name if read_frame_timings(rec, name)[0] else None
    except RunError:
        return None


def _frame_times(req: dict[str, Any], rec: dict[str, Any]) -> tuple[list[float], str | None] | None:
    """See ``_explicit_frame_times``; v26.6.0: a request with no frame schedule of its own takes the phone's sidecar
    list, and falls back to the fixed rate (``constants.FALLBACK_FPS``, 5 fps = the phone's static pace, v26.7.0) when that list is unusable."""
    auto = _auto_sidecar(req, rec)
    if auto is None:
        return _explicit_frame_times(req, rec)
    try:
        return _explicit_frame_times({**req, "frameTimesFrom": auto}, rec)
    except RunError:
        return None


def _explicit_frame_times(req: dict[str, Any], rec: dict[str, Any]) -> tuple[list[float], str | None] | None:
    """v26.5.22: an explicit list of analysed-frame times, from ``frameTimes`` or a ``frameTimesFrom`` sidecar name,
    or None. Sorted, de-duplicated, rounded to 1 us, inside the recording."""
    given, sidecar = req.get("frameTimes"), req.get("frameTimesFrom")
    if given is None and sidecar is None:
        return None
    if given is not None and sidecar is not None:
        raise RunError("give frameTimes or frameTimesFrom, not both")
    if sidecar is not None:
        raw = read_frame_times_sidecar(rec, str(sidecar))
    else:
        if not isinstance(given, list):
            raise RunError("frameTimes must be a list of seconds")
        try:
            raw = [float(v) for v in given]
        except (TypeError, ValueError):
            raise RunError("frameTimes must be a list of numbers") from None
    if not raw or len(raw) > MAX_FRAME_TIMES:
        raise RunError(f"frame times: 1 to {MAX_FRAME_TIMES} values required")
    if any(v != v or abs(v) == float("inf") for v in raw):  # noqa: PLR0124
        raise RunError("frame times must be finite")
    times = sorted({round(v, 6) for v in raw})
    if times[0] < 0 or times[-1] > rec["duration"]:
        raise RunError(f"frame times must lie inside 0 .. {rec['duration']:.1f} s")
    return times, (str(sidecar) if sidecar is not None else None)


def _normalise_request(req: dict[str, Any]) -> dict[str, Any]:
    rec = recordings.get_recording(str(req.get("recording", "")))
    if rec is None:
        raise RunError(f"Unknown recording: {req.get('recording')!r}")
    if not (rec.get("headerDefaults") or {}).get("hfovDeg"):  # v26.6.3: the field of view is the device's lens only
        raise RunError(NO_LENS_MESSAGE)
    if not recordings.has_imu(str(req.get("recording", ""))):  # v26.6.4: a phone always has an IMU; no flow-only pass
        raise RunError(NO_IMU_MESSAGE)
    listed = _frame_times(req, rec)
    if listed is not None:  # the frame list sets the range; ``fps`` is only the observed mean rate
        times = listed[0]
        span = times[-1] - times[0]
        start = times[0]
        end = min(float(rec["duration"]), times[-1] + 1.0 / float(rec.get("fps") or 30.0))
        fps = round((len(times) - 1) / span, 3) if span > 0 else 6.0
    else:
        try:
            start, end = float(req["start"]), float(req["end"])
            fps = (
                constants.FALLBACK_FPS if req.get("fps") is None else float(req["fps"])
            )  # v26.7.0: 5 (the phone's static pace; v26.6.11: 3)
        except (KeyError, TypeError, ValueError):
            raise RunError("start, end and fps must be numbers") from None
    # An end past the footage is clamped (the UI's default range may overshoot
    # a short clip); the clamped value is what gets stored and hashed.
    end = min(end, rec["duration"])
    if not (0 <= start < end):
        raise RunError(f"Range must satisfy 0 <= start < end <= {rec['duration']:.1f}")
    if listed is None and not (0 < fps <= 60):
        raise RunError("fps must be in (0, 60]")
    profile = req.get("profile") or "default"
    if profile not in constants.RESOLUTIONS + constants.PROFILES:
        raise RunError(f"profile must be one of {constants.RESOLUTIONS + constants.PROFILES}")
    orientation = req.get("orientation") or "landscape"
    if orientation not in profiles.ORIENTATIONS:
        raise RunError(f"orientation must be one of {list(profiles.ORIENTATIONS)}")
    side = request_side(req, rec)
    if profile in constants.RESOLUTIONS:
        try:
            profiles.window_spec(rec["width"], rec["height"], int(profile[:-1]), orientation, side)
        except ValueError as e:
            raise RunError(str(e)) from None
    model = req.get("model")
    if model not in {m["path"] for m in models.list_models()}:
        raise RunError(f"Unknown model: {model!r}")
    depth = req.get("depth") or "none"
    if depth in constants.LEGACY_DEPTH or depth in constants.REMOVED_DEPTH:  # v26.5.21: a clear 422, no silent alias
        successor = constants.LEGACY_DEPTH.get(depth, constants.DEFAULT_DEPTH)
        raise RunError(
            f"depth {depth!r} was removed in v26.5.21 (use {successor!r}); one of {list(constants.DEPTH_MODELS)}"
        )
    if depth not in constants.DEPTH_MODELS:
        raise RunError(f"depth must be one of {list(constants.DEPTH_MODELS)}")
    depth_cond = req.get("depthCond") or "imu"
    if depth_cond not in ("imu", "zeros"):
        raise RunError("depthCond must be 'imu' or 'zeros'")
    try:
        kf_every = int(1 if req.get("keyframeEvery") is None else req["keyframeEvery"])
    except (TypeError, ValueError):
        raise RunError("keyframeEvery must be a whole number >= 1") from None
    if kf_every < 1:
        raise RunError("keyframeEvery must be a whole number >= 1")
    request = {"recording": rec["id"], "start": start, "end": end, "model": model, "profile": profile, "fps": fps}
    if kf_every > 1:  # v26.4.9: omitted at 1 so the ids of ordinary requests stay stable
        request["keyframeEvery"] = kf_every
    if listed is not None:  # v26.5.22: omitted without a list so the ids of ordinary requests stay stable
        request["frameTimes"] = listed[0]
        if listed[1] is not None:
            request["frameTimesFrom"] = listed[1]
    if depth != "none":  # omitted for "none" so ids of depth-less requests stay stable
        request["depth"] = depth
    if depth_cond != "imu" and depth in constants.HKM_DEPTH:  # v26.5.19: omitted at "imu" (stable ids)
        request["depthCond"] = depth_cond
    if orientation != "landscape":  # a landscape run is the full frame: its request (and id) stay as they were
        request["orientation"] = orientation
        request["side"] = side  # the window depends on the side
    if req.get("source") is not None:  # v26.7.1: "phone" = the phone's own grids (omitted otherwise: stable ids)
        if req["source"] != "phone":
            raise RunError("source must be 'phone' (or left out)")
        if not (rec.get("timings") and rec.get("stages")):  # ``stages`` is set only with both stage record files
            raise RunError(
                "source 'phone' needs the recording's stage record (.stages.jsonl + .bin) and timings sidecar"
            )
        for k in (
            "orientation",
            "side",
            "keyframeEvery",
            "depthCond",
        ):  # the phone's grids are the whole frame, every frame
            request.pop(k, None)
        request["depth"] = constants.DEFAULT_DEPTH
        request["source"] = "phone"
    return request


def request_side(req: dict[str, Any], rec: dict[str, Any]) -> str:
    """Camera side of a request: its own `side`, else the recording's saved Camera side."""
    side = req.get("side") or recordings.get_settings(rec["id"], "")["cameraSide"]
    if side not in profiles.SIDES:
        raise RunError(f"side must be one of {list(profiles.SIDES)}")
    return str(side)


def run_window(rec: dict[str, Any], request: dict[str, Any]) -> dict[str, Any]:
    """Source-pixel window of a run's request ({x0, y0, w, h})."""
    window: dict[str, Any] = profiles.camera_window(
        rec["width"], rec["height"], request.get("orientation", "landscape"), request.get("side", "center")
    )
    return window


DEVICES = ["gpu", "cpu"]


def _parse_device(req: dict[str, Any]) -> str:
    """The execution device of a request. Not part of the hashed request: it changes speed, not results."""
    # HACKEYE_LAB_DEFAULT_DEVICE: default for requests that name no device (staging Lab runs on CPU); unset = "gpu".
    device = req.get("device") or os.environ.get("HACKEYE_LAB_DEFAULT_DEVICE") or "gpu"
    if device not in DEVICES:
        raise RunError(f"device must be one of {DEVICES}")
    return str(device)


def _cpu_threads() -> int:
    return int(os.environ.get("HACKEYE_LAB_CPU_THREADS") or max(1, (os.cpu_count() or 2) - 2))


def _run_id(request: dict[str, Any]) -> str:
    mtime = Path(request["model"]).stat().st_mtime
    canon = (
        json.dumps({**request, "analysisVersion": constants.ANALYSIS_VERSION}, sort_keys=True, separators=(",", ":"))
        + f"|{mtime}"
    )
    return hashlib.sha1(canon.encode()).hexdigest()[:12]
