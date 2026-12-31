"""The runner: once a minute, what the ITC should have now, and one write if that is due (design 2 and 3).

It lives in the logger's loop, so there is one connection and one order of things. What it needs to go on after a crash or
a power cut is in the database: `run` (where the programme stands) and `command` (every write). The page changes a run in
the database only; the logger sees that within a second. The settings (settings.py)
are read at each tick, so a new value holds for a running programme too. The guards on what may be written are in the adapter (itc.py).
"""

import json
import logging
import sqlite3

from .driver import LinkError
from .itc import SAME, Changed, Refused, Values, WriteFailed
from .limits import Limit
from .programme import LIMITS, NEAR_C, locate, ramp_from, seconds, target
from .settings import current
from .store import WAITS

TICK_S = 60
SLOW_WAS_C_H = 0.5                       # of a run that was catching up before this was a setting
BEER_AT_S = 900                          # a reading no further than this from a moment tells the beer's temperature then
AGAIN_S = 45                             # a strange value counts as set by hand when it is still there this much later
STALE_S = 600                            # a button pressed on the page is not obeyed later than this
NOISE_C = 0.25                           # the ITC's next reading may be this much above the last, and it goes by its own
BLIND_S = 180                            # no reading for longer than this: nobody knows what the fridge did meanwhile
PRESSED_S = 900                          # a ramp's small step counts as what the author has just asked for no longer than this
HELD_BACK_S = 7200                       # the last value of a programme waits for the beer no longer than this

log = logging.getLogger("fermctl")


class Overtaken(Exception):
    """The page has changed the run meanwhile."""


