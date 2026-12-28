"""lab.stages.lidar + lab.api.lidar (v26.5.0 W3): the LiDAR depth score and the LiDAR overlay picture, on a synthetic
``.lidar.bin`` and a synthetic ``depth.npz`` (no GPU, tmp LAB_DIR)."""

from __future__ import annotations

import json
import struct
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from fastapi.testclient import TestClient

from lab import analysis, recordings, server
from lab.stages import lidar as stage

STUB_HFOV = 70.0  # the stub recording's header field of view (the old lidar stage fallback was this same 70.0)
RUN = "0123456789ab"
T0 = 100.0  # firstFrameHostT
LW, LH = 32, 18
N_LIDAR = 6  # 15 Hz: video times 0 .. 0.333 s


def _lidar_file(path: Path, depth_of: Any, n: int = N_LIDAR) -> None:
    hdr = json.dumps({"spec": "hackeye-iphone-lidar/1", "depthW": LW, "depthH": LH}).encode()
    b = bytearray(b"HELIDAR1" + struct.pack("<I", len(hdr)) + hdr)
    for k in range(n):
        t = T0 + k / 15.0
        b += b"DFRM" + struct.pack("<ddHHffffB3x", t, t, LW, LH, 20.0, 20.0, 16.0, 9.0, 0)
        b += np.asarray(depth_of(k), dtype="<f2").tobytes()
    path.write_bytes(bytes(b))


def _telemetry(path: Path) -> None:
    path.write_text(json.dumps({"type": "header", "video": {"firstFrameHostT": T0}}) + "\n")


def _make(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    lidar_depth: Any,
    run_depth: np.ndarray[Any, Any],
    times: Any,
    with_lidar: bool = True,
    **npz: Any,
) -> Path:
    monkeypatch.setattr(analysis, "LAB_DIR", tmp_path)
    rec: dict[str, Any] = {"id": "rec1", "lidar": None, "telemetry": None, "headerDefaults": {"hfovDeg": STUB_HFOV}}
    if with_lidar:
        _lidar_file(tmp_path / "a.lidar.bin", lidar_depth)
        _telemetry(tmp_path / "a.telemetry.jsonl")
        rec.update(lidar=str(tmp_path / "a.lidar.bin"), telemetry=str(tmp_path / "a.telemetry.jsonl"))
    monkeypatch.setattr(recordings, "get_recording", lambda rec_id: rec)
    stage._readers.clear()
    d = tmp_path / "runs" / RUN
    d.mkdir(parents=True)
    run = {"id": RUN, "request": {"recording": "rec1"}, "status": "done", "srcW": 1280, "srcH": 720}
    (d / "run.json").write_text(json.dumps(run))
    times = np.asarray(times, float)
    np.savez_compressed(
        d / "grids.npz", grids=np.zeros((len(times), 4, 4), np.uint8), t=times, index=np.arange(len(times))
    )
    if run_depth is not None:
        np.savez_compressed(d / "depth.npz", depth=run_depth.astype(np.float16), t=times, **npz)
    return d


def _depth(n: int, v: float) -> np.ndarray[Any, Any]:
    return np.full((n, 68, 120), v, np.float32)


