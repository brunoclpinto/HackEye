"""Reader of the phone's stage record (v26.7.0 P9): ``<name>.stages.jsonl`` + ``<name>.stages.bin``.

The format is ``common/docs/device-parity.md`` section 4.4: a ``header`` line, one ``frame`` line per analysed frame
the writer kept (``i``, ``src``, ``frameT``, ``t``, ``videoT``, ``binOffset`` / ``binLength``, ``seg`` [rows, cols],
``depth`` [68, 120] or null, ``segRaw``, ``stages`` = {stage: {attr: canonical value}}) and an ``end`` line. The bin
holds, per kept frame, the seg class grid (uint8, row-major), when ``depth`` is not null the float16 depth grid (metres)
and (v26.7.1, device-parity 4.4 / HKA26.5) when ``lidar`` is not null the float16 LiDAR grid the live runner received
(metres, NaN = none), with ``lidarT`` its host time. ``read_timings`` reads the timings parity fields of 4.5: the
``runner`` line and the per-frame ``sensorCut``.

The jsonl of a 7-minute walk is 300+ MB: ``frames`` streams it line by line and never holds more than one line. A frame
the writer dropped (too far behind) leaves a gap in ``i`` and no bin bytes; ``gaps`` lists them from the indices seen.
"""

# ruff: noqa: E501
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, BinaryIO

import numpy as np

if TYPE_CHECKING:
    from collections.abc import Iterator

    import numpy.typing as npt

__all__ = [
    "FrameCut",
    "PhoneRecord",
    "PhoneRecordError",
    "RecordFrame",
    "RunnerLine",
    "TimingsParity",
    "config_sha256",
    "paths_for",
    "read_timings",
]

DEPTH_BYTES_PER_CELL = 2  # float16


class PhoneRecordError(ValueError):
    """The stage record is malformed or does not fit its bin / config."""


@dataclass
class RecordFrame:
    """One ``frame`` line of the record."""

    i: int
    src: int
    frame_t: float
    t: float
    video_t: float
    bin_offset: int
    bin_length: int
    seg_shape: tuple[int, int]
    depth_shape: tuple[int, int] | None
    stages: dict[str, dict[str, Any]]
    seg_raw: dict[str, Any] | None = None
    raw: dict[str, Any] = field(default_factory=dict, repr=False)
    lidar_shape: tuple[int, int] | None = None  # v26.7.1: the LiDAR grid of the frame (after depth), None without
    lidar_t: float | None = None  # host seconds of the depth frame the LiDAR grid came from

    @property
    def expected_length(self) -> int:
        n = self.seg_shape[0] * self.seg_shape[1]
        if self.depth_shape is not None:
            n += self.depth_shape[0] * self.depth_shape[1] * DEPTH_BYTES_PER_CELL
        if self.lidar_shape is not None:
            n += self.lidar_shape[0] * self.lidar_shape[1] * DEPTH_BYTES_PER_CELL
        return n


def paths_for(folder: Path, name: str) -> tuple[Path, Path]:
    """``(<name>.stages.jsonl, <name>.stages.bin)`` in a recording's folder."""
    return folder / f"{name}.stages.jsonl", folder / f"{name}.stages.bin"


