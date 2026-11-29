"""Losses of the perception student (v26.4.2).

Depth: scale-invariant log loss (``lam``, 0.5 in training) + L1 on the log range, on valid pixels, with an optional
per-pixel weight (the range-band weights of ``labels.band_weights``). Seg: distillation from the frozen teacher (KL of
the softmax at T=1 + CE on the teacher argmax) and CE on the curated masks (ignore 255).
"""

from __future__ import annotations

import torch
from torch.nn import functional

__all__ = ["depth_loss", "seg_distill_loss", "seg_gt_loss", "silog_l1_terms"]

EPS = 1e-6


def silog_l1_terms(
    pred: torch.Tensor,
    target: torch.Tensor,
    valid: torch.Tensor,
    weight: torch.Tensor | None = None,
    lam: float = 0.5,
) -> tuple[torch.Tensor, torch.Tensor]:
    """``(silog, l1)``, each a scalar: per image over its valid pixels, averaged over the images that have any.

    ``d = log(pred) - log(target)``; ``silog = E[d^2] - lam * E[d]^2`` (``lam = 1`` is invariant to a global scale of
    ``pred``), ``l1 = E|d|``. ``E`` is the ``weight``-weighted mean (weights default to 1). Shapes ``(B, ..)`` all
    equal."""
    d = torch.log(pred.float().clamp_min(EPS)) - torch.log(target.float().clamp_min(EPS))
    w = valid.float() if weight is None else valid.float() * weight.float()
    w = w.flatten(1)
    d = d.flatten(1)
    n = w.sum(1)
    has = n > 0
    if not bool(has.any()):
        zero = pred.sum() * 0.0
        return zero, zero
    nn_ = n.clamp_min(EPS)
    mean = (w * d).sum(1) / nn_
    sq = (w * d * d).sum(1) / nn_
    absd = (w * d.abs()).sum(1) / nn_
    silog = (sq - lam * mean * mean)[has].mean()
    return silog, absd[has].mean()


def depth_loss(
    pred: torch.Tensor,
    target: torch.Tensor,
    valid: torch.Tensor,
    weight: torch.Tensor | None = None,
    lam: float = 0.5,
    l1_weight: float = 1.0,
) -> torch.Tensor:
    silog, l1 = silog_l1_terms(pred, target, valid, weight, lam)
    return silog + l1_weight * l1


def seg_distill_loss(
    student: torch.Tensor, teacher: torch.Tensor, kl_weight: float = 1.0, ce_weight: float = 1.0
) -> torch.Tensor:
    """KL(teacher || student) of the per-pixel softmax (T = 1) + CE on the teacher argmax; logits ``(B, nc, h, w)``."""
    s = student.float()
    t = teacher.float()
    kl = functional.kl_div(functional.log_softmax(s, 1), functional.softmax(t, 1), reduction="none").sum(1).mean()
    ce = functional.cross_entropy(s, t.argmax(1))
    return kl_weight * kl + ce_weight * ce


def seg_gt_loss(logits: torch.Tensor, target: torch.Tensor, ignore_index: int = 255) -> torch.Tensor:
    """CE of ``logits`` (``(B, nc, h, w)``) against ``target`` (``(B, H, W)`` long, ``ignore_index`` ignored); the
    logits are bilinearly upsampled to the target size. Zero when nothing is labelled."""
    if not bool((target != ignore_index).any()):
        return logits.sum() * 0.0
    up = functional.interpolate(logits.float(), size=target.shape[-2:], mode="bilinear", align_corners=False)
    return functional.cross_entropy(up, target, ignore_index=ignore_index)
