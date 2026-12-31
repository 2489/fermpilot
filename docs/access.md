# The page on the Pi, step by step

After this the page opens at **https://fermenter.local/** on your laptop, and on no other device. It shows the simulator until the ITC is paired. The logger that runs now is
replaced by the new version, and keeps its readings.

**This touches neither the ITC nor the beer.**

You need: the laptop, the phone, the Pi as `pi-setup.md` and `logger.md` left it, your password manager, and about three quarters of an hour.

`PS>` marks a line for PowerShell on the laptop, `pi$` a line for the Pi. Type what comes after the mark. To **paste** a password into PowerShell use the **right mouse button**;
nothing shows.

How it works, in three lines: you make your own certificate authority, a file that signs others. It signs one certificate for the Pi, so that the browser knows it is talking to
the Pi, and one for the laptop, so that the Pi knows it is talking to you. No password to type, and none to guess.

## 1. Make the certificates

1. Make a passphrase. This puts one of 32 characters on the clipboard and shows nothing:

       PS> python -c "import secrets; print(secrets.token_hex(16))" | Set-Clipboard

2. Keep it in the password manager, in a new entry. In Google's: Chrome, the three dots, *Passwords and autofill*, *Google Password Manager*, **Add**.

   | Box | Enter |
   |---|---|
   | Site | `https://fermenter.local` (it wants an address; this is the page's own) |
   | Username | `Fermenter authority` |
   | Password | paste, Ctrl+V |
   | Note | nothing yet, step 2 fills it |

   **Save**.
3. Then:

       PS> cd "$env:USERPROFILE\Brewing\fermentation-controller"
       PS> python tools\certs.py new

4. It asks for a passphrase, twice: paste it with the right mouse button, Enter, and the same again. If the clipboard holds something else by now, copy it from the entry.

It ends with a list of files and the **password of laptop.p12**. Leave that window open: you need this password in step 3, and never again.

## 2. Put the authority's key away

Whoever has this key and its passphrase can make certificates for the page. It belongs in the password manager and not on the laptop.

1. Copy it:

       PS> Get-Content "$env:USERPROFILE\.fermctl\certs\ca.key" | Set-Clipboard

2. Open the entry *Fermenter authority* (in Google's it is listed as *fermenter.local*), **Edit**, paste into the **Note**, and save. It is seven lines, about 400 characters, from `-----BEGIN ENCRYPTED PRIVATE KEY-----` to `-----END ENCRYPTED PRIVATE KEY-----`.
3. Close the entry, open it again, and check that both lines are there. Then:

       PS> Remove-Item "$env:USERPROFILE\.fermctl\certs\ca.key"

## 3. Give the laptop its certificates

1. The authority, so that the browser believes the Pi:

       PS> cd "$env:USERPROFILE\.fermctl\certs"
       PS> Import-Certificate -FilePath ca.cer -CertStoreLocation Cert:\CurrentUser\Root

   Windows shows a security warning, with the name *Fermenter home authority*. **Yes**. This authority can vouch for the Pi's name at home, and later for its name in Tailscale (`...ts.net`), and for no other site.
2. The laptop's own:

       PS> Import-PfxCertificate -FilePath laptop.p12 -CertStoreLocation Cert:\CurrentUser\My -Password (Read-Host -AsSecureString "Password")

   Paste the password of step 1. It answers with a line that ends in `CN=laptop, O=Fermenter`, or the same the other way round.
3. The file is not needed any more:

       PS> Remove-Item laptop.p12

## 4. Copy everything to the Pi

    PS> cd "$env:USERPROFILE\Brewing\fermentation-controller"
    PS> scp -r fermctl tests tools pi requirements.txt fermenter:
    PS> scp -r "$env:USERPROFILE\.fermctl\certs\for-the-pi" fermenter:
    PS> Remove-Item -Recurse "$env:USERPROFILE\.fermctl\certs\for-the-pi"

The last line removes the Pi's secret key from the laptop. What stays there, `ca.crt` and `ca.cer`, is not secret: keep both.

## 5. Install

    PS> ssh fermenter
    pi$ sudo bash pi/install.sh

It installs nginx, tests the new version for a few minutes, and puts it in place. The old one runs until the tests have passed. It ends like this, with **DONE**:

    Taken in. May enter now: laptop. They are no longer in /home/brewer/for-the-pi.

    Page      https://fermenter.local/
    Programs  nginx active, page active
    Pi        its certificate is good until 2036-12-25
    Devices   1 may enter
      laptop, until 2036-12-25
    Refused   the last ones, today and yesterday

Then:

    pi$ sudo fermctl-check

**ALL PASS**, now with eight lines about the page.

## 6. Open it

1. Close Chrome or Edge completely, all windows, and open it again.
2. Go to `https://fermenter.local/`. It asks which certificate to use: *laptop*, **OK**. It asks once each time the browser is started.
3. You see the page you know, with the chip **simulator**. Make a bookmark.
4. Make a log with a start yesterday, add a note, and download it for BrewCalc. This time the log stays until you delete it.

## 7. Who must stay out

1. **The phone**, on the home Wi-Fi: go to `https://fermenter.local/`. It warns that it does not know this site; go on all the same (*Advanced*, or *Show details*). It must say
   *This device has no certificate for the fermentation controller*, and nothing more. If the phone does not find the name, use another computer, or skip this: `fermctl-check` tries the same from
   the Pi itself (*without a certificate refused*).
2. **The ports**, from the laptop, a few minutes:

       PS> python tools\portscan.py fermenter.local

   It must end with **PASS**, and *open: [22, 443]*.
3. `pi$ sudo fermctl-page` now shows the phone's attempt under *Refused*.

## 8. Three faults

**A crash.** `pi$ sudo systemctl kill -s KILL fermctl-page`. Reload the page after ten seconds: it is back.

**A hang.** `pi$ sudo systemctl kill -s STOP fermctl-page`. Reload the page: it waits. After a minute and a half it is back.

`pi$ sudo fermctl-log` after both: *Gaps* has nothing new, because the logger is another program and took no notice.

**A power cut.** Pull the Pi's plug, count to ten, put it back, start a stopwatch. The page must open within three minutes. There is one new gap, *power cut, or the Pi hung*.

## Results

| Check | Result | Date |
|---|---|---|
| 5. DONE, and `fermctl-check` | pass | 28/12/2026 |
| 6. the page opens on the laptop | pass | 28/12/2026 |
| 6. a log of the Pi goes into BrewCalc | pass | 28/12/2026 |
| 7. the phone is refused | pass | 28/12/2026 |
| 7. port scan: 22 and 443 only | pass | 28/12/2026 |
| 8. crash and hang: back by itself, no gap | pass | 28/12/2026 |
| 8. power cut: page after ... s | pass | 28/12/2026 |

## Commands

| Command | What it does |
|---|---|
| `sudo fermctl-page` | how the page is, who may enter, who was refused |
| `sudo fermctl-page withdraw tablet` | that device may not enter any more, from this moment |
| `sudo fermctl-page close` | nobody may enter; `open` undoes it. The logger goes on |
| `sudo journalctl -u fermctl-page -n 50 --no-pager` | what the page's program said last |

## Later

**A lost or sold laptop.** `sudo fermctl-page withdraw laptop`, from any computer that has the SSH key, or on the Pi itself with a keyboard and a monitor. All that belongs to it: [commands.md](commands.md), section 6.

**One more device, or a new certificate for the laptop.** On the laptop, with the *Fermenter authority* entry open:

    PS> cd "$env:USERPROFILE\Brewing\fermentation-controller"
    PS> python tools\certs.py device tablet

It asks for the key: paste the notes of the entry, and press Enter if it waits; then the passphrase. Then step 3 on the new device, with its own `.p12` file; the last two lines of step 4; and
`pi$ sudo fermctl-page take`.

**The Pi's certificate** lasts ten years, the laptop's too; `fermctl-check` fails 60 days before one ends. `python tools\certs.py server`, the last two lines of step 4, `sudo fermctl-page take`.
Once the page is open from outside (`outside.md`) that line needs both names, as in step 6 there.

**The key or its passphrase is lost.** Nothing stops working, but no device can be added. To begin again: rename the folder `.fermctl\certs`, then from step 1. The Pi takes the new
authority, and the old certificates no longer open the page. Remove the old authority from Windows: `certmgr.msc`, *Trusted Root Certification Authorities*, *Certificates*.

**A new version of the program**: the first two lines of step 4, then step 5.

## If something goes wrong

- **No openssl on this computer**, in step 1: Git for Windows brings it. If you have Git and still see this, note where Git is installed.
- **The password is not correct**, in step 3: paste with the right mouse button, not with Ctrl+V. If it is refused again, note what `winver` says: old versions of Windows 10 cannot read this kind of file.
- **STOPPED: the tests failed.** Keep the text from the first *FAIL* or *ERROR* on. What ran before still runs.
- **STOPPED: nginx does not accept its settings.** Keep the lines above it. The logger runs, the page is closed.
- **The browser says that the connection is not private** (*ERR_CERT_AUTHORITY_INVALID*): point 1 of step 3 is missing, or the browser was not restarted.
- **This device has no certificate**, on the laptop: point 2 of step 3 is missing, or you pressed *Cancel* when the browser asked. Restart the browser.
- **This device is not on the list**: it was withdrawn. It needs a new certificate.
- **The page is starting, or has stopped**: wait half a minute. If it stays so, the journal's command above.
- **fermenter.local is not found**: try `ssh fermenter`. If that works by an address and not by the name, note it: the certificate knows the name only.
- **Firefox** may keep certificates of its own. This sheet is for Chrome and Edge.

## Sources (read 2026-12-28)

- Limits of a home-made authority, held to by Chrome and Edge: https://learn.microsoft.com/en-my/deployEdge/microsoft-edge-policies/enforcelocalanchorconstraintsenabled . Tried in Chrome 159.
- Windows and the encryption of `.p12` files: https://learn.microsoft.com/en-us/troubleshoot/windows-server/certificates-and-public-key-infrastructure-pki/cannot-import-aes256-sha256-encrypted-pfx-certificate
- Resumed sessions as a way round the client certificate, hence none here: https://security-tracker.debian.org/tracker/CVE-2025-23419 and https://security-tracker.debian.org/CVE-2026-97629
