# The page on the laptop, step by step

The page of the controller with made-up readings, to look at and to try before it goes on the Pi. It touches neither the Pi, nor the ITC, nor your records: its
readings live in a temporary folder and are thrown away when you end it. Every change you make in it goes with them.

You need: this folder, Chrome or Edge, and Python 3.10 or later, which you have for the wiki. Nothing is installed.

`PS>` marks a line for PowerShell. Type what comes after the mark.

## 1. Open it

1. Open PowerShell: Start, type `powershell`, Enter.
2. Go to the folder:

       PS> cd "$env:USERPROFILE\Brewing\fermentation-controller"

3. Start it:

       PS> python -m fermctl.demo

   It says *Making five weeks of readings, a few seconds ...*, then the browser opens the page. If it does not, type `http://127.0.0.1:8765/` in the browser.
   If Windows asks about the firewall, **Cancel** is right: the page is for this laptop only.
4. Leave the PowerShell window open. To end it, click in that window and press Ctrl+C.

## 2. What you should see

*Demo saison, primary*: 21 days, still running, with a new reading every minute. Its programme went from 19 to 15 °C forty minutes ago, so *Output* says
**cooling**, in blue, and goes to **off** when the beer gets there. When it heats it says **heating**, in amber.

Try these; what the *Programme* card does is in `programmes.md`. Nothing you do can break anything.

| Do | You should see |
|---|---|
| Press *3 days*, hold the mouse on the graph and drag it left and right | The graph moves with the mouse; the figures above it follow when you let go. The arrows move it by a whole view |
| Press **+** and **−** beside the ranges, or hold Ctrl and turn the mouse wheel over the graph (on a touchpad: two fingers apart or together) | It zooms in time, down to an hour; what is under the mouse stays there, and the degrees fit what is in view. The buttons zoom round now, or round the middle if now is not in view. *whole log* brings all of it back |
| Press *whole log* and point at the grey band at day 8 | *no readings for 5.2 h*, and why |
| *+ note*, a text, Enter; then drag its number along the top of the graph | The date and time move with it, and are kept when you let go. Esc puts it back. Click on a number, or on a note's text, to change it |
| The same in *24 h* | Finer: a pixel is about a minute there, and about 20 minutes in the whole log |
| In *Log*, move *from* a day later, press Tab | The log is shorter and the graph begins there. Move it back: nothing is lost |
| *Close log…*, then *Run on…* | It is closed, then open again |
| *New log…*, a name, a start last week, *Make the log* | A log over readings that were there already |
| At the top, *all readings, last 90 days* | The readings without a log round them |
| *Download…*, *Every column* | A file for Excel, in your downloads |
| *Delete…* on a log | It says whether it was ever downloaded, and what happens to the readings |
| The round button at the top right | The other palette |

## 3. Beside BrewCalc

1. Open BrewCalc as you always do, in a second window. Put the two side by side: Windows key + left arrow, Windows key + right arrow.
2. In BrewCalc: **Open**, and choose `demo-readings-current.json` (it came with the chat). Then **Primary**.
3. On the page: at the top, choose *Demo pale ale, primary*. It has the same two weeks of December 2025 as BrewCalc's demo beer.
4. Compare: the top bar, the title and the line under it, the cards, the graphs. Then the dialogs: *Download…* here, *Import CSV…* there. Then both again in the
   other palette; each has its own button.

## 4. A log into BrewCalc

1. On the page, with *Demo pale ale, primary*: *Download…*, then *Download* beside *For BrewCalc*. The file is `demo-2025-12-06-brewcalc.csv`.
2. In BrewCalc, *Primary*, *Sources*: **remove…** on the line `itc-1`, then **Remove**. Otherwise two controllers are drawn over each other.
3. **Import CSV…**, choose the file. It says *Standard form: 2682 readings from 1 source(s)*.
4. **Preview** says *2682 readings*, with no error. **Add readings**.
5. The graphs of A and B now show the page's curve. Do not press *Save changes*. When you are done, press **Discard**, then **Discard** again.

## If something goes wrong

- **python is not recognised**: use `py -m fermctl.demo`.
- **Port 8765 is taken**: another demo still runs in another window. Or: `python -m fermctl.demo --port 8766`.
- **No connection**, in red at the top right: the PowerShell window was closed. Start it again; the changes you made are gone.
- Anything else: keep the text of the PowerShell window.
