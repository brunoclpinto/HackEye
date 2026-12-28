"""HKM26.1 phone depth variants (v26.5.19): geometry, metres scale, cond, the DepthModel interface, the Lab camera inputs."""
import math
import os
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from tests.phone_lens import PHONE_HFOV_DEG
import torch

import depth
from engine.infer.depth import hkm

REPO = Path(os.environ.get("HACKEYE_MODELS_REPO", "/hackeye-models-repo"))
WEIGHTS = Path(os.environ.get("HACKEYE_HKM_DEPTH_WEIGHTS", hkm.DEFAULT_WEIGHTS))
needs_model = pytest.mark.skipif(
    not ((REPO / "learned/depth/student.py").is_file() and WEIGHTS.is_file()),
    reason="HackEye-Models repo / HKM depth weights not mounted",
)


def test_input_size_and_prepare():
    assert hkm.input_size(1920, 1080) == (640, 352) and hkm.input_size(1080, 1920) == (352, 640)
    assert hkm.prepare_input(np.zeros((1080, 1920, 3), np.uint8)).shape == (352, 640, 3)
    assert hkm.prepare_input(np.zeros((1920, 1080, 3), np.uint8)).shape == (640, 352, 3)


def test_canonical_scale_uses_the_input_scaled_focal():
    # 1920x1080 source, fx = fy = 1500: sx = 640/1920, sy = 352/1080 -> f = 0.5 (500 + 488.89) = 494.44
    s = hkm.canonical_scale(1500.0, 1500.0, (1920, 1080))
    assert s == pytest.approx(0.5 * (500.0 + 1500.0 * 352 / 1080) / 300.0)
    assert hkm.canonical_scale(3000.0, 3000.0, (1920, 1080)) == pytest.approx(2 * s)
    assert hkm.hfov_focal(1920, 90.0) == pytest.approx(960.0)


class _Mod:
    COND_DIM = 4
    HEIGHT_REF_M = 1.4

    @staticmethod
    def cond_features(h: float, p: float) -> torch.Tensor:
        return torch.tensor([h, p, 0.0, 0.0])


