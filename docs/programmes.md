# Programmes, step by step

A programme moves the ITC's set point by the clock: ramps, holds and Temp Limits, in any order. This sheet shows it on the laptop first, then puts it on the Pi, where
it runs on the **simulator** until the bench tests of `bench.md` are done. **It touches neither the ITC nor the beer.**

`PS>` marks a line for PowerShell on the laptop, `pi$` a line for the Pi. Type what comes after the mark.

## 1. On the laptop (15 min)

    PS> cd "$env:USERPROFILE\Brewing\fermentation-controller"
    PS> python -m fermctl.demo

The page opens with a programme at work: *Demo saison, primary*, six steps, now in the last. In the graph the programme is the dashed purple line, a limit the dotted one.

| Do | You should see |
|---|---|
| Look at the graph in *Programme* | A dotted line where each step begins, with the step's number over it, as in the table below. Under the graph the time and date, or the days and their dates when it is long |
| Press *Steps that are over*, then point at a step | They unfold, and its line and number stand out in the graph |
| In *Programme*, press *Written to the ITC* | Every set point that was sent, and that the ITC took it |
| *Stop…*, *Stop it* | *Programme: none* at the top. The set point stays at 15.0 |
| *New*, then a first step *Ramp* to 23 °C for 36 h, starting at 20, and *+ step*, *Hold* 23 °C for 204 h. With BrewCalc: *From BrewCalc…*, and the `design.yaml` of a brew | A ramp of a day and a half, then the hold |
| *+ step*, choose *Temp Limit High*, type 24 | A third step from day 10, *until stopped*, shaded where the beer is left alone |
| *Start…*, then *Start* | It is saved and runs. Within some seconds *Written to the ITC* has the first set point, 20.0 |
| On the line of step 3, *go to it…*, *Go to it* | The limit begins. The set point is now the beer's own temperature, heating 15 °C below it, cooling at 24.3 |
| *Change…*, then for step 3 choose *Ramp*, 20 °C, 24 h | The old curve faint behind the new one; the step is cut at now. *for* and *until* go together: type in either |
| *+ step*, and choose *Cold crash* | A Temp Limit High at 2 °C, until stopped: the fridge runs on, the mat never starts |
| *Apply* | It asks about the crash, more than 5 °C at once. Then the limit is over and the ramp begins where the beer is |
| *Change…*, choose *Temp Limit High*, 24 °C, hours blank, remove the later steps with ×, *Apply* | Back in the limit |
| *Pause* | In amber: the ITC heats and cools only at those two temperatures, as the limit left it |
| *Resume…* | Two ways to go on, and where each one leads. *Cancel* |
| *Stop…*, *Stop it*, then *Back to full control…*, *Do it* | The amber line goes within a minute: the ITC holds the beer where it is |
| Make a programme with one hold at 4 °C, *Start…*, *Start* | It asks first, because the set point would move by more than 5 °C at once |

Ctrl+C in the PowerShell window ends the demo.

## 2. On the Pi (30 min, most of it waiting)

    PS> cd "$env:USERPROFILE\Brewing\fermentation-controller"
    PS> scp -r fermctl tests tools pi requirements.txt fermenter:
    PS> ssh fermenter
    pi$ sudo bash pi/install.sh

The tests take about twice as long as the last time. It ends with **DONE**. The readings and logs that are there stay. Then open `https://fermenter.local`.

1. Make the programme of section 1 again, and start it. Leave it for three or four hours: *Written to the ITC* gets a line for each 0.1 °C, about every 72 min, and never
   two within 30 min. Then *Stop…*.
2. **A power cut in the middle of a step.** Make a programme of two holds: 18 °C for 1 h, then 20 °C, hours blank. Start it.
3. After about 45 min pull the Pi's plug. Put it back **half an hour later**, when the second hold has begun without the Pi. Wait three minutes and open the page.
4. The programme runs again by itself, in step 2. In amber: it catches up at 0.5 °C an hour at most. The set point is still 18 and gets to 20 in about four hours, not at once.
5. `sudo fermctl-log` has a line *Programme*, and `sudo fermctl-check` still ends with **ALL PASS**.
6. *Stop…* when you have seen enough, or leave it.

