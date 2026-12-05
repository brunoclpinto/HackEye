"""The perception student: the current app seg model (Ultralytics ``task='semantic'``) plus a depth head.

``Student`` wraps a ``SemanticSegmentationModel`` (backbone + neck + ``SemanticSegment`` head) and runs its layers
itself so that it can also read the stride-4 feature (layer 2) for the depth head. The seg path is the Ultralytics path
unchanged: the seg logits of a freshly built ``Student`` equal the wrapped model's own output
(``tests/engine/student/test_model.py``).

Input: RGB float ``(B, 3, H, W)`` in 0..1, ``H`` and ``W`` multiples of 32 (1280x736 landscape, 736x1280 portrait).
Output: ``(seg, depth)``: seg logits ``(B, nc, H/8, W/8)`` and the ray range in metres ``(B, 1, H/4, W/4)``.
"""

from __future__ import annotations

import copy
import math
from typing import Any, cast

import torch
from torch import nn
from torch.nn import functional

__all__ = [
    "DepthHead",
    "Student",
    "load_base",
    "load_student",
    "make_narrow_base",
    "make_tiny_base",
    "save_weights",
    "slice_init",
]

P2_LAYER = 2  # stride-4 feature of the yolo26 semantic backbone (C3k2 after the second stride-2 conv)
MIN_RANGE_M = 0.05


def load_base(path: str) -> nn.Module:
    """The ``SemanticSegmentationModel`` of an Ultralytics semantic checkpoint (float32, eval)."""
    from ultralytics import YOLO  # type: ignore[attr-defined]

    yolo = YOLO(path)
    if yolo.task != "semantic":
        raise ValueError(f"{path} has task {yolo.task!r}, expected 'semantic'")
    net: Any = yolo.model
    return cast("nn.Module", net.float().eval())


def make_tiny_base(nc: int = 5) -> nn.Module:
    """A randomly initialised 'n' semantic model (tests; no weights needed, no download)."""
    from ultralytics.nn.tasks import SemanticSegmentationModel

    net: Any = SemanticSegmentationModel("yolo26n-sem.yaml", nc=nc, verbose=False)  # type: ignore[no-untyped-call]
    return cast("nn.Module", net.float().eval())


def make_narrow_base(base: nn.Module, width: float, depth: float | None = None) -> nn.Module:
    """A randomly initialised semantic model with the architecture of ``base`` but another width multiplier (v26.4.9).

    ``base`` keeps its yaml (``base.yaml``, scale ``m``); the scale's width becomes ``width`` (1.0 = the release's
    channels, 0.625 = 64 -> 40 base channels), the depth multiplier stays unless ``depth`` is given."""
    from ultralytics.nn.tasks import SemanticSegmentationModel

    cfg: Any = copy.deepcopy(cast("Any", base).yaml)
    scale = cfg["scale"]
    d, _w, mx = cfg["scales"][scale]
    cfg["scales"][scale] = [d if depth is None else depth, width, mx]
    net: Any = SemanticSegmentationModel(cfg, ch=3, nc=int(cfg["nc"]), verbose=False)  # type: ignore[no-untyped-call]
    return cast("nn.Module", net.float().eval())


def slice_init(narrow: nn.Module, wide: dict[str, torch.Tensor]) -> tuple[int, int]:
    """Copy the leading slice of every tensor of ``wide`` (a state dict) into ``narrow`` where the names match and every
    dimension of the target fits inside the source; returns ``(copied, total)`` tensors. Equal shapes copy whole."""
    own = narrow.state_dict()
    copied = 0
    for k, v in own.items():
        src = wide.get(k)
        if src is None or src.ndim != v.ndim or any(a > b for a, b in zip(v.shape, src.shape, strict=True)):
            continue
        v.copy_(src[tuple(slice(0, n) for n in v.shape)])
        copied += 1
    narrow.load_state_dict(own)
    return copied, len(own)


