// v26.6.0: noCut continuations. `text` of a speech event is what was spoken; the optional `unspoken` string (and `merged: true`) is the
// appended part that the app does not say. The audio player speaks `text` only; the Lab lists show `unspoken` greyed after it.
import test from "node:test";
import assert from "node:assert/strict";
import { unspokenOf, unspokenSpan } from "../../lab/static/js/util/index.js";

// audio.js touches the browser at load (page log, listeners): minimal stubs, no real DOM.
globalThis.window = globalThis.window ?? { addEventListener() {}, removeEventListener() {} };
globalThis.location = globalThis.location ?? { href: "http://lab/" };
const setIntervalReal = globalThis.setInterval;
globalThis.setInterval = (fn, ms) => { const h = setIntervalReal(fn, ms); h.unref?.(); return h; };   // audio.js starts its log flusher at load
globalThis.addEventListener = globalThis.addEventListener ?? (() => {});
globalThis.document = globalThis.document ?? { getElementById: () => null, addEventListener() {} };
const { AudioEngine } = await import("../../lab/static/js/features/audio/audio.js");

test("the player hands only `text` to the speech queue, never `unspoken`", () => {
  const spoken = [];
  const fake = {
    lastT: 9.9,
    speech: [{ t: 10, text: "Pole at 12, 5 steps", role: "danger", unspoken: " then a curb at 1", merged: true }],
    speak: (text, rate, final, ev) => spoken.push({ text, ev }),
  };
  AudioEngine.prototype.maybeSpeak.call(fake, 10.1, 1, 0);
  assert.equal(spoken.length, 1);
  assert.equal(spoken[0].text, "Pole at 12, 5 steps");
  assert.ok(!spoken[0].text.includes("curb"));
});

test("unspokenOf: the string, or empty", () => {
  assert.equal(unspokenOf({ text: "a", unspoken: "b" }), "b");
  assert.equal(unspokenOf({ text: "a" }), "");
  assert.equal(unspokenOf({ text: "a", unspoken: null }), "");
  assert.equal(unspokenOf(null), "");
});

test("unspokenSpan: a greyed span with the noCut tooltip, null without unspoken", () => {
  const made = [];
  globalThis.document = { getElementById: () => null, addEventListener() {}, createElement: () => { const e = {}; made.push(e); return e; } };
  assert.equal(unspokenSpan({ text: "a" }), null);
  const sp = unspokenSpan({ text: "a", unspoken: "then b" });
  assert.equal(sp.className, "unspoken");
  assert.equal(sp.textContent, " then b");
  assert.equal(sp.title, "not spoken (noCut)");
});
