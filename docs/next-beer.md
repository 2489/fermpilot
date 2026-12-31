# From one beer to the next, step by step

The author's own routine, with his web site and its records. For FermPilot and BrewCalc alone, the user guide has it shorter: [The next beer](https://www.wild-brewing.com/tools/fermpilot/next-beer/).

What to do when a beer leaves the fermenter, what is kept of it, and how the next one begins. The web site follows your **records**, not the controller:

| The records say | Home page | Card on Brewing Records | Fermenting page |
|---|---|---|---|
| a beer is in primary | the small bubbling carboy | *Fermenting*, with the temperature now | the live readings |
| nothing is | no carboy | *Last fermented*, with its curve | the last beer, from the pitch to the racking |

A beer is in primary from the brew day that you apply in BrewCalc until you rack its last fermenter there. Closing a log or stopping a programme does not change that.

You need: the laptop, the controller's page, BrewCalc, and a chat with Claude in the Records project.

## 1. The beer is racked

**On the controller's page, just before you rack.** The fermenter leaves the fridge and the probe cannot follow it, so readings taken after that are not the beer's. The hour that is missing from the curve does not matter.

1. *Programme*, **Stop…**, if one is still at work. The ITC goes on holding its last set point: switch the fridge and the mat off if they are not needed. If the card says *Not in full control*, press **Back to full control…**.
2. **Close log…**, with *end* left at now. It can be moved later: the box *to* in the *Log* card. If the log was shown to visitors, the site hears no more of it from now on.
3. **Download…**, and take two files:
   - *For BrewCalc*: `<brew>-<day>-brewcalc.csv`
   - *For the web site*: `<brew>-<day>-site.json`. In it are the curve, the set point, when it heated and cooled, and the programmes as they ran. Your notes, the brew's key and the fermenters are not.

**In the brewery**

4. Rack the beer. Write down the date and time, the gravity, the litres, the size of the carboy, and the amount of each culture and of everything else you add.

**In BrewCalc**, as in its guide under *End of primary*:

5. **Import CSV…** the first file, and type the FG if the beer has finished. Save and apply. If you imported readings of this log before, that does no harm: what is there already is not added twice.
6. Only if you did something other than planned: ask Claude to rewrite the plan, `/records-replan:plan bretted-bock`, with your notes. It has to be done before the snapshot. Commit.
7. **Reopen**, **Take snapshot**, save, apply, **Reopen**. Then rack each fermenter, save, apply.

**To Claude**, in the Records project, with the second file attached:

8. > The Bretted Bock is racked. Keep its fermentation, the controller's file is attached. Note for visitors: *(a sentence, or nothing)*.

   You get back a list of files and a commit message. Commit and push.

By hand it is this, in the wiki's folder; the brew's key is the name of its folder under `records/brewcalc/brews`:

    PS> python tools\records.py fermentation bretted-bock <the file> --note "..."
    PS> python tools\wb.py index
    PS> python tools\wb.py check

| Then look at | You must see |
|---|---|
| The home page | no carboy |
| Brewing Records | *Last fermented*, the beer, its days, FG and ABV, its curve |
| Fermenting | *Last fermented*, chip *completed*, the whole curve, the programmes as they ran, your note |

If you forget step 8, nothing breaks: the page shows the temperatures that BrewCalc has, without set point, heating, cooling and programme. The file can be made and kept at any later time, as long as the log is on the Pi.

With several fermenters the beer is over when the last one is racked.

## 2. What is kept, and what may go

- **For good**, in the wiki's records, in the folder of the brew: `fermentation.json` (the file of step 3) and BrewCalc's readings. Those of older beers stay there when the page goes on to the next.
- **To change the note**: tell Claude, or the same command without the file. **To replace the file**: the same command with the new one.
- **The log on the Pi** can stay: there is room for years. To delete it, first see that the site shows the beer, then **Download everything**, then **Delete…**. Its readings go once they are 90 days old.
- **Never delete a log before step 8 is committed.** Readings that are in no log are thrown away after 90 days, and nothing brings the set point and the programmes back.
- A beer that is made private again leaves the page, and the last public one before it is shown.

## 3. The next beer

1. **Before the brew day**: the design in BrewCalc. If visitors are to see the beer, ask Claude to make the brew public. Until it is, the page only says *Fermenting*, without the beer's name and design.
2. **After the brew day**: type the measurements and the pitch time in BrewCalc, fill the fermenter, save, apply. This makes the beer the one in primary. Commit and push: carboy, card and page change over.
3. **On the controller's page**, **New log…**:
   - *name*: begin with the brew's name as on the site, such as *Bretted Bock, primary*. By that the site knows which design belongs to it.
   - *brew* and *fermenters*: the key, and the letters of BrewCalc's design. They are for the download later; visitors never see them.
   - *from*: the pitch. The readings are there already, also if you make the log a day late.
4. *Log* card: **Show to visitors**, **Show it**. A new log is never shown by itself.
5. *Programme* card: **From BrewCalc…** takes the design's plan; or start one of your own.
6. Within three minutes the page shows the readings. If it says *The fermentation controller is not currently sharing data*: `sudo fermctl-visitors` on the Pi says why.

If the page shows the readings but not the design, the names do not match: change the log's name.

## Results

| Check | Result | Date |
|---|---|---|
| 1. both files of the Bretted Bock | pass | 31/12/2026 |
| 1. home page, card and page after the commit | pass | 31/12/2026 |
| 3. the next beer, live | | |
