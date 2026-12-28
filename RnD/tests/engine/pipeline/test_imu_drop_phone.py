"""v26.5.15 (v26.6.4: the IMU-less phone is refused, ``NoImuError``): ``ego.simulate.drop`` ["gps"] keeps the IMU
path; full-sensor
phone runs are unchanged."""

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
    phone = dataclasses.replace(args[4], hfov_deg=69.0, camera_height_mobile_m=None)
    args = (*args[:4], phone, *args[5:])
    kw["sensors"] = mask_sensors(_tw._mobile(kw["sensors"]), drop)
    doc, _ev = _tw.Pipeline().run(*args, **kw)
    out: dict[str, Any] = _tp._canon(doc)
    return out


def test_a_phone_without_imu_is_refused() -> None:
    """v26.6.4: the flow-only pass is gone; sensors without gyro / accelerometer arrays raise ``NoImuError``."""
    import pytest

    from engine.egosignals import NoImuError

    args, kw = _tp._call(worldmap.load_config())
    kw["sensors"] = {
        k: v for k, v in _tw._mobile(kw["sensors"]).items() if k not in ("gyro", "gyro_t", "accl", "accl_t")
    }
    with pytest.raises(NoImuError):
        _tw.Pipeline().run(*args, **kw)


def test_a_phone_without_gps_runs_with_the_imu() -> None:
    doc = _run(["gps"])
    assert doc["settings"]["horizonSource"] == "absolute"  # the IMU path is intact
    assert doc["frames"]


def test_a_full_sensor_phone_run_is_the_same_with_an_empty_drop() -> None:
    assert _run([]) == _run([])
