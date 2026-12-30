"""Recordings of the Lab: discovery in MEDIA_DIR, per-recording settings, sensor cache path.

Moved from lab/recordings.py (the proxy builder stays there until p5-03). `LAB_DIR` here is the recordings module's
own global (`recordings.LAB_DIR` forwards to it); it is independent of `lab.store.runs.LAB_DIR` and
`lab.features.reviews.LAB_DIR`.

A recording is one video file (``chapters`` keeps one entry: file, start 0, duration, frames; the duration is
`frames / fps`, not the container duration, so the analysis reader can address a frame by index and land on the same
`t` the proxy plays at). v26.6.2: GoPro recordings (GOPR / GP chapter groups, GPMF telemetry) are no longer supported.

v26.5.0: a recording may also be a folder ``<media>/<name>/`` (or ``<media>/iphone/<name>/``) holding ``<name>.mov`` +
``<name>.telemetry.jsonl`` [+ ``<name>.lidar.bin``] written by the HackEye app's Capture feed (iPhone; Meta glasses
``<Location>-<side>-meta-<NNNN>``). Its header gives the device, mount, lens (hfov from ``K``) and the part chain
(``segment``); a loose video file (a telemetry file beside it makes it a phone recording) is its own recording.

Metadata comes from cv2.VideoCapture properties (header only, no decoding)
and is cached per (path, mtime, size) because listing runs on every page load.
"""

from __future__ import annotations

import contextlib
import json
import math
import os
import re
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

import profiles
from engine.egosignals import npzcache
from lab.store.util import _atomic_write_json

MEDIA_DIR = Path(os.environ.get("HACKEYE_MEDIA_DIR", "/media"))
LAB_DIR = Path(os.environ.get("HACKEYE_LAB_DIR", "/debug/lab"))
VIDEO_EXTENSIONS = {".mp4", ".mov", ".m4v", ".mkv", ".avi"}


def _log(msg: str) -> None:
    print(f"[recordings] {msg}", file=sys.stderr, flush=True)


def sensors_path(rec_id: str) -> Path:
    return LAB_DIR / "sensors" / f"{rec_id}.npz"


def _pack_sensors(got: dict[str, Any] | None, key: str) -> dict[str, Any]:
    """The npz form of a sensors dict: arrays as they are, every other extra (source, imu, lens, ...) in one JSON
    string."""
    arrays = {k: v for k, v in (got or {}).items() if isinstance(v, np.ndarray)}
    extras = {k: v for k, v in (got or {}).items() if not isinstance(v, np.ndarray)}
    out: dict[str, Any] = {**arrays, "_src": np.array(key)}
    if extras:
        out["_extras"] = np.array(json.dumps(extras, default=_json_default))
    return out


def _json_default(o: Any) -> Any:
    if isinstance(o, np.generic):
        return o.item()
    if isinstance(o, np.ndarray):
        return o.tolist()
    raise TypeError(type(o).__name__)


def _unpack_sensors(cached: dict[str, Any]) -> dict[str, Any] | None:
    """The sensors dict of a cache file (arrays + the JSON extras); None for the empty marker."""
    if "gyro" not in cached:
        return None
    out = {k: v for k, v in cached.items() if k not in ("_src", "_extras")}
    if "_extras" in cached:
        out.update(json.loads(str(cached["_extras"])))
    return out


def _iphone_module_stamp(name: str = "iphone") -> str:
    """mtime of the phone extractor (``iphone`` / ``android``): a change of its mapping rebuilds the cache."""
    try:
        import importlib

        mod = importlib.import_module(f"engine.egosignals.{name}")
        return str(int(Path(str(mod.__file__)).stat().st_mtime))
    except (ImportError, OSError, TypeError, AttributeError):
        return "0"


