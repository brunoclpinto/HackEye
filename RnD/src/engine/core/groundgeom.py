"""Camera lens + per-frame ground geometry: ``Geometry`` ray/ground maths and the ``FrameGeo`` of one collision
frame."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Protocol

import numpy as np
import numpy.typing as npt
from scipy import ndimage

from engine.core.geom import ground_distance_m, lateral_m
from engine.core.lens import Lens

if TYPE_CHECKING:
    from engine.core.settings import CollisionSettings

__all__ = [
    "FrameGeo",
    "Geometry",
    "bottom_point",
    "danger_half_m",
    "ego_frame",
    "frame_geometry",
    "ground_dist",
    "ground_m",
    "ground_pixel",
    "ground_point",
    "ground_visible_from_m",
    "ground_z",
    "lateral_at",
    "lateral_of",
    "pitch",
    "ray_dir",
    "walking_axis",
    "walking_axis_offset_m",
]


_A = npt.NDArray[np.float64]
_F = float | _A
_FF = tuple[_A, _A]


class _HasMask(Protocol):
    """The part of the collision ``Region`` that ``frame_geometry`` reads."""

    mask: npt.NDArray[np.bool_]


class Geometry:
    """Lens + camera: grid size, HFOV, projection ("fisheye" equidistant or "rectilinear"), camera height (m, without
    any gait scale)."""

    def __init__(self, gh: int, gw: int, hfov_deg: float, projection: str, cam_h: float, lens: Lens | None = None):
        """The old signature builds the hfov-only ``Lens``; ``lens`` (v26.5.1, a ``Lens`` of the ``gw`` x ``gh`` grid)
        replaces it. Every ray and projection goes through ``self.lens``."""
        self.gh, self.gw = gh, gw
        self.lens = (
            lens
            if lens is not None
            else Lens.from_hfov(hfov_deg, "fisheye" if projection == "fisheye" else "rectilinear", gw, gh)
        )
        self.hfov = float(hfov_deg) if lens is None else self.lens.hfov_deg
        self.fisheye, self.cam_h = self.lens.model == "equidistant", float(cam_h)
        self.f_eq = self.lens.fx if self.fisheye else gw / math.radians(self.hfov)
        self.f_pin = self.lens.fx if not self.fisheye else (gw / 2.0) / math.tan(math.radians(self.hfov) / 2.0)
        # v26.2.11 (``ego.rollCorrect``): the camera roll (rad, + = right side down) the geometry undoes; set per frame
        self.roll = 0.0

    @classmethod
    def from_lens(cls, lens: Lens, cam_h: float) -> Geometry:
        """A geometry of the grid ``lens`` describes (``lens.w`` x ``lens.h`` cells)."""
        projection = "fisheye" if lens.model == "equidistant" else "rectilinear"
        return cls(int(lens.h), int(lens.w), lens.hfov_deg, projection, cam_h, lens)


def pitch(geo: Geometry, horizon: float) -> float:
    """The camera pitch (rad, + = looking down) the horizon row implies: the ray of the horizon row on the centre
    column is level."""
    off = geo.lens.cy - horizon * geo.gh
    return off / geo.lens.fy if geo.fisheye else math.atan(off / geo.lens.fy)


def ray_dir(geo: Geometry, row_b: _F, col_c: _F) -> _FF:
    """(xn, yn): the normalised camera ray (x right, y down, z = 1 along the optical axis) of grid position
    (``row_b`` row coordinate, ``col_c`` column coordinate, floats, pixel centres at +0.5): the equidistant
    fisheye's or the pinhole's. nan where a fisheye ray points (almost) sideways or backwards."""
    return geo.lens.ray(col_c, row_b, geo.roll)


def ground_z(geo: Geometry, row_b: _F, col_c: _F, horizon: float, cam_h: float | None = None) -> _A:
    """z-depth (m, along the optical axis) of the ground point seen at grid position (``row_b`` row coordinate,
    ``col_c`` column coordinate, both float, pixel centres at +0.5), for a flat floor ``cam_h`` (default
    ``geo.cam_h``) below the camera and the horizon at ``horizon`` (fraction of the height; it fixes the pitch:
    the ray of the horizon row on the centre column is level). nan above the horizon."""
    _xn, yn = ray_dir(geo, row_b, col_c)
    phi = pitch(geo, horizon)
    h = geo.cam_h if cam_h is None else float(cam_h)
    down = yn * math.cos(phi) + math.sin(phi)
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(down > 1e-4, h / down, np.nan)


def ground_point(geo: Geometry, row_b: _F, col_c: _F, horizon: float, cam_h: float | None = None) -> _FF:
    """v26.2.7: the floor point seen at grid position (``row_b``, ``col_c``): (forward m, right m) in the level frame of
    the camera (the horizon's pitch removed; camera axis, no body offset). forward = z (cos phi - yn sin phi), right =
    xn z. nan above the horizon. This is the ONE lens ground geometry of the map's surfaces, the object bases and the
    items (the collision pass's old pinhole formulas are 1.2 - 1.8 times off on the 118 deg fisheye)."""
    xn, yn = ray_dir(geo, row_b, col_c)
    z = ground_z(geo, row_b, col_c, horizon, cam_h)
    phi = pitch(geo, horizon)
    return z * (math.cos(phi) - yn * math.sin(phi)), xn * z


def ground_pixel(geo: Geometry, fwd: _F, right: _F, horizon: float, cam_h: float | None = None) -> _FF:
    """v26.2.7: the exact inverse of ``ground_point``: the float grid position (row coordinate, column coordinate) that
    sees the floor point (``fwd`` m forward, ``right`` m right). nan where the point is not in front of the camera."""
    fwd, right = np.broadcast_arrays(np.asarray(fwd, dtype=np.float64), np.asarray(right, dtype=np.float64))
    phi = pitch(geo, horizon)
    h = geo.cam_h if cam_h is None else float(cam_h)
    cp, sp = math.cos(phi), math.sin(phi)
    z = fwd * cp + h * sp
    y = h * cp - fwd * sp
    with np.errstate(divide="ignore", invalid="ignore"):
        ok = z > 1e-6
        xn, yn = np.where(ok, right / z, np.nan), np.where(ok, y / z, np.nan)
    col, row = geo.lens.project(xn, yn, geo.roll)
    return row, col


def lateral_at(geo: Geometry, row_b: _F, col_c: _F, fwd: _F, horizon: float) -> _A:
    """v26.2.7: the right offset (m, camera axis) of the pixel's ray at the forward distance ``fwd``: xn fwd / (cos
    phi - yn sin phi)."""
    xn, yn = ray_dir(geo, row_b, col_c)
    phi = pitch(geo, horizon)
    with np.errstate(divide="ignore", invalid="ignore"):
        return xn * np.asarray(fwd, dtype=np.float64) / (math.cos(phi) - yn * math.sin(phi))


def ground_m(
    geo: Geometry, row_b: _F, col_c: _F, horizon: float, rep: dict[str, float] | None, sigma_rows: float | None = None
) -> tuple[_A, _A | None]:
    """The ground ray in depth metres, ``ref x ground_z`` (nan without ``ref``). With ``sigma_rows``: also its
    1-sigma (m) from a base-row error."""
    z = ground_z(geo, row_b, col_c, horizon)
    if rep is None:
        return np.full_like(z, np.nan), np.full_like(z, np.nan)
    q = float(rep["ref"])
    if sigma_rows is None:
        return q * z, None
    hi = ground_z(geo, np.asarray(row_b) - sigma_rows, col_c, horizon)
    lo = ground_z(geo, np.asarray(row_b) + sigma_rows, col_c, horizon)
    with np.errstate(invalid="ignore"):
        sg = np.where(np.isnan(hi), np.abs(q * z - q * lo), np.abs(hi - lo) / 2.0 * q)
    return q * z, sg


@dataclass
class FrameGeo:
    """Everything derived from the horizon, shared by all items of one frame."""

    gh: int
    gw: int
    f: float
    horizon: float
    camera_height_m: float
    hfov_deg: float
    projection: str
    below: npt.NDArray[np.bool_]  # (H,) rows whose bottom edge is below the horizon
    lane: npt.NDArray[np.bool_]  # (H, W) danger lane
    lane_region: npt.NDArray[np.bool_]  # lane within the dilated walking region
    region_dilated: npt.NDArray[np.bool_]  # (H, W)
    floor_below: npt.NDArray[np.bool_]  # (H, W) True where the pixel below is walking region
    # walking axis relative to the camera axis (+ = right), see walking_axis_offset_m
    lateral_offset_m: float = 0.0
    # v26.2.7: the lens ground geometry of a fisheye run (None = the pinhole formulas, exact there)
    lens: Geometry | None = None
    # v26.5.1: the camera lens of the grid (None = the hfov-only maths, principal point at the centre)
    cam: Lens | None = None
    # v26.5.1 (walking frame): the walking axis relative to the camera axis, degrees, + = right (0 = along the camera)
    walk_yaw_deg: float = 0.0
    # v26.5.7: the tilted pinhole ground geometry of a phone (rectilinear K lens, depth distances): ``lens`` is built
    # for it too
    tilt: bool = False


def walking_axis_offset_m(settings: CollisionSettings, walk_yaw_deg: float | None = None) -> float:
    """Lateral position (m, + = right) of the camera relative to the body centre line that the danger lane,
    the collision-course test and the reported laterals are centred on. The offset is a mount property; the walking
    direction (``walk_yaw_deg``) rotates the lane about the body but does not move it (see ``walking_axis``)."""
    return float(getattr(settings, "lateral_offset_m", 0.0))


def walking_axis(settings: CollisionSettings, walk_yaw_deg: float | None = None) -> tuple[float, float]:
    """(lateral offset m, yaw degrees) of the walking axis: the ONE place the lane's direction is decided.

    The lane centre line passes the body centre line, ``lateral_offset_m`` (+ = right) from the camera, and runs along
    the walking direction, ``walk_yaw_deg`` right of the camera axis (v26.5.1, ``ego.walkingFrame``: the smoothed GPS
    course minus the camera heading; 0 or None = along the camera axis, the GoPro behaviour and the fallback)."""
    return walking_axis_offset_m(settings), float(walk_yaw_deg or 0.0)


def ground_visible_from_m(
    lens: Lens, pitch_deg: float | None, camera_height_m: float, walk_yaw_deg: float = 0.0
) -> float | None:
    """v26.5.1 (user Q2: the harness tilt and position vary): the distance (m) along the walking axis where the
    picture's lowest row meets the ground, from the live tilt, the lens and the camera height; None when that ray does
    not reach the ground (looking up) or the tilt is unknown.

    The centre of the bottom edge (``lens.ray(cx, h)``) points ``alpha = atan(yn)`` below the optical axis; the axis is
    ``pitch_deg`` above the horizon (+ = looking up, gravity pitch), so the ray is ``alpha - pitch`` below the horizon
    and meets the ground ``H / tan(alpha - pitch)`` ahead along the camera heading; the point of the walking axis that
    the same row sees (the ground line ``walk_yaw_deg`` right of the camera heading) is ``1 / cos(yaw)`` further."""
    if pitch_deg is None or not math.isfinite(pitch_deg) or camera_height_m <= 0.0:
        return None
    _xn, yn = lens.ray(lens.cx, lens.h)
    alpha = math.degrees(math.atan(float(yn)))
    if not math.isfinite(alpha):
        return None
    depression = alpha - float(pitch_deg)
    if depression <= 0.5:
        return None
    d = camera_height_m / math.tan(math.radians(depression))
    return d / math.cos(math.radians(walk_yaw_deg)) if walk_yaw_deg else d


def danger_half_m(d: Any, lane_half_m: float, cone_from_m: float | None) -> Any:
    """v26.5.8 follow-up (``geometry.dangerConeFromM``): the half width of the DANGER lane at distance ``d`` ahead (a
    float or an array): ``lane_half * max(1, d / cone_from)`` = the fixed lane up to ``cone_from`` m, then a constant
    angle (atan(0.6 / 4) = 8.5 deg: 11:45 - 12:15). ``cone_from_m`` None / 0 = the old fixed lane."""
    if not cone_from_m or cone_from_m <= 0.0:
        return lane_half_m if np.ndim(d) == 0 else np.full(np.shape(d), float(lane_half_m))
    if np.ndim(d):
        return lane_half_m * np.maximum(1.0, np.asarray(d) / cone_from_m)
    return lane_half_m * max(1.0, float(d) / cone_from_m)


def frame_geometry(
    gh: int,
    gw: int,
    horizon: float,
    camera_height_m: float,
    f: float,
    hfov_deg: float,
    lane_half_m: float,
    region: _HasMask | None,
    margin_px: int,
    projection: str = "rectilinear",
    lateral_offset_m: float = 0.0,
    lens_ground: bool = True,
    cam: Lens | None = None,
    walk_yaw_deg: float = 0.0,
    tilt: bool = False,
    cone_from_m: float | None = None,
) -> FrameGeo:
    """``tilt`` (v26.5.7, a phone: rectilinear K lens, depth distances): the ground geometry is the TILTED pinhole's
    (``Geometry`` on the K lens, the camera pitch the ``horizon`` implies; ``ground_dist`` / ``lateral_of`` go through
    it) and the lane is the exact one (the level formula ``H f / (y - horizon)`` is the forward distance of a level
    camera; for a pitch phi the pixel half width of the lane is cos(phi) times the level formula's). The horizon may
    lie outside the image (above the top edge when the camera looks > ~21 deg down: every row is below it)."""
    rows_bottom = (np.arange(gh) + 1.0) / gh
    below = rows_bottom > horizon + 1e-9
    cos_phi = 1.0
    if tilt and cam is not None:
        cos_phi = math.cos(math.atan((cam.cy - horizon * gh) / cam.fy))
    # half width of the lane in px at each row = lane_half * f / distance
    half_px = np.where(below, lane_half_m * cos_phi * (rows_bottom - horizon) * gh / camera_height_m, -1.0)
    if cone_from_m:
        ahead_px = (rows_bottom - horizon) * gh  # = f * H / level distance
        # v26.5.8 follow-up: past ``cone_from_m`` the lane keeps its angle: half(d) = lane_half * d / cone_from
        d_row = np.where(below, f * camera_height_m / np.maximum(ahead_px, 1e-9), 0.0)
        half_px = np.where(below, half_px * danger_half_m(d_row, 1.0, cone_from_m), -1.0)
    col_c = np.arange(gw) + 0.5 - (gw / 2.0 if cam is None else cam.cx)
    if walk_yaw_deg:
        # v26.5.1: the lane runs along the walking axis, ``walk_yaw_deg`` right of the camera axis: the body centre
        # line (x_cam = z tan(yaw) - offset at forward distance z) is a constant f tan(yaw) px right of the offset
        # line, and the lane's half width, measured across the walking axis, is half / cos(yaw) across the columns
        yaw = math.radians(walk_yaw_deg)
        fx = f if cam is None else cam.fx
        shift_px = (
            np.where(below, lateral_offset_m * cos_phi * (rows_bottom - horizon) * gh / camera_height_m, 0.0)
            if lateral_offset_m
            else np.zeros(gh)
        )
        centre = col_c[None, :] + shift_px[:, None] - fx * math.tan(yaw)
        lane = np.abs(centre) <= (half_px / math.cos(yaw))[:, None]
    elif lateral_offset_m:
        # body lateral = camera lateral + offset; lane = |body lateral| <= half:
        # its centre sits -offset*f/d px from the axis
        shift_px = np.where(below, lateral_offset_m * cos_phi * (rows_bottom - horizon) * gh / camera_height_m, 0.0)
        lane = np.abs(col_c[None, :] + shift_px[:, None]) <= half_px[:, None]
    else:
        lane = np.abs(col_c)[None, :] <= half_px[:, None]
    if region is not None:
        dil = (
            ndimage.binary_dilation(
                region.mask, structure=ndimage.generate_binary_structure(2, 1), iterations=max(1, margin_px)
            )
            if margin_px > 0
            else region.mask
        )
    else:
        dil = np.zeros((gh, gw), dtype=bool)
    floor = np.zeros((gh, gw), dtype=bool)
    if region is not None:
        floor[:-1] = region.mask[1:]
    # v26.2.7: the lens ground geometry of a fisheye run with depth distances. (Ground-distance runs keep the pinhole
    # formulas: their gait scale k, fitted on pinhole closings, already absorbs the lens factor; correcting the distance
    # as well would apply it twice.)
    lens = (
        Geometry(gh, gw, hfov_deg, projection, camera_height_m, cam)
        if ((projection == "fisheye" and lens_ground) or (tilt and cam is not None and projection != "fisheye"))
        else None
    )
    return FrameGeo(
        gh,
        gw,
        f,
        horizon,
        camera_height_m,
        hfov_deg,
        projection,
        below,
        lane,
        lane & dil,
        dil,
        floor,
        lateral_offset_m,
        lens,
        cam,
        float(walk_yaw_deg or 0.0),
        bool(tilt and cam is not None and projection != "fisheye"),
    )


def ground_dist(geo: FrameGeo, y_norm: float, col: float) -> float | None:
    """Forward distance (m) of the floor point seen at the bottom edge ``y_norm`` (fraction of the grid height) of image
    column ``col``; None at or above the horizon. v26.2.7: on a fisheye run through the lens (``ground_point``, 1.2 -
    1.8 times the old pinhole value on the 118 deg lens); on a rectilinear run the pinhole formula (exact there,
    unchanged)."""
    if geo.lens is None:
        return ground_distance_m(y_norm, geo.horizon, geo.camera_height_m, geo.gh, geo.f)
    fwd = float(ground_point(geo.lens, y_norm * geo.gh, col + 0.5, geo.horizon)[0])
    return fwd if math.isfinite(fwd) and fwd > 0.0 else None


def lateral_of(geo: FrameGeo, row: float, col: float, dist: float) -> float:
    """Camera-axis lateral (m, + right) of the pixel ``col`` at forward distance ``dist``; ``row`` = its bottom edge
    (row coordinate). v26.2.7: through the lens on a fisheye run, the pinhole formula on a rectilinear one."""
    if geo.lens is None:
        return lateral_m(
            (col + 0.5) / geo.gw, dist, geo.gw, geo.f, 0.0 if geo.cam is None else geo.cam.cx - geo.gw / 2.0
        )
    return float(lateral_at(geo.lens, row, col + 0.5, dist, geo.horizon))


def bottom_point(
    rows: npt.NDArray[np.int_], cols: npt.NDArray[np.int_], sel: npt.NDArray[np.bool_], gw: int
) -> tuple[int, int]:
    """Lowest selected pixel; on that row the column nearest the image centre."""
    r = rows[sel].max()
    on_row = sel & (rows == r)
    c_all = cols[on_row]
    c = int(c_all[np.argmin(np.abs(c_all + 0.5 - gw / 2.0))])
    return int(r), c


def ego_frame(pose: tuple[float, float, float], x: float, y: float) -> tuple[float, float]:
    """World (x, y) -> (forward, right) metres of the pose (x, y, heading deg)."""
    th = math.radians(pose[2])
    s_, c_ = math.sin(th), math.cos(th)
    dx, dy = x - pose[0], y - pose[1]
    return dx * s_ + dy * c_, dx * c_ - dy * s_
