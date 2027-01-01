"""Bench tests T1 to T6 on the real ITC, one command each. How to use it: docs/bench.md.

    python -m fermctl.bench all --sim      rehearse everything on the simulator, no hardware
    python -m fermctl.bench t2             one test on the real unit

Writes go through the adapter, so its guards hold here too. The values found at the start are saved
and put back at the end of each test, also after an error or Ctrl-C.
"""

import argparse
import csv
import getpass
import json
import sys
import time
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

from .clock import RealClock
from .config import ItcConfig, home
from .driver import LinkError, TuyaDriver
from .itc import DpMap, Itc, Refused, Values, WriteFailed
from .key import NoKey, fetch
from .limits import Limit
from .sim import Behaviour, Plant, SimDriver, SimItc

RESULTS = Path("bench-results")
LOOK_S = 5                               # between two looks while something is waited for
NAMES = {12: "fault", 101: "unit", 102: "calibration", 104: "temperature", 106: "set point",
         108: "compressor delay, or heating difference", 109: "high alarm", 110: "low alarm",
         111: "heating on, or an alarm", 112: "cooling on, or an alarm", 113: "alarm",
         115: "output (1 cooling, 0 or 2 off, 3 heating), or compressor delay", 116: "temperature, °F",
         117: "heating difference, or cooling difference", 118: "cooling difference"}


class Stop(Exception):
    """The test cannot go on; the message says why."""


class Hands:
    """The person at the bench."""

    def do(self, text: str, sim=None) -> None:
        print(f"\n>> {text}")
        input("   Press Enter when done. ")

    def yes(self, text: str, sim=None) -> bool:
        while True:
            answer = input(f"\n?? {text} [y/n] ").strip().lower()
            if answer in ("y", "yes", "n", "no"):
                return answer[0] == "y"

    def number(self, text: str, sim=None) -> float:
        while True:
            try:
                return float(input(f"\n?? {text} ").strip().replace(",", "."))
            except ValueError:
                print("   A number, please.")

    def water(self) -> None:
        print("\n!! This test changes the set point. No beer may be on this controller.")
        if input("   Type WATER if the probe is in water: ").strip().upper() != "WATER":
            raise Stop("stopped: the probe is not in water")


class SimHands(Hands):
    """Does to the simulated unit what the text asks of the person."""

    def __init__(self, unit: SimItc):
        self.unit = unit

    def do(self, text, sim=None):
        print(f"\n>> {text}\n   [simulated]")
        if sim:
            sim(self.unit)

    def yes(self, text, sim=None):
        self.unit.catch_up()
        answer = bool(sim(self.unit)) if sim else True
        print(f"\n?? {text} [simulated: {'yes' if answer else 'no'}]")
        return answer

    def number(self, text, sim=None):
        self.unit.catch_up()
        answer = sim(self.unit)
        print(f"\n?? {text} [simulated: {answer}]")
        return answer

    def water(self):
        print("\n!! This test changes the set point. [simulated: water]")