def sensors_for(rec_id: str) -> dict[str, Any] | None:
    """v26.2.11: the device telemetry of a recording on the recording's time line, cached in
    ``LAB_DIR/sensors/<recId>.npz`` (kept across version wipes like the proxies; the cache records the source
    files' size / mtime and is rebuilt when they change). v26.5.0 dispatches on the recording's ``source``: an
    ``iphone`` / ``meta`` folder recording reads its ``.telemetry.jsonl`` (``engine.egosignals.iphone.extract``; an
    ``android`` one (v26.5.5) goes through ``engine.egosignals.mobile.extract`` to the Android reader,
    the host IMU; its non-array extras ``source`` / ``imu`` / ``lens`` / ... are kept in the cache as one JSON
    string). None for a recording without telemetry (an empty marker is cached too) or an unknown id."""
    rec = get_recording(rec_id)
    if rec is None:
        return None
    tele = str(rec.get("telemetry") or "")
    phone = rec.get("source") in ("iphone", "meta", "android") and bool(tele)
    android = rec.get("source") == "android"
    if not phone:
        return None
    st = Path(tele).stat()
    key = (
        f"android|{tele}|{st.st_size}|{int(st.st_mtime)}|{_iphone_module_stamp('android')}"
        if android
        else f"iphone|{tele}|{st.st_size}|{int(st.st_mtime)}|{_iphone_module_stamp()}"
    )
    path = sensors_path(rec_id)
    cached = npzcache.load(path)
    if cached is not None and str(cached.get("_src", "")) == key:
        return _unpack_sensors(cached)
    from engine.egosignals import iphone, mobile  # lazy

    got: dict[str, Any] | None
    try:
        got = mobile.extract(tele) if android else iphone.extract(tele)
    except Exception as exc:  # an unreadable telemetry file is "no sensors", not a failed run
        _log(f"{rec_id}: telemetry unreadable ({exc!r})")
        got = None
    npzcache.save(path, _pack_sensors(got, key))
    return got


# --------------------------------------------------------------------------
# Discovery
# --------------------------------------------------------------------------


@dataclass
class _VideoInfo:
    width: int
    height: int
    fps: float
    frames: int


_info_cache: dict[tuple[str, float, int], _VideoInfo] = {}


def _probe(path: Path) -> _VideoInfo | None:
    st = path.stat()
    key = (str(path), st.st_mtime, st.st_size)
    if key in _info_cache:
        return _info_cache[key]
    cap = cv2.VideoCapture(str(path))
    try:
        if not cap.isOpened():
            return None
        info = _VideoInfo(
            width=int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)),
            height=int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)),
            fps=float(cap.get(cv2.CAP_PROP_FPS)),
            frames=int(cap.get(cv2.CAP_PROP_FRAME_COUNT)),
        )
    finally:
        cap.release()
    if info.fps <= 0 or info.frames <= 0:
        return None
    _info_cache[key] = info
    return info


# --- folder recordings of the HackEye app (v26.5.0, rule 4) ---------------------------------------------

_header_cache: dict[tuple[str, float, int], dict[str, Any] | None] = {}


def read_header(telemetry: Path) -> dict[str, Any] | None:
    """The first line of a ``.telemetry.jsonl`` (type ``header``) plus ``_K``: the MEDIAN ``K`` ([fx, fy, cx, cy]) of
    every frame line (v26.5.1: the same K the run's Lens is built from, ``egosignals.iphone.lens_from``, so the header's
    default hfov and the Lens agree; the first frame's K alone differs by up to 1 deg of hfov, the focus breathes in the
    first frames). None when the file is unreadable or its first line is no header. Cached per (path, mtime, size)."""
    try:
        st = telemetry.stat()
    except OSError:
        return None
    key = (str(telemetry), st.st_mtime, st.st_size)
    if key in _header_cache:
        return _header_cache[key]
    header: dict[str, Any] | None = None
    try:
        with telemetry.open("r", encoding="utf-8", errors="replace") as f:
            first = json.loads(f.readline())
            if isinstance(first, dict) and first.get("type") == "header":
                header = first
                ks: list[list[float]] = []
                for line in f:
                    if '"frame"' not in line:
                        continue
                    try:
                        d = json.loads(line)
                    except ValueError:
                        continue  # a truncated last line
                    k = d.get("K") if isinstance(d, dict) and d.get("type") == "frame" else None
                    if isinstance(k, list) and len(k) == 4:
                        try:
                            ks.append([float(v) for v in k])
                        except (TypeError, ValueError):
                            continue
                if ks:
                    arr = np.array(ks, dtype=float)
                    arr = arr[np.isfinite(arr).all(axis=1)]
                    if len(arr):
                        header["_K"] = [float(v) for v in np.median(arr, axis=0)]
    except (OSError, ValueError):
        header = None
    _header_cache[key] = header
    return header


