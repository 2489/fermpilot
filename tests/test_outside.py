"""The access from outside: the firewall, the off switch, the command on the Pi, and what fermctl-check says of it (FC-225, 228, 235 to 237).

Tailscale itself is not here: a stand-in answers in its words, taken from the source of 1.106.8."""

import copy
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import mock

from fermctl import outside
from fermctl.outside import Outside
from tests.test_page import Web

ROOT = Path(__file__).parent.parent
NAME = "fermenter.tail1234.ts.net"
SPEC = importlib.util.spec_from_file_location("portscan", ROOT / "tools" / "portscan.py")
portscan = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(portscan)


def match(key, right, **left):
    return {"match": {"op": "==", "left": left or {"meta": {"key": key}}, "right": right}}


def port(protocol, right):
    return match("", right, payload={"protocol": protocol, "field": "dport"})


def rule(chain, *expr):
    return {"rule": {"family": "inet", "table": "fermctl", "chain": chain, "expr": list(expr)}}


def tables(*more, output=True):
    """As nft -j shows pi/firewall.nft, in short."""
    out = [{"chain": {"name": "input", "policy": "drop"}}, {"chain": {"name": "forward", "policy": "drop"}}, {"chain": {"name": "output", "policy": "accept"}},
           rule("input", match("iif", "lo"), {"accept": None}),
           rule("input", {"match": {"op": "in", "left": {"ct": {"key": "state"}}, "right": ["established", "related"]}}, {"accept": None}),
           rule("input", match("iifname", "eth0"), port("tcp", {"set": [22, 443]}), {"accept": None}),
           rule("input", match("iifname", "tailscale0"), port("tcp", 443), {"accept": None}), *more]
    if output:
        out.append(rule("output", port("udp", {"set": [1900, 5351]}), {"counter": {"packets": 0, "bytes": 0}}, {"drop": None}))
    return {"nftables": out}


GOOD = {
    "status": {"BackendState": "Running", "Self": {"DNSName": f"{NAME}.", "Tags": ["tag:fermenter"], "Online": True},
               "Peer": {"nodekey:1": {"DNSName": "laptop.tail1234.ts.net.", "Online": True}}},
    "prefs": {"RunSSH": False, "RunWebClient": False, "RouteAll": False, "AdvertiseRoutes": None, "CorpDNS": False, "NetfilterMode": 0, "WantRunning": True},
    "lock": {"SchemaVersion": "1", "Enabled": True, "NodeKeySigned": True, "TrustedKeys": [{}, {}], "FilteredPeers": []},
    "netmap": {"PacketFilterRules": [{"SrcIPs": ["100.64.1.2"], "IPProto": [6], "DstPorts": [
        {"IP": ip, "Ports": {"First": 443, "Last": 443}} for ip in ("100.64.1.1", "fd7a:115c:a1e0::1")]}]},
    "serve": {}, "firewall": tables(), "names": ["fermenter.local", NAME], "watch": "active", "link": True,
    "unit": {"ActiveState": "active", "UnitFileState": "enabled", "Environment": "TS_DISABLE_PORTMAPPER=true TS_NO_LOGS_NO_SUPPORT=true"}}


