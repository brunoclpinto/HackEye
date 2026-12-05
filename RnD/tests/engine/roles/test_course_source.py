"""v26.4.7 (W2): ``roles.courseSource`` "image" | "world" -- the beep course of a mover from the image track or from
its trusted world track (the previous frame's, because the world-track step runs after the roles stage)."""

from __future__ import annotations

import copy
import importlib
import json
from typing import Any

import pytest

import collision
from engine.core.types import Item
from engine.pipeline.glue import world_courses
from engine.roles.roles import assign_role, course, fast_warning, on_collision_course

IMAGE: dict[str, Any] = {"courseMaxSeconds": 8.0, "beepLateralM": 0.9, "courseMinClosingMps": 0.2}
WORLD: dict[str, Any] = {**IMAGE, "courseSource": "world"}


def _mover(**kw: Any) -> Item:
    base: dict[str, Any] = {
        "group": "moving",
        "class_name": "person",
        "people": True,
        "bbox": [0.4, 0.2, 0.5, 0.6],
        "contact_y": 0.6,
        "distance_m": 6.0,
        "lateral_m": 0.2,
        "bearing": 0.0,
        "clock": 12,
        "pan": 0.0,
        "area_frac": 0.01,
        "clipped": False,
        "touches": True,
        "lane_hit": False,
        "along_path": False,
        "lane_cover": 0.0,
        "area_m2": 1.0,
        "moving": True,
        "closing": 2.0,
        "lat_vel": 0.0,
    }
    base.update(kw)
    return Item(**base)


def test_image_mode_ignores_the_world_track() -> None:
    it = _mover(wcourse=(1.0, 0.0, True))  # a world course that would beep; the image says 3 s, lateral 0.2
    assert course(it, IMAGE) == (3.0, 0.2)
    far = _mover(lateral_m=3.0, wcourse=(1.0, 0.0, True))
    assert not on_collision_course(far, IMAGE)
    assert not on_collision_course(far, {**IMAGE, "courseSource": "image"})


def test_world_mode_reads_the_track_fields() -> None:
    it = _mover(closing=0.0, lateral_m=3.0, wcourse=(2.5, -0.4, True))  # the image has no course at all
    assert course(it, WORLD) == (2.5, -0.4)
    assert on_collision_course(it, WORLD)
    assert not on_collision_course(_mover(wcourse=(2.5, -0.4, False)), WORLD)  # not onCourse
    assert not on_collision_course(_mover(wcourse=(9.0, 0.0, True)), WORLD)  # beyond courseMaxSeconds
    assert not on_collision_course(_mover(wcourse=(2.0, 1.2, True)), WORLD)  # beyond beepLateralM
    assert on_collision_course(_mover(wcourse=(8.0, -0.9, True)), WORLD)  # limits are inclusive


def test_world_mode_falls_back_to_the_image_course_without_a_track() -> None:
    it = _mover()
    assert course(it, WORLD) == course(it, IMAGE) == (3.0, 0.2)
    assert on_collision_course(it, WORLD) == on_collision_course(it, IMAGE) is True


def test_fast_warning_always_uses_the_image_course() -> None:
    cfg = {**WORLD, "fastWarnSeconds": 6.0, "movingLaneHalfWidthM": 3.0}
    it = _mover(fast=True, wcourse=(99.0, 50.0, False))
    assert fast_warning(it, cfg) == fast_warning(it, {**cfg, "courseSource": "image"}) is True


def test_assign_role_marks_the_source_only_in_world_mode() -> None:
    roles: dict[str, Any] = {
        "dangerSteps": 10,
        "finalSteps": 3,
        "movingDangerSteps": 10,
        "peopleSpeakMinSteps": 5,
        "contextMaxDistanceM": 25.0,
        **IMAGE,
    }
    span = (0.0, 1.0)
    a = _mover(closing=0.0, steps=3.0, wcourse=(2.0, 0.0, True))
    assign_role(a, span, roles, 0.8, 0.74)
    assert a.course_src == "" and not a.collision  # image: nothing written, image course (not closing) -> no beep
    b = _mover(closing=0.0, steps=3.0, wcourse=(2.0, 0.0, True))
    assign_role(b, span, {**roles, "courseSource": "world"}, 0.8, 0.74)
    assert b.course_src == "world" and b.collision and b.role == "danger"
    c = _mover(steps=3.0)
    assign_role(c, span, {**roles, "courseSource": "world"}, 0.8, 0.74)
    assert c.course_src == "image"
    s = _mover(group="static", class_name="pole", wcourse=None)
    assign_role(s, span, {**roles, "courseSource": "world"}, 0.8, 0.74)
    assert s.course_src == ""  # statics carry no course source


def test_world_courses_glue() -> None:
    def row(**kw: Any) -> dict[str, Any]:
        return {"trusted": True, "cpaM": 0.5, "cpaS": 3.0, "ttcS": 2.0, "onCourse": True, "right": -1.0, **kw}

    rows = [
        row(imageTracks=[7, 8]),
        row(cpaM=0.4, cpaS=4.0, ttcS=None, onCourse=False, right=0.0, relHeadingDeg=-20.0, imageTracks=[9]),
        row(trusted=False, imageTracks=[10]),
        row(cpaM=None, cpaS=None, imageTracks=[11]),
    ]
    out = world_courses(rows)
    assert out == {7: (2.0, -0.5, True), 8: (2.0, -0.5, True), 9: (4.0, -0.4, False)}
    assert world_courses(None) == {}


def _tiny(config: dict[str, Any]) -> dict[str, Any]:
    run_window = importlib.import_module("tests.worldtracks_fixtures").run_window

    for name, i in (("chest0004_review7", 0), ("4929_review4", 0)):
        _meta, doc, _ev = run_window(name, i, None, config)
        if any(h["group"] == "moving" for f in doc["frames"] for h in f["hazards"]):
            return doc  # type: ignore[no-any-return]
    pytest.skip("no fixture window with a mover")


def test_tiny_run_world_source_marks_hazards_and_image_is_unchanged() -> None:
    base = collision.load_config()
    assert base["roles"]["courseSource"] == "image"
    doc_img = _tiny(base)
    assert "courseSource" not in json.dumps(doc_img["frames"])  # 0 drift: nothing new is written
    cfg = copy.deepcopy(base)
    cfg["roles"]["courseSource"] = "world"
    doc_w = _tiny(cfg)
    srcs = [h["courseSource"] for f in doc_w["frames"] for h in f["hazards"] if "courseSource" in h]
    assert srcs and set(srcs) <= {"world", "image"}
    assert all(h["group"] == "moving" for f in doc_w["frames"] for h in f["hazards"] if "courseSource" in h)
    # the first frame has no previous world track: image
    assert all("courseSource" not in h or h["courseSource"] == "image" for h in doc_w["frames"][0]["hazards"])
