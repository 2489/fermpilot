"""The arithmetic of the two graphs (fermctl/page/graph.js, programme.js), run in Node where there is one."""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from fermctl.web import PAGE

CHECKS = """
import assert from "node:assert/strict";
import { BOX, DAY, LEAST, at, degrees, draw, dropped, moved, ticks, zoomed } from "GRAPH";
const g = { points: [[100, 18], [200, 18.4], null, [900, 21], [1000, 20.6]], sets: [[100, 260, 18], [900, 1060, 21]], runs: [[900, 1060, "cooling"]],
  gaps: [{ t0: 200, t1: 900, why: ["lost"], open: false }], output_known: true };
const view = { t0: 100, t1: 1100 };

assert.deepEqual(moved({ t0: 10, t1: 20 }, -50, 5, 100), { t0: 5, t1: 15 });          // no further than the readings go
assert.deepEqual(moved({ t0: 10, t1: 20 }, 500, 5, 100), { t0: 90, t1: 100 });
assert.deepEqual(moved({ t0: 10, t1: 20 }, 7, 5, 100), { t0: 17, t1: 27 });
assert.deepEqual(moved({ t0: 10, t1: 200 }, 7, 5, 100), { t0: 5, t1: 100 });

const w = { t0: 60000, t1: 120000 };                                                   // 1000 pixels of graph: 60 s each
assert.equal(dropped(90000, 10, w, 1078, 60000, 120000), 90600);
assert.equal(dropped(90000, 0.4, w, 1078, 60000, 120000), 90000);                      // on a whole minute
assert.equal(dropped(90000, -5000, w, 1078, 30000, 200000), 60000);                    // not out of view
assert.equal(dropped(90000, 5000, w, 1078, 60000, 100010), 100010);                    // nor out of the log

assert.deepEqual(degrees(g, view), [17, 22]);
assert.deepEqual(degrees(g, { t0: 100, t1: 220 }), [17, 19]);                          // only what is in view
assert.deepEqual(degrees({ points: [], sets: [] }, view), [17, 21]);

assert.equal(at(g, 500).gap.why[0], "lost");
assert.deepEqual(at(g, 210), { gap: g.gaps[0] });
assert.deepEqual(at(g, 130), { t: 100, c: 18, set: 18, output: "off" });
assert.deepEqual(at(g, 990), { t: 1000, c: 20.6, set: 21, output: "cooling" });
assert.equal(at({ ...g, output_known: false }, 130).output, null);
assert.equal(at({ ...g, points: [], gaps: [] }, 130), null);

const t0 = Date.UTC(2026, 9, 20, 12) / 1000;                                           // over the change of the clocks, 2026-10-25
const days = ticks({ t0, t1: t0 + 21 * DAY }, t0, 1400);
assert.deepEqual([days.length, days[0].a, days[21].a], [22, "0", "21"]);
const week = ticks({ t0, t1: t0 + 7 * DAY }, null, 700);
assert.ok(week.length > 5 && week.some((k) => k.a === "26/10"));
const local = (...a) => new Date(...a).getTime() / 1000, from = local(2026, 11, 29, 13, 55);
const short = ticks({ t0: from, t1: from + 19.3 * 3600 }, from, 972);                   // a whole log of less than a day: the clock, not one lonely 0
assert.deepEqual(short.map((k) => k.a), ["14:00", "16:00", "18:00", "20:00", "22:00", "00:00", "02:00", "04:00", "06:00", "08:00"]);
assert.deepEqual(short.filter((k) => k.b).map((k) => [k.a, k.b]), [["14:00", "29/12"], ["00:00", "30/12"]]);
assert.ok(short.every((k, i) => !i || k.t - short[i - 1].t === 7200));                 // evenly
assert.deepEqual(ticks({ t0: from, t1: from + 3600 }, null, 972).slice(0, 2).map((k) => k.a), ["13:55", "14:00"]);
for (const n of [1, 3, 24, 100, 400, 2000, 9000]) for (const px of [482, 972, 1800]) for (const z of [null, from]) {
  const some = ticks({ t0: from, t1: from + n * 3600 }, z, px);
  assert.ok(some.length > 1 && some.length <= px / 52 + 1, `${n} h, ${px} px: ${some.length}`);
}

const all = [0, 100 * 3600], v0 = { t0: 0, t1: 100 * 3600 };
const near = zoomed(v0, 0.5, 80 * 3600, ...all);
assert.deepEqual([near.t0 / 3600, near.t1 / 3600], [40, 90]);                          // what is under the pointer stays there
assert.deepEqual(zoomed(near, 2, 80 * 3600, ...all), v0);
assert.deepEqual(zoomed(near, 50, 80 * 3600, ...all), v0);                             // never more than there is
assert.deepEqual(zoomed(v0, 0.5, 100 * 3600, ...all), { t0: 50 * 3600, t1: 100 * 3600 });
const close = zoomed(near, 0.0001, 80 * 3600, ...all);
assert.equal(close.t1 - close.t0, LEAST);
assert.deepEqual(zoomed({ t0: 0, t1: 600 }, 0.5, 300, 0, 600), { t0: 0, t1: 600 });    // a log shorter than the closest look
assert.ok(ticks({ t0, t1: t0 + 300 * DAY }, t0, 500).length < 12);

const h = { ...g, aims: [{ kind: "ramp", points: [[100, 18], [200, 19]] }, { kind: "high", points: [[900, 23], [1000, 23]] }] };
assert.deepEqual(at(h, 130).aim, { kind: "ramp", c: 18 });                             // what the programme wanted then
assert.deepEqual(at(h, 990).aim, { kind: "high", c: 23 });
assert.equal(at(g, 990).aim, undefined);
assert.deepEqual(degrees(h, view), [17, 24]);
const aimed = draw(h, view, { width: 1000 });
assert.ok(!/NaN|undefined/.test(aimed) && aimed.includes('class="g-aim lim" d="M'));

const plain = draw(g, view, { width: 340, legend: false });                              // for a page with words of its own
assert.ok(!plain.includes("local time") && !plain.includes("no readings") && plain.includes('viewBox="0 0 340 308"') && plain.includes("cooling"));
const svg = draw(g, view, { width: 1000, marks: [{ n: 1, t: 150 }, { n: 2, t: 5000 }], zero: 100, pan: true });
assert.ok(!/NaN|undefined|Infinity/.test(svg));
for (const [, y] of svg.matchAll(/class="g-(?:lane|heat|cool)"[^>]* y="([0-9.]+)"/g)) assert.ok(Number(y) + 9 < BOX.T - 22);   // over the graph, clear of the notes' numbers
assert.equal(/class="g-temp" d="([^"]+)"/.exec(svg)[1].split("M").length - 1, 2);     // a line on each side of the gap
assert.equal(/class="g-set" d="([^"]+)"/.exec(svg)[1].split("M").length - 1, 2);
assert.ok(svg.includes('data-m="1"') && !svg.includes('data-m="2"'));
assert.ok(draw({ ...g, points: [], sets: [], runs: [], gaps: [] }, view, { width: 600 }).includes("no readings in this time"));
"""

