"""v26.6.4: a recording without an IMU is refused (like one without lens information): the flow-only pass is gone."""

from __future__ import annotations

from typing import Any

import numpy as np
import pytest

from tests.phone_imu import phone_sensors

pytestmark = pytest.mark.real_imu


def _sens(n_gyro: int = 1200, n_accl: int = 1200, drop: tuple[str, ...] = ()) -> dict[str, Any]:
    s = phone_sensors(np.arange(0.0, 10.0, 0.1))
    out = {**s, "gyro": s["gyro"][:n_gyro], "gyro_t": s["gyro_t"][:n_gyro], "accl": s["accl"][:n_accl], "accl_t": s["accl_t"][:n_accl]}
    return {k: v for k, v in out.items() if k not in drop}


@pytest.mark.parametrize(
    ("sens", "expected"),
    [
        (None, False),
        (_sens(drop=("gyro", "gyro_t")), False),
        (_sens(drop=("accl", "accl_t")), False),
        (_sens(n_gyro=199), False),
        (_sens(n_accl=99), False),
        (_sens(), True),
    ],
)
def test_has_imu_needs_gyro_and_accl_with_enough_samples(monkeypatch: pytest.MonkeyPatch, sens: Any, expected: bool) -> None:
    from lab.store import recordings

    monkeypatch.setattr(recordings, "sensors_for", lambda rec_id: sens)
    assert recordings.has_imu("rec1") is expected


def test_a_run_request_without_an_imu_is_a_run_error(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> None:
    from lab import analysis, recordings
    from lab.store import errors, requests
    from tests.phone_lens import PHONE_HFOV_DEG

    rec = {"id": "rec1", "duration": 100.0, "width": 320, "height": 180, "fps": 10.0, "chapters": [], "name": "rec1",
           "headerDefaults": {"hfovDeg": PHONE_HFOV_DEG}}
    model = tmp_path / "m.pt"
    model.write_bytes(b"x")
    monkeypatch.setattr(recordings, "get_recording", lambda i: rec)
    monkeypatch.setattr(analysis, "list_models", lambda: [{"path": str(model), "name": "m", "default": True}])
    req = {"recording": "rec1", "start": 0, "end": 10, "fps": 6, "model": str(model)}
    monkeypatch.setattr(recordings, "sensors_for", lambda rec_id: None)
    with pytest.raises(errors.RunError, match="no IMU"):
        requests._normalise_request(req)
    monkeypatch.setattr(recordings, "sensors_for", lambda rec_id: _sens())
    assert requests._normalise_request(req)["recording"] == "rec1"


def test_the_engine_refuses_sensors_without_an_ego_series() -> None:
    from engine.egosignals import NoImuError
    from engine.egosignals.series import sensor_series

    assert sensor_series({}, None, np.arange(10.0), {}, 65.0) is None
    from engine.pipeline.stages import ego_series
    from engine.pipeline.state import RunState

    s = RunState()
    s.motion, s.times, s.sensors, s.ego_cfg = None, np.arange(10.0), {}, {"imu": {}}
    s.settings = type("S", (), {"hfov_deg": 65.0})()
    s.flow_lens = None
    with pytest.raises(NoImuError):
        ego_series(s)
