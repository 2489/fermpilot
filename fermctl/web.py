"""The page and its API: a process of its own beside the logger, so that a fault here cannot stop the sampling.

    python -m fermctl.web [--port 8765] [--name HOST ...]

It listens on this machine only; on the Pi nginx stands in front of it, with HTTPS and the client certificate (pi/page-nginx.conf).
Reading is GET and never changes anything. Whatever changes something is refused unless it comes from this
page itself (FC-227): the browser says where a request comes from, in Origin and Sec-Fetch-Site, and no web site can alter that.
"""

import argparse
import json
import logging
import os
import re
import sqlite3
import sys
import time
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from . import __version__
from .clock import PiClock
from .config import home
from .logbook import Logbook, long
from .logs import Logs, Refused
from .outside import Outside
from .runs import Runs
from .settings import current
from .store import NAME, Store
from .systemd import notify
from .visitors import kept

PORT = 8765
PAGE = Path(__file__).parent / "page"
FILES = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8"}
KINDS = {"zip": "application/zip", "json": "application/json"}      # of a download; else CSV
LONGEST = 64 * 1024                      # of a request's body
DAY = 86400
ALIVE_S = 10                             # how often it says so; systemd waits 60 s (pi/fermctl-page.service)
HEADERS = {
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; img-src data:; connect-src 'self';"
                               " base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "Cross-Origin-Resource-Policy": "same-origin",
    "X-Frame-Options": "DENY", "Cache-Control": "no-store"}

log = logging.getLogger("fermctl.web")


def now_state(store, clock) -> dict:
    """The strip at the top of the page: what is measured now, and whether the logger is alive."""
    book = Logbook(store, clock)
    d = book.device
    r = store.one("SELECT * FROM sample WHERE device_id = ? ORDER BY id DESC LIMIT 1", d["id"])
    good = r if r is None or r["link"] == "ok" else \
        store.one("SELECT * FROM sample WHERE device_id = ? AND link = 'ok' ORDER BY id DESC LIMIT 1", d["id"])
    age = book.age()
    alive = age is not None and age < 2 * d["every_s"] + 30
    runs, settings = Runs(store, book), current(store)
    out = {"version": __version__, "now": book.now, "device": {"id": d["id"], "name": d["name"], "simulated": d["kind"].startswith("sim"), "every_s": d["every_s"]},
           "logger": "stopped" if not alive else r["link"], "age_s": None if age is None else round(age), "keep_days": settings.keep_days, "settings": asdict(settings),
           "last": None, "day": None, "first_t": store.one("SELECT min(t) FROM sample WHERE device_id = ?", d["id"])[0]}
    if good:
        out["last"] = {k: good[k] for k in ("t", "temp_c", "set_c", "output")} | dict(zip(("set_c", "heat_diff", "cool_diff"), runs.settings(good)))
        if good["t"] is not None:
            out["last"]["output_since"] = store.output_since(d["id"], good["t"], good["output"])
    if book.now:
        low, high = store.one("SELECT min(temp_c), max(temp_c) FROM sample WHERE device_id = ? AND t BETWEEN ? AND ?",
                              d["id"], book.now - DAY, book.now)
        out["day"] = None if low is None else [low, high]
    return out | runs.shown()


def logger_report(store, clock) -> dict:
    book = Logbook(store, clock)
    checks = [{"good": good, "text": text.removeprefix("logger: ")} for good, text in book.check()]
    copies = store.copies()
    about = [["program", f"FermPilot {__version__}"],
             ["device", f"{book.device['name']}, a reading every {book.device['every_s'] / 60:g} min"],
             ["database", f"{(store.folder / NAME).stat().st_size / 1e6:.1f} MB"],
             ["nightly copies", f"{len(copies)}, the newest of {copies[-1].stem[8:]}" if copies else "none yet"],
             ["up for", long(book.mono)]]
    return {"checks": checks, "about": about}


def number(q: dict, name: str, default=None) -> int:
    text = q.get(name, [None])[0]
    if text is None and default is not None:
        return default
    if text is None or not re.fullmatch(r"\d{1,12}", text):
        raise Refused(f"{name}: a whole number")
    return int(text)


