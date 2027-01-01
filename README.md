# FermPilot

A Raspberry Pi that logs an Inkbird ITC-308-WIFI and moves its set point to follow a temperature programme: ramps, holds, and limits that only guard one side. You run it from one web page, at home or away. The Inkbird keeps the
control: if the Pi stops, it goes on with the last values that it was given.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/page-dark.webp">
  <img src="docs/images/page-light.webp" alt="FermPilot's page with its demo beer: the figures of this moment, and the temperature graph of three weeks" width="900">
</picture>

*The page, with the made-up readings of its demo.* [See it on your own computer](#see-it-without-any-hardware), without any hardware.

- **[User guide](https://www.wild-brewing.com/tools/fermpilot/)**: what it is, with drawings, and how to use it.
- **[Installation guide](INSTALL.md)**: what you need, and every step from an empty card to the first programme.
- **[Commands](docs/commands.md)**: a new version, clearing readings, a dead card, a lost laptop, putting the Pi away.
- [Changes](CHANGELOG.md) · [Security](SECURITY.md) · [Licence: MIT-0](LICENSE) · [Notice](NOTICE)

**What state it is in.** It has run a beer through primary, with holds and ramps, and passed its fault tests on the same set-up with an empty fridge: crash, power cuts, lost Wi-Fi, a hand at the Inkbird, temperature limits. That is one Pi 3, one
ITC-308-WIFI and one brewer. It is a hobby project, finished for now: no support, and no promise of changes. No warranty; it switches mains equipment, so use it at your own risk.

## See it without any hardware

Python 3.10 or later, nothing to install. The page, with made-up readings:

    python -m fermctl.demo

The bench tests, on a simulated ITC:

    python -m fermctl.bench all --sim

## What is where

The programs and commands are called `fermctl`, from the time before the name. Numbers such as FC17, FC-229 or P5 in the comments point to the author's working notes (decisions, requirements, phases), which are not public.

| Folder | What |
|---|---|
| `fermctl/driver.py` | The link: raw Tuya data points, through `tinytuya` |
| `fermctl/itc.py` | The adapter: what the data points mean, and every guard on writing |
| `fermctl/limits.py` | Temp Limit High and Low, as a pure rule |
| `fermctl/programme.py` | Programmes as pure rules: what one may hold, where it stands, BrewCalc's plans as steps |
| `fermctl/runner.py` | The runner, in the logger's loop: once a minute, what the ITC should have, and one write if that is due |
| `fermctl/runs.py` | Programmes for the page: kept, imported, started, paused, skipped, stopped; and changes of the settings. It changes the database only |
| `fermctl/settings.py` | The settings of the page: their ranges, their defaults, and what holds now |
| `fermctl/sim.py` | A simulated ITC with vessel, fridge, mat and faults, behind the same interface as the link |
| `fermctl/bench.py` | Bench tests T1 to T6: [docs/bench.md](docs/bench.md) |
| `fermctl/key.py` | The ITC's id and key from your own Smart Life account, once, for the bench tests |
| `fermctl/service.py` | The logger's loop, run by systemd: sampling, nightly copy, watchdog |
| `fermctl/sampler.py` | One sample: ask, ask again, keep the answer or the lack of one |
| `fermctl/timekeeper.py` | UTC for readings taken before the Pi's clock was set |
| `fermctl/store.py` | The SQLite file: devices, samples, events, logs, copies, settings and their changes, deletion after 90 days |
| `fermctl/gaps.py`, `fermctl/logbook.py` | Where readings are missing and why; the command `fermctl-log` |
| `fermctl/logs.py` | Logs: details, notes, the graph's data, the CSV files, deletion |
| `fermctl/web.py` | The page's server and API, a process of its own; refuses requests from other sites |
| `fermctl/page/` | The page. `brewcalc.css` is copied from BrewCalc by `tools/brewcalc_style.py`; what is new is in `page.css`. The web site has copies of `graph.js` and `programme.js`: after a change to either, `python tools/site_copy.py ../wild-brewer` |
| `fermctl/systemd.py` | What both programs tell systemd: ready, alive |
| `fermctl/outside.py` | The access from outside: its state and off switch for the page, and what `fermctl-check` says of it |
| `fermctl/visitors.py`, `fermctl/send.py` | What visitors of the web site may see: the copy, made without a network, and its sending, without the database. Also the file of a beer that is racked: [docs/next-beer.md](docs/next-beer.md) |
| `cloudflare/worker.js` | The Worker that takes the copy and hands it out: [docs/visitors.md](docs/visitors.md) |
| `fermctl/demo.py` | The page on this computer with made-up readings: [docs/page.md](docs/page.md) |
| `pi/` | Files for the Pi: [docs/pi-setup.md](docs/pi-setup.md), [docs/logger.md](docs/logger.md), then the page: [docs/access.md](docs/access.md), then programmes: [docs/programmes.md](docs/programmes.md), then from outside: [docs/outside.md](docs/outside.md), then visitors: [docs/visitors.md](docs/visitors.md), then the author's record of the tests on his set-up: [docs/acceptance.md](docs/acceptance.md) |
| `pi/outside.sh`, `pi/fermctl-outside` | Tailscale on the Pi, and the command that switches it on and off |
| `pi/fermctl-visitors`, `pi/fermctl-visitors*.service`, `.timer` | The copy for visitors: the command, and the two programs with a wall between them |
| `pi/page-nginx.conf`, `pi/fermctl-page` | The page's door: HTTPS, client certificates, the list of devices |
| `tools/certs.py` | Makes the certificates, on the laptop |
| `tools/portscan.py` | Which ports of the Pi answer; with `--home`, whether the home shows anything new to the internet |
| `tools/soak.py` | Programmes and faults by dice, on the simulator: `python -m tools.soak`, after a change to the runner |
| `tests/` | `python -m unittest` |

The ITC's key, its address and the certificates live in `~/.fermctl` in the user's home folder, never in this one. On the Pi the logger has its
own copy of key and address in `/var/lib/fermctl`, beside the database.
