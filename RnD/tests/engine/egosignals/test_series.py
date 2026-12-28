"""Characterisation tests for engine.egosignals.series (v26.3.0 p2-04).

(v26.6.2: the tests on GoPro fixtures were removed.)"""

from __future__ import annotations

import json
import math
from functools import cache
from pathlib import Path
from typing import Any

import numpy as np
import numpy.typing as npt
import pytest

from common_paths import find_common_dir

FIX = Path(__file__).resolve().parents[2] / "fixtures"
HFOV = 100.0
APPROX: dict[str, Any] = {"rel": 1e-12, "abs": 1e-12, "nan_ok": True}


def _ego() -> dict[str, Any]:
    cfg: dict[str, Any] = json.loads((find_common_dir() / "config" / "collision.json").read_text())
    ego: dict[str, Any] = cfg["ego"]
    return ego


def _dig(a: npt.ArrayLike) -> dict[str, Any]:
    arr = np.asarray(a)
    if arr.dtype == bool:
        idx = np.flatnonzero(np.diff(arr.astype(int)) != 0)
        return {"n": len(arr), "true": int(arr.sum()), "edges": [int(i) for i in idx[:6]], "nedges": len(idx)}
    f = arr.astype(float)
    ok = f[~np.isnan(f)]
    return {
        "n": len(f),
        "nan": int(np.isnan(f).sum()),
        "sum": float(ok.sum()),
        "abs": float(np.abs(ok).sum()),
        "first": float(f[0]) if len(f) else None,
        "last": float(f[-1]) if len(f) else None,
        "mid": float(f[len(f) // 2]) if len(f) else None,
    }


@cache
def _load_cached(name: str) -> tuple[dict[str, Any], npt.NDArray[np.float64], dict[str, Any]]:
    with np.load(FIX / f"{name}.npz") as z:
        m: dict[str, Any] = {"t": np.array(z["w0_mt"]), "dx": np.array(z["w0_mdx"]), "dy": np.array(z["w0_mdy"])}
        if "w0_mresid" in z.files:
            m["resid"] = np.array(z["w0_mresid"])
        s: dict[str, Any] = {k[len("sensors_") :]: np.array(z[k]) for k in z.files if k.startswith("sensors_")}
        return m, np.array(z["w0_t"]), s


def _load(name: str) -> tuple[dict[str, Any], npt.NDArray[np.float64], dict[str, Any]]:
    m, t, s = _load_cached(name)
    return {k: v.copy() for k, v in m.items()}, t.copy(), {k: v.copy() for k, v in s.items()}


def _ms(r: Any) -> dict[str, Any] | None:
    if r is None:
        return None
    return {"mt": _dig(r[0]), "cad": _dig(r[1]), "head": _dig(r[2]), "stat": None if r[3] is None else _dig(r[3])}


def _ss(r: Any) -> dict[str, Any] | None:
    if r is None:
        return None
    out: dict[str, Any] = {k: _dig(v) for k, v in r.items() if isinstance(v, np.ndarray)}
    out["keys"] = list(r.keys())
    return out


def sc_nearest(f: Any) -> dict[str, Any]:
    tu = np.array([0.0, 1.0, 2.0, 5.0])
    q = np.array([-1.0, 0.0, 0.5, 1.0, 1.9999999999, 2.0, 4.9, 5.0, 9.0])
    return {
        "grid": f.nearest(tu, q).tolist(),
        "single": f.nearest(np.array([3.0]), np.array([0.0, 3.0, 4.0])).tolist(),
    }


def _hd(sser: dict[str, Any]) -> dict[str, Any]:
    return {
        "keys": list(sser.keys()),
        "imu": _dig(sser["heading_imu"]),
        "gps": _dig(sser["heading_gps"]),
        "info": sser["info"],
        "same": sser["heading_gps"] is sser["heading_imu"],
    }


def check(got: Any, exp: Any, path: str = "") -> None:
    if isinstance(exp, dict):
        assert isinstance(got, dict), path
        assert list(got.keys()) == list(exp.keys()), path
        for k in exp:
            check(got[k], exp[k], f"{path}/{k}")
    elif isinstance(exp, (list, tuple)):
        assert isinstance(got, (list, tuple)), path
        assert len(got) == len(exp), path
        for i, (g, e) in enumerate(zip(got, exp, strict=True)):
            check(g, e, f"{path}[{i}]")
    elif isinstance(exp, float):
        assert got == pytest.approx(exp, **APPROX), path
    else:
        assert got == exp, path


nan = math.nan
LITS: dict[str, Any] = {
    "imu_default": {
        "medianSeconds": 0.3,
        "enterPx": 0.5,
        "leavePx": 0.8,
        "enterSeconds": 1.5,
        "leaveSeconds": 1.0,
    },
    "motion": {
        "chest9": {
            "mt": {
                "n": 8992,
                "nan": 0,
                "sum": 674400.0,
                "abs": 674400.0,
                "first": 0.0,
                "last": 150.0,
                "mid": 75.00834167500834,
            },
            "cad": {
                "n": 8992,
                "nan": 143,
                "sum": 16577.45876195953,
                "abs": 16577.45876195953,
                "first": nan,
                "last": 1.6262005947549456,
                "mid": 1.8906690762929568,
            },
            "head": {
                "n": 8992,
                "nan": 0,
                "sum": 329997.7197931427,
                "abs": 357381.5602171275,
                "first": -0.0,
                "last": 90.08293341276712,
                "mid": 36.31608996424234,
            },
            "stat": {
                "n": 8992,
                "true": 1240,
                "edges": [7021, 8261],
                "nedges": 2,
            },
        },
        "no_resid": {
            "mt": {
                "n": 240,
                "nan": 0,
                "sum": 1196.1961961961963,
                "abs": 1196.1961961961963,
                "first": 0.0,
                "last": 9.968301634968302,
                "mid": 5.005005005005005,
            },
            "cad": {
                "n": 240,
                "nan": 56,
                "sum": 352.17237313378854,
                "abs": 352.17237313378854,
                "first": nan,
                "last": 1.9722283034723245,
                "mid": 1.9778595846519267,
            },
            "head": {
                "n": 240,
                "nan": 0,
                "sum": 5726.315574688488,
                "abs": 5726.315574688488,
                "first": -0.0,
                "last": 35.552149490467855,
                "mid": 27.955747453597724,
            },
            "stat": None,
        },
        "none": None,
        "short": None,
    },
    "sensor": {
        "full": {
            "mt": {
                "n": 8992,
                "nan": 0,
                "sum": 674400.0,
                "abs": 674400.0,
                "first": 0.0,
                "last": 150.0,
                "mid": 75.00834167500834,
            },
            "stat_imu": {
                "n": 8992,
                "true": 1169,
                "edges": [7024, 8193],
                "nedges": 2,
            },
            "cad": {
                "n": 8992,
                "nan": 144,
                "sum": 17085.30892426291,
                "abs": 17085.30892426291,
                "first": nan,
                "last": 1.6410614924806513,
                "mid": 1.8731353428985376,
            },
            "pitch": {
                "n": 8992,
                "nan": 0,
                "sum": -44558.84672773707,
                "abs": 45560.71733128229,
                "first": -12.106184112102698,
                "last": -4.260600131180673,
                "mid": -5.489469912554881,
            },
            "roll": {
                "n": 8992,
                "nan": 0,
                "sum": 3599.872716090512,
                "abs": 29136.76234689085,
                "first": -6.850807417563804,
                "last": 1.6589176773106167,
                "mid": -2.716762180793743,
            },
            "keys": ["mt", "s", "stat_imu", "cad", "pitch", "roll"],
        },
        "full_slen": {
            "gyro": 61552,
            "gyro_t": 61552,
            "accl": 30776,
            "accl_t": 30776,
            "gps": 2805,
            "gps_t": 2805,
            "gps_fix": 2805,
            "gps_dop": 2805,
            "gps_utc": 2805,
            "shut": 4675,
            "shut_t": 4675,
            "isog": 4675,
            "isog_t": 4675,
        },
        "times_only": {
            "mt": {
                "n": 181,
                "nan": 0,
                "sum": 2715.031698365032,
                "abs": 2715.031698365032,
                "first": 0.0,
                "last": 29.996663329996665,
                "mid": 14.998331664998332,
            },
            "stat_imu": {
                "n": 181,
                "true": 0,
                "edges": [],
                "nedges": 0,
            },
            "cad": {
                "n": 181,
                "nan": 15,
                "sum": 284.84243091701626,
                "abs": 284.84243091701626,
                "first": nan,
                "last": 1.8073714811893622,
                "mid": 1.7910533667449209,
            },
            "pitch": {
                "n": 181,
                "nan": 0,
                "sum": -1279.8362953418086,
                "abs": 1279.8362953418086,
                "first": -12.106184112102698,
                "last": -8.826792454463696,
                "mid": -8.141140689901114,
            },
            "roll": {
                "n": 181,
                "nan": 0,
                "sum": -72.94763360564528,
                "abs": 631.328272532128,
                "first": -6.850807417563804,
                "last": 1.9225350835618287,
                "mid": -3.304083425409096,
            },
            "keys": ["mt", "s", "stat_imu", "cad", "pitch", "roll"],
        },
        "other_motion": {
            "mt": {
                "n": 240,
                "nan": 0,
                "sum": 1196.1961961961963,
                "abs": 1196.1961961961963,
                "first": 0.0,
                "last": 9.968301634968302,
                "mid": 5.005005005005005,
            },
            "stat_imu": {
                "n": 240,
                "true": 0,
                "edges": [],
                "nedges": 0,
            },
            "cad": {
                "n": 240,
                "nan": 58,
                "sum": 315.17859667001323,
                "abs": 315.17859667001323,
                "first": nan,
                "last": 1.7102039150027448,
                "mid": 1.8076802866992823,
            },
            "pitch": {
                "n": 240,
                "nan": 0,
                "sum": -1895.0752796202892,
                "abs": 1895.0752796202892,
                "first": -12.106184112102698,
                "last": -7.705125127712044,
                "mid": -5.264420670878505,
            },
            "roll": {
                "n": 240,
                "nan": 0,
                "sum": -140.71062796305392,
                "abs": 830.4378112169481,
                "first": -6.850807417563804,
                "last": 2.438973844043415,
                "mid": -1.419045138241387,
            },
            "keys": ["mt", "s", "stat_imu", "cad", "pitch", "roll"],
        },
        "no_sensors": [None, None, None],
        "short_mt": None,
        "short_gyro": None,
    },
    "nearest": {
        "grid": [0, 0, 0, 1, 2, 2, 2, 3, 3],
        "single": [0, 0, 0],
    },
    "gps": {
        "real": [
            {
                "lat": None,
                "lon": None,
                "speedMps": 0.0,
                "dop": 99.99,
                "fix": 0,
                "good": False,
            },
            {
                "lat": None,
                "lon": None,
                "speedMps": 0.0,
                "dop": 99.99,
                "fix": 0,
                "good": False,
            },
            {
                "lat": 41.3634829,
                "lon": -8.7583105,
                "speedMps": 1.08,
                "dop": 20.93,
                "fix": 3,
                "good": False,
            },
            {
                "lat": 41.3634933,
                "lon": -8.7583072,
                "speedMps": 1.21,
                "dop": 20.93,
                "fix": 3,
                "good": False,
            },
            {
                "lat": 41.3642287,
                "lon": -8.7589248,
                "speedMps": 1.07,
                "dop": 21.46,
                "fix": 3,
                "good": False,
            },
            {
                "lat": 41.3642287,
                "lon": -8.7589248,
                "speedMps": 1.07,
                "dop": 21.46,
                "fix": 3,
                "good": False,
            },
            None,
            None,
        ],
        "real_cfg": [
            {
                "lat": 41.3634829,
                "lon": -8.7583105,
                "speedMps": 1.08,
                "dop": 20.93,
                "fix": 3,
                "good": False,
            },
            {
                "lat": 41.3634829,
                "lon": -8.7583105,
                "speedMps": 1.08,
                "dop": 20.93,
                "fix": 3,
                "good": False,
            },
            {
                "lat": 41.3634829,
                "lon": -8.7583105,
                "speedMps": 1.08,
                "dop": 20.93,
                "fix": 3,
                "good": False,
            },
        ],
        "empty": [None, None],
        "syn": [
            {
                "lat": None,
                "lon": None,
                "speedMps": 1.23,
                "dop": 9.0,
                "fix": 0,
                "good": False,
            },
            {
                "lat": 41.5,
                "lon": -8.5,
                "speedMps": 0.0,
                "dop": 3.0,
                "fix": 2,
                "good": False,
            },
            {
                "lat": 41.5,
                "lon": -8.5,
                "speedMps": 0.0,
                "dop": 3.0,
                "fix": 2,
                "good": False,
            },
            {
                "lat": 41.1234568,
                "lon": -8.9876543,
                "speedMps": 1.23,
                "dop": 1.0,
                "fix": 3,
                "good": True,
            },
            {
                "lat": 41.1234568,
                "lon": -8.9876543,
                "speedMps": 1.23,
                "dop": 1.0,
                "fix": 3,
                "good": True,
            },
            None,
            {
                "lat": None,
                "lon": None,
                "speedMps": 1.23,
                "dop": 9.0,
                "fix": 0,
                "good": False,
            },
            None,
        ],
        "syn_loose": {
            "lat": 41.5,
            "lon": -8.5,
            "speedMps": 0.0,
            "dop": 3.0,
            "fix": 2,
            "good": True,
        },
    },
    "heading": {
        "keys_before": ["mt", "s", "stat_imu", "cad", "pitch", "roll"],
        "nostat_ret": None,
        "nostat": {
            "keys": ["mt", "s", "stat_imu", "cad", "pitch", "roll", "heading_imu", "info", "heading_gps"],
            "imu": {
                "n": 8992,
                "nan": 0,
                "sum": -164747.51997784342,
                "abs": 183242.1771051314,
                "first": 0.0,
                "last": -42.29178998263208,
                "mid": -16.398119017752894,
            },
            "gps": {
                "n": 8992,
                "nan": 0,
                "sum": -171183.77105980951,
                "abs": 189064.01847170322,
                "first": 0.0,
                "last": -43.30091486012972,
                "mid": -17.407243895250534,
            },
            "info": {
                "biasDegPerS": 0.0538,
                "biasSource": "lowest",
                "gpsUpdates": 7,
            },
            "same": False,
        },
        "flowstat_ret": None,
        "flowstat": {
            "keys": ["mt", "s", "stat_imu", "cad", "pitch", "roll", "heading_imu", "info", "heading_gps"],
            "imu": {
                "n": 8992,
                "nan": 0,
                "sum": -206117.91965477774,
                "abs": 219699.34302078784,
                "first": 0.0,
                "last": -51.49960755652413,
                "mid": -20.999429647399197,
            },
            "gps": {
                "n": 8992,
                "nan": 0,
                "sum": -212054.25176200832,
                "abs": 225129.69762387604,
                "first": 0.0,
                "last": -52.43032802879413,
                "mid": -21.930150119669193,
            },
            "info": {
                "biasDegPerS": 0.1152,
                "biasSource": "stationary",
                "gpsUpdates": 7,
            },
            "same": False,
        },
        "imustat_ret": None,
        "imustat": {
            "keys": ["mt", "s", "stat_imu", "cad", "pitch", "roll", "heading_imu", "info", "heading_gps"],
            "imu": {
                "n": 8992,
                "nan": 0,
                "sum": -212624.57834033185,
                "abs": 225487.45118833997,
                "first": 0.0,
                "last": -52.94779579400819,
                "mid": -21.723115132845866,
            },
            "gps": {
                "n": 8992,
                "nan": 0,
                "sum": -218482.28413105514,
                "abs": 230853.74262655718,
                "first": 0.0,
                "last": -53.86618496882292,
                "mid": -22.6415043076606,
            },
            "info": {
                "biasDegPerS": 0.1249,
                "biasSource": "stationary",
                "gpsUpdates": 7,
            },
            "same": False,
        },
        "gpsoff_ret": None,
        "gpsoff": {
            "keys": ["mt", "s", "stat_imu", "cad", "pitch", "roll", "heading_imu", "info", "heading_gps"],
            "imu": {
                "n": 8992,
                "nan": 0,
                "sum": -212624.57834033185,
                "abs": 225487.45118833997,
                "first": 0.0,
                "last": -52.94779579400819,
                "mid": -21.723115132845866,
            },
            "gps": {
                "n": 8992,
                "nan": 0,
                "sum": -212624.57834033185,
                "abs": 225487.45118833997,
                "first": 0.0,
                "last": -52.94779579400819,
                "mid": -21.723115132845866,
            },
            "info": {
                "biasDegPerS": 0.1249,
                "biasSource": "stationary",
            },
            "same": True,
        },
        "nogps": {
            "keys": ["mt", "s", "stat_imu", "cad", "pitch", "roll", "heading_imu", "info", "heading_gps"],
            "imu": {
                "n": 8992,
                "nan": 0,
                "sum": -212624.57834033185,
                "abs": 225487.45118833997,
                "first": 0.0,
                "last": -52.94779579400819,
                "mid": -21.723115132845866,
            },
            "gps": {
                "n": 8992,
                "nan": 0,
                "sum": -212624.57834033185,
                "abs": 225487.45118833997,
                "first": 0.0,
                "last": -52.94779579400819,
                "mid": -21.723115132845866,
            },
            "info": {
                "biasDegPerS": 0.1249,
                "biasSource": "stationary",
            },
            "same": True,
        },
    },
}


def _ser() -> Any:
    from engine.egosignals import series

    return series


def test_identity() -> None:
    import collision

    ser = _ser()
    assert collision._flow_pan is ser.flow_pan
    assert collision._nearest is ser.nearest
    assert collision._sensor_series is ser.sensor_series
    assert collision._gps_at is ser.gps_at
    assert collision._sensor_heading is ser.sensor_heading
    assert collision.IMU_STATIONARY_DEFAULT is ser.IMU_STATIONARY_DEFAULT


def test_imu_stationary_default() -> None:
    assert LITS["imu_default"] == _ser().IMU_STATIONARY_DEFAULT


def test_nearest() -> None:
    check(sc_nearest(_ser()), LITS["nearest"])


def test_gps_at_reports_an_invalid_speed_as_none_not_nan() -> None:
    """v26.5.0: an iPhone fix with a negative CoreLocation speed is NaN in the sensors; the ego block must stay JSON."""
    from engine.egosignals import series as f

    s = {
        "gps_t": np.array([0.0, 1.0]),
        "gps": np.array([[41.0, -8.0, 10.0, np.nan, np.nan], [41.0, -8.0, 10.0, 1.5, 1.5]]),
        "gps_fix": np.array([3, 3]),
        "gps_dop": np.array([1.0, 1.0]),
    }
    assert f.gps_at(s, 0.0, {})["speedMps"] is None  # type: ignore[index]
    assert f.gps_at(s, 1.0, {})["speedMps"] == 1.5  # type: ignore[index]
