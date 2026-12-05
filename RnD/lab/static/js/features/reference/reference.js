// Reference: the offline reference of the open run (Build / progress / Cancel), its metrics tables and the PNG.
import { $, toast } from "../../util/index.js";
import { setProgress } from "../../util/ui.js";
import { api } from "../../api.js";
import { on } from "../../bus.js";
import { S } from "../../state.js";
import { MAP_HEAD, DEPTH_HEAD, poseRows, mapRows, depthRows, metaLine, refState, canBuild } from "./format.js";

const POLL_MS = 2000;
let runId = null;          // the run the section shows
let doc = null;            // its reference.json (null = none built)
let timer = null;
let busy = false;          // a POST / DELETE is in flight

function stopPoll() { if (timer) { clearTimeout(timer); timer = null; } }

/** GET reference.json: the doc, or null for 404 {status:"missing"}; other failures throw. */
async function fetchDoc(id) {
  const res = await fetch(`/api/runs/${id}/reference`);
  if (res.status === 404) return null;
  if (!res.ok) throw new Error(`${res.status} ${res.statusText}`);
  return res.json();
}

async function refresh() {
  const id = runId;
  if (!id) return;
  let d = doc;
  try { d = await fetchDoc(id); } catch { /* keep what we show; the next tick retries while running */ }
  if (id !== runId) return;
  doc = d;
  render();
  schedule();
}

/** Poll only while the job runs, and only while the section is on the page and still shows this run. */
function schedule() {
  stopPoll();
  if (refState(doc) !== "running" || !runId) return;
  timer = setTimeout(() => {
    timer = null;
    if (!$("#secReference")?.isConnected || S.run?.id !== runId) return;
    refresh();
  }, POLL_MS);
}

function table(head, rows, cls) {
  const wrap = document.createElement("div");
  wrap.className = "cmp-scroll";
  const t = document.createElement("table");
  t.className = `cmp-table ref-table ${cls}`;
  if (head) {
    const tr = t.createTHead().insertRow();
    for (const h of head) { const th = document.createElement("th"); th.textContent = h; tr.append(th); }
  }
  const body = t.createTBody();
  for (const r of rows) {
    const tr = body.insertRow();
    r.forEach((c, i) => {
      const cell = document.createElement(!head && i === 0 ? "th" : "td");
      cell.textContent = c;
      tr.append(cell);
    });
  }
  wrap.append(t);
  return wrap;
}

function render() {
  const sec = $("#secReference");
  if (!sec) return;
  const state = refState(doc);
  sec.dataset.state = state;
  const btn = $("#refBuild"), cancel = $("#refCancel"), prog = $("#refProgress"), msg = $("#refMsg"), out = $("#refOut");
  btn.disabled = busy || !canBuild({ run: S.run, runs: S.runs, colls: S.colls, doc });
  btn.textContent = state === "none" || state === "running" ? "Build reference" : "Build again";
  cancel.hidden = state !== "running";
  prog.hidden = state !== "running";
  if (state === "running") setProgress(prog, doc.progress || 0, `${Math.round((doc.progress || 0) * 100)}%`);
  msg.textContent = !S.run ? "Open a finished run to build its reference."
    : S.run.status !== "done" ? "The run is not finished."
      : state === "none" ? "No reference built for this run yet."
        : state === "running" ? "Building…"
          : state === "cancelled" ? "Cancelled."
            : state === "error" ? `Failed: ${doc.error ?? "unknown error"}` : metaLine(doc);
  msg.classList.toggle("err", state === "error");
  out.replaceChildren();
  if (state !== "done") return;
  const m = doc.metrics ?? {};
  const add = (title, node) => {
    const h = document.createElement("div"); h.className = "cmp-sub"; h.textContent = title;
    out.append(h, node);
  };
  add("Pose", table(null, poseRows(m), "ref-pose"));
  add("Map per distance band", table(MAP_HEAD, mapRows(m), "ref-map"));
  add("Depth per distance band", table(DEPTH_HEAD, depthRows(m), "ref-depth"));
  const a = document.createElement("a");
  a.href = `/api/runs/${runId}/reference/png?v=${encodeURIComponent(doc.builtAt ?? "")}`;
  a.target = "_blank"; a.rel = "noopener"; a.className = "ref-png"; a.title = "Open full size";
  const img = document.createElement("img");
  img.src = a.href; img.alt = "Reference map and path"; img.loading = "lazy";
  a.append(img);
  add("Reference image", a);
}

/** The open run changed, or something that gates Build did (a run / collision job): update the section cheaply. */
function sync() {
  const id = S.run?.id ?? null;
  if (id !== runId) {
    stopPoll();
    runId = id; doc = null;
    render();
    if (id) refresh();
    return;
  }
  render();
}

async function build() {
  if (!runId || busy) return;
  const id = runId;
  busy = true; render();
  try {
    await api(`/api/runs/${id}/reference`, { method: "POST", quiet: true });
    if (id === runId) doc = { status: "running", progress: 0 };
  } catch (e) { toast(`Build reference: ${e.message}`); }
  busy = false;
  if (id === runId) { render(); await refresh(); }
}

async function cancel() {
  if (!runId || busy) return;
  const id = runId;
  busy = true; $("#refCancel").disabled = true;
  try { await api(`/api/runs/${id}/reference/job`, { method: "DELETE", quiet: true }); }
  catch (e) { toast(`Cancel reference: ${e.message}`); }
  busy = false; $("#refCancel").disabled = false;
  if (id === runId) await refresh();
}

export function wire() {
  on("render-runs", sync);
  $("#refBuild").addEventListener("click", build);
  $("#refCancel").addEventListener("click", cancel);
  sync();
}
