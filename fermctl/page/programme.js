// A programme as a curve and in words, for the editor and for the one that runs. The rules are the controller's (programme.py);
// this only draws them. No state and no page in here, so it can be tested in Node.
import { minutes, ticks } from "./graph.js";

export const NAMES = { ramp: "Ramp", hold: "Hold", high: "Temp Limit High", low: "Temp Limit Low" };
export const PLOT = { H: 222, L: 62, R: 16, T: 30, B: 176 };
const APART = 46;                                        // pixels between two marks of the time: ten days still have a clock at the usual width
const number = (v) => typeof v === "number" && Number.isFinite(v);
const n1 = (v) => v.toFixed(1);

// Each step as a stretch: from h0 to h1 hours, c0 to c1 °C. open: until it is stopped. guess: a ramp after a limit begins at the beer's
// temperature, which nobody knows before; drawn from the limit. Steps not filled in yet are left out.
export function curve(steps, start = null, beer = null) {
  const out = [];
  let h = 0, c = null, last = null;
  for (const [i, s] of steps.entries()) {
    if (!number(s.c) || (s.h === null ? i < steps.length - 1 || s.kind === "ramp" : !number(s.h) || s.h <= 0)) continue;
    const from = s.kind !== "ramp" ? s.c : last ? c : number(start) ? start : number(beer) ? beer : s.c;
    const span = s.h === null ? Math.max(24, h * 0.12) : s.h;
    out.push({ i, kind: s.kind, h0: h, h1: h + span, c0: from, c1: s.c, open: s.h === null, guess: s.kind === "ramp" && (last ? last.kind === "high" || last.kind === "low" : !number(start)) });
    last = s; c = s.c; h += span;
  }
  return out;
}

// °C a day of a ramp, and how often that is a step of 0.1 °C; null if the start is not known.
export function slope(s) {
  if (s.kind !== "ramp" || s.guess || s.c1 === s.c0) return null;
  const day = ((s.c1 - s.c0) / (s.h1 - s.h0)) * 24;
  return { day, every_min: 144 / Math.abs(day) };
}

// What a programme on its way becomes when its present step and what follows are changed (runs.py, change), for the picture of it.
// base: now, or when it was paused, or when it is to start. present: {kind, c, ends}. at: the index of the step that is then the present one.
export function changed(r, base, present, later) {
  const i = r.step, old = r.steps[i], gone = Math.max(0, base - r.step_t0) / 3600, left = present.ends === null ? null : (present.ends - base) / 3600, end = r.begins[i + 1];
  const same = present.ends === null || end === null ? present.ends === end : Math.abs(present.ends - end) <= 30, over = !same && left !== null && left * 3600 <= 30;
  if (!over && present.kind === old.kind && present.c === old.c && (same || old.kind !== "ramp")) return { cut: false, at: i, steps: [...r.steps.slice(0, i), { ...old, h: left === null ? null : gone + left }, ...later] };
  const reached = old.kind !== "ramp" ? old.c : number(r.target_c) ? r.target_c : r.resume && r.resume.place && number(r.resume.place[1]) ? r.resume.place[1] : old.c;
  const past = [...r.steps.slice(0, i), ...(gone > 1 / 60 ? [{ kind: old.kind, c: reached, h: gone }] : [])];
  return { cut: true, at: past.length, steps: [...past, ...(over ? [] : [{ kind: present.kind, c: present.c, h: left }]), ...later] };
}

// When each step begins and ends, from `base` on. A step has hours (h), or an end typed as a time (until), which then stays when others move.
export function times(rows, base) {
  let t = base;
  return rows.map((s) => {
    const begins = t, ends = s.pinned ? s.until : t === null || !number(s.h) ? null : Math.round(t + s.h * 3600);
    t = ends;
    return { begins, ends, h: s.pinned ? (begins === null || s.until === null ? null : (s.until - begins) / 3600) : s.h };
  });
}

export const span = (h) => (h < 48 ? `${Number(h.toFixed(1))} h` : `${Number((h / 24).toFixed(1))} days`);

