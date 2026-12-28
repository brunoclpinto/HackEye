import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


import pytest  # noqa: E402

# v26.2.10 changed what the map keeps (facts only, confrontation, pose alignment) and how people are cut into items. The tests that pin
# the reviewed outputs of earlier versions run on the v26.2.9 map settings (``decay: time`` ... the v26.2.9 map settings are ``_V2629_MAP`` below);
# the v26.2.10 behaviour has its own tests (test_worldmap_v26210, test_collision_v26210) and the golden of test_orientation.
_V2629_MAP = {"decay": "time", "conflictFactor": 1.0, "voteCap": 0.0, "poseAlign": False, "gapCloseM": 0.5, "faceThicknessM": 0.3}
_CURRENT = ("test_worldmap_v26210", "test_collision_v26210", "test_orientation", "test_collision_v26212",
            "test_collision_v26213", "test_collision_v26214", "test_collision_v26508", "test_collision_v26509_compose", "test_collision_v26509_movers", "test_collision_v26511_movers", "test_causal_runner", "test_nocut_unspoken", "test_collision_v2660")


@pytest.fixture(autouse=True, scope="module")
def _v2629_map_settings(request):
    if request.module.__name__.rsplit(".", 1)[-1] in _CURRENT:
        yield
        return
    import collision
    import worldmap
    mp = pytest.MonkeyPatch()
    real = worldmap.load_config
    mp.setattr(worldmap, "load_config", lambda path=None: {**real(path), **_V2629_MAP})
    real_c = collision.load_config

    def _cfg(path=None):
        c = real_c(path) if path is not None else real_c()
        c["personSplit"]["enabled"] = False
        return c
    mp.setattr(collision, "load_config", _cfg)
    yield
    mp.undo()


# v26.2.11: ``speech.predictive.enabled`` is on by default (the phrase says where the item will be when it ends). Every test that pins the
# phrases of an earlier version runs with it off: ``collision.load_config`` returns it off for any caller except the modules below (the
# caller is looked at, because several test modules read the config at import time, before any fixture runs).
_PREDICTIVE_OK = ("replay", "test_orientation", "test_collision_v26210", "test_collision_v26211", "test_worldtracks_v26211", "test_lab_v26211_ui",
                  "test_collision_v26212", "test_collision_v26213",
                  "test_collision_v26214", "test_collision_v26509_compose", "test_collision_v26509_movers", "test_collision_v26511_movers", "test_causal_runner", "test_nocut_unspoken", "test_collision_v2660")


# v26.2.12: c2 is the default (map source, IMU heading / cadence, fused horizon) and the new speech / beep rules are on. Every module that pins the
# phrases of an earlier version runs with the v26.2.11 settings (``V26211_SETTINGS``, same dotted keys the Lab's overrides use) for the same
# reason as above; the modules below test the v26.2.12 defaults.
_V26212_OK = ("replay", "test_collision_v26212", "test_lab_reviews_v26212", "test_sensors_v26212",
              "test_collision_v26213", "test_collision_v26214", "test_collision_v26509_compose", "test_collision_v26509_movers", "test_collision_v26511_movers", "test_causal_runner", "test_nocut_unspoken", "test_collision_v2660")
V26211_SETTINGS = {("source", "mode"): "image", ("ego", "headingSource"): "auto",
                   ("speech", "minVoiceSteps"): 0, ("speech", "thinStableS"): 0, ("speech", "colocatedM"): 0, ("speech", "zoneOnly", "enabled"): False,
                   ("speech", "reannounce", "enabled"): False, ("speech", "predictive", "maxAdvanceM"): 0, ("speech", "predictive", "clockHoldQuarters"): 0,
                   ("speech", "predictive", "measuredFloor"): 0, ("distance", "jump", "enabled"): False, ("tree", "enabled"): False,
                   ("beeps", "follow", "enabled"): False, ("blocked", "enabled"): False, ("ego", "stepLength", "source"): "prior"}