class Check(unittest.TestCase):
    def failed(self, change=lambda f: None):
        facts = copy.deepcopy(GOOD)
        change(facts)
        return [text for result, text in outside.check(facts) if result == "FAIL"]

    def test_all_as_it_should_be(self):
        self.assertEqual({r for r, _ in outside.check(GOOD)}, {"PASS"})

    def test_each_fault_is_seen_and_no_other(self):
        def ports(first, last):
            return lambda f: f["netmap"]["PacketFilterRules"][0]["DstPorts"][0].update(Ports={"First": first, "Last": last})

        def source(*ips):
            return lambda f: f["netmap"]["PacketFilterRules"][0].update(SrcIPs=list(ips))
        for word, change in (
                ("every start", lambda f: f["status"].update(BackendState="NeedsLogin")), ("every start", lambda f: f["unit"].update(UnitFileState="disabled")),
                ("signed in as", lambda f: f["status"]["Self"].update(Tags=None)), ("run out", lambda f: f["status"]["Self"].update(KeyExpiry="2027-06-27T09:00:00Z")),
                ("outside name", lambda f: f.update(names=["fermenter.local"])), ("Tailnet Lock", lambda f: f.update(lock={"Enabled": False})),
                ("Tailnet Lock", lambda f: f["lock"].update(NodeKeySigned=False)), ("Tailnet Lock", lambda f: f["lock"].update(TrustedKeys=[{}])),
                ("more than the page", ports(0, 65535)), ("more than the page", ports(22, 22)), ("more than the page", lambda f: f["netmap"]["PacketFilterRules"][0].update(IPProto=None)),
                ("more than one device", source("*")), ("more than one device", source("100.64.0.0/10")), ("more than one device", source("100.64.1.2", "100.64.1.3")),
                ("nobody in", lambda f: f["netmap"].update(PacketFilterRules=[])),
                ("nothing else", lambda f: f.update(firewall=tables(rule("input", match("iifname", "tailscale0"), port("tcp", 22), {"accept": None})))),
                ("nothing else", lambda f: f.update(firewall=tables(rule("input", port("tcp", {"set": [22, 443]}), {"accept": None})))),
                ("open port", lambda f: f.update(firewall=tables(output=False))), ("not to ask", lambda f: f["unit"].update(Environment="")),
                ("its SSH", lambda f: f["prefs"].update(RunSSH=True)), ("its own firewall", lambda f: f["prefs"].update(NetfilterMode=2)),
                ("routes into", lambda f: f["prefs"].update(AdvertiseRoutes=["192.168.0.0/24"])), ("a server", lambda f: f.update(serve={"TCP": {"443": {"HTTPS": True}}})),
                ("no answer", lambda f: f.update(prefs=None)), ("off switch", lambda f: f.update(watch="inactive"))):
            with self.subTest(word):
                failed = self.failed(change)
                self.assertEqual(len(failed), 1, failed)
                self.assertIn(word, failed[0])

    def test_no_firewall_and_no_answers_are_no_pass(self):
        self.assertEqual(len(self.failed(lambda f: f.update(firewall=None))), 2)
        self.assertGreater(len(self.failed(lambda f: f.update({k: None for k in ("status", "prefs", "lock", "netmap", "serve", "firewall", "unit")}))), 6)

    def test_an_address_of_each_kind_is_one_device(self):
        self.assertEqual(self.failed(lambda f: f["netmap"]["PacketFilterRules"][0].update(SrcIPs=["100.64.1.2/32", "fd7a:115c:a1e0::2"])), [])

    def test_without_internet_it_is_a_note(self):
        facts = copy.deepcopy(GOOD)
        facts["status"]["Self"]["Online"] = False
        self.assertEqual([r for r, t in outside.check(facts) if "no contact" in t], ["NOTE"])
        self.assertNotIn("FAIL", {r for r, _ in outside.check(facts)})

    def test_switched_off(self):
        off = GOOD | {"link": False, "status": None, "unit": {"ActiveState": "inactive", "UnitFileState": "masked"}}
        self.assertEqual([r for r, _ in outside.check(off)], ["NOTE", "PASS"])
        off["unit"]["UnitFileState"] = "enabled"
        self.assertEqual([r for r, _ in outside.check(off)], ["NOTE", "FAIL"])


class Switch(Web):
    def setUp(self):
        super().setUp()
        self.mark, self.link = self.pi.folder / "mark", self.pi.folder / "tailscale0"
        self.page.outside = Outside(self.pi.folder, self.mark, self.link)
        self.request = self.pi.folder / outside.REQUEST

    def test_where_there_is_none(self):
        self.pi.run(300)
        self.assertIsNone(self.get("now")["outside"])
        self.post("outside/off", status=409)
        self.assertFalse(self.request.exists())

    def test_off(self):
        self.pi.run(300)
        self.mark.touch()
        self.link.touch()
        self.page.names.add(NAME)
        self.assertEqual(self.get("now")["outside"], {"state": "on", "here": False})
        there = json.loads(self.ask("GET", "/api/now", Host=NAME)[2])["outside"]
        self.assertEqual(there, {"state": "on", "here": True})
        self.assertEqual(self.post("outside/off")["state"], "going")
        self.assertTrue(self.request.exists())
        with mock.patch.object(outside.time, "time", return_value=time.time() + outside.PATIENCE_S + 1):
            self.assertEqual(self.get("now")["outside"]["state"], "stuck")
        self.link.unlink()                       # what the command on the Pi brings about
        self.request.unlink()
        self.assertEqual(self.get("now")["outside"]["state"], "off")
        self.assertEqual(self.post("outside/off")["state"], "off")
        self.assertFalse(self.request.exists())

    def test_it_needs_no_database(self):
        self.mark.touch()
        self.link.touch()
        self.assertEqual(self.get_status("/api/now"), 503)
        self.assertEqual(self.post("outside/off")["state"], "going")

    def get_status(self, path):
        return self.ask("GET", path)[0]

    def test_only_this_page_may_ask_and_it_cannot_switch_on(self):
        self.mark.touch()
        self.link.touch()
        for headers in ({"Origin": "https://evil.example"}, {"Sec_Fetch_Site": "cross-site"}, {"Origin": None}, {"Content_Type": "text/plain"}):
            with self.subTest(headers):
                self.assertIn(self.ask("POST", "/api/outside/off", {}, **headers)[0], (403, 415))
        self.assertNotEqual(self.get_status("/api/outside/off"), 200)
        self.assertFalse(self.request.exists())
        self.pi.run(300)
        self.post("outside/on", status=404)


