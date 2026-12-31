# What visitors see, step by step

After this anybody can see on your web site what is fermenting: the log's name, day, temperature, set point and where it heats and cools, output, curve and programme. Nobody gets to the Pi: every 15 minutes it sends a small copy to
Cloudflare, and the site shows that copy. Your notes, the brew's key, the fermenters and the programme's own name never leave the Pi, and neither does a log that you have not chosen.

**This does not touch the ITC, and a programme that runs goes on.** The logger starts anew once, in step 2, and misses a reading at most.

You need: the laptop, your Cloudflare account, which has the site's domain, the phone with mobile data, and about three quarters of an hour.

`PS>` marks a line for PowerShell on the laptop, `pi$` a line for the Pi. Type what comes after the mark. `<site>` is the site's address as visitors type it, with `www` if it has one, such as `www.example.org`.

How it works, in three lines: one program on the Pi reads the database and has no network; it writes the copy. Another has the network and a key, and cannot read the database; it sends the copy. At Cloudflare a
small Worker takes it from whoever has the key, keeps it for at most seven days, and hands it out to everybody.

## 1. Cloudflare: the store and the Worker

The names of the buttons are those of Cloudflare's own guides of November and December 2026. If one has moved, the search at the top of the dashboard finds the page.

**The store**

1. Sign in at https://dash.cloudflare.com and choose your account.
2. Go to **Workers KV** (type `KV` in the search at the top).
3. **Create instance**. Name: `fermenting`. **Create**.

**The Worker**

4. Go to **Workers & Pages**. The site itself is in the list: leave it alone.
5. **Create application**, **Start with Hello World!**, **Get started**. Name: `fermenting`. **Deploy**.
6. **Edit code**. Click into the code, Ctrl+A, Delete. On the laptop, in the code folder:

       PS> Get-Content cloudflare\worker.js -Raw -Encoding utf8 | Set-Clipboard

   Ctrl+V in the editor, then **Deploy**. Go back to the Worker with the arrow at the top left.

**The store for the Worker**

7. **Bindings**, **Add binding**, **KV namespace**, **Add binding**. Variable name: `VISITORS`, in capitals. Namespace: `fermenting`. **Add binding**.

**Its address**

8. **Settings**, **Domains & Routes**, **Add**, **Route**. Zone: the site's domain. Route: `<site>/live/*`. If it asks what happens when the limit is reached, *Fail closed*. **Add route**.
9. On the same card, the line `workers.dev`: **Disable**, and confirm. If there is a line *Preview URLs*, disable that too.
10. Open `https://<site>/live/fermenting`. You must see exactly

        {"v":1,"made":null,"log":null}

    The site's own *not found* page: the route is not right, or not there yet; wait a minute. Nothing at all, with error 503: the binding of step 7 is not there, or its name is not `VISITORS`.
11. Open the site itself: everything as before.

## 2. The new version on the Pi

First *Download everything* on the page, then:

    pi$ sudo fermctl-log

    PS> cd <the code folder>
    PS> scp -r fermctl tests tools pi cloudflare requirements.txt fermenter:
    PS> ssh fermenter
    pi$ sudo bash pi/install.sh

Its tests take 20 to 25 minutes on a Pi 3; what runs goes on meanwhile. It ends with **DONE**. It has no new rules for the firewall: if it says that it has, stop and note it. Then:

    pi$ sudo fermctl-log
    pi$ sudo fermctl-check

No gap *NOT EXPLAINED*, and **ALL PASS**, with nothing about visitors yet.

## 3. The key

    pi$ sudo fermctl-visitors key https://<site>/live/fermenting

It shows a key of 64 characters, once. Leave the window open, and in Cloudflare:

1. **Workers & Pages**, `fermenting`, **Settings**, **Variables and Secrets**, **Add**.
2. Type: **Secret**. Variable name: `VISITORS_KEY`. Value: mark the 64 characters in the window, copy, paste, with no space before or after. **Deploy**.
3. Back on the Pi:

       pi$ sudo fermctl-visitors on

   It says **Sent.** If not, it says why:

   | It says | What it is |
   |---|---|
   | 401 | The key in Cloudflare is another one: step 2 again, or a new key with the command above |
   | 503 | The secret is not there, or is not called `VISITORS_KEY`; or the binding is missing |
   | 301, 302, 307 or 308 | The address sends visitors on to another one, mostly from the name without `www` to the one with it. The key goes nowhere but to the address it was made for: use the other one |
   | 404 or 405 | The site answered, not the Worker: the route in step 1.8 |
   | 403 | Turned away before the Worker. In the dashboard, the site's domain, *Security*, the list of events says by what. Note it, and stop here |

