// Notification review panel (CONTRACTS §10, §14.2): one row per notification of the loaded
// run (a spoken phrase, or a beeps episode with a 🔔 badge) plus user-added ones; the user
// marks each correct / incorrect / should-not-be-said with a note. Reviews belong to the recording, so they load
// on recording select and don't need a run (verdict rows do).
//
// Updates are optimistic: local state changes first, a single serial queue
// sends the writes, and a failed write (api.js has already toasted the detail)
// reverts the local change. Rows are patched in place; only run/filter/add/
// delete/time changes re-render the whole list, so a focused note never loses
// its caret.
import { $, fmtTime, parseTime, toast, lastAtOrBefore, ROLE_COLOR, ROLES, eventRole, beepRepeats, unspokenSpan } from "../../util/index.js";
import { api } from "../../api.js";
import { orderCandidates, fillFor } from "../../util/autofill.js";
import { indexAudit, auditRow, badgeInfo, passes, summaryText, FILTERS } from "./audit.js";

const VERDICTS = [["correct", "✓", "Correct (c)"], ["incorrect", "✗", "Incorrect (x)"], ["remove", "⊘", "Should not be said (r)"]];
const ADD_ROLES = [...ROLES, "other"];
const SAVE_DELAY_MS = 600;
const DEFAULT_BEEP_S = 3;            // default length of an added beeps entry
const BEEP_INTERVAL_S = 0.5;         // "medium" parking-sensor rate for added beeps in preview
const BEEP_FREQ_HZ = 780;
const BEEP_DUR_S = 0.08;
const isBeeps = (o) => o?.type === "beeps";
const fmtDur = (s) => `${(+s).toFixed(1)} s`;
const roleColor = (r) => ROLE_COLOR[r] ?? ROLE_COLOR.none;
const t3 = (t) => (+t).toFixed(3);

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}

/** Nearest ancestor of `el` (starting with `el`) that really scrolls vertically; null = none below the document. */
function scrollParent(el) {
  for (let n = el; n && n !== document.body && n !== document.documentElement; n = n.parentElement) {
    if (n.scrollHeight <= n.clientHeight + 1) continue;
    if (/^(auto|scroll)$/.test(getComputedStyle(n).overflowY)) return n;
  }
  return null;
}

/** Scroll the nearest scrolling ancestor so `row` is visible (~1/3 from the top); does nothing when it already is. Never scrolls the window. */
function revealRow(row, start) {
  const box = scrollParent(start);
  if (!box) return;
  const b = box.getBoundingClientRect(), r = row.getBoundingClientRect();
  if (r.top >= b.top && r.bottom <= b.bottom) return;
  box.scrollTop += r.top - b.top - box.clientHeight / 3;
}

export class Reviews {
  /** hooks: {seek(t), getTime(), pause(), isPaused(), getFrame(t) -> Promise<frame|null>, getTemplates(), transport(id), changed()} supplied by app.js */
  constructor(hooks) {
    this.h = hooks;
    this.rec = null; this.run = null;
    this.notes = []; this.roles = new Set(ROLES);
    this.anns = []; this.vmap = new Map();
    this.items = []; this.curIdx = -2; this.lastT = 0;
    this.expanded = new Set(); this.drafts = new Map(); this.timers = new Map();
    this.queue = Promise.resolve(); this.loadToken = 0;
    this.followPlayhead = false; this.cand = null; this.addToken = 0; // add-form state (§10a)
    this.endTouched = false; // the user set the beeps end by hand: stop deriving it from the start
    this.formEnd = null; // exact end of an added beeps entry while the end field still shows fmtTime(formEnd, 1)
    this.formT = null;   // exact (unrounded) time behind the add form's time field while it still shows fmtTime(formT, 1)
    this.audit = null; this.auditFilter = "all"; this.auditToken = 0;   // v26.5.6: the audit labels of the loaded collision run
    this.list = $("#rvList"); this.empty = $("#rvEmpty");
    this._wire();
    this.render();
  }

  // ------------------------------------------------------------ data in
  async setRecording(rec) {
    this.rec = rec; this.anns = []; this._reindex(); this.expanded.clear(); this.drafts.clear();
    this.render();
    if (rec) await this.reload();
  }

  async reload() {
    const tok = ++this.loadToken, id = this.rec?.id;
    if (!id) return;
    try {
      const doc = await api(`/api/recordings/${encodeURIComponent(id)}/reviews`);
      if (tok !== this.loadToken) return;
      this.anns = doc.annotations.filter((a) => a.source !== "app"); this._reindex(); this.render();   // app verdicts (HKA26.2) live in the App-vs-Lab panel
    } catch { /* toasted */ }
  }

  /** run: run.json (needs id, collisionVersion) or null; notes: its speech + beeps events sorted by t. */
  setRun(run, notes, tones) {
    this.run = run; this.notes = notes ?? []; this.tones = tones ?? [];
    this.audit = null; this.auditFilter = "all"; this.auditToken++;
    this._auditUi();
    this._reindex(); this.render();
  }

