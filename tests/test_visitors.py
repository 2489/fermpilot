"""What visitors may see: what goes out, what never does, when, and how it is sent (FC-242, FC54, FC69 to FC73)."""

import contextlib
import io
import json
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
import threading
import unittest
import urllib.error
from contextlib import closing
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

from fermctl import send, visitors
from fermctl.logbook import Logbook
from fermctl.logs import Logs, Refused
from fermctl.runs import Runs
from fermctl.store import MIGRATIONS, Store
from fermctl.web import now_state
from tests.pi import Pi

ROOT = Path(__file__).parent.parent
SHEET = ROOT / "docs" / "visitors.md"
MIN, HOUR, DAY = 60, 3600, 86400
SECRET = "SECRETWORD"                    # in every text that must not go out


class Copy(unittest.TestCase):
    def setUp(self):
        self.pi = pi = Pi(self)
        pi.run(MIN)
        pi.store.use("itc308")
        pi.run(6 * HOUR)
        self.log = self.logs().create({"name": "Bock", "t0": round(pi.start + 2 * MIN), "visitors": True})

    def logs(self):
        return Logs(self.pi.store, Logbook(self.pi.store, self.pi.clock).now)

    def copy(self, off=False):
        with closing(visitors.Reader(self.pi.folder)) as store:
            return visitors.copy_of(store, self.pi.clock, off)

    def programme(self, *steps, name="Plan"):
        runs = Runs(self.pi.store, Logbook(self.pi.store, self.pi.clock))
        p = runs.save({"name": name, "steps": [{"kind": k, "c": c, "h": h} for k, c, h in steps]})
        return runs.start({"programme": p["id"], "sure": True})

    def test_what_is_in_it(self):
        self.programme(("hold", 18, 2), ("ramp", 21, 24), ("hold", 21, None))
        self.pi.run(4 * HOUR)
        copy = self.copy()
        self.assertEqual(set(copy), {"v", "made", "log"})
        log = copy["log"]
        self.assertEqual(set(log), {"name", "start", "now", "curve", "programme"})
        self.assertEqual(set(log["now"]), {"t", "c", "set", "output", "since", "heats", "cools"})
        self.assertEqual(set(log["curve"]), {"t0", "t1", "step", "points", "sets", "runs", "aims", "gaps", "mean", "heated_s", "cooled_s"})
        self.assertEqual(set(log["programme"]), {"state", "t0", "start_c", "paused_t", "step", "from_c", "target_c", "begins", "steps"})
        self.assertEqual((log["name"], log["start"], log["programme"]["step"], log["programme"]["state"]), ("Bock", self.log["t0"], 1, "running"))
        self.assertEqual([set(s) for s in log["programme"]["steps"]], [{"kind", "c", "h"}] * 3)
        self.assertEqual({a["kind"] for a in log["curve"]["aims"]}, {"hold", "ramp"})
        self.assertAlmostEqual(copy["made"], self.pi.world.now(), delta=1)
        self.assertLess(copy["made"] - log["now"]["t"], 2 * MIN)

    def test_it_says_what_the_page_says(self):
        """The site shows the same strip and the same figures as the controller's own page (FC78, FC79)."""
        self.programme(("ramp", 21, 12), ("hold", 21, None))
        self.pi.run(9 * HOUR)
        log, page = self.copy()["log"], now_state(self.pi.store, self.pi.clock)
        last, run, now = page["last"], page["run"], log["now"]
        self.assertEqual((now["t"], now["c"], now["set"], now["output"], now["since"]), (last["t"], last["temp_c"], last["set_c"], last["output"], last["output_since"]))
        self.assertEqual((now["heats"], now["cools"]), (round(last["set_c"] - last["heat_diff"], 1), round(last["set_c"] + last["cool_diff"], 1)))
        self.assertEqual({k: log["programme"][k] for k in ("t0", "start_c", "paused_t", "step", "from_c", "begins")}, {k: run[k] for k in ("t0", "start_c", "paused_t", "step", "from_c", "begins")})
        c = log["curve"]
        view = self.logs().graph(self.log["device_id"], c["t0"], c["t1"], c["t0"], c["t1"], 900)["view"]
        self.assertEqual((c["mean"], c["heated_s"], c["cooled_s"]), (view["mean"], view["heated_s"], view["cooled_s"]))
        temps = [p[1] for p in c["points"] if p]
        self.assertEqual((min(temps), max(temps)), (view["low"], view["high"]))

    def test_every_reading_while_there_are_few(self):
        c = self.copy()["log"]["curve"]
        n = self.pi.store.one("SELECT count(*) FROM sample WHERE device_id = ? AND link = 'ok' AND t BETWEEN ? AND ?", self.log["device_id"], c["t0"], c["t1"])[0]
        self.assertGreater(n, 300)
        self.assertEqual(len([p for p in c["points"] if p]), n)
        self.assertLessEqual(c["step"], MIN)

    def test_thinned_it_keeps_every_peak_and_every_gap(self):
        points = [[i * 60, 20 + (i % 13) / 10] for i in range(500)] + [None] + [[60000 + i * 60, 18.0] for i in range(500)]
        points[250][1], points[300][1] = 31.5, 2.5
        thin = visitors._thin(points, 0, 1800)
        self.assertLess(len(thin), 60)
        self.assertEqual(thin.count(None), 1)
        self.assertTrue(all(p in points for p in thin))
        self.assertLessEqual({31.5, 2.5}, {p[1] for p in thin if p})
        times = [p[0] for p in thin if p]
        self.assertEqual(times, sorted(times))

    def test_no_text_of_the_author_but_the_name(self):
        """A word is put into every text there is in the database, the name of the log apart."""
        self.programme(("hold", 18, None), name=f"My {SECRET}")
        self.pi.run(HOUR)
        logs = self.logs()
        logs.change(self.log["id"], {"notes": SECRET, "brew": SECRET.lower(), "fermenters": ["SECRET1"]})
        logs.add_mark(self.log["id"], {"t": self.log["t0"] + 60, "text": SECRET})
        logs.create({"name": f"Other {SECRET}"})
        db = self.pi.store.db
        db.execute("UPDATE run SET why = ?, detail = ?", ("you", json.dumps({"x": SECRET})))
        db.execute("UPDATE command SET why = ?", (SECRET,))
        db.execute("UPDATE device SET name = name || ?", (SECRET,))
        db.execute("UPDATE event SET detail = ?", (json.dumps({"x": SECRET}),))
        db.execute("UPDATE sample SET extra = ?", (json.dumps({"x": SECRET}),))
        text = json.dumps(self.copy())
        self.assertIn('"Bock"', text)
        self.assertNotIn("secret", text.lower())

    def test_only_a_log_that_was_chosen_and_runs(self):
        logs = self.logs()
        for body, shown in (({"visitors": False}, False), ({"visitors": True}, True), ({"t1": self.log["t0"] + HOUR}, False), ({"t1": None}, True)):
            logs.change(self.log["id"], body)
            self.assertEqual(self.copy()["log"] is not None, shown, body)
        self.assertIsNone(self.copy(off=True)["log"])
        logs.delete(self.log["id"], {"sure": True})
        self.assertIsNone(self.copy()["log"])

    def test_a_new_log_is_not_chosen(self):
        self.assertFalse(self.logs().create({"name": "Another"})["visitors"])
        for wrong in (1, "yes", None):
            with self.assertRaises(Refused):
                self.logs().change(self.log["id"], {"visitors": wrong})

    def test_never_the_simulator(self):
        self.pi.store.db.execute("UPDATE log SET device_id = (SELECT id FROM device WHERE kind = 'sim308')")
        self.assertIsNone(self.copy()["log"])

    def test_of_several_the_one_that_began_last(self):
        self.logs().create({"name": "Newer", "t0": self.log["t0"] + HOUR, "visitors": True})
        self.assertEqual(self.copy()["log"]["name"], "Newer")

    def test_a_start_before_the_first_reading(self):
        """The pitch, two days before the logger came: the day counts from it, the curve from the first reading, and that is no gap."""
        self.logs().change(self.log["id"], {"t0": round(self.pi.start - 2 * DAY)})
        log = self.copy()["log"]
        self.assertEqual(log["start"], round(self.pi.start - 2 * DAY))
        self.assertGreater(log["curve"]["t0"], self.pi.start)
        self.assertEqual(log["curve"]["gaps"], [])

    def test_a_log_without_a_reading_yet(self):
        self.pi.store.db.execute("DELETE FROM sample")
        log = self.copy()["log"]
        self.assertEqual((log["name"], log["now"], log["curve"]), ("Bock", None, None))

    def test_the_link_down(self):
        self.pi.unit.faults.down = [(self.pi.world.now(), self.pi.world.now() + DAY)]
        self.pi.run(2 * HOUR)
        copy = self.copy()
        self.assertGreater(copy["made"] - copy["log"]["now"]["t"], 1.9 * HOUR)
        self.assertEqual(len(copy["log"]["curve"]["gaps"]), 1)
        self.assertEqual(len(copy["log"]["curve"]["gaps"][0]), 2)

    def test_a_programme_paused_ended_stopped(self):
        run = self.programme(("hold", 18, 1), ("hold", 19, 1))["run"]
        runs = Runs(self.pi.store, Logbook(self.pi.store, self.pi.clock))
        self.pi.run(5 * MIN)
        runs = Runs(self.pi.store, Logbook(self.pi.store, self.pi.clock))
        runs.pause(run["id"])
        self.assertEqual(self.copy()["log"]["programme"]["state"], "paused")
        runs.resume(run["id"], {"from": "place", "sure": True})
        self.pi.run(3 * HOUR)
        self.assertEqual(self.copy()["log"]["programme"]["state"], "done")
        run = self.programme(("hold", 18, None))["run"]
        self.pi.run(5 * MIN)
        Runs(self.pi.store, Logbook(self.pi.store, self.pi.clock)).stop(run["id"])
        self.assertIsNone(self.copy()["log"]["programme"])

    def test_without_the_time_there_is_none(self):
        self.pi.off(HOUR, error=-9 * DAY, synced=False)
        self.pi.run(10 * MIN)
        with self.assertRaises(visitors.NotNow):
            self.copy()

    def test_it_reads_only(self):
        with closing(visitors.Reader(self.pi.folder)) as store, self.assertRaises(sqlite3.OperationalError):
            store.db.execute("UPDATE log SET name = 'x'")
        with tempfile.TemporaryDirectory() as empty:
            with self.assertRaises(visitors.NotNow):
                visitors.Reader(Path(empty))
            self.assertEqual(os.listdir(empty), [])

    def test_an_older_database_is_left_to_the_logger(self):
        self.pi.store.db.execute(f"PRAGMA user_version={len(MIGRATIONS) - 1}")
        with self.assertRaises(visitors.NotNow):
            self.copy()

    @unittest.skipUnless(SHEET.exists(), "the sheets are not copied to the Pi")
    def test_the_way_back_in_the_sheet(self):
        sheet = SHEET.read_text(encoding="utf-8")
        script = re.search(r"executescript\('(.*?)'\)", sheet)[1]
        self.pi.store.db.executescript(script)
        self.assertEqual(self.pi.store.one("PRAGMA user_version")[0], 5)
        self.pi.store.close()
        with closing(Store(self.pi.folder)) as again:
            self.assertEqual((again.one("PRAGMA user_version")[0], again.one("SELECT visitors FROM log")[0]), (len(MIGRATIONS), 0))

    # kept for the records ----------------------------------------------------------------------

    def kept(self, log=None):
        name, data, covers = visitors.kept(self.pi.store, self.pi.clock, log or self.log["id"])
        self.assertEqual(covers, [])
        self.assertLess(len(data), send.LARGEST)
        return name, json.loads(data)

    def runs(self):
        return Runs(self.pi.store, Logbook(self.pi.store, self.pi.clock))

    def test_a_beer_that_is_racked_is_kept(self):
        run = self.programme(("hold", 18, 2), ("ramp", 21, 24), ("hold", 21, None), name=SECRET)["run"]
        self.pi.run(8 * HOUR)
        self.runs().stop(run["id"])
        self.programme(("hold", 19, 1), ("hold", 20, 1), name=SECRET)
        self.pi.run(5 * HOUR)
        self.logs().change(self.log["id"], {"notes": SECRET, "brew": "dark-bock", "fermenters": ["SECRET1"], "t1": round(self.pi.world.now())})
        self.logs().add_mark(self.log["id"], {"t": self.log["t0"] + 60, "text": SECRET})
        self.pi.run(3 * HOUR)                                  # the fridge goes on without the beer
        self.assertIsNone(self.copy()["log"])
        name, copy = self.kept()
        log, c = copy["log"], copy["log"]["curve"]
        self.assertRegex(name, r"^dark-bock-\d{4}-\d\d-\d\d-site\.json$")
        self.assertEqual((set(copy), set(log)), ({"v", "made", "log"}, {"name", "start", "now", "curve", "programme", "ran"}))
        self.assertNotIn("secret", json.dumps(copy).lower())
        self.assertLessEqual(c["t1"], self.logs().one(self.log["id"])["t1"])
        self.assertEqual([r["state"] for r in log["ran"]], ["stopped", "done"])
        self.assertEqual([set(r) for r in log["ran"]], [{"t0", "t1", "state", "start_c", "steps"}] * 2)
        first, second = log["ran"]
        self.assertEqual([s["kind"] for s in first["steps"]], ["hold", "ramp"])
        self.assertAlmostEqual(sum(s["h"] for s in first["steps"]), 8, delta=0.1)
        self.assertAlmostEqual(first["steps"][1]["c"], 18 + 3 * 6 / 24, delta=0.1)       # a ramp only as far as it came
        self.assertEqual(second["steps"], [{"kind": "hold", "c": 19, "h": 1}, {"kind": "hold", "c": 20, "h": 1}])
        self.assertLessEqual(first["t1"], second["t0"])

    def test_kept_with_the_programme_still_at_work(self):
        self.programme(("hold", 18, 2), ("hold", 19, 2), ("hold", 20, None))
        self.pi.run(3 * HOUR)
        end = round(self.pi.world.now())
        self.pi.run(5 * HOUR)
        self.logs().change(self.log["id"], {"t1": end})         # the log was closed at the racking, the programme only later
        run, = self.kept()[1]["log"]["ran"]
        self.assertEqual((run["state"], run["t1"] <= end, [s["c"] for s in run["steps"]]), ("running", True, [18, 19]))
        self.assertAlmostEqual(sum(s["h"] for s in run["steps"]), 3, delta=0.1)

    def test_what_is_not_kept(self):
        with self.assertRaises(Refused):
            self.kept(999)
        self.pi.store.db.execute("UPDATE log SET device_id = (SELECT id FROM device WHERE kind = 'sim308')")
        with self.assertRaises(Refused):
            self.kept()

    # when ------------------------------------------------------------------------------------

    def test_when_it_is_due(self):
        with tempfile.TemporaryDirectory() as name:
            path = Path(name) / "copy.json"

            def look():
                copy = self.copy()
                if visitors.due(copy, path):
                    visitors.write(copy, path)
                    return True
                return False

            self.assertTrue(look())
            self.assertFalse(look())
            times, begun = 0, self.pi.world.now()
            while self.pi.world.now() - begun < 62 * MIN:
                self.pi.run(MIN)
                times += look()
            self.assertEqual(times, 4)
            self.logs().change(self.log["id"], {"name": "Dark bock"})
            self.assertTrue(look())
            self.programme(("hold", 18, None))
            self.pi.run(MIN)
            self.assertTrue(look())
            self.logs().change(self.log["id"], {"notes": "mine"})
            self.assertFalse(look())
            self.logs().change(self.log["id"], {"visitors": False})
            self.assertTrue(look())
            self.pi.run(HOUR)
            self.assertFalse(look())                   # that there is nothing is said once
            path.write_text("{", encoding="utf-8")
            self.assertTrue(look())

    def test_months_of_readings_stay_small(self):
        """The worst that the ITC can do: the output changes at every reading, the set point too, for 200 days."""
        db, dev, boot, t = self.pi.store.db, self.log["device_id"], self.pi.store.one("SELECT max(id) FROM boot")[0], self.log["t0"]
        db.execute("DELETE FROM sample")
        db.execute("UPDATE log SET t0 = ?", (t - 200 * DAY,))
        db.execute("BEGIN")
        db.executemany("INSERT INTO sample (device_id, boot_id, mono, t, every_s, link, tries, temp_c, set_c, output) VALUES (?, ?, 0, ?, 600, 'ok', 1, ?, ?, ?)",
                       ((dev, boot, t - 200 * DAY + i * 600, 18 + i % 7 / 10, 18 + i % 9 / 10, ("heating", "cooling", "off")[i % 3]) for i in range(200 * 144)))
        db.execute("COMMIT")
        copy = self.copy()
        self.assertLess(len(json.dumps(copy, separators=(",", ":"))), send.LARGEST * 0.65)
        self.assertGreater(copy["log"]["curve"]["step"], HOUR)

    # in words --------------------------------------------------------------------------------

    def test_the_program(self):
        with tempfile.TemporaryDirectory() as name:
            out = Path(name)
            sent, off = out / "sent", out / "off"
            with mock.patch.multiple(visitors, OUT=out, SENT=sent, SWITCHED_OFF=off, home=lambda: self.pi.folder):
                def run(*args):
                    with contextlib.redirect_stdout(io.StringIO()) as said:
                        return visitors.main(list(args), self.pi.clock), said.getvalue()

                self.assertEqual(run("check")[0], 1)
                self.assertEqual(run(), (0, ""))
                self.assertIn("NOT YET", run("state")[1])
                self.assertEqual(run("check")[0], 0)               # on its way
                self.pi.run(10 * MIN)
                self.assertIn("did not go out", run("check")[1])
                sent.touch()
                made = (out / "copy.json").stat().st_mtime_ns
                os.utime(sent, ns=(made, made))
                self.assertEqual(run("check"), (0, run("check")[1]))
                self.assertIn("Sent      yes", run("state")[1])
                self.pi.run(HOUR)
                self.assertEqual(run("check")[0], 1)               # nobody has made a new one
                off.touch()
                self.assertEqual(run("check")[0], 1)               # still says that there is something
                run()
                self.assertIsNone(json.loads((out / "copy.json").read_text())["log"])
                self.assertIn("switched off", run("state")[1])


