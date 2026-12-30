"""``CausalRunner``: the pipeline run causally, one analysed frame at a time (port of Swift ``LiveRunner``, v26.6.0).

The whole-run ``setup`` sees every motion / sensor sample of the recording. The phone only has the samples so far, so with
``ego.setup`` "causal" (the Lab default) the Lab does the same:

* frames before ``ready`` (>= 2 motion samples and 200 / 100 gyro / accelerometer samples within the motion track +- 6 s) are
  SKIPPED exactly like the phone: no stage runs, no speech, no tones (the phone's hazards has no entry for them; the Lab's keeps a
  placeholder ``skipped: true`` frame without hazards so frames[i] stays aligned with grids[i]; ``index`` is the index into the full frame list); ``egoSetup.warmupFrames`` in the hazards settings says how many came before;
* the first ready frame runs the full ``setup`` on the data so far (the GPS step length allowed);
* every later frame crops the motion to the last ``ego.setupWindowS`` s and the sensors to the last window + ``setupSensorMarginS`` s
  (upper cutoff: the per-frame ``sensor_cutoff_t``, else frame t + ``setupSensorLeadS``), rebuilds ``ego_series`` (no GPS step) and
  ``walking_frame`` and stitches the cumulative headings so they continue the previous series at the previous frame;
* the tones are streamed per frame (``tone_events`` over the run so far), a tone reported once per stream.
"""

# ruff: noqa: E501
from __future__ import annotations

import copy
import math
from typing import Any

import numpy as np
import numpy.typing as npt

from engine.egosignals.anchored import AnchoredEgo
from engine.pipeline import keyframe
from engine.pipeline.stages import STAGES, Stage, ego_series, finish, setup, walking_frame
from engine.pipeline.state import FrameState, RunState
from engine.sounds.tones import resolve_sounds
from engine.sounds.tones import tone_events as _tone_events

__all__ = ["CausalRunner", "crop_motion", "crop_sensors", "ready", "setup_mode"]

Arr = npt.NDArray[np.float64]

_SENSOR_GROUPS: tuple[tuple[str, ...], ...] = (
    ("heading", "heading_t", "q"),
    ("gyro", "gyro_t"),
    ("accl", "accl_t"),
    ("grav", "grav_t"),
    ("gps", "gps_t", "gps_fix", "gps_dop", "gps_utc"),
    ("shut", "shut_t"),
    ("isog", "isog_t"),
    (
        "arpose",
        "arpose_t",
        "arpose_tracking",
    ),  # v26.6.7: cropped like the other streams (the ARKit track is fed from the full arrays)
)
_SETUP_MODES = ("whole", "causal")


def setup_mode(config: dict[str, Any], motion: Any) -> str:
    """The setup mode of a run: ``ego.setup`` ("whole" when the key is missing: frozen device configs). Causal needs a motion track and
    the legacy or ARKit pose (the fused EKF is a whole-run pass); otherwise the run is whole."""
    mode = str((config.get("ego") or {}).get("setup", "whole"))
    if mode not in _SETUP_MODES:
        raise ValueError(f"ego.setup must be 'whole' or 'causal', not {mode!r}")
    if mode == "causal" and (motion is None or str(config["ego"].get("poseSource", "legacy")) == "fused"):
        return "whole"
    return mode


def _span(t: Any, lo: float, hi: float) -> tuple[int, int]:
    a = int(np.searchsorted(t, lo, side="left"))
    b = int(np.searchsorted(t, hi, side="right"))
    return a, max(a, b)


def crop_motion(m: dict[str, Any], lo: float, hi: float) -> dict[str, Any]:
    """The motion track restricted to [lo, hi] (every per-sample array by index slicing)."""
    t = m["t"]
    a, b = _span(t, lo, hi)
    n = len(t)
    return {
        k: (v[a:b] if hasattr(v, "__len__") and len(v) == n and not isinstance(v, str) else v) for k, v in m.items()
    }


def crop_sensors(s: dict[str, Any], lo: float, hi: float) -> dict[str, Any]:
    """The sensors restricted to [lo, hi] (each stream by its own ``*_t``); every other key (flags, lens, frame_t / frame_K, ...) kept."""
    out = dict(s)
    for keys in _SENSOR_GROUPS:
        tk = keys[1]
        if tk not in s:
            continue
        a, b = _span(s[tk], lo, hi)
        for k in keys:
            if k in s:
                out[k] = s[k][a:b]
    return out


