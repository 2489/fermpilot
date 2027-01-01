# Installing the logger, step by step

After this the Pi takes a sample every minute, by itself, for ever. Until the ITC is paired it logs the **simulator**: a made-up vessel, kept apart from the ITC's readings
later. The point is to prove the start-up, the restarts and the card before a brew depends on them.

**This touches neither the ITC nor the beer.** The ITC stays on the home Wi-Fi with the Inkbird app. You look with one command; the page comes with the next sheet, `access.md`.

You need: the Pi as `pi-setup.md` left it, on its cable, and about an hour, most of it waiting.

`PS>` marks a line for PowerShell on the laptop, `pi$` a line for the Pi. Type what comes after the mark.

## 1. Copy the files

    PS> cd "$env:USERPROFILE\Brewing\fermentation-controller"
    PS> scp -r fermctl tests tools pi requirements.txt fermenter:
    PS> ssh fermenter

## 2. Install

    pi$ sudo bash pi/install.sh

It names each step. It also installs nginx for the page, which stays closed until `access.md`. The longest is *Testing the new version on this Pi*: a row of dots, a few minutes, then **OK**. The tests include 21 days of samples with crashes, a power cut,
a wrong clock and a lost link, in simulated time. It ends with **DONE**.

If it says **STOPPED**, it also says why, and what to keep. Nothing is left half-installed; it can be run again.

## 3. Look

Wait two minutes, then:

    pi$ sudo fermctl-log

You should see something like this:

    Program   FermPilot 1.1.0
    Logging   Simulator, every 1 min
    Last      18.1 °C, set 18.0, cooling; 2026-12-29 10:42:07, 12 s ago
    Start     first sample 16.2 h after power-up; the Pi has been up 16.3 h
    Clock     right
    Database  0.1 MB, card has 24.1 GB free; nightly copies: 1, newest 2026-12-29
    Since     2026-12-29 10:40:07: 3 readings, 0 of them not at the first try; 100.00 % of the time covered
    Gaps      0

*Last* is never more than a minute or so old. Then:

    pi$ sudo fermctl-check

It ends with **ALL PASS**, now with eight or nine lines about the logger.

## 4. A crash

This kills the program without warning. The system must start it again.

    pi$ sudo systemctl kill -s KILL fermctl

Wait a minute, then `sudo fermctl-log`: *Last* is fresh again, and *Gaps* is still 0, because a few seconds are not a gap.

## 5. A hang

This freezes the program. The watchdog must notice within two minutes and restart it.

    pi$ sudo systemctl kill -s STOP fermctl

Wait **four minutes**, then `sudo fermctl-log`: *Last* is fresh, and there is one gap of two to three minutes, *program crashed or hung*.

## 6. A power cut

1. Pull the Pi's plug. Count to sixty. Put it back.
2. Wait three minutes, `ssh fermenter`, then `sudo fermctl-log`.

*Start* gives the first sample in less than 180 s after power-up. There is a new gap, *power cut, or the Pi hung*, and the older readings are all there.

## 7. A power cut with the internet down

The Pi has no clock of its own: it wakes up believing it is still the time of the power cut. Samples taken before the internet has set the clock must get their right time afterwards.

1. Pull the Pi's plug, **and its network cable**. Wait **five minutes**.
2. Put back the plug, **not the cable**. Wait **ten minutes**. You cannot connect in this time; it is sampling all the same.
3. Put back the cable. Wait three minutes, `ssh fermenter`, then `sudo fermctl-log`.

Two things to see:

- *Clock* says *right: set 10 min after power-up*, by how much it was moved (about as long as the power was off), and that about ten samples had waited for it.
- The new gap is **six or seven minutes** long, only the time without power, and not a quarter of an hour.

If *Clock* says *NOT SET YET*, wait a few minutes more. The samples are kept meanwhile.

Finish with `sudo fermctl-check`: **ALL PASS**.

## 8. Leave it

That is all. Leave the Pi where it will live, by the ITC. Look now and then with `sudo fermctl-log`; what matters is that *Gaps* never says *NOT EXPLAINED*.

## Results

| Check | Result | Date |
|---|---|---|
| 2. tests on the Pi OK, DONE | pass | 28/12/2026 |
| 3. a sample every minute; `fermctl-check` | pass | 28/12/2026 |
| 4. crash: back by itself, no gap | pass | 28/12/2026 |
| 5. hang: back by itself, one gap | pass | 28/12/2026 |
| 6. power cut: first sample after ... s | pass | 28/12/2026 |
| 7. no internet: samples got their time, gap of ... min | pass | 28/12/2026 |
| 8. after 2 days on the ITC: 9 gaps, none *NOT EXPLAINED* | pass | 31/12/2026 |

## Commands

| Command | What it does |
|---|---|
| `sudo fermctl-log` | how it goes, with the gaps of the last 7 days |
| `sudo fermctl-log gaps 21` | the same for 21 days |
| `sudo fermctl-log every 5` | a sample every 5 minutes (1 to 60); `every 1` is the normal. The same as on the page, under *Settings* |
| `sudo systemctl stop fermctl` | stop it, until `sudo systemctl start fermctl` or the next start of the Pi |
| `sudo journalctl -u fermctl -n 50 --no-pager` | what the program said last |

A new version is installed like the first: steps 1 and 2. The old one runs until the new one has passed its tests.

## What is kept, and where

Everything is in `/var/lib/fermctl` on the card: the database `fermctl.db`, and in `copies` one copy for each of the last seven nights. Samples that belong to no log go after 90 days (*Settings* on the page: 30 to 365); logs are made on
the page. A copy on the same card helps against a damaged file, **not against a dead card**: that needs the downloads, on the page too.

If the database is found damaged at a start, it is put aside as `damaged-...db`, never deleted, and the logger goes on from the last good copy.

## Later: from the simulator to the ITC

The sheet for this is part 1 of `bench.md`, step 6.

    pi$ sudo fermctl-log use itc

It takes the address and the key that the bench tests stored, and changes within a minute. From then on **stop the logger before any bench test**, because the ITC may take only one connection at a time:
`sudo systemctl stop fermctl`, and `start` afterwards. After a new pairing the key is another one: `key` of the bench script, then `use itc` and `sudo systemctl restart fermctl`.
Back to the simulator: `sudo fermctl-log use sim`.

A programme that runs is paused when the logger changes from one controller to the other.

## If something goes wrong

- **STOPPED: the clock is not set.** `timedatectl timesync-status` shows whether a time server answers. The cable, or the Hub.
- **STOPPED: the tests failed.** Keep the text from the first *FAIL* or *ERROR* on. The logger that ran before, if any, still runs.
- **`fermctl-check` fails right after a start.** Give it two minutes, and try again.
- **NOT EXPLAINED.** Note the times, and keep `sudo journalctl -u fermctl --since "2 days ago" --no-pager`.
