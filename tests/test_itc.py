import unittest
from dataclasses import replace

from fermctl.driver import LinkError
from fermctl.itc import MAP_ADRYCAPY, MAP_ESPHOME, DpMap, Itc, Refused, Values, WriteFailed, in_order
from fermctl.sim import Behaviour, Plant, SimDriver, SimItc

KNOWN = replace(MAP_ESPHOME, diffs_confirmed=True)


def pair(dp=KNOWN, **kw):
    kw.setdefault("plant", Plant(beer_c=18.0, room_c=18.0))
    unit = SimItc(**kw)
    driver = SimDriver(unit)
    return unit, driver, Itc(driver, dp, unit.clock)


class Reads(unittest.TestCase):
    def test_every_value(self):
        for layout, dp in (("esphome", MAP_ESPHOME), ("adrycapy", MAP_ADRYCAPY)):
            _, _, itc = pair(dp, hd=0.5, cd=0.7, delay=4, behaviour=Behaviour(dp_layout=layout))
            r = itc.read()
            self.assertEqual((r.temp_c, r.set_c, r.heat_diff, r.cool_diff, r.delay_min, r.output),
                             (18.0, 18.0, 0.5, 0.7, 4, "off"))

    def test_unknown_map_reads_only_what_is_sure(self):
        _, _, itc = pair(DpMap())
        r = itc.read()
        self.assertEqual((r.temp_c, r.set_c, r.heat_diff, r.output), (18.0, 18.0, None, None))

    def test_fahrenheit_and_incomplete_replies_are_errors(self):
        for change in ({101: "F"}, {104: None}):
            unit, driver, itc = pair()
            good = unit.data_points
            unit.data_points = lambda: good() | change
            self.assertRaises(LinkError, itc.read)
            self.assertRaises(LinkError, itc.write, Values(set_c=18.5))
            self.assertEqual(driver.writes, [])


class Guards(unittest.TestCase):
    """FC-219, FC-220: refused means that nothing was sent."""

    def refused(self, new, dp=KNOWN, sp=18.0, **kw):
        _, driver, itc = pair(dp, sp=sp)
        self.assertRaises(Refused, itc.write, new, **kw)
        self.assertEqual(driver.writes, [])

    def test_band(self):
        self.refused(Values(set_c=0.9), sp=2.0)
        self.refused(Values(set_c=35.1), sp=34.0)
        self.refused(Values(set_c=35.1), sp=34.0, confirm_jump=True)

    def test_jump(self):
        self.refused(Values(set_c=23.1))
        _, _, itc = pair()
        self.assertEqual(itc.write(Values(set_c=23.0)).set_c, 23.0)
        self.assertEqual(itc.write(Values(set_c=4.0), confirm_jump=True).set_c, 4.0)

    def test_differences_wait_for_t3(self):
        self.refused(Values(heat_diff=5.0), dp=MAP_ESPHOME)
        self.refused(Values(set_c=18.5, cool_diff=5.0), dp=MAP_ESPHOME)
        self.refused(Values(heat_diff=5.0), dp=DpMap(diffs_confirmed=True))

    def test_difference_range(self):
        self.refused(Values(heat_diff=0.2))
        self.refused(Values(cool_diff=15.1))

    def test_not_a_number_or_nothing(self):
        for bad in (float("nan"), True, "18"):
            self.refused(Values(set_c=bad))
        self.refused(Values())

    def test_only_three_data_points_are_ever_written(self):
        _, driver, itc = pair()
        itc.write(Values(18.4, 5.0, 2.0))
        itc.write(Values(18.0, 0.3, 0.3))
        self.assertEqual({n for _, dps in driver.writes for n in dps}, {106, 117, 118})


class Writing(unittest.TestCase):
    def test_a_difference_grows_first_and_shrinks_last(self):
        _, driver, itc = pair()
        itc.write(Values(17.5, 15.0, 3.3))
        self.assertEqual([dps for _, dps in driver.writes], [{117: 150}, {118: 33}, {106: 175}])
        driver.writes.clear()
        itc.write(Values(18.5, 15.0, 2.3))
        self.assertEqual([dps for _, dps in driver.writes], [{106: 185}, {118: 23}])

    def test_together(self):
        _, driver, itc = pair()
        itc.write(Values(17.5, 15.0, 3.3), together=True)
        self.assertEqual([dps for _, dps in driver.writes], [{106: 175, 117: 150, 118: 33}])

    def test_together_on_a_unit_that_takes_one_value_is_noticed(self):
        _, _, itc = pair(behaviour=Behaviour(many_dps=False))
        self.assertRaises(WriteFailed, itc.write, Values(17.5, 15.0, 3.3), together=True)

    def test_no_change_no_write(self):
        _, driver, itc = pair()
        itc.write(Values(set_c=18.04))
        self.assertEqual(driver.writes, [])

    def test_a_lost_reply_is_settled_by_reading_not_by_resending(self):
        unit, driver, itc = pair()
        real, calls = driver.write, []

        def lossy(dps):
            calls.append(dps)
            real(dps)
            raise LinkError("Timeout Waiting for Device (902)", "902")

        driver.write = lossy
        self.assertEqual(itc.write(Values(set_c=18.5)).set_c, 18.5)
        self.assertEqual((len(calls), itc.failed_writes), (1, 0))

    def test_a_failure_is_told_in_words(self):
        unit, _, itc = pair()
        was = unit.sp
        unit.faults.ignore_writes = True
        with self.assertRaises(WriteFailed) as told:
            itc.write(Values(set_c=18.5))
        self.assertEqual(str(told.exception), f"asked for set point 18.5 °C; read back set point {was:.1f} °C")

    def test_failures_are_counted_and_reset(self):
        unit, _, itc = pair()
        unit.faults.ignore_writes = True
        for n in (1, 2, 3):
            self.assertRaises(WriteFailed, itc.write, Values(set_c=18.5))
            self.assertEqual(itc.failed_writes, n)
        unit.faults.ignore_writes = False
        itc.write(Values(set_c=18.5))
        self.assertEqual(itc.failed_writes, 0)

    def test_in_order_leaves_out_what_is_already_there(self):
        _, _, itc = pair()
        self.assertEqual(in_order(itc.read(), Values(18.0, 0.3, 0.3)), [])


class Alarms(unittest.TestCase):
    """AH and AL, the ITC's own: read, and never written (FC-219, FC104)."""

    def test_read_from_either_layout(self):
        for layout, dp in (("esphome", MAP_ESPHOME), ("adrycapy", MAP_ADRYCAPY)):
            unit, _, itc = pair(dp, behaviour=Behaviour(dp_layout=layout))
            unit.hand_set(alarm_low=-5, alarm_high=30)
            self.assertEqual((itc.read().alarm_low, itc.read().alarm_high), (-5.0, 30.0))

    def test_what_makes_no_sense_is_not_shown(self):
        for change in ({109: None}, {110: None}, {109: True}, {109: 50, 110: 300}, {109: 99999}):
            unit, _, itc = pair()
            good = unit.data_points
            unit.data_points = lambda: good() | change
            r = itc.read()
            self.assertEqual((r.alarm_low, r.alarm_high, r.temp_c), (None, None, 18.0))

    def test_there_is_no_way_to_write_them(self):
        unit, driver, itc = pair()
        self.assertEqual(set(Values.__dataclass_fields__), {"set_c", "heat_diff", "cool_diff"})
        itc.write(Values(20.0, 1.0, 1.0))
        self.assertFalse({n for dps in driver.writes for n in dps[1]} & {109, 110})


if __name__ == "__main__":
    unittest.main()
