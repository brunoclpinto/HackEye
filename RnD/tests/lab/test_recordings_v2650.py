"""v26.5.0 (W2): folder recordings of the HackEye app, settings defaults from the header, the sensors dispatch + cache, rule 1."""

from __future__ import annotations

import json
import math
import sys
import types
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pytest

import profiles
from lab import recordings
from lab.stages import collision as stage_collision

FX = 2801.0  # frame K of the real recording (3840 wide): hfov 68.9 deg


def _video(path: Path, size: tuple[int, int] = (64, 48), frames: int = 6) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    w = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), 10.0, size)
    for _ in range(frames):
        w.write(np.zeros((size[1], size[0], 3), np.uint8))
    w.release()


def _header(name: str, w: int, h: int, **over: Any) -> dict[str, Any]:
    hdr = {
        "type": "header",
        "spec": "hackeye-iphone-recording/1",
        "name": name,
        "device": {"model": "iPhone13,4", "marketing": "iPhone 12 Pro Max"},
        "start": {"hostT": 1.0, "utc": "2026-12-05T11:54:01.559Z"},
        "mount": {"location": "chest", "side": "left", "userHeightM": 1.78, "notes": ""},
        "camera": {"deviceType": "builtInLiDARDepthCamera", "fieldOfViewDeg": 68.6},
        "video": {"w": w, "h": h, "fps": 30, "orientation": "landscapeLeft", "firstFrameHostT": 1.03},
        "lidar": {"enabled": True, "file": f"{name}.lidar.bin"},
    }
    hdr.update(over)
    return hdr


def _make(folder: Path, name: str, size: tuple[int, int] = (64, 48), lidar: bool = True, k: bool = True, lidar_enabled: bool = True, **over: Any) -> Path:
    _video(folder / f"{name}.avi", size)
    hdr = _header(name, *size, **over)
    hdr["lidar"]["enabled"] = lidar_enabled
    lines = [json.dumps(hdr)]
    lines += [json.dumps({"type": "imu", "t": 1.0, "acc": [0, 0, 0], "grav": [0, -1, 0], "gyro": [0, 0, 0]})]
    fr = {"type": "frame", "i": 0, "t": 1.03}
    if k:
        fr["K"] = [FX * size[0] / 3840, FX * size[0] / 3840, size[0] / 2, size[1] / 2]
    lines.append(json.dumps(fr))
    tele = folder / f"{name}.telemetry.jsonl"
    tele.write_text("\n".join(lines) + "\n")
    if lidar:
        (folder / f"{name}.lidar.bin").write_bytes(b"x")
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


# --------------------------------------------------------------------------
# discovery (rule 4)
# --------------------------------------------------------------------------


def test_folder_recording_is_found_with_the_header_extras(media: Path) -> None:
    _make(media / "Chest-left-iphone-0014", "Chest-left-iphone-0014")
    r = _rec("Chest-left-iphone-0014")
    assert r["source"] == "iphone"
    assert r["device"] == "iPhone 12 Pro Max"
    assert r["lidar"].endswith("Chest-left-iphone-0014.lidar.bin")
    assert r["telemetry"].endswith("Chest-left-iphone-0014.telemetry.jsonl")
    assert r["startUtc"] == "2026-12-05T11:54:01.559Z"
    assert r["orientationNative"] == "landscape"
    assert r["nameHints"] == {"cameraLocation": "chest", "cameraSide": "left"}
    assert len(r["chapters"]) == 1 and r["chapters"][0]["start"] == 0.0
    assert r["segment"] is None


def test_folder_under_iphone_container_and_without_lidar(media: Path) -> None:
    _make(media / "iphone" / "Chest-center-iphone-0002", "Chest-center-iphone-0002", lidar=False)
    assert "iphone" not in {r["id"] for r in recordings.scan_recordings()}
    r = _rec("Chest-center-iphone-0002")
    assert r["lidar"] is None and r["source"] == "iphone"


def test_lidar_disabled_in_the_header_means_no_lidar_even_with_a_file(media: Path) -> None:
    _make(media / "Chest-left-iphone-0003", "Chest-left-iphone-0003", lidar=True, lidar_enabled=False)
    assert _rec("Chest-left-iphone-0003")["lidar"] is None