# v26.2.13: the walls-followed ratio rule, the known-wall memory, "moved away" and the soft beeps for a person passing close are on by default.
# The modules that pin the v26.2.12 output run with them off (``replay.replay`` has no caller of its own: the module running is looked at).
_V26213_OK = ("test_collision_v26213", "test_lab_reviews_v26213", "test_collision_v26214", "test_collision_v26509_compose", "test_collision_v26509_movers", "test_collision_v26511_movers", "test_causal_runner", "test_nocut_unspoken", "test_collision_v2660")
V26212_SETTINGS = {("beeps", "follow", "windowS"): 0, ("speech", "knownWall", "enabled"): False, ("speech", "away", "enabled"): False,
                   ("beeps", "passing", "enabled"): False}


# v26.2.14: the movers' own motion (near-collision course, side, cutting in front, moving away, parked vehicles), the width rule of the "blocked" obstacle kind
# and the whole component of every hazards item are on by default. The modules that pin the v26.2.13 output run with them off.
_V26214_OK = ("test_collision_v26214", "test_collision_v26509_compose", "test_collision_v26509_movers", "test_collision_v26511_movers", "test_causal_runner", "test_nocut_unspoken", "test_collision_v2660")
V26213_SETTINGS = {("motion", "enabled"): False, ("blocked", "obstacle", "minWidthM"): 0.0, ("output", "fullAllItems"): False}
# v26.5.8 follow-up (no bump): ``geometry.dangerConeFromM`` widens the danger lane past 4 m. The modules below run with the new default
# (their goldens were regenerated, see plans/v26.5.8-followup-danger-cone-results.md); every other module pins the fixed lane (null).
_CONE_OK = ("test_danger_cone", "test_orientation", "test_collision_v26508", "test_collision_v26509_compose", "test_collision_v26509_movers", "test_collision_v26511_movers", "test_causal_runner", "test_nocut_unspoken", "test_collision_v2660")
# v26.5.9 (W3): the speech composition rules (a danger phrase waits for the phrase being spoken, a wall already said, the soft side beep, the blockage
# phrase taking its blocker's place, the widest-run free direction) and the crosswalk's fixed lane are on by default; every other module pins them off.
_V26509_COMPOSE_OK = ("test_collision_v26509_compose", "test_collision_v26511_movers", "test_causal_runner", "test_nocut_unspoken", "test_collision_v2660")
V26508_COMPOSE = {("speech", "noCut", "enabled"): "off", ("speech", "sameWall", "enabled"): "off", ("speech", "sideBeep", "enabled"): "off",
                  ("speech", "blockedTake", "enabled"): "off", ("blocked", "mobile", "freeChoice"): "min", ("geometry", "featuresFixedLane"): False}
# v26.6.0: the series are built causally (``ego.setup`` "causal", the phone's workflow) and a merged noCut continuation is marked unspoken
# (``speech.noCut.unspoken``). Every older module pins the whole-run setup and the plain merge; the modules below test the v26.6.0 defaults.
_V2660_OK = ("test_collision_v2660", "test_causal_runner", "test_nocut_unspoken")
V2660_SETTINGS = {("ego", "setup"): "whole", ("speech", "noCut", "unspoken"): False}
# v26.6.1: the iPhone rule windows (``tests/iphone_rules.py``) test the CURRENT defaults (causal setup, every rule on): every conftest pin above is
# off for them, whichever of those lists is looked at.
_IPHONE_RULES = tuple(f"test_iphone_rules_{a}" for a in ("crosswalk", "sectors", "lanepart", "movers", "walls", "predictive", "zonebeeps", "review"))
_CURRENT += _IPHONE_RULES
_PREDICTIVE_OK += _IPHONE_RULES
_V26212_OK += _IPHONE_RULES
_V26213_OK += _IPHONE_RULES
_V26214_OK += _IPHONE_RULES
_CONE_OK += _IPHONE_RULES
_V26509_COMPOSE_OK += _IPHONE_RULES
_V2660_OK += _IPHONE_RULES

# v26.6.4: every run is a phone's: the former ``"mobile"`` rules are on (``true``) for every module. The modules that pin the output of an
# older version run with the phone rules switched OFF by config (the same rules, the switches are still tunables: ``false``), the phone's
# image horizon (``horizon.mobileSource`` "image"), no tilted ground geometry, no walking frame, no cell conversion, no phone depth tuning:
# what a recording without the phone's marker used to get. The modules below test the phone defaults.
_V2664_OK = ("test_collision_v26507", "test_collision_v26508", "test_collision_v26509_compose", "test_collision_v26509_movers",
             "test_collision_v26509_far", "test_collision_v26511_movers", "test_causal_runner", "test_nocut_unspoken", "test_collision_v2660",
             "test_device_parity", "test_worldmap_traffic", "test_depth_hkm", "test_equivalence_quick", "test_equivalence_full", "test_lens_v2651", "test_collision_v2663")
