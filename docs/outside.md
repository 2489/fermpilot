# The page from outside, step by step

After this the page also opens away from home, at `https://fermenter.<your network>.ts.net/`, on your laptop and nowhere else. It is the whole page: programmes, logs and downloads as at home, with the
same limits. SSH stays at home, and nobody gets from there to anything else in the house.

**This touches neither the ITC nor the beer.** The logger starts anew once, in step 2, and misses a reading at most. **Not before** both parts of the bench tests are done (`bench.md`), and with
`sudo fermctl-log` right before and right after, so that a fault there and a fault here cannot be mistaken for each other. Step 1 can be done at any time.

You need: the laptop, the phone with mobile data, your Tailscale account, your password manager with the entry *Fermenter authority*, and about an hour and a half.

`PS>` marks a line for PowerShell on the laptop, `pi$` a line for the Pi. Type what comes after the mark. `<...>` is something of your own to put in, without the brackets.

How it works, in three lines: Tailscale joins the laptop and the Pi in a private network, encrypted from one to the other; the router opens no port. That is the first lock. The page's own certificate is the
second: whoever breaks into your Tailscale account still does not get in, and neither does whoever steals only the certificate.

## 1. What the home shows today

The scan at the end is worth nothing without one from before. At home:

1. Your address on the internet:

       PS> (Invoke-RestMethod https://1.1.1.1/cdn-cgi/trace) -split "`n" | Select-String "^ip="

   Four numbers with dots. Compare it with the one on the Hub's page (http://192.168.0.1, the page about its network status). If the two differ, stop and note both: then your provider shares one
   address among several homes, and the scan would look at the provider.
2. Phone: Wi-Fi **off**, mobile data on, **hotspot on**. Laptop: join the hotspot, and pull its network cable if it has one.
3. Then, about ten minutes:

       PS> cd "$env:USERPROFILE\Brewing\fermentation-controller"
       PS> python tools\portscan.py --home before <address>

   It ends with *Kept, to compare with*. Whatever it says is open is what the Hub shows today, and not of our making.
4. Laptop back on the home Wi-Fi.

## 2. The new version on the Pi, and its firewall

    PS> scp -r fermctl tests tools pi requirements.txt fermenter:
    PS> ssh fermenter
    pi$ sudo bash pi/install.sh

It ends with **DONE**, and says that the firewall has new rules. They go on for five minutes first:

    pi$ sudo fermctl-net firewall try

Leave this window open. In a **second** PowerShell window: `ssh fermenter`. Then open `https://fermenter.local/`.

- Both work: in the first window, `sudo fermctl-net firewall keep`.
- One does not: wait five minutes, then see the end of this sheet.

## 3. The laptop joins

1. Download Tailscale from https://tailscale.com/download/windows and install it. **Do not log in yet.** If it opens a browser window by itself, close that.
2. Tell it not to open ports on the Hub. Open PowerShell **as administrator** (Start, type `powershell`, right mouse button, *Run as administrator*):

       PS> New-Item -ItemType Directory -Force "$env:ProgramData\Tailscale" | Out-Null
       PS> Set-Content "$env:ProgramData\Tailscale\tailscaled-env.txt" "TS_DISABLE_PORTMAPPER=true" -Encoding ascii
       PS> Restart-Service Tailscale

3. Now log in: the Tailscale icon by the clock (perhaps under the small arrow), right mouse button, **Log in**, and your Google account. If it asks about a plan, *Personal*.
4. In a new, ordinary PowerShell window:

       PS> tailscale set --shields-up
       PS> tailscale ip -4

   The first line lets nobody in the network connect *to* the laptop. The second shows the laptop's address there, `100.` and three more numbers: you need it now.

## 4. The rules

A new Tailscale network lets every device reach every other. Replace that:

1. https://login.tailscale.com/admin/acls , the page **Access controls**, and there the **JSON editor**.
2. Delete everything in it, paste this, and put in the laptop's address:

       {
         "tagOwners": {"tag:fermenter": ["autogroup:admin"]},
         "hosts": {"laptop": "<100.x.y.z of the laptop>"},
         "grants": [
           {"src": ["laptop"], "dst": ["tag:fermenter"], "ip": ["tcp:443"]}
         ],
         "tests": [
           {"src": "laptop", "accept": ["tag:fermenter:443"], "deny": ["tag:fermenter:22"]}
         ]
       }

3. **Save**. It says one thing: the laptop reaches the Pi, on 443, and nothing reaches anything else. `tests` makes Tailscale refuse a later change that breaks this.

If it refuses because of `tests`, take out that part (and the comma before it), save, and note what it said. `fermctl-check` looks at the rules again on the Pi.

## 5. The Pi joins

    pi$ sudo bash pi/outside.sh

It installs Tailscale and then shows an address that begins with `https://login.tailscale.com/`. Copy it into the laptop's browser, sign in with Google, and **Connect**. The Pi goes on by itself: *Outside access
is ON*, then a line that begins with `python tools\certs.py`, then **DONE**. You need that line now.

On the page **Machines** (https://login.tailscale.com/admin/machines) there are two devices: the laptop, and *fermenter* with `tag:fermenter` and *Expiry disabled*. If there is any other, find out what it is
before you go on.

## 6. The page's second name

The Pi's certificate must hold its outside name too. With the entry *Fermenter authority* open:

1. The line that the Pi has shown:

       PS> cd "$env:USERPROFILE\Brewing\fermentation-controller"
       PS> python tools\certs.py server --name fermenter.local --name fermenter.<your network>.ts.net

   It asks for the key: paste the note of the entry with the right mouse button, and press Enter if it waits. Then the passphrase, the same way.
2. To the Pi, and off the laptop:

       PS> scp -r "$env:USERPROFILE\.fermctl\certs\for-the-pi" fermenter:
       PS> Remove-Item -Recurse "$env:USERPROFILE\.fermctl\certs\for-the-pi"

3. `pi$ sudo fermctl-page take`. *Page* now shows both addresses.
4. Close the browser completely, open it again, and go to `https://fermenter.<your network>.ts.net/`. It asks for the certificate, *laptop*, and shows the page. Make a bookmark. The old address works as before.

## 7. Tailnet Lock

From now on Tailscale itself could not slip a device into your network: a new one needs a signature from the laptop or the Pi.

1. https://login.tailscale.com/admin/settings/device-management , **Enable Tailnet Lock**. If the address has changed: *Settings*, *Device management*.
2. **Add signing node**: the laptop and *fermenter*, both. If it does not offer *fermenter*, stop here and note it.
3. Sending a secret to Tailscale's support: **no**. With it they could take the lock off.
4. It shows a command that begins with `tailscale lock init`. Copy it, and run it in PowerShell on the laptop. Confirm.
5. It shows the **disablement secrets**, once and never again. Copy them all into a new entry of the password manager, *Tailnet Lock*. Close the entry, open it again, and check that they are there. Without them and
   without both devices the network cannot be repaired, only given up.

## 8. Check

    pi$ sudo fermctl-check

**ALL PASS**, now with a dozen lines that begin with *outside*.

## 9. From outside

Phone: Wi-Fi off, mobile data on, hotspot on. Laptop on the hotspot, no cable.

| Do | You must see |
|---|---|
| Open `https://fermenter.<your network>.ts.net/` | The page, live |
| The same in an incognito window (Ctrl+Shift+N); when it asks for a certificate, **Cancel** | *This device has no certificate for the fermentation controller*, and nothing more |
| `PS> python tools\portscan.py fermenter.<your network>.ts.net --allow 443` | **PASS**: 443, and one high port that it names as Tailscale's own. No 22, so no SSH |
| On the phone, without Tailscale: the same address | It is not found |
| `PS> python tools\portscan.py --home after` | **PASS**: nothing open that was not open before |

**Tailscale's own port.** Every device in a Tailscale network has one, by which Tailscale's programs talk to each other (*PeerAPI*). Neither the rules of step 4 nor the Pi's firewall see it, and it cannot be switched off.
It is not on the internet: only a device in your network that is signed reaches it, so the laptop. There it says hello and little more: sending files and its diagnostics need rights that the rules do not give.

The last line of the table looks at TCP, as every ordinary scan does. A port opened by UPnP would be UDP, and it would not show: that nothing asks the Hub for one is checked on the Pi, by `fermctl-check`.

**Another device, signed in as you.** The hardest case: somebody has your Google account.

1. Phone: install Tailscale from the Play Store and log in with the same Google account.
2. Open the page's outside address on the phone: it does **not** open. On the page *Machines* the phone is marked **Locked out**.
3. `pi$ sudo fermctl-check` (at home, later) has a note, *locked out by Tailnet Lock*, with the phone's name. It is still ALL PASS.
4. Take it out again: *Machines*, the three dots by the phone, **Remove**. Then uninstall it on the phone.

## 10. The off switch

1. Still on the hotspot: on the page, **Outside: on**, then **Switch it off**. It says that you are using it now. The page stops answering within half a minute.
2. Laptop on the home Wi-Fi: `https://fermenter.local/` opens, and says **Outside: off**.
3. `pi$ sudo fermctl-outside on`. It is on again.

## 11. At home without internet

1. Take off the cable that brings the internet to the Hub (from the wall, **not** its power). Wait two minutes: web sites no longer open.
2. `https://fermenter.local/` opens as always, and readings go on.
3. Put the cable back.

**A power cut.** Pull the Pi's plug, count to ten, put it back. Within three minutes the page opens, by both addresses, with nobody touching the Pi.

## Results

| Check | Result | Date |
|---|---|---|
| 1. scan before: open ports | pass | 29/12/2026 |
| 2. DONE; second window and page work; firewall kept | pass | 29/12/2026 |
| 4. rules saved, with `tests` or without | pass | 29/12/2026 |
| 5. two devices, *fermenter* without expiry | pass | 29/12/2026 |
| 6. the page by both addresses | pass | 29/12/2026 |
| 7. Tailnet Lock on, secrets kept | pass | 29/12/2026 |
| 8. `fermctl-check`: ALL PASS | pass | 29/12/2026 |
| 9. hotspot: the laptop gets in | pass | 29/12/2026 |
| 9. hotspot: without the certificate refused | pass | 29/12/2026 |
| 9. hotspot: 443 and Tailscale's own port only, no SSH | pass | 29/12/2026 |
| 9. phone without Tailscale: nothing | pass | 29/12/2026 |
| 9. phone signed in as me: locked out | pass | 29/12/2026 |
| 9. scan after: nothing new | pass | 29/12/2026 |
| 10. off from the page, on again on the Pi | pass | 29/12/2026 |
| 11. internet down: the page works at home | pass | 30/12/2026 |
| 11. power cut: both addresses after ... s | pass | 29/12/2026 |

## Commands

| Command | What it does |
|---|---|
| `sudo fermctl-outside` | how it is, and which devices the Pi knows |
| `sudo fermctl-outside off` | nobody gets in from outside, also after a restart; at home nothing changes |
| `sudo fermctl-outside on` | the laptop gets in again |

## Later

**A lost or stolen laptop**, in this order; with the rest in [commands.md](commands.md), section 6. From any computer with the SSH key, at home, or on the Pi itself with a keyboard and a monitor: `sudo fermctl-page withdraw laptop`. Then *Machines*, the laptop, **Remove**. Then change the Google password.

**A new laptop.** Steps 3 and 4 with its own address in the rules, and a certificate of its own (`access.md`, *One more device*). It is locked out at first: *Machines* shows its key, `nodekey:...`; then
`pi$ sudo tailscale lock sign <nodekey:...>`. If the old one is lost, its right to sign goes too: `sudo tailscale lock` lists the keys, `sudo tailscale lock remove <tlpub:...>`.

**Every 180 days** Tailscale asks the laptop to log in again. The Pi never.

**Updates.** Tailscale's come by themselves on the Pi, each stable version; the page may be out of reach from outside for a few seconds then.

**The Pi's certificate** needs both names each time: the line of step 6, not the short one.

**Taking it all off**: `sudo fermctl-outside off`, then `sudo systemctl unmask tailscaled`, `sudo apt purge tailscale`, `sudo rm /etc/fermctl/outside`, and remove both devices under *Machines*.

## If something goes wrong

- **The firewall locks you out**, in step 2: wait until the five minutes have passed, then you can connect again. Put the old rules back, and note what you saw:
  `sudo cp /etc/fermctl/firewall.nft.before /etc/fermctl/firewall.nft`, then `sudo fermctl-net firewall keep`.
- **STOPPED: the source is signed with another key.** Tailscale has changed it, or somebody else has. Nothing was installed. Note the line.
- **requested tags ... are invalid or not permitted**, in step 5: the rules of step 4 are not saved.
- **Outside, the page is not found**: is Tailscale connected on the laptop (its icon)? `PS> tailscale status` must list *fermenter*. Some hotel and office networks hold it back for a while.
- **The connection is not private**, by the outside name: step 6 was left out, or the browser was not restarted.
- **It is slow**: `PS> tailscale ping fermenter` says *via DERP* when the two find no direct way and go through a relay of Tailscale's. It cannot read what passes. That is the price of asking the Hub for no port.
- **Outside: STILL ON**, in red: `sudo fermctl-outside off`. If that fails too, `sudo fermctl-page close` shuts the page for everybody.
- **fermctl-check: let in more than the page, or more than one device**: the rules of step 4 were changed.

## Sources (read 2026-12-29)

- Plan and terms: https://tailscale.com/pricing , https://tailscale.com/terms , https://tailscale.com/blog/pricing-v4 . Free for non-commercial use: six users, their own devices without limit.
- Rules: https://tailscale.com/docs/reference/syntax/grants , https://tailscale.com/docs/reference/syntax/policy-file , https://tailscale.com/docs/features/access-control/acls
- Tags and expiry: https://tailscale.com/docs/features/tags , https://tailscale.com/docs/features/access-control/key-expiry
- Tailnet Lock: https://tailscale.com/docs/features/tailnet-lock , https://tailscale.com/docs/reference/tailscale-cli/lock . It does not say whether a device with a tag may sign.
- Ports on the router, and the settings that stop it: `net/portmapper` and `envknob` in https://github.com/tailscale/tailscale , version 1.106.8
- Installation: https://pkgs.tailscale.com/stable/ , https://tailscale.com/docs/install/windows
