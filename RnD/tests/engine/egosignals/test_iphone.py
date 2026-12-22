"""engine.egosignals.iphone + lidar: synthetic telemetry per orientation, tolerance, LiDAR round trip (v26.5.0 W1)."""

from __future__ import annotations

import json
import struct
from typing import TYPE_CHECKING, Any

import numpy as np
import pytest

from engine.egosignals import imu, iphone, lidar

if TYPE_CHECKING:
    from pathlib import Path

# Device-frame (x right, y up, z out of the screen, portrait) direction of the camera's up / right, per orientation.
UP_RIGHT = {
    "portrait": ((0, 1, 0), (1, 0, 0)),
    "portraitUpsideDown": ((0, -1, 0), (-1, 0, 0)),
    "landscapeLeft": ((1, 0, 0), (0, -1, 0)),
    "landscapeRight": ((-1, 0, 0), (0, 1, 0)),
}
T0 = 5000.0


def _header(orient: str, **extra: Any) -> dict[str, Any]:
    h = {
        "type": "header",
        "spec": "hackeye-iphone-recording/1",
        "name": "T-center-iphone-0001",
        "video": {"w": 1920, "h": 1080, "fps": 30, "orientation": orient, "firstFrameHostT": T0},
    }
    h.update(extra)
    return h


def _turn_lines(orient: str, seconds: float = 12.0, hz: float = 100.0, pitch_deg: float = 0.0) -> list[dict[str, Any]]:
    """A level camera that turns right at 10 deg/s after 3 s; CoreMotion convention (gravity = down, acc small)."""
    up, right = (np.array(v, dtype=float) for v in UP_RIGHT[orient])
    back = np.array([0.0, 0.0, 1.0])
    pt = np.radians(pitch_deg)
    # world up in camera axes (up, right, back); looking up by pitch_deg tilts it toward back... as u.fwd > 0
    u_cam = np.array([np.cos(pt), 0.0, -np.sin(pt)])  # fwd comp = +sin(pitch) when looking up -> back comp = -sin
    u_dev = u_cam[0] * up + u_cam[1] * right + u_cam[2] * back
    out = []
    for k, t in enumerate(np.arange(0.0, seconds, 1.0 / hz)):
        rate = np.radians(10.0) if t > 3.0 else 0.0
        omega_dev = -rate * u_dev  # clockwise seen from above = negative about up
        bob = 0.3 * np.sin(2 * np.pi * 1.8 * t) / 9.81
        out.append(
            {
                "type": "imu",
                "t": T0 + t,
                "acc": (bob * u_dev).tolist(),
                "grav": (-u_dev).tolist(),
                "gyro": omega_dev.tolist(),
                "q": [0, 0, 0, 1],
                "headingDeg": float((360.0 - 90.0 + 10.0 * max(t - 3.0, 0.0)) % 360.0),
            }
        )
        if k % 3 == 0:
            out.append(
                {
                    "type": "frame",
                    "i": k // 3,
                    "t": T0 + t,
                    "exposureS": 0.004,
                    "iso": 64,
                    "K": [1500.0, 1500.0, 960.0, 540.0],
                }
            )
    return out


def _write(path: Path, lines: list[dict[str, Any]], tail: str = "") -> str:
    path.write_text("".join(json.dumps(x) + "\n" for x in lines) + tail)
    return str(path)


@pytest.mark.parametrize("orient", list(UP_RIGHT))
def test_right_turn_positive_yaw_and_level_pitch(tmp_path: Path, orient: str) -> None:
    lines = [_header(orient), *_turn_lines(orient), {"type": "end", "t": T0 + 12, "frames": 400}]
    s = iphone.extract(_write(tmp_path / "a.jsonl", lines))
    assert s is not None
    gt, rate = imu.yaw_rate(s)
    assert gt[0] == pytest.approx(0.0, abs=0.02)  # video time
    assert np.median(rate[gt > 5.0]) == pytest.approx(np.radians(10.0), rel=1e-6)
    assert np.all(np.abs(rate[gt < 2.5]) < 1e-9)
    h, _info = imu.heading_series(s, np.array([1.0, 11.0]), cfg={"timeOffsetS": 0.0})
    assert h[1] - h[0] == pytest.approx(80.0, abs=2.0)  # 8 s x 10 deg/s turned right
    _t, pitch, roll = imu.gravity_angles(s)
    assert np.all(np.abs(pitch) < 0.5) and np.all(np.abs(roll) < 0.5)
    # +g on the up channel, at rest
    assert np.median(s["accl"][:, 0]) == pytest.approx(9.80665, abs=0.05)
    assert np.allclose(np.linalg.norm(s["grav"], axis=1), 1.0, atol=1e-6)
    gu = imu.gravity_unit(s, 0.5)
    ang = np.degrees(np.arccos(np.clip((gu * s["grav"]).sum(axis=1), -1, 1)))
    assert np.median(ang) < 1.0


