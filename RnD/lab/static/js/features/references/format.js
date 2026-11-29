// Pure helpers of the References section (v26.4.1): row formatting and the bad-ranges text <-> [[s,e],...] conversion.
export const DASH = "–";
const isNum = (v) => typeof v === "number" && Number.isFinite(v);
const fmtNum = (v, d = 2, unit = "") => (isNum(v) ? `${v.toFixed(d)}${unit}` : DASH);
const fmtInt = (v) => (isNum(v) ? String(Math.round(v)) : DASH);
const fmtPct = (v, d = 1) => (isNum(v) ? `${(v * 100).toFixed(d)}%` : DASH);

export const VERDICTS = ["good", "usable", "bad"];
export const HEAD = ["Recording", "Source", "Path", "GPS", "Gait step (expected)", "Heading °/10 s", "Lab speed", "Anchored", "Flags"];

/** "12-40, 300-320" -> [[12,40],[300,320]]; empty -> []. Throws Error(message) on anything else, start >= end or negative values. */
export function parseRanges(text) {
  const s = String(text ?? "").trim();
  if (!s) return [];
  return s.split(",").map((part) => {
    const p = part.trim();
    const m = /^(\d+(?:\.\d+)?)\s*-\s*(\d+(?:\.\d+)?)$/.exec(p);
    if (!m) throw new Error(`Bad range "${p}": use start-end in seconds, e.g. 12-40, 300-320`);
    const a = Number(m[1]), b = Number(m[2]);
    if (a >= b) throw new Error(`Bad range "${p}": start must be less than end`);
    return [a, b];
  });
}

/** [[12,40],[300,320]] -> "12-40, 300-320". */
export function formatRanges(ranges) {
  return (ranges ?? []).map(([a, b]) => `${a}-${b}`).join(", ");
}

/** Gait cell: "0.71 m (0.75)" or "–" (reason in the title via gaitTitle). */
export function fmtGait(g) {
  if (!g || g.ok == null || typeof g.stepM !== "number") return DASH;
  return `${fmtNum(g.stepM, 2, " m")} (${fmtNum(g.expectedStepM, 2)})`;
}

export function gaitTitle(g) {
  if (!g) return "";
  if (g.ok == null) return g.reason ?? "";
  const h = typeof g.impliedCameraHeightM === "number" ? `, implied camera height ${g.impliedCameraHeightM.toFixed(2)} m` : "";
  return `cadence ${fmtNum(g.cadenceHz, 2, " Hz")}, walking ${fmtPct(g.walkingShare, 0)}, ratio ${fmtNum(g.ratio, 2)}${h}`;
}

/** One table row as display strings (the flags stay an array of names). */
export function rowCells(r) {
  const src = r?.source;
  const pose = r?.pose ?? {};
  const ch = r?.chain;
  return {
    recording: r?.recording ?? DASH,
    source: src && src.w && src.h ? `${src.w}×${src.h}` : DASH,
    path: fmtNum(pose.pathM, 0, " m"),
    gps: fmtNum(pose.gpsRatio, 2),
    gait: fmtGait(r?.gait),
    heading: fmtNum(pose.refVsGyroDeg, 1, "°"),
    speed: fmtNum(pose.labSpeedRatio, 2),
    anchored: ch ? `${fmtInt(ch.anchored)}/${fmtInt(ch.windows)}` : DASH,
    flags: Array.isArray(r?.flags) ? r.flags : [],
  };
}

/** The review body for PUT: verdict "" -> null. Throws (from parseRanges) on a bad ranges text. */
export function reviewBody(verdict, rangesText, note) {
  return { verdict: VERDICTS.includes(verdict) ? verdict : null, badRanges: parseRanges(rangesText), note: String(note ?? "") };
}
