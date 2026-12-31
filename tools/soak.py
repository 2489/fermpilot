"""Programmes made up by dice, with faults made up by dice, on the simulator; says what should never happen. Not one of the tests: run it
after a change to the runner, or when P1 has shown what the ITC is really like (the switches are in sim.py, Behaviour). The odd numbers
throw dice for the settings too, before the programme and on its way; the even ones keep the defaults.

    python -m tools.soak [FROM TO]          numbers of the dice, 0 to 100 unless told; a minute or two
"""

import json
import random
import sys
import unittest
from collections import Counter

from fermctl import sim
from fermctl.logs import Refused
from fermctl.settings import LIST, current
from fermctl.sim import Behaviour, Faults, Plant
from tests.test_runner import HOUR, MIN, Vessel


def one(number: int) -> tuple[list, list, tuple]:
    dice, test, wrong, hand, refused = random.Random(number), unittest.TestCase(), [], [None], False
    unit = Behaviour(special_mode=dice.random() < 0.7, chase_skips_delay=dice.random() < 0.3, many_dps=dice.random() < 0.5, factory_s=dice.choice([0, 0, 40]))
    beer = Plant(beer_c=dice.uniform(8, 28), room_c=dice.uniform(5, 28), ferment_w=dice.uniform(0, 12), noise_c=dice.choice([0, 0.03, 0.1]))
    v = Vessel(test, plant=beer, behaviour=unit, faults=Faults(lose_reply=dice.choice([0, 0, 0.1])), sp=round(dice.uniform(5, 30), 1))

    def some(least):
        return [(dice.choice(["ramp", "hold", "high", "low"]), round(dice.uniform(2, 34), 1), round(dice.uniform(0.5, 40), 1)) for _ in range(dice.randint(least, 6))]

    knobs = random.Random(-1 - number)                # dice of their own, so that the programmes stay the same

    def turn():
        """Some settings to other values, often to an end of the range."""
        if number % 2:
            values = {s.key: knobs.choice([s.lo, s.hi, s.default, round(knobs.uniform(s.lo, s.hi), s.places)]) for s in knobs.sample(LIST, knobs.randint(1, len(LIST)))}
            values = {k: int(c) if k in ("unattended_min", "failures", "sample_min", "keep_days", "every_min", "rest_min") else c for k, c in values.items()}
            try:
                v.page.set({"values": values, "sure": True})
            except Refused as err:                    # no right time, or the lowest is not below the highest
                if "clock" not in str(err) and "not below" not in str(err):
                    wrong.append(("settings refused", values, str(err)))

    def change():
        """The present step and what follows, changed on the way."""
        run = v.now_run
        now, was = int(v.clock.now()), run["steps"][run["step"]]
        kind, c, left = dice.choice([(was["kind"], was["c"]), some(1)[0][:2]]) + (dice.choice([0, dice.uniform(0.2, 40)]),)
        v.page.change(run["id"], {"step": run["step"], "step_t0": run["step_t0"], "present": {"kind": kind, "c": c, "ends": now + round(left * HOUR)},
                                  "later": [dict(zip(("kind", "c", "h"), s)) for s in some(1)], "sure": True})

    steps = some(1)
    real = v.driver.write

    def write(dps):
        run, before, seen = v.store.present_run(v.device), v.unit.sp, v.unit.plant.probe_c
        if set(dps) - {106, 117, 118}:
            wrong.append(("another value written", dps))
        if not v.clock.is_synced:
            wrong.append(("written without the right time", dps))
        if (not run or run["state"] != "running") and 106 in dps:      # a changed difference is written at once here too
            wrong.append(("written while nothing runs", dps))
        if hand[0] is not None and abs(before - hand[0]) < 0.05 and (106 in dps or run and run["state"] == "running"):
            wrong.append(("written over a hand", hand[0], dps))
        now = current(v.store)
        for d in (117, 118):
            if d in dps and not 3 <= dps[d] <= 150:
                wrong.append(("a difference out of range", dps))
        if 106 in dps:
            to = dps[106] / 10
            if not now.band_lo_c <= to <= now.band_hi_c:
                wrong.append(("outside the band", to, now.band))
            if abs(to - before) > now.jump_c + 0.01 and abs(to - seen) > 1.6 and run and run["step"] not in json.loads(run["sure"]):
                wrong.append(("a jump nobody confirmed", before, to, seen))
        was, off = v.unit.output, v.unit._cool_off_at
        on = max((e.t for e in v.unit.events if e.what == "cooling" and e.t < off), default=off)
        real(dps)
        if was != "cooling" and v.unit.output == "cooling" and v.world.now() - off < now.rest_min * 60 and off - on >= 90:     # a shorter run can be over between two readings
            wrong.append(("the fridge started again too soon, s", round(v.world.now() - off), dps))

    v.driver.write = write
    turn()
    if number % 2:                                    # inside the band, or the page refuses it
        steps = [(k, current(v.store).held(c), h) for k, c, h in steps]
    v.go(*steps, sure=True, every_min=dice.choice([10, 30, 240]), wide_c=dice.choice([5, 15]))
    for _ in range(12):
        what, long = dice.random(), dice.uniform(0.2, 12) * HOUR
        if what < 0.35:
            v.run(long)
        elif what < 0.55:                             # the program is killed
            v.run(long, "kill")
            v.world.sleep(dice.uniform(1, 60))
        elif what < 0.7:                              # a power cut, and the clock not set for a while
            v.run(long, "kill")
            v.off(dice.uniform(0.1, 20) * HOUR, error=-3600 * dice.random(), synced=False)
            v.run(dice.uniform(0.1, 3) * HOUR)
            v.clock.sync()
        elif what < 0.8:                              # no link
            now = v.world.now()
            v.unit.faults.down = [(now + 600, now + 600 + dice.uniform(0.05, 10) * HOUR)]
            v.run(long)
        elif what < 0.88:                             # the ITC without power
            v.unit.power(False)
            v.world.sleep(dice.uniform(5, 4000))
            v.unit.power(True)
            v.run(long)
        else:                                         # somebody at the ITC
            run, to = v.store.present_run(v.device), round(dice.uniform(5, 30), 1)
            if run and run["state"] == "running" and run["taken"] and abs(to - v.unit.sp) > 0.3 and not v.unit.link_error():
                hand[0] = to
                v.unit.hand_set(sp=to)
                v.run(long)
                run = v.store.present_run(v.device)
                if run and run["state"] == "running" and not v.unit.faults.down:
                    wrong.append(("a hand not noticed", to))
        run = v.store.present_run(v.device)
        if run and run["state"] == "running" and dice.random() < 0.3:
            try:
                change()
            except Refused:                           # no link, no time, or it had just moved on
                pass
        if run and run["state"] in ("running", "paused") and knobs.random() < 0.4:
            turn()
        if run and run["state"] == "paused":
            v.run(3 * MIN)
            hand[0] = None
            try:
                if dice.random() < 0.8:
                    v.page.resume(run["id"], {"from": dice.choice(["place", "clock"]), "sure": True})
                else:
                    v.page.skip(run["id"], {"to": dice.randrange(len(v.now_run["steps"])), "sure": True})
                refused = False
            except Refused:                           # stays paused, by the hand that did it
                refused = True
                v.run(HOUR)
    v.unit.faults.down = []
    v.run(30 * HOUR)
    run = v.now_run
    last, now = run["steps"][-1], current(v.store)
    if run["state"] == "done" and last["kind"] in ("ramp", "hold") and v.diffs() != (now.held(last["c"]), now.heat_diff_c, now.cool_diff_c):
        wrong.append(("left at", v.diffs(), "after", last))
    if run["why"] == "by_hand" and run["state"] == "paused" and hand[0] is None and not refused:
        wrong.append(("a hand that nobody lent", run["detail"]))
    if v.events("error"):
        wrong.append(("the program fell over", v.events("error")))
    test.doCleanups()
    return steps, wrong, (run["state"], run["why"])


def main() -> int:
    a, z = map(int, sys.argv[1:3]) if len(sys.argv) > 2 else (0, 100)
    sim.DT, ends, bad = 20.0, Counter(), 0
    for number in range(a, z):
        steps, wrong, end = one(number)
        ends[" ".join(end).strip()] += 1
        if wrong:
            bad += 1
            print(number, steps, *wrong[:3], sep="\n   ")
    print(f"{z - a} programmes, {bad} with something wrong. How they stood at the end: {dict(ends)}")
    return min(bad, 100)


if __name__ == "__main__":
    sys.exit(main())
