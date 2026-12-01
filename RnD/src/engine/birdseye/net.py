"""The bird's-eye refiner (v26.4.5): a small top-down U-Net over the online world map, and the rules around it.

Input ``(B, 20, 200, 200)``: the 18 channels of ``engine.birdseye.inputs.stack_inputs`` (3 frames x 6 channels, stored in the
dataset as ``uint8 = round(255 * value)``) plus two fixed coordinate channels (forward m / 20, right m / 10). Output logits
``(B, 3, 200, 200)``: channels 0 / 1 = kind (surface, object), channel 2 = "the reference will know this cell".

Decision rule (per distance band): unknown when ``p(known) < tau_known``, else object when ``p(object) >= tau_obj``, else
surface. ``choose_thresholds`` picks both per band on the validation split from count histograms (exact at the bin
resolution, constant memory), so the tuning never holds the cells themselves.

Kinds are coded as in the reference score: 255 unknown, 1 surface, 2 object.
"""

# ruff: noqa: E501

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import numpy as np
import numpy.typing as npt
import torch
from torch import nn
from torch.nn import functional as F

if TYPE_CHECKING:
    from collections.abc import Sequence

UNKNOWN, SURFACE, OBJECT = 255, 1, 2
SIZE = 200
CELL_M, ORIGIN_COL, ORIGIN_ROW = 0.10, 100, 200  # common/config/worldmap.json snapshot
BANDS_M: tuple[float, ...] = (0.0, 5.0, 10.0, 15.0, 20.0)
STACK_CH = 18  # 3 frames x (kind one-hot 3, conf, surface votes, object votes)
IN_CH = STACK_CH + 2
WIDTHS: tuple[int, ...] = (24, 48, 96, 192)
BINS = 64  # histogram resolution of the threshold search
Arr = npt.NDArray[Any]

__all__ = [
    "BANDS_M",
    "IN_CH",
    "BirdsEyeNet",
    "choose_thresholds",
    "confusion_by_band",
    "count_histograms",
    "decide",
    "default_thresholds",
    "load_checkpoint",
    "save_checkpoint",
    "to_input",
]


def ego_axes(
    size: int = SIZE, origin_col: int = ORIGIN_COL, origin_row: int = ORIGIN_ROW, cell_m: float = CELL_M
) -> tuple[Arr, Arr]:
    """``(fwd, right)`` metres of every cell of an ego snapshot (same formulas as ``engine.reference.ego_grid``)."""
    rows, cols = np.mgrid[0:size, 0:size]
    return ((origin_row - rows) * cell_m).astype(np.float32), ((cols - origin_col) * cell_m).astype(np.float32)


def coord_channels(size: int = SIZE) -> Arr:
    fwd, right = ego_axes(size)
    return np.stack([fwd / 20.0, right / 10.0]).astype(np.float32)


_COORDS: dict[str, torch.Tensor] = {}


def _coords(device: torch.device) -> torch.Tensor:
    key = str(device)
    if key not in _COORDS:
        _COORDS[key] = torch.from_numpy(coord_channels()).to(device)
    return _COORDS[key]


def to_input(x: torch.Tensor) -> torch.Tensor:
    """A batch of stored channels (uint8 ``(B, 18 or 20, H, W)``, or float already in 0..1) -> the model input (float,
    18 stack channels + the 2 coordinate channels, which are always recomputed)."""
    x = x[:, :STACK_CH]
    x = x.float() / 255.0 if x.dtype == torch.uint8 else x.float()
    c = _coords(x.device).unsqueeze(0).expand(x.shape[0], -1, -1, -1)
    return torch.cat([x, c], dim=1)


def quantise(stack: Arr) -> Arr:
    """Float stack channels (0..1) -> the dataset's uint8 (what the model was trained on)."""
    q: Arr = np.clip(np.rint(np.asarray(stack, dtype=np.float32)[..., :STACK_CH, :, :] * 255.0), 0, 255).astype(
        np.uint8
    )
    return q


