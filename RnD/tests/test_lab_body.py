"""Lab per-recording body settings: user height, camera location and side drive the camera geometry."""
import json

import numpy as np
import pytest
from fastapi.testclient import TestClient

from lab import analysis, recordings, server
from tests.phone_lens import PHONE_HFOV_DEG

REC = {"id": "rec1", "duration": 100.0, "width": 320, "height": 180, "fps": 10.0, "chapters": [], "name": "rec1", "headerDefaults": {"hfovDeg": PHONE_HFOV_DEG}}
URL = "/api/recordings/rec1/settings"


@pytest.fixture
def fake(monkeypatch, tmp_path):
    monkeypatch.setattr(recordings, "get_recording", lambda i: REC if i == "rec1" else None)
    monkeypatch.setattr(analysis, "LAB_DIR", tmp_path)
    monkeypatch.setattr(recordings, "LAB_DIR", tmp_path)
    monkeypatch.setattr(analysis, "_active", {})
    return tmp_path


def test_defaults_and_round_trip(fake):
    c = TestClient(server.app)
    got = c.get(URL).json()
    assert (got["userHeightM"], got["cameraLocation"], got["cameraSide"]) == (None, None, "center")
    put = c.put(URL, json={"userHeightM": 1.78, "cameraLocation": "chest", "cameraSide": "right"})
    assert put.status_code == 200
    again = c.get(URL).json()
    assert (again["userHeightM"], again["cameraLocation"], again["cameraSide"]) == (1.78, "chest", "right")
    cleared = c.put(URL, json={}).json()
    assert (cleared["userHeightM"], cleared["cameraLocation"], cleared["cameraSide"]) == (None, None, "center")


@pytest.mark.parametrize("body", [{"userHeightM": 0.9}, {"userHeightM": 2.4}, {"userHeightM": "tall"},
                                  {"cameraLocation": "knee"}, {"cameraSide": "top"}])
def test_validation(fake, body):
    assert TestClient(server.app).put(URL, json=body).status_code == 422


def test_resolved_block_chest(fake):
    c = TestClient(server.app)
    r = c.put(URL, json={"userHeightM": 1.78, "cameraLocation": "chest"}).json()["resolved"]
    assert r["userHeightM"] == 1.78 and r["cameraLocation"] == "chest" and r["cameraSide"] == "center"
    assert r["cameraHeightM"] == pytest.approx(1.2816, abs=1e-3)
    assert r["stepLengthM"] == pytest.approx(0.7387, abs=1e-3)
    assert r["horizon"] == pytest.approx(0.45)
    assert r["lateralOffsetM"] == 0
    right = c.put(URL, json={"userHeightM": 1.78, "cameraLocation": "chest", "cameraSide": "right"}).json()["resolved"]
    assert right["lateralOffsetM"] == pytest.approx(0.15)


def test_overrides_win(fake):
    r = TestClient(server.app).put(URL, json={"userHeightM": 1.78, "cameraLocation": "chest",
                                              "cameraHeightM": 1.5, "stepLengthM": 0.6}).json()["resolved"]
    assert r["cameraHeightM"] == 1.5 and r["stepLengthM"] == 0.6


def test_default_camera_without_a_location(fake):
    import collision
    config = collision.load_config()
    r = TestClient(server.app).get(URL).json()["resolved"]
    assert r["cameraLocation"] is None
    assert r["cameraHeightM"] == config["defaultCamera"]["cameraHeightM"]


