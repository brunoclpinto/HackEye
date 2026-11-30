"""The decision pass (v26.4.8): ``rule`` writes what it wrote before, ``learned`` overrides collision / speak of the danger items,
a missing weights file falls back to rule and says why."""

# ruff: noqa: E501
from __future__ import annotations

import copy
import importlib
import logging
from typing import TYPE_CHECKING, Any

import pytest

import collision as col
from engine.decision import DecisionPass
from engine.pipeline.glue import apply_decision
from tests.engine.decision.test_head import ROW, weights

if TYPE_CHECKING:
    from pathlib import Path

wf = importlib.import_module("tests.worldtracks_fixtures")  # legacy helper: not type-checked
WINDOW = ("chest0004_review7", 0)


def _run(model: str | None) -> tuple[dict[str, Any], dict[str, Any]]:
    cfg = copy.deepcopy(col.load_config())
    if model is not None:
        cfg["decision"]["model"] = model
    _m, doc, ev = wf.run_window(*WINDOW, "depth", cfg)
    return doc, ev


def test_rule_has_no_decision_keys() -> None:
    doc, _ev = _run(None)
    assert "decisionSettings" not in doc
    doc2, ev2 = _run("rule")
    assert doc2 == doc and ev2 == _run(None)[1]


def test_learned_without_weights_falls_back_and_logs(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING, logger="hackeye.decision"):
        doc, ev = _run("learned")
    assert doc["decisionSettings"]["modelActive"] == "rule" and "needs weights" in doc["decisionSettings"]["fallback"]
    assert any("needs weights" in r.message for r in caplog.records)
    base_doc, base_ev = _run(None)
    assert ev == base_ev and doc["frames"] == base_doc["frames"]


def test_bad_model_name_raises() -> None:
    with pytest.raises(ValueError, match=r"decision\.model"):
        DecisionPass({"model": "magic"})


def test_learned_overrides_collision_and_speak_of_danger_items(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # beeps everywhere, speaks nowhere
    monkeypatch.setenv("HACKEYE_DECISION_WEIGHTS", str(weights(tmp_path / "w.pt", beep=10.0, speak=-10.0)))
    base_doc, base_ev = _run(None)
    doc, ev = _run("learned")
    assert doc["decisionSettings"]["modelActive"] == "learned" and doc["decisionSettings"]["fallback"] is None
    items = [(fr["t"], it) for fr in doc["frames"] for it in fr["hazards"]]
    base_items = [(fr["t"], it) for fr in base_doc["frames"] for it in fr["hazards"]]
    assert len(items) == len(base_items)
    danger = [it for _t, it in items if it["role"] == "danger"]
    assert danger and all(it["collision"] for it in danger)
    # the role is the rules'; non-danger items never beep
    assert [it["role"] for _t, it in items] == [it["role"] for _t, it in base_items]
    assert all(not it["collision"] for _t, it in items if it["role"] != "danger")
    assert sum(it["collision"] for _t, it in items) >= sum(it["collision"] for _t, it in base_items)
    assert ev != base_ev


def test_learned_is_deterministic(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HACKEYE_DECISION_WEIGHTS", str(weights(tmp_path / "w.pt", beep=0.2, speak=0.1)))
    assert _run("learned") == _run("learned")


def test_thresholds_in_config_override_the_weights(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HACKEYE_DECISION_WEIGHTS", str(weights(tmp_path / "w.pt", beep=4.0, speak=4.0)))
    cfg = copy.deepcopy(col.load_config())
    cfg["decision"] = {"model": "learned", "thresholds": {"beep": 0.999, "speak": 0.0}}
    _m, doc, _ev = wf.run_window(*WINDOW, "depth", cfg)
    assert all(not it["collision"] for fr in doc["frames"] for it in fr["hazards"])
    assert doc["decisionSettings"]["thresholds"] == {"beep": 0.999, "speak": 0.0}


def test_apply_decision_leaves_other_roles_alone_and_counts_ages(tmp_path: Path) -> None:
    from engine.core.types import Item
    from engine.decision import runtime

    def item(role: str, tid: int) -> Item:
        return Item(
            group="moving",
            class_name="person",
            bbox=[0, 0, 1, 1],
            contact_y=0.5,
            distance_m=5.0,
            lateral_m=0.0,
            bearing=0.0,
            clock=12,
            pan=0.0,
            area_frac=0.01,
            clipped=False,
            touches=True,
            lane_hit=False,
            along_path=False,
            lane_cover=0.0,
            role=role,
            track_id=tid,
        )

    path = weights(tmp_path / "w.pt", beep=5.0, speak=-5.0)
    dec = runtime.DecisionPass({"model": "learned", "weights": str(path)})
    assert dec.on or "needs weights" in str(dec.fallback)  # the autouse fixture points the env at nothing
    dec = _on(path)
    a, b = item("danger", 1), item("context", 2)
    b.speak = True
    ego = {"speedMps": 1.0, "stationary": False}
    assert apply_decision([a, b], dec, None, ego) == 1
    assert a.collision is True and a.speak is False and b.collision is False and b.speak is True
    assert dec.seen == {1: 1, 2: 1}
    apply_decision([a, b], dec, None, ego)
    assert dec.seen == {1: 2, 2: 2}
    assert ROW


def _on(path: Path) -> Any:
    import os

    from engine.decision import runtime

    old = os.environ.pop("HACKEYE_DECISION_WEIGHTS", None)
    try:
        return runtime.DecisionPass({"model": "learned", "weights": str(path)})
    finally:
        if old is not None:
            os.environ["HACKEYE_DECISION_WEIGHTS"] = old