*Sections 3 and 4 came with later versions. In a new installation they are there from the start: the tables for the demo are worth a look, the installations and the ways back are not for you.*

## 3. The settings (new version, 2026-12-29)

At the foot of the page, *settings…* opens the values that the program works with: unit, range, the value now, a new one, the default. **The Pi refuses what is out of its range**, whoever asks, and keeps every
change with its old value, new value and date. A change holds within a minute, for a running programme too.

On the laptop first, `python -m fermctl.demo` as in step 1:

| Do | You should see |
|---|---|
| *settings…*, and type 3 at *Catch up at* | A red box, *fix 1*, and *Save* cannot be pressed: the range is 0.1 to 2 |
| 1 instead, *Save* | *1 not at the default*, and a line under *Changes*: 0.5, 1, and when |
| *Lowest set point* 16, *Save* | It asks: the programme that runs holds 15 °C, and 16 would be taken instead. *Change it* |
| Wait a minute, look at the top | Set point 16.0 |
| *reset* on both lines, *Save*, *Change it* if it asks | *all at their defaults*. *Changes* keeps every line. The set point goes back to 15.0 within a minute, or after the fridge's rest if it has just stopped |

On the Pi, **right before**:

1. On the page, *Download everything*: a copy of all readings, off the card.
2. `pi$ sudo fermctl-log`, and keep what it says.

The installation (the same as step 2 of `outside.md`, which is then done too). The logger goes on reading the ITC while the new version is tested; then it starts anew and misses a reading at most:

    PS> cd "$env:USERPROFILE\Brewing\fermentation-controller"
    PS> scp -r fermctl tests tools pi requirements.txt fermenter:
    PS> ssh fermenter
    pi$ sudo bash pi/install.sh

It ends with **DONE**. If it says that **the firewall has new rules**, try and keep them now, as step 2 of `outside.md` says: untried, they would come into force by themselves at the next start of the Pi.
Then:

3. `pi$ sudo fermctl-log`: a new reading, no gap *NOT EXPLAINED*. `pi$ sudo fermctl-check`: **ALL PASS** (give it two minutes).
4. On the page, *settings…*: *all at their defaults*. *Cold crash* 3, *Save*; *reset*, *Save*: two lines under *Changes*. None of this writes to the ITC.

**Going back to the version before**, if the new one does not do. It loses no reading, only the settings and their changes. Only while the version before is still the last but one, so not after a second installation. These lines were for the
first version with settings; for the one with two differences see section 4:

    pi$ sudo systemctl stop fermctl fermctl-page
    pi$ sudo runuser -u fermctl -- /opt/fermctl/venv/bin/python -c "import sqlite3; sqlite3.connect('/var/lib/fermctl/fermctl.db').executescript('DROP TABLE setting_change; ALTER TABLE run DROP COLUMN slow_c_h; ALTER TABLE device DROP COLUMN narrow_c; PRAGMA user_version=3;')"
    pi$ sudo mv /opt/fermctl/app /opt/fermctl/newer
    pi$ sudo mv /opt/fermctl/old /opt/fermctl/app
    pi$ sudo systemctl start fermctl fermctl-page

## 4. Two differences, and no waiting (new version, 2026-12-29)

*Heating difference* and *Cooling difference* are now two settings, each 0.3 to 2 °C, 0.3 unless changed. A Temp Limit High goes by the cooling one, a Temp Limit Low by the heating one. Only the one that you
change goes to the ITC. What you had set for both before holds for each, and nothing is written because of the new version. And a band that you change moves the set point of a running programme at once, whatever its interval.

**What you press goes out within seconds**: *Change…*, and the two differences, with or without a programme. Only the fridge's rest can hold it, and then the page says what is not written yet and why.

In the demo:

| Do | You should see |
|---|---|
| *Cooling difference* 0.8, *Save*, wait a minute | At the top: *heats at 14.7, cools at 15.8* |
| *Heating difference* 0.5, *Save*, wait a minute | *heats at 14.5, cools at 15.8* |
| *Lowest set point* 16, *Save*, *Change it*; a minute later *reset*, *Save* | Set point 16.0, then 15.0 again within a minute, or after the fridge's rest of 5 min if it has just stopped |
| *Change…*, the present hold to 15.1, *Apply*; then back to 15.0 the same way | Set point 15.1, then 15.0, each within a minute. If one has to wait, *Not written yet* says for what |
| *Stop…*, *Stop it*, then *Heating difference* 0.4, *Save* | *heats at 14.6* within a minute, though no programme runs |

