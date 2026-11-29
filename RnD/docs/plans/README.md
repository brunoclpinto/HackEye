# Plans

One approved plan per version, saved at commit time as `v<version>.md`. Plans before v26.1.7 weren't kept as files; their content is summarised in [`../DECISIONS.md`](../DECISIONS.md) and the commit messages.

- **Milestone v26.4 (learned pipeline, in progress; v26.4.0 offline reference done 2026-11-28; [`v26.4.1`](v26.4.1.md) reference library, gait check and review done 2026-11-29; [`v26.4.2`](v26.4.2.md) perception student (seg + metric depth, one network, INT8 Core ML) done 2026-11-29):** [`v26.4.md`](v26.4.md): chain of models (offline reference → merged perception → position → bird's-eye → tracking → decision) distilled into one on-phone network; goal is lower phone running cost; the model owns all output eventually, rules as a temporary overlay.
- **Milestone v26.2 (navigation map):** [`v26.2.md`](v26.2.md) holds the evaluation (world map vs learned model), the roadmap, and the **current status, open issues and next steps**. Versions: [`v26.2.0`](v26.2.0.md), [`v26.2.1`](v26.2.1.md), [`v26.2.2`](v26.2.2.md), [`v26.2.3`](v26.2.3.md), [`v26.2.4`](v26.2.4.md) and its follow-up [notes box](v26.2.4-followup-notes.md), [`v26.2.5`](v26.2.5.md), [`v26.2.6`](v26.2.6.md), [`v26.2.7`](v26.2.7.md), [`v26.2.8`](v26.2.8.md), [`v26.2.9`](v26.2.9.md) (world tracks in shadow mode), [`v26.2.10`](v26.2.10.md) (map keeps facts only, people split, collision jobs, runs as groups, selectable items).
- **Milestone v26.1 (collision detection, merged to `main`):** [`v26.1.7`](v26.1.7.md) … [`v26.1.16`](v26.1.16.md) and their follow-ups.

Each plan starts with a `Status:` line (requested / approved / shipped + commit) and names the worker (Sonnet) and the planner/reviewer (Opus).
