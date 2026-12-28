// Settings: the per-recording settings form, its placeholders, and the Config overrides (text + dotted-key controls).
import { $ } from "../../util/index.js";
import { markDefault } from "../../util/ui.js";
import { api } from "../../api.js";
import { on, emit } from "../../bus.js";
import { S } from "../../state.js";
import { fromRecordingKeys } from "../../util/recinfo.js";

/** Fills the Camera location select and the height placeholder (the name is kept: bootstrap calls it). The mount and HFOV/lens are not form inputs any more. */
export function fillMountSelect() {
  const loc = $("#locSel");
  loc.replaceChildren(new Option("Default camera", ""));
  for (const [k, v] of Object.entries(S.config?.body?.cameraLocations ?? {})) loc.add(new Option(v.label ?? k, k));
  const dh = S.config?.body?.defaultUserHeightM;
  $("#userHeightInput").placeholder = dh != null ? `${dh} (default)` : "default";
  updateSettingPlaceholders();
}

/** The #bodyHint line: the resolved, read-only values (lens, HFOV, camera height, step, horizon, side offset) from the server's
 *  resolved block. Shown whenever S.settings.resolved exists; it says "save to refresh" while the camera location in the form differs from the saved one. */
function updateSettingPlaceholders() {
  const r = S.settings?.resolved;
  const s0 = S.settings;
  const hint = $("#bodyHint");
  hint.hidden = !r;
  if (!r) { hint.textContent = ""; return; }
  const fmt = (v) => (v == null ? null : Math.round(v * 1000) / 1000);
  const stale = (r.cameraLocation ?? "") !== $("#locSel").value;
  const expert = [s0?.cameraHeightM != null ? `camera height ${fmt(s0.cameraHeightM)} m` : null, s0?.stepLengthM != null ? `step ${fmt(s0.stepLengthM)} m` : null].filter(Boolean);
  hint.textContent =
    `Camera ${fmt(r.cameraHeightM)} m high, step about ${fmt(r.stepLengthM)} m (a GPS-measured step replaces it), horizon ${fmt(r.horizon)}, side offset ${fmt(r.lateralOffsetM)} m` +
    (stale ? " (save to refresh)" : "") + "." +
    (expert.length ? ` Expert override from the API: ${expert.join(", ")}.` : "") +
    (r.imuMissing ? " This recording carries no IMU (no gyroscope / accelerometer): it cannot be analysed." : "") +
    (r.lensMissing
      ? " This recording carries no lens information (no header field of view / frame K): it cannot be analysed."
      : ` HFOV ${fmt(r.hfovDeg)} deg (read-only, from the recording header or the lens K).`);
}

async function loadSettings() {
  try { S.settings = await api(`/api/recordings/${encodeURIComponent(S.rec.id)}/settings`); } catch { return; }
  applySettingsToForm();
}
function applySettingsToForm() {
  const s = S.settings;
  if (!s) return;
  $("#userHeightInput").value = s.userHeightM ?? "";
  $("#locSel").value = s.cameraLocation ?? "";
  $("#sideSel").value = s.cameraSide ?? "center";
  $("#orientSel").value = s.orientation ?? "landscape";
  emit("label-resolutions");
  $("#distSel").value = s.distanceSource ?? "depth";
  $("#objDistSel").value = s.objectDistance ?? "depth";
  $("#horizonSel").value = String(s.useHorizon ?? true);
  syncObjDist();
  updateSettingPlaceholders();
  markFromRecording(s);
}

/** v26.5.0: "from recording" next to the fields whose value is the one the recording's header gives. */
const FROM_REC_FIELDS = { userHeightM: "#userHeightInput", cameraSide: "#sideSel", cameraLocation: "#locSel", orientation: "#orientSel" };
function markFromRecording(s) {
  const keys = fromRecordingKeys(s);
  for (const [key, sel] of Object.entries(FROM_REC_FIELDS)) {
    const label = $(sel)?.closest("label");
    if (!label) continue;
    let tag = label.querySelector(".from-rec");
    if (!keys.has(key)) { tag?.remove(); continue; }
    if (!tag) {
      tag = document.createElement("span");
      tag.className = "from-rec hint";
      tag.textContent = " from recording";
      tag.title = "The value in this recording's header (mount, lens K, orientation). Change it to override.";
      label.append(tag);
    }
  }
}
/** v26.2.11: ground-contact / ground+depth need the horizon: with it off they are greyed out (hint shown) and a selected one falls back to depth. */
function syncObjDist() {
  const off = $("#horizonSel").value === "false", sel = $("#objDistSel");
  for (const o of sel.options) o.disabled = off && o.value !== "depth";
  if (off && sel.value !== "depth") sel.value = "depth";
  $("#objDistHint").hidden = !off;
}