class Handler(BaseHTTPRequestHandler):
    server_version, sys_version = "fermctl", ""
    protocol_version = "HTTP/1.1"
    timeout = 60                         # s, for a connection on which nothing comes

    # what may ask ----------------------------------------------------------------------------

    def _host(self) -> str:
        """A page of another site whose name was turned to this address still sends that name (DNS rebinding)."""
        host = self.headers.get("Host", "")
        if len(self.headers.get_all("Host", [])) != 1 or host.lower() not in self.server.names:
            raise Refused("This page is not known by that name.", 421)
        return host.lower()

    def _from_here(self) -> None:
        host, site = self._host(), self.headers.get("Sec-Fetch-Site")
        if site is not None and site != "same-origin":
            raise Refused("Refused: the request comes from another web site.", 403)
        origins = self.headers.get_all("Origin", [])
        if len(origins) != 1 or urlsplit(origins[0]).netloc.lower() != host or urlsplit(origins[0]).scheme not in ("http", "https"):
            raise Refused("Refused: the request does not come from this page.", 403)
        if self.headers.get_content_type() != "application/json":     # another site cannot send this without asking first
            raise Refused("Refused: not a request of this page.", 415)

    def _body(self) -> dict:
        size = self.headers.get("Content-Length", "")
        if self.headers.get("Transfer-Encoding") or not size.isdigit():
            raise Refused("How long is it?", 411)
        if int(size) > LONGEST:
            raise Refused("Too long.", 413)
        raw = self.rfile.read(int(size))
        self.unread = False
        try:
            body = json.loads(raw)
        except (ValueError, RecursionError):
            raise Refused("Not JSON.") from None
        if not isinstance(body, dict):
            raise Refused("Not what was expected.")
        return body

    # answers ---------------------------------------------------------------------------------

    def do_GET(self):
        self._answer(False)

    def do_POST(self):
        self._answer(True)

    def _answer(self, change: bool) -> None:
        self.unread = change             # a body that nobody reads must not be taken for the next request
        store = None
        try:
            url = urlsplit(self.path)
            if change:
                self._from_here()
            else:
                self._host()
            if not url.path.startswith("/api/"):
                if change:
                    raise Refused("Not here.", 405)
                return self._file(url.path)
            if self.headers.get("Sec-Fetch-Site") in ("cross-site", "same-site"):
                raise Refused("Refused: the request comes from another web site.", 403)
            if change and url.path == "/api/outside/off":     # needs no database, so that nothing can stand in its way
                self._body()
                log.info("the access from outside is to be switched off, asked for as %s", self._host())
                return self._json(200, self.server.outside.off())
            if not (self.server.folder / NAME).exists():
                raise Refused("The logger has not run yet: there is no database.", 503)
            store = Store(self.server.folder)
            result = self._change(store, url.path, self._body()) if change else self._read(store, url.path, parse_qs(url.query))
            if isinstance(result, tuple):
                name, data, covers = result
                self._send(200, data, KINDS.get(name.rpartition(".")[2], "text/csv; charset=utf-8"),
                           {"Content-Disposition": f'attachment; filename="{name}"', "X-Covers": json.dumps(covers)})
            else:
                self._json(200, result)
        except Refused as err:
            self._json(err.status, {"error": str(err), **err.more})
        except (ConnectionError, TimeoutError):
            self.close_connection = True
        except sqlite3.Error as err:
            log.exception("database")
            self._json(503, {"error": f"The database did not answer: {err}. Nothing was changed."})
        except Exception as err:         # the page shows it; the next request finds the program as it was
            log.exception("%s %s", self.command, self.path)
            self._json(500, {"error": f"A fault in the program: {type(err).__name__}: {err}"})
        finally:
            if store:
                store.close()

    def _read(self, store, path: str, q: dict):
        clock = self.server.clock
        logs = Logs(store, Logbook(store, clock).now, self.server.cache)
        match path.split("/")[2:]:
            case ["now"]:
                return now_state(store, clock) | {"outside": self.server.outside.state(self._host())}
            case ["logger"]:
                return logger_report(store, clock)
            case ["logs"]:
                return {"logs": logs.every()}
            case ["programmes"]:
                return Runs(store, Logbook(store, clock)).every()
            case ["settings"]:
                return Runs(store, Logbook(store, clock)).card()
            case ["graph"]:
                return logs.graph(*(number(q, k) for k in ("device", "from", "to", "view_from", "view_to")), number(q, "width", 1000))
            case ["logs", n, "delete"] if n.isdigit():
                return logs.before_delete(int(n))
            case ["logs", n, "brewcalc.csv"] if n.isdigit():
                return logs.brewcalc_csv(int(n), number(q, "every", 0))
            case ["logs", n, "full.csv"] if n.isdigit():
                return logs.full_csv(int(n), number(q, "every", 0))
            case ["logs", n, "site.json"] if n.isdigit():
                return kept(store, clock, int(n))
            case ["everything.zip"]:
                return logs.everything()
        raise Refused("There is nothing here.", 404)

    def _change(self, store, path: str, body: dict):
        book = Logbook(store, self.server.clock)
        logs, runs = Logs(store, book.now, self.server.cache), Runs(store, book)
        match path.split("/")[2:]:
            case ["logs"]:
                return logs.create(body)
            case ["logs", n] if n.isdigit():
                return logs.change(int(n), body)
            case ["logs", n, "delete"] if n.isdigit():
                return logs.delete(int(n), body)
            case ["logs", n, "marks"] if n.isdigit():
                return logs.add_mark(int(n), body)
            case ["marks", n] if n.isdigit():
                return logs.change_mark(int(n), body)
            case ["marks", n, "delete"] if n.isdigit():
                return logs.delete_mark(int(n))
            case ["downloaded"]:
                return logs.note_download(body.get("items"))
            case ["design"]:
                return runs.read(body)
            case ["programmes"]:
                return runs.save(body)
            case ["programmes", n] if n.isdigit():
                return runs.save(body, int(n))
            case ["programmes", n, "delete"] if n.isdigit():
                return runs.delete(int(n))
            case ["runs"]:
                return runs.start(body)
            case ["runs", n, "pause"] if n.isdigit():
                return runs.pause(int(n))
            case ["runs", n, "resume"] if n.isdigit():
                return runs.resume(int(n), body)
            case ["runs", n, "change"] if n.isdigit():
                return runs.change(int(n), body)
            case ["runs", n, "skip"] if n.isdigit():
                return runs.skip(int(n), body)
            case ["runs", n, "stop"] if n.isdigit():
                return runs.stop(int(n))
            case ["release"]:
                return runs.release()
            case ["settings"]:
                return runs.set(body)
        raise Refused("There is nothing here.", 404)

    def _file(self, path: str) -> None:
        name = "index.html" if path == "/" else path[1:]
        if name not in self.server.files:         # names from the folder itself: no path of the asker's is ever opened
            raise Refused("There is nothing here.", 404)
        self._send(200, (PAGE / name).read_bytes(), FILES[Path(name).suffix], {"Cache-Control": "no-cache"})

    def _json(self, status: int, what: dict) -> None:
        self._send(status, json.dumps(what, ensure_ascii=False, separators=(",", ":")).encode(), "application/json")

    def _send(self, status: int, data: bytes, kind: str, more: dict | None = None) -> None:
        try:
            self.send_response(status)
            for k, v in (HEADERS | {"Content-Type": kind, "Content-Length": str(len(data))} | (more or {})).items():
                self.send_header(k, v)
            if self.unread:
                self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(data)
        except (ConnectionError, TimeoutError):
            self.close_connection = True

    def log_message(self, form, *args):
        log.debug(form, *args)


