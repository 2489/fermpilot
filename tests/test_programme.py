"""Programmes as rules: what one may hold, where it stands, and BrewCalc's plans (FC-211, 212, 220, 234, 239)."""

import json
import sys
import unittest
from pathlib import Path

from fermctl.programme import Wrong, alarms_met, checked, first_jump, from_plan, later_jumps, locate, ramp_from, read_design, target

H = 3600
RECORDS = Path(__file__).parent.parent.parent / "wild-brewer"


def steps(*what):
    return [{"kind": k, "c": c, "h": h} for k, c, h in what]


class Rules(unittest.TestCase):
    def test_what_is_no_programme(self):
        good = {"name": "x", "steps": steps(("hold", 20, 5))}
        checked(good)
        for change in ({"name": " "}, {"name": 3}, {"name": "x" * 81}, {"steps": []}, {"steps": "x"}, {"steps": [1]}, {"steps": steps(("rise", 20, 5))},
                       {"steps": [{"kind": "hold", "c": 20}]}, {"steps": steps(("hold", 0.9, 5))}, {"steps": steps(("hold", 35.1, 5))},
                       {"steps": steps(("hold", None, 5))}, {"steps": steps(("hold", True, 5))}, {"steps": steps(("hold", float("nan"), 5))},
                       {"steps": steps(("hold", 20, 0))}, {"steps": steps(("hold", 20, -1))}, {"steps": steps(("hold", 20, None), ("hold", 21, 5))},
                       {"steps": steps(("ramp", 20, None))}, {"steps": steps(*[("hold", 20, 1)] * 41)}, {"steps": steps(("hold", 20, 5000), ("hold", 20, 5000))},
                       {"every_min": 9}, {"every_min": 241}, {"wide_c": 16}, {"follow_c": 0}, {"device": 1},
                       {"start_c": 40, "steps": steps(("ramp", 20, 5))}):
            with self.subTest(change):
                self.assertRaises(Wrong, checked, good | change)

    def test_a_start_only_means_something_to_a_ramp(self):
        self.assertIsNone(checked({"name": "x", "start_c": 18, "steps": steps(("hold", 20, 5))})["start_c"])
        self.assertEqual(checked({"name": "x", "start_c": 18, "steps": steps(("ramp", 20, 5))})["start_c"], 18.0)

    def test_it_goes_by_the_clock(self):
        s = steps(("hold", 18, 24), ("ramp", 21, 48), ("high", 23, 100), ("hold", 4, None))
        self.assertEqual(locate(s, 0, 0, 24 * H - 1), (0, 0, False))
        self.assertEqual(locate(s, 0, 0, 24 * H), (1, 24 * H, False))
        self.assertEqual(locate(s, 0, 0, 9999 * H), (3, 172 * H, False))
        self.assertEqual(locate(s[:3], 0, 0, 172 * H), (2, 72 * H, True))
        self.assertAlmostEqual(target(s[1], 18.0, 24 * H, 48 * H), 19.5)
        self.assertEqual(target(s[1], 18.0, 24 * H, 1000 * H), 21)
        self.assertEqual([ramp_from(s, 1, 17), ramp_from(steps(("ramp", 20, 5)), 0, 17), ramp_from(steps(("high", 21, 5), ("ramp", 20, 5)), 1, 17)],
                         [18, 17, None])

    def test_jumps(self):
        hold, high = steps(("hold", 25, 5))[0], steps(("high", 21, 5))[0]
        self.assertIn("18.0 to 25.0", first_jump(hold, 25, 18.0, 18.0))
        self.assertIsNone(first_jump(hold, 25, 20.0, 18.0))
        self.assertIsNone(first_jump(hold, 25, 4.0, 24.5))                    # it goes to where the beer is
        self.assertIsNone(first_jump(high, 21, 4.0, 18.0))
        self.assertIsNotNone(first_jump(high, 21, 28.0, 28.0))                # the beer is far above the limit
        s = steps(("hold", 20, 5), ("hold", 26, 5), ("ramp", 4, 5), ("high", 21, 5), ("hold", 4, 5), ("low", 3, 5), ("low", 12, 5), ("high", 3, None))
        self.assertEqual(sorted(later_jumps(s, 0)), [1, 4, 6, 7])
        self.assertEqual(sorted(later_jumps(s, 4)), [6, 7])


