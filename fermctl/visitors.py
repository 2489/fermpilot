"""What visitors may see (FC-242, FC54, FC69 to FC73): the copy that the Pi sends out, made here and sent by send.py.

    python -m fermctl.visitors            make the copy, if one is due
    python -m fermctl.visitors state      how it stands, in words
    python -m fermctl.visitors check      pass or fail, for fermctl-check

This program reads the database and has no network; send.py has the network and cannot read the database. What passes between them is one
small file, and what is in it is named here field by field: name, day, temperature, set point and where it heats and cools, output, curve,
programme (FC70, FC79). Nothing is copied
whole, so that a new column can never slip out by itself. Not in it: notes, the brew's key, the fermenters, the programme's own name, why a
programme is paused, why readings are missing, and anything about the Pi or the ITC.
"""

import hashlib
import json
import os
import sqlite3
import sys
import time
from contextlib import closing
from pathlib import Path

from .clock import PiClock
from .config import home
from .logbook import Logbook, long
from .logs import Logs, Refused, slug, utc
from .runs import Runs
from .store import MIGRATIONS, NAME, Store

VERSION = 1
EVERY_S = 15 * 60                        # between two copies, unless something other than the readings has changed
WIDTHS = (3000, 2000, 1200, 700, 300)    # steps of the curve; two readings each at most, the lowest and the highest. The first that fits in
ROOM = 150_000                           # characters: a visitor's phone takes it, and the Worker takes 256 KiB
SHORT_NAME = 80
OUT = Path(os.environ.get("FERMCTL_OUT") or "/run/fermctl-visitors")
COPY = "copy.json"
SENT = Path(os.environ.get("FERMCTL_SENT") or "/var/lib/fermctl-visitors/sent")       # send.py gives it the time of the copy that went out
SWITCHED_OFF = Path(os.environ.get("FERMCTL_VISITORS_OFF") or "/etc/fermctl/visitors-off")     # by `fermctl-visitors off`


class NotNow(Exception):
    """No copy can be made. The text says why."""


class Reader(Store):
    """The logger's database, only to read. It makes no file and changes no version: that is the logger's to do."""

    def __init__(self, folder: Path):
        self.folder = Path(folder)
        path = self.folder / NAME
        if not path.exists():
            raise NotNow("the logger has not run yet")
        self.copies_folder = self.folder / "copies"
        self.db = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=30, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        have = self.db.execute("PRAGMA user_version").fetchone()[0]
        if have != len(MIGRATIONS):
            self.db.close()
            raise NotNow(f"the database is of version {have}, this program of {len(MIGRATIONS)}: the logger has not started since the installation")


def chosen(store):
    """The log to show: open, chosen by the author, and of a real controller. Of several, the one that began last."""
    return store.one("SELECT l.* FROM log l JOIN device d ON d.id = l.device_id WHERE l.visitors AND l.t1 IS NULL AND d.kind NOT LIKE 'sim%'"
                     " ORDER BY l.t0 DESC, l.id DESC LIMIT 1")


def _joined(runs: list, step: float) -> list:
    """Spells of heating or cooling nearer to each other than the curve can show, as one."""
    out = []
    for t0, t1, what in runs:
        before = next((r for r in reversed(out) if r[2] == what), None)
        if before and t0 - before[1] < step:
            before[1] = t1
        else:
            out.append([t0, t1, what])
    return out


def _coarse(sets: list, step: float) -> list:
    """The set point with no more changes than the curve can show: in a limit it follows the beer, and months of that would be long."""
    out = []
    for t0, t1, c in sets:
        if out and out[-1][1] - out[-1][0] < step and t0 <= out[-1][1]:
            out[-1] = [out[-1][0], t1, c]
        else:
            out.append([t0, t1, c])
    return out


def _thin(points: list, t0: int, step: float) -> list:
    """The curve with one pair for each step, the lowest and the highest in the order they came; an empty place stays where it is."""
    out, lot, place = [], [], None

    def flush():
        if lot:
            a, b = min(lot, key=lambda p: p[1]), max(lot, key=lambda p: p[1])
            out.extend([a] if a[1] == b[1] else sorted((a, b)))
            lot.clear()

    for p in points:
        at = None if p is None else (p[0] - t0) // step
        if at != place:
            flush()
            place = at
        if p is None:
            out.append(None)
        else:
            lot.append(p)
    flush()
    return out


