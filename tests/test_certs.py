"""The certificates that tools/certs.py makes: who is vouched for, and what the authority cannot do."""

import argparse
import contextlib
import importlib.util
import io
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).parent.parent
SPEC = importlib.util.spec_from_file_location("certs", ROOT / "tools" / "certs.py")
certs = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(certs)
PASS = "correct horse battery staple"
try:
    OPENSSL = certs.find_openssl()
except certs.Stop:
    OPENSSL = None


def make(folder, *args, answers=(PASS, PASS), paste=""):
    """As at the keyboard. Returns what was printed."""
    said, answers, lines = io.StringIO(), iter(answers), iter(paste.splitlines())

    def read():
        try:
            return next(lines)
        except StopIteration:
            raise EOFError from None
    what = {"new": {"device": args[1] if len(args) > 1 else "laptop"}, "device": {"device": args[-1]}, "server": {"name": list(args[1:])}}[args[0]]
    with contextlib.redirect_stdout(said):
        certs.make(argparse.Namespace(folder=folder, what=args[0], **what), lambda _: next(answers), read)
    return said.getvalue()


@unittest.skipUnless(OPENSSL, "openssl is not on this computer")
class Certificates(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name) / "certs"

    def openssl(self, *args, good=True):
        r = subprocess.run([OPENSSL, *args], cwd=self.folder, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode == 0, good, r.stdout + r.stderr)
        return r.stdout

    def files(self):
        return sorted(p.relative_to(self.folder).as_posix() for p in self.folder.rglob("*") if p.is_file())

    def test_the_first_ones(self):
        said = make(self.folder, "new")
        self.assertEqual(self.files(), ["ca.cer", "ca.crt", "ca.key", "for-the-pi/ca.crt", "for-the-pi/devices/laptop.crt", "for-the-pi/server.crt",
                                        "for-the-pi/server.key", "laptop.p12"])
        self.assertIn("ENCRYPTED", (self.folder / "ca.key").read_text())
        self.openssl("pkey", "-in", "ca.key", "-passin", "pass:wrong", "-noout", good=False)
        password = said.split("store:")[1].split()[0]
        self.assertIn("PRIVATE KEY", self.openssl("pkcs12", "-in", "laptop.p12", "-passin", f"pass:{password}", "-nodes"))
        self.assertNotIn(PASS, said)
        for file, use, other in (("server", "sslserver", "sslclient"), ("devices/laptop", "sslclient", "sslserver")):
            self.openssl("verify", "-CAfile", "ca.crt", "-purpose", use, f"for-the-pi/{file}.crt")
            self.openssl("verify", "-CAfile", "ca.crt", "-purpose", other, f"for-the-pi/{file}.crt", good=False)
        self.openssl("verify", "-CAfile", "ca.crt", "-verify_hostname", "fermenter.local", "for-the-pi/server.crt")

    def test_the_authority_cannot_vouch_for_a_bank(self):
        make(self.folder, "new")
        run = certs.Openssl(self.folder)
        run.secret["CA_PASS"] = PASS
        for name in ("DNS:bank.example", "DNS:notfermenter.local", "IP:192.168.0.1"):
            with self.subTest(name), self.assertRaisesRegex(certs.Stop, "permitted subtree violation|excluded subtree violation"):
                run.certificate("bank", "serverAuth", f"subjectAltName = {name}\n")
        run.certificate("later", "serverAuth", "subjectAltName = DNS:fermenter.tail1234.ts.net\n")

    def test_another_device_needs_the_key_from_the_password_manager(self):
        make(self.folder, "new")
        key = (self.folder / "ca.key").read_text()
        (self.folder / "ca.key").unlink()
        for paste in (key, key.replace("\n", " "), "\n" + key):
            make(self.folder, "device", "tablet", answers=[PASS], paste=paste)
            self.openssl("verify", "-CAfile", "ca.crt", "-purpose", "sslclient", "for-the-pi/devices/tablet.crt")
        self.assertFalse((self.folder / "ca.key").exists())
        self.assertFalse([f for f in self.files() if "making" in f])
        make(self.folder, "server", "fermenter.local", "fermenter.tail1234.ts.net", answers=[PASS], paste=key)
        self.assertIn("DNS:fermenter.tail1234.ts.net", self.openssl("x509", "-in", "for-the-pi/server.crt", "-noout", "-text"))

    def test_what_goes_wrong_leaves_nothing_behind(self):
        for answers, why in ((["short", "short"], "At least"), ([PASS, PASS + "x"], "not the same"), (["\x16"], "right mouse"), (["ståple" * 4], "accents")):
            with self.assertRaisesRegex(certs.Stop, why):
                make(self.folder, "new", answers=answers)
        with self.assertRaisesRegex(certs.Stop, "new comes first"):
            make(self.folder, "device", "tablet")
        self.assertEqual(self.files(), [])
        make(self.folder, "new")
        before, key = self.files(), (self.folder / "ca.key").read_text()
        with self.assertRaisesRegex(certs.Stop, "already"):
            make(self.folder, "new")
        with self.assertRaisesRegex(certs.Stop, "not the passphrase"):
            make(self.folder, "device", "tablet", answers=[PASS + "x"])
        (self.folder / "ca.key").unlink()
        for paste, why in (("hello", "not the key"), (key[:100], "not the whole key")):
            with self.assertRaisesRegex(certs.Stop, why):
                make(self.folder, "device", "tablet", answers=[PASS], paste=paste)
        make(self.folder / "other", "new")
        with self.assertRaisesRegex(certs.Stop, "another authority"):
            make(self.folder, "device", "tablet", answers=[PASS], paste=(self.folder / "other" / "ca.key").read_text())
        self.assertEqual([f for f in self.files() if "other" not in f], [f for f in before if f != "ca.key"])

    def test_names(self):
        for bad in ("Laptop", "my laptop", "../x", "-a", "ca", "x" * 31, ""):
            with self.assertRaises(argparse.ArgumentTypeError):
                certs.device_name(bad)
        for bad in ("fermenter.com", "ts.net", "a.ts.net.evil", "192.168.0.2", "*.ts.net"):
            with self.assertRaises(argparse.ArgumentTypeError):
                certs.host_name(bad)
        self.assertEqual(certs.host_name("fermenter.tail1234.ts.net"), "fermenter.tail1234.ts.net")


if __name__ == "__main__":
    unittest.main()
