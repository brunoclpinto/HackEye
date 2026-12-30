# features/appsidecars

The HackEye app's sidecars in the Lab (HKA26.2 L2, v26.5.22): two collapsible panels in `#main`, after "Compare collision runs".

- **`#secApp` "App vs Lab (live)"**: shown for a recording with `rec.live` (`.live.jsonl`) or `rec.timings`. `GET /api/runs/{run}/collisions/{cid}/compare-app` for the loaded run and collision run: summary line `#appSummary` (counts + median audio latency), lists `#appChanged`, `#appOnlyApp`, `#appOnlyLab`, `#appSame`; a row click seeks. App rows carry ✓ ✗ ⊘ (`.app-v`): the existing verdict flow, POST / PUT / DELETE on the recording's reviews with `source: "app"` (the Reviews panel does not show them). `#appAnalyse` ("Analyse app frames", only with `rec.timings`) emits `analyse-app-frames`: `runs.js` starts a run with `frameTimesFrom` = the timings sidecar and the current default settings.
- **`#secCost` "Cost (app timings)"**: shown for a recording with `rec.timings`. `GET /api/recordings/{id}/timings`: `#costSummary`, table `#costTable` (rows `data-stage`: p50 / p90 / mean / max in ms, plus total, queue, motion), `#costTop` (5 largest means), sparkline `#costFps` (fps per 1 s bin, a click seeks), `#costThermal` (state changes).

**Bus handled:** `render-app-panels` (recording selected / list refreshed), `render-compare` (run or collision run changed). **Bus emitted:** `seek`, `analyse-app-frames`, `analyse-phone-grids` (v26.7.1: `#phoneAnalyse` "Analyse phone grids", only with `rec.timings` and `rec.stages`: `runs.js` posts `source: "phone"`, a run on the phone's own grids from its stage record, no model).
**DOM wiring:** `#secApp`, `#appOut`, `#appMsg`, `#appAnalyse`, `#secCost`, `#costOut`, `#costMsg`. **State read:** `S.rec`, `S.run`, `S.cid`.
