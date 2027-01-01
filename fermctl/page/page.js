// The page of the fermentation controller, made to pass for a part of BrewCalc (FC17): its top bar, readout, cards, tables and
// dialogs, with its words where it has them. The logs are in here, the programmes in runs.js, the settings in settings.js. The page itself never talks to the ITC.
// Times are shown in local time and kept in UTC, as whole seconds since 1970.
import { BOX, DAY, LEAST, at, clock, degrees, draw, dropped, full, moved, zoomed } from "./graph.js";
import { programmes } from "./runs.js";
import { settings } from "./settings.js";

const NOW_S = 15, LOGS_S = 60;
const RANGES = [[DAY, "24 h"], [3 * DAY, "3 days"], [7 * DAY, "7 days"]];
const S = { now: null, seen: 0, logs: [], id: null, range: null, view: null, graph: null, held: null, fresh: null, lost: false };
const $ = (id) => document.getElementById(id);

// as BrewCalc's own (cards.js, app.js), but a style goes in through the script: the page allows none in its HTML
function h(tag, attrs = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "value") el.value = v;
    else if (k === "checked" || k === "disabled" || k === "selected") el[k] = !!v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const c of kids.flat(Infinity)) if (c !== null && c !== undefined && c !== false) el.append(c instanceof Node ? c : String(c));
  return el;
}

function dialog(title, body, actions) {
  const d = h("dialog", { class: "dlg" }), msg = h("div", { class: "fmsg warn", hidden: true });
  const close = () => { d.close(); d.remove(); };
  d.append(h("h3", {}, title), ...body.flat().filter(Boolean), msg,
    h("div", { class: "acts" }, actions.map(([label, fn, cls = "on"]) => h("button", { class: cls, onclick: async (e) => {
      const b = e.currentTarget;
      b.disabled = true; msg.hidden = true;
      try { if (await fn()) close(); } catch (err) { msg.hidden = false; msg.textContent = err.message; }
      b.disabled = false;
    } }, label)), h("button", { onclick: close }, actions.length ? "Cancel" : "Close")));
  d.addEventListener("cancel", close);
  document.body.append(d);
  d.showModal();
  return close;
}

function notice(text, kind = "error") {
  const n = h("div", { class: `notice ${kind}` }, h("span", {}, text), h("button", { class: "x", "aria-label": "Close", onclick: () => n.remove() }, "×"));
  $("notes").replaceChildren(n);
  if (kind === "ok") setTimeout(() => n.remove(), 10000);
}

// ---------------------------------------------------------------- the API

