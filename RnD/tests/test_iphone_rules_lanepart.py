"""v26.6.1: lane parts on iPhone windows (the GoPro twin: ``test_collision_v26116_lanepart`` review-8 block, 10.9 s "building at 12").

A lane part is the extra ``lanePart`` item of a building / wall whose face juts out across the lane (``roles.laneBase*``, ``engine.detection.items.lane_part_item``).
**No iPhone walk analysed so far has one**: not the full Lab runs of 0014 / 0024 / 0026 (c1 of v26.6.0: 0 of 121,678 hazard items), not 0019 (analysed
for this plan: 0 of 833 frames), not the 16 windows of the reviewed ``iphone0014_review1-5``. The rule stays covered by its synthetic tests (``test_collision_v26116_lanepart``
units); the real-footage window **waits for a walk that has one** (docs/plans/v26.6.1.md). Until then these tests pin that the rule is ON for the phone
config and that the current windows really contain none, so that the first iPhone lane part shows up as a snapshot change in the other modules."""

from __future__ import annotations

import pytest

import collision as col
from tests.iphone_rules import WINDOWS, run


def test_the_lane_part_rule_is_on_for_the_phone_config():
    roles = col.load_config()["roles"]
    assert roles["laneBaseClasses"] == ["building"]
    assert roles["laneBaseMinColumns"] == 2 and roles["laneBaseHoldSeconds"] == 3.0


@pytest.mark.parametrize("name", list(WINDOWS))
def test_no_lane_part_in_the_current_iphone_windows(name):
    _, doc, _ = run(name)
    assert not [(f["t"], h["className"]) for f in doc["frames"] for h in f["hazards"] if h.get("lanePart")]