_V2664_OK += _IPHONE_RULES
# the engine pipeline tests run on the iPhone fixture windows (the phone defaults): their expectations are the phone's
_V2664_OK += ("_tp_pipeline", "_tp_pipeline_l", "_tp_pipeline_m", "_tp_pipeline_w", "_tw_imu_drop")  # (test_pipeline loaded by path under these names)
_V2664_OK += tuple(p.stem for p in (Path(__file__).resolve().parent / "engine" / "pipeline").glob("test_*.py"))
V2664_PINS = {("cells", "mode"): False, ("tracking", "relink", "enabled"): False,
              ("roles", "nearHold", "enabled"): False, ("roles", "sideHold", "enabled"): False,
              ("roles", "peopleBeside", "enabled"): False, ("roles", "thinPole", "enabled"): False,
              ("motion", "trust", "enabled"): False, ("motion", "robust", "enabled"): False,
              ("speech", "blockedDup", "enabled"): False, ("speech", "thinDefer"): False, ("speech", "noCut", "enabled"): False,
              ("speech", "sameWall", "enabled"): False, ("speech", "sideBeep", "enabled"): False,
              ("speech", "blockedTake", "enabled"): False, ("speech", "silent", "enabled"): False, ("speech", "away", "warnedGate"): False,
              ("horizon", "mobileSource"): "image", ("horizon", "mobileTilt"): False, ("ego", "mobileRollCorrect"): False,
              ("ego", "walkingFrame"): "camera", ("distance", "groundCheck", "enabled"): False, ("distance", "planeTrack", "enabled"): False,
              ("depth", "mobile", "objectFactor"): 1.0, ("depth", "mobile", "objectFactorNoLidar"): 1.0,
              ("blocked", "mobile"): {}, ("ego", "imu", "mobilePitchSource"): "accl", ("ego", "imu", "mobileTimeOffsetS"): 0.0}

# v26.6.6: the GPS speed comes from the position chords (``ego.gps.speedFrom`` "position"). The modules that pin output of an older version run
# with the receiver's Doppler speed ("doppler"); the modules below test the new default.
_V2666_OK = ("test_collision_v2666",)
V2666_PINS = {("ego", "gps", "speedFrom"): "doppler"}

# v26.6.7: ``ego.poseSource`` "auto" (the phone's ARKit pose when the recording has one). The modules that pin output of an older version run
# with the gyro / cadence pose ("legacy"); the modules below test the new default.
_V2667_OK = ("test_collision_v2667",)
V2667_PINS = {("ego", "poseSource"): "legacy"}

# v26.6.11: the rules count seconds, not frames (``*S`` keys, the per-frame EMAs scaled by the frame interval, motion windows that need the
# same span at any rate). The modules that pin output of an older version run with the frame-count behaviour as far as a key can say it:
# a confirmation of 1e-6 s is "the second frame" (the first frame has 0 s), ``perception.refFrameS`` 0 turns the EMA scaling off, the
# point floors and spans of the motion fits are the old ones. The modules below (and the iPhone rule windows, whose snapshots were re-captured
# with the new defaults) test the new behaviour.
_V26611_OK = ("test_collision_v26611", *_IPHONE_RULES)
V26611_PINS = {
    ("roles", "confirmS"): 1e-6, ("blocked", "confirmS"): 1e-6, ("blocked", "obstacle", "minWidthS"): 1e-6,
    ("motion", "cut", "confirmS"): 1e-6, ("roles", "nearHold", "goneS"): 1e-6, ("source", "imageNetS"): 1e-6,
    ("tones", "streakS"): 1e-6, ("tones", "kindHoldS"): 0.0, ("perception", "refFrameS"): 0.0,
    ("motion", "minPoints"): 4, ("motion", "minSpanS"): 0.6, ("motion", "trust", "minPoints"): 4,
    ("motion", "robust", "minPoints"): 5, ("motion", "robust", "fitSpanS"): 0.0, ("motion", "robust", "confirmS"): 0.3,
    ("tracking", "peopleMotionMinSeconds"): 0.45, ("coast", "minSpanSeconds"): 0.5,
    ("distance", "initialAnchorS"): 0.5, ("distance", "initialAnchorMinS"): 0.2,  # 6 / 3 valid frames at the tests' 10 fps
}


