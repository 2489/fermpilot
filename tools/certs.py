"""Makes the certificates of the page, on the laptop (FC-226, 229). Needs nothing but the openssl that comes with Git.

    python tools/certs.py new            the certificate authority, the Pi's certificate, and one for this laptop
    python tools/certs.py device NAME    one more device, or a new certificate for one that has one
    python tools/certs.py server         a new certificate for the Pi (--name: other names than fermenter.local)

Everything lands in ~/.fermctl/certs, never in this folder. The authority's key does not stay there: the sheet
(docs/access.md) moves it to the password manager, and the last two commands ask for it.
"""

import argparse
import getpass
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

FOLDER = Path.home() / ".fermctl" / "certs"
FOR_THE_PI = "for-the-pi"
NAMES = ["fermenter.local"]
CA_DAYS, DAYS = 7300, 3650
SHORTEST = 16                            # of the authority's passphrase

# The laptop will trust this authority, so it is made unable to vouch for anything but the Pi: whoever stole it could
# still not pass for a bank. Browsers hold a home-made authority to this too. ts.net is for the access from outside (P6).
CA = """
basicConstraints = critical, CA:TRUE, pathlen:0
keyUsage = critical, keyCertSign, cRLSign
extendedKeyUsage = serverAuth, clientAuth
subjectKeyIdentifier = hash
nameConstraints = critical, permitted;DNS:fermenter.local, permitted;DNS:fermenter, permitted;DNS:ts.net, excluded;IP:0.0.0.0/0.0.0.0, excluded;IP:0:0:0:0:0:0:0:0/0:0:0:0:0:0:0:0
"""
LEAF = """
basicConstraints = critical, CA:FALSE
keyUsage = critical, digitalSignature
extendedKeyUsage = {use}
subjectKeyIdentifier = hash
authorityKeyIdentifier = keyid
"""


class Stop(Exception):
    pass


