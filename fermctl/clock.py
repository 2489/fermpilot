"""Time, as a thing that can be replaced: real for the ITC, simulated for the tests and the rehearsal."""

import time
from pathlib import Path


class RealClock:
    def now(self) -> float:
        """Seconds since 1970, UTC."""
        return time.time()

    def sleep(self, seconds: float) -> None:
        time.sleep(max(0.0, seconds))


class PiClock(RealClock):
    """The Pi has no clock of its own: after a power cut now() is wrong until the internet has set it.

    mono() counts from power-up and is never set, so the service keeps its rhythm by it, and works out
    afterwards when a reading was taken (timekeeper.py).
    """

    # Touched by systemd-timesyncd at each success. In /run, so a start of the Pi begins without it.
    SYNCED = Path("/run/systemd/timesync/synchronized")

    def mono(self) -> float:
        return time.clock_gettime(time.CLOCK_BOOTTIME)

    def boot(self) -> str:
        """Another one at each start of the Pi."""
        return Path("/proc/sys/kernel/random/boot_id").read_text().strip()

    def synced(self) -> bool:
        return self.SYNCED.exists()


class SimClock:
    """Starts at 2026-01-01T00:00:00Z and moves only when somebody sleeps."""

    def __init__(self, start: float = 1767225600.0):
        self._now = start

    def now(self) -> float:
        return self._now

    def sleep(self, seconds: float) -> None:
        self._now += max(0.0, seconds)
