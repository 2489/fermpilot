"""TuyaDriver through the real tinytuya, over a real socket, against a simulated unit."""

import importlib.util
import socket
import time
import unittest
from dataclasses import replace
from unittest import mock

from fermctl.driver import KeyRefused, LinkError, TuyaDriver
from fermctl.itc import MAP_ESPHOME, Itc, Values
from fermctl.sim import Plant, SimClock, SimItc

KEY = "0123456789abcdef"


@unittest.skipUnless(importlib.util.find_spec("tinytuya"), "tinytuya is not installed")
class Wire(unittest.TestCase):
    def setUp(self):
        from tests.fake_tuya import FakeTuya
        self.unit = SimItc(clock=SimClock(), plant=Plant(beer_c=18.4, room_c=18.4), sp=18.0, hd=0.3, cd=0.5)
        self.fake = FakeTuya(self.unit, KEY)
        self.addCleanup(self.fake.stop)

    def itc(self, key=KEY, persist=True):
        driver = TuyaDriver("bf" + "0" * 20, "127.0.0.1", key, 3.4, persist, timeout=0.5, port=self.fake.port)
        self.addCleanup(driver.close)
        return Itc(driver, replace(MAP_ESPHOME, diffs_confirmed=True), self.unit.clock)

    def test_read(self):
        r = self.itc().read()
        self.assertEqual((r.temp_c, r.set_c, r.heat_diff, r.cool_diff, r.output), (18.4, 18.0, 0.3, 0.5, "off"))

    def test_write_and_read_back(self):
        for persist in (True, False):
            itc = self.itc(persist=persist)
            itc.write(Values(set_c=18.5))
            self.assertEqual(itc.write(Values(18.2, 15.0, 3.0)).cool_diff, 3.0)
            itc.write(Values(18.0, 0.3, 0.5), together=True)
            itc.close()
        self.assertEqual(self.fake.controls[-1], {"106": 180, "117": 3, "118": 5})

    def test_one_connection_or_many(self):
        itc = self.itc()
        for _ in range(4):
            itc.read()
        self.assertEqual(self.fake.sessions, 1)
        itc.close()
        many = self.itc(persist=False)
        for _ in range(4):                                      # close together: one for all
            many.read()
        self.assertEqual(self.fake.sessions, 2)
        with mock.patch("fermctl.driver.BURST_S", 0.0):         # as after a pause
            for _ in range(3):
                many.read()
        self.assertEqual(self.fake.sessions, 5)

    def test_a_value_sent_by_the_unit_is_not_taken_for_the_answer(self):
        self.fake.chatty = True
        itc = self.itc()
        for sp in (18.5, 18.6, 18.7):
            self.assertEqual(itc.write(Values(set_c=sp)).set_c, sp)

    def test_a_write_without_an_answer_is_sent_once(self):
        self.fake.silent_after_control = True
        itc = self.itc()
        self.assertEqual(itc.write(Values(set_c=18.5)).set_c, 18.5)
        self.assertEqual(self.fake.controls, [{"106": 185}])

    def test_wrong_key(self):
        self.assertRaises(KeyRefused, self.itc(key="f" * 16).read)

    def test_a_unit_that_takes_the_call_and_says_nothing(self):
        """How long one try can last at most decides the watchdog's time: here in units of the timeout, 5 s in use."""
        with socket.create_server(("127.0.0.1", 0)) as mute:
            self.fake.port = mute.getsockname()[1]
            begin = time.monotonic()
            self.assertRaises(KeyRefused, self.itc().read)      # tinytuya cannot tell it from a wrong key
            self.assertLess(time.monotonic() - begin, 6 * 0.5)

    def test_a_connection_that_the_unit_drops_between_two_samples(self):
        itc = self.itc()
        itc.read()
        self.fake.drop()
        with self.assertRaises(LinkError):
            itc.read()
        itc.close()                                             # what the sampler does before it asks again
        self.assertEqual(itc.read().temp_c, 18.4)

    def test_nobody_there(self):
        self.fake.stop()
        with self.assertRaises(LinkError) as caught:
            self.itc().read()
        self.assertNotIsInstance(caught.exception, KeyRefused)


if __name__ == "__main__":
    unittest.main()
