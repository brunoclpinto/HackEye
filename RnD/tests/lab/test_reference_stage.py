"""lab.stages.reference (v26.4.0): the offline reference of a tiny synthetic run through a FAKE model (CPU only, tmp LAB_DIR).

Scene: a camera walks 0.7 m per keyframe along +X at 1.5 m height over a flat ground, looking horizontally. The fake model
reports it in DA3-like unitless coordinates (0.4 units per metre, a different rigid frame per window), the class grid is
surface below the horizon and object above, so the stage must recover the metric path, the heading, the camera height, the
hindsight ground and, with a Lab world map / hazards / depth next to it, the scores against them.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pytest

from engine import reference as ref_cfg
from lab import analysis, recordings
from lab.store import errors
from tests.phone_lens import PHONE_HFOV_DEG

RUN = "0123456789ab"
# The rectified view follows the production 1280x736 input x reference.outScale (portrait transposed); the work grid is half.
_S = float(ref_cfg.load_config()["outScale"])
RW_L, RH_L = 2 * round(1280 * _S / 2), 2 * round(736 * _S / 2)
WW_L, WH_L = RW_L // 2, RH_L // 2
SRC_W, SRC_H = 960, 540
UNITS_PER_M = 0.4
STEP_M = 0.7
CAM_H = 1.5
N_KF = 30  # 15 s at 2 fps -> windows [0, 24) and [6, 30)
REC = {"id": "rec1", "name": "rec1", "width": SRC_W, "height": SRC_H, "fps": 30.0, "duration": 100.0, "chapters": []}
M_H, M_W = 290, 504  # the model's own output size (DA3 keeps the 1280x736 aspect: 742x1288 at process_res 1288)
HFOV = PHONE_HFOV_DEG  # the run's resolved field of view (a pinhole: v26.6.3; the stage then caps the 100 deg view to the frame)
_LAND = ref_cfg.rect_geometry(SRC_W, SRC_H, HFOV, None, 1280, 736, float(ref_cfg.load_config()["rectLongFovDeg"]), _S)
F_PIN = (M_W / 2) / np.tan(np.radians(_LAND.long_fov_deg / 2))


def _rot(axis: tuple[float, float, float], angle: float) -> np.ndarray:
    a = np.asarray(axis, dtype=np.float64)
    a /= np.linalg.norm(a)
    k = np.array([[0, -a[2], a[1]], [a[2], 0, -a[0]], [-a[1], a[0], 0]])
    return np.eye(3) + np.sin(angle) * k + (1 - np.cos(angle)) * (k @ k)


def _window_frame(w: int) -> np.ndarray:
    m = np.eye(4)
    m[:3, :3] = _rot((1, 2, 3), 0.4 * w)
    m[:3, 3] = [3.0 * w, -2.0 * w, 1.0 * w]
    return m


class FakeReader:
    """Frame k (recording time k / 2) is a uniform grey of value k + 1 (the fake model reads the index back)."""

    def __init__(self, rec: dict[str, Any]) -> None:
        self.closed = False

    def read(self, t: float) -> tuple[float, np.ndarray] | None:
        k = int(round(t * 2))
        return t, np.full((SRC_H, SRC_W, 3), k + 1, dtype=np.uint8)

    def close(self) -> None:
        self.closed = True


class FakeModel:
    # The true pinhole of the rectified view it is handed, (f, cx, cy) at the rectified resolution; None = the landscape
    # view of the 65 deg pinhole frame. The stage back-projects with the known lens (C3), so the fake must render consistently.
    rect_k: tuple[float, float, float] | None = None

    def __init__(self) -> None:
        self.calls = 0
        self.released = False

    def infer(self, images: list[np.ndarray]) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        w = self.calls
        self.calls += 1
        off = _window_frame(w)
        r_h, r_w = images[0].shape[:2]
        m_w = M_W if r_w >= r_h else round(M_W * r_w / r_h)
        m_h = round(m_w * r_h / r_w)
        rect_k = self.rect_k if self.rect_k is not None else (_LAND.f, _LAND.cx, _LAND.cy)
        sc = m_w / r_w
        f_m, cx_m, cy_m = rect_k[0] * sc, (rect_k[1] + 0.5) * sc - 0.5, (rect_k[2] + 0.5) * sc - 0.5
        v = (np.arange(m_h) - cy_m) / f_m
        yn = np.broadcast_to(v[:, None], (m_h, m_w))
        z_m = np.where(
            yn > 1.5 / 60.0, CAM_H / np.maximum(yn, 1e-6), 60.0
        )  # ground below the horizon, a far wall above
        ext, depth = [], []
        for im in images:
            k = int(im[142, 252, 0]) - 1
            c2w_true = np.eye(4)
            c2w_true[:3, :3] = np.array(
                [[0, 0, 1], [-1, 0, 0], [0, -1, 0]], dtype=np.float64
            )  # right = -Y, down = -Z, fwd = +X
            c2w_true[:3, 3] = [STEP_M * k, 0.0, CAM_H]
            c2w = off.copy()
            scaled = c2w_true.copy()
            scaled[:3, 3] *= UNITS_PER_M
            c2w = off @ scaled
            ext.append(np.linalg.inv(c2w)[:3, :4])
            depth.append(z_m * UNITS_PER_M)
        k_m = np.array([[f_m, 0, cx_m], [0, f_m, cy_m], [0, 0, 1]])
        return (
            np.stack(ext).astype(np.float32),
            np.stack(depth).astype(np.float32),
            np.ones((len(images), m_h, m_w), np.float32),
            np.tile(k_m, (len(images), 1, 1)).astype(np.float32),
        )

    def release(self) -> None:
        self.released = True


def _names() -> list[str]:
    import worldmap

    cfg = worldmap.load_config()
    return [cfg["classes"]["surface"][0], cfg["classes"]["object"][0]]


@pytest.fixture
def run_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(analysis, "LAB_DIR", tmp_path)
    monkeypatch.setenv("HACKEYE_REFERENCE_DIR", str(tmp_path / "library"))
    monkeypatch.setattr(recordings, "get_recording", lambda rec_id: REC)
    d = tmp_path / "runs" / RUN
    (d / "collisions" / "c1").mkdir(parents=True)
    run = {
        "id": RUN,
        "request": {"recording": "rec1", "start": 0.0, "end": 15.0, "fps": 6.0, "depth": "none"},
        "status": "done",
        "srcW": SRC_W,
        "srcH": SRC_H,
        "window": {"x0": 0, "y0": 0, "w": SRC_W, "h": SRC_H},
        "inputSpec": {"w": 1280, "h": 736},
        "classNames": _names(),
        "collisions": ["c1"],
    }
    (d / "run.json").write_text(json.dumps(run))
    (d / "collisions" / "c1" / "collision.json").write_text(
        json.dumps(
            {"id": "c1", "status": "done", "overrides": {}, "resolved": {"hfovDeg": 65.0, "cameraHeightM": CAM_H}}
        )
    )
    n_g = 90
    grids = np.zeros((n_g, 135, 240), np.uint8)
    grids[:, :68] = 1  # object above the horizon, surface (class 0) below
    np.savez_compressed(d / "grids.npz", grids=grids, t=np.arange(n_g) / 6.0, index=np.arange(n_g, dtype=np.int32))
    return d


def _build(**kw: Any) -> tuple[dict[str, Any], FakeModel]:
    from lab.stages import reference

    model = FakeModel()
    doc = reference.build_reference(RUN, model_factory=lambda: model, reader_factory=FakeReader, **kw)
    return doc, model


def test_window_starts() -> None:
    from lab.stages.reference import window_starts

    assert window_starts(30, 24, 16) == [(0, 24), (6, 30)]
    assert window_starts(40, 24, 16) == [(0, 24), (16, 40)]
    assert window_starts(10, 24, 16) == [(0, 10)]
    assert window_starts(24, 24, 16) == [(0, 24)]
    with pytest.raises(RuntimeError):
        window_starts(2, 24, 16)


def test_recovers_metric_path_height_and_ground(run_dir: Path) -> None:
    doc, model = _build()
    assert model.calls == 2
    assert model.released
    assert doc["status"] == "done"
    assert doc["keyframes"] == N_KF
    assert doc["version"] == ref_cfg.load_config()["version"]
    assert doc["metrics"]["pose"]["gait"]["ok"] is None  # the fake recording has no telemetry
    assert (run_dir.parents[1] / "library" / "rec1" / "reference" / "reference.json").exists()
    assert doc["timings"]["windows"] == 2
    ref = run_dir / "reference"
    for name in ("reference.json", "track.npz", "depth.npz", "hindsight.npz", "reference.png"):
        assert (ref / name).exists(), name
    assert json.loads((ref / "reference.json").read_text())["status"] == "done"
    with np.load(ref / "track.npz") as z:
        xy, head, height = z["xy"], z["headingDeg"], z["heightM"]
        assert z["t"].shape == (N_KF,)
        assert set(z["window"].tolist()) == {0, 1}
        assert set(z["scaleSource"].tolist()) == {"plane"}
        np.testing.assert_allclose(z["scale"], 1 / UNITS_PER_M, rtol=0.03)
    assert xy.shape == (N_KF, 2)
    np.testing.assert_allclose(xy[-1], [STEP_M * (N_KF - 1), 0.0], atol=0.25)
    assert np.abs(head).max() < 2.0
    np.testing.assert_allclose(height, CAM_H, atol=0.06)
    assert doc["metrics"]["pose"]["pathM"] == pytest.approx(STEP_M * (N_KF - 1), rel=0.03)
    assert doc["metrics"]["pose"]["durationS"] == pytest.approx((N_KF - 1) / 2)
    with np.load(ref / "hindsight.npz") as z:
        kind = z["kind"]
        assert (kind == 1).sum() > 500  # the walked ground
        assert z["cellM"] == pytest.approx(0.1)
    assert cv2.imread(str(ref / "reference.png")).shape[2] == 3


def test_invalid_pixels_outside_the_frame_are_masked(run_dir: Path) -> None:
    _build()
    with np.load(run_dir / "reference" / "depth.npz") as z:
        rng = z["range"]
        assert rng.dtype == np.float16
        assert rng.shape == (N_KF, WH_L, WW_L)  # 1280x736 input x outScale (rect) x 0.5 (work grid)
        assert float(z["rectLongFovDeg"]) == pytest.approx(_LAND.long_fov_deg) and _LAND.long_fov_deg < 66.0  # capped to the 65 deg frame
        assert (int(z["outW"]), int(z["outH"])) == (WW_L, WH_L)
        assert float(z["cx"]) == pytest.approx((WW_L - 1) / 2) and float(z["cy"]) == pytest.approx((WH_L - 1) / 2)
        assert float(z["f"]) == pytest.approx((WW_L / 2) / np.tan(np.radians(_LAND.long_fov_deg / 2)))
        assert np.isnan(rng[:, 0, WW_L // 2]).all()  # the rectified top / bottom centre looks past the frame's 540 rows
        assert np.isnan(rng[:, -1, WW_L // 2]).all()
        assert np.isfinite(rng[:, round(WH_L * 140 / 184), WW_L // 2]).all()  # ground below the horizon


def test_portrait_run_recovers_path_and_height(run_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A 9:16 window of the landscape source (x0 = 0: the lens axis lies right of the window): 736x1280 input."""
    run = json.loads((run_dir / "run.json").read_text())
    win = {"x0": 0, "y0": 0, "w": 304, "h": SRC_H}  # 540 * 9 / 16 = 304
    run.update(window=win, inputSpec={"w": 736, "h": 1280}, orientation="portrait", side="left")
    (run_dir / "run.json").write_text(json.dumps(run))
    grids = np.zeros((90, 135, 240), np.uint8)
    grids[:, :68] = 1
    grids[:, :, 86:] = 255  # NO_DATA outside the window's columns (304 / 960 of 240 = 76)
    np.savez_compressed(run_dir / "grids.npz", grids=grids, t=np.arange(90) / 6.0, index=np.arange(90, dtype=np.int32))
    cfg = ref_cfg.load_config()
    g = ref_cfg.rect_geometry(SRC_W, SRC_H, 65.0, win, 736, 1280, float(cfg["rectLongFovDeg"]), _S)
    monkeypatch.setattr(FakeModel, "rect_k", (g.f, g.cx, g.cy))
    doc, model = _build()
    assert doc["status"] == "done" and model.calls == 2
    assert doc["settings"]["rect"]["outW"] == RH_L and doc["settings"]["rect"]["outH"] == RW_L
    assert doc["settings"]["work"]["outW"] == WH_L and doc["settings"]["work"]["outH"] == WW_L
    assert doc["settings"]["rect"]["cx"] > RH_L / 2 + 50  # the lens axis lies right of the left window's crop centre
    with np.load(run_dir / "reference" / "depth.npz") as z:
        assert z["range"].shape == (N_KF, WW_L, WH_L)
        assert (int(z["outW"]), int(z["outH"])) == (WH_L, WW_L)
    with np.load(run_dir / "reference" / "track.npz") as z:
        xy, height = z["xy"], z["heightM"]
    np.testing.assert_allclose(xy[-1], [STEP_M * (N_KF - 1), 0.0], atol=0.3)
    np.testing.assert_allclose(height, CAM_H, atol=0.08)