def find_openssl() -> str:
    """Git for Windows brings one along, but not on the path, and its folder has changed its name before."""
    if found := shutil.which("openssl"):
        return found
    roots = [Path(r"C:\Program Files\Git"), Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Git"]
    if git := shutil.which("git"):
        r = subprocess.run([git, "--exec-path"], capture_output=True, text=True)
        roots = [*Path(r.stdout.strip()).parents, *roots] if r.returncode == 0 else roots
    for root in roots:
        for part in ("ucrt64", "mingw64", "clangarm64", "usr"):
            if (path := root / part / "bin" / "openssl.exe").is_file():
                return str(path)
    raise Stop("No openssl on this computer. It comes with Git for Windows: https://gitforwindows.org/")


class Openssl:
    """Works inside a folder of its own, with bare file names, so that no path of Windows needs translating.
    Passwords go by the environment: a command line can be read by other programs."""

    def __init__(self, folder: Path):
        self.program, self.folder, self.secret = find_openssl(), folder, {}
        (folder / "x.cnf").touch()       # its own settings, whatever this computer has

    def __call__(self, *args: str) -> str:
        env = os.environ | self.secret | {"OPENSSL_CONF": "x.cnf"}
        r = subprocess.run([self.program, *args], cwd=self.folder, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if r.returncode:
            if self.secret and re.search(r"bad decrypt|bad password|maybe wrong password", r.stderr):
                raise Stop("That is not the passphrase of this key.")
            raise Stop(f"openssl {args[0]} failed:\n{r.stderr.strip()}")
        return r.stdout

    def describe(self, name: str, extensions: str) -> None:
        text = f"[req]\nprompt = no\nutf8 = yes\ndistinguished_name = dn\n[dn]\nO = Fermenter\nCN = {name}\n[ext]\n{extensions}"
        (self.folder / "x.cnf").write_text(text, encoding="utf-8", newline="\n")

    def key(self, file: str, *more: str) -> None:
        self("genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256", "-pkeyopt", "ec_param_enc:named_curve", *more, "-out", file)

    def certificate(self, name: str, use: str, extra: str = "") -> None:
        """name.key and name.crt, signed by the authority in ca.crt and ca.key."""
        self.describe(name, LEAF.format(use=use) + extra)
        self.key(f"{name}.key")
        self("req", "-new", "-key", f"{name}.key", "-config", "x.cnf", "-out", "x.csr")
        self("x509", "-req", "-in", "x.csr", "-CA", "ca.crt", "-CAkey", "ca.key", "-passin", "env:CA_PASS", "-days", str(DAYS), "-sha256",
             "-set_serial", f"0x{secrets.randbits(127) | 1 << 126:x}", "-extfile", "x.cnf", "-extensions", "ext", "-out", f"{name}.crt")
        self("verify", "-x509_strict", "-CAfile", "ca.crt", "-purpose", "sslserver" if use == "serverAuth" else "sslclient", f"{name}.crt")


def passphrase(ask, new: bool) -> str:
    text = ask("Passphrase for the authority's key: " if new else "Passphrase of the authority's key: ")
    if not (text.isascii() and text.isprintable()):
        raise Stop("Only plain letters, digits and signs, please, without accents. Did you paste with Ctrl+V? Paste with the right mouse button. Nothing was made.")
    if new:
        if len(text) < SHORTEST:
            raise Stop(f"At least {SHORTEST} characters: let the password manager make one. Nothing was made.")
        if ask("The same again: ") != text:
            raise Stop("The two are not the same. Nothing was made.")
    return text


def pasted_key(read) -> str:
    """Line by line up to its end. Some password managers give it back as one long line: that will do too."""
    print("The authority's key is not on this laptop, as it should be. Copy it from the password manager, all its lines, and paste it here:")
    text = ""
    while "-----END" not in text:
        try:
            text += read().strip() + "\n"
        except EOFError:
            raise Stop("That is not the whole key. Nothing was made.") from None
        if text.strip() and not text.lstrip().startswith("-----BEGIN ENCRYPTED PRIVATE KEY-----"[:len(text.strip())]):
            raise Stop("That is not the key: it begins with -----BEGIN ENCRYPTED PRIVATE KEY-----. Nothing was made.")
    body = "".join(text.split("KEY-----", 1)[1].split("-----END", 1)[0].split())
    return "\n".join(["-----BEGIN ENCRYPTED PRIVATE KEY-----", *(body[i:i + 64] for i in range(0, len(body), 64)), "-----END ENCRYPTED PRIVATE KEY-----", ""])


def device_name(text: str) -> str:
    if not re.fullmatch(r"[a-z0-9]([a-z0-9-]{0,28}[a-z0-9])?", text) or text in ("ca", "server", "x"):
        raise argparse.ArgumentTypeError("small letters, digits and hyphens, such as laptop or old-tablet")
    return text


def host_name(text: str) -> str:
    if not re.fullmatch(r"fermenter|fermenter\.local|[a-z0-9-]+(\.[a-z0-9-]+)*\.ts\.net", text):
        raise argparse.ArgumentTypeError("the authority can vouch for fermenter.local, fermenter, and names under ts.net only")
    return text


def keep(source: Path, to: Path) -> None:
    """In place in one go, and for this user only (on Windows the user folder sees to that)."""
    to.parent.mkdir(parents=True, exist_ok=True)
    new = to.with_name(to.name + ".new")
    shutil.copyfile(source, new)
    new.chmod(0o600)
    new.replace(to)


def one_time_password() -> str:
    letters = "abcdefghjkmnpqrstuvwxyz23456789"          # without those that look alike
    return "-".join("".join(secrets.choice(letters) for _ in range(5)) for _ in range(4))


def make(a, ask=getpass.getpass, read=input) -> list[Path]:
    folder, made = Path(a.folder), []
    new = a.what == "new"
    if new and (folder / "ca.crt").exists():
        raise Stop(f"There is an authority already, in {folder}. For another device: device NAME. To begin again, move that folder away first.")
    if not new and not (folder / "ca.crt").exists():
        raise Stop(f"There is no authority in {folder} yet: new comes first.")
    folder.mkdir(parents=True, exist_ok=True)
    folder.chmod(0o700)
    with tempfile.TemporaryDirectory(dir=folder, prefix="making-") as name:
        work = Path(name)
        run = Openssl(work)

        def out(file: str, to: str) -> None:
            made.append(folder / to)
            pending.append((work / file, folder / to))
        pending: list[tuple[Path, Path]] = []            # all or nothing

        if new:
            run.secret["CA_PASS"] = passphrase(ask, True)
            run.describe(f"Fermenter home authority {time.strftime('%Y-%m-%d')} {secrets.token_hex(2)}", CA)
            run.key("ca.key", "-aes-256-cbc", "-pass", "env:CA_PASS")
            run("req", "-x509", "-new", "-key", "ca.key", "-passin", "env:CA_PASS", "-days", str(CA_DAYS), "-sha256", "-config", "x.cnf",
                "-extensions", "ext", "-out", "ca.crt")
            run("x509", "-in", "ca.crt", "-outform", "DER", "-out", "ca.cer")
            for file in ("ca.key", "ca.crt", "ca.cer"):
                out(file, file)
        else:
            shutil.copyfile(folder / "ca.crt", work / "ca.crt")
            text = (folder / "ca.key").read_text(encoding="utf-8") if (folder / "ca.key").exists() else pasted_key(read)
            (work / "ca.key").write_text(text, encoding="utf-8", newline="\n")
            run.secret["CA_PASS"] = passphrase(ask, False)
            mine = run("pkey", "-in", "ca.key", "-passin", "env:CA_PASS", "-pubout")
            if mine != run("x509", "-in", "ca.crt", "-noout", "-pubkey"):
                raise Stop(f"That key is of another authority than the one in {folder}. Nothing was made.")
        out("ca.crt", f"{FOR_THE_PI}/ca.crt")
        if a.what in ("new", "server"):
            names = getattr(a, "name", None) or NAMES
            run.certificate("server", "serverAuth", "subjectAltName = " + ", ".join(f"DNS:{n}" for n in names) + "\n")
            out("server.crt", f"{FOR_THE_PI}/server.crt")
            out("server.key", f"{FOR_THE_PI}/server.key")
        password = None
        if a.what in ("new", "device"):
            run.certificate(a.device, "clientAuth")
            password = run.secret["P12_PASS"] = one_time_password()
            run("pkcs12", "-export", "-inkey", f"{a.device}.key", "-in", f"{a.device}.crt", "-name", f"Fermenter, {a.device}",
                "-keypbe", "AES-256-CBC", "-certpbe", "AES-256-CBC", "-macalg", "sha256", "-passout", "env:P12_PASS", "-out", f"{a.device}.p12")
            out(f"{a.device}.crt", f"{FOR_THE_PI}/devices/{a.device}.crt")
            out(f"{a.device}.p12", f"{a.device}.p12")
        for source, to in pending:
            keep(source, to)
    print(f"\nMade, in {folder}:")
    for path in made:
        print(f"  {path.relative_to(folder)}")
    if password:
        print(f"\nPassword of {a.device}.p12, needed once, when it is taken into the browser's store:\n\n    {password}\n")
    print("Go on with the next step of the sheet, docs/access.md.")
    return made


def main(args=None) -> int:
    ask = argparse.ArgumentParser(description="The certificates of the page", epilog="The steps round it: docs/access.md")
    ask.add_argument("--folder", default=FOLDER, help=argparse.SUPPRESS)
    what = ask.add_subparsers(dest="what", required=True)
    new = what.add_parser("new", help="the authority, the Pi's certificate, and one for this laptop")
    new.add_argument("--device", type=device_name, default="laptop", help="what this laptop is to be called (default laptop)")
    what.add_parser("device", help="one more device").add_argument("device", type=device_name, metavar="NAME")
    what.add_parser("server", help="a new certificate for the Pi").add_argument("--name", type=host_name, action="append", help="may be given more than once")
    try:
        make(ask.parse_args(args))
    except Stop as err:
        print(f"\nSTOPPED: {err}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nSTOPPED. Nothing was made.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
