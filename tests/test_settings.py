"""The settings (P5b): ranges that hold on the Pi whoever asks, every change kept, and what each does to a programme on its way."""

import contextlib
import io
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from unittest import mock

from fermctl import logbook, sim
from fermctl import store as store_module
from fermctl.itc import MAP_ESPHOME, MAP_SIMULATED, Itc
from fermctl.itc import Refused as NotWritten
from fermctl.itc import Values
from fermctl.limits import Limit
from fermctl.logbook import Logbook
from fermctl.logs import Refused
from fermctl.settings import ALL, DEFAULTS, LIST, current
from fermctl.sim import Plant, SimDriver
from fermctl.store import Store
from tests.test_page import Web
from tests.test_runner import Vessel, steps

MIN, HOUR, DAY = 60, 3600, 86400


def setUpModule():
    global fine
    fine, sim.DT = sim.DT, 15.0


def tearDownModule():
    sim.DT = fine


def turn(v, sure=False, **values):
    return v.page.set({"values": values} | ({"sure": True} if sure else {}))


class Asked(Web):
    """Over the page's API."""

    def setUp(self):
        super().setUp()
        self.pi.make_itc = lambda device: Itc(SimDriver(self.pi.unit), MAP_SIMULATED, self.pi.clock)
        self.pi.run(3 * MIN)

    def test_the_list_that_was_agreed(self):
        self.assertEqual({s["key"]: (s["default"], s["lo"], s["hi"]) for s in self.get("settings")["settings"]}, {
            "jump_c": (5, 1, 10), "slow_c_h": (0.5, 0.1, 2), "unattended_min": (15, 5, 120), "band_lo_c": (1, 0, 40), "band_hi_c": (35, 0, 40), "crash_c": (2, 1, 15), "rest_min": (5, 3, 15),
            "heat_diff_c": (0.3, 0.3, 2), "cool_diff_c": (0.3, 0.3, 2), "failures": (3, 2, 5), "keep_days": (90, 30, 365), "sample_min": (1, 1, 60), "every_min": (30, 10, 240), "wide_c": (15, 5, 15),
            "follow_c": (1, 0.5, 3)})
        self.assertTrue(all(s["value"] == s["default"] for s in self.get("settings")["settings"]))

    def test_out_of_range_is_refused_and_changes_nothing(self):
        before = self.dump()
        for s in LIST:
            for bad in (s.lo - 10 ** -s.places, s.hi + 10 ** -s.places, s.lo + 0.5 * 10 ** -s.places, -1e9, 1e9, None, "3", True, [1], {}):
                with self.subTest(s.key, value=bad):
                    self.assertIn(s.label, self.post("settings", {"values": {s.key: bad}, "sure": True}, 400)["error"])
        for bad in (b'{"values": {"jump_c": NaN}}', b'{"values": {"jump_c": Infinity}}'):
            self.assertEqual(self.ask("POST", "/api/settings", bad)[0], 400)
        for body in ({}, {"values": {}}, {"values": 3}, {"values": {"watchdog": 5}}, {"values": {"jump_c": 3}, "x": 1}, {"jump_c": 3},
                     {"values": {"jump_c": 3, "failures": 9}}, {"values": {"band_lo_c": 35}}, {"values": {"band_lo_c": 20, "band_hi_c": 10}}):
            with self.subTest(body):
                self.post("settings", body, 400)
        self.assertEqual(self.dump(), before)

    def test_both_ends_are_taken_and_each_change_is_kept(self):
        had = {s.key: s.default for s in LIST}
        kept = []
        for s in LIST:
            ends = {"band_lo_c": (0, 34.9), "band_hi_c": (35.5, 40)}.get(s.key, (s.lo, s.hi))
            for end in ends:
                self.pi.world.sleep(5)
                got = self.post("settings", {"values": {s.key: end}, "sure": True})
                self.assertEqual(next(x["value"] for x in got["settings"] if x["key"] == s.key), end)
                self.assertEqual(self.get("now")["settings"][s.key], end)
                if had[s.key] != end:
                    kept.insert(0, (round(self.pi.world.now()), s.key, had[s.key], end))
                had[s.key] = end
        self.assertEqual([(c["t"], c["key"], c["old"], c["new"]) for c in self.get("settings")["changes"]], kept)
        self.assertEqual({c["key"]: c["device"] for c in self.get("settings")["changes"] if c["device"]}, {"sample_min": "Simulator"})
        n = len(kept)
        self.post("settings", {"values": {"failures": 5}})                        # what it is already is no change
        self.assertEqual(len(self.get("settings")["changes"]), n)

    def test_another_site_cannot_and_reading_changes_nothing(self):
        before = self.dump()
        self.assertEqual(self.ask("POST", "/api/settings", {"values": {"jump_c": 3}}, Origin="https://example.org", Sec_Fetch_Site="cross-site")[0], 403)
        self.get("settings")
        self.assertEqual(self.dump(), before)

    def test_no_change_without_a_date(self):
        self.pi.clock.is_synced = False
        self.pi.off(MIN, synced=False)
        self.pi.run(3 * MIN)
        self.assertIn("clock", self.post("settings", {"values": {"jump_c": 3}}, 409)["error"])

    def test_the_command_on_the_pi_keeps_to_them_too(self):
        def every(n):
            with mock.patch.object(logbook, "home", lambda: self.pi.folder), mock.patch.object(logbook, "PiClock", lambda: self.pi.clock), \
                    contextlib.redirect_stdout(io.StringIO()):
                return logbook.main(["every", n])
        self.assertEqual((every("5"), every("0"), every("61")), (0, 2, 2))
        self.assertEqual([(c["key"], c["old"], c["new"]) for c in self.get("settings")["changes"]], [("sample_min", 1, 5)])
        self.assertEqual(self.pi.store.active_device()["every_s"], 300)

    def test_a_new_programme_takes_the_new_defaults_and_the_old_ones_keep_theirs(self):
        body = {"name": "x", "steps": [{"kind": "hold", "c": 18, "h": None}]}
        old = self.post("programmes", body)
        for end in (0, 1):
            want = {k: (ALL[k].lo, ALL[k].hi)[end] for k in ("every_min", "wide_c", "follow_c")}
            self.post("settings", {"values": want})
            self.assertEqual({k: v["value"] for v in self.get("settings")["settings"] if (k := v["key"]) in want}, want)
            new = self.post("programmes", body)
            self.assertEqual({k: new[k] for k in want}, want)
            read = self.post("design", {"text": "name: G\ntemp_profiles:\n  p:\n    pitch_c: 18\n    end_h: 20\n"})["programmes"][0]
            self.assertEqual({k: read[k] for k in want}, want)
        self.assertEqual(self.get("programmes")["programmes"][0], old)

    def test_fewer_days_ask_before_readings_go(self):
        with self.pi.store.tx():
            for d in range(100):
                t = int(self.pi.start) - d * DAY - HOUR
                self.pi.store.db.execute("INSERT INTO sample (device_id, boot_id, mono, t, every_s, link, tries, temp_c) VALUES (1, 1, 1, ?, 60, 'ok', 1, 18)", (t,))
        self.pi.store.add_log(1, "kept", int(self.pi.start) - 50 * DAY, int(self.pi.start) - 40 * DAY)
        count = lambda: self.pi.all("SELECT count(*) FROM sample")[0][0]
        all_of_them = count()
        self.post("settings", {"values": {"keep_days": 365}})
        self.assertEqual(self.pi.store.purge(round(self.pi.world.now()), current(self.pi.store).keep_days), 0)
        asked = self.post("settings", {"values": {"keep_days": 30}}, 409)["asks"]
        lost = 70 - 10
        self.assertRegex(asked[0], rf"^{lost} readings")
        self.assertEqual((count(), self.get("now")["keep_days"]), (all_of_them, 365))
        self.post("settings", {"values": {"keep_days": 30}, "sure": True})
        self.assertEqual(self.pi.store.purge(round(self.pi.world.now()), current(self.pi.store).keep_days), lost)
        self.assertEqual(len(self.get("settings")["changes"]), 2)                 # the changes are never cleared away