STAND_IN = r"""#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
top = Path(__file__).parent.parent
who, args = Path(sys.argv[0]).name, sys.argv[1:]
with open(top / "said", "a") as f:
    f.write(" ".join([who, *args]) + "\n")
world = json.loads((top / "world.json").read_text())
def keep():
    new = top / f"new-{os.getpid()}"             # in one go: others read it meanwhile
    new.write_text(json.dumps(world))
    new.replace(top / "world.json")
    link = top / "tailscale0"
    link.touch() if world["active"] else link.unlink(missing_ok=True)
if who == "id":
    print(0)
elif who == "sleep":
    pass
elif who == "timeout":
    os.execvp(args[1], args[1:])
elif who == "runuser":
    os.execvp(sys.executable, [sys.executable, *args[args.index("-m"):]])
elif who == "nft":
    print(json.dumps(world["facts"]["firewall"]))
elif who == "systemctl":
    if world.get("stubborn") and args[0] in ("stop", "disable", "mask"):
        sys.exit(1)
    if args[0] == "unmask": world["file"] = "disabled" if world["file"] == "masked" else world["file"]
    if args[0] == "enable": world["file"], world["active"] = "enabled", True
    if args[0] == "stop": world["active"] = False
    if args[0] == "disable": world["file"] = "disabled"
    if args[0] == "mask": world["file"] = "masked"
    keep()
    if args[0] == "is-active":
        print("active" if world["active"] else "inactive")
        sys.exit(not world["active"])
    if args[0] == "show":
        print(f"ActiveState={'active' if world['active'] else 'inactive'}\nUnitFileState={world['file']}\nEnvironment={world['facts']['unit']['Environment']}")
elif who == "tailscale":
    if not world["active"]:
        sys.exit("failed to connect to local tailscaled")
    if args[0] == "up":
        if world.get("no_internet"): sys.exit("timeout waiting for Tailscale service to enter a Running state")
        world["state"] = "Running"
    if args[0] == "down": world["state"] = "Stopped"
    keep()
    facts = world["facts"]
    facts["status"]["BackendState"] = world["state"]
    show = {"status": facts["status"], "debug": facts["prefs"] if args[-1] == "prefs" else facts["netmap"], "lock": facts["lock"], "serve": facts["serve"]}
    if args[0] in show: print(json.dumps(show[args[0]]))
"""