class Page(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = os.name != "nt"        # on Windows this would let two programs share the port

    def __init__(self, folder: Path, clock, port: int = PORT, names=(), outside=None):
        super().__init__(("127.0.0.1", port), Handler)
        self.folder, self.clock, self.cache = Path(folder), clock, {}
        self.outside = outside or Outside(self.folder)
        port = self.server_address[1]
        self.names = {f"127.0.0.1:{port}", f"localhost:{port}", *(n.lower() for n in names)}
        self.files = {f.name for f in PAGE.iterdir() if f.suffix in FILES}
        self._said = float("-inf")

    def service_actions(self):
        """Called by the loop that takes the requests, twice a second: as long as that turns, the page is alive."""
        if time.monotonic() - self._said >= ALIVE_S:
            self._said = time.monotonic()
            notify("WATCHDOG=1")

    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError)):
            log.exception("a request")


def main() -> int:
    ask = argparse.ArgumentParser(description="The page of the fermentation controller")
    ask.add_argument("--port", type=int, default=PORT)
    ask.add_argument("--name", action="append", default=[], help="a name it is asked for by, as the browser sends it")
    a = ask.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stderr)
    with Page(home(), PiClock(), a.port, a.name) as page:
        log.info("page on http://127.0.0.1:%s", page.server_address[1])
        notify("READY=1")
        try:
            page.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