PROGRAMME = """
import assert from "node:assert/strict";
import { PLOT, changed, curve, plot, slope, span, spread, times } from "PROGRAMME";
const steps = (...a) => a.map(([kind, c, h]) => ({ kind, c, h }));
const parts = curve(steps(["hold", 18, 72], ["ramp", 21, 24], ["high", 22, 100], ["ramp", 19, 24], ["hold", 15, null]));
assert.deepEqual(parts.map((p) => [p.h0, p.c0, p.c1, p.guess]), [[0, 18, 18, false], [72, 18, 21, false], [96, 22, 22, false], [196, 22, 19, true], [220, 15, 15, false]]);
assert.ok(parts[4].open && parts[4].h1 > 240);
assert.deepEqual(slope(parts[1]), { day: 3, every_min: 48 });                          // the table of design 2
assert.equal(slope(parts[3]), null);
assert.deepEqual(curve(steps(["ramp", 20, 10]), 18).map((p) => [p.c0, p.guess]), [[18, false]]);
assert.deepEqual(curve(steps(["ramp", 20, 10]), null, 17.5).map((p) => [p.c0, p.guess]), [[17.5, true]]);
assert.equal(curve(steps(["ramp", null, null], ["hold", NaN, 3], ["hold", 20, 0], ["hold", 20, null], ["ramp", 20, null])).length, 0);   // not filled in yet
assert.equal(plot([], { width: 900 }), "");
for (const at of [null, { h: 100, c: 21.2 }, { h: 9999, c: null }]) assert.ok(!/NaN|undefined|Infinity/.test(plot(parts, { width: 900, at, step: 1 })));

const H = 3600, run = { step: 1, step_t0: 10 * H, target_c: 19.5, begins: [null, 10 * H, 34 * H, null], steps: steps(["hold", 18, 10], ["ramp", 21, 24], ["hold", 21, null]) };
const later = steps(["high", 22, null]), ramp = { kind: "ramp", c: 21, ends: 34 * H };
assert.deepEqual(changed(run, 22 * H, ramp, later), { cut: false, at: 1, steps: [...run.steps.slice(0, 2), ...later] });     // only what comes later
const cut = changed(run, 22 * H, { ...ramp, ends: 40 * H }, later);
assert.deepEqual([cut.cut, cut.at, cut.steps[1], cut.steps[2]], [true, 2, { kind: "ramp", c: 19.5, h: 12 }, { kind: "ramp", c: 21, h: 18 }]);
assert.deepEqual(changed(run, 22 * H, { ...ramp, ends: 22 * H }, later).steps.length, 3);                                     // it ends now
const t = times([{ h: null, pinned: true, until: 5 * H }, { h: 2, pinned: false }, { h: 9, pinned: true, until: 12 * H }, { h: null, pinned: false }], H);
assert.deepEqual(t.map((x) => [x.begins / H, x.ends && x.ends / H, x.h]), [[1, 5, 4], [5, 7, 2], [7, 12, 5], [12, null, null]]);
assert.ok(plot(curve(cut.steps), { width: 900, was: curve(run.steps) }).includes('class="g-was" d="M'));
assert.deepEqual([span(36), span(204), span(1.25)], ["36 h", "8.5 days", "1.3 h"]);

assert.deepEqual(spread([10, 100, 200], [14, 14, 14], 0, 300), [10, 100, 200]);        // room enough: each at its line
assert.deepEqual(spread([100, 102, 200], [14, 14, 14], 0, 300), [92.5, 109.5, 200]);   // two that touch, round their middle
assert.deepEqual(spread([1, 2, 299], [14, 14, 14], 0, 300), [7, 24, 293]);             // inside the edges
assert.deepEqual([spread([], [], 0, 9), spread([1, 2, 3], [14, 14, 14], 0, 40)], [[], null]);
for (let n = 0; n < 300; n++) {
  const count = 1 + (n % 20), xs = Array.from({ length: count }, (_, i) => 900 * Math.abs(Math.sin(n * 7.1 + i * i))).sort((a, b) => a - b), w = xs.map((_, i) => (i > 8 ? 20 : 14)), at = spread(xs, w, 0, 900);
  assert.ok(at[0] - w[0] / 2 >= -1e-6 && at[count - 1] + w[count - 1] / 2 <= 900 + 1e-6);
  assert.ok(at.every((x, i) => !i || x - w[i] / 2 >= at[i - 1] + w[i - 1] / 2 + 3 - 1e-6), `${n}`);
}

const chips = (svg) => [...svg.matchAll(/<rect x="([0-9.]+)" y="3" width="([0-9]+)"[^>]*[/]><text[^>]*>([0-9]+)</g)].map((m) => [Number(m[1]), Number(m[2]), Number(m[3])]);
const lines = (svg) => svg.split('class="g-step').length - 1;
const apart = (list) => list.every((c, i) => !i || c[0] >= list[i - 1][0] + list[i - 1][1] + 2.8);
const bock = curve(steps(["ramp", 23, 36], ["hold", 23, 13.4], ["hold", 23.1, 0.5], ["hold", 23, 1.2], ["hold", 23.1, 0.6], ["hold", 23, 188.4]), 20);
const began = new Date(2026, 11, 27, 17, 0).getTime() / 1000, drawn = plot(bock, { width: 1050, t0: began, step: 5, at: { h: 64, c: 22.9 } });
assert.deepEqual(chips(drawn).map((c) => c[2]), [1, 2, 3, 4, 5, 6]);                   // four begin within ten pixels
assert.ok(apart(chips(drawn)) && lines(drawn) === 6 && !/NaN|undefined/.test(drawn));
assert.ok(drawn.includes(">12:00<") && drawn.includes(">28/12<") && drawn.includes("local time; the line is now"));
assert.ok(!drawn.includes("pauses") && plot(bock, { width: 1050, t0: began, off: 3 }).includes("3 h of pauses left out"));
assert.ok(plot(bock, { width: 1050 }).includes(">days from its start<"));              // not begun: no clock
const long = plot(curve(steps(["hold", 18, 480], ["hold", 20, null])), { width: 1050, t0: began });
assert.ok(long.includes("days from its start") && long.includes(">27/12<"));           // too long for a clock: days, with their dates
const many = curve(steps(...Array.from({ length: 40 }, (_, i) => ["hold", 18 + (i % 3), 1])));
for (const width of [560, 1050]) {
  const all = plot(many, { width, step: 30 }), seen = chips(all);
  assert.ok(apart(seen) && lines(all) === 40 && seen.some((c) => c[2] === 31) && seen[seen.length - 1][0] + 20 <= width, `${width}`);
  assert.equal(seen.length === 40, width === 1050);                                    // too narrow: those that are over go without
  assert.equal(seen[seen.length - 1][2], 40);
}
assert.deepEqual(chips(plot(bock, { width: 1050, label: (i) => (i === 2 ? null : i + 1) })).map((c) => c[2]), [1, 2, 4, 5, 6]);
"""

