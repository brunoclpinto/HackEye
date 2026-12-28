"""Synthetic phone IMU for the synthetic test scenes (v26.6.4).

A run needs the phone's IMU (the flow-only pass is gone), so every synthetic scene is run with the sensors of a phone walking
in place: a gyroscope and an accelerometer in the canonical channel order (``engine.egosignals.iphone.map_axes``: channel 0 up,
1 right, 2 forward; reaction convention, + up), a vertical bob at the step cadence, a camera pitch that puts the horizon of the
scene on its drawn row, and an optional turn (yaw rate). No GPS, no gravity vector, no attitude: the heading is the gyro's,
the pitch the low-passed accelerometer's.

``phone_sensors(times, ...)`` returns the sensors dict ``run_collision(..., sensors=...)`` takes. Tests that need a standing
user pass ``walking=False``; tests that turn pass ``turn=(t0, t1, degrees right)``.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np

G = 9.81
RATE_HZ = 100.0


def horizon_pitch_deg(hv: float, gh: int, focal_px: float) -> float:
    """The camera pitch (+ = looking up) that puts the image horizon at row fraction ``hv`` of a ``gh``-row grid with focal ``focal_px``
    (``HorizonAbsolute``: row = (gh / 2 + f tan(pitch)) / gh)."""
    return math.degrees(math.atan((hv * gh - gh / 2.0) / focal_px))


def phone_sensors(
    times: Any,
    pitch_deg: float = 0.0,
    cadence_hz: float = 1.8,
    walking: bool = True,
    turn: tuple[float, float, float] | None = None,
    bob: float = 1.5,
    lead_s: float = 8.0,
    yaw_rate_dps: tuple[Any, Any] | None = None,
    quiet: tuple[tuple[float, float], ...] = (),
    jitter: tuple[tuple[float, float], ...] = (),
) -> dict[str, Any]:
    """Phone sensors covering ``times`` (+- ``lead_s``): bob ``bob`` m/s2 at ``cadence_hz`` when ``walking``; ``turn`` = (t0, t1,
    degrees to the right) spread evenly (or ``yaw_rate_dps`` = (times, deg/s, + = right) of any shape); the camera pitched
    ``pitch_deg`` (+ = up). ``quiet`` = spans (s) where the user stands still (no bob, no gyro noise); ``jitter`` = spans where the
    accelerometer is as active as walking but has no step rhythm (broadband noise: no cadence, not stationary)."""
    tt = np.asarray(times, dtype=float)
    t0, t1 = (float(tt.min()), float(tt.max())) if len(tt) else (0.0, 1.0)
    t = np.arange(t0 - lead_s, t1 + lead_s, 1.0 / RATE_HZ)
    th = math.radians(pitch_deg)
    # gravity unit in the canonical channels (up, right, forward): looking up (+pitch) = less forward reaction (pitchSign -1)
    gu = np.array([math.cos(th), 0.0, -math.sin(th)])
    accl = np.tile(gu * G, (len(t), 1))
    rng = np.random.RandomState(0)
    if walking:
        accl = accl + (bob * np.sin(2 * math.pi * cadence_hz * t) + 0.05 * rng.randn(len(t)))[:, None] * gu
    for a, b in quiet:
        m = (t >= a) & (t < b)
        accl[m] = gu * G
    for a, b in jitter:
        m = (t >= a) & (t < b)
        accl[m] = gu * G + (2.0 * rng.randn(int(m.sum())))[:, None] * gu
    rate = np.zeros(len(t))  # rad/s, + = turning right
    if turn:
        a, b, deg = turn
        rate[(t >= a) & (t < b)] = math.radians(deg) / max(b - a, 1e-9)
    if yaw_rate_dps is not None:
        rate = np.radians(np.interp(t, np.asarray(yaw_rate_dps[0], dtype=float), np.asarray(yaw_rate_dps[1], dtype=float)))
    gyro = (-rate)[:, None] * gu[None, :]  # yawSign -1: rate = -(gyro . gravity unit)
    if walking:
        noise = 0.002 * rng.randn(len(t), 3)  # rad/s: a phone gyro's noise
        for a, b in quiet:
            noise[(t >= a) & (t < b)] = 0.0
        gyro = gyro + noise
    return {
        "gyro": gyro,
        "gyro_t": t.copy(),
        "accl": accl,
        "accl_t": t.copy(),
        "imu": {"host": True, "camera": "host"},
        "source": "iphone",
    }


def no_cadence_sensors(grids: Any, times: Any, settings: Any) -> dict[str, Any]:
    """A phone that is active but has no step rhythm (the whole run jittery: no cadence, not stationary): what "no motion track, no
    cadence" meant before v26.6.4, for the depth-scale tests that need a run without gait information."""
    t = np.asarray(times, dtype=float)
    pitch = horizon_pitch_deg(float(settings.horizon_default), int(np.asarray(grids).shape[1]), _fy(grids, settings))
    return phone_sensors(t, pitch_deg=pitch, jitter=((float(t.min()) - 10.0, float(t.max()) + 10.0),))


def _fy(grids: Any, settings: Any) -> float:
    from engine.core.lens import Lens, lens_for

    g = np.asarray(grids)
    k = getattr(settings, "lens", None)
    lens = lens_for(k, float(settings.hfov_deg), int(g.shape[2]), int(g.shape[1])) if k is not None else Lens.from_hfov(float(settings.hfov_deg), int(g.shape[2]), int(g.shape[1]))
    return float(lens.fy)


def scene_sensors(grids: Any, times: Any, settings: Any, motion: Any = None) -> dict[str, Any]:
    """The phone sensors a synthetic scene is run with when a test gives none: the camera pitched so that the gravity horizon sits on
    ``settings.horizon_default`` (the row the scene is drawn with), walking at the cadence of the scene's ``motion["dy"]`` (1.8 Hz without
    a motion track; standing still when the motion track has no bob), turning as its ``dx`` does (heading = -dx x hfov)."""
    from engine.core.lens import Lens, lens_for

    g = np.asarray(grids)
    gh, gw = int(g.shape[1]), int(g.shape[2])
    hfov = float(settings.hfov_deg)
    k = getattr(settings, "lens", None)
    lens = lens_for(k, hfov, gw, gh) if k is not None else Lens.from_hfov(hfov, gw, gh)
    pitch = horizon_pitch_deg(float(settings.horizon_default), gh, float(lens.fy))
    cadence, walking, rate = 1.8, True, None
    if motion is not None and len(motion["t"]) > 8:
        mt = np.asarray(motion["t"], dtype=float)
        dy = np.nan_to_num(np.asarray(motion["dy"], dtype=float))
        dx = np.nan_to_num(np.asarray(motion["dx"], dtype=float))
        walking = float(dy.std()) > 0.004
        if walking:
            dt = float(np.median(np.diff(mt)))
            f = np.fft.rfftfreq(len(dy), dt)
            a = np.abs(np.fft.rfft(dy - dy.mean()))
            band = (f >= 0.8) & (f <= 3.5)
            if band.any():
                cadence = float(f[band][int(np.argmax(a[band]))])
        step = -dx * hfov  # degrees of heading per motion sample (+ = right)
        if np.abs(step).max() > 0:
            rate = (mt, step / np.maximum(np.gradient(mt), 1e-6))
    return phone_sensors(times, pitch_deg=pitch, cadence_hz=cadence, walking=walking, yaw_rate_dps=rate)
