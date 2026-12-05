// References: the reference library (one built reference per recording) with flags, a review per recording and the PNG.
import { $, toast } from "../../util/index.js";
import { api } from "../../api.js";
import { HEAD, VERDICTS, rowCells, formatRanges, reviewBody } from "./format.js";

let rows = [];
let selected = null;

function chip(f) {
  const s = document.createElement("span");
  s.className = `ref-flag ref-flag-${f}`;
  s.textContent = f;
  return s;
}

function showPng() {
  const box = $("#refsPng");
  box.replaceChildren();
  const r = rows.find((x) => x.recording === selected);
  if (!r) return;
  const img = document.createElement("img");
  img.src = `/api/references/${encodeURIComponent(r.recording)}/png?v=${encodeURIComponent(r.builtAt ?? "")}`;
  img.alt = `Reference of ${r.recording}`;
  box.append(img);
}

async function save(r, tr, status) {
  const q = (c) => tr.querySelector(c).value;
  let body;
  try { body = reviewBody(q(".refs-verdict"), q(".refs-ranges"), q(".refs-note")); }
  catch (e) { status.textContent = e.message; status.className = "refs-status err"; return; }
  status.textContent = "Saving…"; status.className = "refs-status";
  try {
    const res = await fetch(`/api/references/${encodeURIComponent(r.recording)}/review`, {
      method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    });
    const j = await res.json().catch(() => ({}));
    if (!res.ok) {
      const d = j.detail;
      throw new Error(typeof d === "string" ? d : d ? JSON.stringify(d) : `${res.status} ${res.statusText}`);
    }
    r.review = j;
    status.textContent = "Saved"; status.className = "refs-status ok";
  } catch (e) { status.textContent = `Error: ${e.message}`; status.className = "refs-status err"; }
}

function render() {
  const out = $("#refsOut");
  out.replaceChildren();
  $("#refsMsg").textContent = rows.length ? `${rows.length} reference${rows.length === 1 ? "" : "s"}` : "No references in the library yet.";
  if (!rows.length) { $("#refsPng").replaceChildren(); return; }
  const wrap = document.createElement("div");
  wrap.className = "cmp-scroll";
  const t = document.createElement("table");
  t.className = "cmp-table ref-table refs-table";
  const hr = t.createTHead().insertRow();
  for (const h of [...HEAD, "Review"]) { const th = document.createElement("th"); th.textContent = h; hr.append(th); }
  const body = t.createTBody();
  for (const r of rows) {
    const c = rowCells(r);
    const tr = body.insertRow();
    tr.dataset.rec = r.recording;
    tr.className = "clickable" + (r.recording === selected ? " sel" : "");
    for (const k of ["recording", "source", "path", "gps", "gait", "heading", "speed", "anchored"]) {
      const td = tr.insertCell();
      td.textContent = c[k];
      td.dataset.k = k;
    }
    tr.cells[4].title = r.gait?.ok == null ? (r.gait?.reason ?? "") : "";
    const fl = tr.insertCell();
    fl.dataset.k = "flags";
    for (const f of c.flags) fl.append(chip(f));
    const rv = tr.insertCell();
    rv.className = "refs-review";
    const sel = document.createElement("select");
    sel.className = "refs-verdict"; sel.setAttribute("aria-label", `Verdict ${r.recording}`);
    for (const v of ["", ...VERDICTS]) { const o = new Option(v || "—", v); sel.add(o); }
    sel.value = r.review?.verdict ?? "";
    const rg = document.createElement("input");
    rg.type = "text"; rg.className = "refs-ranges"; rg.placeholder = "bad ranges: 12-40, 300-320"; rg.setAttribute("aria-label", `Bad ranges ${r.recording}`);
    rg.value = formatRanges(r.review?.badRanges);
    const nt = document.createElement("input");
    nt.type = "text"; nt.className = "refs-note"; nt.placeholder = "note"; nt.setAttribute("aria-label", `Note ${r.recording}`);
    nt.value = r.review?.note ?? "";
    const btn = document.createElement("button");
    btn.type = "button"; btn.className = "refs-save"; btn.textContent = "Save";
    const status = document.createElement("span");
    status.className = "refs-status"; status.setAttribute("aria-live", "polite");
    btn.addEventListener("click", (ev) => { ev.stopPropagation(); save(r, tr, status); });
    rv.append(sel, rg, nt, btn, status);
    rv.addEventListener("click", (ev) => ev.stopPropagation());
    tr.addEventListener("click", () => {
      selected = r.recording;
      for (const x of body.rows) x.classList.toggle("sel", x.dataset.rec === selected);
      showPng();
    });
  }
  wrap.append(t);
  out.append(wrap);
  showPng();
}

export async function refresh() {
  try { rows = await api("/api/references", { quiet: true }); }
  catch (e) { toast(`References: ${e.message}`); }
  if (!Array.isArray(rows)) rows = [];
  render();
}

export function wire() {
  const sec = $("#secReferences");
  sec.addEventListener("toggle", () => { if (sec.open) refresh(); });
  if (sec.open) refresh();
}
