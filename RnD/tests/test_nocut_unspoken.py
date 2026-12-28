"""v26.6.0: ``speech.noCut.unspoken`` -- a noCut continuation merged into a phrase is marked unspoken (the phone speaks the phrase as emitted)."""

from __future__ import annotations

import collision as col
from engine.pipeline.stages import export_spoken
from tests.test_collision import _item, _tracks
from tests.test_collision_v26509_compose import _feature_then, _policy

CONFIG = col.load_config()


def test_config_default_is_on_and_a_missing_key_is_off():
    assert CONFIG["speech"]["noCut"]["unspoken"] is True
    p = col.SpeechPolicy(
        {
            **CONFIG,
            "speech": {
                **CONFIG["speech"],
                "noCut": {k: v for k, v in CONFIG["speech"]["noCut"].items() if k != "unspoken"},
            },
        }
    )
    assert p.unspoken_on is False


def test_feature_phrase_continuation_is_unspoken_and_text_stays_merged_in_place():
    p = _policy(nocut_on=True, unspoken_on=True)
    p.nocut_merge_s, p.nocut_stretch = 2.0, 4.0
    ev, again = _feature_then(p, 11.0)
    assert again is None
    first = ev["spokenText"]
    assert first.startswith("crosswalk at 12 in") and ", pole at 12 in" not in first
    assert ev["unspoken"].startswith("pole at 12 in") and ev["merged"] is True
    assert ev["text"] == f"{first}, {ev['unspoken']}"  # the in-place merge (the timing state reads it) is unchanged


def test_queued_danger_merge_is_unspoken_too_and_two_merges_are_joined():
    p = _policy(nocut_on=True, unspoken_on=True)
    p.speaking_until = 12.0
    pole = _item(1, "danger", 6, "pole", clock=12)
    pole.collision, pole.wx, pole.wy = False, 3.0, 4.0
    ev = p.step(11.0, [pole], _tracks(1))
    assert ev is not None and ev["text"] == "pole at 12 in 6"
    for k, cls in ((2, "curb"), (3, "bench")):
        it = _item(k, "feature", 5, cls, group="feature", clock=12)
        it.role = "feature"
        assert p.step(11.5 + k / 100, [it], _tracks(k)) is None
    assert ev["spokenText"] == "pole at 12 in 6"
    assert ev["unspoken"] == ev["text"][len("pole at 12 in 6, ") :] and ", " in ev["unspoken"]


def test_off_changes_nothing():
    p = _policy(nocut_on=True, unspoken_on=False)
    p.nocut_merge_s, p.nocut_stretch = 2.0, 4.0
    ev, _ = _feature_then(p, 11.0)
    assert "spokenText" not in ev and "unspoken" not in ev


def test_export_writes_the_spoken_text():
    evs = [{"text": "a, b", "spokenText": "a", "unspoken": "b", "merged": True}, {"text": "c"}]
    export_spoken(evs)
    assert evs == [{"text": "a", "unspoken": "b", "merged": True}, {"text": "c"}]
