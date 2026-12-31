"""The service: samples the active device for ever, and does the nightly work. Started by systemd (pi/fermctl.service).

    python -m fermctl.service

One loop, no threads. Whatever goes wrong inside ends the program; systemd starts it again, and so it does
when the loop has not said "alive" for as long as WatchdogSec. What happened is in the event table.
"""

import faulthandler
import logging
import signal
import sqlite3
import sys
import time
from contextlib import suppress

from . import __version__
from .clock import PiClock
from .config import ItcConfig, home
from .driver import TuyaDriver
from .itc import MAP_SIMULATED, Itc
from .runner import Runner
from .sampler import Sampler
from .settings import current
from .sim import Plant, SimDriver, SimItc
from .store import open_store
from .systemd import notify
from .timekeeper import Timekeeper

PASS_S = 1.0                             # how often the loop looks round
NIGHT_H = 2                              # UTC
AGAIN_S = 3600                           # after a nightly copy that failed

log = logging.getLogger("fermctl")


class Service:
    def __init__(self, store, clock, make_itc, tell=notify, pass_s=PASS_S, repaired=None):
        self.store, self.clock, self.tell, self.pass_s = store, clock, tell, pass_s
        self.times = Timekeeper(store, clock)
        self._start_event(repaired)
        self.device = store.active_device()
        itc = make_itc(self.device)
        self.sampler = Sampler(itc, store, clock, self.times, self.device)
        self.runner = Runner(itc, store, clock, self.times, self.device)
        self.stop_why = None
        self._copied = None              # the day of the last nightly copy
        self._copy_not_before = float("-inf")

    def _start_event(self, repaired) -> None:
        """Say how the last run ended: it is what explains the gap before this one."""
        last = self.store.one("SELECT boot_id, kind FROM event WHERE kind IN ('start', 'stop') ORDER BY id DESC LIMIT 1")
        same = last and last["boot_id"] == self.times.boot_id
        before = ("first start" if last is None else
                  ("stopped" if same else "Pi restarted") if last["kind"] == "stop" else
                  ("program crashed or hung" if same else "power cut, or the Pi hung"))
        if repaired:
            self.times.event("repaired", **repaired)
            log.error("the database was damaged: %s", repaired)
        self.times.event("start", version=__version__, before=before, power_up=bool(last) and not same)
        log.info("start %s; before this: %s", __version__, before)

    def stop(self, why: str) -> None:
        self.stop_why = self.stop_why or why

    def alive(self) -> None:
        self.tell("WATCHDOG=1")

    def run(self) -> None:
        self.tell("READY=1")
        due = self.clock.mono()
        while not self.stop_why:
            self.alive()
            self.times.check()
            device = self.store.active_device()
            if device["id"] != self.device["id"]:
                self.stop(f"now to log {device['name']}")
                break
            if device["every_s"] != self.device["every_s"]:
                self.times.event("interval", device["id"], to_s=device["every_s"])
                due = max(self.clock.mono(), due - self.device["every_s"] + device["every_s"])
                self.device = self.sampler.device = device
            now = self.clock.mono()
            if now >= due:
                late = now - due
                if late > device["every_s"] / 4:
                    self.times.event("late", device["id"], by_s=round(late))
                    due = now            # no burst to catch up: what was missed stays a gap
                self.sampler.tick(self.alive, lambda: bool(self.stop_why), self.runner.wanted)
                self.runner.tick(self.sampler.reading, self.alive)
                self._say()
                due += device["every_s"]
                self._nightly()
            elif self.runner.waits():    # the page has just asked for something, or the samples are taken less than once a minute
                self.runner.tick(self.runner.look(), self.alive)
            self.clock.sleep(min(self.pass_s, max(0.0, due - self.clock.mono())))
        self.tell("STOPPING=1")
        self.times.event("stop", why=self.stop_why)
        log.info("stop: %s", self.stop_why)

    def _say(self) -> None:
        r, link = self.sampler.last, self.sampler.link
        text = f"{self.device['name']}: " + (f"{r.temp_c} °C, set {r.set_c}, {r.output or 'output not known'}"
                                             if r and link == "ok" else f"no reading ({link})")
        self.tell("STATUS=" + text + ("" if self.times.right else "; the clock is not set yet"))

    def _nightly(self) -> None:
        """Right after a sample, so that there is time before the next one."""
        now = self.times.utc()
        if now is None or self.clock.mono() < self._copy_not_before:
            return
        utc = time.gmtime(now)
        day = time.strftime("%Y-%m-%d", utc)
        if utc.tm_hour < NIGHT_H or day == self._copied:
            return
        if not any(c.stem == f"fermctl-{day}" for c in self.store.copies()):
            try:
                path = self.store.copy(day, self.alive)
            except (OSError, sqlite3.Error) as err:
                self.times.event("copy_failed", why=str(err))
                log.error("nightly copy: %s", err)
                self._copy_not_before = self.clock.mono() + AGAIN_S
                return
            gone = self.store.purge(now, current(self.store).keep_days)     # only after a good copy
            self.times.event("copy", file=path.name, purged=gone)
        self._copied = day


class SincePowerUp:
    """The simulated ITC lives by the time that nobody sets: a clock moved by a month must not run a month of beer."""

    def __init__(self, clock):
        self.now, self.sleep = clock.mono, clock.sleep


def make_itc(device, store, clock, folder) -> Itc:
    if device["kind"] == "sim308":
        # goes on from the last reading, or every restart would show as a jump, and its settings as changed by hand
        last = store.one("SELECT temp_c, set_c, heat_diff, cool_diff FROM sample WHERE device_id = ? AND link = 'ok' ORDER BY id DESC LIMIT 1",
                         device["id"])
        beer, set_c, hd, cd = tuple(last) if last else (18.0, 18.0, 0.3, 0.3)
        # what was written after that sample, and read back
        wrote = store.one("SELECT got_set_c, got_heat_diff, got_cool_diff FROM command WHERE device_id = ? AND state = 'ok'"
                          " AND t >= (SELECT max(t) FROM sample WHERE device_id = ? AND link = 'ok') ORDER BY id DESC LIMIT 1", device["id"], device["id"])
        set_c, hd, cd = tuple(wrote) if wrote else (set_c, hd, cd)
        unit = SimItc(SincePowerUp(clock), Plant(beer_c=beer, ferment_w=8.0, noise_c=0.03), sp=set_c, hd=hd or 0.3, cd=cd or 0.3)
        return Itc(SimDriver(unit), MAP_SIMULATED, clock)
    if device["kind"] == "itc308":
        c = ItcConfig.load(folder)
        return Itc(TuyaDriver(c.device_id, c.address, c.local_key, c.version, c.persist), c.dp, clock)
    raise ValueError(f"no adapter for a device of kind {device['kind']}")


def main() -> int:
    faulthandler.enable()                # on a watchdog's SIGABRT the journal shows where it hung
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stderr)
    folder, clock = home(), PiClock()
    store, repaired = open_store(folder, f"{int(clock.now())}")
    service = Service(store, clock, lambda device: make_itc(device, store, clock, folder), repaired=repaired)
    for n in (signal.SIGTERM, signal.SIGINT):
        signal.signal(n, lambda n, _: service.stop(signal.Signals(n).name))
    try:
        service.run()
    except Exception as err:
        with suppress(Exception):        # the store itself may be what failed
            service.times.event("error", what=f"{type(err).__name__}: {err}")
        raise
    store.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
