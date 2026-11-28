// Pure formatting of the offline reference (reference.json) for the Reference section. Any field may be null: shown as "–".
export const DASH = "–";

const num = (v) => typeof v === "number" && Number.isFinite(v);

/** Number with `digits` decimals and an optional unit suffix; null / NaN / non-numbers give "–". */
export function fmtNum(v, digits = 2, unit = "") {
  return num(v) ? `${v.toFixed(digits)}${unit}` : DASH;
}

/** A 0..1 share as a percentage ("0.456" -> "45.6%"). */
export function fmtPct(v, digits = 1) {
  return num(v) ? `${(v * 100).toFixed(digits)}%` : DASH;
}

/** An integer count ("1234" -> "1234"); anything else gives "–". */
export function fmtInt(v) {
  return num(v) ? String(Math.round(v)) : DASH;
}

/** Seconds as "m:ss" ("75" -> "1:15"). */
export function fmtDur(s) {
  if (!num(s) || s < 0) return DASH;
  const t = Math.round(s);
  return `${Math.floor(t / 60)}:${String(t % 60).padStart(2, "0")}`;
}

/** A distance band label "0-5" -> "0-5 m" (other labels pass through; null gives "–"). */
export function fmtBand(b) {
  return b == null || b === "" ? DASH : /^[\d.]+-[\d.]+$/.test(String(b)) ? `${b} m` : String(b);
}

/** Pose table: [label, value] rows. */
export function poseRows(metrics) {
  const p = metrics?.pose;
  if (!p) return [];
  const lr = p.labVsRef, rg = p.refVsGyro;
  return [
    ["Path length", fmtNum(p.pathM, 1, " m")],
    ["Duration", fmtDur(p.durationS)],
    ["GPS / reference path", fmtNum(p.gpsRatio, 2)],
    ["Lab vs ref: position error", fmtNum(lr?.transErrM, 2, " m")],
    ["Lab vs ref: heading error", fmtNum(lr?.headingErrDeg, 1, "°")],
    ["Lab vs ref: speed ratio", fmtNum(lr?.speedRatio, 2)],
    ["Lab vs ref: segments", fmtInt(lr?.segments)],
    ["Ref vs gyro: heading error", fmtNum(rg?.headingErrDeg, 1, "°")],
    ["Ref vs gyro: segments", fmtInt(rg?.segments)],
  ];
}

export const MAP_HEAD = ["Band", "Obj precision", "Obj recall", "Obj IoU", "Surface agree", "Lab unknown", "Cells"];
export const DEPTH_HEAD = ["Band", "Abs rel median", "Abs rel P90", "Count"];

/** Map table: one row of strings per distance band. */
export function mapRows(metrics) {
  return (metrics?.map?.bands ?? []).map((b) => [fmtBand(b.band), fmtPct(b.objPrecision), fmtPct(b.objRecall), fmtPct(b.objIoU),
    fmtPct(b.surfaceAgree), fmtPct(b.labUnknownShare), fmtInt(b.cells)]);
}

/** Depth table: one row of strings per distance band. */
export function depthRows(metrics) {
  return (metrics?.depth?.bands ?? []).map((b) => [fmtBand(b.band), fmtNum(b.absRelMedian, 3), fmtNum(b.absRelP90, 3), fmtInt(b.count)]);
}

/** One-line header: version, build time and the build's wall time when known. */
export function metaLine(doc) {
  if (!doc) return "";
  const total = doc.timings && typeof doc.timings === "object" ? doc.timings.totalS ?? doc.timings.total : null;
  return [doc.version ? `reference ${doc.version}` : null, doc.builtAt ?? null, num(total) ? `${total.toFixed(1)} s` : null].filter(Boolean).join(" · ");
}

/** What the section shows for a reference doc (or null = none built yet): "none" | "running" | "done" | "error" | "cancelled". */
export function refState(doc) {
  if (!doc) return "none";
  return ["running", "done", "error", "cancelled"].includes(doc.status) ? doc.status : "none";
}

/** Build is allowed when the run is done and nothing else (run, collision, reference job) is in flight. */
export function canBuild({ run, runs = [], colls = [], doc }) {
  if (!run || run.status !== "done") return false;
  if (refState(doc) === "running") return false;
  if (runs.some((r) => r.status === "queued" || r.status === "running")) return false;
  return !colls.some((c) => c.status === "running");
}
