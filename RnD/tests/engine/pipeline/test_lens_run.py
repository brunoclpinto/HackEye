"""v26.5.1: a calibrated ``settings.lens`` through the whole pass. A centred K lens equals the hfov-only run; a
principal point offset moves the item bearings and clocks; the hazards settings carry the lens (source K)."""

from __future__ import annotations

import dataclasses
import importlib.util
import math
from pathlib import Path
from typing import Any

import worldmap
from engine.core.lens import Lens
from engine.pipeline.pipeline import Pipeline

_spec = importlib.util.spec_from_file_location("_tp_pipeline", Path(__file__).with_name("test_pipeline.py"))
assert _spec is not None
assert _spec.loader is not None
_tp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_tp)

HFOV = 69.0


def _run(lens_shift_px: float | None) -> dict[str, Any]:
    args, kw = _tp._call(worldmap.load_config())
    grids = args[0]
    gh, gw = grids.shape[1:]
    settings = dataclasses.replace(args[4], hfov_deg=HFOV, projection="rectilinear")
    if lens_shift_px is not None:
        f = (gw / 2.0) / math.tan(math.radians(HFOV) / 2.0)
        settings = dataclasses.replace(settings, lens=Lens.from_K(f, f, gw / 2.0 + lens_shift_px, gh / 2.0, gw, gh))
    doc, _ev = Pipeline().run(args[0], args[1], args[2], args[3], settings, **kw)
    out: dict[str, Any] = _tp._canon(doc)
    return out


def test_a_centred_k_lens_equals_the_hfov_only_run() -> None:
    base = _run(None)
    centred = _run(0.0)
    lens = centred["settings"].pop("lens")
    assert lens["source"] == "K"
    assert "lens" not in base["settings"]
    assert centred == base


def test_a_principal_point_offset_moves_the_bearings() -> None:
    base, shifted = _run(None), _run(6.0)
    b0 = [h["bearingDeg"] for fr in base["frames"] for h in fr["hazards"]]
    b1 = [h["bearingDeg"] for fr in shifted["frames"] for h in fr["hazards"]]
    assert b0
    assert len(b0) == len(b1)
    assert any(abs(a - b) > 0.5 for a, b in zip(b0, b1, strict=True))