class Runner:
    def __init__(self, itc, store, clock, times, device):
        self.itc, self.store, self.clock, self.times, self.device = itc, store, clock, times, device
        self.begun = clock.mono()
        self.last_t = None               # UTC of the last look at the ITC with the programme in control, in this life of the program
        self.odd = None                  # when a value was first seen that nobody here has written
        self.next, self.seen = float("-inf"), None
        self.later = False               # a difference to write with no programme running, as soon as the fridge has rested
        self.looked = self.off_since = None      # the last look at the ITC, and since when the fridge is known to be off (None: it runs)
        self.set = current(store)        # the settings, as of this tick
        store.db.execute("UPDATE device SET limits = ? WHERE id = ?", (int(itc.dp.diffs_confirmed), device["id"]))
        for r in store.all("SELECT * FROM run WHERE state = 'running' AND device_id <> ?", device["id"]):
            now = times.utc()
            store.change_run(r["id"], r["rev"], {"state": "paused", "why": "device", "paused_t": now or r["step_t0"]})

    # when ------------------------------------------------------------------------------------

    def _marks(self):
        run = self.store.present_run(self.device["id"])
        asked = self.store.one("SELECT max(id) FROM command WHERE device_id = ? AND state = 'asked'", self.device["id"])[0]
        turned = self.store.one("SELECT max(id) FROM setting_change")[0]
        return (run["id"], run["rev"]) if run and run["state"] == "running" else None, asked, turned

    def waits(self) -> bool:
        """Is there something to do between two samples?"""
        marks = self._marks()
        return marks != self.seen or (self.later or marks[:2] != (None, None)) and self.clock.mono() >= self.next

    def look(self):
        try:
            return self.itc.read()
        except Exception as err:         # as in the sampler: whatever it is, it is no answer
            log.debug("runner: %s", err)
            self.itc.close()
            return None

    def wanted(self) -> tuple[str | None, float | None]:
        """What the programme wants at this moment, for the sample: the kind of step and °C."""
        run, now = self.store.present_run(self.device["id"]), self.times.utc()
        if run is None or run["state"] != "running" or now is None or now < run["step_t0"]:
            return None, None
        steps = json.loads(run["steps"])
        i, t0, _ = locate(steps, run["step"], run["step_t0"], now)
        begin = run["from_c"] if i == run["step"] and run["from_c"] is not None else ramp_from(steps, i, run["start_c"])
        c = target(steps[i], begin, t0, now)
        return (None, None) if c is None else (steps[i]["kind"], round(c, 2))

    # the tick --------------------------------------------------------------------------------

    def tick(self, reading, alive=lambda: None) -> None:
        """reading: just taken; None if the ITC did not answer."""
        self.next = self.clock.mono() + TICK_S
        self.seen = self._marks()
        now = self.times.utc()
        if reading is not None:
            self._fridge(reading, now)
        if now is None or reading is None:            # 222: nothing without the right time
            self.odd = None
            return
        alive()
        self.set = current(self.store)
        self.itc.guard(self.set.band, self.set.jump_c)
        run = None
        try:
            self._release(now, reading)
            run = self.store.present_run(self.device["id"])
            run = dict(run) if run else None
            if run and run["state"] == "running" and now >= run["step_t0"]:
                self._control(run, now, reading)
            elif not run or run["state"] != "running":
                self.last_t = self.odd = None
                self._no_programme(now, reading)
        except Overtaken:
            self.seen = None                          # look again at once
            return
        except LinkError as err:                      # it was gone before anything was sent
            log.info("runner: %s", err)
            self.itc.close()
        alive()
        # as this program left it: what the page changes from now on, or has changed meanwhile, is seen as new
        self.seen = (run["id"], run["rev"]) if run and run["state"] == "running" else None, *self.seen[1:]

    def _save(self, run: dict, **new) -> None:
        if not self.store.change_run(run["id"], run["rev"], new):
            raise Overtaken
        run.update(new, rev=run["rev"] + 1)

    def _event(self, what: str, run: dict, **more) -> None:
        self.times.event(what, self.device["id"], run=run["id"], name=run["name"], **more)

    def _pause(self, run: dict, now: int, why: str, **detail) -> None:
        self._save(run, state="paused", why=why, detail=json.dumps(detail, ensure_ascii=False), paused_t=now)
        self._event("run_pause", run, why=why, **detail)
        self.last_t = self.odd = None
        log.warning("programme %s paused: %s %s", run["name"], why, detail)

    def _control(self, run: dict, now: int, reading) -> None:
        if not run["taken"]:                          # the author has just pressed something: whatever the ITC has is where we begin
            with self.store.tx():
                self._save(run, taken=1, failed=0, slow_t=None, slow_c=None)
                self.store.add_command(self.device["id"], now, "taken", "ok", run["id"], run["step"], reading.temp_c, got=reading)
            self.odd = None
        elif self._strange(run["id"], reading):
            if self.odd is None:                      # once is not enough: some units show their factory settings for a moment
                self.odd = self.clock.mono()
            elif self.clock.mono() - self.odd >= AGAIN_S:
                self._pause(run, now, "by_hand", set_c=reading.set_c, heat_diff=reading.heat_diff, cool_diff=reading.cool_diff,
                            was=self._believed(run["id"]))
            return
        else:
            self.odd = None
            before = self.last_t if self.last_t is not None else self._in_control_until(run)
            if before is not None and now - before > self.set.unattended_min * 60:
                begin = reading.temp_c if self._widened(reading) else reading.set_c
                self._save(run, slow_t=now, slow_c=begin, slow_c_h=self.set.slow_c_h)
                self._event("run_catch_up", run, away_s=now - before, from_c=begin)
        self.last_t = now
        steps = json.loads(run["steps"])
        over = self._advance(run, steps, now, reading)
        step = steps[run["step"]]
        if step["kind"] in LIMITS:
            self._limit(run, step, now, reading, over)
        else:
            self._full(run, step, now, reading, over)

    def _in_control_until(self, run: dict) -> int | None:
        """The last time an earlier life of this program had the programme in hand."""
        begun = self.times.utc(self.begun)
        times = [self.store.one("SELECT max(t) FROM sample WHERE device_id = ? AND t >= ? AND t < ? AND link = 'ok' AND target_c IS NOT NULL",
                                self.device["id"], run["t0"], begun)[0],
                 self.store.one("SELECT max(t) FROM command WHERE run_id = ? AND t < ?", run["id"], begun)[0]]
        return max((t for t in times if t is not None), default=None)

    def _advance(self, run: dict, steps: list, now: int, reading) -> bool:
        i, t0, over = locate(steps, run["step"], run["step_t0"], now)
        came = i != run["step"]                       # by itself, and not by a skip
        if came:
            self._save(run, step=i, step_t0=t0, from_c=None)
            self._event("run_step", run, step=i + 1, now=steps[i]["kind"])
        if steps[i]["kind"] == "ramp" and run["from_c"] is None:
            begin = ramp_from(steps, i, run["start_c"]) if came or i == 0 else None if self._widened(reading) else reading.set_c
            if begin is None:
                begin = self._beer_at(t0, now, reading) if came or i == 0 else reading.temp_c
            self._save(run, from_c=begin)
        return over

    def _beer_at(self, t: int, now: int, reading) -> float:
        row = None if now - t < 2 * TICK_S else self.store.one(
            "SELECT temp_c FROM sample WHERE device_id = ? AND link = 'ok' AND t BETWEEN ? AND ? ORDER BY abs(t - ?) LIMIT 1",
            self.device["id"], t - BEER_AT_S, t + BEER_AT_S, t)
        return row["temp_c"] if row else reading.temp_c

    # what the ITC should have ----------------------------------------------------------------

    def _limit(self, run: dict, step: dict, now: int, reading, over: bool) -> None:
        if run["slow_t"] is not None:                 # a limit moves nothing towards a target
            self._save(run, slow_t=None, slow_c=None)
        if over:
            return self._finish(run, now)
        entered = self.store.one("SELECT 1 FROM command WHERE run_id = ? AND kind = 'limit' AND state = 'ok' AND step = ? AND id > "
                                 "(SELECT max(id) FROM command WHERE run_id = ? AND kind = 'taken')", run["id"], run["step"], run["id"])
        guard = self.set.cool_diff_c if step["kind"] == "high" else self.set.heat_diff_c
        new = Limit(step["kind"], self.set.held(step["c"]), run["follow_c"], run["wide_c"], guard, self.set.band).values(reading.temp_c, reading.set_c if entered else None)
        if not entered or any(abs(getattr(reading, n) - v) >= SAME for n, v in new.items() if getattr(reading, n) is not None):
            self._write(run, "limit", new, now, reading)
        else:
            self._nothing_waits(run)

    def _full(self, run: dict, step: dict, now: int, reading, over: bool) -> None:
        c, widened, jump = self.set.held(target(step, run["from_c"], run["step_t0"], now)), self._widened(reading), self.set.jump_c
        if run["slow_t"] is not None:
            rate = run["slow_c_h"] or SLOW_WAS_C_H
            room = rate * (now - run["slow_t"]) / 3600
            held = max(run["slow_c"] - room, min(run["slow_c"] + room, c))
            if rate != self.set.slow_c_h:             # another rate from here on, not as if it had been so all the time
                self._save(run, slow_t=now, slow_c=held, slow_c_h=self.set.slow_c_h)
            if not widened:                           # never by a jump, however long the interval and small the jump
                held = max(reading.set_c - jump, min(reading.set_c + jump, held))
            if abs(held - c) < SAME:
                self._save(run, slow_t=None, slow_c=None)
            else:
                c = held
        sp = round(self.set.held(c), 1)
        same = abs(sp - reading.set_c) < SAME
        if not widened and (new := self._new_diffs(reading)):
            return self._write(run, "set", new, now, reading)
        if same and not widened:
            self._nothing_waits(run)
            if over and run["slow_t"] is None:
                self._finish(run, now)
            return
        if not widened:                               # after a limit both differences go back at once, whatever the interval
            last = self.store.one("SELECT kind, t FROM command WHERE run_id = ? AND state = 'ok' AND (kind = 'taken' OR set_c IS NOT NULL)"
                                  " ORDER BY id DESC LIMIT 1", run["id"])
            on_its_way = step["kind"] == "ramp" or run["slow_t"] is not None
            pressed = self._band_changed_since(last["t"]) or last["kind"] == "taken" and (not on_its_way or now - last["t"] <= PRESSED_S)
            if last["kind"] == "set" and not over and now - last["t"] < run["every_min"] * 60 - TICK_S / 2 \
                    and not (on_its_way and abs(sp - reading.set_c) > jump - SAME) \
                    and not pressed:                  # sooner, before waiting makes a jump of it, or because the author has just pressed it
                return
            if not pressed and (starts := self._wrong_way(sp, reading)) and not (over and now - run["step_t0"] - seconds(step) > HELD_BACK_S):
                return self._waits(run, "set", Values(sp), now, reading, f"the beer is {starts[0]} it, so the {starts[1]} would start for a small step")
        self._write(run, "set", Values(sp, self.set.heat_diff_c, self.set.cool_diff_c) if widened else Values(sp), now, reading)

    def _band_changed_since(self, t: int) -> bool:
        return self.store.one("SELECT 1 FROM setting_change WHERE key IN ('band_lo_c', 'band_hi_c') AND t >= ? LIMIT 1", t) is not None

    def _new_diffs(self, reading) -> Values | None:
        """The differences whose setting has changed since they were given to the ITC. What has not is the author's (FC41)."""
        if not self.itc.dp.diffs_confirmed or reading.heat_diff is None or reading.cool_diff is None:
            return None
        given = self.store.one("SELECT heat_diff_c, cool_diff_c FROM device WHERE id = ?", self.device["id"])
        heat = self.set.heat_diff_c if abs(given["heat_diff_c"] - self.set.heat_diff_c) >= SAME else None
        cool = self.set.cool_diff_c if abs(given["cool_diff_c"] - self.set.cool_diff_c) >= SAME else None
        there = Values(None, heat if heat is not None and abs(reading.heat_diff - heat) < SAME else None,
                       cool if cool is not None and abs(reading.cool_diff - cool) < SAME else None)
        self._diffs_given(there)                      # it has them already
        new = Values(None, None if there.heat_diff is not None else heat, None if there.cool_diff is not None else cool)
        return new if new.items() else None

    def _diffs_given(self, new: Values) -> None:
        for column, c in (("heat_diff_c", new.heat_diff), ("cool_diff_c", new.cool_diff)):
            if c is not None:
                self.store.db.execute(f"UPDATE device SET {column} = ? WHERE id = ?", (c, self.device["id"]))

    def _wrong_way(self, sp: float, reading) -> tuple[str, str] | None:
        """The ITC drives to a new set point at once (special mode). Going up with the beer a little above it, that would start
        the fridge; going down with the beer a little below it, the mat. Such a write waits (design 2, step 5), unless the author
        has just asked for it, or what it would start runs already."""
        beer = reading.temp_c
        if sp > reading.set_c:
            wrong = reading.output != "cooling" and sp + SAME < beer < sp + (reading.cool_diff or self.set.cool_diff_c) - SAME
            return ("a little above", "fridge") if wrong else None
        wrong = reading.output != "heating" and sp - (reading.heat_diff or self.set.heat_diff_c) + SAME < beer < sp - SAME
        return ("a little below", "mat") if wrong else None

    def _widened(self, reading) -> bool:
        """Are the differences on the ITC still those of a limit? Its own (narrow) ones are the author's otherwise, and left alone."""
        if reading.heat_diff is None or reading.cool_diff is None:
            return False
        # one of the two alone is written in full control only, so whatever became of it, no limit has widened them
        last = self.store.one("SELECT kind, state FROM command WHERE device_id = ? AND heat_diff IS NOT NULL AND cool_diff IS NOT NULL AND state IN ('sent', 'ok', 'failed')"
                              " ORDER BY id DESC LIMIT 1", self.device["id"])
        return bool(last) and (last["kind"] == "limit" or last["state"] != "ok") \
            and (abs(reading.heat_diff - self.set.heat_diff_c) >= SAME or abs(reading.cool_diff - self.set.cool_diff_c) >= SAME)

    # the fridge's rest (R2) ------------------------------------------------------------------

    def _fridge(self, reading, now: int | None) -> None:
        """Keeps in mind since when the fridge is off. A run that is over between two readings is not seen. After a time without readings: since now, because it may have run meanwhile."""
        mono = self.clock.mono()
        if reading.output == "cooling":
            self.off_since = None
        elif self.looked is None:                     # a new life of this program: the samples know
            self.off_since = mono - (0 if now is None else now - self._off_in_samples(now))
        elif self.off_since is None or mono - self.looked > BLIND_S:
            self.off_since = mono
        self.looked = mono

    def _off_in_samples(self, now: int) -> int:
        since = now
        for r in self.store.all("SELECT t, output FROM sample WHERE device_id = ? AND link = 'ok' AND t BETWEEN ? AND ? ORDER BY t DESC",
                                self.device["id"], now - 3600, now):
            if since - r["t"] > BLIND_S or r["output"] == "cooling":
                break
            since = r["t"]
        return since

    def _may(self, new: Values, reading) -> bool:
        """May this be written now? Not if it would start the fridge too soon after it has stopped: the ITC drives to a new set point
        at once, and then does not keep its compressor delay (T5). A fridge that runs may go on."""
        if reading.output == "cooling" or new.set_c is None and new.cool_diff is None:
            return True
        sp = reading.set_c if new.set_c is None else new.set_c
        diff = reading.cool_diff if new.cool_diff is None else new.cool_diff
        if abs(sp - reading.set_c) >= SAME:
            cools = reading.temp_c > sp - NOISE_C
        else:
            cools = diff is not None and reading.temp_c > sp + diff - NOISE_C and (reading.cool_diff is None or diff < reading.cool_diff + SAME)
        return not cools or self.off_since is not None and self.clock.mono() - self.off_since >= self.set.rest_min * 60

    # what is due and waits -------------------------------------------------------------------

    def _waits(self, run: dict, kind: str, new: Values, now: int, reading, why: str) -> None:
        """Nothing is sent. One line for the page, however long it takes, with what would be written by now."""
        last = self.store.last_command(run["id"])
        if last["state"] != "unsent" or last["why"] != WAITS + why:
            row = self.store.add_command(self.device["id"], now, kind, "unsent", run["id"], run["step"], reading.temp_c, new)
            self.store.settle_command(row, "unsent", WAITS + why)
        elif any(last[n] != getattr(new, n) for n in ("set_c", "heat_diff", "cool_diff")):
            self.store.db.execute("UPDATE command SET set_c = ?, heat_diff = ?, cool_diff = ? WHERE id = ?", (new.set_c, new.heat_diff, new.cool_diff, last["id"]))

    def _nothing_waits(self, run: dict) -> None:
        last = self.store.last_command(run["id"])
        if last["state"] == "unsent" and last["why"].startswith(WAITS):
            self.store.settle_command(last["id"], "unsent", "not needed any more")

    # without a programme ---------------------------------------------------------------------

    def _no_programme(self, now: int, reading) -> None:
        """A difference that the author has changed in the settings goes to the ITC at once here too (FC64); nothing else ever does.
        While a limit's wide ones are still on the ITC it waits for *Back to full control*."""
        self.later = False
        new = None if self._widened(reading) else self._new_diffs(reading)
        if new is None:
            return
        tried = self.store.one("SELECT count(*) FROM command WHERE device_id = ? AND run_id IS NULL AND kind = 'set' AND state = 'failed' AND t >="
                               " (SELECT max(t) FROM setting_change WHERE key IN ('heat_diff_c', 'cool_diff_c'))", self.device["id"])[0]
        if tried >= self.set.failures:
            return                                    # with the next programme then, which gives the alarm
        for one in (Values(None, new.heat_diff), Values(None, None, new.cool_diff)):      # so that a failure is not taken for a limit half done
            if one.items() and self._may(one, reading):
                self._write_difference(one, now, reading)
        self.later = self._new_diffs(reading) is not None

    def _write_difference(self, new: Values, now: int, reading) -> None:
        row = self.store.add_command(self.device["id"], now, "set", "sent", beer_c=reading.temp_c, new=new)
        try:
            got = self.itc.write(new, only_if=lambda r: self._may(new, r))
        except (Refused, LinkError) as err:
            self.store.settle_command(row, "unsent", str(err))
        except WriteFailed as err:
            self.store.settle_command(row, "failed", str(err))
            log.warning("write failed: %s", err)
        else:
            self.store.settle_command(row, "ok", got=got)
            self._diffs_given(new)

    # by hand ---------------------------------------------------------------------------------

    def _known(self, run_id: int) -> tuple[dict, bool]:
        """The values the ITC may show: those last read back, and those sent since without a word of how it ended."""
        known, limit = {"set_c": set(), "heat_diff": set(), "cool_diff": set()}, False
        for r in self.store.all("SELECT * FROM command WHERE run_id = ? AND state IN ('sent', 'ok', 'failed') AND id >= (SELECT max(id) FROM"
                                " command WHERE run_id = ? AND state = 'ok')", run_id, run_id):
            limit = limit or r["kind"] == "limit"
            for name, values in known.items():
                values.update(v for v in (r[name], r[f"got_{name}"] if r["state"] == "ok" else None) if v is not None)
        return known, limit

    def _strange(self, run_id: int, reading) -> bool:
        known, limit = self._known(run_id)
        names = ("set_c", "heat_diff", "cool_diff") if limit else ("set_c",)
        return any(known[n] and getattr(reading, n) is not None and all(abs(getattr(reading, n) - v) >= SAME for v in known[n]) for n in names)

    def _believed(self, run_id: int) -> dict:
        r = self.store.one("SELECT got_set_c, got_heat_diff, got_cool_diff FROM command WHERE run_id = ? AND state = 'ok' ORDER BY id DESC LIMIT 1", run_id)
        return {"set_c": r[0], "heat_diff": r[1], "cool_diff": r[2]}

    # writing ---------------------------------------------------------------------------------

    def _write(self, run: dict, kind: str, new: Values, now: int, reading) -> None:
        if not self._may(new, reading):
            return self._waits(run, kind, new, now, reading, f"the fridge has just stopped, or may have: it rests for {self.set.rest_min} min first")
        # To where the beer already is, is no jump for the beer, wherever the set point was before
        to = reading.set_c if new.set_c is None else new.set_c
        confirmed = run["step"] in json.loads(run["sure"]) or abs(to - reading.temp_c) <= NEAR_C
        row = self.store.add_command(self.device["id"], now, kind, "sent", run["id"], run["step"], reading.temp_c, new)
        try:
            got = self.itc.write(new, confirmed, only_if=lambda r: not self._strange(run["id"], r) and self._may(new, r))
        except Changed as err:                        # a hand at the ITC, or the fridge has stopped this second: the next look tells
            self.store.settle_command(row, "unsent", str(err))
            self.odd = self.clock.mono() if self.odd is None else self.odd
        except Refused as err:
            self.store.settle_command(row, "unsent", str(err))
            jump = abs(to - reading.set_c) > self.set.jump_c + 1e-9
            self._pause(run, now, "jump" if jump else "refused", text=str(err), **({"from": reading.set_c, "to": to} if jump else {}))
        except LinkError as err:
            self.store.settle_command(row, "unsent", str(err))
            raise
        except sqlite3.Error:
            raise
        except Exception as err:                      # not taken, or an answer that makes the library stumble
            why = str(err) if isinstance(err, WriteFailed) else f"{type(err).__name__}: {err}"
            self.store.settle_command(row, "failed", why)
            log.warning("write failed: %s", why)
            self._save(run, failed=run["failed"] + 1)
            if run["failed"] >= self.set.failures:
                self._pause(run, now, "failed", text=why, n=run["failed"])
        else:
            self.store.settle_command(row, "ok", got=got)
            if kind == "set":
                self._diffs_given(new)
            log.info("%s: set %s, differences %s and %s", run["name"], got.set_c, got.heat_diff, got.cool_diff)
            if run["failed"]:
                self._save(run, failed=0)

    def _finish(self, run: dict, now: int) -> None:
        """The ITC stays as it is (FC-215)."""
        self._save(run, state="done", ended_t=now)
        self._event("run_end", run)
        self.last_t = None

    def _release(self, now: int, reading) -> None:
        """Back to full control, asked for on the page when no programme runs: set point to the beer, both differences narrow (FC-215)."""
        rows = self.store.all("SELECT * FROM command WHERE device_id = ? AND state = 'asked' ORDER BY id", self.device["id"])
        run = self.store.present_run(self.device["id"])
        for r in rows:
            if now - r["t"] > STALE_S + self.set.rest_min * 60 or run is not None and run["state"] == "running":
                self.store.settle_command(r["id"], "unsent", "too late")
                continue
            new = Values(round(self.set.held(reading.temp_c), 1), self.set.heat_diff_c, self.set.cool_diff_c)
            if not self._may(new, reading):
                continue                              # stays asked, and is looked at again in a minute
            self.store.db.execute("UPDATE command SET state = 'sent', beer_c = ?, set_c = ?, heat_diff = ?, cool_diff = ? WHERE id = ?",
                                  (reading.temp_c, new.set_c, new.heat_diff, new.cool_diff, r["id"]))
            try:
                got = self.itc.write(new, confirm_jump=True, only_if=lambda r: self._may(new, r))
            except Changed:                           # it has stopped this second: asked still
                self.store.settle_command(r["id"], "asked")
            except (Refused, LinkError) as err:
                self.store.settle_command(r["id"], "unsent", str(err))
            except WriteFailed as err:
                self.store.settle_command(r["id"], "failed", str(err))
            else:
                self.store.settle_command(r["id"], "ok", got=got)
                self._diffs_given(new)
