"""The reference library (v26.4.1): /api/references listing, png, review, the reviews export and the stage's copy."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from lab import analysis, recordings, server
from lab.stages import reference as stage

PNG = b"\x89PNG\r\n\x1a\nfake"


def _doc(rec: str, *, gps: float | None = 1.0, gait_ok: bool | None = True, anchored: int = 9, windows: int = 10) -> dict[str, Any]:
    gait: dict[str, Any] = (
        {"cadenceHz": 1.9, "walkingShare": 0.9, "stepM": 0.8, "expectedStepM": 0.82, "ratio": 0.98, "ok": True,
         "impliedCameraHeightM": 1.4}
        if gait_ok
        else ({"cadenceHz": 1.9, "walkingShare": 0.9, "stepM": 1.2, "expectedStepM": 0.82, "ratio": 1.5, "ok": False,
               "impliedCameraHeightM": 0.9} if gait_ok is False else {"ok": None, "reason": "no accelerometer"})
    )
    return {
        "status": "done",
        "runId": "abc" + rec[-1],
        "version": "v26.4.1",
        "builtAt": "2026-11-28T10:00:00Z",
        "settings": {"srcW": 1920, "srcH": 1080},
        "metrics": {
            "pose": {"pathM": 100.0, "durationS": 60.0, "gpsRatio": gps, "gait": gait,
                     "refVsGyro": {"headingErrDeg": 1.5, "segments": 3}, "labVsRef": {"speedRatio": 1.04}},
            "chain": {"windows": windows, "anchored": anchored},
        },
    }


def _make(lib: Path, rec: str, **kw: Any) -> None:
    d = lib / rec
    (d / "reference").mkdir(parents=True)
    (d / "reference" / "reference.json").write_text(json.dumps(_doc(rec, **kw)))
    (d / "reference" / "reference.png").write_bytes(PNG)
    (d / "run.json").write_text(json.dumps({"id": "abc", "request": {"recording": rec, "start": 0.0, "end": 60.0}}))


@pytest.fixture
def lib(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    d = tmp_path / "lib"
    d.mkdir()
    monkeypatch.setenv("HACKEYE_REFERENCE_DIR", str(d))
    monkeypatch.setattr(analysis, "LAB_DIR", tmp_path / "lab")
    monkeypatch.setattr(recordings, "LAB_DIR", tmp_path / "lab")
    return d


@pytest.fixture
def client() -> TestClient:
    return TestClient(server.app)


def test_missing_library_is_empty(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, client: TestClient) -> None:
    monkeypatch.setenv("HACKEYE_REFERENCE_DIR", str(tmp_path / "nope"))
    r = client.get("/api/references")
    assert r.status_code == 200
    assert r.json() == []


def test_listing_fields_sorted_and_flags(lib: Path, client: TestClient) -> None:
    _make(lib, "B-0002", gps=0.85, gait_ok=False, anchored=5, windows=10)
    _make(lib, "A-0001")
    _make(lib, "C-0003", gps=None, gait_ok=None)
    (lib / "stray.log").write_text("x")
    (lib / "Empty-0004").mkdir()
    rows = client.get("/api/references").json()
    assert [r["recording"] for r in rows] == ["A-0001", "B-0002", "C-0003"]
    a, b, c = rows
    assert a["flags"] == []
    assert a["range"] == [0.0, 60.0]
    assert a["source"] == {"w": 1920, "h": 1080}
    assert a["version"] == "v26.4.1"
    assert a["builtAt"] == "2026-11-28T10:00:00Z"
    assert a["pose"] == {"pathM": 100.0, "durationS": 60.0, "gpsRatio": 1.0, "refVsGyroDeg": 1.5, "labSpeedRatio": 1.04}
    assert a["chain"] == {"anchored": 9, "windows": 10}
    assert a["gait"]["ok"] is True
    assert a["review"] is None
    assert set(b["flags"]) == {"gps", "gait", "anchor"}
    assert c["flags"] == []  # unknown gps / gait never flag
    assert c["gait"] == {"ok": None, "reason": "no accelerometer"}


def test_png(lib: Path, client: TestClient) -> None:
    _make(lib, "A-0001")
    r = client.get("/api/references/A-0001/png")
    assert r.status_code == 200
    assert r.content == PNG
    assert client.get("/api/references/Nope/png").status_code == 404


def test_review_roundtrip_and_validation(lib: Path, client: TestClient) -> None:
    _make(lib, "A-0001")
    assert client.get("/api/references/A-0001/review").status_code == 404
    body = {"verdict": "usable", "badRanges": [[10, 20.5]], "note": "wall drifts"}
    r = client.put("/api/references/A-0001/review", json=body)
    assert r.status_code == 200
    saved = r.json()
    assert saved["verdict"] == "usable" and saved["badRanges"] == [[10.0, 20.5]] and saved["note"] == "wall drifts"
    assert saved["updatedAt"].endswith("Z")
    assert client.get("/api/references/A-0001/review").json() == saved
    assert json.loads((lib / "A-0001" / "review.json").read_text()) == saved
    assert client.get("/api/references").json()[0]["review"] == saved
    assert client.put("/api/references/A-0001/review", json={"verdict": None, "badRanges": [], "note": ""}).status_code == 200
    for bad in (
        {"verdict": "great", "badRanges": [], "note": ""},
        {"verdict": "bad", "badRanges": [[20, 20]], "note": ""},
        {"verdict": "bad", "badRanges": [[30, 10]], "note": ""},
        {"verdict": "bad", "badRanges": [[50, 70]], "note": ""},
        {"verdict": "bad", "badRanges": [[-1, 5]], "note": ""},
        {"verdict": "bad", "badRanges": [["a", 5]], "note": ""},
    ):
        assert client.put("/api/references/A-0001/review", json=bad).status_code == 422, bad
    assert client.put("/api/references/Nope/review", json=body).status_code == 404


def test_path_traversal_rejected(lib: Path, client: TestClient) -> None:
    _make(lib, "A-0001")
    (lib.parent / "secret").mkdir()
    for rec in ("..", "%2e%2e", "..%2fsecret", "a%2f..%2f..%2fsecret"):
        for suffix in ("png", "review"):
            assert client.get(f"/api/references/{rec}/{suffix}").status_code in (404, 422)
        assert client.put(f"/api/references/{rec}/review", json={"verdict": None, "badRanges": [], "note": ""}).status_code in (404, 422)


def test_export_includes_reference_reviews(lib: Path, client: TestClient) -> None:
    _make(lib, "A-0001")
    _make(lib, "B-0002")
    assert "referenceReviews" not in client.get("/api/reviews/export").json()
    client.put("/api/references/A-0001/review", json={"verdict": "good", "badRanges": [], "note": "ok"})
    out = client.get("/api/reviews/export").json()
    assert list(out["referenceReviews"]) == ["A-0001"]
    assert out["referenceReviews"]["A-0001"]["verdict"] == "good"
    assert "notes" in out and "issues" in out


def test_library_copy_keeps_the_review(lib: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    runs_dir = tmp_path / "runs" / "abc"
    (runs_dir / "reference").mkdir(parents=True)
    (runs_dir / "reference" / "reference.json").write_text(json.dumps(_doc("A-0001")))
    (runs_dir / "reference" / "reference.png").write_bytes(b"new")
    (runs_dir / "run.json").write_text("{}")
    (runs_dir / "collisions" / "c1").mkdir(parents=True)
    (runs_dir / "collisions" / "c1" / "collision.json").write_text("{}")
    monkeypatch.setattr(stage.runs, "run_dir", lambda _rid: runs_dir)
    _make(lib, "A-0001")
    (lib / "A-0001" / "review.json").write_text('{"verdict": "good"}')
    (lib / "A-0001" / "reference" / "old.npz").write_bytes(b"old")
    stage.copy_to_library("abc", "A-0001")
    d = lib / "A-0001"
    assert (d / "review.json").read_text() == '{"verdict": "good"}'
    assert (d / "reference" / "reference.png").read_bytes() == b"new"
    assert not (d / "reference" / "old.npz").exists()
    assert (d / "run.json").exists() and (d / "collision.json").exists()


def test_library_copy_failure_is_logged_not_raised(lib: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(stage.runs, "run_dir", lambda _rid: tmp_path / "missing")
    stage.copy_to_library("abc", "A-0001")  # no raise
