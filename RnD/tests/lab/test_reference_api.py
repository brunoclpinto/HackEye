"""Reference endpoints and the reference job's conflict rules (v26.4.0). The build itself is mocked: no model, no GPU."""

from __future__ import annotations

import json
import queue
import threading
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from lab import analysis, collisions, recordings, server
from lab.store import errors

RUN = "0123456789ab"
REC = {"id": "rec1", "duration": 100.0, "width": 320, "height": 180, "fps": 10.0, "chapters": [], "name": "rec1"}
PNG = b"\x89PNG\r\n\x1a\nfake"


@pytest.fixture
def lab(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    from lab.jobs import reference as jref

    monkeypatch.setattr(analysis, "LAB_DIR", tmp_path)
    monkeypatch.setattr(recordings, "LAB_DIR", tmp_path)
    monkeypatch.setattr(analysis, "_active", {})
    monkeypatch.setattr(analysis, "_cancel_flags", {})
    monkeypatch.setattr(analysis, "_jobs", queue.Queue())
    monkeypatch.setattr(analysis, "_busy", None)
    monkeypatch.setattr(analysis, "_maintenance", False)
    monkeypatch.setattr(analysis, "_ensure_worker", lambda: None)
    monkeypatch.setattr(collisions, "_job", None)
    monkeypatch.setattr(jref, "_job", None)
    d = tmp_path / "runs" / RUN
    (d / "collisions" / "c1").mkdir(parents=True)
    run = {
        "id": RUN,
        "request": {"recording": "rec1", "start": 0.0, "end": 10.0, "fps": 6.0},
        "status": "done",
        "collisions": ["c1"],
    }
    (d / "run.json").write_text(json.dumps(run))
    (d / "collisions" / "c1" / "collision.json").write_text(json.dumps({"id": "c1", "status": "done"}))
    return d


@pytest.fixture
def client() -> TestClient:
    return TestClient(server.app)


def _set_run(lab: Path, **fields: Any) -> None:
    doc = json.loads((lab / "run.json").read_text())
    doc.update(fields)
    (lab / "run.json").write_text(json.dumps(doc))


# ---- endpoints (job mocked) -----------------------------------------------------------------------------------------------------


def test_post_starts_the_job_and_returns_202(lab: Path, client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from lab.jobs import reference as jref

    calls: list[str] = []

    def fake_start(run_id: str, model_factory: Any = None) -> dict[str, Any]:
        calls.append(run_id)
        return {"runId": run_id, "status": "running", "progress": 0.0}

    monkeypatch.setattr(jref, "start_job", fake_start)
    r = client.post(f"/api/runs/{RUN}/reference")
    assert r.status_code == 202
    assert r.json()["status"] == "running"
    assert calls == [RUN]


def test_post_conflicts_and_unknown_run(lab: Path, client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from lab.jobs import reference as jref

    def busy(run_id: str, model_factory: Any = None) -> dict[str, Any]:
        raise errors.RunConflict("An analysis is running; wait for it to finish")

    monkeypatch.setattr(jref, "start_job", busy)
    r = client.post(f"/api/runs/{RUN}/reference")
    assert r.status_code == 409
    assert "analysis" in r.json()["detail"]

    def bad(run_id: str, model_factory: Any = None) -> dict[str, Any]:
        raise errors.RunError("nope")

    monkeypatch.setattr(jref, "start_job", bad)
    assert client.post(f"/api/runs/{RUN}/reference").status_code == 422
    assert client.post("/api/runs/ffffffffffff/reference").status_code == 404
    _set_run(lab, status="running")
    assert client.post(f"/api/runs/{RUN}/reference").status_code == 409


def test_get_missing_done_and_interrupted(lab: Path, client: TestClient) -> None:
    r = client.get(f"/api/runs/{RUN}/reference")
    assert r.status_code == 404
    assert r.json() == {"status": "missing"}
    doc = {"status": "done", "progress": 1.0, "builtAt": "2026-11-28T10:00:00Z", "metrics": {"pose": {}}}
    (lab / "reference").mkdir()
    (lab / "reference" / "reference.json").write_text(json.dumps(doc))
    r = client.get(f"/api/runs/{RUN}/reference")
    assert r.status_code == 200
    assert r.json() == doc
    (lab / "reference" / "reference.json").write_text(json.dumps({"status": "running", "progress": 0.3}))
    got = client.get(f"/api/runs/{RUN}/reference").json()  # no live job: the Lab restarted mid-build
    assert got["status"] == "error" and "interrupted" in got["error"]
    assert client.get("/api/runs/ffffffffffff/reference").status_code == 404


def test_delete_cancels_the_running_job(lab: Path, client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from lab.jobs import reference as jref

    assert client.delete(f"/api/runs/{RUN}/reference/job").status_code == 409
    asked: list[str | None] = []
    monkeypatch.setattr(jref, "cancel_job", lambda run_id=None: asked.append(run_id) or True)
    r = client.delete(f"/api/runs/{RUN}/reference/job")
    assert r.status_code == 200
    assert asked == [RUN]


def test_png_is_served_with_the_cache_header(lab: Path, client: TestClient) -> None:
    assert client.get(f"/api/runs/{RUN}/reference/png").status_code == 404
    (lab / "reference").mkdir()
    (lab / "reference" / "reference.png").write_bytes(PNG)
    r = client.get(f"/api/runs/{RUN}/reference/png?v=123")
    assert r.status_code == 200
    assert r.headers["content-type"] == "image/png"
    assert r.headers["cache-control"] == "max-age=86400"
    assert r.content == PNG


# ---- the real job with a mocked build -------------------------------------------------------------------------------------------


def _patch_build(monkeypatch: pytest.MonkeyPatch, fn: Any) -> None:
    from lab.stages import reference as stage

    monkeypatch.setattr(stage, "build_reference", fn)


def _wait(job: Any) -> None:
    assert job.thread is not None
    job.thread.join(10)
    assert not job.thread.is_alive()


def test_start_job_runs_in_a_thread_and_the_stage_writes_the_done_document(
    lab: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from lab.jobs import reference as jref
    from lab.stages import reference as stage

    seen: list[float] = []

    def build(run_id: str, report: Any = None, model_factory: Any = None) -> dict[str, Any]:
        report(0.5)
        seen.append(0.5)
        doc = {"status": "done", "progress": 1.0, "metrics": {}}
        stage.reference_dir(run_id).mkdir(parents=True, exist_ok=True)
        stage.doc_path(run_id).write_text(json.dumps(doc))
        return doc

    _patch_build(monkeypatch, build)
    doc = jref.start_job(RUN)
    assert doc["status"] == "running" and doc["runId"] == RUN
    job = jref._job
    assert job is not None and job.thread is not None and job.thread.name == f"reference-{RUN}" and job.thread.daemon
    _wait(job)
    assert not jref.job_active()
    assert json.loads((lab / "reference" / "reference.json").read_text())["status"] == "done"
    assert seen == [0.5]


def test_start_job_wipes_the_previous_reference_first(lab: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from lab.jobs import reference as jref

    (lab / "reference").mkdir()
    (lab / "reference" / "reference.png").write_bytes(PNG)
    gate = threading.Event()
    _patch_build(monkeypatch, lambda run_id, report=None, model_factory=None: gate.wait(10))
    jref.start_job(RUN)
    try:
        assert not (lab / "reference" / "reference.png").exists()
        assert json.loads((lab / "reference" / "reference.json").read_text())["status"] == "running"
    finally:
        gate.set()
        assert jref._job is not None
        _wait(jref._job)


def test_cancel_leaves_a_cancelled_document(lab: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from lab.jobs import reference as jref

    started = threading.Event()

    def build(run_id: str, report: Any = None, model_factory: Any = None) -> None:
        started.set()
        for _ in range(500):
            report(0.2)
            threading.Event().wait(0.01)

    _patch_build(monkeypatch, build)
    jref.start_job(RUN)
    assert started.wait(5)
    assert jref.cancel_job("ffffffffffff") is False
    assert jref.cancel_job(RUN) is True
    assert jref._job is not None
    _wait(jref._job)
    doc = json.loads((lab / "reference" / "reference.json").read_text())
    assert doc["status"] == "cancelled" and doc["error"] is None
    assert jref.cancel_job(RUN) is False


def test_failure_leaves_an_error_document(lab: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from lab.jobs import reference as jref

    def build(run_id: str, report: Any = None, model_factory: Any = None) -> None:
        raise RuntimeError("No ground plane in the first window (12 inlier points)")

    _patch_build(monkeypatch, build)
    jref.start_job(RUN)
    assert jref._job is not None
    _wait(jref._job)
    doc = json.loads((lab / "reference" / "reference.json").read_text())
    assert doc["status"] == "error"
    assert "ground plane" in doc["error"]


# ---- conflict rules -------------------------------------------------------------------------------------------------------------


def test_start_is_refused_while_a_reference_job_runs(lab: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from lab.jobs import reference as jref

    gate = threading.Event()
    _patch_build(monkeypatch, lambda run_id, report=None, model_factory=None: gate.wait(10))
    jref.start_job(RUN)
    try:
        assert jref.job_active() and jref.active_run() == RUN
        with pytest.raises(errors.RunConflict, match="already running"):
            jref.start_job(RUN)
    finally:
        gate.set()
        assert jref._job is not None
        _wait(jref._job)


def test_start_is_refused_while_an_analysis_or_a_collision_job_runs(lab: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from lab.jobs import reference as jref

    _patch_build(monkeypatch, lambda run_id, report=None, model_factory=None: None)
    monkeypatch.setattr(analysis, "_active", {"aaaaaaaaaaaa": {"status": "running", "request": {"recording": "x"}}})
    with pytest.raises(errors.RunConflict, match="analysis is running"):
        jref.start_job(RUN)
    monkeypatch.setattr(analysis, "_active", {})
    gate = threading.Event()
    job = collisions.Job(RUN, "c2")
    job.thread = threading.Thread(target=gate.wait, args=(10,), daemon=True)
    job.thread.start()
    monkeypatch.setattr(collisions, "_job", job)
    try:
        with pytest.raises(errors.RunConflict, match="collision re-run"):
            jref.start_job(RUN)
    finally:
        gate.set()
        job.thread.join(5)
    assert not jref.job_active()


def test_start_needs_a_done_run_with_a_collision_run(lab: Path) -> None:
    from lab.jobs import reference as jref

    with pytest.raises(errors.RunError):
        jref.start_job("ffffffffffff")
    _set_run(lab, status="running")
    with pytest.raises(errors.RunConflict, match="not done"):
        jref.start_job(RUN)
    _set_run(lab, status="done", collisions=[])
    with pytest.raises(errors.RunConflict, match="no collision run"):
        jref.start_job(RUN)
    assert not jref_active()


def jref_active() -> bool:
    from lab.jobs import reference as jref

    return jref.job_active()


def test_submit_run_and_collision_start_are_refused_while_a_reference_job_runs(
    lab: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from lab.jobs import reference as jref

    gate = threading.Event()
    _patch_build(monkeypatch, lambda run_id, report=None, model_factory=None: gate.wait(10))
    monkeypatch.setattr(
        analysis,
        "_normalise_request",
        lambda req: {"recording": "rec1", "start": 0, "end": 10, "model": "m.pt", "profile": "default", "fps": 6.0},
    )
    monkeypatch.setattr(analysis, "_run_id", lambda r: "00000000000a")
    jref.start_job(RUN)
    try:
        with pytest.raises(analysis.RunConflict, match="reference build"):
            analysis.submit_run({})
        assert analysis._active == {}
        with pytest.raises(collisions.CollisionError, match="reference build") as exc:
            collisions.start_job(RUN, {}, "")
        assert exc.value.status == 409
        assert analysis.is_idle() is False
        assert analysis.wait_idle(0.05) is False
        analysis.cancel_all()  # the version wipe cancels it too
        assert jref._job is not None and jref._job.cancel.is_set()
    finally:
        gate.set()
        assert jref._job is not None
        _wait(jref._job)
    assert analysis.is_idle() is True
