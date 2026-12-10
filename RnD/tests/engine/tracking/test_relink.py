"""v26.5.9: ``engine.tracking.relink``: a new mover track where a mover track was a moment ago is the same object."""

from __future__ import annotations

import importlib
from typing import Any

_tc: Any = importlib.import_module("tests.test_collision")
_item: Any = _tc._item
col: Any = _tc.col

CFG: dict[str, Any] = {
    "relinkS": 1.0,
    "relinkM": 1.5,
    "relinkBearingDeg": 10.0,
    "farM": 15.0,
    "aliveClasses": ["rider", "vehicle"],
}


def _it(cls: str, dist: float, lat: float, clipped: bool = False) -> Any:
    it = _item(0, "danger", dist / 0.7, cls, group="moving")
    it.class_name, it.distance_m, it.lateral_m, it.clipped = cls, dist, lat, clipped
    return it


def _tr(tid: int, cls: str, dist: float, lat: float, last_t: float, closing: float | None = None) -> Any:
    tr = col._Track(tid, "moving", cls, col.Box(0.4, 0.5, 0.5, 0.6), last_t, last_t - 2.0, dist, lat)
    tr.closing = closing
    return tr


def test_a_lost_track_is_taken_over() -> None:
    from engine.tracking.relink import relink

    tracks = {7: _tr(7, "rider", 4.0, -1.3, 10.0)}
    out = relink(tracks, [_it("rider", 3.2, -1.5)], {}, 10.3, CFG)
    assert out == {0: (7, True)}


def test_too_late_or_too_far_or_another_class_is_no_link() -> None:
    from engine.tracking.relink import relink

    tracks = {7: _tr(7, "rider", 4.0, -1.3, 10.0)}
    assert relink(tracks, [_it("rider", 3.2, -1.5)], {}, 11.2, CFG) == {}
    assert relink(tracks, [_it("rider", 9.0, -1.5)], {}, 10.3, CFG) == {}
    assert relink(tracks, [_it("person", 3.2, -1.5)], {}, 10.3, CFG) == {}


def test_the_parent_is_moved_on_by_its_own_closing() -> None:
    from engine.tracking.relink import relink

    tracks = {7: _tr(7, "rider", 4.0, -1.3, 10.0, closing=-5.0)}  # receding at 5 m/s: 0.4 s later it is 2 m further
    assert relink(tracks, [_it("rider", 6.0, -1.3)], {}, 10.4, CFG) == {0: (7, True)}


def test_a_fragment_beside_an_alive_rider_inherits_but_a_person_does_not() -> None:
    from engine.tracking.relink import relink

    tracks = {7: _tr(7, "rider", 4.0, -1.3, 10.3), 8: _tr(8, "person", 4.0, -1.3, 10.3)}
    items = [_it("rider", 4.0, -1.3), _it("rider", 2.9, -1.4), _it("person", 4.0, -1.3), _it("person", 2.9, -1.4)]
    out = relink(tracks, items, {0: 7, 2: 8}, 10.3, CFG)
    assert out == {1: (7, False)}


def test_far_item_links_by_bearing() -> None:
    from engine.tracking.relink import relink

    tracks = {7: _tr(7, "person", 20.0, 3.0, 10.0)}
    assert relink(tracks, [_it("person", 28.0, 4.1)], {}, 10.3, CFG) == {
        0: (7, True)
    }  # same bearing (8.5 vs 8.3 deg), 8 m apart
    assert relink(tracks, [_it("person", 28.0, 10.0)], {}, 10.3, CFG) == {}


def test_one_item_per_lost_track() -> None:
    from engine.tracking.relink import relink

    tracks = {7: _tr(7, "rider", 4.0, -1.3, 10.0)}
    out = relink(tracks, [_it("rider", 3.5, -1.3), _it("rider", 3.9, -1.3)], {}, 10.2, CFG)
    assert out == {1: (7, True)}  # the nearer one


def test_matched_items_and_static_items_are_left_alone() -> None:
    from engine.tracking.relink import relink

    tracks = {7: _tr(7, "rider", 4.0, -1.3, 10.0)}
    st = _it("rider", 3.5, -1.3)
    st.group = "static"
    assert relink(tracks, [st], {}, 10.2, CFG) == {}
    assert relink(tracks, [_it("rider", 3.5, -1.3)], {0: 99}, 10.2, CFG) == {}
