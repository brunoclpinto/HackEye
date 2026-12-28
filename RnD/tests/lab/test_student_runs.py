"""The perception student in Lab runs (v26.4.3 S1): selectable seg model + depth variants, one forward per frame, range -> z."""

from __future__ import annotations

import json
import math
import sys
import types
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pytest
import torch

from engine.student import labels, model
from lab import analysis, recordings
from tests.phone_lens import PHONE_HFOV_DEG

RUN = "0123456789ab"
W, H, N = 128, 96, 4


class _Yolo:
    """Stands in for ``models.SegmentationModel``: every cell is class 1."""

    def __init__(self, *args: Any) -> None:
        self.args = args

    def predict_class_grid(self, letterboxed: Any, dst_w: int, dst_h: int) -> Any:
        return np.ones((dst_h, dst_w), np.uint8)


@pytest.fixture
def tiny(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """A lab dir, a 4-frame video, a tiny student checkpoint behind the cache, and a forward counter."""
    from engine.infer import student as runner
    from lab.stages import models as stage_models

    video = tmp_path / "v.avi"
    vw = cv2.VideoWriter(str(video), cv2.VideoWriter_fourcc(*"MJPG"), 4.0, (W, H))
    for i in range(N):
        img = np.full((H, W, 3), 60 + 30 * i, np.uint8)
        img[20:60, 30 + 10 * i : 70 + 10 * i] = (200, 40, 40)
        vw.write(img)
    vw.release()
    rec = {
        "id": "rec1", "name": "rec1", "duration": 1.0, "width": W, "height": H, "fps": 4.0, "headerDefaults": {"hfovDeg": PHONE_HFOV_DEG},
        "chapters": [{"file": str(video), "start": 0.0, "duration": 1.0, "frames": N}],
    }
    monkeypatch.setattr(recordings, "get_recording", lambda i: rec if i == "rec1" else None)
    monkeypatch.setattr(analysis, "LAB_DIR", tmp_path)
    monkeypatch.setattr(recordings, "LAB_DIR", tmp_path)
    monkeypatch.setattr(analysis, "_active", {})
    torch.manual_seed(0)
    weights = tmp_path / "Student-tiny.pt"
    model.save_weights(model.Student(model.make_tiny_base(5)), str(weights))
    monkeypatch.setattr(runner, "load_base", lambda path: model.make_tiny_base(5))  # no 100 MB base checkpoint in a test
    monkeypatch.setattr(runner.safety_mapping, "select_mapping", lambda names: Path("tiny.json"))
    monkeypatch.setattr(stage_models._ModelCache, "_torch_device", staticmethod(lambda d: torch.device("cpu")))
    monkeypatch.setenv("HACKEYE_STUDENT_WEIGHTS", str(weights))
    monkeypatch.setitem(sys.modules, "models", types.SimpleNamespace(SegmentationModel=_Yolo))
    forwards = [0]
    real = model.Student.forward

    def counted(self: Any, x: Any) -> Any:
        forwards[0] += 1
        return real(self, x)

    monkeypatch.setattr(model.Student, "forward", counted)
    return {"dir": tmp_path, "weights": str(weights), "forwards": forwards}


def _run(t: dict[str, Any], seg: str, depth: str) -> tuple[dict[str, Any], Any]:
    from lab.stages import inference
    from lab.stages.models import _ModelCache

    d = t["dir"] / "runs" / RUN
    d.mkdir(parents=True, exist_ok=True)
    request = {"recording": "rec1", "start": 0, "end": 1, "fps": 4, "model": seg, "profile": "default", "depth": depth}
    (d / "run.json").write_text(
        json.dumps({"id": RUN, "request": request, "status": "queued", "device": "cpu", "createdAt": "2026-11-29T10:00:00Z"})
    )
    cache = _ModelCache()
    inference._run_job(RUN, cache)
    return json.loads((d / "run.json").read_text()), cache


def test_request_validator_accepts_the_student_variants(tiny: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(analysis, "MODEL_DIRS", [(tiny["dir"], "*.pt")])
    assert "Student-tiny.pt" in [m["name"] for m in analysis.list_models()]  # the release file is listed like any model
    for v in ("student", "student-plane"):
        req = {"recording": "rec1", "start": 0, "end": 1, "fps": 4, "model": tiny["weights"], "depth": v}
        assert analysis._normalise_request(req)["depth"] == v


@pytest.mark.parametrize(("variant", "anchor"), [("student", "none"), ("student-plane", "plane")])
def test_student_seg_and_depth_run_one_forward_per_frame(tiny: dict[str, Any], variant: str, anchor: str) -> None:
    doc, cache = _run(tiny, tiny["weights"], variant)
    assert doc["status"] == "done" and doc["frameCount"] == N
    assert tiny["forwards"][0] == N  # one forward per frame, seg and depth share it
    assert cache.depth_model is cache.model  # one copy of the network
    out = tiny["dir"] / "runs" / RUN
    with np.load(out / "grids.npz") as g:
        assert g["grids"].shape[0] == N
    with np.load(out / "depth.npz") as z:
        assert z["depth"].shape == (N, 68, 120) and z["depth"].dtype == np.float16
        assert str(z["kind"]) == "range" and str(z["units"]) == "metric" and str(z["anchor"]) == anchor
        assert bool(np.isfinite(z["depth"]).all()) and float(z["depth"].min()) > 0.1
        assert float(z["depth"].mean()) == pytest.approx(8.0, abs=1.0)  # the tiny head starts at about 8 m
    assert doc["depth"] == variant and doc["depthUnits"] == "metric" and doc["depthMsPerFrame"] == 0.0
    assert doc["msPerFrame"] > 0


def test_yolo_seg_with_student_depth(tiny: dict[str, Any]) -> None:
    (tiny["dir"] / "yolo.pt").write_text("x")
    doc, cache = _run(tiny, str(tiny["dir"] / "yolo.pt"), "student")
    assert doc["status"] == "done" and isinstance(cache.model, _Yolo)
    assert tiny["forwards"][0] == N  # the student runs once per frame, for depth only
    assert doc["depthMsPerFrame"] > 0
    with np.load(tiny["dir"] / "runs" / RUN / "depth.npz") as z:
        assert str(z["kind"]) == "range" and str(z["anchor"]) == "none"
    with np.load(tiny["dir"] / "runs" / RUN / "grids.npz") as g:
        assert set(np.unique(g["grids"]).tolist()) <= {1, 255}


def test_older_depth_models_write_no_kind(tiny: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    class _Depth:
        def __init__(self, *a: Any) -> None: ...
        def predict(self, rgb: Any) -> Any:
            return np.full((50, 80), 3.0, np.float32), "metric"

    monkeypatch.setitem(sys.modules, "depth", types.SimpleNamespace(DepthModel=_Depth))
    (tiny["dir"] / "yolo.pt").write_text("x")
    doc, _ = _run(tiny, str(tiny["dir"] / "yolo.pt"), "unidepth-v2-s")
    assert doc["status"] == "done"
    with np.load(tiny["dir"] / "runs" / RUN / "depth.npz") as z:
        assert sorted(z.files) == ["anchor", "depth", "t", "units"]


def test_student_checkpoint_detection(tiny: dict[str, Any]) -> None:
    from lab.stages.models import _is_student

    assert _is_student(tiny["weights"])
    other = tiny["dir"] / "Student-fake.pt"
    torch.save({"weights": 1}, other)
    plain = tiny["dir"] / "Yolo-x.pt"
    torch.save({"state": 1, "depthWidth": 64}, plain)  # right keys, wrong name
    assert not _is_student(str(other)) and not _is_student(str(plain))


def test_collision_load_converts_range_to_z(tiny: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    import collision

    out = tiny["dir"] / "runs" / RUN
    out.mkdir(parents=True)
    (out / "run.json").write_text(
        json.dumps({
            "id": RUN, "request": {"recording": "rec1", "depth": "student"}, "status": "done", "classNames": ["a"],
            "srcW": 1920, "srcH": 1080, "createdAt": "2026-11-29T10:00:00Z",
        })
    )
    np.savez(out / "grids.npz", grids=np.zeros((2, 135, 240), np.uint8), t=np.arange(2.0), index=np.arange(2))
    rng = np.full((2, 68, 120), 5.0, np.float16)
    np.savez(out / "depth.npz", depth=rng, t=np.arange(2.0), units=np.array("metric"), anchor=np.array("none"), kind=np.array("range"))
    seen: list[dict[str, Any]] = []
    real = collision.run_collision

    def run(*a: Any, **k: Any) -> Any:
        seen.append(k["depth"])
        return real(*a, **k)

    monkeypatch.setattr(collision, "run_collision", run)
    analysis.collision_pass(RUN, {}, "")
    d = seen[0]["depth"]
    hfov = PHONE_HFOV_DEG  # the recording header (stub) field of view
    expected = labels.range_to_z(rng, 1920, 1080, float(hfov))
    assert d.shape == (2, 68, 120) and d.dtype == np.float16
    assert np.array_equal(d, expected.astype(np.float16))
    assert float(d[0, 34, 60]) == pytest.approx(5.0, rel=0.01)  # centre keeps its value
    xn = (7.5 + 0.5 - 960.0) * math.tan(math.radians(float(hfov) / 2)) / 960.0  # the edge cell's pinhole ray (cell centre sx = 7.5)
    assert float(d[0, 34, 0]) == pytest.approx(5.0 / math.sqrt(1.0 + xn * xn), rel=2e-3)  # an off-axis cell is divided by its secant
    assert seen[0]["anchor"] == "none" and seen[0]["units"] == "metric"


def test_collision_load_leaves_z_depth_alone(tiny: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    import collision

    out = tiny["dir"] / "runs" / RUN
    out.mkdir(parents=True)
    (out / "run.json").write_text(
        json.dumps({"id": RUN, "request": {"recording": "rec1", "depth": "unidepth-v2-s"}, "status": "done", "classNames": ["a"],
                    "srcW": 1920, "srcH": 1080, "createdAt": "2026-11-29T10:00:00Z"})
    )
    np.savez(out / "grids.npz", grids=np.zeros((2, 135, 240), np.uint8), t=np.arange(2.0), index=np.arange(2))
    z0 = np.full((2, 68, 120), 5.0, np.float16)
    np.savez(out / "depth.npz", depth=z0, t=np.arange(2.0), units=np.array("metric"), anchor=np.array("none"))
    seen: list[Any] = []
    real = collision.run_collision
    monkeypatch.setattr(collision, "run_collision", lambda *a, **k: (seen.append(k["depth"]), real(*a, **k))[1])
    analysis.collision_pass(RUN, {}, "")
    assert np.array_equal(seen[0]["depth"], z0)


def test_worldmap_load_converts_range_to_z(tiny: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    """Opus review: the worldmap stage reads depth.npz too, so a range-kind run reaches the map as z like the pass."""
    import worldmap

    from lab.stages import collision as stage_collision

    out = tiny["dir"] / "runs" / RUN
    out.mkdir(parents=True)
    (out / "run.json").write_text(
        json.dumps({
            "id": RUN, "request": {"recording": "rec1", "depth": "student"}, "status": "done", "classNames": ["a"],
            "srcW": 1920, "srcH": 1080, "createdAt": "2026-11-29T10:00:00Z",
        })
    )
    np.savez(out / "grids.npz", grids=np.zeros((2, 135, 240), np.uint8), t=np.arange(2.0), index=np.arange(2))
    rng = np.full((2, 68, 120), 5.0, np.float16)
    np.savez(out / "depth.npz", depth=rng, t=np.arange(2.0), units=np.array("metric"), anchor=np.array("none"), kind=np.array("range"))
    cdoc = analysis.collision_pass(RUN, {}, "")
    seen: list[Any] = []
    real = worldmap.build
    monkeypatch.setattr(worldmap, "build", lambda *a, **k: (seen.append(a[6]), real(*a, **k))[1])
    stage_collision._build_worldmap(RUN, cdoc["id"])
    hfov = PHONE_HFOV_DEG
    assert seen and np.array_equal(seen[0]["depth"], labels.range_to_z(rng, 1920, 1080, hfov).astype(np.float16))