  // ------------------------------------------------------------ audit labels (v26.5.6)
  /** Label every event of the loaded collision run (GET .../collisions/<cid>/audit: read-only, cached on the server); a second click hides the labels. */
  async toggleAudit() {
    if (this.audit) { this.audit = null; this.auditFilter = "all"; this._auditUi(); this.render(); return; }
    const run = this.run;
    if (!run?.collisionId) return;
    const tok = ++this.auditToken, btn = $("#rvAuditBtn");
    btn.disabled = true; $("#rvAuditSum").textContent = "Labelling events…";
    try {
      const doc = await api(`/api/runs/${run.id}/collisions/${encodeURIComponent(run.collisionId)}/audit`);
      if (tok !== this.auditToken) return;
      this.audit = indexAudit(doc); this.auditFilter = "all";
    } catch { /* api() has toasted the detail */ }
    if (tok !== this.auditToken) return;
    this._auditUi(); this.render();
  }

  _auditUi() {
    const btn = $("#rvAuditBtn"), sel = $("#rvAuditFilter");
    btn.disabled = !this.run?.collisionId;
    btn.textContent = this.audit ? "Hide labels" : "Label events";
    sel.hidden = !this.audit; sel.value = this.auditFilter;
    $("#rvAuditSum").textContent = summaryText(this.audit);
  }
  setRoles(roles) { this.roles = roles; this.render(); }

  // ------------------------------------------------------------ keys
  _evKey(ev) { return `${this.run.id}|${this.run.collisionId ?? "c1"}|${this.run.collisionVersion ?? null}|${t3(ev.t)}|${ev.text}`; }
  _annKey(a) { return `${a.runId}|${a.collisionId ?? "c1"}|${a.collisionVersion ?? null}|${t3(a.event.t)}|${a.event.text}`; }
  _reindex() {
    this.vmap = new Map();
    for (const a of this.anns) if (a.kind === "verdict" && a.runId) this.vmap.set(this._annKey(a), a);
    this.h.changed?.();
  }

  // ------------------------------------------------------------ playback preview (§12.2)
  /** True when the loaded run's speech phrase / beeps episode carries a ⊘ "should not be notified" verdict. */
  isRemoved(ev) { return !!this.run && this.vmap.get(this._evKey(ev))?.verdict === "remove"; }
  /** Added speech phrases as speech events for the audio engine. */
  addedEvents() {
    return this.anns.filter((a) => a.kind === "added" && !isBeeps(a))
      .map((a) => ({ t: a.t, type: "speech", role: a.role, text: a.text, source: "added" }));
  }
  /** Added beeps entries as parking-style tone events (medium rate, constant pitch) for the audio engine. */
  addedTones() {
    const out = [];
    for (const a of this.anns) {
      if (a.kind !== "added" || !isBeeps(a) || !(a.tEnd > a.t)) continue;
      for (let t = a.t; t < a.tEnd - 1e-9; t += BEEP_INTERVAL_S) {
        out.push({ t: +t.toFixed(4), type: "tone", role: a.role, urgency: "danger", pan: 0, frequencyHz: BEEP_FREQ_HZ, durationSeconds: BEEP_DUR_S, source: "added" });
      }
    }
    return out;
  }
  /** Beeps episodes of the loaded run the user marked ⊘: their tone events are silenced in preview. */
  silencedBeeps() { return this.notes.filter((e) => isBeeps(e) && this.isRemoved(e)); }
  _matchedIds() {
    const ids = new Set();
    if (this.run) for (const ev of this.notes) { const a = this.vmap.get(this._evKey(ev)); if (a) ids.add(a); }
    return ids;
  }

  // ------------------------------------------------------------ rendering
  render() {
    const matched = this._matchedIds();
    const items = [];
    if (this.run) {
      for (const ev of this.notes) {
        if (!this.roles.has(eventRole(ev))) continue;
        if (this.audit && !passes(auditRow(this.audit, ev), this.auditFilter)) continue;
        items.push({ rk: `ev:${this._evKey(ev)}`, t: ev.t, ev });
      }
    }
    for (const a of this.anns) {
      if (a.kind !== "added") continue;
      if (this.audit && this.auditFilter !== "all") continue;   // an audit filter shows the labelled events only
      if (a.role !== "other" && !this.roles.has(a.role)) continue;
      items.push({ rk: `add:${a.id}`, t: a.t, ann: a });
    }
    items.sort((x, y) => x.t - y.t);
    this.items = items;

    this.list.replaceChildren(...items.map((it) => this._row(it)));
    this.empty.textContent = !this.rec ? "Select a recording."
      : items.length ? "" : this.run ? "No notifications match the role filter." : "Load a run to review its notifications, or add some below.";
    this._header(matched);
    this._others(matched);
    this.curIdx = -2;
    this.highlight(this.lastT);
  }

