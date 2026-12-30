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
from dataclasses import dataclass
from typing import Any

import numpy as np
import numpy.typing as npt

from engine.core.config import RUNNER_KEYS
from engine.egosignals.anchored import AnchoredEgo
from engine.pipeline import keyframe
from engine.pipeline.stages import STAGES, Stage, arkit_pose_in_effect, ego_series, finish, setup, walking_frame
from engine.pipeline.state import FrameState, RunState
from engine.sounds.tones import resolve_sounds
from engine.sounds.tones import tone_events as _tone_events

__all__ = [
    "RUNNER_KEYS",
    "CausalRunner",
    "SensorCuts",
    "arkit_live_plan",
    "crop_motion",
    "crop_sensors",
    "ready",
    "setup_mode",
]

Arr = npt.NDArray[np.float64]


@dataclass(frozen=True)
class SensorCuts:
    """Per-frame, per-sensor upper bounds of the samples the phone had (v26.7.1, the timings ``sensorCut`` of
    ``common/docs/device-parity.md`` 4.5, on the video clock); ``sensor_cutoff_t`` of ``CausalRunner.run`` takes it instead of one
    array. ``imu``: the newest IMU sample of the incremental series (the main cutoff; also the cut of the sensors the other
    fields do not name); ``gps`` / ``ar``: the newest GPS fix / ARKit pose (None or NaN = ``imu``); ``snap``: the newest IMU sample
    of the snapshot the setup and a rebuild read (None or NaN = ``imu``); ``rebuild``: True on the frames whose series was rebuilt
    from the snapshot (egoMode "rebuild")."""

    imu: Arr
    gps: Arr | None = None
    ar: Arr | None = None
    snap: Arr | None = None
    rebuild: npt.NDArray[np.bool_] | None = None

    def __len__(self) -> int:
        return len(self.imu)

    def _pick(self, a: Arr | None) -> Arr:
        if a is None:
            return self.imu
        return np.where(np.isfinite(a), a, self.imu)

    @property
    def setup(self) -> Arr:
        """The cut of the first frame's setup (the snapshot's)."""
        return self._pick(self.snap)

    @property
    def refresh(self) -> Arr:
        """The cut of each frame's series update: the snapshot's on a rebuild frame, else the IMU's."""
        if self.rebuild is None:
            return self.imu
        return np.where(self.rebuild, self.setup, self.imu)

    @property
    def ar_cut(self) -> Arr:
        return self._pick(self.ar)

    @property
    def gps_cut(self) -> Arr:
        return self._pick(self.gps)


def cut_array(cutoffs: Any) -> Arr:
    """The one-array form of ``sensor_cutoff_t`` (a ``SensorCuts`` gives its setup cut)."""
    if isinstance(cutoffs, SensorCuts):
        return cutoffs.setup
    return np.asarray(cutoffs, dtype=float)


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
_PAN_HEADING_SOURCES = (
    "auto",
    "imu",
    "gyro",
    "device",
)  # ``ego.headingSource`` values whose heading is not the image flow (v26.7.0)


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


def _first_ready(tms: Arr, cut: Arr, mt_all: Arr, sensors: dict[str, Any] | None) -> int:
    """The index of the first frame whose samples so far allow the series (``ready``), ``len(tms)`` when none does."""
    for i in range(len(tms)):
        k = int(np.searchsorted(mt_all, tms[i], side="right"))
        if k < 2:
            continue
        s_i = crop_sensors(sensors, -math.inf, float(cut[i])) if sensors is not None else None
        if ready({"t": mt_all[:k]}, s_i):
            return i
    return len(tms)


def _arkit_gate(
    ego_cfg: dict[str, Any], in_effect: bool, arkit_walking: bool, arkit_panning: bool
) -> tuple[bool, bool]:
    """(force the ARKit walking frame, pan from the ARKit yaw) of a run whose ARKit pose is ``in_effect`` (Swift ``LiveRunner.step``,
    26.4.10 / 26.4.11). The pan needs the ARKit walking frame (the FOE, the other reader of the image motion, is off) and a heading
    source that is not the flow."""
    force = bool(arkit_walking and in_effect)
    frame_arkit = force or str(ego_cfg.get("walkingFrame", "camera")) == "arkit"
    pan = bool(
        arkit_panning
        and in_effect
        and frame_arkit
        and str(ego_cfg.get("headingSource", "auto")) in _PAN_HEADING_SOURCES
    )
    return force, pan


def arkit_live_plan(
    config: dict[str, Any],
    sensors: dict[str, Any] | None,
    frame_times: Any,
    cutoffs: Any,
    motion_t: Any,
    *,
    arkit_walking: bool = True,
    arkit_panning: bool = True,
) -> bool:
    """Whether ``CausalRunner`` on these inputs takes its walking frame AND its tracking pan from the ARKit pose, i.e. whether the image
    motion (``dx`` / ``dy`` / ``resid`` / ``foe``) is never read (v26.7.0, HKA26.4 26.4.10 / 26.4.11): only the motion times are.

    Decides exactly as the runner does: ``ego.setup`` "causal" with a motion track, the first ready frame (``ready``), the ARKit pose
    judged on the sensors cropped to that frame's cutoff (``arkit_pose_in_effect``), and the switches. ``cutoffs`` None = frame time
    + ``ego.setupSensorLeadS``. The Lab's analysis stores times only for such a run; a re-run that needs the image motion computes it
    on demand."""
    ego = config.get("ego") or {}
    mt_all = np.asarray(motion_t, dtype=float)
    if sensors is None or setup_mode(config, {"t": mt_all}) != "causal":
        return False
    tms = np.asarray(frame_times, dtype=float)
    lead_s = float(ego.get("setupSensorLeadS", 0.10))
    cut = cut_array(cutoffs) if cutoffs is not None else tms + lead_s
    i0 = _first_ready(tms, cut, mt_all, sensors)
    if i0 >= len(tms):  # never ready: the whole-run setup reads the image motion
        return False
    in_effect = arkit_pose_in_effect(
        crop_sensors(sensors, -math.inf, float(cut[i0])), ego, str(ego.get("poseSource", "legacy"))
    )
    return _arkit_gate(ego, in_effect, arkit_walking, arkit_panning)[1]


