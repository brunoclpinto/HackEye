"""v26.5.3: the near-zone hold (engine.tracking.hold), the side / near hold of Coast and the people rules."""

from __future__ import annotations

import math
from types import SimpleNamespace
from typing import Any

from engine.core.types import Item, Track
from engine.tracking.coast import Coast
from engine.tracking.hold import NearHold, mode_on


def _item(
    tid: int = 1,
    group: str = "static",
    dist: float = 3.0,
    lat: float = 0.0,
    bearing: float = 0.0,
    clipped: bool = False,
    cls: str = "pole",
) -> Item:
    return Item(
        group=group, class_name=cls, bbox=[0.4, 0.4, 0.5, 0.9], contact_y=0.9, distance_m=dist, lateral_m=lat,
        bearing=bearing, clock=12, pan=0.0, area_frac=0.01, clipped=clipped, touches=True, lane_hit=True,
        along_path=False, lane_cover=0.3, track_id=tid, role="danger", collision=True, settled=True, role_run=3,
        role_s=1.0,
    )  # fmt: skip


def _hold(**kw: Any) -> NearHold:
    return NearHold({"enabled": True, **kw})


def _tracks(*ids: int) -> dict[int, Any]:
    ns = dict(present_run=0, present_t0=None, last_t=0.0, last_distance=0.0, last_lateral=0.0)
    return {i: SimpleNamespace(**ns) for i in ids}


def test_mode_on_reads_the_strings_of_the_frozen_config_as_on() -> None:
    assert mode_on("mobile") and mode_on("auto") and mode_on("on") and mode_on("true")
    assert not mode_on("off") and not mode_on("")  # a string that is no on-word is off
    assert mode_on(True) and not mode_on(False)


def test_a_clipped_lane_static_is_held_and_its_distance_follows_the_pose_until_passed() -> None:
    h = _hold()
    it = _item(dist=2.1, clipped=True)
    h.observe(it, 0.0, (0.0, 0.0, 0.0), 2.4, 0.3)
    tr = _tracks(1)
    seen_dist = []
    for k in range(1, 8):  # 0.5 m per frame along the heading 0 (north)
        out = h.items(0.1 * k, {}, (0.0, 0.5 * k, 0.0), tr, 0.6, 0.7, True, None, 2.4, None)
        if not out:
            break
        g = out[0]
        seen_dist.append(round(g.distance_m, 2))
        assert g.ghost and g.held == "near" and g.clipped
        assert g.lane_hit and g.map_cells == 1 and g.role == "danger"
    assert seen_dist == [1.6, 1.1, 0.6, 0.1]
    ep = h.episodes[-1]
    assert ep["end"] == "passed" and ep["class"] == "pole" and ep["exitM"] == 2.1
    assert math.isclose(ep["walkedM"], 2.5, abs_tol=0.01)  # from the last measurement (2.1 m) to the pass


def test_nothing_is_held_for_an_item_that_was_not_a_lane_danger_or_not_near_the_edge() -> None:
    h = _hold()
    far = _item(dist=6.0)
    h.observe(far, 0.0, (0.0, 0.0, 0.0), 2.4, 0.3)
    assert h.items(0.2, {}, (0.0, 1.0, 0.0), _tracks(1), 0.6, 0.7, True, None, 2.4, None) == []
    side = _item(dist=1.5, clipped=True)
    side.collision = False
    h.observe(side, 0.0, (0.0, 0.0, 0.0), 2.4, 0.3)
    assert h.items(0.2, {}, (0.0, 0.5, 0.0), _tracks(1), 0.6, 0.7, True, None, 2.4, None) == []


def test_a_held_item_that_turns_out_of_the_lane_is_no_longer_in_it() -> None:
    h = _hold()
    h.observe(_item(dist=2.0, lat=0.2, clipped=True), 0.0, (0.0, 0.0, 0.0), 2.4, 0.3)
    # the user turned 40 degrees right: the pole is now to the left of the walking axis
    g = h.items(0.2, {}, (0.0, 0.4, 40.0), _tracks(1), 0.6, 0.7, True, None, 2.4, None)[0]
    assert not g.lane_hit and g.map_cells == 0 and g.lateral_m < -0.6


