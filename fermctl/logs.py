"""Logs as the page sees them (FC-206 to 210): what they hold, what may be written in them, the graph and the files.

A log is a window over the samples. Making, moving or deleting one never touches a sample; the logger deletes
those that are in no log once they are as old as the settings say (store.purge).
"""

import csv
import io
import json
import re
import sqlite3
import tempfile
import time
import zipfile
from pathlib import Path

from .gaps import LONGER, gaps
from .settings import current
from .store import NAME

BREW = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")          # both as BrewCalc has them (schema/validate.py)
FERMENTER = re.compile(r"[A-Za-z0-9]+")
CANONICAL = ("time", "fermenter", "quantity", "value", "unit", "source")     # BrewCalc's readings.py, HEADER
FULL = ("time", "temp_c", "set_c", "output", "heat_diff_c", "cool_diff_c", "link", "tries", "every_s", "programme", "target_c", "note")
KINDS = ("brewcalc", "full", "everything")
THIN_MIN = (0, 5, 10, 15, 30, 60)                     # 0: every reading
POINTS = 6000                                         # of one graph, at most


class Refused(Exception):
    """Asked for something that cannot be. The text is for the author."""

    def __init__(self, text: str, status: int = 400, **more):
        super().__init__(text)
        self.status, self.more = status, more


def utc(t: int) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


# what may be written ---------------------------------------------------------------------------

def _text(value, what: str, longest: int, needed: bool = False) -> str:
    if not isinstance(value, str):
        raise Refused(f"{what}: text")
    value = value.strip()
    if needed and not value:
        raise Refused(f"{what} is missing.")
    if len(value) > longest:
        raise Refused(f"{what} is too long: {len(value)} characters, at most {longest}.")
    return value