class Bench:
    def __init__(self, itc: Itc, clock, hands: Hands, config: ItcConfig, folder: Path,
                 results: Path, unit: SimItc | None = None):
        self.itc, self.clock, self.hands, self.config = itc, clock, hands, config
        self.folder, self.results, self.unit = folder, results, unit
        self.shown: list[str] = []               # readings on the screen, the last one last
        self.facts: dict[str, object] = {}       # what the tests found, for the tests of this script

    # helpers ---------------------------------------------------------------------------------

    def read(self, tries: int = 4):
        for n in range(tries):
            try:
                return self.itc.read()
            except LinkError as err:
                self.itc.close()                 # the next try begins with a new connection
                if err.code == "unit" or n == tries - 1:
                    cure = ". It refuses every connection: unplug the ITC, count to ten, plug it in, and go on after a minute" if err.code == "914" else ""
                    raise Stop(f"the ITC does not answer: {err}{cure}") from err
                self.clock.sleep(2)

    def write(self, values: Values, **kw):
        try:
            return self.itc.write(values, **kw)
        except (Refused, WriteFailed, LinkError) as err:
            raise Stop(f"write not done: {err}") from err

    def report(self, test: str, passed: bool | None, lines: list[str]) -> None:
        verdict = {True: "PASS", False: "FAIL", None: "NOTED"}[passed]
        stamp = datetime.fromtimestamp(self.clock.now(), timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        text = f"### {test}: {verdict}, {stamp}{' (simulator)' if self.unit else ''}\n\n" + \
               "".join(f"- {line}\n" for line in lines) + "\n"
        print("\n" + text)
        self.results.mkdir(parents=True, exist_ok=True)
        with open(self.results / ("report-sim.md" if self.unit else "report.md"), "a", encoding="utf-8") as f:
            f.write(text)
        self.facts[test.split()[0]] = passed

    def table(self, name: str):
        self.results.mkdir(parents=True, exist_ok=True)
        stamp = datetime.fromtimestamp(self.clock.now(), timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        f = open(self.results / f"{stamp}-{name}{'-sim' if self.unit else ''}.csv", "w", newline="", encoding="utf-8")
        return f, csv.writer(f)

    # the values found at the start ------------------------------------------------------------

    def keep_original(self) -> None:
        path = self.folder / "bench-original.json"
        if not path.exists():
            r = self.read()
            self.folder.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"set_c": r.set_c, "heat_diff": r.heat_diff, "cool_diff": r.cool_diff}))

    def restore(self) -> None:
        path = self.folder / "bench-original.json"
        if not path.exists():
            print("Nothing to put back.")
            return
        old = json.loads(path.read_text())
        diffs = {k: old[k] for k in ("heat_diff", "cool_diff") if old[k] is not None} \
            if self.itc.dp.diffs_confirmed else {}
        try:
            self.itc.write(Values(set_c=old["set_c"], **diffs), confirm_jump=True)
        except (Refused, WriteFailed, LinkError) as err:
            print(f"\n!! NOT PUT BACK ({err}). Set by hand on the ITC: TS {old['set_c']}, "
                  f"HD {old['heat_diff']}, CD {old['cool_diff']}; or run: python -m fermctl.bench restore")
            return
        path.unlink()
        print(f"Put back: set point {old['set_c']} °C" + "".join(f", {k} {v}" for k, v in diffs.items()))

    # T1 ---------------------------------------------------------------------------------------

    def t1(self, args) -> None:
        """Every data point, as the unit gives it."""
        raw = self.read().raw
        lines = [f"protocol {self.config.version}, {len(raw)} data points"]
        lines += [f"{n} = {raw[n]!r} ({NAMES.get(n, 'unknown')})" for n in sorted(raw)]
        looks = "ESPHome's list (117 heating, 118 cooling)" if 118 in raw else \
            "adrycapy's list (108 heating, 117 cooling)" if 117 in raw else "neither known list"
        lines.append(f"the shape is that of {looks}; T3 settles it")
        self.report("T1 data points", True, lines)

    # T2 ---------------------------------------------------------------------------------------

    def t2(self, args) -> None:
        """Poll for a time: nothing lost, and the temperature equals the display."""
        polls = lost = 0
        errors: dict[str, int] = {}
        slowest = longest = 0.0
        shown = self.hands.number("What temperature does the ITC's display show now?",
                                  lambda u: u.data_points()[104] / 10)
        first = self.read()
        ok_display = abs(first.temp_c - shown) <= 0.11
        f, out = self.table(args.label.lower())
        out.writerow(["time_utc", "temp_c", "set_c", "output", "answer_ms", "error"])
        start = last_good = self.clock.now()
        end = start + args.minutes * 60
        print(f"Polling every {args.every:g} s for {args.minutes:g} min. Ctrl-C ends it early and still reports.")
        with f:
            try:
                while self.clock.now() < end:
                    began, polls = self.clock.now(), polls + 1
                    stamp = datetime.fromtimestamp(began, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                    tick = time.perf_counter()
                    try:
                        r = self.itc.read()
                        ms = (time.perf_counter() - tick) * 1000
                        slowest = max(slowest, ms)
                        longest, last_good = max(longest, r.t - last_good), r.t
                        out.writerow([stamp, r.temp_c, r.set_c, r.output or "", round(ms), ""])
                    except LinkError as err:
                        lost += 1
                        errors[err.code or "other"] = errors.get(err.code or "other", 0) + 1
                        out.writerow([stamp, "", "", "", "", str(err)])
                        if errors[err.code or "other"] in (1, 10, 100):
                            print(f"   {stamp} {err}")
                    f.flush()
                    self.clock.sleep(args.every - (self.clock.now() - began))
            except KeyboardInterrupt:
                print("\nEnded early.")
        longest = max(longest, self.clock.now() - last_good)
        lines = [f"{polls} polls in {(self.clock.now() - start) / 3600:.1f} h, every {args.every:g} s, "
                 f"{'one open connection' if self.config.persist else 'a new connection each time'}",
                 f"lost: {lost}" + (f" ({', '.join(f'{n} with error {c}' for c, n in errors.items())})" if errors else ""),
                 f"longest time without an answer: {longest:.0f} s; slowest answer {slowest:.0f} ms",
                 f"display {shown} °C, read {first.temp_c} °C"]
        if "914" in errors:
            lines.append("error 914: power-cycle the ITC and see whether it answers again. If so the unit has "
                         "wedged (tinytuya issue 659); try the other way of connecting (--reconnect)")
        self.facts["lost"] = lost
        self.report(f"{args.label} polling", lost == 0 and ok_display, lines)

    # T3 ---------------------------------------------------------------------------------------

    def t3(self, args) -> None:
        """Change one setting at a time by hand, and see which data point moves."""
        moves = [("HD, the heating difference", "heat_diff", 1.5, 15, lambda u: u.hand_set(hd=1.5)),
                 ("CD, the cooling difference", "cool_diff", 2.5, 25, lambda u: u.hand_set(cd=2.5)),
                 ("PT, the compressor delay", "delay", 4, 4, lambda u: u.hand_set(delay=4)),
                 ("AH, the high alarm", "alarm_high", 45, 450, lambda u: u.hand_set(alarm_high=45.0)),
                 ("AL, the low alarm", "alarm_low", -5, -50, lambda u: u.hand_set(alarm_low=-5.0))]
        settings = {n for n in self.read().raw if n not in (12, 104, 106, 113, 116)}
        first = self.read().raw
        before, found, lines = first, {}, []
        print("\nBefore you begin, note the ITC's own values of HD, CD, PT, AH and AL: you set them back at the end.")
        for label, name, value, expected, sim in moves:
            self.hands.do(f"On the ITC, set {label}, to {value}, and leave the menu.", sim)
            for _ in range(5):
                self.clock.sleep(2)
                after = self.read().raw
                changed = [n for n in settings if after.get(n) != before.get(n) and str(after.get(n)) == str(expected)]
                if changed:
                    break
            if len(changed) == 1:
                found[name] = changed[0]
                lines.append(f"{label}: data point {changed[0]} went from {before[changed[0]]!r} to {after[changed[0]]!r}")
            else:
                others = {n: after.get(n) for n in settings if after.get(n) != before.get(n)}
                lines.append(f"{label}: not settled (changed: {others or 'nothing'})")
            before = after
        u0 = dict(self.unit_original) if self.unit else {}
        self.hands.do("Set HD, CD, PT, AH and AL back to what they were.", lambda u: u.hand_set(**u0))
        self.clock.sleep(2)
        last = self.read().raw
        left = [n for n in found.values() if last.get(n) != first.get(n)]
        if left:
            lines.append(f"NOT as before: data points {left}, now {[last.get(n) for n in left]}, were {[first.get(n) for n in left]}")
        ok = {"heat_diff", "cool_diff"} <= found.keys() and found["heat_diff"] != found["cool_diff"]
        if ok:
            dp = DpMap(heat_diff=found["heat_diff"], cool_diff=found["cool_diff"], delay=found.get("delay"),
                       diffs_confirmed=True, **{k: found[k] for k in ("alarm_high", "alarm_low") if k in found})
            taken = set(found.values())
            if 115 not in taken and str(first.get(115)) in ("0", "1", "2", "3"):
                dp = replace(dp, output=115)
            elif {111, 112}.isdisjoint(taken) and isinstance(first.get(111), bool) and isinstance(first.get(112), bool):
                dp = replace(dp, heating=111, cooling=112)
            lines.append(f"output state taken from {dp.output or '111 and 112'}; T5 checks it against the lights"
                         if dp.output or dp.heating else "no data point known for the output state")
            self.itc.use_map(dp)
            self.config.dp = dp
            self.config.save(self.folder)
            lines.append("map saved: the differences may be written from now on (FC-219)")
        self.report("T3 which value is which", ok and not left, lines)

    # T4 ---------------------------------------------------------------------------------------

    def t4(self, args) -> None:
        """Write the set point, with the phone app closed and then open."""
        self.hands.water()
        self.keep_original()
        lines, ok = [], True
        try:
            for app in ("closed", "open"):
                self.hands.do("Close Smart Life on the phone (swipe it away)." if app == "closed"
                              else "Open Smart Life and leave it on the ITC's page.")
                target = round(self.read().set_c + (0.1 if app == "closed" else -0.1), 1)
                self.write(Values(set_c=target))
                seen = self.hands.yes(f"Does the ITC's display show a set point of {target}?",
                                      lambda u, t=target: abs(u.sp - t) < 0.05)
                lost = 0
                for _ in range(10):
                    try:
                        self.itc.read()
                    except LinkError:
                        lost += 1
                    self.clock.sleep(2)
                lines.append(f"app {app}: wrote {target}, read back equal, display {'follows' if seen else 'DOES NOT follow'}, "
                             f"{lost} of 10 reads lost")
                ok = ok and seen
            if self.itc.dp.diffs_confirmed:
                r = self.read()
                three = Values(round(r.set_c + 0.1, 1), round((r.heat_diff or 0.3) + 0.2, 1), round((r.cool_diff or 0.3) + 0.4, 1))
                try:
                    self.itc.write(three, together=True)
                    many = True
                except (WriteFailed, LinkError):
                    many = False
                lines.append(f"three values in one command: {'taken' if many else 'NOT taken, so one at a time'}")
                self.facts["many_dps"] = many
        finally:
            self.restore()
        self.report("T4 writing", ok, lines)

    # T5 ---------------------------------------------------------------------------------------

    def _until(self, output: str, seconds: float) -> float | None:
        """Seconds until the output is `output`, or None if it was not within the time."""
        start = self.clock.now()
        while True:
            if self._look().output == output:
                return self.clock.now() - start
            if self.clock.now() - start >= seconds:
                return None
            self.clock.sleep(LOOK_S)

    def _look(self):
        """A reading, shown when anything in it has changed since the last one shown: with the ITC's own code for the output."""
        r = self.read()
        raw = [r.raw.get(n) for n in (self.itc.dp.output, self.itc.dp.heating, self.itc.dp.cooling) if n is not None]
        now = f"{r.temp_c} °C, set {r.set_c}, output {r.output or 'NOT KNOWN'} {raw}"
        if not self.shown or self.shown[-1] != now:
            self.shown.append(now)
            print(f"   {now}")
        return r

    def _still(self, minutes: float = 15) -> None:
        """Wait until the probe has come to the water's temperature: the same reading, to 0.1 °C, for two minutes."""
        print("Waiting until the reading stands still, two minutes at least ...")
        start = since = self.clock.now()
        low = high = self.read().temp_c
        while self.clock.now() - since < 120:
            if self.clock.now() - start > minutes * 60:
                raise Stop(f"the water does not stand still: {low} to {high} °C. Stir it, keep it out of draughts, and begin again")
            self.clock.sleep(LOOK_S)
            t = self.read().temp_c
            low, high = min(low, t), max(high, t)
            if high - low > 0.11:
                low, high, since = t, t, self.clock.now()
        print(f"   {t} °C")

    def _rest(self, seconds: float) -> None:
        """Both outputs off. An output that was on already runs until the set point is reached, whatever the differences, so with
        water that has drifted by 0.1 °C it would run for ever: the set point is brought to where the water is, as often as needed."""
        start = self.clock.now()
        while True:
            r = self._look()
            if r.output == "off":
                return
            if self.clock.now() - start >= seconds:
                raise Stop("the outputs do not come to rest. Seen: " + "; ".join(self.shown[-6:]))
            if abs(r.set_c - r.temp_c) >= 0.05:
                self.write(Values(set_c=r.temp_c))
            self.clock.sleep(LOOK_S)

    def t5(self, args) -> None:
        """Does a write start an output at once, is the compressor delay kept, does a limit hold?"""
        dp = self.itc.dp
        if not dp.diffs_confirmed or not (dp.output or dp.heating):
            raise Stop("T5 needs T3 first: it writes the differences and watches the output")
        self.hands.water()
        self.hands.do("Unplug the fridge and the mat. Plug a lamp, or nothing, into each socket of the ITC. "
                      "This test may switch the cooling socket off and on within seconds, which harms a compressor.")
        self.keep_original()
        lines = []
        try:
            self._still()
            wide, delay = 5.0, (self.read().delay_min or 0) * 60
            self.write(Values(self.read().temp_c, wide, wide))
            self._rest(delay + 60)
            here = self.read().temp_c

            self.write(Values(set_c=round(here + 1, 1)))
            up = self._until("heating", 60)
            light = self.hands.yes("Is the ITC's heating light on?", lambda u: u.output == "heating")
            lines.append(f"set point 1 °C up, inside the 5 °C differences: heating {'started after %.0f s' % up if up is not None else 'did not start'}; "
                         f"light {'on' if light else 'off'}")
            agree = light == (up is not None)

            self._rest(120)
            self.write(Values(set_c=round(self.read().temp_c - 1, 1)))
            down = self._until("cooling", delay + 60)
            light = self.hands.yes("Is the ITC's cooling light on (steady, not blinking)?", lambda u: u.output == "cooling")
            lines.append(f"set point 1 °C down: cooling {'started after %.0f s' % down if down is not None else 'did not start'}; "
                         f"light {'on' if light else 'off'}")
            agree = agree and light == (down is not None)
            special = up is not None and down is not None
            if up is not None or down is not None:
                lines.append("special mode is real: a write starts an output at once" if special else "only one direction is chased")
            else:
                lines.append("no special mode: the differences are respected after a write")

            if down is None:                     # make it cool by the ordinary rule instead
                self.write(Values(round(self.read().temp_c - 1, 1), wide, 0.3))
                if self._until("cooling", delay + 60) is None:
                    raise Stop("the cooling output does not start at all")
            self.clock.sleep(20)
            self._rest(120)
            self.write(Values(set_c=round(self.read().temp_c - 1, 1)))
            again = self._until("cooling", delay + 120)
            kept = again is None or again >= delay - 15
            lines.append(f"cooling asked for again right after it stopped: "
                         f"{'started after %.0f s' % again if again is not None else 'did not start'}, with a delay of {delay:.0f} s set: "
                         f"the delay is {'kept' if kept else 'SKIPPED, so the Pi must keep its own minimum off-time (design R2)'}")
            self.facts |= {"special": special, "delay_kept": kept, "lights_agree": agree}
            if not agree:
                lines.append("the lights do NOT agree with the data point for the output: look at T3 again")

            self._rest(120)
            held = self._limit_high(args, lines)
        finally:
            self.restore()
        self.report("T5 what a write starts", agree and held, lines)

    def _limit_high(self, args, lines: list[str]) -> bool:
        here = self.read().temp_c
        rule, sp = Limit("high", round(here + 1.5, 1), step_c=0.5), None
        self.hands.do(f"Now a Limit High at {rule.limit_c} °C. Warm the water slowly past {rule.limit_c + 0.3:.1f} °C over the next "
                      "20 minutes or so: a little warm water at a time, stirred.",
                      lambda u: setattr(u.plant, "ferment_w", 150.0))
        heat_s, steps, began, cooling_at, last = 0.0, 0, self.clock.now(), None, None
        f, out = self.table("t5-limit")
        out.writerow(["time_s", "temp_c", "set_c", "heat_diff", "cool_diff", "output"])
        with f:
            while self.clock.now() - began < args.limit_minutes * 60:
                r = self.read()
                if last is not None and r.output == "heating":
                    heat_s += r.t - last
                last = r.t
                out.writerow([round(r.t - began), r.temp_c, r.set_c, r.heat_diff, r.cool_diff, r.output])
                if r.output == "cooling" and cooling_at is None:
                    cooling_at = r.temp_c
                    break
                new = rule.values(r.temp_c, sp)
                if new.set_c != sp:
                    self.write(new)
                    steps, sp = steps + 1, new.set_c
                self.clock.sleep(LOOK_S)
        if self.unit:
            self.unit.catch_up()
            self.unit.plant.ferment_w = 0.0
        lines.append(f"Limit High at {rule.limit_c} °C from {here} °C: {steps} set points written, heating on for {heat_s:.0f} s, "
                     + (f"cooling started at {cooling_at} °C" if cooling_at is not None else "cooling never started"))
        self.facts["limit_cooling_at"] = cooling_at
        return cooling_at is not None and rule.limit_c - 0.05 <= cooling_at <= rule.limit_c + 0.55 and heat_s <= 120

    # T6 ---------------------------------------------------------------------------------------

    def water_at_rest(self) -> None:
        """Set point at the water's temperature and unusual differences: nothing has a reason to start, and a
        fall back to factory settings shows."""
        self.hands.water()
        self.keep_original()
        self._still()
        here = self.read()
        self.write(Values(here.temp_c, 1.5, 2.5) if self.itc.dp.diffs_confirmed else Values(set_c=here.temp_c))
        if here.output is not None:
            self._rest((here.delay_min or 0) * 60 + 60)

    def t6(self, args) -> None:
        """Power cut, then Wi-Fi off: are the settings kept, does the link come back alone?"""
        keep = lambda r: (r.set_c, r.heat_diff, r.cool_diff, r.delay_min)
        lines, ok = [], True

        def power(u):
            u.power(False)
            u.clock.sleep(10)
            u.power(True)

        def wifi(u):
            t = u.clock.now()
            u.faults.down = [(t, t + 90)]

        try:
            self.water_at_rest()
            r0 = self.read()
            for what, text, sim in (
                    ("power cut", "With the fridge and the mat still unplugged from it: unplug the ITC (not the Pi), count to ten, plug it in again, "
                                  "and press Enter at once.", power),
                    ("Wi-Fi off and on", "In a second window on the Pi: sudo nmcli connection down itc-net   Wait a minute, then: "
                                         "sudo nmcli connection up itc-net   and press Enter here.", wifi)):
                seen_before = len(self.unit.events) if self.unit else 0
                self.hands.do(text, sim)
                start, back, odd = self.clock.now(), None, []
                while self.clock.now() - start < 300 and (back is None or self.clock.now() - start < back + 60):
                    try:
                        r = self.itc.read()
                        if back is None:
                            back = self.clock.now() - start
                        if keep(r) != keep(r0) and keep(r) not in odd:
                            odd.append(keep(r))
                    except LinkError:
                        self.itc.close()
                    self.clock.sleep(LOOK_S)
                if back is None:
                    lines.append(f"{what}: no answer within 5 min (a new address? check with: python -m fermctl.bench find)")
                    ok = False
                    continue
                end = self.read()
                same = keep(end) == keep(r0)
                lit = self.hands.yes("Did a light for heating or cooling come on, or the display show another set point, since then?",
                                     lambda u, n=seen_before: any(e.what != "off" for e in u.events[n:]))
                lines.append(f"{what}: answers again after {back:.0f} s; set point, HD, CD and delay "
                             f"{'kept' if same else f'CHANGED from {keep(r0)} to {keep(end)}'}"
                             + (f"; other values seen on the way: {odd}" if odd and same else "")
                             + ("; an output or another set point was seen on the way" if lit else ""))
                ok = ok and same and not odd and not lit
        finally:
            self.restore()
        self.facts["settings_kept"] = ok
        self.report("T6 power and Wi-Fi", ok, lines)


# command line ------------------------------------------------------------------------------------

def scan(seconds: int) -> dict[str, tuple[str, str]]:
    """Address and protocol of the Tuya devices that announce themselves on this network, by device id."""
    import tinytuya
    print(f"Listening for Tuya devices for about {seconds} s ...")
    try:
        found = tinytuya.deviceScan(verbose=False, maxretry=seconds, poll=False)
    except OSError as err:
        raise Stop(f"no network to listen on: {err}") from err
    return {d.get("gwId") or d.get("id"): (ip, str(d.get("version"))) for ip, d in found.items()}


def find(seconds: int) -> None:
    found = scan(seconds)
    for device, (ip, version) in found.items():
        print(f"  address {ip}   device id {device}   protocol {version}")
    if not found:
        print("  none. This computer and the ITC must be on the same network, and the firewall here must let Python "
              "receive (UDP 6666, 6667 and 7000): Windows asks the first time.")


def key(folder: Path, hands: Hands) -> None:
    """Device id and key from the Smart Life account, address and protocol from the network: all that `setup` asks for."""
    try:
        old = ItcConfig.load(folder)
    except FileNotFoundError:
        old = ItcConfig()
    print("The user code: Smart Life, Me, the gear at the top, Account and Security, User Code.")
    code = input("User code: ").strip()
    print("\nIn Smart Life: + at the top right, Scan. Scan this, and confirm:\n")
    try:
        found = fetch(code)
    except NoKey as err:
        raise Stop(str(err)) from None
    if not found:
        raise Stop("no device in this account. Is the ITC paired with Smart Life, and in the same account?")
    for n, d in enumerate(found, 1):
        print(f"  {n}  {d['name']}")
    n = 1 if len(found) == 1 else round(hands.number("Which one is the ITC? Its number:"))
    if not 1 <= n <= len(found):
        raise Stop("no such number")
    d = found[n - 1]
    if len(d["key"]) != 16:
        raise Stop(f"Tuya gave no usable key for {d['name']}")
    ip, version = scan(18).get(d["id"], ("", ""))
    try:
        version = float(version)
    except ValueError:
        version = old.version
    ItcConfig(d["id"], ip or old.address, d["key"], version, old.persist, old.dp).save(folder)
    print(f"Saved {d['name']} in {folder / 'itc.json'}: id, key (not shown), protocol {version}, "
          + (f"address {ip}." if ip else "but NO ADDRESS: the ITC was not heard. Run  python -m fermctl.bench find , then  setup  with the address; "
                                         "Enter keeps the rest."))


def setup(folder: Path, persist: bool) -> None:
    try:
        old = ItcConfig.load(folder)
    except FileNotFoundError:
        old = ItcConfig()
    ask = lambda text, now: input(f"{text} [{now}]: ").strip() or now
    new = ItcConfig(ask("Device id", old.device_id), ask("Address (IP)", old.address),
                    getpass.getpass("Local key (not shown; Enter keeps the old one): ").strip() or old.local_key,
                    float(ask("Protocol version", old.version)), persist, old.dp)
    if len(new.local_key) != 16:
        raise Stop(f"a local key has 16 characters, this one {len(new.local_key)}; nothing saved")
    new.save(folder)
    print(f"Saved in {folder / 'itc.json'}, with {'one open connection' if persist else 'a new connection for each question'}. "
          "It holds the key: do not copy it into a repo.")


def behaviour_from(text: str) -> Behaviour:
    """special_mode=false,dp_layout=adrycapy ..."""
    out = {}
    for part in filter(None, text.split(",")):
        name, _, value = part.partition("=")
        if name not in Behaviour.__dataclass_fields__:
            raise SystemExit(f"unknown behaviour {name!r}; known: {', '.join(Behaviour.__dataclass_fields__)}")
        out[name] = {"true": True, "false": False}.get(value.lower(), value)
        if out[name] == value and name.endswith("_s"):
            out[name] = float(value)
    return Behaviour(**out)


def simulated(behaviour: Behaviour, folder: Path, results: Path) -> Bench:
    unit = SimItc(plant=Plant(beer_c=18.0, room_c=18.0), behaviour=behaviour)
    config = ItcConfig("simulator", "none", "0" * 16)
    bench = Bench(Itc(SimDriver(unit), DpMap(), unit.clock), unit.clock, SimHands(unit), config, folder, results, unit)
    bench.unit_original = {"hd": unit.hd, "cd": unit.cd, "delay": unit.delay,
                           "alarm_high": unit.alarm_high, "alarm_low": unit.alarm_low}
    return bench


TESTS = ("t1", "t2", "t3", "t4", "t5", "t6")


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):      # ° on a Windows console
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(prog="python -m fermctl.bench", description=__doc__.splitlines()[0])
    p.add_argument("command", choices=("find", "key", "setup", *TESTS, "restore", "all"))
    p.add_argument("--sim", nargs="?", const="", metavar="BEHAVIOUR",
                   help="use the simulator; for example --sim special_mode=false,dp_layout=adrycapy")
    p.add_argument("--minutes", type=float, default=60, help="t2: how long (default 60)")
    p.add_argument("--every", type=float, default=60, help="t2: seconds between polls (default 60)")
    p.add_argument("--reconnect", action="store_true", help="a new connection for each call, not one kept open; with setup: from now on, the logger too")
    p.add_argument("--label", default="T2", help="t2: name in the report (T7 for the 24 h without internet)")
    p.add_argument("--limit-minutes", type=float, default=60, help="t5: longest time for the limit (default 60)")
    args = p.parse_args(argv)
    if args.every < 5:
        p.error("--every: at least 5 s; polling each second has made this model stop answering")

    try:
        if args.command == "find":
            find(18)
            return 0
        if args.sim is not None:
            folder = home() / "simulator"
            bench = simulated(behaviour_from(args.sim), folder, RESULTS)
            (folder / "bench-original.json").unlink(missing_ok=True)
        else:
            folder = home()
            if args.command == "setup":
                setup(folder, not args.reconnect)
                return 0
            if args.command == "key":
                key(folder, Hands())
                return 0
            if args.command == "all":
                p.error("'all' is for the simulator: on the real unit run the tests one by one")
            try:
                config = ItcConfig.load(folder)
            except FileNotFoundError:
                raise Stop("no ITC set up yet: run  python -m fermctl.bench key , or  setup  if you have the values")
            config.persist = config.persist and not args.reconnect
            driver = TuyaDriver(config.device_id, config.address, config.local_key, config.version, config.persist)
            clock = RealClock()
            bench = Bench(Itc(driver, config.dp, clock), clock, Hands(), config, folder, RESULTS)
        if args.command == "restore":
            bench.restore()
            return 0
        names = TESTS if args.command == "all" else (args.command,)
        if args.sim is not None and args.command in ("t4", "t5", "t6"):
            names = ("t3", args.command)         # the simulated unit is new each time: learn the map first
        for name in names:
            getattr(bench, name)(args)
        return 0 if all(v is not False for k, v in bench.facts.items() if k.startswith("T")) else 1
    except Stop as err:
        print(f"\n!! {err}")
        return 2
    except KeyboardInterrupt:
        print("\nStopped.")
        return 130


if __name__ == "__main__":
    sys.exit(main())
