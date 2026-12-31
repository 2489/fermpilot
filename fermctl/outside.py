"""The access from outside the home, through Tailscale: how it is, its off switch, and whether it is as docs/outside.md promises (FC-235 to 237).

The page only looks, and leaves a request to switch off; `pi/fermctl-outside` on the Pi does the rest, as root. That command
collects facts as JSON and has them judged here:  ... | python -m fermctl.outside check|firewall|show
"""

import ipaddress
import json
import sys
import time
from pathlib import Path

from .logs import Refused

MARK = Path("/etc/fermctl/outside")              # there once pi/outside.sh has run
LINK = Path("/sys/class/net/tailscale0")         # there while Tailscale runs
REQUEST = "outside-off"
PATIENCE_S = 40                                  # until a request that changed nothing counts as failed
TAG = "tag:fermenter"
TCP = 6


class Outside:
    """For the page."""

    def __init__(self, folder: Path, mark: Path = MARK, link: Path = LINK):
        self.request, self.mark, self.link = Path(folder) / REQUEST, mark, link

    def state(self, host: str = "") -> dict | None:
        """None: there is no such access on this machine. `here`: the one who asks came in that way."""
        if not self.mark.exists():
            return None
        what = "on" if self.link.exists() else "off"
        if what == "on":
            try:
                what = "going" if time.time() - self.request.stat().st_mtime < PATIENCE_S else "stuck"
            except FileNotFoundError:
                pass
        return {"state": what, "here": host.partition(":")[0].endswith(".ts.net")}

    def off(self) -> dict:
        state = self.state()
        if state is None:
            raise Refused("There is no access from outside on this controller.", 409)
        if state["state"] != "off":
            self.request.touch()                 # seen by fermctl-outside.path
        return self.state()


# ------------------------------------------------------------------------------------------------ for fermctl-check

def _matches(rule: dict) -> dict:
    """What one rule of nftables looks at, from its JSON: {"iifname": "eth0", "tcp dport": 443, ...}; its verdict as "verdict"."""
    out = {}
    for part in rule.get("expr", []):
        if "match" in part:
            left, right = part["match"]["left"], part["match"]["right"]
            key = left["meta"]["key"] if "meta" in left else " ".join(left["payload"].get(k, "") for k in ("protocol", "field")) if "payload" in left else json.dumps(left)
            out[key] = right if part["match"].get("op") == "==" else {"op": part["match"].get("op"), "right": right}
        for verdict in ("accept", "drop", "jump", "goto", "return"):
            if verdict in part:
                out["verdict"] = verdict
        if "counter" in part and isinstance(part["counter"], dict):
            out["packets"] = part["counter"].get("packets", 0)
    return out


def firewall(tables: dict | None) -> list[tuple[str, str]]:
    items = (tables or {}).get("nftables", [])
    chains = {c["chain"]["name"]: c["chain"] for c in items if "chain" in c}
    rules = [(r["rule"]["chain"], _matches(r["rule"])) for r in items if "rule" in r]
    # a rule that names no interface, or Tailscale's, may let in from there; answers to what the Pi began are none of these
    let_in = [m for chain, m in rules if chain == "input" and m.get("verdict") == "accept" and "iif" not in m
              and (m.get("iifname", "tailscale0") == "tailscale0" or isinstance(m["iifname"], dict)) and not any(k.startswith('{"ct"') for k in m)]
    drops = chains.get("input", {}).get("policy") == "drop" and chains.get("forward", {}).get("policy") == "drop"
    asks = [m for chain, m in rules if chain == "output" and m.get("verdict") == "drop" and sorted((m.get("udp dport") or {}).get("set", [])
            if isinstance(m.get("udp dport"), dict) else []) == [1900, 5351]]
    out = [("PASS" if drops and let_in and all(m.get("tcp dport") == 443 for m in let_in) else "FAIL", "the firewall lets in the page from there, and nothing else"),
           ("PASS" if asks else "FAIL", "the firewall lets nothing ask the router for an open port")]
    if asks and asks[0].get("packets"):
        out.append(("NOTE", f"something on the Pi asked the router for a port {asks[0]['packets']} times, and was stopped"))
    return out


def _one_address(text: str):
    try:
        net = ipaddress.ip_network(text)
    except ValueError:
        return None
    return net if net.num_addresses == 1 else None


def rules(netmap: dict | None) -> tuple[str, str]:
    """The access rules as Tailscale has handed them to this Pi: one device, and the page only."""
    if not netmap or "PacketFilterRules" not in netmap:
        return "NOTE", "Tailscale does not show its access rules (its debug command may have changed): look at them in its console"
    into = [r for r in netmap["PacketFilterRules"] or [] if r.get("DstPorts")]
    if not into:
        return "FAIL", "Tailscale's access rules let nobody in"
    for r in into:
        if r.get("IPProto") != [TCP] or any((p["Ports"]["First"], p["Ports"]["Last"]) != (443, 443) for p in r["DstPorts"]):
            return "FAIL", "Tailscale's access rules let in more than the page (tcp:443)"
    sources = [_one_address(s) for r in into for s in r.get("SrcIPs") or []]
    if None in sources or any(len({s for s in sources if s.version == v}) > 1 for v in (4, 6)):
        return "FAIL", "Tailscale's access rules let in more than one device"
    return "PASS", "Tailscale's access rules let in one device, and to the page only"