def _curve(g: dict, first: int, end: int) -> dict:
    """As fine as there is room for: every reading of the first two days, a pair for every five minutes of the tenth (FC79)."""
    points = [p and [p[0], p[1]] for p in g["points"]]
    for width in WIDTHS:
        step = max(1.0, (end - first) / width)
        fine = step / 2                               # about half a pixel to a pixel
        curve = {"t0": first, "t1": end, "step": round(step), "points": points if width == WIDTHS[0] else _thin(points, first, step),
                 "sets": _coarse(g["sets"], fine), "runs": _joined(g["runs"], fine), "aims": [{"kind": a["kind"], "points": [[t, round(c, 2)] for t, c in a["points"]]} for a in g["aims"]],
                 "gaps": [[h["t0"], h["t1"]] for h in g["gaps"]], **{k: g["view"][k] for k in ("mean", "heated_s", "cooled_s")}}
        if len(json.dumps(curve, separators=(",", ":"))) <= ROOM:
            break
    return curve


def _now(store, book, r) -> dict:
    """The last reading, and what the page of the controller says beside it."""
    set_c, heat, cool = Runs(store, book).settings(r) if r["device_id"] == book.device["id"] else (r["set_c"], r["heat_diff"], r["cool_diff"])
    return {"t": r["t"], "c": r["temp_c"], "set": set_c, "output": r["output"], "since": store.output_since(r["device_id"], r["t"], r["output"]),
            "heats": None if heat is None else round(set_c - heat, 1), "cools": None if cool is None else round(set_c + cool, 1)}


def _programme(store, book, log) -> dict | None:
    """The steps of the one at work, or of the last one if it came to its end in this log. Its name stays here."""
    if book.device["id"] != log["device_id"]:
        return None
    run = Runs(store, book).shown()["run"]
    if not run or run["state"] == "stopped" or run["state"] == "done" and (run["ended_t"] or 0) < log["t0"]:
        return None
    return {"state": run["state"], "t0": run["t0"], "start_c": run["start_c"], "paused_t": run["paused_t"], "step": run["step"], "from_c": run["from_c"], "target_c": run["target_c"], "begins": [None if t is None else round(t) for t in run["begins"]],
            "steps": [{k: s[k] for k in ("kind", "c", "h")} for s in run["steps"]]}


def copy_of(store, clock, off: bool = False) -> dict:
    """What goes out now. "log": None says that there is nothing to show."""
    book = Logbook(store, clock)
    if book.now is None:
        raise NotNow("the Pi's clock is not set yet")
    out = {"v": VERSION, "made": book.now, "log": None}
    log = None if off else chosen(store)
    if log is None:
        return out
    first, last = store.one("SELECT min(t), max(t) FROM sample WHERE device_id = ? AND link = 'ok' AND t >= ?", log["device_id"], log["t0"])
    shown = {"name": log["name"][:SHORT_NAME], "start": log["t0"], "now": None, "curve": None, "programme": _programme(store, book, log)}
    if first is not None:
        r = store.one("SELECT * FROM sample WHERE device_id = ? AND t = ? AND link = 'ok' ORDER BY id DESC LIMIT 1", log["device_id"], last)
        shown["now"] = _now(store, book, r)
        end = max(book.now, last, first + 1)
        shown["curve"] = _curve(Logs(store, book.now).graph(log["device_id"], first, end, first, end, WIDTHS[0]), first, end)
    return out | {"log": shown}


def kept(store, clock, log_id: int) -> tuple[str, bytes, list]:
    """A fermentation that is over, as a file for the records of the web site (FC80): what a visitor saw while it ran, from the first reading to
    the last, and the programmes as they ran. Field by field, as the copy: no notes, no brew's key, no fermenters, no name of a programme."""
    book = Logbook(store, clock)
    if book.now is None:
        raise Refused("The Pi's clock is not set yet, so it cannot tell the time. Try again in a few minutes.", 409)
    log = store.one("SELECT l.*, d.kind AS made_by FROM log l JOIN device d ON d.id = l.device_id WHERE l.id = ?", log_id)
    if log is None:
        raise Refused("There is no such log any more.", 404)
    if log["made_by"].startswith("sim"):
        raise Refused("The simulator made this log: the web site shows only real beer.", 409)
    first, last = store.one("SELECT min(t), max(t) FROM sample WHERE device_id = ? AND link = 'ok' AND t BETWEEN ? AND ?",
                            log["device_id"], log["t0"], log["t1"] or book.now)
    if first is None or last <= first:
        raise Refused("There is no reading in this log.", 409)
    curve = _curve(Logs(store, book.now).graph(log["device_id"], first, last, first, last, WIDTHS[0]), first, last)
    out = {"v": VERSION, "made": book.now, "log": {"name": log["name"][:SHORT_NAME], "start": log["t0"], "now": None, "curve": curve, "programme": None,
                                                   "ran": Runs(store, book).ran(log["device_id"], first, last)}}
    return f"{log['brew'] or slug(log['name']) or 'log'}-{utc(log['t0'])[:10]}-site.json", json.dumps(out, ensure_ascii=False, separators=(",", ":")).encode(), []


