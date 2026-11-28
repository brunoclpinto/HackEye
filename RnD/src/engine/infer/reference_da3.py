"""Depth Anything 3 multi-view wrapper of the offline reference (v26.4.0): poses, depth and confidence of a window."""

from __future__ import annotations

import gc
import os
from typing import Any

import numpy as np
import numpy.typing as npt
import torch

__all__ = ["DEFAULT_MODEL_PATH", "ReferenceModel"]

DEFAULT_MODEL_PATH = os.environ.get("HACKEYE_REFERENCE_MODEL", "/base-models/depth-anything/DA3-BASE")
PROCESS_RES = 504  # default; the stage passes ``reference.modelProcessRes``
FALLBACK_RES = (1008, 728, 504)  # tried in turn when a window runs out of VRAM (``used_res`` says which ran)


class ReferenceModel:
    """DA3-BASE on the GPU. ``infer`` takes a window of RGB frames and returns ``(extrinsics (n, 3, 4) world -> camera,
    depth (n, h, w) float32, conf (n, h, w) float32, intrinsics (n, 3, 3))`` at the model's own resolution. ``release``
    frees the weights and the CUDA cache."""

    def __init__(self, path: str | os.PathLike[str] = DEFAULT_MODEL_PATH, process_res: int = PROCESS_RES) -> None:
        self.process_res = int(process_res)
        self.used_res: int | None = None
        os.environ.setdefault("DA3_LOG_LEVEL", "WARN")
        from depth_anything_3.api import DepthAnything3

        self.model: Any = DepthAnything3.from_pretrained(str(path)).to("cuda").eval()

    def infer(
        self, images: list[npt.NDArray[np.uint8]]
    ) -> tuple[npt.NDArray[np.float32], npt.NDArray[np.float32], npt.NDArray[np.float32], npt.NDArray[np.float32]]:
        if self.model is None:
            raise RuntimeError("ReferenceModel was released")
        frames = [np.ascontiguousarray(im) for im in images]
        pred: Any = None
        for res in [self.process_res, *[r for r in FALLBACK_RES if r < self.process_res]]:
            try:
                with torch.inference_mode():
                    pred = self.model.inference(frames, process_res=res)
                self.used_res = res
                break
            except torch.cuda.OutOfMemoryError:  # a long-lived Lab process fragments VRAM: retry smaller
                pred = None
                torch.cuda.empty_cache()
        torch.cuda.empty_cache()
        if pred is None:
            raise RuntimeError(f"DA3 ran out of GPU memory down to process_res {FALLBACK_RES[-1]}")
        if pred.extrinsics is None or pred.intrinsics is None:
            raise RuntimeError("DA3 returned no camera poses (needs at least two views)")
        depth = np.asarray(pred.depth, dtype=np.float32)
        conf = np.ones_like(depth) if pred.conf is None else np.asarray(pred.conf, dtype=np.float32)
        ext = np.asarray(pred.extrinsics, dtype=np.float32)[:, :3, :4]
        ixt = np.asarray(pred.intrinsics, dtype=np.float32)
        return ext, depth, conf, ixt

    def release(self) -> None:
        del self.model
        self.model = None
        gc.collect()
        torch.cuda.empty_cache()
