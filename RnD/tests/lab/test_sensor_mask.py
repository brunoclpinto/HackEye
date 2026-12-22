"""v26.5.15: ``ego.simulate.drop`` masks the sensors dict of a collision pass (a copy; the recordings cache is never touched)."""

from __future__ import annotations

import numpy as np
import pytest

from lab.stages.collision import SIM_GROUPS, mask_sensors, simulate_drop_groups


def _sens() -> dict:
    s = {k: np.zeros(3) for g in SIM_GROUPS.values() for k in g}
    s.update(lens={"fx": 1}, imu={"host": True, "camera": "host"}, source="iphone", frame_K=np.zeros((3, 4)),
             frame_t=np.zeros(3), shut=np.zeros(3), shut_t=np.zeros(3), isog=np.zeros(3), isog_t=np.zeros(3))
    return s


KEEP = ("lens", "imu", "source", "frame_K", "frame_t", "shut", "shut_t", "isog", "isog_t")


def test_gps_drop_removes_every_gps_key_and_nothing_else() -> None:
    s = _sens()
    out = mask_sensors(s, ["gps"])
    assert not any(k in out for k in SIM_GROUPS["gps"])
    assert all(k in out for k in SIM_GROUPS["imu"] + KEEP)


def test_imu_drop_removes_the_motion_keys_and_keeps_the_host_marker() -> None:
    out = mask_sensors(_sens(), ["imu"])
    assert not any(k in out for k in SIM_GROUPS["imu"])
    assert all(k in out for k in SIM_GROUPS["gps"] + KEEP)
    assert out["imu"]["host"] is True


def test_the_input_dict_is_never_mutated() -> None:
    s = _sens()
    keys = set(s)
    mask_sensors(s, ["gps", "imu"])
    assert set(s) == keys


def test_lidar_and_empty_drops_return_the_same_dict() -> None:
    s = _sens()
    assert mask_sensors(s, []) is s
    assert mask_sensors(s, ["lidar"]) is s  # lidar = the lidar mode off, not a sensors key
    assert mask_sensors(None, ["gps"]) is None


def test_simulate_drop_groups_validates_and_orders() -> None:
    assert simulate_drop_groups({"ego": {"simulate": {"drop": ["imu", "lidar"]}}}) == ["lidar", "imu"]
    assert simulate_drop_groups({"ego": {}}) == []
    with pytest.raises(ValueError):
        simulate_drop_groups({"ego": {"simulate": {"drop": ["radar"]}}})
