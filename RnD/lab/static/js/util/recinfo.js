// Pure helpers of the library list (v26.5.0): what a recording says about its device, source, LiDAR and part of a session.

const SOURCE_LABEL = { iphone: "iPhone", android: "Android", meta: "Meta glasses", video: "video file" };

const MOBILE = new Set(["iphone", "meta", "android"]);

/** "iPhone 12 Pro Max · iPhone · LiDAR yes" (device only when the header names one; Android adds the depth sensor; no LiDAR note for a plain video). */
export function deviceLine(r) {
  const parts = [];
  if (r.device) parts.push(r.device);
  parts.push(SOURCE_LABEL[r.source] ?? r.source ?? "video file");
  if (r.source === "android" && r.depthSensor) parts.push(`depth ${r.depthSensor}`);   // v26.5.6: the header's depth sensor (tof, arcore, ...)
  if (MOBILE.has(r.source)) parts.push(`LiDAR ${r.lidar ? "yes" : "no"}`);
  if (r.depthSensor === "arkit") parts.push("ARKit");                                      // HKA26.2: the header's depth.sensor
  if (r.timings || r.live) parts.push(`app ${[r.live && "live", r.timings && "timings"].filter(Boolean).join(" + ")}`);
  return parts.join(" · ");
}

/** The part chain of a recording: {text: "part 2 of 3", prevId, nextId, partial} or null when it is not a part of a session. */
export function partInfo(r) {
  const seg = r.segment;
  if (!seg || !seg.part) return null;
  const total = seg.total ?? seg.count ?? seg.part;
  return {
    text: `part ${seg.part} of ${total}${seg.partial ? " (earlier parts not in the library)" : ""}`,
    prevId: seg.prevId ?? null,
    nextId: seg.nextId ?? null,
    partial: !!seg.partial,
  };
}

/** The settings keys the header gave, as a Set (the form shows "from recording" next to them). */
export const fromRecordingKeys = (s) => new Set(Array.isArray(s?.fromRecording) ? s.fromRecording : []);

/** v26.7.1: whether a recording may be picked in the library. The API's `parity` is true only with the full parity records of app 26.5+
 *  (a timings `runner` line and a stage record whose frame lines carry `lidar`). Returns {ok, reason}: a recording without the flag
 *  (an older server) stays selectable. */
export function selectable(r) {
  if (r?.parity === false) return { ok: false, reason: r.parityReason || "before app 26.5: no parity records (training / scenarios only)" };
  return { ok: true, reason: "" };
}
