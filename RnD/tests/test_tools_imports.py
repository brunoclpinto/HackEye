"""v26.3.0 p5-07: every ``RnD/tools/*.py`` imports cleanly and every facade name it reads resolves.

The tools reach the Lab and the engine through the flat facades (``collision``, ``worldmap``, ``lab.analysis``, ...). p5-07 moves
the plain functions and classes to their engine homes and keeps every facade name the tools (and the tests they share code with)
read. These tests pin that surface:

* ``test_tool_imports_cleanly``: each tool is loaded by path with ``importlib``; ``main()`` is never called. The three
  ``depth_*`` diagnostics are module-level scripts (no ``__main__`` guard, no ``main()``): loading one runs its analysis on
  ``/debug/lab/runs``, so they are skipped here and covered by the static checks below.
* ``test_facade_name_resolves``: one case per (tool, module, name) in ``FACADE_READS``.
* ``test_table_covers_static_reads`` / ``test_every_tool_listed``: the table is the full list of project names each tool reads
  (static AST scan), so a new read added to a tool fails here until it is listed.

``FACADE_READS`` is the inventory as of the Phase 5 start. ``equivalence.py`` reaches its names through ``importlib.import_module``
and in its ``_patched`` pairs, so its entries are written by hand. No engine module is imported here: the names must resolve on
the legacy facades now and after p5-07.
"""

from __future__ import annotations

import ast
import importlib
import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

RND = Path(__file__).resolve().parents[1]
TOOLS = RND / "tools"
# Flat test helpers (``replay``) are imported by name, as collision_score.py does; tests/ is not on sys.path by default.
sys.path.insert(0, str(RND / "tests"))
sys.path.insert(0, str(RND / "tools"))  # collision_score (read by tools/course/course_fixtures.py)
sys.path.insert(0, str(RND / "tools" / "course"))  # track_eval, extract_obs (read by the course tools)
sys.path.insert(0, str(RND / "src"))
sys.path.insert(0, str(RND))

# p5-07 (2026-11-16): the depth_* scripts got main() + a __main__ guard, so every tool imports without running; none is excluded.
SCRIPTS_WITHOUT_MAIN: dict[str, str] = {}