  _header(matched = this._matchedIds()) {
    const c = { correct: 0, incorrect: 0, remove: 0 };
    for (const a of matched) c[a.verdict]++;
    const added = this.anns.filter((a) => a.kind === "added").length;
    const unreviewed = this.run ? this.notes.length - matched.size : 0;
    const nBeeps = this.notes.filter(isBeeps).length + this.anns.filter((a) => a.kind === "added" && isBeeps(a)).length;
    const nAll = (this.run ? this.notes.length : 0) + added;
    $("#rvTotal").textContent = this.rec ? `${nAll} notification${nAll === 1 ? "" : "s"} · ${nBeeps} beep${nBeeps === 1 ? "" : "s"}` : "";
    const set = (id, n) => { $(id).textContent = n; };
    set("#rvCorrect", c.correct); set("#rvIncorrect", c.incorrect); set("#rvRemove", c.remove);
    set("#rvAdded", added); set("#rvUnrev", this.run ? unreviewed : "–");
    const exp = $("#rvExport");
    exp.hidden = !this.rec;
    if (this.rec) exp.href = `/api/reviews/export?recording=${encodeURIComponent(this.rec.id)}`;
    $("#rvAddBtn").disabled = !this.rec;
  }

  /** v26.4.8: start the decision head's Retrain job (CPU) and report when it is done; the new weights are not activated. */
  async retrain() {
    const btn = $("#rvRetrain");
    btn.disabled = true;
    try {
      await api("/api/decision/retrain", { method: "POST" });
      toast("Retrain started");
      for (let i = 0; i < 150; i++) {
        await new Promise((r) => setTimeout(r, 2000));
        const j = (await api("/api/decision", { quiet: true })).job;
        if (j.status === "done") {
          toast(`Retrained: ${j.result.weights} (${j.result.rows.total} rows)`);
          return;
        }
        if (j.status === "error") {
          toast(`Retrain failed: ${j.error}`);
          return;
        }
      }
    } catch { /* api() has toasted the detail */ } finally {
      btn.disabled = false;
    }
  }

  _others(matched) {
    const others = this.anns.filter((a) => a.kind === "verdict" && !matched.has(a));
    const box = $("#rvOther");
    box.hidden = !others.length;
    $("#rvOtherSum").textContent = `Other versions (${others.length})`;
    const ul = $("#rvOtherList");
    ul.replaceChildren(...others.map((a) => {
      const li = el("li", "rv-row rv-other");
      const top = el("div", "rv-main");
      const tb = el("button", "rv-time mono", fmtTime(a.t, 1)); tb.type = "button";
      tb.addEventListener("click", () => this._seek(a.t));
      const v = VERDICTS.find((x) => x[0] === a.verdict);
      top.append(tb, el("span", "rv-vmark " + a.verdict, v[1]), el("span", "rv-text" + (a.verdict === "remove" ? " struck" : ""), (isBeeps(a.event) ? "🔔 " : "") + a.event.text));
      const del = el("button", "rv-icon", "🗑"); del.type = "button"; del.title = "Delete";
      del.addEventListener("click", () => this._delete(a, "Delete this verdict from another run/version?"));
      top.append(del);
      li.append(top, el("div", "rv-sub", `run ${a.runId} · ${a.collisionId ?? "c1"} · collision ${a.collisionVersion ?? "?"}${a.note ? " · " + a.note : ""}`));
      return li;
    }));
  }

  _row(it) {
    return it.ev ? this._eventRow(it) : this._addedRow(it);
  }

