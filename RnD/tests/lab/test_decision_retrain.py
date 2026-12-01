"""lab.stages.decision / lab.jobs.decision + the routes (v26.4.8 S2): status, the retrain on a synthetic review, errors.

The fixture replay (``extract_rows reviews``, minutes) is replaced by synthetic rows; the Lab-review mapping runs on a synthetic
``hazards.json`` / ``events.json`` in the tmp LAB_DIR."""

# ruff: noqa: E501
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
MODELS_REPO = Path(os.environ.get("HACKEYE_MODELS_REPO", "/hackeye-models-repo"))
HAVE_REPO = (MODELS_REPO / "learned" / "decision" / "train.py").is_file()
needs_repo = pytest.mark.skipif(not HAVE_REPO, reason="the HackEye-Models repo is not mounted (HACKEYE_MODELS_REPO)")

from lab import reviews, server  # noqa: E402
from lab.jobs import decision as jobs  # noqa: E402
from lab.stages import decision as stage  # noqa: E402
from tests.lab.test_reference_stage import RUN  # noqa: E402
from tests.lab.test_reference_stage import run_dir as _run_dir  # noqa: E402
from tests.decision_rows import make_rows, write_rows  # noqa: E402

run_dir = _run_dir


@pytest.fixture
def release(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    if not HAVE_REPO:
        pytest.skip("the HackEye-Models repo is not mounted (HACKEYE_MODELS_REPO)")
    monkeypatch.setenv("HACKEYE_MODELS_REPO", str(MODELS_REPO))
    saved = list(sys.path)
    sys.path.insert(0, str(MODELS_REPO / "learned" / "decision"))
    try:
        import train as tr
    finally:
        sys.path[:] = saved
    rows = tmp_path / "rows-v1"
    write_rows(rows)
    rel = tmp_path / "models" / "Decision-HackEye26.4.8.pt"
    tr.main(["--rows", str(rows), "--out", str(tmp_path / "runs"), "--release", str(rel), "--epochs", "2", "--device", "cpu", "--replay-n", "80"])
    monkeypatch.setenv("HACKEYE_DECISION_WEIGHTS", str(rel))
    monkeypatch.setattr(stage, "decision_dir", lambda: tmp_path / "labdecision")
    monkeypatch.setattr(jobs, "_state", {"status": "idle"})
    monkeypatch.setattr(jobs, "_thread", None)
    return rel


@pytest.fixture
def release_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Weights + base + replay files present (no training), the repo mount absent."""
    rel = tmp_path / "models" / "Decision-HackEye26.4.8.pt"
    rel.parent.mkdir()
    for name in (rel.name, "Decision-HackEye26.4.8-distilled.pt", "Decision-HackEye26.4.8-replay.npz"):
        (rel.parent / name).write_bytes(b"x")
    monkeypatch.setenv("HACKEYE_DECISION_WEIGHTS", str(rel))
    monkeypatch.setattr(stage, "decision_dir", lambda: tmp_path / "labdecision")
    monkeypatch.setattr(jobs, "_state", {"status": "idle"})
    monkeypatch.setattr(jobs, "_thread", None)
    return rel


def _hazards(n: int = 12) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    frames = []
    for i in range(n):
        h = {
            "trackId": 4, "className": "person", "label": "person", "group": "moving", "moving": True, "role": "danger", "bbox": [0.4, 0.2, 0.5, 0.6],
            "contactY": 0.6, "bearingDeg": 1.0, "distanceM": 5.0 - 0.2 * i, "lateralM": 0.2, "stepsTo": 7.0, "closingMps": 1.5, "latVelMps": 0.0,
            "areaFrac": 0.01, "collision": True, "urgency": "danger",
        }
        frames.append({"t": round(i / 6.0, 4), "ego": {"speedMps": 1.2, "stationary": False}, "hazards": [h]})
    events = [{"t": 0.5, "type": "speech", "text": "person at 12 in 7", "trackId": 4}]
    return {"frames": frames}, events


def test_status_without_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HACKEYE_DECISION_WEIGHTS", str(tmp_path / "none.pt"))
    monkeypatch.setattr(stage, "decision_dir", lambda: tmp_path / "labdecision")
    st = stage.status()
    assert st["active"]["exists"] is False and st["base"]["exists"] is False and st["foldScores"] is None and st["last"] is None


def test_status_reads_the_release(release: Path) -> None:
    st = stage.status()
    a = st["active"]
    assert a["exists"] and a["kind"] == "final" and a["parameters"] > 0 and a["modifiedAt"].endswith("Z") and set(a["thresholds"]) == {"beep", "speak"}
    assert st["base"] == {"path": str(release.with_name("Decision-HackEye26.4.8-distilled.pt")), "exists": True, "replay": True}


def test_lab_review_rows_map_verdicts_on_the_run(run_dir: Path, release: Path) -> None:
    er, cs, _tu = stage._tools()
    doc, events = _hazards()
    cdir = run_dir / "collisions" / "c1"
    (cdir / "hazards.json").write_text(json.dumps(doc))
    (cdir / "events.json").write_text(json.dumps({"events": events}))
    ann = {"kind": "verdict", "verdict": "remove", "t": 0.5, "runId": RUN, "collisionId": "c1", "event": {"t": 0.5, "type": "speech", "text": "person at 12 in 7", "trackId": 4}}
    parts, stat = stage.lab_review_rows(er, cs, {"rec1": [ann, {"kind": "note"}, {**ann, "runId": "gone00000000"}]})
    assert stat["annotations"] == 2 and stat["runsUsed"] == 1 and stat["skippedNoRun"] == 1 and stat["matched"] == 1
    a = parts[0]
    assert list(a["fold"]) == ["lab:rec1"] and a["rSpeak"].tolist() == [0] and a["rBeep"].tolist() == [-1] and a["track"].tolist() == [4]


def test_retrain_writes_a_stamped_file(run_dir: Path, release: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    doc, events = _hazards()
    cdir = run_dir / "collisions" / "c1"
    (cdir / "hazards.json").write_text(json.dumps(doc))
    (cdir / "events.json").write_text(json.dumps({"events": events}))
    fx = make_rows(40, 9, "review", "f9")
    fx["yDanger"][:] = 1
    fx["rBeep"] = np.where(fx["yCollision"] == 1, 0, -1).astype(np.int8)
    monkeypatch.setattr(stage, "fixture_rows", lambda er, tmp: fx)
    ann = {"kind": "verdict", "verdict": "remove", "t": 0.5, "runId": RUN, "collisionId": "c1", "event": {"t": 0.5, "type": "speech", "text": "person at 12 in 7", "trackId": 4}}
    seen: list[float] = []
    out = stage.retrain({"rec1": [ann]}, report=seen.append)
    assert seen[-1] == 1.0 and out["rows"]["labReviewRows"] == 1 and out["rows"]["total"] == int((fx["yDanger"] == 1).sum()) + 1
    f = Path(out["weights"])
    assert f.name == f"Decision-{out['stamp']}.pt" and f.exists() and f.parent == tmp_path / "labdecision"
    from engine.decision import load_head

    h = load_head(f)
    assert h.meta["kind"] == "retrain" and h.meta["stamp"] == out["stamp"] and h.thresholds == out["thresholds"]
    # the user removed every beep of the fixture rows: the retrained head beeps less on them than the base did
    assert out["inSample"]["retrained"]["beepWrongSaid"] <= out["inSample"]["base"]["beepWrongSaid"]
    assert json.loads((tmp_path / "labdecision" / "decision.json").read_text())["stamp"] == out["stamp"]
    # nothing is activated: the release is untouched
    assert load_head(release).meta["kind"] == "final"


def test_routes_retrain_and_status(run_dir: Path, release: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    fx = make_rows(30, 9, "review", "f9")
    fx["yDanger"][:] = 1
    fx["rBeep"] = np.where(fx["yCollision"] == 1, 0, -1).astype(np.int8)
    monkeypatch.setattr(stage, "fixture_rows", lambda er, tmp: fx)
    monkeypatch.setattr(reviews, "recordings_with_reviews", lambda: [])
    c = TestClient(server.app)
    r = c.post("/api/decision/retrain")
    assert r.status_code == 202 and r.json()["status"] == "running"
    for _ in range(300):
        st = c.get("/api/decision").json()
        if st["job"]["status"] != "running":
            break
        time.sleep(0.1)
    assert st["job"]["status"] == "done" and st["job"]["result"]["rows"]["total"] > 0 and st["last"]["stamp"] == st["job"]["result"]["stamp"]
    assert st["active"]["exists"] and st["base"]["replay"]


def test_retrain_without_a_base_is_404(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HACKEYE_DECISION_WEIGHTS", str(tmp_path / "none.pt"))
    r = TestClient(server.app).post("/api/decision/retrain")
    assert r.status_code == 404 and "retrain base" in r.json()["detail"]
    with pytest.raises(FileNotFoundError):
        stage.retrain({})


def test_a_second_retrain_is_refused_while_one_runs(release: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import threading

    gate = threading.Event()
    monkeypatch.setattr(stage, "retrain", lambda ann, report=None: gate.wait(5) and {"stamp": "x"})
    monkeypatch.setattr(reviews, "recordings_with_reviews", lambda: [])
    c = TestClient(server.app)
    assert c.post("/api/decision/retrain").status_code == 202
    assert c.post("/api/decision/retrain").status_code == 409
    gate.set()
    assert jobs._thread is not None
    jobs._thread.join(5)
    assert c.get("/api/decision").json()["job"]["status"] == "done"


def test_retrain_without_the_models_repo_is_503(release_files: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("HACKEYE_MODELS_REPO", str(tmp_path / "no-repo"))
    r = TestClient(server.app).post("/api/decision/retrain")
    assert r.status_code == 503 and "HackEye-Models" in r.json()["detail"]
    assert stage.status()["active"]["exists"] is True  # status still works
