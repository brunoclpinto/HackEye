// The app's sidecars (HKA26.2 L2): "App vs Lab (live)" (#secApp: the app's speech / beeps against the loaded collision run, click to seek,
// verdicts stored with source "app", one-click "Analyse app frames") and "Cost (app timings)" (#secCost: per-stage table, fps sparkline,
// thermal timeline). Both panels exist only for a recording with a `.live.jsonl` / `.timings.jsonl` (rec.live / rec.timings).
import { $, fmtTime, unspokenSpan } from "../../util/index.js";
import { api } from "../../api.js";
import { on, emit } from "../../bus.js";
import { S } from "../../state.js";

const mk = (tag, cls, text) => { const x = document.createElement(tag); if (cls) x.className = cls; if (text !== undefined) x.textContent = text; return x; };
const t3 = (t) => Number(t).toFixed(3);
const ms = (v) => (v === null || v === undefined ? "–" : v.toFixed(1));
const VERDICTS = [["correct", "✓", "The app was right to say this"], ["incorrect", "✗", "The app said this wrongly"], ["remove", "⊘", "The app should not say this"]];

let shownKey = null;      // the recording (and its sidecars) the panels show; the library refresh polls while a proxy builds
function updatePanels() {
  const rec = S.rec, live = !!rec?.live, timings = !!rec?.timings;
  $("#secApp").hidden = !(live || timings);
  $("#appAnalyse").hidden = !timings;
  $("#phoneAnalyse").hidden = !(timings && rec?.stages); // v26.7.1: a stage record next to the timings
  $("#secCost").hidden = !timings;
  const key = `${rec?.id}|${rec?.live}|${rec?.timings}|${rec?.stages}`;
  if (key === shownKey) return;
  shownKey = key;
  renderApp();
  renderCost();
}

// ---- App vs Lab
let appToken = 0;
let verdicts = new Map();            // `${cid}|${t3}|${text}` -> the stored app verdict of the open recording

async function loadVerdicts(recId) {
  try {
    const doc = await api(`/api/recordings/${encodeURIComponent(recId)}/reviews`, { quiet: true });
    verdicts = new Map(doc.annotations.filter((a) => a.source === "app" && a.kind === "verdict")
      .map((a) => [`${a.collisionId ?? "c1"}|${t3(a.event.t)}|${a.event.text}`, a]));
  } catch { verdicts = new Map(); }
}

