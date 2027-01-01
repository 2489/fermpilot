"""Programmes over the page's API, and what the graph and the files show of them."""

import csv
import io
import json

from fermctl.itc import MAP_SIMULATED, Itc
from fermctl.sim import SimDriver
from tests.test_page import HOUR, MIN, Web

DESIGN = """schema: 15
name: Goat
temp_profiles:
  primary:
    pitch_c: 18
    steps:
    - after_h: 0
      to_c: 20
      ramp_h: 10
    end_h: 20
fermenters: []
"""


class Programmes(Web):
    def setUp(self):
        super().setUp()
        self.pi.make_itc = lambda device: Itc(SimDriver(self.pi.unit), MAP_SIMULATED, self.pi.clock)
        self.pi.run(3 * MIN)

    def begin(self, **more):
        p = self.post("programmes", self.post("design", {"text": DESIGN})["programmes"][0])
        return self.post("runs", {"programme": p["id"]} | more)["run"]

    def test_from_brewcalc_to_the_end(self):
        read = self.post("design", {"text": DESIGN})["programmes"]
        self.assertEqual([(p["name"], p["start_c"], len(p["steps"])) for p in read], [("Goat, primary", 18.0, 2)])
        self.assertEqual(self.get("programmes")["programmes"], [])                # reading keeps nothing
        run = self.begin()
        self.assertEqual((run["state"], run["name"], run["step"]), ("running", "Goat, primary", 0))
        self.pi.run(5 * HOUR)
        now = self.get("now")
        self.assertAlmostEqual(now["run"]["target_c"], 19.0, delta=0.03)
        self.assertEqual((now["held_off"], now["limits"]), ([], True))
        self.assertEqual([round(t - now["run"]["t0"]) for t in now["run"]["begins"]], [0, 10 * HOUR, 20 * HOUR])
        self.assertEqual(now["run"]["commands"][0]["state"], "ok")
        self.assertTrue(any(c["good"] and "Goat" in c["text"] for c in self.get("logger")["checks"]))
        self.pi.run(16 * HOUR)
        self.assertEqual((self.get("now")["run"]["state"], self.pi.unit.sp), ("done", 20.0))

    def test_kept_changed_and_deleted_and_a_run_has_its_own_copy(self):
        run = self.begin()
        p = self.get("programmes")["programmes"][0]
        body = {k: v for k, v in p.items() if k != "id"} | {"steps": [{"kind": "hold", "c": 25, "h": None}], "every_min": 60}
        self.assertEqual(self.post(f"programmes/{p['id']}", body)["every_min"], 60)
        self.assertEqual(self.get("now")["run"]["steps"], run["steps"])
        self.post(f"programmes/{p['id']}/delete")
        self.post(f"programmes/{p['id']}/delete", None, 404)
        self.assertEqual(self.get("now")["run"]["state"], "running")

    def test_what_makes_no_sense_changes_nothing(self):
        run, before = self.begin(), None
        before = self.dump()
        for path, body in (("programmes", {}), ("programmes", {"name": "x", "steps": [{"kind": "hold", "c": 60, "h": 1}]}), ("design", {"text": "x"}), ("design", {}),
                           ("design", {"text": 3}), ("runs", {}), ("runs", {"programme": True}), ("runs", {"programme": 1, "at": "x"}), ("runs", {"programme": 1, "x": 1}),
                           (f"runs/{run['id']}/skip", {"to": 9}), (f"runs/{run['id']}/skip", {"to": -1}), (f"runs/{run['id']}/skip", {"to": True}), (f"runs/{run['id']}/skip", {})):
            with self.subTest(path=path, body=body):
                self.assertIn("error", self.post(path, body, 400))
        for path, body, status in (("runs", {"programme": 99}, 404), ("runs", {"programme": 1}, 409), ("runs/99/stop", {}, 409), ("release", {}, 409),
                                   (f"runs/{run['id']}/resume", {"from": "clock"}, 409), ("programmes/99", {"name": "x", "steps": run["steps"]}, 404)):
            with self.subTest(path=path, body=body):
                self.post(path, body, status)
        self.assertEqual(self.dump(), before)

    def test_changed_on_the_way(self):
        run = self.begin()
        self.pi.run(2 * HOUR)
        body = {"step": 0, "step_t0": run["step_t0"], "present": {"kind": "ramp", "c": 20, "ends": run["begins"][1]}, "later": [{"kind": "high", "c": 2, "h": None}]}
        self.assertEqual(len(self.post(f"runs/{run['id']}/change", body, 409)["jumps"]), 1)
        now = self.post(f"runs/{run['id']}/change", body | {"sure": True})["run"]
        self.assertEqual((now["step"], [s["kind"] for s in now["steps"]]), (0, ["ramp", "high"]))
        self.assertTrue(self.post(f"runs/{run['id']}/change", body | {"step": 1}, 409)["moved"])
        for wrong in ({}, body | {"x": 1}, body | {"later": "x"}, body | {"later": [1]}, body | {"present": 3}, body | {"step_t0": None}):
            self.post(f"runs/{run['id']}/change", wrong, 400)
        self.assertEqual(self.ask("POST", f"/api/runs/{run['id']}/change", body, Origin="https://example.org", Sec_Fetch_Site="cross-site")[0], 403)

    def test_another_site_cannot_start_or_stop_one(self):
        run = self.begin()
        for path in ("runs", f"runs/{run['id']}/stop", f"runs/{run['id']}/pause", "release", "programmes/1/delete"):
            self.assertEqual(self.ask("POST", f"/api/{path}", {}, Origin="https://example.org", Sec_Fetch_Site="cross-site")[0], 403)
        self.assertEqual(self.get("now")["run"]["state"], "running")

    def test_the_jump_is_asked_about_and_then_done(self):
        p = self.post("programmes", {"name": "Cold", "steps": [{"kind": "hold", "c": 4, "h": None}]})
        asked = self.post("runs", {"programme": p["id"]}, 409)
        self.assertEqual(len(asked["jumps"]), 1)
        self.post("runs", {"programme": p["id"], "sure": True})
        self.pi.run(2 * MIN)
        self.assertEqual(self.pi.unit.sp, 4.0)

    def test_the_graph_and_the_full_file_have_the_target(self):
        log = self.log()
        p = self.post("programmes", {"name": "x", "start_c": 18, "steps": [{"kind": "ramp", "c": 20, "h": 10}, {"kind": "hold", "c": 22, "h": 5}, {"kind": "high", "c": 23, "h": 5}]})
        self.post("runs", {"programme": p["id"]})
        self.pi.run(21 * HOUR)
        a, z = int(self.pi.start), round(self.pi.world.now())
        aims = self.get(f"graph?device=1&from={a}&to={z}&view_from={a}&view_to={z}&width=400")["aims"]
        self.assertEqual([x["kind"] for x in aims], ["ramp", "hold", "high"])
        self.assertTrue(all(set(x) == {"kind", "points"} for x in aims))
        for t, c in aims[0]["points"]:
            self.assertAlmostEqual(c, 18 + 2 * (t - a - 195) / 36000, delta=0.02)
        self.assertLess(len(aims[0]["points"]), 100)
        self.assertEqual([len(x["points"]) for x in aims[1:]], [2, 2])
        rows = list(csv.DictReader(io.StringIO(self.ask("GET", f"/api/logs/{log['id']}/full.csv?every=0")[2].decode())))
        self.assertEqual({r["programme"] for r in rows}, {"", "ramp", "hold", "high"})
        self.assertEqual({r["target_c"] for r in rows if r["programme"] == "high"}, {"23.0"})
        json.dumps(aims)

    # the ITC's own alarms (FC104) ------------------------------------------------------------

    def hold(self, *steps, **more):
        p = self.post("programmes", {"name": "Cold", "steps": [{"kind": k, "c": c, "h": h} for k, c, h in steps]})
        return {"programme": p["id"]} | more

    def set_alarms(self, low, high):
        self.pi.unit.hand_set(alarm_low=low, alarm_high=high)
        self.pi.run(2 * MIN)

    def test_the_page_has_the_alarms_and_follows_a_hand_at_the_itc(self):
        self.assertEqual(self.get("now")["alarms"], [-40.0, 100.0])
        self.set_alarms(5, 30)
        self.assertEqual(self.get("now")["alarms"], [5.0, 30.0])
        self.assertEqual(len(self.pi.events("alarms")), 2)                        # kept when they change, and not with every reading
        self.pi.run(HOUR)
        self.assertEqual(len(self.pi.events("alarms")), 2)

    def test_a_start_that_meets_an_alarm_is_asked_about(self):
        self.set_alarms(15, 30)
        body = self.hold(("hold", 18, 24), ("hold", 15.2, None))
        asked = self.post("runs", body, 409)
        self.assertEqual((len(asked["alarms"]), "jumps" in asked), (1, False))
        self.assertIn("step 2, Hold 15.2 °C: the beer may go down to 14.9 °C, and AL is 15.0", asked["alarms"][0])
        self.assertIsNone(self.get("now")["run"])
        self.assertEqual(len(self.post("runs", body | {"sure": True})["run"]["alarms"]), 1)   # and it stays on the card

    def test_one_question_for_a_jump_and_an_alarm(self):
        self.set_alarms(5, 30)
        asked = self.post("runs", self.hold(("hold", 4, None)), 409)
        self.assertEqual((len(asked["jumps"]), len(asked["alarms"])), (1, 1))

    def test_no_question_when_no_alarm_is_near(self):
        self.set_alarms(5, 30)
        self.assertEqual(self.post("runs", self.hold(("hold", 18, None)))["run"]["alarms"], [])

    def test_a_change_asks_only_about_what_is_new(self):
        self.set_alarms(15, 30)
        run = self.post("runs", self.hold(("hold", 18, 24), ("hold", 15, None), sure=True))["run"]
        body = {"step": 0, "step_t0": run["step_t0"], "present": {"kind": "hold", "c": 18, "ends": run["begins"][1] + HOUR}, "later": [{"kind": "hold", "c": 15, "h": None}]}
        self.post(f"runs/{run['id']}/change", body)
        body["later"] = [{"kind": "hold", "c": 14, "h": None}]
        self.assertEqual(len(self.post(f"runs/{run['id']}/change", body | {"present": body["present"]}, 409)["alarms"]), 1)
        self.assertEqual(self.get("now")["run"]["steps"][1]["c"], 15.0)


if __name__ == "__main__":
    import unittest
    unittest.main()
