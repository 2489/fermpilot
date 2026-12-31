"""Programmes at work in the logger, on the simulator, in every fault that the requirements name (FC-211 to 222, 233, 234, 239)."""

import contextlib
import json
import random
import unittest
from dataclasses import replace
from unittest import mock

from fermctl import sim
from fermctl.itc import MAP_ADRYCAPY, MAP_ESPHOME, MAP_SIMULATED, Itc
from fermctl.logbook import Logbook
from fermctl.logs import Refused
from fermctl.runner import Runner
from fermctl.runs import Runs
from fermctl.service import make_itc
from fermctl.sim import Behaviour, Faults, Plant, SimDriver
from tests.pi import Killed, Pi

MIN, HOUR = 60, 3600


def setUpModule():
    """Weeks of beer go by in here: a coarser step in the simulator, for the Pi's sake."""
    global fine
    fine, sim.DT = sim.DT, 15.0


def tearDownModule():
    sim.DT = fine


def steps(*what):
    return [{"kind": k, "c": c, "h": h} for k, c, h in what]


class Vessel(Pi):
    """A Pi with a programme on it, and the page's side of it."""

    def __init__(self, test, dp=MAP_SIMULATED, **unit):
        unit.setdefault("plant", Plant(beer_c=18.0, room_c=18.0, ferment_w=3.0, noise_c=0.03))
        super().__init__(test, **unit)
        self.driver = SimDriver(self.unit)
        self.make_itc = lambda device: Itc(self.driver, dp, self.clock)
        self.run(3 * MIN)

    @property
    def page(self) -> Runs:
        return Runs(self.store, Logbook(self.store, self.clock))

    def go(self, *what, at=None, sure=False, start_c=None, **settings) -> dict:
        p = self.page.save({"name": "Test", "steps": steps(*what), "start_c": start_c} | settings)
        return self.page.start({"programme": p["id"], "at": at, "sure": sure})["run"]

    @property
    def now_run(self) -> dict:
        return self.page.shown()["run"]

    def set_points(self) -> list[tuple[float, float]]:
        """Every set point sent: hours since the start, °C."""
        return [((t - self.start) / HOUR, dps[106] / 10) for t, dps in self.driver.writes if 106 in dps]

    def diffs(self):
        return self.unit.sp, self.unit.hd, self.unit.cd


class Ramps(unittest.TestCase):
    def test_a_ramp_and_a_hold(self):
        v = Vessel(self)
        v.go(("ramp", 21, 24), ("hold", 21, 10), start_c=18)
        v.run(35 * HOUR)
        sent = v.set_points()
        self.assertEqual(sent[-1][1], 21.0)
        self.assertLessEqual(len(sent), 30)                                    # one for each 0.1 °C at most
        for h, c in sent:
            self.assertLessEqual(abs(c - (18 + 3 * min(1, (h - 0.05) / 24))), 0.13, h)
        gaps = [b[0] - a[0] for a, b in zip(sent, sent[1:])]
        self.assertGreater(min(gaps), 0.49)                                    # 213: 30 min
        self.assertEqual({n for _, dps in v.driver.writes for n in dps}, {106})     # the differences are not touched
        self.assertEqual((v.now_run["state"], v.unit.sp), ("done", 21.0))
        self.assertAlmostEqual(v.unit.plant.beer_c, 21.0, delta=0.4)
        self.assertEqual([e["now"] for e in v.events("run_step")], ["hold"])

    def test_the_interval_is_the_authors(self):
        v = Vessel(self)
        v.go(("ramp", 23, 24), start_c=18, every_min=120)
        v.run(25 * HOUR)
        sent = [h for h, _ in v.set_points()]
        self.assertGreater(min(b - a for a, b in zip(sent[:-1], sent[1:-1])), 1.98)
        self.assertEqual(v.unit.sp, 23.0)                                      # the end is not cut short by it

    def test_down_too_and_steps_at_once(self):
        v = Vessel(self)
        v.go(("hold", 20, 6), ("ramp", 16, 24), ("hold", 13, 24))
        v.run(5 * HOUR)
        self.assertEqual(v.unit.sp, 20.0)
        v.run(26 * HOUR)
        self.assertAlmostEqual(v.unit.sp, 13, delta=0.01)
        v.run(24 * HOUR)
        self.assertEqual(v.now_run["state"], "done")

    def test_the_first_ramp_starts_from_the_beer_unless_told(self):
        v = Vessel(self, plant=Plant(beer_c=19.4, room_c=19.4), sp=18.0, cd=2.0)
        v.go(("ramp", 21, 24))
        v.run(5 * MIN)
        self.assertAlmostEqual(v.now_run["from_c"], 19.4, delta=0.11)

    def test_a_ramp_up_does_not_start_the_fridge(self):
        """Special mode: written with the beer a little above it, each new set point would. Design 2, step 5."""
        starts = []
        for guarded in (True, False):
            v = Vessel(self, plant=Plant(beer_c=18.0, room_c=19.0, ferment_w=11.0, noise_c=0.03), cd=0.5)
            v.go(("ramp", 23, 48), start_c=18)
            with contextlib.nullcontext() if guarded else mock.patch.object(Runner, "_wrong_way", staticmethod(lambda sp, reading: False)):
                v.run(48 * HOUR)
            starts.append(v.unit.starts["cooling"])
            self.assertAlmostEqual(v.unit.sp, 23, delta=0.7)
        self.assertLess(starts[0], starts[1])

    def test_it_never_waits_for_the_beer(self):
        v = Vessel(self, plant=Plant(beer_c=18.0, room_c=5.0, mat_w=1.0))      # a mat too weak
        v.go(("ramp", 21, 24), ("hold", 21, 5), start_c=18)
        v.run(29 * HOUR + 5 * MIN)
        self.assertEqual((v.now_run["state"], v.unit.sp), ("done", 21.0))
        self.assertLess(v.unit.plant.beer_c, 17)

    def test_the_target_is_kept_with_each_sample(self):
        v = Vessel(self)
        v.go(("ramp", 21, 24), ("high", 22, 5), start_c=18)
        v.run(30 * HOUR)
        rows = v.all("SELECT t, step, target_c FROM sample WHERE target_c IS NOT NULL ORDER BY t")
        self.assertEqual({r["step"] for r in rows}, {"ramp", "high"})
        for r in rows:
            h = (r["t"] - v.start) / HOUR - 0.05
            self.assertAlmostEqual(r["target_c"], 18 + 3 * h / 24 if h < 24 else 22, delta=0.02)
        self.assertGreater(len(rows), 28.9 * 60)
        v.run(HOUR)
        self.assertIsNone(v.all("SELECT target_c FROM sample ORDER BY id DESC LIMIT 1")[0][0])