def check(f: dict) -> list[tuple[str, str]]:
    status, prefs, lock, unit = f.get("status") or {}, f.get("prefs"), f.get("lock") or {}, f.get("unit") or {}
    me = status.get("Self") or {}
    if not f.get("link") and unit.get("ActiveState") != "active":
        masked = unit.get("UnitFileState") == "masked"
        return [("NOTE", "switched off: nobody gets in from outside"),
                ("PASS" if masked else "FAIL", "stays off after a restart" if masked else "not running, but not switched off either: sudo fermctl-outside on, or off")]
    out = []

    def say(good, text: str) -> None:
        out.append(("PASS" if good else "FAIL", text))

    say(unit.get("UnitFileState") == "enabled" and status.get("BackendState") == "Running", f"Tailscale runs, and will at every start ({status.get('BackendState') or 'no answer'})")
    say(me.get("Tags") == [TAG], f"signed in as {TAG}")
    say(me and not me.get("KeyExpiry") and not me.get("Expired"), "the Pi's sign-in does not run out")
    if me and not me.get("Online"):
        out.append(("NOTE", "no contact with Tailscale at the moment. At home nothing depends on it"))
    name = (me.get("DNSName") or "").rstrip(".")
    say(name and name in (f.get("names") or []), f"the page answers to its outside name, {name or 'not known'}")
    trusted, signed = len(lock.get("TrustedKeys") or []), lock.get("Enabled") and lock.get("NodeKeySigned")
    say(signed and trusted >= 2, f"Tailnet Lock on, the Pi signed, {trusted} devices can sign" if lock.get("Enabled") else "Tailnet Lock on")
    if lock.get("FilteredPeers"):
        out.append(("NOTE", f"locked out by Tailnet Lock: {', '.join(p.get('Name') or '?' for p in lock['FilteredPeers'])}"))
    out.append(rules(f.get("netmap")))
    out += firewall(f.get("firewall"))
    say("TS_DISABLE_PORTMAPPER=true" in unit.get("Environment", "").split(), "Tailscale is told not to ask the router for a port")
    p = prefs or {}
    more = [text for key, text in (("RunSSH", "its SSH"), ("RunWebClient", "its web page"), ("RouteAll", "routes of others"), ("AdvertiseRoutes", "routes into the home"),
                                   ("CorpDNS", "its DNS"), ("NetfilterMode", "its own firewall rules"), ("OperatorUser", "another user in charge of it")) if p.get(key)]
    if any((f.get("serve") or {}).values()):
        more.append("a server of its own")
    say(prefs is not None and not more, "nothing else of Tailscale's is on" + (f" (found: {', '.join(more)})" if more else "" if prefs is not None else " (no answer)"))
    say(f.get("watch") == "active", "the off switch on the page is watched")
    return out


def show(f: dict) -> list[str]:
    status, lock = f.get("status") or {}, f.get("lock") or {}
    if not f.get("link"):
        return ["Outside   OFF. On again:  sudo fermctl-outside on"]
    me, name = status.get("Self") or {}, ((status.get("Self") or {}).get("DNSName") or "").rstrip(".")
    out = [f"Outside   on, {status.get('BackendState') or 'no answer'}" + ("" if me.get("Online") else ", no contact with Tailscale at the moment")]
    out.append(f"Page      https://{name}/" + ("" if name in (f.get("names") or []) else "   NOT in the Pi's certificate yet: docs/outside.md"))
    out.append(f"Lock      {'on' if lock.get('Enabled') else 'OFF'}" + (f", {len(lock['FilteredPeers'])} device(s) locked out" if lock.get("FilteredPeers") else ""))
    peers = sorted((status.get("Peer") or {}).values(), key=lambda p: p.get("DNSName") or "")
    out.append(f"Devices   {len(peers)} known to the Pi")
    out += [f"  {(p.get('DNSName') or '?').split('.')[0]}, {'here now' if p.get('Online') else 'not connected'}" for p in peers]
    return out


def main(args: list[str]) -> int:
    what, f = args[0], json.load(sys.stdin)
    if what == "show":
        print("\n".join(show(f)))
        return 0
    found = firewall(f.get("firewall")) if what == "firewall" else check(f)
    for result, text in found:
        if what == "check" or result == "FAIL":
            print(f"{result}  outside: {text}")
    return sum(result == "FAIL" for result, _ in found)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
