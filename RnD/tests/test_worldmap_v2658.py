"""v26.5.8 (O47): the ground a frame labels behind the solid face it sees yields to the face (``hiddenBandM``); a phone reads the config's
``tilt`` block; ground in bearings the face does not span stays."""
import numpy as np

import worldmap

NAMES = ["flat sidewalk", "building", "barrier wall", "pole"]
SW, BLD, WALL, POLE = range(4)
UNK = worldmap.UNKNOWN
GH, GW, HFOV, CAM_H = 135, 240, 68.3, 1.3


def _observer(**over):
    cfg = {**worldmap.load_config(), **over}
    kind = worldmap.class_kinds(cfg, NAMES)
    settings = {"hfovDeg": HFOV, "cameraHeightM": CAM_H, "lateralOffsetM": 0.0, "projection": "rectilinear",
                "distanceSource": "depth", "objectDistance": "depth"}
    return worldmap.Observer(cfg, settings, kind, GH, GW, None, NAMES)


def _scene(ob):
    obs = np.full((ob.size, ob.size), UNK, np.uint8)
    near = (ob.fwd > 8.1) & (ob.fwd < 8.4) & (np.abs(ob.right) < 0.2)   # ground right behind the face (bleed)
    far = (ob.fwd > 14.0) & (np.abs(ob.right) < 0.2)                    # ground far behind it
    side = (ob.fwd > 8.1) & (np.degrees(np.arctan2(ob.right, ob.fwd)) > 15.0)                          # ground beside the face's span
    obs[near | far | side] = SW
    return obs, near, far, side


def test_ground_right_behind_a_wall_face_yields_to_the_face_in_the_band():
    ob = _observer(occluderClasses=["building", "barrier wall"], surfaceHiddenFactor=0.0, hiddenThicknessM=0.0, hiddenBandM=20.0)
    obs, near, far, side = _scene(ob)
    d, lat = np.full(41, 8.0), np.linspace(-1.5, 1.5, 41)
    ob._hidden_cells(np.full(41, WALL, np.uint8), d, lat, obs)
    assert (obs[near] == UNK).all() and (obs[far] == UNK).all()      # no vote behind the face, whatever the frame labels
    assert ob.ray_hidden[near].all() and ob.ray_hidden[far].all()
    assert (obs[side] == SW).all() and not ob.ray_hidden[side].any()  # a road past the wall's end stays


def test_a_band_of_half_a_metre_leaves_the_far_ground_the_frame_sees():
    ob = _observer(occluderClasses=["building"], surfaceHiddenFactor=0.0, hiddenThicknessM=0.0, hiddenBandM=0.5)
    obs, near, far, side = _scene(ob)
    ob._hidden_cells(np.full(41, BLD, np.uint8), np.full(41, 8.0), np.linspace(-1.5, 1.5, 41), obs)
    assert (obs[near] == UNK).all() and (obs[far] == SW).all()       # past the band the frame's own ground wins (as before)


def test_band_off_is_the_old_behaviour():
    ob = _observer(occluderClasses=["building"], surfaceHiddenFactor=0.3, hiddenThicknessM=0.3, hiddenBandM=0.0)
    obs, near, far, side = _scene(ob)
    ob._hidden_cells(np.full(41, BLD, np.uint8), np.full(41, 8.0), np.linspace(-1.5, 1.5, 41), obs)
    assert (obs[near | far] == SW).all() and not ob.ray_hidden[near | far].any()


def _wm(settings_extra):
    grids = np.zeros((1, 20, 30), np.uint8)
    s = {"hfovDeg": HFOV, "cameraHeightM": CAM_H, "projection": "rectilinear", **settings_extra}
    return worldmap.WorldMap(grids, [0.0], NAMES, [{"horizon": 0.4, "ego": {}}], s, {})


def test_only_a_phone_reads_the_tilt_block():
    assert _wm({"groundGeometry": "tilt"}).cfg["hiddenBandM"] == 20.0
    assert _wm({"groundGeometry": "tilt"}).cfg["occluderClasses"] == ["building", "barrier wall"]
    gopro = _wm({}).cfg
    assert gopro["hiddenBandM"] == 0.0 and gopro["occluderClasses"] == ["building"] and gopro["surfaceHiddenFactor"] == 0.3