class FromBrewCalc(unittest.TestCase):
    def made(self, **plan):
        p = from_plan("primary", plan)
        return p["start_c"], [(s["kind"], s["c"], s["h"]) for s in p["steps"]]

    def test_steps_and_ramps(self):
        self.assertEqual(self.made(pitch_c=20, steps=[{"after_h": 0, "to_c": 23, "ramp_h": 36}], end_h=240), (20, [("ramp", 23, 36), ("hold", 23, 204)]))
        self.assertEqual(self.made(pitch_c=26.5, steps=[{"after_h": 72, "to_c": 29.9, "ramp_h": None}, {"after_h": 24, "to_c": 29, "ramp_h": 0}], end_h=None),
                         (None, [("hold", 26.5, 24), ("hold", 29, 48), ("hold", 29.9, None)]))
        self.assertEqual(self.made(pitch_c=18, steps=[], end_h=None), (None, [("hold", 18, None)]))
        self.assertEqual(self.made(pitch_c=18, steps=[{"after_h": 0, "to_c": 20, "ramp_h": 24}], end_h=24), (18, [("ramp", 20, 24)]))
        self.assertEqual(self.made(pitch_c=18, steps=[{"after_h": 24, "to_c": 18, "ramp_h": 24}, {"after_h": 96, "to_c": 20, "ramp_h": 24}], end_h=None),
                         (None, [("hold", 18, 96), ("ramp", 20, 24), ("hold", 20, None)]))

    def test_the_same_curve_as_brewcalcs(self):
        """Against the block of BrewCalc's that draws the plan, where the wiki's repo is beside this one."""
        kept = sys.dont_write_bytecode
        sys.dont_write_bytecode = True                # nothing is left behind over there
        sys.path.insert(0, str(RECORDS / "tools"))
        try:
            from brewcalc.blocks.b14_temp_plans import temp_plans
        except ImportError as err:
            self.skipTest(f"no BrewCalc here: {err}")
        finally:
            sys.path.pop(0)
            sys.dont_write_bytecode = kept

        class Par:
            def measure(self, *a):
                pass
        plans = {"a": {"pitch_c": 20, "steps": [{"after_h": 0, "to_c": 23, "ramp_h": 36}], "end_h": 240},
                 "b": {"pitch_c": 18, "steps": [{"after_h": 24, "to_c": 21, "ramp_h": 48}, {"after_h": 100, "to_c": 15, "ramp_h": None},
                                                {"after_h": 120, "to_c": 4, "ramp_h": 30}], "end_h": 200}}
        out = temp_plans({"design": {"temp_profiles": plans}, "fermenters": {"rows": []}}, Par())
        for drawn in out.outputs["temp_plans"]["plans"]:
            p = from_plan(drawn["name"], plans[drawn["name"]])
            for h in range(0, int(drawn["end_h"])):
                h += 0.5
                pts = drawn["points"]
                a, b = next((a, b) for a, b in zip(pts, pts[1:]) if a["h"] <= h < b["h"])
                want = a["c"] + (b["c"] - a["c"]) * (h - a["h"]) / (b["h"] - a["h"])
                i, t0, _ = locate(p["steps"], 0, 0, h * H)
                self.assertAlmostEqual(target(p["steps"][i], ramp_from(p["steps"], i, p["start_c"]), t0, h * H), want, places=6)

    def test_what_makes_no_sense_is_said(self):
        for plan in ({"steps": []}, {"pitch_c": 18, "steps": [{"after_h": 0, "to_c": 20, "ramp_h": 48}, {"after_h": 24, "to_c": 21, "ramp_h": 0}]},
                     {"pitch_c": 18, "steps": [{"after_h": 50, "to_c": 20}], "end_h": 40}, {"pitch_c": 40}, {"pitch_c": 18, "steps": [{"to_c": 20}]},
                     {"pitch_c": 18, "steps": 4}, {"pitch_c": 18, "steps": ["x"]}, "x"):
            with self.subTest(plan):
                self.assertRaises(Wrong, from_plan, "primary", plan)

    def test_a_design_as_json(self):
        doc = {"name": "Goat", "temp_profiles": {"primary": {"pitch_c": 20, "steps": [], "end_h": 48}, "b": {"pitch_c": 18, "steps": [], "end_h": None}}}
        self.assertEqual([p["name"] for p in read_design("\ufeff" + json.dumps(doc))], ["Goat, primary", "Goat, b"])

    def test_files_that_are_no_design(self):
        for text in ("", "{", "{}", "[]", "name: x\n", "temp_profiles:\n", "temp_profiles:\n  a: {pitch_c: 3}\n", "temp_profiles:\n  a:\n    pitch_c: *x\n",
                     "temp_profiles:\n  a:\n    colour: 3\n", '{"temp_profiles": 3}', "PK\x03\x04", "temp_profiles:\n- x\n", "temp_profiles:\n  a:\n  - after_h: 3\n"):
            with self.subTest(text):
                self.assertRaises(Wrong, read_design, text)

    def test_every_design_in_the_records(self):
        files = sorted(RECORDS.glob("records/brewcalc/brews/*/design.yaml"))
        try:
            import yaml
        except ImportError:
            yaml = None
        if not files or yaml is None:
            self.skipTest("no records, or no yaml, on this computer")
        for f in files:
            with self.subTest(f.parent.name):
                text = f.read_text(encoding="utf-8")
                plans = yaml.safe_load(text)["temp_profiles"]
                self.assertEqual([p["steps"] for p in read_design(text)], [from_plan(k, v)["steps"] for k, v in plans.items()])


class AlarmsMet(unittest.TestCase):
    def met(self, *what, alarms=(5.0, 30.0), start_c=None, i=0):
        return list(alarms_met([{"kind": k, "c": c, "h": h} for k, c, h in what], i, alarms, 0.3, 0.5, start_c))

    def test_a_set_point_reaches_as_far_as_its_differences(self):
        for c, met in ((5.4, []), (5.3, [0]), (5.0, [0]), (29.4, []), (29.5, [0])):
            with self.subTest(c):
                self.assertEqual(self.met(("hold", c, None)), met)

    def test_a_limit_speaks_for_its_own_side(self):
        self.assertEqual(self.met(("high", 5.2, None)), [])                       # it is not heated: no swing below the limit
        self.assertEqual(self.met(("high", 5.0, None)), [0])
        self.assertEqual(self.met(("high", 29.5, None)), [0])
        self.assertEqual(self.met(("low", 5.3, None)), [0])
        self.assertEqual(self.met(("low", 29.9, None)), [])

    def test_from_the_present_step_on_and_the_start_of_a_first_ramp(self):
        steps = ("hold", 4, 1), ("hold", 18, 1), ("hold", 3, None)
        self.assertEqual(self.met(*steps), [0, 2])
        self.assertEqual(self.met(*steps, i=1), [2])
        self.assertEqual(self.met(("ramp", 18, 5), start_c=4.0), [0])

    def test_nothing_is_said_when_the_alarms_are_not_known(self):
        self.assertEqual(self.met(("hold", 4, None), alarms=None), [])


if __name__ == "__main__":
    unittest.main()