def test_a_held_item_ends_when_the_ground_is_clear_beyond_the_visible_ground_or_it_comes_back() -> None:
    h = _hold(goneS=0.1)
    h.observe(_item(dist=2.3, clipped=True), 0.0, (0.0, 0.0, 0.0), 2.4, 0.3)
    tr = _tracks(1)
    clear = lambda fwd, right: (True, True)  # noqa: E731
    # at 2.3 m the item is not beyond the visible ground + goneMargin: no "gone" yet
    assert h.items(0.1, {}, (0.0, 0.0, 0.0), tr, 0.6, 0.7, True, None, 2.4, clear)
    # the user stepped back (a stop and a short back-up): it is 3.0 m ahead, clear ground twice: gone
    assert h.items(0.2, {}, (0.0, -0.7, 0.0), tr, 0.6, 0.7, True, None, 2.4, clear)
    assert h.items(0.3, {}, (0.0, -0.7, 0.0), tr, 0.6, 0.7, True, None, 2.4, clear) == []
    assert h.episodes[-1]["end"] == "gone"
    # a track that is seen again ends its hold as a rematch and records the propagated and measured distances
    h2 = _hold()
    h2.observe(_item(dist=2.0, clipped=True), 0.0, (0.0, 0.0, 0.0), 2.4, 0.3)
    assert h2.items(0.1, {}, (0.0, 0.5, 0.0), _tracks(1), 0.6, 0.7, True, None, 2.4, None)
    h2.items(0.2, {1: _item(dist=1.2)}, (0.0, 0.6, 0.0), _tracks(1), 0.6, 0.7, True, None, 2.4, None)
    ep = h2.episodes[-1]
    assert ep["end"] == "rematch" and ep["measuredM"] == 1.2 and ep["propagatedM"] == 1.4


def test_the_hold_uses_a_trusted_static_world_track_when_there_is_one_and_the_map_ghost_wins() -> None:
    h = _hold()
    h.observe(_item(dist=2.0, clipped=True), 0.0, (0.0, 0.0, 0.0), 2.4, 0.3)
    w = {"x": 0.3, "y": 2.2, "static": True, "trusted": True, "promoted": False}
    g = h.items(0.1, {}, (0.0, 0.5, 0.0), _tracks(1), 0.6, 0.7, True, lambda tid, t: w, 2.4, None)[0]
    assert math.isclose(g.distance_m, 1.7, abs_tol=1e-6) and math.isclose(g.lateral_m, 0.3, abs_tol=1e-6)
    assert h.active[1]["place"] == "track"
    assert (
        h.items(0.2, {}, (0.0, 0.6, 0.0), _tracks(1), 0.6, 0.7, True, None, 2.4, None, {1}) == []
    )  # a map ghost this frame


def test_the_gait_distance_is_accumulated_for_the_propagation_check() -> None:
    h = _hold()
    h.observe(_item(dist=2.0, clipped=True), 0.0, (0.0, 0.0, 0.0), 2.4, 0.3)
    h.items(0.1, {}, (0.0, 0.1, 0.0), _tracks(1), 0.6, 0.7, True, None, 2.4, None)
    h.advance(0.5, 1.2)
    h.advance(0.5, None)
    assert h.active[1]["gaitM"] == 0.6


def test_off_means_off() -> None:
    h = NearHold({"enabled": False})
    h.observe(_item(dist=2.0, clipped=True), 0.0, (0.0, 0.0, 0.0), 2.4, 0.3)
    assert h.items(0.1, {}, (0.0, 0.5, 0.0), _tracks(1), 0.6, 0.7, True, None, 2.4, None) == []


# ---- the side / near hold of the coast ------------------------------------------------------------------------------


def _pose(x: float = 0.0, y: float = 0.0, th: float = 0.0, speed: float = 1.2) -> Any:
    return SimpleNamespace(x=x, y=y, theta=th, speed=speed, speed_t=0.0, hold_s=5.0)


