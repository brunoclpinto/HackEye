"""engine.egosignals.android + mobile: synthetic Android telemetry per display rotation, clocks, gyro types, depth
(v26.5.5 W3). Everything here is synthetic: no real Android recording exists yet."""

from __future__ import annotations

import json
import struct
from typing import TYPE_CHECKING, Any

import numpy as np
import numpy.typing as npt
import pytest

from engine.egosignals import android, imu, iphone, lidar, mobile

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

G = 9.80665
# camera up / right in device axes (x right, y up, z out of the screen in the NATURAL orientation), by display rotation
UP_RIGHT = {
    0: ((0, 1, 0), (1, 0, 0)),  # portrait
    90: ((1, 0, 0), (0, -1, 0)),  # landscapeLeft: the device turned counter-clockwise
    180: ((0, -1, 0), (-1, 0, 0)),  # portraitUpsideDown
    270: ((-1, 0, 0), (0, 1, 0)),  # landscapeRight: the device turned clockwise
}
ROTS = list(UP_RIGHT)
T0 = 5000.0  # host time of video frame 0
CAM_OFF = 1000.5  # camera clock = host clock - CAM_OFF when the source is "unknown"


def _header(rot: int | None = 0, **extra: Any) -> dict[str, Any]:
    vid: dict[str, Any] = {"w": 1920, "h": 1080, "fps": 30, "firstFrameHostT": T0}
    if rot is not None:
        vid["displayRotation"] = rot
    h = {
        "type": "header",
        "spec": "hackeye-recording/2",
        "platform": "android",
        "name": "Chest-center-android-0001",
        "camera": {"timestampSource": "realtime"},
        "video": vid,
    }
    h.update(extra)
    return h


def _quat(r: npt.NDArray[Any]) -> list[float]:
    """Rotation matrix -> quaternion x y z w (Shepperd)."""
    tr = np.trace(r)
    if tr > 0:
        s = 2.0 * np.sqrt(tr + 1.0)
        q = [(r[2, 1] - r[1, 2]) / s, (r[0, 2] - r[2, 0]) / s, (r[1, 0] - r[0, 1]) / s, 0.25 * s]
    else:
        i = int(np.argmax(np.diag(r)))
        j, k = (i + 1) % 3, (i + 2) % 3
        s = 2.0 * np.sqrt(1.0 + r[i, i] - r[j, j] - r[k, k])
        q = [0.0] * 4
        q[i] = 0.25 * s
        q[j] = (r[j, i] + r[i, j]) / s
        q[k] = (r[k, i] + r[i, k]) / s
        q[3] = (r[k, j] - r[j, k]) / s
    return [float(v) for v in q]


def _device_to_enu(rot: int, heading_deg: float, pitch_deg: float = 0.0) -> npt.NDArray[Any]:
    """ROTATION_VECTOR matrix (device -> ENU) of a camera looking along compass heading ``heading_deg`` (clockwise from
    north) and ``pitch_deg`` up, held with display rotation ``rot``."""
    up_d, right_d = (np.array(v, dtype=float) for v in UP_RIGHT[rot])
    back_d = np.array([0.0, 0.0, 1.0])
    hr, pr = np.radians(heading_deg), np.radians(pitch_deg)
    fwd = np.array([np.sin(hr) * np.cos(pr), np.cos(hr) * np.cos(pr), np.sin(pr)])
    right = np.array([np.cos(hr), -np.sin(hr), 0.0])
    up = np.cross(right, fwd)
    return np.stack([up_d[j] * up + right_d[j] * right + (-fwd) * back_d[j] for j in range(3)], axis=1)


