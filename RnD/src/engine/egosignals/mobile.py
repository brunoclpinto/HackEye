"""Platform-neutral phone recordings (spec v2, ``common/docs/iphone-recording.md`` section 9 and
``common/docs/android-recording.md``; v26.5.5 W3): one facade over the ``iphone`` and ``android`` readers.

``platform_of(header)`` is ``header["platform"]`` ("ios" | "android"); a v1 file has none and is "ios" (an ``android``
in the ``spec`` string also counts). ``extract(path)`` returns the sensors dict of either platform with the same keys
(see ``iphone.extract``); the iPhone path is the unchanged ``iphone.extract``. ``open_depth`` opens ``<name>.lidar.bin``
(iOS) or ``<name>.depth.bin`` (Android): the same ``HELIDAR1`` container, the header JSON carries ``sensor`` ("lidar" |
"tof" | "arcore"; absent = "lidar").
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any

from engine.egosignals import android, iphone, lidar

if TYPE_CHECKING:
    import os

PLATFORMS = ("ios", "android")


def platform_of(header: dict[str, Any] | None) -> str:
    """ "ios" or "android" for a telemetry header (v1 files and unknown values: "ios")."""
    h = header or {}
    p = str(h.get("platform") or "").lower()
    if p in PLATFORMS:
        return p
    return "android" if "android" in str(h.get("spec") or "").lower() else "ios"


def read_header(path: str) -> dict[str, Any]:
    """The header line of a telemetry file ({} when there is none)."""
    try:
        for o in iphone._lines(path):
            if o["type"] == "header":
                return o
            break
    except OSError:
        pass
    return {}


def extract(path: str) -> dict[str, Any] | None:
    """The sensors dict of a recording's telemetry file, dispatched on the header's platform."""
    if platform_of(read_header(path)) == "android":
        return android.extract(path)
    return iphone.extract(path)


def depth_sensor(header: dict[str, Any] | None) -> str:
    """The depth sensor a recording declares: ``depth.sensor`` (v2), else "lidar" when the v1 ``lidar`` block exists,
    else "" (no depth)."""
    h = header or {}
    d = h.get("depth") or {}
    if d.get("sensor"):
        return str(d["sensor"])
    return "lidar" if h.get("lidar") else ""


def first_frame_t(path: str) -> float:
    """``video.firstFrameHostT`` of a telemetry header: the time of video frame 0 in the clock of the frame lines and
    the depth records (the host clock on iOS, the camera clock on Android). 0.0 when unreadable."""
    try:
        t = float(((read_header(path) or {}).get("video") or {}).get("firstFrameHostT") or 0.0)
    except (OSError, TypeError, ValueError):
        return 0.0
    return t if math.isfinite(t) else 0.0


def open_depth(depth_path: str | os.PathLike[str], telemetry_path: str | None = None) -> lidar.LidarReader:
    """The depth reader of a recording (iOS LiDAR, Android ToF / ARCore), with video times anchored to the telemetry's
    ``video.firstFrameHostT``."""
    return lidar.open(depth_path, first_frame_t(telemetry_path) if telemetry_path else 0.0)