On the Pi: *Download everything* and `sudo fermctl-log` first, then the installation as in section 3, then `sudo fermctl-log` and `sudo fermctl-check`. A programme that runs goes on by itself.

**Going back to the version before**, not after a second installation. It knows one difference only and takes the heating one for both:

    pi$ sudo systemctl stop fermctl fermctl-page
    pi$ sudo runuser -u fermctl -- /opt/fermctl/venv/bin/python -c "import sqlite3; sqlite3.connect('/var/lib/fermctl/fermctl.db').executescript('''DELETE FROM setting_change WHERE key = 'cool_diff_c'; UPDATE setting_change SET key = 'narrow_c' WHERE key = 'heat_diff_c'; ALTER TABLE device DROP COLUMN cool_diff_c; ALTER TABLE device RENAME COLUMN heat_diff_c TO narrow_c; PRAGMA user_version=4;''')"
    pi$ sudo mv /opt/fermctl/app /opt/fermctl/newer
    pi$ sudo mv /opt/fermctl/old /opt/fermctl/app
    pi$ sudo systemctl start fermctl fermctl-page

## 5. The ITC's own alarms (1.1.0)

The ITC beeps when the beer is at **AL** or below, and at **AH** or above. Any of its buttons silences it; it goes on heating and cooling. FermPilot reads the two with every sample and shows them, and it cannot change them: that is done at the ITC.
An ITC from the factory has -40 and 100 °C, and then never beeps.

In the demo:

| Do | You should see |
|---|---|
| Look at the top | *ITC alarms*: *-40 to 100* |
| Make a programme with a hold at 15 °C and start it | No word about an alarm |

On the Pi, with no beer that matters, after a new version (`commands.md`, section 2). Note AL and AH before you begin:

| Do | You should see |
|---|---|
| Compare *ITC alarms* with AL and AH at the ITC | The same two |
| Set AL at the ITC to 1 °C **below** the present temperature, wait two minutes | The new AL on the page. The ITC is quiet |
| Make a programme with a hold 2 °C below the present temperature, *Start…*, *Start* | *The ITC would beep*, with the step and AL. **Cancel** |
| Set AL to 1 °C **above** the present temperature, wait two minutes | The ITC beeps. On the page the figure is red, *it beeps: … °C is too low* |
| Set AL and AH back to what they were | The old two on the page, no beep |

## Results

| Check | Result | Date |
|---|---|---|
| 1. the demo, every line of the table | Pass | 29/12/2026 |
| 1. *Change…*: a ramp on the spot, and a cold crash | Pass | 29/12/2026 |
| 1. the page beside BrewCalc: does the *Programme* card pass for a part of it? | Pass | 29/12/2026 |
| 2. DONE, and `fermctl-check` | Pass | 29/12/2026 |
| 2. writes at least 30 min apart | Pass | 29/12/2026 |
| 2. power cut: on again by itself, slowly | Pass | 29/12/2026 |
| 3. the demo, every line of the table | Pass | 29/12/2026 |
| 3. the *Settings* card beside BrewCalc's constants, both palettes | Pass | 29/12/2026 |
| 3. Pi: DONE, and `fermctl-check` | Pass | 29/12/2026 |
| 3. Pi: `fermctl-log` before and after: no gap *NOT EXPLAINED* | Pass | 29/12/2026 |
| 3. Pi: a change and a reset, two lines under *Changes* | Pass | 29/12/2026 |
| 4. the demo, every line of the table | Pass | 29/12/2026 |
| 4. Pi: DONE, and `fermctl-check` | Pass | 29/12/2026 |
| 4. Pi: `fermctl-log` before and after: no gap *NOT EXPLAINED* | Pass | 29/12/2026 |
| 4. Pi: on the bock, 23.1 and back to 23.0 with *Change…*, each on the ITC's display within a minute | Pass | 29/12/2026 |
| 4. Pi: both differences on the *Settings* card, nothing written by the installation | Pass | 29/12/2026 |
| 5. the demo, every line of the table | | |
| 5. Pi: AL and AH on the page as at the ITC, and after a change there | | |
| 5. Pi: the question before a start that meets AL | | |
| 5. Pi: red, and the ITC beeps | | |