async function ask(path, body) {
  let r;
  try {
    r = await fetch(`/api/${path}`, body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  } catch (e) { online(false); throw new Error("The controller does not answer."); }
  online(true);
  if (r.ok) return r;
  const said = await r.json().catch(() => ({}));
  throw Object.assign(new Error(said.error || `The controller answered ${r.status}.`), { status: r.status, said });
}
const get = async (path) => (await ask(path)).json();
const post = async (path, body = {}) => (await ask(path, body)).json();

function online(yes) {
  if (S.lost === !yes) return;
  S.lost = !yes;
  paintNow();
}

// ---------------------------------------------------------------- words

const c1 = (v) => (typeof v === "number" ? v.toFixed(1) : "–");
const count = (n) => n.toLocaleString("en-GB");
const many = (n, one, more = `${one}s`) => `${count(n)} ${n === 1 ? one : more}`;
const long = (s) => (s < 120 ? `${Math.round(s)} s` : s < 7200 ? `${Math.round(s / 60)} min` : s < 2 * DAY ? `${(s / 3600).toFixed(1)} h` : `${(s / DAY).toFixed(1)} days`);
const box = (t) => (t ? full(t).replace(" ", "T") : "");
const unbox = (v) => { const ms = new Date(v).getTime(); return v && Number.isFinite(ms) ? Math.floor(ms / 1000) : null; };
const ids = (v) => v.split(/[\s,;]+/).filter(Boolean);
// the time on the controller now, also between two answers
const here = () => (S.now && S.now.now ? S.now.now + Math.round((performance.now() - S.seen) / 1000) : Math.floor(Date.now() / 1000));
const current = () => S.logs.find((l) => l.id === S.id) || null;
const device = () => (current() ? current().device_id : S.now.device.id);

const P = programmes({ S, h, dialog, notice, get, post, here, box, unbox, long, c1, count, width: () => graphWidth(), repaint: () => paintNow() });
const C = settings({ S, h, dialog, notice, get, post, full, saved: async () => { await tick(true); P.fresh(); } });

// ---------------------------------------------------------------- now

function paintNow() {
  const n = S.now, e = $("engine");
  if (!n) return;
  const [cls, text] = S.lost ? ["failed", "No connection"] : n.logger === "stopped" ? ["failed", "Logger: stopped"] : n.logger !== "ok" ? ["warn", "ITC does not answer"]
    : n.now === null ? ["warn", "Clock not set"] : ["ready", "Logger: running"];
  e.className = `engine ${cls}`;
  e.textContent = text;
  $("version").textContent = n.version;
  $("simulated").hidden = !n.device.simulated;
  const o = n.outside, [ocls, otext] = OUTSIDE[o ? o.state : "off"];
  $("outside").hidden = !o || S.lost;
  $("outside").className = `engine ${ocls}`;
  $("outside").textContent = otext;
  const cell = (k, cls2, v, i) => h("div", { class: "cell" }, h("span", { class: "k" }, k), h("b", { class: cls2 }, v), h("i", {}, i));
  const l = n.last, ok = l && n.logger === "ok" && !S.lost, open = S.logs.find((x) => x.t1 === null), t = here();
  const ago = l && l.t ? `${full(l.t).slice(0, 10) === full(t).slice(0, 10) ? "" : `${full(l.t).slice(0, 10)} `}${clock(l.t)}` : "";
  const age = n.age_s === null ? "" : `, ${long(n.age_s + (performance.now() - S.seen) / 1000)} ago`;
  const off = ["no reading", l && l.t ? `last ${c1(l.temp_c)} °C at ${ago}` : "none so far"];
  const out = ok ? l.output : null;
  $("readout").classList.toggle("dim", S.lost);
  $("readout").replaceChildren(
    ok ? cell("temperature", "temp", `${c1(l.temp_c)} °C`, l.t ? `at ${ago}${age}` : `time not known yet${age}`) : cell("temperature", "gone", ...off),
    ok ? cell("set point", null, `${c1(l.set_c)} °C`, l.heat_diff === null || l.cool_diff === null ? "" : `heats at ${c1(l.set_c - l.heat_diff)}, cools at ${c1(l.set_c + l.cool_diff)}`)
      : cell("set point", null, "–", l ? `last ${c1(l.set_c)} °C` : ""),
    !ok ? cell("output", null, "–", "not known now") : out === null ? cell("output", null, "–", "the ITC does not say")
      : cell("output", out, [h("span", { class: "dot" }), out], l.output_since ? `since ${clock(l.output_since)}, ${long(Math.max(0, t - l.output_since))}` : ""),
    ((c) => cell("programme", c[1], c[0], c[2]))(P.cell()),
    cell("last 24 h", null, n.day ? `${c1(n.day[0])}–${c1(n.day[1])}` : "–", n.day ? "°C, lowest and highest" : ""),
    open ? cell("running log", null, `day ${Math.max(0, (t - open.t0) / DAY).toFixed(1)}`, open.name) : cell("running log", null, "none", `readings are kept for ${n.keep_days} days`),
    alarms(ok ? l.temp_c : null));
}

// The ITC's own alarms: read, and never written. beer: null without a reading, and then nobody knows whether it beeps.
function alarms(beer) {
  const cell = (cls, v, i) => h("div", { class: "cell", title: "AL and AH, as set at the ITC. They can be changed only there" }, h("span", { class: "k" }, "ITC alarms"), h("b", { class: cls }, v), h("i", {}, i));
  if (!S.now.alarms) return cell(null, "–", "not read yet");
  const [low, high] = S.now.alarms, at = beer === null ? "" : beer <= low ? "low" : beer >= high ? "high" : "";
  return cell(at ? "gone" : null, `${low} to ${high}`, at ? `it beeps: ${c1(beer)} °C is too ${at}` : "°C, beeps when outside");
}

async function loggerDialog() {
  const r = await get("logger");
  dialog("Logger", [
    h("table", { class: "tbl w" }, r.checks.map((c) => h("tr", {}, h("td", {}, h("span", { class: `badge ${c.good ? "on-now" : "error"}` }, c.good ? "pass" : "FAIL")), h("td", { class: "l fill" }, c.text)))),
    h("table", { class: "tbl w" }, r.about.map(([k, v]) => h("tr", {}, h("td", { class: "k" }, k), h("td", { class: "l fill" }, v)))),
  ], []);
}

const OUTSIDE = { on: ["ready", "Outside: on"], going: ["warn", "Outside: switching off"], stuck: ["failed", "Outside: STILL ON"], off: ["", "Outside: off"] };

function outsideDialog() {
  const o = S.now.outside, code = (t) => h("b", {}, t);
  if (o.state === "off") return dialog("Outside access is off", [h("p", {}, "This page opens at home only. To switch it on again, on the Pi: ", code("sudo fermctl-outside on"))], []);
  const now = o.here ? "You are using it now: this page stops answering at once, and you can only switch it on again at home."
    : "This page goes on working at home. To switch it on again you need the Pi's command line.";
  return dialog("Switch outside access off?", [
    h("p", {}, "Away from home, this page is reached through Tailscale, by the devices that you let in. After this nobody reaches it, also after a restart of the Pi."), h("p", {}, now),
    h("p", {}, "The readings and a running programme go on."),
    o.state === "stuck" && h("div", { class: "fmsg warn" }, "It was asked for, and it is still on. On the Pi: ", code("sudo fermctl-outside off"))],
  [["Switch it off", async () => { S.now.outside = await post("outside/off"); paintNow(); return true; }, "del"]]);
}

// ---------------------------------------------------------------- the graph

// Where the graph may go: over the log, or over the readings that are kept.
function bounds() {
  const l = current();
  if (l) return { lo: l.t0, hi: l.t1 === null ? Math.max(here(), l.t0 + 60) : l.t1 };
  const hi = here();
  return { lo: Math.min(hi - 60, Math.max(S.now.first_t || hi - DAY, hi - S.now.keep_days * DAY)), hi };
}

// The range chosen, at the end of what there is; or where it was, if `keep`.
function place(keep = false) {
  const { lo, hi } = bounds(), w = S.range === null ? hi - lo : Math.min(S.range, hi - lo);
  S.view = keep && S.view && S.range !== null ? moved({ t0: S.view.t0, t1: S.view.t0 + w }, 0, lo, hi) : { t0: hi - w, t1: hi };
}

let asked = 0;
async function loadGraph() {
  const mine = ++asked, { lo, hi } = bounds(), v = S.view, w = v.t1 - v.t0, width = graphWidth();
  const from = Math.max(lo, v.t0 - w), to = Math.min(hi, v.t1 + w);            // as much again on each side, to drag into
  const g = await get(`graph?device=${device()}&from=${from}&to=${to}&view_from=${v.t0}&view_to=${v.t1}&width=${Math.round(width * (to - from) / w)}`);
  if (mine !== asked || S.held) return;                                         // overtaken by a later one
  S.graph = g;
  paintGraph();
  paintStats();
}

const graphWidth = () => Math.max(560, ($("graph") ? $("graph").parentNode.clientWidth : 900) - 24);
const marksOf = (l) => (l ? l.marks.map((m, i) => ({ ...m, n: i + 1 })) : []);
// as they are drawn: one that is being dragged where it is held, under its old number until it is let go
const marksDrawn = (l) => marksOf(l).map((m) => (S.held && S.held.mark && S.held.mark.id === m.id ? { ...m, t: S.held.t, lit: true } : { ...m, lit: m.id === S.fresh }));

function paintGraph(scale = null) {
  const wrap = $("graph"), l = current();
  if (!wrap || !S.graph) return;
  const pan = S.range !== null;
  const was = wrap.querySelector("svg"), focus = was && document.activeElement === was;
  if (was) was.remove();
  wrap.insertAdjacentHTML("afterbegin", draw(S.graph, S.view, { width: graphWidth(), marks: marksDrawn(l), zero: l && !pan ? l.t0 : null, scale, pan }));
  if (S.held && !S.held.mark) wrap.querySelector("svg").classList.add("held");
  if (focus) wrap.querySelector("svg").focus();
}

function paintStats() {
  const v = S.graph.view, kv = (k, x) => h("span", { class: "kv" }, h("span", { class: "k" }, k), h("b", {}, x)), known = S.graph.output_known;
  $("stats").replaceChildren(kv("lowest", `${c1(v.low)} °C`), kv("highest", `${c1(v.high)} °C`), kv("mean", `${c1(v.mean)} °C`),
    kv("heated", known ? long(v.heated_s) : "–"), kv("cooled", known ? long(v.cooled_s) : "–"));
  const { lo, hi } = bounds();
  for (const [id, end] of [["back", S.view.t0 <= lo], ["on", S.view.t1 >= hi - 60]]) if ($(id)) $(id).disabled = end;
}

const timeAt = (x) => S.view.t0 + ((x - BOX.L) / (graphWidth() - BOX.L - BOX.R)) * (S.view.t1 - S.view.t0);

function hover(e) {
  const wrap = $("graph"), svg = wrap.querySelector("svg"), tip = wrap.querySelector(".tip"), r = svg.getBoundingClientRect();
  const x = e.clientX - r.left, y = e.clientY - r.top, hov = svg.querySelector(".hov");
  const inside = x >= BOX.L && x <= graphWidth() - BOX.R && y <= BOX.B && !S.held;
  const p = inside && S.graph ? at(S.graph, timeAt(x)) : null;
  tip.hidden = !p;
  hov.setAttribute("visibility", p ? "visible" : "hidden");
  if (!p) return;
  const [lo, hi] = degrees(S.graph, S.view), l = current(), t = p.gap ? timeAt(x) : p.t;
  const X = (u) => BOX.L + ((u - S.view.t0) / (S.view.t1 - S.view.t0)) * (graphWidth() - BOX.L - BOX.R), cy = p.gap ? 0 : BOX.T + (1 - (p.c - lo) / (hi - lo)) * (BOX.B - BOX.T);
  const line = hov.querySelector("line"), dot = hov.querySelector("circle");
  line.setAttribute("x1", X(t)); line.setAttribute("x2", X(t));
  dot.setAttribute("visibility", p.gap ? "hidden" : "inherit"); dot.setAttribute("cx", X(t)); dot.setAttribute("cy", cy);
  tip.replaceChildren(`${full(t)}${l ? `, day ${((t - l.t0) / DAY).toFixed(1)}` : ""}`, h("br"),
    p.gap ? h("b", {}, `no readings for ${long(p.gap.t1 - p.gap.t0)}`) : h("b", {}, `${c1(p.c)} °C`),
    ...(p.gap ? [h("br"), p.gap.why.join("; ") || "not explained"] : [`, set ${c1(p.set)}${p.output ? `, ${p.output}` : ""}`, ...(p.aim ? [h("br"), `programme: ${{ ramp: "ramp", hold: "hold", high: "limit high", low: "limit low" }[p.aim.kind]} ${p.aim.c.toFixed(1)}`] : [])]));
  tip.style.top = p.gap || cy > (BOX.T + BOX.B) / 2 ? `${BOX.T + 8}px` : `${BOX.B - (p.aim ? 64 : 48)}px`;
  tip.style.left = `${X(t) > r.width - 270 ? X(t) - tip.offsetWidth - 12 : X(t) + 12}px`;
}

// The note that was just placed stands out for a moment.
function light(id) {
  S.fresh = id;
  setTimeout(() => { if (S.fresh === id) { S.fresh = null; if (!S.held) paintGraph(); } }, 6000);
}

// The time, and what was read then, beside a note that is being dragged.
function placing() {
  const wrap = $("graph"), tip = wrap.querySelector(".tip"), l = current(), { t } = S.held, p = at(S.graph, t);
  tip.replaceChildren(h("b", {}, full(t)), `, day ${((t - l.t0) / DAY).toFixed(1)}`, h("br"), !p ? "" : p.gap ? "no readings" : `${c1(p.c)} °C, set ${c1(p.set)}`);
  tip.hidden = false;
  const x = BOX.L + ((t - S.view.t0) / (S.view.t1 - S.view.t0)) * (graphWidth() - BOX.L - BOX.R);
  const [lo, hi] = S.held.scale;                         // clear of the line: below it if that is in the upper half
  tip.style.top = p && p.c > (lo + hi) / 2 ? `${BOX.B - 48}px` : `${BOX.T + 8}px`;
  tip.style.left = `${x > graphWidth() - 270 ? x - tip.offsetWidth - 12 : x + 12}px`;
}

function graphBox() {
  const wrap = h("div", { class: "gwrap", id: "graph" }, h("div", { class: "tip", hidden: true }));
  let raf = 0;
  wrap.addEventListener("pointerdown", (e) => {
    if (e.button || !S.graph || !e.target.closest("svg")) return;
    const flag = e.target.closest(".g-num"), l = current();
    if (flag && l) {                                     // a note, in any view, the whole log too
      const mark = marksOf(l).find((m) => String(m.n) === flag.dataset.m);
      S.held = { x: e.clientX, mark, t: mark.t, moved: false, scale: degrees(S.graph, S.view) };
      wrap.classList.add("placing");
      wrap.setPointerCapture(e.pointerId);
      e.preventDefault();
      return;
    }
    if (S.range === null) return;
    S.held = { x: e.clientX, t0: S.view.t0, moved: false, scale: degrees(S.graph, S.view) };
    wrap.setPointerCapture(e.pointerId);
    e.preventDefault();
  });
  wrap.addEventListener("pointermove", (e) => {
    if (!S.held) { if (wrap.querySelector("svg")) hover(e); return; }
    if (S.held.mark) {
      const dx = e.clientX - S.held.x, b = bounds();
      if (Math.abs(dx) > 3) S.held.moved = true;
      if (!S.held.moved) return;
      S.held.t = dropped(S.held.mark.t, dx, S.view, graphWidth(), b.lo, b.hi);
      cancelAnimationFrame(raf);
      raf = requestAnimationFrame(() => { if (S.held) { paintGraph(S.held.scale); placing(); } });
      return;
    }
    const by = S.held.x - e.clientX, { lo, hi } = bounds(), w = S.view.t1 - S.view.t0;
    if (Math.abs(by) > 3) S.held.moved = true;
    if (!S.held.moved) return;
    S.view = moved({ t0: S.held.t0, t1: S.held.t0 + w }, (by / (graphWidth() - BOX.L - BOX.R)) * w, lo, hi);
    cancelAnimationFrame(raf);
    raf = requestAnimationFrame(() => S.held && paintGraph(S.held.scale));
  });
  const letGo = async (keep) => {
    const { mark, t, moved: went } = S.held;
    S.held = null;
    cancelAnimationFrame(raf);
    wrap.classList.remove("placing");
    wrap.querySelector(".tip").hidden = true;
    if (!went && keep) { markDialog(current(), mark); return; }
    if (!went || !keep || t === mark.t) { paintGraph(); return; }
    const l = current(), here1 = l.marks.find((m) => m.id === mark.id);
    if (here1) here1.t = t;                              // stays where it was dropped while the controller answers
    light(mark.id);
    paintGraph();
    try { await changed(await post(`marks/${mark.id}`, { t })); } catch (err) { if (here1) here1.t = mark.t; paintGraph(); notice(err.message); }
  };
  document.onkeydown = (e) => { if (e.key === "Escape" && S.held && S.held.mark) letGo(false); };
  const drop = (e) => {
    if (!S.held) return;
    if (S.held.mark) { letGo(e.type === "pointerup"); return; }
    const went = S.held.moved;
    S.held = null;
    cancelAnimationFrame(raf);
    S.view = { t0: Math.round(S.view.t0), t1: Math.round(S.view.t1) };
    paintGraph();
    if (went) loadGraph().catch((err) => notice(err.message));
  };
  wrap.addEventListener("wheel", (e) => {                // with Ctrl, which is also what two fingers on a touchpad send; without it the page scrolls
    if (!e.ctrlKey || !S.graph || !e.target.closest("svg")) return;
    e.preventDefault();
    const x = e.clientX - wrap.querySelector("svg").getBoundingClientRect().left;
    zoom(Math.exp(Math.max(-0.3, Math.min(0.3, e.deltaY * (e.deltaMode ? 0.1 : 0.01)))), timeAt(Math.max(BOX.L, Math.min(graphWidth() - BOX.R, x))), e);
    if (!S.held) hover(e);
  }, { passive: false });
  wrap.addEventListener("pointerup", drop);
  wrap.addEventListener("pointercancel", drop);
  wrap.addEventListener("pointerleave", () => { const tip = wrap.querySelector(".tip"), hov = wrap.querySelector(".hov"); tip.hidden = true; if (hov) hov.setAttribute("visibility", "hidden"); });
  return wrap;
}

function step(by) {
  const { lo, hi } = bounds(), m = moved(S.view, by * (S.view.t1 - S.view.t0), lo, hi);
  S.view = { t0: Math.round(m.t0), t1: Math.round(m.t1) };
  loadGraph().catch((err) => notice(err.message));
}

// Closer or wider, round the time `about`; by the buttons round now, if that is in view, else round the middle.
let later = 0;
function zoom(factor, about = null, e = null) {           // e: the mouse, if it was done with that
  if (S.held || !S.graph) return;
  const { lo, hi } = bounds(), l = current(), v = S.view, now = (!l || l.t1 === null) && v.t1 >= hi - 150;
  S.view = zoomed(v, factor, about !== null ? about : now ? v.t1 : (v.t0 + v.t1) / 2, lo, hi);
  S.range = S.view.t1 - S.view.t0 >= hi - lo ? null : S.view.t1 - S.view.t0;
  const pressed = document.activeElement && document.activeElement.id;
  $("ranges").replaceWith(ranges());
  if (pressed === "closer" || pressed === "wider") $(pressed).focus();
  paintGraph();                                          // at once with what is here, then with finer readings
  asked++;
  clearTimeout(later);
  later = setTimeout(() => loadGraph().then(() => { if (e && !S.held && !$("graph").querySelector(".tip").hidden) hover(e); }).catch((err) => notice(err.message)), 180);
}

function ranges() {
  const { lo, hi } = bounds(), list = RANGES.filter(([s]) => s < hi - lo);
  const go = (s) => { S.range = s; place(); $("ranges").replaceWith(ranges()); loadGraph().catch((err) => notice(err.message)); };
  return h("div", { class: "seg last", id: "ranges" },
    h("button", { id: "back", title: "Earlier", "aria-label": "Earlier", disabled: S.range === null, onclick: () => step(-1) }, "‹"),       // always there, so that the graph does not move while it is zoomed
    h("button", { id: "on", title: "Later", "aria-label": "Later", disabled: S.range === null, onclick: () => step(1) }, "›"),
    h("button", { id: "wider", title: "Zoom out (over the graph: Ctrl + mouse wheel)", "aria-label": "Zoom out", disabled: S.range === null, onclick: () => zoom(2) }, "−"),
    h("button", { id: "closer", title: "Zoom in (over the graph: Ctrl + mouse wheel)", "aria-label": "Zoom in", disabled: (S.range === null ? hi - lo : S.range) <= LEAST, onclick: () => zoom(0.5) }, "+"),
    list.map(([s, text]) => h("button", { class: s === S.range ? "on" : null, onclick: () => go(s) }, text)),
    h("button", { class: S.range === null ? "on" : null, onclick: () => go(null) }, current() ? "whole log" : "all"));
}

// ---------------------------------------------------------------- the log

const card = (title, extra, ...body) => h("section", { class: "card" }, h("header", {}, h("h2", {}, title), extra), h("div", { class: "inp" }, body));

async function changed(l) {                             // the API's answer to a change is the log as it now is
  const i = S.logs.findIndex((x) => x.id === l.id), old = S.logs[i];
  if (i < 0) S.logs.unshift(l); else S.logs[i] = l;
  if (l.id !== S.id) { paintNow(); paintLogs(); return; }
  if (old && (old.t0 !== l.t0 || old.t1 !== l.t1)) { place(true); render(); return; }
  paintHead(); paintMarks(); paintNow(); paintLogs(); paintGraph();
}

// Changes the log; when that would lose old readings the controller asks, and so does the page.
async function change(l, body) {
  try { await changed(await post(`logs/${l.id}`, body)); return true; } catch (err) {
    if (!err.said || !err.said.lost) throw err;
    return new Promise((done) => {
      dialog("Readings would be lost", [h("p", {}, err.message)], [["Change it all the same", async () => { await changed(await post(`logs/${l.id}`, { ...body, sure: true })); done(true); return true; }, "del"]]);
      document.querySelector("dialog:last-of-type").addEventListener("close", () => done(false));
    });
  }
}

// A box that saves when it is left; what the controller refuses goes back to what it was.
function field(l, name, el, read = (v) => v) {
  let was = el.value;
  el.addEventListener("change", async () => {
    try {
      const v = read(el.value);
      if (v === null) throw new Error("A date and a time.");
      if (!await change(l, { [name]: v })) { el.value = was; return; }
      was = el.value;
      if ($("saved")) { $("saved").textContent = "saved"; setTimeout(() => { if ($("saved")) $("saved").textContent = ""; }, 2500); }
    } catch (err) { notice(err.message); el.value = was; }
  });
  if (el.tagName === "INPUT") el.addEventListener("keydown", (e) => { if (e.key === "Enter") el.blur(); });
  return el;
}

function paintHead() {
  const l = current(), open = l.t1 === null;
  $("meta").textContent = [l.brew || "no brew", l.fermenters.length ? `${l.fermenters.length === 1 ? "fermenter" : "fermenters"} ${l.fermenters.join(", ")}` : null].filter(Boolean).join(" · ");
  $("state").replaceChildren(h("span", { class: open ? "chip priv" : "chip lock" }, open ? "running" : "closed"),
    h("span", { class: "k" }, `${full(l.t0)} to ${open ? "now" : full(l.t1)}, ${many(l.readings, "reading")}, ${l.gaps ? many(l.gaps, "gap") : "no gaps"}. Times are local; they are kept in UTC.`), h("span", { class: "sp" }),
    h("button", { class: "on", onclick: () => downloadDialog(current()) }, "Download…"),
    open ? h("button", { onclick: () => closeDialog(current()) }, "Close log…") : h("button", { title: "Take in the readings after its end too, until you close it again", onclick: () => openDialog(current()) }, "Run on…"),
    h("button", { class: "rmc", onclick: () => deleteDialog(current()) }, "Delete…"));
}

function paintMarks() {
  const l = current(), lit = (n, on) => () => { const g = document.querySelector(`#graph [data-m="${n}"]`); if (g) g.classList.toggle("lit", on); };
  const end = l.t1 === null ? Infinity : l.t1;
  $("marks").replaceChildren(l.marks.length ? h("table", { class: "tbl w" }, h("tr", {}, h("th", {}), h("th", { class: "l" }, "when"), h("th", {}, "day"), h("th", { class: "l fill" }, "note"), h("th", {})),
    marksOf(l).map((m) => h("tr", { class: m.t < l.t0 || m.t > end ? "out" : null, title: m.t < l.t0 || m.t > end ? "Outside the log, so not on the graph" : null, onmouseenter: lit(m.n, true), onmouseleave: lit(m.n, false) },
      h("td", {}, h("span", { class: "cid" }, m.n)), h("td", { class: "l wh" }, full(m.t)), h("td", { class: "o" }, ((m.t - l.t0) / DAY).toFixed(1)),
      h("td", { class: "l" }, h("button", { class: "nm", title: "Change this note", onclick: () => markDialog(l, m) }, m.text)),
      h("td", {}, h("button", { class: "x", title: "Remove this note", "aria-label": "Remove this note", onclick: () => dialog("Remove this note?", [h("p", {}, `${full(m.t)}: ${m.text}`)], [["Remove", async () => { await changed(await post(`marks/${m.id}/delete`)); return true; }, "del"]]) }, "×")))))
    : h("p", { class: "hint" }, "What happened and when: pitched, dry hopped, moved. Each note gets a number on the graph, which you can drag to its place."));
}

function markDialog(l, m = null) {
  const last = l.t1 === null ? here() : l.t1, v = S.view;                      // a new one goes where it can be seen, and dragged from there
  const end = last <= v.t1 + 120 ? last : Math.round((v.t0 + v.t1) / 2 / 60) * 60;
  const when = h("input", { class: "in", type: "datetime-local", value: box(m ? m.t : end), "aria-label": "When" });
  const text = h("input", { class: "in grow", value: m ? m.text : "", maxlength: 500, placeholder: "dry hop, 60 g", "aria-label": "Note" });
  const was = when.value;
  dialog(m ? "Change a note" : "Add a note", [h("div", { class: "blk" }, h("span", { class: "k" }, "note"), text), h("div", { class: "blk" }, h("span", { class: "k" }, "when"), when),
    m ? null : h("p", { class: "hint" }, "Leave the time as it is, if you like: then drag the note's number along the top of the graph to its place.")], [[m ? "Save" : "Add", async () => {
    const t = m && when.value === was ? m.t : unbox(when.value);
    if (t === null) throw new Error("A date and a time.");
    const old = new Set(l.marks.map((x) => x.id)), now = await post(m ? `marks/${m.id}` : `logs/${l.id}/marks`, { t, text: text.value });
    light(m ? m.id : now.marks.find((x) => !old.has(x.id)).id);
    await changed(now);
    return true;
  }]]);
  text.focus();
  text.addEventListener("keydown", (e) => { if (e.key === "Enter") text.closest("dialog").querySelector(".acts button").click(); });
}

// The switch for visitors. Only a log that runs is shown, and never the simulator's; the controller itself holds to that, too.
function visitorsLine(l) {
  const to = !l.visitors, say = !l.visitors ? "Not shown to visitors." : l.t1 !== null ? "Chosen for visitors, but closed: they see only a log that runs."
    : l.simulated ? "Chosen for visitors, but made by the simulator: that is never shown." : "Visitors see its name, day, readings, set point, output and programme.";
  return h("div", { class: "forall" }, h("button", { class: l.visitors ? "on" : null, "aria-pressed": String(l.visitors), title: "Never shown: notes, brew key, fermenters", onclick: async () => {
    if (!to) { try { await change(l, { visitors: false }); render(); } catch (err) { notice(err.message); } return; }
    dialog("Show this log to visitors?", [h("p", {}, "Anybody on the internet can then see: the name ", h("b", {}, l.name), ", the day, temperature, set point and where it heats and cools, output, the curve since the log's start, and the steps of the programme, those to come too."),
      h("p", { class: "hint" }, "Not your notes, the brew's key or the fermenters. The Pi sends a copy to the web site every 15 minutes; nobody gets to the Pi. Closing the log ends it.")],
    [["Show it", async () => { await change(l, { visitors: true }); render(); return true; }]]);
  } }, "Show to visitors"), h("span", { class: "k" }, say));
}

function aboutCard(l) {
  const open = l.t1 === null, input = (name, value, label, more = {}) => h("input", { class: "in", value, "aria-label": label, ...more });
  const timeField = (name, label) => field(l, name, input(name, box(l[name]), label, { type: "datetime-local" }), unbox);
  return card("Log", h("span", { class: "badge on-now last", id: "saved" }), h("div", { class: "lf" },
    h("span", {}, "brew"), field(l, "brew", input("brew", l.brew, "Brew", { placeholder: "pale-ale", title: "The brew's key in the records" }), (v) => v.trim()),
    h("span", {}, "fermenters"), field(l, "fermenters", input("fermenters", l.fermenters.join(", "), "Fermenters", { placeholder: "A, B", title: "Those the probe stands for, by their letters in BrewCalc's design" }), ids),
    h("span", {}, "from"), timeField("t0", "Start"), h("span", {}, "to"), open ? h("span", { class: "on-now" }, "still running") : timeField("t1", "End")),
  visitorsLine(l),
  field(l, "notes", h("textarea", { class: "notes", maxlength: 4000, "aria-label": "Notes", placeholder: "Notes", value: l.notes })),
  h("p", { class: "hint tight" }, `The start can be moved to any time in the last ${S.now.keep_days} days: the readings are there already.`));
}

function closeDialog(l) {
  const end = h("input", { class: "in", type: "datetime-local", value: box(here()), "aria-label": "End" }), was = end.value;
  dialog(`Close ${l.name}`, [h("p", {}, "The log ends here. The readings go on being taken, outside it."), h("div", { class: "blk" }, h("span", { class: "k" }, "end"), end)],
    [["Close the log", async () => { const t = end.value === was ? here() : unbox(end.value); if (t === null) throw new Error("A date and a time."); return change(l, { t1: t }); }]]);
}

function openDialog(l) {
  dialog(`Run on: ${l.name}`, [h("p", {}, `The log is open again, and takes in every reading since its end, ${full(l.t1)}.`)], [["Run on", () => change(l, { t1: null })]]);
}

const KIND = { brewcalc: "for BrewCalc", full: "with every column", everything: "with everything" };
const rhythm = (n) => (n ? `one reading every ${n} min` : "every reading");

async function deleteDialog(l) {
  let d;
  try { d = await get(`logs/${l.id}/delete`); } catch (err) { notice(err.message); return; }
  const x = d.downloaded, missing = x && [x.whole ? null : "no download holds every reading in it", x.with_notes || !d.marks.length ? null : "none holds its notes on the graph"].filter(Boolean);
  const young = d.readings - d.old;
  dialog(`Delete ${d.name}?`, [
    !x ? h("p", { class: "never" }, "It was never downloaded.")
      : h("p", { class: missing.length ? "part" : "fine" }, `Last downloaded ${full(x.t)}, ${KIND[x.kind]}, ${rhythm(x.every_min)}.${missing.length ? ` But ${missing.join(", and ")}.` : " Every reading in it was downloaded."}`),
    h("p", {}, `The log goes at once, with its details${d.marks.length ? ` and its ${many(d.marks.length, "note")}` : ""}. This cannot be undone.`),
    d.old ? h("p", {}, `${d.old === d.readings ? `Its ${many(d.readings, "reading")} are` : `${count(d.old)} of its ${many(d.readings, "reading")} are`} older than ${d.keep_days} days and in no other log: they are deleted in the coming nights.`) : null,
    young ? h("p", {}, `${d.old ? `The other ${count(young)}` : `Its ${many(young, "reading")}`} stay until they are ${d.keep_days} days old, or as long as another log holds them. Until then the log can be made again over the same time.`) : null,
  ], [["Delete the log", async () => {
    await post(`logs/${l.id}/delete`, { sure: true });
    S.logs = S.logs.filter((q) => q.id !== l.id);
    choose(S.logs.length ? S.logs[0].id : null);
    paintNow();
    notice(`${d.name} is deleted.`, "ok");
    return true;
  }, "del"], ["Download first…", async () => { setTimeout(() => downloadDialog(current()), 0); return true; }, null]]);
}

// ---------------------------------------------------------------- downloads

// Takes the whole file, gives it to the browser to save, and only then tells the controller that it was downloaded.
async function download(path) {
  const r = await ask(path), data = await r.blob(), name = /filename="([^"]+)"/.exec(r.headers.get("Content-Disposition"))[1];
  const a = h("a", { href: URL.createObjectURL(data), download: name });
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 60000);
  const covers = JSON.parse(r.headers.get("X-Covers")), items = Array.isArray(covers) ? covers : [covers];
  if (items.length) { S.logs = (await post("downloaded", { items })).logs; paintLogs(); }
  notice(`${name} is in your downloads.`, "ok");
}

