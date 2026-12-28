"""Grid-cell thresholds as angles (v26.5.3, plan 2.3c).

The rules' image-space constants were tuned in cells of the 240-wide label grid (and px of the 160-wide motion frame) of
a wide reference lens: one cell is ``REFERENCE_CELL_DEG`` = 118 deg / 240 of view at the principal point. A 69 deg
phone camera
sees 0.28 deg per cell, so the same number of cells is a different physical size. ``collision.json`` therefore keeps
its values as
"cells of the reference lens"; every run converts them with its own ``Lens``:

* a length in cells (rows, columns, px of flow, margins) x ``lin`` = ``REFERENCE_CELL_DEG / cell_deg(lens)``,
* an area or a count of cells (component size, anchor cells) x ``lin ** 2``.

``collision.json cells.skip`` ships ["minComponentFraction", "distance.anchorMinCells"]: a noise filter and a sample
count are cell-scale by nature, not angular (converting the first lost 28 % of item-frames).

A lens whose cell is exactly the reference one gets the identity (the config is not touched). The
conversion is applied once to a copy of the config (``converted_config``) in the run setup, so every reader sees the
run's own cells."""

from __future__ import annotations

import copy
import math
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from engine.core.lens import Lens

__all__ = [
    "AREA_KEYS",
    "FROZEN_ONLY_KEYS",
    "LENGTH_KEYS",
    "REFERENCE_CELL_DEG",
    "REFERENCE_GRID_W",
    "REFERENCE_HFOV_DEG",
    "CellScale",
    "cell_deg",
    "converted_config",
    "scale_for",
]

REFERENCE_HFOV_DEG = (
    118.0  # the reference cell size (the lens the thresholds were tuned in; named GOPRO_* until v26.6.3)
)
REFERENCE_GRID_W = 240  # the 736p label grid
REFERENCE_CELL_DEG = (
    REFERENCE_HFOV_DEG / REFERENCE_GRID_W
)  # deg per cell at the principal point of the reference lens (0.4917)

# dotted config key -> kind. "len" = a length in cells (x lin); "area" = an area / count of cells (x lin^2)
LENGTH_KEYS: tuple[str, ...] = (
    # px of the 160 x 90 motion frame (flow); v26.6.4: only the frozen device config still has the two keys
    "ego.stationary.enterPx",
    "ego.stationary.leavePx",
    "geometry.minRegionRows",
    "surfaces.passUnderRows",
    "roles.boundaryMarginPx",
    "personSplit.valleyRows",
    "personSplit.minPiecePx",
    "tree.gapRows",
    "tracking.motionMinRowsBelowHorizon",
    "distance.groundDepth.minRowsBelowHorizon",
    "distance.groundCheck.minRowsBelowHorizon",  # v26.5.9
)
FROZEN_ONLY_KEYS: tuple[str, ...] = (
    "ego.stationary.enterPx",
    "ego.stationary.leavePx",
)  # not in collision.json since v26.6.4
AREA_KEYS: tuple[str, ...] = (
    "minComponentFraction",  # a fraction of the grid area
    "distance.anchorMinCells",
)


def cell_deg(lens: Lens) -> float:
    """Degrees of one grid cell at the principal point (``lens`` is a lens of the grid)."""
    return math.degrees(1.0 / lens.fx)


@dataclass(frozen=True)
class CellScale:
    """The factors from reference cells to this run's cells. ``on`` False = identity (nothing converts)."""

    on: bool = False
    lin: float = 1.0
    area: float = 1.0
    cell_deg: float = REFERENCE_CELL_DEG

    def info(self) -> dict[str, Any]:
        return {
            "on": self.on,
            "cellDeg": round(self.cell_deg, 5),
            "goproCellDeg": round(
                REFERENCE_CELL_DEG, 5
            ),  # the output key keeps its name (parity corpus, Swift ``Finish.swift``)
            "linear": round(self.lin, 5),
            "area": round(self.area, 5),
        }


def scale_for(lens: Lens | None, mode: Any) -> CellScale:
    """``mode`` ``cells.mode``: true / "mobile" / "all" (convert with ``lens``), false / "off" (never; "mobile" is
    the string of the
    frozen device config). A lens of the reference cell size is the identity by definition."""
    if isinstance(mode, str):
        on = mode in ("mobile", "all")
    else:
        on = bool(mode)
    if not on or lens is None:
        return CellScale()
    cd = cell_deg(lens)
    lin = REFERENCE_CELL_DEG / cd
    if abs(lin - 1.0) < 1e-9:
        return CellScale()
    return CellScale(True, lin, lin * lin, cd)


def _get(d: dict[str, Any], dotted: str) -> tuple[dict[str, Any], str] | None:
    cur: Any = d
    parts = dotted.split(".")
    for p in parts[:-1]:
        cur = cur.get(p) if isinstance(cur, dict) else None
        if cur is None:
            return None
    return (cur, parts[-1]) if isinstance(cur, dict) and parts[-1] in cur else None


def converted_config(config: dict[str, Any], scale: CellScale) -> tuple[dict[str, Any], dict[str, Any]]:
    """(config, {key: [reference cells, run cells]}): ``config`` itself when ``scale`` is the identity, else a deep copy
    with the cell keys converted (``cells.skip`` lists keys that keep their cells)."""
    if not scale.on:
        return config, {}
    out = copy.deepcopy(config)
    done: dict[str, Any] = {}
    skip = {str(k) for k in ((config.get("cells") or {}).get("skip") or ())}
    for keys, f in ((LENGTH_KEYS, scale.lin), (AREA_KEYS, scale.area)):
        for k in keys:
            if k in skip:
                continue
            hit = _get(out, k)
            if hit is None:
                continue
            d, name = hit
            old = d[name]
            if isinstance(old, bool) or not isinstance(old, (int, float)):
                continue
            d[name] = max(1, round(old * f)) if isinstance(old, int) else float(old) * f  # a count stays one
            done[k] = [old, round(d[name], 6)]
    return out, done
