"""The student's on-disk dataset (HackEye-Models ``learned/student/build_dataset.py``) and its torch ``Dataset``.

Layout of ``<root>`` (``/student/<name>`` in the tools' container):

    meta.json        input size, label stride, class names, band edges / counts / weights, split lists
    index.jsonl      one item per line: ``{"id", "rec", "split", "kind", "t", "image", "label", "gt"}``
    images/<id>.jpg  the letterboxed model input (RGB, ``in_w x in_h``, black padding)
    labels/<id>.npz  ``rng`` uint16 centimetres on the landscape label grid (0 = invalid), ``teacher`` uint8 class map
    gt/<id>.png      uint8 class map (merged 48 classes, 255 ignore) of a curated frame (``kind == "gt"``)

``kind == "ref"`` items carry a reference range (and the teacher mask); ``kind == "gt"`` items a curated mask.
"""

from __future__ import annotations

import json
import random
from typing import TYPE_CHECKING, Any

import cv2
import numpy as np
import torch
from torch.utils.data import Dataset, Sampler

from engine.student import labels

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

__all__ = ["OrientedBatchSampler", "StudentDataset", "landscape_of", "read_index", "views_of"]

DEPTH_STRIDE = 4  # depth targets are at 1/4 of the input
SEG_STRIDE = 4  # curated masks are compared at 1/4 (logits are upsampled x2 from 1/8)


def read_index(root: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    meta = json.loads((root / "meta.json").read_text())
    items = [json.loads(ln) for ln in (root / "index.jsonl").read_text().splitlines() if ln.strip()]
    return meta, items


def landscape_of(meta: dict[str, Any]) -> labels.View:
    return labels.landscape_view(int(meta["inW"]), int(meta["inH"]), float(meta["padX"]), float(meta["padY"]))


def views_of(meta: dict[str, Any]) -> dict[str, labels.View]:
    """``landscape`` and the three portrait windows ``portrait-left`` / ``-center`` / ``-right`` of a dataset (the
    portrait input is the landscape input transposed: ``inH x inW``)."""
    land = landscape_of(meta)
    out = {"landscape": land}
    xs = labels.portrait_x0s(land.x_lo, land.x_hi - land.x_lo, land.y_hi - land.y_lo)
    for name, x0 in zip(("left", "center", "right"), xs, strict=True):
        out[f"portrait-{name}"] = labels.portrait_view(land, x0, land.height, land.width)
    return out


class StudentDataset(Dataset[dict[str, Any]]):
    """Items of one split (``train`` / ``test``) and kind(s); ``ds[(i, view_name)]`` renders item ``i`` in that view."""

    def __init__(self, root: Path, split: str, kinds: tuple[str, ...] = ("ref", "gt")) -> None:
        self.root = root
        self.meta, items = read_index(root)
        self.items = [it for it in items if it["split"] == split and it["kind"] in kinds]
        self.views = views_of(self.meta)
        self.stride = int(self.meta["labelStride"])

    def __len__(self) -> int:
        return len(self.items)

    def __getitem__(self, key: Any) -> dict[str, Any]:
        i, view_name = key if isinstance(key, tuple) else (key, "landscape")
        it = self.items[int(i)]
        view = self.views[view_name]
        bgr = cv2.imread(str(self.root / it["image"]))
        if bgr is None:
            raise FileNotFoundError(self.root / it["image"])
        img = labels.render_view(np.asarray(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB), dtype=np.uint8), view)
        th, tw = view.height // DEPTH_STRIDE, view.width // DEPTH_STRIDE
        rng: Any = np.zeros((th, tw), np.float32)
        seg: Any = np.full((th, tw), labels.IGNORE, np.int64)
        if it.get("label"):
            with np.load(self.root / it["label"]) as z:
                grid = labels.cm_to_range(z["rng"])
            rng, _ = labels.sample_grid(grid, self.stride, view, tw, th, DEPTH_STRIDE, 0.0)
        if it.get("gt"):
            mask = cv2.imread(str(self.root / it["gt"]), cv2.IMREAD_GRAYSCALE)
            if mask is None:
                raise FileNotFoundError(self.root / it["gt"])
            seg, _ = labels.sample_grid(mask, 1, view, tw, th, SEG_STRIDE, labels.IGNORE)
            seg = seg.astype(np.int64)
        return {
            "image": torch.from_numpy(np.ascontiguousarray(img.transpose(2, 0, 1))),
            "range": torch.from_numpy(rng)[None],
            "seg": torch.from_numpy(seg),
            "id": it["id"],
        }


class OrientedBatchSampler(Sampler[list[tuple[int, str]]]):
    """Batches of ``(index, view_name)`` where every item of a batch shares one orientation (batch shapes must match):
    landscape with probability ``1 - p_portrait``, else a random portrait window per batch."""

    def __init__(self, n: int, batch_size: int, p_portrait: float, seed: int = 0, drop_last: bool = True) -> None:
        self.n, self.batch_size, self.p_portrait, self.seed, self.drop_last = n, batch_size, p_portrait, seed, drop_last
        self.epoch = 0

    def __len__(self) -> int:
        return self.n // self.batch_size if self.drop_last else -(-self.n // self.batch_size)

    def __iter__(self) -> Iterator[list[tuple[int, str]]]:
        rnd = random.Random(self.seed + self.epoch)
        self.epoch += 1
        order = list(range(self.n))
        rnd.shuffle(order)
        for b in range(len(self)):
            idx = order[b * self.batch_size : (b + 1) * self.batch_size]
            view = (
                f"portrait-{rnd.choice(('left', 'center', 'right'))}" if rnd.random() < self.p_portrait else "landscape"
            )
            yield [(i, view) for i in idx]
