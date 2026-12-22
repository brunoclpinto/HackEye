"""Collision runs (v26.2.8): one collision result of an analysis run, kept next to the others.

`runs/<runId>/collisions/<cid>/` holds hazards.json, events.json, worldmap.npz and collision.json (the settings, the resolved
settings, the config overrides, a label, counts). Ids are `c<n>`, sequential per run, never reused (`collisionSeq` in run.json);
`collisions` in run.json lists them in creation order. The passes themselves live in analysis.py; this module is storage, config
overrides, labels, delete and the A/B comparison. Errors are CollisionError(status, message); server.py maps them to HTTP.
"""

from __future__ import annotations

from engine.core import config as _config
from lab._forward import install
from lab.store import errors

# v26.3.0 p5-02: the collision docs moved to lab.store (audit 7.5); every moved name stays reachable here as a forward to its home.
install(__name__, {
    **dict.fromkeys(
        ("CID_RE", "MAX_LABEL", "MATCH_WINDOW_S", "FILES", "_lock", "collisions_root", "collision_dir", "ids", "latest", "resolve",
         "read_doc", "_add_effective", "list_docs", "write_doc", "update_doc", "allocate", "register", "set_label", "delete"),
        "lab.store.collision_docs"),
    "CollisionError": "lab.store.errors",
    # v26.3.0 p5-03: the re-run job moved to lab.jobs.collision (audit 7.5)
    **dict.fromkeys(("Job", "_job", "job_active", "cancel_job", "start_job", "_run_job"), "lab.jobs.collision"),
    # v26.3.0 p5-05: the compare / match functions moved to lab.features.compare (audit 7.5)
    **dict.fromkeys(("_flatten", "_settings_diff", "_events", "_same", "match_events", "compare"), "lab.features.compare"),
})


# --------------------------------------------------------------------------
# Config overrides
# --------------------------------------------------------------------------

_kind = _config.value_kind
PENDING_KEYS = _config.PENDING_KEYS
_pending = _config.is_pending


def validate_overrides(overrides) -> dict:
    """Shape check: {} or {"collision": {key: value}, "worldmap": {key: value}}; returns the normalised dict (empty groups dropped)."""
    try:
        return _config.validate_overrides(overrides)
    except _config.OverrideError as e:
        raise errors.CollisionError(422, str(e)) from e


def apply_overrides(config: dict, overrides: dict, group: str) -> dict:
    """A deep copy of `config` with the `group` overrides applied (dotted keys). Each key must exist and keep its JSON type;
    else CollisionError 422 naming the key. The loaded config is never mutated."""
    try:
        return _config.apply_overrides(config, overrides, group)
    except _config.OverrideError as e:
        raise errors.CollisionError(422, str(e)) from e


def apply_depth_profile(config: dict, variant: str, overrides: dict | None = None) -> tuple[dict, str]:
    """v26.5.20: the collision config with the run's depth profile merged in (base < profile < run overrides; the caller applies the
    overrides afterwards). Returns (config, profile name or "")."""
    try:
        return _config.apply_depth_profile(config, variant, overrides)
    except _config.OverrideError as e:
        raise errors.CollisionError(422, str(e)) from e


def check_overrides(overrides: dict, collision_cfg: dict, worldmap_cfg: dict) -> None:
    """Validate against the loaded configs before any work starts."""
    try:
        _config.check_overrides(overrides, collision_cfg, worldmap_cfg)
    except _config.OverrideError as e:
        raise errors.CollisionError(422, str(e)) from e


# --------------------------------------------------------------------------
# v26.5.1: the calibrated lens of a recording
# --------------------------------------------------------------------------

K_HFOV_TOL_DEG = 0.15  # without a header hfov: a settings hfov further from K's is a user value and wins over K
K_ASPECT_TOL = 0.02  # K's image aspect vs the grid's (grid height is rounded to whole cells)


def source_lens(sens, hfov_deg, projection, grid_w, grid_h, window=None, header_hfov=None):
    """The ``engine.core.lens.Lens`` of a run's grid from the recording's telemetry ``K`` (``sens["lens"]``: the median K of
    the written frames, in their pixels), or None (= the hfov-only lens: GoPro, no K, a fisheye run, a user hfov that
    is not the recording header's, or an image aspect that does not match the grid). ``header_hfov`` = the header's
    default hfov (``rec["headerDefaults"]["hfovDeg"]``, from the first frame's K): a settings hfov equal to it was not
    typed by the user, so the median K applies; any other value is a user choice and the hfov-only lens stays. Without
    a header hfov, K applies when its own hfov is within ``K_HFOV_TOL_DEG`` of the settings'.

    The stored Lab grids span the whole source frame at one cell size (a portrait window only masks columns of it, see
    ``profiles.grid_columns``), so the full-frame lens scales to ``grid_w`` x ``grid_h``. ``window`` ({x0, y0, w, h} in K
    pixels) maps K through a cropped view instead (``Lens.scaled_to``)."""
    from engine.core.lens import Lens
    from engine.core.settings import resolve_projection

    k = (sens or {}).get("lens")
    if not k or resolve_projection(projection, float(hfov_deg)) == "fisheye":
        return None
    try:
        lens = Lens.from_K(k["fx"], k["fy"], k["cx"], k["cy"], k["w"], k["h"])
    except (KeyError, TypeError, ValueError):
        return None
    if not (lens.fx > 0 and lens.fy > 0 and lens.w > 0 and lens.h > 0):
        return None
    view = window or {"w": lens.w, "h": lens.h}
    if abs((view["w"] / view["h"]) / (grid_w / grid_h) - 1.0) > K_ASPECT_TOL:
        return None
    full = lens.scaled_to(grid_w, grid_h, window)
    if header_hfov is not None:
        if abs(float(hfov_deg) - float(header_hfov)) > 1e-6:
            return None
    elif abs(full.hfov_deg - float(hfov_deg)) > K_HFOV_TOL_DEG:
        return None
    return full


def lens_of(doc):
    """The calibrated ``Lens`` stored in a collision's ``resolved`` / hazards ``settings`` (``lens``, source "K"), else None."""
    d = (doc or {}).get("lens")
    if not d or d.get("source") != "K":
        return None
    from engine.core.lens import Lens

    return Lens.from_dict(d)


def range_to_z(range_map, src_w, src_h, hfov_deg, lens=None):
    """Planar z of a ray-range map: the calibrated lens' rays, else the hfov-only equidistant lens of ``engine.student``."""
    if lens is not None:
        return lens.range_to_z(range_map)
    from engine.student.labels import range_to_z as _legacy

    return _legacy(range_map, src_w, src_h, hfov_deg)
