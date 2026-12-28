// Pure helpers of the video HUD (v26.5.6): the extra ego lines of a phone run. Only the keys the frame carries are shown, so a frame
// without them gets no extra line (`depthScaleSource` is in every frame, but is only shown next to a phone key).

const n = (v, d) => (v == null || !Number.isFinite(v) ? null : v.toFixed(d));

/** HUD lines for the mobile ego keys of `e` (frame.ego); `walking` = hazards settings.walkingFrame (shiftsS) or null. [] for a frame without them. */
export function egoExtraLines(e, walking = null) {
  if (!e) return [];
  const out = [];
  const psi = n(e.walkYawDeg, 1);
  if (psi) {
    out.push(`walking  ψw ${e.walkYawDeg > 0 ? "+" : ""}${psi}°${e.walkYawSource ? ` (${e.walkYawSource})` : ""}`);
    const sh = walking?.shiftsS;
    if (Array.isArray(sh) && sh.length) out.push(`FOE shifts  ${sh.map((s) => `${Math.round(s)} s`).join(", ")}`);
  }
  const gv = n(e.groundVisibleFromM, 1);
  if (gv) out.push(`ground visible from  ${gv} m`);
  const ch = n(e.cameraHeightM, 2);
  if (ch) out.push(`camera height  ${ch} m${e.cameraHeightSource ? ` (${e.cameraHeightSource})` : ""}`);
  const mobile = out.length > 0 || e.walkYawDeg != null || e.groundVisibleFromM != null || e.cameraHeightM != null;
  if (mobile && e.depthScaleSource != null) out.push(`depth scale  ${e.depthScaleSource}`);
  return out;
}