def _turn_lines(
    rot: int, seconds: float = 12.0, hz: float = 100.0, pitch_deg: float = 0.0, h0: float = 270.0, rv_hz: float = 50.0
) -> list[dict[str, Any]]:
    """A level camera that turns right at 10 deg/s after 3 s. Android convention: accel / gravity read +g UP at rest."""
    up, right = (np.array(v, dtype=float) for v in UP_RIGHT[rot])
    back = np.array([0.0, 0.0, 1.0])
    pt = np.radians(pitch_deg)
    u_cam = np.array([np.cos(pt), 0.0, -np.sin(pt)])
    u_dev = u_cam[0] * up + u_cam[1] * right + u_cam[2] * back
    out: list[dict[str, Any]] = []
    for k, t in enumerate(np.arange(0.0, seconds, 1.0 / hz)):
        rate = np.radians(10.0) if t > 3.0 else 0.0
        bob = 0.3 * np.sin(2 * np.pi * 1.8 * t)
        out.append({"type": "accl", "t": T0 + t, "v": ((G + bob) * u_dev).tolist()})
        out.append({"type": "gyro", "t": T0 + t, "v": (-rate * u_dev).tolist(), "sensor": "gyroscope"})
        out.append({"type": "grav", "t": T0 + t, "v": (G * u_dev).tolist()})
        if k % int(hz / rv_hz) == 0:
            hd = h0 + 10.0 * max(t - 3.0, 0.0)
            out.append(
                {
                    "type": "rotvec",
                    "t": T0 + t,
                    "q": _quat(_device_to_enu(rot, float(hd), pitch_deg)),
                    "sensor": "rotationVector",
                }
            )
        if k % 3 == 0:
            out.append(
                {"type": "frame", "i": k // 3, "t": T0 + t, "exposureS": 0.004, "iso": 64, "K": [1500, 1500, 960, 540]}
            )
    return out


def _write(path: Path, lines: list[dict[str, Any]], tail: str = "") -> str:
    path.write_text("".join(json.dumps(x) + "\n" for x in lines) + tail)
    return str(path)


@pytest.mark.parametrize("rot", ROTS)
def test_right_turn_round_trip_per_display_rotation(tmp_path: Path, rot: int) -> None:
    lines = [_header(rot), *_turn_lines(rot), {"type": "end", "t": T0 + 12, "frames": 400}]
    s = android.extract(_write(tmp_path / "a.jsonl", lines))
    assert s is not None and s["source"] == "android"
    gt, rate = imu.yaw_rate(s)
    assert gt[0] == pytest.approx(0.0, abs=0.02)
    assert np.median(rate[gt > 5.0]) == pytest.approx(np.radians(10.0), rel=1e-6)
    assert np.all(np.abs(rate[gt < 2.5]) < 1e-9)
    h, info = imu.heading_series(s, np.array([1.0, 11.0]), cfg={"timeOffsetS": 0.0})
    assert h[1] - h[0] == pytest.approx(80.0, abs=2.0)
    assert info["biasSource"] == "device"
    _t, pitch, roll = imu.gravity_angles(s)
    assert np.all(np.abs(pitch) < 0.5) and np.all(np.abs(roll) < 0.5)
    assert np.median(s["accl"][:, 0]) == pytest.approx(G, abs=0.05)  # +g on the up channel at rest, no sign flip
    assert np.allclose(np.linalg.norm(s["grav"], axis=1), 1.0, atol=1e-6)
    assert np.median(s["grav"][:, 0]) == pytest.approx(1.0)
    gu = imu.gravity_unit(s, 0.5)
    ang = np.degrees(np.arccos(np.clip((gu * s["grav"]).sum(axis=1), -1, 1)))
    assert np.median(ang) < 1.0


@pytest.mark.parametrize("rot", ROTS)
def test_attitude_heading_matches_the_compass_turn(tmp_path: Path, rot: int) -> None:
    s = android.extract(_write(tmp_path / "a.jsonl", [_header(rot), *_turn_lines(rot, h0=270.0)]))
    assert s is not None and "q" in s and len(s["q"]) == len(s["heading_t"])
    ok = s["heading"] >= 0
    assert ok.all()
    assert s["heading"][0] == pytest.approx(270.0, abs=0.01)  # west, clockwise from north
    assert s["heading"][-1] == pytest.approx((270.0 + 10.0 * 8.99) % 360.0, abs=0.5)
    rel, ab, info = imu.device_heading_series(s, np.array([1.0, 11.0]))  # type: ignore[misc]
    assert info["source"] == "q"
    assert rel[1] - rel[0] == pytest.approx(80.0, abs=1.0) and ab[0] % 360.0 == pytest.approx(270.0, abs=0.1)


@pytest.mark.parametrize("rot", ROTS)
def test_pitch_sign_looking_up_is_positive(tmp_path: Path, rot: int) -> None:
    s = android.extract(_write(tmp_path / "a.jsonl", [_header(rot), *_turn_lines(rot, pitch_deg=10.0)]))
    assert s is not None
    _t, pitch, _roll = imu.gravity_angles(s)
    assert np.median(pitch) == pytest.approx(10.0, abs=0.1)


def test_orientation_key_and_display_rotation_precedence() -> None:
    assert android.orientation_of({"video": {"displayRotation": 90}}) == "landscapeLeft"
    assert android.orientation_of({"video": {"displayRotation": 270, "orientation": "portrait"}}) == "landscapeRight"
    assert android.orientation_of({"video": {"orientation": "portraitUpsideDown"}}) == "portraitUpsideDown"
    assert android.orientation_of({"video": {"displayRotation": 45}}) == "portrait"
    assert android.orientation_of({}) == "portrait"
    assert android.orientation_of({"video": {"displayRotation": 450}}) == "landscapeLeft"


def test_orientation_name_without_display_rotation_is_the_same_as_rotation(tmp_path: Path) -> None:
    a = android.extract(_write(tmp_path / "a.jsonl", [_header(90), *_turn_lines(90)]))
    hd = _header(None)
    hd["video"]["orientation"] = "landscapeLeft"
    b = android.extract(_write(tmp_path / "b.jsonl", [hd, *_turn_lines(90)]))
    assert (
        a is not None
        and b is not None
        and np.array_equal(a["gyro"], b["gyro"])
        and np.array_equal(a["accl"], b["accl"])
    )


def test_android_axis_map_is_the_iphone_one_in_device_axes() -> None:
    v = np.array([[1.0, 2.0, 3.0]])
    assert android.map_axes(v, "portrait").tolist() == [[2.0, 1.0, 3.0]]
    assert android.map_axes(v, "landscapeLeft").tolist() == [[1.0, -2.0, 3.0]]
    assert android.map_axes(v, "portraitUpsideDown").tolist() == [[-2.0, -1.0, 3.0]]
    assert android.map_axes(v, "landscapeRight").tolist() == [[-1.0, 2.0, 3.0]]


def test_extract_keys_gps_frames_and_lens(tmp_path: Path) -> None:
    hd = _header(
        0,
        camera={
            "timestampSource": "realtime",
            "lensCalibration": {"distortion": {"coeffs": [0.1, -0.02, 0, 0, 0], "corrected": False}},
        },
    )
    gps = [
        {
            "type": "gps",
            "t": T0 + 1 + k,
            "utc": f"2026-12-06T10:00:0{k}.000Z",
            "lat": 38.7 + k * 1e-5,
            "lon": -9.1,
            "alt": 30.0,
            "hAcc": 4.0,
            "vAcc": 3.0,
            "speed": 1.3 if k else -1.0,
            "speedAcc": 0.4,
            "course": 90.0,
            "courseAcc": 10.0,
        }
        for k in range(5)
    ]
    s = android.extract(_write(tmp_path / "a.jsonl", [hd, *_turn_lines(0, 4.0), *gps]))
    assert s is not None
    for key in (
        "gyro",
        "gyro_t",
        "accl",
        "accl_t",
        "gps",
        "gps_t",
        "gps_fix",
        "gps_dop",
        "gps_utc",
        "shut",
        "shut_t",
        "isog",
        "isog_t",
        "grav",
        "grav_t",
        "heading",
        "heading_t",
        "q",
        "frame_t",
        "frame_K",
        "lens",
        "imu",
        "source",
    ):
        assert key in s, key
    assert s["gps"].shape == (5, 5) and np.isnan(s["gps"][0, 3]) and s["gps"][1, 3] == pytest.approx(1.3)
    assert s["gps_t"][0] == pytest.approx(1.0) and np.all(s["gps_fix"] == 3) and np.allclose(s["gps_dop"], 0.8)
    assert s["imu"] == {"host": True, "camera": "host"} and s["frame_t"][0] == pytest.approx(0.0)
    assert s["lens"]["fx"] == 1500.0 and s["lens"]["projection"] == "rectilinear"
    assert s["lens"]["hfovDeg"] == pytest.approx(np.degrees(2 * np.arctan(1920 / 3000)))
    assert s["lens"]["distortion"] == {"model": "brownConrady5", "coeffs": [0.1, -0.02, 0, 0, 0], "corrected": False}
    assert s["clock"] == {"cameraSource": "realtime", "offsetS": 0.0, "syncPairs": 0, "synced": True}
    assert set(s) >= set(iphone.extract(_phone_file(tmp_path)) or {}) - {"lens_extra"}  # same keys as the iPhone dict


def _phone_file(tmp_path: Path) -> str:
    hdr: dict[str, Any] = {
        "type": "header",
        "spec": "hackeye-iphone-recording/1",
        "video": {"w": 1920, "h": 1080, "orientation": "portrait", "firstFrameHostT": 100.0},
    }
    lines: list[dict[str, Any]] = [hdr]
    for k in range(50):
        t = 100.0 + k * 0.1
        lines.append(
            {
                "type": "imu",
                "t": t,
                "acc": [0, 0, 0],
                "grav": [0, -1, 0],
                "gyro": [0, 0, 0],
                "q": [0, 0, 0, 1],
                "headingDeg": 10.0,
            }
        )
    lines.append({"type": "frame", "i": 0, "t": 100.0, "exposureS": 0.004, "iso": 64, "K": [1500, 1500, 960, 540]})
    lines.append(
        {
            "type": "gps",
            "t": 100.5,
            "utc": "2026-12-06T10:00:00.000Z",
            "lat": 1.0,
            "lon": 2.0,
            "alt": 3.0,
            "hAcc": 4.0,
            "vAcc": 3.0,
            "speed": 1.0,
            "speedAcc": 0.4,
            "course": 1.0,
            "courseAcc": 1.0,
        }
    )
    return _write(tmp_path / "phone.jsonl", lines)


# -------------------------------------------------------------------------------------------------------- clocks


def test_unknown_camera_clock_is_shifted_by_the_sync_pairs(tmp_path: Path) -> None:
    hd = _header(0, camera={"timestampSource": "unknown"})
    hd["video"]["firstFrameHostT"] = T0 - CAM_OFF  # written in the camera clock
    lines = [hd]
    for ln in _turn_lines(0, 6.0):
        if ln["type"] == "frame":
            ln["t"] = ln["t"] - CAM_OFF
        lines.append(ln)
    lines += [
        {"type": "sync", "t": T0, "cam": T0 - CAM_OFF},
        {"type": "sync", "t": T0 + 5, "cam": T0 + 5 - CAM_OFF + 0.001},
        {"type": "sync", "t": T0 + 10, "cam": T0 + 10 - CAM_OFF},
    ]
    s = android.extract(_write(tmp_path / "a.jsonl", lines))
    assert s is not None
    assert s["clock"] == {"cameraSource": "unknown", "offsetS": pytest.approx(CAM_OFF), "syncPairs": 3, "synced": True}
    assert s["frame_t"][0] == pytest.approx(0.0, abs=1e-9)  # the camera clock minus its own t0
    assert s["accl_t"][0] == pytest.approx(0.0, abs=1e-6)  # host IMU sample at the same instant = video time 0
    assert s["gyro_t"][0] == pytest.approx(0.0, abs=1e-6)


def test_unknown_camera_clock_without_sync_is_flagged_not_failed(tmp_path: Path) -> None:
    hd = _header(0, camera={"timestampSource": "unknown"})
    s = android.extract(_write(tmp_path / "a.jsonl", [hd, *_turn_lines(0, 2.0)]))
    assert s is not None and s["clock"]["synced"] is False and s["clock"]["offsetS"] == 0.0
    hd2 = _header(0, camera={}, clocks={"videoPts": "camera"})
    assert android.clock_offset(hd2, {"t": np.zeros(0), "cam": np.zeros(0)})["cameraSource"] == "unknown"
    assert android.clock_offset(_header(0, camera={}), {"t": np.zeros(0), "cam": np.zeros(0)})["synced"] is True


def test_frame_zero_falls_back_to_first_frame_line_then_start(tmp_path: Path) -> None:
    hd = _header(0)
    del hd["video"]["firstFrameHostT"]
    s = android.extract(_write(tmp_path / "a.jsonl", [hd, *_turn_lines(0, 2.0)]))
    assert s is not None and s["frame_t"][0] == pytest.approx(0.0) and s["accl_t"][0] == pytest.approx(0.0, abs=1e-6)
    lines = [ln for ln in _turn_lines(0, 2.0) if ln["type"] != "frame"]
    hd["start"] = {"hostT": T0 + 0.5}
    s = android.extract(_write(tmp_path / "b.jsonl", [hd, *lines]))
    assert s is not None and s["accl_t"][0] == pytest.approx(-0.5, abs=1e-6) and "frame_t" not in s


# ------------------------------------------------------------------------------------------ tolerance, sensors


def test_missing_end_unknown_types_and_truncated_last_line(tmp_path: Path) -> None:
    lines = [_header(0), {"type": "mystery", "x": 1}, *_turn_lines(0, 3.0)]
    p = tmp_path / "a.jsonl"
    full = android.extract(_write(p, lines))
    cut = android.extract(_write(p, lines, tail='{"type": "accl", "t": 5000.5, "v": [0, 9.'))
    assert full is not None and cut is not None
    assert android.read_telemetry(str(p))["truncated"] is True
    assert np.array_equal(full["accl"], cut["accl"]) and len(cut["accl_t"]) == len(full["accl_t"])
    _write(p, [*lines, {"type": "end", "t": T0 + 3}])
    assert android.read_telemetry(str(p))["truncated"] is False


def test_no_accelerometer_or_gyro_returns_none(tmp_path: Path) -> None:
    assert android.extract(_write(tmp_path / "a.jsonl", [_header(0)])) is None
    only_acc = [ln for ln in _turn_lines(0, 2.0) if ln["type"] == "accl"]
    assert android.extract(_write(tmp_path / "b.jsonl", [_header(0), *only_acc])) is None


def test_gyro_sensor_types_and_bias_flag(tmp_path: Path) -> None:
    base = _turn_lines(0, 4.0)
    cal = android.extract(_write(tmp_path / "c.jsonl", [_header(0), *base]))
    assert cal is not None and bool(cal["gyro_bias_corrected"])
    bias = [0.01, -0.02, 0.03]
    unc = [
        {**ln, "sensor": "gyroscopeUncalibrated", "v": (np.array(ln["v"]) + bias).tolist(), "bias": bias}
        if ln["type"] == "gyro"
        else ln
        for ln in base
    ]
    s = android.extract(_write(tmp_path / "u.jsonl", [_header(0), *unc]))
    assert s is not None and bool(s["gyro_bias_corrected"]) and np.allclose(s["gyro"], cal["gyro"])
    nob = [{k: v for k, v in ln.items() if k != "bias"} if ln["type"] == "gyro" else ln for ln in unc]
    s = android.extract(_write(tmp_path / "n.jsonl", [_header(0), *nob]))
    assert s is not None and not bool(s["gyro_bias_corrected"])
    assert np.allclose(s["gyro"][:, 0] - cal["gyro"][:, 0], bias[1])  # portrait: c0 = y, the bias stays in
    st = np.arange(0.0, 3.0, 0.1)
    _h, info = imu.heading_series(s, st, st, st < 2.0, {"timeOffsetS": 0.0})
    assert info["biasSource"] == "stationary"  # an uncorrected gyro goes through the Lab's own bias estimate


def test_game_rotation_vector_is_never_an_absolute_heading(tmp_path: Path) -> None:
    lines = [{**ln, "sensor": "gameRotationVector"} if ln["type"] == "rotvec" else ln for ln in _turn_lines(0, 3.0)]
    s = android.extract(_write(tmp_path / "g.jsonl", [_header(0), *lines]))
    assert s is not None and "q" not in s and "heading" not in s and "heading_t" not in s
    assert len(s["game_q"]) == len(s["game_q_t"]) > 10
    assert imu.device_heading_series(s, np.array([0.0, 1.0])) is None
    no_grav = [ln for ln in _turn_lines(0, 3.0) if ln["type"] != "grav"]
    s = android.extract(_write(tmp_path / "ng.jsonl", [_header(0), *no_grav]))
    assert s is not None and "grav" not in s and "q" in s


def test_rotation_vector_enu_to_the_corem_frame() -> None:
    # device lying with its back camera pointing north, level: the CoreMotion-frame heading is 0; east: 90
    for hd in (0.0, 90.0, 180.0, 270.0):
        q = np.array([_quat(_device_to_enu(0, hd))])
        assert imu.attitude_heading(android.enu_to_nwu(q))[0] % 360.0 == pytest.approx(hd, abs=1e-6)
    ident = android.quat_mul(np.array([[0, 0, 0, 1.0]]), np.array([[0.1, 0.2, 0.3, np.sqrt(1 - 0.14)]]))
    assert np.allclose(ident, [[0.1, 0.2, 0.3, np.sqrt(1 - 0.14)]])


# ------------------------------------------------------------------------------------------------ mobile facade


def test_mobile_dispatch_and_iphone_path_is_the_iphone_reader(tmp_path: Path) -> None:
    assert mobile.platform_of({"platform": "android"}) == "android"
    assert mobile.platform_of({"platform": "ios"}) == "ios"
    assert mobile.platform_of({"spec": "hackeye-iphone-recording/1"}) == "ios"
    assert mobile.platform_of({"spec": "hackeye-recording/2-android"}) == "android"
    assert mobile.platform_of({"platform": "symbian"}) == "ios" and mobile.platform_of(None) == "ios"
    ph = _phone_file(tmp_path)
    a, b = mobile.extract(ph), iphone.extract(ph)
    assert a is not None and b is not None and a.keys() == b.keys()
    for k in a:
        va, vb = a[k], b[k]
        assert np.array_equal(va, vb, equal_nan=True) if isinstance(va, np.ndarray) else va == vb, k
    s = mobile.extract(_write(tmp_path / "a.jsonl", [_header(0), *_turn_lines(0, 2.0)]))
    assert s is not None and s["source"] == "android"


def test_mobile_helpers(tmp_path: Path) -> None:
    p = _write(tmp_path / "a.jsonl", [_header(0), *_turn_lines(0, 1.0)])
    assert mobile.read_header(p)["platform"] == "android" and mobile.first_frame_t(p) == T0
    assert (
        mobile.first_frame_t(str(tmp_path / "none.jsonl")) == 0.0
        and mobile.read_header(str(tmp_path / "none.jsonl")) == {}
    )
    assert mobile.depth_sensor({"depth": {"sensor": "tof"}}) == "tof"
    assert mobile.depth_sensor({"lidar": {"enabled": True}}) == "lidar"
    assert mobile.depth_sensor({}) == ""


# ------------------------------------------------------------------------------------------------------- depth


def _depth_file(path: Path, raw: Sequence[npt.NDArray[Any]], t0: float, sensor: str = "tof") -> None:
    hdr = json.dumps({"spec": "hackeye-depth/2", "sensor": sensor, "depthW": 8, "depthH": 6, "units": "m"}).encode()
    b = bytearray(b"HELIDAR1" + struct.pack("<I", len(hdr)) + hdr)
    for k, r in enumerate(raw):
        d, c = android.depth16_to_metres(r)
        dd = np.where(np.isnan(d), 0.0, d).astype("<f2")
        t = t0 + k / 10.0
        b += b"DFRM" + struct.pack("<ddHHffffB3x", t, t + 0.001, 8, 6, 9.0, 9.5, 4.0, 3.0, 1)
        b += dd.tobytes() + c.tobytes()
    path.write_bytes(bytes(b))


def test_depth16_decode_and_confidence_codes() -> None:
    mm = np.array([0, 500, 1500, 8191], dtype=np.uint16)
    for code, expect in ((0, 2), (1, 0), (2, 0), (3, 0), (4, 1), (5, 1), (6, 1), (7, 2)):
        d, c = android.depth16_to_metres((mm | np.uint16(code << 13)).astype(np.uint16))
        assert (
            np.isnan(d[0])
            and d[1] == pytest.approx(0.5)
            and d[2] == pytest.approx(1.5)
            and d[3] == pytest.approx(8.191)
        )
        assert d.dtype == np.float32 and c.dtype == np.uint8 and np.all(c == expect), code
    assert android.arcore_confidence(np.array([0, 84, 85, 169, 170, 255], dtype=np.uint8)).tolist() == [
        0,
        0,
        1,
        1,
        2,
        2,
    ]


def test_depth_round_trip_through_the_lidar_reader_and_camera_clock(tmp_path: Path) -> None:
    rng = np.random.default_rng(1)
    raw = []
    for k in range(4):
        mm = rng.integers(300, 4000, size=(6, 8)).astype(np.uint16)
        mm[0, 0] = 0
        raw.append((mm | np.uint16((k + 4) << 13)).astype(np.uint16))
    hd = _header(0, camera={"timestampSource": "unknown"})
    hd["video"]["firstFrameHostT"] = 700.0  # camera clock; the depth records use it too
    tele = _write(tmp_path / "a.jsonl", [hd])
    _depth_file(tmp_path / "a.depth.bin", raw, 700.0)
    r = mobile.open_depth(tmp_path / "a.depth.bin", tele)
    assert len(r) == 4 and r.header["sensor"] == "tof" and r.header["spec"] == "hackeye-depth/2"
    assert r.video_t[0] == pytest.approx(0.001) and r.video_t[3] == pytest.approx(0.301)
    assert r.at_video_t(0.2) == 2
    depth, conf, fx, fy, cx, cy = r.read(2)
    want, wconf = android.depth16_to_metres(raw[2])
    assert np.array_equal(np.isnan(depth), np.isnan(want)) and np.isnan(depth[0, 0])
    assert np.allclose(depth[~np.isnan(depth)], want[~np.isnan(want)], atol=2e-3)  # float16 rounding
    assert conf is not None and np.array_equal(conf, wconf)
    assert (fx, fy, cx, cy) == (9.0, 9.5, 4.0, 3.0)


def test_depth_truncated_record_is_dropped_and_v1_header_has_no_sensor(tmp_path: Path) -> None:
    raw = [np.full((6, 8), 1000, dtype=np.uint16) for _ in range(3)]
    p = tmp_path / "a.depth.bin"
    _depth_file(p, raw, 10.0)
    p.write_bytes(p.read_bytes()[:-5])
    assert len(lidar.open(p)) == 2
    assert mobile.depth_sensor({"lidar": {"enabled": True, "file": "x.lidar.bin"}}) == "lidar"
