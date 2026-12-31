"""The page on this computer with made-up readings, to look at and to try. Needs no Pi, no ITC and nothing installed.

    python -m fermctl.demo [--port 8765] [--no-browser]

Two logs: one of 21 days that is still running, with a programme at work, and one of two weeks in December 2025, the days of
BrewCalc's own demo beer. The readings are made by the real logger with the simulator, which then goes on sampling every minute.
Everything is in a folder that is thrown away at the end; the controller's own data is never touched.
"""

import argparse
import logging
import math
import sys
import tempfile
import threading
import time
import webbrowser
from pathlib import Path

from .itc import MAP_SIMULATED, Itc
from .logbook import Logbook
from .runs import Runs
from .service import Service
from .sim import Plant, SimClock, SimDriver, SimItc
from .store import open_store
from .web import PORT, Page

MIN, HOUR, DAY = 60, 3600, 86400
BREWCALC = 1765045800                    # 2025-12-06 18:30 UTC: fermenter A is pitched in BrewCalc's demo records


class Beer(Plant):
    """With a fermentation that starts at `pitched`, peaks two days later and dies away, in a room with days and nights."""

    pitched = clock = None

    def advance(self, dt, output):
        t = self.clock.now()
        h = (t - self.pitched) / HOUR
        self.room_c = 17.5 + 1.6 * math.sin(2 * math.pi * (t / DAY - 0.4)) + 0.7 * math.sin(t / DAY / 2.3)
        self.ferment_w = 1.0 if h < 0 else 1 + 17 * (min(1.0, h / 30) if h < 44 else math.exp(-(h - 44) / 70))
        super().advance(dt, output)


class DemoClock:
    """The time of the world it is given, for one start of an imaginary Pi."""

    def __init__(self, world, key: str):
        self.world, self.key, self.zero = world, key, world.now()
        self.now, self.sleep = world.now, world.sleep

    def mono(self):
        return self.now() - self.zero

    def boot(self):
        return self.key

    def synced(self):
        return True


class Now:
    now = staticmethod(time.time)

    @staticmethod
    def sleep(seconds):
        time.sleep(max(0.0, seconds))


class Story:
    """Writes a stretch of beer into the store, with somebody at the ITC's buttons, or a programme from `pitched` on."""

    def __init__(self, folder: Path, start: float, pitched: float, beer_c: float, set_c: float, hands=(), down=(), programme=None):
        self.programme = programme
        self.folder, self.world, self.hands = folder, SimClock(start), sorted(hands)
        self.beer = Beer(beer_c=beer_c, noise_c=0.03)
        self.beer.pitched, self.beer.clock = pitched, self.world
        self.unit = SimItc(self.world, plant=self.beer, sp=set_c)
        self.unit.faults.down = list(down)

    def run(self, until: float, key: str, cut: bool = False) -> None:
        clock = DemoClock(self.world, key)
        store, _ = open_store(self.folder, "demo", safe=False)

        def tell(_):
            while self.hands and self.world.now() >= self.hands[0][0]:
                self.unit.hand_set(sp=self.hands.pop(0)[1])
            if self.programme and self.world.now() >= self.beer.pitched:
                runs = Runs(store, Logbook(store, clock))
                runs.start({"programme": runs.save(self.programme)["id"]})
                self.programme = None
            if self.world.now() >= until:
                service.stop("demo")

        service = Service(store, clock, lambda _: Itc(SimDriver(self.unit), MAP_SIMULATED, clock), tell, 20.0)
        service.run()
        if cut:                          # a power cut leaves no word of a stop
            store.db.execute("DELETE FROM event WHERE id = (SELECT max(id) FROM event WHERE kind = 'stop')")
        store.close()


