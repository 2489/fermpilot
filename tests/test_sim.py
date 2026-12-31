import unittest

from fermctl.driver import KeyRefused, LinkError
from fermctl.sim import Behaviour, Plant, SimDriver, SimItc


def run(unit, seconds, step=10):
    end = unit.clock.now() + seconds
    while unit.clock.now() < end:
        unit.clock.sleep(step)
        unit.catch_up()


class ControlLoop(unittest.TestCase):
    def test_nothing_starts_between_the_differences(self):
        u = SimItc(plant=Plant(beer_c=18.0, room_c=18.0))
        run(u, 6 * 3600)
        self.assertEqual(u.events, [])

    def test_heats_from_sv_minus_hd_up_to_sv(self):
        u = SimItc(plant=Plant(beer_c=18.0, room_c=10.0))
        run(u, 24 * 3600)
        self.assertGreater(u.starts["heating"], 0)
        self.assertEqual(u.starts["cooling"], 0)

    def test_cools_from_sv_plus_cd(self):
        u = SimItc(plant=Plant(beer_c=18.0, room_c=22.0, ferment_w=8))
        first = None
        while first is None:
            run(u, 10)
            first = u.data_points()[104] if u.output == "cooling" else None
        self.assertEqual(first, 183)

    def test_the_compressor_delay_is_kept(self):
        u = SimItc(plant=Plant(beer_c=18.0, room_c=30.0, ferment_w=30, noise_c=0.1), delay=5)
        run(u, 24 * 3600, step=5)
        off = None
        for e in u.events:
            if e.what == "cooling" and off is not None:
                self.assertGreaterEqual(e.t - off, 300 - 1e-6)
            if e.what == "off":
                off = e.t
        self.assertGreater(u.starts["cooling"], 5)

    def test_heat_and_cold_are_never_on_together_and_the_beer_is_held(self):
        u = SimItc(plant=Plant(beer_c=16.0, room_c=20.0, ferment_w=10))
        run(u, 48 * 3600)
        low = high = u.plant.beer_c
        for _ in range(24 * 60):
            run(u, 60, step=60)
            low, high = min(low, u.plant.beer_c), max(high, u.plant.beer_c)
        self.assertGreater(low, 17.0)
        self.assertLess(high, 19.0)


class SpecialMode(unittest.TestCase):
    def test_a_new_set_point_is_chased_inside_the_differences(self):
        u = SimItc(plant=Plant(beer_c=18.0, room_c=18.0), hd=5.0)
        SimDriver(u).write({106: 182})
        self.assertEqual(u.output, "heating")
        run(u, 3600)
        self.assertEqual(u.output, "off")
        self.assertGreaterEqual(u.data_points()[104], 182)

    def test_without_it_the_differences_are_respected(self):
        u = SimItc(plant=Plant(beer_c=18.0, room_c=18.0), hd=5.0, behaviour=Behaviour(special_mode=False))
        SimDriver(u).write({106: 200})
        run(u, 600)
        self.assertEqual(u.output, "off")

    def test_the_same_set_point_again_starts_nothing(self):
        u = SimItc(plant=Plant(beer_c=18.2, room_c=18.2))
        SimDriver(u).write({106: 180})
        self.assertEqual(u.output, "off")

    def test_the_delay_in_a_chase_is_a_switch(self):
        for skips in (False, True):
            u = SimItc(plant=Plant(beer_c=18.0, room_c=18.0), behaviour=Behaviour(chase_skips_delay=skips))
            d = SimDriver(u)
            d.write({106: 170})
            run(u, 60)
            d.write({106: 250})                  # fridge off, mat on
            d.write({106: 170})                  # and back at once
            self.assertEqual(u.output == "cooling", skips)


class Link(unittest.TestCase):
    def test_down_then_back(self):
        u = SimItc()
        d, t = SimDriver(u), u.clock.now()
        u.faults.down = [(t + 60, t + 120)]
        d.status()
        u.clock.sleep(60)
        self.assertRaises(LinkError, d.status)
        u.clock.sleep(60)
        d.status()

    def test_a_lost_reply_to_a_write_still_lands(self):
        u = SimItc()
        u.faults.lose_reply = 1.0
        self.assertRaises(LinkError, SimDriver(u).write, {106: 185})
        self.assertEqual(u.sp, 18.5)

    def test_wedged_until_a_power_cycle(self):
        u = SimItc(behaviour=Behaviour(wedges_after_s=86400))
        d = SimDriver(u)
        d.status()
        u.clock.sleep(86400)
        self.assertRaises(KeyRefused, d.status)
        u.power(False)
        u.power(True)
        self.assertRaises(LinkError, d.status)   # still booting
        u.clock.sleep(20)
        d.status()

    def test_no_cloud(self):
        u = SimItc(behaviour=Behaviour(needs_cloud=True, cloud_patience_s=600))
        d = SimDriver(u)
        u.internet(False)
        d.status()
        u.clock.sleep(600)
        self.assertRaises(LinkError, d.status)
        u.internet(True)
        d.status()

    def test_factory_settings_after_power_up(self):
        u = SimItc(plant=Plant(beer_c=18.0, room_c=18.0), behaviour=Behaviour(factory_s=60, boot_s=0))
        u.power(False)
        u.power(True)
        self.assertEqual(u.data_points()[106], 250)
        self.assertEqual(u.output, "heating")
        run(u, 65)
        self.assertEqual(u.data_points()[106], 180)

    def test_both_layouts(self):
        a = SimItc(hd=0.5, cd=0.7, delay=4).data_points()
        b = SimItc(hd=0.5, cd=0.7, delay=4, behaviour=Behaviour(dp_layout="adrycapy")).data_points()
        self.assertEqual((a[117], a[118], a[108], a[115]), (5, 7, 4, "0"))
        self.assertEqual((b[108], b[117], b[115], b[111]), (5, 7, 4, False))
        self.assertNotIn(118, b)


if __name__ == "__main__":
    unittest.main()
