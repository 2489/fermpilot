"""Sends the copy for visitors to the web site (FC54, FC69). Started when there is one that has not gone out (pi/fermctl-visitors-send.service).

It has the network and the secret, and nothing else: it cannot open the database, so it cannot send what is not in the copy. It takes no
orders from what the other side answers. Only this module and Python's own library, so that nothing of the logger is loaded here.
"""

import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

COPY = Path(os.environ.get("FERMCTL_OUT") or "/run/fermctl-visitors") / "copy.json"
SENT = Path(os.environ.get("FERMCTL_SENT") or "/var/lib/fermctl-visitors/sent")
LARGEST = 256 * 1024                     # the Worker takes no more either (cloudflare/worker.js)
TIMEOUT_S = 30


class NoTurning(urllib.request.HTTPRedirectHandler):
    """The secret goes to the address that was given, and is not carried on to another."""

    def redirect_request(self, *_):
        return None


def told(folder: Path) -> tuple[str, str]:
    """Address and secret: two lines that `fermctl-visitors key` has written and systemd hands over."""
    lines = (folder / "visitors.key").read_text(encoding="ascii").split()
    if len(lines) != 2 or not re.fullmatch(r"https://[a-z0-9.-]+/[a-z0-9/._-]*", lines[0]) or not re.fullmatch(r"[0-9a-f]{64}", lines[1]):
        raise ValueError("address and key are not as they should be: sudo fermctl-visitors key ADDRESS")
    return lines[0], lines[1]


def send(address: str, secret: str, data: bytes, opener=None) -> None:
    opener = opener or urllib.request.build_opener(NoTurning)
    # Named, because Cloudflare turns away what calls itself Python-urllib
    ask = urllib.request.Request(address, data, {"Authorization": f"Bearer {secret}", "Content-Type": "application/json", "User-Agent": "fermctl-visitors/1"}, method="PUT")
    with opener.open(ask, timeout=TIMEOUT_S) as answer:
        if answer.status != 204:         # a page of somebody else's says 200
            raise ValueError(f"answered {answer.status}, not 204: is that address the Worker's?")


WHY = {401: "the key is not the one the Worker has", 404: "nothing is there: is the route set?", 405: "the web site itself answered, not the Worker: is the route set?",
       403: "turned away before the Worker", 503: "the Worker has no key or no store yet", 429: "too many requests",
       **dict.fromkeys((301, 302, 307, 308), "that address leads on to another, and the key does not follow: with www, or without?")}


def main() -> int:
    try:
        made = COPY.stat().st_mtime_ns   # before reading: if a newer copy comes meanwhile, that one still counts as not sent
        data = COPY.read_bytes()
        json.loads(data)
        if len(data) > LARGEST:
            raise ValueError(f"the copy is too large: {len(data)} bytes")
        send(*told(Path(os.environ["CREDENTIALS_DIRECTORY"])), data)
        SENT.touch()
        os.utime(SENT, ns=(made, made))
    except urllib.error.HTTPError as err:
        print(f"Not sent: {err.code}, {WHY.get(err.code, err.reason)}")
    except (OSError, ValueError, KeyError) as err:         # URLError is an OSError; the secret is in none of these texts
        print(f"Not sent: {getattr(err, 'reason', None) or err}")
    else:
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
