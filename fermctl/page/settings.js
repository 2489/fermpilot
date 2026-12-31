// The Settings card, made like BrewCalc's form for its constants (profiles.js): unit, range, the value now, the new one, the default,
// and under it every change with its date. The controller checks each value itself; what is checked in here only saves a way there.
const number = (v) => typeof v === "number" && Number.isFinite(v);

// What is wrong with the values typed so far, by setting. edits: {key: number or NaN}.
export function issues(list, edits) {
  const out = {}, now = Object.fromEntries(list.map((s) => [s.key, s.key in edits ? edits[s.key] : s.value]));
  for (const s of list) {
    const v = now[s.key];
    if (!(s.key in edits)) continue;
    if (!number(v)) out[s.key] = "a number";
    else if (v < s.lo) out[s.key] = `at least ${s.lo}`;
    else if (v > s.hi) out[s.key] = `at most ${s.hi}`;
    else if (Math.abs(v * 10 ** s.places - Math.round(v * 10 ** s.places)) > 1e-6) out[s.key] = s.places ? `at most ${s.places} decimal${s.places > 1 ? "s" : ""}` : "a whole number";
  }
  if (now.band_lo_c >= now.band_hi_c) for (const k of ["band_lo_c", "band_hi_c"]) if (k in edits && !out[k]) out[k] = "the lowest must be below the highest";
  return out;
}

// Whether the form can be saved, and the line beside the button.
export function saveState(edits, bad) {
  const n = Object.keys(edits).length, b = Object.keys(bad).length;
  return { can: n > 0 && !b, says: n ? `${n} changed${b ? `; fix ${b}` : ""}` : "nothing changed" };
}

// The line in the card's head.
export function summary(values, list) {
  const off = list.filter((s) => values[s.key] !== s.default);
  return off.length ? `${off.length} not at the default` : "all at their defaults";
}

export function settings({ S, h, dialog, notice, get, post, full, saved }) {
  const E = { data: null, edits: {}, open: false };
  const el = () => document.getElementById("settings");
  const show = (v) => (number(v) ? String(Number(v.toFixed(2))) : "–");

  async function open() {
    E.data = await get("settings");
    E.open = true;
    paint();
  }

  // All or nothing. What it does to old readings, or to a programme on its way, the controller asks about first.
  async function save(sure = false) {
    try { E.data = await post("settings", { values: E.edits, ...(sure ? { sure: true } : {}) }); } catch (err) {
      if (!err.said || !err.said.asks) throw err;
      dialog("Change it all the same?", [h("ul", {}, err.said.asks.map((x) => h("li", {}, x)))], [["Change it", async () => { await save(true); return true; }, "del"]]);
      return;
    }
    E.edits = {};
    await saved();
    paint();
    notice("The settings are changed.", "ok");
  }

  function form() {
    const { settings: list, fixed, changes } = E.data, says = h("span", { class: "k" }), rows = {};
    const saveB = h("button", { class: "on", onclick: async () => { saveB.disabled = true; try { await save(); } catch (err) { notice(err.message); } check(); } }, "Save");
    const undo = h("button", { onclick: () => { E.edits = {}; paint(); } }, "Discard");
    function check() {
      const bad = issues(list, E.edits), st = saveState(E.edits, bad);
      saveB.disabled = !st.can; undo.disabled = !Object.keys(E.edits).length; says.textContent = st.says;
      for (const s of list) {
        const { row, box, reset } = rows[s.key], v = s.key in E.edits ? E.edits[s.key] : s.value;
        row.classList.toggle("chg", s.key in E.edits); box.classList.toggle("bad", s.key in bad); box.title = bad[s.key] || "";
        reset.hidden = v === s.default;
      }
    }
    const line = (s) => {
      const type = (v) => { if (v === undefined || v === s.value) delete E.edits[s.key]; else E.edits[s.key] = v; check(); };
      const box = h("input", { class: "in num", type: "number", step: "any", min: s.lo, max: s.hi, value: show(s.key in E.edits ? E.edits[s.key] : s.value), "aria-label": s.label,
        oninput: () => type(box.value.trim() === "" ? (box.validity.badInput ? NaN : undefined) : Number(box.value)),
        onchange: () => { if (box.value.trim() === "" && !box.validity.badInput) box.value = show(s.value); },
        onkeydown: (e) => { if (e.key === "Enter" && !saveB.disabled) saveB.click(); } });
      const reset = h("button", { class: "wkb", title: "Put the default in the form", "aria-label": `Reset: ${s.label}`, onclick: () => { box.value = show(s.default); type(s.default); } }, "reset");
      const row = h("div", { class: "row", title: s.hint }, h("span", { class: "nm" }, s.label), h("span", { class: "k" }, s.unit), h("span", { class: "k" }, `${s.lo} – ${s.hi}`),
        h("span", { class: "o" }, show(s.value)), box, h("span", { class: "k" }, show(s.default)), h("span", {}, reset));
      rows[s.key] = { row, box, reset };
      return row;
    };
    const groups = [...new Set(list.map((s) => s.group))], of = Object.fromEntries(list.map((s) => [s.key, s]));
    const body = [
      h("p", { class: "hint" }, "A change holds within a minute, for a running programme too. The last group is only filled in: programmes that you have saved, and one that runs, keep their own."),
      h("div", { class: "scroll" }, h("div", { class: "grid c-pf" }, h("div", { class: "row head" }, ["setting", "unit", "range", "now", "new", "default", ""].map((x) => h("span", {}, x))),
        groups.map((g) => [h("div", { class: "row grp" }, h("span", {}, g)), list.filter((s) => s.group === g).map(line)]))),
      h("div", { class: "fields pfsave" }, saveB, undo, says),
      h("h4", {}, "Fixed: these cannot be set"),
      h("div", { class: "grid c-pff" }, fixed.map(([what, v, more]) => h("div", { class: "row" }, h("span", {}, what), h("span", { class: "o" }, v), h("span", { class: "k" }, more)))),
      h("h4", {}, "Changes"),
      changes.length ? h("div", { class: "scroll" }, h("table", { class: "tbl" }, h("tr", {}, ["when", "setting", "from", "to", ""].map((x, i) => h("th", { class: i === 1 ? "l" : null }, x))),
        changes.map((c) => { const s = of[c.key] || { label: c.key, unit: "" };
          return h("tr", {}, h("td", { class: "wh" }, full(c.t)), h("td", { class: "l" }, s.label, c.device ? h("span", { class: "k" }, ` (${c.device})`) : null), h("td", {}, show(c.old)), h("td", { class: "o" }, show(c.new)), h("td", { class: "k" }, s.unit)); })))
        : h("p", { class: "hint" }, "None yet."),
    ];
    check();
    return body;
  }

  function paint() {
    const card = el();
    if (!card || !S.now) return;
    card.replaceChildren(h("header", {}, h("h2", {}, "Settings"), h("div", { class: "hd" }, E.data ? h("span", { class: "k" }, summary(S.now.settings, E.data.settings)) : null),
      h("button", { class: "wkb last", "aria-expanded": String(E.open), onclick: () => { if (E.open) { E.open = false; paint(); } else open().catch((err) => notice(err.message)); } }, E.open ? "hide the settings" : "settings…")),
      E.open ? h("div", { class: "inp" }, form()) : "");
  }

  // Changed in another window, and nothing typed here.
  function look() {
    if (E.open && !Object.keys(E.edits).length && E.data.settings.some((s) => S.now.settings[s.key] !== s.value)) open().catch(() => {});
  }

  return { paint, look };
}
