# Acceptance on the real set-up, step by step

The author's own record, not a step of the installation. The beer, a bock, ran under FermPilot in primary, with holds and with tests 1 and 2. The other tests would not have been good for it:
they were run after it was racked, shortened, on an empty fridge with the same Pi, ITC, fridge and mat. The text below is the plan as it was written, for the beer.

The faults that matter, tried on the real Pi, the real ITC and the bock, and with them a ramp, a hold and a Temp Limit. Each does what the requirements say, or the sheet says what to do.

**This one touches the beer.** Each test says what it could do to it at worst. No day begins before your yes in the session. The set point stays between 22.8 and 23.4 °C, but for some minutes at the beer's own temperature after the limit; your maximum for the beer is 23.5 °C.

`pi$` marks a line for the Pi. Type what comes after the mark.

| When | Tests | At the ITC or the Pi |
|---|---|---|
| Wed 30 December | 1 hand at the ITC, 2 first ramp and hold | 20 min |
| Thu 31 December, after 20:41 | 3 the 48 hours are over | 2 min |
| Fri 1 January, from 09:00 | 4 crash and hang, 5 second ramp, 6 Wi-Fi off, 7 the Pi's plug | 1 h in all, spread over 5 h |
| Sat 2 January, from 09:00 | 8 the ITC's plug, 9 Temp Limit High, 10 pause and the Pi's plug in the limit | 1 h in all, spread over 6 h |
| Sun 3 January | 11 the ramp back, by itself since Saturday evening; look at the results | 10 min |

If you are not at home, move the day and everything after it, and **keep the order**. Between two days the beer is on a hold, which can wait as long as you like. Test 9 should begin by 4 January, so that the beer is back at 23.1 °C before the 6th.

**Why this order.** Until the 48 hours without error 914 are over (test 3), nothing here cuts the ITC's power, breaks its connection or stops the logger. The Pi makes the ITC's Wi-Fi, so pulling the Pi's plug
breaks the connection too. The 48 hours count from the last start of the Pi, 2026-12-29 at 20:41.

## Before each test

1. The page is open. At the top the reading is less than two minutes old. The programme says *running*, and there is nothing in amber or red.
2. Note the time. Leave ten minutes between two tests.

## The way back, for every test

**The page works.** *Stop…*, *Stop it*: the ITC holds its last set point. If the card says *Not in full control*, press **Back to full control…**, *Do it*. Then make a programme with one hold at 23.1 °C and start it.

**The page does not work, or the Pi is dead.** At the ITC's buttons, in this order: the set temperature TS to 23.1, then HD and CD both to 0.3. The ITC then holds the beer without the Pi for as long as you like.

## 1. A hand at the ITC (Wed, 15 min)

At worst: the mat runs for some minutes and the beer gets 0.2 °C warmer; or, when you resume, the fridge runs for some minutes.

| Do | You must see |
|---|---|
| At the ITC's buttons, set TS from 23.1 to **23.3** | The mat may start at once |
| Watch the page, two minutes at most | *paused*, in amber: *Somebody changed the ITC itself: set point 23.3 °C, was 23.1* |
| Look at the ITC once more | Still 23.3: your value is not written over |
| *Resume…*, **By the clock** (or *From where it was*, if the first is not there) | *running*. The ITC's display shows 23.1 within a minute; if not, *Not written yet* says for what it waits |

If it does not pause within three minutes: set TS back to 23.1 at the ITC, note the time, and go no further.

## 2. The first ramp and hold (Wed, 5 min; then 2.4 hours by itself)

Down, at 3 °C a day, the fastest you use, so that Friday's ramp has room below 23.5. At worst: the beer stays at 22.5 to 22.8 °C until Friday. That is the usual band of a hold at 22.8 with the mat at work.

1. *Change…*. In the first line, the present hold: choose *Ramp*, **22.8** °C, **2.4** h.
2. *+ step*: *Hold*, **22.8** °C, hours blank. If other steps are left below the first, remove them with ×.
3. The new curve goes down from 23.1 to 22.8. *Apply*.