// Labels of these widths beside each other: each as near its place in `xs` (in order) as it can be with none over another, inside [lo, hi].
// Those that would touch are moved apart round their middle; the rest stay where they belong. Null if there is no room for all.
export function spread(xs, widths, lo, hi, gap = 3) {
  if (!xs.length) return [];
  const off = [0];
  for (let i = 1; i < xs.length; i++) off.push(off[i - 1] + (widths[i - 1] + widths[i]) / 2 + gap);
  const least = lo + widths[0] / 2, most = hi - widths[widths.length - 1] / 2 - off[off.length - 1], groups = [];
  if (most < least) return null;
  xs.forEach((x, i) => {
    groups.push({ sum: x - off[i], n: 1 });
    for (let a, b; groups.length > 1 && (a = groups[groups.length - 2], b = groups[groups.length - 1], a.sum / a.n > b.sum / b.n); groups.pop()) { a.sum += b.sum; a.n += b.n; }
  });
  return groups.flatMap((g) => Array(g.n).fill(Math.max(least, Math.min(most, g.sum / g.n)))).map((y, i) => y + off[i]);
}

// The lines where the steps begin, each with its number over the graph. If there is no room for every number, the oldest steps that are over go
// without, then the last ones; the present one never.
function begins(parts, X, W, step, label) {
  const { L, T, B } = PLOT, wide = (p) => (label(p.i) > 9 ? 20 : 14);
  const all = parts.filter((p) => label(p.i) !== null), told = [...all];
  let xs = null;
  while (told.length && !(xs = spread(told.map((p) => X(p.h0)), told.map(wide), L - 10, W - 4))) told.splice(told[0].i < step ? 0 : told.length - 1, 1);
  return all.map((p) => {
    const k = told.indexOf(p), x = n1(X(p.h0)), n = label(p.i), cls = `g-step${step !== null && p.i < step ? " out" : p.i === step ? " sel" : ""}`;
    if (k < 0) return `<g class="${cls}" data-s="${n}"><path d="M${x},${T}V${B}"/></g>`;
    const c = xs[k], w = wide(p);
    return `<g class="${cls}" data-s="${n}"><title>Step ${n}: ${NAMES[p.kind]}${p.kind === "ramp" ? " to" : ""} ${n1(p.c1)} °C</title><path d="M${n1(c)},17L${x},${T}V${B}"/>`
      + `<rect x="${n1(c - w / 2)}" y="3" width="${w}" height="14" rx="3"/><text x="${n1(c)}" y="14" text-anchor="middle">${n}</text></g>`;
  }).join("");
}

