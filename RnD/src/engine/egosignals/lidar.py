"""Reader of the iPhone ``<name>.lidar.bin`` (spec ``common/docs/iphone-recording.md`` section 5, v26.5.0 W1).

Layout (little-endian, append-only): ``HELIDAR1``, uint32 n, n bytes of JSON; then records ``DFRM``, f64 t (host time),
f64 videoT (host time of the synchronised video frame or NaN), u16 w, u16 h, f32 fx fy cx cy, u8 hasConfidence + 3 pad
bytes, w*h float16 depth (m; 0 / NaN = no measurement), then w*h uint8 confidence when hasConfidence = 1.

The files are large (1.5 GB for 15 min), so ``open`` only scans the record headers (seeks, no payload reads) and
``read`` maps one record's payload with ``np.memmap``. A truncated last record (or anything after a bad record magic)
is dropped. LiDAR is optional (v26.5.0 rule 2): callers must handle "no file".

Times: the index keeps host times. ``at_video_t`` takes VIDEO time, so the reader needs ``first_frame_host_t``
(``video.firstFrameHostT`` of the telemetry header); the default 0.0 means "times are already video times".
"""

from __future__ import annotations

import json
import os
import struct
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import numpy.typing as npt

MAGIC = b"HELIDAR1"
REC_MAGIC = b"DFRM"
_REC = struct.Struct("<4sddHHffffB3x")  # 44 bytes
REC_SIZE = _REC.size
MAX_VIDEO_GAP_S = 0.070

Arr = npt.NDArray[Any]


@dataclass
class LidarReader:
    path: str
    header: dict[str, Any]
    first_frame_host_t: float
    # index, one entry per complete record
    offset: Arr = field(repr=False)  # payload start (depth) in the file
    t: Arr = field(repr=False)  # host time of the depth frame
    video_t_host: Arr = field(repr=False)  # host time of the synchronised video frame (NaN -> t)
    w: Arr = field(repr=False)
    h: Arr = field(repr=False)
    has_conf: Arr = field(repr=False)
    k4: Arr = field(repr=False)  # (n, 4) fx fy cx cy

    def __len__(self) -> int:
        return len(self.t)

    @property
    def video_t(self) -> Arr:
        """Per record: video time (s) of the synchronised video frame (the depth time when videoT is NaN)."""
        vt = np.where(np.isfinite(self.video_t_host), self.video_t_host, self.t)
        return np.asarray(vt - self.first_frame_host_t, dtype=float)

    @property
    def index(self) -> dict[str, Arr]:
        return {
            "offset": self.offset,
            "t": self.t,
            "videoT": self.video_t_host,
            "w": self.w,
            "h": self.h,
            "hasConfidence": self.has_conf,
        }

    def read(self, k: int) -> tuple[Arr, Arr | None, float, float, float, float]:
        """(depth float32 metres with NaN = no measurement, confidence uint8 or None, fx, fy, cx, cy) of record k."""
        if not -len(self) <= k < len(self):
            raise IndexError(k)
        k %= len(self)
        w, h, off = int(self.w[k]), int(self.h[k]), int(self.offset[k])
        n = w * h
        d16 = np.memmap(self.path, dtype="<f2", mode="r", offset=off, shape=(h, w))
        depth = np.array(d16, dtype=np.float32)
        del d16
        depth[(depth == 0) | ~np.isfinite(depth)] = np.nan
        conf = None
        if self.has_conf[k]:
            c8 = np.memmap(self.path, dtype=np.uint8, mode="r", offset=off + 2 * n, shape=(h, w))
            conf = np.array(c8)
            del c8
        fx, fy, cx, cy = (float(v) for v in self.k4[k])
        return depth, conf, fx, fy, cx, cy

    def nearest(self, t: float) -> tuple[int, float] | None:
        """(record, |video time - t|) of the record whose video frame is nearest to video time ``t``."""
        if not len(self):
            return None
        vt = self.video_t
        order = np.argsort(vt, kind="stable")
        s = vt[order]
        j = int(np.searchsorted(s, t))
        cand = [c for c in (j - 1, j) if 0 <= c < len(s)]
        best = min(cand, key=lambda c: abs(s[c] - t))
        return int(order[best]), float(abs(s[best] - t))

    def at_video_t(self, t: float, max_gap_s: float = MAX_VIDEO_GAP_S) -> int | None:
        """Record index nearest to video time ``t`` within ``max_gap_s`` (70 ms), else None."""
        r = self.nearest(t)
        return r[0] if r is not None and r[1] <= max_gap_s else None


def open(path: str | os.PathLike[str], first_frame_host_t: float = 0.0) -> LidarReader:
    """Scan the header and the record headers of ``path``. Raises ValueError on a bad file magic."""
    path = os.fspath(path)
    size = os.path.getsize(path)
    offs: list[int] = []
    rows: list[tuple[float, float, int, int, int, float, float, float, float]] = []
    with _open(path) as f:
        if f.read(8) != MAGIC:
            raise ValueError(f"{path}: not a HELIDAR1 file")
        raw_n = f.read(4)
        if len(raw_n) < 4:
            raise ValueError(f"{path}: truncated header")
        (n,) = struct.unpack("<I", raw_n)
        raw = f.read(n)
        if len(raw) < n:
            raise ValueError(f"{path}: truncated header")
        header = json.loads(raw.decode("utf-8"))
        pos = 12 + n
        while pos + REC_SIZE <= size:
            f.seek(pos)
            buf = f.read(REC_SIZE)
            if len(buf) < REC_SIZE:
                break
            magic, t, vt, w, h, fx, fy, cx, cy, hc = _REC.unpack(buf)
            if magic != REC_MAGIC:
                break
            end = pos + REC_SIZE + w * h * 2 + (w * h if hc else 0)
            if end > size:
                break  # truncated last record
            offs.append(pos + REC_SIZE)
            rows.append((t, vt, w, h, hc, fx, fy, cx, cy))
            pos = end
    a = np.array(rows, dtype=float).reshape(-1, 9)
    return LidarReader(
        path=path,
        header=header,
        first_frame_host_t=float(first_frame_host_t),
        offset=np.array(offs, dtype=np.int64),
        t=a[:, 0],
        video_t_host=a[:, 1],
        w=a[:, 2].astype(np.int64),
        h=a[:, 3].astype(np.int64),
        has_conf=a[:, 4].astype(bool),
        k4=a[:, 5:9],
    )


def _open(path: str) -> Any:
    import builtins

    return builtins.open(path, "rb")