class Kept(unittest.TestCase):
    def test_what_is_in_the_database_by_another_way_is_not_obeyed(self):
        v = Vessel(self)
        for s in LIST:
            if s.key != "sample_min":
                for bad in (s.lo - 1, s.hi + 1):
                    v.store.add_setting(1, s.key, s.default, bad)
        v.store.add_setting(1, "no_such", 1, 2)
        self.assertEqual(current(v.store), DEFAULTS)
        v.store.add_setting(1, "band_lo_c", 1, 30)
        v.store.add_setting(1, "band_hi_c", 35, 20)
        self.assertEqual(current(v.store), DEFAULTS)
        self.assertRaises(sqlite3.IntegrityError, v.store.set_interval, v.device, 59)

    def test_no_setting_opens_the_adapter_further(self):
        v = Vessel(self)
        itc = Itc(SimDriver(v.unit), MAP_SIMULATED, v.clock)
        for band, jump in (((-1, 35), 5), ((1, 41), 5), ((20, 20), 5), ((1, 35), 11), ((1, 35), 0)):
            self.assertRaises(ValueError, itc.guard, band, jump)
        itc.guard((0, 40), 10)
        for c in (-0.1, 40.1):
            self.assertRaises(NotWritten, itc.write, Values(c), True)
        self.assertRaises(NotWritten, itc.write, Values(28.1))
        itc.write(Values(28.0))

    def test_an_upgrade_while_it_catches_up(self):
        """The file as it is on the Pi, with a run on its way."""
        all_of_them = store_module.MIGRATIONS
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as name:
            folder = Path(name)
            with mock.patch.object(store_module, "MIGRATIONS", all_of_them[:3]), closing(Store(folder)) as old:
                old.db.execute("INSERT INTO run (device_id, name, steps, every_min, wide_c, follow_c, t0, state, step_t0, slow_t, slow_c)"
                               " VALUES (1, 'x', '[]', 30, 15, 1, 5, 'running', 5, 9, 18)")
            with closing(Store(folder)) as new:
                run = new.present_run(1)
                self.assertEqual((run["slow_t"], run["slow_c_h"], new.active_device()["heat_diff_c"], new.active_device()["cool_diff_c"], current(new)),
                                 (9, None, 0.3, 0.3, DEFAULTS))

    def test_an_upgrade_from_one_difference_to_two(self):
        """As the first version of the settings left it: what was changed was changed for both, and nothing goes to the ITC because of it."""
        all_of_them = store_module.MIGRATIONS
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as name:
            folder = Path(name)
            with mock.patch.object(store_module, "MIGRATIONS", all_of_them[:4]), closing(Store(folder)) as old:
                for t, key, was, to in ((5, "narrow_c", 0.3, 0.9), (6, "jump_c", 5, 4), (7, "narrow_c", 0.9, 0.6)):
                    old.add_setting(t, key, was, to)
                old.db.execute("UPDATE device SET narrow_c = 0.6")
            with closing(Store(folder)) as new:
                self.assertEqual(current(new), replace(DEFAULTS, heat_diff_c=0.6, cool_diff_c=0.6, jump_c=4))
                self.assertEqual((new.active_device()["heat_diff_c"], new.active_device()["cool_diff_c"]), (0.6, 0.6))
                self.assertEqual([tuple(r) for r in new.all("SELECT t, key, old, new FROM setting_change ORDER BY t, key")],
                                 [(5, "cool_diff_c", 0.3, 0.9), (5, "heat_diff_c", 0.3, 0.9), (6, "jump_c", 5, 4), (7, "cool_diff_c", 0.9, 0.6), (7, "heat_diff_c", 0.9, 0.6)])


