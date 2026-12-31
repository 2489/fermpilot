"""A simulated ITC-308-WIFI with a vessel, a mini fridge and a heating mat.

It speaks raw data points, like the real unit, so the adapter, the bench script and later the runner
run unchanged against it. What it is for: does the software do the right thing, in every fault?
What it is not: a prediction of this fermenter. The thermal figures are assumed (Plant), and the
behaviours that the bench must settle are switches (Behaviour), so that both answers can be tested.
"""

import random
from dataclasses import dataclass, field

from .clock import SimClock
from .driver import KEY_OR_VERSION, KeyRefused, LinkError

DT = 5.0                                 # s, integration step


@dataclass
class Plant:
    """Beer, air in the fridge, room. Assumed figures for about 20 L in a mini fridge."""

    beer_c: float = 18.0
    air_c: float | None = None           # None: same as the beer
    room_c: float = 20.0
    ferment_w: float = 0.0               # heat of fermentation
    beer_j_k: float = 84000.0            # 20 L of water
    air_j_k: float = 8000.0              # air, walls, shelves
    beer_air_w_k: float = 4.0
    air_room_w_k: float = 1.2
    mat_w: float = 30.0
    mat_to_beer: float = 0.8             # the rest warms the air
    fridge_w: float = 70.0               # heat taken out while the compressor runs
    probe_tau_s: float = 300.0           # taped to the vessel
    probe_air: float = 0.1               # share of air temperature that the probe sees
    noise_c: float = 0.0                 # standard deviation of one reading

    def __post_init__(self):
        if self.air_c is None:
            self.air_c = self.beer_c
        self.probe_c = self._seen()

    def _seen(self) -> float:
        return (1 - self.probe_air) * self.beer_c + self.probe_air * self.air_c

    def advance(self, dt: float, output: str) -> None:
        mat = self.mat_w if output == "heating" else 0.0
        fridge = self.fridge_w if output == "cooling" else 0.0
        flow = self.beer_air_w_k * (self.air_c - self.beer_c)
        self.beer_c += dt * (mat * self.mat_to_beer + self.ferment_w + flow) / self.beer_j_k
        self.air_c += dt * (mat * (1 - self.mat_to_beer) - fridge - flow
                            + self.air_room_w_k * (self.room_c - self.air_c)) / self.air_j_k
        self.probe_c += dt * (self._seen() - self.probe_c) / self.probe_tau_s


@dataclass
class Behaviour:
    """What is not known for certain about the unit. The bench settles each one."""

    special_mode: bool = True            # a new set point is chased at once, ignoring HD and CD (T5)
    chase_skips_delay: bool = True       # and the chase ignores the compressor delay (T5: so it does, 2026-12-29)
    dp_layout: str = "esphome"           # or "adrycapy" (T3)
    off_code: str = "0"                  # of data point 115: the author's unit says 0 (T1), most lists say 2, tuya-local takes both
    many_dps: bool = True                # one command may carry several values; False: only the first counts
    factory_s: float = 0.0               # seconds on factory settings after power-up (T6)
    boot_s: float = 20.0                 # from power-up to the link being back
    needs_cloud: bool = False            # stops answering without internet (T7)
    cloud_patience_s: float = 3600.0     # ... after this long
    wedges_after_s: float | None = None  # answers 914 from then on, until a power cycle (tinytuya issue 659)


@dataclass
class Faults:
    down: list = field(default_factory=list)  # [(from, to)] in clock time: no link
    lose_reply: float = 0.0              # chance that a call gets no answer; a write still lands
    ignore_writes: bool = False          # acknowledged, but nothing changes
    internet: bool = True


@dataclass
class Event:
    t: float
    what: str


FACTORY = {"sp": 25.0, "hd": 2.0, "cd": 2.0, "delay": 3}


