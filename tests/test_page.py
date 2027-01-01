"""The page's API: logs, notes, the graph, downloads, deletion, and who may ask (P4a)."""

import calendar
import csv
import hashlib
import http.client
import importlib.util
import io
import json
import re
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from contextlib import closing
from pathlib import Path
from unittest import mock

from fermctl import __version__
from fermctl import store as store_module
from fermctl.demo import make
from fermctl.logs import CANONICAL, FULL, Logs, Refused
from fermctl.store import KEEP_DAYS, NAME, Store
from fermctl.web import PAGE, Page
from tests.pi import Pi

ROOT = Path(__file__).parent.parent
BREWCALC = ROOT.parent / "wild-brewer" / "tools" / "brewcalc" / "readings.py"
MIN, HOUR, DAY = 60, 3600, 86400


class Web(unittest.TestCase):
    """A Pi in simulated time, and its page on a port of this computer."""

    def setUp(self):
        self.pi = Pi(self)
        self.page = Page(self.pi.folder, self.pi.clock, 0)
        self.host = f"127.0.0.1:{self.page.server_address[1]}"
        thread = threading.Thread(target=self.page.serve_forever, kwargs={"poll_interval": 0.02})
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.page.server_close)
        self.addCleanup(self.page.shutdown)

    def ask(self, method, path, body=None, **headers):
        """Returns status, headers, data. Headers as this page's own browser sends them, unless told otherwise; None: not sent."""
        send = {"Host": self.host}
        if method != "GET":
            send |= {"Origin": f"http://{self.host}", "Sec-Fetch-Site": "same-origin", "Content-Type": "application/json"}
        send |= {k.replace("_", "-"): v for k, v in headers.items()}
        data = b"" if body is None else body if isinstance(body, bytes) else json.dumps(body).encode()
        with closing(http.client.HTTPConnection(self.host, timeout=20)) as c:
            c.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
            for k, v in send.items():
                if v is not None:
                    c.putheader(k, v)
            if method != "GET":
                c.putheader("Content-Length", str(len(data)))
            c.endheaders(data if method != "GET" else None)
            r = c.getresponse()
            return r.status, r.headers, r.read()

    def get(self, path):
        status, _, data = self.ask("GET", f"/api/{path}")
        self.assertEqual(status, 200, data)
        return json.loads(data)

    def post(self, path, body=None, status=200):
        got, _, data = self.ask("POST", f"/api/{path}", {} if body is None else body)
        self.assertEqual(got, status, data)
        return json.loads(data)

    def log(self, **more):
        return self.post("logs", {"name": "Goat", "brew": "goat", "fermenters": ["B", "A"], "t0": int(self.pi.start)} | more)

    def dump(self):
        with closing(sqlite3.connect(self.pi.folder / NAME)) as db:
            return "\n".join(db.iterdump())