class TheFridgeRests(unittest.TestCase):
    """R2: after a write the ITC does not keep its compressor delay (T5, 2026-12-29), so the Pi does."""

    warm = dict(beer_c=20.0, room_c=20.0, ferment_w=3.0, noise_c=0.0)

    def rests(self, v) -> list[float]:
        """Minutes the fridge was off, each time that it came on again."""
        out, off = [], None
        for e in v.unit.events:
            if e.what == "cooling" and off is not None:
                out.append((e.t - off) / MIN)
            off = None if e.what == "cooling" else e.t if off is None else off
        return out

    def until_it_stops(self, v) -> None:
        v.run(2 * MIN)
        while v.unit.output == "cooling":
            v.run(MIN)

    def cooled(self, **unit):
        """A beer brought from 20 to 18 °C: the fridge has stopped this minute."""
        v = Vessel(self, plant=Plant(**self.warm), sp=20.0, **unit)
        v.go(("hold", 18, None))
        self.until_it_stops(v)
        self.assertEqual(len(v.unit.events), 2)
        return v

    def colder(self, v, c=17):
        run = v.now_run
        v.page.change(run["id"], {"step": 0, "step_t0": run["step_t0"], "present": {"kind": "hold", "c": c, "ends": None}, "later": [], "sure": True})

    def test_a_colder_step_right_after_it_stopped(self):
        for rest in (None, 3, 15):
            with self.subTest(rest):
                v = self.cooled()
                if rest:
                    v.page.set({"values": {"rest_min": rest}})
                before = len(v.now_run["commands"])
                self.colder(v)
                v.run(2 * MIN)
                self.assertEqual((v.unit.sp, v.unit.output), (18.0, "off"))
                waiting = v.now_run["commands"][0]
                self.assertEqual((waiting["state"], waiting["set_c"]), ("unsent", 17.0))
                self.assertIn(f"rests for {rest or 5} min", waiting["why"])
                v.run(20 * MIN)
                self.assertEqual(v.unit.sp, 17.0)
                self.assertTrue((rest or 5) <= self.rests(v)[0] <= (rest or 5) + 3, self.rests(v))
                self.assertEqual([c["state"] for c in v.now_run["commands"][:-before]], ["ok", "unsent", "ok"])      # taken, one line, not one a minute

    def test_without_it_the_fridge_would_start_at_once(self):
        v = self.cooled()
        with mock.patch.object(Runner, "_may", lambda *_: True):
            self.colder(v)
            v.run(5 * MIN)
        self.assertLess(self.rests(v)[0], 3)

    def test_what_starts_no_fridge_does_not_wait(self):
        v = self.cooled()
        self.colder(v, 19)
        v.run(MIN)
        self.assertEqual((v.unit.sp, v.unit.output), (19.0, "heating"))

    def test_a_fridge_that_runs_may_go_on(self):
        v = Vessel(self, plant=Plant(**self.warm), sp=20.0)
        v.go(("hold", 18, None))
        v.run(5 * MIN)
        self.assertEqual(v.unit.output, "cooling")
        self.colder(v)
        v.run(MIN)
        self.assertEqual((v.unit.sp, len(v.unit.events)), (17.0, 1))

    def test_killed_and_started_again_it_still_knows(self):
        v = self.cooled()
        self.colder(v)
        for _ in range(3):
            v.run(50, "kill")
        self.assertEqual(v.unit.sp, 18.0)
        v.run(10 * MIN)
        self.assertEqual(v.unit.sp, 17.0)
        self.assertTrue(5 <= self.rests(v)[0] <= 8, self.rests(v))

    def test_a_long_rest_is_not_begun_again_by_a_restart(self):
        v = self.cooled()
        v.run(20 * MIN)
        self.colder(v)
        v.run(MIN)
        self.assertEqual(v.unit.sp, 17.0)

    def test_a_time_without_readings_counts_as_none(self):
        """It may have run meanwhile, up to the last second."""
        v = self.cooled()
        v.run(20 * MIN)
        now = v.world.now()
        v.unit.faults.down = [(now, now + 5 * MIN)]
        self.colder(v)
        v.run(8 * MIN)
        self.assertEqual(v.unit.sp, 18.0)
        v.run(5 * MIN)
        self.assertEqual(v.unit.sp, 17.0)

    def test_it_stops_between_the_look_and_the_write(self):
        v = Vessel(self, plant=Plant(**self.warm), sp=20.0)
        v.go(("hold", 18, None))
        v.run(5 * MIN)
        self.assertEqual(v.unit.output, "cooling")
        real, once = Itc.write, []

        def write(itc, *args, **kw):
            if not once:
                once.append(v.unit._switch("off"))
                v.unit._chase = None
                v.unit.plant.beer_c = v.unit.plant.probe_c = 18.0
            return real(itc, *args, **kw)
        self.colder(v)
        with mock.patch.object(Itc, "write", write):
            v.run(3 * MIN)
            self.assertEqual((v.unit.sp, v.now_run["state"]), (18.0, "running"))
            v.run(10 * MIN)
        self.assertEqual((v.unit.sp, v.now_run["state"]), (17.0, "running"))
        self.assertGreaterEqual(self.rests(v)[0], 5)

    def test_back_to_full_control_waits_too(self):
        v = self.cooled()
        run = v.now_run
        v.page.stop(run["id"])
        v.unit.hand_set(hd=15.0, cd=15.0)            # as a limit low leaves it, and the beer warmer by now
        v.unit.plant.beer_c = v.unit.plant.probe_c = 18.6
        v.run(MIN)
        v.page.release()
        v.run(2 * MIN)
        self.assertEqual((v.page.shown()["release"]["state"], v.unit.hd), ("asked", 15.0))
        v.run(10 * MIN)
        self.assertEqual((v.page.shown()["release"]["state"], v.unit.hd), ("ok", 0.3))

    def test_a_ramp_down_for_a_day(self):
        """With a noisy probe, and a write for every 0.1 °C."""
        v = Vessel(self, plant=Plant(beer_c=20.0, room_c=22.0, ferment_w=8.0, noise_c=0.03), sp=20.0)
        v.go(("ramp", 15, 24), ("hold", 15, 6), start_c=20, every_min=10)
        soon = []
        real = v.driver.write

        def write(dps):
            was, off = v.unit.output, v.unit._cool_off_at
            real(dps)
            if was != "cooling" and v.unit.output == "cooling" and v.world.now() - off < 5 * MIN:
                soon.append(v.world.now() - off)
        v.driver.write = write
        v.run(30 * HOUR)
        self.assertEqual((v.unit.sp, v.now_run["state"], soon), (15.0, "done", []))