def _hfov_from_header(header: dict[str, Any], width: int, height: int) -> float | None:
    """Horizontal field of view (deg, 1 decimal) of the written frame: 2 atan(w / 2 fx) from the frame ``K``
    (upright pixels), else from ``lensCalibration`` scaled to the frame, else the camera's ``fieldOfViewDeg`` for a
    landscape frame."""
    fx: float | None = None
    k = header.get("_K")
    if k and k[0] > 0:
        fx = float(k[0])
    else:
        lc = (header.get("camera") or {}).get("lensCalibration") or {}
        try:
            ref = lc["intrinsicMatrixReferenceDimensions"]
            fx = float(lc["intrinsicMatrix"][0][0]) * width / float(ref["w"])
        except (KeyError, IndexError, TypeError, ValueError, ZeroDivisionError):
            fx = None
    if fx and fx > 0 and width > 0:
        return round(math.degrees(2 * math.atan(width / (2 * fx))), 1)
    fov = (header.get("camera") or {}).get("fieldOfViewDeg")
    if isinstance(fov, (int, float)) and fov > 0 and width >= height:
        return round(float(fov), 1)
    return None


def header_defaults(header: dict[str, Any] | None, width: int, height: int, source: str) -> dict[str, Any]:
    """The settings a recording's header fixes (rule 3 and the mount): cameraLocation / cameraSide / userHeightM
    from ``mount``, hfovDeg + projection from the lens (an iPhone is rectilinear), orientation portrait
    for a native portrait file. Only keys the header really gives; {} without a header."""
    out: dict[str, Any] = {}
    if height > width:
        out["orientation"] = "portrait"
    if not header:
        return out
    mount = header.get("mount") or {}
    loc = str(mount.get("location") or "").lower()
    if loc and loc in _body_locations():
        out["cameraLocation"] = loc
    side = str(mount.get("side") or "").lower()
    if side in ("left", "center", "right"):
        out["cameraSide"] = side
    uh = mount.get("userHeightM")
    if isinstance(uh, (int, float)) and not isinstance(uh, bool) and 1.0 <= uh <= 2.3:
        out["userHeightM"] = float(uh)
    # v26.5.14: mount.sex and mount.stepSize (older apps) are ignored
    hfov = _hfov_from_header(header, width, height)
    if hfov is not None and 10 < hfov < 180:
        out["hfovDeg"] = hfov
        if source in ("iphone", "android"):
            out["projection"] = "rectilinear"
    return out


def _folder_candidates() -> list[Path]:
    """Recording folders: ``<media>/<name>/`` and ``<media>/iphone/<name>/`` / ``<media>/android/<name>/`` (a folder
    named ``iphone`` / ``android`` that has no video of its own is a container)."""
    found: list[Path] = []
    try:
        top = sorted(p for p in MEDIA_DIR.iterdir() if p.is_dir())
    except OSError:
        return found
    for d in top:
        if d.name.lower() in ("iphone", "android") and not _folder_video(d):
            with contextlib.suppress(OSError):
                found.extend(sorted(p for p in d.iterdir() if p.is_dir()))
        else:
            found.append(d)
    return found


def _folder_video(folder: Path) -> Path | None:
    """The video of a recording folder: ``<name>.<ext>`` with name = the folder's, else the only video file in it."""
    try:
        vids = sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in VIDEO_EXTENSIONS)
    except OSError:
        return None
    for p in vids:
        if p.stem == folder.name:
            return p
    return vids[0] if len(vids) == 1 else None


