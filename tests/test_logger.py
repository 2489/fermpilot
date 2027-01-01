"""Sampler, store and service together, in simulated time: restarts, link loss, a wrong clock, the full window."""

import json
import os
import sqlite3
import time
import unittest
from pathlib import Path
from unittest import mock

from fermctl.driver import LinkError
from fermctl.gaps import gaps
from fermctl.itc import MAP_ESPHOME, Itc
from fermctl.logbook import Logbook
from fermctl.sim import Behaviour, Plant, SimDriver
from fermctl.store import KEEP_DAYS, NAME, Store, open_store
from tests.pi import Pi

MIN, HOUR, DAY = 60, 3600, 86400


def between(pi, t0=None, t1=None):
    return gaps(pi.store, pi.device, int(pi.start if t0 is None else t0), int(pi.world.now() if t1 is None else t1))


class Sampling(unittest.TestCase):
    def test_every_minute_with_what_the_itc_shows(self):
        pi = Pi(self, plant=Plant(beer_c=18.4, room_c=18.4), sp=18.0, hd=0.3, cd=0.5)
        pi.run(10 * MIN)
        rows = pi.all("SELECT * FROM sample ORDER BY id")
        self.assertEqual([r["t"] - rows[0]["t"] for r in rows], [n * 60 for n in range(len(rows))])
        self.assertIn(len(rows), (10, 11))
        r = rows[0]
        self.assertEqual((r["t"], r["temp_c"], r["set_c"], r["output"], r["heat_diff"], r["cool_diff"], r["link"], r["tries"]),
                         (int(pi.start), 18.4, 18.0, "off", 0.3, 0.5, "ok", 1))
        self.assertEqual(between(pi), [])

    def test_the_output_is_followed(self):
        pi = Pi(self, plant=Plant(beer_c=16.0, room_c=16.0))
        pi.run(DAY)
        self.assertLessEqual({"heating", "off"}, {r["output"] for r in pi.all("SELECT DISTINCT output FROM sample")})

    def test_the_interval_is_set_per_device_and_changes_while_it_runs(self):
        pi = Pi(self)
        pi.run(HOUR)
        pi.store.set_interval(pi.device, 600)
        pi.run(3 * HOUR)
        n = pi.all("SELECT count(*) n FROM sample WHERE every_s = 600")[0]["n"]
        self.assertIn(n, (18, 19))
        self.assertEqual(between(pi), [])
        real = pi._tell
        def change(text, at=pi.world.now() + HOUR):
            if pi.world.now() >= at and pi.service.device["every_s"] == 600:
                pi.store.set_interval(pi.device, 60)
            real(text)
        pi._tell = change
        pi.run(2 * HOUR)
        self.assertEqual(between(pi), [])
        self.assertEqual([e["to_s"] for e in pi.events("interval")], [60])
        self.assertGreater(pi.all("SELECT count(*) n FROM sample WHERE every_s = 60")[0]["n"], 110)

    def test_only_1_to_60_minutes(self):
        pi = Pi(self)
        pi.run(MIN)
        for bad in (59, 3601):
            self.assertRaises(sqlite3.IntegrityError, pi.store.set_interval, pi.device, bad)

    def test_a_program_held_up_leaves_a_gap_and_no_burst(self):
        pi = Pi(self)
        real, held = SimDriver(pi.unit).status, [pi.start + HOUR]
        driver = SimDriver(pi.unit)
        def status():
            if held and pi.world.now() >= held[0]:
                held.pop()
                pi.world.sleep(10 * MIN)
            return real()
        driver.status = status
        pi.make_itc = lambda device: Itc(driver, MAP_ESPHOME, pi.clock)
        pi.run(2 * HOUR)
        found = between(pi)
        self.assertEqual(len(found), 1)
        self.assertIn("held up", found[0].why[0])
        rows = pi.all("SELECT t FROM sample ORDER BY id")
        steps = [b["t"] - a["t"] for a, b in zip(rows, rows[1:])]
        self.assertLessEqual(sum(step < 60 for step in steps), 1)      # one at once, then the rhythm again


