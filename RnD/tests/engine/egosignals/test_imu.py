"""engine.egosignals.imu: the IMU / GPS derived signals moved out of sensors.py (v26.3.0 p2-02).

(v26.6.2: the tests on GoPro fixtures were removed.)"""

from __future__ import annotations

from typing import Any

import numpy as np
import numpy.typing as npt
import pytest


def _syn(seconds: float = 12.0, hz: float = 50.0) -> dict[str, Any]:
    """Synthetic upright camera turning right at 10 deg/s after 3 s, accel with a small bob."""
    t = np.arange(0.0, seconds, 1.0 / hz)
    rate = np.where(t > 3.0, np.radians(10.0), 0.0)
    gyro = np.zeros((len(t), 3))
    gyro[:, 0] = -rate + np.radians(0.4)
    gyro[:, 1] = 0.01 * np.sin(t)
    accl = np.stack(
        [9.81 + 0.5 * np.sin(2 * np.pi * 1.8 * t), 0.7 * np.cos(2 * np.pi * 0.9 * t), 0.3 * np.sin(t)], axis=1
    )
    return {"gyro_t": t, "gyro": gyro, "accl_t": t, "accl": accl}


def _walk(
    n_s: float = 90.0, hz: float = 18.0, speed: float = 1.4, course_deg: float = 45.0, fix: int = 3, dop: float = 1.2
) -> dict[str, Any]:
    """Synthetic GPS: a straight walk on the given compass course."""
    t = np.arange(0.0, n_s, 1.0 / hz)
    lat0, lon0 = 41.0, -8.6
    east = speed * t * np.sin(np.radians(course_deg))
    north = speed * t * np.cos(np.radians(course_deg))
    g = np.zeros((len(t), 5))
    g[:, 0] = lat0 + north / 110540.0
    g[:, 1] = lon0 + east / (111320.0 * np.cos(np.radians(lat0)))
    g[:, 3] = speed
    return {"gps": g, "gps_t": t, "gps_fix": np.full(len(t), fix), "gps_dop": np.full(len(t), dop)}


def _stat_real() -> tuple[npt.NDArray[Any], npt.NDArray[Any]]:
    st = np.arange(0.0, 156.0, 0.1)
    return st, (st < 12.0) | ((st > 40.0) & (st < 46.0))


def _stat_syn() -> tuple[npt.NDArray[Any], npt.NDArray[Any]]:
    st = np.arange(0.0, 3.0, 0.1)
    return st, np.ones(len(st), dtype=bool)


def _step_inputs() -> tuple[npt.NDArray[Any], npt.NDArray[Any], npt.NDArray[Any]]:
    mt = np.arange(0.0, 156.0, 1 / 24)
    cad = 1.75 + 0.25 * np.sin(mt / 7.0)
    return mt, cad, (mt % 40.0) < 5.0


def _digest(x: Any) -> Any:
    if isinstance(x, np.ndarray):
        a = x.astype(np.float64)
        flat = a.reshape(len(a), int(np.prod(a.shape[1:]))) if a.ndim else a.reshape(1, 1)
        first = flat[0].tolist() if len(flat) else None
        last = flat[-1].tolist() if len(flat) else None
        return ("arr", x.shape, float(a.sum()), float(np.abs(a).sum()), first, last)
    if isinstance(x, tuple | list):
        return [_digest(v) for v in x]
    if isinstance(x, dict):
        return {k: _digest(v) for k, v in x.items()}
    if isinstance(x, np.floating | np.integer | np.bool_):
        return x.item()
    return x


def _same(got: Any, exp: Any) -> bool:
    if isinstance(exp, tuple) and exp and exp[0] == "arr":
        return (
            isinstance(got, tuple)
            and got[0] == "arr"
            and tuple(got[1]) == tuple(exp[1])
            and all(_same(g, e) for g, e in zip(got[2:], exp[2:], strict=True))
        )
    if isinstance(exp, dict):
        return isinstance(got, dict) and list(got) == list(exp) and all(_same(got[k], v) for k, v in exp.items())
    if isinstance(exp, list):
        return (
            isinstance(got, list) and len(got) == len(exp) and all(_same(g, e) for g, e in zip(got, exp, strict=True))
        )
    if isinstance(exp, float):
        return isinstance(got, float) and got == pytest.approx(exp, rel=1e-12, abs=1e-12)
    return bool(got == exp) and type(got) is type(exp)