function downloadDialog(l) {
  const every = (now, label) => h("select", { class: "in", "aria-label": label }, [0, 5, 10, 15, 30, 60].map((n) => h("option", { value: n, selected: n === now }, rhythm(n))));
  const a = every(15, "How often, for BrewCalc"), b = every(0, "How often, every column"), none = !l.fermenters.length;
  let close = null;
  const go = (what, sel) => async (e) => {                // sel: how often, or null for a file that is always whole
    const button = e.currentTarget;
    button.disabled = true;
    try { await download(`logs/${l.id}/${what}${sel ? `.csv?every=${sel.value}` : ""}`); close(); } catch (err) { msg.hidden = false; msg.textContent = err.message; button.disabled = false; }
  };
  const msg = h("div", { class: "fmsg warn", hidden: true });
  close = dialog(`Download ${l.name}`, [
    h("div", { class: "dl" }, h("div", { class: "blk" }, h("b", { class: "grow" }, "For BrewCalc"), a, h("button", { class: "on", disabled: none, onclick: go("brewcalc", a) }, "Download")),
      none ? h("p", { class: "part" }, "First say in the log which fermenters the probe stands for, such as A, B.")
        : h("p", { class: "hint" }, `Temperatures of ${l.fermenters.join(", ")}. In BrewCalc: Primary, Import CSV…`)),
    h("div", { class: "dl" }, h("div", { class: "blk" }, h("b", { class: "grow" }, "Every column"), b, h("button", { onclick: go("full", b) }, "Download")),
      h("p", { class: "hint" }, "Temperature, set point, output, differences, lost answers and your notes, with exact times.")),
    h("div", { class: "dl" }, h("div", { class: "blk" }, h("b", { class: "grow" }, "For the web site"), h("button", { disabled: l.simulated, onclick: go("site.json", null) }, "Download")),
      h("p", { class: "hint" }, l.simulated ? "Not of a log of the simulator." : `Once the beer is racked${l.t1 === null ? " and the log closed" : ""}: what visitors saw of it, and its programmes as they ran, for the records. Not your notes, the brew's key or the fermenters.`)), msg,
  ], []);
}

