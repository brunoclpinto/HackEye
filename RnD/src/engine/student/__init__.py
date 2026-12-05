"""Perception student (v26.4.2): one network, two heads (48-class seg + ray-range depth) on the production input.

Training / evaluation / export tools live in HackEye-Models ``learned/student/``; see README.md here.
"""

from __future__ import annotations

from engine.student.losses import depth_loss, seg_distill_loss, seg_gt_loss, silog_l1_terms
from engine.student.model import DepthHead, Student, load_base, make_tiny_base

__all__ = [
    "DepthHead",
    "Student",
    "depth_loss",
    "load_base",
    "make_tiny_base",
    "seg_distill_loss",
    "seg_gt_loss",
    "silog_l1_terms",
]
