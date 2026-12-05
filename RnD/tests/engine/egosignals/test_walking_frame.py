"""v26.5.1 (W2): the phone's attitude heading, psi_w (the walking axis against the camera axis) and the 1 Hz GPS course.

Synthetic sensors with known answers: a quaternion for every compass heading, a walk on a known course with the camera
yawed a known angle off it, the clamp, the hold, the early-outs, and "a GoPro stream has none of it".
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pytest
from scipy.spatial.transform import Rotation

from engine.egosignals import imu


def _quat_for_heading(heading_deg: float, pitch_deg: float = 0.0) -> list[float]:
    """CoreMotion-style quaternion (x y z w, device -> reference frame, z up, x north) of a phone held upright whose
    back camera looks along compass heading ``heading_deg`` (clockwise from the reference x axis), tilted up by
    ``pitch_deg``."""
    h, p = np.radians(heading_deg), np.radians(pitch_deg)
    fwd = np.array([np.cos(h) * np.cos(p), -np.sin(h) * np.cos(p), np.sin(p)])  # camera axis, reference frame
    z_dev = -fwd  # the back camera looks along -z of the device
    up = np.array([0.0, 0.0, 1.0])
    x_dev = np.cross(up, z_dev)
    x_dev /= np.linalg.norm(x_dev)
    y_dev = np.cross(z_dev, x_dev)
    return [float(v) for v in Rotation.from_matrix(np.stack([x_dev, y_dev, z_dev], axis=1)).as_quat()]


def _sens(headings: Any, t: Any, with_q: bool = True, heading_deg: Any = None) -> dict[str, Any]:
    out: dict[str, Any] = {"heading_t": np.asarray(t, dtype=float)}
    if with_q:
        out["q"] = np.array([_quat_for_heading(h) for h in headings])
    out["heading"] = np.asarray(headings if heading_deg is None else heading_deg, dtype=float)
    return out


def _gps(
    course_deg: float, n_s: float = 120.0, hz: float = 1.0, speed: float = 1.3, h_acc: float = 4.0
) -> dict[str, Any]:
    t = np.arange(0.0, n_s, 1.0 / hz)
    lat0, lon0 = 41.0, -8.6
    east = speed * t * np.sin(np.radians(course_deg))
    north = speed * t * np.cos(np.radians(course_deg))
    g = np.zeros((len(t), 5))
    g[:, 0] = lat0 + north / 110540.0
    g[:, 1] = lon0 + east / (111320.0 * np.cos(np.radians(lat0)))
    g[:, 3] = speed
    return {"gps": g, "gps_t": t, "gps_fix": np.full(len(t), 3), "gps_dop": np.full(len(t), h_acc / 5.0)}


# ---- attitude heading ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize("heading", [0.0, 10.0, 90.0, 179.0, 181.0, 270.0, 350.0])
def test_attitude_heading_is_the_compass_heading_of_the_camera_axis(heading: float) -> None:
    q = np.array([_quat_for_heading(heading)])
    got = imu.attitude_heading(q)[0]
    assert float(imu.wrap_deg(got - heading)) == pytest.approx(0.0, abs=1e-6)


def test_attitude_heading_grows_with_a_right_turn() -> None:
    # sign test: turning right (clockwise seen from above) is a larger heading, the sign of ``heading_series``
    q = np.array([_quat_for_heading(h) for h in (0.0, 5.0, 10.0)])
    h = imu.attitude_heading(q)
    assert h[1] - h[0] == pytest.approx(5.0, abs=1e-6)
    assert h[2] - h[1] == pytest.approx(5.0, abs=1e-6)


def test_attitude_heading_ignores_the_tilt_and_drops_unusable_samples() -> None:
    q = np.array([_quat_for_heading(40.0, pitch_deg=-7.0), _quat_for_heading(40.0, pitch_deg=80.0), [np.nan] * 4])
    h = imu.attitude_heading(q)
    assert h[0] == pytest.approx(40.0, abs=1e-6)
    assert np.isnan(h[1])  # the camera looks (almost) straight up: no heading
    assert np.isnan(h[2])
    assert np.isnan(imu.attitude_heading(np.array([[0.1, 0.1, 0.1, 0.1]]))[0])  # not a unit quaternion


# ---- device heading series -----------------------------------------------------------------------------------------


def test_device_heading_unwraps_through_north_and_starts_at_zero() -> None:
    t = np.arange(0.0, 20.0, 0.1)
    comp = (350.0 + 3.0 * t) % 360.0  # a right turn at 3 deg/s through north
    s = _sens(comp, t)
    rel, ab, info = imu.device_heading_series(s, t, {"timeOffsetS": 0.0})  # type: ignore[misc]
    assert info["source"] == "q"
    assert rel[0] == 0.0
    assert rel[-1] == pytest.approx(3.0 * 19.9, abs=1e-6)
    assert np.all(np.diff(rel) > 0)
    # absolute: the first sample's heading, unwrapped
    assert float(imu.wrap_deg(ab[0] - 350.0)) == pytest.approx(0.0, abs=1e-6)


def test_device_heading_falls_back_to_the_coremotion_heading() -> None:
    t = np.arange(0.0, 10.0, 0.1)
    s = _sens(np.zeros(len(t)), t, with_q=False, heading_deg=(100.0 + 2.0 * t) % 360.0)
    rel, _ab, info = imu.device_heading_series(s, t, None)  # type: ignore[misc]
    assert info["source"] == "headingDeg"
    assert rel[-1] == pytest.approx(2.0 * 9.9, abs=1e-6)
    s["heading"] = np.full(len(t), -1.0)  # CoreMotion's "invalid"
    assert imu.device_heading_series(s, t, None) is None


def test_device_heading_is_none_without_attitude_and_applies_the_time_offset() -> None:
    assert imu.device_heading_series({"gyro_t": np.arange(5.0), "gyro": np.zeros((5, 3))}, np.arange(5.0)) is None
    t = np.arange(0.0, 20.0, 0.1)
    s = _sens(5.0 * t, t)
    a = imu.device_heading_series(s, t, {"timeOffsetS": 0.0})
    b = imu.device_heading_series(s, t, {"timeOffsetS": -0.1})
    assert a is not None
    assert b is not None
    assert a[1][50] - b[1][50] == pytest.approx(0.5, abs=1e-6)  # the frame at t shows what the sensor felt at t - 0.1


def test_crop_keeps_the_attitude_streams() -> None:
    t = np.arange(0.0, 20.0, 0.1)
    s = {**_sens(t, t), **_gps(0.0, 20.0)}
    c = imu.crop(s, 5.0, 10.0)
    assert len(c["q"]) == len(c["heading"]) == len(c["heading_t"]) == 51
    assert c["heading_t"][0] == pytest.approx(5.0)


# ---- psi_w ---------------------------------------------------------------------------------------------------------


def _psi(
    camera_minus_course: float, course: float = 90.0, n_s: float = 120.0, **cfg: Any
) -> tuple[Any, Any, dict[str, Any]]:
    """psi_w of a walk on ``course`` with the camera pointing ``camera_minus_course`` degrees to the right of it."""
    t = np.arange(0.0, n_s, 0.1)
    s = _gps(course, n_s)
    heading = np.full(len(t), course + camera_minus_course)
    return imu.walking_yaw(s, t, heading, cfg)


@pytest.mark.parametrize(("offset", "expect"), [(-10.0, 10.0), (10.0, -10.0), (0.0, 0.0), (-20.0, 20.0)])
def test_walking_yaw_sign_and_value(offset: float, expect: float) -> None:
    # a camera yawed 10 deg LEFT of the walking direction (offset -10): the walking axis is 10 deg to its RIGHT = +10
    psi, valid, info = _psi(offset)
    assert valid[-1]
    assert psi[-1] == pytest.approx(expect, abs=0.5)
    assert info["medianDeg"] == pytest.approx(expect, abs=0.5)


def test_walking_yaw_item_on_the_walking_axis_reads_clock_12() -> None:
    from engine.core.clock import clock_quarter

    psi, _valid, _ = _psi(-15.0)
    camera_bearing = 15.0  # the item dead ahead of the walker is 15 deg right of the camera axis
    assert clock_quarter(camera_bearing) == 2  # "12:30" seen from the camera
    assert clock_quarter(camera_bearing - float(psi[-1])) == 0  # "12" along the walking axis


def test_walking_yaw_is_clamped() -> None:
    psi, valid, _ = _psi(-60.0)
    assert valid[-1]
    assert psi[-1] == pytest.approx(25.0)
    psi, _valid, _ = _psi(60.0)
    assert psi[-1] == pytest.approx(-25.0)
    psi, _valid, _ = _psi(-60.0, clampDeg=40.0)
    assert psi[-1] == pytest.approx(40.0)


def test_walking_yaw_is_zero_and_invalid_without_a_course() -> None:
    t = np.arange(0.0, 120.0, 0.1)
    h = np.full(len(t), 90.0)
    psi, valid, info = imu.walking_yaw({"gyro_t": t}, t, h, {})  # no GPS at all
    assert not valid.any()
    assert not psi.any()
    assert info["estimates"] == 0
    # standing still: the chord is shorter than courseMinTravelM
    s = _gps(90.0, speed=0.0)
    psi, valid, _ = imu.walking_yaw(s, t, h, {})
    assert not valid.any()
    # poor fixes (hAcc 30 m): nothing usable
    s = _gps(90.0, h_acc=30.0)
    assert not imu.walking_yaw(s, t, h, {})[1].any()


def test_walking_yaw_waits_for_enough_observations_and_holds() -> None:
    psi, valid, _ = _psi(-10.0, n_s=120.0)
    first = int(np.argmax(valid))
    assert 8.0 <= first * 0.1 <= 20.0  # needs courseWindowS + minObs observations
    assert not valid[:first].any()
    # the GPS stops at 60 s: the estimate is held for holdS, then gone
    t = np.arange(0.0, 300.0, 0.1)
    s = _gps(90.0, 60.0)
    psi, valid, _ = imu.walking_yaw(s, t, np.full(len(t), 80.0), {"holdS": 30.0})
    assert valid[int(50 / 0.1)]
    assert valid[int(85 / 0.1)]
    assert psi[int(85 / 0.1)] == pytest.approx(10.0, abs=0.5)
    assert not valid[int(120 / 0.1)]
    assert psi[int(120 / 0.1)] == 0.0


def test_walking_yaw_ignores_windows_where_the_heading_turns() -> None:
    t = np.arange(0.0, 120.0, 0.1)
    h = 90.0 + 4.0 * t  # turning right at 4 deg/s: 32 deg over the 8 s course window
    s = _gps(90.0, 120.0)
    assert not imu.walking_yaw(s, t, h, {})[1].any()


def test_walking_yaw_median_rejects_outliers() -> None:
    t = np.arange(0.0, 120.0, 0.1)
    s = _gps(90.0, 120.0)
    h = np.full(len(t), 80.0)
    h[(t > 60) & (t < 64)] = 20.0  # a magnetic glitch
    psi, valid, _ = imu.walking_yaw(s, t, h, {})
    assert valid[-1]
    assert psi[-1] == pytest.approx(10.0, abs=0.5)
    assert np.all(np.abs(psi[valid] - 10.0) < 3.0)


# ---- the course correction on a 1 Hz GPS ---------------------------------------------------------------------------


def test_gps_course_offset_runs_on_a_one_hz_phone_gps() -> None:
    # it needed 36 fixes in the 8 s window (an 18 Hz GoPro's quarter): a 1 Hz phone never updated; now 4 are enough
    t = np.arange(0.0, 120.0, 0.1)
    heading = np.full(len(t), 0.0)  # the gyro heading starts at 0 ("the initial direction")
    heading[t > 60] = 30.0  # drifted 30 deg since
    s = _gps(90.0, 120.0)
    off, info = imu.gps_course_offset(s, t, heading, {"courseInitN": 5})
    assert info["updates"] > 20
    assert np.isfinite(off).all()


def test_min_course_fixes_is_unchanged_at_gopro_rate() -> None:
    assert imu._min_course_fixes(np.arange(0.0, 10.0, 1 / 18.0), 8.0) == 36.0
    assert imu._min_course_fixes(np.arange(0.0, 10.0, 1.0), 8.0) == 4.0
    assert imu._min_course_fixes(np.array([0.0]), 8.0) == 36.0


# ---- series helpers ------------------------------------------------------------------------------------------------


def test_is_mobile_is_the_host_marker() -> None:
    from engine.egosignals import series

    assert series.is_mobile({"imu": {"host": True, "camera": "host"}})
    assert not series.is_mobile({"imu": {"host": False}})
    assert not series.is_mobile({"gyro": 1})  # GoPro GPMF
    assert not series.is_mobile(None)


def test_heading_device_follows_the_source_and_auto_heading() -> None:
    from engine.egosignals import series

    assert series.heading_device("device", {}, {})
    assert series.heading_device("auto", {}, {"autoHeading": "device"})
    assert not series.heading_device("auto", {}, {"autoHeading": "imu"})
    assert not series.heading_device("auto", {}, {})
    assert not series.heading_device("imu", {}, {"autoHeading": "device"})
    assert not series.heading_device("gyro", {}, {"autoHeading": "device"})
    assert not series.heading_device("flow", {}, {"autoHeading": "device"})