class Site(BaseHTTPRequestHandler):
    def do_PUT(self):
        self.server.got.append((self.path, dict(self.headers), self.rfile.read(int(self.headers["Content-Length"]))))
        self.send_response(self.server.status)
        for k, v in self.server.more.items():
            self.send_header(k, v)
        self.send_header("Content-Length", "0")
        self.end_headers()

    do_GET = do_PUT

    def log_message(self, *_):
        pass


class Send(unittest.TestCase):
    def setUp(self):
        self.site = HTTPServer(("127.0.0.1", 0), Site)
        self.site.got, self.site.status, self.site.more = [], 204, {}
        threading.Thread(target=self.site.serve_forever, kwargs={"poll_interval": 0.02}).start()
        self.addCleanup(self.site.server_close)
        self.addCleanup(self.site.shutdown)
        self.address = f"http://127.0.0.1:{self.site.server_address[1]}/live/fermenting"

    def test_it_goes_out_with_the_key_and_a_name(self):
        send.send(self.address, "ab" * 32, b"{}")
        path, headers, data = self.site.got[0]
        self.assertEqual((path, headers["Authorization"], data), ("/live/fermenting", "Bearer " + "ab" * 32, b"{}"))
        self.assertNotIn("urllib", headers["User-Agent"])

    def test_the_key_follows_no_redirect(self):
        for code in (301, 302, 307, 308):
            self.site.status, self.site.more = code, {"Location": self.address + "/elsewhere"}
            with self.assertRaises(urllib.error.HTTPError) as e:
                send.send(self.address, "ab" * 32, b"{}")
            e.exception.close()
        self.assertEqual({g[0] for g in self.site.got}, {"/live/fermenting"})

    def test_a_page_that_says_200_is_not_the_worker(self):
        self.site.status = 200
        with self.assertRaises(ValueError):
            send.send(self.address, "ab" * 32, b"{}")

    def test_the_program(self):
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            copy, sent, key = folder / "copy.json", folder / "sent", folder / "visitors.key"
            copy.write_text('{"v":1}')
            key.write_text(f"https://example.org/live/fermenting\n{'ab' * 32}\n")
            with mock.patch.multiple(send, COPY=copy, SENT=sent), mock.patch.dict(os.environ, CREDENTIALS_DIRECTORY=name):
                def run(answer):
                    with mock.patch.object(send, "send", side_effect=answer) as out, contextlib.redirect_stdout(io.StringIO()) as said:
                        return send.main(), said.getvalue(), out.call_args

                for err, word in ((urllib.error.HTTPError("", 401, "no", {}, None), "key is not"), (urllib.error.HTTPError("", 301, "no", {}, None), "with www"), (urllib.error.URLError("no way"), "no way"), (TimeoutError("slow"), "slow")):
                    code, said, _ = run(err)
                    self.assertEqual((code, sent.exists()), (1, False))
                    self.assertIn(word, said)
                    self.assertNotIn("ab" * 32, said)
                code, said, call = run(None)
                self.assertEqual((code, said, call[0]), (0, "", ("https://example.org/live/fermenting", "ab" * 32, b'{"v":1}')))
                self.assertEqual(sent.stat().st_mtime_ns, copy.stat().st_mtime_ns)
                for wrong in ("http://example.org/live\n" + "ab" * 32, "https://example.org/live\nshort", ""):
                    key.write_text(wrong)
                    self.assertEqual(run(None)[0], 1)

    def test_it_loads_nothing_of_the_logger(self):
        text = (ROOT / "fermctl" / "send.py").read_text(encoding="utf-8")
        self.assertIsNone(re.search(r"^\s*from \.|import fermctl|from fermctl", text, re.M))


