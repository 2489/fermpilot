import unittest
from dataclasses import replace

from fermctl.itc import MAP_ESPHOME, Itc, Values
from fermctl.limits import Limit
from fermctl.sim import Behaviour, Plant, SimDriver, SimItc

KNOWN = replace(MAP_ESPHOME, diffs_confirmed=True)


class Rule(unittest.TestCase):
    def test_the_table_in_the_design(self):
        """design.md 3: Limit High at 21, beer from 18."""
        rule, sp, seen = Limit("high", 21.0), None, []
        for tenth in range(180, 216):
            v = rule.values(tenth / 10, sp)
            if v.set_c != sp:
                seen.append((tenth / 10, v.set_c, v.heat_diff, v.cool_diff))
            sp = v.set_c
        self.assertEqual(seen, [(18.0, 18.0, 15.0, 3.3), (19.0, 19.0, 15.0, 2.3),
                                (20.0, 20.0, 15.0, 1.3), (21.0, 21.0, 15.0, 0.3)])

    def test_low_is_the_mirror_image(self):
        high, low = Limit("high", 21.0), Limit("low", 15.0)
        hs = ls = None
        for beer in (18.0, 18.4, 19.1, 18.7, 20.5, 21.0, 21.4, 20.0):
            h, m = high.values(beer, hs), low.values(36.0 - beer, ls)
            self.assertAlmostEqual(m.set_c, 36.0 - h.set_c)
            self.assertEqual((m.heat_diff, m.cool_diff), (h.cool_diff, h.heat_diff))
            hs, ls = h.set_c, m.set_c

    def test_the_fridge_always_starts_at_the_limit(self):
        rule = Limit("high", 20.4)
        sp = None
        for tenth in range(170, 206):
            v = rule.values(tenth / 10, sp)
            sp = v.set_c
            self.assertAlmostEqual(v.set_c + v.cool_diff, 20.7)

    def test_beer_that_cools_leaves_the_set_point(self):
        rule = Limit("high", 21.0)
        self.assertEqual(rule.values(18.2, 19.0).set_c, 19.0)

    def test_beer_already_past_the_limit(self):
        self.assertEqual(Limit("high", 21.0).values(22.0, None), Values(21.0, 15.0, 0.3))

    def test_far_from_the_limit_the_difference_stops_at_its_maximum(self):
        self.assertEqual(Limit("high", 25.0).values(5.0, None).cool_diff, 15.0)

    def test_bad_arguments(self):
        self.assertRaises(ValueError, Limit, "rise", 21.0)
        self.assertRaises(ValueError, Limit, "high", 21.0, 0.0)


def live(way, special=True, noise=0.0, hours=48, seed=1):
    """A Limit High at 21 on a beer that warms from 18 by itself; the software looks once a minute."""
    unit = SimItc(plant=Plant(beer_c=18.0, room_c=20.0, ferment_w=9.0, noise_c=noise),
                  behaviour=Behaviour(special_mode=special), seed=seed)
    itc = Itc(SimDriver(unit), KNOWN, unit.clock)
    sp, top = None, 0.0
    rule = Limit("high", 21.0)
    for _ in range(hours * 60):
        r = itc.read()
        if way == "straight to 21":
            new = Values(21.0, 15.0, 0.3)
        elif way == "follow every reading":          # and the differences left at 0.3
            new = Values(min(r.temp_c, 21.0), 0.3, 0.3)
        else:
            new = rule.values(r.temp_c, sp)
            sp = new.set_c
        itc.write(new)
        unit.clock.sleep(60)
        top = max(top, unit.plant.beer_c)
    return unit, top


class OnTheSimulator(unittest.TestCase):
    def test_a_limit_high_guards_and_does_not_heat(self):
        for special in (True, False):
            for noise in (0.0, 0.05):
                unit, top = live("1 °C steps", special, noise)
                self.assertGreater(unit.plant.beer_c, 20.0)      # the beer got there by itself
                self.assertLess(top, 21.6)                       # and was held
                self.assertLess(unit.on_s["heating"], 15 * 60, (special, noise))

    def test_the_steps_beat_the_other_ways(self):
        """The ranking of design.md 3 with a noisy probe, not its figures: the plant is assumed."""
        steps, _ = live("1 °C steps", noise=0.1)
        straight, _ = live("straight to 21", noise=0.1)
        follow, _ = live("follow every reading", noise=0.1)
        self.assertLess(steps.on_s["heating"] * 5, straight.on_s["heating"])
        self.assertLess(steps.on_s["heating"] * 5, follow.on_s["heating"])
        self.assertLess(steps.starts["heating"] * 20, follow.starts["heating"])


if __name__ == "__main__":
    unittest.main()