def _block(cin: int, cout: int) -> nn.Sequential:
    return nn.Sequential(
        nn.Conv2d(cin, cout, 3, padding=1, bias=False),
        nn.BatchNorm2d(cout),
        nn.ReLU(inplace=True),
        nn.Conv2d(cout, cout, 3, padding=1, bias=False),
        nn.BatchNorm2d(cout),
        nn.ReLU(inplace=True),
    )


class BirdsEyeNet(nn.Module):
    """U-Net with ``len(widths)`` levels (default 4: 24-48-96-192), input padded to a multiple of ``2 ** (levels - 1)``."""

    def __init__(self, in_ch: int = IN_CH, widths: Sequence[int] = WIDTHS) -> None:
        super().__init__()
        self.in_ch, self.widths = in_ch, tuple(int(w) for w in widths)
        w = self.widths
        self.enc = nn.ModuleList([_block(in_ch if i == 0 else w[i - 1], w[i]) for i in range(len(w))])
        self.up = nn.ModuleList([nn.Conv2d(w[i + 1], w[i], 1) for i in range(len(w) - 1)])
        self.dec = nn.ModuleList([_block(2 * w[i], w[i]) for i in range(len(w) - 1)])
        self.head = nn.Conv2d(w[0], 3, 1)
        self.mult = 2 ** (len(w) - 1)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        h, wd = x.shape[-2:]
        ph, pw = (-h) % self.mult, (-wd) % self.mult
        if ph or pw:
            x = F.pad(x, (0, pw, 0, ph))
        skips: list[torch.Tensor] = []
        for i, enc in enumerate(self.enc):
            x = enc(x if i == 0 else F.max_pool2d(x, 2))
            skips.append(x)
        x = skips[-1]
        for i in range(len(self.enc) - 2, -1, -1):
            x = F.interpolate(x, scale_factor=2, mode="bilinear", align_corners=False)
            x = self.dec[i](torch.cat([skips[i], self.up[i](x)], dim=1))
        out: torch.Tensor = self.head(x)
        return out[..., :h, :wd]

    def n_params(self) -> int:
        return sum(p.numel() for p in self.parameters())

    def config(self) -> dict[str, Any]:
        return {"in_ch": self.in_ch, "widths": list(self.widths)}


