#!/bin/bash
# Installs Tailscale for the access from outside (P6), and signs the Pi in. After pi/setup.sh and pi/install.sh:
#     sudo bash pi/outside.sh
# Safe to run again. It opens nothing on the router. Everything about it: docs/outside.md
set -euo pipefail
cd "$(dirname "$0")"

STEP="starting"
trap 'echo; echo "STOPPED while: $STEP (line $LINENO). Nothing after this was done."' ERR
step() { STEP="$1"; echo; echo "== $1"; }
stop() { trap - ERR; echo; echo "STOPPED: $1"; exit 1; }

KEYRING=/usr/share/keyrings/tailscale-archive-keyring.gpg
FINGERPRINT=2596A99EAAB33821893C0A79458CA832957F5868

step "Checking the Pi"
[ "$(id -u)" = 0 ] || stop "run it with sudo: sudo bash pi/outside.sh"
. /etc/os-release
[ "${VERSION_CODENAME:-}" = trixie ] || stop "this is '${VERSION_CODENAME:-unknown}'; the sheet is written for Raspberry Pi OS trixie"
[ -x /usr/local/sbin/fermctl-outside ] || stop "the new version is not installed yet: sudo bash pi/install.sh"
[ -s /etc/fermctl/tls/server.crt ] || stop "the page has no certificates yet: docs/access.md comes first"
/usr/local/sbin/fermctl-outside firewall || stop "the firewall's new rules are not in force. First: sudo fermctl-net firewall try, then keep"
echo "The page is there, and the firewall lets in from outside only what it should."

step "Tailscale's source"
new="$(mktemp -d)"
trap 'rm -rf "$new"' EXIT
command -v gpg >/dev/null || apt-get install -y -q gpg
curl -fsSL --proto =https -o "$new/key" https://pkgs.tailscale.com/stable/debian/trixie.noarmor.gpg
found="$(gpg --homedir "$new" --batch --show-keys --with-colons "$new/key" 2>/dev/null | awk -F: '$1 == "pub" { primary = 1 } $1 == "fpr" && primary { print $10; primary = 0 }')"
[ "$found" = "$FINGERPRINT" ] || stop "the source is signed with another key than on 2026-12-29 (${found:-none}). Nothing was installed. Keep this line"
install -m 644 "$new/key" "$KEYRING"
echo "deb [signed-by=$KEYRING] https://pkgs.tailscale.com/stable/debian trixie main" > /etc/apt/sources.list.d/tailscale.list
install -m 644 outside-pin /etc/apt/preferences.d/fermctl-outside
install -m 644 outside-apt.conf /etc/apt/apt.conf.d/53fermctl-outside
echo "The key is the one expected; the source may bring Tailscale and nothing else."

step "Tailscale"
# Its settings first, so that it never runs without them
install -D -m 644 tailscaled-fermctl.conf /etc/systemd/system/tailscaled.service.d/fermctl.conf
apt-get update -q
DEBIAN_FRONTEND=noninteractive apt-get install -y -q tailscale
systemctl daemon-reload
tailscale version | head -1

step "The off switch of the page"
touch /etc/fermctl/outside
systemctl enable --quiet --now fermctl-outside.path

step "Signing in"
trap - ERR
/usr/local/sbin/fermctl-outside on || stop "it is installed but not signed in. When the reason above is gone: sudo fermctl-outside on"

echo
echo "DONE. Go on with the next step of the sheet."