# tool file -> {module the tool reads from -> names it reads}. Dotted names (``WorldMap.resolve_frame``) are resolved by attribute.
FACADE_READS: dict[str, dict[str, tuple[str, ...]]] = {
    "collision_score.py": {
        "collision": ("load_config", "resolve_settings", "run_collision"),
        "lab.collisions": ("apply_overrides",),
        "worldmap": ("load_config",),
        "tests.replay": ("fixture_sensors",),
    },
    "course/course_eval.py": {
        "engine.tracking": ("course",),
        "track_eval": ("BANDS_M", "Labels", "SPLITS", "band_name", "lab_ego", "load_labels", "load_obs", "q"),
    },
    "course/course_fixtures.py": {
        "collision_score": ("ALL_NAMES", "FIXTURES", "run_variant"),
    },
    "course/extract_obs.py": {},
    "time_offset_check.py": {"engine.egosignals": ("imu", "iphone")},
    "offset_effect.py": {"engine.egosignals": ("iphone", "series")},
    "course/track_eval.py": {
        "extract_obs": ("extract_doc",),
    },
    # Dynamic: importlib.import_module("collision") / ("worldmap") / ("lab.recordings") ... and the _patched() pairs.
    "equivalence.py": {
        "collision": ("load_config", "resolve_settings", "run_collision"),
        "worldmap": ("load_config", "build"),
        "lab.recordings": ("LAB_DIR", "get_recording", "list_recordings", "sensors_for"),
        "lab.analysis": ("LAB_DIR", "_active"),
        "lab.reviews": ("LAB_DIR", "secrets.token_hex"),
        "lab.server": ("_wm_cache", "_hz_cache", "OrderedDict"),
    },
    "ground_diag.py": {
        "lab.analysis": ("LAB_DIR", "run_dir"),
        "worldmap": (
            "Observer",
            "WorldMap",
            "WorldMap.resolve_frame",
            "class_kinds",
            "first_depth_scale",
            "frames_from_hazards",
            "groundfuse",
            "load_config",
            "settings_from_hazards",
        ),
        "groundfuse": ("settings",),
    },
    "iphone_snapshot.py": {  # v26.6.1: the behaviour snapshots of the iPhone rule windows (replays them through tests/replay.py)
        "tests.iphone_rules": ("SNAPSHOTS", "WINDOWS", "snap"),
        "tests.replay": ("load_fixture", "replay"),
    },
    "make_fixture.py": {  # v26.5.7: --lidar stores the recording's LiDAR grids of the window frames; v26.6.1: --depth-profile
        "lab": ("recordings",),
        "lab.recordings": ("get_recording",),
        "lab.stages": ("collision",),
        "lab.store": ("constants",),
    },
    "offline_pass.py": {  # v26.5.7: the collision + world-map pass in memory and a scratch directory (nothing written into the Lab store)
        "lab": ("collisions",),
        "lab.stages": ("collision", "worldmap"),
        "lab.store": ("runs",),
    },
    "ground_lidar_check.py": {  # v26.5.7: ground geometry vs LiDAR-scaled depth, and the wall / surface ray check of the map
        "offline_pass": ("scratch",),
        "worldmap": ("KIND_SURFACE", "class_kinds", "load_config"),
        "engine.worldmap.observer": ("Observer",),
        "lab": ("analysis", "collisions"),
        "lab.analysis": ("run_dir",),
        "lab.collisions": ("collision_dir",),
        "lab.stages": ("worldmap",),
        "lab.store": ("runs",),
        "worldmap_metrics": ("ray_scan",),
    },
    "worldmap_through.py": {  # v26.5.8: the through-ray classes of the map behind wall faces
        "offline_pass": ("scratch",),
        "worldmap": ("KIND_SURFACE", "UNKNOWN", "build", "class_kinds", "load_config"),
        "engine.worldmap.fusion": ("Fusion",),
        "collision": ("load_config",),
        "lab": ("collisions",),
        "lab.collisions": ("collision_dir", "resolve"),
        "lab.stages": ("worldmap",),
        "lab.store": ("runs",),
    },
    "worldmap_agreement.py": {
        "collision": ("load_config",),
        "worldmap": ("build", "load_config"),
        "lab.analysis": ("run_dir",),
    },
    "worldmap_arpose.py": {  # v26.6.8
        "offline_pass": ("scratch",),
        "worldtracks_metrics": ("Acc",),
    },
    "worldmap_metrics.py": {
        "collision": ("load_config",),
        "worldmap": ("KIND_SURFACE", "UNKNOWN", "build", "class_kinds", "load_config"),
        "lab.analysis": ("run_dir",),
    },
    "reference_report.py": {
        "lab.stages.reference": ("build_reference",),
    },
    "reference_library.py": {
        "engine": ("reference",),
        "lab.recordings": ("sensors_for",),
        "lab.stages": ("reference",),
    },
    "mobile_prior_check.py": {  # v26.5.5: the mobile camera-height prior and the no-LiDAR plane gain against LiDAR
        "collision": ("load_config", "resolve_settings", "run_collision"),
        "engine.pipeline": ("object_correct", "object_kinds"),
        "lab.collisions": ("source_lens",),
        "lab.recordings": ("get_recording", "get_settings", "sensors_for"),
        "lab.sounds": ("profile",),
        "lab.stages": ("lidar",),
        "lab.stages.collision": ("ego_sources", "lidar_provider"),
        "lab.store": ("constants", "runs"),
        "worldmap": ("load_config",),
    },
    "reference_check.py": {  # v26.5.2: a library reference scored against LiDAR + GPS
        "engine": ("reference",),
        "lab.collisions": ("lens_of",),
        "lab.recordings": ("get_recording", "sensors_for"),
        "lab.stages": ("lidar", "reference"),
    },
    "reference_score.py": {
        "lab.stages": ("reference",),
    },
    "iphone_check.py": {  # v26.5.0: gates (a)-(e) of the iPhone importer on a real recording
        "engine.egosignals": ("imu", "iphone", "lidar", "series"),
    },
    "foe_check.py": {  # v26.5.3: the FOE walking frame on a stored run (augment motion.npz, psi_w report)
        "engine.core.lens": ("Lens",),
        "engine.egosignals": ("foe", "imu", "iphone", "series"),
        "engine.infer.egoflow": ("ResidualFlowTrack",),
    },
    "speech_audit.py": {  # v26.5.4: every speech line / beep of a collision labelled against LiDAR, tracks and the lane
        "lab": ("collisions", "recordings"),
        "lab.collisions": ("collision_dir",),
        "lab.recordings": ("get_recording",),
        "lab.stages": ("collision", "lidar"),
        "lab.stages.audit": ("CLASSES", "audit", "classify", "lidar_stats", "tally"),
        "lab.store": ("runs",),
        "offline_pass": ("scratch",),
    },
    "lidar_flat.py": {},  # v26.5.8 W3: the LiDAR floor-plane fit (numpy only)
    "domain_gap.py": {  # v26.5.8 W3: flat-ground recall against LiDAR
        "lab": ("recordings",),
        "lab.recordings": ("get_recording",),
        "lab.analysis": ("run_dir",),
        "lab.stages": ("lidar",),
        "lidar_flat": ("flat_ground",),
    },
    "input_ab.py": {  # v26.5.8 W3: offline input A/B scored with the LiDAR-flat pixels
        "engine.infer.segmentation.model": ("SegmentationModel",),
        "lab": ("recordings",),
        "lab.recordings": ("get_recording", "sensors_for"),
        "lab.analysis": ("run_dir",),
        "lab.stages": ("lidar",),
        "lab.stages.frames": ("_FrameReader",),
        "letterbox": ("letterbox_with_meta",),
        "lidar_flat": ("flat_ground",),
    },
    "model_ab.py": {  # 2026-12-08: offline model A/B on phone footage, scored with the LiDAR-flat pixels
        "engine.infer.student": ("StudentRunner",),
        "input_ab": ("GRID_H", "GRID_W", "prep"),
        "lab": ("recordings",),
        "lab.analysis": ("run_dir",),
        "lab.recordings": ("get_recording", "sensors_for"),
        "lab.stages": ("lidar",),
        "lab.stages.frames": ("_FrameReader",),
        "lidar_flat": ("flat_ground",),
    },
    "spot_candidates.py": {  # v26.5.8 W3: frames for the unlabelled-stretch spot
        "lab.analysis": ("run_dir",),
        "worldmap_render": ("palette", "snapshot_image"),
    },
    "worldmap_render.py": {
        "lab.analysis": ("LAB_DIR", "run_dir"),
        "segmentation": ("_CONFIG_DIR", "_load_mapping"),
    },
    "resize_vectors.py": {},  # HKA26.3 A0.2: cv2 resize vectors for the app (no Lab reads)
    "worldtracks_metrics.py": {
        "collision": ("LAST_WORLD_TRACKS_MS", "load_config"),
        "lab.analysis": ("run_dir",),
    },
}