def _mover(tid: int, dist: float, lat: float, bearing: float) -> Item:
    it = _item(tid, group="moving", dist=dist, lat=lat, bearing=bearing, cls="person")
    it.moving, it.people, it.speak, it.from_side = True, True, True, "left"
    return it


def _feed(c: Coast, tid: int, view: Any, bearing: float, lat: float, dist: float) -> None:
    """Three measurements, 0.2 s apart, of a person walking along +x (east) from x = lat."""
    for k in range(4):
        it = _mover(tid, dist, lat + 0.6 * 0.2 * k, bearing)
        c.observe(it, 0.2 * k, _pose(), view)
    c.last[tid] = (_mover(tid, dist, lat + 0.36, bearing), 0.6)


def test_a_mover_out_of_the_side_is_held_longer_and_marked_side() -> None:
    cfg = {"enabled": True, "seconds": 2.0, "vehicleSeconds": 3.0, "minPoints": 3, "minSpanSeconds": 0.5}
    c = Coast(cfg, {"side": 4.0, "near": 4.0, "edgeDeg": 5.0, "nearM": 0.5})
    view = (2.4, -34.0, 34.0)
    _feed(c, 1, view, 31.0, -2.0, 3.0)  # last seen 3 deg inside the left... right edge
    tr = {1: Track.__new__(Track)}
    tr[1].present_run, tr[1].first_t = 0, -5.0
    ext = lambda tid: {"x": 2.0, "y": 3.0, "vx": 0.6, "vy": 0.0, "trusted": True}  # noqa: E731
    out = c.items(3.0, {}, _pose(), tr, 0.7, None, ext)  # 2.4 s after the last sight: beyond the plain 2 s
    assert out and out[0].held == "side" and out[0].coasting and out[0].speak
    assert c.items(5.0, {}, _pose(), tr, 0.7, None, ext) == []  # 4.4 s: over


def test_a_young_track_a_noisy_velocity_or_a_missing_flag_leave_the_coast_unchanged() -> None:
    cfg = {"enabled": True, "seconds": 2.0, "vehicleSeconds": 3.0, "minPoints": 3, "minSpanSeconds": 0.5}
    c = Coast(cfg, {"side": None, "near": None})
    _feed(c, 1, (2.4, -34.0, 34.0), 31.0, -2.0, 3.0)
    tr = {1: Track.__new__(Track)}
    tr[1].present_run, tr[1].first_t = 0, -5.0
    assert c.items(3.0, {}, _pose(), tr, 0.7, None, None) == []  # 2.4 s after the last sight: the plain 2 s
    g = Coast(cfg)
    _feed(g, 1, None, 31.0, -2.0, 3.0)
    assert g.items(2.0, {}, _pose(), tr, 0.7, None, None)[0].held == ""


# ---- people beside the path / catching up (stages._people_beside) -------------------------------------------------


def _pb(**kw: Any) -> tuple[Any, Any]:
    s = SimpleNamespace(
        pb_cfg={"besideMarginM": 0.7, "minLatMps": 0.2, "catchUpMinClosingMps": 0.2},
        lane_half=0.6,
        roles={"beepLateralM": 0.9, "movingDangerSteps": 10, "dangerSteps": 10, "finalSteps": 3},
        pb_counts={"beside": 0, "catchUp": 0},
        pb_log=[],
    )
    f = SimpleNamespace(walk_yaw=kw.get("walk_yaw", 0.0), t=5.0)
    return s, f


def _person(lat: float, dist: float = 5.0, **kw: Any) -> Item:
    it = _item(7, group="moving", dist=dist, lat=lat, cls="person")
    it.people, it.role, it.collision, it.steps, it.label, it.clock_text = (
        True,
        "danger",
        False,
        dist / 0.7,
        "person",
        "12:30",
    )
    it.moving, it.receding, it.fast = kw.get("moving", False), kw.get("receding", False), False
    it.closing, it.lat_vel = kw.get("closing"), kw.get("lat_vel")
    return it