def _conv(c_in: int, c_out: int, k: int) -> nn.Sequential:
    return nn.Sequential(
        nn.Conv2d(c_in, c_out, k, padding=k // 2, bias=False), nn.BatchNorm2d(c_out), nn.SiLU(inplace=True)
    )


def _inv_softplus(y: float) -> float:
    return y + math.log(-math.expm1(-y))


class DepthHead(nn.Module):
    """Light FPN decoder over the neck features: P4 (stride 16) is merged into P3 (stride 8), then into P2 (stride 4);
    output ``softplus`` ray range in metres at stride 4."""

    def __init__(self, ch_p2: int, ch_p3: int, ch_p4: int, width: int = 64, init_range_m: float = 8.0) -> None:
        super().__init__()
        self.width = width
        self.lat4 = _conv(ch_p4, width, 1)
        self.lat3 = _conv(ch_p3, width, 1)
        self.lat2 = _conv(ch_p2, width, 1)
        self.fuse3 = _conv(width, width, 3)
        self.fuse2 = _conv(width, width, 3)
        self.out = nn.Sequential(_conv(width, width // 2, 3), nn.Conv2d(width // 2, 1, 1))
        last = cast("nn.Conv2d", self.out[1])
        nn.init.zeros_(last.weight)
        nn.init.constant_(cast("torch.Tensor", last.bias), _inv_softplus(init_range_m))

    def forward(self, p2: torch.Tensor, p3: torch.Tensor, p4: torch.Tensor) -> torch.Tensor:
        x = functional.interpolate(self.lat4(p4), scale_factor=2.0, mode="nearest") + self.lat3(p3)
        x = self.fuse3(x)
        x = functional.interpolate(x, scale_factor=2.0, mode="nearest") + self.lat2(p2)
        raw = self.out(self.fuse2(x))
        return functional.softplus(raw.float()) + MIN_RANGE_M


class Student(nn.Module):
    """Ultralytics semantic backbone + neck + seg head, plus a ``DepthHead`` on the same features."""

    def __init__(self, base: nn.Module, depth_width: int = 64) -> None:
        super().__init__()
        self.base = base
        layers = cast("nn.Sequential", base.model)
        self.head_index = len(layers) - 1
        head: Any = layers[-1]
        self._feat_from: list[int] = [int(i) for i in head.f]
        needed = {P2_LAYER, *self._feat_from}
        for m in list(layers)[: self.head_index]:
            f = cast("Any", m).f
            needed.update(j for j in ([f] if isinstance(f, int) else f) if j >= 0)
        self._keep = needed
        self.nc = int(head.nc)
        was_training = self.training
        self.eval()
        with torch.no_grad():
            p2, p3, p4 = self.features(torch.zeros(1, 3, 64, 64))
        self.train(was_training)
        self.depth_head = DepthHead(p2.shape[1], p3.shape[1], p4.shape[1], depth_width)

    def features(self, x: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
        """Run the layers before the head; returns ``(p2, p3, p4)`` = strides 4, 8, 16 (the head's own two inputs are
        p3 and p4 in the order of its ``f``)."""
        layers = cast("nn.Sequential", self.base.model)
        y: list[Any] = []
        for m in layers[: self.head_index]:
            node: Any = m
            f = node.f
            inp: Any = x
            if f != -1:
                inp = y[f] if isinstance(f, int) else [x if j == -1 else y[j] for j in f]
            x = node(inp)
            y.append(x if node.i in self._keep else None)
        p2 = cast("torch.Tensor", y[P2_LAYER])
        p3, p4 = (cast("torch.Tensor", y[i]) for i in self._feat_from)
        return p2, p3, p4

    def forward(self, x: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
        p2, p3, p4 = self.features(x)
        head = cast("nn.Module", cast("nn.Sequential", self.base.model)[-1])
        out = head([p3, p4])
        seg = out[0] if isinstance(out, (tuple, list)) else out
        return cast("torch.Tensor", seg), self.depth_head(p2, p3, p4)

    def param_groups(self, lr_backbone: float, lr_seg_head: float, lr_depth: float) -> list[dict[str, Any]]:
        """Optimiser groups: backbone + neck, seg head, depth head."""
        layers = cast("nn.Sequential", self.base.model)
        backbone = [p for m in layers[: self.head_index] for p in m.parameters()]
        seg = list(layers[-1].parameters())
        return [
            {"params": backbone, "lr": lr_backbone, "name": "backbone"},
            {"params": seg, "lr": lr_seg_head, "name": "seg_head"},
            {"params": list(self.depth_head.parameters()), "lr": lr_depth, "name": "depth_head"},
        ]

    def freeze_base(self, frozen: bool) -> None:
        """Freeze (or release) the backbone + neck and the seg head."""
        for p in self.base.parameters():
            p.requires_grad_(not frozen)

    def teacher(self) -> nn.Module:
        """A frozen eval copy of the wrapped model (the distillation teacher)."""
        t = copy.deepcopy(self.base).eval()
        for p in t.parameters():
            p.requires_grad_(False)
        return t


def save_weights(student: Student, path: str, extra: dict[str, Any] | None = None) -> None:
    """Weights-only checkpoint ``{"state": state_dict, "depthWidth": ..., **extra}``.

    ``baseWidth`` / ``baseDepth`` in ``extra`` mark a narrowed student (see ``make_narrow_base``)."""
    torch.save({"state": student.state_dict(), "depthWidth": student.depth_head.width, **(extra or {})}, path)


def load_student(path: str, base: nn.Module, map_location: str = "cpu") -> Student:
    """A ``Student`` built on ``base`` (same architecture as the one trained) with the weights of ``path``."""
    ck = torch.load(path, map_location=map_location, weights_only=False)
    if ck.get("baseWidth") is not None:  # a narrowed student (v26.4.9): same yaml as ``base``, another width
        base = make_narrow_base(base, float(ck["baseWidth"]), ck.get("baseDepth"))
    student = Student(base, int(ck.get("depthWidth", 64)))
    student.load_state_dict(ck["state"])
    return student