def config_sha256(device_config: dict[str, Any]) -> str:
    """The ``sha256`` of a frozen device config: canonical JSON (sorted keys, no whitespace) of every key but ``sha256``
    (``tools/export_device_config.py``, device-parity section 1)."""
    body = {k: v for k, v in device_config.items() if k != "sha256"}
    text = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class PhoneRecord:
    """A stage record on disk. ``header`` is read at once; ``frames`` streams; ``read_block`` reads one bin block."""

    def __init__(self, jsonl: Path | str, bin_path: Path | str | None = None) -> None:
        self.jsonl = Path(jsonl)
        self.bin_path = (
            Path(bin_path)
            if bin_path is not None
            else self.jsonl.with_name(self.jsonl.name.removesuffix(".jsonl") + ".bin")
        )
        if not self.jsonl.exists():
            raise PhoneRecordError(f"{self.jsonl}: no such stage record")
        if not self.bin_path.exists():
            raise PhoneRecordError(f"{self.bin_path}: no such stage bin")
        with self.jsonl.open("r", encoding="utf-8") as f:
            first = f.readline()
        try:
            head = json.loads(first)
        except ValueError as exc:
            raise PhoneRecordError(f"{self.jsonl}: first line is not JSON") from exc
        if not isinstance(head, dict) or head.get("type") != "header":
            raise PhoneRecordError(f"{self.jsonl}: first line is not a header")
        spec = str(head.get("spec", ""))
        if not spec.startswith("hackeye-stages/"):
            raise PhoneRecordError(f"{self.jsonl}: unknown spec {spec!r}")
        self.header: dict[str, Any] = head
        self.bin_size = self.bin_path.stat().st_size
        self.end: dict[str, Any] | None = None  # set once ``frames`` ran to the end line
        self.indices: list[int] = []  # ``i`` of every frame line seen by the last full pass
        self._bin: BinaryIO | None = None

    # --- header ---------------------------------------------------------------------------------------------------

    @property
    def config_sha(self) -> str:
        return str(self.header.get("configSha256", ""))

    @property
    def stage_writes(self) -> dict[str, list[str]]:
        """``{stage: [declared writes]}`` in pipeline order (the stages that write something)."""
        return {str(s["name"]): [str(a) for a in s["writes"]] for s in self.header.get("stages", [])}

    @property
    def skipped(self) -> set[str]:
        """``stage.attr`` keys the writer leaves out (engine objects, timers)."""
        return set(self.header.get("skipped", {}))

    @property
    def canonical(self) -> dict[str, int]:
        c = self.header.get("canonical") or {}
        return {"listMax": int(c.get("listMax", 63)), "sameMinChars": int(c.get("sameMinChars", 256))}

    def check_config(self, device_config: dict[str, Any]) -> None:
        """Raise unless the record was written with this frozen device config (header ``configSha256`` equals the
        config's own ``sha256``, and that one equals the canonical hash of its content)."""
        want = str(device_config.get("sha256", ""))
        calc = config_sha256(device_config)
        if want != calc:
            raise PhoneRecordError(f"device config sha256 field {want} != canonical hash of its content {calc}")
        if self.config_sha != want:
            raise PhoneRecordError(f"record configSha256 {self.config_sha} != device config sha256 {want}")

    # --- frames ---------------------------------------------------------------------------------------------------

    def frames(
        self, until_video_t: float | None = None, validate: bool = True, with_stages: bool = True
    ) -> Iterator[RecordFrame]:
        """The frame lines in file order, streamed. Validates ``i`` (strictly increasing), the block length against the
        shapes, the offsets (contiguous, inside the bin) and, once the end line is reached, its counters. With
        ``until_video_t`` the iteration stops after the first frame past it (the end line is then not reached).
        ``with_stages`` False leaves ``stages`` empty (an index pass over the whole record keeps no stage values)."""
        self.end = None
        self.indices = []
        expect_offset = 0
        last_i = -1
        count = 0
        with self.jsonl.open("r", encoding="utf-8") as f:
            f.readline()
            for ln, line in enumerate(f, start=2):
                if not line.strip():
                    continue
                if '"end"' in line[:200]:  # cheap pre-check; the type is read from the parsed line
                    d = json.loads(line)
                    if d.get("type") == "end":
                        self.end = d
                        if validate:
                            self._check_end(d, count, expect_offset)
                        return
                d = json.loads(line)
                if d.get("type") != "frame":
                    continue
                try:
                    fr = RecordFrame(
                        i=int(d["i"]),
                        src=int(d["src"]),
                        frame_t=float(d["frameT"]),
                        t=float(d["t"]),
                        video_t=float(d["videoT"]),
                        bin_offset=int(d["binOffset"]),
                        bin_length=int(d["binLength"]),
                        seg_shape=(int(d["seg"][0]), int(d["seg"][1])),
                        depth_shape=(int(d["depth"][0]), int(d["depth"][1])) if d.get("depth") else None,
                        lidar_shape=(int(d["lidar"][0]), int(d["lidar"][1])) if d.get("lidar") else None,
                        lidar_t=float(d["lidarT"]) if d.get("lidarT") is not None else None,
                        stages=(d.get("stages") or {}) if with_stages else {},
                        seg_raw=d.get("segRaw"),
                        raw={k: v for k, v in d.items() if k not in ("stages", "segRaw")},
                    )
                except (KeyError, TypeError, ValueError, IndexError) as exc:
                    raise PhoneRecordError(f"{self.jsonl}:{ln}: bad frame line ({exc!r})") from exc
                if validate:
                    if fr.i <= last_i:
                        raise PhoneRecordError(f"{self.jsonl}:{ln}: frame index {fr.i} after {last_i}")
                    if fr.bin_length != fr.expected_length:
                        raise PhoneRecordError(
                            f"{self.jsonl}:{ln}: frame {fr.i} binLength {fr.bin_length} != "
                            f"{fr.expected_length} for seg {fr.seg_shape} depth {fr.depth_shape}"
                        )
                    if fr.bin_offset != expect_offset:
                        raise PhoneRecordError(
                            f"{self.jsonl}:{ln}: frame {fr.i} binOffset {fr.bin_offset} != {expect_offset} "
                            "(blocks are contiguous)"
                        )
                    if fr.bin_offset + fr.bin_length > self.bin_size:
                        raise PhoneRecordError(
                            f"{self.jsonl}:{ln}: frame {fr.i} block ends past the bin ({self.bin_size})"
                        )
                last_i = fr.i
                expect_offset = fr.bin_offset + fr.bin_length
                count += 1
                self.indices.append(fr.i)
                yield fr
                if until_video_t is not None and fr.video_t > until_video_t:
                    return
        if validate and until_video_t is None:
            raise PhoneRecordError(f"{self.jsonl}: no end line (the recording was cut short)")

    def _check_end(self, end: dict[str, Any], count: int, expect_offset: int) -> None:
        if int(end.get("frames", -1)) != count:
            raise PhoneRecordError(f"end.frames {end.get('frames')} != {count} frame lines")
        if "bytes" in end and int(end["bytes"]) != self.bin_size:
            raise PhoneRecordError(f"end.bytes {end['bytes']} != bin size {self.bin_size}")
        if expect_offset != self.bin_size:
            raise PhoneRecordError(f"the blocks end at {expect_offset}, the bin has {self.bin_size} bytes")

    def gaps(self) -> list[int]:
        """The frame indices missing between the first and the last written frame, from the last full pass (the writer's
        dropped frames; ``end.dropped`` also counts a dropped tail)."""
        if not self.indices:
            return []
        have = set(self.indices)
        return [i for i in range(self.indices[0], self.indices[-1] + 1) if i not in have]

    # --- bin ------------------------------------------------------------------------------------------------------

    def read_block(self, fr: RecordFrame) -> tuple[npt.NDArray[np.uint8], npt.NDArray[np.float16] | None]:
        """``(seg uint8 [rows, cols], depth float16 [h, w] | None)`` of a frame from the bin."""
        if self._bin is None:
            self._bin = self.bin_path.open("rb")
        self._bin.seek(fr.bin_offset)
        buf = self._bin.read(fr.bin_length)
        if len(buf) != fr.bin_length:
            raise PhoneRecordError(f"frame {fr.i}: short read at {fr.bin_offset} ({len(buf)} of {fr.bin_length})")
        rows, cols = fr.seg_shape
        seg = np.frombuffer(buf, dtype=np.uint8, count=rows * cols).reshape(rows, cols)
        depth = None
        if fr.depth_shape is not None:
            h, w = fr.depth_shape
            depth = np.frombuffer(buf, dtype="<f2", count=h * w, offset=rows * cols).reshape(h, w)
        return seg, depth

    def read_arrays(
        self, fr: RecordFrame
    ) -> tuple[npt.NDArray[np.uint8], npt.NDArray[np.float16] | None, npt.NDArray[np.float16] | None]:
        """``(seg, depth | None, lidar | None)`` of a frame (v26.7.1: the LiDAR grid follows the depth block)."""
        seg, depth = self.read_block(fr)
        lidar = None
        if fr.lidar_shape is not None:
            h, w = fr.lidar_shape
            rows, cols = fr.seg_shape
            off = rows * cols + (fr.depth_shape[0] * fr.depth_shape[1] * DEPTH_BYTES_PER_CELL if fr.depth_shape else 0)
            assert self._bin is not None
            self._bin.seek(fr.bin_offset + off)
            buf = self._bin.read(h * w * DEPTH_BYTES_PER_CELL)
            if len(buf) != h * w * DEPTH_BYTES_PER_CELL:
                raise PhoneRecordError(f"frame {fr.i}: short LiDAR read")
            lidar = np.frombuffer(buf, dtype="<f2").reshape(h, w)
        return seg, depth, lidar

    def close(self) -> None:
        if self._bin is not None:
            self._bin.close()
            self._bin = None

    def __enter__(self) -> PhoneRecord:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


