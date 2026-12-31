"""The program as a process: killed at any moment, told to stop, frozen; and what it tells systemd."""

import importlib.util
import json
import os
import random
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from contextlib import closing
from pathlib import Path

from fermctl.config import ItcConfig
from fermctl.gaps import gaps
from fermctl.itc import MAP_ESPHOME
from fermctl.store import NAME, Store, sound

ROOT = Path(__file__).parent.parent
SPEED = 600                              # a minute in a tenth of a second


@unittest.skipUnless(hasattr(socket, "AF_UNIX") and hasattr(signal, "SIGKILL"), "not on this system")
class Process(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder, self.base = Path(folder.name), time.time()
        self.box = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        self.addCleanup(self.box.close)
        self.box.bind(str(self.folder / "notify"))
        self.box.settimeout(30)

    def begin(self):
        p = subprocess.Popen(
            [sys.executable, "-m", "tests.fast_service", str(SPEED), repr(self.base), "boot-1"], cwd=ROOT,
            stderr=subprocess.PIPE, env=os.environ | {"FERMCTL_HOME": str(self.folder), "NOTIFY_SOCKET": str(self.folder / "notify")})
        self.addCleanup(p.stderr.close)
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        self.hear("READY=1")
        return p

    def hear(self, start: str) -> str:
        while not (text := self.box.recv(4096).decode()).startswith(start):
            pass
        return text

    def quiet(self):
        """Take what has arrived, so that the box is not full."""
        self.box.setblocking(False)
        try:
            while True:
                self.box.recv(4096)
        except BlockingIOError:
            pass
        self.box.settimeout(30)

    def rows(self, sql):
        with closing(sqlite3.connect(self.folder / NAME, timeout=30)) as db:
            return db.execute(sql).fetchall()

    def test_killed_again_and_again(self):
        dice, counted = random.Random(4), 0
        for _ in range(12):
            p = self.begin()
            until = time.time() + dice.uniform(0.02, 0.6)
            while time.time() < until:
                self.quiet()
                time.sleep(0.005)
            p.kill()
            p.wait()
            n = self.rows("SELECT count(*) FROM sample")[0][0]
            self.assertGreaterEqual(n, counted)          # what was there is still there
            counted = n
        self.assertGreater(counted, 5)
        self.assertTrue(sound(self.folder / NAME))
        said = [json.loads(d)["before"] for (d,) in self.rows("SELECT detail FROM event WHERE kind = 'start' ORDER BY id")]
        self.assertEqual(said, ["first start"] + ["program crashed or hung"] * 11)
        with closing(Store(self.folder)) as store:
            t0, t1 = self.rows("SELECT min(t), max(t) FROM sample")[0]
            self.assertTrue(all(g.why for g in gaps(store, 1, t0, t1)))

    def test_told_to_stop(self):
        p = self.begin()
        self.hear("STATUS=Simulator")
        p.send_signal(signal.SIGTERM)
        self.hear("STOPPING=1")
        self.assertEqual(p.wait(10), 0)
        self.assertEqual([json.loads(d) for (d,) in self.rows("SELECT detail FROM event WHERE kind = 'stop'")],
                         [{"why": "SIGTERM"}])
        self.assertFalse((self.folder / (NAME + "-wal")).exists())

    def test_frozen_it_goes_silent_and_the_journal_shows_where(self):
        p = self.begin()
        self.hear("WATCHDOG=1")
        p.send_signal(signal.SIGSTOP)
        time.sleep(0.2)
        self.quiet()
        time.sleep(0.3)
        with self.assertRaises(BlockingIOError):
            self.box.setblocking(False)
            self.box.recv(4096)
        p.send_signal(signal.SIGABRT)                    # as systemd does, the second one so that the first arrives
        p.send_signal(signal.SIGCONT)
        self.assertEqual(p.wait(10), -signal.SIGABRT)
        self.assertIn(b"service.py", p.stderr.read())

    def test_the_page_is_a_program_of_its_own(self):
        logger = self.begin()
        page = subprocess.Popen([sys.executable, "-m", "fermctl.web", "--port", "0"], cwd=ROOT, stderr=subprocess.PIPE, text=True,
                                env=os.environ | {"FERMCTL_HOME": str(self.folder)})
        self.addCleanup(page.stderr.close)
        self.addCleanup(page.wait)
        self.addCleanup(page.kill)
        address = page.stderr.readline().split("on ")[1].strip()
        for _ in range(3):
            with urllib.request.urlopen(f"{address}/api/everything.zip", timeout=20) as answer:
                self.assertGreater(len(answer.read()), 1000)
        page.kill()
        page.wait()
        n = self.rows("SELECT count(*) FROM sample")[0][0]
        for _ in range(50):
            self.quiet()
            time.sleep(0.02)
        self.assertGreater(self.rows("SELECT count(*) FROM sample")[0][0], n + 3)
        self.assertIsNone(logger.poll())

    def test_the_page_says_that_it_is_ready_and_alive(self):
        page = subprocess.Popen([sys.executable, "-m", "fermctl.web", "--port", "0", "--name", "fermenter.local"], cwd=ROOT, stderr=subprocess.PIPE,
                                env=os.environ | {"FERMCTL_HOME": str(self.folder), "NOTIFY_SOCKET": str(self.folder / "notify")})
        self.addCleanup(page.stderr.close)
        self.addCleanup(page.wait)
        self.addCleanup(page.kill)
        self.assertEqual([self.box.recv(100).decode() for _ in range(2)], ["READY=1", "WATCHDOG=1"])

    @unittest.skipUnless(importlib.util.find_spec("tinytuya"), "tinytuya is not installed")
    def test_the_key_stays_out_of_the_database_and_the_journal(self):
        key = "Zq9sKeyOfNobody1"
        with closing(Store(self.folder)) as store:
            store.use("itc308")
        ItcConfig("bf" + "0" * 20, "127.0.0.1", key, 3.4, True, MAP_ESPHOME).save(self.folder)
        p = self.begin()
        self.hear("STATUS=ITC-308-WIFI: no reading")     # nobody on port 6668: failures talk the most
        p.send_signal(signal.SIGTERM)
        p.wait(10)
        self.assertNotIn(key.encode(), p.stderr.read())
        for f in self.folder.glob("fermctl.db*"):
            self.assertNotIn(key.encode(), f.read_bytes())


if __name__ == "__main__":
    unittest.main()
