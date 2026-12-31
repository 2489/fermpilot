"""The door of the page: a real nginx with the settings of the Pi, certificates of our own making, and those who must stay out (FC-226, 227)."""

import json
import shutil
import socket
import ssl
import subprocess
import tempfile
import threading
import time
import unittest
from http.client import HTTPSConnection
from pathlib import Path

from fermctl.web import Page
from tests.pi import Pi
from tests.test_certs import OPENSSL, ROOT, certs, make

NGINX = shutil.which("nginx") or shutil.which("nginx", path="/usr/sbin")
CONF, COMMAND = ROOT / "pi" / "page-nginx.conf", ROOT / "pi" / "fermctl-page"
NAME, OUTSIDE = "fermenter.local", "fermenter.tail1234.ts.net"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@unittest.skipUnless(NGINX and OPENSSL and shutil.which("bash"), "nginx, openssl or bash is not on this computer")
class Door(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.addClassCleanup(folder.cleanup)
        cls.top = Path(folder.name)
        cls.ours, cls.theirs = cls.top / "ours", cls.top / "theirs"
        cls.pem = {}
        for folder, what, name in ((cls.ours, "new", "laptop"), (cls.ours, "device", "tablet"), (cls.ours, "device", "never-enrolled"),
                                   (cls.theirs, "new", "laptop")):       # the last: another authority, with the same names in it
            password = make(folder, what, name).split("store:")[1].split()[0]
            out = folder / f"{name}.pem"
            subprocess.run([OPENSSL, "pkcs12", "-in", folder / f"{name}.p12", "-passin", f"pass:{password}", "-nodes", "-out", out], check=True, capture_output=True)
            cls.pem[folder, name] = out
        make(cls.ours, "server", NAME, OUTSIDE)          # the Pi's certificate with both names, as docs/outside.md has it made

    def setUp(self):
        self.tls = Path(tempfile.mkdtemp(dir=self.top))
        shutil.copytree(self.ours / "for-the-pi", self.tls, dirs_exist_ok=True)
        (self.tls / "devices" / "never-enrolled.crt").unlink()
        self.lists()
        self.pi = Pi(self)
        self.pi.run(3600)
        self.port = free_port()
        self.page = self.serve()
        text = CONF.read_text(encoding="utf-8").replace("/etc/fermctl/tls", str(self.tls)).replace("/var/log/nginx", str(self.tls)) \
            .replace("127.0.0.1:8765", f"127.0.0.1:{self.page.server_address[1]}").replace("[::]:443", f"127.0.0.2:{self.port}").replace("listen 443", f"listen 127.0.0.1:{self.port}")
        temp = "".join(f"{k}_temp_path {self.tls}/{k};\n" for k in ("client_body", "proxy", "fastcgi", "uwsgi", "scgi"))
        (self.tls / "nginx.conf").write_text(f"daemon off;\nmaster_process on;\npid {self.tls}/pid;\nerror_log {self.tls}/error.log;\nevents {{}}\nhttp {{\n{temp}{text}}}\n")
        self.nginx = subprocess.Popen([NGINX, "-e", str(self.tls / "error.log"), "-c", str(self.tls / "nginx.conf")], stderr=subprocess.PIPE, text=True)
        self.addCleanup(self.nginx.stderr.close)
        self.addCleanup(self.nginx.wait)
        self.addCleanup(self.nginx.terminate)
        for _ in range(100):
            with socket.socket() as s:
                if s.connect_ex(("127.0.0.1", self.port)) == 0:
                    return
            time.sleep(0.05)
        self.fail((self.tls / "error.log").read_text())

    def lists(self):
        """By the Pi's own command, or rather by the part of it that writes them."""
        script = COMMAND.read_text(encoding="utf-8")
        part = script[script.index("good_name()"):script.index("# Puts the folder")]
        subprocess.run(["bash", "-euo", "pipefail", "-c", f"{part}\nwrite_lists '{self.tls}'"], check=True)

    def reload(self):
        subprocess.run([NGINX, "-e", str(self.tls / "error.log"), "-c", str(self.tls / "nginx.conf"), "-s", "reload"], check=True, stderr=subprocess.DEVNULL)

    def serve(self):
        page = Page(self.pi.folder, self.pi.clock, 0, [f"{NAME}:{self.port}", f"{OUTSIDE}:{self.port}"])
        self.asked = []
        page.verify_request = lambda *a: self.asked.append(a) or True
        thread = threading.Thread(target=page.serve_forever, kwargs={"poll_interval": 0.02})
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(page.server_close)
        self.addCleanup(page.shutdown)
        return page

    def connect(self, who=None, name=NAME, newest=None):
        """who: a certificate with its key. The Pi's own certificate must be in order in every case."""
        context = ssl.create_default_context(cafile=self.ours / "ca.crt")
        if who:
            context.load_cert_chain(*who)
        if newest:
            context.maximum_version = newest
        if name is None:
            context.check_hostname = False
        return self.wrapped(context, name)

    def wrapped(self, context, name=NAME, session=None):
        s = socket.create_connection(("127.0.0.1", self.port), timeout=20)
        try:
            return context.wrap_socket(s, server_hostname=name, session=session)
        except BaseException:
            s.close()
            raise

    def ask(self, who, method="GET", path="/api/now", body=None, name=NAME, **headers):
        c = HTTPSConnection(name, self.port, timeout=20)
        c.sock = self.connect(who, name)
        try:
            host = f"{name}:{self.port}"
            send = {"Host": host} | ({"Origin": f"https://{host}", "Sec-Fetch-Site": "same-origin", "Content-Type": "application/json"} if method == "POST" else {})
            c.request(method, path, None if body is None else json.dumps(body), send | {k.replace("_", "-"): v for k, v in headers.items()})
            r = c.getresponse()
            return r.status, r.headers, r.read().decode()
        finally:
            c.close()

    def device(self, name, folder=None):
        return (self.pem[folder or self.ours, name],)

    def test_a_device_on_the_list_enters(self):
        status, headers, text = self.ask(self.device("laptop"))
        self.assertEqual((status, json.loads(text)["logger"]), (200, "ok"))
        self.assertIn("max-age", headers["Strict-Transport-Security"])
        self.assertEqual(len(headers.get_all("Content-Security-Policy")), 1)
        self.assertEqual(self.ask(self.device("tablet"), path="/")[0], 200)
        body = {"name": "Goat", "t0": int(self.pi.start)}
        self.assertEqual(self.ask(self.device("laptop"), "POST", "/api/logs", body)[0], 200)
        self.assertEqual(self.ask(self.device("laptop"), "POST", "/api/logs", body, Origin="https://evil.example")[0], 403)
        self.assertEqual(self.ask(self.device("laptop"), "POST", "/api/logs", body, Sec_Fetch_Site="cross-site")[0], 403)
        self.assertEqual(self.ask(self.device("laptop"), "POST", "/api/logs", {"notes": "x" * 70000})[0], 413)
        data = self.ask(self.device("laptop"), path="/api/logs")[2]
        self.assertEqual(len(json.loads(data)["logs"]), 1)

    def test_all_others_stay_outside_and_never_reach_the_page(self):
        pi = self.ours / "for-the-pi"
        for who, cert in (("nobody", None), ("signed, but not on the list", self.device("never-enrolled")), ("another authority", self.device("laptop", self.theirs)),
                          ("the Pi's own certificate", (pi / "server.crt", pi / "server.key"))):
            for method, path in (("GET", "/"), ("GET", "/api/now"), ("GET", "/nothing"), ("POST", "/api/logs")):
                with self.subTest(who, method=method, path=path):
                    status, _, text = self.ask(cert, method, path, {"name": "x"} if method == "POST" else None)
                    self.assertEqual(status, 403)
                    self.assertIn("This device", text)
        self.assertEqual(self.asked, [])

    def test_the_outside_name_is_the_same_door(self):
        """FC-236: whoever is in the private network still needs the certificate."""
        self.assertEqual(self.ask(self.device("laptop"), name=OUTSIDE)[0], 200)
        self.assertEqual(self.ask(self.device("laptop"), "POST", "/api/logs", {"name": "Goat", "t0": int(self.pi.start)}, name=OUTSIDE)[0], 200)
        self.assertEqual(self.ask(self.device("laptop"), "POST", "/api/logs", {"name": "Goat"}, name=OUTSIDE, Origin=f"https://{NAME}:{self.port}")[0], 403)
        asked = len(self.asked)
        for cert in (None, self.device("never-enrolled"), self.device("laptop", self.theirs)):
            self.assertEqual(self.ask(cert, name=OUTSIDE)[0], 403)
        self.assertEqual(len(self.asked), asked)
        with self.assertRaises(ssl.SSLError):
            self.connect(self.device("laptop"), name="fermenter.tail9999.ts.net")

    def test_being_on_the_list_is_not_enough(self):
        """The two locks are independent: here the list has been tampered with, and the signature still counts."""
        shutil.copy(self.theirs / "for-the-pi" / "devices" / "laptop.crt", self.tls / "devices" / "stranger.crt")
        self.lists()
        self.reload()
        time.sleep(0.5)
        self.assertEqual(self.ask(self.device("laptop", self.theirs))[0], 403)
        self.assertEqual(self.ask(self.device("laptop"))[0], 200)

    def test_a_device_that_is_withdrawn(self):
        self.assertEqual(self.ask(self.device("tablet"))[0], 200)
        (self.tls / "devices" / "tablet.crt").unlink()
        self.lists()
        self.reload()
        until = time.time() + 10
        while (status := self.ask(self.device("tablet"))[0]) == 200 and time.time() < until:
            time.sleep(0.05)
        self.assertEqual(status, 403)
        self.assertEqual(self.ask(self.device("laptop"))[0], 200)

    def test_by_another_name_or_an_old_protocol_there_is_nothing(self):
        for more in ({"name": "evil.example"}, {"name": None}, {"newest": ssl.TLSVersion.TLSv1_2}):
            with self.subTest(more), self.assertRaises(ssl.SSLError):
                self.connect(self.device("laptop"), **more)
        self.assertEqual(self.ask(self.device("laptop"), Host="evil.example")[0], 421)

    def test_no_session_is_taken_up_again(self):
        context, session = ssl.create_default_context(cafile=self.ours / "ca.crt"), None
        context.load_cert_chain(*self.device("laptop"))
        for _ in range(3):
            with self.wrapped(context, session=session) as s:
                self.assertFalse(s.session_reused)
                s.sendall(f"GET /api/now HTTP/1.1\r\nHost: {NAME}:{self.port}\r\nConnection: close\r\n\r\n".encode())
                while s.recv(4096):
                    pass
                session = s.session

    def test_when_the_page_is_down(self):
        self.page.shutdown()
        self.page.server_close()
        status, _, text = self.ask(self.device("laptop"))
        self.assertEqual(status, 503)
        self.assertIn("half a minute", text)

    def test_what_is_written_down(self):
        self.ask(None)
        self.ask(self.device("laptop"))
        self.ask(self.device("laptop"), "POST", "/api/logs", {"name": "Goat"})
        lines = (self.tls / "fermctl.log").read_text().splitlines()
        self.assertEqual([line.split(" ", 2)[2] for line in lines], ['"" GET /api/now 403', '"laptop" POST /api/logs 200'])


if __name__ == "__main__":
    unittest.main()