  _eventRow(it) {
    const { ev, rk } = it;
    const a = this.vmap.get(this._evKey(ev));
    const role = eventRole(ev);
    const li = el("li", "rv-row" + (isBeeps(ev) ? " beeps" : "") + (a ? " v-" + a.verdict : "") + (a?.auto ? " auto" : ""));
    li.dataset.rk = rk;
    if (a?.auto) li.title = "counted correct (reviewed later items)";
    li.style.setProperty("--c", roleColor(role));
    const top = el("div", "rv-main");
    const tb = el("button", "rv-time mono", fmtTime(ev.t, 1)); tb.type = "button"; tb.title = "Seek here";
    tb.addEventListener("click", () => this._seek(ev.t));
    const badge = el("span", "rv-role", role); badge.style.color = roleColor(role);
    if (isBeeps(ev)) {
      // v26.1.13 follow-up: a `proximity` episode is the soft sound for a person approaching nearby ("soft · person at 1:30 · 4→2 steps")
      // v26.1.14: `crosswalk-enter` / `crosswalk-exit` episodes are the deep tones for stepping onto / off a crosswalk
      const soft = ev.kind === "proximity";
      const cw = typeof ev.kind === "string" && ev.kind.startsWith("crosswalk-");
      // v26.1.16: collision beeps are `collision-left` / `collision-center` / `collision-right` (by the item's clock position), the
      // crosswalk tones `crosswalk-in` / `crosswalk-out`; older runs have `collision` / `crosswalk-enter` / `crosswalk-exit`
      const side = typeof ev.kind === "string" && ev.kind.startsWith("collision-") ? ev.kind.slice("collision-".length) : "";
      const bell = el("span", "rv-bell", cw ? "🔊 tone" : soft ? "🔉 soft" : "🔔 beeps");
      bell.title = cw ? "Crosswalk in / out tone" : soft ? "Soft proximity sound episode" : side ? `Collision beeps (${side})` : "Beeps episode";
      li.dataset.kind = ev.kind ?? "collision";
      top.append(tb, bell, badge);
      if (ev.tEnd > ev.t) top.append(el("span", "rv-dur mono", fmtDur(ev.tEnd - ev.t)));
      // v26.2.12: the number of repeats (tones inside the episode) and their interval
      const rep = beepRepeats(ev, this.tones);
      if (rep.n) {
        const r = el("span", "rv-rep mono", `× ${rep.n}`);
        r.title = `${rep.n} tone${rep.n === 1 ? "" : "s"}` + (rep.intervalS ? `, every ${rep.intervalS.toFixed(2)} s` : "");
        if (rep.intervalS) r.textContent += ` · ${rep.intervalS.toFixed(2)} s`;
        top.append(r);
      }
    } else if (ev.predicted && ev.predicted.dt > 0) {
      // v26.2.12: a predictive phrase: "said 23.51 · for 25.50" (the second time is the lead item's, t + dt); the first also seeks
      li.dataset.predicted = "1";
      const mk = el("span", "rv-pred", "\u23e9"); mk.title = `Predictive: said for where the item will be when the phrase ends (+${(+ev.predicted.dt).toFixed(2)} s)`;
      const fb = el("button", "rv-time rv-for mono", `for ${fmtTime(ev.t + ev.predicted.dt, 1)}`); fb.type = "button";
      fb.title = "Seek to the moment the phrase is about"; fb.addEventListener("click", () => this._seek(ev.t + ev.predicted.dt));
      tb.textContent = `said ${fmtTime(ev.t, 1)}`; tb.title = "Seek to when it was said";
      top.append(tb, mk, fb, badge);
    } else top.append(tb, badge);
    const au = this.audit && auditRow(this.audit, ev);
    if (au) {
      const bi = badgeInfo(au, this.audit.lidar);
      const b = el("span", `rv-audit-badge ${bi.cls}`, bi.text); b.title = bi.title;
      li.dataset.audit = bi.cls;
      top.append(b);
    }
    top.append(this._toggles(a, (v) => this.toggleVerdict(ev, v)));
    const text = el("div", "rv-text" + (a?.verdict === "remove" ? " struck" : ""), ev.text);
    const un = unspokenSpan(ev);
    if (un) text.append(un);
    if (ev.predicted?.textNow) text.title = `Without prediction: ${ev.predicted.textNow}`;
    li.append(top, text);
    const showNote = (a && !a.auto) || this.expanded.has(rk);   // v26.2.14: an auto-counted ✓ shows its note box only when opened
    if (showNote) li.append(this._noteBox(rk, a, a ? a.note : this.drafts.get(rk) ?? "", !a));
    return li;
  }

  _toggles(a, onPick) {
    const g = el("div", "rv-tools");
    for (const [v, sym, title] of VERDICTS) {
      const b = el("button", "rv-v " + v, sym); b.type = "button"; b.title = title; b.setAttribute("aria-label", title);
      b.setAttribute("aria-pressed", String(a?.verdict === v));
      b.addEventListener("click", () => onPick(v));
      g.append(b);
    }
    return g;
  }

  /** Note textarea with autosave; `a` is the owning annotation or null (draft until a verdict exists). */
  _noteBox(rk, a, value, draft) {
    const wrap = el("div", "rv-notewrap");
    const ta = el("textarea", "rv-note"); ta.rows = 2; ta.maxLength = 2000; ta.value = value;
    ta.placeholder = draft ? "Note (pick ✓ ✗ ⊘ to save it)" : "Note";
    const saved = el("span", "rv-saved");
    ta.addEventListener("input", () => {
      const cur = this._annOfRow(rk);
      if (!cur) { this.drafts.set(rk, ta.value); return; }
      cur.note = ta.value; delete cur.auto; saved.textContent = "…";
      this._debounce(rk, () => this._saveFields(cur, { note: ta.value }, saved));
    });
    ta.addEventListener("blur", () => { if (this.timers.has(rk)) this._flush(rk); });
    wrap.append(ta, saved);
    return wrap;
  }