## What it does, and what it does not

- **Ramp**: to a temperature, evenly, over so many hours. The first one starts from the temperature you give, or from the beer's; one after a limit always from the beer's.
- **Hold**: at a temperature. Heats and cools.
- **Temp Limit High**: cools at the limit, never heats. **Temp Limit Low**: heats at the limit, never cools. A limit never brings the beer to its value.
- Everything goes **by the clock**. It never waits for the beer.
- **The ITC keeps the control.** If the Pi stops, the ITC goes on with the last set point it was given; in a limit, with the limit's settings.
- **Change the set point at the ITC**, and the programme pauses within two minutes. Your value stays. The same goes for the two differences while it is in a limit.
- **Pause, stop, and the end** leave the ITC as it is. After a limit that means that one side is held off: the page says so, with *Back to full control…*.
- **After a power cut**, or when the ITC did not answer for more than 15 minutes, it goes back to where it should be at 0.5 °C an hour at most, never by a jump, and not before the Pi's clock is right.
- **The fridge rests for 5 min** after it has stopped (a setting, 3 to 15): the ITC does not keep its own compressor delay when a set point is written. A write that could start the fridge sooner waits, and
  the page says so: *Not written yet*, and why. It is sent when the rest is over. A fridge that runs may go on, and what warms does not wait. After a time without readings the rest counts from the next one.
- **The small steps of a ramp** wait also when the beer is so near that they would start the wrong side, the fridge on the way up or the mat on the way down, unless that side runs already. The page says so too.
- **What you press happens at once**, but for the fridge's rest. More than 5 °C at once it asks about first. If such a step turns up that could not be known at the start, it pauses and waits for your yes.
- Set points outside 1 to 35 °C are refused, whoever asks.
- **The ITC's own alarms**, AL and AH, are read and never written. A start or a change that may take the beer to one of them is asked about first.
- **These figures are settings**: 1 and 35 °C, 5 °C at once, 5 minutes of rest, 15 minutes, 0.5 °C an hour, three writes, 0.3 °C, 2 °C for a cold crash. This sheet gives the defaults. A narrower band holds the steps outside it at its edge; a
  smaller jump asks about the steps to come. A new heating or cooling difference goes to the ITC once, by itself and at once, also when no programme runs (after a limit only with *Back to full control…*); one that you set at the ITC is left alone after that.
- A ramp, and catching up, never go by more than the jump at once: if waiting for the interval would make it more, the write comes sooner.
- **A programme can be changed while it runs**, with *Change…*: the present step and all that follows, by hours or by an end. Changing only what comes later writes nothing to the ITC. Another
  temperature or kind for the present step, or another length of a present ramp, cuts it there, and the new one goes on from the present set point: no jump.
- **Cold crash** is a Temp Limit High at 2 °C, further than the fridge gets, so the fridge simply runs on. Before bench test T3 it is a hold at 2 °C.
- It keeps its own copy, as it really ran, cut steps included. The programme in the list stays as you saved it; *Save as programme…* keeps what ran once it is over.

## On the ITC

Temp Limits need bench test T3, which settles which of the ITC's two differences is which. Until it has passed on your ITC the page refuses a programme with a limit; ramps and holds would work. When which may run on beer: the end of [bench.md](bench.md).

## If something goes wrong

- **ALARM. The ITC did not take three writes in a row.** The ITC goes on by itself. Look whether it still answers, power-cycle it, then *Resume…*.
- **Paused, and nobody touched the ITC.** *Resume…* takes it up again. Note the time and the values that the page shows: it matters for test T6.
- **Setting the ITC back by hand after a limit, without the Pi**: at its buttons, the set temperature first, then HD and CD both to 0.3 °C.
- **Nothing happens after *Start***: *Logger* at the top right says whether it runs.
