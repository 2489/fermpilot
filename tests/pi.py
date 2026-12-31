"""A Pi, an ITC and a beer in simulated time: what the tests of the logger share."""

import json
import logging
import tempfile
from pathlib import Path

from fermctl.itc import MAP_ESPHOME, Itc
from fermctl.service import Service
from fermctl.sim import Plant, SimClock, SimDriver, SimItc
from fermctl.store import open_store

logging.getLogger("fermctl").setLevel(logging.CRITICAL + 1)


class Killed(BaseException):
    """The program is gone from one instruction to the next: no handler, no last words."""


class PiClock:
    """The Pi's idea of time, inside the true time of `world`: wrong by `error` until it is synced."""

    def __init__(self, world):
        self.world, self.error, self.is_synced = world, 0.0, True
        self.kill_at = float("inf")
        self.boots = 0
        self.power_up()

    def power_up(self, error: float = 0.0, synced: bool = True):
        self.boots += 1
        self.zero, self.error, self.is_synced = self.world.now(), error, synced

    def sync(self):
        self.error, self.is_synced = 0.0, True

    def now(self):
        return self.world.now() + self.error

    def mono(self):
        return self.world.now() - self.zero

    def boot(self):
        return f"boot-{self.boots}"

    def synced(self):
        return self.is_synced

    def sleep(self, seconds):
        self.world.sleep(seconds)
        if self.world.now() >= self.kill_at:
            raise Killed


class Pi:
    def __init__(self, test, **unit):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        test.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.world = SimClock()
        self.start = self.world.now()
        unit.setdefault("plant", Plant(beer_c=18.0, ferment_w=8.0, noise_c=0.03))
        self.unit = SimItc(self.world, **unit)
        self.clock = PiClock(self.world)
        self.told: list[tuple[float, str]] = []
        self.service = None
        self.make_itc = lambda device: Itc(SimDriver(self.unit), MAP_ESPHOME, self.clock)
        self.store = None
        test.addCleanup(lambda: self.store and self.store.close())

    def run(self, seconds: float, end: str = "stop", pass_s: float = 15.0) -> None:
        """Start the program, let it run, and end it: "stop" asks it to, "kill" does not."""
        if self.store:
            self.store.close()
        self.store, repaired = open_store(self.folder, "test", safe=False)
        self.service = Service(self.store, self.clock, self.make_itc, self._tell, pass_s, repaired)
        until = self.world.now() + seconds
        if end == "kill":
            self.clock.kill_at = until
        else:
            self.stop_at = until
        try:
            self.service.run()
        except Killed:
            pass
        finally:
            self.clock.kill_at = self.stop_at = float("inf")

    stop_at = float("inf")
    hands = ()

    def at(self, seconds: float, what) -> None:
        """Do that so long after the beginning of the test, while the program runs: somebody at the ITC, or at the page."""
        self.hands = sorted([*self.hands, (self.start + seconds, what)], key=lambda h: h[0])

    def _tell(self, text):
        self.told.append((self.world.now(), text))
        while self.hands and self.world.now() >= self.hands[0][0]:
            self.hands.pop(0)[1]()
        if self.world.now() >= self.stop_at:
            self.service.stop("test")

    def off(self, seconds: float, **clock) -> None:
        """No power for that long, then a new start of the Pi."""
        self.world.sleep(seconds)
        self.clock.power_up(**clock)

    @property
    def device(self) -> int:
        return self.store.active_device()["id"]

    def all(self, sql, *values):
        return self.store.all(sql, *values)

    def events(self, kind) -> list[dict]:
        return [json.loads(e["detail"]) | {"t": e["t"]} for e in
                self.store.all("SELECT t, detail FROM event WHERE kind = ? ORDER BY id", kind)]
