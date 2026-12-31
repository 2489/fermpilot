# Bench tests on the real ITC, step by step

What the data points of an ITC mean, and how it takes what is written to it, differs from unit to unit. These tests find it out on yours. **Do them before any programme runs on beer.**

| Test | What it shows | Pass |
|---|---|---|
| T1 | The key, and the list of data points | Both known |
| T2 | Readings once a minute for an hour | None lost; the same as the display |
| T3 | Which value is which: HD, CD, delay, alarms | Known. The two differences are not written before that |
| T4 | The set point written, with Smart Life closed and open | The display follows |
| T5 | Whether a write starts an output at once, whether the compressor delay is kept, a Temp Limit High | Known |
| T6 | A power cut of the ITC, and of its Wi-Fi | The values are kept, and it answers again by itself |
| T7, T8 | A power cut without internet; 48 hours without error 914 | It answers |

They come in two parts:

- **Part 1, with beer on the ITC**: pairing, the key, T1 to T3, then the logger. The Pi only reads. An evening of about two and a half hours, one of them waiting; then it logs for a week.
- **Part 2, with water**: T4 to T6, where the Pi writes for the first time. Another evening, about an hour and a half, with the beer on another controller.

**Do not start a programme on the page before T4 to T6 of part 2 have passed.** After part 1 the page would let you.

Everything runs on the Pi. `PS>` marks a line for PowerShell on the laptop, `pi$` a line for the Pi, in the folder where `ssh fermenter` puts you.

---

# Part 1: reading, with beer on the ITC

The ITC goes on controlling the fridge and the mat all the time: pairing concerns its Wi-Fi only (that is what the manual says; check it in step 3).

## 1. Before you begin

1. In the Inkbird app, **export the history**, up to now. Removing or pairing the ITC again may erase it.
2. At the ITC's buttons, write down all its values:

| TS set point | HD heating difference | CD cooling difference | PT delay | AH high alarm | AL low alarm | CA correction |
|---|---|---|---|---|---|---|
| | | | | | | |

3. On the page: *Stop…* a programme that still runs on the simulator.
4. On the phone: install **Smart Life** and make an account, with United Kingdom as the country.

## 2. The files and the Python for the tests

    PS> cd "$env:USERPROFILE\Brewing\fermentation-controller"
    PS> scp -r fermctl requirements.txt requirements-key.txt fermenter:
    PS> ssh fermenter
    pi$ python3 -m venv ~/venv
    pi$ ~/venv/bin/pip install -r requirements.txt -r requirements-key.txt
    pi$ ~/venv/bin/python -m fermctl.bench all --sim

The last line rehearses every test in a few seconds and ends with *T6 power and Wi-Fi: PASS*.

## 3. Pair the ITC on the Pi's network

    pi$ sudo fermctl-net status
    pi$ sudo nmcli device wifi show-password ifname wlan0

The first must say *ITC internet: on*. The second shows the QR code of the network `fermenter-itc`.

1. Phone: **mobile data off**, then join `fermenter-itc`.
2. ITC: hold the **up arrow** for two to five seconds, until the Wi-Fi symbol flashes fast. **Never hold the down arrow while you plug the ITC in: that sets it back to factory values.**
3. Phone, Smart Life: *+*, *Add Device*. If it does not find the ITC by itself, choose a Wi-Fi thermostat by hand. Network `fermenter-itc`, with its password.
4. If it does not connect: a short press of the up arrow changes to the other way of pairing (AP mode); follow what the app says for a light that flashes slowly.
5. **At the ITC, compare all values with the table above.** Put back what is different, the set point first.
6. In Smart Life the ITC shows the same temperature as its display.

If it cannot be paired after half an hour, stop: pair it again with the Inkbird app, and nothing is lost.

## 4. The key

    pi$ ~/venv/bin/python -m fermctl.bench key

