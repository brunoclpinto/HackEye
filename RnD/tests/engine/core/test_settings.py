"""Characterisation tests for engine.core.settings (literals produced by the legacy collision functions)."""

from __future__ import annotations

import dataclasses
import json
from typing import Any

import pytest

from common_paths import find_common_dir
from tests.phone_lens import PHONE_HFOV_DEG

_BASE: dict[str, Any] = {
    "mount": "chest",
    "hfov_deg": 65.0,
    "camera_height_m": 1.3,
    "step_length_m": None,
    "horizon_default": 0.45,
    "distance_source": "ground",
    "depth_level_prior": None,
    "user_height_m": None,
    "camera_location": None,
    "camera_side": None,
    "lateral_offset_m": 0.0,
    "object_distance": "depth",
    "use_horizon": True,
    "step_length_user": False,
    "lens": None,
    "camera_height_mobile_m": None,
    "step_ratio": None,
}

_BODY: dict[str, Any] = {"step_ratio": 0.415}  # body mode (v26.5.14: no sex, no step size)

_FIELDS = [
    "mount",
    "hfov_deg",
    "camera_height_m",
    "step_length_m",
    "horizon_default",
    "distance_source",
    "depth_level_prior",
    "user_height_m",
    "camera_location",
    "camera_side",
    "lateral_offset_m",
    "object_distance",
    "use_horizon",
    "step_length_user",
    "lens",
    "camera_height_mobile_m",
    "step_ratio",
]


def _real_config() -> dict[str, Any]:
    with open(find_common_dir() / "config" / "collision.json") as f:
        cfg: dict[str, Any] = json.load(f)
    return cfg


def _check(actual: Any, **over: Any) -> None:
    exp = {**_BASE, **over}
    got = dataclasses.asdict(actual)
    assert list(got) == list(exp)
    for k, v in exp.items():
        if isinstance(v, float):
            assert got[k] == pytest.approx(v, rel=1e-12, abs=1e-12), k
        else:
            assert got[k] == v, k


def test_identity_of_moved_names() -> None:
    import collision
    from engine.core import settings

    assert collision.CollisionSettings is settings.CollisionSettings
    assert collision.resolve_settings is settings.resolve_settings
    assert collision.DISTANCE_SOURCES is settings.DISTANCE_SOURCES
    assert collision.OBJECT_DISTANCES is settings.OBJECT_DISTANCES
    assert collision.SIDE_SIGN is settings.SIDE_SIGN
    assert collision.WARMUP_S is settings.WARMUP_S
    assert collision.HORIZON_HOLD_S is settings.HORIZON_HOLD_S
    assert collision.MIN_TRACK_AGE_S is settings.MIN_TRACK_AGE_S


def test_constants() -> None:
    from engine.core import settings

    assert settings.DISTANCE_SOURCES == ("ground", "depth")
    assert settings.OBJECT_DISTANCES == ("depth", "ground-contact", "ground+depth")
    assert settings.SIDE_SIGN == {"left": -1.0, "center": 0.0, "right": 1.0}
    assert list(settings.SIDE_SIGN) == ["left", "center", "right"]
    assert settings.WARMUP_S == 1.5
    assert settings.HORIZON_HOLD_S == 3.0
    assert settings.MIN_TRACK_AGE_S == 0.5


def test_collision_settings_field_order() -> None:
    from engine.core.settings import CollisionSettings

    assert [f.name for f in dataclasses.fields(CollisionSettings)] == _FIELDS


def test_collision_settings_positional_and_defaults() -> None:
    from engine.core.settings import CollisionSettings

    s = CollisionSettings("chest", 65.0, 1.3, None, 0.45)
    assert dataclasses.asdict(s) == {**_BASE}


