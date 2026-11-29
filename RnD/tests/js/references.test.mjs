// node tests of js/features/references/format.js (v26.4.1).
import test from "node:test";
import assert from "node:assert/strict";
import { parseRanges, formatRanges, rowCells, fmtGait, gaitTitle, reviewBody } from "../../lab/static/js/features/references/format.js";

test("parseRanges", () => {
  assert.deepEqual(parseRanges("12-40, 300-320"), [[12, 40], [300, 320]]);
  assert.deepEqual(parseRanges(" 1.5 - 2.5 "), [[1.5, 2.5]]);
  assert.deepEqual(parseRanges(""), []);
  assert.deepEqual(parseRanges(null), []);
  assert.throws(() => parseRanges("abc"), /Bad range "abc"/);
  assert.throws(() => parseRanges("40-12"), /start must be less/);
  assert.throws(() => parseRanges("5-5"), /start must be less/);
  assert.throws(() => parseRanges("1-2,"), /Bad range/);
  assert.throws(() => parseRanges("-3-4"), /Bad range/);
});

test("formatRanges round-trips", () => {
  assert.equal(formatRanges([[12, 40], [300, 320]]), "12-40, 300-320");
  assert.equal(formatRanges(null), "");
  assert.deepEqual(parseRanges(formatRanges([[1.5, 2]])), [[1.5, 2]]);
});

const ROW = {
  recording: "Chest-0002", source: { w: 1920, h: 1080 },
  pose: { pathM: 123.4, durationS: 75, gpsRatio: 0.884, refVsGyroDeg: 3.21, labSpeedRatio: 1.05 },
  gait: { cadenceHz: 1.8, walkingShare: 0.8, stepM: 0.71, expectedStepM: 0.75, ratio: 0.95, ok: true, impliedCameraHeightM: 1.3 },
  chain: { anchored: 5, windows: 7 }, flags: ["gps", "anchor"],
};

test("rowCells", () => {
  const c = rowCells(ROW);
  assert.equal(c.source, "1920×1080");
  assert.equal(c.path, "123 m");
  assert.equal(c.gps, "0.88");
  assert.equal(c.gait, "0.71 m (0.75)");
  assert.equal(c.heading, "3.2°");
  assert.equal(c.speed, "1.05");
  assert.equal(c.anchored, "5/7");
  assert.deepEqual(c.flags, ["gps", "anchor"]);
});

test("rowCells with missing data", () => {
  const c = rowCells({ recording: "X", gait: { ok: null, reason: "no steps" }, pose: {} });
  assert.equal(c.source, "–"); assert.equal(c.gait, "–"); assert.equal(c.anchored, "–"); assert.equal(c.gps, "–");
  assert.deepEqual(c.flags, []);
  assert.equal(rowCells(null).recording, "–");
});

test("gait helpers", () => {
  assert.equal(fmtGait({ ok: null, reason: "r" }), "–");
  assert.equal(gaitTitle({ ok: null, reason: "no steps" }), "no steps");
  assert.match(gaitTitle(ROW.gait), /implied camera height 1\.30 m/);
});

test("reviewBody", () => {
  assert.deepEqual(reviewBody("bad", "1-2", "n"), { verdict: "bad", badRanges: [[1, 2]], note: "n" });
  assert.deepEqual(reviewBody("", "", undefined), { verdict: null, badRanges: [], note: "" });
  assert.throws(() => reviewBody("good", "x", ""));
});