It asks for your **user code**: Smart Life, *Me*, the gear, *Account and Security*, *User Code*. Then it shows a QR code. In Smart Life: *+*, *Scan*, and confirm at once. It is Tuya's own sign-in; the program
asks for your list of devices, takes id and key of the ITC, and signs out. The key is saved in `~/.fermctl/itc.json` on the Pi and never shown.

- The code does not fit in the window: make the window bigger or the letters smaller (Ctrl and the mouse wheel), and run it again.
- *NO ADDRESS*: `~/venv/bin/python -m fermctl.bench find`, then `... bench setup`; type the address, and Enter for all the rest.
- It does not work at all: see *The key by another way*, below.

## 5. T1 to T3

**Close Smart Life** first (swipe it away). Then, one after the other:

    pi$ ~/venv/bin/python -m fermctl.bench t1
    pi$ ~/venv/bin/python -m fermctl.bench t2
    pi$ ~/venv/bin/python -m fermctl.bench t3

- **T1** lists the data points. Error 914 here means a wrong key or protocol: try `... bench setup` with protocol 3.3, 3.5.
- **T2** asks what the display shows, then reads once a minute for an hour. Leave the window open.
- **T3** asks you to change HD, CD, PT, AH and AL at the ITC, one at a time, and then to set them back. A few minutes with other values do the beer no harm. At the end **compare with your table again**.

All three must say **PASS**. If T1 or T2 does not, go no further. If only T3 fails, step 6 is still safe: reading does not depend on it.

## 6. The logger on the real ITC

    pi$ sudo fermctl-log use itc

Wait five minutes, then:

    pi$ sudo fermctl-log

*Logging* says *ITC-308-WIFI*, and *Last* the temperature on the display. On the page the word *simulator* is gone. There, *New log…*: a name such as *Pale ale, primary*, from now.
The readings before are in the Inkbird app's export; BrewCalc takes both files.

From now on leave Smart Life closed. **Before any other bench test, stop the logger**: `sudo systemctl stop fermctl`, and `start` afterwards.

## 7. The days after

| When | Do | Good |
|---|---|---|
| Next day | `sudo fermctl-log` | No gap *NOT EXPLAINED*. *Since*: hardly any reading *not at the first try* |
| 48 h after the ITC last lost its power (part 2 cuts it) | The same. This is T8 | No gap with *914* |
| Then, for 24 h | `sudo fermctl-net itc-internet off`; a day later `... on` | It goes on reading: first half of T7. If it stops, `on` again at once and note the time |
| After 7 days | `sudo fermctl-log gaps 8` | Nothing *NOT EXPLAINED* |

- **Many readings not at the first try**, more than about one in ten: the ITC closes the connection between two readings. Change to a new one each time:

      pi$ ~/venv/bin/python -m fermctl.bench setup --reconnect

  with Enter at every question, then `sudo fermctl-log use itc` and `sudo systemctl restart fermctl`.
- **A gap with 914, and no readings since**: unplug the ITC, count to ten, plug it in, and compare its values with the table. Note the time; then change the way of connecting as above.
- **To go back**: `sudo fermctl-log use sim`, and pair the ITC with the Inkbird app. That makes a new key, so step 4 has to be done again later.

## Results of part 1

| Check | Result | Date |
|---|---|---|
| 3. paired; values kept? which were not | pass | 29/12/2026 |
| 4. key: did `bench key` work? | pass | 29/12/2026 |
| 5. T1, protocol | pass | 29/12/2026 |
| 5. T2, lost readings | one open connection: 30 of 60 lost, every second one; a new connection each time: 0 lost in 10 min, pass | 29/12/2026 |
| 5. T3, which data point is which | pass | 29/12/2026 |
| 6. logger on the ITC, from (time) | pass | 29/12/2026 |
| 7. after 1 day: readings, not at the first try | pass | 30/12/2026 |
| 7. 48 h since the last power cut: 914? | pass | 31/12/2026 |
| 7. 24 h without internet | will not do | n/a |
| 7. after 7 days: gaps not explained | not waited for: closed after two days, every gap explained | 31/12/2026 |

---

# Part 2: writing, with water

