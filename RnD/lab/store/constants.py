"""Constants of the analysis runs (moved verbatim from lab/analysis.py; `analysis.<NAME>` forwards here)."""

# ruff: noqa: E501

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

import profiles

GRID_W = 240
NO_DATA = 255  # grid cell outside the analysed window of a portrait run (collision.NO_DATA)
ANALYSIS_VERSION = (
    3  # 3: motion.npz adds `resid` (v26.1.11); 2: ego-motion track (motion.npz); v26.1.0 runs are implicitly 1
)
PROFILES = ["default", "production", "half", "quarter"]  # legacy names, still accepted
RESOLUTIONS = [f"{n}p" for n in profiles.SHORT_SIDE_OPTIONS]  # what the UI offers
IDLE_SECONDS = float(os.environ.get("HACKEYE_LAB_IDLE_SECONDS", "300"))
RUN_ID_RE = re.compile(r"^[0-9a-f]{12}$")
DEPTH_MODELS = (
    "none",
    "da3-small",
    "da3-base",
    "unidepth-v2-s",
    "student",
    "student-plane",
    "hkm",
)
# v26.5.21: depth variant names that no longer exist. A stored run (and its collision re-runs) that names one keeps
# working through ``canonical_depth``; a NEW request naming one is rejected with 422 (lab.store.requests). DA2
# (removed, user decision 2026-12-22) has no successor: its stored runs keep the base config values (no profile).
LEGACY_DEPTH = {"hkm-depth": "hkm", "hkm-depth-plane": "hkm"}
REMOVED_DEPTH = ("da2-metric-outdoor-small",)
DEFAULT_DEPTH = "hkm"


def canonical_depth(variant: str) -> str:
    """The current name of a depth variant (``hkm-depth`` / ``hkm-depth-plane`` -> ``hkm``); other names unchanged."""
    return LEGACY_DEPTH.get(variant, variant)


# anchor mode of each depth variant (collision.run_collision depth["anchor"])
DEPTH_ANCHOR = {
    "da3-small": "per-frame",
    "da3-base": "per-frame",
    "unidepth-v2-s": "none",
    "student": "none",
    "student-plane": "plane",
    "hkm": "plane-lidar",  # v26.5.21: plane + LiDAR when a LiDAR is read, else plain metric metres (engine setup)
}
# v26.5.19: the HKM26.1 phone depth student (engine.infer.depth.hkm): planar-z metres; analysis passes it the frame's
# focal length and the camera height / pitch (lab.stages.depthcond).
HKM_DEPTH = ("hkm",)
# Depth variants served by the perception student (engine.infer.student): metric ray range, one forward with its seg.
STUDENT_DEPTH = ("student", "student-plane")
DEPTH_W, DEPTH_H = 120, 68  # stored depth map size (CONTRACTS depth.npz)
MOBILE_RESAMPLE = "area"  # v26.5.8: phone 4K -> input downscale ("area" / "linear")
DEPTH_MIN_REL = 1e-3  # floor for relative depth (non-finite / <= 0 become nan)
DEPTH_MIN_M, DEPTH_MAX_M = 0.1, 200.0  # clip range for metric depth (metres)
DEFAULT_MODEL = os.environ.get("HACKEYE_LAB_DEFAULT_MODEL", "Yolo26m-sem-HackEye26.1-48-1280.pt")
# v26.4.10: /hackeye-models also holds the other learned models (bird's-eye refiner, tracking head, decision head):
# not segmentation models, never offered in the seg-model picker. Yolo*-sem-* and Student-* (the student) are.
NON_SEG_MODEL_PREFIXES = ("BirdsEye-", "Tracks-", "Decision-", "Steps-")
MODEL_DIRS = [
    (Path(os.environ.get("HACKEYE_MODELS_DIR", "/models")), "*.pt"),
    (Path(os.environ.get("HACKEYE_RELEASES_DIR", "/hackeye-models")), "*HackEye*.pt"),
]

FALLBACK_FPS = 5.0  # v26.7.0: the analysis rate of a recording without a usable timings sidecar (the phone's static pace, HKA26.4 26.4.15; was 3.0)
