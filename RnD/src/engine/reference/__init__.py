"""Offline reference (v26.4.0): undistortion, window chaining, metric scale, hindsight map, scores against the Lab.

Pure numpy / scipy; the GPU model lives in ``engine.infer.reference_da3`` and the orchestration in
``lab.stages.reference``.
"""

from __future__ import annotations

from engine.reference.chain import chain_windows, chain_windows_anchored, ground_frame, kabsch, to_ground, track_2d
from engine.reference.config import load_config
from engine.reference.gait import cadence, gait_check
from engine.reference.hindsight import hindsight_map
from engine.reference.metrics import BANDS_M, depth_band_abs_rel, map_band_scores, relative_pose_errors, wrap_deg
from engine.reference.plane import fit_plane_ransac, window_scale
from engine.reference.rectify import (
    RectGeom,
    grid_to_rect,
    grid_to_rect_geom,
    rect_focal,
    rect_geometry,
    rectify_map,
    rectify_map_geom,
)
from engine.reference.render import render_png
from engine.reference.snapshot import (
    ego_grid,
    ego_to_ground,
    hindsight_in_snapshot,
    lab_pose_to_reference,
    sample_hindsight,
)

__all__ = [
    "BANDS_M",
    "RectGeom",
    "cadence",
    "chain_windows",
    "chain_windows_anchored",
    "depth_band_abs_rel",
    "ego_grid",
    "ego_to_ground",
    "fit_plane_ransac",
    "gait_check",
    "grid_to_rect",
    "grid_to_rect_geom",
    "ground_frame",
    "hindsight_in_snapshot",
    "hindsight_map",
    "kabsch",
    "lab_pose_to_reference",
    "load_config",
    "map_band_scores",
    "rect_focal",
    "rect_geometry",
    "rectify_map",
    "rectify_map_geom",
    "relative_pose_errors",
    "render_png",
    "sample_hindsight",
    "to_ground",
    "track_2d",
    "window_scale",
    "wrap_deg",
]
