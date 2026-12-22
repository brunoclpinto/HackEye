"""Fisheye -> rectilinear remap tables and the lens mapping of a coarse grid onto the rectified view.

The rectified view is a crop of the lens-axis rectilinear image of an equidistant fisheye (``r = f_eq * theta``,
``f_eq = (src_w / 2) / radians(hfov / 2)``, optical centre at the source centre ``((W - 1) / 2, (H - 1) / 2)``).
``rect_geometry`` derives its size, focal length and principal point from the run (analysed window, model input size),
never from constants tied to one source size; ``RectGeom`` carries them.

v26.5.2: every function takes an optional ``lens`` (``engine.core.lens.Lens`` of the SOURCE frame, pixel centres at
+0.5). None = the equidistant fisheye of ``hfov_deg`` (GoPro; the code path of v26.5.1, bit for bit). A pinhole lens
(an iPhone: ``K`` of the written frames) makes the rectification the identity apart from the window / scale: the
source ray of a view pixel is ``((sx + 0.5 - cx) / fx, (sy + 0.5 - cy) / fy)``.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING

import numpy as np
import numpy.typing as npt

if TYPE_CHECKING:
    from engine.core.lens import Lens

__all__ = [
    "RectGeom",
    "grid_to_rect",
    "grid_to_rect_geom",
    "rect_focal",
    "rect_geometry",
    "rectify_map",
    "rectify_map_geom",
]

F32 = npt.NDArray[np.float32]
F64 = npt.NDArray[np.float64]


@dataclass(frozen=True)
class RectGeom:
    """A rectified (pinhole) view: size, focal length ``f`` (px) and principal point ``(cx, cy)`` (px, integer pixel
    centres, so a centred view has ``((out_w - 1) / 2, (out_h - 1) / 2)``). ``long_fov_deg`` is the field of view
    actually obtained on the long side (``2 atan((long / 2) / f)``, below the requested one when it was capped)."""

    out_w: int
    out_h: int
    f: float
    cx: float
    cy: float
    long_fov_deg: float

    def scaled(self, s: float) -> RectGeom:
        """The same view at ``s`` times the resolution (pixel ``i`` covers ``[i - 0.5, i + 0.5)``)."""
        return RectGeom(
            max(1, round(self.out_w * s)),
            max(1, round(self.out_h * s)),
            self.f * s,
            (self.cx + 0.5) * s - 0.5,
            (self.cy + 0.5) * s - 0.5,
            self.long_fov_deg,
        )

    def as_dict(self) -> dict[str, float | int]:
        return {
            "outW": self.out_w,
            "outH": self.out_h,
            "f": round(self.f, 4),
            "cx": round(self.cx, 4),
            "cy": round(self.cy, 4),
            "longFovDeg": round(self.long_fov_deg, 3),
        }


def _f_eq(src_w: int, hfov_deg: float) -> float:
    return (src_w / 2.0) / math.radians(hfov_deg / 2.0)


def _even(v: float) -> int:
    return max(2, 2 * round(v / 2.0))


def _plane_to_src(x: F64, y: F64, src_w: int, src_h: int, f_eq: float) -> tuple[F64, F64]:
    """Source pixel of the ray ``(x, y, 1)`` (lens-axis frame)."""
    rho = np.hypot(x, y)
    theta = np.arctan(rho)
    scale = np.where(rho > 0.0, f_eq * theta / np.where(rho > 0.0, rho, 1.0), f_eq)
    return (src_w - 1) / 2.0 + scale * x, (src_h - 1) / 2.0 + scale * y


def _pinhole(lens: Lens | None) -> bool:
    return lens is not None and lens.model == "pinhole"


def _to_src(x: F64, y: F64, src_w: int, src_h: int, f_eq: float, lens: Lens | None) -> tuple[F64, F64]:
    """Source pixel (centres on integers) of the ray ``(x, y, 1)``: the pinhole lens' own projection, else the
    equidistant fisheye."""
    if _pinhole(lens):
        assert lens is not None
        return x * lens.fx + lens.cx - 0.5, y * lens.fy + lens.cy - 0.5
    return _plane_to_src(x, y, src_w, src_h, f_eq)


def rect_geometry(
    src_w: int,
    src_h: int,
    hfov_deg: float,
    window: dict[str, int] | None,
    input_w: int,
    input_h: int,
    long_fov_deg: float,
    out_scale: float,
    lens: Lens | None = None,
) -> RectGeom:
    """Rectified view of a run: size = ``(input_w, input_h) * out_scale`` rounded to even numbers; focal from
    ``long_fov_deg`` on the long side, capped (fov reduced) so the long-side edge midpoints of the view stay inside the
    analysed ``window`` (``{x0, y0, w, h}`` in source pixels; None = the whole frame) in the fisheye source; principal
    point where the lens axis falls when the view is centred on the window centre's ray (a centred window gives the
    image centre; an off-centre one an off-axis crop of the lens-axis rectilinear image). A pinhole ``lens`` (source
    size) replaces the fisheye: the view is the window rescaled (the focal is capped by the same rule, so a window
    narrower than ``long_fov_deg`` gives a view of exactly the window)."""
    win = window or {"x0": 0, "y0": 0, "w": src_w, "h": src_h}
    x0, y0, ww, wh = int(win["x0"]), int(win["y0"]), int(win["w"]), int(win["h"])
    f_eq = _f_eq(src_w, hfov_deg)
    out_w, out_h = _even(input_w * out_scale), _even(input_h * out_scale)
    long_w = out_w >= out_h
    long_px = float(max(out_w, out_h))
    f0 = (long_px / 2.0) / math.tan(math.radians(long_fov_deg) / 2.0)

    # lens-axis plane coordinates of the window centre's ray
    dx = x0 + (ww - 1) / 2.0 - (src_w - 1) / 2.0
    dy = y0 + (wh - 1) / 2.0 - (src_h - 1) / 2.0
    if _pinhole(lens):
        assert lens is not None
        xc = (x0 + (ww - 1) / 2.0 + 0.5 - lens.cx) / lens.fx
        yc = (y0 + (wh - 1) / 2.0 + 0.5 - lens.cy) / lens.fy
    else:
        r = math.hypot(dx, dy)
        theta = r / f_eq
        if theta >= math.radians(89.0):
            raise ValueError("the window centre is not in front of the lens")
        rho = math.tan(theta)
        xc, yc = (rho * dx / r, rho * dy / r) if r > 0.0 else (0.0, 0.0)

    half = (long_px - 1) / 2.0

    def inside(f: float) -> bool:
        off = np.array([-half, half]) / f
        px = np.array([xc, xc]) + (off if long_w else 0.0)
        py = np.array([yc, yc]) + (0.0 if long_w else off)
        if float(np.hypot(px, py).max()) >= math.tan(math.radians(89.0)):
            return False
        sx, sy = _to_src(px, py, src_w, src_h, f_eq, lens)
        return bool(((sx >= x0) & (sx <= x0 + ww - 1) & (sy >= y0) & (sy <= y0 + wh - 1)).all())

    f = f0
    if not inside(f0):
        lo, hi = f0, f0 * 2.0
        while not inside(hi) and hi < f0 * 1e6:
            lo, hi = hi, hi * 2.0
        for _ in range(60):
            mid = 0.5 * (lo + hi)
            lo, hi = (lo, mid) if inside(mid) else (mid, hi)
        f = hi
    cx = (out_w - 1) / 2.0 - f * xc
    cy = (out_h - 1) / 2.0 - f * yc
    eff = math.degrees(2.0 * math.atan((long_px / 2.0) / f))
    return RectGeom(out_w, out_h, f, cx, cy, eff)


def rect_focal(out_w: int, rect_hfov_deg: float) -> float:
    """Pinhole focal length (px) of a centred view: ``(out_w / 2) / tan(rect_hfov / 2)``."""
    return float((out_w / 2.0) / math.tan(math.radians(rect_hfov_deg) / 2.0))


def _centred(out_w: int, out_h: int, rect_hfov_deg: float) -> RectGeom:
    f = rect_focal(out_w, rect_hfov_deg)
    long_fov = math.degrees(2.0 * math.atan((max(out_w, out_h) / 2.0) / f))
    return RectGeom(out_w, out_h, f, (out_w - 1) / 2.0, (out_h - 1) / 2.0, long_fov)


def rectify_map_geom(
    src_w: int, src_h: int, hfov_deg: float, geom: RectGeom, clamp: bool = True, lens: Lens | None = None
) -> tuple[F32, F32]:
    """``(map_x, map_y)`` (float32, each ``(geom.out_h, geom.out_w)``, for ``cv2.remap``) of the equidistant fisheye
    source seen through ``geom``. Pixel centres sit on integer coordinates. ``clamp=False`` keeps the coordinates that
    fall outside the source (the caller masks them out); the default clips them to the source."""
    f_eq = _f_eq(src_w, hfov_deg)
    u = np.arange(geom.out_w, dtype=np.float64) - geom.cx
    v = np.arange(geom.out_h, dtype=np.float64) - geom.cy
    x = np.broadcast_to(u[None, :] / geom.f, (geom.out_h, geom.out_w))
    y = np.broadcast_to(v[:, None] / geom.f, (geom.out_h, geom.out_w))
    map_x, map_y = _to_src(x, y, src_w, src_h, f_eq, lens)
    if clamp:
        map_x = np.clip(map_x, 0.0, src_w - 1.0)
        map_y = np.clip(map_y, 0.0, src_h - 1.0)
    return map_x.astype(np.float32), map_y.astype(np.float32)


def rectify_map(
    src_w: int,
    src_h: int,
    hfov_deg: float,
    rect_hfov_deg: float,
    out_w: int,
    out_h: int,
    clamp: bool = True,
) -> tuple[F32, F32]:
    """``rectify_map_geom`` of a centred view of horizontal field of view ``rect_hfov_deg`` (principal point at the
    image centre ``((out_w - 1) / 2, (out_h - 1) / 2)``)."""
    return rectify_map_geom(src_w, src_h, hfov_deg, _centred(out_w, out_h, rect_hfov_deg), clamp)


def grid_to_rect_geom(
    src_w: int, src_h: int, hfov_deg: float, geom: RectGeom, grid_w: int, grid_h: int, lens: Lens | None = None
) -> tuple[npt.NDArray[np.int64], npt.NDArray[np.int64], npt.NDArray[np.bool_]]:
    """Where each cell of a ``grid_h x grid_w`` grid laid over the whole fisheye frame lands in the view ``geom``:
    ``(row, col, inside)`` of shape ``(grid_h, grid_w)`` (nearest rectified pixel; ``inside`` is False where the
    cell's ray is outside the view, and ``row`` / ``col`` are then 0)."""
    f_eq = _f_eq(src_w, hfov_deg)
    px = (np.arange(grid_w, dtype=np.float64) + 0.5) * src_w / grid_w - 0.5 - (src_w - 1) / 2.0
    py = (np.arange(grid_h, dtype=np.float64) + 0.5) * src_h / grid_h - 0.5 - (src_h - 1) / 2.0
    dx = np.broadcast_to(px[None, :], (grid_h, grid_w))
    dy = np.broadcast_to(py[:, None], (grid_h, grid_w))
    if _pinhole(lens):
        assert lens is not None
        front: npt.NDArray[np.bool_] = np.ones((grid_h, grid_w), dtype=bool)
        x = (dx + (src_w - 1) / 2.0 + 0.5 - lens.cx) / lens.fx
        y = (dy + (src_h - 1) / 2.0 + 0.5 - lens.cy) / lens.fy
    else:
        r = np.hypot(dx, dy)
        theta = r / f_eq
        front = theta < math.radians(89.0)
        rho = np.where(front, np.tan(np.where(front, theta, 0.0)), 0.0)
        safe_r = np.where(r > 0.0, r, 1.0)
        x = np.where(r > 0.0, rho * dx / safe_r, 0.0)
        y = np.where(r > 0.0, rho * dy / safe_r, 0.0)
    u = np.rint(x * geom.f + geom.cx).astype(np.int64)
    v = np.rint(y * geom.f + geom.cy).astype(np.int64)
    inside: npt.NDArray[np.bool_] = front & (u >= 0) & (u < geom.out_w) & (v >= 0) & (v < geom.out_h)
    return np.where(inside, v, 0), np.where(inside, u, 0), inside


def grid_to_rect(
    src_w: int,
    src_h: int,
    hfov_deg: float,
    rect_hfov_deg: float,
    rect_w: int,
    rect_h: int,
    grid_w: int,
    grid_h: int,
) -> tuple[npt.NDArray[np.int64], npt.NDArray[np.int64], npt.NDArray[np.bool_]]:
    """``grid_to_rect_geom`` for a centred view of horizontal field of view ``rect_hfov_deg``."""
    return grid_to_rect_geom(src_w, src_h, hfov_deg, _centred(rect_w, rect_h, rect_hfov_deg), grid_w, grid_h)