  _addedRow(it) {
    const a = it.ann, rk = it.rk;
    const beeps = isBeeps(a);
    const li = el("li", "rv-row added" + (beeps ? " beeps" : ""));
    li.dataset.rk = rk;
    li.style.setProperty("--c", roleColor(a.role));
    const top = el("div", "rv-main");
    top.append(el("span", "rv-addbadge", "+ added"));
    if (beeps) top.append(el("span", "rv-bell", "🔔 beeps"));
    const tin = el("input", "rv-t mono"); tin.value = fmtTime(a.t, 1); tin.inputMode = "decimal"; tin.size = 7; tin.setAttribute("aria-label", "Time");
    tin.addEventListener("change", () => {
      const v = parseTime(tin.value);
      if (!(v >= 0) || (this.rec && v > this.rec.duration)) { toast("Time must be within the recording."); tin.value = fmtTime(a.t, 1); return; }
      this._editAdded(a, this._moveFields(a, v), true);
    });
    const head = el("button", "rv-icon", "⟲"); head.type = "button"; head.title = "Set to playhead";
    head.addEventListener("click", () => this._editAdded(a, this._moveFields(a, this.h.getTime()), true));
    const go = el("button", "rv-icon", "▸"); go.type = "button"; go.title = "Seek here";
    go.addEventListener("click", () => this._seek(a.t));
    const sel = this._roleSelect(a.role);
    sel.addEventListener("change", () => this._editAdded(a, { role: sel.value }, true));
    const del = el("button", "rv-icon", "🗑"); del.type = "button"; del.title = "Delete";
    del.addEventListener("click", () => this._delete(a, "Delete this added notification?"));
    top.append(tin, head);
    if (beeps) {
      const ein = el("input", "rv-t end mono"); ein.value = fmtTime(a.tEnd, 1); ein.inputMode = "decimal"; ein.size = 7; ein.setAttribute("aria-label", "End time"); ein.title = "End of the beeps";
      ein.addEventListener("change", () => {
        const v = parseTime(ein.value);
        if (!(v > a.t) || (this.rec && v > this.rec.duration)) { toast("End must be after the start and within the recording."); ein.value = fmtTime(a.tEnd, 1); return; }
        this._editAdded(a, { tEnd: v }, true);
      });
      const eh = el("button", "rv-icon", "⟲"); eh.type = "button"; eh.title = "Set end to playhead";
      eh.addEventListener("click", () => {
        const v = this.h.getTime();
        if (!(v > a.t)) { toast("The playhead must be after the start."); return; }
        this._editAdded(a, { tEnd: v }, true);
      });
      top.append(ein, eh);
    }
    top.append(go, sel, del);
    const txt = el("input", "rv-textin"); txt.value = a.text; txt.maxLength = 300; txt.setAttribute("aria-label", beeps ? "Beeps text" : "Spoken text");
    const tsaved = el("span", "rv-saved");
    const saveText = () => {
      const v = txt.value.trim();
      if (!v) { toast("Text can't be empty."); txt.value = a.text; return; }
      if (v !== a.text) this._editAdded(a, { text: v }, false, tsaved);
    };
    txt.addEventListener("change", saveText);
    li.append(top, el("div", "rv-textrow"));
    li.lastChild.append(txt, tsaved);
    li.append(this._noteBox(rk, a, a.note, false));
    return li;
  }

  _roleSelect(value) {
    const sel = el("select", "rv-rolesel");
    for (const r of ADD_ROLES) sel.add(new Option(r, r));
    sel.value = value; sel.setAttribute("aria-label", "Role");
    return sel;
  }

  /** Fields for moving an added entry to start `t`; a beeps entry keeps its length (clamped to the recording). */
  _moveFields(a, t) {
    if (!isBeeps(a)) return { t };
    const end = Math.min(t + (a.tEnd - a.t), this.rec?.duration ?? Infinity);
    return end > t ? { t, tEnd: end } : { t };
  }

  _rowEl(rk) { return [...this.list.children].find((n) => n.dataset.rk === rk) ?? null; }
  _refreshRow(rk) {
    const old = this._rowEl(rk);
    const it = this.items.find((x) => x.rk === rk);
    if (!old || !it) return;
    const fresh = this._row(it);
    if (old.classList.contains("cur")) fresh.classList.add("cur");
    old.replaceWith(fresh);
    this._header();
    this._others(this._matchedIds());
  }
  _annOfRow(rk) {
    if (rk.startsWith("ev:")) { const ev = this.items.find((x) => x.rk === rk)?.ev; return ev ? this.vmap.get(this._evKey(ev)) : undefined; }
    return this.anns.find((x) => `add:${x.id}` === rk);
  }
  _rkOf(a) { return a.kind === "added" ? `add:${a.id}` : `ev:${this._annKey(a)}`; }

  // ------------------------------------------------------------ writes
  _send(fn) { this.queue = this.queue.then(fn).catch(() => {}); return this.queue; }
  _base() { return `/api/recordings/${encodeURIComponent(this.rec.id)}/reviews`; }
  _debounce(rk, fn) {
    clearTimeout(this.timers.get(rk)?.id);
    const id = setTimeout(() => { this.timers.delete(rk); fn(); }, SAVE_DELAY_MS);
    this.timers.set(rk, { id, fn });
  }
  _flush(rk) {
    const t = this.timers.get(rk);
    if (!t) return;
    clearTimeout(t.id); this.timers.delete(rk); t.fn();
  }

  /** PUT {fields} for annotation `a` (already mutated locally); revert on failure. */
  _saveFields(a, fields, indicator) {
    const rec = this.rec;
    return this._send(async () => {
      if (a.dead) return;
      try {
        const res = await api(`/api/recordings/${encodeURIComponent(rec.id)}/reviews/${a.id}`, { method: "PUT", body: fields });
        a.updatedAt = res.updatedAt;
        if (indicator) { indicator.textContent = "saved ✓"; setTimeout(() => { if (indicator.textContent === "saved ✓") indicator.textContent = ""; }, 1500); }
      } catch {
        if (indicator) indicator.textContent = "not saved";
        await this.reload();
      }
    });
  }

