// node tests of the v26.5.13 traffic-layer helpers of js/features/worldmap/worldmap.js.
import test from "node:test";
import assert from "node:assert/strict";
import { trafficColor, trafficEdgeSegments, trafficLine } from "../../lab/static/js/features/worldmap/worldmap.js";

const NONE = 15 << 2;   // no strip

test("trafficColor: a colour per dominant family, stronger inside a strip, nothing where no traffic was seen", () => {
  assert.equal(trafficColor(NONE), null);
  assert.deepEqual(trafficColor(1 | NONE), [40, 200, 190, 90]);
  assert.deepEqual(trafficColor(2 | (3 << 2)), [255, 170, 30, 170]);
  assert.deepEqual(trafficColor(3 | (0 << 2) | (1 << 6)), [235, 70, 190, 170]);
});

test("trafficEdgeSegments: the outline of the cells whose surface was replaced", () => {
  const g = new Uint8Array(16).fill(NONE);
  g[1 * 4 + 1] = NONE | (1 << 6);
  assert.deepEqual(trafficEdgeSegments(g, 4), [[2, 1, 2, 2], [1, 1, 1, 2], [1, 2, 2, 2], [1, 1, 2, 1]]);
  g[1 * 4 + 2] = NONE | (1 << 6);
  assert.equal(trafficEdgeSegments(g, 4).length, 6);      // two neighbours: the shared edge is not drawn
  assert.deepEqual(trafficEdgeSegments(new Uint8Array(16).fill(NONE), 4), []);
});

test("trafficLine: 'inferred: sidewalk (people 14, bikes 2)' and its variants", () => {
  const name = (id) => ({ 16: "flat sidewalk", 7: "flat bike-lane" })[id] ?? `class ${id}`;
  assert.equal(trafficLine(null, name), null);
  assert.equal(trafficLine({ family: 0, replaced: false, strip: null }, name), null);
  assert.equal(trafficLine({ family: 1, replaced: false, strip: null }, name), "traffic: people seen here (no strip)");
  assert.equal(trafficLine({ family: 1, replaced: true, strip: { people: 14, bikes: 2, vehicles: 0, classId: 16, seconds: 40 } }, name), "inferred: sidewalk (people 14, bikes 2)");
  assert.equal(trafficLine({ family: 2, replaced: false, strip: { people: 0, bikes: 5, vehicles: 1, classId: 7, seconds: 9 } }, name), "strip (segmentation kept): bike-lane (bikes 5, vehicles 1)");
});
