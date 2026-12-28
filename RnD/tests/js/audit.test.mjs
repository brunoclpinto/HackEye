// node tests of features/reviews/audit.js and util/ego.js (v26.5.6): audit badges, filter, row matching, the phone ego HUD lines.
import test from "node:test";
import assert from "node:assert/strict";
import { indexAudit, auditRow, badgeInfo, passes, summaryText, FILTERS } from "../../lab/static/js/features/reviews/audit.js";
import { egoExtraLines } from "../../lab/static/js/util/ego.js";
import { collTags } from "../../lab/static/js/features/collisions/summary.js";

const DOC = {
  lidar: true,
  speech: { total: 3, real: 1, wrong: 1, phantom: 0, beside: 0, unknown: 0, surface: 1 },
  beeps: { total: 1, real: 0, wrong: 0, phantom: 1, beside: 0, unknown: 0, surface: 0 },
  rows: [
    { type: "speech", t: 1.234, text: "person ahead", cls: "real", basis: "lidar", d: 2, zMed: 2.1, err: -0.1, track: true, inLane: true },
    { type: "speech", t: 5, text: "pole close", cls: "wrong", basis: "lidar", d: 1, zMed: 2, err: -1, track: true },
    { type: "speech", t: 5, text: "crosswalk", cls: "surface" },
    { type: "beeps", t: 9.5, tEnd: 11, text: "beeps", cls: "phantom", basis: "track", track: false },
  ],
};

test("auditRow matches by type and time, speech also by text", () => {
  const idx = indexAudit(DOC);
  assert.equal(auditRow(idx, { type: "speech", t: 1.234, text: "person ahead" }).cls, "real");
  assert.equal(auditRow(idx, { type: "speech", t: 1.2344, text: "person ahead" }).cls, "real");   // rounded to 1 ms
  assert.equal(auditRow(idx, { type: "speech", t: 5, text: "crosswalk" }).cls, "surface");        // two rows at 5.000: text decides
  assert.equal(auditRow(idx, { type: "speech", t: 5, text: "pole close" }).cls, "wrong");
  assert.equal(auditRow(idx, { type: "speech", t: 5, text: "other" }), null);
  assert.equal(auditRow(idx, { type: "beeps", t: 9.5, text: "x" }).cls, "phantom");
  assert.equal(auditRow(null, { type: "speech", t: 1, text: "a" }), null);
  assert.equal(indexAudit(null), null);
});

test("badgeInfo says when there is no LiDAR", () => {
  const idx = indexAudit(DOC);
  const b = badgeInfo(auditRow(idx, { type: "speech", t: 5, text: "pole close" }), true);
  assert.equal(b.text, "wrong");
  assert.match(b.title, /wrong distance.*checked against LiDAR.*said 1 m.*LiDAR 2 m \(error -1 m\)/);
  const n = badgeInfo({ cls: "phantom", basis: "track", track: false }, false);
  assert.equal(n.text, "phantom · no LiDAR");
  assert.match(n.title, /no LiDAR on this recording/);
  assert.equal(badgeInfo({ cls: "surface" }, false).text, "surface");
});

test("passes: all / suspect / one class; unlabelled rows only pass all", () => {
  const rows = DOC.rows;
  assert.deepEqual(rows.map((r) => passes(r, "suspect")), [false, true, false, true]);
  assert.deepEqual(rows.map((r) => passes(r, "real")), [true, false, false, false]);
  assert.equal(passes(null, "all"), true);
  assert.equal(passes(null, "suspect"), false);
  assert.equal(FILTERS[0][0], "all");
  assert.equal(FILTERS[1][0], "suspect");
  assert.equal(FILTERS.length, 8);
});

test("summaryText", () => {
  assert.equal(summaryText(indexAudit(DOC)), "speech: 1 real · 1 wrong · 1 surface  |  beeps: 1 phantom");
  assert.match(summaryText(indexAudit({ ...DOC, lidar: false })), /no LiDAR: track and lane tests only/);
  assert.equal(summaryText(null), "");
});

test("egoExtraLines: only the keys present, a frame without them stays empty", () => {
  assert.deepEqual(egoExtraLines(null), []);
  assert.deepEqual(egoExtraLines({ speedMps: 1, depthScaleSource: "gait" }), []);   // a frame carries depthScaleSource too
  const e = { walkYawDeg: -3.25, walkYawSource: "foe", groundVisibleFromM: 2.4, cameraHeightM: 1.317, cameraHeightSource: "lidar", depthScaleSource: "lidar" };
  assert.deepEqual(egoExtraLines(e, { shiftsS: [120.4, 480] }), [
    "walking  ψw -3.3° (foe)", "FOE shifts  120 s, 480 s", "ground visible from  2.4 m", "camera height  1.32 m (lidar)", "depth scale  lidar",
  ]);
  assert.deepEqual(egoExtraLines({ groundVisibleFromM: 2.4, depthScaleSource: "none" }), ["ground visible from  2.4 m", "depth scale  none"]);
});

test("the walking-frame override is tagged on the collision row", () => {
  assert.deepEqual(collTags({ overrides: { collision: { "ego.walkingFrame": "foe" } } }).map((t) => t.text), ["walking foe"]);
});