class WhatIsPressedHappensAtOnce(unittest.TestCase):
    """The author, 2026-12-29: back from 23.1 to 23.0 °C, with the beer just below, and nothing happened for minutes."""

    def vessel(self, beer, sp=23.1, **unit):
        return Vessel(self, plant=Plant(beer_c=beer, room_c=beer, mat_w=0.0, noise_c=0.0), sp=sp, **unit)

    def to(self, v, c, kind="hold", ends=None):
        r = v.now_run
        v.page.change(r["id"], {"step": r["step"], "step_t0": r["step_t0"], "present": {"kind": kind, "c": c, "ends": ends}, "later": [], "sure": True})

    def test_a_small_change_with_the_beer_just_beside_it(self):
        for was, new, beer in ((23.1, 23.0, 22.8), (23.1, 23.0, 22.9), (23.0, 23.1, 23.2)):
            for hd in (0.3, 1.0):                      # the mat on already, or not
                with self.subTest((was, new, beer, hd)):
                    v = self.vessel(beer, was, hd=hd, cd=hd)
                    v.go(("hold", was, None))
                    v.run(10 * MIN)
                    self.to(v, new)
                    v.run(30)
                    self.assertEqual((v.unit.sp, v.now_run["waiting"]), (new, False))

    def test_the_small_steps_of_a_ramp_still_wait_and_say_so(self):
        v = self.vessel(23.25, 23.0, cd=0.5)
        v.go(("ramp", 24, 24), start_c=23)
        v.run(3 * HOUR)
        r = v.now_run
        self.assertEqual((v.unit.sp, r["waiting"], r["commands"][0]["state"]), (23.0, True, "unsent"))
        self.assertEqual(r["commands"][0]["set_c"], 23.1)
        self.assertIn("the beer is a little above it, so the fridge would start", r["commands"][0]["why"])
        self.assertEqual(sum(c["state"] == "unsent" for c in r["commands"]), 1)
        v.run(3 * HOUR)                                # the ramp has come up to the beer
        r = v.now_run
        self.assertGreaterEqual(v.unit.sp, 23.2)
        self.assertEqual((r["waiting"], r["commands"][0]["state"]), (False, "ok"))

    def test_what_runs_already_is_no_reason_to_wait(self):
        v = self.vessel(22.8, 23.1)
        v.go(("ramp", 22, 24), start_c=23.1)
        v.run(10 * MIN)
        self.assertEqual(v.unit.output, "heating")
        v.run(4 * HOUR)
        self.assertLessEqual(v.unit.sp, 23.0)

    def test_a_wait_that_has_come_to_nothing(self):
        v = self.vessel(23.25, 23.0, cd=0.5)
        v.go(("ramp", 24, 24), start_c=23)
        v.run(3 * HOUR)
        self.assertTrue(v.now_run["waiting"])
        self.to(v, 23.0)
        v.run(MIN)
        r = v.now_run
        self.assertEqual((v.unit.sp, r["waiting"]), (23.0, False))


class Limits(unittest.TestCase):
    warm = dict(beer_c=18.0, room_c=20.0, ferment_w=9.0, noise_c=0.05)

    def test_a_limit_high_a_ramp_and_a_hold_in_one_programme(self):
        """What the run on a vessel of water will be, whatever the unit turns out to be like."""
        for unit in (Behaviour(), Behaviour(special_mode=False), Behaviour(chase_skips_delay=True), Behaviour(many_dps=False), Behaviour(dp_layout="adrycapy")):
            with self.subTest(unit):
                dp = replace(MAP_ADRYCAPY, diffs_confirmed=True) if unit.dp_layout == "adrycapy" else MAP_SIMULATED
                v = Vessel(self, dp, plant=Plant(**self.warm), behaviour=unit)
                v.go(("high", 21, 60), ("ramp", 18, 24), ("hold", 18, 12))
                before = v.unit.on_s["heating"]
                top = 0
                for _ in range(59):
                    v.run(HOUR)
                    top = max(top, v.unit.plant.beer_c)
                self.assertLess(v.unit.on_s["heating"] - before, 15 * MIN)     # never heats
                self.assertGreater(top, 20.5)                                  # the beer got there by itself
                self.assertLess(top, 21.6)                                     # and was held
                self.assertEqual(v.unit.hd, 15.0)
                v.run(2 * HOUR)
                run, beer = v.now_run, v.unit.plant.beer_c
                self.assertEqual((run["step"], v.unit.hd, v.unit.cd), (1, 0.3, 0.3))
                self.assertAlmostEqual(run["from_c"], beer, delta=0.5)         # 239
                self.assertAlmostEqual(v.unit.sp, run["from_c"], delta=0.35)
                v.run(36 * HOUR)
                self.assertEqual((v.now_run["state"], v.diffs()), ("done", (18.0, 0.3, 0.3)))
                self.assertAlmostEqual(v.unit.plant.beer_c, 18.0, delta=0.5)

    def test_a_limit_low_is_the_mirror_image(self):
        v = Vessel(self, plant=Plant(beer_c=20.0, room_c=8.0, noise_c=0.05), sp=20.0)
        cooled = v.unit.on_s["cooling"]
        v.go(("low", 17, 90))
        low = 99
        for _ in range(80):
            v.run(HOUR)
            low = min(low, v.unit.plant.beer_c)
        self.assertLess(v.unit.on_s["cooling"] - cooled, 15 * MIN)
        self.assertGreater(low, 16.3)
        self.assertLess(low, 17.2)
        self.assertGreater(v.unit.on_s["heating"], HOUR)

    def test_the_ramp_starts_where_the_beer_is_not_at_the_limit(self):
        v = Vessel(self, plant=Plant(beer_c=18.0, room_c=18.0))
        v.go(("high", 24, 5), ("ramp", 20, 24))
        v.run(5 * HOUR + 10 * MIN)
        self.assertAlmostEqual(v.now_run["from_c"], 18.0, delta=0.2)
        self.assertLessEqual(v.unit.sp, 18.3)
        self.assertEqual((v.unit.hd, v.unit.cd), (0.3, 0.3))

    def test_beer_that_has_cooled_far_below_a_limit_is_no_jump(self):
        v = Vessel(self, plant=Plant(beer_c=21.0, room_c=2.0, beer_air_w_k=9), sp=21.0)
        v.go(("high", 21, 90), ("ramp", 12, 24))
        v.run(90 * HOUR + 10 * MIN)
        self.assertEqual(v.now_run["state"], "running")
        self.assertLess(v.unit.sp, 15.5)                                       # more than 5 °C below 21, and nobody had to be asked

    def test_ending_leaves_the_itc_as_it_is_and_says_so(self):
        for how in ("end", "stop", "pause"):
            with self.subTest(how):
                v = Vessel(self, plant=Plant(**self.warm))
                run = v.go(("high", 21, 10))
                v.run(9 * HOUR if how != "end" else 11 * HOUR)
                getattr(v.page, how, lambda _: None)(run["id"])
                left = v.diffs()
                self.assertEqual(left[1], 15.0)
                sent = len(v.driver.writes)
                v.run(3 * HOUR)
                self.assertEqual((v.diffs(), len(v.driver.writes)), (left, sent))
                self.assertEqual(v.page.shown()["held_off"], ["heating"])
                v.page.release()                                               # 215: the button
                v.run(3 * MIN)
                self.assertEqual((v.unit.hd, v.unit.cd), (0.3, 0.3))
                self.assertAlmostEqual(v.unit.sp, v.unit.plant.beer_c, delta=0.3)
                self.assertEqual((v.page.shown()["held_off"], v.page.shown()["release"]["state"]), ([], "ok"))

    def test_the_button_is_not_obeyed_hours_later(self):
        v = Vessel(self)
        run = v.go(("high", 21, 10))
        v.run(HOUR)
        v.page.stop(run["id"])
        v.page.release()
        v.off(2 * HOUR)
        v.run(10 * MIN)
        self.assertEqual((v.unit.hd, v.page.shown()["held_off"]), (15.0, ["heating"]))

    def test_the_next_programme_narrows_what_the_last_one_left_wide(self):
        v = Vessel(self)
        run = v.go(("high", 21, 10))
        v.run(HOUR)
        v.page.stop(run["id"])
        v.go(("hold", 19, 10))
        v.run(5 * MIN)
        self.assertEqual(v.diffs(), (19.0, 0.3, 0.3))

    def test_no_limits_before_t3(self):
        v = Vessel(self, MAP_ESPHOME)
        with self.assertRaisesRegex(Refused, "T3"):
            v.go(("hold", 18, 5), ("high", 21, 10))
        v.go(("ramp", 20, 10), start_c=18)                                     # the rest works without
        v.run(11 * HOUR)
        self.assertEqual(v.diffs(), (20.0, 0.3, 0.3))


