"""Characterisation tests for engine.core.settings (literals produced by the legacy collision functions)."""

from __future__ import annotations

import dataclasses
import json
from typing import Any

import pytest

from common_paths import find_common_dir

_BASE: dict[str, Any] = {
    "mount": "chest",
    "hfov_deg": 118.0,
    "camera_height_m": 1.3,
    "step_length_m": None,
    "horizon_default": 0.45,
    "projection": "fisheye",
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
    "sex": None,
    "step_size": None,
    "step_ratio": None,
}

_BODY: dict[str, Any] = {"sex": "unset", "step_size": "medium", "step_ratio": 0.415}  # body mode, v26.5.12

_FIELDS = [
    "mount",
    "hfov_deg",
    "camera_height_m",
    "step_length_m",
    "horizon_default",
    "projection",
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
    "sex",
    "step_size",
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
    assert collision.resolve_projection is settings.resolve_projection
    assert collision.resolve_settings is settings.resolve_settings
    assert collision.AUTO_FISHEYE_HFOV_DEG is settings.AUTO_FISHEYE_HFOV_DEG
    assert collision.DISTANCE_SOURCES is settings.DISTANCE_SOURCES
    assert collision.OBJECT_DISTANCES is settings.OBJECT_DISTANCES
    assert collision.SIDE_SIGN is settings.SIDE_SIGN
    assert collision.WARMUP_S is settings.WARMUP_S
    assert collision.HORIZON_HOLD_S is settings.HORIZON_HOLD_S
    assert collision.MIN_TRACK_AGE_S is settings.MIN_TRACK_AGE_S


def test_constants() -> None:
    from engine.core import settings

    assert settings.AUTO_FISHEYE_HFOV_DEG == 100.0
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

    s = CollisionSettings("chest", 118.0, 1.3, None, 0.45)
    assert dataclasses.asdict(s) == {**_BASE, "projection": "rectilinear"}


@pytest.mark.parametrize(
    ("projection", "hfov", "expected"),
    [
        (None, 100, "fisheye"),
        (None, 140, "fisheye"),
        (None, 99.9, "rectilinear"),
        (None, 60, "rectilinear"),
        ("rectilinear", 140, "rectilinear"),
        ("fisheye", 60, "fisheye"),
        ("auto", 140, "fisheye"),
        ("auto", 60, "rectilinear"),
        ("bogus", 140, "fisheye"),
        ("bogus", 60, "rectilinear"),
    ],
)
def test_resolve_projection(projection: str | None, hfov: float, expected: str) -> None:
    from engine.core.settings import resolve_projection

    assert resolve_projection(projection, hfov) == expected


@pytest.mark.parametrize("mount", [None, "left", "center", "right"])
@pytest.mark.parametrize("hfov", [None, 100.0, 140.0])
def test_resolve_settings_grid_unknown_and_default_mounts(mount: str | None, hfov: float | None) -> None:
    from engine.core.settings import resolve_settings

    # "left"/"center"/"right" are not mount presets: legacy falls back to the default mount "chest".
    _check(resolve_settings(_real_config(), mount=mount, hfov_deg=hfov), hfov_deg=118.0 if hfov is None else hfov)


@pytest.mark.parametrize(
    ("mount", "hfov", "over"),
    [
        ("head", None, {"mount": "head", "camera_height_m": 1.65, "horizon_default": 0.4}),
        (
            "head",
            60.0,
            {
                "mount": "head",
                "hfov_deg": 60.0,
                "camera_height_m": 1.65,
                "horizon_default": 0.4,
                "projection": "rectilinear",
            },
        ),
        ("head", 140.0, {"mount": "head", "hfov_deg": 140.0, "camera_height_m": 1.65, "horizon_default": 0.4}),
        ("handheld", None, {"mount": "handheld", "camera_height_m": 1.1, "horizon_default": 0.5}),
        (
            "handheld",
            60.0,
            {
                "mount": "handheld",
                "hfov_deg": 60.0,
                "camera_height_m": 1.1,
                "horizon_default": 0.5,
                "projection": "rectilinear",
            },
        ),
        ("handheld", 140.0, {"mount": "handheld", "hfov_deg": 140.0, "camera_height_m": 1.1, "horizon_default": 0.5}),
    ],
)
def test_resolve_settings_real_mounts(mount: str, hfov: float | None, over: dict[str, Any]) -> None:
    from engine.core.settings import resolve_settings

    _check(resolve_settings(_real_config(), mount=mount, hfov_deg=hfov), **over)


def test_resolve_settings_depth_source_and_explicit_projection() -> None:
    from engine.core.settings import resolve_settings

    _check(
        resolve_settings(_real_config(), distance_source="depth", projection="rectilinear", hfov_deg=140.0),
        hfov_deg=140.0,
        projection="rectilinear",
        distance_source="depth",
    )


def test_resolve_settings_body_mode_default_height() -> None:
    from engine.core.settings import resolve_settings

    _check(
        resolve_settings(_real_config(), user_height_m=1.7),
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
        projection="fisheye",
        use_horizon=False,
        object_distance="ground-contact",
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
        resolve_settings(_real_config(), camera_location="waist", user_height_m=1.6, camera_side="right"),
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
        resolve_settings(_real_config(), camera_location="head", camera_side="center"),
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

    _check(resolve_settings(_real_config(), mount="nope"))


def test_resolve_settings_unknown_distance_source_edge() -> None:
    from engine.core.settings import resolve_settings

    _check(resolve_settings(_real_config(), distance_source="x"))


def test_resolve_settings_unknown_object_distance_edge() -> None:
    from engine.core.settings import resolve_settings

    _check(resolve_settings(_real_config(), object_distance="x"))


def test_resolve_settings_unknown_location_and_side_edge() -> None:
    from engine.core.settings import resolve_settings

    _check(
        resolve_settings(_real_config(), camera_location="zzz", camera_side="zzz"),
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
    _check(resolve_settings(cfg, user_height_m=1.7, camera_location="eye"))


def test_resolve_settings_missing_presets_section_raises() -> None:
    from engine.core.settings import resolve_settings

    cfg = {k: v for k, v in _real_config().items() if k != "mountPresets"}
    with pytest.raises(KeyError, match="mountPresets"):
        resolve_settings(cfg)


_MINI: dict[str, Any] = {
    "defaultMount": "m",
    "defaultHfovDeg": 90,
    "mountPresets": {"m": {"horizon": 0.3, "cameraHeightM": 2.0, "depthLevelPrior": 2.5}},
}


def test_resolve_settings_minimal_config_with_depth_prior() -> None:
    from engine.core.settings import resolve_settings

    _check(
        resolve_settings(_MINI),
        mount="m",
        hfov_deg=90.0,
        camera_height_m=2.0,
        horizon_default=0.3,
        projection="rectilinear",
        depth_level_prior=2.5,
    )


def test_resolve_settings_minimal_config_explicit_values() -> None:
    from engine.core.settings import resolve_settings

    _check(
        resolve_settings(_MINI, camera_height_m=1.0, step_length_m=0.6, projection="fisheye", use_horizon=False),
        mount="m",
        hfov_deg=90.0,
        camera_height_m=1.0,
        step_length_m=0.6,
        horizon_default=0.3,
        projection="fisheye",
        depth_level_prior=2.5,
        use_horizon=False,
        step_length_user=True,
    )


def test_resolve_settings_minimal_config_body_args_ignored_without_body() -> None:
    from engine.core.settings import resolve_settings

    _check(
        resolve_settings(_MINI, user_height_m=1.7, camera_location="eye"),
        mount="m",
        hfov_deg=90.0,
        camera_height_m=2.0,
        horizon_default=0.3,
        projection="rectilinear",
        depth_level_prior=2.5,
    )


def test_mobile_height_prior_only_for_a_mobile_rig_without_lidar() -> None:
    """v26.5.5: heightRatioMobile x height is a prior; GoPro, LiDAR runs and typed heights keep the legacy height."""
    from engine.core.settings import mobile_height_prior, resolve_settings

    cfg = _real_config()
    chest = {"heightRatioMobile": cfg["body"]["sex"]["unset"]["heightRatioMobile"]["chest"]}
    s = resolve_settings(cfg, camera_location="chest", user_height_m=1.78)
    assert s.camera_height_m == pytest.approx(0.72 * 1.78)
    assert s.camera_height_mobile_m == pytest.approx(chest["heightRatioMobile"] * 1.78)
    assert mobile_height_prior(s, False, False) is s  # GoPro (not mobile)
    assert mobile_height_prior(s, True, True) is s  # LiDAR run: measures its own height
    m = mobile_height_prior(s, True, False)
    assert m.camera_height_m == pytest.approx(chest["heightRatioMobile"] * 1.78)
    typed = resolve_settings(cfg, camera_location="chest", user_height_m=1.78, camera_height_m=1.2)
    assert typed.camera_height_mobile_m is None and mobile_height_prior(typed, True, False) is typed
    legacy = resolve_settings(cfg)  # no body mode
    assert legacy.camera_height_mobile_m is None and mobile_height_prior(legacy, True, False) is legacy


# --- v26.5.12: gender + step size ---------------------------------------------------------------------------------


def test_not_set_and_medium_reproduce_the_old_priors() -> None:
    """v26.5.12: the averaged ratios with a medium step are exactly the v26.5.11 constants
    (0.72 / 0.415 / 0.79 x height)."""
    from engine.core.settings import resolve_settings

    cfg = _real_config()
    for loc, ratio in (("waist", 0.58), ("chest", 0.72), ("eye", 0.94)):
        s = resolve_settings(cfg, camera_location=loc, user_height_m=1.78)
        assert s.camera_height_m == pytest.approx(ratio * 1.78)
        assert s.step_length_m == pytest.approx(0.415 * 1.78) and s.step_ratio == pytest.approx(0.415)
        assert (s.sex, s.step_size) == ("unset", "medium")
    head = resolve_settings(cfg, camera_location="head", user_height_m=1.78)
    assert head.camera_height_m == pytest.approx(1.78 + 0.05)
    chest = resolve_settings(cfg, camera_location="chest", user_height_m=1.78)
    assert chest.camera_height_mobile_m == pytest.approx(0.79 * 1.78)


def test_step_size_scales_the_step_prior_and_sex_the_ratios() -> None:
    from engine.core.settings import resolve_settings, step_ratio

    cfg = _real_config()

    def rs(sex: str | None = None, step_size: str | None = None) -> Any:
        return resolve_settings(cfg, camera_location="chest", user_height_m=1.78, sex=sex, step_size=step_size)

    short, long_, f, m = rs(step_size="short"), rs(step_size="long"), rs(sex="female"), rs(sex="male")
    assert short.step_length_m == pytest.approx(0.415 * 0.90 * 1.78) and short.step_length_m < 0.67
    assert long_.step_length_m == pytest.approx(0.415 * 1.11 * 1.78) and 0.81 < long_.step_length_m < 0.83
    assert f.step_ratio == pytest.approx(0.413) and m.step_ratio == pytest.approx(0.415)
    assert f.camera_height_m < 0.72 * 1.78 < m.camera_height_m  # chest: women's chest is lower relative to height
    assert abs(f.camera_height_m - m.camera_height_m) < 0.06  # a few centimetres, not a different geometry
    assert f.camera_height_mobile_m < m.camera_height_mobile_m
    assert step_ratio(cfg, "female", "long") == pytest.approx(0.413 * 1.11)
    assert (f.sex, short.step_size) == ("female", "short")


def test_unknown_sex_or_step_size_falls_back_and_typed_values_still_win() -> None:
    from engine.core.settings import resolve_settings

    cfg = _real_config()
    s = resolve_settings(cfg, camera_location="chest", user_height_m=1.78, sex="other", step_size="huge")
    assert (s.sex, s.step_size) == ("unset", "medium")
    t = resolve_settings(
        cfg,
        camera_location="chest",
        user_height_m=1.78,
        sex="male",
        step_size="long",
        camera_height_m=1.1,
        step_length_m=0.6,
    )
    assert t.camera_height_m == 1.1 and t.step_length_m == 0.6 and t.step_length_user
    legacy = resolve_settings(cfg, sex="male")  # no body mode: sex / step size are not used
    assert legacy.sex is None and legacy.step_ratio is None and legacy.step_length_m is None


def test_every_body_location_has_a_ratio_for_every_sex() -> None:
    cfg = _real_config()["body"]
    for sex in cfg["sex"].values():
        assert set(sex["heightRatio"]) == set(cfg["cameraLocations"])