def test_collision_pass_receives_body_settings(fake, monkeypatch):
    import collision
    (fake / "runs" / "0123456789ab").mkdir(parents=True)
    d = fake / "runs" / "0123456789ab"
    (d / "run.json").write_text(json.dumps({"id": "0123456789ab", "request": {"recording": "rec1"},
                                            "status": "done", "classNames": ["a"]}))
    np.savez(d / "grids.npz", grids=np.zeros((3, 135, 240), np.uint8), t=np.arange(3.0), index=np.arange(3))
    recordings.save_settings("rec1", {**recordings.get_settings("rec1", "chest"), "userHeightM": 1.7,
                                      "cameraLocation": "eye", "cameraSide": "left"})
    seen = {}
    real = collision.resolve_settings

    def spy(*a, **kw):
        seen.update(kw)
        return real(*a, **kw)

    monkeypatch.setattr(collision, "resolve_settings", spy)
    monkeypatch.setattr(collision, "run_collision", lambda *a, **k: ({"settings": {}}, {"events": []}))
    analysis.collision_pass("0123456789ab")
    assert (seen["user_height_m"], seen["camera_location"], seen["camera_side"]) == (1.7, "eye", "left")


# --- v26.5.14: the step prior is stepRatio x height; gender and step size were dropped ------------------------------


def test_step_prior_resolves_from_the_height(fake):
    c = TestClient(server.app)
    got = c.get(URL).json()
    assert "stepSize" not in got and "sex" not in got
    r = c.put(URL, json={"userHeightM": 1.78, "cameraLocation": "chest"}).json()["resolved"]
    assert "stepSize" not in r and "sex" not in r
    assert r["stepRatio"] == pytest.approx(0.415) and r["stepLengthM"] == pytest.approx(0.7387, abs=1e-3)
    assert r["cameraHeightM"] == pytest.approx(0.72 * 1.78, abs=1e-3)


@pytest.mark.parametrize("key,value", [("stepSize", "long"), ("stepSize", "huge"), ("stepSize", 1)])
def test_put_with_step_size_is_accepted_and_not_stored(fake, key, value):
    c = TestClient(server.app)
    put = c.put(URL, json={"userHeightM": 1.78, "cameraLocation": "chest", key: value})
    assert put.status_code == 200 and key not in put.json() and key not in put.json()["resolved"]
    assert put.json()["resolved"]["stepRatio"] == pytest.approx(0.415)
    assert key not in json.loads((fake / "recordings" / "rec1.json").read_text())


@pytest.mark.parametrize("sex", ["female", "male", "unset", "other", 1])
def test_put_with_sex_is_accepted_and_not_stored(fake, sex):
    """v26.5.14: gender was dropped; a legacy `sex` key is ignored (never 422) and never written."""
    c = TestClient(server.app)
    put = c.put(URL, json={"userHeightM": 1.78, "cameraLocation": "chest", "sex": sex})
    assert put.status_code == 200 and "sex" not in put.json() and "sex" not in put.json()["resolved"]
    assert "sex" not in json.loads((fake / "recordings" / "rec1.json").read_text())
    assert "sex" not in c.get(URL).json()


def test_stored_file_with_sex_is_read_and_the_key_dropped_on_write(fake):
    c = TestClient(server.app)
    c.put(URL, json={"userHeightM": 1.7})
    path = fake / "recordings" / "rec1.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), "sex": "female", "stepSize": "long"}))
    got = c.get(URL).json()
    assert got["userHeightM"] == 1.7 and "sex" not in got and "stepSize" not in got
    c.put(URL, json={**{k: v for k, v in got.items() if k != "resolved"}})
    assert not {"sex", "stepSize"} & set(json.loads(path.read_text()))


def test_hand_location_is_accepted(fake):
    r = TestClient(server.app).put(URL, json={"userHeightM": 1.78, "cameraLocation": "hand"}).json()["resolved"]
    assert r["cameraHeightM"] == pytest.approx(0.65 * 1.78, abs=1e-3) and r["horizon"] == pytest.approx(0.5)


def test_header_defaults_ignore_mount_sex_and_step_size():
    from lab.store import recordings as store

    hd = store.header_defaults({"mount": {"location": "hand", "side": "center", "userHeightM": 1.7,
                                          "sex": "Female", "stepSize": "short"}}, 1920, 1080, "iphone")
    assert (hd["cameraLocation"], hd["userHeightM"]) == ("hand", 1.7) and not {"sex", "stepSize"} & set(hd)