You need a vessel of water **within 5 °C of the ITC's set point** (else the program refuses to go there: for 23 °C, water of 19 to 26 °C), a jug of warm water, and about an hour and a half. **No beer on this ITC**: the script asks for the word WATER before it writes, puts the old values back at
the end, also after an error or Ctrl-C, and says which to set by hand if it cannot.

## 8. Take the beer off

1. Put the fridge, the mat and a probe on the fermenter on your **other controller**, with the same set point. Wait until it shows the right temperature.
   Without another controller: leave the beer in the closed fridge, with everything else ready before you unplug, and keep it to about an hour. A strong fermentation adds perhaps 0.2 to 0.3 °C an hour.
2. The ITC's probe goes into the water. **Nothing is plugged into the ITC's two sockets**, or a lamp in each: a test may switch the cooling socket off and on within seconds, which harms a compressor.
3. Stop the logger: `sudo systemctl stop fermctl`. The log of the beer gets a gap, *stopped*.

## 9. T4 to T6

    pi$ ~/venv/bin/python -m fermctl.bench t4
    pi$ ~/venv/bin/python -m fermctl.bench t5
    pi$ ~/venv/bin/python -m fermctl.bench t6

- **T4** writes the set point, with Smart Life closed and then open.
- **T5** looks whether a write starts an output at once, whether the compressor delay is kept, and holds a Temp Limit High while you warm the water slowly.
- **T6** has you cut the power of the **ITC, not of the Pi**, then its Wi-Fi: for that have a second window open on the Pi.

If something stopped half-way: `~/venv/bin/python -m fermctl.bench restore` puts the old values back.

## 10. The beer back on

1. At the ITC, compare all values with the table of step 1.
2. Fridge, mat and probe back on the ITC. Compressor off for a few minutes first.
3. `sudo systemctl start fermctl`, and after two minutes `sudo fermctl-log`.
4. Second half of T7, once: `sudo fermctl-net itc-internet off`, unplug the ITC for ten seconds, plug it in, wait ten minutes. Does `sudo fermctl-log` show readings again? Then `... on`.

## Results of part 2

| Check | Result | Date |
|---|---|---|
| 9. T4 | pass | 29/12/2026 |
| 9. T5: special mode? delay kept? | pass. A write starts an output at once, within 7 s; the delay is SKIPPED (fridge on again 5 s after it stopped, 2 min set) | 29/12/2026 |
| 9. T6: values kept? | pass | 29/12/2026 |
| 10. T7: answers after a power cut without internet | pass | 29/12/2026 |

**The first programme on beer**: when T4, T5 and T6 say PASS, holds and ramps may start at once, whatever T5 says of the compressor delay: the Pi keeps a rest of the fridge itself, 5 min unless changed
(*The fridge rests for at least*, in *Settings*). Temperature limits wait until 48 h have passed without error 914. If one of the three fails, no programme on beer: the logger alone does no harm.

The report is `bench-results/report.md` on the Pi.

---

## The key by another way

Step 4 signs in with the app registration that Home Assistant uses with Tuya, because Tuya gives none to a program like this. It is public, but it is not ours, and Tuya can close it to others at any time. Then, or if you would rather not use it:

`python -m tinytuya wizard`, from the library already in use. It needs a free Tuya developer account linked to Smart Life by a QR code, and shows the key on the screen. Then `... bench setup` with the four values.

## Sources (read 2026-12-29)

- Pairing and buttons: https://www.manualslib.com/manual/2231067/Inkbird-Itc-308-Wifi.html , https://community.inkbird.com/t/itc-308-wifi-connection-problems/166101
- The ITC-308-WIFI in Smart Life, paired without removing it from Inkbird's app first: https://community.home-assistant.io/t/inkbird-help-integrate/146376?page=2
- Tuya's library: https://github.com/tuya/tuya-device-sharing-sdk , version 0.2.15; the same sign-in in another program: https://github.com/vineetchoudhary/tuya-local-key , read and not used