/** The dotted-key controls of the re-run form: {key: value} for every control whose value differs from the shipped config default. */
const OV_VALUES = { on: true, off: false };
export function ovDefaults() {
  for (const el of document.querySelectorAll("select[data-key]")) {
    let v = el.dataset.key.split(".").reduce((o, k) => o?.[k], S.config ?? {});
    if (typeof v === "boolean") v = v ? "on" : "off";
    if (v != null && [...el.options].some((o) => o.value === v)) { el.dataset.default = v; el.value = v; markDefault(el, v); }
    else delete el.dataset.default;
  }
}
function overrideControls() {
  const out = {};
  for (const el of document.querySelectorAll("select[data-key]")) if (el.value !== el.dataset.default) out[el.dataset.key] = el.value in OV_VALUES ? OV_VALUES[el.value] : el.value;
  return out;
}
function settingsFromForm() {
  const num = (id) => { const v = $(id).value.trim(); return v === "" ? null : Number(v); };
  return {
    // not form inputs any more (v26.5.15): the stored values go back unchanged
    mount: S.settings?.mount ?? S.config?.defaultCamera?.mount,
    userHeightM: num("#userHeightInput"),
    cameraLocation: $("#locSel").value || null,
    cameraSide: $("#sideSel").value,
    orientation: $("#orientSel").value,
    // v26.5.12: the typed camera height / step length left the form; stored expert overrides (fixtures) are kept as they are
    cameraHeightM: S.settings?.cameraHeightM ?? null,
    stepLengthM: S.settings?.stepLengthM ?? null,
    projection: S.settings?.projection === "rectilinear" ? "rectilinear" : "auto",   // v26.6.3: "fisheye" is a 422 (an old saved value goes back as auto)
    distanceSource: $("#distSel").value,
    objectDistance: $("#objDistSel").value,
    useHorizon: $("#horizonSel").value === "true",
  };
}
// Saves are serialised: each change (height, location, side) saves the whole form, and parallel PUTs let an older one land last
// (the server keeps the last to arrive) while its response also rewrote the form with the older values. One PUT at a time, the body
// built when it is sent, and only the last queued save writes its answer back into the form.
let saveChain = Promise.resolve();
let savesQueued = 0;
window.__labSettings = { idle: () => savesQueued === 0 }; // E2E hook (CONTRACTS 13): true when no settings save is queued or in flight
function putSettings() {
  savesQueued++;
  const run = saveChain.then(async () => {
    const saved = await api(`/api/recordings/${encodeURIComponent(S.rec.id)}/settings`, { method: "PUT", body: settingsFromForm() });
    S.settings = saved;
    if (savesQueued === 1) applySettingsToForm();
  }).finally(() => { savesQueued--; });
  saveChain = run.catch(() => {});
  return run;
}

/** The Config overrides input: undefined (empty), the parsed object, or null (invalid: the message is shown under it). */
function readOverrides() {
  const err = $("#collOvErr"), raw = $("#collOverrides").value.trim();
  err.hidden = true;
  if (!raw) return undefined;
  const bad = (m) => { err.textContent = m; err.hidden = false; return null; };
  let v;
  try { v = JSON.parse(raw); } catch (e) { return bad(`Overrides are not valid JSON: ${e.message}`); }
  if (!v || typeof v !== "object" || Array.isArray(v)) return bad('Overrides must be an object like {"collision": {"distance.anchorHorizon": "estimated"}}');
  return v;
}

/** The text field merged with the dotted-key controls (the controls win); undefined when both are empty, null when the text is invalid. */
function allOverrides() {
  const typed = readOverrides();
  if (typed === null) return null;
  const ctl = overrideControls();
  if (!Object.keys(ctl).length) return typed;
  return { ...(typed ?? {}), collision: { ...((typed ?? {}).collision ?? {}), ...ctl } };
}

export function wire() {
  for (const sel of Object.values(FROM_REC_FIELDS)) $(sel)?.addEventListener("input", () => $(sel).closest("label")?.querySelector(".from-rec")?.remove());
  on("load-settings", loadSettings);
  on("put-settings", putSettings);
  on("all-overrides", allOverrides);
  $("#horizonSel").addEventListener("change", syncObjDist);
  const geometryChanged = () => { // body settings change the collision geometry: offer the re-run like Distance does
    updateSettingPlaceholders();
    if (S.rec) putSettings().catch(() => {}); // save now so the derived hints refresh
    if (!S.run) return;
    $("#rerunBtn").classList.add("primary");
    $("#rerunInfo").textContent = "Body settings changed: click Re-run collision to compare.";
  };
  for (const id of ["#locSel", "#sideSel"]) $(id).addEventListener("change", geometryChanged);
  $("#userHeightInput").addEventListener("change", geometryChanged);
}