def test_scores_without_lab_artifacts_are_none_or_empty(run_dir: Path) -> None:
    doc, _ = _build()
    m = doc["metrics"]
    assert m["pose"]["gpsRatio"] is None
    assert m["pose"]["labVsRef"] is None
    assert m["pose"]["refVsGyro"] is None
    assert m["map"]["bands"] == []
    assert m["depth"]["bands"] == []


def _lab_artifacts(run_dir: Path) -> None:
    n_g = 90
    t = np.arange(n_g) / 6.0
    names = _names()
    cdir = run_dir / "collisions" / "c1"
    classes = np.full((n_g, 200, 200), 255, np.uint8)
    classes[:, 0:200, 60:140] = 0  # ground: the first 20 m, 8 m wide
    pose = np.stack(
        [np.zeros(n_g), 1.4 * t, np.zeros(n_g)], axis=1
    )  # x east, y north, heading: straight ahead at 1.4 m/s
    np.savez_compressed(
        cdir / "worldmap.npz",
        classes=classes,
        t=t,
        pose=pose,
        cellM=np.float32(0.1),
        origin=np.array([100, 200], np.int32),
    )
    hz = {
        "frames": [
            {"t": float(ti), "ego": {"headingDeg": 0.0, "gps": {"good": True, "speedMps": 1.4}, "depthScale": 1.0}}
            for ti in t
        ]
    }
    (cdir / "hazards.json").write_text(json.dumps(hz))
    np.savez_compressed(
        run_dir / "depth.npz",
        depth=np.full((n_g, 68, 120), 6.0, np.float16),
        t=t,
        units=np.array("metric"),
        anchor=np.array("plane"),
    )


