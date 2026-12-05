"""engine.worldtracks.learned + the learned mode of the world-track step (v26.4.6): features, determinism, rule == today, predPath,
fallback."""

# ruff: noqa: E501
from __future__ import annotations

import copy
import logging
import math
from typing import TYPE_CHECKING, Any

import numpy as np
import numpy.typing as npt
import pytest

from engine.worldtracks import learned
from engine.worldtracks.tracks import WorldTracks, interval

if TYPE_CHECKING:
    from pathlib import Path

DT = 1.0 / 6.0
POLE = {"cls": "pole", "family": "pole", "group": "static", "static": True}


def _weights(path: Path, *, assoc_bias: float = 4.0, seed: int | None = None) -> Path:
    """A weights file: ``seed`` None = zero predictor (the path is the constant-velocity one), else random layers."""
    rng = np.random.default_rng(seed or 0)
    sc = 0.0 if seed is None else 0.3
    a_in, p_in = learned.ASSOC_DIM, learned.PRED_DIM
    assoc = (
        [rng.normal(0, sc, (a_in, 8)).astype(np.float32), np.zeros((8, 1), np.float32)],
        [np.zeros(8, np.float32), np.array([assoc_bias], np.float32)],
        np.zeros(a_in, np.float32),
        np.ones(a_in, np.float32),
    )
    pred = (
        [rng.normal(0, sc, (p_in, 16)).astype(np.float32), rng.normal(0, sc, (16, 9)).astype(np.float32)],
        [np.zeros(16, np.float32), np.zeros(9, np.float32)],
        np.zeros(p_in, np.float32),
        np.ones(p_in, np.float32),
    )
    learned.write_weights(path, assoc, pred, {"assocMinP": 0.5, "note": "test"})
    return path


def _meas(tid: int, wx: float, wy: float, pose: tuple[float, float, float], **kw: Any) -> dict[str, Any]:
    x, y, th = pose
    s, c = math.sin(math.radians(th)), math.cos(math.radians(th))
    dx, dy = wx - x, wy - y
    m = {
        "tid": tid,
        "cls": "person",
        "family": "person",
        "group": "moving",
        "static": False,
        "depth": True,
        "bboxH": 0.3,
    }
    m.update(kw)
    return {**m, "fwd": dx * s + dy * c, "right": dx * c - dy * s}


def _walk(wt: WorldTracks, seconds: float, items: Any, kinds: Any = None) -> list[list[dict[str, Any]]]:
    out = []
    for k in range(int(seconds / DT)):
        t = k * DT
        pose = (0.0, 1.4 * t, 0.0)
        ms = [_meas(tid, wx, wy, pose, **kw) for tid, wx, wy, kw in items(t)]
        out.append(wt.step(t, pose, ms, 0.0, None, kinds) if kinds is not None else wt.step(t, pose, ms, 0.0, None))
    return out


def _scene(t: float) -> list[tuple[int, float, float, dict[str, Any]]]:
    return [(1, -4.8 + 1.2 * t, 5.6, {}), (2, 2.0, 25.0, POLE)]


def test_feature_shapes_and_kind_grid() -> None:
    f = learned.pair_features(
        d_ego=(0.3, -0.2), s_ego=(0.2, 0.3), maha=2.0, gap_s=0.5, class_match=True, tr_static=False, m_static=False,
        bbox_ratio=1.1, tr_age_s=3.0, tr_seen_s=2.0, tr_speed=1.0, tr_speed_sigma=0.2, promoted=False, depth=True,
        m_range=6.0, tr_sigma=0.3, dead=False, ego_speed=1.2, dist_last=0.4, family="person",
    )  # fmt: skip
    f += learned.compete_features(2.0, [2.0, 5.0], [2.0])
    assert len(f) == learned.ASSOC_DIM and all(math.isfinite(v) for v in f)
    assert learned.compete_features(2.0, [2.0], [2.0, 1.0])[4:] == [5.0, -0.5]
    snap = np.zeros((200, 200), np.uint8)
    snap[:, 100:] = 2
    snap[150:, :100] = 1
    snap[0, 0] = 3  # a mover counts as unknown
    g = learned.kind_grid(snap, 0.1, (100, 200))
    assert g.shape == (80, 80) and g.dtype == np.uint8 and set(np.unique(g).tolist()) <= {0, 1, 2}
    assert g[0, 0] == 0 and g[79, 5] == 1 and g[10, 70] == 2
    p = learned.patch_features(g, 5.0, 0.0)
    assert p.shape == (2 * 8 * 8,) and p.max() <= 1.0 and p.min() >= 0.0
    assert learned.patch_features(None, 5.0, 0.0).sum() == 0 and learned.patch_features(g, -30.0, 40.0).sum() == 0
    n = 3
    x, base = learned.track_features(
        lag_disp=np.full((n, 4, 2), 0.1), lag_ok=np.ones((n, 4), bool), pos=np.tile([5.0, 1.0], (n, 1)),
        vel_ego=np.tile([1.0, -0.5], (n, 1)), sigma=np.full(n, 0.2), vel_sigma=np.full(n, 0.1), static=np.zeros(n),
        promoted=np.zeros(n), ego_speed=1.0, ego_turn_dps=3.0, seen_s=np.full(n, 2.0), unseen_s=np.zeros(n),
        seen_now=np.ones(n), family=np.array([0, 2, 6]), patch=np.tile(p, (n, 1)),
    )  # fmt: skip
    assert x.shape == (n, learned.PRED_DIM) and base.shape == (n, 6) and np.allclose(base[0], [1, -0.5, 2, -1, 3, -1.5])