@pytest.mark.parametrize("mount", [None, "left", "center", "right"])
@pytest.mark.parametrize("hfov", [100.0, 140.0])
def test_resolve_settings_grid_unknown_and_default_mounts(mount: str | None, hfov: float) -> None:
    from engine.core.settings import resolve_settings

    # v26.6.2: the mount argument is ignored (the mount presets are gone): every value gives the default camera "chest".
    _check(resolve_settings(_real_config(), mount=mount, hfov_deg=hfov), hfov_deg=hfov)


def test_resolve_settings_depth_source() -> None:
    from engine.core.settings import resolve_settings

    _check(
        resolve_settings(_real_config(), distance_source="depth", hfov_deg=140.0),
        hfov_deg=140.0,
        distance_source="depth",
    )


def test_resolve_settings_body_mode_default_height() -> None:
    from engine.core.settings import resolve_settings

    _check(
        resolve_settings(_real_config(), user_height_m=1.7, hfov_deg=PHONE_HFOV_DEG),
        camera_height_m=1.224,
        step_length_m=0.7054999999999999,
        user_height_m=1.7,
        camera_location="chest",
        camera_side="center",
        **_BODY,
        camera_height_mobile_m=0.79 * 1.7,
    )


def test_resolve_settings_body_mode_all_overrides() -> None:
    from engine.core.settings import resolve_settings

    s = resolve_settings(
        _real_config(),
        camera_location="eye",
        user_height_m=1.9,
        camera_side="left",
        step_length_m=0.5,
        camera_height_m=1.2,
        use_horizon=False,
        object_distance="ground-contact",
        hfov_deg=PHONE_HFOV_DEG,
    )
    _check(
        s,
        camera_height_m=1.2,
        step_length_m=0.5,
        horizon_default=0.5,
        user_height_m=1.9,
        camera_location="eye",
        camera_side="left",
        lateral_offset_m=-0.07,
        **_BODY,
        object_distance="ground-contact",
        use_horizon=False,
        step_length_user=True,
    )


def test_resolve_settings_body_waist_right() -> None:
    from engine.core.settings import resolve_settings

    _check(
        resolve_settings(
            _real_config(), camera_location="waist", user_height_m=1.6, camera_side="right", hfov_deg=PHONE_HFOV_DEG
        ),
        camera_height_m=0.9279999999999999,
        step_length_m=0.664,
        user_height_m=1.6,
        camera_location="waist",
        camera_side="right",
        **_BODY,
        lateral_offset_m=0.15,
    )


def test_resolve_settings_body_head_default_height() -> None:
    from engine.core.settings import resolve_settings

    _check(
        resolve_settings(_real_config(), camera_location="head", camera_side="center", hfov_deg=PHONE_HFOV_DEG),
        camera_height_m=1.83,
        step_length_m=0.7387,
        horizon_default=0.48,
        user_height_m=1.78,
        camera_location="head",
        camera_side="center",
        **_BODY,
    )


def test_resolve_settings_unknown_mount_edge() -> None:
    from engine.core.settings import resolve_settings

    _check(resolve_settings(_real_config(), mount="nope", hfov_deg=PHONE_HFOV_DEG))


def test_resolve_settings_unknown_distance_source_edge() -> None:
    from engine.core.settings import resolve_settings

    _check(resolve_settings(_real_config(), distance_source="x", hfov_deg=PHONE_HFOV_DEG))


def test_resolve_settings_unknown_object_distance_edge() -> None:
    from engine.core.settings import resolve_settings

    _check(resolve_settings(_real_config(), object_distance="x", hfov_deg=PHONE_HFOV_DEG))


def test_resolve_settings_unknown_location_and_side_edge() -> None:
    from engine.core.settings import resolve_settings

    _check(
        resolve_settings(_real_config(), camera_location="zzz", camera_side="zzz", hfov_deg=PHONE_HFOV_DEG),
        camera_height_m=1.2816,
        step_length_m=0.7387,
        user_height_m=1.78,
        camera_location="chest",
        camera_side="center",
        **_BODY,
        camera_height_mobile_m=0.79 * 1.78,
    )