def _fake(out_value: float, seen: dict[str, Any]) -> hkm.HkmDepth:
    m = hkm.HkmDepth.__new__(hkm.HkmDepth)
    m.mod, m.device = _Mod, torch.device("cpu")

    def net(x: torch.Tensor, cond: torch.Tensor) -> torch.Tensor:
        seen.update(x=x.shape, cond=cond.clone())
        return torch.full((1, 1, x.shape[2] // 4, x.shape[3] // 4), out_value)

    m.net = net  # type: ignore[assignment]
    return m


def test_predict_metres_and_cond_cases():
    seen: dict[str, Any] = {}
    m = _fake(math.log(2.0), seen)  # canonical depth 2
    rgb = np.zeros((1080, 1920, 3), np.uint8)
    z = m.predict(rgb, 1500.0, 1500.0, 1.3, 12.0)
    assert z.shape == (88, 160) and z.dtype == np.float32
    assert float(z[0, 0]) == pytest.approx(2.0 * hkm.canonical_scale(1500.0, 1500.0, (1920, 1080)), rel=1e-5)
    assert seen["x"] == (1, 3, 352, 640) and np.allclose(seen["cond"].numpy(), [[1.3, 12.0, 0.0, 0.0]])
    m.predict(rgb, 1500.0, 1500.0)  # no height and no pitch: the zero vector
    assert seen["cond"].tolist() == [[0.0, 0.0, 0.0, 0.0]]
    m.predict(rgb, 1500.0, 1500.0, 1.3, None)  # IMU dropped: known height, pitch 0
    assert np.allclose(seen["cond"].numpy(), [[1.3, 0.0, 0.0, 0.0]])
    zp = m.predict(np.zeros((1920, 1080, 3), np.uint8), 1500.0, 1500.0)
    assert zp.shape == (160, 88) and seen["x"] == (1, 3, 640, 352)


def test_depthmodel_interface():
    for v in ("hkm",):
        dm = depth.DepthModel.__new__(depth.DepthModel)
        dm.variant = v
        dm.hkm = _fake(0.0, {})
        rgb = np.zeros((90, 160, 3), np.uint8)
        with pytest.raises(ValueError, match="focal length"):
            dm.predict(rgb)
        d, units = dm.predict(rgb, fx=300.0, fy=300.0, height_m=1.3, pitch_deg=5.0)
        assert units == "metric" and d.shape == (88, 160)
    with pytest.raises(FileNotFoundError, match="HKM depth weights"):
        os.environ["HACKEYE_HKM_DEPTH_WEIGHTS"] = "/nonexistent.pt"
        try:
            depth.DepthModel(None, "hkm")
        finally:
            os.environ.pop("HACKEYE_HKM_DEPTH_WEIGHTS")


def test_other_variants_ignore_the_new_kwargs():
    import types

    net = np.full((1, 4, 6), 3.0, np.float16)
    dm = depth.DepthModel.__new__(depth.DepthModel)
    dm.variant = "da3-small"
    dm.model = types.SimpleNamespace(inference=lambda imgs, process_res: types.SimpleNamespace(depth=net))
    d, units = dm.predict(np.zeros((10, 12, 3), np.uint8), fx=1.0, fy=1.0, height_m=1.3, pitch_deg=2.0)
    assert units == "relative" and d.shape == (4, 6)


@needs_model
def test_real_model_loads_and_scales_with_focal_and_cond():
    m = hkm.HkmDepth(torch.device("cpu"))
    rng = np.random.default_rng(0)
    rgb = rng.integers(0, 255, (270, 480, 3), dtype=np.uint8)
    z = m.predict(rgb, 400.0, 400.0, 1.1, 5.0)
    assert z.shape == (88, 160) and np.isfinite(z).all() and (z > 0).all()
    z2 = m.predict(rgb, 800.0, 800.0, 1.1, 5.0)
    assert np.allclose(z2, 2.0 * z, rtol=1e-4)  # metres = canonical x f / 300, linear in the focal length
    z_cond = m.predict(rgb, 400.0, 400.0, 1.1, 5.0)
    z_zero = m.predict(rgb, 400.0, 400.0)
    assert np.array_equal(z, z_cond) and not np.allclose(z, z_zero)  # the cond is read, and deterministic


def _rec() -> dict[str, Any]:
    return {"id": "r1", "width": 4000, "height": 2250, "telemetry": "x.jsonl"}


def test_hkm_camera_k_height_and_pitch(monkeypatch):
    from engine.egosignals import imu
    from lab import recordings
    from lab.stages import depthcond

    t = np.arange(0.0, 4.0, 0.1)
    sens = {
        "lens": {"fx": 1500.0, "fy": 1500.0, "cx": 960.0, "cy": 540.0, "w": 1920, "h": 1080},
        "frame_t": np.array([0.0, 1.0, 2.0]),
        "frame_K": np.array([[1500.0, 1500.0, 0, 0], [1600.0, 1610.0, 0, 0], [1700.0, 1700.0, 0, 0]]),
        "grav": np.stack([np.cos(np.radians(10)) * np.ones_like(t), np.zeros_like(t), np.sin(np.radians(10)) * np.ones_like(t)], 1),
        "grav_t": t,
    }
    monkeypatch.setattr(recordings, "sensors_for", lambda rid: sens)
    monkeypatch.setattr(recordings, "get_recording", lambda rid: {"id": rid, "headerDefaults": {"hfovDeg": PHONE_HFOV_DEG}})
    cam = depthcond.HkmCamera(_rec())
    a = cam.at(0.9)  # nearest K = frame 1, scaled 4000 / 1920
    assert a["fx"] == pytest.approx(1600.0 * 4000 / 1920) and a["fy"] == pytest.approx(1610.0 * 4000 / 1920)
    assert cam.k_source == "frame_K" and cam.pitch_source == "grav"
    up = float(np.interp(0.9, *imu.gravity_angles_device(sens, {"accelUpAxis": 0, "accelRightAxis": 1, "accelForwardAxis": 2, "pitchSign": -1.0, "rollSign": -1.0})[:2]))
    assert a["pitch_deg"] == pytest.approx(-up, abs=0.2)  # the model's pitch is down = +, the engine's is up = +
    assert a["height_m"] == pytest.approx(cam.height_m) and 0.5 < cam.height_m < 2.5
    z = depthcond.HkmCamera(_rec(), "zeros")  # IMU dropped: pitch None (zero cond), K and height unchanged
    assert z.at(0.9)["pitch_deg"] is None and z.at(0.9)["fx"] == a["fx"] and z.pitch_source == "zeros"
    monkeypatch.setattr(recordings, "sensors_for", lambda rid: None)  # no telemetry: pinhole from the hfov
    g = depthcond.HkmCamera({"id": "r1", "width": 1920, "height": 1080}).at(1.0)
    assert g["pitch_deg"] is None and g["fx"] > 0 and g["fx"] == g["fy"]
