"""UTC for one start of the Pi, worked out from the time since power-up (FC-222's clock check).

Everything stored carries the time since power-up, and UTC once that is known. Until the clock has been
set, readings are kept without a UTC time; the moment it is set they all get theirs, exactly.
"""

STEP_S = 2.0                             # the clock was moved by more than this: worth recording


class Timekeeper:
    def __init__(self, store, clock):
        self.store, self.clock = store, clock
        row = store.boot(clock.boot(), self._seen())
        self.boot_id, self._believed = row["id"], row["believed_t"]
        self.zero = row["zero_t"]        # UTC at power-up, None while unknown

    def _seen(self) -> float:
        return self.clock.now() - self.clock.mono()

    @property
    def right(self) -> bool:
        """Once set, right until the next start: timesyncd's file goes when timesyncd restarts, the clock does not."""
        return self.zero is not None

    def utc(self, mono: float | None = None) -> int | None:
        if self.zero is None:
            return None
        return round(self.zero + (self.clock.mono() if mono is None else mono))

    def check(self) -> None:
        seen = self._seen()
        if self.zero is None:
            if self.clock.synced():
                self.zero = seen
                placed = self.store.place(self.boot_id, seen)
                self.event("clock_set", moved_s=round(seen - self._believed), placed=placed)
        elif abs(seen - self.zero) > STEP_S:
            moved, self.zero = round(seen - self.zero), seen
            self.store.set_zero(self.boot_id, seen)
            self.event("clock_step", moved_s=moved)

    def event(self, kind: str, device_id: int | None = None, **detail) -> None:
        mono = self.clock.mono()
        self.store.add_event(self.boot_id, mono, self.utc(mono), kind, detail, device_id)
