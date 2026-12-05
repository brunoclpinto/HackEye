"""engine.decision.tuning (v26.4.8) on synthetic rows: targets, rehearsal, fine-tune, thresholds, review counts, balancing.

CPU, tiny sizes. The training tool that drives it (train.py, folds, release) lives in HackEye-Models learned/decision."""

# ruff: noqa: E501
from __future__ import annotations

import numpy as np

from engine.decision import N_FEATURES
from engine.decision import tuning as tu
from tests.decision_rows import make_rows


def test_targets_and_masks() -> None:
    a = make_rows(50, 0, "train", "A")
    y, m = tu.lab_targets(a)
    assert y.shape == m.shape == (50, 3) and (m[:, :2] == 1).all() and set(np.unique(m[:, 2])) <= {0.0, tu.AUX_WEIGHT}
    a["rBeep"][:5], a["rSpeak"][:5] = 1, 0
    ry, rm = tu.review_targets(a)
    assert (
        rm[:5, 0].tolist() == [1] * 5
        and ry[:5, 0].tolist() == [1] * 5
        and ry[:5, 1].tolist() == [0] * 5
        and rm[5:, :2].sum() == 0
    )
    d = tu.danger(a)
    assert len(d["X"]) == int((a["yDanger"] == 1).sum()) and len(d["frame"]) == len(d["X"])


def test_replay_is_stratified_and_deterministic() -> None:
    a = tu.danger(make_rows(400, 0, "train", "A"))
    r1, r2 = tu.make_replay(a, 80, seed=3), tu.make_replay(a, 80, seed=3)
    assert (
        np.array_equal(r1["X"], r2["X"], equal_nan=True) and 0 < len(r1["X"]) <= 80 and r1["X"].shape[1] == N_FEATURES
    )
    assert set(np.unique(r1["y"][:, 0])) == {0.0, 1.0}


def test_finetune_moves_towards_the_reviews_and_is_deterministic() -> None:
    from engine.decision import fit
    from engine.decision.features import column_stats, model_input

    a = tu.danger(make_rows(300, 0, "train", "A"))
    mu, sd = column_stats(a["X"])
    p0 = fit.init_params(seed=0)
    p0 = fit.adam_fit(p0, model_input(a["X"], mu, sd), *tu.lab_targets(a), epochs=60)
    h0 = tu.build_head(p0, mu, sd, {})
    rev = make_rows(80, 5, "review", "f")
    rev["rBeep"] = np.where(rev["yCollision"] == 1, 0, -1).astype(np.int8)  # the user removes every beep
    ry, rm = tu.review_targets(rev)
    replay = tu.make_replay(a, 100)
    p1 = tu.finetune(p0, mu, sd, {"X": rev["X"], "y": ry, "m": rm}, replay, {"epochs": 80})
    p2 = tu.finetune(p0, mu, sd, {"X": rev["X"], "y": ry, "m": rm}, replay, {"epochs": 80})
    assert all(np.array_equal(x, y) for x, y in zip(p1["w"], p2["w"], strict=True))
    h1 = tu.build_head(p1, mu, sd, {})
    sel = rev["yCollision"] == 1
    assert h1.probs(rev["X"][sel])[:, 0].mean() < h0.probs(rev["X"][sel])[:, 0].mean() - 0.1


def test_thresholds_ignore_missing_labels_and_follow_the_data() -> None:
    from engine.decision import fit
    from engine.decision.features import column_stats

    a = tu.danger(make_rows(200, 0, "val", "C"))
    mu, sd = column_stats(a["X"])
    # a head with a constant 0.3 beep probability: the best threshold is at or below 0.3 when the data has positives
    p = fit.init_params(seed=0)
    for w in p["w"]:
        w[:] = 0.0
    p["b"][-1][:] = np.log(0.3 / 0.7)
    h = tu.build_head(p, mu, sd, {})
    y, m = tu.lab_targets(a)
    thr = tu.choose_thresholds(h, {"X": a["X"], "y": y, "m": m}, None)
    assert thr["beep"] <= 0.3 and thr["speak"] <= 0.3
    assert tu.choose_thresholds(h, None, None) == {"beep": 0.5, "speak": 0.5} or set(
        tu.choose_thresholds(h, None, None)
    ) == {"beep", "speak"}


def test_review_counts() -> None:
    a = {"rBeep": np.array([1, 1, 0, 0, -1]), "rSpeak": np.array([-1, 1, -1, 0, 0])}
    c = tu.review_counts(a, np.array([1, 0, 1, 0, 0], bool), np.array([0, 1, 0, 1, 0], bool))
    assert (c["beepPos"], c["beepKept"], c["beepNeg"], c["beepWrongSaid"]) == (2, 1, 2, 1)
    assert (c["speakPos"], c["speakKept"], c["speakNeg"], c["speakWrongSaid"]) == (1, 1, 2, 1)


def test_balanced_raises_the_negatives_to_the_weight_of_the_positives() -> None:
    y = np.zeros((6, 3), np.float32)
    m = np.zeros((6, 3), np.float32)
    y[:4, 0], m[:5, 0] = 1, 1  # 4 positives, 1 negative on the beep output
    y[:2, 1], m[:2, 1] = 1, 1  # positives only on the speak output: untouched
    b = tu.balanced(y, m)
    assert b[4, 0] == 4.0 and b[:4, 0].tolist() == [1.0] * 4 and b[:2, 1].tolist() == [1.0, 1.0]
    assert float(b[:, 0][y[:, 0] <= 0.5].sum()) == float(b[:, 0][y[:, 0] > 0.5].sum())