def _chk(got: Any, exp: Any) -> None:
    d = _digest(got)
    assert _same(d, exp), f"{d!r} != {exp!r}"


# ----------------------------------------------------------------------------------------------------------------
# facade identity
# ----------------------------------------------------------------------------------------------------------------


def test_package_reexports_the_public_api() -> None:
    import engine.egosignals as pkg
    from engine.egosignals import imu

    for name in (
        "smooth",
        "default_imu_cfg",
        "gravity_unit",
        "yaw_rate",
        "spans",
        "estimate_bias",
        "heading_series",
        "gravity_angles",
        "vertical_signals",
        "motion_energy",
        "gps_good",
        "gps_xy",
        "crop",
        "wrap_deg",
        "gps_course_offset",
        "gps_step_length",
    ):
        assert getattr(pkg, name) is getattr(imu, name), name
        assert name in pkg.__all__, name


# ----------------------------------------------------------------------------------------------------------------
# smooth, default config
# ----------------------------------------------------------------------------------------------------------------


def test_default_imu_cfg_is_pinned() -> None:
    from engine.egosignals import imu

    assert imu.default_imu_cfg() == {
        "yawSign": -1.0,
        "gravityTauS": 0.5,
        "yawGravityTauS": 1.0,
        "accelUpAxis": 0,
        "accelRightAxis": 1,
        "accelForwardAxis": 2,
        "pitchSign": -1.0,
        "rollSign": -1.0,
        "biasMinStationaryS": 2.0,
        "biasLowFraction": 0.2,
        "timeOffsetS": -0.1,
    }
    assert imu.default_imu_cfg() is not imu.default_imu_cfg()


def test_smooth_irregular_synthetic_stamps_and_edges() -> None:
    from engine.egosignals import imu

    t = np.array([0.0, 0.1, 0.15, 0.5, 0.52, 1.3, 2.0, 2.01])
    x = np.stack([np.arange(8.0), np.arange(8.0) ** 2], axis=1)
    _chk(imu.smooth(t, x, 0.4), ("arr", (8, 2), 168.0, 168.0, [1.0, 1.6666666666666667], [6.5, 42.5]))
    _chk(imu.smooth(t, x, 5.0), ("arr", (8, 2), 168.0, 168.0, [3.5, 17.5], [3.5, 17.5]))


def test_smooth_degenerate_inputs_return_a_float_copy() -> None:
    from engine.egosignals import imu

    x = np.arange(6, dtype=np.int64).reshape(3, 2)
    t = np.array([0.0, 1.0, 2.0])
    out = imu.smooth(t, x, 0.0)
    assert out is not x and out.dtype == np.float64 and out.tolist() == [[0.0, 1.0], [2.0, 3.0], [4.0, 5.0]]
    out2 = imu.smooth(t, x, -1.0)
    assert out2.tolist() == out.tolist()
    one = imu.smooth(np.array([0.0]), np.array([[3.0, 4.0]]), 1.0)
    assert one.tolist() == [[3.0, 4.0]]
    out[0, 0] = 99.0
    assert x[0, 0] == 0


# ----------------------------------------------------------------------------------------------------------------
# gravity, yaw rate, spans, bias, heading
# ----------------------------------------------------------------------------------------------------------------


def test_gravity_unit_zero_accelerometer_does_not_divide_by_zero() -> None:
    from engine.egosignals import imu

    s = {"accl_t": np.arange(5.0), "accl": np.zeros((5, 3))}
    _chk(imu.gravity_unit(s, 1.0), ("arr", (5, 3), 0.0, 0.0, [0.0, 0.0, 0.0], [0.0, 0.0, 0.0]))


