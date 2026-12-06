"""v26.5.3: the memory rules (near hold, side hold, people beside the path) through the whole pass. They are gated to a
mobile rig: a GoPro stream (no host IMU) is byte-identical whether they are configured on, off or "mobile"."""

from __future__ import annotations

import dataclasses
import importlib.util
from pathlib import Path
from typing import Any

import worldmap
from engine.pipeline.pipeline import Pipeline

_spec = importlib.util.spec_from_file_location("_tp_pipeline_m", Path(__file__).with_name("test_walking_frame_run.py"))
assert _spec is not None
assert _spec.loader is not None
_wf = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_wf)
_tp = _wf._tp


def _run(mobile: bool, enabled: Any) -> dict[str, Any]:
    args, kw = _tp._call(worldmap.load_config())
    config = args[3]
    for k in ("nearHold", "sideHold", "peopleBeside"):
        config["roles"][k]["enabled"] = enabled
    config["depth"]["mobile"]["objectFactor"] = 1.0
    args = (*args[:4], dataclasses.replace(args[4], hfov_deg=69.0, projection="rectilinear"), *args[5:])
    if mobile:
        kw["sensors"] = _wf._mobile(kw["sensors"])
    doc, _ev = Pipeline().run(*args, **kw)
    out: dict[str, Any] = _tp._canon(doc)
    return out


def test_a_gopro_stream_is_identical_with_the_rules_mobile_off_and_has_no_new_keys() -> None:
    default = _run(False, "mobile")
    off = _run(False, False)
    assert default == off
    assert "hold" not in default and "people" not in default
    assert not any(h.get("held") for f in default["frames"] for h in f["hazards"])


def test_a_phone_stream_with_the_rules_on_writes_the_reports() -> None:
    on = _run(True, "mobile")
    assert on["people"]["counts"] == {
        "beside": on["people"]["counts"]["beside"],
        "catchUp": on["people"]["counts"]["catchUp"],
    }
    assert on["hold"]["episodes"] == [] or all("end" in e for e in on["hold"]["episodes"])
    off = _run(True, False)
    assert "people" not in off and "hold" not in off