def key(copy: dict) -> str:
    """The same as long as only readings have come: another one goes out at once, above all when a log is not to be shown any more."""
    log = copy["log"]
    p = log and log["programme"]
    what = log and [log["name"], log["start"], p and [p["state"], p["step"], p["steps"], p["begins"]]]
    return hashlib.sha256(json.dumps(what).encode()).hexdigest()


def due(copy: dict, path: Path) -> bool:
    try:
        old = json.loads(path.read_text(encoding="utf-8"))
        before = old["made"]
        same = key(old) == key(copy)
    except (OSError, ValueError, KeyError, TypeError):
        return True
    if not same or before > copy["made"]:
        return True
    return copy["log"] is not None and copy["made"] - before >= EVERY_S - 30     # nothing to show: said once is enough


def write(copy: dict, path: Path) -> None:
    new = path.with_suffix(".new")
    new.write_text(json.dumps(copy, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    new.chmod(0o644)
    new.replace(path)


# in words ----------------------------------------------------------------------------------------

def _gone_out(path: Path) -> tuple[dict | None, bool]:
    """The newest copy, and whether it has gone out."""
    try:
        copy = json.loads(path.read_text(encoding="utf-8"))
        made = path.stat().st_mtime_ns
    except (OSError, ValueError):
        return None, False
    try:
        return copy, SENT.stat().st_mtime_ns >= made
    except OSError:
        return copy, False


def state(store, clock, path: Path) -> list[str]:
    book, log = Logbook(store, clock), None if SWITCHED_OFF.exists() else chosen(store)
    out = ["Visitors  " + ("switched off: sudo fermctl-visitors on" if SWITCHED_OFF.exists() else f"see the log {log['name']!r}" if log else "see nothing: no log that runs has Show to visitors")]
    copy, gone = _gone_out(path)
    if copy is None:
        return out + ["Copy      none since the Pi started"]
    ago = "" if book.now is None else f", {long(max(0, book.now - copy['made']))} ago"
    return out + [f"Copy      {path.stat().st_size / 1000:.1f} kB, " + ("with " + repr(copy["log"]["name"]) if copy["log"] else "says that there is nothing to show") + ago,
                  "Sent      " + ("yes" if gone else "NOT YET. It is tried again every minute; why not:  sudo journalctl -u fermctl-visitors-send -n 20 --no-pager")]


def check(store, clock, path: Path) -> list[tuple[bool, str]]:
    now, off = Logbook(store, clock).now, SWITCHED_OFF.exists()
    log = None if off else chosen(store)
    copy, gone = _gone_out(path)
    if copy is None:
        return [(False, "visitors: no copy has been made since the Pi started")]
    out = [((copy["log"] is not None) == (log is not None), "visitors: " + ("the copy is of the log that was chosen" if log else "nothing is shown, and the copy says so"))]
    if log and now is not None:
        out.append((now - copy["made"] < 2 * EVERY_S, f"visitors: newest copy {long(max(0, now - copy['made']))} old"))
    late = now is not None and now - copy["made"] > 180
    return out + [(gone or not late, "visitors: " + ("the copy went out" if gone else "the copy is on its way" if not late else "the copy did not go out: sudo journalctl -u fermctl-visitors-send -n 20 --no-pager"))]


def main(args: list[str], clock=None) -> int:
    clock, path = clock or PiClock(), OUT / COPY
    try:
        with closing(Reader(home())) as store:
            match args:
                case []:
                    copy = copy_of(store, clock, SWITCHED_OFF.exists())
                    if due(copy, path):
                        write(copy, path)
                case ["state"]:
                    print("\n".join(state(store, clock, path)))
                case ["check"]:
                    results = check(store, clock, path)
                    for good, text in results:
                        print(("PASS  " if good else "FAIL  ") + text)
                    return min(100, sum(not good for good, _ in results))
                case _:
                    print(__doc__)
                    return 2
    except (NotNow, sqlite3.OperationalError) as why:      # the second: above all with the logger stopped, whose shared index is then gone
        print(f"{'FAIL  visitors: ' if args == ['check'] else 'No copy: '}{why}")
        return 1 if args else 0          # not a fault of the unit that runs every minute
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
