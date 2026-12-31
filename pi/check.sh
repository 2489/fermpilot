#!/bin/bash
# Checks what the set-up promises, and the logger, the page and the access from outside once they are there. Installed as /usr/local/sbin/fermctl-check:  sudo fermctl-check
set -uo pipefail
[ "$(id -u)" = 0 ] || { echo "Run it with sudo."; exit 1; }
BAD=0
ok()   { echo "PASS  $1"; }
bad()  { echo "FAIL  $1"; BAD=$((BAD + 1)); }
test_that() { if [ "$2" = "$3" ]; then ok "$1"; else bad "$1 (found: ${2:-nothing}; wanted: $3)"; fi; }

. /etc/os-release
test_that "Raspberry Pi OS trixie, 64-bit" "${VERSION_CODENAME:-} $(dpkg --print-architecture)" "trixie arm64"

power="$(vcgencmd get_throttled 2>/dev/null)"
if [ "$power" = "throttled=0x0" ]; then ok "power supply good since the start"
else bad "power or heat ($power): try another supply and a short cable"; fi

if [[ "$(ip -4 route show default)" == *'dev eth0'* ]]; then ok "on the cable: $(ip -4 -br addr show eth0 | awk '{print $3}')"
else bad "no default route by the cable"; fi

ssh="$(sshd -T 2>/dev/null)"
for want in "passwordauthentication no" "kbdinteractiveauthentication no" "permitrootlogin no" "pubkeyauthentication yes"; do
	if grep -qix "$want" <<<"$ssh"; then ok "SSH: $want"; else bad "SSH: $want"; fi
done

if nft list table inet fermctl >/dev/null 2>&1; then ok "firewall on"; else bad "firewall off"; fi
test_that "firewall at every start" "$(systemctl is-enabled fermctl-firewall.service 2>/dev/null)" "enabled"
if systemctl is-active --quiet fermctl-firewall-undo.timer; then bad "firewall only on trial: sudo fermctl-net firewall keep"; fi

test_that "clock set from the internet" "$(timedatectl show -p NTPSynchronized --value)" "yes"

test_that "security updates: timer" "$(systemctl is-enabled apt-daily-upgrade.timer 2>/dev/null)" "enabled"
if [[ "$(apt-cache policy)" == *l=Debian-Security* ]]; then ok "security updates: source known"; else bad "security updates: no Debian-Security source"; fi
# Debian's, and Tailscale's once there is access from outside (pi/outside.sh)
known='origin=Debian,.*label=Debian-Security'
[ ! -e /etc/fermctl/outside ] || known="$known|site=pkgs.tailscale.com"
origins="$(apt-config dump Unattended-Upgrade::Origins-Pattern | grep -F 'Pattern::')"
test_that "security updates: no other source" "$(grep -cvE "$known" <<<"$origins")" "0"
test_that "security updates: Debian's among them" "$(grep -c 'origin=Debian' <<<"$origins")" "1"

# The system sets it by itself, to 1 min. The time does not matter much; that it is on and being fed does.
dog="$(systemctl show -p RuntimeWatchdogUSec --value)"
case "$dog" in ""|0|infinity) bad "watchdog off (${dog:-nothing})" ;; *) ok "watchdog set ($dog)" ;; esac
fed="$(systemctl show -p WatchdogLastPingTimestamp --value)"
case "$fed" in ""|0|n/a) bad "watchdog never fed: the hardware is not in use" ;; *) ok "watchdog running" ;; esac

test_that "ITC network up" "$(nmcli -g GENERAL.STATE connection show itc-net 2>/dev/null)" "activated"
test_that "ITC network address" "$(ip -4 -br addr show wlan0 | awk '{print $3}')" "10.42.7.1/24"

took=$(( $(systemctl show -p FinishTimestampMonotonic --value) / 1000000 ))
if [ "$took" -gt 0 ] && [ "$took" -lt 180 ]; then ok "ready ${took} s after power-up"
else bad "start-up took ${took} s (0: not finished yet, try again in a minute)"; fi

if [ -e /etc/systemd/system/fermctl.service ]; then
	test_that "logger: running" "$(systemctl is-active fermctl.service)" "active"
	test_that "logger: at every start" "$(systemctl is-enabled fermctl.service 2>/dev/null)" "enabled"
	test_that "logger: watchdog" "$(systemctl show -p WatchdogUSec --value fermctl.service)" "2min"
	/usr/local/sbin/fermctl-log check
	BAD=$((BAD + $?))
fi
if [ -e /etc/systemd/system/fermctl-page.service ]; then
	/usr/local/sbin/fermctl-page check
	BAD=$((BAD + $?))
fi
if [ -e /etc/fermctl/outside ]; then
	/usr/local/sbin/fermctl-outside check
	BAD=$((BAD + $?))
fi
if [ -e /etc/fermctl/visitors.key ]; then
	/usr/local/sbin/fermctl-visitors check
	BAD=$((BAD + $?))
fi

echo
if [ "$BAD" = 0 ]; then echo "ALL PASS"; else echo "$BAD FAILED"; exit 1; fi
