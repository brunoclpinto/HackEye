"""v26.5.13: surfaces from observed traffic: deposits of moving tracks, strip inference, the authority rule."""

from types import SimpleNamespace

import numpy as np

import worldmap
from engine.worldmap import traffic as T
from engine.worldmap.fusion import Fusion

NAMES = ["flat sidewalk", "flat bike-lane", "flat road", "void ground", "building", "flat pedestrian-area", "crosswalk"]
SW, BIKE, ROAD, VOID, BLD, PED, CW = range(7)
UNK = worldmap.UNKNOWN
POSE = (0.0, 0.0, 90.0)  # heading 90: forward = +x (east), right = -y


def _cfg(**tr):
    cfg = worldmap.load_config()
    cfg = {**cfg, "traffic": {**cfg["traffic"], "mode": "all", **tr}}
    return cfg


def _fusion(**tr):
    cfg = _cfg(**tr)
    kind = worldmap.class_kinds(cfg, NAMES)
    return Fusion(cfg, kind, np.arange(len(NAMES)), (0.0, 0.0), names=NAMES, traffic=True), kind


def _row(tid, fam, fwd, right, speed=1.4, sigma=0.3, trusted=True):
    return {
        "id": tid,
        "family": fam,
        "trackId": 1,
        "state": "seen",
        "fwd": fwd,
        "right": right,
        "speedMps": speed,
        "sigmaM": sigma,
        "trusted": trusted,
    }


def _walk(fu, tracks, t0=0.0, secs=9.0, dt=0.1, length=12.0):
    """tracks = [(id, family, right_offset)]; each walks 0 -> length m along +x in ``secs`` seconds."""
    t = t0
    while t < t0 + secs:
        f = (t - t0) / secs * length
        fu.traffic_update(t, [_row(i, fam, f, off) for i, fam, off in tracks], POSE)
        t += dt
    fu.tr.infer(t, fu.x0, fu.y0, force=True)


def _strip_cls(fu):
    return sorted({int(v) for v in np.unique(fu.tr.inferred) if v != UNK})


def test_classify_rules():
    cfg = worldmap.load_config()["traffic"]
    assert T.classify({"person": 5, "cyclist": 1, "vehicle": 0}, cfg) == "sidewalk"
    assert T.classify({"person": 1, "cyclist": 4, "vehicle": 0}, cfg) == "bike lane"
    assert T.classify({"person": 0, "cyclist": 1, "vehicle": 4}, cfg) == "road"
    assert T.classify({"person": 3, "cyclist": 0, "vehicle": 3}, cfg) is None  # a mix with cars and no majority
    assert T.classify({"person": 0, "cyclist": 0, "vehicle": 0}, cfg) is None


def test_people_and_bikes_walking_a_lane_make_a_sidewalk_strip():
    fu, _ = _fusion()
    _walk(
        fu,
        [
            ("a", "person", 0.0),
            ("b", "person", 0.4),
            ("c", "person", -0.4),
            ("d", "person", 0.2),
            ("e", "cyclist", -0.2),
        ],
    )
    assert _strip_cls(fu) == [SW]
    assert (
        fu.tr.strips[0]["surface"] == "sidewalk"
        and fu.tr.strips[0]["counts"]["person"] == 4
        and fu.tr.strips[0]["counts"]["cyclist"] == 1
    )
    assert fu.tr.strips[0]["continuity"] >= 0.85


def test_mostly_cyclists_make_a_bike_lane_and_mostly_vehicles_a_road():
    fu, _ = _fusion()
    _walk(fu, [("a", "cyclist", 0.0), ("b", "cyclist", 0.4), ("c", "cyclist", -0.4), ("d", "person", 0.2)])
    assert _strip_cls(fu) == [BIKE]
    fu, _ = _fusion()
    _walk(fu, [("a", "vehicle", 0.0), ("b", "vehicle", 0.5), ("c", "vehicle", -0.5), ("d", "cyclist", 0.2)])
    assert _strip_cls(fu) == [ROAD]


