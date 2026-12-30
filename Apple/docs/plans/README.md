# Plans

One approved plan per version, saved as `v<version>.md`, following the Lab's approach (`RnD/docs/plans/`). Results and the decisions behind them go into [`../DECISIONS.md`](../DECISIONS.md).

- **HKA26.1-d4-timing** ([plan](HKA26.1-d4-timing.md)): A14 timing of the HKM26.1 depth candidates, benchmark only. Run 1 (untrained candidates, half resolution) and run 2 (trained HKM26.1.5 FastViT at 640x352 / 960x544 / 1280x736) done 2026-12-21; results: [`../../memory/a14_depth_candidates.md`](../../memory/a14_depth_candidates.md). Squash-merged into HKL26.5 (3977231), branch deleted.
- **HKA26.1-da2-removal** ([plan](HKA26.1-da2-removal.md)): Xcode prompt that removes the DA2 benchmark reference (DA2 retired 2026-12-22, HackEye v26.5.21). Pending the user's Xcode session.
- **HKA26.2** ([plan](HKA26.2.md)): the Lab default workflow ported to Swift (golden-tested) and run live on the phone with audio, ARKit recording and sidecars. X0-X9 done 2026-12-27 (walks recorded); open: a listening walk with the ARKit pose, and the cost of the series refresh. Squashed into `main` as 21d8012 (2026-12-27), branch deleted.
- **HKA26.3** ([plan](HKA26.3.md)): the app side of Lab HKL26.6: portrait crash fix, ARKit and live guidance always on, Settings tab, v26.6.11 port, stage and resources records, run metrics, and four exact CPU cuts (26.3.0-26.3.16). Squashed into `main` 2026-12-29; device walks E2/E4-E7 and the Lab steps carry over to HKA26.4.
- **HKA26.4** ([pre-plan](HKA26.4.md)): processing capacity on the phone: drop dead cadence work, overlap the history refresh with the models, world map across cores, incremental history, optical flow on the GPU. Status: pre-plan.
- **HKA26.5** ([plan](HKA26.5.md)): parity records for the Lab (the analysed frame's LiDAR in the stage record, a timings `runner` line, per-frame `sensorCut`, a stage writer without drops) and the golden gate on Lab v26.7.0 through `LiveRunner`. Status: approved 2026-12-30, on branch `HKL26.7`.
- **Milestone v26.1 (rebuild on the Lab's specs, branch `HK26.1`):** v26.1 cleanup (no plan file; see DECISIONS), [`v26.1.1`](v26.1.1.md) capture feed for Lab recordings (built and device-tested indoors 2026-11-30; outdoor walk next).

Every plan carries the **Xcode implementation rules** (user, 2026-12-30; see `../../memory/MEMORY.md`): full development with light simulator testing; the whole plan in one go, stopping only for a real blocker; full test and deep corrections on the device at the end, after asking the user.

Each plan starts with a `Status:` line (requested / approved / done + commit) and names the workers (Sonnet / Haiku) and the planner/reviewer (Opus).

**Branches from now on** (2026-12-08): `HKA<YY>.<major>` (HackEye Apple), see the project prefixes in [`RnD/docs/DECISIONS.md`](../../../RnD/docs/DECISIONS.md) "How we work". The closed v26.1 branch was `HK26.1` (deleted after merge).