def test_scores_against_the_lab_pose_map_and_depth(run_dir: Path) -> None:
    _lab_artifacts(run_dir)
    doc, _ = _build()
    p = doc["metrics"]["pose"]
    assert p["gpsRatio"] == pytest.approx(1.0, abs=0.06)
    assert p["labVsRef"]["segments"] == 1  # a 10 s segment fits only at 0 s of a 14.5 s run
    assert p["labVsRef"]["transErrM"] < 0.6
    assert p["labVsRef"]["headingErrDeg"] < 3.0
    assert p["labVsRef"]["speedRatio"] == pytest.approx(1.0, abs=0.08)
    assert p["refVsGyro"]["segments"] == 1
    assert p["refVsGyro"]["headingErrDeg"] < 3.0
    bands = doc["metrics"]["map"]["bands"]
    assert [b["band"] for b in bands] == ["0-5", "5-10", "10-15", "15-20"]
    b0 = bands[0]
    assert b0["cells"] > 100
    assert (
        b0["surfaceAgree"] is not None and b0["surfaceAgree"] > 0.8
    )  # the Lab says ground where the reference saw ground
    assert 0.0 <= b0["labUnknownShare"] <= 1.0
    d = doc["metrics"]["depth"]["bands"]
    assert [b["band"] for b in d] == ["0-5", "5-10", "10-15", "15-20"]
    assert sum(b["count"] for b in d) > 100
    assert any(b["absRelMedian"] is not None for b in d)
    reread = json.loads((run_dir / "reference" / "reference.json").read_text())
    assert reread["metrics"] == doc["metrics"]