def test_meta_glasses_and_plain_folders(media: Path) -> None:
    _make(media / "Head-center-meta-0001", "Head-center-meta-0001", lidar=False, k=False,
          camera={"deviceType": "metaGlasses", "position": "glasses"})
    _video(media / "Plain" / "Plain.avi")
    assert _rec("Head-center-meta-0001")["source"] == "meta"
    plain = _rec("Plain")
    assert plain["source"] == "video" and plain["telemetry"] is None and plain["lidar"] is None
    assert not (media / "Plain" / "Plain.telemetry.jsonl").exists()


def test_a_folder_with_two_unrelated_videos_is_skipped(media: Path) -> None:
    _video(media / "Mixed" / "a.avi")
    _video(media / "Mixed" / "b.avi")
    assert recordings.scan_recordings() == []


def test_loose_files_keep_the_old_layout_and_the_gopro_source(media: Path) -> None:
    _video(media / "GOPR0001.avi")
    _video(media / "GP010001.avi")
    _video(media / "clip.avi")
    recs = {r["id"]: r for r in recordings.scan_recordings()}
    assert recs["0001"]["source"] == "gopro" and len(recs["0001"]["chapters"]) == 2
    assert recs["0001"]["name"] == "GoPro 0001"
    assert recs["clip"]["source"] == "video"
    assert recs["0001"]["telemetry"] is None and recs["0001"]["lidar"] is None and recs["0001"]["segment"] is None
    assert recs["0001"]["headerDefaults"] == {}


def test_loose_file_with_a_telemetry_beside_it(media: Path) -> None:
    _make(media, "Chest-center-iphone-0009", lidar=False)
    r = _rec("Chest-center-iphone-0009")
    assert r["source"] == "iphone" and r["telemetry"].endswith(".telemetry.jsonl")


def test_a_bad_header_is_no_telemetry(media: Path) -> None:
    _video(media / "Bad-center-iphone-0001" / "Bad-center-iphone-0001.avi")
    (media / "Bad-center-iphone-0001" / "Bad-center-iphone-0001.telemetry.jsonl").write_text("not json\n")
    r = _rec("Bad-center-iphone-0001")
    assert r["telemetry"] is None and r["source"] == "video"


def test_parts_are_chained_with_prev_and_next(media: Path) -> None:
    s = "Chest-center-iphone-0010"
    _make(media / s, s, segment={"session": s, "part": 1})
    _make(media / "Chest-center-iphone-0011", "Chest-center-iphone-0011", size=(48, 64),
          segment={"session": s, "part": 2, "previous": s})
    _make(media / "Chest-center-iphone-0012", "Chest-center-iphone-0012",
          segment={"session": s, "part": 3, "previous": "Chest-center-iphone-0011"})
    a, b, c = (_rec(f"Chest-center-iphone-001{i}")["segment"] for i in (0, 1, 2))
    assert (a["part"], a["total"], a["prevId"], a["nextId"], a["partial"]) == (1, 3, None, "Chest-center-iphone-0011", False)
    assert (b["part"], b["prevId"], b["nextId"]) == (2, s, "Chest-center-iphone-0012")
    assert (c["part"], c["prevId"], c["nextId"]) == (3, "Chest-center-iphone-0011", None)
    assert _rec("Chest-center-iphone-0011")["orientationNative"] == "portrait"


def test_a_part_whose_predecessor_is_missing_is_partial(media: Path) -> None:
    _make(media / "X-center-iphone-0021", "X-center-iphone-0021",
          segment={"session": "X-center-iphone-0020", "part": 2, "previous": "X-center-iphone-0020"})
    seg = _rec("X-center-iphone-0021")["segment"]
    assert seg["partial"] is True and seg["prevId"] is None and seg["total"] == 2


# --------------------------------------------------------------------------
# settings defaults from the header (rule 3)
# --------------------------------------------------------------------------