def test_evidence_is_required_too_few_tracks_standing_crossing_or_gappy():
    fu, _ = _fusion()
    _walk(fu, [("a", "person", 0.0), ("b", "person", 0.4)])  # only two distinct tracks
    assert _strip_cls(fu) == []
    fu, _ = _fusion()
    for k in range(5):  # five people standing about (speed 0): never deposited
        for i in range(60):
            fu.traffic_update(i * 0.1, [_row(f"s{k}", "person", 3.0 + 0.2 * k, 0.0, speed=0.05)], POSE)
    fu.tr.infer(6.0, fu.x0, fu.y0, force=True)
    assert _strip_cls(fu) == [] and float(fu.tr.grid.sum()) == 0.0
    fu, _ = _fusion()  # a crowd milling about in a 2 m patch: no strip
    rng = np.random.default_rng(1)
    for i in range(120):
        fu.traffic_update(
            i * 0.1, [_row(f"m{k}", "person", 5 + rng.uniform(-1, 1), rng.uniform(-1, 1)) for k in range(6)], POSE
        )
    fu.tr.infer(12.0, fu.x0, fu.y0, force=True)
    assert _strip_cls(fu) == []
    fu, _ = _fusion()  # two stretches 8 m apart: gap kills continuity
    for tid in "abcd":
        for i in range(40):
            f = (i / 40) * 4.0
            fu.traffic_update(
                i * 0.1,
                [_row(tid + "1", "person", f, 0.1 * (ord(tid) - 97)), _row(tid + "2", "person", 12.0 + f, 0.0)],
                POSE,
            )
    fu.tr.infer(4.0, fu.x0, fu.y0, force=True)
    assert all(s["lengthM"] < 8.0 for s in fu.tr.strips)  # never one strip across the 8 m hole


def test_a_wobbly_untrusted_track_weighs_less_and_a_huge_sigma_is_ignored():
    fu, _ = _fusion()
    fu.traffic_update(0.0, [_row("a", "person", 1.0, 0.0, sigma=0.3, trusted=False)], POSE)
    fu.traffic_update(0.5, [_row("a", "person", 1.5, 0.0, sigma=0.3, trusted=False)], POSE)
    w_low = float(fu.tr.grid.sum())
    fu2, _ = _fusion()
    fu2.traffic_update(0.0, [_row("a", "person", 1.0, 0.0, sigma=1.0, trusted=False)], POSE)
    fu2.traffic_update(0.5, [_row("a", "person", 1.5, 0.0, sigma=1.0, trusted=False)], POSE)
    assert (
        0.0 < float(fu2.tr.grid.sum()) < w_low * 4
    )  # sigma 1.0: weight (0.5/1)^2 = 0.25 per cell-second, spread capped
    fu3, _ = _fusion()
    fu3.traffic_update(0.0, [_row("a", "person", 1.0, 0.0, sigma=2.5)], POSE)
    assert float(fu3.tr.grid.sum()) == 0.0


def test_authority_only_unsure_cells_are_replaced_and_objects_never():
    fu, kind = _fusion()
    _walk(fu, [("a", "person", 0.0), ("b", "person", 0.4), ("c", "person", -0.4), ("d", "person", 0.2)])
    ii, jj = np.nonzero(fu.tr.inferred == SW)
    i0, j0 = ii[:6], jj[:6]
    fu.votes[:] = 0
    fu.votes[ROAD, i0[0], j0[0]] = 5.0  # confident road (share 1.0): kept
    fu.votes[ROAD, i0[1], j0[1]] = 2.0
    fu.votes[SW, i0[1], j0[1]] = 1.5  # share 0.57 < 0.6 but road-led: kept (keepGroup road, Opus gate)
    fu.votes[VOID, i0[2], j0[2]] = 5.0  # confident void: still replaceable (void ground)
    fu.votes[SW, i0[3], j0[3]] = 3.0  # confident sidewalk: nothing to change
    fu.votes[BLD, i0[4], j0[4]] = 5.0  # a wall: never
    # i0[5]: nothing observed -> replaced
    iy, ix = i0, j0
    inside = np.ones(len(iy), bool)
    v = fu.votes[:, iy, ix]
    rep = fu._replaceable(v, iy, ix, inside, np.float32(1.0))
    assert rep.tolist() == [False, False, True, False, True, True]  # the object test is apply_traffic's
    classes = np.where(v.sum(axis=0) > 0, fu.classes[v.argmax(axis=0)], UNK).astype(np.uint8)
    conf = np.full(len(iy), 200.0)
    obs = SimpleNamespace(kind=kind)
    c2, f2, _s, rep2 = fu.apply_traffic(v, iy, ix, inside, np.float32(1.0), classes, conf, None, obs)
    assert rep2.tolist() == [False, False, True, False, False, True]
    assert c2.tolist() == [ROAD, ROAD, SW, SW, BLD, SW]
    assert f2[2] == 200.0 and f2[5] >= 255 * 0.6 - 1e-6  # an unknown cell gets the inferred confidence


