"""The frame pipeline entry point: ``run_collision`` (moved from collision.py in p4-02)."""

# ruff: noqa: E501
from __future__ import annotations

from typing import Any

from engine.pipeline import keyframe
from engine.pipeline.live import CausalRunner, setup_mode
from engine.pipeline.stages import STAGES, finish, setup
from engine.pipeline.state import FrameState


def run_collision(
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
    runner: Any = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Per-frame hazards and the speech/tone event list. ``motion`` = {"t","dx","dy"} arrays or None.

    ``sensors`` (v26.2.11): the recording's device telemetry (``sensors.extract``, on the recording's time line) or None; with it the heading
    comes from the gyro (``ego.headingSource``), the cadence / stationary from the accelerometer, and the ego block gains the gravity pitch /
    roll and the GPS fix. Without it the pass is exactly the v26.2.10 one.

    ``lidar`` (v26.5.2): None, or a callable ``t -> (Dh, Dw) float array | None`` (video time -> the frame's LiDAR depth in
    metres, planar z, resampled to the depth map's grid, NaN = no measurement; None = no LiDAR frame at that time). The Lab reads the
    file; the engine never does. Used only on a mobile rig with relative (anchored) depth and ``depth.lidar.mode`` not "off": it
    anchors the depth scale, fuses into the near range and measures the camera height (``ego.depthScaleSource: "lidar"``).

    ``depth["anchor"] == "plane-lidar"`` (v26.5.21, ``hkm``): resolved at setup to "plane" when a mobile rig reads a LiDAR (``lidar`` given and
    ``depth.lidar.mode`` not "off"), else to "none" (plain metric metres, no plane fit / tracking, no gravity needed).

    ``sensor_cutoff_t`` (v26.6.0, ``ego.setup`` "causal" only): None, or one value per frame = the newest sensor sample (video clock) the
    frame may read (the phone's timings sidecar: frame start); None = frame t + ``ego.setupSensorLeadS``.

    ``runner`` (v26.7.0, Lab-only A/B): None, or the switches of ``CausalRunner`` (``engine.core.config.RUNNER_KEYS``: ``arkit_walking``,
    ``arkit_panning``, ``plane_fit_with_lidar``, ``anchored``); the whole-run path ignores it. None = the phone's defaults.

    ``sounds`` (v26.1.16): the Lab's sound profile ({"kinds": {...}, "speechRate"}, see ``resolve_sounds``) or None = the defaults of
    ``collision.json`` ``tones``; it sets the pitch, duration and repeat interval of the tone events.

    ``window`` (None = the grids cover the whole frame) = {"c0", "cols", "x0", "y0", "w", "h", "srcW", "srcH"}: the grids
    always span the FULL frame (bearings, focal length, principal point, seed box, horizon stay those of the source lens);
    cells outside the analysed window hold ``NO_DATA`` and the depth maps are NaN there. Only the horizon fit needs to
    know the window edges (they are crops, not path edges), and the output records the window.

    ``depth`` = {"t": (N,), "depth": (N, Dh, Dw), "units": "metric" | "relative",
    optional "anchor": "per-frame" | "initial" | "plane" | "plane-lidar" | "none"} or None (anchor default: per-frame for relative, none for metric): one depth map per
    analysed frame (nearest ``t``); missing units = metric (metres). Relative depth (scale only, drifting per
    frame) is anchored every frame on the ground under our feet (``_DepthAnchor``) and levelled by walking
    (``_DepthScale``, ground k until its first estimate); with no anchor ``depthM`` is null. It is always reported as ``depthM``; it drives the distances only when
    ``settings.distance_source`` is "depth"."""
    if setup_mode(config, motion) == "causal":  # v26.6.0: the series from the samples so far (the phone's workflow)
        return CausalRunner(**(runner or {})).run(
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
            sensor_cutoff_t,
        )
    s = setup(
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

    for i in range(s.n):
        f = FrameState()
        f.i = i
        if s.progress is not None:
            s.progress(i, s.n)  # v26.2.10: the Lab's job reports (and may cancel by raising) between frames
        f.t = float(s.times[i])
        f.dt = max(0.0, f.t - s.prev_t)
        s.prev_t = f.t
        f.grid = s.grids[i]
        f.keyframe = keyframe.is_keyframe(s, i)  # v26.4.9: always True at keyframeEvery 1

        for st in STAGES:
            st.fn(s, f)

    return finish(s)