def _source_of(name: str, header: dict[str, Any] | None) -> str:
    h = header or {}
    dev = str((h.get("camera") or {}).get("deviceType") or "")
    if dev == "metaGlasses" or re.search(r"-meta-\d+$", name):
        return "meta"
    # v26.5.5 (spec v2): the header's platform, a v1 file has none (iOS); an android spec string or name also counts
    if (
        str(h.get("platform") or "").lower() == "android"
        or "android" in str(h.get("spec") or "").lower()
        or re.search(r"-android-\d+$", name)
    ):
        return "android"
    return "iphone"


def _depth_file(base: Path) -> Path:
    """The depth file of a recording: ``<stem>.lidar.bin`` (iOS), else ``<stem>.depth.bin`` (Android, spec v2)."""
    lid = base.with_name(f"{base.stem}.lidar.bin")
    return lid if lid.is_file() else base.with_name(f"{base.stem}.depth.bin")


def _depth_enabled(header: dict[str, Any] | None) -> bool:
    h = header or {}
    return bool(((h.get("depth") or h.get("lidar")) or {}).get("enabled", True))


def _phone_extras(
    rec: dict[str, Any], header: dict[str, Any] | None, telemetry: Path | None, lidar: Path | None
) -> None:
    """The v26.5.0 fields of a recording dict that has (or may have) a HackEye telemetry file."""
    h = header or {}
    dev = h.get("device") or {}
    rec["telemetry"] = str(telemetry) if telemetry else None
    rec["lidar"] = str(lidar) if lidar else None
    rec["device"] = dev.get("marketing") or dev.get("model") or None
    rec["startUtc"] = (h.get("start") or {}).get("utc")
    # v26.5.6: for the Lab's recording line: the phone platform and the depth sensor the header names (None when none)
    src = rec.get("source")
    rec["platform"] = "android" if src == "android" else ("ios" if src in ("iphone", "meta") else None)
    rec["depthSensor"] = str(((h.get("depth") or h.get("lidar")) or {}).get("sensor") or "") or None
    # HKA26.2 (L2): the live workflow's sidecars next to the video (file refs; a file check only, never parsed here)
    chapters = rec.get("chapters") or []
    vid = Path(chapters[0]["file"]) if len(chapters) == 1 else None
    for key in ("timings", "live"):
        side = vid.with_name(f"{vid.stem}.{key}.jsonl") if vid is not None else None
        rec[key] = str(side) if side is not None and side.is_file() else None
    # v26.7.1: the phone's stage record (device-parity 4.4): a "phone grids" run needs it (a file check only)
    stg = vid.with_name(f"{vid.stem}.stages.jsonl") if vid is not None else None
    rec["stages"] = str(stg) if stg is not None and stg.is_file() and stg.with_suffix(".bin").is_file() else None
    seg = h.get("segment") or None
    rec["segment"] = (
        {"session": seg.get("session"), "part": seg.get("part"), "previous": seg.get("previous")}
        if isinstance(seg, dict)
        else None
    )
    rec["headerDefaults"] = header_defaults(header, rec["width"], rec["height"], rec["source"])


def _link_segments(recs: list[dict[str, Any]]) -> None:
    """Part k of n and the ids of the previous / next parts (rule 5), over the recordings found. ``n`` counts the
    parts of the session that are in the library (``partial`` when a referenced previous part is missing)."""
    sessions: dict[str, list[dict[str, Any]]] = {}
    for r in recs:
        seg = r.get("segment")
        if seg and seg.get("session"):
            sessions.setdefault(seg["session"], []).append(r)
    ids = {r["id"] for r in recs}
    for parts in sessions.values():
        parts.sort(key=lambda r: (r["segment"].get("part") or 0, r["id"]))
        for r in parts:
            seg = r["segment"]
            seg["count"] = len(parts)
            seg["total"] = max(len(parts), *((p["segment"].get("part") or 0) for p in parts))
            prev = seg.get("previous")
            seg["prevId"] = prev if prev in ids else None
            seg["partial"] = bool(prev) and prev not in ids
            seg["nextId"] = next((o["id"] for o in parts if o["segment"].get("previous") == r["id"]), None)


