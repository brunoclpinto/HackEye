"""v26.5.5 (W3): Android recording folders: source detection, ``.depth.bin``, the sensors dispatch and cache."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pytest

from lab import recordings

G = 9.80665


def _video(path: Path, size: tuple[int, int] = (64, 48), frames: int = 6) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    w = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), 10.0, size)
    for _ in range(frames):
        w.write(np.zeros((size[1], size[0], 3), np.uint8))
    w.release()


def _make(
    folder: Path, name: str, depth: str | None = "depth", header: dict[str, Any] | None = None, **over: Any
) -> Path:
    """``depth`` = the file kind written ("depth" -> ``.depth.bin``, "lidar" -> ``.lidar.bin``); ``over`` overrides header keys."""
    _video(folder / f"{name}.avi")
    hdr: dict[str, Any] = {
        "type": "header",
        "spec": "hackeye-recording/2",
        "platform": "android",
        "name": name,
        "device": {"model": "SM-S918B", "marketing": "Galaxy S23 Ultra"},
        "start": {"hostT": 1.0, "utc": "2026-12-06T11:54:01.559Z"},
        "mount": {"location": "chest", "side": "center", "userHeightM": 1.78},
        "camera": {"timestampSource": "realtime", "fieldOfViewDeg": 75.0},
        "video": {"w": 64, "h": 48, "fps": 30, "displayRotation": 90, "firstFrameHostT": 1.0},
        "depth": {"enabled": True, "sensor": "tof", "file": f"{name}.depth.bin"},
    }
    hdr.update(over)
    hdr.update(header or {})
    lines = [json.dumps(hdr)]
    for k in range(20):
        t = 1.0 + k * 0.01
        lines.append(json.dumps({"type": "accl", "t": t, "v": [G, 0, 0]}))
        lines.append(json.dumps({"type": "gyro", "t": t, "v": [0, 0, 0], "sensor": "gyroscope"}))
    lines.append(json.dumps({"type": "frame", "i": 0, "t": 1.0, "K": [60.0, 60.0, 32.0, 24.0]}))
    tele = folder / f"{name}.telemetry.jsonl"
    tele.write_text("\n".join(lines) + "\n")
    if depth:
        (folder / f"{name}.{depth}.bin").write_bytes(b"x")
    return tele


@pytest.fixture
def media(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    m = tmp_path / "media"
    m.mkdir()
    monkeypatch.setattr(recordings, "MEDIA_DIR", m)
    monkeypatch.setattr(recordings, "LAB_DIR", tmp_path / "lab")
    return m


def _rec(rid: str) -> dict[str, Any]:
    r = recordings.get_recording(rid)
    assert r is not None, rid
    return r


def test_android_folder_is_found_with_the_depth_file(media: Path) -> None:
    _make(media / "Chest-center-android-0001", "Chest-center-android-0001")
    r = _rec("Chest-center-android-0001")
    assert r["source"] == "android" and r["device"] == "Galaxy S23 Ultra"
    assert r["lidar"].endswith("Chest-center-android-0001.depth.bin")
    assert r["telemetry"].endswith(".telemetry.jsonl")
    assert r["nameHints"] == {"cameraLocation": "chest", "cameraSide": "center"}
    d = r["headerDefaults"]
    assert d["projection"] == "rectilinear" and d["cameraSide"] == "center" and d["userHeightM"] == 1.78
    assert d["hfovDeg"] == pytest.approx(np.degrees(2 * np.arctan(64 / 120)), abs=0.1)  # from the frame K


def test_android_container_folder_and_no_depth(media: Path) -> None:
    _make(media / "android" / "Chest-center-android-0002", "Chest-center-android-0002", depth=None)
    assert "android" not in {r["id"] for r in recordings.scan_recordings()}
    r = _rec("Chest-center-android-0002")
    assert r["lidar"] is None and r["source"] == "android"


def test_depth_disabled_in_the_header_means_no_depth(media: Path) -> None:
    _make(media / "Chest-center-android-0003", "Chest-center-android-0003", header={"depth": {"enabled": False}})
    assert _rec("Chest-center-android-0003")["lidar"] is None


def test_source_is_the_platform_not_only_the_name(media: Path) -> None:
    _make(media / "Hand-left-0004", "Hand-left-0004", depth=None)  # no platform in the name
    assert _rec("Hand-left-0004")["source"] == "android"
    _make(media / "Hand-left-0005", "Hand-left-0005", depth=None, platform="ios", spec="hackeye-iphone-recording/1")
    assert _rec("Hand-left-0005")["source"] == "iphone"
    _make(
        media / "Hand-left-android-0006",
        "Hand-left-android-0006",
        depth=None,
        platform=None,
        spec="hackeye-recording/2",
    )
    assert _rec("Hand-left-android-0006")["source"] == "android"


def test_v1_iphone_lidar_file_still_wins_for_an_ios_recording(media: Path) -> None:
    folder = media / "Chest-left-iphone-0007"
    _make(
        folder,
        "Chest-left-iphone-0007",
        depth="lidar",
        platform="ios",
        spec="hackeye-iphone-recording/1",
        header={"depth": None, "lidar": {"enabled": True, "file": "x"}},
    )
    r = _rec("Chest-left-iphone-0007")
    assert r["source"] == "iphone" and r["lidar"].endswith(".lidar.bin")


def test_android_sensors_dispatch_and_cache(media: Path) -> None:
    tele = _make(media / "Chest-center-android-0008", "Chest-center-android-0008", depth=None)
    s = recordings.sensors_for("Chest-center-android-0008")
    assert s is not None and s["source"] == "android" and s["imu"] == {"host": True, "camera": "host"}
    assert s["clock"]["synced"] is True and s["lens"]["fx"] == 60.0
    # display rotation 90: c = (x, -y, z), so +g on device x is "up"
    assert np.allclose(s["accl"][:, 0], G) and np.allclose(s["accl"][:, 1], 0.0) and np.allclose(s["accl"][:, 2], 0.0)
    again = recordings.sensors_for("Chest-center-android-0008")
    assert again is not None and again["source"] == "android" and np.array_equal(again["accl"], s["accl"])
    assert tele.exists()