def test_reference_json_matches_the_front_end_contract(run_dir: Path) -> None:
    _lab_artifacts(run_dir)
    doc, _ = _build()
    for key in ("status", "progress", "error", "version", "builtAt", "settings", "timings", "metrics"):
        assert key in doc
    assert isinstance(doc["timings"]["totalS"], float)
    assert {"pathM", "durationS", "gpsRatio", "labVsRef", "refVsGyro"} <= set(doc["metrics"]["pose"])
    assert {"transErrM", "headingErrDeg", "speedRatio", "segments"} == set(doc["metrics"]["pose"]["labVsRef"])
    assert {"headingErrDeg", "segments"} == set(doc["metrics"]["pose"]["refVsGyro"])
    assert {"band", "objPrecision", "objRecall", "objIoU", "surfaceAgree", "labUnknownShare", "cells"} == set(
        doc["metrics"]["map"]["bands"][0]
    )
    assert {"band", "absRelMedian", "absRelP90", "count"} == set(doc["metrics"]["depth"]["bands"][0])
    json.dumps(doc, allow_nan=False)


def test_cancel_between_windows_releases_the_model(run_dir: Path) -> None:
    from lab.stages import reference

    model = FakeModel()
    seen: list[float] = []

    def report(f: float) -> None:
        seen.append(f)
        if f > 0.4:  # after the first window (0.44)
            raise errors._Cancelled()

    with pytest.raises(errors._Cancelled):
        reference.build_reference(RUN, report=report, model_factory=lambda: model, reader_factory=FakeReader)
    assert model.released
    assert model.calls == 1
    assert not (run_dir / "reference").exists()
    assert seen == sorted(seen)


