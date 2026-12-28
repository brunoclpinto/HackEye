"""v26.5.8 W3: the phone's antialiased input downscale; the generic letterbox default stays bilinear (the Lab always passes INTER_AREA)."""
import cv2
import numpy as np

from engine.infer.segmentation.letterbox import letterbox_with_meta
from lab.store import constants


def test_default_letterbox_is_bilinear() -> None:
    x = np.random.default_rng(0).integers(0, 255, (1080, 1920, 3), dtype=np.uint8)
    canvas, _ = letterbox_with_meta(x, 1280, 736)
    assert np.array_equal(canvas[8:728], cv2.resize(x, (1280, 720), interpolation=cv2.INTER_LINEAR))


def test_area_letterbox_differs_and_matches_area_resize() -> None:
    x = np.random.default_rng(1).integers(0, 255, (2160, 3840, 3), dtype=np.uint8)
    canvas, _ = letterbox_with_meta(x, 1280, 736, cv2.INTER_AREA)
    assert np.array_equal(canvas[8:728], cv2.resize(x, (1280, 720), interpolation=cv2.INTER_AREA))
    assert constants.MOBILE_RESAMPLE == "area"
