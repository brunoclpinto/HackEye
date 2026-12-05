# features/reference

The offline reference of the open run (v26.4.0): `#secReference` in `#main` (above Compare). Build button, progress + Cancel while the job
runs, then the Pose table, the Map and Depth tables per distance band, and the PNG (click = full size). `format.js` holds the pure
formatting (`fmtNum`, `fmtPct`, `fmtInt`, `fmtDur`, `fmtBand`, `poseRows`, `mapRows`, `depthRows`, `metaLine`, `refState`, `canBuild`);
every null field renders as "–". Node tests: `tests/js/reference.test.mjs`; E2E (route-mocked, no GPU): `tests/e2e/test_reference.py`.

**API used:** `POST /api/runs/{id}/reference` (202 / 409 `{detail}`), `GET .../reference` (reference.json, 404 = none), `DELETE .../reference/job`,
`GET .../reference/png?v=<builtAt>`.
**Bus handled:** `render-runs` (emitted by collisions on every run / collision change; re-reads the open run and the Build gate). No new events.
**DOM wiring:** `#secReference`, `#refBuild`, `#refCancel`, `#refProgress`, `#refMsg`, `#refOut` (tables `.ref-pose`, `.ref-map`, `.ref-depth`; image `.ref-png`).
**State read:** `S.run`, `S.runs`, `S.colls`. Polls GET every 2 s only while `status == "running"`; stops when the section is gone or the run changed.
**Build is disabled** unless the run is done, no run is queued / running, no collision run is running, and no reference job runs.
