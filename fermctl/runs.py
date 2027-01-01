"""Programmes as the page sees them (FC-211 to 216): kept, imported, started, changed on the way, paused, resumed, skipped,
stopped.

Nothing in here talks to the ITC. It changes what is in the database, and the logger acts on that within a second (runner.py).
"""

import json

from .logs import Refused
from .programme import LIMITS, NAMES, SETTINGS, Wrong, alarms_met, checked, cut, first_jump, hours, later_jumps, locate, ramp_from, read_design, seconds, target
from .settings import FIXED, LIST, changed as with_other, current, differences
from .settings import Wrong as WrongSetting
from .store import WAITS, Store

HELD_OFF_C = 5.0                         # a difference from here on keeps that side off for all practical purposes
AHEAD_S = 60 * 86400                     # a start may be planned this far ahead
SHOWN = 30                               # commands
CHANGES = 100                            # of the settings, on the card
SAME_S = 30                              # two times nearer to each other than this are the same, as typed to the minute
BRIEF_S = 60                             # a step cut sooner than this after it began leaves no trace


class Runs:
    def __init__(self, store: Store, book):
        self.store, self.book, self.now, self.device = store, book, book.now, book.device
        self.set_now = current(store)    # the settings

    def _now(self) -> int:
        if self.now is None:
            raise Refused("The Pi's clock is not set yet, and a programme runs by the clock. Try again in a few minutes.", 409)
        return self.now

    def _event(self, what: str, run: dict, **more) -> None:
        self.store.add_event(self.book.boot["id"], self.book.mono, self.now, what, {"run": run["id"], "name": run["name"], **more}, self.device["id"])

    # programmes ------------------------------------------------------------------------------

    def every(self) -> dict:
        return {"programmes": [self._programme(r) for r in self.store.all("SELECT * FROM programme ORDER BY name COLLATE NOCASE, id")],
                "limits": bool(self.device["limits"]), "settings": self.set_now.of_a_programme()}

    @staticmethod
    def _programme(r) -> dict:
        return {k: r[k] for k in ("id", "name", "start_c", *SETTINGS)} | {"steps": json.loads(r["steps"])}

    def _kept(self, programme_id: int):
        r = self.store.one("SELECT * FROM programme WHERE id = ?", programme_id)
        if r is None:
            raise Refused("There is no such programme any more.", 404)
        return r

    def save(self, body: dict, programme_id: int | None = None) -> dict:
        p = self._checked(body)
        values = (p["name"], p["start_c"], json.dumps(p["steps"]), *(p[k] for k in SETTINGS))
        with self.store.tx():
            if programme_id is None:
                programme_id = self.store.db.execute(
                    f"INSERT INTO programme (name, start_c, steps, {', '.join(SETTINGS)}) VALUES (?, ?, ?, ?, ?, ?)", values).lastrowid
            else:
                self._kept(programme_id)
                self.store.db.execute(f"UPDATE programme SET name = ?, start_c = ?, steps = ?, {', '.join(f'{k} = ?' for k in SETTINGS)} WHERE id = ?",
                                      (*values, programme_id))
        return self._programme(self._kept(programme_id))

    def delete(self, programme_id: int) -> dict:
        with self.store.tx():
            self._kept(programme_id)
            self.store.db.execute("DELETE FROM programme WHERE id = ?", (programme_id,))
        return {"deleted": programme_id}

    def _checked(self, body: dict, first: int = 1) -> dict:
        try:
            return checked(body, first, self.set_now.band, self.set_now.of_a_programme())
        except Wrong as err:
            raise Refused(str(err)) from None

    def read(self, body: dict) -> dict:
        """The plans of a design, as programmes to look at. Nothing is kept yet."""
        if set(body) != {"text"} or not isinstance(body["text"], str):
            raise Refused("Which design?")
        try:
            return {"programmes": read_design(body["text"], self.set_now.band, self.set_now.of_a_programme())}
        except Wrong as err:
            raise Refused(str(err)) from None

    # the run ---------------------------------------------------------------------------------

    def shown(self) -> dict:
        """For the page: the programme at work, or the last one; and which side the ITC is held off on."""
        now, d = self.now, self.device["id"]
        r = self.store.present_run(d) or self.store.one("SELECT * FROM run WHERE device_id = ? ORDER BY id DESC LIMIT 1", d)
        last = self.store.one("SELECT * FROM sample WHERE device_id = ? AND link = 'ok' ORDER BY id DESC LIMIT 1", d)
        _, heat, cool = self.settings(last) if last else (None,) * 3
        held = [side for side, c in (("heating", heat), ("cooling", cool)) if c is not None and c >= HELD_OFF_C]
        release = self.store.one("SELECT t, state, why FROM command WHERE device_id = ? AND kind = 'release' ORDER BY id DESC LIMIT 1", d)
        return {"run": self._run(r, now) if r else None, "held_off": held, "limits": bool(self.device["limits"]),
                "alarms": list(a) if (a := self.store.alarms(d)) else None,
                "release": dict(release) if release and now is not None and now - release["t"] < 3600 else None}

    def ran(self, device_id: int, t0: int, t1: int) -> list[dict]:
        """The programmes that were at work between t0 and t1, the oldest first, each with its steps as they really were, cut at t1 (FC80)."""
        out = []
        for r in self.store.all("SELECT * FROM run WHERE device_id = ? AND t0 < ? AND coalesce(ended_t, ?) > ? ORDER BY t0, id", device_id, t1, t1 + 1, t0):
            steps, i, begun = json.loads(r["steps"]), r["step"], r["step_t0"]
            at = min(t1, r["paused_t"] or r["ended_t"] or t1)
            while at < begun and i:                   # it went on after t1: back to the step of that time, as if there had been no pause
                i -= 1
                begun -= seconds(steps[i])
            i, begun, over = locate(steps, i, begun, at)
            if not over:
                steps = [*steps[:i], cut(steps[i], r["from_c"] if i == r["step"] else ramp_from(steps, i, r["start_c"]), begun, at)]
            steps = [{k: s[k] for k in ("kind", "c", "h")} for s in steps if s["h"] is not None and s["h"] >= 0.1]
            if steps:
                ended = r["ended_t"] is not None and r["ended_t"] <= t1
                out.append({"t0": r["t0"], "t1": r["ended_t"] if ended else t1, "state": r["state"] if ended else "running", "start_c": r["start_c"], "steps": steps})
        return out

    def settings(self, sample) -> tuple:
        """Set point and differences of the ITC: as in this sample, its last, or as read back after a write since."""
        wrote = None if sample["t"] is None else self.store.one(
            "SELECT got_set_c, got_heat_diff, got_cool_diff FROM command WHERE device_id = ? AND state = 'ok' AND t >= ? ORDER BY id DESC LIMIT 1",
            self.device["id"], sample["t"])
        return tuple(wrote) if wrote else (sample["set_c"], sample["heat_diff"], sample["cool_diff"])

    def _run(self, r, now: int | None) -> dict:
        steps = json.loads(r["steps"])
        out = {k: r[k] for k in ("id", "name", "start_c", *SETTINGS, "t0", "state", "why", "step", "step_t0", "from_c", "failed", "slow_t", "paused_t", "ended_t")}
        out |= {"steps": steps, "detail": json.loads(r["detail"]), "target_c": None}
        i, t0 = r["step"], r["step_t0"]
        if r["state"] == "running" and now is not None and now >= t0:
            i, t0, _ = locate(steps, i, t0, now)
            begin = r["from_c"] if i == r["step"] and r["from_c"] is not None else ramp_from(steps, i, r["start_c"])
            c = target(steps[i], begin, t0, now)
            out |= {"step": i, "step_t0": t0, "from_c": begin if steps[i]["kind"] == "ramp" else None, "target_c": None if c is None else round(c, 2)}
        if r["state"] == "paused" and now is not None:
            out["resume"] = {}
            for how in ("place", "clock"):            # where each way of going on would lead: the step, and what the programme wants there
                n, begun, over = locate(steps, r["step"], r["step_t0"] + self._moved(r, now, how), now)
                c = self._wanted(steps, n, begun, now, r["start_c"], r["from_c"] if n == r["step"] else None)
                out["resume"][how] = None if over and how == "clock" else [n, None if c is None else round(c, 1)]
        begins, t = [None] * i, t0
        for s in steps[i:]:                           # when each step begins; the last entry is the end, None if it has none
            begins.append(t)
            t = None if s["h"] is None else t + seconds(s)
        out["begins"] = [*begins, t]
        ran = steps
        if r["state"] == "stopped":                   # what it came to, to keep as a programme: a stop cuts it short
            at = r["paused_t"] or r["ended_t"]
            i, t0, _ = locate(steps, r["step"], r["step_t0"], at)
            ran = [*steps[:i], cut(steps[i], r["from_c"] if i == r["step"] else ramp_from(steps, i, r["start_c"]), t0, at)]
        out["alarms"] = list(self._alarms(steps, i, r["start_c"]).values()) if r["state"] in ("running", "paused") else []
        out["ran"] = [s for s in ran if s["h"] is None or s["h"] >= 0.1]
        out["commands"] = [dict(c) for c in self.store.all(
            "SELECT t, step, kind, state, beer_c, set_c, heat_diff, cool_diff, got_set_c, why FROM command WHERE run_id = ? ORDER BY id DESC LIMIT ?", r["id"], SHOWN)]
        top = out["commands"][0] if out["commands"] else None
        out["waiting"] = r["state"] == "running" and top is not None and top["state"] == "unsent" and top["why"].startswith(WAITS)
        return out

    def _present(self, run_id: int, *states):
        r = self.store.one("SELECT * FROM run WHERE id = ?", run_id)
        if r is None or r["state"] not in states:
            raise Refused("That programme is not running any more." if r else "There is no such programme.", 409)
        if r["device_id"] != self.device["id"]:
            raise Refused("That programme belongs to another controller.", 409)
        return dict(r)

    def _answers(self):
        """The last reading, if the ITC answers now."""
        age = self.book.age()
        last = self.store.one("SELECT * FROM sample WHERE device_id = ? ORDER BY id DESC LIMIT 1", self.device["id"])
        if age is None or age > 2 * self.device["every_s"] + 30:
            raise Refused("The logger is not running, so nothing would happen.", 409)
        if last["link"] != "ok":
            raise Refused("The ITC does not answer. Try again when it does.", 409)
        return last["temp_c"], self.settings(last)[0]

    def _alarms(self, steps: list, i: int, start_c: float | None) -> dict[int, str]:
        return alarms_met(steps, i, self.store.alarms(self.device["id"]), self.set_now.heat_diff_c, self.set_now.cool_diff_c, start_c)

    def _new_alarms(self, steps: list, i: int, before: list) -> dict[int, str]:
        """Of a programme that is changed: only steps that were not there before. The others he has been told of, or sees on the card."""
        there = {(s["kind"], s["c"]) for s in before}
        return {n: text for n, text in self._alarms(steps, i, None).items() if (steps[n]["kind"], steps[n]["c"]) not in there}

    def _sure(self, steps: list, i: int, jumps: dict, sure: bool, before: list = (), known=(), alarms: dict | None = None) -> list[int]:
        """The steps whose jump the author knows of (FC-220). Asks if there is one that he has not been told of. known: those
        that he has confirmed in the steps `before`, as they were until now. alarms: what alarms_met says, asked about in the same
        breath, because one yes answers both (FC104)."""
        told = {(before[n - 1]["c"], *before[n].values()) for n in known if 0 < n < len(before)}
        new = {n: text for n, text in sorted(jumps.items()) if n == i or (steps[n - 1]["c"], *steps[n].values()) not in told}
        if (new or alarms) and not sure:
            said = ([f"The set point would move by more than {self.set_now.jump_c:g} °C at once: " + "; ".join(new.values()) + "."] if new else []) \
                + (["The ITC would sound its alarm: " + "; ".join(alarms.values()) + "."] if alarms else [])
            raise Refused(" ".join(said), 409, **({"jumps": list(new.values())} if new else {}), **({"alarms": list(alarms.values())} if alarms else {}))
        return sorted(jumps)

    def _now_jump(self, steps: list, i: int, wanted: float | None) -> dict:
        """What would happen at once. wanted None: a ramp from where the beer or the set point is."""
        beer, set_c = self._answers()
        text = None if wanted is None else first_jump(steps[i], wanted, set_c, beer, self.set_now.jump_c)
        return {i: text} if text else {}

    @staticmethod
    def _moved(run, now: int, how: str) -> int:
        """By how much what is left of it comes later."""
        return max(0, now - max(run["paused_t"], run["step_t0"])) if how == "place" else 0

    @staticmethod
    def _wanted(steps, i, t0, now, start_c, from_c=None) -> float | None:
        begin = from_c if from_c is not None else ramp_from(steps, i, start_c)
        return target(steps[i], begin, t0, now)

    def _limits_known(self, steps: list) -> None:
        if not self.device["limits"] and any(s["kind"] in LIMITS for s in steps):
            raise Refused("Temp Limits cannot be used on this ITC yet: bench test T3 must first settle which of its two differences is which.", 409)

    def start(self, body: dict) -> dict:
        if set(body) - {"programme", "at", "sure"} or isinstance(body.get("programme"), bool) or not isinstance(body.get("programme"), int):
            raise Refused("Which programme?")
        now, at = self._now(), body.get("at")
        if at is not None and (isinstance(at, bool) or not isinstance(at, int) or not 0 < at < 1 << 33):
            raise Refused("The start is not a time.")
        at = now if at is None else at
        p = self._programme(self._kept(body["programme"]))
        p = self._checked({k: v for k, v in p.items() if k != "id"})   # by the rules of today
        self._limits_known(p["steps"])
        if at > now + AHEAD_S:
            raise Refused("The start is more than 60 days ahead.")
        i, t0, over = locate(p["steps"], 0, at, max(at, now))
        if over:
            raise Refused("It would be over by now: the start is too long ago.")
        jumps = later_jumps(p["steps"], i, self.set_now.jump_c) | self._now_jump(p["steps"], i, self._wanted(p["steps"], i, t0, max(at, now), p["start_c"]))
        sure = self._sure(p["steps"], i, jumps, body.get("sure") is True, alarms=self._alarms(p["steps"], i, p["start_c"]))
        with self.store.tx():
            if there := self.store.present_run(self.device["id"]):
                raise Refused(f"{there['name']} is {there['state']}. Stop it first.", 409)
            run_id = self.store.db.execute(
                f"INSERT INTO run (device_id, name, start_c, steps, {', '.join(SETTINGS)}, t0, state, step_t0, sure)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'running', ?, ?)",
                (self.device["id"], p["name"], p["start_c"], json.dumps(p["steps"]), *(p[k] for k in SETTINGS), at, at, json.dumps(sure))).lastrowid
            self._event("run_start", {"id": run_id, "name": p["name"]}, at=at)
        return self.shown()

    def _change(self, run: dict, what: str, **new) -> dict:
        with self.store.tx():
            if not self.store.change_run(run["id"], run["rev"], new):
                raise Refused("The programme moved on at that very moment. Look, and try again.", 409)
            self._event(what, run, **{k: v for k, v in new.items() if k in ("step", "why")},
                        **({"was": json.loads(run["steps"]), "now": json.loads(new["steps"])} if "steps" in new else {}))
        return self.shown()

    def pause(self, run_id: int) -> dict:
        now, run = self._now(), self._present(run_id, "running")
        if now < run["step_t0"]:
            raise Refused("It has not started yet. Stop it, and start it again when you like.", 409)
        return self._change(run, "run_pause", state="paused", why="you", detail="{}", paused_t=now)

    def resume(self, run_id: int, body: dict) -> dict:
        """from "place": go on where it was, and everything after comes that much later. From "clock": where it would be by now."""
        if set(body) - {"from", "sure"} or body.get("from") not in ("place", "clock"):
            raise Refused("From where it was, or by the clock?")
        now, run = self._now(), self._present(run_id, "paused")
        steps = json.loads(run["steps"])
        self._limits_known(steps)
        moved = self._moved(run, now, body["from"])
        i, t0, over = locate(steps, run["step"], run["step_t0"] + moved, now)
        if over and body["from"] == "clock":
            raise Refused("By the clock it would be over by now. Go on from where it was, or stop it.", 409)
        wanted = self._wanted(steps, i, t0, now, run["start_c"], run["from_c"] if i == run["step"] else None)
        known = json.loads(run["sure"])
        self._sure(steps, i, jumps := self._now_jump(steps, i, wanted), body.get("sure") is True)
        sure = sorted({*known, *jumps})
        return self._change(run, "run_resume", state="running", why="", detail="{}", step_t0=run["step_t0"] + moved, paused_t=None, taken=0, failed=0,
                            slow_t=None, slow_c=None, sure=json.dumps(sure))

    def _stands(self, run: dict, now: int) -> tuple[list, int, int, int]:
        """Its steps, the present one, when that began, and the time by which it goes: a paused one stands still."""
        steps, t = json.loads(run["steps"]), run["paused_t"] if run["state"] == "paused" else now
        i, t0, _ = locate(steps, run["step"], run["step_t0"], t)
        return steps, i, t0, t

    def _past(self, run: dict, steps: list, i: int, t0: int, t: int, always: bool = False) -> list:
        """What has been, as it was, when the present step ends at t."""
        if not always and t - t0 < BRIEF_S:
            return steps[:i]
        return [*steps[:i], cut(steps[i], run["from_c"] if i == run["step"] else ramp_from(steps, i, run["start_c"]), t0, t)]

    def change(self, run_id: int, body: dict) -> dict:
        """What is to come, changed on the way. `step` and `step_t0` say what the page was showing. present: {kind, c, ends}, the end as a
        time or None; later: steps as in a programme. The present step goes on if only its length is another; with another kind or
        temperature, or as a ramp with another length, it is cut now and the new one begins where the set point is."""
        present, later = body.get("present"), body.get("later")
        if set(body) - {"step", "step_t0", "present", "later", "sure"} or not isinstance(present, dict) or set(present) != {"kind", "c", "ends"} \
                or not isinstance(later, list) or not isinstance(body.get("step_t0"), int):
            raise Refused("What is to change?")
        now, run = self._now(), self._present(run_id, "running", "paused")
        steps, i, t0, t = self._stands(run, now)
        if i != body.get("step") or abs(t0 - body["step_t0"]) > 2:
            raise Refused("The programme has moved on since you began to change it. Look where it is now, and change it again.", 409, moved=True)
        old, ends, base, waits = steps[i], present["ends"], max(t, t0), t < t0
        if ends is not None and (isinstance(ends, bool) or not isinstance(ends, int) or not 0 < ends < 1 << 33):
            raise Refused("The end is not a time.")
        end = None if old["h"] is None else t0 + seconds(old)
        same_end = ends is end if None in (ends, end) else abs(ends - end) <= SAME_S
        over = not same_end and ends is not None and ends <= base + SAME_S
        if over and not later:
            raise Refused("Then nothing would follow. To end the programme, stop it.")
        if over and ends < base - 2 * SAME_S:
            raise Refused("The present step cannot end before now.")
        left = None if ends is None else max(0.1, hours(ends - base)) if same_end else hours(ends - base)
        first = [] if over else [{"kind": present["kind"], "c": present["c"], "h": left}]
        new = self._checked({"name": run["name"], "steps": [*first, *later]}, i + 1 + over)["steps"]
        self._limits_known(new)
        sure, known = body.get("sure") is True, json.loads(run["sure"])
        if not over and (new[0]["kind"], new[0]["c"]) == (old["kind"], old["c"]) and (same_end or old["kind"] != "ramp"):
            after = [*steps[:i], old | {"h": old["h"] if same_end else None if ends is None else hours(ends - t0)}, *new[1:]]
            told = self._sure(after, i, later_jumps(after, i, self.set_now.jump_c), sure, steps, known, self._new_alarms(after, i, steps[i:]))
            columns = {"sure": json.dumps(sorted({*(n for n in known if n <= i), *told}))}
        else:
            before = [] if waits else self._past(run, steps, i, t0, base, over)
            after, n = [*before, *new], len(before)
            jumps = later_jumps(after, n, self.set_now.jump_c)
            if run["state"] == "running" and not waits:
                jumps |= self._now_jump(after, n, None if after[n]["kind"] == "ramp" else after[n]["c"])
            told = self._sure(after, n, jumps, sure, steps, known, self._new_alarms(after, n, steps[i:]))
            columns = {"step": n, "step_t0": base, "from_c": None, "taken": 0, "failed": 0, "slow_t": None, "slow_c": None, "sure": json.dumps(told)}
            if not waits:                             # a first ramp that is changed starts where the set point is, like any other
                columns["start_c"] = run["start_c"] if n else None
        return self._change(run, "run_change", steps=json.dumps(after), **columns)

    def skip(self, run_id: int, body: dict) -> dict:
        """That step begins now, and the rest follows it. The present one is cut; those between are left out."""
        now, run = self._now(), self._present(run_id, "running", "paused")
        steps, i, t0, t = self._stands(run, now)
        to = body.get("to")
        if set(body) - {"to", "sure"} or isinstance(to, bool) or not isinstance(to, int) or not 0 <= to < len(steps):
            raise Refused("To which step?")
        self._limits_known(steps)
        before = [] if t < t0 else self._past(run, steps, i, t0, t)
        after, n = [*before, *steps[to:]], len(before)
        jumps = later_jumps(after, n, self.set_now.jump_c) | self._now_jump(after, n, None if steps[to]["kind"] == "ramp" else steps[to]["c"])
        sure = self._sure(after, n, jumps, body.get("sure") is True, steps, json.loads(run["sure"]))
        return self._change(run, "run_skip", state="running", why="", detail="{}", steps=json.dumps(after), start_c=run["start_c"] if n else None, step=n,
                            step_t0=now, from_c=None, paused_t=None, taken=0, failed=0, slow_t=None, slow_c=None, sure=json.dumps(sure))

    def stop(self, run_id: int) -> dict:
        run = self._present(run_id, "running", "paused")
        return self._change(run, "run_stop", state="stopped", ended_t=self._now())

    def release(self) -> dict:
        """Full control again after a limit was left by a pause, a stop or the end (FC-215)."""
        now = self._now()
        self._limits_known([{"kind": "high"}])
        self._answers()
        with self.store.tx():
            run = self.store.present_run(self.device["id"])
            if run and run["state"] == "running":
                raise Refused("A programme is running: it has the ITC in hand.", 409)
            if not self.store.one("SELECT 1 FROM command WHERE device_id = ? AND state = 'asked'", self.device["id"]):
                self.store.add_command(self.device["id"], now, "release", "asked")
        return self.shown()

    # the settings ----------------------------------------------------------------------------

    def card(self) -> dict:
        """For the Settings card: each with its range and default, and every change that was made."""
        rows = self.store.all("SELECT c.t, c.key, c.old, c.new, d.name AS device FROM setting_change c LEFT JOIN device d ON d.id = c.device_id"
                              " ORDER BY c.t DESC, c.id DESC LIMIT ?", CHANGES)
        return {"settings": [{"key": s.key, "group": s.group, "label": s.label, "unit": s.unit, "lo": s.lo, "hi": s.hi, "default": s.default, "places": s.places,
                              "hint": s.hint, "value": getattr(self.set_now, s.key)} for s in LIST],
                "fixed": FIXED, "changes": [dict(r) for r in rows]}

    def set(self, body: dict) -> dict:
        """Other values for some settings: all or none. What that does to old readings and to a programme on its way is asked about first."""
        if set(body) - {"values", "sure"}:
            raise Refused("Which setting?")
        now = self._now()
        with self.store.tx():
            old = current(self.store)
            try:
                new = with_other(old, body.get("values"))
            except WrongSetting as err:
                raise Refused(str(err)) from None
            asks, self.set_now = [], new
            if new.keep_days < old.keep_days and (lost := self.store.in_no_log(now - new.keep_days * 86400)):
                asks.append(f"{lost} readings in no log are older than {new.keep_days} days: they are deleted in the coming nights, and cannot be had back.")
            run = self.store.present_run(self.device["id"])
            if run and (new.band, new.jump_c) != (old.band, old.jump_c):
                more, sure = self._what_it_does(dict(run), old, new, now)
                asks += more
            if asks and body.get("sure") is not True:
                self.set_now = old
                raise Refused(" ".join(asks), 409, asks=asks)
            if run and (new.band, new.jump_c) != (old.band, old.jump_c) and sure != json.loads(run["sure"]) \
                    and not self.store.change_run(run["id"], run["rev"], {"sure": json.dumps(sure)}):
                raise Refused("The programme moved on at that very moment. Look, and try again.", 409)
            for key, was, to in differences(old, new):
                self.store.add_setting(now, key, was, to, self.device["id"] if key == "sample_min" else None)
                if key == "sample_min":
                    self.store.set_interval(self.device["id"], round(to * 60))
        return self.card()

    def _what_it_does(self, run: dict, old, new, now: int) -> tuple[list[str], list[int]]:
        """Another band or jump, for a programme on its way: in words, and the steps whose jump is known once the author has said yes."""
        steps, i, t0, t = self._stands(run, now)
        held = [s | {"c": new.held(s["c"])} for s in steps]
        asks = [f"{run['name']}, step {n + 1}, {NAMES[s['kind']]} {s['c']:g} °C, is outside {new.band_lo_c:g} to {new.band_hi_c:g} °C: {held[n]['c']:g} °C is taken instead."
                for n, s in enumerate(steps) if n >= i and held[n]["c"] != s["c"] and old.held(s["c"]) != held[n]["c"]]
        jumps = later_jumps(held, i, new.jump_c)
        last = self.store.one("SELECT * FROM sample WHERE device_id = ? AND link = 'ok' ORDER BY id DESC LIMIT 1", self.device["id"])
        wanted = self._wanted(steps, i, t0, t, run["start_c"], run["from_c"] if i == run["step"] else None)
        if run["state"] == "running" and last and wanted is not None and run["slow_t"] is None \
                and (text := first_jump(held[i], new.held(wanted), self.settings(last)[0], last["temp_c"], new.jump_c)):
            jumps[i] = text
        known = json.loads(run["sure"])
        asks += [f"{run['name']}: the set point moves by more than {new.jump_c:g} °C at once {text}." for n, text in sorted(jumps.items()) if n not in known]
        return asks, sorted({*known, *jumps})
