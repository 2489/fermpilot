# Setting up the Pi, step by step

From an empty card to a Pi that starts by itself, lets only you in, and has a small Wi-Fi network for the ITC alone. Written for the Raspberry Pi 3 Model B, Raspberry Pi
OS Lite (64-bit, Debian 13 "trixie") and a Windows laptop; checked against the sources at the end on 2026-12-28.

**This touches neither the ITC nor the beer.** The ITC stays on the home Wi-Fi with the Inkbird app until the bench tests.

You need: the Pi, its supply and case, the card (it will be erased), a card reader, a network cable to the Hub, the phone, and your password manager.

`PS>` marks a line for PowerShell on the laptop, `pi$` a line for the Pi. Type what comes after the mark. When the Pi asks for a password, it is the one of step 2; nothing
shows while you type it.

## 1. A key for the laptop

    PS> mkdir -Force "$env:USERPROFILE\.ssh"
    PS> ssh-keygen -t ed25519 -f "$env:USERPROFILE\.ssh\fermenter" -C fermenter

It asks for a passphrase, twice: choose one and save it in the password manager. You now have two files, `fermenter` (secret, stays on the laptop) and `fermenter.pub` (goes on the Pi).

## 2. Write the card

1. Install Raspberry Pi Imager from https://www.raspberrypi.com/software/ and start it with the card in the reader.
2. **Device**: Raspberry Pi 3. **OS**: Raspberry Pi OS (other), then **Raspberry Pi OS Lite (64-bit)**. **Storage**: the card. Check its size, so that it is not another drive.
3. **Customisation**, one page after the other:

   | Page | Enter |
   |---|---|
   | Hostname | `fermenter` |
   | Localisation | London, time zone Europe/London, keyboard gb |
   | User | `brewer`, and a new password. Save it in the password manager |
   | Wi-Fi | **nothing**: leave it empty and go on. The Pi is on the cable, and its radio is for the ITC |
   | Remote access | SSH on, **public key** and not password; browse to `fermenter.pub` in the `.ssh` folder of your user folder, and Add |
   | Raspberry Pi Connect | off |

4. **Write**, confirm, and wait until it has verified the card.

## 3. First start

Card into the Pi, cable from the Pi to the Hub, power last. Give it five minutes: the first start is the slowest.

## 4. Connect

Give the Pi a short name on the laptop. Paste all seven lines into PowerShell at once (they have no mark, so take them as they are):

```
@"
Host fermenter
  HostName fermenter.local
  User brewer
  IdentityFile ~/.ssh/fermenter
  IdentitiesOnly yes
"@ | Add-Content "$env:USERPROFILE\.ssh\config"
```

Then:

    PS> ssh fermenter

Answer `yes` to the question about the fingerprint, then give the passphrase of step 1. You should see `brewer@fermenter:~ $`.