def test_spans_on_flags() -> None:
    from engine.egosignals import imu

    t = np.arange(0.0, 10.0, 0.5)
    flag = (t >= 1.0) & (t <= 4.0) | (t >= 6.5)
    _chk(imu.spans(t, flag, 2.0), [[1.0, 4.5], [6.5, 9.5]])
    assert imu.spans(t, flag, 0.0) == [(1.0, 4.5), (6.5, 9.5)]
    assert imu.spans(t, flag, 100.0) == []
    assert imu.spans(t, np.zeros(len(t), dtype=bool), 0.0) == []
    assert imu.spans(np.array([]), np.array([], dtype=bool), 0.0) == []
    one = imu.spans(np.array([5.0]), np.array([True]), 0.0)
    assert one == [(5.0, 5.0)]


def test_heading_series_synthetic_turn_and_empty_times() -> None:
    from engine.egosignals import imu

    st, flag = _stat_syn()
    _chk(
        imu.heading_series(_syn(), [0.0, 8.0, 11.9], st, flag),
        [
            ("arr", (3,), 138.95096566518262, 138.95096566518262, [0.0], [88.96744062615754]),
            {"biasDegPerS": -0.3992, "biasSource": "stationary"},
        ],
    )
    _chk(
        imu.heading_series(_syn(), [0.0, 8.0, 11.9]),
        [
            ("arr", (3,), 138.9419873357094, 138.9419873357094, [0.0], [88.96207167536699]),
            {"biasDegPerS": -0.3988, "biasSource": "lowest"},
        ],
    )
    _chk(
        imu.heading_series(_syn(), []),
        [("arr", (0,), 0.0, 0.0, None, None), {"biasDegPerS": -0.3988, "biasSource": "lowest"}],
    )


# ----------------------------------------------------------------------------------------------------------------
# gravity angles, vertical signals, motion energy
# ----------------------------------------------------------------------------------------------------------------


# ----------------------------------------------------------------------------------------------------------------
# GPS
# ----------------------------------------------------------------------------------------------------------------


def test_wrap_deg_at_plus_minus_180() -> None:
    from engine.egosignals import imu

    assert imu.wrap_deg(180.0) == -180.0
    assert imu.wrap_deg(-180.0) == -180.0
    assert imu.wrap_deg(540.0) == -180.0
    assert imu.wrap_deg(-540.0) == -180.0
    assert imu.wrap_deg(0.0) == 0.0
    assert imu.wrap_deg(179.5) == 179.5
    assert imu.wrap_deg(-179.5) == -179.5
    assert imu.wrap_deg(190.0) == -170.0
    assert imu.wrap_deg(-190.0) == 170.0
    assert imu.wrap_deg(360.0) == 0.0
    got = imu.wrap_deg([180.0, -180.0, 270.0, -270.0, 725.0])
    assert isinstance(got, np.ndarray)
    _chk(got, ("arr", (5,), -355.0, 545.0, [-180.0], [5.0]))