// ---------------------------------------------------------------- a new log, the list

function newDialog(from = null, to = null) {
  const name = h("input", { class: "in grow", maxlength: 80, placeholder: "Pale ale, primary", "aria-label": "Name" });
  const brew = h("input", { class: "in", placeholder: "pale-ale", "aria-label": "Brew" }), ferm = h("input", { class: "in", placeholder: "A, B", "aria-label": "Fermenters" });
  const t0 = h("input", { class: "in", type: "datetime-local", value: box(from || here()), "aria-label": "Start" }), t1 = h("input", { class: "in", type: "datetime-local", value: box(to), "aria-label": "End" });
  const was = t0.value;
  dialog("New log", [
    h("div", { class: "blk" }, h("span", { class: "k" }, "name"), name),
    h("div", { class: "blk" }, h("span", { class: "k" }, "brew"), brew, h("span", { class: "k" }, "its key in the records; can wait")),
    h("div", { class: "blk" }, h("span", { class: "k" }, "fermenters"), ferm, h("span", { class: "k" }, "those the probe stands for; can wait")),
    h("div", { class: "blk" }, h("span", { class: "k" }, "from"), t0, h("span", { class: "k" }, "to"), t1, h("span", { class: "k" }, "blank: still running")),
    h("p", { class: "hint" }, `A log is a name for a stretch of the readings. They are taken all the time, so the start can be any time in the last ${S.now.keep_days} days, for example when you pitched.`),
  ], [["Make the log", async () => {
    const a = t0.value === was ? from || here() : unbox(t0.value), z = t1.value ? unbox(t1.value) : null;
    if (a === null) throw new Error("When does it start?");
    const l = await post("logs", { name: name.value, brew: brew.value.trim(), fermenters: ids(ferm.value), t0: a, t1: z });
    S.logs = (await get("logs")).logs;
    choose(l.id);
    paintNow();
    return true;
  }]]);
  name.focus();
}

