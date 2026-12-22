"""HKM26.1 phone depth student as a Lab depth model (v26.5.19): metric planar-z depth from one RGB frame.

The network (HackEye-Models ``learned/depth/student.py``, FastViT-S12 + FPN,
``models/Depth-HKM26.1.*-fastvit-640x352.pt``) maps an RGB image at 640x352 (landscape) or 352x640 (portrait) and a
4-vector ``cond`` (camera height, pitch) to the log of *canonical* depth ``ln(z * 300 / f)`` at 1/4 resolution, ``f`` =
mean focal length in pixels of the network input. Metres (planar z, the labels were planar) = ``exp(out) * f / 300``.
The code is imported from the HackEye-Models repo mount (``HACKEYE_MODELS_REPO``, default ``/hackeye-models-repo``) by
file path, as ``hkm_depth_student`` (its module name ``student`` would collide with other top-level modules); it is
not copied. The weights are ``HACKEYE_HKM_DEPTH_WEIGHTS`` (default
``/hackeye-models/Depth-HKM26.1.6-fastvit-640x352.pt``).
"""

from __future__ import annotations

import importlib.util
import math
import os
import sys
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import numpy.typing as npt
import torch

__all__ = ["DEFAULT_WEIGHTS", "HkmDepth", "canonical_scale", "input_size", "load_student_module", "prepare_input"]

DEFAULT_WEIGHTS = "/hackeye-models/Depth-HKM26.1.6-fastvit-640x352.pt"
DEFAULT_REPO = "/hackeye-models-repo"
LANDSCAPE_WH = (640, 352)
PORTRAIT_WH = (352, 640)
CANONICAL_FOCAL = 300.0
_MODULE = "hkm_depth_student"


def load_student_module() -> Any:
    """``learned/depth/student.py`` of the HackEye-Models repo mount, imported once under a private module name."""
    if _MODULE in sys.modules:
        return sys.modules[_MODULE]
    repo = Path(os.environ.get("HACKEYE_MODELS_REPO", DEFAULT_REPO))
    path = repo / "learned" / "depth" / "student.py"
    if not path.is_file():
        raise FileNotFoundError(f"HKM depth code not found: {path} (HACKEYE_MODELS_REPO mount)")
    spec = importlib.util.spec_from_file_location(_MODULE, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[_MODULE] = mod
    try:
        spec.loader.exec_module(mod)
    except BaseException:
        sys.modules.pop(_MODULE, None)
        raise
    return mod


def input_size(width: int, height: int) -> tuple[int, int]:
    """Network input (w, h): 640x352 for a landscape (or square) frame, 352x640 for a portrait one."""
    return LANDSCAPE_WH if width >= height else PORTRAIT_WH


def prepare_input(rgb: npt.NDArray[Any]) -> npt.NDArray[Any]:
    """The training resize (teacher_geom.da3_resize): INTER_AREA to the input width, then to the input height."""
    h, w = rgb.shape[:2]
    ow, oh = input_size(w, h)
    mid = (ow, max(1, round(h * ow / w)))
    img = cv2.resize(rgb, mid, interpolation=cv2.INTER_AREA)
    if mid != (ow, oh):
        img = cv2.resize(img, (ow, oh), interpolation=cv2.INTER_AREA)
    return np.ascontiguousarray(img)


def canonical_scale(fx: float, fy: float, src_wh: tuple[int, int]) -> float:
    """``f / 300``: metres per canonical unit. ``f`` = mean of fx, fy scaled to the network input of a ``src_wh`` frame
    (K pixels of the passed frame; the geometry of ``teacher_geom.build_geometry``: sx = ow / w, sy = oh / h)."""
    w, h = src_wh
    ow, oh = input_size(w, h)
    return 0.5 * (float(fx) * ow / w + float(fy) * oh / h) / CANONICAL_FOCAL


class HkmDepth:
    """The loaded network. ``predict`` takes an RGB uint8 frame, its focal lengths in its own pixels and the cond."""

    def __init__(self, device: Any, weights: str | None = None) -> None:
        path = Path(weights or os.environ.get("HACKEYE_HKM_DEPTH_WEIGHTS", DEFAULT_WEIGHTS))
        if not path.is_file():
            raise FileNotFoundError(f"HKM depth weights not found: {path} (HACKEYE_HKM_DEPTH_WEIGHTS)")
        self.mod = load_student_module()
        self.device = device
        net = self.mod.build("fastvit", *LANDSCAPE_WH, use_cond=True, pretrained=False)
        blob = torch.load(str(path), map_location="cpu", weights_only=False)
        net.load_state_dict(blob["model"])
        self.net = net.to(device).eval()
        self.weights = path

    def predict(
        self,
        rgb: npt.NDArray[Any],
        fx: float,
        fy: float,
        height_m: float | None = None,
        pitch_deg: float | None = None,
    ) -> npt.NDArray[np.float32]:
        """Planar-z depth in metres, ``(h/4, w/4)`` of the network input (160x88 landscape, 88x160 portrait).
        ``fx`` / ``fy`` in pixels of ``rgb``; ``height_m`` = camera height above the floor, ``pitch_deg`` = pitch below
        the horizon (down = +). Both missing = the zero cond vector ("no information", the training's cond dropout);
        one missing = the other one with the missing one at 0 deg / the training reference height 1.4 m."""
        h, w = rgb.shape[:2]
        x = torch.from_numpy(prepare_input(rgb)).to(self.device).permute(2, 0, 1).unsqueeze(0).float() / 255.0
        if height_m is None and pitch_deg is None:
            cond = torch.zeros(1, self.mod.COND_DIM)
        else:
            cond = self.mod.cond_features(
                self.mod.HEIGHT_REF_M if height_m is None else float(height_m),
                0.0 if pitch_deg is None else float(pitch_deg),
            ).reshape(1, -1)
        with torch.inference_mode():
            out = self.net(x, cond.to(self.device))
        z = torch.exp(out[0, 0].float()) * canonical_scale(fx, fy, (w, h))
        res: npt.NDArray[np.float32] = z.cpu().numpy().astype(np.float32)
        return res


def hfov_focal(width: int, hfov_deg: float) -> float:
    """Pinhole focal length in pixels of a ``width``-pixel frame with horizontal field of view ``hfov_deg``."""
    return width / (2.0 * math.tan(math.radians(hfov_deg) / 2.0))
