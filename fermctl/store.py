"""Everything that is kept, in one SQLite file (FC-205, 206, 210, 231, 232).

Times are UTC, whole seconds since 1970. `t` is empty while the Pi's clock has not been set yet; `mono` is
the time since that start of the Pi, and turns into `t` later (timekeeper.py).

A failed write is not handled here: the error ends the service, and systemd starts it again.
"""

import json
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

NAME = "fermctl.db"
KEEP_COPIES = 7
WAITS = "waits: "                        # how `command.why` begins for a write that is due and not sent yet
KEEP_DAYS = 90                           # samples outside any log (FC-205), unless the settings say otherwise
PURGE_AT_MOST = 10_000                   # a night: a week's worth, so that a clock gone mad cannot empty the file

# Each entry takes the file from one version to the next. Never edit one that has been on the Pi: add another.
# A statement ends at a semicolon that ends its line, so no comment after one.
MIGRATIONS = ["""
CREATE TABLE device (
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL,                  -- 'sim308', 'itc308'; later others, such as an iSpindel
    name TEXT NOT NULL UNIQUE,
    every_s INTEGER NOT NULL DEFAULT 60 CHECK (every_s BETWEEN 60 AND 3600),
    active INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE boot (                      -- one row for each start of the Pi
    id INTEGER PRIMARY KEY,
    key TEXT NOT NULL UNIQUE,
    believed_t REAL NOT NULL,            -- UTC at power-up by the clock as it was when first looked at, right or wrong
    zero_t REAL                          -- UTC at power-up; empty until the clock was set
);
CREATE TABLE sample (
    id INTEGER PRIMARY KEY,
    device_id INTEGER NOT NULL REFERENCES device,
    boot_id INTEGER NOT NULL REFERENCES boot,
    mono REAL NOT NULL,
    t INTEGER,
    every_s INTEGER NOT NULL,            -- the interval in force, so that a gap can be told from a slow rhythm
    link TEXT NOT NULL,                  -- 'ok', 'down', 'refused' (error 914), 'unit' (set to °F), 'bad' (answer not understood)
    tries INTEGER NOT NULL,
    temp_c REAL,
    set_c REAL,
    output TEXT,                         -- 'heating', 'cooling', 'off'; empty while not known which data point it is
    heat_diff REAL,
    cool_diff REAL,
    extra TEXT,                          -- JSON, what only one kind of device has
    CHECK ((link = 'ok') = (temp_c IS NOT NULL))    -- FC-210: no answer, no value
);
CREATE INDEX sample_t ON sample (device_id, t);
CREATE INDEX sample_no_t ON sample (boot_id) WHERE t IS NULL;
CREATE TABLE event (
    id INTEGER PRIMARY KEY,
    boot_id INTEGER NOT NULL REFERENCES boot,
    mono REAL NOT NULL,
    t INTEGER,
    device_id INTEGER REFERENCES device,
    kind TEXT NOT NULL,
    detail TEXT NOT NULL                 -- JSON
);
CREATE INDEX event_t ON event (t);
CREATE TABLE log (                       -- FC-206: a named window, nothing more; what 207 needs comes with the page
    id INTEGER PRIMARY KEY,
    device_id INTEGER NOT NULL REFERENCES device,
    name TEXT NOT NULL,
    t0 INTEGER NOT NULL,
    t1 INTEGER,                          -- empty: still open
    CHECK (t1 IS NULL OR t1 > t0)
);
INSERT INTO device (kind, name, active) VALUES ('sim308', 'Simulator', 1), ('itc308', 'ITC-308-WIFI', 0);
""", """
-- FC-207: the brew's key in the records; the fermenters as JSON, by the IDs of BrewCalc's design
ALTER TABLE log ADD COLUMN brew TEXT NOT NULL DEFAULT '';
ALTER TABLE log ADD COLUMN fermenters TEXT NOT NULL DEFAULT '[]';
ALTER TABLE log ADD COLUMN notes TEXT NOT NULL DEFAULT '';
CREATE TABLE annotation (
    id INTEGER PRIMARY KEY,
    log_id INTEGER NOT NULL REFERENCES log ON DELETE CASCADE,
    t INTEGER NOT NULL,
    text TEXT NOT NULL
);
CREATE INDEX annotation_log ON annotation (log_id, t);
CREATE TABLE download (                  -- what has reached the author's disk, for the question before a deletion (FC-209)
    id INTEGER PRIMARY KEY,
    log_id INTEGER NOT NULL REFERENCES log ON DELETE CASCADE,
    t INTEGER NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('brewcalc', 'full', 'everything')),
    every_min INTEGER NOT NULL,          -- 0: every reading
    t0 INTEGER NOT NULL,                 -- the window it held
    t1 INTEGER NOT NULL
);
CREATE INDEX download_log ON download (log_id);
""", """
-- P5, programmes. The logger says here whether the limits may be used: only once T3 has settled which difference is which (FC-219)
ALTER TABLE device ADD COLUMN limits INTEGER NOT NULL DEFAULT 0;
-- what the running programme wanted when the sample was taken: 'ramp', 'hold', 'high', 'low', and °C; empty: none in control
ALTER TABLE sample ADD COLUMN step TEXT;
ALTER TABLE sample ADD COLUMN target_c REAL;
CREATE TABLE programme (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    start_c REAL,                        -- where a first ramp begins; empty: at the beer's temperature
    steps TEXT NOT NULL,                 -- JSON, see programme.py
    every_min INTEGER NOT NULL,          -- a set point is written at most this often (FC-213)
    wide_c REAL NOT NULL,                -- the difference on the idle side of a limit
    follow_c REAL NOT NULL               -- the step in which a limit's set point follows the beer
);
CREATE TABLE run (                       -- a programme at work, with a copy of it: changing the programme changes no run
    id INTEGER PRIMARY KEY,
    device_id INTEGER NOT NULL REFERENCES device,
    name TEXT NOT NULL,
    start_c REAL,
    steps TEXT NOT NULL,
    every_min INTEGER NOT NULL,
    wide_c REAL NOT NULL,
    follow_c REAL NOT NULL,
    t0 INTEGER NOT NULL,                 -- when it was to start: the pitch, for example. Can be to come
    state TEXT NOT NULL CHECK (state IN ('running', 'paused', 'done', 'stopped')),
    why TEXT NOT NULL DEFAULT '',        -- of a pause: 'you', 'by_hand', 'failed', 'jump', 'refused', 'device'
    detail TEXT NOT NULL DEFAULT '{}',   -- JSON, to that
    step INTEGER NOT NULL DEFAULT 0,
    step_t0 INTEGER NOT NULL,
    from_c REAL,                         -- where the present ramp began
    sure TEXT NOT NULL DEFAULT '[]',     -- JSON: the steps whose jump above 5 °C the author has confirmed (FC-220)
    taken INTEGER NOT NULL DEFAULT 0,    -- 0: started, resumed or skipped just now, and the logger has not taken over yet
    failed INTEGER NOT NULL DEFAULT 0,   -- writes in a row that the ITC did not take (FC-221)
    slow_t INTEGER,                      -- catching up since then, from slow_c, at 0.5 °C/h (FC-222)
    slow_c REAL,
    paused_t INTEGER,
    ended_t INTEGER,
    rev INTEGER NOT NULL DEFAULT 0       -- one more at each change: the page and the logger both write here, and neither over the other
);
CREATE UNIQUE INDEX run_one ON run (device_id) WHERE state IN ('running', 'paused');
CREATE TABLE command (                   -- every write to the ITC: what was asked, whether it was sent, what was read back
    id INTEGER PRIMARY KEY,
    device_id INTEGER NOT NULL REFERENCES device,
    run_id INTEGER REFERENCES run ON DELETE CASCADE,
    step INTEGER,
    t INTEGER NOT NULL,
    kind TEXT NOT NULL,                  -- 'taken' (nothing written: what was found), 'set', 'limit', 'release'
    state TEXT NOT NULL,                 -- 'asked', 'sent', 'ok', 'failed', 'unsent'. Left at 'sent': the program ended there, so nobody knows
    beer_c REAL,
    set_c REAL,
    heat_diff REAL,
    cool_diff REAL,
    got_set_c REAL,
    got_heat_diff REAL,
    got_cool_diff REAL,
    why TEXT NOT NULL DEFAULT ''
);
CREATE INDEX command_run ON command (run_id);
CREATE INDEX command_device ON command (device_id);
CREATE INDEX command_asked ON command (device_id) WHERE state = 'asked';
""", """
-- P5b, settings: every change of one, for ever. What holds is the last one of each key, or the default (settings.py)
CREATE TABLE setting_change (
    id INTEGER PRIMARY KEY,
    t INTEGER NOT NULL,
    device_id INTEGER REFERENCES device, -- of the sampling interval, which each controller has for itself (device.every_s); else empty
    key TEXT NOT NULL,
    old REAL NOT NULL,
    new REAL NOT NULL
);
CREATE INDEX setting_change_key ON setting_change (key, id);
-- how fast it is catching up; empty: 0.5, as it was before
ALTER TABLE run ADD COLUMN slow_c_h REAL;
-- the normal difference that was last given to this ITC, or taken for given
ALTER TABLE device ADD COLUMN narrow_c REAL NOT NULL DEFAULT 0.3;
""", """
-- the normal difference is two now, one for heating and one for cooling; what was changed before was changed for both
ALTER TABLE device RENAME COLUMN narrow_c TO heat_diff_c;
ALTER TABLE device ADD COLUMN cool_diff_c REAL NOT NULL DEFAULT 0.3;
UPDATE device SET cool_diff_c = heat_diff_c;
INSERT INTO setting_change (t, device_id, key, old, new) SELECT t, device_id, 'cool_diff_c', old, new FROM setting_change WHERE key = 'narrow_c' ORDER BY id;
UPDATE setting_change SET key = 'heat_diff_c' WHERE key = 'narrow_c';
""", """
-- FC-242: whether visitors may see this log (visitors.py). Not unless the author says so
ALTER TABLE log ADD COLUMN visitors INTEGER NOT NULL DEFAULT 0;
"""]