class LogsAndNotes(Web):
    def test_a_log_is_made_after_the_fact_corrected_closed_and_run_on(self):
        self.pi.run(5 * HOUR)
        start = int(self.pi.start)
        log = self.log(t0=start + 2 * HOUR)
        self.assertEqual((log["readings"], log["t1"], log["gaps"], log["downloaded"], log["fermenters"]), (181, None, 0, None, ["B", "A"]))
        log = self.post(f"logs/{log['id']}", {"t0": start + HOUR})
        self.assertEqual(log["readings"], 241)
        log = self.post(f"logs/{log['id']}", {"t1": start + 2 * HOUR, "notes": "  two lines\nof it ", "brew": ""})
        self.assertEqual((log["readings"], log["notes"], log["brew"], log["name"]), (61, "two lines\nof it", "", "Goat"))
        self.assertEqual(self.post(f"logs/{log['id']}", {"t1": None})["readings"], 241)
        self.pi.run(HOUR)
        self.assertGreater(self.get("logs")["logs"][0]["readings"], 298)          # an open log goes on by itself

    def test_the_page_is_told_which_version_runs(self):
        self.pi.run(HOUR)
        self.assertEqual(self.get("now")["version"], __version__)

    def test_a_start_is_now_unless_said(self):
        self.pi.run(HOUR)
        self.assertEqual(self.post("logs", {"name": "Now"})["t0"], round(self.pi.world.now()))

    def test_what_makes_no_sense_is_refused_and_changes_nothing(self):
        self.pi.run(HOUR)
        log, now = self.log(), int(self.pi.world.now())
        before = self.dump()
        for body in ({"name": " "}, {"name": "x" * 81}, {"name": 3}, {"brew": "Bretted Bock"}, {"brew": "a--b"}, {"fermenters": ["A,B"]}, {"fermenters": "A"},
                     {"fermenters": ["A B"]}, {"t0": now + HOUR}, {"t1": now + HOUR}, {"t1": log["t0"]}, {"t0": "2026-01-01"}, {"t0": None}, {"t0": True},
                     {"t0": 1.5}, {"t0": -5}, {"notes": "x" * 4001}, {"device_id": 2}, {"id": 9}, {"t1 = 0, name": "x"}):
            with self.subTest(body):
                self.assertIn("error", self.post(f"logs/{log['id']}", body, 400))
        self.post("logs", {"brew": "goat"}, 400)
        self.post("logs/99", {"name": "x"}, 404)
        self.assertEqual(self.dump(), before)

    def test_notes_on_the_graph(self):
        self.pi.run(HOUR)
        log, t = self.log(), int(self.pi.start)
        self.post(f"logs/{log['id']}/marks", {"t": t + 1800, "text": " dry hop, 60 g "})
        marks = self.post(f"logs/{log['id']}/marks", {"t": t + 600, "text": "<b>pitched</b>"})["marks"]
        self.assertEqual([(m["t"] - t, m["text"]) for m in marks], [(600, "<b>pitched</b>"), (1800, "dry hop, 60 g")])
        marks = self.post(f"marks/{marks[0]['id']}", {"t": t + 2400})["marks"]
        self.assertEqual([m["text"] for m in marks], ["dry hop, 60 g", "<b>pitched</b>"])
        marks = self.post(f"marks/{marks[0]['id']}/delete")["marks"]
        self.assertEqual([m["text"] for m in marks], ["<b>pitched</b>"])
        for body in ({"t": t}, {"text": "x"}, {"t": t, "text": ""}, {"t": t, "text": "x" * 501}, {"t": t, "text": "x", "log_id": 2}):
            self.post(f"logs/{log['id']}/marks", body, 400)
        self.post("marks/99/delete", None, 404)

    def test_no_log_is_made_while_the_clock_is_not_set(self):
        self.pi.clock.is_synced = False
        self.pi.run(HOUR)
        self.post("logs", {"name": "x"}, 409)
        now = self.get("now")
        self.assertEqual((now["now"], now["last"]["t"], now["logger"]), (None, None, "ok"))
        self.assertIsNotNone(now["last"]["temp_c"])


class Now(Web):
    def test_it_says_which_output_is_on_and_since_when(self):
        self.pi.unit.plant.beer_c = self.pi.unit.plant.probe_c = 16.0
        self.pi.run(10 * MIN)
        now = self.get("now")
        self.assertEqual(now["last"]["output"], "heating")
        self.assertAlmostEqual(now["last"]["output_since"], self.pi.start, delta=2 * MIN)
        self.pi.unit.hand_set(sp=5.0)
        self.pi.run(20 * MIN)
        now = self.get("now")
        self.assertEqual(now["last"]["output"], "cooling")
        self.assertAlmostEqual(now["last"]["output_since"], self.pi.start + 10 * MIN, delta=4 * MIN)     # the compressor's delay

    def test_a_logger_that_has_stopped_and_an_itc_that_is_silent(self):
        self.pi.run(HOUR)
        self.assertEqual(self.get("now")["logger"], "ok")
        self.pi.world.sleep(10 * MIN)
        self.assertEqual(self.get("now")["logger"], "stopped")
        self.pi.unit.faults.down = [(0, 1 << 40)]
        self.pi.run(5 * MIN)
        now = self.get("now")
        self.assertEqual(now["logger"], "down")
        self.assertLess(now["last"]["t"], self.pi.world.now() - 10 * MIN)        # the last answer, with its own time
        self.assertTrue(any(not c["good"] for c in self.get("logger")["checks"]))

    def test_before_the_logger_has_run(self):
        self.assertEqual(self.ask("GET", "/api/now")[0], 503)
        self.assertFalse((self.pi.folder / NAME).exists())
        self.assertEqual(self.ask("GET", "/")[0], 200)