def _time(value, what: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 < value < 1 << 33:
        raise Refused(f"{what} is not a time.")
    return value


def _fermenters(value) -> str:
    if not isinstance(value, list) or not all(isinstance(x, str) for x in value):
        raise Refused("Fermenters: a list of IDs")
    ids = list(dict.fromkeys(x.strip() for x in value if x.strip()))
    if bad := [x for x in ids if not FERMENTER.fullmatch(x) or len(x) > 12]:
        raise Refused(f"{bad[0]!r} is not a fermenter of a BrewCalc design: letters and digits only, such as A, or A, B.")
    if len(ids) > 20:
        raise Refused("At most 20 fermenters.")
    return json.dumps(ids)


def _yes(value, what: str) -> int:
    if not isinstance(value, bool):
        raise Refused(f"{what}: yes or no")
    return int(value)


def _brew(value) -> str:
    value = _text(value, "The brew", 60)
    if value and not BREW.fullmatch(value):
        raise Refused(f"{value!r} is not a brew's key: small letters, digits and hyphens, such as pale-ale.")
    return value


FIELDS = {"name": lambda v: _text(v, "The name", 80, True), "brew": _brew, "fermenters": _fermenters,
          "notes": lambda v: _text(v, "The notes", 4000), "t0": lambda v: _time(v, "The start"),
          "t1": lambda v: None if v is None else _time(v, "The end"), "visitors": lambda v: _yes(v, "Show to visitors")}


def _fields(body: dict) -> dict:
    if unknown := set(body) - set(FIELDS):
        raise Refused(f"Unknown: {', '.join(sorted(unknown))}")
    return {k: FIELDS[k](v) for k, v in body.items()}


def _window(t0: int, t1: int | None, now: int) -> None:
    if t0 > now + 60:
        raise Refused("The start is in the future.")
    if t1 is not None and t1 > now + 60:
        raise Refused("The end is in the future. Leave it open, and close the log when it is over.")
    if t1 is not None and t1 <= t0:
        raise Refused("The end is not after the start.")


class Logs:
    def __init__(self, store, now: int | None, cache: dict | None = None):
        self.store, self.now = store, now             # now: None while the Pi's clock is not set
        self.cache = {} if cache is None else cache
        self.keep_days = current(store).keep_days

    def _now(self) -> int:
        if self.now is None:
            raise Refused("The Pi's clock is not set yet, so it cannot tell the time. Try again in a few minutes.", 409)
        return self.now

    def _log(self, log_id: int):
        log = self.store.one("SELECT * FROM log WHERE id = ?", log_id)
        if log is None:
            raise Refused("There is no such log any more.", 404)
        return log

    def _end(self, log) -> int:
        """Of what it holds so far."""
        if log["t1"] is not None:
            return log["t1"]
        last = self.store.one("SELECT max(t) FROM sample WHERE device_id = ?", log["device_id"])[0]
        return max(log["t0"] + 1, self.now or 0, last or 0)

    # reading ---------------------------------------------------------------------------------

    def every(self) -> list[dict]:
        return [self._shown(log) for log in self.store.all("SELECT * FROM log ORDER BY t1 IS NOT NULL, t0 DESC, id DESC")]

    def one(self, log_id: int) -> dict:
        return self._shown(self._log(log_id))

    def _shown(self, log) -> dict:
        n, holes = self._held(log)
        device = self.store.one("SELECT name, kind FROM device WHERE id = ?", log["device_id"])
        return {"id": log["id"], "device_id": log["device_id"], "device": device["name"], "simulated": device["kind"].startswith("sim"),
                "name": log["name"], "brew": log["brew"], "fermenters": json.loads(log["fermenters"]), "notes": log["notes"],
                "t0": log["t0"], "t1": log["t1"], "visitors": bool(log["visitors"]), "readings": n, "gaps": holes, "downloaded": self._downloaded(log),
                "marks": [dict(r) for r in self.store.all("SELECT id, t, text FROM annotation WHERE log_id = ? ORDER BY t, id", log["id"])]}

    def _held(self, log) -> tuple[int, int]:
        """How many readings and gaps. Worked out again only when a sample has come or gone in the window."""
        t0, t1 = log["t0"], self._end(log)
        stamp = (t0, log["t1"], *self.store.one("SELECT count(*), max(id) FROM sample WHERE device_id = ? AND t BETWEEN ? AND ?",
                                                log["device_id"], t0, t1))
        if log["id"] not in self.cache or self.cache[log["id"]][0] != stamp:
            n = self.store.one("SELECT count(*) FROM sample WHERE device_id = ? AND t BETWEEN ? AND ? AND link = 'ok'",
                               log["device_id"], t0, t1)[0]
            self.cache[log["id"]] = stamp, (n, len(gaps(self.store, log["device_id"], t0, t1)))
        return self.cache[log["id"]][1]

    def _downloaded(self, log) -> dict | None:
        """The last download, and whether any of them holds every reading there is."""
        rows = self.store.all("SELECT * FROM download WHERE log_id = ? ORDER BY id", log["id"])
        if not rows:
            return None
        first, last = self.store.one("SELECT min(t), max(t) FROM sample WHERE device_id = ? AND link = 'ok' AND t BETWEEN ? AND ?",
                                     log["device_id"], log["t0"], self._end(log))
        whole = any(r["every_min"] == 0 and (first is None or r["t0"] <= first and r["t1"] >= last) for r in rows)
        notes = any(r["kind"] != "brewcalc" for r in rows)
        r = rows[-1]
        return {"t": r["t"], "kind": r["kind"], "every_min": r["every_min"], "to": r["t1"], "whole": whole, "with_notes": notes}

    # writing ---------------------------------------------------------------------------------

    def create(self, body: dict) -> dict:
        now, f = self._now(), _fields(body)
        if "name" not in f:
            raise Refused("The name is missing.")
        t0, t1 = f.get("t0", now), f.get("t1")
        _window(t0, t1, now)
        with self.store.tx():
            log_id = self.store.add_log(self.store.active_device()["id"], f["name"], t0, t1)
            self._write(log_id, {k: v for k, v in f.items() if k not in ("name", "t0", "t1")})
        return self.one(log_id)

    def change(self, log_id: int, body: dict) -> dict:
        body = dict(body)
        sure = body.pop("sure", False) is True
        f = _fields(body)
        with self.store.tx():
            log = self._log(log_id)
            if "t0" in f or "t1" in f:
                now = self._now()
                t0, t1 = f.get("t0", log["t0"]), f["t1"] if "t1" in f else log["t1"]
                _window(t0, t1, now)
                lost = self.store.old_and_only_in(log_id, now, t0, t1, self.keep_days)
                if lost and not sure:
                    raise Refused(f"{lost} readings older than {self.keep_days} days would then be in no log, and are deleted in the coming nights.",
                                  409, lost=lost)
            self._write(log_id, f)
        return self.one(log_id)

    def _write(self, log_id: int, f: dict) -> None:
        for k, v in f.items():                        # the names come from FIELDS, never from outside
            self.store.db.execute(f"UPDATE log SET {k} = ? WHERE id = ?", (v, log_id))

    def before_delete(self, log_id: int) -> dict:
        """What the author is told before a deletion (FC-209)."""
        log = self._log(log_id)
        return self._shown(log) | {"old": self.store.old_and_only_in(log_id, self._now(), keep_days=self.keep_days), "keep_days": self.keep_days}

    def delete(self, log_id: int, body: dict) -> dict:
        """The log and its notes at once. Its samples go as any that are in no log, by their age."""
        if len(body) != 1 or body.get("sure") is not True:
            raise Refused("A log is deleted only after the question.", 409)
        with self.store.tx():
            self._log(log_id)
            self.store.db.execute("DELETE FROM log WHERE id = ?", (log_id,))
        self.cache.pop(log_id, None)
        return {"deleted": log_id}

    def add_mark(self, log_id: int, body: dict) -> dict:
        if set(body) - {"t", "text"}:
            raise Refused("A note has a time and a text.")
        t, text = _time(body.get("t"), "The time"), _text(body.get("text"), "The note", 500, True)
        with self.store.tx():
            self._log(log_id)
            self.store.db.execute("INSERT INTO annotation (log_id, t, text) VALUES (?, ?, ?)", (log_id, t, text))
        return self.one(log_id)

    def change_mark(self, mark_id: int, body: dict) -> dict:
        if set(body) - {"t", "text"}:
            raise Refused("A note has a time and a text.")
        with self.store.tx():
            mark = self._mark(mark_id)
            t = _time(body["t"], "The time") if "t" in body else mark["t"]
            text = _text(body["text"], "The note", 500, True) if "text" in body else mark["text"]
            self.store.db.execute("UPDATE annotation SET t = ?, text = ? WHERE id = ?", (t, text, mark_id))
        return self.one(mark["log_id"])

    def delete_mark(self, mark_id: int) -> dict:
        with self.store.tx():
            mark = self._mark(mark_id)
            self.store.db.execute("DELETE FROM annotation WHERE id = ?", (mark_id,))
        return self.one(mark["log_id"])

    def _mark(self, mark_id: int):
        mark = self.store.one("SELECT * FROM annotation WHERE id = ?", mark_id)
        if mark is None:
            raise Refused("There is no such note any more.", 404)
        return mark

    def note_download(self, items: list) -> dict:
        """The page says so once it has the whole file: a file asked for is not yet a file on the disk."""
        now = self._now()
        if not isinstance(items, list) or not all(isinstance(x, dict) and set(x) == {"log", "kind", "every_min", "t0", "t1"} for x in items):
            raise Refused("What was downloaded?")
        with self.store.tx():
            for x in items:
                if x["kind"] not in KINDS or x["every_min"] not in THIN_MIN or isinstance(x["log"], bool) or not isinstance(x["log"], int):
                    raise Refused("What was downloaded?")
                self._log(x["log"])
                self.store.db.execute("INSERT INTO download (log_id, t, kind, every_min, t0, t1) VALUES (?, ?, ?, ?, ?, ?)",
                                      (x["log"], now, x["kind"], x["every_min"], _time(x["t0"], "The start"), _time(x["t1"], "The end")))
        return {"logs": self.every()}

    # the graph -------------------------------------------------------------------------------

    def graph(self, device_id: int, t0: int, t1: int, view0: int, view1: int, width: int) -> dict:
        """What the page draws of [t0, t1]: for each of `width` steps the lowest and the highest reading, in the order
        they came, so that no peak is lost. Figures are of the part in view."""
        if not (0 < t0 <= view0 < view1 <= t1 < 1 << 33):
            raise Refused("Which time?")
        step = max(1.0, (t1 - t0) / min(max(width, 50), POINTS // 2))
        holes = gaps(self.store, device_id, t0, t1)
        breaks = iter([g.t1 for g in holes] + [1 << 62])
        brk = next(breaks)
        points, sets, runs, aims, lot = [], [], [], [], []
        until, last, known = None, None, False
        n, total, low, high, on = 0, 0.0, None, None, {"heating": 0, "cooling": 0}

        def flush():
            if lot:
                a, b = min(lot, key=lambda p: p[1]), max(lot, key=lambda p: p[1])
                points.extend([a] if a[1] == b[1] else sorted((a, b)))
                lot.clear()

        for t, every, c, s, out, kind, aim in self.store.db.execute(
                "SELECT t, every_s, temp_c, set_c, output, step, target_c FROM sample WHERE device_id = ? AND t BETWEEN ? AND ? AND link = 'ok'"
                " ORDER BY t, id", (device_id, t0, t1)):
            broken = last is None
            while brk <= t:                           # readings go on after a gap
                broken, brk = True, next(breaks)
            if broken and last is not None:
                flush()
                points.append(None)
                until = None
            if until is None or t >= until:
                flush()
                until = t + step
            lot.append((t, c))
            if broken or sets[-1][2] != s:
                sets.append([t, t + every, s])
            else:
                sets[-1][1] = t + every
            known = known or out is not None
            if aim is not None:                       # what a programme wanted: a line for each kind of step, with its corners
                line = aims[-1] if aims and not broken and aims[-1]["kind"] == kind and t - aims[-1]["last"][0] <= LONGER * every else None
                if line is None:
                    aims.append(line := {"kind": kind, "points": [[t, aim]]})
                elif abs(aim - line["points"][-1][1]) >= 0.05:
                    line["points"] += [p for p in (line["last"], [t, aim]) if p[0] > line["points"][-1][0]]
                line["last"] = [t, aim]
            if out in on:
                if not broken and runs and runs[-1][2] == out and runs[-1][1] >= t - every:
                    runs[-1][1] = t + every
                else:
                    runs.append([t, t + every, out])
            if view0 <= t <= view1:
                n, total = n + 1, total + c
                low, high = c if low is None else min(low, c), c if high is None else max(high, c)
                if out in on:
                    on[out] += every
            last = t
        flush()
        for line in aims:
            line["points"] += [p for p in [line.pop("last")] if p[0] > line["points"][-1][0]]
        return {"t0": t0, "t1": t1, "points": points, "sets": sets, "runs": runs, "aims": aims, "output_known": known or last is None,
                "gaps": [{"t0": g.t0, "t1": g.t1, "why": list(g.why), "open": g.open} for g in holes],
                "view": {"t0": view0, "t1": view1, "readings": n, "low": low, "high": high, "mean": round(total / n, 2) if n else None,
                         "heated_s": on["heating"], "cooled_s": on["cooling"]}}

    # files -----------------------------------------------------------------------------------

    def _readings(self, log, every_min: int):
        """The samples of a log; thinned, the first answer at or after each mark of the clock. None is made up."""
        if every_min not in THIN_MIN:
            raise Refused(f"One reading every {', '.join(map(str, THIN_MIN[1:]))} minutes, or 0 for every one.")
        mark = None
        for r in self.store.db.execute("SELECT * FROM sample WHERE device_id = ? AND t BETWEEN ? AND ? ORDER BY t, id",
                                       (log["device_id"], log["t0"], self._end(log))):
            if every_min:
                if r["link"] != "ok" or r["t"] // (every_min * 60) == mark:
                    continue
                mark = r["t"] // (every_min * 60)
            yield r

    def _base(self, log) -> str:
        return f"{log['brew'] or slug(log['name']) or 'log'}-{time.strftime('%Y-%m-%d', time.gmtime(log['t0']))}"

    def _covers(self, log, kind: str, every_min: int) -> dict:
        return {"log": log["id"], "kind": kind, "every_min": every_min, "t0": log["t0"], "t1": self._end(log)}

    def brewcalc_csv(self, log_id: int, every_min: int) -> tuple[str, bytes, dict]:
        """BrewCalc's own form (BC-REQ-202): a line for each fermenter. Its import works to the minute and would leave out a last
        reading some seconds past it, so times are given to the nearest minute here, and exactly in the full file."""
        log = self._log(log_id)
        ids = sorted(json.loads(log["fermenters"]))
        if not ids:
            raise Refused("BrewCalc files readings under a fermenter. Say in the log which ones the probe stands for, such as A, B.", 409)
        source = slug(self.store.one("SELECT name FROM device WHERE id = ?", log["device_id"])[0])
        out, before = [",".join(CANONICAL)], None
        for r in self._readings(log, every_min):
            minute = (r["t"] + 30) // 60 * 60
            if r["link"] != "ok" or minute == before:
                continue
            before = minute
            out += [f"{utc(minute)},{x},temperature,{float(r['temp_c'])!r},degC,{source}" for x in ids]
        if before is None:
            raise Refused("There is no reading in this log.", 409)
        return f"{self._base(log)}-brewcalc.csv", ("\n".join(out) + "\n").encode(), self._covers(log, "brewcalc", every_min)

    def full_csv(self, log_id: int, every_min: int) -> tuple[str, bytes, dict]:
        """Every column, the samples without an answer too, and each note on a line of its own at its time."""
        log = self._log(log_id)
        text = io.StringIO()
        out = csv.writer(text, lineterminator="\n")
        out.writerow(FULL)
        notes = [(r["t"], " ".join(r["text"].split())) for r in
                 self.store.all("SELECT t, text FROM annotation WHERE log_id = ? ORDER BY t, id", log_id)]
        for r in self._readings(log, every_min):
            while notes and notes[0][0] <= r["t"]:
                t, note = notes.pop(0)
                out.writerow([utc(t)] + [""] * (len(FULL) - 2) + [note])
            out.writerow([utc(r["t"]), r["temp_c"], r["set_c"], r["output"], r["heat_diff"], r["cool_diff"], r["link"], r["tries"],
                          r["every_s"], r["step"], r["target_c"], ""])
        for t, note in notes:
            out.writerow([utc(t)] + [""] * (len(FULL) - 2) + [note])
        return f"{self._base(log)}-full.csv", text.getvalue().encode(), self._covers(log, "full", every_min)

    def everything(self) -> tuple[str, bytes, list[dict]]:
        """The whole database, and every log as files that can be read without this program (FC-231)."""
        covers = []
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            copy = Path(folder) / NAME
            to = sqlite3.connect(copy)
            try:
                self.store.db.backup(to, pages=2000, sleep=0)
                to.execute("PRAGMA journal_mode=DELETE")
                if to.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                    raise sqlite3.DatabaseError("the copy is damaged")
            finally:
                to.close()
            packed = io.BytesIO()
            with zipfile.ZipFile(packed, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
                z.write(copy, NAME)
                z.writestr("README.txt", README)
                for log in self.store.all("SELECT * FROM log ORDER BY t0, id"):
                    base = f"logs/{log['id']}-{self._base(log)}"
                    z.writestr(f"{base}-full.csv", self.full_csv(log["id"], 0)[1])
                    if json.loads(log["fermenters"]):
                        try:
                            z.writestr(f"{base}-brewcalc.csv", self.brewcalc_csv(log["id"], 0)[1])
                        except Refused:               # no reading in it
                            pass
                    shown = self._shown(log)
                    about = {k: shown[k] for k in ("name", "brew", "fermenters", "device", "notes", "readings", "gaps")}
                    about |= {"from": utc(log["t0"]), "to": utc(log["t1"]) if log["t1"] else None,
                              "annotations": [{"time": utc(m["t"]), "text": m["text"]} for m in shown["marks"]]}
                    z.writestr(f"{base}.json", json.dumps(about, indent=2, ensure_ascii=False) + "\n")
                    covers.append(self._covers(log, "everything", 0))
        day = time.strftime("%Y-%m-%d", time.gmtime(self.now if self.now is not None else time.time()))
        return f"fermenter-{day}.zip", packed.getvalue(), covers


README = """Everything the fermentation controller holds. All times are UTC.

fermctl.db   the whole database (SQLite 3): every reading, in a log or not, and what the logger did.
             To go back to it: stop the logger, put this file in place of the one on the Pi, start the logger.
logs/        each log three times: -full.csv with every column and the notes, -brewcalc.csv for BrewCalc's
             "Import CSV" (only if the log says which fermenters it stands for), .json with its details.

The address and the key of the ITC are not in here.
"""