@unittest.skipUnless(shutil.which("bash") and shutil.which("openssl") and os.name == "posix", "bash or openssl is not on this computer")
class Command(unittest.TestCase):
    """pi/fermctl-outside as it is, with stand-ins for what only the Pi has."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.top = Path(folder.name)
        (self.top / "bin").mkdir()
        for name in ("id", "sleep", "timeout", "runuser", "nft", "systemctl", "tailscale"):
            path = self.top / "bin" / name
            path.write_text(STAND_IN)
            path.chmod(0o755)
        self.certificate("fermenter.local", NAME)
        script = (ROOT / "pi" / "fermctl-outside").read_text(encoding="utf-8")
        for old, new in (("/etc/fermctl/outside", "mark"), ("/var/lib/fermctl/outside-off", "asked"), ("/etc/fermctl/tls/server.crt", "server.crt"),
                         ("/sys/class/net/tailscale0", "tailscale0"), ("$APP/app", None)):
            self.assertIn(old, script)
            script = script.replace(old, str(self.top / new) if new else str(ROOT))
        (self.top / "command").write_text(script)
        (self.top / "mark").touch()
        self.world(active=False, file="masked", state="Stopped")

    def certificate(self, *names):
        subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes", "-subj", "/CN=x", "-keyout", self.top / "key",
                        "-out", self.top / "server.crt", "-addext", "subjectAltName=" + ",".join(f"DNS:{n}" for n in names)], check=True, capture_output=True)

    def world(self, **more):
        path = self.top / "world.json"
        world = json.loads(path.read_text()) if path.exists() else {"facts": GOOD}
        path.write_text(json.dumps(world | more))
        if (world | more)["active"]:
            (self.top / "tailscale0").touch()

    def run_it(self, *args, good=True):
        (self.top / "said").write_text("")
        r = subprocess.run(["bash", self.top / "command", *args], capture_output=True, text=True, timeout=60,
                           env=os.environ | {"PATH": f"{self.top / 'bin'}:{os.environ['PATH']}", "PYTHONDONTWRITEBYTECODE": "1"})
        self.assertEqual(r.returncode == 0, good, r.stdout + r.stderr)
        return r.stdout

    @property
    def said(self):
        return (self.top / "said").read_text().splitlines()

    def now(self):
        return json.loads((self.top / "world.json").read_text())

    def test_on_then_off(self):
        self.assertIn(f"The page: https://{NAME}/", self.run_it("on"))
        up = next(line for line in self.said if line.startswith("tailscale up"))
        for flag in ("--reset", "--netfilter-mode=off", "--accept-dns=false", "--ssh=false", "--advertise-tags=tag:fermenter", "--timeout=60s"):
            self.assertIn(flag, up.split())
        self.assertEqual((self.now()["active"], self.now()["file"]), (True, "enabled"))
        said = self.run_it("check")
        self.assertIn("PASS  outside: Tailnet Lock on", said)
        self.assertNotIn("FAIL", said)
        self.assertIn("Lock      on", self.run_it())
        self.assertIn("OFF", self.run_it("off"))
        self.assertEqual((self.now()["active"], self.now()["file"], self.now()["state"]), (False, "masked", "Stopped"))
        self.assertIn("NOTE  outside: switched off", self.run_it("check"))
        self.assertIn("OFF", self.run_it())

    def test_the_first_time_it_waits_for_the_sign_in_and_tells_the_name(self):
        self.certificate("fermenter.local")
        self.world(state="NeedsLogin")
        said = self.run_it("on")
        self.assertIn("Sign the Pi in", said)
        self.assertIn(f"certs.py server --name fermenter.local --name {NAME}", said)
        self.assertNotIn("--timeout", "".join(self.said))

    def test_never_on_without_the_firewall(self):
        for firewall in (None, tables(output=False), tables(rule("input", match("iifname", "tailscale0"), {"accept": None}))):
            with self.subTest(firewall):
                self.world(facts=GOOD | {"firewall": firewall})
                self.assertIn("STOPPED: the firewall", self.run_it("on", good=False))
                self.assertFalse(self.now()["active"])

    def test_asked_for_on_the_page(self):
        self.run_it("on")
        (self.top / "asked").touch()
        self.run_it("off-by-page")
        self.assertFalse(self.now()["active"])
        self.assertFalse((self.top / "asked").exists())

    def test_if_it_does_not_go_off_the_request_stays_and_it_says_so(self):
        self.run_it("on")
        (self.top / "asked").touch()
        self.world(stubborn=True)
        self.assertIn("still runs", self.run_it("off-by-page", good=False))
        self.assertTrue((self.top / "asked").exists())
        self.world(stubborn=False)
        self.run_it("off-by-page")
        self.assertFalse((self.top / "asked").exists())

    def test_on_forgets_an_old_request(self):
        (self.top / "asked").touch()
        self.run_it("on")
        self.assertFalse((self.top / "asked").exists())

    def test_on_without_internet_says_so(self):
        self.world(no_internet=True)
        self.assertIn("Is the internet there?", self.run_it("on", good=False))

    def test_a_fault_counts(self):
        self.run_it("on")
        self.world(facts=GOOD | {"lock": {"Enabled": False}, "names": []})
        self.assertIn("FAIL  outside: Tailnet Lock on", self.run_it("check", good=False))


def may_make_networks() -> bool:
    if not (hasattr(os, "geteuid") and os.geteuid() == 0 and shutil.which("ip") and shutil.which("nft")):
        return False
    try:
        made = subprocess.run(["ip", "netns", "add", "fermtry"], capture_output=True).returncode == 0
    finally:
        subprocess.run(["ip", "netns", "del", "fermtry"], capture_output=True)
    return made


@unittest.skipUnless(may_make_networks(), "needs root, ip and nft")
class Firewall(unittest.TestCase):
    """pi/firewall.nft in force on a Pi with three cables: the home, Tailscale's network, the ITC's Wi-Fi."""

    ENDS = {"home": ("eth0", "192.168.0.2/24", "192.168.0.9/24"), "out": ("tailscale0", "100.64.1.1/10", "100.64.1.2/10"), "itc": ("wlan0", "10.42.7.1/24", "10.42.7.9/24")}

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        for ns in ("fpi", *cls.ENDS):
            cls.ip("netns", "add", ns)
            cls.addClassCleanup(subprocess.run, ["ip", "netns", "del", ns])
            cls.ip("-n", ns, "link", "set", "lo", "up")
        for ns, (link, mine, theirs) in cls.ENDS.items():
            cls.ip("link", "add", link, "netns", "fpi", "type", "veth", "peer", "name", "up0", "netns", ns)
            for where, dev, address in (("fpi", link, mine), (ns, "up0", theirs)):
                cls.ip("-n", where, "address", "add", address, "dev", dev)
                cls.ip("-n", where, "link", "set", dev, "up")
            cls.ip("-n", ns, "route", "add", "default", "via", mine.split("/")[0])
        cls.ip("-n", "home", "address", "add", "203.0.113.5/32", "dev", "up0")
        cls.ip("-n", "home", "address", "add", "100.64.1.2/32", "dev", "up0")
        cls.ip("-n", "fpi", "route", "add", "203.0.113.5", "dev", "eth0")
        cls.ip("netns", "exec", "fpi", "sh", "-c", "echo 1 > /proc/sys/net/ipv4/ip_forward")
        internet = Path(folder.name) / "itc-internet.nft"
        internet.write_text('add element inet fermctl internet_for { "wlan0" }\n')
        rules = Path(folder.name) / "firewall.nft"
        rules.write_text((ROOT / "pi" / "firewall.nft").read_text(encoding="utf-8").replace("/etc/fermctl/itc-internet.nft", str(internet)))
        cls.ip("netns", "exec", "fpi", "nft", "-f", str(rules))
        for ns, ports in (("fpi", (22, 80, 443, 8765, 41112)), ("home", (22, 80))):
            code = "import selectors, socket\ns = selectors.DefaultSelector()\n" \
                   f"for p in {ports}: s.register(socket.create_server(('0.0.0.0', p)), 1)\nprint('up', flush=True)\nwhile True:\n  for k, _ in s.select(): k.fileobj.accept()[0].close()"
            server = subprocess.Popen(["ip", "netns", "exec", ns, sys.executable, "-c", code], stdout=subprocess.PIPE, text=True)
            cls.addClassCleanup(server.stdout.close)
            cls.addClassCleanup(server.wait)
            cls.addClassCleanup(server.kill)
            server.stdout.readline()

    @staticmethod
    def ip(*args):
        subprocess.run(["ip", *args], check=True, capture_output=True)

    def opens(self, ns, address, ports, source="0.0.0.0"):
        code = f"import socket\nfor p in {ports}:\n  s = socket.socket(); s.settimeout(0.5); s.bind(({source!r}, 0))\n  try: s.connect(({address!r}, p)); print(p)\n  except OSError: pass"
        return [int(n) for n in subprocess.run(["ip", "netns", "exec", ns, sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout.split()]

    ALL = (22, 80, 443, 8765, 41112)

    def test_from_outside_the_page_only(self):
        self.assertEqual(self.opens("out", "100.64.1.1", self.ALL), [443])

    def test_from_outside_no_way_into_the_home(self):
        self.assertEqual(self.opens("out", "192.168.0.9", (22, 80)), [])
        self.assertEqual(self.opens("out", "192.168.0.2", self.ALL), [443])       # the Pi's other address is still the Pi

    def test_at_home_as_before(self):
        self.assertEqual(self.opens("home", "192.168.0.2", self.ALL), [22, 443])
        self.assertEqual(self.opens("itc", "10.42.7.1", self.ALL), [])
        self.assertEqual(self.opens("itc", "100.64.1.1", self.ALL), [])

    def test_by_the_cable_with_a_foreign_address_nothing(self):
        for source in ("203.0.113.5", "100.64.1.2"):
            with self.subTest(source):
                self.assertEqual(self.opens("home", "192.168.0.2", self.ALL, source), [])

    def test_the_router_is_never_asked_for_a_port(self):
        listen = "import selectors, socket\ns = selectors.DefaultSelector()\nfor p in (123, 1900, 5351):\n  u = socket.socket(2, 2); u.bind(('0.0.0.0', p)); s.register(u, 1)\n" \
                 "print('up', flush=True)\nwhile (got := s.select(1.5)):\n  for k, _ in got: k.fileobj.recv(9); print(k.fileobj.getsockname()[1], flush=True)"
        router = subprocess.Popen(["ip", "netns", "exec", "home", sys.executable, "-c", listen], stdout=subprocess.PIPE, text=True)
        self.addCleanup(router.stdout.close)
        router.stdout.readline()
        send = "import socket\nu = socket.socket(2, 2)\nfor p in (1900, 5351, 123):\n  try: u.sendto(b'x', ('192.168.0.9', p))\n  except OSError: pass"
        subprocess.run(["ip", "netns", "exec", "fpi", sys.executable, "-c", send], check=True)
        self.assertEqual(router.stdout.read().split(), ["123"])
        router.wait()

    def test_the_check_reads_it_as_it_is(self):
        text = subprocess.run(["ip", "netns", "exec", "fpi", "nft", "-j", "list", "table", "inet", "fermctl"], capture_output=True, text=True, check=True).stdout
        self.assertEqual({r for r, _ in outside.firewall(json.loads(text)) if r != "NOTE"}, {"PASS"})


class Scan(unittest.TestCase):
    """The home's own address, from outside: before and after."""

    HOME, HERE = "1.1.1.1", "8.8.8.8"                       # any two public addresses: nothing is asked of them

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.kept = Path(folder.name) / "deep" / "portscan.json"

    def scan(self, when, address=None, found=(), me=None, last=1000):
        async def fake(ip, ports, wait, many):
            return {"open": list(found), "closed": [], "no answer": [p for p in ports if p not in found]}
        me = iter(me or [self.HERE, self.HERE])
        said = StringIO()
        with mock.patch.object(portscan, "scan", fake), redirect_stdout(said):
            result = portscan.home(when, address, last, 0.1, self.kept, lambda: next(me))
        return result, said.getvalue()

    def test_the_difference_counts(self):
        self.assertEqual(self.scan("before", self.HOME, [80])[0], 0)
        self.assertEqual(self.scan("after", None, [80])[0], 0)
        self.assertEqual(self.scan("after", None, [])[0], 0)
        result, said = self.scan("after", None, [80, 41641])
        self.assertEqual(result, 1)
        self.assertIn("[41641]", said)

    def test_tailscales_own_port_is_known_by_number_and_by_word(self):
        """The rule is Tailscale's (1.106.8), and gave the very port that was found open on 2026-12-29."""
        def says(text):
            return lambda ip, port: text
        hello = says("<h1>Hello</h1>\nThis is my Tailscale device. Your device is laptop.")
        self.assertTrue(portscan.tailscales_own("100.64.1.1", 54533, hello))
        self.assertFalse(portscan.tailscales_own("100.64.1.1", 54533, says("")))         # the number, but something else answers
        self.assertFalse(portscan.tailscales_own("100.64.1.1", 22, hello))
        self.assertFalse(portscan.tailscales_own("192.168.1.1", 54533, hello))           # not in the private network

    def test_only_that_port_is_let_pass(self):
        for found, own, good in (([443, 54533], True, True), ([443, 54533], False, False), ([22, 443, 54533], True, False)):
            async def fake(ip, ports, wait, many):
                return {"open": found, "closed": [], "no answer": []}
            said = StringIO()
            with self.subTest(found, own=own), mock.patch.object(portscan, "scan", fake), redirect_stdout(said), \
                    mock.patch.object(portscan, "tailscales_own", lambda ip, port: own and port == 54533), \
                    mock.patch.object(portscan.sys, "argv", ["portscan", "100.64.1.1", "--allow", "443"]):
                self.assertEqual(portscan.main(), 0 if good else 1)
                self.assertIn("PASS" if good else "FAIL", said.getvalue())

    def test_a_scan_that_would_say_nothing(self):
        self.assertEqual(self.scan("after", self.HOME)[0], 2)
        for address in ("192.168.0.2", "100.70.1.1", "fermenter.local", None):
            with self.subTest(address):
                self.assertEqual(self.scan("before", address)[0], 2)
        for me in ([self.HOME], [None], [self.HERE, None], [self.HERE, "9.9.9.9"]):
            with self.subTest(me):
                self.assertEqual(self.scan("before", self.HOME, me=me)[0], 2)
        self.assertFalse(self.kept.exists())
        self.scan("before", self.HOME, last=100)
        self.assertEqual(self.scan("after", last=1000)[0], 2)


if __name__ == "__main__":
    unittest.main()
