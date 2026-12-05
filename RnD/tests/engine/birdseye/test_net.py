"""engine.birdseye.net (v26.4.5): the refiner network, the threshold rule, the scores from counts and the checkpoint round trip.

The training / evaluation tools live in HackEye-Models learned/birdseye (their tests too)."""

# ruff: noqa: E501

from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np
import pytest
import torch

from engine import reference as ref
from engine.birdseye import net as bm

if TYPE_CHECKING:
    from pathlib import Path

FWD, _ = bm.ego_axes()
BAND = bm.band_index(FWD)
SMALL = (6, 8, 10, 12)


# ---- model ------------------------------------------------------------------------------------------------------------


def test_shapes_heads_and_size() -> None:
    net = bm.BirdsEyeNet()
    x = torch.rand(2, bm.IN_CH, 200, 200)
    out = net(x)
    assert out.shape == (2, 3, 200, 200)
    pk, po = bm.probabilities(out)
    assert pk.shape == po.shape == (2, 200, 200) and float(pk.min()) >= 0 and float(po.max()) <= 1
    assert 0.5e6 < net.n_params() < 2.5e6
    assert bm.BirdsEyeNet(widths=SMALL)(x[:1]).shape == (
        1,
        3,
        200,
        200,
    )  # not a multiple of 8 either way: padded and cropped


def test_to_input_appends_the_coordinate_channels_and_scales_uint8() -> None:
    x = torch.full((1, bm.STACK_CH, 200, 200), 255, dtype=torch.uint8)
    z = bm.to_input(x)
    assert z.shape == (1, bm.IN_CH, 200, 200) and float(z[0, 0, 0, 0]) == 1.0
    assert float(z[0, 18, 0, 0]) == pytest.approx(20.0 / 20.0) and float(z[0, 18, 199, 0]) == pytest.approx(0.1 / 20.0)
    assert float(z[0, 19, 0, 0]) == pytest.approx(-10.0 / 10.0) and float(z[0, 19, 0, 199]) == pytest.approx(9.9 / 10.0)
    z20 = bm.to_input(
        torch.cat([x, torch.zeros(1, 2, 200, 200, dtype=torch.uint8)], dim=1)
    )  # stored coordinates are ignored
    assert torch.equal(z, z20)


def test_quantise_round_trips_within_half_a_step() -> None:
    v = np.random.default_rng(0).random((18, 4, 4)).astype(np.float32)
    assert np.abs(bm.quantise(v).astype(np.float32) / 255.0 - v).max() <= 0.5 / 255 + 1e-6


# ---- the rule and the scores from counts ----------------------------------------------------------------------------------


def test_decide_unknown_object_surface_per_band() -> None:
    thr = {"bands": [0, 5, 10, 15, 20], "tauKnown": [0.5, 0.5, 0.9, 0.5], "tauObj": [0.5, 0.5, 0.5, 0.2]}
    ahead = np.array([1.0, 6.0, 6.0, 12.0, 12.0, 17.0, 17.0])
    pk = np.array([0.4, 0.6, 0.6, 0.8, 0.95, 0.6, 0.6])
    po = np.array([0.9, 0.7, 0.3, 0.9, 0.9, 0.25, 0.1])
    got = bm.decide(pk, po, ahead, thr)
    assert got.tolist() == [255, 2, 1, 255, 2, 2, 1]


def test_confusion_and_scores_equal_map_band_scores() -> None:
    rng = np.random.default_rng(1)
    lab = rng.choice([255, 1, 2], size=(6, 200, 200), p=[0.2, 0.5, 0.3]).astype(np.uint8)
    rf = rng.choice([255, 1, 2], size=(6, 200, 200), p=[0.3, 0.4, 0.3]).astype(np.uint8)
    want = ref.map_band_scores(lab, rf, FWD, bm.BANDS_M)
    conf = bm.confusion_by_band(lab, rf, BAND, 4)
    for b, w in enumerate(want):
        s = bm.scores_from_confusion(conf[b])
        assert s["cells"] == w["cells"]
        for mine, theirs in (
            ("objPrecision", "objectPrecision"),
            ("objRecall", "objectRecall"),
            ("objIoU", "objectIoU"),
            ("surfaceAgree", "surfaceAgreement"),
            ("labUnknownShare", "labUnknownShare"),
        ):
            assert s[mine] == pytest.approx(w[theirs])


def test_choose_thresholds_picks_the_best_feasible_pair() -> None:
    bins = bm.BINS
    h = np.zeros((1, 3, bins, bins), dtype=np.int64)
    k_hi, o_lo, o_hi = bins - 2, 4, bins - 4  # a known cell, p_obj low / high
    h[0, 1, k_hi, o_lo] = 1000  # reference surface, the net says surface
    h[0, 2, k_hi, o_hi] = 100  # reference object, the net says object
    h[0, 1, k_hi, o_hi] = 20  # a few surface cells with a high object score
    h[0, 2, 5, o_hi] = 100  # reference objects the net is unsure it knows (low p_known)
    online = [{"surfaceAgree": 0.9, "refKnownObjIoU": 0.1}]
    thr, info = bm.choose_thresholds(h, online)
    assert info[0]["feasible"] == "both"
    s = bm.scores_from_confusion(bm.confusion_at(h[0], thr["tauKnown"][0], thr["tauObj"][0]))
    assert s["objIoU"] == pytest.approx(200 / 220) and s["surfaceAgree"] >= 0.9
    # an unreachable online bound falls back to the surface-only rule, then to the best surface agreement
    thr2, info2 = bm.choose_thresholds(h, [{"surfaceAgree": 0.9, "refKnownObjIoU": 0.99}])
    assert info2[0]["feasible"] == "surface"
    thr3, info3 = bm.choose_thresholds(h, [{"surfaceAgree": 1.5, "refKnownObjIoU": 0.0}])
    assert info3[0]["feasible"] == "none" and thr3["tauObj"] and thr2["tauKnown"]


def test_choose_thresholds_every_group_must_meet_the_bound() -> None:
    bins = bm.BINS
    easy = np.zeros((1, 3, bins, bins), dtype=np.int64)
    easy[0, 1, 60, 4] = 1000
    easy[0, 2, 60, 58] = 100
    hard = easy.copy()
    hard[0, 1, 60, 58] = (
        300  # surface cells the net calls object with a high score: a low tau_obj costs surface agreement here
    )
    hard[0, 2, 60, 40] = 100  # objects it is only moderately sure of
    online = [{"surfaceAgree": 0.99, "refKnownObjIoU": 0.0}]
    _, info_single = bm.choose_thresholds(easy, online)
    thr, info = bm.choose_thresholds([easy, hard], [online, online], slack=0.0)
    s = bm.scores_from_confusion(bm.confusion_at(hard[0], thr["tauKnown"][0], thr["tauObj"][0]))
    assert info[0]["feasible"] in ("both", "surface") and info_single[0]["feasible"] == "both"
    assert info[0]["feasible"] != "both" or s["surfaceAgree"] >= 0.99


def test_checkpoint_round_trip(tmp_path: Path) -> None:
    torch.manual_seed(0)
    net = bm.BirdsEyeNet(widths=SMALL)
    thr = bm.default_thresholds()
    bm.save_checkpoint(tmp_path / "w.pt", net, thr)
    net2, thr2 = bm.load_checkpoint(tmp_path / "w.pt")
    assert net2.widths == SMALL and thr2 == thr
    x = torch.rand(1, bm.IN_CH, 200, 200)
    assert torch.allclose(net.eval()(x), net2.eval()(x))