| When | You must see |
|---|---|
| After about 25 min | Set point 23.0 |
| Then | 22.9 and 22.8, about 48 min apart, never two writes within 30 min (*Written to the ITC*) |
| At any of the three | Perhaps *Not written yet*: the beer is a little below the new value and the mat would start for a small step, or the fridge has just stopped. Both are right. The last value waits for the beer no longer than two hours |
| After 2.4 h, or up to two hours later | Set point 22.8, and the step is now the hold |
| Next morning | The beer between about 22.5 and 22.9 |

The fridge may run for some minutes after a step. With the hours blank the hold goes on until you change or stop it. That is on purpose: a programme that ends leaves the ITC as it is, so for the beer it is the same.

Back: *Change…*, the present step to *Hold* 23.1, hours blank, later steps removed, *Apply*.

## 3. The 48 hours are over (Thu, after 20:41, 2 min)

    pi$ sudo fermctl-log

**Pass**: no gap since 2026-12-29 20:42:47, no *914* anywhere, nothing *NOT EXPLAINED*. Limits are then allowed.

If there is a gap with *914*: do not go on to the limit, keep the output, and bring it to the session. If there is another new gap, bring the output too: the 48 hours may have to begin again.

## 4. A crash and a hang of the logger (Fri, 15 min)

At worst: nothing. The ITC holds 22.8 by itself while the logger is away.

| Do | You must see |
|---|---|
| `pi$ sudo systemctl kill -s KILL fermctl` | Within a minute or two a fresh reading. The programme says *running*, at the same step, set point 22.8 |
| Ten minutes later: `pi$ sudo systemctl kill -s STOP fermctl` | The readings stop. After four minutes they are back, and the programme runs on |
| `pi$ sudo fermctl-log` | One new gap of two to three minutes, *program crashed or hung* |

Back: `pi$ sudo systemctl restart fermctl`. If that does not bring readings, restart the Pi: `pi$ sudo reboot`.

## 5. The second ramp (Fri, 5 min; then 4.8 hours by itself)

Tests 6 and 7 happen while it runs. At worst: the beer is at 23.4 °C until Saturday. The fridge starts only at 23.7, so if the
fermentation itself warms the beer it could pass 23.5; on the bock that has not happened so far, the mat does the work. If the page shows 23.6: *Change…*, the present step to *Hold* 23.1, *Apply*.

1. *Change…*. The present hold: *Ramp*, **23.4** °C, **4.8** h.
2. *+ step*: *Hold*, **23.4** °C, hours blank. *Apply*.

You must see 0.1 °C more about every 48 min, but for tests 6 and 7, and after 4.8 h the hold at 23.4.

## 6. The ITC's Wi-Fi off (Fri, half an hour into the ramp, 30 min)

At worst: the ramp stands still for 20 min. The ITC goes on heating and cooling to its last set point.

| Do | You must see |
|---|---|
| Note the set point. `pi$ sudo nmcli connection down itc-net` | The page still opens. The last reading gets older and older |
| Wait **20 minutes**. Look at the ITC | The set point that you noted; it still controls |
| `pi$ sudo nmcli connection up itc-net` | Within five minutes a new reading. *running*. Perhaps some minutes in amber: *It was out of control for a while, so it catches up at 0.5 °C an hour at most*. The set point moves by 0.1 °C at a time |
| `pi$ sudo fermctl-log` | One new gap of 20 to 25 min, *the ITC did not answer* |

Perhaps also *Not written yet*, because the fridge rests for 5 min: after a time without readings the Pi does not know whether it ran.

Back: if there is no reading ten minutes after *up*, `pi$ sudo reboot`. If there is none ten minutes after that, the way back at the ITC, above.

## 7. The Pi's plug, in the middle of the ramp (Fri, an hour and a half into it, 2 h, most of it waiting)

It comes back without the network, so its clock is wrong at first. At worst: the ramp stands still for nearly two hours. If the Pi never comes back, the ITC holds the last set point.