// `t0`: when it began, by the clock, for a time under the graph; null if that is not known. `off`: hours of pauses, which the curve leaves out.
// `label`: the number of a step, by its place in the curve; null for a piece that has none.
// `legend`: false leaves the line of words under the graph out, as in graph.js.
// `at`: {h, c}, where it stands and what the beer measures. `step`: the present one, set off from the others. `was`: another curve, faint behind it.
export function plot(parts, { width, at = null, step = null, was = [], t0 = null, off = 0, label = (i) => i + 1, legend = true }) {
  if (!parts.length) return "";
  const { L, R, T, B } = PLOT, H = legend ? PLOT.H : B + 34, W = width, o = [], end = Math.max(24, ...[...parts, ...was].map((p) => p.h1), at ? at.h : 0);
  const all = [...parts, ...was].flatMap((p) => [p.c0, p.c1]).concat(at && number(at.c) ? [at.c] : []);
  let lo = Math.floor(Math.min(...all) - 0.8), hi = Math.ceil(Math.max(...all) + 0.8);
  const X = (h) => L + (h / end) * (W - L - R), Y = (c) => T + ((hi - c) / (hi - lo)) * (B - T);
  const day = [1, 2, 7, 14, 28, 91].find((n) => end / 24 / n <= (W - L - R) / APART) || 182, view = t0 === null ? null : { t0, t1: t0 + end * 3600 };
  const time = view ? ticks(view, t0, W - L - R, APART).map((k) => ({ ...k, h: (k.t - t0) / 3600 })) : Array.from({ length: Math.floor(end / 24 / day + 1e-9) + 1 }, (_, n) => ({ h: n * day * 24, a: n * day, b: "" }));
  for (const k of time) o.push(`<line class="g-grid" x1="${n1(X(k.h))}" x2="${n1(X(k.h))}" y1="${T}" y2="${B}"/><text class="g-tick" x="${n1(X(k.h))}" y="${B + 15}" text-anchor="middle">${k.a}</text>${k.b ? `<text class="g-tick g-date" x="${n1(X(k.h))}" y="${B + 28}" text-anchor="middle">${k.b}</text>` : ""}`);
  for (let c = lo; c <= hi; c += hi - lo > 16 ? 5 : hi - lo > 8 ? 2 : 1) o.push(`<line class="g-grid" x1="${L}" x2="${W - R}" y1="${n1(Y(c))}" y2="${n1(Y(c))}"/><text class="g-tick" x="${L - 6}" y="${n1(Y(c) + 4)}" text-anchor="end">${c}</text>`);
  o.push(begins(parts, X, W, step, label));
  let last = null;
  for (const p of was) {
    o.push(`<path class="g-was" d="M${last ? `${n1(X(p.h0))},${n1(Y(last.c1))}L` : ""}${n1(X(p.h0))},${n1(Y(p.c0))}L${n1(X(p.h1))},${n1(Y(p.c1))}"/>`);
    last = p;
  }
  let before = null;
  for (const p of parts) {
    const a = n1(X(p.h0)), z = n1(X(p.h1)), y0 = n1(Y(p.c0)), y1 = n1(Y(p.c1)), cls = `g-plan${p.i === step ? " lit" : ""}`;
    if (p.kind === "high" || p.kind === "low") {                 // the side where the beer is left alone is shaded
      const top = p.kind === "high" ? Y(p.c1) : T, bottom = p.kind === "high" ? B : Y(p.c1);
      o.push(`<rect class="g-free" x="${a}" y="${n1(top)}" width="${n1(X(p.h1) - X(p.h0))}" height="${n1(bottom - top)}"/><line class="${cls} lim" x1="${a}" x2="${z}" y1="${y0}" y2="${y1}"/>`);
      if (X(p.h1) - X(p.h0) > 270) o.push(`<text class="g-tick" x="${n1((X(p.h0) + X(p.h1)) / 2)}" y="${n1(p.kind === "high" ? Math.min(Y(p.c1) + 14, B - 3) : Math.max(Y(p.c1) - 6, T + 9))}" text-anchor="middle">${p.kind === "high" ? "left alone below the line, cooled at it" : "left alone above the line, heated at it"}</text>`);
    } else {
      if (before && before.kind !== "high" && before.kind !== "low" && before.c1 !== p.c0) o.push(`<line class="${cls}" x1="${a}" x2="${a}" y1="${n1(Y(before.c1))}" y2="${y0}"/>`);
      o.push(`<line class="${cls}${p.guess ? " guess" : ""}" x1="${a}" x2="${z}" y1="${y0}" y2="${y1}"/>`);
    }
    if (p.open) o.push(`<text class="g-tick" x="${z}" y="${n1(Math.max(T + 9, Y(p.c1) - 7))}" text-anchor="end">until stopped</text>`);
    before = p;
  }
  if (at) {
    const x = n1(X(Math.min(at.h, end)));
    o.push(`<line class="g-now" x1="${x}" x2="${x}" y1="${T}" y2="${B}"/>`);
    if (number(at.c)) o.push(`<circle class="g-dot" cx="${x}" cy="${n1(Y(at.c))}" r="4"/>`);
  }
  o.push(`<rect class="g-axis" x="${L}" y="${T}" width="${W - L - R}" height="${B - T}"/><text class="g-tick" x="${L - 30}" y="${T + 4}" text-anchor="end">°C</text>`
    + (!legend ? "" : `<text class="g-tick" x="${W - R}" y="${H - 2}" text-anchor="end">${view && minutes(view, W - L - R, APART) ? "local time" : "days from its start"}${view && off > 1 / 6 ? `; ${span(off)} of pauses left out, so times before them are up to that much late` : ""}${at ? "; the line is now, the dot the beer" : ""}${was.length ? "; faint: as it was" : ""}</text>`));
  return `<svg class="graph big" viewBox="0 0 ${W} ${H}" role="img" aria-label="The programme as a curve">${o.join("")}</svg>`;
}