class Hands(unittest.TestCase):
    def test_a_set_point_changed_by_hand_pauses_and_stays(self):
        v = Vessel(self)
        run = v.go(("ramp", 21, 24), start_c=18)
        v.at(5 * HOUR, lambda: v.unit.hand_set(sp=16.5))
        v.run(8 * HOUR)
        run = v.now_run
        self.assertEqual((run["state"], run["why"], run["detail"]["set_c"], v.unit.sp), ("paused", "by_hand", 16.5, 16.5))
        self.assertAlmostEqual(run["detail"]["was"]["set_c"], 18.6, delta=0.11)
        self.assertLess(run["paused_t"] - v.start, 5 * HOUR + 4 * MIN)
        self.assertNotIn(16.5, [c for _, c in v.set_points()])

    def test_resumed_from_where_it_was_or_by_the_clock(self):
        for how, wanted in (("place", 18.6), ("clock", 20.0)):
            with self.subTest(how):
                v = Vessel(self)
                run = v.go(("ramp", 21, 24), ("hold", 21, None), start_c=18)
                v.at(5 * HOUR, lambda: v.unit.hand_set(sp=17.0))
                v.run(16 * HOUR)
                self.assertAlmostEqual(v.now_run["resume"][how][1], wanted, delta=0.11)      # said before it is pressed
                v.page.resume(run["id"], {"from": how})
                v.run(3 * MIN)
                self.assertAlmostEqual(v.unit.sp, wanted, delta=0.11)
                v.run(24 * HOUR)
                self.assertEqual((v.unit.sp, v.now_run["state"]), (21.0, "running"))

    def test_in_a_limit_the_differences_count_too(self):
        v = Vessel(self)
        v.go(("high", 21, 24))
        v.at(5 * HOUR, lambda: v.unit.hand_set(hd=1.0))
        v.run(8 * HOUR)
        self.assertEqual((v.now_run["why"], v.unit.hd), ("by_hand", 1.0))

    def test_in_full_control_the_differences_are_the_authors(self):
        v = Vessel(self)
        v.go(("ramp", 21, 24), start_c=18)
        v.at(5 * HOUR, lambda: v.unit.hand_set(hd=0.5, cd=0.7))
        v.run(25 * HOUR)
        self.assertEqual((v.now_run["state"], v.diffs()), ("done", (21.0, 0.5, 0.7)))

    def test_a_change_in_the_second_before_a_write_is_not_written_over(self):
        v = Vessel(self)
        v.go(("ramp", 21, 24), start_c=18)
        v.run(HOUR + 20 * MIN)
        real, armed = v.driver.status, [False]
        def status():
            if armed[0]:                                                       # between the sample and the look before the write
                armed[0] = False
                v.unit.hand_set(sp=15.0)
            answer = real()
            armed[0] = v.unit.sp != 15.0 and v.world.now() > v.start + 2 * HOUR
            return answer
        v.driver.status = status
        v.run(3 * HOUR)
        self.assertEqual((v.unit.sp, v.now_run["why"]), (15.0, "by_hand"))

    def test_factory_settings_for_a_moment_are_no_hand(self):
        """T6: some units are said to show them right after power-up."""
        v = Vessel(self, behaviour=Behaviour(factory_s=50, boot_s=5))
        v.go(("ramp", 21, 24), start_c=18)
        def cut():
            v.unit.power(False)
            v.unit.power(True)
        for h in (3, 6, 9):
            v.at(h * HOUR + 50, cut)
        v.run(25 * HOUR)
        self.assertEqual((v.now_run["state"], v.unit.sp), ("done", 21.0))

    def test_pause_skip_and_stop(self):
        v = Vessel(self)
        run = v.go(("hold", 19, 24), ("ramp", 21, 24), ("hold", 16, None))
        v.run(HOUR)
        v.page.pause(run["id"])
        sent = len(v.driver.writes)
        v.run(48 * HOUR)
        self.assertEqual((len(v.driver.writes), v.unit.sp), (sent, 19.0))
        v.page.skip(run["id"], {"to": 1})                                      # out of the pause, into the ramp, from the set point there is
        v.run(3 * MIN)
        self.assertEqual((v.now_run["step"], v.now_run["from_c"], v.unit.sp), (1, 19.0, 19.0))
        v.run(12 * HOUR)
        self.assertAlmostEqual(v.unit.sp, 20.0, delta=0.11)
        v.page.skip(run["id"], {"to": 2})
        v.run(MIN)
        self.assertEqual(v.unit.sp, 16.0)                                      # at once, not at the next interval
        v.page.stop(run["id"])
        v.run(HOUR)
        self.assertEqual((v.now_run["state"], v.unit.sp), ("stopped", 16.0))
        self.assertRaises(Refused, v.page.resume, run["id"], {"from": "clock"})

    def test_the_logger_acts_on_the_page_within_seconds(self):
        v = Vessel(self)
        v.store.set_interval(v.device, 3600)
        v.run(MIN)
        t = v.world.now()
        v.at(t - v.start + 10 * MIN, lambda: v.go(("hold", 19, None)))
        v.run(12 * MIN)
        self.assertLess(v.driver.writes[0][0] - t, 10 * MIN + 40)