| Do | You must see |
|---|---|
| Note the ITC's set point. Pull the Pi's plug, **and its network cable** | The ITC keeps its set point and controls on |
| Wait **90 minutes** | The same |
| Put back the plug, **not the cable**. Wait **10 minutes**, looking at the ITC | The set point does **not** move, although the ramp is behind: the Pi writes nothing while its clock is not right |
| Put back the cable. Wait three minutes, open the page | *running*, at the ramp, by itself. In amber: it catches up |
| For an hour, *Written to the ITC* | The set point moves by 0.1 or 0.2 °C at a time, half an hour apart. Within about an hour the amber line is gone |
| `pi$ sudo fermctl-log` | *Clock right: set about 10 min after power-up*, and that some samples had waited for it. One new gap of about 90 min, *power cut, or the Pi hung* |

When the 4.8 h are over: set point 23.4, and the step is the hold. The end of the ramp has not moved: a programme goes by the clock.

Back: if the page does not open ten minutes after the cable is in, pull the plug once more for ten seconds. If that does not help either, the way back at the ITC.

## 8. The ITC's plug (Sat, 15 min)

This is also what cures error 914, so it is worth having done once. **Only while neither the mat nor the fridge runs**: look at the ITC's lights. A fridge that is cut and started again within seconds suffers.
At worst: ten seconds without control.

| Do | You must see |
|---|---|
| Both lights off. Unplug the ITC, count to ten, plug it in | The display comes back with 23.4. HD and CD are 0.3 |
| Wait five minutes, look at the page | A new reading, and *running*. **Not** *paused*: values that only flash up at power-up do not count as a hand |
| `pi$ sudo fermctl-log` | Nothing new, or one gap of a few minutes, *the ITC did not answer* |

Back: if the values are others, the way back at the ITC, with 23.4 instead of 23.1. Note what was shown.

## 9. Temp Limit High (Sat 10:00, 10 min; then 8 hours by itself)

**Only if test 3 has passed.** The beer is above the limit, so the fridge brings it down to the limit once, and then nothing heats it. The way back to 23.1 is in the same programme, so nobody has to be awake for it.

At worst: the beer drifts towards the temperature of the room. On the simulator, after 8 hours: 22.7 to 23.3 °C in a room of 21 °C, 22.3 to 23.0 in one of 19 (assumed figures for fridge, vessel and fermentation). If the Pi dies
in the limit, the mat stays off until you set the ITC back by hand.

1. *Change…*. The present hold: *Temp Limit High*, **23.1** °C, **8** h.
2. *+ step*: *Ramp*, **23.1** °C, **8** h.
3. *+ step*: *Hold*, **23.1** °C, hours blank. *Apply*.

| When | You must see |
|---|---|
| Within a minute | Set point 23.1, heating 15 °C below it, cooling at 23.4. The fridge starts, if the beer is above 23.1 |
| Within an hour or so | The fridge stops, with the beer near 23.1 |
| For the rest of the 8 hours | The mat stays off. The fridge runs again only if the beer reaches 23.4 |

**If the beer goes under 22.5 °C**: on the line of the ramp, *go to it…*, *Go to it*. That ends the limit at once.

Back: the same, or the way back above.

## 10. Pause, and the Pi's plug, in the limit (Sat, three hours into it, 1 h)

At worst: as in test 9.

| Do | You must see |
|---|---|
| *Pause* | In amber: *Not in full control: the ITC heats only at … and cools only at …* |
| Five minutes later *Resume…*, **By the clock** | *running*, in the limit. The set point may now be the beer's own temperature. It still cools at 23.4 and heats 15 °C below. The mat may run for a minute or two just then, not longer |
| Ten minutes later pull the Pi's plug, **not the cable** | The ITC keeps the limit's values: the mat stays off |
| Wait **30 minutes**, put it back, wait three | *running*, in the limit, with the same values. Not *paused* |
| `pi$ sudo fermctl-log` | One new gap of about 30 min, *power cut, or the Pi hung* |