  toggleVerdict(ev, verdict) {
    if (!this.run || !this.rec) { toast("Load a run first.", "info"); return; }
    const key = this._evKey(ev), rk = `ev:${key}`;
    const cur = this.vmap.get(key);
    if (cur && cur.verdict === verdict) { this._delete(cur); return; }
    if (cur) {
      cur.verdict = verdict; delete cur.auto;       // v26.2.14: the user took over an auto-counted verdict
      this._refreshRow(rk);
      this.h.changed?.();
      this._send(async () => {
        if (cur.dead) return;
        try { await api(`${this._base()}/${cur.id}`, { method: "PUT", body: { verdict } }); }
        catch { await this.reload(); }
      });
      return;
    }
    const snapshot = {};
    for (const k of ["t", "text", "role", "trackId", "urgency", "clock", "clockText", "type", "tEnd", "label", "minSteps", "clockText", "predicted"]) if (ev[k] !== undefined) snapshot[k] = ev[k];
    const run = this.run, rec = this.rec;
    const draft = this.drafts.get(rk) ?? "";
    this.drafts.delete(rk);
    const a = { id: `tmp-${Math.random().toString(16).slice(2)}`, kind: "verdict", verdict, note: draft, t: ev.t, event: snapshot,
      runId: run.id, collisionId: run.collisionId ?? undefined, collisionVersion: run.collisionVersion ?? null };
    this.anns.push(a); this._reindex();
    this._refreshRow(rk);
    this._send(async () => {
      if (a.dead) return;
      try {
        const res = await api(this._base(), { method: "POST", body: { kind: "verdict", verdict, note: draft, t: ev.t, event: snapshot, runId: run.id, collisionId: run.collisionId ?? undefined, collisionVersion: run.collisionVersion ?? undefined } });
        const localNote = a.note, localVerdict = a.verdict;
        const { autoCreated, ...stored } = res;
        Object.assign(a, stored);
        this._addAuto(autoCreated);
        a.verdict = localVerdict; a.note = localNote;
        if (localVerdict !== res.verdict) await api(`${this._base()}/${a.id}`, { method: "PUT", body: { verdict: localVerdict } });
        if (localNote !== res.note) await api(`${this._base()}/${a.id}`, { method: "PUT", body: { note: localNote } });
      } catch {
        a.dead = true;
        if (this.rec === rec) await this.reload();
      }
    });
  }

  /** v26.2.14: the earlier notifications the server counted correct when this one was reviewed (`auto: true`). */
  _addAuto(list) {
    if (!list?.length) return;
    const have = new Set(this.anns.filter((x) => x.kind === "verdict" && x.runId).map((x) => this._annKey(x)));
    for (const x of list) if (!have.has(this._annKey(x))) this.anns.push(x);
    this.anns.sort((x, y) => x.t - y.t); this._reindex(); this.render();
  }

  _delete(a, confirmMsg) {
    if (confirmMsg && !confirm(confirmMsg)) return;
    const rk = this._rkOf(a);
    this.anns = this.anns.filter((x) => x !== a); this._reindex();
    this.expanded.delete(rk);
    this.render();
    this._send(async () => {
      if (a.dead) return;
      try { await api(`${this._base()}/${a.id}`, { method: "DELETE" }); a.dead = true; }
      catch { await this.reload(); }
    });
  }

  _editAdded(a, fields, rerender, indicator) {
    const rk = this._rkOf(a);
    Object.assign(a, fields);
    this.h.changed?.();
    if (rerender) this.render(); else this._refreshRow(rk);
    this._saveFields(a, fields, indicator);
  }

  // ------------------------------------------------------------ add form
  // §12.2: opening always takes the current playhead; while paused the time follows every seek
  // and frame step ("↻ following playhead"); submit/cancel fully reset the form. Typing in the
  // time field stops the tracking until the next seek, pause or a click on "⟲ playhead".
  _fmtT() { return fmtTime(this.formT, 1); }
  _setFormTime(t) {
    this.formT = t; this.followPlayhead = true;
    $("#rvAddT").value = this._fmtT();
    if (!this.endTouched) this._resetEnd();
    this._resetAuto(); this._followUi();
  }
  /** The form's time: the exact playhead while the field is untouched, else what was typed. */
  _formTime() {
    const typed = parseTime($("#rvAddT").value);
    return this.formT !== null && $("#rvAddT").value === this._fmtT() ? this.formT : typed;
  }
  _addType() { return $("#rvAddType").value; }
  /** Beeps end: default start + 3 s (clamped to the recording) until the user edits the end field. */
  _resetEnd() {
    const dur = this.rec?.duration ?? Infinity;
    this.formEnd = this.formT === null ? null : Math.min(this.formT + DEFAULT_BEEP_S, dur);
    $("#rvAddEnd").value = this.formEnd === null ? "" : fmtTime(this.formEnd, 1);
  }
  _formEnd() {
    const typed = parseTime($("#rvAddEnd").value);
    return this.formEnd !== null && $("#rvAddEnd").value === fmtTime(this.formEnd, 1) ? this.formEnd : typed;
  }
  _typeUi() { $("#rvAddEndRow").hidden = this._addType() !== "beeps"; }
  _followUi() {
    $("#rvAddFollow").hidden = $("#rvAddForm").hidden || !(this.followPlayhead && this.h.isPaused());
  }

