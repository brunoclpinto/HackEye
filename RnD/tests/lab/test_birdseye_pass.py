"""lab.stages.birdseye + routes (v26.4.5, S2): the refiner layer of a collision run with a TINY untrained model (CPU only).

The synthetic world map is the one of the reference-stage tests plus the layers the refiner reads; the weights file is a
small random U-Net saved by ``engine.birdseye.net``."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pytest
import torch
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))

from engine.birdseye import net as bm  # noqa: E402

from lab import analysis, collisions, server  # noqa: E402
from tests.lab.test_reference_stage import RUN, _build, _lab_artifacts  # noqa: E402
from tests.lab.test_reference_stage import run_dir as _stage_run_dir  # noqa: E402

run_dir = _stage_run_dir  # the stage tests' fixture: tmp LAB_DIR + tmp library + the synthetic run

N = 90


def _add_layers(run_dir: Path) -> Path:
    """The synthetic world map gets the conf / surface / object layers (object blocks 6-8 m ahead, from frame 30 on)."""
    cdir = run_dir / "collisions" / "c1"
    with np.load(cdir / "worldmap.npz") as z:
        wm = {k: z[k] for k in z.files}
    classes = wm["classes"].copy()
    classes[30:, 60:100, 70:90] = 1  # class 1 = the object class of the synthetic names
    surface = np.where(classes == 0, 0, 255).astype(np.uint8)
    obj = np.where(classes == 1, 1, 255).astype(np.uint8)
    conf = np.where(classes != 255, 200, 0).astype(np.uint8)
    wm.update(classes=classes, surface=surface, object=obj, conf=conf)
    np.savez_compressed(cdir / "worldmap.npz", **wm)
    return cdir


@pytest.fixture
def weights(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    torch.manual_seed(0)
    net = bm.BirdsEyeNet(widths=(6, 8, 10, 12))
    path = tmp_path / "BirdsEye-test.pt"
    bm.save_checkpoint(path, net, {"bands": list(bm.BANDS_M), "tauKnown": [0.4] * 4, "tauObj": [0.5] * 4})
    monkeypatch.setenv("HACKEYE_BIRDSEYE_WEIGHTS", str(path))
    return path


@pytest.fixture
def lab(run_dir: Path, weights: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    _lab_artifacts(run_dir)
    _build()
    monkeypatch.setattr(collisions, "_job", None)
    return _add_layers(run_dir)


@pytest.fixture
def client() -> TestClient:
    return TestClient(server.app)


def test_pass_writes_birdseye_npz(lab: Path) -> None:
    res = analysis.birdseye_pass(RUN, "c1")
    assert res["frames"] == N and res["weights"] == "BirdsEye-test.pt" and res["msMean"] > 0
    with np.load(lab / "birdseye.npz") as z:
        assert z["kind"].shape == (N, 200, 200) and z["kind"].dtype == np.uint8
        assert z["pObject"].shape == z["pKnown"].shape == (N, 200, 200)
        assert set(np.unique(z["kind"]).tolist()) <= {1, 2, 255}
        assert np.array_equal(z["t"], np.arange(N) / 6.0)
    assert not (lab / "birdseye.tmp.npz").exists()


def test_pass_is_causal_and_repeatable(lab: Path) -> None:
    analysis.birdseye_pass(RUN, "c1")
    with np.load(lab / "birdseye.npz") as z:
        first = z["kind"][:40].copy()
    with np.load(lab / "worldmap.npz") as z:  # change only the future: frames 40 on
        wm = {k: z[k] for k in z.files}
    wm["classes"][40:] = 255
    wm["conf"][40:] = 0
    np.savez_compressed(lab / "worldmap.npz", **wm)
    analysis.birdseye_pass(RUN, "c1")
    with np.load(lab / "birdseye.npz") as z:
        again = z["kind"][:40]
    assert np.array_equal(first, again)


def test_missing_inputs(lab: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HACKEYE_BIRDSEYE_WEIGHTS", str(lab / "nope.pt"))
    with pytest.raises(FileNotFoundError, match="weights"):
        analysis.birdseye_pass(RUN, "c1")
    monkeypatch.undo()
    (lab / "worldmap.npz").unlink()
    with pytest.raises(FileNotFoundError):
        analysis.birdseye_pass(RUN, "c1")


def test_phase_is_a_no_op_without_weights_and_never_raises(lab: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HACKEYE_BIRDSEYE_WEIGHTS", str(lab / "nope.pt"))
    analysis.birdseye_phase(RUN, "c1")
    assert not (lab / "birdseye.npz").exists()
    monkeypatch.undo()
    monkeypatch.setattr(analysis, "birdseye_pass", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    analysis.birdseye_phase(RUN, "c1")  # logged, not raised


def test_the_job_phase_runs_after_the_world_map_pass(lab: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[Any, ...]] = []
    monkeypatch.setattr(analysis, "collision_pass", lambda run_id, overrides, label, job=None: None)
    monkeypatch.setattr(analysis, "worldmap_pass", lambda run_id, cid=None, job=None: calls.append(("worldmap", cid)))
    monkeypatch.setattr(analysis, "birdseye_phase", lambda run_id, cid, job=None: calls.append(("birdseye", cid)))
    job = collisions.Job(RUN, "c1")
    collisions._run_job(job, {}, "")
    assert calls == [("worldmap", "c1"), ("birdseye", "c1")]


def test_routes(lab: Path, client: TestClient) -> None:
    assert client.get(f"/api/runs/{RUN}/birdseye").json() == {"exists": False, "collision": "c1", "weightsAvailable": True}
    assert client.get(f"/api/runs/{RUN}/worldmap/birdseye/0.png").status_code == 404
    r = client.post(f"/api/runs/{RUN}/birdseye?collision=c1")
    assert r.status_code == 200 and r.json()["frames"] == N
    meta = client.get(f"/api/runs/{RUN}/birdseye").json()
    assert meta["exists"] and meta["frames"] == N and meta["weights"] == "BirdsEye-test.pt" and meta["builtAt"]
    png = client.get(f"/api/runs/{RUN}/worldmap/birdseye/50.png?collision=c1")
    assert png.status_code == 200 and png.headers["content-type"] == "image/png"
    img = cv2.imdecode(np.frombuffer(png.content, np.uint8), cv2.IMREAD_UNCHANGED)
    assert img.shape == (200, 200, 4)
    with np.load(lab / "birdseye.npz") as z:
        kind = z["kind"][50]
    assert np.array_equal(img[..., 3] > 0, kind != 255)  # alpha = known
    assert set(np.unique(img[..., 2][kind != 255]).tolist()) <= {1, 2}  # R = kind (cv2 reads BGRA)
    assert client.get(f"/api/runs/{RUN}/worldmap/birdseye/{N}.png").status_code == 404
    assert client.get(f"/api/runs/{RUN}/worldmap/birdseye/-1.png").status_code == 404


def test_rebuild_without_weights_is_a_404(lab: Path, client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HACKEYE_BIRDSEYE_WEIGHTS", str(lab / "nope.pt"))
    assert client.post(f"/api/runs/{RUN}/birdseye").status_code == 404
    assert client.get(f"/api/runs/{RUN}/birdseye").json()["weightsAvailable"] is False


def test_map_refined_appears_only_with_the_layer_and_scores_it(lab: Path, run_dir: Path) -> None:
    from lab.stages import reference

    first = reference.score_against_library(RUN, "c1")
    assert "mapRefined" not in first["metrics"]
    # a layer equal to the online kinds scores exactly like the online map
    with np.load(lab / "worldmap.npz") as z:
        classes = z["classes"]
    kind = np.where(classes == 255, 255, np.where(classes == 0, 1, 2)).astype(np.uint8)
    np.savez_compressed(lab / "birdseye.npz", kind=kind, t=np.arange(N) / 6.0)
    same = reference.score_against_library(RUN, "c1")["metrics"]
    assert same["mapRefined"] == same["map"] and same["map"]["bands"]
    # an all-unknown layer scores unknown everywhere, same band rows
    np.savez_compressed(lab / "birdseye.npz", kind=np.full_like(kind, 255), t=np.arange(N) / 6.0)
    empty = reference.score_against_library(RUN, "c1")["metrics"]
    assert [b["band"] for b in empty["mapRefined"]["bands"]] == [b["band"] for b in empty["map"]["bands"]]
    assert all(b["labUnknownShare"] == 1.0 for b in empty["mapRefined"]["bands"] if b["labUnknownShare"] is not None)
    # a layer with a different frame count is ignored
    np.savez_compressed(lab / "birdseye.npz", kind=kind[:5], t=np.arange(5) / 6.0)
    assert "mapRefined" not in reference.score_against_library(RUN, "c1")["metrics"]
    json.dumps(same, allow_nan=False)


def test_reference_score_tool_prints_the_refined_rows() -> None:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
    import reference_score

    band = {"band": "0-5", "objPrecision": 0.5, "objRecall": 0.4, "objIoU": 0.3, "surfaceAgree": 0.9, "labUnknownShare": 0.1, "cells": 9}
    res = {
        "runId": "r", "recording": "rec", "cid": "c1", "referenceRunId": "x", "depthKind": "z",
        "metrics": {
            "depth": {"bands": []}, "map": {"bands": [band]}, "mapRefined": {"bands": [{**band, "objIoU": 0.45}]},
            "pose": {"labVsRef": None},
        },
    }
    text = reference_score.table(res)
    assert "mapRefined" in text and "0.450" in text and "0.300" in text
