# features/references

The reference library (v26.4.1): `#secReferences` (collapsed `<details>`, between Reference and Compare). One table row per recording
with source size, path, GPS ratio, gait step (expected), heading °/10 s, Lab speed, anchored n/m and flag chips (`gps` / `gait` / `anchor`);
per row a verdict select (— / good / usable / bad), a bad-ranges input ("12-40, 300-320" in seconds), a note and Save (shows Saved, or the
parse / 422 `{detail}` message; an unparsable range sends no request). Clicking a row shows its PNG below the table.
`format.js` holds the pure helpers (`parseRanges`, `formatRanges`, `rowCells`, `fmtGait`, `gaitTitle`, `reviewBody`).
Node tests: `tests/js/references.test.mjs`; E2E (route-mocked): `tests/e2e/test_references.py`.

**API used:** `GET /api/references`, `GET /api/references/{rec}/png?v=<builtAt>`, `PUT /api/references/{rec}/review`.
**Bus:** none. **DOM wiring:** `#secReferences`, `#refsMsg`, `#refsOut` (table `.refs-table`), `#refsPng`. Loads on every open of the section.