  openAdd() {
    if (!this.rec) return;
    $("#rvAddForm").hidden = false;
    this._setFormTime(this.h.getTime());
    $("#rvAddText").focus();
  }
  closeAdd() {
    $("#rvAddForm").hidden = true;
    $("#rvAddT").value = ""; $("#rvAddText").value = ""; $("#rvAddNote").value = "";
    $("#rvAddRole").value = "danger";
    $("#rvAddType").value = "speech"; $("#rvAddEnd").value = ""; this.formEnd = null; this.endTouched = false; this._typeUi();
    this.formT = null; this.followPlayhead = false; this.addToken++;
    this._resetAuto(); this._followUi();
  }

  /** app.js calls this on play / pause / seeked / frame step: a paused playhead drives the add form's time. */
  playheadChanged() {
    if ($("#rvAddForm").hidden) return;
    // A beeps entry has two times (start, end), so a seek must not drag them: use ⟲ playhead / end from playhead.
    if (!this.h.isPaused() || this._addType() === "beeps") { this._followUi(); return; }
    const t = this.h.getTime();
    if (this.formT === null || t !== this.formT || !this.followPlayhead) this._setFormTime(t);
    else this._followUi();
  }
  _resetAuto() { this.cand = null; const i = $("#rvAddAutoInfo"); i.hidden = true; i.textContent = ""; }

  _autoInfo(msg) { const i = $("#rvAddAutoInfo"); i.textContent = msg; i.hidden = false; }

  /** Auto-fill (v26.2.4): (1) the form time becomes the playhead (the paused frame), always; (2) the highest-priority object of that analysed
   *  frame is picked (role final > danger > feature > context > none, then safety level, then fewest steps); (3) the phrase, role and type
   *  are filled in. It never saves: the user corrects by hand and presses Add. Repeated clicks at the same time cycle to the next candidate. */
  async autofill() {
    const t = this.h.getTime();
    if (!(t >= 0)) { toast("No playhead time."); return; }
    if (this.formT !== t || $("#rvAddT").value !== this._fmtT()) this._setFormTime(t);      // typed or stale time: the playhead wins
    $("#rvAddType").value = this._addType() === "beeps" ? "beeps" : "speech"; this._typeUi();
    if (!this.cand || this.cand.t !== t) {
      const btn = $("#rvAddAuto"), token = ++this.addToken;
      btn.disabled = true; btn.classList.add("busy"); const label = btn.textContent; btn.textContent = "…";
      let frame;
      try {
        if (!this.run && !(await this.h.ensureRun?.(t))) { this._autoInfo("No analysed run covers this time: analyse the recording first."); toast("No analysed run covers this time.", "info"); return; }
        frame = await this.h.getFrame(t);
      } finally { btn.disabled = false; btn.classList.remove("busy"); btn.textContent = label; }
      if (token !== this.addToken || $("#rvAddForm").hidden) return; // form was reset meanwhile
      if (!frame) { this._autoInfo("No analysed frame at this time (outside the run range)."); toast("No analysed frame at this time (outside the run range).", "info"); return; }
      this.cand = { t, list: orderCandidates(frame, this.h.levelOf), i: -1 };
    }
    const c = this.cand;
    if (!c.list.length) { this._autoInfo("nothing detected at this time"); toast("nothing detected at this time", "info"); return; }
    c.i = (c.i + 1) % c.list.length;
    const it = c.list[c.i];
    let { text, role } = fillFor(it, this.h.getTemplates());
    if (this._addType() === "beeps") text = `beeps · ${it.label ?? it.className ?? "object"} at ${it.clockText ?? it.clock ?? "?"}`;
    $("#rvAddText").value = text.slice(0, 300);
    $("#rvAddRole").value = role;
    this._autoInfo(`${c.i + 1}/${c.list.length} · ${it.className ?? it.label} · ${it.role ?? "none"}`);
  }

