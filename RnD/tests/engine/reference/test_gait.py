"""engine.reference.gait: accelerometer cadence and the step-length check of the reference path (v26.4.1)."""

from __future__ import annotations

import numpy as np
import numpy.typing as npt

from engine import reference as ref

FS = 200.0
F64 = npt.NDArray[np.float64]


def _walk(cadence: float, seconds: float = 60.0, amp: float = 3.0, seed: int = 0) -> tuple[F64, F64]:
    rng = np.random.default_rng(seed)
    t = np.arange(0, seconds, 1 / FS, dtype=np.float64)
    up = 9.81 + amp * np.sin(2 * np.pi * cadence * t) + 0.3 * rng.standard_normal(len(t))
    accl = np.stack([up, 0.5 * rng.standard_normal(len(t)), 0.5 * rng.standard_normal(len(t))], axis=1)
    return accl, t


def test_cadence_of_a_synthetic_walk() -> None:
    accl, t = _walk(1.9)
    hz, share = ref.cadence(accl, t, 20.0, (1.2, 2.6), 3.0)
    assert hz is not None
    assert abs(hz - 1.9) < 0.05
    assert share > 0.9


def test_noise_has_no_cadence() -> None:
    rng = np.random.default_rng(1)
    t = np.arange(0, 60.0, 1 / FS, dtype=np.float64)
    accl = 9.81 + 0.5 * rng.standard_normal((len(t), 3))
    hz, share = ref.cadence(accl, t, 20.0, (1.2, 2.6), 3.0)
    assert hz is None
    assert share == 0.0


def test_too_short_signal_has_no_cadence() -> None:
    accl, t = _walk(1.9, seconds=5.0)
    assert ref.cadence(accl, t, 20.0, (1.2, 2.6), 3.0)[0] is None


def _check(path_m: float, **kw: float | None) -> dict[str, object]:
    args: dict[str, float | None] = {
        "duration_s": 100.0,
        "cadence_hz": 2.0,
        "walking_share": 1.0,
        "user_height_m": 1.78,
        "step_per_height": 0.46,
        "camera_height_m": 1.37,
    }
    args.update(kw)
    return ref.gait_check(path_m, ok_ratio=(0.8, 1.2), **args)  # type: ignore[arg-type]


def test_gait_check_ok_at_the_expected_step() -> None:
    expected = 0.46 * 1.78
    out = _check(expected * 2.0 * 100.0)
    assert out["ok"] is True
    assert abs(out["ratio"] - 1.0) < 1e-3  # type: ignore[operator]
    assert abs(out["stepM"] - expected) < 1e-2  # type: ignore[operator]
    assert out["cadenceHz"] == 2.0


def test_gait_check_flags_a_scale_error() -> None:
    expected = 0.46 * 1.78
    out = _check(expected * 1.5 * 2.0 * 100.0)
    assert out["ok"] is False
    assert abs(out["ratio"] - 1.5) < 1e-3  # type: ignore[operator]
    assert abs(out["impliedCameraHeightM"] - 1.37 / 1.5) < 5e-3  # type: ignore[operator]


def test_walking_share_scales_the_speed() -> None:
    expected = 0.46 * 1.78
    out = _check(expected * 2.0 * 50.0, walking_share=0.5)
    assert out["ok"] is True


def test_gait_check_without_cadence() -> None:
    out = _check(100.0, cadence_hz=None, walking_share=0.0)
    assert out["ok"] is None
    assert "reason" in out
