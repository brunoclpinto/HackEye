// node tests of util/recinfo.js (v26.5.0): the device line, the part chain and the "from recording" keys.
import test from "node:test";
import assert from "node:assert/strict";
import { deviceLine, partInfo, fromRecordingKeys } from "../../lab/static/js/util/recinfo.js";

test("deviceLine", () => {
  assert.equal(deviceLine({ device: "iPhone 12 Pro Max", source: "iphone", lidar: "/m/x.lidar.bin" }), "iPhone 12 Pro Max · iPhone · LiDAR yes");
  assert.equal(deviceLine({ device: "iPhone 12", source: "iphone", lidar: null }), "iPhone 12 · iPhone · LiDAR no");
  assert.equal(deviceLine({ source: "video" }), "video file");
  assert.equal(deviceLine({ source: "meta", lidar: null }), "Meta glasses · LiDAR no");
  assert.equal(deviceLine({}), "video file");
  assert.equal(deviceLine({ device: "Pixel 8", source: "android", depthSensor: "tof", lidar: "/m/x.depth.bin" }), "Pixel 8 · Android · depth tof · LiDAR yes");
  assert.equal(deviceLine({ source: "android", lidar: null }), "Android · LiDAR no");
  assert.equal(deviceLine({ device: "iPhone 12", source: "iphone", lidar: "/m/x.lidar.bin", depthSensor: "arkit", live: "/m/x.live.jsonl", timings: "/m/x.timings.jsonl" }), "iPhone 12 · iPhone · LiDAR yes · ARKit · app live + timings");
  assert.equal(deviceLine({ source: "iphone", lidar: null, timings: "/m/x.timings.jsonl", live: null }), "iPhone · LiDAR no · app timings");
});

test("partInfo", () => {
  assert.equal(partInfo({ segment: null }), null);
  assert.deepEqual(partInfo({ segment: { part: 2, total: 3, prevId: "a", nextId: "c", partial: false } }), { text: "part 2 of 3", prevId: "a", nextId: "c", partial: false });
  assert.equal(partInfo({ segment: { part: 2, total: 2, prevId: null, partial: true } }).text, "part 2 of 2 (earlier parts not in the library)");
});

test("fromRecordingKeys", () => {
  assert.deepEqual([...fromRecordingKeys({ fromRecording: ["hfovDeg"] })], ["hfovDeg"]);
  assert.equal(fromRecordingKeys({}).size, 0);
  assert.equal(fromRecordingKeys(null).size, 0);
});

import { selectable } from "../../lab/static/js/util/recinfo.js";

test("selectable: only a recording with the full parity records can be picked (v26.7.1)", () => {
  assert.deepEqual(selectable({ parity: true }), { ok: true, reason: "" });
  assert.deepEqual(selectable({}), { ok: true, reason: "" });   // an older server without the flag
  const off = selectable({ parity: false, parityReason: "before app 26.5: no parity records (training / scenarios only)" });
  assert.equal(off.ok, false);
  assert.match(off.reason, /before app 26\.5/);
  assert.equal(selectable({ parity: false }).ok, false);
});