class Changes(unittest.TestCase):
    """What is to come, changed while it runs: the author decides on the spot."""

    def change(self, v, later=None, sure=False, **present):
        """As the page does it: what is not said stays. left: hours from now, instead of the end as a time."""
        r = v.now_run
        i, end = r["step"], r["begins"][r["step"] + 1]
        now = r["paused_t"] or max(int(v.clock.now()), r["step_t0"])
        if "left" in present:
            left = present.pop("left")
            present["ends"] = None if left is None else round(now + left * HOUR)
        body = {"step": i, "step_t0": r["step_t0"], "present": {"kind": r["steps"][i]["kind"], "c": r["steps"][i]["c"], "ends": end} | present,
                "later": r["steps"][i + 1:] if later is None else steps(*later), "sure": sure}
        return v.page.change(r["id"], body)["run"]

    def shape(self, v):
        return [(s["kind"], s["c"], s["h"]) for s in v.now_run["steps"]]

    def test_only_what_comes_later(self):
        v = Vessel(self)
        v.go(("hold", 19, 10), ("hold", 21, None))
        v.run(4 * HOUR)
        sent = len(v.driver.writes)
        self.change(v, [("ramp", 20, 10), ("high", 22, None)])
        v.run(5 * HOUR)
        self.assertEqual((len(v.driver.writes), v.now_run["step"], v.unit.sp), (sent, 0, 19.0))      # nothing written, and it began when it was going to
        self.assertEqual(self.shape(v), [("hold", 19, 10), ("ramp", 20, 10), ("high", 22, None)])
        v.run(13 * HOUR)
        self.assertEqual((v.now_run["step"], v.unit.hd), (2, 15.0))

    def test_the_present_step_longer_or_shorter(self):
        v = Vessel(self)
        v.go(("hold", 19, 10), ("hold", 21, None))
        v.run(8 * HOUR)
        sent = len(v.driver.writes)
        self.change(v, left=10)
        v.run(8 * HOUR)
        self.assertEqual((v.now_run["step"], len(v.driver.writes)), (0, sent))
        self.change(v, left=0.5)
        v.run(40 * MIN)
        self.assertEqual((v.now_run["step"], v.unit.sp), (1, 21.0))
        self.assertAlmostEqual(self.shape(v)[0][2], 16.5, delta=0.1)

    def test_the_present_step_ends_now(self):
        v = Vessel(self)
        v.go(("ramp", 23, 48), ("hold", 23, None), start_c=18)
        v.run(24 * HOUR)
        self.change(v, [("high", 22, 10), ("hold", 20, None)], left=0)
        v.run(2 * MIN)
        r = v.now_run
        self.assertEqual((r["step"], v.unit.hd), (1, 15.0))
        self.assertAlmostEqual(r["steps"][0]["c"], 20.5, delta=0.11)                                 # the ramp only came that far
        self.assertAlmostEqual(r["steps"][0]["h"], 24, delta=0.1)

    def test_a_ramp_out_of_a_hold_and_another_out_of_the_ramp(self):
        v = Vessel(self)
        v.go(("hold", 19, 100), ("hold", 15, None))
        v.run(10 * HOUR)
        self.change(v, [], kind="ramp", c=21, left=20)
        v.run(10 * HOUR)
        self.assertEqual((v.now_run["step"], v.now_run["from_c"]), (1, 19.0))
        self.assertAlmostEqual(v.unit.sp, 20.0, delta=0.11)
        before = v.unit.sp
        self.change(v, [("hold", 21, None)], left=30)                                                # slower from here on: no jump
        v.run(2 * MIN)
        self.assertEqual((v.now_run["step"], v.now_run["from_c"], v.unit.sp), (2, before, before))
        v.run(31 * HOUR)
        self.assertEqual((v.unit.sp, [s[0] for s in self.shape(v)]), (21.0, ["hold", "ramp", "ramp", "hold"]))
        for (_, a), (_, b) in zip(v.set_points()[1:], v.set_points()[2:]):
            self.assertLessEqual(abs(a - b), 0.21)

    def test_a_cold_crash_on_the_spot(self):
        """A Temp Limit High far below what the fridge can do: it runs on and on, and the mat never."""
        v = Vessel(self, plant=Plant(beer_c=20.0, room_c=19.0, fridge_w=17.0, noise_c=0.05), sp=20.0)
        v.go(("hold", 20, 100), ("ramp", 22, 24))
        v.run(5 * HOUR)
        with self.assertRaises(Refused) as said:
            self.change(v, [], kind="high", c=2, left=None)
        self.assertEqual(len(said.exception.more["jumps"]), 1)
        self.assertEqual(v.now_run["step"], 0)
        self.change(v, [], kind="high", c=2, left=None, sure=True)
        heated = v.unit.on_s["heating"]
        v.run(120 * HOUR)
        self.assertEqual((v.unit.on_s["heating"], v.diffs(), v.now_run["state"]), (heated, (2.0, 15.0, 0.3), "running"))
        self.assertGreater(v.unit.plant.beer_c, 2.5)
        self.assertLess(v.unit.plant.beer_c, 10)
        self.assertEqual(v.unit.output, "cooling")
        self.change(v, [("hold", 18, None)], kind="ramp", c=18, left=24)                             # and warm again, from where the beer is
        v.run(2 * MIN)
        self.assertAlmostEqual(v.unit.sp, v.unit.plant.beer_c, delta=0.6)
        v.run(26 * HOUR)
        self.assertEqual(v.diffs(), (18.0, 0.3, 0.3))

    def test_while_it_is_paused(self):
        v = Vessel(self)
        run = v.go(("hold", 19, 10), ("hold", 21, None))
        v.run(4 * HOUR)
        v.page.pause(run["id"])
        v.run(5 * HOUR)
        sent = len(v.driver.writes)
        self.change(v, [("hold", 18, None)], c=20, left=6)
        v.run(3 * HOUR)
        self.assertEqual((v.now_run["state"], len(v.driver.writes)), ("paused", sent))
        v.page.resume(run["id"], {"from": "place"})
        v.run(5 * HOUR)
        self.assertEqual((v.now_run["step"], v.unit.sp), (1, 20.0))
        v.run(2 * HOUR)
        self.assertEqual((v.now_run["step"], v.unit.sp), (2, 18.0))

    def test_before_it_has_started(self):
        v = Vessel(self)
        at = int(v.world.now()) + 5 * HOUR
        v.go(("ramp", 21, 24), at=at, start_c=18)
        self.change(v, [("hold", 20, None)], c=20)
        r = v.now_run
        self.assertEqual((r["step"], r["step_t0"], r["start_c"], v.driver.writes), (0, at, 18.0, []))
        v.run(18 * HOUR)
        self.assertAlmostEqual(v.unit.sp, 19.05, delta=0.12)

    def test_one_that_has_moved_on_is_not_changed(self):
        v = Vessel(self)
        r = v.go(("hold", 19, 1), ("hold", 20, 5), ("hold", 19, None))
        body = {"step": 0, "step_t0": r["step_t0"], "present": {"kind": "hold", "c": 19, "ends": None}, "later": []}
        v.run(2 * HOUR)
        with self.assertRaises(Refused) as said:
            v.page.change(r["id"], body)
        self.assertTrue(said.exception.more["moved"])
        self.assertEqual(len(v.now_run["steps"]), 3)

    def test_what_cannot_be(self):
        v = Vessel(self)
        r = v.go(("hold", 19, 10), ("hold", 20, None))
        v.run(5 * HOUR)
        was = v.now_run["steps"]
        for later, more in (([], {"left": 0}), (None, {"left": -3}), (None, {"left": None}), ([("hold", 60, None)], {}), ([("ramp", 20, None)], {}), (None, {"c": 0}),
                            (None, {"kind": "rise"}), (None, {"ends": "x"}), (None, {"ends": True})):
            with self.subTest(later=later, more=more):
                self.assertRaises(Refused, self.change, v, later, **more)
        with self.assertRaisesRegex(Refused, "Step 2"):
            self.change(v, [("hold", 60, None)])
        self.assertRaises(Refused, v.page.change, r["id"], {})
        self.assertEqual((v.now_run["steps"], v.now_run["step"]), (was, 0))

    def test_a_jump_confirmed_once_is_not_asked_about_again(self):
        v = Vessel(self)
        v.go(("hold", 18, 5), ("hold", 4, None), sure=True)
        v.run(HOUR)
        self.change(v, left=2)
        with self.assertRaises(Refused):
            self.change(v, [("hold", 4, 5), ("hold", 15, None)])
        self.change(v, [("hold", 4, 5), ("hold", 15, None)], sure=True)
        v.run(9 * HOUR)
        self.assertEqual((v.now_run["state"], v.unit.sp), ("running", 15.0))

    def test_no_limit_comes_in_by_this_door_before_t3(self):
        v = Vessel(self, MAP_ESPHOME)
        v.go(("hold", 19, None))
        v.run(HOUR)
        self.assertRaisesRegex(Refused, "T3", self.change, v, [], kind="high", c=18, left=None)

    def test_the_run_keeps_what_really_happened(self):
        v = Vessel(self)
        run = v.go(("hold", 19, 24), ("ramp", 21, 24), ("hold", 16, None))
        v.run(6 * HOUR)
        v.page.skip(run["id"], {"to": 1})
        v.run(12 * HOUR)
        v.page.stop(run["id"])
        ran = v.now_run["ran"]
        self.assertEqual([s["kind"] for s in ran], ["hold", "ramp"])
        self.assertAlmostEqual(ran[0]["h"], 6, delta=0.02)
        self.assertAlmostEqual(ran[1]["h"], 12, delta=0.02)
        self.assertAlmostEqual(ran[1]["c"], 20.0, delta=0.11)
        v.page.save({"name": "as it was", "start_c": None, "steps": ran})
        [event] = v.events("run_skip")
        self.assertEqual((len(event["was"]), len(event["now"])), (3, 3))

    def test_a_power_cut_right_after_a_change(self):
        v = Vessel(self)
        v.go(("hold", 18, 100))
        v.run(5 * HOUR)
        self.change(v, [("hold", 23, None)], left=1)
        v.off(3 * HOUR)
        v.run(10 * MIN)
        self.assertLess(v.unit.sp, 18.3)                                                             # nobody was there when it fell due: slowly
        v.run(12 * HOUR)
        self.assertEqual(v.unit.sp, 23.0)