def make(folder: Path, now: float) -> SimItc:
    """Returns the simulated ITC as it is now, to go on with."""
    logging.getLogger("fermctl").setLevel(logging.CRITICAL)
    p = BREWCALC
    old = Story(folder, p - 6 * HOUR, p, 19.0, 18.0, [(p + 3 * DAY + n * 4 * HOUR, 18.5 + 0.5 * n) for n in range(6)])
    old.run(p + 14 * DAY, "demo-1")
    store, _ = open_store(folder, "demo", safe=False)
    device = store.active_device()["id"]
    one = store.add_log(device, "Demo pale ale, primary", p, p + 14 * DAY - HOUR)
    p = round(now) // MIN * MIN - 21 * DAY - 2 * HOUR
    two = store.add_log(device, "Demo saison, primary", p)
    for log, brew, ids, notes in ((one, "demo", '["A", "B"]', "Probe taped to A, under a sponge. B stands beside it in the same fridge."),
                                  (two, "demo-saison", '["A"]', "Probe in the thermowell.")):
        store.db.execute("UPDATE log SET brew = ?, fermenters = ?, notes = ? WHERE id = ?", (brew, ids, notes, log))
    marks = [(one, BREWCALC, "Pitched A, and B a quarter of an hour later"), (one, BREWCALC + 3 * DAY, "Set point up by 0.5 °C every 4 h, to 21 °C"),
             (two, p, "Pitched, 18.2 °C"), (two, p + 1.2 * DAY, "Kräusen up to the lid"), (two, p + 12.6 * DAY, "Power back after the cut"),
             (two, p + 15 * DAY, "Dry hop, 60 g")]
    store.db.executemany("INSERT INTO annotation (log_id, t, text) VALUES (?, ?, ?)", [(log, round(t), text) for log, t, text in marks])
    store.close()
    steps = [("hold", 18, 72), ("ramp", 21, 40), ("high", 22, 248), ("ramp", 19, 24), ("hold", 19, (now - 40 * MIN - p) / HOUR - 384), ("hold", 15, None)]
    new = Story(folder, p - 6 * HOUR, p, 19.5, 18.0, down=[(p + 8.3 * DAY, p + 8.3 * DAY + 5.2 * HOUR)],
                programme={"name": "Demo saison, primary", "steps": [{"kind": k, "c": c, "h": h} for k, c, h in steps]})
    new.run(p + 12.4 * DAY, "demo-2", cut=True)
    new.world.sleep(95 * MIN)
    new.run(now, "demo-3")
    return new.unit


def go_on(folder: Path, unit: SimItc, clock: DemoClock, stopped: threading.Event) -> None:
    """The logger, a sample every minute from now on. On the Pi it is a process of its own."""
    unit.clock = unit.plant.clock = clock
    store, _ = open_store(folder, "demo", safe=False)
    service = Service(store, clock, lambda _: Itc(SimDriver(unit), MAP_SIMULATED, clock), lambda _: stopped.is_set() and service.stop("demo ends"))
    service.run()
    store.close()


def main() -> int:
    ask = argparse.ArgumentParser(description="The page with made-up readings, on this computer")
    ask.add_argument("--port", type=int, default=PORT)
    ask.add_argument("--no-browser", action="store_true")
    a = ask.parse_args()
    with tempfile.TemporaryDirectory(prefix="fermctl-demo-", ignore_cleanup_errors=True) as name:
        folder = Path(name)
        clock = DemoClock(Now, "demo-now")
        try:
            page = Page(folder, clock, a.port)
        except OSError:
            print(f"Port {a.port} is taken, perhaps by a demo that still runs in another window. Close that one, or add --port {a.port + 1}")
            return 1
        print("Making five weeks of readings, a few seconds ...", flush=True)
        unit = make(folder, time.time())
        stopped = threading.Event()
        logger = threading.Thread(target=go_on, args=(folder, unit, clock, stopped))
        logger.start()
        address = f"http://127.0.0.1:{page.server_address[1]}/"
        print(f"The page is at {address}\nLeave this window open. Ctrl+C ends the demo and throws its readings away.", flush=True)
        if not a.no_browser:
            webbrowser.open(address)
        try:
            page.serve_forever()
        except KeyboardInterrupt:
            print("Ended.")
        finally:
            stopped.set()
            logger.join()
            page.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
