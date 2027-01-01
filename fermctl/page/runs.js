// The Programme card: the one that runs, and the editor. What may be done is decided by the controller; this asks for it and shows
// what it says. Made like BrewCalc's Fermentation schedule plans, with limits added.
import { clock, full } from "./graph.js";
import { NAMES, changed, curve, plot, slope, span, times } from "./programme.js";

const TELLS = { ramp: "to a temperature, evenly", hold: "at a temperature; heats and cools", high: "cools at the limit, never heats", low: "heats at the limit, never cools" };
const COUNT = { 2: "two", 3: "three", 4: "four", 5: "five" };
const signed = (m) => `${m.day > 0 ? "+" : "−"}${Math.abs(m.day).toFixed(1)} °C a day`;

export function programmes({ S, h, dialog, notice, get, post, here, box, unbox, long, c1, count, width, repaint }) {
  const E = { list: [], limits: true, draft: null, dirty: false, open: false, painted: "", edit: null };
  const el = () => document.getElementById("programme");
  const rules = () => S.now.settings;
  const blank = () => ({ id: null, name: "", start_c: null, steps: [{ kind: "ramp", c: null, h: null }], every_min: rules().every_min, wide_c: rules().wide_c, follow_c: rules().follow_c });
  // a cold crash: a Temp Limit High below what the fridge reaches, so that it just runs on
  const crash = () => Math.max(rules().band_lo_c, Math.min(rules().band_hi_c, rules().crash_c));
  const present = () => { const r = S.now && S.now.run; return r && (r.state === "running" || r.state === "paused") ? r : null; };
  const doing = (s) => `${NAMES[s.kind]}${s.kind === "ramp" ? " to" : ""} ${c1(s.c)} °C`;
  const when = (t) => (t === null || t === undefined ? "–" : full(t));

  // ---------------------------------------------------------------- asking

  // What the controller answers to a change is the state as it now is. A jump it asks about first (FC-220).
  async function act(path, body = {}, yes = "Do it all the same", done = () => {}) {
    try { Object.assign(S.now, await post(path, body)); done(); paint(true); repaint(); return true; } catch (err) {
      if (err.said && err.said.moved) { E.edit = null; Object.assign(S.now, await get("now")); paint(true); repaint(); }
      const { jumps, alarms } = err.said || {}, list = (x) => h("ul", {}, x.map((j) => h("li", {}, j)));
      if (!jumps && !alarms) throw err;
      dialog(jumps ? `More than ${rules().jump_c} °C at once` : "The ITC would beep", [
        ...(jumps ? [h("p", { class: "part" }, "The set point would move:"), list(jumps), h("p", {}, "The ITC then heats or cools without a break until the beer is there.")] : []),
        ...(alarms ? [h("p", { class: "part" }, `${jumps ? "The ITC would also" : "It would"} sound its own alarm:`), list(alarms), h("p", {}, "It goes on heating and cooling all the same. To keep it quiet, change AL or AH at the ITC first: this page cannot.")] : []),
      ], [[yes, () => act(path, { ...body, sure: true }, yes, done), "del"]]);
      return true;
    }
  }
  const press = (fn) => async (e) => { const b = e.currentTarget; b.disabled = true; try { await fn(); } catch (err) { notice(err.message); } b.disabled = false; };

  async function load() {
    const a = await get("programmes");
    E.list = a.programmes; E.limits = a.limits;
    if (!E.draft) pick(E.list.length ? E.list[0].id : null);
  }
  function pick(id) {
    const p = E.list.find((x) => x.id === id);
    E.draft = p ? structuredClone(p) : blank(); E.dirty = false;
  }

  // ---------------------------------------------------------------- the one that runs

  function sayPause(r) {
    const d = r.detail || {}, was = d.was || {};
    if (r.why === "by_hand") {
      const other = [["set_c", "set point"], ["heat_diff", "heating difference"], ["cool_diff", "cooling difference"]].filter(([k]) => typeof was[k] === "number" && d[k] !== was[k]).map(([k, n]) => `${n} ${c1(d[k])} °C, was ${c1(was[k])}`);
      return `Somebody changed the ITC itself: ${other.join("; ") || "its values"}. It stays as it was set there. Resume… takes the programme up again; Stop leaves it.`;
    }
    return { you: "The ITC keeps its last set point.", failed: `ALARM. The ITC did not take ${COUNT[d.n] || "three"} writes in a row. It goes on by itself with what it has. ${d.text || ""}`,
      jump: `The next step goes from ${c1(d.from)} to ${c1(d.to)} °C, more than ${rules().jump_c} °C at once, which was not known at the start. Resume… asks you for a yes.`,
      refused: `The controller refused a write: ${d.text || ""}`, device: "The logger went to another controller meanwhile." }[r.why] || "";
  }

  function resumeDialog(r) {
    const go = (from) => () => act(`runs/${r.id}/resume`, { from }, "Resume all the same"), to = r.resume || {}, l = S.now.last;
    const leads = (x) => (x ? ` Now: step ${x[0] + 1}, ${NAMES[r.steps[x[0]].kind]}${x[1] === null ? ", from the beer's temperature" : ` ${c1(x[1])} °C`}.` : "");
    dialog(`Resume ${r.name}`, [
      h("p", {}, `It was paused ${when(r.paused_t)}, ${long(here() - r.paused_t)} ago, at step ${r.step + 1}, ${doing(r.steps[r.step])}. The set point is at ${l ? c1(l.set_c) : "–"} °C, the beer at ${l ? c1(l.temp_c) : "–"}.`),
      h("p", {}, h("b", {}, "From where it was"), `: as if there had been no pause; everything after comes that much later.${leads(to.place)}`),
      h("p", {}, h("b", {}, "By the clock"), to.clock ? `: to where it would be by now; it ends when it was going to end.${leads(to.clock)}` : ": it would be over by now."),
      h("p", { class: "hint" }, "The set point of a ramp or a hold is written at once."),
    ], [["From where it was", go("place")], ...(to.clock ? [["By the clock", go("clock")]] : [])]);
  }
  const skipDialog = (r, i) => dialog(`Go to step ${i + 1} now?`, [h("p", {}, `${doing(r.steps[i])} begins now, and what follows comes after it. The present step is cut${i > r.step + 1 ? ", and those between are left out" : ""}.${r.steps[i].kind === "ramp" ? " The ramp starts from the present set point, or from the beer's temperature after a limit." : ""}`)],
    [["Go to it", () => act(`runs/${r.id}/skip`, { to: i }, "Go to it all the same")]]);
  function stopDialog(r) {
    const s = r.steps[r.step], limit = here() >= r.step_t0 && (s.kind === "high" || s.kind === "low");
    dialog(`Stop ${r.name}?`, [h("p", {}, "The ITC stays as it is, and holds its last set point by itself. The programme cannot be taken up again; it can be started anew."),
      limit ? h("p", { class: "part" }, `It is in a limit, so ${s.kind === "high" ? "heating" : "cooling"} stays held off until you press Back to full control.`) : null], [["Stop it", () => act(`runs/${r.id}/stop`), "del"]]);
  }
  function releaseDialog() {
    const l = S.now.last;
    dialog("Back to full control", [h("p", {}, `The set point goes to the beer's temperature, ${l ? c1(l.temp_c) : "–"} °C, the heating difference to ${rules().heat_diff_c} and the cooling difference to ${rules().cool_diff_c} °C. From then on the ITC heats and cools to hold the beer there.`)],
      [["Do it", () => act("release")]]);
  }

  function heldOff() {
    const n = S.now, l = n.last, r = present();
    if (!n.held_off || !n.held_off.length || !l || (r && r.state === "running")) return null;
    const x = n.release;
    return h("div", { class: "bdstate start" }, h("span", {}, `Not in full control: the ITC heats only at ${c1(l.set_c - l.heat_diff)} °C and cools only at ${c1(l.set_c + l.cool_diff)} °C, as a limit left it.`),
      x && x.state === "asked" ? h("span", { class: "k" }, "going back…") : x && (x.state === "failed" || x.state === "unsent") ? h("span", { class: "k warn" }, `It did not work at ${clock(x.t)}: ${x.why}`) : null,
      h("span", { class: "sp" }), h("button", { class: "on", onclick: releaseDialog }, "Back to full control…"));
  }

  // When the curve began by the clock, counted back from the present step, and the hours it was paused since the start, which the curve leaves
  // out. While it is paused nobody knows when what is to come will be: then there is no clock.
  function clockOf(r, h0) {
    if (r.state === "paused" || h0 === undefined) return {};
    const t0 = r.step_t0 - Math.round(h0 * 3600);
    return { t0, off: Math.max(0, t0 - r.t0) / 3600 };
  }

  function running(r) {
    const t = here(), waits = r.state === "running" && t < r.step_t0, paused = r.state === "paused", s = r.steps[r.step], end = r.begins[r.begins.length - 1];
    const parts = curve(r.steps, r.start_c, r.step === 0 ? r.from_c : null), now = parts.find((p) => p.i === r.step);
    if (now && typeof r.from_c === "number" && s.kind === "ramp") { now.c0 = r.from_c; now.guess = false; }
    const l = S.now.last, ok = l && S.now.logger === "ok", at = waits || !now ? null : { h: now.h0 + ((paused ? r.paused_t : t) - r.step_t0) / 3600, c: ok ? l.temp_c : null };
    const line = waits ? `starts ${when(r.step_t0)}, in ${long(r.step_t0 - t)}` : paused ? `since ${when(r.paused_t)}, at step ${r.step + 1} of ${r.steps.length}`
      : `step ${r.step + 1} of ${r.steps.length}: ${doing(s)}. ${end === null ? "The programme goes on until you stop it" : `The programme ends ${when(end)}, in ${long(Math.max(0, end - t))}`}.`;
    const wrote = r.commands.filter((c) => c.kind !== "taken"), over = waits ? 0 : r.step;
    const lit = (n, on) => () => { for (const g of el().querySelectorAll(`.g-step[data-s="${n}"]`)) g.classList.toggle("lit", on); };
    // the steps that are over, folded away behind the same little arrow as what was written
    const fold = over && !E.edit ? h("tr", { class: "fold" }, h("td", { class: "l", colspan: 6 }, h("details", { class: "wrote", open: E.over || null, ontoggle: (e) => {
      E.over = e.currentTarget.open;
      for (const x of e.currentTarget.closest("table").querySelectorAll("tr.out")) x.hidden = !E.over;
    } }, h("summary", {}, `Steps that are over: ${count(over)}`)))) : null;
    return [
      h("div", { class: "bdstate" }, h("span", { class: `chip ${paused ? "lock" : waits ? "vis" : "priv"}` }, paused ? "paused" : waits ? "waiting" : "running"), h("b", {}, r.name), h("span", { class: "k" }, line), h("span", { class: "sp" }),
        E.edit ? null : h("button", { title: "Change the present step and what follows, without stopping", onclick: () => { openChange(r); paint(true); } }, "Change…"),
        paused ? h("button", { class: "on", onclick: () => resumeDialog(r) }, "Resume…") : waits ? null : h("button", { onclick: press(() => act(`runs/${r.id}/pause`)) }, "Pause"),
        h("button", { class: "rmc", onclick: () => stopDialog(r) }, "Stop…")),
      paused ? h("p", { class: r.why === "failed" || r.why === "refused" ? "say alarm" : r.why === "you" ? "say" : "say warn" }, sayPause(r)) : null,
      !paused && r.failed ? h("p", { class: "say warn" }, `The ITC did not take the last ${r.failed === 1 ? "write" : `${r.failed} writes`}. After ${COUNT[rules().failures]} in a row the programme pauses.`) : null,
      !paused && r.slow_t ? h("p", { class: "say warn" }, `It was out of control for a while, so it catches up at ${rules().slow_c_h} °C an hour at most: since ${clock(r.slow_t)}. The programme wants ${c1(r.target_c)} °C, the set point is ${ok ? c1(l.set_c) : "–"}.`) : null,
      r.alarms.length ? h("p", { class: "say" }, `The ITC may beep at ${r.alarms.join("; ")}. Heating and cooling go on. AL and AH are changed at the ITC itself.`) : null,
      r.waiting && !waits ? h("p", { class: "say" }, `Not written yet: ${[["set point", r.commands[0].set_c], ["heating difference", r.commands[0].heat_diff], ["cooling difference", r.commands[0].cool_diff]].filter((x) => x[1] !== null).map((x) => `${x[0]} ${c1(x[1])} °C`).join(", ")}. It ${r.commands[0].why}.`) : null,
      ...(E.edit ? [] : [chart(parts, at, waits ? null : r.step, [], clockOf(r, now && now.h0)), h("table", { class: "tbl w steps" }, h("tr", {}, ["", "step", "for", "begins", "", ""].map((x, i) => h("th", { class: i === 1 ? "l" : i === 4 ? "fill l" : null }, x))), fold,
        r.steps.map((x, i) => { const p = parts.find((q) => q.i === i), m = p && slope(p);
          return h("tr", { class: i === r.step && !waits ? "sel" : i < r.step ? "out" : null, hidden: i < over && !E.over, onmouseenter: lit(i + 1, true), onmouseleave: lit(i + 1, false) }, h("td", {}, h("span", { class: "cid" }, i + 1)), h("td", { class: "l wh" }, doing(x)), h("td", { class: "wh" }, x.h === null ? "until stopped" : span(x.h)),
            h("td", { class: "wh" }, i < r.step ? "over" : when(r.begins[i])), h("td", { class: "l k" }, m ? signed(m) : p && p.guess ? "from the beer's temperature then" : TELLS[x.kind]),
            h("td", {}, i === r.step && !waits ? "" : waits ? "" : h("button", { class: "wkb", onclick: () => skipDialog(r, i) }, "go to it…"))); }))]),
      wrote.length ? h("details", { class: "wrote", open: E.wrote || null, ontoggle: (e) => { E.wrote = e.currentTarget.open; } }, h("summary", {}, `Written to the ITC: the last ${count(wrote.length)}`),
        h("table", { class: "tbl w" }, h("tr", {}, ["when", "set point", "heats", "cools", "beer", "", ""].map((x, i) => h("th", { class: i === 6 ? "fill" : null }, x))),
          wrote.map((c, n) => h("tr", {}, h("td", { class: "wh" }, full(c.t)), h("td", {}, c1(c.set_c)), h("td", {}, c.heat_diff === null ? "" : `−${c1(c.heat_diff)}`), h("td", {}, c.cool_diff === null ? "" : `+${c1(c.cool_diff)}`), h("td", {}, c1(c.beer_c)),
            h("td", { class: "wh" }, h("span", { class: `badge ${c.state === "ok" ? "on-now" : "warn"}` }, { ok: "taken", failed: "NOT taken", unsent: !c.why.startsWith("waits: ") ? "not sent" : n || !r.waiting ? "waited" : "waits", sent: "not known" }[c.state] || c.state)), h("td", { class: "l k" }, c.why.replace(/^waits: /, "")))))) : null,
    ];
  }

  function ended(r) {
    if (!r || !r.ended_t) return null;
    return h("p", { class: "hint" }, `Last: ${r.name}, ${r.state === "done" ? "came to its end" : "stopped"} ${when(r.ended_t)}. The ITC goes on by itself with its last set point. `, r.ran.length ? h("button", { class: "wkb", onclick: () => keep(r) }, "Save as programme…") : null);
  }

  // What ran, changes and all, as a programme to use again.
  const keep = (r) => leave(() => {
    E.draft = { id: null, name: `${r.name}, as it ran`.slice(0, 80), start_c: r.start_c, steps: structuredClone(r.ran), every_min: r.every_min, wide_c: r.wide_c, follow_c: r.follow_c };
    E.dirty = true; E.open = true; E.edit = null;
    paint(true);
  });

  // ---------------------------------------------------------------- the one that runs, changed on the way

  const base = (r) => (r.state === "paused" ? r.paused_t : Math.max(here(), r.step_t0));
  function openChange(r) {
    const rows = r.steps.slice(r.step).map((x) => ({ ...x, pinned: false, until: null }));
    if (rows[0].h !== null) Object.assign(rows[0], { pinned: true, until: r.begins[r.step + 1] });       // its end is a time, whatever the clock does while this is open
    E.edit = { run: r.id, step: r.step, step_t0: r.step_t0, rows };
  }

  function changer(r) {
    const rows = E.edit.rows, paused = r.state === "paused", waits = !paused && here() < r.step_t0, drawing = h("div", {}), refs = [];
    const again = (keepFocus = null) => { paint(true); if (keepFocus) { const x = el().querySelector(keepFocus); if (x) x.focus(); } };
    const picture = (now, ts) => changed(r, now, { kind: rows[0].kind, c: rows[0].c, ends: ts[0].ends }, rows.slice(1).map((x, i) => ({ kind: x.kind, c: x.c, h: ts[i + 1].h })));
    function refresh(but = null) {
      const now = base(r), ts = times(rows, now), n = picture(now, ts), parts = curve(n.steps, r.start_c, r.step === 0 ? r.from_c : null), l = S.now.last;
      const first = r.steps.length ? curve(r.steps, r.start_c, r.step === 0 ? r.from_c : null) : [], here1 = first.find((p) => p.i === r.step);
      for (const list of [first, n.cut ? [] : parts]) { const p = list.find((q) => q.i === r.step); if (p && p.kind === "ramp" && typeof r.from_c === "number") { p.c0 = r.from_c; p.guess = false; } }
      const shift = n.at - (n.cut && ts[0].ends !== null && ts[0].ends <= now + 30 ? 1 : 0);
      const label = (i) => (i < r.step ? i + 1 : i >= shift ? r.step + i - shift + 1 : null);      // as in the table below; what is cut off the present step has no number there
      drawing.replaceChildren(chart(parts, here1 && !waits ? { h: here1.h0 + (now - r.step_t0) / 3600, c: l ? l.temp_c : null } : null, n.at, first, { ...clockOf(r, here1 && here1.h0), label }));
      refs.forEach(({ hours, until, begins, note }, i) => {
        const p = parts.find((q) => q.i === shift + i), m = p && slope(p), x = ts[i];
        if (hours !== but) hours.value = x.h === null ? "" : String(Number(x.h.toFixed(2)));
        if (until && until !== but) until.value = x.ends === null ? "" : box(x.ends);
        begins.textContent = i === 0 && !waits ? (shift < n.at ? "ends now" : n.cut ? "now" : "goes on") : paused || x.begins === null ? "–" : full(x.begins);
        note.textContent = i === 0 && shift < n.at ? "the next step begins now" : `${i === 0 && n.cut && !waits ? "the present step is cut here; " : ""}${m ? signed(m) : TELLS[rows[i].kind]}`;
      });
    }
    const table = rows.map((x, i) => {
      const n = r.step + i + 1, bad = (inp, v) => inp.classList.toggle("bad", Number.isNaN(v));
      const c = h("input", { class: "in n", inputmode: "decimal", value: x.c === null ? "" : String(x.c), "aria-label": `Step ${n}, °C`, oninput: () => { const v = read(c.value); bad(c, v); x.c = Number.isNaN(v) ? null : v; refresh(c); } });
      const hours = h("input", { class: "in n", inputmode: "decimal", "aria-label": `Step ${n}, hours`, placeholder: i === rows.length - 1 && x.kind !== "ramp" ? "–" : "", oninput: () => { const v = read(hours.value); bad(hours, v); x.h = Number.isNaN(v) ? null : v; x.pinned = false; refresh(hours); } });
      const until = paused ? null : h("input", { class: "in", type: "datetime-local", "aria-label": `Step ${n}, until`, oninput: () => { x.until = unbox(until.value); x.pinned = x.until !== null; if (!x.pinned) x.h = null; refresh(until); } });
      const begins = h("td", { class: "wh k" }), note = h("td", { class: "l k" });
      refs.push({ hours, until, begins, note });
      return h("tr", { class: i === 0 ? "sel" : null }, h("td", {}, h("span", { class: "cid" }, n)), h("td", { class: "l" }, kinds(x, i === rows.length - 1, `Step ${n}, kind`, () => again())), h("td", { class: "wh" }, c, " °C"), h("td", { class: "wh" }, hours, " h"),
        until ? h("td", { class: "wh" }, until) : null, begins, note, h("td", { class: "wh" }, i === 0 ? null : [h("button", { class: "x", title: "Up", "aria-label": `Step ${n} up`, disabled: i === 1, onclick: () => { rows.splice(i - 1, 0, ...rows.splice(i, 1)); again(); } }, "↑"),
          h("button", { class: "x", title: "Remove this step", "aria-label": `Remove step ${n}`, onclick: () => { rows.splice(i, 1); again(); } }, "×")]));
    });
    const apply = press(async () => {
      const ts = times(rows, base(r)), first = rows[0];
      if (first.kind === "ramp" && ts[0].ends === null) throw new Error(`Step ${r.step + 1}, Ramp: over how many hours?`);
      await act(`runs/${r.id}/change`, { step: E.edit.step, step_t0: E.edit.step_t0, present: { kind: first.kind, c: first.c, ends: ts[0].ends === null ? null : Math.round(ts[0].ends) },
        later: rows.slice(1).map((x, i) => ({ kind: x.kind, c: x.c, h: ts[i + 1].h })) }, "Change it all the same", () => { E.edit = null; notice("The programme is changed.", "ok"); });
    });
    refresh();
    return h("div", { class: "editor" },
      h("div", { class: "bdstate start" }, h("span", {}, "Changing what is to come. Nothing happens until you press Apply."), h("span", { class: "sp" }), h("button", { class: "on", onclick: apply }, "Apply"), h("button", { onclick: () => { E.edit = null; paint(true); } }, "Cancel")),
      drawing,
      h("table", { class: "tbl w steps" }, h("tr", {}, ["", "step", "at, or to", "for, from now", ...(paused ? [] : ["until"]), "begins", "", ""].map((x, i, all) => h("th", { class: i === 1 ? "l" : i === all.length - 2 ? "fill l" : null }, i === 3 && paused ? "for" : x))), table),
      h("button", { class: "wkb", onclick: () => { const last = rows[rows.length - 1], end = times(rows, base(r))[rows.length - 1].ends; if (end === null) Object.assign(last, { h: 24, pinned: false }); rows.push({ kind: "hold", c: last.c, h: null, pinned: false, until: null }); again(`tr:nth-child(${rows.length + 1}) select`); } }, "+ step"),
      h("p", { class: "hint" }, `Give hours or an end, whichever you like: an end that you typed stays when other steps move. 0 h ends the present step now, and the next one begins. Another temperature or kind for the present step cuts it now too; the new one starts from the present set point, or from the beer's temperature after a limit.${paused ? " The programme is paused, so all this begins when you resume it." : ""} The saved programme is not touched.`));
  }

  // The kinds to choose from. A cold crash is not one of its own: it fills in the limit that does it.
  function kinds(x, last, label, then) {
    return h("select", { class: "in", "aria-label": label, onchange: (e) => {
      if (e.target.value === "crash") { x.kind = E.limits ? "high" : "hold"; x.c = crash(); if (last) Object.assign(x, { h: null, pinned: false }); } else x.kind = e.target.value;
      then();
    } }, Object.entries(NAMES).map(([k, n]) => h("option", { value: k, selected: k === x.kind }, n)), h("option", { value: "crash" }, "Cold crash"));
  }

  // ---------------------------------------------------------------- the editor

  function chart(parts, at = null, step = null, was = [], more = {}) {
    const d = h("div", { class: "gwrap" });
    d.insertAdjacentHTML("afterbegin", plot(parts, { width: width(), at, step, was, ...more }));   // numbers only: no word of the author's is in it
    return d;
  }

  const read = (v) => (v.trim() === "" ? null : Number(v.replace(",", ".")));
  function editor() {
    const d = E.draft, r = present(), l = S.now.last;
    const touched = () => { E.dirty = true; preview(); marks(); };
    const num = (get1, set, label, more = {}) => {
      const i = h("input", { class: "in n", inputmode: "decimal", value: get1() === null ? "" : String(Number(get1().toFixed(2))), "aria-label": label, ...more });
      i.addEventListener("input", () => { const v = read(i.value); i.classList.toggle("bad", Number.isNaN(v)); set(Number.isNaN(v) ? null : v); touched(); });
      return i;
    };
    const again = (keep = null) => { E.dirty = true; paint(true); if (keep) { const x = el().querySelector(keep); if (x) x.focus(); } };
    const drawing = h("div", {}), cells = d.steps.map(() => [h("td", { class: "wh k" }), h("td", { class: "l k" })]), save = h("button", { onclick: press(store) }, "Save"), state = h("span", { class: "badge warn" });
    function preview() {
      const parts = curve(d.steps, d.start_c, l ? l.temp_c : null);
      drawing.replaceChildren(chart(parts));
      cells.forEach(([a, b], i) => { const p = parts.find((q) => q.i === i), m = p && slope(p);
        a.textContent = p ? `day ${Number((p.h0 / 24).toFixed(1))}` : "–";
        b.textContent = !p ? "" : m ? `${signed(m)}, 0.1 °C every ${long(m.every_min * 60)}` : p.guess ? "from the beer's temperature then" : TELLS[p.kind]; });
    }
    function marks() { save.disabled = !E.dirty; state.textContent = E.dirty ? "not saved" : ""; }
    const move = (i, by) => () => { d.steps.splice(i + by, 0, ...d.steps.splice(i, 1)); again(); };
    const rows = d.steps.map((s, i) => h("tr", {}, h("td", {}, h("span", { class: "cid" }, i + 1)),
      h("td", { class: "l" }, kinds(s, i === d.steps.length - 1, `Step ${i + 1}, kind`, again)),
      h("td", { class: "wh" }, num(() => s.c, (v) => { s.c = v; }, `Step ${i + 1}, °C`), " °C"),
      h("td", { class: "wh" }, num(() => s.h, (v) => { s.h = v; }, `Step ${i + 1}, hours`, { placeholder: i === d.steps.length - 1 && s.kind !== "ramp" ? "–" : "" }), " h"),
      cells[i], h("td", { class: "wh" }, h("button", { class: "x", title: "Up", "aria-label": `Step ${i + 1} up`, disabled: i === 0, onclick: move(i, -1) }, "↑"), h("button", { class: "x", title: "Down", "aria-label": `Step ${i + 1} down`, disabled: i === d.steps.length - 1, onclick: move(i, 1) }, "↓"),
        h("button", { class: "x", title: "Remove this step", "aria-label": `Remove step ${i + 1}`, disabled: d.steps.length === 1, onclick: () => { d.steps.splice(i, 1); again(); } }, "×"))));
    const name = h("input", { class: "in key", value: d.name, maxlength: 80, placeholder: "name of the programme", "aria-label": "Name of the programme" });
    name.addEventListener("input", () => { d.name = name.value; E.dirty = true; marks(); });
    const chosen = h("select", { class: "in", "aria-label": "Programme", onchange: (e) => leave(() => { pick(e.target.value ? Number(e.target.value) : null); paint(true); }, () => paint(true)) },
      E.list.map((p) => h("option", { value: p.id, selected: p.id === d.id }, p.name)), d.id === null ? h("option", { value: "", selected: true }, "(new)") : null);
    preview(); marks();
    const limits = d.steps.some((s) => s.kind === "high" || s.kind === "low");
    return h("div", { class: "editor" },
      h("div", { class: "bdstate" }, h("label", {}, "programme ", chosen), h("button", { onclick: () => leave(() => { pick(null); paint(true); }) }, "New"),
        h("button", { title: "The fermentation schedule plan of a design, as ramps and holds", onclick: () => leave(importDialog) }, "From BrewCalc…"), h("span", { class: "sp" }), state, save,
        r ? null : h("button", { class: "on", onclick: press(startDialog) }, "Start…"), d.id === null ? null : h("button", { class: "rmc", onclick: removeDialog }, "Delete…")),
      h("div", { class: "blk" }, h("label", {}, "name ", name), d.steps[0].kind === "ramp" ? h("label", {}, "the first ramp starts at ", num(() => d.start_c, (v) => { d.start_c = v; }, "Start of the first ramp, °C", { placeholder: "beer" }), " °C (blank: the beer's temperature)") : null),
      drawing,
      h("table", { class: "tbl w steps" }, h("tr", {}, ["", "step", "at, or to", "for", "begins", "", ""].map((x, i) => h("th", { class: i === 1 ? "l" : i === 5 ? "fill l" : null }, x))), rows),
      h("button", { class: "wkb", onclick: () => { const last = d.steps[d.steps.length - 1]; if (last.h === null && last.kind !== "ramp") last.h = 24; d.steps.push({ kind: "hold", c: last.c, h: null }); again(`tr:nth-child(${d.steps.length + 1}) select`); } }, "+ step"),
      h("p", { class: "hint" }, "Each step lasts until the next begins, by the clock. Leave the hours of a last hold or limit blank, and it goes on until you stop it."),
      limits && !E.limits ? h("p", { class: "say warn" }, "Temp Limits cannot be used on this ITC yet: bench test T3 comes first.") : null,
      h("details", { class: "wrote", open: E.more || null, ontoggle: (e) => { E.more = e.currentTarget.open; } }, h("summary", {}, "How it is done"),
        h("div", { class: "blk" }, h("label", {}, "write a new set point at most every ", num(() => d.every_min, (v) => { d.every_min = v; }, "Interval, minutes"), " min (10 to 240)")),
        h("div", { class: "blk" }, h("label", {}, "in a limit, the idle side starts only ", num(() => d.wide_c, (v) => { d.wide_c = v; }, "Held-off side, °C"), " °C away from the set point (5 to 15)")),
        h("div", { class: "blk" }, h("label", {}, "in a limit, the set point follows the beer in steps of ", num(() => d.follow_c, (v) => { d.follow_c = v; }, "Steps, °C"), " °C (0.5 to 3)"))));
  }

  // Before a draft that is not saved is given up.
  function leave(then, stay = null) {
    if (!E.dirty) { then(); return; }
    dialog("Not saved", [h("p", {}, `What you changed in ${E.draft.name || "the new programme"} would be lost.`)], [["Go on without saving", async () => { E.dirty = false; setTimeout(then, 0); return true; }, "del"]]);
    if (stay) stay();
  }

  async function store() {
    const { id, ...body } = E.draft, p = await post(id === null ? "programmes" : `programmes/${id}`, body);
    E.list = (await get("programmes")).programmes;
    pick(p.id);
    paint(true);
    return p;
  }

  function removeDialog() {
    const d = E.draft;
    dialog(`Delete ${d.name}?`, [h("p", {}, "The programme goes; what it did stays in the readings. One that is running is not touched.")], [["Delete it", async () => {
      await post(`programmes/${d.id}/delete`);
      E.draft = null;
      await load();
      paint(true);
      return true;
    }, "del"]]);
  }

  async function startDialog() {
    if (E.dirty || E.draft.id === null) await store();
    const p = E.draft, l = S.now.last, at = h("input", { class: "in", type: "datetime-local", value: box(here()), "aria-label": "Start" }), was = at.value, s = p.steps[0];
    dialog(`Start ${p.name}`, [
      h("div", { class: "blk" }, h("span", { class: "k" }, "start"), at),
      h("p", { class: "hint" }, "Now, unless you change it. A time that has been, such as the pitch, makes it join in where it would be by now; a time to come makes it wait."),
      h("p", {}, `First: ${doing(s)}${s.kind === "ramp" && p.start_c !== null ? `, from ${c1(p.start_c)}` : ""}. The beer is at ${l ? c1(l.temp_c) : "–"} °C, the set point at ${l ? c1(l.set_c) : "–"}. From here on the programme moves the set point; if you change it at the ITC, the programme pauses.`),
    ], [["Start", async () => {
      const t = at.value === was ? null : unbox(at.value);
      if (at.value !== was && t === null) throw new Error("A date and a time.");
      return act("runs", { programme: p.id, at: t }, "Start all the same");
    }]]);
  }

  function importDialog() {
    const file = h("input", { class: "in", type: "file", accept: ".yaml,.yml,.json", "aria-label": "Design" }), found = h("div", {});
    let close = null;
    const take = (p) => { E.draft = { id: null, ...p }; E.dirty = true; close(); paint(true); };
    file.addEventListener("change", async () => {
      found.replaceChildren();
      try {
        if (!file.files[0]) return;
        if (file.files[0].size > 50000) throw new Error("That file is too long for a design.");
        const list = (await post("design", { text: await file.files[0].text() })).programmes;
        if (list.length === 1) take(list[0]);
        else found.append(h("p", {}, "It has several plans. Which one?"), ...list.map((p) => h("button", { onclick: () => take(p) }, p.name)));
      } catch (err) { found.replaceChildren(h("div", { class: "fmsg warn" }, err.message)); }
    });
    close = dialog("From BrewCalc", [h("p", {}, "Choose the design. Its fermentation schedule plan becomes ramps and holds, which you can change, and add limits to, before you save it."), h("div", { class: "blk" }, file), found,
      h("p", { class: "hint" }, "From your records: records, brewcalc, brews, the brew, design.yaml. From BrewCalc as a visitor: the file of Download design. Only the plan is read; nothing is written back.")], []);
  }

  // ---------------------------------------------------------------- painting

  // The part above the editor changes by itself; the editor only when something was pressed, so that nothing is lost while typing.
  function paint(all = false) {
    const card = el();
    if (!S.now || !E.draft || !card) return;
    const r = present(), edit = !E.edit && (!r || E.open);
    if (E.edit && (!r || r.id !== E.edit.run || r.step !== E.edit.step || Math.abs(r.step_t0 - E.edit.step_t0) > 2)) {
      E.edit = null;
      notice("The programme went on meanwhile, so what you were changing was closed. Look where it is now.");
      paint(true);
      return;
    }
    if (all || !card.firstChild || E.painted !== `${r ? r.id : ""}`) {
      E.painted = `${r ? r.id : ""}`;
      card.replaceChildren(h("header", {}, h("h2", {}, "Programme"), h("div", { class: "hd", id: "aim" }), r && !E.edit ? h("button", { class: "wkb last", onclick: () => { E.open = !E.open; paint(true); } }, E.open ? "hide the programmes" : "programmes…") : null),
        h("div", { class: "inp", id: "run" }), E.edit ? h("div", { class: "inp" }, changer(r)) : edit ? h("div", { class: "inp" }, editor()) : "");
    }
    const kv = (k, v) => h("span", { class: "kv" }, h("span", { class: "k" }, k), h("b", {}, v)), t = here();
    document.getElementById("aim").replaceChildren(...(r && r.state === "running" && t >= r.step_t0 ? [kv(["high", "low"].includes(r.steps[r.step].kind) ? "limit" : "target", `${c1(r.target_c)} °C`), kv("set point", S.now.last ? `${c1(S.now.last.set_c)} °C` : "–")] : []));
    document.getElementById("run").replaceChildren(...[heldOff(), r ? running(r) : ended(S.now.run)].flat().filter(Boolean));
  }

  // The cell in the readout.
  function cell() {
    const r = present(), t = here();
    if (!r) return ["none", null, "the ITC holds its set point"];
    const s = r.steps[r.step], next = r.begins[r.step + 1];
    if (r.state === "paused") return ["paused", "gone", r.why === "by_hand" ? "changed at the ITC" : r.why === "failed" ? "the ITC takes no writes" : r.name];
    if (t < r.step_t0) return ["waiting", null, `starts ${full(r.step_t0)}`];
    return [`${{ ramp: "ramp", hold: "hold", high: "limit high", low: "limit low" }[s.kind]} ${c1(r.target_c)}`, "aim", `step ${r.step + 1} of ${r.steps.length}${next ? `, ${long(Math.max(0, next - t))} left` : ""}`];
  }

  // After a change of the settings: a new programme that nobody has touched yet takes the new defaults.
  function fresh() { if (E.draft && E.draft.id === null && !E.dirty) { pick(null); paint(true); } }

  return { load, paint, cell, fresh };
}
