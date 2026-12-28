"""The lens of the synthetic test scenes (v26.6.3): from an iPhone's intrinsics, never from config.

The field of view of a run comes only from the device's lens (a header hfov / the frame ``K``): there is no default. The
synthetic scenes use the first-frame ``K`` of ``Chest-left-iphone-0024`` (iPhone 12 Pro Max wide camera, 1920 x 1440), whose
horizontal field of view the Lab's header reads as ``round(hfov, 1)``. The 240 x 135 test grids are 16:9 and the K is 4:3, so
the scene lens is the K's horizontal angle on a square-pixel, centred grid (the geometry the scenes are drawn with).
"""

from __future__ import annotations

import math

from engine.core.lens import Lens

PHONE_K = {"fx": 1505.81787109375, "fy": 1505.81787109375, "cx": 959.1383666992188, "cy": 731.6736450195312, "w": 1920, "h": 1440}
PHONE_HFOV_DEG = round(
    math.degrees(math.atan(PHONE_K["cx"] / PHONE_K["fx"]) + math.atan((PHONE_K["w"] - PHONE_K["cx"]) / PHONE_K["fx"])), 1
)  # 65.0


def phone_lens(gw: int, gh: int) -> Lens:
    """The scene lens on a ``gw`` x ``gh`` grid."""
    return Lens.from_hfov(PHONE_HFOV_DEG, gw, gh)
