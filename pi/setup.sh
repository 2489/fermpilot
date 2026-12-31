#!/bin/bash
# Sets up a fresh Raspberry Pi OS Lite for the fermentation controller (phase P2).
#     sudo bash pi/setup.sh
# Safe to run again. It stops at the first problem and says what it was doing.
set -euo pipefail
cd "$(dirname "$0")"

CON=itc-net
SSID=fermenter-itc
STEP="starting"
trap 'echo; echo "STOPPED while: $STEP (line $LINENO). Nothing after this was done."' ERR
step() { STEP="$1"; echo; echo "== $1"; }
stop() { trap - ERR; echo; echo "STOPPED: $1"; exit 1; }

step "Checking the Pi"
[ "$(id -u)" = 0 ] || stop "run it with sudo: sudo bash pi/setup.sh"
. /etc/os-release
[ "${VERSION_CODENAME:-}" = trixie ] || stop "this is '${VERSION_CODENAME:-unknown}'; the sheet is written for Raspberry Pi OS trixie"
[ "$(dpkg --print-architecture)" = arm64 ] || stop "this is not the 64-bit system"
[ -e /sys/class/net/wlan0 ] || stop "no Wi-Fi radio (wlan0)"
[[ "$(ip -4 route show default)" == *'dev eth0'* ]] || stop "the Pi is not on the cable (no default route by eth0). This script takes the radio for the ITC, so it would cut you off"
USER_HOME="$(getent passwd "${SUDO_USER:-root}" | cut -d: -f6)"
[ "${SUDO_USER:-root}" != root ] && [ -s "$USER_HOME/.ssh/authorized_keys" ] \
	|| stop "no SSH key for the user ${SUDO_USER:-root}. Passwords are about to be switched off, so the key must work first"
echo "Raspberry Pi OS trixie, 64-bit, on the cable, SSH key present."

step "Updating the system (this can take a while)"
export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get full-upgrade -y -q -o Dpkg::Options::=--force-confold
apt-get install -y -q nftables dnsmasq-base unattended-upgrades python3-venv

step "SSH: keys only"
install -m 644 sshd-fermctl.conf /etc/ssh/sshd_config.d/10-fermctl.conf
sshd -t
systemctl reload ssh

step "Security updates by themselves"
install -m 644 apt-fermctl.conf /etc/apt/apt.conf.d/52fermctl
systemctl enable --quiet --now apt-daily.timer apt-daily-upgrade.timer

step "Time from the internet"
timedatectl set-ntp true

step "The ITC's own Wi-Fi network"
raspi-config nonint do_wifi_country GB
rfkill unblock wifi || true
nmcli radio wifi on
if ! nmcli connection show "$CON" >/dev/null 2>&1; then
	# 16 characters without the ones that look alike: it is typed on a phone once
	PSK="$(python3 -c 'import secrets; print("".join(secrets.choice("abcdefghjkmnpqrstuvwxyz23456789") for _ in range(16)))')"
	# pmf disable: with it on, the Pi 3's radio does not start as an access point under trixie
	nmcli connection add type wifi ifname wlan0 con-name "$CON" ssid "$SSID" \
		connection.autoconnect yes connection.autoconnect-retries 0 \
		802-11-wireless.mode ap 802-11-wireless.band bg 802-11-wireless.channel 6 802-11-wireless.powersave 2 \
		802-11-wireless-security.key-mgmt wpa-psk 802-11-wireless-security.proto rsn \
		802-11-wireless-security.pairwise ccmp 802-11-wireless-security.group ccmp \
		802-11-wireless-security.pmf disable 802-11-wireless-security.psk "$PSK" \
		ipv4.method shared ipv4.addresses 10.42.7.1/24 ipv6.method disabled >/dev/null
fi
nmcli connection up "$CON" || stop "the ITC's network did not start. Restart the Pi (sudo reboot), connect again and run this script once more. If it stops here again, see the end of the sheet"

step "Firewall: files only, not yet on"
install -d -m 755 /etc/fermctl
install -m 644 firewall.nft /etc/fermctl/firewall.nft
[ -e /etc/fermctl/itc-internet.nft ] || echo 'add element inet fermctl internet_for { "wlan0" }' > /etc/fermctl/itc-internet.nft
install -m 644 fermctl-firewall.service /etc/systemd/system/fermctl-firewall.service
install -m 755 fermctl-net /usr/local/sbin/fermctl-net
install -m 755 check.sh /usr/local/sbin/fermctl-check
systemctl daemon-reload
nft -c -f /etc/fermctl/firewall.nft

trap - ERR
echo
echo "DONE. Go on with the next step of the sheet: the firewall."