@pytest.fixture(autouse=True, scope="module")
def _v2664_traffic_off(request):
    """The phone's traffic layer (``worldmap.traffic.mode`` "on") is pinned off for the modules that pin older output."""
    if request.module.__name__.rsplit(".", 1)[-1] in _V2664_OK:
        yield
        return
    import worldmap

    mp = pytest.MonkeyPatch()
    real = worldmap.load_config

    def _wm(path=None):
        c = real(path)
        c["traffic"] = {**c["traffic"], "mode": "off"}
        return c

    mp.setattr(worldmap, "load_config", _wm)
    yield
    mp.undo()


_STATE = {"module": ""}


@pytest.fixture(autouse=True, scope="module")
def _module_name(request):
    _STATE["module"] = request.module.__name__.rsplit(".", 1)[-1]
    yield
    _STATE["module"] = ""


def legacy_settings(c: dict) -> dict:
    for path, v in V26211_SETTINGS.items():
        d = c
        for k in path[:-1]:
            d = d[k]
        d[path[-1]] = v
    return c


def pytest_configure(config):
    import collision
    real = collision.load_config

    def _cfg(path=None):
        c = real(path) if path is not None else real()
        caller = sys._getframe(1).f_globals.get("__name__", "").rsplit(".", 1)[-1]
        if caller not in _PREDICTIVE_OK:
            c["speech"]["predictive"]["enabled"] = False
        if caller not in _V26212_OK:
            legacy_settings(c)
        module = _STATE["module"] if caller in ("replay", "collision_score") else caller
        if module not in _V26213_OK:
            for path, v in V26212_SETTINGS.items():
                d = c
                for k in path[:-1]:
                    d = d[k]
                d[path[-1]] = v
        if module not in _CONE_OK:
            c["geometry"]["dangerConeFromM"] = None
        if module not in _V26509_COMPOSE_OK:
            for path, v in V26508_COMPOSE.items():
                d = c
                for k in path[:-1]:
                    d = d[k]
                d[path[-1]] = v
        if module not in _V2660_OK:
            for path, v in V2660_SETTINGS.items():
                d = c
                for k in path[:-1]:
                    d = d[k]
                d[path[-1]] = v
        # (the v26.2.9 wrapper above hides the caller behind "conftest": the module running is looked at, as for ``replay``)
        if (_STATE["module"] if caller in ("conftest", "replay", "collision_score") else caller) not in _V2664_OK:
            for path, v in V2664_PINS.items():
                d = c
                for k in path[:-1]:
                    d = d[k]
                d[path[-1]] = v
        if (_STATE["module"] if caller in ("conftest", "replay", "collision_score") else caller) not in _V2666_OK:
            for path, v in V2666_PINS.items():
                d = c
                for k in path[:-1]:
                    d = d[k]
                d[path[-1]] = v
        if (_STATE["module"] if caller in ("conftest", "replay", "collision_score") else caller) not in _V2667_OK:
            for path, v in V2667_PINS.items():
                d = c
                for k in path[:-1]:
                    d = d[k]
                d[path[-1]] = v
        if (_STATE["module"] if caller in ("conftest", "replay", "collision_score") else caller) not in _V26611_OK:
            for path, v in V26611_PINS.items():
                d = c
                for k in path[:-1]:
                    d = d.get(k) if isinstance(d, dict) else None
                    if d is None:
                        break
                if isinstance(d, dict) and (path[-1] in d or path[:1] != ("perception",)):
                    d[path[-1]] = v
        if module not in _V26214_OK:
            for path, v in V26213_SETTINGS.items():
                d = c
                for k in path[:-1]:
                    d = d[k]
                d[path[-1]] = v
        return c
    collision.load_config = _cfg