Back: if the Pi does not come back, the way back at the ITC. **Here it matters**: without it nothing heats the beer.

## 11. From the limit back to 23.1 (Sat 18:00 to Sun, by itself)

At worst: the beer is back at 23.1 some hours later than planned.

| When | You must see |
|---|---|
| When the limit ends | The set point goes to the **beer's own temperature**, not to the limit. Both differences are 0.3 again |
| Over the 8 hours | It moves to 23.1 in steps of 0.1 °C, up or down |
| Sunday | Hold at 23.1, and the beer within about 0.4 °C of it |

Then `pi$ sudo fermctl-log` and `pi$ sudo fermctl-check` (**ALL PASS**). On the page, *Download…* the log with *every column*, every reading. Bring all three to the session: from the file it is checked that no write
started the fridge within 5 minutes after it had stopped.

## What is not provoked here

There is no safe way to cause these on the real ITC. The tests on the simulator pass; this is what to do when one happens.

| Fault | What you would see | What to do |
|---|---|---|
| The ITC does not take three writes in a row | **ALARM**, *paused*. The ITC goes on with what it has | Test 8, then *Resume…* |
| Error 914: it stops answering | A gap that stays open, *the ITC refused the key (914): power-cycle it* | Test 8 |
| Another key, after a new pairing | The same, and test 8 does not cure it | `bench.md`, step 4, then step 6 |
| Dead card in the Pi | No page, no readings; the ITC holds | The way back at the ITC; a new card from `pi-setup.md` on |

Tried before, and not repeated: a set point outside the band and a jump of more than 5 °C (`programmes.md`, 1 and 3), the internet down and access from outside (`outside.md`, 10 and 11), the system frozen (`pi-setup.md`, 10).

## Where each fault comes from

| Fault | Requirement, or risk in the design | Test |
|---|---|---|
| Set point changed by hand | 216 | 1 |
| Ramp and hold; writes no more often than the interval | 211, 213, 233 | 2, 5 |
| The program stops or hangs | 218, 224 | 4 |
| The network to the ITC fails | 218, 222 | 6 |
| The Pi loses its power; its clock is wrong | 218, 222, R6 | 7 |
| The ITC loses its power | 216, R11 | 8 |
| A limit: cools, never heats; and the way out | 233, 239 | 9, 11 |
| Pause in a limit; the Pi stops in one | 215, 218, R10 | 10 |
| The fridge's rest | 244, R2 | 11, from the file |
| Writes not taken, 914, another key | 221, R4, R11 | not provoked |
| Dead card | R5 | not provoked |
| Outside the band; a jump | 220 | on the page, before |

## Results

| Check | Result | Date |
|---|---|---|
| 1. hand at the ITC: paused after ... s, value kept, resumed | pass | 30/12/2026 |
| 2. ramp 23.1 to 22.8, then hold | pass | 30/12/2026 |
| 3. 48 h without 914 | pass | 31/12/2026 |
| 4. crash and hang: programme goes on | pass | 31/12/2026 |
| 5. ramp 22.8 to 23.4, then hold | pass | 31/12/2026 |
| 6. Wi-Fi off for 20 min | pass | 31/12/2026 |
| 7. the Pi's plug: nothing written before the clock was right | pass | 31/12/2026 |
| 7. the Pi's plug: caught up slowly, level after ... min | pass | 31/12/2026 |
| 8. the ITC's plug: values kept, not paused | pass | 31/12/2026 |
| 9. Temp Limit High: cooled to 23.1, then no heating | pass | 30/12/2026 |
| 10. pause and resume in the limit | pass | 31/12/2026 |
| 10. the Pi's plug in the limit: values kept | pass | 31/12/2026 |
| 11. back from the beer's own temperature to 23.1 | pass | 31/12/2026 |
| 11. `fermctl-check`: ALL PASS | pass | 31/12/2026 |
| 11. the fridge's rest: 5 min kept | pass | 31/12/2026 |
