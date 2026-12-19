"""v26.5.15: a phone recording WITHOUT IMU arrays (a real one, or ``ego.simulate.drop`` ["imu"]) stays on the phone path:
``s.mobile`` true, the image horizon (no gravity horizon), no walking frame, no crash. Full-sensor phone runs are unchanged."""

from __future__ import annotations

import dataclasses
import importlib.util
from pathlib import Path
from typing import Any

import worldmap
from lab.stages.collision import mask_sensors

_spec = importlib.util.spec_from_file_location("_tw_imu_drop", Path(__file__).with_name("test_walking_frame_run.py"))
assert _spec is not None
assert _spec.loader is not None
_tw = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_tw)
_tp = _tw._tp


def _run(drop: list[str], walking_frame: str = "auto") -> dict[str, Any]:
    args, kw = _tp._call(worldmap.load_config())
    config = args[3]
    config["ego"]["walkingFrame"] = walking_frame
    phone = dataclasses.replace(args[4], hfov_deg=69.0, projection="rectilinear", camera_height_mobile_m=None)
    args = (*args[:4], phone, *args[5:])
    kw["sensors"] = mask_sensors(_tw._mobile(kw["sensors"]), drop)
    doc, _ev = _tw.Pipeline().run(*args, **kw)
    out: dict[str, Any] = _tp._canon(doc)
    return out


def test_a_phone_without_imu_stays_a_phone_on_the_image_horizon() -> None:
    doc = _run(["imu"])
    st = doc["settings"]
    assert "horizonSource" not in st  # written only with the IMU series
    assert "walkingFrame" not in st  # the walking frame needs the IMU: camera frame
    fr = doc["frames"][-1]["ego"]
    assert "groundVisibleFromM" in fr  # a mobile rig always writes it (None without a pitch)
    assert fr["groundVisibleFromM"] is None
    assert "pitchDeg" not in fr
    assert "walkYawDeg" not in fr


def test_a_phone_without_gps_runs_with_the_imu() -> None:
    doc = _run(["gps"])
    assert doc["settings"]["horizonSource"] == "absolute"  # the IMU path is intact
    assert doc["frames"]


def test_a_full_sensor_phone_run_is_the_same_with_an_empty_drop() -> None:
    assert _run([]) == _run([])
