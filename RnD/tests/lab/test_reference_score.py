"""lab.stages.reference.score_against_library (v26.4.3): a run scored against the reference stored in the library.

Reuses the tiny synthetic scene of test_reference_stage (fake model, CPU only, tmp LAB_DIR and tmp library): a build
copies its reference to the library; scoring the same run against that copy must give the build's own numbers."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient

from engine import reference as ref
from engine.student.labels import source_plane
from lab import server
from tests.lab.test_reference_stage import RUN, _build, _lab_artifacts
from tests.lab.test_reference_stage import run_dir as _stage_run_dir

run_dir = _stage_run_dir  # the stage tests' fixture: tmp LAB_DIR + tmp library + the synthetic run


def _no_bias(depth: dict[str, Any]) -> dict[str, Any]:
    return {"bands": [{k: v for k, v in b.items() if k != "biasMedian"} for b in depth["bands"]]}


def _score(cid: str | None = None) -> dict[str, Any]:
    from lab.stages import reference

    return reference.score_against_library(RUN, cid)


def test_own_reference_gives_the_builds_numbers(run_dir: Path) -> None:
    _lab_artifacts(run_dir)
    doc, _ = _build()
    got = _score()
    m = doc["metrics"]
    assert got["metrics"]["map"] == m["map"]
    assert _no_bias(got["metrics"]["depth"]) == m["depth"]  # the build's document has no biasMedian
    assert all("biasMedian" in b for b in got["metrics"]["depth"]["bands"] + got["metrics"]["depthRange"]["bands"])
    assert got["metrics"]["pose"] == {"labVsRef": m["pose"]["labVsRef"]}
    assert m["depth"]["bands"] and m["map"]["bands"] and m["pose"]["labVsRef"]["segments"] == 1
    assert (got["recording"], got["runId"], got["cid"], got["referenceRunId"]) == ("rec1", RUN, "c1", RUN)
    assert got["depthKind"] == "z"
    assert json.loads((run_dir / "reference-score.json").read_text()) == got
    json.dumps(got, allow_nan=False)


def test_default_cid_is_the_latest_usable_and_unknown_is_an_error(run_dir: Path) -> None:
    _lab_artifacts(run_dir)
    _build()
    assert _score("c1")["cid"] == "c1"
    with pytest.raises(RuntimeError, match="c9"):
        _score("c9")


def test_keyframes_outside_the_runs_range_are_skipped(run_dir: Path) -> None:
    _lab_artifacts(run_dir)
    _build()
    full = _score()
    run = json.loads((run_dir / "run.json").read_text())
    run["request"]["end"] = 8.0
    (run_dir / "run.json").write_text(json.dumps(run))
    part = _score()
    n_full = sum(b["count"] for b in full["metrics"]["depth"]["bands"])
    n_part = sum(b["count"] for b in part["metrics"]["depth"]["bands"])
    assert 0 < n_part < n_full
    assert part["metrics"]["pose"]["labVsRef"]["segments"] == 0  # no 10 s segment inside 8 s


def _range_depth_from_reference(run_dir: Path, kind: str | None, as_z: bool = False) -> None:
    """A Lab depth map equal to the stored reference range on the Lab's grid (so a right comparison scores 0)."""
    lib = run_dir.parents[1] / "library" / "rec1" / "reference"
    with np.load(lib / "depth.npz") as z:
        rng = z["range"]
        wg = ref.RectGeom(int(z["outW"]), int(z["outH"]), float(z["f"]), float(z["cx"]), float(z["cy"]), 100.0)
    with np.load(run_dir / "depth.npz") as z:
        t, old = z["t"], z["depth"]
    dh, dw = old.shape[1:]
    rows, cols, inside = ref.grid_to_rect_geom(960, 540, 118.0, wg, dw, dh)
    t_kf = np.load(lib / "track.npz")["t"]
    near = np.abs(t[:, None] - t_kf[None, :]).argmin(axis=1)
    depth = np.where(inside, rng[near][:, rows, cols], np.nan)
    if as_z:  # the z-depth of the same rays: range / secant of the cell's source ray
        sx = (np.arange(dw) + 0.5) * 960 / dw - 0.5
        sy = (np.arange(dh) + 0.5) * 540 / dh - 0.5
        px, py, _ = source_plane(np.broadcast_to(sx[None, :], (dh, dw)), np.broadcast_to(sy[:, None], (dh, dw)), 960, 540, 118.0)
        depth = depth / np.sqrt(1.0 + px * px + py * py)
    depth = depth.astype(np.float16)
    extra = {} if kind is None else {"kind": np.array(kind)}
    np.savez_compressed(run_dir / "depth.npz", depth=depth, t=t, units=np.array("metric"), anchor=np.array("none"), **extra)