# v26.4.5: the bird's-eye refiner layer is built by the job phase when its weights exist; the tests never see the real weights
# (the phase is a no-op without them). The refiner's own tests set the variable to a tiny model. A private MonkeyPatch (not the
# `monkeypatch` fixture) so the fixture order of the tests that use that fixture themselves does not change.
@pytest.fixture(autouse=True)
def _no_birdseye_weights(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv("HACKEYE_BIRDSEYE_WEIGHTS", str(tmp_path_factory.getbasetemp() / "no-birdseye-weights.pt"))
    yield
    mp.undo()


# v26.4.6: ``worldTracks.model: learned`` reads the weights of ``HACKEYE_TRACKS_WEIGHTS`` (default /hackeye-models/Tracks-HackEye26.4.6.pt); the
# tests never see the real weights (the head falls back to the rule filter without them). The learned head's own tests set the variable.
@pytest.fixture(autouse=True)
def _no_tracks_weights(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv("HACKEYE_TRACKS_WEIGHTS", str(tmp_path_factory.getbasetemp() / "no-tracks-weights.pt"))
    yield
    mp.undo()


# v26.4.8: ``decision.model: learned`` reads the weights of ``HACKEYE_DECISION_WEIGHTS`` (default /hackeye-models/Decision-HackEye26.4.8.pt); the
# tests never see the real weights (the pass falls back to the rule decision without them). The head's own tests set the variable.
@pytest.fixture(autouse=True)
def _no_decision_weights(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv("HACKEYE_DECISION_WEIGHTS", str(tmp_path_factory.getbasetemp() / "no-decision-weights.pt"))
    yield
    mp.undo()


# v26.6.4: a run needs the phone's IMU (the flow-only pass is gone). The synthetic scenes give no sensors, so every pipeline entry point
# (``run_collision``, ``Pipeline.run`` / ``_run_whole``, ``CausalRunner.run``, ``setup``) is wrapped: with ``sensors=None`` the scene is run with
# the synthetic phone IMU of ``tests/phone_imu.scene_sensors`` (walking in place at the scene's cadence, pitched to its horizon). A test that
# wants the refusal passes ``sensors={}``.
@pytest.fixture(autouse=True, scope="session")
def _synthetic_phone_imu():
    import inspect
    from typing import Any

    import collision
    from engine.pipeline import live as live_mod
    from engine.pipeline import pipeline as pipeline_mod
    from engine.pipeline import run as run_mod
    from tests.phone_imu import scene_sensors

    mp = pytest.MonkeyPatch()

    cache: dict[int, Any] = {}

    def wrap(fn):
        if id(fn) in cache:  # one wrapper per original: ``collision.run_collision is run_mod.run_collision`` stays true
            return cache[id(fn)]
        sig = inspect.signature(fn)

        def inner(*args, **kw):
            b = sig.bind(*args, **kw)
            b.apply_defaults()
            a = b.arguments
            if "sensors" in a and a["sensors"] is None and a.get("grids") is not None and a.get("settings") is not None:
                a["sensors"] = scene_sensors(a["grids"], a["times"], a["settings"], a.get("motion"))
            return fn(*b.args, **b.kwargs)

        inner.__wrapped__ = fn
        cache[id(fn)] = inner
        return inner

    for mod, name in ((run_mod, "run_collision"), (run_mod, "setup"), (pipeline_mod, "setup"), (live_mod, "setup"), (collision, "run_collision")):
        mp.setattr(mod, name, wrap(getattr(mod, name)))
    mp.setattr(pipeline_mod.Pipeline, "run", wrap(pipeline_mod.Pipeline.run))
    mp.setattr(pipeline_mod.Pipeline, "_run_whole", wrap(pipeline_mod.Pipeline._run_whole))
    mp.setattr(live_mod.CausalRunner, "run", wrap(live_mod.CausalRunner.run))
    yield
    mp.undo()


# v26.6.4: the Lab refuses a recording without an IMU (``recordings.has_imu``: a gyroscope and an accelerometer in the cached sensors). The
# Lab tests run on stub recordings (no telemetry, no sensors cache): ``has_imu`` answers True for them, unless a test is marked
# ``real_imu`` (the tests of the refusal itself, tests/lab/test_has_imu.py).
@pytest.fixture(autouse=True)
def _stub_recordings_have_an_imu(request):
    if request.node.get_closest_marker("real_imu") is not None:
        yield
        return
    try:
        from lab.store import recordings
    except ImportError:  # a tools-only run without the Lab on the path
        yield
        return
    mp = pytest.MonkeyPatch()
    mp.setattr(recordings, "has_imu", lambda rec_id: True)
    yield
    mp.undo()