class LinkLoss(unittest.TestCase):
    def test_a_gap_is_kept_as_a_gap(self):
        pi = Pi(self)
        lost = pi.start + HOUR + 30
        pi.unit.faults.down = [(lost, lost + 20 * MIN)]
        pi.run(2 * HOUR)
        none = pi.all("SELECT * FROM sample WHERE link <> 'ok'")
        self.assertEqual(len(none), 20)
        self.assertTrue(all(r["temp_c"] is None and r["set_c"] is None and r["output"] is None for r in none))
        self.assertEqual([e["link"] for e in pi.events("link_lost")], ["down"])
        self.assertEqual(len(pi.events("link_back")), 1)
        found = between(pi)
        self.assertEqual([g.why for g in found], [("the ITC did not answer",)])
        self.assertAlmostEqual(found[0].seconds, 21 * MIN, delta=10)

    def test_the_file_refuses_a_value_without_an_answer(self):
        pi = Pi(self)
        pi.run(MIN)
        with self.assertRaises(sqlite3.IntegrityError):
            pi.store.db.execute("INSERT INTO sample (device_id, boot_id, mono, every_s, link, tries, temp_c)"
                                " VALUES (1, 1, 0, 60, 'down', 3, 18.0)")

    def test_an_answer_lost_now_and_then_is_asked_for_again(self):
        pi = Pi(self)
        pi.unit.faults.lose_reply = 0.1
        pi.run(DAY)
        ok, again = pi.all("SELECT sum(link = 'ok'), sum(link = 'ok' AND tries > 1) FROM sample")[0]
        self.assertGreater(ok, 1435)
        self.assertGreater(again, 80)

    def test_error_914_is_named_and_not_hammered(self):
        pi = Pi(self, behaviour=Behaviour(wedges_after_s=HOUR))
        driver, asked = SimDriver(pi.unit), []
        real = driver.status
        driver.status = lambda: (asked.append(pi.world.now()), real())[1]
        pi.make_itc = lambda device: Itc(driver, MAP_ESPHOME, pi.clock)
        pi.run(2 * HOUR, "kill")
        self.assertLessEqual(len(asked), 61 + 2 * 61)
        self.assertEqual(pi.events("link_lost")[0]["link"], "refused")
        self.assertTrue(between(pi)[-1].open)
        self.assertIn("power-cycle", between(pi)[-1].why[0])
        pi.unit.power(False)
        pi.unit.power(True)
        pi.run(10 * MIN)
        self.assertFalse(between(pi)[-1].open)

    def test_fahrenheit_and_nonsense_do_not_stop_the_logging(self):
        pi = Pi(self)
        answers = [{101: "F", 104: 640, 106: 640}, {104: 180}, {104: "x", 106: 180}, {}]
        driver, real = SimDriver(pi.unit), SimDriver(pi.unit).status
        driver.status = lambda: answers.pop(0) if answers else real()
        pi.make_itc = lambda device: Itc(driver, MAP_ESPHOME, pi.clock)
        pi.run(5 * MIN)
        links = [r["link"] for r in pi.all("SELECT link FROM sample ORDER BY id")]
        self.assertEqual(links[:3], ["unit", "bad", "ok"])

    def test_lost_across_a_restart_is_told_once(self):
        pi = Pi(self)
        pi.unit.faults.down = [(pi.start + 90, pi.start + HOUR)]
        pi.run(10 * MIN, "kill")
        pi.run(10 * MIN)
        self.assertEqual(len(pi.events("link_lost")), 1)
        pi.run(HOUR)
        self.assertEqual(len(pi.events("link_back")), 1)

    def test_told_to_stop_while_the_itc_is_being_asked(self):
        pi = Pi(self)
        driver, asked = SimDriver(pi.unit), []
        def status():
            asked.append(1)
            pi.service.stop("test")
            raise LinkError("timeout", "902")
        driver.status = status
        pi.make_itc = lambda device: Itc(driver, MAP_ESPHOME, pi.clock)
        pi.run(HOUR)
        self.assertEqual(len(asked), 1)
        self.assertEqual(pi.all("SELECT count(*) n FROM sample")[0]["n"], 0)
        self.assertEqual((len(pi.events("stop")), len(pi.events("link_lost"))), (1, 0))