def test_a_person_beside_the_path_is_silent_unless_they_move_into_it() -> None:
    from engine.pipeline.stages import _people_beside

    s, f = _pb()
    p = _person(2.0)
    _people_beside(s, f, p)
    assert p.role == "none" and s.pb_counts["beside"] == 1 and s.pb_log[0]["kind"] == "beside"
    q = _person(2.0, moving=True, lat_vel=-0.5)  # walking towards the axis
    _people_beside(s, f, q)
    assert q.role == "danger"
    r = _person(1.0)  # inside lane half 0.6 + margin 0.7 = 1.3
    _people_beside(s, f, r)
    assert r.role == "danger"
    c = _person(2.0)
    c.collision = True  # on a collision course: untouched
    _people_beside(s, f, c)
    assert c.role == "danger"


def test_beside_is_measured_from_the_walking_axis() -> None:
    from engine.pipeline.stages import _people_beside

    s, f = _pb(walk_yaw=20.0)  # the walking axis points 20 deg right of the camera: a person at camera lateral 2.0, 5 m
    p = _person(2.0)  # is at 2.0 cos20 - 5 sin20 = 0.17 m from the axis: in the lane
    _people_beside(s, f, p)
    assert p.role == "danger"


def test_a_person_we_catch_up_on_beeps_without_a_phrase() -> None:
    from engine.pipeline.stages import _people_beside

    s, f = _pb()
    p = _person(0.2, dist=3.0, moving=True, receding=True, closing=0.5)
    _people_beside(s, f, p)
    assert p.role == "danger" and p.collision and not p.speak and s.pb_counts["catchUp"] == 1
    q = _person(0.2, dist=3.0, moving=True, receding=True, closing=0.0)  # steady gap: the "moving away" phrase stays
    q.collision = False
    _people_beside(s, f, q)
    assert not q.collision and q.speak


def test_passing_close_reads_a_mover_held_from_the_side_but_not_a_plain_coast() -> None:
    from engine.speech.walls import passing_close

    cfg = {"minClosingMps": 0.8, "lateralM": 1.5, "maxSteps": 4.0}
    it = _mover(3, 2.0, 1.2, 40.0)
    it.collision, it.closing, it.steps, it.coasting, it.receding = False, 1.2, 2.0, True, False
    assert not passing_close(it, cfg)
    it.held = "side"
    assert passing_close(it, cfg)


def test_a_young_track_and_a_wild_line_fit_are_not_held() -> None:
    cfg = {"enabled": True, "seconds": 2.0, "vehicleSeconds": 3.0, "minPoints": 3, "minSpanSeconds": 0.5}
    hold = {"side": 4.0, "near": 4.0, "edgeDeg": 5.0, "nearM": 0.5}
    young = Coast(cfg, hold)
    _feed(young, 1, (2.4, -34.0, 34.0), 31.0, -2.0, 3.0)
    tr = {1: Track.__new__(Track)}
    tr[1].present_run, tr[1].first_t = 0, 0.1  # followed for 0.5 s only
    assert young.items(3.0, {}, _pose(), tr, 0.7, None, None) == []
    wild = Coast(cfg, hold)
    _feed(wild, 1, (2.4, -34.0, 34.0), 31.0, -2.0, 3.0)
    tr[1].first_t = -5.0
    ext = lambda tid: {"x": 2.0, "y": 3.0, "vx": 9.0, "vy": 0.0, "trusted": True}  # noqa: E731
    assert wild.items(3.0, {}, _pose(), tr, 0.7, None, ext) == []  # a person at 9 m/s is a line-fit artefact
    car = Coast(cfg, hold)
    _feed(car, 1, (2.4, -34.0, 34.0), 31.0, -2.0, 3.0)
    car.last[1][0].people, car.last[1][0].moving = False, None  # a vehicle of unknown motion
    assert car.items(3.0, {}, _pose(), tr, 0.7, None, None) == []
    ok = Coast(cfg, hold)
    _feed(ok, 1, (2.4, -34.0, 34.0), 31.0, -2.0, 3.0)
    # no trusted world track, but a person's own line fit (0.6 m/s along +x) and an old enough track: held
    assert ok.items(3.0, {}, _pose(), tr, 0.7, None, None)[0].held == "side"