class Graph(Web):
    def graph(self, t0, t1, width=300, view=None):
        a, z = view or (t0, t1)
        return self.get(f"graph?device=1&from={int(t0)}&to={int(t1)}&view_from={int(a)}&view_to={int(z)}&width={width}")

    def test_a_gap_stays_a_gap_and_no_peak_is_lost(self):
        lost = self.pi.start + 10 * HOUR + 30
        self.pi.unit.faults.down = [(lost, lost + 2 * HOUR)]
        self.pi.run(3 * DAY)
        with self.pi.store.tx():
            self.pi.store.db.execute("UPDATE sample SET temp_c = 30.5 WHERE id = 2000")
        g = self.graph(self.pi.start, self.pi.world.now(), 100)
        self.assertLess(len(g["points"]), 210)
        self.assertEqual(g["points"].count(None), 1)
        self.assertEqual(max(p[1] for p in g["points"] if p), 30.5)
        [gap] = g["gaps"]
        self.assertEqual(gap["why"], ["the ITC did not answer"])
        for p in filter(None, g["points"]):
            self.assertFalse(gap["t0"] < p[0] < gap["t1"])
        for a, z, _ in g["sets"] + g["runs"]:
            self.assertFalse(a < gap["t0"] + 61 and z > gap["t1"], "drawn across the gap")

    def test_figures_are_of_the_part_in_view(self):
        self.pi.run(DAY)
        a, z = self.pi.start + 6 * HOUR, self.pi.start + 8 * HOUR
        v = self.graph(self.pi.start, self.pi.world.now(), view=(a, z))["view"]
        rows = self.pi.all("SELECT * FROM sample WHERE t BETWEEN ? AND ?", a, z)
        self.assertEqual((v["readings"], v["low"], v["high"]), (len(rows), min(r["temp_c"] for r in rows), max(r["temp_c"] for r in rows)))
        self.assertEqual(v["cooled_s"], 60 * sum(r["output"] == "cooling" for r in rows))

    def test_an_output_not_known_is_not_called_off(self):
        self.pi.run(HOUR)
        self.pi.store.db.execute("UPDATE sample SET output = NULL")
        self.assertFalse(self.graph(self.pi.start, self.pi.world.now())["output_known"])
        self.assertIsNone(self.get("now")["last"]["output"])

    def test_times_that_make_no_sense(self):
        self.pi.run(MIN)
        for q in ("", "device=1&from=5&to=4&view_from=5&view_to=4", "device=1&from=x&to=4&view_from=5&view_to=4", "device=1&from=0&to=9&view_from=0&view_to=9"):
            self.assertEqual(self.ask("GET", f"/api/graph?{q}")[0], 400)