# HKA26.2 L1 tools (device parity): written from the static-read scan of each file.
FACADE_READS.update(
    {
        "export_device_config.py": {
            "collision": ("load_config",),
            "engine.core.paths": ("find_common_dir",),
            "engine.infer.depth": ("hkm",),
            "engine.infer.egoflow": ("flow",),
            "engine.infer.segmentation.mapping": ("_load_mapping",),
            "engine.sounds.tones": ("resolve_sounds",),
            "lab.collisions": ("apply_depth_profile",),
            "lab.sounds": ("profile",),
            "lab.stages": ("frames",),
            "lab.store": ("constants",),
            "profiles": ("resolve_input_spec",),
            "worldmap": ("load_config",),
        },
        "parity_golden.py": {
            "collision": ("resolve_settings",),
            "engine.core.config": ("RUNNER_KEYS",),
            "engine.core.paths": ("find_common_dir",),
            "engine.egosignals": ("iphone",),
            "engine.infer.depth": ("hkm",),
            "engine.pipeline.pipeline": ("Pipeline",),
            "engine.pipeline.stages": ("STAGES",),
            "engine.pipeline.state": ("FrameState",),
            "equivalence": ("_seed", "setup_worker"),
            "export_device_config": ("build", "out_path", "write"),
            "lab.collisions": ("apply_overrides", "source_lens"),
            "lab.recordings": ("get_recording", "get_settings", "sensors_for"),
            "lab.stages": ("collision", "lidar"),
            "lab.stages.depthcond": ("HkmCamera",),
            "lab.stages.frames": ("_FrameReader",),
            "lab.stages.models": ("_ModelCache",),
            "lab.store": ("constants", "runs"),
            "letterbox": ("letterbox_with_meta",),
            "profiles": ("resolve_input_spec",),
            "segmentation": ("grid_from_semantic_mask",),
        },
    }
)

