"""v26.5.19: per-frame camera inputs of the HKM26.1 phone depth model (`constants.HKM_DEPTH`) in analysis.

``HkmCamera.at(t)`` -> ``{fx, fy, height_m, pitch_deg}`` for the frame at video time ``t``:

* ``fx`` / ``fy`` (pixels of the source frame, also the pixel scale of a portrait window crop): the telemetry's
  per-frame ``K`` (``sens["frame_K"]`` at ``sens["frame_t"]``, nearest frame; scaled by recording width / ``lens.w``),
  else the median ``sens["lens"]``, else a pinhole from the recording's horizontal field of view (settings / header).
* ``height_m``: the camera height the collision pass starts from for this recording: the phone-on-chest prior
  (``heightRatioMobile`` x user height) for a phone, else the body / mount camera height
  (``collision.resolve_settings``).
* ``pitch_deg`` (below the horizon, down = +): minus the engine's gravity pitch (``imu.gravity_angles_device`` with
  the ``ego.imu`` config, interpolated at ``t + mobileTimeOffsetS``, as ``egosignals.series`` does); the
  accelerometer pitch when there is no gravity vector. ``cond="zeros"`` (request ``depthCond``) or sensors without
  IMU: None, i.e. the model's pitch input is 0 deg. The engine has no no-IMU pitch estimate before depth exists (its
  ground-plane pitch needs the depth), so the IMU-dropped case is a zero pitch, which the model saw in training
  (cond dropout 0.15).
"""

from __future__ import annotations

from typing import Any

import numpy as np

from engine.infer.depth.hkm import hfov_focal
from lab import recordings


class HkmCamera:
    def __init__(self, rec: dict[str, Any], cond: str = "imu") -> None:
        import collision

        self.src_w = int(rec["width"])
        config = collision.load_config()
        stored = recordings.get_settings(rec["id"], config["defaultMount"])
        settings = collision.resolve_settings(
            config,
            stored["mount"],
            stored["hfovDeg"],
            stored["cameraHeightM"],
            stored["stepLengthM"],
            projection=stored["projection"],
            distance_source=stored["distanceSource"],
            user_height_m=stored["userHeightM"],
            camera_location=stored["cameraLocation"],
            camera_side=stored["cameraSide"],
            object_distance=stored["objectDistance"],
            use_horizon=stored["useHorizon"],
        )
        mobile_h = getattr(settings, "camera_height_mobile_m", None)
        self.height_m = float(mobile_h if (rec.get("telemetry") and mobile_h) else settings.camera_height_m)
        self.hfov_deg = float(settings.hfov_deg)
        sens = recordings.sensors_for(rec["id"]) if rec.get("telemetry") else None
        self.frame_t: Any = None
        self.frame_k: Any = None
        self.lens_k: tuple[float, float] | None = None
        self._pitch: tuple[Any, Any] | None = None
        self.pitch_source = "zeros"
        self.k_source = "hfov"
        self.k_scale = 1.0
        if not sens:
            return
        lens = sens.get("lens")
        lw = float(lens["w"]) if lens and float(lens.get("w", 0)) > 0 else 0.0
        self.k_scale = self.src_w / lw if lw else 1.0
        fk, ft = sens.get("frame_K"), sens.get("frame_t")
        if fk is not None and ft is not None and len(fk) and len(fk) == len(ft):
            self.frame_k, self.frame_t, self.k_source = np.asarray(fk, float), np.asarray(ft, float), "frame_K"
        elif lens and float(lens.get("fx", 0)) > 0:
            self.lens_k, self.k_source = (float(lens["fx"]), float(lens["fy"])), "lens"
        if cond == "imu":
            self._init_pitch(sens, config)

    def _init_pitch(self, sens: dict[str, Any], config: dict[str, Any]) -> None:
        from engine.egosignals import imu

        icfg = (config.get("ego") or {}).get("imu") or {}
        got = imu.gravity_angles_device(sens, icfg) if str(icfg.get("mobilePitchSource", "grav")) == "grav" else None
        if got is not None:
            self.pitch_source = "grav"
        elif "accl" in sens and "accl_t" in sens:
            tau = float((config.get("ego") or {}).get("gravityTauS", 0.5))
            got = imu.gravity_angles(sens, {**icfg, "gravityTauS": tau})
            self.pitch_source = "accl"
        if got is not None:
            t, pitch, _ = got
            self._pitch = (np.asarray(t, float) - float(icfg.get("mobileTimeOffsetS", 0.0)), np.asarray(pitch, float))

    def at(self, t: float) -> dict[str, float | None]:
        if self.frame_k is not None:
            i = int(np.clip(np.searchsorted(self.frame_t, t), 1, len(self.frame_t) - 1)) if len(self.frame_t) > 1 else 0
            if len(self.frame_t) > 1 and abs(self.frame_t[i - 1] - t) <= abs(self.frame_t[i] - t):
                i -= 1
            k = self.frame_k[i]
            fx, fy = float(k[0]) * self.k_scale, float(k[1]) * self.k_scale
        elif self.lens_k is not None:
            fx, fy = self.lens_k[0] * self.k_scale, self.lens_k[1] * self.k_scale
        else:
            fx = fy = hfov_focal(self.src_w, self.hfov_deg)
        pitch: float | None = None
        if self._pitch is not None:
            pitch = -float(np.interp(t, self._pitch[0], self._pitch[1]))  # engine: + = up; the model: + = down
        return {"fx": fx, "fy": fy, "height_m": self.height_m, "pitch_deg": pitch}