WORKER = """
import worker from "./worker.mjs";
const kv = new Map(), puts = [], K = "ab".repeat(32);
const env = { VISITORS_KEY: K, VISITORS: { get: async (k) => kv.get(k) ?? null, put: async (k, v, o) => { kv.set(k, v); puts.push(o); } } };
const U = "https://www.example.org/live/fermenting", out = {};
const ask = async (name, method, { url = U, key = K, body, e = env } = {}) => {
  const r = await worker.fetch(new Request(url, { method, body, headers: key === null ? {} : { Authorization: `Bearer ${key}` } }), e);
  out[name] = [r.status, await r.text(), r.headers.get("Cache-Control")];
};
const copy = JSON.stringify({ v: 1, made: 5, log: { name: "Bock" } });
await ask("empty", "GET", { key: null });
await ask("no key", "PUT", { key: null, body: copy });
await ask("wrong key", "PUT", { key: K.replace("a", "c"), body: copy });
await ask("nothing yet", "GET", { key: null });
await ask("taken", "PUT", { body: copy });
await ask("handed out", "GET", { key: null });
await ask("with a query", "GET", { key: null, url: U + "?x=1" });
await ask("head", "HEAD", { key: null });
await ask("not json", "PUT", { body: "{" });
await ask("another version", "PUT", { body: '{"v":2,"made":1,"log":null}' });
await ask("no log", "PUT", { body: '{"v":1,"made":1}' });
await ask("too large", "PUT", { body: JSON.stringify({ v: 1, made: 1, log: "x".repeat(300000) }) });
await ask("post", "POST", { body: copy });
await ask("delete", "DELETE");
await ask("elsewhere", "GET", { url: "https://www.example.org/live/other" });
await ask("still", "GET", { key: null });
await ask("no secret set", "PUT", { key: "undefined", body: copy, e: { VISITORS: env.VISITORS } });
await ask("no store", "GET", { e: {} });
out.puts = puts;
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(shutil.which("node"), "Node is not on this computer")
class Worker(unittest.TestCase):
    def test_it(self):
        with tempfile.TemporaryDirectory() as name:
            shutil.copy(ROOT / "cloudflare" / "worker.js", Path(name) / "worker.mjs")
            (Path(name) / "try.mjs").write_text(WORKER, encoding="utf-8")
            p = subprocess.run(["node", "try.mjs"], cwd=name, capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr)
        got = json.loads(p.stdout)
        self.assertEqual(got.pop("puts"), [{"expirationTtl": 7 * DAY}])
        self.assertEqual({k: v[0] for k, v in got.items()}, {
            "empty": 200, "no key": 401, "wrong key": 401, "nothing yet": 200, "taken": 204, "handed out": 200, "with a query": 200, "head": 200, "not json": 400,
            "another version": 400, "no log": 400, "too large": 413, "post": 405, "delete": 405, "elsewhere": 404, "still": 200, "no secret set": 503, "no store": 503})
        for name in ("empty", "nothing yet"):
            self.assertIsNone(json.loads(got[name][1])["log"])
        for name in ("handed out", "with a query", "still"):
            self.assertEqual((json.loads(got[name][1])["log"], got[name][2]), ({"name": "Bock"}, "public, max-age=60"))


class Units(unittest.TestCase):
    """The walls between the two programs are in the unit files: nobody takes one down unseen."""

    def unit(self, name):
        return (ROOT / "pi" / name).read_text(encoding="utf-8").splitlines()

    def test_who_reads_has_no_network(self):
        lines = self.unit("fermctl-visitors.service")
        for want in ("User=fermctl", "PrivateNetwork=yes", "ReadOnlyPaths=/var/lib/fermctl", "InaccessiblePaths=-/var/lib/fermctl/itc.json", "ProtectSystem=strict"):
            self.assertIn(want, lines)
        self.assertFalse([line for line in lines if "visitors.key" in line])

    def test_who_sends_cannot_read(self):
        lines = self.unit("fermctl-visitors-send.service")
        for want in ("User=fermctl-send", "InaccessiblePaths=/var/lib/fermctl -/etc/fermctl/tls", "LoadCredential=visitors.key:/etc/fermctl/visitors.key", "ProtectSystem=strict"):
            self.assertIn(want, lines)
        self.assertFalse([line for line in lines if line.startswith("User=fermctl") and line != "User=fermctl-send"])


if __name__ == "__main__":
    unittest.main()