class SimItc:
    """The unit itself: its settings, its control loop and its buttons."""

    def __init__(self, clock: SimClock | None = None, plant: Plant | None = None,
                 behaviour: Behaviour | None = None, faults: Faults | None = None,
                 sp: float = 18.0, hd: float = 0.3, cd: float = 0.3, delay: int = 2, seed: int = 1):
        self.clock = clock or SimClock()
        self.plant = plant or Plant()
        self.behaviour = behaviour or Behaviour()
        self.faults = faults or Faults()
        self.sp, self.hd, self.cd, self.delay = sp, hd, cd, delay
        self.alarm_high, self.alarm_low = 100.0, -40.0
        self.output = "off"
        self.events: list[Event] = []
        self.on_s = {"heating": 0.0, "cooling": 0.0}
        self.starts = {"heating": 0, "cooling": 0}
        self.powered = True
        self._random = random.Random(seed)
        self._t = self.clock.now()
        self._chase: str | None = None
        self._cool_off_at = float("-inf")
        self._link_since = self._t
        self._factory_until = float("-inf")
        self._no_internet_since: float | None = None
        self._read_c = self._quantise()

    # time ------------------------------------------------------------------------------------

    def catch_up(self) -> None:
        now = self.clock.now()
        while self._t < now - 1e-9:
            dt = min(DT, now - self._t)
            self.plant.advance(dt, self.output)
            if self.output != "off":
                self.on_s[self.output] += dt
            self._t += dt
            self._read_c = self._quantise()
            self._control()

    def _quantise(self) -> float:
        noise = self._random.gauss(0, self.plant.noise_c) if self.plant.noise_c else 0.0
        return round(self.plant.probe_c + noise, 1)

    def _settings(self) -> tuple[float, float, float, int]:
        if self._t < self._factory_until:
            return FACTORY["sp"], FACTORY["hd"], FACTORY["cd"], FACTORY["delay"]
        return self.sp, self.hd, self.cd, self.delay

    def _control(self) -> None:
        if not self.powered:
            return
        sp, hd, cd, delay = self._settings()
        temp = self._read_c
        if self._chase == "heating" and temp >= sp or self._chase == "cooling" and temp <= sp:
            self._chase = None
            self._switch("off")
            return
        if self._chase:
            want = self._chase
        elif self.output == "heating":
            want = "heating" if temp < sp else "off"
        elif self.output == "cooling":
            want = "cooling" if temp > sp else "off"
        elif temp <= sp - hd + 1e-6:
            want = "heating"
        elif temp >= sp + cd - 1e-6:
            want = "cooling"
        else:
            want = "off"
        if want == "cooling" and self.output != "cooling":
            waiting = self._t < self._cool_off_at + delay * 60
            if waiting and not (self._chase and self.behaviour.chase_skips_delay):
                want = "off"
        self._switch(want)

    def _switch(self, to: str) -> None:
        if to == self.output:
            return
        if self.output == "cooling":
            self._cool_off_at = self._t
        if to != "off":
            self.starts[to] += 1
        self.output = to
        self.events.append(Event(self._t, to))

    def _new_set_point(self, value: float) -> None:
        changed = abs(value - self.sp) > 0.01
        self.sp = value
        if changed and self.behaviour.special_mode:
            self._chase = "heating" if self._read_c < value else "cooling" if self._read_c > value else None
        elif changed:
            self._chase = None

    # hands -----------------------------------------------------------------------------------

    def hand_set(self, sp=None, hd=None, cd=None, delay=None, alarm_high=None, alarm_low=None) -> None:
        """Somebody at the unit's buttons."""
        self.catch_up()
        if hd is not None:
            self.hd = hd
        if cd is not None:
            self.cd = cd
        if delay is not None:
            self.delay = delay
        if alarm_high is not None:
            self.alarm_high = alarm_high
        if alarm_low is not None:
            self.alarm_low = alarm_low
        if sp is not None:
            self._new_set_point(sp)
        self._control()

    def power(self, on: bool) -> None:
        self.catch_up()
        if on and not self.powered:
            self._link_since = self._t + self.behaviour.boot_s
            self._factory_until = self._t + self.behaviour.factory_s
            self._cool_off_at = self._t          # the delay also counts from power-up
        if not on:
            self._switch("off")
            self._chase = None
        self.powered = on
        self._control()

    def internet(self, on: bool) -> None:
        self.catch_up()
        self.faults.internet = on
        self._no_internet_since = None if on else self._t

    # link ------------------------------------------------------------------------------------

    def link_error(self) -> LinkError | None:
        now, b = self.clock.now(), self.behaviour
        if not self.powered or now < self._link_since or any(a <= now < z for a, z in self.faults.down):
            return LinkError("Network Error: Device Unreachable (905)", "905")
        if b.wedges_after_s is not None and now - self._link_since >= b.wedges_after_s:
            return KeyRefused("Check device key or version (914)", KEY_OR_VERSION)
        if b.needs_cloud and self._no_internet_since is not None \
                and now - self._no_internet_since >= b.cloud_patience_s:
            return LinkError("Timeout Waiting for Device (902)", "902")
        return None

    def data_points(self) -> dict[int, object]:
        sp, hd, cd, delay = self._settings()
        temp = self._read_c
        dps: dict[int, object] = {
            12: 0, 101: "C", 102: 0, 104: round(temp * 10), 106: round(sp * 10),
            109: round(self.alarm_high * 10), 110: round(self.alarm_low * 10),
            116: round((temp * 1.8 + 32) * 10)}
        if self.behaviour.dp_layout == "esphome":
            code = {"cooling": "1", "off": self.behaviour.off_code, "heating": "3"}[self.output]
            dps |= {108: delay, 111: False, 112: False, 113: False, 115: code,
                    117: round(hd * 10), 118: round(cd * 10)}
        else:
            dps |= {108: round(hd * 10), 111: self.output == "heating", 112: self.output == "cooling",
                    113: False, 115: delay, 117: round(cd * 10)}
        return dps

    def set_data_points(self, dps: dict[int, object]) -> None:
        esphome = self.behaviour.dp_layout == "esphome"
        hd_dp, cd_dp, delay_dp = (117, 118, 108) if esphome else (108, 117, 115)
        for n, value in list(dps.items())[:None if self.behaviour.many_dps else 1]:
            if n == 106 and -500 <= value <= 999:
                self._new_set_point(value / 10)
            elif n == hd_dp and 3 <= value <= 150:
                self.hd = value / 10
            elif n == cd_dp and 3 <= value <= 150:
                self.cd = value / 10
            elif n == delay_dp and 0 <= value <= 10:
                self.delay = value
        self._control()


class SimDriver:
    """The same interface as TuyaDriver, in front of a SimItc."""

    def __init__(self, unit: SimItc):
        self.unit = unit
        self.writes: list[tuple[float, dict]] = []

    def _call(self) -> bool:
        """Raise if the link is down; return whether the answer gets lost."""
        self.unit.catch_up()
        if err := self.unit.link_error():
            raise err
        f = self.unit.faults
        return bool(f.lose_reply) and self.unit._random.random() < f.lose_reply

    def status(self) -> dict[int, object]:
        if self._call():
            raise LinkError("Timeout Waiting for Device (902)", "902")
        return self.unit.data_points()

    def write(self, dps: dict[int, object]) -> None:
        lost = self._call()
        self.writes.append((self.unit.clock.now(), dict(dps)))
        if not self.unit.faults.ignore_writes:
            self.unit.set_data_points(dps)
        if lost:
            raise LinkError("Timeout Waiting for Device (902)", "902")

    def close(self) -> None:
        pass
