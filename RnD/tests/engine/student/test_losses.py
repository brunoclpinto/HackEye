"""``engine.student.losses`` (v26.4.2)."""

from __future__ import annotations

import pytest
import torch

from engine.student import losses


def _pair() -> tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
    g = torch.Generator().manual_seed(0)
    target = torch.rand(2, 8, 10, generator=g) * 20 + 1
    pred = target * torch.exp(torch.randn(2, 8, 10, generator=g) * 0.2)
    return pred, target, torch.ones(2, 8, 10, dtype=torch.bool)


def test_depth_loss_zero_for_perfect_prediction() -> None:
    _, target, valid = _pair()
    assert float(losses.depth_loss(target.clone(), target, valid)) == pytest.approx(0.0, abs=1e-6)
    silog, l1 = losses.silog_l1_terms(target.clone(), target, valid)
    assert float(silog) == pytest.approx(0.0, abs=1e-6)
    assert float(l1) == pytest.approx(0.0, abs=1e-6)


def test_scale_invariant_term_ignores_a_global_scale() -> None:
    pred, target, valid = _pair()
    w = torch.rand(2, 8, 10) + 0.5
    base, _ = losses.silog_l1_terms(pred, target, valid, w, lam=1.0)
    scaled, _ = losses.silog_l1_terms(pred * 3.7, target, valid, w, lam=1.0)
    assert float(scaled) == pytest.approx(float(base), rel=1e-4)
    half, _ = losses.silog_l1_terms(pred, target, valid, w, lam=0.5)
    half_scaled, _ = losses.silog_l1_terms(pred * 3.7, target, valid, w, lam=0.5)
    assert float(half_scaled) > float(half)  # lam 0.5 still pays for the scale
    _, l1 = losses.silog_l1_terms(pred, target, valid)
    _, l1_scaled = losses.silog_l1_terms(pred * 3.7, target, valid)
    assert float(l1_scaled) > float(l1)  # the L1 term pins the scale


def test_masks_and_weights_are_respected() -> None:
    pred, target, valid = _pair()
    valid[:, :, 5:] = False
    ref = losses.depth_loss(pred, target, valid)
    bad = pred.clone()
    bad[:, :, 5:] = 1e6  # garbage on the invalid pixels
    assert float(losses.depth_loss(bad, target, valid)) == pytest.approx(float(ref), rel=1e-6)
    w = torch.ones_like(pred)
    w[:, :, :2] = 0.0  # zero weight = ignored as well
    only = torch.zeros_like(valid)
    only[:, :, 2:5] = True
    a = losses.depth_loss(pred, target, valid, w)
    b = losses.depth_loss(pred, target, only)
    assert float(a) == pytest.approx(float(b), rel=1e-6)


def test_no_valid_pixels_is_zero_with_a_gradient() -> None:
    pred = (torch.rand(2, 4, 4) + 1).requires_grad_(True)
    loss = losses.depth_loss(pred, torch.ones(2, 4, 4), torch.zeros(2, 4, 4, dtype=torch.bool))
    loss.backward()  # type: ignore[no-untyped-call]
    assert float(loss) == 0.0
    assert pred.grad is not None
    assert float(pred.grad.abs().sum()) == 0.0


def test_depth_loss_gradient_pulls_towards_the_target() -> None:
    _, target, valid = _pair()
    pred = (target * 1.5).requires_grad_(True)
    losses.depth_loss(pred, target, valid).backward()  # type: ignore[no-untyped-call]
    assert pred.grad is not None
    assert bool((pred.grad > 0).all())  # too far everywhere: decreasing the prediction lowers the loss


def test_seg_distill_loss() -> None:
    logits = torch.randn(2, 6, 4, 5)
    same = losses.seg_distill_loss(logits, logits.clone(), ce_weight=0.0)
    assert float(same) == pytest.approx(0.0, abs=1e-6)  # KL of identical distributions
    sharp = logits * 60
    ce_only = losses.seg_distill_loss(sharp, sharp, kl_weight=0.0)
    assert float(ce_only) < 0.05  # CE on its own argmax of a sharp distribution
    other = torch.randn(2, 6, 4, 5)
    assert float(losses.seg_distill_loss(logits, other)) > float(same)


def test_seg_gt_loss_ignores_255() -> None:
    logits = torch.randn(2, 5, 4, 6)
    target = torch.full((2, 8, 12), 255, dtype=torch.long)
    assert float(losses.seg_gt_loss(logits, target)) == 0.0
    target[:, :4] = 2
    assert float(losses.seg_gt_loss(logits, target)) > 0.0
    confident = torch.zeros(2, 5, 4, 6)
    confident[:, 2] = 20.0
    assert float(losses.seg_gt_loss(confident, target)) < 1e-3