def test_model_failure_releases_and_propagates(run_dir: Path) -> None:
    from lab.stages import reference

    class Broken(FakeModel):
        def infer(self, images: list[np.ndarray]) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
            raise RuntimeError("CUDA out of memory")

    model = Broken()
    with pytest.raises(RuntimeError, match="CUDA"):
        reference.build_reference(RUN, model_factory=lambda: model, reader_factory=FakeReader)
    assert model.released


def test_needs_a_done_run_with_a_collision_run(run_dir: Path) -> None:
    from lab.stages import reference

    doc = json.loads((run_dir / "run.json").read_text())
    (run_dir / "run.json").write_text(json.dumps({**doc, "collisions": []}))
    with pytest.raises(RuntimeError, match="collision"):
        reference.build_reference(RUN, model_factory=FakeModel, reader_factory=FakeReader)
    (run_dir / "run.json").write_text(json.dumps({**doc, "status": "running"}))
    with pytest.raises(RuntimeError, match="not done"):
        reference.build_reference(RUN, model_factory=FakeModel, reader_factory=FakeReader)


def test_gait_from_iphone_sensors() -> None:
    """v26.5.2: the gait check takes the telemetry of ``sensors_for`` as it is: the iPhone host IMU has the same
    ``accl`` / ``accl_t`` keys as the phone's telemetry."""
    from lab.stages import reference as stage

    t = np.arange(0.0, 60.0, 1 / 100.0)
    accl = np.stack([9.81 + 3.0 * np.sin(2 * np.pi * 1.9 * t), 0 * t, 0 * t], axis=1)  # 1.9 Hz walking
    sens = {"accl": accl, "accl_t": t, "source": "iphone", "imu": {"host": True, "camera": "host"}}
    cfg = ref_cfg.load_config()
    g = stage.gait_from_sensors(sens, 0.0, 60.0, 60.0 * 1.9 * 0.46 * 1.78 / 2.0 * 2.0, 60.0, 1.78, 1.35, cfg)
    assert g["ok"] is not None and abs(float(g["cadenceHz"]) - 1.9) < 0.15
