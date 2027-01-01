"""What the logger has done, in words, until there is a page. On the Pi:  sudo fermctl-log

    fermctl-log                  how it goes, with the gaps of the last 7 days
    fermctl-log gaps DAYS        the same for another number of days
    fermctl-log every MINUTES    sample every 1 to 60 minutes, as in the page's settings
    fermctl-log use sim|itc      log the simulator, or the real ITC
    fermctl-log check            pass or fail, for fermctl-check
"""

import json
import shutil
import sys
import time
from contextlib import closing

from . import __version__
from .clock import PiClock
from .config import ItcConfig, home
from .gaps import gaps
from .logs import Refused
from .programme import in_words
from .runs import Runs
from .store import NAME, Store

DAY = 86400


def when(t: int) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t))


def long(seconds: float) -> str:
    s = round(seconds)
    if s < 120:
        return f"{s} s"
    if s < 7200:
        return f"{s / 60:.0f} min"
    return f"{s / 3600:.1f} h" if s < 2 * DAY else f"{s / DAY:.1f} days"


class Logbook:
    def __init__(self, store, clock):
        self.store = store
        self.device = store.active_device()
        self.mono = clock.mono()
        self.boot = store.one("SELECT * FROM boot WHERE key = ?", clock.boot())
        self.right = bool(self.boot and self.boot["zero_t"] is not None)
        self.now = round(self.boot["zero_t"] + self.mono) if self.right else None

    def _this_boot(self, what: str):
        return self.store.one(f"SELECT {what} FROM sample WHERE device_id = ? AND boot_id = ?",
                              self.device["id"], self.boot["id"] if self.boot else -1)

    def age(self) -> float | None:
        """Seconds since the last sample, answered or not. Works without a right clock."""
        last = self._this_boot("max(mono)")[0]
        return None if last is None else self.mono - last

    def since(self, days: float) -> tuple[int, list]:
        first = self.store.one("SELECT min(t) FROM sample WHERE device_id = ?", self.device["id"])[0]
        start = max(first or self.now, self.now - round(days * DAY))
        return start, gaps(self.store, self.device["id"], start, self.now)

    def programme(self) -> dict | None:
        """The one that is running or paused."""
        run = Runs(self.store, self).shown()["run"]
        return run if run and run["state"] in ("running", "paused") else None

    def show(self, days: float) -> list[str]:
        d, out = self.device, []
        out.append(f"Program   FermPilot {__version__}")
        out.append(f"Logging   {d['name']}, every {d['every_s'] / 60:g} min")
        r = self.store.one("SELECT * FROM sample WHERE device_id = ? ORDER BY id DESC LIMIT 1", d["id"])
        if r is None:
            return out + ["Last      nothing yet"]
        said = f"{r['temp_c']} °C, set {r['set_c']}, {r['output'] or 'output not known'}" if r["link"] == "ok" \
            else f"no answer ({r['link']})"
        age = self.age()
        ago = f"{long(age)} ago" if age is not None else "before this start of the Pi"
        out.append(f"Last      {said}; {when(r['t']) if r['t'] else 'time not known yet'}, {ago}")
        if run := self.programme():
            out.append(f"Programme  {in_words(run)}")
        if alarms := self.store.alarms(d["id"]):
            out.append(f"Alarms    the ITC beeps at {alarms[0]:g} °C and below (AL), and at {alarms[1]:g} °C and above (AH)")
        first = self._this_boot("min(mono)")[0]
        if first is not None:
            out.append(f"Start     first sample {long(first)} after power-up; the Pi has been up {long(self.mono)}")
        lost = self.store.one("SELECT count(*) FROM sample WHERE t IS NULL AND boot_id <> ?",
                              self.boot["id"] if self.boot else -1)[0]
        if lost:
            out.append(f"Untimed   {lost} samples from a start of the Pi whose clock was never set")
        if not self.right:
            held = self._this_boot("count(*)")[0]
            return out + [f"Clock     NOT SET YET (no internet?). {held} samples wait for their time, none is lost"]
        was = self.store.one("SELECT mono, detail FROM event WHERE kind = 'clock_set' AND boot_id = ? ORDER BY id LIMIT 1",
                             self.boot["id"])
        moved = json.loads(was["detail"]) if was else {}
        out.append("Clock     right" + (f": set {long(was['mono'])} after power-up, moved by {long(moved['moved_s'])}; "
                                        f"{moved['placed']} samples had waited for it" if moved.get("placed") else ""))
        copies = self.store.copies()
        size = (self.store.folder / NAME).stat().st_size / 1e6
        free = shutil.disk_usage(self.store.folder).free / 1e9
        out.append(f"Database  {size:.1f} MB, card has {free:.1f} GB free; "
                   + (f"nightly copies: {len(copies)}, newest {copies[-1].stem[8:]}" if copies else "no nightly copy yet"))
        start, found = self.since(days)
        n, again = self.store.one("SELECT count(*), coalesce(sum(tries > 1), 0) FROM sample WHERE device_id = ? AND link = 'ok'"
                                  " AND t >= ?", d["id"], start)
        span = max(1, self.now - start)
        missing = sum(g.seconds for g in found)
        out.append(f"Since     {when(start)}: {n} readings, {again} of them not at the first try; "
                   f"{100 * (1 - missing / span):.2f} % of the time covered")
        unknown = sum(not g.why for g in found)
        out.append(f"Gaps      {len(found)}" + (f", {unknown} NOT EXPLAINED" if unknown else ""))
        for g in found[-40:]:
            out.append(f"  {when(g.t0)}  {'still open' if g.open else 'to ' + when(g.t1)[11:]}, {long(g.seconds)}: "
                       + ("; ".join(g.why) or "NOT EXPLAINED"))
        if len(found) > 40:
            out.insert(-40, f"  (the last 40 of {len(found)})")
        return out

    def check(self) -> list[tuple[bool, str]]:
        age, every = self.age(), self.device["every_s"]
        out = [(age is not None and age < 2 * every + 30,
                f"logger: last sample {'none since power-up' if age is None else long(age) + ' ago'}")]
        last = self.store.one("SELECT link FROM sample WHERE device_id = ? ORDER BY id DESC LIMIT 1", self.device["id"])
        out.append((bool(last) and last["link"] == "ok", f"logger: {self.device['name']} answers"))
        if run := self.programme():
            out.append((run["why"] in ("", "you", "by_hand") and not run["failed"], f"programme: {in_words(run)}"))
        first = self._this_boot("min(mono)")[0]
        start = self.store.one("SELECT detail FROM event WHERE kind = 'start' AND boot_id = ? ORDER BY id LIMIT 1",
                               self.boot["id"] if self.boot else -1)
        if first is not None and start and json.loads(start[0])["power_up"]:     # not when it was installed since
            out.append((first < 180, f"logger: first sample {long(first)} after power-up"))
        out.append((self.right, "logger: clock set, samples have their time"))
        if self.right:
            unknown = sum(not g.why for g in self.since(7)[1])
            out.append((not unknown, f"logger: gaps of the last 7 days explained ({unknown} are not)"))
            copies = self.store.copies()
            fresh = bool(copies) and time.time() - copies[-1].stat().st_mtime < 1.5 * DAY
            new = self.now - self.store.one("SELECT coalesce(min(t), 0) FROM event")[0] < 1.5 * DAY
            out.append((fresh or new, "logger: nightly copy" + ("" if fresh else " (none yet, new here)" if new else " is missing or old")))
        return out


