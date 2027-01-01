# Changes

## 1.1.0

The ITC has two alarms of its own, AL and AH: it beeps when the beer is at or beyond them. FermPilot now knows them. It reads them and never writes them, so they stay a warning that works without the Pi.

- *ITC alarms*, a new figure at the top, shows the two temperatures, and says in red when the ITC beeps. `sudo fermctl-log` shows them too.
- Before a programme starts or is changed, the page asks if one of its steps may take the beer to an alarm. It names the step, the temperature and the alarm. If the set point would also move by more than 5 °C at once, both are in one question.
- A running programme that may come to an alarm says so in its card.
- The picture of the page is now on the front page of the repository.

Tried in the demo only so far, not on a real ITC: section 5 of `docs/programmes.md` has the steps.

The database is the same as in 1.0.0, and nothing else has changed.

## 1.0.1

- The top bar shows the version beside the name.
- The installation guide begins with a picture of the page, and a drawing of how the parts fit together.

The database is the same as in 1.0.0. Nothing else has changed: a Pi that runs 1.0.0 can wait for its next update.

## 1.0.0

The first public version. Until now it was called *the fermentation controller*, version 0.1.0; its programs and commands are still named `fermctl`.

What it does:

- Logs an Inkbird ITC-308-WIFI every minute on a Raspberry Pi, and explains every gap.
- Follows a temperature programme of ramps, holds and temperature limits, which can be changed while it runs.
- Has a page of its own, at home and, if you want, from outside, for the devices that you let in.
- Can show a beer to the visitors of a web site, without letting anybody reach the Pi.
- Works with BrewCalc: takes its temperature plans, and gives it the readings.

New since 0.1.0:

- The page is called FermPilot, and *Logger* says which version runs. So does `sudo fermctl-log`.
- An alarm names what it asked for and what it read back in words: *set point*, *heating difference*, *cooling difference*.
- The figures at the top no longer run into each other in a narrow window.
- With a step that ends, the *Programme* card says that it is the programme that goes on, not the step.
- An installation guide, a sheet with all the commands, and a licence.

The database is the same as in 0.1.0: a Pi that runs it is updated as usual ([docs/commands.md](docs/commands.md), section 2).
