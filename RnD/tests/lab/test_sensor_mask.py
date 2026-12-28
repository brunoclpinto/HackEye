"""v26.5.15: ``ego.simulate.drop`` masks the sensors dict of a collision pass (a copy; the recordings cache is never touched)."""

from __future__ import annotations

import numpy as np
import pytest

from lab.stages.collision import SIM_GROUPS, mask_sensors, simulate_drop_groups


IMU_KEYS = ("gyro", "gyro_t", "accl", "accl_t", "grav", "grav_t", "heading", "heading_t", "q", "game_q", "game_q_t", "gyro_bias_corrected")


def _sens() -> dict:
    s = {k: np.zeros(3) for k in IMU_KEYS + SIM_GROUPS["gps"]}
    s.update(lens={"fx": 1}, imu={"host": True, "camera": "host"}, source="iphone", frame_K=np.zeros((3, 4)),
             frame_t=np.zeros(3), shut=np.zeros(3), shut_t=np.zeros(3), isog=np.zeros(3), isog_t=np.zeros(3))
    return s


KEEP = ("lens", "imu", "source", "frame_K", "frame_t", "shut", "shut_t", "isog", "isog_t")


def test_gps_drop_removes_every_gps_key_and_nothing_else() -> None:
    s = _sens()
    out = mask_sensors(s, ["gps"])
    assert not any(k in out for k in SIM_GROUPS["gps"])
    assert all(k in out for k in IMU_KEYS + KEEP)


def test_there_is_no_imu_group() -> None:
    assert set(SIM_GROUPS) == {"gps", "arkit"}  # v26.6.4: a run needs the IMU, it is never simulated away; v26.6.5: arkit
    s = _sens()
    assert mask_sensors(s, ["lidar"]) is s


def test_the_input_dict_is_never_mutated() -> None:
    s = _sens()
    keys = set(s)
    mask_sensors(s, ["gps"])
    assert set(s) == keys


def test_lidar_and_empty_drops_return_the_same_dict() -> None:
    s = _sens()
    assert mask_sensors(s, []) is s
    assert mask_sensors(s, ["lidar"]) is s  # lidar = the lidar mode off, not a sensors key
    assert mask_sensors(None, ["gps"]) is None


def test_simulate_drop_groups_validates_and_orders() -> None:
    assert simulate_drop_groups({"ego": {"simulate": {"drop": ["gps", "lidar"]}}}) == ["lidar", "gps"]
    assert simulate_drop_groups({"ego": {}}) == []
    with pytest.raises(ValueError):
        simulate_drop_groups({"ego": {"simulate": {"drop": ["radar"]}}})
    with pytest.raises(ValueError):
        simulate_drop_groups({"ego": {"simulate": {"drop": ["imu"]}}})  # v26.6.4


def test_arkit_drop_removes_the_arkit_lines_and_nothing_else() -> None:
    """v26.6.5: ``ego.simulate.drop: ["arkit"]`` (the calibration harness's "hide ARKit"); a recording without ARKit lines is unchanged."""
    s = _sens()
    s.update(arpose_t=np.zeros(3), arpose=np.zeros((3, 4, 4)), arpose_tracking=np.zeros(3), planes=[{"t": 0.0}])
    out = mask_sensors(s, ["arkit"])
    assert not any(k in out for k in SIM_GROUPS["arkit"])
    assert all(k in out for k in IMU_KEYS + SIM_GROUPS["gps"] + KEEP)
    assert all(k in s for k in SIM_GROUPS["arkit"])  # the input is untouched
    plain = _sens()
    assert set(mask_sensors(plain, ["arkit"])) == set(plain)  # no ARKit lines: the same keys
    assert simulate_drop_groups({"ego": {"simulate": {"drop": ["arkit", "gps", "lidar"]}}}) == ["lidar", "gps", "arkit"]