class Deletion(Web):
    def test_only_after_the_question(self):
        self.pi.run(HOUR)
        log = self.log()
        for body in ({}, {"sure": False}, {"sure": 1}, {"sure": True, "id": 2}):
            self.post(f"logs/{log['id']}/delete", body, 409)
        self.assertEqual(self.ask("GET", f"/api/logs/{log['id']}/delete")[0], 200)
        self.assertEqual(len(self.get("logs")["logs"]), 1)

    def test_the_log_goes_with_its_notes_and_the_readings_stay(self):
        self.pi.run(HOUR)
        log, other = self.log(), self.log(name="Other")
        self.post(f"logs/{log['id']}/marks", {"t": log["t0"], "text": "pitched"})
        self.post(f"logs/{other['id']}/marks", {"t": log["t0"], "text": "stays"})
        n = self.pi.all("SELECT count(*) FROM sample")[0][0]
        self.post(f"logs/{log['id']}/delete", {"sure": True})
        self.assertEqual([x["name"] for x in self.get("logs")["logs"]], ["Other"])
        self.assertEqual([r["text"] for r in self.pi.all("SELECT text FROM annotation")], ["stays"])
        self.assertEqual(self.pi.all("SELECT count(*) FROM sample")[0][0], n)
        self.assertEqual(self.log(name="Again")["readings"], log["readings"])
        self.post(f"logs/{log['id']}/delete", {"sure": True}, 404)

    def test_it_says_whether_it_was_ever_downloaded(self):
        self.pi.run(HOUR)
        log = self.log()
        self.post(f"logs/{log['id']}/marks", {"t": log["t0"], "text": "pitched"})
        asked = lambda: self.get(f"logs/{log['id']}/delete")["downloaded"]

        def download(path):
            status, headers, _ = self.ask("GET", f"/api/{path}")
            self.assertEqual(status, 200)
            covers = json.loads(headers["X-Covers"])
            return covers if isinstance(covers, list) else [covers]

        self.assertIsNone(asked())
        covers = download(f"logs/{log['id']}/brewcalc.csv?every=15")
        self.assertIsNone(asked(), "asked for, but nobody has said that it arrived")
        self.post("downloaded", {"items": covers})
        self.assertEqual({k: asked()[k] for k in ("kind", "every_min", "whole", "with_notes")}, {"kind": "brewcalc", "every_min": 15, "whole": False, "with_notes": False})
        self.post("downloaded", {"items": download(f"logs/{log['id']}/brewcalc.csv")})
        self.assertEqual((asked()["whole"], asked()["with_notes"]), (True, False))
        self.pi.run(HOUR)
        self.assertFalse(asked()["whole"], "readings have come since")
        self.post("downloaded", {"items": download("everything.zip")})
        self.assertEqual((asked()["kind"], asked()["whole"], asked()["with_notes"]), ("everything", True, True))
        for bad in ([{"log": log["id"]}], "x", [covers[0] | {"kind": "x"}], [covers[0] | {"every_min": 7}]):
            self.post("downloaded", {"items": bad}, 400)

    def test_the_file_for_the_web_site(self):
        """It is a download like the others, but no copy of the readings, so it does not count as one (FC80)."""
        self.pi.run(HOUR)
        log = self.log()
        self.assertEqual(self.ask("GET", f"/api/logs/{log['id']}/site.json")[0], 409)      # of the simulator
        self.pi.store.db.execute("UPDATE device SET kind = 'itc308' WHERE id = ?", (log["device_id"],))
        status, headers, data = self.ask("GET", f"/api/logs/{log['id']}/site.json")
        self.assertEqual((status, headers["Content-Type"], headers["X-Covers"]), (200, "application/json", "[]"))
        self.assertIn("-site.json", headers["Content-Disposition"])
        self.assertEqual(json.loads(data)["log"]["name"], log["name"])

    def test_old_readings_that_only_this_log_keeps(self):
        self.pi.run(2 * DAY)
        start = int(self.pi.start)
        log, over = self.log(t1=start + DAY), self.log(name="Over", t0=start + 12 * HOUR, t1=start + DAY)
        self.pi.off((KEEP_DAYS + 1) * DAY)
        self.pi.run(HOUR)
        self.assertEqual(self.get(f"logs/{over['id']}/delete")["old"], 0)          # the other holds them too
        old = self.get(f"logs/{log['id']}/delete")["old"]
        self.assertAlmostEqual(old, 720, delta=2)
        said = self.post(f"logs/{log['id']}", {"t0": start + 6 * HOUR}, 409)
        self.assertEqual(said["lost"], 360)
        self.assertEqual(self.get("logs")["logs"][-1]["t0"], start)
        self.post(f"logs/{log['id']}", {"t0": start + 6 * HOUR, "sure": True})
        self.post(f"logs/{log['id']}/delete", {"sure": True})
        self.pi.store.purge(int(self.pi.world.now()))
        left = self.pi.all("SELECT min(t) a, max(t) z FROM sample WHERE t < ?", start + 2 * DAY)[0]
        self.assertEqual((left["a"], left["z"]), (over["t0"], over["t1"]))


