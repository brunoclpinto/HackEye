"""The decision pass (v26.4.8): ``rule`` writes what it wrote before, ``learned`` overrides collision / speak of the danger items,
a missing weights file falls back to rule and says why."""

# ruff: noqa: E501
from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from engine.decision import DecisionPass
from engine.pipeline.glue import apply_decision
from tests.engine.decision.test_head import ROW, weights

if TYPE_CHECKING:
    from pathlib import Path


def test_bad_model_name_raises() -> None:
    with pytest.raises(ValueError, match=r"decision\.model"):
        DecisionPass({"model": "magic"})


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
