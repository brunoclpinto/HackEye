"""The perception student as a Lab model (v26.4.3): one network, seg logits and metric ray range from one forward.

``StudentRunner`` mirrors ``SegmentationModel.predict_class_grid`` (same arguments, same class-id output) and adds
``predict_range`` for the depth head. The two calls share one forward when they get the same letterboxed array object,
so a run whose seg model and depth model are the student pays for one pass per frame.

A student checkpoint is ``Student-*.pt`` (HackEye-Models ``models/``; ``{"state", "depthWidth"}``, see
``engine.student.model``); it holds the weights only, so the base architecture comes from an Ultralytics semantic
checkpoint (``base_path``).
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, cast

import numpy as np
import numpy.typing as npt
import torch
from torch.nn import functional

from engine.infer.segmentation import mapping as safety_mapping
from engine.student.model import load_base, load_student

__all__ = ["StudentRunner", "is_student_checkpoint"]

NAME_PREFIX = "Student-"


def is_student_checkpoint(path: str) -> bool:
    """True for a student weights file: its name starts with ``Student-`` and it holds ``state`` and ``depthWidth``."""
    if not Path(path).name.startswith(NAME_PREFIX):
        return False
    try:
        ck = torch.load(path, map_location="cpu", weights_only=False)
    except Exception:  # not a torch file: Ultralytics will say so
        return False
    return isinstance(ck, dict) and "state" in ck and "depthWidth" in ck


class StudentRunner:
    def __init__(self, weights: str, base_path: str, device: torch.device) -> None:
        self.device = device
        base = load_base(base_path)
        raw_names: Any = cast("Any", base).names
        self.names: list[str] = [str(n) for n in raw_names.values()]
        self.net = load_student(weights, base, "cpu").to(device).eval()
        self._last: tuple[Any, torch.Tensor, torch.Tensor] | None = None
        mapping = safety_mapping.select_mapping(self.names)
        print(f"[models] student {Path(weights).name}: safety mapping {mapping.name}", file=sys.stderr)

    def forward(self, letterboxed_rgb: npt.NDArray[Any]) -> tuple[torch.Tensor, torch.Tensor]:
        """``(seg logits (1, nc, H/8, W/8), ray range metres (1, 1, H/4, W/4))`` of an RGB uint8 ``(H, W, 3)`` image.
        The result of the last call is kept; the same array object again does not run the network again."""
        if self._last is not None and self._last[0] is letterboxed_rgb:
            return self._last[1], self._last[2]
        x = torch.from_numpy(np.ascontiguousarray(letterboxed_rgb)).to(self.device)
        x = x.permute(2, 0, 1).unsqueeze(0).float() / 255.0
        cuda = self.device.type == "cuda"
        with torch.inference_mode(), torch.autocast(self.device.type, dtype=torch.bfloat16, enabled=cuda):
            seg, depth = self.net(x)
        self._last = (letterboxed_rgb, seg, depth)
        return seg, depth

    def predict_class_grid(self, letterboxed_rgb: npt.NDArray[Any], dst_w: int, dst_h: int) -> npt.NDArray[Any]:
        """A ``(dst_h, dst_w)`` numpy array of class ids (logits upsampled bilinearly, then argmax)."""
        seg, _ = self.forward(letterboxed_rgb)
        up = functional.interpolate(seg.float(), size=(dst_h, dst_w), mode="bilinear", align_corners=False)
        ids = up.argmax(dim=1)[0]
        out: npt.NDArray[Any] = ids.to(torch.uint8 if up.shape[1] <= 256 else torch.int32).cpu().numpy()
        return out

    def predict_range(self, letterboxed_rgb: npt.NDArray[Any]) -> npt.NDArray[np.float32]:
        """The ray range in metres ``(H/4, W/4)`` of the same input (shared forward with ``predict_class_grid``)."""
        _, depth = self.forward(letterboxed_rgb)
        out: npt.NDArray[np.float32] = depth[0, 0].float().cpu().numpy()
        return out