function paintLogs() {
  const l = current(), pick = $("pick");
  pick.replaceChildren(...S.logs.map((x) => h("option", { value: x.id }, `${x.name}${x.t1 === null ? " (running)" : ""}`)), h("option", { value: "" }, `all readings, last ${S.now.keep_days} days`));
  pick.value = l ? l.id : "";
  const th = [["log", "l"], ["brew"], ["fermenters"], ["from"], ["to"], ["length"], ["readings"], ["gaps"], ["downloaded"], [""]].map(([x, c]) => h("th", { class: c }, x));
  $("logs").replaceChildren(h("header", {}, h("h2", {}, "Logs")), h("div", { class: "inp scroll" }, S.logs.length ? h("table", { class: "tbl w" }, h("tr", {}, th),
    S.logs.map((x) => h("tr", { class: x.id === S.id ? "sel" : null }, h("td", { class: "l" }, h("button", { class: "nm", onclick: () => choose(x.id) }, x.name)), h("td", {}, x.brew || "–"), h("td", {}, x.fermenters.join(", ") || "–"),
      h("td", { class: "wh" }, full(x.t0)), h("td", { class: "wh" }, x.t1 === null ? h("span", { class: "on-now" }, "running") : full(x.t1)), h("td", {}, long((x.t1 === null ? here() : x.t1) - x.t0)),
      h("td", { class: "o" }, count(x.readings)), h("td", {}, x.gaps || "–"), h("td", { class: "wh" }, !x.downloaded ? "never" : `${full(x.downloaded.t)}${x.downloaded.whole ? "" : ", in part"}`),
      h("td", {}, x.id === S.id ? "" : h("button", { class: "wkb", onclick: () => choose(x.id) }, "open")))))
    : h("p", { class: "hint" }, "No logs yet. The readings are taken all the same: press New log… to name a stretch of them, also one that has already begun.")));
}

