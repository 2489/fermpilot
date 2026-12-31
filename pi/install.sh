#!/bin/bash
# Installs the logger, the page and the commands, or a new version of them, on a Pi that pi/setup.sh has set up (P3 to P6).
#     sudo bash pi/install.sh
# Safe to run again. The running version goes on until the new one has passed its tests on this Pi.
set -euo pipefail
cd "$(dirname "$0")/.."

STEP="starting"
trap 'echo; echo "STOPPED while: $STEP (line $LINENO). Nothing after this was done."' ERR
step() { STEP="$1"; echo; echo "== $1"; }
stop() { trap - ERR; echo; echo "STOPPED: $1"; exit 1; }

BASE=/opt/fermctl
DATA=/var/lib/fermctl

step "Checking the Pi and the files"
[ "$(id -u)" = 0 ] || stop "run it with sudo: sudo bash pi/install.sh"
[ -x /usr/local/sbin/fermctl-net ] || stop "this Pi is not set up yet: docs/pi-setup.md first"
for f in fermctl/service.py fermctl/page/index.html tests/test_logger.py tools/certs.py requirements.txt pi/fermctl.service pi/fermctl-log pi/check.sh \
	pi/fermctl-page.service pi/fermctl-page pi/page-nginx.conf pi/nginx-fermctl.conf \
	pi/firewall.nft pi/fermctl-outside pi/fermctl-outside.path pi/fermctl-outside.service \
	fermctl/visitors.py fermctl/send.py pi/fermctl-visitors pi/fermctl-visitors.timer pi/fermctl-visitors.service pi/fermctl-visitors-send.service; do
	[ -s "$f" ] || stop "$f is missing: copy the folders again (step 1 of the sheet)"
done
[ -e /run/systemd/timesync/synchronized ] || stop "the clock is not set from the internet yet. Wait a minute and run this again; if it stays so: timedatectl timesync-status"
echo "All there, and the clock is set."

step "User and folders"
getent passwd fermctl >/dev/null || useradd --system --user-group --home-dir "$DATA" --no-create-home --shell /usr/sbin/nologin fermctl
# Sends the copy for visitors, and may read nothing of the logger's
getent passwd fermctl-send >/dev/null || useradd --system --user-group --home-dir /nonexistent --no-create-home --shell /usr/sbin/nologin fermctl-send
install -d -m 755 "$BASE" /etc/fermctl

step "nginx, which holds the page's door"
if ! command -v nginx >/dev/null; then
	# Not started by the installation: it would show a page of its own first
	printf '#!/bin/sh\nexit 101\n' > /usr/sbin/policy-rc.d
	chmod 755 /usr/sbin/policy-rc.d
	trap 'rm -f /usr/sbin/policy-rc.d' EXIT
	apt-get update -q
	DEBIAN_FRONTEND=noninteractive apt-get install -y -q nginx
	rm -f /usr/sbin/policy-rc.d /etc/nginx/sites-enabled/default
	systemctl disable --quiet nginx.service
fi
nginx -v

step "Python packages"
[ -x "$BASE/venv/bin/python" ] || python3 -m venv "$BASE/venv"
"$BASE/venv/bin/pip" install --quiet --disable-pip-version-check -r requirements.txt
"$BASE/venv/bin/python" -c 'import sys, sqlite3, tinytuya; print("Python", sys.version.split()[0], "- SQLite", sqlite3.sqlite_version, "- tinytuya", tinytuya.__version__)'

step "Testing the new version on this Pi (a few minutes)"
rm -rf "$BASE/new"
install -d -m 755 "$BASE/new"
cp -r fermctl tests tools pi "$BASE/new/"
[ ! -d cloudflare ] || cp -r cloudflare "$BASE/new/"
find "$BASE/new" -name __pycache__ -prune -exec rm -rf {} +
chmod -R u=rwX,go=rX "$BASE/new"
(cd "$BASE/new" && runuser -u fermctl -- env PYTHONDONTWRITEBYTECODE=1 HOME=/tmp "$BASE/venv/bin/python" -m unittest) \
	|| stop "the tests above failed. What runs was not touched. Keep the text"
rm -rf "$BASE/new/tools" "$BASE/new/pi" "$BASE/new/cloudflare"
"$BASE/venv/bin/python" -m compileall -q "$BASE/new/fermctl"

step "Putting it in place"
rm -rf "$BASE/old"
[ ! -d "$BASE/app" ] || mv "$BASE/app" "$BASE/old"
mv "$BASE/new" "$BASE/app"
install -m 644 pi/fermctl.service /etc/systemd/system/fermctl.service
install -m 755 pi/fermctl-log /usr/local/sbin/fermctl-log
install -m 755 pi/check.sh /usr/local/sbin/fermctl-check
install -m 644 pi/fermctl-page.service /etc/systemd/system/fermctl-page.service
install -m 755 pi/fermctl-page /usr/local/sbin/fermctl-page
install -m 644 pi/page-nginx.conf /etc/fermctl/page-nginx.conf
install -D -m 644 pi/nginx-fermctl.conf /etc/systemd/system/nginx.service.d/fermctl.conf
install -m 755 pi/fermctl-outside /usr/local/sbin/fermctl-outside
install -m 644 pi/fermctl-outside.path pi/fermctl-outside.service /etc/systemd/system/
install -m 755 pi/fermctl-visitors /usr/local/sbin/fermctl-visitors
install -m 644 pi/fermctl-visitors.timer pi/fermctl-visitors.service pi/fermctl-visitors-send.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable --quiet fermctl.service fermctl-page.service

step "Firewall"
NEW_RULES=""
if [ -e /etc/fermctl/firewall.nft ] && ! cmp -s pi/firewall.nft /etc/fermctl/firewall.nft; then
	nft -c -f pi/firewall.nft
	cp -p /etc/fermctl/firewall.nft /etc/fermctl/firewall.nft.before
	install -m 644 pi/firewall.nft /etc/fermctl/firewall.nft
	NEW_RULES=yes
	echo "New rules, not in force yet. The old ones are kept in /etc/fermctl/firewall.nft.before."
else echo "No new rules."; fi

step "Starting the logger"
systemctl restart fermctl.service || stop "it does not start. Keep this: sudo journalctl -u fermctl -n 50 --no-pager"
sleep 5
systemctl is-active --quiet fermctl.service || stop "it started and ended again. Keep this: sudo journalctl -u fermctl -n 50 --no-pager"
fermctl-log

step "Starting the page"
systemctl restart fermctl-page.service || stop "the page does not start; the logger does. Keep this: sudo journalctl -u fermctl-page -n 50 --no-pager"
CERTS="$(getent passwd "${SUDO_USER:-root}" | cut -d: -f6)/for-the-pi"
if [ -d "$CERTS" ]; then fermctl-page take "$CERTS"
elif [ -s /etc/fermctl/tls/server.crt ] && [ -e /etc/nginx/conf.d/fermctl.conf ]; then fermctl-page open; fermctl-page
else fermctl-page; fi

trap - ERR
echo
echo "DONE. Both start by themselves with the Pi. Go on with the next step of the sheet."
[ -z "$NEW_RULES" ] || echo "The firewall has new rules. Try them, then keep them:  sudo fermctl-net firewall try"
