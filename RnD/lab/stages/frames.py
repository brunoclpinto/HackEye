"""Sequential frame reader over a recording's chapters (v26.3.0 p5-04), with the ego-motion track (CONTRACTS 5)."""

# ruff: noqa: E501

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Any

import cv2
import numpy as np

if TYPE_CHECKING:
    from collections.abc import Callable

    from numpy.typing import NDArray

MOTION_W, MOTION_H = 160, 90


class _FrameReader:
    """Sequential reader over a recording's chapters, addressed by recording
    time. Seeks once to the first sampled frame, then decodes forward.

    With `motion_end` set it also builds the ego-motion track (CONTRACTS §5):
    every source frame in [first sampled frame, motion_end) is retrieve()d,
    reduced to 160x90 gray and phase-correlated against its predecessor. The
    track continues across chapter boundaries (the rest of a chapter is
    drained before the next one is opened, and decoding of the next starts at
    its frame 0), so no long-gap seek is used in that mode.

    ``image_motion`` False (v26.7.0, an ARKit-live run whose pose gives the walking frame and the pan: ``live.arkit_live_plan``) records
    only the time of every source frame in the motion track (``dx`` / ``dy`` / ``resid`` / ``foe`` NaN): source frames that are not
    sampled are only ``grab()``bed (decoded, never retrieved, converted or correlated). ``progress`` (optional) is called with the
    number of source frames the motion track has so far."""

    MAX_GRAB_GAP = 240  # frames; beyond this a seek is cheaper than decoding through (no-motion mode only)

    def __init__(
        self,
        rec: dict[str, Any],
        motion_end: float | None = None,
        frame_times: NDArray[Any] | None = None,
        image_motion: bool = True,
        progress: Callable[[int], None] | None = None,
    ) -> None:
        self.rec = rec
        self.image_motion = image_motion
        self.progress = progress
        self.fps = rec["fps"]
        self.chapters = rec["chapters"]
        # v26.5.1: the video time of every frame of a one-file recording that carries telemetry (``frame_t``, the
        # phone's per-frame presentation times): a frame index maps to its own time, so a dropped frame or a variable
        # frame rate keeps every later frame at its real time. None (no telemetry, a count that does not match
        # the file) = ``chapter start + index / fps``, as before.
        self.frame_t: NDArray[Any] | None = None
        if frame_times is not None and len(self.chapters) == 1:
            ft = np.asarray(frame_times, dtype=np.float64)
            if len(ft) == self.chapters[0]["frames"] and len(ft) > 1 and bool(np.all(np.diff(ft) > 0.0)):
                self.frame_t = ft
        self.cap: cv2.VideoCapture | None = None
        self.ch = -1
        self.pos = 0
        self.last: tuple[int, int, NDArray[Any]] | None = None  # (chapter, frame, bgr)
        self.seek_seconds = 0.0
        self.motion_end = motion_end
        self.motion_seconds = 0.0  # time spent on gray/resize/phaseCorrelate
        self._m_t: list[float] = []
        self._m_dx: list[float] = []
        self._m_dy: list[float] = []
        self._m_resid: list[float] = []
        self._m_foe: list[float] = []
        import egoflow

        self._m_flow = egoflow.ResidualFlowTrack()
        self._m_prev: NDArray[Any] | None = None
        self._m_win = cv2.createHanningWindow((MOTION_W, MOTION_H), cv2.CV_32F)

    def _time(self, ch: int, f: int) -> float:
        """Recording time of chapter ``ch``'s frame ``f``."""
        if self.frame_t is not None:
            return float(self.chapters[ch]["start"] + self.frame_t[f])
        return self.chapters[ch]["start"] + f / self.fps  # type: ignore[no-any-return]

    def _locate(self, t: float) -> tuple[int, int]:
        """Recording time -> (chapter index, chapter-local frame index): the frame whose own time is nearest to ``t``
        with telemetry frame times, else the nearest multiple of 1 / fps."""
        if self.frame_t is not None:
            ft = self.frame_t - self.chapters[0]["start"]
            if t > ft[-1] + 0.5 / self.fps:
                return len(self.chapters), 0
            k = int(np.searchsorted(ft, t))
            if k <= 0:
                return 0, 0
            if k >= len(ft):
                return 0, len(ft) - 1
            return 0, (k - 1 if t - ft[k - 1] <= ft[k] - t else k)
        for i, ch in enumerate(self.chapters):
            f = round((t - ch["start"]) * self.fps)
            if t < ch["start"] + ch["duration"] and f < ch["frames"]:
                return i, max(0, f)
        return len(self.chapters), 0

    def _motion(self, bgr: NDArray[Any] | None, frame_t: float) -> None:
        if self.motion_end is None or frame_t >= self.motion_end:
            return
        if not self.image_motion or bgr is None:  # times only
            self._m_t.append(frame_t)
            if self.progress is not None and len(self._m_t) % 256 == 0:
                self.progress(len(self._m_t))
            return
        t0 = time.perf_counter()
        gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
        small_u8 = cv2.resize(gray, (MOTION_W, MOTION_H), interpolation=cv2.INTER_AREA)
        small = small_u8.astype(np.float32)
        dx = dy = 0.0
        if self._m_prev is not None:
            (sx, sy), _ = cv2.phaseCorrelate(self._m_prev, small, self._m_win)
            dx, dy = sx / MOTION_W, sy / MOTION_H
        self._m_prev = small
        self._m_t.append(frame_t)
        self._m_dx.append(dx)
        self._m_dy.append(dy)
        self._m_resid.append(self._m_flow.push(small_u8))
        self._m_foe.append(self._m_flow.foe)
        self.motion_seconds += time.perf_counter() - t0
        if self.progress is not None and len(self._m_t) % 256 == 0:
            self.progress(len(self._m_t))

    def _step_skipped(self) -> bool:
        """Decode the frame at self.pos without returning it (motion only)."""
        frame_t = self._time(self.ch, self.pos)
        if self.motion_end is None or frame_t >= self.motion_end:
            return self.cap.grab()  # type: ignore[union-attr]
        if not self.cap.grab():  # type: ignore[union-attr]
            return False
        if not self.image_motion:
            self._motion(None, frame_t)
            return True
        ok, bgr = self.cap.retrieve()  # type: ignore[union-attr]
        if not ok:
            return False
        self._motion(bgr, frame_t)
        return True

    def read(self, t: float) -> tuple[float, NDArray[Any]] | None:
        """Frame nearest to recording time t as (its exact time, BGR), or None at the end."""
        i, f = self._locate(t)
        if i >= len(self.chapters):
            return None
        frame_t = self._time(i, f)
        if self.last and self.last[:2] == (i, f):
            return frame_t, self.last[2]
        tracking = self.motion_end is not None
        if i != self.ch:
            if tracking and self.cap is not None:  # finish the old chapter's motion frames
                while self.pos < self.chapters[self.ch]["frames"] and self._step_skipped():
                    self.pos += 1
            self._seek(i, f, from_start=tracking and self.ch != -1)
        elif f < self.pos or (not tracking and f - self.pos > self.MAX_GRAB_GAP):
            self._seek(i, f)
        while self.pos < f:
            if not self._step_skipped():
                return None
            self.pos += 1
        ok, bgr = self.cap.read()  # type: ignore[union-attr]
        if not ok:
            return None
        self.pos += 1
        self._motion(bgr, frame_t)
        self.last = (i, f, bgr)
        return frame_t, bgr

    def _seek(self, i: int, f: int, from_start: bool = False) -> None:
        t0 = time.perf_counter()
        if i != self.ch:
            if self.cap is not None:
                self.cap.release()
            self.cap = cv2.VideoCapture(self.chapters[i]["file"])
            if not self.cap.isOpened():
                raise RuntimeError(f"Cannot open {self.chapters[i]['file']}")
            self.ch, self.pos = i, 0
        if f != self.pos and not from_start:
            self.cap.set(cv2.CAP_PROP_POS_FRAMES, f)  # type: ignore[union-attr]
            self.pos = f
        self.seek_seconds += time.perf_counter() - t0

    def finish_motion(self) -> None:
        """Process the remaining source frames up to motion_end (after the last sampled frame)."""
        if self.motion_end is None or self.cap is None:
            return
        while True:
            ch = self.chapters[self.ch]
            if self.pos >= ch["frames"]:
                if self.ch + 1 >= len(self.chapters):
                    return
                self._seek(self.ch + 1, 0)
                continue
            if self._time(self.ch, self.pos) >= self.motion_end or not self._step_skipped():
                return
            self.pos += 1

    def motion_track(self) -> dict[str, NDArray[Any]]:
        t = np.array(self._m_t, np.float64)
        if (
            not self.image_motion
        ):  # v26.7.0: the times only; the image motion is NaN (``imageMotion`` False in motion.npz)
            nan = np.full(len(t), np.nan, np.float32)
            return {"t": t, "dx": nan, "dy": nan.copy(), "resid": nan.copy(), "foe": nan.copy()}
        return {
            "t": t,
            "dx": np.array(self._m_dx, np.float32),
            "dy": np.array(self._m_dy, np.float32),
            "resid": np.array(self._m_resid, np.float32),
            "foe": np.array(self._m_foe, np.float32),  # v26.5.3: horizontal focus of expansion (fraction of width)
        }

    def source_times(self, first_tick: float) -> NDArray[Any]:
        """The times of every source frame the motion track will hold (from the frame at ``first_tick`` to ``motion_end``), computed
        from the container's frame counts and ``frame_t`` only (no decoding). Used to plan a times-only pass before it starts."""
        i, f = self._locate(first_tick)
        out: list[NDArray[Any]] = []
        end = self.motion_end if self.motion_end is not None else float("inf")
        for ch in range(i, len(self.chapters)):
            n = int(self.chapters[ch]["frames"])
            f0 = f if ch == i else 0
            if self.frame_t is not None:
                tt = self.chapters[ch]["start"] + self.frame_t[f0:n]
            else:
                tt = self.chapters[ch]["start"] + np.arange(f0, n) / self.fps
            out.append(np.asarray(tt, dtype=np.float64))
        t = np.concatenate(out) if out else np.zeros(0)
        return t[t < end]

    def close(self) -> None:
        if self.cap is not None:
            self.cap.release()
