"""The speech policy: state, priorities, one phrase per frame (``step``) and the predictive-speech helpers."""
# ruff: noqa: E501

from __future__ import annotations

import math
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from engine.core.clock import clock_from_bearing, clock_quarter, clock_text
from engine.core.settings import WARMUP_S
from engine.speech.context import ContextMixin
from engine.speech.movers import MoversMixin
from engine.speech.text import TextMixin
from engine.speech.walls import WallsMixin

if TYPE_CHECKING:
    from collections.abc import Callable

    from engine.core.types import Item, ObjectMemory, Track

__all__ = ["SpeechPolicy"]


class SpeechPolicy(TextMixin, ContextMixin, WallsMixin, MoversMixin):
    """At most one phrase per frame; see the module docstring ("Less is more").

    Priority: final > danger > feature > surface > context. Only the highest
    priority class that has candidates is considered in a frame, so a danger
    that waits for the global gap is never overtaken by lower priorities.
    """

    rule9b_t: float | None = None  # the time of the last rule-9b mute (v26.5.3: only the pipeline's log line reads it)

    LABEL_COOLDOWN_S = 5.0  # same label again (a fragmented track) stays quiet this long

    def __init__(self, config: dict[str, Any]):
        self.cfg = config["speech"]
        self.forget_s = config["contextMemory"]["forgetAfterSeconds"]
        self.final_steps = config["roles"]["finalSteps"]
        self.confirm_s = float(
            config["roles"].get("confirmS", 0.0)
        )  # v26.6.11: seconds a role must hold (was ``confirmFrames`` 2)
        self.max_items = int(self.cfg.get("contextMaxItems", 1))
        self.max_entries = int(self.cfg.get("maxEntries", 3))
        self.thin_rearm_s = float(self.cfg.get("thinRearmSeconds", 8.0))
        self.feature_gap_s = float(self.cfg.get("featureLabelGapSeconds", 6.0))
        self.feature_new_steps = float(self.cfg.get("featureNewCrossingSteps", 5.0))
        self.travel_steps = 0.0  # our own walking, in steps (set by the driver)
        self.landmarks = frozenset(config["classes"].get("landmark", []))
        self.thin_armed = True
        self.last_thin_seen = -math.inf
        self.thin_range = (
            float(config["roles"].get("thinNoticeSteps", 15)),
            float(config["roles"].get("thinNoticeLateralM", 2.5)),
        )
        self.danger_first: dict[int, float] = {}  # track id -> when it first was a confirmed danger
        self.motion_wait_s = float(self.cfg.get("peopleMotionWaitSeconds", 1.5))
        self.motion_wait_steps = float(self.cfg.get("peopleMotionWaitSteps", 6))
        self.last_t: float | None = None
        self.last_prio_t: float | None = None
        self.last_danger_t: float | None = None  # last danger / final phrase (v26.1.15)
        self.last_say_t: float | None = None  # last phrase that was really spoken (v26.2.14)
        self.last_beep_t: float | None = None  # last frame with a collision beep driver (v26.1.16, set by the driver)
        self.after_danger_s = float(config["roles"].get("contextAfterDangerSeconds", 0.0))
        self.memory: dict[str, float] = {}  # context label (family) -> last seen
        self.pending_since: dict[str, float] = {}  # context waiting for the gap
        self.feature_label_t: dict[str, tuple[float, float]] = {}  # label -> (time, position in steps along our walk)
        self.danger_label_t: dict[str, float] = {}
        self.surface_pending: tuple[str, str] | None = None  # (group, label) waiting to be spoken
        self.context_speak = set(config.get("contextSpeak", []))
        # start summary: the first context phrase of a run (and after a path change) needs only
        # ``confirmS`` seconds, no track age and no adopted surface, so it comes within ~1 s
        self.summary = True
        self.first_summary = True  # the run's first summary: not limited to near-lateral items
        self.summary_since: float | None = None
        self.world: ObjectMemory | None = (
            None  # object permanence (v26.1.7); set by the driver, None = track/label rules
        )
        self.stationary = False  # the user stands still (v26.1.11); set by the driver each frame
        pr = self.cfg.get("predictive") or {}  # v26.2.11: say the position the item has when the phrase ends
        self.pred_on = bool(pr.get("enabled", False))
        self.pred_latency = float(pr.get("startLatencyS", 0.2))
        self.pred_wps = float(pr.get("wordsPerSecond", 2.8))
        self.pred_min_steps = float(pr.get("minSteps", 1))
        self.pred_passed = float(pr.get("passedM", 0.3))
        self.pred_max_adv = float(
            pr.get("maxAdvanceM", 0.0)
        )  # v26.2.12: the most a phrase may advance an item (0 = no cap)
        self.pred_clock_hold = int(
            pr.get("clockHoldQuarters", 0)
        )  # ... the spoken clock stays the current one when the predicted differs by more (0 = off)
        self.pred_meas_floor = float(
            pr.get("measuredFloor", 0.0)
        )  # ... the advance speed = the measured ego speed, at least this share of the cadence speed (0 = cadence only)
        self.ego_meas: float | None = (
            None  # measured ego speed (m/s) from the static witnesses' closing speed, set by the driver
        )
        self.lane_half = float(config["geometry"]["laneHalfWidthM"])
        self.min_voice = float(
            self.cfg.get("minVoiceSteps", 0)
        )  # v26.2.12: a beeping item this close to us is not spoken (the beeps say it)
        zo = self.cfg.get("zoneOnly") or {}  # v26.2.12: thin statics are spoken only inside the collision zone
        self.zone_on = bool(zo.get("enabled", False))
        self.zone_classes = frozenset(zo.get("classes", ()))
        self.zone_half = float(
            zo.get("halfWidthM", 0.0)
        )  # (0 = only a collision item counts as inside; else also |lateral| <= this)
        ra = self.cfg.get("reannounce") or {}  # v26.2.12: a static announced before whose place changed a lot
        self.reann_on = bool(ra.get("enabled", False))
        self.reann_quarters = int(ra.get("clockQuarters", 4))
        self.reann_steps = float(ra.get("growSteps", 3.0))
        self.reann_gap_s = float(ra.get("minGapS", 1.0))
        self.coloc_m = float(
            self.cfg.get("colocatedM", 0.0)
        )  # v26.2.12: co-located collision items are said once, the closest one's numbers
        kw = self.cfg.get("knownWall") or {}  # v26.2.13: a wall phrase is not said again for the same place
        self.known_on = bool(kw.get("enabled", False))
        self.known_s = float(kw.get("windowS", 30.0))
        self.known_rel_s = float(kw.get("relativeS", 12.0))
        self.known_m = float(kw.get("worldM", 2.0))
        self.known_steps = float(kw.get("steps", 1.5))
        self.known_quarters = int(kw.get("quarters", 1))
        self.known_classes = frozenset((config.get("beeps") or {}).get("follow", {}).get("classes", ()))
        self.quiet_t = -math.inf  # the last frame a wall phrase was held back (followed / known)
        self.quiet_slot: set[int] = (
            set()
        )  # wall tracks whose phrase was held back once (the slot was consumed silently)
        self.known_walls: list[
            dict[str, Any]
        ] = []  # recent wall phrases / beeps: {"t", "fam", "wx", "wy", "steps", "q"}
        aw = self.cfg.get("away") or {}  # v26.2.13: "moved away" / "started walking away"
        self.away_on = bool(aw.get("enabled", False))
        self.away_cfg = aw
        self.away_state: dict[
            int, dict[str, Any]
        ] = {}  # track id -> {"col_t", "dan_q", "still_t0", "leave_t0", "fired_t", "static_at_leave"}
        self.speech_rate = 1.0  # the sound profile's speechRate (set by the driver)
        self.ego_u: float | None = (
            None  # our ground speed (m/s), None = unknown (no prediction); set by the driver each frame
        )
        self.walk_yaw = (
            0.0  # v26.5.1: the walking axis, degrees right of the camera axis (set by the driver each frame)
        )
        self.pred_stats = {"phrases": 0, "changed": 0, "dropped": 0}
        # v26.5.8 (review 2, 79.17 s: "its the same wall, no need to repeat"): while a "blocked" phrase holds, an item that is the
        # blockage's own evidence (a solid class within ``blocked.sameSpotM`` of its place) is not said again; set by the driver
        self.blocked_spot: tuple[float, float] | None = None
        self.blocked_cfg: dict[str, Any] = config.get("blocked") or {}
        self.blocked_dup = False  # resolved by the driver from ``speech.blockedDup.enabled`` (true | "mobile")
        # v26.5.9 (review 4, 66.84 s "don't cut that phrase mid sentence", 24.83 s "the obstacle is part of the blockage phrase", 52.67 s
        # "still the same building wall", 33.67 s "should be a beep"): all resolved by the driver ("mobile" = phone only)
        nc = self.cfg.get("noCut") or {}
        self.nocut_on = False  # ``speech.noCut.enabled``: a danger phrase waits for the end of the phrase being spoken
        self.nocut_margin = float(nc.get("marginS", 0.3))
        # v26.6.0 ``speech.noCut.unspoken``: a merged continuation is marked unspoken (the phone speaks the phrase as it was emitted)
        self.unspoken_on = bool(nc.get("unspoken", False))
        self.nocut_max_s = float(nc.get("maxHoldS", 1.5))  # the longest a danger phrase is put off
        self.nocut_merge_s = float(
            nc.get("mergeS", 0.0)
        )  # v26.5.10: a danger joins a feature phrase spoken this recently (0 = off)
        self.nocut_stretch = float(
            nc.get("stretchSteps", 4.0)
        )  # ... when it stands within this many steps (along the walk) of the feature
        self.open_feature: dict[str, Any] | None = (
            None  # the last feature phrase said (event, time, place along our walk): a danger that comes up meanwhile joins it
        )
        self.queued: dict[str, Any] | None = (
            None  # the phrase put off by ``noCut`` while it has not been spoken yet (later phrases join it)
        )
        self.wait_s = 0.0  # how long the phrase being composed is put off (``noCut``), read by ``_compose``
        self.speaking_until = -math.inf  # when the last spoken phrase is estimated to end (``_event``)
        sw = self.cfg.get("sameWall") or {}
        self.samewall_on = (
            False  # ``speech.sameWall.enabled``: a wall already said is not said again under another label
        )
        self.samewall_m = float(sw.get("worldM", 2.5))
        self.samewall_s = float(sw.get("holdS", 30.0))
        self.samewall_steps = float(sw.get("steps", 2.5))  # ... within this many steps and this many clock quarters
        self.samewall_quarters = int(sw.get("quarters", 2))
        self.samewall_rel_s = float(
            sw.get("relativeS", 30.0)
        )  # the same RELATIVE place counts within this long (a wall walked along)
        self.wall_spots: list[
            tuple[float, float, float, float, float]
        ] = []  # (t, wx, wy, steps, clock quarter) of the walls said
        sb = self.cfg.get("sideBeep") or {}
        self.sidebeep_on = False  # ``speech.sideBeep.enabled``: a new wall right beside us is a soft beep, not a phrase
        self.sidebeep_cfg: dict[str, Any] = sb
        self.side_beeps: dict[int, float] = {}  # track id -> when its soft beep was due (read by the driver)
        self.take_on = (
            False  # ``speech.blockedTake.enabled``: the blockage phrase takes the place of its own blocker's phrase
        )
        self.blocked_pending: tuple[float, float] | None = (
            None  # a blockage ready to be said now (world point), set by the driver
        )
        self.take_t = -math.inf  # the frame a blocker's phrase was consumed for the blockage phrase
        sl = self.cfg.get("silent") or {}  # v26.5.8: what cannot hit you is not said (see ``_silent``)
        self.silent_cfg: dict[str, Any] = sl
        self.world_speed: dict[int, float] = {}
        self.thin_defer = False  # resolved by the driver from ``speech.thinDefer`` (true | "mobile")
        self.silent_on = (
            False  # resolved by the driver: True = the rules apply (``speech.silent.enabled``: true | "mobile")
        )
        mo = config.get("motion") or {}  # v26.2.14: movers by their own motion (see _OwnMotion)
        self.motion_on = bool(mo.get("enabled", False))
        self.mo_again_steps = float(
            mo.get("againSteps", 2.0)
        )  # a near-pass mover is said again when its steps dropped by this much ...
        self.mo_again_gap = float(mo.get("againGapS", 1.5))  # ... since its last phrase, at least this long ago
        self.cut_cfg = mo.get("cut") or {}
        self.robust_cfg = mo.get("robust") or {}  # v26.5.11: ``motion.robust.againS`` (``_robust_again``)
        self.ahead_cfg = mo.get("ahead") or {}
        self.mover_state: dict[
            int, dict[str, Any]
        ] = {}  # track id -> {"out_t", "cut_t", "cut_run", "ahead_t0", "ahead_done", "fired_t", "away_t"}

    # -- memory (ContextMixin) and phrases (TextMixin): engine.speech -----

    STATE_WORDS = {"standing": "standing", "stopped": "stopped", "receding": "moving away", "approach": "approaching"}  # noqa: RUF012

    # -- predictive speech (v26.2.11) --------------------------------------

    def _spoken(self, it: Item) -> Item:
        """v26.5.11: the item as it is SPOKEN now: a mover with an established robust approach is said at its fitted distance (``Item.robust_m``,
        the one its role was judged on), not at the contact-row distance that jumps by +-4 m. Beeps / finals keep their inputs."""
        if it.robust != "approach" or it.robust_m is None or it.steps is None or it.steps <= 0 or it.distance_m <= 1e-6:
            return it
        return replace(it, distance_m=it.robust_m, steps=it.robust_m * it.steps / it.distance_m)

    def _view(self, it: Item, dt: float) -> Item | None:
        """The item as it is ``dt`` seconds from now: we walk ``ego_u`` m/s straight ahead, a static-like item stays, a mover with a trusted
        world track keeps its velocity (``pred_v``). None = passed (forward < ``passedM``)."""
        rob = it.robust == "approach" and it.robust_m is not None and it.closing is not None
        if rob:
            # v26.5.11 (review 5, "in 10" for a person 18 steps away): the fitted distance advanced by the robust closing speed (ours
            # included), through the same cap, passed test and clock rules as every phrase
            it = self._spoken(it)
        u = self.ego_u or 0.0
        if rob:
            u = max(float(it.closing or 0.0), 0.0)
        elif (
            self.pred_meas_floor > 0 and self.ego_meas is not None
        ):  # v26.2.12 (review 9, 23.51 s): the speed the items really close at
            u = min(u, max(self.ego_meas, self.pred_meas_floor * u))
        vf, vr = it.pred_v if (it.pred_v is not None and not rob) else (0.0, 0.0)
        f0 = it.distance_m
        f, r = f0 + (vf - u) * dt, it.lateral_m + vr * dt
        if rob and self.pred_max_adv > 0:
            f = max(f, f0 - self.pred_max_adv)  # (a noisy robust closing is judged on the capped advance)
        if f < self.pred_passed:
            return None  # passed by the end of the phrase (judged on the uncapped advance)
        if self.pred_max_adv > 0 and f0 - f > self.pred_max_adv:
            f = f0 - self.pred_max_adv  # (the cap moves the item along its line of approach only)
        bearing = math.degrees(math.atan2(r, f))
        cq = clock_quarter(bearing - self.walk_yaw)  # the spoken clock is relative to the walking axis (v26.5.1)
        if self.pred_clock_hold > 0 and abs(cq - it.clock_q) > self.pred_clock_hold:  # type: ignore[operator]  # clock_q is set in __post_init__
            cq = it.clock_q  # type: ignore[assignment]  # (set in __post_init__)  # no swing across the dial: "pole at 1:15" for a pole that is dead ahead
            bearing = it.bearing
        steps = it.steps * f / f0 if f0 > 1e-6 else it.steps
        return replace(
            it,
            distance_m=f,
            lateral_m=r,
            bearing=bearing,
            clock=clock_from_bearing(bearing - self.walk_yaw),
            clock_q=cq,
            clock_text=clock_text(cq),
            steps=max(steps, self.pred_min_steps),
        )

    def _voice(self, it: Item | None) -> Item | None:
        """v26.2.12 (``speech.minVoiceSteps``, review 9, 0.17 s: "too close for voice notice, beeps will handle this one"): an item that is beeping
        (a collision danger / final) and whose spoken steps (the predicted ones when the phrase is predicted) are at most ``minVoiceSteps`` is left out
        of the phrase; the beeps stay. None = dropped."""
        if it is None or self.min_voice <= 0:
            return it
        if it.collision and it.role in ("danger", "final") and self._n(it.steps) <= self.min_voice + 1e-9:
            return None
        return it

    def _reannounce(self, t: float, it: Item, tr: Track) -> bool:
        """v26.2.12 (``speech.reannounce``, review 9, 13.0 s): a static collision item announced before is announced again when its spoken place
        changed a lot: its clock moved >= ``clockQuarters`` (4 = two half-hours) while it is a collision now, or its distance grew by >= ``growSteps``
        steps (it now means another part of the wall: "building at 12:45 in 2" -> "building at 12 in 9")."""
        if (
            not self.reann_on
            or it.group != "static"
            or not it.speak
            or not it.collision
            or not tr.danger_done
            or tr.said is None
        ):
            return False
        _d0, q0, s0, t0 = tr.said
        if t - t0 < self.reann_gap_s - 1e-9:
            return False
        return abs(it.clock_q - q0) >= self.reann_quarters or it.steps - s0 >= self.reann_steps  # type: ignore[no-any-return]  # tr.said is an untyped tuple

    def _closing_again(self, t: float, it: Item, tr: Track) -> bool:
        """v26.2.14 (``motion.againSteps`` / ``againGapS``, review 11, 59.16 / 69.34 s: "stops speaking when the person is already on top of me"): an
        approaching mover that passes within ``nearPassM`` of us (``near_pass``) and was said before is said again when its steps dropped by
        ``againSteps`` since its last phrase, at least ``againGapS`` s later: "person approaching at 11:30 in 3"."""
        if not (self.motion_on and it.near_pass and it.speak):
            return False
        ref = None  # (steps, t) of the last phrase for this mover: its remembered object (fragments of one person), else its track
        if self._mem and it.mem_id is not None:
            ref = self.world.entries.get(it.mem_id, {}).get("said")  # type: ignore[union-attr]  # guarded by self._mem
        if ref is None and tr.danger_done and tr.said is not None:
            ref = (tr.said[2], tr.said[3])
        if ref is None:
            return False
        return (
            ref[0] - it.steps >= self.mo_again_steps - 1e-9
            and t - ref[1] >= self.mo_again_gap - 1e-9
            and self._kind(it, "danger") == "approach"
        )

    def _zone_ok(self, it: Item) -> bool:
        """v26.2.12 (``speech.zoneOnly``, review 9, 1.17 / 23.51 s: "not within the collision zone"): a thin static (pole, sign, light, obstacle,
        manhole cover) is spoken only when it is a collision item NOW (inside the lane as the role rules judge it: the current position, not the
        predicted one)."""
        return (
            not self.zone_on
            or it.class_name not in self.zone_classes
            or it.collision
            or abs(it.lateral_m) <= self.zone_half
        )

    def _covers_blockage(self, it: Item) -> bool:
        """v26.5.8: ``it`` is the evidence of the blockage that was said and still holds (a wall or obstacle within ``blocked.sameSpotM`` of it)."""
        if not self.blocked_dup or self.blocked_spot is None:
            return False
        bc = self.blocked_cfg
        return it.class_name in bc.get("solidClasses", ()) and math.hypot(
            it.wx - self.blocked_spot[0], it.wy - self.blocked_spot[1]
        ) <= float(bc.get("sameSpotM", 3.0))

    def _solid(self, it: Item) -> bool:
        return it.group == "static" and it.class_name in self.blocked_cfg.get("solidClasses", ())

    def _takes_blockage(self, it: Item) -> bool:
        """v26.5.9 (``speech.blockedTake``, review 4, 24.83 s: "the obstacle is part of the blockage phrase, say it at 24.8"): ``it`` is a solid item
        of the blockage that is ready to be said (``blocked_pending``): its phrase is replaced by the blockage phrase."""
        if not self.take_on or self.blocked_pending is None or not self._solid(it):
            return False
        return math.hypot(it.wx - self.blocked_pending[0], it.wy - self.blocked_pending[1]) <= float(
            self.blocked_cfg.get("sameSpotM", 3.0)
        )

    def blocked_steps(
        self, blk: dict[str, Any], step_len: float, bcfg: dict[str, Any]
    ) -> tuple[float, dict[str, Any] | None]:
        """v26.5.10 (``blocked.mobile.predictive`` / ``distanceFrom``, the user's answer D: "re-check your math and go with what you calculate"): the
        steps the blockage phrase says. Every other phrase says the place its item has when its number is SPOKEN (``_compose``); the blockage said
        its evidence as it was when the phrase was composed (~2.3 s earlier, i.e. 2.7 m at our pace). The reference is the near edge of the
        evidence (``distanceFrom`` "near"; "centroid" = the old ``cfwd``), advanced like ``_view`` does it (our speed, the measured-speed floor,
        ``maxAdvanceM``, at least ``minSteps``) by ``startLatencyS`` + the words up to and including the number / (``wordsPerSecond`` x speech rate).
        Returns (steps, the ``predicted`` info or None when the prediction is off or our speed unknown)."""
        ref = float(blk["cfwd"])
        if str(bcfg.get("distanceFrom", "centroid")) == "near" and blk.get("nearM") is not None:
            ref = float(blk["nearM"])
        now = ref / step_len
        if not (bcfg.get("predictive", False) and self.pred_on and self.ego_u is not None):
            return now, None
        head = self.blocked_text(blk, now, bcfg).split(", continues")[0]
        rate = max(self.pred_wps * self.speech_rate, 1e-6)
        dt = self.pred_latency + self._words(head) / rate
        u = self.ego_u
        if self.pred_meas_floor > 0 and self.ego_meas is not None:
            u = min(u, max(self.ego_meas, self.pred_meas_floor * u))
        adv = u * dt
        if self.pred_max_adv > 0:
            adv = min(adv, self.pred_max_adv)
        steps = max((ref - adv) / step_len, self.pred_min_steps)
        info = {
            "dt": round(dt, 2),
            "phraseS": round(self.pred_latency + self._words(self.blocked_text(blk, steps, bcfg)) / rate, 2),
            "steps": self._n(steps),
            "stepsNow": self._n(now),
            "fwd": round(max(ref - adv, 0.0), 2),
            "advanceM": round(adv, 2),
        }
        return steps, info

    def _merge_into_feature(self, t: float, pend_d: list[Item]) -> dict[str, Any] | None:
        """v26.5.10 (``speech.noCut.mergeS`` / ``stretchSteps``, the user's answer I, 66.84 s "add it to the crosswalk phrase"): the feature phrase
        still being spoken (or said less than ``mergeS`` s ago, and it was the last phrase said) that a pending danger phrase joins: every pending
        danger stands within ``stretchSteps`` of the feature along our walk, none is a collision final, a near pass or a fast mover (those are
        never put off). None = no merge."""
        of = self.open_feature
        if (
            of is None
            or not self.nocut_on
            or not pend_d
            or self.last_say_t is None
            or abs(self.last_say_t - of["t"]) > 1e-9
            or t - of["t"] > max(self.nocut_merge_s, of["end"] - of["t"])
            or t < of["t"]
        ):
            return None
        for i in pend_d:
            if i.near_pass or i.fast or (i.collision and i.steps <= self.final_steps):
                return None
            if abs(self.travel_steps + i.steps - of["along"]) > self.nocut_stretch:
                return None
        return of

    def _same_wall(self, t: float, it: Item) -> bool:
        """v26.5.9 (``speech.sameWall``, review 4, 52.67 s: "still the same building wall as before, no need to notify"): a wall-family item (``beeps.follow.classes``) beside us
        (no collision) at the place of a solid item that was said within ``holdS`` s, under whatever label (a wall part re-labelled "obstacle")."""
        if not self.samewall_on or it.collision or it.class_name not in self.known_classes:
            return False
        return any(
            t - w[0] <= self.samewall_s
            and (
                math.hypot(it.wx - w[1], it.wy - w[2]) <= self.samewall_m
                # ... or the same RELATIVE place a moment ago (a wall walked along: its nearest point slides on with us, as ``_known_wall``)
                or (
                    t - w[0] <= self.samewall_rel_s
                    and abs(it.steps - w[3]) <= self.samewall_steps
                    and abs((it.clock_q or 0) - w[4]) <= self.samewall_quarters
                )
            )
            for w in self.wall_spots
        )

    def _side_beep(self, it: Item) -> bool:
        """v26.5.9 (``speech.sideBeep``, review 4, 33.67 s: "building at 1:30 in 1 step ... should be a beep"): a wall-family item of the context
        role (beside the path, within ``lateralM`` of the walking axis) whose phrase would say ``steps`` steps or fewer (the steps the phrase
        itself predicts: 4 steps now, "in 1" when heard) is not spoken: a soft beep says it. Not in a summary."""
        sb = self.sidebeep_cfg
        if (
            not self.sidebeep_on
            or self.summary
            or it.group != "static"
            or it.role != "context"
            or it.class_name not in sb.get("classes", ())
            or abs(it.lateral_m) > float(sb.get("lateralM", 2.5))
        ):
            return False
        limit = float(sb.get("steps", 2.0))
        if self.pred_on and self.ego_u is not None:
            v = self._view(
                it, self.pred_latency + 5 / max(self.pred_wps * self.speech_rate, 1e-6)
            )  # a phrase of ~5 words
            return v is None or self._n(v.steps) <= limit + 1e-9
        return it.steps <= limit

    def _silent(self, it: Item) -> bool:
        """v26.5.8 (``speech.silent``, review 2, 21.5 / 91.84 / 107.0 s: "no collision risk, no mention"): a phrase about something that cannot
        hit you is not said (the item is consumed as if spoken; beeps are untouched):

        * a mover that moves away or does not close, outside the lane (``|lateral| > laneHalf + moverLateralMarginM``), is no collision course
          and not a near pass: "cyclist moving away at 11:15 in 7";
        * a static item in the context role (never a danger) whose place is beyond ``staticLateralM`` of the walking axis."""
        sl = self.silent_cfg
        if not self.silent_on:
            return False
        if it.group == "moving":
            if it.robust == "recede":
                return True  # v26.5.11 (review 5, 137.2 s): measured moving away (``motion.robust``): silent whatever its lateral or origin
            if not sl.get("movers", True) or it.collision or it.near_pass:
                return False
            if abs(it.lateral_m) <= self.lane_half + float(sl.get("moverLateralMarginM", 0.7)):
                return False
            return bool(
                it.receding
                or (
                    it.moving is True
                    and not it.approaching
                    and (it.closing is None or it.closing <= float(sl.get("notClosingMps", 0.2)))
                )
            )
        if it.group == "static" and it.role == "context" and float(sl.get("staticLateralM", 0.0)) > 0:
            return abs(it.lateral_m) > float(sl["staticLateralM"]) and it.class_name in sl.get("staticClasses", ())
        return False

    def _compose(self, build: Any, lead: Item | None, wrap: Any = None) -> Any:
        """(text, predicted info) of a phrase. ``build(view)`` -> list of (items, text) segments, ``view(item)`` -> the item to say (None =
        dropped from its segment). The phrase is built on today's positions; each item is timed to the END OF ITS OWN SEGMENT: ``dt_i`` =
        ``startLatencyS`` + words up to and including that segment / (``wordsPerSecond`` x speech rate). It is built once more on every item's
        position at ``t + dt_i`` (an item passed by then is dropped). ``wrap(text)`` adds the phrase template. Without prediction (off, our
        speed unknown) the first text."""
        wrap = wrap or (lambda t: t)
        parts = build(lambda it: self._voice(None if it is None else self._spoken(it)))
        text = wrap(", ".join(t for _, t in parts)) if parts else None
        if not self.pred_on or self.ego_u is None or text is None:
            return text, None
        rate = max(self.pred_wps * self.speech_rate, 1e-6)
        dts: dict[int, float] = {}
        words = 0
        order: list[int] = []
        for grp, seg in parts:
            words += self._words(seg)
            for it in grp:
                dts[id(it)] = self.pred_latency + words / rate
                order.append(id(it))
        phrase_s = self.pred_latency + words / rate
        wait = (
            self.wait_s
        )  # v26.5.9: a phrase put off (``noCut``) is said that much later: the items are viewed at its end
        views = {}
        by_id = {id(it): it for grp, _ in parts for it in grp}
        for k, it in by_id.items():
            views[k] = self._view(it, dts[k] + wait)
        parts2 = build(lambda it: self._voice(views.get(id(it), it)))
        text2 = wrap(", ".join(t for _, t in parts2)) if parts2 else None
        self.pred_stats["phrases"] += 1
        self.pred_stats["dropped"] += sum(1 for v in views.values() if v is None)
        if text2 != text:
            self.pred_stats["changed"] += 1
        info = {"dt": round(dts.get(id(lead), phrase_s), 2), "phraseS": round(phrase_s, 2), "textNow": text}
        if len(order) > 1:
            info["dts"] = [round(dts[k], 2) for k in order]
        v = views.get(id(lead)) if lead is not None else None
        if v is not None:
            info.update(
                {
                    "steps": self._n(v.steps),
                    "clock": v.clock_text,
                    "fwd": round(v.distance_m, 2),
                    "right": round(v.lateral_m, 2),
                }
            )
        return text2, info

    def _with_prediction(self, ev: dict[str, Any], info: dict[str, Any] | None, lead: Item | None) -> dict[str, Any]:
        if info is not None:
            if lead is not None:
                info = {**info, "stepsNow": self._n(lead.steps)}
            ev["predicted"] = {
                k: info[k]
                for k in ("dt", "phraseS", "dts", "steps", "clock", "fwd", "right", "stepsNow", "textNow")
                if k in info
            }
        return ev

    def _feature_allowed(self, t: float, it: Item) -> bool:
        """The same label is not repeated within featureLabelGapSeconds unless it is a different crossing: its
        position along our walk (calibrated steps ahead plus steps walked) differs by >= featureNewCrossingSteps.
        Fragments of one curb re-tracked under new ids sit at the same position and stay quiet."""
        last = self.feature_label_t.get(it.label)
        over = self.cfg.get("featureLabelOverrides", {}).get(it.class_name, {})
        if last is None or t - last[0] >= over.get("gapSeconds", self.feature_gap_s):
            return True
        return abs(self.travel_steps + it.steps - last[1]) >= over.get("newCrossingSteps", self.feature_new_steps)  # type: ignore[no-any-return]  # cfg is the untyped config block

    def _motion_pending(self, t: float, it: Item, tracks: dict[int, Track]) -> bool:
        """A person whose motion is not measured yet may "approach": wait a moment (the closing speed needs
        ~0.75 s of history) so that the phrase can say "approaching" - unless they are already close."""
        return (
            it.people
            and it.moving is None
            and it.ego_known
            and it.ego_settled
            and it.steps > self.motion_wait_steps
            and t - self.danger_first.get(it.track_id, t) < self.motion_wait_s
        )

    def _danger_recent(self, t: float) -> bool:
        """A danger / final phrase or a collision beep within ``contextAfterDangerSeconds`` (v26.1.16, review 8, 107.0 s: "in the middle
        of multiple danger notifications, no need for context")."""
        last = max((x for x in (self.last_danger_t, self.last_beep_t) if x is not None), default=None)
        return last is not None and t - last < self.after_danger_s - 1e-9

    def _gap_ok(self, t: float, priority: bool = False, danger: bool = False, urgent: bool = False) -> bool:
        """Global minimum gap between phrases. A danger/feature phrase (``priority``) waits only the
        shorter ``priorityMinGapSeconds``: it must not queue behind a scene-context phrase. A phrase with a
        danger in it (``danger``, v26.1.15, review 7: a person was held 0.8 s behind a pole) only counts
        earlier danger / final phrases: a feature or context phrase never delays a danger."""
        gap = self.cfg["globalMinGapSeconds"]
        if danger:
            gap = min(gap, self.cfg.get("priorityMinGapSeconds", gap))
            if urgent:  # v26.2.14: a near-pass mover waits only for the last SPOKEN phrase (a slot consumed silently does not delay it)
                return self.last_say_t is None or t - self.last_say_t >= gap - 1e-9
            return self.last_danger_t is None or t - self.last_danger_t >= gap - 1e-9
        if priority:
            # only earlier danger/feature phrases count: a context phrase never delays a danger
            gap = min(gap, self.cfg.get("priorityMinGapSeconds", gap))
            return self.last_prio_t is None or t - self.last_prio_t >= gap - 1e-9
        return self.last_t is None or t - self.last_t >= gap - 1e-9

    def _mark_unspoken(self, ev: dict[str, Any], appended: str) -> None:
        """v26.6.0 (``speech.noCut.unspoken``): ``ev`` is about to get ``appended`` merged into its text (in place, so the timing state stays
        exact). The phone hands a phrase to its speech queue the frame it is emitted (a snapshot), so the part merged later is never spoken,
        for a feature phrase being spoken AND for a queued danger phrase that has not started: record the text as emitted (``spokenText``,
        set once) and the appended part (``unspoken``, joined with ", "); ``finish`` writes ``text`` = ``spokenText``."""
        if not self.unspoken_on:
            return
        ev.setdefault("spokenText", ev["text"])
        ev["unspoken"] = f"{ev['unspoken']}, {appended}" if "unspoken" in ev else appended
        ev["merged"] = True

    def _event(self, t: float, role: str, text: str, it: Item | None, urgency: str = "none") -> dict[str, Any]:
        self.last_t = t
        if text:
            self.last_say_t = t
            self.speaking_until = (
                t
                + self.pred_latency
                + self._words(text) / max(self.pred_wps * self.speech_rate, 1e-6)
                + self.nocut_margin
            )
        if role in ("danger", "final", "feature"):
            self.last_prio_t = t
        if role in ("danger", "final"):
            self.last_danger_t = t
        return {
            "t": round(t, 4),
            "type": "speech",
            "role": role,
            "text": text,
            "trackId": None if it is None else it.track_id,
            "urgency": urgency,
            "clock": None if it is None else it.clock,
            "clockText": None if it is None else it.clock_text,
            "pan": 0.0 if it is None else round(it.pan, 4),
        }

    def step(
        self, t: float, items: list[Item], tracks: dict[int, Track], surface_known: bool = True
    ) -> dict[str, Any] | None:
        """``surface_known``: a surface has been adopted (context waits for it)."""
        if self.summary_since is None:
            self.summary_since = t
        if self.summary and t - self.summary_since > WARMUP_S + 1e-9 and surface_known:
            self.summary = self.first_summary = False  # the scene had its chance to be summarised; back to normal
        everything = items
        # "beware poles" is said once, then not again while any thin object stays noticed (within thinNoticeSteps);
        # it re-arms after thinRearmSeconds with none noticed, or on a turn
        if any(i.thin and i.steps <= self.thin_range[0] for i in everything):
            self.last_thin_seen = t
        elif not self.thin_armed and t - self.last_thin_seen >= self.thin_rearm_s:
            self.thin_armed = True
        items = [i for i in items if i.settled]
        ok: Callable[[Item], bool] = lambda i: i.role_s >= self.confirm_s - 1e-9  # noqa: E731  (confirmed over ``confirmS`` seconds)
        danger = sorted((i for i in items if i.role == "danger" and ok(i)), key=lambda i: i.steps)
        for i in danger:
            self.danger_first.setdefault(i.track_id, t)
        # 1. final: once per track, ignores the global gap
        for it in danger:
            tr = tracks[it.track_id]
            if it.urgency == "final" and not tr.final_done and it.speak and not it.unstable:
                again = self._closing_again(t, it, tr)
                tr.final_done = tr.danger_done = True
                tr.said = (it.distance_m, it.clock_q, it.steps, t)
                tr.approach_done = tr.approach_done or self._kind(it, "final") == "approach"
                tr.thin_done = tr.thin_done or it.thin
                self.memory_if_spoken(t, it)
                # v26.1.7: a final is only for what was never named. The slot is consumed all the same (the state
                # machine runs exactly as in v26.1.6, so nothing else moves earlier), but nothing is said: the
                # parking-sensor beeps carry the proximity.
                mute = (
                    self._seen_before(it, danger=True) and not again
                )  # v26.1.16: only an earlier danger / final for it mutes (not a context phrase)
                # ... and a never-named context-class thing (vegetation, a wall) reached in the middle of other dangers: its beeps are enough
                mute9b = not mute and (
                    it.group == "static"
                    and not it.thin
                    and tr.context_seen
                    and not it.mem_named
                    and self._danger_recent(t)
                )
                if mute9b:
                    self.rule9b_t = t  # (v26.5.3: counted by the pipeline's log line; nothing else reads it)
                mute = mute or mute9b
                mute = mute or it.followed  # v26.2.13: a wall walked along: the slot is consumed, nothing is said
                if not mute:
                    self._register(t, it, tracks, danger=True)
                    if self._mem and it.mem_id is not None:
                        self.world.mark_said(it.mem_id, it.steps, t)  # type: ignore[union-attr]  # guarded by self._mem
                kind = self._kind(it, "final")
                txt, info = self._compose(lambda v: [] if v(it) is None else [([it], self._text(kind, v(it)))], it)  # noqa: B023
                ev = self._event(t, "final", txt or "", it, "final")
                return None if (mute or txt is None) else self._with_prediction(ev, info, it)
        # 2./3. danger, features and the notice for thin objects, one phrase: danger leads, then features, then thin
        # v26.1.12 (review 5, 76.5 s): a mover announced before is announced again, once, when it turns to "approaching" on a
        # collision course ("moving away" at 63 s, then walking towards us); this is the only re-announcement
        reann = {i.track_id for i in danger if self._reannounce(t, i, tracks[i.track_id])}  # v26.2.12
        reann |= {
            i.track_id for i in danger if self._closing_again(t, i, tracks[i.track_id])
        }  # v26.2.14: a mover passing close, said again as it closes
        reann |= {
            i.track_id for i in danger if self._robust_again(t, i, tracks[i.track_id])
        }  # v26.5.11: an approach measured after an old phrase for the same remembered object
        pend_d = [
            i
            for i in danger
            if i.speak
            and not i.unstable
            and (
                not tracks[i.track_id].danger_done
                or (not tracks[i.track_id].approach_done and self._kind(i, "danger") == "approach")
                or i.track_id in reann
            )
            and (t - self.danger_label_t.get(i.label, -math.inf) >= self.LABEL_COOLDOWN_S or i.track_id in reann)
            and not self._motion_pending(t, i, tracks)
        ]
        if any(
            i.followed or i.class_name in self.known_classes for i in pend_d
        ):  # v26.2.13: a wall that is walked along / known is not said
            kept = [i for i in pend_d if not i.followed and (i.track_id in reann or not self._known_wall(t, i))]
            if not kept and pend_d:
                self.quiet_t = t  # the slot is spent silently: no other phrase (the "blocked" one) takes its place
                fresh = [i for i in pend_d if i.track_id not in self.quiet_slot]
                if fresh:  # ... once per wall track, with the pacing the spoken phrase would have had (v26.1.7: same as a muted final)
                    self.quiet_slot.update(i.track_id for i in fresh)
                    self._event(t, "danger", "", None)
                    return None
            pend_d = kept
        takers = [i for i in pend_d if self._takes_blockage(i)]
        if takers and self._gap_ok(t, priority=True, danger=True):
            self.take_t = t  # v26.5.9: the driver says the blockage phrase in its place (its blocker is consumed)
        else:
            takers = []
        for i in [
            i
            for i in pend_d
            if any(i is x for x in takers) or self._covers_blockage(i) or self._silent(i) or self._same_wall(t, i)
        ]:
            # v26.5.8: the blockage's own wall / obstacle (or something that cannot hit us): consumed as if said, nothing is said
            # (v26.5.9: also the blocker of a blockage said now, and a wall already said under another label)
            tr = tracks[i.track_id]
            tr.danger_done = True
            tr.said = (i.distance_m, i.clock_q, i.steps, t)
            self._register(t, i, tracks, danger=True)
            pend_d = [j for j in pend_d if j is not i]
        dropped_close: list[Item] = []
        if (
            self.coloc_m > 0 and len(pend_d) > 1
        ):  # v26.2.12 (review 9, 13.0 s: "2 markers within the collision zone, use the closest one"): said once
            chosen: list[Any] = []
            for i in sorted(pend_d, key=lambda i: i.distance_m):
                if (
                    i.group == "static"
                    and i.collision
                    and any(
                        c.group == "static"
                        and c.collision
                        and math.hypot(i.distance_m - c.distance_m, i.lateral_m - c.lateral_m) <= self.coloc_m
                        for c in chosen
                    )
                ):
                    dropped_close.append(i)
                else:
                    chosen.append(i)
            if dropped_close:
                gone = {id(i) for i in dropped_close}
                pend_d = [i for i in pend_d if id(i) not in gone]
        pend_f = sorted(
            (
                i
                for i in items
                if i.role == "feature" and ok(i) and not tracks[i.track_id].feature_done and self._feature_allowed(t, i)
            ),
            key=lambda i: (i.class_name not in self.landmarks, i.steps),
        )  # crosswalks before curbs
        pend_t = [
            i
            for i in items
            if i.thin
            and i.present_s >= self.confirm_s - 1e-9
            and not tracks[i.track_id].thin_done
            and i.steps <= self.thin_range[0]
            and abs(i.lateral_m) <= self.thin_range[1]
            and not self.stationary
            and self._zone_ok(i)
            and not i.unstable
            and not (
                self.thin_defer and i.role == "danger" and not ok(i)
            )  # v26.5.8: a danger waiting for its confirmation is said as a danger
        ]
        in_danger = {i.track_id for i in pend_d}
        note = [i for i in pend_t if i.track_id not in in_danger]
        if (
            self.coloc_m > 0 and note and pend_d
        ):  # a thin notice co-located with a closer danger item in the phrase is the same marker
            near = [
                i
                for i in note
                if i.collision
                and any(
                    c.group == "static"
                    and c.collision
                    and c.distance_m <= i.distance_m
                    and math.hypot(i.distance_m - c.distance_m, i.lateral_m - c.lateral_m) <= self.coloc_m
                    for c in pend_d
                )
            ]
            if near:
                dropped_close.extend(near)
                gone = {id(i) for i in near}
                note = [i for i in note if id(i) not in gone]
        if not self.thin_armed:
            for i in note:  # covered by the earlier notice: not named, but not new either
                self._register(t, i, tracks, named=False)
            note = []  # said already; a noticed thin object keeps it quiet
        retro = self._merge_into_feature(t, pend_d)
        if retro is not None:
            pend_f, note = [], []  # (what else comes due is said after it, as before)
        if pend_d or pend_f or note:
            wait_s = 0.0
            if (
                pend_d
                and self.nocut_on
                and t < self.speaking_until
                and not any(i.near_pass or i.fast or (i.collision and i.steps <= self.final_steps) for i in pend_d)
            ):
                # v26.5.9 (review 4, 66.84 s: "don't cut that phrase mid sentence"): a danger phrase is put off to the estimated end of the
                # phrase being spoken (at most ``maxHoldS``): it is composed now, for that later moment, and its event carries that time
                wait_s = min(self.speaking_until - t, self.nocut_max_s)
            q = self.queued
            merge = self.nocut_on and q is not None and t <= q["t"] + 0.1
            if retro is not None:
                # v26.5.10 (review 4 + the user's answer I, 66.84 s: "must be ONE merged phrase"): a danger that comes up while the feature phrase
                # is being spoken becomes part of it: the same event, its text continued, the danger's numbers for the moment its words are spoken
                wait_s = (retro["t"] - t) + self._words(retro["ev"]["text"]) / max(
                    self.pred_wps * self.speech_rate, 1e-6
                )
            elif merge and q is not None:
                # a phrase that is put off and has not been spoken yet takes what comes due meanwhile (review 4, 66.84 s: "should be added
                # to the notification"): its items are viewed at the end of the merged phrase
                wait_s = (q["t"] - t) + self._words(q["text"]) / max(self.pred_wps * self.speech_rate, 1e-6)
            elif not self._gap_ok(
                t, priority=True, danger=bool(pend_d), urgent=self.motion_on and any(i.near_pass for i in pend_d)
            ):
                return None
            for i in dropped_close:  # co-located with a closer item that is said: consumed with it
                tracks[i.track_id].danger_done = True
                tracks[i.track_id].thin_done = tracks[i.track_id].thin_done or i.thin
                tracks[i.track_id].said = (i.distance_m, i.clock_q, i.steps, t)
                self._register(t, i, tracks, danger=True)
            entries: list[tuple[str, list[Item]]] = []  # (kind, same-label items)
            for kind, pool in (("danger", pend_d), ("feature", pend_f)):
                by: dict[tuple[Any, ...], list[Item]] = {}
                for i in pool:
                    by.setdefault((i.label, self._kind(i, "danger") if kind == "danger" else "feature"), []).append(i)
                for (_, template), grp in by.items():
                    entries.append((template, grp))
            by_thin: dict[str, list[Item]] = {}  # "poles at 11 and 1 in 8": same-label thin objects, nearest steps
            for i in note:
                by_thin.setdefault(i.label, []).append(i)
            entries.extend(("thin", grp) for grp in sorted(by_thin.values(), key=lambda g: min(i.steps for i in g)))
            entries = entries[: self.max_entries]
            cover: list[Item] = []
            for kind, grp in entries:  # the v26.1.6 bookkeeping, for everything the phrase would cover
                if kind == "thin":
                    for i in grp:
                        tracks[i.track_id].thin_done = True
                    mine = {i.track_id for i in grp}
                    for i in items:  # the whole cluster in view counts as warned about
                        if i.thin:
                            tracks[i.track_id].thin_done = True
                            if self._mem and i.steps <= self.thin_range[0] and i.track_id not in mine:
                                cover.append(i)  # ... covered, if near enough to be noticed
                    self.thin_armed = False
                    continue
                for i in grp:
                    tr = tracks[i.track_id]
                    if kind == "feature":
                        tr.feature_done = True
                        self.feature_label_t[i.label] = (t, self.travel_steps + i.steps)
                    else:
                        tr.danger_done = True
                        tr.said = (i.distance_m, i.clock_q, i.steps, t)
                        tr.approach_done = tr.approach_done or kind == "approach"
                        tr.thin_done = tr.thin_done or i.thin
                        self.danger_label_t[i.label] = t
                        self.memory_if_spoken(t, i)
            # v26.1.7: only what is not a remembered object is said. Objects remembered already leave the phrase; when
            # nothing is left the slot is consumed silently (same pacing as v26.1.6, see the final above).
            voiced: list[tuple[str, list[Item]]] = []
            for kind, grp in entries:
                is_danger = kind not in ("feature", "thin")
                vg = [
                    i
                    for i in grp
                    if i.track_id in reann
                    or not self._seen_before(i, named=(kind != "thin"), approach=(kind == "approach"), danger=is_danger)
                ]
                if vg:
                    voiced.append((kind, vg))
                    for i in vg:
                        self._register(t, i, tracks, approach=(kind == "approach"), danger=is_danger)
                        self.note_wall(t, i)
                        if is_danger and self._mem and i.mem_id is not None:
                            self.world.mark_said(i.mem_id, i.steps, t)  # type: ignore[union-attr]  # guarded by self._mem
            for i in cover:
                self._register(t, i, tracks, named=False)
            if not voiced:
                self._event(t, "feature", "", None)
                return None
            lead = next((grp[0] for kind, grp in voiced if kind != "thin"), voiced[0][1][0])

            def build(v: Any, voiced: Any = voiced) -> Any:
                parts = []
                for kind, grp in voiced:
                    alive = [(i, v(i)) for i in grp if v(i) is not None]
                    if alive:
                        parts.append(([i for i, _ in alive], self._entry(kind, [w for _, w in alive])))
                return parts

            self.wait_s = wait_s
            try:
                text, info = self._compose(build, lead)
            finally:
                self.wait_s = 0.0
            if text is None:  # everything in it is passed by the end of the phrase: the beeps said it (slot consumed)
                self._event(t, "feature", "", None)
                return None
            if retro is not None:
                ev0 = retro["ev"]
                self._mark_unspoken(ev0, text)
                ev0["text"] = f"{ev0['text']}, {text}"
                rate = max(self.pred_wps * self.speech_rate, 1e-6)
                self.speaking_until = (
                    retro["t"] + self.pred_latency + self._words(ev0["text"]) / rate + self.nocut_margin
                )
                retro["end"] = self.speaking_until
                if isinstance(ev0.get("predicted"), dict):
                    ev0["predicted"]["phraseS"] = round(self.pred_latency + self._words(ev0["text"]) / rate, 2)
                    ev0["predicted"]["merged"] = text
                ev0["merged"] = True
                return None
            if merge and q is not None:
                self._mark_unspoken(q, text)
                q["text"] = f"{q['text']}, {text}"
                words = self._words(q["text"])
                self.speaking_until = (
                    q["t"] + self.pred_latency + words / max(self.pred_wps * self.speech_rate, 1e-6) + self.nocut_margin
                )
                return None
            if any(kind not in ("feature", "thin") for kind, _ in voiced):
                ev = self._with_prediction(self._event(t + wait_s, "danger", text, lead, "danger"), info, lead)
                self.queued = ev if wait_s > 0 else None
                return ev
            ev = self._with_prediction(self._event(t, "feature", text, lead), info, lead)
            if self.nocut_merge_s > 0 and any(kind == "feature" for kind, _ in voiced):
                self.open_feature = {
                    "ev": ev,
                    "t": t,
                    "along": self.travel_steps + lead.steps,
                    "end": self.speaking_until,
                }
            return ev
        if danger:  # context and surface wait while a danger is active
            self.pending_since.clear()
            return None
        # 4. surface
        if self.surface_pending is not None:
            if not self._gap_ok(t):
                return None
            label = self.surface_pending[1]
            self.surface_pending = None
            return self._event(t, "surface", self._text("surface", label=label), None)
        if self._danger_recent(t):  # v26.1.16: no context just after a danger / final phrase or a collision beep
            self.pending_since.clear()
            return None
        # 5. context (after the first surface: the user hears where they walk before what is around;
        #    the start summary does not wait for it and needs no track age, only the confirmation)
        if self.summary:
            pool = [i for i in everything if i.role_s >= self.confirm_s - 1e-9]
            if self.first_summary:
                pool = [i for i in pool if i.role == "context" or i.summary_ok]
        elif surface_known:
            pool = items
        else:
            return None
        cands: dict[str, Item] = {}  # one per label, the nearest
        for it in pool:
            if (
                (it.role == "context" or (self.summary and self.first_summary and it.summary_ok))
                and it.label in self.context_speak
                and self._zone_ok(it)
                and not self._covers_blockage(it)
                and not self._silent(it)
            ):
                key = self._key(it)
                if self._side_beep(it) and not self._known(key):
                    self.memory[key] = t  # v26.5.9: a wall right beside us, new: a soft beep (the driver), no phrase
                    self.side_beeps[it.track_id] = t
                    self._register(
                        t, it, tracks
                    )  # (it counts as said: the same wall is not said again, ``_same_wall``)
                    continue
                if self._same_wall(
                    t, it
                ):  # (after the side beep: a wall right beside us beeps even when it was said before)
                    continue
                if not self._known(key) and (key not in cands or it.distance_m < cands[key].distance_m):
                    cands[key] = it
        for key in list(self.pending_since):
            if key not in cands:
                del self.pending_since[key]
        for key in cands:
            self.pending_since.setdefault(key, t)
        for key in [k for k in cands if t - self.pending_since[k] > self.cfg["contextMaxDelaySeconds"] + 1e-9]:
            self.memory[key] = t  # too stale to say: treat as known, never spoken
            del cands[key]
            del self.pending_since[key]
        if not cands or not self._gap_ok(t):
            return None
        if (
            self.summary
            and t - min(self.pending_since[k] for k in cands) < self.cfg.get("summaryHoldSeconds", 0.0) - 1e-9
        ):
            return None  # let the rest of the first view get confirmed: one phrase, not three
        # one grouped phrase: all newly announceable labels, nearest first, at most contextMaxItems
        chosen = sorted(cands, key=lambda k: cands[k].distance_m)[: self.max_items]
        for key in chosen:
            self.memory[key] = t
            self.pending_since.pop(key, None)
        self.summary = self.first_summary = False
        # v26.1.7: a remembered object (turned back to, re-detected) is not named again; the slot is still consumed
        chosen = [k for k in chosen if not self._seen_before(cands[k])]
        if not chosen:
            self._event(t, "context", "", None)
            return None
        for key in chosen:
            self._register(t, cands[key], tracks)
        first = cands[chosen[0]]

        def build_ctx(v: Any) -> Any:
            return [([cands[k]], self._text("context", v(cands[k]))) for k in chosen if v(cands[k]) is not None]

        text, info = self._compose(
            build_ctx, first, lambda items: self.cfg["templates"].get("contextGroup", "{items}").format(items=items)
        )
        if text is None:
            self._event(t, "context", "", None)
            return None
        return self._with_prediction(self._event(t, "context", text, first), info, first)