class OtherSites(Web):
    def setUp(self):
        super().setUp()
        self.pi.run(HOUR)
        self.made = self.log()

    def test_changes_from_another_site_are_refused(self):
        path, before = f"/api/logs/{self.made['id']}/delete", self.dump()
        evil = "https://evil.example"
        cases = {
            "another site": dict(Origin=evil, Sec_Fetch_Site="cross-site"),
            "another site, old browser": dict(Origin=evil, Sec_Fetch_Site=None),
            "another site as a plain form": dict(Origin=evil, Sec_Fetch_Site="cross-site", Content_Type="text/plain"),
            "a page without an origin": dict(Origin="null", Sec_Fetch_Site="cross-site"),
            "nobody says from where": dict(Origin=None, Sec_Fetch_Site=None),
            "another program on this computer": dict(Origin="http://127.0.0.1:1234", Sec_Fetch_Site="same-site"),
            "the same name with something after it": dict(Origin=f"http://{self.host}.evil.example", Sec_Fetch_Site=None),
            "the same name as a user": dict(Origin=f"http://{self.host}@evil.example", Sec_Fetch_Site=None),
            "a name turned to this address": dict(Host="evil.example", Origin="http://evil.example"),
            "a form of this very page": dict(Content_Type="application/x-www-form-urlencoded"),
        }
        for what, headers in cases.items():
            with self.subTest(what):
                self.assertIn(self.ask("POST", path, {"sure": True}, **headers)[0], (403, 415, 421))
        self.assertEqual(self.dump(), before)
        self.assertEqual(self.ask("POST", path, {"sure": True})[0], 200)          # and the page itself may

    def test_nor_may_they_read(self):
        self.assertEqual(self.ask("GET", "/api/logs", Sec_Fetch_Site="cross-site")[0], 403)
        self.assertEqual(self.ask("GET", "/api/logs", Host="evil.example")[0], 421)
        self.assertEqual(self.ask("GET", "/", Host="evil.example")[0], 421)
        _, headers, _ = self.ask("GET", "/api/logs")
        self.assertIsNone(headers["Access-Control-Allow-Origin"])
        self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])
        self.assertEqual(self.ask("GET", "/", Sec_Fetch_Site="cross-site")[0], 200)     # a link to the page is no harm

    def test_reading_changes_nothing(self):
        before = self.dump()
        i, t = self.made["id"], int(self.pi.start)
        for path in ("now", "logs", "logger", "everything.zip", f"logs/{i}/delete", f"logs/{i}/full.csv", f"logs/{i}/brewcalc.csv",
                     f"graph?device=1&from={t}&to={t + 60}&view_from={t}&view_to={t + 60}"):
            self.assertEqual(self.ask("GET", f"/api/{path}")[0], 200, path)
        self.assertEqual(self.ask("GET", f"/api/logs/{i}/marks")[0], 404)
        self.assertEqual(self.ask("DELETE", f"/api/logs/{i}")[0], 501)
        self.assertEqual(self.dump(), before)

    def test_odd_requests_do_not_harm_it(self):
        for body, status in ((b"{", 400), (b"[]", 400), (b"\xff\xfe", 400), (b"[" * 60000, 400), (b"x" * 70000, 413)):
            self.assertEqual(self.ask("POST", "/api/logs", body)[0], status)
        for path in ("/../store.py", "/%2e%2e/store.py", "/..%5cstore.py", "/api/", "/api/logs/1x", "/page.js/", "/fermctl.db"):
            self.assertEqual(self.ask("GET", path)[0], 404, path)
        self.assertEqual(self.ask("POST", "/index.html", {})[0], 405)
        self.assertEqual(self.ask("GET", "/api/now")[0], 200)

    def test_what_a_refused_request_holds_is_not_the_next_request(self):
        inner = f"POST /api/logs/{self.made['id']}/delete HTTP/1.1\r\nHost: {self.host}\r\n\r\n".encode()
        with closing(http.client.HTTPConnection(self.host, timeout=20)) as c:
            c.request("POST", "/api/logs", inner, {"Origin": "https://evil.example"})
            r = c.getresponse()
            self.assertEqual((r.status, r.headers["Connection"]), (403, "close"))
        self.assertEqual(len(self.get("logs")["logs"]), 1)