def test_settings_default_from_the_header(media: Path) -> None:
    _make(media / "Chest-left-iphone-0014", "Chest-left-iphone-0014", size=(64, 48))
    s = recordings.get_settings("Chest-left-iphone-0014", "chest")
    expect_hfov = round(math.degrees(2 * math.atan(64 / (2 * FX * 64 / 3840))), 1)
    assert s["hfovDeg"] == expect_hfov == 68.9
    assert (s["cameraLocation"], s["cameraSide"], s["userHeightM"]) == ("chest", "left", 1.78)
    assert s["projection"] == "rectilinear" and s["orientation"] == "landscape"
    assert recordings.settings_from_recording("Chest-left-iphone-0014", s) == [
        "cameraLocation", "cameraSide", "hfovDeg", "projection", "userHeightM"]


def _with_frames(tele: Path, fxs: list[float], w: int = 64, h: int = 48) -> None:
    """Replace the telemetry's frame lines by one per ``fxs`` entry (the focus breathes: fx changes frame to frame)."""
    lines = [ln for ln in tele.read_text().splitlines() if '"frame"' not in ln]
    for i, fx in enumerate(fxs):
        lines.append(json.dumps({"type": "frame", "i": i, "t": 1.03 + i / 30, "K": [fx, fx, w / 2, h / 2]}))
    tele.write_text("\n".join(lines) + "\n")


def test_header_hfov_is_the_median_frame_k_not_the_first_one(media: Path) -> None:
    # v26.5.1 (one source of truth): the Lab's Lens is built from the MEDIAN K of the frames, so the header default is too
    tele = _make(media / "Chest-left-iphone-0020", "Chest-left-iphone-0020", lidar=False)
    w = 64
    fx = [FX * w / 3840 * 0.99] + [FX * w / 3840 * 1.01] * 4 + [FX * w / 3840 * 1.02]
    _with_frames(tele, fx)
    hdr = recordings.read_header(tele)
    assert hdr is not None
    assert hdr["_K"][0] == pytest.approx(float(np.median(fx)))
    assert hdr["_K0"][0] == pytest.approx(fx[0])
    hfov = _rec("Chest-left-iphone-0020")["headerDefaults"]["hfovDeg"]
    assert hfov == round(math.degrees(2 * math.atan(w / (2 * float(np.median(fx))))), 1)
    from engine.egosignals import iphone

    lens = iphone.lens_from(hdr, np.array([[f, f, w / 2, 24.0] for f in fx]))
    assert lens is not None
    assert abs(lens["hfovDeg"] - hfov) < 0.05  # the header default and the Lens agree to the rounding


def test_a_truncated_telemetry_still_gives_the_median(media: Path) -> None:
    tele = _make(media / "Chest-left-iphone-0021", "Chest-left-iphone-0021", lidar=False)
    _with_frames(tele, [20.0, 21.0, 22.0])
    tele.write_text(tele.read_text() + '{"type": "frame", "i": 3, "t": 1.2, "K": [99')  # cut mid-line
    hdr = recordings.read_header(tele)
    assert hdr is not None
    assert hdr["_K"][0] == 21.0


def test_a_stored_settings_hfov_of_the_old_first_frame_default_is_not_a_user_value(media: Path) -> None:
    # v26.5.0 saved the first frame's hfov with the settings; it was never typed, so the header's (median K) shows through
    tele = _make(media / "Chest-left-iphone-0022", "Chest-left-iphone-0022", lidar=False)
    w = 64
    fx = [FX * w / 3840 * 0.97] + [FX * w / 3840 * 1.03] * 5
    _with_frames(tele, fx)
    new = _rec("Chest-left-iphone-0022")["headerDefaults"]["hfovDeg"]
    old = round(math.degrees(2 * math.atan(w / (2 * fx[0]))), 1)
    assert old != new
    recordings.save_settings("Chest-left-iphone-0022", {"hfovDeg": old, "mount": "chest"})
    assert recordings.get_settings("Chest-left-iphone-0022", "chest")["hfovDeg"] == new
    recordings.save_settings("Chest-left-iphone-0022", {"hfovDeg": 75.0, "mount": "chest"})  # a typed value stays
    assert recordings.get_settings("Chest-left-iphone-0022", "chest")["hfovDeg"] == 75.0