class Restarts(unittest.TestCase):
    def why(self, pi):
        return [e["before"] for e in pi.events("start")]

    def test_each_way_of_ending_is_told_apart(self):
        pi = Pi(self)
        pi.run(10 * MIN)
        pi.run(10 * MIN, "kill")
        pi.world.sleep(5 * MIN)
        pi.run(10 * MIN)
        pi.off(10 * MIN)
        pi.run(10 * MIN, "kill")
        pi.off(10 * MIN)
        pi.run(10 * MIN)
        self.assertEqual(self.why(pi), ["first start", "stopped", "program crashed or hung", "Pi restarted",
                                        "power cut, or the Pi hung"])
        found = between(pi)
        self.assertEqual([g.why for g in found], [("program crashed or hung",), ("Pi restarted",),
                                                  ("power cut, or the Pi hung",)])

    def test_a_restart_of_a_few_seconds_leaves_no_gap(self):
        pi = Pi(self)
        for _ in range(20):
            pi.run(200, "kill")
            pi.world.sleep(6)
        self.assertEqual(between(pi), [])

    def test_the_interval_and_the_rows_survive(self):
        pi = Pi(self)
        pi.run(HOUR, "kill")
        n = pi.all("SELECT count(*) n FROM sample")[0]["n"]
        pi.store.set_interval(pi.device, 300)
        pi.run(0)
        self.assertEqual(pi.store.active_device()["every_s"], 300)
        self.assertGreaterEqual(pi.all("SELECT count(*) n FROM sample")[0]["n"], n)

    def test_the_other_device(self):
        pi = Pi(self)
        real = pi._tell
        def switch(text):
            if pi.world.now() > pi.start + 5 * MIN:
                pi.store.use("itc308")
            real(text)
        pi._tell = switch
        pi.run(HOUR)
        self.assertLess(pi.world.now(), pi.start + 6 * MIN)      # it ended by itself, for systemd to start it anew
        pi._tell = real
        pi.run(5 * MIN)
        self.assertEqual({r["device_id"] for r in pi.all("SELECT device_id FROM sample")}, {1, 2})


class WrongClock(unittest.TestCase):
    def test_samples_wait_for_their_time_and_get_the_right_one(self):
        pi = Pi(self)
        pi.run(HOUR, "kill")
        pi.off(HOUR, error=-65 * MIN, synced=False)            # wakes up believing it is before the last sample
        up = pi.world.now()
        pi.run(30 * MIN, "kill")
        waiting = pi.all("SELECT t, mono FROM sample WHERE boot_id = 2")
        self.assertTrue(len(waiting) >= 30 and all(r["t"] is None for r in waiting))
        pi.run(5 * MIN, "kill")                                 # the program restarts, still without a clock
        pi.clock.sync()
        pi.run(5 * MIN)
        rows = pi.all("SELECT t, mono FROM sample WHERE boot_id = 2")
        self.assertTrue(all(abs(r["t"] - (up + r["mono"])) <= 1 for r in rows))
        (e,) = pi.events("clock_set")[1:]
        self.assertIn("moved by 65 min", "\n".join(Logbook(pi.store, pi.clock).show(7)))
        self.assertEqual(e["placed"], pi.all("SELECT count(*) n FROM sample WHERE boot_id = 2 AND mono < ?", e["t"] - up)[0]["n"])
        (gap,) = between(pi)
        self.assertAlmostEqual(gap.seconds, HOUR, delta=60)
        self.assertEqual(gap.why, ("power cut, or the Pi hung",))

    def test_it_stays_right_when_the_file_of_timesyncd_goes(self):
        pi = Pi(self)
        pi.run(5 * MIN)
        pi.clock.is_synced = False
        pi.run(5 * MIN)
        self.assertEqual(pi.all("SELECT count(*) n FROM sample WHERE t IS NULL")[0]["n"], 0)

    def test_never_set(self):
        pi = Pi(self)
        pi.run(10 * MIN)
        pi.off(HOUR, error=-HOUR, synced=False)
        pi.run(10 * MIN, "kill")
        pi.off(HOUR)
        pi.run(10 * MIN)
        self.assertGreater(pi.all("SELECT count(*) n FROM sample WHERE t IS NULL AND boot_id = 2")[0]["n"], 9)
        (gap,) = between(pi)
        self.assertGreater(gap.seconds, 2 * HOUR)
        self.assertTrue(any("Untimed" in line for line in Logbook(pi.store, pi.clock).show(7)))
        pi.store.purge(int(pi.world.now()) + (KEEP_DAYS + 1) * DAY)
        self.assertEqual(pi.all("SELECT count(*) n FROM sample WHERE t IS NULL")[0]["n"], 0)

    def test_moved_while_it_runs(self):
        for move in (3 * HOUR, -3 * HOUR):
            pi = Pi(self)
            pi.run(10 * MIN)
            pi.clock.error = move
            pi.run(10 * MIN)
            self.assertEqual([e["moved_s"] for e in pi.events("clock_step")], [move])
            mono = [r["mono"] for r in pi.all("SELECT mono FROM sample ORDER BY id")]
            self.assertEqual(max(b - a for a, b in zip(mono, mono[1:])), 60)      # the rhythm did not notice

    def test_no_nightly_work_without_a_clock(self):
        pi = Pi(self)
        pi.off(0, error=400 * DAY, synced=False)
        pi.run(DAY)
        self.assertEqual(pi.store.copies(), [])


