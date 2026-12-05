"""engine.decision (v26.4.8): feature shapes, determinism, the numpy MLP, weights round trip, the fit."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import numpy as np
import pytest

from engine.decision import (
    FEATURES,
    N_FEATURES,
    N_INPUT,
    fit,
    head,
    item_features,
    load_head,
    model_input,
    write_weights,
)
from engine.decision.features import column_stats, rows_matrix
from engine.roles.roles import image_course

if TYPE_CHECKING:
    from pathlib import Path

H: dict[str, Any] = {
    "trackId": 4,
    "className": "person",
    "group": "moving",
    "moving": True,
    "role": "danger",
    "bbox": [0.4, 0.2, 0.5, 0.6],
    "contactY": 0.6,
    "bearingDeg": 3.0,
    "distanceM": 6.0,
    "lateralM": 0.4,
    "stepsTo": 8.0,
    "closingMps": 2.0,
    "latVelMps": -3.0,
    "crossMps": None,
    "areaFrac": 0.01,
    "collision": True,
}
EGO = {"speedMps": 1.2, "stationary": False}
W = {
    "trusted": True,
    "ttcS": None,
    "cpaS": 3.0,
    "cpaM": 0.5,
    "onCourse": True,
    "sigmaM": 0.3,
    "speedMps": 1.1,
    "right": -2.0,
}
ROW = item_features(H, EGO, W, 9)


def weights(path: Path, *, beep: float = 4.0, speak: float = -4.0, thresholds: dict[str, float] | None = None) -> Path:
    """A head whose outputs are constants (biases): beep / speak logits."""
    w = [np.zeros((N_INPUT, 4), np.float32), np.zeros((4, 3), np.float32)]
    b = [np.zeros(4, np.float32), np.array([beep, speak, 0.0], np.float32)]
    write_weights(
        path, w, b, np.zeros(N_FEATURES), np.ones(N_FEATURES), {"thresholds": thresholds or {"beep": 0.5, "speak": 0.5}}
    )
    return path


def test_feature_shapes_and_names() -> None:
    assert len(ROW) == N_FEATURES == len(FEATURES) == len(set(FEATURES)) and N_INPUT == 2 * N_FEATURES
    assert rows_matrix([ROW, ROW]).shape == (2, N_FEATURES) and rows_matrix([]).shape == (0, N_FEATURES)
    x = rows_matrix([ROW])
    mu, sd = column_stats(np.vstack([x, x * 1.5]))
    z = model_input(x, mu, sd)
    assert z.shape == (1, N_INPUT) and np.isfinite(z).all() and np.abs(z).max() <= 6.0


def test_features_deterministic_and_missing_is_nan() -> None:
    assert item_features(H, EGO, W, 9) == item_features(dict(H), dict(EGO), dict(W), 9)
    f = dict(zip(FEATURES, item_features({"group": "static"}, {}, None, 0), strict=True))
    assert np.isnan(f["distanceM"]) and np.isnan(f["icTtcS"]) and f["wHave"] == 0.0 and f["isStatic"] == 1.0
    # NaN reads as the column mean in the input, with the missing flag set
    mu = np.full(N_FEATURES, 2.0, np.float32)
    z = model_input(np.array([item_features({}, {}, None, 0)], np.float32), mu, np.ones(N_FEATURES, np.float32))
    assert z[0, 0] == 0.0 and z[0, N_FEATURES] == 1.0


def test_image_course_features_equal_the_roles_course() -> None:
    from engine.core.types import Item

    it = Item(
        group="moving",
        class_name="person",
        bbox=[0, 0, 1, 1],
        contact_y=0.5,
        distance_m=6.0,
        lateral_m=0.4,
        bearing=0.0,
        clock=12,
        pan=0.0,
        area_frac=0.01,
        clipped=False,
        touches=True,
        lane_hit=False,
        along_path=False,
        lane_cover=0.0,
        closing=2.0,
        lat_vel=-3.0,
    )
    roles = {"courseMinClosingMps": 0.2, "lateralVelDeadbandMps": 2.0, "lateralVelMaxMps": 8.0}
    t, lat = image_course(it, roles) or (0.0, 0.0)
    f = dict(zip(FEATURES, ROW, strict=True))
    assert f["icTtcS"] == pytest.approx(t) and f["icLateralM"] == pytest.approx(lat)


def test_world_features_signed_by_side() -> None:
    f = dict(zip(FEATURES, ROW, strict=True))
    assert (
        f["wHave"] == 1.0
        and f["wCourseOk"] == 1.0
        and f["wTtcS"] == 3.0
        and f["wCpaM"] == -0.5
        and f["wOnCourse"] == 1.0
    )


def test_features_match_the_row_extraction_tool() -> None:
    """The columns of ``extract_rows.py`` (HackEye-Models ``learned/decision``) and the pass are one definition."""
    import importlib
    import os
    import sys
    from pathlib import Path as P

    repo = P(os.environ.get("HACKEYE_MODELS_REPO", "/hackeye-models-repo")) / "learned"
    if not (repo / "decision" / "extract_rows.py").is_file():
        pytest.skip("the HackEye-Models repo is not mounted (HACKEYE_MODELS_REPO)")
    saved = list(sys.path)  # extract_rows puts the tracking tools (``replay``, ``dataset``) at the front of sys.path
    sys.path.insert(0, str(repo / "decision"))
    try:
        er = importlib.import_module("extract_rows")
    finally:
        sys.path[:] = saved
    assert tuple(er.FEATURES) == FEATURES
    ours = np.array(item_features(H, EGO, W, 9), dtype=np.float64)
    theirs = np.array(er.item_features(H, EGO, W, 9, dict(er.ROLES_DEFAULTS)), dtype=np.float64)
    assert np.array_equal(np.isnan(ours), np.isnan(theirs)) and np.allclose(np.nan_to_num(ours), np.nan_to_num(theirs))
    ours = np.array(item_features({"group": "static", "bbox": [0, 0, 1, 1]}, {}, None, 0), dtype=np.float64)
    theirs = np.array(
        er.item_features({"group": "static", "bbox": [0, 0, 1, 1]}, {}, None, 0, dict(er.ROLES_DEFAULTS)),
        dtype=np.float64,
    )
    assert np.array_equal(np.isnan(ours), np.isnan(theirs)) and np.allclose(np.nan_to_num(ours), np.nan_to_num(theirs))


def test_weights_roundtrip_and_decide(tmp_path: Path) -> None:
    h = load_head(weights(tmp_path / "w.pt"))
    assert h.n_params == N_INPUT * 4 + 4 + 4 * 3 + 3
    X = rows_matrix([ROW, ROW])
    beep, speak = h.decide(X)
    assert beep == [True, True] and speak == [False, False]
    # config thresholds: 0 = the weights' own, a value overrides
    assert h.decide(X[:1], {"beep": 0.999, "speak": 0.0})[0] == [False]
    assert h.decide(X[:1], {"beep": 0.0, "speak": 0.01})[1] == [True]
    assert h.decide(X[:0], None) == ([], [])


def test_weights_thresholds_in_meta(tmp_path: Path) -> None:
    h = load_head(weights(tmp_path / "w.pt", thresholds={"beep": 0.99, "speak": 0.01}))
    assert h.decide(rows_matrix([ROW])) == ([False], [True])


def test_layout_mismatch_raises(tmp_path: Path) -> None:
    p = weights(tmp_path / "w.pt")
    with np.load(p, allow_pickle=False) as z:
        arrs = {k: z[k] for k in z.files}
    import json

    meta = json.loads(str(arrs["meta"]))
    meta["nFeatures"] = N_FEATURES + 1
    arrs["meta"] = np.array(json.dumps(meta))
    with (tmp_path / "bad.pt").open("wb") as fh:
        np.savez(fh, **arrs)
    with pytest.raises(ValueError, match="feature layout"):
        load_head(tmp_path / "bad.pt")


def _xy(n: int = 300, seed: int = 0) -> tuple[Any, Any, Any]:
    rng = np.random.default_rng(seed)
    x = rng.standard_normal((n, N_INPUT)).astype(np.float32)
    y = np.zeros((n, 3), np.float32)
    y[:, 0] = x[:, 0] > 0
    y[:, 1] = x[:, 1] > 0.3
    m = np.ones((n, 3), np.float32)
    m[:, 2] = 0
    return x, y, m


def test_fit_learns_and_is_deterministic() -> None:
    x, y, m = _xy()
    p0 = fit.init_params(seed=1)
    p1 = fit.adam_fit(p0, x, y, m, epochs=60)
    p2 = fit.adam_fit(p0, x, y, m, epochs=60)
    assert all(np.array_equal(a, b) for a, b in zip(p1["w"], p2["w"], strict=True))
    assert fit.weighted_bce(fit.forward(p1, x)[0], y, m) < 0.5 * fit.weighted_bce(fit.forward(p0, x)[0], y, m)


def test_fit_masks_unlabelled_outputs_and_l2sp_holds_the_start() -> None:
    x, y, m = _xy()
    m[:, 1] = 0  # the speak output has no labels: its last-layer column must not move (zero gradient)
    p0 = fit.init_params(seed=2)
    p1 = fit.adam_fit(p0, x, y, m, epochs=40)
    assert np.allclose(p1["w"][-1][:, 1], p0["w"][-1][:, 1]) and np.allclose(p1["b"][-1][1], p0["b"][-1][1])
    free = fit.adam_fit(p0, x, y, m, epochs=40)
    tied = fit.adam_fit(p0, x, y, m, epochs=40, l2sp=5.0)

    def d(p: Any) -> float:
        return sum(float(np.abs(a - b).sum()) for a, b in zip(p["w"], p0["w"], strict=True))

    assert d(tied) < d(free)
    # an empty set leaves the weights as they are
    assert all(np.array_equal(a, b) for a, b in zip(fit.adam_fit(p0, x[:0], y[:0], m[:0])["w"], p0["w"], strict=True))


def test_head_logits_are_the_fit_network_on_the_model_input() -> None:
    rng = np.random.default_rng(5)
    x = (rng.standard_normal((20, N_FEATURES)) * 3 + 1).astype(np.float32)
    x[3, 5] = np.nan
    mu, sd = column_stats(x)
    p = fit.init_params(seed=3)
    h = head.head_from_params(p, mu, sd, {})
    assert np.allclose(h.logits(x), fit.forward(p, model_input(x, mu, sd))[0], atol=1e-5)
    assert h.probs(x).shape == (20, 3) and np.isfinite(h.probs(x)).all()
