// The graph: when the ITC heated and cooled, and under it temperature and set point. Drawn as BrewCalc draws its own
// (primary.js), at the width of the card. No state and no page in here, so it can be tested in Node.
export const DAY = 86400;
export const LEAST = 3600;                               // s, the closest look
export const BOX = { H: 330, L: 62, R: 16, T: 52, B: 274 };
const LANE = 9, LANES = 4;                               // height of a strip, and where the first one begins

const p2 = (n) => String(n).padStart(2, "0");
const D = (t) => new Date(t * 1000);
export const day = (t) => `${p2(D(t).getDate())}/${p2(D(t).getMonth() + 1)}`;
export const clock = (t) => `${p2(D(t).getHours())}:${p2(D(t).getMinutes())}`;
export const full = (t) => `${D(t).getFullYear()}-${p2(D(t).getMonth() + 1)}-${p2(D(t).getDate())} ${clock(t)}`;

// The view moved by `by` seconds and kept inside [lo, hi]; as long as before unless there is less than that.
export function moved(view, by, lo, hi) {
  const w = Math.min(view.t1 - view.t0, hi - lo);
  const t0 = Math.max(lo, Math.min(hi - w, view.t0 + by));
  return { t0, t1: t0 + w };
}

// The view made longer or shorter by `factor`, with the time `about` staying where it is on the screen; inside [lo, hi], on whole seconds.
export function zoomed(view, factor, about, lo, hi) {
  const was = view.t1 - view.t0, w = Math.min(hi - lo, Math.max(LEAST, was * factor));
  const v = moved({ t0: about - ((about - view.t0) * w) / was, t1: about + ((view.t1 - about) * w) / was }, 0, lo, hi);
  return { t0: Math.round(v.t0), t1: Math.round(v.t1) };
}

// Whole degrees round what is in view, at least two of them.
export function degrees(g, view) {
  let lo = Infinity, hi = -Infinity;
  const take = (c) => { if (c !== null) { lo = Math.min(lo, c); hi = Math.max(hi, c); } };
  for (const p of g.points) if (p && p[0] >= view.t0 && p[0] <= view.t1) take(p[1]);
  for (const s of g.sets) if (s[1] >= view.t0 && s[0] <= view.t1) take(s[2]);
  for (const a of g.aims || []) for (const p of a.points) if (p[0] >= view.t0 && p[0] <= view.t1) take(p[1]);
  if (lo > hi) return [17, 21];
  lo = Math.floor(lo - 0.3); hi = Math.ceil(hi + 0.3);
  return hi - lo < 2 ? [lo, lo + 2] : [lo, hi];
}

const APART = 52;                                        // pixels from mark to mark, at least
const roomFor = (width, apart) => Math.max(3, Math.floor(width / apart));
// Minutes from mark to mark on the clock; undefined if the view is too long for a clock.
export const minutes = (view, width, apart = APART) => [5, 10, 15, 30, 60, 120, 180, 360, 720].find((n) => (view.t1 - view.t0) / 60 / n <= roomFor(width, apart));

// The marks on the time axis: the clock, with the date under the first mark of each day. A view too long for that has
// days: counted from `zero`, with their dates, for a whole log, else the dates alone.
export function ticks(view, zero, width, apart = APART) {
  const span = view.t1 - view.t0, room = roomFor(width, apart), out = [], every = minutes(view, width, apart);
  const at = D(view.t0);
  at.setHours(0, 0, 0, 0);
  if (every) {
    let before = "";
    while (at.getTime() / 1000 <= view.t1) {           // by the calendar, so that the marks stay right when the clocks change
      const t = at.getTime() / 1000;
      if (t >= view.t0) { out.push({ t, a: clock(t), b: day(t) === before ? "" : day(t) }); before = day(t); }
      if (every < 60) at.setTime(at.getTime() + every * 60000); else at.setHours(at.getHours() + every / 60);
    }
    return out;
  }
  if (zero !== null) {
    const step = [1, 2, 7, 14, 28, 91].find((n) => span / DAY / n <= room) || 182;
    for (let d = Math.ceil((view.t0 - zero) / DAY / step) * step; zero + d * DAY <= view.t1; d += step) out.push({ t: zero + d * DAY, a: String(d), b: day(zero + d * DAY) });
    return out;
  }
  while (at.getTime() / 1000 <= view.t1) {
    const t = at.getTime() / 1000;
    if (t >= view.t0) out.push({ t, a: day(t), b: "" });
    at.setDate(at.getDate() + Math.ceil(span / DAY / room));
  }
  return out;
}

