"""The ITC adapter: the only code that knows what the data points mean, and the only way to write.

It holds the guards of FC-219 (three values, nothing else), FC-220 (band and jump) and FC-221
(read back). They sit here, below the runner and the page, so that nobody can go round them (FC-238).
"""

import threading
from dataclasses import dataclass, field, replace

from .clock import RealClock
from .driver import LinkError

BAND_C = (1.0, 35.0)        # FC-220, unless the settings say otherwise
JUMP_C = 5.0                # the same
WIDEST_C = (0.0, 40.0)      # no setting goes beyond these two
WIDEST_JUMP_C = 10.0
DIFF_C = (0.3, 15.0)        # the ITC's own range
ALARMS_C = (-60.0, 130.0)   # what AL and AH can be at all: wider than any manual says
SAME = 0.05                 # two values on a 0.1 grid are equal if closer than this


class Refused(Exception):
    """A write that the guards do not allow. Nothing was sent."""


class Changed(Refused):
    """The ITC no longer shows what the one who writes believes: somebody was at its buttons. Nothing was sent."""


IN_WORDS = {"set_c": "set point", "heat_diff": "heating difference", "cool_diff": "cooling difference"}     # for the page


class WriteFailed(Exception):
    """Sent, but the ITC does not show the new values."""


@dataclass(frozen=True)
class DpMap:
    """Which data point is which. 104 and 106 are agreed by every source; the rest is not.

    `diffs_confirmed` is set by the bench test T3 and by nothing else: until then the
    differences cannot be written (FC-219).
    """

    temp: int = 104
    set_point: int = 106
    unit: int = 101
    heat_diff: int | None = None
    cool_diff: int | None = None
    delay: int | None = None
    output: int | None = None            # one DP: "1" cooling, "2" off, "3" heating
    heating: int | None = None           # or two booleans
    cooling: int | None = None
    diffs_confirmed: bool = False
    alarm_high: int | None = 109         # the ITC's own alarms, AH and AL. Every source agrees on these two; they are only read (FC104)
    alarm_low: int | None = 110


# ESPHome's device page; the dump in tinytuya issue 659 has the same shape (117 and 118 both 5, 115 "3").
MAP_ESPHOME = DpMap(heat_diff=117, cool_diff=118, delay=108, output=115)
# adrycapy's Local Tuya table.
MAP_ADRYCAPY = DpMap(heat_diff=108, cool_diff=117, delay=115, heating=111, cooling=112)

MAP_SIMULATED = replace(MAP_ESPHOME, diffs_confirmed=True)     # there is nothing to settle about our own simulator

OUTPUT_CODES = {"0": "off", "1": "cooling", "2": "off", "3": "heating"}


@dataclass(frozen=True)
class Reading:
    t: float                             # seconds since 1970, UTC
    temp_c: float
    set_c: float
    heat_diff: float | None = None
    cool_diff: float | None = None
    delay_min: int | None = None
    output: str | None = None            # "heating", "cooling", "off", or None if not known
    raw: dict = field(default_factory=dict, compare=False)
    alarm_low: float | None = None       # AL: at or below it the ITC beeps
    alarm_high: float | None = None      # AH: at or above it


@dataclass(frozen=True)
class Values:
    """What is to be written. None leaves a value as it is."""

    set_c: float | None = None
    heat_diff: float | None = None
    cool_diff: float | None = None

    def items(self):
        return [(n, v) for n in ("set_c", "heat_diff", "cool_diff")
                if (v := getattr(self, n)) is not None]


def in_order(now: Reading, new: Values) -> list[Values]:
    """Split a change into single writes that never open a gap (design 3).

    A difference that grows goes before the set point, one that shrinks goes after it.
    """
    before, after = [], []
    for name in ("heat_diff", "cool_diff"):
        value = getattr(new, name)
        if value is None:
            continue
        old = getattr(now, name)
        if old is not None and abs(old - value) < SAME:
            continue
        (before if old is None or value > old else after).append(Values(**{name: value}))
    middle = [] if new.set_c is None or abs(new.set_c - now.set_c) < SAME else [Values(set_c=new.set_c)]
    return before + middle + after