@pytest.mark.parametrize("orient", list(UP_RIGHT))
def test_pitch_sign_looking_up_is_positive(tmp_path: Path, orient: str) -> None:
    lines = [_header(orient), *_turn_lines(orient, pitch_deg=10.0)]
    s = iphone.extract(_write(tmp_path / "a.jsonl", lines))
    assert s is not None
    _t, pitch, _roll = imu.gravity_angles(s)
    assert np.median(pitch) == pytest.approx(10.0, abs=0.1)


def test_extract_keys_gps_and_extras(tmp_path: Path) -> None:
    lines = [_header("landscapeLeft"), *_turn_lines("landscapeLeft", 4.0)]
    lines += [
        {
            "type": "gps",
            "t": T0 + 1,
            "utc": "2026-12-05T11:54:01.480Z",
            "lat": 41.0,
            "lon": -8.7,
            "alt": 10,
            "hAcc": 4.0,
            "speed": 1.2,
        },
        {
            "type": "gps",
            "t": T0 + 2,
            "utc": "2026-12-05T11:54:02.480Z",
            "lat": 41.0,
            "lon": -8.7,
            "alt": 10,
            "hAcc": 30.0,
            "speed": -1,
        },
        {
            "type": "gps",
            "t": T0 + 3,
            "utc": "2026-12-05T11:54:03.480Z",
            "lat": 41.0,
            "lon": -8.7,
            "alt": 10,
            "hAcc": 80.0,
            "speed": 1,
        },
        {"type": "gps", "t": T0 + 3.5, "lat": 41.0, "lon": -8.7, "hAcc": -1},
        {"type": "mystery", "t": 1},
    ]
    s = iphone.extract(_write(tmp_path / "a.jsonl", lines))
    assert s is not None
    for k in (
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
    ):
        assert k in s, k
    assert s["gps"].shape == (4, 5)
    assert list(s["gps_fix"]) == [3, 2, 0, 0]
    assert s["gps_dop"][0] == pytest.approx(0.8)
    assert np.isnan(s["gps"][1, 3]) and s["gps"][0, 3] == pytest.approx(1.2)
    assert s["gps_t"][0] == pytest.approx(1.0)
    assert s["gps_utc"][1] - s["gps_utc"][0] == pytest.approx(1.0)
    assert s["source"] == "iphone" and s["imu"] == {"host": True, "camera": "host"}
    assert s["lens"]["projection"] == "rectilinear"
    assert s["lens"]["hfovDeg"] == pytest.approx(np.degrees(2 * np.arctan(1920 / 3000)))
    assert s["frame_K"].shape[1] == 4 and len(s["frame_t"]) == len(s["frame_K"])
    assert s["shut"][0] == pytest.approx(0.004)
    assert "heading" in s and "q" in s and "grav_t" in s


def test_missing_end_unknown_types_and_truncated_last_line(tmp_path: Path) -> None:
    lines = [_header("portrait"), *_turn_lines("portrait", 3.0)]
    p = _write(tmp_path / "a.jsonl", lines, tail='{"type": "imu", "t": 5003.5, "acc": [0.0, 0.')
    tel = iphone.read_telemetry(p)
    assert tel["end"] is None and tel["truncated"] is True
    assert len(tel["imu"]["t"]) == 300
    assert tel["header"]["name"] == "T-center-iphone-0001"
    assert iphone.extract(p) is not None
    p2 = _write(tmp_path / "b.jsonl", [*lines, {"type": "end", "frames": 1}])
    assert iphone.read_telemetry(p2)["truncated"] is False


def test_accl_gyro_fallback_lines(tmp_path: Path) -> None:
    lines: list[dict[str, Any]] = [_header("portrait")]
    for t in np.arange(0.0, 8.0, 0.02):  # accl 50 Hz: CMAccelerometerData g with gravity (portrait: (0, -1, 0))
        lines.append({"type": "accl", "t": T0 + float(t), "v": [0.0, -1.0, 0.0]})
    for t in np.arange(0.0, 8.0, 0.01):
        rate = 0.2 if t > 2 else 0.0
        lines.append({"type": "gyro", "t": T0 + float(t) + 0.003, "v": [0.0, -rate, 0.0]})  # about up (y), right turn
    s = iphone.extract(_write(tmp_path / "a.jsonl", lines))
    assert s is not None
    assert len(s["accl_t"]) == 400 and len(s["gyro_t"]) == 800
    assert "grav" not in s
    gts, yr = imu.yaw_rate(s)
    assert np.median(yr[gts > 3]) == pytest.approx(0.2, abs=1e-6)
    _pt, pitch, _r = imu.gravity_angles(s)
    assert np.all(np.abs(pitch) < 0.1)


def test_no_imu_returns_none(tmp_path: Path) -> None:
    assert iphone.extract(_write(tmp_path / "a.jsonl", [_header("portrait")])) is None


