# Commands, and the work behind the page

Everything that is done by hand on the Pi or with a script. For every day the page is enough: [user guide](https://www.wild-brewing.com/tools/fermpilot/).

`PS>` marks a line for PowerShell on the laptop, `pi$` a line for the Pi. Type what comes after the mark. To get to the Pi: `PS> ssh fermenter`, at home.

**With a keyboard and a monitor** on the Pi you need no laptop and no key: sign in as `brewer`, with the password that you gave when you wrote the card.

*Not tried* marks what is written from how the program works and has not been done on a Pi as it stands here.

## 1. All commands

| Command | What it does | More |
|---|---|---|
| `sudo fermctl-check` | Checks everything; ends with ALL PASS, or marks what is wrong with FAIL. The ITC must be plugged in | |
| `sudo fermctl-log` | How the readings go, and every gap of the last 7 days with its reason. `gaps 21` for 21 days | [logger.md](logger.md) |
| `sudo fermctl-log use itc`, `use sim` | Read the ITC, or the simulator | [logger.md](logger.md) |
| `sudo fermctl-page` | Who may open the page, and who was refused | [access.md](access.md) |
| `sudo fermctl-page close`, `open` | Nobody may open it, and again. The readings go on | [access.md](access.md) |
| `sudo fermctl-page take` | Take in certificates made on the laptop. For one more device: *not tried* | [access.md](access.md) |
| `sudo fermctl-page withdraw NAME` | Shut one device out for good. *Not tried* | section 6 |
| `sudo fermctl-outside`, `off`, `on` | Access from outside | [outside.md](outside.md) |
| `sudo fermctl-visitors`, `off`, `on` | What the visitors of your site get | [visitors.md](visitors.md) |
| `sudo fermctl-net status` | The firewall, and what is on the ITC's network | |
| `sudo fermctl-net itc-internet off`, `on` | Take the internet away from the ITC, and give it back | [bench.md](bench.md) |
| `sudo systemctl stop fermctl`, `start` | The logger, and with it a programme. The ITC goes on by itself | [logger.md](logger.md) |
| `sudo journalctl -u fermctl -n 50 --no-pager` | What the logger said last. The same with `fermctl-page` | |

## 2. A new version

1. On the page: **Download everything**. Not while a step is about to change: the logger starts anew once.
2. Copy and install. It tests the new version first, 20 to 25 minutes on a Pi 3; the old one runs meanwhile.

       PS> cd "$env:USERPROFILE\Brewing\fermentation-controller"
       PS> git pull
       PS> scp -r fermctl tests tools pi cloudflare requirements.txt fermenter:
       PS> ssh fermenter
       pi$ sudo bash pi/install.sh

   After `git clone --branch`, as in the installation guide, it is not `git pull` but `git fetch --tags`, then `git checkout` with the new version's name.
3. It ends with **DONE**. If it says that the firewall has new rules: [outside.md](outside.md), section 2.
4. `pi$ sudo fermctl-check`: **ALL PASS**, two minutes later.

The keys, the certificates, the pairing, the logs and a programme that runs stay as they are.

**Going back to the version before** (*not tried* since 1.0.0), as long as the database is the same, which `CHANGELOG.md` says, and nothing was installed since:

    pi$ sudo systemctl stop fermctl fermctl-page
    pi$ sudo mv /opt/fermctl/app /opt/fermctl/newer
    pi$ sudo mv /opt/fermctl/old /opt/fermctl/app
    pi$ sudo systemctl start fermctl fermctl-page

## 3. Clearing logs and readings

There is no need to for years: a day of readings takes well under 1 MB. `sudo fermctl-log` shows the size of the database and the room on the card.

- **A log** goes with **Delete…** on the page. It never goes by itself.
- **Readings that are in no log** go by themselves, in the first night (after 02:00 UTC) when they are older than 90 days. *Settings* on the page: 30 to 365 days. So the readings of a deleted log go when they reach that age.
- **The nightly copies**: the last seven are kept, older ones go by themselves.

## 4. The copies, and a damaged database

Everything is in `/var/lib/fermctl`: the database `fermctl.db`, and in `copies` the last seven nights. If the database is damaged at a start, the logger puts it aside as `damaged-...db` and goes on from the last good copy. You do nothing.

To go back to a copy by hand (*not tried*): what was read since is lost.

    pi$ sudo ls /var/lib/fermctl/copies
    pi$ sudo systemctl stop fermctl fermctl-page
    pi$ sudo mkdir /var/lib/fermctl/aside
    pi$ sudo bash -c 'mv /var/lib/fermctl/fermctl.db* /var/lib/fermctl/aside/'
    pi$ sudo install -o fermctl -g fermctl -m 640 /var/lib/fermctl/copies/fermctl-<day>.db /var/lib/fermctl/fermctl.db
    pi$ sudo systemctl start fermctl fermctl-page

A copy on the card does not help against a dead card: that needs **Download everything**.

## 5. A dead card, or a new Pi

*Not tried.* The ITC goes on with its last values meanwhile; after a limit set it back by hand ([user guide](https://www.wild-brewing.com/tools/fermpilot/alarms/#j-set-the-inkbird-back-by-hand)).

1. A new card: [pi-setup.md](pi-setup.md), from step 2, with the key that you have. The laptop still knows the old Pi and refuses the new one: `PS> ssh-keygen -R fermenter.local`.
2. The logger: [logger.md](logger.md), steps 1 and 2.
3. A certificate for the Pi from the authority that you have: `PS> python tools\certs.py server`, then the last two lines of step 4 in [access.md](access.md), and `pi$ sudo fermctl-page take`. That lets in no device yet: make one for the laptop
   as under *One more device* there. If the page opens from outside, the certificate needs both names ([outside.md](outside.md), step 6).
4. The ITC's network has a new password: pair the ITC again, and fetch its new key ([bench.md](bench.md), steps 3, 4 and 6).
5. From outside: remove the old *fermenter* in Tailscale, then [outside.md](outside.md), steps 5, 6 and 8. With Tailnet Lock the new one has to be signed, from the laptop.
6. Visitors: a new key ([visitors.md](visitors.md), step 3).

The old logs are only in your downloads.

## 6. A lost laptop

*Not tried*, but for removing a device from Tailscale. In this order; if you are away, begin with 2, from any computer.

1. **Shut it out of the page.** On the Pi, with a keyboard and a monitor if the laptop had the only SSH key:

       pi$ sudo fermctl-page
       pi$ sudo fermctl-page withdraw laptop

   The first line shows the names. A withdrawn certificate never comes back; the device can get a new one.
2. **Take it out of Tailscale**: *Machines*, the laptop, **Remove**. Then change the password of the account that you sign in with.
3. **Take away its SSH key**: `pi$ nano ~/.ssh/authorized_keys`, delete the line that ends in the key's name (*fermenter*), save with Ctrl+O, Enter, and leave with Ctrl+X.
4. **Its right to sign** for Tailnet Lock: [outside.md](outside.md), *A new laptop*.

**The new laptop** needs a key of its own ([pi-setup.md](pi-setup.md), steps 1 and 4). Its public half, `fermenter.pub`, goes to the Pi on a USB stick, at the Pi's own keyboard:

    pi$ sudo mount /dev/sda1 /mnt
    pi$ cat /mnt/fermenter.pub >> ~/.ssh/authorized_keys
    pi$ sudo umount /mnt

Then a certificate for it: [access.md](access.md), *One more device*.

**You may keep a copy of the SSH key** in the password manager, as for the authority's key; its passphrase protects it. With a keyboard and a monitor at hand you do not need one.

## 7. A new pairing, or back to the Inkbird app

After every pairing the ITC has another key.

- **Paired again with the Pi**: [bench.md](bench.md), steps 3 and 4, then `sudo fermctl-log use itc`.
- **Back to the Inkbird app**: first section 8, 1 to 3, so that no limit is left on the ITC. Then `sudo fermctl-log use sim`, and pair the ITC in the app.

## 8. Putting the Pi away between two beers

1. On the page, stop the programme. A programme that still runs would go on when the Pi starts again. If the card says *Not in full control*, press **Back to full control…** and wait until the line goes.
2. **Download everything**, and keep the file.
3. Look at the ITC: HD and CD both 0.3, or whatever you use, and the set point that you want. From here on it works alone, by its buttons.
4. `pi$ sudo poweroff`. When the green light has stopped flashing, pull the plug.

The card holds your keys. Keep it as you keep a key.

**An image of the card** saves you section 5. With the card in the laptop, a program such as Win32 Disk Imager reads it into a file, as large as the card. Keep it where nobody else gets to it. *Not tried.*

## 9. Starting again after a long break

Half an hour, best some days before the brew.

1. Cable in, ITC on, then the Pi's plug. Give it five minutes. The ITC finds the Pi's network by itself.
2. Update the system, which has missed months of it:

       pi$ sudo apt update && sudo apt full-upgrade -y
       pi$ sudo reboot

3. Is there a newer FermPilot? Section 2.
4. `pi$ sudo fermctl-log`: a new reading, and one long gap, *power cut, or the Pi hung*. If the ITC does not answer: unplug it, count to ten, plug it in.
5. `pi$ sudo fermctl-check`: **ALL PASS**. It fails 60 days before a certificate ends.
6. From outside: Tailscale asks the laptop to sign in again after 180 days. The Pi stays signed in.
7. In the first night the readings that are in no log and older than 90 days go. That is meant.
8. Start the log and the programme: [The next beer](https://www.wild-brewing.com/tools/fermpilot/next-beer/#d-begin-the-next).

## 10. Taking it all off

1. The ITC back to the Inkbird app: section 7.
2. Visitors: [visitors.md](visitors.md), *Take it all off*. From outside: [outside.md](outside.md), *Taking it all off*.
3. `pi$ sudo poweroff`, and write the card anew. That removes everything on the Pi.
4. On the laptop: in `certmgr.msc` the *Fermenter home authority* under *Trusted Root Certification Authorities* and *laptop* under *Personal*; the folder `.fermctl` in your user folder; `fermenter` and `fermenter.pub` in `.ssh`.

## 11. Scripts on the laptop

| Script | What it does |
|---|---|
| `python -m fermctl.demo` | The page with made-up readings: [page.md](page.md) |
| `python -m fermctl.bench all --sim` | Rehearses the bench tests without an ITC |
| `python tools\certs.py` | Certificates: `new`, `device NAME`, `server`. [access.md](access.md) |
| `python tools\portscan.py fermenter.local` | Which ports of the Pi answer. `--home before`, `--home after`: what your home shows to the internet, [outside.md](outside.md) |
| `python -m tools.soak` | Hundreds of programmes and faults by dice, on the simulator. After a change to `runner.py` |
| `python -m unittest` | All tests, a few minutes |
| `python tools\brewcalc_style.py`, `site_copy.py` | For the author: the page's look comes from BrewCalc, and his web site has copies of its graphs |