class Itc:
    def __init__(self, driver, dp: DpMap = DpMap(), clock=None, band=BAND_C, jump=JUMP_C,
                 settle_s: float = 1.0, read_back_tries: int = 3):
        self._driver = driver
        self._dp = dp
        self._clock = clock or RealClock()
        self._band = band
        self._jump = jump
        self._settle_s = settle_s
        self._tries = read_back_tries
        self._lock = threading.RLock()       # one connection, one user at a time
        self.failed_writes = 0               # in a row (FC-221)

    @property
    def dp(self) -> DpMap:
        return self._dp

    def use_map(self, dp: DpMap) -> None:
        with self._lock:
            self._dp = dp

    def guard(self, band, jump: float) -> None:
        """The band and the jump of the settings, inside what no setting can change."""
        lo, hi = band
        if not WIDEST_C[0] <= lo < hi <= WIDEST_C[1] or not 0 < jump <= WIDEST_JUMP_C:
            raise ValueError(f"no guards: {band}, {jump}")
        with self._lock:
            self._band, self._jump = (lo, hi), jump

    # reading ---------------------------------------------------------------------------------

    def read(self) -> Reading:
        with self._lock:
            raw = self._driver.status()
            return self._decode(raw)

    def _decode(self, raw: dict) -> Reading:
        dp = self._dp
        if raw.get(dp.temp) is None or raw.get(dp.set_point) is None:
            raise LinkError(f"incomplete reply: data points {sorted(raw)}", "incomplete")
        if raw.get(dp.unit, "C") not in ("C", "c"):
            raise LinkError("the ITC is set to Fahrenheit: set it to °C on the unit", "unit")

        def tenth(n):
            v = raw.get(n) if n is not None else None
            return None if v is None or isinstance(v, bool) else round(int(v) / 10, 1)

        output = None
        if dp.output is not None:
            output = OUTPUT_CODES.get(str(raw.get(dp.output)))
        elif dp.heating is not None and dp.cooling is not None:
            hot, cold = raw.get(dp.heating), raw.get(dp.cooling)
            if hot is not None and cold is not None:
                output = "heating" if hot else "cooling" if cold else "off"
        low, high = tenth(dp.alarm_low), tenth(dp.alarm_high)
        if low is None or high is None or not ALARMS_C[0] <= low < high <= ALARMS_C[1]:
            low = high = None                # one alone, or two that make no sense: rather nothing than a wrong word about an alarm
        delay = raw.get(dp.delay) if dp.delay is not None else None
        return Reading(self._clock.now(), tenth(dp.temp), tenth(dp.set_point), tenth(dp.heat_diff),
                       tenth(dp.cool_diff), None if delay is None else int(delay), output, dict(raw), low, high)

    # writing ---------------------------------------------------------------------------------

    def write(self, new: Values, confirm_jump: bool = False, together: bool = False, only_if=None) -> Reading:
        """Write up to three values, read them back and return that reading.

        together=False sends one value at a time in the safe order; True sends one command,
        for a unit that has shown it takes one (T4). only_if(reading): asked of the reading just before the first write,
        so that a value set by hand a moment ago is not written over (FC-216).
        """
        with self._lock:
            now = self.read()                # the present set point decides what is a jump
            if only_if and not only_if(now):
                raise Changed("the ITC shows other values than before")
            new = self._checked(now, new, confirm_jump)
            steps = in_order(now, new)
            if together and len(steps) > 1:
                steps = [replace(new)]
            for step in steps:
                now = self._send(step)
            return now

    def _checked(self, now: Reading, new: Values, confirm_jump: bool) -> Values:
        out = {}
        for name, value in new.items():
            if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value:
                raise Refused(f"{name}: {value!r} is not a number")
            value = round(value, 1)
            if name == "set_c":
                lo, hi = self._band
                if not lo <= value <= hi:
                    raise Refused(f"set point {value} °C is outside {lo:g} to {hi:g} °C")
                if abs(value - now.set_c) > self._jump + 1e-9 and not confirm_jump:
                    raise Refused(f"set point {now.set_c} to {value} °C is a jump above "
                                  f"{self._jump:g} °C and was not confirmed")
            else:
                if not self._dp.diffs_confirmed:
                    raise Refused("the differences cannot be written before test T3 has settled which is which")
                if getattr(self._dp, name) is None:
                    raise Refused(f"no data point known for {name}")
                lo, hi = DIFF_C
                if not lo <= value <= hi:
                    raise Refused(f"{name} {value} °C is outside {lo:g} to {hi:g} °C")
            out[name] = value
        if not out:
            raise Refused("nothing to write")
        return Values(**out)

    def _send(self, step: Values) -> Reading:
        numbers = {"set_c": self._dp.set_point, "heat_diff": self._dp.heat_diff, "cool_diff": self._dp.cool_diff}
        dps = {numbers[name]: round(value * 10) for name, value in step.items()}
        trouble = None
        try:
            self._driver.write(dps)
        except LinkError as err:
            trouble = err                    # it may have landed all the same: the reading decides
        seen = None
        for _ in range(self._tries):
            self._clock.sleep(self._settle_s)
            try:
                seen = self.read()
            except LinkError as err:
                trouble = trouble or err
                continue
            if all(getattr(seen, n) is not None and abs(getattr(seen, n) - v) < SAME for n, v in step.items()):
                self.failed_writes = 0
                return seen
        self.failed_writes += 1
        asked = ", ".join(f"{IN_WORDS[n]} {v:.1f} °C" for n, v in step.items())
        back = {n: getattr(seen, n, None) for n, _ in step.items()}
        shown = "nothing read back" if seen is None else \
            "read back " + ", ".join(f"{IN_WORDS[n]} " + ("not known" if v is None else f"{v:.1f} °C") for n, v in back.items())
        raise WriteFailed(f"asked for {asked}; {shown}" + (f" ({trouble})" if trouble else ""))

    def close(self) -> None:
        with self._lock:
            self._driver.close()