def _naive_patch(grid: npt.NDArray[Any], fwd: float, right: float) -> npt.NDArray[Any]:
    ci, cj = math.floor((20.0 - fwd) / 0.25), math.floor((right + 10.0) / 0.25)
    win = np.zeros((32, 32), np.uint8)
    for a in range(32):
        for b in range(32):
            r, c = ci - 16 + a, cj - 16 + b
            if 0 <= r < 80 and 0 <= c < 80:
                win[a, b] = grid[r, c]
    return np.stack([(win == k).reshape(8, 4, 8, 4).mean(axis=(1, 3)) for k in (1, 2)]).reshape(-1).astype(np.float32)


def test_patch_batch_equals_the_naive_window_everywhere() -> None:
    grid = np.random.default_rng(4).integers(0, 3, (80, 80)).astype(np.uint8)
    rng = np.random.default_rng(5)
    fwd, right = rng.uniform(-8, 28, 40), rng.uniform(-14, 14, 40)
    batch = learned.patch_batch(grid, fwd, right)
    for k in range(40):
        assert np.allclose(batch[k], _naive_patch(grid, fwd[k], right[k]), atol=1e-6), (fwd[k], right[k])


def test_weights_roundtrip_and_determinism(tmp_path: Path) -> None:
    path = _weights(tmp_path / "w.pt", seed=3)
    h1, h2 = learned.load_head(path), learned.load_head(path)
    x = np.random.default_rng(0).normal(size=(5, learned.PRED_DIM)).astype(np.float32)
    base = np.zeros((5, 6), np.float32)
    d1, s1 = h1.predict(x, base)
    d2, s2 = h2.predict(x, base)
    assert d1.shape == (5, 3, 2) and s1.shape == (5, 3) and np.array_equal(d1, d2) and np.array_equal(s1, s2)
    xa = np.random.default_rng(1).normal(size=(4, learned.ASSOC_DIM)).astype(np.float32)
    pa = h1.assoc_prob(xa)
    assert np.array_equal(pa, h2.assoc_prob(xa)) and ((pa > 0) & (pa < 1)).all() and h1.assoc_min_p == 0.5
    bad = tmp_path / "bad.pt"
    bad.write_bytes(b"not a weights file")
    with pytest.raises(Exception, match=r".+"):
        learned.load_head(bad)


def test_path_metrics_matches_constant_velocity_when_the_residual_is_zero() -> None:
    # an item 6 m ahead, 0.5 m right, walking toward us at 1 m/s; we walk at 1.4 m/s
    disp = np.array([[-1.0, 0.0], [-2.0, 0.0], [-3.0, 0.0]])
    cpa, ts, on, ttc = learned.path_metrics(6.0, 0.5, disp, 1.4, 0.9, 0.3, 8.0, interval)
    assert on and cpa < 0.6 and abs(ts - 6.0 / 2.4) < 0.1  # relative closing 2.4 m/s
    assert ttc is not None and 0.0 < ttc < ts + 0.2
    cpa2, ts2, on2, ttc2 = learned.path_metrics(6.0, 3.0, np.zeros((3, 2)), 0.0, 0.9, 0.3, 8.0, interval)
    assert not on2 and ttc2 is None and ts2 == 0.0 and abs(cpa2 - math.hypot(6.0, 3.0)) < 1e-9


def test_rule_is_default_and_has_no_learned_keys() -> None:
    a, b = WorldTracks(None, 0.6, 118.0), WorldTracks({"model": "rule"}, 0.6, 118.0)
    ra, rb = _walk(a, 4, _scene), _walk(b, 4, _scene)
    assert ra == rb and a.head is None and a.model_active == "rule"
    assert all("predPath" not in row for frame in ra for row in frame)


def test_rule_ignores_an_existing_weights_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HACKEYE_TRACKS_WEIGHTS", str(_weights(tmp_path / "w.pt", seed=1)))
    base = _walk(WorldTracks(None, 0.6, 118.0), 4, _scene)
    again = _walk(WorldTracks({"model": "rule", "learnedWeights": str(tmp_path / "w.pt")}, 0.6, 118.0), 4, _scene)
    assert base == again