def ready(motion: dict[str, Any] | None, sensors: dict[str, Any] | None) -> bool:
    """Whether ``setup`` can build the series from these samples (Swift ``LiveRunner.ready``)."""
    if motion is None or len(motion["t"]) < 2:
        return False
    if sensors is None or "gyro" not in sensors or "accl" not in sensors:
        return False  # v26.6.4: a run needs the IMU (``NoImuError`` from ``setup``)
    mt = motion["t"]
    lo, hi = float(mt[0]) - 6.0, float(mt[-1]) + 6.0
    ga, gb = _span(sensors.get("gyro_t", ()), lo, hi)
    aa, ab = _span(sensors.get("accl_t", ()), lo, hi)
    return gb - ga >= 200 and ab - aa >= 100


class CausalRunner:
    """The frame pipeline with the series rebuilt from the samples so far (see the module docstring)."""

    ego_engine: AnchoredEgo | None = (
        None  # v26.7.0 P1: the run-anchored series of the run in progress (None: the 30 s rebuild)
    )

    def __init__(self, stages: list[Stage] = STAGES) -> None:
        self.stages = stages
        self.state: RunState | None = None
        self.first_frame = 0
        self.refresh_ms: list[float] = []

    def run(
        self,
        grids: Any,
        times: Any,
        class_names: Any,
        config: Any,
        settings: Any,
        motion: Any = None,
        depth: Any = None,
        window: Any = None,
        sounds: Any = None,
        worldmap_config: Any = None,
        progress: Any = None,
        sensors: Any = None,
        lidar: Any = None,
        sensor_cutoff_t: Any = None,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """The arguments of ``run_collision``; ``sensor_cutoff_t`` = per-frame upper bound of the sensor samples (video clock)."""
        import time as _time

        ego = config["ego"]
        win_s = float(ego.get("setupWindowS", 30.0))
        margin_s = float(ego.get("setupSensorMarginS", 6.0))
        lead_s = float(ego.get("setupSensorLeadS", 0.10))
        tms = np.asarray(times, dtype=float)
        n = len(tms)
        cut = np.asarray(sensor_cutoff_t, dtype=float) if sensor_cutoff_t is not None else tms + lead_s
        if len(cut) != n:
            raise ValueError("sensor_cutoff_t must have one value per frame")
        mt_all = np.asarray(motion["t"], dtype=float)
        # the first frame whose samples so far allow the series
        i0 = n
        for i in range(n):
            k = int(np.searchsorted(mt_all, tms[i], side="right"))
            if k < 2:
                continue
            m_i = {"t": mt_all[:k]}
            s_i = crop_sensors(sensors, -math.inf, float(cut[i])) if sensors is not None else None
            if ready(m_i, s_i):
                i0 = i
                break
        if i0 >= n:  # never ready (a very short recording): the whole-run setup, so the output stays well-formed
            from engine.pipeline.pipeline import Pipeline

            return Pipeline(self.stages)._run_whole(
                grids,
                times,
                class_names,
                config,
                settings,
                motion,
                depth,
                window,
                sounds,
                worldmap_config,
                progress,
                sensors,
                lidar,
            )
        self.first_frame = i0
        s = setup(
            grids,
            tms,
            class_names,
            config,
            settings,
            crop_motion(motion, -math.inf, float(tms[i0])),
            depth,
            window,
            sounds,
            worldmap_config,
            progress,
            crop_sensors(sensors, -math.inf, float(cut[i0])) if sensors is not None else None,
            lidar,
        )
        self.state = s
        # v26.7.0 P1: the run-anchored series (the app's ``EgoIncremental``); None = unsupported run (or ``anchored`` off): the 30 s rebuild
        self.ego_engine = (
            AnchoredEgo.create(s, motion, sensors, float(tms[i0]), float(cut[i0]))
            if getattr(self, "anchored", True)
            else None
        )
        if s.ar_track is not None and sensors is not None:  # v26.6.7: the phone feeds each pose as its frame arrives
            s.ar_src = (sensors["arpose_t"], sensors["arpose"], sensors["arpose_tracking"])
        if (
            s.ar_walk is not None and sensors is not None
        ):  # v26.6.10: the travel-direction estimator reads the poses up to the cutoff
            s.ar_walk.set_source(sensors)
        if s.arfloor is not None and sensors is not None:  # v26.6.9: planes / poses read up to the cutoff
            s.arfloor.set_source(sensors)
        s.prev_t = float(tms[i0])  # the first frame of the phone has dt 0
        tones_cfg = s.config["tones"]
        snd = resolve_sounds(tones_cfg, s.sounds)
        marks: dict[str, float] = {}
        streamed: list[dict[str, Any]] = []
        for i in range(i0, n):
            f = FrameState()
            f.i = i
            f.t = float(tms[i])
            if s.progress is not None:
                s.progress(i, n)
            if i > i0 or self.ego_engine is not None:
                t0 = _time.perf_counter()
                self._refresh(s, motion, sensors, f.t, float(cut[i]), win_s, margin_s)
                self.refresh_ms.append((_time.perf_counter() - t0) * 1000.0)
            f.dt = max(0.0, f.t - s.prev_t)
            s.prev_t = f.t
            f.grid = s.grids[i]
            s.ar_cut = float(cut[i])
            f.keyframe = keyframe.is_keyframe(s, i)
            for st in self.stages:
                st.fn(s, f)
            # the tones of the run so far past the last one reported, per stream
            ev, _ = _tone_events(s.frame_collision, tms[i0 : i + 1], tones_cfg, s.frame_proximity, s.cw_marks, snd)
            old = dict(marks)
            for e in ev:
                stream = "collision" if str(e["kind"]).startswith("collision") else str(e["kind"])
                if float(e["t"]) > old.get(stream, -math.inf):
                    streamed.append(e)
                    marks[stream] = max(marks.get(stream, -math.inf), float(e["t"]))
        pre = list(s.events)
        s.times = tms[i0:]
        hazards, events = finish(s)
        events["events"][:] = sorted(
            pre + streamed + list(s.episodes), key=lambda e: (e["t"], e["type"] != "speech", e["type"] != "beeps")
        )
        s.tone_events = streamed
        hazards.setdefault("settings", {})["egoSetup"] = {"mode": "causal", "warmupFrames": i0}
        # the Lab's consumers (world map, LiDAR, audit, the player) read frames[i] against grids[i]: a skipped frame keeps its place as a
        # copy of the first frame run with no hazards (``skipped: true``); the phone has no such frame at all
        if i0 > 0 and hazards["frames"]:
            first = hazards["frames"][0]
            # state of the first frame stays out; the keys every frame of the run carries come back empty, so a placeholder is as
            # well formed as a real frame (worldTracks [], corridor None); the optional ones (faceEdgeLines, depthCorrection) stay out
            drop = ("worldTracks", "corridor", "faceEdgeLines", "depthCorrection")
            empty: dict[str, Any] = {k: v for k, v in (("worldTracks", []), ("corridor", None)) if k in first}
            hazards["frames"][:0] = [
                {
                    **{k: copy.deepcopy(v) for k, v in first.items() if k not in drop},
                    "index": k,
                    "t": round(float(tms[k]), 4),
                    **copy.deepcopy(empty),
                    "hazards": [],
                    "skipped": True,
                }
                for k in range(i0)
            ]
        return hazards, events

    def _refresh(
        self,
        s: RunState,
        motion: dict[str, Any],
        sensors: dict[str, Any] | None,
        t: float,
        cutoff: float,
        win_s: float,
        margin_s: float,
    ) -> None:
        """The series for the frame at ``t``: the run-anchored engine's last ``win_s`` seconds, else the 30 s rebuild with the
        headings stitched."""
        if self.ego_engine is not None:
            self.ego_engine.apply(s, t, cutoff, win_s)
            return
        t_prev = s.prev_t
        old = s.mser
        old_flow = s.flow_hcum
        lo = t - win_s
        s.motion = crop_motion(motion, lo, t)
        s.sensors = crop_sensors(sensors, lo - margin_s, cutoff) if sensors is not None else None
        ego_series(s, gps_step=False)
        walking_frame(s)
        # the cumulative headings continue the previous series at the previous frame
        new = s.mser
        if old is not None and new is not None and len(new[0]) and len(old[0]):
            off = float(np.interp(t_prev, old[0], old[2]) - np.interp(t_prev, new[0], new[2]))
            s.mser = (new[0], new[1], new[2] + off, new[3])
            if old_flow is not None and s.flow_hcum is not None:
                fo = float(np.interp(t_prev, old[0], old_flow) - np.interp(t_prev, new[0], s.flow_hcum))
                s.flow_hcum = s.flow_hcum + fo