def test_gps_course_offset_synthetic_straight_walk_and_early_outs() -> None:
    from engine.egosignals import imu

    ht = np.arange(0.0, 90.0, 0.1)
    heading = np.zeros(len(ht))
    _chk(
        imu.gps_course_offset(_walk(), ht, heading, {}),
        [
            ("arr", (900,), -5.240755740487657e-07, 5.240755740487657e-07, [0.0], [-9.89388126981794e-10]),
            {"updates": 77, "meanOffsetDeg": -0.0},
        ],
    )
    _chk(
        imu.gps_course_offset(_walk(course_deg=-170.0), ht, heading + 5.0, {"courseTauS": 5.0}),
        [
            ("arr", (900,), -1.849770114858984e-08, 5.285841098157107e-08, [0.0], [-9.202949513564818e-11]),
            {"updates": 77, "meanOffsetDeg": -0.0},
        ],
    )
    _chk(
        imu.gps_course_offset(_walk(), ht, 0.3 * ht, {"courseTauS": 8.0}),
        [
            ("arr", (900,), -7860.242645375591, 7860.242645375591, [0.0], [-21.446985014289822]),
            {"updates": 77, "meanOffsetDeg": -8.73},
        ],
    )
    _chk(
        imu.gps_course_offset(_walk(speed=0.2), ht, heading, {}),
        [("arr", (900,), 0.0, 0.0, [0.0], [0.0]), {"updates": 0, "meanOffsetDeg": 0.0}],
    )
    _chk(
        imu.gps_course_offset(_walk(dop=9.0), ht, heading, {}),
        [("arr", (900,), 0.0, 0.0, [0.0], [0.0]), {"updates": 0, "meanOffsetDeg": 0.0}],
    )
    _chk(
        imu.gps_course_offset({}, ht, heading, {}),
        [("arr", (900,), 0.0, 0.0, [0.0], [0.0]), {"updates": 0, "meanOffsetDeg": 0.0}],
    )
    _chk(
        imu.gps_course_offset(_walk(), np.array([]), np.array([]), {}),
        [("arr", (0,), 0.0, 0.0, None, None), {"updates": 0, "meanOffsetDeg": 0.0}],
    )
    _chk(
        imu.gps_course_offset(_walk(0.5), ht, heading, {}),
        [("arr", (900,), 0.0, 0.0, [0.0], [0.0]), {"updates": 0, "meanOffsetDeg": 0.0}],
    )
    quick_turn = np.where(ht > 40.0, 90.0, 0.0)
    _chk(
        imu.gps_course_offset(_walk(), ht, quick_turn, {"courseMaxTurnDeg": 10.0}),
        [
            ("arr", (900,), -3.888629862558446e-07, 3.888629862558446e-07, [0.0], [-5.901483746129088e-10]),
            {"updates": 28, "meanOffsetDeg": -0.0},
        ],
    )


def test_gps_step_length_synthetic_clamp_and_none_cases() -> None:
    from engine.egosignals import imu

    mt = np.arange(0.0, 90.0, 1 / 24)
    cad = np.full(len(mt), 1.75)
    nostat = np.zeros(len(mt), dtype=bool)
    cfg = {"minS": 30.0}
    _chk(
        imu.gps_step_length(_walk(), mt, cad, nostat, cfg),
        {
            "stepM": 0.7999999999999999,
            "raw": 0.7999999999999999,
            "windowsS": 90.00000000000256,
            "samples": 1620,
            "p10": 0.7999999999999999,
            "p90": 0.7999999999999999,
        },
    )
    _chk(
        imu.gps_step_length(_walk(speed=3.0), mt, cad, nostat, cfg),
        {
            "stepM": 1.1,
            "raw": 1.7142857142857142,
            "windowsS": 90.00000000000256,
            "samples": 1620,
            "p10": 1.7142857142857142,
            "p90": 1.7142857142857142,
        },
    )
    _chk(
        imu.gps_step_length(_walk(speed=0.6), mt, cad, nostat, cfg),
        {
            "stepM": 0.5,
            "raw": 0.34285714285714286,
            "windowsS": 90.00000000000256,
            "samples": 1620,
            "p10": 0.34285714285714286,
            "p90": 0.34285714285714286,
        },
    )
    assert imu.gps_step_length(_walk(dop=3.3), mt, cad, nostat, cfg) is None
    assert imu.gps_step_length(_walk(fix=2), mt, cad, nostat, cfg) is None
    assert imu.gps_step_length(_walk(speed=0.3), mt, cad, nostat, cfg) is None
    assert imu.gps_step_length(_walk(), mt, np.full(len(mt), np.nan), nostat, cfg) is None
    assert imu.gps_step_length(_walk(), mt, cad, np.ones(len(mt), dtype=bool), cfg) is None
    assert imu.gps_step_length(_walk(n_s=10.0), mt, cad, nostat, cfg) is None
    assert imu.gps_step_length({}, mt, cad, nostat, cfg) is None
    assert imu.gps_step_length(_syn(), mt, cad, nostat, cfg) is None
    assert imu.gps_step_length(_walk(), mt[:1], cad[:1], nostat[:1], cfg) is None
