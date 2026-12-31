"""Which TCP ports of the Pi answer, seen from this computer (FC-225, 228). Only for your own machines.

    python tools/portscan.py fermenter.local
    python tools/portscan.py --home before ADDRESS      the home's address on the internet, from outside, for example a phone's hotspot
    python tools/portscan.py --home after               the same again: is anything open that was not?

The scan of the home is kept in ~/.fermctl/portscan.json, never in this folder.
"""

import argparse
import asyncio
import http.client
import ipaddress
import json
import socket
import sys
import time
import urllib.request
import zlib
from pathlib import Path

KEPT = Path.home() / ".fermctl" / "portscan.json"
WHO = "https://1.1.1.1/cdn-cgi/trace"            # answers with the address that one comes from


async def probe(ip: str, port: int, wait: float, gate: asyncio.Semaphore) -> str:
    async with gate:
        try:
            _, writer = await asyncio.wait_for(asyncio.open_connection(ip, port), wait)
        except ConnectionRefusedError:
            return "closed"
        except (asyncio.TimeoutError, OSError):
            return "no answer"
        writer.close()
        return "open"


async def scan(ip: str, ports: range, wait: float, many: int) -> dict[str, list[int]]:
    gate, found = asyncio.Semaphore(many), {"open": [], "closed": [], "no answer": []}
    for start in range(ports.start, ports.stop, 4096):
        part = range(start, min(start + 4096, ports.stop))
        for port, state in zip(part, await asyncio.gather(*(probe(ip, n, wait, gate) for n in part))):
            found[state].append(port)
        print(f"\r  {part.stop - 1} of {ports.stop - 1}", end="", file=sys.stderr, flush=True)
    print(file=sys.stderr)
    return found


def greeting(ip: str, port: int) -> str:
    """What a web server there says to one who only asks for its front page."""
    c = http.client.HTTPConnection(ip, port, timeout=10)
    try:
        c.request("GET", "/")
        return c.getresponse().read(4096).decode(errors="replace")
    except (OSError, http.client.HTTPException):
        return ""
    finally:
        c.close()


def tailscales_own(ip: str, port: int, ask=greeting) -> bool:
    """Whether this is the port by which Tailscale's own programs talk to each other (its PeerAPI). Each device has one, inside the private
    network only; neither its access rules nor the Pi's firewall see it. Its number follows from the address, and it says what it is."""
    address = ipaddress.ip_address(ip)
    if address not in ipaddress.ip_network("100.64.0.0/10"):
        return False
    _, a, b, c = address.packed
    numbers = {0x8000 | zlib.crc32(bytes([(a + n) % 256, b, c])) & 0xFFFF for n in range(5)}      # the next one if a number is taken
    return port in numbers and "This is my Tailscale device" in ask(ip, port)


def my_address() -> str | None:
    """This computer's own address on the internet, or None without internet."""
    try:
        with urllib.request.urlopen(WHO, timeout=10) as r:
            return dict(line.split("=", 1) for line in r.read().decode().splitlines() if "=" in line).get("ip")
    except OSError:
        return None


def home(when: str, address: str | None, last: int, wait: float, kept: Path = KEPT, me=my_address) -> int:
    """From outside, the home's own address: all may be closed there, so what counts is the difference."""
    before = json.loads(kept.read_text(encoding="utf-8")) if kept.exists() else None
    if when == "after" and before is None:
        print("STOPPED: there is no scan from before to compare with.")
        return 2
    address = address or (before and before["address"])
    try:
        good = address and ipaddress.IPv4Address(address).is_global
    except ValueError:
        good = False
    if not good:
        print("STOPPED: give the home's address on the internet, four numbers with dots. 192.168..., 10... and 100.64... to 100.127... are not that.")
        return 2
    mine = me()
    if mine is None:
        print("STOPPED: this computer has no internet at the moment.")
        return 2
    if mine == address:
        print("STOPPED: this computer is at home, at that very address. Join the phone's hotspot first, without a cable.")
        return 2
    print(f"Scanning {address} from outside, ports 1 to {last}. Several minutes ...")
    found = asyncio.run(scan(address, range(1, last + 1), wait, 200))
    if me() != mine:
        print("STOPPED: the connection was lost or changed on the way, so this scan says nothing. Again, please.")
        return 2
    print(f"open: {found['open'] or 'none'}; closed: {len(found['closed'])}; no answer: {len(found['no answer'])}")
    if when == "before":
        kept.parent.mkdir(parents=True, exist_ok=True)
        kept.write_text(json.dumps({"address": address, "at": time.strftime("%Y-%m-%d %H:%M"), "last": last, "open": found["open"]}) + "\n", encoding="utf-8")
        print("Kept, to compare with.")
        return 0
    if address != before["address"]:
        print(f"The address was {before['address']} then: it may be another line, or the provider gave a new one.")
    if last > before["last"]:
        print(f"STOPPED: the scan from before went up to port {before['last']} only.")
        return 2
    new = sorted(set(found["open"]) - set(before["open"]))
    print(f"FAIL: open now, and not on {before['at']}: {new}" if new else f"PASS: nothing open that was not open on {before['at']}")
    return 1 if new else 0


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("host", nargs="?", help="the Pi's name; with --home the home's address on the internet")
    p.add_argument("--home", choices=("before", "after"), help="scan the home from outside, and keep it or compare with what was kept")
    p.add_argument("--last", type=int, default=65535, help="last port (default 65535)")
    p.add_argument("--wait", type=float, default=1.0, help="seconds to wait for each (default 1)")
    p.add_argument("--allow", default="22,443", help="ports that may be open (default 22,443)")
    args = p.parse_args()
    if args.home:
        return home(args.home, args.host, args.last, max(args.wait, 2.0))
    if not args.host:
        p.error("which host?")
    try:
        ip = socket.getaddrinfo(args.host, None, socket.AF_INET, socket.SOCK_STREAM)[0][4][0]
    except socket.gaierror:
        print(f"{args.host}: no such name on this network")
        return 2
    print(f"Scanning {args.host} ({ip}), ports 1 to {args.last} ...")
    found = asyncio.run(scan(ip, range(1, args.last + 1), args.wait, 400))
    allowed = {int(n) for n in args.allow.split(",")}
    own = {n for n in set(found["open"]) - allowed if tailscales_own(ip, n)}
    extra = sorted(set(found["open"]) - allowed - own)
    print(f"open: {found['open'] or 'none'}; closed: {len(found['closed'])}; no answer: {len(found['no answer'])}")
    for n in own:
        print(f"{n} is Tailscale's own, for its programs among themselves: not the page, not SSH, and only inside your private network")
    if not found["open"]:
        print("FAIL: nothing answers. Is the Pi on, and is this the right name?")
        return 1
    print(f"FAIL: not expected: {extra}" if extra else f"PASS: nothing open outside {sorted(allowed)}")
    return 1 if extra else 0


if __name__ == "__main__":
    sys.exit(main())