def main(args: list[str]) -> int:
    folder = home()
    if not (folder / NAME).exists():
        print("The logger has not run yet: there is no database.")
        return 1
    with closing(Store(folder)) as store:
        return command(args, folder, store)


def command(args: list[str], folder, store: Store) -> int:
    book = Logbook(store, PiClock())
    match args:
        case [] | ["gaps"]:
            print("\n".join(book.show(7)))
        case ["gaps", days] if days.replace(".", "", 1).isdigit():
            print("\n".join(book.show(float(days))))
        case ["every", minutes] if minutes.isdigit() and 1 <= int(minutes) <= 60:
            try:
                Runs(store, book).set({"values": {"sample_min": int(minutes)}})
            except Refused as err:
                print(f"{err} Nothing changed.")
                return 1
            print(f"{book.device['name']}: every {minutes} min from now on.")
        case ["use", "sim"]:
            store.use("sim308")
            print("The service changes to the simulator within a minute.")
        case ["use", "itc"]:
            try:
                ItcConfig.load(folder)
            except (OSError, ValueError, TypeError) as err:
                print(f"The ITC's address and key are not here ({type(err).__name__}). Nothing changed.")
                return 1
            store.use("itc308")
            print("The service changes to the ITC within a minute.")
        case ["check"]:
            results = book.check()
            for good, text in results:
                print(("PASS  " if good else "FAIL  ") + text)
            return min(100, sum(not good for good, _ in results))
        case _:
            print(__doc__)
            return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
