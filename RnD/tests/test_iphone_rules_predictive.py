"""v26.6.1: predictive speech and the GPS step on iPhone windows (the GoPro twins: ``test_collision_v26211`` / ``test_collision_v26212`` predictive blocks, ``test_sensors_v26211`` GPS step).

Predictive speech (``speech.predictive``): the phrase says where the item will be when the phrase ends (``predicted`` = ``dt`` seconds to the end of the item's
own mention, ``fwd`` metres ahead then, ``steps`` in the text, ``stepsNow`` today's count, ``textNow`` the phrase without prediction). The steps are metres over the
step length of the frame, so the **GPS step** matters: on the phone the step is the prior (0.7387 m from the user's height) times the online GPS speed scale
(``GpsSpeedScale``, causal setup: ``ego.stepLengthM`` per frame, slow moves, never an estimate of its own). ``iphone0026_crosswalk`` (0-50 s) has the scale
walking from the prior to 0.62 m; the other windows sit on a settled scale. Windows are behaviour snapshots."""

from __future__ import annotations

import re

import numpy as np
import pytest

from tests.iphone_rules import WINDOWS, run, snap, speech, stored_snapshot
from tests.replay import replay

PRIOR_STEP_M = 0.7387


@pytest.mark.parametrize("name", list(WINDOWS))
def test_the_window_is_the_stored_snapshot(name):
    _, _, ev = run(name)
    assert snap(ev) == stored_snapshot(name)


@pytest.mark.parametrize("name", list(WINDOWS))
def test_a_phrase_says_the_steps_of_the_position_where_it_ends(name):
    _, doc, ev = run(name)
    ts = np.array([f["t"] for f in doc["frames"]])
    step = np.array([f["ego"].get("stepLengthM") or np.nan for f in doc["frames"]])
    rows = [e for e in speech(ev) if "clock" in (e.get("predicted") or {})]  # item phrases (a blocked phrase carries its advance instead)
    assert len(rows) >= 4  # v26.6.11: 0024_walls has 4 predicted phrases now (was 5)
    for e in rows:
        p = e["predicted"]
        k = int(np.argmin(np.abs(ts - e["t"])))
        assert 1.2 <= p["dt"] <= 2.3 and p["phraseS"] >= p["dt"] - 1e-6
        assert abs(p["steps"] - p["fwd"] / step[k]) <= 0.6, (e["t"], p)
        assert 0 <= p["stepsNow"] - p["steps"] <= 8, (e["t"], p)
        said = re.search(r" in (\d+)(?: steps?)?$", e["text"])
        if said:  # riders and vehicles approaching are said without the distance
            assert int(said.group(1)) == p["steps"], e["text"]


@pytest.mark.parametrize("name", list(WINDOWS))
def test_the_step_length_is_the_prior_times_a_slow_gps_scale(name):
    _, doc, _ = run(name)
    fr = [f for f in doc["frames"] if not f.get("skipped")]
    step = np.array([f["ego"]["stepLengthM"] for f in fr])
    assert step.min() >= 0.55 and step.max() <= 0.80
    assert np.abs(np.diff(step)).max() <= 0.011  # the scale moves slowly: at most 0.01 m (the export rounds to 0.01) per frame
    assert all(f["ego"]["estimated"]["stepLength"] is False for f in fr)  # never an estimate of its own
    good = np.mean([bool((f["ego"].get("gps") or {}).get("good")) for f in fr])
    assert good >= 0.85


def test_the_gps_scale_walks_the_step_from_the_prior_down_to_the_walkers_real_step():
    _, doc, _ = run("iphone0026_crosswalk")
    fr = [f for f in doc["frames"] if not f.get("skipped")]
    step = np.array([f["ego"]["stepLengthM"] for f in fr])
    assert step[0] == pytest.approx(PRIOR_STEP_M, abs=0.006)
    assert step[-1] == pytest.approx(0.62, abs=0.005) and step.min() == pytest.approx(0.62, abs=0.005)
    assert len(set(step.tolist())) >= 8
    # a steadier scale on the settled windows
    for name, v in (("iphone0026_movers", 0.64), ("iphone0014_movers", 0.69)):
        s = {f["ego"]["stepLengthM"] for f in run(name)[1]["frames"] if not f.get("skipped")}
        assert s == {v}, name


def test_the_phone_run_is_causal_and_its_first_frame_is_the_warm_up():
    for name in WINDOWS:
        meta, doc, _ = run(name)
        assert doc["settings"]["egoSetup"]["mode"] == "causal"
        assert doc["settings"]["egoSetup"]["warmupFrames"] <= 1
        assert [f["t"] for f in doc["frames"] if f.get("skipped")] == [doc["frames"][0]["t"]] * doc["settings"]["egoSetup"]["warmupFrames"]


def test_with_prediction_off_the_phrases_say_today_s_steps():
    _, _, ev = run("iphone0024_walls")
    _, _, off = replay("iphone0024_walls", predictive=False)
    assert all("predicted" not in e for e in speech(off))
    now = {round(e["t"], 1): e["predicted"]["textNow"] for e in speech(ev) if "textNow" in (e.get("predicted") or {})}
    said_off = {round(e["t"], 1): e["text"] for e in speech(off)}
    common = [t for t in now if t in said_off]
    assert len(common) >= 4
    assert sum(now[t] == said_off[t] for t in common) >= len(common) - 1
