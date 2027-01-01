"""Programmes as pure rules (FC-211, 212, 233, 234): what one may hold, where it stands at a given time, and how one is made
from a plan of BrewCalc's. No ITC, no database and no clock in here.

A programme is a list of steps, each a dict: kind, c (°C), h (hours; None in the last step: until it is stopped).
    ramp    to c, evenly, over h hours
    hold    at c
    high    Temp Limit High: cools at c, never heats
    low     Temp Limit Low: heats at c, never cools
"""

import json
import re

from .itc import BAND_C, JUMP_C

KINDS = ("ramp", "hold", "high", "low")
LIMITS = ("high", "low")
NAMES = {"ramp": "Ramp", "hold": "Hold", "high": "Temp Limit High", "low": "Temp Limit Low"}
MOST_STEPS = 40
LONGEST_H = 366 * 24
SETTINGS = {"every_min": (10, 240, 30), "wide_c": (5.0, 15.0, 15.0), "follow_c": (0.5, 3.0, 1.0)}     # lowest, highest, usual
NEAR_C = 1.0                             # a set point that goes to within this of the beer is no jump, wherever it was before


class Wrong(ValueError):
    """Not a programme. The text is for the author."""


def _number(value, what: str, lo: float, hi: float, places: int, unit: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value:
        raise Wrong(f"{what}: a number is missing.")
    if not lo <= value <= hi:
        raise Wrong(f"{what}: {value:g} {unit} is outside {lo:g} to {hi:g} {unit}.")
    return round(float(value), places)


def _degrees(value, what: str, band) -> float:
    return _number(value, what, *band, 1, "°C")


def checked(body: dict, first: int = 1, band=BAND_C, settings=None) -> dict:
    """A programme as it is kept, or Wrong. first: the number of its first step, in what is said about it. band, settings: as set on the
    page (settings.py); the ranges in SETTINGS are not."""
    if unknown := set(body) - {"name", "start_c", "steps", *SETTINGS}:
        raise Wrong(f"Unknown: {', '.join(sorted(unknown))}")
    name, steps = body.get("name"), body.get("steps")
    if not isinstance(name, str) or not name.strip():
        raise Wrong("The programme needs a name.")
    if len(name.strip()) > 80:
        raise Wrong("The name is too long: at most 80 characters.")
    if not isinstance(steps, list) or not steps:
        raise Wrong("A programme needs at least one step.")
    if len(steps) > MOST_STEPS:
        raise Wrong(f"At most {MOST_STEPS} steps.")
    out, total = [], 0.0
    for n, s in enumerate(steps, first):
        if not isinstance(s, dict) or set(s) != {"kind", "c", "h"} or s["kind"] not in KINDS:
            raise Wrong(f"Step {n} is none of ramp, hold, high, low.")
        what = f"Step {n}, {NAMES[s['kind']]}"
        c, h = _degrees(s["c"], what, band), s["h"]
        if h is None:
            if n < first + len(steps) - 1:
                raise Wrong(f"{what}: how long? Only the last step can go on until it is stopped.")
            if s["kind"] == "ramp":
                raise Wrong(f"{what}: over how many hours?")
        else:
            h = _number(h, what, 0.1, LONGEST_H, 4, "h")      # to the second, for steps that end at a given time
            total += h
        out.append({"kind": s["kind"], "c": c, "h": h})
    if total > LONGEST_H:
        raise Wrong("Longer than a year.")
    start = body.get("start_c")
    out = {"name": name.strip(), "start_c": None if start is None or out[0]["kind"] != "ramp" else _degrees(start, "The start", band), "steps": out}
    for k, (lo, hi, usual) in (settings or SETTINGS).items():
        value = _number(body.get(k, usual), {"every_min": "Interval", "wide_c": "Held-off side", "follow_c": "Follow the beer"}[k], lo, hi, 1,
                        "min" if k == "every_min" else "°C")
        out[k] = int(value) if k == "every_min" else value
    return out


# where it stands -------------------------------------------------------------------------------

def seconds(step: dict) -> float:
    return float("inf") if step["h"] is None else round(step["h"] * 3600)


def locate(steps: list, i: int, t0: float, now: float) -> tuple[int, int, bool]:
    """The step at `now`, when step i began at t0: its number, its beginning, and whether the last one is over."""
    while i < len(steps) - 1 and now >= t0 + seconds(steps[i]):
        t0 += seconds(steps[i])
        i += 1
    return i, t0, now >= t0 + seconds(steps[i])


def target(step: dict, from_c: float | None, t0: float, now: float) -> float | None:
    """What the programme wants now; of a limit, its limit. None: a ramp whose beginning is not known yet."""
    if step["kind"] != "ramp":
        return step["c"]
    if from_c is None:
        return None
    return from_c + (step["c"] - from_c) * min(1.0, max(0.0, (now - t0) / seconds(step)))


def ramp_from(steps: list, i: int, start_c: float | None) -> float | None:
    """Where the ramp i begins if the programme came to it by itself. None: at the beer's temperature then (FC-239)."""
    if i == 0:
        return start_c
    return None if steps[i - 1]["kind"] in LIMITS else steps[i - 1]["c"]


def cut(step: dict, from_c: float | None, t0: float, at: float) -> dict:
    """A step that was ended at `at`, as it really was: a ramp only came as far as it had come."""
    c = target(step, from_c, t0, at)
    return {"kind": step["kind"], "c": step["c"] if c is None else round(c, 1), "h": hours(max(0, at - t0))}


def hours(s: float) -> float:
    return round(s / 3600, 4)


def first_jump(step: dict, wanted: float, set_c: float, beer_c: float, most: float = JUMP_C) -> str | None:
    """A set point that would move by more than `most` at once, in words. Not if it only goes to where the beer is."""
    if step["kind"] in LIMITS:
        wanted = min(beer_c, wanted) if step["kind"] == "high" else max(beer_c, wanted)
    if abs(wanted - set_c) <= most + 1e-9 or abs(wanted - beer_c) <= NEAR_C:
        return None
    return f"now, from {set_c:.1f} to {wanted:.1f} °C"


def later_jumps(steps: list, after: int, most: float = JUMP_C) -> dict[int, str]:
    """The steps after the one of index `after` that begin with more than `most` at once, as far as it can be known before."""
    out = {}
    for i in range(after + 1, len(steps)):
        old, new = steps[i - 1], steps[i]
        if new["kind"] == "ramp":
            continue
        by = new["c"] - old["c"]
        if new["kind"] == "high":        # its set point goes to the beer, and only down if the beer is above the limit
            by = min(by, 0)
        elif new["kind"] == "low":
            by = max(by, 0)
        if abs(by) > most + 1e-9:
            out[i] = f"at step {i + 1}, from {'about ' if old['kind'] in LIMITS else ''}{old['c']:.1f} to {new['c']:.1f} °C"
    return out


def alarms_met(steps: list, i: int, alarms: tuple | None, heat: float, cool: float, start_c: float | None = None) -> dict[int, str]:
    """The steps from index i on in which the beer may come to an alarm of the ITC's own, in words. alarms: AL and AH; heat, cool: the differences,
    by which the beer swings round a set point. Of a limit only its own side is known: how far the beer drifts on the other, nobody can say."""
    out = {}
    if alarms is None:
        return out
    low, high = alarms
    for n in range(i, len(steps)):
        s = steps[n]
        ends = [s["c"]] + ([start_c] if n == 0 and s["kind"] == "ramp" and start_c is not None else [])
        bottom = min(ends) - (0 if s["kind"] == "high" else heat)
        top = max(ends) + (0 if s["kind"] == "low" else cool)
        said = [f"down to {bottom:.1f} °C, and AL is {low:.1f}"] if bottom <= low + 1e-9 else []
        said += [f"up to {top:.1f} °C, and AH is {high:.1f}"] if top >= high - 1e-9 else []
        if said:
            out[n] = f"step {n + 1}, {NAMES[s['kind']]} {s['c']:.1f} °C: the beer may go " + " and ".join(said)
    return out


COUNT = {2: "two", 3: "three", 4: "four", 5: "five"}


def in_words(run: dict) -> str:
    """A run (runs.py) in one line, for fermctl-log and the page's list of checks."""
    s = run["steps"][run["step"]]
    what = f"{NAMES[s['kind']]} {s['c']:g} °C, step {run['step'] + 1} of {len(run['steps'])}"
    if run["state"] == "paused":
        why = {"you": "by you", "by_hand": "the set point was changed by hand", "failed": f"the ITC did not take {COUNT[run['detail'].get('n', 3)]} writes in a row",
               "jump": "a jump waits for your yes", "refused": "a write was refused", "device": "the logger went to another controller"}[run["why"]]
        return f"{run['name']}: PAUSED, {why}; {what}"
    return f"{run['name']}: {what}" + ("" if run["target_c"] is None else f", target {run['target_c']:.1f}")


# BrewCalc's plans ------------------------------------------------------------------------------

def from_plan(name: str, plan: dict, band=BAND_C, settings=None) -> dict:
    """A plan of a BrewCalc design (`temp_profiles`; its curve: tools/brewcalc/blocks/b14_temp_plans.py) as ramps and holds.
    An end that is not given becomes a last hold until it is stopped."""
    def number(v, what, needed=True):
        if v is None and not needed:
            return None
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            raise Wrong(f"Plan {name}: {what} is missing.")
        return float(v)

    if not isinstance(plan, dict) or not isinstance(plan.get("steps") or [], list) or not all(isinstance(s, dict) for s in plan.get("steps") or []):
        raise Wrong(f"Plan {name} cannot be read.")
    pitch = c = number(plan.get("pitch_c"), "the pitch temperature")
    out, last = [], 0.0

    def hold(until):                     # c, from `last` on
        if until > last + 1e-9:
            out.append({"kind": "hold", "c": c, "h": until - last})

    given = sorted(((number(s.get("after_h"), "a step's time"), number(s.get("to_c"), "a step's temperature"),
                     number(s.get("ramp_h"), "", False) or 0.0) for s in plan.get("steps") or []), key=lambda s: s[0])
    for at, to, ramp in given:
        if at < last - 1e-9:
            raise Wrong(f"Plan {name}: the step at {at:g} h begins before the one before it has ended. Put it right in BrewCalc.")
        if to == c and ramp:             # a ramp that goes nowhere: held on
            continue
        hold(at)
        if ramp:
            out.append({"kind": "ramp", "c": to, "h": ramp})
        c, last = to, at + ramp
    end = number(plan.get("end_h"), "", False)
    if end is not None and end < last - 1e-9:
        raise Wrong(f"Plan {name} ends before its last step. Put it right in BrewCalc.")
    if end is not None and end > last + 1e-9:
        hold(end)
    elif end is None or not out or out[-1]["kind"] != "ramp":
        out.append({"kind": "hold", "c": c, "h": None})
    return checked({"name": name, "start_c": pitch if out[0]["kind"] == "ramp" else None, "steps": out}, 1, band, settings)


def _value(text: str):
    text = text.split(" #")[0].strip()
    if text in ("", "null", "~"):
        return None
    if text == "[]":
        return []
    if text[0] in "'\"" and text[-1] == text[0] and len(text) > 1:
        return text[1:-1]
    try:
        return float(text)
    except ValueError:
        raise Wrong(f"The design's temp_profiles cannot be read: {text[:40]!r}") from None


def _yaml_plans(text: str) -> dict:
    """The block temp_profiles of a design.yaml, as BrewCalc writes it. Not YAML at large: what is not known is refused."""
    lines, inside = [], False
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if not line[0].isspace():
            inside = line.split("#")[0].strip() == "temp_profiles:"
            continue
        if inside:
            lines.append(line.rstrip())
    plans, plan, step, top = {}, None, None, None
    for line in lines:
        depth, body = len(line) - len(line.lstrip()), line.strip()
        top = depth if top is None else top
        item = body.startswith("- ")
        m = re.fullmatch(r"(['\"]?)([\w-]+)\1:(?:\s+(.*))?", body[2:].strip() if item else body)
        if not m or "\t" in line:
            raise Wrong(f"The design's temp_profiles cannot be read: {body[:40]!r}")
        key, value = m[2], m[3]
        if depth == top and not item:
            plan, step = plans.setdefault(key, {}), None
        elif plan is None:
            raise Wrong("The design's temp_profiles cannot be read.")
        elif item:
            step = {key: _value(value or "")}
            plan["steps"] = [*(plan.get("steps") or []), step]
        elif key in ("after_h", "to_c", "ramp_h") and step is not None:
            step[key] = _value(value or "")
        elif key in ("pitch_c", "end_h", "steps"):
            plan[key] = _value(value or "")
        else:
            raise Wrong(f"The design's temp_profiles hold something unknown: {key}")
    return plans


def read_design(text: str, band=BAND_C, settings=None) -> list[dict]:
    """The programmes in a design of BrewCalc's: `design.yaml` from the records, or the .json of *Download design*."""
    if text.lstrip("\ufeff \r\n\t").startswith("{"):
        try:
            doc = json.loads(text.lstrip("\ufeff"))
        except (ValueError, RecursionError):
            raise Wrong("That file is damaged: not JSON.") from None
        name, plans = doc.get("name"), doc.get("temp_profiles")
    else:
        found = re.search(r"^name: *(.+?) *$", text, re.M)
        name, plans = found[1].strip("'\"") if found else None, _yaml_plans(text.lstrip("\ufeff"))
    if not isinstance(plans, dict) or not plans:
        raise Wrong("There is no fermentation schedule plan in that file. It should be a BrewCalc design: design.yaml, or the file of Download design.")
    title = name.strip()[:50] if isinstance(name, str) and name.strip() else "Design"
    return [from_plan(str(k)[:28], p, band, settings) | {"name": f"{title}, {str(k)[:28]}"} for k, p in plans.items()]