def test_people_never_turn_a_road_led_cell_into_sidewalk_but_an_inferred_road_may_replace_it():
    """Opus gate (keepGroup road): people crossing a road (crosswalk) do not make it a sidewalk; a road strip may
    still settle an unsure road-led cell."""
    fu, _ = _fusion()
    _walk(fu, [("a", "person", 0.0), ("b", "person", 0.4), ("c", "person", -0.4), ("d", "person", 0.2)])
    ii, jj = np.nonzero(fu.tr.inferred == SW)
    iy, ix = ii[:2], jj[:2]
    fu.votes[:] = 0
    fu.votes[CW, iy, ix] = 2.0
    fu.votes[SW, iy, ix] = 1.5  # crosswalk-led, unsure (0.57)
    v = fu.votes[:, iy, ix]
    assert not fu._replaceable(v, iy, ix, np.ones(2, bool), np.float32(1.0)).any()
    fu.tr.inferred[iy, ix] = ROAD
    assert fu._replaceable(v, iy, ix, np.ones(2, bool), np.float32(1.0)).all()
    fu2, _ = _fusion(keepGroup=None)  # the guard off: the v26.5.13 W1 behaviour
    _walk(fu2, [("a", "person", 0.0), ("b", "person", 0.4), ("c", "person", -0.4), ("d", "person", 0.2)])
    fu2.votes[:] = 0
    fu2.votes[CW, iy, ix], fu2.votes[SW, iy, ix] = 2.0, 1.5
    assert fu2._replaceable(fu2.votes[:, iy, ix], iy, ix, np.ones(2, bool), np.float32(1.0)).all()


def test_a_split_between_walkable_groups_is_unsure_and_a_well_observed_strip_relaxes_the_share():
    fu, _ = _fusion()
    _walk(fu, [("a", "person", 0.0), ("b", "person", 0.4), ("c", "person", -0.4), ("d", "person", 0.2)])
    ii, jj = np.nonzero(fu.tr.inferred == SW)
    iy, ix = ii[:2], jj[:2]
    fu.votes[:] = 0
    fu.votes[BIKE, iy[0], ix[0]], fu.votes[SW, iy[0], ix[0]] = (
        3.0,
        1.1,
    )  # bike 0.73 vs sidewalk 0.27: split between groups
    fu.votes[BIKE, iy[1], ix[1]], fu.votes[ROAD, iy[1], ix[1]] = 3.0, 0.2
    v = fu.votes[:, iy, ix]
    rep = fu._replaceable(v, iy, ix, np.ones(2, bool), np.float32(1.0))
    assert rep.tolist() == [True, False]
    fu.tr.strong[iy, ix] = True  # a well-observed strip: 0.8 instead of 0.6
    fu.votes[BIKE, iy[1], ix[1]], fu.votes[ROAD, iy[1], ix[1]] = (
        3.0,
        1.0,
    )  # share 0.75: kept on a weak strip, replaced on a strong one
    rep = fu._replaceable(fu.votes[:, iy, ix], iy, ix, np.ones(2, bool), np.float32(1.0))
    assert rep[1]


def test_surface_at_alignment_never_reads_the_inferred_surface():
    fu, _ = _fusion()
    _walk(fu, [("a", "person", 0.0), ("b", "person", 0.4), ("c", "person", -0.4), ("d", "person", 0.2)])
    fwd, right = np.array([5.0]), np.array([0.0])
    base = fu.surface_at(POSE, fwd, right, 1.0, 1.0)
    inf = fu.surface_at(POSE, fwd, right, 1.0, 1.0, inferred=True)
    assert base[0] == UNK and inf[0] == SW


def test_recentre_moves_the_traffic_with_the_votes():
    fu, _ = _fusion()
    _walk(fu, [("a", "person", 0.0), ("b", "person", 0.4), ("c", "person", -0.4), ("d", "person", 0.2)])
    before = int((fu.tr.inferred == SW).sum())
    x0 = fu.x0
    fu._recentre(60.0, 0.0)
    assert fu.x0 != x0 and fu.tr.inferred.shape == (fu.n, fu.n)
    assert int((fu.tr.inferred == SW).sum()) in (0, before)  # shifted whole (or out of the window), never torn


def test_traffic_is_on_by_default():
    """v26.6.4: every run is a phone's; ``traffic.mode`` "on" (the frozen config's "mobile" / "all" read as on), "off" = off."""
    cfg = worldmap.load_config()
    assert cfg["traffic"]["mode"] == "on"
    assert T.enabled(cfg["traffic"])
    assert T.enabled({"mode": "mobile"}) and T.enabled({"mode": "all"}) and not T.enabled({"mode": "off"})
    assert not T.enabled(None)
