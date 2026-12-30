"""``Pipeline``: ``setup``, the registered stages frame by frame, ``finish``; the timings are explicit ``stats``."""

# ruff: noqa: E501
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from engine.pipeline import keyframe
from engine.pipeline.live import CausalRunner, setup_mode
from engine.pipeline.stages import STAGES, Stage, finish, setup
from engine.pipeline.state import FrameState

__all__ = ["Pipeline", "PipelineStats"]


@dataclass
class PipelineStats:
    """Timings of the last run (never in the output document): ms per frame of the world-track and map steps."""

    world_tracks_ms: list[float] = field(default_factory=list)
    map_ms: list[float] = field(default_factory=list)


class Pipeline:
    """The frame pipeline: ``run`` has the keywords of ``run_collision``; ``stats`` = timings of the last run."""

    def __init__(self, stages: list[Stage] = STAGES) -> None:
        self.stages = stages
        self.stats = PipelineStats()

    def run(
        self,
        grids: Any,
        times: Any,
        class_names: Any,
        config: Any,
        settings: Any,
        motion: Any = None,
        depth: Any = None,
        window: Any = None,
        sounds: Any = None,
        worldmap_config: Any = None,
        progress: Any = None,
        sensors: Any = None,
        lidar: Any = None,
        sensor_cutoff_t: Any = None,
        runner: Any = None,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """Per-frame hazards and the speech/tone event list (see ``run_collision`` for the arguments). ``ego.setup`` "causal" (v26.6.0)
        runs ``CausalRunner``; "whole" (and a config without the key) the whole-run setup."""
        if setup_mode(config, motion) == "causal":
            causal = CausalRunner(self.stages, **(runner or {}))
            self.stats = PipelineStats()
            res = causal.run(
                grids,
                times,
                class_names,
                config,
                settings,
                motion,
                depth,
                window,
                sounds,
                worldmap_config,
                progress,
                sensors,
                lidar,
                sensor_cutoff_t,
            )
            if causal.state is not None:
                self.stats.world_tracks_ms = list(causal.state.wtracks.ms)
                self.stats.map_ms = list(causal.state.map_ms)
            return res
        return self._run_whole(
            grids,
            times,
            class_names,
            config,
            settings,
            motion,
            depth,
            window,
            sounds,
            worldmap_config,
            progress,
            sensors,
            lidar,
        )

    def _run_whole(
        self,
        grids: Any,
        times: Any,
        class_names: Any,
        config: Any,
        settings: Any,
        motion: Any = None,
        depth: Any = None,
        window: Any = None,
        sounds: Any = None,
        worldmap_config: Any = None,
        progress: Any = None,
        sensors: Any = None,
        lidar: Any = None,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        self.stats = PipelineStats()
        s = setup(
            grids,
            times,
            class_names,
            config,
            settings,
            motion,
            depth,
            window,
            sounds,
            worldmap_config,
            progress,
            sensors,
            lidar,
        )

        for i in range(s.n):
            f = FrameState()
            f.i = i
            if s.progress is not None:
                s.progress(i, s.n)  # v26.2.10: the Lab's job reports (and may cancel by raising) between frames
            f.t = float(s.times[i])
            f.dt = max(0.0, f.t - s.prev_t)
            s.prev_t = f.t
            f.grid = s.grids[i]
            f.keyframe = keyframe.is_keyframe(s, i)  # v26.4.9: always True at keyframeEvery 1

            for st in self.stages:
                st.fn(s, f)

        result = finish(s)  # fills glue.LAST_WORLD_TRACKS_MS from s.wtracks.ms (the tools read it)
        self.stats.world_tracks_ms = list(s.wtracks.ms)
        self.stats.map_ms = list(s.map_ms)
        return result