const n1 = (v) => v.toFixed(1);

// g: the API's graph. view: {t0, t1}, inside or over the edge of g. marks: [{n, t}]. zero: the start for a count of days, or null.
// legend: false leaves the line of words under the graph out, for a page that has its own (the web site, on a phone).
export function draw(g, view, { width, marks = [], zero = null, scale = null, pan = false, legend = true }) {
  const { L, R, T, B } = BOX, H = legend ? BOX.H : B + 34, W = width, IN = W - L - R, o = [];
  const X = (t) => L + ((t - view.t0) / (view.t1 - view.t0)) * IN;
  const [lo, hi] = scale || degrees(g, view);
  const Y = (c) => T + (1 - (c - lo) / (hi - lo)) * (B - T);
  const seen = (a, z) => z >= view.t0 && a <= view.t1;
  const cut = (t) => Math.max(L, Math.min(W - R, X(t)));
  for (let c = lo; c <= hi; c += hi - lo > 16 ? 5 : hi - lo > 8 ? 2 : 1) {
    o.push(`<line class="g-grid" x1="${L}" x2="${W - R}" y1="${n1(Y(c))}" y2="${n1(Y(c))}"/><text class="g-tick g-tl" x="${L - 6}" y="${n1(Y(c) + 4)}" text-anchor="end">${c}</text>`);
  }
  o.push(`<text class="g-tick g-tl" x="${L - 14}" y="${T - 10}" text-anchor="end">°C</text>`);
  for (const k of ticks(view, zero, IN)) {
    const x = n1(X(k.t));
    o.push(`<line class="g-grid" x1="${x}" x2="${x}" y1="${T}" y2="${B}"/><text class="g-tick" x="${x}" y="${B + 15}" text-anchor="middle">${k.a}</text>`
      + (k.b ? `<text class="g-tick g-date" x="${x}" y="${B + 28}" text-anchor="middle">${k.b}</text>` : ""));
  }
  for (const h of g.gaps) if (seen(h.t0, h.t1)) o.push(`<rect class="g-gap" x="${n1(cut(h.t0))}" y="${T}" width="${n1(Math.max(2, cut(h.t1) - cut(h.t0)))}" height="${B - T}"/>`);
  const near = marks.filter((m) => m.t >= view.t0 && m.t <= view.t1);
  for (const m of near) o.push(`<line class="g-mark" x1="${n1(X(m.t))}" x2="${n1(X(m.t))}" y1="${T}" y2="${B}"/>`);
  o.push(`<rect class="g-axis" x="${L}" y="${T}" width="${IN}" height="${B - T}"/>`);
  let temp = "", set = "", up = true, last = null;
  for (const p of g.points) {
    if (!p) { up = true; continue; }
    temp += `${up ? "M" : "L"}${n1(X(p[0]))},${n1(Y(p[1]))}`;
    up = false;
  }
  for (const s of g.sets) {                              // broken where nothing was read: the set point is not known there either
    if (s[2] === null) { last = null; continue; }
    set += `${last !== null && s[0] <= last ? "L" : "M"}${n1(X(s[0]))},${n1(Y(s[2]))}L${n1(X(s[1]))},${n1(Y(s[2]))}`;
    last = s[1];
  }
  const aims = (g.aims || []).map((a) => `<path class="g-aim${a.kind === "high" || a.kind === "low" ? " lim" : ""}" d="M${a.points.map((p) => `${n1(X(p[0]))},${n1(Y(p[1]))}`).join("L")}"/>`).join("");
  o.push(`<g clip-path="url(#g-in)">${aims}<path class="g-temp" d="${temp}"/><path class="g-set" d="${set}"/></g>`);
  if (!g.points.length) o.push(`<text class="g-none" x="${L + IN / 2}" y="${(T + B) / 2}" text-anchor="middle">no readings in this time</text>`);
  [["heating", "g-heat"], ["cooling", "g-cool"]].forEach(([what, cls], i) => {
    const y = LANES + i * (LANE + 4);
    o.push(`<text class="g-tick" x="${L - 6}" y="${y + 8}" text-anchor="end">${what}</text><rect class="g-lane" x="${L}" y="${y}" width="${IN}" height="${LANE}"/>${g.output_known ? "" : `<text class="g-tick" x="${L + 6}" y="${y + 8}">not known</text>`}`);
    for (const r of g.runs) if (r[2] === what && seen(r[0], r[1])) o.push(`<rect class="${cls}" x="${n1(cut(r[0]))}" y="${y}" width="${n1(Math.max(1, cut(r[1]) - cut(r[0])))}" height="${LANE}"/>`);
  });
  for (const m of near) o.push(`<g class="g-num${m.lit ? " lit" : ""}" data-m="${m.n}"><title>Drag to move, click to change</title><rect class="g-grip" x="${n1(X(m.t) - 13)}" y="${T - 22}" width="26" height="24"/><rect x="${n1(X(m.t) - (m.n > 9 ? 10 : 7))}" y="${T - 15}" width="${m.n > 9 ? 20 : 14}" height="14" rx="3"/><text x="${n1(X(m.t))}" y="${T - 4}" text-anchor="middle">${m.n}</text></g>`);
  const y = H - 4;
  if (legend) o.push(`<line class="g-temp" x1="${L}" x2="${L + 16}" y1="${y - 4}" y2="${y - 4}"/><text class="g-tick" x="${L + 21}" y="${y}">temperature</text>`
    + `<line class="g-set" x1="${L + 112}" x2="${L + 128}" y1="${y - 4}" y2="${y - 4}"/><text class="g-tick" x="${L + 133}" y="${y}">set point</text>`
    + `<rect class="g-gap k" x="${L + 210}" y="${y - 9}" width="12" height="10"/><text class="g-tick" x="${L + 227}" y="${y}">no readings</text>`
    + (aims ? `<line class="g-aim" x1="${L + 316}" x2="${L + 334}" y1="${y - 4}" y2="${y - 4}"/><text class="g-tick" x="${L + 339}" y="${y}">programme</text><line class="g-aim lim" x1="${L + 414}" x2="${L + 432}" y1="${y - 4}" y2="${y - 4}"/><text class="g-tick" x="${L + 437}" y="${y}">its limit</text>` : "")
    + `<text class="g-tick" x="${W - R}" y="${y}" text-anchor="end">${zero !== null && !minutes(view, IN) ? "days from the start of the log" : pan ? "local time; drag to move" : "local time"}</text>`);
  o.push(`<g class="hov" visibility="hidden"><line class="g-cross" y1="${LANES}" y2="${B}"/><circle class="g-dot" r="4"/></g>`);
  return `<svg class="graph big${pan ? " pan" : ""}" viewBox="0 0 ${W} ${H}" role="img" aria-label="Temperature and set point over time, with heating and cooling"><clipPath id="g-in"><rect x="${L}" y="${T}" width="${IN}" height="${B - T}"/></clipPath>${o.join("")}</svg>`;
}