class Store:
    def __init__(self, folder: Path, safe: bool = True):
        """safe=False: do not wait for the disk. For the tests that write weeks of samples."""
        self.folder = Path(folder)
        self.copies_folder = self.folder / "copies"
        self.db = sqlite3.connect(self.folder / NAME, timeout=30, isolation_level=None)
        try:
            self.db.row_factory = sqlite3.Row
            self.db.execute("PRAGMA journal_mode=WAL")
            self.db.execute(f"PRAGMA synchronous={'FULL' if safe else 'OFF'}")   # FULL: a commit survives a power cut
            self.db.execute("PRAGMA foreign_keys=ON")
            self._migrate()
        except BaseException:
            self.db.close()
            raise

    def _migrate(self) -> None:
        if self.db.execute("PRAGMA user_version").fetchone()[0] == len(MIGRATIONS):
            return                       # the page opens the file at every request: no write lock for nothing
        with self.tx():
            have = self.db.execute("PRAGMA user_version").fetchone()[0]
            if have > len(MIGRATIONS):
                raise RuntimeError(f"the database is of version {have}, newer than this program ({len(MIGRATIONS)})")
            for script in MIGRATIONS[have:]:
                for statement in script.split(";\n"):
                    if statement.strip():
                        self.db.execute(statement)
            if have < len(MIGRATIONS):
                self.db.execute(f"PRAGMA user_version={len(MIGRATIONS)}")

    @contextmanager
    def tx(self):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            self.db.execute("ROLLBACK")
            raise
        self.db.execute("COMMIT")

    def one(self, sql: str, *values):
        return self.db.execute(sql, values).fetchone()

    def all(self, sql: str, *values) -> list[sqlite3.Row]:
        return self.db.execute(sql, values).fetchall()

    def close(self) -> None:
        self.db.close()

    # devices ---------------------------------------------------------------------------------

    def active_device(self) -> sqlite3.Row:
        return self.one("SELECT * FROM device WHERE active ORDER BY id")

    def use(self, kind: str) -> None:
        with self.tx():
            self.db.execute("UPDATE device SET active = (kind = ?)", (kind,))

    def set_interval(self, device_id: int, every_s: int) -> None:
        self.db.execute("UPDATE device SET every_s = ? WHERE id = ?", (every_s, device_id))

    def add_setting(self, t: int, key: str, old: float, new: float, device_id=None) -> None:
        self.db.execute("INSERT INTO setting_change (t, device_id, key, old, new) VALUES (?, ?, ?, ?, ?)", (t, device_id, key, old, new))

    # time ------------------------------------------------------------------------------------

    def boot(self, key: str, believed_t: float) -> sqlite3.Row:
        self.db.execute("INSERT INTO boot (key, believed_t) VALUES (?, ?) ON CONFLICT DO NOTHING", (key, believed_t))
        return self.one("SELECT * FROM boot WHERE key = ?", key)

    def set_zero(self, boot_id: int, zero_t: float) -> None:
        self.db.execute("UPDATE boot SET zero_t = ? WHERE id = ?", (zero_t, boot_id))

    def place(self, boot_id: int, zero_t: float) -> int:
        """The clock has been set: give everything of this start its time. Returns how many samples got one."""
        with self.tx():
            self.set_zero(boot_id, zero_t)
            count = 0
            for table in ("event", "sample"):
                count = self.db.execute(
                    f"UPDATE {table} SET t = CAST(round(? + mono) AS INTEGER) WHERE boot_id = ? AND t IS NULL",
                    (zero_t, boot_id)).rowcount
            return count

    # writing ---------------------------------------------------------------------------------

    def add_sample(self, device, boot_id: int, mono: float, t: int | None, link: str, tries: int, reading=None, wanted=(None, None)) -> None:
        r = reading
        self.db.execute(
            "INSERT INTO sample (device_id, boot_id, mono, t, every_s, link, tries, temp_c, set_c, output, heat_diff,"
            " cool_diff, step, target_c) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (device["id"], boot_id, round(mono, 1), t, device["every_s"], link, tries,
             *((r.temp_c, r.set_c, r.output, r.heat_diff, r.cool_diff) if r else (None,) * 5), *wanted))

    def add_event(self, boot_id: int, mono: float, t: int | None, kind: str, detail: dict, device_id=None) -> None:
        self.db.execute("INSERT INTO event (boot_id, mono, t, device_id, kind, detail) VALUES (?, ?, ?, ?, ?, ?)",
                        (boot_id, round(mono, 1), t, device_id, kind, json.dumps(detail, ensure_ascii=False)))

    def alarms(self, device_id: int) -> tuple[float, float] | None:
        """The ITC's own AL and AH as last read, or None if they never were. Kept as an event when they change, not with every sample."""
        r = self.one("SELECT detail FROM event WHERE device_id = ? AND kind = 'alarms' ORDER BY id DESC LIMIT 1", device_id)
        d = json.loads(r["detail"]) if r else None
        return (d["low"], d["high"]) if d and {"low", "high"} <= d.keys() else None

    # programmes ------------------------------------------------------------------------------

    def present_run(self, device_id: int) -> sqlite3.Row | None:
        """The one that is running or paused. There is never more than one."""
        return self.one("SELECT * FROM run WHERE device_id = ? AND state IN ('running', 'paused')", device_id)

    def change_run(self, run_id: int, rev: int, new: dict) -> bool:
        """False: somebody else has changed it since `rev`, and nothing was done."""
        columns = ", ".join(f"{k} = ?" for k in new)  # names from the program, never from outside
        return self.db.execute(f"UPDATE run SET {columns}, rev = rev + 1 WHERE id = ? AND rev = ?", (*new.values(), run_id, rev)).rowcount == 1

    def add_command(self, device_id: int, t: int, kind: str, state: str, run_id=None, step=None, beer_c=None, new=None, got=None) -> int:
        three = ("set_c", "heat_diff", "cool_diff")
        return self.db.execute(
            "INSERT INTO command (device_id, run_id, step, t, kind, state, beer_c, set_c, heat_diff, cool_diff, got_set_c, got_heat_diff,"
            " got_cool_diff) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (device_id, run_id, step, t, kind, state, beer_c, *(getattr(new, k, None) for k in three), *(getattr(got, k, None) for k in three))).lastrowid

    def last_command(self, run_id: int):
        return self.one("SELECT * FROM command WHERE run_id = ? ORDER BY id DESC LIMIT 1", run_id)

    def settle_command(self, command_id: int, state: str, why: str = "", got=None) -> None:
        self.db.execute("UPDATE command SET state = ?, why = ?, got_set_c = ?, got_heat_diff = ?, got_cool_diff = ? WHERE id = ?",
                        (state, why, *(getattr(got, k, None) for k in ("set_c", "heat_diff", "cool_diff")), command_id))

    # logs ------------------------------------------------------------------------------------

    def add_log(self, device_id: int, name: str, t0: int, t1: int | None = None) -> int:
        return self.db.execute("INSERT INTO log (device_id, name, t0, t1) VALUES (?, ?, ?, ?)",
                               (device_id, name, t0, t1)).lastrowid

    def move_log(self, log_id: int, t0: int, t1: int | None) -> None:
        self.db.execute("UPDATE log SET t0 = ?, t1 = ? WHERE id = ?", (t0, t1, log_id))

    def output_since(self, device_id: int, t: int | None, output: str | None) -> int | None:
        """Since when it heats, cools or rests as it did at t; None if it never did anything else."""
        other = None if t is None else self.one("SELECT t FROM sample WHERE device_id = ? AND t < ? AND link = 'ok' AND output IS NOT ?"
                                                " ORDER BY t DESC LIMIT 1", device_id, t, output)
        return self.one("SELECT min(t) FROM sample WHERE device_id = ? AND t > ? AND link = 'ok'", device_id, other["t"])[0] if other else None

    def old_and_only_in(self, log_id: int, now: int, t0: int | None = None, t1: int | None = None, keep_days: int = KEEP_DAYS) -> int:
        """Readings older than keep_days that only this log keeps: the next nights would delete them if it went.
        With t0 (and t1): if it were moved to that window."""
        return self.one(
            "SELECT count(*) FROM sample s JOIN log l ON l.id = ? WHERE s.device_id = l.device_id AND s.link = 'ok'"
            " AND s.t >= l.t0 AND s.t <= coalesce(l.t1, ?) AND s.t < ?"
            " AND NOT (? IS NOT NULL AND s.t >= ? AND (? IS NULL OR s.t <= ?))"
            " AND NOT EXISTS (SELECT 1 FROM log o WHERE o.id <> l.id AND o.device_id = s.device_id AND s.t >= o.t0"
            " AND (o.t1 IS NULL OR s.t <= o.t1))",
            log_id, now, now - keep_days * 86400, t0, t0, t1, t1)[0]

    def samples(self, device_id: int, t0: int, t1: int | None = None) -> list[sqlite3.Row]:
        return self.all("SELECT * FROM sample WHERE device_id = ? AND t >= ? AND t <= ? ORDER BY t, id",
                        device_id, t0, 1 << 62 if t1 is None else t1)

    def log_samples(self, log_id: int) -> list[sqlite3.Row]:
        log = self.one("SELECT * FROM log WHERE id = ?", log_id)
        return self.samples(log["device_id"], log["t0"], log["t1"])

    # every night -----------------------------------------------------------------------------

    def in_no_log(self, before: int) -> int:
        """Readings from before then that no log keeps."""
        return self.one("SELECT count(*) FROM sample s WHERE t < ? AND link = 'ok' AND NOT EXISTS (SELECT 1 FROM log WHERE device_id = s.device_id"
                        " AND s.t >= t0 AND (t1 IS NULL OR s.t <= t1))", before)[0]

    def purge(self, now: int, keep_days: int = KEEP_DAYS) -> int:
        """Delete what is older than keep_days and in no log. Returns the number of samples."""
        cutoff = now - keep_days * 86400
        with self.tx():
            gone = self.db.execute(
                "DELETE FROM sample WHERE id IN (SELECT id FROM sample s WHERE t < ? AND NOT EXISTS (SELECT 1 FROM log"
                " WHERE device_id = s.device_id AND s.t >= t0 AND (t1 IS NULL OR s.t <= t1)) ORDER BY t LIMIT ?)",
                (cutoff, PURGE_AT_MOST)).rowcount
            self.db.execute(
                "DELETE FROM event WHERE id IN (SELECT id FROM event e WHERE t < ? AND kind <> 'alarms' AND NOT EXISTS (SELECT 1 FROM log"
                " WHERE e.t >= t0 AND (t1 IS NULL OR e.t <= t1)) ORDER BY t LIMIT ?)", (cutoff, PURGE_AT_MOST))
            # Readings of a start whose clock was never set are older than the next start that has a time
            for table in ("sample", "event"):
                self.db.execute(f"DELETE FROM {table} WHERE t IS NULL AND boot_id < "
                                "(SELECT max(id) FROM boot WHERE zero_t < ?)" + (" AND kind <> 'alarms'" if table == "event" else ""), (cutoff,))
        return gone

    def copies(self) -> list[Path]:
        return sorted(self.copies_folder.glob("fermctl-????-??-??.db"))

    def copy(self, day: str, alive=lambda: None) -> Path:
        """A whole, checked copy of the file, while it is in use. The last seven are kept."""
        self.copies_folder.mkdir(exist_ok=True)
        path = self.copies_folder / f"fermctl-{day}.db"
        new = path.with_suffix(".new")
        new.unlink(missing_ok=True)
        to = sqlite3.connect(new)
        try:
            self.db.backup(to, pages=2000, sleep=0, progress=lambda *_: alive())
            to.execute("PRAGMA journal_mode=DELETE")          # one file, without companions
            if (found := to.execute("PRAGMA quick_check").fetchone()[0]) != "ok":
                raise sqlite3.DatabaseError(f"the copy is damaged: {found}")
        finally:
            to.close()
        with open(new, "rb+") as f:
            os.fsync(f.fileno())
        new.replace(path)
        for old in self.copies()[:-KEEP_COPIES]:
            old.unlink()
        return path


def is_damage(err: sqlite3.Error) -> bool:
    """Damage, and not a disk that is full, read-only or busy: those must not cost us the file."""
    return isinstance(err, sqlite3.DatabaseError) and not isinstance(err, sqlite3.OperationalError)


def sound(path: Path) -> bool:
    db = sqlite3.connect(path, timeout=30)
    try:
        return db.execute("PRAGMA quick_check").fetchone()[0] == "ok"
    except sqlite3.DatabaseError as err:
        if is_damage(err):
            return False
        raise
    finally:
        db.close()


def open_store(folder: Path, stamp: str, safe: bool = True) -> tuple[Store, dict | None]:
    """Open the file; if it is damaged, put it aside and go on from the last good nightly copy.

    Returns the store and, if that happened, what was done. The damaged file is kept.
    """
    folder = Path(folder)
    path, done = folder / NAME, None
    if path.exists() and not sound(path):
        aside = f"damaged-{stamp}.db"
        for tail in ("-shm", "-wal", ""):             # the file itself last: until then the next start sees the damage again
            part = folder / (NAME + tail)
            if part.exists():
                part.replace(folder / (aside + tail))
        good = next((c for c in sorted((folder / "copies").glob("fermctl-????-??-??.db"), reverse=True) if sound(c)), None)
        if good:
            new = folder / "restored.new"
            new.write_bytes(good.read_bytes())
            new.replace(path)
        done = {"put_aside": aside, "went_on_from": good.name if good else None}
    return Store(folder, safe), done