*Could not resolve hostname*: look up the Pi's address on the Hub's page (http://192.168.0.1, connected devices), and put it in place of `fermenter.local` in the file
`.ssh\config`.

## 5. Update, and restart

    pi$ sudo apt update && sudo apt full-upgrade -y
    pi$ sudo reboot

The connection closes. Wait two minutes.

## 6. Run the set-up

Copy the files, from the laptop:

    PS> cd "$env:USERPROFILE\Brewing\fermentation-controller"
    PS> scp -r pi fermenter:
    PS> ssh fermenter

and on the Pi:

    pi$ sudo bash pi/setup.sh

It names each step and ends with **DONE**. It does this: SSH by key only; security updates by themselves; time from the internet; the Wi-Fi
network `fermenter-itc`; and the firewall's files, not yet switched on. If it says **STOPPED**, it also says why; it can be run again.

## 7. Switch the firewall on

A mistake here would lock you out, so it goes on for five minutes first.

    pi$ sudo fermctl-net firewall try

Leave this window open. Open a **second** PowerShell window:

    PS> ssh fermenter

- It connects: go back to the first window and type `sudo fermctl-net firewall keep`.
- It does not: do nothing. After five minutes the firewall is gone. Stop here and note what you saw.

## 8. Try the ITC's network with the phone

    pi$ sudo nmcli device wifi show-password ifname wlan0

It shows the network's name, its password and a QR code. Save the password in the password manager: you type it once more when the ITC is paired. Then, with **mobile data off**:

1. Scan the QR code with the phone and join `fermenter-itc`.
2. Open a web site: it **opens**.
3. Open http://192.168.0.1, the Hub: it does **not** open. That is the point: this network cannot see the home.
4. On the Pi: `sudo fermctl-net itc-internet off`. Open another web site: it does **not** open.
5. On the Pi: `sudo fermctl-net itc-internet on`. Web sites open again.
6. Put the phone back on the home Wi-Fi, and mobile data on.

## 9. Check everything

    pi$ sudo reboot

Wait two minutes, connect again, and:

    pi$ sudo fermctl-check

It ends with **ALL PASS**. From the laptop, two checks from outside; the second takes a few minutes:

    PS> ssh -o PubkeyAuthentication=no fermenter
    PS> py tools\portscan.py fermenter.local

The first must say *Permission denied (publickey)*. The second must end with **PASS**, with only 22 open: 443 comes with the page (`access.md`).

## 10. Two rough tests

**The power.** Pull the Pi's plug, count to ten, put it back, start a stopwatch. `ssh fermenter` must work within three minutes, with nobody touching the Pi.

**A hang.** This freezes the system on purpose; the watchdog must restart it. The second line stops the
system from restarting itself, so that only the watchdog can; it is forgotten at the next start.

    pi$ sync
    pi$ sudo sysctl kernel.panic=0
    pi$ echo c | sudo tee /proc/sysrq-trigger

The window freezes: close it. `ssh fermenter` must work again within three minutes. Then `sudo fermctl-check` once more.

## Results

| Check | Result | Date |
|---|---|---|
| 7. second window connects, firewall kept | pass | 28/12/26 |
| 8. phone: internet yes, Hub no, switch works | pass | 28/12/26 |
| 9. `fermctl-check` | pass | 28/12/26 |
| 9. without the key: refused | pass | 28/12/26 |
| 9. port scan | pass | 28/12/26 |
| 10. power cut: seconds until SSH | pass | 28/12/26 |
| 10. hang: comes back by itself | pass | 28/12/26 |

## If something goes wrong

- **The ITC's network does not start** (*802.1X supplicant took too long*). Known on the Pi 3 with this system; the set-up already carries the cure (`pmf disable`). If it still
  fails: `sudo journalctl -b -u NetworkManager -u wpa_supplicant --no-pager | tail -80` and keep the output. A USB Wi-Fi stick would be the way out.
- **The phone sees the network but is refused.** The same command, the same day.
- **Locked out.** With the firewall on trial: unplug the Pi and plug it in again. With the firewall kept: write the card again from step 2; nothing on it is precious yet.
- **`fermctl-check` says power or heat.** The supply or its cable is too weak: a Pi 3 wants 5.1 V and 2.5 A.

## Later, now and then

The security updates come by themselves, the kernel and firmware do not. Between two brews: step 5, then `sudo fermctl-check`.

## Sources (read 2026-12-28)

- Imager's pages and fields: https://www.raspberrypi.com/documentation/computers/imager.html and
  https://www.raspberrypi.com/documentation/computers/getting-started.html . The documentation does not say how the Wi-Fi page is skipped.
- System of 2026-12-24, trixie: https://www.raspberrypi.com/software/operating-systems/
- Wi-Fi network of the Pi 3 under trixie: https://learn.adafruit.com/using-a-raspberry-pi-as-a-router/wifi-access-point and
  https://github.com/balena-os/meta-balena/issues/3982
- Watchdog, on by default in this system: https://pysselilivet.blogspot.com/2021/10/raspberry-pi-watchdog-made-simple.html
- Security updates, `trixie-security`: https://openfoodfacts.github.io/openfoodfacts-infrastructure/reports/2026-10-15-unattended-upgrades-security-origin/