// Where a note lands that is dragged by dx pixels from t: on a whole minute, and no further than what is in view of [lo, hi].
export function dropped(t, dx, view, width, lo, hi) {
  const to = t + (dx / (width - BOX.L - BOX.R)) * (view.t1 - view.t0), a = Math.ceil(Math.max(lo, view.t0)), z = Math.floor(Math.min(hi, view.t1));
  return Math.max(a, Math.min(z, Math.round(to / 60) * 60));
}

// What the graph knows at time t: a gap, or the nearest reading drawn, with the set point and what the ITC was doing.
export function at(g, t) {
  const gap = g.gaps.find((h) => t > h.t0 && t < h.t1);
  if (gap) return { gap };
  let a = 0, z = g.points.length - 1, best = null;
  while (a <= z) {                                       // by halves; an empty place between two stretches counts as its left neighbour
    const m = (a + z) >> 1, p = g.points[m] || g.points[m - 1];
    if (!p) { a = m + 1; continue; }
    if (!best || Math.abs(p[0] - t) < Math.abs(best[0] - t)) best = p;
    if (p[0] < t) a = m + 1; else z = m - 1;
  }
  if (!best) return null;
  const s = g.sets.find((x) => best[0] >= x[0] && best[0] < x[1]), r = g.runs.find((x) => best[0] >= x[0] && best[0] < x[1]);
  const out = { t: best[0], c: best[1], set: s ? s[2] : null, output: r ? r[2] : g.output_known ? "off" : null };
  const line = (g.aims || []).find((x) => best[0] >= x.points[0][0] && best[0] <= x.points[x.points.length - 1][0]);
  if (line) {                                               // what the programme wanted then, between two corners of its line
    const j = Math.max(1, line.points.findIndex((p) => p[0] >= best[0])), [p, q] = [line.points[j - 1], line.points[j] || line.points[j - 1]];
    out.aim = { kind: line.kind, c: q[0] === p[0] ? p[1] : p[1] + ((q[1] - p[1]) * (best[0] - p[0])) / (q[0] - p[0]) };
  }
  return out;
}
