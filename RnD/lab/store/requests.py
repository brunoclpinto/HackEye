"""Run request validation, the run id and the request-derived helpers (moved verbatim from lab/analysis.py).

Reads `recordings.get_recording`, `models.list_models` and the constants as attributes of their store modules at call
time, so the patches tests make on the flat modules (which forward here) are seen.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

import profiles
from lab.store import constants, models, recordings
from lab.store.errors import RunError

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


def read_frame_times_sidecar(rec: dict[str, Any], name: str) -> list[float]:
    """The analysed-frame times (video-clock seconds) of a sidecar in the recording's folder: ``*.timings.jsonl``
    (``common/docs/device-parity.md`` section 4.1: the ``frame`` lines' ``frameT`` host times minus
    ``video.firstFrameHostT``) or a ``*.json`` file holding a list of seconds."""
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
            rows = [json.loads(ln) for ln in text.splitlines() if ln.strip()]
            return [float(r["frameT"]) - t0 for r in rows if r.get("type") == "frame"]
        doc = json.loads(text)
        return [float(v) for v in doc]
    except (ValueError, TypeError, KeyError):
        raise RunError(f"frameTimesFrom: {name!r} is not a timings.jsonl or a JSON list of seconds") from None


def _frame_times(req: dict[str, Any], rec: dict[str, Any]) -> tuple[list[float], str | None] | None:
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
    listed = _frame_times(req, rec)
    if listed is not None:  # the frame list sets the range; ``fps`` is only the observed mean rate
        times = listed[0]
        span = times[-1] - times[0]
        start = times[0]
        end = min(float(rec["duration"]), times[-1] + 1.0 / float(rec.get("fps") or 30.0))
        fps = round((len(times) - 1) / span, 3) if span > 0 else 6.0
    else:
        try:
            start, end, fps = float(req["start"]), float(req["end"]), float(req.get("fps", 6.0))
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
