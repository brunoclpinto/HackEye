"""engine.tracking.course: collision-course labels from smoothed object paths and the reference pose (v26.4.7 S1)."""

from __future__ import annotations

from typing import Any

import numpy as np
import numpy.typing as npt

from engine.tracking import course as C

F64 = npt.NDArray[np.float64]
V = 1.4  # the user walks along +x
T: F64 = np.arange(0.0, 30.0, 1 / 6, dtype=np.float64)


def f64(a: Any) -> F64:
    return np.asarray(a, dtype=np.float64)


def straight_user() -> tuple[F64, F64]:
    return T, f64(np.stack([V * T, np.zeros_like(T)], axis=1))


def crossing_walker() -> F64:
    """Walks across the user's path (+y at 1.2 m/s) and is at the user's position at t = 5 s (x = 7)."""
    return f64(np.stack([np.full_like(T, 7.0), -6.0 + 1.2 * T], axis=1))


def oncoming_pass(offset: float) -> F64:
    """Walks towards the user along x, `offset` m to the side; they pass at t = 20 / 2.8 s."""
    return f64(np.stack([20.0 - V * T, np.full_like(T, offset)], axis=1))


def test_crossing_walker_is_on_course() -> None:
    ut, uxy = straight_user()
    r = C.course_along(T, crossing_walker(), ut, uxy, f64([0.0, 1.0]))
    assert r.course.tolist() == [True, True]
    assert r.closest_m[0] < 0.2 and abs(r.closest_s[0] - 5.0) < 0.2
    assert r.straight_course.all()
    assert r.valid.all() and r.straight_valid.all()


def test_passing_at_two_metres_is_not() -> None:
    ut, uxy = straight_user()
    r = C.course_along(T, oncoming_pass(2.0), ut, uxy, f64([0.0]))
    assert not r.course[0] and not r.straight_course[0]
    assert abs(r.closest_m[0] - 2.0) < 0.05 and abs(r.closest_s[0] - 20 / 2.8) < 0.2
    on = C.course_along(T, oncoming_pass(0.3), ut, uxy, f64([0.0]))
    assert on.course[0]


def test_user_turning_away() -> None:
    # the user walks +x for 2 s, then turns right and walks -y; the walker comes from +y, so the turn is away from it
    x = np.where(T < 2.0, V * T, V * 2.0)
    y = np.where(T < 2.0, 0.0, -V * (T - 2.0))
    xy = f64(np.stack([x, y], axis=1))
    walker = f64(np.stack([np.full_like(T, 7.0), 6.0 - 1.2 * T], axis=1))  # from +y towards -y, crosses y=0 at t = 5
    r = C.course_along(T, walker, T, xy, f64([0.0, 1.0]))
    assert r.straight_course.all()  # on the straight-ahead path it would meet the user
    assert not r.course.any()  # on the real path the user has turned away
    assert r.closest_m[0] > 3.0


def test_horizon_and_validity() -> None:
    ut, uxy = straight_user()
    short = T <= 3.0  # the object path ends at 3 s
    walker = oncoming_pass(2.0)[short]
    r = C.course_along(f64(T[short]), walker, ut, uxy, f64([0.0, 2.5]))
    assert not r.course.any() and not r.valid.any()  # cannot tell: the path stops before the horizon
    assert r.covered_s[0] == 3.0 and abs(r.covered_s[1] - 0.5) < 1e-9


def test_user_standing_still() -> None:
    uxy = f64(np.zeros((len(T), 2)))
    walker = f64(np.stack([np.full_like(T, 0.0), -6.0 + 1.0 * T], axis=1))  # walks across the standing user at t = 6
    r = C.course_along(T, walker, T, uxy, f64([0.0, 4.0]))
    assert r.course.tolist() == [True, True]
    assert r.straight_course.tolist() == [True, True]


def test_episodes() -> None:
    f = np.array([0, 1, 1, 0, 1, 0, 0, 0, 1], dtype=bool)
    assert C.episodes(f, max_gap=1) == [(1, 4), (8, 8)]
    assert C.episodes(f, max_gap=0) == [(1, 2), (4, 4), (8, 8)]
    assert C.episodes(np.zeros(3, bool)) == []


def test_build_course_rows() -> None:
    ut, uxy = straight_user()
    frame_t = f64(T[::6])  # 1 fps frames are enough here
    w = crossing_walker()
    n = len(frame_t)
    labels = {
        "frameT": frame_t,
        "objStatic": np.array([False, True]),
        "sObj": np.concatenate([np.zeros(n, int), np.ones(n, int)]),
        "sFrame": np.concatenate([np.arange(n), np.arange(n)]),
        "sX": np.concatenate([np.interp(frame_t, T, w[:, 0]), np.full(n, 3.0)]),
        "sY": np.concatenate([np.interp(frame_t, T, w[:, 1]), np.full(n, 0.0)]),
    }
    o = C.build_course(labels, ut, uxy)
    assert o["isMover"][:n].all() and not o["isMover"][n:].any()
    assert o["cCourse"][0] and o["cCourse"][3]
    assert not o["cCourse"][n:].any() and np.isnan(o["cClosestM"][n:]).all()
    assert not o["cCourse"][n - 1]  # the walker is past the user at the end
    none = {**labels, "sObj": np.zeros(0, int), "sFrame": np.zeros(0, int), "sX": np.zeros(0), "sY": np.zeros(0)}
    empty = C.build_course(none, ut, uxy)
    assert len(empty["cCourse"]) == 0


def test_min_cover_makes_short_paths_certain() -> None:
    ut, uxy = straight_user()
    short = T <= 5.0  # the object path ends at 5 s: 5 s of the 8 s horizon
    walker = f64(oncoming_pass(2.0)[short])
    full = C.course_along(f64(T[short]), walker, ut, uxy, f64([0.0]))
    soft = C.course_along(f64(T[short]), walker, ut, uxy, f64([0.0]), C.CourseConfig(min_cover_s=4.0))
    assert not full.valid[0] and soft.valid[0] and not soft.course[0]