async function renderApp() {
  const box = $("#secApp"), out = $("#appOut"), msg = $("#appMsg");
  const token = ++appToken;
  out.replaceChildren(); msg.textContent = "";
  if (box.hidden || !box.open) return;
  const rec = S.rec;
  if (!rec?.live) { msg.textContent = "This recording has no live sidecar; \"Analyse app frames\" still runs the Lab on the frames the app processed."; return; }
  if (!S.run || !S.cid) { msg.textContent = "Open a run of this recording to compare it with the app (or press Analyse app frames)."; return; }
  const runId = S.run.id, cid = S.cid;
  msg.textContent = "Comparing…";
  let c;
  try {
    [c] = await Promise.all([api(`/api/runs/${runId}/collisions/${cid}/compare-app`, { quiet: true }), loadVerdicts(rec.id)]);
  } catch (e) { if (token === appToken) msg.textContent = `Compare failed: ${e.message}`; return; }
  if (token !== appToken || S.run?.id !== runId || S.cid !== cid) return;     // superseded
  msg.textContent = "";
  const s = c.summary;
  const lat = s.medianLatencyS === null ? "no audio latency" : `median audio latency ${s.medianLatencyS.toFixed(2)} s (n ${c.latency.count})`;
  const sum = mk("p", "hint", `app ${s.app} · Lab ${s.lab} · ${s.same} the same · ${s.changed} changed · ${s.onlyApp} only app · ${s.onlyLab} only Lab · ${lat}`);
  sum.id = "appSummary";
  out.append(sum);
  if (s.outsideRun) out.append(mk("p", "hint", `${s.outsideRun} app events lie outside the run's range (${fmtTime(c.window[0])}-${fmtTime(c.window[1])}).`));
  const evText = (e) => [`${e.type === "beeps" ? "🔔 " : ""}${e.text}`, unspokenSpan(e), e.skipped ? " (skipped)" : ""].filter(Boolean);   // v26.6.0: + the greyed unspoken part
  const list = (id, title, rows, line, appOf) => {
    const d = mk("details", "cmp-group");
    d.id = id; d.open = rows.length > 0 && rows.length <= 40;
    d.append(mk("summary", "", `${title} (${rows.length})`));
    const ul = mk("ul", "cmp-list");
    for (const r of rows) {
      const li = mk("li", "app-row"), btn = mk("button", "app-seek");
      btn.type = "button";
      const t = r.t ?? r.a?.t;
      const x = mk("span", "cmp-x");
      x.append(...[line(r)].flat());
      btn.append(mk("span", "cmp-t mono", fmtTime(t, 1)), x);
      btn.addEventListener("click", () => emit("seek", t));
      li.append(btn);
      const ev = appOf?.(r);
      if (ev && ev.text) li.append(verdictButtons(ev, runId, cid, rec.id));
      ul.append(li);
    }
    d.append(ul); return d;
  };
  out.append(
    list("appChanged", "Changed", c.events.changed, (r) => ["app: ", ...evText(r.a), "  →  Lab: ", ...evText(r.b)], (r) => r.a),
    list("appOnlyApp", "Only app", c.events.onlyA, evText, (r) => r),
    list("appOnlyLab", "Only Lab", c.events.onlyB, evText, null),
  );
  const same = mk("p", "hint", `${c.events.same} the same`);
  same.id = "appSame";
  out.append(same);
}

/** ✓ ✗ ⊘ of an app event: the existing verdict flow (POST / PUT / DELETE on the recording's reviews), stored with source "app". */
function verdictButtons(ev, runId, cid, recId) {
  const wrap = mk("span", "app-vs");
  const key = `${cid}|${t3(ev.t)}|${ev.text}`;
  const paint = () => {
    const cur = verdicts.get(key);
    for (const b of wrap.children) b.setAttribute("aria-pressed", String(cur?.verdict === b.dataset.verdict));
  };
  for (const [verdict, glyph, title] of VERDICTS) {
    const b = mk("button", `app-v ${verdict}`, glyph);
    b.type = "button"; b.dataset.verdict = verdict; b.title = title; b.setAttribute("aria-label", title);
    b.addEventListener("click", async () => {
      const base = `/api/recordings/${encodeURIComponent(recId)}/reviews`, cur = verdicts.get(key);
      try {
        if (cur && cur.verdict === verdict) { await api(`${base}/${cur.id}`, { method: "DELETE" }); verdicts.delete(key); }
        else if (cur) verdicts.set(key, await api(`${base}/${cur.id}`, { method: "PUT", body: { verdict } }));
        else {
          const event = {};
          for (const k of ["t", "text", "role", "trackId", "urgency", "clock", "clockText", "type", "tEnd", "label", "minSteps"]) if (ev[k] !== undefined) event[k] = ev[k];
          verdicts.set(key, await api(base, { method: "POST", body: { kind: "verdict", verdict, source: "app", t: ev.t, event, runId, collisionId: cid } }));
        }
      } catch { /* api() has toasted the detail */ }
      paint();
    });
    wrap.append(b);
  }
  paint();
  return wrap;
}