4. `pi$ clear`, and close the window. The key is written down nowhere else, and need not be: a new one takes a minute.

## 4. Choose the log

On the fermenter's page, in the running log:

1. **Name**: visitors read it as it stands. If it begins with the brew's name as on the site, the site takes the two for one.
2. **from**, in the *Log* card: the day counts from here, so set it to the pitch, even if there are no readings from then. The curve begins at the first reading.
3. **Show to visitors**. It says what they will see. **Show it**.
4. Within two minutes:

       pi$ sudo fermctl-visitors

   *see the log ...*, and *Sent yes*.

## 5. Look at it as a visitor

Phone: Wi-Fi off, mobile data on, Tailscale off or not installed.

| Do | You must see |
|---|---|
| `https://<site>/live/fermenting` | A line of text with the log's name in it. Read it through: nothing in it that you do not want there |
| The site's page with the readings, once it is there | Name, day, temperature, set point, curve, programme, and *Updated ... ago* |
| On the fermenter's page **Show to visitors** again, so that it is off; wait three minutes, reload on the phone | *The fermentation controller is not currently sharing data* |
| Switch it on again; wait three minutes, reload | It is back |
| `pi$ sudo systemctl stop fermctl-visitors.timer`, wait an hour, reload | *Last heard from the fermenter ...*, in red |
| `pi$ sudo systemctl start fermctl-visitors.timer`, wait three minutes, reload | *Updated ...* |

Three minutes, because the Pi looks once a minute, and Cloudflare may take another one or two to tell it everywhere.

Then, on the laptop, from the phone's hotspot, as in step 9 of `outside.md`:

    PS> python tools\portscan.py --home after

**PASS**: nothing is open at home that was not open before. Back home, `pi$ sudo fermctl-check`: **ALL PASS**, now with lines that begin with *visitors*.

## Every day

- A new log is never shown by itself. When a log is closed, the site gets no more of it; if it runs on, it is shown again. What to do when the beer is racked, and for the next one: `next-beer.md`.
- `sudo fermctl-visitors`: which log they see, how old the copy is, whether it went out.
- `sudo fermctl-visitors off`: takes away what they see, and sends nothing more. `on`: again.
- **The key may be known to somebody**: with it they could put wrong readings on the site, and nothing else. A new one: step 3. The old one is worth nothing as soon as Cloudflare has the new one.
- **Take it all off**: `sudo fermctl-visitors off`, `sudo rm /etc/fermctl/visitors.key`, then in Cloudflare the Worker (**Settings**, at the end, **Delete**) and after it the store.

## Going back to the version before

Not after a second installation.

    pi$ sudo fermctl-visitors off
    pi$ sudo rm -f /etc/fermctl/visitors.key
    pi$ sudo systemctl stop fermctl fermctl-page
    pi$ sudo runuser -u fermctl -- /opt/fermctl/venv/bin/python -c "import sqlite3; sqlite3.connect('/var/lib/fermctl/fermctl.db').executescript('ALTER TABLE log DROP COLUMN visitors; PRAGMA user_version=5;')"
    pi$ sudo mv /opt/fermctl/app /opt/fermctl/newer
    pi$ sudo mv /opt/fermctl/old /opt/fermctl/app
    pi$ sudo systemctl start fermctl fermctl-page

## Results

| Check | Result | Date |
|---|---|---|
| 1. the address answers `"log":null`, the site as before | pass | 29/12/2026 |
| 2. DONE, no gap *NOT EXPLAINED*, `fermctl-check` | pass | 29/12/2026 |
| 3. **Sent.** | pass | 29/12/2026 |
| 5. the text on the phone, read through | pass | 30/12/2026 |
| 5. the site's page on the phone | pass | 30/12/2026 |
| 5. off and on again with the switch | pass | 30/12/2026 |
| 5. *Last heard* after an hour without a copy | pass | 30/12/2026 |
| 5. port scan of the home, and `fermctl-check` | pass | 30/12/2026 |