class CausalRunner:
    """The frame pipeline with the series rebuilt from the samples so far (see the module docstring).

    The keyword switches are the app's runner switches (v26.7.0): ``arkit_walking`` (``LiveRunner.arkitWalking``, 26.4.10: the ARKit
    walking frame when the ARKit pose is in effect), ``arkit_panning`` (26.4.11: the tracking pan from the ARKit yaw),
    ``plane_fit_with_lidar`` (26.4.14: False = no plane fit on a LiDAR run) and ``anchored`` (the run-anchored ego history; a plain flag,
    read by ``_refresh``). ``RUNNER_KEYS`` has the defaults."""

    ego_engine: AnchoredEgo | None = (
        None  # v26.7.0 P1: the run-anchored series of the run in progress (None: the 30 s rebuild)
    )

    def __init__(
        self,
        stages: list[Stage] = STAGES,
        arkit_walking: bool = True,
        arkit_panning: bool = True,
        plane_fit_with_lidar: bool = False,
        anchored: bool = True,
    ) -> None:
        self.stages = stages
        self.arkit_walking = arkit_walking
        self.arkit_panning = arkit_panning
        self.plane_fit_with_lidar = plane_fit_with_lidar
        self.anchored = anchored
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
        cuts = sensor_cutoff_t if isinstance(sensor_cutoff_t, SensorCuts) else None
        # ``cut``: the setup cut (the first frame reads the snapshot's samples); ``refresh`` / ``ar_cut`` / ``gps_cut``: per frame
        cut = (
            cuts.setup
            if cuts is not None
            else (np.asarray(sensor_cutoff_t, dtype=float) if sensor_cutoff_t is not None else tms + lead_s)
        )
        if len(cut) != n:
            raise ValueError("sensor_cutoff_t must have one value per frame")
        refresh_cut = cuts.refresh if cuts is not None else cut
        ar_cuts = cuts.ar_cut if cuts is not None else cut
        gps_cuts = cuts.gps_cut if cuts is not None and cuts.gps is not None else None
        mt_all = np.asarray(motion["t"], dtype=float)
        # the first frame whose samples so far allow the series
        i0 = _first_ready(tms, cut, mt_all, sensors)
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
        # v26.7.0 (HKA26.4 26.4.10 / 26.4.11 / 26.4.14, Swift ``LiveRunner.step``): ARKit runs use the ARKit walking frame ("arkit": no
        # FOE / GPS series) and take the tracking pan from the ARKit yaw; a run with LiDAR does no plane fit
        force, s.arkit_pan = _arkit_gate(s.ego_cfg, s.pose_eff == "arkit", self.arkit_walking, self.arkit_panning)
        if force:
            s.ego_cfg = {**s.ego_cfg, "walkingFrame": "arkit"}  # a copy: the caller's config is never mutated
            walking_frame(s)
        s.plane_fit_off = s.lidar is not None and not self.plane_fit_with_lidar
        # v26.7.0 P1: the run-anchored series (the app's ``EgoIncremental``); None = unsupported run (or ``anchored`` off): the 30 s rebuild
        self.ego_engine = (
            AnchoredEgo.create(s, motion, sensors, float(tms[i0]), float(cut[i0])) if self.anchored else None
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
                self._refresh(
                    s,
                    motion,
                    sensors,
                    f.t,
                    float(refresh_cut[i]),
                    win_s,
                    margin_s,
                    None if gps_cuts is None else float(gps_cuts[i]),
                )
                self.refresh_ms.append((_time.perf_counter() - t0) * 1000.0)
            f.dt = max(0.0, f.t - s.prev_t)
            s.prev_t = f.t
            f.grid = s.grids[i]
            s.ar_cut = float(ar_cuts[i])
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
        if (
            self.ego_engine is not None and self.ego_engine.foe_on
        ):  # v26.7.1 (Swift ``LiveRunner.finish``): the run's FOE totals
            s.walk_info = self.ego_engine.walk_info(float(tms[n - 1]), float(refresh_cut[n - 1]))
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
        gps_cutoff: float | None = None,
    ) -> None:
        """The series for the frame at ``t``: the run-anchored engine's last ``win_s`` seconds, else the 30 s rebuild with the
        headings stitched. ``gps_cutoff`` (v26.7.1): the newest GPS fix the phone had, when it differs from the IMU's."""
        if self.ego_engine is not None:
            if gps_cutoff is None:
                self.ego_engine.apply(s, t, cutoff, win_s)
            else:
                self.ego_engine.apply(s, t, cutoff, win_s, gps_cutoff)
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
