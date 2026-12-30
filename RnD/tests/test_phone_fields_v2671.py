"""v26.7.1: the Lab reads the phone's HKA26.5 record fields (stage `lidar` block, timings `runner` line and `sensorCut`), the
"phone grids" run source, and the two fixes (ARKit poses as float32, `walkingFrame` totals of anchored FOE runs)."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pytest

RND = Path(__file__).resolve().parents[1]
for _p in (RND / "tools" / "ab", RND / "tools"):
    sys.path.insert(0, str(_p))

import phone_replay as pr  # noqa: E402
from engine.egosignals import iphone  # noqa: E402
from engine.pipeline.live import SensorCuts  # noqa: E402

from lab import analysis, recordings  # noqa: E402
from lab.stages import phonegrids  # noqa: E402
from lab.stages import phonerecord as rec  # noqa: E402
from lab.store import requests as store_requests  # noqa: E402

HOST0 = 1000.0
FIXTURES = RND.parent / "common" / "fixtures" / "parity"


# --- fix A: ARKit poses are float32 -----------------------------------------------------------------------------------


def test_arpose_is_read_as_float32_widened() -> None:
    col_major = [0.1, 0.2, 0.3, 0.0, 0.4, 0.5, 0.6, 0.0, 0.7, 0.8, 0.9, 0.0, 119.822914, 0.32932818, -77.30385, 1.0]
    lines = [{"type": "arpose", "t": 5.0, "tracking": "normal", "T": col_major}]
    out = iphone._arpose_arrays(lines, 1.0)
    got = out["arpose"][0]
    assert got.dtype == np.float64
    assert float(got[0, 3]) == float(np.float32(119.822914)) and float(got[0, 3]) != 119.822914
    assert np.array_equal(got, got.astype(np.float32).astype(np.float64))  # float32-exact


def test_stored_corpus_poses_are_float32_exact() -> None:
    for case in sorted(FIXTURES.glob("i00*__lidar")):
        a = np.array(json.loads((case / "inputs" / "sensors.json").read_text())["arpose"])
        assert all(float(str(np.float32(x))) == x for x in a.ravel()), case.name


# --- fix B: walkingFrame totals on anchored FOE runs ------------------------------------------------------------------


def test_anchored_foe_run_reports_the_run_totals() -> None:
    wf = json.loads((FIXTURES / "t0003-0015__lidar" / "hazards.json").read_text())["settings"]["walkingFrame"]
    assert (wf["observations"], wf["estimates"], wf["medianDeg"], wf["iqrDeg"]) == (267, 55, -2.9, 1.78)  # the app's numbers


# --- the stage record reader: lidar block, runner line, sensorCut -------------------------------------------------------


def _record(tmp: Path, n: int = 4, lidar: bool = True) -> Path:
    """``n`` frames: seg 3x4, depth 2x2, a 2x2 LiDAR grid (frame 1 has none). Frame i: videoT = i."""
    head = {
        "type": "header", "spec": "hackeye-stages/1", "name": "syn", "configSha256": "x", "stages": [],
        "bin": {"lidar": {"dtype": "float16", "shape": [2, 2]}},
    }
    lines = [json.dumps(head)]
    blob = bytearray()
    for i in range(n):
        seg = np.full((3, 4), i + 1, np.uint8)
        depth = np.full((2, 2), i + 0.5, np.float16)
        has = lidar and i != 1
        lid = np.array([[i + 0.25, np.nan], [2.0, 3.0]], np.float16)
        block = seg.tobytes() + depth.astype("<f2").tobytes() + (lid.astype("<f2").tobytes() if has else b"")
        lines.append(json.dumps({
            "type": "frame", "i": i, "src": 10 * i, "frameT": HOST0 + i, "t": HOST0 + i + 0.1, "videoT": float(i),
            "binOffset": len(blob), "binLength": len(block), "seg": [3, 4], "depth": [2, 2],
            "lidar": [2, 2] if has else None, "lidarT": HOST0 + i - 0.01 if has else None, "stages": {},
        }))
        blob += block
    lines.append(json.dumps({"type": "end", "frames": n, "dropped": 0, "bytes": len(blob)}))
    p = tmp / "syn.stages.jsonl"
    p.write_text("\n".join(lines) + "\n")
    (tmp / "syn.stages.bin").write_bytes(bytes(blob))
    return p


def test_reader_reads_the_lidar_block_after_depth(tmp_path: Path) -> None:
    with rec.PhoneRecord(_record(tmp_path)) as r:
        frames = list(r.frames())  # binLength validated with the lidar block included
        assert frames[0].lidar_shape == (2, 2) and frames[1].lidar_shape is None
        assert frames[0].lidar_t == pytest.approx(HOST0 - 0.01)
        seg, depth, lidar = r.read_arrays(frames[2])
        assert int(seg[0, 0]) == 3 and float(depth[0, 0]) == 2.5
        assert lidar is not None and float(lidar[0, 0]) == 2.25 and np.isnan(lidar[0, 1]) and float(lidar[1, 1]) == 3.0
        assert r.read_arrays(frames[1])[2] is None
        seg0, depth0 = r.read_block(frames[0])  # the old two-array reader still works
        assert depth0 is not None and float(depth0[1, 1]) == 0.5


def _timings(tmp: Path, cut: bool = True) -> Path:
    runner = {
        "type": "runner", "t": HOST0 + 0.3, "frameT": HOST0, "src": 0, "gen": 1,
        "lens": {"hfovDeg": 50.0, "fx": 252.0, "fy": 252.0, "cx": 120.0, "cy": 160.0, "w": 240.0, "h": 320.0},
        "lensFrames": [HOST0 - 0.4, HOST0], "imuStartT": HOST0 - 2.0, "gpsStartT": HOST0 - 1.5, "incremental": True,
        "switches": {"arkitWalking": True, "arkitPanning": False, "planeFitWithLidar": True}, "poseEffective": "arkit",
    }
    lines: list[dict[str, Any]] = [{"type": "header", "scheduler": "free"}, runner]
    for i in range(4):
        d: dict[str, Any] = {"type": "frame", "i": i, "frameT": HOST0 + i, "t": HOST0 + i + 0.1, "totalMs": 100.0, "src": 10 * i}
        if cut:
            d["sensorCut"] = {"egoMode": "rebuild" if i == 2 else "incremental", "imu": HOST0 + i + 0.05, "ar": HOST0 + i + 0.04}
            if i == 0 or i == 2:
                d["sensorCut"]["snap"] = HOST0 + i + 0.02
            if i == 3:
                d["sensorCut"]["gps"] = HOST0 + 0.5
        lines.append(d)
    p = tmp / "syn.timings.jsonl"
    p.write_text("".join(json.dumps(x) + "\n" for x in lines))
    return p


def test_timings_reader_converts_host_to_video_seconds(tmp_path: Path) -> None:
    tp = rec.read_timings(_timings(tmp_path), HOST0)
    r = tp.runner
    assert r is not None and r.lens is not None and r.lens["hfovDeg"] == 50.0
    assert r.lens_frames == pytest.approx([-0.4, 0.0]) and r.imu_start == pytest.approx(-2.0) and r.gps_start == pytest.approx(-1.5)
    assert r.incremental and r.switches["arkitPanning"] is False and r.pose_effective == "arkit"
    assert tp.cuts[1].imu == pytest.approx(1.05) and tp.cuts[1].snap is None and tp.cuts[2].ego_mode == "rebuild"
    assert tp.cuts[3].gps == pytest.approx(0.5)
    old = rec.read_timings(_timings(tmp_path, cut=False), HOST0)  # a recording before HKA26.5 keeps no per-frame cuts
    assert old.cuts == {} and old.runner is not None


def _rec(tmp: Path, cut: bool = True) -> dict[str, Any]:
    (tmp / "syn.telemetry.jsonl").write_text(json.dumps({"video": {"firstFrameHostT": HOST0}}) + "\n")
    _record(tmp)
    _timings(tmp, cut)
    return {
        "id": "syn", "chapters": [{"file": str(tmp / "syn.mov")}], "telemetry": str(tmp / "syn.telemetry.jsonl"),
        "timings": str(tmp / "syn.timings.jsonl"), "stages": str(tmp / "syn.stages.jsonl"), "width": 960, "height": 1280,
    }


def test_phonegrids_load_gives_cuts_runner_and_lidar(tmp_path: Path) -> None:
    pf = phonegrids.load(_rec(tmp_path))
    assert pf.times.tolist() == [0.0, 1.0, 2.0, 3.0] and pf.grids.shape == (4, 3, 4) and pf.depth.shape == (4, 2, 2)
    assert pf.lidar is not None and pf.lidar_has is not None and pf.lidar_has.tolist() == [True, False, True, True]
    cuts = pf.cuts
    assert isinstance(cuts, SensorCuts)
    assert cuts.imu.tolist() == pytest.approx([0.05, 1.05, 2.05, 3.05])
    assert cuts.setup.tolist() == pytest.approx([0.02, 1.05, 2.02, 3.05])  # the snapshot's cut where there is one, else the IMU's
    assert cuts.refresh.tolist() == pytest.approx([0.05, 1.05, 2.02, 3.05])  # a rebuild frame reads the snapshot
    assert cuts.ar_cut.tolist() == pytest.approx([0.04, 1.04, 2.04, 3.04])
    assert cuts.gps_cut[3] == pytest.approx(0.5) and cuts.gps_cut[0] == pytest.approx(0.05)
    assert pf.runner is not None and pf.runner.switches == {"arkit_walking": True, "arkit_panning": False, "plane_fit_with_lidar": True, "anchored": True}
    prov = phonegrids.lidar_provider(pf.times, pf.lidar, pf.lidar_has)
    g = prov(2.0)
    assert g is not None and float(g[0, 0]) == 2.25
    assert prov(1.0) is None and prov(2.5) is None  # no grid for that frame / not a frame time


def test_old_recordings_keep_the_estimates(tmp_path: Path) -> None:
    pf = phonegrids.load(_rec(tmp_path, cut=False))
    assert pf.cuts is None and pf.runner is not None  # the Lab's estimate (frame_cutoff) stays the cutoff
    assert pf.cutoff.tolist() == pytest.approx([t + 0.1 - store_requests.CUTOFF_FALLBACK_LEAD_S for t in range(4)])
    plain = phonegrids.load(_rec(tmp_path), with_fields=False)
    assert plain.cuts is None and plain.runner is None and plain.lidar is None


def test_replay_setup_history_is_cropped_at_the_runner_start() -> None:
    sens = {
        "accl": np.arange(10.0)[:, None] * np.ones((1, 3)), "accl_t": np.arange(10.0), "gyro": np.zeros((10, 3)), "gyro_t": np.arange(10.0),
        "gps": np.zeros((5, 4)), "gps_t": np.arange(5.0) * 2, "gps_fix": np.zeros(5), "lens": {"w": 1},
    }
    out = pr.crop_setup_history(sens, 3.0, 4.0)
    assert out["accl_t"].tolist() == list(np.arange(3.0, 10.0)) and len(out["accl"]) == 7 and len(out["gyro"]) == 7
    assert out["gps_t"].tolist() == [4.0, 6.0, 8.0] and len(out["gps_fix"]) == 3 and out["lens"] == {"w": 1}
    assert len(sens["accl"]) == 10  # a copy


# --- SensorCuts in the runner ----------------------------------------------------------------------------------------


def test_sensor_cuts_fall_back_to_the_imu_cut() -> None:
    c = SensorCuts(imu=np.array([1.0, 2.0]), snap=np.array([np.nan, 1.5]), rebuild=np.array([False, True]))
    assert c.setup.tolist() == [1.0, 1.5] and c.refresh.tolist() == [1.0, 1.5]
    assert c.ar_cut.tolist() == [1.0, 2.0] and c.gps_cut.tolist() == [1.0, 2.0] and len(c) == 2


# --- the "phone grids" run source ---------------------------------------------------------------------------------------


@pytest.fixture
def env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> tuple[dict[str, Any], Path]:
    (tmp_path / "m.pt").write_text("x")
    media = tmp_path / "media"
    media.mkdir()
    r = _rec(media)
    r.update(duration=100.0, fps=30.0, name="syn", headerDefaults={"hfovDeg": 50.0})
    monkeypatch.setattr(recordings, "get_recording", lambda i: r if i == "syn" else None)
    monkeypatch.setattr(recordings, "has_imu", lambda i: True)
    monkeypatch.setattr(analysis, "list_models", lambda: [{"path": str(tmp_path / "m.pt"), "name": "m", "default": True}])
    monkeypatch.setattr(analysis, "LAB_DIR", tmp_path)
    monkeypatch.setattr(recordings, "LAB_DIR", tmp_path)
    return r, tmp_path


def test_phone_source_request_is_normalised(env: tuple[dict[str, Any], Path]) -> None:
    r, tmp = env
    req = {"recording": "syn", "model": str(tmp / "m.pt"), "source": "phone", "orientation": "portrait", "keyframeEvery": 3}
    got = store_requests._normalise_request(req)
    assert got["source"] == "phone" and got["depth"] == "hkm" and got["frameTimesFrom"] == "syn.timings.jsonl"
    assert "orientation" not in got and "keyframeEvery" not in got and got["frameTimes"] == [0.0, 1.0, 2.0, 3.0]
    plain = store_requests._normalise_request({"recording": "syn", "model": str(tmp / "m.pt")})
    assert "source" not in plain  # the ids of ordinary requests are unchanged
    assert analysis._run_id(got) != analysis._run_id(plain)
    with pytest.raises(store_requests.RunError, match="source must be"):
        store_requests._normalise_request({**req, "source": "cloud"})
    r["stages"] = None  # the library sets ``stages`` only when both stage record files exist
    with pytest.raises(store_requests.RunError, match="stage record"):
        store_requests._normalise_request(req)


def test_phone_run_job_stores_the_inference_outputs_without_a_model(env: tuple[dict[str, Any], Path], monkeypatch: pytest.MonkeyPatch) -> None:
    from lab.stages import collision as stage_collision
    from lab.stages import inference
    from lab.stages import lidar as stage_lidar
    from lab.store import runs

    r, tmp = env
    req = store_requests._normalise_request({"recording": "syn", "model": str(tmp / "m.pt"), "source": "phone"})
    run_id = analysis._run_id(req)
    runs.run_dir(run_id).mkdir(parents=True)
    doc = {"id": run_id, "request": req, "status": "queued", "progress": 0.0}
    (runs.run_dir(run_id) / "run.json").write_text(json.dumps(doc))
    with runs._state_lock:
        runs._active[run_id] = dict(doc)
    called: list[str] = []
    monkeypatch.setattr(stage_collision, "collision_pass", lambda rid, *a, **k: called.append("collision"))
    monkeypatch.setattr(stage_collision, "_build_worldmap", lambda *a, **k: called.append("map"))
    monkeypatch.setattr(stage_lidar, "lidar_pass", lambda rid: called.append("lidar"))
    done: dict[str, Any] = {}
    from lab.store.jobctx import JobContext

    ctx = JobContext(run_id, is_cancelled=lambda: False, finish=lambda rid, **f: done.update(f))
    inference._run_job(run_id, cache=None, ctx=ctx)  # type: ignore[arg-type]  # no model cache is needed
    out = runs.run_dir(run_id)
    with np.load(out / "grids.npz") as z:
        assert z["grids"].shape == (4, 3, 4) and z["t"].tolist() == [0.0, 1.0, 2.0, 3.0]
    with np.load(out / "depth.npz") as z:
        assert z["depth"].shape == (4, 2, 2) and str(z["units"]) == "metric" and str(z["anchor"]) == "plane-lidar"
    with np.load(out / "motion.npz") as z:
        assert not bool(z["imageMotion"])
    with np.load(out / "sensor_cutoff.npz") as z:
        assert z["cutoff"].tolist() == pytest.approx([0.05, 1.05, 2.05, 3.05])
    assert (out / "masks" / "3.png").exists() and called == ["collision", "lidar"]  # no cdoc from the stub: no map
    assert done["status"] == "done"
    pr_ = phonegrids.load_run(out, np.array([0.0, 1.0, 2.0, 3.0]))
    assert pr_ is not None and pr_.cuts is not None and pr_.lidar is not None and pr_.lens is not None
    assert pr_.switches["arkit_panning"] is False and pr_.lens["hfovDeg"] == 50.0
    assert phonegrids.load_run(out, np.array([0.0, 1.0])) is None  # does not line up with the frames


# --- the recording list: newest first, parity flag (v26.7.1) ----------------------------------------------------------


def _folder_rec(media: Path, name: str, utc: str | None, runner: bool, lidar_key: bool, mtime: float) -> None:
    import os

    d = media / name
    d.mkdir()
    (d / f"{name}.mov").write_bytes(b"x")
    os.utime(d / f"{name}.mov", (mtime, mtime))
    head = {"type": "header", "name": name, "start": {"utc": utc}} if utc else {"type": "header", "name": name}
    (d / f"{name}.telemetry.jsonl").write_text(json.dumps(head) + "\n")
    (d / f"{name}.timings.jsonl").write_text(
        json.dumps({"type": "header"}) + "\n" + (json.dumps({"type": "runner", "frameT": 1.0}) + "\n" if runner else "")
    )
    frame: dict[str, Any] = {"type": "frame", "i": 0}
    if lidar_key:
        frame["lidar"] = None  # the key is on every frame line of app 26.5+, null without LiDAR
    (d / f"{name}.stages.jsonl").write_text(json.dumps({"type": "header", "spec": "hackeye-stages/1"}) + "\n" + json.dumps(frame) + "\n")
    (d / f"{name}.stages.bin").write_bytes(b"")


def test_recording_parity_flag_and_order(tmp_path: Path) -> None:
    from lab.store import recordings as store

    p = store._has_parity_records
    _folder_rec(tmp_path, "new", "2026-12-30T20:15:58.060Z", True, True, 100.0)
    _folder_rec(tmp_path, "old_no_lidar_key", "2026-11-01T10:00:00Z", True, False, 300.0)
    _folder_rec(tmp_path, "no_runner", "2026-12-01T10:00:00Z", False, True, 200.0)
    assert p(tmp_path / "new" / "new.timings.jsonl", tmp_path / "new" / "new.stages.jsonl") is True
    assert p(tmp_path / "old_no_lidar_key" / "old_no_lidar_key.timings.jsonl", tmp_path / "old_no_lidar_key" / "old_no_lidar_key.stages.jsonl") is False
    assert p(tmp_path / "no_runner" / "no_runner.timings.jsonl", tmp_path / "no_runner" / "no_runner.stages.jsonl") is False
    assert p(tmp_path / "gone.timings.jsonl", tmp_path / "gone.stages.jsonl") is False
    r = {"startUtc": "2026-12-30T20:15:58.060Z", "chapters": [{"file": str(tmp_path / "new" / "new.mov")}]}
    assert store._recorded_at(r) == (pytest.approx(1798661758.06), "telemetry")
    assert store._recorded_at({"startUtc": None, "chapters": [{"file": str(tmp_path / "no_runner" / "no_runner.mov")}]}) == (200.0, "mtime")
    recs = [
        {"id": "a", "startUtc": "2026-11-01T10:00:00Z", "chapters": [{"file": "x"}], "timings": None},
        {"id": "b", "startUtc": "2026-12-30T10:00:00Z", "chapters": [{"file": "x"}], "timings": None},
    ]
    for x in recs:
        store._mark(x)
    assert x["parity"] is False and x["parityReason"] == store.PARITY_REASON and recs[1]["recordedAt"] > recs[0]["recordedAt"]


def test_recordings_api_lists_newest_first_with_the_parity_flag(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    from lab.store import recordings as store

    base = {"chapters": [{"file": "x", "start": 0.0, "duration": 1.0, "frames": 30}], "duration": 1.0, "width": 10, "height": 10, "fps": 30.0, "proxy": {"status": "missing"}}
    recs = [
        {**base, "id": "old", "name": "old", "timings": None, "startUtc": "2026-01-01T00:00:00Z"},
        {**base, "id": "new", "name": "new", "timings": None, "startUtc": "2026-12-30T00:00:00Z"},
    ]
    for r in recs:
        store._mark(r)
    recs.sort(key=lambda r: (-r["recordedAt"], r["id"]))
    monkeypatch.setattr(store, "list_recordings", lambda: recs)
    from lab import server

    got = TestClient(server.app).get("/api/recordings").json()
    rows = got if isinstance(got, list) else got.get("recordings", got)
    assert [r["id"] for r in rows] == ["new", "old"]
    assert all(r["parity"] is False and r["parityReason"] for r in rows) and rows[0]["recordedAtSource"] == "telemetry"