class FullWindow(unittest.TestCase):
    def test_21_days_with_everything_going_wrong(self):
        pi = Pi(self)
        t = pi.start
        pi.unit.faults.lose_reply = 0.02
        pi.unit.faults.down = [(t + 3 * DAY, t + 3 * DAY + 2 * HOUR), (t + 12.5 * DAY, t + 12.5 * DAY + 10 * MIN)]
        pi.run(5 * DAY, "kill")                                  # crash, back after 6 s
        pi.world.sleep(6)
        pi.run(3 * DAY, "kill")
        pi.off(40 * MIN, error=-41 * MIN, synced=False)          # power cut, internet back later
        pi.run(25 * MIN, "kill")
        pi.clock.sync()
        pi.run(4 * DAY)
        pi.off(90)                                               # sudo reboot
        pi.run(t + 21 * DAY - pi.world.now())

        rows = pi.all("SELECT t, link, temp_c, boot_id FROM sample ORDER BY id")
        times = [r["t"] for r in rows]
        self.assertNotIn(None, times)
        self.assertEqual(times, sorted(times))
        self.assertGreater(len(rows), 30240 - 40 - 10)
        found = between(pi, t1=t + 21 * DAY)
        long_ones = [(round(g.seconds / 60), g.why) for g in found if g.seconds > 150]
        self.assertEqual([w for _, w in long_ones],
                         [("the ITC did not answer",), ("power cut, or the Pi hung",), ("the ITC did not answer",)])
        self.assertEqual([m for m, _ in long_ones], [121, 41, 11])
        self.assertTrue(all(g.why for g in found))
        # what is not in a gap is there: a reading for every minute
        covered = 21 * DAY - sum(g.seconds for g in found)
        ok = sum(r["link"] == "ok" for r in rows)
        self.assertAlmostEqual(ok, covered / 60, delta=20)
        self.assertGreaterEqual(len(pi.events("copy")), 20)
        self.assertEqual(len(pi.store.copies()), 7)
        begin = time.perf_counter()
        self.assertEqual(len(pi.store.samples(pi.device, int(t))), len(rows))
        self.assertLess(time.perf_counter() - begin, 5)
        text = Logbook(pi.store, pi.clock).show(21)
        self.assertNotIn("NOT EXPLAINED", "\n".join(text))
        if os.environ.get("FERMCTL_SHOW"):
            print(*text, f"{(pi.folder / NAME).stat().st_size / len(rows):.0f} bytes a sample", sep="\n")


