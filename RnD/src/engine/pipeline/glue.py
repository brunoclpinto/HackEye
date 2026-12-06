"""Glue helpers of the frame pipeline: bottom-row distance, hidden-cell lookup, mover velocity, world-track timing."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any

from engine.core import groundgeom
from engine.core.groundgeom import ego_frame
from engine.core.types import Item, trusted_track
from engine.decision.features import item_features, rows_matrix
from engine.depthscale.lidar import fuse_metres, object_correct
from engine.output.hazards import hazard_dict

if TYPE_CHECKING:
    from collections.abc import Callable

__all__ = [
    "LAST_WORLD_TRACKS_MS",
    "apply_decision",
    "bottom_distance",
    "fuse_metres",
    "hidden_fn",
    "object_correct",
    "object_kinds",
    "predict_velocities",
]


# ms of the world-track step per frame of the last run_collision (metrics tool; not in the output)
LAST_WORLD_TRACKS_MS: list[float] = []


def bottom_distance(ob: Any, horizon: float, cam_h: float, gh: int, f: float) -> float:
    """Forward distance of the last image row on the centre column (the ground seen at the bottom),
    as the map's ``objectClearBottomM`` uses it."""
    try:
        if ob is not None and getattr(ob, "geometry", False):
            d = float(groundgeom.ground_point(ob.geo, float(ob.gh), ob.gw / 2.0, float(horizon), ob.cam_h)[0])
            return d if math.isfinite(d) else 0.0
        return float(cam_h) * f / (max(1.0 - float(horizon), 1e-6) * gh)
    except Exception:
        return 0.0


def hidden_fn(ob: Any) -> Callable[[float, float], bool] | None:
    """``(fwd, right) -> bool``: the online map's cell there is hidden behind a building in this frame
    (None without a map)."""
    if ob is None or getattr(ob, "ray_hidden", None) is None:
        return None
    hid = ob.ray_hidden

    def hidden(fwd: float, right: float) -> bool:
        r, c = ob.orow - int(round(fwd / ob.cell)), ob.oc + int(round(right / ob.cell))  # noqa: RUF046
        return 0 <= r < hid.shape[0] and 0 <= c < hid.shape[1] and bool(hid[r, c])

    return hidden


def predict_velocities(items: list[Item], wtracks: Any, t: float, theta: float, pcfg: dict[str, Any]) -> None:
    """Predictive speech: a mover with a trusted, moving world track carries its velocity in our frame (``pred_v``)."""
    top = float(pcfg.get("maxMoverMps", 12.0))
    for it in items:
        if it.group != "moving" or it.lane_part or it.ghost:
            continue
        e = trusted_track(wtracks, it.track_id, t)
        if e is None or e["static"] or math.hypot(e["vx"], e["vy"]) > top:
            continue
        it.pred_v = ego_frame((0.0, 0.0, math.degrees(theta)), e["vx"], e["vy"])


def world_courses(rows: list[dict[str, Any]] | None) -> dict[int, tuple[float, float, bool]]:
    """(v26.4.7, ``roles.courseSource`` "world") The course of every trusted world track in this frame's output, per
    image track id: (seconds to the meeting = ``ttcS`` or else ``cpaS``, lateral m at the meeting = ``cpaM`` signed by
    the side the item is on (``right``, else the sign of ``relHeadingDeg``), ``onCourse``). Under
    ``worldTracks.model`` "learned" the rows carry the learned path's metrics."""
    out: dict[int, tuple[float, float, bool]] = {}
    for r in rows or []:
        if not r.get("trusted") or r.get("cpaM") is None or r.get("cpaS") is None:
            continue
        t = r["ttcS"] if r.get("ttcS") is not None else r["cpaS"]
        side = r.get("right") or r.get("relHeadingDeg") or 0.0
        lat = -float(r["cpaM"]) if side < 0 else float(r["cpaM"])
        for tid in r.get("imageTracks") or []:
            out[int(tid)] = (float(t), lat, bool(r.get("onCourse")))
    return out


def apply_decision(
    items: list[Item],
    dec: Any,
    wrows: dict[int, dict[str, Any]] | None,
    ego: dict[str, Any],
    roles: dict[str, Any] | None = None,
    count_age: bool = True,
) -> int:
    """(v26.4.8) The learned head decides ``collision`` and ``speak`` of every danger item (the role and the
    urgency stay the rules'). The features are those of the rows (``engine.decision.item_features``): the item's
    hazards entry, the frame's ``ego`` dict (``speedMps`` rounded as in the output, ``stationary``), the item's
    world track of the previous frame (``wrows``, by image track id) and the number of frames its track was in the
    output before (``count_age`` False on a v26.4.9 non-keyframe: the age counts keyframes).
    Returns the number of items decided."""
    sel = [it for it in items if it.role == "danger"]
    ages = [dec.seen.get(it.track_id, 0) for it in sel]
    n = 0
    if sel:
        x = rows_matrix(
            [
                item_features(hazard_dict(it), ego, (wrows or {}).get(it.track_id), age, roles)
                for it, age in zip(sel, ages, strict=True)
            ]
        )
        beep, speak = dec.decide(x)
        for it, b, sp in zip(sel, beep, speak, strict=True):
            it.collision, it.speak = b, sp
        n = len(sel)
    for it in items:
        if count_age and it.track_id >= 0:
            dec.seen[it.track_id] = dec.seen.get(it.track_id, 0) + 1
    return n


def object_kinds(class_names: list[str]) -> Any:
    """(n,) bool lookup of the classes the world map calls a static object (the Lab's LiDAR score applies the mobile
    object factor with it, v26.5.2)."""
    from engine import worldmap

    return worldmap.class_kinds(worldmap.load_config(), list(class_names)) == worldmap.KIND_OBJECT