def test_learned_writes_predpath_and_keeps_everything_else(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HACKEYE_TRACKS_WEIGHTS", str(_weights(tmp_path / "w.pt")))  # zero predictor = constant velocity
    rule = _walk(WorldTracks(None, 0.6, 118.0), 5, _scene)
    wt = WorldTracks({"model": "learned"}, 0.6, 118.0)
    assert wt.head is not None and wt.model_active == "learned" and wt.fallback is None
    out = _walk(wt, 5, _scene, kinds=np.zeros((80, 80), np.uint8))
    for fr_r, fr_l in zip(rule, out, strict=True):
        assert [r["id"] for r in fr_r] == [r["id"] for r in fr_l]
        for r, row in zip(fr_r, fr_l, strict=True):
            pp = row["predPath"]
            assert pp is None or (
                len(pp) == 3 and [p["s"] for p in pp] == [1.0, 2.0, 3.0] and all(p["sigmaM"] > 0 for p in pp)
            )
            same = {k: v for k, v in row.items() if k not in ("predPath", "cpaM", "cpaS", "onCourse", "ttcS")}
            assert same == {k: v for k, v in r.items() if k not in ("cpaM", "cpaS", "onCourse", "ttcS")}
    last_r, last_l = rule[-1][0], out[-1][0]
    assert last_l["predPath"] is not None
    # a zero residual is the constant-velocity path: the same course test (within the rounding of the 1-second knots)
    assert last_l["onCourse"] == last_r["onCourse"] and abs(last_l["cpaM"] - last_r["cpaM"]) < 0.25
    # the world-track columns of the other fields stay (0 drift of identity, position and speed)


def test_learned_is_deterministic(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HACKEYE_TRACKS_WEIGHTS", str(_weights(tmp_path / "w.pt", seed=5)))
    grid = np.random.default_rng(2).integers(0, 3, (80, 80)).astype(np.uint8)
    a = _walk(WorldTracks({"model": "learned"}, 0.6, 118.0), 4, _scene, kinds=grid)
    b = _walk(WorldTracks({"model": "learned"}, 0.6, 118.0), 4, _scene, kinds=grid)
    assert a == b


def test_fallback_without_weights(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HACKEYE_TRACKS_WEIGHTS", str(tmp_path / "missing.pt"))
    with caplog.at_level(logging.WARNING, logger="hackeye.worldtracks"):
        wt = WorldTracks({"model": "learned", "learnedWeights": str(tmp_path / "missing.pt")}, 0.6, 118.0)
    assert wt.head is None and wt.model_active == "rule" and wt.fallback and "missing.pt" in wt.fallback
    assert any("using 'rule'" in r.message for r in caplog.records)
    assert _walk(wt, 3, _scene) == _walk(WorldTracks(None, 0.6, 118.0), 3, _scene)


def test_unknown_model_is_an_error() -> None:
    with pytest.raises(ValueError, match="model"):
        WorldTracks({"model": "nope"}, 0.6, 118.0)


def test_learned_association_reidentifies_after_a_gap(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(
        "HACKEYE_TRACKS_WEIGHTS", str(_weights(tmp_path / "w.pt"))
    )  # p = sigmoid(4) for every pair in the pre-gate

    def items(t: float) -> list[tuple[int, float, float, dict[str, Any]]]:
        return [(1 if t < 2.0 else 2, 1.0, 14.0, POLE)] if not 2.0 <= t < 3.0 else []

    out = _walk(WorldTracks({"model": "learned"}, 0.6, 118.0), 5, items)
    assert {o[0]["id"] for o in out if o} == {"W1"}
    # a threshold above the stored probability: the new image track starts a new world track
    out2 = _walk(WorldTracks({"model": "learned", "assocMinP": 0.999}, 0.6, 118.0), 5, items)
    assert len({o[0]["id"] for o in out2 if o}) >= 2


def test_collect_hook_sees_candidate_pairs() -> None:
    wt = WorldTracks(None, 0.6, 118.0)
    seen: list[Any] = []
    wt.collect = lambda t, rows: seen.extend(rows)

    def items(t: float) -> list[tuple[int, float, float, dict[str, Any]]]:
        return [(1 if t < 2.0 else 2, 1.0, 14.0, POLE)] if not 2.0 <= t < 3.0 else []

    _walk(wt, 5, items)
    assert seen and all(len(r[3]) == learned.ASSOC_DIM for r in seen)


def test_tiny_collision_rerun_writes_predpath(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import importlib

    import collision as col

    wf = importlib.import_module("tests.worldtracks_fixtures")  # legacy helper: not type-checked

    monkeypatch.setenv("HACKEYE_TRACKS_WEIGHTS", str(_weights(tmp_path / "w.pt", seed=7)))
    cfg_rule = copy.deepcopy(col.load_config())
    _m, doc_r, ev_r = wf.run_window("chest0004_review7", 0, "depth", cfg_rule)
    cfg = copy.deepcopy(cfg_rule)
    cfg["worldTracks"]["model"] = "learned"
    _m, doc, ev = wf.run_window("chest0004_review7", 0, "depth", cfg)
    assert doc["worldTracksSettings"]["modelActive"] == "learned" and "modelActive" not in doc_r["worldTracksSettings"]
    rows = [w for fr in doc["frames"] for w in fr.get("worldTracks", [])]
    assert rows and any(w["predPath"] for w in rows)
    assert all("predPath" not in w for fr in doc_r["frames"] for w in fr.get("worldTracks", []))
    assert ev["events"] == ev_r["events"]  # shadow mode: speech and beeps never read the world tracks' paths