class Keeping(unittest.TestCase):
    def filled(self, days):
        """One sample an hour is enough here."""
        pi = Pi(self)
        pi.run(0)
        d = dict(pi.store.active_device()) | {"every_s": 3600}
        from fermctl.itc import Reading
        with pi.store.tx():
            for h in range(days * 24):
                pi.store.add_sample(d, 1, h * HOUR, int(pi.start) + h * HOUR, "ok", 1, Reading(0, 18.0, 18.0))
        return pi

    def test_a_log_is_a_window_made_and_moved_afterwards(self):
        pi = self.filled(30)
        t = int(pi.start)
        log = pi.store.add_log(pi.device, "Bretted Bock", t + 10 * DAY, t + 12 * DAY)
        self.assertEqual(len(pi.store.log_samples(log)), 49)
        pi.store.move_log(log, t + 9 * DAY, None)
        self.assertEqual(len(pi.store.log_samples(log)), 21 * 24)

    def test_after_90_days_only_what_is_in_a_log_stays(self):
        pi = self.filled(130)
        t = int(pi.start)
        log = pi.store.add_log(pi.device, "a brew", t + 5 * DAY, t + 26 * DAY)
        self.assertEqual(pi.store.purge(t + 130 * DAY), (40 - 21) * 24 - 1)
        left = pi.all("SELECT count(*) n FROM sample WHERE t < ?", t + 40 * DAY)[0]["n"]
        self.assertEqual(left, 21 * 24 + 1)
        self.assertEqual(len(pi.store.log_samples(log)), 21 * 24 + 1)

    def test_an_open_log_keeps_everything_since_its_start(self):
        pi = self.filled(130)
        t = int(pi.start)
        pi.store.add_log(pi.device, "still open", t + 30 * DAY)
        pi.store.purge(t + 130 * DAY)
        self.assertEqual(pi.all("SELECT min(t) m FROM sample")[0]["m"], t + 30 * DAY)

    def test_21_days_are_always_there(self):
        pi = self.filled(100)
        now = int(pi.start) + 100 * DAY
        pi.store.purge(now)
        self.assertEqual(pi.all("SELECT count(*) n FROM sample WHERE t >= ?", now - 21 * DAY)[0]["n"], 21 * 24)

    def test_a_clock_gone_mad_cannot_empty_the_file(self):
        pi = Pi(self)
        pi.run(0)
        pi.store.db.execute(
            "WITH RECURSIVE n(i) AS (SELECT 0 UNION ALL SELECT i + 1 FROM n WHERE i < 29999) INSERT INTO sample (device_id,"
            " boot_id, mono, t, every_s, link, tries, temp_c) SELECT 1, 1, i, ? + 60 * i, 60, 'ok', 1, 18.0 FROM n", (int(pi.start),))
        self.assertEqual(pi.store.purge(int(pi.start) + 4000 * DAY), 10_000)


class Copies(unittest.TestCase):
    def test_one_each_night_whole_and_readable(self):
        pi = Pi(self)
        pi.run(9 * DAY)
        names = [c.name for c in pi.store.copies()]
        self.assertEqual(names, [f"fermctl-2026-01-{d:02}.db" for d in range(3, 10)])
        self.assertEqual(sorted(p.name for p in pi.store.copies_folder.iterdir()), names)
        db = sqlite3.connect(pi.store.copies()[-1])
        self.addCleanup(db.close)
        self.assertGreater(db.execute("SELECT count(*) FROM sample").fetchone()[0], 8 * 1440)

    def test_what_is_too_old_goes_the_same_night(self):
        pi = Pi(self)
        pi.run(MIN)
        pi.store.set_interval(pi.device, 3600)
        pi.store.add_setting(int(pi.start), "keep_days", 90, 30)
        pi.run(33 * DAY)
        self.assertAlmostEqual(pi.all("SELECT min(t) m FROM sample")[0]["m"], int(pi.start) + 2 * DAY + 2 * HOUR, delta=HOUR)

    def test_missed_at_night_it_is_made_up_for(self):
        pi = Pi(self)
        pi.run(HOUR)
        pi.off(20 * HOUR)
        pi.run(10 * MIN)
        self.assertEqual([c.name for c in pi.store.copies()], ["fermctl-2026-01-01.db"])

    def test_a_copy_that_fails_stops_nothing_and_is_tried_again(self):
        pi = Pi(self)
        with mock.patch.object(Store, "copy", side_effect=OSError("no space left")), \
                mock.patch.object(Store, "purge") as purge:
            pi.run(5 * HOUR)
            purge.assert_not_called()
        self.assertIn(len(pi.events("copy_failed")), (3, 4))
        self.assertEqual(between(pi), [])
        pi.run(5 * MIN)
        self.assertEqual(len(pi.store.copies()), 1)

    def damaged(self, copies=True):
        pi = Pi(self)
        pi.run(2 * DAY + 4 * HOUR if copies else HOUR)
        pi.store.close()
        path = pi.folder / NAME
        data = bytearray(path.read_bytes())
        for at in range(4096, len(data), 8192):
            data[at:at + 600] = b"\xa5" * 600
        path.write_bytes(data)
        return pi

    def test_a_damaged_file_is_put_aside_and_the_last_copy_taken(self):
        pi = self.damaged()
        pi.run(HOUR)
        (e,) = pi.events("repaired")
        self.assertEqual(e["went_on_from"], "fermctl-2026-01-03.db")
        self.assertTrue((pi.folder / e["put_aside"]).exists())
        self.assertGreater(pi.all("SELECT count(*) n FROM sample")[0]["n"], 2 * 1440)
        (gap,) = between(pi)
        self.assertTrue(any("damaged database" in w for w in gap.why))

    def test_a_damaged_copy_is_passed_over(self):
        pi = self.damaged()
        Path(pi.store.copies()[-1]).write_bytes(b"not a database, not even nearly" * 100)
        pi.run(HOUR)
        self.assertEqual(pi.events("repaired")[0]["went_on_from"], "fermctl-2026-01-02.db")

    def test_no_copy_yet(self):
        pi = self.damaged(copies=False)
        pi.run(HOUR)
        self.assertIsNone(pi.events("repaired")[0]["went_on_from"])
        self.assertGreater(pi.all("SELECT count(*) n FROM sample")[0]["n"], 59)

    def test_a_busy_or_full_disk_is_not_taken_for_damage(self):
        pi = Pi(self)
        pi.run(MIN)
        pi.store.close()
        with mock.patch("fermctl.store.sqlite3.connect") as connect:
            connect.return_value.execute.side_effect = sqlite3.OperationalError("disk I/O error")
            self.assertRaises(sqlite3.OperationalError, open_store, pi.folder, "x")
        self.assertTrue((pi.folder / NAME).exists())