def _scan_folders() -> list[dict[str, Any]]:
    recs: list[dict[str, Any]] = []
    for d in _folder_candidates():
        video = _folder_video(d)
        if video is None:
            continue
        info = _probe(video)
        if info is None:
            _log(f"skipping unreadable file {video}")
            continue
        tele = d / f"{video.stem}.telemetry.jsonl"
        header = read_header(tele) if tele.is_file() else None
        lidar_file = _depth_file(video)
        enabled = _depth_enabled(header)
        dur = info.frames / info.fps
        source = _source_of(d.name, header) if header is not None else "video"
        rec = {
            "id": d.name,
            "name": (header or {}).get("name") or d.name,
            "source": source,
            "chapters": [{"file": str(video), "start": 0.0, "duration": round(dur, 6), "frames": info.frames}],
            "duration": round(dur, 3),
            "width": info.width,
            "height": info.height,
            "fps": round(info.fps, 3),
            "orientationNative": "portrait" if info.height > info.width else "landscape",
            "inputSizes": _input_sizes(info.width, info.height),
            "inputSizesPortrait": _input_sizes(info.width, info.height, "portrait"),
            "nameHints": name_hints(d.name),
        }
        _phone_extras(
            rec, header, tele if header is not None else None, lidar_file if lidar_file.is_file() and enabled else None
        )
        recs.append(rec)
    return recs


PARITY_REASON = "before app 26.5: no parity records (training / scenarios only)"
_parity_cache: dict[tuple[str, float, int, str, float, int], bool] = {}


def _has_parity_records(timings: Path, stages: Path) -> bool:
    """v26.7.1: the recording carries the full parity records of app 26.5+: the timings sidecar has a ``runner`` line
    AND the stage record's frame lines carry the ``lidar`` key (device-parity 4.4 / 4.5). Read from the data: the first
    frame line of the stage record (the key is on every frame line, null without LiDAR) and the timings file up to its
    first ``runner`` line. Cached per (path, mtime, size) of both files."""
    try:
        st, ss = timings.stat(), stages.stat()
    except OSError:
        return False
    key = (str(timings), st.st_mtime, st.st_size, str(stages), ss.st_mtime, ss.st_size)
    if key not in _parity_cache:
        ok = False
        try:
            with stages.open("r", encoding="utf-8", errors="replace") as f:
                f.readline()
                for line in f:
                    d = json.loads(line)
                    if d.get("type") == "frame":
                        ok = "lidar" in d
                        break
            if ok:
                ok = False
                with timings.open("r", encoding="utf-8", errors="replace") as f:
                    for line in f:
                        if '"runner"' in line and json.loads(line).get("type") == "runner":
                            ok = True
                            break
        except (OSError, ValueError):
            ok = False
        _parity_cache[key] = ok
    return _parity_cache[key]


def _recorded_at(rec: dict[str, Any]) -> tuple[float, str]:
    """When a recording was made, for the list order (v26.7.1): the telemetry header's ``start.utc`` when it has one
    (``"telemetry"``), else the video file's mtime (``"mtime"``). (epoch seconds, source)."""
    utc = rec.get("startUtc")
    if utc:
        try:
            return datetime.fromisoformat(str(utc).replace("Z", "+00:00")).timestamp(), "telemetry"
        except ValueError:
            pass
    try:
        return Path(rec["chapters"][0]["file"]).stat().st_mtime, "mtime"
    except (OSError, KeyError, IndexError):
        return 0.0, "mtime"


def _mark(rec: dict[str, Any]) -> None:
    """``recordedAt`` / ``recordedAtSource`` and ``parity`` / ``parityReason`` of a recording dict."""
    rec["recordedAt"], rec["recordedAtSource"] = _recorded_at(rec)
    t, st = rec.get("timings"), rec.get("stages")
    ok = bool(t and st and _has_parity_records(Path(t), Path(st)))
    rec["parity"] = ok
    rec["parityReason"] = None if ok else PARITY_REASON


