# Installing FermPilot

From a box of parts to a beer that follows a programme. This page says what you need and in which order to go; each step has a sheet of its own in `docs/`, with every command, what you must see, and what to do if you do not.

How to use it afterwards: the [user guide](https://www.wild-brewing.com/tools/fermpilot/).

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/page-dark.webp">
  <img src="docs/images/page-light.webp" alt="FermPilot's page with its demo beer: the figures of this moment, and the temperature graph of three weeks" width="900">
</picture>

*The page, with the made-up readings of its demo. Step 1 below shows it on your own computer, before you buy anything.*

## How it fits together

<a href="https://www.wild-brewing.com/tools/fermpilot/#how-it-fits-together"><picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/parts-dark.webp">
  <img src="docs/images/parts-light.webp" alt="Drawing: the Inkbird switches the fridge and the heating mat and talks to the Raspberry Pi over Wi-Fi; your computer opens the Pi's page at home, or away through Tailscale; a copy for visitors goes to your web site" width="900">
</picture></a>

Each box is a device or a program, and each numbered line is a connection. A padlock marks an encrypted one. The [user guide](https://www.wild-brewing.com/tools/fermpilot/#how-it-fits-together) has the same drawing with every line explained, and
shows one part of it at a time.

## Before you decide

- **It works with one controller only: the Inkbird ITC-308-WIFI.** Another model, also the ITC-308 without Wi-Fi, will not do.
- **The ITC leaves the Inkbird app.** It can go back, but not be in both.
- **It was built and used on one set-up**: a Raspberry Pi 3 Model B with Raspberry Pi OS Lite 64-bit (Debian 13 "trixie"), a Windows laptop, a mini fridge and a heating mat, in the United Kingdom. The steps were done there from an
  empty card, in this order, while the program was being written. Nobody has done them on other hardware.
- **It switches mains equipment by way of the ITC.** If the Pi stops, the ITC goes on with the last values that it was given. After a temperature limit that can mean that one side, heating or cooling, stays held off. Read
  [If the Pi stops](https://www.wild-brewing.com/tools/fermpilot/temp-limits/#f-if-the-pi-stops) before you use one.
- **No warranty and no support**: [LICENSE](LICENSE), [NOTICE](NOTICE).

## What you need

| | |
|---|---|
| Controller | Inkbird ITC-308-WIFI, with its probe, and the fridge and the heater that it switches |
| Raspberry Pi | A Pi 3 Model B, its own supply (5.1 V, 2.5 A), a case, and a microSD card of 16 GB or more. The card will be erased |
| Network | A cable from the Pi to your router. The Pi's Wi-Fi is for the ITC alone |
| Computer | Windows 11 or 10, with Python 3.10 or later, Git for Windows, and Chrome or Edge |
| Phone | For pairing the ITC, with the app Smart Life |
| For the tests | A vessel of water, a jug of warm water, and a few hours without beer on the ITC |
| A password manager | You will make some passphrases and keys that you need again in a year |

Accounts: Smart Life, always. Tailscale, only to open the page away from home. Cloudflare with a domain of your own, only to show a beer on your web site. The free plans were enough.

## Get the files

In PowerShell:

    PS> mkdir -Force "$env:USERPROFILE\Brewing"
    PS> cd "$env:USERPROFILE\Brewing"
    PS> git clone --branch v1.0.1 https://github.com/2489/fermpilot.git fermentation-controller

**Keep that folder and that name**: every sheet uses them, so its lines work as they stand. With another folder, change the first `cd` of each step.

Outside the United Kingdom, change the country before you copy anything to the Pi: in `pi/setup.sh`, the line `do_wifi_country GB`. Radio rules differ.

Where a sheet says *the Hub*, it means your router; `192.168.0.1` is its usual address, and yours may differ.

## The order

Do one step after the other, and go on only when a sheet ends as it says. The *Results* tables in the sheets are the author's own.

Some sheets mention **[BrewCalc](https://www.wild-brewing.com/tools/brewcalc/)**, the author's brewing calculator: it runs in the browser, and can give FermPilot a beer's temperature plan and take its readings afterwards. You do not need it.

| Step | Sheet | What it gives you | Skip |
|---|---|---|---|
| 1 | [The page on the laptop](docs/page.md) | A look at FermPilot with made-up readings, before you buy or change anything | Sections 3 and 4, unless you use BrewCalc |
| 2 | [The Pi](docs/pi-setup.md) | A Pi that starts by itself, lets only you in, and has a Wi-Fi network for the ITC | |
| 3 | [The logger](docs/logger.md) | A reading every minute, still from a simulator, and proof that it survives power cuts | |
| 4 | [The page on the Pi](docs/access.md) | `https://fermenter.local`, for your laptop alone | |
| 5 | [Programmes](docs/programmes.md), sections 1 and 2 | A programme that runs on the simulator | In section 2 the installation, which is done. Sections 3 and 4 are about changes made on the way to this version |
| 6 | [The ITC, part 1](docs/bench.md) | The ITC paired, its key fetched, real readings. The Pi only reads, so beer may be on it | |
| 7 | [The ITC, part 2](docs/bench.md) | Proof that **your** ITC takes what the Pi writes. On water, never on beer | |

**Do not skip step 7.** What the data points of an ITC mean, and whether it keeps its compressor delay, was found out on one unit. The tests find it out on yours.

After step 7 a programme may run on beer: holds and ramps at once, temperature limits after 48 hours in which the ITC always answered (`docs/bench.md`, at the end of part 2).

### If you want them

| Sheet | What it gives you | Skip |
|---|---|---|
| [From outside](docs/outside.md) | The page away from home, through Tailscale. No port is opened on your router | Section 2: the files and the firewall are in place |
| [Visitors](docs/visitors.md) | What is fermenting, on your own web site. It needs a site at Cloudflare. The page that shows it is not part of this repository; what the site gets is said in `cloudflare/worker.js` | Section 2, the same |

## Then

- [Start a log](https://www.wild-brewing.com/tools/fermpilot/start-a-log/), and [make a programme](https://www.wild-brewing.com/tools/fermpilot/programmes/).
- [All commands](docs/commands.md): a new version, clearing readings, a dead card, a lost laptop, putting the Pi away between two beers.