class Failures(unittest.TestCase):
    def test_three_writes_not_taken_pause_and_alarm(self):
        v = Vessel(self)
        run = v.go(("ramp", 21, 24), start_c=18)
        v.run(2 * HOUR)
        v.unit.faults.ignore_writes = True
        sent = len(v.driver.writes)
        v.run(3 * HOUR)
        self.assertEqual((v.now_run["state"], v.now_run["why"], len(v.driver.writes) - sent), ("paused", "failed", 3))
        self.assertTrue(any(not good and "three writes" in text for good, text in Logbook(v.store, v.clock).check()))
        v.unit.faults.ignore_writes = False
        v.page.resume(run["id"], {"from": "clock"})
        v.run(20 * HOUR)
        self.assertEqual((v.unit.sp, v.now_run["state"]), (21.0, "done"))

    def test_the_count_survives_a_crash(self):
        v = Vessel(self)
        v.go(("ramp", 21, 24), start_c=18)
        v.run(2 * HOUR)
        v.unit.faults.ignore_writes = True
        sent = len(v.driver.writes)
        for _ in range(60):
            v.run(4 * MIN, "kill")
        self.assertEqual((v.now_run["why"], len(v.driver.writes) - sent), ("failed", 3))

    def test_lost_answers(self):
        v = Vessel(self, faults=Faults(lose_reply=0.3))
        v.go(("high", 19, 24), ("ramp", 21, 24), ("hold", 20, 5))
        v.run(54 * HOUR)
        self.assertEqual((v.now_run["state"], v.diffs()), ("done", (20.0, 0.3, 0.3)))

    def test_a_library_that_stumbles_over_a_write(self):
        v = Vessel(self)
        v.go(("ramp", 21, 24), start_c=18)
        v.run(2 * HOUR)
        def broken(dps):
            raise TypeError("garbled")
        v.driver.write = broken
        v.run(3 * HOUR)
        self.assertEqual((v.now_run["why"], len(v.events("error"))), ("failed", 0))

    def test_the_link_gone_for_a_night(self):
        v = Vessel(self)
        v.go(("ramp", 24, 24), ("hold", 24, None), start_c=18)
        a, z = v.start + 4 * HOUR, v.start + 16 * HOUR
        v.unit.faults.down = [(a, z)]
        v.run(40 * HOUR)
        self.assertEqual((v.unit.sp, v.now_run["state"]), (24.0, "running"))
        self.slowly(v, 16)

    def test_the_link_gone_for_ten_minutes_changes_nothing(self):
        v = Vessel(self)
        v.go(("ramp", 21, 24), start_c=18)
        v.unit.faults.down = [(v.start + 4 * HOUR, v.start + 4 * HOUR + 10 * MIN)]
        v.run(10 * HOUR)
        self.assertEqual(v.events("run_catch_up"), [])

    def slowly(self, v, back_h):
        """222: from `back_h` on at most 0.5 °C/h, until the programme is reached again."""
        sent = v.set_points()
        first = max((s for s in sent if s[0] < back_h), key=lambda s: s[0])
        after = [s for s in sent if s[0] >= back_h]
        self.assertTrue(after)
        for h, c in after:
            self.assertLessEqual(c - first[1], 0.5 * (h - back_h) + 0.11, (h, c, first))
        self.assertLessEqual(max(b[1] - a[1] for a, b in zip([first, *after], after)), 0.4)
        self.assertEqual(len(v.events("run_catch_up")), 1)

    def test_a_power_cut_with_the_internet_down(self):
        """No control until the clock is right; then on from the saved start, slowly."""
        v = Vessel(self)
        t0 = v.go(("ramp", 24, 24), ("hold", 24, None), start_c=18)["t0"]
        v.run(4 * HOUR, "kill")
        sent = len(v.driver.writes)
        v.off(5 * HOUR, error=-5 * HOUR, synced=False)
        v.run(5 * HOUR)                                                        # it samples, and leaves the ITC alone
        self.assertEqual(len(v.driver.writes), sent)
        self.assertEqual(v.now_run["state"], "running")
        v.clock.sync()
        back = (v.world.now() - v.start) / HOUR
        v.run(26 * HOUR)
        self.slowly(v, back)
        self.assertEqual(v.unit.sp, 24.0)
        self.assertEqual(v.now_run["t0"], t0)

    def test_a_second_cut_while_it_catches_up(self):
        v = Vessel(self)
        v.go(("hold", 18, 5), ("hold", 23, None))
        v.run(4 * HOUR, "kill")
        v.off(6 * HOUR)
        v.run(4 * HOUR, "kill")
        self.assertAlmostEqual(v.unit.sp, 20.0, delta=0.31)
        v.off(20 * HOUR)
        v.run(2 * HOUR)
        self.assertAlmostEqual(v.unit.sp, 21.0, delta=0.41)
        v.run(8 * HOUR)
        self.assertEqual(v.unit.sp, 23.0)

    def test_a_cut_in_which_the_programme_ends(self):
        for end in (20.0, 20.1, 20.2, 20.3, 20.4):                             # to the last tenth of a degree
            with self.subTest(end):
                v = Vessel(self)
                v.go(("ramp", end, 24), start_c=18)
                v.run(20 * HOUR, "kill")
                v.off(30 * HOUR)
                v.run(3 * HOUR)
                self.assertEqual((v.unit.sp, v.now_run["state"]), (end, "done"))

    def test_a_cut_from_one_limit_into_a_ramp(self):
        v = Vessel(self, plant=Plant(beer_c=18.0, room_c=19.0, ferment_w=5.0))
        v.go(("high", 22, 24), ("ramp", 16, 48), ("hold", 16, None))
        v.run(20 * HOUR, "kill")
        v.off(20 * HOUR)
        v.run(10 * MIN)
        self.assertEqual((v.now_run["step"], v.unit.hd, v.unit.cd), (1, 0.3, 0.3))
        self.assertAlmostEqual(v.unit.sp, v.unit.plant.beer_c, delta=0.5)      # from the beer, and not from the limit
        v.run(60 * HOUR)
        self.assertEqual(v.unit.sp, 16.0)

    def test_killed_at_any_instruction(self):
        """Between asking, sending and noting down: it goes on, and never takes its own write for somebody's hand."""
        dice = random.Random(7)
        v = Vessel(self, plant=Plant(beer_c=18.0, room_c=20.0, ferment_w=9.0, noise_c=0.03))
        v.go(("high", 19, 12), ("ramp", 21, 20), ("high", 22, 8), ("hold", 20, None), every_min=10)
        real_write, real_sleep = v.driver.write, v.world.sleep
        doomed = [0]
        def write(dps):
            real_write(dps)
            if dice.random() < 0.5:
                doomed[0] += 1
                raise Killed
        v.driver.write = write
        end = v.start + 45 * HOUR
        while v.world.now() < end:
            v.run(min(end - v.world.now(), dice.uniform(1, 90) * MIN), "kill")
            real_sleep(5)
        self.assertGreater(doomed[0], 10)
        self.assertEqual((v.now_run["state"], v.now_run["step"], v.diffs()), ("running", 3, (20.0, 0.3, 0.3)))
        self.assertGreater(v.all("SELECT count(*) FROM command WHERE state = 'sent'")[0][0], 5)

    def test_error_914_and_a_power_cycle(self):
        v = Vessel(self, behaviour=Behaviour(wedges_after_s=20 * HOUR))
        v.go(("ramp", 21, 24), ("hold", 21, None), start_c=18)
        v.at(30 * HOUR, lambda: (v.unit.power(False), v.unit.power(True)))
        v.run(34 * HOUR)
        self.assertEqual((v.now_run["state"], v.unit.sp), ("running", 21.0))

    def test_the_pis_own_simulator_goes_on_where_it_was(self):
        """A new one is made at each start of the program: with other settings than before it would pass for a hand at the ITC."""
        v = Vessel(self)
        v.make_itc = lambda device: make_itc(device, v.store, v.clock, v.folder)
        v.run(3 * MIN)
        v.go(("high", 21, 5), ("hold", 18, 2), ("hold", 20, None))
        for _ in range(8):
            v.run(40 * MIN, "kill")
            v.off(5 * MIN)
        self.assertEqual((v.now_run["state"], v.now_run["step"]), ("running", 1))
        v.run(30 * MIN, "kill")
        v.off(40 * MIN)
        v.run(HOUR)
        run = v.now_run
        self.assertEqual((run["state"], run["step"], run["slow_t"] is not None), ("running", 2, True))
        self.assertLess(v.all("SELECT set_c FROM sample ORDER BY id DESC LIMIT 1")[0][0], 19)

    def test_the_other_controller_is_taken_up(self):
        v = Vessel(self)
        v.go(("ramp", 21, 24), start_c=18)
        v.run(HOUR)
        old = v.device
        v.store.use("itc308")
        v.run(HOUR)
        run = v.all("SELECT state, why FROM run WHERE device_id = ?", old)[0]
        self.assertEqual(tuple(run), ("paused", "device"))