class OnItsWay(unittest.TestCase):
    """Each setting at both ends, with a programme running."""

    def test_the_band(self):
        for lo, hi, wants, gets in ((0, 40, 40, 40.0), (0, 40, 0, 0.0), (20, 21, 30, 21.0), (20, 21, 2, 20.0)):
            with self.subTest((lo, hi, wants)):
                v = Vessel(self)
                turn(v, band_lo_c=0, band_hi_c=40)
                v.go(("hold", wants, None), sure=True)
                turn(v, True, band_lo_c=lo, band_hi_c=hi)
                v.run(HOUR)
                self.assertEqual((v.unit.sp, v.now_run["state"]), (gets, "running"))

    def test_the_band_moves_under_a_hold_after_asking(self):
        v = Vessel(self)
        v.go(("hold", 18, 10), ("hold", 20, None))
        v.run(HOUR)
        with self.assertRaises(Refused) as said:
            turn(v, band_lo_c=25)
        self.assertEqual((said.exception.status, len(said.exception.more["asks"])), (409, 3))       # both steps, and the jump of the first
        self.assertEqual(current(v.store), DEFAULTS)
        turn(v, True, band_lo_c=25)
        v.run(HOUR)
        self.assertEqual((v.unit.sp, v.now_run["state"]), (25.0, "running"))
        self.assertRaisesRegex(Refused, "outside 25 to 35", v.page.save, {"name": "x", "steps": steps(("hold", 20, 1))})

    def test_a_limit_that_the_band_moves_past_the_set_point(self):
        v = Vessel(self, plant=Plant(beer_c=20.0, room_c=20.0, ferment_w=5.0, noise_c=0.03), sp=20.0)
        v.go(("high", 24, None))
        v.run(HOUR)
        turn(v, True, band_hi_c=17)
        v.run(20 * HOUR)
        self.assertEqual((v.diffs(), v.now_run["state"]), ((17.0, 15.0, 0.3), "running"))
        self.assertLess(v.unit.plant.beer_c, 17.6)

    def test_a_limit_waits_where_the_band_allows_no_step(self):
        rule = Limit("high", 21.0, band=(20.0, 35.0))
        self.assertEqual(rule.values(19.2, 18.0), Values(None, 15.0, 3.3))        # the guard still at 21.3
        self.assertEqual(rule.values(20.4, 18.0), Values(20.4, 15.0, 0.9))
        self.assertEqual(Limit("high", 18.0).values(17.5, 20.0), Values(17.5, 15.0, 0.8))      # the limit is now below the set point
        self.assertEqual(Limit("low", 15.0, band=(1.0, 16.0)).values(17.0, 18.5), Values(None, 3.8, 15.0))
        v = Vessel(self)
        v.go(("high", 21, None))
        v.run(HOUR)
        set_c = v.unit.sp
        turn(v, True, band_lo_c=20.5)
        v.unit.plant.beer_c = v.unit.plant.probe_c = 19.6
        v.run(10 * MIN)
        self.assertEqual((v.unit.sp, v.now_run["state"]), (set_c, "running"))

    def test_the_jump(self):
        for jump, by in ((1, 1.1), (5, 5.1), (10, 10.1)):
            with self.subTest(jump):
                v = Vessel(self)
                turn(v, jump_c=jump)
                with self.assertRaisesRegex(Refused, f"more than {jump} °C at once"):
                    v.go(("hold", 18 + by, None))
                v.go(("hold", 18 + jump, None))
                v.run(5 * MIN)
                self.assertEqual((v.unit.sp, v.now_run["state"]), (18.0 + jump, "running"))

    def test_a_smaller_jump_asks_about_the_programme_on_its_way(self):
        for sure in (True, False):
            v = Vessel(self)
            run = v.go(("hold", 18, 2), ("hold", 21, 2), ("hold", 19, None))
            v.run(HOUR)
            with self.assertRaises(Refused) as said:
                turn(v, jump_c=2)
            self.assertEqual(len(said.exception.more["asks"]), 1)                  # 18 to 21; 21 to 19 is not more than 2
            if sure:
                turn(v, True, jump_c=2)
            else:                                                                  # as if it had come in another way: it waits for the yes
                v.store.add_setting(1, "jump_c", 5, 2)
            v.run(2 * HOUR)
            self.assertEqual((v.now_run["state"], v.now_run["why"], v.unit.sp), ("running", "", 21.0) if sure else ("paused", "jump", 18.0))
            self.assertEqual(v.now_run["id"], run["id"])

    def test_a_slow_ramp_is_no_jump_however_small_that_is(self):
        """The longest interval and the smallest jump: 1.7 °C in 4 h."""
        v = Vessel(self)
        turn(v, jump_c=1)
        v.go(("ramp", 28, 24), ("hold", 28, None), start_c=18, every_min=240)
        v.run(26 * HOUR)
        sent = [c for _, c in v.set_points()]
        self.assertEqual((v.now_run["state"], sent[-1]), ("running", 28.0))
        self.assertLessEqual(max(b - a for a, b in zip([18.0, *sent], sent)), 1.01)
        self.assertLess(len(sent), 14)

    def test_catching_up_at_both_ends_and_never_by_a_jump(self):
        for rate, jump, every in ((0.1, 1, 10), (2, 1, 240), (2, 5, 240), (0.5, 5, 30)):
            with self.subTest((rate, jump, every)):
                v = Vessel(self)
                turn(v, slow_c_h=rate, jump_c=jump)
                v.go(("hold", 18, 1), ("hold", 24, None), sure=True, every_min=every)
                v.run(HOUR / 2, "kill")
                v.off(2 * HOUR)
                back, before = v.world.now(), len(v.driver.writes)
                v.run(30 * HOUR)
                sent = [(t - back, dps[106] / 10) for t, dps in v.driver.writes[before:] if 106 in dps]
                self.assertEqual(v.now_run["state"], "running")
                last = 18.0
                for t, c in sent:
                    self.assertLessEqual(c, 18 + rate * t / HOUR + 0.06)
                    self.assertLessEqual(c - last, jump + 0.01)
                    last = c
                self.assertAlmostEqual(last, min(24, 18 + rate * 30), delta=0.15)

    def test_the_link_gone_for_a_while_as_it_catches_up(self):
        """Shorter than counts as away, long enough for more than a jump at the fastest rate."""
        v = Vessel(self)
        turn(v, slow_c_h=2, jump_c=1, unattended_min=120)
        v.go(("ramp", 28, 2), start_c=18, every_min=10)
        v.run(MIN, "kill")
        v.off(3 * HOUR)
        v.run(HOUR)
        now, before = v.world.now(), v.unit.sp
        v.unit.faults.down = [(now, now + 100 * MIN)]
        v.run(110 * MIN)
        self.assertEqual((v.now_run["state"], len(v.events("run_catch_up"))), ("running", 1))
        sent = [before] + [dps[106] / 10 for t, dps in v.driver.writes if t > now and 106 in dps]
        self.assertGreater(len(sent), 2)
        self.assertLessEqual(max(b - a for a, b in zip(sent, sent[1:])), 1.01)

    def test_another_rate_while_it_catches_up_holds_from_then_on(self):
        for new in (2, 0.1):
            v = Vessel(self)
            v.go(("hold", 18, 1), ("hold", 24, None), sure=True, every_min=10)
            v.run(HOUR / 2, "kill")
            v.off(2 * HOUR)
            v.run(4 * HOUR)
            was = v.unit.sp
            self.assertAlmostEqual(was, 20, delta=0.2)
            turn(v, slow_c_h=new)
            v.run(5 * MIN)
            self.assertAlmostEqual(v.unit.sp, was, delta=0.25)                     # neither forward nor back
            v.run(HOUR)
            self.assertAlmostEqual(v.unit.sp, was + new, delta=0.35)

    def test_away_for_how_long(self):
        for allowed, away, slowly in ((5, 7, True), (15, 7, False), (120, 110, False), (120, 130, True)):
            with self.subTest((allowed, away)):
                v = Vessel(self)
                turn(v, unattended_min=allowed)
                v.go(("ramp", 23, 24), start_c=18)
                v.run(3 * HOUR, "kill")
                v.off(away * MIN)
                v.run(5 * MIN)
                self.assertEqual(len(v.events("run_catch_up")), int(slowly))

    def test_writes_that_fail(self):
        for most in (2, 5):
            v = Vessel(self)
            turn(v, failures=most)
            v.go(("ramp", 21, 24), start_c=18)
            v.run(2 * HOUR)
            v.unit.faults.ignore_writes = True
            sent = len(v.driver.writes)
            v.run(3 * HOUR)
            self.assertEqual((v.now_run["why"], len(v.driver.writes) - sent), ("failed", most))
            word = {2: "two", 5: "five"}[most]
            self.assertTrue(any(f"{word} writes" in text for _, text in Logbook(v.store, v.clock).check()))

    def test_each_difference_by_itself(self):
        v = Vessel(self)
        v.go(("hold", 18, 10), ("high", 21, 10), ("low", 17, 10), ("hold", 18, None))
        v.unit.hand_set(cd=1.4)                                                    # his own, at the ITC
        v.run(HOUR)
        turn(v, heat_diff_c=1.1)
        v.run(2 * MIN)
        self.assertEqual(v.diffs(), (18.0, 1.1, 1.4))                              # only the one that was changed
        turn(v, cool_diff_c=0.7)
        v.run(10 * MIN)
        self.assertEqual(v.diffs(), (18.0, 1.1, 0.7))
        v.run(10 * HOUR)
        self.assertEqual((v.now_run["step"], round(v.unit.sp + v.unit.cd, 1)), (1, 21.7))       # a limit high goes by the cooling one
        v.run(10 * HOUR)
        self.assertEqual((v.now_run["step"], round(v.unit.sp - v.unit.hd, 1)), (2, 15.9))       # a limit low by the heating one
        v.run(10 * HOUR)
        self.assertEqual((v.diffs(), v.now_run["state"]), ((18.0, 1.1, 0.7), "running"))

    def test_one_difference_that_the_itc_does_not_take(self):
        v = Vessel(self)
        v.go(("hold", 18, None))
        v.unit.hand_set(cd=1.4)
        v.run(HOUR)
        v.unit.faults.ignore_writes = True
        turn(v, heat_diff_c=0.9)
        v.run(90)
        self.assertGreater(v.now_run["failed"], 0)
        v.unit.faults.ignore_writes = False
        v.run(5 * MIN)
        self.assertEqual((v.diffs(), v.now_run["failed"]), ((18.0, 0.9, 1.4), 0))  # the other one is still his

    def test_the_band_there_and_back_does_not_wait_for_the_interval(self):
        """As on the sheet: what is pressed happens at once. Only the fridge's rest may hold it."""
        v = Vessel(self, plant=Plant(beer_c=18.0, room_c=18.0, noise_c=0.0), sp=15.0)
        v.go(("hold", 15, None), every_min=240)
        v.run(HOUR)
        turn(v, True, band_lo_c=16)
        v.run(2 * MIN)
        self.assertEqual(v.unit.sp, 16.0)
        turn(v, True, band_lo_c=1)
        v.run(7 * MIN)
        self.assertEqual(v.unit.sp, 15.0)
        n = len(v.driver.writes)
        v.run(HOUR)
        self.assertEqual(len(v.driver.writes), n)

    def test_the_band_does_not_hurry_a_ramp_for_long(self):
        v = Vessel(self)
        v.go(("ramp", 23, 24), start_c=18, every_min=60)
        v.run(3 * HOUR)
        turn(v, band_hi_c=30)
        v.run(6 * HOUR)
        sent = [h for h, _ in v.set_points()]
        self.assertLessEqual(sum(b - a < 0.97 for a, b in zip(sent, sent[1:])), 2)                 # the second only if the first fell into the very second of the change

    def test_the_normal_differences(self):
        v = Vessel(self)
        v.go(("hold", 18, 5), ("high", 21, 5), ("hold", 18, 5), ("hold", 19, None))
        v.run(HOUR)
        turn(v, heat_diff_c=2, cool_diff_c=2)
        v.run(2 * MIN)
        self.assertEqual(v.diffs(), (18.0, 2.0, 2.0))                              # a hold gets it at once
        n = len(v.driver.writes)
        v.run(HOUR)
        self.assertEqual(len(v.driver.writes), n)                                  # and once
        v.run(4 * HOUR)
        self.assertAlmostEqual(v.unit.sp + v.unit.cd, 23.0)                        # the guard of the limit
        turn(v, heat_diff_c=0.5, cool_diff_c=0.5)
        v.run(2 * MIN)
        self.assertAlmostEqual(v.unit.sp + v.unit.cd, 21.5)
        v.run(5 * HOUR)
        self.assertEqual(v.diffs(), (18.0, 0.5, 0.5))
        v.unit.hand_set(hd=1.2, cd=1.4)                                            # his own, at the ITC: left alone (FC41)
        v.run(5 * HOUR)
        self.assertEqual((v.diffs(), v.now_run["state"]), ((19.0, 1.2, 1.4), "running"))

    def test_a_difference_changed_with_nothing_running_goes_out_at_once_and_alone(self):
        v = Vessel(self)
        v.run(HOUR)
        self.assertEqual(v.driver.writes, [])
        turn(v, heat_diff_c=0.8)
        v.run(MIN)
        self.assertEqual((v.diffs(), [dps for _, dps in v.driver.writes]), ((18.0, 0.8, 0.3), [{117: 8}]))
        turn(v, heat_diff_c=0.3, cool_diff_c=1.1)
        v.run(MIN)
        self.assertEqual(v.diffs(), (18.0, 0.3, 1.1))
        v.unit.hand_set(sp=19.0, hd=0.9)                                           # his own, at the ITC: left alone
        turn(v, jump_c=4, failures=2)
        n = len(v.driver.writes)
        v.run(3 * HOUR)
        self.assertEqual((v.diffs(), len(v.driver.writes)), ((19.0, 0.9, 1.1), n))

    def test_the_same_while_it_is_paused(self):
        v = Vessel(self)
        run = v.go(("hold", 18, None))
        v.run(5 * MIN)
        v.page.pause(run["id"])
        turn(v, cool_diff_c=0.9)
        v.run(MIN)
        self.assertEqual(v.diffs(), (18.0, 0.3, 0.9))
        v.page.resume(run["id"], {"from": "place"})
        v.run(5 * MIN)
        self.assertEqual((v.diffs(), v.now_run["state"]), ((18.0, 0.3, 0.9), "running"))

    def test_not_over_what_a_limit_has_left_wide(self):
        v = Vessel(self)
        run = v.go(("high", 21, None))
        v.run(HOUR)
        v.page.stop(run["id"])
        was = v.diffs()
        turn(v, heat_diff_c=0.6, cool_diff_c=0.6)
        v.run(HOUR)
        self.assertEqual((v.diffs(), v.page.shown()["held_off"]), (was, ["heating"]))
        v.page.release()
        v.run(2 * MIN)
        self.assertEqual(v.diffs()[1:], (0.6, 0.6))

    def test_with_nothing_running_it_does_not_try_for_ever(self):
        v = Vessel(self)
        v.unit.faults.ignore_writes = True
        turn(v, heat_diff_c=0.8, cool_diff_c=0.8)
        v.run(3 * HOUR)
        self.assertLessEqual(len(v.driver.writes), 4)
        v.unit.faults.ignore_writes = False
        v.go(("hold", 18, None))
        v.run(2 * MIN)
        self.assertEqual(v.diffs(), (18.0, 0.8, 0.8))                              # the next programme brings it

    def test_with_nothing_running_the_fridge_rests_first(self):
        v = Vessel(self, plant=Plant(beer_c=20.5, room_c=18.0, noise_c=0.0), sp=18.0, cd=2.0)
        self.assertEqual(v.unit.output, "cooling")
        while v.unit.output == "cooling":                                          # until it stops by itself, at the set point
            v.run(MIN)
        v.unit.plant.beer_c = v.unit.plant.probe_c = 18.9
        v.store.db.execute("UPDATE device SET cool_diff_c = 2")
        turn(v, heat_diff_c=0.4, cool_diff_c=0.5)
        v.run(MIN)
        self.assertEqual((v.unit.hd, v.unit.cd), (0.4, 2.0))                       # what heats need not wait
        v.run(8 * MIN)
        self.assertEqual(v.unit.cd, 0.5)

    def test_a_setting_is_seen_within_seconds(self):
        v = Vessel(self)
        v.go(("hold", 18, None))
        v.run(5 * MIN)
        when = []
        v.at(v.world.now() - v.start + 70, lambda: when.append((v.world.now(), turn(v, heat_diff_c=0.7))))
        v.run(5 * MIN, pass_s=1.0)
        t = next(t for t, dps in v.driver.writes if 117 in dps)
        self.assertLessEqual(t - when[0][0], 4)

    def test_the_difference_is_not_touched_before_t3(self):
        v = Vessel(self, dp=MAP_ESPHOME)
        v.go(("hold", 18.5, None))
        turn(v, heat_diff_c=2, cool_diff_c=2)
        v.run(HOUR)
        self.assertEqual(({n for _, dps in v.driver.writes for n in dps}, v.now_run["state"]), ({106}, "running"))

    def test_back_to_full_control_with_it(self):
        v = Vessel(self)
        run = v.go(("high", 21, None))
        v.run(HOUR)
        v.page.stop(run["id"])
        turn(v, heat_diff_c=0.6, cool_diff_c=0.6)
        v.page.release()
        v.run(2 * MIN)
        self.assertEqual(v.diffs()[1:], (0.6, 0.6))

    def test_a_reading_every_hour_or_every_minute(self):
        v = Vessel(self)
        v.go(("ramp", 23, 24), start_c=18)
        turn(v, sample_min=60)
        v.run(6 * HOUR)
        self.assertLess(v.all("SELECT count(*) FROM sample WHERE every_s = 3600")[0][0], 8)
        self.assertAlmostEqual(v.unit.sp, 19.2, delta=0.2)                         # the programme does not mind
        turn(v, sample_min=1)
        v.run(HOUR)
        self.assertGreater(v.all("SELECT count(*) FROM sample WHERE every_s = 60")[0][0], 58)
        self.assertEqual(v.events("run_catch_up"), [])

    def test_a_change_at_the_moment_the_programme_moves_on(self):
        v = Vessel(self)
        v.go(("hold", 18, 2), ("hold", 21, None))
        v.run(HOUR)
        with mock.patch.object(Store, "change_run", lambda *_: False), self.assertRaisesRegex(Refused, "moved on"):
            turn(v, True, jump_c=2)
        self.assertEqual((current(v.store), v.all("SELECT * FROM setting_change")), (DEFAULTS, []))      # nothing half done


if __name__ == "__main__":
    unittest.main()