// ---- Cost
let costToken = 0;
async function renderCost() {
  const box = $("#secCost"), out = $("#costOut"), msg = $("#costMsg");
  const token = ++costToken;
  out.replaceChildren(); msg.textContent = "";
  if (box.hidden || !box.open) return;
  const rec = S.rec;
  if (!rec?.timings) return;
  msg.textContent = "Loading…";
  let c;
  try { c = await api(`/api/recordings/${encodeURIComponent(rec.id)}/timings`, { quiet: true }); }
  catch (e) { if (token === costToken) msg.textContent = `Timings failed: ${e.message}`; return; }
  if (token !== costToken || S.rec?.id !== rec.id) return;
  msg.textContent = "";
  const h = c.header ?? {};
  const fps = c.fps.overall === null ? "–" : c.fps.overall.toFixed(2);
  const share = c.dropped.share === null ? "–" : `${(c.dropped.share * 100).toFixed(0)} %`;
  const line = mk("p", "hint", `${[h.device, h.os && `iOS ${h.os}`, h.scheduler].filter(Boolean).join(" · ")} · ${c.frames} frames · ${fps} fps reached · ${share} source frames dropped${c.truncated ? " · sidecar not closed (no end line)" : ""}`);
  line.id = "costSummary";
  out.append(line);
  const wrap = mk("div", "cmp-scroll"), tbl = mk("table", "cmp-table");
  tbl.id = "costTable";
  const head = tbl.createTHead().insertRow();
  for (const x of ["stage (ms)", "p50", "p90", "mean", "max"]) head.append(mk("th", "", x));
  const body = tbl.createTBody();
  const row = (name, st, cls) => {
    const tr = body.insertRow(); tr.dataset.stage = name; if (cls) tr.className = cls;
    for (const x of [name, ms(st?.p50), ms(st?.p90), ms(st?.mean), ms(st?.max)]) tr.insertCell().textContent = x;
  };
  for (const st of c.stages) row(st.stage, st);
  if (c.total) row("total", c.total, "cost-total");
  if (c.queue) row("queue", c.queue);
  if (c.motion) row("motion (per source frame)", c.motion);
  if (!c.stages.length) body.insertRow().insertCell().textContent = "no frame lines";
  wrap.append(tbl); out.append(wrap);
  const top = mk("p", "hint", `Top ${c.top.length} by mean: ${c.top.map((s) => `${s.stage} ${ms(s.mean)}`).join(" · ") || "–"}`);
  top.id = "costTop";
  out.append(top);
  out.append(mk("div", "cmp-sub", "fps reached (1 s bins)"), sparkline(c.fps.bins));
  const th = mk("p", "hint", `Thermal: ${c.thermal.timeline.map((x) => `${fmtTime(x.t)} ${x.state}`).join(" → ") || "no thermal data"}`);
  th.id = "costThermal";
  out.append(th);
}

/** A small inline-SVG line of fps per 1 s bin; a click seeks the video to that time. */
function sparkline(bins) {
  const NS = "http://www.w3.org/2000/svg", W = 300, H = 40;
  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`); svg.setAttribute("class", "cost-spark"); svg.setAttribute("role", "img");
  svg.setAttribute("aria-label", "fps over time"); svg.id = "costFps";
  if (bins.length < 2) return svg;
  const t0 = bins[0].t, span = bins.at(-1).t - t0 || 1, top = Math.max(...bins.map((b) => b.fps), 1);
  const x = (t) => ((t - t0) / span) * W, y = (v) => H - 2 - (v / top) * (H - 4);
  const line = document.createElementNS(NS, "polyline");
  line.setAttribute("points", bins.map((b) => `${x(b.t).toFixed(1)},${y(b.fps).toFixed(1)}`).join(" "));
  line.setAttribute("fill", "none"); line.setAttribute("stroke", "currentColor"); line.setAttribute("stroke-width", "1.5");
  svg.append(line);
  const title = document.createElementNS(NS, "title");
  title.textContent = `fps per second, 0 to ${top.toFixed(0)}`;
  svg.append(title);
  svg.addEventListener("click", (ev) => { const r = svg.getBoundingClientRect(); emit("seek", t0 + ((ev.clientX - r.left) / r.width) * span); });
  return svg;
}

export function wire() {
  on("render-app-panels", updatePanels);
  on("render-compare", renderApp);                 // a run / collision run was loaded or changed
  $("#secApp").addEventListener("toggle", renderApp);
  $("#secCost").addEventListener("toggle", renderCost);
  $("#appAnalyse").addEventListener("click", () => emit("analyse-app-frames"));
  $("#phoneAnalyse").addEventListener("click", () => emit("analyse-phone-grids"));
}
