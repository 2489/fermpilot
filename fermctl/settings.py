"""The settings of the page's *Settings* card (P5b): what may be set, within which range, and what holds now.

A setting is what its last change says, or its default. The changes are never deleted, so they are the history too. The ranges are
kept here, on the Pi, whoever asks (FC-238): a change outside them is refused, and a value that got into the database in some
other way is not obeyed. What is not in here (watchdog, tries, reading back) cannot be set.
"""

from dataclasses import dataclass, replace

from .itc import BAND_C, JUMP_C, WIDEST_C, WIDEST_JUMP_C
from .programme import SETTINGS as OF_A_PROGRAMME
from .store import KEEP_DAYS


class Wrong(ValueError):
    """Not a value for that setting. The text is for the author."""


@dataclass(frozen=True)
class Setting:
    key: str
    group: str
    label: str
    unit: str
    lo: float
    hi: float
    default: float
    places: int                          # decimals, at most
    hint: str

    def checked(self, value) -> float:
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value:
            raise Wrong(f"{self.label}: a number is missing.")
        if not self.lo <= value <= self.hi:
            raise Wrong(f"{self.label}: {value:g} is outside {self.lo:g} to {self.hi:g} {self.unit}.")
        if round(value, self.places) != value:
            raise Wrong(f"{self.label}: {f'at most {self.places} decimal' + 's' * (self.places > 1) if self.places else 'a whole number'}, not {value:g}.")
        return round(float(value), self.places) if self.places else int(value)


def _new(key: str) -> tuple:
    return OF_A_PROGRAMME[key]


AT_ONCE, NEW = "What the controller may do", "A new programme"
LIST = [
    Setting("band_lo_c", AT_ONCE, "Lowest set point", "°C", *WIDEST_C, BAND_C[0], 1, "Nothing lower is ever written to the ITC. A step of a running programme that is lower is held here"),
    Setting("band_hi_c", AT_ONCE, "Highest set point", "°C", *WIDEST_C, BAND_C[1], 1, "Nothing higher is ever written to the ITC. A step of a running programme that is higher is held here"),
    Setting("jump_c", AT_ONCE, "Ask before a jump of more than", "°C", 1, WIDEST_JUMP_C, JUMP_C, 1, "A set point that moves further than this at once, away from the beer, needs your yes"),
    Setting("heat_diff_c", AT_ONCE, "Heating difference", "°C", 0.3, 2, 0.3, 1,
            "The ITC heats when the beer is this much below the set point, or below a Temp Limit Low. A new value goes to the ITC at once, with or without a programme; one that you set at the ITC itself is left alone"),
    Setting("cool_diff_c", AT_ONCE, "Cooling difference", "°C", 0.3, 2, 0.3, 1,
            "The ITC cools when the beer is this much above the set point, or above a Temp Limit High. A new value goes to the ITC at once, with or without a programme; one that you set at the ITC itself is left alone"),
    Setting("rest_min", AT_ONCE, "The fridge rests for at least", "min", 3, 15, 5, 0,
            "After it has stopped. A write that would start it again sooner waits: the ITC's own compressor delay does not hold after a write"),
    Setting("unattended_min", "After a power cut or a lost link", "Catch up slowly if away for more than", "min", 5, 120, 15, 0, "Away for less, the set point goes straight to where it should be"),
    Setting("slow_c_h", "After a power cut or a lost link", "Catch up at", "°C/h", 0.1, 2, 0.5, 2, "At most this fast, and never by a jump"),
    Setting("failures", "After a power cut or a lost link", "Alarm and pause after failed writes in a row", "", 2, 5, 3, 0, "Each write is read back. That it did not arrive counts as failed"),
    Setting("sample_min", "Readings", "A reading every", "min", 1, 60, 1, 0, "Of the controller that is being logged. A running programme is still looked after every minute"),
    Setting("keep_days", "Readings", "Keep readings outside any log for", "days", 30, 365, KEEP_DAYS, 0, "Those in a log stay until you delete the log"),
    Setting("every_min", NEW, "Write a set point at most every", "min", *_new("every_min"), 0, "Filled in; each programme has its own, under How it is done"),
    Setting("wide_c", NEW, "In a limit, the idle side starts only after", "°C", *_new("wide_c"), 1, "Filled in; each programme has its own, under How it is done"),
    Setting("follow_c", NEW, "In a limit, follow the beer in steps of", "°C", *_new("follow_c"), 1, "Filled in; each programme has its own, under How it is done"),
    Setting("crash_c", NEW, "Cold crash", "°C", 1, 15, 2, 1, "Filled in when you choose Cold crash for a step"),
]
ALL = {s.key: s for s in LIST}

FIXED = [["Tries for each reading", "3", "2 s apart"], ["Read back after a write", "up to 3 times", "1 s apart"],
         ["A set point changed by hand counts", "when seen twice", "45 s apart or more"], ["No jump, wherever the set point was", "within 1 °C", "of the beer"],
         ["The logger is started anew", "after 2 min", "without a sign of life"], ["Differences the ITC takes", "0.3 to 15 °C", "its own range"]]


@dataclass(frozen=True)
class Values:
    """What holds now."""

    band_lo_c: float
    band_hi_c: float
    jump_c: float
    heat_diff_c: float
    cool_diff_c: float
    rest_min: int
    unattended_min: int
    slow_c_h: float
    failures: int
    sample_min: float
    keep_days: int
    every_min: int
    wide_c: float
    follow_c: float
    crash_c: float

    @property
    def band(self) -> tuple[float, float]:
        return self.band_lo_c, self.band_hi_c

    def held(self, c: float) -> float:
        return max(self.band_lo_c, min(self.band_hi_c, c))

    def of_a_programme(self) -> dict:
        """As programme.SETTINGS, with what is filled in now."""
        return {k: (lo, hi, getattr(self, k)) for k, (lo, hi, _) in OF_A_PROGRAMME.items()}


DEFAULTS = Values(**{s.key: s.default for s in LIST})


def current(store) -> Values:
    """What holds now. Whatever is in the database, never a value outside its range."""
    good = {}
    for r in store.all("SELECT key, new FROM setting_change WHERE id IN (SELECT max(id) FROM setting_change GROUP BY key)"):
        try:
            good[r["key"]] = ALL[r["key"]].checked(r["new"])
        except (KeyError, Wrong):        # of another version, or put there by hand
            pass
    good["sample_min"] = store.active_device()["every_s"] / 60      # each controller has its own; the table holds it to its range
    now = replace(DEFAULTS, **good)
    return now if now.band_lo_c < now.band_hi_c else replace(now, band_lo_c=BAND_C[0], band_hi_c=BAND_C[1])


def changed(now: Values, wanted) -> Values:
    """Now with other values, or Wrong. All or nothing."""
    if not isinstance(wanted, dict) or not wanted:
        raise Wrong("Which setting?")
    if unknown := [str(k) for k in wanted if k not in ALL]:
        raise Wrong(f"There is no such setting: {', '.join(sorted(unknown))}")
    new = replace(now, **{k: ALL[k].checked(v) for k, v in wanted.items()})
    if not new.band_lo_c < new.band_hi_c:
        raise Wrong(f"The lowest set point, {new.band_lo_c:g} °C, is not below the highest, {new.band_hi_c:g} °C.")
    return new


def differences(old: Values, new: Values) -> list[tuple[str, float, float]]:
    return [(s.key, getattr(old, s.key), getattr(new, s.key)) for s in LIST if getattr(old, s.key) != getattr(new, s.key)]