def test_lens_falls_back_to_lens_calibration() -> None:
    hd = _header(
        "portrait",
        camera={
            "lensCalibration": {
                "intrinsicMatrix": [[3000, 0, 1900], [0, 3000, 1000], [0, 0, 1]],
                "intrinsicMatrixReferenceDimensions": {"w": 3840, "h": 2160},
            }
        },
    )
    lens = iphone.lens_from(hd, np.zeros((0, 4)))
    assert lens is not None and lens["fx"] == pytest.approx(1500.0)


# ---------------------------------------------------------------------------------------------------------- lidar


def _lidar_file(path: Path, n: int = 4, w: int = 8, h: int = 6, conf_every: int = 2, cut: int = 0) -> None:
    hdr = json.dumps({"spec": "hackeye-iphone-lidar/1", "depthW": w, "depthH": h}).encode()
    b = bytearray(b"HELIDAR1" + struct.pack("<I", len(hdr)) + hdr)
    for k in range(n):
        hc = 1 if k % conf_every == 0 else 0
        b += b"DFRM" + struct.pack(
            "<ddHHffffB3x",
            100.0 + k / 15.0,
            100.0 + k / 15.0 + 0.002 if k != 1 else float("nan"),
            w,
            h,
            10.0,
            11.0,
            4.0,
            3.0,
            hc,
        )
        d = np.full((h, w), 1.0 + k, dtype="<f2")
        d[0, 0] = 0.0
        d[0, 1] = np.nan
        b += d.tobytes()
        if hc:
            b += (np.arange(w * h, dtype=np.uint8) % 3).tobytes()
    if cut:
        b = b[:-cut]
    path.write_bytes(bytes(b))


def test_lidar_round_trip(tmp_path: Path) -> None:
    p = tmp_path / "a.lidar.bin"
    _lidar_file(p)
    r = lidar.open(p, first_frame_host_t=99.5)
    assert len(r) == 4 and r.header["depthW"] == 8
    depth, conf, fx, fy, cx, cy = r.read(2)
    assert depth.shape == (6, 8) and depth.dtype == np.float32
    assert np.isnan(depth[0, 0]) and np.isnan(depth[0, 1]) and depth[3, 3] == 3.0
    assert conf is not None and conf.shape == (6, 8) and conf[0, 2] == 2
    assert (fx, fy, cx, cy) == (10.0, 11.0, 4.0, 3.0)
    assert r.read(1)[1] is None and r.read(-1)[0][2, 2] == 4.0
    with pytest.raises(IndexError):
        r.read(4)
    # video time: record 1 has videoT NaN -> uses t
    vt = r.video_t
    assert vt[0] == pytest.approx(0.5 + 0.002)
    assert vt[1] == pytest.approx(0.5 + 1 / 15)
    assert r.at_video_t(0.5 + 2 / 15 + 0.03) == 2
    assert r.at_video_t(0.5 + 3 / 15 + 0.2) is None
    assert r.at_video_t(-1.0) is None


@pytest.mark.parametrize("cut", [1, 40, 50])
def test_lidar_truncated_last_record_dropped(tmp_path: Path, cut: int) -> None:
    p = tmp_path / "a.lidar.bin"
    _lidar_file(p, n=4, conf_every=2, cut=cut)
    r = lidar.open(p)
    assert len(r) == 3
    assert r.read(2)[0][3, 3] == 3.0


def test_lidar_cut_in_record_header_and_bad_magic(tmp_path: Path) -> None:
    p = tmp_path / "a.lidar.bin"
    _lidar_file(p, n=2, conf_every=1)
    raw = p.read_bytes()
    p.write_bytes(raw + b"DFRM\x00\x00")
    assert len(lidar.open(p)) == 2
    p.write_bytes(raw + b"XXXX" + b"\x00" * 100)
    assert len(lidar.open(p)) == 2
    p.write_bytes(b"NOTLIDAR" + raw[8:])
    with pytest.raises(ValueError):
        lidar.open(p)
    p.write_bytes(raw[:20])
    with pytest.raises(ValueError):
        lidar.open(p)


def test_bias_corrected_gyro_skips_bias_removal(tmp_path: Path) -> None:
    lines = [_header("portrait"), *_turn_lines("portrait", 20.0)]
    s = iphone.extract(_write(tmp_path / "a.jsonl", lines))
    assert s is not None and bool(s["gyro_bias_corrected"])
    st = np.arange(0.0, 20.0, 0.1)
    h, info = imu.heading_series(s, st, st, st < 2.0, {"timeOffsetS": 0.0})
    assert info["biasSource"] == "device" and info["biasDegPerS"] == 0.0
    assert h[-1] - h[0] == pytest.approx(10.0 * 17.0, abs=1.0)
    assert bool(imu.crop(s, 0.0, 10.0)["gyro_bias_corrected"])
    del s["gyro_bias_corrected"]
    assert imu.heading_series(s, st, st, st < 2.0, {})[1]["biasSource"] == "stationary"
