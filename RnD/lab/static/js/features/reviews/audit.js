// Pure helpers of the audit labels in the review list (v26.5.6): index the rows of GET /api/runs/<id>/collisions/<cid>/audit,
// find the row of an event, the badge text / tooltip and the filter. The labels are real | wrong | phantom | beside | unknown | surface.

export const CLASSES = ["real", "wrong", "phantom", "beside", "unknown", "surface"];
export const SUSPECT = new Set(["phantom", "wrong", "beside", "unknown"]);
export const FILTERS = [
  ["all", "All events"],
  ["suspect", "Suspect (phantom, wrong, beside, unknown)"],
  ...CLASSES.map((c) => [c, c]),
];
const WORDS = {
  real: "real", wrong: "wrong distance", phantom: "phantom", beside: "beside the path", unknown: "unknown", surface: "surface",
};
const BASIS = { lidar: "checked against LiDAR", "lidar-free": "LiDAR sees free space at its base", track: "track and lane tests only" };
const t3 = (t) => (+t).toFixed(3);

/** The audit document as an index: {lidar, map: "type|t" -> rows[]}; null for a missing document. */
export function indexAudit(doc) {
  if (!doc || !Array.isArray(doc.rows)) return null;
  const map = new Map();
  for (const r of doc.rows) {
    const k = `${r.type}|${t3(r.t)}`;
    if (!map.has(k)) map.set(k, []);
    map.get(k).push(r);
  }
  return { lidar: doc.lidar !== false, map, speech: doc.speech ?? null, beeps: doc.beeps ?? null };
}

/** The audit row of a speech / beeps event (time match to 1 ms; the text too for speech), or null. */
export function auditRow(idx, ev) {
  if (!idx || !ev) return null;
  for (const dt of [0, -0.001, 0.001]) {
    const rows = idx.map.get(`${ev.type}|${t3(ev.t + dt)}`);
    if (!rows) continue;
    const hit = ev.type === "speech" ? rows.find((r) => r.text === ev.text) : rows[0];
    if (hit) return hit;
  }
  return null;
}

/** {cls, text, title} of the badge for a row. Without LiDAR the badge says so ("phantom · no LiDAR"). */
export function badgeInfo(row, lidar = true) {
  const cls = row.cls;
  const basis = row.basis ?? (cls === "surface" ? null : "track");
  const bits = [WORDS[cls] ?? cls];
  if (basis) bits.push(lidar ? BASIS[basis] ?? basis : "no LiDAR on this recording: track and lane tests only");
  if (row.d != null) bits.push(`said ${row.d} m`);
  if (row.zMed != null) bits.push(`LiDAR ${row.zMed} m${row.err != null ? ` (error ${row.err > 0 ? "+" : ""}${row.err} m)` : ""}`);
  if (row.track != null) bits.push(row.track ? "confirmed track" : "short or no track");
  if (row.inLane === false) bits.push("outside the lane");
  const text = !lidar && cls !== "surface" ? `${cls} · no LiDAR` : cls;
  return { cls, text, title: bits.join("; ") };
}

/** Does a row pass the filter ("all" | "suspect" | a class)? Rows the audit did not label (null) pass only "all". */
export function passes(row, filter) {
  if (!filter || filter === "all") return true;
  if (!row) return false;
  return filter === "suspect" ? SUSPECT.has(row.cls) : row.cls === filter;
}

/** "speech 12 real · 3 wrong · ..." for the summary line; zero classes are left out. */
export function summaryText(idx) {
  if (!idx) return "";
  const part = (name, t) => (t ? `${name}: ${CLASSES.filter((c) => t[c]).map((c) => `${t[c]} ${c}`).join(" · ") || "none"}` : "");
  const s = [part("speech", idx.speech), part("beeps", idx.beeps)].filter(Boolean).join("  |  ");
  return idx.lidar ? s : `${s}  (no LiDAR: track and lane tests only)`;
}