def test_range_kind_is_compared_to_the_reference_range_directly(run_dir: Path) -> None:
    _lab_artifacts(run_dir)
    _build()
    _range_depth_from_reference(run_dir, "range")
    got = _score()
    assert got["depthKind"] == "range"
    bands = [b for b in got["metrics"]["depth"]["bands"] if b["count"]]
    assert bands
    # an exact range map: no secant is applied a second time, so the error is the float16 rounding at most
    assert all(b["absRelMedian"] < 0.002 for b in bands)
    # the build's z rule compares the same numbers the same way
    _range_depth_from_reference(run_dir, None)
    z = _score()
    assert z["depthKind"] == "z"
    assert z["metrics"]["depth"]["bands"] == got["metrics"]["depth"]["bands"]


def test_range_kind_has_identical_depth_and_depth_range(run_dir: Path) -> None:
    _lab_artifacts(run_dir)
    _build()
    _range_depth_from_reference(run_dir, "range")
    m = _score()["metrics"]
    assert m["depthRange"] == m["depth"]
    assert all(abs(b["biasMedian"]) < 0.002 for b in m["depth"]["bands"] if b["count"])


def test_z_kind_depth_range_corrects_the_secant(run_dir: Path) -> None:
    _lab_artifacts(run_dir)
    _build()
    _range_depth_from_reference(run_dir, None, as_z=True)  # a perfect z-depth of the reference rays
    got = _score()
    assert got["depthKind"] == "z"
    pop = [(d, r) for d, r in zip(got["metrics"]["depth"]["bands"], got["metrics"]["depthRange"]["bands"], strict=True) if d["count"]]
    assert pop
    for plain, corrected in pop:
        assert corrected["absRelMedian"] < 0.003 and abs(corrected["biasMedian"]) < 0.003  # secant undone
        assert plain["absRelP90"] > corrected["absRelP90"] + 0.01  # the build's rule penalises off-axis cells
        assert plain["biasMedian"] <= 0.0  # z below range


def test_relative_depth_has_no_depth_score(run_dir: Path) -> None:
    _lab_artifacts(run_dir)
    _build()
    with np.load(run_dir / "depth.npz") as z:
        np.savez_compressed(run_dir / "depth.npz", depth=z["depth"], t=z["t"], units=np.array("relative"))
    assert _score()["metrics"]["depth"]["bands"] == []


def test_no_library_copy_raises(run_dir: Path) -> None:
    from lab.stages import reference

    with pytest.raises(reference.NoLibraryReference):
        _score()


def test_endpoint_returns_the_score_and_404_without_library(run_dir: Path) -> None:
    client = TestClient(server.app)
    r = client.get(f"/api/runs/{RUN}/reference/score")
    assert r.status_code == 404
    _lab_artifacts(run_dir)
    doc, _ = _build()
    r = client.get(f"/api/runs/{RUN}/reference/score", params={"cid": "c1"})
    assert r.status_code == 200
    body = r.json()
    assert body["metrics"]["map"] == doc["metrics"]["map"] and body["cid"] == "c1"
    assert client.get(f"/api/runs/{RUN}/reference/score", params={"cid": "c9"}).status_code == 404
    assert client.get("/api/runs/ffffffffffff/reference/score").status_code == 404