class Watchdog(unittest.TestCase):
    def test_it_is_fed_often_enough_also_when_nobody_answers(self):
        pi = Pi(self)
        real = SimDriver(pi.unit)
        def slow():
            pi.world.sleep(12)
            raise LinkError("timeout", "902")
        real.status = slow
        pi.make_itc = lambda device: Itc(real, MAP_ESPHOME, pi.clock)
        pi.run(HOUR, pass_s=1.0)
        fed = [t for t, text in pi.told if text == "WATCHDOG=1"]
        self.assertLess(max(b - a for a, b in zip(fed, fed[1:])), 16)
        self.assertGreater(pi.all("SELECT count(*) n FROM sample")[0]["n"], 55)

    def test_what_it_tells(self):
        pi = Pi(self)
        pi.run(MIN)
        told = [text for _, text in pi.told]
        self.assertEqual(told[0], "READY=1")
        self.assertEqual(told[-1], "STOPPING=1")
        self.assertTrue(any(t.startswith("STATUS=Simulator: 18") for t in told))


class Words(unittest.TestCase):
    def test_a_good_day_passes_the_check(self):
        pi = Pi(self)
        pi.run(DAY)
        pi.off(60)
        pi.world.sleep(40)
        pi.run(HOUR)
        results = Logbook(pi.store, pi.clock).check()
        self.assertTrue(all(good for good, _ in results), results)
        self.assertIn("40 s after power-up", str(results))

    def test_a_dead_logger_does_not(self):
        pi = Pi(self)
        pi.run(HOUR, "kill")
        pi.world.sleep(HOUR)
        self.assertFalse(Logbook(pi.store, pi.clock).check()[0][0])
        pi.off(60, synced=False)
        book = Logbook(pi.store, pi.clock)
        self.assertFalse(book.check()[0][0])
        self.assertIn("NOT SET YET", "\n".join(book.show(7)))


class ItcAlarms(unittest.TestCase):
    def test_they_outlive_the_old_readings_and_a_restart(self):
        pi = Pi(self)
        pi.run(5 * 60)
        pi.store.purge(round(pi.world.now()) + 400 * 86400)
        self.assertEqual(pi.store.alarms(pi.device), (-40.0, 100.0))
        self.assertEqual(pi.store.one("SELECT count(*) FROM sample")[0], 0)
        pi.run(5 * 60)
        self.assertEqual(len(pi.events("alarms")), 1)


if __name__ == "__main__":
    unittest.main()