def scan_recordings() -> list[dict[str, Any]]:
    """Recordings (without proxy state) found in MEDIA_DIR, sorted by id: loose video files (with a
    ``<stem>.telemetry.jsonl`` beside them = a HackEye app recording) and, v26.5.0, recording folders."""
    recs: list[dict[str, Any]] = []
    if MEDIA_DIR.is_dir():
        for p in sorted(MEDIA_DIR.iterdir()):
            if not (p.is_file() and p.suffix.lower() in VIDEO_EXTENSIONS):
                continue
            info = _probe(p)
            if info is None:
                _log(f"skipping unreadable file {p}")
                continue
            rec_id = p.stem
            dur = info.frames / info.fps
            tele = p.with_name(f"{p.stem}.telemetry.jsonl")
            header = read_header(tele) if tele.is_file() else None
            lidar_file = _depth_file(p)
            rec = {
                "id": rec_id,
                "name": rec_id,
                "source": _source_of(rec_id, header) if header else "video",
                "chapters": [{"file": str(p), "start": 0.0, "duration": round(dur, 6), "frames": info.frames}],
                "duration": round(dur, 3),
                "width": info.width,
                "height": info.height,
                "fps": round(info.fps, 3),
                "orientationNative": "portrait" if info.height > info.width else "landscape",
                "inputSizes": _input_sizes(info.width, info.height),
                "inputSizesPortrait": _input_sizes(info.width, info.height, "portrait"),
                "nameHints": name_hints(rec_id),
            }
            _phone_extras(
                rec, header, tele if header else None, lidar_file if header and lidar_file.is_file() else None
            )
            recs.append(rec)
    recs.extend(r for r in _scan_folders() if r["id"] not in {x["id"] for x in recs})
    for r in recs:
        _mark(r)
    recs.sort(key=lambda r: (-r["recordedAt"], r["id"]))  # v26.7.1: newest first
    _link_segments(recs)
    return recs


_NAME = re.compile(r"^([A-Za-z]+)-(left|center|right)-(?:(?:iphone|meta|android)-)?\d+$", re.IGNORECASE)


def name_hints(rec_id: str) -> dict[str, str]:
    """Body location and camera side encoded in a recording name ``<Location>-<side>-<nnnn>`` ({} when it has none)."""
    m = _NAME.match(rec_id)
    return {"cameraLocation": m.group(1).lower(), "cameraSide": m.group(2).lower()} if m else {}


def _input_sizes(width: int, height: int, orientation: str = "landscape") -> dict[str, list[int]]:
    """Model input (w, h) per offered resolution of the full frame (landscape) or the portrait window; options that
    would upscale are omitted."""
    sizes: dict[str, list[int]] = {}
    for n in profiles.SHORT_SIDE_OPTIONS:
        try:
            spec = profiles.window_spec(width, height, n, orientation)
        except ValueError:
            continue
        sizes[f"{n}p"] = [spec.dst_w, spec.dst_h]
    return sizes


def _proxy_status(rec_id: str) -> dict[str, Any]:
    """The proxy state of a recording; the proxy builder lives in the flat `lab.recordings` (lab.jobs from p5-03)."""
    from lab import recordings as flat

    status: dict[str, Any] = flat.proxy_status(rec_id)
    return status


def list_recordings() -> list[dict[str, Any]]:
    recs = scan_recordings()
    for rec in recs:
        rec["proxy"] = _proxy_status(rec["id"])
    return recs


def get_recording(rec_id: str) -> dict[str, Any] | None:
    for rec in scan_recordings():
        if rec["id"] == rec_id:
            rec["proxy"] = _proxy_status(rec_id)
            return rec
    return None


def recording_frame_at(rec: dict[str, Any], t: float) -> tuple[str, float]:
    """Map recording time `t` to (chapter file, time inside that chapter).
    Times past the end clamp to the last chapter's end."""
    chapters = rec["chapters"]
    for ch in chapters:
        if t < ch["start"] + ch["duration"]:
            return ch["file"], max(0.0, t - ch["start"])
    last = chapters[-1]
    return last["file"], last["duration"]


# --------------------------------------------------------------------------
# Per-recording settings (§4)
# --------------------------------------------------------------------------


def _settings_path(rec_id: str) -> Path:
    return LAB_DIR / "recordings" / f"{rec_id}.json"