def probabilities(logits: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
    """``(p_known, p_object)`` ``(B, H, W)`` from the logits (p_object is the object share between surface and object)."""
    return torch.sigmoid(logits[:, 2]), torch.softmax(logits[:, :2], dim=1)[:, 1]


def band_index(ahead: Arr, bands: Sequence[float] = BANDS_M) -> npt.NDArray[np.int64]:
    """Band of every cell by metres ahead (``[lo, hi)``); cells outside every band get -1."""
    edges = np.asarray(bands, dtype=np.float64)
    i = np.searchsorted(edges, ahead, side="right") - 1
    return np.where((i >= 0) & (i < len(edges) - 1) & (ahead < edges[-1]), i, -1).astype(np.int64)


def default_thresholds(n_bands: int = len(BANDS_M) - 1) -> dict[str, Any]:
    return {"bands": list(BANDS_M), "tauKnown": [0.5] * n_bands, "tauObj": [0.5] * n_bands}


def decide(p_known: Arr, p_obj: Arr, ahead: Arr, thresholds: dict[str, Any]) -> npt.NDArray[np.uint8]:
    """The refined kind per cell (255 unknown / 1 surface / 2 object) with the per-band thresholds. ``ahead`` broadcasts
    against the probability arrays; cells outside every band use the last band."""
    bands = thresholds["bands"]
    bi = np.clip(band_index(np.asarray(ahead), bands), 0, len(bands) - 2)
    tk = np.asarray(thresholds["tauKnown"], dtype=np.float32)[bi]
    to = np.asarray(thresholds["tauObj"], dtype=np.float32)[bi]
    out = np.where(np.asarray(p_obj) >= to, OBJECT, SURFACE)
    return np.where(np.asarray(p_known) < tk, UNKNOWN, out).astype(np.uint8)


# ---- scores from counts ---------------------------------------------------------------------------------------------


def confusion_by_band(lab: Arr, ref: Arr, band: npt.NDArray[np.int64], n_bands: int) -> npt.NDArray[np.int64]:
    """Counts ``(n_bands, 3, 3)``: reference (unknown, surface, object) x lab (unknown, surface, object)."""
    code = np.zeros(256, dtype=np.int64)  # 255 and every other value -> 0 (unknown)
    code[SURFACE], code[OBJECT] = 1, 2
    r, lb = code[np.asarray(ref)], code[np.asarray(lab)]
    b = np.broadcast_to(band, r.shape)
    ok = b >= 0
    flat = (b[ok] * 9 + r[ok] * 3 + lb[ok]).ravel()
    return np.bincount(flat, minlength=n_bands * 9).reshape(n_bands, 3, 3).astype(np.int64)


def scores_from_confusion(c: npt.NDArray[np.int64]) -> dict[str, Any]:
    """The reference-score numbers (``engine.reference.map_band_scores`` semantics) of one band's 3x3 confusion, plus
    ``refKnownObjIoU`` (object IoU over every cell the reference knows; a lab-unknown cell counts as "not object")."""

    def ratio(n: float, d: float) -> float | None:
        return None if d == 0 else float(n) / float(d)

    lab_obj_both = int(c[1:, 2].sum())  # lab object, reference known
    ref_obj_both = int(c[2, 1:].sum())  # reference object, lab known
    inter = int(c[2, 2])
    union = lab_obj_both + ref_obj_both - inter
    ref_surf_both = int(c[1, 1:].sum())
    ref_known = int(c[1:].sum())
    ref_obj_all = int(c[2].sum())
    return {
        "cells": int(c[1:, 1:].sum()),
        "objPrecision": ratio(inter, lab_obj_both),
        "objRecall": ratio(inter, ref_obj_both),
        "objIoU": ratio(inter, union),
        "surfaceAgree": ratio(int(c[1, 1]), ref_surf_both),
        "labUnknownShare": ratio(int(c[1:, 0].sum()), ref_known),
        "refKnownObjIoU": ratio(inter, lab_obj_both + ref_obj_all - inter),
    }


def count_histograms(
    p_known: Arr, p_obj: Arr, ref: Arr, band: npt.NDArray[np.int64], n_bands: int, bins: int = BINS
) -> npt.NDArray[np.int64]:
    """Counts ``(n_bands, 3, bins, bins)`` of cells by reference kind (unknown, surface, object) x p_known bin x p_obj bin."""
    r = np.where(np.asarray(ref) == UNKNOWN, 0, np.asarray(ref)).astype(np.int64)
    b = np.broadcast_to(band, r.shape)
    ok = b >= 0
    pk = np.minimum((np.asarray(p_known, dtype=np.float32) * bins).astype(np.int64), bins - 1)
    po = np.minimum((np.asarray(p_obj, dtype=np.float32) * bins).astype(np.int64), bins - 1)
    flat = (((b[ok] * 3 + r[ok]) * bins + pk[ok]) * bins + po[ok]).ravel()
    return np.bincount(flat, minlength=n_bands * 3 * bins * bins).reshape(n_bands, 3, bins, bins).astype(np.int64)


def confusion_at(h: npt.NDArray[np.int64], tau_known: float, tau_obj: float) -> npt.NDArray[np.int64]:
    """The 3x3 confusion of one band's histogram ``(3, bins, bins)`` at thresholds (rounded up to the bin edge)."""
    bins = h.shape[-1]
    ik = int(np.ceil(tau_known * bins - 1e-9))
    io = int(np.ceil(tau_obj * bins - 1e-9))
    c = np.zeros((3, 3), dtype=np.int64)
    for r in range(3):
        hr = h[r]
        c[r, 0] = hr[:ik].sum()
        known = hr[ik:]
        c[r, 1] = known[:, :io].sum()
        c[r, 2] = known[:, io:].sum()
    return c


def choose_thresholds(
    hist: npt.NDArray[np.int64] | Sequence[npt.NDArray[np.int64]],
    online: Sequence[dict[str, Any]] | Sequence[Sequence[dict[str, Any]]],
    bands: Sequence[float] = BANDS_M,
    grid: Sequence[float] | None = None,
    slack: float = 0.0,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Per band ``(tau_known, tau_obj)`` that maximise the band's object IoU (summed over the groups) subject to, in every
    group (a validation recording; one group when ``hist`` is a single array): surface agreement >= the online map's
    - ``slack`` and reference-known object IoU >= the online map's. A band where no pair meets both keeps the pair that
    meets the surface bound alone; failing that the highest-surface pair. ``online`` holds the online scores per band
    (``scores_from_confusion``), one list per group. Returns the thresholds document and per band
    ``{"tauKnown", "tauObj", "feasible"}``."""
    hists = [hist] if isinstance(hist, np.ndarray) else list(hist)
    onl: list[Sequence[dict[str, Any]]]
    if online and isinstance(online[0], dict):
        onl = [cast("Sequence[dict[str, Any]]", online)]
    else:
        onl = list(cast("Sequence[Sequence[dict[str, Any]]]", online))
    g = list(grid) if grid is not None else [round(float(v), 4) for v in np.arange(0.05, 0.96, 0.05)]
    tk_out: list[float] = []
    to_out: list[float] = []
    info: list[dict[str, Any]] = []
    for b in range(hists[0].shape[0]):
        total = np.sum([h[b] for h in hists], axis=0)
        cands: list[tuple[float, float, dict[str, Any], bool, bool]] = []
        for tk in g:
            for to in g:
                s = scores_from_confusion(confusion_at(total, tk, to))
                ok_s = ok_k = True
                for h, base in zip(hists, onl, strict=True):
                    sg = scores_from_confusion(confusion_at(h[b], tk, to))
                    bs, bk = base[b]["surfaceAgree"] or 0.0, base[b]["refKnownObjIoU"] or 0.0
                    ok_s &= (sg["surfaceAgree"] or 0.0) >= bs - slack
                    ok_k &= (sg["refKnownObjIoU"] or 0.0) >= bk
                cands.append((tk, to, s, ok_s, ok_k))

        def pick(
            cs: list[tuple[float, float, dict[str, Any], bool, bool]],
        ) -> tuple[float, float, dict[str, Any], bool, bool]:
            return max(cs, key=lambda cand: (cand[2]["objIoU"] or 0.0, cand[2]["refKnownObjIoU"] or 0.0))

        both = [c for c in cands if c[3] and c[4]]
        surf = [c for c in cands if c[3]]
        if both:
            best, level = pick(both), "both"
        elif surf:
            best, level = pick(surf), "surface"
        else:
            best, level = max(cands, key=lambda c: c[2]["surfaceAgree"] or 0.0), "none"
        tk_out.append(best[0])
        to_out.append(best[1])
        info.append({"tauKnown": best[0], "tauObj": best[1], "feasible": level})
    return {"bands": list(bands), "tauKnown": tk_out, "tauObj": to_out}, info


# ---- checkpoints ----------------------------------------------------------------------------------------------------


def save_checkpoint(
    path: Path, net: BirdsEyeNet, thresholds: dict[str, Any], extra: dict[str, Any] | None = None
) -> str:
    """Write the release file (state dict on CPU, config, thresholds); returns its sha256."""
    state = {k: v.detach().cpu() for k, v in net.state_dict().items()}
    torch.save({"state": state, "config": net.config(), "thresholds": thresholds, "extra": extra or {}}, path)
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_checkpoint(path: Path, device: str | torch.device = "cpu") -> tuple[BirdsEyeNet, dict[str, Any]]:
    ck = torch.load(path, map_location=device, weights_only=False)
    net = BirdsEyeNet(**ck["config"])
    net.load_state_dict(ck["state"])
    return net.to(device).eval(), dict(ck["thresholds"])
