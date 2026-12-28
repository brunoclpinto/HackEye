"""Characterisation tests for engine.groundfuse.estimators (v26.3.0 p2-09).

Every expected literal was produced by running the legacy code (groundfuse.py) in the hackeye-rnd image on the
pre-move code, not computed by hand. The engine module is imported inside each test function: it does not exist yet.
"""

from __future__ import annotations

import hashlib
import json
import math
from typing import Any

import numpy as np
import numpy.typing as npt
import pytest

import groundfuse
from common_paths import find_common_dir
from tests.phone_lens import PHONE_HFOV_DEG

GH, GW, HFOV, CAM_H, HORIZON = 135, 240, PHONE_HFOV_DEG, 1.3, 0.45


def _cfg() -> dict[str, Any]:
    cfg = json.loads((find_common_dir() / "config" / "collision.json").read_text())
    return dict(groundfuse.settings(cfg["distance"]))


REP0: dict[str, Any] = {
    "curve": [
        [6.02, 1.138],
        [7.88, 0.981],
        [9.83, 0.902],
        [11.44, 0.828],
        [12.47, 0.811],
        [13.34, 0.768],
        [14.37, 0.71],
        [15.41, 0.674],
        [16.34, 0.652],
        [17.31, 0.615],
        [18.75, 0.556],
        [20.97, 0.51],
    ],
    "ref": 2.349,
    "sigmaRows": 0.5,
}


EXPECTED_HS = [
    0.5,
    0.5,
    0.5,
    0.8453022506579546,
    0.8152146372704253,
    0.8186323609314071,
    0.805703868518866,
    0.7757104166709247,
    0.769399730058112,
    0.8955473747324426,
    0.8730941175000086,
    0.8678279749036938,
    0.8656720817273926,
    0.8723397628983701,
    0.8537361900628239,
    0.838522183948178,
    0.8256328663890697,
    0.8571830390577136,
    0.8572471143301206,
    0.8674263774358976,
    0.8263646886067766,
    0.8635245654955004,
    0.8635697507434927,
    0.855902699120908,
]


def _horizon(k: int) -> float:
    return HORIZON + 0.004 * math.sin(k * 0.9)


def _walls(k: int) -> tuple[npt.NDArray[np.float64], npt.NDArray[np.float64]] | None:
    if k % 3 != 0:
        return None
    n = 12 + k
    return np.linspace(8.0, 18.0, n).astype(np.float64), np.linspace(9.0, 24.0, n).astype(np.float64)


def run_corrector(
    corrector: Any, frames: npt.NDArray[np.float16], mask: npt.NDArray[np.bool_], with_walls: bool
) -> list[Any]:
    out = []
    for k in range(len(frames)):
        sc = 1.0 + 0.01 * (k % 5)
        rep = corrector.update(
            k / 6.0, mask, frames[k], sc, _horizon(k), 0.6 + 0.01 * k, extra=_walls(k) if with_walls else None
        )
        out.append(rep)
    return out


def _digest(reps: list[Any]) -> str:
    return hashlib.sha256(json.dumps(reps, sort_keys=True).encode()).hexdigest()


def test_identity() -> None:
    import engine.groundfuse as pkg
    from engine.groundfuse import estimators as est

    assert groundfuse.HorizonSigma is est.HorizonSigma
    assert groundfuse.Corrector is est.Corrector
    assert pkg.HorizonSigma is est.HorizonSigma
    assert pkg.Corrector is est.Corrector
    assert est.wmedian is not None
    assert {"HorizonSigma", "Corrector"} <= set(pkg.__all__)


def test_horizon_sigma_sequence() -> None:
    from engine.groundfuse import estimators as est

    hs = est.HorizonSigma(_cfg(), GH)
    got = [hs.update(k / 6.0, _horizon(k) + (0.01 if k % 4 == 1 else 0.0)) for k in range(24)]
    assert got == pytest.approx(EXPECTED_HS, rel=1e-12, abs=1e-12)
    assert len(hs.h) == 19
    hs2 = est.HorizonSigma(_cfg(), GH)
    assert [hs2.update(k / 6.0, 0.45) for k in range(3)] == pytest.approx([0.5, 0.5, 0.5], rel=1e-12, abs=1e-12)


def test_wmedian_cases() -> None:
    from engine.groundfuse import estimators as est

    cases = [
        ([3.0, 1.0, 2.0], [1.0, 1.0, 1.0]),
        ([3.0, 1.0, 2.0, 4.0], [1.0, 1.0, 1.0, 1.0]),
        ([5.0, 1.0, 2.0], [5.0, 1.0, 1.0]),
        ([5.0, 1.0, 2.0], [1.0, 1.0, 5.0]),
        ([2.0, 2.0, 1.0, 1.0], [1.0, 1.0, 1.0, 1.0]),
        ([7.0], [3.0]),
        ([0.5, 0.25, 0.75, 1.5, 1.25], [5.0, 5.0, 5.0, 1.0, 1.0]),
    ]
    got = [est.wmedian(np.array(x), np.array(w)) for x, w in cases]
    assert got == [2.0, 2.0, 5.0, 2.0, 1.0, 7.0, 0.5]
    assert all(type(g) is float for g in got)