def test_hfov_falls_back_to_the_lens_calibration_then_the_field_of_view(media: Path) -> None:
    lc = {"intrinsicMatrix": [[2714.2, 0, 1936.6], [0, 2714.2, 1087.6], [0, 0, 1]],
          "intrinsicMatrixReferenceDimensions": {"w": 3840, "h": 2160}}
    _make(media / "A-center-iphone-0001", "A-center-iphone-0001", k=False, camera={"lensCalibration": lc})
    assert _rec("A-center-iphone-0001")["headerDefaults"]["hfovDeg"] == round(math.degrees(2 * math.atan(3840 / (2 * 2714.2))), 1)
    _make(media / "A-center-iphone-0002", "A-center-iphone-0002", k=False)  # camera.fieldOfViewDeg 68.6, landscape
    assert _rec("A-center-iphone-0002")["headerDefaults"]["hfovDeg"] == 68.6
    _make(media / "A-center-iphone-0003", "A-center-iphone-0003", size=(48, 64), k=False)  # portrait: the sensor fov is not its width's
    assert "hfovDeg" not in _rec("A-center-iphone-0003")["headerDefaults"]


def test_native_portrait_file_defaults_to_portrait_orientation(media: Path) -> None:
    _make(media / "Chest-center-iphone-0005", "Chest-center-iphone-0005", size=(48, 64))
    assert recordings.get_settings("Chest-center-iphone-0005", "chest")["orientation"] == "portrait"
    assert recordings.settings_from_recording("Chest-center-iphone-0005", recordings.get_settings("Chest-center-iphone-0005", "chest")).count("orientation") == 1


def test_stored_settings_win_but_null_means_not_chosen(media: Path) -> None:
    _make(media / "Chest-left-iphone-0014", "Chest-left-iphone-0014")
    rid = "Chest-left-iphone-0014"
    base = recordings.get_settings(rid, "chest")
    recordings.save_settings(rid, {**base, "hfovDeg": None, "userHeightM": None, "projection": "auto", "cameraSide": "right", "cameraLocation": None})
    s = recordings.get_settings(rid, "chest")
    assert s["hfovDeg"] == 68.9 and s["userHeightM"] == 1.78 and s["projection"] == "rectilinear" and s["cameraLocation"] == "chest"
    assert s["cameraSide"] == "right"  # an explicit choice
    assert "cameraSide" not in recordings.settings_from_recording(rid, s)
    recordings.save_settings(rid, {**base, "hfovDeg": 90.0, "projection": "fisheye"})
    s = recordings.get_settings(rid, "chest")
    assert (s["hfovDeg"], s["projection"]) == (90.0, "fisheye")
    assert "hfovDeg" not in recordings.settings_from_recording(rid, s)


def test_gopro_settings_are_unchanged(media: Path) -> None:
    _video(media / "Chest-center-0004.avi")
    s = recordings.get_settings("Chest-center-0004", "chest")
    assert s["hfovDeg"] is None and s["projection"] == "auto" and s["orientation"] == "landscape"
    assert (s["cameraLocation"], s["cameraSide"], s["userHeightM"]) == ("chest", "center", None)
    assert recordings.settings_from_recording("Chest-center-0004", s) == []


# --------------------------------------------------------------------------
# window of a native portrait file
# --------------------------------------------------------------------------


@pytest.mark.parametrize("src", [(2160, 3840), (3024, 4032), (1080, 1920)])
@pytest.mark.parametrize("side", ["left", "center", "right"])
def test_native_portrait_source_is_the_full_frame_in_portrait_orientation(src: tuple[int, int], side: str) -> None:
    win = profiles.camera_window(*src, "portrait", side)
    assert profiles.is_full_window(win, *src)
    a = profiles.window_spec(*src, 736, "portrait", side)
    b = profiles.window_spec(*src, 736, "landscape", side)
    assert (a.dst_w, a.dst_h) == (b.dst_w, b.dst_h) and a.dst_h > a.dst_w


def test_landscape_source_still_crops_the_portrait_window() -> None:
    assert profiles.camera_window(3840, 2160, "portrait", "left") == {"x0": 0, "y0": 0, "w": 1215, "h": 2160}


# --------------------------------------------------------------------------
# sensors dispatch + cache
# --------------------------------------------------------------------------


