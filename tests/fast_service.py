"""The real program in a process of its own, with a clock that runs faster. Used by test_process.py.

    FERMCTL_HOME=... python -m tests.fast_service SPEED BASE BOOT
"""

import sys
import time

from fermctl import service


class FastClock:
    speed, base, boot_key = float(sys.argv[1]), float(sys.argv[2]), sys.argv[3]

    def mono(self):
        return (time.time() - self.base) * self.speed      # the same line in every process: the Pi stays up

    def now(self):
        return 1767225600.0 + self.mono()

    def sleep(self, seconds):
        time.sleep(max(0.0, seconds) / self.speed)

    def boot(self):
        return self.boot_key

    def synced(self):
        return True


service.PiClock = FastClock
sys.exit(service.main())