def _body_locations() -> list[str]:
    try:
        import collision

        return list((collision.load_config().get("body") or {}).get("cameraLocations", {}))
    except Exception:  # no config: no location default
        return []


def _distance_defaults() -> tuple[str, bool]:
    """The object distance and horizon switch of collision.json (distance.objectDistance / useHorizon)."""
    try:
        import collision

        d = collision.load_config().get("distance", {})
        return d.get("objectDistance", "depth"), bool(d.get("useHorizon", True))
    except Exception:  # no config: the v26.2.2 behaviour
        return "depth", True


def _header_defaults_of(rec_id: str) -> dict[str, Any]:
    """The settings the recording's header fixes ({} for a recording without one)."""
    for rec in scan_recordings():
        if rec["id"] == rec_id:
            hd: dict[str, Any] = rec.get("headerDefaults") or {}
            return hd
    return {}


# a stored value that means "not chosen": the header default shows through (v26.5.0)
_UNSET = {
    "userHeightM": None,
    "cameraLocation": None,
    "projection": "auto",
}


def get_settings(rec_id: str, default_mount: str) -> dict[str, Any]:
    """Stored settings, or the defaults when nothing was saved. Camera location and side default from the recording
    header (v26.5.0: ``mount``, hfov from ``K``, portrait for a native portrait file), else from the recording name
    (``Chest-center-0004``: chest, center) where the body calibration has that location. A stored null hfov / user
    height / location (or projection auto) means "not chosen" and the header value stays."""
    hints = name_hints(rec_id)
    location: str | None = hints.get("cameraLocation")
    if location not in _body_locations():
        location = None
    obj_dist, use_h = _distance_defaults()
    defaults: dict[str, Any] = {
        "mount": default_mount,
        "hfovDeg": None,
        "cameraHeightM": None,
        "stepLengthM": None,
        "projection": "auto",
        "distanceSource": "depth",
        "userHeightM": None,
        "cameraLocation": location,
        "cameraSide": hints.get("cameraSide", "center"),
        "orientation": "landscape",
        "objectDistance": obj_dist,
        "useHorizon": use_h,
    }
    hd = _header_defaults_of(rec_id)
    defaults.update({k: v for k, v in hd.items() if k in defaults})
    defaults["hfovDeg"] = lens_hfov(rec_id)  # v26.6.3: the device lens only (header hfov); a stored value is ignored
    try:
        stored = json.loads(_settings_path(rec_id).read_text())
    except (OSError, ValueError):
        return defaults
    out = {**defaults}
    for k in defaults:
        if k in stored and not (k in hd and k in _UNSET and stored[k] == _UNSET[k]):
            out[k] = stored[k]
    out["mount"] = default_mount  # v26.6.2: a label only; an old stored mount ("head") is ignored
    out["hfovDeg"] = defaults["hfovDeg"]
    return out


def lens_hfov(rec_id: str) -> float | None:
    """The recording's field of view from its lens (header hfov / frame K), or None (it cannot be analysed)."""
    v = ((get_recording(rec_id) or {}).get("headerDefaults") or {}).get("hfovDeg")
    return float(v) if isinstance(v, (int, float)) else None


def has_imu(rec_id: str) -> bool:
    """v26.6.4: does the recording carry a usable IMU (a gyroscope and an accelerometer with the sample counts the
    engine's ego series
    needs)? A phone always has one; a recording without it cannot be analysed (the flow-only pass is gone)."""
    sens = sensors_for(rec_id)
    return (
        sens is not None
        and "gyro" in sens
        and "accl" in sens
        and len(sens.get("gyro_t", ())) >= 200
        and len(sens.get("accl_t", ())) >= 100
    )


def settings_from_recording(rec_id: str, settings: dict[str, Any]) -> list[str]:
    """The setting keys whose value is the one the recording's header gives (the UI labels them "from recording")."""
    hd = _header_defaults_of(rec_id)
    return sorted(k for k, v in hd.items() if settings.get(k) == v)


def save_settings(rec_id: str, settings: dict[str, Any]) -> None:
    _atomic_write_json(_settings_path(rec_id), settings)
