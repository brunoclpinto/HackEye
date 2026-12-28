"""v26.6.0: ``CausalRunner`` -- ``ready``, the crops, the stitch, the skipped frames, the setup mode."""

from __future__ import annotations

import copy

import numpy as np
import pytest

import collision as col
from engine.pipeline.live import CausalRunner, crop_motion, crop_sensors, ready, setup_mode
from tests.test_collision import CONFIG, NAMES, SETTINGS, base_grid, motion

FPS = 6.0


def _sensors(t_end: float, gyro_hz: float = 100.0, accl_hz: float = 60.0) -> dict:
    g, a = np.arange(0, t_end, 1 / gyro_hz), np.arange(0, t_end, 1 / accl_hz)
    return {
        "gyro_t": g,
        "gyro": np.zeros((len(g), 3)),
        "accl_t": a,
        "accl": np.zeros((len(a), 3)),
        "lens": "kept",
        "frame_t": np.arange(3.0),
    }


def test_config_keys_and_missing_key_means_whole():
    e = col.load_config()["ego"]
    assert (e["setup"], e["setupWindowS"], e["setupSensorMarginS"], e["setupSensorLeadS"]) == (
        "causal",
        30.0,
        6.0,
        0.10,
    )
    assert setup_mode({"ego": {}}, motion(2)) == "whole"
    assert setup_mode({"ego": {"setup": "causal"}}, motion(2)) == "causal"
    assert setup_mode({"ego": {"setup": "causal"}}, None) == "whole"
    assert setup_mode({"ego": {"setup": "causal", "poseSource": "fused"}}, motion(2)) == "whole"
    with pytest.raises(ValueError):
        setup_mode({"ego": {"setup": "later"}}, motion(2))


def test_ready_needs_two_motion_samples_and_the_imu_counts():
    m = {"t": np.array([10.0, 10.1])}
    assert not ready(None, None) and not ready({"t": np.array([1.0])}, None)
    assert not ready(m, None) and not ready(m, {"lens": 1})  # v26.6.4: no gyro / accl arrays: never ready (``NoImuError`` from setup)
    assert not ready(m, {**_sensors(20.0), "gyro_t": np.arange(10.0, 11.0, 0.01)})  # only 100 gyro samples in [4, 16]
    s = _sensors(20.0, 100, 60)
    assert ready(m, s)
    assert not ready(m, crop_sensors(s, 0.0, 4.5))  # 0.5 s of samples in [4, 16]: too few


def test_crop_slices_by_time_and_keeps_the_flags():
    s = _sensors(10.0)
    c = crop_sensors(s, 2.0, 3.0)
    assert c["gyro_t"].min() >= 2.0 and c["gyro_t"].max() <= 3.0 and len(c["gyro"]) == len(c["gyro_t"])
    assert c["lens"] == "kept" and len(c["frame_t"]) == 3
    m = motion(5.0)
    mc = crop_motion(m, 1.0, 2.0)
    assert mc["t"][0] >= 1.0 and mc["t"][-1] <= 2.0 and len(mc["dx"]) == len(mc["t"]) == len(mc["dy"])


def _grids(n: int) -> np.ndarray:
    return np.stack([base_grid()] * n)


def test_run_skips_warmup_frames_and_stitches_the_heading():
    n = 60
    times = np.arange(n) / FPS + 5.0  # the frames start after the motion track began
    mot = motion(20.0, turn=(8.0, 12.0, 40.0))
    mot["t"] = mot["t"] + 0.0
    cfg = copy.deepcopy(CONFIG)
    cfg["ego"]["setup"] = "causal"
    cfg["ego"]["setupWindowS"] = 3.0  # force the crop
    doc_c, ev_c = col.run_collision(_grids(n), times, NAMES, cfg, SETTINGS, mot)
    cfg_w = copy.deepcopy(cfg)
    cfg_w["ego"]["setup"] = "whole"
    doc_w, _ = col.run_collision(_grids(n), times, NAMES, cfg_w, SETTINGS, mot)
    assert "egoSetup" not in doc_w["settings"]
    assert doc_c["settings"]["egoSetup"] == {"mode": "causal", "warmupFrames": 0}
    assert [f["index"] for f in doc_c["frames"]] == list(range(n))
    hc = [f["ego"]["headingDeg"] for f in doc_c["frames"]]
    hw = [f["ego"]["headingDeg"] for f in doc_w["frames"]]
    assert np.allclose(hc, hw, atol=0.2), (hc[-5:], hw[-5:])


def test_frames_before_ready_are_not_run():
    times = np.arange(30) / FPS
    mot = motion(10.0)
    mot["t"] = mot["t"] + 2.0  # the first motion sample is at t = 2
    cfg = copy.deepcopy(CONFIG)
    cfg["ego"]["setup"] = "causal"
    runner = CausalRunner()
    doc, ev = runner.run(_grids(30), times, NAMES, cfg, SETTINGS, mot)
    i0 = runner.first_frame
    assert i0 > 0 and doc["settings"]["egoSetup"]["warmupFrames"] == i0
    assert [f["index"] for f in doc["frames"]] == list(range(30))
    assert all(f.get("skipped") and f["hazards"] == [] for f in doc["frames"][:i0]) and not any(
        f.get("skipped") for f in doc["frames"][i0:]
    )
    assert doc["frames"][0]["t"] == round(float(times[0]), 4)
    # a placeholder is well formed: the keys of a real frame (those every frame has), empty
    real = doc["frames"][i0]
    for f in doc["frames"][:i0]:
        assert set(real) - {"faceEdgeLines", "depthCorrection"} <= set(f), set(real) - set(f)
        assert f.get("worldTracks", []) == [] and f.get("corridor") is None
    assert all(e["t"] >= times[i0] for e in ev["events"])
    assert len(runner.refresh_ms) == 30 - i0 - 1


def test_never_ready_falls_back_to_the_whole_run():
    times = np.arange(10) / FPS
    mot = {"t": np.array([0.0]), "dx": np.zeros(1), "dy": np.zeros(1)}
    cfg = copy.deepcopy(CONFIG)
    cfg["ego"]["setup"] = "causal"
    doc, _ = col.run_collision(_grids(10), times, NAMES, cfg, SETTINGS, mot)
    assert len(doc["frames"]) == 10 and "egoSetup" not in doc["settings"]


def test_sensor_cutoff_input_is_checked():
    cfg = copy.deepcopy(CONFIG)
    cfg["ego"]["setup"] = "causal"
    with pytest.raises(ValueError):
        col.run_collision(
            _grids(10), np.arange(10) / FPS, NAMES, cfg, SETTINGS, motion(5.0), sensor_cutoff_t=np.zeros(3)
        )


def test_spectrum_with_hoisted_constants_is_bit_identical_to_polyfit():
    from engine.egosignals import cadence

    def old(seg: np.ndarray, dt: float, pad: int = 4) -> tuple[np.ndarray, np.ndarray]:
        n = len(seg)
        x = seg - np.polyval(np.polyfit(np.arange(n), seg, 1), np.arange(n))
        x = x * np.hanning(n)
        return np.fft.rfftfreq(pad * n, dt), np.abs(np.fft.rfft(x, pad * n)) ** 2

    rng = np.random.RandomState(1)
    for n in (8, 17, 96, 120):
        for _ in range(20):
            seg = rng.randn(n) * rng.choice([1e-3, 1.0, 50.0]) + rng.randn() * 3
            a, b = old(seg, 1 / 30.0), cadence.spectrum(seg, 1 / 30.0)
            assert np.array_equal(a[0], b[0]) and np.array_equal(a[1], b[1])