def test_resolve_settings_missing_body_section_ignores_body_args() -> None:
    from engine.core.settings import resolve_settings

    cfg = {k: v for k, v in _real_config().items() if k not in ("body", "distance")}
    _check(resolve_settings(cfg, user_height_m=1.7, camera_location="eye", hfov_deg=PHONE_HFOV_DEG))


def test_resolve_settings_missing_default_camera_raises() -> None:
    from engine.core.settings import resolve_settings

    cfg = {k: v for k, v in _real_config().items() if k != "defaultCamera"}
    with pytest.raises(KeyError, match="defaultCamera"):
        resolve_settings(cfg, hfov_deg=PHONE_HFOV_DEG)


_MINI: dict[str, Any] = {
    "defaultCamera": {"mount": "m", "horizon": 0.3, "cameraHeightM": 2.0, "depthLevelPrior": 2.5},
}


def test_resolve_settings_minimal_config_with_depth_prior() -> None:
    from engine.core.settings import resolve_settings

    _check(
        resolve_settings(_MINI, hfov_deg=90.0),
        mount="m",
        hfov_deg=90.0,
        camera_height_m=2.0,
        horizon_default=0.3,
        depth_level_prior=2.5,
    )


def test_resolve_settings_minimal_config_explicit_values() -> None:
    from engine.core.settings import resolve_settings

    _check(
        resolve_settings(_MINI, camera_height_m=1.0, step_length_m=0.6, use_horizon=False, hfov_deg=90.0),
        mount="m",
        hfov_deg=90.0,
        camera_height_m=1.0,
        step_length_m=0.6,
        horizon_default=0.3,
        depth_level_prior=2.5,
        use_horizon=False,
        step_length_user=True,
    )


def test_resolve_settings_minimal_config_body_args_ignored_without_body() -> None:
    from engine.core.settings import resolve_settings

    _check(
        resolve_settings(_MINI, user_height_m=1.7, camera_location="eye", hfov_deg=90.0),
        mount="m",
        hfov_deg=90.0,
        camera_height_m=2.0,
        horizon_default=0.3,
        depth_level_prior=2.5,
    )


def test_phone_height_prior_only_without_lidar() -> None:
    """v26.5.5: heightRatioMobile x height is a prior; LiDAR runs and typed heights keep the legacy height."""
    from engine.core.settings import phone_height_prior, resolve_settings

    cfg = _real_config()
    chest = {"heightRatioMobile": cfg["body"]["cameraLocations"]["chest"]["heightRatioMobile"]}
    s = resolve_settings(cfg, camera_location="chest", user_height_m=1.78, hfov_deg=PHONE_HFOV_DEG)
    assert s.camera_height_m == pytest.approx(0.72 * 1.78)
    assert s.camera_height_mobile_m == pytest.approx(chest["heightRatioMobile"] * 1.78)
    assert phone_height_prior(s, True) is s  # LiDAR run: measures its own height
    m = phone_height_prior(s, False)
    assert m.camera_height_m == pytest.approx(chest["heightRatioMobile"] * 1.78)
    typed = resolve_settings(
        cfg, camera_location="chest", user_height_m=1.78, camera_height_m=1.2, hfov_deg=PHONE_HFOV_DEG
    )
    assert typed.camera_height_mobile_m is None and phone_height_prior(typed, False) is typed
    legacy = resolve_settings(cfg, hfov_deg=PHONE_HFOV_DEG)  # no body mode
    assert legacy.camera_height_mobile_m is None and phone_height_prior(legacy, False) is legacy
    # v26.5.16 A3: the no-LiDAR scale / offset (1 / 0 = untouched; never for a LiDAR run)
    assert phone_height_prior(s, False, 1.0, 0.0).camera_height_m == pytest.approx(chest["heightRatioMobile"] * 1.78)
    assert phone_height_prior(s, False, 0.95, 0.01).camera_height_m == pytest.approx(
        chest["heightRatioMobile"] * 1.78 * 0.95 + 0.01
    )
    assert phone_height_prior(s, True, 0.9) is s