def _fake_iphone(monkeypatch: pytest.MonkeyPatch, calls: list[str]) -> None:
    mod = types.ModuleType("engine.egosignals.iphone")

    def extract(path: str) -> dict[str, Any]:
        calls.append(path)
        return {
            "gyro": np.zeros((5, 3)), "gyro_t": np.arange(5.0), "accl": np.ones((5, 3)), "accl_t": np.arange(5.0),
            "source": "iphone", "imu": {"host": True, "camera": "host"}, "lens": {"hfovDeg": 68.9, "projection": "rectilinear"},
            "frame_K": np.array([[1.0, 2.0, 3.0, 4.0]]),
        }

    mod.extract = extract  # type: ignore[attr-defined]
    import engine.egosignals as pkg

    monkeypatch.setitem(sys.modules, "engine.egosignals.iphone", mod)
    monkeypatch.setattr(pkg, "iphone", mod, raising=False)


def test_iphone_sensors_dispatch_and_cache_keep_the_extras(media: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    tele = _make(media / "Chest-left-iphone-0014", "Chest-left-iphone-0014")
    calls: list[str] = []
    _fake_iphone(monkeypatch, calls)
    first = recordings.sensors_for("Chest-left-iphone-0014")
    assert calls == [str(tele)] and first is not None
    again = recordings.sensors_for("Chest-left-iphone-0014")
    assert calls == [str(tele)]  # served from the cache
    assert again is not None
    assert again["source"] == "iphone" and again["imu"] == {"host": True, "camera": "host"}
    assert again["lens"]["hfovDeg"] == 68.9
    assert np.array_equal(again["gyro"], np.zeros((5, 3))) and np.array_equal(again["frame_K"], [[1.0, 2.0, 3.0, 4.0]])
    # the telemetry file changed: the cache is rebuilt
    tele.write_text(tele.read_text() + json.dumps({"type": "end", "t": 9.0}) + "\n")
    recordings.sensors_for("Chest-left-iphone-0014")
    assert len(calls) == 2


def test_iphone_extract_failure_is_no_sensors(media: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _make(media / "Chest-left-iphone-0014", "Chest-left-iphone-0014")
    mod = types.ModuleType("engine.egosignals.iphone")

    def boom(path: str) -> dict[str, Any]:
        raise ValueError("bad")

    mod.extract = boom  # type: ignore[attr-defined]
    import engine.egosignals as pkg

    monkeypatch.setitem(sys.modules, "engine.egosignals.iphone", mod)
    monkeypatch.setattr(pkg, "iphone", mod, raising=False)
    assert recordings.sensors_for("Chest-left-iphone-0014") is None


def test_gopro_sensors_use_gpmf_and_never_touch_the_iphone_module(media: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import sensors

    _video(media / "Chest-center-0004.avi")
    calls: list[str] = []
    _fake_iphone(monkeypatch, calls)
    seen: list[str] = []

    def fake_extract(path: str) -> dict[str, Any]:
        seen.append(path)
        return {"gyro": np.zeros((3, 3)), "gyro_t": np.arange(3.0), "accl": np.zeros((3, 3)), "accl_t": np.arange(3.0)}

    monkeypatch.setattr(sensors, "extract", fake_extract)
    got = recordings.sensors_for("Chest-center-0004")
    assert got is not None and set(got) == {"gyro", "gyro_t", "accl", "accl_t"}
    assert len(seen) == 1 and calls == []
    assert recordings.sensors_for("Chest-center-0004") is not None and len(seen) == 1


# --------------------------------------------------------------------------
# rule 1: the collision stage's source routing
# --------------------------------------------------------------------------


def test_ego_sources_follow_rule_1() -> None:
    assert stage_collision.ego_sources(None) is None
    assert stage_collision.ego_sources({"gyro": np.zeros((1, 3))}) is None  # GoPro: nothing added
    phone = {"source": "iphone", "imu": {"host": True, "camera": "host"}}
    assert stage_collision.ego_sources(phone) == {"source": "iphone", "body": "host", "tilt": "host"}
    meta = {"source": "meta", "imu": {"host": True}}
    assert stage_collision.ego_sources(meta) == {"source": "meta", "body": "host", "tilt": "image"}
