// node tests of the pure formatting of js/features/reference/format.js (v26.4.0).
import test from "node:test";
import assert from "node:assert/strict";
import { fmtNum, fmtPct, fmtInt, fmtDur, fmtBand, poseRows, mapRows, depthRows, metaLine, refState, canBuild } from "../../lab/static/js/features/reference/format.js";

const METRICS = {
  pose: { pathM: 123.456, durationS: 75, gpsRatio: 0.9876,
    labVsRef: { transErrM: 1.234, headingErrDeg: 4.56, speedRatio: 1.05, segments: 12 }, refVsGyro: { headingErrDeg: 3, segments: 7 } },
  map: { bands: [{ band: "0-5", objPrecision: 0.5, objRecall: 0.25, objIoU: 0.2, surfaceAgree: 0.9, labUnknownShare: 0.123, cells: 1500 },
    { band: "5-10", objPrecision: null, objRecall: null, objIoU: null, surfaceAgree: null, labUnknownShare: null, cells: null }] },
  depth: { bands: [{ band: "0-5", absRelMedian: 0.1234, absRelP90: 0.4, count: 99 }] },
};

test("scalar formatters", () => {
  assert.equal(fmtNum(1.2345), "1.23");
  assert.equal(fmtNum(1.2345, 1, " m"), "1.2 m");
  assert.equal(fmtNum(null), "–");
  assert.equal(fmtNum(undefined), "–");
  assert.equal(fmtNum(NaN), "–");
  assert.equal(fmtNum("3"), "–");
  assert.equal(fmtPct(0.456), "45.6%");
  assert.equal(fmtPct(0, 0), "0%");
  assert.equal(fmtPct(null), "–");
  assert.equal(fmtInt(12.6), "13");
  assert.equal(fmtInt(null), "–");
  assert.equal(fmtDur(75), "1:15");
  assert.equal(fmtDur(0), "0:00");
  assert.equal(fmtDur(-1), "–");
  assert.equal(fmtDur(null), "–");
  assert.equal(fmtBand("0-5"), "0-5 m");
  assert.equal(fmtBand("10+"), "10+");
  assert.equal(fmtBand(null), "–");
});

test("poseRows", () => {
  const r = poseRows(METRICS);
  assert.deepEqual(r[0], ["Path length", "123.5 m"]);
  assert.deepEqual(r[1], ["Duration", "1:15"]);
  assert.deepEqual(r[2], ["GPS / reference path", "0.99"]);
  assert.deepEqual(r[3], ["Lab vs ref: position error", "1.23 m"]);
  assert.deepEqual(r[4], ["Lab vs ref: heading error", "4.6°"]);
  assert.deepEqual(r[7], ["Ref vs gyro: heading error", "3.0°"]);
  assert.equal(r.length, 9);
});

test("poseRows with nulls", () => {
  const r = poseRows({ pose: { pathM: 5, durationS: null, gpsRatio: null, labVsRef: null, refVsGyro: null } });
  assert.deepEqual(r.map((x) => x[1]), ["5.0 m", "–", "–", "–", "–", "–", "–", "–", "–"]);
  assert.deepEqual(poseRows(null), []);
  assert.deepEqual(poseRows({}), []);
});

test("mapRows and depthRows", () => {
  assert.deepEqual(mapRows(METRICS)[0], ["0-5 m", "50.0%", "25.0%", "20.0%", "90.0%", "12.3%", "1500"]);
  assert.deepEqual(mapRows(METRICS)[1], ["5-10 m", "–", "–", "–", "–", "–", "–"]);
  assert.deepEqual(depthRows(METRICS), [["0-5 m", "0.123", "0.400", "99"]]);
  assert.deepEqual(mapRows({ map: null }), []);
  assert.deepEqual(depthRows(undefined), []);
});

test("metaLine and refState", () => {
  assert.equal(metaLine(null), "");
  assert.equal(metaLine({ version: "v26.4.0", builtAt: "2026-11-28T10:00:00Z", timings: { totalS: 42.04 } }), "reference v26.4.0 · 2026-11-28T10:00:00Z · 42.0 s");
  assert.equal(metaLine({ version: null, builtAt: null, timings: null }), "");
  assert.equal(refState(null), "none");
  assert.equal(refState({ status: "running" }), "running");
  assert.equal(refState({ status: "error" }), "error");
  assert.equal(refState({ status: "weird" }), "none");
});

test("canBuild", () => {
  const run = { id: "r", status: "done" };
  assert.equal(canBuild({ run, doc: null }), true);
  assert.equal(canBuild({ run: null }), false);
  assert.equal(canBuild({ run: { status: "running" } }), false);
  assert.equal(canBuild({ run, doc: { status: "running" } }), false);
  assert.equal(canBuild({ run, doc: { status: "error" } }), true);
  assert.equal(canBuild({ run, runs: [{ status: "done" }, { status: "queued" }] }), false);
  assert.equal(canBuild({ run, colls: [{ status: "running" }] }), false);
  assert.equal(canBuild({ run, colls: [{ status: "done" }] }), true);
});