function choose(id) {
  S.id = id; S.range = id === null ? DAY : null; S.graph = null;
  try { sessionStorage.setItem("fermenter:log", id === null ? "" : String(id)); } catch (e) { /* not kept */ }
  place();
  render();
}

// Everything under the readout, for another log or a log with other times. What is being typed is only lost then.
function render() {
  const l = current(), temp = h("section", { class: "card" }, h("header", {}, h("h2", {}, "Temperature"), h("div", { class: "hd", id: "stats" }), ranges()), h("div", { class: "inp" }, graphBox()));
  if (l) {
    $("view").replaceChildren(
      h("div", { class: "title" }, field(l, "name", h("input", { class: "nm", value: l.name, maxlength: 80, "aria-label": "Name of the log" })), h("span", { class: "meta", id: "meta" })),
      h("div", { class: "bdstate locked", id: "state" }), temp);
    $("under").replaceChildren(h("div", { class: "two" }, card("Notes on the graph", h("button", { class: "wkb last", onclick: () => markDialog(current()) }, "+ note"), h("div", { id: "marks" })), aboutCard(l)));
    paintHead(); paintMarks();
  } else {
    $("view").replaceChildren(h("div", { class: "title" }, h("span", { class: "nm" }, "All readings"), h("span", { class: "meta" }, S.now.device.name)),
      h("div", { class: "bdstate locked" }, h("span", { class: "k" }, `Taken all the time, in a log or not. Those in no log are deleted after ${S.now.keep_days} days.`), h("span", { class: "sp" }),
        h("button", { class: "on", title: "From the left edge of the graph to its right edge; change the times as you like", onclick: () => newDialog(S.view.t0, S.view.t1 >= bounds().hi - 60 ? null : S.view.t1) }, "New log of what the graph shows…")),
      temp);
    $("under").replaceChildren();
  }
  paintLogs();
  loadGraph().catch((err) => notice(err.message));
}

