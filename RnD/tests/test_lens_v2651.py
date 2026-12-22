"""v26.5.1 (W1): the Lab builds the calibrated lens from the recording's telemetry K; a recording without K (GoPro)
stays on the hfov-only path and its settings carry no lens."""

from __future__ import annotations

import dataclasses
import math

import numpy as np
import pytest

from engine.core.lens import Lens
from engine.core.settings import resolve_settings
from lab import collisions

W, H, F = 1920.0, 1080.0, 1500.0
K = {"fx": F, "fy": F, "cx": W / 2 + 15.0, "cy": H / 2 - 4.0, "w": int(W), "h": int(H)}
HFOV = round(math.degrees(2 * math.atan(W / (2 * F))), 1)


def test_source_lens_scales_k_to_the_grid() -> None:
    lens = collisions.source_lens({"lens": K}, HFOV, "rectilinear", 240, 135)
    assert lens is not None
    assert (lens.w, lens.h) == (240, 135)
    assert (lens.fx, lens.fy, lens.cx, lens.cy) == pytest.approx((F / 8, F / 8, (W / 2 + 15) / 8, (H / 2 - 4) / 8))
    assert collisions.source_lens({"lens": K}, HFOV, "auto", 240, 135) is not None


@pytest.mark.parametrize(
    ("sens", "hfov", "projection", "grid"),
    [
        (None, HFOV, "rectilinear", (240, 135)),  # no telemetry (GoPro without sensors)
        ({"gyro": 1}, HFOV, "rectilinear", (240, 135)),  # telemetry without K (GoPro)
        ({"lens": K}, 118.0, "fisheye", (240, 135)),  # a fisheye run
        ({"lens": K}, 118.0, "rectilinear", (240, 135)),  # a user hfov that is not K's
        ({"lens": K}, HFOV, "rectilinear", (135, 240)),  # a portrait grid for a landscape K
        ({"lens": {**K, "fx": 0.0}}, HFOV, "rectilinear", (240, 135)),
    ],
)
def test_source_lens_is_none_when_k_does_not_apply(sens, hfov, projection, grid) -> None:  # noqa: ANN001
    assert collisions.source_lens(sens, hfov, projection, *grid) is None


def test_a_header_hfov_decides_whether_the_user_typed_one() -> None:
    # the header's hfov and the lens both come from the median K (v26.5.1): a settings hfov equal to the header's is not a user value
    assert collisions.source_lens({"lens": K}, 68.9, "rectilinear", 240, 135, header_hfov=68.9) is not None
    assert collisions.source_lens({"lens": K}, 70.0, "rectilinear", 240, 135, header_hfov=68.9) is None


def test_native_portrait_k_gives_a_portrait_lens() -> None:
    k = {"fx": F, "fy": F, "cx": H / 2, "cy": W / 2, "w": int(H), "h": int(W)}
    hfov = round(math.degrees(2 * math.atan(H / (2 * F))), 1)
    lens = collisions.source_lens({"lens": k}, hfov, "rectilinear", 135, 240)
    assert lens is not None
    assert lens.hfov_deg == pytest.approx(hfov, abs=0.1)


def test_lens_of_reads_resolved_only_for_source_k() -> None:
    lens = collisions.source_lens({"lens": K}, HFOV, "rectilinear", 240, 135)
    assert lens is not None
    assert collisions.lens_of({"lens": lens.to_dict("K")}) == lens
    assert collisions.lens_of({"lens": lens.to_dict("hfov")}) is None
    assert collisions.lens_of({}) is None


def test_range_to_z_uses_the_lens_else_the_legacy_equidistant_conversion() -> None:
    rng = np.full((27, 48), 8.0, dtype=np.float32)
    lens = Lens.from_K(60.0, 60.0, 24.0, 13.5, 48, 27)
    got = collisions.range_to_z(rng, 1920, 1080, HFOV, lens)
    assert got.dtype == np.float32
    assert got[13, 24] == pytest.approx(8.0, rel=1e-3)
    from engine.student.labels import range_to_z

    assert np.array_equal(collisions.range_to_z(rng, 1920, 1080, 118.0), range_to_z(rng, 1920, 1080, 118.0))


def test_collision_settings_lens_defaults_to_none() -> None:
    from engine.core.config import load_config

    s = resolve_settings(load_config(), "chest", 118.0)
    assert s.lens is None
    lens = Lens.from_hfov(69.0, "rectilinear", 240, 135)
    assert dataclasses.replace(s, lens=lens).lens is lens


def test_the_world_map_gets_the_lens_from_the_hazards_settings() -> None:
    import worldmap

    lens = Lens.from_K(180.0, 180.0, 121.0, 68.0, 240, 135)
    base = {"settings": {"hfovDeg": 69.0, "cameraHeightM": 1.3}, "projection": "rectilinear"}
    assert "lens" not in worldmap.settings_from_hazards(base)
    got = worldmap.settings_from_hazards({**base, "settings": {**base["settings"], "lens": lens.to_dict("K")}})
    assert Lens.from_dict(got["lens"]) == lens