class Guards(unittest.TestCase):
    def test_a_jump_is_asked_about(self):
        v = Vessel(self)
        for what in ((("hold", 25, 5),), (("hold", 18, 5), ("hold", 4, 5)), (("high", 21, 5), ("hold", 4, 5))):
            with self.assertRaises(Refused) as said:
                v.go(*what)
            self.assertEqual((said.exception.status, len(said.exception.more["jumps"])), (409, 1))
            self.assertIsNone(v.now_run)
        v.go(("hold", 18, 5), ("hold", 4, None), sure=True)
        v.run(6 * HOUR)
        self.assertEqual((v.unit.sp, v.now_run["state"]), (4.0, "running"))

    def test_a_jump_nobody_could_foresee_waits_for_a_yes(self):
        v = Vessel(self, plant=Plant(beer_c=18.0, room_c=3.0, beer_air_w_k=9, ferment_w=0))
        run = v.go(("high", 14, 60), ("hold", 17, None))                       # 3 °C on paper, but the beer falls far below the limit
        v.run(59 * HOUR)
        v.page.pause(run["id"])
        v.unit.hand_set(sp=9.0)
        v.page.resume(run["id"], {"from": "place"})
        v.run(2 * HOUR)
        self.assertEqual((v.now_run["state"], v.now_run["why"], v.now_run["detail"]["to"]), ("paused", "jump", 17.0))
        self.assertLess(v.unit.sp, 12)
        self.assertEqual(v.unit.hd, 15.0)                                      # still held off: nothing was half done
        self.assertRaises(Refused, v.page.resume, run["id"], {"from": "place"})
        v.page.resume(run["id"], {"from": "place", "sure": True})
        v.run(5 * MIN)
        self.assertEqual(v.diffs(), (17.0, 0.3, 0.3))

    def test_the_band_holds_whatever_is_in_the_database(self):
        v = Vessel(self)
        run = v.go(("hold", 19, None))
        v.store.db.execute("UPDATE run SET sure = '[0]', steps = ? WHERE id = ?", (json.dumps(steps(("hold", 60, None))), run["id"]))
        v.run(HOUR)
        self.assertEqual(v.unit.sp, 35.0)
        self.assertTrue(all(1 <= c <= 35 for _, c in v.set_points()))

    def test_only_one_at_a_time(self):
        v = Vessel(self)
        v.go(("hold", 19, None))
        self.assertRaisesRegex(Refused, "Stop it first", v.go, ("hold", 18, None))

    def test_a_start_to_come_and_one_that_has_been(self):
        v = Vessel(self)
        v.go(("ramp", 21, 24), at=int(v.world.now()) + 3 * HOUR, start_c=18.5)
        v.run(2.9 * HOUR)
        self.assertEqual(v.driver.writes, [])
        v.run(HOUR)
        self.assertAlmostEqual(v.unit.sp, 18.6, delta=0.11)
        v.page.stop(v.now_run["id"])
        v.go(("ramp", 21, 24), at=int(v.world.now()) - 12 * HOUR, start_c=18)  # the pitch, half a day ago
        v.run(2 * MIN)
        self.assertAlmostEqual(v.unit.sp, 19.5, delta=0.01)
        v.page.stop(v.now_run["id"])
        self.assertRaisesRegex(Refused, "over by now", v.go, ("ramp", 21, 24), at=int(v.world.now()) - 25 * HOUR)

    def test_nothing_starts_on_an_itc_that_is_silent(self):
        v = Vessel(self)
        v.unit.faults.down = [(0, 1 << 40)]
        v.run(3 * MIN)
        self.assertRaisesRegex(Refused, "does not answer", v.go, ("hold", 19, 5))
        v.world.sleep(HOUR)
        self.assertRaisesRegex(Refused, "logger is not running", v.go, ("hold", 19, 5))

    def test_nor_without_the_right_time(self):
        v = Vessel(self)
        v.off(MIN, synced=False)
        v.run(3 * MIN)
        self.assertRaisesRegex(Refused, "clock", v.go, ("hold", 19, 5))

    def test_the_page_and_the_logger_at_the_same_moment(self):
        v = Vessel(self)
        run = v.go(("hold", 19, 1), ("hold", 20, None))
        old = dict(v.store.present_run(v.device))
        v.run(2 * HOUR)
        with self.assertRaisesRegex(Refused, "moved on"):
            v.page._change(old, "run_pause", state="paused")
        self.assertEqual((v.now_run["state"], v.now_run["step"]), ("running", 1))

    def test_samples_far_apart_do_not_slow_the_programme(self):
        v = Vessel(self)
        v.store.set_interval(v.device, 3600)
        v.go(("high", 19, 5), ("ramp", 21, 10), ("hold", 21, None))
        v.run(16 * HOUR)
        self.assertEqual((v.diffs(), v.events("run_catch_up")), ((21.0, 0.3, 0.3), []))
        self.assertLess(v.all("SELECT count(*) FROM sample")[0][0], 25)


if __name__ == "__main__":
    unittest.main()