def test_score_bands_error_bias_and_coverage(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # LiDAR sees 2.0 m (band 2-3) everywhere; the run says 2.5 m: rel err 0.25, bias +0.25 / +0.5 m
    d = _make(tmp_path, monkeypatch, lambda k: np.full((LH, LW), 2.0), _depth(3, 2.5), [0.0, 1 / 15, 0.5])
    doc = stage.lidar_pass(RUN)
    assert doc is not None
    assert doc["frames"] == 3 and doc["matched"] == 2  # t = 0.5 s has no LiDAR frame within 70 ms
    assert [(b["lo"], b["hi"]) for b in doc["bands"]] == [(0, 1), (1, 2), (2, 3), (3, 5), (5, 8)]
    b = doc["bands"][2]
    assert b["medAbsRel"] == pytest.approx(0.25, abs=1e-3) and b["biasRel"] == pytest.approx(0.25, abs=1e-3)
    assert b["biasM"] == pytest.approx(0.5, abs=1e-3) and b["coverage"] == 1.0 and b["n"] == 2 * 120 * 68
    assert doc["bands"][0]["n"] == 0 and doc["bands"][0]["medAbsRel"] is None and doc["bands"][0]["coverage"] is None
    assert doc["near"]["medAbsRel"] == pytest.approx(0.25, abs=1e-3)
    assert doc["depthKind"] == "z" and doc["aligned"] is None
    assert json.loads((d / "lidar_score.json").read_text()) == doc
    run = json.loads((d / "run.json").read_text())
    assert run["lidar"]["overlay"] is True and run["lidar"]["score"]["relErr"] == pytest.approx(0.25, abs=1e-3)


def test_windowed_depth_lowers_coverage_not_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    dep = _depth(2, 2.0)
    dep[:, :, :60] = np.nan  # portrait window: the left half of the frame holds no depth
    _make(tmp_path, monkeypatch, lambda k: np.full((LH, LW), 2.0), dep, [0.0, 1 / 15])
    doc = stage.lidar_pass(RUN)
    assert doc is not None
    b = doc["bands"][2]
    assert b["coverage"] == pytest.approx(0.5, abs=0.02) and b["medAbsRel"] == pytest.approx(0.0, abs=2e-3)


def test_lidar_holes_are_not_scored(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def ld(k: int) -> np.ndarray[Any, Any]:
        d = np.full((LH, LW), 4.0)
        d[:, : LW // 2] = 0.0  # no measurement on the left half
        return d

    _make(tmp_path, monkeypatch, ld, _depth(1, 4.0), [0.0])
    doc = stage.lidar_pass(RUN)
    assert doc is not None and doc["bands"][3]["n"] == pytest.approx(120 * 68 / 2, rel=0.05)
    assert doc["bands"][3]["coverage"] == 1.0 and doc["bands"][3]["medAbsRel"] == pytest.approx(0.0, abs=2e-3)


def test_range_depth_is_converted_to_z(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from engine.student.labels import range_to_z

    z = np.full((1, 68, 120), 2.0, np.float32)
    secant = 2.0 / range_to_z(np.full((68, 120), 2.0, np.float32), 1280, 720, STUB_HFOV)
    rng = (z[0] * secant)[None]
    rng[:, ~np.isfinite(rng[0])] = np.nan
    _make(tmp_path, monkeypatch, lambda k: np.full((LH, LW), 2.0), rng, [0.0], kind=np.array("range"))
    doc = stage.lidar_pass(RUN)
    assert doc is not None and doc["depthKind"] == "range"
    assert doc["bands"][2]["medAbsRel"] == pytest.approx(0.0, abs=5e-3)


def test_relative_depth_is_scaled_per_frame(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _make(tmp_path, monkeypatch, lambda k: np.full((LH, LW), 2.0), _depth(1, 0.37), [0.0], units=np.array("relative"))
    doc = stage.lidar_pass(RUN)
    assert doc is not None and doc["aligned"] == "per-frame-median"
    assert doc["bands"][2]["medAbsRel"] == pytest.approx(0.0, abs=5e-3)


def test_no_lidar_nothing_runs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    d = _make(tmp_path, monkeypatch, None, _depth(1, 2.0), [0.0], with_lidar=False)
    assert stage.lidar_pass(RUN) is None
    assert not (d / "lidar_score.json").exists()
    assert json.loads((d / "run.json").read_text())["lidar"] is None
    c = TestClient(server.app)
    assert c.get(f"/api/runs/{RUN}/lidar").json() is None
    assert c.get(f"/api/runs/{RUN}/lidar/0.png").status_code == 404


def test_lidar_without_depth_keeps_overlay_only(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    d = _make(tmp_path, monkeypatch, lambda k: np.full((LH, LW), 2.0), None, [0.0])
    assert stage.lidar_pass(RUN) is None
    assert json.loads((d / "run.json").read_text())["lidar"] == {"overlay": True, "score": None}


def test_api_score_and_png(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import cv2

    def ld(k: int) -> np.ndarray[Any, Any]:
        d = np.full((LH, LW), 2.0)
        d[0, :] = 0.0
        return d

    _make(tmp_path, monkeypatch, ld, _depth(2, 2.0), [0.0, 1 / 15])
    stage.lidar_pass(RUN)
    c = TestClient(server.app)
    assert c.get(f"/api/runs/{RUN}/lidar").json()["matched"] == 2
    assert c.get("/api/runs/ffffffffffff/lidar").status_code == 404
    r = c.get(f"/api/runs/{RUN}/lidar/1.png")
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"
    img = cv2.imdecode(np.frombuffer(r.content, np.uint8), cv2.IMREAD_UNCHANGED)
    assert img.shape == (LH, LW, 4) and img[0, 0, 3] == 0 and img[5, 5, 3] == 255
    assert c.get(f"/api/runs/{RUN}/lidar/9.png").status_code == 404


def test_scaled_score_uses_the_collision_depth_scale(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # raw run depth 4.0 vs LiDAR 2.0; the collision's depthScale 0.5 brings it to 2.0 (frame 1 has no scale: skipped)
    d = _make(tmp_path, monkeypatch, lambda k: np.full((LH, LW), 2.0), _depth(3, 4.0), [0.0, 1 / 15, 2 / 15])
    (d / "collisions" / "c1").mkdir(parents=True)
    (d / "collisions" / "c2").mkdir()
    old = {"frames": [{"index": i, "ego": {"depthScale": 1.0}} for i in range(3)]}
    new = {
        "frames": [
            {"index": 0, "ego": {"depthScale": 0.5}},
            {"index": 1, "ego": {"depthScale": None}},
            {"index": 2, "ego": {"depthScale": 0.5}},
        ]
    }
    (d / "collisions" / "c1" / "hazards.json").write_text(json.dumps(old))
    (d / "collisions" / "c2" / "hazards.json").write_text(json.dumps(new))
    doc = stage.lidar_pass(RUN)
    assert doc is not None and doc["basis"] == "raw"
    assert doc["bands"][2]["medAbsRel"] == pytest.approx(1.0, abs=1e-3)  # raw 4 vs 2
    sc = doc["scaled"]
    assert sc["collision"] == "c2" and sc["frames"] == 2
    assert sc["bands"][2]["medAbsRel"] == pytest.approx(0.0, abs=2e-3) and sc["near"]["biasRel"] == pytest.approx(
        0.0, abs=2e-3
    )
    run = json.loads((d / "run.json").read_text())
    assert run["lidar"]["score"]["basis"] == "scaled" and run["lidar"]["score"]["relErr"] == pytest.approx(
        0.0, abs=2e-3
    )


def test_no_collision_run_gives_raw_only(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    d = _make(tmp_path, monkeypatch, lambda k: np.full((LH, LW), 2.0), _depth(1, 2.5), [0.0])
    doc = stage.lidar_pass(RUN)
    assert doc is not None and doc["scaled"] is None
    assert json.loads((d / "run.json").read_text())["lidar"]["score"]["basis"] == "raw"


def test_collision_score_files_and_refresh(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """v26.5.4: every collision run has its own score file; a re-run refreshes it (the raw score is reused) and the run's
    file / summary follow the newest collision run only."""
    d = _make(tmp_path, monkeypatch, lambda k: np.full((LH, LW), 2.0), _depth(3, 4.0), [0.0, 1 / 15, 2 / 15])

    def haz(scale: float) -> str:
        return json.dumps({"frames": [{"index": i, "ego": {"depthScale": scale}} for i in range(3)]})

    for cid, scale in (("c1", 1.0), ("c2", 0.5)):
        (d / "collisions" / cid).mkdir(parents=True)
        (d / "collisions" / cid / "hazards.json").write_text(haz(scale))
    base = stage.lidar_pass(RUN)  # the run's score: the newest collision (c2)
    assert base is not None and base["collision"] == "c2"
    assert json.loads(stage.score_path(RUN, "c2").read_text()) == base
    c1 = stage.lidar_refresh(RUN, "c1")  # an older collision run re-scored: its own file, the run's stays c2's
    assert (
        c1 is not None and c1["collision"] == "c1" and c1["scaled"]["near"]["biasRel"] == pytest.approx(1.0, abs=2e-3)
    )
    assert json.loads(stage.score_path(RUN, "c1").read_text()) == c1
    assert json.loads(stage.score_path(RUN).read_text())["collision"] == "c2"
    assert json.loads((d / "run.json").read_text())["lidar"]["score"]["relErr"] == pytest.approx(0.0, abs=2e-3)
    (d / "collisions" / "c3").mkdir()  # a new re-run: new scale 0.25 (the raw part is reused, not scored again)
    (d / "collisions" / "c3" / "hazards.json").write_text(haz(0.25))
    orig, calls = stage.score, []

    def spy(*a: Any, **k: Any) -> Any:
        calls.append(len(a))
        return orig(*a, **k)

    monkeypatch.setattr(stage, "score", spy)
    c3 = stage.lidar_refresh(RUN, "c3")
    assert c3 is not None and c3["collision"] == "c3" and c3["bands"] == base["bands"] and 4 not in calls
    assert json.loads(stage.score_path(RUN).read_text())["collision"] == "c3"
    assert json.loads((d / "run.json").read_text())["lidar"]["score"]["bias"] == pytest.approx(-0.5, abs=2e-3)
    c = TestClient(server.app)
    assert c.get(f"/api/runs/{RUN}/lidar?collision=c1").json()["collision"] == "c1"
    assert c.get(f"/api/runs/{RUN}/lidar?collision=c9").json() is None
    assert c.get(f"/api/runs/{RUN}/lidar?collision=x").status_code == 404
    assert c.get(f"/api/runs/{RUN}/lidar").json()["collision"] == "c3"
