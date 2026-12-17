"""Track re-link: a new mover track that appears where a mover track was a moment ago is the same object."""
# ruff: noqa: E501

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from engine.core.types import Item, Track

__all__ = ["relink"]


def _bearing(lateral: float, distance: float) -> float:
    return math.degrees(math.atan2(lateral, max(distance, 1e-6)))


def relink(
    tracks: dict[int, Track], items: list[Item], matches: dict[int, int], t: float, cfg: dict[str, Any]
) -> dict[int, tuple[int, bool]]:
    """v26.5.9 (``tracking.relink``, review 4, 135 s: the cyclist fragmented into the track ids 2954, 2966, 2981, 2987 within a second, each
    new one without history, said fresh): {item index: (parent track id, takeover)} for every unmatched mover item that continues a track.

    The parent is a track of the same class, last seen within ``relinkS`` s, whose position (its last one, or its last one moved on by its
    own closing speed) is within ``relinkM`` m of the item (ground distance), or, when the distances are unreliable (the item is clipped or
    farther than ``farM``), whose bearing is within ``relinkBearingDeg`` of the item's.

    * a parent that found no item this frame (lost) is TAKEN OVER (``takeover`` True): the item continues the same track id, with its
      history, its "said" state and its motion;
    * a parent that is matched to another item this frame (still alive: the object is split into fragments) is only a parent
      (``takeover`` False): the new track inherits its age and its "said" state (the caller copies them), classes in ``aliveClasses``.
      v26.5.11 (review 5, 239 s: person added to ``aliveClasses``): another person in a crowd is not a fragment of this one, so for a class in
      ``aliveM`` (person: 0.6 m) a still-alive parent counts only within that distance, and never by bearing (a far item at 22 m in the bearing of a
      person at 2.7 m was inheriting the near person's "said" state)."""
    relink_s = float(cfg.get("relinkS", 1.0))
    relink_m = float(cfg.get("relinkM", 1.5))
    bear = float(cfg.get("relinkBearingDeg", 10.0))
    far = float(cfg.get("farM", 15.0))
    alive_classes = frozenset(cfg.get("aliveClasses", ("rider", "vehicle")))
    alive_m = {
        str(k): float(v) for k, v in (cfg.get("aliveM") or {}).items()
    }  # v26.5.11: a tighter limit for a parent that is still alive
    taken = set(matches.values())
    cur: dict[int, Item] = {tid: items[ii] for ii, tid in matches.items()}
    pairs: list[tuple[float, int, int, bool]] = []
    for ii, it in enumerate(items):
        if ii in matches or it.group != "moving" or it.lane_part or it.coasting or it.ghost:
            continue
        unreliable = it.clipped or it.distance_m >= far
        for tid, tr in tracks.items():
            if tr.group != "moving" or tr.class_name != it.class_name or tr.lane_part:
                continue
            alive = tid in taken
            if alive and it.class_name not in alive_classes:
                continue
            dt = t - tr.last_t
            if alive:
                src = cur[tid]
                pd, pl, dt = (
                    src.distance_m,
                    src.lateral_m,
                    0.0,
                )  # the fragment sits beside its parent's item of this frame
            else:
                if dt <= 0 or dt > relink_s + 1e-9:
                    continue
                pd, pl = tr.last_distance, tr.last_lateral
            d_pos = math.hypot(it.distance_m - pd, it.lateral_m - pl)
            if not alive and tr.closing is not None:
                pred = pd - tr.closing * dt
                d_pos = min(d_pos, math.hypot(it.distance_m - pred, it.lateral_m - pl))
            if d_pos <= (alive_m.get(it.class_name, relink_m) if alive else relink_m):
                pairs.append((d_pos, ii, tid, alive))
            elif (
                unreliable
                and not (alive and it.class_name in alive_m)
                and abs(_bearing(it.lateral_m, it.distance_m) - _bearing(pl, pd)) <= bear
            ):
                pairs.append(
                    (relink_m + abs(_bearing(it.lateral_m, it.distance_m) - _bearing(pl, pd)) / 100.0, ii, tid, alive)
                )
    pairs.sort(key=lambda p: p[0])
    out: dict[int, tuple[int, bool]] = {}
    used: set[int] = set()
    for _, ii, tid, alive in pairs:
        if ii in out or (not alive and tid in used):
            continue
        out[ii] = (tid, not alive)
        if not alive:
            used.add(tid)
    return out