# --- the timings parity fields (device-parity 4.5, HKA26.5) ---------------------------------------------------------------


@dataclass
class RunnerLine:
    """The timings ``runner`` line: what the phone's runner was set up with. Times are on the VIDEO clock (host - ``t0``)."""

    frame_t: float
    src: int
    gen: int
    lens: dict[str, float] | None  # {hfovDeg, fx, fy, cx, cy, w, h} on the analysis grid, or None
    lens_frames: list[float]
    imu_start: float | None
    gps_start: float | None
    incremental: bool
    switches: dict[str, bool]
    pose_effective: str


@dataclass
class FrameCut:
    """One frame's ``sensorCut`` (video clock; None = the key was absent) and ``egoMode``."""

    imu: float | None = None
    gps: float | None = None
    ar: float | None = None
    snap: float | None = None
    ego_mode: str | None = None


@dataclass
class TimingsParity:
    runner: RunnerLine | None = None  # the first runner line (a later one = a new generation, see ``runners``)
    runners: list[RunnerLine] = field(default_factory=list)
    cuts: dict[int, FrameCut] = field(default_factory=dict)  # by frame index ``i``


def _opt(v: Any, t0: float) -> float | None:
    return None if v is None else float(v) - t0


def read_timings(path: Path | str, t0: float) -> TimingsParity:
    """The ``runner`` lines and per-frame ``sensorCut`` of a ``<name>.timings.jsonl``; host seconds are converted to the
    video clock with ``t0`` (the telemetry's ``firstFrameHostT``). A file without the fields (a recording before HKA26.5) gives
    no runner and no cuts."""
    out = TimingsParity()
    with Path(path).open("r", encoding="utf-8") as f:
        for line in f:
            if '"runner"' not in line and '"sensorCut"' not in line:
                continue
            d = json.loads(line)
            typ = d.get("type")
            if typ == "runner":
                lens = d.get("lens")
                r = RunnerLine(
                    frame_t=float(d["frameT"]) - t0,
                    src=int(d.get("src", -1)),
                    gen=int(d.get("gen", 0)),
                    lens={k: float(v) for k, v in lens.items()} if isinstance(lens, dict) else None,
                    lens_frames=[float(x) - t0 for x in d.get("lensFrames") or []],
                    imu_start=_opt(d.get("imuStartT"), t0),
                    gps_start=_opt(d.get("gpsStartT"), t0),
                    incremental=bool(d.get("incremental", False)),
                    switches={str(k): bool(v) for k, v in (d.get("switches") or {}).items()},
                    pose_effective=str(d.get("poseEffective", "")),
                )
                out.runners.append(r)
                if out.runner is None:
                    out.runner = r
            elif typ == "frame" and isinstance(d.get("sensorCut"), dict):
                c = d["sensorCut"]
                out.cuts[int(d["i"])] = FrameCut(
                    imu=_opt(c.get("imu"), t0),
                    gps=_opt(c.get("gps"), t0),
                    ar=_opt(c.get("ar"), t0),
                    snap=_opt(c.get("snap"), t0),
                    ego_mode=str(c["egoMode"]) if c.get("egoMode") is not None else None,
                )
    return out
