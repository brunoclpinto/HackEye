"""Opt-in real-model test of the offline reference (v26.4.0): HACKEYE_GPU_TESTS=1 (needs the GPU, /base-models/depth-anything/DA3-BASE and
a finished Lab run of Chest-center-0004 with its c1 under /debug/lab/runs).

    docker compose -f tools/check.compose.yaml -f tools/check.gpu.compose.yaml run --rm --no-deps -T --entrypoint python check \
      -m pytest -rsxX -v tests/test_reference_gpu.py

Runs the first 6 s of such a run (12 keyframes = one window) through DA3-BASE in a temporary copy of the run folder: the Lab's own
``runs/<id>/reference/`` is not touched. HACKEYE_GPU_REFERENCE_RUN picks a run id. Run only while the GPU is idle."""

import json
import os
from pathlib import Path

import numpy as np
import pytest

pytestmark = pytest.mark.skipif(os.environ.get("HACKEYE_GPU_TESTS") != "1", reason="set HACKEYE_GPU_TESTS=1")

RECORDING = os.environ.get("HACKEYE_GPU_RECORDING", "Chest-center-0004.MP4").rsplit(".", 1)[0]


def _find_done_run() -> str | None:
    from lab import analysis

    root = Path(analysis.LAB_DIR) / "runs"
    wanted = os.environ.get("HACKEYE_GPU_REFERENCE_RUN")
    for d in sorted(root.glob("*/run.json")) if root.is_dir() else []:
        doc = json.loads(d.read_text())
        if wanted and doc["id"] != wanted:
            continue
        if (
            doc.get("status") == "done"
            and doc["request"]["recording"] == RECORDING
            and doc.get("collisions")
            and (d.parent / "grids.npz").exists()
        ):
            return str(doc["id"])
    return None


def test_reference_on_6s_of_chest_center_0004(tmp_path, monkeypatch):
    from lab import analysis
    from lab.stages import reference

    run_id = _find_done_run()
    if run_id is None:
        pytest.skip(
            f"no finished Lab run of {RECORDING} with a collision run under {analysis.LAB_DIR}/runs (build one first)"
        )
    src = Path(analysis.LAB_DIR) / "runs" / run_id
    dst = tmp_path / "runs" / run_id
    dst.mkdir(parents=True)
    run = json.loads((src / "run.json").read_text())
    run["request"]["end"] = float(run["request"]["start"]) + 6.0
    (dst / "run.json").write_text(json.dumps(run))
    for name in ("grids.npz", "depth.npz", "collisions"):
        if (src / name).exists():
            (dst / name).symlink_to(src / name)
    monkeypatch.setattr(analysis, "LAB_DIR", tmp_path)

    progress: list[float] = []
    doc = reference.build_reference(run_id, report=progress.append)

    assert doc["status"] == "done"
    assert doc["keyframes"] == 12
    assert progress == sorted(progress) and progress[-1] <= 1.0
    out = dst / "reference"
    for name in ("reference.json", "track.npz", "depth.npz", "hindsight.npz", "reference.png"):
        assert (out / name).exists(), name
    cam_h = doc["settings"]["cameraHeightM"]
    with np.load(out / "track.npz") as z:
        height, heading, xy = z["heightM"], z["headingDeg"], z["xy"]
        assert set(z["scaleSource"].tolist()) == {"plane"}
    # a walk: metres, not unitless; the camera stays about its calibrated height above the fitted ground, heading roughly constant
    path = doc["metrics"]["pose"]["pathM"]
    assert 2.0 < path < 14.0, f"6 s of walking gave {path} m"
    assert abs(float(np.median(height)) - cam_h) < 0.25 * cam_h
    assert np.abs(heading - np.median(heading)).max() < 25.0
    assert xy[-1, 0] > 0.5 * path  # mostly straight ahead along the first forward direction
    with np.load(out / "hindsight.npz") as z:
        assert (z["kind"] == 1).sum() > 300
    print(f"\nreference 6 s: path {path} m, timings {doc['timings']}, metrics {json.dumps(doc['metrics'])[:600]}")
