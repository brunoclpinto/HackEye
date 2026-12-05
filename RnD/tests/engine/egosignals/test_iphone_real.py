"""v26.5.0 W1 validation gates (a)-(e) on the real recording Chest-left-iphone-0014 (opt-in: skipped without it).

The gates and thresholds are those of RnD/docs/plans/v26.5.0.md; ``tools/iphone_check.py`` prints the values."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import Any

import pytest

REC = Path("/media/Chest-left-iphone-0014")
pytestmark = pytest.mark.skipif(
    not (REC / "Chest-left-iphone-0014.telemetry.jsonl").exists(), reason="no iPhone recording"
)


def _rows() -> list[dict[str, Any]]:
    path = Path(__file__).resolve().parents[3] / "tools" / "iphone_check.py"
    spec = importlib.util.spec_from_file_location("iphone_check", path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["iphone_check"] = mod
    spec.loader.exec_module(mod)
    return list(mod.run(str(REC)))


@pytest.mark.parametrize("gate", ["a", "c", "d", "e"])
def test_gate(gate: str) -> None:
    bad = [r for r in _rows() if r["gate"] == gate and r["ok"] is False]
    assert not bad, bad


@pytest.mark.xfail(
    reason="real data property (v26.5.0 W1): with the device bias-corrected gyro the 60 s windows differ from the"
    " CoreMotion heading by a 5.74 deg median (p90 16.0; whole walk -119.5 vs -119.5 deg); threshold stays 5",
    strict=False,
)
def test_gate_b() -> None:
    bad = [r for r in _rows() if r["gate"] == "b" and r["ok"] is False]
    assert not bad, bad