# v26.4.10: the learned-model tools (student, birdseye, tracking, decision, position) moved to HackEye-Models ``learned/``;
# tools/course/ holds the course evaluation of v26.4.7 (a rule scorer), listed as "course/<file>".
TOOL_FILES = sorted(
    [p.name for p in TOOLS.glob("*.py")] + [f"course/{p.name}" for p in (TOOLS / "course").glob("*.py")]
)
IMPORTABLE_TOOLS = [t for t in TOOL_FILES if t not in SCRIPTS_WITHOUT_MAIN]
TRIPLES = [
    (tool, mod, name) for tool, reads in sorted(FACADE_READS.items()) for mod, names in reads.items() for name in names
]


def _load_tool(file_name: str) -> ModuleType:
    path = TOOLS / file_name
    mod_name = f"_p5_07_tool_{path.stem}"
    spec = importlib.util.spec_from_file_location(mod_name, path)
    assert spec is not None and spec.loader is not None, f"no loader for {path}"
    mod = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = mod  # dataclasses in equivalence.py look the module up while it executes
    try:
        spec.loader.exec_module(mod)
    finally:
        sys.modules.pop(mod_name, None)
    return mod


def _is_project(module: str) -> bool:
    try:
        spec = importlib.util.find_spec(module.split(".")[0])
    except (ImportError, ValueError):
        return False
    origin = spec.origin if spec is not None else None
    return origin is not None and origin.startswith(str(RND))


def _static_reads(path: Path) -> dict[str, set[str]]:
    """module -> top-level names the file reads from it, for ``import X [as Y]``, ``from X import N`` and ``from lab|tests import m``."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    alias: dict[str, str] = {}
    reads: dict[str, set[str]] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                if _is_project(a.name):
                    alias[a.asname or a.name] = a.name
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module and _is_project(node.module):
            for a in node.names:
                if node.module in ("lab", "tests"):
                    alias[a.asname or a.name] = f"{node.module}.{a.name}"
                else:
                    reads.setdefault(node.module, set()).add(a.name)
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id in alias:
            reads.setdefault(alias[node.value.id], set()).add(node.attr)
    return reads


def _resolve(module: str, dotted: str) -> object:
    obj: object = importlib.import_module(module)
    path = module
    for part in dotted.split("."):
        path = f"{path}.{part}"
        try:
            obj = getattr(obj, part)
        except AttributeError:
            obj = importlib.import_module(path)  # ``from pkg import submodule`` (e.g. engine.infer.depth.hkm)
    return obj


@pytest.mark.parametrize("tool", IMPORTABLE_TOOLS)
def test_tool_imports_cleanly(tool: str) -> None:
    mod = _load_tool(tool)
    assert mod.__file__ == str(TOOLS / tool)


def test_every_tool_is_importable() -> None:
    assert sorted(IMPORTABLE_TOOLS) == TOOL_FILES


def test_every_tool_listed() -> None:
    assert sorted(FACADE_READS) == TOOL_FILES


@pytest.mark.parametrize("tool", TOOL_FILES)
def test_table_covers_static_reads(tool: str) -> None:
    listed = {(mod, name.split(".")[0]) for mod, names in FACADE_READS.get(tool, {}).items() for name in names}
    static = {(mod, name) for mod, names in _static_reads(TOOLS / tool).items() for name in names}
    assert static <= listed, f"{tool} reads names missing from FACADE_READS: {sorted(static - listed)}"


@pytest.mark.parametrize(("tool", "module", "name"), TRIPLES, ids=[f"{t}:{m}.{n}" for t, m, n in TRIPLES])
def test_facade_name_resolves(tool: str, module: str, name: str) -> None:
    try:
        _resolve(module, name)
    except AttributeError as exc:
        pytest.fail(f"{tool} reads {module}.{name}, which no longer resolves: {exc}")