  async submitAdd() {
    if (!this.rec) return;
    const t = this._formTime(), text = $("#rvAddText").value.trim();
    if (!(t >= 0) || t > this.rec.duration) { toast("Time must be within the recording."); return; }
    const type = this._addType();
    if (!text) { toast(type === "beeps" ? "Enter a description of the beeps, e.g. beeps · pole at 12." : "Enter the phrase that should have been spoken."); $("#rvAddText").focus(); return; }
    const body = { kind: "added", type, t, text, role: $("#rvAddRole").value, note: $("#rvAddNote").value };
    if (type === "beeps") {
      const tEnd = this._formEnd();
      if (!(tEnd > t) || tEnd > this.rec.duration) { toast("End must be after the start and within the recording."); return; }
      body.tEnd = tEnd;
    }
    if (this.run) { body.runId = this.run.id; body.collisionId = this.run.collisionId ?? undefined; body.collisionVersion = this.run.collisionVersion ?? undefined; }
    const btn = $("#rvAddSubmit"); btn.disabled = true;
    try {
      const { autoCreated, ...a } = await api(this._base(), { method: "POST", body });
      this._addAuto(autoCreated);
      this.anns.push(a); this.anns.sort((x, y) => x.t - y.t); this._reindex();
      this.closeAdd(); this.render();
      this.lastT = a.t; this.curIdx = -2; this.highlight(a.t);
    } catch { /* toasted; keep the form */ }
    finally { btn.disabled = false; }
  }

  // ------------------------------------------------------------ playback
  _seek(t) { this.h.pause(); this.h.seek(t + 0.001); }

  highlight(t) {
    this.lastT = t;
    const i = lastAtOrBefore(this.items, t);
    if (i === this.curIdx) return;
    this.list.children[this.curIdx]?.classList.remove("cur");
    this.curIdx = i;
    const row = this.list.children[i];
    if (!row) return;
    row.classList.add("cur");
    const a = document.activeElement;
    if (a && this.list.contains(a) && /^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName)) return; // don't yank while typing
    revealRow(row, this.list);
  }

  // ------------------------------------------------------------ wiring
  _wire() {
    const sel = $("#rvAddRole");
    for (const r of ADD_ROLES) sel.add(new Option(r, r));
    sel.value = "danger";
    $("#rvAddBtn").addEventListener("click", () => ($("#rvAddForm").hidden ? this.openAdd() : this.closeAdd()));
    $("#rvRetrain").addEventListener("click", () => this.retrain());
    $("#rvAuditBtn").addEventListener("click", () => this.toggleAudit());
    const fsel = $("#rvAuditFilter");
    for (const [v, label] of FILTERS) fsel.add(new Option(label, v));
    fsel.addEventListener("change", () => { this.auditFilter = fsel.value; this.render(); });
    $("#rvAddEnd").addEventListener("input", () => { this.endTouched = true; });
    $("#rvAddType").addEventListener("change", () => { this._typeUi(); if (this._addType() === "beeps") { this.followPlayhead = false; this._followUi(); } if (this._addType() === "beeps" && this.formEnd === null) this._resetEnd(); });
    $("#rvAddEndHead").addEventListener("click", () => { const v = this.h.getTime(); this.formEnd = v; this.endTouched = true; $("#rvAddEnd").value = fmtTime(v, 1); });
    $("#rvAddHead").addEventListener("click", () => this._setFormTime(this.h.getTime()));
    $("#rvAddT").addEventListener("input", () => { this.followPlayhead = false; this._resetAuto(); this._followUi(); });
    $("#rvAddAuto").addEventListener("click", () => this.autofill());
    $("#rvAddCancel").addEventListener("click", () => this.closeAdd());
    $("#rvAddSubmit").addEventListener("click", () => this.submitAdd());
    $("#rvAddText").addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); this.submitAdd(); } });
    $("#rvAddForm").addEventListener("keydown", (e) => { if (e.key === "Escape") this.closeAdd(); });
    for (const [id, tid] of [["#rvPrev", "stepBack"], ["#rvPlay", "playBtn"], ["#rvNext", "stepFwd"]]) {
      $(id).addEventListener("click", () => this.h.transport(tid));
    }
    // c / x / r on the highlighted event row; a opens "add at playhead".
    window.addEventListener("keydown", (e) => {
      if (e.ctrlKey || e.metaKey || e.altKey) return;
      const t = e.target;
      if (t && (t.tagName === "INPUT" && t.type !== "checkbox" && t.type !== "range" || t.tagName === "SELECT" || t.tagName === "TEXTAREA")) return;
      const k = e.key.toLowerCase();
      if (k === "a") { e.preventDefault(); this.openAdd(); return; }
      const v = { c: "correct", x: "incorrect", r: "remove" }[k];
      if (!v) return;
      const it = this.items[this.curIdx];
      if (it?.ev) { e.preventDefault(); this.toggleVerdict(it.ev, v); }
    });
    // Row text toggles the note box for unreviewed rows.
    this.list.addEventListener("click", (e) => {
      const txt = e.target.closest(".rv-text");
      const row = txt?.closest(".rv-row");
      if (!row || !row.dataset.rk?.startsWith("ev:")) return;
      const rk = row.dataset.rk;
      if (this._annOfRow(rk)) return; // note is always visible once reviewed
      if (this.expanded.has(rk)) this.expanded.delete(rk); else this.expanded.add(rk);
      this._refreshRow(rk);
      if (this.expanded.has(rk)) this._rowEl(rk)?.querySelector("textarea")?.focus();
    });
  }
}