# --- v26.5.14: step prior = stepRatio x height (gender and step size dropped) ----------------------------------


def test_medium_reproduces_the_old_priors() -> None:
    """v26.5.12: the averaged ratios with a medium step are exactly the v26.5.11 constants
    (0.72 / 0.415 / 0.79 x height)."""
    from engine.core.settings import resolve_settings

    cfg = _real_config()
    for loc, ratio in (("waist", 0.58), ("chest", 0.72), ("eye", 0.94)):
        s = resolve_settings(cfg, camera_location=loc, user_height_m=1.78, hfov_deg=PHONE_HFOV_DEG)
        assert s.camera_height_m == pytest.approx(ratio * 1.78)
        assert s.step_length_m == pytest.approx(0.415 * 1.78) and s.step_ratio == pytest.approx(0.415)
    head = resolve_settings(cfg, camera_location="head", user_height_m=1.78, hfov_deg=PHONE_HFOV_DEG)
    assert head.camera_height_m == pytest.approx(1.78 + 0.05)
    chest = resolve_settings(cfg, camera_location="chest", user_height_m=1.78, hfov_deg=PHONE_HFOV_DEG)
    assert chest.camera_height_mobile_m == pytest.approx(0.79 * 1.78)


def test_step_prior_is_the_ratio_times_the_height() -> None:
    from engine.core.settings import resolve_settings, step_ratio

    cfg = _real_config()
    s = resolve_settings(cfg, camera_location="chest", user_height_m=1.78, hfov_deg=PHONE_HFOV_DEG)
    assert s.step_length_m == pytest.approx(0.415 * 1.78) and s.step_ratio == pytest.approx(0.415)
    assert step_ratio(cfg) == pytest.approx(0.415)
    assert not hasattr(s, "sex") and not hasattr(s, "step_size")
    assert not {"sex", "defaultSex", "stepSize", "defaultStepSize"} & set(cfg["body"])


def test_typed_values_win_and_legacy_mode_has_no_step_ratio() -> None:
    from engine.core.settings import resolve_settings

    cfg = _real_config()
    t = resolve_settings(
        cfg,
        camera_location="chest",
        user_height_m=1.78,
        camera_height_m=1.1,
        step_length_m=0.6,
        hfov_deg=PHONE_HFOV_DEG,
    )
    assert t.camera_height_m == 1.1 and t.step_length_m == 0.6 and t.step_length_user
    legacy = resolve_settings(cfg, hfov_deg=PHONE_HFOV_DEG)  # no body mode
    assert legacy.step_ratio is None and legacy.step_length_m is None


def test_every_body_location_has_a_height_ratio() -> None:
    cfg = _real_config()["body"]
    assert all(isinstance(v["heightRatio"], float) for v in cfg["cameraLocations"].values())


def test_stature_table_has_world_and_the_countries() -> None:
    """v26.5.14: common/config/stature.json = {name, heightM} per country (mean of the NCD-RisC sexes)."""
    import json
    from pathlib import Path

    path = Path(__file__).resolve().parents[4] / "common" / "config" / "stature.json"
    d = json.loads(path.read_text())
    assert 1.4 < d["world"]["heightM"] < 1.95 and set(d["world"]) == {"name", "heightM"}
    assert len(d["countries"]) >= 190
    for code, v in d["countries"].items():
        assert len(code) == 2 and code.isupper() and set(v) == {"name", "heightM"}, code
        assert 1.4 < v["heightM"] < 1.95, code


def test_there_is_no_default_field_of_view() -> None:
    """v26.6.3: the field of view is the device's lens (header hfov / frame K); without it there is none."""
    from engine.core.settings import NoLensError, resolve_settings

    assert "defaultHfovDeg" not in _real_config()
    with pytest.raises(NoLensError, match="no lens information"):
        resolve_settings(_real_config())
    with pytest.raises(NoLensError):
        resolve_settings(_real_config(), hfov_deg=None)
