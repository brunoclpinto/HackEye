"""lab.stages.audit + lab.api.audit (v26.5.6): the labels of an existing collision, read-only, cached under the run dir. Synthetic run, tmp LAB_DIR."""

from __future__ import annotations

import json
import struct
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient

from lab import analysis, recordings, server
from lab.stages import audit as stage
from lab.stages import lidar as stage_lidar

RUN = "0123456789ab"
T0 = 100.0
LW, LH = 32, 18
LENS = {"fx": 177.0, "cx": 120.0, "w": 240.0}


def _lidar_file(path: Path, z: float) -> None:
    hdr = json.dumps({"spec": "hackeye-iphone-lidar/1", "depthW": LW, "depthH": LH}).encode()
    b = bytearray(b"HELIDAR1" + struct.pack("<I", len(hdr)) + hdr)
    for k in range(4):
        t = T0 + k / 15.0
        b += b"DFRM" + struct.pack("<ddHHffffB3x", t, t, LW, LH, 20.0, 20.0, 16.0, 9.0, 0)
        d = np.full((LH, LW), 3.0)
        d[5:15, 12:20] = z
        b += d.astype("<f2").tobytes()
    path.write_bytes(bytes(b))


def _item(tid: int, d: float) -> dict[str, Any]:
    return {"trackId": tid, "distanceM": d, "lateralM": 0.0, "role": "danger", "className": "person", "bboxFull": [0.35, 0.25, 0.65, 0.85], "collision": False}


def _make(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, with_lidar: bool) -> tuple[TestClient, Path]:
    monkeypatch.setattr(analysis, "LAB_DIR", tmp_path)
    rec: dict[str, Any] = {"id": "rec1", "lidar": None, "telemetry": None}
    if with_lidar:
        _lidar_file(tmp_path / "a.lidar.bin", 2.0)
        (tmp_path / "a.telemetry.jsonl").write_text(json.dumps({"type": "header", "video": {"firstFrameHostT": T0}}) + "\n")
        rec.update(lidar=str(tmp_path / "a.lidar.bin"), telemetry=str(tmp_path / "a.telemetry.jsonl"))
    monkeypatch.setattr(recordings, "get_recording", lambda i: rec)
    stage_lidar._readers.clear()
    server._hz_cache.clear()
    d = tmp_path / "runs" / RUN
    (d / "collisions" / "c1").mkdir(parents=True)
    (d / "run.json").write_text(json.dumps({"id": RUN, "request": {"recording": "rec1"}, "status": "done", "collisions": ["c1"], "collisionSeq": 1}))
    (d / "collisions" / "c1" / "collision.json").write_text(json.dumps({"id": "c1", "status": "done"}))
    # track 1 says 2.0 m (the LiDAR agrees), track 2 says 1.0 m (the LiDAR sees 2.0 m: wrong distance, a short track)
    frames = [{"t": k / 15.0, "hazards": [_item(1, 2.0), _item(2, 1.0)], "worldTracks": [{"imageTracks": [1], "trusted": True}]} for k in range(4)]
    hz = {"settings": {"lens": LENS, "laneHalfWidthM": 0.6, "stepLengthM": 0.67}, "frames": frames}
    events = [
        {"t": 0.0, "type": "speech", "text": "person ahead", "role": "danger", "trackId": 1},
        {"t": 0.1, "type": "speech", "text": "pole close", "role": "danger", "trackId": 2},
        {"t": 0.1, "type": "speech", "text": "crosswalk", "role": "surface"},
    ]
    (d / "collisions" / "c1" / "hazards.json").write_text(json.dumps(hz))
    (d / "collisions" / "c1" / "events.json").write_text(json.dumps({"events": events}))
    return TestClient(server.app), d


def _snap(d: Path) -> dict[str, tuple[int, int]]:
    return {str(p.relative_to(d / "collisions")): (p.stat().st_mtime_ns, p.stat().st_size) for p in (d / "collisions").rglob("*")}


def test_audit_labels_cache_and_read_only(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    c, d = _make(tmp_path, monkeypatch, True)
    before = _snap(d)
    r = c.get(f"/api/runs/{RUN}/collisions/c1/audit")
    assert r.status_code == 200
    doc = r.json()
    assert doc["lidar"] is True and doc["collision"] == "c1"
    rows = {x["text"]: x for x in doc["rows"]}
    assert rows["person ahead"]["cls"] == "real" and rows["person ahead"]["basis"] == "lidar"
    assert rows["pole close"]["cls"] in ("wrong", "phantom")
    assert rows["crosswalk"]["cls"] == "surface"
    assert doc["speech"]["total"] == 3 and doc["speech"]["real"] == 1
    assert _snap(d) == before  # the collision directory was not touched
    assert (d / "audit" / "c1.json").exists()
    # the second call is the cache: nothing is recomputed
    monkeypatch.setattr(stage, "audit", lambda *a, **k: pytest.fail("recomputed"))
    assert c.get(f"/api/runs/{RUN}/collisions/c1/audit").json() == doc
    # a changed events.json invalidates it
    ev = d / "collisions" / "c1" / "events.json"
    ev.write_text(ev.read_text() + " ")
    with pytest.raises(pytest.fail.Exception, match="recomputed"):
        c.get(f"/api/runs/{RUN}/collisions/c1/audit")


def test_audit_without_lidar_and_errors(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    c, d = _make(tmp_path, monkeypatch, False)
    doc = c.get(f"/api/runs/{RUN}/collisions/c1/audit").json()
    assert doc["lidar"] is False
    assert all(x.get("basis", "track") == "track" for x in doc["rows"] if x["cls"] != "surface")
    assert c.get(f"/api/runs/{RUN}/collisions/c9/audit").status_code == 404
    assert c.get("/api/runs/ffffffffffff/collisions/c1/audit").status_code == 404
    stage.forget(RUN, "c1")
    assert not (d / "audit" / "c1.json").exists()
