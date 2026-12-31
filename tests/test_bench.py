"""The bench script must report what is true of the unit, whichever way the unit turns out to be."""

import contextlib
import io
import itertools
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from fermctl import bench, key
from fermctl.config import ItcConfig
from fermctl.itc import DpMap
from fermctl.sim import Behaviour


class Args:
    minutes, every, label, limit_minutes = 60, 60, "T2", 60


class OnTheSimulator(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def bench(self, **behaviour):
        return bench.simulated(Behaviour(**behaviour), self.folder / "home", self.folder / "results")

    def run_tests(self, b, *names):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            for name in names:
                getattr(b, name)(Args)
        return out.getvalue()

    def test_every_answer_the_unit_can_give(self):
        for special, skips, layout, many in itertools.product((True, False), (True, False), ("esphome", "adrycapy"), (True, False)):
            with self.subTest(special=special, skips=skips, layout=layout, many=many):
                b = self.bench(special_mode=special, chase_skips_delay=skips, dp_layout=layout, many_dps=many)
                before = dict(b.unit.data_points())
                self.run_tests(b, "t1", "t2", "t3", "t4", "t5", "t6")
                expected = (117, 118, 108) if layout == "esphome" else (108, 117, 115)
                self.assertEqual((b.itc.dp.heat_diff, b.itc.dp.cool_diff, b.itc.dp.delay), expected)
                self.assertEqual(b.facts["special"], special)
                self.assertEqual(b.facts["delay_kept"], not (special and skips))
                self.assertEqual(b.facts["many_dps"], many)
                self.assertTrue(b.facts["lights_agree"])
                self.assertTrue(all(b.facts[t] for t in ("T1", "T2", "T3", "T4", "T5", "T6")), b.facts)
                after = b.unit.data_points()
                self.assertEqual({n: after[n] for n in (106, *expected)}, {n: before[n] for n in (106, *expected)})
                self.assertFalse((self.folder / "home" / "bench-original.json").exists())

    def test_off_is_0_on_this_unit_and_2_on_others(self):
        """T1, 2026-12-29: data point 115 said 0 with nothing on, which this program did not know, so T5 waited for an "off" that never came."""
        for code in ("0", "2"):
            with self.subTest(code):
                b = self.bench(off_code=code)
                self.run_tests(b, "t1", "t3")
                self.assertEqual((b.itc.dp.output, b.itc.read().output), (115, "off"))
                self.run_tests(b, "t5", "t6")
                self.assertTrue(b.facts["T5"] and b.facts["T6"])

    def test_factory_settings_at_power_up_are_seen(self):
        b = self.bench(factory_s=60)
        self.run_tests(b, "t3", "t6")
        self.assertFalse(b.facts["T6"])

    def test_a_unit_that_wedges_fails_t2_and_says_what_to_do(self):
        b = self.bench(wedges_after_s=1200)
        text = self.run_tests(b, "t2")
        self.assertFalse(b.facts["T2"])
        self.assertIn("power-cycle", text)

    def test_t5_will_not_run_before_t3(self):
        b = self.bench()
        self.assertRaises(bench.Stop, self.run_tests, b, "t5")
        self.assertEqual(b.unit.sp, 18.0)

    def test_a_probe_that_comes_from_the_beer_into_cooler_water(self):
        """What may have happened on 2026-12-29: heating was on already, and the water read 0.1 °C less by the time the set point
        arrived, so that it was never reached, and the output never came to rest."""
        for special in (True, False):
            with self.subTest(special=special):
                b = self.bench(special_mode=special)
                p, sent = b.unit.plant, []
                b.unit.sp, p.beer_c, p.air_c, p.room_c, p.probe_c, p.mat_w, p.fridge_w = 23.0, 20.0, 20.0, 20.0, 20.0, 0.0, 0.0
                self.run_tests(b, "t3")
                real = b.unit.set_data_points

                def later(dps):
                    if 106 in dps and not sent:
                        sent.append(dps)
                        p.beer_c = p.air_c = p.room_c = p.probe_c = 19.9
                        b.unit._read_c = 19.9
                    real(dps)

                b.unit.set_data_points = later
                self.run_tests(b, "t5", "t6")
                self.assertTrue(b.facts["T5"] and b.facts["T6"], b.facts)
                self.assertEqual((b.unit.sp, b.unit.hd, b.unit.cd), (23.0, 0.3, 0.3))

    def test_an_output_that_nobody_understands_is_named(self):
        b = self.bench()
        self.run_tests(b, "t3")
        real = b.unit.data_points
        b.unit.data_points = lambda: real() | {115: "7"}
        with self.assertRaisesRegex(bench.Stop, r"NOT KNOWN \['7'\]"):
            self.run_tests(b, "t5")

    def test_values_are_put_back_after_an_error(self):
        b = self.bench()
        self.run_tests(b, "t3")
        with mock.patch.object(b, "_limit_high", side_effect=KeyboardInterrupt):
            self.assertRaises(KeyboardInterrupt, self.run_tests, b, "t5")
        self.assertEqual((b.unit.sp, b.unit.hd, b.unit.cd), (18.0, 0.3, 0.3))

    def test_values_that_cannot_be_put_back_are_told_and_kept_for_later(self):
        b = self.bench()
        self.run_tests(b, "t3")

        def cut(args, lines):
            b.unit.catch_up()
            now = b.unit.clock.now()
            b.unit.faults.down = [(now, now + 600)]
            return True

        with mock.patch.object(b, "_limit_high", cut):
            text = self.run_tests(b, "t5")
        self.assertIn("NOT PUT BACK", text)
        self.assertIn("TS 18.0, HD 0.3, CD 0.3", text)
        b.unit.clock.sleep(600)
        with contextlib.redirect_stdout(io.StringIO()):
            b.restore()
        self.assertEqual((b.unit.sp, b.unit.hd, b.unit.cd), (18.0, 0.3, 0.3))


class CommandLine(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        env = mock.patch.dict(os.environ, {"FERMCTL_HOME": folder.name})
        env.start()
        self.addCleanup(env.stop)
        self.addCleanup(os.chdir, os.getcwd())
        self.folder = Path(folder.name)
        os.chdir(folder.name)

    def main(self, *argv):
        with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(out):
            try:
                return bench.main(list(argv)), out.getvalue()
            except SystemExit as err:
                return err.code, out.getvalue()

    def test_the_rehearsal(self):
        code, _ = self.main("all", "--sim")
        self.assertEqual(code, 0)
        self.assertIn("T6", (self.folder / "bench-results" / "report-sim.md").read_text(encoding="utf-8"))

    def test_one_test_alone(self):
        self.assertEqual(self.main("t5", "--sim", "special_mode=false")[0], 0)

    def test_the_rehearsal_leaves_the_real_settings_alone(self):
        ItcConfig("id", "192.0.2.1", "k" * 16).save(self.folder)
        self.main("all", "--sim")
        self.assertEqual(ItcConfig.load(self.folder).dp, DpMap())

    def test_without_a_set_up(self):
        code, text = self.main("t1")
        self.assertEqual(code, 2)
        self.assertIn("bench key", text)

    def test_all_is_not_for_the_real_unit_and_polling_has_a_floor(self):
        self.assertEqual(self.main("all")[0], 2)
        self.assertEqual(self.main("t2", "--sim", "--every", "1")[0], 2)

    def fake_tuya(self, confirmed=True, code_ok=True, items=None, unload=None):
        """Tuya's library as this uses it: version 0.2.15, read on 2026-12-29."""
        items = [{"id": "bf-itc", "name": "ITC-308", "local_key": "K" * 16}] if items is None else items
        seen = self.seen = {"ended": 0, "asked": []}

        class LoginControl:
            def qr_code(self, client, schema, code):
                return {"success": True, "result": {"qrcode": "tok"}} if code_ok else {"success": False, "code": 1, "msg": "no such code"}

            def login_result(self, token, client, code):
                return (True, {"terminal_id": "t", "endpoint": "https://x", "access_token": "SECRETTOKEN", "expire_time": 7200, "t": 1}) if confirmed else (False, {})

        class Manager:
            def __init__(self, client, code, terminal, endpoint, token, listener):
                self.terminal_id = terminal
                self.home_repository = types.SimpleNamespace(query_homes=lambda: [types.SimpleNamespace(id="h1")])
                self.customer_api = types.SimpleNamespace(get=lambda path, q: (seen["asked"].append(path), {"success": True, "result": items})[1])
                self.user_repository = types.SimpleNamespace(unload=self.end)

            def end(self, terminal):
                seen["ended"] += 1
                if unload:
                    raise unload

        return mock.patch.dict(sys.modules, {"tuya_sharing": types.SimpleNamespace(LoginControl=LoginControl, Manager=Manager)})

    def fetch_key(self, answers=("code",), heard=None, **tuya):
        heard = {"bf-itc": ("10.42.7.20", "3.4")} if heard is None else heard
        with self.fake_tuya(**tuya), mock.patch("builtins.input", side_effect=list(answers)), mock.patch.object(bench, "scan", lambda s: heard), \
                mock.patch("fermctl.key.show_qr"), mock.patch.object(bench, "fetch", lambda code: key.fetch(code, lambda text: None, lambda s: None)):
            return self.main("key")

    def test_the_key_comes_from_smart_life_and_is_not_shown(self):
        ItcConfig(dp=DpMap(heat_diff=117), persist=False).save(self.folder)
        code, text = self.fetch_key()
        self.assertEqual(code, 0, text)
        c = ItcConfig.load(self.folder)
        self.assertEqual((c.device_id, c.address, c.local_key, c.version, c.persist, c.dp.heat_diff), ("bf-itc", "10.42.7.20", "K" * 16, 3.4, False, 117))
        self.assertNotIn("K" * 16, text)
        self.assertNotIn("SECRETTOKEN", text + "".join(f.read_text() for f in self.folder.iterdir() if f.is_file()))
        self.assertEqual((self.seen["ended"], self.seen["asked"]), (1, ["/v1.0/m/life/ha/home/devices"]))

    def test_one_of_several_devices_and_an_itc_that_is_not_heard(self):
        items = [{"id": "a", "name": "Lamp", "local_key": "L" * 16}, {"id": "b", "name": "ITC", "local_key": "I" * 16}]
        code, text = self.fetch_key(("code", "2"), {}, items=items, unload=OSError())
        self.assertEqual((code, ItcConfig.load(self.folder).local_key), (0, "I" * 16))
        self.assertIn("NO ADDRESS", text)

    def test_when_the_key_does_not_come(self):
        for tuya, says in (({"code_ok": False}, "user code"), ({"confirmed": False}, "in time"), ({"items": []}, "no device"),
                           ({"items": [{"id": "a", "name": "x"}]}, "no usable key")):
            with self.subTest(says):
                code, text = self.fetch_key(**tuya)
                self.assertEqual(code, 2)
                self.assertIn(says, text)
                self.assertFalse((self.folder / "itc.json").exists())

    def test_the_way_of_connecting_is_kept(self):
        ItcConfig("id", "192.0.2.1", "k" * 16).save(self.folder)
        with mock.patch("builtins.input", return_value=""), mock.patch("getpass.getpass", return_value=""):
            self.assertEqual(self.main("setup", "--reconnect")[0], 0)
            self.assertFalse(ItcConfig.load(self.folder).persist)
            self.main("setup")
        self.assertTrue(ItcConfig.load(self.folder).persist)

    def test_the_key_is_not_shown(self):
        self.assertNotIn("k" * 16, repr(ItcConfig("id", "192.0.2.1", "k" * 16)))


if __name__ == "__main__":
    unittest.main()