SETTINGS = """
import assert from "node:assert/strict";
import { issues, saveState, summary } from "SETTINGS";
const s = (key, lo, hi, value, places, def = value) => ({ key, lo, hi, value, places, default: def });
const list = [s("band_lo_c", 0, 40, 1, 1), s("band_hi_c", 0, 40, 35, 1), s("slow_c_h", 0.1, 2, 0.5, 2), s("failures", 2, 5, 4, 0, 3)];
assert.deepEqual(issues(list, {}), {});
for (const v of [0.1, 0.29, 2]) assert.deepEqual(issues(list, { slow_c_h: v }), {});
assert.deepEqual(issues(list, { slow_c_h: 0.09 }), { slow_c_h: "at least 0.1" });
assert.deepEqual(issues(list, { slow_c_h: 2.01, failures: 2.5 }), { slow_c_h: "at most 2", failures: "a whole number" });
assert.deepEqual(issues(list, { slow_c_h: 0.333, failures: NaN }), { slow_c_h: "at most 2 decimals", failures: "a number" });
assert.deepEqual(issues(list, { band_lo_c: 35 }), { band_lo_c: "the lowest must be below the highest" });
assert.deepEqual(saveState({}, {}), { can: false, says: "nothing changed" });
assert.deepEqual(saveState({ a: 1, b: 2 }, { a: "x" }), { can: false, says: "2 changed; fix 1" });
assert.deepEqual(saveState({ a: 1 }, {}), { can: true, says: "1 changed" });
assert.equal(summary({ band_lo_c: 1, band_hi_c: 35, slow_c_h: 0.5, failures: 4 }, list), "1 not at the default");
assert.equal(summary({ band_lo_c: 1, band_hi_c: 35, slow_c_h: 0.5, failures: 3 }, list), "all at their defaults");
"""


@unittest.skipUnless(shutil.which("node"), "Node is not installed")
class Graph(unittest.TestCase):
    def in_node(self, name, word, checks):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        for file in PAGE.glob("*.js"):                   # all of them, because one takes from another
            shutil.copyfile(file, Path(folder.name) / file.name)
        (Path(folder.name) / "package.json").write_text('{"type": "module"}', encoding="utf-8")      # so that every Node knows what they are
        module = Path(folder.name) / f"{name}.js"
        code = checks.replace(word, module.as_uri())
        r = subprocess.run(["node", "--input-type=module", "-"], input=code, capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr[-1500:])

    def test_the_graph(self):
        self.in_node("graph", "GRAPH", CHECKS)

    def test_the_programme(self):
        self.in_node("programme", "PROGRAMME", PROGRAMME)

    def test_the_settings(self):
        self.in_node("settings", "SETTINGS", SETTINGS)


if __name__ == "__main__":
    unittest.main()