class Files(Web):
    def setUp(self):
        super().setUp()
        lost = self.pi.start + 5 * HOUR + 30
        self.pi.unit.faults.down = [(lost, lost + HOUR)]
        self.pi.start += 23                                    # so that readings are not on the minute
        self.pi.world.sleep(23)
        self.pi.run(DAY)
        self.made = self.log()
        self.post(f"logs/{self.made['id']}/marks", {"t": self.made["t0"] + 90, "text": 'dry hop, "Citra"\n60 g'})

    def file(self, path):
        status, headers, data = self.ask("GET", f"/api/logs/{self.made['id']}/{path}")
        self.assertEqual(status, 200, data)
        return re.search('filename="(.+)"', headers["Content-Disposition"])[1], data.decode()

    def test_brewcalcs_form(self):
        name, text = self.file("brewcalc.csv")
        self.assertEqual(name, "goat-2026-01-01-brewcalc.csv")
        rows = list(csv.reader(io.StringIO(text)))
        self.assertEqual(tuple(rows[0]), CANONICAL)
        keys = [(r[0], r[1]) for r in rows[1:]]
        self.assertEqual(keys, sorted(set(keys)))
        n = self.pi.all("SELECT count(*) FROM sample WHERE link = 'ok'")[0][0]
        self.assertAlmostEqual(len(keys), 2 * n, delta=4)                          # one for A, one for B, and none for a lost answer
        self.assertTrue(all(re.fullmatch(r"2026-01-0\dT\d\d:\d\d:00Z", r[0]) and r[2] == "temperature" and r[4:] == ["degC", "simulator"] for r in rows[1:]))

    def test_thinned_it_holds_real_readings(self):
        rows = list(csv.reader(io.StringIO(self.file("brewcalc.csv?every=15")[1])))[1:]
        self.assertAlmostEqual(len(rows), 2 * 23 * 4, delta=6)
        true = {(r["t"] + 30) // 60 * 60: r["temp_c"] for r in self.pi.all("SELECT t, temp_c FROM sample WHERE link = 'ok'")}
        for r in rows:
            self.assertEqual(true[calendar.timegm(time.strptime(r[0], "%Y-%m-%dT%H:%M:%SZ"))], float(r[3]))
        self.assertEqual(self.ask("GET", f"/api/logs/{self.made['id']}/brewcalc.csv?every=7")[0], 400)

    def test_without_fermenters_there_is_no_file_for_brewcalc(self):
        self.post(f"logs/{self.made['id']}", {"fermenters": []})
        status, _, data = self.ask("GET", f"/api/logs/{self.made['id']}/brewcalc.csv")
        self.assertEqual(status, 409)
        self.assertIn(b"which ones the probe stands for", data)

    @unittest.skipUnless(BREWCALC.exists(), "BrewCalc is not beside this folder")
    def test_brewcalc_reads_it(self):
        spec = importlib.util.spec_from_file_location("readings", BREWCALC)
        readings = importlib.util.module_from_spec(spec)
        sys.dont_write_bytecode, was = True, sys.dont_write_bytecode
        spec.loader.exec_module(readings)
        sys.dont_write_bytecode = was
        self.assertEqual(readings.HEADER, CANONICAL)
        for every in (0, 15, 60):
            text = self.file(f"brewcalc.csv?every={every}")[1]
            self.assertTrue(readings.sniff(text)["canonical"])
            issues, rows = readings.check_file(text)
            self.assertEqual((issues, len(rows)), ([], text.count("\n") - 1))
            self.assertEqual(readings.to_csv(rows), text, "BrewCalc would write the same file")
            self.assertEqual(readings.merge(rows, readings.parse(text)["rows"])["added"], 0)
            source = {"id": "simulator", "kind": "itc", "fermenters": ["A", "B"], "window": {"from": rows[0]["time"], "to": rows[-1]["time"]}}
            self.assertEqual(readings.check_source(source), [])
            self.assertEqual(readings.parse(text, None, source)["dropped"], 0)

    def test_every_column(self):
        name, text = self.file("full.csv")
        rows = list(csv.DictReader(io.StringIO(text)))
        self.assertEqual((name, tuple(rows[0])), ("goat-2026-01-01-full.csv", FULL))
        kept = self.pi.all("SELECT * FROM sample ORDER BY t")
        self.assertEqual(len(rows), len(kept) + 1)
        self.assertEqual([r["note"] for r in rows if r["note"]], ['dry hop, "Citra" 60 g'])
        lost = [r for r in rows if r["link"] == "down"]
        self.assertEqual((len(lost), {r["temp_c"] for r in lost}), (60, {""}))
        self.assertEqual([r["time"] for r in rows], sorted(r["time"] for r in rows))
        self.assertTrue(rows[0]["time"].endswith(":23Z"))

    def test_everything(self):
        (self.pi.folder / "itc.json").write_text('{"local_key": "Zq9sKeyOfNobody1"}')
        status, headers, data = self.ask("GET", "/api/everything.zip")
        self.assertEqual(status, 200)
        with zipfile.ZipFile(io.BytesIO(data)) as z, tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            self.assertIsNone(z.testzip())
            self.assertEqual(sorted(z.namelist()), ["README.txt", "fermctl.db"] + [f"logs/1-goat-2026-01-01{x}" for x in ("-brewcalc.csv", "-full.csv", ".json")])
            for n in z.namelist():
                self.assertNotIn(b"Zq9sKeyOfNobody1", z.read(n))
            self.assertEqual(json.loads(z.read("logs/1-goat-2026-01-01.json"))["annotations"][0]["text"], 'dry hop, "Citra"\n60 g')
            z.extract(NAME, folder)
            with closing(Store(Path(folder))) as copy:
                self.assertEqual(copy.one("SELECT count(*) FROM sample")[0], self.pi.all("SELECT count(*) FROM sample")[0][0])


class Migration(unittest.TestCase):
    def test_the_file_that_is_on_the_pi_is_taken_on(self):
        all_of_them = store_module.MIGRATIONS
        self.assertEqual([hashlib.sha256(m.encode()).hexdigest()[:4] for m in all_of_them[:4]], ["b220", "3673", "faa2", "71e8"], "these are on the Pi: they may not change")
        for had in (1, 2, 3, 4):
            with self.subTest(had), tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as name, mock.patch.object(store_module, "MIGRATIONS", all_of_them[:had]):
                folder = Path(name)
                with closing(Store(folder)) as old:
                    boot = old.boot("b", 1e9)["id"]
                    old.db.execute("INSERT INTO sample (device_id, boot_id, mono, t, every_s, link, tries, temp_c) VALUES (1, ?, 5, 1000000005, 60, 'ok', 1, 18.5)", (boot,))
                    old.add_log(1, "old", 1000000000)
                store_module.MIGRATIONS = all_of_them
                for _ in range(2):
                    with closing(Store(folder)) as new:
                        self.assertEqual(new.one("PRAGMA user_version")[0], len(all_of_them))
                        [log] = Logs(new, 1000000010).every()
                        self.assertEqual((log["name"], log["readings"], log["fermenters"], log["notes"], log["marks"]), ("old", 1, [], "", []))
                        self.assertIsNone(new.present_run(1))
                        self.assertIsNone(new.samples(1, 0)[0]["target_c"])


class Together(Web):
    def test_the_page_never_makes_the_logger_wait_long(self):
        self.pi.run(2 * DAY)
        log, stop, seen = self.log(), threading.Event(), []

        def look():
            while not stop.is_set():
                seen.append(self.ask("GET", "/api/everything.zip")[0])
                self.post(f"logs/{log['id']}", {"notes": str(len(seen))})

        busy = threading.Thread(target=look)
        busy.start()
        try:
            slowest = 0.0
            for _ in range(200):
                t = time.perf_counter()
                self.pi.store.add_event(1, 0, None, "test", {})
                slowest = max(slowest, time.perf_counter() - t)
        finally:
            stop.set()
            busy.join()
        self.assertEqual(set(seen), {200})
        self.assertLess(slowest, 10)

    def test_a_file_put_aside_by_the_logger_is_let_go(self):
        self.pi.run(HOUR)
        self.log()
        self.pi.store.close()
        self.pi.store = None
        for f in self.pi.folder.glob("fermctl.db*"):
            f.unlink()                                         # on Windows this fails if the page still holds it
        self.assertEqual(self.ask("GET", "/api/now")[0], 503)
        self.pi.run(HOUR)
        self.assertEqual(self.get("logs")["logs"], [])


class ThePage(unittest.TestCase):
    def test_nothing_comes_from_elsewhere(self):
        for f in PAGE.iterdir():
            with self.subTest(f.name):
                text = f.read_text(encoding="utf-8")
                self.assertNotRegex(text, r"(?:https?:)?//[a-z0-9-]+\.[a-z]|@import|url\((?!#)|eval\(|\sstyle=")

    def test_what_is_written_in_a_log_is_never_read_as_html(self):
        for name in ("page.js", "graph.js", "runs.js", "settings.js", "programme.js"):
            text = (PAGE / name).read_text(encoding="utf-8")
            self.assertNotRegex(text, r"innerHTML|outerHTML|document\.write")
            self.assertLessEqual(text.count("insertAdjacentHTML"), 1)              # the graph's own SVG, made of numbers

    def test_the_demo(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as name:
            now = 1798488000.0
            unit = make(Path(name), now)
            with closing(Store(Path(name))) as store:
                new, old = Logs(store, int(now)).every()
                self.assertEqual((old["brew"], old["fermenters"], old["gaps"], new["gaps"], new["t1"]), ("demo", ["A", "B"], 0, 2, None))
                self.assertGreater(now - new["t0"], 21 * DAY)
                self.assertGreater(new["readings"], 29900)
                self.assertGreater(old["readings"], 20000)
            self.assertEqual(unit.output, "cooling")

    def test_the_program_starts_and_ends(self):
        p = subprocess.Popen([sys.executable, "-m", "fermctl.demo", "--port", "0", "--no-browser"], cwd=ROOT, stdout=subprocess.PIPE, text=True)
        try:
            for line in p.stdout:
                if m := re.search(r"http://(127\.0\.0\.1:\d+)/", line):
                    break
            with closing(http.client.HTTPConnection(m[1], timeout=20)) as c:
                c.request("GET", "/api/logs")
                self.assertEqual(len(json.loads(c.getresponse().read())["logs"]), 2)
        finally:
            p.kill()
            p.wait()
            p.stdout.close()


if __name__ == "__main__":
    unittest.main()