// ---------------------------------------------------------------- the rhythm

async function tick(all) {
  const n = await get("now");
  S.now = n; S.seen = performance.now();
  if (all) {
    const at_end = S.view && S.range !== null && S.view.t1 >= bounds().hi - 150;
    S.logs = (await get("logs")).logs;
    const l = current();
    if (S.id !== null && !l) { choose(S.logs.length ? S.logs[0].id : null); }        // deleted in another window
    else if (!S.held && S.view && (!l || l.t1 === null)) {
      if (S.range === null || at_end) place();                                        // stays at now, if it was there
      if (l) paintHead();
      paintLogs();
      await loadGraph();
    } else paintLogs();
  }
  paintNow();
  P.paint();
  C.look();
}

async function start() {
  const bar = () => document.documentElement.style.setProperty("--bar-h", `${$("bar").offsetHeight}px`);
  $("pick").addEventListener("change", (e) => choose(e.target.value ? Number(e.target.value) : null));
  $("new").addEventListener("click", () => newDialog());
  $("engine").addEventListener("click", () => loggerDialog().catch((err) => notice(err.message)));
  $("outside").addEventListener("click", outsideDialog);
  $("everything").addEventListener("click", async (e) => {
    const b = e.currentTarget;
    b.disabled = true;
    try { await download("everything.zip"); } catch (err) { notice(err.message); }
    b.disabled = false;
  });
  let width = 0;
  window.addEventListener("resize", () => { bar(); if (innerWidth !== width) { width = innerWidth; if (S.graph && !S.held) paintGraph(); P.paint(); } });
  bar();
  const begin = async () => {
    S.now = await get("now"); S.seen = performance.now();
    S.logs = (await get("logs")).logs;
    let id = null;
    try { id = sessionStorage.getItem("fermenter:log"); } catch (e) { /* the first one */ }
    const kept = id === "" ? null : S.logs.find((l) => String(l.id) === id);
    choose(kept === null ? null : kept ? kept.id : S.logs.length ? S.logs[0].id : null);
    await P.load();
    paintNow(); P.paint(true); C.paint(); bar();
  };
  let since = LOGS_S - NOW_S, going = false;
  const beat = async () => {
    if (document.hidden || going) return;
    going = true;
    try {
      if (!S.now || !S.view) { await begin(); $("notes").replaceChildren(); } else { since += NOW_S; const all = since >= LOGS_S; if (all) since = 0; await tick(all); }
    } catch (err) { if (!S.now) notice(err.message); else if (err.status) notice(err.message); }
    going = false;
  };
  since = 0;
  await beat();
  setInterval(beat, NOW_S * 1000);
  setInterval(() => { if (!document.hidden) paintNow(); }, 5000);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) { since = LOGS_S; beat(); } });
}

start();
