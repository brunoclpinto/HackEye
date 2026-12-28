"""v26.5.4: the offline world-map pass reads the depth the live map read (the LiDAR near fusion of a mobile rig)."""

from __future__ import annotations

from typing import Any

import numpy as np
import pytest

from lab import recordings
from lab.stages import collision as stage_collision
from lab.stages import worldmap as stage


def _setup(monkeypatch: pytest.MonkeyPatch, lid: np.ndarray[Any, Any] | None) -> None:
    monkeypatch.setattr(recordings, "get_recording", lambda rec_id: {"id": rec_id})
    monkeypatch.setattr(
        stage_collision, "lidar_provider", lambda rec, hw, ho=0: None if lid is None else (lambda t: lid)
    )


DOC = {"request": {"recording": "rec1"}}


def test_no_lidar_settings_or_no_provider_leave_the_pass_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    _setup(monkeypatch, np.full((2, 2), 1.0, np.float32))
    assert stage.mobile_depth_fn(DOC, {"settings": {}}, [0.0], (2, 2)) is None  # a run without LiDAR
    assert stage.mobile_depth_fn(DOC, {"settings": {"depthMobile": {"objectFactor": 0.75}}}, [0.0], (2, 2)) is None
    _setup(monkeypatch, None)
    assert stage.mobile_depth_fn(DOC, {"settings": {"depthMobile": {"lidar": {"nearM": 5.0}}}}, [0.0], (2, 2)) is None


def test_fusion_on_lidar_scaled_frames_only(monkeypatch: pytest.MonkeyPatch) -> None:
    lid = np.array([[1.0, 4.5], [np.nan, 9.0]], np.float32)  # near, in the blend, no record, beyond nearM
    _setup(monkeypatch, lid)
    hz = {
        "settings": {"depthMobile": {"lidar": {"nearM": 5.0, "blendM": 1.0, "holdOut": 0}}},
        "frames": [
            {"ego": {"depthScale": 0.5, "depthScaleSource": "lidar"}},
            {"ego": {"depthScale": 0.5, "depthScaleSource": "plane"}},
        ],
    }
    fn = stage.mobile_depth_fn(DOC, hz, [0.0, 1.0], (2, 2))
    mono = np.full((2, 2), 4.0, np.float16)  # raw units: x 0.5 = 2 m
    out = fn(0, mono)
    assert out[0, 0] == pytest.approx(2.0)  # LiDAR 1 m / 0.5 scale
    assert out[0, 1] == pytest.approx(0.5 * (4.5 / 0.5) + 0.5 * 4.0, abs=0.01)  # halfway through the blend
    assert out[1, 0] == 4.0 and out[1, 1] == 4.0  # no record / beyond nearM: the mono map
    assert np.array_equal(fn(1, mono), mono)  # the scale of that frame was not LiDAR's
    assert fn(0, None) is None
